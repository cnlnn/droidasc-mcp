use std::collections::{HashMap, HashSet, VecDeque};

use crate::graph::{ConditionTree, Graph, LoopKind, NodeId};
use crate::ir::opcode::BlockKind;
mod exception_shapes;
mod cleanup_regions;
mod acquisition;
mod protected_join;
pub(crate) use exception_shapes::preserve_return_inputs;

pub fn identify_structures(graph: &mut Graph) {
    identify_structures_impl(graph, false);
}

pub(crate) fn identify_structures_debug(graph: &mut Graph) {
    identify_structures_impl(graph, true);
}

fn identify_structures_impl(graph: &mut Graph, debug: bool) {
    // DEX ranges can include their own move-exception trampolines. A
    // move-exception followed by a goto cannot throw into itself or into
    // sibling alternatives; those edges would turn handlers into loops.
    for id in 0..graph.nodes.len() {
        let node = &graph.nodes[id];
        if node.active && node.catch_target && node.kind == BlockKind::Statement
            && node.catch_successors.contains(&id)
            && matches!(node.statements.as_slice(), [crate::ir::Statement::MoveException { .. }])
        {
            for target in node.catch_successors.clone() {
                graph.remove_catch_edge(id, target);
            }
            graph.nodes[id].catch_handlers.clear();
            graph.nodes[id].catch_source = false;
        }
    }
    graph.compute_rpo();
    let mut catch_dominators = graph.immediate_dominators();
    structure_switches(graph, &catch_dominators);
    mark_loops(graph);
    if debug {
        graph.debug_loop_metadata("after-mark-loops");
    }
    merge_short_circuits(graph, &mut catch_dominators);

    let unresolved_if = structure_ifs(graph, &catch_dominators);
    finish_loop_metadata(graph);
    if debug {
        graph.debug_loop_metadata("after-finish-loop-metadata");
    }
    wrap_loops(graph, &mut catch_dominators);
    graph.compute_rpo();
    refresh_loop_follows(graph);
    exception_shapes::split_search_exits(graph);
    if debug {
        graph.debug_loop_metadata("after-wrap-loops");
    }

    for node in unresolved_if {
        if node >= graph.nodes.len() || !graph.nodes[node].active {
            continue;
        }
        graph.nodes[node].if_follow = [
            graph.nodes[node].loop_follow,
            graph.nodes[node].switch_follow,
        ]
        .into_iter()
        .flatten()
        .min_by_key(|follow| graph.nodes[*follow].rpo);
    }

    restore_retry_edges(graph, &mut catch_dominators);
    structure_catches(graph, &catch_dominators);
    exception_shapes::shared_terminal_arm(graph);
    cleanup_regions::recover(graph);
    acquisition::recover(graph);
    protected_join::recover(graph);
}

// When a typed handler and the ordinary successor both go straight back
// to the loop header, wrapping the loop removes the former as an edge to
// an inactive node. Recover the empty handler, not a second loop body.
fn restore_retry_edges(graph: &mut Graph, dominators: &mut Vec<Option<NodeId>>) {
    use crate::ir::{Statement, Value};
    for id in 0..graph.nodes.len() {
        let source = &graph.nodes[id];
        let ([(head, Some(ty)), rest @ ..], [next]) =
            (source.catch_handlers.as_slice(), source.successors.as_slice())
        else { continue };
        if !source.active || source.catch_target || source.kind != BlockKind::Statement
            || !matches!(source.statements.as_slice(),
                [Statement::Assign { lhs, rhs: Value::Invoke(_), .. }]
                    if lhs.is_none_or(|v| source.statements[0].used_variables().contains(&v)))
            || !matches!(rest, [] | [(_, None)])
            || graph.nodes[*next].kind != BlockKind::Loop
            || graph.nodes[*next].wrapped != Some(*head)
            || graph.nodes[*next].latch != Some(id)
            || graph.nodes[*head].active
            || matches!(graph.nodes[*head].statements.first(), Some(Statement::MoveException { .. }))
        {
            continue;
        }
        let (ty, next) = (ty.clone(), *next);
        let handler = graph.append_wrapper(BlockKind::Statement, id);
        graph.nodes[handler].wrapped = None;
        graph.nodes[handler].catch_types = vec![ty];
        graph.nodes[id].catch_handlers[0].0 = handler;
        graph.add_catch_edge(id, handler);
        graph.add_edge(handler, next);
        dominators.resize(handler + 1, None);
        dominators[handler] = Some(id);
    }
}

fn mark_loops(graph: &mut Graph) {
    let mut derived = DerivedGraph::from_graph(graph);
    let mut marks = Vec::new();

    loop {
        let partition = derived.intervals();
        collect_interval_loops(graph, &derived, &partition, &mut marks);
        if partition.nodes.len() == 1 || partition.nodes.len() == derived.nodes.len() {
            break;
        }
        derived = derived.collapse(partition);
    }

    let invalid_marks = marks
        .iter()
        .any(|mark| !loop_mark_has_backedge(graph, mark));
    let overlapping_marks = marks.iter().enumerate().any(|(index, mark)| {
        marks[index + 1..]
            .iter()
            .any(|other| mark.nodes.iter().any(|node| other.nodes.contains(node)))
    });
    if invalid_marks && overlapping_marks {
        marks = natural_loop_marks(graph);
    }

    for mark in marks {
        // An exception-only entry cannot be reached by a normal back edge.
        // Interval collapse can otherwise turn shared multi-catch stubs
        // into empty loops before structure_catches sees them.
        let head = &graph.nodes[mark.head];
        if head.catch_target && head.predecessors.is_empty() {
            continue;
        }
        graph.nodes[mark.head].loop_kind = LoopKind::Endless;
        graph.nodes[mark.head].latch = Some(mark.latch);
        graph.nodes[mark.head].loop_nodes = mark.nodes;
    }
}

fn loop_mark_has_backedge(graph: &Graph, mark: &LoopMark) -> bool {
    graph.nodes[mark.latch]
        .successors
        .iter()
        .any(|target| *target == mark.head || mark.nodes.contains(target))
}

fn natural_loop_marks(graph: &Graph) -> Vec<LoopMark> {
    let dominators = graph.immediate_dominators();
    let mut grouped = HashMap::<NodeId, (HashSet<NodeId>, NodeId)>::new();

    for source in graph.active_nodes() {
        for &head in &graph.nodes[source].successors {
            if !dominates(graph, &dominators, head, source) {
                continue;
            }
            let entry = grouped
                .entry(head)
                .or_insert_with(|| (HashSet::from([head]), source));
            entry.0.insert(source);
            let mut pending = vec![source];
            while let Some(node) = pending.pop() {
                if node == head {
                    continue;
                }
                for &predecessor in &graph.nodes[node].predecessors {
                    if entry.0.insert(predecessor) {
                        pending.push(predecessor);
                    }
                }
            }
            entry.1 = source;
        }
    }

    let mut marks: Vec<_> = grouped
        .into_iter()
        .map(|(head, (nodes, latch))| {
            let mut nodes: Vec<_> = nodes.into_iter().collect();
            nodes.sort_by_key(|node| graph.nodes[*node].rpo);
            LoopMark { head, latch, nodes }
        })
        .collect();
    marks.sort_by_key(|mark| graph.nodes[mark.head].rpo);
    marks
}

fn dominates(
    graph: &Graph,
    dominators: &[Option<NodeId>],
    target: NodeId,
    mut node: NodeId,
) -> bool {
    loop {
        if node == target {
            return true;
        }
        let Some(parent) = dominators.get(node).copied().flatten() else {
            return false;
        };
        node = parent;
        if node == graph.entry && node != target {
            return false;
        }
    }
}

#[derive(Clone)]
struct DerivedNode {
    head: NodeId,
    end: NodeId,
    members: Vec<NodeId>,
    rpo: usize,
}

struct IntervalPartition {
    nodes: Vec<DerivedNode>,
    headers: Vec<usize>,
    membership: Vec<usize>,
    successor_heads: Vec<Vec<usize>>,
}

struct DerivedGraph {
    nodes: Vec<DerivedNode>,
    successors: Vec<Vec<usize>>,
    normal_successors: Vec<Vec<usize>>,
    predecessors: Vec<Vec<usize>>,
    entry: usize,
    rpo: Vec<usize>,
}

struct LoopMark {
    head: NodeId,
    latch: NodeId,
    nodes: Vec<NodeId>,
}

impl DerivedGraph {
    fn from_graph(graph: &Graph) -> Self {
        let mut base_nodes: Vec<_> = graph.active_nodes().collect();
        base_nodes.sort_by_key(|node| graph.nodes[*node].insertion_order);
        let mut index = vec![None; graph.nodes.len()];
        for (position, node) in base_nodes.iter().copied().enumerate() {
            index[node] = Some(position);
        }
        let nodes = base_nodes
            .iter()
            .copied()
            .map(|node| DerivedNode {
                head: node,
                end: node,
                members: vec![node],
                rpo: graph.nodes[node].rpo,
            })
            .collect();
        let successors = base_nodes
            .iter()
            .map(|node| {
                graph
                    .all_successors(*node)
                    .filter_map(|successor| index[successor])
                    .collect()
            })
            .collect();
        let normal_successors = base_nodes
            .iter()
            .map(|node| {
                graph.nodes[*node]
                    .successors
                    .iter()
                    .filter_map(|successor| index[*successor])
                    .collect()
            })
            .collect();
        let predecessors = base_nodes
            .iter()
            .map(|node| {
                graph
                    .all_predecessors(*node)
                    .filter_map(|predecessor| index[predecessor])
                    .collect()
            })
            .collect();
        let mut rpo: Vec<_> = (0..base_nodes.len()).collect();
        rpo.sort_by_key(|node| graph.nodes[base_nodes[*node]].rpo);
        Self {
            nodes,
            successors,
            normal_successors,
            predecessors,
            entry: index[graph.entry].expect("active graph entry"),
            rpo,
        }
    }

    fn intervals(&self) -> IntervalPartition {
        let mut heads = VecDeque::from([self.entry]);
        let mut processed = vec![false; self.nodes.len()];
        let mut membership = vec![usize::MAX; self.nodes.len()];
        let mut nodes = Vec::new();
        let mut headers = Vec::new();
        let mut successor_heads = Vec::new();

        while let Some(head) = heads.pop_front() {
            if processed[head] {
                continue;
            }
            processed[head] = true;
            let interval = nodes.len();
            membership[head] = interval;
            let mut content = vec![head];
            let mut changed = true;
            while changed {
                changed = false;
                for &node in self.rpo.iter().skip(1) {
                    if membership[node] == interval {
                        continue;
                    }
                    if self.predecessors[node]
                        .iter()
                        .all(|predecessor| membership[*predecessor] == interval)
                    {
                        membership[node] = interval;
                        content.push(node);
                        changed = true;
                    }
                }
            }

            let mut outgoing_heads = Vec::new();
            for node in 0..self.nodes.len() {
                if membership[node] == interval || heads.contains(&node) {
                    continue;
                }
                if self.predecessors[node]
                    .iter()
                    .any(|predecessor| membership[*predecessor] == interval)
                {
                    outgoing_heads.push(node);
                    heads.push_back(node);
                }
            }

            let mut end = head;
            let mut common_exit_target = None;
            let mut exits_share_target = true;
            let mut max_exit_end = self.nodes[head].end;
            let mut max_exit = head;
            let mut exit_nodes = Vec::new();
            for &node in &content {
                let mut exits = self.normal_successors[node]
                    .iter()
                    .copied()
                    .filter(|successor| membership[*successor] != interval);
                let Some(first_target) = exits.next() else {
                    continue;
                };
                exit_nodes.push(node);
                end = node;
                if self.nodes[node].end > max_exit_end {
                    max_exit_end = self.nodes[node].end;
                    max_exit = node;
                }
                for target in std::iter::once(first_target).chain(exits) {
                    if common_exit_target.is_some_and(|common| common != target) {
                        exits_share_target = false;
                    } else if common_exit_target.is_none() {
                        common_exit_target = Some(target);
                    }
                }
            }
            if exits_share_target && common_exit_target.is_some() {
                let mut deeper_exit = None;
                for &candidate in &exit_nodes {
                    if exit_nodes.iter().any(|source| {
                        *source != candidate
                            && self.normal_successors[*source].contains(&candidate)
                    }) {
                        if deeper_exit.is_some() {
                            deeper_exit = None;
                            break;
                        }
                        deeper_exit = Some(candidate);
                    }
                }
                end = deeper_exit.unwrap_or(max_exit);
            }
            let mut members = Vec::new();
            for node in content {
                members.extend_from_slice(&self.nodes[node].members);
            }
            members.sort_unstable();
            members.dedup();
            nodes.push(DerivedNode {
                head: self.nodes[head].head,
                end: self.nodes[end].end,
                members,
                rpo: 0,
            });
            headers.push(head);
            successor_heads.push(outgoing_heads);
        }

        IntervalPartition {
            nodes,
            headers,
            membership,
            successor_heads,
        }
    }

    fn collapse(&self, partition: IntervalPartition) -> Self {
        let node_count = partition.nodes.len();
        let mut successors = vec![Vec::new(); node_count];
        let mut predecessors = vec![Vec::new(); node_count];
        for (source, heads) in partition.successor_heads.into_iter().enumerate() {
            for head in heads {
                let target = partition.membership[head];
                if !successors[source].contains(&target) {
                    successors[source].push(target);
                }
                if !predecessors[target].contains(&source) {
                    predecessors[target].push(source);
                }
            }
        }
        let entry = partition.membership[self.entry];
        let mut collapsed = Self {
            nodes: partition.nodes,
            normal_successors: successors.clone(),
            successors,
            predecessors,
            entry,
            rpo: Vec::new(),
        };
        collapsed.compute_rpo();
        collapsed
    }

    fn compute_rpo(&mut self) {
        let mut visited = vec![false; self.nodes.len()];
        let mut post_order = Vec::with_capacity(self.nodes.len());
        visited[self.entry] = true;
        let mut stack = vec![(self.entry, 0_usize)];
        while let Some((node, next)) = stack.pop() {
            if next < self.successors[node].len() {
                stack.push((node, next + 1));
                let successor = self.successors[node][next];
                if !visited[successor] {
                    visited[successor] = true;
                    stack.push((successor, 0));
                }
            } else {
                post_order.push(node);
            }
        }
        post_order.reverse();
        for (rpo, node) in post_order.iter().copied().enumerate() {
            self.nodes[node].rpo = rpo;
        }
        self.rpo = post_order;
    }
}

fn collect_interval_loops(
    graph: &Graph,
    derived: &DerivedGraph,
    partition: &IntervalPartition,
    marks: &mut Vec<LoopMark>,
) {
    let mut heads = partition.headers.clone();
    heads.sort_by_key(|head| derived.nodes[*head].rpo);
    for head in heads {
        let interval = partition.membership[head];
        let mut latch = None;
        let mut loop_nodes = Vec::new();
        let mut seen = HashSet::new();
        for &predecessor in &derived.predecessors[head] {
            if partition.membership[predecessor] != interval {
                continue;
            }
            let base_head = derived.nodes[head].head;
            let base_latch = derived.nodes[predecessor].end;
            let mut candidate = vec![base_head];
            let mut candidate_seen = HashSet::from([base_head]);
            collect_loop_nodes(
                graph,
                base_latch,
                base_head,
                base_latch,
                &partition.nodes[interval].members,
                &mut candidate_seen,
                &mut candidate,
            );
            for node in candidate {
                if seen.insert(node) {
                    loop_nodes.push(node);
                }
            }
            latch = Some(base_latch);
        }
        if let Some(latch) = latch {
            marks.push(LoopMark {
                head: derived.nodes[head].head,
                latch,
                nodes: loop_nodes,
            });
        }
    }
}

fn collect_loop_nodes(
    graph: &Graph,
    node: NodeId,
    head: NodeId,
    latch: NodeId,
    interval: &[NodeId],
    seen: &mut HashSet<NodeId>,
    nodes: &mut Vec<NodeId>,
) {
    if !seen.insert(node) {
        return;
    }
    nodes.push(node);
    for predecessor in graph.all_predecessors(node) {
        if graph.nodes[head].rpo < graph.nodes[predecessor].rpo
            && graph.nodes[predecessor].rpo <= graph.nodes[latch].rpo
            && interval.binary_search(&predecessor).is_ok()
        {
            collect_loop_nodes(graph, predecessor, head, latch, interval, seen, nodes);
        }
    }
}

fn classify_loop(graph: &Graph, head: NodeId, latch: NodeId, nodes: &HashSet<NodeId>) -> LoopKind {
    // An earlier conditional back edge is a continue, not a do/while
    // test, when its other arm still belongs to the natural loop.
    if is_condition_kind(graph.nodes[latch].kind)
        && !(branch_inside(graph, latch, true, nodes) && branch_inside(graph, latch, false, nodes))
    {
        if is_condition_kind(graph.nodes[head].kind) {
            if branch_inside(graph, head, true, nodes) && branch_inside(graph, head, false, nodes) {
                LoopKind::PostTest
            } else {
                LoopKind::PreTest
            }
        } else {
            LoopKind::PostTest
        }
    } else if is_condition_kind(graph.nodes[head].kind) {
        if branch_inside(graph, head, true, nodes) && branch_inside(graph, head, false, nodes) {
            LoopKind::Endless
        } else {
            LoopKind::PreTest
        }
    } else {
        LoopKind::Endless
    }
}

fn find_loop_follow(
    graph: &Graph,
    head: NodeId,
    latch: NodeId,
    nodes: &HashSet<NodeId>,
) -> Option<NodeId> {
    match graph.nodes[head].loop_kind {
        LoopKind::PreTest => opposite_branch(graph, head, nodes),
        LoopKind::PostTest => opposite_branch(graph, latch, nodes),
        LoopKind::Endless => nodes
            .iter()
            .filter(|node| is_condition_kind(graph.nodes[**node].kind))
            .flat_map(|node| {
                [
                    graph.nodes[*node].branch_true,
                    graph.nodes[*node].branch_false,
                ]
            })
            .flatten()
            .filter(|target| !nodes.contains(target))
            .min_by_key(|target| graph.nodes[*target].rpo),
        LoopKind::None => None,
    }
}

fn is_condition_kind(kind: BlockKind) -> bool {
    matches!(kind, BlockKind::Condition | BlockKind::ShortCircuit)
}

fn branch_inside(graph: &Graph, node: NodeId, true_branch: bool, nodes: &HashSet<NodeId>) -> bool {
    let target = if true_branch {
        graph.nodes[node].branch_true
    } else {
        graph.nodes[node].branch_false
    };
    target.is_some_and(|target| nodes.contains(&target))
}

fn opposite_branch(graph: &Graph, node: NodeId, nodes: &HashSet<NodeId>) -> Option<NodeId> {
    if graph.nodes[node]
        .branch_true
        .is_some_and(|target| nodes.contains(&target))
    {
        graph.nodes[node].branch_false
    } else {
        graph.nodes[node].branch_true
    }
}

fn structure_ifs(graph: &mut Graph, dominators: &[Option<NodeId>]) -> HashSet<NodeId> {
    let mut unresolved = HashSet::<NodeId>::new();
    let post_order: Vec<_> = graph.rpo.iter().rev().copied().collect();
    for node in post_order {
        if !matches!(
            graph.nodes[node].kind,
            BlockKind::Condition | BlockKind::ShortCircuit
        ) {
            continue;
        }
        let follow = graph
            .active_nodes()
            .filter(|candidate| {
                dominators[*candidate] == Some(node)
                    && graph.nodes[*candidate].predecessors.len() > 1
            })
            .max_by_key(|candidate| graph.nodes[*candidate].rpo);
        if let Some(follow) = follow {
            graph.nodes[node].if_follow = Some(follow);
            let resolved: Vec<_> = unresolved
                .iter()
                .copied()
                .filter(|candidate| {
                    graph.nodes[node].rpo < graph.nodes[*candidate].rpo
                        && graph.nodes[*candidate].rpo < graph.nodes[follow].rpo
                })
                .collect();
            for candidate in resolved {
                graph.nodes[candidate].if_follow = Some(follow);
                unresolved.remove(&candidate);
            }
        } else {
            unresolved.insert(node);
        }
    }
    unresolved
}

fn structure_switches(graph: &mut Graph, dominators: &[Option<NodeId>]) {
    let mut unresolved = HashSet::<NodeId>::new();
    let post_order: Vec<_> = graph.rpo.iter().rev().copied().collect();
    for node in post_order {
        if graph.nodes[node].kind != BlockKind::Switch {
            continue;
        }
        let mut common = node;
        let successors = graph.nodes[node].successors.clone();
        for successor in successors {
            if dominators[successor] != Some(node) {
                common = common_dominator(graph, dominators, common, successor);
            }
        }
        let follow = graph
            .active_nodes()
            .filter(|candidate| {
                dominators[*candidate] == Some(common)
                    && graph.all_predecessors(*candidate).count() > 1
            })
            .max_by_key(|candidate| graph.nodes[*candidate].rpo);
        if let Some(follow) = follow {
            graph.nodes[node].switch_follow = Some(follow);
            for candidate in unresolved.drain() {
                graph.nodes[candidate].switch_follow = Some(follow);
            }
        } else {
            unresolved.insert(node);
        }
    }
}

fn merge_short_circuits(graph: &mut Graph, catch_dominators: &mut Vec<Option<NodeId>>) {
    loop {
        graph.compute_rpo();
        let post_order: Vec<_> = graph.rpo.iter().rev().copied().collect();
        let mut merged = false;
        for node in post_order {
            if !graph.nodes[node].active
                || !matches!(
                    graph.nodes[node].kind,
                    BlockKind::Condition | BlockKind::ShortCircuit
                )
            {
                continue;
            }
            let (Some(then_node), Some(else_node)) = (
                graph.nodes[node].branch_true,
                graph.nodes[node].branch_false,
            ) else {
                continue;
            };
            if node == then_node || node == else_node {
                continue;
            }
            let candidate = if matches!(
                graph.nodes[then_node].kind,
                BlockKind::Condition | BlockKind::ShortCircuit
            ) && normal_predecessor_count(graph, then_node) == 1
            {
                let nested = &graph.nodes[then_node];
                if nested.branch_false == Some(else_node) {
                    Some((then_node, true, false, nested.branch_true, Some(else_node)))
                } else if nested.branch_true == Some(else_node) {
                    Some((then_node, false, true, Some(else_node), nested.branch_false))
                } else {
                    None
                }
            } else if matches!(
                graph.nodes[else_node].kind,
                BlockKind::Condition | BlockKind::ShortCircuit
            ) && normal_predecessor_count(graph, else_node) == 1
            {
                let nested = &graph.nodes[else_node];
                if nested.branch_false == Some(then_node) {
                    Some((else_node, true, true, nested.branch_true, Some(then_node)))
                } else if nested.branch_true == Some(then_node) {
                    Some((
                        else_node,
                        false,
                        false,
                        Some(then_node),
                        nested.branch_false,
                    ))
                } else {
                    None
                }
            } else {
                None
            };
            let Some((second, is_and, is_not, new_true, new_false)) = candidate else {
                continue;
            };
            if graph.nodes[second].branch_true == Some(node)
                || graph.nodes[second].branch_false == Some(node)
                || second == new_true.unwrap_or(usize::MAX)
                || second == new_false.unwrap_or(usize::MAX)
            {
                continue;
            }
            merge_conditions(
                graph,
                catch_dominators,
                node,
                second,
                (is_and, is_not, new_true, new_false),
            );
            merged = true;
        }
        if !merged {
            break;
        }
    }
}

fn merge_conditions(
    graph: &mut Graph,
    catch_dominators: &mut Vec<Option<NodeId>>,
    first: NodeId,
    second: NodeId,
    condition: (bool, bool, Option<NodeId>, Option<NodeId>),
) -> NodeId {
    let (is_and, is_not, branch_true, branch_false) = condition;
    let handler_chain = graph.nodes[first].in_catch && graph.nodes[second].in_catch;
    let mut predecessors = Vec::new();
    for predecessor in graph.nodes[first]
        .predecessors
        .iter()
        .chain(&graph.nodes[second].predecessors)
        .copied()
        .filter(|node| *node != first && *node != second
            && (handler_chain || !graph.nodes[*node].in_catch))
    {
        if !predecessors.contains(&predecessor) {
            predecessors.push(predecessor);
        }
    }
    let mut successors = Vec::new();
    for successor in graph.nodes[first]
        .successors
        .iter()
        .chain(&graph.nodes[second].successors)
        .copied()
        .filter(|node| *node != first && *node != second)
    {
        if !successors.contains(&successor) {
            successors.push(successor);
        }
    }
    let entry = graph.entry == first || graph.entry == second;
    let left = graph.nodes[first]
        .condition
        .take()
        .unwrap_or(ConditionTree::Leaf(first));
    let right = graph.nodes[second]
        .condition
        .take()
        .unwrap_or(ConditionTree::Leaf(second));
    let merged = graph.append_wrapper(BlockKind::ShortCircuit, first);
    graph.nodes[merged].in_catch = handler_chain;
    if graph.nodes[first].catch_handlers == graph.nodes[second].catch_handlers {
        graph.nodes[merged].catch_handlers = graph.nodes[first].catch_handlers.clone();
    }
    catch_dominators.push(catch_dominators[first]);
    for dominator in &mut *catch_dominators {
        if *dominator == Some(first) || *dominator == Some(second) {
            *dominator = Some(merged);
        }
    }
    catch_dominators[first] = None;
    catch_dominators[second] = None;
    graph.nodes[merged].condition = Some(ConditionTree::Compound {
        left: Box::new(left),
        right: Box::new(right),
        is_and,
        is_not,
    });
    graph.nodes[merged].branch_true = branch_true;
    graph.nodes[merged].branch_false = branch_false;
    graph.replace_structural_references(first, merged);
    graph.replace_structural_references(second, merged);
    graph.remove_node(first);
    graph.remove_node(second);
    for predecessor in predecessors {
        graph.add_edge(predecessor, merged);
    }
    for successor in successors {
        graph.add_edge(merged, successor);
    }
    if entry {
        graph.entry = merged;
    }
    merged
}

fn normal_predecessor_count(graph: &Graph, node: NodeId) -> usize {
    // An internal handler condition may have only in-catch predecessors.
    // Do not lose its short-circuit edge to the normal try continuation.
    let n = &graph.nodes[node];
    if n.in_catch && n.catch_predecessors.is_empty()
        && let [pred] = n.predecessors.as_slice()
        && graph.nodes[*pred].in_catch
        && graph.nodes[*pred].catch_predecessors.is_empty()
        && graph.nodes[*pred].catch_handlers == n.catch_handlers
    {
        return 1;
    }
    graph.nodes[node]
        .predecessors
        .iter()
        .filter(|predecessor| !graph.nodes[**predecessor].in_catch)
        .count()
}

fn finish_loop_metadata(graph: &mut Graph) {
    let loop_heads: Vec<_> = graph
        .active_nodes()
        .filter(|node| graph.nodes[*node].loop_kind != LoopKind::None)
        .collect();
    for &head in &loop_heads {
        let Some(latch) = graph.nodes[head].latch else {
            continue;
        };
        let nodes: HashSet<_> = graph.nodes[head].loop_nodes.iter().copied().collect();
        graph.nodes[head].loop_kind = classify_loop(graph, head, latch, &nodes);
        let follow = find_loop_follow(graph, head, latch, &nodes);
        graph.nodes[head].loop_follow = follow;
        for node in graph.nodes[head].loop_nodes.clone() {
            graph.nodes[node].loop_follow = follow;
        }
    }
}

fn refresh_loop_follows(graph: &mut Graph) {
    let loop_heads: Vec<_> = graph
        .rpo
        .iter()
        .copied()
        .filter(|node| graph.nodes[*node].kind == BlockKind::Loop)
        .collect();
    for head in loop_heads {
        let Some(latch) = graph.nodes[head].latch else {
            continue;
        };
        let nodes: HashSet<_> = graph.nodes[head].loop_nodes.iter().copied().collect();
        let follow = find_loop_follow(graph, head, latch, &nodes);
        graph.nodes[head].loop_follow = follow;
        for node in graph.nodes[head].loop_nodes.clone() {
            graph.nodes[node].loop_follow = follow;
        }
    }
}

fn wrap_loops(graph: &mut Graph, dominators: &mut [Option<NodeId>]) {
    let loop_heads: Vec<_> = graph
        .rpo
        .iter()
        .copied()
        .filter(|node| graph.nodes[*node].loop_kind != LoopKind::None)
        .collect();
    for &head in &loop_heads {
        if !graph.nodes[head].active {
            continue;
        }
        let predecessors: Vec<_> = graph.nodes[head]
            .predecessors
            .iter()
            .copied()
            .filter(|predecessor| {
                let pred = &graph.nodes[*predecessor];
                !pred.in_catch || (graph.nodes[head].loop_kind == LoopKind::PreTest
                    && pred.kind == BlockKind::Statement && pred.successors == [head])
            })
            .collect();
        let successors = graph.nodes[head].successors.clone();
        let catch_successors = graph.nodes[head].catch_successors.clone();
        let entry = graph.entry == head;
        let nested_same_follow = graph.nodes[head].loop_follow.is_some_and(|follow| {
            loop_heads.iter().copied().any(|candidate| {
                candidate != head
                    && graph.nodes[candidate].loop_follow == Some(follow)
                    && graph.nodes[candidate].loop_nodes.contains(&head)
            })
        });
        let wrapper = graph.append_wrapper(BlockKind::Loop, head);
        for dominator in &mut *dominators {
            if *dominator == Some(head) {
                *dominator = Some(wrapper);
            }
        }
        graph.replace_structural_references(head, wrapper);
        graph.remove_node(head);
        if nested_same_follow {
            // Keep nested raw traversal aligned with the wrapper graph when
            // both loops intentionally share the same continuation.
            for source in 0..graph.nodes.len() {
                if graph.nodes[source].active || source == head {
                    continue;
                }
                for successor in &mut graph.nodes[source].successors {
                    if *successor == head {
                        *successor = wrapper;
                    }
                }
                for successor in &mut graph.nodes[source].catch_successors {
                    if *successor == head {
                        *successor = wrapper;
                    }
                }
                if graph.nodes[source].branch_true == Some(head) {
                    graph.nodes[source].branch_true = Some(wrapper);
                }
                if graph.nodes[source].branch_false == Some(head) {
                    graph.nodes[source].branch_false = Some(wrapper);
                }
            }
        }
        // The structured writer still visits the inactive wrapped node as the
        // loop body. Preserve its outgoing traversal edges after disconnecting
        // it from the active CFG.
        graph.nodes[head].successors = successors.clone();
        graph.nodes[head].catch_successors = catch_successors;
        for predecessor in predecessors {
            if predecessor != head {
                graph.add_edge(predecessor, wrapper);
            }
        }
        for successor in successors {
            if successor != head {
                graph.add_edge(wrapper, successor);
            }
        }
        if entry {
            graph.entry = wrapper;
        }
    }
}

// A DEX try range can stop before a non-throwing arithmetic latch. Require
// proof for every uncovered statement, including merged condition leaves.
fn inside_or_inert(graph: &Graph, id: NodeId, handlers: &[(NodeId, Option<String>)]) -> bool {
    use crate::ir::{BinaryOp, Constant, ConstantValue, Statement, Value};
    let node = &graph.nodes[id];
    if node.catch_handlers == handlers {
        return true;
    }
    if node.catch_target || !node.catch_handlers.is_empty() {
        return false;
    }
    let simple = |value: &Value| {
        matches!(
            value,
            Value::Variable(_)
                | Value::Constant(Constant {
                    value: ConstantValue::Integer { .. }
                })
        )
    };
    if let Some(condition) = &node.condition {
        let mut stack = vec![condition];
        while let Some(part) = stack.pop() {
            match part {
                ConditionTree::Compound { left, right, .. } => {
                    stack.push(left);
                    stack.push(right);
                }
                ConditionTree::Leaf(n) => {
                    let leaf = &graph.nodes[*n];
                    if leaf.catch_handlers != handlers
                        && (!leaf.catch_handlers.is_empty()
                            || !matches!(leaf.statements.as_slice(), [Statement::Condition {left,right,..}]
                            if simple(left) && right.as_ref().is_none_or(simple)))
                    {
                        return false;
                    }
                }
            }
        }
    }
    matches!(
        node.kind,
        BlockKind::Statement | BlockKind::Condition | BlockKind::ShortCircuit
    ) && node.statements.iter().all(|stmt| match stmt {
        Statement::Nop => true,
        Statement::Condition { left, right, .. } => {
            simple(left) && right.as_ref().is_none_or(simple)
        }
        Statement::Assign {
            rhs: Value::Binary(b),
            ..
        } => {
            matches!(
                b.op,
                BinaryOp::Add
                    | BinaryOp::Subtract
                    | BinaryOp::Multiply
                    | BinaryOp::And
                    | BinaryOp::Or
                    | BinaryOp::Xor
            ) && matches!(b.ty, "I" | "J")
                && simple(&b.left)
                && simple(&b.right)
        }
        Statement::Assign { rhs, .. } => simple(rhs),
        _ => false,
    })
}

// D8 sometimes shares a loop latch between a normal guard and its
// exception path. Keep the guard outside the try. A duplicate handler may
// bypass a spill only if the spilled value is already present on every
// edge entering that handler.
fn guarded_latch(
    graph: &Graph,
    guard: NodeId,
    handler: NodeId,
) -> Option<(NodeId, NodeId, NodeId)> {
    use crate::ir::{Statement, Value};
    let condition = &graph.nodes[guard];
    let join = condition.if_follow?;
    let latch = &graph.nodes[join];
    let [head] = latch.successors.as_slice() else {
        return None;
    };
    if !is_condition_kind(condition.kind)
        || !condition.catch_handlers.is_empty()
        || graph.nodes[*head].kind != BlockKind::Loop
        || graph.nodes[*head].latch != Some(join)
        || !latch.catch_target
        || latch.catch_types.len() != 1
        || !latch.catch_handlers.is_empty()
        || matches!(
            latch.statements.first(),
            Some(Statement::MoveException { .. })
        )
    {
        return None;
    }
    let (mut skip, mut body) = (condition.branch_true?, condition.branch_false?);
    if graph.nodes[skip].catch_source {
        std::mem::swap(&mut skip, &mut body);
    }
    let protected = &graph.nodes[body];
    if protected.predecessors != [guard]
        || protected.catch_handlers.len() != 1
        || protected.catch_handlers[0].0 != skip
        || ![skip, join].contains(&handler)
    {
        return None;
    }
    // Do not extend protection over another handler or over throwing code
    // in the gaps between protected DEX ranges.
    let mut region = vec![body];
    let mut covered = HashSet::new();
    while let Some(id) = region.pop() {
        if id == join || Some(id) == graph.nodes[*head].loop_follow || !covered.insert(id) {
            continue;
        }
        let node = &graph.nodes[id];
        if node.rpo <= condition.rpo || node.successors.is_empty()
            || !matches!(node.kind, BlockKind::Statement | BlockKind::Condition | BlockKind::ShortCircuit)
        {
            return None;
        }
        match node.catch_handlers.as_slice() {
            [] if inside_or_inert(graph, id, &protected.catch_handlers) => {}
            [(target, ty)] if *ty == protected.catch_handlers[0].1 => {
                let trampoline = &graph.nodes[*target];
                if *target != skip && *target != join
                    && !(trampoline.kind == BlockKind::Statement && trampoline.statements.is_empty()
                        && trampoline.successors == [join] && trampoline.predecessors.is_empty())
                {
                    return None;
                }
            }
            _ => return None,
        }
        region.extend(&node.successors);
    }
    if skip == join {
        return Some((body, join, join));
    }
    let spill = &graph.nodes[skip];
    if spill.kind != BlockKind::Statement
        || spill.successors != [join]
        || !spill.catch_target
        || spill.catch_types != latch.catch_types
        || !spill.declarations.is_empty()
        || !spill.catch_handlers.is_empty()
        || spill.predecessors != [guard]
    {
        return None;
    }
    let [
        Statement::Assign {
            lhs: Some(dst),
            rhs: Value::Variable(src),
            ..
        },
    ] = spill.statements.as_slice()
    else {
        return None;
    };
    let mut pending = latch.catch_predecessors.clone();
    let mut seen = HashSet::new();
    while let Some(id) = pending.pop() {
        if !seen.insert(id) {
            continue;
        }
        let node = &graph.nodes[id];
        // The first move cannot throw. Later calls in the same protected
        // block see that move even when they transfer directly to the latch.
        if node.statements.starts_with(&spill.statements)
            && node.statements[1..]
                .iter()
                .all(|s| !s.defined_variable().is_some_and(|v| v == *dst || v == *src))
        {
            continue;
        }
        if id == guard
            || id == join
            || node
                .statements
                .iter()
                .any(|s| s.defined_variable().is_some_and(|v| v == *dst || v == *src))
            || graph.all_predecessors(id).next().is_none()
            || graph
                .all_predecessors(id)
                .any(|pred| graph.nodes[pred].rpo >= node.rpo)
        {
            return None;
        }
        pending.extend(graph.all_predecessors(id));
    }
    Some((body, join, skip))
}

// After a register spill a handler may enter the shared body directly,
// rather than via a constant load. Prove the same constant reaches every
// throwing edge before dropping the duplicate catch.
fn redundant_literal_handler(graph: &Graph, via: NodeId, direct: NodeId) -> bool {
    use crate::ir::{Statement, Value};
    let stub = &graph.nodes[via];
    let body = &graph.nodes[direct];
    let [
        Statement::Assign {
            lhs: Some(dst),
            rhs: Value::Constant(literal),
            ..
        },
    ] = stub.statements.as_slice()
    else {
        return false;
    };
    if stub.kind != BlockKind::Statement
        || stub.successors != [direct]
        || !stub.predecessors.is_empty()
        || body.predecessors != [via]
        || stub.catch_types.len() != 1
        || stub.catch_types != body.catch_types
        || body.catch_predecessors.is_empty()
        || matches!(
            body.statements.first(),
            Some(Statement::MoveException { .. })
        )
    {
        return false;
    }
    let mut work = body.catch_predecessors.clone();
    let mut seen = HashSet::new();
    while let Some(id) = work.pop() {
        if !seen.insert(id) {
            continue;
        }
        let block = &graph.nodes[id];
        if let Some(i) = block
            .statements
            .iter()
            .rposition(|s| s.defined_variable() == Some(*dst))
        {
            if (i != 0 && block.catch_successors.contains(&direct))
                || !matches!(&block.statements[i], Statement::Assign {rhs:Value::Constant(c),..} if c==literal)
            {
                return false;
            }
            continue;
        }
        if graph.all_predecessors(id).next().is_none()
            || graph
                .all_predecessors(id)
                .any(|p| graph.nodes[p].rpo >= block.rpo)
        {
            return false;
        }
        work.extend(graph.all_predecessors(id));
    }
    true
}

// A protected loop tail can finish either at the common return or by
// retrying the enclosing loop. Never pull the loop header into the try.
fn protected_retry_tail(
    graph: &Graph,
    start: NodeId,
    handlers: &[(NodeId, Option<String>)],
) -> Option<NodeId> {
    let entry = &graph.nodes[start];
    let join = entry.if_follow?;
    if !matches!(
        graph.nodes[join].statements.as_slice(),
        [crate::ir::Statement::Return(None)]
    ) {
        return None;
    }
    let mut pending = vec![start];
    let mut seen = HashSet::new();
    let mut retry = false;
    while let Some(id) = pending.pop() {
        if id == join || !seen.insert(id) {
            continue;
        }
        let node = &graph.nodes[id];
        if node.kind == BlockKind::Loop
            && node.loop_kind == LoopKind::PreTest
            && node.loop_nodes.contains(&start)
        {
            retry = true;
            continue;
        }
        if !matches!(
            node.kind,
            BlockKind::Statement | BlockKind::Condition | BlockKind::ShortCircuit
        ) || node.catch_handlers != handlers
            || node.catch_target
            || node.successors.is_empty()
            || node.rpo < entry.rpo
        {
            return None;
        }
        pending.extend(&node.successors);
    }
    retry.then_some(join)
}

// DEX has flat, non-overlapping try ranges. For "try primary, catch T
// retry" inside another try, only the first T target changes; all other
// alternatives must have the same exception-only continuation.
fn nested_retry(graph: &mut Graph, handler: NodeId) -> Option<Vec<NodeId>> {
    use crate::ir::Statement;
    let entry = &graph.nodes[handler];
    let &[start] = entry.catch_predecessors.as_slice() else { return None };
    if entry.kind != BlockKind::Statement || !entry.predecessors.is_empty() { return None; }
    let retry = if matches!(entry.statements.as_slice(), [Statement::MoveException { .. }]) {
        let &[next] = entry.successors.as_slice() else { return None };
        if entry.catch_source || graph.nodes[next].predecessors != [handler]
            || graph.nodes[next].catch_target { return None; }
        next
    } else {
        handler
    };
    let fallback = &graph.nodes[retry];
    let &[join] = fallback.successors.as_slice() else { return None };
    let first = &graph.nodes[start];
    let tail = &graph.nodes[join];
    let [(target, Some(ty)), others @ ..] = first.catch_handlers.as_slice() else { return None };
    let [(outer, Some(outer_ty)), rest @ ..] = fallback.catch_handlers.as_slice() else { return None };
    let &[success] = tail.successors.as_slice() else { return None };
    // D8 can split move-result and the SSA copy to the shared return
    // register across the protected boundary. Only a local copy of the
    // just-produced value is safe to include in the outer try.
    let exit = match &graph.nodes[success] {
        n if n.kind == BlockKind::Return => success,
        n if n.kind == BlockKind::Statement && n.predecessors == [join]
            && !n.catch_target && !n.catch_source && n.catch_handlers.is_empty() => {
            use crate::ir::{AssignKind, Value};
            let [Statement::Assign { lhs: Some(dest), rhs: Value::Variable(src),
                kind: AssignKind::Move }] = n.statements.as_slice() else { return None };
            let &[end] = n.successors.as_slice() else { return None };
            if tail.statements.last()?.defined_variable() != Some(*src)
                || !matches!(graph.nodes[end].statements.as_slice(),
                    [Statement::Return(Some(Value::Variable(result)))] if result == dest)
            {
                return None;
            }
            end
        }
        _ => return None,
    };
    if *target != handler || *outer == handler || ty != outer_ty || others != rest
        || first.kind != BlockKind::Statement || fallback.kind != BlockKind::Statement
        || tail.kind != BlockKind::Statement || first.catch_target || tail.catch_target
        || first.successors != [join]
        || tail.predecessors.len() != 2 || !tail.predecessors.contains(&start)
        || !tail.predecessors.contains(&retry) || tail.catch_handlers != fallback.catch_handlers
        || graph.nodes[exit].kind != BlockKind::Return
        || matches!(fallback.statements.first(), Some(Statement::MoveException { .. }))
    {
        return None;
    }
    let types = fallback.catch_handlers.iter().map(|(_, ty)| ty.clone()).collect::<Option<Vec<_>>>()?;
    if types.iter().collect::<HashSet<_>>().len() != types.len()
        || types.iter().any(|ty| ty == "Ljava/lang/Throwable;")
        || graph.nodes[exit].predecessors.len() != 2
    {
        return None;
    }
    let mut handled = vec![handler];
    if fallback.catch_handlers.iter().all(|(id, _)| id == outer) {
        // Optimized D8 can collapse all alternatives into one handler.
        let error = &graph.nodes[*outer];
        let sources = &error.catch_predecessors;
        if !error.active || error.kind != BlockKind::Statement || error.catch_source
            || !error.predecessors.is_empty() || error.successors != [exit]
            || !matches!(error.statements.first(), Some(Statement::MoveException { .. }))
            || sources.len() != if others.is_empty() { 2 } else { 3 }
            || !sources.contains(&retry) || !sources.contains(&join)
            || (!others.is_empty() && !sources.contains(&start))
        {
            return None;
        }
        handled.push(*outer);
    } else {
        let mut shared = None;
        for (id, ty) in &fallback.catch_handlers {
            let stub = &graph.nodes[*id];
            let [Statement::MoveException { lhs, .. }] = stub.statements.as_slice() else { return None };
            let &[body] = stub.successors.as_slice() else { return None };
            let sources = &stub.catch_predecessors;
            if !stub.predecessors.is_empty() || !stub.declarations.is_empty() || stub.catch_source
                || !stub.active || stub.kind != BlockKind::Statement
                || stub.catch_types.as_slice() != std::slice::from_ref(ty.as_ref()?)
                || sources.len() != if id == outer { 2 } else { 3 }
                || !sources.contains(&retry) || !sources.contains(&join)
                || (id != outer && !sources.contains(&start))
                || shared.replace((*lhs, body)).is_some_and(|prior| prior != (*lhs, body))
            {
                return None;
            }
            handled.push(*id);
        }
        let (_, body) = shared?;
        let error = &graph.nodes[body];
        if error.kind != BlockKind::Statement || error.successors != [exit]
            || error.predecessors.len() != types.len() || error.catch_target || error.catch_source
        {
            return None;
        }
    }
    let (ty, outer) = (ty.clone(), *outer);
    let inner_handler = graph.append_wrapper(BlockKind::Catch, handler);
    graph.nodes[inner_handler].active = false;
    graph.nodes[inner_handler].catch_types = vec![ty];
    let inner = graph.append_wrapper(BlockKind::Try, start);
    graph.nodes[inner].catches.push(inner_handler);
    graph.nodes[inner].try_follow = Some(join);
    let shared_handler = graph.append_wrapper(BlockKind::Catch, outer);
    graph.nodes[shared_handler].active = false;
    graph.nodes[shared_handler].catch_types = types;
    let wrapper = graph.append_wrapper(BlockKind::Try, inner);
    graph.nodes[wrapper].catches.push(shared_handler);
    graph.nodes[wrapper].try_follow = Some(exit);
    for predecessor in graph.nodes[start].predecessors.clone() {
        graph.remove_edge(predecessor, start);
        graph.add_edge(predecessor, wrapper);
    }
    graph.add_edge(wrapper, inner);
    graph.add_edge(inner, start);
    if graph.entry == start { graph.entry = wrapper; }
    graph.replace_structural_references_before(start, wrapper, inner_handler);
    Some(handled)
}

fn structure_catches(graph: &mut Graph, dominators: &[Option<NodeId>]) {
    let structural_node_count = graph.nodes.len();
    let mut handled = HashSet::new();
    for id in 0..structural_node_count {
        if let Some(stubs) = exception_shapes::serial_cleanup(graph, id) {
            handled.extend(stubs);
        }
    }
    for id in 0..structural_node_count {
        if graph.nodes[id].active && graph.nodes[id].catch_target
            && let Some(group) = nested_retry(graph, id)
        {
            handled.extend(group);
        }
    }
    let mut catch_blocks: Vec<_> = graph
        .active_nodes()
        .filter(|&id| {
            let node = &graph.nodes[id];
            !handled.contains(&id) && node.catch_target && (!node.catch_source || (
                node.catch_types.len()==1 && node.predecessors.len()>1
                && matches!(node.catch_predecessors.as_slice(), [p]
                    if graph.nodes[*p].kind == BlockKind::Statement && graph.nodes[*p].successors == [id])
                && !matches!(node.statements.first(), Some(crate::ir::Statement::MoveException {..}))
            ))
        })
        .collect();
    catch_blocks.sort_by_key(|node| graph.nodes[*node].insertion_order);
    // Compute these before inserting wrappers, which change predecessor lists.
    let guarded: HashMap<_, _> = catch_blocks
        .iter()
        .filter_map(|&handler| {
            let start = dominators.get(handler).copied().flatten()?;
            Some((handler, guarded_latch(graph, start, handler)?))
        })
        .collect();
    let mut tries = HashMap::<NodeId, NodeId>::new();
    let mut try_order = Vec::new();
    for catch_block in catch_blocks {
        let Some(mut try_start) = dominators.get(catch_block).copied().flatten() else {
            continue;
        };
        let target = &graph.nodes[catch_block];
        // A fallback assignment shared by normal branches and one exceptional
        // edge belongs to that instruction, not to the guards dominating it.
        if let [source] = target.catch_predecessors.as_slice()
            && graph.nodes[*source].kind == BlockKind::Statement
            && target.predecessors.len() > 1
            && target.catch_types.len() == 1
            && (graph.nodes[*source].successors == [catch_block]
                || matches!(
                    target.statements.as_slice(),
                    [crate::ir::Statement::Assign {
                        rhs: crate::ir::Value::Constant(_),
                        ..
                    }]
                ))
        {
            try_start = *source;
        }
        let guarded_follow = if let Some(&(body, join, canonical)) = guarded.get(&catch_block)
            && guarded.get(&canonical) == guarded.get(&catch_block)
            && guarded.get(&join) == guarded.get(&catch_block)
        {
            if catch_block != canonical {
                continue;
            }
            try_start = body;
            Some(join)
        } else {
            None
        };
        let catch = graph.append_wrapper(BlockKind::Catch, catch_block);
        graph.nodes[catch].active = false;
        graph.nodes[catch].catch_types = graph.nodes[catch_block].catch_types.clone();
        graph.nodes[catch].catch_order = graph.nodes[catch_block].catch_order;
        // A block shared by a normal and exceptional edge can itself
        // throw. Its outgoing handler is not the type of the incoming catch.
        if let [source] = graph.nodes[catch_block].catch_predecessors.as_slice()
            && graph.nodes[*source].successors == [catch_block]
            && graph.nodes[catch_block].catch_types.len() == 1
            && let Some(i) = graph.nodes[*source].catch_handlers.iter()
                .position(|(target,_)| *target == catch_block)
        {
            graph.nodes[catch].catch_order = Some((*source as u64) << 32 | i as u64);
        }
        let try_node = if let Some(existing) = tries.get(&try_start) {
            *existing
        } else {
            let wrapper = graph.append_wrapper(BlockKind::Try, try_start);
            graph.nodes[wrapper].try_follow = match graph.nodes[try_start].kind {
                BlockKind::Statement => graph.nodes[try_start].successors.first().copied(),
                // DAD's LoopBlock inherits CondBlock, so a try rooted at a
                // structured loop stops at its loop follow just like a normal
                // condition. Keeping that follow outside the wrapper preserves
                // the DEX normal continuation after the catch region.
                BlockKind::Loop | BlockKind::Condition | BlockKind::ShortCircuit => graph.nodes
                    [try_start]
                    .loop_follow
                    .or(graph.nodes[try_start].if_follow),
                BlockKind::Switch => graph.nodes[try_start].switch_follow,
                _ => None,
            };
            // An if join is not necessarily the end of a protected region.
            // Keep straight-line continuations with exactly the same handler
            // list inside the try, stopping before a different exception edge.
            let mut follow = graph.nodes[wrapper].try_follow;
            // The dominator itself can be an unprotected condition. Use the
            // actual incoming exceptional edges, not that dominator's list.
            if let Some(&pred) = graph.nodes[catch_block].catch_predecessors.first()
                && !graph.nodes[pred].catch_handlers.is_empty()
                && graph.nodes[catch_block]
                    .catch_predecessors
                    .iter()
                    .all(|&id| graph.nodes[id].catch_handlers == graph.nodes[pred].catch_handlers)
            {
                let handlers = &graph.nodes[pred].catch_handlers;
                while let Some(id) = follow {
                    let next = &graph.nodes[id];
                    if next.kind == BlockKind::Loop
                        && !next.catch_target
                        && let Some(head) = next.wrapped
                        && let Some(exit) = next.loop_follow
                        && graph.nodes[exit].rpo > next.rpo
                        && graph.nodes[head].catch_handlers == *handlers
                        && next
                            .loop_nodes
                            .iter()
                            .all(|&member| member == id || inside_or_inert(graph, member, handlers))
                    {
                        follow = Some(exit);
                        continue;
                    }
                    if next.catch_handlers != *handlers
                        || next.catch_target
                        || next.rpo <= graph.nodes[try_start].rpo
                    {
                        break;
                    }
                    match (next.kind, next.successors.as_slice()) {
                        (BlockKind::Statement, [succ]) if graph.nodes[*succ].rpo > next.rpo => {
                            follow = Some(*succ)
                        }
                        (BlockKind::Condition | BlockKind::ShortCircuit, _)
                            if let Some(join) = protected_retry_tail(graph, id, handlers) =>
                        {
                            follow = Some(join);
                            break;
                        }
                        (BlockKind::Condition | BlockKind::ShortCircuit, [left, right])
                            if let Some(join) = next.if_follow
                                && graph.nodes[join].rpo > next.rpo
                                && [*left, *right].into_iter().all(|arm| {
                                    let block = &graph.nodes[arm];
                                    arm == join
                                        || (block.kind == BlockKind::Statement
                                            && block.predecessors == [id]
                                            && block.successors == [join]
                                            && inside_or_inert(graph, arm, handlers))
                                }) =>
                        {
                            follow = Some(join)
                        }
                        (BlockKind::Return | BlockKind::Throw, []) => follow = None,
                        _ => break,
                    }
                }
            }
            graph.nodes[wrapper].try_follow = guarded_follow.or(follow);
            let predecessors: Vec<_> = graph.all_predecessors(try_start).collect();
            let entry = graph.entry == try_start;
            for predecessor in predecessors {
                if graph.nodes[predecessor].successors.contains(&try_start) {
                    graph.remove_edge(predecessor, try_start);
                }
                graph.add_edge(predecessor, wrapper);
            }
            graph.add_edge(wrapper, try_start);
            graph.nodes[wrapper].wrapped = Some(try_start);
            if entry {
                graph.entry = wrapper;
            }
            tries.insert(try_start, wrapper);
            try_order.push(try_start);
            wrapper
        };
        if let Some(&previous) = graph.nodes[try_node].catches.last()
            && graph.nodes[previous]
                .wrapped
                .is_some_and(|via| redundant_literal_handler(graph, via, catch_block))
            && let [exit] = graph.nodes[catch_block].successors.as_slice()
            && graph.nodes[*exit].kind == BlockKind::Return
            && matches!(
                graph.nodes[*exit].statements.as_slice(),
                [crate::ir::Statement::Return(
                    None | Some(crate::ir::Value::Variable(_))
                )]
            )
        {
            graph.nodes[try_node].try_follow = Some(*exit);
            continue;
        }
        if let Some(&previous) = graph.nodes[try_node].catches.last()
            && shares_catch_body(graph, previous, catch)
        {
            let extra = graph.nodes[catch].catch_types.clone();
            graph.nodes[previous].catch_types.extend(extra);
        } else {
            graph.nodes[try_node].catches.push(catch);
        }
    }

    for try_start in try_order {
        let wrapper = tries[&try_start];
        graph.replace_structural_references_before(try_start, wrapper, structural_node_count);
        if exception_shapes::terminal_finally(graph, wrapper).is_some() {
            continue;
        }
        if protected_cleanup_tail(graph, wrapper) {
            graph.nodes[wrapper].try_follow = None;
            continue;
        }
        // Resolve adjacent, independent statement tries. Shared/nested
        // handlers and values escaping the try need wider region analysis.
        if let Some(follow) = graph.nodes[wrapper].try_follow
            && let Some(next_try) = tries.get(&follow)
            && is_independent_statement_try(graph, try_start)
        {
            graph.nodes[wrapper].try_follow = Some(*next_try);
        }
    }
}

// A desugared resource has a catch-all around the body, then another
// around close(). The outer handler is absent from those two DEX ranges
// but protects both the successful close and the rethrow. Check the final
// graph, since the inner wrappers can be inserted in either order.
fn protected_cleanup_tail(graph: &Graph, wrapper: NodeId) -> bool {
    use crate::ir::Statement;
    let outer = &graph.nodes[wrapper];
    let (Some(start), Some(follow)) = (outer.wrapped, outer.try_follow) else {
        return false;
    };
    let entry = &graph.nodes[start];
    let [inner] = entry.successors.as_slice() else {
        return false;
    };
    let handlers = &entry.catch_handlers;
    if entry.kind != BlockKind::Statement
        || handlers.is_empty()
        || !matches!(graph.nodes[*inner].kind, BlockKind::Try | BlockKind::Condition | BlockKind::ShortCircuit)
        || (*inner != follow && graph.nodes[*inner].wrapped != Some(follow))
        || !handlers.iter().all(|(h, _)| {
            outer
                .catches
                .iter()
                .any(|&c| graph.nodes[c].wrapped == Some(*h))
        })
    {
        return false;
    }
    let mut pending = vec![*inner];
    let mut seen = HashSet::new();
    let mut returned = false;
    let mut rethrown = false;
    let mut nested = false;
    while let Some(id) = pending.pop() {
        if !seen.insert(id) {
            continue;
        }
        let node = &graph.nodes[id];
        if node.kind == BlockKind::Try {
            nested = true;
            let (Some(body), [catch]) = (node.wrapped, node.catches.as_slice()) else {
                return false;
            };
            let Some(target) = graph.nodes[*catch].wrapped else {
                return false;
            };
            let protected = &graph.nodes[body];
            let [next] = protected.successors.as_slice() else {
                return false;
            };
            if protected.kind != BlockKind::Statement
                || protected.catch_handlers != [(target, None)]
                || graph.nodes[target].catch_predecessors != [body]
                || node.try_follow != Some(*next)
                || graph.nodes[*next].rpo <= protected.rpo
            {
                return false;
            }
            pending.extend([target, *next]);
            continue;
        }
        if node.catch_handlers != *handlers
            && !inside_or_inert(graph, id, handlers)
            && !(node.kind == BlockKind::Return
                && node.catch_handlers.is_empty()
                && matches!(node.statements.as_slice(), [Statement::Return(None)]))
            && !(node.catch_target
                && node.catch_handlers.is_empty()
                && matches!(
                    node.statements.as_slice(),
                    [Statement::MoveException { .. }]
                ))
        {
            return false;
        }
        match (node.kind, node.successors.as_slice()) {
            (BlockKind::Return, []) => returned = true,
            (BlockKind::Throw, []) => rethrown = true,
            (BlockKind::Statement, [next]) if graph.nodes[*next].rpo > node.rpo => {
                pending.push(*next)
            }
            (BlockKind::Condition | BlockKind::ShortCircuit, [left, right])
                if node.branch_true != node.branch_false
                    && node.branch_true.is_some_and(|t| t == *left || t == *right)
                    && node.branch_false.is_some_and(|t| t == *left || t == *right)
                    && graph.nodes[*left].rpo > node.rpo
                    && graph.nodes[*right].rpo > node.rpo =>
            {
                pending.extend([*left, *right]);
            }
            _ => return false,
        }
    }
    nested && returned && rethrown
}

// D8 may emit one move-exception trampoline per alternative of a Java
// multi-catch. Visiting their shared successor twice loses the second body.
fn shares_catch_body(graph: &Graph, previous: NodeId, next: NodeId) -> bool {
    use crate::ir::Statement;
    let left = &graph.nodes[previous];
    let right = &graph.nodes[next];
    if left.catch_types.is_empty() || right.catch_types.is_empty()
        || left.catch_types.iter().chain(&right.catch_types).any(|ty| ty == "Ljava/lang/Throwable;")
        || right.catch_types.iter().any(|ty| left.catch_types.contains(ty))
    {
        return false;
    }
    let entry = |id: Option<NodeId>| {
        let node = &graph.nodes[id?];
        let [Statement::MoveException { lhs, .. }] = node.statements.as_slice() else {
            return None;
        };
        let [body] = node.successors.as_slice() else { return None };
        if !node.predecessors.is_empty() || !node.declarations.is_empty()
            || !node.catch_successors.is_empty() || node.kind != BlockKind::Statement
        {
            return None;
        }
        Some((*lhs, *body, &node.catch_predecessors))
    };
    entry(left.wrapped).is_some_and(|target| Some(target) == entry(right.wrapped))
}

fn is_independent_statement_try(graph: &Graph, start: NodeId) -> bool {
    let block = &graph.nodes[start];
    block.kind == BlockKind::Statement
        && block.successors.len() == 1
        && block
            .statements
            .iter()
            .all(|statement| statement.defined_variable().is_none())
        && !block.catch_successors.is_empty()
        && block.catch_successors.iter().all(|handler| {
            let handler = &graph.nodes[*handler];
            handler.kind == BlockKind::Return
                && handler.catch_successors.is_empty()
                && handler.catch_predecessors == [start]
        })
}

fn common_dominator(
    graph: &Graph,
    dominators: &[Option<NodeId>],
    mut left: NodeId,
    mut right: NodeId,
) -> NodeId {
    while left != right {
        while graph.nodes[left].rpo > graph.nodes[right].rpo {
            left = dominators[left].unwrap_or(graph.entry);
        }
        while graph.nodes[right].rpo > graph.nodes[left].rpo {
            right = dominators[right].unwrap_or(graph.entry);
        }
    }
    left
}

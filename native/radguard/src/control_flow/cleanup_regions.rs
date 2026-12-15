//! D8 can split one try region into many ranges around duplicated finally
//! actions and resource-close handlers. Prove the entire nesting, including
//! every early return, before replacing any of those ranges.
use super::inside_or_inert;
use crate::graph::{Graph, Node, NodeId};
use crate::ir::opcode::BlockKind;
use crate::ir::{InvokeExpression, InvokeKind, Statement, Value, VariableId};
use std::collections::{HashMap, HashSet};

type Handlers = [(NodeId, Option<String>)];

#[derive(Default)]
struct Recovery {
    resources: HashMap<NodeId, VariableId>,
    closes: HashSet<NodeId>,
    returns: HashMap<NodeId, NodeId>,
}

pub(super) fn recover(graph: &mut Graph) {
    let Some((finally, plan)) = inspect(graph) else {
        return;
    };
    let root = &mut graph.nodes[graph.entry];
    root.try_follow = None;
    root.finally_body = Some(finally);
    root.catches.pop();
    graph.nodes[finally].statements.pop(); // implicit rethrow
    graph.nodes[finally].kind = BlockKind::Statement;

    for (wrapper, resource) in plan.resources {
        graph.nodes[wrapper].try_resource = Some(resource);
        graph.nodes[wrapper].catches.clear();
    }
    for close in plan.closes {
        graph.nodes[close].statements.clear();
    }
    let mut temps = HashSet::new();
    let mut dead = HashSet::new();
    for (id, end) in plan.returns {
        graph.remove_edge(id, end);
        dead.insert(end);
        let exit = &mut graph.nodes[id];
        temps.extend(
            exit.statements
                .iter()
                .filter_map(Statement::defined_variable),
        );
        exit.kind = BlockKind::Return;
        exit.statements = vec![Statement::Return(None)];
    }
    let headers: HashSet<_> = graph
        .nodes
        .iter()
        .enumerate()
        .filter_map(|(id, n)| n.try_resource.map(|_| id))
        .collect();
    for node in &mut graph.nodes {
        if node.if_follow.is_some_and(|join| dead.contains(&join)) {
            // A branch back to the resource loop remains a local join.
            node.if_follow = node
                .successors
                .iter()
                .copied()
                .find(|s| headers.contains(s));
        }
    }
    for id in dead {
        if graph.exit == Some(id) {
            graph.exit = None;
        }
        graph.remove_node(id);
    }
    for node in graph.nodes.iter().filter(|n| n.active) {
        for stmt in &node.statements {
            if let Some(id) = stmt.defined_variable() {
                temps.remove(&id);
            }
            for id in stmt.used_variables() {
                temps.remove(&id);
            }
        }
    }
    for node in &mut graph.nodes {
        node.declarations.retain(|id| !temps.contains(id));
    }
}

fn inspect(graph: &Graph) -> Option<(NodeId, Recovery)> {
    let nodes = &graph.nodes;
    let root = &nodes[graph.entry];
    if root.kind != BlockKind::Try || !root.predecessors.is_empty() {
        return None;
    }
    let &[typed, all] = root.catches.as_slice() else {
        return None;
    };
    let (catch, fallback) = (nodes[typed].wrapped?, nodes[all].wrapped?);
    let start = root.wrapped?;
    let handlers = &nodes[start].catch_handlers;
    let [(first, Some(ty)), (last, None)] = handlers.as_slice() else {
        return None;
    };
    if *first != catch || *last != fallback || nodes[typed].catch_types != [ty.as_str()] {
        return None;
    }
    let (error, finally) = handler(&nodes[fallback])?;
    let final_block = &nodes[finally];
    let [action, Statement::Throw(Value::Variable(rethrow))] = final_block.statements.as_slice()
    else {
        return None;
    };
    if *rethrow != error
        || final_block.catch_source
        || final_block.predecessors != [fallback]
        || final_block.kind != BlockKind::Throw
        || action.used_variables().contains(&error)
    {
        return None;
    }
    let (_, report) = handler(&nodes[catch])?;
    let catch_scope = [(fallback, None)];
    let mut scopes = HashMap::from([
        (graph.entry, handlers.as_slice()),
        (typed, &catch_scope[..]),
    ]);
    let mut plan = Recovery::default();
    let mut definitions = HashMap::<VariableId, Vec<NodeId>>::new();
    for (id, node) in nodes.iter().enumerate().filter(|(_, n)| n.active) {
        for variable in node
            .statements
            .iter()
            .filter_map(Statement::defined_variable)
        {
            definitions.entry(variable).or_default().push(id);
        }
    }
    let mut owners = HashMap::new();
    let mut pending = vec![(start, graph.entry), (report, typed)];
    while let Some((id, scope)) = pending.pop() {
        // A loop latch returns to the try wrapper, not the original header.
        if id == scope && plan.resources.contains_key(&id) {
            continue;
        }
        if let Some(prior) = owners.insert(id, scope) {
            if prior != scope {
                return None;
            }
            continue;
        }
        let node = &nodes[id];
        let expected = scopes[&scope];
        if node.catch_target {
            return None;
        }
        if node.kind == BlockKind::Try {
            let (resource, inner) = resource_loop(graph, id, expected, &definitions)?;
            plan.resources.insert(id, resource);
            scopes.insert(id, inner);
            pending.push((node.wrapped?, id));
            continue;
        }
        if !plan.resources.contains_key(&scope)
            && let Some(end) = cleanup_exit(graph, id, action)
        {
            plan.returns.insert(id, end);
            continue;
        }
        if node.kind == BlockKind::Loop {
            if !inside_or_inert(graph, node.wrapped?, expected) {
                return None;
            }
        } else if !inside_or_inert(graph, id, expected) {
            if let Some(resource) = plan.resources.get(&scope) {
                let follow = nodes[scope].try_follow?;
                let parent = owners[&scope];
                let &[next] = node.successors.as_slice() else {
                    return None;
                };
                if close(node)? != *resource
                    || node.catch_handlers != scopes[&parent]
                    || node.statements != nodes[follow].statements
                {
                    return None;
                }
                plan.closes.insert(id);
                if id == follow {
                    pending.push((next, parent));
                } else {
                    // Only a method exit may close the resource inside a loop.
                    if parent != graph.entry {
                        return None;
                    }
                    plan.returns
                        .insert(next, cleanup_exit(graph, next, action)?);
                }
            } else {
                return None;
            }
            continue;
        }
        if node.successors.is_empty() && node.kind != BlockKind::Throw {
            return None;
        }
        pending.extend(node.successors.iter().map(|&next| (next, scope)));
    }
    if plan.returns.is_empty()
        || plan.returns.values().any(|&end| {
            nodes[end]
                .predecessors
                .iter()
                .any(|id| !plan.returns.contains_key(id))
        })
        || plan.resources.keys().any(|&id| {
            !nodes[id]
                .try_follow
                .is_some_and(|n| plan.closes.contains(&n))
        })
        || plan.resources.iter().any(|(&id, var)| {
            let acquisition = definitions[var][0];
            owners.get(&acquisition) != owners.get(&id)
                || nodes[id]
                    .predecessors
                    .iter()
                    .any(|&pred| pred != acquisition && owners.get(&pred) != Some(&id))
        })
    {
        return None;
    }
    Some((finally, plan))
}

fn handler(node: &Node) -> Option<(VariableId, NodeId)> {
    let ([Statement::MoveException { lhs, .. }], &[next]) =
        (node.statements.as_slice(), node.successors.as_slice())
    else {
        return None;
    };
    (node.catch_target && !node.catch_source && node.predecessors.is_empty())
        .then_some((*lhs, next))
}

fn call(stmt: &Statement) -> Option<&InvokeExpression> {
    let Statement::Assign {
        lhs: None,
        rhs: Value::Invoke(v),
        ..
    } = stmt
    else {
        return None;
    };
    Some(v)
}

// Match the invocation with the exceptional copy, not merely its target.
// Each argument must be evaluated once in order and use the same SSA inputs.
fn cleanup_exit(graph: &Graph, id: NodeId, action: &Statement) -> Option<NodeId> {
    let node = &graph.nodes[id];
    let &[end] = node.successors.as_slice() else {
        return None;
    };
    let ret = &graph.nodes[end];
    let [invoke, Statement::Return(None)] = ret.statements.as_slice() else {
        return None;
    };
    if node.kind != BlockKind::Statement
        || ret.kind != BlockKind::Return
        || node.catch_source
        || node.catch_target
        || ret.catch_source
        || ret.catch_target
    {
        return None;
    }
    let mut normalized = call(invoke)?.clone();
    let mut operands = std::iter::once(&mut normalized.base).chain(normalized.arguments.iter_mut());
    let mut assigned = HashSet::new();
    for stmt in &node.statements {
        let Statement::Assign {
            lhs: Some(var),
            rhs,
            ..
        } = stmt
        else {
            return None;
        };
        let operand = operands.next()?;
        if *operand != Value::Variable(*var)
            || !assigned.insert(*var)
            || !stmt.used_variables().is_disjoint(&assigned)
        {
            return None;
        }
        *operand = rhs.clone();
    }
    if operands.next().is_some() || normalized != *call(action)? {
        return None;
    }
    Some(end)
}

fn close(node: &Node) -> Option<VariableId> {
    let [stmt] = node.statements.as_slice() else {
        return None;
    };
    let invoke = call(stmt)?;
    let Value::Variable(var) = invoke.base else {
        return None;
    };
    (node.kind == BlockKind::Statement
        && invoke.method.name == "close"
        && invoke.method.return_type == "V"
        && invoke.arguments.is_empty()
        && matches!(invoke.kind, InvokeKind::Virtual | InvokeKind::Interface))
    .then_some(var)
}

// Verify both catch-all edges and the precise close/addSuppressed/rethrow
// sequence. A normal exception escaping close must reach the parent region.
fn resource_loop<'a>(
    graph: &'a Graph,
    id: NodeId,
    outer: &Handlers,
    defs: &HashMap<VariableId, Vec<NodeId>>,
) -> Option<(VariableId, &'a Handlers)> {
    let n = &graph.nodes;
    let wrapper = &n[id];
    let body = &n[wrapper.wrapped?];
    let &[catch] = wrapper.catches.as_slice() else {
        return None;
    };
    let handler_id = n[catch].wrapped?;
    let block = &n[handler_id];
    let [
        Statement::MoveException { lhs: caught, .. },
        Statement::Assign {
            lhs: Some(primary),
            rhs: Value::Variable(source),
            ..
        },
    ] = block.statements.as_slice()
    else {
        return None;
    };
    let &[cleanup] = block.successors.as_slice() else {
        return None;
    };
    let protected = &n[cleanup];
    let &[secondary] = protected.catches.as_slice() else {
        return None;
    };
    let close_block = &n[protected.wrapped?];
    let resource = close(close_block)?;
    let target = n[secondary].wrapped?;
    let (error, add) = handler(&n[target])?;
    let [stmt] = n[add].statements.as_slice() else {
        return None;
    };
    let invoke = call(stmt)?;
    let throw = protected.try_follow?;
    let head = &n[body.wrapped?];
    if body.kind != BlockKind::Loop
        || body.loop_follow != wrapper.try_follow
        || head.catch_handlers != [(handler_id, None)]
        || !block.predecessors.is_empty()
        || block.catch_source
        || caught != source
        || close_block.catch_handlers != [(target, None)]
        || close_block.successors != [throw]
        || close_block.statements != n[wrapper.try_follow?].statements
        || invoke.method.class != "Ljava/lang/Throwable;"
        || invoke.method.name != "addSuppressed"
        || invoke.kind != InvokeKind::Virtual
        || invoke.method.parameters != ["Ljava/lang/Throwable;"]
        || invoke.method.return_type != "V"
        || error == *primary
        || invoke.base != Value::Variable(*primary)
        || invoke.arguments != [Value::Variable(error)]
        || n[add].catch_handlers != outer
        || n[add].successors != [throw]
        || n[throw].catch_handlers != outer
        || n[throw].statements != [Statement::Throw(Value::Variable(*primary))]
    {
        return None;
    }
    // try (resource) is nullable; require unconditional direct construction
    // and a single SSA definition before the loop to justify that difference.
    let &[acquisition] = defs.get(&resource)?.as_slice() else {
        return None;
    };
    let acquire = &n[acquisition];
    let Statement::Assign {
        lhs: Some(dst),
        rhs: Value::Invoke(init),
        ..
    } = acquire.statements.last()?
    else {
        return None;
    };
    if *dst != resource
        || acquire.successors != [id]
        || init.method.name != "<init>"
        || !matches!(init.base, Value::NewInstance { .. })
    {
        return None;
    }
    Some((resource, &head.catch_handlers))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::opcode::{LoweredBlock, LoweredMethod};
    use crate::ir::{AssignKind, MethodReference};

    fn example(same_action: bool, protect_report: bool) -> Graph {
        use BlockKind::{Return, Statement as Code, Throw};
        let v = VariableId::Version;
        let invoke = |receiver, name: &str| Statement::Assign {
            lhs: None,
            kind: AssignKind::Normal,
            rhs: Value::Invoke(Box::new(InvokeExpression {
                kind: InvokeKind::Virtual,
                base: Value::Variable(v(receiver)),
                method: MethodReference {
                    class: "LTest;".into(),
                    name: name.into(),
                    parameters: vec![],
                    return_type: "V".into(),
                },
                arguments: vec![],
            })),
        };
        let capture = |src| Statement::Assign {
            lhs: Some(v(2)),
            kind: AssignKind::Move,
            rhs: Value::Variable(v(src)),
        };
        let exception = |id| Statement::MoveException {
            lhs: v(id),
            ty: None,
        };
        let mut blocks = Vec::new();
        let mut push = |kind, statements, successors, handlers: Vec<(usize, Option<String>)>| {
            let start = blocks.len() as u32;
            blocks.push(LoweredBlock {
                start,
                end: start + 1,
                kind,
                statements,
                predecessors: vec![],
                successors,
                exception_successors: handlers.iter().map(|h| h.0).collect(),
                exception_handlers: handlers,
                branch_true: None,
                branch_false: None,
                exception: None,
            });
        };
        push(
            Code,
            vec![invoke(1, "run")],
            vec![1],
            vec![(3, Some("Ljava/lang/Exception;".into())), (6, None)],
        );
        push(Code, vec![capture(1)], vec![2], vec![]);
        push(
            Return,
            vec![invoke(2, "done"), Statement::Return(None)],
            vec![],
            vec![],
        );
        push(Code, vec![exception(3)], vec![4], vec![]);
        push(
            Code,
            vec![invoke(3, "report")],
            vec![5],
            if protect_report {
                vec![(6, None)]
            } else {
                vec![]
            },
        );
        push(
            Code,
            vec![capture(if same_action { 1 } else { 4 })],
            vec![2],
            vec![],
        );
        push(Code, vec![exception(5)], vec![7], vec![]);
        push(
            Throw,
            vec![invoke(1, "done"), Statement::Throw(Value::Variable(v(5)))],
            vec![],
            vec![],
        );
        let mut graph = Graph::from_lowered(LoweredMethod {
            blocks,
            variables: Default::default(),
        });
        super::super::identify_structures(&mut graph);
        graph
    }

    #[test]
    fn finally_requires_matching_exits_and_protected_report() {
        let g = example(true, true);
        let root = &g.nodes[g.entry];
        assert_eq!(root.finally_body, Some(7));
        assert_eq!(root.catches.len(), 1);
        assert_eq!(g.nodes[7].statements.len(), 1);
        for exit in [1, 5] {
            assert_eq!(g.nodes[exit].statements, [Statement::Return(None)]);
        }
        for g in [example(false, true), example(true, false)] {
            assert_eq!(g.nodes[g.entry].finally_body, None);
            assert_eq!(g.nodes[7].statements.len(), 2);
            assert!(g.nodes[2].active);
        }
    }
}

use crate::graph::{ConditionTree, Graph, LoopKind, NodeId};
use crate::ir::opcode::BlockKind;
use crate::ir::{
    AssignKind, BinaryExpression, BinaryOp, Constant, ConstantValue, FieldReference, InvokeKind, MethodReference,
    Statement, UnaryOp, Value, VariableId,
};
use crate::types::{descriptor_to_java, descriptor_to_java_enhanced};

mod resume;
mod dispatch;
mod enum_switch;
mod invocation;
use invocation::Position;
mod typed_handler;
#[path = "access_bridge/inline.rs"]
mod inline_access;
pub(crate) use dispatch::DispatchPlan;

#[derive(Clone, Debug, PartialEq, Eq, Hash)]
pub enum MemberKind {
    Method,
    Field,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MemberReference {
    pub start: usize,
    pub end: usize,
    pub kind: MemberKind,
    pub class: String,
    pub name: String,
    pub descriptor: String,
    pub declaration: bool,
    pub synthetic: bool,
}

#[derive(Debug, Default, PartialEq, Eq)]
pub struct SourceOutput {
    pub source: String,
    pub member_references: Vec<MemberReference>,
    pub projections: std::collections::BTreeSet<&'static str>,
}

impl SourceOutput {
    pub fn append(&mut self, mut other: Self) {
        let base = self.source.len();
        for reference in &mut other.member_references {
            reference.start += base;
            reference.end += base;
        }
        self.source.push_str(&other.source);
        self.member_references.extend(other.member_references);
        self.projections.extend(other.projections);
    }
}

pub struct MethodWriter<'a> {
    graph: &'a Graph,
    dex: Option<&'a crate::dex::DexFile<'a>>,
    method_idx: Option<u32>,
    bridges:Option<&'a crate::value_bridge::Bridges>,
    contracts:Option<&'a crate::decompiler::InheritedContracts>,
    closed_adapters:Option<&'a std::collections::HashSet<String>>,
    exact_calls: Option<&'a mut crate::decompiler::exact_calls::ExactCalls>,
    callback_parameters: Vec<VariableId>,
    debug: bool,
    enhanced: bool,
    output: SourceOutput,
    declared: Vec<bool>,
    visited: Vec<bool>,
    conditions: Vec<Option<ConditionTree>>,
    negated_condition_leaves: Vec<bool>,
    indentation: usize,
    loop_follow: Vec<Option<NodeId>>,
    continue_header: Option<NodeId>,
    labeled_loops: Vec<NodeId>,
    dispatch_join: Option<NodeId>,
    constructor_condition: Option<(VariableId,NodeId,bool)>,
    consumed_init: Option<NodeId>,
    if_follow: Vec<Option<NodeId>>,
    switch_follow: Vec<Option<NodeId>>,
    latch_node: Vec<Option<NodeId>>,
    try_follow: Vec<Option<NodeId>>,
    next_case: Option<NodeId>,
    need_break: bool,
    constructor: bool,
    first_delegation: Option<usize>,
    leading_checks: usize,
    delegation_end: Option<usize>,
    current_class: &'a str,
    nested_root: Option<&'a str>,
    initializer: bool,
    return_type: &'a str,
    generic_return: Option<&'a str>,
    deferred_declarations: String,
    // Source offsets identify active lexical blocks. A sibling can have the
    // same indentation as a prior declaration without inheriting its scope.
    scope_starts: Vec<usize>,
    local_sites: std::collections::HashMap<VariableId, (usize, usize, usize)>,
    escaped_sites: Vec<(usize, usize)>,
    pending_for_init: Option<(NodeId, VariableId, Value)>,
    skipped_for_step: Option<(NodeId, usize)>,
    pending_foreach_init: Option<(NodeId, VariableId, Value)>,
    in_else_if: bool,
}

impl<'a> MethodWriter<'a> {
    pub fn new(graph: &'a Graph, current_class: &'a str, constructor: bool) -> Self {
        let conditions = graph
            .nodes
            .iter()
            .map(|node| node.condition.clone())
            .collect();
        Self::with_conditions(
            graph,
            current_class,
            constructor,
            conditions,
            SourceOutput::default(),
            false,
            false,
        )
    }

    pub(crate) fn new_moving_conditions(
        graph: &'a mut Graph,
        current_class: &'a str,
        constructor: bool,
        output: SourceOutput,
        debug: bool,
        enhanced: bool,
    ) -> Self {
        let conditions = graph
            .nodes
            .iter_mut()
            .map(|node| node.condition.take())
            .collect();
        Self::with_conditions(
            graph,
            current_class,
            constructor,
            conditions,
            output,
            debug,
            enhanced,
        )
    }

    fn with_conditions(
        graph: &'a Graph,
        current_class: &'a str,
        constructor: bool,
        conditions: Vec<Option<ConditionTree>>,
        output: SourceOutput,
        debug: bool,
        enhanced: bool,
    ) -> Self {
        Self {
            graph,
            debug,
            enhanced,
            output,
            declared: {
                let mut declared = vec![false; graph.variables.dense_len()];
                for variable in graph.variables.parameter_ids() {
                    declared[graph.variables.dense_index(variable).expect("known parameter")] = true;
                }
                declared
            },
            visited: vec![false; graph.nodes.len()],
            conditions,
            negated_condition_leaves: vec![false; graph.nodes.len()],
            indentation: 4,
            loop_follow: vec![None],
            continue_header: None,
            labeled_loops: Vec::new(),
            dispatch_join: None,
            constructor_condition: None,
            consumed_init: None,
            if_follow: vec![None],
            switch_follow: vec![None],
            latch_node: vec![None],
            try_follow: vec![None],
            next_case: None,
            need_break: true,
            constructor,
            current_class,
            first_delegation: None,
            leading_checks: 0,
            delegation_end: None,
            nested_root: None,
            dex: None,
            method_idx: None,
            bridges:None,
            contracts:None,
            closed_adapters:None,
            exact_calls: None,
            callback_parameters: Vec::new(),
            initializer: false,
            return_type: "",
            generic_return: None,
            deferred_declarations: String::new(),
            scope_starts: Vec::new(),
            local_sites: Default::default(),
            escaped_sites: Vec::new(),
            pending_for_init: None,
            skipped_for_step: None,
            pending_foreach_init: None,
            in_else_if: false,
        }
    }

    pub(crate) fn with_closed_adapters(mut self, adapters:&'a std::collections::HashSet<String>) -> Self {
        self.closed_adapters=Some(adapters);
        self
    }

    pub(crate) fn with_exact_calls(mut self, exact: Option<&'a mut crate::decompiler::exact_calls::ExactCalls>) -> Self {
        self.exact_calls = exact;
        self
    }

    pub(crate) fn with_contracts(mut self, contracts:&'a crate::decompiler::InheritedContracts) -> Self {
        self.contracts = Some(contracts);
        self
    }

    pub(crate) fn with_nested_root(mut self, root: Option<&'a str>) -> Self {
        self.nested_root = root;
        self
    }

    pub(crate) fn with_method_context(mut self, initializer: bool, erased: &'a str, generic: Option<&'a str>) -> Self {
        self.initializer = initializer;
        self.return_type = erased;
        self.generic_return = generic;
        self
    }

    pub(crate) fn with_dex(
        mut self,
        dex: &'a crate::dex::DexFile<'a>,
        method_idx: u32,
        parents: &crate::constructor::ParentIndex,
        bridges:&'a crate::value_bridge::Bridges,
    ) -> Self {
        self.bridges=Some(bridges);
        self.dex = Some(dex);
        self.method_idx = Some(method_idx);
        if self.enhanced && self.constructor {
            self.first_delegation = self.delegation_index(|method, captures| {
                transparent_parent(dex, self.current_class, method, captures, parents)
                    .unwrap_or(false)
            });
            if self.first_delegation.is_none()
                && let Some(index) = crate::constructor::checked_prefix(dex,self.current_class,self.graph)
            {
                self.leading_checks = index;
                self.first_delegation = Some(index);
            }
        }
        self
    }

    fn delegation_index(&self, can_cross: impl FnOnce(&MethodReference, &[Statement]) -> bool) -> Option<usize> {
        let entry = &self.graph.nodes[self.graph.entry];
        if !matches!(entry.kind, BlockKind::Statement | BlockKind::Return)
            || entry.catch_source || entry.catch_target || !entry.catch_successors.is_empty()
            || !entry.predecessors.is_empty()
        {
            return None;
        }
        let parameter = |value: &Value| matches!(value, Value::Variable(id)
            if self.graph.variables.is_declared(*id) && !self.is_this(value)
                && !self.graph.variables.is_super(*id));
        for (index, stmt) in entry.statements.iter().enumerate() {
            match stmt {
                Statement::InstancePut(store) if self.is_this(&store.object)
                    && store.field.class.as_ref() == self.current_class && parameter(&store.value) => {}
                Statement::Assign { lhs: None, rhs: Value::Invoke(call), .. }
                    if call.kind == InvokeKind::Direct && call.method.name == "<init>"
                        && call.method.return_type == "V" && self.is_this(&call.base) => {
                    // Moving past declarations alone does not reorder executable code.
                    if index == 0 { return Some(0); }
                    return (call.method.class != self.current_class
                        && call.arguments.iter().all(|v| parameter(v)
                            || matches!(v, Value::Constant(Constant { value: ConstantValue::Integer { .. } })))
                        && can_cross(&call.method, &entry.statements[..index])).then_some(index);
                }
                _ => return None,
            }
        }
        None
    }

    pub fn write_body(self) -> SourceOutput {
        self.write_body_with_dispatch(None)
    }

    pub(crate) fn write_body_with_dispatch(mut self, dispatch: Option<DispatchPlan>) -> SourceOutput {
        self.write("\n");
        self.write_indent();
        self.write("{\n");
        self.indentation += 4;
        let body_start = self.output.source.len();
        let first_link = self.output.member_references.len();
        if let Some(plan) = dispatch {
            self.write_dispatch(plan);
        } else if self.write_virtual_callback().is_none() {
            self.visit_node(self.graph.entry);
        }
        // A DEX register may outlive a Java try or loop block. Move only the
        // declaration, never its initializer, then rebase the UTF-8 link spans.
        if !self.escaped_sites.is_empty() {
            self.escaped_sites.sort_unstable();
            let mut start = body_start;
            let mut body = String::new();
            let mut removed = 0;
            let mut spans = self.output.member_references[first_link..].iter_mut().peekable();
            for (lo, hi) in self.escaped_sites.iter().copied() {
                body.push_str(&self.output.source[start..lo]);
                start = hi;
                while spans.peek().is_some_and(|r| r.start < hi) {
                    let link = spans.next().unwrap();
                    link.start -= removed;
                    link.end -= removed;
                }
                removed += hi - lo;
            }
            for link in spans {
                link.start -= removed;
                link.end -= removed;
            }
            body.push_str(&self.output.source[start..]);
            self.output.source.truncate(body_start);
            self.output.source.push_str(&body);
        }
        if !self.deferred_declarations.is_empty() {
            // A delegating constructor call must precede local declarations.
            let mut pos = body_start;
            let body = &self.output.source[pos..];
            if let Some(end) = self.delegation_end {
                pos = end;
            } else if self.constructor && (body.starts_with("        super(") || body.starts_with("        this("))
                && let Some(end) = body.find(";\n")
            {
                pos += end + 2;
            }
            self.output.source.insert_str(pos, &self.deferred_declarations);
            for link in &mut self.output.member_references[first_link..] {
                if link.start >= pos {
                    link.start += self.deferred_declarations.len();
                    link.end += self.deferred_declarations.len();
                }
            }
        }
        // A final top-level void return is implicit and illegal in static
        // initializers. Do not touch nested or early returns.
        const TAIL: &str = "\n        return;\n";
        if self.output.source.ends_with(TAIL) {
            self.output.source.truncate(self.output.source.len() - TAIL.len() + 1);
        }
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        self.output
    }

    fn can_visit_node(&self, node: NodeId) -> bool {
        if let Some(join) = self.dispatch_join {
            return node != join && (!self.visited[node] || self.graph.nodes[node].kind == BlockKind::Statement);
        }
        !self.if_follow
            .last()
            .into_iter()
            .chain(self.switch_follow.last())
            .chain(self.loop_follow.last())
            .chain(self.latch_node.last())
            .chain(self.try_follow.last())
            .any(|follow| *follow == Some(node))
            && (self.graph.nodes[node].kind == BlockKind::Return || !self.visited[node])
    }

    fn visit_scoped(&mut self, node: NodeId) {
        self.scope_starts.push(self.output.source.len());
        self.visit_node(node);
        self.scope_starts.pop();
    }

    fn visit_node(&mut self, node: NodeId) {
        if !self.can_visit_node(node) {
            return;
        }
        self.visited[node] = true;
        if node == self.graph.entry && let Some(index) = self.first_delegation {
            self.write_statement(&self.graph.nodes[node].statements[index]);
            self.delegation_end = Some(self.output.source.len());
        }
        let declarations = self.graph.nodes[node].declarations.clone();
        for variable in declarations {
            if self.enhanced && self.should_defer_declaration(node, variable) {
                continue;
            }
            self.write_declaration(variable);
        }

        match self.graph.nodes[node].kind {
            BlockKind::Statement => self.visit_statement_node(node),
            BlockKind::Return => {
                self.need_break = false;
                self.visit_statements(node);
            }
            BlockKind::Throw => self.visit_statements(node),
            BlockKind::Condition | BlockKind::ShortCircuit => {
                if let Some(joins) = self.resume_joins(node) {
                    self.write_resumptions(node, joins);
                } else if let Some(join) = self.dispatch_exit(node) {
                    self.dispatch_join = Some(join);
                    self.visit_condition_node(node);
                    self.dispatch_join = None;
                    self.visit_node(join);
                } else {
                    self.visit_condition_node(node);
                }
            }
            BlockKind::Switch => self.visit_switch_node(node),
            BlockKind::Loop => self.visit_loop_node(node),
            BlockKind::Try => self.visit_try_node(node),
            BlockKind::Catch => self.visit_catch_node(node, None),
        }
    }

    // D8 can share a suffix of case assignments across several switches
    // and their enclosing ifs. A local if_follow in that suffix is not a
    // postdominator. Only expand acyclic trees with linear shared tails,
    // one common exit and no entry from outside the dispatch.
    fn dispatch_exit(&self, root: NodeId) -> Option<NodeId> {
        if !self.enhanced || self.dispatch_join.is_some() || self.in_else_if {
            return None;
        }
        let nodes = &self.graph.nodes;
        let join = nodes[root].if_follow?;
        if nodes[join].predecessors.len() < 2 || self.visited[join] {
            return None;
        }
        let mut seen = std::collections::HashSet::new();
        let mut stack = vec![root];
        let mut switch = false;
        let mut shared = false;
        while let Some(id) = stack.pop() {
            if id == join || !seen.insert(id) {
                continue;
            }
            let n = &nodes[id];
            if (id != root && !self.can_visit_node(id))
                || n.catch_source
                || n.catch_target
                || n.successors.is_empty()
                || n.successors.iter().any(|&s| nodes[s].rpo <= n.rpo)
            {
                return None;
            }
            if id != root && n.predecessors.len() > 1 {
                shared = true;
                let mut tail = id;
                while tail != join {
                    let step = &nodes[tail];
                    let [next] = step.successors.as_slice() else {
                        return None;
                    };
                    if step.kind != BlockKind::Statement
                        || !step.declarations.is_empty()
                        || nodes[*next].rpo <= step.rpo
                    {
                        return None;
                    }
                    tail = *next;
                }
            }
            match n.kind {
                BlockKind::Condition | BlockKind::ShortCircuit if n.successors.len() == 2 => {}
                BlockKind::Switch if n.switch_default.is_some() => switch = true,
                BlockKind::Statement if n.successors.len() == 1 => {}
                _ => return None,
            }
            stack.extend(&n.successors);
        }
        (shared
            && switch
            && seen.iter().all(|&id| {
                id == root
                    || nodes[id]
                        .predecessors
                        .iter()
                        .all(|pred| seen.contains(pred))
            }))
        .then_some(join)
    }

    fn should_defer_declaration(&self, node: NodeId, variable: VariableId) -> bool {
        let block = &self.graph.nodes[node];
        if block.kind == BlockKind::Statement
            && let Some(Statement::Assign {
                lhs: Some(init_var),
                kind,
                ..
            }) = block.statements.last()
            && *init_var == variable
            && *kind != AssignKind::MoveResult
            && let [loop_succ] = block.successors.as_slice()
            && !self.visited[*loop_succ]
            && self.graph.nodes[*loop_succ].kind == BlockKind::Loop
            && self.graph.nodes[*loop_succ].loop_kind == LoopKind::PreTest
            && self.graph.nodes[*loop_succ].declarations.is_empty()
            && let Some(wrapped) = self.graph.nodes[*loop_succ].wrapped
            && self
                .detect_for_loop_step(*loop_succ, wrapped, *init_var)
                .is_some()
            && !block.statements[..block.statements.len() - 1]
                .iter()
                .any(|s| {
                    let mut v = Vec::new();
                    s.collect_used_variables_vec(&mut v);
                    v.contains(&variable) || s.defined_variable() == Some(variable)
                })
        {
            return true;
        }
        if block.kind == BlockKind::Statement
            && let [cond_succ] = block.successors.as_slice()
            && !self.visited[*cond_succ]
            && self.graph.nodes[*cond_succ].declarations.is_empty()
            && self.is_ternary_condition_for_var(*cond_succ, variable)
            && !block.statements.iter().any(|s| {
                let mut v = Vec::new();
                s.collect_used_variables_vec(&mut v);
                v.contains(&variable) || s.defined_variable() == Some(variable)
            })
        {
            return true;
        }
        if self.is_ternary_condition_for_var(node, variable)
            && !block.statements.iter().any(|s| {
                let mut v = Vec::new();
                s.collect_used_variables_vec(&mut v);
                v.contains(&variable) || s.defined_variable() == Some(variable)
            })
        {
            return true;
        }
        false
    }

    fn is_ternary_condition_for_var(&self, node: NodeId, variable: VariableId) -> bool {
        let block = &self.graph.nodes[node];
        if !matches!(block.kind, BlockKind::Condition | BlockKind::ShortCircuit) {
            return false;
        }
        let Some(follow) = block.if_follow else {
            return false;
        };
        let mut true_branch = block.branch_true;
        let mut false_branch = block.branch_false;
        if true_branch == Some(follow)
            || true_branch == self.next_case
            || true_branch.is_some_and(|target| block.rpo > self.graph.nodes[target].rpo)
        {
            std::mem::swap(&mut true_branch, &mut false_branch);
        }
        if let (Some(t_node), Some(f_node)) = (true_branch, false_branch)
            && t_node != follow
            && f_node != follow
            && !self.visited[t_node]
            && !self.visited[f_node]
            && self.ternary_assign_target(t_node, f_node, follow) == Some(variable)
        {
            return true;
        }
        false
    }

    fn ternary_assign_target(
        &self,
        true_node: NodeId,
        false_node: NodeId,
        follow: NodeId,
    ) -> Option<VariableId> {
        let t_block = &self.graph.nodes[true_node];
        let f_block = &self.graph.nodes[false_node];
        if t_block.kind != BlockKind::Statement
            || f_block.kind != BlockKind::Statement
            || t_block.successors.as_slice() != [follow]
            || f_block.successors.as_slice() != [follow]
            || !t_block.declarations.is_empty()
            || !f_block.declarations.is_empty()
            || t_block.statements.len() != 1
            || f_block.statements.len() != 1
        {
            return None;
        }
        let (
            Statement::Assign {
                lhs: Some(t_lhs),
                rhs: t_rhs,
                ..
            },
            Statement::Assign {
                lhs: Some(f_lhs),
                rhs: f_rhs,
                ..
            },
        ) = (&t_block.statements[0], &f_block.statements[0])
        else {
            return None;
        };
        if t_lhs != f_lhs
            || (self.enhanced && promotes_boxed_numbers(t_rhs, f_rhs, self.graph))
            || matches!(t_rhs, Value::Variable(VariableId::Temporary(_)))
            || matches!(f_rhs, Value::Variable(VariableId::Temporary(_)))
            || self.should_skip_constructor(t_rhs)
            || self.should_skip_constructor(f_rhs)
            || is_void_super_invoke(t_rhs)
            || is_void_super_invoke(f_rhs)
        {
            return None;
        }
        Some(*t_lhs)
    }

    // Try wrapping redirects back edges to the region entry, not the
    // actual loop. Only unwrap an entry that performs no work itself.
    fn loop_target(&self, target: NodeId) -> NodeId {
        let block = &self.graph.nodes[target];
        if block.kind == BlockKind::Try && block.declarations.is_empty()
            && block.statements.is_empty() && block.successors.as_slice() == block.wrapped.as_slice()
        {
            return block.wrapped.unwrap_or(target);
        }
        target
    }

    fn outer_continue(&self, target: NodeId) -> Option<NodeId> {
        let head = self.loop_target(target);
        (Some(head) != self.continue_header && self.labeled_loops.contains(&head)).then_some(head)
    }

    fn visit_loop_node(&mut self, node: NodeId) {
        let loop_node = &self.graph.nodes[node];
        if self.debug {
            eprintln!(
                "[radguard-debug] writer loop node={} kind={:?} wrapped={:?} latch={:?} follow={:?} branches=({:?},{:?})",
                node,
                loop_node.loop_kind,
                loop_node.wrapped,
                loop_node.latch,
                loop_node.loop_follow,
                loop_node.branch_true,
                loop_node.branch_false
            );
        }
        let follow = loop_node.loop_follow;
        let wrapped = loop_node.wrapped.expect("loop wrapper has a condition");
        let mut true_branch = loop_node.branch_true;
        let mut false_branch = loop_node.branch_false;
        let mut negate = false;

        // A nested while/do-loop has no step of its own. Preserve the outer
        // for-loop's consumed step until its latch is visited after this loop.
        let saved_skipped_step = self.skipped_for_step.take();
        let labeled = self.enhanced && loop_node.loop_kind == LoopKind::Endless
            && loop_node.loop_nodes.iter().any(|&inner| {
                inner != node && self.graph.nodes[inner].kind == BlockKind::Loop
                    && self.graph.nodes[inner].loop_nodes.iter().any(|&src|
                        self.graph.nodes[src].successors.iter().any(|&dst| self.loop_target(dst) == node))
            });
        if labeled {
            self.labeled_loops.push(node);
            self.write_indent();
            self.write(&format!("loop{node}:\n"));
        }
        let outer_header = self.continue_header;
        self.continue_header = matches!(loop_node.loop_kind, LoopKind::Endless | LoopKind::PreTest).then_some(node);
        self.scope_starts.push(self.output.source.len());
        match loop_node.loop_kind {
            LoopKind::PreTest => {
                if true_branch == follow {
                    negate = true;
                    std::mem::swap(&mut true_branch, &mut false_branch);
                }
                let foreach_header = if self.enhanced {
                    self.pending_foreach_init
                        .take()
                        .and_then(|(target_loop, iter_var, iterable_val)| {
                            if target_loop == node
                                && let Some(body_node) = true_branch
                                && let Some((elem_var, elem_ty_desc)) = self.detect_foreach_loop(
                                    node,
                                    wrapped,
                                    negate,
                                    body_node,
                                    iter_var,
                                )
                            {
                                Some((body_node, elem_var, elem_ty_desc, iterable_val))
                            } else {
                                None
                            }
                        })
                } else {
                    None
                };
                let for_header = if self.enhanced && foreach_header.is_none() {
                    self.pending_for_init.take().and_then(|(target_loop, init_var, init_rhs)| {
                        if target_loop == node {
                            self.detect_for_loop_step(node, wrapped, init_var)
                                .map(|(latch, step_idx, step_rhs)| {
                                    (init_var, init_rhs, latch, step_idx, step_rhs)
                                })
                        } else {
                            None
                        }
                    })
                } else {
                    self.pending_for_init = None;
                    None
                };
                if let Some((body_node, elem_var, elem_ty_desc, iterable_val)) = foreach_header {
                    self.write_indent();
                    self.write("for (");
                    self.mark_declared(elem_var);
                    // A local Iterable may have lost its type arguments. Retain
                    // the actual check-cast rather than assume a typed iterator.
                    let cast = matches!(self.graph.nodes[body_node].statements.first(),
                        Some(Statement::Assign { rhs: Value::CheckCast(_), .. }));
                    let item = format!("item{body_node}");
                    if cast {
                        self.write("java.lang.Object ");
                        self.write(&item);
                    } else {
                        self.write(&self.format_descriptor(&elem_ty_desc));
                        self.write(" ");
                        self.write_variable_name(elem_var);
                    }
                    self.write(" : ");
                    self.write_value(&iterable_val);
                    self.write(") {\n");
                    if cast {
                        self.indentation += 4;
                        self.write_indent();
                        let ty = self.format_descriptor(&elem_ty_desc);
                        self.write(&ty);
                        self.write(" ");
                        self.write_variable_name(elem_var);
                        self.write(&format!(" = ({ty}) {item};\n"));
                        self.indentation -= 4;
                    }
                    self.skipped_for_step = Some((body_node, 0));
                } else if let Some((init_var, init_rhs, latch, step_idx, step_rhs)) = for_header {
                    self.write_indent();
                    self.write("for (");
                    self.write_variable(init_var);
                    self.write(" = ");
                    self.write_value(&init_rhs);
                    self.write("; ");
                    self.write_condition(wrapped, negate);
                    self.write("; ");
                    self.write_for_step(init_var, &step_rhs);
                    self.write(") {\n");
                    self.skipped_for_step = Some((latch, step_idx));
                } else {
                    self.write_indent();
                    self.write("while (");
                    self.write_condition(wrapped, negate);
                    self.write(") {\n");
                }
            }
            LoopKind::PostTest => {
                self.write_indent();
                self.write("do {\n");
                self.latch_node.push(loop_node.latch);
            }
            LoopKind::Endless | LoopKind::None => {
                self.write_indent();
                self.write("while(true) {\n");
            }
        }

        self.indentation += 4;
        self.loop_follow.push(follow);
        if loop_node.loop_kind == LoopKind::PreTest {
            if let Some(target) = true_branch {
                self.visit_node(target);
            }
        } else {
            self.visit_node(wrapped);
        }
        self.loop_follow.pop();
        self.indentation -= 4;
        self.skipped_for_step = saved_skipped_step;

        match loop_node.loop_kind {
            LoopKind::PreTest => {
                self.scope_starts.pop();
                self.write_indent();
                self.write("}\n");
            }
            LoopKind::PostTest => {
                self.scope_starts.pop();
                self.latch_node.pop();
                self.write_indent();
                self.write("} while(");
                if let Some(latch) = loop_node.latch {
                    self.write_wrapped_condition(latch, false);
                }
                self.write(");\n");
            }
            LoopKind::Endless | LoopKind::None => {
                if let Some(latch) = loop_node.latch {
                    self.indentation += 4;
                    self.visit_node(latch);
                    self.indentation -= 4;
                }
                self.scope_starts.pop();
                self.write_indent();
                self.write("}\n");
            }
        }
        self.continue_header = outer_header;
        if labeled {
            self.labeled_loops.pop();
        }
        if let Some(follow) = follow {
            self.visit_node(follow);
        }
    }

    fn visit_condition_node(&mut self, node: NodeId) {
        let condition = &self.graph.nodes[node];
        if self.debug {
            eprintln!(
                "[radguard-debug] writer condition node={} follow={:?} branches=({:?},{:?}) statements={:?}",
                node,
                condition.if_follow,
                condition.branch_true,
                condition.branch_false,
                condition.statements
            );
        }
        let follow = self.dispatch_join.or(condition.if_follow);
        let mut true_branch = condition.branch_true;
        let mut false_branch = condition.branch_false;
        let mut negate = false;

        let is_else_if = self.in_else_if;
        self.in_else_if = false;
        let write_if_prefix = |writer: &mut Self| {
            if !is_else_if {
                writer.write_indent();
            }
            writer.write("if (");
        };

        if true_branch == false_branch {
            if is_else_if {
                self.write("{\n");
                self.scope_starts.push(self.output.source.len());
                self.indentation += 4;
            }
            self.write_indent();
            self.write("// Both branches of the condition point to the same code.\n");
            self.write_indent();
            self.write("// if (");
            self.write_condition(node, false);
            self.write(") {\n");
            self.indentation += 4;
            if let Some(target) = true_branch {
                self.visit_node(target);
            }
            self.indentation -= 4;
            self.write_indent();
            self.write("// }\n");
            if is_else_if {
                self.scope_starts.pop();
                self.indentation -= 4;
                self.write_indent();
                self.write("}\n");
            }
            return;
        }
        // Falling through to a do-while latch on this edge can read a
        // variable that is assigned only on the other branch.
        if let Some((header, inverted, next)) = true_branch.and_then(|t| self.outer_continue(t))
            .map(|h| (h, false, false_branch))
            .or_else(|| false_branch.and_then(|t| self.outer_continue(t)).map(|h| (h, true, true_branch)))
        {
            write_if_prefix(self);
            self.write_condition(node, inverted);
            self.write(") {\n");
            self.indentation += 4;
            self.write_indent();
            self.write(&format!("continue loop{header};\n"));
            self.indentation -= 4;
            self.write_indent();
            self.write("}\n");
            if let Some(next) = next {
                if let Some(other) = self.outer_continue(next) {
                    self.write_indent();
                    self.write(&format!("continue loop{other};\n"));
                } else if self.loop_follow.last() == Some(&Some(next)) {
                    self.write_indent();
                    self.write("break;\n");
                } else {
                    self.visit_node(next);
                }
            }
            return;
        }
        if self.enhanced && let Some(header) = self.continue_header
            && (true_branch == Some(header) || false_branch == Some(header))
            && let Some(join) = follow
            && join != header && !self.graph.nodes[header].loop_nodes.contains(&join)
            && self.skipped_for_step.is_none()
        {
            let inverted = false_branch == Some(header);
            write_if_prefix(self);
            self.write_condition(node, inverted);
            self.write(") {\n");
            self.indentation += 4;
            self.write_indent();
            self.write("continue;\n");
            self.indentation -= 4;
            self.write_indent();
            self.write("}\n");
            if let Some(next) = if inverted {true_branch} else {false_branch} {
                self.visit_node(next);
            }
            return;
        }
        if false_branch == *self.loop_follow.last().unwrap_or(&None) {
            negate = true;
            std::mem::swap(&mut true_branch, &mut false_branch);
        }
        let loop_follow = *self.loop_follow.last().unwrap_or(&None);
        if loop_follow == true_branch || loop_follow == false_branch {
            write_if_prefix(self);
            self.write_condition(node, negate);
            self.write(") {\n");
            self.indentation += 4;
            self.write_indent();
            self.write("break;\n");
            self.indentation -= 4;
            self.write_indent();
            self.write("}\n");
            if let Some(target) = false_branch {
                self.visit_node(target);
            }
            return;
        }

        if let Some(follow) = follow {
            if true_branch == Some(follow)
                || true_branch == self.next_case
                || true_branch.is_some_and(|target| condition.rpo > self.graph.nodes[target].rpo)
            {
                negate = !negate;
                std::mem::swap(&mut true_branch, &mut false_branch);
            }
            if self.enhanced
                && self.dispatch_join.is_none()
                && !is_else_if
                && let (Some(t_node), Some(f_node)) = (true_branch, false_branch)
                && t_node != follow
                && f_node != follow
                && !self.visited[t_node]
                && !self.visited[f_node]
                && self.try_write_ternary_assign(node, negate, t_node, f_node, follow)
            {
                self.visited[t_node] = true;
                self.visited[f_node] = true;
                self.visit_node(follow);
                return;
            }
            let shared = |target| self.shared_tail(node, target, Some(follow));

            let repeat_true = true_branch.and_then(shared);
            let repeat_false = false_branch.and_then(shared);
            self.if_follow.push(Some(follow));
            if let Some(target) = true_branch {
                write_if_prefix(self);
                self.write_condition(node, negate);
                self.write(") {\n");
                self.indentation += 4;
                self.visit_arm(target, repeat_true);
                self.indentation -= 4;
            }
            let is_else = true_branch != Some(follow) && false_branch != Some(follow);
            if is_else
                && false_branch.is_some_and(|target| !self.visited[target] || repeat_false.is_some() || self.dispatch_join.is_some())
            {
                let f_target = false_branch.expect("checked branch");
                if self.enhanced && self.can_chain_else_if(f_target, Some(follow)) {
                    self.write_indent();
                    self.write("} else ");
                    self.in_else_if = true;
                    self.visit_node(f_target);
                    self.if_follow.pop();
                    if !self.visited[follow] {
                        self.visit_node(follow);
                    }
                    return;
                }
                self.write_indent();
                self.write("} else {\n");
                self.indentation += 4;
                self.visit_arm(f_target, repeat_false);
                self.indentation -= 4;
            }
            self.if_follow.pop();
            self.write_indent();
            self.write("}\n");
            self.visit_node(follow);
        } else {
            if self.enhanced
                && !is_else_if
                && let (Some(t_node), Some(f_node)) = (true_branch, false_branch)
                && self.try_write_ternary_return(node, negate, t_node, f_node)
            {
                self.visited[t_node] = true;
                self.visited[f_node] = true;
                return;
            }
            write_if_prefix(self);
            self.write_condition(node, negate);
            self.write(") {\n");
            self.indentation += 4;
            if let Some(target) = true_branch {
                self.visit_arm(target, self.shared_tail(node, target, None));
            }
            self.indentation -= 4;
            if let Some(f_target) = false_branch
                && self.enhanced
                && self.can_chain_else_if(f_target, None)
            {
                self.write_indent();
                self.write("} else ");
                self.in_else_if = true;
                self.visit_node(f_target);
                return;
            }
            self.write_indent();
            self.write("} else {\n");
            self.indentation += 4;
            if let Some(target) = false_branch {
                self.visit_arm(target, self.shared_tail(node, target, None));
            }
            self.indentation -= 4;
            self.write_indent();
            self.write("}\n");
        }
    }

    // A sibling and its nested condition may both branch to the same
    // assignment block. Emit the body on each mutually exclusive edge,
    // but keep the common continuation outside the surrounding if.
    fn visit_arm(&mut self, target: NodeId, repeat: Option<NodeId>) {
        if let Some(copy) = repeat {
            self.scope_starts.push(self.output.source.len());
            self.visit_statements(copy);
            self.scope_starts.pop();
        } else {
            self.visit_scoped(target);
        }
    }

    fn can_chain_else_if(&self, target: NodeId, outer_follow: Option<NodeId>) -> bool {
        let block = &self.graph.nodes[target];
        // The "else " prefix commits us to writing an if. A shared target
        // may have been emitted by the true arm or deferred to an outer join.
        if !self.can_visit_node(target)
            || !matches!(block.kind, BlockKind::Condition | BlockKind::ShortCircuit)
            || !block.declarations.is_empty()
            || self.dispatch_join.or(block.if_follow) != outer_follow
            || block.branch_true == block.branch_false
            || self.continue_header.is_some_and(|head| block.successors.contains(&head))
        {
            return false;
        }
        let loop_follow = *self.loop_follow.last().unwrap_or(&None);
        if loop_follow.is_some()
            && (block.branch_true == loop_follow || block.branch_false == loop_follow)
        {
            return false;
        }
        true
    }

    fn try_write_ternary_assign(
        &mut self,
        condition_node: NodeId,
        negate: bool,
        true_node: NodeId,
        false_node: NodeId,
        follow: NodeId,
    ) -> bool {
        let Some(t_lhs) = self.ternary_assign_target(true_node, false_node, follow) else {
            return false;
        };
        let (
            Statement::Assign { rhs: t_rhs, .. },
            Statement::Assign { rhs: f_rhs, .. },
        ) = (
            &self.graph.nodes[true_node].statements[0],
            &self.graph.nodes[false_node].statements[0],
        )
        else {
            return false;
        };
        let lhs_is_bool = self
            .graph
            .variables
            .get(t_lhs)
            .and_then(|v| v.ty.as_deref())
            == Some("Z");
        let t_bool = match t_rhs {
            Value::Constant(Constant {
                value: ConstantValue::Integer { value, ty: "Z" | "I" },
            }) if lhs_is_bool && (*value == 0 || *value == 1) => Some(*value != 0),
            _ => None,
        };
        let f_bool = match f_rhs {
            Value::Constant(Constant {
                value: ConstantValue::Integer { value, ty: "Z" | "I" },
            }) if lhs_is_bool && (*value == 0 || *value == 1) => Some(*value != 0),
            _ => None,
        };
        self.write_indent();
        self.write_variable(t_lhs);
        if let (Some(tb), Some(fb)) = (t_bool, f_bool)
            && tb != fb
        {
            self.write(" = ");
            self.write_condition(condition_node, if tb { negate } else { !negate });
            self.write(";\n");
            return true;
        }
        self.write(" = (");
        self.write_condition(condition_node, negate);
        self.write(") ? ");
        self.write_value(t_rhs);
        self.write(" : ");
        self.write_value(f_rhs);
        self.write(";\n");
        true
    }

    fn try_write_ternary_return(
        &mut self,
        condition_node: NodeId,
        negate: bool,
        true_node: NodeId,
        false_node: NodeId,
    ) -> bool {
        let t_block = &self.graph.nodes[true_node];
        let f_block = &self.graph.nodes[false_node];
        if t_block.kind != BlockKind::Return
            || f_block.kind != BlockKind::Return
            || !t_block.declarations.is_empty()
            || !f_block.declarations.is_empty()
            || t_block.statements.len() != 1
            || f_block.statements.len() != 1
        {
            return false;
        }
        let (Statement::Return(Some(t_val)), Statement::Return(Some(f_val))) =
            (&t_block.statements[0], &f_block.statements[0])
        else {
            return false;
        };
        if self.enhanced && promotes_boxed_numbers(t_val, f_val, self.graph) {
            return false;
        }
        let t_bool = match t_val {
            Value::Constant(Constant {
                value: ConstantValue::Integer { value, ty: "Z" | "I" },
            }) if *value == 0 || *value == 1 => Some(*value != 0),
            _ => None,
        };
        let f_bool = match f_val {
            Value::Constant(Constant {
                value: ConstantValue::Integer { value, ty: "Z" | "I" },
            }) if *value == 0 || *value == 1 => Some(*value != 0),
            _ => None,
        };
        self.need_break = false;
        self.write_indent();
        if let (Some(tb), Some(fb)) = (t_bool, f_bool)
            && tb != fb
            && self.return_type == "Z"
        {
            self.write("return ");
            self.write_condition(condition_node, if tb { negate } else { !negate });
            self.write(";\n");
            return true;
        }
        self.write("return (");
        self.write_condition(condition_node, negate);
        self.write(") ? ");
        self.write_result(t_val);
        self.write(" : ");
        self.write_result(f_val);
        self.write(";\n");
        true
    }

    fn visit_switch_node(&mut self, node: NodeId) {
        let switch = &self.graph.nodes[node];
        let table = switch.statements.last().and_then(|s| match s {
            Statement::Switch { value,.. } => self.enum_switch(value),
            _ => None,
        }).filter(|t| switch.switch_cases.iter().all(|(key,_)| t.cases.contains_key(key)));
        for statement in switch.statements.iter().take(switch.statements.len().saturating_sub(1)) {
            self.write_statement(statement);
        }
        self.write_indent();
        self.write("switch (");
        if let Some(Statement::Switch { value, .. }) = switch.statements.last() {
            self.write_value(table.as_ref().map_or(value, |t| t.selector));
        }
        self.write(") {\n");
        let follow = self.dispatch_join.or(switch.switch_follow);
        self.scope_starts.push(self.output.source.len());
        self.switch_follow.push(follow);

        let mut default = switch.switch_default;
        let outer_next = self.next_case.take();
        // Visiting a deferred join does not mark it visited. Group its labels
        // once, just as for normal blocks, and fall through by distinct target.
        let mut labels = std::collections::HashMap::<NodeId, Vec<i32>>::new();
        let mut order = Vec::new();
        for &(key, target) in &switch.switch_cases {
            labels.entry(target).or_insert_with(|| {
                order.push(target);
                Vec::new()
            }).push(key);
        }
        for (index, &target) in order.iter().enumerate() {
            if self.visited[target] && self.dispatch_join.is_none() {
                continue;
            }
            self.indentation += 4;
            for &value in &labels[&target] {
                self.write_indent();
                self.write("case ");
                if let Some(t) = &table {
                    self.write_field_name(&t.cases[&value],false);
                } else {
                    self.write_i64(i64::from(value));
                }
                self.write(":\n");
            }
            self.next_case = order.get(index + 1).copied().filter(|_| self.dispatch_join.is_none());
            if default == Some(target) {
                self.write_indent();
                self.write("default:\n");
                default = None;
            }
            self.indentation += 4;
            // A return in an earlier sibling does not make this case terminal.
            self.need_break = true;
            self.visit_node(target);
            if self.need_break {
                self.write_indent();
                self.write("break;\n");
            } else {
                self.need_break = true;
            }
            self.indentation -= 8;
        }
        self.next_case = None;
        if let Some(default) = default
            && Some(default) != follow
        {
            self.indentation += 4;
            self.write_indent();
            self.write("default:\n");
            self.indentation += 4;
            if let Some(copy) = self.shared_tail(node, default, None) {
                self.visit_statements(copy);
            } else {
                self.visit_node(default);
            }
            self.indentation -= 8;
        }
        self.write_indent();
        self.write("}\n");
        self.switch_follow.pop();
        self.scope_starts.pop();
        self.next_case = outer_next;
        if let Some(follow) = follow {
            self.visit_node(follow);
        }
    }

    // A visited block may have been emitted only in a sibling arm. Replay
    // the assignment, never the join. Only sibling ifs with identical handler
    // coverage may replay expressions; switch and goto paths require copies.
    fn shared_tail(&self, from: NodeId, target: NodeId, follow: Option<NodeId>) -> Option<NodeId> {
        if !self.enhanced || self.dispatch_join.is_some()
            || self.graph.nodes[target].predecessors.len() < 2 {
            return None;
        }
        let (mut previous, mut current) = (from, target);
        loop {
            let block = &self.graph.nodes[current];
            let &[next] = block.successors.as_slice() else { return None };
            if !self.visited[current] || block.kind != BlockKind::Statement
                || !block.declarations.is_empty() || !block.predecessors.contains(&previous)
                || self.graph.nodes[previous].rpo >= block.rpo || Some(current) == follow
                || self.if_follow.contains(&Some(current)) || self.switch_follow.contains(&Some(current))
                || self.try_follow.contains(&Some(current)) || self.loop_follow.contains(&Some(current))
                || self.latch_node.contains(&Some(current)) {
                return None;
            }
            let sibling = current == target && follow == Some(next)
                && self.if_follow.last() == Some(&follow)
                && ((!block.catch_target && block.catch_handlers == self.graph.nodes[from].catch_handlers)
                    || Self::literal_fallback(block));
            if !sibling && (block.catch_source || block.catch_target || !block.catch_handlers.is_empty()) {
                return None;
            }
            // String switches may share a goto to the actual fallback.
            // Strictly increasing RPO rejects cycles in these empty paths.
            if block.statements.is_empty() {
                previous = current;
                current = next;
                continue;
            }
            if follow.is_some_and(|join| next != join) || self.visited[next]
                || block.rpo >= self.graph.nodes[next].rpo
                || (self.if_follow.last() != Some(&Some(next)) && self.switch_follow.last() != Some(&Some(next))) {
                return None;
            }
            return block.statements.iter().all(|stmt| match stmt {
                Statement::Assign { .. } | Statement::Nop if sibling => true,
                Statement::Assign { lhs: Some(id), rhs: Value::Constant(_) | Value::Variable(_), .. } =>
                    self.is_declared(*id),
                _ => false,
            }).then_some(current);
        }
    }

    fn visit_statement_node(&mut self, node: NodeId) {
        if self.enhanced && self.write_conditional_constructor(node).is_some() {
            return;
        }
        self.visit_statements(node);
        let successors = &self.graph.nodes[node].successors;
        if let [successor] = successors.as_slice() {
            if let Some(header) = self.outer_continue(*successor) {
                self.write_indent();
                self.write(&format!("continue loop{header};\n"));
            } else if self.enhanced
                && Some(*successor) == self.continue_header
                && (self.graph.nodes[node].in_catch
                    || self
                        .if_follow
                        .last()
                        .copied()
                        .flatten()
                        .is_some_and(|join| {
                            join != *successor
                                && !self.visited[join]
                                && self.loop_follow.last() != Some(&Some(join))
                                && !self.graph.nodes[*successor].loop_nodes.contains(&join)
                        }))
            {
                // The sibling exits the loop through a different join. Do
                // not fall into that join on the back edge.
                self.write_indent();
                self.write("continue;\n");
            } else if Some(*successor) == *self.loop_follow.last().unwrap_or(&None) {
                self.write_indent();
                self.write("break;\n");
            } else if Some(*successor) == self.next_case {
                self.need_break = false;
            } else if let Some(copy) = self.shared_tail(node, *successor, None) {
                self.visit_statements(copy);
            } else {
                self.visit_node(*successor);
            }
        }
    }

    // D8 may allocate before computing a boolean constructor argument.
    // Keep the allocation before the condition, including when the condition
    // itself can throw. Only pure reads may precede it in the argument list.
    fn write_conditional_constructor(&mut self, id: NodeId) -> Option<()> {
        let nodes = &self.graph.nodes;
        let current = &nodes[id];
        let Statement::Assign {
            lhs: Some(dst),
            rhs: Value::NewInstance { ty },
            ..
        } = current.statements.last()?
        else {
            return None;
        };
        let &[cond] = current.successors.as_slice() else {
            return None;
        };
        let c = &nodes[cond];
        let (t, f, join) = (c.branch_true?, c.branch_false?, c.if_follow?);
        let end = &nodes[join];
        if self.dispatch_join.is_some()
            || self.consumed_init.is_some()
            || self
                .skipped_for_step
                .is_some_and(|(n, _)| n == id || n == join)
            || !matches!(c.kind, BlockKind::Condition | BlockKind::ShortCircuit)
            || c.predecessors != [id]
            || nodes[t].predecessors != [cond]
            || nodes[f].predecessors != [cond]
            || end.predecessors.len() != 2
            || end.kind != BlockKind::Statement
            || [id, cond, t, f, join]
                .iter()
                .any(|&n| nodes[n].catch_source || nodes[n].catch_target)
            || [cond, t, f, join].iter().any(|&n| !self.can_visit_node(n))
        {
            return None;
        }
        let var = self.ternary_assign_target(t, f, join)?;
        if var == *dst
            || self.graph.variables.is_declared(var)
            || self.graph.variables.get(var)?.ty.as_deref()? != "Z"
            || c.declarations.iter().any(|&v| v != var)
        {
            return None;
        }
        let bit = |n: NodeId| match &nodes[n].statements[0] {
            Statement::Assign {
                rhs:
                    Value::Constant(Constant {
                        value:
                            ConstantValue::Integer {
                                value,
                                ty: "I" | "Z",
                            },
                    }),
                ..
            } if *value == 0 || *value == 1 => Some(*value == 1),
            _ => None,
        };
        let yes = bit(t)?;
        if yes == bit(f)? {
            return None;
        }
        let Statement::Assign {
            lhs: None,
            rhs: Value::Invoke(init),
            ..
        } = end.statements.first()?
        else {
            return None;
        };
        if init.kind != InvokeKind::Direct
            || init.method.name != "<init>"
            || &init.method.class != ty
            || init.base != Value::Variable(*dst)
            || init.arguments.iter().any(|v| {
                let mut vars = std::collections::HashSet::new();
                v.used_variables(&mut vars);
                vars.contains(dst)
            })
        {
            return None;
        }
        fn ordered(args: &[Value], var: VariableId) -> bool {
            for arg in args {
                match arg {
                    Value::Variable(v) if *v == var => return true,
                    Value::Variable(_)
                    | Value::Constant(Constant {
                        value: ConstantValue::Integer { .. },
                    }) => {}
                    Value::Invoke(v) if v.kind == InvokeKind::Static => {
                        return ordered(&v.arguments, var);
                    }
                    _ => return false,
                }
            }
            false
        }
        if !ordered(&init.arguments, var) {
            return None;
        }
        let mut uses = Vec::new();
        let mut count = 0;
        for s in nodes.iter().flat_map(|n| &n.statements) {
            s.collect_used_variables_vec(&mut uses);
            count += uses.drain(..).filter(|v| *v == var).count();
        }
        if count != 1 {
            return None;
        }
        let mut call = init.as_ref().clone();
        call.base = Value::NewInstance { ty: ty.clone() };
        let saved = self
            .skipped_for_step
            .replace((id, current.statements.len() - 1));
        self.visit_statements(id);
        self.skipped_for_step = saved;
        self.constructor_condition = Some((var, cond, !yes));
        self.write_statement(&Statement::Assign {
            lhs: Some(*dst),
            rhs: Value::Invoke(Box::new(call)),
            kind: AssignKind::Normal,
        });
        for n in [cond, t, f] {
            self.visited[n] = true;
        }
        self.consumed_init = Some(join);
        self.visit_node(join);
        Some(())
    }

    fn literal_fallback(block: &crate::graph::Node) -> bool {
        block.kind == BlockKind::Statement && block.catch_target && !block.catch_source
            && block.predecessors.len() > 1 && block.declarations.is_empty()
            && matches!(block.statements.as_slice(), [Statement::Assign {
                lhs: Some(_), rhs: Value::Constant(_), ..
            }])
    }

    // The handler may jump straight to the enclosing if's join, bypassing
    // the successful continuation. That continuation is NOT protected: moving
    // it into the try would catch exceptions the original handler never saw.
    fn catch_skips_success(&self, node: NodeId) -> Option<NodeId> {
        let region = &self.graph.nodes[node];
        let (Some(start), Some(success), [handler]) =
            (region.wrapped, region.try_follow, region.catches.as_slice())
        else {
            return None;
        };
        let body = self.graph.nodes[*handler].wrapped?;
        let protected = &self.graph.nodes[start];
        let caught = &self.graph.nodes[body];
        let next = &self.graph.nodes[success];
        let &[join] = caught.successors.as_slice() else {
            return None;
        };
        (self.enhanced
            && success != join
            && self.can_visit_node(success)
            && (self.if_follow.last() == Some(&Some(join))
                || (next.kind == BlockKind::Statement
                    && next.successors == [join]
                    && self.graph.nodes[join].predecessors.len() == 2
                    && self.can_visit_node(join)))
            && protected.kind == BlockKind::Statement
            && protected.successors == [success]
            && next.predecessors == [start]
            && !next.catch_target
            && caught.kind == BlockKind::Statement
            && caught.successors == [join]
            && ((caught.predecessors.is_empty() && !self.visited[body]) || Self::literal_fallback(caught))
            && !caught.catch_source
            && self.can_visit_node(*handler)
            && self.next_case != Some(join)
            && self.loop_follow.last().copied().flatten() != Some(join))
        .then_some(join)
    }

    fn visit_try_node(&mut self, node: NodeId) {
        let try_node = &self.graph.nodes[node];
        for &handler in &try_node.catches {
            if let Some(id) = self.shared_exception(handler) {
                self.write_declaration(id);
            }
        }
        let skip = self.catch_skips_success(node);
        if skip.is_some() {
            self.write_indent();
            self.write(&format!("success{node}: {{\n"));
            self.indentation += 4;
            self.scope_starts.push(self.output.source.len());
        }
        if self.enhanced
            && let Some(start) = try_node.wrapped
        {
            let declarations = self.graph.nodes[start].declarations.clone();
            for variable in declarations {
                if self.should_defer_declaration(start, variable) {
                    continue;
                }
                self.write_declaration(variable);
            }
        }
        self.write_indent();
        if let Some(resource) = try_node.try_resource {
            self.write("try (");
            self.write_variable_name(resource);
            self.write(") {\n");
        } else {
            self.write("try {\n");
        }
        self.indentation += 4;
        self.try_follow.push(try_node.try_follow);
        if let Some(start) = try_node.wrapped {
            self.visit_scoped(start);
        }
        self.indentation -= 4;
        self.write_indent();
        self.write("}");
        // The dominator of the exception-only join can be the try's first
        // condition. Defer that join while writing the try, not the catch.
        if let Some(follow) = try_node.try_follow {
            let join = &self.graph.nodes[follow];
            if !join.predecessors.is_empty() && join.catch_predecessors.is_empty()
                && join.predecessors.iter().all(|&pred| {
                    let entry = &self.graph.nodes[pred];
                    entry.catch_target && entry.predecessors.is_empty()
                        && matches!(entry.statements.as_slice(), [Statement::MoveException { .. }])
                        && entry.successors == [follow]
                })
                && try_node.catches.iter().any(|&c| {
                    let handler = &self.graph.nodes[c];
                    handler.catch_types.len() > 1
                        && handler.wrapped.is_some_and(|id| join.predecessors.contains(&id))
                })
            {
                *self.try_follow.last_mut().unwrap() = None;
            }
        }
        if skip.is_some() { self.if_follow.push(skip); }
        let dispatch = skip.is_none() && self.needs_typed_dispatch(node).is_some();
        if dispatch {
            self.write_typed_dispatch(node);
        }
        for catch in &try_node.catches {
            if dispatch { break; }
            if skip.is_some() {
                self.visited[*catch] = true;
                self.visit_catch_node(*catch, Some(node));
            } else {
                self.visit_node(*catch);
            }
        }
        if let Some(body) = try_node.finally_body {
            self.write(" finally {\n");
            self.indentation += 4;
            self.visit_scoped(body);
            self.indentation -= 4;
            self.write_indent();
            self.write("}");
        }
        self.write("\n");
        let follow = self.try_follow.pop().flatten();
        if let Some(follow) = follow {
            self.visit_node(follow);
        }
        if let Some(join) = skip {
            self.if_follow.pop();
            self.scope_starts.pop();
            self.indentation -= 4;
            self.write_indent();
            self.write("}\n");
            self.visit_node(join);
        }
    }

    fn write_catch_parameter(&mut self, node: NodeId, lhs: VariableId, body: &[Statement]) {
        // D8 can reuse the result register for move-exception, then
        // immediately overwrite it. Do not shadow the result at the join.
        if self.enhanced {
            for statement in body {
                if statement.used_variables().contains(&lhs) {
                    break;
                }
                if statement.defined_variable() == Some(lhs) {
                    self.write(&format!("ignoredException{node}"));
                    return;
                }
            }
        }
        self.write_variable_name(lhs);
    }

    // Distinct handler scopes may feed a single exception-only continuation.
    // Give each catch its own parameter and carry the actual exception out.
    fn shared_exception(&self, handler: NodeId) -> Option<VariableId> {
        let catch = &self.graph.nodes[handler];
        let block = &self.graph.nodes[catch.wrapped?];
        let ([ty], [join], Some(Statement::MoveException { lhs, .. })) = (
            catch.catch_types.as_slice(),
            block.successors.as_slice(),
            block.statements.first(),
        ) else {
            return None;
        };
        let target = &self.graph.nodes[*join];
        (self.enhanced && target.predecessors.len() > 1 && target.catch_predecessors.is_empty()
            && !self.graph.variables.is_declared(*lhs)
            && target.statements.iter().any(|s| s.used_variables().contains(lhs))
            && target.predecessors.iter().all(|&id| {
                let pred = &self.graph.nodes[id];
                pred.catch_target && pred.predecessors.is_empty() && pred.kind == BlockKind::Statement
                    && pred.successors == [*join] && pred.catch_types == catch.catch_types
                    && matches!(pred.statements.first(), Some(Statement::MoveException {lhs: other, ty: Some(t)})
                        if other == lhs && t == ty)
                    && pred.statements[1..].iter().all(|s| s.defined_variable() != Some(*lhs))
            })).then_some(*lhs)
    }

    fn visit_catch_node(&mut self, node: NodeId, skip: Option<NodeId>) {
        let catch = &self.graph.nodes[node];
        let shared = self.shared_exception(node);
        self.write(" catch (");
        let start = catch.wrapped.expect("catch wrapper has a start");
        let statements = self.graph.nodes[start].statements.as_slice();
        if catch.catch_types.len() > 1 {
            let types = catch
                .catch_types
                .iter()
                .map(|ty| self.format_descriptor(ty))
                .collect::<Vec<_>>()
                .join(" | ");
            self.write(&types);
            if let Some(Statement::MoveException { lhs, .. }) = statements.first() {
                self.write(" ");
                self.write_catch_parameter(node, *lhs, &statements[1..]);
            } else if self.enhanced {
                self.write(" e");
            }
        } else if let Some(Statement::MoveException { lhs, ty }) = statements.first() {
            let variable_type = self
                .graph
                .variables
                .get(*lhs)
                .and_then(|variable| variable.ty.as_deref());
            let ty = catch
                .catch_types
                .first()
                .map(String::as_str)
                .or(ty.as_deref())
                .or(variable_type)
                .unwrap_or("Ljava/lang/Throwable;");
            self.write(&self.format_descriptor(ty));
            self.write(" ");
            if shared.is_some() {
                self.write(&format!("caught{node}"));
            } else {
                self.write_catch_parameter(node, *lhs, &statements[1..]);
            }
        } else {
            let provenance_type = catch.catch_order.and_then(|token| {
                let source = (token >> 32) as usize;
                let handler = token as u32 as usize;
                self.graph.nodes.get(source).and_then(|node| {
                    node.catch_handlers
                        .get(handler)
                        .and_then(|(_, ty)| ty.as_deref())
                })
            });
            self.write(
                &self.format_descriptor(
                    provenance_type
                        .or_else(|| catch.catch_types.first().map(String::as_str))
                        .unwrap_or("Ljava/lang/Throwable;"),
                ),
            );
            if self.enhanced {
                self.write(" e");
            }
        }
        self.write(") {\n");
        self.indentation += 4;
        if let Some(id) = shared {
            self.write_indent();
            self.write_variable_name(id);
            self.write(&format!(" = caught{node};\n"));
        }
        if skip.is_some() && Self::literal_fallback(&self.graph.nodes[start]) {
            self.visit_statements(start);
        } else if self.visited[start]
            && self.graph.nodes[start].kind == BlockKind::Statement
            && !self.graph.nodes[start].predecessors.is_empty()
            && self.graph.nodes[start].successors.as_slice()
                == self.try_follow.last().copied().flatten().as_slice()
            && matches!(
                statements,
                [Statement::Assign {
                    lhs: Some(_),
                    rhs: Value::Variable(_),
                    ..
                }]
            )
        {
            self.visit_statements(start);
        } else {
            self.visit_scoped(start);
        }
        if let Some(label) = skip {
            self.write_indent();
            self.write(&format!("break success{label};\n"));
        }
        self.indentation -= 4;
        self.write_indent();
        self.write("}");
    }

    fn visit_statements(&mut self, node: NodeId) {
        let statements = &self.graph.nodes[node].statements;
        let consumed = self.consumed_init==Some(node);
        if consumed {self.consumed_init=None;}
        let first = usize::from(consumed ||
            self.graph.nodes[node].catch_target
                && !self.graph.nodes[node].catch_source
                && matches!(statements.first(), Some(Statement::MoveException { .. })),
        );
        let first = if node == self.graph.entry {first.max(self.leading_checks)} else {first};
        let slice = &statements[first..];
        let mut idx = 0;
        while idx < slice.len() {
            let orig_idx = first + idx;
            if self.enhanced
                && matches!(self.graph.nodes[node].kind, BlockKind::Return | BlockKind::Throw)
                && self.write_terminal_throw(&slice[idx..]).is_some()
            {
                return;
            }
            if self.skipped_for_step == Some((node, orig_idx))
                || (node == self.graph.entry && self.first_delegation == Some(orig_idx))
            {
                idx += 1;
                continue;
            }
            if self.enhanced
                && idx + 1 == slice.len()
                && let [loop_succ] = self.graph.nodes[node].successors.as_slice()
                && !self.visited[*loop_succ]
                && self.graph.nodes[*loop_succ].kind == BlockKind::Loop
                && self.graph.nodes[*loop_succ].loop_kind == LoopKind::PreTest
                && self.graph.nodes[*loop_succ].declarations.is_empty()
                && let Statement::Assign {
                    lhs: Some(init_var),
                    rhs: init_rhs,
                    kind,
                } = &slice[idx]
                && !self.is_declared(*init_var)
                && !self.graph.variables.is_declared(*init_var)
                && let Some(wrapped) = self.graph.nodes[*loop_succ].wrapped
            {
                if let Value::Invoke(invoke) = init_rhs
                    && invoke.method.name == "iterator"
                    && invoke.arguments.is_empty()
                    && invoke.method.return_type == "Ljava/util/Iterator;"
                    && !matches!(&invoke.base, Value::BaseClass { .. })
                {
                    let loop_node = &self.graph.nodes[*loop_succ];
                    let mut true_branch = loop_node.branch_true;
                    let mut false_branch = loop_node.branch_false;
                    let mut negate = false;
                    if true_branch == loop_node.loop_follow {
                        negate = true;
                        std::mem::swap(&mut true_branch, &mut false_branch);
                    }
                    if let Some(body_node) = true_branch
                        && self
                            .detect_foreach_loop(*loop_succ, wrapped, negate, body_node, *init_var)
                            .is_some()
                    {
                        self.pending_foreach_init =
                            Some((*loop_succ, *init_var, invoke.base.clone()));
                        idx += 1;
                        continue;
                    }
                }
                if *kind != AssignKind::MoveResult
                    && self
                        .detect_for_loop_step(*loop_succ, wrapped, *init_var)
                        .is_some()
                {
                    self.pending_for_init = Some((*loop_succ, *init_var, init_rhs.clone()));
                    idx += 1;
                    continue;
                }
            }
            if self.enhanced
                && idx + 1 < slice.len()
                && let Statement::Assign {
                    lhs: Some(lhs),
                    rhs: Value::NewArray(new_array),
                    ..
                } = &slice[idx]
                && let Statement::FillArray {
                    array: Value::Variable(fill_var),
                    element_width,
                    size,
                    data,
                } = &slice[idx + 1]
                && lhs == fill_var
            {
                self.write_indent();
                self.write_variable(*lhs);
                self.write(" = new ");
                self.write(&self.format_descriptor(&new_array.ty));
                self.write(" {");
                self.write(&format_array_data(*element_width, *size, data, Some(&new_array.ty)));
                self.write("};\n");
                idx += 2;
                continue;
            }
            self.write_statement(&slice[idx]);
            idx += 1;
        }
    }

    fn detect_for_loop_step(
        &self,
        loop_node: NodeId,
        wrapped: NodeId,
        init_var: VariableId,
    ) -> Option<(NodeId, usize, Value)> {
        // A direct handler back edge bypasses the normal latch step.
        if self.graph.nodes[loop_node].predecessors.iter().any(|&id| self.graph.nodes[id].in_catch) {
            return None;
        }
        let latch = self.graph.nodes[loop_node].latch?;
        let latch_block = &self.graph.nodes[latch];
        if latch_block.kind != BlockKind::Statement || latch_block.statements.is_empty() {
            return None;
        }
        let step_idx = latch_block.statements.len() - 1;
        let Statement::Assign {
            lhs: Some(step_lhs),
            rhs: step_rhs @ Value::Binary(binary),
            kind,
        } = &latch_block.statements[step_idx]
        else {
            return None;
        };
        if *step_lhs != init_var
            || *kind == AssignKind::MoveResult
            || !matches!(&binary.left, Value::Variable(v) if *v == init_var)
        {
            return None;
        }
        let cond_stmt = self.graph.nodes[wrapped]
            .statements
            .iter()
            .rev()
            .find(|s| matches!(s, Statement::Condition { .. }))?;
        let mut cond_vars = Vec::new();
        cond_stmt.collect_used_variables_vec(&mut cond_vars);
        if !cond_vars.contains(&init_var) {
            return None;
        }
        if let Some(follow) = self.graph.nodes[loop_node].loop_follow {
            let mut used = Vec::new();
            for (nid, nblock) in self.graph.nodes.iter().enumerate() {
                if !nblock.active
                    || self.graph.nodes[loop_node].loop_nodes.contains(&nid)
                    || self.graph.nodes[nid].rpo < self.graph.nodes[follow].rpo
                {
                    continue;
                }
                for stmt in &nblock.statements {
                    used.clear();
                    stmt.collect_used_variables_vec(&mut used);
                    if used.contains(&init_var) {
                        return None;
                    }
                }
            }
        }
        Some((latch, step_idx, step_rhs.clone()))
    }

    fn detect_foreach_loop(
        &self,
        _loop_node: NodeId,
        wrapped: NodeId,
        negate: bool,
        body_node: NodeId,
        iter_var: VariableId,
    ) -> Option<(VariableId, String)> {
        if self.conditions[wrapped].is_some() {
            return None;
        }
        let cond_stmt = self.graph.nodes[wrapped]
            .statements
            .iter()
            .rev()
            .find(|s| matches!(s, Statement::Condition { .. }))?;
        let Statement::Condition { op, left, right } = cond_stmt else {
            return None;
        };
        if right.is_some() {
            return None;
        }
        let mut effective_op = *op;
        if self.negated_condition_leaves[wrapped] {
            effective_op = effective_op.negate();
        }
        if negate {
            effective_op = effective_op.negate();
        }
        if effective_op != BinaryOp::NotEqual {
            return None;
        }
        let Value::Invoke(has_next) = left else {
            return None;
        };
        if has_next.method.name != "hasNext"
            || !has_next.arguments.is_empty()
            || !matches!(&has_next.base, Value::Variable(v) if *v == iter_var)
        {
            return None;
        }
        let body_block = &self.graph.nodes[body_node];
        if (body_block.catch_target && !body_block.catch_source)
            || !body_block.declarations.is_empty()
            || body_block.statements.is_empty()
        {
            return None;
        }
        let Statement::Assign {
            lhs: Some(elem_var),
            rhs: elem_rhs,
            ..
        } = &body_block.statements[0]
        else {
            return None;
        };
        if self.is_declared(*elem_var) || self.graph.variables.is_declared(*elem_var) {
            return None;
        }
        let elem_ty = match elem_rhs {
            Value::CheckCast(cast) => {
                let Value::Invoke(next_call) = &cast.value else {
                    return None;
                };
                if next_call.method.name != "next"
                    || !next_call.arguments.is_empty()
                    || !matches!(&next_call.base, Value::Variable(v) if *v == iter_var)
                {
                    return None;
                }
                cast.descriptor.clone()
            }
            Value::Invoke(next_call)
                if next_call.method.name == "next"
                    && next_call.arguments.is_empty()
                    && matches!(&next_call.base, Value::Variable(v) if *v == iter_var) =>
            {
                self.resolved_var_descriptor(
                    self.graph
                        .variables
                        .get(*elem_var)
                        .and_then(|v| v.ty.as_deref()),
                )
            }
            _ => return None,
        };
        let mut used = Vec::new();
        for (nid, nblock) in self.graph.nodes.iter().enumerate() {
            if nid == wrapped {
                continue;
            }
            for (sidx, stmt) in nblock.statements.iter().enumerate() {
                if nid == body_node && sidx == 0 {
                    continue;
                }
                used.clear();
                stmt.collect_used_variables_vec(&mut used);
                if used.contains(&iter_var) {
                    if let Statement::Assign {
                        lhs: Some(lhs),
                        rhs: Value::Invoke(inv),
                        ..
                    } = stmt
                        && *lhs == iter_var
                        && inv.method.name == "iterator"
                    {
                        continue;
                    }
                    return None;
                }
            }
        }
        Some((*elem_var, elem_ty))
    }

    fn write_for_step(&mut self, lhs: VariableId, rhs: &Value) {
        if let Value::Binary(binary) = rhs
            && matches!(&binary.left, Value::Variable(v) if *v == lhs)
        {
            self.write_variable(lhs);
            if matches!(binary.op, BinaryOp::Add | BinaryOp::Subtract)
                && matches!(
                    &binary.right,
                    Value::Constant(Constant {
                        value: ConstantValue::Integer { value: 1, .. },
                    })
                )
            {
                self.write(if binary.op == BinaryOp::Add { "++" } else { "--" });
            } else {
                self.write(" ");
                self.write(self.binary_operator_str(binary.op));
                self.write("= ");
                self.write_value(&binary.right);
            }
        }
    }

    fn bridge_expr(&mut self, value: &Value, params: &[VariableId]) {
        match value {
            Value::Variable(id) => {
                let i = params
                    .iter()
                    .position(|p| p == id)
                    .expect("verified bridge input");
                self.write(&format!("bridgeArg{i}"));
            }
            Value::Invoke(v) => {
                if v.kind == InvokeKind::Static {
                    self.write(&self.format_descriptor(&v.method.class));
                } else {
                    self.bridge_expr(&v.base, params);
                }
                self.write(".");
                self.write_called_method(&v.method);
                self.write("(");
                for (i, arg) in v.arguments.iter().enumerate() {
                    if i != 0 {
                        self.write(", ");
                    }
                    self.bridge_expr(arg, params);
                }
                self.write(")");
            }
            _ => unreachable!("verified bridge expression"),
        }
    }

    fn write_guarded_bridge(&mut self, rhs: &Value) -> Option<()> {
        let Value::Invoke(call) = rhs else {
            return None;
        };
        if !self.enhanced || call.kind != InvokeKind::Static {
            return None;
        }
        let crate::value_bridge::Plan::Guarded {
            params,
            tests,
            actions,
        } = self.bridges?.get(&call.method)?
        else {
            return None;
        };
        if call.arguments.len() != params.len() {
            return None;
        }
        // Evaluate even the unused arguments before short-circuiting.
        self.write_indent();
        self.write("{\n");
        self.indentation += 4;
        for (i, (arg, ty)) in call
            .arguments
            .iter()
            .zip(&call.method.parameters)
            .enumerate()
        {
            self.write_indent();
            self.write(&format!(
                "final {} bridgeArg{i} = ",
                self.format_descriptor(ty)
            ));
            self.write_value(arg);
            self.write(";\n");
        }
        self.write_indent();
        self.write("if (");
        for (i, (test, invert)) in tests.iter().enumerate() {
            if i != 0 {
                self.write(" || ");
            }
            if *invert {
                self.write("!");
            }
            self.bridge_expr(test, params);
        }
        self.write(") {\n");
        self.indentation += 4;
        for action in actions {
            self.write_indent();
            self.bridge_expr(action, params);
            self.write(";\n");
        }
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        Some(())
    }

    fn write_statement(&mut self, statement: &Statement) {
        match statement {
            Statement::Assign { lhs, rhs, kind } => {
                if let Some(lhs) = lhs {
                    if matches!(rhs,Value::ArrayLoad(_)) && self.write_enum_assignment(*lhs,rhs).is_some() {
                        return;
                    }
                    if *kind == AssignKind::Move && matches!(rhs, Value::Variable(rhs) if rhs == lhs)
                    {
                        return;
                    }
                    if *kind != AssignKind::MoveResult && self.write_in_place(*lhs, rhs) {
                        return;
                    }
                    if self.should_skip_constructor(rhs) {
                        return;
                    }
                    self.write_indent();
                    if is_void_super_invoke(rhs) {
                        self.mark_declared(*lhs);
                    } else {
                        self.write_variable(*lhs);
                        self.write(" = ");
                    }
                    let ty = self.graph.variables.get(*lhs).and_then(|v| v.ty.as_deref());
                    if !ty.is_some_and(|ty| self.write_host_callback(rhs, ty).is_some()) {
                        self.write_stored_value(rhs, ty);
                    }
                    self.write(";\n");
                } else if !self.should_skip_constructor(rhs)
                    && self.write_guarded_bridge(rhs).is_none()
                    && self.write_inline_accessor(rhs).is_none()
                {
                    self.write_indent();
                    if let Value::Invoke(call) = rhs {
                        self.write_call(call, Position::Statement);
                    } else {
                        self.write_value(rhs);
                    }

                    self.write(";\n");
                }
            }
            Statement::ArrayStore(store) => {
                self.write_indent();
                self.write_value(&store.array);
                self.write("[");
                self.write_typed_value(&store.index, "I");
                self.write("] = ");
                let item = value_type(&store.array, self.graph)
                    .and_then(|ty| ty.strip_prefix('['))
                    .or(store.ty);
                self.write_stored_value(&store.value, item);
                self.write(";\n");
            }
            Statement::StaticPut { value, field } => {
                self.write_indent();
                // Java permits a blank static final assignment only by simple
                // name in the declaring class's initializer. Never hide a local.
                if self.initializer && field.class.as_ref() == self.current_class
                    && !field.name.strip_prefix('v').is_some_and(|suffix| {
                        self.graph.variables.iter().any(|(id, _)| {
                            self.graph.variables.name(id).unwrap_or("unknown") == suffix
                        })
                    })
                {
                    self.write_field_name(field, false);
                } else {
                    self.write_static_field(field, false);
                }
                self.write(" = ");
                self.write_stored_value(value, Some(&field.ty));
                self.write(";\n");
            }
            Statement::InstancePut(store) => {
                self.write_indent();
                self.write_value(&store.object);
                self.write(".");
                self.write_field_name(&store.field, false);
                self.write(" = ");
                if self.write_host_callback(&store.value, &store.field.ty).is_none() {
                    self.write_stored_value(&store.value, Some(&store.field.ty));
                }
                self.write(";\n");
            }
            Statement::Return(value) => {
                self.write_indent();
                self.write("return");
                if let Some(value) = value {
                    self.write(" ");
                    self.write_result(value);
                }
                self.write(";\n");
            }
            Statement::Nop | Statement::Switch { .. } | Statement::Condition { .. } => {}
            Statement::FillArray {
                array,
                element_width,
                size,
                data,
            } => {
                self.write_indent();
                self.write_value(array);
                self.write(" = {");
                let ty = self.enhanced.then(|| value_type(array, self.graph)).flatten();
                self.write(&format_array_data(*element_width, *size, data, ty));
                self.write("};\n");
            }
            Statement::MoveException { lhs, ty } => {
                self.write(
                    &descriptor_to_java(ty.as_deref().unwrap_or("Ljava/lang/Throwable;")),
                );
                self.write(" ");
                self.write_variable_name(*lhs);
            }
            Statement::MonitorEnter(value) => {
                self.write_indent();
                self.write("synchronized(");
                self.write_value(value);
                self.write(") {\n");
                self.scope_starts.push(self.output.source.len());
                self.indentation += 4;
            }
            Statement::MonitorExit(_) => {
                self.scope_starts.pop();
                self.indentation = self.indentation.saturating_sub(4);
                self.write_indent();
                self.write("}\n");
            }
            Statement::Throw(value) => {
                self.write_indent();
                self.write("throw ");
                if self.contracts.zip(self.method_idx).is_some_and(|(c,i)|c.rethrows(i)) {
                    self.write("(E) ");
                }
                self.write_value(value);
                self.write(";\n");
            }
        }
    }

    fn write_in_place(&mut self, lhs: VariableId, rhs: &Value) -> bool {
        let Value::Binary(binary) = rhs else {
            return false;
        };
        if !matches!(&binary.left, Value::Variable(variable) if *variable == lhs) {
            return false;
        }
        self.write_indent();
        self.write_read(lhs);
        if matches!(binary.op, BinaryOp::Add | BinaryOp::Subtract)
            && matches!(
                &binary.right,
                Value::Constant(Constant {
                    value: ConstantValue::Integer { value: 1, .. },
                })
            )
        {
            self.write(if binary.op == BinaryOp::Add { "++;\n" } else { "--;\n" });
        } else {
            self.write(" ");
            self.write(self.binary_operator_str(binary.op));
            self.write("= ");
            self.write_value(&binary.right);
            self.write(";\n");
        }
        true
    }

    fn write_wrapped_condition(&mut self, mut node: NodeId, negate: bool) {
        while self.conditions[node].is_none()
            && !self.graph.nodes[node]
                .statements
                .iter()
                .any(|statement| matches!(statement, Statement::Condition { .. }))
        {
            let Some(wrapped) = self.graph.nodes[node].wrapped else {
                break;
            };
            node = wrapped;
        }
        self.write_condition(node, negate);
    }

    fn write_condition(&mut self, node: NodeId, negate: bool) {
        if let Some(mut condition) = self.conditions[node].take() {
            if negate {
                self.negate_condition_tree(&mut condition);
            }
            self.write_condition_tree(&mut condition);
            self.conditions[node] = Some(condition);
            return;
        }
        if negate {
            self.toggle_condition_leaf(node);
        }
        self.write_condition_leaf(node);
    }

    fn write_condition_leaf(&mut self, node: NodeId) {
        let condition = self.graph.nodes[node]
            .statements
            .iter()
            .rev()
            .find(|statement| matches!(statement, Statement::Condition { .. }));
        let Some(Statement::Condition { op, left, right }) = condition else {
            self.write("false");
            return;
        };
        let op = if self.negated_condition_leaves[node] {
            op.negate()
        } else {
            *op
        };
        if let Some(right) = right {
            if self.enhanced
                && let Value::Binary(binary) = left
                && binary.op.is_compare()
                && matches!(
                    right,
                    Value::Constant(Constant {
                        value: ConstantValue::Integer { value: 0, .. },
                    })
                )
            {
                self.write_comparison(binary, op);
            } else {
                self.write_value(left);
                self.write(" ");
                self.write(self.binary_operator_str(op));
                self.write(" ");
                self.write_value(right);
            }
        } else if let Value::Binary(binary) = left
            && binary.op.is_compare()
        {
            self.write_comparison(binary, op);
        } else if value_type(left, self.graph).is_some_and(|ty| ty == "Z") {
            if op == BinaryOp::Equal {
                self.write("!");
            }
            self.write_value(left);
        } else {
            self.write_value(left);
            self.write(" ");
            self.write(self.binary_operator_str(op));
            self.write(" ");
            if value_type(left, self.graph)
                .is_some_and(|ty| matches!(ty, "V" | "B" | "S" | "C" | "I" | "J" | "F" | "D"))
            {
                self.write("0");
            } else {
                self.write("null");
            }
        }
    }

    fn write_comparison(&mut self, binary: &BinaryExpression, op: BinaryOp) {
        let invert = binary.op.accepts_unordered(op);
        if invert {
            self.write("!(");
        }
        self.write_value(&binary.left);
        self.write(" ");
        self.write(self.binary_operator_str(if invert { op.negate() } else { op }));
        self.write(" ");
        self.write_value(&binary.right);
        if invert {
            self.write(")");
        }
    }

    fn negate_condition_tree(&mut self, condition: &mut ConditionTree) {
        match condition {
            ConditionTree::Leaf(node) => self.toggle_condition_leaf(*node),
            ConditionTree::Compound {
                left,
                right,
                is_and,
                ..
            } => {
                *is_and = !*is_and;
                self.negate_condition_tree(left);
                self.negate_condition_tree(right);
            }
        }
    }

    fn toggle_condition_leaf(&mut self, node: NodeId) {
        self.negated_condition_leaves[node] = !self.negated_condition_leaves[node];
    }

    fn write_condition_tree(&mut self, condition: &mut ConditionTree) {
        match condition {
            ConditionTree::Leaf(node) => self.write_condition_leaf(*node),
            ConditionTree::Compound {
                left,
                right,
                is_and,
                is_not,
            } => {
                if *is_not {
                    self.negate_condition_tree(left);
                }
                self.write("(");
                self.write_condition_tree(left);
                self.write(if *is_and { ") && (" } else { ") || (" });
                self.write_condition_tree(right);
                self.write(")");
            }
        }
    }

    fn write_result(&mut self, value: &Value) {
        // A check-cast to the erased bound does not restore T or T[]. Keep
        // narrower runtime checks intact, and leave typed fields/params alone.
        if let Some(ty) = self.generic_return {
            let erased_value = match value {
                Value::CheckCast(cast) if cast.descriptor == self.return_type => Some(&cast.value),
                Value::Variable(id) if value_type(value, self.graph) == Some(self.return_type)
                    && !self.graph.variables.parameter_ids().contains(id) => Some(value),
                _ => None,
            };
            if let Some(inner) = erased_value {
                self.write("((");
                self.write(ty);
                self.write(") ");
                self.write_value(inner);
                self.write(")");
                return;
            }
        }
        self.write_typed_value(value, self.return_type);
    }

    fn write_stored_value(&mut self, value: &Value, ty: Option<&str>) {
        // DEX shares the int register family with booleans. Convert at the
        // storage boundary, not at a producer also consumed as an integer.
        match ty {
            Some(ty @ ("I" | "Z")) => self.write_typed_value(value, ty),
            _ => self.write_value(value),
        }
    }

    // Keep conversions at the declared DEX call/return boundary. Narrowing a
    // shared local itself could truncate supplementary Unicode code points.
    fn write_typed_value(&mut self, value: &Value, expected: &str) {
        let conversion = match (self.enhanced, expected, value_type(value, self.graph)) {
            (true, "C", Some("I")) if matches!(value, Value::Variable(_)) => {
                self.write("(char) ");
                self.write_value(value);
                return;
            }
            (true, "B" | "S" | "C", Some("Z")) => {
                self.write(&format!("({}) ", self.format_descriptor(expected)));
                Some(" ? 1 : 0)")
            }
            (true, "I", Some("Z")) => Some(" ? 1 : 0)"),
            (true, "Z", Some("I")) => Some(" != 0)"),
            _ => None,
        };
        if let Some(suffix) = conversion {
            self.write("(");
            self.write_value(value);
            self.write(suffix);
        } else {
            self.write_value(value);
        }
    }

    fn write_value(&mut self, value: &Value) {

        match value {
            Value::Variable(variable) => self.write_read(*variable),
            Value::Constant(constant) => self.write_constant(constant),
            Value::BaseClass { name } => {
                self.write(name);
                if self.enhanced && name != "super" {
                    self.write(".class");
                }
            }
            Value::NewInstance { ty } => {
                self.write("new ");
                self.write(&self.format_descriptor(ty));
            }
            Value::Invoke(invoke) => self.write_call(invoke, Position::Expression),

            Value::CheckCast(cast) => {
                if self.enhanced
                    && value_type(&cast.value, self.graph) == Some(cast.descriptor.as_str())
                {
                    self.write_value(&cast.value);
                } else {
                    self.write("((");
                    self.write(&cast.ty);
                    self.write(") ");
                    self.write_value(&cast.value);
                    self.write(")");
                }
            }
            Value::ArrayLoad(load) => {
                self.write_value(&load.array);
                self.write("[");
                self.write_typed_value(&load.index, "I");
                self.write("]");
            }
            Value::ArrayLength(array) => {
                self.write_value(array);
                self.write(".length");
            }
            Value::NewArray(array) => {
                self.write("new ");
                // DEX new-array allocates only the outer dimension.
                let element = array.ty.trim_start_matches('[');
                let dimensions = array.ty.len() - element.len();
                self.write(&self.format_descriptor(element));
                self.write("[");
                self.write_value(&array.size);
                self.write("]");
                for _ in 1..dimensions {
                    self.write("[]");
                }
            }
            Value::FilledArray(array) => {
                self.write("new ");
                self.write(&self.format_descriptor(&array.ty));
                self.write(" {");
                for (index, argument) in array.arguments.iter().enumerate() {
                    if index != 0 {
                        self.write(", ");
                    }
                    self.write_value(argument);
                }
                if self.enhanced {
                    self.write("}");
                } else {
                    self.write("})");
                }
            }
            Value::Binary(binary) => {
                if binary.op == BinaryOp::Xor && binary.ty == "Z"
                    && matches!(binary.right, Value::Constant(Constant {
                        value: ConstantValue::Integer { value: 1, .. }
                    }))
                {
                    self.write("(!");
                    self.write_value(&binary.left);
                    self.write(")");
                    return;
                }
                let parenthesized = !binary.op.is_compare();
                if parenthesized {
                    self.write("(");
                }
                self.write_value(&binary.left);
                self.write(" ");
                self.write(self.binary_operator_str(binary.op));
                self.write(" ");
                if binary.op == BinaryOp::InstanceOf
                    && let Value::BaseClass { name } = &binary.right
                {
                    self.write(name);
                } else {
                    self.write_value(&binary.right);
                }
                if parenthesized {
                    self.write(")");
                }
            }
            Value::Unary(unary) => {
                if self.enhanced
                    && unary.op == UnaryOp::Cast
                    && value_type(&unary.value, self.graph) == Some(unary.ty)
                {
                    self.write_value(&unary.value);
                } else {
                    self.write("(");
                    match unary.op {
                        UnaryOp::Negate => self.write("- "),
                        UnaryOp::Not => self.write("~ "),
                        UnaryOp::Cast => {
                            self.write(unary.cast.unwrap_or(""));
                            self.write(" ");
                        }
                    }
                    self.write_value(&unary.value);
                    self.write(")");
                }
            }
            Value::InstanceField(field) => {
                self.write_value(&field.object);
                self.write(".");
                self.write_field_name(&field.field, false);
            }
            Value::StaticField(field) => self.write_static_field(field, false),
        }
    }

    // An eager receiver chain must bind to the original instance, not
    // the anonymous class's this. No arguments or mutable local reads.
    fn outer_factory(&self, value: &Value, ty: &str) -> bool {
        let Value::Invoke(call) = value else { return false };
        if call.method.return_type != ty { return false; }
        let mut cursor = value;
        while let Value::Invoke(call) = cursor {
            if !matches!(call.kind, InvokeKind::Virtual | InvokeKind::Interface)
                || !call.arguments.is_empty() || !call.method.parameters.is_empty()
                || !call.method.return_type.starts_with('L')
            {
                return false;
            }
            cursor = &call.base;
        }
        self.is_this(cursor)
    }

    fn write_outer_factory(&mut self, value: &Value) {
        if let Value::Invoke(call) = value {
            self.write_outer_factory(&call.base);
            self.write(".");
            self.write_called_method(&call.method);
            self.write("()");
        } else {
            self.write(&self.format_descriptor(self.current_class));
            self.write(".this");
        }
    }

    // Keep the lambda's own SSA variables, control flow and member spans.
    // Only its incoming registers are rebound in the anonymous method.
    fn inline_callback(&self, graph: &Graph, result: &str) -> Option<SourceOutput> {
        self.callback_at(graph,result,self.indentation + 8)
    }

    fn callback_at(&self, graph: &Graph, result: &str, indentation: usize) -> Option<SourceOutput> {
        let mut nested = MethodWriter::new(graph, self.current_class, false);
        nested.enhanced = true;
        nested.return_type = result;
        nested.nested_root = self.nested_root;
        nested.bridges = self.bridges;
        nested.indentation = indentation;
        nested.callback_parameters = graph.variables.parameter_ids();
        nested.visit_node(graph.entry);
        if !nested.deferred_declarations.is_empty() || !nested.escaped_sites.is_empty() {
            return None;
        }
        Some(nested.output)
    }

    fn write_virtual_callback(&mut self) -> Option<()> {
        if !self.enhanced || self.return_type != "V" || self.graph.rpo.len() != 1
            || self.initializer || self.constructor
        {
            return None;
        }
        let call = crate::lambda_body::tail(&self.graph.nodes[self.graph.entry].statements)?;
        let closed = self.closed_adapters.is_some_and(|set| set.contains(self.current_class));
        let graph = crate::decompiler::virtual_callback(
            self.dex?, self.current_class, self.method_idx?, call, closed,
        )?;
        let bindings = std::iter::once((&call.base, &call.method.class))
            .chain(call.arguments.iter().zip(&call.method.parameters));
        for (arg, ty) in bindings.clone() {
            let direct = match arg {
                Value::InstanceField(read) => self.is_this(&read.object)
                    && read.field.class.as_ref() == self.current_class,
                Value::Variable(id) => self.graph.variables.is_declared(*id) && !self.is_this(arg),
                _ => false,
            };
            if !direct || value_type(arg, self.graph) != Some(ty.as_str()) {
                return None;
            }
        }
        let body = self.callback_at(&graph, self.return_type, self.indentation)?;
        for (pos, (arg, ty)) in bindings.enumerate() {
            self.callback_binding(pos, ty);
            self.write_value(arg);
            self.write(";\n");
        }
        self.append_callback(body, true);
        Some(())
    }

    fn callback_binding(&mut self, position: usize, ty: &str) {
        // A parameter register may be reassigned in the callback itself.
        self.write_indent();
        self.write(&format!("{} callbackArg{position} = ", self.format_descriptor(ty)));
    }

    fn append_callback(&mut self, body: SourceOutput, virtual_receiver: bool) {
        // invokevirtual checks the receiver after evaluating the arguments,
        // before executing any code (including handlers) in the callee.
        if virtual_receiver {
            self.write_indent();
            self.write("java.util.Objects.requireNonNull(callbackArg0);\n");
        }
        self.output.append(body);
    }

    fn write_host_callback(&mut self, value: &Value, interface: &str) -> Option<()> {
        let Value::Invoke(creation) = value else {
            return None;
        };
        let init = &creation.method;
        if !self.enhanced
            || init.name != "<init>"
            || creation.kind != InvokeKind::Direct
            || !(init.class.contains("-$$Lambda$")
                || init.class.contains("$$ExternalSyntheticLambda")
                || init
                    .class
                    .strip_prefix(self.current_class.trim_end_matches(';'))
                    .is_some_and(|s| s.starts_with('$')))
            || !matches!(&creation.base,Value::NewInstance{ty} if ty == &init.class)
            || init.parameters.len() != creation.arguments.len()
        {
            return None;
        }
        if self.nested_root.is_none() && init.parameters.last().is_some_and(|p| p.ends_with("-IA;")) {
            return self.write_marker_delegate(creation, interface);
        }
        for (arg, ty) in creation.arguments.iter().zip(&init.parameters) {
            // Snapshot a parameterless static factory exactly once when the
            // adapter is created, not on every callback invocation.
            if matches!(arg,Value::Invoke(c) if c.kind == InvokeKind::Static
                && matches!(c.base,Value::BaseClass{..}) && c.arguments.is_empty()
                && c.method.parameters.is_empty() && &c.method.return_type == ty) {
                continue;
            }
            if self.outer_factory(arg, ty)
                || crate::lambda_body::captured_field(arg, ty, self.graph, self.current_class) {
                continue;
            }
            let Value::Variable(id) = arg else {
                return None;
            };
            // Moving an expression into a callback would defer evaluation.
            // Capture only the original instance or effectively final locals.
            if self.graph.variables.get(*id)?.ty.as_deref()? != ty {
                return None;
            }
            if !self.is_this(arg) {
                let mut defs = self
                    .graph
                    .nodes
                    .iter()
                    .filter(|n| n.active)
                    .flat_map(|n| &n.statements)
                    .filter(|s| s.defined_variable() == Some(*id));
                if !self.graph.variables.is_declared(*id)
                    && (!self.is_declared(*id)
                        || !matches!(defs.next(), Some(Statement::Assign { .. })))
                {
                    return None;
                }
                if defs.next().is_some() {
                    return None;
                }
            }
        }
        let mut callback = crate::lambda_body::host_callback(
            self.dex?,
            self.current_class,
            self.method_idx?,
            creation,
            interface,
        )?;
        use crate::decompiler::SamBody;
        use crate::lambda_body::ForwardArg;
        let mut inline = None;
        let mut virtual_receiver = false;
        if callback.exceptions.is_empty()
            && let [call] = callback.calls.as_mut_slice()
            && let Some(receiver) = call.receiver
            && call.target.return_type == callback.result
            && let Some(graph) = crate::lambda_body::nested_instance(self.dex?, self.current_class, &call.target,
                self.closed_adapters.is_some_and(|set|set.contains(&init.class)))
            && let Some(body) = self.inline_callback(&graph, &callback.result)
        {
            call.args.insert(0, ForwardArg::Capture(receiver));
            call.target.parameters.insert(0, call.target.class.clone());
            virtual_receiver = true;
            inline = Some(body);
        }
        if callback.exceptions.as_slice() == ["Throwable"]
            && let [call] = callback.calls.as_mut_slice()
            && call.target.class == self.current_class && call.receiver.is_none()
            && call.target.return_type == callback.result
            && let Some(body) = self.contracts.and_then(|c| c.sam_body(&init.class))
        {
            match body {
                SamBody::Rethrow(name) => {
                    call.target.name = name.clone();
                    callback.exceptions.clear();
                }
                SamBody::Inline { graph, instance } if !instance
                    || matches!(call.args.first(), Some(ForwardArg::Capture(i))
                        if creation.arguments.get(*i).is_some_and(|arg|self.is_this(arg))) => {
                    inline = self.inline_callback(graph, &callback.result);
                    if inline.is_some() {
                        callback.exceptions.clear();
                    }
                }
                _ => {}
            }
        }
        self.write("new ");
        self.write(&self.format_descriptor(&callback.interface));
        self.write("() {\n");
        self.indentation += 4;
        for (i, arg) in creation.arguments.iter().enumerate() {
            if let Value::Invoke(factory) = arg {
                self.write_indent();
                self.write(&format!("private final {} captured{i} = ",
                    self.format_descriptor(&factory.method.return_type)));
                if factory.kind == InvokeKind::Static {
                    self.write_value(arg);
                } else {
                    self.write_outer_factory(arg);
                }
                self.write(";\n");
            }
            if let Value::InstanceField(read) = arg {
                self.write_indent();
                self.write(&format!(
                    "private final {} captured{i} = {}.this.",
                    self.format_descriptor(&read.field.ty),
                    self.format_descriptor(self.current_class)
                ));
                self.write_field_name(&read.field, false);
                self.write(";\n");
            }
        }
        self.write_indent();
        self.write("@Override public ");
        self.write(&self.format_descriptor(&callback.result));
        self.write(" ");
        self.write(&crate::types::java_identifier(&callback.name));
        self.write("(");
        for (i, ty) in callback.parameters.iter().enumerate() {
            if i > 0 {
                self.write(", ");
            }
            self.write(&format!("{} arg{i}", self.format_descriptor(ty)));
        }
        self.write(")");
        if !callback.exceptions.is_empty() {
            self.write(" throws ");
            self.write(&callback.exceptions.join(", "));
        }
        self.write(" {\n");
        self.indentation += 4;
        for call in callback.calls {
            if inline.is_none() {
                self.write_indent();
                if callback.result != "V" {
                    self.write("return ");
                }
                if let Some(i) = call.receiver {
                    self.write_capture(i, &creation.arguments[i]);
                } else {
                    self.write(&self.format_descriptor(self.current_class));
                }
                self.write(".");
                self.write_called_method(&call.target);
                self.write("(");
            }
            for (pos, arg) in call.args.into_iter().enumerate() {
                if inline.is_some() {
                    self.callback_binding(pos, &call.target.parameters[pos]);
                } else if pos > 0 {
                    self.write(", ");
                }
                match arg {
                    ForwardArg::Capture(i) => self.write_capture(i, &creation.arguments[i]),
                    ForwardArg::This => self.write("this"),
                    ForwardArg::Parameter { index, cast, unbox } => {
                        if let Some(cast) = cast {
                            self.write(&format!(
                                "(({}) arg{index})",
                                self.format_descriptor(&cast)
                            ));
                        } else {
                            self.write(&format!("arg{index}"));
                        }
                        if let Some(unbox) = unbox {
                            self.write(".");
                            self.write_called_method(&unbox);
                            self.write("()");
                        }
                    }
                }
                if inline.is_some() {
                    self.write(";\n");
                }
            }
            if let Some(body) = inline.take() {
                self.append_callback(body, virtual_receiver);
            } else {
                self.write(");\n");
            }
        }
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        self.indentation -= 4;
        self.write_indent();
        self.write("}");
        Some(())
    }

    fn write_capture(&mut self, index: usize, arg: &Value) {
        if matches!(arg, Value::InstanceField(_) | Value::Invoke(_)) {
            self.write(&format!("this.captured{index}"));
        } else if self.is_this(arg) {
            self.write(&self.format_descriptor(self.current_class));
            self.write(".this");
        } else {
            self.write_value(arg);
        }
    }

    fn write_called_method(&mut self, method: &MethodReference) {
        let start = self.output.source.len();
        self.write(&crate::types::java_identifier(&method.name));
        self.output.member_references.push(MemberReference {
            start,
            end: self.output.source.len(),
            kind: MemberKind::Method,
            class: method.class.clone(),
            name: method.name.clone(),
            descriptor: method_descriptor(method),
            declaration: false,
            synthetic: false,
        });
    }

    fn should_skip_constructor(&self, value: &Value) -> bool {
        matches!(
            value,
            Value::Invoke(invoke) if self.constructor
                && invoke.method.name == "<init>"
                && invoke.arguments.is_empty()
                && invoke.method.class != self.current_class
                && self.is_this(&invoke.base)
        )
    }

    fn extract_string_builder_parts(value: &Value) -> Option<Vec<&Value>> {
        let Value::Invoke(invoke) = value else {
            return None;
        };
        if invoke.method.class != "Ljava/lang/StringBuilder;" {
            return None;
        }
        if invoke.method.name == "<init>" {
            if !matches!(&invoke.base, Value::NewInstance { ty } if ty == "Ljava/lang/StringBuilder;") {
                return None;
            }
            if invoke.arguments.is_empty() {
                return Some(Vec::new());
            }
            if invoke.arguments.len() == 1 {
                return match invoke.method.parameters.first().map(String::as_str) {
                    Some("I") => Some(Vec::new()),
                    Some("Ljava/lang/String;") => Some(vec![&invoke.arguments[0]]),
                    _ => None,
                };
            }
            return None;
        }
        if invoke.method.name == "append" && invoke.arguments.len() == 1 {
            let mut parts = Self::extract_string_builder_parts(&invoke.base)?;
            parts.push(&invoke.arguments[0]);
            return Some(parts);
        }
        None
    }

    fn is_this(&self, value: &Value) -> bool {
        matches!(
            value,
            Value::Variable(variable) if self.graph.variables.is_this(*variable)
        )
    }

    fn write_constant(&mut self, constant: &Constant) {
        match &constant.value {
            ConstantValue::String(value) => self.write(&escape_java_string(value)),
            ConstantValue::Integer { value, ty: "Z" } => {
                self.write(if *value == 0 { "false" } else { "true" });
            }
            ConstantValue::Integer { ty: "L", .. } if self.enhanced => {
                self.write("null");
            }
            ConstantValue::Integer { value, ty: "C" } if self.enhanced => {
                self.write(&format_java_char(*value as u16));
            }
            ConstantValue::Integer { value, ty: "F" } if self.enhanced => {
                let bits = (*value as i32) as u32;
                self.write(&format_java_f32(f32::from_bits(bits)));
            }
            ConstantValue::Integer { value, ty: "D" } if self.enhanced => {
                let bits = *value as u64;
                self.write(&format_java_f64(f64::from_bits(bits)));
            }
            ConstantValue::Integer { value, ty: "J" }
                if self.enhanced && (*value > i64::from(i32::MAX) || *value < i64::from(i32::MIN)) =>
            {
                self.write_i64(*value);
                self.write("L");
            }
            ConstantValue::Integer { value, .. } => self.write_i64(*value),
        }
    }

    fn write_read(&mut self, variable: VariableId) {
        if let Some((arg,cond,negate))=self.constructor_condition && arg==variable {
            self.constructor_condition=None;
            self.write("(");
            self.write_condition(cond,negate);
            self.write(")");
            return;
        }
        // A register first encountered in a latch expression or argument
        // cannot declare its type there. Do not invent an initializer.
        if !self.is_declared(variable)
            && !self.graph.variables.is_declared(variable)
            && !self.graph.variables.is_this(variable)
            && !self.graph.variables.is_super(variable)
        {
            let info = self.graph.variables.get(variable).expect("registered input");
            let ty = self.format_descriptor(&self.resolved_var_descriptor(info.ty.as_deref()));
            let name = self.graph.variables.name(variable).unwrap_or("unknown");
            self.deferred_declarations.push_str(&format!("        {ty} v{name};\n"));
            self.mark_declared(variable);
        }
        self.write_variable(variable);
    }

    fn write_variable(&mut self, variable: VariableId) {
        if let Some(pos) = self.callback_parameters.iter().position(|&arg|arg == variable) {
            self.write(&format!("callbackArg{pos}"));
            return;
        }
        let info = self
            .graph
            .variables
            .get(variable)
            .expect("IR references a registered variable");
        if self.graph.variables.is_this(variable) {
            self.write("this");
            return;
        }
        if self.graph.variables.is_super(variable) {
            self.write("super");
            return;
        }
        if self.graph.variables.is_declared(variable) {
            self.write("p");
            match self.graph.variables.name(variable) {
                Some(name) => self.write(name),
                None => {
                    if let VariableId::Register(register) = variable {
                        self.write_u64(u64::from(register));
                    }
                }
            }
            return;
        }
        if !self.is_declared(variable) {
            self.mark_declared(variable);
            let start = self.output.source.len();
            self.write(&self.format_descriptor(&self.resolved_var_descriptor(info.ty.as_deref())));
            self.write(" ");
            if self.enhanced && !self.scope_starts.is_empty() {
                self.local_sites.insert(variable, (self.scope_starts.len() - 1, start, self.output.source.len()));
            }
        }
        self.write_variable_name(variable);
    }

    fn format_descriptor(&self, descriptor: &str) -> String {
        if self.enhanced {
            descriptor_to_java_enhanced(descriptor)
        } else {
            descriptor_to_java(descriptor)
        }
    }

    fn resolved_var_descriptor(&self, ty: Option<&str>) -> String {
        if self.enhanced {
            match ty {
                None | Some("V" | "U" | "W" | "O" | "unknownType") => "Object".to_owned(),
                Some(other) => other.to_owned(),
            }
        } else {
            ty.unwrap_or("unknownType").to_owned()
        }
    }

    fn binary_operator_str(&self, op: BinaryOp) -> &'static str {
        if self.enhanced && op == BinaryOp::UnsignedShiftRight {
            ">>>"
        } else {
            binary_operator(op)
        }
    }

    fn is_declared(&self, variable: VariableId) -> bool {
        self.graph
            .variables
            .dense_index(variable)
            .is_some_and(|index| self.declared[index])
    }

    fn mark_declared(&mut self, variable: VariableId) {
        if let Some(index) = self.graph.variables.dense_index(variable) {
            self.declared[index] = true;
        }
    }

    fn write_variable_name(&mut self, variable: VariableId) {
        if let Some(&(depth, lo, hi)) = self.local_sites.get(&variable)
            && self.scope_starts.get(depth).is_none_or(|start| *start > lo)
        {
            self.local_sites.remove(&variable);
            self.escaped_sites.push((lo, hi));
            let ty = self.graph.variables.get(variable).and_then(|v| v.ty.as_deref());
            let ty = self.format_descriptor(&self.resolved_var_descriptor(ty));
            let name = self.graph.variables.name(variable).unwrap_or("unknown");
            self.deferred_declarations.push_str(&format!("        {ty} v{name};\n"));
        }
        self.output.source.push('v');
        match self.graph.variables.name(variable) {
            Some(name) => self.output.source.push_str(name),
            None => self.output.source.push_str("unknown"),
        }
        self.mark_declared(variable);
    }

    fn write_declaration(&mut self, variable: VariableId) {
        if self.is_declared(variable) {
            return;
        }
        let info = self
            .graph
            .variables
            .get(variable)
            .expect("declaration references a registered variable");
        let start = self.output.source.len();
        self.write_indent();
        self.write(&self.format_descriptor(&self.resolved_var_descriptor(info.ty.as_deref())));
        self.write(" ");
        self.write_variable_name(variable);
        self.write(";\n");
        if self.enhanced && !self.scope_starts.is_empty() {
            self.local_sites.insert(variable, (self.scope_starts.len() - 1, start, self.output.source.len()));
        }
    }

    fn write_static_field(&mut self, field: &FieldReference, declaration: bool) {
        self.write(&self.format_descriptor(field.class.as_ref()));
        self.write(".");
        self.write_field_name(field, declaration);
    }

    fn write_field_name(&mut self, field: &FieldReference, declaration: bool) {
        let start = self.output.source.len();
        self.write(&crate::types::java_identifier(&field.name));
        self.output.member_references.push(MemberReference {
            start,
            end: self.output.source.len(),
            kind: MemberKind::Field,
            class: field.class.to_string(),
            name: field.name.to_string(),
            descriptor: field.ty.to_string(),
            declaration,
            synthetic: false,
        });
    }

    fn write_indent(&mut self) {
        self.output
            .source
            .extend(std::iter::repeat_n(' ', self.indentation));
    }

    fn write(&mut self, value: &str) {
        self.output.source.push_str(value);
    }

    fn write_u64(&mut self, mut value: u64) {
        let mut digits = [0_u8; 20];
        let mut start = digits.len();
        loop {
            start -= 1;
            digits[start] = b'0' + (value % 10) as u8;
            value /= 10;
            if value == 0 {
                break;
            }
        }
        // Decimal digits are always valid UTF-8.
        self.write(unsafe { std::str::from_utf8_unchecked(&digits[start..]) });
    }

    fn write_i64(&mut self, value: i64) {
        if value < 0 {
            self.write("-");
        }
        self.write_u64(value.unsigned_abs());
    }
}

pub fn binary_operator(op: BinaryOp) -> &'static str {
    match op {
        BinaryOp::Compare | BinaryOp::CompareNaNLow | BinaryOp::CompareNaNHigh => "cmp",
        BinaryOp::Add => "+",
        BinaryOp::Subtract => "-",
        BinaryOp::Multiply => "*",
        BinaryOp::Divide => "/",
        BinaryOp::Remainder => "%",
        BinaryOp::And => "&",
        BinaryOp::Or => "|",
        BinaryOp::Xor => "^",
        BinaryOp::ShiftLeft => "<<",
        BinaryOp::ShiftRight | BinaryOp::UnsignedShiftRight => ">>",
        BinaryOp::Equal => "==",
        BinaryOp::NotEqual => "!=",
        BinaryOp::Less => "<",
        BinaryOp::GreaterEqual => ">=",
        BinaryOp::Greater => ">",
        BinaryOp::LessEqual => "<=",
        BinaryOp::InstanceOf => "instanceof",
    }
}

pub fn escape_java_string(value: &str) -> String {
    let mut escaped = String::with_capacity(value.len() + 2);
    escaped.push('"');
    for character in value.chars() {
        match character {
            '\'' | '"' | '\\' => {
                escaped.push('\\');
                escaped.push(character);
            }
            '\r' => escaped.push_str("\\r"),
            '\n' => escaped.push_str("\\n"),
            '\t' => escaped.push_str("\\t"),
            ' '..='~' => escaped.push(character),
            character => {
                for unit in character.encode_utf16(&mut [0; 2]) {
                    escaped.push_str(&format!("\\u{unit:04x}"));
                }
            }
        }
    }
    escaped.push('"');
    escaped
}

// Java unboxes and promotes unlike numeric wrappers in a conditional
// expression, changing the class of the selected object (or throwing on null).
fn promotes_boxed_numbers(left: &Value, right: &Value, graph: &Graph) -> bool {
    let boxed = |value: &Value| {
        let ty = match value {
            Value::Invoke(call) if call.method.name == "<init>" => call.method.class.as_str(),
            _ => value_type(value, graph)?,
        };
        ["Ljava/lang/Byte;", "Ljava/lang/Short;", "Ljava/lang/Character;",
         "Ljava/lang/Integer;", "Ljava/lang/Long;", "Ljava/lang/Float;", "Ljava/lang/Double;"]
            .iter().position(|&name| name == ty)
    };
    matches!((boxed(left), boxed(right)), (Some(a), Some(b)) if a != b)
}

fn value_type<'a>(value: &'a Value, graph: &'a Graph) -> Option<&'a str> {
    match value {
        Value::Variable(variable) => graph
            .variables
            .get(*variable)
            .and_then(|variable| variable.ty.as_deref()),
        Value::Constant(constant) => Some(constant.ty()),
        Value::NewInstance { ty } => Some(ty),
        Value::NewArray(array) => Some(&array.ty),
        Value::FilledArray(array) => Some(&array.ty),
        Value::CheckCast(cast) => Some(&cast.descriptor),
        Value::Binary(binary) => Some(binary.ty),
        Value::Unary(unary) => Some(unary.ty),
        Value::Invoke(invoke) => Some(&invoke.method.return_type),
        Value::ArrayLength(_) => Some("I"),
        Value::ArrayLoad(load) => value_type(&load.array, graph)
            .and_then(|ty| ty.strip_prefix('['))
            .or(load.ty),
        Value::InstanceField(field) => Some(field.field.ty.as_ref()),
        Value::StaticField(field) => Some(field.ty.as_ref()),
        Value::BaseClass { .. } => None,
    }
}

// Even a synthetic outer-instance capture can be observed by a callback
// from super(). Require a local proof, never a superclass-name heuristic.
fn transparent_parent(
    dex: &crate::dex::DexFile<'_>, owner: &str, method: &MethodReference, captures: &[Statement],
    parents:&crate::constructor::ParentIndex,
) -> Option<bool> {
    let child = dex.class(owner)?;
    if crate::constructor::finalizer(dex, child) {return None;}
    if dex.class_superclass(child).ok()?? != method.class { return None; }
    for statement in captures {
        let Statement::InstancePut(store) = statement else { return None };
        let declared = child.instance_fields.iter().any(|f| {
            // final synthetic, not volatile or static
            f.access_flags & 0x1058 == 0x1010 && dex.field(f.field_idx).is_ok_and(|field|
                field.class == owner && field.name == store.field.name.as_ref()
                    && field.ty == store.field.ty.as_ref())
        });
        if !declared { return None; }
    }
    Some(parents.transparent(dex, &method.class, method_descriptor(method)))
}

fn is_void_super_invoke(value: &Value) -> bool {
    matches!(
        value,
        Value::Invoke(invoke)
            if invoke.kind == InvokeKind::Super && invoke.method.return_type == "V"
    )
}

fn method_descriptor(method: &MethodReference) -> String {
    format!(
        "({}){}",
        method.parameters.concat(),
        method.return_type
    )
}

// Payload width alone cannot distinguish int[] from float[]. Use the
// allocation descriptor and preserve noncanonical NaN bits.
fn format_array_data(element_width: u16, size: u32, data: &[u8], ty: Option<&str>) -> String {
    let width = match element_width {
        1 | 2 | 4 | 8 => usize::from(element_width),
        _ => 1,
    };
    let count = usize::try_from(size).unwrap_or(usize::MAX);
    data.chunks_exact(width)
        .take(count)
        .map(|bytes| match (width, ty) {
            (1, Some("[Z")) => (bytes[0] != 0).to_string(),
            (2, Some("[C")) => format_java_char(u16::from_le_bytes([bytes[0], bytes[1]])),
            (4, Some("[F")) => {
                let bits = u32::from_le_bytes(bytes.try_into().unwrap());
                let value = f32::from_bits(bits);
                if value.is_nan() && bits != 0x7fc00000 {
                    format!("java.lang.Float.intBitsToFloat(0x{bits:08x})")
                } else {
                    format_java_f32(value)
                }
            }
            (8, Some("[J")) => format!("{}L", i64::from_le_bytes(bytes.try_into().unwrap())),
            (8, Some("[D")) => {
                let bits = u64::from_le_bytes(bytes.try_into().unwrap());
                let value = f64::from_bits(bits);
                if value.is_nan() && bits != 0x7ff8000000000000 {
                    format!("java.lang.Double.longBitsToDouble(0x{bits:016x}L)")
                } else {
                    format_java_f64(value)
                }
            }
            (1, _) => i8::from_le_bytes([bytes[0]]).to_string(),
            (2, _) => i16::from_le_bytes([bytes[0], bytes[1]]).to_string(),
            (4, _) => i32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]).to_string(),
            (8, _) => format_dad_f64(f64::from_le_bytes([
                bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7],
            ])),
            _ => unreachable!(),
        })
        .collect::<Vec<_>>()
        .join(", ")
}

fn format_dad_f64(value: f64) -> String {
    if value.is_nan() {
        return "nan".to_owned();
    }
    if value == f64::INFINITY {
        return "inf".to_owned();
    }
    if value == f64::NEG_INFINITY {
        return "-inf".to_owned();
    }
    let mut rendered = format!("{value:?}");
    if let Some(exponent) = rendered.find('e') {
        let has_sign = matches!(rendered.as_bytes()[exponent + 1], b'+' | b'-');
        let exponent_digits = rendered.len() - exponent - 1 - usize::from(has_sign);
        if !has_sign {
            rendered.insert(exponent + 1, '+');
        }
        if exponent_digits < 2 {
            rendered.insert(exponent + 2, '0');
        }
    }
    rendered
}

pub fn format_java_f32(value: f32) -> String {
    if value.is_nan() {
        return "Float.NaN".to_owned();
    }
    if value == f32::INFINITY {
        return "Float.POSITIVE_INFINITY".to_owned();
    }
    if value == f32::NEG_INFINITY {
        return "Float.NEGATIVE_INFINITY".to_owned();
    }
    format!("{value:?}f")
}

pub fn format_java_f64(value: f64) -> String {
    if value.is_nan() {
        return "Double.NaN".to_owned();
    }
    if value == f64::INFINITY {
        return "Double.POSITIVE_INFINITY".to_owned();
    }
    if value == f64::NEG_INFINITY {
        return "Double.NEGATIVE_INFINITY".to_owned();
    }
    format!("{value:?}")
}

pub fn format_java_char(unit: u16) -> String {
    match unit {
        0x08 => "'\\b'".to_owned(),
        0x09 => "'\\t'".to_owned(),
        0x0a => "'\\n'".to_owned(),
        0x0c => "'\\f'".to_owned(),
        0x0d => "'\\r'".to_owned(),
        0x27 => "'\\''".to_owned(),
        0x5c => "'\\\\'".to_owned(),
        0x20..=0x7e => format!("'{}'", char::from(unit as u8)),
        _ => format!("'\\u{unit:04x}'"),
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn java_unicode_escapes_are_utf16_units() {
        assert_eq!(super::escape_java_string("a\u{10400}b"), "\"a\\ud801\\udc00b\"");
    }
    use super::{format_array_data, format_dad_f64, format_java_char, format_java_f32, format_java_f64};
    use crate::types::descriptor_to_java_enhanced;

    #[test]
    fn nested_posttest_skips_latch_on_outer_try_backedge() {
        use crate::graph::Graph;
        use crate::ir::opcode::{BlockKind, LoweredBlock, LoweredMethod};
        use super::LoopKind;
        let blocks = (0..5).map(|i| LoweredBlock {
            start: i, end: i + 1, kind: BlockKind::Statement,
            statements: vec![], predecessors: vec![], successors: vec![],
            exception_successors: vec![], exception_handlers: vec![],
            branch_true: None, branch_false: None, exception: None,
        }).collect();
        let mut graph = Graph::from_lowered(LoweredMethod { variables: Default::default(), blocks });
        let nodes = &mut graph.nodes;
        nodes[0].kind = BlockKind::Loop;
        nodes[0].loop_kind = LoopKind::Endless;
        nodes[0].wrapped = Some(1);
        nodes[0].loop_nodes = vec![0, 1, 2, 3];
        nodes[1].kind = BlockKind::Loop;
        nodes[1].loop_kind = LoopKind::PostTest;
        nodes[1].wrapped = Some(2);
        nodes[1].latch = Some(3);
        nodes[1].loop_nodes = vec![1, 2, 3];
        nodes[2].kind = BlockKind::Condition;
        nodes[2].branch_true = Some(4);
        nodes[2].branch_false = Some(3);
        nodes[2].successors = vec![4, 3];
        nodes[3].kind = BlockKind::Condition;
        nodes[4].kind = BlockKind::Try;
        nodes[4].wrapped = Some(0);
        nodes[4].successors = vec![0];
        let mut writer = super::MethodWriter::new(&graph, "LExample;", false);
        writer.enhanced = true;
        writer.visited[4] = true;
        let source = writer.write_body().source;
        assert!(source.contains("loop0:\n        while(true)"));
        assert!(source.find("continue loop0;").unwrap() < source.find("} while(").unwrap());
    }

    #[test]
    fn sibling_scope_hoists_only_the_escaped_declaration() {
        use crate::graph::Graph;
        use crate::ir::opcode::{BlockKind, LoweredBlock, LoweredMethod};
        use crate::ir::{AssignKind, FieldReference, Statement, Value, VariableTable};

        let mut variables = VariableTable::default();
        let shared = variables.register(1);
        let local = variables.register(2);
        for id in [shared, local] {
            variables.get_mut(id).unwrap().ty = Some("I".into());
        }
        let field = |name: &str| Statement::Assign {
            lhs: Some(shared), kind: AssignKind::Normal,
            rhs: Value::StaticField(Box::new(FieldReference {
                class: "LExample;".into(), name: name.into(), ty: "I".into(),
            })),
        };
        let mut blocks = Vec::new();
        for i in 0..3 {
            blocks.push(LoweredBlock {
                start: i, end: i + 1,
                kind: if i == 0 { BlockKind::Condition } else { BlockKind::Return },
                statements: match i {
                    0 => vec![],
                    1 => vec![field("FIRST"), Statement::Assign {
                        lhs: Some(local), kind: AssignKind::Move, rhs: Value::Variable(shared),
                    }],
                    _ => vec![field("SECOND")],
                },
                predecessors: vec![], successors: if i == 0 { vec![1, 2] } else { vec![] },
                exception_successors: vec![], exception_handlers: vec![],
                branch_true: (i == 0).then_some(1), branch_false: (i == 0).then_some(2),
                exception: None,
            });
        }
        let graph = Graph::from_lowered(LoweredMethod { variables, blocks });
        let mut writer = super::MethodWriter::new(&graph, "LExample;", false);
        writer.enhanced = true;
        let out = writer.write_body();
        assert_eq!(out.source.matches("int v1").count(), 1);
        assert!(out.source.contains("int v1;\n        if ("));
        assert!(out.source.contains("v1 = Example.FIRST;\n            int v2 = v1;"));
        assert!(out.source.contains("} else {\n            v1 = Example.SECOND;"));
        let names: Vec<_> = out.member_references.iter()
            .map(|r| &out.source[r.start..r.end]).collect();
        assert_eq!(names, ["FIRST", "SECOND"]);
    }

    #[test]
    fn super_order_requires_an_unobservable_prefix() {
        use crate::graph::Graph;
        use crate::ir::opcode::{BlockKind, LoweredBlock, LoweredMethod};
        use crate::ir::{AssignKind, FieldReference, InstancePutStatement, InvokeExpression,
            InvokeKind, MethodReference, Statement, Value, VariableTable};

        let mut variables = VariableTable::default();
        let this = variables.register(0);
        variables.set_is_this(this, true);
        let arg = variables.register(1);
        variables.set_declared(arg, true);
        let local = variables.register(2);
        let capture = Statement::InstancePut(Box::new(InstancePutStatement {
            object: Value::Variable(this), value: Value::Variable(arg),
            field: FieldReference { class: "LChild;".into(), name: "this$0".into(), ty: "I".into() },
        }));
        let parent = Statement::Assign {
            lhs: None, kind: AssignKind::Normal,
            rhs: Value::Invoke(Box::new(InvokeExpression {
                kind: InvokeKind::Direct, base: Value::Variable(this),
                method: MethodReference { class: "LParent;".into(), name: "<init>".into(),
                    parameters: vec!["I".into()], return_type: "V".into() },
                arguments: vec![Value::Variable(arg)],
            })),
        };
        let mut graph = Graph::from_lowered(LoweredMethod { variables, blocks: vec![LoweredBlock {
            start: 0, end: 1, kind: BlockKind::Return, statements: vec![capture, parent],
            predecessors: vec![], successors: vec![], exception_successors: vec![],
            exception_handlers: vec![], branch_true: None, branch_false: None, exception: None,
        }]});
        let render = |graph: &Graph, proof| {
            let mut w = super::MethodWriter::new(graph, "LChild;", true);
            w.enhanced = true;
            w.first_delegation = w.delegation_index(|_, _| proof);
            w.write_body()
        };
        let unknown = render(&graph, false);
        assert!(unknown.source.contains("this.this$0 = p1;\n        super(p1);"));
        let safe = render(&graph, true);
        assert!(safe.source.contains("super(p1);\n        this.this$0 = p1;"));
        let field = &safe.member_references[0];
        assert_eq!(&safe.source[field.start..field.end], "this$0");
        graph.nodes[0].statements[0] = Statement::MonitorEnter(Value::Variable(arg));
        assert!(super::MethodWriter::new(&graph, "LChild;", true).delegation_index(|_, _| true).is_none());
        graph.nodes[0].statements.remove(0);
        graph.nodes[0].declarations.push(local);
        let declared = render(&graph, false);
        assert!(declared.source.contains("{\n        super(p1);\n        Object v2;"));
    }

    #[test]
    fn else_if_requires_a_visitable_target() {
        use crate::graph::Graph;
        use crate::ir::opcode::{BlockKind, LoweredBlock, LoweredMethod};

        let blocks = (0..4).map(|i| {
            let branch = i < 2;
            LoweredBlock {
                start: i, end: i + 1,
                kind: if branch { BlockKind::Condition } else { BlockKind::Return },
                statements: vec![], predecessors: vec![],
                successors: if branch { vec![2, 1 + i as usize * 2] } else { vec![] },
                exception_successors: vec![], exception_handlers: vec![],
                branch_true: branch.then_some(2),
                branch_false: branch.then_some(1 + i as usize * 2),
                exception: None,
            }
        }).collect();
        let graph = Graph::from_lowered(LoweredMethod { variables: Default::default(), blocks });
        for state in ["fresh", "seen", "outer_join"] {
            let mut writer = super::MethodWriter::new(&graph, "LExample;", false);
            writer.enhanced = true;
            match state {
                "seen" => writer.visited[1] = true,
                "outer_join" => writer.switch_follow.push(Some(1)),
                _ => {}
            }
            writer.visit_node(0);
            assert!(!writer.in_else_if, "leaked else prefix in {state}");
            let text = writer.output.source;
            assert_eq!(text.contains("} else if ("), state == "fresh", "{text}");
            assert!(!text.ends_with("} else "), "{text}");
            assert_eq!(text.matches('{').count(), text.matches('}').count(), "{text}");
        }
    }

    #[test]
    fn typed_array_data_distinguishes_equal_widths() {
        let bits = (-0.0_f32).to_le_bytes();
        assert_eq!(format_array_data(4, 1, &bits, Some("[F")), "-0.0f");
        assert_eq!(format_array_data(4, 1, &bits, Some("[I")), "-2147483648");
        let bits = 0x7ff8000000000001_u64.to_le_bytes();
        assert_eq!(format_array_data(8, 1, &bits, Some("[J")), "9221120237041090561L");
        assert_eq!(format_array_data(8, 1, &bits, Some("[D")),
            "java.lang.Double.longBitsToDouble(0x7ff8000000000001L)");
        assert_eq!(format_array_data(2, 1, &[255, 255], Some("[C")), "'\\uffff'");
        assert_eq!(format_array_data(1, 2, &[1, 0], Some("[Z")), "true, false");
    }

    #[test]
    fn dad_f64_format_preserves_float_identity_bits_ut() {
        assert_eq!(format_dad_f64(-90.0), "-90.0");
        assert_eq!(format_dad_f64(1228.8), "1228.8");
        assert_eq!(format_dad_f64(7.411e-320), "7.411e-320");
        assert_eq!(format_dad_f64(1.0e16), "1e+16");
        assert_eq!(format_dad_f64(1.0e-5), "1e-05");
        assert_eq!(format_dad_f64(-0.0), "-0.0");
        assert_eq!(format_dad_f64(f64::NAN), "nan");
        assert_eq!(format_dad_f64(f64::INFINITY), "inf");
        assert_eq!(format_dad_f64(f64::NEG_INFINITY), "-inf");
    }

    #[test]
    fn java_float_and_double_format_renders_valid_literals_ut() {
        assert_eq!(format_java_f32(1.0), "1.0f");
        assert_eq!(format_java_f32(-1.0), "-1.0f");
        assert_eq!(format_java_f32(0.1), "0.1f");
        assert_eq!(format_java_f32(f32::NAN), "Float.NaN");
        assert_eq!(format_java_f32(f32::INFINITY), "Float.POSITIVE_INFINITY");
        assert_eq!(
            format_java_f32(f32::NEG_INFINITY),
            "Float.NEGATIVE_INFINITY"
        );
        assert_eq!(format_java_f64(1000.0), "1000.0");
        assert_eq!(format_java_f64(f64::NAN), "Double.NaN");
        assert_eq!(format_java_f64(f64::INFINITY), "Double.POSITIVE_INFINITY");
        assert_eq!(
            format_java_f64(f64::NEG_INFINITY),
            "Double.NEGATIVE_INFINITY"
        );
        assert_eq!(format_java_char(47), "'/'");
        assert_eq!(format_java_char(10), "'\\n'");
        assert_eq!(format_java_char(39), "'\\''");
        assert_eq!(descriptor_to_java_enhanced("Ljava/lang/String;"), "String");
        assert_eq!(
            descriptor_to_java_enhanced("Ljava/lang/ref/SoftReference;"),
            "java.lang.ref.SoftReference"
        );
    }
}

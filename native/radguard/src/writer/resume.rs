//! An integer state dispatch may enter several successive joins, not just
//! its if_follow. In particular Kotlin calls and resumed states assign the
//! same SSA locals along different paths. A visited bit is not a transfer
//! of control: each such predecessor must reach its own continuation.
use super::*;
use crate::graph::Node;
use std::collections::HashSet;

fn state_test(node: &Node) -> Option<VariableId> {
    let [
        Statement::Condition {
            op: BinaryOp::Equal | BinaryOp::NotEqual,
            left: Value::Variable(state),
            right:
                None
                | Some(Value::Constant(Constant {
                    value: ConstantValue::Integer { .. },
                })),
        },
    ] = node.statements.as_slice()
    else {
        return None;
    };
    (node.kind == BlockKind::Condition).then_some(*state)
}

impl MethodWriter<'_> {
    pub(super) fn resume_joins(&self, root: NodeId) -> Option<Vec<NodeId>> {
        if !self.enhanced
            || self.in_else_if
            || self.dispatch_join.is_some()
            || self.continue_header.is_some()
            || self.if_follow.len() != 1
            || self.try_follow.len() != 1
            || self.switch_follow.len() != 1
        {
            return None;
        }
        let nodes = &self.graph.nodes;
        let state = state_test(&nodes[root])?;
        if !nodes[root]
            .successors
            .iter()
            .any(|&id| state_test(&nodes[id]) == Some(state))
        {
            return None;
        }
        let exit = nodes[root].if_follow?;
        if !matches!(nodes[exit].statements.as_slice(), [Statement::Return(_)])
            || nodes[exit].kind != BlockKind::Return
            || !nodes[exit].declarations.is_empty()
            || !nodes[exit].successors.is_empty()
            || nodes[exit].catch_source
            || nodes[exit].catch_target
        {
            return None;
        }

        // Collect direct restore arms from comparisons against the same SSA
        // value. Ordinary if/else ladders with a single join need no labels.
        let mut test = root;
        let mut joins = Vec::new();
        loop {
            let mut next_test = None;
            for &arm in &nodes[test].successors {
                let n = &nodes[arm];
                if n.rpo <= nodes[test].rpo {
                    return None;
                }
                if state_test(n) == Some(state) {
                    if next_test.replace(arm).is_some() {
                        return None;
                    }
                } else if n.kind == BlockKind::Statement
                    && let [join] = n.successors.as_slice()
                    && *join != exit
                    && nodes[*join].predecessors.len() > 1
                    && nodes[*join].kind == BlockKind::Statement
                {
                    joins.push(*join);
                }
            }
            let Some(next) = next_test else { break };
            test = next;
        }
        joins.sort_unstable_by_key(|&id| nodes[id].rpo);
        joins.dedup();
        if joins.len() < 2 {
            return None;
        }
        let last = *joins.last()?;
        let targets: HashSet<_> = joins.iter().copied().collect();
        let mut prefix = HashSet::new();
        let mut pending = vec![root];
        while let Some(id) = pending.pop() {
            if id == exit || !prefix.insert(id) {
                continue;
            }
            let n = &nodes[id];
            if !n.active
                || (id != root && self.visited[id])
                || n.catch_source
                || n.catch_target
                || !n.catch_handlers.is_empty()
                || !n.catch_predecessors.is_empty()
                || (id != root && n.predecessors.len() > 1 && !targets.contains(&id))
            {
                return None;
            }
            // The last continuation can contain loops; preserve the ordinary
            // structurer for this tail instead of expanding its back edges.
            if id == last {
                continue;
            }
            match n.kind {
                BlockKind::Statement if n.successors.len() == 1 => {}
                BlockKind::Condition
                    if n.successors.len() == 2
                        && matches!(n.statements.as_slice(), [Statement::Condition { .. }])
                        && n.branch_true != n.branch_false
                        && n.successors.contains(&n.branch_true?)
                        && n.successors.contains(&n.branch_false?) => {}
                BlockKind::Throw | BlockKind::Return
                    if n.successors.is_empty()
                        && matches!(
                            n.statements.last(),
                            Some(Statement::Return(_) | Statement::Throw(_))
                        ) => {}
                _ => return None,
            }
            if n.successors.iter().any(|&s| nodes[s].rpo <= n.rpo) {
                return None;
            }
            pending.extend(&n.successors);
        }
        // No bypass entries (including a late back edge from the tail).
        // Every predecessor contributes its original, path-specific stores.
        if !targets.is_subset(&prefix)
            || prefix.iter().any(|&id| {
                id != root
                    && nodes[id]
                        .predecessors
                        .iter()
                        .any(|p| !prefix.contains(p) || *p == last)
            })
            || nodes[root]
                .predecessors
                .iter()
                .any(|&p| nodes[p].rpo >= nodes[root].rpo)
        {
            return None;
        }
        Some(joins)
    }

    pub(super) fn write_resumptions(&mut self, root: NodeId, joins: Vec<NodeId>) {
        let mut targets = HashSet::new();
        for &id in joins.iter().rev() {
            targets.insert(id);
            self.write_indent();
            self.write(&format!("resume{id}: {{\n"));
            self.scope_starts.push(self.output.source.len());
            self.indentation += 4;
        }
        let mut start = root;
        for id in joins {
            self.write_resume_arm(start, &targets);
            self.indentation -= 4;
            self.scope_starts.pop();
            self.write_indent();
            self.write("}\n");
            targets.remove(&id);
            start = id;
        }
        self.visit_node(start);
    }

    fn write_resume_arm(&mut self, mut id: NodeId, targets: &HashSet<NodeId>) {
        loop {
            if targets.contains(&id) {
                self.write_indent();
                self.write(&format!("break resume{id};\n"));
                return;
            }
            let n = &self.graph.nodes[id];
            if !self.visited[id] {
                self.visited[id] = true;
                for &var in &n.declarations {
                    self.write_declaration(var);
                }
            }
            if n.kind == BlockKind::Condition {
                self.write_indent();
                self.write("if (");
                self.write_condition(id, false);
                self.write(") {\n");
                for (i, arm) in [n.branch_true, n.branch_false].into_iter().enumerate() {
                    if i == 1 {
                        self.write_indent();
                        self.write("} else {\n");
                    }
                    self.indentation += 4;
                    self.scope_starts.push(self.output.source.len());
                    self.write_resume_arm(arm.unwrap(), targets);
                    self.scope_starts.pop();
                    self.indentation -= 4;
                }
                self.write_indent();
                self.write("}\n");
                return;
            }
            self.visit_statements(id);
            let [next] = n.successors.as_slice() else {
                return;
            };
            id = *next;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::VariableTable;
    use crate::ir::opcode::{LoweredBlock, LoweredMethod};

    // The third state enters the second join without executing the first.
    fn dispatch() -> Graph {
        let mut vars = VariableTable::default();
        let [state, first, second, result] = [0, 1, 2, 3].map(|r| {
            let id = vars.register(r);
            vars.get_mut(id).unwrap().ty = Some("I".into());
            id
        });
        let int = |value| {
            Value::Constant(Constant {
                value: ConstantValue::Integer { value, ty: "I" },
            })
        };
        let test = |v| Statement::Condition {
            op: BinaryOp::Equal,
            left: Value::Variable(state),
            right: Some(int(v)),
        };
        let store = |lhs, rhs| Statement::Assign {
            lhs: Some(lhs),
            rhs,
            kind: AssignKind::Normal,
        };
        let blocks = [
            (test(0), vec![1, 2]),
            (store(first, int(10)), vec![4]),
            (test(1), vec![3, 5]),
            (store(first, int(11)), vec![4]),
            (store(second, Value::Variable(first)), vec![6]),
            (store(second, int(12)), vec![6]),
            (store(result, Value::Variable(second)), vec![7]),
            (Statement::Return(Some(Value::Variable(result))), vec![]),
        ]
        .into_iter()
        .enumerate()
        .map(|(i, (statement, successors))| LoweredBlock {
            start: i as u32,
            end: i as u32 + 1,
            statements: vec![statement],
            kind: match successors.len() {
                2 => BlockKind::Condition,
                1 => BlockKind::Statement,
                _ => BlockKind::Return,
            },
            branch_true: (successors.len() == 2).then(|| successors[0]),
            branch_false: (successors.len() == 2).then(|| successors[1]),
            successors,
            predecessors: vec![],
            exception_successors: vec![],
            exception_handlers: vec![],
            exception: None,
        })
        .collect();
        let mut graph = Graph::from_lowered(LoweredMethod {
            blocks,
            variables: vars,
        });
        graph.nodes[0].declarations = vec![first, second];
        graph.nodes[0].if_follow = Some(7);
        graph
    }

    fn writer(graph: &Graph) -> MethodWriter<'_> {
        let mut writer = MethodWriter::new(graph, "LExample;", false);
        writer.enhanced = true;
        writer
    }

    #[test]
    fn routes_each_assignment_to_the_right_continuation() {
        let graph = dispatch();
        let writer = writer(&graph);
        assert_eq!(writer.resume_joins(0), Some(vec![4, 6]));
        let source = writer.write_body().source;
        assert_eq!(source.matches("break resume4;").count(), 2);
        assert_eq!(source.matches("break resume6;").count(), 2);
        assert_eq!(source.matches("v2 = v1;").count(), 1);
        assert_eq!(source.matches("v3 = v2;").count(), 1);
        assert!(source.find("resume6:").unwrap() < source.find("resume4:").unwrap());
        assert!(source.rfind("break resume4;").unwrap() < source.find("v2 = v1;").unwrap());
        assert!(source.rfind("break resume6;").unwrap() < source.find("v3 = v2;").unwrap());
    }

    #[test]
    fn rejects_protected_or_nonclosed_prefix() {
        let mut graph = dispatch();
        graph.nodes[1].catch_source = true;
        assert_eq!(writer(&graph).resume_joins(0), None);
        graph.nodes[1].catch_source = false;
        graph.nodes[4].predecessors.push(6);
        assert_eq!(writer(&graph).resume_joins(0), None);
    }
}

//! Recover allocation lifetimes before SSA turns a constructor receiver into
//! separate input/output variables. Do not move allocation across code that
//! could observe class initialization or change which handler sees a failure.
use crate::graph::{Graph, NodeId};
use crate::ir::{AssignKind, Constant, ConstantValue, InvokeKind, Statement, Value, VariableId};
use std::collections::{BTreeMap, BTreeSet};

type Site = (NodeId, usize);

struct Allocation {
    origin: Site,
    aliases: BTreeSet<VariableId>,
    copies: Vec<Site>,
}

fn pure(value: &Value) -> bool {
    matches!(
        value,
        Value::Variable(_)
            | Value::Constant(Constant {
                value: ConstantValue::Integer { .. },
            })
    )
}

impl Allocation {
    fn trace(&mut self, graph: &Graph, ty: &str) -> Option<Site> {
        // Forward edges are topologically ordered by RPO. Count incoming
        // edges so an unrelated predecessor cannot sneak into the join.
        let start = self.origin.0;
        let mut pending = BTreeMap::from([(graph.nodes[start].rpo, 0)]);
        while let Some((order, incoming)) = pending.pop_first() {
            let id = graph.rpo[order];
            let block = &graph.nodes[id];
            if block.catch_source
                || block.catch_target
                || !block.catch_predecessors.is_empty()
                || !block.catch_successors.is_empty()
                || (id != start && block.predecessors.len() != incoming)
            {
                return None;
            }
            let first = if id == start { self.origin.1 + 1 } else { 0 };
            for (i, stmt) in block.statements.iter().enumerate().skip(first) {
                if let Statement::Assign {
                    lhs,
                    rhs: Value::Invoke(call),
                    ..
                } = stmt
                {
                    // The local fold runs after propagation. A cross-block
                    // constructor must be the sole exit of the whole region.
                    let Value::Variable(receiver) = call.base else {
                        return None;
                    };
                    return (id != start
                        && pending.is_empty()
                        && call.kind == InvokeKind::Direct
                        && call.method.name == "<init>"
                        && call.method.class == ty
                        && call.method.return_type == "V"
                        && call.arguments.len() == call.method.parameters.len()
                        && self.aliases.contains(&receiver)
                        && lhs.is_none_or(|dst| dst == receiver)
                        && call.arguments.iter().all(|arg| {
                            pure(arg)
                                && !matches!(arg, Value::Variable(v) if self.aliases.contains(v))
                        }))
                    .then_some((id, i));
                }
                // Aliases may be added on the common prefix or after a full
                // join, but not just on one arm of a diamond.
                if let Statement::Assign {
                    lhs: Some(dst),
                    rhs: Value::Variable(src),
                    kind: AssignKind::Move | AssignKind::Normal,
                } = stmt
                    && self.aliases.contains(src)
                {
                    if !pending.is_empty()
                        || graph.variables.is_this(*dst)
                        || graph.variables.is_super(*dst)
                        || !self.aliases.insert(*dst)
                    {
                        return None;
                    }
                    self.copies.push((id, i));
                    continue;
                }
                let safe = match stmt {
                    Statement::Assign {
                        lhs: Some(dst),
                        rhs,
                        ..
                    } => !self.aliases.contains(dst) && pure(rhs),
                    Statement::Condition { left, right, .. } => {
                        pure(left) && right.as_ref().is_none_or(pure)
                    }
                    Statement::Switch { value, .. } => pure(value),
                    Statement::Nop => true,
                    _ => false,
                };
                if !safe
                    || stmt
                        .used_variables()
                        .iter()
                        .any(|v| self.aliases.contains(v))
                {
                    return None;
                }
            }
            if block.successors.is_empty() {
                return None;
            }
            for &next in &block.successors {
                let target = graph.nodes[next].rpo;
                if target <= order {
                    return None;
                }
                *pending.entry(target).or_default() += 1;
            }
        }
        None
    }

    fn apply(self, graph: &mut Graph, (node, index): Site, allocated: VariableId) {
        let (start, pos) = self.origin;
        let Statement::Assign {
            rhs: allocation, ..
        } = graph.nodes[start].statements.remove(pos)
        else {
            unreachable!()
        };
        let Statement::Assign {
            lhs,
            rhs: Value::Invoke(call),
            ..
        } = &mut graph.nodes[node].statements[index]
        else {
            unreachable!()
        };
        *lhs = Some(allocated);
        call.base = allocation;
        // A copy must see the initialized object; replay the original moves
        // immediately after the call, in their original dependency order.
        let mut moved = Vec::with_capacity(self.copies.len());
        let mut insert = index + 1;
        for (n, i) in self.copies.into_iter().rev() {
            if n == node {
                insert -= 1;
            }
            moved.push(
                graph.nodes[n]
                    .statements
                    .remove(i - usize::from(n == start)),
            );
        }
        graph.nodes[node]
            .statements
            .splice(insert..insert, moved.into_iter().rev());
    }
}

pub(super) fn recover(graph: &mut Graph) {
    for order in 0..graph.rpo.len() {
        let node = graph.rpo[order];
        if graph.nodes[node].successors.is_empty() {
            continue;
        }
        for index in (0..graph.nodes[node].statements.len()).rev() {
            let Statement::Assign {
                lhs: Some(dst),
                rhs: Value::NewInstance { ty },
                ..
            } = &graph.nodes[node].statements[index]
            else {
                continue;
            };
            if graph.variables.is_this(*dst) || graph.variables.is_super(*dst) {
                continue;
            }
            let mut allocation = Allocation {
                origin: (node, index),
                aliases: BTreeSet::from([*dst]),
                copies: Vec::new(),
            };
            if let Some(site) = allocation.trace(graph, ty) {
                allocation.apply(graph, site, *dst);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::opcode::{BlockKind, LoweredBlock, LoweredMethod};
    use crate::ir::{BinaryOp, InvokeExpression, MethodReference, VariableTable};
    const TY: &str = "Ltest/Box;";
    const OBJ: VariableId = VariableId::Register(0);
    const ALIAS: VariableId = VariableId::Register(1);
    const VALUE: VariableId = VariableId::Register(2);
    const TEST: VariableId = VariableId::Register(3);

    fn assign(dst: VariableId, rhs: Value) -> Statement {
        Statement::Assign {
            lhs: Some(dst),
            rhs,
            kind: AssignKind::Normal,
        }
    }

    fn diamond() -> Graph {
        let mut variables = VariableTable::default();
        for i in 0..4 {
            variables.register(i);
        }
        let mut blocks: Vec<_> = (0..4)
            .map(|i| LoweredBlock {
                start: i,
                end: i + 1,
                kind: BlockKind::Statement,
                statements: vec![],
                predecessors: vec![],
                successors: vec![],
                exception_successors: vec![],
                exception_handlers: vec![],
                branch_true: None,
                branch_false: None,
                exception: None,
            })
            .collect();
        blocks[0].statements = vec![
            assign(OBJ, Value::NewInstance { ty: TY.into() }),
            assign(ALIAS, Value::Variable(OBJ)),
            Statement::Condition {
                op: BinaryOp::Equal,
                left: Value::Variable(TEST),
                right: None,
            },
        ];
        blocks[0].kind = BlockKind::Condition;
        blocks[0].successors = vec![1, 2];
        blocks[0].branch_true = Some(1);
        blocks[0].branch_false = Some(2);
        for i in 1..=2 {
            blocks[i].statements.push(assign(
                VALUE,
                Value::Constant(Constant {
                    value: ConstantValue::Integer {
                        value: i as i64,
                        ty: "I",
                    },
                }),
            ));
            blocks[i].successors.push(3);
        }
        blocks[3].kind = BlockKind::Return;
        blocks[3].statements = vec![
            assign(
                ALIAS,
                Value::Invoke(Box::new(InvokeExpression {
                    kind: InvokeKind::Direct,
                    method: MethodReference {
                        class: TY.into(),
                        name: "<init>".into(),
                        parameters: vec!["I".into()],
                        return_type: "V".into(),
                    },
                    base: Value::Variable(ALIAS),
                    arguments: vec![Value::Variable(VALUE)],
                })),
            ),
            Statement::Return(Some(Value::Variable(OBJ))),
        ];
        Graph::from_lowered(LoweredMethod { variables, blocks })
    }

    #[test]
    fn follows_aliases_through_a_unique_initialization_join() {
        let mut g = diamond();
        recover(&mut g);
        assert!(matches!(
            g.nodes[0].statements.as_slice(),
            [Statement::Condition { .. }]
        ));
        let [
            Statement::Assign {
                lhs: Some(OBJ),
                rhs: Value::Invoke(call),
                ..
            },
            copy,
            Statement::Return(_),
        ] = g.nodes[3].statements.as_slice()
        else {
            panic!("allocation not recovered")
        };
        assert_eq!(call.base, Value::NewInstance { ty: TY.into() });
        assert_eq!(call.arguments, [Value::Variable(VALUE)]);
        assert_eq!(*copy, assign(ALIAS, Value::Variable(OBJ)));
    }

    #[test]
    fn one_allocation_survives_variable_splitting_and_rendering() {
        let mut graph = diamond();
        graph.variables.get_mut(TEST).unwrap().ty = Some("Z".into());
        graph.variables.set_declared(TEST, true);
        super::super::optimize_for_decompilation_enhanced(&mut graph, TY);
        graph.split_condition_nodes();
        graph.simplify();
        graph.compute_rpo();
        crate::control_flow::identify_structures(&mut graph);
        let source = crate::writer::MethodWriter::new_moving_conditions(
            &mut graph,
            "Ltest/Caller;",
            false,
            Default::default(),
            false,
            true,
        )
        .write_body()
        .source;
        assert_eq!(source.matches("new test.Box(").count(), 1, "{source}");
        assert!(!source.contains("new test.Box;"), "{source}");
        assert!(
            source.contains('?') && source.contains('1') && source.contains('2'),
            "{source}"
        );
    }

    #[test]
    fn rejects_unsafe_regions_without_partial_rewrites() {
        for case in 0..8 {
            let mut g = diamond();
            match case {
                0 => g.nodes[1]
                    .statements
                    .push(Statement::MonitorEnter(Value::Variable(TEST))),
                1 => g.nodes[2]
                    .statements
                    .push(assign(VALUE, Value::Variable(ALIAS))),
                2 => g.nodes[3].catch_target = true,
                3 => g.nodes[2].successors.push(0),
                4 => g.nodes[3].predecessors.push(0),
                5 => g.nodes[2]
                    .statements
                    .push(assign(OBJ, Value::Variable(TEST))),
                6 => g.nodes[1]
                    .statements
                    .push(assign(TEST, Value::Variable(ALIAS))),
                _ => {
                    let Statement::Assign {
                        rhs: Value::Invoke(call),
                        ..
                    } = &mut g.nodes[3].statements[0]
                    else {
                        unreachable!()
                    };
                    call.method.class = "Ltest/Parent;".into();
                }
            }
            let snapshot: Vec<_> = g.nodes.iter().map(|n| n.statements.clone()).collect();
            recover(&mut g);
            for (n, old) in g.nodes.iter().zip(&snapshot) {
                assert_eq!(&n.statements, old, "case {case}");
            }
        }
    }
}

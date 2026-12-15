//! One outer handler may have two DEX entry points when a register
//! originally holding this is reused in part of the protected range.
//! Restore the common region only if the reload is provably redundant.
use crate::graph::{ConditionTree, Graph, Node, NodeId};
use crate::ir::{
    AssignKind, BinaryOp, Constant, ConstantValue, Statement, Value, opcode::BlockKind,
};
use std::collections::HashSet;

fn inert(value: &Value) -> bool {
    let atom = |v: &Value| {
        matches!(
            v,
            Value::Variable(_)
                | Value::Constant(Constant {
                    value: ConstantValue::Integer { .. }
                })
        )
    };
    atom(value)
        || matches!(value, Value::Binary(b)
        if matches!(b.op,BinaryOp::Compare|BinaryOp::Add|BinaryOp::Subtract)
        && matches!(b.ty,"I"|"J") && atom(&b.left) && atom(&b.right))
}

fn covered(block: &Node, ty: &str, catch: NodeId, reload: NodeId) -> bool {
    match block.catch_handlers.as_slice() {
        [(target, Some(t))] => (catch == *target || reload == *target) && ty == t,
        [] => block.statements.iter().all(|s| match s {
            Statement::Assign { rhs, .. } => inert(rhs),
            Statement::Condition { left, right, .. } => {
                inert(left) && right.as_ref().is_none_or(inert)
            }
            _ => false,
        }),
        _ => false,
    }
}

pub(super) fn recover(g: &mut Graph) -> Option<()> {
    let n = &g.nodes;
    let prefix = &n[g.entry];
    let [
        copy @ Statement::Assign {
            lhs: Some(slot),
            rhs: Value::Variable(src),
            kind: AssignKind::Move,
        },
    ] = prefix.statements.as_slice()
    else {
        return None;
    };
    let &[wrapper] = prefix.successors.as_slice() else {
        return None;
    };
    let outer = &n[wrapper];
    let start = outer.wrapped?;
    let &[handler] = outer.catches.as_slice() else {
        return None;
    };
    let catch = n[handler].wrapped?;
    let &[reload] = n[catch].predecessors.as_slice() else {
        return None;
    };
    let &[exit] = n[catch].successors.as_slice() else {
        return None;
    };
    let [ty] = n[handler].catch_types.as_slice() else {
        return None;
    };
    if !g.variables.is_this(*src)
        || prefix.kind != BlockKind::Statement
        || !prefix.predecessors.is_empty()
        || prefix.catch_source
        || outer.kind != BlockKind::Try
        || outer.finally_body.is_some()
        || !matches!(n[start].catch_handlers.as_slice(),[(h,Some(t))] if *h==catch && t==ty)
        || n[catch].kind != BlockKind::Statement
        || n[catch].catch_source
        || matches!(
            n[catch].statements.first(),
            Some(Statement::MoveException { .. })
        )
        || n[reload].kind != BlockKind::Statement
        || n[reload].successors != [catch]
        || !n[reload].predecessors.is_empty()
        || n[reload].statements.as_slice() != std::slice::from_ref(copy)
        || n[exit].kind != BlockKind::Return
        || n[exit].catch_source
        || n[exit].catch_target
        || g.active_nodes().any(|i| {
            n[i].statements
                .iter()
                .any(|s| s.defined_variable() == Some(*slot) && s != copy)
        })
    {
        return None;
    }

    let mut pending = vec![start];
    let mut visited = HashSet::new();
    let mut moves = vec![];
    while let Some(id) = pending.pop() {
        if id == exit || !visited.insert(id) {
            continue;
        }
        let block = &n[id];
        if id == catch || id == reload || !block.active || block.successors.is_empty() {
            return None;
        }
        if block.kind == BlockKind::Try {
            let &[c] = block.catches.as_slice() else {
                return None;
            };
            let body = block.wrapped?;
            let target = n[c].wrapped?;
            let [(inner, Some(t)), (h, Some(outer_ty))] = n[body].catch_handlers.as_slice() else {
                return None;
            };
            if block.finally_body.is_some()
                || n[body].kind != BlockKind::Statement
                || block.successors != [body]
                || block.try_follow.as_slice() != n[body].successors
                || *inner != target
                || n[c].catch_types.as_slice() != std::slice::from_ref(t)
                || *h != catch
                || outer_ty != ty
                || !visited.insert(body)
            {
                return None;
            }
            pending.push(target);
            pending.extend(&n[body].successors);
            continue;
        }
        if !matches!(
            block.kind,
            BlockKind::Statement | BlockKind::Condition | BlockKind::ShortCircuit
        ) || !covered(block, ty, catch, reload)
        {
            return None;
        }
        if let Some(tree) = &block.condition {
            let mut parts = vec![tree];
            while let Some(part) = parts.pop() {
                match part {
                    ConditionTree::Leaf(leaf) if covered(&n[*leaf], ty, catch, reload) => (),
                    ConditionTree::Compound { left, right, .. } => {
                        parts.push(left);
                        parts.push(right);
                    }
                    _ => return None,
                }
            }
        }
        // A common copy at the end of several non-sibling arms would
        // otherwise be emitted only on the first visited path.
        if block.predecessors.len() > 1
            && block.catch_predecessors.is_empty()
            && !block.catch_target
            && block.declarations.is_empty()
            && matches!(
                block.statements.as_slice(),
                [Statement::Assign {
                    lhs: Some(_),
                    rhs: Value::Variable(_),
                    kind: AssignKind::Move
                }]
            )
            && block.predecessors.iter().all(|&p| {
                n[p].kind == BlockKind::Statement
                    && n[p].successors == [id]
                    && n[p].catch_handlers == block.catch_handlers
            })
        {
            moves.push(id);
        }
        pending.extend(&block.successors);
    }
    if !n[exit]
        .predecessors
        .iter()
        .all(|p| *p == catch || visited.contains(p))
        || !n[reload]
            .catch_predecessors
            .iter()
            .all(|p| *p == reload || visited.contains(p))
        || !n[catch]
            .catch_predecessors
            .iter()
            .all(|p| visited.contains(p))
    {
        return None;
    }
    g.nodes[wrapper].try_follow = Some(exit);
    for id in moves {
        let stmt = g.nodes[id].statements.remove(0);
        for p in g.nodes[id].predecessors.clone() {
            g.nodes[p].statements.push(stmt.clone());
        }
    }
    Some(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::{
        VariableTable,
        opcode::{LoweredBlock, LoweredMethod},
    };

    fn region() -> Graph {
        let mut vars = VariableTable::default();
        let this = vars.register(0);
        vars.set_is_this(this, true);
        let alias = vars.register(1);
        let src = vars.register(2);
        let dst = vars.register(3);
        let copy = |to, from| Statement::Assign {
            lhs: Some(to),
            kind: AssignKind::Move,
            rhs: Value::Variable(from),
        };
        let block = |kind, statements, successors, handler: Option<usize>| LoweredBlock {
            start: 0,
            end: 1,
            kind,
            statements,
            successors,
            predecessors: vec![],
            exception_successors: handler.into_iter().collect(),
            exception_handlers: handler
                .into_iter()
                .map(|h| (h, Some("Ljava/io/IOException;".to_string())))
                .collect(),
            branch_true: None,
            branch_false: None,
            exception: None,
        };
        let stmt = BlockKind::Statement;
        let blocks = vec![
            block(stmt, vec![copy(alias, this)], vec![1], None),
            block(BlockKind::Condition, vec![], vec![2, 3], Some(6)),
            block(stmt, vec![], vec![4], Some(5)),
            block(stmt, vec![], vec![4], Some(5)),
            block(stmt, vec![copy(dst, src)], vec![7], Some(5)),
            block(stmt, vec![copy(alias, this)], vec![6], None),
            block(stmt, vec![], vec![7], None),
            block(
                BlockKind::Return,
                vec![Statement::Return(None)],
                vec![],
                None,
            ),
        ];
        let mut g = Graph::from_lowered(LoweredMethod {
            blocks,
            variables: vars,
        });
        let catch = g.append_wrapper(BlockKind::Catch, 6);
        g.nodes[catch].catch_types = vec!["Ljava/io/IOException;".into()];
        let wrapper = g.append_wrapper(BlockKind::Try, 1);
        g.nodes[wrapper].catches.push(catch);
        g.remove_edge(0, 1);
        g.add_edge(0, wrapper);
        g.add_edge(wrapper, 1);
        g
    }

    #[test]
    fn receiver_reload_and_shared_edge_copy() {
        let mut g = region();
        let phi = g.nodes[4].statements.clone();
        assert!(recover(&mut g).is_some());
        assert_eq!(g.nodes[g.nodes[0].successors[0]].try_follow, Some(7));
        assert!(g.nodes[4].statements.is_empty());
        assert_eq!(g.nodes[2].statements, phi);
        assert_eq!(g.nodes[3].statements, phi);
    }

    #[test]
    fn refuses_different_spill_and_uncovered_throw() {
        let mut g = region();
        g.nodes[5].statements.clear();
        assert!(recover(&mut g).is_none());
        let mut g = region();
        g.nodes[3].catch_handlers.clear();
        g.nodes[3]
            .statements
            .push(Statement::Throw(Value::Variable(g.variables.register(4))));
        assert!(recover(&mut g).is_none());
        assert_eq!(g.nodes[4].statements.len(), 1);
    }
}

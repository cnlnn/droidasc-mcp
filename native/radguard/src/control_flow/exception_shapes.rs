use crate::graph::{Graph, LoopKind, NodeId};
use crate::ir::opcode::BlockKind;
use crate::ir::{AssignKind, Statement, Value, VariableId};

// D8 emits cleanup twice when a protected operation either returns a
// value or rethrows. The rethrow itself lives inside the outer try, so
// the ordinary catch pass (which skips protected handlers) cannot see it.
pub(super) fn terminal_finally(graph: &mut Graph, wrapper: NodeId) -> Option<()> {
    let n = &graph.nodes;
    let outer = &n[wrapper];
    let (start, work) = (outer.wrapped?, outer.try_follow?);
    let entry = &n[start];
    let body = &n[work];
    let &[(failure, None)] = body.catch_handlers.as_slice() else { return None };
    let &[normal] = body.successors.as_slice() else { return None };
    let success = &n[normal];
    let failed = &n[failure];
    let [Statement::MoveException { lhs, .. }, action, Statement::Throw(Value::Variable(error))] =
        failed.statements.as_slice() else { return None };
    let [duplicate, Statement::Return(None | Some(Value::Variable(_)))] =
        success.statements.as_slice() else { return None };
    if entry.kind != BlockKind::Statement || entry.successors != [work]
        || entry.catch_handlers.is_empty()
        || !entry.catch_handlers.iter().all(|(h,_)| outer.catches.iter().any(|c| n[*c].wrapped == Some(*h)))
        || body.kind != BlockKind::Statement || body.predecessors != [start] || body.catch_target
        || failed.kind != BlockKind::Throw || !failed.predecessors.is_empty()
        || failed.catch_predecessors != [work] || failed.catch_handlers != entry.catch_handlers
        || success.kind != BlockKind::Return || success.predecessors != [work]
        || success.catch_target || success.catch_handlers != entry.catch_handlers
        || !matches!(action, Statement::Assign{lhs:None, rhs:Value::Invoke(_),..})
        || lhs != error || action != duplicate || action.used_variables().contains(lhs)
        || body.statements.iter().filter_map(Statement::defined_variable)
            .any(|v| action.used_variables().contains(&v))
    { return None; }
    let inner = graph.append_wrapper(BlockKind::Try,work);
    graph.nodes[wrapper].try_follow = None;
    graph.nodes[inner].finally_body = Some(failure);
    graph.nodes[normal].statements.remove(0);
    graph.nodes[failure].kind=BlockKind::Statement;
    graph.nodes[failure].statements.pop();
    graph.nodes[failure].statements.remove(0);
    graph.remove_edge(start,work);
    graph.add_edge(start,inner);
    graph.add_edge(inner,work);
    Some(())
}

#[cfg(test)]
mod protected_tests {
    use super::*;
    use crate::ir::opcode::{LoweredBlock, LoweredMethod};
    use crate::ir::{InvokeExpression, InvokeKind, MethodReference};

    fn block(kind: BlockKind, statements: Vec<Statement>, successors: Vec<usize>,
             target: Option<usize>) -> LoweredBlock {
        LoweredBlock {
            start: 0, end: 1, kind, statements, predecessors: vec![], successors,
            exception_successors: target.into_iter().collect(),
            exception_handlers: target.into_iter().map(|id| (id,None)).collect(),
            branch_true: None, branch_false: None, exception: None,
        }
    }

    #[test]
    fn conditional_join_preserves_parallel_exception_edge() {
        let start = block(BlockKind::Statement, vec![Statement::Nop], vec![1], Some(1));
        let cond = Statement::Condition {
            op: crate::ir::BinaryOp::Equal,
            left: Value::Variable(VariableId::Version(0)), right: None,
        };
        let mut join = block(BlockKind::Condition,vec![Statement::Nop,cond],vec![2,3],None);
        join.branch_true = Some(2);
        join.branch_false = Some(3);
        let end = || block(BlockKind::Return,vec![Statement::Return(None)],vec![],None);
        let mut g = Graph::from_lowered(LoweredMethod {
            blocks: vec![start,join,end(),end()], variables: Default::default(),
        });
        g.split_condition_nodes();
        g.simplify();
        assert_eq!(g.nodes[0].successors, [1]);
        assert_eq!(g.nodes[0].catch_successors, [1]);
        assert_eq!(g.nodes[1].catch_predecessors, [0]);
        assert_eq!(g.nodes[1].predecessors, [0]);
    }

    #[test]
    fn cleanup_requires_matching_call_and_original_exception() {
        use BlockKind::{Statement as Code, Throw, Return};
        let var = VariableId::Version;
        let call = |id| Statement::Assign {
            lhs: None, kind: AssignKind::Normal,
            rhs: Value::Invoke(Box::new(InvokeExpression {
                kind: InvokeKind::Virtual, base: Value::Variable(var(id)),
                method: MethodReference { class: "LTest;".into(), name: "cleanup".into(),
                    parameters: vec![], return_type: "V".into() }, arguments: vec![],
            })),
        };
        for (receiver, rethrow, expected) in [(1,3,true), (2,3,false), (1,4,false)] {
            let blocks = vec![
                block(Code, vec![Statement::Nop],vec![1],Some(4)),
                block(Code, vec![Statement::Nop],vec![2],Some(3)),
                block(Return, vec![call(1), Statement::Return(None)],vec![],Some(4)),
                block(Throw, vec![Statement::MoveException { lhs: var(3), ty: None },
                    call(receiver), Statement::Throw(Value::Variable(var(rethrow)))],vec![],Some(4)),
                block(Return, vec![Statement::Return(None)],vec![],None),
            ];
            let mut g = Graph::from_lowered(LoweredMethod { blocks, variables: Default::default() });
            super::super::identify_structures(&mut g);
            let body = &g.nodes[g.nodes[0].successors[0]];
            assert_eq!(body.finally_body == Some(3),expected);
            assert_eq!(g.nodes[3].statements.len(),if expected {1} else {3});
        }
    }
}

// A terminal suffix shared by the outer else and ONE branch of a nested
// condition is not the outer condition's postdominator. Visiting it early
// in the nested arm used to leave the sibling without its return. Preserve
// the DEX edges and handler boundaries by giving that sibling its own copy.
pub(super) fn shared_terminal_arm(graph: &mut Graph) {
    for id in 0..graph.nodes.len() {
        let node = &graph.nodes[id];
        let Some(join) = node.if_follow else { continue };
        if !node.active
            || !matches!(node.kind, BlockKind::Condition | BlockKind::ShortCircuit)
            || node.successors.len() != 2
            || node.catch_target
        {
            continue;
        }
        let tail = &graph.nodes[join];
        let &[end] = tail.successors.as_slice() else {
            continue;
        };
        let final_block = &graph.nodes[end];
        let &[ret] = final_block.successors.as_slice() else {
            continue;
        };
        if tail.kind != BlockKind::Statement
            || tail.predecessors.len() != 2
            || tail.catch_handlers != node.catch_handlers
            || tail.catch_target
            || final_block.kind != BlockKind::Statement
            || final_block.predecessors != [join]
            || final_block.catch_target
            || final_block.catch_source
            || graph.nodes[ret].kind != BlockKind::Return
            || graph.nodes[ret].catch_source
            || graph.nodes[ret].catch_target
            || tail.statements.is_empty()
            || !tail.statements.iter().all(|s| {
                matches!(
                    s,
                    Statement::Assign {
                        lhs: None,
                        rhs: Value::Invoke(_),
                        ..
                    }
                )
            })
        {
            continue;
        }
        let Some(&direct) = node
            .successors
            .iter()
            .find(|s| tail.predecessors.contains(s))
        else {
            continue;
        };
        let Some(&fork) = tail.predecessors.iter().find(|&&s| s != direct) else {
            continue;
        };
        let arm = &graph.nodes[direct];
        let branch = &graph.nodes[fork];
        if arm.kind != BlockKind::Statement
            || arm.predecessors != [id]
            || arm.successors != [join]
            || arm.catch_handlers != node.catch_handlers
            || arm.catch_target
            || !matches!(branch.kind, BlockKind::Condition | BlockKind::ShortCircuit)
            || !branch.successors.contains(&join)
            || branch.catch_handlers != node.catch_handlers
            || branch
                .if_follow
                .is_none_or(|f| f == join || graph.nodes[f].kind != BlockKind::Statement)
            || branch.rpo <= node.rpo
            || tail.rpo <= branch.rpo
        {
            continue;
        }
        // A shared suffix entered from a different region is not proof
        // that this branch bypasses its nominal join.
        let mut pending = vec![fork];
        let mut seen = std::collections::HashSet::new();
        let mut local = true;
        while let Some(n) = pending.pop() {
            if n == id || !seen.insert(n) {
                continue;
            }
            let pred = &graph.nodes[n];
            if !pred.active
                || pred.catch_target
                || pred.catch_handlers != node.catch_handlers
                || !matches!(
                    pred.kind,
                    BlockKind::Condition | BlockKind::ShortCircuit | BlockKind::Statement
                )
                || pred.predecessors.is_empty()
                || pred
                    .predecessors
                    .iter()
                    .any(|&p| graph.nodes[p].rpo >= pred.rpo)
            {
                local = false;
                break;
            }
            pending.extend(&pred.predecessors);
        }
        if !local {
            continue;
        }
        let second = graph.append_wrapper(BlockKind::Statement, end);
        graph.nodes[second].wrapped = None;
        graph.nodes[second].statements = graph.nodes[end].statements.clone();
        graph.nodes[second].declarations = graph.nodes[end].declarations.clone();
        graph.add_edge(second, ret);
        graph.remove_edge(direct, join);
        graph.add_edge(direct, second);
        let suffix = graph.nodes[join].statements.clone();
        graph.nodes[direct].statements.extend(suffix);
        graph.nodes[id].if_follow = None;
    }
}

// Two acquisitions and the protected operation may have separate handlers
// preparing different locals before the same report/cleanup blocks. Keeping
// the three tries disjoint is essential: the next acquisition and the final
// cleanup do NOT belong to the previous catch. Duplicate only terminal paths.
pub(super) fn serial_cleanup(graph: &mut Graph, report: NodeId) -> Option<Vec<NodeId>> {
    let node = &graph.nodes[report];
    let [(on_failure, None)] = node.catch_handlers.as_slice() else {
        return None;
    };
    let &[done] = node.successors.as_slice() else {
        return None;
    };
    let &[rethrow] = graph.nodes[*on_failure].successors.as_slice() else {
        return None;
    };
    let failed = &graph.nodes[rethrow];
    if !node.active
        || node.kind != BlockKind::Statement
        || node.catch_target
        || node.predecessors.len() != 3
        || !node.declarations.is_empty()
        || !matches!(
            node.statements.as_slice(),
            [Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(_),
                ..
            }]
        )
        || !matches!(
            graph.nodes[*on_failure].statements.as_slice(),
            [Statement::MoveException { .. }]
        )
        || graph.nodes[done].kind != BlockKind::Return
        || graph.nodes[done].catch_source
        || graph.nodes[done].predecessors != [report]
        || failed.kind != BlockKind::Throw
        || failed.catch_source
        || !failed.declarations.is_empty()
        || failed.predecessors.len() != 3
    {
        return None;
    }
    let (Statement::Throw(Value::Variable(thrown)), cleanup) = failed.statements.split_last()?
    else {
        return None;
    };
    if cleanup.is_empty()
        || !cleanup.iter().all(|s| {
            matches!(
                s,
                Statement::Assign {
                    lhs: None,
                    rhs: Value::Invoke(_),
                    ..
                }
            )
        })
        || graph.nodes[done].statements.split_last()?.1 != cleanup
    {
        return None;
    }
    let mut stages = Vec::new();
    for &caught in &node.predecessors {
        let &[source] = graph.nodes[caught].catch_predecessors.as_slice() else {
            return None;
        };
        let protected = &graph.nodes[source];
        let [(typed, Some(_)), (all, None)] = protected.catch_handlers.as_slice() else {
            return None;
        };
        if *typed != caught
            || protected.kind != BlockKind::Statement
            || protected.catch_target
            || protected.successors.len() != 1
            || !protected.active
            || graph.nodes[*all].successors != [rethrow]
            || graph.nodes[caught].successors != [report]
            || !matches!(graph.nodes[*all].statements.first(),Some(Statement::MoveException{lhs,..}) if lhs==thrown)
        {
            return None;
        }
        for id in [caught, *all] {
            let stub = &graph.nodes[id];
            if !stub.active
                || stub.kind != BlockKind::Statement
                || stub.catch_source
                || !stub.predecessors.is_empty()
                || !stub.declarations.is_empty()
                || stub
                    .catch_predecessors
                    .iter()
                    .any(|&p| p != source && !(p == report && id == *on_failure))
                || !matches!(
                    stub.statements.as_slice(),
                    [Statement::MoveException { .. }]
                        | [
                            Statement::MoveException { .. },
                            Statement::Assign {
                                rhs: Value::Variable(_) | Value::Constant(_),
                                ..
                            }
                        ]
                )
            {
                return None;
            }
        }
        stages.push((source, caught, *all));
    }
    stages.sort_by_key(|&(source, _, _)| graph.nodes[source].rpo);
    if stages[1].2 != *on_failure
        || stages.windows(2).any(|pair| {
            graph.nodes[pair[0].0].successors != [pair[1].0]
                || graph.nodes[pair[1].0].predecessors != [pair[0].0]
        })
        || graph.nodes[graph.nodes[stages[2].0].successors[0]].kind != BlockKind::Return
    {
        return None;
    }

    let exception = graph.nodes[*on_failure].statements[0].clone();
    let cleanup = failed.statements.clone();
    let mut handled = Vec::new();
    for (source, caught, all) in stages.into_iter().rev() {
        // Only the reporting operation is covered by this extra catch-all.
        let log = graph.append_wrapper(BlockKind::Statement, report);
        graph.nodes[log].statements = graph.nodes[report].statements.clone();
        graph.add_edge(log, done);
        let throw = graph.append_wrapper(BlockKind::Throw, all);
        graph.nodes[throw].catch_target = true;
        graph.nodes[throw].statements.push(exception.clone());
        graph.nodes[throw].statements.extend(cleanup.clone());
        let on_log = graph.append_wrapper(BlockKind::Catch, throw);
        graph.nodes[on_log].active = false;
        let inner = graph.append_wrapper(BlockKind::Try, log);
        graph.nodes[inner].catches.push(on_log);
        graph.nodes[inner].try_follow = Some(done);
        graph.remove_edge(caught, report);
        graph.add_edge(caught, inner);
        graph.remove_edge(all, rethrow);
        graph.nodes[all].kind = BlockKind::Throw;
        graph.nodes[all].statements.extend(cleanup.clone());

        let wrapper = graph.append_wrapper(BlockKind::Try, source);
        graph.nodes[wrapper].try_follow = Some(graph.nodes[source].successors[0]);
        for target in [caught, all] {
            let handler = graph.append_wrapper(BlockKind::Catch, target);
            graph.nodes[handler].active = false;
            graph.nodes[wrapper].catches.push(handler);
            handled.push(target);
        }
        for pred in graph.nodes[source].predecessors.clone() {
            graph.remove_edge(pred, source);
            graph.add_edge(pred, wrapper);
        }
        graph.add_edge(wrapper, source);
        if graph.entry == source {
            graph.entry = wrapper;
        }
        graph.replace_structural_references_before(source, wrapper, wrapper);
    }
    Some(handled)
}

// An invoke followed only by move-result pN; return pN never commits a
// write to pN on a throwing edge. Return its temporary directly before SSA
// so catch blocks still see the incoming argument, not the normal result.
pub(crate) fn preserve_return_inputs(graph: &mut Graph) {
    for &id in &graph.rpo {
        let node = &mut graph.nodes[id];
        if node.kind != BlockKind::Return
            || node.catch_successors.is_empty()
            || !node.successors.is_empty()
        {
            continue;
        }
        let [
            prefix @ ..,
            Statement::Assign {
                lhs: Some(tmp @ VariableId::Temporary(_)),
                rhs: Value::Invoke(invoke),
                ..
            },
            Statement::Assign {
                lhs: Some(dst),
                rhs: Value::Variable(result),
                kind: AssignKind::MoveResult,
            },
            Statement::Return(Some(Value::Variable(ret))),
        ] = node.statements.as_slice()
        else {
            continue;
        };
        if tmp != result
            || dst != ret
            || !graph.variables.is_declared(*dst)
            || !invoke.method.return_type.starts_with(['L', '['])
            || prefix.iter().any(|s| s.defined_variable() == Some(*dst))
        {
            continue;
        }
        let tmp = *tmp;
        node.statements.truncate(node.statements.len() - 2);
        node.statements
            .push(Statement::Return(Some(Value::Variable(tmp))));
    }
}

// A search loop has distinct match and exhaustion exits. If both assign
// the same result and immediately converge, preserve both assignments in
// their original arms and place only the common continuation after the loop.
pub(super) fn split_search_exits(graph: &mut Graph) {
    for &id in &graph.rpo {
        let node = &graph.nodes[id];
        if node.kind != BlockKind::Loop || node.loop_kind != LoopKind::PreTest {
            continue;
        }
        let (Some(head), Some(latch), Some(miss)) = (node.wrapped, node.latch, node.loop_follow)
        else {
            continue;
        };
        let condition = &graph.nodes[latch];
        let hit = match (condition.branch_true, condition.branch_false) {
            (Some(a), Some(b)) if a == id => b,
            (Some(a), Some(b)) if b == id => a,
            _ => continue,
        };
        let a = &graph.nodes[hit];
        let b = &graph.nodes[miss];
        let ([join], [other]) = (a.successors.as_slice(), b.successors.as_slice()) else {
            continue;
        };
        if join != other
            || hit == miss
            || a.kind != BlockKind::Statement
            || b.kind != BlockKind::Statement
            || a.predecessors != [latch]
            || b.predecessors != [id]
            || graph.nodes[*join].predecessors.len() != 2
            || a.catch_target
            || b.catch_target
            || a.catch_source
            || b.catch_source
            || node.loop_nodes.contains(&hit)
            || node.loop_nodes.contains(join)
            || graph.nodes[head].kind != BlockKind::Condition
            || !matches!((a.statements.as_slice(),b.statements.as_slice()),
                ([Statement::Assign{lhs:Some(x),..}],[Statement::Assign{lhs:Some(y),..}]) if x==y)
        {
            continue;
        }
        let join = *join;
        graph.nodes[id].loop_kind = LoopKind::Endless;
        graph.nodes[id].loop_follow = Some(join);
        graph.nodes[head].if_follow = Some(join);
        graph.nodes[latch].if_follow = Some(join);
    }
}

//! D8 may split "acquire, use, finally release" into two catch-all
//! ranges. Before the constructor returns the resource is null, so the
//! acquisition handler only rethrows. The work handler always releases.
use crate::graph::Graph;
use crate::ir::{BinaryOp, Constant, ConstantValue, Statement, Value, opcode::BlockKind};

pub(super) fn recover(g: &mut Graph) -> Option<()> {
    let n = &g.nodes;
    let outer = &n[g.entry];
    let start = outer.wrapped?;
    let [outer_catch] = outer.catches.as_slice() else {
        return None;
    };
    let missing = n[*outer_catch].wrapped?;
    let [work] = n[start].successors.as_slice() else {
        return None;
    };
    let body = n[*work].wrapped?;
    let [inner_catch] = n[*work].catches.as_slice() else {
        return None;
    };
    let failed = n[*inner_catch].wrapped?;
    let success = n[*work].try_follow?;
    let [guard] = n[failed].successors.as_slice() else {
        return None;
    };
    let test = &n[*guard];
    let (rethrow, release) = (test.branch_true?, test.branch_false?);
    if outer.kind != BlockKind::Try
        || !outer.predecessors.is_empty()
        || outer.finally_body.is_some()
        || outer.try_follow != Some(body)
        || n[start].kind != BlockKind::Statement
        || n[start].catch_handlers != [(missing, None)]
        || n[*work].kind != BlockKind::Try
        || n[*work].finally_body.is_some()
        || n[*work].predecessors != [start]
        || n[body].kind != BlockKind::Statement
        || n[body].successors != [success]
        || n[body].catch_handlers != [(failed, None)]
        || n[success].kind != BlockKind::Return
        || n[success].predecessors != [body]
        || n[failed].catch_predecessors != [body]
        || n[missing].catch_predecessors != [start]
        || n[missing].successors != [*guard]
        || test.predecessors.len() != 2
        || test.kind != BlockKind::Condition
        || n[release].successors != [rethrow]
        || n[release].predecessors != [*guard]
        || n[rethrow].kind != BlockKind::Throw
        || [success, missing, failed, *guard, release, rethrow]
            .iter()
            .any(|&i| n[i].catch_source || !n[i].catch_handlers.is_empty())
    {
        return None;
    }

    let [
        Statement::Assign {
            lhs: Some(resource),
            rhs: Value::Invoke(new),
            ..
        },
    ] = n[start].statements.as_slice()
    else {
        return None;
    };
    let [
        Statement::MoveException { lhs: early, .. },
        Statement::Assign {
            lhs: Some(null),
            rhs:
                Value::Constant(Constant {
                    value: ConstantValue::Integer { value: 0, .. },
                }),
            ..
        },
        Statement::Assign {
            lhs: Some(copy),
            rhs: Value::Variable(src),
            ..
        },
    ] = n[missing].statements.as_slice()
    else {
        return None;
    };
    let [Statement::MoveException { lhs: late, .. }] = n[failed].statements.as_slice() else {
        return None;
    };
    let [
        Statement::Condition {
            op: BinaryOp::Equal,
            left: Value::Variable(tested),
            right: None,
        },
    ] = test.statements.as_slice()
    else {
        return None;
    };
    let [action, Statement::Return(Some(Value::Variable(result)))] =
        n[success].statements.as_slice()
    else {
        return None;
    };
    let Statement::Assign {
        lhs: None,
        rhs: Value::Invoke(call),
        ..
    } = action
    else {
        return None;
    };
    if new.method.name != "<init>"
        || !matches!(new.base, Value::NewInstance { .. })
        || resource != null
        || resource != tested
        || resource != result
        || resource == early
        || resource == late
        || src != early
        || copy != late
        || n[body]
            .statements
            .iter()
            .any(|s| s.defined_variable() == Some(*resource))
        || n[rethrow].statements != [Statement::Throw(Value::Variable(*late))]
        || n[release].statements.as_slice() != std::slice::from_ref(action)
        || call.base != Value::Variable(*resource)
        || !call.arguments.is_empty()
    {
        return None;
    }

    let work = *work;
    g.entry = start;
    g.remove_catch_edge(start, missing);
    g.nodes[start].catch_handlers.clear();
    g.nodes[start].catch_source = false;
    g.nodes[work].catches.clear();
    g.nodes[work].finally_body = Some(release);
    g.remove_edge(release, rethrow);
    g.nodes[success].statements.remove(0);
    Some(())
}

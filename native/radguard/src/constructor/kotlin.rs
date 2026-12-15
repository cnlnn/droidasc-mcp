//! Source-level constructor forms whose original instruction order matters.
use crate::dex::{DexFile, EncodedMethod, instruction::Operands};
use crate::graph::Graph;
use crate::ir::opcode::BlockKind;
use crate::ir::{Constant, ConstantValue, InvokeExpression, InvokeKind, Statement, Value};

const INTRINSICS: &str = "Lkotlin/jvm/internal/Intrinsics;";
const OBJECT: &str = "Ljava/lang/Object;";
const STRING: &str = "Ljava/lang/String;";
const MARKER: &str = "Lkotlin/jvm/internal/DefaultConstructorMarker;";

fn invoke(stmt: &Statement) -> Option<&InvokeExpression> {
    let Statement::Assign {
        lhs: None,
        rhs: Value::Invoke(call),
        ..
    } = stmt
    else {
        return None;
    };
    Some(call)
}

fn checked_parameter(call: &InvokeExpression) -> Option<&Value> {
    let [
        arg,
        Value::Constant(Constant {
            value: ConstantValue::String(_),
        }),
    ] = call.arguments.as_slice()
    else {
        return None;
    };
    let m = &call.method;
    (call.kind == InvokeKind::Static
        && m.class == INTRINSICS
        && matches!(
            m.name.as_str(),
            "checkNotNullParameter" | "checkParameterIsNotNull"
        )
        && m.parameters == [OBJECT, STRING]
        && m.return_type == "V")
        .then_some(arg)
}

// Move only the expression boundary: the parameter checks still execute
// inside <init>, in their original order, before the first super argument.
pub(crate) fn checked_prefix(dex: &DexFile<'_>, owner: &str, graph: &Graph) -> Option<usize> {
    let entry = &graph.nodes[graph.entry];
    if !matches!(entry.kind, BlockKind::Statement | BlockKind::Return)
        || entry.catch_source
        || entry.catch_target
        || !entry.catch_successors.is_empty()
        || !entry.predecessors.is_empty()
    {
        return None;
    }
    let parameter = |arg: &Value| {
        matches!(arg,Value::Variable(id) if graph.variables.is_declared(*id)
        && !graph.variables.is_this(*id) && !graph.variables.is_super(*id))
    };
    for (pos, stmt) in entry.statements.iter().enumerate() {
        let call = invoke(stmt)?;
        let m = &call.method;
        if pos > 0
            && call.kind == InvokeKind::Direct
            && m.name == "<init>"
            && m.return_type == "V"
            && matches!(call.base,Value::Variable(id) if graph.variables.is_this(id))
            && dex.class_superclass(dex.class(owner)?).ok()?? == m.class
            && !call.arguments.is_empty()
            && call.arguments.len() == m.parameters.len()
            && call
                .arguments
                .iter()
                .all(|arg| parameter(arg) || matches!(arg, Value::Constant(_)))
            && m.parameters[0].starts_with(['L', '['])
        {
            return Some(pos);
        }
        // R8 can lower an unused null check to Object.getClass(). Keep the
        // actual call and its position; it may guard a different parameter.
        if call.kind == InvokeKind::Virtual
            && m.class == OBJECT
            && m.name == "getClass"
            && m.return_type == "Ljava/lang/Class;"
            && m.parameters.is_empty()
            && call.arguments.is_empty()
            && parameter(&call.base)
        {
            continue;
        }
        if !parameter(checked_parameter(call)?) {
            return None;
        }
    }
    None
}

fn integer(arg: &Value) -> Option<i64> {
    match arg {
        Value::Constant(Constant {
            value: ConstantValue::Integer { value, .. },
        }) => Some(*value),
        _ => None,
    }
}

// A shortened overload may recheck non-null arguments before forwarding.
// Prove the caller's one-argument guard cannot return on null, and that the
// overload's two-argument guard immediately returns on the non-null path.
fn guard(dex: &DexFile<'_>, method: &EncodedMethod, required: bool) -> Option<()> {
    let code = dex.code(method).ok()??;
    let ops = code.decode().ok()?;
    let [test, fail, ret] = ops.as_slice() else {
        return None;
    };
    let Operands::Branch {
        registers,
        count: 1,
        ..
    } = test.operands
    else {
        return None;
    };
    if method.access_flags != 9
        || !code.tries.is_empty()
        || test.opcode != 0x39
        || registers[0] != code.registers_size.checked_sub(code.ins_size)?
        || test.branch_targets()?.as_slice().last() != Some(&Some(ret.offset))
        || ret.opcode != 0x0e
    {
        return None;
    }
    if !required {
        return Some(());
    }
    let call = fail.invocation().ok()?;
    if !matches!(call.opcode, 0x71 | 0x77) || !call.registers.is_empty() {
        return None;
    }
    let helper = dex
        .class(INTRINSICS)?
        .direct_methods
        .iter()
        .find(|m| m.method_idx == call.index)?;
    let body = dex.code(helper).ok()??;
    let ops = body.decode().ok()?;
    let (throw, head) = ops.split_last()?;
    (body.tries.is_empty()
        && throw.opcode == 0x27
        && head
            .iter()
            .all(|op| matches!(op.opcode, 0x0c | 0x1f | 0x22 | 0x70 | 0x71 | 0x76 | 0x77)))
    .then_some(())
}

fn guarded_args(
    dex: &DexFile<'_>,
    graph: &Graph,
    call: &InvokeExpression,
    args: &[Value],
) -> Option<()> {
    let before = graph.active_nodes().find_map(|n| {
        let block = &graph.nodes[n].statements;
        block
            .iter()
            .position(|s| {
                matches!(s, Statement::Assign {rhs:Value::Invoke(v), ..}
                    if std::ptr::eq(v.as_ref(),call))
            })
            .map(|i| &block[..i])
    })?;
    for (stmt, arg) in before
        .get(before.len().checked_sub(args.len())?..)?
        .iter()
        .zip(args)
    {
        let check = invoke(stmt)?;
        let m = &check.method;
        if !matches!(arg, Value::Variable(_))
            || check.kind != InvokeKind::Static
            || m.class != INTRINSICS
            || m.name != "checkNotNull"
            || m.parameters != [OBJECT]
            || m.return_type != "V"
            || check.arguments.as_slice() != std::slice::from_ref(arg)
        {
            return None;
        }
    }
    let owner = dex.class(INTRINSICS)?;
    for (name, desc, required) in [
        ("checkNotNull", "(Ljava/lang/Object;)V", true),
        (
            "checkNotNullParameter",
            "(Ljava/lang/Object;Ljava/lang/String;)V",
            false,
        ),
    ] {
        let method = owner.direct_methods.iter().find(|m| {
            dex.method(m.method_idx)
                .is_ok_and(|r| r.name == name && r.descriptor == desc)
        })?;
        guard(dex, method, required)?;
    }
    Some(())
}

// Recover an existing public @JvmOverloads constructor by proving it calls
// the same hidden marker constructor with exactly the same mask and values.
// No default expression is evaluated or discarded by the renderer.
pub(crate) fn default_overload(
    dex: &DexFile<'_>,
    graph: &Graph,
    call: &InvokeExpression,
) -> Option<Value> {
    let m = &call.method;
    let [params @ .., int, marker] = m.parameters.as_slice() else {
        return None;
    };
    if marker != MARKER
        || int != "I"
        || params.iter().any(|ty| !ty.starts_with(['L', '[']))
        || !matches!(&call.base,Value::NewInstance{ty} if ty==&m.class)
        || call.arguments.len() != m.parameters.len()
        || integer(call.arguments.last()?)? != 0
    {
        return None;
    }
    let mask = i32::try_from(integer(call.arguments.get(params.len())?)?).ok()? as u32;
    let count = mask.trailing_zeros() as usize;
    if mask == 0
        || count == 0
        || count >= params.len()
        || count + mask.count_ones() as usize != params.len()
        || (u32::BITS - mask.leading_zeros()) as usize != params.len()
    {
        return None;
    }
    let args = &call.arguments[..count];
    if call.arguments[count..params.len()]
        .iter()
        .any(|arg| integer(arg) != Some(0))
    {
        return None;
    }
    let owner = dex.class(&m.class)?;
    if owner.access_flags & 1 == 0 {
        return None;
    }
    let mut overload = None;
    let mut original = false;
    let short = format!("({})V", params[..count].concat());
    let full = format!("({})V", m.parameters.concat());
    for method in &owner.direct_methods {
        let r = dex.method(method.method_idx).ok()?;
        if r.name != "<init>" {
            continue;
        }
        if r.parameter_type_indices.len() == count {
            if overload.is_some() || method.access_flags != 0x10001 || r.descriptor != short {
                return None;
            }
            overload = Some((method, r));
        }
        if r.descriptor == full && method.access_flags & 0x1000 != 0 {
            original = true;
        }
    }
    let (method, r) = overload?;
    let code = dex.code(method).ok()??;
    if !original
        || !code.tries.is_empty()
        || code.decode().ok()?.iter().any(
            |op| !matches!(op.opcode,0x07..=0x09|0x0e|0x12..=0x15|0x1a|0x1b|0x70|0x71|0x76|0x77),
        )
    {
        return None;
    }
    let lowered = crate::ir::opcode::lower_method_with_resolved(dex, method, r, true).ok()??;
    if lowered.blocks.len() != 1 {
        return None;
    }
    let mut body = Graph::from_lowered(lowered);
    crate::dataflow::optimize_for_decompilation_enhanced(&mut body, "V");
    let ids = body.variables.parameter_ids();
    let (receiver, values) = ids.split_first()?;
    let [checks @ .., delegate, Statement::Return(None)] =
        body.nodes[body.entry].statements.as_slice()
    else {
        return None;
    };
    let target = invoke(delegate)?;
    if values.len() != count
        || target.kind != InvokeKind::Direct
        || !body.variables.is_this(*receiver)
        || target.base != Value::Variable(*receiver)
        || target.method != *m
        || target.arguments.len() != call.arguments.len()
        || values
            .iter()
            .zip(&target.arguments)
            .any(|(id, arg)| *arg != Value::Variable(*id))
        || target.arguments[count..]
            .iter()
            .zip(&call.arguments[count..])
            .any(|(a, b)| integer(a) != integer(b))
    {
        return None;
    }
    if !checks.is_empty() {
        if checks.len() != count {
            return None;
        }
        for (stmt, id) in checks.iter().zip(values) {
            let check = invoke(stmt)?;
            if check.method.name != "checkNotNullParameter"
                || checked_parameter(check)? != &Value::Variable(*id)
            {
                return None;
            }
        }
        guarded_args(dex, graph, call, args)?;
    }
    let mut result = call.clone();
    result.arguments.truncate(count);
    result.method.parameters.truncate(count);
    Some(Value::Invoke(Box::new(result)))
}

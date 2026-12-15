//! Preserve complete callback graphs rather than splicing the entry block.
//! The closed adapter has already proven that class initialization occurred.
use super::*;
use crate::dex::instruction::returns_invoke_result;
use crate::ir::VariableId;
use crate::recovery::exact_method;

// Kotlin's restart adapter computes flags, calls a private static method,
// then returns Unit. The return value belongs after every normal exit, not
// on an exception path. Never emit a call to the inaccessible method.
pub(super) fn unit_callback(
    dex: &DexFile<'_>,
    owner: &str,
    original: &Graph,
    call: &InvokeExpression,
) -> Option<Graph> {
    let (method, target) = resolve(dex, &call.method, call.kind, true)?;
    if method.access_flags != 0x1a || !target.name.contains("$lambda$") {
        return None;
    }
    let code = dex.code(method).ok()??;
    let ops = code.decode().ok()?;
    let [prefix @ .., invoke, unit, ret] = ops.as_slice() else {
        return None;
    };
    if !code.tries.is_empty()
        || unit.opcode!=0x62 || ret.opcode!=0x11
        || prefix.iter().any(|op| !matches!(op.opcode,0x01..=0x0c|0x12..=0x15|0x71|0x77|0x95..=0x9a|0xd5..=0xd7|0xdd..=0xe2)) {
        return None
    }
    let (_, index) = invoke.invoke_as(0x71)?;
    let inner = dex.method(index).ok()?;
    if inner.class != target.class
        || inner.return_type != "V"
        || !target.name.starts_with(&format!("{}$lambda$", inner.name))
    {
        return None;
    }
    let mut updates = prefix.iter().filter_map(|op| op.invoke_as(0x71));
    if let Some((_, id)) = updates.next() {
        let update = dex.method(id).ok()?;
        if updates.next().is_some()
            || update.class == inner.class
            || update.descriptor != "(I)I"
            || !matches!(prefix.last()?.opcode, 0x0a)
        {
            return None;
        }
    }
    let wrapper = lower_method_with_resolved(dex, method, target, true).ok()??;
    if wrapper.blocks.len() != 1 {
        return None;
    }
    let mut wrapper = Graph::from_lowered(wrapper);
    dataflow::optimize_for_decompilation_enhanced(&mut wrapper, target.return_type);
    let [
        Statement::Assign {
            lhs: None,
            rhs: Value::Invoke(args),
            ..
        },
        Statement::Return(Some(result @ Value::StaticField(field))),
    ] = wrapper.nodes[wrapper.entry].statements.as_slice()
    else {
        return None;
    };
    if args.kind != InvokeKind::Static
        || args.method.name != inner.name
        || args.method.class != inner.class
        || field.class.as_ref() != "Lkotlin/Unit;"
        || field.name.as_ref() != "INSTANCE"
        || field.ty.as_ref() != "Lkotlin/Unit;"
    {
        return None;
    }
    let body = exact_method(dex, &dex.class(target.class)?.direct_methods, &args.method)?;
    if body.method_idx != index || body.access_flags != 0x1a {
        return None;
    }
    let mut graph = implementation_body(dex, body, inner, Body::UnitCallback)?;
    for node in &mut graph.nodes {
        for statement in &mut node.statements {
            if let Statement::Return(value) = statement {
                if value.is_some() {
                    return None;
                }
                *value = Some(result.clone());
            }
        }
    }
    bind(dex, owner, original, call, graph, Some((&wrapper, args)))
}

fn assignment(
    id: VariableId,
    value: &Value,
    names: &HashMap<VariableId, VariableId>,
) -> Option<Statement> {
    let mut statement = Statement::Assign {
        lhs: Some(id),
        rhs: value.clone(),
        kind: AssignKind::Normal,
    };
    if statement
        .used_variables()
        .iter()
        .any(|v| !names.contains_key(v))
    {
        return None;
    }
    statement.remap_used_variables(&mut |v| names[&v]);
    Some(statement)
}

pub(super) fn bind(
    dex: &DexFile<'_>,
    owner: &str,
    original: &Graph,
    call: &InvokeExpression,
    mut body: Graph,
    wrapper: Option<(&Graph, &InvokeExpression)>,
) -> Option<Graph> {
    let class = dex.class(owner)?;
    let [sam] = class.virtual_methods.as_slice() else {
        return None;
    };
    let m = dex.method(sam.method_idx).ok()?;
    let code = dex.code(sam).ok()??;
    let ops = code.decode().ok()?;
    let [prefix @ .., invoke, _, _] = ops.as_slice() else {
        return None;
    };
    let entry = &mut body.nodes[body.entry];
    if m.return_type != "Ljava/lang/Object;"
        || !call.method.return_type.starts_with('L')
        || !code.tries.is_empty()
        || invoke.invoke_as(0x71).is_none()
        || !returns_invoke_result(&ops[prefix.len() + 1..], m.return_type)
        || entry.catch_source
        || entry.catch_target
        || !entry.predecessors.is_empty()
    {
        return None;
    }
    let captures = prefix
        .iter()
        .take_while(|op| matches!(op.opcode, 0x52..=0x58))
        .count();
    let mut incoming = original.variables.parameter_ids().into_iter();
    let receiver = incoming.next()?;
    if !original.variables.is_this(receiver) || incoming.len() + captures != call.arguments.len() {
        return None;
    }
    for (arg, load) in call.arguments.iter().zip(prefix).take(captures) {
        let Value::InstanceField(read) = arg else {
            return None;
        };
        let Operands::Registers2Index { index, .. } = load.operands else {
            return None;
        };
        let field = dex.field(index).ok()?;
        if field.class != owner
            || read.object != Value::Variable(receiver)
            || field.name != read.field.name.as_ref()
            || field.ty != read.field.ty.as_ref()
            || field.class != read.field.class.as_ref()
            || !class
                .instance_fields
                .iter()
                .any(|f| f.field_idx == index && f.access_flags & !1 == 0x1010)
        {
            return None;
        }
    }
    let remaining = &prefix[captures..];
    if !remaining.is_empty() || incoming.len() != 0 {
        let [cast, boxed, unbox, moved] = remaining else {
            return None;
        };
        if wrapper.is_none()
            || cast.opcode != 0x1f
            || boxed.opcode != 0x1f
            || unbox.opcode != 0x6e
            || moved.opcode != 0x0a
            || incoming.len() != 2
        {
            return None;
        }
        let [Value::CheckCast(first), Value::Invoke(second)] = &call.arguments[captures..] else {
            return None;
        };
        let Value::CheckCast(number) = &second.base else {
            return None;
        };
        let Operands::RegisterIndex {
            a: first_reg,
            index: first_type,
        } = cast.operands
        else {
            return None;
        };
        let Operands::RegisterIndex {
            a: second_reg,
            index: second_type,
        } = boxed.operands
        else {
            return None;
        };
        let convert = dex.method(unbox.invoke_target(0x6e, &[second_reg])?).ok()?;
        if code.ins_size != 3
            || first_reg != code.registers_size.checked_sub(2)?
            || second_reg != code.registers_size.checked_sub(1)?
            || dex.type_descriptor(first_type).ok()? != first.descriptor
            || dex.type_descriptor(second_type).ok()? != number.descriptor
            || convert.class != number.descriptor
            || convert.name != "intValue"
            || convert.descriptor != "()I"
        {
            return None;
        }
        if first.value != Value::Variable(incoming.next()?)
            || number.value != Value::Variable(incoming.next()?)
            || number.descriptor != "Ljava/lang/Integer;"
            || second.method.class != "Ljava/lang/Integer;"
            || second.method.name != "intValue"
            || !second.arguments.is_empty()
        {
            return None;
        }
    }
    // Give the captured values fresh local slots in the target graph; a
    // helper's register numbers can overlap both the SAM and its wrapper.
    let mut names = HashMap::new();
    for id in original.variables.parameter_ids() {
        let local = body.variables.temporary();
        body.variables.set_is_this(local, id == receiver);
        body.variables.set_declared(local, true);
        body.variables
            .set_custom_name(local, original.variables.name(id)?.to_string());
        body.variables.get_mut(local)?.ty = original.variables.get(id)?.ty.clone();
        names.insert(id, local);
    }
    let mut statements = Vec::new();
    let body_params = body.variables.parameter_ids();
    let args = if let Some((wrapper, call_to_body)) = wrapper {
        let params = wrapper.variables.parameter_ids();
        if params.len() != call.arguments.len() {
            return None;
        }
        let mut aliases = HashMap::new();
        for (id, value) in params.into_iter().zip(&call.arguments) {
            let ty = &wrapper.variables.get(id)?.ty;
            let local = body_params
                .iter()
                .zip(&call_to_body.arguments)
                .find(|(_, arg)| **arg == Value::Variable(id))
                .map(|(&p, _)| p)
                .filter(|&p| body.variables.get(p).is_some_and(|v| &v.ty == ty));
            let local = local.unwrap_or_else(|| body.variables.temporary());
            body.variables.get_mut(local)?.ty = ty.clone();
            statements.push(assignment(local, value, &names)?);
            aliases.insert(id, local);
        }
        names = aliases;
        &call_to_body.arguments
    } else {
        &call.arguments
    };
    if body_params.len() != args.len() {
        return None;
    }
    for (id, arg) in body_params.into_iter().zip(args) {
        body.variables.set_declared(id, false);
        if matches!(arg,Value::Variable(src) if names.get(src)==Some(&id)) {
            continue;
        }
        statements.push(assignment(id, arg, &names)?);
    }
    statements.append(&mut entry.statements);
    entry.statements = statements;
    Some(body)
}

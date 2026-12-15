//! Only replace exact synthetic accessors. A binary '$' name never grants
//! Java private access: both declarations must actually share a Java nest.
use crate::dex::{
    DexFile,
    instruction::{DecodedInstruction, Operands},
};
use crate::ir::{
    CheckCastExpression, FieldReference, InstanceFieldExpression, InvokeExpression, InvokeKind,
    MethodReference, Value,
};
use crate::types::descriptor_to_java_enhanced;

pub(crate) mod marker;
pub(crate) mod codec;

use crate::recovery::{Access, inert_leaf};


pub(crate) fn is_accessor(name: &str) -> bool {
    name.starts_with("access$") || name.starts_with("-$$Nest$")
}

fn returned(i: &DecodedInstruction, reg: u16, width: u16) -> bool {
    i.opcode == 0x0f + width && i.operands == Operands::Register(reg)
}

fn receiver(owner: &str, arg: &Value) -> Value {
    // Preserve field selection if the expression has a subtype with a
    // shadowing field; also handles a typed null receiver.
    Value::CheckCast(Box::new(CheckCastExpression {
        value: arg.clone(),
        ty: descriptor_to_java_enhanced(owner),
        descriptor: owner.into(),
    }))
}

pub(crate) fn resolve(dex: &DexFile<'_>, host: &str, call: &InvokeExpression, root: Option<&str>) -> Option<Value> {
    let m = &call.method;
    if call.kind != InvokeKind::Static
        || !is_accessor(&m.name)
        || !matches!(&call.base, Value::BaseClass { .. })
        || call.arguments.len() != m.parameters.len()
    {
        return None;
    }
    let owner = m.class.as_str();
    let class = dex.class(owner)?;
    let same = host == owner;
    let access = Access::between(dex, host, owner, root);

    if !access.visible(class.access_flags) || class.access_flags & 0x200 != 0 {
        return None;
    }
    let proto = format!("({}){}", m.parameters.concat(), m.return_type);
    let initialized = same || inert_leaf(dex, class);
    let bridge = crate::recovery::exact_method(dex, &class.direct_methods, m)?;
    // static + synthetic, no synchronized/native/abstract behavior.
    if bridge.access_flags & 0x21528 != 0x1008 || !access.visible(bridge.access_flags) {
        return None;
    }
    let code = dex.code(bridge).ok()??;
    let words: usize = m
        .parameters
        .iter()
        .map(|p| {
            if matches!(p.as_str(), "J" | "D") {
                2
            } else {
                1
            }
        })
        .sum();
    if !code.tries.is_empty() || words != usize::from(code.ins_size) {
        return None;
    }
    let start = code.registers_size.checked_sub(code.ins_size)?;
    let body = code.decode().ok()?;
    let (first, rest) = body.split_first()?;
    let ret = m.return_type.as_str();
    let kind = match ret.as_bytes().first()? {
        b'J' | b'D' => 1,
        b'L' | b'[' => 2,
        _ => 0,
    };
    let instance = matches!(first.opcode, 0x52..=0x58 | 0x6e | 0x70 | 0x74 | 0x76);
    // Dropping invokestatic also drops its active class initialization.
    // A static call to the same declaring class retains that trigger.
    if instance && (!initialized || m.parameters.first()? != owner) {
        return None;
    }
    if matches!(first.opcode, 0x52..=0x58 | 0x60..=0x66) {
        let [end] = rest else { return None };
        let (reg, id) = match first.operands {
            Operands::Registers2Index { a, b, index } if instance && b == start && words == 1 => {
                (a, index)
            }
            Operands::RegisterIndex { a, index } if !instance && words == 0 => (a, index),
            _ => return None,
        };
        let field = dex.field(id).ok()?;
        let decl = class.fields().find(|f| f.field_idx == id)?;
        let flags = decl.access_flags;
        let variant = match ret {
            "Z" => 3,
            "B" => 4,
            "C" => 5,
            "S" => 6,
            "V" => return None,
            _ => kind,
        };
        if field.class != owner || field.ty != ret || !access.visible(flags)
            || flags & 0x1000 != 0 || (flags & 8 != 0) == instance
            || first.opcode != (if instance {0x52}else{0x60}) + variant
            || !returned(end,reg,kind)
            // javac may inline a static final constant, skipping class initialization.
            || (!instance && !initialized && flags & 0x10 != 0)
        {
            return None;
        }
        let field = FieldReference {
            class: owner.into(),
            name: field.name.into(),
            ty: ret.into(),
        };
        return Some(if instance {
            Value::InstanceField(Box::new(InstanceFieldExpression {
                object: receiver(owner, call.arguments.first()?),
                field,
            }))
        } else {
            Value::StaticField(Box::new(field))
        });
    }

    let invoke = match first.opcode {
        0x6e | 0x74 => InvokeKind::Virtual,
        0x70 | 0x76 if access.nestmate => InvokeKind::Direct,
        0x71 | 0x77 => InvokeKind::Static,
        _ => return None,
    };
    // Exact word-for-word forwarding, including both halves of wide arguments.
    let forwarded = first.invocation().ok()?;
    if !forwarded.forwards(start..code.registers_size)
        || !crate::dex::instruction::returns_invoke_result(rest, ret)
    {
        return None;
    }
    let id = forwarded.index;

    let target = dex.method(id).ok()?;
    let decl = class.methods().find(|method| method.method_idx == id)?;
    let flags = decl.access_flags;
    let parameters = &m.parameters[usize::from(instance)..];
    if initialized && !access.nestmate && !instance && target.class == owner
        && target.descriptor == proto && !is_accessor(target.name)
        && flags & 0x2152f == 0x0a
    {
        return unary_delegate(dex,decl,call).or_else(|| boxed_setter(dex,decl,call));
    }
    if target.class != owner
        || target.name.starts_with('<')
        || is_accessor(target.name)
        || target.descriptor != format!("({}){ret}", parameters.concat())
        || !access.visible(flags)
        || flags & 0x1040 != 0
        || (flags & 8 != 0) == instance
        || (instance && (flags & 2 != 0) != (invoke == InvokeKind::Direct))
    {
        return None;
    }
    Some(Value::Invoke(Box::new(InvokeExpression {
        kind: invoke,
        method: MethodReference {
            class: owner.into(),
            name: target.name.into(),
            parameters: parameters.to_vec(),
            return_type: ret.into(),
        },
        base: if instance {
            receiver(owner, call.arguments.first()?)
        } else {
            call.base.clone()
        },
        arguments: call.arguments[usize::from(instance)..].to_vec(),
    })))
}

// Kotlin property delegates may box a primitive before an erased interface
// write. Keep the explicit Object cast: a Boolean overload is not equivalent.
fn boxed_setter(
    dex: &DexFile<'_>,
    method: &crate::dex::EncodedMethod,
    call: &InvokeExpression,
) -> Option<Value> {
    let [state, primitive] = call.method.parameters.as_slice() else { return None };
    let [base, input] = call.arguments.as_slice() else { return None };
    if call.method.return_type != "V" || !state.starts_with('L') {
        return None;
    }
    let boxed = match primitive.as_str() {
        "Z" => "Ljava/lang/Boolean;",
        "I" => "Ljava/lang/Integer;",
        "J" => "Ljava/lang/Long;",
        "F" => "Ljava/lang/Float;",
        "D" => "Ljava/lang/Double;",
        _ => return None,
    };
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() || code.ins_size != 2 + u16::from(matches!(primitive.as_str(),"J"|"D")) {
        return None;
    }
    let first = code.registers_size.checked_sub(code.ins_size)?;
    let ops = code.decode().ok()?;
    let [wrap, moved, write, end] = ops.as_slice() else { return None };
    let wrap = wrap.invocation().ok()?;
    let write = write.invocation().ok()?;
    let Operands::Register(result) = moved.operands else { return None };
    if wrap.opcode != 0x71 || !wrap.forwards(first + 1..code.registers_size)
        || moved.opcode != 0x0c || result == first || result >= code.registers_size
        || write.opcode != 0x72 || write.registers.as_ref() != [first, result]
        || end.opcode != 0x0e
    {
        return None;
    }
    let conversion = dex.method(wrap.index).ok()?;
    let setter = dex.method(write.index).ok()?;
    if conversion.class != boxed || conversion.name != "valueOf"
        || conversion.descriptor != format!("({primitive}){boxed}")
        || setter.class != state || setter.name != "setValue"
        || setter.descriptor != "(Ljava/lang/Object;)V"
    {
        return None;
    }
    if let Some(interface) = dex.class(state) {
        if interface.access_flags & 0x201 != 0x201 ||
            !interface.virtual_methods.iter().any(|m|m.method_idx == write.index && m.access_flags & 0x104f == 1) {
            return None;
        }
    } else if state != "Landroidx/compose/runtime/MutableState;" {
        // A missing arbitrary interface does not prove a Java-visible API.
        return None;
    }
    let argument = Value::Invoke(Box::new(InvokeExpression {
        kind: InvokeKind::Static,
        base: Value::BaseClass { name:descriptor_to_java_enhanced(boxed) },
        arguments: vec![input.clone()],
        method: MethodReference {
            class: boxed.into(), name: conversion.name.into(),
            parameters: vec![primitive.clone()], return_type: boxed.into(),
        },
    }));
    Some(Value::Invoke(Box::new(InvokeExpression {
        kind: InvokeKind::Interface,
        base: receiver(state,base),
        arguments: vec![receiver("Ljava/lang/Object;",&argument)],
        method: MethodReference {
            class: state.clone(), name: setter.name.into(),
            parameters: vec!["Ljava/lang/Object;".into()], return_type:"V".into(),
        },
    })))
}

// An access$ bridge can point at a private adapter, not a private
// operation. Preserve evaluation order by consuming one reference at a
// time, with no forks, discarded calls, casts, stores or catch regions.
fn unary_delegate(dex: &DexFile<'_>, method: &crate::dex::EncodedMethod,
                  call: &InvokeExpression) -> Option<Value> {
    let [parameter] = call.method.parameters.as_slice() else { return None };
    let code = dex.code(method).ok()??;
    if !parameter.starts_with('L') || code.ins_size != 1 || !code.tries.is_empty() {
        return None;
    }
    let mut reg = code.registers_size.checked_sub(1)?;
    let ops = code.decode().ok()?;
    let (ret, body) = ops.split_last()?;
    if body.is_empty() || body.len() % 2 != 0 { return None; }
    let mut ty = parameter.as_str();
    let mut expr = receiver(ty,call.arguments.first()?);
    for pair in body.chunks_exact(2) {
        let op = &pair[0];
        let invocation = op.invocation().ok()?;
        if invocation.registers.as_ref() != [reg] {
            return None;
        }
        let idx = invocation.index;

        let next = dex.method(idx).ok()?;
        if next.class == call.method.class || next.name.starts_with('<') || is_accessor(next.name)
            || !next.return_type.starts_with('L') || pair[1].opcode != 0x0c {
            return None;
        }
        let Operands::Register(dst) = pair[1].operands else { return None };
        let (kind,base,arguments,parameters) = match op.opcode {
            0x6e | 0x74 if next.class == ty && next.parameter_type_indices.is_empty() =>
                (InvokeKind::Virtual,expr,vec![],vec![]),
            0x71 | 0x77 if next.descriptor == format!("({ty}){}",next.return_type) =>
                (InvokeKind::Static,Value::BaseClass{name:descriptor_to_java_enhanced(next.class)},
                    vec![expr],vec![ty.to_owned()]),
            _ => return None,
        };
        if !next.class.starts_with("Ljava/") {
            let owner = dex.class(next.class)?;
            let decl = owner.methods().find(|m| m.method_idx == idx)?;
            let flags = if kind == InvokeKind::Static { 9 } else { 1 };
            if owner.access_flags & 1 == 0 || decl.access_flags & 0x104f != flags {
                return None;
            }
        }
        expr = Value::Invoke(Box::new(InvokeExpression {
            kind,base,arguments,method:MethodReference {
                class:next.class.into(),name:next.name.into(),parameters,return_type:next.return_type.into()
            }
        }));
        reg = dst;
        ty = next.return_type;
    }
    (returned(ret,reg,2) && ty == call.method.return_type).then_some(expr)
}

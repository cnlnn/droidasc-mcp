//! Project a private static final, single-field forwarding subclass as
//! an anonymous implementation of its verified abstract base. The real
//! marker constructor and source-unit declaration stay separately queryable.
use super::{marker_type, prove};
use crate::decompiler::InheritedContracts;
use crate::dex::{
    DexFile, EncodedValue,
    instruction::Operands,
};
use crate::ir::{Constant, ConstantValue, InvokeExpression, MethodReference, Value};

fn parent_contract(dex: &DexFile<'_>, parent: &str) -> Option<(String, String)> {
    let class = dex.class(parent)?;
    if class.access_flags != 0x401
        || !class.interfaces.is_empty()
        || dex.class_superclass(class).ok()?? != "Ljava/lang/Object;"
        || !class.direct_methods.iter().any(|m| {
            matches!(m.access_flags, 0x10001 | 0x10004)
                && dex
                    .method(m.method_idx)
                    .is_ok_and(|v| v.name == "<init>" && v.descriptor == "()V")
        })
        || !crate::constructor::ParentIndex::default().transparent(dex, parent, "()V".into())
    {
        return None;
    }
    let mut methods = class
        .virtual_methods
        .iter()
        .filter(|m| m.access_flags & 0x400 != 0);
    let abstract_method = methods.next()?;
    if abstract_method.access_flags != 0x401 || methods.next().is_some() {
        return None;
    }
    let method = dex.method(abstract_method.method_idx).ok()?;
    if method.class != parent {
        return None;
    }
    Some((method.name.into(), method.descriptor.into()))
}

impl InheritedContracts {
    pub fn record_delegate_parent(&mut self, dex: &DexFile<'_>, parent: &str) {
        if let Some(method) = parent_contract(dex, parent) {
            self.delegates.insert(parent.into(), method);
        }
    }
}

pub(crate) fn resolve(
    dex: &DexFile<'_>,
    contracts: &InheritedContracts,
    host: &str,
    creation: &InvokeExpression,
    parent: &str,
) -> Option<MethodReference> {
    let init = &creation.method;
    let owner = &init.class;
    let [captured, marker] = init.parameters.as_slice() else {
        return None;
    };
    let [
        Value::Variable(_),
        Value::Constant(Constant {
            value:
                ConstantValue::Integer {
                    value: 0,
                    ty: "L" | "I",
                },
        }),
    ] = creation.arguments.as_slice()
    else {
        return None;
    };
    if !marker_type(owner, marker)
        || !captured.starts_with('L')
        || init.return_type != "V"
        || !owner
            .strip_prefix(host.strip_suffix(';')?)?
            .starts_with('$')
    {
        return None;
    }
    let class = dex.class(owner)?;
    let ([field], [callback]) = (
        class.instance_fields.as_slice(),
        class.virtual_methods.as_slice(),
    ) else {
        return None;
    };
    if class.access_flags != 0x10
        || !class.interfaces.is_empty()
        || !class.static_fields.is_empty()
        || dex.class_superclass(class).ok()?? != parent
        || class.direct_methods.len() != 2
        || field.access_flags != 0x12
        || callback.access_flags != 1
    {
        return None;
    }
    let member = dex.field(field.field_idx).ok()?;
    if member.class != owner || member.ty != captured {
        return None;
    }
    let mut enclosed = false;
    let mut flags = false;
    for ann in dex.class_annotations(class).ok()? {
        let ty = dex.type_descriptor(ann.type_idx).ok()?;
        for e in ann.elements {
            match (ty, dex.string(e.name_idx).ok()?, e.value) {
                ("Ldalvik/annotation/EnclosingClass;", "value", EncodedValue::Type(i))
                    if !enclosed && dex.type_descriptor(i).ok()? == host =>
                {
                    enclosed = true
                }
                ("Ldalvik/annotation/InnerClass;", "accessFlags", EncodedValue::Int(0x1a))
                    if !flags =>
                {
                    flags = true
                }
                ("Ldalvik/annotation/InnerClass;", "name", EncodedValue::String(_)) => (),
                (
                    "Ldalvik/annotation/EnclosingClass;"
                    | "Ldalvik/annotation/InnerClass;"
                    | "Ldalvik/annotation/EnclosingMethod;",
                    _,
                    _,
                ) => return None,
                _ => (),
            }
        }
    }
    if !flags || !enclosed {
        return None;
    }
    let bridge = class.direct_methods.iter().find(|m| {
        dex.method(m.method_idx)
            .is_ok_and(|r| r.name == "<init>" && r.descriptor == format!("({captured}{marker})V"))
    })?;
    if prove(dex, class, bridge)?.target_flags != 0x10002 {
        return None;
    }
    let ctor = class
        .direct_methods
        .iter()
        .find(|m| m.method_idx != bridge.method_idx)?;
    let code = dex.code(ctor).ok()??;
    if !code.tries.is_empty() || code.ins_size != 2 {
        return None;
    }
    let this = code.registers_size.checked_sub(2)?;
    let [call, store, end] = &code.decode().ok()?[..] else {
        return None;
    };
    let target = dex.method(call.invoke_target(0x70, &[this])?).ok()?;
    if target.class != parent
        || target.name != "<init>"
        || target.descriptor != "()V"
        || store.opcode != 0x5b
        || store.operands
            != (Operands::Registers2Index {
                a: this + 1,
                b: this,
                index: field.field_idx,
            })
        || end.opcode != 0x0e
    {
        return None;
    }

    let (name, descriptor) = contracts
        .delegates
        .get(parent)
        .cloned()
        .or_else(|| parent_contract(dex, parent))?;
    let m = dex.method(callback.method_idx).ok()?;
    if m.class != owner
        || m.name != name
        || m.descriptor != descriptor
        || !matches!(m.return_type, "Z" | "B" | "C" | "S" | "I" | "J" | "F" | "D")
    {
        return None;
    }
    let code = dex.code(callback).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    let self_reg = code.registers_size.checked_sub(code.ins_size)?;
    let [load, forward, moved, ret] = &code.decode().ok()?[..] else {
        return None;
    };
    let Operands::Registers2Index { a, b, index } = load.operands else {
        return None;
    };
    if load.opcode != 0x54 || b != self_reg || a >= self_reg || index != field.field_idx {
        return None;
    }
    let params = m
        .parameter_type_indices
        .iter()
        .map(|&i| dex.type_descriptor(i).ok().map(str::to_owned))
        .collect::<Option<Vec<_>>>()?;
    let mut args = vec![a];
    let mut reg = self_reg.checked_add(1)?;
    for ty in &params {
        if !matches!(ty.as_str(), "Z" | "B" | "C" | "S" | "I" | "J" | "F" | "D") {
            return None;
        }
        let end = reg.checked_add(if matches!(ty.as_str(), "J" | "D") {
            2
        } else {
            1
        })?;
        args.extend(reg..end);
        reg = end;
    }
    if reg != code.registers_size {
        return None;
    }
    let idx = forward.invoke_target(0x6e, &args)?;
    let forwarded = dex.method(idx).ok()?;
    let receiver = dex.class(captured)?;
    let width = u16::from(matches!(m.return_type, "J" | "D"));
    if forwarded.class != captured
        || forwarded.descriptor != descriptor
        || forwarded.name != name
        || !crate::recovery::Access::between(dex, host, captured, None).visible(receiver.access_flags)

        || !receiver
            .virtual_methods
            .iter()
            .any(|v| v.method_idx == idx && v.access_flags & 0x104f == 1)
        || moved.opcode != 0x0a + width
        || ret.opcode != 0x0f + width
        || moved.operands != ret.operands
    {
        return None;
    }
    Some(MethodReference {
        class: captured.clone(),
        name,
        parameters: params,
        return_type: m.return_type.into(),
    })
}

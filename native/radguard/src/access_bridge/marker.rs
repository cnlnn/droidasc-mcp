//! D8 may add an empty "-IA" argument solely to give an access constructor
//! a distinct descriptor. Java cannot name that type in the original jar.
use crate::dex::{ClassDef, DexFile, EncodedMethod, instruction::Operands};
use crate::ir::{Constant, ConstantValue, MethodReference, Value};

pub(crate) mod delegate;

struct Proof {
    target_flags: u32,
    cast_arguments: bool,
}

fn marker_type(owner: &str, ty: &str) -> bool {
    owner.strip_suffix(';').is_some_and(|base| ty.strip_suffix("-IA;") == Some(base))
}

fn prove(dex: &DexFile<'_>, class: &ClassDef, method: &EncodedMethod) -> Option<Proof> {
    // Only a package-level synthetic instance constructor. In particular,
    // never drop a user-authored overload, a Kotlin mask or a native method.
    if method.access_flags != 0x11000 {
        return None;
    }
    let m = dex.method(method.method_idx).ok()?;
    if m.name != "<init>" || m.return_type != "V" || m.class != dex.class_descriptor(class).ok()? {
        return None;
    }
    let (last, params) = m.parameter_type_indices.split_last()?;
    let marker = dex.type_descriptor(*last).ok()?;
    if !marker_type(m.class, marker) {
        return None;
    }
    let empty = dex.class(marker)?;
    if empty.access_flags & !1 != 0x1400
        || dex.class_superclass(empty).ok()?? != "Ljava/lang/Object;"
        || !empty.interfaces.is_empty()
        || empty.fields().next().is_some()
        || empty.methods().next().is_some()
    {
        return None;
    }

    let code = dex.code(method).ok()??;
    let mut words = 1u16; // this
    for &ty in params {
        words = words.checked_add(match dex.type_descriptor(ty).ok()? {
            "J" | "D" => 2,
            "V" => return None,
            _ => 1,
        })?;
    }
    if !code.tries.is_empty() || code.ins_size != words.checked_add(1)? {
        return None;
    }
    let start = code.registers_size.checked_sub(code.ins_size)?;
    let ops = code.decode().ok()?;
    let [call, end] = ops.as_slice() else { return None };
    if end.opcode != 0x0e {
        return None;
    }
    let invocation = call.invocation().ok()?;
    if invocation.opcode != 0x70 || !invocation.forwards(start..code.registers_size - 1) {
        return None;
    }
    let target = invocation.index;

    let primary = dex.method(target).ok()?;
    if primary.class != m.class || primary.name != "<init>" || primary.return_type != "V"
        || primary.parameter_type_indices != params
    {
        return None;
    }
    let mut target_flags = None;
    let mut cast_arguments = false;
    for other in &class.direct_methods {
        if other.method_idx == target {
            if other.access_flags & !7 != 0x10000 || target_flags.replace(other.access_flags).is_some() {
                return None;
            }
        } else {
            let candidate = dex.method(other.method_idx).ok()?;
            if candidate.name == "<init>" {
                if other.access_flags & 0x80 != 0 || candidate.parameter_type_indices == params {
                    return None;
                }
                cast_arguments |= candidate.parameter_type_indices.len() == params.len();
            }
        }
    }
    if cast_arguments && !params.iter().all(|&index|
        dex.type_descriptor(index).is_ok_and(|ty| ty.starts_with(['L', '['])))
    {
        return None;
    }
    Some(Proof { target_flags: target_flags?, cast_arguments })
}

// A null marker has no effects. Keep the bridge when a caller could have
// supplied an expression, including a jump past the constant assignment.
fn safe_calls(dex: &DexFile<'_>, class: &ClassDef, target: u32, allow_null: bool) -> bool {
    class.methods().all(|other| match dex.code(other) {
        Ok(None) => true,
        Ok(Some(code)) => code.decode().is_ok_and(|ops| ops.iter().enumerate().all(|(i, op)| {
            let marker = match op.operands {
                Operands::Invoke { index, count, registers } if index == target && op.opcode == 0x70 =>
                    registers.get(..usize::from(count)).and_then(|args| args.last().copied()),
                Operands::InvokeRange { index, count, start } if index == target && op.opcode == 0x76 =>
                    count.checked_sub(1).and_then(|n| start.checked_add(u16::from(n))),
                _ => return true,
            };
            let Some(reg) = marker else { return false };
            allow_null && i != 0 && code.tries.is_empty()
                && matches!(ops[i-1].opcode, 0x12..=0x15)
                && ops[i-1].operands == (Operands::RegisterLiteral { a: reg, value: 0 })
                && !ops.iter().any(|instr| matches!(instr.opcode, 0x2b | 0x2c)
                    || instr.branch_targets().is_some_and(|v| v.as_slice().contains(&Some(op.offset))))
        })),
        Err(_) => false,
    })
}

pub(crate) fn omit(
    dex: &DexFile<'_>, class: &ClassDef, method: &EncodedMethod, root: Option<&str>,
) -> bool {
    if prove(dex, class, method).is_none() {
        return false;
    }
    let Some(root) = root else {
        return safe_calls(dex, class, method.method_idx, true);
    };
    let Ok(owner) = dex.class_descriptor(class) else { return false };
    if crate::recovery::belongs(dex, owner, root).is_none() || dex.class(root).is_none() {
        return false;
    }
    let prefix = format!("{}$", root.trim_end_matches(';'));
    dex.classes().iter().all(|other| dex.class_descriptor(other).is_ok_and(|name| {
        if name != root && !name.starts_with(&prefix) {
            return true;
        }
        let member = crate::recovery::belongs(dex, name, root).is_some();
        (!member && other.access_flags & 0x1000 == 0)
            || safe_calls(dex, other, method.method_idx, member)
    }))
}

pub(crate) fn target(
    dex: &DexFile<'_>, host: &str, call: &MethodReference, args: &[Value], root: Option<&str>,
) -> Option<(MethodReference, Vec<Value>)> {
    if call.name != "<init>" || call.return_type != "V"
        || !marker_type(&call.class, call.parameters.last()?)
        || args.len() != call.parameters.len()
        || !matches!(args.last()?, Value::Constant(Constant {
            value: ConstantValue::Integer { value: 0, ty: "L" | "I" }
        }))
    {
        return None;
    }
    let owner = &call.class;
    let class = dex.class(owner)?;
    let proto = format!("({})V", call.parameters.concat());
    let bridge = class.direct_methods.iter().find(|m| dex.method(m.method_idx)
        .is_ok_and(|r| r.name == "<init>" && r.descriptor == proto))?;
    let proof = prove(dex, class, bridge)?;
    let access = crate::recovery::Access::between(dex, host, owner, root);
    if !access.package || !access.visible(class.access_flags) || !access.visible(proof.target_flags)
    {
        return None;
    }
    let mut target = call.clone();
    target.parameters.pop();
    let mut values = args[..target.parameters.len()].to_vec();
    if proof.cast_arguments {
        for (ty, arg) in target.parameters.iter().zip(&mut values) {
            // write_invoke already types null constructor arguments.
            if !matches!(arg, Value::Constant(_)) {
                *arg = super::receiver(ty, arg);
            }
        }
    }
    Some((target, values))
}

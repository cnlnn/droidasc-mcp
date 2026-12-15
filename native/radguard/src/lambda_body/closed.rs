//! A static trampoline normally triggers class initialization. The APK path
//! can also prove that its compiler-generated adapter is allocated exclusively
//! by the already-active host. This is an application-local proof, not a
//! guarantee about outside code reflectively constructing synthetic classes.
//! The caller has ruled out references from other DEX entries.
use super::*;
use crate::dex::instruction::DecodedInstruction;

pub(crate) fn can_check_adapter(dex: &DexFile<'_>, name: &str) -> bool {
    if !name.contains("$$ExternalSyntheticLambda") && !name.contains("-$$Lambda$") {
        return false;
    }
    let Some(class) = dex.class(name) else {
        return false;
    };
    let ([ctor], [sam]) = (
        class.direct_methods.as_slice(),
        class.virtual_methods.as_slice(),
    ) else {
        return false;
    };
    class.access_flags & !1 == 0x1010
        && class.interfaces.len() == 1
        && class.static_fields.is_empty()
        && class
            .instance_fields
            .iter()
            .all(|f| f.access_flags & !1 == 0x1010)
        && matches!(
            class.source_file_idx.and_then(|i| dex.string(i).ok()),
            Some("lambda" | "R8$$SyntheticClass" | "D8$$SyntheticClass")
        )
        && dex.class_superclass(class).ok().flatten() == Some("Ljava/lang/Object;")
        && ctor.access_flags & !1 == 0x11000
        && sam.access_flags & !0x10 == 1
        && dex
            .method(ctor.method_idx)
            .is_ok_and(|m| m.name == "<init>" && m.class == name && m.return_type == "V")
}

fn constructor_call(op: &DecodedInstruction) -> Option<(u32, u16)> {
    if !matches!(op.opcode, 0x70 | 0x76) {
        return None;
    }
    let call = op.invocation().ok()?;
    Some((call.index, *call.registers.first()?))
}

struct Candidate<'d> {
    owner: &'d str,
    host: &'d str,
    virtual_call: bool,
    ctor: u32,
    constructed: bool,
    rejected: bool,
}

fn candidate<'d>(dex: &'d DexFile<'_>, owner: &'d str) -> Option<Candidate<'d>> {
    if !can_check_adapter(dex, owner) {
        return None;
    }
    let class = dex.class(owner)?;
    let ctor = &class.direct_methods[0];
    let code = dex.code(ctor).ok()??;
    let ops = code.decode().ok()?;
    let [parent, stores @ .., end] = ops.as_slice() else {
        return None;
    };
    let (target, reg) = constructor_call(parent)?;
    let base = dex.method(target).ok()?;
    if !code.tries.is_empty()
        || reg != code.registers_size.checked_sub(code.ins_size)?
        || base.class != "Ljava/lang/Object;"
        || base.name != "<init>"
        || base.descriptor != "()V"
        || end.opcode != 0x0e
        || stores.len() != class.instance_fields.len()
    {
        return None;
    }
    let mut fields = HashSet::new();
    for store in stores {
        let Operands::Registers2Index { a, b, index } = store.operands else {
            return None;
        };
        if !matches!(store.opcode, 0x59..=0x5f)
            || a <= reg
            || b != reg
            || !fields.insert(index)
            || !class.instance_fields.iter().any(|f| f.field_idx == index)
        {
            return None;
        }
    }
    let body = dex.code(&class.virtual_methods[0]).ok()??;
    if !body.tries.is_empty() {
        return None;
    }
    let mut host = None;
    let mut virtual_call = false;
    for op in body.decode().ok()? {
        match (op.opcode, op.operands) {
            (0x71, Operands::Invoke { index, .. })
            | (0x77, Operands::InvokeRange { index, .. }) => {
                let m = dex.method(index).ok()?;
                if host.replace(m.class).is_some()
                    || !(m.name.starts_with("$r8$lambda$") || m.name.starts_with("lambda$"))
                {
                    return None;
                }
            }
            (0x6e, Operands::Invoke { index, .. })
            | (0x74, Operands::InvokeRange { index, .. }) => {
                let m = dex.method(index).ok()?;
                if m.name.starts_with("lambda$") {
                    if host.replace(m.class).is_some() {
                        return None;
                    }
                    virtual_call = true;
                } else if !m.class.starts_with("Ljava/lang/")
                    || !m.name.ends_with("Value")
                    || !m.parameter_type_indices.is_empty()
                {
                    return None;
                }
            }
            (0x00..=0x0c | 0x0e..=0x11 | 0x1f | 0x52..=0x58, _) => (),
            _ => return None,
        }
    }
    let host = host?;
    let stem = host.strip_suffix(';')?;
    let package = stem
        .rsplit_once('/')
        .map_or("L".to_string(), |(p, _)| format!("{p}/"));
    let simple = stem.strip_prefix(&package)?;
    if !owner.starts_with(&format!("{stem}$$ExternalSyntheticLambda"))
        && !owner.starts_with(&format!("{package}-$$Lambda${simple}$"))
    {
        return None;
    }
    Some(Candidate {
        owner,
        host,
        virtual_call,
        ctor: ctor.method_idx,
        constructed: false,
        rejected: false,
    })
}

pub(crate) fn verify_local_adapters(
    dex: &DexFile<'_>,
    candidates: &mut HashSet<String>,
    single_dex: bool,
) {
    let verified = scan(dex, candidates, single_dex).unwrap_or_default();
    *candidates = verified;
}

fn scan(dex: &DexFile<'_>, names: &HashSet<String>, single_dex: bool) -> Option<HashSet<String>> {
    let mut active: Vec<_> = names.iter().filter_map(|s| candidate(dex, s)).collect();
    // A non-final virtual bridge requires stronger evidence: even one
    // potential subclass invalidates direct binding. A split hierarchy
    // cannot be decided using only the current DEX entry.
    let bases: HashSet<_> = dex
        .classes()
        .iter()
        .filter_map(|c| c.superclass_idx)
        .collect();
    active.retain(|c| {
        !c.virtual_call
            || (single_dex
                && dex.class(c.host).is_some_and(|class| {
                    class.access_flags & 0x600 == 0 && !bases.contains(&class.class_idx)
                }))
    });
    if active.is_empty() {
        return None;
    }
    let mut strings = HashMap::new();
    let mut classes = HashMap::new();
    let mut ctors = HashMap::new();
    let mut literals = HashMap::new();
    for (id, c) in active.iter().enumerate() {
        let class = dex.class(c.owner)?;
        classes.insert(class.class_idx, id);
        ctors.insert(c.ctor, id);
        strings.insert(*dex.type_ids().get(class.class_idx as usize)?, id);
        let path = c.owner.strip_prefix('L')?.strip_suffix(';')?;
        literals.insert(path.replace('/', "."), id);
        literals.insert(path.to_string(), id);
    }
    for literal in dex.strings() {
        if let Some(&id) = literals.get(literal) {
            active[id].rejected = true
        }
    }
    // Pre-filter by instruction words, never by DEX bytes as proof. Decode
    // matching methods before inspecting opcodes. One pass per DEX entry.
    for class in dex.classes() {
        let caller = dex.class_descriptor(class).ok()?;
        for m in class.methods() {
            let Some(code) = dex.code(m).ok()? else {
                continue;
            };
            let mut units = code.instruction_units().peekable();
            let mut hit = false;
            while let Some(word) = units.next() {
                let Some(index) = units.peek().copied().map(u32::from) else {
                    break;
                };
                hit = match word & 255 {
                    0x1a => strings.contains_key(&index),
                    0x1b => true,
                    0x1c | 0x22 => classes.contains_key(&index),
                    0x70 | 0x76 => ctors.contains_key(&index),
                    0xfc..=0xfe => dex.header.version >= 38,
                    _ => false,
                };
                if hit {
                    break;
                }
            }
            if !hit {
                continue;
            }
            let ops = code.decode().ok()?;
            for (i, op) in ops.iter().enumerate() {
                if matches!(op.opcode, 0xfc..=0xfe) {
                    return None;
                }
                if let Operands::RegisterIndex { a, index } = op.operands {
                    match op.opcode {
                        0x1a | 0x1b if strings.contains_key(&index) => {
                            active[strings[&index]].rejected = true
                        }
                        0x1c if classes.contains_key(&index) => {
                            active[classes[&index]].rejected = true
                        }
                        0x22 if classes.contains_key(&index) => {
                            let c = &mut active[classes[&index]];
                            if caller != c.host
                                || dex.method(m.method_idx).ok()?.name == "<clinit>"
                                || ops.get(i + 1).and_then(constructor_call) != Some((c.ctor, a))
                            {
                                c.rejected = true;
                            } else {
                                c.constructed = true;
                            }
                        }
                        _ => (),
                    }
                }
                if let Some((target, receiver)) = constructor_call(op)
                    && let Some(&id) = ctors.get(&target)
                {
                    let c = &mut active[id];
                    if caller != c.host
                        || i == 0
                        || ops[i - 1].opcode != 0x22
                        || !matches!(ops[i-1].operands,Operands::RegisterIndex{a,index}
                            if a==receiver && classes.get(&index)==Some(&id))
                    {
                        c.rejected = true;
                    }
                }
            }
        }
    }
    Some(
        active
            .into_iter()
            .filter(|c| c.constructed && !c.rejected)
            .map(|c| c.owner.to_owned())
            .collect(),
    )
}

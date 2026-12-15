//! Old D8 stateless SAMs use a singleton, not an allocation at each call.
//! Restore one shared field only for a proven, side-effect-free adapter.
use crate::dex::{
    ClassDef, DexFile,
    instruction::Operands,
};
use crate::types::{descriptor_to_java as java, java_identifier};
use crate::writer::{MemberKind, MemberReference, SourceOutput};
use std::collections::BTreeMap;

fn adapter(dex: &DexFile<'_>, host: &str, owner: &str, name: &str) -> Option<SourceOutput> {
    let class = dex.class(owner)?;
    let ([field], [init, ctor], [sam], [interface]) = (
        class.static_fields.as_slice(),
        class.direct_methods.as_slice(),
        class.virtual_methods.as_slice(),
        class.interfaces.as_slice(),
    ) else {
        return None;
    };
    let field_ref = dex.field(field.field_idx).ok()?;
    if class.access_flags & 0x1010 != 0x1010
        || !class.instance_fields.is_empty()
        || dex.class_superclass(class).ok()?? != "Ljava/lang/Object;"
        || field.access_flags & 0x1058 != 0x1018
        || field.initial_value.is_some()
        || field_ref.class != owner
        || field_ref.name != "INSTANCE"
        || field_ref.ty != owner
        || sam.access_flags & 0x20029 != 1
        || init.access_flags & 0x20028 != 8
        || ctor.access_flags & 0x20028 != 0
    {
        return None;
    }
    for (m, expected) in [(init, "<clinit>"), (ctor, "<init>")] {
        let resolved = dex.method(m.method_idx).ok()?;
        if resolved.class != owner || resolved.name != expected || resolved.descriptor != "()V" {
            return None;
        }
    }
    let code = dex.code(init).ok()??;
    let [new, call, store, ret] = &code.decode().ok()?[..] else {
        return None;
    };
    let Operands::RegisterIndex { a, index } = new.operands else {
        return None;
    };
    if !code.tries.is_empty()
        || new.opcode != 0x22
        || dex.type_descriptor(index).ok()? != owner
        || call.invoke_target(0x70, &[a])? != ctor.method_idx
        || store.opcode != 0x69
        || store.operands
            != (Operands::RegisterIndex {
                a,
                index: field.field_idx,
            })
        || ret.opcode != 0x0e
    {
        return None;
    }
    let code = dex.code(ctor).ok()??;
    let [call, ret] = &code.decode().ok()?[..] else {
        return None;
    };
    let (args, idx) = call.invoke_as(0x70)?;
    let parent = dex.method(idx).ok()?;
    if !code.tries.is_empty()
        || code.ins_size != 1
        || args != [code.registers_size.checked_sub(1)?]
        || parent.class != "Ljava/lang/Object;"
        || parent.name != "<init>"
        || parent.descriptor != "()V"
        || ret.opcode != 0x0e
    {
        return None;
    }

    let method = dex.method(sam.method_idx).ok()?;
    let code = dex.code(sam).ok()??;
    if method.class != owner || !code.tries.is_empty() {
        return None;
    }
    let first = code
        .registers_size
        .checked_sub(code.ins_size)?
        .checked_add(1)?;
    let mut types = method
        .parameter_type_indices
        .iter()
        .map(|&t| dex.type_descriptor(t).ok())
        .collect::<Option<Vec<_>>>()?;
    if types.len() != usize::from(code.ins_size - 1)
        || types.iter().any(|t| matches!(*t, "J" | "D"))
    {
        return None;
    }
    let ops = code.decode().ok()?;
    let mut args: Vec<_> = (0..types.len()).map(|i| format!("a{i}")).collect();
    let mut last = None;
    let mut iter = ops.iter();
    let call = loop {
        let op = iter.next()?;
        if op.opcode != 0x1f {
            break op;
        }
        let Operands::RegisterIndex { a, index } = op.operands else {
            return None;
        };
        let i = usize::from(a.checked_sub(first)?);
        if last.is_some_and(|previous| previous >= i) {
            return None;
        }
        last = Some(i);
        *types.get_mut(i)? = dex.type_descriptor(index).ok()?;
        args[i] = format!("({}) a{i}", java(types[i]));
    };
    let (regs, target_idx) = call.invoke_as(0x71)?;
    let target = dex.method(target_idx).ok()?;
    if target.class != host
        || !target.name.starts_with("lambda$")
        || target.parameter_type_indices.len() != types.len()
        || !regs.into_iter().eq(first..code.registers_size)
        || target.return_type != method.return_type
    {
        return None;
    }
    for (t, &id) in types.iter().zip(target.parameter_type_indices) {
        if *t != dex.type_descriptor(id).ok()? {
            return None;
        }
    }
    let declared = dex
        .class(host)?
        .direct_methods
        .iter()
        .find(|m| m.method_idx == target_idx)?;
    if declared.access_flags & 0x1008 != 0x1008 {
        return None;
    }
    match iter.as_slice() {
        [ret] if ret.opcode == 0x0e && method.return_type == "V" => (),
        [mv, ret]
            if mv.opcode == 0x0c
                && ret.opcode == 0x11
                && mv.operands == ret.operands
                && method.return_type.starts_with(['L', '[']) =>
        {
            ()
        }
        _ => return None,
    }
    let mut result = SourceOutput::default();
    result.projections.insert("singleton");
    let interface = java(dex.type_descriptor(*interface).ok()?);
    result.source.push_str(&format!(
        "\n    // DEX singleton: {owner}->INSTANCE\n    private static final {interface} {name} = "
    ));
    if last.is_none() {
        result.source.push_str(&format!("{}::", java(host)));
    } else {
        let params = (0..types.len())
            .map(|i| format!("a{i}"))
            .collect::<Vec<_>>()
            .join(", ");
        result
            .source
            .push_str(&format!("({params}) -> {}.", java(host)));
    }
    let start = result.source.len();
    result.source.push_str(&java_identifier(target.name));
    result.member_references.push(MemberReference {
        start,
        end: result.source.len(),
        kind: MemberKind::Method,
        class: host.into(),
        name: target.name.into(),
        descriptor: target.descriptor.into(),
        declaration: false,
        synthetic: true,
    });
    if last.is_some() {
        result.source.push_str(&format!("({})", args.join(", ")))
    }
    result.source.push_str(";\n");
    Some(result)
}

pub(crate) fn restore(dex: &DexFile<'_>, class: &ClassDef, out: &mut SourceOutput) {
    if !class.static_fields.is_empty()
        || class.access_flags & 0x4200 != 0
        || !out.source.contains(".INSTANCE")
        || class
            .direct_methods
            .iter()
            .any(|m| dex.method(m.method_idx).is_ok_and(|v| v.name == "<clinit>"))
    {
        return;
    }
    let Ok(host) = dex.class_descriptor(class) else {
        return;
    };
    let Some(path) = host.strip_prefix('L').and_then(|s| s.strip_suffix(';')) else {
        return;
    };
    let (package, simple) = path.rsplit_once('/').unwrap_or(("", path));
    let package = if package.is_empty() {
        String::new()
    } else {
        format!("{package}/")
    };
    let prefix = format!("L{package}-$$Lambda${simple}$");
    let mut restored = BTreeMap::new();
    let mut decls = SourceOutput::default();
    let mut edits = vec![];
    for r in &out.member_references {
        if r.kind != MemberKind::Field
            || r.declaration
            || r.name != "INSTANCE"
            || r.descriptor != r.class
            || !r.class.starts_with(&prefix)
            || r.class.contains(['\n', '\r', '\\'])
        {
            continue;
        }
        let qualifier = format!("{}.", java(&r.class));
        if !out.source[..r.start].ends_with(&qualifier) {
            continue;
        }
        let next = restored.len();
        let name = restored.entry(&r.class).or_insert_with(|| {
            let name = format!("$sharedCallback${next}");
            if out.source.contains(&name) {
                return None;
            }
            decls.append(adapter(dex, host, &r.class, &name)?);
            Some(name)
        });
        if let Some(name) = name {
            edits.push((
                r.start - qualifier.len()..r.start,
                format!("{}.", java(host)),
            ));
            edits.push((r.start..r.end, name.clone()));
        }
    }
    if !edits.is_empty()
        && let Some(mut updated) = out.edited(edits)
    {
        updated.append(decls);
        *out = updated;
    }
}

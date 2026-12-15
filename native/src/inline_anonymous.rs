//! Conservative source-unit rewrite. The package companion rendering remains
//! authoritative whenever DEX ownership, capture order or source spans differ.
use super::{DexFile, SourceOutput, Value};
use radguard::dex::{
    EncodedMethod,
    instruction::Operands,
};
use radguard::writer::MemberKind;
use std::collections::BTreeMap;

fn proof(
    dex: &DexFile<'_>,
    method: &EncodedMethod,
    inner: &str,
    interface: &str,
    constructor: &EncodedMethod,
) -> Option<usize> {
    let m = dex.method(method.method_idx).ok()?;
    let init = dex.method(constructor.method_idx).ok()?;
    let count = m.parameter_type_indices.len();
    // Only forward single-register integer parameters verbatim. Avoid hidden
    // receivers, side effects, aliasing and computed constructor arguments.
    let sig = format!("({})", "I".repeat(count));
    if m.descriptor != format!("{sig}{interface}")
        || init.descriptor != format!("{sig}V")
        || init.name != "<init>"
        || init.class != inner
    {
        return None;
    }
    let body = dex.code(method).ok()??;
    if !body.tries.is_empty()
        || body.ins_size as usize != count + usize::from(method.access_flags & 8 == 0)
    {
        return None;
    }
    let code = body.decode().ok()?;
    let (new, invoke, cast, ret) = match &code[..] {
        [new, invoke, ret] => (new, invoke, None, ret),
        [new, invoke, cast, ret] => (new, invoke, Some(cast), ret),
        _ => return None,
    };
    let Operands::RegisterIndex { a, index } = new.operands else {
        return None;
    };
    let base = body.registers_size.checked_sub(body.ins_size)?;
    if new.opcode != 0x22
        || a >= base
        || dex.type_descriptor(index).ok()? != inner
        || ret.opcode != 0x11
        || ret.operands != Operands::Register(a)
    {
        return None;
    }
    if let Some(cast) = cast {
        let Operands::RegisterIndex { a: r, index } = cast.operands else {
            return None;
        };
        if cast.opcode != 0x1f || r != a || dex.type_descriptor(index).ok()? != interface {
            return None;
        }
    }
    let (args, target) = invoke.invoke_as(0x70)?;
    let first = body
        .registers_size
        .checked_sub(u16::try_from(count).ok()?)?;
    if target != constructor.method_idx
        || args.first() != Some(&a)
        || !args[1..].iter().copied().eq(first..body.registers_size)
    {
        return None;
    }

    let body = dex.code(constructor).ok()??;
    if !body.tries.is_empty() || body.ins_size as usize != count + 1 {
        return None;
    }
    let receiver = body.registers_size.checked_sub(body.ins_size)?;
    let code = body.decode().ok()?;
    let mut captured = Vec::new();
    let class = dex.class(inner)?;
    for (i, save) in code.get(..count)?.iter().enumerate() {
        let Operands::Registers2Index { a, b, index } = save.operands else {
            return None;
        };
        let field = class
            .instance_fields
            .iter()
            .find(|f| f.field_idx == index)?;
        let r = dex.field(index).ok()?;
        if save.opcode != 0x59
            || b != receiver
            || usize::from(a) != usize::from(receiver) + 1 + i
            || field.access_flags & 0x1010 != 0x1010
            || r.class != inner
            || r.ty != "I"
            || captured.contains(&index)
        {
            return None;
        }
        captured.push(index);
    }
    let (args, target) = code.get(count)?.invoke_as(0x70)?;
    let parent = dex.method(target).ok()?;
    if args != [receiver]
        || parent.class != "Ljava/lang/Object;"
        || parent.name != "<init>"
        || parent.descriptor != "()V"
        || code.last()?.opcode != 0x0e
    {
        return None;
    }
    // Preserve a mutable counter initialized from a captured integer after super().
    let rest = code.get(count + 1..code.len() - 1)?;
    match rest {
        [] => {}
        [load, save] if load.opcode == 0x52 && save.opcode == 0x59 => {
            let Operands::Registers2Index { a, b, index } = load.operands else {
                return None;
            };
            let Operands::Registers2Index {
                a: r,
                b: dst,
                index: id,
            } = save.operands
            else {
                return None;
            };
            let field = dex.field(id).ok()?;
            if b != receiver
                || dst != receiver
                || a != r
                || a == receiver
                || a >= body.registers_size
                || !captured.contains(&index)
                || captured.contains(&id)
                || field.class != inner
                || field.ty != "I"
                || !class.instance_fields.iter().any(|f| f.field_idx == id)
            {
                return None;
            }
        }
        _ => return None,
    }
    Some(count)
}

fn parameters(signature: &str, count: usize) -> Option<Vec<&str>> {
    let text = signature.strip_prefix('(')?.strip_suffix(')')?;
    if text.is_empty() && count == 0 {
        return Some(vec![]);
    }
    let args = text
        .split(", ")
        .map(|p| p.strip_prefix("int "))
        .collect::<Option<Vec<_>>>()?;
    (args.len() == count
        && args.iter().all(|a| {
            a.starts_with('p')
                && a.chars()
                    .all(|c| c.is_ascii_alphanumeric() || matches!(c, '_' | '$'))
        }))
    .then_some(args)
}

// Track the original byte ranges copied into the rewritten source. References
// crossing an edit invalidate the entire rewrite rather than losing a link.
#[derive(Default)]
struct Layout {
    source: String,
    copied: BTreeMap<usize, (usize, usize)>,
}
impl Layout {
    fn copy(&mut self, old: &str, start: usize, end: usize) -> Option<()> {
        if start != end {
            self.copied.insert(start, (end, self.source.len()));
            self.source.push_str(old.get(start..end)?);
        }
        Some(())
    }
}

pub(super) fn rewrite(
    dex: &DexFile<'_>,
    root: &str,
    root_end: usize,
    output: &SourceOutput,
    unit: &Value,
) -> Option<(SourceOutput, usize, usize, String)> {
    let [outer, info] = unit["members"].as_array()?.as_slice() else {
        return None;
    };
    if info["anonymous"] != true
        || info["enclosing_class"] != root
        || info["dex_entry"] != outer["dex_entry"]
    {
        return None;
    }
    let inner = info["class_name"].as_str()?;
    let enclosing = info["enclosing_method"].as_str()?;
    let class = dex.class(inner)?;
    let [constructor] = class.direct_methods.as_slice() else {
        return None;
    };
    let [iface] = class.interfaces.as_slice() else {
        return None;
    };
    let interface = dex.type_descriptor(*iface).ok()?;
    if dex.class_superclass(class).ok()?? != "Ljava/lang/Object;" || !class.static_fields.is_empty()
    {
        return None;
    }
    let mut methods = dex.class(root)?.methods().filter(|m| {
        dex.method(m.method_idx)
            .is_ok_and(|r| enclosing == format!("{root}->{}{}", r.name, r.descriptor))
    });
    let method = methods.next()?;
    if methods.next().is_some() {
        return None;
    }
    let count = proof(dex, method, inner, interface, constructor)?;
    let old = &output.source;
    let parent = old.get(..root_end)?;
    let child = old.get(root_end + 1..)?;
    let binary = inner
        .strip_prefix('L')?
        .strip_suffix(';')?
        .replace('/', ".");
    let simple = binary.rsplit('.').next()?;
    let ty = interface
        .strip_prefix('L')?
        .strip_suffix(';')?
        .replace('/', ".");
    let header = child.lines().next()?;
    if header.strip_prefix("final ").unwrap_or(header)
        != format!("class {simple} implements {ty} {{")
        || !child.ends_with("}\n")
        || parent.matches(simple).count() != 1
        || child.matches(simple).count() != 2
    {
        return None;
    }
    let declaration = output.member_references.iter().find(|r| {
        r.declaration
            && r.kind == MemberKind::Method
            && r.class == root
            && format!("{root}->{}{}", r.name, r.descriptor) == enclosing
    })?;
    let ctor = output
        .member_references
        .iter()
        .find(|r| r.declaration && r.class == inner && r.name == "<init>")?;
    let signature = parent.get(declaration.end..)?.lines().next()?;
    let args = parameters(signature, count)?;
    let init_args = parameters(old.get(ctor.end..)?.lines().next()?, count)?;
    if old.get(ctor.start..ctor.end)? != simple || !old.get(..ctor.start)?.ends_with("\n    ") {
        return None;
    }
    let allocation = format!("new {binary}({})", args.join(", "));
    let start = parent.find(&allocation)?;
    let end = start + allocation.len();
    let statement = parent
        .get(declaration.end + signature.len()..)?
        .strip_prefix("\n    {\n        return ")?;
    if !statement.starts_with(&format!("{allocation};\n    }}\n"))
        && !statement.starts_with(&format!("(({ty}) {allocation});\n    }}\n"))
    {
        return None;
    }
    if output
        .member_references
        .iter()
        .any(|r| r.class == inner && r.kind == MemberKind::Field && args.contains(&r.name.as_str()))
    {
        return None;
    }

    let mut layout = Layout::default();
    layout.copy(old, 0, start)?;
    let inline_start = layout.source.chars().count();
    layout.source.push_str(&format!("new {ty}() {{\n"));
    let mut pos = root_end + 1 + header.len() + 1;
    let mut in_ctor = false;
    let mut replaced_ctor = false;
    let mut assigned = 0;
    for line in old.get(pos..old.len() - 2)?.split_inclusive('\n') {
        if pos + 4 == ctor.start {
            // Replace the constructor declaration with an instance initializer.
            in_ctor = true;
            replaced_ctor = true;
        } else {
            if line != "\n" {
                layout.source.push_str("        ");
            }
            if in_ctor && assigned < count && line.starts_with("        this.") {
                let suffix = format!(" = {};\n", init_args[assigned]);
                let left = line.strip_suffix(&suffix)?;
                layout.copy(old, pos, pos + left.len())?;
                layout.source.push_str(&format!(" = {};\n", args[assigned]));
                assigned += 1;
            } else {
                layout.copy(old, pos, pos + line.len())?;
            }
            if in_ctor && line == "    }\n" {
                in_ctor = false;
            }
        }
        pos += line.len();
    }
    if !replaced_ctor || in_ctor || assigned != count {
        return None;
    }
    layout.source.push_str("        }");
    let inline_end = layout.source.chars().count();
    layout.copy(old, end, root_end)?;
    let mut links = Vec::new();
    for link in &output.member_references {
        if link == ctor {
            continue;
        }
        let (&base, &(stop, dst)) = layout.copied.range(..=link.start).next_back()?;
        if link.end > stop {
            return None;
        }
        let mut r = link.clone();
        r.start = dst + (link.start - base);
        r.end = dst + (link.end - base);
        links.push(r);
    }
    links.sort_by_key(|r| r.start);
    Some((
        SourceOutput {
            source: layout.source,
            member_references: links,
            projections: output.projections.clone(),
        },
        inline_start,
        inline_end,
        format!("{inner}-><init>{}", ctor.descriptor),
    ))
}

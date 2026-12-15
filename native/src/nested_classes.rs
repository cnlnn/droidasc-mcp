//! Source-unit layout. Only the annotation / SAM ownership tree supplied by
//! assemble() can introduce a member. No '$'-based class discovery here.
use super::{
    BTreeMap, BTreeSet, ClassDef, DexFile, MemberKind, SourceOutput, Value, enclosing_order, json,
};
use radguard::types::{descriptor_to_java as java, java_identifier};
use std::ops::Range;

type Edits = Vec<(Range<usize>, String)>;
type Parts = BTreeMap<String, (Value, SourceOutput)>;

pub(super) fn capture_evidence(dex: &DexFile<'_>, class: &ClassDef, info: &mut Value) {
    use radguard::dex::instruction::Operands;
    let evidence = || -> Option<()> {
        let owner = info["enclosing_class"].as_str()?;
        if info["inner_access_flags"].as_u64()? & 8 != 0 {
            return None;
        }
        let mut ctors = class
            .direct_methods
            .iter()
            .filter(|m| dex.method(m.method_idx).is_ok_and(|v| v.name == "<init>"));
        let ctor = ctors.next()?;
        if ctors.next().is_some() {
            return None;
        }
        let body = dex.code(ctor).ok()??;
        let this = body.registers_size.checked_sub(body.ins_size)?;
        let ops = body.decode().ok()?;
        let store = ops.first()?;
        let Operands::Registers2Index { a, b, index } = store.operands else {
            return None;
        };
        let f = dex.field(index).ok()?;
        if store.opcode != 0x5b
            || b != this
            || a != this.checked_add(1)?
            || f.name != "this$0"
            || f.ty != owner
            || f.class != dex.class_descriptor(class).ok()?
            || !class
                .instance_fields
                .iter()
                .any(|v| v.field_idx == index && v.access_flags & 0x1058 == 0x1010)
            || !dex
                .method(ctor.method_idx)
                .ok()?
                .descriptor
                .starts_with(&format!("({owner}"))
            || body.tries.iter().any(|t| t.start_addr == 0)
        {
            return None;
        }
        Some(())
    };
    if evidence().is_some() {
        info["outer_store"] = json!(true)
    }
}

struct Name {
    simple: String,
    path: String,
    depth: usize,
}

// Lex only generated Java. The writer always emits qualified non-java.lang
// type names. Literals and comments must survive byte-for-byte.
fn words(text: &str) -> Vec<Range<usize>> {
    let mut result = vec![];
    let b = text.as_bytes();
    let mut i = 0;
    while i < b.len() {
        let start = i;
        match b[i] {
            b'/' if b.get(i + 1) == Some(&b'/') => {
                i += 2;
                while i < b.len() && b[i] != b'\n' {
                    i += 1
                }
            }
            b'/' if b.get(i + 1) == Some(&b'*') => {
                i += 2;
                while i + 1 < b.len() && &b[i..i + 2] != b"*/" {
                    i += 1
                }
                i += 2;
            }
            q @ (b'"' | b'\'') => {
                i += 1;
                while i < b.len() {
                    let c = b[i];
                    i += 1;
                    if c == q {
                        break;
                    }
                    if c == b'\\' {
                        i += 1
                    }
                }
            }
            c if ident(c) => {
                i += 1;
                while i < b.len() && ident(b[i]) {
                    i += 1
                }
                result.push(start..i);
            }
            _ => i += 1,
        }
    }
    result
}
fn ident(c: u8) -> bool {
    c.is_ascii_alphanumeric() || c == b'$' || c == b'_' || c >= 128
}
fn short(fqn: &str) -> &str {
    fqn.rsplit('.').next().unwrap_or(fqn)
}

// Only drop the outer parameter when the single DEX constructor stored it
// before super(), no other code touches the synthetic field, and every
// allocation at this source boundary passes the immediate enclosing this.
fn implicit_outer(
    name: &str,
    parent: &str,
    names: &BTreeMap<String, Name>,
    sources: &BTreeMap<&str, &SourceOutput>,
    tokens: &BTreeMap<&str, Vec<Range<usize>>>,
) -> Option<Vec<(String, Range<usize>, String)>> {
    let src = sources[name];
    let mut changes = vec![];
    let ty = java(parent);
    let field = format!("    final {ty} this$0;\n");
    let f = src.source.find(&field)?;
    let ctor = src
        .member_references
        .iter()
        .find(|r| r.declaration && r.name == "<init>" && r.class == name)?;
    let start = ctor.end + 1;
    let param = src
        .source
        .get(start..)?
        .strip_prefix(&format!("{ty} "))?
        .split([',', ')'])
        .next()?;
    if param != "p1" && !(param.starts_with("p1_") && param.bytes().all(ident)) {
        return None;
    }
    let end = start + ty.len() + 1 + param.len();
    let assign = format!("        this.this$0 = {param};\n");
    let a = src.source.find(&assign)?;
    if f >= ctor.start || a <= ctor.end {
        return None;
    }
    let arg_end = match src.source.get(end..)? {
        tail if tail.starts_with(", ") => end + 2,
        tail if tail.starts_with(')') => end,
        _ => return None,
    };
    let scope_end = a + src.source.get(a..)?.find("\n    }")?;
    for r in &tokens[name] {
        if r.start >= start
            && r.start < scope_end
            && &src.source[r.clone()] == param
            && r.end != end
            && !(a..a + assign.len()).contains(&r.start)
        {
            return None;
        }
    }
    changes.push((name.to_string(), f..f + field.len(), String::new()));
    changes.push((name.to_string(), a..a + assign.len(), String::new()));
    changes.push((name.to_string(), start..arg_end, String::new()));
    let fqn = java(name);
    let mut declared = false;
    let mut stored = false;
    for (&host, out) in sources {
        for r in &out.member_references {
            if r.kind != MemberKind::Field || r.class != name || r.name != "this$0" {
                continue;
            }
            if host != name {
                return None;
            }
            if r.declaration && (f..f + field.len()).contains(&r.start) {
                declared = true;
                continue;
            }
            if (a..a + assign.len()).contains(&r.start) {
                stored = true;
                continue;
            }
            let begin = r.start.checked_sub(5)?;
            if out.source.get(begin..r.end) != Some("this.this$0")
                || out.source[..begin].ends_with('.')
                || out.source[r.end..].starts_with(" = ")
            {
                return None;
            }
            changes.push((host.to_string(), begin..r.end, String::new()));
            changes.push((
                host.to_string(),
                begin..begin,
                format!("{}.this", names[parent].path),
            ));
        }
        for r in &tokens[host] {
            if &out.source[r.clone()] != short(&fqn) || !out.source[..r.end].ends_with(&fqn) {
                continue;
            }
            let prefix = &out.source[..r.end - fqn.len()];
            if prefix.ends_with("extends ") {
                return None;
            }
            if !prefix.ends_with("new ") {
                continue;
            }
            if host != parent {
                return None;
            }
            let new_start = prefix.len() - 4;
            let rest = out.source.get(r.end..)?;
            let take = if rest.starts_with("(this, ") {
                7
            } else if rest.starts_with("(this)") {
                5
            } else {
                return None;
            };
            changes.push((
                host.to_string(),
                new_start..r.end + take,
                format!("new {}(", names[name].simple),
            ));
        }
    }
    (declared && stored).then_some(changes)
}

pub(super) fn rewrite(
    root: &str,
    entry: &str,
    output: &SourceOutput,
    parts: &Parts,
) -> Option<(SourceOutput, Value)> {
    let order = enclosing_order(root, parts);
    if order.len() < 2 {
        return None;
    }
    let mut names = BTreeMap::from([(
        root.to_string(),
        Name {
            simple: short(&java(root)).to_owned(),
            path: java(root),
            depth: 0,
        },
    )]);
    let mut sources = BTreeMap::from([(root, output)]);
    let mut children = BTreeMap::<&str, Vec<&str>>::new();
    let mut used = BTreeSet::new();
    let mut lookup = BTreeMap::new();
    for name in order.iter().skip(1) {
        let (info, out) = parts.get(name)?;
        let parent = info["enclosing_class"].as_str()?;
        let enclosing = names.get(parent)?;
        let old = java(name);
        let mut simple = short(&old).to_string();
        if let Some(inner) = info["inner_name"].as_str()
            && info.get("enclosing_method").is_none()
            && *name == format!("{}${inner};", parent.trim_end_matches(';'))
        {
            simple = java_identifier(inner).into_owned();
        }
        if enclosing.path.split('.').any(|s| s == simple) || !used.insert((parent, simple.clone()))
        {
            return None;
        }
        let path = format!("{}.{simple}", enclosing.path);
        let depth = enclosing.depth + 1;
        names.insert(
            name.clone(),
            Name {
                simple,
                path,
                depth,
            },
        );
        if lookup
            .insert(short(&old).to_string(), (old, name.as_str()))
            .is_some()
        {
            return None;
        }
        sources.insert(name.as_str(), out);
        children.entry(parent).or_default().push(name);
    }
    let tokens: BTreeMap<_, _> = sources
        .iter()
        .map(|(&name, s)| (name, words(&s.source)))
        .collect();
    let mut implicit = BTreeSet::new();
    let mut edits = BTreeMap::<String, Edits>::new();
    for name in order.iter().skip(1) {
        let info = &parts[name].0;
        if info["outer_store"] == true
            && let Some(changes) = implicit_outer(
                name,
                info["enclosing_class"].as_str()?,
                &names,
                &sources,
                &tokens,
            )
        {
            for (host, r, text) in changes {
                edits.entry(host).or_default().push((r, text))
            }
            implicit.insert(name);
        }
    }
    let mut ready = BTreeMap::new();
    let mut records = BTreeMap::new();
    for name in &order {
        let out = sources[name.as_str()];
        let text = &out.source;
        let n = &names[name];
        let mut changes = edits.remove(name).unwrap_or_default();
        let removed: Vec<_> = changes.iter().map(|(r, _)| r.clone()).collect();
        let mut info = if name == root {
            json!({"class_name":root,"dex_entry":entry})
        } else {
            parts[name].0.clone()
        };
        let mut declaration = name == root;
        let member_positions: BTreeMap<_, _> =
            out.member_references.iter().map(|r| (r.start, r)).collect();
        for r in &tokens[name.as_str()] {
            let Some((old, owner)) = lookup.get(&text[r.clone()]) else {
                continue;
            };
            let before = &text[..r.start];
            if !declaration
                && name == owner
                && ["class ", "interface ", "enum "]
                    .iter()
                    .any(|kw| before.ends_with(kw))
            {
                let flags = info["inner_access_flags"].as_u64().unwrap_or(0);
                let access = match flags & 7 {
                    1 => "public ",
                    2 => "private ",
                    4 => "protected ",
                    0 => "",
                    _ => return None,
                };
                let (modifier, form) = if implicit.contains(name) {
                    ("", "implicit_outer")
                } else if flags & 8 != 0 {
                    ("static ", "static")
                } else {
                    ("static ", "lowered_static")
                };
                info["member_form"] = json!(form);
                info["source_name"] = json!(n.simple);
                info.as_object_mut()?.remove("outer_store");
                let at = before.rfind('\n').map_or(0, |i| i + 1);
                changes.push((at..at, format!("{access}{modifier}")));
                changes.push((r.clone(), n.simple.clone()));
                declaration = true;
                continue;
            }
            if let Some(link) = member_positions.get(&r.start) {
                if link.declaration && link.name == "<init>" && link.class == *name {
                    changes.push((r.clone(), n.simple.clone()));
                }
                continue;
            }
            if !text[..r.end].ends_with(old) {
                continue;
            }
            let at = r.end - old.len();
            if at > 0 && (ident(text.as_bytes()[at - 1]) || text.as_bytes()[at - 1] == b'.') {
                continue;
            }
            if removed.iter().any(|span| span.contains(&at)) {
                continue;
            }
            changes.push((at..r.end, names[*owner].path.clone()));
        }
        if !declaration {
            return None;
        }
        if n.depth > 0 {
            let indent = "    ".repeat(n.depth);
            let mut lines = Vec::new();
            for (i, _) in text
                .match_indices('\n')
                .map(|(i, c)| (i + 1, c))
                .chain(std::iter::once((0, "")))
            {
                if i != text.len()
                    && text.as_bytes()[i] != b'\n'
                    && !removed.iter().any(|r| r.contains(&i))
                {
                    lines.push((i..i, indent.clone()));
                }
            }
            lines.append(&mut changes);
            changes = lines;
        }
        let mut part = out.edited(changes)?;
        let close = format!("{}}}\n", "    ".repeat(n.depth));
        let cut = part.source.strip_suffix(&close)?.len();
        if part.member_references.iter().any(|r| r.end > cut) {
            return None;
        }
        part.source.truncate(cut);
        ready.insert(name.as_str(), (part, close));
        records.insert(name.as_str(), info);
    }
    // Iterative traversal avoids recursion for deep, adversarial enclosure metadata.
    let mut stack = vec![(root, false)];
    let mut result = SourceOutput::default();
    let mut offset = 0;
    while let Some((name, closing)) = stack.pop() {
        let (part, close) = ready.get_mut(name)?;
        let info = records.get_mut(name)?;
        if closing {
            result.source.push_str(close);
            offset += close.len();
            info["end"] = json!(offset);
        } else {
            if name != root {
                result.source.push('\n');
                offset += 1
            }
            info["start"] = json!(offset);
            offset += part.source.chars().count();
            result.append(std::mem::take(part));
            stack.push((name, true));
            if let Some(kids) = children.get(name) {
                stack.extend(kids.iter().rev().map(|&child| (child, false)))
            }
        }
    }
    let members = order
        .iter()
        .map(|s| records.remove(s.as_str()))
        .collect::<Option<Vec<_>>>()?;
    Some((
        result,
        json!({"layout":"nested_classes","ownership":"enclosing_annotation_or_verified_sam",
        "span_unit":"unicode_code_points","members":members}),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn lexer_skips_literals_and_comments() {
        let s = r#"/* p.A$B */ "a\"p.A$B" 'x' p.A$B // A$B
          Café_变量"#;
        assert_eq!(
            words(s).into_iter().map(|r| &s[r]).collect::<Vec<_>>(),
            ["p", "A$B", "Café_变量"]
        );
    }
}

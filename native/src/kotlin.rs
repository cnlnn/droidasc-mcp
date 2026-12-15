//! Emit Kotlin only when the metadata matches the DEX implementation.
use anyhow::{Context, Result, bail, ensure};
use radguard::{
    dex::{ClassDef, DexFile, EncodedValue},
    writer::{MemberKind, MemberReference, SourceOutput},
};
use std::{collections::BTreeMap, fmt::Write};
mod properties;
mod strings;
mod switch;
use properties::{Property, descriptor, kotlin_type};

// Reject unfamiliar encodings rather than dropping metadata from the source.
fn number(data: &mut &[u8]) -> Result<usize> {
    let mut n = 0u32;
    for shift in (0..32).step_by(7) {
        let (&b, rest) = data.split_first().context("short Kotlin metadata")?;
        *data = rest;
        ensure!(shift != 28 || b < 16, "metadata index overflow");
        n |= u32::from(b & 127) << shift;
        if b < 128 {
            return Ok(n as usize);
        }
    }
    bail!("invalid metadata index")
}
fn tag(data: &mut &[u8], expected: usize) -> Result<()> {
    ensure!(
        number(data)? == expected,
        "unsupported Kotlin metadata shape"
    );
    Ok(())
}
fn block<'a>(data: &mut &'a [u8]) -> Result<&'a [u8]> {
    let len = number(data)?;
    let (body, rest) = data
        .split_at_checked(len)
        .context("truncated metadata block")?;
    *data = rest;
    Ok(body)
}

fn ident(name: &str) -> Result<&str> {
    ensure!(name.starts_with(|c:char| c.is_ascii_alphabetic() || c=='_')
        && name.bytes().all(|b| b.is_ascii_alphanumeric() || b==b'_')
        && !name.bytes().all(|b| b==b'_')
        && !"as break class continue do else false for fun if in interface is null object package return super this throw true try typealias typeof val var when while".split_whitespace().any(|w| w==name),
        "unsupported Kotlin identifier");
    Ok(name)
}
type Parameters<'a> = Vec<(&'a str, char)>;
struct Signatures<'a> {
    methods: BTreeMap<(&'a str, String), (Parameters<'a>, char)>,
    properties: Vec<Property<'a>>,
    constructor: String,
}

fn signatures<'a>(mut bytes: &[u8], names: &[&'a str], owner: &str) -> Result<Signatures<'a>> {
    let mut records = block(&mut bytes)?;
    let mut table = Vec::new();
    while !records.is_empty() {
        tag(&mut records, 10)?;
        let mut record = block(&mut records)?;
        let count = if record.first() == Some(&8) {
            record = &record[1..];
            number(&mut record)?
        } else {
            1
        };
        ensure!(
            count > 0 && count <= names.len() - table.len(),
            "invalid Kotlin name range"
        );
        let entry = match record {
            [24, 2] => 'L', // DESC_TO_CLASS_ID
            [16, 0] => 'A', // kotlin.Any
            [16, 8] => 'I',
            [16, 11] => 'Z',
            [16, 14] => 'S', // non-null kotlin.String (not JVM short)
            [] => 'N',
            _ => bail!("unsupported Kotlin name record"),
        };
        table.resize(table.len() + count, entry);
    }
    ensure!(table.len() == names.len(), "Kotlin string table mismatch");
    let symbol = |d: &mut &[u8], kind: char| -> Result<&'a str> {
        let index = number(d)?;
        ensure!(table.get(index) == Some(&kind), "Kotlin name kind mismatch");
        Ok(names[index])
    };
    let ty = |d: &mut &[u8]| -> Result<char> {
        let mut t = block(d)?;
        // Type.nullable is erased by the JVM descriptor. Preserve it from
        // metadata for the property, primary parameter and function result.
        let nullable = t.starts_with(&[24, 1]);
        if nullable {
            t = &t[2..];
        }
        tag(&mut t, 48)?;
        let c = *table.get(number(&mut t)?).context("invalid Kotlin type")?;
        ensure!(
            t.is_empty() && matches!(c, 'I' | 'Z' | 'S') && (!nullable || c == 'S'),
            "expected Kotlin Int, Boolean, String or String?"
        );
        Ok(if nullable { '?' } else { c })
    };
    tag(&mut bytes, 24)?;
    ensure!(
        symbol(&mut bytes, 'L')? == owner,
        "Kotlin class name mismatch"
    );
    tag(&mut bytes, 50)?;
    let mut parent = block(&mut bytes)?;
    tag(&mut parent, 48)?;
    symbol(&mut parent, 'A')?;
    ensure!(parent.is_empty(), "unsupported Kotlin parent");
    tag(&mut bytes, 66)?;
    let mut init = block(&mut bytes)?;
    let parameter = |d: &mut &[u8]| -> Result<(&'a str, char)> {
        let mut p = block(d)?;
        tag(&mut p, 16)?;
        let name = ident(symbol(&mut p, 'N')?)?;
        tag(&mut p, 26)?;
        let kind = ty(&mut p)?;
        ensure!(p.is_empty(), "unsupported Kotlin parameter");
        Ok((name, kind))
    };
    let mut constructor = "(".to_owned();
    let mut primary = Vec::new();
    while init.first() == Some(&18) {
        init = &init[1..];
        let (name, kind) = parameter(&mut init)?;
        primary.push((name, kind));
        constructor.push_str(descriptor(kind));
    }
    constructor.push_str(")V");
    tag(&mut init, 802)?;
    let mut jvm = block(&mut init)?;
    if jvm.first() == Some(&8) {
        jvm = &jvm[1..];
        ensure!(
            symbol(&mut jvm, 'N')? == "<init>",
            "invalid Kotlin constructor name"
        );
    }
    tag(&mut jvm, 16)?;
    ensure!(
        symbol(&mut jvm, 'N')? == constructor && init.is_empty() && jvm.is_empty(),
        "unsupported Kotlin constructor"
    );
    let mut methods = BTreeMap::new();
    while bytes.first() == Some(&74) {
        tag(&mut bytes, 74)?;
        let mut f = block(&mut bytes)?;
        tag(&mut f, 16)?;
        let name = ident(symbol(&mut f, 'N')?)?;
        tag(&mut f, 26)?;
        let ret = ty(&mut f)?;
        let mut params = Vec::new();
        let mut desc = "(".to_owned();
        while !f.is_empty() {
            tag(&mut f, 50)?;
            let (n, t) = parameter(&mut f)?;
            ensure!(
                matches!(t, 'I' | 'Z' | '?') && !params.iter().any(|&(other, _)| other == n),
                "unsupported Kotlin parameter"
            );
            params.push((n, t));
            desc.push_str(descriptor(t));
        }
        desc.push(')');
        desc.push_str(descriptor(ret));
        ensure!(
            methods.insert((name, desc), (params, ret)).is_none(),
            "duplicate Kotlin signature"
        );
    }
    let mut declarations = BTreeMap::new();
    while !bytes.is_empty() {
        tag(&mut bytes, 82)?;
        let mut p = block(&mut bytes)?;
        tag(&mut p, 16)?;
        let name = ident(symbol(&mut p, 'N')?)?;
        tag(&mut p, 26)?;
        let kind = ty(&mut p)?;
        let property = Property::parse(name, kind, p, |d| symbol(d, 'N'))?;
        ensure!(
            declarations.insert(name, property).is_none(),
            "duplicate Kotlin property"
        );
    }
    let mut properties = Vec::new();
    for (name, kind) in primary {
        let p = declarations
            .remove(name)
            .context("missing Kotlin primary property")?;
        ensure!(p.kind == kind, "primary property type mismatch");
        properties.push(p);
    }
    ensure!(declarations.is_empty(), "non-constructor Kotlin property");
    Ok(Signatures {
        methods,
        properties,
        constructor,
    })
}

fn metadata<'a>(dex: &'a DexFile<'_>, class: &ClassDef, owner: &str) -> Result<Signatures<'a>> {
    let annotations = dex.class_annotations(class)?;
    let [meta] = annotations.as_slice() else {
        bail!("expected sole Kotlin metadata annotation")
    };
    ensure!(
        dex.type_descriptor(meta.type_idx)? == "Lkotlin/Metadata;",
        "missing Kotlin metadata"
    );
    let mut fields = BTreeMap::new();
    for item in &meta.elements {
        let name = dex.string(item.name_idx)?;
        ensure!(
            matches!(name, "d1" | "d2" | "k" | "mv" | "xi" | "bv")
                && fields.insert(name, &item.value).is_none(),
            "unsupported Kotlin metadata annotation"
        );
    }
    ensure!(
        matches!(fields.get("k"), Some(EncodedValue::Int(1))),
        "expected Kotlin class metadata"
    );
    let array = |key: &str| -> Result<Vec<&'a str>> {
        let Some(EncodedValue::Array(a)) = fields.get(key) else {
            bail!("missing Kotlin {key}")
        };
        a.iter()
            .map(|v| match v {
                EncodedValue::String(i) => Ok(dex.string(*i)?),
                _ => bail!("invalid Kotlin metadata strings"),
            })
            .collect()
    };
    let fragments = array("d1")?;
    let [raw] = fragments.as_slice() else {
        bail!("expected single-fragment Kotlin metadata");
    };
    let bytes = raw
        .strip_prefix('\0')
        .context("unsupported Kotlin metadata encoding")?
        .chars()
        .map(|c| u8::try_from(c as u32))
        .collect::<Result<Vec<_>, _>>()?;
    signatures(&bytes, &array("d2")?, owner)
}

fn expression(words: &[u16], regs: u16, params: &[(&str, char)], ret: &str) -> Result<String> {
    let base = usize::from(regs)
        .checked_sub(params.len())
        .context("invalid parameter registers")?;
    let param = |r: u16, t: &str| -> Result<&str> {
        let &(name, kind) = usize::from(r)
            .checked_sub(base)
            .and_then(|i| params.get(i))
            .context("unknown Kotlin operand")?;
        ensure!(kind.to_string() == t, "Kotlin operand type mismatch");
        Ok(name)
    };
    if matches!(words.first().map(|op| op & 255), Some(0x2b | 0x2c)) {
        return switch::render(words, regs, &param, ret);
    }
    let (&last, body) = words.split_last().context("empty Kotlin body")?;
    let dest = last >> 8;
    ensure!(last & 255 == 15 && dest < regs, "expected primitive return");
    // A branch chain is accepted only when every fall-through arm is one
    // complete expression followed by a return or a goto to the final return.
    let mut tail = body;
    let mut result = String::new();
    while let [test, delta, ..] = tail {
        let op = test & 255;
        if !(0x32..=0x3d).contains(&op) {
            break;
        }
        let target = usize::try_from(*delta as i16).context("backward Kotlin branch")?;
        ensure!(
            target >= 3 && target <= tail.len(),
            "invalid Kotlin branch target"
        );
        let (fallthrough, rest) = tail.split_at(target);
        let (&exit, arm) = fallthrough[2..]
            .split_last()
            .context("empty Kotlin branch")?;
        let output = match exit & 255 {
            0x28 => {
                let jump = (exit as i16) >> 8;
                ensure!(
                    usize::try_from(jump).ok() == Some(rest.len() + 1),
                    "Kotlin goto misses return"
                );
                dest
            }
            0x0f if exit >> 8 < regs => exit >> 8,
            _ => bail!("expected Kotlin branch terminator"),
        };
        let a = test >> 8;
        let value = operand(arm, output, &param, ret)?;
        if matches!(op, 0x38 | 0x39)
            && let Ok(flag) = param(a, "Z")
        {
            let negation = if op == 0x38 { "" } else { "!" };
            write!(result, "if ({negation}{flag}) {value} else ")?;
            tail = rest;
            continue;
        }
        let (left, right) = if op < 0x38 {
            (param(a & 15, "I")?, param(a >> 4, "I")?)
        } else {
            (param(a, "I")?, "0")
        };
        // The DEX jump selects the else arm, so negate the comparison.
        let operator = ["!=", "==", ">=", "<", "<=", ">"][usize::from((op - 0x32) % 6)];
        write!(result, "if ({left} {operator} {right}) {value} else ")?;
        tail = rest;
    }
    result.push_str(&operand(tail, dest, &param, ret)?);
    Ok(result)
}

fn operand<'a>(
    body: &[u16],
    dest: u16,
    param: &impl Fn(u16, &str) -> Result<&'a str>,
    ret: &str,
) -> Result<String> {
    let Some(&first) = body.first() else {
        return Ok(param(dest, ret)?.into());
    };
    let a = first >> 8;
    let op = first & 255;
    ensure!(
        dest == if matches!(op, 0x01 | 0x12 | 0x7b | 0x7c | 0xb0..=0xba | 0xd0..=0xd7) {
            a & 15
        } else {
            a
        },
        "unused Kotlin result"
    );
    let value = match (op, body) {
        (0x01, [_]) => return Ok(param(a >> 4, ret)?.into()),
        (18, [_]) => (first as i16 >> 12) as i32,
        (19, [_, x]) => *x as i16 as i32,
        (20, [_, lo, hi]) => i32::from(*lo) | (i32::from(*hi) << 16),
        (21, [_, hi]) => i32::from(*hi) << 16,
        (0x7b | 0x7c, [_]) if ret == "I" => {
            let x = param(a >> 4, "I")?;
            return Ok(if op == 0x7b {
                format!("-{x}")
            } else {
                format!("{x}.inv()")
            });
        }
        (0x90..=0x9a | 0xb0..=0xba | 0xd0..=0xe2, _) => {
            // The four DEX integer formats share the same operation order.
            let (index, left, right, literal) = match (op, body) {
                (0x90..=0x9a, [_, v]) => (op - 0x90, v & 255, v >> 8, None),
                (0xb0..=0xba, [_]) => (op - 0xb0, a & 15, a >> 4, None),
                (0xd0..=0xd7, [_, v]) => (op - 0xd0, a >> 4, 0, Some(*v as i16)),
                (0xd8..=0xe2, [_, v]) => (op - 0xd8, v & 255, 0, Some((*v as i16) >> 8)),
                _ => bail!("invalid integer operation length"),
            };
            let operator = [
                "+", "-", "*", "/", "%", "and", "or", "xor", "shl", "shr", "ushr",
            ][usize::from(index)];
            ensure!(
                ret == "I" || (ret == "Z" && matches!(index, 5..=7)),
                "invalid Kotlin operator type"
            );
            let x = param(left, ret)?;
            let Some(k) = literal else {
                return Ok(format!("{x} {operator} {}", param(right, ret)?));
            };
            if ret == "Z" {
                ensure!(matches!(k, 0 | 1), "invalid boolean literal");
                return Ok(format!("{x} {operator} {}", k == 1));
            }
            // rsub-int reverses the usual source and literal.
            return Ok(if index == 1 {
                format!("{k} - {x}")
            } else {
                format!("{x} {operator} {k}")
            });
        }
        _ => bail!("unsupported Kotlin instruction sequence"),
    };
    Ok(match (ret, value) {
        ("I", i32::MIN) => "(-2147483647 - 1)".into(),
        ("I", _) => value.to_string(),
        ("Z", 0) => "false".into(),
        ("Z", 1) => "true".into(),
        _ => bail!("invalid Kotlin constant"),
    })
}

pub fn render(dex: &DexFile<'_>, class: &ClassDef) -> Result<SourceOutput> {
    let owner = dex.class_descriptor(class)?;
    ensure!(
        class.access_flags == 0x11
            && dex.class_superclass(class)? == Some("Ljava/lang/Object;")
            && class.interfaces.is_empty()
            && class.static_fields.is_empty()
            && dex.field_annotations(class)?.is_empty()
            && class.direct_methods.len() == 1
            && dex.method_annotations(class)?.is_empty(),
        "Kotlin recovery requires a plain final class without static fields or member annotations"
    );
    let Signatures {
        mut methods,
        mut properties,
        constructor,
    } = metadata(dex, class, owner)?;
    properties::bind(dex, class, owner, &constructor, &mut properties)?;
    let mut accessors = properties::accessors(&properties)?;
    let mut out = SourceOutput::default();
    let path = owner
        .strip_prefix('L')
        .and_then(|s| s.strip_suffix(';'))
        .context("invalid class descriptor")?;
    let mut parts = path.split('/');
    let name = ident(parts.next_back().context("missing class name")?)?;
    let pkg = parts.map(ident).collect::<Result<Vec<_>>>()?;
    if !pkg.is_empty() {
        writeln!(out.source, "package {}\n", pkg.join("."))?;
    }
    write!(out.source, "class {name}")?;
    properties::write(&mut out, owner, &properties)?;
    out.source.push_str(" {\n");
    for method in &class.virtual_methods {
        let m = dex.method(method.method_idx)?;
        let body = dex.code(method)?.context("missing Kotlin code")?;
        ensure!(
            method.access_flags == 0x11
                && m.class == owner
                && body.tries.is_empty()
                && body.handlers.is_empty()
                && body.registers_size >= body.ins_size,
            "unsupported Kotlin method"
        );
        if let Some((property, setter)) =
            accessors.remove(&(m.name.to_owned(), m.descriptor.to_owned()))
        {
            property.verify_accessor(dex, &body, setter)?;
            continue;
        }
        let (params, ret) = methods
            .remove(&(m.name, m.descriptor.into()))
            .context("DEX/Kotlin signature mismatch")?;
        ensure!(
            usize::from(body.ins_size) == params.len() + 1,
            "invalid Kotlin parameter registers"
        );
        let words = body.instruction_units().collect::<Vec<_>>();
        let expr = if matches!(words.first().map(|w| w & 255), Some(0x52 | 0x54 | 0x55)) {
            properties::read(
                &properties,
                &words,
                body.registers_size - body.ins_size,
                &params,
                ret,
            )?
        } else if matches!(ret, 'S' | '?') {
            strings::render(dex, &words, body.registers_size, &params, ret == '?')?
        } else {
            ensure!(
                matches!(m.return_type, "I" | "Z"),
                "unsupported Kotlin return type"
            );
            expression(&words, body.registers_size, &params, m.return_type)?
        };
        out.source.push_str("    fun ");
        let start = out.source.len();
        out.source.push_str(m.name);
        out.member_references.push(MemberReference {
            start,
            end: out.source.len(),
            kind: MemberKind::Method,
            class: owner.into(),
            name: m.name.into(),
            descriptor: m.descriptor.into(),
            declaration: true,
            synthetic: false,
        });
        let args = params
            .iter()
            .map(|(n, t)| format!("{n}: {}", kotlin_type(*t)))
            .collect::<Vec<_>>()
            .join(", ");
        writeln!(out.source, "({args}): {} = {expr}", kotlin_type(ret))?;
    }
    ensure!(
        methods.is_empty() && accessors.is_empty(),
        "unmatched Kotlin declarations"
    );
    out.source.push_str("}\n");
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn integer_formats_and_boolean_edges() {
        let p = [("x", 'I'), ("y", 'I')];
        let expr = |code: &[u16]| expression(code, 4, &p, "I").unwrap();
        assert_eq!(expr(&[0x009a, 0x0302, 0x000f]), "x ushr y");
        assert_eq!(expr(&[0x32b7, 0x020f]), "x xor y");
        assert_eq!(expr(&[0x20d1, 500, 0x000f]), "500 - x");
        assert_eq!(expr(&[0xd9, 0xfb02, 0x000f]), "-5 - x");
        assert_eq!(
            expression(
                &[0x0238, 4, 0x1012, 0x000f, 0x0012, 0x000f],
                3,
                &[("ok", 'Z')],
                "I"
            )
            .unwrap(),
            "if (ok) 1 else 0"
        );
        assert!(expression(&[0x0090, 0x0302, 0x000f], 4, &p, "Z").is_err());
    }
    #[test]
    fn ordered_branches_validate_both_edges() {
        let params = [("x", 'I'), ("y", 'I')];
        let render = |words: &[u16]| expression(words, 4, &params, "I");
        let compare = [
            0x3235, 4, 0xf012, 0x0628, 0x3237, 4, 0x1012, 0x0228, 0x0012, 0x000f,
        ];
        assert_eq!(
            render(&compare).unwrap(),
            "if (x < y) -1 else if (x > y) 1 else 0"
        );
        assert_eq!(
            render(&[0x023b, 3, 0x020f, 0x030f]).unwrap(),
            "if (x < 0) x else y"
        );
        assert_eq!(
            render(&[0x3234, 4, 0x2001, 0x0228, 0x3001, 0x000f]).unwrap(),
            "if (x >= y) x else y"
        );
        for (at, bad) in [
            (1, 0),
            (1, 3),
            (1, 5),
            (1, 99),
            (1, 0xffff),
            (3, 0x0528),
            (3, 0xff28),
            (5, 5),
            (6, 0x1112),
            (7, 0x0128),
            (8, 0x0112),
            (9, 0x040f),
        ] {
            let mut words = compare;
            words[at] = bad;
            assert!(render(&words).is_err(), "accepted {words:?}");
        }
        assert!(expression(&compare, 4, &[("x", 'I'), ("flag", 'Z')], "I").is_err());
    }
    #[test]
    fn match_metadata_to_owner_and_signature() {
        // Kotlin class C { fun foo(): Int = 1 }, encoded JVM metadata body.
        let bytes = [
            16, 10, 2, 24, 2, 10, 2, 16, 0, 10, 2, 8, 3, 10, 2, 16, 8, 24, 0, 50, 2, 48, 1, 66, 7,
            162, 6, 4, 8, 2, 16, 3, 74, 6, 16, 4, 26, 2, 48, 5,
        ];
        let names = ["LC;", "", "<init>", "()V", "foo", ""];
        let methods = signatures(&bytes, &names, "LC;").unwrap();
        assert!(methods.methods.contains_key(&("foo", "()I".into())));
        assert!(signatures(&bytes, &names, "LD;").is_err());
        assert!(signatures(&bytes[..bytes.len() - 1], &names, "LC;").is_err());
        assert!(signatures(&bytes, &names[..4], "LC;").is_err());
    }

    #[test]
    fn complete_bodies_only() {
        let params = vec![("x", 'I')];
        assert_eq!(
            expression(&[0xd8, 0xff02, 15], 3, &params, "I").unwrap(),
            "x + -1"
        );
        assert!(expression(&[0xd8, 0xff02, 15], 3, &params, "Z").is_err());
        assert!(expression(&[0x2012, 15], 3, &params, "Z").is_err());
        assert!(expression(&[0x0012, 0x1012, 15], 3, &params, "I").is_err());
        assert!(expression(&[0x010f], 3, &params, "I").is_err());
    }
}

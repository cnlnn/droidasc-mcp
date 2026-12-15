//! Primary properties are recovered only if constructor stores, field flags,
//! JVM signatures and complete default accessors corroborate the metadata.
use super::{block, number, tag};
use anyhow::{Context, Result, bail, ensure};
use radguard::{
    dex::{ClassDef, CodeItem, DexFile},
    writer::{MemberKind, MemberReference, SourceOutput},
};
use std::{collections::BTreeMap, fmt::Write};

const STRING: &str = "Ljava/lang/String;";
pub(super) fn descriptor(kind: char) -> &'static str {
    match kind {
        'I' => "I",
        'Z' => "Z",
        'S' | '?' => STRING,
        _ => unreachable!(),
    }
}
pub(super) fn kotlin_type(ty: char) -> &'static str {
    match ty {
        'I' => "kotlin.Int",
        'Z' => "kotlin.Boolean",
        'S' => "kotlin.String",
        '?' => "kotlin.String?",
        _ => unreachable!(),
    }
}

pub(super) struct Property<'a> {
    name: &'a str,
    pub(super) kind: char,
    getter: String,
    setter: Option<String>,
    field: u16,
}

impl<'a> Property<'a> {
    pub(super) fn parse(
        name: &'a str,
        kind: char,
        mut p: &[u8],
        symbol: impl Fn(&mut &[u8]) -> Result<&'a str>,
    ) -> Result<Self> {
        let mutable = p.first() == Some(&88);
        if mutable {
            tag(&mut p, 88)?;
            // Public, final, declaration, var, default getter and setter.
            ensure!(number(&mut p)? == 1798, "unsupported Kotlin property flags");
        }
        tag(&mut p, 802)?;
        let mut ext = block(&mut p)?;
        tag(&mut ext, 10)?;
        ensure!(block(&mut ext)?.is_empty(), "custom backing field");
        let is_prefix = name.starts_with("is")
            && name
                .as_bytes()
                .get(2)
                .is_some_and(|c| !c.is_ascii_lowercase());
        let suffix = if is_prefix {
            name[2..].into()
        } else {
            format!("{}{}", &name[..1].to_ascii_uppercase(), &name[1..])
        };
        let getter = if is_prefix {
            name.to_owned()
        } else {
            format!("get{suffix}")
        };
        let setter = mutable.then(|| format!("set{suffix}"));
        let mut verify = |id, expected: &str, desc: String| -> Result<()> {
            tag(&mut ext, id)?;
            let mut sig = block(&mut ext)?;
            tag(&mut sig, 8)?;
            ensure!(symbol(&mut sig)? == expected, "custom Kotlin accessor name");
            tag(&mut sig, 16)?;
            ensure!(
                symbol(&mut sig)? == desc && sig.is_empty(),
                "unexpected Kotlin accessor signature"
            );
            Ok(())
        };
        let ty = descriptor(kind);
        verify(26, &getter, format!("(){ty}"))?;
        if let Some(set) = &setter {
            verify(34, set, format!("({ty})V"))?;
        }
        ensure!(
            p.is_empty() && ext.is_empty(),
            "unsupported Kotlin accessor metadata"
        );
        Ok(Self {
            name,
            kind,
            getter,
            setter,
            field: 0,
        })
    }
    fn get_opcode(&self) -> u16 {
        match self.kind {
            'I' => 0x52,
            'Z' => 0x55,
            'S' | '?' => 0x54,
            _ => unreachable!(),
        }
    }
    fn store(&self, receiver: u16, arg: u16) -> [u16; 2] {
        [
            (self.get_opcode() + 7) | (arg << 8) | (receiver << 12),
            self.field,
        ]
    }
    pub(super) fn verify_accessor(
        &self,
        dex: &DexFile<'_>,
        code: &CodeItem<'_>,
        setter: bool,
    ) -> Result<()> {
        let raw = code.instruction_units().collect::<Vec<_>>();
        let mut words = raw.as_slice();
        if setter {
            let receiver = u16::from(self.kind == 'S');
            ensure!(
                code.ins_size == 2 && code.registers_size == 2 + receiver,
                "invalid setter frame"
            );
            if self.kind == 'S' {
                ensure!(code.outs_size >= 2, "invalid setter call frame");
                null_check(dex, &mut words, 2, "<set-?>")?;
            }
            ensure!(
                words.len() == 3
                    && words[..2] == self.store(receiver, receiver + 1)
                    && words[2] == 14,
                "non-default Kotlin setter"
            );
        } else {
            let ret = if descriptor(self.kind) == STRING {
                17
            } else {
                15
            };
            ensure!(
                code.ins_size == 1
                    && code.registers_size == 2
                    && words == [self.get_opcode() | 0x1000, self.field, ret],
                "non-default Kotlin getter"
            );
        }
        Ok(())
    }
}

fn null_check(dex: &DexFile<'_>, words: &mut &[u16], arg: u16, name: &str) -> Result<()> {
    let [0x1a, text, 0x2071, index, args, rest @ ..] = *words else {
        bail!("missing Kotlin String null check")
    };
    let m = dex.method(u32::from(*index))?;
    ensure!(
        *args == arg
            && dex.string(u32::from(*text))? == name
            && m.class == "Lkotlin/jvm/internal/Intrinsics;"
            && m.name == "checkNotNullParameter"
            && m.descriptor == "(Ljava/lang/Object;Ljava/lang/String;)V",
        "unexpected Kotlin String check"
    );
    *words = rest;
    Ok(())
}

pub(super) fn bind(
    dex: &DexFile<'_>,
    class: &ClassDef,
    owner: &str,
    constructor: &str,
    props: &mut [Property<'_>],
) -> Result<()> {
    let init = &class.direct_methods[0];
    let ctor = dex.method(init.method_idx)?;
    let code = dex.code(init)?.context("missing Kotlin constructor")?;
    let receiver = u16::from(props.iter().any(|p| p.kind == 'S'));
    // DEX 22c instance writes encode both registers in four bits.
    ensure!(
        init.access_flags == 0x10001
            && ctor.class == owner
            && ctor.name == "<init>"
            && ctor.descriptor == constructor
            && usize::from(code.ins_size) == props.len() + 1
            && code.registers_size <= 16
            && code.registers_size.checked_sub(code.ins_size) == Some(receiver)
            && code.outs_size > receiver
            && code.tries.is_empty()
            && code.handlers.is_empty(),
        "unsupported Kotlin constructor"
    );
    ensure!(
        class.instance_fields.len() == props.len(),
        "missing or extra Kotlin fields"
    );
    let mut fields = BTreeMap::new();
    for f in &class.instance_fields {
        let field = dex.field(f.field_idx)?;
        ensure!(
            field.class == owner && fields.insert(field.name, (f, field.ty)).is_none(),
            "duplicate or foreign Kotlin field"
        );
    }
    let raw = code.instruction_units().collect::<Vec<_>>();
    let mut words = raw.as_slice();
    for (i, p) in props.iter_mut().enumerate() {
        let (field, ty) = fields.remove(p.name).context("missing Kotlin field")?;
        ensure!(
            ty == descriptor(p.kind)
                && field.access_flags == if p.setter.is_some() { 2 } else { 0x12 },
            "Kotlin field type or mutability mismatch"
        );
        p.field = u16::try_from(field.field_idx)?;
        if p.kind == 'S' {
            null_check(dex, &mut words, receiver + 1 + i as u16, p.name)?;
        }
    }
    let [0x1070, index, arg, rest @ ..] = words else {
        bail!("unsupported Kotlin initialization")
    };
    let parent = dex.method(u32::from(*index))?;
    ensure!(
        *arg == receiver
            && parent.class == "Ljava/lang/Object;"
            && parent.name == "<init>"
            && parent.descriptor == "()V",
        "unexpected Kotlin superclass call"
    );
    words = rest;
    for (i, p) in props.iter().enumerate() {
        words = words
            .strip_prefix(&p.store(receiver, receiver + 1 + i as u16))
            .context("unexpected Kotlin primary property assignment")?;
    }
    ensure!(words == [14], "additional Kotlin initialization");
    Ok(())
}

type Accessors<'a> = BTreeMap<(String, String), (&'a Property<'a>, bool)>;
pub(super) fn accessors<'a>(props: &'a [Property<'a>]) -> Result<Accessors<'a>> {
    let mut map = BTreeMap::new();
    for p in props {
        let ty = descriptor(p.kind);
        ensure!(
            map.insert((p.getter.clone(), format!("(){ty}")), (p, false))
                .is_none(),
            "duplicate Kotlin getter"
        );
        if let Some(set) = &p.setter {
            ensure!(
                map.insert((set.clone(), format!("({ty})V")), (p, true))
                    .is_none(),
                "duplicate Kotlin setter"
            );
        }
    }
    Ok(map)
}

pub(super) fn write(out: &mut SourceOutput, owner: &str, props: &[Property<'_>]) -> Result<()> {
    for (i, p) in props.iter().enumerate() {
        out.source.push_str(if i == 0 { "(" } else { ", " });
        out.source
            .push_str(if p.setter.is_some() { "var " } else { "val " });
        let start = out.source.len();
        out.source.push_str(p.name);
        let ty = descriptor(p.kind);
        out.member_references.push(MemberReference {
            start,
            end: out.source.len(),
            kind: MemberKind::Field,
            class: owner.into(),
            name: p.name.into(),
            descriptor: ty.into(),
            declaration: true,
            synthetic: false,
        });
        write!(out.source, ": {}", kotlin_type(p.kind))?;
    }
    if !props.is_empty() {
        out.source.push(')');
    }
    Ok(())
}

// Keep field evaluation order and multiplicity: no discarded, duplicated or
// reordered reads, even if a field is mutable or shadows a parameter.
pub(super) fn read(
    props: &[Property<'_>],
    mut words: &[u16],
    receiver: u16,
    params: &[(&str, char)],
    ret: char,
) -> Result<String> {
    let mut reads = Vec::new();
    while let [op, index, rest @ ..] = words {
        if !matches!(op & 255, 0x52 | 0x54 | 0x55) {
            break;
        }
        let prop = props
            .iter()
            .find(|p| p.field == *index)
            .context("unknown Kotlin field")?;
        let dest = (op >> 8) & 15;
        ensure!(
            op & 255 == prop.get_opcode()
                && op >> 12 == receiver
                && dest < receiver
                && reads.len() < 2,
            "invalid Kotlin field read"
        );
        reads.push((dest, prop));
        words = rest;
    }
    let (&last, body) = words.split_last().context("missing Kotlin field return")?;
    let dest = last >> 8;
    ensure!(
        last & 255 == if descriptor(ret) == STRING { 17 } else { 15 },
        "wrong Kotlin return opcode"
    );
    if let [(reg, p)] = reads.as_slice()
        && body.is_empty()
    {
        ensure!(
            dest == *reg && (p.kind == ret || (p.kind == 'S' && ret == '?')),
            "incorrect Kotlin property return"
        );
        return Ok(format!("this.{}", p.name));
    }
    ensure!(
        ret == 'I' && dest < receiver,
        "invalid Kotlin field expression result"
    );
    let (operator, left, right) = match body {
        [op] if matches!(op & 255, 0xb0..=0xb2) && ((op >> 8) & 15) == dest => {
            (op & 15, dest, op >> 12)
        }
        [op, args] if matches!(op & 255, 0x90..=0x92) && op >> 8 == dest => {
            (op & 15, args & 255, args >> 8)
        }
        _ => bail!("unsupported Kotlin property expression"),
    };
    let mut remaining = reads.iter().peekable();
    let mut resolve = |reg: u16| -> Result<String> {
        if reg > receiver {
            let (name, kind) = params
                .get(usize::from(reg - receiver - 1))
                .context("unknown Kotlin parameter")?;
            ensure!(*kind == 'I', "expected Int parameter");
            return Ok((*name).into());
        }
        let (expected, p) = remaining.next().context("missing Kotlin field read")?;
        ensure!(
            reg == *expected
                && p.kind == 'I'
                && remaining.peek().is_none_or(|(other, _)| *other != reg),
            "invalid Kotlin field operand"
        );
        Ok(format!("this.{}", p.name))
    };
    let op = ["+", "-", "*"][usize::from(operator)];
    let expr = format!("{} {op} {}", resolve(left)?, resolve(right)?);
    ensure!(remaining.next().is_none(), "unused Kotlin field read");
    Ok(expr)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mutable_is_property_requires_both_default_accessors() {
        let flags = [
            88, 134, 14, 162, 6, 14, 10, 0, 26, 4, 8, 0, 16, 1, 34, 4, 8, 2, 16, 3,
        ];
        let names = ["isReady", "()Z", "setReady", "(Z)V"];
        let parse = |p: &[u8]| {
            Property::parse("isReady", 'Z', p, |d| {
                names.get(number(d)?).copied().context("name")
            })
        };
        let p = parse(&flags).unwrap();
        assert_eq!(p.getter, "isReady");
        assert_eq!(p.setter.as_deref(), Some("setReady"));
        assert!(parse(&flags[3..]).is_err());
        for (at, value) in [(1, 135), (11, 2), (13, 3), (17, 0), (19, 1)] {
            let mut bad = flags;
            bad[at] = value;
            assert!(parse(&bad).is_err());
        }
    }

    #[test]
    fn nullable_string_must_not_be_narrowed_by_descriptor_erasure() {
        let p = Property {
            name: "text",
            kind: '?',
            getter: "getText".into(),
            setter: None,
            field: 4,
        };
        let read_as = |ret| read(std::slice::from_ref(&p), &[0x1054, 4, 17], 1, &[], ret);
        assert_eq!(descriptor('?'), descriptor('S'));
        assert_eq!(read_as('?').unwrap(), "this.text");
        assert!(read_as('S').is_err());
    }

    #[test]
    fn reject_field_read_aliasing_or_reordering() {
        let p = Property {
            name: "count",
            kind: 'I',
            getter: "getCount".into(),
            setter: Some("setCount".into()),
            field: 7,
        };
        let render =
            |words: &[u16]| read(std::slice::from_ref(&p), words, 2, &[("count", 'I')], 'I');
        assert_eq!(
            render(&[0x2052, 7, 0x30b0, 15]).unwrap(),
            "this.count + count"
        );
        assert!(render(&[0x1052, 7, 15]).is_err());
        assert!(render(&[0x2052, 8, 15]).is_err());
        assert!(render(&[0x2055, 7, 15]).is_err());
        assert!(render(&[0x2052, 7, 0x2052, 7, 0xb0, 15]).is_err());
        assert!(render(&[0x2052, 7, 0x2152, 7, 0x01b0, 0x10f]).is_err());
    }
}

//! Recognize the straight-line enum scaffolding emitted by javac and D8.
//! On any unaccounted-for instruction keep the complete lowered class.
use crate::dex::{
    ClassDef, DexFile, EncodedMethod,
    instruction::{DecodedInstruction, Operands},
};
use crate::types::java_identifier;
use crate::writer::{
    MemberKind, MemberReference, SourceOutput, escape_java_string, format_java_char,
};
use std::collections::{HashMap, HashSet};

pub(super) struct Plan {
    constants: Vec<EnumValue>,
    copy_field: Option<String>,
    kotlin_entries: bool,
    pub hidden_fields: HashSet<u32>,
    pub hidden_methods: HashSet<u32>,
}

struct EnumValue {
    name: String,
    arguments: Vec<String>,
    // R8 may remove the field entirely or rename it independently of name().
    field: Option<String>,
}

fn indexed(i: &DecodedInstruction, op: u16) -> Option<(u16, u32)> {
    match i.operands {
        Operands::RegisterIndex { a, index } if i.opcode == op => Some((a, index)),
        _ => None,
    }
}

fn reg(i: &DecodedInstruction, op: u16) -> Option<u16> {
    match i.operands {
        Operands::Register(r) if i.opcode == op => Some(r),
        _ => None,
    }
}

fn body(dex: &DexFile<'_>, m: &EncodedMethod) -> Option<Vec<DecodedInstruction>> {
    let code = dex.code(m).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    code.decode().ok()
}

#[derive(Clone, Copy)]
enum Literal<'a> {
    Int(i64),
    Text(&'a str),
    Constant(usize),
}

fn load_literal<'a>(dex: &'a DexFile<'_>, op: &DecodedInstruction) -> Option<(u16, Literal<'a>)> {
    match op.operands {
        Operands::RegisterLiteral { a, value } if matches!(op.opcode, 0x12..=0x15) => {
            Some((a, Literal::Int(value)))
        }
        Operands::RegisterIndex { a, index } if matches!(op.opcode, 0x1a | 0x1b) => {
            Some((a, Literal::Text(dex.string(index).ok()?)))
        }
        _ => None,
    }
}
impl Literal<'_> {
    fn render(self, ty: &str) -> Option<String> {
        match (self, ty) {
            (Self::Int(n), "I") => Some(i32::try_from(n).ok()?.to_string()),
            (Self::Int(n), "B") => Some(format!("(byte) {}", i8::try_from(n).ok()?)),
            (Self::Int(n), "S") => Some(format!("(short) {}", i16::try_from(n).ok()?)),
            (Self::Int(n), "C") => Some(format_java_char(u16::try_from(n).ok()?)),
            (Self::Int(n @ (0 | 1)), "Z") => Some((n == 1).to_string()),
            (Self::Text(s), "Ljava/lang/String;") => Some(escape_java_string(s)),
            _ => None,
        }
    }
}

fn constructor(dex: &DexFile<'_>, m: &EncodedMethod, owner: &str) -> Option<Vec<String>> {
    let method = dex.method(m.method_idx).ok()?;
    if !method.descriptor.starts_with("(Ljava/lang/String;I")
        || method.return_type != "V"
        || m.access_flags & 0xf != 2
    {
        return None;
    }
    let args = method
        .parameter_type_indices
        .get(2..)?
        .iter()
        .map(|&id| dex.type_descriptor(id).ok().map(str::to_owned))
        .collect::<Option<Vec<_>>>()?;
    let code = dex.code(m).ok()??;
    if code.ins_size as usize != args.len() + 3 {
        return None;
    }
    let this = code.registers_size.checked_sub(code.ins_size)?;
    let insns = body(dex, m)?;
    let [first, middle @ .., last] = insns.as_slice() else {
        return None;
    };
    let (regs, index) = first.invoke_as(0x70)?;
    let target = dex.method(index).ok()?;
    if regs != [this, this + 1, this + 2]
        || target.class != "Ljava/lang/Enum;"
        || target.name != "<init>"
        || target.descriptor != "(Ljava/lang/String;I)V"
        || last.opcode != 0x0e
    {
        return None;
    }
    // Removing the two implicit parameters is safe only if no later read uses them.
    let mut assigned = HashSet::new();
    for i in middle {
        let Operands::Registers2Index { a, b, index } = i.operands else {
            return None;
        };
        let f = dex.field(index).ok()?;
        let expected = match f.ty {
            "I" => 0x59,
            "Ljava/lang/String;" => 0x5b,
            "Z" => 0x5c,
            "B" => 0x5d,
            "C" => 0x5e,
            "S" => 0x5f,
            _ => return None,
        };
        if expected != i.opcode
            || !assigned.insert(index)
            || b != this
            || f.class != owner
            || args.get(a.checked_sub(this + 3)? as usize)?.as_str() != f.ty
        {
            return None;
        }
    }
    Some(args)
}

// Older D8 emits indexed stores instead of filled-new-array, either inside a
// helper or using the initializer's live object and ordinal registers.
fn indexed_values(
    dex: &DexFile<'_>,
    code: &[DecodedInstruction],
    fields: &[Option<u32>],
    array: &str,
    mut registers: HashMap<u16, Literal<'_>>,
) -> Option<u16> {
    let mut dest = None;
    let mut next = 0;
    for insn in code {
        match insn.operands {
            Operands::RegisterLiteral { a, value }
                if matches!(insn.opcode, 0x12..=0x15) && Some(a) != dest =>
            {
                registers.insert(a, Literal::Int(value));
            }
            Operands::Registers2Index { a, b, index } if insn.opcode == 0x23 && dest.is_none() => {
                let Literal::Int(count) = *registers.get(&b)? else {
                    return None;
                };
                if usize::try_from(count).ok()? != fields.len()
                    || dex.type_descriptor(index).ok()? != array
                {
                    return None;
                }
                registers.remove(&a);
                dest = Some(a);
            }
            Operands::RegisterIndex { a, index }
                if insn.opcode == 0x62
                    && Some(a) != dest
                    && fields.get(next) == Some(&Some(index)) =>
            {
                registers.insert(a, Literal::Constant(next));
            }
            Operands::Registers3 { a, b, c } if insn.opcode == 0x4d && Some(b) == dest => {
                let Literal::Int(n) = *registers.get(&c)? else {
                    return None;
                };
                let Literal::Constant(field) = *registers.get(&a)? else {
                    return None;
                };
                if usize::try_from(n).ok()? != next || field != next || next >= fields.len() {
                    return None;
                }
                next += 1;
            }
            _ => return None,
        }
    }
    if next != fields.len() {
        return None;
    }
    dest
}

// Match the whole helper, including the literal order and the returned array.
fn verify_values(
    dex: &DexFile<'_>,
    method: &EncodedMethod,
    fields: &[Option<u32>],
    array: &str,
) -> Option<()> {
    let code = body(dex, method)?;
    if code.iter().any(|i| i.opcode == 0x23) {
        let (ret, prefix) = code.split_last()?;
        return (reg(ret, 0x11)? == indexed_values(dex, prefix, fields, array, HashMap::new())?)
            .then_some(());
    }
    let (loads, tail) = code.split_at_checked(fields.len())?;
    let [fill, moved, ret] = tail else {
        return None;
    };
    let (regs, index) = fill.invoke_as(0x24)?;
    if dex.type_descriptor(index).ok()? != array
        || regs.len() != fields.len()
        || reg(moved, 0x0c)? != reg(ret, 0x11)?
    {
        return None;
    }
    let mut used = HashSet::new();
    for ((i, &id), r) in loads.iter().zip(fields).zip(regs) {
        if indexed(i, 0x62)? != (r, id?) || !used.insert(r) {
            return None;
        }
    }
    Some(())
}

fn verify_api(
    dex: &DexFile<'_>,
    method: &EncodedMethod,
    owner: &str,
    values: u32,
    lookup: bool,
) -> Option<()> {
    let code = body(dex, method)?;
    let [load, call, moved, cast, ret] = code.as_slice() else {
        return None;
    };
    let (args, index) = call.invoke_as(if lookup { 0x71 } else { 0x6e })?;
    let target = dex.method(index).ok()?;
    let result = reg(moved, 0x0c)?;
    let (cast_reg, ty) = indexed(cast, 0x1f)?;
    if cast_reg != result || reg(ret, 0x11)? != result {
        return None;
    }
    let array = format!("[{owner}");
    if lookup {
        let (class, id) = indexed(load, 0x1c)?;
        let param = dex.code(method).ok()??.registers_size.checked_sub(1)?;
        if dex.type_descriptor(id).ok()? != owner
            || class == param
            || args != [class, param]
            || target.class != "Ljava/lang/Enum;"
            || target.name != "valueOf"
            || target.descriptor != "(Ljava/lang/Class;Ljava/lang/String;)Ljava/lang/Enum;"
            || dex.type_descriptor(ty).ok()? != owner
        {
            return None;
        }
    } else {
        let (r, id) = indexed(load, 0x62)?;
        if id != values
            || args != [r]
            || (target.class != array && target.class != "Ljava/lang/Object;")
            || target.name != "clone"
            || target.descriptor != "()Ljava/lang/Object;"
            || dex.type_descriptor(ty).ok()? != array
        {
            return None;
        }
    }
    Some(())
}

const ENTRIES_TYPE: &str = "Lkotlin/enums/EnumEntries;";
const ENTRIES_FACTORY: &str = "Lkotlin/enums/EnumEntriesKt;";
const ENTRIES_PROTO: &str = "([Ljava/lang/Enum;)Lkotlin/enums/EnumEntries;";

impl Plan {
    pub(super) fn recover(dex: &DexFile<'_>, class: &ClassDef) -> Option<Self> {
        if class.access_flags & 0x4610 != 0x4010
            || dex.class_superclass(class).ok()?? != "Ljava/lang/Enum;"
        {
            return None;
        }
        let owner = dex.class_descriptor(class).ok()?;
        let array = format!("[{owner}");
        let mut fields = HashSet::new();
        let mut table = None;
        let mut copy = None;
        let mut entries = None;
        for f in &class.static_fields {
            let field = dex.field(f.field_idx).ok()?;
            if field.class != owner || f.initial_value.is_some() {
                return None;
            }
            if f.access_flags == 0x4019 && field.ty == owner {
                if !fields.insert(f.field_idx) {
                    return None;
                }
            } else if matches!(f.access_flags, 0x101a | 0x1019 | 0x1018)
                && field.ty == array
                && table.is_none()
            {
                table = Some(f.field_idx);
            } else if f.access_flags & !7 == 0x18 && field.ty == array && copy.is_none() {
                copy = Some((f.field_idx, field.name));
            } else if f.access_flags == 0x101a
                && field.name == "$ENTRIES"
                && field.ty == ENTRIES_TYPE
                && entries.is_none()
            {
                entries = Some(f.field_idx);
            } else {
                return None;
            }
        }
        let table = table?;
        if dex
            .field_annotations(class)
            .ok()?
            .keys()
            .any(|id| fields.contains(id) || *id == table)
        {
            return None;
        }
        let mut hidden_methods = HashSet::new();
        let mut init = None;
        let mut helper = None;
        let mut ctor = None;
        let mut api = [false; 2];
        for m in class.methods() {
            let r = dex.method(m.method_idx).ok()?;
            if r.class != owner {
                return None;
            }
            match r.name {
                "<init>" => {
                    if ctor.is_some() {
                        return None;
                    }
                    ctor = Some((m.method_idx, constructor(dex, m, owner)?));
                    continue;
                }
                "<clinit>"
                    if init.is_none() && m.access_flags & 8 != 0 && r.descriptor == "()V" =>
                {
                    init = Some(body(dex, m)?)
                }
                "<clinit>" => return None,
                "$values"
                    if helper.is_none()
                        && m.access_flags & 0x100f == 0x100a
                        && r.descriptor == format!("(){array}") =>
                {
                    helper = Some(m)
                }
                "values"
                    if !api[0]
                        && m.access_flags & 0xf == 9
                        && r.descriptor == format!("(){array}") =>
                {
                    verify_api(dex, m, owner, table, false)?;
                    api[0] = true;
                }
                "valueOf"
                    if !api[1]
                        && m.access_flags & 0xf == 9
                        && r.descriptor == format!("(Ljava/lang/String;){owner}") =>
                {
                    verify_api(dex, m, owner, table, true)?;
                    api[1] = true;
                }
                _ => continue,
            }
            hidden_methods.insert(m.method_idx);
        }
        if api != [true, true] {
            return None;
        }
        let mut names = HashMap::new();
        let init = init?;
        let mut cursor = init.iter();
        let mut registers = HashMap::new();
        let mut constants = Vec::new();
        let mut ids = Vec::new();
        loop {
            let mut probe = cursor.clone();
            while let Some(op) = probe.as_slice().first() {
                if load_literal(dex, op).is_none() {
                    break;
                }
                probe.next();
            }
            if !probe.as_slice().first().is_some_and(|op| op.opcode == 0x22) {
                break;
            }
            while cursor.len() != probe.len() {
                let (r, lit) = load_literal(dex, cursor.next()?)?;
                registers.insert(r, lit);
            }
            let (object, ty) = indexed(cursor.next()?, 0x22)?;
            if dex.type_descriptor(ty).ok()? != owner {
                return None;
            }
            registers.remove(&object);
            let (args, method) = loop {
                let i = cursor.next()?;
                let Some((a, lit)) = load_literal(dex, i) else {
                    break i.invoke_as(0x70)?;
                };
                if a == object {
                    return None;
                }
                registers.insert(a, lit);
            };
            let [receiver, name, number, extra @ ..] = args.as_slice() else {
                return None;
            };
            let types: &[String] = if let Some((id, types)) = &ctor {
                if *id != method {
                    return None;
                }
                types
            } else {
                let target = dex.method(method).ok()?;
                if target.class != "Ljava/lang/Enum;"
                    || target.name != "<init>"
                    || target.descriptor != "(Ljava/lang/String;I)V"
                {
                    return None;
                }
                &[]
            };
            if *receiver != object || extra.len() != types.len() {
                return None;
            }
            let Literal::Text(name) = *registers.get(name)? else {
                return None;
            };
            let Literal::Int(n) = *registers.get(number)? else {
                return None;
            };
            let id = if let Some((src, id)) =
                cursor.as_slice().first().and_then(|op| indexed(op, 0x69))
            {
                if src != object || !fields.contains(&id) {
                    return None;
                }
                cursor.next();
                Some(id)
            } else {
                None
            };
            if n != ids.len() as i64
                || names.insert(name, id).is_some()
                || java_identifier(name) != name
            {
                return None;
            }
            let params = extra
                .iter()
                .zip(types)
                .map(|(r, ty)| registers.get(r)?.render(ty))
                .collect::<Option<Vec<_>>>()?;
            registers.insert(object, Literal::Constant(ids.len()));
            ids.push(id);
            constants.push(EnumValue {
                name: name.to_owned(),
                arguments: params,
                field: match id {
                    Some(id) => Some(dex.field(id).ok()?.name.to_owned()),
                    None => None,
                },
            });
        }
        if ids.is_empty() || ids.iter().flatten().count() != fields.len() {
            return None;
        }
        for field in class.fields() {
            let f = dex.field(field.field_idx).ok()?;
            if let Some(id) = names.get(java_identifier(f.name).as_ref())
                && *id != Some(field.field_idx)
            {
                return None;
            }
        }
        let (end, tail) = cursor.as_slice().split_last()?;
        let tail = if let Some((id, _)) = copy {
            let [prefix @ .., call, moved, store] = tail else {
                return None;
            };
            let (regs, target) = call.invoke_as(0x71)?;
            let target = dex.method(target).ok()?;
            if !regs.is_empty()
                || target.name != "values"
                || target.class != owner
                || target.descriptor != format!("(){array}")
                || indexed(store, 0x69)? != (reg(moved, 0x0c)?, id)
            {
                return None;
            }
            prefix
        } else {
            tail
        };
        let (tail, factory_arg) = if let Some(field) = entries {
            let [prefix @ .., call, moved, store] = tail else {
                return None;
            };
            let (args, method) = call.invoke_as(0x71)?;
            let target = dex.method(method).ok()?;
            if target.class != ENTRIES_FACTORY
                || target.name != "enumEntries"
                || target.descriptor != ENTRIES_PROTO
                || args.len() != 1
                || indexed(store, 0x69)? != (reg(moved, 0x0c)?, field)
            {
                return None;
            }
            // Some D8 builds reload the array and widen it to Enum[].
            // Both steps must use the exact table and factory argument.
            let arg = args[0];
            let prefix = match prefix {
                [rest @ .., cast] if cast.opcode == 0x1f => {
                    let (r, ty) = indexed(cast, 0x1f)?;
                    if r != arg || dex.type_descriptor(ty).ok()? != "[Ljava/lang/Enum;" {
                        return None;
                    }
                    rest
                }
                _ => prefix,
            };
            match prefix {
                [rest @ .., load] if indexed(load, 0x62) == Some((arg, table)) => (rest, None),
                _ => (prefix, Some(arg)),
            }
        } else {
            (tail, None)
        };
        let (store, prefix) = tail.split_last()?;
        let values = if let Some(helper) = helper {
            let [call, moved] = prefix else { return None };
            let (args, id) = call.invoke_as(0x71)?;
            if !args.is_empty() || id != helper.method_idx {
                return None;
            }
            verify_values(dex, helper, &ids, &array)?;
            reg(moved, 0x0c)?
        } else if let [fill, moved] = prefix
            && matches!(fill.opcode, 0x24 | 0x25)
        {
            let (regs, ty) = fill.invoke_as(0x24)?;
            if dex.type_descriptor(ty).ok()? != array
                || regs.len() != ids.len()
                || !regs
                    .iter()
                    .enumerate()
                    .all(|(i, r)| matches!(registers.get(r),Some(Literal::Constant(n)) if i==*n))
            {
                return None;
            }
            reg(moved, 0x0c)?
        } else {
            indexed_values(dex, prefix, &ids, &array, registers)?
        };
        if indexed(store, 0x69)? != (values, table)
            || factory_arg.is_some_and(|arg| arg != values)
            || end.opcode != 0x0e
            || ids.iter().flatten().copied().collect::<HashSet<_>>() != fields
        {
            return None;
        }
        fields.insert(table);
        Some(Self {
            constants,
            copy_field: copy.map(|(_, n)| n.to_owned()),
            kotlin_entries: entries.is_some(),
            hidden_fields: fields,
            hidden_methods,
        })
    }

    pub(super) fn emit(&self, owner: &str, out: &mut SourceOutput) {
        for (
            i,
            EnumValue {
                name,
                arguments: args,
                field,
            },
        ) in self.constants.iter().enumerate()
        {
            out.source.push_str("    ");
            let start = out.source.len();
            out.source.push_str(name);
            if field.as_ref() == Some(name) {
                out.member_references.push(MemberReference {
                    start,
                    end: out.source.len(),
                    kind: MemberKind::Field,
                    class: owner.into(),
                    name: name.clone(),
                    descriptor: owner.into(),
                    declaration: true,
                    synthetic: false,
                });
            }
            if !args.is_empty() {
                out.source.push_str(&format!("({})", args.join(", ")))
            }
            out.source.push_str(if i + 1 == self.constants.len() {
                ";\n"
            } else {
                ",\n"
            });
        }
        for c in &self.constants {
            if let Some(field) = &c.field
                && *field != c.name
            {
                out.source.push_str(&format!(
                    "    public static final {} ",
                    crate::types::descriptor_to_java(owner)
                ));
                let start = out.source.len();
                out.source.push_str(&java_identifier(field));
                out.member_references.push(MemberReference {
                    start,
                    end: out.source.len(),
                    kind: MemberKind::Field,
                    class: owner.into(),
                    name: field.clone(),
                    descriptor: owner.into(),
                    declaration: true,
                    synthetic: false,
                });
                out.source.push_str(&format!(" = {};\n", c.name));
            }
        }
        if self.kotlin_entries {
            // javac owns the backing array; values() supplies the same verified
            // constant sequence as a copy. Keep the real field and getter.
            out.source.push_str("    static { ");
            for (token, kind, class, descriptor) in [
                (
                    "$ENTRIES",
                    MemberKind::Field,
                    owner,
                    ENTRIES_TYPE.to_owned(),
                ),
                (
                    "enumEntries",
                    MemberKind::Method,
                    ENTRIES_FACTORY,
                    ENTRIES_PROTO.to_owned(),
                ),
                ("values", MemberKind::Method, owner, format!("()[{owner}")),
            ] {
                let start = out.source.len();
                out.source.push_str(token);
                out.member_references.push(MemberReference {
                    start,
                    end: out.source.len(),
                    kind,
                    class: class.into(),
                    name: token.into(),
                    descriptor,
                    declaration: false,
                    synthetic: token == "$ENTRIES",
                });
                out.source.push_str(match token {
                    "$ENTRIES" => " = kotlin.enums.EnumEntriesKt.",
                    "enumEntries" => "(",
                    _ => "()); }\n",
                });
            }
        }
        if let Some(field) = &self.copy_field {
            out.source.push_str("    static { ");
            let start = out.source.len();
            out.source.push_str(&java_identifier(field));
            out.member_references.push(MemberReference {
                start,
                end: out.source.len(),
                kind: MemberKind::Field,
                class: owner.into(),
                name: field.clone(),
                descriptor: format!("[{owner}"),
                declaration: false,
                synthetic: false,
            });
            out.source.push_str(" = ");
            let start = out.source.len();
            out.source.push_str("values");
            out.member_references.push(MemberReference {
                start,
                end: out.source.len(),
                kind: MemberKind::Method,
                class: owner.into(),
                name: "values".into(),
                descriptor: format!("()[{owner}"),
                declaration: false,
                synthetic: false,
            });
            out.source.push_str("(); }\n");
        }
    }
}

//! AIDL's generated private parcel codecs have no Java-visible declaration.
//! Match the actual protocol, including register aliases, branch targets and
//! flags. Calling Parcel.read/writeTypedObject directly would raise minSdk.
use super::is_accessor;
use crate::recovery::{Access, stateless_holder};
use crate::dex::{
    DexFile,
    instruction::{DecodedInstruction as Op, Operands},
};
use crate::ir::{InvokeExpression, InvokeKind, MethodReference, Value};

const PARCEL: &str = "Landroid/os/Parcel;";
const CREATOR: &str = "Landroid/os/Parcelable$Creator;";
const ITEM: &str = "Landroid/os/Parcelable;";
const LIST: &str = "Ljava/util/List;";
const OBJ: &str = "Ljava/lang/Object;";

pub(crate) enum Codec {
    Read {
        marker: MethodReference,
        create: MethodReference,
    },
    Write {
        marker: MethodReference,
        encode: MethodReference,
        list: Option<(MethodReference, MethodReference)>,
    },
}

fn api(
    dex: &DexFile<'_>,
    op: &Op,
    args: &[u16],
    owner: &str,
    name: &str,
    params: &[&str],
    ret: &str,
) -> Option<MethodReference> {
    let opcode = if owner == PARCEL { 0x6e } else { 0x72 };
    let m = dex.method(op.invoke_target(opcode, args)?).ok()?;
    if m.class != owner || m.name != name || m.descriptor != format!("({}){ret}", params.concat()) {
        return None;
    }
    Some(MethodReference {
        class: owner.into(),
        name: name.into(),
        parameters: params.iter().map(|&s| s.to_owned()).collect(),
        return_type: ret.into(),
    })
}

fn jump(op: &Op, opcode: u16, regs: &[u16], dest: &Op) -> bool {
    matches!(op.operands, Operands::Branch {registers, count,..}
        if op.opcode == opcode && registers.get(..count as usize) == Some(regs))
        && op
            .branch_targets()
            .is_some_and(|v| v.as_slice().last() == Some(&Some(dest.offset)))
}

fn literal(op: &Op, reg: u16, value: i64) -> bool {
    matches!(op.opcode, 0x12..=0x15) && op.operands == (Operands::RegisterLiteral { a: reg, value })
}

fn register(op: &Op, opcode: u16, reg: u16) -> bool {
    op.opcode == opcode && op.operands == Operands::Register(reg)
}

fn body(
    dex: &DexFile<'_>,
    owner: &str,
    index: u32,
    params: &[&str],
    result: &str,
) -> Option<(u16, Vec<Op>)> {
    let m = dex.method(index).ok()?;
    if m.class != owner
        || m.name.starts_with('<')
        || m.descriptor != format!("({}){result}", params.concat())
    {
        return None;
    }
    let method = dex
        .class(owner)?
        .direct_methods
        .iter()
        .find(|m| m.method_idx == index)?;
    if method.access_flags & !0x10 != 0x0a {
        return None;
    }
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() || code.ins_size as usize != params.len() {
        return None;
    }
    Some((
        code.registers_size.checked_sub(code.ins_size)?,
        code.decode().ok()?,
    ))
}

fn read(dex: &DexFile<'_>, p: u16, ops: &[Op]) -> Option<Codec> {
    let [read, moved, branch, create, received, ret, zero, null] = ops else {
        return None;
    };
    let tmp = p.checked_sub(1)?;
    if !register(moved, 0x0a, tmp)
        || !jump(branch, 0x38, &[tmp], zero)
        || !register(received, 0x0c, p)
        || !register(ret, 0x11, p)
        || !literal(zero, p, 0)
        || !register(null, 0x11, p)
    {
        return None;
    }
    Some(Codec::Read {
        marker: api(dex, read, &[p], PARCEL, "readInt", &[], "I")?,
        create: api(
            dex,
            create,
            &[p + 1, p],
            CREATOR,
            "createFromParcel",
            &[PARCEL],
            OBJ,
        )?,
    })
}

fn one(dex: &DexFile<'_>, p: u16, ops: &[Op]) -> Option<(MethodReference, MethodReference)> {
    let [branch, one, present, write, done, zero, absent, ret] = ops else {
        return None;
    };
    let tmp = p.checked_sub(1)?;
    if !jump(branch, 0x38, &[p + 1], zero)
        || !literal(one, tmp, 1)
        || !jump(done, 0x28, &[], ret)
        || !literal(zero, p + 1, 0)
        || ret.opcode != 0x0e
    {
        return None;
    }
    let marker = api(dex, present, &[p, tmp], PARCEL, "writeInt", &["I"], "V")?;
    api(dex, absent, &[p, p + 1], PARCEL, "writeInt", &["I"], "V")?;
    let encode = api(
        dex,
        write,
        &[p + 1, p, p + 2],
        ITEM,
        "writeToParcel",
        &[PARCEL, "I"],
        "V",
    )?;
    Some((marker, encode))
}

fn many(dex: &DexFile<'_>, owner: &str, p: u16, ops: &[Op]) -> Option<Codec> {
    let [
        branch,
        minus,
        absent,
        done,
        size,
        length,
        present,
        zero,
        cond,
        get,
        moved,
        cast,
        write,
        inc,
        back,
        ret,
    ] = ops
    else {
        return None;
    };
    let count = p.checked_sub(3)?;
    let i = count + 1;
    let element = count + 2;
    let Operands::RegisterIndex { a, index } = cast.operands else {
        return None;
    };
    if !jump(branch, 0x39, &[p + 1], size)
        || !literal(minus, p + 1, -1)
        || !jump(done, 0x28, &[], ret)
        || !register(length, 0x0a, count)
        || !literal(zero, i, 0)
        || !jump(cond, 0x35, &[i, count], ret)
        || !register(moved, 0x0c, element)
        || cast.opcode != 0x1f
        || a != element
        || dex.type_descriptor(index).ok()? != ITEM
        || inc.opcode != 0xd8
        || inc.operands
            != (Operands::Registers2Literal {
                a: i,
                b: i,
                value: 1,
            })
        || !jump(back, 0x28, &[], cond)
        || ret.opcode != 0x0e
    {
        return None;
    }
    api(dex, absent, &[p, p + 1], PARCEL, "writeInt", &["I"], "V")?;
    api(dex, present, &[p, count], PARCEL, "writeInt", &["I"], "V")?;
    let size = api(dex, size, &[p + 1], LIST, "size", &[], "I")?;
    let get = api(dex, get, &[p + 1, i], LIST, "get", &["I"], OBJ)?;
    let id = write.invoke_target(0x71, &[p, element, p + 2])?;
    let (q, item_ops) = body(dex, owner, id, &[PARCEL, ITEM, "I"], "V")?;
    let (marker, encode) = one(dex, q, &item_ops)?;
    Some(Codec::Write {
        marker,
        encode,
        list: Some((size, get)),
    })
}

pub(crate) fn prove(
    dex: &DexFile<'_>,
    host: &str,
    call: &InvokeExpression,
    root: Option<&str>,
) -> Option<Codec> {
    let m = &call.method;
    let owner = &m.class;
    if call.kind != InvokeKind::Static
        || !is_accessor(&m.name)
        || !matches!(call.base, Value::BaseClass { .. })
        || call.arguments.len() != m.parameters.len()
        || m.parameters.first()? != PARCEL
    {
        return None;
    }
    let params: Vec<_> = m.parameters.iter().map(String::as_str).collect();
    if !matches!(
        params.as_slice(),
        [PARCEL, CREATOR] | [PARCEL, ITEM | LIST, "I"]
    ) {
        return None;
    }
    let access = Access::between(dex, host, owner, root);
    let class = dex.class(owner)?;
    if access.nestmate || !access.visible(class.access_flags)
        || class.access_flags & 0x200 != 0
        || !stateless_holder(dex, class)
    {
        return None;
    }
    let proto = format!("({}){}", params.concat(), m.return_type);
    let mut bridge = None;
    for candidate in &class.direct_methods {
        let method = dex.method(candidate.method_idx).ok()?;
        if method.class == owner
            && method.name == m.name
            && method.descriptor == proto
            && bridge.replace(candidate).is_some()
        {
            return None;
        }
    }
    let bridge = bridge?;
    if bridge.access_flags & !0x57 != 0x1008 || !access.visible(bridge.access_flags) {
        return None;
    }
    let code = dex.code(bridge).ok()??;
    if !code.tries.is_empty() || code.ins_size as usize != params.len() {
        return None;
    }
    let args: Vec<_> =
        (code.registers_size.checked_sub(code.ins_size)?..code.registers_size).collect();
    let ops = code.decode().ok()?;
    let (forward, tail) = ops.split_first()?;
    let id = forward.invoke_target(0x71, &args)?;
    let (p, delegate) = body(dex, owner, id, &params, &m.return_type)?;
    match (params.as_slice(), m.return_type.as_str(), tail) {
        ([PARCEL, CREATOR], OBJ, [mv, ret])
            if mv.opcode == 0x0c && ret.opcode == 0x11 && mv.operands == ret.operands =>
        {
            read(dex, p, &delegate)
        }
        ([PARCEL, ITEM, "I"], "V", [ret]) if ret.opcode == 0x0e => {
            let (marker, encode) = one(dex, p, &delegate)?;
            Some(Codec::Write {
                marker,
                encode,
                list: None,
            })
        }
        ([PARCEL, LIST, "I"], "V", [ret]) if ret.opcode == 0x0e => many(dex, owner, p, &delegate),
        _ => None,
    }
}

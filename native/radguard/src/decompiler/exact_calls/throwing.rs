//! R8 outlines a terminal throw into a static void method. Recognize only
//! an allocation, its matching constructor and a throw of that same register.
use crate::dex::{DexFile, EncodedMethod, ResolvedMethod, instruction::Operands};

pub(super) fn exception<'a>(
    dex: &'a DexFile<'_>,
    member: &EncodedMethod,
    method: ResolvedMethod<'_>,
) -> Option<&'a str> {
    if member.access_flags & 0x21028 != 0x1008
        || !matches!(
            method.descriptor,
            "()V" | "(Ljava/lang/String;)V" | "(Ljava/lang/String;Ljava/lang/Throwable;)V"
        )
    {
        return None;
    }
    let code = dex.code(member).ok()??;
    if !code.tries.is_empty() || usize::from(code.ins_size) != method.parameter_type_indices.len() {
        return None;
    }
    let ops = code.decode().ok()?;
    let [new, init, throw] = ops.as_slice() else {
        return None;
    };
    let Operands::RegisterIndex { a, index } = new.operands else {
        return None;
    };
    let first = code.registers_size.checked_sub(code.ins_size)?;
    if new.opcode != 0x22
        || a >= first
        || !matches!(init.opcode, 0x70 | 0x76)
        || throw.opcode != 0x27
        || throw.operands != Operands::Register(a)
    {
        return None;
    }
    let call = init.invocation().ok()?;
    let ctor = dex.method(call.index).ok()?;
    let class = dex.type_descriptor(index).ok()?;
    if ctor.name != "<init>"
        || ctor.class != class
        || ctor.descriptor != method.descriptor
        || !call
            .registers
            .iter()
            .copied()
            .eq(std::iter::once(a).chain(first..code.registers_size))
    {
        return None;
    }
    // A custom or checked exception may have inaccessible constructors or
    // require a throws clause. Do not infer an exception from the helper name.
    match class {
        "Ljava/lang/IllegalStateException;"
        | "Ljava/lang/IllegalArgumentException;"
        | "Ljava/lang/RuntimeException;"
        | "Ljava/lang/UnsupportedOperationException;" => (),
        "Ljava/lang/NullPointerException;"
        | "Ljava/lang/ArithmeticException;"
        | "Ljava/lang/ClassCastException;"
        | "Ljava/lang/IndexOutOfBoundsException;"
        | "Ljava/util/NoSuchElementException;"
            if code.ins_size <= 1 =>
        {
            ()
        }
        _ => return None,
    }
    crate::recovery::inert_hierarchy(dex, method.class)?;
    Some(class)
}

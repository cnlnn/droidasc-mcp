//! Evidence for moving a synthetic capture store past Java's required
//! super(...) call. Keep only constructor edges, never the other DEX bytes.
use crate::dex::{
    ClassDef, DexFile, EncodedMethod,
    instruction::{DecodedInstruction, Operands},
};
use std::collections::{HashMap, HashSet};
mod kotlin;
mod project;
pub use project::ProjectConstructors;
pub(crate) use kotlin::{checked_prefix, default_overload};

type Signature = (String, String);

#[derive(Default)]
pub struct ParentIndex {
    edges: HashMap<Signature, Signature>,
}

pub(crate) fn finalizer(dex: &DexFile<'_>, class: &ClassDef) -> bool {
    class.virtual_methods.iter().any(|method| {
        dex.method(method.method_idx)
            .is_ok_and(|m| m.name == "finalize" && m.descriptor == "()V")
    })
}

impl ParentIndex {
    pub fn add(&mut self, dex: &DexFile<'_>, name: &str) {
        let Some(class) = dex.class(name) else { return };
        if finalizer(dex, class) {
            return;
        }
        for method in &class.direct_methods {
            let Ok(m) = dex.method(method.method_idx) else {
                continue;
            };
            if m.name == "<init>"
                && m.class == name
                && let Some(next) = delegation(dex, class, method)
            {
                self.edges.insert((name.into(), m.descriptor.into()), next);
            }
        }
    }

    pub(crate) fn transparent(&self, dex: &DexFile<'_>, owner: &str, descriptor: String) -> bool {
        let mut cursor = (owner.to_owned(), descriptor);
        let mut seen = HashSet::new();
        let mut local = Self::default();
        while cursor.0 != "Ljava/lang/Object;" {
            if !seen.insert(cursor.clone()) {
                return false;
            }
            if !self.edges.contains_key(&cursor) && !local.edges.contains_key(&cursor) {
                local.add(dex, &cursor.0);
            }
            let Some(next) = self.edges.get(&cursor).or_else(|| local.edges.get(&cursor)) else {
                return false;
            };
            cursor = next.clone();
        }
        cursor.1 == "()V"
    }
}

// No aliases of this are allowed. Its only uses are a single delegation
// and stores into the declaring class's own fields. Calls on other objects
// cannot observe a partially initialized receiver through these instructions.
fn delegation(dex: &DexFile<'_>, class: &ClassDef, method: &EncodedMethod) -> Option<Signature> {
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() || method.access_flags & (8 | 0x20 | 0x20000) != 0 {
        return None;
    }
    let this = code.registers_size.checked_sub(code.ins_size)?;
    let owner = dex.class_descriptor(class).ok()?;
    let parent = dex.class_superclass(class).ok()??;
    let mut next = None;
    let ops = code.decode().ok()?;
    let mut delegation_offset = None;
    for op in &ops {
        let delegated = next.is_some();
        let mut invoke = |index: u32, args: &[u16]| -> Option<()> {
            if !args.contains(&this) {
                return Some(());
            }
            let m = dex.method(index).ok()?;
            if !matches!(op.opcode, 0x70 | 0x76)
                || args.first() != Some(&this)
                || args[1..].contains(&this)
                || next.is_some()
                || m.name != "<init>"
                || (m.class != parent && m.class != owner)
            {
                return None;
            }
            next = Some((m.class.to_owned(), m.descriptor.to_owned()));
            delegation_offset = Some(op.offset);
            Some(())
        };
        match op.operands {
            Operands::None if op.opcode == 0 || (op.opcode == 0x0e && delegated) => (),
            Operands::Register(r) if r != this && matches!(op.opcode, 0x0a..=0x0c | 0x27) => (),
            Operands::RegisterLiteral { a, .. } if a != this => (),
            Operands::RegisterIndex { a, .. }
                if a != this && matches!(op.opcode,0x1a..=0x1c|0x1f|0x22|0x60..=0x66) =>
            {
                ()
            }
            Operands::Registers2 { a, b }
                if a != this && b != this && (1..=9).contains(&op.opcode) =>
            {
                ()
            }
            Operands::Registers2Index { a, b, index }
                if (0x59..=0x5f).contains(&op.opcode)
                    && a != this
                    && b == this
                    && dex.field(index).ok()?.class == owner
                    && class
                        .instance_fields
                        .iter()
                        .any(|f| f.field_idx == index && f.access_flags & 0x48 == 0) =>
            {
                ()
            }
            Operands::Branch {
                registers, count, ..
            } if !registers.get(..count as usize)?.contains(&this) => (),
            Operands::Invoke { .. } | Operands::InvokeRange { .. }
                if matches!(op.opcode, 0x6e..=0x72 | 0x74..=0x78) => {
                let call = op.invocation().ok()?;
                invoke(call.index, &call.registers)?
            }
            _ => return None,
        }
    }
    if !branches_preserve_delegation(&ops, delegation_offset?) {
        return None;
    }
    next
}

// A nullable argument can be computed by a diamond before this(...) or
// super(...). Both arms must converge before or at the unique delegation.
// A later jump must never re-enter the uninitialized part of the constructor.
fn branches_preserve_delegation(ops: &[DecodedInstruction], init: u32) -> bool {
    ops.iter().all(|op| {
        if !matches!(op.operands, Operands::Branch { .. }) {
            return true;
        }
        op.branch_targets().is_some_and(|targets| {
            targets.as_slice().iter().all(|target| {
                target.is_some_and(|dest| {
                    let valid = if op.offset < init {
                        op.offset < dest && dest <= init
                    } else {
                        dest > init
                    };
                    valid && ops.binary_search_by_key(&dest, |x| x.offset).is_ok()
                })
            })
        })
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nullable_argument_diamond_does_not_bypass_delegation() {
        let mut ops: Vec<_> = (0..=6)
            .map(|i| DecodedInstruction {
                offset: i * 2,
                width: 2,
                opcode: 0,
                operands: Operands::None,
            })
            .collect();
        let jump = |relative| Operands::Branch {
            registers: [1, 0],
            count: 1,
            relative,
        };
        ops[0].opcode = 0x38;
        ops[0].width = 4;
        ops.remove(1);
        ops[0].operands = jump(4);
        ops[2].opcode = 0x28;
        ops[2].operands = jump(2);
        assert!(branches_preserve_delegation(&ops, 10));
        for invalid in [1, 6, -1, 0] {
            ops[0].operands = jump(invalid);
            assert!(!branches_preserve_delegation(&ops, 10));
        }
        ops[0].operands = jump(4);
        ops[5].opcode = 0x28;
        ops[5].operands = jump(-1);
        assert!(!branches_preserve_delegation(&ops, 10));
    }
}

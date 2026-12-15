use crate::artifact::Artifact;
use anyhow::{Context, Result, bail, ensure};
use radguard::dex::{
    DexFile,
    instruction::{DecodedInstruction, Operands, Payload},
};
use serde_json::{Value, json};

fn target(code: &[DecodedInstruction], at: u32, delta: i32) -> Result<&DecodedInstruction> {
    // RadGuard locations are bytes; Dalvik relative displacements are 16-bit units.
    let dest =
        u32::try_from(i64::from(at) + i64::from(delta) * 2).context("branch outside method")?;
    let index = code
        .binary_search_by_key(&dest, |insn| insn.offset)
        .map_err(|_| anyhow::anyhow!("target is not an instruction boundary"))?;
    Ok(&code[index])
}

fn branch(code: &[DecodedInstruction], at: u32, delta: i32) -> Result<u32> {
    let insn = target(code, at, delta)?;
    ensure!(
        !matches!(insn.operands, Operands::Payload(_)),
        "branch into payload"
    );
    Ok(insn.offset / 2)
}

fn registers(operands: &Operands, size: u16) -> Result<Vec<u16>> {
    use Operands::*;
    let regs = match *operands {
        None | Payload(_) => vec![],
        Register(a)
        | RegisterLiteral { a, .. }
        | RegisterIndex { a, .. }
        | PayloadOffset { register: a, .. } => vec![a],
        Registers2 { a, b } | Registers2Literal { a, b, .. } | Registers2Index { a, b, .. } => {
            vec![a, b]
        }
        Registers3 { a, b, c } => vec![a, b, c],
        Branch {
            registers, count, ..
        } => registers
            .get(..count as usize)
            .context("invalid branch register count")?
            .to_vec(),
        Invoke {
            registers, count, ..
        }
        | InvokePolymorphic {
            registers, count, ..
        } => registers
            .get(..count as usize)
            .context("invalid invoke register count")?
            .to_vec(),
        InvokeRange { start, count, .. } | InvokePolymorphicRange { start, count, .. } => {
            let end = start
                .checked_add(count.into())
                .context("register range overflow")?;
            (start..end).collect()
        }
    };
    ensure!(
        regs.iter().all(|&r| r < size),
        "register outside method frame"
    );
    Ok(regs)
}

// The optional call-site and method-handle pools have no header ID slots.
fn dynamic_pool(data: &[u8], map_off: u32, kind: u16, index: u32) -> Result<()> {
    let map = data
        .get(map_off as usize..)
        .context("DEX map out of bounds")?;
    ensure!(map_off != 0 && map.len() >= 4, "missing DEX map");
    let count = u32::from_le_bytes(map[..4].try_into()?) as usize;
    ensure!(count <= (map.len() - 4) / 12, "truncated DEX map");
    let mut found = false;
    for item in map[4..].chunks_exact(12).take(count) {
        if u16::from_le_bytes(item[..2].try_into()?) != kind {
            continue;
        }
        ensure!(!found, "duplicate dynamic ID table");
        let len = u32::from_le_bytes(item[4..8].try_into()?);
        let base = u32::from_le_bytes(item[8..12].try_into()?) as usize;
        let width = if kind == 7 { 4 } else { 8 };
        ensure!(
            index < len
                && base > 0
                && base % 4 == 0
                && len as usize <= data.len().saturating_sub(base) / width,
            "dynamic ID outside table"
        );
        found = true;
    }
    ensure!(found, "missing dynamic ID table");
    Ok(())
}

fn indexed(row: &mut Value, dex: &DexFile<'_>, data: &[u8], opcode: u16, index: u32) -> Result<()> {
    row["pool_index"] = json!(index);
    let (kind, descriptor) = match opcode {
        0x1a | 0x1b => {
            dex.string(index)?;
            ("string", None)
        }
        0x1c | 0x1f | 0x20 | 0x22..=0x25 => ("type", Some(dex.type_descriptor(index)?.to_owned())),
        0x52..=0x6d => {
            let f = dex.field(index)?;
            ("field", Some(format!("{}->{}:{}", f.class, f.name, f.ty)))
        }
        0x6e..=0x72 | 0x74..=0x78 | 0xfa | 0xfb => {
            let m = dex.method(index)?;
            (
                "method",
                Some(format!("{}->{}{}", m.class, m.name, m.descriptor)),
            )
        }
        0xfc | 0xfd => {
            dynamic_pool(data, dex.header.map_off, 7, index)?;
            ("call_site", None)
        }
        0xfe => {
            dynamic_pool(data, dex.header.map_off, 8, index)?;
            ("method_handle", None)
        }
        0xff => ("prototype", Some(dex.proto_descriptor(index)?)),
        _ => bail!("unexpected indexed opcode"),
    };
    row["operand_kind"] = json!(kind);
    if let Some(value) = descriptor {
        row["target_descriptor"] = Value::String(value);
    }
    Ok(())
}

pub(crate) fn instruction_row(
    dex: &DexFile<'_>,
    data: &[u8],
    code: &[DecodedInstruction],
    insn: &DecodedInstruction,
    size: u16,
) -> Result<Value> {
    let mut row = json!({
        "instruction_offset":insn.offset/2, "width":insn.width/2,
        "opcode":insn.mnemonic(), "registers":registers(&insn.operands,size)?
    });
    match &insn.operands {
        Operands::RegisterLiteral { value, .. } => row["literal"] = json!(value),
        Operands::Registers2Literal { value, .. } => row["literal"] = json!(value),
        Operands::RegisterIndex { index, .. }
        | Operands::Registers2Index { index, .. }
        | Operands::Invoke { index, .. }
        | Operands::InvokeRange { index, .. } => {
            indexed(&mut row, dex, data, insn.opcode, *index)?;
        }
        Operands::InvokePolymorphic {
            method_idx,
            proto_idx,
            ..
        }
        | Operands::InvokePolymorphicRange {
            method_idx,
            proto_idx,
            ..
        } => {
            indexed(&mut row, dex, data, insn.opcode, *method_idx)?;
            row["call_site_prototype"] = json!(dex.proto_descriptor(*proto_idx)?);
        }
        Operands::Branch { relative, .. } => {
            row["branch_target"] = json!(branch(code, insn.offset, *relative)?)
        }
        Operands::PayloadOffset { relative, .. } => {
            let dest = target(code, insn.offset, *relative)?;
            let targets = match (insn.opcode, &dest.operands) {
                (0x26, Operands::Payload(Payload::FillArray { .. })) => &[][..],
                (0x2b, Operands::Payload(Payload::PackedSwitch { targets, .. }))
                | (0x2c, Operands::Payload(Payload::SparseSwitch { targets, .. })) => {
                    targets.as_slice()
                }
                _ => bail!("invalid payload target"),
            };
            for &delta in targets {
                branch(code, insn.offset, delta)?;
            }
            row["payload_at"] = json!(dest.offset / 2);
        }
        Operands::Payload(payload) => {
            ensure!(insn.offset % 4 == 0, "unaligned payload");
            row["payload"] = match payload {
                Payload::FillArray {
                    element_width,
                    size,
                    ..
                } => json!({"element_width":element_width,"size":size}),
                Payload::PackedSwitch { first_key, targets } => {
                    json!({"first_key":first_key,"relative_targets":targets})
                }
                Payload::SparseSwitch { keys, targets } => {
                    json!({"keys":keys,"relative_targets":targets})
                }
            };
        }
        _ => {}
    }
    Ok(row)
}

impl Artifact {
    pub fn instructions(
        &mut self,
        method_descriptor: &str,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let (owner, local) = method_descriptor
            .split_once("->")
            .context("full method descriptor required")?;
        let entry = *self.directory()?.get(owner).context("class not found")?;
        let data = self.bytes(entry)?;
        let dex = DexFile::parse(&data)?;
        let class = dex.class(owner).context("missing indexed class")?;
        let mut selected = None;
        for method in class.methods() {
            let r = dex.method(method.method_idx)?;
            ensure!(r.class == owner, "method declaration owner mismatch");
            if local.strip_prefix(r.name) == Some(r.descriptor) {
                ensure!(selected.replace(method).is_none(), "duplicate method");
            }
        }
        let method = selected.context("method not found")?;
        let mut result = json!({
            "sha256":self.digest,"dex_entry":self.entries[entry].0,
            "method_descriptor":method_descriptor,"access_flags":method.access_flags,
            "offset_unit":"code_units_from_method_start","page_unit":"instructions","offset":offset,
            "has_code":false,"items":[],"total":0,"next_offset":null
        });
        let Some(body) = dex.code(method)? else {
            return Ok(result);
        };
        ensure!(
            body.ins_size <= body.registers_size,
            "invalid input register count"
        );
        let code = body.decode()?;
        let mut items = Vec::new();
        for (i, insn) in code.iter().enumerate() {
            // Validate all rows, including those outside the requested page.
            let row = instruction_row(&dex, &data, &code, insn, body.registers_size)?;
            if i >= offset && items.len() < limit {
                items.push(row);
            }
        }
        let end = offset + items.len();
        result["has_code"] = json!(true);
        result["registers_size"] = json!(body.registers_size);
        result["code_units"] = json!(body.insns_size);
        result["items"] = Value::Array(items);
        result["total"] = json!(code.len());
        result["next_offset"] = json!((end < code.len()).then_some(end));
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn branch_must_land_on_instruction() {
        let code = [
            DecodedInstruction {
                offset: 0,
                opcode: 0x29,
                width: 4,
                operands: Operands::Branch {
                    registers: [0, 0],
                    count: 0,
                    relative: 2,
                },
            },
            DecodedInstruction {
                offset: 4,
                opcode: 0x0e,
                width: 2,
                operands: Operands::None,
            },
        ];
        assert_eq!(branch(&code, 0, 2).unwrap(), 2);
        assert_eq!(branch(&code, 4, -2).unwrap(), 0);
        for delta in [-1, 1, 3, i32::MAX] {
            assert!(branch(&code, 0, delta).is_err());
        }
    }

    #[test]
    fn checked_range_registers() {
        let range = Operands::InvokeRange {
            start: 4,
            count: 2,
            index: 0,
        };
        assert_eq!(registers(&range, 6).unwrap(), [4, 5]);
        assert!(registers(&range, 5).is_err());
        assert!(
            registers(
                &Operands::InvokeRange {
                    start: u16::MAX,
                    count: 2,
                    index: 0
                },
                u16::MAX
            )
            .is_err()
        );
    }
}

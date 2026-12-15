use crate::artifact::Artifact;
use crate::storage::{self, Reservation};
use anyhow::{Context, Result, bail, ensure};
use radguard::dex::{
    DexFile,
    instruction::{DecodedInstruction, Operands},
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{BufReader, BufWriter, Read, Seek, SeekFrom, Write},
};

struct Record {
    end: u64,
    _reservation: Reservation,
}

pub struct ReferenceCache {
    kind: Kind,
    descriptor: String,
    scanned: u64,
    rows: StoredRows,
}

pub(crate) struct StoredRows {
    file: File,
    index: Vec<Record>,
}

pub(crate) struct Pending {
    output: BufWriter<File>,
    index: Vec<Record>,
}

impl Pending {
    pub(crate) fn new() -> Result<Self> {
        Ok(Self {
            output: BufWriter::new(tempfile::tempfile()?),
            index: Vec::new(),
        })
    }

    pub(crate) fn push(&mut self, row: &Value) -> Result<()> {
        let bytes = serde_json::to_vec(row)?;
        let hash = Sha256::digest(&bytes);
        let size = (bytes.len() + hash.len()) as u64;
        let reservation = storage::reserve(size)?;
        let start = self.index.last().map_or(0, |r| r.end);
        self.output.write_all(&bytes)?;
        self.output.write_all(&hash)?;
        self.index.push(Record {
            end: start + size,
            _reservation: reservation,
        });
        Ok(())
    }

    pub(crate) fn finish(self) -> Result<StoredRows> {
        let file = self.output.into_inner()?;
        ensure!(
            file.metadata()?.len() == self.index.last().map_or(0, |r| r.end),
            "partial row cache"
        );
        Ok(StoredRows {
            file,
            index: self.index,
        })
    }
}

impl StoredRows {
    pub(crate) fn len(&self) -> usize {
        self.index.len()
    }

    pub(crate) fn read(&mut self, offset: usize, limit: usize) -> Result<Vec<Value>> {
        let mut rows = Vec::new();
        if offset >= self.index.len() {
            return Ok(rows);
        }
        let mut start = if offset == 0 {
            0
        } else {
            self.index[offset - 1].end
        };
        self.file.seek(SeekFrom::Start(start))?;
        let mut reader = BufReader::new(&mut self.file);
        let mut bytes = Vec::new();
        for record in self.index[offset..].iter().take(limit) {
            let length = usize::try_from(record.end - start)?;
            bytes.resize(length, 0);
            reader.read_exact(&mut bytes)?;
            let (row, digest) = bytes.split_at(length - 32);
            ensure!(Sha256::digest(row)[..] == *digest, "invalid row cache");
            rows.push(serde_json::from_slice(row)?);
            start = record.end;
        }
        Ok(rows)
    }
}

#[derive(Clone, Copy, Eq, PartialEq, Debug)]
enum Kind {
    Method,
    Field,
    Type,
}

#[derive(serde::Serialize)]
struct Filter<'a> {
    owner: String,
    name: Option<&'a str>,
    signature: Option<&'a str>,
    fuzzy: bool,
    exact: bool,
}

impl Filter<'_> {
    fn accepts(&self, owner: &str, name: &str, signature: &str) -> bool {
        let class_matches = if self.fuzzy {
            owner.contains(&self.owner)
        } else {
            owner == self.owner
        };
        class_matches
            && self.name.is_none_or(|n| {
                if self.exact {
                    name == n
                } else {
                    name.contains(n)
                }
            })
            && self.signature.is_none_or(|sig| sig == signature)
    }
}

impl Kind {
    fn parse(kind: &str, descriptor: &str) -> Result<Self> {
        let member = descriptor.split_once("->");
        match kind {
            "method"
                if member.is_some_and(|(class, signature)| {
                    class.starts_with('L')
                        && class.ends_with(';')
                        && signature.split_once('(').is_some_and(|(name, proto)| {
                            !name.is_empty()
                                && proto
                                    .split_once(')')
                                    .is_some_and(|(_, ret)| !ret.is_empty())
                        })
                }) =>
            {
                Ok(Self::Method)
            }
            "field"
                if member.is_some_and(|(class, signature)| {
                    class.starts_with('L')
                        && class.ends_with(';')
                        && signature
                            .split_once(':')
                            .is_some_and(|(name, ty)| !name.is_empty() && !ty.is_empty())
                }) =>
            {
                Ok(Self::Field)
            }
            "type" if member.is_none() && !descriptor.is_empty() => Ok(Self::Type),
            _ => bail!("expected an exact method, field, or type descriptor"),
        }
    }

    fn targets(
        self,
        dex: &DexFile<'_>,
        descriptor: &str,
        filter: Option<&Filter<'_>>,
    ) -> Result<Vec<bool>> {
        let count = match self {
            Self::Method => dex.method_ids().len(),
            Self::Field => dex.field_ids().len(),
            Self::Type => dex.type_ids().len(),
        };
        let mut matches = Vec::with_capacity(count);
        for index in 0..count as u32 {
            if let Some(f) = filter {
                matches.push(match self {
                    Self::Method => {
                        let r = dex.method(index)?;
                        f.accepts(r.class, r.name, r.descriptor)
                    }
                    Self::Field => {
                        let r = dex.field(index)?;
                        f.accepts(r.class, r.name, r.ty)
                    }
                    Self::Type => bail!("expected a member query"),
                });
                continue;
            }
            matches.push(match self {
                Self::Method => {
                    let r = dex.method(index)?;
                    descriptor
                        .strip_prefix(r.class)
                        .and_then(|s| s.strip_prefix("->"))
                        .and_then(|s| s.strip_prefix(r.name))
                        == Some(r.descriptor)
                }
                Self::Field => {
                    let r = dex.field(index)?;
                    descriptor
                        .strip_prefix(r.class)
                        .and_then(|s| s.strip_prefix("->"))
                        .and_then(|s| s.strip_prefix(r.name))
                        .and_then(|s| s.strip_prefix(':'))
                        == Some(r.ty)
                }
                Self::Type => dex.type_descriptor(index)? == descriptor,
            });
        }
        Ok(matches)
    }
}

// Resolve only the instruction's direct operand. In particular, invoke-custom
// has a call-site index, not a method index, despite its identical encoding.
fn operand(insn: &DecodedInstruction) -> Result<Option<(Kind, u32)>> {
    let kind = match insn.opcode {
        0x6e..=0x72 | 0x74..=0x78 | 0xfa | 0xfb => Kind::Method,
        0x52..=0x6d => Kind::Field,
        0x1c | 0x1f | 0x20 | 0x22..=0x25 => Kind::Type,
        _ => return Ok(None),
    };
    let index = match insn.operands {
        Operands::RegisterIndex { index, .. }
        | Operands::Registers2Index { index, .. }
        | Operands::Invoke { index, .. }
        | Operands::InvokeRange { index, .. } => index,
        Operands::InvokePolymorphic { method_idx, .. }
        | Operands::InvokePolymorphicRange { method_idx, .. } => method_idx,
        _ => bail!("invalid operand for {}", insn.mnemonic()),
    };
    Ok(Some((kind, index)))
}

impl Artifact {
    pub fn member_uses(
        &mut self,
        scope: &crate::MemberScope,
        offset: usize,
        method: bool,
        name: Option<&str>,
        signature: Option<&str>,
    ) -> Result<Value> {
        let mut owner = scope.class_name.replace('.', "/");
        ensure!(
            !owner.is_empty() && name != Some("") && signature != Some(""),
            "empty member selector"
        );
        let fuzzy = scope.fuzzy_class.unwrap_or(false);
        if !fuzzy && !(owner.starts_with('L') && owner.ends_with(';')) {
            owner = format!("L{owner};");
        }
        let filter = Filter {
            owner,
            name,
            signature,
            fuzzy,
            exact: scope.exact_name.unwrap_or(true),
        };
        let kind = if method { "method" } else { "field" };
        // Include every selector, but not pagination, in the last-query cache key.
        let key = serde_json::to_string(&filter)?;
        self.reference_page(
            kind,
            &key,
            Some(&filter),
            offset,
            scope.limit.unwrap_or(200),
        )
    }

    pub fn references(
        &mut self,
        kind: &str,
        descriptor: &str,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        self.reference_page(kind, descriptor, None, offset, limit)
    }
    fn reference_page(
        &mut self,
        kind: &str,
        descriptor: &str,
        filter: Option<&Filter<'_>>,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let target = match (filter, kind) {
            (Some(_), "method") => Kind::Method,
            (Some(_), "field") => Kind::Field,
            _ => Kind::parse(kind, descriptor)?,
        };
        let response = |items: Vec<Value>, total: usize, scanned: u64, hit: bool, stored: bool| {
            let end = offset + items.len();
            let mut result = json!({
                "kind":kind,"descriptor":descriptor,"items":items,"total":total,"offset":offset,
                "next_offset":(end<total).then_some(end),
                "reference_semantics":"exact_static_instruction_operand",
                "offset_unit":"code_units_from_method_start","runtime_target_resolution":"not_performed",
                "scanned_code_methods":scanned,"instruction_scan_complete":true,
                "query_cache":{"hit":hit,"stored":stored}
            });
            if let Some(selector) = filter {
                result.as_object_mut().unwrap().remove("descriptor");
                result["selector"] = json!(selector);
            }
            result
        };
        if let Some(cache) = self.ref_cache.as_mut()
            && cache.kind == target
            && cache.descriptor == descriptor
            && let Ok(rows) = cache.rows.read(offset, limit)
        {
            let mut result = response(rows, cache.rows.len(), cache.scanned, true, true);
            result["sha256"] = json!(self.digest);
            return Ok(result);
        }
        // A failed read, a new selector, or a storage failure must never
        // produce a partial answer. Drop reservations before rebuilding.
        self.ref_cache = None;
        self.directory()?;
        let mut pending = Pending::new().ok();
        let mut total = 0;
        let mut items = Vec::new();
        let mut scanned = 0u64;
        for i in 0..self.entries.len() {
            let bytes = self.bytes(i)?;
            let dex = DexFile::parse(&bytes)?;
            let matches = target.targets(&dex, descriptor, filter)?;
            for class in dex.classes() {
                let owner = dex.class_descriptor(class)?;
                for method in class.methods() {
                    let Some(code) = dex.code(method)? else {
                        continue;
                    };
                    let caller = dex.method(method.method_idx)?;
                    ensure!(owner == caller.class, "method declaration owner mismatch");
                    scanned += 1;
                    let decoded = code.decode().with_context(|| {
                        format!(
                            "decode failure: {owner}->{}{}",
                            caller.name, caller.descriptor
                        )
                    })?;
                    for insn in decoded {
                        let Some((actual, index)) = operand(&insn)? else {
                            continue;
                        };
                        if actual != target
                            || !*matches
                                .get(index as usize)
                                .context("invalid reference pool index")?
                        {
                            continue;
                        }
                        let visible = total >= offset && items.len() < limit;
                        if visible || pending.is_some() {
                            let mut row = json!({
                                "caller":format!("{owner}->{}{}",caller.name,caller.descriptor),
                                "dex_entry":self.entries[i].0,
                                "instruction_offset":insn.offset/2,
                                "opcode":insn.mnemonic(),
                            });
                            if actual == Kind::Field {
                                row["access"] =
                                    json!(if matches!(insn.opcode,0x52..=0x58|0x60..=0x66) {
                                        "read"
                                    } else {
                                        "write"
                                    });
                            }
                            if filter.is_some() {
                                row["target_descriptor"] = if actual == Kind::Field {
                                    let r = dex.field(index)?;
                                    json!(format!("{}->{}:{}", r.class, r.name, r.ty))
                                } else {
                                    let r = dex.method(index)?;
                                    json!(format!("{}->{}{}", r.class, r.name, r.descriptor))
                                };
                            }
                            if pending.as_mut().is_some_and(|p| p.push(&row).is_err()) {
                                pending = None;
                            }
                            if visible {
                                items.push(row);
                            }
                        }
                        total += 1;
                    }
                }
            }
        }
        self.ref_cache = pending
            .and_then(|p| p.finish().ok())
            .map(|rows| ReferenceCache {
                kind: target,
                descriptor: descriptor.to_owned(),
                scanned,
                rows,
            });
        let mut result = response(items, total, scanned, false, self.ref_cache.is_some());
        result["sha256"] = json!(self.digest);
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cache_random_access_and_corruption_detection() {
        let mut pending = Pending::new().unwrap();
        for i in 0..4 {
            pending.push(&json!({"row":i})).unwrap();
        }
        let mut cache = pending.finish().unwrap();
        assert_eq!(
            cache.read(2, usize::MAX).unwrap(),
            vec![json!({"row":2}), json!({"row":3})]
        );
        assert_eq!(cache.read(0, 1).unwrap(), vec![json!({"row":0})]);
        assert!(cache.read(99, 1).unwrap().is_empty());
        cache.file.rewind().unwrap();
        cache.file.write_all(b"0").unwrap();
        assert!(cache.read(0, 1).is_err());
        cache.file.set_len(0).unwrap();
        assert!(cache.read(3, 1).is_err());
    }

    #[test]
    fn invoke_shape_does_not_determine_pool_kind() {
        let mut insn = DecodedInstruction {
            offset: 0,
            opcode: 0x74,
            width: 6,
            operands: Operands::InvokeRange {
                start: 0,
                count: 1,
                index: 7,
            },
        };
        assert_eq!(operand(&insn).unwrap(), Some((Kind::Method, 7)));
        insn.opcode = 0x25;
        assert_eq!(operand(&insn).unwrap(), Some((Kind::Type, 7)));
        insn.opcode = 0xfd;
        assert_eq!(operand(&insn).unwrap(), None);
        insn.opcode = 0xfb;
        insn.operands = Operands::InvokePolymorphicRange {
            start: 0,
            count: 1,
            method_idx: 9,
            proto_idx: 7,
        };
        assert_eq!(operand(&insn).unwrap(), Some((Kind::Method, 9)));
    }

    #[test]
    fn index_shape_does_not_determine_pool_kind() {
        let mut insn = DecodedInstruction {
            offset: 0,
            opcode: 0x60,
            width: 4,
            operands: Operands::RegisterIndex { a: 0, index: 1 },
        };
        assert_eq!(operand(&insn).unwrap(), Some((Kind::Field, 1)));
        insn.opcode = 0x22;
        assert_eq!(operand(&insn).unwrap(), Some((Kind::Type, 1)));
        insn.opcode = 0x1a;
        assert_eq!(operand(&insn).unwrap(), None);
        insn.opcode = 0x22;
        insn.operands = Operands::None;
        assert!(operand(&insn).is_err());
    }
}

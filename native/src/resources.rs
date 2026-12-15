//! APK ResTable symbol inventory. Configuration selection is left to Android.
use crate::artifact::{Artifact, Snapshot};
use crate::manifest::{Pool, dword, part, word};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fmt::Write, io::Read};

struct Chunk<'a> {
    kind: usize,
    header: usize,
    bytes: &'a [u8],
}

impl<'a> Chunk<'a> {
    fn parse(data: &'a [u8]) -> Result<Self> {
        let kind = word(data, 0)?;
        let header = word(data, 2)?;
        let len = dword(data, 4)? as usize;
        ensure!(
            header >= 8 && header <= len && (header | len) & 3 == 0,
            "invalid resource chunk bounds"
        );
        Ok(Self {
            kind,
            header,
            bytes: part(data, 0, len)?,
        })
    }
    fn children(&self, mut visit: impl FnMut(usize, Chunk<'a>) -> Result<()>) -> Result<()> {
        let mut pos = self.header;
        while pos < self.bytes.len() {
            let child = Self::parse(&self.bytes[pos..])?;
            let start = pos;
            pos += child.bytes.len();
            visit(start, child)?;
        }
        Ok(())
    }
}

#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct Symbol {
    id: u32,
    package: String,
    kind: String,
    name: String,
}
struct Variant<'a> {
    config: &'a [u8],
    entry: &'a [u8],
}
type Symbols<'a> = BTreeMap<Symbol, Vec<Variant<'a>>>;

struct Table<'a> {
    symbols: Symbols<'a>,
    strings: Option<Pool<'a>>,
}

fn key_index(data: &[u8]) -> Result<u32> {
    let size = word(data, 0)?;
    let flags = word(data, 2)?;
    let key = dword(data, 4)?;
    if flags & 8 != 0 {
        ensure!(flags & 1 == 0, "invalid compact map entry");
        return Ok(size as u32);
    }
    ensure!(size >= 8 && size <= data.len(), "bad entry size");
    if flags & 1 != 0 {
        ensure!(
            size >= 16 && (dword(data, 12)? as usize) <= (data.len() - size) / 12,
            "truncated resource map"
        );
    } else {
        let value_size = word(data, size)?;
        ensure!(
            value_size >= 8 && value_size <= data.len() - size && data[size + 2] == 0,
            "invalid resource value"
        );
    }
    Ok(key)
}

// Sparse records carry an explicit entry id, while dense indexes use their slot.
fn entries<'a>(
    chunk: &Chunk<'a>,
    mut visit: impl FnMut(u32, u32, &'a [u8]) -> Result<()>,
) -> Result<()> {
    let data = chunk.bytes;
    let flags = data[9];
    ensure!(
        flags & !3 == 0 && word(data, 10)? == 0,
        "unsupported resource type flags"
    );
    let count = dword(data, 12)? as usize;
    let start = dword(data, 16)? as usize;
    let width = if flags == 2 { 2 } else { 4 };
    ensure!(
        count <= 65536
            && start >= chunk.header + count * width
            && start <= data.len()
            && start & 3 == 0,
        "invalid entry index"
    );
    let mut previous = None;
    for n in 0..count {
        let pos = chunk.header + n * width;
        let (entry, offset) = if flags & 1 != 0 {
            let id = word(data, pos)?;
            ensure!(previous.is_none_or(|p| id > p), "unordered sparse entries");
            previous = Some(id);
            (id, word(data, pos + 2)? * 4)
        } else if flags == 2 {
            let off = word(data, pos)?;
            if off == 0xffff {
                continue;
            }
            (n, off * 4)
        } else {
            let off = dword(data, pos)?;
            if off == u32::MAX {
                continue;
            }
            (n, off as usize)
        };
        ensure!(
            offset & 3 == 0 && offset < data.len() - start,
            "invalid resource entry offset"
        );
        let raw = &data[start + offset..];
        visit(entry as u32, key_index(raw)?, raw)?;
    }
    Ok(())
}

fn package<'a>(
    chunk: Chunk<'a>,
    prefix: &str,
    requested: Option<u32>,
    symbols: &mut Symbols<'a>,
) -> Result<()> {
    let data = chunk.bytes;
    ensure!(chunk.header >= 284, "truncated package");
    let pkg = dword(data, 8)?;
    let base = if chunk.header >= 288 {
        dword(data, 284)?
    } else {
        0
    };
    ensure!(
        pkg <= 255 && base <= 255,
        "invalid resource package or type offset"
    );
    let name = String::from_utf16(
        &data[12..268]
            .chunks_exact(2)
            .map(|p| u16::from_le_bytes([p[0], p[1]]))
            .take_while(|&v| v != 0)
            .collect::<Vec<_>>(),
    )?;
    let types_at = dword(data, 268)? as usize;
    let keys_at = dword(data, 276)? as usize;
    let (mut types, mut keys) = (None, None);
    chunk.children(|at, item| {
        if at == types_at || at == keys_at {
            ensure!(item.kind == 1, "invalid package string pool");
            if at == types_at {
                types = Some(Pool::parse(item.bytes, item.header)?);
            }
            if at == keys_at {
                keys = Some(Pool::parse(item.bytes, item.header)?);
            }
        }
        Ok(())
    })?;
    ensure!(
        (types_at == 0 || types.is_some()) && (keys_at == 0 || keys.is_some()),
        "symbol pool not found"
    );
    chunk.children(|_, item| {
        if item.kind != 0x201 {
            return Ok(());
        }
        let data = item.bytes;
        ensure!(item.header >= 24, "truncated resource type");
        let config_size = dword(data, 20)? as usize;
        ensure!(
            (4..=item.header - 20).contains(&config_size),
            "invalid resource configuration"
        );
        let config = &data[20..20 + config_size];
        let raw = data[8] as u32;
        ensure!(raw > 0 && raw + base <= 255, "invalid resource type ID");
        let kind = types
            .as_ref()
            .context("inherited type pool unsupported")?
            .get(raw - 1)?;
        let id = (pkg << 24) | ((raw + base) << 16);
        entries(&item, |index, key, entry| {
            if requested.is_some_and(|v| v != (id | index)) {
                return Ok(());
            }
            let symbol = keys
                .as_ref()
                .context("inherited key pool unsupported")?
                .get(key)?;
            if symbol.starts_with(prefix) || format!("{kind}/{symbol}").starts_with(prefix) {
                symbols
                    .entry(Symbol {
                        id: id | index,
                        package: name.clone(),
                        kind: kind.clone(),
                        name: symbol,
                    })
                    .or_default()
                    .push(Variant { config, entry });
            }
            Ok(())
        })
    })
}

fn configuration(config: &[u8]) -> Value {
    let mut hex = String::with_capacity(config.len() * 2);
    for b in config {
        write!(&mut hex, "{b:02x}").unwrap();
    }
    let field = |index| word(config, index).ok().filter(|v| *v != 0);
    json!({"raw_hex":hex,"default":config[4..].iter().all(|b|*b==0),"density":field(14),"sdk":field(24)})
}

fn table<'a>(bytes: &'a [u8], prefix: &str, requested: Option<u32>) -> Result<Table<'a>> {
    let root = Chunk::parse(bytes)?;
    ensure!(
        root.kind == 2 && root.header >= 12 && root.bytes.len() == bytes.len(),
        "invalid resource table"
    );
    let mut packages = 0;
    let mut symbols = Symbols::new();
    let mut strings = None;
    root.children(|_, child| {
        if child.kind == 0x200 {
            packages += 1;
            package(child, prefix, requested, &mut symbols)?;
        } else if child.kind == 1 && requested.is_some() {
            ensure!(strings.is_none(), "duplicate global resource string pool");
            strings = Some(Pool::parse(child.bytes, child.header)?);
        }
        Ok(())
    })?;
    ensure!(packages == dword(bytes, 8)?, "package count mismatch");
    Ok(Table { symbols, strings })
}

pub struct Inventory {
    digest: String,
    configs: Vec<Vec<u8>>,
    symbols: Vec<(Symbol, Vec<usize>)>,
}

impl Inventory {
    fn parse(bytes: &[u8]) -> Result<Self> {
        // A configuration is shared by many entries. Keep one binary copy, not
        // the whole inflated ARSC or the expanded JSON for every symbol.
        let mut configs = vec![];
        let mut ids = BTreeMap::new();
        let symbols = table(bytes, "", None)?
            .symbols
            .into_iter()
            .map(|(symbol, variants)| {
                let indices = variants
                    .into_iter()
                    .map(|v| {
                        *ids.entry(v.config).or_insert_with(|| {
                            configs.push(v.config.to_vec());
                            configs.len() - 1
                        })
                    })
                    .collect();
                (symbol, indices)
            })
            .collect();
        Ok(Self {
            digest: format!("{:x}", Sha256::digest(bytes)),
            configs,
            symbols,
        })
    }

    fn page(&self, prefix: &str, offset: usize, limit: usize) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let rows = self.symbols.iter().filter(|(s, _)| {
            s.name.starts_with(prefix)
                || s.kind.starts_with(prefix)
                || prefix
                    .strip_prefix(&s.kind)
                    .and_then(|p| p.strip_prefix('/'))
                    .is_some_and(|p| s.name.starts_with(p))
        });
        let total = if prefix.is_empty() {
            self.symbols.len()
        } else {
            rows.clone().count()
        };
        let items:Vec<_>=rows.skip(offset).take(limit).map(|(s,configs)|json!({
        "resource_id":format!("0x{:08x}",s.id),"id":s.id,"package_name":s.package,"type":s.kind,"name":s.name,
        "configuration_count":configs.len(),"configurations":configs.iter().map(|&i|configuration(&self.configs[i])).collect::<Vec<_>>()
    })).collect();
        let end = offset + items.len();
        Ok(
            json!({"scope":"apk_resource_symbols","table_sha256":self.digest,"items":items,"total":total,"offset":offset,"next_offset":(end<total).then_some(end)}),
        )
    }
}

#[cfg(test)]
fn inventory(bytes: &[u8], prefix: &str, offset: usize, limit: usize) -> Result<Value> {
    Inventory::parse(bytes)?.page(prefix, offset, limit)
}

fn scalar(kind: u8, data: u32, strings: Option<&Pool<'_>>) -> Result<Value> {
    let mut row = json!({"data_type":kind,"data":data,"supported":true});
    let (label, value) = match kind {
        0 => ("null", Value::Null),
        1 | 2 | 7 | 8 => {
            let label = match kind {
                1 => "reference",
                2 => "attribute",
                7 => "dynamic_reference",
                _ => "dynamic_attribute",
            };
            row["target_id"] = json!(format!("0x{data:08x}"));
            (label, json!(data))
        }
        3 => (
            "string",
            json!(strings.context("missing global value pool")?.get(data)?),
        ),
        4 => {
            let f = f32::from_bits(data);
            (
                "float",
                if f.is_finite() {
                    json!(f)
                } else {
                    json!(f.to_string())
                },
            )
        }
        5 | 6 => {
            // Android complex values: signed 24-bit mantissa and a 2-bit radix.
            let radix = (data >> 4) & 3;
            let number = ((data as i32) >> 8) as f64 / [1., 128., 32768., 8388608.][radix as usize];
            let unit = (data & 15) as usize;
            let units: &[&str] = if kind == 5 {
                &["px", "dp", "sp", "pt", "in", "mm"]
            } else {
                &["%", "%p"]
            };
            row["unit"] = json!(units.get(unit));
            if kind == 5 {
                ("dimension", json!(number))
            } else {
                ("fraction", json!(number * 100.))
            }
        }
        16 => ("integer", json!(data as i32)),
        17 => ("hex", json!(format!("0x{data:08x}"))),
        18 => ("boolean", json!(data != 0)),
        28..=31 => ("color", json!(format!("#{data:08x}"))),
        _ => {
            row["supported"] = json!(false);
            ("unknown", Value::Null)
        }
    };
    row["kind"] = json!(label);
    row["value"] = value;
    Ok(row)
}

fn configured_value(entry: &[u8], strings: Option<&Pool<'_>>) -> Result<Value> {
    // Bounds and value header layouts were validated by key_index.
    let flags = word(entry, 2)?;
    if flags & 1 != 0 {
        return Ok(
            json!({"kind":"compound","supported":false,"parent_id":format!("0x{:08x}",dword(entry,8)?),"member_count":dword(entry,12)?}),
        );
    }
    let pos = if flags & 8 != 0 { 0 } else { word(entry, 0)? };
    scalar(entry[pos + 3], dword(entry, pos + 4)?, strings)
}

fn values(bytes: &[u8], id: u32, offset: usize, limit: usize) -> Result<Value> {
    ensure!(limit > 0, "limit must be positive");
    let Table { symbols, strings } = table(bytes, "", Some(id))?;
    let total: usize = symbols.values().map(Vec::len).sum();
    let mut items = vec![];
    for (s, v) in symbols
        .iter()
        .flat_map(|(s, rows)| rows.iter().map(move |v| (s, v)))
        .skip(offset)
        .take(limit)
    {
        let mut row = configured_value(v.entry, strings.as_ref())?;
        row["configuration"] = configuration(v.config);
        row["package_name"] = json!(s.package);
        row["type"] = json!(s.kind);
        row["name"] = json!(s.name);
        items.push(row);
    }
    let end = offset + items.len();
    Ok(
        json!({"scope":"apk_resource_values","id":id,"resource_id":format!("0x{id:08x}"),
        "effective_configuration_selected":false,"references_resolved":false,
        "items":items,"offset":offset,"total":total,"next_offset":(end<total).then_some(end)}),
    )
}

impl Artifact {
    pub fn resources(&mut self, prefix: &str, offset: usize, limit: usize) -> Result<Value> {
        if self.symbols.is_none() {
            self.symbols = Some(Inventory::parse(&self.resource_table_bytes()?)?);
        }
        let mut page = self.symbols.as_ref().unwrap().page(prefix, offset, limit)?;
        page["artifact_sha256"] = json!(self.digest);
        Ok(page)
    }

    pub fn resource_values(&mut self, id: u32, offset: usize, limit: usize) -> Result<Value> {
        let bytes = self.resource_table_bytes()?;
        let mut page = values(&bytes, id, offset, limit)?;
        page["artifact_sha256"] = json!(self.digest);
        page["table_sha256"] = json!(format!("{:x}", Sha256::digest(&bytes)));
        Ok(page)
    }

    fn resource_table_bytes(&mut self) -> Result<Vec<u8>> {
        let Snapshot::Archive(zip) = &mut self.snapshot else {
            bail!("raw DEX has no resource table")
        };
        let f = zip.by_name("resources.arsc")?;
        let size = f.size();
        ensure!(
            f.is_file() && size <= self.max,
            "invalid or oversized resources.arsc"
        );
        let mut bytes = vec![];
        f.take(size.saturating_add(1)).read_to_end(&mut bytes)?;
        ensure!(bytes.len() as u64 == size, "resource table size mismatch");
        Ok(bytes)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn push(out: &mut Vec<u8>, words: &[u32]) {
        for word in words {
            out.extend_from_slice(&word.to_le_bytes());
        }
    }
    fn add_pool(out: &mut Vec<u8>, name: &[u8]) {
        let len = name.len() as u8;
        let size = (32 + name.len() + 3).next_multiple_of(4);
        let end = out.len() + size;
        push(out, &[0x001c0001, size as u32, 1, 0, 256, 32, 0, 0]);
        out.extend_from_slice(&[len, len]);
        out.extend_from_slice(name);
        out.resize(end, 0);
    }
    fn fixture() -> Vec<u8> {
        let mut p = vec![];
        push(&mut p, &[0x01200200, 0, 127]);
        p.resize(288, 0);
        p[268..272].copy_from_slice(&288u32.to_le_bytes());
        p[284] = 1;
        add_pool(&mut p, b"string");
        let keys = p.len() as u32;
        p[276..280].copy_from_slice(&keys.to_le_bytes());
        add_pool(&mut p, b"app_name");
        // Dense slot 1; sparse slot 1 with a different configuration.
        push(
            &mut p,
            &[
                0x00180201,
                48,
                1,
                2,
                32,
                4,
                u32::MAX,
                0,
                8,
                0,
                0x10000008,
                42,
            ],
        );
        push(
            &mut p,
            &[
                0x00240201, 48, 257, 1, 40, 16, 0, 0, 0x01400000, 1, 0x10080000, 43,
            ],
        );
        // 16-bit offsets, only slot zero defined.
        push(
            &mut p,
            &[0x00180201, 36, 513, 2, 28, 4, 0xffff0000, 0x10080000, 44],
        );
        let len = p.len() as u32;
        p[4..8].copy_from_slice(&len.to_le_bytes());
        let mut bytes = vec![];
        push(&mut bytes, &[0x000c0002, len + 12, 1]);
        bytes.extend(p);
        bytes
    }
    #[test]
    fn handles_three_index_formats_and_compact_values() -> Result<()> {
        let data = fixture();
        let first = inventory(&data, "app", 0, 1)?;
        assert_eq!(first["total"], 2);
        assert_eq!(first["next_offset"], 1);
        let second = inventory(&data, "string/app", 1, 1)?;
        let entry = &second["items"][0];
        assert_eq!(entry["resource_id"], "0x7f020001");
        assert_eq!(entry["configuration_count"], 2);
        assert_eq!(entry["configurations"][0]["default"], true);
        assert_eq!(entry["configurations"][1]["density"], 320);
        assert!(second["next_offset"].is_null());
        Ok(())
    }
    #[test]
    fn reads_dense_sparse_and_short_values_by_exact_id() -> Result<()> {
        let data = fixture();
        let first = values(&data, 0x7f020001, 0, 1)?;
        assert_eq!(first["total"], 2);
        assert_eq!(first["next_offset"], 1);
        assert_eq!(first["items"][0]["value"], 42);
        let second = values(&data, 0x7f020001, 1, 1)?;
        assert_eq!(second["items"][0]["value"], 43);
        assert_eq!(second["items"][0]["configuration"]["density"], 320);
        assert!(second["next_offset"].is_null());
        assert_eq!(values(&data, 0x7f020000, 0, 1)?["items"][0]["value"], 44);
        assert_eq!(values(&data, 0x7f010001, 0, 1)?["total"], 0);
        Ok(())
    }
    #[test]
    fn strings_references_and_compound_flags() -> Result<()> {
        let mut data = fixture();
        let pos = data.len() - 8;
        data[pos + 3] = 3;
        data[pos + 4..].fill(0);
        assert!(values(&data, 0x7f020000, 0, 1).is_err());
        add_pool(&mut data, b"Example");
        let len = data.len() as u32;
        data[4..8].copy_from_slice(&len.to_le_bytes());
        let row = values(&data, 0x7f020000, 0, 1)?;
        assert_eq!(row["items"][0]["value"], "Example");
        data[pos + 3] = 1;
        data[pos + 4..pos + 8].copy_from_slice(&0x7f020001u32.to_le_bytes());
        let row = values(&data, 0x7f020000, 0, 1)?;
        assert_eq!(row["items"][0]["target_id"], "0x7f020001");
        assert_eq!(row["references_resolved"], false);
        let mut entry = vec![];
        push(&mut entry, &[0x10010, 0, 0, 0]);
        key_index(&entry)?;
        let compound = configured_value(&entry, None)?;
        assert_eq!(compound["supported"], false);
        assert_eq!(compound["kind"], "compound");
        assert_eq!(scalar(5, 0x00000c01, None)?["value"], 12.0);
        assert_eq!(scalar(16, u32::MAX, None)?["value"], -1);
        Ok(())
    }
    #[test]
    fn rejects_invalid_sparse_offsets_and_truncated_input() {
        let mut data = fixture();
        let sparse = data.len() - 36 - 48;
        data[sparse + 38] = 2;
        assert!(inventory(&data, "", 0, 4).is_err());
        data.truncate(14);
        assert!(inventory(&data, "", 0, 4).is_err());
    }
}

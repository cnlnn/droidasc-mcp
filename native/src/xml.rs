//! Binary Android XML event pages, without inflating layouts or resolving resources.
use crate::artifact::{Artifact, Snapshot};
use crate::manifest::{NONE, Pool, dword, part, word};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, io::Read};

fn optional(pool: &Pool<'_>, id: u32) -> Result<Option<String>> {
    (id != NONE).then(|| pool.get(id)).transpose()
}

// Render expanded names with stable prefixes. Never splice unvalidated pool
// names into XML markup or treat a literal attribute as already escaped.
pub(crate) fn document(events: &Value) -> Result<String> {
    fn escape(s: &str) -> Result<String> {
        ensure!(s.chars().all(|c|matches!(c,'\t'|'\n'|'\r'|' '..='\u{d7ff}'|'\u{e000}'..='\u{fffd}'|'\u{10000}'..='\u{10ffff}')), "invalid XML character");
        Ok(s.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
            .replace('"', "&quot;")
            .replace('\n', "&#10;")
            .replace('\r', "&#13;")
            .replace('\t', "&#9;"))
    }
    let mut namespaces = BTreeMap::new();
    let mut name = |s: &str| -> Result<String> {
        let (uri, local) = if let Some(rest) = s.strip_prefix('{') {
            rest.rsplit_once('}').context("invalid namespace")?
        } else if let Some(local) = s.strip_prefix("android:") {
            ("http://schemas.android.com/apk/res/android", local)
        } else {
            ("", s)
        };
        ensure!(
            local.starts_with(|c: char| c == '_' || c.is_alphabetic())
                && local
                    .chars()
                    .all(|c| c.is_alphanumeric() || matches!(c, '_' | '.' | '-')),
            "invalid XML name"
        );
        if uri.is_empty() {
            return Ok(local.to_string());
        }
        if uri == "http://www.w3.org/XML/1998/namespace" {
            return Ok(format!("xml:{local}"));
        }
        let count = namespaces.len();
        let prefix = namespaces.entry(uri.to_string()).or_insert_with(|| {
            if uri == "http://schemas.android.com/apk/res/android" {
                "android".into()
            } else {
                format!("ns{count}")
            }
        });
        Ok(format!("{prefix}:{local}"))
    };
    let mut text = String::new();
    let mut insert = None;
    for row in events["items"].as_array().context("missing XML events")? {
        match row["kind"].as_str() {
            Some("start_element") => {
                text.push('<');
                text.push_str(&name(row["name"].as_str().context("expected XML name")?)?);
                insert.get_or_insert(text.len());
                for (k, v) in row["attributes"]
                    .as_object()
                    .context("expected attributes")?
                {
                    let rendered = match v["raw"].as_str().or_else(|| v["value"].as_str()) {
                        Some(s) => s.to_string(),
                        None if v["value"].is_null() => format!(
                            "0x{:08x}",
                            v["data"].as_u64().context("invalid typed data")?
                        ),
                        None => v["value"].to_string(),
                    };
                    text.push_str(&format!(" {}=\"{}\"", name(k)?, escape(&rendered)?));
                }
                text.push('>');
            }
            Some("end_element") => text.push_str(&format!(
                "</{}>",
                name(row["name"].as_str().context("expected XML name")?)?
            )),
            Some("text") => text.push_str(&escape(row["text"].as_str().context("missing text")?)?),
            _ => {}
        }
    }
    let mut declarations = String::new();
    for (uri, prefix) in namespaces {
        declarations.push_str(&format!(" xmlns:{prefix}=\"{}\"", escape(&uri)?));
    }
    text.insert_str(insert.context("missing root")?, &declarations);
    Ok(text)
}

fn events(data: &[u8], offset: usize, limit: usize) -> Result<Value> {
    ensure!(limit > 0, "limit must be positive");
    ensure!(
        word(data, 0)? == 3 && dword(data, 4)? as usize == data.len(),
        "expected Android binary XML"
    );
    let mut pos = word(data, 2)?;
    ensure!(pos >= 8 && pos <= data.len(), "invalid XML header");
    let mut pool = None;
    let mut stack: Vec<(String, usize)> = vec![];
    let mut bindings = BTreeMap::new();
    let mut root = None;
    let mut total = 0usize;
    let mut elements = 0usize;
    let mut items = vec![];
    let mut has_map = false;
    while pos < data.len() {
        let start = pos;
        let rest = &data[pos..];
        let kind = word(rest, 0)?;
        let header = word(rest, 2)?;
        let len = dword(rest, 4)? as usize;
        ensure!(
            header >= 8 && header <= len && (header | len) & 3 == 0,
            "invalid XML chunk"
        );
        let chunk = part(rest, 0, len)?;
        pos += len;
        if kind == 1 {
            ensure!(pool.is_none(), "duplicate string pool");
            pool = Some(Pool::parse(chunk, header)?);
            continue;
        }
        let strings = pool.as_ref().context("missing binary XML string pool")?;
        if kind == 0x180 {
            ensure!(total == 0 && !has_map, "misplaced resource map");
            has_map = true;
            continue;
        }
        ensure!(header >= 16, "invalid XML node header");
        let ext = &chunk[header..];
        let mut depth = stack.len();
        let mut parent = stack.last().map(|item| item.1);
        let mut row = match kind {
            0x100 | 0x101 => {
                let prefix = optional(strings, dword(ext, 0)?)?.unwrap_or_default();
                let uri = strings.get(dword(ext, 4)?)?;
                let key = (depth, prefix.clone());
                let label = if kind == 0x100 {
                    ensure!(
                        root.is_none() || !stack.is_empty(),
                        "namespace outside root"
                    );
                    ensure!(
                        bindings.insert(key, uri.clone()).is_none(),
                        "duplicate namespace binding"
                    );
                    "start_namespace"
                } else {
                    ensure!(
                        bindings.remove(&key).as_ref() == Some(&uri),
                        "unmatched namespace end"
                    );
                    "end_namespace"
                };
                json!({"kind":label,"prefix":prefix,"namespace":uri})
            }
            0x102 => {
                let name = strings.name(ext)?;
                if depth == 0 {
                    ensure!(root.is_none(), "multiple XML roots");
                    root = Some(name.clone());
                }
                let attrs = strings.attributes(ext)?;
                stack.push((name.clone(), total));
                elements += 1;
                json!({"kind":"start_element","name":name,"namespace":optional(strings,dword(ext,0)?)?,"attributes":attrs})
            }
            0x103 => {
                let name = strings.name(ext)?;
                let (opening, index) = stack.pop().context("unexpected end tag")?;
                ensure!(name == opening, "mismatched XML tags");
                depth = stack.len();
                parent = stack.last().map(|item| item.1);
                json!({"kind":"end_element","name":name,"namespace":optional(strings,dword(ext,0)?)?,"start_index":index})
            }
            0x104 => {
                ensure!(
                    depth > 0 && ext.len() >= 12 && word(ext, 4)? == 8,
                    "invalid XML text"
                );
                json!({"kind":"text","text":strings.get(dword(ext,0)?)?,"type":ext[7],"data":dword(ext,8)?})
            }
            _ => bail!("unsupported XML chunk {kind:#x}"),
        };
        // Keep validating through EOF before publishing even the first page.
        if total >= offset && items.len() < limit {
            row["depth"] = json!(depth);
            row["index"] = json!(total);
            row["parent_index"] = json!(parent);
            row["line"] = json!(dword(chunk, 8)?);
            row["chunk_offset"] = json!(start);
            items.push(row);
        }
        total += 1;
    }
    ensure!(
        root.is_some() && stack.is_empty() && bindings.is_empty(),
        "incomplete XML document"
    );
    let end = offset + items.len();
    Ok(
        json!({"scope":"apk_binary_xml_events","root_name":root,"resource_values_resolved":false,
        "element_count":elements,"offset":offset,"total":total,"next_offset":(end<total).then_some(end),"items":items}),
    )
}

impl Artifact {
    pub fn resource_xml(&mut self, path: &str, offset: usize, limit: usize) -> Result<Value> {
        let Snapshot::Archive(zip) = &mut self.snapshot else {
            bail!("raw DEX has no XML entries")
        };
        let file = zip.by_name(path)?;
        let size = file.size();
        ensure!(
            file.is_file() && size <= self.max,
            "invalid or oversized XML entry"
        );
        let mut data = vec![];
        file.take(size.saturating_add(1)).read_to_end(&mut data)?;
        ensure!(data.len() as u64 == size, "XML entry size mismatch");
        let mut result = events(&data, offset, limit)?;
        result["path"] = json!(path);
        result["entry_sha256"] = json!(format!("{:x}", Sha256::digest(&data)));
        result["artifact_sha256"] = json!(self.digest);
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn words(out: &mut Vec<u8>, data: &[u32]) {
        for n in data {
            out.extend_from_slice(&n.to_le_bytes());
        }
    }
    fn node(out: &mut Vec<u8>, kind: u32, extra: &[u32]) {
        words(
            out,
            &[(16 << 16) | kind, 16 + extra.len() as u32 * 4, 12, NONE],
        );
        words(out, extra);
    }
    fn xml() -> Vec<u8> {
        let names = ["x", "urn:demo", "view", "title", "value", "child", "café"];
        let mut data = vec![];
        let count = names.len() as u32;
        words(
            &mut data,
            &[
                0x00080003,
                0,
                0x001c0001,
                0,
                count,
                0,
                256,
                28 + count * 4,
                0,
            ],
        );
        let mut text = vec![];
        for name in names {
            words(&mut data, &[text.len() as u32]);
            text.extend([name.encode_utf16().count() as u8, name.len() as u8]);
            text.extend_from_slice(name.as_bytes());
            text.push(0);
        }
        data.extend(text);
        data.resize(data.len().next_multiple_of(4), 0);
        let pool_size = data.len() as u32 - 8;
        data[12..16].copy_from_slice(&pool_size.to_le_bytes());
        node(&mut data, 0x100, &[0, 1]);
        node(
            &mut data,
            0x102,
            &[NONE, 2, 0x00140014, 1, 0, 1, 3, 4, 0x03000008, 4],
        );
        node(&mut data, 0x102, &[1, 5, 0x00140014, 0, 0]);
        node(&mut data, 0x104, &[6, 0x03000008, 6]);
        node(&mut data, 0x103, &[1, 5]);
        node(&mut data, 0x103, &[NONE, 2]);
        node(&mut data, 0x101, &[0, 1]);
        let size = data.len() as u32;
        data[4..8].copy_from_slice(&size.to_le_bytes());
        data
    }
    #[test]
    fn namespace_and_parent_indexes_span_pages() -> Result<()> {
        let data = xml();
        let page = events(&data, 0, 2)?;
        assert_eq!(page["element_count"], 2);
        assert_eq!(page["total"], 7);
        assert_eq!(page["items"][0]["namespace"], "urn:demo");
        assert_eq!(
            page["items"][1]["attributes"]["{urn:demo}title"]["value"],
            "value"
        );
        assert_eq!(page["next_offset"], 2);
        let tail = events(&data, 2, 5)?;
        assert!(tail["next_offset"].is_null());
        assert_eq!(tail["items"][0]["parent_index"], 1);
        assert_eq!(tail["items"][1]["text"], "café");
        assert_eq!(tail["items"][1]["depth"], 2);
        assert_eq!(tail["items"][2]["start_index"], 2);
        Ok(())
    }
    #[test]
    fn validates_tail_before_first_page() {
        let mut data = xml();
        let end_tag = data.len() - 28;
        data[end_tag] = 5;
        assert!(events(&data, 0, 1).is_err());
        assert!(events(b"<view/>", 0, 1).is_err());
    }
}

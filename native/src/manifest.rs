//! Static APK declarations only. Never substitute Android runtime defaults or resource values.
use crate::artifact::{Artifact, Snapshot};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::io::Read;

const ANDROID: &str = "http://schemas.android.com/apk/res/android";
pub(crate) const NONE: u32 = u32::MAX;

pub(crate) fn part(data: &[u8], start: usize, size: usize) -> Result<&[u8]> {
    data.get(start..)
        .and_then(|p| p.get(..size))
        .context("truncated Android binary chunk")
}

pub(crate) fn word(data: &[u8], start: usize) -> Result<usize> {
    Ok(u16::from_le_bytes(part(data, start, 2)?.try_into()?) as usize)
}

pub(crate) fn dword(data: &[u8], start: usize) -> Result<u32> {
    Ok(u32::from_le_bytes(part(data, start, 4)?.try_into()?))
}

fn length8(data: &[u8], pos: &mut usize) -> Result<usize> {
    let first = *data.get(*pos).context("missing string length")? as usize;
    *pos += 1;
    if first < 128 {
        return Ok(first);
    }
    let next = *data.get(*pos).context("short string length")? as usize;
    *pos += 1;
    Ok(((first & 127) << 8) | next)
}

pub(crate) struct Pool<'a> {
    offsets: &'a [u8],
    data: &'a [u8],
    utf8: bool,
}

impl<'a> Pool<'a> {
    pub(crate) fn parse(chunk: &'a [u8], header: usize) -> Result<Self> {
        ensure!(header >= 28, "invalid string pool");
        let count = dword(chunk, 8)? as usize;
        let styles = dword(chunk, 12)? as usize;
        let start = dword(chunk, 20)? as usize;
        let end = match dword(chunk, 24)? {
            0 => chunk.len(),
            v => v as usize,
        };
        let index_len = count
            .checked_add(styles)
            .and_then(|n| n.checked_mul(4))
            .context("overflow in string index")?;
        ensure!(
            start >= header && index_len <= start - header && start <= end && end <= chunk.len(),
            "invalid string pool bounds"
        );
        Ok(Self {
            offsets: part(chunk, header, count * 4)?,
            data: &chunk[start..end],
            utf8: dword(chunk, 16)? & 256 != 0,
        })
    }
    pub(crate) fn get(&self, index: u32) -> Result<String> {
        let index = index as usize;
        ensure!(index < self.offsets.len() / 4, "invalid AXML string index");
        let raw = self
            .data
            .get(dword(self.offsets, index * 4)? as usize..)
            .context("invalid AXML string offset")?;
        if self.utf8 {
            let mut pos = 0;
            let _ = length8(raw, &mut pos)?;
            let len = length8(raw, &mut pos)?;
            ensure!(raw.get(pos + len) == Some(&0), "unterminated UTF-8");
            Ok(std::str::from_utf8(part(raw, pos, len)?)?.to_owned())
        } else {
            let first = word(raw, 0)?;
            let (pos, len) = if first & 0x8000 == 0 {
                (2, first)
            } else {
                (4, ((first & 0x7fff) << 16) | word(raw, 2)?)
            };
            let bytes = part(
                raw,
                pos,
                len.checked_mul(2).context("UTF-16 length overflow")?,
            )?;
            ensure!(word(raw, pos + bytes.len())? == 0, "unterminated UTF-16");
            Ok(String::from_utf16(
                &bytes
                    .chunks_exact(2)
                    .map(|p| u16::from_le_bytes([p[0], p[1]]))
                    .collect::<Vec<_>>(),
            )?)
        }
    }
    pub(crate) fn name(&self, raw: &[u8]) -> Result<String> {
        let name = self.get(dword(raw, 4)?)?;
        ensure!(
            !name.is_empty() && !name.contains([':', '{', '}']),
            "invalid XML local name"
        );
        let ns = dword(raw, 0)?;
        if ns == NONE {
            return Ok(name);
        }
        let uri = self.get(ns)?;
        Ok(if uri == ANDROID {
            format!("android:{name}")
        } else {
            format!("{{{uri}}}{name}")
        })
    }
    pub(crate) fn attributes(&self, ext: &[u8]) -> Result<Value> {
        let start = word(ext, 8)?;
        let stride = word(ext, 10)?;
        let count = word(ext, 12)?;
        ensure!(start >= 20 && stride >= 20, "invalid attribute layout");
        let mut attrs = json!({});
        for attr in part(ext, start, count * stride)?.chunks_exact(stride) {
            let name = self.name(attr)?;
            ensure!(attrs.get(&name).is_none(), "duplicate attribute {name}");
            let raw = dword(attr, 8)?;
            let kind = attr[15];
            let data = dword(attr, 16)?;
            ensure!(word(attr, 12)? == 8, "invalid typed value");
            let value = match kind {
                3 => json!(self.get(data)?),
                16 | 17 => json!(data),
                18 => json!(data != 0),
                1 | 7 => json!(format!("@0x{data:08x}")),
                2 | 8 => json!(format!("?0x{data:08x}")),
                _ => Value::Null,
            };
            let literal = if raw == NONE {
                None
            } else {
                Some(self.get(raw)?)
            };
            attrs[name] = json!({"raw":literal,"type":kind,"data":data,"value":value});
        }
        Ok(attrs)
    }
}

fn qualify(package: &str, name: &Value) -> Value {
    match name.as_str() {
        Some(s) if !package.is_empty() && s.starts_with('.') => json!(format!("{package}{s}")),
        Some(s)
            if !package.is_empty()
                && !s.is_empty()
                && !s.contains('.')
                && !s.starts_with(['@', '?']) =>
        {
            json!(format!("{package}.{s}"))
        }
        _ => name.clone(),
    }
}

fn decode(bytes: &[u8]) -> Result<Value> {
    ensure!(
        word(bytes, 0)? == 3 && dword(bytes, 4)? as usize == bytes.len(),
        "expected APK binary XML"
    );
    let mut pos = word(bytes, 2)?;
    ensure!(pos >= 8 && pos <= bytes.len(), "invalid AXML header");
    let mut pool = None;
    let mut stack: Vec<String> = vec![];
    let mut result = json!({"scope":"apk_static_declarations","resource_values_resolved":false});
    let mut requested = vec![];
    let mut declared = vec![];
    let mut permissions = vec![];
    let mut components = vec![];
    while pos < bytes.len() {
        let rest = &bytes[pos..];
        let kind = word(rest, 0)?;
        let header = word(rest, 2)?;
        let size = dword(rest, 4)? as usize;
        ensure!(header >= 8 && header <= size, "invalid AXML chunk size");
        let chunk = part(rest, 0, size)?;
        pos += size;
        match kind {
            1 => {
                ensure!(pool.is_none(), "multiple string pools");
                pool = Some(Pool::parse(chunk, header)?);
            }
            0x100 | 0x101 | 0x104 | 0x180 => continue,
            0x102 | 0x103 => {
                ensure!(header >= 16, "invalid AXML node");
                let strings = pool.as_ref().context("missing string pool")?;
                let ext = &chunk[header..];
                let tag = strings.name(ext)?;
                if kind == 0x103 {
                    ensure!(stack.pop().as_ref() == Some(&tag), "unmatched end element");
                    continue;
                }
                let attrs = strings.attributes(ext)?;
                let line = dword(chunk, 8)?;
                let name = &attrs["android:name"]["value"];
                let parent = stack.last().map(String::as_str);
                match (stack.len(), parent, tag.as_str()) {
                    (0, None, "manifest") if result.get("attributes").is_none() => {
                        result["package_name"] = attrs["package"]["value"].clone();
                        result["version_code"] = attrs["android:versionCode"]["value"].clone();
                        result["version_name"] = attrs["android:versionName"]["value"].clone();
                        result["attributes"] = attrs;
                    }
                    (0, _, _) => bail!("invalid manifest root"),
                    (1, Some("manifest"), "uses-sdk") => {
                        result["min_sdk"] = attrs["android:minSdkVersion"]["value"].clone();
                        result["target_sdk"] = attrs["android:targetSdkVersion"]["value"].clone();
                        result["max_sdk"] = attrs["android:maxSdkVersion"]["value"].clone();
                        result["sdk_attributes"] = attrs;
                    }
                    (
                        1,
                        Some("manifest"),
                        "uses-permission" | "uses-permission-sdk-23" | "uses-permission-sdk-m",
                    ) => {
                        if !name.is_null() {
                            permissions.push(name.clone());
                        }
                        requested
                            .push(json!({"name":name,"kind":tag,"line":line,"attributes":attrs}));
                    }
                    (1, Some("manifest"), "permission") => {
                        declared.push(json!({"name":name,"line":line,"attributes":attrs}))
                    }
                    (1, Some("manifest"), "application") => {
                        result["application_attributes"] = attrs
                    }
                    (
                        2,
                        Some("application"),
                        "activity" | "activity-alias" | "provider" | "service" | "receiver",
                    ) => {
                        let package = result["package_name"].as_str().unwrap_or_default();
                        components.push(json!({"kind":tag,"name":qualify(package,name),"line":line,
                            "exported":attrs["android:exported"]["value"],"enabled":attrs["android:enabled"]["value"],
                            "permission":attrs["android:permission"]["value"],
                            "target_activity":qualify(package,&attrs["android:targetActivity"]["value"]),"attributes":attrs}));
                    }
                    _ => {}
                }
                stack.push(tag);
            }
            _ => bail!("unsupported AXML chunk {kind:#x}"),
        }
    }
    ensure!(
        stack.is_empty() && result.get("attributes").is_some(),
        "incomplete manifest"
    );
    result["component_count"] = json!(components.len());
    result["components"] = Value::Array(components);
    result["requested_permissions"] = Value::Array(requested);
    result["permissions"] = Value::Array(permissions);
    result["declared_permissions"] = Value::Array(declared);
    Ok(result)
}

impl Artifact {
    pub fn manifest(&mut self) -> Result<Value> {
        let Snapshot::Archive(zip) = &mut self.snapshot else {
            bail!("raw DEX has no manifest")
        };
        let file = zip.by_name("AndroidManifest.xml")?;
        let size = file.size();
        ensure!(
            file.is_file() && size <= self.max,
            "invalid or oversized manifest"
        );
        let mut bytes = vec![];
        file.take(size.saturating_add(1)).read_to_end(&mut bytes)?;
        ensure!(bytes.len() as u64 == size, "manifest size mismatch");
        let mut result = decode(&bytes)?;
        result["artifact_sha256"] = json!(self.digest);
        result["manifest_sha256"] = json!(format!("{:x}", Sha256::digest(&bytes)));
        result["entry"] = json!("AndroidManifest.xml");
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn words(out: &mut Vec<u8>, values: &[u32]) {
        for v in values {
            out.extend_from_slice(&v.to_le_bytes());
        }
    }

    fn element(out: &mut Vec<u8>, tag: u32, attrs: &[[u32; 5]]) {
        words(
            out,
            &[
                0x00100102,
                36 + attrs.len() as u32 * 20,
                7,
                NONE,
                NONE,
                tag,
                0x00140014,
                attrs.len() as u32,
                0,
            ],
        );
        for attr in attrs {
            words(out, attr);
        }
    }

    fn end(out: &mut Vec<u8>, tag: u32) {
        words(out, &[0x00100103, 24, 7, NONE, NONE, tag]);
    }

    fn fixture(utf8: bool) -> Vec<u8> {
        let strings = [
            "manifest",
            "package",
            "org.demo",
            ANDROID,
            "application",
            "activity-alias",
            "name",
            ".Alias",
            "targetActivity",
            "Main",
            "exported",
            "uses-permission-sdk-23",
            "demo.permission",
            "uses-sdk",
            "minSdkVersion",
            "enabled",
        ];
        let mut xml = vec![];
        words(&mut xml, &[0x00080003, 0]);
        let n = strings.len() as u32;
        words(
            &mut xml,
            &[
                0x001c0001,
                0,
                n,
                0,
                if utf8 { 256 } else { 0 },
                28 + n * 4,
                0,
            ],
        );
        let mut data = vec![];
        for s in strings {
            words(&mut xml, &[data.len() as u32]);
            if utf8 {
                data.extend_from_slice(&[s.len() as u8, s.len() as u8]);
                data.extend_from_slice(s.as_bytes());
                data.push(0);
            } else {
                data.extend_from_slice(&(s.len() as u16).to_le_bytes());
                for unit in s.encode_utf16().chain([0]) {
                    data.extend_from_slice(&unit.to_le_bytes());
                }
            }
        }
        xml.extend(data);
        while !xml.len().is_multiple_of(4) {
            xml.push(0);
        }
        let pool_size = xml.len() as u32 - 8;
        xml[12..16].copy_from_slice(&pool_size.to_le_bytes());
        element(&mut xml, 0, &[[NONE, 1, 2, 0x03000008, 2]]);
        element(&mut xml, 13, &[[3, 14, NONE, 0x10000008, 23]]);
        end(&mut xml, 13);
        element(&mut xml, 11, &[[3, 6, 12, 0x03000008, 12]]);
        end(&mut xml, 11);
        element(&mut xml, 4, &[]);
        element(
            &mut xml,
            5,
            &[
                [3, 6, 7, 0x03000008, 7],
                [3, 8, 9, 0x03000008, 9],
                [3, 10, NONE, 0x12000008, 0],
                [3, 15, NONE, 0x01000008, 0x7f000001],
            ],
        );
        for tag in [5, 4, 0] {
            end(&mut xml, tag);
        }
        let size = xml.len() as u32;
        xml[4..8].copy_from_slice(&size.to_le_bytes());
        xml
    }

    #[test]
    fn static_alias_and_resource_values() -> Result<()> {
        for utf8 in [true, false] {
            let m = decode(&fixture(utf8))?;
            assert_eq!(m["package_name"], "org.demo");
            assert_eq!(m["min_sdk"], 23);
            assert_eq!(
                m["requested_permissions"][0]["kind"],
                "uses-permission-sdk-23"
            );
            let c = &m["components"][0];
            assert_eq!(c["name"], "org.demo.Alias");
            assert_eq!(c["target_activity"], "org.demo.Main");
            assert_eq!(c["exported"], false);
            assert_eq!(c["enabled"], "@0x7f000001");
            assert_eq!(c["attributes"]["android:name"]["raw"], ".Alias");
        }
        Ok(())
    }

    #[test]
    fn reject_truncated_and_zero_size_chunks() {
        let mut data = fixture(false);
        for n in 8..data.len() {
            data[4..8].copy_from_slice(&(n as u32).to_le_bytes());
            assert!(decode(&data[..n]).is_err());
        }
        let mut data = fixture(true);
        data[12..16].fill(0);
        assert!(decode(&data).is_err());
    }
}

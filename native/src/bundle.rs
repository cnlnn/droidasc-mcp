//! Direct module manifests encoded as AAPT2 Resources.proto XmlNode messages.
use crate::artifact::{Artifact, Snapshot};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::io::Read;

const ANDROID: &str = "http://schemas.android.com/apk/res/android";
const SUFFIX: &str = "/manifest/AndroidManifest.xml";

fn varint(data: &mut &[u8]) -> Result<u64> {
    let mut n = 0;
    for shift in (0..64).step_by(7) {
        let (&byte, rest) = data.split_first().context("short protobuf varint")?;
        *data = rest;
        ensure!(shift != 63 || byte <= 1, "varint overflow");
        n |= u64::from(byte & 127) << shift;
        if byte < 128 {
            return Ok(n);
        }
    }
    bail!("invalid varint")
}

enum Field<'a> {
    Number(u64),
    Bytes(&'a [u8]),
    Fixed,
}
struct Message<'a>(Vec<(u32, Field<'a>)>);
impl<'a> Message<'a> {
    fn parse(mut data: &'a [u8]) -> Result<Self> {
        let mut fields = vec![];
        while !data.is_empty() {
            let tag = u32::try_from(varint(&mut data)?)?;
            let key = tag >> 3;
            ensure!(key > 0, "invalid protobuf tag");
            let wire = tag & 7;
            let field = if wire == 0 {
                Field::Number(varint(&mut data)?)
            } else {
                let len = match wire {
                    1 => 8,
                    2 => usize::try_from(varint(&mut data)?)?,
                    5 => 4,
                    _ => bail!("unknown protobuf wire type"),
                };
                let (bytes, rest) = data
                    .split_at_checked(len)
                    .context("truncated protobuf field")?;
                data = rest;
                if wire == 2 {
                    Field::Bytes(bytes)
                } else {
                    Field::Fixed
                }
            };
            fields.push((key, field));
        }
        Ok(Self(fields))
    }
    fn field(&self, key: u32) -> Result<Option<&Field<'a>>> {
        let mut found = self.0.iter().filter(|(k, _)| *k == key);
        let first = found.next();
        ensure!(found.next().is_none(), "duplicate singular protobuf field");
        Ok(first.map(|(_, f)| f))
    }
    fn bytes(&self, key: u32) -> Result<Option<&'a [u8]>> {
        match self.field(key)? {
            Some(Field::Bytes(s)) => Ok(Some(s)),
            None => Ok(None),
            _ => bail!("expected embedded protobuf field"),
        }
    }
    fn text(&self, key: u32) -> Result<&'a str> {
        Ok(std::str::from_utf8(self.bytes(key)?.unwrap_or_default())?)
    }
    fn number(&self, key: u32) -> Result<Option<u64>> {
        match self.field(key)? {
            Some(Field::Number(n)) => Ok(Some(*n)),
            None => Ok(None),
            _ => bail!("expected numeric protobuf field"),
        }
    }
    fn repeated(&self, key: u32) -> impl DoubleEndedIterator<Item = Result<&'a [u8]>> + '_ {
        self.0
            .iter()
            .filter(move |(k, _)| *k == key)
            .map(|(_, field)| {
                if let Field::Bytes(bytes) = field {
                    Ok(*bytes)
                } else {
                    bail!("expected repeated embedded message")
                }
            })
    }
    fn variant(&self, last: u32) -> Result<u32> {
        let mut options = self.0.iter().filter(|(k, _)| *k <= last);
        let first = options.next().context("missing compiled value")?.0;
        ensure!(options.next().is_none(), "ambiguous compiled value");
        Ok(first)
    }
}

fn compiled(bytes: &[u8]) -> Result<Value> {
    let item = Message::parse(bytes)?;
    let kind = item.variant(7)?;
    let payload = Message::parse(item.bytes(kind)?.context("missing value")?)?;
    Ok(match kind {
        1 => {
            let id = u32::try_from(payload.number(2)?.unwrap_or_default())?;
            let sigil = match payload.number(1)?.unwrap_or_default() {
                0 => "@",
                1 => "?",
                _ => bail!("invalid reference kind"),
            };
            let name = payload.text(3)?;
            if id != 0 {
                json!(format!("{sigil}0x{id:08x}"))
            } else if !name.is_empty() {
                json!(format!("{sigil}{name}"))
            } else {
                json!("@null")
            }
        }
        2 | 3 => json!(payload.text(1)?),
        7 => match payload.variant(14)? {
            1 => json!("@null"),
            2 => json!("@empty"),
            6 => json!(payload.number(6)?.unwrap() as i32),
            7 => json!(u32::try_from(payload.number(7)?.unwrap())?),
            8 => match payload.number(8)? {
                Some(0) => json!(false),
                Some(1) => json!(true),
                _ => bail!("invalid compiled boolean"),
            },
            _ => Value::Null,
        },
        _ => Value::Null,
    })
}

fn local_name(s: &str) -> Result<&str> {
    ensure!(
        !s.is_empty() && !s.contains([':', '{', '}']),
        "invalid XML local name"
    );
    Ok(s)
}
fn attributes(element: &Message<'_>) -> Result<Value> {
    let mut attrs = json!({});
    for rec in element.repeated(4) {
        let attr = Message::parse(rec?)?;
        let name = local_name(attr.text(2)?)?;
        let key = match attr.text(1)? {
            "" => name.to_owned(),
            ANDROID => format!("android:{name}"),
            uri => format!("{{{uri}}}{name}"),
        };
        ensure!(attrs.get(&key).is_none(), "duplicate AAB attribute");
        let raw = attr.bytes(3)?.map(std::str::from_utf8).transpose()?;
        let item = attr.bytes(6)?;
        let typed = item.map(compiled).transpose()?.unwrap_or_default();
        let value = if !typed.is_null() { typed } else { json!(raw) };
        attrs[key] = json!({"raw":raw,"value":value,"compiled":item.is_some(),"resource_id":attr.number(5)?});
    }
    Ok(attrs)
}

fn qualify(package: &str, value: &Value) -> Value {
    match value.as_str() {
        Some(s) if !package.is_empty() && s.starts_with('.') => json!(format!("{package}{s}")),
        Some(s)
            if !package.is_empty()
                && !s.is_empty()
                && !s.contains('.')
                && !s.starts_with(['@', '?']) =>
        {
            json!(format!("{package}.{s}"))
        }
        _ => value.clone(),
    }
}
fn flag(value: &Value) -> Value {
    match value.as_str() {
        Some("true") => json!(true),
        Some("false") => json!(false),
        _ => json!(value.as_bool()),
    }
}

fn decode(data: &[u8]) -> Result<Value> {
    let mut stack = vec![(data, 0usize, "")];
    let mut result = json!({"scope":"aab_module_static_declarations","xml_format":"aapt2_protobuf_xml","resource_values_resolved":false,"modules_merged":false});
    let mut components = vec![];
    let mut permissions = vec![];
    while let Some((record, depth, parent)) = stack.pop() {
        let node = Message::parse(record)?;
        let Some(element) = node.bytes(1)? else {
            ensure!(depth > 0 && node.bytes(2)?.is_some(), "invalid text node");
            node.text(2)?;
            continue;
        };
        ensure!(node.field(2)?.is_none(), "ambiguous XML node");
        let line = node
            .bytes(3)?
            .map(|p| Message::parse(p)?.number(1))
            .transpose()?
            .flatten();
        let element = Message::parse(element)?;
        let local = local_name(element.text(3)?)?;
        let tag = if element.text(2)?.is_empty() {
            local
        } else {
            ""
        };
        let attrs = attributes(&element)?;
        match (depth, parent, tag) {
            (0, _, "manifest") => {
                result["package_name"] = attrs["package"]["value"].clone();
                result["version_name"] = attrs["android:versionName"]["value"].clone();
                result["version_code"] = attrs["android:versionCode"]["value"].clone();
                result["attributes"] = attrs;
            }
            (0, _, _) => bail!("expected AAPT2 manifest root"),
            (1, "manifest", "application") => result["application_attributes"] = attrs,
            (1, "manifest", "uses-sdk") => {
                result["min_sdk"] = attrs["android:minSdkVersion"]["value"].clone();
                result["target_sdk"] = attrs["android:targetSdkVersion"]["value"].clone();
                result["sdk_attributes"] = attrs;
            }
            (
                1,
                "manifest",
                "uses-permission" | "uses-permission-sdk-23" | "uses-permission-sdk-m",
            ) => {
                permissions.push(json!({"name":attrs["android:name"]["value"],"kind":tag,"line":line,"attributes":attrs}));
            }
            (
                2,
                "application",
                "activity" | "activity-alias" | "service" | "receiver" | "provider",
            ) => {
                let pkg = result["package_name"].as_str().unwrap_or_default();
                components.push(json!({"kind":tag,"name":qualify(pkg,&attrs["android:name"]["value"]),"line":line,
                    "target_activity":qualify(pkg,&attrs["android:targetActivity"]["value"]),
                    "enabled":flag(&attrs["android:enabled"]["value"]),"exported":flag(&attrs["android:exported"]["value"]),
                    "permission":attrs["android:permission"]["value"],"attributes":attrs}));
            }
            _ => {}
        }
        for child in element.repeated(5).rev() {
            stack.push((child?, depth + 1, tag));
        }
    }
    result["component_count"] = json!(components.len());
    result["components"] = Value::Array(components);
    result["requested_permissions"] = Value::Array(permissions);
    Ok(result)
}

impl Artifact {
    pub fn bundle_manifest(&mut self, module: &str) -> Result<Value> {
        let Snapshot::Archive(zip) = &mut self.snapshot else {
            bail!("raw DEX has no modules")
        };
        let mut modules: Vec<_> = self
            .members
            .iter()
            .filter(|m| m.is_file)
            .filter_map(|m| m.path.strip_suffix(SUFFIX))
            .filter(|s| !matches!(*s, "" | "." | "..") && !s.contains(['/', '\\', '\0']))
            .collect();
        modules.sort_unstable();
        ensure!(modules.contains(&module), "AAB module not found");
        let entry = format!("{module}{SUFFIX}");
        let f = zip.by_name(&entry)?;
        let size = f.size();
        ensure!(size <= self.max, "oversized module manifest");
        let mut data = vec![];
        f.take(size.saturating_add(1)).read_to_end(&mut data)?;
        ensure!(data.len() as u64 == size, "module manifest size mismatch");
        let mut result = decode(&data)?;
        result["entry"] = json!(entry);
        result["module"] = json!(module);
        result["modules"] = json!(modules);
        result["artifact_sha256"] = json!(self.digest);
        result["manifest_sha256"] = json!(format!("{:x}", Sha256::digest(&data)));
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use zip::{ZipWriter, write::SimpleFileOptions};

    fn field(n: u8, data: &[u8]) -> Vec<u8> {
        let mut out = vec![n * 8 + 2];
        let mut len = data.len();
        while len > 127 {
            out.push(len as u8 | 128);
            len >>= 7;
        }
        out.push(len as u8);
        out.extend(data);
        out
    }
    fn element(tag: &str, body: &[u8]) -> Vec<u8> {
        field(1, &[field(3, tag.as_bytes()), body.to_vec()].concat())
    }
    fn fixture(package: &str) -> Vec<u8> {
        let package = field(
            4,
            &[field(2, b"package"), field(3, package.as_bytes())].concat(),
        );
        let attr = |name: &str, value: Vec<u8>| {
            field(
                4,
                &[
                    field(1, ANDROID.as_bytes()),
                    field(2, name.as_bytes()),
                    value,
                ]
                .concat(),
            )
        };
        let node = element(
            "receiver",
            &[
                attr("name", field(3, b".Listener")),
                attr("exported", field(6, &field(7, &[64, 0]))),
                attr("enabled", field(3, b"@bool/on")),
            ]
            .concat(),
        );
        let app = element("application", &field(5, &node));
        element("manifest", &[package, field(5, &app)].concat())
    }
    #[test]
    fn isolated_module_path_and_compiled_boolean() -> Result<()> {
        let mut f = tempfile::NamedTempFile::new_in(".")?;
        let mut z = ZipWriter::new(f.as_file_mut());
        for module in ["base", "split", "nested/extra"] {
            z.start_file(format!("{module}{SUFFIX}"), SimpleFileOptions::default())?;
            z.write_all(&fixture(module))?;
        }
        z.finish()?;
        let mut a = Artifact::open(f.path())?;
        let result = a.bundle_manifest("split")?;
        assert_eq!(result["modules"], json!(["base", "split"]));
        assert_eq!(result["package_name"], "split");
        assert_eq!(result["component_count"], 1);
        let row = &result["components"][0];
        assert_eq!(row["name"], "split.Listener");
        assert_eq!(row["exported"], false);
        assert!(row["enabled"].is_null());
        assert_eq!(row["attributes"]["android:enabled"]["raw"], "@bool/on");
        assert!(a.bundle_manifest("nested/extra").is_err());
        assert!(a.bundle_manifest("missing").is_err());
        assert_eq!(a.bundle_manifest("base")?["package_name"], "base");
        Ok(())
    }
    #[test]
    fn rejects_truncated_and_ambiguous_input() {
        let data = fixture("base");
        assert!(decode(&data[..data.len() - 1]).is_err());
        assert!(decode(&[data, field(2, b"extra")].concat()).is_err());
        assert!(decode(&[255; 12]).is_err());
        assert!(decode(b"<manifest/>").is_err());
    }
}

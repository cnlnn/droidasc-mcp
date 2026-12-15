//! Physical JVM entries. Never load the class or resolve a host classpath.
pub(crate) mod index;
mod relations;
use crate::artifact::{Artifact, Snapshot};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::io::{Read, Seek};
use zip::ZipArchive;

struct Reader<'a>(&'a [u8]);

impl<'a> Reader<'a> {
    fn take(&mut self, n: usize) -> Result<&'a [u8]> {
        let (value, rest) = self.0.split_at_checked(n).context("truncated class")?;
        self.0 = rest;
        Ok(value)
    }

    fn word(&mut self) -> Result<u16> {
        Ok(u16::from_be_bytes(self.take(2)?.try_into()?))
    }

    fn dword(&mut self) -> Result<u32> {
        Ok(u32::from_be_bytes(self.take(4)?.try_into()?))
    }
}

// CONSTANT_Utf8 encodes UTF-16 units separately, including surrogate pairs.
fn modified_utf8(bytes: &[u8]) -> Result<String> {
    if !bytes.contains(&0)
        && let Ok(s) = std::str::from_utf8(bytes)
    {
        ensure!(
            s.chars().all(|c| c.len_utf16() == 1),
            "invalid modified UTF-8"
        );
        return Ok(s.to_owned());
    }
    let mut units = Vec::new();
    let mut bytes = bytes.iter().copied();
    while let Some(b) = bytes.next() {
        let (mut u, n) = match b {
            1..=127 => (u16::from(b), 0),
            192..=223 => (u16::from(b & 31), 1),
            224..=239 => (u16::from(b & 15), 2),
            _ => bail!("invalid modified UTF-8"),
        };
        for _ in 0..n {
            let tail = bytes.next().context("short modified UTF-8")?;
            ensure!(tail & 192 == 128, "invalid continuation");
            u = (u << 6) | u16::from(tail & 63);
        }
        ensure!(
            !(n == 1 && (1..128).contains(&u) || n == 2 && u < 2048),
            "overlong modified UTF-8"
        );
        units.push(u);
    }
    Ok(String::from_utf16(&units)?)
}

enum Constant<'a> {
    Other,
    Class(u16),
    Text(&'a [u8]),
    Pair(u8, u16, u16),
}

struct Pool<'a>(Vec<Constant<'a>>);

impl<'a> Pool<'a> {
    fn read(r: &mut Reader<'a>) -> Result<Self> {
        let count = usize::from(r.word()?);
        ensure!(count > 0, "invalid constant pool");
        let mut entries = vec![Constant::Other];
        while entries.len() < count {
            let entry = match r.take(1)?[0] {
                1 => {
                    let size = usize::from(r.word()?);
                    Constant::Text(r.take(size)?)
                }
                7 => Constant::Class(r.word()?),
                tag @ (9..=12 | 18) => Constant::Pair(tag, r.word()?, r.word()?),
                tag => {
                    let size = match tag {
                        3 | 4 | 17 => 4,
                        5 | 6 => {
                            entries.push(Constant::Other);
                            ensure!(entries.len() < count, "missing reserved constant slot");
                            8
                        }
                        8 | 16 | 19 | 20 => 2,
                        15 => 3,
                        _ => bail!("unknown class constant tag {tag}"),
                    };
                    r.take(size)?;
                    Constant::Other
                }
            };
            entries.push(entry);
        }
        Ok(Self(entries))
    }

    fn text(&self, i: u16) -> Result<String> {
        match self.0.get(usize::from(i)) {
            Some(Constant::Text(raw)) => modified_utf8(raw),
            _ => bail!("invalid string index {i}"),
        }
    }

    fn class(&self, i: u16) -> Result<String> {
        match self.0.get(usize::from(i)) {
            Some(Constant::Class(index)) => self.text(*index),
            _ => bail!("invalid class index {i}"),
        }
    }

    fn attributes(&self, r: &mut Reader, out: &mut Value, method: bool) -> Result<()> {
        for _ in 0..r.word()? {
            let name = self.text(r.word()?)?;
            let size = usize::try_from(r.dword()?)?;
            let data = r.take(size)?;
            match name.as_str() {
                "Signature" => {
                    ensure!(
                        data.len() == 2 && out.get("generic_signature").is_none(),
                        "invalid Signature"
                    );
                    out["generic_signature"] = json!(self.text(Reader(data).word()?)?);
                }
                "Code" if method => out["has_code"] = json!(true),
                _ => {}
            }
        }
        Ok(())
    }

    fn members(&self, r: &mut Reader, method: bool) -> Result<Vec<Value>> {
        let mut rows = vec![];
        for i in 0..r.word()? {
            let flags = r.word()?;
            let name = self.text(r.word()?)?;
            let descriptor = self.text(r.word()?)?;
            let mut row = json!({"declaration_index":i,"name":name,"descriptor":descriptor,"access_flags":flags});
            if method {
                row["has_code"] = json!(false);
            }
            self.attributes(r, &mut row, method)?;
            rows.push(row);
        }
        Ok(rows)
    }
}

fn outline(bytes: &[u8]) -> Result<Value> {
    let mut r = Reader(bytes);
    ensure!(r.dword()? == 0xcafebabe, "not a JVM class");
    let minor = r.word()?;
    let major = r.word()?;
    let pool = Pool::read(&mut r)?;
    let flags = r.word()?;
    let name = pool.class(r.word()?)?;
    let parent = r.word()?;
    let superclass = (parent != 0).then(|| pool.class(parent)).transpose()?;
    let interfaces = (0..r.word()?)
        .map(|_| pool.class(r.word()?))
        .collect::<Result<Vec<_>>>()?;
    let fields = pool.members(&mut r, false)?;
    let methods = pool.members(&mut r, true)?;
    let kind = if flags & 0x2000 != 0 {
        "annotation"
    } else if flags & 0x200 != 0 {
        "interface"
    } else {
        "class"
    };
    let mut out = json!({"class_major_version":major,"class_minor_version":minor,
        "access_flags":flags,"type_kind":kind,"internal_name":name,"binary_name":name.replace('/',"."),
        "classfile_superclass":superclass,"interfaces":interfaces,"fields":fields,"methods":methods,
        "class_size_bytes":bytes.len(),"class_sha256":format!("{:x}",Sha256::digest(bytes)),
        "runtime_resolution":"not_performed"});
    out["superclass"] = if flags & 0x200 == 0 {
        json!(superclass)
    } else {
        Value::Null
    };
    pool.attributes(&mut r, &mut out, false)?;
    ensure!(r.0.is_empty(), "trailing class bytes");
    Ok(out)
}

fn read_entry<R: Read + Seek>(
    zip: &mut ZipArchive<R>,
    path: &str,
    budget: u64,
    out: impl std::io::Write,
) -> Result<u64> {
    let entry = zip.by_name(path)?;
    let size = entry.size();
    ensure!(
        entry.is_file() && !entry.encrypted() && size <= budget,
        "unreadable or oversized member"
    );
    let mut output = out;
    let n = std::io::copy(&mut entry.take(size.saturating_add(1)), &mut output)?;
    ensure!(n == size, "member size mismatch");
    Ok(n)
}

fn logical_entry(member: &str) -> (Option<u32>, &str) {
    if let Some((release, name)) = member
        .strip_prefix("META-INF/versions/")
        .and_then(|s| s.split_once('/'))
        && let Ok(version) = release.parse::<u32>()
        && version >= 9
        && version.to_string() == release
    {
        return (Some(version), name);
    }
    (None, member)
}

impl Artifact {
    /// Enumerate physical classes, not a classloader's choice of release.
    pub fn jvm_classes(&mut self, prefix: &str, offset: usize, limit: usize) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let Snapshot::Archive(zip) = &mut self.snapshot else {
            bail!("expected JAR or AAR")
        };
        let mut items = vec![];
        let mut total = 0;
        let mut skipped = vec![];
        let mut remaining = self.max;
        let mut visit = |container: Option<&str>, member: &str, size: u64| {
            let (release, logical) = logical_entry(member);
            let Some(internal) = logical.strip_suffix(".class") else {
                return;
            };
            let name = internal.replace('/', ".");
            if !name.starts_with(prefix) && !internal.starts_with(prefix) {
                return;
            }
            if total >= offset && items.len() < limit {
                let path = match container {
                    Some(jar) => format!("{jar}!/{member}"),
                    None => member.to_owned(),
                };
                let mut row = json!({"path":path, "class_entry":member, "container_entry":container,
                    "class_name":name, "class_size_bytes":size});
                if let Some(version) = release {
                    row["jvm_release"] = json!(version);
                }
                items.push(row);
            }
            total += 1;
        };
        for member in &self.members {
            if !member.is_file {
                continue;
            }
            let path = member.path.as_str();
            if path.ends_with(".class") {
                visit(None, path, member.size);
            } else if path.to_ascii_lowercase().ends_with(".jar") {
                let mut tmp = tempfile::tempfile()?;
                remaining -= read_entry(zip, path, remaining, &mut tmp)?;
                tmp.rewind()?;
                let mut jar = match ZipArchive::new(tmp) {
                    Ok(jar) => jar,
                    Err(zip::result::ZipError::InvalidArchive(_)) => {
                        skipped.push(path);
                        continue;
                    }
                    Err(e) => return Err(e.into()),
                };
                for i in 0..jar.len() {
                    let file = jar.by_index_raw(i)?;
                    if !file.is_file() || !file.name().ends_with(".class") {
                        continue;
                    }
                    // Never advertise a selector that resolves to a different origin.
                    ensure!(
                        !path.contains("!/")
                            && zip
                                .index_for_name(&format!("{path}!/{}", file.name()))
                                .is_none(),
                        "ambiguous physical nested class path"
                    );
                    visit(Some(path), file.name(), file.size());
                }
            }
        }
        let end = offset + items.len();
        Ok(
            json!({"artifact_sha256":self.digest,"items":items,"offset":offset,
            "total":total,"next_offset":(end<total).then_some(end),
            "name_source":"entry_path", "skipped_non_zip_jars":skipped}),
        )
    }

    pub fn jvm_outline(&mut self, path: &str) -> Result<Value> {
        Ok(self.jvm_class(path)?.0)
    }

    pub(crate) fn jvm_class(&mut self, path: &str) -> Result<(Value, Vec<u8>)> {
        let Snapshot::Archive(zip) = &mut self.snapshot else {
            bail!("expected JAR or AAR")
        };
        ensure!(path.ends_with(".class"), "expected physical .class path");
        let mut bytes = vec![];
        // An actual outer entry with a literal "!/" takes precedence.
        let (container, member) = if zip.index_for_name(path).is_some() {
            read_entry(zip, path, self.max, &mut bytes)?;
            (None, path)
        } else {
            let (jar, member) = path.split_once("!/").context("class entry not found")?;
            ensure!(
                jar.to_ascii_lowercase().ends_with(".jar"),
                "expected nested JAR"
            );
            let mut tmp = tempfile::tempfile()?;
            let size = read_entry(zip, jar, self.max, &mut tmp)?;
            tmp.rewind()?;
            let mut nested = ZipArchive::new(tmp)?;
            read_entry(&mut nested, member, self.max - size, &mut bytes)?;
            (Some(jar), member)
        };
        let mut out = outline(&bytes)?;
        out["path"] = json!(path);
        out["container_entry"] = json!(container);
        out["class_entry"] = json!(member);
        out["crc_verified"] = json!(true);
        out["artifact_sha256"] = json!(self.digest);
        if let (Some(version), _) = logical_entry(member) {
            out["jvm_release"] = json!(version);
        }
        Ok((out, bytes))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn multi_release_entry_names() {
        assert_eq!(
            logical_entry("META-INF/versions/11/p/A.class"),
            (Some(11), "p/A.class")
        );
        for path in [
            "p/A.class",
            "META-INF/versions/8/p/A.class",
            "META-INF/versions/09/p/A.class",
        ] {
            assert_eq!(logical_entry(path), (None, path));
        }
    }

    #[test]
    fn jvm_modified_utf8() {
        assert_eq!(
            modified_utf8(b"A\xc0\x80\xed\xa0\xbd\xed\xb8\x80").unwrap(),
            "A\0😀"
        );
        for invalid in [&b"\xc1\x80"[..], b"\xed", b"\x00", b"\xfe"] {
            assert!(modified_utf8(invalid).is_err());
        }
    }

    #[test]
    fn minimal_class_and_every_truncation() -> Result<()> {
        let class=b"\xca\xfe\xba\xbe\x00\x00\x00\x34\x00\x03\x01\x00\x10java/lang/Object\x07\x00\x01\x00\x21\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00";
        assert_eq!(outline(class)?["binary_name"], "java.lang.Object");
        for i in 0..class.len() {
            assert!(outline(&class[..i]).is_err());
        }
        Ok(())
    }
}

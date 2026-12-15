use crate::artifact::{Artifact, Snapshot};
use anyhow::{Context, Result, ensure};
use base64::{Engine, engine::general_purpose::STANDARD};
use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    fs::File,
    io::{Read, Seek, SeekFrom, Write},
};
use zip::read::ZipFile;

#[derive(Serialize)]
pub struct Member {
    pub path: String,
    pub size: u64,
    pub compressed_size: u64,
    pub crc32: Option<u32>,
    pub compression: String,
    pub is_file: bool,
    encrypted: bool,
}

impl Member {
    fn kind(&self) -> &'static str {
        match self.path.as_str() {
            p if self.compression == "raw" || (p.ends_with(".dex") && !p.contains('/')) => "dex",
            p if p == "resources.arsc" || p.starts_with("res/") => "resource",
            p if p.starts_with("assets/") => "asset",
            p if p.starts_with("lib/") && p.ends_with(".so") => "native",
            p if p == "AndroidManifest.xml" || p.starts_with("META-INF/") => "metadata",
            _ => "other",
        }
    }
    pub fn raw(path: String, size: u64) -> Self {
        Self {
            path,
            size,
            compressed_size: size,
            crc32: None,
            compression: "raw".into(),
            is_file: true,
            encrypted: false,
        }
    }

    pub fn from_zip<R: Read>(file: &ZipFile<'_, R>) -> Self {
        Self {
            path: file.name().to_owned(),
            size: file.size(),
            compressed_size: file.compressed_size(),
            crc32: Some(file.crc32()),
            compression: format!("{:?}", file.compression()),
            is_file: file.is_file(),
            encrypted: file.encrypted(),
        }
    }

    fn abi(&self) -> Option<&str> {
        if !self.is_file || !self.path.ends_with(".so") {
            return None;
        }
        let mut parts = self.path.rsplit('/');
        parts.next()?;
        let abi = parts.next()?;
        let dir = parts.next()?;
        let module = parts.next();
        if parts.next().is_some()
            || abi.is_empty()
            || matches!(abi, "." | "..")
            || matches!(module, Some("" | "." | ".."))
        {
            return None;
        }
        (dir == "lib" || (dir == "jni" && module.is_none())).then_some(abi)
    }
}

pub struct Resource {
    _reservation: crate::storage::Reservation,
    index: usize,
    file: File,
    digest: String,
}

impl Resource {
    fn checked(index: usize, mut input: impl Read, expected: u64) -> Result<Self> {
        let reservation = crate::storage::reserve(expected)?;
        let mut file = tempfile::tempfile()?;
        let mut hash = Sha256::new();
        let mut remaining = expected;
        let mut buffer = [0; 32768];
        // Reading through EOF, even for a one-byte page, forces zip's CRC check.
        loop {
            let n = input.read(&mut buffer)?;
            if n == 0 {
                break;
            }
            remaining = remaining.checked_sub(n as u64).context("oversized entry")?;
            hash.update(&buffer[..n]);
            file.write_all(&buffer[..n])?;
        }
        ensure!(remaining == 0, "truncated entry");
        Ok(Self {
            _reservation: reservation,
            index,
            file,
            digest: format!("{:x}", hash.finalize()),
        })
    }
}

impl Artifact {
    pub fn summary(&self) -> Value {
        let mut abis = BTreeSet::new();
        let mut count = 0;
        for abi in self.members.iter().filter_map(Member::abi) {
            count += 1;
            abis.insert(abi);
        }
        json!({
            "sha256": self.digest, "size": self.size,
            "kind": if matches!(self.snapshot,Snapshot::Raw(_)) {"dex"} else {"zip"},
            "entry_count": self.members.len(), "dex_count": self.entries.len(),
            "native_library_count": count, "abis": abis,
            "jvm_class_count": self.members.iter().filter(|m|m.is_file && m.path.ends_with(".class")).count(),
            "has_manifest": self.members.iter().any(|m|m.is_file && matches!(m.path.as_str(),"AndroidManifest.xml"|"base/manifest/AndroidManifest.xml")),
            "scope":"direct_entries"
        })
    }

    pub fn inventory(
        &self,
        prefix: &str,
        offset: usize,
        limit: usize,
        native_only: bool,
        kind: Option<&str>,
    ) -> Result<Value> {
        ensure!(
            matches!(
                kind,
                None | Some("resource" | "dex" | "native" | "asset" | "metadata" | "other")
            ),
            "invalid entry kind"
        );
        ensure!(limit > 0, "limit must be positive");
        let mut items = vec![];
        let mut total = 0;
        for m in &self.members {
            if !m.path.starts_with(prefix)
                || (native_only && m.abi().is_none())
                || kind.is_some_and(|k| k != m.kind())
            {
                continue;
            }
            if total >= offset && items.len() < limit {
                let mut row = serde_json::to_value(m)?;
                row["kind"] = json!(m.kind());
                if let Some(abi) = m.abi() {
                    row["abi"] = json!(abi);
                }
                items.push(row);
            }
            total += 1;
        }
        let end = offset + items.len();
        Ok(
            json!({"items":items,"total":total,"offset":offset,"sha256":self.digest,"next_offset":(end<total).then_some(end)}),
        )
    }

    pub fn resource_page(&mut self, path: &str, offset: u64, limit: usize) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let index = self
            .members
            .iter()
            .position(|m| m.path == path)
            .context("entry not found")?;
        let member = &self.members[index];
        ensure!(
            member.is_file && !member.encrypted,
            "not a readable regular file"
        );
        ensure!(
            member.size <= self.max,
            "resource exceeds configured budget"
        );
        ensure!(offset <= member.size, "offset beyond end");
        if self.resource.as_ref().is_none_or(|r| r.index != index) {
            self.resource = None;
            self.resource = Some(match &mut self.snapshot {
                Snapshot::Archive(zip) => {
                    Resource::checked(index, zip.by_index(index)?, member.size)?
                }
                Snapshot::Raw(file) => {
                    file.rewind()?;
                    Resource::checked(index, file, member.size)?
                }
            });
        }
        let resource = self.resource.as_mut().context("missing resource")?;
        let len = usize::try_from((member.size - offset).min(limit as u64))?;
        let mut data = vec![0; len];
        resource.file.seek(SeekFrom::Start(offset))?;
        resource.file.read_exact(&mut data)?;
        let end = offset + len as u64;
        Ok(json!({
            "artifact_sha256":self.digest,"path":path,"sha256":resource.digest,
            "size":member.size,"crc_verified":member.crc32.is_some(),
            "data_base64":STANDARD.encode(data),"byte_offset":offset,"returned_bytes":len,
            "next_byte_offset":(end<member.size).then_some(end)
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use zip::{CompressionMethod, ZipWriter, write::SimpleFileOptions};

    fn fixture() -> Result<tempfile::NamedTempFile> {
        let mut input = tempfile::NamedTempFile::new_in(".")?;
        let mut writer = ZipWriter::new(input.as_file_mut());
        for path in [
            "jni/x86/libtest.so",
            "base/lib/arm64-v8a/libapp.so",
            "a/B.class",
            "assets/a + b",
        ] {
            writer.start_file(
                path,
                SimpleFileOptions::default().compression_method(CompressionMethod::Stored),
            )?;
            writer.write_all(b"original")?;
        }
        writer.finish()?;
        Ok(input)
    }

    #[test]
    fn archive_without_dex() -> Result<()> {
        let input = fixture()?;
        let mut a = Artifact::open(input.path())?;
        drop(input);
        let summary = a.summary();
        assert_eq!(summary["dex_count"], 0);
        assert_eq!(summary["jvm_class_count"], 1);
        assert_eq!(summary["native_library_count"], 2);
        assert_eq!(a.inventory("", 0, 1, true, None)?["next_offset"], 1);
        assert_eq!(
            a.inventory("", 1, 1, true, None)?["items"][0]["abi"],
            "arm64-v8a"
        );
        let path = "assets/a + b";
        let first = a.resource_page(path, 0, 3)?;
        assert_eq!(first["next_byte_offset"], 3);
        assert_eq!(first["data_base64"], STANDARD.encode(b"ori"));
        let last = a.resource_page(path, 3, 100)?;
        assert_eq!(last["data_base64"], STANDARD.encode(b"ginal"));
        assert!(last["next_byte_offset"].is_null());
        assert_eq!(
            first["sha256"],
            format!("{:x}", Sha256::digest(b"original"))
        );
        assert_eq!(last["sha256"], first["sha256"]);
        assert!(a.resource_page(path, 9, 1).is_err());
        assert!(a.resource_page("missing", 0, 1).is_err());
        Ok(())
    }

    #[test]
    fn corrupt_suffix_rejected_before_first_page() -> Result<()> {
        let input = fixture()?;
        let mut bytes = std::fs::read(input.path())?;
        let start = bytes.windows(8).position(|b| b == b"original").unwrap();
        bytes[start + 7] ^= 1;
        std::fs::write(input.path(), bytes)?;
        let mut a = Artifact::open(input.path())?;
        assert!(a.resource_page("jni/x86/libtest.so", 0, 1).is_err());
        assert!(a.resource.is_none());
        Ok(())
    }
}

//! APK envelope inventory only: no certificate, signature or signer verification.
use crate::artifact::{Artifact, Snapshot};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    io::{Read, Seek, SeekFrom},
};

const MAGIC: &[u8; 16] = b"APK Sig Block 42";

fn scheme(id: u32) -> Option<&'static str> {
    match id {
        0x7109871a => Some("v2"),
        0xf05368c0 => Some("v3"),
        0x1b93ad61 => Some("v3.1"),
        _ => None,
    }
}

fn metadata_file(path: &str) -> bool {
    let Some((dir, file)) = path.split_once('/') else {
        return false;
    };
    if !dir.eq_ignore_ascii_case("META-INF") || file.contains('/') {
        return false;
    }
    let file = file.to_ascii_uppercase();
    file == "MANIFEST.MF"
        || file.starts_with("SIG-")
        || [".SF", ".RSA", ".DSA", ".EC"]
            .iter()
            .any(|ext| file.ends_with(ext))
}

fn read_block(reader: &mut (impl Read + Seek), central: u64) -> Result<Option<Value>> {
    if central < 24 {
        return Ok(None);
    }
    reader.seek(SeekFrom::Start(central - 24))?;
    let mut footer = [0; 24];
    reader.read_exact(&mut footer)?;
    if &footer[8..] != MAGIC {
        return Ok(None);
    }
    let size = u64::from_le_bytes(footer[..8].try_into()?);
    ensure!(
        size >= 24 && size <= central - 8,
        "invalid APK signing block size"
    );
    let offset = central - size - 8;
    reader.seek(SeekFrom::Start(offset))?;
    let mut header = [0; 8];
    reader.read_exact(&mut header)?;
    ensure!(
        u64::from_le_bytes(header) == size,
        "APK signing block sizes disagree"
    );
    let mut block_hash = Sha256::new();
    block_hash.update(header);
    let mut remaining = size - 24;
    let mut seen = BTreeSet::new();
    let mut pairs = Vec::new();
    let mut ignored = 0u64;
    let mut buf = [0u8; 32768];
    while remaining > 0 {
        ensure!(remaining >= 12, "truncated APK signing pair");
        let mut prefix = [0; 12];
        reader.read_exact(&mut prefix)?;
        block_hash.update(prefix);
        let len = u64::from_le_bytes(prefix[..8].try_into()?);
        ensure!(
            len >= 4 && len <= remaining - 8,
            "invalid APK signing pair length"
        );
        let id = u32::from_le_bytes(prefix[8..].try_into()?);
        ensure!(seen.insert(id), "duplicate APK signing pair ID");
        let kind = scheme(id);
        let mut value_hash = Sha256::new();
        let mut value = Read::take(&mut *reader, len - 4);
        while value.limit() != 0 {
            let n = value.read(&mut buf)?;
            ensure!(n != 0, "truncated APK signing value");
            block_hash.update(&buf[..n]);
            if kind.is_some() {
                value_hash.update(&buf[..n]);
            }
        }
        if let Some(scheme) = kind {
            pairs.push(json!({
                "scheme": scheme, "id": format!("0x{id:08x}"),
                "value_size": len - 4, "value_sha256": format!("{:x}",value_hash.finalize())
            }));
        } else {
            ignored += 1;
        }
        remaining -= len + 8;
    }
    block_hash.update(footer);
    Ok(Some(json!({
        "offset":offset, "size":size + 8, "sha256":format!("{:x}",block_hash.finalize()),
        "framing_checked":true, "scheme_pairs":pairs, "other_pair_count":ignored
    })))
}

impl Artifact {
    pub fn signing_info(&mut self) -> Result<Value> {
        let Snapshot::Archive(zip) = &self.snapshot else {
            anyhow::bail!("signing metadata requires a ZIP archive")
        };
        // The cloned snapshot descriptor can share the ZipArchive's file position.
        let previous = self.signing_file.stream_position()?;
        let block = read_block(&mut self.signing_file, zip.central_directory_start());
        self.signing_file.seek(SeekFrom::Start(previous))?;
        let block = block.context("invalid APK signing block")?;
        let files: Vec<_> = self
            .members
            .iter()
            .filter(|m| m.is_file && metadata_file(&m.path))
            .map(|m| &m.path)
            .collect();
        Ok(json!({
            "artifact_sha256": self.digest, "scope": "metadata_only",
            "meta_inf_files": files, "signing_block": block,
            "verification_performed": false, "apk_content_integrity": "not_verified",
            "signer_identity": "not_verified"
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    fn wrap(pairs: &[u8]) -> Vec<u8> {
        let len = (pairs.len() as u64 + 24).to_le_bytes();
        [len.as_slice(), pairs, &len, MAGIC].concat()
    }

    fn parse(bytes: &[u8]) -> Result<Option<Value>> {
        read_block(&mut Cursor::new(bytes), bytes.len() as u64)
    }

    #[test]
    fn signing_metadata_filter() {
        for f in [
            "META-INF/manifest.mf",
            "meta-inf/Test.RSA",
            "META-INF/TEST.SF",
            "META-INF/SIG-A",
        ] {
            assert!(metadata_file(f));
        }
        for f in [
            "META-INF/assets/test.rsa",
            "lib/foo.ec",
            "META-INF/foo.class",
        ] {
            assert!(!metadata_file(f));
        }
    }

    #[test]
    fn signing_scheme_inventory() -> Result<()> {
        let payload = vec![42u8; 32769];
        let mut pairs = Vec::new();
        for id in [0x7109871au32, 0xf05368c0, 0x1b93ad61, 0] {
            pairs.extend((payload.len() as u64 + 4).to_le_bytes());
            pairs.extend(id.to_le_bytes());
            pairs.extend(&payload);
        }
        let block = wrap(&pairs);
        let bytes = [b"zip".as_slice(), &block].concat();
        let out = parse(&bytes)?.unwrap();
        assert_eq!(out["offset"], 3);
        assert_eq!(out["sha256"], format!("{:x}", Sha256::digest(&block)));
        assert_eq!(out["other_pair_count"], 1);
        for (i, version) in ["v2", "v3", "v3.1"].iter().enumerate() {
            let pair = &out["scheme_pairs"][i];
            assert_eq!(pair["scheme"], *version);
            assert_eq!(
                pair["value_sha256"],
                format!("{:x}", Sha256::digest(&payload))
            );
        }
        Ok(())
    }

    #[test]
    fn absent_and_malformed_signature_blocks() {
        assert!(parse(&[0; 23]).unwrap().is_none());
        assert!(parse(&[0; 42]).unwrap().is_none());
        let mut bad = wrap(&[]);
        bad[0] ^= 1;
        assert!(parse(&bad).is_err());
        bad[8..16].copy_from_slice(&u64::MAX.to_le_bytes());
        assert!(parse(&bad).is_err());
        assert!(parse(&wrap(&[0; 11])).is_err());
        for length in [3u64, 5, u64::MAX] {
            let mut pair = [0; 12];
            pair[..8].copy_from_slice(&length.to_le_bytes());
            assert!(parse(&wrap(&pair)).is_err());
        }
        let mut duplicate = [0; 24];
        duplicate[0] = 4;
        duplicate[12] = 4;
        assert!(parse(&wrap(&duplicate)).is_err());
    }
}

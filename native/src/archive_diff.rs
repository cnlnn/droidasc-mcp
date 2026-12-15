//! Compare physical archive files, not logical classes or decoded resource values.
use crate::artifact::{Artifact, Snapshot};
use anyhow::{Context, Result, bail, ensure};
use serde::Serialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{collections::BTreeMap, fs::File, io::Read};
use zip::{CompressionMethod, ZipArchive};

#[derive(Serialize, PartialEq)]
struct Evidence {
    sha256: String,
    size_bytes: u64,
    compression_method: String,
    compressed_size_bytes: u64,
    compressed_sha256: String,
    crc32: u32,
}

fn digest(reader: impl Read, expected: u64) -> Result<String> {
    let mut hash = Sha256::new();
    // Read one byte past the declaration to detect overrun and trigger CRC at EOF.
    let count = std::io::copy(&mut reader.take(expected.saturating_add(1)), &mut hash)?;
    ensure!(count == expected, "archive stream size mismatch");
    Ok(format!("{hash:x}", hash = hash.finalize()))
}

fn evidence(zip: &mut ZipArchive<File>, index: usize) -> Result<Evidence> {
    let file = zip.by_index(index)?;
    let size_bytes = file.size();
    let compressed_size_bytes = file.compressed_size();
    let compression = file.compression();
    let crc32 = file.crc32();
    let sha256 = digest(file, size_bytes)?;
    // Equal length does not imply equal compressed streams.
    let compressed_sha256 = if compression == CompressionMethod::Stored {
        ensure!(size_bytes == compressed_size_bytes, "invalid stored length");
        sha256.clone()
    } else {
        digest(zip.by_index_raw(index)?, compressed_size_bytes)?
    };
    Ok(Evidence {
        sha256,
        size_bytes,
        compressed_sha256,
        compressed_size_bytes,
        compression_method: format!("{compression:?}"),
        crc32,
    })
}

fn scope<'a>(
    artifact: &'a mut Artifact,
    paths: &mut BTreeMap<&'a str, [Option<usize>; 2]>,
    side: usize,
) -> Result<(&'a mut ZipArchive<File>, u64)> {
    let Snapshot::Archive(zip) = &mut artifact.snapshot else {
        bail!("archive diff requires two ZIP containers")
    };
    let mut size = 0u64;
    for (i, m) in artifact
        .members
        .iter()
        .enumerate()
        .filter(|(_, m)| m.is_file)
    {
        size = size.checked_add(m.size).context("archive size overflow")?;
        ensure!(
            size <= artifact.max,
            "archive diff exceeds expansion budget"
        );
        let slot = &mut paths.entry(&m.path).or_default()[side];
        ensure!(slot.replace(i).is_none(), "duplicate entry path");
    }
    Ok((zip, size))
}

pub fn compare(
    left: &mut Artifact,
    right: &mut Artifact,
    offset: usize,
    limit: usize,
) -> Result<Value> {
    comparison(left, Some(right), offset, limit)
}

pub fn compare_self(artifact: &mut Artifact, offset: usize, limit: usize) -> Result<Value> {
    comparison(artifact, None, offset, limit)
}

fn comparison(
    left: &mut Artifact,
    right: Option<&mut Artifact>,
    offset: usize,
    limit: usize,
) -> Result<Value> {
    ensure!(limit > 0, "limit must be positive");
    let left_sha256 = left.digest.clone();
    let right_sha256 = right.as_deref().unwrap_or(left).digest.clone();
    let mut paths = BTreeMap::new();
    let (old, left_bytes) = scope(left, &mut paths, 0)?;
    let mut other = right.map(|a| scope(a, &mut paths, 1)).transpose()?;
    let right_bytes = other.as_ref().map_or(left_bytes, |(_, n)| *n);
    let mut items = vec![];
    let mut counts = BTreeMap::from([
        ("added", 0usize),
        ("removed", 0),
        ("modified", 0),
        ("repacked", 0),
        ("unchanged", 0),
    ]);
    let mut total = 0;
    for (path, [i, j]) in paths {
        let before = i
            .map(|n| evidence(old, n))
            .transpose()
            .with_context(|| format!("cannot verify left entry {path}"))?;
        let Some((new, _)) = &mut other else {
            *counts.get_mut("unchanged").unwrap() += 1;
            continue;
        };
        let after = j
            .map(|n| evidence(new, n))
            .transpose()
            .with_context(|| format!("cannot verify right entry {path}"))?;
        let change = match (&before, &after) {
            (None, Some(_)) => "added",
            (Some(_), None) => "removed",
            (Some(l), Some(r)) if l.sha256 != r.sha256 => "modified",
            (Some(l), Some(r)) if l != r => "repacked",
            _ => "unchanged",
        };
        *counts.get_mut(change).unwrap() += 1;
        if change == "unchanged" {
            continue;
        }
        if total >= offset && items.len() < limit {
            items.push(json!({"path":path,"change":change,"left":before,"right":after}));
        }
        total += 1;
    }
    let end = offset + items.len();
    Ok(json!({
        "comparison":"archive_entry_content","scope":"direct_regular_files","order":"path",
        "crc_verified":true,"left_sha256":left_sha256,"right_sha256":right_sha256,
        "left_uncompressed_bytes":left_bytes,"right_uncompressed_bytes":right_bytes,
        "counts":counts,"total":total,"items":items,"offset":offset,"limit":limit,
        "next_offset":(end<total).then_some(end),"has_more":end<total
    }))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;
    use zip::{ZipWriter, write::SimpleFileOptions};

    fn archive(revised: bool, corrupt: bool) -> Result<Artifact> {
        let mut f = tempfile::NamedTempFile::new_in(".")?;
        let mut zip = ZipWriter::new(f.as_file_mut());
        let stored = SimpleFileOptions::default().compression_method(CompressionMethod::Stored);
        for (name, value) in [
            ("z", "unchanged"),
            ("a", if revised { "now" } else { "was" }),
            (if revised { "b" } else { "c" }, "sample"),
            ("d", "same content"),
        ] {
            let opts = if revised && name == "d" {
                stored.compression_method(CompressionMethod::Deflated)
            } else {
                stored
            };
            zip.start_file(name, opts)?;
            zip.write_all(value.as_bytes())?;
        }
        zip.finish()?;
        if corrupt {
            let mut bytes = std::fs::read(f.path())?;
            let n = bytes.windows(9).position(|v| v == b"unchanged").unwrap();
            bytes[n] ^= 1;
            std::fs::write(f.path(), bytes)?;
        }
        Artifact::open(f.path())
    }

    #[test]
    fn verifies_changes_across_pages() -> Result<()> {
        let mut a = archive(false, false)?;
        let mut b = archive(true, false)?;
        let x = compare(&mut a, &mut b, 0, 2)?;
        assert_eq!(
            x["counts"],
            json!({"added":1,"removed":1,"modified":1,"repacked":1,"unchanged":1})
        );
        assert_eq!(x["next_offset"], 2);
        assert_eq!(x["items"][0]["change"], "modified");
        assert_eq!(x["items"][1]["change"], "added");
        let y = compare(&mut a, &mut b, 2, 2)?;
        assert_eq!(y["items"][0]["change"], "removed");
        assert_eq!(y["items"][1]["change"], "repacked");
        let d = &y["items"][1];
        assert_eq!(d["left"]["sha256"], d["right"]["sha256"]);
        assert_ne!(
            d["left"]["compressed_sha256"],
            d["right"]["compressed_sha256"]
        );
        assert!(y["next_offset"].is_null());
        assert_eq!(compare_self(&mut a, 0, 1)?["counts"]["unchanged"], 4);
        Ok(())
    }

    #[test]
    fn bad_crc_beyond_page_or_over_budget_is_error() -> Result<()> {
        let mut a = archive(false, false)?;
        let mut b = archive(true, true)?;
        assert!(compare(&mut a, &mut b, 0, 1).is_err());
        assert!(compare_self(&mut b, 0, 1).is_err());
        a.max = 12;
        assert!(compare_self(&mut a, 0, 1).is_err());
        Ok(())
    }
}

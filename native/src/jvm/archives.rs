//! One immutable snapshot owns its nested files, inventory and last filtered view.
use super::{Artifact, Snapshot, logical_entry, read_entry};
use crate::{archive::Member, storage};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::{collections::HashMap, fs::File, io::Seek};
use zip::ZipArchive;

struct Nested {
    file: ZipArchive<File>,
    _reservation: storage::Reservation,
}

struct Class {
    container: Option<usize>,
    member: String,
    size: u64,
}

impl Class {
    fn container<'a>(&self, members: &'a [Member]) -> Option<&'a str> {
        self.container.map(|id| members[id].path.as_str())
    }

    fn path(&self, members: &[Member]) -> String {
        match self.container(members) {
            Some(jar) => format!("{jar}!/{}", self.member),
            None => self.member.clone(),
        }
    }

    fn logical(&self) -> (Option<u32>, &str) {
        let (release, name) = logical_entry(&self.member);
        (release, name.strip_suffix(".class").unwrap_or(name))
    }
}

struct Inventory {
    classes: Vec<Class>,
    skipped: Vec<String>,
    remaining: u64,
    filtered: Option<(String, Vec<usize>)>,
}

#[derive(Default)]
pub(crate) struct Cache {
    // Invalid ZIP directories are stable too. Do not repeatedly inflate them.
    files: HashMap<String, (u64, Option<Nested>)>,
    inventory: Option<Inventory>,
}

impl Cache {
    pub(super) fn open(
        &mut self,
        outer: &mut ZipArchive<File>,
        path: &str,
        remaining: &mut u64,
    ) -> Result<Option<&mut ZipArchive<File>>> {
        if !self.files.contains_key(path) {
            let size = outer.by_name(path)?.size();
            ensure!(size <= *remaining, "oversized nested JAR");
            let reservation = storage::reserve(size)?;
            let mut tmp = tempfile::tempfile()?;
            reservation.check(read_entry(outer, path, size, &mut tmp)?)?;
            tmp.rewind()?;
            let nested = match ZipArchive::new(tmp) {
                Ok(file) => Some(Nested {
                    file,
                    _reservation: reservation,
                }),
                Err(zip::result::ZipError::InvalidArchive(_)) => None,
                Err(e) => return Err(e.into()),
            };
            self.files.insert(path.to_owned(), (size, nested));
        }
        let (size, nested) = self.files.get_mut(path).context("missing cached JAR")?;
        // Apply the same input expansion limit on cold and warm paths.
        *remaining = remaining
            .checked_sub(*size)
            .context("oversized nested JAR")?;
        Ok(nested.as_mut().map(|n| &mut n.file))
    }

    fn prepare(
        &mut self,
        outer: &mut ZipArchive<File>,
        members: &[Member],
        max: u64,
    ) -> Result<()> {
        if self.inventory.is_some() {
            return Ok(());
        }
        let mut classes = Vec::new();
        let mut skipped = Vec::new();
        let mut remaining = max;
        for (id, member) in members.iter().enumerate().filter(|(_, m)| m.is_file) {
            let path = &member.path;
            if path.ends_with(".class") {
                classes.push(Class {
                    container: None,
                    member: path.clone(),
                    size: member.size,
                });
            } else if path.to_ascii_lowercase().ends_with(".jar") {
                let Some(jar) = self.open(outer, path, &mut remaining)? else {
                    skipped.push(path.clone());
                    continue;
                };
                for i in 0..jar.len() {
                    let file = jar.by_index_raw(i)?;
                    if !file.is_file() || !file.name().ends_with(".class") {
                        continue;
                    }
                    let class = Class {
                        container: Some(id),
                        member: file.name().into(),
                        size: file.size(),
                    };
                    ensure!(
                        !path.contains("!/")
                            && outer.index_for_name(&class.path(members)).is_none(),
                        "ambiguous physical nested class path"
                    );
                    classes.push(class);
                }
            }
        }
        self.inventory = Some(Inventory {
            classes,
            skipped,
            remaining,
            filtered: None,
        });
        Ok(())
    }
}

impl Artifact {
    pub fn jvm_classes(&mut self, prefix: &str, offset: usize, limit: usize) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let Snapshot::Archive(outer) = &mut self.snapshot else {
            bail!("expected JAR or AAR")
        };
        self.jvm_archives.prepare(outer, &self.members, self.max)?;
        let view = self
            .jvm_archives
            .inventory
            .as_mut()
            .context("missing JVM inventory")?;
        if view.filtered.as_ref().is_none_or(|(key, _)| key != prefix) {
            let matching = view
                .classes
                .iter()
                .enumerate()
                .filter_map(|(id, c)| {
                    let (_, name) = c.logical();
                    (name.starts_with(prefix) || name.replace('/', ".").starts_with(prefix))
                        .then_some(id)
                })
                .collect();
            view.filtered = Some((prefix.to_owned(), matching));
        }
        let (_, matching) = view
            .filtered
            .as_ref()
            .context("missing JVM class selection")?;
        let total = matching.len();
        let end = offset.saturating_add(limit).min(total);
        let items = matching[offset.min(total)..end]
            .iter()
            .map(|&id| {
                let c = &view.classes[id];
                let (release, name) = c.logical();
                let mut row = json!({"path": c.path(&self.members), "class_entry":c.member,
                "container_entry":c.container(&self.members), "class_name":name.replace('/', "."),
                "class_size_bytes":c.size});
                if let Some(version) = release {
                    row["jvm_release"] = json!(version);
                }
                row
            })
            .collect::<Vec<_>>();
        Ok(
            json!({"artifact_sha256":self.digest,"items":items,"offset":offset,
            "total":total,"next_offset":(end<total).then_some(end),
            "name_source":"entry_path", "skipped_non_zip_jars":view.skipped}),
        )
    }

    pub(crate) fn visit_jvm_bytes(
        &mut self,
        mut visit: impl FnMut(String, &[u8]) -> Result<()>,
    ) -> Result<Vec<String>> {
        let Snapshot::Archive(outer) = &mut self.snapshot else {
            bail!("expected JAR or AAR")
        };
        self.jvm_archives.prepare(outer, &self.members, self.max)?;
        let Cache { files, inventory } = &mut self.jvm_archives;
        let view = inventory.as_ref().context("missing JVM inventory")?;
        let mut remaining = view.remaining;
        let mut bytes = Vec::new();
        for class in &view.classes {
            let zip = match class.container(&self.members) {
                None => &mut *outer,
                Some(path) => {
                    &mut files
                        .get_mut(path)
                        .and_then(|(_, v)| v.as_mut())
                        .context("missing cached JAR")?
                        .file
                }
            };
            bytes.clear();
            remaining -= read_entry(zip, &class.member, remaining, &mut bytes)?;
            visit(class.path(&self.members), &bytes)?;
        }
        Ok(view.skipped.clone())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Cursor, Write};
    use zip::{CompressionMethod, ZipWriter, write::SimpleFileOptions};

    const CLASS: &[u8] = b"\xca\xfe\xba\xbe\x00\x00\x00\x34\x00\x03\x01\x00\x10java/lang/Object\x07\x00\x01\x00\x21\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00";

    fn archive(entries: &[(&str, &[u8])]) -> Result<Vec<u8>> {
        let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
        for (name, data) in entries {
            zip.start_file(
                *name,
                SimpleFileOptions::default().compression_method(CompressionMethod::Stored),
            )?;
            zip.write_all(data)?;
        }
        Ok(zip.finish()?.into_inner())
    }

    fn artifact(bytes: &[u8]) -> Result<Artifact> {
        let mut input = tempfile::NamedTempFile::new_in(".")?;
        input.write_all(bytes)?;
        Artifact::open(input.path())
    }

    #[test]
    fn reuse_cached_files_between_outline_listing_and_relations() -> Result<()> {
        let inner = archive(&[("java/lang/Object.class", CLASS)])?;
        let outer = archive(&[
            ("outer.class", CLASS),
            ("bad.jar", b"not a ZIP"),
            ("libs/classes.jar", &inner),
        ])?;
        let mut a = artifact(&outer)?;
        let selector = "libs/classes.jar!/java/lang/Object.class";
        assert_eq!(a.jvm_outline(selector)?["crc_verified"], true);
        assert_eq!(a.jvm_archives.files.len(), 1);
        let first = a.jvm_classes("", 0, 1)?;
        assert_eq!(first["skipped_non_zip_jars"], json!(["bad.jar"]));
        assert_eq!(first["total"], 2);
        assert_eq!(first["next_offset"], 1);
        assert_eq!(a.jvm_classes("", 1, 1)?["items"][0]["path"], selector);
        assert_eq!(a.jvm_classes("java.lang.", 0, 1)?["total"], 1);
        assert_eq!(
            a.jvm_classes("outer", 0, 1)?["items"][0]["path"],
            "outer.class"
        );
        let mut seen = Vec::new();
        let skipped = a.visit_jvm_bytes(|path, data| {
            assert_eq!(data, CLASS);
            seen.push(path);
            Ok(())
        })?;
        assert_eq!(seen, ["outer.class", selector]);
        assert_eq!(skipped, ["bad.jar"]);
        assert_eq!(a.jvm_archives.files.len(), 2);
        assert!(a.jvm_archives.files["bad.jar"].1.is_none());
        let mut budget = 0;
        let Snapshot::Archive(zip) = &mut a.snapshot else {
            unreachable!()
        };
        assert!(
            a.jvm_archives
                .open(zip, "libs/classes.jar", &mut budget)
                .is_err()
        );
        assert_eq!(
            a.jvm_outline(selector)?["internal_name"],
            "java/lang/Object"
        );
        Ok(())
    }

    #[test]
    fn crc_failure_and_shadowed_path_do_not_publish_inventory() -> Result<()> {
        let inner = archive(&[("A.class", CLASS)])?;
        let mut corrupt = archive(&[("classes.jar", &inner)])?;
        let index = corrupt
            .windows(CLASS.len())
            .position(|s| s == CLASS)
            .unwrap();
        corrupt[index] ^= 1;
        let mut a = artifact(&corrupt)?;
        assert!(a.jvm_classes("", 0, 1).is_err());
        assert!(a.jvm_archives.files.is_empty());
        assert!(a.jvm_archives.inventory.is_none());
        let mut b = artifact(&archive(&[
            ("classes.jar", &inner),
            ("classes.jar!/A.class", CLASS),
        ])?)?;
        assert!(b.jvm_classes("", 0, 1).is_err());
        assert!(b.visit_jvm_bytes(|_, _| Ok(())).is_err());
        assert!(b.jvm_archives.inventory.is_none());
        Ok(())
    }
}

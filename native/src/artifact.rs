use crate::dex::Directory;
use anyhow::{Result, ensure};
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{Read, Seek},
    path::{Path, PathBuf},
    sync::{Arc, OnceLock},
};
use zip::ZipArchive;
#[path = "dex041.rs"]
mod dex041;

pub enum Snapshot {
    Raw(File),
    Archive(ZipArchive<File>),
}

pub struct Artifact {
    _reservation: crate::storage::Reservation,
    pub snapshot: Snapshot,
    pub signing_file: File,
    pub members: Vec<crate::archive::Member>,
    pub resource: Option<crate::archive::Resource>,
    pub symbols: Option<crate::resources::Inventory>,
    pub max: u64,
    pub digest: String,
    pub size: u64,
    pub entries: Vec<(String, Option<usize>, u64)>,
    pub logical_headers: Vec<Option<usize>>,
    pub classes: OnceLock<Arc<Directory>>,
    pub dex_symbols: crate::dex_symbols::Index,
    pub source: Option<crate::dex::Rendered>,
    pub jvm_rendered: Option<crate::jvm_source::Rendered>,
    pub(crate) jvm_archives: crate::jvm::archives::Cache,
    pub jvm_index: Option<crate::jvm::index::Index>,
    pub symbol_cache: Option<crate::search::Cache>,
    pub line_cache: Option<crate::unified::LineCache>,
    pub ref_cache: Option<crate::references::ReferenceCache>,
}

fn roots() -> Result<Vec<PathBuf>> {
    match std::env::var_os("DROIDASC_MCP_ALLOWED_ROOTS") {
        Some(raw) => std::env::split_paths(&raw)
            .filter(|p| !p.as_os_str().is_empty())
            .map(|p| Ok(p.canonicalize()?))
            .collect(),
        None => Ok(vec![std::env::current_dir()?.canonicalize()?]),
    }
}

fn digest_file(file: &mut File, size: u64) -> Result<String> {
    #[cfg(target_os = "linux")]
    use std::os::unix::fs::FileExt;
    #[cfg(not(target_os = "linux"))]
    file.rewind()?;
    let mut hash = Sha256::new();
    let mut buf = vec![0; 256 * 1024];
    #[cfg(not(target_os = "linux"))]
    let mut stream = file.take(size.saturating_add(1));
    let mut count = 0u64;
    loop {
        // try_clone shares the seek position with the ZIP directory scanner.
        #[cfg(target_os = "linux")]
        let n = {
            let len = (size - count).saturating_add(1).min(buf.len() as u64) as usize;
            file.read_at(&mut buf[..len], count)?
        };
        #[cfg(not(target_os = "linux"))]
        let n = stream.read(&mut buf)?;
        if n == 0 {
            break;
        }
        count += n as u64;
        ensure!(count <= size, "input size changed");
        hash.update(&buf[..n]);
    }
    ensure!(count == size, "input size changed");
    Ok(format!("{:x}", hash.finalize()))
}

struct Census {
    snapshot: Snapshot,
    members: Vec<crate::archive::Member>,
    entries: Vec<(String, Option<usize>, u64)>,
}

// Inspect only the private copy. Do not inflate DEX entries until both digests
// and the final source identity checks pass.
fn census(mut file: File, path: &Path, size: u64) -> Result<Census> {
    file.rewind()?;
    let mut magic = [0; 4];
    file.read_exact(&mut magic)?;
    file.rewind()?;
    let mut entries = vec![];
    let mut members = vec![];
    let snapshot = if &magic == b"dex\n" {
        let name = path.file_name().unwrap().to_string_lossy().into_owned();
        members.push(crate::archive::Member::raw(name.clone(), size));
        entries.push((name, None, size));
        Snapshot::Raw(file)
    } else {
        let mut zip = ZipArchive::new(file)?;
        members.reserve(zip.len());
        for i in 0..zip.len() {
            let f = zip.by_index_raw(i)?;
            let member = crate::archive::Member::from_zip(&f);
            if member.is_file
                && member
                    .path
                    .as_bytes()
                    .last_chunk::<4>()
                    .is_some_and(|suffix| suffix.eq_ignore_ascii_case(b".dex"))
            {
                entries.push((member.path.clone(), Some(i), member.size));
            }
            members.push(member);
        }
        Snapshot::Archive(zip)
    };
    Ok(Census {
        snapshot,
        members,
        entries,
    })
}

fn same_identity(before: &std::fs::Metadata, now: &std::fs::Metadata) -> Result<bool> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        if (
            before.dev(),
            before.ino(),
            before.ctime(),
            before.ctime_nsec(),
        ) != (now.dev(), now.ino(), now.ctime(), now.ctime_nsec())
        {
            return Ok(false);
        }
    }
    Ok(now.is_file() && now.len() == before.len() && now.modified()? == before.modified()?)
}

#[cfg(target_os = "linux")]
mod reflink {
    use super::same_identity;
    use anyhow::{Result, ensure};
    use sha2::{Digest, Sha256};
    use std::{
        fs::{File, Metadata, OpenOptions},
        io,
        mem::MaybeUninit,
        os::{
            fd::{AsRawFd, FromRawFd},
            unix::fs::{FileExt, MetadataExt, OpenOptionsExt},
        },
        path::Path,
    };

    fn btrfs(fd: &File) -> bool {
        let mut fs = MaybeUninit::<libc::statfs>::uninit();
        // SAFETY: fstatfs initializes the structure on success only.
        unsafe {
            libc::fstatfs(fd.as_raw_fd(), fs.as_mut_ptr()) == 0
                && fs.assume_init().f_type == libc::BTRFS_SUPER_MAGIC
        }
    }

    fn controlled(meta: &Metadata) -> bool {
        // SAFETY: geteuid has no pointer arguments or preconditions.
        meta.is_dir() && meta.uid() == unsafe { libc::geteuid() } && meta.mode() & 0o022 == 0
    }

    fn open_at(dir: &File, name: &std::ffi::CStr, flags: i32) -> Option<File> {
        // SAFETY: dir and the NUL-terminated name outlive openat. Only successful
        // descriptors are transferred to File, which becomes their sole owner.
        unsafe {
            let fd = libc::openat(
                dir.as_raw_fd(),
                name.as_ptr(),
                flags | libc::O_NOFOLLOW | libc::O_CLOEXEC,
                0o600 as libc::c_uint,
            );
            if fd < 0 {
                None
            } else {
                Some(File::from_raw_fd(fd))
            }
        }
    }

    fn cache(home: &Path) -> Option<File> {
        if !home.is_absolute() {
            return None;
        }
        let flags = libc::O_DIRECTORY | libc::O_NOFOLLOW;
        let root = OpenOptions::new()
            .read(true)
            .custom_flags(flags)
            .open(home)
            .ok()?;
        if !controlled(&root.metadata().ok()?) {
            return None;
        }
        let dir = open_at(&root, c".cache", flags | libc::O_RDONLY)?;
        controlled(&dir.metadata().ok()?).then_some(dir)
    }

    fn anonymous(dir: &File, before: &Metadata, parent: &Metadata) -> Option<File> {
        let target = dir.metadata().ok()?;
        if target.dev() != before.dev()
            || !btrfs(dir)
            || (target.dev(), target.ino()) == (parent.dev(), parent.ino())
        {
            return None;
        }
        // O_EXCL prevents later publication of this O_TMPFILE inode with linkat.
        open_at(dir, c".", libc::O_TMPFILE | libc::O_RDWR | libc::O_EXCL)
    }

    fn try_clone(src: &File, before: &Metadata, dst: File) -> Result<Option<File>> {
        let empty = dst.metadata()?;
        ensure!(
            empty.len() == 0 && empty.nlink() == 0 && empty.dev() == before.dev(),
            "invalid clone target"
        );
        let range = libc::file_clone_range {
            src_fd: i64::from(src.as_raw_fd()),
            src_offset: 0,
            src_length: before.len(),
            dest_offset: 0,
        };
        // SAFETY: both regular files remain open for the ioctl; the range is
        // a valid kernel ABI structure and never names more than the reservation.
        if unsafe { libc::ioctl(dst.as_raw_fd(), libc::FICLONERANGE, &range) } == 0 {
            ensure!(
                dst.metadata()?.len() == before.len(),
                "snapshot clone size mismatch"
            );
            return Ok(Some(dst));
        }
        let err = io::Error::last_os_error();
        // Never replay a clone after any observed change, including a partial write.
        if matches!(
            err.raw_os_error(),
            Some(
                libc::EXDEV
                    | libc::EOPNOTSUPP
                    | libc::EINVAL
                    | libc::ENOTTY
                    | libc::EACCES
                    | libc::EPERM
                    | libc::ENOSYS
            )
        ) && same_identity(before, &src.metadata()?)?
            && same_identity(&empty, &dst.metadata()?)?
        {
            return Ok(None);
        }
        Err(err.into())
    }

    pub(super) fn snapshot(path: &Path, src: &File, before: &Metadata) -> Result<Option<File>> {
        if before.len() == 0 || !btrfs(src) {
            return Ok(None);
        }
        let dir = match std::env::var_os("TMPDIR") {
            Some(tmp) => OpenOptions::new()
                .read(true)
                .custom_flags(libc::O_DIRECTORY | libc::O_NOFOLLOW)
                .open(tmp)
                .ok(),
            None => std::env::var_os("HOME").and_then(|home| cache(Path::new(&home))),
        };
        let Some(dir) = dir else { return Ok(None) };
        let Some(parent) = path.parent() else {
            return Ok(None);
        };
        let Some(dst) = anonymous(&dir, before, &parent.metadata()?) else {
            return Ok(None);
        };
        try_clone(src, before, dst)
    }

    const WINDOW: usize = 2 * 1024 * 1024;
    const BLOCK: usize = 256 * 1024;

    pub(super) fn can_prefetch(size: u64) -> bool {
        size > WINDOW as u64
            && std::thread::available_parallelism().is_ok_and(|n| n.get() >= 4)
            && crate::runtime::address_space().is_some_and(|(limit, used)| {
                limit >= crate::runtime::DEFAULT_WORKER_BYTES && limit.saturating_sub(used) > size
            })
    }

    struct Mapping(*mut libc::c_void, usize);

    // SAFETY: a mapping has one owner, is read-only, and refers only to the
    // unshared O_TMPFILE clone. The reader joins the hasher before returning.
    unsafe impl Send for Mapping {}

    impl Drop for Mapping {
        fn drop(&mut self) {
            // SAFETY: this owns exactly one successful mmap, with its original length.
            unsafe { libc::munmap(self.0, self.1) };
        }
    }

    impl Mapping {
        // Never map the original: it can be truncated during verification.
        fn private(file: &File, offset: u64, len: usize) -> Option<Self> {
            let start = libc::off_t::try_from(offset).ok()?;
            // SAFETY: the clone is never written to. The window lies within
            // its checked length. Populate the next window while hashing.
            let ptr = unsafe {
                libc::mmap(
                    std::ptr::null_mut(),
                    len,
                    libc::PROT_READ,
                    libc::MAP_PRIVATE | libc::MAP_POPULATE,
                    file.as_raw_fd(),
                    start,
                )
            };
            if ptr == libc::MAP_FAILED {
                return None;
            }
            let mapping = Self(ptr, len);
            (!ptr.is_null()).then_some(mapping)
        }

        fn bytes(&self) -> &[u8] {
            // SAFETY: the non-null readable region outlives the returned slice.
            unsafe { std::slice::from_raw_parts(self.0.cast::<u8>(), self.1) }
        }
    }

    enum Chunk {
        Source(Vec<u8>),
        Clone(Mapping),
    }

    fn feed(
        file: &File,
        size: u64,
        private: bool,
        send: std::sync::mpsc::SyncSender<Chunk>,
        pool: std::sync::mpsc::Receiver<Vec<u8>>,
    ) -> Result<bool> {
        let mut offset = 0;
        while offset < size {
            let remaining = size - offset;
            let (chunk, len) = if private {
                let len = remaining.min(WINDOW as u64) as usize;
                let Some(window) = Mapping::private(file, offset, len) else {
                    return Ok(false);
                };
                (Chunk::Clone(window), len)
            } else {
                let len = remaining.min(BLOCK as u64) as usize;
                let mut buf = pool.try_recv().unwrap_or_default();
                buf.try_reserve_exact(len.saturating_sub(buf.len()))?;
                buf.resize(len, 0);
                file.read_exact_at(&mut buf, offset)?;
                (Chunk::Source(buf), len)
            };
            send.send(chunk)
                .map_err(|_| anyhow::anyhow!("snapshot hasher stopped"))?;
            offset += len as u64;
        }
        Ok(true)
    }

    // Keep just two chunks per stream: one being hashed, one being read.
    // None means no helper or mapping was available; restart with read_at.
    fn pipeline(file: &File, size: u64, private: bool) -> Result<Option<String>> {
        use std::sync::mpsc::sync_channel;
        std::thread::scope(|scope| {
            let (send, ready) = sync_channel(0);
            let (recycle, pool) = sync_channel(2);
            let Ok(worker) = std::thread::Builder::new().spawn_scoped(scope, move || {
                let mut hash = Sha256::new();
                for chunk in ready {
                    match chunk {
                        Chunk::Source(buf) => {
                            hash.update(&buf);
                            let _ = recycle.try_send(buf);
                        }
                        Chunk::Clone(window) => hash.update(window.bytes()),
                    }
                }
                format!("{:x}", hash.finalize())
            }) else {
                return Ok(None);
            };
            // feed owns the sender. Join even after a failed read or mapping.
            let complete = feed(file, size, private, send, pool);
            let digest = worker
                .join()
                .map_err(|_| anyhow::anyhow!("snapshot hasher stopped"))?;
            if !complete? {
                return Ok(None);
            }
            ensure!(file.read_at(&mut [0; 1], size)? == 0, "input size changed");
            Ok(Some(digest))
        })
    }

    pub(super) fn digest_source(file: &mut File, size: u64) -> Result<String> {
        match pipeline(file, size, false)? {
            Some(digest) => Ok(digest),
            None => super::digest_file(file, size),
        }
    }

    pub(super) fn digest_clone(file: &mut File, size: u64) -> Result<String> {
        let before = file.metadata()?;
        ensure!(
            before.nlink() == 0 && before.len() == size,
            "invalid private snapshot"
        );
        let digest = match pipeline(file, size, true)? {
            Some(digest) => digest,
            None => super::digest_file(file, size)?,
        };
        ensure!(
            same_identity(&before, &file.metadata()?)?,
            "private snapshot changed"
        );
        Ok(digest)
    }

    #[cfg(test)]
    mod tests {
        use super::*;
        use std::{
            io::{Read, Seek, Write},
            os::unix::fs::{PermissionsExt, symlink},
        };

        #[test]
        fn digest_does_not_move_shared_zip_cursor() -> Result<()> {
            let mut file = tempfile::tempfile()?;
            file.write_all(b"private snapshot")?;
            file.seek(std::io::SeekFrom::Start(3))?;
            let mut helper = file.try_clone()?;
            let digest = super::super::digest_file(&mut helper, 16)?;
            assert_eq!(file.stream_position()?, 3);
            assert_eq!(super::super::digest_file(&mut file, 16)?, digest);
            assert!(super::super::digest_file(&mut helper, 15).is_err());
            assert!(super::super::digest_file(&mut helper, 17).is_err());
            assert_eq!(file.stream_position()?, 3);
            Ok(())
        }

        #[test]
        fn prefetched_source_requires_exact_size() -> Result<()> {
            let mut file = tempfile::tempfile()?;
            file.write_all(&vec![13; 3 * BLOCK + 1])?;
            let size = file.metadata()?.len();
            let expected = super::super::digest_file(&mut file, size)?;
            assert_eq!(pipeline(&file, size, false)?, Some(expected));
            assert!(digest_source(&mut file, size - 1).is_err());
            assert!(digest_source(&mut file, size + 1).is_err());
            assert_eq!(file.stream_position()?, size);
            Ok(())
        }

        #[test]
        fn clone_digest_checks_boundaries_and_preserves_cursor() -> Result<()> {
            let mut file = tempfile::tempfile()?;
            file.write_all(&vec![7; WINDOW])?;
            file.write_all(&vec![23; WINDOW])?;
            file.write_all(b"tail")?;
            file.rewind()?;
            let size = file.metadata()?.len();
            assert_eq!(
                digest_clone(&mut file, size)?,
                super::super::digest_file(&mut file, size)?
            );
            assert_eq!(file.stream_position()?, 0);
            assert!(digest_clone(&mut file, size - 1).is_err());
            assert!(digest_clone(&mut file, size + 1).is_err());
            let mut named = tempfile::NamedTempFile::new()?;
            named.write_all(b"named")?;
            assert!(digest_clone(named.as_file_mut(), 5).is_err());
            Ok(())
        }

        #[test]
        fn no_create_no_symlink_and_no_untrusted_cache() -> Result<()> {
            let home = tempfile::tempdir()?;
            let target = home.path().join(".cache");
            assert!(cache(home.path()).is_none());
            assert!(!target.exists());
            symlink(home.path(), &target)?;
            assert!(cache(home.path()).is_none());
            std::fs::remove_file(&target)?;
            std::fs::create_dir(&target)?;
            std::fs::set_permissions(&target, std::fs::Permissions::from_mode(0o777))?;
            assert!(cache(home.path()).is_none());
            std::fs::set_permissions(&target, std::fs::Permissions::from_mode(0o700))?;
            assert!(cache(home.path()).is_some());
            Ok(())
        }

        #[test]
        fn anonymous_clone_is_private_and_independent_on_btrfs() -> Result<()> {
            let home = tempfile::tempdir_in(".")?;
            let mut source = tempfile::tempfile_in(home.path())?;
            if !btrfs(&source) {
                return Ok(());
            }
            let target = home.path().join(".cache");
            std::fs::create_dir(&target)?;
            let dir = File::open(&target)?;
            source.write_all(&[7; 8192])?;
            let before = source.metadata()?;
            assert!(anonymous(&dir, &before, &dir.metadata()?).is_none());
            let Some(dst) = anonymous(&dir, &before, &home.path().metadata()?) else {
                return Ok(());
            };
            let Some(mut copy) = try_clone(&source, &before, dst)? else {
                return Ok(());
            };
            assert!(same_identity(&before, &source.metadata()?)?);
            let digest = super::super::digest_file(&mut source, before.len())?;
            assert_eq!(copy.metadata()?.nlink(), 0);
            assert_eq!(std::fs::read_dir(target)?.count(), 0);
            source.rewind()?;
            source.write_all(&[1; 8192])?;
            assert_eq!(digest_clone(&mut copy, before.len())?, digest);
            let mut data = vec![];
            copy.read_to_end(&mut data)?;
            assert_eq!(data, vec![7; 8192]);
            Ok(())
        }
    }
}

impl Artifact {
    pub fn open(path: &Path) -> Result<Self> {
        let path = path.canonicalize()?;
        ensure!(
            roots()?.iter().any(|root| path.starts_with(root)),
            "outside allowed roots"
        );
        ensure!(path.is_file(), "expected regular file");
        let mut src = File::open(&path)?;
        let before = src.metadata()?;
        ensure!(before.is_file(), "expected regular file");
        let max =
            std::env::var("DROIDASC_MCP_MAX_APK_BYTES").map_or(Ok(2u64 << 30), |s| s.parse())?;
        ensure!(before.len() <= max, "input exceeds configured budget");
        let reservation = crate::storage::reserve(before.len())?;
        #[cfg(target_os = "linux")]
        let cloned = reflink::snapshot(&path, &src, &before)?;
        #[cfg(target_os = "linux")]
        type HashFile = fn(&mut File, u64) -> Result<String>;
        #[cfg(target_os = "linux")]
        let (source_hash, copy_hash): (HashFile, HashFile) =
            if cloned.is_some() && reflink::can_prefetch(before.len()) {
                (reflink::digest_source, reflink::digest_clone)
            } else {
                (digest_file, digest_file)
            };
        #[cfg(not(target_os = "linux"))]
        let (source_hash, copy_hash) = (digest_file, digest_file);
        #[cfg(not(target_os = "linux"))]
        let cloned: Option<File> = None;
        let (file, size) = match cloned {
            Some(file) => (file, before.len()),
            None => {
                let mut file = tempfile::tempfile()?;
                let size = std::io::copy(&mut src.by_ref().take(before.len()), &mut file)?;
                (file, size)
            }
        };
        reservation.check(size)?;
        let mut file = file;
        let (digest, copy_digest) = std::thread::scope(|scope| -> Result<_> {
            let helper =
                std::thread::Builder::new().spawn_scoped(scope, || source_hash(&mut src, size));
            let copy = copy_hash(&mut file, size);
            let original = match helper {
                Ok(thread) => Some(
                    thread
                        .join()
                        .map_err(|_| anyhow::anyhow!("snapshot verifier stopped"))??,
                ),
                Err(_) => None,
            };
            Ok((original, copy?))
        })?;
        let digest = match digest {
            Some(value) => value,
            None => digest_file(&mut src, size)?,
        };
        ensure!(
            digest == copy_digest
                && same_identity(&before, &src.metadata()?)?
                && same_identity(&before, &path.metadata()?)?,
            "input changed during snapshot"
        );
        let signing_file = file.try_clone()?;
        let Census {
            mut snapshot,
            entries,
            members,
        } = census(file, &path, size)?;
        ensure!(
            entries
                .iter()
                .try_fold(0u64, |n, e| n.checked_add(e.2))
                .is_some_and(|n| n <= max),
            "expanded DEX budget exceeded"
        );
        let mut logical_headers = Vec::new();
        let mut views = Vec::new();
        for (name, id, size) in entries {
            let offsets = match &mut snapshot {
                Snapshot::Raw(file) => dex041::headers(file, size)?,
                Snapshot::Archive(zip) => dex041::headers(zip.by_index(id.unwrap())?, size)?,
            };
            if offsets.is_empty() {
                views.push((name, id, size));
                logical_headers.push(None);
            } else {
                for offset in offsets {
                    let label = if offset == 0 {
                        name.clone()
                    } else {
                        format!("{name}#header={offset}")
                    };
                    views.push((label, id, size));
                    logical_headers.push(Some(offset));
                }
            }
        }
        Ok(Self {
            _reservation: reservation,
            snapshot,
            signing_file,
            members,
            max,
            resource: None,
            symbols: None,
            size,
            digest,
            entries: views,
            logical_headers,
            classes: OnceLock::new(),
            dex_symbols: Default::default(),
            source: None,
            jvm_rendered: None,
            jvm_archives: Default::default(),
            jvm_index: None,
            symbol_cache: None,
            line_cache: None,
            ref_cache: None,
        })
    }
    pub fn bytes(&mut self, index: usize) -> Result<Vec<u8>> {
        let (_, id, size) = self.entries[index];
        let mut data = Vec::new();
        // Leave room for the EOF probe without doubling a full DEX buffer.
        data.try_reserve_exact(usize::try_from(size.saturating_add(1))?)?;
        match &mut self.snapshot {
            Snapshot::Archive(zip) => {
                zip.by_index(id.unwrap())?
                    .take(size.saturating_add(1))
                    .read_to_end(&mut data)?;
            }
            Snapshot::Raw(file) => {
                file.rewind()?;
                file.read_to_end(&mut data)?;
            }
        }
        ensure!(data.len() as u64 == size, "DEX size mismatch");
        ensure!(data.starts_with(b"dex\n"), "invalid DEX");
        if let Some(offset) = self.logical_headers[index] {
            dex041::select(&mut data, offset)?;
        }
        Ok(data)
    }
}

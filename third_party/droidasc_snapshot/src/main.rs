//! Optional local Linux APK snapshot worker.

use serde_json::{json, Value};
use sha2::{Digest, Sha256};
use std::collections::HashSet;
use std::ffi::{CStr, CString};
use std::fs::{self, File, Metadata};
use std::io::{self, BufReader, Read, Seek, SeekFrom, Write};
use std::os::fd::{AsRawFd, FromRawFd};
use std::os::unix::{
    ffi::OsStrExt,
    fs::{FileExt, MetadataExt},
    process::CommandExt,
};
use std::path::Path;
use std::sync::{Condvar, Mutex};

#[cfg(test)]
mod census_tests;

type Probe<T> = Result<T, &'static str>;
const DEX_BYTES: u64 = 1024 * 1024 * 1024;
const LARGE_COPY: u64 = 32 * 1024 * 1024;
const SMALL_PARALLEL: u64 = 8 * 1024 * 1024;
const HASH_BLOCK: usize = 256 * 1024;
const COPY_BLOCK: usize = 1024 * 1024;
const COPY_STACK: usize = 256 * 1024;
const COPY_AS_FLOOR: libc::rlim_t = 64 * 1024 * 1024;
// Bound native preflight allocations; larger directories use the original reader.
const PROBE_DIRECTORY_BYTES: u64 = 512 * 1024;
const EXTENDED_DIRECTORY_BYTES: u64 = 8 * 1024 * 1024;
const MEMORY_LIMIT: &str = "memory-limit";
const MEMORY_LIMIT_MARKER: &[u8] = b"DROIDASC_MCP_MEMORY_LIMIT_EXCEEDED\n";

fn io<T>(result: io::Result<T>) -> Probe<T> {
    result.map_err(|_| "io")
}

fn u16_at(bytes: &[u8], n: usize) -> u16 {
    u16::from_le_bytes(bytes[n..n + 2].try_into().unwrap())
}

fn u32_at(bytes: &[u8], n: usize) -> u32 {
    u32::from_le_bytes(bytes[n..n + 4].try_into().unwrap())
}

fn has_suffix(name: &[u8], suffix: &[u8]) -> bool {
    name.len() >= suffix.len() && name[name.len() - suffix.len()..].eq_ignore_ascii_case(suffix)
}

fn canonical_name(name: &[u8]) -> bool {
    let path = name.strip_suffix(b"/").unwrap_or(name);
    !name.is_empty()
        && name.is_ascii()
        && !name.iter().any(|&c| c < 0x20 || c == b'\\')
        && !(name.len() > 1 && name[0].is_ascii_alphabetic() && name[1] == b':')
        && !path
            .split(|&c| c == b'/')
            .any(|p| p.is_empty() || p == b"." || p == b"..")
}

#[inline(never)]
fn timestamp_extra(mut directory: impl Read, mut bytes: usize) -> Probe<()> {
    let mut field = [0u8; 32];
    while bytes >= 4 {
        io(directory.read_exact(&mut field[..4]))?;
        bytes -= 4;
        let kind = u16_at(&field, 0);
        let length = usize::from(u16_at(&field, 2));
        if kind == 0 && length == 0 {
            break;
        }
        // These two timestamp records cannot replace a name, size, or offset.
        if !matches!((kind, length), (0x000a, 32) | (0x5455, 5)) || length > bytes {
            return Err("extra");
        }
        io(directory.read_exact(&mut field[..length]))?;
        bytes -= length;
    }
    // Accept trailing alignment padding, never another unparsed record.
    while bytes != 0 {
        let take = bytes.min(field.len());
        io(directory.read_exact(&mut field[..take]))?;
        if field[..take].iter().any(|&byte| byte != 0) {
            return Err("extra");
        }
        bytes -= take;
    }
    Ok(())
}

fn census(
    file: &mut File,
    size: u64,
    max_dex: u64,
    extended: bool,
) -> Probe<(usize, Vec<String>, bool, bool)> {
    let eocd = size.checked_sub(22).ok_or("eocd")?;
    let mut end = [0u8; 22];
    io(file.seek(SeekFrom::Start(eocd)))?;
    io(file.read_exact(&mut end))?;
    if u32_at(&end, 0) != 0x06054b50
        || u16_at(&end, 4) != 0
        || u16_at(&end, 6) != 0
        || u16_at(&end, 20) != 0
        || u16_at(&end, 8) != u16_at(&end, 10)
    {
        return Err("eocd");
    }
    let count = usize::from(u16_at(&end, 10));
    let bytes = u64::from(u32_at(&end, 12));
    let central = u64::from(u32_at(&end, 16));
    if count == 0
        || count == u16::MAX as usize
        || bytes
            > if extended {
                EXTENDED_DIRECTORY_BYTES
            } else {
                PROBE_DIRECTORY_BYTES
            }
        || central + bytes != eocd
    {
        return Err("directory");
    }
    // stdlib probes a locator even when the classic fields are not saturated.
    if let Some(location) = eocd.checked_sub(20) {
        let mut marker = [0u8; 4];
        io(file.seek(SeekFrom::Start(location)))?;
        io(file.read_exact(&mut marker))?;
        if marker == *b"PK\x06\x07" {
            return Err("zip64");
        }
    }
    io(file.seek(SeekFrom::Start(central)))?;
    let mut directory = BufReader::new(file.take(bytes));
    let mut offsets = HashSet::new();
    let mut names = HashSet::new();
    if bytes > PROBE_DIRECTORY_BYTES {
        offsets.try_reserve(count).map_err(|_| MEMORY_LIMIT)?;
        names.try_reserve(count).map_err(|_| MEMORY_LIMIT)?;
    }
    let mut dex = Vec::new();
    let (mut jvm, mut manifest, mut expanded, mut seen) = (false, false, 0u64, 0u64);
    let mut header = [0u8; 46];
    for _ in 0..count {
        io(directory.read_exact(&mut header))?;
        let name_bytes = usize::from(u16_at(&header, 28));
        let extra_bytes = usize::from(u16_at(&header, 30));
        let offset = u32_at(&header, 42);
        let uncompressed = u64::from(u32_at(&header, 24));
        // This lane is only a handle census. It does not validate member payloads.
        if u32_at(&header, 0) != 0x02014b50
            || header[6] > 63
            || !matches!(u16_at(&header, 8), 0 | 0x800)
            || !matches!(u16_at(&header, 10), 0 | 8)
            || (extra_bytes != 0 && !extended)
            || u16_at(&header, 32) != 0
            || u16_at(&header, 34) != 0
            || !matches!(u16_at(&header, 40) & 0xf000, 0 | 0x4000 | 0x8000)
            || u32_at(&header, 20) == u32::MAX
            || uncompressed == u32::MAX as u64
            || u64::from(offset) >= central
            || !offsets.insert(offset)
        {
            return Err("member");
        }
        let mut name = read_buffer(name_bytes)?;
        io(directory.read_exact(&mut name))?;
        if extra_bytes != 0 {
            timestamp_extra(&mut directory, extra_bytes)?;
        }
        seen += (46 + name_bytes + extra_bytes) as u64;
        if !canonical_name(&name) {
            return Err("name");
        }
        if has_suffix(&name, b".dex") {
            if uncompressed > max_dex {
                return Err("dex-size");
            }
            dex.try_reserve(1).map_err(|_| MEMORY_LIMIT)?;
            let mut retained = read_buffer(name_bytes)?;
            retained.copy_from_slice(&name);
            dex.push(String::from_utf8(retained).map_err(|_| "name")?);
        }
        jvm |= has_suffix(&name, b".class") || has_suffix(&name, b".jar");
        manifest |= name == b"AndroidManifest.xml";
        if !names.insert(name) {
            return Err("duplicate");
        }
        expanded += uncompressed;
    }
    if seen != bytes || expanded > 4 * DEX_BYTES {
        return Err("directory-bounds");
    }
    Ok((count, dex, jvm, manifest))
}

#[inline(never)]
fn same_identity(left: &Metadata, right: &Metadata) -> bool {
    left.dev() == right.dev()
        && left.ino() == right.ino()
        && left.len() == right.len()
        && left.mtime() == right.mtime()
        && left.mtime_nsec() == right.mtime_nsec()
        && left.ctime() == right.ctime()
        && left.ctime_nsec() == right.ctime_nsec()
}

#[inline(never)]
fn same_file_identity(expected: &Metadata, file: &File) -> Probe<bool> {
    Ok(same_identity(expected, &io(file.metadata())?))
}

fn open_canonical(path: &Path) -> Probe<File> {
    const NO_MAGICLINKS: u64 = 0x02;
    const NO_SYMLINKS: u64 = 0x04;
    const BENEATH: u64 = 0x08;
    let name = CString::new(
        path.strip_prefix("/")
            .map_err(|_| "path")?
            .as_os_str()
            .as_bytes(),
    )
    .map_err(|_| "path")?;
    let root = io(File::open("/"))?;
    let how = [
        u64::from((libc::O_CLOEXEC | libc::O_NOFOLLOW | libc::O_NONBLOCK) as u32),
        0,
        NO_MAGICLINKS | NO_SYMLINKS | BENEATH,
    ];
    // Linux openat2 checks the full path beneath the root fd without symlinks.
    let fd = unsafe {
        libc::syscall(
            libc::SYS_openat2,
            root.as_raw_fd(),
            name.as_ptr(),
            how.as_ptr(),
            std::mem::size_of_val(&how),
        )
    };
    if fd < 0 {
        return Err("openat2");
    }
    Ok(unsafe { File::from_raw_fd(fd as i32) })
}

fn copy_exact(
    source: impl Read,
    size: u64,
    block_fn: impl FnMut(&[u8]) -> Probe<()>,
    buffer_bytes: usize,
) -> Probe<()> {
    copy_buffered(source, size, block_fn, &mut read_buffer(buffer_bytes)?)
}

fn read_buffer(buffer_bytes: usize) -> Probe<Vec<u8>> {
    let mut buffer = Vec::new();
    buffer
        .try_reserve_exact(buffer_bytes)
        .map_err(|_| MEMORY_LIMIT)?;
    buffer.resize(buffer_bytes, 0u8);
    Ok(buffer)
}

fn copy_buffered(
    mut source: impl Read,
    size: u64,
    mut block_fn: impl FnMut(&[u8]) -> Probe<()>,
    buffer: &mut [u8],
) -> Probe<()> {
    let mut remaining = size;
    while remaining > 0 {
        let n = remaining.min(buffer.len() as u64) as usize;
        let read = io(source.read(&mut buffer[..n]))?;
        if read == 0 {
            return Err("source-short");
        }
        remaining -= read as u64;
        block_fn(&buffer[..read])?;
    }
    if io(source.read(&mut buffer[..1]))? != 0 {
        return Err("source-grew");
    }
    Ok(())
}

#[inline(never)]
fn copy_range(
    source: &File,
    snapshot: &File,
    mut offset: u64,
    end: u64,
    buf: &mut [u8],
) -> Probe<()> {
    while offset < end {
        let want = (end - offset).min(buf.len() as u64) as usize;
        let read = io(source.read_at(&mut buf[..want], offset))?;
        if read == 0 {
            return Err("source-short");
        }
        io(snapshot.write_all_at(&buf[..read], offset))?;
        offset += read as u64;
    }
    Ok(())
}

fn copy_halves(source: &File, snapshot: &File, size: u64, slab: &mut [u8]) -> Probe<bool> {
    let middle = (size / 2) & !4095;
    let (left, right) = slab.split_at_mut(COPY_BLOCK / 2);
    std::thread::scope(|scope| {
        let Ok(second) = spawn_worker(
            scope,
            SnapshotTask::Copy(source, snapshot, middle, size, right),
        ) else {
            return Ok(false);
        };
        let first = copy_range(source, snapshot, 0, middle, left);
        let last = second.join();
        first?;
        last.map_err(|_| "thread")??;
        if io(source.read_at(&mut [0u8; 1], size))? != 0 {
            return Err("source-grew");
        }
        Ok(true)
    })
}

#[inline(never)]
fn has_filesystem(snapshot: &File, kind: libc::c_long) -> bool {
    let mut fs_type = std::mem::MaybeUninit::<libc::statfs>::uninit();
    unsafe {
        libc::fstatfs(snapshot.as_raw_fd(), fs_type.as_mut_ptr()) == 0
            && fs_type.assume_init().f_type == kind
    }
}

#[inline(never)]
fn clone_into(
    source: &File,
    snapshot: &File,
    before: &Metadata,
    no_replay: &mut bool,
) -> Probe<()> {
    let empty = io(snapshot.metadata())?;
    let range = libc::file_clone_range {
        src_fd: i64::from(source.as_raw_fd()),
        src_offset: 0,
        src_length: before.len(),
        dest_offset: 0,
    };
    if unsafe { libc::ioctl(snapshot.as_raw_fd(), libc::FICLONERANGE, &range) } == 0 {
        // A successful clone already materialized private data, even before the hard cap.
        *no_replay = true;
        return Ok(());
    }
    let error = io::Error::last_os_error().raw_os_error();
    if clone_left_unchanged(error, source, snapshot, before, &empty) {
        return Err("clone-unsupported");
    }
    *no_replay = true;
    Err("clone")
}

#[cold]
fn clone_left_unchanged(
    error: Option<i32>,
    source: &File,
    snapshot: &File,
    before: &Metadata,
    empty: &Metadata,
) -> bool {
    matches!(
        error,
        Some(
            libc::EACCES
                | libc::EINVAL
                | libc::ENOSYS
                | libc::ENOTTY
                | libc::EPERM
                | libc::EXDEV
                | libc::EOPNOTSUPP
        )
    ) && snapshot
        .metadata()
        .is_ok_and(|now| pending_matches(empty, &now))
        && same_file_identity(before, source).unwrap_or(false)
}

#[inline(never)]
fn hash(file: &mut File, len: u64, reserved: Option<&mut [u8]>) -> Probe<[u8; 32]> {
    io(file.rewind())?;
    let mut owned;
    let buffer = match reserved {
        Some(buffer) => buffer,
        None => {
            owned = read_buffer(HASH_BLOCK)?;
            &mut owned
        }
    };
    let mut digest = Sha256::new();
    copy_buffered(
        file,
        len,
        |block| {
            digest.update(block);
            Ok(())
        },
        buffer,
    )?;
    Ok(digest.finalize().into())
}

struct Slot {
    buffer: Option<Vec<u8>>,
    ready: usize,
}

struct Transfer {
    slots: [Slot; 2],
    closed: bool,
}

struct Ahead {
    transfer: Mutex<Transfer>,
    wake: Condvar,
}

impl Ahead {
    #[inline(never)]
    fn take(&self, i: usize, filled: bool) -> Option<(Vec<u8>, usize)> {
        let mut t = self.transfer.lock().unwrap_or_else(|e| e.into_inner());
        loop {
            let slot = &mut t.slots[i];
            if (slot.ready != 0) == filled {
                if let Some(buf) = slot.buffer.take() {
                    return Some((buf, slot.ready));
                }
            }
            if t.closed {
                return None;
            }
            t = self.wake.wait(t).unwrap_or_else(|e| e.into_inner());
        }
    }

    #[inline(never)]
    fn offer(&self, i: usize, buffer: Vec<u8>, ready: usize) {
        let mut t = self.transfer.lock().unwrap_or_else(|e| e.into_inner());
        t.slots[i] = Slot {
            buffer: Some(buffer),
            ready,
        };
        self.wake.notify_one();
    }
}

struct CloseOnExit<'a>(&'a Ahead);

impl Drop for CloseOnExit<'_> {
    fn drop(&mut self) {
        let mut t = self.0.transfer.lock().unwrap_or_else(|e| e.into_inner());
        t.closed = true;
        self.0.wake.notify_all();
    }
}

#[inline(never)]
fn read_ahead(file: &File, len: u64, ahead: &Ahead) -> Probe<[u8; 32]> {
    let _close = CloseOnExit(ahead);
    let mut offset = 0;
    let mut i = 0;
    while offset < len {
        let (mut buf, _) = ahead.take(i, false).ok_or("thread")?;
        let want = (len - offset).min(buf.len() as u64) as usize;
        let n = io(file.read_at(&mut buf[..want], offset))?;
        if n == 0 {
            return Err("source-short");
        }
        offset += n as u64;
        ahead.offer(i, buf, n);
        i ^= 1;
    }
    if io(file.read_at(&mut [0u8; 1], len))? != 0 {
        return Err("source-grew");
    }
    Ok([0; 32])
}

#[inline(never)]
fn digest_ahead(file: &mut File, len: u64, buffers: [Vec<u8>; 2]) -> Probe<[u8; 32]> {
    let ahead = Ahead {
        transfer: Mutex::new(Transfer {
            slots: buffers.map(|buf| Slot {
                buffer: Some(buf),
                ready: 0,
            }),
            closed: false,
        }),
        wake: Condvar::new(),
    };
    let computed = std::thread::scope(|scope| {
        let cancel = CloseOnExit(&ahead);
        let Ok(worker) = spawn_worker(scope, SnapshotTask::ReadAhead(file, len, &ahead)) else {
            return Ok(None);
        };
        let mut digest = Sha256::new();
        let mut remaining = len;
        let mut i = 0;
        while remaining != 0 {
            let Some((buf, n)) = ahead.take(i, true) else {
                break;
            };
            digest.update(&buf[..n]);
            remaining -= n as u64;
            ahead.offer(i, buf, 0);
            i ^= 1;
        }
        drop(cancel);
        worker.join().map_err(|_| "thread")??;
        if remaining > 0 {
            return Err("source-short");
        }
        Ok(Some(digest.finalize().into()))
    })?;
    if let Some(digest) = computed {
        return Ok(digest);
    }
    let transfer = ahead
        .transfer
        .into_inner()
        .unwrap_or_else(|e| e.into_inner());
    let mut existing = transfer.slots.into_iter().next().and_then(|s| s.buffer);
    hash(file, len, existing.as_deref_mut())
}

#[inline(never)]
fn hash_pair_ahead(
    snapshot: &mut File,
    source: &mut File,
    len: u64,
) -> Probe<([u8; 32], [u8; 32])> {
    let reserve = || Ok::<_, &'static str>([read_buffer(HASH_BLOCK)?, read_buffer(HASH_BLOCK)?]);
    let (Ok(left), Ok(right)) = (reserve(), reserve()) else {
        return hash_pair(snapshot, source, len);
    };
    let verified = std::thread::scope(|scope| {
        let Ok(worker) = spawn_worker(scope, SnapshotTask::HashAhead(snapshot, len, left)) else {
            return Ok(None);
        };
        let second = digest_ahead(source, len, right);
        Ok(Some((worker.join().map_err(|_| "thread")??, second?)))
    })?;
    match verified {
        Some(pair) => Ok(pair),
        None => hash_pair(snapshot, source, len),
    }
}

enum SnapshotTask<'a> {
    Copy(&'a File, &'a File, u64, u64, &'a mut [u8]),
    Digest(&'a mut File, u64, Option<&'a mut [u8]>),
    ReadAhead(&'a File, u64, &'a Ahead),
    HashAhead(&'a mut File, u64, [Vec<u8>; 2]),
}

// Share the closure/return type across both uses of spawn_scoped. Keeping one
// code instance also keeps the static image smaller for low address-space caps.
#[inline(never)]
fn spawn_worker<'scope, 'env>(
    scope: &'scope std::thread::Scope<'scope, 'env>,
    task: SnapshotTask<'scope>,
) -> io::Result<std::thread::ScopedJoinHandle<'scope, Probe<[u8; 32]>>> {
    let mut builder = std::thread::Builder::new();
    if !matches!(&task, SnapshotTask::Digest(..)) {
        builder = builder.stack_size(COPY_STACK);
    }
    builder.spawn_scoped(scope, move || match task {
        SnapshotTask::Copy(input, output, begin, end, buf) => {
            copy_range(input, output, begin, end, buf)?;
            Ok([0; 32])
        }
        SnapshotTask::Digest(file, len, reserved) => hash(file, len, reserved),
        SnapshotTask::ReadAhead(file, len, ahead) => read_ahead(file, len, ahead),
        SnapshotTask::HashAhead(file, len, buffers) => digest_ahead(file, len, buffers),
    })
}

fn hash_pair(snapshot: &mut File, source: &mut File, len: u64) -> Probe<([u8; 32], [u8; 32])> {
    // Reserve both buffers before spawning in the newly eligible size range.
    let mut reserved = if len < LARGE_COPY {
        match read_buffer(2 * HASH_BLOCK) {
            Ok(buffer) => Some(buffer),
            Err(_) => return Ok((hash(snapshot, len, None)?, hash(source, len, None)?)),
        }
    } else {
        None
    };
    let (mut first_buffer, mut second_buffer) = match reserved.as_mut() {
        Some(buffer) => {
            let (first, second) = buffer.split_at_mut(HASH_BLOCK);
            (Some(first), Some(second))
        }
        None => (None, None),
    };
    let verified = std::thread::scope(|s| {
        let Ok(receiver) = spawn_worker(
            s,
            SnapshotTask::Digest(snapshot, len, first_buffer.as_deref_mut()),
        ) else {
            return Ok(None);
        };
        let second = hash(source, len, second_buffer.as_deref_mut());
        let first = receiver.join().map_err(|_| "thread")?;
        Ok(Some((first?, second?)))
    })?;
    match verified {
        Some(pair) => Ok(pair),
        None => Ok((
            hash(snapshot, len, first_buffer)?,
            hash(source, len, second_buffer)?,
        )),
    }
}

fn open_at_io(dir: &File, name: &CStr, flags: i32, mode: libc::mode_t) -> io::Result<File> {
    let fd = unsafe {
        libc::openat(
            dir.as_raw_fd(),
            name.as_ptr(),
            flags | libc::O_CLOEXEC | libc::O_NOFOLLOW,
            mode,
        )
    };
    if fd < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(unsafe { File::from_raw_fd(fd) })
}

fn open_at(dir: &File, name: &CStr, flags: i32, mode: libc::mode_t) -> Probe<File> {
    io(open_at_io(dir, name, flags, mode))
}

#[inline(never)]
fn same_object(left: &File, right: &File) -> Probe<bool> {
    let (a, b) = (io(left.metadata())?, io(right.metadata())?);
    Ok((a.dev(), a.ino()) == (b.dev(), b.ino()))
}

const INPUT_DIR: &CStr = c"input";
const LINK_PROBE: &CStr = c".droidasc-link-probe";

fn anonymous_file(dir: &File) -> Probe<File> {
    open_at(dir, c".", libc::O_RDWR | libc::O_TMPFILE, 0o666).map_err(|_| "tmpfile")
}

fn link_anonymous(file: &File, dir: &File, name: &CStr) -> Probe<()> {
    let rc = unsafe {
        libc::linkat(
            file.as_raw_fd(),
            c"".as_ptr(),
            dir.as_raw_fd(),
            name.as_ptr(),
            libc::AT_EMPTY_PATH,
        )
    };
    if rc != 0 {
        return Err("link");
    }
    Ok(())
}

fn inode(meta: &Metadata) -> (u64, u64) {
    (meta.dev(), meta.ino())
}

fn unlink_owned(dir: &File, name: &CStr, owned: (u64, u64)) -> Probe<()> {
    let named = open_at(dir, name, libc::O_PATH, 0)?;
    if inode(&io(named.metadata())?) != owned {
        return Err("changed");
    }
    if unsafe { libc::unlinkat(dir.as_raw_fd(), name.as_ptr(), 0) } != 0 {
        return Err("io");
    }
    Ok(())
}

fn pending_matches(saved: &Metadata, now: &Metadata) -> bool {
    now.is_file() && now.nlink() == 0 && same_identity(saved, now)
}

fn published_from(pending: &Metadata, published: &Metadata) -> bool {
    // linkat changes nlink and may advance ctime, not the data or other metadata.
    pending.nlink() == 0
        && published.nlink() == 1
        && published.is_file()
        && inode(pending) == inode(published)
        && pending.len() == published.len()
        && (pending.mtime(), pending.mtime_nsec()) == (published.mtime(), published.mtime_nsec())
        && (pending.mode(), pending.uid(), pending.gid())
            == (published.mode(), published.uid(), published.gid())
}

struct Scratch {
    root: File,
    dir: File,
    name: CString,
    canary: Option<File>,
    published_inode: Option<(u64, u64)>,
    retain: bool,
}

impl Scratch {
    fn new(root: File, name: CString, no_replay: &mut bool) -> Probe<Self> {
        if unsafe { libc::mkdirat(root.as_raw_fd(), INPUT_DIR.as_ptr(), 0o777) } != 0 {
            return Err("io");
        }
        let dir = open_at(&root, INPUT_DIR, libc::O_DIRECTORY, 0).map_err(|_| {
            // mkdir succeeded, but there is no owned directory handle to roll back.
            *no_replay = true;
            "scratch-rollback"
        })?;
        Ok(Self {
            root,
            dir,
            name,
            canary: None,
            published_inode: None,
            retain: false,
        })
    }

    fn output(&mut self) -> Probe<File> {
        // Check link permission on this directory and filesystem without linking APK bytes.
        // Use a separate inode: a dropped last link cannot generally be recreated.
        let probe = anonymous_file(&self.dir)?;
        let owned = inode(&io(probe.metadata())?);
        link_anonymous(&probe, &self.dir, LINK_PROBE)?;
        self.canary = Some(probe);
        unlink_owned(&self.dir, LINK_PROBE, owned).map_err(|why| {
            if why == "changed" {
                why
            } else {
                "probe-cleanup"
            }
        })?;
        self.canary = None;
        anonymous_file(&self.dir)
    }

    fn visible_dir(&self, root: &Path) -> Probe<File> {
        let visible_root = open_canonical(root)?;
        let visible_dir = open_at(&visible_root, INPUT_DIR, libc::O_DIRECTORY, 0)?;
        if !same_object(&self.root, &visible_root)? || !same_object(&self.dir, &visible_dir)? {
            return Err("changed");
        }
        Ok(visible_dir)
    }

    fn remove_owned_dir(&self) -> Probe<()> {
        let named = open_at(&self.root, INPUT_DIR, libc::O_DIRECTORY, 0)?;
        if !same_object(&self.dir, &named)? {
            return Err("changed");
        }
        if unsafe {
            libc::unlinkat(
                self.root.as_raw_fd(),
                INPUT_DIR.as_ptr(),
                libc::AT_REMOVEDIR,
            )
        } != 0
        {
            return Err("scratch-rollback");
        }
        Ok(())
    }

    fn rollback_for_replay(&self, root: &Path) -> Probe<()> {
        self.visible_dir(root).map_err(|_| "changed")?;
        self.remove_owned_dir()?;
        let visible_root = open_canonical(root).map_err(|_| "changed")?;
        if !same_object(&self.root, &visible_root)? {
            return Err("changed");
        }
        match open_at_io(&visible_root, INPUT_DIR, libc::O_PATH, 0) {
            Err(e) if e.raw_os_error() == Some(libc::ENOENT) => Ok(()),
            _ => Err("scratch-rollback"),
        }
    }

    fn publish(&mut self, snapshot: &File, pending: &Metadata) -> Probe<()> {
        link_anonymous(snapshot, &self.dir, &self.name)?;
        // A failed exclusive link (including EEXIST) never claims the destination.
        self.published_inode = Some(inode(pending));
        Ok(())
    }

    fn published_name_matches(&self, root: &Path, expected: &Metadata) -> Probe<bool> {
        let visible_dir = self.visible_dir(root)?;
        let named_copy = open_at(&visible_dir, &self.name, libc::O_PATH, 0)?;
        let named = io(named_copy.metadata())?;
        Ok(named.is_file() && named.nlink() == 1 && same_identity(expected, &named))
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        if !self.retain {
            if let Some(owned) = self.published_inode {
                let _ = unlink_owned(&self.dir, &self.name, owned);
            }
            if let Some(meta) = self.canary.as_ref().and_then(|probe| probe.metadata().ok()) {
                let _ = unlink_owned(&self.dir, LINK_PROBE, inode(&meta));
            }
            let _ = self.remove_owned_dir();
        }
    }
}

fn cpu_count() -> Probe<i32> {
    let mut set = unsafe { std::mem::zeroed::<libc::cpu_set_t>() };
    if unsafe { libc::sched_getaffinity(0, std::mem::size_of_val(&set), &mut set) } != 0 {
        return Err("affinity");
    }
    Ok(unsafe { libc::CPU_COUNT(&set) })
}

fn run(request: &Path, no_replay: &mut bool, limits: &Limits) -> Probe<Vec<u8>> {
    let v: Value = serde_json::from_slice(&io(fs::read(request))?).map_err(|_| "request")?;
    let original = Path::new(v["path"].as_str().ok_or("request")?);
    let max = v["max_input_bytes"].as_u64().ok_or("request")?;
    let reserved = v["reserved_input_bytes"].as_u64().ok_or("request")?;
    let response_bytes = v["max_output_bytes"]
        .as_u64()
        .ok_or("request")?
        .min(256 * 1024);
    let root = Path::new(v["root"].as_str().ok_or("request")?);
    if !original.is_absolute()
        || !root.is_absolute()
        || !original
            .extension()
            .is_some_and(|s| s.eq_ignore_ascii_case("apk"))
        || io(fs::canonicalize(original))? != original
        || !v["allowed_roots"]
            .as_array()
            .ok_or("request")?
            .iter()
            .any(|allowed| {
                allowed
                    .as_str()
                    .is_some_and(|name| Path::new(name).is_absolute() && original.starts_with(name))
            })
    {
        return Err("path");
    }
    let mut source = open_canonical(original)?;
    let before = io(source.metadata())?;
    let size = before.len();
    let mtime_ns = i128::from(before.mtime()) * 1_000_000_000 + i128::from(before.mtime_nsec());
    let mtime_ns = i64::try_from(mtime_ns).map_err(|_| "mtime")?;
    let root_fd = open_canonical(root)?;
    let root_stat = io(root_fd.metadata())?;
    let roomy = matches!(limits.address_space, Some((_, cap)) if cap >= COPY_AS_FLOOR);
    let same_device = before.dev() == root_stat.dev();
    if !before.is_file()
        || size == 0
        || size > reserved
        || size > max
        || !root_stat.is_dir()
        || (same_device
            && !(roomy && size >= LARGE_COPY && has_filesystem(&root_fd, libc::BTRFS_SUPER_MAGIC)))
    {
        return Err("storage");
    }
    // Unsupported archives may fall back only before touching snapshot storage.
    // Reuse the optional worker's existing headroom threshold. Lower caps
    // keep the small census and existing Python fallback eligibility.
    let preview = census(&mut source, size, max.min(DEX_BYTES), roomy);
    if !same_file_identity(&before, &source)? {
        *no_replay = true;
        return Err("changed");
    }
    let expected = preview?;
    let budget =
        2048u64.saturating_add((original.as_os_str().as_bytes().len() as u64).saturating_mul(6));
    if budget > response_bytes {
        return Err("response-budget");
    }
    io(source.rewind())?;
    if !same_file_identity(&before, &source)? {
        *no_replay = true;
        return Err("changed");
    }
    let cpus = if size >= LARGE_COPY {
        cpu_count()?
    } else if size >= SMALL_PARALLEL {
        cpu_count().unwrap_or(1)
    } else {
        1
    };
    let parallel = cpus > 1;
    if same_device && !parallel {
        return Err("storage");
    }
    let name = CString::new(original.file_name().ok_or("path")?.as_bytes()).map_err(|_| "path")?;
    let mut scratch = Scratch::new(root_fd, name, no_replay)?;
    let start = scratch.output().and_then(|snapshot| {
        if same_device {
            clone_into(&source, &snapshot, &before, no_replay)?;
        }
        limits.commit()?;
        Ok(snapshot)
    });
    let mut snapshot = match start {
        Ok(snapshot) => snapshot,
        Err(why) if *no_replay || matches!(why, "changed" | "probe-cleanup") => {
            *no_replay = true;
            return Err(why);
        }
        Err(why) => {
            scratch.rollback_for_replay(root).map_err(|error| {
                *no_replay = true;
                error
            })?;
            return Err(why);
        }
    };
    *no_replay = true;
    let mut inline_digest = Sha256::new();
    if same_device {
        // Verify the cloned inode and source independently below.
    } else if parallel
        && size >= LARGE_COPY
        && roomy
        && has_filesystem(&snapshot, libc::TMPFS_MAGIC)
    {
        let mut slab = read_buffer(COPY_BLOCK)?;
        if !copy_halves(&source, &snapshot, size, &mut slab)? {
            copy_buffered(
                &mut source,
                size,
                |block| io(snapshot.write_all(block)),
                &mut slab,
            )?;
        }
    } else {
        copy_exact(
            &mut source,
            size,
            |block| {
                if !parallel {
                    inline_digest.update(block);
                }
                io(snapshot.write_all(block))
            },
            COPY_BLOCK,
        )?;
    }
    io(snapshot.flush())?;
    let saved = io(snapshot.metadata())?;
    if !saved.is_file()
        || saved.len() != size
        || saved.nlink() != 0
        || saved.dev() != root_stat.dev()
        || inode(&saved) == inode(&before)
    {
        return Err("copy-identity");
    }
    let (first, second) = if size >= LARGE_COPY
        && roomy
        && cpus >= 4
        && !same_device
        && has_filesystem(&snapshot, libc::TMPFS_MAGIC)
    {
        hash_pair_ahead(&mut snapshot, &mut source, size)?
    } else if parallel {
        hash_pair(&mut snapshot, &mut source, size)?
    } else {
        (
            inline_digest.finalize().into(),
            hash(&mut source, size, None)?,
        )
    };
    let current = open_canonical(original).map_err(|_| "changed")?;
    if first != second
        || !same_file_identity(&before, &current)?
        || !same_file_identity(&before, &source)?
        || !pending_matches(&saved, &io(snapshot.metadata())?)
    {
        return Err("changed");
    }
    let actual = census(&mut snapshot, size, max.min(DEX_BYTES), roomy).map_err(|why| {
        if why == MEMORY_LIMIT {
            why
        } else {
            "changed"
        }
    })?;
    if actual != expected {
        return Err("changed");
    }
    let (count, dex, jvm, manifest) = actual;
    let mut capabilities = Vec::new();
    if !dex.is_empty() {
        capabilities.push("dex");
    }
    if jvm {
        capabilities.push("jvm-class-inventory");
    }
    if manifest {
        capabilities.push("manifest");
    }
    capabilities.extend(["signing", "archive"]);
    let ids = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut random = [0u8; 18];
    io(io(File::open("/dev/urandom"))?.read_exact(&mut random))?;
    let mut encoded_id = [0u8; 24];
    for (c, out) in random.chunks_exact(3).zip(encoded_id.chunks_exact_mut(4)) {
        out.copy_from_slice(&[
            ids[(c[0] >> 2) as usize],
            ids[((c[0] & 3) << 4 | c[1] >> 4) as usize],
            ids[((c[1] & 15) << 2 | c[2] >> 6) as usize],
            ids[(c[2] & 63) as usize],
        ]);
    }
    let mut encoded_digest = [0u8; 64];
    let hex = b"0123456789abcdef";
    for (byte, out) in first.into_iter().zip(encoded_digest.chunks_exact_mut(2)) {
        out[0] = hex[(byte >> 4) as usize];
        out[1] = hex[(byte & 15) as usize];
    }
    let id = std::str::from_utf8(&encoded_id).map_err(|_| "json")?;
    let digest = std::str::from_utf8(&encoded_digest).map_err(|_| "json")?;
    let mut response = serde_json::to_vec(&json!({"status":"ok", "session":{
        "analysis_id":id, "path":original, "size_bytes":size, "modified_ns":mtime_ns,
        "sha256":digest, "entry_count":count, "dex_count":dex.len(), "artifact_type":"apk",
        "capabilities":capabilities}}))
    .map_err(|_| "json")?;
    if response.len() as u64 > response_bytes {
        return Err("response-budget");
    }
    response.push(b'\n');

    let final_source = open_canonical(original).map_err(|_| "changed")?;
    let pending = io(snapshot.metadata())?;
    if !pending_matches(&saved, &pending)
        || !same_file_identity(&before, &final_source)?
        || !same_file_identity(&before, &source)?
    {
        return Err("changed");
    }
    scratch.visible_dir(root).map_err(|_| "changed")?;
    scratch.publish(&snapshot, &pending)?;
    let published = io(snapshot.metadata())?;
    if !published_from(&pending, &published)
        || !scratch
            .published_name_matches(root, &published)
            .map_err(|_| "changed")?
    {
        return Err("changed");
    }
    scratch.retain = true;
    Ok(response)
}

struct Limits {
    address_space: Option<(libc::rlimit, libc::rlim_t)>,
    old_death_signal: i32,
}

fn set_address_space(value: libc::rlimit) -> Probe<()> {
    if unsafe { libc::setrlimit(libc::RLIMIT_AS, &value) } != 0 {
        return Err("limit");
    }
    Ok(())
}

impl Limits {
    fn preflight(parent: libc::pid_t) -> Probe<Self> {
        if unsafe { libc::getppid() } != parent {
            return Err("parent");
        }
        let mut old_death_signal = 0i32;
        if unsafe { libc::prctl(libc::PR_GET_PDEATHSIG, &mut old_death_signal, 0, 0, 0) } != 0 {
            return Err("prctl");
        }
        let address_space =
            if let Some(value) = std::env::var_os("DROIDASC_MCP_WORKER_MEMORY_BYTES") {
                let configured = value
                    .to_str()
                    .and_then(|limit| limit.parse::<libc::rlim_t>().ok())
                    .ok_or("limit")?;
                let mut old = libc::rlimit {
                    rlim_cur: 0,
                    rlim_max: 0,
                };
                if unsafe { libc::getrlimit(libc::RLIMIT_AS, &mut old) } != 0 {
                    return Err("limit");
                }
                let cap = configured.min(old.rlim_max);
                // The soft limit covers preflight; the hard limit stays restorable until copy.
                set_address_space(libc::rlimit {
                    rlim_cur: cap,
                    rlim_max: old.rlim_max,
                })?;
                Some((old, cap))
            } else {
                None
            };
        if unsafe { libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL, 0, 0, 0) } != 0 {
            if let Some((old, _)) = address_space {
                set_address_space(old).map_err(|_| "restore")?;
            }
            return Err("prctl");
        }
        if unsafe { libc::getppid() } != parent {
            return Err("parent");
        }
        Ok(Self {
            address_space,
            old_death_signal,
        })
    }

    fn commit(&self) -> Probe<()> {
        if let Some((_, cap)) = self.address_space {
            set_address_space(libc::rlimit {
                rlim_cur: cap,
                rlim_max: cap,
            })?;
        }
        Ok(())
    }

    fn restore(&self) -> Probe<()> {
        if let Some((old, _)) = self.address_space {
            set_address_space(old)?;
        }
        if unsafe { libc::prctl(libc::PR_SET_PDEATHSIG, self.old_death_signal, 0, 0, 0) } != 0 {
            return Err("prctl");
        }
        Ok(())
    }
}

fn exec_legacy(argv: &[std::ffi::OsString], report: bool, reason: &str) -> ! {
    if report {
        eprintln!("DROIDASC_NATIVE_SNAPSHOT:fallback:{reason}");
    }
    let error = std::process::Command::new(&argv[2]).args(&argv[3..]).exec();
    eprintln!("Could not execute the original worker: {error}");
    std::process::exit(1);
}

fn main() {
    let argv: Vec<_> = std::env::args_os().collect();
    if argv.len() != 6 || argv[4] != "droidasc_mcp.analysis_session" {
        std::process::exit(2);
    }
    let parent = argv[1].to_str().and_then(|v| v.parse().ok()).unwrap_or(0);
    let report = std::env::var_os("DROIDASC_PROBE_REPORT").is_some_and(|value| value == "1");
    let limits = match Limits::preflight(parent) {
        Ok(limits) => limits,
        Err("parent" | "restore") => std::process::exit(122),
        Err(why) => exec_legacy(&argv, report, why),
    };
    let mut no_replay = false;
    match run(Path::new(&argv[5]), &mut no_replay, &limits) {
        Ok(response) => {
            if report {
                eprintln!("DROIDASC_NATIVE_SNAPSHOT:ok");
            }
            if io::stdout().lock().write_all(&response).is_err() {
                std::process::exit(1);
            }
        }
        Err(MEMORY_LIMIT) if no_replay => {
            // run() has already unwound Scratch. Do not allocate a response or replay.
            let _ = io::stderr().lock().write_all(MEMORY_LIMIT_MARKER);
            std::process::exit(122);
        }
        Err(why) if no_replay => {
            if report {
                eprintln!("DROIDASC_NATIVE_SNAPSHOT:rejected:{why}");
            }
            let (code, message) = match why {
                "changed" | "source-short" | "source-grew" | "copy-identity" => {
                    ("input_changed", "Artifact changed during snapshot")
                }
                "response-budget" => (
                    "response_limit",
                    "Artifact inventory exceeds the metadata budget",
                ),
                _ => ("invalid_artifact", "Native snapshot could not complete"),
            };
            println!(
                "{}",
                json!({"status":"error", "code":code, "message":message})
            );
        }
        Err(why) => {
            if limits.restore().is_err() {
                std::process::exit(122);
            }
            exec_legacy(&argv, report, why);
        }
    }
}

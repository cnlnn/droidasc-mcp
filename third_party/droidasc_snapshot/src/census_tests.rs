use super::{
    census, clone_left_unchanged, digest_ahead, hash, read_buffer, spawn_worker, timestamp_extra,
    Ahead, CloseOnExit, Probe, Slot, SnapshotTask, Transfer, DEX_BYTES, HASH_BLOCK,
    PROBE_DIRECTORY_BYTES,
};
use std::fs::File;
use std::io::{Cursor, Write};
use std::os::fd::FromRawFd;
use std::sync::{Condvar, Mutex};

fn field(kind: u16, payload: &[u8]) -> Vec<u8> {
    let len = u16::try_from(payload.len()).unwrap();
    [kind.to_le_bytes().as_slice(), &len.to_le_bytes(), payload].concat()
}

fn appended<T: AsRef<[u8]>>(buffer: &mut Vec<u8>, value: T) {
    buffer.extend_from_slice(value.as_ref());
}

struct Entry<'a> {
    name: &'a str,
    extra: &'a [u8],
    offset: Option<u32>,
}

fn entry<'a>(name: &'a str, extra: &'a [u8]) -> Entry<'a> {
    Entry {
        name,
        extra,
        offset: None,
    }
}

fn anonymous_fixture() -> File {
    let fd = unsafe { libc::memfd_create(c"snapshot-fixture".as_ptr(), libc::MFD_CLOEXEC) };
    assert!(fd >= 0, "{}", std::io::Error::last_os_error());
    unsafe { File::from_raw_fd(fd) }
}

fn fixture(entries: &[Entry<'_>]) -> (File, u64, u64) {
    let mut zip = Vec::new();
    let mut central = Vec::new();
    for Entry {
        name,
        extra,
        offset,
    } in entries
    {
        let actual_offset = u32::try_from(zip.len()).unwrap();
        let name_len = u16::try_from(name.len()).unwrap().to_le_bytes();
        let mut local = [0u8; 30];
        local[..4].copy_from_slice(b"PK\x03\x04");
        local[4] = 20;
        local[26..28].copy_from_slice(&name_len);
        appended(&mut zip, local);
        appended(&mut zip, name);

        let mut record = [0u8; 46];
        record[..4].copy_from_slice(b"PK\x01\x02");
        record[4] = 20;
        record[6] = 20;
        record[28..30].copy_from_slice(&name_len);
        record[30..32].copy_from_slice(&u16::try_from(extra.len()).unwrap().to_le_bytes());
        record[42..46].copy_from_slice(&offset.unwrap_or(actual_offset).to_le_bytes());
        appended(&mut central, record);
        appended(&mut central, name);
        appended(&mut central, extra);
    }
    let offset = u32::try_from(zip.len()).unwrap().to_le_bytes();
    let central_len = u32::try_from(central.len()).unwrap();
    let count = u16::try_from(entries.len()).unwrap().to_le_bytes();
    appended(&mut zip, central);
    appended(&mut zip, b"PK\x05\x06\0\0\0\0");
    appended(&mut zip, count);
    appended(&mut zip, count);
    appended(&mut zip, central_len.to_le_bytes());
    appended(&mut zip, offset);
    appended(&mut zip, [0, 0]);

    let mut file = anonymous_fixture();
    file.write_all(&zip).unwrap();
    (file, zip.len() as u64, u64::from(central_len))
}

fn inspect(entries: &[Entry<'_>], extended: bool) -> Probe<(usize, Vec<String>, bool, bool)> {
    let (mut file, len, _) = fixture(entries);
    census(&mut file, len, DEX_BYTES, extended)
}

#[test]
fn supported_timestamp_lengths_and_terminal_padding_consume_exact_bytes() {
    for padding in [0, 1, 2, 3, 4, 7, 911 * 4 + 3] {
        let mut raw = field(0x5455, &[1, 0, 0, 0, 0]);
        appended(&mut raw, field(0x000a, &[0; 32]));
        raw.resize(raw.len() + padding, 0);
        let consumed = raw.len();
        appended(&mut raw, b"next-record");
        let mut cursor = Cursor::new(raw);
        assert_eq!(timestamp_extra(&mut cursor, consumed), Ok(()));
        assert_eq!(cursor.position(), consumed as u64);
    }
}

#[test]
fn malformed_or_nonsemantic_out_of_scope_fields_stay_out_of_scope() {
    let mut truncated = field(0x000a, &[0; 32]);
    truncated.pop();
    let cases = [
        truncated,
        field(0x000a, &[0; 31]),
        field(0x5455, &[0; 6]),
        field(0, &[0]),
        field(0xcafe, b"fixture"),
        field(0x0001, &[]),
        field(0x7075, &[0; 5]),
        [field(0, &[]), field(0x000a, &[0; 32])].concat(),
        [field(0x000a, &[0; 32]), b"abc".to_vec()].concat(),
    ];
    for extra in cases {
        assert_eq!(timestamp_extra(extra.as_slice(), extra.len()), Err("extra"));
        assert!(inspect(&[entry("assets/example.txt", &extra)], true).is_err());
    }
}

#[test]
fn expanded_census_preserves_handle_fields_and_narrow_lane() {
    let timestamp = field(0x000a, &[0; 32]);
    let entries = [
        entry("AndroidManifest.xml", &timestamp),
        entry("z.dex", &timestamp),
        entry("assets/example.jar", &[]),
        entry("A.DEX", &[]),
        entry("assets/", &[]),
    ];
    assert_eq!(inspect(&entries, false), Err("member"));
    assert_eq!(
        inspect(&entries, true),
        Ok((5, vec!["z.dex".into(), "A.DEX".into()], true, true))
    );
}

#[test]
fn expanded_census_preserves_duplicate_and_name_rejection() {
    let timestamp = field(0x000a, &[0; 32]);
    let first = entry("assets/example.txt", &timestamp);
    let duplicate = entry("assets/example.txt", &timestamp);
    assert_eq!(inspect(&[first, duplicate], true), Err("duplicate"));

    let first = entry("assets/example.txt", &timestamp);
    let mut reused_offset = entry("assets/another.txt", &timestamp);
    reused_offset.offset = Some(0);
    assert_eq!(inspect(&[first, reused_offset], true), Err("member"));
    assert_eq!(
        inspect(&[entry("assets/\u{4e2d}.txt", &timestamp)], true),
        Err("name")
    );
}

#[test]
fn expanded_census_streams_past_previous_directory_boundary() {
    let timestamp = field(0x000a, &[0; 32]);
    let names: Vec<_> = (0..6_000)
        .map(|index| format!("assets/fixture-{index:05}.txt"))
        .collect();
    let entries: Vec<_> = names.iter().map(|name| entry(name, &timestamp)).collect();
    let (mut file, len, central) = fixture(&entries);
    assert!(central > PROBE_DIRECTORY_BYTES);
    assert_eq!(census(&mut file, len, DEX_BYTES, false), Err("directory"));
    assert_eq!(
        census(&mut file, len, DEX_BYTES, true),
        Ok((entries.len(), vec![], false, false))
    );
}

#[test]
fn rejected_clone_only_replays_with_both_original_identities_unchanged() {
    let source = anonymous_fixture();
    let snapshot = anonymous_fixture();
    source.set_len(4096).unwrap();
    let before = source.metadata().unwrap();
    let empty = snapshot.metadata().unwrap();
    let unsupported = Some(libc::EOPNOTSUPP);

    assert!(clone_left_unchanged(
        unsupported,
        &source,
        &snapshot,
        &before,
        &empty
    ));
    assert!(!clone_left_unchanged(
        Some(libc::EIO),
        &source,
        &snapshot,
        &before,
        &empty
    ));

    source.set_len(4097).unwrap();
    assert!(!clone_left_unchanged(
        unsupported,
        &source,
        &snapshot,
        &before,
        &empty
    ));
    let current = source.metadata().unwrap();
    snapshot.set_len(1).unwrap();
    assert!(!clone_left_unchanged(
        unsupported,
        &source,
        &snapshot,
        &current,
        &empty
    ));
}
fn hash_buffers() -> [Vec<u8>; 2] {
    [
        read_buffer(HASH_BLOCK).unwrap(),
        read_buffer(HASH_BLOCK).unwrap(),
    ]
}

#[test]
fn ahead_hash_matches_full_read_and_rejects_length_changes() {
    let mut sample = anonymous_fixture();
    let bytes = (0..(3 * HASH_BLOCK + 51))
        .map(|i| (i % 251) as u8)
        .collect::<Vec<_>>();
    let len = bytes.len() as u64;
    sample.write_all(&bytes).unwrap();
    let expected = hash(&mut sample, len, None).unwrap();
    assert_eq!(digest_ahead(&mut sample, len, hash_buffers()), Ok(expected));
    assert_eq!(
        digest_ahead(&mut sample, len + 1, hash_buffers()),
        Err("source-short")
    );
    assert_eq!(
        digest_ahead(&mut sample, len - 1, hash_buffers()),
        Err("source-grew")
    );
}

fn panic_fixture() -> Ahead {
    Ahead {
        transfer: Mutex::new(Transfer {
            slots: hash_buffers().map(|buf| Slot {
                buffer: Some(buf),
                ready: 0,
            }),
            closed: false,
        }),
        wake: Condvar::new(),
    }
}

#[test]
fn consumer_panic_wakes_reader_without_recycling_taken_slot() {
    let file = anonymous_fixture();
    let len = (5 * HASH_BLOCK) as u64;
    file.set_len(len).unwrap();
    let ahead = panic_fixture();
    let stopped = std::panic::catch_unwind(|| {
        std::thread::scope(|scope| {
            let _close = CloseOnExit(&ahead);
            let _producer =
                spawn_worker(scope, SnapshotTask::ReadAhead(&file, len, &ahead)).unwrap();
            let _held = ahead.take(0, true).unwrap();
            panic!("test consumer panic before recycling");
        })
    });
    assert!(stopped.is_err());
}

#[test]
fn producer_panic_wakes_digest_waiting_for_slot() {
    let ahead = panic_fixture();
    std::thread::scope(|scope| {
        let producer = scope.spawn(|| {
            let _close = CloseOnExit(&ahead);
            panic!("test producer panic before filling");
        });
        assert!(ahead.take(0, true).is_none());
        assert!(producer.join().is_err());
    });
}

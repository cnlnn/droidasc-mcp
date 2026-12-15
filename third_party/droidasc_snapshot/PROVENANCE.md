# Optional Linux snapshot worker source

The crate source shipped in the canonical source archive is based on the local
`small-parallel-reserved-lean` APK snapshot experiment. The current worker adds
an optional two-range copy on tmpfs for the large, multicore path. Each range
uses half of the existing copy slab. Insufficient address-space headroom or a
refused helper launch keeps the existing serial copy. The private copy, both
complete digests, and final identity/publication checks remain in place.
Standard wheels do not contain this executable or its manifest, and installing
or building them does not need Rust. The Python fallback remains available.

The extended classic ZIP census is available only with the existing native
headroom. It streams larger central directories and recognizes framed NTFS and
extended timestamp records plus terminal zero padding. ZIP64, interpreted
Unicode extras, ambiguous or malformed records, and unsupported formats retain
the pre-copy fallback. These native eligibility checks do not limit Python loads.

For eligible multicore loads with the existing large-copy headroom, a same-device
Btrfs scratch directory can use a bounded `FICLONERANGE`. It clones into the
anonymous inode, then independently reads and hashes the source and private
inode before the existing census, identity and publication checks. The existing
scratch routing is unchanged. A rejected clone may fall back only when the
source and empty anonymous target are still unchanged; an accepted clone is
never replayed.

For large cross-device tmpfs copies at the existing native headroom and with
four or more affinity-visible CPUs, post-copy verification may read ahead
into two 256 KiB slots per digest. Each digest still independently reads its
descriptor from offset zero through EOF after the copy. The two slots own
the input buffers; a stopped reader or consumer wakes the other. Failure
to allocate the slots or start the helpers retains ordinary hashing. The
extra read-ahead does not apply to the same-device clone path.

Current worker build inputs have these SHA-256 hashes:

| Input | SHA-256 |
| --- | --- |
| `Cargo.toml` | `383e9f571d6c5d9e8df15a0cf64e4a5c8e27adb70bf70d1a2cc3e7a9bdbeec33` |
| `Cargo.lock` | `dce1acaef919cf7b20b233d5630e3ffb61ad891c84f2eb779b2c17b5b77b210c` |
| `src/main.rs` | `feac81cd9d84d5459896c1a963cdde8afa16e1f85e09f1b89b4c220594c8ee51` |

## Offline build

From the unpacked canonical source archive, use a provisioned Cargo cache and
the Linux x86-64 GNU toolchain. The qualified local build used Arch Linux
Rust 1.100.0 (`0ef1bc386`), LLVM/LLD 23.1.5, GCC
`16.2.1+r23+gd564253eb6c8-1`, and glibc `2.44+r78+gfcfb867c58ab-1`.

```sh
export RUSTFLAGS='-Ctarget-feature=+crt-static'
cargo rustc --release --offline --locked --manifest-path third_party/droidasc_snapshot/Cargo.toml -- -Copt-level=s
cargo test --release --offline --locked --manifest-path third_party/droidasc_snapshot/Cargo.toml
```

For an empty `CARGO_HOME`, supply a previously generated Cargo vendor directory
using `--config 'source.crates-io.replace-with="snapshot-local"'` and
`--config 'source.snapshot-local.directory="/absolute/path/to/vendor"'` for
both commands. Generate that directory from a provisioned cache via
`cargo vendor --offline --locked --versioned-dirs`; it is not part of the
source or standard wheel. `--offline` fails if an input is missing rather than
downloading it. Pass the Cargo configuration options before `--` on the
`cargo rustc` command. The final crate-only size flag keeps the optional
static image small without changing dependency flags. The executable is
`third_party/droidasc_snapshot/target/release/native-snapshot-probe` unless
`CARGO_TARGET_DIR` is set.

The local wheel staging script pins the target to `x86_64-unknown-linux-gnu`,
records the crate-only size flag separately from shared Rust flags, and
remaps the build root and vendored sources to `/snapshot-build` and
`/cargo/vendor`. This removes build-specific paths that otherwise remain in
stripped binaries, for example in dependency panic locations. To stage a
separate local wheel from the canonical artifacts and provisioned sources:

```sh
python scripts/build_snapshot_wheel.py canonical.tar.gz canonical.whl local-native/ \
  --offline --vendor-dir /absolute/path/to/vendor
```

With the earlier source (`8f0be943...`), two independent extractions and vendor
paths on the documented builder produced a byte-identical static PIE
(`ET_DYN`, no `PT_INTERP` or `DT_NEEDED`), SHA-256 `bcdb9318...`. That same
earlier source before registry path remapping produced `f568efea...`. The
new source identity and exact ELF digest are recorded in the local wheel seal;
digests are not portable across unqualified toolchains or targets. The
staged wheel has the same distribution coordinate as its canonical input;
it is a local replacement, not a second publishable file at that coordinate.
See `NOTICE` for the separate binary redistribution review boundary.

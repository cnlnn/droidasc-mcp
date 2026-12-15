# Local Linux snapshot wheel

The standard wheel and source build still use Python for artifact snapshots.
The source archive includes the locked Rust worker source, but no alternate
snapshot executable, Cargo registry or compiler. Building the standard package
does not invoke Cargo. The optional builder below is for local development on
Linux x86-64 with a GNU Rust toolchain, `cargo`, `readelf` and an environment
with `packaging` installed (for example `uv sync --locked --extra dev`).

Build the canonical source archive and Linux wheel together, then build the
optional variant into a **different** directory. Example for version 0.2.5 and
CPython 3.11 or newer:

```sh
uv build --offline --out-dir dist/canonical
uv run --no-sync python scripts/build_snapshot_wheel.py \
  dist/canonical/droidasc_mcp-0.2.5.tar.gz \
  dist/canonical/droidasc_mcp-0.2.5-cp311-abi3-linux_x86_64.whl \
  dist/local-native --offline --prefer-native
```

Use the actual wheel filename from the first command. The worker's dependencies
must already be in the Cargo cache, or provide `--vendor-dir` pointing to a
local directory from `cargo vendor --offline --locked --versioned-dirs`. The
builder checks the canonical package bytes and metadata, builds with the sdist's
`Cargo.lock`, checks for a static x86-64 PIE, and records source, compiler flags
and ELF identity with the wheel payload. Only the worker crate is optimized
for size. The builder preserves the existing members, regenerates
`RECORD`, and refuses to overwrite an output wheel. See
[worker source provenance](../third_party/droidasc_snapshot/PROVENANCE.md).

Install only the desired variant into its isolated development environment.
`--prefer-native` makes this local wheel prefer the packaged worker on eligible
Linux x86-64 APK loads without an environment setting. Omit that build option
to select the worker manually with `DROIDASC_MCP_SNAPSHOT_BACKEND=native`.
`DROIDASC_MCP_SNAPSHOT_BACKEND=python` overrides the local marker. The canonical
wheel remains on Python. The local preference also uses Python when an active
site directory has an executable `.pth` startup line, when the worker can
import `sitecustomize` or an enabled `usercustomize`, or when the installed
CPython startup layout cannot be established. A path-only `.pth` file is
compatible unless it makes one of those hooks importable. This does not change explicit native
selection. An unavailable native executable or an unsupported native preflight
uses Python; a failed copy after work has begun is not replayed.

If the caller already puts `TMPDIR` on the same Btrfs device as the APK, the
optional worker can use a bounded reflink for eligible large APKs. The worker
hashes the original and private inode independently before publication. The
server does not redirect temporary storage or change its memory budget. Do not
move a working tmpfs configuration solely to enable cloning; it does not win
for every APK or filesystem layout.

For large cross-device tmpfs copies with four or more CPUs in the worker's
affinity and the existing native address-space headroom, bounded read-ahead
overlaps complete original and private reads with their respective SHA-256
updates. Both still check EOF after the copy and before private publication.
A refused helper launch or allocation keeps the ordinary verification path;
this does not change the server's memory setting or storage routing.

The canonical and local wheels have identical package names, versions and tags.
They are alternative builds, not separately installable products. Do not upload
the local variant as a release: the source notice is not a complete distribution
review of the statically linked executable and toolchain libraries.

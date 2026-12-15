# Local acceptance checks

## Array type references and discovery schemas, 2026-12-02

On the same original F-Droid APK, RC8 misses the rank-1 return type in
`Apk$1.newArray` and rank-2 return type in `GridLayout$Axis.groupArcsByFirstVertex`
when querying the root classes. Fixed Qtty and independent Baksmali confirm both
declarations. `apk_find_type_references(type_array_scope="include_components")`
adds them with their original descriptor, DEX entry and dimensions. The exact
query results and raw instruction tool are unchanged. Evidence:
`artifacts/type-array-xrefs-gap-20261202/`.

In an isolated exact-RC8 projection, removing only automatic output property
titles shrinks the normal 51-tool discovery payload from 548,631 to 406,374
bytes. All input schemas, explicit annotations and validation rules remain.
Twelve fresh SDK pairs per APK give discovery paired medians of -6.46 ms on
F-Droid (10/12) and -5.11 ms on Taobao (8/12), with matching complete Manifest
replies and both hashes verified. This is not a change to APK load or proof of
peer parity. Evidence: `artifacts/output-title-discovery-20261202/sdk-paired/receipt.json`.

### Regenerating schemas for another dependency combination

Compile both caches on the locked runtime as usual. Run the same two scripts
on the current source with the other actual MCP/Pydantic installation, passing
`--output /path/to/proof/input_schemas.json` and
`--output /path/to/proof/output_schemas.json`, respectively. Run
`python scripts/merge_schema_compatibility.py src/droidasc_mcp /path/to/proof`
on the primary runtime. The merge refuses any source, schema or ordering change
and records exact input version pairs and output Pydantic versions. Run both
compilers with `--check` in each runtime. An unknown pair or stale document still
rebuilds on the active runtime. The per-call SDK validators are unchanged.

## Declaration callers and focused cold-path changes, 2026-12-02

On the original Syncthing APK, Qtty's method xrefs find `MeasurePassDelegate`
from `IntrinsicMeasurable.maxIntrinsicHeight(I)I`. RC7 finds 41 references
whose raw operands match the declaration, not the call at code-unit offset 29
of `classes3.dex` verified by Baksmali. `reference_view="declaration_candidates"`
keeps those raw references, and adds separately marked evidence for the
supplied hierarchy. The new query returns all 52 physical sites, including
offset 29 with the original `NodeCoordinator` operand. It does not claim
runtime dispatch or count Qtty's unique methods as physical sites.
Evidence: `artifacts/declaration-callers-gap-20261202/`.

In a one-file projection of exact RC7, a single-task thread replaces the
general executor without changing the copy order, the thread count or the
two complete independent digests. Eight paired first-load calls each show
Termux and WeChat faster by paired medians of 6.0 and 8.7 ms (7/8 each).
F-Droid, which does not enter the large-file branch, changes by +0.1 ms.
Termux's launch-through-handle time does not improve in this test. An
actual cancelled MCP call leaves no worker, scratch or retry; forced thread
start failure still takes the checked serial path. Evidence:
`artifacts/snapshot-single-task-rc7-20261202/`.

Separating the unchanged shared chunk header from the private ARSC parser
lets AXML avoid the unused resource-table import. Eight exact-RC7 paired
client runs per APK preserve the complete Manifest, tool catalogs, handle and
independent snapshot checks. The Manifest RPC paired median improves 15.7 ms
on F-Droid (8/8) and 19.9 ms on Taobao (7/8); launch-through-complete
Manifest improves 18.1 and 16.3 ms. This does not change the APK load path or
prove parity with the peer. Evidence:
`artifacts/first-manifest-rc7-20261202/axml-ab/receipt.json`.

The installed RC8 wheel repeats the Syncthing witness with the same 52
physical sites and original instruction. The combined candidate uses the
standard Python snapshot path; neither guarded prearm nor a reduced hash is
included. The exact installed Linux CPython 3.13 wheel passes 770 selected
tests with zero failures or skips. Both compiled schema checks and vendor
regeneration pass; 137 adapter and 80 engine files match their archives.
Wheel `cd37b12f5d49ea2cbc714a76fd44b03e7964b02d5cb89f6d04c1eb83ab458073`,
sdist `775ce37d7720fbb8ff5e1d3f9183e1b6708a688d91c20eb77af50684bc95401a`.
Eight fresh SDK client pairs against pinned aimard on each APK
still show a paired spawn-through-Manifest gap of +47.2 ms on F-Droid and
+89.8 ms on Taobao. Tool discovery is +36.0/+37.0 ms and load is +43.2/+25.1 ms;
the complete Manifest RPC is -13.3/+19.6 ms. These are separate matched
comparisons, not a subtraction from the earlier RC7 comparison. Evidence:
`artifacts/declaration-callers-rc8-20261202/{installed-syncthing-callers.json,paired-client/receipt.json}`.

## Supplied class-to-interface declaration navigation RC7, 2026-12-02

On the original Syncthing APK, `invoke-virtual` at code-unit offset 29 in
`classes3.dex` names `NodeCoordinator.maxIntrinsicHeight(I)I`. RC6 cannot
navigate from that operand to a declaration. RC7's explicit
`declaration_view="class_interfaces"` finds the exact supplied declaration
on `IntrinsicMeasurable`, using its path through `Measurable`. It separately
reports the unavailable `java/lang/Object` and leaves the raw call operand
and the prior modes unchanged. Independent Baksmali and pinned Qtty agree on
the declaration; this is not runtime method resolution. Evidence:
`artifacts/class-interface-declaration-rc7-20261202/installed-syncthing-navigation.json`.

Installed Linux CPython 3.13 regression: 630 selected tests, no failures or
skips. Exact wheel `690ab0f793ad842d6570a7623a692c33945756455115b16dbe4652cd8a7fd9e5`,
sdist `1d87f0b9d5dd47b14705b918c110b2c562f5ada0b985140bd7ade4ae00dbc1db`.
The original wheel and sdist each passed clean pip installation and an
upgrade from the public v0.2.5 wheel using the exact engine pin via the
isolated Git mirror. All 80 engine files matched; only the rebuilt sdist's
native extension differs from the canonical wheel at the binary level.
Anonymous installation and native Windows remain unverified for RC7.

With the real MCP SDK, default discovery changes from 18 to 51 tools and
no longer advertises 15 legacy names. The explicit `legacy` profile keeps
the same 18 names, not necessarily the same schemas. Seven exercised old
calls work with both profiles; the observed `input_id` change is independently
reproduced using the identical ordered inputs and the changed engine version.
Evidence: `artifacts/class-interface-declaration-rc7-20261202/local-delivery-proof/`.

### RC7 first complete Manifest through the real SDK client

Eight counterbalanced fresh stdio pairs per APK run initialize, discover all
tools, load, and read all compact Manifest component rows without XML. The SDK
performs its normal call validation. RC7 uses `structured_only=true`;
the peer uses its normal Manifest API. Files and bytecode are primed. All
component identities match (61 F-Droid, 741 Taobao); six F-Droid `enabled`
values differ on unresolved resources, and Taobao's shared rows all match.
The product's private file is checked independently outside timing; the peer
does not supply a comparable private copy.

| Stage, paired median RC7 minus aimard | F-Droid | Taobao |
| --- | ---: | ---: |
| Initialize | +2.3 ms | -7.3 ms |
| Tool discovery | +37.1 ms | +34.3 ms |
| Load RPC | +41.2 ms | +33.3 ms |
| Full compact Manifest RPC | +5.2 ms | +34.9 ms |
| Spawn to complete Manifest | +87.7 ms | +106.3 ms |

Discovery returns 51 versus 25 tools (normalized catalog: 538,684 versus
48,896 bytes). This is a measured cost, not evidence that identical
catalogs would have the same gap. Raw request-only diagnostics without
normal client output validation give different results and are not used
for this comparison. Evidence: `artifacts/first-manifest-rc7-20261202/paired-client/receipt.json`.

## Supplied parent-interface declaration navigation RC6, 2026-12-02

`apk_get_method_relationships(declaration_view="interfaces")` explicitly
looks up a raw interface owner's full method descriptor in supplied parent
interfaces. It pages multiple declarations and unavailable branches without
selecting an effective target, and preserves the pre-existing default.

On the original Syncthing APK, installed RC5 returns `interface_out_of_scope`
in its superclass view. Installed RC6 retains the original `invoke-interface`
at code-unit offset 14 in `classes.dex` and finds the unique exact `SendChannel`
declaration in `classes5.dex`. The next Smali request succeeds; independent
Baksmali confirms the original operand, both parent interfaces and the exact
declaration. The APK digest and handle closure agree with the RC5 control.
Evidence: `artifacts/interface-declaration-rc6-20261202/installed-syncthing-navigation.json`.

Exact Linux wheel `3264ecc5b56daadbcb0ef50ceef857194f5f8b25e2c4877536389ef53f5ec10f`
and sdist `099a611d6a40d5b7c0433b78344fce56726201b9e4f4b92802a366adeca622b1`.
The installed CPython 3.13 package passed 539 selected tests with no failures
or skips. The two schema checks passed; 136 adapter and 80 engine files match
the archives. This is not public dependency resolution or Windows acceptance.

An unmodified build of Qtty `4e6d890d...` embeds JADX 1.5.6; its JAR digest
is `44fa26a42243dd26c22929f7ff3bc91330463822197bb482b85418b0322c9ea5`.
On the same Syncthing and F-Droid inputs, its loopback callee API finds the
same respective declaration classes. For Syncthing it emits the JADX alias
`mo11641trySendJP2dKIU`, while RC6 retains the DEX name `trySend-JP2dKIU` and
the original call location. This is a two-case feature comparison, not an
end-to-end timing comparison or runtime dispatch proof. Evidence:
`artifacts/qtty-pinned-live-20261202/loopback-callees-receipt.json`.

## Native directory-proof ablation, 2026-12-02

An isolated optional Linux native worker replaced the second ZIP census with
a SHA-256 binding of the exact validated central directory and EOCD, including
the separately probed ZIP64 locator bytes. The existing whole-file digests,
source and scratch identity checks, and fallback boundary remained unchanged.
Thirteen Rust tests passed. A central-record mutation preserving the previous
summary invalidates the binding; a local-record mutation outside the binding
still changes the whole-file digest.

Twelve counterbalanced direct-worker pairs per original APK measured paired
candidate minus control medians of -0.10/-1.13/-1.04/+3.08/-2.48 ms on F-Droid,
Termux, Taobao, WeChat and Douyin, respectively. Both executables used the native
path without replay, returned the same handle, matched an independently hashed
private copy, and left no scratch. This warm-input, Btrfs-to-tmpfs subprocess
ablation is not an MCP or peer comparison. The result is mixed; this code is
not adopted. Evidence: `artifacts/snapshot-census-proof-20261202/direct-native.json`.

## Supplied superclass declaration navigation RC5, 2026-12-02

`apk_get_method_relationships(declaration_view="superclass")` follows the
supplied superclass chain for the exact operand name, parameters and return
type. The existing default relationship view and raw calls are unchanged.
Only entries identified by the prepared owner index are opened. Missing,
restricted or malformed declarations do not become confirmed targets;
interface lookup and runtime target resolution are not performed.

The installed RC5 wheel reproduced the original F-Droid `invoke-static` at
code-unit offset 2 in `classes.dex`, navigated to the third superclass in
`classes2.dex` as independently read by Baksmali, and opened its exact Smali.
The original operand, APK digest and handle cleanup agree with RC4. The
installed Linux CPython 3.13 selected regression passed 536 cases without
failures or skips. Both schema registries checked clean; 136 wheel runtime
members and 80 engine files matched their inputs. The canonical wheel is
`b790412aa75c8f7cf465373bc91bcd9e642f98b97c5835589c9a04888a94ae05`;
the sdist is `585520b20069ae05a7fbc84143809a15fd322f9cac6cf7e72f8330830ac17aeb`.
Evidence: `artifacts/superclass-declaration-rc5-20261202/`.

Ordinary pip clean installs of the exact wheel and sdist, and an upgrade from
the published Linux 0.2.5 wheel, passed with a per-process rewrite of the
engine Git URL to the one-commit local mirror. All three preserve the exact
package dependency metadata, verify 80 engine files, pass `pip check` and
exercise real stdio including handle closure. Direct public preflight still
fails on the same exact pair with GitHub `not our ref`. This does not establish
public resolution or Windows acceptance. Evidence:
`artifacts/superclass-declaration-rc5-20261202/mirror-proof/observed-v3/result.json`.

Six counterbalanced fresh stdio triplets per APK compare the exact standard
RC4/RC5 packages with pinned aimard `848c711f...`, using warm file cache and
symmetrically primed bytecode. RC5 / peer first-load RPC p50 in milliseconds:
F-Droid 58.73/17.73, Termux 160.59/79.42, Taobao 137.32/97.51, WeChat
318.76/264.94, Douyin 379.85/486.32. The peer does not retain the same
independently verified private snapshot. The numbers measure current distance,
not an RC5 speed improvement or universal parity. Evidence:
`artifacts/superclass-declaration-rc5-20261202/matched-peer-load/receipt.json`.

Separately, genuinely compiling schemas under MCP 2.3.0 / Pydantic 2.14.4
produces the same 66 input and 41 output schema bodies as the locked versions.
A local-only derivative that selects exact validated caches makes fresh F-Droid
stdio launch-through-handle 284.93 ms faster by paired median, with 8/8 wins
in that profile. The same trial with the locked profile is 18.90 ms slower
by paired median and wins 3/8. First-load RPC time after initialize is nearly
unchanged. RC5 does not adopt this variant. The new assets were generated by
the two SDK toolchains, not relabeled. Evidence:
`artifacts/class-prefix-rc4-20261202/schema-toolchain-compare/install-timing/timing-receipt.json`.

## Class prefix and locked offline RC4, 2026-12-02

`apk_list_classes(prefix_case_sensitive=false)` matches a literal dotted or
Dalvik prefix without regard to case, independently of `query`. The existing
case-sensitive default continues to use the same prepared-directory lookup.
DEX-only, JVM, mixed and selected-AAB cases cover original origins, prefix
versus substring behavior, Unicode case mapping and pagination.

The exact x86-64 Linux wheel SHA-256 is
`3909d65a71acf4a0e6183b08fec02b15691c58cf7785c9f6265416ba47fdf9d4`;
the source archive SHA-256 is
`22767ed4e158c6a573ad4201685f970a66e3308087e7668bbccd6db07204fae2`.
On the original Termux APK, RC3 and RC4 return the same strict and substring
results. Uppercase prefix with the new option recovers the same six exact
class/DEX origins as the original spelling and Baksmali, with pages at offsets
0 and 3. An interior-only prefix and independently strict mismatched query
both return zero. Installed CPython 3.13 regression: 733 selected passes, no
failures or skips, with 136 adapter and 80 engine file digests checked.
Evidence: `artifacts/class-prefix-rc4-20261202/{installed-termux-prefix.json,installed-regression.xml,distribution-engine-identity.json}`.

The RC3 loose companion resolves MCP 2.3.0 and Pydantic 2.14.4; that combination
correctly rejects both precompiled protocol assets written for MCP 2.2.0 and
Pydantic 2.13.5, rebuilding SDK contracts on each startup. In ten alternating
fresh stdio pairs for each APK, changing only the two cache version markers of
the exact RC3 environment disables the 66 input/41 output caches without
changing any of 51 advertised tool contracts. It adds paired medians of
358.14 ms (F-Droid) and 356.39 ms (Termux) from launch to validated handle.
Both were slower in all ten pairs; the already-initialized RPC does not show
the same penalty. Handles, original/private hashes and cleanup match.
Evidence: `artifacts/offline-schema-startup-20261202/causal-ab/receipt.json`.

The new separate RC4 Linux x86-64 CPython 3.13 companion ZIP embeds the frozen
dependency pins as `constraints.txt` (SHA-256 of ZIP
`b89ca20315f8b38b734f4c256cec5fb477045eef22ef325806b94c931d995b69`).
Two builds are byte-identical. Ordinary offline pip clean install and an
upgrade from the real drifting RC3 restore the 66/41 hits using the bundle's
`--constraint constraints.txt` command, without changing the cache validation
or canonical wheel. Both pass `pip check`, bind installed runtime bytes to the
archives and pass a real stdio prefix/snapshot smoke test. This does not
establish public dependency resolution or Windows release acceptance.
Evidence: `artifacts/class-prefix-rc4-20261202/offline-companion-proof/result.json`.

In a separate comparison of the two real companion bundles, six alternating
fresh stdio pairs per APK use the same detached CPython 3.13.17 binary. The
old RC3 / locked RC4 launch-through-handle medians are 804.70 / 605.03 ms for
F-Droid and 899.11 / 700.23 ms for Termux; paired saves are 202.28 and 201.78 ms,
with all twelve runs faster. RPCs after initialize do not improve. This is a
deployment comparison with both application and dependency changes, not the
cache-only attribution. Exact runtime identity, original/private digests,
and cleanup pass. Evidence: `artifacts/offline-schema-startup-20261202/deployed-ab/receipt.json`.

The public-engine preflight now runs against the downloaded canonical wheel
and sdist before the standard-consumer workflow prepares the Smali fixture.
It fetches the exact packaged commit in a new repository with user Git
configuration disabled and verifies that the pinned engine subdirectory
contains its build metadata. On the frozen RC4 pair, GitHub rejects the
`3076ba5d...` pin with `not our ref`; the older public `a6f96b8...` control
fetches correctly but does not carry both required legacy DEX layout fixes.
The check does not change release metadata or the installed runtime.

On the exact installed RC4 worker, a separate eight-round-per-APK cross-device
ablation preserved the two independent full SHA-256 reads after copy flush.
Reusing the healthy copy thread for verification moved paired medians by
-0.41/-1.28/+1.79 ms on Termux/Syncthing/Douyin, respectively. Reducing
verification reads from 256 to 64 KiB was slower on all three; 1 MiB reads
were mixed (+0.54/-0.89/-0.23 ms). No arm is adopted. This is direct
Btrfs-to-tmpfs measurement, not stdio or a cold-disk benchmark.
Evidence: `artifacts/snapshot-copy-executor-20261202/{paired.py,receipt.json}`.

## Exact member lookup and local RC3 install, 2026-12-02

On the original Termux APK, the Linux `7de57f99...` RC2 fails the
default `apk_search_members` call at the MCP result validator. Its worker
returns `scope="declarations_in_supplied_files"`, which was missing from
the shared response contract. The frozen `0.2.6rc3` standard wheel
restores the default three substring results for `Logger.logDebug`.
The opt-in `exact_name` mode returns both overloads on two one-row pages
and excludes `logDebugExtended`. Both complete signatures match Baksmali;
independent disassembly returns four and three instructions. The original
APK hash and selected `classes.dex` are retained. Ambiguous method replies
provide a copyable selector scoped to the original DEX entry; the request
must still select one full descriptor before analysis proceeds.

- Canonical cp311-abi3 wheel: `3e22519d86c2d4b998086b2753854219794cbb85f209949286c9bc95da5c7605`.
- Canonical source: `56d61baf9fcf6f432f530ecbbb9af0a61b5f4eaa4fa4bde43c955fa4023d414c`.
- Linux CPython 3.13 installed regression: 666 selected tests with no
  failures or skips; built-in input/output schemas match the code, with
  136 adapter and 80 engine runtime files verified against the artifacts.
- Fresh Linux virtual environments on CPython 3.10.18, 3.11.13, and
  3.12.13 each pass the same 44 focused installed cases, with no failures or
  skips. The 3.11 and 3.12 environments install the exact abi3 wheel; the
  3.10 wheel is built from the canonical sdist and has SHA-256
  `2d187764d7123cc11f8e481a581886b4ad27d6ea7609d7643a4e4b9dc9ac22a8`.
  The test dependencies come from the project lock except pytest; the
  same private engine is installed explicitly in each environment.
- The separate CPython 3.13 offline companion
  `5093e61ab14d58fb1c1d4313e2f0d41a266d9e45563c0f5ec44c0290ced6f3f8`
  supports a clean pip install and upgrades from v0.2.5 and the preceding
  RC2 companion. All use local files without Git or network, follow the
  same exact-member handoff over stdio, and pass `pip check`. The derivative
  changes only its own `METADATA`, `WHEEL`, and `RECORD`; the canonical
  wheel still references the original Git pin. This is not public pip or
  Windows release acceptance.

Evidence under `artifacts/member-search-rc3-20261202/`:
`installed-termux-members.json`, `installed-regression.xml`,
`distribution-engine-identity.json`, `linux-python/logs/`, and
`offline-companion-proof/result.json`.

A separate Linux x86-64 local-native derivative, SHA-256
`a227ec8057a1dc4240578ab8c5ead4bcf432674eeccd4effd33030889fca2b75`,
was built from the same canonical artifacts. On Termux and F-Droid the
process trace shows a Python worker for both the standard and local default
lanes. Explicit `DROIDASC_MCP_SNAPSHOT_BACKEND=native` starts a native
worker with no Python retry on either input. Normalized handles and
independent private SHA-256 match in all lanes and cleanup leaves no scratch.
This is a routing/materialized-copy control, not a native latency comparison.
See `optional-native/receipt.json`.

## One-query APK and explicit platform hierarchy, 2026-12-02

Load the APK and a specific platform JAR explicitly, then pass its
`platform_analysis_id` to `apk_get_class_hierarchy(hierarchy_view="navigation")`.
The new query leases both handles, keeps DEX definitions ahead of JAR
definitions, and traverses only supplied base ClassFiles. It records the
physical JAR and class digests, separates the three forms of JAR hierarchy
edge, and reports external definitions rather than checking the system
classpath. The standalone JAR query and the default DEX query are unchanged.

Installed Linux wheel SHA-256:
`7de57f99a5b805c4c1f74d417c06bdb4b903bd17a083b35c1d3ec9ca5ec06f6e`.
With the original Termux APK and Android API 35 JAR, the single type query
returns 27 rows. Pages starting at 0, 5, 10, 15, 20 and 25 reconstruct the
same full result. SDK edges match `javap` on the same JAR; a separate query
of `android.app.Activity` also reports the APK's declared Termux subclass.
Real stdio and loopback HTTP cover unchanged default output, handle closure,
DEX precedence, and same-size private Jar tamper rejection.
The same frozen installed package passes 490 selected tests, with no
failures or skips. All 136 adapter and 80 Python engine runtime file hashes
match the wheel inputs.
Evidence: `artifacts/platform-bound-20261202/installed-termux-platform.json`
and `installed-platform-transports.xml`, `installed-combined.xml`, and
`distribution-engine-identity.json` under the same directory.

## Guarded snapshot prearm experiment, 2026-12-02

This is an isolated Linux stdio projection on the `22fadd57...` package,
not a change to the shipping worker or scratch location. A separate native
guardian watches the server process using a pidfd; the usual supervisor
checks the reserved worker slot, streams and resource usage from launch.
The actual CPython worker runs normal `site` and the unchanged snapshot
algorithm. A separate idle-expiry witness falls back to on-demand execution.

A later opt-in RC4 overlay separates cancellation from the guardian's
reap acknowledgement. In 14 real stdio cases, including the earlier subreaper
negative control, an acknowledged cancellation reaps the direct Python
worker before removing the private scratch. The guardian terminates the
worker group; RSS accounting covers both groups in the isolated session.
The candidate retains scratch if the guardian dies before the acknowledgement.
Active hard server shutdown still has a residual scratch case; it is not a
general shutdown guarantee. No timing or shipping default is inferred.
Evidence: `artifacts/snapshot-prearm-reap-rc4-20261202/qualification-final/receipt.json`.

The unchanged acknowledged-reap overlay changes `server.py`, a source input
to the compiled tool catalogue. Its original input asset correctly misses
the source hash check (0/66 cache hits; output still 41/41) even with the same
locked MCP and Pydantic. In a four-lane matched benchmark, the start-to-init
medians of that overlay with opt-in off exceeded canonical by 100--114 ms
on these APKs, so its first-load RPC gain does not establish an end-to-end
improvement over the canonical package. The original compiler regenerated
the input asset in a separate projection: all 66 tool records and body hash
are identical, both cache checks pass, and no code or interpreter changed.
The stale-asset measurements are retained at
`artifacts/snapshot-prearm-reap-bench-20261202/first-load-v2/receipt.json`.

In the corrected four-arm benchmark (12 counterbalanced observations per
APK), raw canonical/armed/peer medians are 53.6/33.3/16.7 ms on F-Droid and
146.5/120.2/75.0 ms on Termux. Paired spawn-to-handle savings versus canonical
are 18.2 ms (10/12) and 19.7 ms (9/12). On WeChat, raw gains split 6/12 and the
paired spawn-to-handle median regresses by 31.6 ms (wins 3/12). The peer does
not make the equivalent private snapshot; this experiment is not adopted.
Evidence: `artifacts/snapshot-prearm-reap-bench-20261202/first-load-recompiled/receipt.json`.

A separate RC6 explicitly selected stdio launcher keeps the standard entry
point and both compiled schema assets byte-identical. Normal startup stays
on demand even with the obsolete environment flag set. Three real stdio
projections use all 66 input and 41 output caches, return identical 51-tool
catalogs and handles, and close without residue. This validates selection and
identity, not speed or forced-loss cleanup. Evidence:
`artifacts/snapshot-prearm-entry-rc6-20261202/witness/receipt.json`.

After killing the disposable server, a stopped worker outlived a pipe-only
watcher. A worker-local `PR_SET_PDEATHSIG` fixed parent loss after request
claim, but not when the worker was stopped in a site hook before it armed.
The guardian reaped both stopped-worker cases without a harness kill, in
about 17 ms in this run. In normal controls the three arms returned the same
normalized F-Droid handle and independently checked the private digest.
This covers the two forced-stop points, not all process and scratch failures.

In eight fresh stdio pairs on two physical cores, raw first-load medians
fell from 58.66 to 33.80 ms on F-Droid and 146.10 to 118.45 ms on Termux.
The paired improvements were 24.31 and 29.16 ms, with eight wins each;
server launch through handle also improved by paired medians of 17.09 and
24.79 ms. Every application handle, private hash and normal close matched.
This remains experimental: the platform support, rollout eligibility and
capacity interactions still need verification before use as a default.
Evidence: `artifacts/snapshot-prearm-parent-20261202/{receipt,stdio-results}.json`.

Six independent stdio triplets per input give on-demand/guarded/pinned-peer
first-load p50 of 62.23/36.96/17.28 ms on F-Droid and 157.42/129.46/80.99 ms
on Termux. The guarded path wins all its pairs versus the on-demand path,
not versus the peer. Both expose equal common metadata; only the product
retains and verifies the private copy, so the work performed is different.
Evidence: `artifacts/snapshot-prearm-peer-20261202/triplets-validated/receipt.json`.

With one worker slot, the original projection delays an unrelated first
inventory request from 39.61 to 762.56 ms until the idle lease expires.
A separate revocable variant yields the idle slot to real work immediately:
four sequential stdio controls measure 31.75 ms on demand and 32.37 ms
with revocation. A load-first witness still reaches the prearmed worker.
This narrow control does not qualify concurrent dispatch or cancellation.
See `capacity-result.json` and `capacity-priority-result.json` under
`artifacts/snapshot-prearm-parent-20261202/`.

Subsequent affinity trials of the revocable experiment use six pairs per
APK and CPU configuration. On one logical CPU, raw RPC improves but
launch-through-handle is slower by paired medians of 13.75 ms (F-Droid)
and 6.70 ms (Termux). On two distinct physical cores it improves by 18.03
and 6.14 ms, respectively. A separate five-case stdio exercise observes
actual permit contention at `max_parallel=1`. Idle speculation yields to
normal work, claimed work is not displaced, and real MCP cancellation of
the worker or the queued request leaves the other request usable. Both
original and independent private digests match and all scratch is cleared.
The optional Rust guardian remains isolated from the package. Five direct
protocol tests include a stopped CPython site hook, a pre-READY stop, and
a post-dispatch stop with a dead owning server. Subprocesses were reaped by
the disposable subreaper harness in those forced-death tests. These are
controlled Linux experiments, not release behavior.
Evidence: `artifacts/snapshot-prearm-affinity-20261202/qualification/`,
`artifacts/snapshot-prearm-lifecycle-20261202/observed/receipt.json`, and
`artifacts/prearm-local-20261202/protocol.junit.xml`.

The separate RC3 projection also exercises the actual Rust guardian and a
Python worker readiness pipe in five real stdio cases. Normal `site`, module
startup and the original memory limit take effect before READY. An assigned
request waits for that signal before one atomic pipe write. Failure before
READY falls back to one on-demand attempt; failure or cancellation after
dispatch is not replayed. Explicit retries, original/private digests and
scratch cleanup pass. No timing or package adoption is implied. Evidence:
`artifacts/snapshot-prearm-ready-20261202/observed/receipt.json`.

The optimized Rust READY projection was subsequently measured on two distinct
physical cores (12 fresh counterbalanced triplets per APK). On-demand /
READY / pinned peer first-RPC medians were 53.07 / 31.95 / 16.15 ms on
F-Droid, 138.12 / 116.30 / 72.03 ms on Termux, and 270.98 / 250.31 /
247.01 ms on WeChat. Paired launch-through-validated-handle savings versus
on-demand were 12.54, 12.36 and 12.34 ms (12/12, 10/12 and 10/12 faster).
The peer led launch-to-handle in all 36 triplets and does not retain and
verify an equivalent private snapshot. Normalized handle checks, private
digests and cleanup used independent witnesses. No new single-core or
no-load evidence; the optimization remains outside the default path.
Evidence: `artifacts/snapshot-prearm-ready-bench-20261202/release-triplets/receipt.json`.

Separately, 12 same-device worker-only Termux trials did not support advising
read-ahead after a real Btrfs reflink: `SEQUENTIAL` was +3.33 ms paired and
first-8-MiB `WILLNEED` +0.07 ms paired. Both independent digest reads reached
EOF, and cross-device controls never invoked advice. Neither hint is used.
See `artifacts/reflink-fadvise-20261202/direct-12x/receipt.json`.

## Explicit SDK hierarchy and classic APK startup, 2026-12-02

The combined Linux wheel SHA-256 is
`22fadd57ca4b615ffa0a4739eebc8baf406e6121669e5da0f25f9fc5968bed55`.
The old Termux DEX hierarchy stops at the declared external
`android/app/Activity`. With the new `apk_get_jvm_class_outline(section="hierarchy")`
view on a separately loaded Android API 35 `android.jar`, the original
`Activity.class` now returns 11 declared edges over three pages. The class
chain is `Activity -> ContextThemeWrapper -> ContextWrapper -> Context -> Object`;
interface and annotation declarations are separate. Missing definitions stay
external, and no host or runtime classpath is consulted. The exact stdio result
matches `javap` on the same JAR and retains the JAR/class hashes. The previous
exact wheel's schema rejects the view. This does not automatically merge the
SDK into an APK query or prove a peer's observed runtime behavior.
The combined installed shard passes 445 tests with zero failures or skips;
the wheel's 135 adapter and 80 engine runtime file hashes are verified.

The same wheel avoids importing the Python ZIP reader for an eligible Linux
CPython worker and a fully recognized classic APK directory. A normal `site`
startup, process supervision, private snapshot, and both complete digests
are unchanged. An unproven Python startup/import context or unsupported ZIP
layout still uses the old reader. In eight counterbalanced clean-venv stdio
pairs, F-Droid first-load raw medians are 59.66 to 54.19 ms (paired -6.58 ms,
7/8 faster). Termux is 159.86 to 160.39 ms (paired +0.50 ms, 4/8 faster),
showing no reproducible gain. It is not a competitor speed comparison.
The project `.venv` retained `zipfile`. Its first Termux comparison measured
+3.83 ms paired (1/6 faster), but a 12-pair holdout was -1.84 ms (8/12).
Neither a stable fallback regression nor a speedup is established.

The optional Linux x86-64 CPython 3.13 bundle for this exact wheel and sdist
reproduces the SHA-256
`9982b26f346bafcbc3ac09b0843b871a6ef2fc86a416604be639ba6fd8ec7caa`.
Both a clean pip install and an upgrade from `0.2.5` pass without network or
Git, with exact installed hashes and real stdio. The tool catalogue exposes
the hierarchy view without changing its default `all` section. See
`offline-companion-proof/result.json` in the same evidence directory.

Evidence under `artifacts/sdk-hierarchy-census-20261202/`:
`installed-termux-platform.json`, `installed-combined.xml`,
`distribution-engine-identity.json`, `exact-load-ab/receipt.json`, and
`project-termux-holdout/receipt.json`.

## Forward-port to the public engine base, 2026-12-02

The same installed adapter with the public `0.1.2.post6` engine passes the
Stored/Deflate DEX 041 and reordered string controls, but fails three source
tests: it omits `@Throws` and misidentifies declaration links for `String` and
`Object[]`. The incumbent downstream engine passes all seven controls but
does not recognize the public engine's working `disassemble --offset`.

The isolated forward-port applies only the two reviewed decompiler patches to
the official `post6` sdist. The resulting wheel differs from the official
wheel in one of 80 engine Python files. It passes all seven controls and
produces byte-identical raw `--offset` output to official `post6`. With the
simulated standard version pin `droidasc==0.1.2.post7.dev0`, normal pip also
passes clean install and upgrade from `0.2.5` with only loopback, no Git on
PATH, exact installed byte checks, and real stdio. Neither the current
dependency nor the public package changed. The smoke does not imply public
resolution, Windows compatibility, or upstream approval.
A separate selected source/DEX regression on the installed forward-port
combination passes 140 tests with no failures or skips.

Evidence: `artifacts/launcher-reuse-20261202/public-engine-ab/` and
`artifacts/post6-forward-port-20261202/proof/{result,legacy-result}.json`.

## Cross-device Python copy and digest ablation, 2026-12-02

The exact installed `77d87d3d...` worker is the control for a direct
Btrfs-to-tmpfs test on the original Termux, Syncthing and Douyin APKs. Each
of eight counterbalanced rounds per input compares the existing pipelined
copy, bounded `sendfile`, reusable `readinto` buffers for both hash readers,
and the combined variant. Every arm flushes the copy before independently
verifying source and private SHA-256, and checks the input identity.

Paired total medians for `sendfile` alone were -1.75/+1.75/+14.05 ms,
for `readinto` alone -4.04/-0.46/+3.68 ms, and for the combination
-4.86/+1.61/+24.51 ms, in the input order above (negative is faster).
Neither optimization establishes a consistent win; neither is adopted.
This is not MCP end-to-end timing. The harness and raw results are
`artifacts/snapshot-copy-probe-20261202/{paired.py,cross-device.json}`.

## Launcher declarations and Linux offline install, 2026-12-02

`apk_get_manifest(view="launchers")` matches `MAIN` with `LAUNCHER` or
`LEANBACK_LAUNCHER` within the same intent filter. It retains each matching
filter, including disabled activities and aliases, with declared enablement
and physical manifest provenance. It does not model the installed device's
runtime resolver. The default manifest view is unchanged.

The combined Linux wheel (`77d87d3d3c81643fd691a902929357324b32d6309617b8b4e6c0741321fb5805`)
passes 363 selected installed tests with no failures or skips. The original
F-Droid APK returns two paginated phone launcher declarations in manifest
order, one disabled and one enabled. Termux returns the same activity with
separate phone and TV filters. An AAPT2-compiled APK verifies an enabled alias
with a disabled target, a disabled TV launcher, and a cross-filter non-match.
All three installed stdio runs match independent AAPT2 output and close cleanly.
See `artifacts/launcher-reuse-20261202/` for the three `installed-*-stdio.json`
receipts, both installed JUnit reports, and the 133 adapter and 80 engine file
identity checks.

The optional Linux x86-64 CPython 3.13 wheelhouse verifies clean installation
and upgrade from `0.2.5` with normal pip, without network access or Git. Both
paths pass `pip check`, the file identity checks, and real stdio launcher
lookup. Two independent builds produced the same bundle SHA-256
`9af4824662849805c39ce614a27503d5815dbed7e810c2587051b55b8790b29c`.
See `optional-offline-linux-x86_64-cp313.zip` and
`offline-companion-proof/result.json` in the same directory. This companion
does not change the canonical artifacts' Git dependency. The public GitHub
API still returns `No commit found for SHA` for the pinned commit; PyPI's
Warehouse also rejects direct URL dependencies in uploaded artifact metadata.
This build does not qualify for public installation or Windows install/upgrade.

## Small APK first-load phase attribution, 2026-12-02

Isolated fresh stdio comparisons on the original F-Droid and Termux APKs
bind the prior standard wheel `21b12206...`, whole-class wheel `d1b7685b...`,
and pinned aimard `848c711f...`. In four raw triplets, candidate/peer
first-load p50 is 67.82/21.07 ms and 188.83/88.67 ms, respectively. Separate
phase attribution (three instrumented triplets) measures candidate startup
from execution to snapshot entry at 36.68/34.41 ms. `Popen` itself takes
only 0.62/0.46 ms; active Python site/bootstrap/import work is the larger
startup expense. The old isolated worker exit notification showed no win;
here the last EOF-to-poll spans 0.04/0.17 ms. Candidate directory census
is 2.84/2.16 ms, already below the peer's observed 3.67/2.72 ms.

Copy and integrity-check phases remain material and the peer does not offer
the same private snapshot contract. Keep ordinary Python site processing
and both complete integrity checks. These are separate raw/profiled samples,
not additive import timings or proof of a product-version slowdown. Receipt:
`artifacts/class-smali-load-attribution-20261202/cpu810-complete/receipt.json`.
An isolated direct-worker projection on two preclassified inputs avoided the
Python `zipfile` import while preserving normal site initialization and both
checks. Paired median savings were 4.85 ms on F-Droid and 5.90 ms on Termux.
This is not an end-to-end result or a production change; the projection has no
general fallback. See `artifacts/class-smali-load-attribution-20261202/nozip-810/receipt.json`.

## Reuse verified whole-class Smali across source pages, 2026-12-02

The first whole-class Baksmali request still renders under the supervised
worker. On a successful result, the server only retains the complete UTF-8
snapshot after checking its SHA-256 and source/backend identity. Line and
character pages share this snapshot; debug selections do not. Session close
clears the snapshot. For a DEX 041 class, a cache miss still reserves and
normalizes the exact owning member. A cache hit does not reserve that
temporary view. Failed, changed, or unretained snapshots do not replace a
valid page with a cache error. No persistent storage or new size limit.

Four alternating fresh-stdio pairs on the original F-Droid `FDroidApp` compare
the same nine pages and known whole-text SHA-256, with the same 80 engine
files and after initializing and preparing the DEX. Median full retrieval
went from 15,506 to 1,915 ms; the eight later pages went from 13,717 to
37 ms combined. First-page medians were 1,826 and 1,878 ms; this does not
show a first-page speedup. It is not `load_artifact` timing and is not a
comparison against a peer. Every page's text, paging envelope, and selected
DEX identity matched between the runs.

Exact cache-only Linux wheel SHA-256:
`c4bdccbb7d200f1772d4e30ef561ddc39d4e79405688bede9599ba157ba9c982`.
`artifacts/class-smali-reuse-20261202/` retains `paired-fdroid.json`,
`distribution-engine-identity.json`, and 149 passing installed tests in
`installed-class.xml` and `installed-cache.xml`, no failures or skips.

## Exact whole-class Baksmali in the focused class-source tool, 2026-12-02

`apk_get_class_source(source_format="baksmali")` resolves the exact class
through the private DEX owner directory and reuses the pinned JADX 1.5.5/JDK
bridge. It returns the declaration, encoded annotations and fields, and the
declared methods from that DEX only. Line and character pages have stable
spans and one whole-text SHA-256. The ASC default and existing member-link
mode are unchanged. Missing JVM support is explicit, with no silent fallback.
The temporary text is bounded by the existing worker output size and removed
with the worker workspace; each query renders anew.

The original F-Droid APK acceptance selects `Lorg/fdroid/fdroid/FDroidApp;`
from `classes2.dex`: 49,780 UTF-8 bytes, 1,679 lines, 38 methods, 19 fields,
and eight fresh installed stdio pages. Reassembled page bytes are identical
to standalone Baksmali CLI output on the SHA-256-matching original DEX,
and the default ASC text and its hash match the previous exact wheel.
Authored controls also compare both debug modes, reassemble the textual
fixture, select a second logical DEX 041 with original-container provenance,
and reject duplicate definitions or invalid opcode/payload/annotation data
without a partial class. A mixed-DEX tight-capacity case verifies that only
the selected DEX 041 needs a normalization-view reservation.

Frozen Linux wheel SHA-256:
`d1b7685b2fead1cd08da2756e1033a626dd658de5ba8aba0a1933b1a00c699fe`.
Under `artifacts/class-smali-parity-20261202/accepted/`,
`distribution-engine-identity.json` verifies 133 runtime files and 80 pinned
engine files. The original APK and reference digest are in
`installed-fdroid.json`. The same installed wheel passed 416 selected tests
with no failures, errors, or skips across `installed-class.xml`,
`installed-source.xml`, and `installed-contracts.xml`, including real stdio
and Streamable HTTP. The class shard used Java from `PATH`, not an executable
override. This is local package acceptance, not the native Windows matrix
or anonymous dependency installation.

## Snapshot worker exit notification A/B, 2026-12-02

A Linux-only experiment reused the final pipe reader to notify the supervisor
on actual child exit. It changed only `runner.py` and the wheel `RECORD` in a
one-file projection of `21b12206...`, preserving the private copy, both
complete checks, cancellation, and resource limits. In 12 pairs each on
F-Droid, Termux, and Syncthing (fresh stdio per lane, primed bytecode, same
source), paired candidate-minus-baseline p50 was -0.30, +1.77, and +0.12 ms.
Faster pairs were 6/12, 4/12, and 6/12. The exit-wakeup mechanism worked but
did not establish a first-load win; it was not retained. The runtime and
worker tests match the original frozen bytes. Receipt and controls:
`artifacts/snapshot-exit-notify-20261202/paired-cpu810-retry/receipt.json`.

## Dense APK central-directory census and flat field text, 2026-12-02

The standard Linux wheel still starts the supervised Python worker. Only
initial APK snapshot census uses the existing bundled C extension when it can
account for the complete classic central directory. Standard EOCD discovery,
bounded read, record framing, ASCII paths, duplicate names/offsets and
entry modes are checked before returning counts. Timestamp extras and
verified all-zero tails do not affect the counts. Mixed encodings, ZIP64,
unknown extras, unclassified layouts/errors and unavailable native support
defer to the unchanged `PreparationZipFile` path, retaining its diagnostics.
The routing size/count thresholds do not restrict the archives that may be
opened. The same two full digests, private copy, resource-limit precedence,
identity checks, member reader and on-read CRC checks remain in use.

Against the exact Python reader, the installed candidate reports identical
six-field census results for the original Douyin (47,676 entries), WeChat
(15,647) and Taobao (6,219) APKs. Direct twelve-pair median census times are
108.88/7.23 ms, 39.26/3.20 ms, and 13.13/0.83 ms (Python/candidate).
F-Droid and Termux stay on Python. `direct-census.json` is a stage-only
receipt, not the end-to-end claim.

In six counterbalanced fresh stdio triplets per APK, each product used its
exact installed standard wheel, the same 80 effective `sourcefixes.4`
engine files, matched isolated primed bytecode, and warm filesystem cache.
Only condition-visible first-load RPCs are compared; the peer does not retain
the same private snapshot guarantee. Douyin improved from 467.44 to 374.08 ms
(paired median -96.35 ms, 6/6, peer 512.48 ms); WeChat from 317.14 to
282.73 ms (paired -32.50 ms, 6/6, peer 255.63 ms); lower gains on Taobao
and essentially flat F-Droid/Termux. Full handle, private SHA-256 and cleanup
are checked separately, not as part of the timed RPC. Receipt paths start at
`artifacts/native-census-field-20261202/`: `stdio-dense/receipt.json` and
`stdio-dense/engine-and-wrapper.json`.

With a separate CPU affinity and a new priming cycle (`stdio-dense-recheck`),
raw p50 on Douyin is 471.27/370.20/515.00 ms and on WeChat 326.74/282.02/253.69
ms (baseline/candidate/peer); both APKs improve all 12 paired trials over the
two runs. Taobao saves 8.60 and 11.77 ms by the paired medians. The small
eligibility controls still run the old census and show no clear improvement:
F-Droid paired changes +0.47/+1.33 ms, Termux +0.67/+4.73 ms. These runs
establish a useful speedup on selected dense APKs, not universal parity.

In two separate census-only process RSS studies, Douyin and F-Droid peak RSS
are roughly flat or slightly lower; WeChat adds about 0.6-1.0 MiB at the
median. These do not measure the snapshot-copy worker or service-wide RSS.
Receipts: `census-peak-rss-cpu46.json` and `census-peak-rss-vmhwm-cpu46.json`.

On the same field-operand DEX and real stdio, the peer's space literal
`Lfixture/Target;->value I` used to return zero product results in flat mode;
it now returns both sites. The default colon literal still returns both under
the default format. Default disassembly, typed field-reference rows, and
checked offsets are unchanged. Receipt: `field-install-differential.json`.

Exact Linux wheel: `21b12206ad89bafffe0b889c9e4edcdd98a5821d20a78054d013937e67b7bcf3`.
The source-matched `cp310` wheel and the exact `cp311-abi3` wheel on CPython
3.11 and 3.12 pass all 29 frozen native-census tests and dense/fallback
readbacks (`cp310/result.json`, `abi3-311-312/summary.json`). These are local
runtime checks, not Windows or public installation acceptance.

The initial installed regression collected 1,629 tests: 1,626 passed and
three old `test_load_p0.py` expectations failed, with no skips. The same
three fail on the preceding installed wheel. They assumed the earlier tool
catalog sizes and omitted the optional AAB-only handle field. Updating only
the tests retains exact default-handle and descriptor checks and requires the
new field to be optional and `true` when present. The focused load/profile
recheck passes all 12 cases on both unchanged wheels. Receipts:
`installed-regression.xml`, `load-p0-previous.xml`, and
`load-profile-{previous,current}-recheck.xml`. A subsequent replay of the
same 1,629 tests from the frozen sdist, overlaying only the corrected test
file and running against the unchanged installed wheel, passed 508, 477, and
644 cases in three non-overlapping shards with no failures, errors, or skips
(`installed-regression-recheck-{1,2,3}.xml`). This is not the release matrix.

## AAB embedded DEX and current APK load gap, 2026-12-02

On the same sub-kilobyte AAB, the pinned peer inventories and outlines the
class in `base/assets/embedded.dex`; the previous exact wheel lists the asset
but rejects its explicit DEX open, and the parent only sees direct code.
See `artifacts/aab-explicit-member-20261202/baseline-aab-differential.json`.
Exact child selection now uses the same AAB module-path classifier as archive
navigation, including `assets/`, `res/` and `root/`, and retains parent and
child SHA-256, physical path and independent lifetime. The opt-in AAB handle
scope includes those entries in DEX queries, class inventory and comparison;
the summary reports the selected entries and scope. Default code scope and
archive-entry categories are unchanged. Non-selected modules, metadata,
unrecognized paths and DEX nested within members are not included. The same
expansion budget, duplicate-class rejection and entry/hash checks apply.

The successor standard Linux wheel SHA-256 is
`408ae19be30026d992b4ae144856f2f6f866a0eb474445084701bf05e20d63d1`,
with all 133 runtime files matching the sdist/install. The installed regression
passes 1,483 tests with no failures or skips. The fixture differential and a
second AAB accepted by `bundletool validate` both pass over installed stdio.
Receipts under `artifacts/aab-embedded-scope-20261202/`:
`installed-regression.xml`, `installed-differential.json`, and
`installed-bundletool.json`. Linux CPython 3.13 clean wheel/sdist/upgrade
installation also passes with the offline engine mirror (`offline/result.json`).

An initial stdio timing run inadvertently reused in-tree bytecode caches in
the earlier installations but not the successor. Its measured regression is
not valid. A symmetric repeat uses a fresh isolated bytecode prefix per run;
disabling bytecode reads and writes for all three lanes amplified the cost of
launching the product's isolated worker (receipt `stdio-peer-load-symmetric`).
With one untimed bytecode priming launch per lane and bytecode writes disabled
during timing, the six counterbalanced fresh-stdio triplets per APK show
first-load RPC p50 of 52.28/17.44 ms on F-Droid, 140.35/71.01 ms on Termux,
128.89/90.48 ms on Taobao, and 293.90/235.47 ms on WeChat (successor/peer).
The three smaller paired successor-minus-parent medians are within 1 ms;
WeChat is -9.29 ms in this run, but the APK snapshot modules are byte-identical
so this is not attributed to a load-path optimization. Receipt:
`artifacts/aab-embedded-scope-20261202/stdio-peer-load-primed/receipt.json`.
These compare client-visible load RPCs, not equivalent snapshot guarantees:
the product keeps its independently checked private copy; the peer opens the
original file. Neither whole-artifact digest, source check, nor copy was removed.

Separate exact `2cf72790...` worker diagnostics show a central-directory parsing
median of 102.69 ms on Douyin and 35.31 ms on WeChat, compared with 1.94 ms
on F-Droid and 1.58 ms on Termux. This isolates a dense-directory target, not a
demonstrated speedup or a universal explanation. Receipt:
`artifacts/central-census-current-20261202/cpu1214/receipt.json`.

The public PyPI engine `0.1.2.post6` correctly handled the Stored/Deflate DEX 041
and reordered-string controls, but replacing `sourcefixes.4` on the same
wheel lost a `@Throws` annotation and mislinked `String` and array `Object`.
Exact-adapter engine A/B: `artifacts/rc2-public-engine-20261202/result.json`.
It cannot be substituted simply to work around the unavailable Git pin.

## RC2 ambiguous Activity declaration inventory, 2026-12-02

`apk_get_manifest(allow_ambiguous_activities=True)` keeps each declaration's
original component order and physical manifest member. Duplicate names are
counted across the entire manifest, not only the current page. Both Activity
rows are marked, and an alias pointing to a duplicate is not attributed to
any target. Unique alias ordering and the default strict result are preserved;
only a duplicate Activity diagnostic offers the opt-in retry. Invalid XML and
multiple application nodes remain errors. Different AAB modules and strict
versus opt-in cached summaries stay separate.

For the unchanged 8.0.74 sample SHA-256
`e69e7fef8de8211695f08fc22e8f374333246c2483e637ae317f7a0f15d564cf`,
independent AAPT2 typed XML enumerates 2,273 direct application component
declarations, of which 2,073 are Activities. Three duplicate groups occupy
zero-based component positions (1266, 1268), (1664, 1666), and (1665, 1667).
The exact prior wheel refuses both head and targeted pages. Pinned aimard's
stdio inventory retains all 2,273 including duplicates, but groups by kind
without source indices or ambiguity markers. Current opt-in preserves original
order across seven byte-bounded pages; `CustomTabActivity` at component 732
also yields its declared resource-backed scheme with both opt-ins. Strict
first and post-opt-in strict calls still reject the duplicate declarations.
Baseline and peer receipts: `artifacts/manifest-declaration-evidence-20261202/`
`baseline-final.json` (`22b29ac8ed2ee29b1245f53c030894532290653ad9bf075488521848f0cd60bd`)
and `peer-final.json` (`fed0a8afdca68a2d64cca63e1786676657b4ba7ff1f7c735bbdccb524f35417d`).
These are static manifest facts, not a claim about installation or runtime
resolution of ambiguous components.

The exact Linux wheel SHA-256 is
`30081603ad48cbbd33a0613b222a8b51ea27cf0fee77d8602f4f37f82b9a5c7c`;
all 133 runtime files match the isolated installation. Sdist SHA-256:
`ab04cb17f83dcc1e9fce368e76a8ec737770fc547051faeedbd22cdb550c54f9`.
Three-way installed receipt: `artifacts/manifest-declaration-evidence-20261202/installed-final.json`,
SHA-256 `a6e14c7b6e129dc947a500d1149a6ce6c80a1655972512e82005fee4a240bd85`.

### Built-in registration startup experiment

The preceding experimental wheel verifies 66 registered tools, 51 advertised tools and
41 compiled output contracts. Built-in tools clone validated JSON output
schemas from one reusable encoding per contract; tool trees are still
independently mutable. SDK fallback and strict input/output validation are
unchanged. In 12 alternating fresh-process pairs pinned to CPUs 12 and 14,
varying only the output-clone strategy, `build_server` medians are 56.72 ms
(`deepcopy`) and 44.80 ms (JSON), paired median saving 11.99 ms, 12/12 wins.
The full ordered catalog digest matches between all arms. This is registration
measured in isolation; it is not an APK read, hash, or tool transport timing.
Receipt: `artifacts/manifest-declaration-evidence-20261202/registry-candidate-ab.json`;
SHA-256 `5337e423a0c3698c359eea63082c496bf742c19f1655eb3a16d04ad17e369940`.
The JSON round trip also increases live Python allocations by about 1.66 MiB
after `build_server`. It is retained as an experiment, not as the preferred
implementation. A dict/list-only clone can reuse immutable JSON scalars
while still giving every tool an independent mutable tree.

The successor Linux wheel
`2cf72790e906e76857444eb2ab3cd2b47f5af4126fdc0e88c6ca672d83d31c82`
(sdist `2ef40a769e526d0e7d281d0ccaff71e427163600350db44092d82e7e8b11ce39`)
uses that narrower clone only for validated compiled schemas. The installed
runtime matches all 133 file digests; the exact wheel also repeats the WeChat
manifest acceptance in `artifacts/manifest-activity-startup-20261202/installed-manifest.json`.
The installed Linux CPython 3.13 regression across 52 selected test files
passes 1,408 tests with zero failures or skips. Receipt:
`artifacts/manifest-activity-startup-20261202/installed-regression.xml`
(SHA-256 `aabf2db61d45ba6d60f40e8520cd30c38a3990d57fb5e20fcedace914cc9ac2f`).
The 12 paired `build_server` observations on the successor give median
52.15 ms (`deepcopy`) versus 40.52 ms (narrow clone), paired median saving
11.61 ms, with identical ordered tool contracts. A separate four-pair
`tracemalloc` run reports a paired live-allocation increase of 623 bytes, not
an RSS measurement. Receipt: `artifacts/manifest-activity-startup-20261202/registry-specialized-ab.json`.

Actual standard stdio A/B against the prior RC2 shows paired median
spawn-through-first-handle savings of 14.81 ms (F-Droid, 12 pairs) and
16.35 ms (Termux, 6 pairs), while paired median first-load RPC differences
are only -0.63 and -1.27 ms. This is a shared-host, warm-filesystem-cache
measurement with fixed affinity, not a cold-disk or competitor comparison.
Normalized handles, source SHA-256 and cleanup agree in all pairs. Receipt:
`artifacts/manifest-activity-startup-20261202/load-a-b/receipt.json`.

The same exact outputs pass separate Linux CPython 3.13 offline wheel,
sdist and v0.2.5-upgrade installs with the packaged engine Git mirror:
`artifacts/manifest-activity-startup-20261202/offline/result.json`. This does
not validate public installation. In a fresh Git repository with system and
global Git configuration disabled, direct GitHub fetch of the canonical
wheel's `3076ba5d3bdfb6d987395f4d0a190716556160f2` pin returned `not our ref`.
The public `archived revision` control fetched over
the same connection. A clean `pip --isolated install --dry-run` of the exact
wheel, with ordinary dependencies available in the local wheelhouse but no
Git URL rewrite, failed resolving that pin with the same Git exit 128. The
successor is not a release artifact; its full native Windows and Python
matrix is not established.

## RC2 Manifest intent resource evidence and selectors, 2026-12-02

`apk_get_manifest(resolve_intent_resources=True)` adds a static table lookup
to detailed/combined component pages. It does not replace raw XML or claim to
resolve the rest of the manifest. APK binary XML and AAPT2 protobuf references
are identified by their compiled type, not by a string looking like `@7F...`.
Results retain Android 15 URI-relative groups, local table SHA-256 and CRC,
and default/variant configurations. Themes, framework and dynamic references,
and unfollowed aliases stay unresolved; no URI execution or device matching
was performed.

An independent AAPT2 35 oracle on a compiler-built APK agrees with all four
typed occurrences (including a URI-relative query), the default strings,
the French path variant, and the direct unresolved alias target. The
same-spelling `TYPE_STRING` does not appear in the reference evidence. Current
stdio receipt: `artifacts/manifest-intent-resources-20261202/aapt2-current.json`,
SHA-256 `8cd1556b527a7afe64f7e7d57f1975f094dcbeeef0a96c05b633730da1dd5467`.
Predecessor: `aapt2-predecessor.json`, SHA-256
`3877fd799364da5d028577e8c804ca9e9132e760fc878f21f91ee388399bf865`.
Separate installed tests cover loopback HTTP, byte-bounded continuation and
the same AAB compiled ID in different selected modules, plus missing/corrupt
table controls. On the original WeChat 8.0.74 sample, AAPT2 and independent
table lookup agree on the scheme reference, but both product builds reject
structured Manifest due to three unrelated duplicate Activity names. This
is a confirmed existing limitation, not successful WeChat integration.

On the same synthetic ZIP, pinned aimard and the new installed RC2 accept
`assets\text\example.txt` as the relative selector for `assets/text/example.txt`;
the preceding wheel returns `unsafe_entry`. The product preserves original
bytes, CRC, byte paging, literal precedence and physical member validation.
Receipt: `artifacts/manifest-intent-resources-20261202/resource-selector.json`,
SHA-256 `961fa9597dde3dbfab29a9103670f6c3518153215f72652db01fab2fa242f820`.

The frozen Linux wheel and sdist SHA-256 are respectively
`47913bab1d3a81cbb7256ee4a34f204fbfe59c5dbe190bebe0e42f998f58a471` and
`46460b93f3824d53a8b744a9202ee7eff4135eae9741e336fa4d42db39b16c7d`.
From a newly extracted portable archive, isolated CPython 3.13 verified
three offline pip routes: fresh wheel, fresh sdist and upgrade from `0.2.5`.
All resolve the unchanged engine Git pin from a packaged shallow local mirror
and verify all 80 engine source-file hashes. They also verify the real stdio
selector handoff. Receipt: `artifacts/manifest-intent-resources-20261202/offline/result.json`,
SHA-256 `788c8ab289781abcfb811af37379264e3d479a46251554272469be6d3205c23a`.
This does not verify ordinary public installation, Windows, or startup speed.

### Follow-up: bounded intent value pages

The first RC2 build above discarded both complete lookup rows when two
individually fitting 140 KiB values exceeded the aggregate 256 KiB reply
budget. It returned both bare components without a continuation. The follow-up
uses the same validated resource bytes for a smaller component prefix, returns
the first intact value and `next_offset=1`, and returns the second value with
the same table digest on continuation. A first resource that itself exceeds
the budget instead preserves its raw declaration and selector with an explicit
`limited` table state, without hiding the next component. Both old-wheel
failure cases are in `tests/test_aab_manifest_intent_resources.py`.

The follow-up wheel and sdist SHA-256 are respectively
`1dc97556735bf7885ea2b9579236b2a23445fc0a1d61e1bef69776f8c749f2ea` and
`5c612888e71d1ee83a8c51cd074de25b6d2cb99b3ffad542b710f36ddaace15f`.
Exact independent AAPT2 and aimard stdio receipts are in
`artifacts/manifest-intent-budget-20261202/aapt2-current.json` (SHA-256
`20d6cec025b1bc9c867975d97002b7fb2e3d8099d35fda29b1dc1382885425e0`) and
`resource-selector.json` (SHA-256
`899bdf76883192cf2d8c62f010e90756611978e3e74a9bc2e95ad9b3aba30d42`).
Fresh offline wheel, sdist, and `0.2.5`-to-wheel pip installs independently
pass for this exact build too. Archive SHA-256:
`c78776a23720b8eb1fe3bca64d9602268a9f2c9e6d4bc98866bebd81f5a6d840`;
`offline/result.json` SHA-256
`f32bf71b71236e35b9309ce0fa01bad7bf0e3caa188be301cc52a7bb6178d700`.
All 133 installed package members match the exact wheel. The 51 configured
Linux regression modules pass 1,398 tests with zero failures, errors or skips,
including both new AAB paging cases and real stdio/loopback HTTP.
`artifacts/manifest-intent-budget-20261202/installed-regression.xml` SHA-256:
`da45c5bcf5dcb6713dff4e20a7ca964831d25303a8b01f12d515289f824cf5fe`.

## RC2 archive-wide direct annotation discovery, 2026-12-02

`apk_find_annotation_declarations` locates a known exact annotation type across
the supplied DEX members. Each row records its owner, full declaration
descriptor, visibility, logical parameter index when applicable, and physical
DEX byte offset. It searches directly attached annotation headers without
building a full cross-reference index, decoding element values, or scanning
instructions. It does not count nested annotations, annotation element types,
or inheritance as direct attachments. The exact owner and offset lead back to
`apk_get_declaration_metadata` for the typed values.

The predecessor installed wheel lacked the tool on stdio and loopback HTTP.
Both transports on the new implementation recover all eight expected direct
attachments in a deterministic two-DEX fixture across all three visibilities.
The fixture covers class, field, both method overloads, and logical parameters
0 and 2 around a wide `long`; nested and similarly named annotations are
negative controls. Rows agree with original member hashes and visibility bytes,
and preserve exact continuation and typed-detail round trips. APK SHA-256:
`7530fd5b0b83f820419b00493588d967ae88e124bc24b242d4db4238bbc19b58`.

On the original F-Droid APK, independent Baksmali disassembly of both
physical members agrees with all 207 installed stdio results: 128
`Deprecated`, 75 `SuppressLint`, and four `AnnotationDefault` attachments.
The check covers the three visibilities, four declaration kinds, paginated and
empty queries, scoped source hashes and offsets, and a declaration detail
round trip. A child row uses the logical `dex_entry` (`classes.dex`), which
maps through `sources[].container_entry` to the original `classes2.dex`;
its physical byte offset matches the whole-APK result. Installed receipt:
`artifacts/annotation-declarations-20261202/fdroid-installed.json`,
SHA-256 `c4a001098b7d33ce47be808afd64b6627812ad4116bf044b9959ce6c7591396a`.
Baksmali oracle: `artifacts/annotation-declarations-20261202/fdroid-baksmali.json`,
SHA-256 `bbd33df0ccb8f024059ea3a17c74efec57e69de425c81c62cdde879296623945`.

Three alternating stdio pairs on the same installed wheel, CPU and F-Droid APK
compare the new attachment query with the direct subset of the existing
`find_type_refs(type_relation="annotation")` index query. All six complete
collections agree on the same 128 `Ljava/lang/Deprecated;` attachment
identities. Both arms start from separately prepared handles. The first 80-row
RPC median is 278.75 ms for headers versus 24,853.86 ms with full index creation
(344,084,480 index bytes). The second RPC shows the tradeoff: header scan
270.79 ms versus 79.45 ms with the existing index. No full index is created by
header search. This is not APK load timing or a peer-speed claim. Receipt:
`artifacts/annotation-declarations-20261202/index-workflow.json`,
SHA-256 `286179d0e163b07dcc182c73719ce86fa5c295116c8db76342ea98da0c765114`.

The exact wheel (`0e6d7f830f213e4463dffcc4103366fedab2aaceefdae0e3f11c7001c4f24feb`)
matches its frozen source archive across all 132 installed package members and
passes 869 configured Linux regressions with no failures, errors, or skips.
Report: `artifacts/annotation-declarations-20261202/installed-regression.xml`,
SHA-256 `4b70585599c1595a0c71d4a8badc543f02f790b4953621d79ea9d1f6d26e9ead`.

## RC2 byte-exact DEX declaration metadata, 2026-12-02

The pinned aimard peer and the predecessor wheel render the same method
annotation in Java text on the authored fixture, but neither exposes the
typed declaration inventory. The rebuilt wheel adds `apk_get_declaration_metadata`
for class, field, method and parameter annotations, and explicitly encoded
static field initializers. It reports visibility, typed nested values, exact
member identities, and byte offsets in the original DEX; it does not infer
runtime values or inject default initializers.

The synthetic stdio comparison returns 23 nodes and independently matches
six annotation roots with Baksmali. The exact `render(IJLjava/lang/String;)V`
selector distinguishes overloads and logical parameters 0 and 2. A zero
physically present in `static_values` is reported, while `zAbsent` is omitted.
Tests also cover loopback HTTP, the generic stateless and session DEX routes,
lossless lookup of a 40,970-character annotation string, physical offsets in
the second logical DEX 041 member, and malformed metadata bounds. Receipt:
`artifacts/declaration-metadata-20261202/installed-typed-metadata.json`;
SHA-256 `dc2e17d4111b8746a5d0cf04c88fbf5384a144c73da9138ea02b5ee42bed4db5`.

On original F-Droid `classes2.dex`, six exact stdio queries agree with
Baksmali plus direct byte, tag and pool-index reads. They include two
different method signature annotations and nine encoded `BuildConfig`
values, including `VERSION_CODE=1023052` at byte offset 8,882,067. Both
oracles bind all 132 installed package members to wheel SHA-256
`987701d360acec702fe327484d8663884097facd2ffc75bf7e7aa9b7da11ffdd`.
F-Droid receipt: `artifacts/declaration-metadata-20261202/fdroid-installed.json`,
SHA-256 `c45de1c4b76436a1e7564a264433033409acad84730ee9a233d00525fdf3926e`.

The extra tool pushed the formatted schema cache to 535,176 bytes and made
the unchanged 512 KiB reader reject it. Compact JSON stores the same 40
contracts in 267,444 bytes. The generator validates cache readback so a future
size overflow cannot silently disable precompiled registration.
A 12-pair diagnostic on the same installed wheel and CPU compares only server
registration with the compact versus oversized rendering of identical schema
contents: medians 63.73 and 266.27 ms, respectively; paired median saving
201.10 ms, all 12 pairs. This avoids a new regression; it does not measure
interpreter startup, APK load or competitor latency. Receipt:
`artifacts/declaration-metadata-20261202/schema-registration.json`.

The exact wheel passes 865 configured Linux regressions, zero failures,
errors or skips. Report: `artifacts/declaration-metadata-20261202/installed-regression.xml`;
SHA-256 `6f1990ba600bdb80ba75d8c1ea39cee5db2f0a060b4ef75540ce76ab7b3c9d6b`.
This is local installed acceptance, not Windows or public installation approval.

## RC2 optional APK JAR asset and method page regression, 2026-12-02

A 716-byte APK with one valid DEX and a plain text `assets/metadata.jar`
opened on both the predecessor installed wheel and pinned aimard. Only the
peer could summarize or query the DEX without opening `classes.dex` separately.
The rebuilt Linux wheel and the peer now return the same `Loracle/Target;`
outline and one `value-Target` const-string site at byte offset zero; the
wheel also reports no JVM classes and returns the original asset with its CRC.
Real nested JAR classes remain available at their exact paths. Recognizable
broken ZIPs, CRC errors, explicit nested archive reads, and required AAR
`classes.jar` inputs still fail when invalid. Byte and CRC checks are unchanged.
See `artifacts/opaque-nested-jar-20261202/installed-vs-peer-after.json`,
SHA-256 `eb2d71b1123ccc94f9d5aca20bd3ca13af43a4f4c8e403ce939ecfe2d69736ae`.

The combined wheel also sends method relationships through the existing
byte-bounded paging path. Stdio and loopback HTTP reconstruct all 33 rows
from an authored cross-DEX hierarchy with an 8 KiB configured worker budget.
The same wheel repeats the independent F-Droid stdio checks below:
`artifacts/opaque-nested-jar-20261202/fdroid-methods-installed.json`,
SHA-256 `8af3ee47d4150b1c29a136e5e949fdb15d3f9dd05ab9086f9cd461d0fb7aa103`.
Wheel SHA-256 `811099f5adf78bd4e5dfd047f7e24f9ff8adb1d411108ce809c7488c9447550c`.
The combined wheel passes 891 configured Linux regressions with no failures,
errors or skips. Report: `artifacts/opaque-nested-jar-20261202/installed-regression.xml`,
SHA-256 `4a2b5300fae1675a157c07f8f60e6cbeddf8f6ee1201ebe4b1b3905c59197242`.
No speed, Windows or public-install acceptance is implied. A public clean-install
attempt on the unchanged RC2 engine pin received Git `not our ref`; the local
installed results use the separately frozen engine wheel.

## RC2 exact DEX method relationships, 2026-12-02

`apk_get_method_relationships` adds paged declaration navigation: parent
overrides, interface methods, child overrides and implementing declarations.
Selectors include the return type; bridge methods and overloads remain separate.
Rows give physical DEX provenance and distinguish external types or candidates
from verified supplied declarations. This is not runtime dispatch analysis.

The predecessor installed wheel did not expose the tool. On the rebuilt wheel,
the two F-Droid `getAppOverviewItems` overloads each produce two interface edges
from `AppDaoInt_Impl` and two reverse edges from `AppDao`, with expected depths
and flags. The forward query also identifies external `java.lang.Object` without
attributing a declaration. Baksmali independently confirms the exact declarations
and hierarchy in the original `classes2.dex`. One-row pages reconstruct the full
result, and an otherwise identical descriptor with a different return type is
rejected. The check verifies all 131 package files against the wheel before and
after its stdio calls. Receipt: `artifacts/method-relationships-20261202/fdroid-installed.json`;
SHA-256 `2b8e05abdae0b07a526dda8310f72a010a005ef11532613deb0530bf6b295a26`.

## RC2 member-scoped DEX handles, 2026-12-02

`apk_open_dex_entry` opens one exact DEX path as an independent handle, preserving
the parent archive SHA-256, physical member path and member SHA-256. The worker
verifies the archive and checks ZIP CRC on extraction. The existing DEX preparation
checks still apply on the first code query. AAB honors the selected modules;
first-level AAR `classes.jar!/` members keep their complete path. A physical DEX
041 member can expose multiple logical DEX sources with the original member hash
and distinct logical offsets. Closing the parent does not invalidate its child.

On the exact installed Linux wheel, the same three-member fixture as the earlier
negative test now yields the unique `classes3.dex` class and its exact const-string
site, matching the pinned aimard peer. Both ambiguous class definitions are also
independently queryable with their own literals; neither the first match nor a
union is silently used. Aggregate queries continue returning `duplicate_class`.
The raw member bytes were compared against the original ZIP before and after
parent close. Receipt: `artifacts/dex-entry-handle-20261202/installed-entry-handles.json`;
SHA-256 `9c5037cf9f516bceb2471e6a3c205621838c8ecdb754f05292d8b934c6ae63b4`.
The same installed wheel passes 598 configured Linux regressions, zero skipped,
covering stdio/HTTP and the legacy tools. In the real F-Droid APK, the selected
`classes2.dex` still exposes 9,908 classes and the target's 59 methods after the
parent is closed; its original member SHA-256 matches an independent ZIP read.
See `artifacts/dex-entry-handle-20261202/installed-fdroid.json`. No performance,
Windows or public-install acceptance is implied.

## RC2 large artifact handles, summary pages, and class navigation, 2026-12-02

A fixed 3,582,288-byte APK with 16,384 DEX members made the earlier installed
wheel fail `load_artifact` with `response_limit`. Python and optional Rust
snapshot workers now return the DEX count, not the complete filename vector;
artifact identity and archive validation are unchanged. The next intermediate
wheel opened the same input but failed `apk_get_summary`. The rebuilt Linux
wheel and pinned aimard peer both open and summarize it over real MCP stdio.
All 16,384 summary paths and sizes were recovered across 17 bounded product
pages and checked against the original ZIP. The sorted path digest matches the
peer's single summary. Small responses retain `dex_entries`. This fixture
checks handle and inventory scale, not code queries across 16,384 DEX members.

The opt-in `hierarchy_view="navigation"` keeps the prior hierarchy as a prefix
and adds shortest-path supertypes and declared lexical enclosure. Installed
stdio on the local F-Droid APK found two anonymous classes enclosed by distinct
overloads of `getAppOverviewItems`; both full descriptors match independent
Baksmali output from the original `classes2.dex`. The supplied/external status
is scoped to this artifact. No `$`-based name heuristics or runtime resolution.
Receipt: `artifacts/dex-summary-pages-20261202/installed-stdio.json`; SHA-256
`f4cbc5d3679731163ff841a09b7b6c3a8667695bae71f5fc73a0a7411a794550`.
The same exact Linux wheel passes 474 configured regressions, zero skipped,
including stdio, HTTP, legacy tools and the optional ASC Rust integration.
This is not fresh Windows, public installation or performance acceptance.

On the earlier wheel, two DEX members with duplicate definitions made whole-artifact
code preparation reject a third member's unique class, although the peer could
find the unique class and its exact string reference. The new member-scoped
handle above addresses this without weakening whole-input duplicate detection.
Historical receipt:
`artifacts/dex-summary-pages-20261202/installed-duplicate-scope-open.json`.

## RC2 paged DEX source provenance, 2026-12-02

The rebuilt Linux `0.2.6rc2` wheel passes the former 1,024-member failure:
the exact installed wheel and pinned peer both list the final classes, return
the same last-class outline, and locate its unique string reference over
MCP stdio. The adapter returns all 1,024 source records over 11 pages, with
each SHA-256 and size checked against the original ZIP member. The 256 KiB
worker response budget is unchanged. Small results still include inline
`sources`; large session results advertise `source_inventory` instead.

The installed Linux selection passes 688 tests without skips. A separate test
against the same wheel also verifies a 1,024-member split, including its source
hashes after closing the parent handle. See
`artifacts/dex-source-inventory-20261202/installed-1024-stdio.json`,
`installed-regression.xml`, and `installed-split-1024.xml` in the same directory.
This is not a speed comparison, Windows validation, or public-install approval.

## Earlier RC2 large multidex queries, 2026-12-02

The local expanded RC2 canonical wheel crosses the former fixed 64-member
barrier in archive selection, logical DEX preparation/native reading, class
ownership and unified class inventory. The exact installed stdio comparison
against aimard now passes class listing, tail-class outline and its reference
on the same 65-member input; the 64-member reference case still passes.
Linux installed regressions pass 301 cases without skips. Another six scale
cases use the same installed wheel, including 256 physical DEX members, a
65-member AAB/APKS split set and one physical DEX 041 with 67 logical members.
The general archive, byte, snapshot integrity and response budgets still apply.
This earlier 1,024-member probe hit the 256 KiB preparation response limit;
the pinned peer completed the tail queries on the same input. Evidence:
`artifacts/dex-count-expansion-20261202/README.md`.

## RC2 startup and confirmed 65-DEX query gap, 2026-12-02

Compiling the complement of the DEX SimpleName range preserves the accepted
Unicode code points while removing most descriptor regex startup work. The
normal rebuilt Linux wheel passes 253 configured installed tests with no skips.
In a one-file diagnostic A/B with unchanged engine and native executables,
process start through the APK handle improves in all 24 pairs across four APKs
(paired per-APK medians: 28.6-50.5 ms faster). Raw load by itself is unchanged;
the feature and checksum contract is not relaxed. Evidence:
`artifacts/cold-import-rc2-20261202/README.md`.

Separate real stdio checks confirm that installed RC2 and the pinned peer both
query a 64-member synthetic DEX archive. Both open the 65-member variant and
report its exact SHA-256, but only the peer returns the 65 classes, the last
class outline and its string reference. RC2 returns `dex_count_limit` on the
three queries. This was fixed by the subsequent expanded candidate above.
Raw results and baksmali controls for the earlier candidate are in
`artifacts/dex-count-parity-20261202/README.md`.

## RC2 legacy DEX layout repairs, 2026-12-01

The same new package regression cases expose two failures on the rc1 pin:
legacy source lookup misses the second logical DEX in a ZIP Stored entry,
and legacy regex string references silently omit a known instruction when the
logical string IDs do not follow the physical data order. Independently
disassembling the ordered and reordered string fixtures with baksmali produces
identical output.

The local rc2 wheel and sdist pin the tested `sourcefixes.4` commit
`3076ba5d3bdfb6d987395f4d0a190716556160f2`, carrying both fixes. Ordinary
`pip install --upgrade` on Linux resolves it through a per-command local Git
URL rewrite; no engine override is installed after upgrade. Installed engine
identity matches all 80 Python file hashes. The two affected legacy flows over
stdio match the public 0.2.5 baseline on the same fixtures, and the new artifact
archive-diff/resource smoke passes. Evidence:
`artifacts/engine-string-order-20261201/runs/wheel-git-final/rc2-upgrade.json`
and `artifacts/engine-string-order-20261201/runs/sdist-git/rc2-upgrade.json`.
The Linux CPython 3.13 configured installed regression passes 1,837 tests,
zero skips: `artifacts/engine-string-order-20261201/runs/exact-regression/pytest.log`.
The RC2 dependency commit is not on the public remote. This is not public
installation, Windows acceptance, or release approval.

## Legacy DEX 041 upgrade blocker, 2026-12-01

The Linux CPython 3.13 ordinary-pip upgrade smoke did not cover the old
`asc_get_class_source` tool on a class in a later logical DEX. A follow-up
real-stdio run confirmed that public 0.2.5 with PyPI `droidasc 0.1.2.post6`
finds it, but 0.2.6rc1 with the pinned `sourcefixes.2` reports not found when
the ZIP entry is Stored. Both handle the same Deflate fixture.

A local `sourcefixes.3` backport keeps the non-041 prefix shortcut and defers
the 041 decision to the logical DEX scan. On the same installed rc1 wheel this
engine override restores source byte parity with the published baseline for both
fixtures and both classes, while preserving not-found for a genuinely absent
class. The same wheel pair passed 31 focused source and DEX 041 tests with
JDK 17, JADX and standalone Smali configured.
The packager's immutable dependency pin is unchanged; this does not
approve the unchanged rc1, a new default dependency, or a Windows release.
Evidence: `artifacts/engine-dex041-compat-20261201/runs/exact-wheel/legacy-dex041.json`.

## W2 measurement and sizing increment, 2026-10-31

Final harness-only candidate `99d51aa` passes CI 41176309158: all 25 jobs,
eight source suites and 16 canonical-sdist/exact-native-wheel suites, each with
2167 tests and zero failures/errors/skips. The collector verifies 12 artifact ZIP
server digests, all 69 runtime files, shipped tests/scripts and four native
wheels against the frozen commit. The unchanged adopted engine has 80 verified
files, including 23 unchanged official dadguard files; 120 explicit upstream regression executions,
56 signing variants and Linux/Windows Rust/stability checks pass. This unchanged-
dependency matrix is not a fresh per-suite PEP610 or ordinary-pip consumer gate.
`final-ci/ci-acceptance.json` SHA-256:
`76fe8dd5c97653c6c0ea1315e3ba01c2143a033e87039b5914445acc857168b8`.
Experimental product candidate `b387a9f` is not adopted. Timing-v3 removes redundant
per-page RSS walks without changing monitor limits, external deadlines or cleanup.
The precise regression fails twice on the old harness; the final harness suite
passes 86 tests. Two sizing regressions first fail on duplicate full-item encoding;
the changed limiter/cache/harness unit selection passes 123 tests without skips.
The wider initial local selection has 231 passes and 30 explicitly skipped
optional instruction-fixture cases; it is not the full acceptance gate. Both
compiled schema checks pass unchanged: 49 inputs and 20 output contracts.

The fresh v3 comparison uses the unchanged accepted W1 runtime. Its 36 complete
collections, original-byte truth, current provenance, quotas and cleanup pass:
`fresh-comparator/acceptance.json`, SHA-256
`228ed1ad84d33e18375e6880501b0de3581504bf0f5f0d929800b71b8efcce7a`.
The separate startup-overlap disclosure is bound by
`fresh-comparator/independent-review-addendum.json`, SHA-256
`95f50309419648c37b2f7227bbd49590de510c0b1cc05230a1d99521e44a41f1`.
All query batches are outside that preparation overlap. This is observer
correction, not product speedup, and does not rewrite timing-v2 receipts.

The byte-sizing prototype preserves 36 complete collections, 1314 query-page
attempts and 12 open/close structures. All three second-warm pairs improve and
the predeclared screen passes; close median regresses by 2.15%. The original
prototype acceptance is `prototype/acceptance.json`, SHA-256
`bf6055cc18f3709a74204d46bcebd07bc116aac1b46ed62beca81f3d0c994f31`.
Production syntax differs only by the independently audited nested-if to
short-circuit transformation, but its separate final A/B fails the predeclared
screen: second-warm median 4.2591 -> 4.7845 s (+12.34%), first complete +3.84%.
All 36 collections, 1314 pages and identity/resource checks pass. The original
final result is `final-performance/acceptance.json`, SHA-256
`abe005334aa2cfd154459bc5d4fcd2c62314667f0168ad3d7ee0b6d716c8602c`.
There is no accepted product gain and no remeasurement to select a green run.

Commit `99d51aa` restores all 69 runtime files exactly to accepted W1. The final
123-case limiter/cache/harness selection passes with zero skips, and the original
main environment's 80 engine files remain identical to the original release
sdist. Four of W1's eight historical transport comparison cells directly execute
this final runtime; the other four use the older comparison baseline. Runtime
transport evidence carries forward by exact identity;
the prepared additional smoke for the discarded change is not an acceptance
claim. The superseded product-candidate CI was cancelled to release its runners,
not treated as a test failure; the final harness-only matrix is separately accepted.
Inherited native execution evidence applies to the normal-clone/frozen binary
`edac0338...`, not the differing ignored `src/droidasc_mcp/_dexscan.abi3.so` in
the main checkout (`88d5585e...`). Native C source is unchanged; that ignored
binary was not replaced or newly accepted by the transport identity review.

The separate single prepare-only diagnostic completes without an install, sync,
server or second APK run. The unused first launcher was rejected before execution
because its inherited 128 MiB per-file guard would truncate a valid DEX bundle;
v2 keeps an 8 GiB per-file/temp bound and separate sampled 128 MiB artifact bound.
Its entire guarded attempt takes 8.0169 s, including before/after identity probes;
the profiled preparation reports 4.5953 s. All APK/runtime/native/SDK identities
match, all owned processes are reaped and temporary files are removed. Receipt:
`open-diagnostic-v2/attempt1/execution.json`, SHA-256
`b9835cca37132d2e56cddf72f5b18dfba182d2a48e582b759b22ae5f0faf3584`.
The pstats has background frames and cumulative entries exceeding wall time;
thread attribution and overlapping waits prevent an additive phase budget or
causal SQLite-share claim. It is an observation, not an MCP/performance adoption
gate. No startup candidate is adopted, and no compression/block-size or weakened
validation experiment is reopened.

All W2 paths above are relative to
`artifacts/competitor-gap-w2-20261031/`; no new publication is implied.
The combined evidence recheck passes in `W2-acceptance.json`, SHA-256
`9a0ebd08a9857ec372c4f6506441fdb13fd9a87f64be09fee00d713bd0562eeb`.
It accepts the measurement correction and preserved runtime while rejecting
the sizing optimization, not a new product speedup.

Current completion scope: [GOAL_02X.md](GOAL_02X.md). Competitor workflow closure,
ergonomics, performance and independent accuracy remain the overall completion criteria.

## Flat schema warm path, 2026-10-30

Accepted W1 candidate `b325c012` expands only the nonrecursive `DexRow` leaf at
`DexResult.properties.items.items` and `DexReferencePage.properties.items.items`.
Definitions, all other schema paths, strict server/client validation, response
fields and the default flat format remain. The output cache format becomes 2;
all 49 input records remain identical, with their source hash refreshed. Only
three of 69 runtime files change. The a6f96b8 engine and dependency metadata do not.

Formal production A/B: six alternating fresh stdio servers, 36 complete
collections and 1314 page attempts on the existing Douyin concurrent method/field
cell. Every complete result and page agrees with the original baseline after
checked session/cache-state normalization; input identity and provenance remain.
Warm batch median is 5.97930 -> 5.48055 s (-8.3413%), cold 7.3437 -> 6.9929 s,
and process-to-first-complete 11.3237 -> 10.9462 s. The registered compiled
schemas are actually used and equal all 20 measured prototype schema dictionaries.

A separate fresh pinned-competitor comparison uses the same interpreter,
dependencies, original APK, four CPUs and resource limits. It reuses existing
cached dependency files through a verified shared test path, not a new consumer
installation. Its 36 new complete collections match the sealed G8 original-byte
truth; current source mappings and engine-dependent input IDs are independently
checked, with complete pagination replayed. No new oracle scan is claimed.

| Batch metric | Product seconds | Competitor seconds |
| --- | --- | --- |
| First complete concurrent batch | 7.0884 | 19.7914 |
| First warm batch | 5.4421 | 7.7288 |
| Second warm batch | 5.5301 | 5.1056 |
| Preset aggregate warm median | 5.47315 | 6.20615 |

The aggregate improves by 11.8109%, replacing G8's historical +6.86% result for
this refreshed cell only. The second warm batch still favors the comparator in
all three rounds (+8.3144% product median); this is not every-repeat or universal
parity. Open remains 3.2393/0.556 s, whereas process-to-first-complete is
11.068/21.1063 s. Sampled peak server RSS is 164,282,368/1,999,163,392 bytes;
private temporary logical storage is 477,976,012/0 observed bytes. Different
resources and different output shapes are not interchangeable performance claims.

Eight small existing-fixture baseline/final stdio/HTTP cells also pass: eight
complete collections, 16 full pages, eight warm-first pages and 48 tool calls.
Both advertised contract profiles keep the default strict SDK validator, all
payload/provenance fields and clean close/storage/children. Decoded compact tool
metadata grows 146416 -> 156676 bytes for legacy and 230098 -> 252670 for artifact.
This is a measured listing-size cost, not a listing-latency or model-success win.
Some invalid-result SDK schema-context dumps grow; constraints, rejection reasons
and paths remain equivalent, not byte-identical dump strings.

Existing source/package CI 40922087963 passes all 25 jobs: eight source and
sixteen canonical-sdist/exact-wheel suites across Linux/Windows Python 3.10-3.13,
each 2162 tests with zero failures/errors/skips. All 12 downloaded ZIPs match
server digests; package sources, dependencies, four native wheels, signing,
Rust and stability gates pass. No new ordinary-pip campaign was added.
Independent combined closure is
`artifacts/competitor-gap-warm-residual-20261030/W1-acceptance.json`, SHA-256
`5be9b0cf2600cb29bd7a356371204b14cb323f0350c3c6cf480ee4c9e86ec8e7`.
It rechecks existing receipt bindings and ZIP member bytes, not another benchmark
or oracle run. Component evidence:
`artifacts/competitor-gap-warm-residual-20261030/final-performance/acceptance.json`
(`ddc918f41a5b21767d669e5f7bc1dd7b3058430275f4860b378a52cfcd6e353c`),
`fresh-comparator/acceptance.json`
(`129c0de5a1ce5f93cd9f2d9e7ac4167fb20090073f4a8a3b8248237579ef8299`)
and `transport-smoke/attempt2/verification.json`
(`37551fbd277c5fdc56ba8ed10d4124c1797c2afd5acdddab13fb96f08f307641`).
The source dependency, preserved D1 ordinary-pip proof and published v0.2.5 are
unchanged. W1 is accepted development, not a new release. The finite batch's
agreed gates are complete; thermal-start waiver and all existing coverage limits
remain explicit rather than new unbounded requirements.

## Default dependency adoption, 2026-10-30

D1 is accepted for the development dependency `0.1.2.post3+sourcefixes.2`, pinned to
Git source `archived revision` and subdirectory
`third_party/droidasc_sourcefixes`. The candidate is `cdb4f35`; the independently
accepted gates have deliberately different scopes:

| Gate | Verified scope | Evidence under artifacts/competitor-gap-g17-20261029 |
| --- | --- | --- |
| Existing changed-dependency matrix | CI 40908697104, 25 successful jobs; eight source and sixteen installed-package suites across Linux/Windows Python 3.10-3.13, each 2030 tests with zero failures/errors/skips | adoption-ci/ci-acceptance.json |
| Ordinary pip consumers | Linux Python 3.13 CI 40915579504, helper commit 05c5088; two fresh venvs install the canonical sdist/native wheel with the complete resolver and no seeds, --no-deps or overlays; each passes four real-worker regressions plus one installed-identity case with zero skips | adoption-pip-ci/acceptance.json |
| Normal locked uv | Clean HTTPS clone at cdb4f35, ordinary existing uv cache and verified Git dependency identity; no cold-cache claim | adoption-uv-normal-cache/receipt.json |
| Normal uv MCP workflows | Eight complete plain/metadata collections over stdio/HTTP, all source bytes/page fields match G15 after checked session mapping, 656 ordered links per metadata collection and both original Throws annotations preserved | adoption-uv-workflows/verification.json |

Independent combined closure:
`artifacts/competitor-gap-g17-20261029/D1-acceptance.json`, SHA-256
`c4eb9eafa0a2409b5ef180ad91638ab9f68375b8e512ee0b9c3ac4d57e13b63f`.
It rechecks the CI ZIP/download bindings, ordinary-pip evidence, normal-uv install
and workflow bindings, and the preserved G17 navigation receipt. The original local
main-environment engine's 80 files remain unchanged; default adoption is verified
through the development dependency definition and the separately proven clean installs.

The ordinary-pip job reuses the exact already-accepted matrix artifacts, not a local
replacement build. Canonical sdist SHA-256 is
`cc4f8011dff1f2834a090bcaf54ce39225c4dc18edbd646cf8b2064b90ef0326`;
Linux cp311-abi3 native-wheel SHA-256 is
`e194ecb95cceee0efe855c074b575fbc2f9793afbf9789ee5ecbd6e9efa6689f`.
Both fresh consumers verify PEP 610 URL/SHA/subdirectory, all 80 engine Python files,
all 23 original dadguard files, all 69 MCP runtime sources and matching
`Requires-Dist`. Their ten targeted test executions are separate from the 24 full
matrix suites; neither is counted as a replacement for the other.

The local direct-network/TLS failures, cold-cache attempts and interrupted consumers
remain preserved under the adoption evidence directories. They are not relabeled as
successful installs; the remote ordinary-pip gate now supplies the missing proof.
The Linux/Windows locked source/package matrix does not establish Windows ordinary
pip acceptance, and the eight MCP collections use the verified uv environment rather
than the pip consumers. Published v0.2.5 assets are unchanged; this accepted development
increment is not released. At the D1 checkpoint the approximately 6.86% default-flat
Douyin warm residual remained; W1 above refreshes that cell separately. D1 itself
establishes neither a latency improvement nor overall competitor parity.
Uncached source-dependency installation still requires Git and GitHub HTTPS; no public
upstream PR or new package release is claimed by this downstream adoption.
Earlier sections below retain their original checkpoint-specific scope and failures.

## Selected member navigation, 2026-10-30

G17 completes four real stdio/HTTP sessions on the manifest-discovered WeChat and
Douyin application classes: 102 calls, 94 response pages, 36 complete paginated
collections and 12 exact Smali collections (six distinct methods). Independent
Androguard scans consume all instructions in 69 original DEX files, 73,977,365
instructions in total. All selected outgoing/incoming/field multisets match with
no missing or extra sites; exact method flags/opcodes/member operands and the
logical-to-original-physical DEX mappings agree. Full public responses are compared
after checking and normalizing only per-session handles; engine and input identity
remain checked. The first Douyin oracle hits its 300-second window; the separate
600-second full attempt passes in 526.21 seconds. Both attempts are retained.

Evidence: artifacts/competitor-gap-g17-20261029/g17-acceptance.json, SHA-256
130392e03f2bbfab69c82e4933e2f1e2636aa478956a1c62b77f00d5fc09ea0e;
independent/verify_acceptance.py replays the sealed checks without another APK scan.
Scope is the selected source-member navigation chain, not all classes, dynamic
dispatch resolution or a performance claim. D1 above now accepts default development
dependency adoption of these verified fixes through separate installation/package
gates, without adding another corpus expansion or a performance claim to G17.

## Original type-link package check, 2026-10-29

G14 independently verifies all 343 method/field tokens and nine selected complete
reference-site sets against original DEX identities/instructions, but finds 25
additional class links with invalid identities on the manifest-discovered F-Droid
application class. G15 reuses adjacent original field/return/argument tokens and
the existing ASC Writer-extension pattern for raw array types, without modifying
bundled dadguard or introducing an MCP-private import. The first candidate misses
one array-component identity and is not accepted; attempts.md retains that run.

The final local dependency wheel `0.1.2.post3+sourcefixes.2`, local upstream commit
140b05c, changes only the ASC decompiler file among 80 Python files. All 23 released
dadguard files, accepted G12 MCP sources/native wheel, license and main environment
remain unchanged. Normal installed-wheel fixtures fail 8/16 before and pass 16/16
after; selected upstream tests pass 48 cases plus four subtests. Eight complete
plain/metadata stdio/HTTP collections preserve all source bytes, correct 21 raw
class identities, remove four keyword links and retain the other 635 ordered links
and global Unicode spans. The independent oracle checks original type/member tables
and the selected onCreate new-array operand. G14's nine instruction sites are reused
only for byte-identical member links, not described as freshly rerun. Input-ID
version-bound derivation is checked before normalizing cross-version pages.

Evidence: artifacts/competitor-gap-g15-20261029/g15-acceptance.json. Scope is an
isolated Linux Python 3.13 package candidate for this selected class, not default
dependency adoption, a portable changed-dependency gate, a release or a performance
claim.

G16 completes 32 additional complete ordinary/metadata source collections over both
transports on WeChat/Douyin manifest application classes. All source bytes match the
official engine. Original owning-DEX type/member tables and encoded class definitions
validate 460 member and 356 class tokens; all 69 original DEX hashes are checked using
reported logical-to-container entry mappings. Eight class identities are corrected,
42 keyword links removed and all other ordered links/spans preserved. The first
verifier confused a logical DEX label with its original ZIP entry; the recorded
provenance is correct and the verifier is corrected without rerunning workflows.
The final receipt separately seals a formerly live output-log digest after process
exit. Original failed verifier/log receipts are retained. Evidence:
artifacts/competitor-gap-g16-20261029/g16-acceptance-final.json. Scope is two selected
application classes in the same normal installed Linux environments, not all classes,
fresh full instruction-site revalidation, portable adoption or a performance claim.

## Annotation dependency package integration, 2026-10-29

G13's local dependency build starts from the lock-pinned official droidasc sdist,
whose 80 Python files equal the official wheel and installed dependency. The local
`0.1.2.post3+annotations.1` wheel changes only the two lazy annotation-directory
resolution lines; all 23 bundled dadguard files are unchanged. Wheel RECORD, sdist/
wheel equality, license retention and the local modification notice are checked.
Two clean environments install normal official/local dependency wheels and the same
accepted G12 native MCP wheel, without PYTHONPATH, editable installs or source overlays.
All other distribution versions and all 69 MCP runtime source files are equal.

Four serial real MCP sessions (before/after, stdio/HTTP) collect complete ordinary and
metadata source twice, 16 collections total. The class is discovered from the manifest
and its complete outline is read first. Both transports and warm reads match. The
only source changes are the two original-DEX-confirmed Throws annotations; all 660
ordered links and shifted Unicode spans equal the corrected G10 output. Input IDs
are independently reconstructed from engine version and ordered original DEX hashes,
not silently ignored. Installed generated-fixture tests fail 2/4 on the official
wheel and pass 4/4 on the local wheel. Original APK and 80 main-environment dependency
files remain unchanged; all owned storage/children are removed. Verification retries
and their narrow comparison mistakes are retained in package-integration/attempts.md.

Evidence: artifacts/competitor-gap-g13-20261029/package-integration/
integration-verification.json. This accepts an isolated Linux Python 3.13 installable
candidate, not main dependency adoption, a cross-platform changed-dependency gate,
performance parity or a release. A prepared upstream contribution remains local;
no public fork/PR, upstream push, package publication or installed dependency change
has occurred. Fresh checked main/dev/open-PR diffs contain no corresponding fix;
source-review/review.json binds those read-only checks. Public contribution permission
and portable dependency availability/integration remain open while G14 proceeds.

## Metadata source reuse acceptance, 2026-10-29

G12 extends the same bounded snapshot mechanism to the existing ASC metadata
facade. It retains complete source and serialized ordered token links in one shared
cache budget, preserving Python Unicode line boundaries and global code-point spans.
Source plus reference export bytes share one disk reservation. No new decompiler,
cache database or ASC-private import is added; physical DEX 041 stays on its old path.
An oversized later plain-source line now falls back to the worker's exact error
envelope instead of adding two optional provenance fields, the scoped G11 residual.

Evidence under artifacts/competitor-gap-g12-20261029 binds 12 serial alternating
fresh-server stdio trials, 24 complete collections and two complete HTTP collections.
Every source byte, page diagnostic, ordered token row and global span equals the
baseline. An unpaged ASC facade on separately read original DEX bytes checks the
adapter/pagination, not independent decompiler correctness. F-Droid has 489 lines,
five pages and all 660 token links; WeChat has 62 lines and all 38 links. F-Droid
first/repeated medians change from 0.7985/0.7781 to 0.2413/0.0779 seconds. WeChat's
one-page first call changes from 0.1299 to 0.1328, not an improvement, while its
repeat changes from 0.1060 to 0.0089 seconds. Original APKs and 80 installed
ASC/dadguard Python files remain unchanged. Four CPUs, serial timing and the thermal
start waiver are recorded; this is no comparator, cool-host or general-memory claim.
All 124 focused tests pass, including 21 new cases. Final adopted commit 5a96ea6
passes all 2013 local tests and CI 40801161988,
25/25 jobs. Eight Linux/Windows Python 3.10-3.13 source suites and sixteen installed
canonical-sdist/exact-wheel suites each pass 2013 tests with zero failures/errors/skips.
Twelve artifact ZIPs, canonical sdist/four native wheels and all 69 runtime source
files match the frozen candidate. Four more complete adopted-runtime stdio collections
match the byte-identical prototype. g12-acceptance.json binds these checks, original
input hashes and unchanged main/tag/latest/asset digests. G10 annotation dependency
integration remains separate; a local upstream contribution with generated-fixture
regressions is prepared under artifacts/competitor-gap-g13-20261029, not installed.
Neither G11 nor G12 changes the published v0.2.5 assets.

## Session source reuse acceptance, 2026-10-29

G11 reuses the existing public-CLI complete snapshot rather than decompiling each
plain class-source page. Its decoded text and serialized provenance share the existing
cache budget/TTL/entry count. Prepared/runtime changes invalidate reuse; session close
removes it. Export storage uses the shared disk reservation, with normal-worker fallback
when optional caching cannot be used. Page bounds, complete response limits, original
source records and malformed-query error envelopes are preserved. Metadata/token-link
source and physical DEX 041 normalization are separate. Final runtime evidence under
artifacts/competitor-gap-g11-20261029/final checks 12 serial alternating stdio trials,
24 complete original-byte/public-CLI-checked collections and two complete HTTP
collections, including all page diagnostics and owned cleanup. F-Droid first/repeated
complete-source medians change from 1.0565/1.0717 to 0.2530/0.0349 seconds; WeChat
changes from 0.2746/0.2290 to 0.2556/0.0072. These are scoped current-host measurements,
not comparator or general-memory claims. All 103 final focused tests pass, including
17 new regressions. Earlier 1988/1989-test suites precede final compatibility guards.
Final commit 3709bf2 passes CI 40796945147,
25/25 jobs: eight source and sixteen canonical-sdist/exact-wheel suites each pass
1992 tests with zero failures/errors/skips. All twelve CI ZIPs, four native wheels
and 69 runtime sources match the frozen candidate. g11-acceptance.json binds these
checks and unchanged main/tag/latest/asset digests, with the later oversized-line
error's two extra optional fields explicitly retained as a residual, addressed by
G12. This is development acceptance, not released v0.2.5 code or universal parity.

## Post-release compact handle inventory, 2026-10-29

The development branch reuses PreparationZipFile for the upstream-derived artifact
handle inventory, avoiding retained ZipInfo objects for ordinary resources. Aggregate
expanded bytes and largest DEX size preserve the existing budgets. Original input
copy/hash/identity checks, lazy code preparation and ordinary resource readers remain.
Eight new adopted regressions pass. The isolated prototype passes 1975 local tests,
30 serial alternating real-MCP trials and 60 complete collections independently
checked against original bytes. Production adoption only removes an unused import
and formats the same function bodies. Final development commit
`eb8159a6416dabd231ff074fb1cf3fb27ec0d23e` passes
CI 40787653294,
25/25 jobs. Eight Linux/Windows Python 3.10-3.13 source cells and sixteen installed
canonical-sdist/exact-wheel suites each pass 1975 tests with zero failures/errors/skips.
Twelve original CI ZIP digests, the canonical sdist, four exact native wheels and all
69 frozen runtime source files are checked. Fresh stdio/HTTP covers resource-heavy APK,
multi-module AAB, nested AAR, prefixed ZIP64, deferred DEX, original entry metadata,
aggregate expanded/DEX limits and complete owned cleanup. g7-acceptance.json accepts
development only and freshly checks main/tag/latest/asset digests unchanged.
This is not part of the published v0.2.5 runtime or a final-commit optimization ratio.
Evidence: artifacts/competitor-gap-g7-20261029. Its initial Taobao pilot overlapped
owned tests and is excluded from latency acceptance; clean-matched is separate.

## Complete concurrency reassessment, 2026-10-29

artifacts/competitor-gap-g8-20261029/g8-acceptance.json binds 24 serial alternating
real-MCP trials and 144 independently checked complete collections against original
APK bytes, with pinned comparator source/runtime and original request/cursor replay.
Two APKs, flat/grouped cells, four CPUs and three rounds are checked; no code or
default changes occur. Douyin first complete concurrent batches are 8.6289/22.8832 s
flat and 7.5928/23.7598 s grouped, product/comparator medians. Repeated medians are
7.0980/6.6423 s flat and 5.9162/6.6485 s grouped. WeChat repeated medians are
3.6886/3.9304 s flat and 3.7225/3.8728 s grouped. Douyin default flat retains a
roughly 7% warm residual. Separate format cells do not prove a causal format speedup,
and the explicit temperature-start waiver does not establish cool-host performance.
Historical Taobao comparator failures are not declared fixed by these cells.

The G9 diagnosis under artifacts/competitor-gap-g9-20261029 verifies twelve cached
flat pages equal G8, including cleanup/runtime identity. Client instrumentation shows
substantial jsonschema validation cost; it does not justify another cache or disabling
validation. g9-diagnosis.json records diagnosis only, not a performance fix or release.

## Source navigation probe, 2026-10-29

artifacts/competitor-gap-g10-20261029 retains a full real manifest-to-application-class
source workflow. A separate original-DEX annotation reader confirms two Throws method
annotations missing in current ASC CLI and metadata output but shown by the comparator.
The source outputs differ, so the single pilot pair is not equal-correctness timing
acceptance. Current and historical reference-query correctness gates are separate.

An isolated upstream ASC candidate at 9216fe2 adds lazy annotation-directory loading
for the selected class and reuses existing source rendering. The new focused tests
first fail twice, then 48 tests plus four subtests pass. Fresh public CLI adds only the
two annotation lines; real stdio reconstructs all five metadata pages equal to comparator
text, and all 660 existing token links preserve identity and shifted code-point spans.
The first verifier's invalid plain-CLI/metadata text equality assertion is retained and
documented separately. A final overlay retains the actual installed dadguard wheel
rather than the Git checkout's two differing files, repeating all 52 tests/subtests
and five complete metadata pages. installed-deps-verification.json binds that retest.
upstream-candidate-verification.json accepts an isolated prototype,
not an installed dependency change, MCP product fix, new package gate or publication.

## v0.2.5 published, 2026-10-29

The maintainer approved publication after scoped B1-B6/G1-G6 acceptance. This
candidate changes version metadata and release documentation, retaining the accepted
`ead1a91` runtime sources. The final preservation receipt is
artifacts/competitor-gap-b6-resume-20261029/g6-acceptance.json: 25 successful CI jobs,
1967 tests per source/package cell, fresh raw stdio/HTTP DEX 041 workflows and 60
independently checked complete large-APK collections. Its explicit current-host
temperature override is recorded separately from cool-host performance claims.

Fresh versioned evidence is in artifacts/release-025-20261029. Commit
`87b3630769480b85349ae44c4021c8641b0c155b` passes
CI 40784077867,
all 25 jobs. Linux/Windows Python 3.10-3.13 source, canonical-sdist and exact-wheel
suites each pass 1967 tests with zero skips; signing, Rust and stability checks pass.
All twelve downloaded artifact ZIPs match server digests. The five distributions
contain the same 69 accepted runtime source files. The four wheels and canonical
Ubuntu Python 3.11 sdist are published unchanged, alongside SHA256SUMS.
acceptance.json and published-readback.json bind the CI originals, versions and
downloaded hashes to the [release](https://github.com/cnlnn/droidasc-mcp/releases/tag/v0.2.5).
Main and annotated tag matched that commit at publication; Latest, six server
asset digests and downloaded bytes agree. Older releases and tags are unchanged.
Subsequent development changes have separate receipts and are not release contents.

## v0.2.4 release candidate, 2026-10-27

The current candidate freezes the post-consolidation workflow changes described in
CHANGELOG.md. Its initial full local assessment is preserved in
artifacts/release-assessment-20261027/source-full.xml, including the stale nullable-schema
assertion failure. The corrected assertion validates accepted/rejected JSON values rather
than requiring the older `anyOf` spelling. Release acceptance must bind the frozen commit
to fresh Linux/Windows Python 3.10-3.13 results, the canonical sdist, exact native wheels
and original-input reference checks. New receipts live in artifacts/release-024-20261027;
the release notes identify the final CI and package hashes after those gates pass.
Earlier evidence below retains its original runtime and scope; it is not a substitute for
this candidate's final package acceptance or proof of overall performance completion.

The first candidate 014969b passes all 1490 local Linux source tests with zero skips.
CI 40430197917 passes 17 jobs but fails all eight Windows source/distribution jobs with
a test-fixture lifetime error: the corrupt-reference-count mutation commits its SQLite
transaction without closing the connection before checking file cleanup. Production cache
cleanup correctly retains its reservation when Windows refuses deletion of that open file.
The fixture now explicitly closes the connection, with a closed-handle assertion that also
fails on Linux before the fix. Production runtime sources are unchanged. The failed CI,
packages, local red test and original-oracle timeout/retry are preserved under
artifacts/release-024-20261027; the SQLite-only candidate's local 1490-pass receipt is in
candidate2. Complete downloaded logs also expose a Windows timer-resolution failure in
the full-collection benchmark unit test: a 10-ms sleep can leave successive monotonic
readings equal. That test now advances a module-local deterministic clock per fake response
and asserts exact complete-collection and per-attempt durations, retaining strict last-page
and response-limit recovery checks. Real benchmark timing code is unchanged. Superseded
CI 40431741392 was cancelled; final source/package gates use the candidate3 subdirectory.
The independent Douyin JVM oracle timed out once at 180 seconds and passed a separate
same-parameter retry; this is not a product-query failure or a performance acceptance result.

## Complete concurrency development checks, 2026-10-24

The full_concurrent harness now collects every method and field page concurrently and
independently checks the actual request/cursor/collection inventory. The unchanged
`3bb432d` production runtime passes all 72 complete collections across three APKs,
two/four CPUs, three matched rounds and two repeats. Comparator replay accepts 60 of 72;
12 Taobao field collections each have 97 extra sites, excluding those batch timings from
equal-correct-result comparisons. Four-CPU Douyin complete repeated concurrency still
loses: 7.5007 versus 6.2604 seconds median. First-page wins do not close that deficit.

The initial graph batch exposed an async deadline/cleanup overrun and was stopped, with
its evidence preserved. The harness now has a separate owned-child watchdog, tested with
a blocked event loop and a real sleeping child. The focused harness gate passes 110 tests
with zero skips in artifacts/graph-concurrent-20261024/harness-provenance-fixed.xml.
This is not new Linux/Windows/package acceptance or publication approval. Full details
and timing scope are in STARTUP_STORAGE_EXPERIMENTS.md.

The deadline-fixed large-graph batch additionally accepts 24 measured product graphs
against a fresh full index built from original DEX bytes and independently decodes every
emitted call site. All graphs explicitly reach their 128-KiB output bound. The comparator's
12 trials time out at 30.0350-30.0761 seconds, so there is no equal-success graph timing
ratio. Eleven records show watchdog expiry and one async timeout finishes first. The
interrupted Douyin offline replay is preserved and resumed separately; no timing batch
was repeated. artifacts/graph-concurrent-20261024/summary.json binds the accepted receipts.
This proves bounded output equality and emitted-site validity, not independent full-graph
completeness or broader workflow closure.

## Consolidated v0.2.3, 2026-10-23

The maintainer requested withdrawal of v0.2.3-v0.2.9 and fresh consolidation as v0.2.3.
The original release metadata/assets and tag objects are backed up and hash-verified under
artifacts/reissue-023-20261023/backup. v0.2.2 and earlier remain unchanged. Current runtime
sources are retained from 159a6f39b0764f44e27c05203ab53573cd344dc4; version metadata and
release documentation are updated. Fresh Linux/Windows Python 3.10-3.13, canonical-sdist,
native-wheel, signing, Rust and stability acceptance passed on the consolidated release commit
`12a4fc51ba36a64a54bc3623dc348a499f466ac9`:
CI 39939932398, all 25 jobs.
Each source OS/Python cell passed 1184 tests with zero errors, failures or skips; all eight
distribution cells tested both the canonical sdist and their exact native wheel, each with
1184 passing tests. Four package jobs, two Rust jobs, two stability jobs and the fixture job
also passed. The six release assets were downloaded again and checked against local and
server SHA-256 values; main and the annotated release tag target the same accepted commit.
Release metadata, asset hashes, preserved older releases and withdrawn tags were read back
under artifacts/reissue-0.2.3-ci-39939932398/{acceptance-summary,published-readback}.json.
The [consolidated release](https://github.com/cnlnn/droidasc-mcp/releases/tag/v0.2.3) is published.
These receipts cover that frozen release, not subsequent development-branch changes.

## Workflow candidate, 2026-10-23

Candidate e3f381927c98976d4b2052ec29e0d86136e47c48 remains on
the development branch, not main or the published tag.
CI 39967501671 passes
all 25 jobs: each of eight Linux/Windows Python 3.10-3.13 source cells passes 1264 tests
without failures/errors/skips; each distribution cell passes the same 1264 tests on both
the canonical sdist and its exact native wheel. Source cells additionally pass seven
independent signing variants; package, Rust, stability and fixture jobs pass.

The initial f144c08 run 39962833696 is not acceptance: Windows pytest setup/teardown
failed because auto-generated test IDs contained full oversized XML payloads and exceeded
the 32767-character environment-variable limit. Fixed short IDs retain every payload and
assertion and explicitly bound the node ID. The failing attempt was cancelled and retained.

Evidence: artifacts/workflow-entry-ci-39967501671/acceptance-summary.json verifies all
12 downloaded artifact ZIP digests, 24 extracted files, canonical-sdist hashes in all
eight distribution logs, packaged runtime source against the commit, four wheel identities
and installed-byte checks. wheel-original-accuracy.json binds the exact Linux CI wheel and
installed native extension to full independent original ownership/snapshot checks for all
884805 classes across Taobao/WeChat/Douyin and complete selected Taobao reference/diagnostic
comparisons (24461 method sites, 332 field sites, 12495817 instructions, three rounds each).
The native oracle driver Path fix has two regressions executing the real child command.

These receipts do not prove all-query/all-APK accuracy, lower total memory, a universal
startup advantage or complete competitor workflow superiority. They do not authorize a
new release; the current startup/storage experiments are separate and remain isolated.

## Complete MCP Reference Pages

The latest adaptive-page increment keeps the 256-KiB DEX-response ceiling and requested
maximum row count, returning a complete prefix with explicit byte-limit hints and exact
continuations instead of requiring a failed oversized attempt. Its focused gate passes
288 tests, zero skips, with 52 deliberate other-integration deselections:
artifacts/adaptive-reference-pages-20261024/targeted-complete.xml. Both real transports
collect all 2000 individual sites from a generated DEX twice without retry; independent
verifier regressions reject false byte hints, oversize and incorrect continuations.
The input/output schema checks and pinned 25-tool/2-resource/3-prompt/87-parameter
inventory audit also pass; inventory is not behavioral acceptance of all parameters.
The new accepted/summary.json under that root binds all 98581 original selected sites
over 148 pages, 36 matched trials and 72 independent collection replays. Every product
collection passes. Six competitor Taobao-field replays retain the 97-extra-site failure;
the other 30 comparator collections pass. All 36 frozen before/after complete responses
also match independent current acceptance, including ordered duplicates and diagnostics.
Paired latency effects are mixed, not a universal improvement. Fresh comparisons still
lose on Taobao/Douyin method repeats, Taobao complete-method startup and WeChat field
startup. See STARTUP_STORAGE_EXPERIMENTS.md for exact medians and separate RSS/tmpfs
costs. Full current-runtime Linux/Windows/canonical-package gates remain outstanding;
the following earlier counts and CI receipts are historical, not approval of this runtime.

The subsequent output-schema-only increment uses Pydantic's equivalent primitive type
unions, retaining strict runtime contracts and all result fields. Its focused gate passes
203 tests, zero skips, with 52 deliberately deselected other integration cases:
artifacts/selected-reference-cache-20261024/schema-types-transport-final.xml.
All generated nullable leaves and retained constrained unions are checked against the
original schemas, including the older-Pydantic fallback. Both real MCP transports cover
references, fuzzy queries, graphs and resource views. See STARTUP_STORAGE_EXPERIMENTS.md
for the separate frozen-source three-APK before/after trial scope. This is not a new
full Linux/Windows or canonical-package gate; the following 196-test cache run is historical.
Fresh current-runtime receipts under schema-types/summary.json independently pass all
98581 selected original sites/200 pages and all 36 product collection replays across
36 matched trials. Six competitor Taobao field replays fail with the same 97 extra
sites each; the other 30 comparator collections pass. The separate frozen before/after
trial's 36 complete collections match accepted current responses, including order,
duplicates and full diagnostics: schema-paired-runtime/accuracy.json. The source,
inputs, benchmark and independent oracle identities are bound and unchanged. All three
method-repeat medians and WeChat field startup still lose in this fresh comparator
batch. See STARTUP_STORAGE_EXPERIMENTS.md for exact timings, resources and batch limits.

Implementation follow-up, 2026-10-24: the development runtime now has a session-accounted
complete-selected-set cache and bounded host paging. It differs from e3f3819. The targeted
suite passes 196 tests, zero skips and 56 intentional other-integration deselections:
artifacts/selected-reference-cache-20261024/focused-transport-bounded-retry-final.xml. It covers real
stdio/HTTP reference/fuzzy pages, full cached response equality, quotas, concurrent fills,
cancelled page waiters, corruption, input changes and lease/file cleanup. Fresh full
Linux/Windows and canonical-package gates remain open for this new runtime. See
STARTUP_STORAGE_EXPERIMENTS.md for failed attempts and exact large-input receipt scope.
The final new-runtime summary is
artifacts/selected-reference-cache-20261024/bounded-retry/summary.json: all 98581
selected original-byte sites and 200 pages pass, as do all 36 product collection
replays. All 36 matched benchmark trials complete; six competitor Taobao field
collections fail independent equality (97 extra sites each). Those failures are not
rewritten as passing accuracy or equal-correct-result timing. First complete query
latency improves relative to the paired competitor in this corpus, while repeat and
startup deficits remain explicit. Source/runtime and helper identities are unchanged
through the final run; the earlier failed timeout and pre-bounded-retry run stay separate.

The preceding complete-collection benchmark and isolated selected-result spool experiments are
recorded in STARTUP_STORAGE_EXPERIMENTS.md. At those experiments the runtime still matched
e3f3819; neither private prototype was adopted or approved for release. The benchmark/normalization/replay
selection passes 95 local tests without skips: full-page-benchmark-targeted-final.xml under
artifacts/startup-next-20261023. This is distinct from the earlier 95-test container/reference
selection below and does not raise the exact e3f3819 CI count.

The development-only verifier scripts/verify_mcp_reference_pages.py reads every successful
page for String.equals method references and Build.MODEL field references through real
stdio. A frozen independent JVM scanner consumes original APK bytes, mapped to canonical
names only after independently enumerating every original DEX. Missing DEX entries,
duplicate inventories, swapped canonical mappings, altered bytes, diagnostic changes,
same-count corruptions, wrong ordering and skipped/repeated continuation offsets fail.
Only implementation-specific backend/backend_version labels are excluded from equality.

Evidence root: artifacts/startup-next-20261023. The final batch receipt is
current-reference-pages-corpus-final.json; its three
current-{taobao,wechat,douyin}-mcp-full-reference-pages-final.json receipts pass:

| Input | Complete method sites | Complete field sites | Successful pages | Instructions per full query |
| --- | --- | --- | --- | --- |
| Taobao | 24461 | 332 | 50 | 12495817 |
| WeChat | 26184 | 110 | 54 | 21430036 |
| Douyin | 47005 | 489 | 96 | 52547329 |

All 98581 ordered rows and every scanner diagnostic agree, not just totals. Each method
query first receives response_limit at limit=1000, records that response and retries the
same offset at limit=500. No rows are lost by recovery. These 200 successful pages are
not 200 distinct full instruction corpora; changing offsets currently repeats scans.
Original input, runtime, scanner source, executable and jar hashes stay unchanged;
original DEX inventory/canonical mapping, session/input/source provenance and complete
owned-temporary cleanup pass. The independent JVM's explicit heap cap is 1024 MiB;
its work/storage are accuracy-oracle costs, not product latency or RSS measurements.

The initial two attempts remain failed evidence: oversized pages, then an incorrectly
compared backend-version label; the initial Douyin scanner also exited nonzero with a
512-MiB heap (that first receipt did not preserve stderr, so its root cause is not claimed).
Two regressions subsequently exposed and fixed a verifier-only common-mode inventory gap:
an omitted original DEX or swapped canonical mapping must not be accepted based solely on
session metadata. All three complete transport checks were rerun after that fix. Earlier
checked receipts are separate; their exact helper is retained as reference-pages-checked-verifier.py.

The final verifier, container and preparation-directory selection passes 95 tests with no
failures/errors/skips: reference-pages-and-prefetch-final-targeted.xml. This is not a
replacement for a final full source/package/Windows matrix. Runtime code is unchanged
from e3f3819; the added acceptance scripts/tests do not change its historical CI count.
Full-collection performance against the competitor, additional graph inputs and the
startup/storage gaps remain open; no new publication is approved by these receipts.

## Historical v0.2.x native-query evidence

The versioned publication statements below describe the withdrawn increments, not current
download availability. Original receipt versions and commits are preserved; they are not
relabelled as fresh acceptance of the consolidated v0.2.3.

The maintainer superseded the replacement-v0.3.0 plan with accepted 0.2.x increments.
Old v0.3.0/v0.4.0/v0.4.1/v0.5.0 releases and tags were withdrawn on 2026-10-23 after
verifying their backup metadata, all 16 asset hashes and Git tag objects. v0.2.2 and
earlier releases/tags remain unchanged. v0.2.3 was published, targeting
4c28572935eda91bd8250c54d1663526d532a858 on main and its annotated tag.
CI 39826824176 passes all 17 jobs: each of the eight Linux/Windows Python 3.10-3.13
cells passes 1019 tests, zero failures/errors/skips, plus signing, Rust, stability,
packaging and both clean-distribution jobs. The latter use the same canonical sdist.
The exact accepted Linux/Windows native wheels and sdist were published, downloaded
again and matched to both local SHA-256 and GitHub asset digests. Evidence is under
artifacts/acceptance-0.2.3-ci-39826824176, including acceptance-summary.json and
published-readback.json. This increment does not close the overall performance/workflow goal.

v0.2.4 was published, targeting 29475d9f58edc09969ee08bd6491bd515752a41a.
CI 39836635008 passes all 17 jobs, including 1075 tests per Linux/Windows Python 3.10-3.13
cell with zero failures/errors/skips and both canonical-sdist/native-wheel clean-install jobs.
The published packages are those exact CI assets, not local rebuilds. Downloaded asset hashes
match both the staged files and GitHub's server digests. Receipts:
artifacts/acceptance-0.2.4-ci-39836635008/{acceptance-summary,published-readback}.json.

Independent v0.2.4 string oracles match all 7679 selected literal `https://` sites across
86,473,182 instructions in Taobao/WeChat/Douyin. Taobao fuzzy matching verifies 28,110 sites;
the exact Linux wheel additionally verifies 2163 selected string sites and all 2,914,002
persisted declared call sites. These are full multiset comparisons with unchanged input/runtime,
not count-only checks. The oracle receipts are increment024-29475d9-*.json and
increment024-ci-wheel-*.json under artifacts/release-renumber-20261022.

v0.2.5 was published, targeting 1b25267d2f123b03d722509f56425da347031818.
CI 39847579502 passes all 17 jobs, including 1096 tests and seven signing variants per
Linux/Windows Python 3.10-3.13 cell, zero failures/errors/skips. Both clean-distribution jobs
verify the same canonical sdist, matching packaged sources and installed native-wheel bytes.
Fresh source and exact Linux CI-wheel oracles each verify all 884,805 original classes and
all snapshot DEX bytes across Taobao/WeChat/Douyin. That wheel independently verifies all
2,914,002 Taobao call sites and 2163 selected string sites. Re-downloaded published assets
match local and GitHub SHA-256 digests. Receipts:
artifacts/acceptance-0.2.5-ci-39847579502/{acceptance-summary,published-readback}.json.

v0.2.6 is published, targeting a0a34d77f0f21cac27b69a69c85070a663605916.
CI 39858964129 passes all 17 jobs: each Linux/Windows Python 3.10-3.13 cell passes
1108 tests without failures, errors or skips and all seven signing variants. Both canonical
source/native-wheel clean-install jobs pass. Fresh source and exact Linux CI-wheel oracles
each verify all 884,805 original classes/owners and every snapshot DEX byte. Published asset
hashes match fresh downloads and GitHub server digests. Receipts:
artifacts/acceptance-0.2.6-ci-39858964129/{acceptance-summary,published-readback}.json.
This input-integrity increment does not establish a startup, total-memory or workflow win.
Older version labels identify their original scope and evidence, not approval of a later
candidate; receipts must not be retroactively relabeled.

The v0.2.6 implementation rechecks file identities after the final complete hash, including a freshly
reopened path. All identities use fstat rather than mixing Windows path-stat timestamps.
Both container preparation and archive reads reject late content changes and replacement;
all original full hashes, DEX checksums, duplicate checks and snapshot isolation remain.
Failed-before receipts, final regression results and the non-adopted parallel-hash experiment
are retained under artifacts/release-renumber-20261022/increment026-*.
The experiment's three-round preparation timings are mixed and do not establish a speedup.
Its runtime differs from the released serial-hash fix and does not describe that runtime.

v0.2.7 is published and latest, targeting f7efd9a0f907280c31993b95535ec85ee5bf4494.
CI 39866704262 passes all 25 jobs. All eight Linux/Windows Python 3.10-3.13 source
cells pass 1132 tests without failures/errors/skips and seven signing variants each.
All eight distribution cells pass the full suite for both the canonical sdist and exact
native wheel. Fresh source and CI-wheel ownership receipts each verify all 884,805 owners
and snapshot DEX bytes; source fuzzy oracles verify all 108,151 selected sites across
86,473,182 instructions. The wheel additionally verifies all 2,914,002 Taobao call sites,
2163 selected string sites and nine bounded graph cases. Published assets match fresh
downloads and GitHub digests. Receipts:
artifacts/acceptance-0.2.7-ci-39866704262/{acceptance-summary,published-readback}.json.

The v0.2.7 query-memory implementation uses one read-only mapping and pinned native buffer per
stored DEX; compressed members and builds without that capability retain owned bytes.
The complete CRC, ZIP local-name/overlap checks and checked cursor remain mandatory.
Python 3.10 uses a native cp310 wheel; Python 3.11+ uses cp311-abi3 because the public
[buffer API entered the Stable ABI in 3.11](https://docs.python.org/3/c-api/buffer.html).
The package CI matrix now tests both wheel tiers
against the same canonical sdist on every supported interpreter and platform. Full-result diagnostics and their mixed
timing outcomes are recorded in GOAL_02X.md; no overall speed or total-memory win is claimed.

The v0.2.8 candidate dictionary-encodes prepared DEX ownership; it does not change the DEX
decoder, native buffer path or snapshot format. Five alternating preparation-only rounds
against v0.2.7 verify identical complete metadata, ordered class/owner hashes and private
snapshot hashes for each original APK. Owner-file sizes (before / after, bytes) are
5,955,584 / 4,673,536 (Taobao), 11,255,808 / 8,294,400 (WeChat) and
27,541,504 / 19,992,576 (Douyin). Preparation medians are 1.3484 / 1.1736,
2.2570 / 2.1293 and 5.0610 / 5.0386 seconds. Total retained files decrease only
about 1-2 percent; raw DEX snapshots remain. Sampled process RSS does not establish a
consistent reduction. These are direct preparation diagnostics, not process-start-to-first
MCP or competitor evidence. Tiny/empty directories incur an extra fixed SQLite page.
Receipt: artifacts/release-renumber-20261022/increment028-owners-before-after.json.
Fresh full-source, real-MCP, independent ownership, Windows and exact-package acceptance
are required before publishing this candidate. Overall performance/workflow closure stays open.
The first candidate CI (39899889877) is not accepted: its Windows 3.10 distribution job
uses Python 3.10.11 and fails because tarfile lacks the newer extraction-filter argument.
The acceptance extractor now preflights paths/types/duplicates and copies regular files
into an empty temporary directory without depending on that API. Fourteen new regressions
include a legacy-API simulation and rejected traversal/link/special-file inputs. The original
failure log and red/green regression receipts remain under increment028-*; all final commit
and package gates must be refreshed rather than relabeling that failed candidate.

The v0.2.5 directory-only five-round before/after diagnostic uses the same Python/runtime/input,
four inherited CPUs and alternating subprocesses. Every inventory name and retained ZipInfo
slot matches stdlib. CPU medians (v0.2.4 / new reader) are 0.08159 / 0.04712 seconds on Taobao,
0.26339 / 0.13073 on WeChat and 0.87671 / 0.56246 on Douyin. Peak directory-process RSS changes
are small; immutable snapshot/owner bytes are unchanged. A full preparation diagnostic checks
complete metadata, all owner rows and field-query pages against v0.2.4, but wall-clock results
are mixed: the Douyin median is slower. No universal startup or total-memory improvement is
claimed. Both receipts are increment025-{directory,preparation}-before-after.json under
artifacts/release-renumber-20261022. Their direct-worker timings are not real MCP acceptance.

The selected increment adds literal string-search-to-use-site handoff, a checked 32-bit jumbo
operand path and native ASCII pool matching with strict Unicode fallback. A profile of the
first correct implementation attributed most query cost to Python decoding of every pool
entry. The common ASCII matcher now uses linear-time substring matching; even nonmatching
ASCII entries retain length validation and non-ASCII entries retain strict modified UTF-8
decoding. The same matcher also serves type filters, so their accuracy must be revalidated.

Alternating three-round real-stdio string trials use the pinned unmodified installed competitor,
the same interpreter/input and actual inherited CPU affinity. Cold-batch / process-start-to-first
medians in seconds (ours versus competitor):

| APK | CPUs | Cold string query | Process start to first result |
| --- | --- | --- | --- |
| Taobao 10.62.0 | 4 | 0.6325 / 1.8091 | 3.2130 / 3.3581 |
| WeChat 8.0.74 | 2 | 0.6809 / 3.6947 | 4.0617 / 5.1220 |
| Douyin 39.1.0 | 4 | 1.9230 / 6.6112 | 8.3953 / 8.8902 |

Receipts: artifacts/release-renumber-20261022/increment024-taobao-affinity4-ascii-pool.json,
increment024-wechat-affinity2-ascii-pool-512mib-8gib.json and
increment024-douyin-affinity4-ascii-pool-512mib-8gib.json. All trials and before/after identities
pass. Taobao also retains the slower pre-optimization receipt. Two failed WeChat configurations
remain explicit: 128 MiB was below the input's expanded DEX size; 512 MiB with a 4-GiB session
ceiling could not accommodate the existing conservative preparation reservation. Successful
large-input runs explicitly allow 512-MiB expansion and an 8-GiB common external temporary-file
ceiling. These are configuration changes, not weakened product bounds. OS caches are retained
and other desktop processes may introduce noise. Within-product cold/warm structured equality
is checked; cross-product grouped totals do not prove site equality. Independent full-site
oracles and final cross-platform/package gates were subsequently completed for v0.2.4 above.
The snapshot/tmpfs, other workflows and universal startup claims remain outside these wins.

Historical v0.2.3 pre-freeze evidence: the Linux matrix passed 989 tests on each of
Python 3.10-3.13, with zero
failures/errors/skips and unchanged runtime hashes. Its supported-upgrade environments use
Pydantic 2.14.1; all 23 schema-cache/fallback tests also pass on locked Pydantic 2.13.5. Ten
new distribution-identity regressions additionally reject source/data, version and native
accelerator drift. These were intermediate results, superseded by the accepted 1019-test
CI run above; they do not approve a later increment.

The first full CI attempt (39820634142) failed and was not released. It exposed two actual
compatibility defects absent from the older local interpreters. Python 3.13 dedents compiled
docstrings, unlike 3.10-3.12: input-cache records now canonicalize descriptions for generation
checks, while public SDK tools still receive each live function's exact original docstring.
Latest zipfile backports can keep bit 11 in a live ZipInfo while clearing it in an ASCII
filename's local header. The snapshot reader accepts only that ASCII-equivalent encoding
difference and verifies the exact local filename bytes; encryption, descriptor, compression
and non-ASCII flag mismatches still fail. CRC, DEX integrity and original input hashes remain
mandatory. Nine new regressions bring the final suite to 1008 tests per matrix cell. Failed
logs/XML are preserved separately; all final CI/package/accuracy receipts must be refreshed.

Release policy: the authorized withdrawal is complete. New main merges, release tags and
assets must wait for that increment's frozen Linux/Windows, installed sdist/wheel, signing,
stability and accuracy gates. An incremental release does not close remaining overall deficits.

Core references, discovery, structure and streaming indexes now use checked native DEX
boundaries, with an optional CPython stable-ABI C accelerator and an independent Python
fallback. Neither needs JADX or Java. ASC remains the exact-method Smali engine; Java
decompilation is explicit opt-in only. DEX 041 normalization uses separately pinned
standalone dexlib2 3.0.9, not a JADX distribution. Installation does not download a backend.

`search_refs` adds a one-pass union with literal owner/name filters, omitted member names,
exact prototype/type filtering, read/write selection and global pagination. The graph index
can build call relations only. Immutable session readers can run concurrently; completed
pages retain bounded host caching without keeping whole APK objects or workers resident.

Startup still performs original integrity and duplicate-class checks before reporting ready.
Actual MCP progress reports snapshot/class-directory completion; heavy indexes remain lazy.
Do not compare this validated-ready contract to a competitor's path-registration time as if
both performed the same work. Still report both measured end-to-end times without adjustment.

Preparation now streams central-directory records instead of materializing a second complete
directory byte buffer and retaining a ZipInfo for every resource. All names still participate
in shared unsafe-name/NUL/duplicate/special-file validation, inventory limits, nested provenance
collision checks and next-local-header bounds. Only DEX/class/JAR/APK metadata is retained.
Resource browsing keeps ordinary full ZipFile inventories; it never sees a partial inventory
disguised as complete. Original before/after archive hashing, selected-entry ZIP CRC and strict
DEX checksum/signature validation remain unchanged. No new dependency or Java backend is added.

The custom directory reader is isolated in preparation_zip.py and keeps stdlib member opening,
decompression, local-name matching and CRC errors. Its private stdlib directory hooks require
explicit compatibility tests: ZIP64 security-fix backports differ even within Python minor
versions. Tests compare every available ZipInfo slot and member bytes with ordinary ZipFile,
including prefixes, comments, descriptors, Unicode, malformed extras and omitted-resource
safety/overlap/inventory checks. The 39-case reader suite passes separately on Linux Python
3.10-3.13; 139 preparation/container/directory/real-transport cases pass without skips. These
are development receipts, not final Windows or distribution acceptance.

The host registers precompiled output schemas through the public MCP SDK 2.2 Tool/FuncMetadata
interfaces. The package includes `output_schemas.json`, bound to contract source, exact Pydantic
version and schema digest. Missing/stale assets regenerate current schemas; strict SDK output
validation remains enabled and lazy. Check the generated asset with
`uv run python scripts/compile_output_schemas.py --check` (regenerate without `--check` after
contract changes). Installed distribution tests compare every schema to the current TypeAdapter.
Input schemas are also packaged in `input_schemas.json`, bound to server/registration sources,
exact SDK/Pydantic versions and a content digest. On a cache hit, public SDK Tool/FuncMetadata
objects advertise the unchanged schema; their input-validation delegate constructs the original
SDK model on first use and retains its JSON-string parsing, defaults, validation and Context
injection. Unknown functions and stale/malformed caches use ordinary SDK registration instead.
`uv run python scripts/compile_input_schemas.py --check` independently rebuilds all 18 original
SDK registrations and compares them. Both compiler checks run on every CI Python/OS matrix cell.
Native workers share host path/paging checks without eagerly importing the host configuration,
runner or CLI. CLI-specific infrastructure loads only for explicitly selected CLI operations;
the same external bootstrap, cancellation, process-tree and memory ceilings still supervise it.

Reproduce same-interpreter, same-input, alternating fresh-stdio trials with the unmodified
competitor at `848c711f1d80a1c2577283f1fa5f475ff734aa40`:

```sh
uv run --with ./artifacts/aimard-asc-mcp python scripts/benchmark_competitor_runtime.py INPUT.apk \
  --rounds 3 --workers 2 --graph-depth 3 --output matched-runtime.json
```

The harness preflights the actual installed competitor Python source tree against the pinned,
clean checkout before starting trials. Missing packages or stale/different installed code fail
early. Reports include interpreter path, package origin and every competitor Python-source hash;
the same match is required again after all trials. A source SHA alone is not evidence that the
matching installed package was executed. The 39-case harness/wrapper selection covers package
identity, complete structured cold/warm equality, timing boundaries, sampled storage enforcement
and inherited CPU-budget enforcement: cpu-budget-monitor-zero-skips.xml.

The pinned competitor passes its outer pool's worker_count into an inner per-query process
pool. Matching worker settings is therefore not an aggregate CPU cap. Current reports add
cpu_budget_version=1 and an explicit logical-CPU affinity set of size workers, inherited from
the same Python/psutil wrapper before product imports. Wrapper time/RSS is included for both;
only the owned server tree is modified, never the benchmark parent or unrelated processes.
The monitor samples each descendant's nonempty subset mask after transport initialization.
An escaped/unreadable mask stops that trial's processes and fails it; an already-exited process
does not count as a successful sample. Every passing real trial requires actual samples.
Unsupported platforms or requests exceeding available affinity fail rather than silently
weakening the budget. Historical reports without this version match settings, not a hard
aggregate logical-CPU limit. Do not compare their numbers as a controlled optimization ratio.

The report records full runtime hashes, real progress, cold/warm calls, concurrent batches,
aggregate descendant RSS, output and timeout failures. Both implementations share external
180-second/4-GiB limits; OS caches remain intact. A competitor timeout is not a completed
graph timing or evidence of our graph completeness. Verify every emitted graph site with
the independent decoder and complete method/field rows and diagnostics against the frozen
JVM oracle (`benchmark_reference_scan.py --native`). Pilot results are not release authority.

Timing version 2 records decoded-response arrival directly, including the complete cold
batch's first-result timestamp, and saves the potentially multi-megabyte report only after
all measured calls finish. Earlier report writers ran inside call-finalization paths; their
per-call seconds exclude that I/O, but ready/batch and derived end-to-end metrics can include
it. Keep those original receipts intact and label their timing limitation instead of silently
rewriting them or mixing the two methods. New receipts include timing_version and harness
SHA-256. The expanded nine-case fake-transport regression checks that report persistence happens
only after close, ready/first-result metrics stop at the correct received responses, regular-file
accounting excludes symlinks, and a sampled temporary-byte cap fails both implementations.
Temporary-file logical/allocated bytes are sampled in a background thread every 0.2 seconds,
separately from RSS; both implementations share the same external temporary-byte cap. Allocated
bytes use st_blocks if available (otherwise null). Peaks are sampled lower bounds, and missing
or failed storage measurements cannot pass a trial. These are command-flow unit regressions,
not independent HTTP performance measurements.

Preparation overlaps ownership insertion with the next DEX copy, but scans only closed/flushed
members and releases every mapping before the enclosing ZIP grows. SQLite stays on one owner
thread, at most one DEX's names remain live, and the pending database only becomes owners.sqlite
after all original-input validation succeeds. Error/metadata/late-input/hash cases must leave no
ready metadata and no background writer preventing cleanup. Raw-file, archive, 041 normalization
and pure Python fallback semantics remain covered. The 257-case targeted receipt,
pipelined-directory-and-path-zero-skips.xml, includes selected real stdio/HTTP investigation,
fuzzy references and bounded graphs, but deliberately deselects 52 other integration cases.

The newer compact-directory-targeted-zero-skips.xml passes 281 cases with the same 52-case
deselection. It includes real owner-writer timeout/cancellation, cleanup/recovery and compact
key ordering. Linux source checks on Python 3.10-3.13 each pass 168 cases with zero skips
(compact-directory-py3.{10,11,12,13}.xml). These receipts predate five separately passing
installed-package identity harness cases and are not fresh native-wheel or Windows evidence.
Class-directory format 1 uses internal CESU-8 keys with exact UTF-16 ordering; format 0 is
read-only compatible, and unknown formats are rejected. The ownership verifier independently
encodes original class names one UTF-16 code unit at a time rather than reusing product codecs.

After shortening validated root-inventory lifetime, the current selection passes 288 cases
with zero skips and the same 52 deselections (released-inventory-targeted-zero-skips.xml).
Linux source checks on Python 3.10-3.13 each pass 214 cases without skips, including containers
and all 20 harness cases (released-inventory-py3.{10,11,12,13}.xml). Three fresh full original-APK
class/ownership/snapshot verifiers also pass (released-inventory-{douyin,wechat,taobao}-full-ownership.json).
These are targeted development receipts, not proof of the final complete release matrix.

The checked ASCII directory selection additionally passes 377 native/graph/structure/index
cases and 320 preparation/container/benchmark/real-transport cases (zero skips; the latter
deliberately deselects 52 other integration cases). Receipts:
checked-directory-native-zero-skips.xml and checked-directory-targeted-zero-skips.xml.
Three full original-input owner/snapshot checks pass after that change:
checked-directory-{douyin,wechat,taobao}-full-ownership.json. Strict Unicode/duplicate handling,
CRC, legacy accelerator and pure Python fallback remain required, not performance shortcuts.

The following duplicate-stamp selector revision passes 397 native/graph/structure/index cases
without skips (duplicate-stamps-native-zero-skips.xml), including twenty additional member-ID/
duplicate/class-local-generation regressions. Its per-call table is at most 524,292 bytes and
must be freed on every exit; there is no persistent host state. Three fresh alternating rounds
against the frozen JVM oracle match every method/field row and diagnostic, 24,461/332 sites and
12,495,817 decoded instructions, with unchanged input/runtime/oracle sources:
duplicate-stamps-full-reference-parity.json. The real-MCP four-CPU field receipt still trails
the competitor's complete first result by 0.6832 seconds at the median. See
NATIVE_QUERY_VALIDATION.md for separate stage, memory and CPU-allocation details. No feature
freeze, Windows approval or final source/wheel package acceptance follows from these checks.

After the duplicate-stamp revision, all three full owner/snapshot oracles pass again with
unchanged source/input and identical class-owner digests:
duplicate-stamps-{douyin,wechat,taobao}-full-ownership.json. Python 3.10-3.13 each pass
331 Linux source cases with zero skips (duplicate-stamps-py3.{10,11,12,13}.xml). The
real stdio/HTTP investigation/fuzzy/bounded-graph selection, with preparation/container and
benchmark regressions, passes 320, zero skips and 52 deliberate integration deselections
(duplicate-stamps-targeted-zero-skips.xml). Existing interpreters load the rebuilt shared
stable-ABI source extension; these are not new wheel/sdist installations or Windows results.

The incoming graph-filter revision additionally passes 374 native/graph/structure and real
acceptance-script cases with zero skips (frontier-filter-native-transport-zero-skips.xml).
The graph script now uses artifact preparation, frontier results, full warm-response equality
and Java-disabled stdio; it no longer requires obsolete implicit-full-index fields. A larger
expansion budget also scales its worst-case session reservation. Its independent decoder
checks canonical DEX-to-original-entry mapping, exact emitted instruction operands/offsets/
opcodes and polymorphic prototypes. A failed recheck clears any earlier independent pass;
transport success and independent-site success are separate fields. Reproduce with:

```sh
uv run python scripts/benchmark_call_graph.py INPUT.apk --expanded-mib 512 --output graph.json
uv run --with androguard python scripts/benchmark_call_graph.py INPUT.apk \
  --output graph.json --verify-sites
```

The input, runtime and verifier must remain unchanged between these commands. The standalone
pilot is not a matched competitor timing. The separate matched product-revision receipt has
mixed per-round outcomes despite a lower cold median; do not call it a robust startup win.
See NATIVE_QUERY_VALIDATION.md for exact values and the remaining release requirements.

Run the full original-input ownership/snapshot oracle separately from timing trials:

```sh
uv run python scripts/verify_preparation_directory.py INPUT.apk --expanded-mib 512 \
  --output ownership-oracle.json
```

This compares every original DEX class and owner using accelerator=False, all snapshot DEX bytes
by SHA-256, counts/provenance and the entire common metadata envelope. Fixture corruption tests
must fail on a missing class, wrong owner or damaged snapshot. The verifier keeps a full oracle
dictionary only on the acceptance side; it is not a production memory policy or performance run.
All three large original APKs pass on the current candidate: 551,538/233,555/99,712 classes for
Douyin/WeChat/Taobao, with stable input/runtime hashes. This does not replace full call-site and
graph completeness oracles or final cross-platform installation gates.

Do not omit RAM-backed storage from memory conclusions. On this host, findmnt identifies /tmp
as tmpfs; the current Douyin receipt retains about 500 MB of immutable snapshot/directory files.
Warm host RSS around 79 MB is therefore not a 79-MB total memory footprint or a total-memory
win over the competitor. Record filesystem placement and separate file/RSS measurements; do not
add unrelated phase peaks as an exact simultaneous total. Startup field latency, startup RSS
and retained RAM-backed storage remain open candidate gaps, not accepted release tradeoffs.

The large fuzzy union also has a complete independent instruction-decoder check, rather
than only checking the first page or trusting another implementation's byte candidates:

```sh
uv run --with ./artifacts/aimard-asc-mcp python scripts/verify_fuzzy_references.py INPUT.apk \
  --output fuzzy-oracle.json
```

It compares every matching call site and matched target, plus the full instruction count,
against Androguard method-ID pools and sequential instruction decoding. It does not turn
static declared operands into resolved virtual dispatch, reflection or JNI targets.

Frozen workload results, startup/end-to-end caveats and graph failure semantics are
recorded in [NATIVE_QUERY_VALIDATION.md](NATIVE_QUERY_VALIDATION.md). Verify the full
persisted call-index multiset separately from bounded graph responses:

```sh
uv run --with ./artifacts/aimard-asc-mcp python scripts/verify_call_index.py INPUT.apk \
  --output call-index-oracle.json
```

The 0.2.3 candidate can explore bounded call-graph frontiers without first building a
whole-APK index. Full instruction validation remains mandatory. Up to 32 BFS nodes share
a scan; dense batches shrink before the original disk-bounded index fallback is used.
An existing valid session index still takes precedence; explicitly configuring the durable
xref cache preserves the original calls-only build/restore path. Frontier responses identify
`backend=native-dex-frontier` and omit `index`; `query_cache.hit` describes exact-page reuse,
not creation of an index. Compare all graph fields, ordered nodes/edges, diagnostics and
truncation against a freshly built full call index:

```sh
uv run python scripts/verify_frontier_graph.py INPUT.apk --root 'Lexample/Main;->run()V' \
  --depths 1 3 5 --output frontier-parity.json
```

This direct-worker comparison is accuracy evidence only. Real stdio/HTTP and matched
fresh-process latency, preparation, RSS and disk/tmpfs receipts are separate release gates.

## v0.4.1 cold-query gate, 2026-10-22

The scanner optimization preserves fresh supervised workers and the existing 512-MiB JVM
heap bound. New differential checks compare instruction opcode, code-unit offset, size,
member operand and polymorphic second operand against the pinned decoder. They also compare
every cached method/field descriptor with the public reference pools. Regressions cover
packed/sparse switches, wide instructions, array payloads, unknown opcodes, truncated headers,
oversized/overflowing lengths, prefix-name ordering and pagination. The Java oracle is included
in the source package, including a malformed unreferenced-prototype fail-closed regression,
and exercised against installed wheel code during clean-distribution acceptance.

Large-APK complete-result parity uses the frozen v0.4.0 source and the unchanged 12-DEX
Taobao APK. All 24,461 method sites and 332 field sites, not just the first page, must match
with all 12,495,817 instruction counters and resolution diagnostics. Reproduce with:

```sh
uv run python scripts/benchmark_reference_scan.py INPUT.apk \
  --baseline-source BASELINE/MethodBridge.java --java JAVA \
  --jadx-home JADX_HOME --rounds 3 --output full-parity.json
```

Performance receipts are development evidence, not permission to release. The frozen candidate
must pass the complete Linux suite, the native Windows/Linux Python 3.10-3.13 matrix, real
stdio/HTTP tests, clean sdist/wheel acceptance, independent signing and both stability jobs.
Candidate commits on the acceptance branch are allowed; main/tag/release must wait for every
job to pass. Publish only the exact wheel/sdist bytes from that successful CI run. The release
notes must identify the tested commit, successful run and artifact SHA-256 values.

The preceding v0.4.0 release was approved by
CI 39667389148
at `319ef0ca900188a19bf30b6b8d0e42a29e03a43f`: all 16 jobs passed, including 426 tests
with zero failures/errors/skips in each of the eight platform/Python suites. That is historical
evidence only and is not reused for this candidate. The sections below retain their original
development context.

## v0.4.0 feature-frozen gate, 2026-10-22

The competitor's main commit was rechecked as `848c711f1d80a1c2577283f1fa5f475ff734aa40`.
The AST audit reports 25 tools, two resource templates, three prompts and 87 parameters,
with zero inventory omissions. [The source map](COMPETITOR_API_AUDIT.md) separately records
behavioral tests and intentional interface differences; an inventory check alone is not parity.
The final focused structural/container/real-transport regression passed 43 tests. The independent
signing oracle passed seven variants with the original APK unchanged. Local 20-second/two-worker
stability completed 190 operations with no errors or live children, unchanged five handles and
1,314,816 bytes host RSS growth. Thirteen DEX/index lifecycle cycles ended with no child,
session, storage, reaper or handle growth (host RSS growth 1,388,544 bytes).

These development results do not approve a release. The feature-frozen full Linux suite,
native Windows/Linux Python 3.10-3.13 matrix, real stdio/HTTP, both clean sdist/wheel installs,
independent signing and both stability jobs must all pass on the candidate commit. Only then
may main and the v0.4.0 release advance. The release notes must link the exact successful CI run,
tested commit and published artifact hashes. Older receipts below apply only to their named
versions/commits and must not be reused as this candidate's acceptance.

## Index/Rust candidate, 2026-10-21

Local Linux/Python 3.13 regression: **248 passed, zero skips**, 345.29 seconds,
with Python ASC 0.1.2.post3, JADX 1.5.5/JDK 17 and the pinned native Rust binary.
An additional real stdio/HTTP index/guidance rerun passed both transport cases.
Thirteen concurrent session lifecycle cycles, including index construction/reuse,
ended with zero live children, zero remaining storage/sessions, no reaper thread,
zero handle growth and 1,310,720 bytes host RSS growth.
These numbers describe the prior index/Rust baseline, not the later discovery/cache candidate.
The discovery/cache regression initially returned 257 passed / 2 failures because old transport
assertions compared cache-hit metadata literally. Both transport reruns passed after asserting
identical evidence separately from the expected cache-hit transition. A new independently
assembled boundary/payload reference regression also passed. Complete candidate package and
Windows gates are tracked separately; these narrow checks do not replace them.

### Clean-package regression at `88de70b`

On 2026-10-21, `scripts/verify_dist.py` extracted the built sdist into a new temporary
project, installed its locked dependencies, then replaced the editable package with the
built wheel and verified that imports came from `site-packages`:

| Installation | Result | Duration |
| --- | --- | --- |
| Clean sdist | 260 passed, zero skips | 440.67 s |
| Wheel replacing sdist installation | 260 passed, zero skips | 377.11 s |

Both runs supplied the public Android and R8/Kotlin fixtures, their mapping, JDK 17,
JADX 1.5.5 and the pinned optional Rust binary. The package-content assertions and
installed CLI `--help` also passed. These are Linux/Python 3.13 results, separate
from the native Windows/Linux CI run.

Downloaded JUnit artifacts from that exact commit establish **260 passed, zero
failures/errors/skips** in each of the eight Windows/Linux Python 3.10-3.13 jobs.
Linux suite durations were 265.14-284.76 seconds; Windows durations were
284.36-412.77 seconds. Counts were read from the XML, not inferred from job status.
The complete run finished successfully, including both native Rust builds, both
stability jobs and both clean-distribution jobs. This is the `88de70b` baseline,
not evidence for subsequent durable-cache changes.

### Durable-cache completion audit

The previous index persisted only within its session. The new opt-in durable store
closes the cross-session/restart requirement without retaining inputs by default.
Targeted acceptance passed **12 tests** on Linux, including real stdio/HTTP server
restarts with an intentionally unavailable Java executable during reuse, identical
field rows, an entirely new service instance, corrupt/oversized manifests, checksum
failure, TTL/quota eviction, separate-process writers and lock recovery after a killed
writer. The existing real index-JVM cancellation tests still passed. The subsequent
complete local Linux/Python 3.13 run passed **270 tests, zero skips**, in 444.04 seconds
with all public fixtures and both optional backends. Local JUnit evidence is
`artifacts/validation/persistence-tests.xml`. The native Windows/Linux and clean-package
gate for implementation commit `9712467` is
CI 39622441029;
it exposed a Windows/Python 3.11 concurrent-lock initialization failure. Two
first-time writers could observe an empty lock file, then one attempted a buffered
initialization write after another had locked that byte. The fix removes lock-file
writes entirely: Windows `_locking` supports byte ranges beyond EOF, as documented
by [Microsoft](https://learn.microsoft.com/en-us/cpp/c-runtime-library/reference/locking).
A regression asserts the lock remains empty across repeated acquisition, alongside
the existing separate-process publication and killed-writer tests. The corrected
suite contains 271 tests. The corrected implementation at `625aa32` passed
CI 39624408098,
including all eight Windows/Linux Python 3.10-3.13 suites: downloaded JUnit XML
records 271 tests and zero failures/errors/skips in each. Both native Rust builds,
both stability jobs and both clean-distribution jobs also passed. These results
belong to that commit, not subsequent performance changes.

The same 12-DEX Taobao APK was then tested through two separate real stdio MCP server
lifetimes. The first server built and retained the complete 2,349,907,968-byte index in
**471.5827 seconds**. After closing the session and exiting that server, the second server
opened a fresh immutable session in **12.0965 seconds**, restored/verified the saved index
and returned all **332 field-reference rows in 3.3324 seconds**. Every row and the complete
count matched the pre-index streamed result. Java was intentionally unavailable in the
second server, proving reuse rather than rebuilding. The original APK SHA-256 was unchanged.
Reopening plus restore/query therefore cost about **15.43 seconds**, not 3.33 seconds total.

This run explicitly used a 4 GiB per-session index quota, 6 GiB durable-cache quota and
900-second worker timeout. Defaults do not fit this index. First-build cost remains
substantial and is not a competitor cold-query speedup. The durable store retains derived
identifiers/relationships until eviction; it is opt-in and does not retain the original APK.
Reproduce with `scripts/benchmark_persistence.py <apk> --cache-dir <private-directory>
--output <report.json>`. Local result: `artifacts/reverse-acceptance/taobao-persistent-index.json`.

| Goal requirement | Implementation and independent acceptance evidence |
| --- | --- |
| Reusable persistent reverse index | Atomic SQLite session index plus opt-in content/backend-bound durable copies; full restart with Java unavailable on both transports and the large APK above; corruption, quota, killed-writer and multi-process tests in `test_durable_index.py`. |
| Type/annotation/declaration relationships | `IndexBridge.java` and `test_index_parity_and_type_oracle`: independently authored nested annotations, declaration types, arrays, superclass/interface relationships and instruction offsets. |
| Representative large-APK performance | Taobao all-DEX full index and cold/warm queries; Taobao and Douyin Python/Rust backend stdio checks, retained hashes, measured limits and explicit coverage caveats below. |
| Optional Rust integration and source verification | Pinned public CLI adapter, native process supervision, explicit backend selection; source/revision and unsupported/error coverage documented in `RUST_BACKEND.md`; Linux/Windows native builds and transport tests in CI. |
| Runtime-debugging boundary | `RUST_BACKEND.md` separates static operands from reflection/JNI/loaded DEX and debugger control; dynamic integration is not presented as implemented. |
| Local and Windows/Linux gates | Full local regression plus strict fixture/no-skips, eight OS/Python combinations, clean sdist/wheel, stability and Rust jobs; use the exact commit's CI conclusion. |
| Candidate delivery only | This test did not cover a merge, tag or release. |

### Large-sample index and backend evidence

Real stdio MCP, all 12 top-level DEX files from local Taobao 10.62.0, 99,712 classes:
schema 3 published **2,349,907,968 bytes** (2.19 GiB) under the unchanged 4 GiB test quota.
It indexed 1,409,112 field, 2,914,002 method and 13,879,251 type relationships, with
1,085,761 definitions. Build time was 460.0459 seconds and sampled descendant RSS
peaked at 664,887,296 bytes. The first two storage designs exceeded 4 GiB and failed
without publishing partial indexes; their local reports are retained rather than hidden.

| Exact query | Streamed seconds | Indexed seconds, three repeats | Matching rows |
| --- | --- | --- | --- |
| `String.equals(Object)` | 9.8224 | 0.6328 / 0.5660 / 0.6814 | 24,461 |
| `Build.MODEL` | 7.3267 | 0.4092 / 0.4040 / 0.3976 | 332 |
| `Activity` type relationships | not measured | 0.8618 / 0.7445 / 0.5558 | 24,910 |

For the method/field pair, complete counts, diagnostics and the first 100 rows
matched the independent streamed implementation on every repeat. This is not
exhaustive equality of all rows or all queries. The APK hash was unchanged and
the session was closed. The default 256 MiB index quota and 180-second timeout
are insufficient for this sample; the benchmark explicitly uses 4 GiB and 900
seconds, with a 6 GiB session budget. Index cost is substantial: do not auto-build
for a single exact-reference lookup. Member discovery now uses a declaration-only
path without building the full index.

### Interactive discovery and exact-page reuse

On the same Taobao APK, real stdio MCP with no full index:

| Query | First seconds | Repeated seconds | Matches |
| --- | --- | --- | --- |
| Method descriptor contains `->equals(` | 4.0018 | 0.6646 / 0.3350 / 0.3183 | 1,372 |
| String pool contains `https://` | 2.5270 | 0.4198 / 0.3318 / 0.3156 | 1,723 |
| Exact `String.equals(Object)` references | 8.6978 | 0.3165 / 0.2533 / 0.3211 | 24,461 |
| Exact `Build.MODEL` references | 9.3805 | 0.3272 / 0.3975 / 0.3231 | 332 |

The separate immutable session-open cost was **12.8858 seconds**, so opening and
the first member query together cost about 16.89 seconds. The declaration-only
query peaked at 635,822,080 bytes descendant RSS; the first exact method query
peaked at 749,490,176 bytes. Identical pages, counts and diagnostics matched on
all three cache repeats (excluding cache metadata). Different pages may rescan.
Input SHA-256 was unchanged; the session closed successfully. These are single-host
measurements, not controlled speed rankings. The harness still explicitly sets
4 GiB / 900 seconds, although these queries do not build an index and the page
cache itself is capped at 4 MiB. Reproduce using `scripts/benchmark_backends.py
<apk> --interactive`; raw report: `artifacts/reverse-acceptance/taobao-interactive-benchmark.json`.

### Snapshot and exact-reference latency follow-up, 2026-10-22

The next candidate stores temporary immutable DEX snapshots without ZIP compression.
Header/table bounds, SHA-1/Adler-32/SHA-256 checks, input-change detection, public-CLI
class counts and duplicate-class rejection remain in place. This trades disk space for
preparation time: this sample has 112,915,728 uncompressed DEX bytes versus 43,386,976
compressed DEX bytes in the original APK. Existing session reservations already budget
twice the uncompressed input bytes; neither originals nor reservation limits change.

Exact incoming-reference scans now memoize descriptor comparisons by decoded member ID,
within one DEX and one method/field query. The bounded memo is 64 KiB per currently
scanned DEX. Repeated IDs avoid constructing reference objects and descriptors. Instruction
iteration, unknown/optimized-opcode rejection, code-unit offsets, dynamic diagnostics,
complete counts and paging remain unchanged; this is not a raw-byte pattern scan.

Fresh-server stdio MCP runs on the same Taobao sample, with no full index:

| Operation | Before | Stored snapshots only | Final candidate |
| --- | --- | --- | --- |
| Immutable session preparation | 13.2285 s | 0.8335 s | 0.8306 s |
| Exact `String.equals(Object)` references | 8.1295 s | 7.5193 s | 6.8328 s |
| Exact `Build.MODEL` references | 6.9239 s | 6.9822 s | 5.3987 s |

All runs returned the same 24,461 method and 332 field instruction rows by count, and
identical first-100-row SHA-256 values. All exact scans decoded 606,974 methods and
12,495,817 instructions with zero scan errors. Final identical-page repeats took
0.2466-0.3981 seconds. Original APK hashes were unchanged and all sessions closed.
The benchmark now records page hashes and decoder counters in its JSON report.
These are host-specific measurements, not a universal speed ranking or a CPU/RAM claim.

A separate engine-only comparison alternated fresh JVMs running pre-change `625aa32`
and candidate sources against the same original APK, three trials each. Method median
wall time was 8.7104 -> 7.5403 seconds; field median was 6.4034 -> 5.8103 seconds.
All 24,461 method rows, 332 field rows and every diagnostic matched on every trial.
The field rows also matched the previously saved independent Androguard decoder oracle,
bound to the unchanged APK SHA-256; this was reuse of that oracle, not a new oracle run.
Earlier trial reports, including a slower single candidate field run, are retained.

Regression fixtures deliberately reuse member ID zero for different methods and fields
in separate DEX files, exercise repeated invoke/static-range/read/write instructions,
and check exact results through stdio and HTTP. The stored-copy test checks exact bytes
and hashes in both the immutable bundle and the public-CLI per-DEX temporary archive.
Complete local/native/package gates must be read for the exact candidate commit, not
inferred from these narrower comparisons.

The performance implementation at `6e057e9` subsequently passed local strict acceptance
with **274 tests, zero skips** in 364.58 seconds. Clean sdist and installed-wheel runs
passed the same 274 tests in 385.44 and 392.32 seconds. The
complete Windows/Linux CI run
passed all 16 jobs. Downloaded JUnit XML confirms 274 tests and zero failures/errors/skips
in each of the eight Python 3.10-3.13 OS combinations. Both native Rust builds, stability
jobs and clean-distribution jobs passed. This is the performance baseline, not acceptance
of subsequent archive workflow additions.

Local evidence: `artifacts/reverse-acceptance/taobao-interactive-before-stored.json`,
`taobao-interactive-after-stored.json`, `taobao-interactive-optimized-final.json` and
`artifacts/validation/reference-memo-parity.json`. Private APKs and reports remain ignored.

The same real MCP adapter exercised both Python and Rust manifest/class/source/
string-reference operations on Taobao and Douyin 39.1.0 (53 DEX, 551,538 classes).
Class counts matched and original hashes were preserved. Rust reference coverage
remains explicitly unverified despite matching aggregate hit counts. These are
single-host exploratory timings, with other acceptance processes running; no
isolated competitor benchmark, universal speedup or full-source equivalence is claimed.

Local raw reports: `artifacts/reverse-acceptance/taobao-index-benchmark.json`,
`taobao-index-uncompacted-failure.json`, `taobao-index-schema2-failure.json` and
`aweme-rust-benchmark.json` in that directory. Private APKs and these local artifacts
are excluded from packages and Git. Reproduce with `scripts/benchmark_backends.py`.

## Reproduce

Candidate exact-method acceptance additionally needs the optional pinned backend:
`uv run python scripts/setup_jadx.py`, JDK 17 on PATH, and
`DROIDASC_MCP_JADX_HOME=/absolute/path/to/artifacts/jadx-1.5.5`.
CI verifies the upstream ZIP SHA-256 before extracting it. Use the newly built fixture (including
`MethodCases.java`) and the `complex` release fixture; set `ASC_TEST_EXPECT_FIXTURE=1`,
`ASC_TEST_APK`, `ASC_TEST_COMPLEX_APK` and `ASC_TEST_COMPLEX_MAPPING`, then run the full suite.
Strict fixture mode fails on skipped optional-backend tests as well as missing APK tests.
The optional Rust integration gates also need `uv run python scripts/setup_rust.py` and
`DROIDASC_MCP_RUST_ASC` pointing to its binary. CI builds the pinned native binary on
Linux and Windows and supplies it to the Python matrix and clean-distribution jobs.

Index gates cover full streaming-result equivalence, type declarations/instructions/nested
annotations, exact array identities, concurrent first-build serialization, stale backend
identity rejection, disk-quota failure without publication, and actual index-JVM cancellation
over stdio and HTTP with temporary-directory cleanup and successful recovery. Literal member
discovery checks overloads, same-name/different-type fields, arrays, case sensitivity, literal
wildcard characters, pagination and feeding discovered identities back into exact references.
The working index persists for the session lifetime. An explicitly configured durable
cache can retain a verified copy across restarts, within its separate budget/retention.
Large-corpus acceptance is a separate gate; small fixtures do not establish large-input
resource suitability.

New gates cover immutable sessions after source replacement/deletion, concurrent sample isolation,
warm/cold output equivalence, preparation capacity, TTL/close pinning, cancellation/failure cleanup
and normal server lifespan teardown. Exact-method transport gates check overload separation,
constructors, synthetic bridges, array signatures, native declarations, Unicode identifiers,
Java-to-Smali target preservation and actual descendant JVM cancellation/recovery. These are small
fixture checks; they do not establish equivalent Java correctness or speed on arbitrary obfuscation.

ASC post3 gates additionally reassemble native method Smali (debug info, native parameters and
catch labels) with the JVM disabled in the server configuration. Source-built Smali oracles verify
descriptor-exact cross-DEX references and instruction positions, undefined targets, polymorphic
call-site prototypes, pagination, single-shot/session equivalence and unknown-opcode rejection.
The independent Kotlin/R8 fixture proves obfuscated overload identity and continuation-to-workflow
references, with R8 mappings kept on the test side. Both MCP transports run these checks.
Field-reference gates use independently authored Smali positions for static, instance-wide and
object-array accesses, same-name/different-type fields, external and unused fields. They verify
read/write filtering before pagination, history independence, one-shot/session equivalence, input
hash preservation, invalid identities and fail-closed scanning even after matching earlier accesses.
Clean sdist/wheel verification requires `--complex-apk` and `--complex-mapping` alongside
`--fixture-apk`. Its per-command budget is 600 seconds to accommodate the additional JVM queries;
worker deadlines, cleanup latency assertions and the no-skips gate are unchanged.

Upstream inspection: [ASC dev-0.1.2-post3](https://github.com/MG1937/ASC/releases/tag/dev-0.1.2-post3),
tag commit `9216fe234e1fc80f3148ca42e361e67e3174d0e2`. The public CLI adds exact `--method` and
`--debuginfo` disassembly. Its implementation rebuilds the owning class DEX and passes the exact
prototype to the disassembler; it does not expose structured exact-method xrefs. Consequently,
native Smali uses that public CLI, while structured operands use the pinned dexlib2 API. Nothing
here claims to implement ASC-internal API access or a complete runtime call graph.

Method JVM scratch files and user-home state are confined to the parent-owned query directory;
cancellation tests plant a sentinel there and require both the JVM and directory to disappear.
Session eviction uses a monotonic access sequence, independently of the TTL clock resolution.
Windows pipe readers poll available bytes and observe a shutdown event rather than waiting for a
full buffered read or every inherited writer handle to close. Native tests retain an open writer
while stopping its reader, in addition to checking real Job Object process-tree cleanup.

```bash
uv sync --locked --extra dev
uv run pytest -q -s --junitxml=artifacts/validation/tests.xml -o junit_logging=all
ASC_TEST_APK=/absolute/path/to/a/local.apk uv run pytest -q -s \
  --junitxml=artifacts/validation/with-apk.xml -o junit_logging=all
uv run ruff check .
uv build
uv run python scripts/verify_dist.py dist/droidasc_mcp-0.2.2.tar.gz dist/droidasc_mcp-0.2.2-py3-none-any.whl
```

User-supplied APKs are read locally, never uploaded or included in test artifacts. Tests print
counts rather than APK contents; failure logs can contain assertion details and local paths.
Artifacts are gitignored. Local real-APK checks are skipped unless `ASC_TEST_APK` is supplied.
CI instead builds the repository's public-source [acceptance APK](../tests/fixtures/android/README.md)
and uploads only that generated APK for the other jobs to analyze.

## 0.1.1 release acceptance (Linux, Python 3.13)

- 41 tests passed with a local APK supplied, including all six tools over stdio and loopback HTTP.
- A clean sdist extraction passed 39 tests; installing the wheel into that isolated environment
  passed the same 39 tests. The two real-APK tests were explicitly skipped in both package checks.
  Wheel imports were verified to come from `site-packages`, not the development checkout.
- Four new regression gates were run before the fix and failed: late overflow accepted as success,
  reader failure swallowed, unrelated queries serialized, and missing `next_offset`. All now pass.
- Further gates cover same-query request coalescing, cache hits during an unrelated fill, decoding
  and sorting only once, decoded-memory budget rejection, and cache eviction based on object size.
- CI now uses `uv sync --locked` and validates source and wheel distributions, in addition to the
  existing Python 3.10-3.13 Linux matrix. Its remote result is separate from these local results.

The local JUnit output is `artifacts/validation/0.1.1.xml` (gitignored). Initial hardening results
below are retained as historical observations; timings and RSS deltas are workload-specific.

## Cross-platform CI

- GitHub Actions runs the test suite on `ubuntu-latest` and `windows-latest`, each with
  Python 3.10, 3.11, 3.12, and 3.13. Every test job uploads its JUnit results, including skips.
- A single Ubuntu job builds the sdist and wheel and uploads `python-distributions`.
  Both operating systems install these same artifacts on Python 3.13, then rerun the tests
  outside the original checkout. The distribution command uses Bash for glob expansion.
  GitHub Releases publish those artifacts from the successful tag run, without rebuilding them.
- An Ubuntu job builds the original test app with JDK 17, Gradle 8.13, AGP 8.9.2, Android SDK 35,
  and Build Tools 35.0.0. The same `acceptance-apk` artifact goes to every test/distribution job.
  No third-party APK download or private sample is involved.
- Always-on checks include stdio and loopback HTTP discovery, ping, synthetic ZIP metadata,
  rejected input, finite stdout/stderr limits, and timeout cleanup of a live parent and child.
- The two real-APK transport checks run in strict fixture mode in CI. Assertions cover the
  artifact's SHA-256, parsed manifest/package, known DEX classes, pagination, decompiled marker,
  and string/type/method/field reference callers. Missing fixture input is a test-session error.
  The same checks run after both source and wheel installation via `verify_dist.py --fixture-apk`.
- Process-state checks use psutil on both platforms. The cleanup-after-leader-exit unit test
  checks the platform's lifetime primitive; real orphan tests execute on both platforms.
  Strict fixture-mode CI fails if any test is skipped, including distribution acceptance.
- Dedicated stability jobs run concurrent uncached worker operations for 20 seconds on each OS,
  then require bounded host RSS/handle growth and no remaining child process.
- Cancellation acceptance abandons an in-flight MCP call, observes its real worker stop, and then
  successfully calls `asc_ping` on the same session. A separate real-process test covers the tree.
- Query-boundary acceptance sends option-shaped reference values over both transports and checks
  that an outside-root sentinel is unchanged. The upstream-reserved `--gui` query fails explicitly.
  Output-path probes use forward slashes, valid on both OSes; separate malformed string/type
  regex probes require explicit errors and a usable session, without changing engine semantics.
  Exact method/field lookups compare the default-package `Login` name with `LLogin;`, while fuzzy
  class queries retain their substring semantics. These checks also run after sdist/wheel install.
- Memory-limit acceptance deliberately exceeds a 96 MiB worker cap, checks the explicit failure,
  then runs a fresh operation to prove supervisor recovery.
- The matrix defines coverage, not a success claim. Inspect the commit's Actions run for results.
- This fixture is a small two-DEX Java app, not an obfuscated/large-multidex/Kotlin/native-code corpus
  or an Android runtime/UI test.

## Windows orphan regression

The pre-fix native Actions run
at `434925e` executed the previously skipped tests: every Windows Python job reported
42 passed, 1 failed, 0 skipped. The actual failure was a child still running after the
supervisor timed out; Linux passed. This is distinct from a platform-incompatible test.

Windows now uses `pywin32` Job Objects with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`. A trusted
bootstrap waits for a one-byte startup handshake before importing the target CLI module.
The supervisor assigns the process to its Job before sending that byte. The Job handle is
unnamed and non-inheritable; closing it cleans up associated descendants after their parent exits.
Failed assignment closes the Job and kills the waiting bootstrap; it does not fall back to an
unsupervised operation. The bootstrap restores the CLI's argv and stdin-at-EOF behavior.

Regression coverage includes a live parent, an exited parent, a grandchild holding inherited
pipes, successful completion with a detached-output child, output overflow, joined reader
threads, and repeated-operation handle/descriptor counts. Portable fault-injection tests check
Job configuration/assignment failures and startup gating; those mocks are not the native-kernel
acceptance evidence. A separate regression checks cleanup if reader construction fails.

## Android 16 device corpus (2026-09-21)

An ARM64 Android 16 device was accessed over ADB in read-only fashion. Only the installed base APKs
of four open-source applications were pulled into gitignored `artifacts/`; no application data,
accounts, configuration splits, or private APK was read. `scripts/validate_corpus.py` ran ping,
metadata, manifest, class listing, source, and string-reference operations successfully for each:

| Package/version | APK characteristics | Observed result | SHA-256 |
| --- | --- | --- | --- |
| Syncthing-Fork 2.1.3.0 | 59,098,704 bytes; Kotlin; 5 DEX | 35,591 classes; 3,415 `android` reference lines | `d3ae43e6d010d56c8e113aa609d194ccbf32699e63993cf6e05070549ae3bbb4` |
| Termux 0.118.3 | 113,880,067 bytes; Kotlin; 1 DEX; 8 native libraries | 2,696 classes; 155 reference lines | `e6265a57eb5ca363808488e3b01955958bed93bc0c8a0d281849b363b11027ec` |
| F-Droid 1.23.2 | 12,426,276 bytes; Kotlin; 2 DEX; 4 native libraries | 19,701 classes; 996 reference lines | `985f5181d48bb6bafd54083a048b391271e0ab28385881cc41294fb01a222762` |
| LocalSend 1.18.2 | 5,479,806 bytes; Flutter assets; obfuscated names; 1 DEX | 3,494 classes; 367 reference lines | `a34c6cc65f0da4668f7c84e1c50261a4294a2e1842475ed6aba8237aead95905` |

Split-delivered applications were assessed using `base.apk`; this does not claim analysis of their
ABI/resource split APKs. The corpus shows compatibility with these current files, not every APK
produced by the same frameworks or build systems. The generated JSON record remains local at
`artifacts/device-corpus-20260921/validation.json`.

The same four-APK corpus then completed a 300-second, two-worker stability run with 9,204 uncached
metadata/class-list operations. The MCP host grew by 1,208,320 RSS bytes, file descriptors remained
at 5, and no errors or live child processes remained. This is a bounded run on one Linux host, not
evidence of leak-free operation for arbitrary durations or samples.

## Large Android 16 device corpus (2026-09-21)

At the device owner's request, three current commercial base APKs were pulled read-only over ADB.
No application data, account data, or split APK was accessed, and the APKs remain gitignored and
are not redistributed. Under the 2 GiB worker-tree budget, all six operations completed:

| Package/version | APK characteristics | Observed result | SHA-256 |
| --- | --- | --- | --- |
| Douyin 39.1.0 | 364,994,058 bytes; 53 DEX; 276 native libraries | 551,538 classes; 4,047 manifest lines; 22,893 `android` reference lines; 3.545 s | `c2b49cb5f85b8432e9c73a259c9eb9b8dd8d891e853177df2ce5a14ee4f3f5b9` |
| WeChat 8.0.74 | 261,152,116 bytes; 16 DEX; 204 native libraries | 233,555 classes; 2,916 manifest lines; 24,006 reference lines; 1.853 s | `e69e7fef8de8211695f08fc22e8f374333246c2483e637ae317f7a0f15d564cf` |
| Taobao 10.62.0 | 91,402,818 bytes; 12 DEX; 138 native libraries | 99,712 classes; 6,263 manifest lines; 12,144 reference lines; 1.490 s | `2d8844a2cefecb8b99f5e8dc83e3eabba39391b02e2dc27c562d8ba3d0755348` |

The measured peak across the sequential corpus run was 1,257,508,864 worker-tree RSS bytes;
the largest individual worker used 367,116,288 bytes and the MCP host peaked at 128,929,792 bytes.
Repeating Douyin with a 1 GiB tree budget produced the expected explicit aggregate-memory error;
the 2 GiB default completed. Durations are warm local observations, not performance guarantees.

The three large APKs then completed a 300-second, two-worker stability run with 1,400 uncached
metadata/class-list operations. The host ended 1,019,904 RSS bytes above its warmed baseline,
file descriptors stayed at 5, and no operation failed or child process remained.

## Initial hardening observations (Linux, Python 3.13)

The local full suite passed 32 tests with an APK supplied. Both stdio and Streamable HTTP exercised
all six tools against that APK (165 classes). HTTP also checked a rejected input.

| Check | Observation | Scope |
| --- | --- | --- |
| Parent exits while child retains pipes | Timeout returned in 2.010 s; child no longer executing | Real POSIX child, not mocked killpg |
| stdout budget | Rejected in 0.032 s; no result files; sampled host RSS delta 86,016 bytes | Finite 2 MiB producer, 32 KiB capture cap |
| stderr budget | Rejected in 0.032 s; no result files; sampled host RSS delta 45,056 bytes | Finite 2 MiB producer, 64 KiB capture cap |
| Unstable reference ordering | Six rows; paged concatenation identical; no duplicate/missing rows | Controlled subprocess reverses DEX-like lines between executions |
| Snapshot reuse/expiry | One process for initial pages; second process after forced expiry | Expiry timestamp advanced in the test, not a real 60-second wait |
| Metadata worker/queue | Separate PID observed; exhausted slots return queue timeout | Controlled worker plus real APK metadata transport checks |
| Class descriptor | `Login` becomes `LLogin;` | Direct regression assertion |

The first commit (`4a78bb7`) was also executed with the same finite stdout/stderr producer. It
accepted both 2 MiB streams despite the 32 KiB configured output limit; the new runner rejected
them. Its class conversion produced `Login;`, while the new service produced `LLogin;`.
The original orphan-cleanup implementation was not run because its unbounded pipe wait could hang.

## What this does not prove

- Host RSS sampling is separate from the worker ceiling. Windows limits aggregate Job memory;
  POSIX `RLIMIT_AS` is inherited and applies per process, with a separate 50 ms aggregate tree-RSS
  watchdog. The watchdog can overshoot briefly between samples.
  Synthetic workloads are regression checks, not an arbitrary-malformed-APK stress benchmark.
- A killed Linux child may remain a zombie until its reaper runs; the test checks that it cannot
  execute, not that the PID instantly disappears.
- The order test uses controlled output; it does not demonstrate a real ASC scheduling race.
- APK-path pagination is not an immutable content-addressed input session. DEX sessions bind an
  immutable validated bundle, but lossless parsing of embedded newlines in ASC text is unsupported.
- HTTP is loopback-only in these tests; there is no authenticated remote-deployment acceptance.
- Local measurements do not imply remote CI success; inspect the commit's GitHub Actions checks.

# Testing Java and Kotlin output

[简体中文](quality.zh-CN.md) · [Download the test results](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/acceptance.json)

## Multi-application comparison

We selected 500 DEX classes from each of ten APKs, excluding descriptors already chosen or in the original 236-class set. Names under the application package came first, followed by other bundled classes. This includes libraries, not just application code.

We compiled default output one class at a time with Java 17, Android SDK 35 and unmodified DEX declarations. Relative to `51a1c7c`, passes rose from 2,664 to 2,722 of 5,000 (54.44%). Excluding method handles, passes rose from 2,038 to 2,094 (41.88%). Of the 58 gains, 53 previously failed with a diagnostic about extending Enum directly. No previously passing class failed. These numbers exclude project name mappings and declaration changes and do not measure whole-application builds.

## First comparison after RC1

Using the same inputs and compiler settings below, 224/236 classes compiled individually, including 33/37 difficult cases. The two additional passes both use method handles. The count without handles stayed at 192/236 and the nested result at 137/164 unique roots. Five source files changed; no previously passing class failed. The 12 remaining failures produced 34 compiler diagnostics. These measurements do not establish runtime equivalence.

## 1.0.0-rc.1, 2026-12-15

We used Java 17, Android SDK 35 and the original DEX declarations for 128 F-Droid and 108 Termux classes.
The default physical result counts unedited Java from one request, with
no Relink, no source companions, no visibility edits and no code from
other successful rows on the class path. It includes explicitly marked
[exact DEX calls](README.md#synthetic-calls-in-physical-java).

| Measure | Before | After | Lost |
|---|---:|---:|---:|
| Physical classes | 190/236 | 222/236 | 0 |
| Physical without method-handle projections | 190/236 | 192/236 | 0 |
| Original difficult subset | 26/37 | 32/37 | 0 |
| Difficult subset without method-handle projections | 26/37 | 26/37 | 0 |
| Nested requests | 186/236 | 186/236 | 0 |
| Nested unique roots | 137/164 | 137/164 | 0 |

The 32 gains were independently rechecked in 64 stock javac processes:
old sources failed, new sources emitted the requested classes. Two
callbacks (Compose re-registration and a protected callback) were
recovered without dynamic linkage. The other 30 use exact synthetic
calls, including all six gains in the difficult subset. Excluding **all**
successful classes marked `Java only:` or `DEX singleton:` leaves 185/236.
Diagnostics fell from 280 to 77. An independent controlled fixture checks
that javac rejects ordinary source access to a real Java 8 synthetic
method, then exercises the projected call with a wide argument, null,
call counting and exception identity. A separate fixture covers virtual
dispatch and a null receiver. Inspection of the 30 compiled classes
matched all 62 exact calls to accessible synthetic methods in the
unmodified declaration jars, including receiver position, invocation kind,
parameters and return type. No real application code was run.

The table compares two development snapshots. The RC package checks and fresh single-class replay are recorded in the linked acceptance file. The earlier comparison used Windows 11 build 26300 and Linux, with identical DEX inputs.

## Run the controlled tests

Run from the repository root. This is a local compiler/engine comparison, not
an APK runner. The inputs are exactly the in-tree cases in quality-cases.mjs.
Use a trusted local release binary and a clean checkout of aimardcr/asc-mcp.

```sh
export JAVA_HOME=/opt/tools/environment/jdk-17
export NATIVE_ANDROID_TOOLS=/opt/tools/environment/Android/Sdk/build-tools/35.0.0
export KOTLIN_HOME=/path/to/kotlinc
export NATIVE_PEER=artifacts/aimard-asc-mcp
export NATIVE_PEER_PYTHON=.venv/bin/python
export NATIVE_PEER_SITE=artifacts/acceptance-0.2.9-ci-39924775017/wheel-env/lib/python3.13/site-packages
export NATIVE_QUALITY_STDIO=1 NATIVE_QUALITY_UNITS=1
cargo build --release --locked --manifest-path native/Cargo.toml
node native/quality.mjs native/target/release/droidasc-native
node native/roundtrip.mjs native/target/release/droidasc-native
```

Adjust the paths for your machine. With a separate Python
environment containing the peer's dependencies, set NATIVE_PEER_PYTHON to its
interpreter and unset NATIVE_PEER_SITE. The native program runs without PATH.
The harness itself requires Node, JDK, Kotlin compiler, D8 and the peer interpreter.

Each comparison creates a directory under artifacts/quality-* containing
input source, compiler output, DEX, reconstructed Java, per-group diagnostics,
test outputs and summary.json. Both engines receive the same DEX bytes. The
peer is called through its original AscHandler.getclass_with_metadata API;
the native result is read from its local CLI. With NATIVE_QUALITY_STDIO=1
the harness additionally starts both MCP servers (native and python -m asc_mcp),
performs initialization, discovery, handle open, every class source read and
close, then asserts byte-for-byte equality with the compiler inputs. See
native-stdio.json and peer-stdio.json for the separately recorded hashes.
No repairs are applied to either
output. Both reconstructions are compiled with the same Java 8 target, annotation
processing off, the same Kotlin standard library and a group-specific driver.
Neither reconstruction can link against the original generated classes.
Compile failure is a failed group, not a claim about the unobserved behavior.
A match requires a successful process exit and identical stdout to the driver
run against the original class files. The script fails if any native group
does not match. This tests only the provided arguments, not general equivalence.

## Development history

### Direct Java replay, 2026-12-15

Same 128 F-Droid and 108 Termux requests, original 37-class subset, APKs,
SDK 35 and DEX declaration jars as the previous replay. Linux, Java 17,
no Relink, class-path additions or edits to emitted source. The default
physical mode is the primary score. The nested mode uses
`nested_classes=true` on both sides and is not added to that score.

| Mode | Counted once per | Before | After | Lost |
|---|---|---:|---:|---:|
| Default physical | class | 171/236 | 190/236 | 0 |
| Same, original difficult subset | class | 26/37 | 26/37 | 0 |
| Nested | request | 170/236 | 186/236 | 0 |
| Same, original difficult subset | request | 22/37 | 23/37 | 0 |
| Nested | unique root | 129/164 | 137/164 | 0 |
| Same, original difficult subset | unique root | 21/34 | 22/34 | 0 |

All 19 newly passing physical classes failed before and compiled after in
independent stock `javac` processes. They include 15 synthetic callbacks,
two AIDL classes, an adapter and a Kotlin receiver. Physical diagnostics
fell from 305 to 280 (182 to 180 on the difficult subset). Seven successes
contain explicit `Java only:` or `DEX singleton:` annotations, including the
new anonymous forwarding class. Excluding all seven leaves 183/236. These
annotations identify specific source projections, not a test of equivalence.

All 46 physical failures have at least one `unresolved` diagnostic. In 40
that is the only reported category; 19 have a single diagnostic. The 11
remaining difficult classes all have unresolved symbols too. Resolving
one symbol can expose further errors, so these are not projected gains.

See [Java recovery rules](README.md#java-recovery-rules) for the shared
stages. Closed-adapter recovery assumes no callers outside the input or
dynamically constructed reflective access. A controlled string switch with
colliding keys exposed a wrong default path even when compilation passed.
After the shared-tail fix, 21 flow fixtures including that switch and an
interface join matched all 504 JVM outputs. No real APK code was executed.

Local evidence: `artifacts/alpha14/fixes/linked-8ZHI5b/raw236/round5/`
contains `verified.json` (identity, input hashes and row-level comparison
against `round3`), `javac/cli.json` (38 compiler runs), and
`flow-WsLdPL/summary.json`. The Linux release binary SHA-256 is
`b4ff7ad874110ff026ca645d041c195f2706a7c48a5cc2ae3223be2d427f255f`.
This is a fixed-sample development result, not an app rebuild, Windows
validation or a new competitor comparison.

### Direct Java replay, 2026-12-14

These are two full-APK stdio runs of the same Linux Rust renderer on the
fixed F-Droid / Termux inputs. The compiler consumes the paged Java response
verbatim. Java 17, SDK 35 and each APK's original DEX declaration jar were
held fixed. No Relink, modified visibility, extra class path, source patches
or successful outputs from other rows. Only generated fixtures are executed.

| Mode | Counted once per | Before | After | Lost |
|---|---|---:|---:|---:|
| Default physical | class | 159/236 | 171/236 | 0 |
| Same, original difficult subset | class | 25/37 | 26/37 | 0 |
| Enclosing companions vs nested layout | request | 152/236 | 170/236 | 0 |
| Same, original difficult subset | request | 19/37 | 22/37 | 0 |
| Enclosing companions vs nested layout | unique root | 120/164 | 129/164 | 0 |
| Same, original difficult subset | unique root | 19/34 | 21/34 | 0 |

The unit comparison uses `include_enclosing=true` before and
`nested_classes=true` after. It is not added to the physical result.
All 12 newly compiling physical inputs were also checked individually
with stock `javac` 17.0.10 against the same class path. Their old outputs
failed and their new outputs emitted the requested class. The previous two
Java-only private forwarding constructors still count on both sides
(157 to 169 without them). Source projections include two recovered
singleton SAM fields' owners, an erased inherited override, a narrowed
checked signature and two private generic identity rethrows in one class
(`Utils`, the only physical gain in the difficult subset). These counts test
compilation, not descriptor or behavior equivalence of an entire app.

Local evidence under `artifacts/alpha14/fixes/linked-8ZHI5b/raw236/round3`:
`verified.json` compares class identities, hashes, counts and regressions;
`javac/cli.json` lists the independent compiler outputs. The pinned cohorts
and previous physical results are in `../round2/release/verified.json` and
`../round2/release/results.json`. The candidate SHA-256 is
`a4a0b03e2516ebe425b816ed77d79ae30d627ec87b35b87d8d03a68ec4bfdc87`.
`flow-B4jvco/summary.json` records 456 matching JVM outputs. These results
are development evidence, not a new competitor benchmark or release.

### Alpha.14 verification

On the unchanged 128 F-Droid and 108 Termux selections, the frozen alpha.13
replay reproduced the earlier native source digests and 98 successful classes.
Alpha.14 reached 108 (49 F-Droid and 59 Termux); 10 gained and none lost.
The SDK-only count was still 17. The 128 remaining failures gave 615
diagnostics, down from 768. Of these classes, 67 have a synthetic-method
resolution error, 49 have no other current error category. Fixing one error
can expose another. Do not treat these 49 as successful compilations.
The SAM companion path is opt-in and not part of the physical class score.

Use the same real-compile-check.mjs and NATIVE_ASM_JAR for both the frozen
baseline executable and the candidate. The driver saves each side's source
in a private local evidence file keyed by the app and descriptor. The
summary includes javac diagnostics, including messages. Do not publish raw
sample evidence as part of the executable distribution.

```sh
node native/diagnose.mjs BASELINE
node native/diagnose.mjs CANDIDATE
node native/quality-delta.mjs BASELINE CANDIDATE
node native/compare-receipts.mjs RUN CATALOG QUALITY CANDIDATE BASELINE LINUX_BINARY FLOW --require-all
```

The delta uses the unmodified DEX-header class path only. Status 2 means
incomplete coverage, 1 means an invalid comparison or regression, and 0
means the checked compilation target was met. Strict receipt comparison
also requires no contract exceptions. The diagnostic driver joins source
spans to exact declaring methods and matching static DEX operands. Multiple
possible instruction offsets are retained; no proximity-based attribution.
Class-level failures need not have a containing method. Cluster counts can
overlap and are not counts of independent causes.

### Alpha.13

The same 236 classes compile 98 vs 7 with sibling DEX headers, with no
previously successful class lost. SDK-only remains 17 vs 0. The gain is
InstallerFactory: a local used only for returning several implementations
now uses the method's declared return type. The remaining 138 failures
are 124 unresolved, 6 type, 4 Java rule, 3 other and 1 dependency.
TermuxTask no longer assigns a void call, but javac still reports an
unhandled checked exception. A stale reference type on an integer move
in TextSelectionCursorController$2 was corrected, not its missing symbols.

The flow driver now checks both runtime class and value for numeric wrapper
joins and verifies a private void call on another instance. Alpha.12 failed
to compile both new cases on the same DEX. Alpha.13 matches all 144 original
outputs in six cases. Add --flow FLOW to both source_replay.py calls and
append FLOW to the compare-receipts.mjs command below. FLOW is the receipts
directory from flow-smoke.mjs. These six records bring cross-host replay
to 44 records; they do not count towards the 21-group peer comparison.

### Alpha.12

The 21 controlled groups produced matching output in 21 native and 2 peer
groups (272 and 47 matching lines). The native and peer outputs contained
24 and 57 bare numbered names, respectively. These are lexical observations,
not a human readability evaluation. The SDK-only result was 17 vs 0 of 236.
With identical DEX headers it was 97 vs 7, unchanged from alpha.11. The
139 native failures include 124 unresolved, 8 type, 4 Java rule, 2 other
and 1 dependency error. No third-party application code was executed.

The Linux and Windows executables reproduced 27 quality, 5 anonymous-mode
and 6 Kotlin-mode records including source hashes and link ranges. The
Windows replay does not itself compile the generated source.

For a paired regression check, keep the package and independent verifier
receipt in RUN/linux/ and RUN/verified.json respectively, the Windows
tar.xz and windows.json in RUN, and both source_replay.py --fixture results
as {linux,windows}-replay.json. Include both platform_check.py long runs
as {linux,windows}-stability.json and the --dexdump run as relations.json.
Use the directories printed by catalog.mjs, quality.mjs and two successive
real-compile-check.mjs runs (with DEX headers) in the following order:

```sh
node native/compare-receipts.mjs RUN CATALOG QUALITY REAL PREVIOUS_REAL LINUX_BINARY
```

The verifier rejects a lost compilation even if another class gained one.
It checks stdio against the actual compiler inputs and driver output files,
and keeps known differences, peer errors and exclusions separate. Passing
the regression check is not a claim of complete parity. The stability
workload opens a fixture, reads manifest and classes, then closes the handle.
RSS is sampled after close, not a process lifetime peak.

### Alpha.11

Retesting alpha.10 and alpha.11 on the same 236 classes, SDK-only compilation
remains 17/236. With identical DEX headers native improves from 94 to 97
without losing previous successes; the peer remains at 7. The three new
successes involve raw Iterable element casts and boolean locals. Kotlin
packed/sparse switch recovery adds 42 JVM checks to the preceding 353.

For diagnosis only, set NATIVE_SYNTHETIC_PROBE=1 alongside NATIVE_ASM_JAR.
This adds a separate compiler pass exposing non-bridge synthetic methods to
javac while leaving visibility flags unchanged. Its count is not a compiler
score under the original class path. A javac code-generation bounds failure
is recorded as an error, never counted as a successful class.

### Alpha.10

To isolate missing class-path effects, run the same compiler with
`NATIVE_ASM_JAR` set to an ASM jar and `DROIDASC_MCP_SMALI_HOME` set to
the standalone Smali directory containing lib/*.jar:

```sh
node native/real-compile-check.mjs native/target/release/droidasc-native
```

The default pass is still SDK-only. Setting NATIVE_ASM_JAR adds a separate
`with_headers` result using the exact same sources in memory. DexHeaders.java
reads all top-level DEX entries of each pinned APK and emits a temporary
compile-only jar with type hierarchy, member descriptors, generic signatures
and declared exceptions. There are no method bodies. The compiler file manager
excludes the class currently being compiled. Output is never used as input.
These headers are not executable dependencies: they omit constant values,
nesting attributes and most annotations. The original source selection receipt
is required. Neither this helper nor its dependencies ship in the runtime.

On the same 236 classes both alpha.9 and alpha.10 produced 17 classes without
headers and 94 with headers. The peer produced 0 and 7 respectively. Do not
attribute the 77-class difference to changes in decompilation or call it an
APK rebuild. The new Kotlin tests check nullable String properties, including
mixed constructor parameters and nullable return types, separately from the
paired Java-style output. The Java roundtrip checks nested eager boolean
operators and an integer-mask control.

### Alpha.9

The paired harness now covers 21 groups (24 physical classes). The six additions
exercise erased generic return types, type-variable exceptions, platform member
types, boolean inversion, NaN comparisons and nested loop steps. The older
binary compiled 17/21 but matched only 15/21: two groups compiled while
silently returning incorrect values. On the same input DEX
`dfca782579a1b3a771ea90f873af3cb2e4f7df93339ddd33f0d62b971cf622ef`,
alpha.9 compiled and matched 21/21, while 848c711f with Androguard 4.1.4
matched 2/21. These are regression cases selected during development.

The separate Kotlin test adds primary properties with default accessors and
String null checks, comparing 157 values alongside the previous 169. The
flow test checks 96 results across four loop, switch and finally cases.
Run `python native/source_replay.py BINARY QUALITY_DIR MODE_FIXTURE_DIR`
to compare paged hashes again on another host. The target DEX renderer
requires neither Python nor the compilers used by this QA script.

`node native/real-compile-check.mjs BINARY` reuses the fixed selection from
`artifacts/alpha7-real/syntax-zUMsRw/summary.json`, compiling each of 236
classes separately in memory with Java 17 and the Android API 35 jar. No
annotation processing, app execution, inferred stubs or sibling class path.
On this intentionally incomplete class path 17/236 generated class files
(alpha.8: 9, peer: 0). The remaining 164 missing-dependency and 55 unresolved
symbol results can mask other failures; neither count estimates whole-project
rebuild success. The original 236/236 figure measures parsing alone.

### Alpha.8

The default Java-like comparison uses 15 groups (18 physical classes).
Direction and Priority exercise enum initialization, argument values,
ordinal order, valueOf, values array copies and user methods. Both arms'
compiler inputs are checked against actual MCP stdio output. On DEX
`bf9596e96c59e1ee43a845aa17d7c1d649bba2624d9e415fd7f8ed035c635271`
alpha.7 matched 13/15 and alpha.8 matched 15/15 (144 lines); peer 848c711f
matched 1/15 with both Androguard 4.1.3 and 4.1.4. These are controlled cases,
not estimated rates on arbitrary APKs.

Running `real-source-check.mjs` with 32 samples per stratum expanded the
F-Droid and Termux corpus from 124 to 236 classes. The initial run parsed
232/236. Fixing constructor aliases, deferred else targets and multidimensional
array allocation brought that same selection to 236/236 versus 44/236 for the
peer. This was a regression check after inspecting failures, not a blind sample.
These checks parse only; they are not included in the compiler score.

Run the independent source-mode checks with the toolchain above:

```sh
mkdir -p artifacts/mode-fixtures
node native/enum-smoke.mjs native/target/release/droidasc-native
node native/inline-smoke.mjs native/target/release/droidasc-native artifacts/mode-fixtures
node native/kotlin-smoke.mjs native/target/release/droidasc-native artifacts/mode-fixtures
node native/modes-replay.mjs native/target/release/droidasc-native artifacts/mode-fixtures
```

The first three programs compile only locally defined test inputs. The last
one rechecks the Kotlin and anonymous-class source digests from those tests
without Java or Kotlin installed. The Kotlin test includes signed comparisons,
branch chains and integer overflow; loops and non-Kotlin input are rejected.
The inline test includes stateful captures, wide-parameter and computed-capture
fallbacks. These tests are not counted again as paired successes.

For timing, run `python native/source_bench.py BINARY QUALITY_RUN_DIRECTORY`
from a peer environment with psutil. It takes the two stdio receipts and the
DEX from a single quality.mjs run, alternates process order per pair and times
all class-source replies after load, including MCP transport and pagination.
The first batch is reported separately. Every source must match its own
compiler input hash. RSS is sampled after each batch, not a continuous peak.

### Alpha.7

The alpha.7 fixture set had 13 groups and 16 classes. The additional groups
exercise stateful captures, nullable collections, loops with finally, typed
array literals (including signed zero), constructor delegation and Kotlin
names not expressible literally in Java. NATIVE_QUALITY_UNITS also requests
the three enclosing classes with include_nested=true, verifies pagination and
member offsets, then compiles each combined source without the other physical
sources. This extra check is not included in the paired class score.

On DEX `1072c24420eff6236ba4aa6c3d42da8419f90d2ccfd45f1e8b811b8e63e6677f`
alpha.6 compiled and matched 10/13 groups, alpha.7 matched 13/13 (122 output
lines), and peer 848c711f with Androguard 4.1.4 matched 1/13. Details:
`artifacts/quality-nEWjB9` and `artifacts/quality-CVUy8R` for development;
`artifacts/quality-jEqFcH` for the final build.

For a separate parse-only check, run
`node native/real-source-check.mjs native/target/release/droidasc-native 16`
with the local corpus. The first 96 classes were used in development. The
additional 28 were held out until the final build. 124/124 passed the Java
17 parser against 81/124 on alpha.6 and 22/124 for the peer. These numbers
do not indicate successful compilation or correct application behavior.

### Earlier seven-group run

Final alpha.6 binary `ba35e1345936bd9dee3996f945f01c417862bf0cbf8b73b9abe8f4a2846d8ca3`
reproduced the table below with the same input DEX in both
`artifacts/quality-5Rhepr/` (Androguard 4.1.4) and `artifacts/quality-zbfsNU/`
(4.1.3). Both arms' nine compiler inputs match the corresponding MCP responses.
NATIVE_PEER_SITE accepts a platform path list, in import priority order.

Before: artifacts/quality-srB6P2/summary.json. After:
artifacts/quality-olUC0b/summary.json. Both use DEX SHA-256
`f8a68b159bdd77c8024a72caae061057c224bcb149867e9b5ae5f0b76518f881`.
Peer: `848c711f1d80a1c2577283f1fa5f475ff734aa40`, Androguard 4.1.4.
Native after: `fb3c6e53ac590c85164b14af3a1a5202c1938c5835937376a6a0079aef3dda9e`.
The follow-up binary `a817c41a9dbb2013be3cc9ebc1ae849bcc9594a2fa59f0cac64a5668b5b5517e`
reproduced the same metrics and DEX hash under artifacts/quality-8O2TU0/.
Both stdio receipts recorded 13 requests, successful handle closure, and
9/9 exact source matches to each arm's javac inputs.

| Measure | Native after | Peer |
|---|---:|---:|
| Groups compiled / matched stdout | 7 / 7 | 1 / 1 |
| Matching stdout lines out of 68 | 68 | 23 |
| Bare numbered names | 8 | 19 |
| Debug-suffixed parameter names | 12 | 0 |
| Nonempty source lines | 176 | 195 |
| Source bytes | 4057 | 4385 |

Bare numbered names are standalone p/v followed by digits; debug-suffixed
names match p + digits + underscore + an identifier suffix. Both counts sum
distinct lexical matches per group, not semantic variable counts or human
readability scores. The earlier native binary matched 6 groups; KFlow failed
because the catch parameter shadowed the result register. The updated writer
uses a separate catch name when a same-block write kills the exception value
before any use. The standard roundtrip also checks an exception whose message
is used. Other control-flow shapes are not verified by this rule.

The corpus has four Java groups and three Kotlin groups, nine physical
classes. Capturing anonymous classes remain separate dollar-named Java
classes; Kotlin inputs are reconstructed as Java, not Kotlin. These are
deliberately selected source cases, not estimates of overall app coverage,
MCP latency or real-world output quality.

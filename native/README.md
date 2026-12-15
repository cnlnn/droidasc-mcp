# DroidASC Native 1.0

[简体中文](README.zh-CN.md)

Run `droidasc-native` (`droidasc-native.exe` on Windows) with no arguments for MCP over stdio.
For Streamable HTTP, run `droidasc-native --http 8000` and connect to
`http://127.0.0.1:8000/mcp`. The endpoint has no authentication. Keep it on loopback.

The Rust executable reads APKs and DEX files without Python, Java or JADX.
Listing JAR and AAR classes and reading declarations also works without Java.
Only JVM source rendering needs Java and a decompiler. To build from the
repository root:

```sh
cargo build --locked --release --manifest-path native/Cargo.toml
native/target/release/droidasc-native
```

## Sessions and limits

Set `DROIDASC_MCP_ALLOWED_ROOTS` to the input directories, separated by
`:` on Linux or `;` on Windows. The default is the working directory.
Use trusted files. Each MCP session owns a worker. Each open handle holds
a private snapshot until you close it or the worker exits. Cancelling a
running request also stops the worker. Reconnect and reopen the file.

| Environment variable | Default | What it limits |
| --- | ---: | --- |
| `DROIDASC_MCP_MAX_APK_BYTES` | 2 GiB | Input size and cumulative DEX size |
| `DROIDASC_MCP_MAX_DEX_SESSION_BYTES` | 4 GiB | Per-worker budget shared by snapshots, cached DEX, nested JARs, JVM relation records, query caches and temporary class files |
| `DROIDASC_MCP_TIMEOUT_SECONDS` | 120 | Request duration in seconds |
| `DROIDASC_MCP_JAVA_TIMEOUT_SECONDS` | Request timeout | Optional shorter deadline for the Java subprocess, including output collection and exit |
| `DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES` | 2 GiB | Worker address space on Linux |

`server_status.private_bytes` counts private file bytes, not resident memory.

## Tools

| Task | MCP tools |
| --- | --- |
| Session | `server_status`, `load_artifact`, `close_artifact`, `apk_get_summary` |
| Files and changes | `apk_list_entries`, `apk_get_resource_content`, `apk_list_native_libraries`, `apk_diff`, `apk_diff_entries` |
| Manifest and signing | `apk_get_manifest`, `apk_get_bundle_manifest`, `apk_get_signing_info` |
| Resources | `apk_list_resources`, `apk_get_resource_values`, `apk_get_resource_xml` |
| DEX declarations | `apk_list_classes`, `apk_get_class_outline`, `apk_list_methods`, `apk_get_class_hierarchy`, `apk_search_members` |
| Source and code | `apk_get_class_source`, `apk_disassemble_method`, `apk_search_method_bodies` |
| Strings | `apk_search_strings`, `apk_get_string_constants`, `apk_find_string_references` |
| References and calls | `apk_find_references`, `apk_find_method_references`, `apk_find_field_references`, `apk_find_type_instructions`, `apk_get_call_graph` |
| JVM classes | `apk_list_jvm_classes`, `apk_get_jvm_class_outline`, `apk_get_jvm_class_source` |
| DEX and JVM | `get_class_hierarchy`, `get_call_graph`, `find_references`, `search_symbols` |
| Rendered source | `search_source`, `get_decompilation_diagnostics`, `export_sources` |

## DEX and JVM queries

Choose `domain: "dex"` or `"jvm"` for mixed archives. Direct DEX entries take precedence by default. JVM queries build an index on the first request for a handle; they do not launch Java. Use the exact `path` from `apk_list_jvm_classes` for a graph root with multiple definitions. A call to `get_call_graph` looks like this:

```json
{"analysis_id":"1","domain":"jvm","method_descriptor":"Lorg/example/Widget;->draw(I)V","direction":"both","depth":2}
```

JVM edges record byte offsets and symbolic targets. For JVM calls, `resolution_mode: "candidates"` adds possible implementation paths to virtual and interface edges and reports LambdaMetafactory implementation handles separately on the first outgoing page. These are not observed calls. The default is `exact`. JVM type references cover owners of field and method instructions, not arbitrary type mentions.

Use `jvm_release: 17` on JVM symbols, references, hierarchy or graphs to select the highest physical version up to 17 in each JAR. This is an explicit overlay, not manifest-aware class loading. Without it, inventories include every version. Selecting a versioned graph or hierarchy root by path pins the overlay to that version (8 for its base). Separate JARs remain distinct. Non-ZIP nested JARs appear in `skipped_non_zip_jars`; CRC failures and ambiguous paths are errors.

`search_symbols` defaults to case-insensitive `contains`. Use `case_sensitive: true` or set `match_mode` to `prefix` or `exact`. Full descriptors remain exact. Reuse the same query and filters with `next_cursor`. The most recent symbol and line searches per handle can reuse cached matches. Legacy `apk_*` matching rules are unchanged.

Use `search_source` with a literal `query` and a DEX `class_name` or JVM `path`. Page through matching lines with `next_offset`. Without a selector, start at `class_offset: 0` and follow `next_class_offset` after each class. `get_decompilation_diagnostics` reports the renderer's projections, not a compilation verdict. Use `include_diagnostics: true` on `search_source` or `export_sources` to include this information.

`export_sources` returns text pages without writing server files. The source checkout includes a client for saving all classes or a package:

```sh
node native/export-sources.mjs sample.apk new-directory --package org.example
node native/export-sources.mjs sample.apk project-directory --layout project
```

The output directory must not exist. Inspect `manifest.json` for selectors, file hashes and any failures. JVM rendering needs the [optional backend](#optional-jvm-source).

The default layout is `physical`. For DEX, `layout: "project"` moves unnamed classes and their type references into `$dex$unnamed` so named packages can refer to them. Original descriptors, string literals and selectors stay intact. Each file gets a separate directory and its Java basename; the manifest maps `project.descriptor` to `project.java_name`. A package filter does not pull in dependencies.

Project layout also checks adjacent allocations and direct parent initializations in the same DEX. Where a child constructor was optimized away, a forwarding constructor can be projected from the observed signature. The `project_constructor` marker distinguishes this from an original DEX declaration. Compile the caller and child together.

For DEX, `get_decompilation_diagnostics` also returns `declarations`: the superclass, interfaces, constructor counts, return-only overloads and references to unnamed types in declarations. It does not run a compiler. Project layout exports Java sources, not an Android build, and cannot guarantee compilable output for arbitrary optimized bytecode.

For a subset of a project, convert the declaration JAR from `DexHeaders.java` using JDK 17 and ASM including asm-commons: `java -cp "$ASM_CP" native/Relink.java --project-headers headers.jar project-headers.jar`. This changes names and synthetic visibility in the compiler view. Keep these results separate from physical compilation.

## Selectors and paging

For JSON on the command line, pass a file path to list the first 200 classes.
Add a quoted class descriptor to print the class, then an optional
`Lorg/example/Foo;->run(I)V` selector for one method.

MCP accepts `org.example.Foo`, `org/example/Foo` and `Lorg/example/Foo;`.
Class prefixes are case-sensitive DEX prefixes. For disassembly or a call graph,
pass a full `method_descriptor`, or use `class_name` and `method_name` with
`descriptor` for overloads. A full descriptor defaults to callees. A split
selector defaults to separate caller and callee pages. Set `direction` explicitly
to get one direction.

Pass `next_cursor` back as `cursor` with the same handle, tool and filters.
The page size may change. For offset paging, use `next_offset` until it is
null. Do not combine the two. Source offsets count Unicode code points.
Each handle caches only the most recent source. A reference query with no
matches returns a hint; reading past the last page does not.

## Java and Kotlin source

Class outlines and source report the DEX source file and, when present,
Kotlin metadata kind/version and enclosing declarations under `origin`.
For a class request without a method selector, `include_nested=true` combines
the root and metadata-confirmed companions into one Java compilation unit.
For desugared SAM classes without enclosing metadata the renderer checks
the exact constructor call from the owner, class flags, single-interface
shape, final captures, and a matching synthetic callback to that owner.
Such members carry ownership_evidence=synthetic_sam_constructor_and_callback.
The directory lookup works across DEX entries. A name prefix alone does not
establish ownership. Default physical rendering remains separate.

The APK renderer can also recover a SAM body when the synthetic adapter
is allocated only by the active host. It checks the constructor, forwarding
method and allocation sites, and rejects conflicting DEX references, class
literals and known reflective names. This is a closed-artifact assumption:
it does not model external code, dynamic class loading or constructed
reflection names. Allocation evidence is computed lazily and shared by
queries for that DEX entry. The standalone radguard DEX renderer does not
assume the same evidence. Exact instruction and call graph queries still
describe the original DEX methods.

The companions retain their binary names and are emitted at package scope,
not inlined at their use sites. Other nested classes need the conventional
root-name plus dollar prefix and an unbroken EnclosingMethod/EnclosingClass
chain. A matching name alone does not imply ownership. `source_unit.members`
contains global Unicode spans and physical DEX entries. Missing annotations
or renamed children can prevent recovery.

Starting from an inner class, use `include_enclosing=true` to request the
outermost verified Java unit instead. The response `class_name` is the root,
`requested_class` is the input descriptor, and `source_unit.selected_member`
indexes its entry in `source_unit.members` (zero based). This can make D8
accessors visible to javac without exposing private fields. It implies nested
discovery and cannot be combined with a method selector, Kotlin or inline
layout. Missing ownership evidence leaves the class at its own root.

Use `nested_classes=true` to request the verified outermost host with Java
member declarations instead of package companions. This is a separate opt-in
layout, not a change to the default physical class. Check `source_unit.layout`:
`nested_classes` has overlapping parent/child spans; an unproven layout falls
back to `package_companions`. Each nested member carries `source_name` and
`member_form`: `static`, `implicit_outer` (proven enclosing receiver), or
`lowered_static` (explicit DEX captures, also used for local/SAM classes).
The latter does not imply the original class was a static member. Use
`class_name`, not source spelling, to query the original DEX graph. This
mode cannot be combined with Kotlin, inline layout or method selection.

Use `inline_anonymous=true` for a Java unit with a single anonymous implementation
returned directly by its enclosing method. It implies companion discovery.
Only verified constructor captures and straight-line creation sites are rewritten.
Check `source_unit.layout` for `inline_anonymous` or `package_companions`.

The default `source_language="java"` also applies to Kotlin inputs. Request
`source_language="kotlin"` for a whole physical Kotlin class without nesting
options. This is a strict subset: final classes with a trivial no-arg constructor
or primary `val`/`var` properties of type Int, Boolean, String or String?.
String nullability is checked against metadata and accessor bytecode, not
inferred from the erased JVM descriptor.
Metadata, constructor stores, null checks and default accessors must agree with
the DEX. Simple expressions, property reads, integer comparisons and single-expression
Int `when` arms with verified packed or sparse switch targets are supported.
Custom accessors, extra initialization code and unsupported bodies are rejected.
Unsupported inputs return an error, not Java mislabeled as Kotlin. Neither
mode invokes a compiler or a JVM for DEX rendering.

Names that Java cannot represent directly use the reserved `$dex$` prefix
and hex escapes. Use original DEX names in selectors and member links.
For javac/D8 enums with verified constant order, literal constructor arguments,
simple field assignments and standard values/valueOf helpers, the whole-class
view emits an enum declaration (`origin.enum_form="declaration"`). Other
shapes keep the lowered class, including static initialization code that might
have side effects. Method selectors continue to expose physical DEX methods.

## Searches and resources

Text search uses literal fragments, not regular expressions. String references
are case-sensitive load sites; pool and instruction searches ignore case.
For class pages, query is a case-insensitive substring applied after prefix.
Archive kind can be dex, metadata, native, resource, asset or other.
The member-specific reference tools accept class_name, fuzzy_class, exact_name,
and either method_name with descriptor or field_name with field_type. They
return individual instruction rows, not grouped callers. Manifest XML is
available with include_xml=true; unresolved typed values are not device values.
Read the manifest or class text via resource templates
`artifact://{analysis_id}/manifest.xml` and `artifact://{analysis_id}/class/{class_name}`.
Use dotted names or percent-encode the entire DEX descriptor. Resources
share the current session's handle lifetime. Prompts: artifact_triage,
trace_behavior and compare_artifacts. They return text, not executed actions.
Call graphs start at a full method descriptor and follow declared operands
only (direction callers or callees). Depth defaults to one. Repeated nodes
are expanded once, not once per incoming edge. Repeating an exact method,
type or field reference query on the same handle reuses a checked collection
across offsets. Inspect query_cache.hit and query_cache.stored. If the cache
does not fit, the tool still scans to completion and serves the requested page.


## Snapshot storage

On Linux Btrfs the snapshot copy may use an anonymous reflink file. Explicit
TMPDIR takes precedence. If unset, a same-device owner-controlled HOME/.cache
may be used. The original and private file are hashed independently.
Linux uses positioned reads for the original. For a large reflink with spare
address space and at least four CPUs, each verifier can read the next block
while hashing the current one. The source uses two 256 KiB buffers. Only
the private clone can be mapped, at most two 2 MiB read-only windows at
once. If a helper or mapping is unavailable, the affected stream restarts
with positioned reads. Directory scanning only starts after both complete
hashes and the final input identity agree.

On multicore Linux the class directory can overlap one DEX read with parsing
the previous entry. Tight address-space limits, unavailable resource accounting,
and multi-header containers use serial reads. This scheduling estimate does
not guarantee a maximum size for parsed objects. The same duplicate and CRC
checks apply in both modes.

## Java recovery rules

The original DEX is authoritative for exact members, instruction references
and the call graph. A source-level projection must never create DEX edges.
When extending recovery, follow the existing stages rather than patching
generated text for individual apps:

| Stage | Shared implementation | Responsibility |
| --- | --- | --- |
| DEX decoding | `radguard/src/dex/instruction.rs` | Normalize fixed and range invokes, check register words and result forwarding. Do not collapse the two words of a wide argument. |
| Evidence | `src/source_dependencies.rs` | Collect exact caller needs into one queue per DEX. Resolve parent, callback, handler, default and marker evidence without retaining secondary DEX files. |
| Access and initialization | `radguard/src/recovery.rs` | Check package, verified enclosing chain and initialization independently. A name containing a dollar sign does not grant private access. |
| Semantic reconstruction | `radguard/src/lambda_body.rs`, `decompiler/contracts`, `access_bridge`, `value_bridge` | Validate the original operations and forwarding targets. Reject a replacement if it can discard a side effect, change receiver dispatch or alter the exception boundary. |
| Data and control flow | `radguard/src/dataflow.rs`, `writer.rs` | Derive join types from incoming values and consumers. Use the same shared-tail check for if, switch and goto edges; do not replay the continuation. |
| Java emission | `radguard/src/writer/invocation.rs` | Resolve calls for both expressions and statements, then apply overload and parameter conversions. Discarding a return value does not make a bare field read a legal Java statement. |

Keep projection-specific checks (for example, the exact Parcel wire order
or a Kotlin mask bit) in their respective matchers. Add a positive fixture,
a near miss that must retain the original operation, and an execution check
for any changed evaluation order. Never count enclosing-unit compilation,
parser-only acceptance or Relink as physical direct recompilation.

## Synthetic calls in physical Java

Some DEX bridges are callable at the VM level but hidden by javac. Prefer
the original expression or callback whenever the DEX proves it. Otherwise,
for a visible synthetic accessor or lambda in the same DEX, a complete
physical Java class may contain a `// Java only: exact DEX calls` section.
Each private helper uses ordinary `MethodHandles.lookup()`, a verified
owner, name and method type, and `invokeExact`. No private lookup,
accessibility override or dependency patch is used. The Java helper keeps
the original receiver and argument order, rethrows the same exception,
and is not a member of the DEX graph. Selecting a single method or a
nested unit does not add these helpers.

The generated Java needs the original binary bridge **at runtime** and
a VM with method-handle support. Recompilation alone does not validate
runtime linkage, class-loader access, exception stack frames or Android
deployment. This is a source projection, not reconstruction of the original
static Java expression. Report the subset without these helpers separately.
None of this adds a JDK requirement to the native APK renderer.

## Optional JVM source

Set `DROIDASC_MCP_JAVA` to the Java executable and configure one trusted backend:

| Tested JDKs | Backend | Environment variable | Download from the source tree |
|---|---|---|---|
| 8, 11 | CFR 0.152 | `DROIDASC_MCP_CFR_JAR` | `node native/setup-vineflower.mjs --cfr` |
| 17, 21, 25 | Vineflower 1.12.0 | `DROIDASC_MCP_VINEFLOWER_JAR` | `node native/setup-vineflower.mjs` |

Set the variable to the SHA-256 verified path printed by the command.
Vineflower takes precedence if both variables are set. The server never downloads a backend.
Select the exact
path from apk_list_jvm_classes; continuation pages reuse the latest render
within that handle. JVM declarations do not require a JDK.

## Optional APK recompilation

From the repository root, build the release binary or set `NATIVE_BINARY`.
Set `JAVA_HOME` to a JDK, `NATIVE_ANDROID_JAR` to the SDK android.jar,
`DROIDASC_MCP_SMALI_HOME` to a distribution with dexlib2 under lib,
and `NATIVE_ASM_CP` to matching ASM and asm-commons JARs separated by
the system classpath separator. These are development dependencies only.

```sh
node native/relink.mjs app.apk 'Lexample/ScreenKt;' new-output-dir
node native/relink-smoke.mjs
```

The default unit is one physical class. Append `--enclosing` to request
an enclosing unit. Use a fresh directory. Inspect source.java, header.jar
and diagnostics.log; output.jar contains only newly compiled classes with
original JVM names restored. The temporary compiler view exposes synthetic
helpers without widening access. This is not a standalone javac result,
a rebuilt APK, or proof of equivalent runtime behavior.

`NATIVE_RELINK_RELEASE` defaults to 17. For field stores before super(),
try 25 with JDK 25 and compatible ASM. Optional `NATIVE_RELINK_LIBS`
lists original library JARs before DEX headers on the compiler classpath
to recover stripped declarations. Use matching dependencies and report
these results separately; incompatible APIs can produce invalid linkage.

For missing checked exceptions alone, prefer `NATIVE_RELINK_THROWS` over
replacing dependencies. Supply a classpath of declaration JARs; prefix a
relocated library with its added package, e.g. `vendored=/path/codec.jar`.
Only missing throws lists on existing methods matching the JVM owner, name,
descriptor and static flag are supplemented. Relocated matches require
unchanged descriptors and java.* exception types. Review the recovered
declarations in diagnostics.log; a match does not prove library version identity.

For a physical Kotlin suspend class, `NATIVE_RELINK_SUSPEND=1` enables a
separate Java compatibility projection. DexHeaders records Object-returning
Continuation methods with no DEX try blocks or declared Throws. If the only
javac errors are unreported checked exceptions inside one such method,
Relink verifies the complete JVM descriptor and emits a private generic
rethrow helper. It propagates the original exception object without converting
it into a return value. The compiler input is retained in
`output.jar.adapted.java`; `source.java` is never rewritten. This adds a
catch region and helper to the class; count it separately from direct or
symbol-only recompilation. The bridge is disabled by default.

## Supported inputs

The server reads raw DEX, direct .dex files inside ZIP/APK, resource-only archives,
binary APK manifest declarations, and DEX class additions/removals. Manifest
values are static, not effective device configuration. Archive member bytes
are returned as data_base64 with next_byte_offset and a full member digest.
DEX 041 logical entries preserve physical pool offsets. Reference results
are exact static method/field/type operands, not runtime dispatch.
APK resource tables expose configuration-specific values, not a resolved theme.
JVM inventory and declarations include physical multi-release and first-level
nested JAR entries. Signature metadata is not signature verification.
No persistent indexing, aggregate handle quota or CPU/RSS watchdog yet.

## Tests and packaging

Build the Android test APK first. The test runner uses Node.js and JDK 17
tools, including `jar` to extract `classes.dex` and `javap` to check declarations.
Set `DEX041_FIXTURES` to run the optional container tests.

```sh
gradle -p tests/fixtures/android :app:assembleDebug
node native/check.mjs tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk
```

Additional positional APKs exercise real manifests, class inventories and
identity differences. Set NATIVE_ANDROID_TOOLS to an Android SDK build-tools
directory to compare complete paginated resource ID and class descriptor
multisets to aapt2 and dexdump. This also runs `roundtrip.mjs`: javac and
D8 compile the repository's Java fixtures, then javac compiles reconstructed
source and the same driver compares execution against the originals. No
user-provided application is executed. Set NATIVE_ANDROID_JAR to an SDK
platform android.jar to also recompile all classes of the small Android
fixture (no annotation processing or execution). Set NATIVE_TEST_AAB to a bundle with a
base module for a separate protobuf manifest check. For optional paired stdio timing, run
`node native/compare.mjs BINARY PEER_PYTHON APK...` with asc_mcp installed in
the peer environment. Time columns in milliseconds are spawn-to-initialize,
load RPC, then manifest RPC. Only package identity and normalized component
kind/name multisets are compared, not every output field.
For a native-to-native class listing comparison on Linux use
`WORKER_MEMORY=1 node native/resource_bench.mjs OLD_BINARY NEW_BINARY APK classes`.
This also records each worker's peak address space and resident high-water
mark after the final page, outside the timed interval.

Run `node native/package.mjs BINARY FIXTURE_APK OUTPUT_DIR` from the source
checkout to package for the current host, verify contents and repeat stdio
and HTTP checks on the extracted binary. The fixture is not redistributed.
On a separate machine of the same platform and architecture use
`node native/verify-package.mjs OUTPUT_DIR FIXTURE_APK RECEIPT_JSON` from
the same source revision. This rechecks the archive and runs the installed
program without rebuilding it. Use a fresh output path for each receipt.
The installed-package CI job binds its receipt to the build's repository,
commit and workflow run. Build and replay attempts are recorded separately.
Wine and cross-compilation are not native Windows acceptance.

## Attribution

radguard/ contains Cargo.toml, LICENSE and src/ from
[MG1937/RadGuard](https://github.com/MG1937/radguard/tree/6535e121a5923b54111619001de7f25872575895)
under Apache-2.0. All 17 original blobs were verified against the Git tree before
modification. The downstream decompiler adds an exact-method rendering entry
point using the existing writer and annotation table. The modified DEX header
reader under src/dex/mod.rs supports the downstream 041 logical views.
The prototype builder, writer.rs and types.rs use canonical DEX parameter
descriptors rather than inserting or splitting on whitespace.
The DEX reader exposes a directory-only path which validates the original
tables, class data and static values but skips allocating render metadata.
Class pages and prefix queries share a sorted, duplicate-checked directory.
The opcode tests accept DROIDASC_TEST_DEX so the Android fixture can stand
in for the upstream sample, which is not distributed here.
The downstream Java renderer restores generic method bounds, declared
exceptions, interface defaults, varargs and static initializers. A synthetic
covariant bridge that conflicts with a concrete declaration is omitted
from class text only. Request its exact DEX descriptor for the bridge body.

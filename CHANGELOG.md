# Python changelog

Versions 0.2.3 through 0.2.5 were withdrawn. Their entries below are historical.
0.2.3 至 0.2.5 已下架，下文保留当时的变更记录。

## Earlier development notes / 早期开发记录

- Early Rust builds: add class-source and manifest resource templates,
  three prompts, literal and instruction queries and selectable member references.
  Test reconstructed Java against controlled Java and Kotlin inputs, including
  exception handlers with reused registers. Kotlin inputs still render as Java.
- Remove the Python server's JADX setup and runtime paths. DEX method callers
  requesting strict Java now receive `java_unavailable`; select `pseudocode`
  explicitly for reconstructed text. JVM source uses independent Vineflower.
- Find indexed references to an exact class or arrays of that class on opt-in,
  retaining the original DEX descriptors, dimensions and physical locations.
- Remove generated field-title annotations from advertised output schemas;
  explicit titles, tool discovery contents and validation rules remain.
- Reuse bundled schema caches on dependency versions independently verified to
  generate identical schemas; do not assume compatibility with other versions.
- Find exact call sites from a supplied declaration and optionally include
  separately marked superclass and interface candidates without changing raw operands.
- Use a single-task thread rather than a general executor in the snapshot copy and
  verification path; keep independent full-file hash checks.
- Read binary XML without importing the separate resource-table parser.
- Let `apk_list_classes` match a literal class prefix without regard to case
  when requested, preserving original class identities, origins and pages.
- Allow the offline wheelhouse builder to package exact pip constraints so an
  upgrade can retain compatible versions for the precompiled tool schemas.
- Restore default APK declaration search responses through MCP. Find exact
  member names without including substring matches, and use the returned
  candidate lookup to resolve ambiguous methods by their full descriptors.
- Extend APK class hierarchy navigation in one query with a separately opened
  platform JAR. Preserve DEX precedence and identify every supplied JAR class.
- Follow transitive JVM supertypes in an explicitly loaded JAR with physical
  class provenance, without resolving against the host or a runtime classpath.
- Avoid loading the Python ZIP reader for strictly checked classic APK
  directories in eligible Linux workers; keep the original fallback.
- Page exact whole-class Baksmali by line or Unicode code point through
  `apk_get_class_source`, using standalone Smali libraries and a JDK.
- Reuse hash-checked class Smali across line and character pages in the same
  session, without repeating Java rendering or a DEX 041 normalization view.
- Page all declared Android launcher entries with filter and alias provenance,
  including statically disabled entries and module-scoped AAB declarations.
- Summarize dense classic APK directories using the bundled extension when
  eligible, while preserving the existing checked fallback and both digests.
- Accept space-delimited field operands in flat DEX disassembly and method-body
  search. Keep the default text and canonical field selectors unchanged.
- Open exact embedded DEX in selected AAB modules, or opt in to a combined
  direct-and-embedded code scope with physical origins. Keep default AAB
  code scope, module boundaries and duplicate-class checks unchanged.
- Inspect every original Activity declaration on opt-in Manifest pages when
  names collide. Flag ambiguous alias targets without changing strict defaults.
- Copy only mutable containers from validated built-in tool output schemas
  while keeping each SDK tool's mutable schema independent.
- Join manifest intent-data references to static APK/AAB table values without
  replacing declarations or guessing runtime configuration. Keep Android 15
  URI-relative groups and resource-table provenance separate.
- Accept Windows separators for relative artifact resource selectors without
  relaxing physical ZIP entry validation.
- Find directly annotated DEX declarations across an artifact by exact annotation
  type and visibility, with parameter indices and pageable physical evidence.
- Read original DEX declaration annotations and encoded static initializers with
  typed value pages, physical offsets and exact optional member selectors.
- Navigate exact DEX method overrides and interface declaration relationships in both
  directions, with bounded pages and separate external candidates.
- Keep APK DEX queries, archive summaries, and JVM inventories usable when an optional
  `.jar`-named resource is an ordinary asset rather than a nested archive.
- Compare physical ZIP file additions, removals, content changes, and compression-only changes
  between immutable artifact handles with CRC-checked SHA-256 evidence and bounded pages.
- Read oversized APK/AAB resource strings and AAB macro text in code-point pages, with
  separate UTF-16 span pages for styled text.
- Page configured APK and AAB resource values and compound members without increasing the
  worker response cap or dropping elements at page boundaries.
- Discover APK and AAB resource symbols with package, type, and literal name-prefix filters,
  byte-bounded continuation, and exact selectors for value lookup.
- Read declared style, array, plural and attribute members in APK and AAB resource tables,
  with styleable membership and raw macro text when present in the AAB table.

- Read configured scalar values and UTF-16 styled text spans from APK and AAB
  resource tables, preserving value types and direct targets.
- Select exact APKS split paths from a complete device specification and the
  original bundletool table of contents, without extracting or installing APKs.
- Read exact JVM class declarations, including overloads and generic signatures,
  from JAR/AAR handles without a Java backend.
- Decompile an exact JVM class origin from a loaded JAR or first-level nested
  JAR using optional Vineflower, with separate class/source hashes and paged Java.
- Reverse-lookup exact DEX method, field, prototype and type references in
  dynamic instruction operands, with pageable positions and call-site argument links.
- Decode `const-method-handle` as a method or field handle in disassembly and
  allow exact `payload_at` lookup by code-unit offset.
- Optionally verify immutable APK signatures with the configured Android SDK
  apksig library, reporting checked schemes and verified signer fingerprints.
- Verify explicitly supplied APK v4 `.idsig` files and report the signature
  file's SHA-256 and size separately from the APK.
- Scan long DEX strings and repeated pattern matches to completion within the
  existing overall budget, keeping exact candidate ranges across byte-limited pages.
- Detect long JWT-shaped DEX candidates and credential assignments separated by
  Unicode whitespace without expanding the scan budget or exposing raw values by default.
- Offer a shared flat call-operand spelling for disassembly and literal
  method-body search, preserving instruction offsets and the braced default.
- Accept index-form polymorphic call text in both instruction tools while
  preserving the method descriptor and separate call-site prototype.
- Compare static DEX method instructions and exception tables across immutable revisions,
  following call-site and method-handle definitions while ignoring pool-index renumbering.
- Keep whole-APK method instruction comparison complete for large multidex inputs using
  compact temporary disk inventories with the existing disk budget.
- Compare complete class, field and method identity inventories for large multidex revisions
  without the former one-million-identity and 64 MiB in-memory limits.
- Use temporary disk inventories for artifact class listing and diff, retaining separate
  DEX/JVM and physical origins when comparing large archives.
- List and compare class origins on selected split-set handles, including DEX 041 views,
  without reopening the outer package.
- Preserve DEX 040+ identifier spaces in exact-method ASC Smali without a JVM fallback.
- Render `invoke-custom` call sites, including typed bootstrap arguments, in default method Smali on DEX 038-041 without Java.
- Expose static call-site headers and page typed `invoke-custom` arguments at their instruction offsets.
- Search decoded call-site values and page reachable dynamic graph sites apart from direct call edges.
- Compare DEX access flags, class hierarchy, annotations and encoded static field values
  without decoding method bodies. Report the changed attributes per declaration.
- Locate aligned instruction, register frame and exception region changes for an exact
  method in two DEX revisions, with separate original code-unit offsets on each side.
- Add `trace_behavior` and `compare_artifacts` prompts on existing handles,
  and allow static string-reference evidence without returning raw values.
- Continue within oversized Manifest XML lines without altering Unicode values,
  and allow an explicit worker budget for combined detailed Manifest and XML.
- Page plain or token-linked class source by Unicode code point when a single
  rendered line does not fit; preserve complete text, SHA-256 and link spans.
- Keep oversized DEX literals navigable in search, references and disassembly.
  Read complete pool strings by DEX entry/index with lossless character pages,
  and use the same identity to find exact const-string sites.
- Add an opt-in resource ID to direct ZIP path lookup for APK and AAB,
  retaining renamed paths and configuration variants without choosing a runtime value.
- Accept fully qualified resource names alongside numeric IDs in the same lookup,
  including named references preserved in AAB protobuf XML.
- Advertise the focused artifact workflow by default. The original tool catalog
  remains available with the explicit `legacy` profile, and old calls still work.
- Add a mixed DEX/JVM class inventory and a two-handle class-origin diff with
  original provenance. Comparisons do not imply bytecode or behavior equality.
- Allow explicit type-operand searches with regular expressions on raw Dalvik
  descriptors. Complete empty reference results provide a scope-specific hint.
- Use private copy-on-write archive snapshots on supported Linux filesystems,
  retaining full-content validation, logical quotas and the byte-copy fallback.
- Reuse the compact code-entry directory when opening artifact handles, retaining
  all-entry expansion limits, discovery metadata and ordinary resource readers.
- Reuse complete plain-CLI class-source snapshots across session pages in the
  existing bounded cache, retaining provenance, response limits and close cleanup.
- Reuse complete ASC metadata source and ordered token links across session pages,
  preserving Unicode code-point spans, original source hashes and page contracts.
  Render failures use the normal worker's exact error output.
- List JVM class entries from an immutable artifact handle without preparing DEX.
  Mixed archives keep the DEX default and expose a separate JVM inventory.
- Discover declared multi-release JAR variants by their logical class names,
  keeping separate physical origins and `jvm_release` in inventories and diffs.
- Read the exact first-level nested JAR class paths returned by class inventory
  through the handle resource reader, including versioned origins.
- Keep simultaneous class-source calls on their own page when a full source
  snapshot cannot be reused.
- Read source metadata from later DEX 041 logical headers, with original container
  provenance and the same checked logical views as plain source.
- Return a complete prefix and continuation for manifest component pages that
  exceed the response byte budget.
- Reuse verified structured Manifest results across continuation pages of an
  immutable artifact handle. Also reuse a complete compact APK Manifest on
  repeated first-page requests with the same limit. Both complete archive
  digests still run, and the optional compact cache is reclaimed before
  evicting handles for disk space.
- Add an opt-in compact Manifest component and permission view to
  `apk_get_manifest`, with the same provenance and bounded continuation. The
  default keeps the detailed response and XML behavior.
- Add an opt-in combined Manifest view, complete decoded XML and rendered Java
  MCP resources, and paged native-library inventory on the artifact handle.
- Attach complete decoded XML to the first compact Manifest page when it fits.
  This call can opt into up to 1 MiB of worker output; the 256 KiB default and
  independent component and XML continuation stay available.
- Add optional `--http-json-response` for large Streamable HTTP replies; SSE
  remains the default.
- Let clients explicitly omit the duplicate text copy in successful Manifest
  and resource responses while retaining the same structured output.
- Allow handle-bound ZIP and standalone DEX resource reads to request up to
  1 MiB before encoding; continuations remain bounded and the default is 128 KiB.
- Classify packaged AAR `jni/<abi>/*.so` as native entries in the generic list
  and exact read, matching the dedicated native-library inventory.
- Classify AAB bundle/native metadata and module-root Java resources in entry
  discovery and reads. Keep the bundle metadata namespace out of module selection.
- Page the union of a loaded AAB's selected modules with
  `apk_list_entries(scope="selected_modules")`; archive-wide listing stays default.
- Decode AAPT2 protobuf module manifests in AAB summaries, manifest views and
  exact resource reads, retaining unresolved resource references and raw bytes.
- Decode AAPT2 protobuf XML under AAB module `res/` on exact reads, including
  compiled `@null` attributes. Keep original bytes, ZIP CRC and byte pagination.
- Look up batches of numeric AAB resource IDs in one selected module's `resources.pb`,
  with declared names, table provenance, and no value resolution.
- Use the same lookup for APK `resources.arsc`, including references copied from
  binary XML and names shared across resource configurations.
- Include a media type and distinguish decoded XML from filename hints or
  binary fallback; large entry listings can continue within the same byte cap.
- Let handle-backed entry listings explicitly request pages up to 1 MiB and
  omit duplicate text. Filter and paginate before projecting entry metadata.
- Support the optional packaged Linux x86-64 snapshot worker on explicitly
  selected development wheels. Standard installation and Python defaults remain unchanged.
- Include the locked worker source in the canonical sdist. Build the optional
  local wheel directly from a matching sdist/wheel pair, with an explicit native
  preference that can still be overridden by `DROIDASC_MCP_SNAPSHOT_BACKEND=python`.
- In the optional worker, copy eligible large snapshots into tmpfs in two
  disjoint ranges with the existing copy slab. Retain both full digests and
  keep serial copying when the fast path is unavailable.
- Let the optional worker census larger classic ZIP directories with supported
  timestamp extras and terminal zero padding; keep the Python fallback.
- Let the optional worker use bounded cloning for eligible same-device Btrfs
  scratch directories. Verify both complete digests independently and leave
  the default scratch directory and memory limit unchanged.
- Keep AAR summary ABI counts consistent with the native-library inventory;
  accept dotted JVM class names in the dedicated JVM inventory too.
- Let `apk_get_class_source` opt in to the same paged method and field source
  links as `apk_get_class_source_metadata` without changing the plain default.
- Build compact Manifest rows directly when they can fit on one page, keeping
  the detailed sidecar format and both archive digest checks on continuations.
- Use a private, reproducible AXML 0.0.2 build for archive queries to reduce
  cold decoder startup. Keep the ASC engine's external AXML dependency unchanged.
- Reduce ZIP entry-name validation overhead without changing accepted paths or
  duplicate, encoding, and integrity checks.
- Decode unflagged ASCII ZIP entry names on the UTF-8 fast path. Preserve CP437
  for non-ASCII legacy names and strict UTF-8 for flagged names.
- Reuse unchanged AXML namespace projections, fast-path printable ASCII values,
  and load the bundled resource index from the verified equivalent JSON table.
- For large, successfully reflinked snapshots, calculate the complete source
  and clone digests concurrently. Keep both checks and the serial fallback.
- On Linux with more than one visible CPU, use the same two-way full SHA-256
  verification after copying a large artifact even when reflink is unavailable.
  With a single visible CPU, hash the first copy inline instead of waiting on
  per-chunk futures. Keep the full source reread and existing unknown-affinity path.
- After both Linux snapshot-worker pipes drain, recheck an unreaped worker
  once at 1 ms before resuming the normal supervision interval. Still wait for
  process exit and retain resource checks, output checks and cleanup.
- Sample the full Linux snapshot and archive worker process groups directly
  through procfs when its PID namespace matches. Keep the aggregate RSS limit
  and cadence; ambiguous reads and custom procfs configurations use the
  original sampler.
- Select the Manifest row schema once per view rather than once per row, and
  write archive-worker decoder diagnostics as plain stderr. Keep the structured
  warning flags and both whole-file integrity checks.
- Overlap private snapshot writes with the first SHA-256 for large artifacts,
  with one chunk in flight and a serial fallback. Keep the full source reread,
  identity checks and archive validation before publishing the handle.
- On the existing large Linux copy path, read one block ahead of the previous
  write. Keep both independent post-copy digests, a bounded handoff, and the
  serial fallback when the writer thread cannot start.
- Validate the artifact budget and module selection without importing the
  container reader on the first `load_artifact` call.
- Build MCP descriptors only for tools advertised by the active profile, and
  declare only handle and error fields in the `load_artifact` output schema.
  Keep tool dispatch and artifact responses unchanged.
- Avoid loading the archive reader in ordinary snapshot workers. Wake the
  supervisor when a worker pipe drains, while still requiring both pipes to
  finish and the worker process to exit before reporting success.

## 0.2.5

- Add explicit type-operand references with exact or literal-substring matching, and
  reuse complete selected string/type results across bounded reference pages.
- Add opt-in grouped reference pages with stable cursors, retaining every original
  evidence row. Legacy flat output and existing matching defaults remain unchanged.
- Add the opt-in `artifact` tool profile with one immutable artifact handle, lazy DEX
  preparation and focused metadata/code tools. The default profile remains `legacy`.
- Reuse the verified private archive hash during DEX preparation while preserving
  original-input identity checks. Preparation copy and retained-storage costs remain.
- Support explicit multi-module or all-module AAB DEX unions, duplicate-class rejection
  and module-specific manifest/resource routing with original provenance. Protobuf XML
  decoding and nested split reconstruction remain unsupported.
- Read DEX 041 logical headers, shared pools and instructions from original physical
  bytes without Java or JADX for core queries. Source handoff preserves original hashes;
  explicit Java source remains optional, and legacy references retain standalone
  Smali/JDK conversion.
- Validate the scoped changes through Linux/Windows source and exact-package checks,
  actual stdio/HTTP workflows and independent original-byte reference oracles. Recorded
  high-temperature preservation measurements are not a universal performance claim.

## 0.2.4

- Reuse complete selected method, field, outgoing-call and fuzzy-reference sets across
  pages, with bounded session storage, verified publication, invalidation and cleanup.
  Oversized sets and unavailable cache space retain the normal scan path.
- Return byte-bounded complete reference prefixes with exact `next_offset` continuations
  instead of requiring an oversized-page retry. `limit` remains the maximum row count.
- Reduce nullable output-schema validation overhead while preserving the accepted value
  types and supporting older Pydantic schema generation.
- Add optional compact manifest/native summaries, standalone DEX entry browsing and
  exact class/name selectors in method-tracing prompts.
- Preserve original-byte reference accuracy checks and complete-collection/concurrency
  measurements. Timing changes are workload-specific; universal startup, repeated-query
  and total-memory improvements are not claimed.

## 0.2.3

- Add checked native DEX references, declaration/string discovery, class outlines,
  hierarchy, disassembly, instruction search and bounded incoming/outgoing call graphs.
  Ship native Linux/Windows wheels with an independent Python decoder fallback.
- Accept exact class and method names in source, disassembly, reference and call-graph
  queries. Return full identities; reject ambiguous overloads and support prototype filters.
- Add literal string-reference navigation, fuzzy member filters, read/write selection,
  original instruction offsets, cross-DEX provenance and global pagination.
- Add immutable hash-bound DEX sessions, concurrent bounded queries, cancellation,
  lifecycle cleanup, optional durable indexes and actual preparation progress.
- Reduce preparation metadata and query allocations with compact class-owner dictionaries,
  bounded DEX prefetching and shared read-only native input mappings. Recheck input
  identities after the final complete hash, including path replacement.
- Add archive capability inventories, resumable resource pages, structured manifests,
  certificate inventories, revision comparison, redacted secret candidates, resource
  templates and investigation prompts. Support bare DEX and selected container DEX inputs.
- Add optional Rust ASC integration, strict DEX 041 normalization and cross-platform
  package checks for Python 3.10-3.13, including canonical-source/native-wheel identity,
  original-DEX accuracy oracles, real stdio/HTTP workflows and signing/stability fixtures.

## 0.2.2

- Bind CLI option values explicitly and terminate option parsing before reference query values.
  Queries resembling output/help flags remain query data instead of changing CLI behavior;
  ASC's matching semantics, including string/type regular expressions, are unchanged.
  The upstream pre-parser reserves the exact `--gui` query; it now returns an explicit error.
- Normalize exact method/field reference class names consistently with source queries, including
  default-package names beginning with `L`; preserve fuzzy class patterns.
- Lock development/CI to the tested Droid ASC 0.1.2.post2 engine and its dependency graph.
- Add permanent argument-boundary regressions and a default-package `Login` fixture, including
  stdio/HTTP checks for outside-root sentinel preservation and method/field query equivalence.
  Use valid cross-platform output paths and verify explicit invalid-regex errors and recovery.
- Measure request cancellation after MCP initialization, excluding server startup from the
  cancellation latency assertion without changing the worker cleanup deadlines.

## 0.2.1

- Validate WeChat 8.0.74, Taobao 10.62.0, and Douyin 39.1.0 base APKs pulled read-only
  from an Android 16 device. The corpus includes a 348 MiB, 53-DEX APK with 551,538 classes.
- Add a 50 ms aggregate process-tree RSS watchdog on top of the inherited POSIX per-process
  address-space limit. Raise the default worker-tree budget to 2 GiB for current large APKs.
- Make `psutil` a direct runtime dependency for cross-platform worker-tree accounting.

## 0.2.0

- Propagate MCP request cancellation into queue waits, shared-snapshot waits, and active ASC
  workers. Cancellation tears down the supervised process tree and the same session remains usable.
- Add a configurable 1 GiB worker memory ceiling. Windows enforces it across the Job Object;
  POSIX workers apply an inherited `RLIMIT_AS` before importing Droid ASC.
- Add repeatable corpus and concurrent stability checks, plus native Linux/Windows stability CI.
- Validate all six operations against four open-source APKs pulled read-only from an Android 16
  device, covering large, five-DEX, Kotlin, Flutter/obfuscated, and native-library packages.

## 0.1.2

- Add native Windows and Linux Python 3.10-3.13 acceptance, using an original source-built APK
  for all six tools over both transports and after sdist/wheel installation.
- Replace Windows taskkill cleanup with a kill-on-close Job Object and a startup handshake;
  the CLI cannot start before assignment. Failed Job setup stops the waiting worker.
- Test orphan/grandchild cleanup, successful and failed operation cleanup, reader termination,
  startup failure paths, and repeated-operation resource release. Strict CI rejects skipped tests.
- Explicitly depend on the tested Windows-only pywin32 version; include the new worker modules
  in Python distributions. Reader-construction failure now also releases the worker and pipes.
- Build distributions once in CI and validate the same artifacts on Linux and Windows before
  publishing them to GitHub Releases. Add version-pinned installation commands for both platforms.

## 0.1.1

- Bound stdout/stderr capture during execution and propagate stream-reader failures. Recheck
  reader results at completion so late overflow cannot masquerade as a successful partial result.
- Clean up POSIX process groups after the leader exits, and bound queue and process waits.
- Run APK metadata inspection and hashing in a supervised worker.
- Cache decoded, sorted snapshots once. Account for Python string and tuple storage, coalesce
  identical concurrent queries, and let unrelated queries run up to the configured concurrency.
- Add response byte budgeting and `next_offset` (null at end). Fix `Login`-style class descriptors.
- Add real-process and loopback HTTP tests, optional local APK tests, and sdist/wheel acceptance.
- Ship complete test fixtures, Chinese documentation, validation notes, and the dependency lock.
- Declare Linux as the validated platform. Windows cleanup and immediate cancellation remain
  unverified/unsupported; snapshots are not immutable content-addressed evidence.

## 0.1.0

- Initial six-tool CLI adapter with stdio/Streamable HTTP transports and allowed APK roots.

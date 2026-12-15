# Competitor API Source Audit

Baseline: aimardcr/asc-mcp commit `848c711f1d80a1c2577283f1fa5f475ff734aa40`,
rechecked against GitHub main on 2026-10-24. This is a functional workflow map,
not a drop-in API-name compatibility promise or a blanket performance claim.

Read the actual [server](https://github.com/aimardcr/asc-mcp/blob/848c711f1d80a1c2577283f1fa5f475ff734aa40/asc_mcp/server.py),
[service](https://github.com/aimardcr/asc-mcp/blob/848c711f1d80a1c2577283f1fa5f475ff734aa40/asc_mcp/service.py),
[session registry](https://github.com/aimardcr/asc-mcp/blob/848c711f1d80a1c2577283f1fa5f475ff734aa40/asc_mcp/sessions.py)
and DEX container/artifact-handler implementation, rather than deriving coverage from README names.
All public tools, resource templates, prompts and non-context parameter names are recorded below.
`scripts/audit_competitor.py artifacts/aimard-asc-mcp` checks this table against its Python AST
and commit, failing on missing, extra, duplicate or changed parameter entries. This inventory
check is not a substitute for the behavioral tests linked in each row.

## Complete Public Surface

| Kind | Competitor name | Parameters excluding ctx | Our equivalent workflow | Behavioral evidence |
| --- | --- | --- | --- | --- |
| tool | `load_artifact` | `path` | Opens one immutable handle for metadata and code, returning the original SHA-256 and capabilities. Code preparation is lazy. Unreleased default discovery is the artifact profile; legacy calls are retained. | tests/test_analysis_sessions.py; tests/test_integration.py |
| tool | `close_artifact` | `analysis_id` | Releases private storage after active queries finish. Stateless archive inventory does not require a handle. | tests/test_sessions.py; tests/test_integration.py |
| tool | `server_status` | `` | asc_ping reports effective roots, process/session limits, configured `max_parallel`, open_count, active_queries and opening_count. Capacity is supervised fresh workers, not a resident process pool. | tests/test_server.py; tests/test_sessions.py; tests/test_integration.py |
| tool | `apk_get_summary` | `analysis_id` | Returns hash/size, capabilities, selected DEX, entry count, bounded native ABIs and compact manifest package/version/SDK declarations for a handle. For standalone DEX, includes the original filename and DEX inventory without preparing bytecode, has no Manifest, and declares `native_scope=not_archive`. AAR native totals include `jni/<abi>/*.so`. AAB defaults to base; explicit module lists or * select a union with per-module manifests and shared budget. asc_inspect_artifact(include_summary=true) is the stateless archive counterpart. | tests/test_artifact_summary.py; tests/test_raw_dex_entries.py; tests/test_aar_archive_navigation.py; tests/test_aab_modules.py; tests/test_integration.py |
| tool | `apk_get_manifest` | `analysis_id,include_xml` | `view=combined` returns detailed components with XML when it fits. `view=compact, include_xml=true` does the same for compact components and allows an explicit first-page worker budget up to 1 MiB, subject to server limits. Both retain separately pageable XML and components. AAB module AAPT2 protobuf manifests retain module and original-entry provenance, without resolving external resource references. Preserve declared versus effective permissions. | tests/test_compact_manifest.py; tests/test_artifact_archive_views.py; tests/test_aab_proto_manifest.py; tests/test_archive.py; tests/test_integration.py |
| tool | `apk_list_classes` | `analysis_id,prefix,query,cursor,limit` | Focused tool takes the same immutable handle. Default `auto` uses DEX when present. Explicit `class_scope=all` lists both kinds and preserves same-named classes at separate origins; `jvm` limits the list to JVM entries. JVM literal queries accept dotted class names and retain each physical origin of a declared multi-release JAR. | tests/test_structure.py; tests/test_analysis_sessions.py; tests/test_mixed_class_inventory.py; tests/test_jvm_release_inventory.py |
| tool | `apk_get_class_outline` | `analysis_id,class_name` | DEX `get_class_outline`: flags/superclass, paged interfaces, fields with types/storage and methods with complete identities/flags/code/dispatch. For JVM classes the separate `apk_get_jvm_class_outline` reads exact physical declarations without Java; the pinned peer's endpoint requires DEX. | tests/test_structure.py; tests/test_jvm_class_outline.py; tests/test_integration.py |
| tool | `apk_get_class_source` | `analysis_id,class_name` | Plain rendering remains the default. `include_member_references=true` uses the same byte-adaptive pages as `apk_get_class_source_metadata`: complete source lines and original ASC token links, global code-point spans and a whole-source hash. Follow `next_offset` when pages shorten. Source links are not instruction xrefs. | tests/test_focused_tools.py; tests/test_structure.py; tests/test_source_metadata_pages.py; tests/test_integration.py |
| tool | `apk_find_method_references` | `analysis_id,class_name,method_name,fuzzy_class,exact_name,descriptor,cursor,limit` | Exact queries accept a full identity or owner/name/prototype, including operands without supplied definitions. search_refs(kind=method) scans a fuzzy owner/name union once, with optional exact prototype, omitted name, case mode and global pagination. | tests/test_method_selection.py; tests/test_native_dex.py; tests/test_integration.py |
| tool | `apk_find_field_references` | `analysis_id,class_name,field_name,fuzzy_class,exact_name,field_type,cursor,limit` | Exact queries accept a full class->name:type or owner/name/type and preserve read/write filters and checked instruction sites; search_refs(kind=field) supports broader owner/name/type filtering in one pass. | tests/test_focused_tools.py; tests/test_native_dex.py; tests/test_integration.py |
| tool | `apk_find_type_instructions` | `analysis_id,type_name,cursor,limit` | Scans explicit type operands without an index. Exact and literal substring support normalized dotted names; opt-in regex searches raw Dalvik descriptors without rewriting dots. Legacy instruction is broader and includes member and catch types. | tests/test_type_operands.py; tests/test_xref_index.py; tests/test_integration.py |
| tool | `apk_find_string_references` | `analysis_id,value,cursor,limit` | find_string_refs(value=literal) accepts a discovered string unchanged and returns checked const-string/jumbo sites, global pagination and explicit case mode. Legacy find_refs retains its regex semantics. get_string_constants provides class-scoped use sites; pool search alone is not a use-site claim. Included in consolidated v0.2.3; original v0.2.4 acceptance remains historical evidence. | tests/test_string_refs.py; tests/test_structure.py; tests/test_integration.py; scripts/verify_string_references.py |
| tool | `apk_search_members` | `analysis_id,kind,query,cursor,limit` | Focused discovery defaults to a case-insensitive name substring, and can opt into exact name or descriptor matching. An `ambiguous_method` reply supplies a DEX-entry-specific exact lookup; every result preserves the full identity and can be used with descriptor-based method tools. The generic legacy search retains its descriptor default. | tests/test_exact_member_names.py; tests/test_structure.py; tests/test_xref_index.py; artifacts/member-search-rc3-20261202/installed-termux-members.json |
| tool | `apk_search_strings` | `analysis_id,query,cursor,limit` | search_strings(value=query,case_sensitive=false), with original DEX entry/string index. Values too large for a response row keep an exact pointer for `apk_read_dex_string` or `apk_find_string_references`; ordinary values stay inline. | tests/test_structure.py; tests/test_native_string_values.py; artifacts/dex-string-parity-20261201/ |
| tool | `apk_get_string_constants` | `analysis_id,class_name` | get_string_constants exact class, all const-string/jumbo instructions and decoded Unicode/empty values, method identity and code-unit offsets. | tests/test_structure.py; tests/test_dex_container.py; tests/test_integration.py |
| tool | `apk_search_method_bodies` | `analysis_id,query,cursor,limit` | Searches rendered DAD opcode/operand text, not source or symbolic resolution. `numeric_literal_format=decimal` selects decimal immediates; `operand_text_format=flat` accepts the peer's ordinary call and filled-array register spelling, inter-parameter spaces, and numeric index text for both polymorphic opcodes. Flat polymorphic rows also retain the declared method and separate call-site prototype. Use the same options in disassembly. Large payloads are checked against the full rendering. | tests/test_structure.py; tests/test_instruction_payloads.py; tests/test_integration.py; artifacts/register-list-parity-20261201/; artifacts/polymorphic-operand-parity-20261201/ |
| tool | `apk_disassemble_method` | `analysis_id,class_name,method_name,descriptor` | Exact selectors preserve overloads and literal DEX 040+ spaces. `numeric_literal_format=decimal` is opt-in. Code-unit offsets let `payload_at` page array/switch operands and typed `invoke-custom` arguments, including nested values. Call-site headers expose the static bootstrap, invoked name and prototype without claiming runtime target resolution. Exact-method Smali renders the call sites without Java. | tests/test_method_selection.py; tests/test_call_site_payloads.py; tests/test_exact_smali_call_sites.py; tests/test_structure.py; tests/test_instruction_payloads.py; tests/test_integration.py |
| tool | `apk_get_class_hierarchy` | `analysis_id,class_name` | get_class_hierarchy reports superclass chain, direct interfaces/subclasses/implementors, external definitions and cycle diagnostics. | tests/test_structure.py; tests/test_integration.py |
| tool | `apk_get_call_graph` | `analysis_id,class_name,method_name,descriptor,depth` | Exact selectors reject ambiguous names. All directions and depth 1-5 include the peer's 1-3. Bounded graphs keep offsets and expansion diagnostics; `graph_format=paged` streams declared call edges and distances. `graph_format=dynamic` separately pages reachable unresolved sites with static `invoke-custom` definitions, never as traversal edges. | tests/test_method_selection.py; tests/test_call_graph.py; tests/test_native_graph.py; tests/test_call_site_navigation.py |
| tool | `apk_list_entries` | `analysis_id,kind,cursor,limit` | Category/prefix/offset/limit on archives and standalone DEX. `kind=dex` includes analyzable non-AAB root members such as `feature.dex` without treating nested assets/resources as prepared code. Optional `response_byte_limit` requests up to 1 MiB; pages keep whole rows and a progressing `next_offset`. `structured_only` omits duplicate text. AAR `jni/<abi>/*.so` uses `kind=native`. AAB preserves physical/module provenance and `scope=selected_modules`. Raw DEX does not claim ZIP CRC or format validation. | tests/test_archive_entry_pages.py; tests/test_aar_archive_navigation.py; tests/test_aab_origin_metadata.py; tests/test_aab_selected_entry_pages.py; tests/test_raw_dex_entries.py |
| tool | `apk_get_resource_content` | `analysis_id,path,max_bytes` | Handle-backed ZIP and standalone DEX reads default to 128 KiB and accept up to 1 MiB before encoding; `next_byte_offset` can reconstruct larger content. Exact first-level nested JAR class paths such as `classes.jar!/p/C.class` can be copied from `apk_list_classes`; literal outer ZIP entries take precedence. AAB module `res/` XML uses the AAPT2 protobuf decoder, with literal `@null` and original-byte reads. `mime_type_source` distinguishes decoded XML, filename guesses and binary fallback. ZIP decoding and CRC status are separate; standalone DEX returns original bytes without a ZIP CRC claim. Stateless reads retain their 128 KiB maximum and do not open nested JARs. | tests/test_resource_wire.py; tests/test_archive_resource_budget.py; tests/test_aab_proto_manifest.py; tests/test_raw_dex_entries.py; tests/test_nested_jvm_resource.py; tests/test_integration.py |
| tool | `apk_list_native_libraries` | `analysis_id` | Focused artifact-handle inventory with ABI/name/path, original and compressed sizes, byte-bounded pages, AAR JNI placement and selected AAB module scope. Archive inventory, not native-code disassembly. | tests/test_aar_archive_navigation.py; tests/test_artifact_archive_views.py; tests/test_archive.py |
| tool | `apk_get_signing_info` | `analysis_id` | Both product inventory entry points report v1/v2/v3/v3.1 certificate metadata with scheme provenance. The handle tool supports `verify=true` with a configured Android SDK apksig JAR, including an explicit `v4_signature_path` for external `.idsig` files. It binds both input hashes and distinguishes protected-content verification, failure and indeterminate results. Defaults and stateless inventory remain metadata-only; no publisher-trust claim. The pinned peer exposes certificate inventory only. | tests/test_signing.py; scripts/verify_signing.py; artifacts/apk-signature-verification-20261201/; artifacts/apk-v4-verification-20261201/ |
| tool | `apk_scan_secrets` | `analysis_id,include_values,limit` | asc_secret_candidates covers the competitor's five pattern families plus GitHub tokens. Version 3 removes the JWT segment ceilings and matches assignment whitespace using Unicode semantics, within the same overall scan budget. The tool keeps default redaction, explicit value opt-in, paged fingerprints and source locations. Neither validity nor use at runtime is inferred. | tests/test_review.py; tests/test_structure.py; tests/test_integration.py; artifacts/dex-candidate-pattern-parity-20261201/ |
| tool | `apk_diff` | `left_analysis_id,right_analysis_id` | `view=identities` compares names by bytecode kind, separates moved classes from genuine additions/removals, and pages origin changes. The default `view=origins` still compares physical DEX/JVM origins. Use `asc_diff_dex_sessions` for DEX member identities or opt-in static method instruction comparison. Neither proves unchanged behavior. | tests/test_mixed_class_inventory.py; tests/test_review.py |
| resource | `artifact://{analysis_id}/manifest.xml` | `analysis_id` | `droidasc://analysis/{analysis_id}/manifest.xml{?module,response_byte_limit}` returns complete decoded `application/xml`, independently of the JSON line page limit. An explicit encoded-response budget can exceed the 256 KiB default, subject to the configured worker maximum. Supports AAPT2 protobuf module manifests and preserves XML text. The JSON path keeps line pagination and provenance. | tests/test_typed_resources.py; tests/test_aab_proto_manifest.py; tests/test_integration.py |
| resource | `artifact://{analysis_id}/class/{class_name}` | `analysis_id,class_name` | `droidasc://analysis/{analysis_id}/class.java{?class_name,response_byte_limit}` returns complete rendered `text/x-java-source`, independently of JSON line count, with the same opt-in worker response budget. This is DEX decompilation, not JVM `.class` decompilation. | tests/test_typed_resources.py; tests/test_integration.py |
| prompt | `artifact_triage` | `analysis_id` | Starts from an existing handle. Follows a redacted DEX candidate by entry/index to instruction sites without returning the raw string. `triage_apk` remains available for paths. | tests/test_tool_profiles.py; artifacts/client-workflow-parity-20261201/ |
| prompt | `trace_behavior` | `analysis_id,class_name,method_name` | The default artifact profile accepts the same required arguments and an optional exact `descriptor`. The output gives a copyable selector and distinguishes source and instruction evidence. `trace_exact_method` remains available. | tests/test_tool_profiles.py; artifacts/client-workflow-parity-20261201/ |
| prompt | `compare_artifacts` | `left_analysis_id,right_analysis_id` | The default artifact profile accepts both existing handles, with a direct logical-class diff selector and separate declaration/body/manifest/resource/signing follow-up. `compare_versions` remains available. | tests/test_tool_profiles.py; artifacts/client-workflow-parity-20261201/ |

## Parameter And Format Rules

- The peer's field operands use a space before the type, for example
  `Lfixture/Target;->value I`. Product `operand_text_format=flat` now renders
  and searches that spelling. Default text keeps the colon, and typed field
  queries and code-unit offsets are unchanged.
- The pinned comparator traverses `.dex` members including a DEX within a
  selected AAB module's assets. Product supports either an exact, independently
  hashed child or `load_artifact(include_embedded_dex=true)` for combined
  discovery, queries and class comparisons. Default AAB direct-code queries
  are unchanged; opt-in retains module scope and original physical provenance.
- On the same WeChat 8.0.74 sample, pinned aimard and the opted product both
  preserve 2,273 application component declarations with three duplicate
  Activity names. Aimard groups the rows by kind. Product
  `apk_get_manifest(allow_ambiguous_activities=True)` preserves original
  component order and source indices, marks the six duplicates, and does not
  choose a target for an alias facing multiple Activity declarations. The
  default strict view still rejects that manifest. This is static inventory,
  not Android runtime component resolution.
- `apk_find_dynamic_references` adds exact reverse lookup of static handles,
  call-site arguments and prototypes outside the ordinary direct call and field-access
  results. The pinned peer has no separate dynamic operand reference query. Existing
  direct call and field-access semantics remain unchanged.
- Competitor cursor strings encode integer offsets; our default flat next_offset is an integer.
  B2 development adds opt-in grouped instruction references with session/query/preparation-bound,
  versioned next_cursor tokens. Limit counts caller groups; total and offsets still count sites.
  Caller grouping adapts `AscHandler.findrefs_structured` from the pinned comparator with attribution
  in NOTICE. Evidence remains complete and ordered, including a caller spanning byte-bounded pages.
  Target indices reference a first-appearance-ordered matches table; target_field and optional
  offset_unit in each group restore the original flat fields without repeated target strings.
  Default page sizes differ; compare full collections rather than page limits or tool counts alone.
- Our DEX worker also caps encoded responses at 256 KiB. Method/field references, outgoing
  calls and fuzzy member-reference queries return a complete prefix when the requested
  maximum row count would exceed that cap. page_limited_by=response_bytes explains a short
  page; next_offset advances by the actual row count, not the requested limit. No site is
  discarded. Unpageable rows/metadata and other oversized operations still return
  response_limit. The complete-reference verifier checks adaptive continuations, encoded
  byte bounds and the remaining explicit-error recovery path independently.
- B1 development adds the same bounded prefix/continuation and selected-result cache to
  literal string references and explicit type operands. New page offsets reuse fitting
  complete sets; quota-unavailable/oversized sets fall back to scanning. Cache identity
  retains selector and match mode. No new performance or release acceptance is implied.
- Current development also applies byte-bounded prefixes to flat DEX declaration,
  hierarchy, string discovery and instruction lists. Large payload operands and
  DEX literals keep exact follow-up selectors for their paged content. This
  does not enable grouped references on those tools or promise that every other
  oversized row can be decomposed.
- Our empty member queries enumerate declarations; the competitor rejects them. Empty class
  queries use list_classes; an empty
  string/body search is intentionally rejected rather than returning every pool/instruction row.
- Method/field exact_name=false and fuzzy_class workflows use the single-pass `search_refs`
  union, including omitted member names and exact prototype/type filtering. Exact incoming
  references accept a complete identity, including a split owner/name/prototype or
  owner/name/type, even if the target is absent from the input. A method selector without
  a prototype still requires a unique declared definition. Fuzzy results retain exact
  per-site identities.
- Competitor evidence offsets are caller-relative **bytes**; ours are **16-bit code units**.
  Multiply ours by two only when comparing the same instruction stream. Source token spans
  are Unicode code points; resource offsets are bytes. None is an absolute DEX file address.
- Both implementations inventory JVM classes and nested APKs. The product additionally
  opens one explicitly selected APK from an APKS/XAPK handle for ordinary APK analysis.
  It can also jointly analyze DEX from explicitly selected APKs in one code-only handle;
  the pinned peer did not expose this handoff on the tested APKS. The product can also
  select exact paths with `apk_select_device_splits` using the APKS TOC and bundletool's
  device matching, without assembling or installing an app. `apk_get_jvm_class_source`
  decompiles the exact physical JVM class in a JAR or first-level nested JAR using
  configured JADX. The pinned peer's class source endpoint requires DEX.
  Our first-level nested JAR inventory is bounded and rejects invalid,
  duplicate or unsafe paths instead of silently accepting ambiguous evidence.
- DEX 041 supports one or multiple logical files and shared physical string data through a
  strict validator and version-pinned dexlib2 normalization. Original hashes/header offsets
  and normalized-byte hashes are distinct. Normalized files share a total input byte limit
  and at most twice their source container size; imports are temporary and disk-reserved.
  [DEX format](https://source.android.com/docs/core/runtime/dex-format).
- Existing original-DEX strict checksum/table/class-count validation remains active. Normalization
  does not silently repair a malformed original container. Missing Java is an explicit backend error.
- Optional Rust remains an independently limited APK backend. No automatic fallback can silently
  change query semantics. Immutable sessions, cancellation, memory/output/disk limits and cache
  identity checks are retained rather than copied from the competitor's weaker boundaries.

## Acceptance Status

The 2026-10-27 B1 development work keeps legacy broad type relations intact and introduces
operand-only scans plus complete selected-set reuse for operands/strings. Current execution
and evidence are recorded at the top of GOAL_02X.md. Neither the historical releases below
nor passing fixture transports close the new large-input/performance/package gates.

Fresh Douyin full-collection verification additionally exposes a comparator string false
positive: it reports a `const-string` at byte offset 600 of a method whose instruction
stream is only 598 bytes. Original-byte decoding ends with `return-void` at offset 596.
The comparator's 16-byte instruction buckets and prefix-only range verification admit
bytes beyond that method's code; its current locator does not retain/check each code end.
Both comparator string collections contain the same one extra site. Product string
collections contain all 4778 original sites and operand collections all 115306 sites,
with zero missing/extra sites; comparator operand collections also match. The combined
verification remains failed, not relabeled as parity or used for an equal-correctness
concurrent speedup claim. Evidence: `artifacts/competitor-gap-b1-20261027/candidate/`
`douyin-operands-blocks-verified-2400s.json` and `douyin-comparator-extra-string.json`.

The subsequent full-concurrency/bounded-graph harness increment verifies all 72 complete
product collections over two/four CPUs and all 24 measured product graphs. Twelve of 72
comparator collections retain the Taobao-field 97-extra-site failure; four-CPU Douyin
repeated complete concurrency remains slower. Comparator graphs time out around the
enforced 30-second budget, without an equal successful graph for a speed comparison.
All product graphs explicitly report output-byte truncation. Fresh original-byte full-index
replay plus independent emitted-site decoding do not establish independent full-graph
completeness. The focused harness gate passes 110 cases with zero skips; inventory audit
still matches 25 tools, two resources, three prompts and 87 parameters. See
artifacts/graph-concurrent-20261024/summary.json and STARTUP_STORAGE_EXPERIMENTS.md.
This is not a production performance fix, full behavioral closure or release approval.

The latest adaptive reference-page increment passes 288 focused tests, zero skips, with
52 deliberately deselected integration cases. Both transports collect all 2000 generated
DEX call sites twice without failed-page retries. Fresh independent original-byte checks
accept all 98581 selected sites/148 pages and 36 product collection replays; all 36 frozen
before/after complete collections also match accepted current responses. The same six
competitor Taobao-field replays retain 97 extra sites each. Fresh latency effects remain
mixed: Taobao/Douyin method repeats, Taobao complete-method startup and WeChat field
startup still lose. See artifacts/adaptive-reference-pages-20261024/accepted/summary.json
and STARTUP_STORAGE_EXPERIMENTS.md. The public inventory audit still matches the pinned
25 tools, two resources, three prompts and 87 parameters, but broader behavioral closure
and new full cross-platform/package gates remain open. Subsequent paragraphs retain the
earlier candidate history, not acceptance for the latest runtime.

The development-branch compact-summary and direct trace-prompt additions pass the local
1213-test source suite on Linux Python 3.13, including real stdio/HTTP handoff and error
recovery. scripts/verify_artifact_summary.py compares real-MCP summary fields with the
pinned competitor and original ZIP/hash evidence on the private large-APK corpus.
These additions are separate from the frozen, published v0.2.3 acceptance. The subsequent
workflow/raw-DEX candidate e3f381927c98976d4b2052ec29e0d86136e47c48 passes CI
39967501671: all 25 jobs, Linux/Windows Python 3.10-3.13, 1264 source tests per cell
with zero failures/errors/skips, and the same count for each canonical-sdist/native-wheel
installation. Downloaded package/source identity and signing variants are checked separately.
The exact Linux wheel also independently verifies all 884805 original class/owner identities
and snapshot bytes across the three private APKs, plus every selected Taobao method/field
reference row and diagnostic over three rounds. Receipts are under
artifacts/workflow-entry-ci-39967501671. These are candidate gates, not release approval or
evidence of universal workflow/performance superiority.

The later real-stdio complete-reference exercise verifies all ordered method/field sites
for two selected identities across Taobao, WeChat and Douyin, including adaptive recovery
from response_limit, every successful continuation and scanner diagnostics. Independent
original DEX enumeration prevents the oracle from inheriting a missing source entry.
The final three receipts cover 98581 rows and 200 successful pages, with immutable
input/runtime/oracle identity and temporary cleanup; see VALIDATION.md. This is not a
full collection-latency comparison or all-query coverage. Before selected-set reuse,
exact-page caches retained offset/limit in their keys and each unseen page rescanned
the input; the separate complete-collection baseline below measures that amplification.

The 2026-10-24 development implementation now adds complete selected-set reuse across
reference page offsets, within the existing global session disk budget. Exact-page reuse
remains separate. The six cached-versus-uncached selector regressions compare whole
responses, including named-method selection metadata and declared-target resolution;
real stdio/HTTP reference/fuzzy pagination and concurrent/cancellation/quota/invalidation
regressions also pass. The focused selection has 196 passing tests, zero skips and 56
intentional other-integration deselections. Fresh large-input measurements and independent
accuracy must use this new runtime; the earlier baseline/prototype and e3f3819 CI results
remain historical rather than new release approval. See STARTUP_STORAGE_EXPERIMENTS.md.
The final selected-cache corpus verifies 98581 original-byte sites/200 real-MCP pages
and 36 product collection replays, with 36 matched timing trials. In that run, selected
first complete query medians favor the product, but all three repeat medians and
Taobao/WeChat startup-to-complete still lose. The six competitor Taobao field replays
retain the 97-extra-site failure. Full evidence and exact scope are bound in
artifacts/selected-reference-cache-20261024/bounded-retry/summary.json.

The subsequent output-schema increment keeps every runtime contract and result field,
using equivalent primitive type arrays to reduce nullable-field client validation.
All generated primitive unions retain the original validation outcomes; constrained
branches and other schema structure remain unchanged. Its focused gate passes 203 tests,
zero skips, with 52 deliberate deselections. Fresh original-byte checks pass all 98581
sites/200 pages; all 36 product collection replays pass in 36 new matched timing trials.
The comparator's six Taobao field replays still fail with 97 extra sites each. The
separate frozen-source before/after trial has 36 complete responses matching independent
current acceptance. In the fresh comparator batch all three first complete method query
and method startup medians favor the product, but all three complete method repeats
and WeChat field startup remain slower. Exact scope, timings and resources are in
STARTUP_STORAGE_EXPERIMENTS.md and
artifacts/selected-reference-cache-20261024/schema-types/summary.json. These results do
not establish all-query superiority or replace the remaining cross-platform/package gate.

The earlier complete-collection baseline pilot measures the original paging deficit: all selected method sites
match the independent original-byte scanner across the three large APKs, while complete
product pagination was substantially slower than the pinned competitor. All second full
collections also missed the then-current exact-page LRU. The Taobao competitor field collection
fails independent parity with 97 extra sites (429 versus 332). Androguard verifies that five
listed examples lie beyond their named caller's instruction stream; InsnLocator's bucket
association tracks starts but lacks precise method-end checks. WeChat/Douyin method and
field collections pass full parity for both implementations. The failed Taobao field receipt
is retained rather than labelled a passing timing comparison. See the complete-collection
baseline in STARTUP_STORAGE_EXPERIMENTS.md; these one-round pilots are not final gates.

The 2026-10-23 parameter exercise reads the pinned server's forwarding of `fuzzy_class`,
`exact_name`, `descriptor`/`field_type`, `cursor` and `limit` and checks the corresponding
selectors over both real transports. `test_native_fuzzy_references_without_java` now
checks all four exact/fuzzy owner/name combinations against exact-site responses for
both `pick` overloads and both `value:I`/`value:J` fields. It also checks omitted names,
case-sensitive misses, prefix-plus-substring class selection, complete one-row pagination
and beyond-end pages. This exercises combinations rather than counting parameter names.

`test_resource_content_continuation_over_transport` follows an inventory `next_offset`
to a path containing spaces and a plus sign, then follows nine `next_byte_offset` values
to reconstruct all 1,048,832 original binary bytes. Every page is bounded and hash-bound;
EOF, invalid-offset recovery, no retained session and unchanged input are checked. This
exercises the documented paged alternative to the competitor's larger single response,
not a same-call `max_bytes` compatibility claim. The four targeted stdio/HTTP cases pass,
zero skips: `artifacts/startup-next-20261023/workflow-parameters-targeted-fixed.xml`.
The initial resource-test failure was an incorrect test assumption about inventory order;
the final test follows the returned cursor instead. No runtime change was required.

Further source inspection of `service.py:list_entries/resource_content` identified an
actual standalone-DEX gap, not covered by archive-only equivalence. The candidate now
routes those two entry operations through the existing supervised worker and original
before/after file identity/hash checks. The file read is bounded to a page plus one
sentinel byte; inventory does not normalize 041 or validate code. Missing names,
unsafe paths, unsupported archive capabilities, invalid page selectors and changed inputs
fail explicitly. ZIP CRC fields are absent for a raw file. `asc_inspect_artifact` and archive
session loading retain their existing archive policy; raw analysis still opens DEX paths.
The targeted entry/archive/container/schema/real-transport selection passes 178 cases,
zero skips and 56 deliberate transport deselections:
`artifacts/startup-next-20261023/raw-dex-targeted-zero-skips.xml`.
The full current Linux Python 3.13 suite subsequently passes 1262 cases in 212.53 seconds,
zero failures/errors/skips: `artifacts/startup-next-20261023/source-full-raw-dex-entry.xml`.
Windows and canonical-package gates for this new runtime are separate from that local result.

`test_complete_investigation_handoffs_without_java[stdio/http]` exercises one connected
investigation, rather than independent calls with every descriptor hard-coded: capability
selection, manifest component to dotted class search, paginated outline to exact method,
disassembly/default Smali, outgoing operands to incoming/fuzzy references, discovered field
identity to field sites, constants/string/body search, hierarchy, bounded graph expansion,
class/manifest resources, native inventory, asset reads, signing, redacted secrets, revision
comparison, prompts, missing-method recovery and session/resource cleanup. Both transports
passed locally on 2026-10-22 with Java deliberately invalid and JADX/dexlib configuration unset.
The fixtures are assembled before disabling Java; fixture generation is not a runtime dependency.
That targeted receipt alone was not release approval. The subsequently withdrawn v0.2.5 passed all 17 CI
jobs on commit 1b25267d2f123b03d722509f56425da347031818, including both transports,
1096 tests per OS/Python cell without skips, and canonical-package acceptance. The next
input-integrity increment requires its own final-commit gates.

This matrix describes implemented equivalents and intentional interface differences. The release
authority is a fresh feature-frozen Linux/Windows matrix, real stdio/HTTP tests, independent signing
variants, stability checks and clean sdist/wheel installations. Receipts for the withdrawn original v0.3.0 do not
approve this candidate. See VALIDATION.md for the final commit/run-specific gate receipt.
Historical cold-reference timings do not describe this candidate's native scanner. Refresh the
same-condition runtime and independent accuracy receipts before claiming a performance advantage;
functional coverage must not be advertised as universal superiority.

Performance attribution also requires reading the execution topology. The pinned runtime's
outer ProcessPoolExecutor passes worker_count through server.py:_run to the artifact handler;
_for_each_findrefs creates an additional ProcessPoolExecutor with the same max_workers.
Matching the worker setting alone is not a total CPU ceiling. The current comparison harness
applies the same inherited logical-CPU affinity before either server imports, then verifies
owned descendants after transport startup. Old reports without cpu_budget_version=1 remain
configuration-matched historical evidence, not strict aggregate CPU-budget evidence. This
correction concerns benchmark resources, not a missing tool or a changed query contract.

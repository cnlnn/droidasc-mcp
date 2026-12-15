# DroidASC MCP 0.2.x: Python reference

[简体中文](python.zh-CN.md) · [Rust 1.0 guide](https://github.com/cnlnn/droidasc-mcp/blob/main/README.md)

This reference covers the Python source tree, including unreleased changes. It is not an API list for v0.2.2. Releases v0.2.3 through v0.2.5 have been withdrawn.

## Quick Start

With no tool profile configured, call `load_artifact(path)`, inspect the returned
capabilities, then pass its `analysis_id` to `apk_get_summary`, `apk_get_manifest`,
or the focused code tools. Use `asc_ping` if you are unsure of the allowed paths,
and call `close_artifact` when finished.

## Legacy Tools

These calls remain supported. Set `DROIDASC_MCP_TOOL_PROFILE=legacy` if a
client relies on the original tool catalog.

| Tool | Purpose |
| --- | --- |
| `asc_ping` | Show adapter/engine versions and effective runtime limits |
| `asc_apk_info` | Return size, SHA-256, manifest presence, and DEX entries |
| `asc_list_apk_entries` | Page archive contents or inventory a standalone DEX file |
| `asc_read_apk_entry` | Read bounded archive/DEX bytes and decode binary XML |
| `asc_manifest_summary` | Page structured components, filters and permission provenance |
| `asc_signing_inventory` | Inspect signature-container presence and certificate fingerprints, without signature verification |
| `asc_inspect_artifact` | Page container capabilities; optional compact manifest/native summary |
| `asc_open_artifact_session` | Snapshot selected container DEX into the existing session workflow |
| `asc_diff_dex_sessions` | Compare declaration identities, attributes, or static method code between hash-bound revisions |
| `asc_secret_candidates` | Search fixed DEX string patterns with redacted source locations |
| `asc_get_manifest` | Decode `AndroidManifest.xml` with line pagination |
| `asc_list_classes` | List class descriptors with prefix filtering and pagination |
| `asc_get_class_source` | Decompile one class with line pagination |
| `asc_find_refs` | Find string/type/method/field references; direct hierarchy queries |
| `asc_analyze_dex` | Analyze a bare DEX or explicit DEX set with source hashes |
| `asc_open_dex_session` | Snapshot validated DEX inputs into an immutable bounded session |
| `asc_query_dex_session` | Query that session with the original hashes and DEX provenance |
| `asc_close_dex_session` | Close the session and release its private files |

### Artifact workflow profiles

The default `artifact` profile advertises focused
handle-oriented DEX tools: `apk_list_classes`, `apk_list_methods`, class outlines,
exact method source/disassembly/calls, references, literal searches, hierarchy and
bounded graphs. All use `analysis_id` from `load_artifact`. Each tool advertises only
its relevant selectors. Exact methods accept a full `method_descriptor`, or an exact
`class_name`/`method_name` with `descriptor` for an overloaded prototype.
`apk_search_references` handles partial/fuzzy member targets separately.
`apk_find_type_instructions` selects explicit type operands. Set `type_match="regex"`
to search raw Dalvik descriptors, for example `^Lexample/(?:First|Second);$`.
The default remains a literal substring. `apk_find_type_references` retains the broader
static relation scopes. Set `type_array_scope="include_components"` with a non-array
class descriptor and an indexed relation to also find arrays of that class. Flat
pages preserve the original descriptor and report `array_dimensions` (zero for
scalar references). Raw instruction matching and the default scope are unchanged.
The generic DEX selector remains callable but is not advertised in this profile.

Set `hierarchy_view="navigation"` on `apk_get_class_hierarchy` for shortest-path
supertypes, enclosing class and exact method, and direct inner classes. The view
uses declared DEX system annotations, not `$` in class names; it distinguishes
supplied definitions from external leaves and follows the same `next_offset`.
The default hierarchy is unchanged. This is static declaration evidence only.

Use `apk_get_method_relationships` with a full DEX method descriptor to page
overridden superclass methods, interface declarations, and supplied overrides
or implementations. The return type is part of the identity, so a bridge
and its covariant method stay distinct. `external_supertype` means there is no
supplied definition; `candidate_override` is not a confirmed relation to that
external method. This does not resolve effective or runtime dispatch targets.

If a raw DEX call operand names a class that does not declare the method,
pass that operand to `apk_get_method_relationships(declaration_view="superclass")`.
The result retains the original descriptor and reports the nearest supplied class
declaration with its exact descriptor, depth, and DEX entry for source navigation.
It does not search interfaces or the host classpath, or resolve dispatch.

For a raw operand owned by an interface, use `declaration_view="interfaces"`.
Pages show exact supplied parent-interface declarations and unavailable parents.
Multiple declarations are returned as evidence, not collapsed to one target.
For a class owner, `declaration_view="class_interfaces"` collects exact interface
declarations through the supplied class and superclass chains. It reports missing
classes and interfaces separately and does not decide which class or interface wins.
For the reverse direction, pass a supplied full method descriptor and
`reference_view="declaration_candidates"` to `apk_find_method_references`.
It keeps exact raw references and adds separately marked sites whose operand
owner has a supplied hierarchy path to that declaration. The original operand,
DEX entry and instruction offset stay visible. Both flat and grouped responses
page normally. This is not runtime dispatch or a proof about unsupplied classes.

Use `apk_get_declaration_metadata` to read class, field, method and parameter
annotations or explicitly encoded static initializers without a decompiler.
Pass a full `method_descriptor` or `field_descriptor` to focus on one member.
Pages retain typed values, parent indices, annotation visibility and DEX byte
offsets. A long string's `dex_entry` and `string_index` can be passed to
`apk_read_dex_string`. Static fields with no encoded value do not appear as initializers.

If only the annotation type is known, `apk_find_annotation_declarations` lists
directly annotated classes, fields, methods and parameters across the artifact.
Filter by declaration kind or DEX visibility, then follow a hit's exact member
and DEX byte offset to `apk_get_declaration_metadata`. The search reads annotation
headers, not bytecode or values, and does not match nested values or inheritance.
`dex_entry` is the analyzed-entry selector. For the original archive path, join
it to `sources[].dex_entry` and read `container_entry` (or follow `source_inventory`
when the source list is paged).

`apk_list_classes` also pages JVM class entries from the same immutable handle for
JVM-only archives, including first-level JARs inside an AAR. For a mixed archive,
`class_scope="auto"` keeps the DEX view; use `class_scope="all"` for both kinds or
`class_scope="jvm"` for just JVM entries. Mixed results keep same-named classes
at separate origins, with the original archive member and DEX logical offset when relevant.
Pass `prefix_case_sensitive=false` to ignore case in a literal `prefix`.
This does not affect `query` substring matching or rewrite returned names.
`apk_diff(left_analysis_id, right_analysis_id)` compares class origins from two
immutable handles. Follow `next_offset` for all changes. It compares identities, not
bytecode or behavior. Neither listing nor comparing JVM classes decompiles them.
For Java source, pass the exact returned `path` to
`apk_get_jvm_class_source(analysis_id, path)` with the optional Vineflower backend.
For a declared multi-release JAR, package searches include release-specific
origins under the same class name. `path` remains the physical member and
`jvm_release` identifies the versioned origin, not a selected JVM runtime.
For external types, explicitly load a library or Android SDK `android.jar`.
Pass its handle as `platform_analysis_id` to the APK's
`apk_get_class_hierarchy(hierarchy_view="navigation")` to follow DEX and JAR
declarations in one query. DEX definitions take precedence; use the same
handles for each page. To browse just the JAR, use `apk_get_jvm_class_outline`
with a base `.class` path and `section="hierarchy"`. Both views keep the
physical member and hash for a supplied JAR definition. Missing definitions
stay external; neither view consults the host classpath.
For manifest component lists, follow `next_offset` even when the byte budget
returns fewer rows than the requested limit.

For a smaller component inventory, call `apk_get_manifest(analysis_id, view="compact")`.
It returns the package, SDK, requested permission names, and component names,
declared flags, permissions and intent action names. It defaults to up to 1,000
rows, subject to the server's page and byte budgets. `view="detailed"` remains the
default (100 rows) and retains original declarations, permission sources and
resolution flags, full filters, metadata and provider path rules. Compact does
not resolve Android defaults.
If the strict handle query reports duplicate Activities, set
`allow_ambiguous_activities=True` on component pages. The detailed, combined,
and compact views then preserve a row for each declaration in original order,
with `source.component_index`; detailed rows keep the raw attributes. Duplicate
rows and aliases pointing to an ambiguous
target carry separate status and counts. Counts cover the whole APK Manifest
or selected AAB module, not just the current page. No target is selected;
this view is not a conclusion about what Android installs or launches.
For launcher declarations, use `apk_get_manifest(analysis_id, view="launchers")`.
It pages Activities and Activity aliases with `MAIN` and `LAUNCHER` or
`LEANBACK_LAUNCHER` in the same filter, including disabled declarations. Each
row identifies the original component and filter order. Same-manifest alias
targets and their declaration order are reported separately.
`effective_enabled` combines only static component and application declarations;
this view does not resolve resource values or decide what an installed launcher shows.
Set `resolve_intent_resources=True` on detailed or combined pages to join
intent `<data>` references to static APK resource values or the selected AAB
module's table. The original declarations are preserved. Each `resource_evidence`
row points to its shared `intent_resource_lookups` entry, with declared
configurations and table SHA-256. Android 15 URI-relative groups stay separate.
Theme/framework/dynamic references and unfollowed aliases are explicit, not
guesses about the current device or whether a link works at runtime. Keep the
option on each `next_offset`. Aggregate results that exceed the byte budget
shorten the component page. A single oversized value can be read with the
separately pageable resource values API.
Use `view="combined"` for detailed components with decoded XML, or
`view="compact", include_xml=True` for compact components with decoded XML.
XML is attached only to the first component page when it fits. Set
`response_byte_limit=1048576` to request more than the default 256 KiB for
combined or compact-with-XML results. Combined results can request up to the
server's configured worker maximum; the compact option still tops out at 1 MiB.
Keep the same explicit budget on combined component continuations. If
`xml_complete` is false, omit `view` and use `include_xml=True` to read XML pages
starting at `xml_next_offset`.
If a single line does not fit, restart at `offset=0` with
`include_xml=True, page_unit="characters"` or set `page_unit=characters` on a
paged JSON Manifest resource. Keep that unit on each `next_offset`; concatenate
`xml` chunks without separators and verify the complete UTF-8 `xml_sha256`.
For large combined replies over HTTP, start the server with
`--transport streamable-http --http-json-response` to avoid client SSE event
limits. SSE remains the default; clients that use it can keep the default
worker budget and follow pagination.
For clients that read MCP `structuredContent`, `structured_only=True` omits the
duplicate text copy on success. It works for Manifest and archive resource
responses. Leave it off for text-only clients.

The compatibility profile `DROIDASC_MCP_TOOL_PROFILE=artifact_preview` advertises
`load_artifact`, `apk_open_split`, `apk_open_split_set`, `close_artifact`, `apk_get_summary`, `apk_get_manifest`,
`apk_list_entries`, `apk_get_resource_content`, `apk_get_signing_info`, and
`apk_list_native_libraries` (paged ABI, path and size inventory), plus the
status, DEX query, revision diff and secret-candidate bridges. Open an artifact once
and use its `analysis_id` for metadata. Code queries use the same value as
`asc_query_dex_session.session_id`; DEX preparation starts on the first code query.
Close with `close_artifact`. Metadata and code share the immutable original hash,
storage quota and lifetime. Use `legacy` for the original catalog; all old tool
names remain callable in every profile.

For an ambiguous method, use the returned `candidate_lookup` to call
`apk_search_members` with `member_match="exact_name"` and `case_sensitive=true`.
Follow `next_offset` if there are more candidates, then pass the selected
`descriptor` as `method_descriptor` to the original method tool. Ordinary
member search still defaults to a case-insensitive name substring.

For an already opened handle, `artifact_triage(analysis_id)` in the artifact
profiles starts from `apk_get_summary` without reopening the path. Redacted
string candidates can be followed to static use sites with their `dex_entry`
and `string_index` plus `include_string_values=false`, without returning the raw
string. Candidate scans cover long strings and repeated matches within the
overall scan budget; follow `next_offset` even when a page is byte-limited.
Candidates carry both UTF-16 and code-point ranges. An explicitly requested
value that cannot fit inline has a `value_omitted` reason, not a silent drop.
The default profile also exposes `trace_behavior(analysis_id, class_name,
method_name, descriptor?)` and `compare_artifacts(left_analysis_id, right_analysis_id)`
with copyable tool selectors. Existing prompts remain available. A standalone
DEX summary includes its original filename, SHA-256 and entry inventory without
preparing code or claiming format validation; it has no Manifest or native ABI.
`asc_ping.max_parallel` reports the configured supervised-worker concurrency.

`apk_get_signing_info` inventories signing containers without a JVM by default.
To verify an APK, configure `DROIDASC_MCP_APKSIGNER_JAR` with the Android SDK
Build Tools' `lib/apksigner.jar` (installed acceptance uses 36.1.0), a JDK 17+
(`DROIDASC_MCP_JAVA` or `PATH`), then call `apk_get_signing_info(analysis_id,
verify=true)`. Optional `min_sdk` and `max_sdk` override the
[Android verifier's defaults](https://developer.android.com/tools/apksigner).
The result differentiates `verified`, `failed`, and `indeterminate`, and
includes verified signer fingerprints and scheme-specific flags. To verify an
[external APK v4 signature](https://source.android.com/docs/security/features/apksigning/v4),
pass `v4_signature_path` with `verify=true` and an API range that includes API 30 or later.
The `.idsig` file must be under an allowed root. The result records its SHA-256,
size and verification status; sibling files are never discovered automatically.
Verification does not establish certificate trust or perform a raw ZIP comparison.

For APKS/XAPK, copy a `nested_apk` path from `apk_get_summary` into
`apk_open_split(analysis_id, path)`. The returned child is an independent APK
handle for manifest, resources, signing inventory and any DEX in that member.
It keeps the child SHA-256, outer SHA-256 and exact ZIP entry. Close each handle
separately.

If duplicate definitions block whole-archive code queries, take an exact `kind="dex"`
path from `apk_get_summary` and call `apk_open_dex_entry(analysis_id, path)`.
The independent child limits code queries to that physical DEX and reports
`dex_origin` with the archive SHA-256, exact member path and member SHA-256.
It remains usable after closing the parent. Whole-archive duplicate detection
is unchanged. AAB also accepts an exact `.dex` path under a selected module's
assets, resources, or root files. Find these paths in `apk_list_entries`; their
archive kind still reflects their placement. First-level AAR
`classes.jar!/…` paths are supported. Open a nested APK first for APKS/XAPK.

AAB code queries still use the selected modules' `dex/` directories by default.
To search or compare direct and embedded code together, open a separate handle
with `load_artifact(path, module=..., include_embedded_dex=true)`. This includes
physical `.dex` members in recognized sections of those modules only, not
bundle-wide metadata, unrelated modules, or DEX nested inside another member.
`apk_get_summary` lists the effective `dex_entries` and coverage; code results
retain the original path and module. Use a single-entry child to distinguish
duplicate class names. These are static results, not proof of runtime loading.

To trace calls or references across multiple members, pass their exact paths
to `apk_open_split_set(analysis_id, paths=[...])`. Use the returned independent
DEX-only handle with `apk_get_method_calls`, `apk_find_method_references` or
`apk_get_call_graph`. Each DEX source identifies its original nested APK and
entry, including the APK and DEX hashes. This does not choose a device's install
set or merge manifests, resources or signing data.
For APKS containing binary `toc.pb`, configure `DROIDASC_MCP_BUNDLETOOL_JAR`
with [bundletool 1.18.3](https://github.com/google/bundletool/releases/tag/1.18.3)
and a JDK 17+ runtime. Call `apk_select_device_splits` with a complete device spec
JSON object, then pass its exact `paths` to `apk_open_split_set`. The selection
does not connect a device, extract nested APKs or install anything. XAPK still
requires manually selected paths.

`apk_get_resource_content` defaults to 128 KiB of content per page. For ZIP
containers and standalone DEX opened with a handle, request up to 1 MiB using
`max_bytes`. Encoded output and server budgets can still shorten a page; use
`next_byte_offset` until the resource is complete. The stateless tool retains
its 128 KiB maximum. For large HTTP replies, prefer `--http-json-response`.
The handle tool also accepts Windows `\` separators in its relative selector;
it returns the canonical ZIP path. Actual ZIP member names remain strictly validated.
`mime_type` reports decoded XML or a best-effort filename hint; check
`mime_type_source`. A filename hint does not validate the content.
For AARs, `apk_list_entries(kind="native")` includes `jni/<abi>/*.so` with ABI
metadata, matching the dedicated library inventory. Large entry listings can
return fewer rows than `limit` to fit the response; follow `next_offset`.
`apk_list_entries(kind="dex")` also includes supported root members such as
`feature.dex`; it does not make arbitrary nested files analyzable.
Request `response_byte_limit=1048576` for a larger page within the server's
configured budget. Set `structured_only=true` when the client can read
`structuredContent` without the duplicate text copy.

`apk_diff(view="identities")` compares class descriptors by bytecode kind and
reports relocations separately from added or removed classes. The default
`view="origins"` compares physical members. Neither checks method bodies.
The typed `/manifest.xml` MCP resource returns the whole decoded document if it
fits the existing byte budget, independent of the paged JSON view's line limit.

On Linux, artifact snapshots can use a private copy-on-write clone on a supported
filesystem when the input and temporary directory are on the same device. Otherwise
the server copies the bytes. Both paths bind the snapshot to the full source SHA-256,
check for changes to the source, and charge the same logical session bytes. If `/tmp`
is on a different filesystem, launch with `TMPDIR` pointing to an existing private
directory on the input filesystem to enable sharing.
Standard Python wheels do not include the experimental Linux x86-64 snapshot worker.

Manifest and class resources also accept the handle at
`droidasc://analysis/{analysis_id}/manifest?offset=0&limit=100` and
`droidasc://analysis/{analysis_id}/class?class_name=...&offset=0&limit=100`.
URI query values must be percent-encoded. Existing resource URIs remain valid.
Small DEX session results include inline `sources`. When a large result returns
`source_inventory`, read its `resource_template` using the same session or analysis
ID and follow `next_offset`, checking that each page has the same `input_id`.
If `apk_get_summary` returns `dex_count` instead of repeated `dex_entries`, follow
`next_offset` and read `items` with `kind="dex"` for the complete selected list.
For complete decoded XML or rendered Java text, use
`droidasc://analysis/{analysis_id}/manifest.xml{?module,response_byte_limit}` or
`droidasc://analysis/{analysis_id}/class.java{?class_name,response_byte_limit}`.
The default encoded worker budget is 256 KiB. Request a larger budget with
`response_byte_limit=1048576`, subject to the configured worker output maximum
(`DROIDASC_MCP_MAX_OUTPUT_BYTES`). For large HTTP resources, use
`--http-json-response` or the paged JSON resources above.
For source with method and field token links, call
`apk_get_class_source(analysis_id, class_name, include_member_references=True)`.
It uses the same byte-bounded pages as `apk_get_class_source_metadata`. Follow
`next_offset` when a page is shortened to fit. Link offsets count Unicode code
points in the full rendered source, not DEX instructions.
If `retry_page_unit=characters` is returned for a line that does not fit,
restart at `offset=0` with `page_unit="characters"`. This also works with
`apk_get_class_source_metadata` and the paged class JSON resource. Keep the
same mode for every `next_offset` and concatenate the `source` chunks as-is.
`source_sha256` covers the complete UTF-8 text; a token link is returned once,
in the page containing its start, with its original end and identity preserved.
When a link has `paged_fields`, recover each listed field with
`apk_get_class_source_metadata(link_index=..., link_field=...)` and join its
`link_value` chunks using their own `next_offset` values.
For DEX declaration and discovery lists, `page_limited_by=response_bytes`
means the page stopped before the requested number of rows. Continue from
`next_offset` with the same selectors, not from `offset + limit`.
To copy decimal immediate text between the focused disassembly and method-body
search tools, set `numeric_literal_format="decimal"` on both. Hex remains the
default; the numeric format option does not change DEX offsets or payload spelling.
Set `operand_text_format="flat"` on both tools to copy unbraced call and
filled-array operands such as `v0, v1` or `v0 ... v4`. Flat call text separates
parameter descriptors with spaces. It also renders a field operand as
`Lpkg/Type;->value I` so it can be copied into search verbatim. Default text,
canonical method and field selectors, and instruction offsets are unchanged.
For `invoke-polymorphic` and `invoke-polymorphic/range`, flat text shows the
encoded method and prototype indices. `polymorphic_operands` also includes
their declared method descriptor and call-site prototype. The indices belong
to the analyzed DEX entry, not to another file or to the running process.

For a large array or switch table, disassembly returns an inline preview with
`payload.inline_complete=false`; no data is dropped. Pass its `instruction_offset`
as `payload_at` to the same disassembly method, and follow `next_offset` over
array elements or switch entries. Method-body search still checks the complete
rendering; `payload_match_offset` is the first match's character offset in it.
Array entries retain raw bit patterns as hex and a lossless signed decimal string.
Switch displacements are relative to the referring switch instruction, not the table.

For an oversized DEX literal, navigation returns `value_truncated=true` and a display-only
`value_preview`. Pass its `dex_entry` and `string_index` to
`apk_read_dex_string`, using each `next_offset` as the next `character_offset`.
Offsets count decoded Unicode code points. The full-value checksum
`value_sha256_utf16le` covers UTF-16LE code units without a BOM. Concatenate text
chunks in order. If `chunk_encoding=utf16le_base64`, decode each Base64 chunk
before joining the bytes; this preserves isolated surrogates exactly.
The same DEX identity can be passed to `apk_find_string_references` instead of
`value`. Grouped results use `target_field=string_index` for indirect values,
never merging two values because their previews look the same.

For AAB inputs, `module` defaults to `base`. Select one exact name,
an explicit list such as `["base", "feature"]`, or `"*"` for every module on
`load_artifact`, `asc_inspect_artifact` or `asc_open_artifact_session`. Union queries
retain original module/DEX provenance and reject duplicate class definitions.
Multi-module summaries return `manifests`, not a merged manifest. For a manifest
read, pass one selected `module` to `apk_get_manifest` or use
`droidasc://analysis/{analysis_id}/module/{module}/manifest?offset=0&limit=100`.
Module manifests support AAPT2 protobuf XML in the summary, structured manifest,
and XML views. `apk_get_resource_content` also decodes this format under each
module's `res/` directory using the exact module-prefixed entry path. External
resource references remain unresolved. Set `decode_xml=false` to read the original
entry bytes.

`apk_list_resource_symbols` discovers table declarations even when no ID or exact name is known.
Filter with `package_name`, `resource_type`, or the case-sensitive `name_prefix`. Follow
`next_offset` with the same filters, handle, and module, then pass a returned `resource_name`
or `resource_id` to the lookup below. APK declarations repeated across configurations share one
row; names inherited from another table are not fabricated. AAB declarations without assigned
IDs omit `resource_id`.

Pass numeric references such as `@0x7f0902ad` to
`apk_lookup_resource_ids(analysis_id, resource_ids, module)` to find names in one selected AAB
module. The same tool reads an APK's `resources.arsc` and accepts binary XML references such as
`@7F0902AD`; omit `module` for APKs.
The `resource_ids` list can also include exact names such as `@com.example:xml/config`
or `?com.example:attr/themeTarget`. These results echo `resource_name` and
report an ID only when one can be identified without guessing. Names are
case-sensitive; unqualified names are not inferred from the app or module.
Set `include_file_paths=true` to list direct member paths from the resource table,
including renamed members and configuration variants. Pass a `member_present`
path to `apk_get_resource_content`; `member_missing` means the table points to a file not
present in this archive or selected module. Set `include_references=true` to also return
distinct direct resource or attribute references from scalar values across configurations.
Targets retain raw IDs, declared names when recorded, and the dynamic flag.
`include_style_references=true` also finds the parents of a style and its direct
reference-valued items, with each item's attribute key. `include_configurations=true`
returns each symbol's declared configuration records. Requested paths and references
carry zero-based `configuration_indices` into that symbol's `configurations` array.
The records expose known qualifiers, a digest of the exact encoded configuration,
and unrecognized axes. Set `include_values=true` for typed values and their configuration
indices: text and UTF-16 style spans, primitive numbers and units, explicit empty/null,
and direct file or reference targets. Compound values include declared style items and parents,
ordered array elements, plural quantities, and attribute formats, integer bounds, and symbol values.
AAB tables can also declare styleable members and raw macro text; this is not macro expansion.
For values too large for the aggregate response, use `apk_get_resource_value_page` with one
exact name or ID. Follow `value_page.next_member_offset` without changing `value_offset`. When
the members end, follow `value_page.next_value_offset` with `member_offset=0`. If one string,
member string or raw macro is too large, keep the same offsets and request `value_part="text"`.
Follow `value_page.part_page.next_offset` as `part_offset`, join the code-point chunks, and
verify `text_sha256` over the full UTF-8 text. For a styled string also read `value_part="spans"`
from `part_offset=0`; span coordinates are UTF-16 with an exclusive end. Part mode only reads
one member; finish its parts before following the member or value cursor. Unsupported oversized
fields still return `response_limit` instead of being skipped.
To inspect a target in the selected table, query its ID or exact qualified name separately.
Lookup does not choose a device configuration, apply inheritance, follow aliases, or consult
other tables. Nested split reconstruction remains unsupported.

Compare two opened ZIP-based artifacts with `apk_diff_archive_entries`. It compares file
entries by literal physical ZIP path, CRC-checks the uncompressed bytes, and returns SHA-256
evidence for added, removed, and modified files. `repacked` means the uncompressed bytes
are equal but the compression method or compressed size differs. Follow `next_offset` in
path order with the same handles, `prefix`, and `change` filter. Counts cover the entire
prefix; the optional filter limits only the returned changes. Each side uses its handle's
`max_uncompressed_bytes` budget for the matched files. No nested-archive traversal, device
selection, or signature verification is implied. `apk_diff` still compares class identities.

## Run from source

From the repository root, run `uv sync --locked --extra dev`, then `uv run droidasc-mcp`.
Use Python 3.10 or later. Fetching the [pinned ASC dependency](../third_party/droidasc_sourcefixes/PROVENANCE.md) requires Git and HTTPS access to GitHub.

## Connect

The default transport is stdio. Limit the server to directories that contain APKs:

```bash
export DROIDASC_MCP_ALLOWED_ROOTS=/absolute/path/to/apks
.venv/bin/droidasc-mcp
```

### MCP client configuration

```json
{
  "mcpServers": {
    "droidasc": {
      "command": "/absolute/path/to/droidasc-mcp/.venv/bin/droidasc-mcp",
      "env": {
        "DROIDASC_MCP_ALLOWED_ROOTS": "/absolute/path/to/apks"
      }
    }
  }
}
```

### Streamable HTTP

```bash
DROIDASC_MCP_ALLOWED_ROOTS=/absolute/path/to/apks \
  .venv/bin/droidasc-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

The endpoint is `http://127.0.0.1:8000/mcp`. Keep it on loopback unless you add an authenticated,
TLS-terminating reverse proxy.

## Examples

Ask an MCP host to call:

```text
asc_apk_info(apk_path="/samples/app.apk")
asc_manifest_summary(apk_path="/samples/app.apk", limit=20)
asc_list_apk_entries(apk_path="/samples/app.apk", kind="resource", limit=100)
asc_read_apk_entry(apk_path="/samples/app.apk", entry_path="res/xml/config.xml")
asc_list_classes(apk_path="/samples/app.apk", prefix="com.example", limit=100)
asc_find_refs(apk_path="/samples/app.apk", kind="string", value="Authorization")
asc_find_refs(apk_path="/samples/app.apk", kind="extends", value="android.app.Activity")
asc_find_refs(apk_path="/samples/app.apk", kind="impl", value="java.lang.Runnable")
asc_get_class_source(apk_path="/samples/app.apk", class_name="com.example.MainActivity")
```

### APK contents and manifest triage

The three archive tools bind every successful result to `apk_sha256`. Match hashes before
correlating resources, components and code. Inventory supports a category and a literal,
case-sensitive path prefix; its CRC values are ZIP metadata, not integrity verification.
Native rows report archive paths and ABI directories, not ELF analysis.

`asc_read_apk_entry` streams a bounded prefix without filesystem extraction. `max_bytes`
defaults to 16 KiB, with a 128 KiB maximum before UTF-8/base64 encoding. XML decoding reads
only complete inputs up to 4 MiB. `decoded`, `decoding_status`, `decoding_warnings`,
`truncated`, `content_complete` and `crc_verified` distinguish successful decoding, decoder
warnings, output truncation and incomplete raw reads. Resource-table values remain unresolved.

These two entry tools also accept a standalone `.dex` path. Use its returned basename as
`entry_path`, then follow `next_byte_offset` with `byte_offset` for subsequent pages. Results
retain `artifact_sha256` and original bytes, including physical DEX 041 bytes. Raw files have
no ZIP CRC fields; `format_validation=not_performed` distinguishes byte reads from validated
code analysis through `asc_open_dex_session`.

`asc_manifest_summary` preserves raw namespaced declarations and component order, intent
filters, metadata, provider path/URI-grant rules, and permission inheritance sources. Explicit
empty permissions clear inherited requirements; an alias without its own permission requires
none, rather than inheriting its target/application permission. Absent exported defaults and
resource-dependent values remain unresolved. These are static declarations, not proof of
runtime accessibility. Follow `next_offset`; reduce page size on an explicit `response_limit`.
See [archive workflow boundaries and acceptance](ARCHIVE_WORKFLOW.md).

Results include `total`, `offset`, `limit`, `truncated`, and `next_offset`. Use `next_offset` for the
next request (`null` means done): the response budget can shorten a page. A single line
that exceeds the budget produces an explicit error rather than silent truncation.

Reference fields are best-effort parsing of ASC CLI text. Embedded newlines can split records;
`total` counts output lines, not semantic references. Reference lines are sorted before pagination.
Values such as `--help` are query data, not CLI options. ASC's matching semantics still apply:
string/type queries accept regular expressions, and invalid patterns return errors. The exact
value `--gui` returns an explicit error because ASC reserves it before parsing CLI arguments.
Exact method/field class names accept
Java names or Dalvik descriptors; fuzzy class patterns retain their original meaning.

The `extends` and `impl` kinds query **direct** superclass/interface declarations,
including interface-to-interface declarations. They require Droid ASC 0.1.2.post2 or newer
(installed by the updated dependency requirement). Supply a Java name or Dalvik descriptor in
`value`; class filters are rejected for these kinds. Records contain `dex`, `class_name`,
`relation`, `target`, and `raw`, with `relation_scope="direct"`. They are not transitive
subclass searches or runtime dispatch graphs. Unrecognized text remains a raw-only record.
The same queries work with `asc_analyze_dex(operation="find_refs", ...)`.

Snapshots are decoded and sorted once, then cached for 60 seconds (up to 8 entries). The cache
budget accounts for Python strings and tuple pointers, not just original output bytes. Identical
concurrent queries share a single computation; unrelated queries and cache hits do not wait on
a global computation lock. Snapshots are
keyed by query and file identity/size/timestamps. Cache misses rerun ASC; this is not an immutable
content-addressed evidence store. Do not modify APK files between pages.

## Bare DEX analysis

Available in v0.2.3.
It accepts 1-64 explicit `.dex` paths under the allowed roots, with a combined size bounded by
`DROIDASC_MCP_MAX_APK_BYTES`. Directories, APKs and CompactDex are not accepted by this tool.
DEX 041 containers are supported, with the combined limit of 64 logical DEX files.

```text
asc_analyze_dex(dex_paths=["/samples/classes.dex", "/samples/classes2.dex"])
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="list_classes", prefix="com.example")
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="get_class_source", class_name="com.example.Main")
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="find_refs", kind="string", value="Authorization")
```

`operation` defaults to `info`. Successful responses have `status="ok"` and a `sources` array
mapping internal `dex_entry` names to original paths, SHA-256 hashes, sizes and class counts.
Class/source results retain `dex_entry`; reference results retain ASC's best-effort `dex` field.
Input order determines entry names. Keep both the order and file bytes stable between pages and
compare the returned hashes. Each call imports and analyzes afresh; APK cross-request caching
does not apply to this tool.

Standard little-endian DEX headers (035/037/038/039/040), fixed ID-table bounds, file size, SHA-1
signature and Adler-32 checksum are checked before analysis. Checksum validation does not prove
method bodies or runtime coverage are complete. The tool preserves input bytes, creates private
temporary analysis containers, and invokes ASC's public module entry point in the supervised worker.
Containers are not installable APKs and are removed after success, failure, timeout or cancellation.
Temporary disk usage can approach twice the combined input size, plus ZIP overhead.

DEX 041 inventory, focused references, discovery, structure and indexes read each logical
header against the original physical bytes without Java. One physical snapshot backs the
logical entries; `snapshot_entry`, `stored_size_bytes`, `logical_header_offset` and
`logical_size_bytes` distinguish storage from logical ownership. The original physical
SHA-256 is retained in `sha256`/`container_sha256`. Shared later pools are supported, and
every logical header and checksum is validated before publication.

ASC class text, method pseudocode and Smali use a temporary selected-header view when
needed, recording its separate `source_view` hash. Baksmali on DEX 041 requires a
temporary standalone conversion via dexlib2. It uses `DROIDASC_MCP_DEXLIB_HOME` if
configured, otherwise the dexlib2 libraries in `DROIDASC_MCP_SMALI_HOME`.
The legacy `operation="find_refs"` adapter requires `DROIDASC_MCP_DEXLIB_HOME` and
JDK 17+ for DEX 041 conversion.
Use focused reference operations for native DEX 041 queries. Conversion views reserve up to
seven times the original physical bytes plus metadata; they never replace the original snapshot.

Duplicate class definitions are rejected with `status="error", code="duplicate_class"` rather
than selecting one silently (up to 20 conflicts are returned). `get_manifest` returns
`status="not_applicable", code="no_manifest"`. Invalid input/query and engine failures return
diagnostic codes; a successful empty reference search is `status="ok", total=0`.
Path policy, worker startup, timeout, memory and stream-limit failures remain MCP tool errors.
Clients must inspect both MCP errors and the structured `status`.

This is post-export static analysis, not automatic unpacking or DEX repair. It does not recover
missing code, decrypt runtime-only method bodies, or reconstruct the original manifest/resources.
Every result is limited to supplied files (`coverage="supplied_files_only"`), with runtime
completeness marked unknown. Untrusted dumps still require an isolated analysis environment.

### Immutable sessions

Open with `asc_open_dex_session(dex_paths=[...])`, retain its `session_id`, then call
`asc_query_dex_session(session_id="...", operation="list_classes")`. Query parameters match
`asc_analyze_dex`. Close with `asc_close_dex_session(session_id="...")`.

The `input_id` binds ordered DEX SHA-256 hashes, schema and ASC version. The UUID session ID
identifies one private snapshot, not a global current sample. Changing/deleting original files
does not mutate that snapshot. Cache keys include complete query options and backend identity,
not merely the input ID; distinct queries cannot share a cached page.
Reuse skips reimport, integrity checks and the duplicate-class scan; **it does not retain a
resident decompiler or promise warm engine latency**. Method results identify the optional backend
version separately. Sessions are local to this server process, not shared across hosts/restarts.

Idle sessions expire (swept at most every 30 seconds), and least-recently-used idle sessions can
be evicted at capacity. Active queries pin storage. Closing an active session prevents new queries
and returns `cleanup_pending=true`; the last active query releases the files. Normal MCP lifespan
shutdown cleans sessions; abrupt host termination may leave OS temporary files. A lost handle
returns `session_not_found`, never silently reloads changed evidence. Cancellation or failed opens
release their reservations. Concurrent preparation has reserved disk/count capacity before starting.

### Exact methods, pseudocode and Smali

In the current Python checkout, focused DEX queries, discovery, indexes and structural
views do not need Java. For `get_method_source` and `apk_get_method_source`:

| `source_format` | Result |
| --- | --- |
| `auto` (default), `smali` | Exact-method ASC Smali. Select `smali` explicitly for `debug_info=true`. |
| `pseudocode` | ASC/DAD renders the exact method from its rebuilt DEX identity without a JVM. This is a reconstruction, not guaranteed compilable Java. |
| `baksmali` | Standalone Google Smali and JDK 17+; supports `debug_info=true`. |
| `java` | Legacy selector only. Returns `java_unavailable` without silently switching formats. Request `pseudocode` or `smali` instead. |

For example, use `apk_get_method_source(analysis_id="...", method_descriptor="Lcom/example/Main;->check(I)Z", source_format="pseudocode")`.
Follow `next_offset` with the same selector; `source_sha256` identifies the full pseudocode.

**Optional tools.** Run the setup script explicitly from the checkout to download and
verify standalone Smali libraries and Vineflower. Set the printed paths in the server
environment. Set `DROIDASC_MCP_JAVA` to the JDK's `java` executable or use `PATH`.
The Smali bridge needs a full JDK; Vineflower is only used for a selected JVM
`.class` in a JAR or AAR, not for DEX. Neither is needed for ASC pseudocode.

```sh
python scripts/setup_smali.py
export DROIDASC_MCP_SMALI_HOME="$PWD/artifacts/standalone-smali"
export DROIDASC_MCP_VINEFLOWER_JAR="$PWD/artifacts/vineflower-1.12.0.jar"
# Only for legacy DEX 041 find_refs:
export DROIDASC_MCP_DEXLIB_HOME="$DROIDASC_MCP_SMALI_HOME"
```

For an entire DEX class, call `apk_get_class_source(analysis_id="...", class_name="Lpkg/C;", source_format="baksmali")`.
The same optional backend renders the class declaration, fields, annotations and all declared
method bodies from the selected DEX. Follow `next_offset` with the same selectors; line and
character pages preserve the text and share its `source_sha256`. `debug_info=true` adds the
encoded debug lines and locals. The default still returns ASC text and is the only mode that
accepts `include_member_references=true`.

```text
asc_query_dex_session(session_id="...", operation="list_methods", class_name="com.example.Main")
asc_query_dex_session(session_id="...", operation="get_method_source", method_descriptor="Lcom/example/Main;->check(I)Z")
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="get_method_source", method_descriptor="Lcom/example/Main;->check(I)Z", source_format="smali")
```

`list_methods` reads raw DEX definitions natively, including constructors, synthetic/bridge
methods, native/abstract declarations, complete parameter types and return types. It sorts full
descriptors before pagination. For an unambiguous selection, pass the full descriptor.
An owner and method name alone must resolve to one declaration; use the returned
`candidate_lookup` to disambiguate overloads. An absent overload returns `method_not_found`.
Class mismatches are rejected rather than choosing another owner.

Results carry `format`, `fell_back`, `fallback_reason`, backend version, original hashes and
`dex_entry`. Missing optional backend configuration returns `backend_unavailable` for
Baksmali or Vineflower. Reference
tools named `find_refs` still use ASC's best-effort name-level text.

`find_field_refs` requires `field_descriptor`, for example `Lcom/example/Config;->enabled:Z`.
Set `field_access` to `all` (default), `read` or `write`. Rows contain the exact caller and field
descriptors, `access`, `storage` (`static`/`instance`), opcode, DEX provenance and code-unit offset.
Filtering occurs before pagination, so totals and page cursors refer to the selected access kind.
Same-name fields with different types are distinct; an unused or absent field returns zero matches,
while references to external fields retain `target_dex_entry=null`. Definition lookup is literal:
inherited field resolution is not performed. Reflection, JNI, method-handle targets and encoded
initial values are not direct instruction accesses and are not claimed as reads or writes.
This operation uses the native instruction scanner on one-shot inputs and sessions, without Java.

```python
asc_query_dex_session(
    session_id="...",
    operation="find_field_refs",
    field_descriptor="Lcom/example/Config;->enabled:Z",
    field_access="write",
)
```

`find_method_refs` and `get_method_calls` are separate descriptor-exact operations on DEX inputs
and sessions, using the native instruction scanner. Each result row carries full `caller`/`callee`
descriptors, caller `dex_entry`, `opcode`, and `instruction_offset` in **16-bit code units from
the method's first instruction**, not a file offset. `target_dex_entry` and `target_resolution`
describe whether the declared operand has a definition in the supplied files. Incoming queries
may target external methods; outgoing queries require a definition. Rows sort by DEX entry,
class, caller descriptor and instruction position before pagination.

```text
asc_query_dex_session(session_id="...", operation="find_method_refs", method_descriptor="Lcom/example/Main;->check(I)Z")
asc_query_dex_session(session_id="...", operation="get_method_calls", method_descriptor="Lcom/example/Main;->check(I)Z")
```

These scan declared method operands, not resolved runtime targets. Counts report scanned methods
and instructions, declarations without code, undefined operands and dynamic sites. Polymorphic
calls preserve their call-site prototype; dynamic sites include at most 20 diagnostic examples.
`instruction_scan_complete` means the selected scope was decoded, not that a runtime call graph
is complete. Virtual dispatch, reflection, JNI and runtime-loaded code remain unresolved. Unknown
instructions or decoding failures return an error rather than partial results marked complete.

The optional Smali bridge and JVM class renderer share the worker's timeout,
aggregate memory, output and cancellation limits.
Reference pages expose `total`, `offset`, `limit`, `next_offset`, `truncated` and `has_more`.
For method references, field references, outgoing calls and fuzzy member references, `limit`
is a maximum: a page can stop earlier at the same 256-KiB encoded DEX-response budget.
Such pages report `page_limited_by="response_bytes"` and `response_byte_limit`; follow
`next_offset`, not `offset + limit`, to retain every site. A complete row or metadata that
cannot fit still returns `response_limit`. The API takes DEX inputs/sessions, not an APK path.

Development grouped references: `asc_query_dex_session(reference_format="grouped")`
returns `groups` containing `caller`, `dex_entry`, `target_field`, first-appearance-ordered
deduplicated `matches`, and every original `evidence` row. Each evidence row's `target_index`
selects its target from `matches`; restore it under `target_field`. Restore caller/DEX and
the optional shared `offset_unit` from the group header. This applies to method,
field, outgoing, fuzzy member, literal string and explicit type-operand references.
The default remains flat. In grouped mode `limit` counts caller groups, while `total`,
`offset`, `next_offset` and `returned_sites` count individual sites. A large caller can
span multiple byte-bounded pages. Continue with `cursor=next_cursor`, unchanged selectors
and `offset=0`; the page limit may change. Cursors are versioned and bound to the session,
query and immutable preparation/runtime identity; closing or expiring the session ends
their lifetime. Group evidence in response order reconstructs the original flat stream,
including duplicates.

### Indexed investigation

`operation="get_call_graph"` explores an exact `method_descriptor` with
`direction="incoming"|"outgoing"|"both"` (default both), `depth=1..5` (default 2),
`max_nodes=1..500` (default 200) and `max_edges=1..1000` (default 500).
Without an existing session index it scans bounded BFS frontiers, validating every instruction
without first materializing all APK call sites (`backend="native-dex-frontier"`, no `index`
field). Exact-page reuse is reported by `query_cache.hit`, not by a fabricated index flag.
Existing calls-only or complete xref indexes remain reusable. Explicitly configuring the durable
xref cache opts into the original calls-only build/restore path. Unusually dense frontiers fall
back to an atomic disk-bounded calls-only index; no field/type index is built just for a graph.
Preparation and either scan/index cost are included in cold measurements, not hidden in readiness.
Nodes retain minimum hop distance and definition DEX; edges retain **individual call sites**
including repeated calls, original opcode, offset and target provenance. Cycles and recursive
calls terminate without duplicate call sites. External method operands can be roots too.
Graph exploration has a 128 KiB content budget, separate from ordinary pagination.
`truncation_reasons` distinguishes depth, node, edge and byte boundaries;
`traversal_complete_within_depth` describes only the requested static neighborhood.
Expand boundary descriptors as new roots or raise budgets to investigate further;
node `expansion_status` identifies expanded, pending and depth/budget-boundary methods.
For a complete graph within the requested depth, use the artifact tool
`apk_get_call_graph(graph_format="paged")` and follow `next_offset` with the same root,
direction and depth. This mode builds or reuses the session's call index, returns one
instruction per row with both endpoint depths, and applies the byte budget per page
instead of capping the graph's total number of nodes or edges. Dynamic sites are counted,
not resolved.
`offset` must be zero and ordinary `limit` does not control graphs. Diagnostics count dynamic
sites only in returned nodes (at most 20 examples), including unresolved invoke-custom targets;
these do not become fabricated call edges. Runtime dispatch remains unresolved.

`build_xref_index` scans all supplied DEX files once and atomically publishes a bounded SQLite
index. Subsequent exact method/field references reuse it without rescanning. `find_type_refs` builds/reuses it
and separates `type_relation=instruction|declaration|annotation|all`, including nested annotation
type values. Types and arrays match exactly, not by assignability or array component expansion.
`search_members` discovers full method/field declarations without knowing their class first:

```python
asc_query_dex_session(session_id="...", operation="search_members", kind="method", value="->check(")
asc_query_dex_session(
    session_id="...",
    operation="find_type_refs",
    type_descriptor="Lcom/example/Main;",
    type_relation="annotation",
)
```

Search uses a case-sensitive literal substring of the full descriptor, not a regex. An optional
`class_name` restricts its exact owner. Feed returned descriptors unchanged into exact references
or Smali queries. Searching declarations is not searching DEX string pools or runtime usages.
Member discovery reads declarations only and does not build the full xref index. Use
`operation="search_strings", value="https://"` for case-sensitive literal DEX string-pool
search with `dex_entry`, `string_index` and `value` provenance; pool presence is not a use site.
Both discovery operations return `instruction_scan_complete=false`.

Added in 0.2.4: pass a discovered string unchanged to
`operation="find_string_refs", value=...` for literal const-string/jumbo use sites.
It returns caller, opcode, string index and code-unit offset without building an index;
`case_sensitive=false` enables case-insensitive substring matching. Pages retain a complete
scan count; pool-only/encoded initial values are not instruction use sites. Existing
`find_refs` remains the legacy regex/name-level interface.

Use `search_refs` for a single-pass union of matching reference sites, without first enumerating
declarations or building a full index. For example:

```python
asc_query_dex_session(
    session_id=sid,
    operation="search_refs",
    kind="method",
    class_name="java.lang",
    fuzzy_class=True,
    value="equal",
    member_match="name",
)
asc_query_dex_session(
    session_id=sid,
    operation="search_refs",
    kind="field",
    class_name="android.os.Build",
    target_descriptor="Ljava/lang/String;",
    access="read",
)
```

`member_match` selects `name` (literal substring), `exact_name`, `prototype` (method prototype
substring), or `descriptor` (literal
substring of the complete identity). `case_sensitive` defaults to true; `fuzzy_class` applies a
literal owner substring rather than a regex. Omit `value` to select an owner; either a value or
an owner is required. `target_descriptor` filters an exact method prototype or field type.
`matched_targets` counts referenced identities, not unused declarations. Pagination spans the
entire union, preserving exact descriptors and checked instruction boundaries.

Session preparation reports actual validation progress over MCP. It snapshots and checks input
integrity and the class directory, but defers heavy indexes until requested. It does not hide
unvalidated data behind a successful response or start background whole-program decompilation.

A resident cache holds up to 32 serialized pages / 4 MiB per session (256 KiB per
page). It avoids worker startup for repeated exact pages, and invalidates on implementation,
engine or index-file identity changes. It never retains parsed DEX or worker processes.
Selected method, field, outgoing-call, fuzzy-reference, string and operand-only type
queries also stream complete matched site sets to private session storage. Later pages
reuse that checked set rather than scanning the input again. This cache reserves at most
32 MiB per session, with a 16-MiB entry/build limit, within
`DROIDASC_MCP_MAX_DEX_SESSION_BYTES`. Reservation is lazy;
insufficient space, oversized sets or cache failures preserve the normal scan path.
Selected rows use independently compressed, bounded blocks; public flat rows and page
offsets are unchanged. Compression does not relax entry, session or response-size limits.
First-query cost includes writing and checking the complete selected set. Reuse reports
`query_cache.scope=selected_reference_set`, its reserved budget and retained bytes.
Input/backend changes invalidate reuse; session close/expiry removes the stored sets.
Tools expose typed MCP output schemas, including nested result rows and diagnostics.

Index construction costs time/disk upfront. Default per-session index quota is 512 MiB of disk, reserved
from the session storage budget; large applications may need an explicitly larger index quota,
session budget and timeout. Cancellation, malformed input or quota failures do not publish a
partial index. Identity includes input hashes, schema and backend files. Close/expiry/server
shutdown deletes the working copy. By default, one-shot indexes are temporary too.

To retain reusable indexes across sessions and server restarts, explicitly set
`DROIDASC_MCP_XREF_CACHE_DIR` to a dedicated private directory (0700 on POSIX; private ACLs on
Windows). This opt-in store retains derived identifiers and relationships, not the original APK.
It is keyed by ordered input hashes, schema, index scope and native parser source hashes.
Reopening still validates the supplied DEX files; a matching complete index is copied into the
new session and checksum-verified before use. Exact references and member discovery restore an
available index without rebuilding it. `index.durable_cache` reports `stored`, `restored`,
`not_accessed`, `disabled` or `too_large`; session working copies still have `session_lifetime`.

The durable store defaults to 1 GiB (`DROIDASC_MCP_MAX_XREF_CACHE_BYTES`), 64 entries and seven
idle days (`DROIDASC_MCP_XREF_CACHE_TTL_SECONDS`). These bytes are separate from the session
reservation. Reads/writes serialize across processes; TTL/LRU cleanup runs on cache access.
Checksums, incomplete-write cleanup and atomic publication protect against interrupted writes;
eviction does not invalidate active session copies. Large indexes need sufficient limits in both
stores. Cache misses keep the ordinary streamed discovery/reference path; they do not force a
full build. Stop servers before manually removing the dedicated cache directory.

The server also exposes initialization instructions, `droidasc://analysis-guide`, and
`triage_apk` / `trace_exact_method` prompts. Artifact contents remain untrusted query data.
`trace_exact_method` accepts either a full `method_descriptor` or exact `class_name` plus
`method_name`; optional `target_descriptor` selects an overload prototype. It normalizes
selectors for direct query handoff and keeps ambiguous names explicit until resolved.
See the [source-backed competitor comparison](AIMARD_COMPARISON.md) for remaining gaps.

### Optional Rust ASC

Run `uv run python scripts/setup_rust.py` with Rust installed, then set
`DROIDASC_MCP_RUST_ASC` to the resulting `artifacts/rust_ASC/target/release/rust_ASC`
(`rust_ASC.exe` on Windows). The setup script pins source and radguard revisions.
Select `backend="rust_asc"` on the manifest, class-list, class-source or APK-reference tool.
Python ASC remains the default; no silent fallback occurs. Rust does not provide our exact DEX
index/Smali queries or `extends`/`impl` path. Its upstream reference scanner can discard per-DEX
failures, so results explicitly report unverified coverage: zero hits are not absence proof.
Both engines share scope/concurrency/process-tree budgets. See [backend details](RUST_BACKEND.md).

## Configuration

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `DROIDASC_MCP_ALLOWED_ROOTS` | current directory | Allowed roots, separated by `os.pathsep` (`:` on Unix, `;` on Windows) |
| `DROIDASC_MCP_TOOL_PROFILE` | `artifact` | Focused handle tools; opt into `legacy` for the original catalog or `artifact_preview` for the generic code bridge; old calls stay valid |
| `DROIDASC_MCP_TIMEOUT_SECONDS` | `180` | Per-operation timeout |
| `DROIDASC_MCP_MAX_APK_BYTES` | `2147483648` | Maximum APK size or combined DEX input size |
| `DROIDASC_MCP_MAX_OUTPUT_BYTES` | `67108864` | Captured stdout limit and aggregate decoded snapshot budget |
| `DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES` | `2147483648` | Worker-tree budget (Windows Job aggregate; POSIX per-process address-space cap plus aggregate RSS watchdog) |
| `DROIDASC_MCP_MAX_PAGE_SIZE` | `1000` | Maximum lines returned by one call |
| `DROIDASC_MCP_MAX_PARALLEL` | `2` | Maximum concurrent ASC subprocesses |
| `DROIDASC_MCP_MAX_DEX_SESSIONS` | `4` | Maximum open/preparing DEX sessions |
| `DROIDASC_MCP_DEX_SESSION_TTL_SECONDS` | `1800` | Idle session expiry |
| `DROIDASC_MCP_MAX_DEX_SESSION_BYTES` | `4294967296` | Session storage, index/reference-cache budgets and concurrent preparation reservations |
| `DROIDASC_MCP_SMALI_HOME` | unset | Standalone Google Smali directory containing `lib/*.jar` for Baksmali and test assembly |
| `DROIDASC_MCP_VINEFLOWER_JAR` | unset | Trusted Vineflower JAR for JVM class source |
| `DROIDASC_MCP_DEXLIB_HOME` | unset | Standalone dexlib2 home for DEX 041 normalization; can reuse the complete Smali home |
| `DROIDASC_MCP_JAVA` | `java` on PATH | Optional JDK 17+ executable |
| `DROIDASC_MCP_MAX_XREF_INDEX_BYTES` | `536870912` | Per-session index disk quota/reservation, not resident memory |
| `DROIDASC_MCP_RUST_ASC` | unset | Optional Rust ASC executable path |

## Design

- Uses the `droidasc` CLI for legacy operations and ASC library APIs inside workers for source rendering.
- Never invokes a shell and does not expose a generic command tool.
- Drains stdout and stderr concurrently with hard capture caps; no bulk output files are created.
- Caps stderr at 64 KiB and budgets page content conservatively within 256 KiB.
- Runs ZIP inspection and hashing in a supervised worker under the same concurrency budget.
- On POSIX, kills the operation's process group on completion or failure, even if its leader exited.
- On Windows, assigns the worker to a kill-on-close Job Object before starting ASC. Cleanup
  includes descendants even after the worker exits; Job setup failure prevents analysis from starting.
- Propagates MCP request cancellation through queue/snapshot waits and active sync tools; cleanup
  completes before the cancelled server task exits, and the session can continue serving requests.
- Applies the configured worker memory ceiling before importing ASC. Windows limits aggregate
  committed memory for the Job tree. POSIX applies an inherited per-process kernel `RLIMIT_AS`
  and samples aggregate tree RSS every 50 ms, terminating the tree if it crosses the same budget.
- Resolves symlinks before checking the allowed-root policy.

ASC and its dependencies still parse untrusted binary input. Use a container or disposable VM for
hostile APKs. This adapter is a process boundary, not a malware sandbox.

Native Windows CI checks live-parent and orphan cleanup, including grandchildren, successful
completion, output overflow, reader termination, and repeated-operation handle counts.
Capture buffers, snapshots being built, and active pages can coexist with the cache; this budget
is not a hard MCP-host total-RSS cap. The POSIX aggregate tree check is a sampled watchdog, while
the inherited per-process address-space ceiling is kernel-enforced. Dense outputs may hit the
decoded-memory budget before the wire cap.

## Development

See [local acceptance checks](VALIDATION.md) for real-process tests, optional APK transport
checks, measured outcomes, and the remaining verification limits.

```bash
uv sync --locked --extra dev
uv run ruff check .
uv run pytest --cov --cov-report=term-missing
uv run python scripts/validate_corpus.py /path/to/one.apk /path/to/another.apk
uv run python scripts/stability_check.py /path/to/one.apk --duration 300 --workers 2
uv build
# Python 3.12+; use fresh dist outputs matching the current version:
uv run python scripts/verify_dist.py dist/droidasc_mcp-0.2.5.tar.gz dist/*.whl
```

## License

Apache License 2.0. Droid ASC is a separate upstream project and retains its own copyright and
license.

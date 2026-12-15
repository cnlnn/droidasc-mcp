# Container and revision review

Current candidate feature boundaries. The combined Linux/Windows, real stdio/HTTP,
independent-tool and clean sdist/wheel results establish acceptance, not this document.

## Artifact routing

Call `asc_inspect_artifact(artifact_path=...)` before opening unfamiliar containers.
It hashes the original file and pages sorted capability entries. Capability flags are
separate from entry inventory: a `.class` filename is not verified JVM bytecode.

`include_summary=true` adds entry count, bounded native ABI inventory and a compact
manifest header to that same hash-bound response. It reads only the selected manifest,
not DEX bodies or all component details. Header values remain raw declarations, including
resource references; `resource_values_resolved=false`. Inspect `summary.manifest.status`
and its diagnostics independently of the successful capability inventory. Missing manifests
are `not_applicable`; malformed, oversized or unsupported XML is an explicit error.
AAB summaries select the same module as DEX routing; protobuf XML is not decoded.
`native_abi_count` and `native_abis_truncated` distinguish a bounded list from complete
inventory. These are packaged library paths, not verified native binaries. With `compare_to`,
the summary describes the original input artifact, while the diff describes both revisions.
Expanded manifest bytes share `max_uncompressed_bytes` with nested JAR reads.

| Input | DEX analysis coverage | Other contents |
| --- | --- | --- |
| APK / JAR / ZIP | Any directly embedded `.dex` path, case-insensitive suffix | No recursive nested-archive extraction |
| JVM JAR | No DEX analysis without direct DEX entries | Class inventory, declarations and optional JVM class source |
| AAR | Direct outer DEX and DEX in `classes.jar`, including arbitrary paths | First-level JAR JVM classes, declarations and optional source; no DEX from `libs/*.jar` |
| AAB | Direct DEX in one selected module's `dex/` directory | Defaults to `base`; inspect `modules`, select exact `module` |
| APKS / XAPK | Direct DEX entries only, no reconstruction or nested APK analysis | Nested APK-entry inventory only |

`asc_open_artifact_session` returns the normal session ID. Existing query and close
tools work unchanged. The session stores validated DEX only, not a reconstructed app:
`has_manifest=false` applies to that analysis bundle even when the original has a manifest.
Source rows retain `path`, `container_entry`, original DEX SHA-256 and normalized
`dex_entry`. Top-level `artifact_sha256` binds the original container; `input_id` binds
the selected ordered DEX content and engine, not all container resources.

`max_uncompressed_bytes` defaults to 128 MiB and covers expanded `classes.jar` plus
selected DEX bytes. Its maximum is also capped by the configured input-file byte limit.
Opening reserves seven times that budget for snapshots, normalization and bundles, plus
bounded metadata and an optional xref-index
allocation before starting the worker. Raising the budget can exhaust session capacity.
ZIP names, duplicates, special entries, CRC, input stability, DEX integrity and duplicate
class definitions are checked. Extraction uses generated filenames only, inside private
parent-owned temporary storage. Cancellation and failed imports release the reservation.

## Signing inventory

`asc_signing_inventory(apk_path=...)` reports container presence independently for v1,
v2, v3 and v3.1. It extracts X.509 metadata and SHA-256/SHA-1 fingerprints from v1
PKCS7 certificate bags and v2/v3 signer chains. SHA-1 is an identity compatibility field,
not an integrity recommendation. Certificate chains and their order are unverified.
v1 bag certificates are not mapped to PKCS7 SignerInfo identities.

The signing block and aggregate v1 container budget is 8 MiB each; signer containers cap
at 32 and each certificate chain/bag at 64. Malformed blocks yield diagnostics, with
unknown presence where the block cannot be parsed. v3.1 certificate extraction,
rotation lineage, v4 sidecars, content digests, signatures and certificate trust are
explicitly unsupported or unevaluated. Presence is not evidence of a valid signature;
even tampered APKs can retain the same certificate inventory. Independent `apksigner`
verification is the acceptance oracle for validity, not this metadata parser.
The independent acceptance script checks v1-only signatures for Android API 24-27;
it does not claim that a v1-only APK meets modern target-SDK signing requirements.
The parser accepts the optional empty fourth v2 signed-data field emitted by
[AOSP apksig](https://android.googlesource.com/platform/tools/apksig/+/refs/heads/main/src/main/java/com/android/apksig/internal/apk/v2/V2SchemeSigner.java),
without accepting arbitrary trailing bytes or treating that extension as v3 data.

Format references: [AOSP v2](https://source.android.com/docs/security/features/apksigning/v2),
[AOSP v3](https://source.android.com/docs/security/features/apksigning/v3).

## Revision identities

Open baseline and candidate sessions, then call
`asc_diff_dex_sessions(old_session_id=..., new_session_id=..., kind="all", change="all")`.
The native DEX reader scans declarations without decoding instructions
or building the expensive xref index. Both sessions remain pinned during the comparison.
Results include both input IDs, source hashes and container hashes where applicable.

`kind` selects class/method/field/all; `change` selects added/removed/all before pagination.
Rows are sorted by full descriptor. Counts cover the selected declaration kind before
the change filter. Methods include argument/return types and fields include their type.
The comparison uses temporary on-disk inventories in UTF-16 order under
`DROIDASC_MCP_MAX_XREF_INDEX_BYTES`. Disk budget exhaustion returns an error rather than
an incomplete successful diff. When the response budget shortens a page, use `next_offset`
to continue from the first unreturned descriptor.
Identical inventories do not establish identical behavior, flags, annotations, initializers,
resources or native libraries. DEX relocation alone is not an added/removed declaration.

Use `apk_diff(view="identities")` to compare classes by descriptor and bytecode kind
across artifact handles, including JVM archives. Physical-only moves are reported
separately. The default `view="origins"` instead compares individual occurrences.
Both views and mixed class listing use the existing temporary disk budget; they do
not compare class content or runtime behavior.
For a code-only handle from `apk_open_split_set`, `class_scope="all"` and both
`apk_diff` views include only the selected split DEX files. Class origins retain the
original `split.apk!/classes.dex` path and, when present, the DEX 041 logical offset.
The selected split list is returned separately from the original outer archive hash.

Use `comparison="declaration_attributes"` with `kind="all"` (or a selected kind)
to compare access flags, superclass, ordered interfaces, class/field/method annotations,
parameter annotations and encoded static field initial values. The `modified` rows list
the changed attributes and include both sides of the evidence. Annotation hashes include
visibility, ordered array values and nested annotation elements; parameter fingerprints
bind each set to its parameter index. Static initial-value hashes exclude the declared
zero/null defaults, whether explicit or omitted. The values inside annotations and
initializers are not returned. Pool IDs and metadata storage offsets do not affect
the fingerprints. This mode reads no method instruction streams and does not evaluate
assignments in `<clinit>`. It merges two temporary on-disk inventories in UTF-16 sort
order using the same configurable disk budget as other sorted DEX queries
(`DROIDASC_MCP_MAX_XREF_INDEX_BYTES`). A missing or exhausted workspace reports an error,
without partial comparison results.

Use `comparison="method_instructions"` with `kind="method"` (or `"all"`) to compare
declared methods with the same full descriptor. The versioned fingerprints compare code presence,
register/input/output word counts, and instruction encodings including branch and payload data.
String, type, field, method and prototype indices are compared by resolved value, not numeric
index. Encoding changes such as `const-string` to `const-string/jumbo` still count as changes.
Fingerprint version 2 also compares the referenced static method-handle kind and target, and
each call site's bootstrap handle, declared name, prototype and encoded arguments. It does not
invoke the bootstrap, compare runtime identity of duplicate handles/call sites, or infer dynamic
targets. A separate exception-table fingerprint compares protected ranges, ordered catch types,
handler addresses and catch-all targets; storage offsets and type-pool indices are normalized.
Modified rows say which components changed: `code_presence`, `instructions`, or `exception_table`.
The fingerprints do not return literal text. Debug information, declaration flags and annotations,
and runtime behavior are outside scope.

Instruction mode compares compact temporary on-disk inventories under
`DROIDASC_MCP_MAX_XREF_INDEX_BYTES`. Counts
cover all selected methods; rows exclude unchanged methods. `change` also accepts `modified`
and `indeterminate`; the latter is retained for compatibility and no longer needed for valid
call-site or method-handle operands. Invalid code metadata or an exhausted workspace returns an
explicit error rather than a partial successful comparison. Follow `next_offset` rather than
assuming full-length pages.

Follow up a method row with `comparison="method_locations"` and the exact
`method_descriptor`. This looks up that method on each side without fingerprinting
unrelated methods. It returns separate instruction spans, register/input/output frame
changes, and protected ranges with typed or catch-all handler targets. Offsets are
method-relative 16-bit code units; each span end is exclusive. An empty span marks
the insertion/removal position in existing code, and a null span means no code on
that side. The pagination offset counts difference rows, not DEX code units.
Equal normalized instruction sequences are aligned with common prefixes, suffixes and
unique ordered anchors. Repeated ambiguous sequences can be grouped into one span;
this is not a minimal edit script or a control-flow equivalence comparison. Encoded
branch displacements and exception table positions are compared as encoded locations.

Format reference: [AOSP DEX format](https://source.android.com/docs/core/runtime/dex-format).

## Candidate strings

`asc_secret_candidates(session_id=..., pattern="all")` scans DEX string pools using fixed
AWS access-ID, GitHub classic-token, Google API-key, private-key-marker, credential-assignment
and JWT-like patterns. It returns pattern family, normalized DEX entry, string-pool index,
UTF-16 match offset/length, SHA-256 of the candidate and `[REDACTED]`. Raw matched values
are returned only with explicit `include_values=true`; surrounding strings are never returned.
Existing source rows map the DEX entry to the original input.

These are candidates, including test values and public/restricted identifiers. Credentials
are never sent to providers for probing. The scan does not resolve instruction use sites,
assets, native code, runtime values, obfuscated encodings or arbitrary secret formats.
No Java backend is required. Defaults: 64 MiB cumulative decoded UTF-8 bytes,
2M strings, skip strings above 64K UTF-16 units, cap 20 matches per pattern/string.
Byte/string-count exhaustion is an error; oversize skips/match caps report partial coverage.
The maximum requested byte budget is 256 MiB. Candidate paging rescans pools but never
builds the full instruction index. An empty result is scoped to these patterns and limits.

## Structural investigation

Use `asc_query_dex_session` or `asc_analyze_dex` for `search_classes`, `get_class_outline`,
`get_class_hierarchy`, `get_string_constants`, `search_method_bodies`, `disassemble_method`
and `get_class_source_metadata`. Discovery accepts `case_sensitive=false`;
`search_members(member_match="name")` matches names rather than complete descriptors.
Exact method/field queries still require full returned identities, not guessed overloads.
Hierarchy is limited to supplied definitions; external ancestors and cycles are explicit.
Decoded instruction text includes registers, literals and switch/array payloads. Source token
links use Unicode code-point spans and are not instruction references. Follow all pages.

`apk_get_method_source` with `source_format="auto"` or `"smali"` preserves exact DEX
040+ identifier spaces and colliding overloads without Java. For DEX 038 through
041 method source, `invoke-custom` and `invoke-custom/range` include the bootstrap
method, invoked name and prototype, and typed extra arguments. Names such as
`call_site_0` are assembly labels for the original call-site index, not names read
from DEX. Noncanonical NaN payloads have no exact Smali literal and produce an
explicit error instead of being rewritten silently.

`apk_disassemble_method` and matching `apk_search_method_bodies` rows retain the
instruction spelling `call_site@0x…` and add a `call_site` header with the original
DEX index, invoked name and prototype, bootstrap handle and top-level argument count.
For the full arguments, call `apk_disassemble_method` on the same method with
`payload_at` set to the instruction's **code-unit** offset. Follow `next_offset`.
Argument rows are in preorder: `index` is global within the call site, `parent_index`
is null for root arguments, and `ordinal` is zero-based among siblings. Large strings
include a pointer for `apk_read_dex_string`; oversized reference descriptors retain
their original DEX index and report why text was omitted. Floating-point entries
expose exact `bits_hex`, including NaN payload bits. A Boolean has `boolean_value`;
a `null` row is identified by its `kind`. The bootstrap is encoded static
evidence, not proof of a dynamically resolved runtime target.

Use `apk_get_call_graph(graph_format="dynamic")` to page dynamic instruction
sites from nodes reached by the same direction and depth as a paged graph. These
diagnostics are separate from traversal edges, including when the bootstrap method
is defined in the input. Existing method-call and bounded-graph previews attach
the same `call_site` header when it fits, and retain the caller/offset handoff.
`apk_search_method_bodies(body_search_scope="call_site")` searches the decoded
bootstrap descriptor, invoked name/prototype, and typed arguments rather than the
instruction text. `call_site_match` identifies the first matching field and, when
applicable, the preorder argument index. Malformed call sites that cannot be
searched increment `scan_errors` and make `call_site_search_complete=false`.

`apk_find_dynamic_references(kind=..., descriptor=...)` reverses exact Dalvik
`method`, `field`, `prototype` or `type` operands. It includes `const-method-handle`,
`const-method-type`, the instruction prototype of `invoke-polymorphic[/range]`, and
`invoke-custom[/range]` bootstrap, prototype and nested typed arguments. For `type`,
the result includes explicit type/annotation operands and individual return and
parameter occurrences in those prototypes. It does not infer types from the
signatures or owners of referenced methods and fields. Existing method/field xref
queries still report direct invokes or accesses only. Follow `next_offset` with
unchanged selectors; for a call-site argument, hand off `caller`, `instruction_offset`
and `argument_index` to `apk_disassemble_method` as `method_descriptor`, `payload_at`
and `offset`. A malformed dynamic operand contributes to `scan_errors`, not to an
unqualified zero result.
For `const-method-handle`, use the same `payload_at` with no argument offset.
Ordinary disassembly and that exact handoff both decode the handle kind and the
correct method or field target, rather than looking up the handle as a method ID.

DEX 041 physical containers support multiple logical files and shared physical string data.
Strict validation precedes standalone Google Smali dexlib2 3.0.9 normalization. This uncommon
format requires JDK 17+ and `DROIDASC_MCP_DEXLIB_HOME`, not JADX. Run
`uv run python scripts/setup_dexlib.py` explicitly to install the pinned small JAR set.
Original container hashes,
logical header offsets and normalized DEX hashes are separate evidence fields. The aggregate
normalized-byte limit is the smaller of the input limit and twice the container size.

`asc_inspect_artifact(class_query=..., class_prefix=...)` filters JVM class entries, including
first-level nested JARs. `compare_to=...` compares JVM class identities with common counts;
mixed artifacts also need the DEX comparison. From `apk_list_classes(class_scope="jvm")`,
pass the exact physical `path` to `apk_get_jvm_class_outline`. This reads the declared
superclass, interfaces, fields, overloaded methods, record components, nest members and
permitted subclasses directly from the class file; it does not require Java or JADX.
`descriptor` is the erased JVM identity; `generic_signature`, when present, is separate.
`has_code` indicates the presence of a method's `Code` attribute, not verified instructions.
Follow `next_offset` with the same handle, path and `section`. Inherited members, module
directives, instruction bodies and JVM verification are outside the outline's scope.

Pass the same `path` to `apk_get_jvm_class_source`. With `DROIDASC_MCP_JADX_HOME`
pointing to JADX 1.5.5 and a Java 17+ JDK, this returns reconstructed Java for that
one class file. Outer and first-level nested JAR paths retain separate provenance.
Declared multi-release variants are selected by physical path, not by server Java
version. Follow `next_offset` in Unicode code points and check `source_sha256`
across pages. `class_sha256` binds the original bytes. Decompilation does not load
a classpath or run the target; `partial` denotes reported backend errors.
On an APKS handle, `apk_select_device_splits` reads the original bundletool binary
`toc.pb` and accepts a complete [device specification](https://developer.android.com/tools/bundletool#generate_device-specific_apks)
as JSON. Configure `DROIDASC_MCP_BUNDLETOOL_JAR` with bundletool 1.18.3 and a
JDK 17+ executable. Omit `modules` for install-time selection, or pass exact
module names (or `["_ALL_"]`). Pass the returned `paths` unchanged to
`apk_open_split_set` for cross-split DEX, or to individual `apk_open_split`
calls for original archive metadata. Selection binds the archive, TOC and
serialized spec hashes. It does not verify installation, merge resource tables
or manifests, or infer targeting for an XAPK without bundletool metadata.

Entry tools accept all supported archive formats. `asc_read_apk_entry` returns at most
128 KiB per call; follow `next_byte_offset` with `byte_offset` to reconstruct larger entries.
Decoded XML uses UTF-8 byte offsets; raw binary uses original entry byte offsets. CRC status
is separate from page completeness. The two resource templates expose paged JSON envelopes:
`droidasc://artifact/manifest{?apk_path,offset,limit}` and
`droidasc://session/{session_id}/class{?class_name,offset,limit}`. Percent-encode query values,
including spaces and literal plus signs. The `compare_versions` prompt complements triage
and exact-method tracing. Full source traceability is in [COMPETITOR_API_AUDIT.md](COMPETITOR_API_AUDIT.md).

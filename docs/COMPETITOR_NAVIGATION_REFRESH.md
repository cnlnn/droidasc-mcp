# Competitor navigation refresh

Date: 2026-11-27. Status: local development candidate.

This local development increment compares the public artifact-handle workflow with
[aimardcr/asc-mcp](https://github.com/aimardcr/asc-mcp/commit/848c711f1d80a1c2577283f1fa5f475ff734aa40).
GitHub main still resolves to the pinned commit. The source inventory audit matches
25 tools, two resources, three prompts and 87 parameters. It is not a behavior audit.

## 2026-12-02 RC2 APK load

In the matched Linux x86-64 RC2 test rebuild, the local native-preferred wheel
cuts raw first-load RPC latency by a paired median of 44–70 ms versus the
canonical Python wheel on each of four APKs. Native beats the pinned peer on
Taobao (104.5 vs 116.8 ms p50), but trails on F-Droid, Termux and Syncthing.
Spawn-to-handle still trails the peer on all four. Both installed product
arms return identical normalized handles, and separate traces confirm
full original/private reads through EOF for the three large APKs. An installed
stdio witness also confirms the fixed native preference retains a startup hook
visible only to the Python worker. Details:
`artifacts/load-rc2-20261202/README.md`. No backend default or release changed.

## 2026-12-01 Functional readback

The maintainer prioritized closing confirmed functional gaps before any new
performance work. Same-device copy experiments remain isolated and unadopted.

Rechecking `refs/heads/main` and running `scripts/audit_competitor.py` on
the pinned tree still finds 25 tools, two resource templates, three prompts
and 87 parameters with no unmapped item. This proves a complete public
inventory with product workflow counterparts, not equivalent output or a
win in every cell. The development wheel has independently verified new
resource-table navigation (ID/name, aliases, keyed style parents/items and
physical files), selected AAB module provenance, and multi-release JAR
physical origins. The selected `Build.MODEL` comparison separately verified
332 product sites vs 429 peer results, 97 of them extra; this is not an
all-query accuracy guarantee.

Large call-graph completeness is verified for the two scopes below, not
across the full corpus. Client workflow verification uses selected scripted
handoffs; it does not measure model behavior or all host clients.
The static resource APIs do not resolve
effective device configuration, theme inheritance or external tables; nested
split reconstruction and full runtime dispatch are not covered. These open
items are not claims that the pinned peer implements them. Public release
[`v0.2.5`](https://github.com/cnlnn/droidasc-mcp/releases/tag/v0.2.5) is
unchanged and must not be credited with this local candidate's results.

### Verified APK signatures and signer fingerprints

Two ZIP/CRC-valid v1 test APKs keep identical `META-INF` signature files;
one changes a signed resource byte. At Android API 21-23, the official
Android verifier accepts the control and rejects the changed entry digest.
The pinned peer and prior product inventory expose the same certificate for
both. The default remains metadata-only. With an explicitly configured SDK
JAR and `verify=true`, the product can verify the immutable APK, inspect
scope-specific scheme results and return verified signer fingerprints.
The Java bridge uses public `ApkVerifier` methods, rather than parsing CLI
output that includes untrusted APK strings. The result is not a signer trust
decision and it does not read an external v4 signature file. See
`artifacts/apk-signature-verification-20261201/`.

### Redacted candidate scan in wide DEX strings

On a synthesized DEX the prior installed wheel skipped two oversized strings,
missed a marker after 140,000 UTF-16 units, and stopped a repeated-pattern scan
at 20 matches for one string. The pinned peer found both copies of the marker.
The candidate no longer skips individual strings or caps matches per pattern
per string. The existing overall byte and string-count budgets are unchanged.
Byte-limited result pages have exact continuations and retain both Unicode
code-point and UTF-16 ranges. The default wire output still contains no raw
values. See `artifacts/wide-dex-triage-20261201/` for installed comparisons.

### Open-handle client workflows

The Manifest delivery wheel lacked the peer's `trace_behavior` and
`compare_artifacts` prompts; its `artifact_triage` had no string-candidate
handoff. The default profile adds both prompt names with compatible required
arguments and copyable JSON. Trace keeps the exact DEX selector and separates
decompiled source from instruction evidence. Compare starts with logical
class identities and keeps archive and code differences separate. Existing
prompt names and other profiles remain available.

Triage uses a redacted DEX candidate's entry/index to fetch literal use sites
without returning the original string (`include_string_values=false`).
Both flat and grouped replies retain instruction position and caller.
`artifacts/client-workflow-parity-20261201/` records the prior controls,
peer results and the installed client handoffs on a compiled APK fixture and
one controlled revision. It is not an interactive model evaluation.

### Wide Manifest lines and detailed XML delivery

An AAPT2 binary Manifest containing a 312,027-character metadata attribute
stopped the prior installed wheel at XML line offset 4. That wheel also
rejected the response budget argument for the detailed combined view.
The pinned peer returned complete XML and all common component declarations.

Combined Manifest output now accepts an explicit worker budget while retaining
detailed declarations, permission origins and metadata. Within the configured
budget the first page can attach complete XML and shorten its component prefix
if necessary. XML-only reads reduce the line prefix by bytes or advertise
`retry_page_unit=characters` when no whole line fits. Code-point pages then
continue within the line; their full XML hash binds contents across requests.
The character mode preserves Unicode line separators within attribute values
and is also available for the JSON resources of APK and selected AAB modules.
The default 256 KiB response budget and both source integrity checks remain.
See `artifacts/manifest-delivery-parity-20261201/` for the binary fixture
recipe, prior installation receipts and full XML/metadata round trips.

### Single oversized Java source lines

The previous installed wheel could only read the beginning of class source
when its next line contained 308,045 characters. The plain tool returned
`engine_error`, and the token-linked tool returned `response_limit`;
the typed document exposed all text but no token links. The pinned peer
returned the complete source and member links together on the same APK.

The default line unit is unchanged. An oversized line advertises
`retry_page_unit=characters`; both tools can then page the complete source
with `page_unit=characters`. This also works for the paged plain JSON
resource. Clients join chunks in order and verify the full UTF-8 hash.
Each link is returned once with its original code-point start and end.
The default worker wire budget is unchanged and applies per page.
The product's renderer can also emit a string token whose raw value alone
exceeds the byte budget. The link keeps its position and advertises the
exact field plus its SHA-256; read that field via `link_index` and
`link_field`. This retains product-only links rather than filtering them
out merely to match the peer.
See `artifacts/source-line-boundary-20261201/` for real installation and
peer decompositions, including method and field links across a page boundary.

### Single oversized DEX strings

Two 308,017-character literals share the same visible prefix but have
different suffixes and use sites. The previous installed wheel returned
`response_limit` for string-pool search, class constants, string references,
method-body search and disassembly even at `limit=1`. The pinned peer
returned both full strings through pool search and class constants.

The candidate keeps the per-page byte ceiling and returns a marked preview
with a stable DEX entry/index. `apk_read_dex_string` reconstructs both values
without loss and matches the SHA-256 of the UTF-16LE sequences obtained from
the pinned peer. References accept the same ID; grouped results distinguish
the two matches and reconstruct the exact `const-string` and
`const-string/jumbo` sites at code-unit offsets 0 and 2. Instruction search
still matches against the complete string rendering, including tail markers.
The fixture also verifies a supplementary-plane character at a page boundary,
embedded NUL, and a lossless isolated surrogate round trip. See the
[DEX string wire format](https://source.android.com/docs/core/runtime/dex-format#string_data_item).

See `artifacts/dex-string-parity-20261201/` for the baseline, installed
stdio and HTTP JSON readbacks, and the configured regression receipt. This
compares two shared peer endpoints and does not claim a peer speed result.

### Dense declaration navigation

A DEX fixture packaged in an APK-format ZIP has 1,141 methods, 175 fields and one interface
on a single class. The previous installed wheel returned `response_limit`
for `apk_get_class_outline`, `apk_list_methods` and `apk_search_members`
with `limit=1000`. The pinned peer returned its complete outline and
member search. The candidate keeps the same worker byte ceiling and returns
complete-row prefixes with an exact `next_offset`; it does not shorten
descriptors, change totals, or enable grouped references on discovery tools.

Local installed wheel
`361f9c0b723b244022358a54782fc3b507cc5715ba204067336152bc94fce144`
returned 1,317 outline rows, 1,141 method rows, and 1,140 substring matches
on both stdio and HTTP JSON. Full method IDs, field types and modifiers
matched the fixture and the corresponding pinned peer evidence. All three
default cases finished in three pages. The focused disassembler accepted
the final long method ID copied from the outline. Indexed search also
returned the same 1,140 identities in two pages. This is not a latency
comparison or support for a single row larger than the byte ceiling.
The configured installed-wheel regression passed 1,405 tests.
See `artifacts/dense-declaration-parity-20261201/`.

### Large instruction payloads

On a raw DEX built with a 35,000-element array, the previous installed
wheel rejected the whole disassembly with `response_limit`; the pinned
peer returned all six instructions, including one 700,024-character operand.
The candidate keeps all instruction rows and adds a marked preview to
large payloads. Reusing the exact method with `payload_at` (its code-unit
offset) pages every array element or switch entry; the preview is not a
limit on the number of elements. Array values retain exact bits as hex and
signed decimal text. [Dalvik bytecode payload format](https://source.android.com/docs/core/runtime/dalvik-bytecode#fill-array-data-payload-format)
defines the original table layout and switch displacement base.

Search still matches the complete DAD spelling, not the preview, and returns
the first match's character offset in the payload text. This is not a claim
that the peer uses the same spelling. The previous installed wheel also
returned `response_limit` when a search matched the oversized payload.
On installed wheel
`e7e019eec284f441def8e87610e25c99a121975ae398937679a055c0d918347d`,
both stdio and HTTP JSON returned all six instructions and 35 advancing
pages containing all 35,000 original values, bit-for-bit against dexlib2.
Search found the marker in the last value and correctly returned zero for
a missing marker. The baseline, independent decoder and receipts are under
`artifacts/instruction-payload-parity-20261201/`.
The same installed wheel passed 1,361 configured regression tests after a
test-only overlay replaced the old expected rejection with the preview and
last-element checks. The first run and the exact overlay are retained.

### Complete large typed documents

The previous installed wheel refused two complete documents that the pinned
peer returned: an AAPT2 Manifest of 333,232 UTF-8 bytes and a D8 class rendered
to 350,101 UTF-8 bytes, excluding a terminal LF. Paged JSON was already
available but did not meet the single-document workflow.

The typed `/manifest.xml` and `/class.java` URIs now accept an explicit
`response_byte_limit`. The default stays at 256 KiB; the configured worker
maximum, archive checks, and JSON pagination still apply. The same request
with an explicit 1 MiB allowance returned both complete documents under
stdio and HTTP JSON on local installed wheel
`2a8f2e47c3858a5f62b95ec419f1ae42d2d71bf010ec47e7077c442b490a87ff`.
Both matched the peer by SHA-256 after removing a terminal LF and matched the
fixture's 500 Manifest metadata values and 500 method bodies. The same URI
without the allowance retained its response-limit behavior. Baseline and
installed receipts are under `artifacts/typed-document-budget-20261201/`.
The configured regression passed 1,352 tests against that installed wheel.

### Joint DEX analysis across explicit APK splits

`apk_open_split_set(analysis_id, paths=[...])` creates an independently owned,
code-only handle from exact paths listed by `apk_get_summary`. A call from
one split can now resolve to a static definition in another selected split.
Each source records the outer container path and hash via the handle as well
as the nested APK path/hash and original DEX entry/hash. The API rejects
duplicate class declarations instead of deciding which definition Android
would load. It does not merge non-code metadata or resolve runtime dispatch.

On a signed two-module APKS produced by bundletool 1.17.2, both the previous
wheel and the pinned peer listed the nested APKs but rejected the new endpoint.
With only the base opened, the previous wheel reported the feature's target
as absent. The candidate resolved it and returned the two exact reference sites
at code-unit offsets 1 and 4. On both stdio and HTTP, nine one-site graph pages
matched all nine independent dexlib2 sites across eight nodes, including three
base-to-feature sites and one feature-to-base site, after closing the parent.
The tested local wheel is
`43036c23f40c6dad920a00cec24af407b433b68070d22bad7c385cc7d5faa8cc`;
1,290 configured regression tests passed against that installed wheel.
See `artifacts/split-set-parity-20261201/` for the fixture, comparator, and the
baseline and installed-wheel receipts. This verifies the split workflow,
not complete product parity.

### Nested APK analysis handoff

An APKS/XAPK inventory now hands an exact `nested_apk` path to `apk_open_split`.
The result is an independent APK handle carrying the original child hash,
parent hash and ZIP entry path. The worker streams one selected member from
the immutable parent while checking ZIP integrity. The child remains usable
after the parent closes. There is no device selection or split-set merge.

Bundletool 1.17.2 built a signed APKS fixture with 101 nested APKs. The previous
installed wheel and pinned peer listed those entries but exposed no child
analysis handle. Installed wheel
`1a02f1250f43d81bc34bbc1ca52f521b682145e385f5cf15aa0bb999634a170e`
opened the two-DEX base APK and a DEX-free language APK on stdio and HTTP.
Their selected Manifest, resource, DEX inventory and signing responses
matched the separately extracted original APKs. The base class outline and
method disassembly also matched; both certificates agreed with native
`apksigner`. XAPK, corrupt CRC, missing/unsafe entries and closing a parent
during a child snapshot are covered by regression tests. See
`artifacts/split-session-parity-20261201/`.
The frozen regression passed 1,286 tests on the same installed wheel after
a test-only overlay added the new tool to the expected discovery set. See
`configured-regression-final-fixed/pytest.log` and `test-overlay.txt`.

### Complete call graph pages

`apk_get_call_graph(graph_format="paged")` returns each static invoke site
within the requested depth, with both endpoint distances. The byte limit
applies per page, not to traversal; follow `next_offset` with unchanged
selectors. The default bounded graph and its diagnostics remain unchanged.
The paged mode builds or reuses a disk-bounded call index and returns a
graph-wide count of unresolved dynamic instruction sites, not runtime targets.

Installed wheel `a038a1100fa0c3e03ccff445b8b3e0a7f1ae486f467358ef98fd3891652718b9`
matched dexlib2's independent decode and breadth-first traversal on both
stdio and HTTP. On Termux `onStart()V` (both directions, depth 3), the bounded
view returns 225 sites; four pages return all 1,008 sites across 408 nodes.
On F-Droid `Intrinsics.areEqual(Object,Object)` (both directions, depth 1),
the bounded view returns 205 sites; nine pages return all 2,288 sites across
1,189 nodes. Each result was checked for exact caller, target, original DEX,
opcode, instruction offset and endpoint distance. The pinned peer returned a
tool error for both graphs in the local environment, so these cells were
scored against original DEX bytes rather than counted as a peer-equivalence
or latency result. See `artifacts/graph-pagination-parity-20261201/`.
On the same installed wheel, 1,036 selected regression tests and eight
selected real-transport navigation tests passed. The latter cover artifact
discovery, typed resources, investigation handoffs and the original bounded
graph. See `configured-regression-final/pytest.log` and `navigation.xml` in
that evidence directory.

### Exact incoming references to external members

`apk_find_method_references` now accepts an external invoke target through exact
`class_name`, `method_name` and `descriptor`, not just a full `method_descriptor`.
When no matching definition is supplied, the response marks the selection as
`symbolic_method_identity`. It does not imply a declaration or runtime dispatch.
Names without a prototype still resolve supplied definitions only.
`apk_find_field_references` now accepts `class_name`, `field_name` and the
exact Dalvik `field_type` in place of a full `field_descriptor`.
Fuzzy or partial selectors still use `apk_search_references`.

On the same DEX 040 input, the previous installed wheel rejected both split
selectors. Installed wheel `ebccc777be4bb70c15fb8a6a2a61a1273a7a0ce716f19628bbfeccc5ee7c89c8`
returns both invoke sites and both field sites through stdio and HTTP. The complete
caller, target, opcode, access and normalized byte-offset sets match the pinned
peer. Tests also exercise one-site pages, grouped output and field read/write
filters. This is exact-selector parity on the fixture, not blanket API parity.
See `artifacts/exact-reference-parity-20261201/installed.json`.
All 753 selected frozen installed-wheel regression cases passed; see
`artifacts/exact-reference-parity-20261201/configured-regression-final/pytest.log`.

### Exact Baksmali method source

The focused `apk_get_method_source` and the existing DEX query adapters now
allow explicit `source_format="baksmali"`. This selects the exact DEX method
using dexlib2/Baksmali in the configured JADX 1.5.5 and JDK 17+ distribution;
it does not invoke Java decompilation. Default `auto` and `smali` still use
ASC without Java and still decline known ambiguous Smali prototypes. No
background fallback, library download, or loading-path change was made.

The configured tests exercise identical-name DEX 040 methods with and without
a space in their parameter and return types, and secondary DEX 041 logical
members in independent, forward-shared and backward-compatible layouts. The
existing supervised selected-member conversion keeps original provenance.
The installed wheel `fb8869dcc8d7a554c25eaee7aba80bb95fabd4616f92bedf98b520dce264921c`
returns two distinct, assemblable bodies. Its stdio and HTTP exports round-trip
to identical DEX bytes and preserve both original descriptors and instruction
offsets. The stateless path also preserves `.line 17` only when requested.
The previous installed wheel returned `unsupported_smali_prototype` for both
methods from ASC alone. Receipt: `artifacts/smali-prototype-parity-20261201/installed.json`.
The frozen installed-wheel regression passed all 438 selected tests; see
`artifacts/smali-prototype-parity-20261201/configured-regression-final/pytest.log`.

### Code navigation and source delivery

Installed wheel `93468b49caea88a28722def2c90221b5bec7d8644c47c23e26131ed03d1ccda5`
adds complete typed class-source delivery without inheriting JSON line-page
limits. The previous typed `/class.java` failed on a benign D8 class with 400
methods even though the document fit the worker byte budget. The candidate now
returns 2,008 lines / 21,991 bytes matching the pinned peer and the old JSON
reassembly (ignoring a final newline), on both stdio and HTTP. JSON line paging,
lazy initialization and the existing response ceiling remain in effect. See
`artifacts/typed-class-parity-20261201/installed-{stdio,http}-native.json`.

Source metadata and `include_member_references=true` now return a byte-bounded,
progressing prefix of complete lines plus their token links. On the 900-field
D8 fixture, a requested 1,000-line page formerly returned `response_limit`.
The candidate returns three pages at offsets 0, 373 and 744 in both stdio and
HTTP. They reconstruct 260,208 source bytes and exactly the same 902 token
records as the previous smaller-page baseline, with stable code-point spans.
The pinned peer returns identical source and 901 of those token records; the
product also includes the class declaration token. Receipts are
`artifacts/code-navigation-parity-20261201/metadata-{baseline,installed-stdio,installed-http}.json`.

The focused `apk_disassemble_method` and `apk_search_method_bodies` now accept
`numeric_literal_format=decimal` for numeric register/immediate rendering and
search. On the raw DEX fixture all 11 selected decimal queries match the pinned
peer; default hex results are unchanged. String rendering, branch offsets and
switch/array payloads are unaffected. This is not generic dialect equivalence.
See `artifacts/raw-dex-instruction-parity-20261201/final.json`.

DEX 040+ exact method, field and type handoffs preserve legal identifier spaces.
A baseline named overload advertised by the outline but rejected by the product
now selects the same instruction as the pinned peer. The underlying ASC Smali
renderer cannot faithfully distinguish spaced prototype collisions; the product
reports `unsupported_smali_prototype` instead of returning a mislabeled body;
the exact structured disassembly remains available. See
[AOSP DEX string syntax](https://source.android.com/docs/core/runtime/dex-format#string-syntax)
and `artifacts/code-navigation-parity-20261201/dex-selectors-candidate.json`.

The candidate also matches the pinned peer's hierarchy projection on four
selected Termux/F-Droid classes, including multi-page superclass results. See
`artifacts/code-navigation-parity-20261201/hierarchy-installed-stdio.json`.
The exact installed-wheel regression passed 853 tests outside `test_methods.py`.
Two old negative field-selector cases contradicted the documented DEX grammar;
the corrected `test_methods.py` then passed all 52 tests on the same installed
wheel. Both runs and the test-only overlay hashes are under
`artifacts/code-navigation-parity-20261201/configured-regression-final[-spec]/`.

### Metadata, Manifest and logical revisions

Installed wheel `37c63ce8461800bec1b4be45ca76de62535829f468868896b0793de6e2a28e30`
closed observed handle-workflow gaps against the pinned peer. A valid 1,105-line
AAPT2 Manifest which failed the previous typed resource's 1,000-line page was
returned as one `application/xml` document on stdio and HTTP. It matched the
peer after excluding the terminal LF. Unicode separators are preserved, the
existing byte bound still applies, and JSON pagination is unchanged. See
`artifacts/typed-manifest-parity-20261201/installed-{stdio,http}-native.json`.

`apk_diff(view="identities")` compares declarations by class descriptor and
bytecode kind. Renaming `classes2.dex` to `classes3.dex` in a F-Droid copy
leaves all 1,119 member payloads unchanged. Both candidate and peer report
19,701 common classes, zero added/removed. The candidate additionally returns
all 9,908 moves with exact paths, verified over 12 pages by dexlib2. The default
physical-origin view is unchanged. Neither view checks behavior. See
`artifacts/logical-class-comparison-20261201/real-candidate.json`.

The same wheel now lists nonstandard root DEX names in the `dex` category on
tested APK, JAR and ZIP inputs, without widening preparation scope. A
standalone DEX summary reports its original filename, integrity hash and
entry counts without preparing code. `artifact_triage` reuses an existing
analysis handle, and `asc_ping.max_parallel` exposes the configured concurrency
without modifying it. See `artifacts/functional-parity-20261201/installed-http.json`,
`artifacts/logical-class-comparison-20261201/candidate.json`, and
`artifacts/archive-dex-entry-parity-20261201/final-{canonical,status}.json`.
The frozen installed-wheel regression passed all 734 selected tests; see
`artifacts/functional-parity-20261201/configured-regression-final/pytest.log`.

### Class selection and call-graph completion

The final local wheel `6dc41d44...` accepts a dotted class name wrapped in
`L...;`, matching the pinned competitor's previously unmatched outline
selector. The same normalization reaches the existing exact class/method
selection path, without guessing overloads.

An accepted Termux handle used to become unusable for code queries with
an expansion ceiling of 480 MiB or higher. The prior reservation scaled by
the requested ceiling, although just 3,138,560 selected DEX bytes needed
preparation. A request that would exceed disk capacity now gets a supervised
size plan from the immutable, hash-checked snapshot before eviction or
allocation. Preparing rechecks the same selection; the original expansion,
disk and integrity checks remain. The installed candidate returned the same
27-node, 30-site graph at 480 MiB, 512 MiB and 2 GiB; 3,138,559 bytes still
fails `container_limit`. This is a functional admission fix, not a latency
claim. Evidence: `artifacts/call-graph-parity-20261201/final-capacity.json`,
with `baseline-capacity-v2.json` as the before control. The same wheel's
`final-graphs.json` independently matched 11 selected static graph scopes,
including six real Termux and F-Droid scopes. `final-http.json` covers the
capacity and class outline flow on HTTP; `final-selectors.json` binds the
wrapped-dotted behavior to the real pinned peer. The configured installed
regression passed 554 tests.

### Rotated APK signing certificates

The v3.1 signer is no longer reported as block presence only. The two SDK
range copies must agree, and malformed ranges preserve scheme presence with
an extraction diagnostic. The installed wheel `6dc41d44...` matched native
`apksigner` on a generated two-key rotation APK: original v3 certificate for
API 32 and rotated v3.1 certificate for API 33. The pinned peer reported the
same fingerprints as a flat list; our results keep certificate, scheme and
declared SDK range together. Both stateless and handle calls agree on stdio
and HTTP. This is certificate inventory, not signature verification, trust
or verification of the rotation lineage. [AOSP v3.1 format](https://source.android.com/docs/security/features/apksigning/v3-1).
Receipts: `artifacts/signing-v31-parity-20261201/installed-{stdio,http}-native.json`.

## 2026-11-28 Workflow Follow-up

The unreleased default profile is now `artifact`. Explicit `legacy` keeps the
original discovery catalog, and old tool calls and resource URIs still work.
Clients that rely on discovering legacy tools must explicitly select `legacy`
before migrating. This is a local adoption decision, not a release or a new
model-side compatibility result.
The initialization instructions lead with `load_artifact`, promote the compact
Manifest for inventory, and direct complete zero-reference results to a relevant
declaration or discovery tool instead of treating zero as absence.

`apk_list_classes(class_scope="all")` and `apk_diff` list or compare both DEX
and JVM class origins without preparing DEX on disk. The results preserve both
archive hashes, same-named classes at separate origins, physical DEX 041 logical
offsets, and the actual selected AAB modules where applicable. Comparison is
class origin identity only. The existing `auto` view still prefers DEX, and the
new mixed list and diff revalidate and rescan on continuation. The structured
type-operand tool accepts opt-in `type_match="regex"` on raw Dalvik descriptors;
literal defaults are unchanged. This is not a wire-compatibility claim.

On supported Linux filesystems, the private snapshot uses a bounded reflink,
then verifies full snapshot/source SHA-256 independently. The byte-copy path
and logical quotas remain. In the real stdio Taobao check on Btrfs, the private
snapshot shared 91,406,336 bytes of data extents with the source and allocated
zero exclusive data bytes, versus 91,406,336 exclusive bytes for a byte-copy
control (metadata excluded). Cross-device and tmpfs checks used the fallback.
All three read back the same 741 Manifest rows after rewriting bytes in place
in a test copy of the source and cleaned up the snapshot on close. See
`artifacts/reflink-validation/taobao-stdio.json`. This is a storage result,
not a latency or peak-memory claim.

### Workflow and latency readback

The local candidate adds decoded XML and rendered Java resource text, an opt-in
combined Manifest view and a focused native-library inventory. Large XML can
still be read in pages. The native-library inventory supports selected AAB
modules and exposes entry sizes without opening the libraries. The comparator's
URI and response formats are not interchangeable with ours.

Three alternating fresh-stdio triplets per APK compared the sealed compact
baseline, this source candidate and the pinned comparator. The OS cache was
not flushed. Times below are medians (candidate / comparator).

| APK | Load | Complete compact Manifest | Process spawn to complete |
| --- | ---: | ---: | ---: |
| F-Droid, 61 components | 88 / 30 ms | 211 / 209 ms | 0.880 / 0.929 s |
| Taobao, 741 components | 198 / 110 ms | 584 / 449 ms | 1.378 / 1.167 s |

Both products complete compact Manifest in one call for both samples. The
candidate is behind on load in all six pairs. On Taobao it is behind on the
complete workflow in all three pairs. On F-Droid it leads in two of three;
the previous wheel comparison favored the comparator, so the small-sample
startup result is not evidence of a stable lead. Product compact and detailed
payloads match the baseline excluding `analysis_id`. Shared Taobao fields match
the comparator; F-Droid retains one SDK-gated permission and leaves six
resource-backed `enabled` values unresolved rather than reporting `false`.
The load paths differ: our handle binds a private verified snapshot; the
comparator keeps the original path. This does not benchmark decompilation,
reference scans or model tool choice on this candidate.

Receipt: `artifacts/manifest-latency/post-workflow-current/receipt.json`.

#### Compact components and complete XML

`apk_get_manifest(view="compact", include_xml=true)` can return compact
components and decoded XML together on the first component page. The usual
256 KiB worker budget stays in effect unless that exact call explicitly
requests a higher `response_byte_limit` (up to 1 MiB, subject to the server
cap). The bound counts serialized worker output, not the MCP framing.
If XML cannot fit it remains pageable from `xml_next_offset`; later component
pages do not repeat it. The worker keeps both whole-archive integrity checks
and does not cache this combined response.

In installed stdio acceptance, F-Droid returned all 61 components and
27,688 bytes of decoded XML at the default budget. Taobao returned all 741
compact components at default, then all 741 and the complete 445,224-byte
XML together when explicitly using the 1 MiB budget. Both match the product's
separate compact and paged XML calls byte-for-byte after removing the XML
fields from the component comparison. Package and normalized component
identities match the pinned peer, which also returns each fixture in one
call. The old installed wheel rejected compact with XML. These receipts do
not claim byte-identical XML formatting across products or all-APK parity.

In Streamable HTTP's default SSE mode, the pinned client rejects Taobao's
large opt-in reply because its structured and text copies exceed the client's
1 MiB single-event bound. `--transport streamable-http --http-json-response`
uses JSON replies without changing the output schema or either pagination
path. SSE remains the default; omit the wider worker budget and follow the
existing continuation when using an SSE client with that event bound.

Final local wheel `6d49758c...` passed installed stdio and HTTP JSON mode on
both APKs, with the same XML and component identities; the harness checked
actual JSON response headers. It also verified default SSE and lossless
Taobao continuation. Exact wheel and payload receipts under
`artifacts/compact-xml-parity-20261130/final-{stdio,http-json,http-sse}/`.

Before the additional HTTP switch, six counterbalanced installed stdio
pairs per APK measured exactly one
successful combined call (load and initialization excluded; SDK validation
included). F-Droid medians were 242.4/237.9 ms (candidate/peer), with the
candidate 9.0 ms slower paired (2/6 wins). Taobao medians were 668.1/617.7 ms,
65.1 ms slower paired (0/6 wins). Each lane reproduced its own functional
receipt's XML checksum and component identities. Tailoring the response
budget closes the call-count difference for these fixtures, not the remaining
latency gap. Raw trials:
`artifacts/compact-xml-parity-20261130/stdio-manifest-paired/receipt.json`.

A separate AXML hot-loop ablation batches ordinary 20-byte attributes while
retaining the existing loop for noncanonical or short records. Both APKs and
ten synthetic fixtures produced identical decoded XML, strict parse results
and ordered diagnostics. In 14 direct strict decoder pairs, Taobao improved
5.9 ms paired (9/14) and F-Droid was neutral. This isolated parser change is
not in the product. An isolated installed-wheel A/B then matched the
baseline payload in all 16 Taobao calls. The candidate won only 5/8 fresh
pairs, with paired deltas ranging from -357 to +76 ms and results sensitive
to order. This does not establish an end-to-end gain, so it was not adopted.
Receipts: `artifacts/compact-xml-parity-20261130/attr-ablation/receipt-cpu13.json`
and `artifacts/compact-xml-parity-20261130/attr-rpc/stdio-pair-cpu13-final/receipt.json`.

Linux source validation: 2,406 passed in the general run; all 25 tests that
needed optional APK/JADX/Smali/Rust fixtures passed in a separate configured
rerun. Following the HTTP CLI addition, the focused server and compact
Manifest suite passed 32 cases, and both schema caches were verified.
JUnit receipts under `artifacts/compact-xml-parity-20261130/`:
`final-source-tests.xml`, `fixture-backend-supplement.xml`,
`http-cli-supplement.xml`. This is not a Windows or release acceptance.

#### Single-copy replies and larger resource pages

`structured_only=true` on `apk_get_manifest` and `apk_get_resource_content`
omits the duplicate text representation on successful replies. The declared
output schema still validates the structured response. Omitting the option
keeps both representations, and error replies are unchanged. On installed
wheel `e241022d...`, Taobao's compact+XML MCP result body fell from 1,599,732
to 720,725 bytes, before transport framing. The stock SDK client could then
read the entire reply in one call on default HTTP SSE, with all 741
components and 445,224 XML bytes intact. F-Droid's full compact+XML reply
also matched under stdio and SSE. HTTP JSON mode remains useful when the
single serialized response itself exceeds the client's SSE event limit.

The first implementation kept 128 KiB as default and accepted an explicit
`max_bytes` up to 1 MiB for immutable ZIP snapshots only. Continuations remain based
on raw offsets and the output budget accounts for actual JSON encoding. The
installed stdio and SSE clients retrieved all 240,700 bytes of Taobao's
`assets/uik_iconfont.ttf` in one call, matching the pinned peer and the
independent ZIP oracle. The default still took two calls; the whole entry's
ZIP CRC was verified in the one-call result.

Six balanced installed stdio rounds per APK measured the complete Manifest
call with SDK validation, excluding load, on CPUs 8 and 10. F-Droid medians
were 220.7/202.8/200.8 ms (compatibility/single-copy/peer); single-copy beat
compatibility by 18.0 ms paired (5/6), and trailed the peer by 1.8 ms paired
(3/6). Taobao medians were 679.5/654.5/564.1 ms; single-copy did not reliably
beat compatibility (+9.9 ms paired, 2/6) and still trailed the peer by 49.7
ms paired (2/6). This verifies response-size and call-count improvements,
not faster APK loading or a repeatable Taobao latency gain. Receipts:
`artifacts/competitive-wire-20261130/functional/receipt.json`,
`artifacts/competitive-wire-20261130/stdio-paired-cpu810/receipt.json`,
`artifacts/competitive-wire-20261130/tool-tests-final.xml` (363 passed), and
`artifacts/competitive-wire-20261130/jdk17-transport-supplement.xml` (both
initially skipped transport cases passed with JADX 1.5.5 and JDK 17).

The follow-up extended the same explicit page size to standalone DEX handles.
Stateless reads remain capped at 128 KiB. No DEX normalization or validation
is performed by the byte reader and no ZIP CRC fields are emitted. The worker
still hashes the whole private snapshot before and after each page, and follows
the configured encoded response budget (including base64 and response fields).

Installed wheel `d060ad75...` reconstructed the original 8,761,136-byte F-Droid
`classes.dex` in nine calls over both stdio and HTTP JSON; its own 128 KiB
default took 67 stdio calls. One functional run took 1.01 s versus 5.56 s over
stdio, excluding load. This is a comparison of two page sizes, not a paired
latency benchmark or a startup measurement. The pinned peer returned the
correct first 1 MiB with `truncated=true`, but its live tool schema exposed
no byte-offset selector, so this tool did not provide full-file recovery.
Input SHA-256, private SHA-256, ordered bytes and scratch cleanup matched.

The same wheel recognizes `jni/<abi>/*.so` in AARs through the generic entry
filter, unfiltered listing and exact reads, consistent with its dedicated
inventory. On a separate deterministic AAR fixture, the two candidate native
inventories each found both packaged JNI entries; the pinned peer returned
zero in both inventories. Both servers could read the same entry bytes by
exact path. This establishes a discovery difference, not a read failure.
Receipts: `artifacts/competitive-envelope-20261130/functional-confirmed/receipt.json`,
`artifacts/competitive-envelope-20261130/wheel-peer-aar.json` and
`artifacts/competitive-envelope-20261130/targeted-source.xml` (370 passed).

Canonical wheel `8fb87970...` also uses the same native path recognition for
`apk_get_summary`: the JNI-only fixture now reports two libraries and ABIs
`arm64-v8a` and `x86`; the previous product summary and the pinned peer
summary found neither. AAB summaries still respect the selected modules.
Receipt: `artifacts/cold-worker-next/native-summary-parity/summary-after-canonical-wheel-peer.json`.

#### Media hints and large entry listings

Installed wheel `f54e4921...` matches the pinned peer's PNG, SVG and decoded
Manifest MIME types on the F-Droid fixture, with exact original PNG/SVG
bytes and independent private-snapshot SHA-256. The product additionally
reports `mime_type_source` to distinguish filename hints from decoded XML
or binary fallback; its raw AXML mode reproduces the original ZIP bytes.
A filename-derived type is not a format check, and no executable rendering
is involved. Product stdio and default HTTP SSE replies agree. Receipt:
`artifacts/competitive-media-20261130/mime-stdio-http-peer/receipt.json`.

The same wheel fixes a prior `response_limit` on valid, oversized requests
to `apk_list_entries`. It now truncates by whole rows and continues from
`next_offset` without changing the 256 KiB archive worker cap or configured
lower caps. A deterministic AAB returned all 904 paths across two pages
(568 + 336); the peer returned 904 in one page. Our module-prefix view
also returned all 900 selected assets with module attribution across two
pages. Results matched the independent ZIP oracle. This closes an inventory
failure, not a call-count advantage on the unfiltered fixture. Receipt:
`artifacts/competitive-media-20261130/aab-entry-pages-installed-peer-stdio.json`.

AAB entry navigation now distinguishes bundle-wide metadata (`BundleConfig.pb`,
`BUNDLE-METADATA/`), module `native.pb` metadata and module `root/` Java
resources, consistent with the [Android App Bundle format](https://developer.android.com/guide/app-bundle/app-bundle-format).
Module-owned entries retain the module; bundle-wide metadata never participates
in module discovery. This is a classification and discovery improvement, not
a protobuf decoder or a claim that the peer cannot read a known exact path.
Installed standard wheel `9aa00982...` found four metadata and three resource
entries on the controlled AAB, versus zero/one before and zero/zero on the
pinned competitor. The six compared raw member digests match both the ZIP
oracle and known-path peer reads. Receipt:
`artifacts/cold-worker-next/aab-origin-metadata/after-canonical-wheel-peer.json`.

`apk_list_entries(scope="selected_modules")` now applies the analysis handle's
effective AAB module selection before categories, prefixes and pagination. It
returns the selected physical paths and module provenance without including
bundle-wide metadata. The archive-wide default and exact-member reads are
unchanged. On installed canonical wheel `c2fed4ad...`, the two-module fixture
returned all 12 selected entries in one call at `limit=50`. The previous wheel
needed two module-prefix calls for the same rows; pinned peer `848c711...`
needed five archive-wide pages (216 entries) before client-side filtering at
the same limit. Selected paths matched the ZIP oracle and sampled exact-member
bytes matched both products. This is a call-count and response-scope result,
not a latency comparison. Receipt:
`artifacts/cold-worker-next/aab-selected-entry-union/after-verified-wheel-peer.json`.

On follow-up wheel `da3d3091...`, `apk_list_entries` can explicitly request
`response_byte_limit=1048576` and `structured_only=true`. New and prior
defaults still use two pages for that AAB. The opt-in current wheel
returned all 904 entries in one call over both stdio and default HTTP SSE,
matching the pinned peer's stdio call count. It also returned all 900
module-prefixed entries in one call. The underlying rows matched the older
wheel's complete inventory exactly, including sizes, CRC and module
metadata. The current single-copy result body was 402,500 bytes versus
723,028 bytes for the peer (before RPC framing; representations differ).
Server-configured lower ceilings still shorten output with a safe
continuation, not a larger implicit default.

Entry filters, sort and offset selection now precede row projection. The
full ZIP validation and two whole-artifact checks are unchanged. On the real
Taobao APK (6,219 entries), eight balanced installed pairs measured the
first 100 rows. The new lane preserved identical ordered rows and had a
paired delta of -9.18 ms (5/8); its unpaired median was slightly higher
(257.83 vs 254.67 ms), so the RPC gain is not yet established. The timed
stage excludes load; this is not a first-APK-load improvement. Receipt:
`artifacts/competitive-inventory-20261130/archive-wire-bench-cpu810/receipt.json`.

With a deterministic 80,001-entry APK-shaped ZIP through the same installed
stdio path, first-page medians improved from 603.95 to 491.35 ms, a -113.98 ms
paired median (6/6 wins), with identical rows and checksums. A separate
direct projection-only test on two synthetic 80,002-entry sets confirmed
lower CPU work for generic, prefix-filtered and native listings. Those
direct timings exclude ZIP validation, digests and MCP. Receipts:
`artifacts/competitive-inventory-20261130/archive-heavy-cpu810/receipt.json`
and `artifacts/competitive-media-20261130/entry-projection-synthetic/receipt-{a,b}.json`.

#### AAPT2 protobuf module manifests

The archive worker now decodes the [AAPT2 `XmlNode` format](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto#584)
at the exact AAB module Manifest path. The same decoder feeds summary headers,
detailed and compact components, typed XML, and exact resource reads. Outputs
retain module, physical path and artifact identity. Compiled literals and
unresolved resource references are distinguishable; no `resources.pb` lookup,
component enablement inference from referenced values, or split reconstruction
is performed. `decode_xml=false` returns original member bytes. Text and APK
binary XML, malformed input diagnostics and bounded pagination remain available.

Canonical installed wheel `812abcab...` returned all 61 F-Droid components and
27,731 XML bytes from a bundletool-built, validated AAB. It also returned all
741 components and 445,809 XML bytes from the Taobao module-layout fixture
wrapping an unmodified native AAPT2 manifest. With the existing explicit 1 MiB
budget, each complete compact + XML response took one call. Manifest and raw
member hashes matched their independent checks, and F-Droid's complete typed
resource matched the structured XML. Prior standard wheel `c2fed4ad...` returned
`invalid_xml`; pinned `848c711...` reported no root manifest on both inputs.
This verifies a Manifest navigation advantage on these fixtures, not loading
latency, every AAB producer or support for arbitrary protobuf resources.

Independent native AAPT2 validation matched the ordered 321/5,046 elements
and 497/8,913 attributes. The three Taobao float spellings that differed had
the same Float32 bit patterns. Bundletool also independently dumped the same
F-Droid tree after resource-reference spelling normalization. Receipts under
`artifacts/aab-protobuf-navigation-20261130/`: `installed-wheel-peer.json`,
`aapt2-oracle.json` and `bundletool-oracle.json`. The same installed wheel also
returned both complete payloads through Streamable HTTP JSON with SDK schema
validation, raw CRC and clean session shutdown (`installed-http-json.json`).

The scoped Manifest/archive suite passed 237 cases on the new source. The
preceding exact canonical wheel and sdist, without this protobuf change, now
have a configured Linux full-suite receipt (2,525 passed, no skips or failures):
`artifacts/competitive-packaging-20261130/native-reflink-rust/configured-regression/verified-wheel-sdist-full-py313-cpu1214/results.xml`.
The exact Manifest-only wheel `812abcab...` and sdist `2a877fd6...` subsequently
passed 2,553 configured tests, with no failures or skips; that build predates
the `res/` query. See `artifacts/aab-protobuf-navigation-20261130/configured-regression/manifest-canonical-wheel-sdist-full-py313-cpu1214/results.xml`.

#### AAB module resource XML

`apk_get_resource_content` can decode AAPT2 protobuf XML at exact module
`res/` paths, including an [explicit empty reference denoting `@null`](https://android.googlesource.com/platform/frameworks/base/+/2f431e264d886fd33d537802095e98e9c3425b7c/tools/aapt2/ResourceUtils.cpp#312).
No protobuf fallback is introduced for assets, module `root/` or bundle metadata.
Decode and raw reads retain their byte offsets, member provenance and CRC
status. This does not resolve `resources.pb` values or change APK loading.

Installed wheel `f379e407...` decoded all 852 resource XML members of the real
F-Droid AAB over stdio. A separate AAB-layout fixture wrapping unmodified
Taobao AAPT2 output returned 42 protobuf members and one plain XML control.
Native AAPT2 agreed with the positions and names of all 81 `@null` attributes
across the 59 formerly failing files. On three compiled entries per fixture,
the prior Manifest-only wheel and pinned peer both returned the original bytes
as base64 instead of XML. The F-Droid `base/res/9V.xml` read also passed schema
validation, byte-page reassembly and raw CRC verification over HTTP JSON.
Receipts: `artifacts/aab-protobuf-navigation-20261130/` in
`module-resources-wheel-peer.json`, `module-resource-null-native-oracle.json`
and `resource-http-installed.json`.
The re-built wheel `c58d342d...` and matching frozen test sdist `f3e02def...`
passed all 310 configured archive, resource and integration tests (no skips).
See `configured-regression/resources-focused-py313-cpu46/results.xml` in the
same receipt directory.

#### AAB resource ID name lookup

`apk_lookup_resource_ids` reads one selected module's `resources.pb` through
the immutable artifact handle. It accepts numeric references copied from XML,
returns `package:type/entry` in input order, and reports missing and ambiguous
IDs without guessing. It does not read external tables, select configuration
values, or follow aliases. The result records the artifact SHA-256, raw table
SHA-256, and verified ZIP CRC. Table reads and replies use the existing handle
expansion and server response budgets. See the
[AAPT2 table schema](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto#60).

On the real Bundletool-built F-Droid AAB, exact installed stdio results matched
all 6,689 declared IDs and symbol names from native AAPT2. The native APK and
AAB member contained the same resource table bytes. The pinned peer's live
25-tool catalog has no ID lookup. HTTP JSON also accepts references extracted
from the decoded `base/res/9V.xml`; the app ID and theme attribute were named,
while the absent framework ID stayed unresolved. Receipts under
`artifacts/aab-protobuf-navigation-20261130/`: `resource-id-aapt2-oracle.json`,
`resource-ids-final-stdio-peer.json`, and `resource-ids-final-http.json`.
The same installed wheel `e11210c5...` passed 388 configured archive,
module, and tool tests from sdist `434f2b6e...`, with no skips. Receipt:
`configured-regression/resource-ids-focused-final-py313-cpu46/results.xml`.

#### Binary APK resource ID name lookup

The same lookup accepts numeric references copied from binary XML (for example
`@7F0902AD` or `?7F040195`). It maps names in the loaded APK's `resources.arsc`
without consulting an external framework or another split. Dense 32-bit, sparse,
and dense 16-bit offsets and both full and compact name entries are supported
using the [AOSP layouts](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/libs/androidfw/include/androidfw/ResourceTypes.h#1455).
Equal names across configurations are one declaration; conflicts are returned
as ambiguous. An inherited symbol pool is explicitly unavailable. This is a
static declaration lookup, not Android runtime validation, alias resolution,
or value selection.

Standard installed wheel `3929c424...` matched native AAPT2 on 41,651 IDs over
84 stdio batches: F-Droid 6,689, Termux 3,525, Syncthing 7,565, Taobao 23,866,
and a native AAPT2-built APK with six offset16/sparse/compact/complex controls.
Every result verified provenance and table CRC/SHA-256. The old AAB-only
lookup declines the same F-Droid APK; the pinned peer's live catalog has no
numeric lookup. HTTP JSON also passed the real `res/9V.xml` to name-lookup
handoff, leaving the external framework ID unresolved. See
`artifacts/apk-resource-ids-20261130/` for `arsc-aapt2-oracle.json`,
`arsc-installed-stdio-peer.json`, and `binary-xml-http.json`.
The same wheel reproduced all 6,689 names on the F-Droid AAB, with all 14
response digests unchanged against the previous installed AAB wheel. It also
passed 394 configured tests without skips from the matching sdist. See
`aab-compat-installed.json` and
`configured-regression/candidate-focused-py313-cpu46/results.xml` in that directory.

#### Numeric resource ID to physical member

`apk_lookup_resource_ids(include_file_paths=true)` adds the distinct direct
file paths present in the resource table's configurations. APK paths follow
AAPT2's unstyled, non-string/non-ID `res/` file rule for simple `TYPE_STRING`
values; AAB paths come from the selected module's explicit AAPT2
`Item.file` records and include the module prefix. The result distinguishes
`member_present` from `member_missing`; only the table was read and
checksum-verified. Pass a present path to `apk_get_resource_content` for the
decoded or original member and its own CRC check. The names-only response
is unchanged, external and ambiguous IDs gain no paths, and neither tool
chooses Android's active configuration or follows table aliases.
See [AAPT2 binary value decoding](https://raw.githubusercontent.com/aosp-mirror/platform_frameworks_base/main/tools/aapt2/ResourceUtils.cpp)
and the [AAPT2 protobuf file declaration](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto#391).

Exact installed wheel `639cfb74...` matched the native AAPT2 dump and ZIP
directory for all 41,645 IDs and 7,976 distinct ID/path pairs over four APKs.
In the F-Droid APK the Manifest's `networkSecurityConfig` reference mapped
to the renamed `res/8G.xml`, which was then read as decoded XML and as
CRC-verified original bytes. The Bundletool F-Droid AAB matched all 6,689
IDs and 1,067 ID/path pairs. Its real HTTP workflow found the same resource
as `base/res/8G.xml` in the selected module and read it back. Name-only results
stayed unchanged; 406 configured tests passed without skips. The peer's
content tool takes a member path, and its catalog has no ID-to-path lookup.
Receipts: `artifacts/resource-file-paths-20261130/{apk-cache-valid-stdio-native.json,aab-cache-valid-stdio-native.json,aab-cache-valid-http-native.json,configured-regression-cache-valid/results.xml}`.

#### Named resource reference handoff

The same `resource_ids` batch accepts fully qualified, case-sensitive Android
resource names, including `@package:type/name` and `?package:attr/name` from
decoded XML. Numeric rows retain their old shape. Named rows echo the exact
normalized `resource_name`; missing, ambiguous and unassigned declarations are
distinct and do not gain a guessed ID. A matched name uses the same checked
numeric lookup and optional member-path verification; it cannot fall through
to another AAB module or framework table. See the
[AAPT2 reference schema](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto#321).

Installed standard wheel `ceacb7ad...` passed 408 configured tests. A real
AAPT2-linked (`--proto-format --keep-raw-values`) and Bundletool-validated
fixture exercised the XML-to-file handoff over stdio and HTTP:
`@fixture.namedrefs:xml/payload` -> `0x7f020001` -> `base/res/xml/payload.xml`.
The preceding exact wheel accepts the numeric ID but declines the copied
name. A separate F-Droid Bundletool AAB matched all 6,689 names and 1,067
ID/path edges against AAPT2. Four real APKs matched 1,530 mixed-selector rows
and 772 returned path edges against AAPT2, including F-Droid's renamed member.
See `artifacts/resource-name-handoff-20261201/`
(`aab-native-feature-stdio.json`, `aab-native-feature-http.json`,
`aab-fdroid-named-feature-stdio.json`, `apks-feature-native-stdio.json`,
`configured-regression-feature/results.xml`).

#### Direct scalar alias handoff

`apk_lookup_resource_ids(include_references=true)` returns distinct direct
resource and attribute references in the selected table's scalar values.
Binary APK results expose the raw ID and dynamic bit from `Res_value`;
AAB results can also carry the name and private flag when serialized. The
response does not select a device configuration, follow aliases, remap IDs,
or read nested references inside compound values. Existing callers get the
same rows without a `references` field. This can be combined with direct file
paths in the same request. Sources: [AOSP binary values](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/libs/androidfw/include/androidfw/ResourceTypes.h#291),
[AAPT2 Reference](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto#321).

The exact installed wheel `227898a5...` matched AAPT2 for 1,177 distinct
source/kind/target edges on four real APKs, and 542 distinct edges from 460
sources in the F-Droid Bundletool AAB (all 6,689 declarations checked).
The APK and AAB both expose two targets for F-Droid's
`drawable/material_ic_keyboard_arrow_next_black_24dp`; explicitly following
the two IDs reaches `res/WK.xml` and `res/sO.xml` (with `base/` for AAB).
The installed stdio paths compare raw file bytes, and HTTP independently
verifies the AAB handoff. The pinned live comparator `848c711...` only
offers reading a known member path, not a resource table lookup. The same
wheel passed 417 configured installed-package tests.
Receipts in `artifacts/resource-reference-handoff-20261201/`:
`apk-installed-aapt2-stdio.json`, `aab-feature-{stdio,http}-native.json`,
and `configured-regression-feature/results.xml`.

#### Style parent and keyed reference handoff

`apk_lookup_resource_ids(include_style_references=true)` adds `style_references`
only to successful rows. Each distinct edge has `role=parent` or `role=item`
and a target. Items preserve the associated attribute key, even when the value
refers to a different attribute. Scalar `references` and direct `files` remain
independent options. This is a static union across declared configurations;
it does not apply style inheritance or overlays, choose a configuration,
follow links, or read other types of Android bags. APK parents are marked
dynamic as specified by [androidfw](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/libs/androidfw/include/androidfw/ResourceTypes.h#1631);
AAB reference flags and names reflect what is serialized in the
[AAPT2 Style message](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Resources.proto#489).

The exact installed standard wheel `ce34a1c7...` matched pinned native AAPT2
on 4,880 styles, 4,551 parent edges and 14,317 keyed item edges across four
real APKs. The F-Droid APK Manifest's `android:theme` identifies `Theme.App`,
whose `antiFeaturesWarning` item leads to the packaged `res/SV.xml` vector.
The explicit next lookup verified the member CRC, decoded XML root and raw
member bytes. The matching F-Droid AAB agreed over all 1,235 styles (1,336
live configurations) on stdio and HTTP, with 1,186 parent and 4,059 keyed
item edges, and the explicit handoff reached `base/res/SV.xml`. The pinned peer's live catalog
offers exact path reads but not this resource-table workflow. The wheel
passed 427 configured installed-package tests and
the source passed 138 snapshot/runtime tests. Receipts:
`artifacts/resource-style-handoff-20261201/apk-installed-aapt2-style-stdio.json`,
`aab-feature-{stdio,http}-native.json`, `configured-regression-feature/results.xml`,
and `source-snapshot-regression.xml` in the same directory.

#### Per-configuration resource provenance

`include_configurations=true` returns declared qualifiers and a digest of the
raw APK or AAB configuration. Each requested file or reference edge carries
indices into its own symbol's configuration list. Unknown axes are identified
instead of reporting them as default; the API does not choose a device's
effective value. The encoding references are [ResTable_config](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/libs/androidfw/include/androidfw/ResourceTypes.h)
and [AAPT2 Configuration](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/tools/aapt2/Configuration.proto).

Exact wheel `c193d89c...` matched all 59,450 raw variant memberships across
6,689 symbols in the F-Droid APK. On the matching AAB, both stdio and HTTP
verified ten raw configurations and bound their edges to AAPT2 declarations.
The same drawable alias leads to `res/sO.xml` under default and `res/WK.xml`
under `ldrtl`; the style warning drawable belongs only to `night`. The
configuration-only request covers scalars without any reported edges. Old
requests keep their prior response shape. The exact wheel passed 436 configured
installed-package tests. Evidence in `artifacts/resource-configuration-handoff-20261201/`:
`apk-native-stdio.json`, `aab-feature-{stdio,http}-native.json`, and
`configured-regression-feature/results.xml`.

#### Multi-release JAR origins

The JVM class search and class-origin diff distinguish physical origins in
declared multi-release JARs, including first-level nested JARs. They use the
logical name for a valid versioned member and keep the original ZIP path
and a separate `jvm_release` value. A base entry has no release field.
This does not load classes, verify their bytecode, or resolve which variant
would actually execute. The main `Multi-Release` declaration is evaluated
against the [JAR specification](https://docs.oracle.com/en/java/javase/17/docs/specs/jar/jar.html).
If the manifest is unreadable, ambiguous, invalid or larger than the
64 KiB metadata probe, retain the old physical-path interpretation and do
not drop the entry; physical-prefix searches also remain available.

On the real Plexus Utils 3.5.1 JAR, an exact package search for `BaseIOUtil`
returned the base, Java 9 and Java 10 members under one logical name from
installed wheel `484847ee...`. Local JDK 17 `javap` and original ZIP hashes
independently verified those three origins. The pinned peer returned only
the base entry for the same package filter, though it exposes the raw
version-directory names on a broader search. Both closed and cleaned up.
Receipts: `artifacts/cold-worker-next/jvm-multi-release/{before-source-pinned-peer,after-final-wheel-pinned-peer}.json`.
The final wheel also reconfirmed the AAB single-page fixture over stdio
and SSE (`artifacts/competitive-inventory-20261130/final-inventory-wire/receipt.json`).

Canonical wheel `8fb87970...` additionally accepts the full dotted JVM class
name, with the same literal matching in class search and class-origin diff.
On Plexus Utils, the full dotted query now found all three physical origins
where the previous product package and pinned peer returned none. Exact
resource reads consumed all three result paths and matched the original
member SHA-256 and ZIP CRC. Receipt:
`artifacts/cold-worker-next/jvm-multi-release/dotted-after-canonical-wheel-peer.json`.

`apk_get_resource_content` can also consume the first-level nested JAR class
paths returned by `apk_list_classes`, including each physical multi-release
origin. The resource worker uses the same immutable handle, ZIP validation
and response paging. It applies the handle's expansion budget to both levels;
literal outer ZIP names still win, and stateless reads or deeper nesting are
not reinterpreted. On a generated AAR wrapping the real Plexus Utils JAR, the
old package listed three origins but could not read any of their paths; the
pinned peer rejected those paths too. Installed canonical wheel `ebc7d324...`
reads each class with the original byte content and a verified ZIP CRC,
and advertises the nested path in `tools/list`. Receipt:
`artifacts/cold-worker-next/nested-member-handoff/after-canonical-wheel-peer.json`.

### Snapshot hash overlap and compact projection

Keep both complete SHA-256 reads after a successful large Btrfs reflink, but
run them concurrently on separate source and clone descriptors. The original
identity/reopen checks, clone check and serial fallback still apply before
inspection. Ordinary byte copies and unsupported or cross-device clone paths
are unchanged. Linked class source is now an opt-in on `apk_get_class_source`
and returns the same paged source, links and hash as the metadata tool.

Compact Manifest can build its rows without the detailed filter and metadata
objects. A continuation still uses the original detailed sidecar format. In
the isolated precompiled comparison on Taobao it improved the Manifest call
in five of six pairs (paired median -17.7 ms); a first source comparison and
the final wheel's tmpfs comparison did not establish a stable Manifest-only
gain. Do not adopt the Linux `-S` snapshot bootstrap experiment: the isolated
Taobao raw load improved 6.3 ms paired, with no end-to-end gain, and F-Droid
raw load was unchanged.

Six counterbalanced fresh-stdio triplets per cell, median times:

| Sample and storage | Load including SDK, baseline/wheel/comparator | Complete compact Manifest | Process spawn to complete |
| --- | ---: | ---: | ---: |
| Taobao, same-device Btrfs | 219 / 168 / 109 ms | 558 / 542 / 450 ms | 1.352 / 1.293 / 1.151 s |
| Taobao, default tmpfs | 209 / 203 / 109 ms | 584 / 576 / 458 ms | 1.376 / 1.368 / 1.176 s |
| F-Droid, default tmpfs | 94 / 92 / 26 ms | 216 / 212 / 172 ms | 0.903 / 0.900 / 0.794 s |

On Btrfs, the wheel beats the previous source in all six loads and all six
complete workflows, with paired medians of -49.0 ms on the raw load RPC and
-62.9 ms for the complete workflow. The isolated reflink-only arm also wins
all six raw load pairs and gives a similar paired median of -48.9 ms. On tmpfs
no comparable load improvement is claimed. The competitor stays ahead in all
complete workflow pairs in these final cells. Exact product handle/Manifest
fields excluding `analysis_id`, comparator shared projections, original APK
digests and snapshot cleanup were verified. Cache was not flushed. Source and
installed wheel runtime Python/JSON files matched byte for byte.
An additional current-source check rewrote a test copy of the original APK in
place (never the corpus original). It again read back the same 741 components
from the held snapshot in all three physical storage paths: Btrfs shared the
91,406,336 bytes of data extents; cross-device and same-device tmpfs used the
copy path. This check is for integrity and storage, not for timing.

Local receipts: `artifacts/cold-worker-next/{final-wheel-btrfs,final-wheel-tmpfs,reflink-btrfs-ab,compact-tmpfs-ab-pyc,site-ab}/receipt.json`.
The local Linux source suite passed 2,280 tests and the installed-wheel
focused suite passed 347, both without skips (`final-source-linux.xml` and
`final-wheel-focused.xml` in the same directory).
These are Linux development results, not Windows, publication, or a general
APK decompilation or model-workflow speed claim.

The next tmpfs experiment keeps the installed product wheel unchanged and
overlays only a pinned AXML diagnostic copy. In addition to the existing
DEBUG-argument guards, it avoids initializing Rich if the worker already has
a root handler and replaces the DOM load of the bundled `public.xml` with
an ElementTree load. The complete bundled resource maps (including their
serialization ordering) matched the original byte for byte. On six Taobao
triplets it reduced complete Manifest time by 74.0 ms paired (six wins) and
spawn-to-complete by 56.0 ms (five wins), with unchanged returned pages and
both hashes. Spawn-to-complete still trailed the competitor by 137 ms paired.
This experiment is not installed in the product, does not apportion the gain
among its three changes, and needs decoder warning/malformed-input parity
and clean pinned distribution acceptance. Receipt:
`artifacts/cold-worker-next/axml-lean-tmpfs-probe/receipt.json`.

A separate, also unadopted tmpfs experiment copies the large file first and
then calculates the source and written snapshot hashes in parallel. On six
Taobao pairs it improved raw load by 10.7 ms and spawn-to-complete by 22.6 ms
(paired medians, six wins each). It adds a full reread of the destination over
the current copy path, so CPU and I/O pressure cases still need testing. Its
times cannot be added to the AXML trial. Receipt:
`artifacts/cold-worker-next/plain-copy-tmpfs-probe/receipt.json`.

## 2026-11-29 Installed Decoder And Copy Follow-up

The archive worker now uses a private AXML package generated from the locked
upstream wheel, with its resource data and license bundled. The result does
not rely on an overlay or change the external AXML dependency used by ASC.
The parser still validates the AXML envelope, preserves decoder warnings, and
uses the same strict XML parse and output budgeting. See the [decoder source
receipt](../src/droidasc_mcp/_vendor/axml/PROVENANCE.md).

For a large Linux copy with multiple visible CPUs, the worker verifies the
written snapshot and the original on independent descriptors in parallel
after copying. Both reads are bounded, detect growth or truncation, and must
agree before returning a handle. Source reopen and snapshot path/identity
checks still apply. A single visible CPU (or unavailable CPU affinity) uses
the previous copy path. The initial ungated one-core candidate had lost all
six raw load pairs, with a paired median penalty of 14.3 ms.

The final installed wheel compared with the previous installed wheel and
pinned competitor over six counterbalanced stdio triplets per cell. Medians
below are for the final wheel and comparator; all calls return the matching
prior complete payloads, excluding the per-server ID. Across products the
same shared normalized projection and documented F-Droid differences hold.

| Sample and environment | Raw load RPC, final / competitor | Complete compact Manifest | Spawn to complete |
| --- | ---: | ---: | ---: |
| F-Droid, four CPUs, tmpfs snapshot | 64 / 19 ms | 163 / 177 ms | 0.843 / 0.833 s |
| Taobao, four CPUs, tmpfs snapshot | 170 / 105 ms | 492 / 463 ms | 1.290 / 1.203 s |
| Taobao, one CPU, tmpfs snapshot | 263 / 128 ms | 523 / 459 ms | 1.404 / 1.217 s |
| Taobao, four CPUs, same-device Btrfs reflink | 134 / 101 ms | 462 / 447 ms | 1.210 / 1.160 s |
| Taobao, four CPUs, tmpfs input to Btrfs byte copy | 157 / 104 ms | 469 / 454 ms | 1.252 / 1.198 s |

On four CPUs with tmpfs, final versus the prior wheel improves Taobao complete
Manifest by 69.2 ms and spawn-to-complete by 98.7 ms (paired medians); raw load
changes only by -2.2 ms. The equivalent F-Droid full flow is within 1.4 ms of
the competitor on paired medians and wins three of six pairs; its raw load
still loses. With the one-core fallback, Taobao's raw load median stays at
263 ms versus our previous wheel. The four-core cross-device run improves raw
load by 23.0 ms paired, not a universal disk or CPU bandwidth claim.

Receipts are under `artifacts/cold-worker-next/adoption-final-{tmpfs-cpu4,tmpfs-cpu1,reflink-cpu4,disk-copy-cpu4}/`.
Each receipt binds the installed wheel bytes (including its native extension
and decoder assets), prior wheel, competitor revision, affinity and file
devices. Both SHA-256 passes, resource limits and public tool contracts are
unchanged. No Windows, ML workflow, or distribution release claim is made.

Linux acceptance passed 2,315 source tests and 111 archive/AXML tests on the
exact installed wheel. The wheel matches the canonical sdist on all 94 shared
source/data files. A separate clean install with MCP 2.3.0 (rather than the
benchmark's locked environment) read all 741 Taobao components in one stdio
call and closed without temporary files; the APK digest was unchanged. See
`artifacts/cold-worker-next/adoption-clean-consumer.json`.

### Single-CPU load follow-up

A six-pair instrumented recheck of the previous wheel on one CPU reproduced
the Taobao load gap (262.1 vs 127.8 ms raw RPC). The prior worker spent about
96 ms copying and hashing the first stream, 62 ms rereading and hashing the
original, 23 ms on ZIP validation and inventory, and 75 ms outside the snapshot
function in the supervisor (about 56 ms before and 19 ms after; process creation
itself was 1.4 ms). The peer's single digest was about 59 ms; it keeps the
original path, not a private snapshot. These are instrumented phase medians,
not additive estimates of individual savings.

A large ordinary copy with exactly one Linux CPU visible in the affinity mask
now hashes each block inline instead of passing it to a thread. It retains the
separate full source reread, path and descriptor identity checks, and all
limits. Unknown affinity, multiple CPUs and reflinks keep the previous paths.
This dispatch is based on the affinity mask, not a cgroup CPU quota.

Two six-round, counterbalanced, uninstrumented stdio batches with matched
local wheel bytecode show Taobao raw RPC paired improvements of **10.9 ms**
(5/6) and **10.4 ms** (6/6). The repeat absolute medians were 273 ms (previous
wheel), 262 ms (new wheel), and 130 ms (peer). F-Droid, below the large-copy
threshold, had a +0.03 ms paired raw median (3/6). An earlier run had unequal
bytecode caches and is not used for the adoption decision. Handles, complete
compact Manifest payloads and catalog are unchanged in the paired check.

The independent tail probe puts about 8 ms between emitting the result and
the last pipe EOF, and 10.2 ms between that EOF and the first poll observing
exit. The Linux snapshot supervisor now makes a single short recheck after
both drains finish, then resumes the normal 10 ms interval if still running.
It never returns on EOF alone, and still checks exit status, limits and
cleanup. Against the inline-only wheel this saved 6.4 ms in the Taobao raw
RPC (6/6 pairs); against the prior wheel the combined change saved 15.1 ms
(6/6) and 40.2 ms startup-to-complete (5/6). The last batch's absolute Taobao
medians were 276/257/137 ms (prior/new/peer) for raw load and 1.521/1.481/1.340 s
for startup-to-complete. The new wheel remains behind the peer in both.
The matched four-CPU tmpfs batches improved raw RPC versus the prior wheel by
5.7 ms on Taobao (5/6) and 2.1 ms on F-Droid (4/6), paired. New versus peer
startup-to-complete medians were 1.358/1.250 s on Taobao and 0.879/0.861 s on
F-Droid; both still lost all six pairs. No four-CPU parity claim follows.
The 139 focused snapshot, runner and worker tests passed both from checkout
and from the exact installed combined wheel. These are separate from the
previous full Linux run.

Separately, a fresh local stdio comparison on F-Droid verified the installed
navigation handoff against the peer: 61 matching Manifest component identities,
byte-identical linked Java for the application class and 343 ordered shared
method/field links. Our 656 links include class and string links; all global
character spans were validated across five pages. Both sides released the
handle and left no temporary files, and the source digest did not change.

Receipts: `artifacts/cold-worker-next/cpu1-profile-final/`,
`cpu1-profile-tail/`, `cpu1-inline-tmpfs-cpu1-bytecode-{matched,repeat}/`,
`cpu1-exit-tmpfs-cpu1/`, `cpu1-combined-tmpfs-{cpu1,cpu4}/` and
`adoption-final-fdroid-navigation-complete/`, under the same root.

### Multi-module AAB and mixed AAR readback

A separate local stdio comparison used the installed wheel and pinned the
same peer revision, first before and then after the RSS change. For the
four-module AAB, both returned the same 11 entry
paths and sizes, all four complete original DEX payloads matching independent
ZIP member SHA-256 values, five unique class descriptors, and the same
16-byte raw resource when requested in one sufficiently large read.

Our default AAB view is base-only. Explicit `module="*"` exposed all four
module Manifest records, including the metadata-only module, two native
library entries and their ABIs, and the 16-byte resource on four continuation
pages. The peer's tool catalog has neither `module` nor `byte_offset`; its
Manifest tool reported a missing root Manifest, although an explicit raw
resource read of a module Manifest worked. It returned an empty native
inventory for those module paths. This is a result for the pinned peer on
this fixture, not an assertion that it cannot read module files.

On the mixed AAR fixture the shared unique class names agreed. Our class
view returned five separate origins (DEX, logical DEX 041, and nested JVM),
and origin diff reported `A` moving from `classes.dex` to `classes2.dex`.
The peer's name-based diff kept `A` common and reported the name change
from `B` to `C`. Neither comparison establishes code-behavior differences.
All four stdio sessions closed without temporary files and retained the
original artifact hashes. The second run verifies the exact final RSS wheel:
`artifacts/cold-worker-next/aab-semantics-proc-rss-v4/receipt.json`.

### Linux process-group sampling follow-up

The snapshot and archive worker supervisors now use a direct `statm` RSS read
on the standard Linux procfs when its PID namespace matches. They still
enumerate the entire process group each time, including surviving members
after the group leader exits. Each selected PID directory is opened before the
relative `statm` read; membership and directory identity are checked again.
An ambiguous record, inaccessible member or nonstandard procfs uses the
original sampler. Memory limits, the 50 ms check interval, cancellation and
process-group cleanup are unchanged. Other workers and platforms keep the
original path. See the [Linux procfs contract](https://docs.kernel.org/filesystems/proc.html).

The snapshot-only trial improved single-CPU raw load, but deferred the cold
legacy sampler to the first Manifest query. Separate instrumented F-Droid
sessions measured first archive sampling at 2.8 ms on the prior wheel versus
46.9 ms with the snapshot-only trial; the parent thread CPU medians were 2.5
and 22.7 ms. This justified extending the same sampler to the archive worker,
not changing the memory threshold. The stage durations are not estimates of
end-to-end savings. Snapshot-only metrics: `proc-rss-v3-phase-cpu1/`.

The combined wheel was compared in six counterbalanced real stdio triplets per
fixture and affinity with the previous installed wheel and pinned peer. The
two local packages used equally fresh bytecode caches. Raw load medians below
are separate from the paired deltas versus the previous wheel; results and
catalogs matched for both local wheels.

| Input, CPU count | Raw load previous / current / peer | Current vs previous paired raw load | Startup-to-complete current / peer |
| --- | ---: | ---: | ---: |
| Taobao, 1 | 248 / 228 / 122 ms | -20.6 ms (6/6) | 1.431 / 1.194 s |
| F-Droid, 1 | 102 / 82 / 37 ms | -20.1 ms (5/6) | 0.943 / 0.817 s |
| Taobao, 4 | 180 / 176 / 100 ms | -7.2 ms (6/6) | 1.337 / 1.155 s |
| F-Droid, 4 | 75 / 82 / 19 ms | +1.0 ms (3/6) | 1.016 / 0.822 s |

The four-CPU F-Droid raw load was effectively unchanged versus the previous
wheel in both batches (+1.0 ms and +0.2 ms paired, each 3/6). Its startup-to-complete
paired delta changed from +35.1 ms to -13.2 ms as pre-load initialization varied;
the small fixture did not show a stable workflow speedup. The 270 focused tests
passed both from checkout and with the exact installed wheel. The RSS tests
exercise reparented members, unreadable or malformed records, same-group PID
reuse, and real over-limit aggregate rejection with cleanup and recovery in
both worker routes. Receipts are under `artifacts/cold-worker-next/` in
`proc-rss-v4-tmpfs-cpu1/`, `proc-rss-v4-tmpfs-cpu4/` and
`proc-rss-v4-tmpfs-cpu4-fdroid-repeat/`.

### AXML projection and cross-device copy follow-up

An isolated Linux `sendfile` candidate preserved both complete SHA-256 reads,
snapshot identity and bounded copies, but did not improve raw Taobao load.
Six packaged stdio triplets per direction put Btrfs-to-tmpfs load at 179/179 ms
and tmpfs-to-Btrfs at 156/157 ms (previous/candidate medians); both lanes won
only three of six and paired deltas were +0.5 and +0.2 ms. The change and its
tests remain in the isolated experiment, not in the product.

The private AXML decoder now reuses the namespace projection while its
ordered state is unchanged, reuses the attribute's qualified name, and takes
a fast path for printable ASCII values. It uses the original normalization
path for other values and retains packing warnings. The bundled `public.json`
replaces XML parsing at decoder import; generation verifies all 2,476 entries
in their original order against the pinned `public.xml`. Both assets remain
byte-identical to upstream. The archive worker still validates binary XML,
strict-parses the rendered XML, and uses the same two whole-file SHA-256 reads.

The namespace/value-only wheel improved first compact Manifest SDK time by
6.4 ms paired on single-CPU Taobao (4/6 wins). With the verified JSON table the
new wheel improved Taobao by 14.0 ms (5/6) and F-Droid by 18.4 ms (5/6) against
`proc-rss-v4`. With four CPUs the respective paired improvements were 13.4 ms
(6/6) and 11.6 ms (5/6). Fresh-process stdio medians (OS cache warm, six
counterbalanced triplets per row):

| Fixture, CPUs | Raw load new / peer | First compact Manifest previous / new / peer | Startup to complete new / peer |
| --- | ---: | ---: | ---: |
| Taobao, 1 | 216 / 116 ms | 516 / 504 / 431 ms | 1.343 / 1.142 s |
| F-Droid, 1 | 79 / 37 ms | 209 / 194 / 178 ms | 0.915 / 0.835 s |
| Taobao, 4 | 165 / 99 ms | 485 / 473 / 438 ms | 1.261 / 1.117 s |
| F-Droid, 4 | 75 / 18 ms | 183 / 171 / 167 ms | 0.884 / 0.776 s |

This is a first Manifest improvement, not raw-load or startup parity.

Exact packaged decoder holdout: 9 APKs, 19 actual XML entries and 64 total
cases, including DEBUG and synthetic framing variants. Prior and current
output bytes, warning status and ordered diagnostic hashes agreed. The direct
printer tests also compare nested namespace rebinds, returned map isolation,
and the XML and diagnostics for printable and control values against the
original external decoder. Receipts under `artifacts/cold-worker-next/`:
`bounded-sendfile-{tmpfs,disk}-cpu4/`, `namespace-value-tmpfs-cpu1/`,
`decoder-json-tmpfs-{cpu1,cpu4}/`, and `decoder-json-parity.json`. The focused
Linux regression suite passed 242 tests against the exact installed wheel.

Separately, the exact new wheel and pinned peer both listed a two-entry JAR and
read the same small text and first 128 KiB of its large binary. The new wheel
reconstructed all 1,048,832 bytes in nine verified pages. The pinned peer's
resource tool returned a correct 1 MiB prefix marked truncated but had no
continuation for the last 256 bytes. Both cleaned up and left the JAR unchanged.
See `resource-continuation-decoder-json/receipt.json` under the same root.

### Small-APK load phase readback

Six alternating instrumented fresh stdio pairs used the exact decoder wheel
and the pinned peer on F-Droid, with the same fixture/output and four available
CPUs. Median time from supervisor entry to the snapshot body was 39.8 ms
(process creation itself was 0.45 ms); the snapshot body took 29.7 ms. Inside
that body, copy plus the first SHA-256 was 14.4 ms, the source reread and second
SHA-256 took 8.5 ms, and ZIP validation/inventory took 5.6 ms. From snapshot
return through supervisor completion was 7.9 ms. The peer's in-process
registry took 21.9 ms with a single full SHA-256 pass. These are probe
medians, not additive savings or substitutes for the uninstrumented results.
See `artifacts/cold-worker-next/current-load-fdroid-cpu4-v3/receipt.json`.

The shared ZIP pathname check now uses direct component comparisons and an
explicit ASCII drive-prefix check. It keeps the single trailing slash rule
and rejects the same C0 controls, backslashes, dot segments, empty segments
and absolute/drive forms. The exact previous and candidate checks agreed on
16,105 generated names and both full APK inventories. In ten paired runs
of the preparation reader, the median stage time moved 23.2 to 18.3 ms
for Taobao and 4.2 to 3.3 ms for F-Droid, with identical recorded contents
and all ten pairs faster on each APK (`zip-path-micro.json`).

In two four-CPU exact-wheel stdio batches, the Taobao load RPC paired
improvements were 8.0 ms (4/6) and 11.2 ms (6/6). The latter batch's
previous/new/peer load medians were 198/185/110 ms. F-Droid's first
batch was effectively unchanged (paired +1.3 ms, 3/6). On one CPU,
paired changes were -2.5 ms for Taobao (4/6) and +0.7 ms for F-Droid
(3/6). The change does not establish a first Manifest speedup. Handle and
complete Manifest values, tool descriptors, fixture hashes and cleanup
matched. The focused 204 tests passed on both checkout and installed wheel.
Receipts are
`zip-path-final-tmpfs-{cpu1,cpu4}/` and `zip-path-repeat-tmpfs-cpu4/`
under `artifacts/cold-worker-next/`.

An isolated first-request experiment warmed one snapshot worker during stdio
startup. It used the same exact decoder wheel on both sides, never refilled
its idle worker after dispatch, and kept the same snapshot/verification code.
On two cores it shortened raw load by 30.2 ms for F-Droid and 28.2 ms for
Taobao (paired, 6/6 each). Startup to complete fell 18.8 and 39.0 ms
respectively (5/6 each). On four cores raw load fell 28.2 and 32.5 ms (6/6),
and startup to complete fell 32.0 and 29.6 ms (6/6 and 5/6). Single-core
Taobao still improved its raw RPC by 27.3 ms (6/6), but startup to complete
regressed 16.0 ms (only 1/6 wins); moving work earlier is not sufficient.
The lifecycle probe confirmed idle expiry, fallback after expiry, active
cancellation and subsequent recovery without a replacement worker. The idle
process used 19.4 MiB RSS (12.3 MiB PSS) before expiring. Parallel slot
pressure and abrupt parent death during the request are not qualified.
The experiment is not in the product; its results cannot be added to the
pathname change. Receipts:
`first-prearm/{exact-cpu02,exact-cpu2,exact-cpu46810,lifecycle-cpu02}/`
under the same root.

### Guarded stdio prearm candidate (not adopted)

The next isolated package used the actual CLI stdio startup path rather than
the profiling overlay. One parked worker borrowed a real concurrency slot;
an ordinary request could evict it, and the first snapshot could transfer
the slot. No worker was replenished. The normal snapshot path converted the
same source to the same private bytes, with the same two complete hashes.

Each four-CPU row is six counterbalanced fresh stdio triplets. Times are load
RPC medians, in ms; the full-flow deltas are paired new minus previous:

| Fixture | Previous / candidate / peer | Paired load delta | Startup to complete delta |
| --- | ---: | ---: | ---: |
| Taobao | 201 / 167 / 115 | -33.2 ms (5/6) | -20.4 ms (4/6) |
| F-Droid | 78 / 53 / 20 | -24.9 ms (6/6) | -15.1 ms (4/6) |

The single-logical-CPU process probe observed no speculative worker.
Single-CPU timing was not a speed win: paired whole-flow changes were
+38.3 ms on Taobao (1/6) and +9.5 ms on F-Droid (2/6), while the load
deltas were about -2.6 ms on both. In one two-thread/same-core Taobao
cell, load improved 24.5 ms (6/6) and the whole flow 41.2 ms (5/6).
These are exact-package observations, not a claim across Linux environments.

The scoped 406 tests passed from the candidate source and wheel. With
`max_parallel=1`, real stdio verified adoption of the parked PID, delayed
fallback, no-load cleanup, unchanged payloads and no scratch residue in
normal shutdown. A parked process used about 19 MiB RSS (9--10 MiB PSS).
The candidate did not qualify for default use: a pipe watcher inside a
stopped worker cannot clean up after hard parent death. In a sealed exact-wheel
probe, the runnable control exited in 5 ms; a claimed and stopped worker
remained stopped for 2.4 s until the harness reaped it
(`first-prearm/stopped-parent-loss-exact-wheel.json`). Startup/idle does
not yet run the normal aggregate memory/output supervisor, and a mixed
v1/v2 CPU configuration can bypass its eligibility check (exact candidate
with simulated cgroup files, `first-prearm/hybrid-cpu-gate.json`). The source and
tests were moved out of the product; product runtime files match the
previous ZIP-path wheel. No defaults were changed.

Receipts: `first-prearm/{final-adopt-cpu4,final-adopt-lifecycle-cpu4-max1,
product-final-cpu1,product-final-lifecycle-cpu1,product-final-smt-taobao}/`;
exact isolated package and source: `prearm-candidate-dist/` and
`prearm-isolated-source/`, all under `artifacts/cold-worker-next/`.

### On-demand copy and scratch follow-up

An isolated candidate scanned the completed private APK's ZIP directory while
the source and copy were fully hashed on independent descriptors. Test cases
covered actual overlap, rejection precedence, a swapped private pathname
after verification, and thread-start fallback. Both exact candidate suites
passed 260 tests, but the four-CPU Taobao load result won only one of six
paired trips (+3.4 ms). An extra live parser may also raise peak memory or
delay the delivery of a failure while the process waits for it to finish.
The experiment was removed from the product. See
`artifacts/cold-worker-next/{zip-overlap-dist,zip-overlap-tmpfs-cpu4}/`.

Separately, altering only the scratch filesystem through the existing
`TMPDIR` setting on the same retained wheel cut Taobao's four-CPU raw load
from 183 ms cross-device to 167 ms on the APK's Btrfs device; the pinned
peer was 109 ms. The paired change was -18.0 ms (5/6). Startup to complete
had only 3/6 wins (-12.8 ms paired), so this is not a whole-flow gain.
The SDK catalog, complete Manifest and handle evidence agreed, except for
the accounted bytes of the private request's scratch pathname. No default
scratch location or limits changed. Receipt:
`artifacts/cold-worker-next/scratch-zip-path-cpu4-final/receipt.json`.
An exact-wheel extent readback confirmed that the same-device private
snapshot shared 91,406,336 mapped data bytes and had no exclusive data
extents; the byte-copy control used that many exclusive data bytes.
Both scratch lanes retained the same 741 Manifest rows after rewriting a
separate test copy of the original. No corpus input was changed.

Unflagged ASCII ZIP names now use UTF-8 decoding, which is byte-for-byte
equivalent to CP437 for this subset. Mixed legacy and UTF-8 archives retain
their names and contents, and malformed flagged UTF-8 is still rejected.
The exact installed reader matched the full inventory, member metadata and
local extents; paired reader medians fell 2.76 ms on Taobao and 0.43 ms on
F-Droid (20/20 wins each). In six separate, four-CPU Taobao triplets, raw
load medians were 183 ms before, 172 ms after and 104 ms for the pinned peer.
Paired raw load fell 9.1 ms (6/6), SDK load fell 17.5 ms (6/6), and the
candidate was still 68.7 ms behind the peer in raw load. Startup through the
first complete Manifest won only 4/6, so no full-flow win is established.
The two full digest checks and complete Manifest and handle payloads were
preserved. Receipts: `artifacts/cold-worker-next/ascii-legacy-zip-reader.json`
and `artifacts/cold-worker-next/ascii-legacy-zip-tmpfs-cpu4/receipt.json`.

The combined wheel below did not reproduce the isolated ASCII cold-load
improvement: Taobao raw load on `/tmp` was 186 ms before, 190 ms after, and
109 ms for the peer (+4.3 ms paired, 1/6 wins against the previous wheel).
In a separate same-wheel scratch test, raw medians were 203 ms cross-device,
198 ms with same-device scratch and 111 ms for the peer (-3.5 ms paired,
4/6 wins against cross-device). The earlier 18 ms scratch reduction did not
repeat at that size; neither change establishes a whole-flow cold-load win.
Receipts: `artifacts/cold-worker-next/load-and-manifest-combined-tmpfs-cpu4/receipt.json`
and `artifacts/cold-worker-next/load-and-manifest-combined-scratch-cpu4/receipt.json`.

### Cold snapshot phase measurements

On the same combined wheel, each fixture used six alternating pairs of fresh
stdio processes for untraced raw RPC, plus a separate instrumented process for
each trial. OS file caches were not flushed. The worker results, original APK
digests, and previously checked comparator projections matched.

| Fixture | Untraced raw RPC, product / peer | Copy | Subsequent whole-file SHA-256 wall | ZIP inspection | Supervisor before / after snapshot |
| --- | ---: | ---: | ---: | ---: | ---: |
| Taobao | 194.9 / 115.6 ms | 38.0 ms | 75.8 ms, two concurrent reads | 17.2 ms | 36.1 / 9.3 ms |
| F-Droid | 88.9 / 22.2 ms | 14.4 ms, including first SHA | 9.3 ms, second read | 4.4 ms | 38.4 / 7.8 ms |

On Taobao, the two digest intervals overlap by 66.5 ms median. Neither their
individual medians nor phase medians should be added to reconstruct RPC time.
The peer's single whole-file SHA took 65.0 ms and does not prove equivalent
snapshot behavior. F-Droid spends more before snapshot processing than in the
copy, both digests and ZIP combined; shrinking its ZIP reader cannot account
for the cold gap. Receipt and per-process trace files:
`artifacts/cold-worker-next/combined-phase-exact-cpu4/`.

### Bounded copy read-ahead

On the existing multicore Linux copy path, overlap reading the next 1 MiB
block with writing the previous one. There is one outstanding write and at
most two 1 MiB data blocks. Successful completion still requires a flushed
copy, two independent full-file SHA-256 checks, identity checks and strict ZIP
inspection. If the first writer cannot start, copy serially; an earlier write
failure still takes precedence over a read-ahead failure. Small artifacts,
single-CPU hosts, and successful reflinks do not take this path.

In the isolated direct Taobao copy probe, the 1 MiB path improved copy plus
both digest checks by 7.7 ms paired (6/6); 512 KiB did not win consistently.
The exact installed wheel reproduced the 1 MiB result in fresh stdio:
Taobao raw load medians were 182.3 ms before, 171.8 ms after, and 107.4 ms
for the pinned comparator. The paired improvement was 7.9 ms (5/6); the
remaining paired gap to the comparator was 62.2 ms. Startup through complete
Manifest won only 3/6. F-Droid raw load changed +0.4 ms paired (3/6), and
its control flow did not exercise the new copy path. Product payloads,
tool catalogs, comparator projections and scratch cleanup were verified.
The canonically rebuilt final wheel reproduced the Taobao direction in a
second six-triplet cell: 166.8 ms before, 164.8 ms after, 101.2 ms peer; the
paired change was -5.6 ms (4/6), leaving a +64.2 ms paired peer gap. These
cells do not establish a consistent full-workflow improvement.

Six separate Linux `wait4` pairs with the standard worker bootstrap and
the same 2 GiB limit showed 21,900 vs 21,862 KiB median peak RSS. This
single-sample repeat is not a general memory claim. Receipts:
`artifacts/cold-worker-next/{copy-lookahead-tmpfs-cpu4/receipt.json,
copy-lookahead-final-tmpfs-cpu4/receipt.json,copy-lookahead-tmpfs-cpu4.json,
copy-lookahead-rss-cpu4.json}`.
The final installed wheel passed 356 focused tests with the pinned engine,
JADX 1.5.5 and JDK 17 (`copy-lookahead-final-wheel.xml`), including overlap,
short writes, I/O errors, growth, truncation and writer startup fallback.

### Small APK load setup and native worker experiment

The refined F-Droid profile measured 9.8 ms for the first parent-side
`containers` import, out of 10.9 ms outside the snapshot supervisor. The
parent needed only two budget/module validators. They now live in a small
policy module with their original limits, result and errors, and remain
available through the original module. The fresh-process regression opens
and closes a real fixture while both parser modules stay unimported in the
parent. The first SDK `tools/list` was 27.2 ms versus 5.8 ms for the peer;
parsing and protocol validation, not descriptor construction, dominated.
The catalog was not shortened. Profile:
`artifacts/cold-worker-next/fdroid-parent-exact-cpu4/receipt.json`.
With only the policy change, the exact wheel's raw F-Droid load medians were
77.2 ms before, 65.4 ms after, and 19.6 ms for the peer. Paired load fell
10.5 ms (6/6); Taobao fell 7.4 ms paired (4/6). Neither fixture established
a consistent startup-to-complete-Manifest gain. Full handles, catalogs,
Manifests and scratch cleanup matched. Receipt:
`artifacts/cold-worker-next/container-policy-tmpfs-cpu4/receipt.json`.
The exact installed policy wheel passed 377 focused tests, including the
fresh-parent import regression (`container-policy-wheel.xml`, same directory).

Separately, an isolated, on-demand Rust process replaced only the Linux
snapshot subprocess command in a pair of wrappers around the same installed
wheel. It kept the supervisor, two whole-file digests, private storage and
identity checks. The prototype admits a conservative classic ZIP subset and
can exec the existing worker before snapshot writes for unsupported inputs;
it does not retry detected mutation after copying. A bounded native census
does not perform member decompression or replace any later reader.

Six counterbalanced, real stdio triplets per fixture, warm OS file caches:

| Fixture | Raw load median: Python / native / peer | Native paired vs Python | Native paired vs peer |
| --- | ---: | ---: | ---: |
| F-Droid | 75.1 / 38.2 / 19.4 ms | -37.5 ms (6/6) | +18.8 ms |
| Taobao | 164.1 / 125.6 / 104.6 ms | -38.3 ms (6/6) | +20.7 ms |

Both inputs used the ELF in all measured trials. Product handles, tool
catalogs, complete Manifests and cleanup matched. Direct tests separately
verified both real file hashes and seven exact fallback cases. A worker
stopped while blocked on a private test FIFO died when its parent was
killed, and its address-space limits matched the configured 2 GiB. Changing
an already-copied byte in a disposable source while the native worker was
stopped produced `input_changed`, no fallback and no partial snapshot.
These are scoped probes; the native worker is not packaged or enabled.
This local ELF requires `GLIBC_2.34`. Binary compatibility, the wider
error, mutation and timeout matrix, and ordinary installation still require
acceptance. See
`artifacts/cold-worker-next/native-snapshot-probe/{stdio-exact-cpu4/receipt.json,
acceptance-cpu13.json,parent-loss.json,mutation-cpu13.json}`.

### Installed native snapshot candidate (isolated)

The static Linux x86-64 candidate is packaged separately from the product.
Its wheel selects native only with `DROIDASC_MCP_SNAPSHOT_BACKEND=native`;
default, alternate interpreters and Python startup customization keep the
ordinary path. Missing, non-executable or invalid ELF files fall back after
a failed exec, with one successful worker launch. The Rust worker now uses
CPU affinity for the same copy/hash dispatch, falls back to serial hashing
when its hash thread cannot start, and anchors private writes and cleanup
in directory descriptors. Preflight uses the configured soft limit;
before a fallback exec both inherited limits and the parent-death signal
are restored. A confirmed input mutation is rejected without replay.

The executable's wheel `RECORD`, `0755` mode and installed bytes matched
the sdist seal. The sdist also binds the Rust source, `Cargo.toml` and lock
file. The ELF has neither `PT_INTERP` nor `DT_NEEDED`. In offline containers,
the same ELF handled F-Droid on Alpine/musl, CentOS 7/glibc 2.17 and Debian
12/glibc 2.36; each read the same host kernel, so this is not an older-kernel
test. An offline Bookworm `pip install --no-deps` independently verified
the installed worker and exact ZIP-comment fallback. A separate installed
layout probe covered missing, non-executable and invalid ELF, plus default,
alternate interpreter and startup-hook selection. Fault probes verified
address-limit rollback, canonical permission errors before copying and
rejection of a source mutation without leaving a partial snapshot.
The staged wheel passed 136 focused tests with the backend left at its
Python default (`default-wheel-tests.xml`).

Six counterbalanced, fresh stdio triplets per fixture used the exact wheel
for both product arms. The installed selector itself chose the real child;
process executable/inode and the worker success marker verified 6/6 native
hits per fixture. The handle, complete compact Manifest and catalog were
unchanged apart from the usual per-run handle ID.

| Fixture | Raw load medians: Python / native / peer | Native paired vs Python | Native paired vs peer |
| --- | ---: | ---: | ---: |
| F-Droid | 65.9 / 28.6 / 19.7 ms | -37.4 ms (6/6) | +9.2 ms |
| Taobao | 155.2 / 114.5 / 104.3 ms | -39.1 ms (6/6) | +8.4 ms |

Startup through the first complete Manifest still trailed the peer by
66.9 ms on F-Droid and 79.7 ms on Taobao (paired). These tests do not prove
universal packaging or behavioral parity. The main tree still uses the
existing worker; nothing was published. Receipts and isolated packages are
under `artifacts/cold-worker-next/native-snapshot-packaging/`.

#### First APK load repeat

An independent repeat of the exact wheel and pinned peer used six fresh
stdio triplets per APK, four CPUs and warm OS file caches. These are raw
`artifact_load` RPC times: no MCP initialization, tool discovery or Manifest
query is included.

| APK | Default Python / opt-in native / peer | Native paired vs Python | Native paired vs peer |
| --- | ---: | ---: | ---: |
| F-Droid | 66.0 / 27.9 / 18.9 ms | -38.7 ms (6/6) | +8.8 ms |
| Taobao | 153.0 / 112.5 / 102.5 ms | -41.2 ms (6/6) | +9.9 ms |

The default load is still about 3.5 times the peer latency for the small APK
and 1.5 times for Taobao. Earlier separate phase traces explain the different
profiles: Python worker startup dominates the small-file excess; copy and
full-file verification dominate inside the large-file worker. The peer opens
and hashes the original in-process; its timing does not measure an equivalent
private snapshot. No memory limit or hash pass was removed in the candidate.
All 12 candidate RPCs selected the installed ELF, with matching product
handle results. This repeat did not change the default. Receipt:
`artifacts/cold-worker-next/native-snapshot-packaging/stdio-load-focus-cpu4-20261130/receipt.json`.

Two isolated checks scope the next change. On x86-64 with only the selector's
machine value overridden to `aarch64` or `ppc64le`, explicit native selection
did not try the ELF; the installed Python worker returned the same F-Droid
snapshot digest and entries. This is selector coverage, not a target-platform
install test (`non-x86-selector-emulation-cpu13.json`, same package directory).
For Taobao, a separate 12-round probe of both full digests found paired
changes of -1.3 ms (256 KiB `readinto`) and -0.3 ms (1 MiB `readinto`) versus
the existing loop. Both kept the same hashes, descriptors and checks. This
microbenchmark does not justify adopting the loop change or claiming a load
RPC win (`artifacts/cold-worker-next/load-digest-buffer-taobao-cpu4-20261130.json`).

#### Installed snapshot lifecycle and distribution checks

The original staged wheel (`d82ab495...`) now has a dependency-resolved
installation check. An empty Linux x86-64 venv installed it with normal
offline dependency resolution from the local cache (38 distributions, no
`--no-deps`). F-Droid and Taobao each performed `load_artifact` and
`close_artifact` through the installed stdio entrypoint twice. Kernel exec
traces verified one Python worker in default mode and one packaged ELF when
enabled. Handles and source/snapshot digests agreed, and close removed the
private data and worker. The resolved SDK versions differ from the timing
environment, so this is not a timing repeat or a cold-cache install claim.

In a separate installed stdio probe, the verified ELF was stopped after
writing the first 1--3 MiB of Taobao. MCP cancellation, an actual supervisor
timeout, and killing only the worker all removed the partial file and worker.
The same server loaded and closed a fresh handle afterward, with one worker
and one allowed session. A direct `SIGKILL` of the server also killed the
stopped worker, but **did not remove the already named 3 MiB partial**. The
harness, not the product, cleaned that directory. A standalone `O_TMPFILE`
probe on local tmpfs and Btrfs demonstrated anonymous write, process death
without a named partial, and verified-byte publication. It is not used by
the product and does not cover other filesystems or leftover request metadata.

The live worker retained its 2 GiB soft and hard `RLIMIT_AS`. Forcing only
2 MiB on a separate F-Droid load reproduced a Rust buffer allocation abort
surfacing as a generic supervisor failure, rather than the ordinary resource
limit error; both backends cleaned their scratch. The default 2 GiB path
loaded successfully. A live address-space check does not by itself exercise
the aggregate RSS alarm.

Receipts under `artifacts/cold-worker-next/native-snapshot-packaging/`:
`clean-offline-stdio-cpu13.json`, `installed-lifecycle-cpu4.json`,
`installed-memory-errors-cpu13.json`, and `unpublished-fs-probe.json`.

The exact original sdist also reproduced the same ELF byte-for-byte in a
fresh offline build with the same host toolchain. All 15 target crate hashes
matched the lockfile. The link includes glibc and libgcc; the staged wheel
does not yet include reviewed static-runtime distribution materials.
`rebuild-offline-provenance-x86_64.json` records the scope and toolchain.
A separate packaging experiment built a source-only canonical sdist and
default wheel, then derived a separately staged Linux x86-64 wheel that
adds only the sealed optional payload and corresponding `RECORD` rows.
Both installed with the expected payload and mode; unsupported platform tags
and hash mismatch were rejected by the packager. See
`platform-wheel-split/{platform-split-receipt.json,platform-split-stdio.json}`.
All four combinations of the two installed wheels and selector settings
loaded and closed the same F-Droid snapshot. Explicit native on the package
without the ELF fell back to one successful Python launch. The two staged
wheel builds share the same filename and distribution coordinates and are
not two simultaneously publishable variants.

The shared native copy/hash buffer allocation was then made fallible in a
separate patch. The 2 MiB failure now unwinds scratch before emitting the
canonical memory marker and exits without falling back. This covers the
shared 1 MiB and 256 KiB buffers, not all possible Rust allocation errors.
Installed wheel `9c922b8...` passed the same three recoverable stdio faults,
the 136 Python-default tests, and the narrow low-limit diagnostic repro.
Abrupt server death still left the named partial; neither two-hash semantics
nor Python default selection changed. See `fallible-buffer-dist/` and
`fallible-buffer/direct-buffer-validation-cpu13.json`.

In six fresh stdio triplets per APK, the revised wheel selected the native
child all 12 times. Raw RPC medians were 80.9 / 30.4 / 20.3 ms on F-Droid and
178.5 / 132.7 / 113.7 ms on Taobao (Python default / opted-in / pinned peer).
Paired deltas versus Python were -50.4 and -35.9 ms (6/6 each); the peer was
still ahead by 9.7 and 14.9 ms paired. This is not directly comparable to
the previous ambient timing cells. Receipt: `stdio-fallible-buffer-exact-cpu4/receipt.json`.
An independent six-pair native-to-native comparison measured the buffer
patch at -1.6 ms paired on F-Droid and -1.0 ms on Taobao. Handles and later
Manifest outputs matched. The small differences are not a separate
performance claim. Receipt: `fallible-buffer-dist/exact-native-pair-recheck-cpu4/receipt.json`.
All of these remain local qualifications, not a release or a real non-x86
installation.

#### Anonymous native APK snapshot publication

The next native candidate opens a private [unnamed file](https://man7.org/linux/man-pages/man2/open.2.html)
through the anchored `input` directory. It still finishes both whole-file
SHA-256 checks, the second ZIP inventory, descriptor and source identity
checks, and response construction before giving the snapshot a name with
`linkat`. Publication verifies the expected zero-to-one link count and the
same inode, length, mode and modification time. Unsupported open/link can
fall back only before copying and after the private directory was rolled back.
Failure to unlink the empty preflight canary cannot replay Python. Cleanup
retries only on the owned inode. After byte copy starts, a write or final
publication failure cannot replay the load.

The installed wheel (`2561e38f...`, ELF `1ee9ea60...`) was paused after
writing anonymous Taobao bytes, then interrupted through actual stdio. On
tmpfs, cancellation, a supervisor timeout and `SIGKILL` of only the worker
removed scratch; the same one-slot server could load and close a new handle.
Btrfs also passed worker death and recovery. Hard parent death while the worker
had written 2 MiB left **no named partial APK** on either filesystem. The hard
kill still left an empty `input` directory and `snapshot-request.json`; the
harness removed those. Death **after** final publication may leave a complete
verified file. This is not a guarantee of deleting every orphaned session.

Direct checks of the same installed ELF covered normalized Python/native
handle and digest equality, forced unsupported preflight linking, a single
canary unlink failure, write failure after 1 MiB and publication failure after
copying the entire file. These synthetic syscall failures were limited to
disposable owned fixtures. Receipts under
`artifacts/cold-worker-next/native-snapshot-packaging/unpublished-snapshot-amended-dist/`:
`stage-receipt.json`, `installed-anonymous-lifecycle-{tmpfs,btrfs}.json`,
`direct-anonymous-final-cpu13.json` and `direct-canary-unlink-final-cpu13.json`.
A fresh dependency-resolved offline install of this same wheel also passed
both APKs with the Python default and opt-in ELF, including full private SHA,
handle equality, close, and process/scratch cleanup. See
`clean-offline-stdio-final-cpu13.json` in the same directory.
The cross-device fixtures are real tmpfs and Btrfs on the same kernel; other
hosts may use the Python fallback. No default or release changed.

Six fresh stdio triplets per APK compared Python default / anonymous native /
pinned peer. Raw RPC medians were 105.1 / 37.6 / 23.7 ms on F-Droid and
206.4 / 185.5 / 134.0 ms on Taobao. All 12 native RPCs chose the verified ELF.
Paired native-minus-peer gaps were +13.5 and +56.7 ms. The host was variable
in this batch; in a separate same-load six-pair Taobao comparison against the
previous native worker, anonymous publication changed the paired median by
+0.2 ms. These tests do not establish a new native latency improvement or
parity. Receipts: `stdio-unpublished-amended-cpu4/receipt.json` and
`unpublished-snapshot-amended-dist/exact-native-taobao-pair-cpu4/receipt.json`.

A separate large-copy probe used one bounded 1 MiB read-ahead slot while a
writer handled the previous slab. It still flushed before hashing both
descriptors. Four Rust tests covered ordered overlap, write-error precedence,
truncation/growth and allocation failure. Direct Taobao traces verified a
single writer thread, or one complete serial copy when the writer could not
start; F-Droid stayed serial. The first six-pair installed Taobao run favored
read-ahead by 20.2 ms paired (4/6) but its unpaired median was higher. The
repeat was 7.7 ms slower paired (2/6). No stable load win was observed, so
this was not combined with the anonymous candidate. See
`large-copy-read-ahead/direct-copy-validation-cpu57.json` and
`large-copy-read-ahead-dist/{exact-native-copy-pair-cpu4,exact-native-copy-repeat-taobao-cpu4}/receipt.json`.

#### First APK load without a follow-up query

The new load-only harness sends plain stdio `initialize`, `load_artifact`
and `close_artifact` to a fresh process each time. The load timer excludes
initialization, schema discovery, manifest queries, and instrumentation. Separate
untimed runs verify the chosen worker, the full private snapshot digest, and the
SDK response schema. Each timed load also checks the public handle and cleanup.
Six counterbalanced runs per APK on four CPUs used warm OS file caches:

| Fixture | Python default | Opt-in native | Pinned `asc-mcp` | Paired native-minus-peer |
| --- | ---: | ---: | ---: | ---: |
| F-Droid (12.4 MB) | 75.5 ms | 30.9 ms | 22.8 ms | +10.5 ms |
| Taobao (91.4 MB) | 176.6 ms | 124.3 ms | 109.4 ms | +15.6 ms |

The native worker beat Python in all six pairs for each APK. The peer
does not create the same verified private copy, so the comparison is not
between equivalent snapshot guarantees.

In a separate six-run installed diagnostic, Taobao spent median 64.0 ms
copying and flushing, 84.6 ms verifying the two whole-file SHA-256 digests,
and 1.5/1.8 ms in original/snapshot ZIP inventories. On F-Droid, copy plus
the inline first digest took 13.6 ms and the other digest took 9.0 ms. The
exact, unmodified ELF returned from the supervisor about 0.2 ms after pipe
EOF on both APKs. RSS sampling overlaps worker execution, so its elapsed
time is not an additional serial stage; the largest observed RSS sample was
2.7 MiB (sampled, not peak). No limit was hit. Instrumented stage medians
are not additive and should not be compared directly with raw RPC medians.

Receipts under `artifacts/cold-worker-next/native-snapshot-packaging/`:
`load-only-baseline-cpu4/receipt.json`, `native-phase-probe-dist/phase-cpu4.json`
and `unpublished-snapshot-amended-dist/supervisor-phase-cpu4.json`.

The exact base ELF executes SHA-NI on this host. A 64 KiB digest buffer for
files at least 32 MiB (instead of 256 KiB) saved 6.7 and 5.8 ms paired in
two digest-only probes. Installed traces confirmed both full-file reads and
their EOF checks still happen. That did not transfer consistently to the
Taobao RPC: +3.5 ms paired in six trials (2/6 wins), then -1.2 ms in twelve
(8/12 wins), with a slightly higher unpaired median in both batches. The
64 KiB change is not adopted. See `sha-throughput/`,
`large-hash64/direct-hash-blocks-cpu13.json` and
`load-only-hash64{-cpu4,-repeat-cpu4}/receipt.json`.

The isolated ZIP witness candidate compares the exact preflight EOCD, locator
probe and central directory bytes after both whole-file digests. It reuses the
inventory only on a match; a raw difference goes through the old parser. Both
APKs' verified private SHA and normalized handles matched the control. At a
2 MiB cap the compared F-Droid runs both returned the same memory error and
left no scratch. Taobao gained 1.4 ms paired (6/6), while F-Droid regressed
1.1 ms paired (2/6 wins). This small optimization is not adopted: it adds an
optional bounded witness and a `pread64` compatibility edge, and does not
close the peer gap. See `census-proof-reuse-dist/direct-census-final-cpu57.json`
and `load-only-census-cpu4/receipt.json`.

The rebuilt wheels have different `_dexscan.abi3.so` bytes. Untimed Taobao
stdio traces across each server and its children verified that neither the
control nor either candidate opened that extension during load and close.
They did launch the expected sealed snapshot ELF. See
`large-hash64/{raw-load-dexscan-open-cpu13,census-raw-load-dexscan-open-cpu13}.json`.

Local `sendfile` also copied the real Btrfs source into the anonymous tmpfs
file. An eight-pair Rust copy-only test preserved size/EOF checks and
verified every copied file afterward. It found no copy gain: +1.1 ms paired
(3/8 wins) vs the 1 MiB userspace loop. It was not adopted or added to the
worker. See `fd-copy-taobao-btrfs-tmpfs-cpu13-v1.json`.

The default Linux Python snapshot worker is already stdlib-only apart from
small local modules. Its F-Droid path does not import the AAR container
handler or the large-copy thread helper. The earlier interpreter `-S`
experiment did not produce a F-Droid win and is not a supported shortcut
around startup customization. The isolated native path remains the larger
verified first-load improvement; these follow-ups did not change the
default backend or produce a release.

An isolated Python install comparison of wheel `6d49758c...` tested
`uv pip install --compile-bytecode <wheel>` on Linux/CPython 3.13. Wheel
members remained byte-identical and the default Python worker used the
generated `.pyc` files. With automatic cache writes disabled equally, two
F-Droid warm-file-cache sets found raw first-load paired medians of -14.8 ms
(8/12 wins) and -7.3 ms (8/8). With fresh writable installs in a separate
sandbox, the initially uncompiled install generated 29 caches during the
normal program run. Its measured raw RPC gap was then only 2.5 ms paired
(6/8). Spawn-to-handle improved 76.8 ms paired (6/8) but was noisier, with
most of the difference during MCP initialization. The isolated install cost
101 ms and about 1.2 MiB of additional disk. Compile with the deployment
interpreter, since bytecode cache tags are version-specific. This is an optional
install-time step for short-lived or read-only deployments, not a product
default change. Receipts under
`artifacts/compact-xml-parity-20261130/python-bytecode-load/`.

For the current DEX/AAR wheel `d060ad75...`, six balanced raw stdio trials
per APK compared exact installs of that wheel (0 or 83 initial `.pyc` files)
and the pinned peer on CPUs 8 and 10. Automatic bytecode writes were disabled
equally. Default Python / precompiled / peer raw load p50s were
68.8 / 63.7 / 19.4 ms on F-Droid and 167.7 / 162.5 / 105.3 ms on Taobao.
The precompiled install improved the paired median by 4.3 ms (6/6) and
9.1 ms (5/6) respectively, and still lost all six rounds per APK to the peer.
No Manifest query, process initialization time or SDK schema discovery is
counted in these load RPC numbers. The witness runs attest that the product
used the Python worker and the private SHA-256 matched. Receipt:
`artifacts/competitive-envelope-20261130/default-peer-cpu810/receipt.json`.

#### Installed console and static runtime qualification

The sealed GNU worker wheel (`2561e38f...`) passed six generated-console
stdio loads in a network-disabled Bookworm container, with actual OverlayFS
scratch, UID 65534, zero capabilities and the default seccomp profile. Both
APKs launched the expected Python worker by default and the sealed ELF
when explicitly enabled. With the same mode-0755 ELF on a real `noexec`
mount, the kernel returned `EACCES` and the installed console loaded once via
Python. Kernel exec observations, normalized handles, private SHA-256 and
cleanup all matched. This is x86-64 user-space and filesystem evidence on the
same host kernel, not an older-kernel or different-architecture test.

The unchanged Rust source and lock also built a separate x86-64 musl static
PIE (`bdd225ac...`), packaged in isolated wheel `8a0332b8...`. The genuine
`-static -pie` link yields a position-independent ELF with no interpreter or
needed dynamic libraries; the initial static non-PIE build was not staged.
A clean offline dependency-resolved install loaded both APKs through
stdio with the default Python and opt-in Rust workers, verified the actual
exec paths and private SHA-256, then closed and cleaned scratch. This offers
another native build path, not distribution approval or a default change.

The installed musl worker also passed Taobao cancellation, timeout and
worker death with successful reuse of the same server. Hard parent death
mid-copy left no named partial APK; the harness removed the residual empty
directory and request metadata. Direct fault checks covered unsupported
preflight linking (clean Python fallback), write failure and final publish
failure (no fallback or published file). At a deliberately small 2 MiB
limit F-Droid reported the worker-memory limit and cleaned up; the 2 GiB
default worked for both backends. These are local qualification checks, not
new settings or universal low-memory behavior.

Six counterbalanced raw warm-file-cache load comparisons per APK paired
this musl ELF against the sealed GNU ELF and the pinned peer. Musl minus GNU
paired medians were -2.9 ms on F-Droid (5/6) and -4.0 ms on Taobao (3/6);
musl still trailed the peer by 9.7 and 19.2 ms paired. This does not show a
stable large-APK gain or a reason to change the currently staged choice.

Separately, an isolated GNU candidate lowered the threshold for running the
two existing full SHA-256 passes concurrently from 32 MiB to 8 MiB. Across
12 balanced warm-file-cache F-Droid loads on two CPUs, it improved 4.8 ms
paired against the staged worker (9/12), still trailing the peer by 6.2 ms
(4/12). It was not adopted: at a deliberately configured 4 MiB worker
limit, the staged worker succeeded but the candidate spawned a thread and
failed allocating hash buffers. At 3 MiB the candidate did not spawn the
thread and the serial fallback succeeded; both variants cleaned their
scratch. Raw trials and the allocation trace are under
`artifacts/cold-worker-next/native-snapshot-packaging/small-parallel-hash8/`.

The follow-up reserves one 512 KiB slab before spawning the optional helper
only for 8–32 MiB on multicore. Failed allocation or thread setup takes the
serial path; large-file policy and single-core behavior stay unchanged. A
first reserve-before-spawn implementation passed 4 MiB but still regressed
at 2912 KiB because the ELF occupied an additional mapped page. The lean
shared-implementation wheel `0982d01a...` has the same rounded mapped image
as the control. It matches the control at 32 tested points from 2–3 MiB and
at all eight installed limits from 2 MiB to 2 GiB. At 4 MiB it completes
serially; at 6 MiB the helper is observed. Traces verify both full source and
private-snapshot reads at multiple limits; no memory setting was raised.

Twelve balanced stdio rounds per APK on CPUs 4 and 6 gave F-Droid control /
lean / peer medians of 27.48 / 23.05 / 19.39 ms. The lean candidate improved
4.29 ms paired (11/12) and remained 3.95 ms behind the peer (0/12). Taobao
did not show a stable gain from the size-limited change (-1.52 ms paired
against control, 7/12) and remained 16.55 ms behind the peer paired.
F-Droid installed lifecycle checks also passed cancellation, timeout, worker
death and same-server reload; parent death left no named partial APK. Direct
fault checks covered unavailable preflight linking, anonymous-file writes
and late publication. The parent-death harness removed residual empty
scratch and request metadata.
The exact GNU x86-64 worker is staged in isolation, not the product default
or a release. Build, boundary and raw timing receipts:
`artifacts/cold-worker-next/native-snapshot-packaging/small-parallel-reserved-lean/`.

#### Current package with the optional worker

The launcher now recognizes `DROIDASC_MCP_SNAPSHOT_BACKEND=native` for the
local Linux x86-64 development wheel with the packaged worker. It uses the
same supervised process group, pipe handling and memory setting; custom
interpreters, startup hooks, other worker modules and other platforms keep
their existing paths. Python remains the default. When the option is set on
the canonical wheel `f54e4921...`, which contains no native payload, a real
exec trace shows the unavailable native file followed by exactly one
successful Python worker. The parent never retries a successfully started
native process on error.

The local optional wheel `cd844aa7...` differs from that exact canonical
wheel only by the lean ELF, its source/ELF seal and wheel `RECORD`. Six
balanced stdio rounds per APK on CPUs 8 and 10 timed raw first load with
warm file caches, excluding init and Manifest. On the same staged wheel:

| Fixture | Python default | Optional native | Pinned peer | Paired native-minus-peer |
| --- | ---: | ---: | ---: | ---: |
| F-Droid | 68.84 ms | 24.27 ms | 20.39 ms | +4.19 ms |
| Taobao | 209.30 ms | 138.70 ms | 123.40 ms | +14.11 ms |

Native improved the paired median against the Python default by 44.21 and
70.88 ms respectively (6/6 each); it did not beat the peer on either APK.
Every timed load checked the handle and cleanup. Separate instrumented
launches attest worker selection and full private-snapshot SHA-256. Current
wheel F-Droid cancellation, timeout, worker kill and same-server reload
passed. Parent kill left no named partial, but the harness removed residual
empty scratch/request metadata. These are local x86-64 tests, not a change to
default distribution or a release approval. Receipts under
`artifacts/competitive-media-20261130/`: `native-wheel/stage-receipt.json`,
`current-native-peer-cpu810/receipt.json`, `native-lifecycle-fdroid-cpu46.json`,
`canonical-snapshot-fallback-cpu46.json`, `targeted-source.xml` (467 passed).

The exact same optional wheel `cd844aa7...` later passed six generated
console runs on network-disabled Bookworm/glibc 2.36 with actual OverlayFS
scratch, UID/GID 65534, no capabilities, no-new-privileges and seccomp.
F-Droid and Taobao each used the expected Python default or optional native
worker. On a real `noexec` mount, the same executable gave kernel `EACCES`
and each load used exactly one successful Python worker. All six verified
the normalized handle, complete private SHA-256 and scratch cleanup. This
uses the same host x86-64 kernel, not an older kernel/ARM test, and the
resolved MCP 2.3.0 environment is not the pinned timing lane. Receipt:
`artifacts/competitive-media-20261130/native-platform/overlay-noexec-cpu46.json`.

#### Reproducible source-built local wheel

The [local builder](LOCAL_SNAPSHOT_WHEEL.md) builds the locked worker from
the canonical source distribution, checks static PIE linkage and attaches
the payload, build seal and notice to the matching canonical wheel. Two
offline builds using separate Cargo homes, vendor directories and source
extractions produced the same local wheel `159188e7...` and ELF
`bcdb9318...`. The standard wheel `8fb87970...` contains no native payload;
only a local wheel built with `--prefer-native` selects it without an
environment variable. `DROIDASC_MCP_SNAPSHOT_BACKEND=python` overrides it.

Exact installed wheels, six balanced fresh stdio rounds per APK on CPUs 8
and 10, warm file cache, Btrfs inputs and cross-device tmpfs scratch. Raw
`load_artifact` RPC excludes startup, initialization and Manifest:

| Fixture | Forced Python | Package-selected native | Pinned peer | Paired native-minus-peer |
| --- | ---: | ---: | ---: | ---: |
| F-Droid | 76.1 ms | 27.1 ms | 28.2 ms | +0.3 ms (3/6 wins) |
| Taobao | 198.3 ms | 130.7 ms | 120.7 ms | +10.7 ms (1/6 wins) |

Paired gains against forced Python were 45.9 ms and 70.7 ms (6/6 each).
Separate untimed exec traces and private hashes verify all product lanes,
including the canonical default. The peer hashes its original in place
and keeps the source path; our handle points at a verified private copy.
This establishes different work on the critical path, not the exact
allocation of the remaining timing gap. A separate earlier Taobao run
using the standard `484847ee...` found no win from staging the source on
tmpfs: +48.4 ms paired including staging, 0/6 wins. Keep the existing
input path. Receipts: `artifacts/competitive-packaging-20261130/`
(`preferred-vs-python-peer-cpu810/receipt.json`, `package-selection.json`
in the same run directory and `targeted-source.xml`, 335 passed), and
`artifacts/competitive-inventory-20261130/source-tier-break-even/taobao-main-cpu13/receipt.json`.
Nothing was published; timings are not a cold-disk or platform-wide claim.

For the same `159188e7...` wheel, six real console cases on network-disabled
Bookworm OverlayFS (non-root, no capabilities) checked both APKs with native,
forced Python, and Python fallback after a genuine `noexec` kernel denial.
Full private hashes, response fields and cleanup agreed. F-Droid cancel,
timeout and worker death cleaned and reloaded; parent `SIGKILL` left request
metadata but no partial APK. Injected mid-write and final-link failures did
not publish or replay. Receipts under
`artifacts/competitive-media-20261130/native-source-build/`: `final-preferred-overlay-noexec.json`,
`final-preferred-lifecycle-fdroid.json`, `final-preferred-direct-fdroid.json`.

#### Native hot paths and eligible inputs

Taobao direct worker, 9 alternating pairs on CPUs 4 and 6, Btrfs input
and tmpfs private snapshot with warm file caches. The exact installed ELF
took 104.00 ms (instrumented: 104.12 ms). Copy plus flush took 38.54 ms and
the concurrent whole-file digest pair 60.75 ms. The two ZIP directory
censuses took 1.25 and 1.19 ms; final publication and identity about
0.03 ms. A separate per-leg, 12-pair diagnostic attributed about 49 ms to
SHA updates in each digest and 12-15 ms to reads. These stage observations
are not stdio or competitor RPC measurements.

Overlapping the whole source digest with the copy (keeping a separate
complete read of the private file) slowed Taobao by 2.11 ms paired in the
repeat, 3/12 wins. Replacing only the digest engine with a cached `ring`
candidate gained 1.01 ms paired on Taobao but lost 0.74 ms on F-Droid in
12 pairs per fixture. Neither is adopted. Receipts under
`artifacts/competitive-packaging-20261130/`: `native-taobao-phase/receipt-cpu4,6.json`,
`native-digest-legs/receipt-cpu4,6.json`, `native-source-digest-overlap/direct-repeat-cpu810.json`,
and `native-ring-sha/receipt-cpu4,6.json`.

A separate candidate copies two nonoverlapping file ranges concurrently
with one 1 MiB slab total, then runs both independent full digests as before.
On Taobao, copy-only measured 39.0 to 25.2 ms (paired -13.3 ms, 12/12),
and installed raw stdio p50 was 115.7 / 103.5 / 106.1 ms for existing native,
candidate and pinned peer (candidate vs peer paired -3.4 ms, 5/6). The
candidate is **not adopted**: the larger ELF changed the 2912 KiB F-Droid
worker outcome from success to a worker-memory error even when the copy
lane was not eligible. Its path eligibility did not raise the configured
limit. Receipts under `artifacts/cold-worker-next/native-snapshot-packaging/large-copy-offset-halves/`:
`direct-taobao-cpu13.json`, `taobao-rpc-cpu13/receipt.json`, and
`exact-validation-cpu13.json`.

In two fresh holdouts on CPUs 8 and 10, the same candidate improved
Syncthing by 5.9 ms paired (5/6) and Termux by 21.0 ms paired (6/6)
against the installed native control, but trailed the peer by 24.3 ms and
38.4 ms respectively (0/6 each). The protected snapshot still did extra
work. Receipt: `artifacts/competitive-packaging-20261130/offset-copy-holdouts-cpu810/receipt.json`.

The current source-built local wheel `6b5ad1da...` contains the smaller
parallel-copy worker `44658e99...`. Copy and digest now share a single
thread-launch implementation, removing the earlier address-space regression.
The Rust lane uses two disjoint positional copy ranges only for eligible
large multicore inputs with tmpfs scratch and enough headroom under the
existing cap. Otherwise it copies serially; both full digest passes and
publication checks are unchanged. Six counterbalanced fresh stdio runs per
fixture used package-selected workers, warm files and CPUs 8 and 10:

| Fixture | Previous native p50 | Current native p50 | Peer p50 | Current paired vs previous | Current paired vs peer |
| --- | ---: | ---: | ---: | ---: | ---: |
| Taobao | 118.8 ms | 101.0 ms | 104.4 ms | -21.4 ms (6/6) | -0.2 ms (3/6) |
| F-Droid | 23.7 ms | 24.9 ms | 19.6 ms | 0.0 ms (3/6) | +4.5 ms (1/6) |
| Syncthing | 78.3 ms | 71.8 ms | 50.1 ms | -7.3 ms (6/6) | +21.4 ms (0/6) |
| Termux | 145.0 ms | 128.5 ms | 82.1 ms | -16.5 ms (6/6) | +45.8 ms (0/6) |

All 14 sampled worker memory outcomes matched the previous executable,
including F-Droid at 2912 KiB. Untimed checks covered a refused helper launch,
write failure, short source, source growth, cancellation, timeout and worker
death during positional copying. Hard parent death left no published APK;
the harness removed the request metadata. Untimed exec and open traces
confirmed that the `_dexscan` extension (whose bytes differed between the
canonical rebuilds) was not opened in any of the eight product lanes. Receipts under
`artifacts/competitive-packaging-20261130/`: `parallel-copy-installed-peer-cpu810/receipt.json`,
`parallel-copy-wheel-delta/receipt.json`, and `parallel-copy-exact-direct/`.
This is local Linux x86-64 evidence, not a standard release or cold-disk claim.

Across the seven existing APKs, the preceding installed ELF served five natively
and sent Douyin and WeChat to Python; all seven matched Python handle fields
and the original/private full digests. Both central directories exceed the
current 512 KiB native eligibility guard. An isolated 8 MiB guard probe
still fell back on their central member metadata (extra bytes in the first
record of each). This is an optimization-path boundary, not a load failure
or the user-configured memory limit. No guard was raised in the product.
Receipts: `snapshot-corpus-eligibility-verified-cpu1214.json` and
`native-directory-bound-probe/isolated-8mib-cpu1214.json` in the same directory.

#### Expanded classic ZIP census

Header-by-header comparison of the owned Douyin (47,676 entries, 4,500,980
directory bytes) and WeChat APKs (15,647 entries, 1,670,337 directory bytes)
showed that changing only the directory limit cannot get either onto the fast
path. They also carry framed NTFS and extended timestamp fields; one Douyin
record has 3,647 bytes of terminal zero padding. The optional worker now accepts
these metadata forms, without interpreting them as a filename, size, or offset.
New allocations for the large tables are fallible and the existing 64 MiB
headroom selects the larger 8 MiB native census; low-cap and unsupported inputs
still follow their old paths. These bounds select the optimization rather than
change the configured memory or Python loading limit. ZIP64, Unicode-name
extras, unknown records and malformed frames still fall back before copying.
The two full digests and final descriptor and publication checks still run.

With the exact source-built wheel `ffc42a98...` / ELF `28666460...`, the
owned APKs both ran natively and matched the previous Python path's complete
session metadata and private SHA-256. The same native result holds at 64 MiB
(WeChat at 64 MiB minus 1 KiB still falls back). F-Droid returned identical
results at every sampled cap from 2908 through 2920 KiB. An early ELF added
one mapped page and failed at 2912 KiB; stack encoding of the same token and
digest formats restored the old boundary without changing release flags.
See `artifacts/competitive-packaging-20261130/native-classic-zip-diagnostics/`
(`receipt-complete-cpu13.json` and `direct-exact-cpu13.json`). The 12 synthetic ZIP
fixtures additionally check framed timestamps, zero padding, and Python
fallback (`artifacts/competitive-packaging-20261130/timestamp-classic/central-extras-final-cpu46.json`).

Fresh stdio APK loads with warm Btrfs input, tmpfs private snapshots and CPUs
8 and 10 (six fully counterbalanced triplets each). Untimed exec witnesses
confirm Python fallback in the old package and a single native worker in the
new package on both large APKs. All handle fields agree between product arms;
full private SHA checks, cleanup and competitor source identity are recorded.

| Fixture | Previous package p50 | Current local package p50 | Pinned peer p50 | Current paired vs previous | Current paired vs peer |
| --- | ---: | ---: | ---: | ---: | ---: |
| Douyin | 609.2 ms | 394.1 ms | 553.1 ms | -204.7 ms (6/6) | -153.2 ms (6/6) |
| WeChat | 376.6 ms | 272.1 ms | 264.4 ms | -104.9 ms (6/6) | +4.4 ms (1/6) |
| Taobao | 109.6 ms | 106.8 ms | 114.2 ms | -1.0 ms (3/6) | -5.5 ms (5/6) |
| F-Droid | 25.1 ms | 27.0 ms | 21.4 ms | +2.0 ms (2/6) | +7.0 ms (1/6) |

Receipts: `artifacts/competitive-packaging-20261130/timestamp-classic/installed-peer-cpu810/receipt.json`
and `artifacts/competitive-packaging-20261130/native-classic-zip-diagnostics/lifecycle-{douyin,wechat}-exact-cpu13.json`.
An independent 12-round F-Droid repeat did not reproduce the initial small
regression: previous/current/peer p50s were 25.3/24.2/19.9 ms, with current
0.7 ms faster than previous paired (9/12) and 3.1 ms behind the peer (2/12).
See `artifacts/competitive-packaging-20261130/timestamp-classic/small-repeat-cpu810/receipt.json`.
No standard package default changed; no cold-disk or platform-wide claim.

#### Same-device Btrfs load and remaining gap

Stage-level diagnostics of the previous native tmpfs route on warm-cache
Syncthing and Termux show 17.55/34.66 ms for writing the private copy,
41.72/81.70 ms for the concurrent digest pair, and 0.68/0.36 ms across both
classic ZIP censuses. The peer's original-file digest took 41.51/79.09 ms.
The peer retains the source path rather than a separately verified private
copy. Neither this instrumented comparison nor the raw load timings imply
equivalent integrity. Evidence: `holdout-phase/direct-cpu13.json` under
`artifacts/competitive-packaging-20261130/`.

The local native worker now clones directly into its anonymous output when
the caller's scratch directory is already on the APK's Btrfs device and the
existing multicore large-copy eligibility checks succeed. Exact-installed
witnesses show a successful bounded clone, separate descriptors independently
reading every byte through EOF, and unchanged publish/cleanup behavior. An
unsupported ioctl falls back after cleaning up the unchanged target; clone or
publication I/O errors do not replay. Eight F-Droid cap points match the old
installed executable, including the 2912 KiB boundary. The standard wheel
remains Python and scratch routing is unchanged.

Six fresh stdio pairs per APK on the **same Btrfs scratch root** improved raw
`load_artifact` p50 from 142.23 to 83.17 ms on Syncthing and from 181.64 to
131.36 ms on Termux. Paired improvements were 50.99/54.34 ms, each 6/6 wins.
The old preferred wheel execs its Python worker for this same-device case.
Both packages actually cloned, returned identical handle fields and had their
independent private-copy SHA-256 and cleanup checked. The candidate ELF
`413470c6...` is byte-identical in the rebuilt wheel below.

Eight counterbalanced fresh stdio rounds per APK on the rebuilt local wheel
`e0d77720...` measured raw load after initialization. Scratch device and
server binary are separate variables:

| Fixture | New Btrfs p50 | New tmpfs p50 | Old tmpfs p50 | Peer p50 | New tmpfs paired vs peer |
| --- | ---: | ---: | ---: | ---: | ---: |
| Syncthing | 71.17 ms | 78.66 ms | 78.80 ms | 54.14 ms | +24.01 ms (0/8) |
| Termux | 143.41 ms | 138.21 ms | 139.85 ms | 89.71 ms | +46.05 ms (0/8) |

Btrfs vs new tmpfs was -10.93 ms paired (7/8) on Syncthing and -1.66 ms (4/8)
on Termux. A separate CPU set did not reproduce the Syncthing advantage, so
these results do not justify switching the default temporary directory.
Receipts under `artifacts/competitive-packaging-20261130/native-reflink-rust/`:
`holdout-same-root-cpu46/receipt.json`, `production-qualification-cpu13/receipt.json`,
`holdout-verified-cpu810/receipt.json`, and
`holdout-production-cpu46/console-load-only.json` (console timings only).

Other isolated experiments were not adopted. F-Droid `select.poll` software
pipe supervision improved only 0.98 ms paired (5/8) against the existing
Python worker. On Taobao, changing native serial copy windows from 1 MiB to
128/256/512 KiB gave paired deltas of -0.05/-0.19/+2.26 ms in eight direct
copy trials. Asymmetric 64/256 KiB SHA buffer trials with a freshly copied,
anonymous snapshot did not improve the digest phase. A separate cross-device
copy-and-verify overlap prototype produced paired differences under 1 ms on
Syncthing, Termux and F-Droid, so it was not adopted. Receipts:
`artifacts/competitive-packaging-20261130/native-copy-pipeline/direct-cpu810.json`,
`artifacts/competitive-envelope-20261130/python-poll/fdroid-pairs-cpu13/receipt.json`
and `artifacts/cold-worker-next/native-snapshot-packaging/large-{copy-cache-slab,asym-digest}/direct-taobao-cpu46.json`.

For the default Python copy path, a separate two-buffer `readinto` variant
kept both independent complete hashes and the current 1 MiB read-ahead
mechanism. In 12 direct Taobao copy tests on Btrfs to tmpfs it regressed
copy by 1.59 ms paired and copy through both hashes by 3.17 ms (3/12 faster
overall), so it was not adopted. The digest witness did not change. Receipt:
`artifacts/competitive-envelope-20261130/python-copy-readinto/taobao-direct-cpu13/receipt.json`.

The offset-aware parallel `splice` ablation also lost to the existing
two-range positional copy. Six counterbalanced copy-only triplets per APK on
CPUs 1 and 3 wrote Btrfs input into anonymous tmpfs output with pinned full
digests and bounded EOF checks. Both 64 and 512 KiB per-lane pipes were slower:
Taobao +8.7/+9.7 ms, Syncthing +3.7/+3.5 ms, Termux +11.6/+11.6 ms paired.
Changing the copy syscall was not adopted. Receipt:
`artifacts/competitive-packaging-20261130/native-kernel-copy-splice/direct-3apk-cpu13.json`.

A separate standard Python experiment removed a second ZIP-name projection and
an inventory key copy. It matched the exact handle payload on seven APKs and
reduced Douyin's direct inventory work by 8.0 ms paired. Installed fresh stdio
with only those two Python modules changed did not reproduce a stable raw-load
gain: Douyin -7.5 ms paired (5/8), WeChat -3.8 ms (4/8), F-Droid +1.0 ms (3/8).
The absolute Douyin candidate median was higher. Neither worker identity,
private output SHA-256 nor cleanup differed. This is not adopted. See
`artifacts/competitive-packaging-20261130/{zip-projection-probe-cpu13.json,zip-projection-stdio/cpu13/receipt.json}`.

The same source also cross-links a Linux AArch64 musl static PIE offline
(`bc6c8b2a...`), with no interpreter, dynamic dependencies or text
relocations. The first non-PIE result was not adopted. This is compile/link
evidence only: the x86-64 host correctly rejected direct execution, and
no local ARM guest/root filesystem or user-mode emulator was available.
No ARM wheel or performance claim; the pinned SHA implementation on this
build also lacks its optional AArch64 hardware path.

Receipts under `artifacts/cold-worker-next/native-snapshot-packaging/`:
`overlay-console-qual/overlay-console-cpu13.json` and
`musl-worker-pie-dist/{stage-receipt,clean-offline-stdio-cpu46}.json` and
`musl-worker-pie-dist/{direct-faults-cpu46,installed-lifecycle-cpu46,installed-memory-cpu8}.json`.
Load timing: `load-only-musl-pie-cpu4/receipt.json`; cross-build evidence:
`arm64-cross-check/static-pie-cross-build.json`.

#### Small APK copy verification on default tmpfs

Lowering the existing Python thread-pool path from 32 MiB to 8 MiB cut the
F-Droid copy stage by 6.35 ms paired in isolation but made the fresh stdio
`load_artifact` RPC 6.47 ms slower (3/12 wins). An alternate isolated worker
used one low-overhead `_thread` helper to hash the private copy while the
main thread hashed the source after copying. It saved 4.62 ms paired on
F-Droid (11/12 wins) and 2.67 ms paired on AntennaPod 3.13.0 (7/12 wins),
using exact wheels, CPUs 1 and 3, and same test scratch storage. Failed
thread creation completed both SHA reads serially. This is not large-APK
performance parity. A repeat on CPUs 8 and 10 confirmed small savings on
both APKs at the default 2 GiB, but the candidate failed 12/12 loads at
51/51.5 MiB where the baseline passed 12/12. The trace shows `ENOMEM` after
the helper starts, so a thread-start fallback does not preserve behavior.
The default is unchanged. See
`artifacts/competitive-packaging-20261130/python-small-parallel/` for
`direct-cpu13.json`, `builtin-{stdio,holdout-stdio,fd-witness}-cpu13/` and
`builtin-{repeat-stdio,low-stdio}-cpu810/`.

An independent large-file Python candidate replaced the cross-device writer
with two bounded positional copy ranges. It left full source/private hashes
and publication checks intact. For warm files and fresh default stdio on
CPUs 1 and 3, paired first-load medians improved 12.36 ms on Taobao (10/12),
4.85 ms on Syncthing (8/12), and 11.93 ms on Termux (11/12). However, on
Taobao and Syncthing the candidate failed each of four runs at 52 MiB where
the baseline succeeded each time. Checks at 51/51.5 MiB alone did not reveal
the regression. The change was not adopted. See
`artifacts/python-positional-copy-20261130/{stdio-cpu13/receipt.json,fine-as-cpu13.json}`.

An exact-wheel repeat at 52 MiB identified the earlier failure before the
first APK read: the helper started, but allocating the CPython `os.pread`
return buffer failed with `ENOMEM`. The baseline could fall back to serial
copy and verification. A second candidate allocates both slabs before
starting a helper, then uses `preadv` and `pwrite` with reusable memoryviews.
It retains both full digests, still supports serial fallback, and had no
baseline-only success in the tested 40–56 MiB address-space grid on Taobao
and Syncthing. In the actual MCP server configured for 52 MiB, both APKs
loaded under both wheels with equal normalized handles and independently
verified snapshot digests. The two low-limit traces did not enter the
candidate's positional copy path: this validates fallback, not speed.

At the default memory setting, 12 warm-file, fresh stdio pairs per APK and
CPU set measured `load_artifact` only, excluding `initialize`, subsequent
queries, and tracing. Negative paired differences favor the candidate:

| APK | CPUs 1,3 paired median (wins) | CPUs 8,10 paired median (wins) |
| --- | ---: | ---: |
| Taobao | -3.85 ms (7/12) | -3.73 ms (7/12) |
| Syncthing | -3.58 ms (9/12) | -10.07 ms (11/12) |
| Termux | -8.33 ms (8/12) | -9.85 ms (9/12) |

Syncthing and Termux repeated a small improvement; Taobao's raw medians
were essentially flat on both CPU sets. This is not evidence for closing
the peer gap, and the candidate stays out of the default. See
`artifacts/python-positional-copy-20261130/as-diagnosis-cpu810/ATTRIBUTION.md`
and `preallocated/` in the same experiment directory for
`fine-as-clean-cpu13.json`, `stdio-as52-clean-cpu13/receipt.json`,
`stdio-clean-cpu13/receipt.json` and `cpu810/stdio-clean-cpu810/receipt.json`.

An independent attribution run pinned CPUs 12 and 14, the standard wheel
`3929c424...`, and peer `848c711f...`. Eight warm-file, fresh stdio pairs
per sample timed `load_artifact` after `initialize`, without instrumentation.

| APK | Standard / peer median | Paired peer gap |
| --- | ---: | ---: |
| Taobao | 222.91 / 132.36 ms | +79.94 ms |
| Syncthing | 162.55 / 71.92 ms | +90.23 ms |
| Termux | 220.63 / 103.40 ms | +114.85 ms |

Separate traced runs put product copy and flush at 39–54 ms, and Python
startup up to snapshot entry at 42–45 ms. The two complete digest reads
overlapped by 50–98 ms, and the digest phase lasted only 0.09–11.01 ms
longer than the peer's single read. These phase medians are not additive.
Replacing per-read digest bytes allocations with `readinto` did not
improve the paired digest phase on the three samples. The peer binds the
original path; this is not identical snapshot semantics. See
`artifacts/next-load-attribution-20261130/REPORT.md` and its receipts.

An isolated Linux native worker tried bounded read-ahead for the two
independent SHA-256 reads, after copy and flush. In 12 direct-worker pairs
with four physical CPUs, paired median load fell 14.52 ms on Taobao (12/12),
7.46 ms on Syncthing (10/12), and 23.00 ms on Termux (12/12). Each produced
the same normalized handle and private whole-file digest. This is a separate
native experiment, not an improvement in the standard Python wheel.
Eight warm-file installed stdio triplets per APK on those same cores
confirmed the following first-load medians:

| APK | Previous native / candidate / peer | Candidate vs previous, paired |
| --- | ---: | ---: |
| Taobao | 131.22 / 125.43 / 133.46 ms | -13.88 ms (5/8) |
| Termux | 164.87 / 141.04 / 107.26 ms | -27.09 ms (8/8) |
| Syncthing | 86.81 / 81.59 / 65.81 ms | -6.60 ms (7/8) |

The candidate beat the peer in six Taobao pairs, but in none of the 16
Termux or Syncthing pairs. Untimed syscall witnesses showed two complete
descriptor reads with EOF after the final write and before publication.
The prototype ELF increased the mapped image by about 60 KiB. On the F-Droid
low-address-space control, it failed at 2,912, 2,916, and 2,920 KiB where
the previous native worker passed, although the new branch was not taken.
Actual MCP using the installed native wheels repeated the behavior at
2,912 and 2,920 KiB; both passed 4,096 KiB and cleaned their scratch.
A separate source review also found that a consumer panic could keep the
recycling channel alive while the reader is blocked. The candidate was
not adopted. Receipts: `artifacts/native-verify-read-ahead-20261130/`
(`worker-pairs-cpu46810.json`, `stdio-cpu46810-v2/receipt.json`,
`sha-fd-witness-cpu46810.json`, `boundary-cpu3.json`, `stdio-limits-cpu3-v2/receipt.json`).

The default-Python worker was also tested with reuse of its copy writer for
the post-copy private digest, and a smaller import chain for token generation.
An initial installed batch saved 9.06 ms on Taobao (8/10), but the repeat
with both compiled MCP input caches active did not reproduce that direction:
paired medians were +14.64 ms on Taobao and +24.32 ms on Termux (3/10 wins
each) amid high host variation. The probe preserved both full descriptor
reads and showed no baseline-only success across the tested 40–64 MiB grid.
The default Python code was not changed. See
`artifacts/first-load-python-20261201/REPORT.md`.

The lean native follow-up replaces the channels with a fixed two-slot handoff
and closes both ends on normal completion or unwind. Its crate is built for
size without changing dependency optimization. This is scoped to the optional
native path, not the standard Python wheel. The compiled prototype kept two
independent digest streams through EOF, reduced mapped extent by 24 KiB,
and did not repeat the F-Droid low-address-space regression in the installed
2,908–4,096 KiB sweep. The three large APKs also matched at the 64 MiB
cutover. On four physical cores, eight warm-file raw installed stdio triplets
per APK measured these medians:

| APK | Previous native / lean native / peer | Lean vs previous, paired |
| --- | ---: | ---: |
| Taobao | 132.28 / 124.42 / 137.55 ms | -12.00 ms (8/8) |
| Termux | 180.18 / 147.22 / 107.93 ms | -20.70 ms (7/8) |
| Syncthing | 101.03 / 83.76 / 73.25 ms | -18.13 ms (8/8) |

Taobao beat the peer in this setup; Termux and Syncthing did not. Prototype
receipts are in `artifacts/native-verify-footprint-20261201/`, including
`stdio-cpu46810/receipt.json`, `fdroid-address-space-os-repeat.json` and
`verified-descriptor-cap-cpu46810.json`.

The lean code is in the local-only opt-in builder. Its independently rebuilt,
byte-identical wheel `e51720f6...` uses ELF `13d15e54...`, which has the same
mapped extent as the successful lean prototype. Installed stdio verified all
three APKs, the F-Droid low-address-space boundary and the unchanged default
Python exec. On the three large APKs every cap from 65,535 to 65,537 KiB
passed; the 65,536 KiB traces record full independent reads and EOF. With
the exact installed ELF, fault injection refused either the outer SHA
helper or the current-thread reader after copy on Taobao. Both paths still
issued full independent source/private reads through EOF and published the
same verified snapshot. Receipts in the same directory:
`integrated-smoke-v2/receipt.json`, `official-stdio-limits-cpu3-v2/receipt.json`,
`verified-descriptor-cap-official.json`, `integrated-refused-helpers-v3.json`
and `integrated-default/receipt.json`. No resource limit or backend default
was raised or changed. In a separate small F-Droid direct-worker control
where read-ahead was ineligible, 12 pairs were essentially flat (19.00 vs
19.04 ms p50, -0.02 ms paired, 6/12 wins). See
`integrated-small-direct-cpu021214.json`.

The exact builder wheel then ran six fresh native/peer stdio triplets per
APK with the same four physical cores and warm file cache. Its raw
first-`load_artifact` medians, compared with a matching wheel carrying the
old ELF, were:

| APK | Previous native / built native / peer | Built vs previous, paired |
| --- | ---: | ---: |
| Taobao | 109.16 / 94.37 / 113.00 ms | -14.98 ms (5/6) |
| Termux | 129.22 / 129.47 / 89.42 ms | -0.31 ms (3/6) |
| Syncthing | 71.01 / 65.31 / 52.20 ms | -5.89 ms (6/6) |

This reproduces the Taobao and Syncthing direction on the actual builder
output, but not the Termux gain from the earlier prototype. Taobao led the
peer in 5/6 pairs; the other two fixtures did not. Timed calls exclude
initialization and query work, and the peer still provides different
snapshot semantics. Receipt: `official-stdio-compare-cpu46810/receipt.json`
under the native footprint experiment.

Two native copy probes on the same machine did not justify another branch:
private tmpfs mappings did not obtain huge pages under the existing policy,
and read-only mapping windows for the original followed by `pwrite` lost
all six copy pairs on each of Taobao, Syncthing and Termux compared with the
current bounded positional copy. See
`artifacts/competitive-packaging-20261130/native-tmpfs-advice/`.

#### Exact Termux first-load attribution

The installed native worker ELF `13d15e54...` still trails the pinned peer
on this APK: prior raw first-`load_artifact` p50 was 129.47 vs 89.42 ms,
excluding init and Manifest queries. The unmodified direct worker measured
123.23 ms; the interleaved source-tap p50 was 126.90 ms. On the latter the
private copy and flush took 39.95 ms, the parallel two-file SHA-256 stage
83.88 ms, and both ZIP censuses combined under 1 ms. The exact unmodified
trace separately confirms both file descriptors read every byte and hit EOF;
ptrace was not used for natural latency. Copy is the largest stage the peer
does not need because it does not retain a separately verified private copy.
Receipt: `artifacts/termux-native-gap-20261201/current-exact-attribution.json`.

A gated four-range positional copy showed lower direct worker timings on
Termux in two batches but regressed some holdouts. Eight fresh installed
stdio triplets are decisive for this candidate: current, four-range and
peer first-load p50 were 119.65, 122.13 and 90.49 ms respectively. The new
candidate was +3.53 ms paired vs current (4/8 wins). All timed runs were
untraced; separate exec witnesses verified private bytes and cleanup. Do
not merge the extra copy lanes or infer an RPC win from the direct result.
See `artifacts/termux-native-gap-20261201/quarters-stdio-cpu46810/receipt.json`
and `quarters-{direct,large-repeat}-cpu46810.json` in the same directory.

An independent experiment mapped only the finalized anonymous private
tmpfs snapshot (never the source), while retaining the original fd reads,
both complete SHA-256s and EOF checks. Eight installed stdio triplets on
Termux measured 109.09 / 112.66 / 95.65 ms for the current native worker,
private-file mmap candidate and peer respectively. The candidate was
+6.78 ms paired vs current and faster in 2/8 rounds. All three direct-worker
fixtures were also slower. No mapping or runtime limit change was adopted.
See `artifacts/termux-native-digest-20261201/REPORT.md` and
`installed-rpc/receipt.json` in that directory.

Same-device Btrfs attribution on Termux explained why a successful clone
has not translated into a consistent load win. The anonymous `FICLONERANGE`
took 0.044 ms instead of the tmpfs copy/flush's 37.70 ms, but the combined
two-file SHA stage grew from 67.32 to 122.67 ms in the instrumented runs.
The unmodified worker did not improve (same-device paired +0.72 ms, 4/8).
Four independent observations without evicting the source showed zero
resident pages in each fresh clone, versus all 27,803 source pages, and
about 114 MB of storage reads on each clone's initial independent digest.
This is host-specific evidence for testing clone-side read-ahead, not a
new scratch default or permission to skip the private digest.
See `artifacts/termux-reflink-attribution-20261201/REPORT.md`.

#### Native wheel packaging qualification

Embedding the same ELF before `auditwheel repair` produced a working local
`cp311-abi3-manylinux_2_34_x86_64` wheel. The repaired wheel kept the ELF
digest and executable mode, and the installed console and all 114 RECORD
entries were checked. A `manylinux_2_17` repair was refused. The local
preferred variant passed the checked capped native load (F-Droid at 2912
and 4096 KiB) and the Taobao same-output checks for both backends at 52 and
64 MiB. It also reproduced a compatibility difference: an executable
venv `.pth` runs server startup code, but automatic native selection skips
the worker's `.pth` effects; the Python worker runs the hook. The standard
wheel stays Python; publishable native defaults still require startup-hook
compatibility, a reviewed distribution build, and cross-runtime validation.
Receipts: `artifacts/native-default-path-20261201/REPORT.md`,
`console-v4/receipt.json`, and `manylinux-installed-console/receipt.json`.

The `.pth` difference above is fixed in the optional preferred selector:
an executable or unverifiable Python startup path keeps the Python worker.
Clean supported installs still use native, and an explicit selector and
the standard wheel keep their previous behavior. The exact combined
canonical wheel was stamped to optional `88854bca...` with unchanged ELF
`13d15e54...`; installed console witnesses cover clean, hook, sitecustomize
and both explicit settings. A persistent console also flips when existing
`.pth` content changes without an mtime change. Five actual CPython venvs
from 3.10 through 3.14 matched 20 startup-file cases. The warm preferred
selector cost was about 39–42 microseconds above marker-only; no check runs
for standard or explicitly selected backends. This removes the witnessed
compatibility blocker without changing the public default. Other release
platform/distribution gates remain. Receipts:
`artifacts/native-site-compat-20261201/console-exact/receipt.json`,
`console/receipt.json`, and the runtime lexer/selector receipts in that tree.

### Repeat complete compact APK Manifests

For an immutable APK handle, a complete first-page compact Manifest can be
reused at the same page limit. The worker still validates the archive and
performs both complete SHA-256 checks. It verifies the optional sidecar's
digest, source, entry and page shape before reuse. Detailed caches take
precedence; AABs, offsets, other limits, and combined XML output do not use
the compact fast path. Under disk pressure, reclaim this optional cache
before evicting a handle. A reader of a removed sidecar parses the source
normally and cannot recreate the removed file through a retained path.

Six counterbalanced four-CPU stdio triplets per APK on the exact combined
wheel compared reading the same complete Manifest three times on one
handle. Second read medians including SDK work were:

| APK | Previous | Combined | Pinned peer | Paired change vs previous |
| --- | ---: | ---: | ---: | ---: |
| Taobao | 507 ms | 286 ms | 340 ms | -219 ms (6/6) |
| F-Droid | 141 ms | 82 ms | 28 ms | -61 ms (6/6) |

Taobao's second raw RPC was 235 ms versus 241 ms for the peer; the third
was not a consistent lead. From server startup through all three complete
responses, Taobao improved 477 ms paired but was still 27 ms behind the
peer. F-Droid repeat RPC remained about 58 ms behind. The first Manifest
did not reliably improve. Product payloads matched except for handle IDs;
both fixtures matched the same competitor projection as before. The test
stored one optional sidecar per handle (253,952 and 24,576 allocated bytes
for Taobao and F-Droid) and verified cleanup. This measures repetition,
not APK cold load. Receipt:
`artifacts/cold-worker-next/warm-manifest/stdio-exact-combined-cpu4/receipt.json`.
The combined installed wheel passed 343 focused tests with the pinned engine,
JADX 1.5.5 and JDK 17 (`load-and-manifest-combined-wheel.xml`); all 95 packaged
source/data files matched the working source and the canonical sdist.

## Changes

- Focused class listing works on the same immutable JAR/AAR handle. JVM rows retain
  the entry path, including the outer JAR for nested classes. Mixed inputs retain
  the DEX default and expose a separate JVM view. No JVM decompilation is claimed.
- Concurrent class-source and source-metadata queries receive their own requested page
  even when the shared complete snapshot cannot be retained.
- Source metadata follows later DEX 041 logical headers through the checked physical
  view, retaining the original hash and links. A new view still requires disk capacity.
- Manifest component and JVM class pages that exceed the byte budget now return
  a complete prefix and `next_offset`. A row or envelope that cannot fit still
  returns `response_limit`; fields and rows are not dropped to fit.

## Real stdio readback

F-Droid (12.4 MB) and Taobao (91.4 MB) were each opened once per implementation in
fresh local stdio servers. The OS cache was not cleared. Both implementations
returned matching component identities (61 and 741 respectively), byte-identical
selected metadata source, and matching ordered method/field link records (343 and
241 respectively). Additional class/string links are only present in our schema.
The plain and linked renderers are not interchangeable: both linked engines can
omit closing cast parentheses preserved by our plain renderer.

For Taobao, the product used to reject `limit=1000` with `response_limit`; an
explicit retry strategy at `limit=100` collected all 741 rows in eight calls (4.98 s
for those successful calls). The candidate begins at `limit=1000` and completes in
five successful calls, using offsets 0, 125, 305, 520 and 685. The two candidate
readbacks took 3.00 s and 2.81 s; the comparator returned all 741 in one call
(0.35 s and 0.32 s) with a smaller component schema. These are exploratory pairs,
not a general latency claim. The candidate returns 1,097,378 structured JSON
bytes versus the comparator's 250,294. It is still slower on this cold navigation
workflow, retains private snapshot/preparation bytes, and does not yet provide an
implicit mixed DEX/JVM union or operand regex parity.

Local receipts under `artifacts/competitor-navigation-refresh/`:
`navigation-workflow-full.json` (initial high-limit failure),
`navigation-workflow-complete.json` (baseline with explicit smaller pages), and
`navigation-workflow-candidate.json` (first candidate), and
`navigation-workflow-final.json` (follow-up including the JVM budget path, SHA-256
`f0059f6c39d1d8833495e422dd4075bd516ff40b05651f8bd50c6a0c1d772267`).
Each receipt binds the worktree source at run time. No new release is made.

## Manifest continuation reuse

A follow-up reuses the complete structured Manifest result for an immutable
artifact handle and selected Manifest entry. The first call still reads and
validates all components; only a response with a usable continuation publishes
the optional private sidecar. Continuation calls keep both whole-archive hash
checks, ZIP inventory validation, module checks and the same wire-byte limit,
but skip XML decoding and component reconstruction on a sidecar hit. A missing,
damaged or oversized sidecar falls back to normal analysis. The cache shares the
session disk budget and is removed with the handle. Stateless and XML text
queries are unchanged.

Six alternating before/after pairs over real stdio (three per APK) match every
response field except the per-server `analysis_id`, the original input SHA-256,
and the number and offsets of all pages. On the 91.4 MB Taobao APK (741 components,
five pages), median total Manifest tool time was **3.281 s → 1.781 s** (-45.7%).
The first page was 0.662 s → 0.652 s; the remaining four were 2.620 s → 1.085 s.
The 61-component F-Droid case stayed at one page and wrote no cache; the observed
pair differences were mixed. This is a product A/B, not a fresh competitor-speed
claim. It uses the preceding dirty worktree (sealed by source hashes), not the
Git branch commit, as the baseline.

Final A/B receipt: `artifacts/manifest-reuse-20261127/mcp-ab-adopted/manifest-ab.json`
(SHA-256 `df01946e16be573f5b17188efe890e9cd735917c95bd8c9aa27bc5e5b930b5b5`).
The frozen follow-up passes 2,201 Linux source tests with the pinned ASC engine;
see `artifacts/manifest-reuse-20261127/final-source-tests.xml`.

## Opt-in compact Manifest

The pinned comparator builds a single flat list of components and action names
(`asc_mcp/server.py:263`, `asc_mcp/service.py:291`). The product now offers
`apk_get_manifest(analysis_id, view="compact")`, projecting the same local
validated declarations and permission inheritance into a compact inventory.
Detailed and XML responses keep their defaults. Compact retains provenance and
unresolved flags, and still pages at the configured row and worker byte limits.

Three alternating real stdio pairs per APK used fresh server processes and the
same source inputs, without clearing the OS cache. Manifest timings cover all
successful Manifest calls, after loading the artifact. Structured bytes are the
sum of minified UTF-8 `structuredContent` values, not raw transport bytes.

| APK | Components | Calls, product / comparator | Structured bytes, product / comparator | Manifest median, product / comparator |
| --- | ---: | ---: | ---: | ---: |
| F-Droid | 61 | 1 / 1 | 22,561 / 21,582 | 0.241 s / 0.166 s |
| Taobao | 741 | 1 / 1 | 251,266 / 250,294 | 0.638 s / 0.429 s |

Every compact row matches the corresponding projection of the product's own
detailed rows in declaration order. All six detailed page hashes, excluding
`analysis_id`, match the preceding continuation-cache candidate. On Taobao,
detailed used five calls at `limit=1000` and 1,097,378 structured bytes; compact
reduces this by 77.1% and is 0.39% larger than the comparator. After qualifying
names and ignoring list order across products, the shared Taobao component fields
and header matched.
F-Droid had the same identities; six resource-backed `enabled` attributes stay
unresolved (`null`) in the product, versus `false` in the comparator, and the
product also includes one `uses-permission-sdk-23` permission declaration.
Call count is now equal on these two samples, but Manifest latency is not.

Receipt and saved structured pages: `artifacts/manifest-compact/stdio-final-v3/`.
Receipt SHA-256: `661192922dd9751dabeed150482b8e33d4e6be1599ca789ed6c5c36951f3f42b`.
The same source passes 2,206 Linux tests with the pinned engine; see
`artifacts/manifest-compact/final-source-tests.xml`.

## Compact Manifest latency

Seven supervised calls in the phase probe used the same private artifact
snapshot. On Taobao, median archive-worker `xml_document` took 243 ms, including
55 ms importing `axml`, 171 ms building the binary XML tree, and under 5 ms for
serialization plus strict reparse. The two whole-file SHA-256 reads took 113 ms
combined; opening and validating the ZIP directory took about 26 ms. Launch to
the instrumented worker's entry took 13 ms. The host's RSS sampling overlaps
worker execution and is not additive. These measurements are diagnostic; the
stdio comparison below uses uninstrumented servers.

The output schema now selects one row schema by `view` for the entire page,
preventing mixed detailed and compact rows. The archive worker uses plain stderr
instead of rendering decoder warnings through Rich. Structured warnings, ZIP/XML
validation and both whole-file checks are unchanged. No parser pass was skipped.

Five alternating fresh-process triplets per APK compared the sealed compact
baseline, candidate and pinned competitor. Manifest medians exclude load and
include MCP client schema validation:

| APK | Baseline | Candidate | Comparator |
| --- | ---: | ---: | ---: |
| F-Droid | 255 ms | 230 ms | 186 ms |
| Taobao | 676 ms | 572 ms | 480 ms |

On Taobao the candidate beat the baseline in all five triplets. The paired
median improvement was 98 ms; the paired median gap to the comparator was 92 ms.
Median client validation fell from 138 ms to 73 ms. Both APKs still take one
compact call and every product payload field other than `analysis_id` matched
the baseline, including separate detailed-view checks. Payload bytes and
cross-product field differences did not change. Startup through completion did
not show a lower Taobao p50; no whole-workflow latency improvement is claimed.

Phase probes and raw trials: `artifacts/manifest-latency/`; final stdio receipt
SHA-256 `c38c81189c410b26d8e1c2ba9daee26b224667c4c5150560677040adb08fd7e0`.
The same candidate passed 2,207 Linux source tests with the pinned engine;
see `artifacts/manifest-latency/final-source-tests.xml`.

## Artifact load latency

The supervised load probe on Taobao measured about 11 ms reading, 46 ms hashing
and 20 ms writing the copy, followed by a 53 ms source reread and 20 ms of ZIP
inventory. These are warm-cache diagnostic phase medians, not MCP RPC timings.
The pinned comparator hashes the original path once and does not retain a
private copy. The two load latencies therefore do not represent identical
snapshot guarantees.

For inputs at least 32 MiB, the candidate overlaps the first SHA-256 with the
existing bounded copy. The worker hashes at most one immutable 1 MiB chunk at a
time, in source order, and falls back to serial copy if its thread cannot start.
It closes the copy and finishes the digest before the same full source reread,
open-handle and reopened-path identity checks, and archive inventory. These
checks still precede returning a handle.

Five counterbalanced fresh-server triplets per APK produced the following
`load_artifact` RPC medians:

| APK | Baseline | Candidate | Comparator |
| --- | ---: | ---: | ---: |
| F-Droid | 144 ms | 125 ms | 28 ms |
| Taobao | 281 ms | 239 ms | 120 ms |

Taobao beat the baseline in all five triplets, with a paired median improvement
of 46 ms and a residual comparator gap of 119 ms. The narrower SDK request
timer also improved in all five triplets. F-Droid is below the threshold, so
its recorded variability is not credited to the pipeline. The Taobao median
from server startup to complete Manifest did not improve. Except for
`analysis_id`, product load handles and complete Manifest payloads matched.

Timing and response receipts: `artifacts/load-latency/`; final stdio receipt
SHA-256 `3e9cd15fc3dd76e5120d07cf451b508a52ff154430c5fc073cf870e63cbdc609`.
The same source passed 2,214 Linux tests with the pinned engine; see
`artifacts/load-latency/final-source-tests.xml`.

## MCP handle and catalog overhead

`load_artifact` now advertises the handle and error fields it actually returns,
without importing unrelated result fields into its schema. The schema remains
extensible and the returned payloads are unchanged. The tool server selects
visible tools before constructing MCP descriptors; it still registers and
dispatches all compatibility tools, and does not cache mutable descriptors.

In a local diagnostic the handle schema fell from 32 to 13 properties and from
2,999 to 882 compact JSON bytes. Metaschema checking fell from 8.75 to 2.51 ms.
Artifact-profile descriptor construction fell from 90 to 63 microseconds, so
prefiltering does not explain millisecond-scale RPC gains. The received
artifact catalog is still about 253 KB when re-encoded as compact JSON.

Sixty fresh stdio servers covered two APKs, two SDK discovery modes, five
alternating triplets per case, and the same sealed baseline and comparator.
The prelisted mode explicitly pays for `tools/list` before the load timer, but
includes it in the startup-to-Manifest timer. The first handle validator is
uncached in both modes.

| Load RPC with SDK work | Baseline | Candidate | Comparator |
| --- | ---: | ---: | ---: |
| F-Droid, first call | 117.6 ms | 103.6 ms | 25.6 ms |
| F-Droid, prelisted | 91.4 ms | 77.1 ms | 20.1 ms |
| Taobao, first call | 208.0 ms | 200.2 ms | 100.3 ms |
| Taobao, prelisted | 191.1 ms | 183.9 ms | 98.5 ms |

Taobao paired improvements were 8.1 ms on the first call (5/5 wins) and 7.7 ms
when prelisted (4/5 wins). Cold SDK validator setup moved from 9.31 to 2.71 ms;
the tools/list RPC did not reliably get faster. Cold Taobao startup through
complete Manifest was 1.266 vs 1.271 s, so no whole-workflow improvement is
established. The emitted ordered descriptors match except for the handle
output schema; handle and Manifest payloads match after excluding `analysis_id`.

Diagnostics and load receipts: `artifacts/load-p0/`; final stdio receipt SHA-256
`9324fe160761e71f9a616779a1931d9a7eaef0fe85945c1055b763d43eef873a`.
The same source passed 2,219 Linux tests with the pinned engine; see
`artifacts/load-p0/final-source-tests.xml`.

## Snapshot worker overhead

Ordinary APK/DEX snapshot workers no longer import the full archive reader.
Archive names, entry validation, identity and SHA-256 use the same code through
a smaller shared module. When either pipe finishes, the supervisor can wake
before its 10 ms polling interval; success still waits for both pipes and for
process exit. Cancellation, limits and process-tree cleanup are unchanged.
There is no prestart or process reuse.

In a separate instrumented run, the Taobao median from snapshot probe output
through supervisor reap fell from 16.0 to 8.1 ms. Import traces show that the
previous `archive_worker` import (3.4–4.6 ms cumulative in the two sampled
workers) is absent from ordinary snapshot startup. These phase probes are not
the end-to-end benchmark and their individual values are not additive.

Sixty fresh stdio sessions, with bytecode uniformly precompiled in isolated
source trees, compared the P0 baseline, candidate and pinned comparator.
Each APK and SDK mode used five counterbalanced triplets.

| Load with SDK work | Baseline | Candidate | Comparator |
| --- | ---: | ---: | ---: |
| F-Droid, first call | 106.9 ms | 96.5 ms | 26.0 ms |
| F-Droid, prelisted | 85.9 ms | 73.7 ms | 21.8 ms |
| Taobao, first call | 212.1 ms | 200.9 ms | 102.4 ms |
| Taobao, prelisted | 183.9 ms | 179.8 ms | 103.2 ms |

Paired cold-load improvements were 10.8 ms on F-Droid and 5.2 ms on Taobao.
Taobao cold startup through complete Manifest was 1.305 vs 1.288 s in this
sample, with four of five paired trials faster. The ordered tool descriptors
and the complete handle and Manifest responses matched (with only the handle
ID excluded from response comparisons). The competitor remains faster.

Benchmark and import probes: `artifacts/load-p1/`; exact receipt SHA-256
`59943e9536290e9be2a62dea09a01879065e1c18ce4f060c67390882272d7e42`.
Supervision phase probes are `artifacts/load-latency/p1-baseline-stages.json`
and `artifacts/load-latency/p1-candidate-stages.json`.
The same source passed 2,223 Linux tests with the pinned engine; see
`artifacts/load-p1/final-source-tests.xml`.

## Earlier navigation package check

The final frozen source run passed 2,182 tests with the pinned ASC engine and
Linux fixtures. The full receipt is `final-source-tests.xml`.

The Linux sdist and native wheel were built into the local receipt directory. Their
packaged source and schema bytes match; the isolated wheel smoke loads the native
extension and both schema caches. The 15 new regression cases pass from the wheel
with the already verified dependencies supplied separately. This is not a fresh
ordinary-pip dependency or cross-platform release check.

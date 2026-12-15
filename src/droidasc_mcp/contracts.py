"""Wire-compatible typed MCP output contracts, including optional diagnostics."""

from typing import Literal

from pydantic import ConfigDict
from typing_extensions import NotRequired, Required, TypedDict


class Object(TypedDict, total=False):
    __pydantic_config__ = ConfigDict(extra="allow", strict=True)


class DexOrigin(Object):
    container_sha256: Required[str]
    entry_path: Required[str]
    entry_sha256: Required[str]


class Source(Object, total=False):
    path: str
    dex_entry: str
    container_entry: str
    module: str
    split_entry: str
    split_dex_entry: str
    split_apk_sha256: str
    size_bytes: int
    sha256: str
    dex_version: str
    declared_class_count: int
    snapshot_entry: str
    stored_size_bytes: int
    original_dex_version: str
    container_sha256: str
    container_size_bytes: int
    logical_header_offset: int
    logical_size_bytes: int
    normalization: str


class Result(Object, total=False):
    status: Literal["ok", "partial", "error", "not_applicable"]
    code: str
    message: str
    backend: str
    backend_version: str
    apk_path: str
    apk_sha256: str
    artifact_path: str
    artifact_sha256: str
    input_id: str
    session_id: str
    sources: list[Source]
    total: int
    offset: int
    limit: int
    truncated: bool
    has_more: bool
    next_offset: int | None
    coverage: str
    limitations: list[str]
    selected_modules: list[str]
    module: str


class SourceInventory(Object, total=False):
    total: Required[int]
    input_id: Required[str]
    resource_template: Required[str]


class DexProvenanceResult(Result, total=False):
    source_inventory: SourceInventory
    dex_origin: DexOrigin


class Capabilities(Object, total=False):
    configured: bool
    enabled: bool
    operations: list[str]
    reference_kinds: list[str]
    default: bool
    limitation: str
    tested_commit: str
    max_count: int
    idle_ttl_seconds: int
    max_disk_bytes: int
    max_index_bytes_per_session: int
    memory_page_cache_bytes_per_session: int
    memory_page_cache_max_entries: int
    selected_reference_cache: "Capabilities"
    durable_index_cache: "Capabilities"
    max_bytes: int
    max_entry_bytes: int
    scope: str


class ArtifactInputs(Object, total=False):
    dex_sessions: list[str]
    inventory_only: list[str]
    direct_dex_paths: str
    signing: str
    v31: str
    revision_diff: str
    secret_candidates: str


class PingResult(Result, total=False):
    status: Required[Literal["ok"]]
    server: Required[str]
    server_version: Required[str]
    droidasc_version: Required[str]
    allowed_roots: Required[list[str]]
    timeout_seconds: Required[int]
    max_parallel: Required[int]
    max_worker_memory_bytes: Required[int]
    max_page_size: Required[int]
    artifact_inputs: Required[ArtifactInputs]
    rust_backend: Required[Capabilities]
    method_backend: Required[Capabilities]
    dex_sessions: Required[Capabilities]


class ApkInfoResult(Object, total=False):
    apk_path: Required[str]
    size_bytes: Required[int]
    dex_entries: Required[list[str]]
    has_manifest: Required[bool]
    sha256: str


class Entry(Object, total=False):
    path: Required[str]
    kind: Required[str]
    size_bytes: Required[int]
    compressed_size_bytes: int
    crc32: str
    encrypted: bool
    abi: str | None
    module: str


class ArchiveResult(Result, total=False):
    status: Required[Literal["ok", "partial", "error", "not_applicable"]]
    dex_origin: DexOrigin
    entry_scope: Literal["selected_modules"]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int
    format_validation: Literal["not_performed"]
    items: list[Entry]
    entry: Entry
    entry_path: str
    content: str
    encoding: Literal["utf-8", "base64"]
    mime_type: str
    mime_type_source: Literal["filename", "decoded_xml", "fallback"]
    returned_bytes: int
    byte_offset: int
    next_byte_offset: int | None
    content_complete: bool
    crc_verified: bool
    decoded: bool
    decoding_status: str
    decoding_warnings: list[str]
    xml_format: str


class ResourceFilePath(Object):
    path: str
    status: Literal["member_present", "member_missing"]
    configuration_indices: NotRequired[list[int]]


class ResourceReference(Object, total=False):
    kind: Required[Literal["resource", "attribute"]]
    dynamic: Required[bool]
    resource_id: str
    resource_name: str
    private: bool


class ResourceConfiguredReference(ResourceReference, total=False):
    configuration_indices: list[int]


class ResourceStyleReference(Object, total=False):
    role: Required[Literal["parent", "item"]]
    target: Required[ResourceReference]
    attribute: ResourceReference
    configuration_indices: list[int]


class ResourceConfiguration(Object):
    qualifiers: dict[str, int | str]
    raw_sha256: str | None
    unrecognized: list[str]


class ResourceTextSpan(Object):
    tag: str
    start_utf16: int
    end_utf16: int


class ResourceScalarValue(Object, total=False):
    kind: Required[
        Literal[
            "string",
            "raw_string",
            "styled_string",
            "id",
            "file",
            "reference",
            "null",
            "empty",
            "float",
            "dimension",
            "fraction",
            "legacy_dimension",
            "legacy_fraction",
            "integer",
            "hex_integer",
            "boolean",
            "color",
            "unknown",
        ]
    ]
    value: str | float | bool | int
    raw_bits: str
    unit: str
    type_code: int
    color_format: Literal["argb8", "rgb8", "argb4", "rgb4"]
    spans: list[ResourceTextSpan]
    target: ResourceReference
    path: str
    file_status: Literal["member_present", "member_missing"]


class ConfiguredResourceScalarValue(ResourceScalarValue):
    configuration_index: int


class ResourceCompoundMember(Object, total=False):
    role: Required[
        Literal[
            "array_element",
            "plural_form",
            "style_item",
            "attribute_symbol",
            "styleable_attribute",
            "map_item",
        ]
    ]
    index: int
    quantity: Literal["zero", "one", "two", "few", "many", "other"]
    key_id: str
    target: ResourceReference
    value: ResourceScalarValue


class ResourceCompoundValue(Object, total=False):
    configuration_index: Required[int]
    kind: Required[Literal["compound"]]
    compound_type: Required[
        Literal["style", "array", "plurals", "attribute", "styleable", "macro", "unknown"]
    ]
    members: Required[list[ResourceCompoundMember]]
    parent: ResourceReference
    format_flags: int
    min_int: int
    max_int: int
    localization: int
    raw_text: str


class _ResourceSymbolFields(Object, total=False):
    status: Required[Literal["ok", "not_applicable"]]
    code: Literal[
        "ambiguous_resource_id",
        "resource_id_not_declared",
        "resource_symbol_pool_unavailable",
        "ambiguous_resource_name",
        "resource_name_not_declared",
        "resource_id_unassigned",
    ]
    symbol_name: str
    files: list[ResourceFilePath]
    references: list[ResourceConfiguredReference]
    style_references: list[ResourceStyleReference]
    configurations: list[ResourceConfiguration]
    values: list[ConfiguredResourceScalarValue | ResourceCompoundValue]


class ResourceSymbol(_ResourceSymbolFields):
    resource_id: str


class NamedResourceSymbol(_ResourceSymbolFields):
    resource_name: str
    resource_id: NotRequired[str]


class ResourceSymbolResult(Result, total=False):
    status: Required[Literal["ok", "error", "not_applicable"]]
    entry: Entry
    table_sha256: str
    crc_verified: Literal[True]
    resource_values_resolved: Literal[False]
    resource_value_scope: Literal["declared"]
    items: list[ResourceSymbol | NamedResourceSymbol]


class ResourceValuePartPage(Object, total=False):
    part: Required[Literal["text", "spans"]]
    unit: Required[Literal["code_points", "spans"]]
    offset: Required[int]
    count: Required[int]
    total: Required[int]
    next_offset: Required[int | None]
    text_sha256: Required[str]
    text_utf16_units: Required[int]
    text: str
    spans: list[ResourceTextSpan]


class ResourceValuePage(Object, total=False):
    value_offset: Required[int]
    total_values: Required[int]
    next_value_offset: Required[int | None]
    configuration: ResourceConfiguration
    value: ConfiguredResourceScalarValue | ResourceCompoundValue
    member_offset: int
    member_limit: int
    total_members: int
    next_member_offset: int | None
    part_page: ResourceValuePartPage
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class ResourceValuePageResult(ResourceSymbolResult, total=False):
    value_page: ResourceValuePage


class ResourceInventoryItem(Object, total=False):
    package: Required[str]
    name_status: Required[Literal["declared", "inherited"]]
    resource_type: str
    name: str
    resource_name: str
    resource_id: str


class ResourceInventoryResult(Result, total=False):
    status: Required[Literal["ok", "error", "not_applicable"]]
    entry: Entry
    table_sha256: str
    crc_verified: Literal[True]
    order: Literal["table"]
    items: list[ResourceInventoryItem]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class Permission(Object, total=False):
    value: Required[str | None]
    source: Required[str]
    resolved: Required[bool]


IntentResourceStatus = Literal["resolved_default", "configuration_dependent", "unresolved"]


class IntentResourceEvidence(Object, total=False):
    attribute: Required[str]
    data_index: Required[int]
    raw: Required[str]
    status: Required[IntentResourceStatus]
    relative_group_index: int
    selector: str
    code: str


class IntentResourceCandidate(Object, total=False):
    kind: Required[str]
    configuration: Required[ResourceConfiguration]
    value: str
    target: ResourceReference


class IntentResourceLookup(Object, total=False):
    status: Required[IntentResourceStatus]
    code: str
    symbol_name: str
    candidates: list[IntentResourceCandidate]


class IntentResourceTable(Object, total=False):
    status: Required[Literal["ok", "not_needed", "limited", "unavailable"]]
    code: str
    module: str
    entry: Entry
    table_sha256: str
    crc_verified: bool


class IntentRelativeGroup(Object):
    declarations: dict[str, str]
    data: list[dict[str, str]]


class IntentFilter(Object, total=False):
    declarations: dict[str, str]
    actions: list[dict[str, str]]
    categories: list[dict[str, str]]
    data: list[dict[str, str]]
    uri_relative_filter_groups: list[IntentRelativeGroup]
    resource_evidence: list[IntentResourceEvidence]


class ManifestComponentSource(Object):
    entry: str
    component_index: int


class ActivityDeclarationEvidence(Object, total=False):
    source: ManifestComponentSource
    declaration_status: Literal["ambiguous_duplicate"]
    declaration_count: int
    target_activity: str | None
    target_activity_status: Literal[
        "declared_before_alias",
        "declared_after_alias",
        "unresolved_or_missing",
        "ambiguous_duplicate",
    ]
    target_activity_declaration_count: int


class Component(ActivityDeclarationEvidence, total=False):
    kind: Required[str]
    name: Required[str | None]
    declarations: dict[str, str]
    exported: bool | None
    exported_status: str
    enabled: bool | None
    effective_enabled: bool | None
    effective_permission: Permission
    effective_read_permission: Permission
    effective_write_permission: Permission
    intent_filters: list[IntentFilter]
    metadata: list[dict[str, str]]
    path_permissions: list[dict[str, str]]
    grant_uri_permissions: list[dict[str, str]]


class CompactComponent(ActivityDeclarationEvidence):
    kind: str
    name: str | None
    exported: bool | None
    enabled: bool | None
    permission: str | None
    effective_permission: str | None
    read_permission: str | None
    write_permission: str | None
    effective_read_permission: str | None
    effective_write_permission: str | None
    intent_actions: list[str]


class LauncherFilter(Object):
    intent_filter_index: Required[int]
    categories: Required[
        list[
            Literal["android.intent.category.LAUNCHER", "android.intent.category.LEANBACK_LAUNCHER"]
        ]
    ]


class LauncherComponent(ActivityDeclarationEvidence, total=False):
    kind: Required[Literal["activity", "activity-alias"]]
    name: Required[str | None]
    declared_name: Required[str | None]
    declared_enabled: Required[str | None]
    enabled: Required[bool | None]
    effective_enabled: Required[bool | None]
    exported: Required[bool | None]
    source: Required[ManifestComponentSource]
    launcher_filters: Required[list[LauncherFilter]]
    declared_target_activity: str | None
    target_activity_source: ManifestComponentSource


class ManifestFields(Result, total=False):
    status: Required[Literal["ok", "partial", "error", "not_applicable"]]
    entry: Entry
    package_name: str | None
    declarations: dict[str, str]
    sdk: dict[str, str]
    application: dict[str, str]
    declared_permissions: list[dict[str, str]]
    application_metadata: list[dict[str, str]]
    resource_values_resolved: bool
    exported_defaults_resolved: bool
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class ManifestResult(ManifestFields, total=False):
    items: list[Component]


def _manifest_schema(schema):
    # Select a row contract once per response instead of testing each union on every row.
    detailed, compact, launcher = schema["properties"]["items"].pop("items")["anyOf"]
    schema["if"] = {"required": ["view"], "properties": {"view": {"const": "compact"}}}
    schema["then"] = {"properties": {"items": {"items": compact}}}
    schema["else"] = {
        "if": {"required": ["view"], "properties": {"view": {"const": "launchers"}}},
        "then": {"properties": {"items": {"items": launcher}}},
        "else": {"properties": {"items": {"items": detailed}}},
    }


class ArtifactManifestResult(ManifestFields, total=False):
    __pydantic_config__ = ConfigDict(extra="allow", strict=True, json_schema_extra=_manifest_schema)

    items: list[Component | CompactComponent | LauncherComponent]
    view: Literal["compact", "combined", "launchers"]
    xml: str
    xml_complete: bool
    xml_next_offset: int | None
    xml_sha256: str
    intent_resource_scope: Literal["declared_in_artifact_table"]
    intent_resource_table: IntentResourceTable
    intent_resource_lookups: dict[str, IntentResourceLookup]
    activity_declaration_policy: Literal["preserve_ambiguous"]
    ambiguous_activity_names: int
    ambiguous_activity_declarations: int
    retry_allow_ambiguous_activities: Literal[True]
    runtime_resolution: Literal["not_performed"]
    declared_application_enabled: str | None
    application_enabled: bool | None
    manifest_sha256: str
    crc_verified: bool
    page_unit: Literal["characters"]
    offset_unit: Literal["unicode_code_points"]
    retry_page_unit: Literal["characters"]
    version_name: str | None
    version_code: str | None
    min_sdk: str | None
    target_sdk: str | None
    application_name: str | None
    application_permission: str | None
    debuggable: bool | None
    permissions: list[str]


class NativeLibraryRow(Object, total=False):
    abi: Required[str]
    name: Required[str]
    path: Required[str]
    size_bytes: Required[int]
    compressed_size_bytes: Required[int]
    module: str


class NativeLibraryResult(Result, total=False):
    status: Required[Literal["ok", "error", "not_applicable"]]
    analysis_id: str
    artifact_size_bytes: int
    items: list[NativeLibraryRow]
    native_scope: Literal["archive", "selected_aab_modules", "not_archive"]
    abis: list[str]
    abi_count: int
    abis_truncated: bool
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class Certificate(Object, total=False):
    sha256: Required[str]
    sha1: Required[str]
    subject: Required[str]
    issuer: Required[str]
    serial_hex: str
    not_before_utc: str
    not_after_utc: str
    public_key_algorithm: str
    public_key_bits: int | None
    public_key_sha256: str
    certificate_signature_oid: str


class Signer(Object, total=False):
    signer_index: int
    certificates: Required[list[Certificate]]
    certificate_order: str
    attribute_ids: list[str]
    rotation_lineage: str
    min_sdk: int
    max_sdk: int
    entry: str


class SigningScheme(Object, total=False):
    scheme: Required[Literal["v1", "v2", "v3", "v3.1"]]
    container_present: Required[bool | None]
    signers: list[Signer]
    containers: list[Signer]
    certificate_role: str
    certificate_extraction: str


class Diagnostic(Object, total=False):
    code: Required[str]
    message: str
    scheme: str
    entry: str


class V4SignatureInput(Object, total=False):
    sha256: Required[str]
    size_bytes: Required[int]


class ApkVerification(Object, total=False):
    backend: Required[Literal["android_apksig"]]
    status: Required[Literal["verified", "failed", "indeterminate"]]
    min_sdk_override: Required[int | None]
    max_sdk_override: Required[int | None]
    backend_sha256: str
    verified_schemes: dict[str, bool]
    signer_certificate_sha256: list[str]
    v1_signer_certificate_sha256: list[str]
    v4_signature: V4SignatureInput
    issue_codes: list[str]
    code: str


class SigningResult(Result, total=False):
    status: Required[Literal["ok", "partial", "error", "not_applicable"]]
    schemes: list[SigningScheme]
    unknown_signing_block_ids: list[str]
    diagnostics: list[Diagnostic]
    cryptographic_verification: Literal["not_performed", "verified", "failed", "indeterminate"]
    apk_content_integrity: Literal["not_verified", "signing_protected_content_verified"]
    certificate_trust: Literal["not_evaluated"]
    v4_sidecar: Literal["not_inspected", "verified", "failed", "indeterminate"]
    verification: ApkVerification


class ArtifactDifference(Object, total=False):
    class_name: Required[str]
    change: Required[Literal["added", "removed"]]


class ManifestHeader(Object, total=False):
    status: Required[Literal["ok", "error", "not_applicable"]]
    entry: Required[str]
    code: str
    message: str
    xml_format: Literal["text_xml", "android_binary_xml", "aapt2_protobuf_xml"]
    decoding_warnings: list[str]
    package_name: str | None
    version_name: str | None
    version_code: str | None
    min_sdk: str | None
    target_sdk: str | None
    application_name: str | None
    resource_values_resolved: Literal[False]
    module: str


class ArtifactSummary(Object, total=False):
    entry_count: Required[int]
    native_scope: Required[Literal["archive", "selected_module", "selected_modules", "not_archive"]]
    native_library_count: Required[int]
    native_abis: Required[list[str]]
    native_abi_count: Required[int]
    native_abis_truncated: Required[bool]
    manifest: ManifestHeader
    manifests: list[ManifestHeader]


class ArtifactResult(Result, total=False):
    status: Required[Literal["ok", "error"]]
    artifact_kind: Literal["apk", "jar", "aar", "aab", "apks", "xapk", "zip"]
    selected_module: str | None
    modules: list[str]
    dex_entries: list[str]
    dex_count: int
    jvm_class_count: int
    nested_apk_count: int
    dex_analysis: bool
    jvm_decompilation: bool
    split_reconstruction: bool
    page_limited_by: Literal["response_bytes"]
    items: list[Entry | ArtifactDifference]
    summary: ArtifactSummary


class ArtifactSummaryResult(ArchiveResult, total=False):
    artifact_kind: Literal["apk", "dex", "jar", "aar", "aab", "apks", "xapk", "zip"]
    dex_entries: list[str]
    dex_count: int
    summary: ArtifactSummary


class SplitOrigin(Object):
    container_sha256: Required[str]
    entry_path: Required[str]


class ArtifactHandleResult(Object, total=False):
    status: Required[Literal["ok", "error"]]
    code: str
    message: str
    analysis_id: str
    name: str
    artifact_type: Literal["apk", "dex", "jar", "aar", "aab", "apks", "xapk", "zip"]
    capabilities: list[str]
    size_bytes: int
    sha256: str
    entry_count: int
    dex_count: int
    include_embedded_dex: Literal[True]
    stored_bytes: int
    idle_ttl_seconds: int


class SplitHandleResult(ArtifactHandleResult, total=False):
    split_origin: SplitOrigin


class DexEntryHandleResult(ArtifactHandleResult, total=False):
    dex_origin: DexOrigin


class CloseArtifactResult(Object):
    analysis_id: Required[str]
    closed: Required[bool]
    cleanup_pending: Required[bool]


class InstructionPayload(Object, total=False):
    element_count: Required[int]
    inline_complete: Required[bool]
    element_width_bytes: int


class PayloadEntry(Object, total=False):
    index: Required[int]
    signed_value: str
    bits_hex: str
    key: int
    target_relative_code_units: int


class DexStringPointer(Object, total=False):
    string_index: int
    value_preview: str
    value_truncated: Literal[True]
    value_characters: int
    value_sha256_utf16le: str


class DexPoolString(DexStringPointer, total=False):
    string_index: Required[int]
    value: str


class CallSiteReference(Object, total=False):
    reference_index: Required[int]
    reference_descriptor: str
    reference_descriptor_omitted: Literal["response_bytes", "unpaired_surrogate"]


class CallSiteHandle(CallSiteReference):
    handle_index: int
    handle_kind: str
    reference_kind: Literal["field", "method"]


class CallSiteDefinition(Object, total=False):
    status: Required[Literal["ok", "invalid"]]
    call_site_index: Required[int]
    index_scope: Required[Literal["analyzed_dex"]]
    bootstrap: CallSiteHandle
    invoked_name: DexPoolString
    invoked_prototype: CallSiteReference
    argument_count: int
    message: str


class CallSiteArgument(DexStringPointer, total=False):
    index: Required[int]
    parent_index: Required[int | None]
    ordinal: Required[int]
    kind: Required[
        Literal[
            "byte",
            "short",
            "char",
            "int",
            "long",
            "float",
            "double",
            "method_type",
            "method_handle",
            "string",
            "type",
            "field",
            "method",
            "enum",
            "array",
            "annotation",
            "null",
            "boolean",
        ]
    ]
    annotation_element: DexPoolString
    child_count: int
    value: str
    boolean_value: bool
    bits_hex: str
    reference_index: int
    reference_descriptor: str
    reference_descriptor_omitted: Literal["response_bytes", "unpaired_surrogate"]
    method_handle: CallSiteHandle


class PolymorphicOperands(Object):
    method_index: int
    prototype_index: int
    declared_method_descriptor: str
    call_site_prototype: str
    index_scope: Literal["analyzed_dex"]


class DexRow(DexStringPointer, total=False):
    target_index: int
    value: str
    instruction: str
    dispatch_kind: str
    class_name: str
    descriptor: str
    method_descriptor: str
    name: str
    kind: str
    dex_entry: str
    caller: str
    callee: str
    source: str
    type_descriptor: str
    array_dimensions: int
    field_descriptor: str
    instruction_offset: int | None
    offset_unit: str | None
    opcode: str
    relation: str
    depth: int
    definition_resolution: Literal["supplied", "external"]
    detail: str
    access: Literal["read", "write"]
    storage: Literal["static", "instance"]
    target_resolution: str
    target_dex_entry: str | None
    declaration_relation: Literal[
        "direct_operand", "supplied_superclass_candidate", "supplied_superinterface_candidate"
    ]
    declaration_depth: int
    parameter_types: list[str]
    return_type: str
    access_flags: int
    has_code: bool
    string: str
    raw: str
    method: str
    matched: str
    dex: str
    target: str
    reason: str
    call_site_prototype: str
    payload: dict[str, int | bool]
    payload_match_offset: int


class ReferenceGroup(Object, total=False):
    dex_entry: Required[str]
    caller: Required[str]
    target_field: Required[
        Literal["callee", "field_descriptor", "value", "type_descriptor", "string_index"]
    ]
    offset_unit: str | None
    matches: Required[list[str | int]]
    evidence: Required[list[DexRow]]


class Index(Object, total=False):
    schema: Required[str]
    input_id: Required[str]
    backend_id: Required[str]
    reused: Required[bool]
    stored_bytes: Required[int]
    persistence: str
    durable_cache: str
    format: str


class QueryCache(Object, total=False):
    hit: Required[bool]
    stored: bool
    scope: Required[str]
    budget_bytes: int
    stored_bytes: int


class GraphNode(Object, total=False):
    method_descriptor: Required[str]
    depth: Required[int]
    definition_resolution: Required[str]
    dex_entry: Required[str | None]
    without_code: Required[bool | None]
    expansion_status: Required[str]


class GraphEdge(DexRow, total=False):
    caller_depth: int
    callee_depth: int


class DynamicSite(DexRow, total=False):
    reason: Required[str]
    caller_depth: int
    call_site: CallSiteDefinition


SourceLinkField = Literal["declaring_class", "name", "descriptor"]


class PagedSourceLinkField(Object, total=False):
    field: Required[SourceLinkField]
    characters: Required[int]
    sha256: Required[str]


class SourceReference(Object, total=False):
    start: Required[int]
    end: Required[int]
    kind: Required[str]
    declaring_class: str
    name: str
    descriptor: str
    declaration: bool
    link_index: int
    paged_fields: list[PagedSourceLinkField]


class DexResult(DexProvenanceResult, total=False):
    type_relation: str
    type_match: Literal["exact", "substring", "regex"]
    page_limited_by: Literal["response_bytes", "caller_groups"]
    reference_format: Literal["grouped"]
    groups: list[ReferenceGroup]
    returned_sites: int
    limit_unit: Literal["caller_groups"]
    total_unit: Literal["reference_sites"]
    next_cursor: str | None
    response_byte_limit: int
    member_references: list[SourceReference]
    source_sha256: str
    source_start: int
    source_end: int
    span_unit: str
    page_unit: Literal["characters"]
    retry_page_unit: Literal["characters"]
    link_index: int
    link_field: SourceLinkField
    link_value: str
    link_value_sha256: str
    superclass: str | None
    access_flags: int
    field_count: int
    method_count: int
    hierarchy_cycle_detected: bool
    hierarchy_view: Literal["navigation"]
    status: Required[Literal["ok", "partial", "error", "not_applicable"]]
    input_kind: str
    runtime_completeness: str
    engine_version: str
    has_manifest: bool
    items: list[DexRow]
    payload_at: int
    payload: InstructionPayload
    call_site: CallSiteDefinition
    argument_index_unit: Literal["preorder_nodes"]
    call_site_search_complete: bool
    graph_format: Literal["paged", "dynamic"]
    source: str
    format: Literal["java", "smali", "pseudocode", "cli-text-best-effort"]
    class_name: str
    method_descriptor: str
    method_name: str
    candidate_count: int
    selector_resolution: Literal["symbolic_method_identity"]
    field_descriptor: str
    type_descriptor: str
    dex_entry: str
    scanned_methods: int
    scanned_instructions: int
    methods_without_code: int
    scan_errors: int
    unresolved_matches: int
    dynamic_sites: int
    unresolved_sites: list[DexRow]
    unresolved_sites_truncated: bool
    instruction_scan_complete: bool
    runtime_target_resolution: str
    reference_semantics: str
    values_included: bool
    index: Index
    query_cache: QueryCache
    nodes: list[GraphNode]
    edges: list[DexRow]
    node_count: int
    edge_count: int
    depth: int
    max_nodes: int
    max_edges: int
    direction: Literal["incoming", "outgoing", "both"]
    truncation_reasons: list[str]
    traversal_complete_within_depth: bool
    edge_counts: dict[str, int]
    definition_count: int
    cleanup_pending: bool
    stored_bytes: int
    reserved_index_bytes: int
    idle_ttl_seconds: int


class SourceView(Object, total=False):
    kind: Literal["selected_header_at_zero_physical_offsets", "dexlib2_reencoded_standalone_040"]
    dex_entry: str
    logical_header_offset: int
    view_sha256: str


class CompatibilityView(Object, total=False):
    kind: Literal["standalone_040_legacy_asc"]
    requires_java: bool
    sources: list[Source]


class DexInfoResult(DexProvenanceResult, total=False):
    status: Required[Literal["ok", "partial", "error", "not_applicable"]]
    input_kind: str
    engine_version: str
    runtime_completeness: str
    has_manifest: bool
    definition_count: int
    compatibility_view: CompatibilityView
    selected_splits: list[str]


class SplitSetResult(DexInfoResult, total=False):
    analysis_id: str
    capabilities: list[str]
    dex_count: int
    dex_entries: list[str]
    class_count: int
    split_reconstruction: Literal[False]
    stored_bytes: int
    idle_ttl_seconds: int
    reserved_index_bytes: int


class DeviceSplitSelection(Result, total=False):
    analysis_id: str
    artifact_size_bytes: int
    backend_sha256: str
    toc_entry: str
    toc_sha256: str
    device_spec_sha256: str
    selection_scope: Literal["declared_device_targeting"]
    requested_modules: list[str] | None
    paths: list[str]
    selected_count: int


class ClassRow(Object, total=False):
    class_name: str
    dex_entry: str


class MethodCandidateLookupArguments(Object):
    analysis_id: Required[str]
    class_name: Required[str]
    dex_entry: Required[str]
    kind: Required[Literal["method"]]
    query: Required[str]
    member_match: Required[Literal["exact_name"]]
    case_sensitive: Required[Literal[True]]


class MethodCandidateLookup(Object):
    tool: Required[Literal["apk_search_members"]]
    arguments: Required[MethodCandidateLookupArguments]


class PlatformClassDefinition(Object):
    class_entry: Required[str]
    class_sha256: Required[str]
    class_size_bytes: Required[int]
    type_kind: Required[Literal["class", "interface", "annotation"]]
    access_flags: Required[int]
    crc_verified: Required[Literal[True]]


class PlatformHierarchyOrigin(Object):
    analysis_id: Required[str]
    artifact_path: Required[str]
    artifact_sha256: Required[str]
    artifact_size_bytes: Required[int]
    scope: Required[Literal["base_jar_entries_only"]]


class MemberRow(ClassRow, total=False):
    kind: str
    name: str
    descriptor: str
    parameter_types: list[str]
    return_type: str
    access_flags: int
    has_code: bool
    relation: str
    type_descriptor: str
    depth: int
    definition_resolution: Literal["supplied", "external"]
    definition_origin: Literal["dex", "platform_jar", "not_supplied"]
    from_type_descriptor: str
    from_platform_definition: PlatformClassDefinition
    platform_definition: PlatformClassDefinition
    method_descriptor: str


class CallSiteMatch(Object, total=False):
    field: Required[
        Literal[
            "bootstrap", "invoked_name", "invoked_prototype", "annotation_element", "argument_value"
        ]
    ]
    argument_index: int


class MethodHandleOperand(Object, total=False):
    status: Required[Literal["ok", "invalid"]]
    handle_index: Required[int]
    index_scope: Required[Literal["analyzed_dex"]]
    handle_kind: str
    reference_kind: Literal["method", "field"]
    reference_index: int
    reference_descriptor: str
    reference_descriptor_omitted: Literal["response_bytes", "unpaired_surrogate"]
    message: str


class InstructionRow(DexStringPointer, total=False):
    class_name: str
    dex_entry: str
    method_descriptor: str
    instruction_offset: int | None
    offset_unit: str | None
    opcode: str
    instruction: str
    polymorphic_operands: PolymorphicOperands
    payload: InstructionPayload
    payload_match_offset: int
    call_site: CallSiteDefinition
    call_site_match: CallSiteMatch
    method_handle: MethodHandleOperand


class DexClassPage(DexInfoResult, total=False):
    items: list[ClassRow]
    query_cache: QueryCache
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class ArtifactClassRow(ClassRow, total=False):
    kind: Literal["dex_class", "jvm_class"]
    path: str
    size_bytes: int
    logical_header_offset: int
    jvm_release: int


class ArtifactClassPage(DexInfoResult, total=False):
    items: list[ArtifactClassRow]
    query_cache: QueryCache
    class_scope: Literal["jvm", "all"]
    include_embedded_dex: Literal[True]
    analysis_id: str
    jvm_decompilation: Literal[False]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class DexMemberPage(DexInfoResult, total=False):
    items: list[MemberRow]
    class_name: str
    dex_entry: str
    superclass: str | None
    access_flags: int
    field_count: int
    method_count: int
    hierarchy_cycle_detected: bool
    hierarchy_view: Literal["navigation"]
    class_definition_origin: Literal["dex", "platform_jar"]
    scope: Literal[
        "supplied_dex_definitions_only",
        "supplied_dex_and_platform_jar_declarations",
        "declarations_in_supplied_files",
    ]
    runtime_target_resolution: Literal["not_performed"]
    match_semantics: str
    instruction_scan_complete: Literal[False]
    platform: PlatformHierarchyOrigin
    platform_definition: PlatformClassDefinition
    query_cache: QueryCache
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class MethodRelationshipRow(Object, total=False):
    relation: Required[
        Literal[
            "overrides",
            "implements",
            "overridden_by",
            "implemented_by",
            "external_supertype",
            "candidate_override",
            "declared_in_owner",
            "declared_in_superclass",
            "declared_in_superinterface",
            "superinterface_not_supplied",
            "superclass_not_supplied",
        ]
    ]
    type_descriptor: Required[str]
    definition_resolution: Required[Literal["supplied", "external"]]
    depth: Required[int]
    dex_entry: str
    method_descriptor: str
    access_flags: int


class DexMethodRelationshipPage(DexInfoResult, total=False):
    items: list[MethodRelationshipRow]
    class_name: str
    method_descriptor: str
    dex_entry: str
    definition_resolution: Literal["supplied", "external"]
    access_flags: int
    runtime_target_resolution: Literal["not_performed"]
    scope: Literal["supplied_dex_declarations_only"]
    declaration_view: Literal["superclass", "interfaces", "class_interfaces"]
    declaration_status: Literal[
        "declared_in_owner",
        "declared_in_superclass",
        "declared_in_superinterface",
        "multiple_interface_declarations",
        "interface_search_incomplete",
        "interface_owner_required",
        "class_owner_required",
        "owner_not_supplied",
        "superclass_not_supplied",
        "interface_out_of_scope",
        "non_inheritable",
        "restricted_declaration",
        "not_found",
    ]
    interface_lookup: Literal["not_performed", "complete", "incomplete"]
    declaration_count: int
    unavailable_interface_count: int
    unavailable_superclass_count: int
    blocked_type: str
    blocked_access: Literal["private", "package_scope"]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class DeclarationMetadataRow(CallSiteArgument, total=False):
    dex_offset: Required[int]
    declaration_kind: Required[Literal["class", "field", "method", "parameter"]]
    declaration_descriptor: Required[str]
    metadata_source: Required[Literal["annotation", "static_initializer"]]
    parameter_index: int
    visibility: Literal["build", "runtime", "system"]


class DexDeclarationMetadataPage(DexInfoResult, total=False):
    items: list[DeclarationMetadataRow]
    class_name: str
    dex_entry: str
    field_descriptor: str
    method_descriptor: str
    offset_unit: Literal["byte"]
    scope: Literal["single_dex_class_declaration_metadata"]
    runtime_target_resolution: Literal["not_performed"]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class AnnotationDeclarationRow(Object, total=False):
    annotation_type: Required[str]
    class_name: Required[str]
    declaration_descriptor: Required[str]
    declaration_kind: Required[Literal["class", "field", "method", "parameter"]]
    visibility: Required[Literal["build", "runtime", "system"]]
    dex_entry: Required[str]
    dex_offset: Required[int]
    parameter_index: int


class DexAnnotationDeclarationPage(DexInfoResult, total=False):
    items: list[AnnotationDeclarationRow]
    annotation_type: str
    declaration_kind: Literal["all", "class", "field", "method", "parameter"]
    visibility: Literal["all", "build", "runtime", "system"]
    scope: Literal["supplied_dex_annotation_declarations"]
    offset_unit: Literal["byte"]
    runtime_target_resolution: Literal["not_performed"]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class JvmClassOrigin(Result, total=False):
    analysis_id: str
    artifact_path: str
    artifact_sha256: str
    artifact_size_bytes: int
    entry_path: str
    class_entry: str
    container_entry: str
    class_sha256: str
    class_size_bytes: int
    class_major_version: int
    class_minor_version: int
    jvm_release: int
    binary_name: str


class JvmClassSourceResult(JvmClassOrigin, total=False):
    java_error_count: int
    java_warning_count: int
    source_format: Literal["java"]
    source_scope: Literal["single_physical_jvm_class"]
    source: str
    source_sha256: str
    source_start: int
    source_end: int
    span_unit: Literal["unicode_code_points"]
    page_unit: Literal["characters"]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


JvmOutlineSection = Literal[
    "interfaces", "fields", "methods", "record_components", "nest_members", "permitted_subclasses"
]


class JvmDeclaration(Object, total=False):
    kind: JvmOutlineSection
    declaration_index: int
    name: str
    descriptor: str
    generic_signature: str
    access_flags: int
    has_code: bool
    internal_name: str


JvmTypeKind = Literal["class", "interface", "annotation"]


class JvmHierarchyEdge(Object, total=False):
    kind: Required[Literal["hierarchy"]]
    relation: Required[Literal["superclass", "superinterface", "implemented_interface"]]
    from_internal_name: Required[str]
    internal_name: Required[str]
    depth: Required[int]
    definition_resolution: Required[Literal["supplied", "external"]]
    class_entry: str
    class_sha256: str
    class_size_bytes: int
    type_kind: JvmTypeKind
    access_flags: int
    crc_verified: bool


class JvmClassOutlineResult(JvmClassOrigin, total=False):
    section: JvmOutlineSection | Literal["all", "hierarchy"]
    internal_name: str
    superclass: str | None
    classfile_superclass: str | None
    type_kind: JvmTypeKind
    crc_verified: bool
    external_type_count: int
    runtime_resolution: Literal["not_performed"]
    nest_host: str
    generic_signature: str
    access_flags: int
    section_counts: dict[str, int]
    items: list[JvmDeclaration | JvmHierarchyEdge]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class DexSourceResult(DexInfoResult, total=False):
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int
    source: str
    format: Literal["java", "smali", "cli-text-best-effort"]
    debug_info: bool
    source_scope: Literal["single_dex_class"]
    class_name: str
    method_descriptor: str
    method_name: str
    candidate_count: int
    candidate_lookup: MethodCandidateLookup
    dex_entry: str
    member_references: list[SourceReference]
    source_sha256: str
    source_start: int
    source_end: int
    span_unit: str
    page_unit: Literal["characters"]
    retry_page_unit: Literal["characters"]
    link_index: int
    link_field: SourceLinkField
    link_value: str
    link_value_sha256: str
    source_view: SourceView


class DexStringResult(DexInfoResult, total=False):
    dex_entry: str
    string_index: int
    offset_unit: Literal["unicode_code_points"]
    chunk_encoding: Literal["text", "utf16le_base64"]
    chunk: str
    value_characters: int
    value_sha256_utf16le: str
    returned_characters: int
    response_byte_limit: int


class DexInstructionPage(DexInfoResult, total=False):
    items: list[InstructionRow | PayloadEntry | CallSiteArgument]
    class_name: str
    method_descriptor: str
    method_name: str
    candidate_count: int
    candidate_lookup: MethodCandidateLookup
    dex_entry: str
    query_cache: QueryCache
    payload_at: int
    payload: InstructionPayload
    call_site: CallSiteDefinition
    argument_index_unit: Literal["preorder_nodes"]
    offset_unit: str
    opcode: str
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class DexMethodBodyPage(DexInfoResult, total=False):
    items: list[InstructionRow]
    class_name: str
    dex_entry: str
    match_semantics: str
    scanned_instructions: int
    methods_without_code: int
    scan_errors: int
    call_site_search_complete: bool
    instruction_scan_complete: bool
    runtime_target_resolution: str
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class DynamicReferenceRow(Object, total=False):
    caller: Required[str]
    dex_entry: Required[str]
    instruction_offset: Required[int]
    opcode: Required[str]
    relation: Required[
        Literal[
            "bootstrap_handle",
            "invoked_prototype",
            "argument_handle",
            "argument_prototype",
            "argument_method",
            "argument_field",
            "argument_enum",
            "argument_type",
            "argument_annotation_type",
            "constant_handle",
            "constant_prototype",
            "polymorphic_prototype",
        ]
    ]
    reference_index: Required[int]
    call_site_index: int
    argument_index: int
    handle_index: int
    handle_kind: str
    prototype_index: int
    prototype_component: Literal["parameter", "return"]
    parameter_index: int


class DexDynamicReferencePage(DexInfoResult, total=False):
    items: list[DynamicReferenceRow]
    offset_unit: Literal["code_units_from_method_start"]
    index_scope: Literal["analyzed_dex"]
    argument_index_unit: Literal["preorder_nodes"]
    reference_kind: Literal["method", "field", "prototype", "type"]
    reference_semantics: Literal["exact_static_dynamic_operand"]
    scan_errors: int
    scanned_dynamic_instructions: int
    instruction_scan_complete: bool
    runtime_target_resolution: Literal["not_performed"]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class DexReferencePage(DexInfoResult, total=False):
    items: list[DexRow]
    class_name: str
    method_descriptor: str
    candidate_count: int
    candidate_lookup: MethodCandidateLookup
    selector_resolution: Literal["symbolic_method_identity"]
    field_descriptor: str
    type_descriptor: str
    type_relation: str
    type_match: Literal["exact", "substring", "regex"]
    type_array_scope: Literal["include_components"]
    match_semantics: str
    dex_entry: str
    scanned_methods: int
    scanned_instructions: int
    methods_without_code: int
    scan_errors: int
    unresolved_matches: int
    dynamic_sites: int
    unresolved_sites: list[DynamicSite]
    unresolved_sites_truncated: bool
    instruction_scan_complete: bool
    runtime_target_resolution: str
    reference_semantics: str
    reference_view: Literal["declaration_candidates"]
    declaration_dex_entry: str
    values_included: bool
    query_cache: QueryCache
    index: Index
    page_limited_by: Literal["response_bytes", "caller_groups"]
    reference_format: Literal["grouped"]
    groups: list[ReferenceGroup]
    returned_sites: int
    limit_unit: Literal["caller_groups"]
    total_unit: Literal["reference_sites"]
    next_cursor: str | None
    response_byte_limit: int
    hint: str


class DexGraphResult(DexInfoResult, total=False):
    method_descriptor: str
    candidate_count: int
    candidate_lookup: MethodCandidateLookup
    nodes: list[GraphNode]
    edges: list[DexRow]
    graph_format: Literal["paged", "dynamic"]
    root: GraphNode
    items: list[GraphEdge | DynamicSite]
    node_count: int
    edge_count: int
    depth: int
    max_nodes: int
    max_edges: int
    direction: Literal["incoming", "outgoing", "both"]
    truncation_reasons: list[str]
    traversal_complete_within_depth: bool
    edge_semantics: str
    reference_semantics: str
    dynamic_sites: int
    unresolved_sites: list[DynamicSite]
    unresolved_sites_truncated: bool
    diagnostic_scope: str
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int
    edge_counts: dict[str, int]
    index: Index


class DexIndexResult(DexInfoResult, total=False):
    index: Index
    stored_bytes: int
    reserved_index_bytes: int


class MethodInstructionFingerprint(Object):
    has_code: bool
    sha256: str | None
    code_units: int
    unresolved_operands: int
    exception_table_sha256: str | None
    try_regions: int


class DeclarationAttributes(Object, total=False):
    access_flags: Required[int]
    annotations_sha256: Required[str | None]
    superclass: str | None
    interfaces: list[str]
    static_initial_value_sha256: str | None
    parameter_annotations_sha256: str | None


class DiffRow(Object, total=False):
    kind: Required[Literal["class", "method", "field"]]
    descriptor: Required[str]
    change: Required[Literal["added", "removed", "modified", "indeterminate"]]
    old_dex_entry: Required[str | None]
    new_dex_entry: Required[str | None]
    old_instructions: MethodInstructionFingerprint | None
    new_instructions: MethodInstructionFingerprint | None
    old_attributes: DeclarationAttributes | None
    new_attributes: DeclarationAttributes | None
    changed_components: list[
        Literal[
            "code_presence",
            "instructions",
            "exception_table",
            "access_flags",
            "superclass",
            "interfaces",
            "annotations",
            "parameter_annotations",
            "static_initial_value",
        ]
    ]


class InstructionSpan(Object):
    start_offset: int
    end_offset: int
    instruction_count: int


class CodeFrame(Object):
    registers: int
    input_words: int
    output_words: int


class HandlerLocation(Object):
    type_descriptor: str
    target_offset: int


class ExceptionRegion(Object):
    start_offset: int
    end_offset: int
    handlers: list[HandlerLocation]
    catch_all_offset: int | None


class MethodLocationRow(Object, total=False):
    component: Required[Literal["code_presence", "frame", "instructions", "exception_table"]]
    change: Required[Literal["added", "removed", "modified"]]
    old_span: InstructionSpan | None
    new_span: InstructionSpan | None
    old_frame: CodeFrame
    new_frame: CodeFrame
    old_region: ExceptionRegion | None
    new_region: ExceptionRegion | None


class DiffResult(DexProvenanceResult, total=False):
    status: Required[Literal["ok", "error"]]
    diagnostic: str
    old_session_id: str
    new_session_id: str
    old_input_id: str
    new_input_id: str
    old_dex_origin: DexOrigin
    new_dex_origin: DexOrigin
    old_sources: list[Source]
    new_sources: list[Source]
    old_source_inventory: SourceInventory
    new_source_inventory: SourceInventory
    items: list[DiffRow | MethodLocationRow]
    counts: dict[str, int]
    scope: str
    behavior_comparison: str
    declaration_attributes_comparison: str
    comparison: Literal["method_instructions", "declaration_attributes", "method_locations"]
    instruction_fingerprint_version: int
    attribute_fingerprint_version: int
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int
    offset_unit: Literal["16_bit_code_units"]
    method_descriptor: str
    method_change: Literal["added", "removed", "modified", "unchanged"]
    old_dex_entry: str | None
    new_dex_entry: str | None
    old_instructions: MethodInstructionFingerprint | None
    new_instructions: MethodInstructionFingerprint | None


class ArtifactClassDiffRow(ArtifactClassRow, total=False):
    kind: Required[Literal["dex_class", "jvm_class"]]
    class_name: Required[str]
    path: Required[str]
    change: Required[Literal["added", "removed"]]


class ArtifactClassOrigin(Object, total=False):
    path: Required[str]
    logical_header_offset: int
    jvm_release: int


class ArtifactClassIdentityDiffRow(Object, total=False):
    kind: Required[Literal["dex_class", "jvm_class"]]
    class_name: Required[str]
    change: Required[Literal["added", "removed", "moved", "origins_changed"]]
    left_origin_count: Required[int]
    right_origin_count: Required[int]
    added_origin_count: Required[int]
    removed_origin_count: Required[int]
    left_origin: ArtifactClassOrigin
    right_origin: ArtifactClassOrigin


class ArtifactClassDiffCounts(Object):
    added: int
    removed: int
    common: int


class ArtifactClassDiffResult(Result, total=False):
    left_analysis_id: str
    right_analysis_id: str
    left_artifact_path: str
    right_artifact_path: str
    left_sha256: str
    right_sha256: str
    left_dex_origin: DexOrigin
    right_dex_origin: DexOrigin
    left_selected_modules: list[str]
    right_selected_modules: list[str]
    left_include_embedded_dex: Literal[True]
    right_include_embedded_dex: Literal[True]
    left_selected_splits: list[str]
    right_selected_splits: list[str]
    comparison: Literal["class_origin_identities_only", "class_descriptor_identities_by_kind"]
    behavior_comparison: Literal["not_performed"]
    counts: ArtifactClassDiffCounts
    origin_changed_count: int
    items: list[ArtifactClassDiffRow | ArtifactClassIdentityDiffRow]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class ArchiveEntryEvidence(Object):
    sha256: str
    size_bytes: int
    compressed_size_bytes: int
    compression_method: int


class ArchiveEntryChange(Object):
    path: str
    change: Literal["added", "removed", "modified", "repacked"]
    left: ArchiveEntryEvidence | None
    right: ArchiveEntryEvidence | None


class ArchiveEntryDiffCounts(Object):
    added: int
    removed: int
    modified: int
    repacked: int
    unchanged: int


class ArchiveEntryDiffResult(Result, total=False):
    status: Required[Literal["ok", "error"]]
    comparison: Literal["archive_entry_content"]
    scope: Literal["physical_archive_files"]
    prefix: str
    change: Literal["all", "added", "removed", "modified", "repacked"]
    order: Literal["path"]
    crc_verified: Literal[True]
    left_analysis_id: str
    right_analysis_id: str
    left_artifact_path: str
    right_artifact_path: str
    left_sha256: str
    right_sha256: str
    left_uncompressed_bytes: int
    right_uncompressed_bytes: int
    counts: ArchiveEntryDiffCounts
    items: list[ArchiveEntryChange]
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class SecretRow(Object, total=False):
    value: str
    pattern: Required[str]
    dex_entry: Required[str]
    string_index: Required[int]
    candidate_sha256: str
    redacted: str
    utf16_offset: int
    length_utf16: int
    candidate_character_offset: int
    candidate_characters: int
    value_omitted: Literal["response_bytes", "unpaired_surrogate"]
    confidence: str


class SecretResult(DexProvenanceResult, total=False):
    values_included: bool
    status: Required[Literal["ok", "partial", "error"]]
    items: list[SecretRow]
    scanned_strings: int
    scanned_utf8_bytes: int
    skipped_oversize_strings: int
    capped_pattern_string_pairs: int
    coverage_complete: bool
    credential_validity: str
    instruction_use_sites: str
    pattern_version: int
    page_limited_by: Literal["response_bytes"]
    response_byte_limit: int


class LegacyResult(Result, total=False):
    items: list[str | DexRow]
    xml: str
    source: str
    class_name: str
    kind: str

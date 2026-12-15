"""MCP server entry point."""

from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.types import CallToolResult, ToolAnnotations
from mcp.types import Tool as MCPTool
from pydantic import Field

from .archive_checks import (
    DEFAULT_ARCHIVE_RESPONSE_BYTES,
    MAX_ARCHIVE_LIST_RESPONSE_BYTES,
    MAX_ARCHIVE_RESOURCE_BYTES,
    MAX_COMPACT_XML_RESPONSE_BYTES,
)
from .config import Settings
from .contracts import (
    ApkInfoResult,
    ArchiveEntryDiffResult,
    ArchiveResult,
    ArtifactClassDiffResult,
    ArtifactHandleResult,
    ArtifactManifestResult,
    ArtifactResult,
    ArtifactSummaryResult,
    CloseArtifactResult,
    DexEntryHandleResult,
    DexResult,
    DiffResult,
    LegacyResult,
    ManifestResult,
    NativeLibraryResult,
    PingResult,
    ResourceInventoryResult,
    ResourceSymbolResult,
    ResourceValuePageResult,
    SecretResult,
    SigningResult,
    SplitHandleResult,
    SplitSetResult,
)
from .focused_tools import (
    AnnotationDeclarationKind,
    AnnotationType,
    AnnotationVisibility,
    BodySearchScope,
    GraphFormat,
    HierarchyView,
    PayloadAt,
    register_focused_tools,
)
from .runner import PREPARATION_PROGRESS, DroidAscRunner
from .service import DroidAscService
from .tool_registry import ToolRegistry
from .workflows import (
    ARTIFACT_INSTRUCTIONS,
    FOCUSED_ARTIFACT_INSTRUCTIONS,
    INSTRUCTIONS,
    register_workflows,
)

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
SESSION_STATE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

AnalysisId = Annotated[str, Field(min_length=1, description="Handle returned by load_artifact")]
ModuleSelection = Annotated[
    str | list[str] | None,
    Field(description="AAB exact module, 1-100 distinct names, or * for all; omitted selects base"),
]


class ToolProfileServer(MCPServer):
    """Advertise one surface while retaining registered compatibility calls."""

    def __init__(self, *args, advertised_tools, **kwargs):
        super().__init__(*args, **kwargs)
        self.advertised_tools = frozenset(advertised_tools)

    async def list_tools(self) -> list[MCPTool]:
        return [
            MCPTool(
                name=info.name,
                title=info.title,
                description=info.description,
                input_schema=info.parameters,
                output_schema=info.output_schema,
                annotations=info.annotations,
                icons=info.icons,
                _meta=info.meta,
            )
            for info in self._tool_manager.list_tools()
            if info.name in self.advertised_tools
        ]


ApkPath = Annotated[str, Field(description="APK file path within configured allowed roots")]
DexPaths = Annotated[
    list[str],
    Field(
        min_length=1,
        max_length=64,
        description="Ordered standard DEX file paths; combined bytes are server-bounded",
    ),
]
SessionId = Annotated[
    str, Field(description="Immutable open DEX session ID returned by an open tool")
]
ClassName = Annotated[str, Field(description="Exact class descriptor or Java dotted class name")]
OptionalClass = Annotated[
    str | None,
    Field(description="Exact owner class; for legacy fuzzy references, a literal owner substring"),
]
Prefix = Annotated[str | None, Field(description="Literal class/package prefix, case-sensitive")]
MethodId = Annotated[
    str | None,
    Field(description="Full method identity: Lpkg/C;->name(args)return; preserves overloads"),
]
MethodName = Annotated[
    str | None,
    Field(
        description="Exact declared method name with class_name, instead of method_descriptor; "
        "overloads require target_descriptor"
    ),
]
FieldId = Annotated[str | None, Field(description="Full field identity: Lpkg/C;->name:type")]
TypeId = Annotated[
    str | None,
    Field(
        description="DEX type including array dimensions; operand scope also accepts "
        "dotted names or literal substrings"
    ),
]
Value = Annotated[
    str | None,
    Field(description="Literal value (classes: Dalvik or dotted); exact extends/impl parent"),
]
FuzzyClass = Annotated[
    bool, Field(description="Legacy owner substring matching; exact member tools require false")
]
Threads = Annotated[
    int, Field(description="Positive ASC worker count; requested values above 32 are capped")
]
Offset = Annotated[
    int, Field(description="Zero-based result offset; graph traversal requires zero")
]
Limit = Annotated[
    int, Field(description="Maximum result page size in rows or source lines, server-capped")
]
Backend = Annotated[
    Literal["droidasc", "rust_asc"],
    Field(description="Engine; rust_asc is opt-in and reports unverified coverage"),
]
FieldAccess = Annotated[
    Literal["all", "read", "write"],
    Field(description="Instruction field-access filter, for find_field_refs"),
]
TypeRelation = Annotated[
    Literal["all", "instruction", "declaration", "annotation", "operand"],
    Field(
        description="operand selects explicit type operands without an index; "
        "instruction includes member types and catches"
    ),
]
TypeMatch = Annotated[
    Literal["exact", "substring", "regex"],
    Field(
        description="Exact or literal substring matching; regex searches raw Dalvik descriptors. "
        "Substring and regex require type_relation=operand."
    ),
]
SourceFormat = Annotated[
    Literal["auto", "java", "smali", "baksmali", "pseudocode"],
    Field(description="ASC Smali by default; pseudocode via ASC; baksmali via JDK"),
]
DebugInfo = Annotated[
    bool, Field(description="Include debug lines/locals for explicit smali or baksmali")
]
ReferenceKind = Annotated[
    Literal["string", "type", "method", "field", "extends", "impl"],
    Field(description="Reference category; search_members accepts method or field only"),
]
CaseSensitive = Annotated[
    bool, Field(description="Literal discovery matching case; false ignores case")
]
MemberMatch = Annotated[
    Literal["descriptor", "name", "exact_name", "prototype"],
    Field(
        description=(
            "Literal identity or name; search_members and search_refs also accept exact_name, "
            "and search_refs accepts prototype"
        )
    ),
]


def build_server(
    settings: Settings | None = None,
    runner: DroidAscRunner | None = None,
    *,
    registry: ToolRegistry | None = None,
) -> MCPServer:
    settings = settings or Settings.from_env()
    service = DroidAscService(settings, runner)

    @asynccontextmanager
    async def lifespan(server):
        try:
            yield
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(service.close)

    registry = registry or ToolRegistry()

    @registry.tool(annotations=READ_ONLY)
    def asc_ping() -> PingResult:
        """Report server, engine, path-scope, and pagination configuration."""
        return service.ping()

    @registry.tool(annotations=READ_ONLY)
    def asc_signing_inventory(
        apk_path: Annotated[str, Field(description="APK path within configured allowed roots")],
    ) -> SigningResult:
        """Inventory v1/v2/v3/v3.1 signing containers and certificate fingerprints.

        Container presence is independent of cryptographic validity. APK digests, signatures,
        trust, rotation lineage and v4 sidecars remain unverified. Malformed containers produce
        explicit diagnostics. v1 certificates are a PKCS7 bag, not resolved signer identities.
        """
        return service.query_archive(apk_path, operation="signing_inventory")

    @registry.tool(annotations=READ_ONLY)
    def asc_inspect_artifact(
        artifact_path: Annotated[
            str, Field(description="APK/JAR/AAR/AAB/APKS/XAPK/ZIP path within allowed roots")
        ],
        module: ModuleSelection = None,
        max_uncompressed_bytes: Annotated[
            int,
            Field(
                ge=1,
                le=2147483648,
                description="Nested JAR and optional manifest byte budget; input limit applies",
            ),
        ] = 134217728,
        offset: Annotated[
            int, Field(ge=0, description="Zero-based offset in sorted capability entries")
        ] = 0,
        limit: Annotated[
            int, Field(ge=1, le=1000, description="Entry page size, server-capped")
        ] = 100,
        compare_to: Annotated[
            str | None,
            Field(description="Optional newer artifact for JVM class inventory comparison"),
        ] = None,
        class_query: Annotated[
            str | None, Field(description="Case-insensitive literal substring of JVM class names")
        ] = None,
        class_prefix: Annotated[
            str | None, Field(description="JVM class prefix in dotted or Dalvik form")
        ] = None,
        include_summary: Annotated[
            bool,
            Field(
                description="Include compact manifest header, entry count and native ABI inventory"
            ),
        ] = False,
    ) -> ArtifactResult:
        """Inspect container capabilities before selecting a DEX analysis workflow.

        JVM classes and nested APK splits are inventory-only. First-level JAR class names
        are included. compare_to compares JVM identities; DEX declarations use session diff.
        AAB selects base, an exact module, an explicit list or * for all modules.
        Nested APKs are not reconstructed.
        include_summary describes the input artifact, including when compare_to is set.
        Manifest diagnostics are separate from inventory status. AAB module manifest headers
        support AAPT2 protobuf XML without resolving external resource values.
        """
        return service.inspect_artifact(
            artifact_path,
            module=module,
            max_uncompressed_bytes=max_uncompressed_bytes,
            offset=offset,
            limit=limit,
            compare_to=compare_to,
            class_query=class_query,
            class_prefix=class_prefix,
            include_summary=include_summary,
        )

    @registry.tool(annotations=SESSION_STATE)
    def asc_open_artifact_session(
        artifact_path: Annotated[
            str, Field(description="APK/JAR/AAR/AAB/APKS/XAPK/ZIP input within allowed roots")
        ],
        ctx: Context = None,
        module: ModuleSelection = None,
        max_uncompressed_bytes: Annotated[
            int,
            Field(
                ge=1,
                le=2147483648,
                description="Expanded JAR/DEX bytes; disk reservation scales with this budget",
            ),
        ] = 134217728,
    ) -> DexResult:
        """Snapshot selected direct DEX into an immutable reusable session with container hashes.

        Direct DEX at arbitrary archive paths, AAR classes.jar DEX and selected AAB modules
        are supported. Pure JVM
        classes and nested split APKs stay inventory-only. Duplicate classes are rejected.
        Query and close the resulting ID with the existing DEX session tools.
        """
        token = PREPARATION_PROGRESS.set(
            (
                lambda completed, total, message: anyio.from_thread.run(
                    ctx.report_progress, completed, total, message
                )
            )
            if ctx is not None
            else None
        )
        try:
            return service.open_artifact_session(
                artifact_path, module=module, max_uncompressed_bytes=max_uncompressed_bytes
            )
        finally:
            PREPARATION_PROGRESS.reset(token)

    @registry.tool(annotations=SESSION_STATE)
    def asc_diff_dex_sessions(
        old_session_id: Annotated[str, Field(description="Open immutable baseline session ID")],
        new_session_id: Annotated[
            str, Field(description="Open immutable candidate revision session ID")
        ],
        kind: Annotated[
            Literal["all", "class", "method", "field"],
            Field(description="Declaration kind; method modes accept all or method"),
        ] = "all",
        change: Annotated[
            Literal["all", "added", "removed", "modified", "indeterminate"],
            Field(description="Modified requires metadata mode; indeterminate is instruction-only"),
        ] = "all",
        offset: Annotated[
            int, Field(ge=0, description="Zero-based offset in difference rows, not a DEX offset")
        ] = 0,
        limit: Annotated[
            int, Field(ge=1, le=1000, description="Difference page size, server-capped")
        ] = 100,
        comparison: Annotated[
            Literal[
                "declarations", "declaration_attributes", "method_instructions", "method_locations"
            ],
            Field(
                description="Compare identities, attributes, method code, or exact code locations"
            ),
        ] = "declarations",
        method_descriptor: Annotated[
            str | None, Field(description="Full DEX descriptor, required only for method_locations")
        ] = None,
    ) -> DiffResult:
        """Compare immutable DEX revisions and return full descriptors and source hashes.

        Declaration comparison remains the default. Method instruction mode normalizes pool
        references, static call-site and method-handle definitions, and exception tables.
        Declaration attribute mode compares flags, inheritance, annotations and encoded
        static initial values without decoding instructions. Debug info and runtime behavior
        are outside scope. Method locations
        compares one exact method and pages changed spans, frame and exception regions.
        Whole-revision identity, attribute and instruction inventories use bounded temporary
        disk storage.
        """
        return service.diff_dex_sessions(
            old_session_id,
            new_session_id,
            kind=kind,
            change=change,
            offset=offset,
            limit=limit,
            comparison=comparison,
            method_descriptor=method_descriptor,
        )

    @registry.tool(annotations=SESSION_STATE)
    def asc_secret_candidates(
        session_id: Annotated[str, Field(description="Open immutable DEX or artifact session ID")],
        pattern: Annotated[
            Literal[
                "all",
                "aws_access_key_id",
                "github_classic_token",
                "google_api_key",
                "private_key_marker",
                "credential_assignment",
                "jwt_like",
            ],
            Field(description="Fixed candidate pattern family, not arbitrary regex"),
        ] = "all",
        include_values: Annotated[
            bool, Field(description="Explicit opt-in to return sensitive matched candidate values")
        ] = False,
        max_scan_bytes: Annotated[
            int,
            Field(
                ge=1, le=268435456, description="Cumulative decoded UTF-8 string-pool byte budget"
            ),
        ] = 67108864,
        offset: Annotated[
            int, Field(ge=0, description="Zero-based candidate offset in DEX/string/pattern order")
        ] = 0,
        limit: Annotated[
            int, Field(ge=1, le=1000, description="Redacted candidate page size, server-capped")
        ] = 100,
    ) -> SecretResult:
        """Find redacted candidate secrets in DEX strings with exact pool indices and fingerprints.

        Uses native DEX string pools without Java.
        Values are redacted unless include_values=true.
        Candidate validity and instruction use sites remain untested. The default stays redacted;
        any requested value that cannot fit inline keeps its exact pool range and an omission code.
        Follow next_offset to read every candidate. Total scanned strings remain capped at 2M.
        Assets, native code, runtime values and arbitrary encodings are outside this scan.
        """
        return service.secret_candidates(
            session_id,
            pattern=pattern,
            max_scan_bytes=max_scan_bytes,
            offset=offset,
            limit=limit,
            include_values=include_values,
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_apk_info(
        apk_path: ApkPath,
        include_sha256: Annotated[
            bool, Field(description="Compute a full input SHA-256 when true")
        ] = True,
    ) -> ApkInfoResult:
        """Inspect APK size, SHA-256, manifest presence, and top-level DEX entries."""
        return service.apk_info(apk_path, include_sha256=include_sha256)

    @registry.tool(annotations=READ_ONLY)
    def asc_list_apk_entries(
        apk_path: Annotated[
            str, Field(description="Archive or standalone DEX path within allowed roots")
        ],
        kind: Annotated[
            Literal["manifest", "resource", "asset", "native", "dex", "metadata", "other"] | None,
            Field(description="Entry category; omit for all file entries"),
        ] = None,
        prefix: Annotated[
            str | None, Field(description="Case-sensitive literal ZIP path prefix")
        ] = None,
        offset: Annotated[
            int, Field(ge=0, description="Zero-based offset in sorted filtered entries")
        ] = 0,
        limit: Annotated[
            int, Field(ge=1, le=1000, description="Page size, capped by server limits")
        ] = 100,
    ) -> ArchiveResult:
        """List archive contents or a standalone DEX file without extracting files.

        SHA-256 binds this page to the input. Standalone DEX entries use the original basename
        and bytes, without code validation or ZIP CRC metadata. Archive CRCs are declarations.
        Native rows are an archive inventory, not ELF analysis. Follow next_offset for more.
        """
        return service.query_archive(
            apk_path, operation="list_entries", kind=kind, prefix=prefix, offset=offset, limit=limit
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_read_apk_entry(
        apk_path: Annotated[
            str, Field(description="Archive or standalone DEX path within allowed roots")
        ],
        entry_path: Annotated[
            str, Field(description="Exact entry path or standalone DEX basename from inventory")
        ],
        max_bytes: Annotated[
            int,
            Field(ge=1, le=131072, description="Maximum returned content bytes before encoding"),
        ] = 16384,
        decode_xml: Annotated[
            bool,
            Field(description="Decode complete XML entries up to 4 MiB; false reads raw bytes"),
        ] = True,
        byte_offset: Annotated[
            int,
            Field(
                ge=0,
                description="Byte offset in raw or fully decoded content; follow next_byte_offset",
            ),
        ] = 0,
    ) -> ArchiveResult:
        """Read bounded entry bytes as UTF-8 or base64, with input hash and entry provenance.

        Binary XML decoding and returned-content truncation are separate statuses. Partial raw
        reads do not verify CRC. Resource IDs are not resolved; no filesystem extraction occurs.
        Standalone DEX bytes remain original, including 041 headers; code validation is separate.
        """
        return service.query_archive(
            apk_path,
            operation="read_entry",
            entry_path=entry_path,
            max_bytes=max_bytes,
            decode_xml=decode_xml,
            byte_offset=byte_offset,
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_manifest_summary(
        apk_path: Annotated[str, Field(description="APK path within the configured allowed roots")],
        offset: Annotated[
            int, Field(ge=0, description="Zero-based component offset in manifest order")
        ] = 0,
        limit: Annotated[
            int, Field(ge=1, le=1000, description="Component page size, server-capped")
        ] = 100,
    ) -> ManifestResult:
        """Read structured Manifest components, filters, metadata and permission inheritance.

        Raw declarations are preserved separately. Unspecified exported defaults and resource
        values remain unresolved. Provider path rules and URI grants need separate review;
        permission inheritance is static triage, not a runtime accessibility or vulnerability test.
        """
        return service.query_archive(
            apk_path, operation="manifest_summary", offset=offset, limit=limit
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_get_manifest(
        apk_path: ApkPath,
        offset: Offset = 0,
        limit: Limit = 500,
        backend: Backend = "droidasc",
    ) -> LegacyResult:
        """Decode AndroidManifest.xml and return a bounded page of XML lines."""
        return service.get_manifest(apk_path, offset=offset, limit=limit, backend=backend)

    @registry.tool(annotations=READ_ONLY)
    def asc_list_classes(
        apk_path: ApkPath,
        prefix: Prefix = None,
        threads: Threads = 8,
        offset: Offset = 0,
        limit: Limit = 200,
        backend: Backend = "droidasc",
    ) -> LegacyResult:
        """List class descriptors, optionally filtered by package or class prefix."""
        return service.list_classes(
            apk_path,
            prefix=prefix,
            backend=backend,
            threads=threads,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_get_class_source(
        apk_path: ApkPath,
        class_name: ClassName,
        threads: Threads = 8,
        offset: Offset = 0,
        limit: Limit = 500,
        backend: Backend = "droidasc",
    ) -> LegacyResult:
        """Locate and decompile one class, returning a bounded page of source lines."""
        return service.get_class_source(
            apk_path,
            class_name=class_name,
            backend=backend,
            threads=threads,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_find_refs(
        apk_path: ApkPath,
        kind: ReferenceKind,
        value: Value = None,
        class_name: OptionalClass = None,
        fuzzy_class: FuzzyClass = False,
        threads: Threads = 8,
        offset: Offset = 0,
        limit: Limit = 200,
        backend: Backend = "droidasc",
    ) -> LegacyResult:
        """Find cross-DEX references or direct subclasses/interface implementors.

        extends/impl use an exact class in value and return direct declarations only.
        Optional rust_asc supports string/type/method/field only and has unverified coverage.
        """
        return service.find_refs(
            apk_path,
            kind=kind,
            backend=backend,
            value=value,
            class_name=class_name,
            fuzzy_class=fuzzy_class,
            threads=threads,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def asc_analyze_dex(
        dex_paths: DexPaths,
        operation: Annotated[
            Literal[
                "info",
                "list_classes",
                "get_class_source",
                "find_refs",
                "get_manifest",
                "list_methods",
                "get_method_source",
                "find_method_refs",
                "get_method_calls",
                "get_call_graph",
                "find_field_refs",
                "find_string_refs",
                "search_refs",
                "find_type_refs",
                "build_xref_index",
                "search_members",
                "search_strings",
                "search_classes",
                "get_class_outline",
                "get_class_hierarchy",
                "get_method_relationships",
                "get_declaration_metadata",
                "find_annotation_declarations",
                "get_string_constants",
                "search_method_bodies",
                "disassemble_method",
                "get_class_source_metadata",
            ],
            Field(
                description="Static DEX operation; method selection preserves "
                "exact overload identity"
            ),
        ] = "info",
        prefix: Prefix = None,
        class_name: OptionalClass = None,
        method_descriptor: MethodId = None,
        method_name: MethodName = None,
        field_descriptor: FieldId = None,
        field_access: FieldAccess = "all",
        type_descriptor: TypeId = None,
        type_relation: TypeRelation = "all",
        type_match: TypeMatch = "exact",
        source_format: SourceFormat = "auto",
        debug_info: DebugInfo = False,
        kind: ReferenceKind = "string",
        value: Value = None,
        case_sensitive: CaseSensitive = True,
        member_match: MemberMatch = "descriptor",
        target_descriptor: Annotated[
            str | None,
            Field(
                description="Exact prototype for method_name selection; "
                "search_refs prototype or field-type filter"
            ),
        ] = None,
        fuzzy_class: FuzzyClass = False,
        threads: Threads = 8,
        offset: Offset = 0,
        limit: Limit = 200,
        direction: Annotated[
            Literal["incoming", "outgoing", "both"],
            Field(description="Graph direction; edges retain caller-to-callee orientation."),
        ] = "both",
        depth: Annotated[
            int,
            Field(
                ge=1,
                le=5,
                description="Graph hop bound; bounded frontiers or an on-demand calls-only index.",
            ),
        ] = 2,
        max_nodes: Annotated[
            int, Field(ge=1, le=500, description="Call-graph node budget including the root.")
        ] = 200,
        max_edges: Annotated[
            int,
            Field(
                ge=1,
                le=1000,
                description="Graph call-site budget; repeated calls remain separate edges.",
            ),
        ] = 500,
        payload_at: PayloadAt = None,
        body_search_scope: BodySearchScope = "instruction",
        graph_format: GraphFormat = "bounded",
        hierarchy_view: HierarchyView = "direct",
        annotation_type: AnnotationType = None,
        declaration_kind: AnnotationDeclarationKind = "all",
        visibility: AnnotationVisibility = "all",
    ) -> DexResult:
        """Analyze 1-64 standard DEX files with source hashes and per-DEX provenance.

        Returns status=ok, error, or not_applicable. Errors carry a diagnostic code;
        duplicate class definitions are rejected. Manifest is not applicable to DEX.
        Coverage is limited to supplied files; this tool does not unpack applications.
        Native instruction/declaration queries need no JVM; Smali uses ASC.
        source_format=pseudocode uses ASC; baksmali uses Smali/JDK. DEX Java is unavailable.
        find_method_refs/get_method_calls return declared instruction targets, not runtime dispatch.
        Use a full method_descriptor, e.g. Lpkg/C;->name(I)Ljava/lang/String;.
        Or supply exact class_name and method_name for a declared method; target_descriptor
        optionally selects its prototype. Ambiguous names fail without choosing an overload.
        For find_method_refs, exact owner/name/prototype also matches external invoke operands.
        find_field_refs requires field_descriptor (Lpkg/C;->name:I).
        field_access filters reads/writes; inheritance and reflective accesses are not resolved.
        find_type_refs reports static type relations. type_relation=operand selects explicit
        instruction type operands without an index; type_match optionally selects substrings.
        build_xref_index builds a bounded complete static index; one-shot indexes are temporary.
        get_call_graph uses bounded frontiers or an index for multi-hop static exploration.
        Graph depth/node/edge/byte boundaries and unresolved dynamic sites are explicit.
        search_members scans declarations without building an index; kind=method/field.
        find_string_refs accepts a literal value and returns const-string/jumbo use sites.
        value is a case-sensitive literal substring of the full descriptor, not regex.
        class_name restricts exact owner. search_strings scans DEX string-pool values
        using a case-sensitive literal value, not instruction use sites.
        source_format=auto uses ASC exact-method Smali without Java;
        source_format=pseudocode uses ASC; baksmali uses Smali/JDK. DEX Java is unavailable.
        java never silently falls back, smali always disassembles that exact method.
        """
        return service.analyze_dex(
            dex_paths,
            operation=operation,
            prefix=prefix,
            class_name=class_name,
            method_descriptor=method_descriptor,
            method_name=method_name,
            field_descriptor=field_descriptor,
            field_access=field_access,
            type_descriptor=type_descriptor,
            type_relation=type_relation,
            type_match=type_match,
            source_format=source_format,
            debug_info=debug_info,
            kind=kind,
            value=value,
            case_sensitive=case_sensitive,
            member_match=member_match,
            target_descriptor=target_descriptor,
            fuzzy_class=fuzzy_class,
            threads=threads,
            offset=offset,
            limit=limit,
            direction=direction,
            depth=depth,
            max_nodes=max_nodes,
            max_edges=max_edges,
            payload_at=payload_at,
            body_search_scope=body_search_scope,
            graph_format=graph_format,
            hierarchy_view=hierarchy_view,
            annotation_type=annotation_type,
            declaration_kind=declaration_kind,
            visibility=visibility,
        )

    @registry.tool(annotations=SESSION_STATE)
    def asc_open_dex_session(dex_paths: DexPaths, ctx: Context = None) -> DexResult:
        """Validate and snapshot DEX inputs once; return an immutable hash-bound session.

        Reuses the validated bundle, not a resident engine. Idle sessions expire and may
        be evicted at capacity. Source file changes require opening a new session.
        """
        token = PREPARATION_PROGRESS.set(
            (
                lambda completed, total, message: anyio.from_thread.run(
                    ctx.report_progress, completed, total, message
                )
            )
            if ctx is not None
            else None
        )
        try:
            return service.open_dex_session(dex_paths)
        finally:
            PREPARATION_PROGRESS.reset(token)

    @registry.tool(annotations=SESSION_STATE)
    def asc_close_dex_session(session_id: SessionId) -> DexResult:
        """Close a DEX session; active queries finish before its stored files are removed."""
        return service.sessions.close(session_id)

    @registry.tool(annotations=SESSION_STATE)
    def asc_query_dex_session(
        session_id: SessionId,
        reference_format: Annotated[
            Literal["flat", "grouped"],
            Field(
                description="Reference rows or caller groups with complete evidence; default flat"
            ),
        ] = "flat",
        cursor: Annotated[
            str | None,
            Field(
                min_length=1,
                max_length=1024,
                description="Grouped next_cursor for the same session/query; leave offset at zero",
            ),
        ] = None,
        operation: Annotated[
            Literal[
                "info",
                "list_classes",
                "get_class_source",
                "find_refs",
                "get_manifest",
                "list_methods",
                "get_method_source",
                "find_method_refs",
                "get_method_calls",
                "get_call_graph",
                "find_field_refs",
                "find_string_refs",
                "search_refs",
                "find_type_refs",
                "build_xref_index",
                "search_members",
                "search_strings",
                "search_classes",
                "get_class_outline",
                "get_class_hierarchy",
                "get_method_relationships",
                "get_declaration_metadata",
                "find_annotation_declarations",
                "get_string_constants",
                "search_method_bodies",
                "disassemble_method",
                "get_class_source_metadata",
            ],
            Field(description="Session operation; graph frontiers and type indexes run on demand"),
        ] = "info",
        prefix: Prefix = None,
        class_name: OptionalClass = None,
        method_descriptor: MethodId = None,
        method_name: MethodName = None,
        field_descriptor: FieldId = None,
        field_access: FieldAccess = "all",
        type_descriptor: TypeId = None,
        type_relation: TypeRelation = "all",
        type_match: TypeMatch = "exact",
        source_format: SourceFormat = "auto",
        debug_info: DebugInfo = False,
        kind: ReferenceKind = "string",
        value: Value = None,
        case_sensitive: CaseSensitive = True,
        member_match: MemberMatch = "descriptor",
        target_descriptor: Annotated[
            str | None,
            Field(
                description="Exact prototype for method_name selection; "
                "search_refs prototype or field-type filter"
            ),
        ] = None,
        fuzzy_class: FuzzyClass = False,
        threads: Threads = 8,
        offset: Offset = 0,
        limit: Limit = 200,
        direction: Annotated[
            Literal["incoming", "outgoing", "both"],
            Field(description="Graph direction; edges retain caller-to-callee orientation."),
        ] = "both",
        depth: Annotated[
            int,
            Field(
                ge=1,
                le=5,
                description="Hop bound; bounded frontiers or an on-demand calls-only index.",
            ),
        ] = 2,
        max_nodes: Annotated[
            int, Field(ge=1, le=500, description="Call-graph node budget including the root.")
        ] = 200,
        max_edges: Annotated[
            int,
            Field(
                ge=1,
                le=1000,
                description="Graph call-site budget; repeated calls remain separate edges.",
            ),
        ] = 500,
        payload_at: PayloadAt = None,
        body_search_scope: BodySearchScope = "instruction",
        graph_format: GraphFormat = "bounded",
        dex_entry: Annotated[
            str | None, Field(min_length=1, description="Exact DEX entry for string references")
        ] = None,
        hierarchy_view: HierarchyView = "direct",
        annotation_type: AnnotationType = None,
        declaration_kind: AnnotationDeclarationKind = "all",
        visibility: AnnotationVisibility = "all",
        string_index: Annotated[
            int | None, Field(ge=0, description="Exact string pool index; pair with dex_entry")
        ] = None,
        include_string_values: Annotated[
            bool | None,
            Field(strict=True, description="For find_string_refs; false returns sites only"),
        ] = None,
    ) -> DexResult:
        """Query an immutable DEX session in a supervised worker, with original provenance.

        Native instruction/declaration queries need no JVM; Smali uses ASC.
        search_refs combines literal owner/name/prototype filters without global preprocessing.
        find_string_refs accepts a literal value or a dex_entry/string_index and returns
        const-string/jumbo use sites. include_string_values=false omits raw strings.
        target_descriptor optionally filters exact prototypes/field types.
        find_method_refs/get_method_calls return declared instruction targets, not runtime dispatch.
        method_descriptor is the full DEX class->name(args)return identity.
        Or supply exact class_name and method_name for a declared method; target_descriptor
        optionally selects its prototype. Ambiguous names fail without choosing an overload.
        For find_method_refs, exact owner/name/prototype also matches external invoke operands.
        find_field_refs requires field_descriptor (Lpkg/C;->name:I).
        field_access filters reads/writes; inheritance and reflective accesses are not resolved.
        build_xref_index persists an atomic static index for this session's lifetime.
        get_call_graph uses bounded frontiers or an index for multi-hop static exploration.
        Inspect truncation_reasons and unresolved_sites; graph edges are declared operands.
        An optional configured durable cache restores matching indexes across server restarts.
        find_type_refs with type_relation=operand scans explicit type operands without an index,
        using exact or literal substring type_match. Other type scopes build/reuse the index.
        instruction includes member-type and catch relations; exact matching preserves arrays.
        search_members scans declarations or reuses an existing index; kind=method/field.
        value is a case-sensitive literal substring of the full descriptor, not regex.
        class_name restricts exact owner. search_strings scans DEX string-pool values
        using a case-sensitive literal value, not instruction use sites.
        Identical discovery and non-indexed reference pages reuse a bounded session cache.
        Reference pages can stop at the byte budget before limit; continue with next_offset.
        reference_format=grouped returns groups with matches/evidence for instruction references.
        In grouped format limit counts caller groups; total/offset/returned_sites count sites.
        Continue with next_cursor and identical selectors; a large caller may span pages.
        source_format=auto uses ASC exact-method Smali.
        source_format=pseudocode uses ASC; baksmali uses Smali/JDK. DEX Java is unavailable.
        """
        return service.query_dex_session(
            session_id,
            dex_entry=dex_entry,
            string_index=string_index,
            include_string_values=include_string_values,
            reference_format=reference_format,
            cursor=cursor,
            operation=operation,
            prefix=prefix,
            class_name=class_name,
            method_descriptor=method_descriptor,
            method_name=method_name,
            field_descriptor=field_descriptor,
            field_access=field_access,
            type_descriptor=type_descriptor,
            type_relation=type_relation,
            type_match=type_match,
            source_format=source_format,
            debug_info=debug_info,
            kind=kind,
            value=value,
            case_sensitive=case_sensitive,
            member_match=member_match,
            target_descriptor=target_descriptor,
            fuzzy_class=fuzzy_class,
            threads=threads,
            offset=offset,
            limit=limit,
            direction=direction,
            depth=depth,
            max_nodes=max_nodes,
            max_edges=max_edges,
            payload_at=payload_at,
            body_search_scope=body_search_scope,
            graph_format=graph_format,
            hierarchy_view=hierarchy_view,
            annotation_type=annotation_type,
            declaration_kind=declaration_kind,
            visibility=visibility,
        )

    legacy_tool_names = {tool.name for tool in registry.tools}

    @registry.tool(annotations=SESSION_STATE)
    def load_artifact(
        path: Annotated[str, Field(description="APK, DEX, JAR or Android archive path")],
        max_uncompressed_bytes: Annotated[
            int,
            Field(ge=1, le=2147483648, description="DEX preparation and archive comparison budget"),
        ] = 134217728,
        module: ModuleSelection = None,
        include_embedded_dex: Annotated[
            bool,
            Field(
                description="AAB only: include physical DEX in selected module assets and resources"
            ),
        ] = False,
    ) -> ArtifactHandleResult:
        """Open an immutable artifact handle; DEX preparation starts on the first code query."""
        return service.load_artifact(
            path,
            max_uncompressed_bytes=max_uncompressed_bytes,
            module=module,
            include_embedded_dex=include_embedded_dex,
        )

    @registry.tool(annotations=SESSION_STATE)
    def apk_open_split(
        analysis_id: AnalysisId,
        path: Annotated[
            str, Field(min_length=1, description="Exact nested APK path from the inventory")
        ],
    ) -> SplitHandleResult:
        """Open one APK from an APKS or XAPK handle and return an independent analysis handle."""
        return service.open_split(analysis_id, path)

    @registry.tool(annotations=SESSION_STATE)
    def apk_open_dex_entry(
        analysis_id: AnalysisId,
        path: Annotated[
            str, Field(min_length=1, description="Exact physical DEX path from artifact inventory")
        ],
    ) -> DexEntryHandleResult:
        """Open one exact archive DEX as an independent analysis handle."""
        return service.open_dex_entry(analysis_id, path)

    @registry.tool(annotations=SESSION_STATE)
    def apk_open_split_set(
        analysis_id: AnalysisId,
        paths: Annotated[
            list[str],
            Field(min_length=1, description="Explicit nested APK paths from the inventory"),
        ],
    ) -> SplitSetResult:
        """Prepare one DEX handle across the selected APKs, without merging archive metadata."""
        return service.open_split_set(analysis_id, paths)

    @registry.tool(annotations=SESSION_STATE)
    def close_artifact(analysis_id: AnalysisId) -> CloseArtifactResult:
        """Release a handle after its queries finish; active queries retain their files."""
        return service.close_artifact(analysis_id)

    @registry.tool(annotations=READ_ONLY)
    def apk_get_summary(
        analysis_id: AnalysisId,
        offset: Annotated[int, Field(ge=0, description="Zero-based inventory row offset")] = 0,
        limit: Annotated[int, Field(ge=1, le=1000, description="Inventory rows per page")] = 100,
    ) -> ArtifactSummaryResult:
        """Inspect original identity, DEX/JVM inventory, Android metadata and native ABIs."""
        return service.query_artifact(
            analysis_id,
            operation="artifact_inventory",
            include_summary=True,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY, output_contract=ArtifactManifestResult)
    def apk_get_manifest(
        analysis_id: AnalysisId,
        include_xml: Annotated[
            bool,
            Field(description="Page XML in detailed view or attach complete XML to compact"),
        ] = False,
        offset: Annotated[
            int,
            Field(
                ge=0, description="Zero-based component, launcher, XML line or code point offset"
            ),
        ] = 0,
        limit: Annotated[
            int | None,
            Field(
                ge=1,
                description="Maximum components, launchers, XML lines or XML code points",
            ),
        ] = None,
        module: Annotated[
            str | None,
            Field(description="One selected AAB module; required for a multi-module handle"),
        ] = None,
        view: Annotated[
            Literal["detailed", "compact", "combined", "launchers"],
            Field(
                description=(
                    "Detailed declarations, compact inventory, combined with XML when it fits, "
                    "or declared launcher candidates"
                )
            ),
        ] = "detailed",
        response_byte_limit: Annotated[
            int | None,
            Field(
                ge=DEFAULT_ARCHIVE_RESPONSE_BYTES,
                strict=True,
                description="Combined response budget, or compact with XML up to 1 MiB",
            ),
        ] = None,
        structured_only: Annotated[
            bool,
            Field(strict=True, description="Omit the duplicate text copy on success"),
        ] = False,
        page_unit: Annotated[
            Literal["lines", "characters"],
            Field(description="Read Manifest XML by lines or by Unicode code points"),
        ] = "lines",
        resolve_intent_resources: Annotated[
            bool,
            Field(strict=True, description="Attach intent data values from the local table"),
        ] = False,
        allow_ambiguous_activities: Annotated[
            bool,
            Field(
                strict=True, description="Preserve duplicate activity declarations with evidence"
            ),
        ] = False,
    ) -> ArtifactManifestResult | CallToolResult:
        """Read Manifest metadata or XML; follow next_offset until has_more is false.

        Use view=combined for detailed rows with XML, or view=compact and include_xml=true
        for compact rows with XML. Both attach XML only on the first component page when it
        fits. If xml_complete is false, omit view and request include_xml=true at xml_next_offset.
        The optional response_byte_limit can raise the 256 KiB default for combined results
        or for the first compact page with XML, within the server's configured output budget.
        For a line that does not fit, use include_xml=true and page_unit=characters.
        Detailed and combined views can join intent data to declared resource values.
        This preserves raw references and does not select a device configuration.
        Use view=launchers for the activities and aliases declaring MAIN and LAUNCHER or
        LEANBACK_LAUNCHER in the same intent filter. This is Manifest evidence, not an
        installed device's launcher resolution. Alias targets are checked in that Manifest only.
        Opt in to preserve ambiguous activity declarations without choosing an alias target.
        Set structured_only=true if your client reads structuredContent directly.
        """
        if response_byte_limit is not None and not (
            view == "combined" or (view == "compact" and include_xml)
        ):
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "response_byte_limit requires combined view or compact with XML",
            }
        if (
            view == "compact"
            and response_byte_limit is not None
            and (response_byte_limit > MAX_COMPACT_XML_RESPONSE_BYTES)
        ):
            raise ValueError("Compact XML response_byte_limit is at most 1 MiB")
        if view == "combined" and include_xml:
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "view=combined already requests XML; omit include_xml",
            }
        if view == "launchers" and include_xml:
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "view=launchers requires structured declarations; omit include_xml",
            }
        xml_only = view == "detailed" and include_xml
        if allow_ambiguous_activities and xml_only:
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "allow_ambiguous_activities requires component rows, not XML-only pages",
            }
        if resolve_intent_resources and (xml_only or view in {"compact", "launchers"}):
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "resolve_intent_resources requires detailed rows or combined view",
            }
        if page_unit == "characters" and not xml_only:
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "page_unit=characters requires detailed view and include_xml=true",
            }
        if limit is None:
            if page_unit == "characters":
                limit = 64 * 1024
            else:
                limit = min(1000, settings.max_page_size) if view == "compact" else 100
        if page_unit == "lines" and limit > 1000:
            raise ValueError("Manifest row and line limits are at most 1000")
        compact_xml = view == "compact" and include_xml and offset == 0
        result = service.query_artifact(
            analysis_id,
            operation="manifest_xml" if xml_only else "manifest_summary",
            offset=offset,
            limit=limit,
            module=module,
            view=view,
            page_unit=page_unit,
            **({"resolve_intent_resources": True} if resolve_intent_resources else {}),
            **({"allow_ambiguous_activities": True} if allow_ambiguous_activities else {}),
            **({"compact_xml": True} if compact_xml else {}),
            **(
                {"response_byte_limit": response_byte_limit}
                if compact_xml or view == "combined"
                else {}
            ),
        )
        if structured_only and result.get("status") == "ok":
            return CallToolResult(content=[], structured_content=result)
        return result

    @registry.tool(annotations=READ_ONLY, output_contract=ArchiveResult)
    def apk_list_entries(
        analysis_id: AnalysisId,
        kind: Annotated[
            Literal["manifest", "resource", "asset", "native", "dex", "metadata", "other"] | None,
            Field(description="Entry category; omit to include every category"),
        ] = None,
        prefix: Annotated[str | None, Field(description="Literal entry path prefix")] = None,
        offset: Annotated[int, Field(ge=0, description="Zero-based entry offset")] = 0,
        limit: Annotated[int, Field(ge=1, le=1000, description="Entries per page")] = 100,
        response_byte_limit: Annotated[
            int | None,
            Field(
                ge=DEFAULT_ARCHIVE_RESPONSE_BYTES,
                le=MAX_ARCHIVE_LIST_RESPONSE_BYTES,
                strict=True,
                description="Encoded worker page budget; server limits still apply",
            ),
        ] = None,
        structured_only: Annotated[
            bool,
            Field(strict=True, description="Omit the duplicate text copy on success"),
        ] = False,
        scope: Annotated[
            Literal["archive", "selected_modules"],
            Field(description="Whole archive or the modules selected on a loaded AAB"),
        ] = "archive",
    ) -> ArchiveResult | CallToolResult:
        """List original archive entries with sizes and native ABIs, ordered by path.

        Use scope=selected_modules to page the AAB handle's selected modules together.
        Follow next_offset with unchanged filters. response_byte_limit can raise the default
        256 KiB page budget. Set structured_only=true if your client reads structuredContent.
        """
        result = service.query_artifact(
            analysis_id,
            operation="list_entries",
            kind=kind,
            prefix=prefix,
            offset=offset,
            limit=limit,
            response_byte_limit=response_byte_limit,
            **({"scope": scope} if scope != "archive" else {}),
        )
        if structured_only and result.get("status") == "ok":
            return CallToolResult(content=[], structured_content=result)
        return result

    @registry.tool(annotations=READ_ONLY)
    def apk_list_native_libraries(
        analysis_id: AnalysisId,
        offset: Annotated[int, Field(ge=0, description="Zero-based library entry offset")] = 0,
        limit: Annotated[int, Field(ge=1, le=1000, description="Library entries per page")] = 100,
    ) -> NativeLibraryResult:
        """List packaged libraries by ABI and name, with original paths and an ABI preview.

        AABs cover selected modules. Nested APKs and library contents are not inspected.
        """
        return service.query_artifact(
            analysis_id, operation="native_libraries", offset=offset, limit=limit
        )

    @registry.tool(annotations=READ_ONLY, output_contract=ArchiveResult)
    def apk_get_resource_content(
        analysis_id: AnalysisId,
        path: Annotated[
            str,
            Field(
                description="Exact archive entry path, or first-level nested JAR class path "
                "from apk_list_classes"
            ),
        ],
        max_bytes: Annotated[
            int,
            Field(
                ge=1,
                le=MAX_ARCHIVE_RESOURCE_BYTES,
                description="Content bytes per page before encoding",
            ),
        ] = 131072,
        byte_offset: Annotated[
            int, Field(ge=0, description="Byte offset; decoded XML uses UTF-8 bytes")
        ] = 0,
        decode_xml: Annotated[
            bool, Field(description="Decode XML including compiled AAB XML; false preserves bytes")
        ] = True,
        structured_only: Annotated[
            bool,
            Field(strict=True, description="Omit the duplicate text copy on success"),
        ] = False,
    ) -> ArchiveResult | CallToolResult:
        """Read text/XML or base64 with a MIME type hint; follow next_byte_offset.

        AAB module manifests and res/*.xml may use AAPT2 protobuf XML.
        decode_xml=false preserves bytes. A filename-based MIME type does not verify content.
        Pages can explicitly request up to 1 MiB, subject to the encoded response budget.
        Set structured_only=true if your client reads structuredContent directly.
        """
        # Treat Windows separators as aliases only in the caller's ZIP selector.
        result = service.query_artifact(
            analysis_id,
            operation="read_entry",
            entry_path=path.replace("\\", "/"),
            max_bytes=max_bytes,
            byte_offset=byte_offset,
            decode_xml=decode_xml,
        )
        if structured_only and result.get("status") in {"ok", "partial"}:
            return CallToolResult(content=[], structured_content=result)
        return result

    @registry.tool(annotations=READ_ONLY, output_contract=ResourceInventoryResult)
    def apk_list_resource_symbols(
        analysis_id: AnalysisId,
        module: Annotated[
            str | None,
            Field(description="One selected AAB module; required for a multi-module handle"),
        ] = None,
        package_name: Annotated[
            str | None, Field(description="Exact, case-sensitive resource package name")
        ] = None,
        resource_type: Annotated[
            str | None, Field(description="Exact resource type, such as string, drawable, or style")
        ] = None,
        name_prefix: Annotated[
            str | None,
            Field(description="Literal, case-sensitive prefix of the unqualified entry name"),
        ] = None,
        offset: Annotated[
            int, Field(ge=0, strict=True, description="Zero-based filtered symbol offset")
        ] = 0,
        limit: Annotated[
            int | None,
            Field(ge=1, strict=True, description="Maximum symbols per page; defaults to 100"),
        ] = None,
        structured_only: Annotated[
            bool, Field(strict=True, description="Omit the duplicate text copy on success")
        ] = False,
    ) -> ResourceInventoryResult | CallToolResult:
        """Discover declarations in an APK or selected AAB module's resource table.

        Follow next_offset with the same handle, module and filters. Copy resource_name or
        resource_id into apk_lookup_resource_ids to read configurations and values.
        APK rows merge identical declarations across configurations. An AAB declaration can
        have a name without a numeric ID. Inventory does not resolve aliases or read values.
        """
        result = service.query_artifact(
            analysis_id,
            operation="resource_inventory",
            module=module,
            package_name=package_name,
            resource_type=resource_type,
            name_prefix=name_prefix,
            offset=offset,
            limit=limit if limit is not None else min(100, settings.max_page_size),
        )
        if structured_only and result.get("status") == "ok":
            return CallToolResult(content=[], structured_content=result)
        return result

    @registry.tool(annotations=READ_ONLY, output_contract=ResourceValuePageResult)
    def apk_get_resource_value_page(
        analysis_id: AnalysisId,
        resource: Annotated[str, Field(description="One exact resource ID or package:type/name")],
        module: Annotated[
            str | None,
            Field(description="One selected AAB module; required for a multi-module handle"),
        ] = None,
        value_offset: Annotated[
            int, Field(ge=0, strict=True, description="Zero-based declared value offset")
        ] = 0,
        member_offset: Annotated[
            int,
            Field(
                ge=0, strict=True, description="Zero-based member offset within a compound value"
            ),
        ] = 0,
        member_limit: Annotated[
            int | None,
            Field(ge=1, strict=True, description="Maximum members per page; defaults to 100"),
        ] = None,
        value_part: Annotated[
            Literal["text", "spans"] | None,
            Field(description="Read only the text or style spans of the selected value or member"),
        ] = None,
        part_offset: Annotated[
            int,
            Field(ge=0, strict=True, description="Code-point or style-span offset in value_part"),
        ] = 0,
        structured_only: Annotated[
            bool, Field(strict=True, description="Omit the duplicate text copy on success")
        ] = False,
    ) -> ResourceValuePageResult | CallToolResult:
        """Read one declared configuration value and a bounded page of its compound members.

        Keep the handle, selector, module and value_offset fixed while following next_member_offset.
        Then use next_value_offset with member_offset=0. Values are static table declarations.
        If one string or macro is too large, retry at the same offsets with value_part=text.
        For a styled string, also read value_part=spans. Each part selects one member only;
        follow part_page.next_offset as part_offset before advancing to another member or value.
        """
        result = service.query_artifact(
            analysis_id,
            operation="resource_value_page",
            resource_ids=[resource],
            module=module,
            value_offset=value_offset,
            member_offset=member_offset,
            limit=member_limit if member_limit is not None else min(100, settings.max_page_size),
            value_part=value_part,
            part_offset=part_offset,
        )
        if structured_only and result.get("status") == "ok":
            return CallToolResult(content=[], structured_content=result)
        return result

    @registry.tool(annotations=READ_ONLY, output_contract=ResourceSymbolResult)
    def apk_lookup_resource_ids(
        analysis_id: AnalysisId,
        resource_ids: Annotated[
            list[str],
            Field(
                min_length=1,
                description="Hex IDs (0x7f010000, @7F010000) or exact names (@package:type/name)",
            ),
        ],
        module: Annotated[
            str | None,
            Field(description="One selected AAB module; required for a multi-module handle"),
        ] = None,
        include_file_paths: Annotated[
            bool,
            Field(
                strict=True,
                description="Include direct ZIP file paths from declared configurations",
            ),
        ] = False,
        include_references: Annotated[
            bool,
            Field(
                strict=True, description="Include direct scalar resource and attribute references"
            ),
        ] = False,
        include_style_references: Annotated[
            bool,
            Field(
                strict=True, description="Include style parents and direct reference-valued items"
            ),
        ] = False,
        include_configurations: Annotated[
            bool,
            Field(
                strict=True,
                description="Include declared configurations and each edge's provenance",
            ),
        ] = False,
        include_values: Annotated[
            bool,
            Field(
                strict=True,
                description="Include declared scalar and compound values by configuration",
            ),
        ] = False,
    ) -> ResourceSymbolResult:
        """Look up exact resource IDs or names in an APK or selected AAB module.

        Reads only the APK's resources.arsc or one AAB module's resources.pb. Results follow input
        order. include_file_paths lists direct paths for apk_get_resource_content;
        include_references lists direct scalar next hops; include_style_references adds declared
        style parents and reference-valued attributes. include_configurations adds configuration
        rows and attaches their indices to any requested edges. include_values adds typed declared
        scalar values and compound members with configuration indices. No option selects a
        device configuration, follows aliases or inheritance, or reads external tables.
        """
        return service.query_artifact(
            analysis_id,
            operation="resource_lookup",
            resource_ids=resource_ids,
            module=module,
            include_file_paths=include_file_paths,
            include_references=include_references,
            include_style_references=include_style_references,
            include_configurations=include_configurations,
            include_values=include_values,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_signing_info(
        analysis_id: AnalysisId,
        verify: Annotated[
            bool,
            Field(strict=True, description="Also verify the immutable APK with Android apksig"),
        ] = False,
        min_sdk: Annotated[
            int | None,
            Field(strict=True, ge=1, le=0x7FFFFFFF, description="Override the lowest checked API"),
        ] = None,
        max_sdk: Annotated[
            int | None,
            Field(strict=True, ge=1, le=0x7FFFFFFF, description="Override the highest checked API"),
        ] = None,
        v4_signature_path: Annotated[
            str | None,
            Field(
                strict=True, min_length=1, description="Explicit .idsig path under allowed roots"
            ),
        ] = None,
    ) -> SigningResult:
        """Inventory signing containers and optionally verify an immutable APK's signatures.

        Verification uses the configured Android SDK apksig JAR and JDK. Unspecified bounds
        use apksig defaults. Pass a .idsig path to check the APK and its v4 sidecar together.
        Does not establish signer trust or discover sibling files.
        """
        if v4_signature_path is not None and (not verify or (max_sdk is not None and max_sdk < 30)):
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "v4_signature_path requires verify=true and max_sdk >= 30 if specified",
            }
        if (not verify and (min_sdk is not None or max_sdk is not None)) or (
            min_sdk is not None and max_sdk is not None and min_sdk > max_sdk
        ):
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "Invalid verification range",
            }
        options = {"verify": True, "min_sdk": min_sdk, "max_sdk": max_sdk} if verify else {}
        if v4_signature_path is not None:
            options["v4_signature_path"] = v4_signature_path
        return service.query_artifact(analysis_id, operation="signing_inventory", **options)

    @registry.tool(annotations=READ_ONLY, output_contract=ArchiveEntryDiffResult)
    def apk_diff_archive_entries(
        left_analysis_id: AnalysisId,
        right_analysis_id: AnalysisId,
        prefix: Annotated[
            str, Field(description="Literal case-sensitive physical ZIP path prefix")
        ] = "",
        change: Annotated[
            Literal["all", "added", "removed", "modified", "repacked"],
            Field(description="Returned change types; counts still cover the whole prefix"),
        ] = "all",
        offset: Annotated[
            int, Field(ge=0, strict=True, description="Zero-based change offset")
        ] = 0,
        limit: Annotated[
            int | None, Field(ge=1, strict=True, description="Maximum change rows; defaults to 100")
        ] = None,
        structured_only: Annotated[
            bool, Field(strict=True, description="Omit the duplicate text copy on success")
        ] = False,
    ) -> ArchiveEntryDiffResult | CallToolResult:
        """Compare CRC-checked ZIP files by path and uncompressed SHA-256 in two open handles.

        Repacked means equal bytes with different compression method or compressed size. Follow
        next_offset with the same handles and filters. This does not descend into nested archives
        or reconstruct AAB modules or splits; for code identities use apk_diff.
        """
        result = service.diff_artifact_entries(
            left_analysis_id,
            right_analysis_id,
            prefix=prefix,
            change=change,
            offset=offset,
            limit=limit if limit is not None else min(100, settings.max_page_size),
        )
        if structured_only and result.get("status") == "ok":
            return CallToolResult(content=[], structured_content=result)
        return result

    metadata_tools = {tool.name for tool in registry.tools} - legacy_tool_names
    bridges = {"asc_ping", "asc_diff_dex_sessions", "asc_secret_candidates"}
    before_focused = {tool.name for tool in registry.tools}

    @registry.tool(annotations=READ_ONLY)
    def apk_diff(
        left_analysis_id: AnalysisId,
        right_analysis_id: AnalysisId,
        offset: Annotated[int, Field(ge=0, description="Zero-based change offset")] = 0,
        limit: Annotated[int, Field(ge=1, le=1000, description="Maximum changes per page")] = 200,
        view: Annotated[
            Literal["origins", "identities"],
            Field(description="Compare origins or group by class descriptor and bytecode kind"),
        ] = "origins",
    ) -> ArtifactClassDiffResult:
        """Compare class origins or logical identities in two handles, not content or behavior."""
        return service.diff_artifact_classes(
            left_analysis_id, right_analysis_id, offset=offset, limit=limit, view=view
        )

    register_focused_tools(registry, service)
    focused_tools = {tool.name for tool in registry.tools} - before_focused
    if settings.tool_profile == "artifact":
        advertised_tools = metadata_tools | focused_tools | bridges
        instructions = FOCUSED_ARTIFACT_INSTRUCTIONS
    elif settings.tool_profile == "artifact_preview":
        advertised_tools = metadata_tools | bridges | {"asc_query_dex_session"}
        instructions = ARTIFACT_INSTRUCTIONS
    else:
        advertised_tools = legacy_tool_names
        instructions = INSTRUCTIONS
    mcp = ToolProfileServer(
        "droidasc-mcp",
        lifespan=lifespan,
        instructions=instructions,
        tools=registry.tools,
        advertised_tools=advertised_tools,
    )
    register_workflows(
        mcp, service, instructions=instructions, focused=settings.tool_profile == "artifact"
    )
    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="MCP server for the Droid ASC APK decompiler")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind address")
    parser.add_argument("--port", type=int, default=8000, help="HTTP bind port")
    parser.add_argument(
        "--http-json-response", action="store_true", help="Use JSON instead of SSE for HTTP replies"
    )
    args = parser.parse_args()
    if args.http_json_response and args.transport != "streamable-http":
        parser.error("--http-json-response requires --transport streamable-http")

    server = build_server()
    if args.transport == "stdio":
        server.run()
    else:
        server.run(
            transport="streamable-http",
            host=args.host,
            port=args.port,
            json_response=args.http_json_response,
        )


if __name__ == "__main__":
    main()

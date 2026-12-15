"""Handle-oriented DEX tools adapted from aimardcr/asc-mcp's server wrappers.

See NOTICE for the pinned source and interface adaptations. Execution remains owned
by the existing session service, including its bounds, caches and exact identities.
"""

import json
from typing import Annotated, Any, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from .contracts import (
    ArtifactClassPage,
    DeviceSplitSelection,
    DexAnnotationDeclarationPage,
    DexDeclarationMetadataPage,
    DexDynamicReferencePage,
    DexGraphResult,
    DexIndexResult,
    DexInfoResult,
    DexInstructionPage,
    DexMemberPage,
    DexMethodBodyPage,
    DexMethodRelationshipPage,
    DexReferencePage,
    DexSourceResult,
    DexStringResult,
    JvmClassOutlineResult,
    JvmClassSourceResult,
    JvmOutlineSection,
)

AnalysisId = Annotated[str, Field(min_length=1, description="Handle returned by load_artifact")]
ClassName = Annotated[str, Field(description="Exact Dalvik descriptor or dotted class name")]
OptionalClass = Annotated[
    str | None, Field(description="Exact owner class, or omit for all owners")
]
MethodId = Annotated[
    str | None, Field(description="Full Lpkg/C;->name(args)return identity; preserves overloads")
]
MethodName = Annotated[
    str | None,
    Field(description="Exact declared name with class_name, instead of method_descriptor"),
]
Prototype = Annotated[
    str | None, Field(description="Exact (args)return prototype for an overloaded method_name")
]
Query = Annotated[str, Field(min_length=1, description="Nonempty literal substring")]
DexEntry = Annotated[str, Field(min_length=1, description="Exact dex_entry from this handle")]
StringIndex = Annotated[int, Field(ge=0, description="Zero-based index in that DEX string pool")]
JvmClassPath = Annotated[
    str, Field(min_length=1, description="Exact physical JVM class path from apk_list_classes")
]
CharacterOffset = Annotated[int, Field(ge=0, description="Zero-based Unicode code point offset")]
CharacterLimit = Annotated[int, Field(ge=1, description="Maximum Unicode code points this page")]
Offset = Annotated[int, Field(ge=0, description="Zero-based result row or source-line offset")]
PayloadAt = Annotated[
    int | None,
    Field(ge=0, description="Code-unit offset of a payload, call site, or method handle"),
]
Limit = Annotated[int, Field(ge=1, description="Maximum rows or source lines; server-capped")]
SourceOffset = Annotated[int, Field(ge=0, description="Offset in the selected page_unit")]
SourceLimit = Annotated[int, Field(ge=1, description="Maximum lines or Unicode code points")]
SourcePageUnit = Annotated[
    Literal["lines", "characters"],
    Field(description="Page by lines or losslessly by Unicode code points, even within a line"),
]
CaseSensitive = Annotated[bool, Field(description="Literal matching case; false ignores case")]
NumericLiteralFormat = Annotated[
    Literal["hex", "decimal"],
    Field(
        description="Base of decoded inline integer operands; does not change branch, payload "
        "or string rendering"
    ),
]
OperandTextFormat = Annotated[
    Literal["braced", "flat"],
    Field(
        description="Call and filled-array operand spelling; flat shows polymorphic table indices"
    ),
]
BodySearchScope = Annotated[
    Literal["instruction", "call_site"],
    Field(description="Search instruction text or decoded invoke-custom values"),
]
HierarchyView = Annotated[
    Literal["direct", "navigation"],
    Field(description="Existing hierarchy or add transitive supertypes and DEX enclosure"),
]
AnnotationType = Annotated[
    str | None, Field(description="Exact DEX annotation class descriptor or dotted class name")
]
AnnotationDeclarationKind = Annotated[
    Literal["all", "class", "field", "method", "parameter"],
    Field(description="Declaration scope for directly attached annotations"),
]
AnnotationVisibility = Annotated[
    Literal["all", "build", "runtime", "system"],
    Field(description="Encoded DEX annotation visibility"),
]
GraphFormat = Annotated[
    Literal["bounded", "paged", "dynamic"],
    Field(description="One bounded graph, pageable direct edges, or pageable dynamic sites"),
]
ReferenceFormat = Annotated[
    Literal["flat", "grouped"], Field(description="Flat use sites or bounded caller groups")
]
Cursor = Annotated[
    str | None,
    Field(
        min_length=1,
        max_length=1024,
        description="Grouped next_cursor for identical selectors; offset stays zero",
    ),
]
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

_NO_REFERENCE_HINTS = {
    "find_method_refs": "No static invoke site matched. Check the declaration and overload with "
    "apk_get_class_outline; reflection and runtime dispatch are not covered.",
    "find_field_refs": "No field access matched this identity and access filter. Check the "
    "declaration with apk_get_class_outline or try apk_search_references.",
    "find_string_refs": "No const-string instruction matched. Use apk_search_strings to check "
    "the pool; a pool value does not prove code uses it.",
    "find_type_refs": "No type operand matched. Use apk_list_classes for declarations or "
    "apk_find_type_references for other static type relations.",
    "search_refs": "No instruction reference matched these filters. Use apk_search_members "
    "to look for declarations.",
}


def register_focused_tools(registry, service):
    def run(analysis_id, operation, **query):
        result = service.query_dex_session(
            analysis_id, **{"threads": 8, "offset": 0, "limit": 200, **query}, operation=operation
        )
        if (
            result.get("code") == "ambiguous_method"
            and query.get("target_descriptor") is None
            and result.get("class_name")
            and result.get("method_name")
            and result.get("dex_entry")
        ):
            lookup = {
                "tool": "apk_search_members",
                "arguments": {
                    "analysis_id": analysis_id,
                    "class_name": result["class_name"],
                    "dex_entry": result["dex_entry"],
                    "kind": "method",
                    "query": result["method_name"],
                    "member_match": "exact_name",
                    "case_sensitive": True,
                },
            }
            enriched = {**result, "candidate_lookup": lookup}
            if len(json.dumps(enriched).encode()) < min(
                service.settings.max_output_bytes, 256 * 1024
            ):
                return enriched
        hint = _NO_REFERENCE_HINTS.get(operation)
        if operation == "find_type_refs" and query.get("type_relation") != "operand":
            hint = None
        if (
            hint
            and result.get("status") == "ok"
            and result.get("total") == 0
            and not result.get("scan_errors")
            and result.get("instruction_scan_complete", True)
        ):
            hinted = {**result, "hint": hint}
            budget = min(service.settings.max_output_bytes, 256 * 1024)
            if len(json.dumps(hinted).encode()) < budget:
                return hinted
        return result

    @registry.tool(annotations=READ_ONLY)
    def apk_get_dex_info(analysis_id: AnalysisId) -> DexInfoResult:
        """Read prepared DEX identity, source hashes and coverage for this handle."""
        return run(analysis_id, "info")

    @registry.tool(annotations=READ_ONLY)
    def apk_list_classes(
        analysis_id: AnalysisId,
        prefix: Annotated[
            str | None, Field(description="Literal dotted or Dalvik class prefix")
        ] = None,
        query: Annotated[
            str | None, Field(min_length=1, description="Literal class-name substring")
        ] = None,
        case_sensitive: CaseSensitive = False,
        offset: Offset = 0,
        limit: Limit = 200,
        class_scope: Annotated[
            Literal["auto", "dex", "jvm", "all"],
            Field(
                description="Auto keeps the DEX default; all inventories DEX and JVM with origins"
            ),
        ] = "auto",
        prefix_case_sensitive: Annotated[
            bool, Field(description="Case sensitivity of prefix, independent of query")
        ] = True,
    ) -> ArtifactClassPage:
        """List DEX or JVM class entries. All includes the original class origins.

        Prefixes are case-sensitive by default. Set prefix_case_sensitive=false for
        a case-insensitive prefix. The case_sensitive option controls only query.
        """
        prefix_options = {"prefix_case_sensitive": False} if not prefix_case_sensitive else {}
        if query is None:
            return run(
                analysis_id,
                "list_classes",
                prefix=prefix,
                offset=offset,
                limit=limit,
                class_scope=class_scope,
                **prefix_options,
            )
        return run(
            analysis_id,
            "search_classes",
            prefix=prefix,
            value=query,
            case_sensitive=case_sensitive,
            offset=offset,
            limit=limit,
            class_scope=class_scope,
            **prefix_options,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_class_source(
        analysis_id: AnalysisId,
        class_name: ClassName,
        offset: SourceOffset = 0,
        limit: SourceLimit = 200,
        include_member_references: Annotated[
            bool,
            Field(description="Include method/field token links with Unicode code-point spans"),
        ] = False,
        page_unit: SourcePageUnit = "lines",
        source_format: Annotated[
            Literal["auto", "baksmali"],
            Field(description="auto keeps ASC text; baksmali uses configured Smali/JDK"),
        ] = "auto",
        debug_info: Annotated[
            bool, Field(description="Include debug lines and locals with source_format=baksmali")
        ] = False,
    ) -> DexSourceResult:
        """Read ASC text or disassemble one exact DEX class with optional Baksmali."""
        if source_format == "baksmali":
            if include_member_references:
                return {
                    "status": "error",
                    "code": "invalid_query",
                    "message": "include_member_references requires ASC class text",
                }
            return run(
                analysis_id,
                "get_class_smali",
                class_name=class_name,
                offset=offset,
                limit=limit,
                page_unit=page_unit,
                debug_info=debug_info,
            )
        if debug_info:
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "debug_info requires source_format=baksmali",
            }
        return run(
            analysis_id,
            "get_class_source_metadata" if include_member_references else "get_class_source",
            class_name=class_name,
            offset=offset,
            limit=limit,
            page_unit=page_unit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_references(
        analysis_id: AnalysisId,
        value: Annotated[str, Field(min_length=1, description="Legacy CLI name/regex selector")],
        kind: Annotated[
            Literal["string", "type", "method", "field", "extends", "impl"],
            Field(description="Legacy CLI reference category"),
        ] = "string",
        class_name: OptionalClass = None,
        fuzzy_class: Annotated[bool, Field(description="Match literal owner substrings")] = False,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexReferencePage:
        """Search legacy CLI name/regex evidence; exact instruction tools are separate."""
        return run(
            analysis_id,
            "find_refs",
            value=value,
            kind=kind,
            class_name=class_name,
            fuzzy_class=fuzzy_class,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_dex_manifest(
        analysis_id: AnalysisId, offset: Offset = 0, limit: Limit = 200
    ) -> DexInfoResult:
        """Read the prepared DEX bundle manifest view; bare DEX reports not_applicable."""
        return run(analysis_id, "get_manifest", offset=offset, limit=limit)

    @registry.tool(annotations=READ_ONLY)
    def apk_list_methods(
        analysis_id: AnalysisId, class_name: ClassName, offset: Offset = 0, limit: Limit = 200
    ) -> DexMemberPage:
        """Page declared method identities; follow next_offset when a response is byte-limited."""
        return run(analysis_id, "list_methods", class_name=class_name, offset=offset, limit=limit)

    @registry.tool(annotations=READ_ONLY)
    def apk_get_method_source(
        analysis_id: AnalysisId,
        class_name: OptionalClass = None,
        method_name: MethodName = None,
        descriptor: Prototype = None,
        method_descriptor: MethodId = None,
        source_format: Annotated[
            Literal["auto", "smali", "java", "baksmali", "pseudocode"],
            Field(description="ASC auto/smali or pseudocode; baksmali via JDK; no DEX Java"),
        ] = "auto",
        debug_info: Annotated[
            bool, Field(description="Include debug locals/lines for explicit smali or baksmali")
        ] = False,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexSourceResult:
        """Read exact-method source; default Smali preserves identifier spaces and call sites.

        On ambiguous overloads, candidate_lookup selects pageable declaration identities.
        """
        return run(
            analysis_id,
            "get_method_source",
            class_name=class_name,
            method_name=method_name,
            target_descriptor=descriptor,
            method_descriptor=method_descriptor,
            source_format=source_format,
            debug_info=debug_info,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_method_references(
        analysis_id: AnalysisId,
        class_name: OptionalClass = None,
        method_name: Annotated[
            str | None,
            Field(description="Exact name with class_name, instead of method_descriptor"),
        ] = None,
        descriptor: Annotated[
            str | None,
            Field(description="Exact (args)return prototype; required for external targets"),
        ] = None,
        method_descriptor: MethodId = None,
        reference_format: ReferenceFormat = "flat",
        cursor: Cursor = None,
        offset: Offset = 0,
        limit: Limit = 200,
        *,
        reference_view: Annotated[
            Literal["operand", "declaration_candidates"],
            Field(description="Exact operands or also supplied ancestor declaration candidates"),
        ] = "operand",
    ) -> DexReferencePage:
        """Find exact invoke sites. For external targets use full ID or owner/name/prototype.

        With reference_view=declaration_candidates, supply one full method_descriptor
        declared in this DEX input. The same raw operand sites are kept, and public virtual
        method declarations can also match through supplied class or interface edges.
        Candidate rows do not assert linkage, access or runtime dispatch. Keep the same
        selector and view on subsequent flat or grouped pages.
        """
        if reference_view == "declaration_candidates" and (
            not method_descriptor or method_name is not None or descriptor is not None
        ):
            return {
                "status": "error",
                "code": "invalid_query",
                "message": "declaration_candidates requires one full method_descriptor",
            }
        return run(
            analysis_id,
            "find_method_refs",
            class_name=class_name,
            method_name=method_name,
            target_descriptor=descriptor,
            method_descriptor=method_descriptor,
            reference_format=reference_format,
            cursor=cursor,
            offset=offset,
            limit=limit,
            **({"reference_view": reference_view} if reference_view != "operand" else {}),
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_jvm_class_source(
        analysis_id: AnalysisId,
        path: JvmClassPath,
        offset: CharacterOffset = 0,
        limit: CharacterLimit = 32768,
    ) -> JvmClassSourceResult:
        """Decompile one physical JVM class with configured Vineflower; follow next_offset."""
        return service.query_artifact(
            analysis_id, operation="jvm_class_source", entry_path=path, offset=offset, limit=limit
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_jvm_class_outline(
        analysis_id: AnalysisId,
        path: JvmClassPath,
        section: Annotated[
            JvmOutlineSection | Literal["all", "hierarchy"],
            Field(description="Select declaration rows or follow a supplied JAR's hierarchy"),
        ] = "all",
        offset: Offset = 0,
        limit: Limit = 100,
    ) -> JvmClassOutlineResult:
        """Read original JVM declarations by physical class path; no Java backend required.

        Use section=hierarchy with a base .class in an explicitly loaded JAR, such as
        android.jar, to follow superclass and interface declarations within that JAR only.
        Missing types remain external; JDK classes and multi-release variants are not selected.
        Follow next_offset within the same section.
        """
        return service.query_artifact(
            analysis_id,
            operation="jvm_class_outline",
            entry_path=path,
            section=section,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_select_device_splits(
        analysis_id: AnalysisId,
        device_spec: Annotated[
            dict[str, Any], Field(description="Complete bundletool device-spec JSON object")
        ],
        modules: Annotated[
            list[str] | None,
            Field(min_length=1, description="Exact modules or [_ALL_]; omit for install-time"),
        ] = None,
    ) -> DeviceSplitSelection:
        """Select physical APK paths from bundletool targeting; no device or extraction."""
        return service.query_artifact(
            analysis_id, operation="device_splits", device_spec=device_spec, modules=modules
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_dynamic_references(
        analysis_id: AnalysisId,
        kind: Annotated[
            Literal["method", "field", "prototype", "type"],
            Field(description="Kind of the exact referenced DEX symbol"),
        ],
        descriptor: Annotated[str, Field(min_length=1, description="Exact Dalvik descriptor")],
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexDynamicReferencePage:
        """Find static DEX call-site and handle operands, separate from calls and accesses."""
        return run(
            analysis_id,
            "find_dynamic_refs",
            dynamic_reference_kind=kind,
            value=descriptor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_method_calls(
        analysis_id: AnalysisId,
        class_name: OptionalClass = None,
        method_name: MethodName = None,
        descriptor: Prototype = None,
        method_descriptor: MethodId = None,
        reference_format: ReferenceFormat = "flat",
        cursor: Cursor = None,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexReferencePage:
        """Read one exact caller's declared invoke operands, not runtime dispatch."""
        return run(
            analysis_id,
            "get_method_calls",
            class_name=class_name,
            method_name=method_name,
            target_descriptor=descriptor,
            method_descriptor=method_descriptor,
            reference_format=reference_format,
            cursor=cursor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_call_graph(
        analysis_id: AnalysisId,
        class_name: OptionalClass = None,
        method_name: MethodName = None,
        descriptor: Prototype = None,
        method_descriptor: MethodId = None,
        direction: Annotated[
            Literal["incoming", "outgoing", "both"], Field(description="Traversal direction")
        ] = "both",
        depth: Annotated[int, Field(ge=1, le=5, description="Maximum call-graph hops")] = 2,
        max_nodes: Annotated[
            int, Field(ge=1, le=500, description="Bounded-format node budget including root")
        ] = 200,
        max_edges: Annotated[
            int, Field(ge=1, le=1000, description="Bounded-format call-site budget")
        ] = 500,
        graph_format: GraphFormat = "bounded",
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexGraphResult:
        """Trace static calls and separately page dynamic sites. Continue with next_offset."""
        return run(
            analysis_id,
            "get_call_graph",
            class_name=class_name,
            method_name=method_name,
            target_descriptor=descriptor,
            method_descriptor=method_descriptor,
            direction=direction,
            depth=depth,
            max_nodes=max_nodes,
            max_edges=max_edges,
            graph_format=graph_format,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_field_references(
        analysis_id: AnalysisId,
        field_descriptor: Annotated[
            str | None, Field(description="Full Lpkg/C;->name:type identity")
        ] = None,
        field_access: Annotated[
            Literal["all", "read", "write"], Field(description="Field access filter")
        ] = "all",
        reference_format: ReferenceFormat = "flat",
        cursor: Cursor = None,
        offset: Offset = 0,
        limit: Limit = 200,
        *,
        class_name: Annotated[
            str | None, Field(description="Exact Dalvik or dotted field owner")
        ] = None,
        field_name: Annotated[str | None, Field(description="Exact field name")] = None,
        field_type: Annotated[
            str | None, Field(description="Exact Dalvik field type, e.g. I or Ljava/lang/String;")
        ] = None,
    ) -> DexReferencePage:
        """Find static field access sites by full identity or owner/name/type."""
        if field_descriptor is None:
            if class_name is None or field_name is None or field_type is None:
                raise ValueError(
                    "Provide field_descriptor or all of class_name, field_name, field_type"
                )
            from .service import _normalize_class_name

            field_descriptor = f"{_normalize_class_name(class_name)}->{field_name}:{field_type}"
        elif any(value is not None for value in (class_name, field_name, field_type)):
            raise ValueError(
                "field_descriptor cannot be combined with class_name, field_name, or field_type"
            )
        return run(
            analysis_id,
            "find_field_refs",
            field_descriptor=field_descriptor,
            field_access=field_access,
            reference_format=reference_format,
            cursor=cursor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_string_references(
        analysis_id: AnalysisId,
        value: Annotated[
            str | None, Field(min_length=1, description="Literal substring, or omit for exact ID")
        ] = None,
        case_sensitive: CaseSensitive = True,
        reference_format: ReferenceFormat = "flat",
        cursor: Cursor = None,
        offset: Offset = 0,
        limit: Limit = 200,
        dex_entry: Annotated[
            str | None, Field(min_length=1, description="Exact dex_entry; pair with string_index")
        ] = None,
        string_index: Annotated[
            int | None, Field(ge=0, description="Exact string pool index; pair with dex_entry")
        ] = None,
        include_string_values: Annotated[
            bool, Field(strict=True, description="Include raw strings; false returns sites only")
        ] = True,
    ) -> DexReferencePage:
        """Find const-string/jumbo sites by literal text or exact dex_entry and string_index."""
        return run(
            analysis_id,
            "find_string_refs",
            value=value,
            dex_entry=dex_entry,
            string_index=string_index,
            include_string_values=include_string_values,
            case_sensitive=case_sensitive,
            reference_format=reference_format,
            cursor=cursor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_search_references(
        analysis_id: AnalysisId,
        kind: Annotated[
            Literal["method", "field"], Field(description="Instruction member category")
        ],
        value: Annotated[
            str | None, Field(min_length=1, description="Literal member identity/name substring")
        ] = None,
        class_name: Annotated[
            str | None, Field(description="Exact owner or fuzzy literal owner substring")
        ] = None,
        fuzzy_class: Annotated[
            bool, Field(description="Use literal owner substring matching")
        ] = False,
        member_match: Annotated[
            Literal["descriptor", "name", "exact_name", "prototype"],
            Field(description="Match identity, name, exact name or method prototype"),
        ] = "descriptor",
        target_descriptor: Annotated[
            str | None, Field(description="Exact method prototype or field type")
        ] = None,
        case_sensitive: CaseSensitive = True,
        field_access: Annotated[
            Literal["all", "read", "write"], Field(description="Field access filter")
        ] = "all",
        reference_format: ReferenceFormat = "flat",
        cursor: Cursor = None,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexReferencePage:
        """Find partial/fuzzy member targets in one pass; supply value or class_name."""
        return run(
            analysis_id,
            "search_refs",
            kind=kind,
            value=value,
            class_name=class_name,
            fuzzy_class=fuzzy_class,
            member_match=member_match,
            target_descriptor=target_descriptor,
            case_sensitive=case_sensitive,
            field_access=field_access,
            reference_format=reference_format,
            cursor=cursor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_type_references(
        analysis_id: AnalysisId,
        type_descriptor: Annotated[
            str, Field(min_length=1, description="Exact DEX type; arrays retain dimensions")
        ],
        type_relation: Annotated[
            Literal["all", "instruction", "declaration", "annotation", "operand"],
            Field(
                description="instruction includes member/catch types; operand selects type operands"
            ),
        ] = "all",
        offset: Offset = 0,
        limit: Limit = 200,
        *,
        type_array_scope: Annotated[
            Literal["exact", "include_components"],
            Field(description="Match exact types or also arrays rooted in the selected class"),
        ] = "exact",
    ) -> DexReferencePage:
        """Find static type relations; non-operand scopes build/reuse a bounded index.

        With type_array_scope=include_components, pass a non-array class descriptor
        (Lpkg/C;) for indexed relations. Rows retain the original type descriptor,
        including any array dimensions, and its physical declaration or instruction.
        """
        if type_array_scope == "include_components":
            from .service import _EXACT_CLASS_TYPE

            if type_relation == "operand" or not _EXACT_CLASS_TYPE.fullmatch(type_descriptor):
                return {
                    "status": "error",
                    "code": "invalid_query",
                    "message": "include_components requires an indexed relation and a DEX class",
                }
        return run(
            analysis_id,
            "find_type_refs",
            type_descriptor=type_descriptor,
            type_relation=type_relation,
            offset=offset,
            limit=limit,
            **({"type_array_scope": type_array_scope} if type_array_scope != "exact" else {}),
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_type_instructions(
        analysis_id: AnalysisId,
        type_name: Annotated[
            str,
            Field(
                min_length=1,
                description="Dotted/Dalvik literal or Python regex over a raw Dalvik descriptor",
            ),
        ],
        type_match: Annotated[
            Literal["substring", "exact", "regex"],
            Field(
                description=(
                    "Literal modes are case-sensitive; regex searches raw Dalvik descriptors "
                    "without dotted-name normalization (4096 character maximum)"
                )
            ),
        ] = "substring",
        reference_format: ReferenceFormat = "flat",
        cursor: Cursor = None,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexReferencePage:
        """Find explicit instruction type operands without building a full index."""
        return run(
            analysis_id,
            "find_type_refs",
            type_descriptor=type_name,
            type_relation="operand",
            type_match=type_match,
            reference_format=reference_format,
            cursor=cursor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_build_xref_index(analysis_id: AnalysisId) -> DexIndexResult:
        """Build an optional bounded full static index for this handle's lifetime."""
        return run(analysis_id, "build_xref_index")

    @registry.tool(annotations=READ_ONLY)
    def apk_search_members(
        analysis_id: AnalysisId,
        kind: Annotated[Literal["method", "field"], Field(description="Declared member category")],
        query: Query,
        class_name: OptionalClass = None,
        member_match: Annotated[
            Literal["name", "exact_name", "descriptor"],
            Field(description="Name substring, exact declared name, or full identity substring"),
        ] = "name",
        case_sensitive: CaseSensitive = False,
        offset: Offset = 0,
        limit: Limit = 200,
        dex_entry: Annotated[
            str | None, Field(min_length=1, description="Prepared dex_entry for exact_name only")
        ] = None,
    ) -> DexMemberPage:
        """Page declaration matches without preprocessing instructions; follow next_offset.

        Exact names preserve all overloads and original DEX identities. To match a named
        method selector's case semantics, use case_sensitive=true. Pass dex_entry to restrict
        exact_name to the DEX entry identified by a named method selector.
        """
        return run(
            analysis_id,
            "search_members",
            kind=kind,
            value=query,
            class_name=class_name,
            member_match=member_match,
            case_sensitive=case_sensitive,
            offset=offset,
            limit=limit,
            **({"dex_entry": dex_entry} if dex_entry is not None else {}),
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_search_strings(
        analysis_id: AnalysisId,
        query: Query,
        case_sensitive: CaseSensitive = False,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexReferencePage:
        """Discover DEX pool values; use apk_read_dex_string when value_truncated is true."""
        return run(
            analysis_id,
            "search_strings",
            value=query,
            case_sensitive=case_sensitive,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_read_dex_string(
        analysis_id: AnalysisId,
        dex_entry: DexEntry,
        string_index: StringIndex,
        character_offset: CharacterOffset = 0,
        max_characters: CharacterLimit = 16_384,
    ) -> DexStringResult:
        """Read an exact DEX pool value; pass next_offset as character_offset to continue."""
        return run(
            analysis_id,
            "read_dex_string",
            dex_entry=dex_entry,
            string_index=string_index,
            character_offset=character_offset,
            max_characters=max_characters,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_class_outline(
        analysis_id: AnalysisId, class_name: ClassName, offset: Offset = 0, limit: Limit = 200
    ) -> DexMemberPage:
        """Page interfaces, typed fields and full method signatures; follow next_offset."""
        return run(
            analysis_id, "get_class_outline", class_name=class_name, offset=offset, limit=limit
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_class_hierarchy(
        analysis_id: AnalysisId,
        class_name: ClassName,
        offset: Offset = 0,
        limit: Limit = 200,
        hierarchy_view: HierarchyView = "direct",
        platform_analysis_id: Annotated[
            str | None,
            Field(min_length=1, description="Explicit base JAR handle for navigation only"),
        ] = None,
    ) -> DexMemberPage:
        """Page type hierarchy; navigation also includes DEX-declared enclosure.

        For navigation, optionally pass an open platform JAR handle (for example android.jar).
        Type declarations in the DEX take precedence. The selected JAR is the only lookup
        beyond that DEX; this does not use a runtime classpath or select a device configuration.
        Use the same handles and selectors for each next_offset.
        """
        return run(
            analysis_id,
            "get_class_hierarchy",
            class_name=class_name,
            offset=offset,
            limit=limit,
            hierarchy_view=hierarchy_view,
            **({"platform_analysis_id": platform_analysis_id} if platform_analysis_id else {}),
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_method_relationships(
        analysis_id: AnalysisId,
        method_descriptor: Annotated[
            str, Field(min_length=1, description="Full Lpkg/C;->name(args)return DEX identity")
        ],
        offset: Offset = 0,
        limit: Limit = 200,
        declaration_view: Annotated[
            Literal["relationships", "superclass", "interfaces", "class_interfaces"],
            Field(
                description="Overrides, superclass declaration, or interface declaration candidates"
            ),
        ] = "relationships",
    ) -> DexMethodRelationshipPage:
        """Page declared overrides and interface implementations without resolving dispatch.

        Use declaration_view=superclass to look up a raw method operand's exact prototype
        in the owner and its supplied superclass chain. It neither searches interfaces
        nor determines whether a call is allowed or where it will dispatch at runtime.
        Use declaration_view=interfaces for an interface owner. Pages retain exact
        declarations and unsupplied parent interfaces without choosing among declarations.
        Use declaration_view=class_interfaces for a class owner to list exact interface
        declarations along supplied class/interface edges; it does not rank class and interface
        declarations. Missing superclass and interface definitions are reported separately.
        Depth is the shortest number of declared hierarchy edges from the operand owner.
        """
        return run(
            analysis_id,
            "get_method_relationships",
            method_descriptor=method_descriptor,
            offset=offset,
            limit=limit,
            **(
                {"declaration_view": declaration_view}
                if declaration_view != "relationships"
                else {}
            ),
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_declaration_metadata(
        analysis_id: AnalysisId,
        class_name: ClassName,
        method_descriptor: MethodId = None,
        field_descriptor: Annotated[
            str | None, Field(description="Full Lpkg/C;->name:type field identity")
        ] = None,
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexDeclarationMetadataPage:
        """Page original DEX annotations and encoded static values; no inferred defaults."""
        return run(
            analysis_id,
            "get_declaration_metadata",
            class_name=class_name,
            method_descriptor=method_descriptor,
            field_descriptor=field_descriptor,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_find_annotation_declarations(
        analysis_id: AnalysisId,
        annotation_type: Annotated[
            str, Field(description="Exact DEX annotation class descriptor or dotted class name")
        ],
        declaration_kind: AnnotationDeclarationKind = "all",
        visibility: AnnotationVisibility = "all",
        offset: Offset = 0,
        limit: Limit = 200,
    ) -> DexAnnotationDeclarationPage:
        """Find direct DEX annotation declarations, not nested or inherited annotations."""
        return run(
            analysis_id,
            "find_annotation_declarations",
            annotation_type=annotation_type,
            declaration_kind=declaration_kind,
            visibility=visibility,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_string_constants(
        analysis_id: AnalysisId, class_name: ClassName, offset: Offset = 0, limit: Limit = 200
    ) -> DexReferencePage:
        """Read this class's literal const-string/jumbo instruction sites."""
        return run(
            analysis_id, "get_string_constants", class_name=class_name, offset=offset, limit=limit
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_search_method_bodies(
        analysis_id: AnalysisId,
        query: Query,
        class_name: OptionalClass = None,
        case_sensitive: CaseSensitive = False,
        numeric_literal_format: NumericLiteralFormat = "hex",
        operand_text_format: OperandTextFormat = "braced",
        offset: Offset = 0,
        limit: Limit = 200,
        body_search_scope: BodySearchScope = "instruction",
    ) -> DexMethodBodyPage:
        """Search rendered instructions or decoded static call-site values."""
        return run(
            analysis_id,
            "search_method_bodies",
            value=query,
            class_name=class_name,
            case_sensitive=case_sensitive,
            numeric_literal_format=numeric_literal_format,
            operand_text_format=operand_text_format,
            body_search_scope=body_search_scope,
            offset=offset,
            limit=limit,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_disassemble_method(
        analysis_id: AnalysisId,
        class_name: OptionalClass = None,
        method_name: MethodName = None,
        descriptor: Prototype = None,
        method_descriptor: MethodId = None,
        numeric_literal_format: NumericLiteralFormat = "hex",
        operand_text_format: OperandTextFormat = "braced",
        offset: Offset = 0,
        limit: Limit = 200,
        payload_at: PayloadAt = None,
    ) -> DexInstructionPage:
        """Page exact instructions or the array, switch or call-site values at one offset."""
        return run(
            analysis_id,
            "disassemble_method",
            class_name=class_name,
            method_name=method_name,
            target_descriptor=descriptor,
            method_descriptor=method_descriptor,
            numeric_literal_format=numeric_literal_format,
            operand_text_format=operand_text_format,
            offset=offset,
            limit=limit,
            payload_at=payload_at,
        )

    @registry.tool(annotations=READ_ONLY)
    def apk_get_class_source_metadata(
        analysis_id: AnalysisId,
        class_name: ClassName,
        offset: SourceOffset = 0,
        limit: SourceLimit = 200,
        page_unit: SourcePageUnit = "lines",
        link_index: Annotated[
            int | None, Field(ge=0, description="Exact link_index from a character source page")
        ] = None,
        link_field: Annotated[
            Literal["declaring_class", "name", "descriptor"] | None,
            Field(description="Read this link field by code point; defaults to name"),
        ] = None,
    ) -> DexSourceResult:
        """Page source and token links; use link_index and link_field to read a large field."""
        return run(
            analysis_id,
            "get_class_source_metadata",
            class_name=class_name,
            offset=offset,
            limit=limit,
            page_unit=page_unit,
            link_index=link_index,
            link_field=link_field,
        )

mod archive;
mod archive_diff;
mod artifact;
mod bundle;
mod cursor;
mod dex;
mod dex_symbols;
mod diff;
mod graph;
mod instructions;
mod jvm;
mod jvm_source;
mod kotlin;
mod manifest;
mod references;
mod resources;
mod runtime;
mod search;
mod signing;
mod storage;
mod text_search;
mod unified;
mod xml;
use anyhow::{Context, Result};
use artifact::Artifact;
use rmcp::schemars;
use rmcp::{
    ServerHandler, ServiceExt,
    handler::server::{router::tool::ToolRouter, wrapper::Parameters},
    model::CallToolResult,
    tool, tool_handler, tool_router,
};
use serde::Deserialize;
use serde_json::{Value, json};
use std::{
    collections::HashMap,
    sync::{
        Arc, Mutex,
        atomic::{AtomicU64, Ordering},
    },
};

#[derive(Deserialize, rmcp::schemars::JsonSchema)]
struct Open {
    path: String,
}
#[derive(Deserialize, rmcp::schemars::JsonSchema)]
struct Handle {
    analysis_id: String,
}
#[derive(Deserialize, rmcp::schemars::JsonSchema)]
struct List {
    analysis_id: String,
    prefix: Option<String>,
    cursor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Classes {
    #[serde(flatten)]
    page: List,
    query: Option<String>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Entries {
    #[serde(flatten)]
    page: List,
    kind: Option<String>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Manifest {
    analysis_id: String,
    include_xml: Option<bool>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct MemberScope {
    analysis_id: String,
    class_name: String,
    fuzzy_class: Option<bool>,
    exact_name: Option<bool>,
    cursor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct MethodUses {
    #[serde(flatten)]
    scope: MemberScope,
    method_name: Option<String>,
    descriptor: Option<String>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct FieldUses {
    #[serde(flatten)]
    scope: MemberScope,
    field_name: Option<String>,
    field_type: Option<String>,
}
#[derive(Deserialize, rmcp::schemars::JsonSchema)]
struct Class {
    analysis_id: String,
    class_name: String,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct MethodList {
    analysis_id: String,
    class_name: String,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Search {
    analysis_id: String,
    query: String,
    kind: Option<String>,
    cursor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct TextQuery {
    analysis_id: String,
    query: String,
    cursor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct TextUse {
    analysis_id: String,
    value: String,
    cursor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct ResourceQuery {
    analysis_id: String,
    path: String,
    byte_offset: Option<u64>,
    max_bytes: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct JvmClass {
    analysis_id: String,
    path: String,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Compare {
    left_analysis_id: String,
    right_analysis_id: String,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct ResourceId {
    analysis_id: String,
    id: u32,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Reference {
    analysis_id: String,
    kind: String,
    descriptor: String,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct TypeUse {
    analysis_id: String,
    type_name: String,
    cursor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Instructions {
    analysis_id: String,
    method_descriptor: Option<String>,
    class_name: Option<String>,
    method_name: Option<String>,
    descriptor: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Module {
    analysis_id: String,
    module: Option<String>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct Graph {
    #[serde(flatten)]
    selector: Instructions,
    direction: Option<String>,
    depth: Option<usize>,
}
#[derive(Deserialize, schemars::JsonSchema)]
struct XmlEntry {
    analysis_id: String,
    path: String,
    offset: Option<usize>,
    limit: Option<usize>,
}
#[derive(Deserialize, rmcp::schemars::JsonSchema)]
struct Source {
    analysis_id: String,
    class_name: String,
    method_descriptor: Option<String>,
    /// Include metadata-confirmed nested classes as package-private Java companions.
    include_nested: Option<bool>,
    /// Use the verified outermost host as the Java source unit for a nested class.
    include_enclosing: Option<bool>,
    /// Rebuild Java member classes inside the verified outermost host.
    nested_classes: Option<bool>,
    /// Request anonymous object expressions, retaining companions when needed.
    inline_anonymous: Option<bool>,
    /// Java-like output by default. Kotlin is opt-in and rejects unsupported forms.
    source_language: Option<String>,
    offset: Option<usize>,
    limit: Option<usize>,
}

#[derive(Clone)]
struct Server {
    handles: Arc<Mutex<HashMap<String, Arc<Mutex<Artifact>>>>>,
    tool_router: ToolRouter<Self>,
}
fn reply(result: Result<Value>) -> CallToolResult {
    match result {
        Ok(v) => CallToolResult::structured(v),
        Err(e) => CallToolResult::structured_error(json!({"error":e.to_string()})),
    }
}
impl Server {
    fn new() -> Self {
        Self {
            handles: Default::default(),
            tool_router: Self::tool_router(),
        }
    }
    fn with<T>(&self, id: &str, f: impl FnOnce(&mut Artifact) -> Result<T>) -> Result<T> {
        let handle = self
            .handles
            .lock()
            .unwrap()
            .get(id)
            .cloned()
            .context("unknown analysis_id")?;
        let mut artifact = handle
            .lock()
            .map_err(|_| anyhow::anyhow!("unusable handle"))?;
        f(&mut artifact)
    }
}
impl Instructions {
    fn resolve(&self, a: &mut Artifact) -> Result<String> {
        a.select_method(
            self.method_descriptor.as_deref(),
            self.class_name.as_deref(),
            self.method_name.as_deref(),
            self.descriptor.as_deref(),
        )
    }
}
#[tool_router]
impl Server {
    #[tool(
        description = "Snapshot a local APK, ZIP, JAR, AAR or raw DEX. Direct DEX and physical JVM classes use distinct symbol spaces."
    )]
    fn load_artifact(&self, Parameters(q): Parameters<Open>) -> CallToolResult {
        static NEXT: AtomicU64 = AtomicU64::new(1);
        reply(Artifact::open(q.path.as_ref()).map(|a|{
            let id=NEXT.fetch_add(1,Ordering::Relaxed).to_string();
            let v=json!({"analysis_id":id,"sha256":a.digest,"size":a.size,"dex_entries":a.entries.iter().map(|e|&e.0).collect::<Vec<_>>()});
            self.handles.lock().unwrap().insert(id,Arc::new(Mutex::new(a)));
            v
        }))
    }
    #[tool(
        description = "List DEX class descriptors by literal descriptor prefix. Continue with next_cursor as cursor or next_offset as offset."
    )]
    fn apk_list_classes(&self, Parameters(request): Parameters<Classes>) -> CallToolResult {
        let q = request.page;
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                (
                    "apk_list_classes",
                    &q.analysis_id,
                    &q.prefix,
                    &request.query,
                ),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| {
                    a.list(
                        q.prefix.as_deref().unwrap_or(""),
                        request.query.as_deref(),
                        offset,
                        q.limit.unwrap_or(200),
                    )
                },
            )
        }))
    }
    #[tool(
        description = "Read superclass, interfaces and exact method descriptors for a DEX class."
    )]
    fn apk_get_class_outline(&self, Parameters(q): Parameters<Class>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.inspect(&dex::class_descriptor(&q.class_name)?, None, None)
        }))
    }
    #[tool(
        description = "Render a DEX class or exact method_descriptor as Java-like pseudocode. Whole classes also support inline_anonymous or strict source_language=kotlin. Offsets count Unicode code points."
    )]
    fn apk_get_class_source(&self, Parameters(q): Parameters<Source>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.inspect_source(
                &dex::class_descriptor(&q.class_name)?,
                q.method_descriptor.as_deref(),
                Some((q.offset.unwrap_or(0), q.limit.unwrap_or(16384))),
                dex::SourceMode::select(
                    q.source_language.as_deref(),
                    q.include_nested.unwrap_or(false),
                    q.inline_anonymous.unwrap_or(false),
                    q.include_enclosing.unwrap_or(false),
                    q.nested_classes.unwrap_or(false),
                )?,
            )
        }))
    }
    #[tool(description = "Summarize the open artifact and its direct archive contents.")]
    fn apk_get_summary(&self, Parameters(q): Parameters<Handle>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| Ok(a.summary())))
    }
    #[tool(
        description = "Page entries by literal path prefix. Use a returned path for resource reads."
    )]
    fn apk_list_entries(&self, Parameters(q): Parameters<Entries>) -> CallToolResult {
        self.inventory(q.page, false, q.kind.as_deref())
    }
    #[tool(description = "Page packaged native libraries by literal path prefix.")]
    fn apk_list_native_libraries(&self, Parameters(q): Parameters<List>) -> CallToolResult {
        self.inventory(q, true, None)
    }
    fn inventory(&self, q: List, native: bool, kind: Option<&str>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("inventory", &q.analysis_id, &q.prefix, native, kind),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| {
                    a.inventory(
                        q.prefix.as_deref().unwrap_or(""),
                        offset,
                        q.limit.unwrap_or(200),
                        native,
                        kind,
                    )
                },
            )
        }))
    }
    #[tool(
        description = "Read base64 bytes of an exact physical member. Resume with next_byte_offset."
    )]
    fn apk_get_resource_content(&self, Parameters(q): Parameters<ResourceQuery>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.resource_page(
                &q.path,
                q.byte_offset.unwrap_or(0),
                q.max_bytes.unwrap_or(65536),
            )
        }))
    }
    #[tool(description = "Page exact declared methods of a class descriptor.")]
    fn apk_list_methods(&self, Parameters(q): Parameters<MethodList>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.methods(
                &dex::class_descriptor(&q.class_name)?,
                q.offset.unwrap_or(0),
                q.limit.unwrap_or(200),
            )
        }))
    }
    #[tool(
        description = "Follow supplied superclass and interface declarations from a DEX class descriptor."
    )]
    fn apk_get_class_hierarchy(&self, Parameters(q): Parameters<Class>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.hierarchy(&dex::class_descriptor(&q.class_name)?)
        }))
    }
    #[tool(
        description = "Compare full direct DEX class descriptor sets. Reports additions and removals only, not method changes."
    )]
    fn apk_diff(&self, Parameters(q): Parameters<Compare>) -> CallToolResult {
        reply((|| {
            // Drop each handle lock before accessing another, including self-comparisons.
            let snapshot =
                |id: &str| self.with(id, |a| Ok((a.digest.clone(), a.directory()?.clone())));
            let (left_hash, left) = snapshot(&q.left_analysis_id)?;
            let (right_hash, right) = snapshot(&q.right_analysis_id)?;
            let mut page =
                diff::classes(&left, &right, q.offset.unwrap_or(0), q.limit.unwrap_or(200))?;
            page["left_sha256"] = json!(left_hash);
            page["right_sha256"] = json!(right_hash);
            Ok(page)
        })())
    }
    #[tool(
        description = "Find declared members by case-sensitive literal name substring. Kind: all, method or field."
    )]
    fn apk_search_members(&self, Parameters(q): Parameters<Search>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("apk_search_members", &q.analysis_id, &q.query, &q.kind),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| {
                    a.search_members(
                        &q.query,
                        q.kind.as_deref().unwrap_or("all"),
                        offset,
                        q.limit.unwrap_or(200),
                    )
                },
            )
        }))
    }
    #[tool(description = "Read static declarations from the binary AndroidManifest.xml of an APK.")]
    fn apk_get_manifest(&self, Parameters(q): Parameters<Manifest>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            let mut result = a.manifest()?;
            if q.include_xml.unwrap_or(false) {
                result["xml"] = Value::String(xml::document(&a.resource_xml(
                    "AndroidManifest.xml",
                    0,
                    usize::MAX,
                )?)?);
            }
            Ok(result)
        }))
    }
    #[tool(
        description = "Find static method operands by owner, optional method name and prototype. Fuzzy matching uses literal fragments."
    )]
    fn apk_find_method_references(&self, Parameters(q): Parameters<MethodUses>) -> CallToolResult {
        reply(self.with(&q.scope.analysis_id, |a| {
            cursor::page(
                (
                    "apk_find_method_references",
                    &q.scope.analysis_id,
                    &q.scope.class_name,
                    q.scope.fuzzy_class,
                    q.scope.exact_name,
                    &q.method_name,
                    &q.descriptor,
                ),
                q.scope.offset,
                q.scope.cursor.as_deref(),
                Some("Check owner, method name and prototype; only static operands are matched."),
                |offset| {
                    a.member_uses(
                        &q.scope,
                        offset,
                        true,
                        q.method_name.as_deref(),
                        q.descriptor.as_deref(),
                    )
                },
            )
        }))
    }
    #[tool(
        description = "Find static field operands by owner, optional field name and field type. Fuzzy matching uses literal fragments."
    )]
    fn apk_find_field_references(&self, Parameters(q): Parameters<FieldUses>) -> CallToolResult {
        reply(self.with(&q.scope.analysis_id, |a| {
            cursor::page(
                (
                    "apk_find_field_references",
                    &q.scope.analysis_id,
                    &q.scope.class_name,
                    q.scope.fuzzy_class,
                    q.scope.exact_name,
                    &q.field_name,
                    &q.field_type,
                ),
                q.scope.offset,
                q.scope.cursor.as_deref(),
                Some("Check owner, field name and field type; only static operands are matched."),
                |offset| {
                    a.member_uses(
                        &q.scope,
                        offset,
                        false,
                        q.field_name.as_deref(),
                        q.field_type.as_deref(),
                    )
                },
            )
        }))
    }
    #[tool(
        description = "Look up a nonempty literal fragment in decoded DEX string pools, ignoring case."
    )]
    fn apk_search_strings(&self, Parameters(q): Parameters<TextQuery>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("apk_search_strings", &q.analysis_id, &q.query),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| a.text_page(text_search::Query::Pool(&q.query), Some(offset), q.limit),
            )
        }))
    }
    #[tool(
        description = "Locate const-string instructions containing the supplied case-sensitive literal. One row per load."
    )]
    fn apk_find_string_references(&self, Parameters(q): Parameters<TextUse>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("apk_find_string_references", &q.analysis_id, &q.value),
                q.offset,
                q.cursor.as_deref(),
                Some("Check literal case; only const-string loads are matched."),
                |offset| a.text_page(text_search::Query::Usage(&q.value), Some(offset), q.limit),
            )
        }))
    }
    #[tool(
        description = "Page the string constants loaded by a selected DEX class descriptor in bytecode order."
    )]
    fn apk_get_string_constants(&self, Parameters(q): Parameters<MethodList>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.text_page(
                text_search::Query::Class(&dex::class_descriptor(&q.class_name)?),
                q.offset,
                q.limit,
            )
        }))
    }
    #[tool(
        description = "Search opcode and rendered register, constant and descriptor text. Case-insensitive literal, one row per instruction."
    )]
    fn apk_search_method_bodies(&self, Parameters(q): Parameters<TextQuery>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("apk_search_method_bodies", &q.analysis_id, &q.query),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| a.text_page(text_search::Query::Body(&q.query), Some(offset), q.limit),
            )
        }))
    }
    #[tool(
        description = "Read exact physical JVM class declarations from a JAR or a nested classes.jar!/path.class in an AAR."
    )]
    fn apk_get_jvm_class_outline(&self, Parameters(q): Parameters<JvmClass>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| a.jvm_outline(&q.path)))
    }
    #[tool(
        description = "Direct parents and children. Use class_name and optionally a physical JVM path for duplicate classes."
    )]
    fn get_class_hierarchy(
        &self,
        Parameters(q): Parameters<unified::Query<Class>>,
    ) -> CallToolResult {
        reply(self.with(&q.target.analysis_id, |a| {
            let class = dex::class_descriptor(&q.target.class_name)?;
            anyhow::ensure!(
                q.resolution_mode.as_deref().unwrap_or("exact") == "exact",
                "resolution_mode candidates requires get_call_graph"
            );
            if q.jvm(a)? {
                a.jvm_relations()?
                    .view(q.jvm_release)?
                    .hierarchy(&class, q.path.as_deref())
            } else {
                a.hierarchy(&class)
            }
        }))
    }
    #[tool(
        description = "Static call sites by method_descriptor Lowner;->name(args)return. Direction: callers, callees or both. Use jvm_release for a version overlay; resolution_mode candidates adds possible implementations, never runtime observations."
    )]
    fn get_call_graph(&self, Parameters(q): Parameters<unified::Query<Graph>>) -> CallToolResult {
        reply(self.with(&q.target.selector.analysis_id, |a| q.graph(a)))
    }
    #[tool(
        description = "Find instruction references by kind (method, field, type) and exact descriptor. JVM type matches the owner of member operands."
    )]
    fn find_references(
        &self,
        Parameters(q): Parameters<unified::Query<Reference>>,
    ) -> CallToolResult {
        reply(self.with(&q.target.analysis_id, |a| q.references(a)))
    }
    #[tool(
        description = "Search classes and members (kind: class, method, field, all). Defaults to case-insensitive contains. Use match_mode exact, prefix or contains and case_sensitive to override."
    )]
    fn search_symbols(
        &self,
        Parameters(q): Parameters<unified::Query<unified::Symbols>>,
    ) -> CallToolResult {
        reply(self.with(&q.target.page.analysis_id, |a| q.search(a)))
    }
    #[tool(
        description = "Stream Java source as text. Select class_name for DEX or path for JVM, or walk by class_offset. DEX layout=project relocates unnamed types for joint compilation. Defaults to physical. No files written on the server."
    )]
    fn export_sources(&self, Parameters(q): Parameters<unified::SourcePage>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| q.render(a)))
    }
    #[tool(
        description = "Search a literal within one rendered DEX class or physical JVM path. Offsets count matching lines."
    )]
    fn search_source(&self, Parameters(q): Parameters<unified::SourceSearch>) -> CallToolResult {
        reply(self.with(&q.source.analysis_id, |a| q.search(a)))
    }
    #[tool(
        description = "Inspect rendering outcome, backend, source digest and fallback markers for a class. Does not invoke a compiler."
    )]
    fn get_decompilation_diagnostics(
        &self,
        Parameters(q): Parameters<unified::SourcePage>,
    ) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| q.diagnostics(a)))
    }
    #[tool(
        description = "List APK resource symbols and configuration variants by literal name or type/name prefix."
    )]
    fn apk_list_resources(&self, Parameters(q): Parameters<List>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("apk_list_resources", &q.analysis_id, &q.prefix),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| {
                    a.resources(
                        q.prefix.as_deref().unwrap_or(""),
                        offset,
                        q.limit.unwrap_or(200),
                    )
                },
            )
        }))
    }
    #[tool(
        description = "Compare archive file paths, content and compression with complete CRC validation."
    )]
    fn apk_diff_entries(&self, Parameters(q): Parameters<Compare>) -> CallToolResult {
        let left = &q.left_analysis_id;
        let right = &q.right_analysis_id;
        let (offset, limit) = (q.offset.unwrap_or(0), q.limit.unwrap_or(200));
        let compare =
            |a: &mut Artifact, b: &mut Artifact| archive_diff::compare(a, b, offset, limit);
        // Always lock handles in the same order, including opposite-direction comparisons.
        reply(match left.cmp(right) {
            std::cmp::Ordering::Equal => {
                self.with(left, |a| archive_diff::compare_self(a, offset, limit))
            }
            std::cmp::Ordering::Less => self.with(left, |a| self.with(right, |b| compare(a, b))),
            std::cmp::Ordering::Greater => self.with(right, |b| self.with(left, |a| compare(a, b))),
        })
    }
    #[tool(
        description = "List physical JVM class paths from JAR or first-level nested JARs, with optional class prefix."
    )]
    fn apk_list_jvm_classes(&self, Parameters(q): Parameters<List>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            cursor::page(
                ("apk_list_jvm_classes", &q.analysis_id, &q.prefix),
                q.offset,
                q.cursor.as_deref(),
                None,
                |offset| {
                    a.jvm_classes(
                        q.prefix.as_deref().unwrap_or(""),
                        offset,
                        q.limit.unwrap_or(200),
                    )
                },
            )
        }))
    }
    #[tool(
        description = "Read configuration-specific static resource values using numeric id from apk_list_resources."
    )]
    fn apk_get_resource_values(&self, Parameters(q): Parameters<ResourceId>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.resource_values(q.id, q.offset.unwrap_or(0), q.limit.unwrap_or(200))
        }))
    }
    #[tool(description = "Report native server version and active handle count in this session.")]
    fn server_status(&self) -> CallToolResult {
        reply(Ok(
            json!({"version":env!("CARGO_PKG_VERSION"),"open_count":self.handles.lock().unwrap().len(),"backend":"native","private_bytes":storage::used()}),
        ))
    }
    #[tool(
        description = "Find static type operands by type_name (dotted, slash or DEX descriptor)."
    )]
    fn apk_find_type_instructions(&self, Parameters(q): Parameters<TypeUse>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            let name = q.type_name.as_str();
            let descriptor =
                if name.starts_with('[') || (name.len() == 1 && "ZBSCIJFD".contains(name)) {
                    name.to_owned()
                } else {
                    dex::class_descriptor(name)?
                };
            cursor::page(
                ("type", &q.analysis_id, &descriptor),
                q.offset,
                q.cursor.as_deref(),
                Some("Check type spelling; only explicit DEX type operands are matched."),
                |offset| a.references("type", &descriptor, offset, q.limit.unwrap_or(200)),
            )
        }))
    }
    #[tool(
        description = "Page static DEX instruction operands by exact descriptor. Kind: method, field or type. Does not resolve runtime dispatch."
    )]
    fn apk_find_references(&self, Parameters(q): Parameters<Reference>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.references(
                &q.kind,
                &q.descriptor,
                q.offset.unwrap_or(0),
                q.limit.unwrap_or(200),
            )
        }))
    }
    #[tool(
        description = "Read compiled Android XML events at an exact archive path. Offsets count events."
    )]
    fn apk_get_resource_xml(&self, Parameters(q): Parameters<XmlEntry>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.resource_xml(&q.path, q.offset.unwrap_or(0), q.limit.unwrap_or(200))
        }))
    }
    #[tool(
        description = "Inventory signing metadata and block framing only. Does not verify signatures or signer identity."
    )]
    fn apk_get_signing_info(&self, Parameters(q): Parameters<Handle>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| a.signing_info()))
    }
    #[tool(
        description = "Read DEX instructions by full method_descriptor or class_name and method_name. Supply descriptor to select an overload."
    )]
    fn apk_disassemble_method(&self, Parameters(q): Parameters<Instructions>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            let target = q.resolve(a)?;
            a.instructions(&target, q.offset.unwrap_or(0), q.limit.unwrap_or(200))
        }))
    }
    #[tool(
        description = "Read a single AAB module protobuf manifest (default base), with the module inventory."
    )]
    fn apk_get_bundle_manifest(&self, Parameters(q): Parameters<Module>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.bundle_manifest(q.module.as_deref().unwrap_or("base"))
        }))
    }
    #[tool(
        description = "Static call graph. Use method_descriptor (default callees) or class_name and method_name (default both). Optional descriptor selects an overload. Direction: callers, callees or both."
    )]
    fn apk_get_call_graph(&self, Parameters(q): Parameters<Graph>) -> CallToolResult {
        let query = unified::Query::dex(q);
        reply(self.with(&query.target.selector.analysis_id, |a| query.graph(a)))
    }
    #[tool(
        description = "Render one physical JVM class path as Java with Vineflower or CFR. Offsets count Unicode code points."
    )]
    fn apk_get_jvm_class_source(&self, Parameters(q): Parameters<XmlEntry>) -> CallToolResult {
        reply(self.with(&q.analysis_id, |a| {
            a.jvm_source(&q.path, q.offset.unwrap_or(0), q.limit.unwrap_or(16384))
        }))
    }
    #[tool(description = "Release the immutable snapshot.")]
    fn close_artifact(&self, Parameters(q): Parameters<Handle>) -> CallToolResult {
        let closed = self
            .handles
            .lock()
            .unwrap()
            .remove(&q.analysis_id)
            .is_some();
        reply(Ok(json!({"closed":closed})))
    }
}
#[tool_handler(router = self.tool_router)]
impl ServerHandler for Server {
    async fn read_resource(
        &self,
        q: rmcp::model::ReadResourceRequestParams,
        _: rmcp::service::RequestContext<rmcp::RoleServer>,
    ) -> Result<rmcp::model::ReadResourceResponse, rmcp::ErrorData> {
        discovery::read(self, &q.uri)
    }
}
mod discovery;

#[tokio::main(flavor = "current_thread")]
async fn main() -> Result<()> {
    let mut args = std::env::args().skip(1);
    if let Some(path) = args.next() {
        if path == "--http" {
            return runtime::serve(Some(args.next().unwrap_or_else(|| "8000".into()).parse()?))
                .await;
        }
        runtime::limit_worker()?;
        if path == "--worker" {
            Server::new()
                .serve(rmcp::transport::stdio())
                .await?
                .waiting()
                .await?;
            return Ok(());
        }
        let mut a = Artifact::open(path.as_ref())?;
        let result = if let Some(class) = args.next() {
            a.inspect(&class, args.next().as_deref(), Some((0, usize::MAX)))?
        } else {
            a.list("", None, 0, 200)?
        };
        println!("{result}");
    } else {
        runtime::serve(None).await?;
    }
    Ok(())
}

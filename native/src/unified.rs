use super::{Artifact, Graph, Reference, Search, cursor, dex};
use crate::search::{MatchMode, Matcher};
use anyhow::{Context, Result, bail, ensure};
use rmcp::schemars;
use serde::Deserialize;
use serde_json::{Value, json};

#[derive(Deserialize, schemars::JsonSchema)]
pub struct Query<T> {
    #[serde(flatten)]
    pub target: T,
    domain: Option<String>,
    pub path: Option<String>,
    pub jvm_release: Option<u32>,
    pub resolution_mode: Option<String>,
}

fn is_jvm(a: &Artifact, domain: Option<&str>, path: Option<&str>) -> Result<bool> {
    match domain {
        Some("dex") => {
            ensure!(path.is_none(), "path selects JVM classes only");
            Ok(false)
        }
        Some("jvm") => Ok(true),
        None => Ok(path.is_some() || a.entries.is_empty()),
        _ => bail!("domain must be dex or jvm"),
    }
}

impl<T> Query<T> {
    pub fn dex(target: T) -> Self {
        Self {
            target,
            domain: Some("dex".into()),
            path: None,
            jvm_release: None,
            resolution_mode: None,
        }
    }
    pub fn jvm(&self, a: &Artifact) -> Result<bool> {
        let jvm = is_jvm(a, self.domain.as_deref(), self.path.as_deref())?;
        ensure!(
            jvm || self.jvm_release.is_none(),
            "jvm_release requires JVM input"
        );
        ensure!(
            jvm || self.resolution_mode.as_deref().unwrap_or("exact") == "exact",
            "resolution_mode candidates requires JVM input"
        );
        Ok(jvm)
    }
}

impl Query<Graph> {
    pub fn graph(&self, a: &mut Artifact) -> Result<Value> {
        let q = &self.target;
        let s = &q.selector;
        let jvm = self.jvm(a)?;
        let target = if jvm {
            dex::exact_method(
                s.method_descriptor
                    .as_deref()
                    .context("JVM requires method_descriptor")?,
                s.class_name.as_deref(),
                s.method_name.as_deref(),
                s.descriptor.as_deref(),
            )?
        } else {
            s.resolve(a)?
        };
        let depth = q.depth.unwrap_or(1);
        let offset = s.offset.unwrap_or(0);
        let limit = s.limit.unwrap_or(200);
        let mut graph = |direction: &str| {
            if jvm {
                a.jvm_relations()?.view(self.jvm_release)?.calls(
                    &target,
                    self.path.as_deref(),
                    direction,
                    depth,
                    offset,
                    limit,
                    self.resolution_mode.as_deref().unwrap_or("exact"),
                )
            } else {
                a.call_graph(&target, direction, depth, offset, limit)
            }
        };
        match q
            .direction
            .as_deref()
            .unwrap_or(if s.method_descriptor.is_some() {
                "callees"
            } else {
                "both"
            }) {
            "both" => Ok(
                json!({"method_descriptor":target,"direction":"both","callers":graph("callers")?,"callees":graph("callees")?}),
            ),
            d => graph(d),
        }
    }
}

impl Query<Reference> {
    pub fn references(&self, a: &mut Artifact) -> Result<Value> {
        ensure!(
            self.resolution_mode.as_deref().unwrap_or("exact") == "exact",
            "resolution_mode candidates requires get_call_graph"
        );
        ensure!(
            self.path.is_none(),
            "references span all physical entries; omit path"
        );
        let q = &self.target;
        let (o, n) = (q.offset.unwrap_or(0), q.limit.unwrap_or(200));
        if self.jvm(a)? {
            a.jvm_relations()?
                .view(self.jvm_release)?
                .references(&q.kind, &q.descriptor, o, n)
        } else {
            a.references(&q.kind, &q.descriptor, o, n)
        }
    }
}

#[derive(Deserialize, schemars::JsonSchema)]
pub struct Symbols {
    #[serde(flatten)]
    pub page: Search,
    case_sensitive: Option<bool>,
    match_mode: Option<MatchMode>,
}

impl Query<Symbols> {
    pub fn search(&self, a: &mut Artifact) -> Result<Value> {
        ensure!(
            self.resolution_mode.as_deref().unwrap_or("exact") == "exact",
            "resolution_mode candidates requires get_call_graph"
        );
        ensure!(
            self.path.is_none(),
            "symbol search spans all entries; omit path"
        );
        let q = &self.target.page;
        let kind = q.kind.as_deref().unwrap_or("all");
        ensure!(
            matches!(kind, "all" | "method" | "field" | "class"),
            "unknown symbol kind"
        );
        let n = q.limit.unwrap_or(200);
        let jvm = self.jvm(a)?;
        ensure!(
            n > 0 && !q.query.is_empty(),
            "expected positive limit and nonempty query"
        );
        let mode = self.target.match_mode.unwrap_or_default();
        let sensitive = self.target.case_sensitive.unwrap_or(false);
        let key = (
            "search_symbols",
            &q.analysis_id,
            jvm,
            self.jvm_release,
            &q.query,
            kind,
            mode,
            sensitive,
        );
        cursor::page(key, q.offset, q.cursor.as_deref(), None, |offset| {
            a.symbols_page(
                serde_json::to_vec(&key)?,
                &Matcher::new(&q.query, mode, sensitive),
                kind,
                jvm,
                self.jvm_release,
                offset,
                n,
            )
        })
    }
}

#[derive(Clone, Copy, Default, Deserialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
enum Layout {
    #[default]
    Physical,
    Project,
}

#[derive(Deserialize, schemars::JsonSchema)]
pub struct SourcePage {
    pub analysis_id: String,
    domain: Option<String>,
    class_name: Option<String>,
    path: Option<String>,
    class_offset: Option<usize>,
    /// DEX project layout relocates unnamed-package classes for joint compilation.
    layout: Option<Layout>,
    include_diagnostics: Option<bool>,
    offset: Option<usize>,
    limit: Option<usize>,
}

impl SourcePage {
    fn select(&self, a: &mut Artifact) -> Result<(bool, String, Option<usize>)> {
        let jvm = is_jvm(a, self.domain.as_deref(), self.path.as_deref())?;
        ensure!(
            !jvm || self.class_name.is_none(),
            "JVM selection requires path instead of class_name"
        );
        if let Some(key) = self.class_name.as_ref().or(self.path.as_ref()) {
            ensure!(
                self.class_offset.is_none(),
                "class_offset conflicts with explicit selector"
            );
            return Ok((jvm, key.clone(), None));
        }
        let index = self.class_offset.unwrap_or(0);
        let page = if jvm {
            a.jvm_classes("", index, 1)?
        } else {
            a.list("", None, index, 1)?
        };
        let name = page["items"][0][if jvm { "path" } else { "class_name" }]
            .as_str()
            .context("no class at class_offset")?;
        Ok((
            jvm,
            name.to_owned(),
            page["next_offset"].as_u64().map(|n| n as usize),
        ))
    }
    fn read(&self, a: &mut Artifact, offset: usize, limit: usize) -> Result<Value> {
        let (jvm, name, next) = self.select(a)?;
        let mode = match self.layout.unwrap_or_default() {
            Layout::Physical => dex::SourceMode::Physical,
            Layout::Project if jvm => bail!("project layout requires DEX"),
            Layout::Project => dex::SourceMode::Project,
        };
        let mut doc = if jvm {
            a.jvm_source(&name, offset, limit)?
        } else {
            a.inspect_source(
                &dex::class_descriptor(&name)?,
                None,
                Some((offset, limit)),
                mode,
            )?
        };
        doc["selector"] = json!(name);
        doc["domain"] = json!(if jvm { "jvm" } else { "dex" });
        doc["next_class_offset"] = json!(next);
        Ok(doc)
    }
    pub fn render(&self, a: &mut Artifact) -> Result<Value> {
        let mut doc = self.read(a, self.offset.unwrap_or(0), self.limit.unwrap_or(16384))?;
        if !doc["next_offset"].is_null() {
            doc.as_object_mut()
                .context("invalid source page")?
                .remove("next_class_offset");
        }
        if self.include_diagnostics.unwrap_or(false) {
            doc["diagnostics"] = diagnostics(&doc);
        }
        Ok(doc)
    }
    pub fn diagnostics(&self, a: &mut Artifact) -> Result<Value> {
        ensure!(
            self.offset.is_none() && self.limit.is_none(),
            "diagnostics cover a complete class"
        );
        let doc = self.read(a, 0, 1)?;
        let mut result = diagnostics(&doc);
        if doc["domain"] == "dex" {
            let owner = doc["class_name"].as_str().context("missing DEX owner")?;
            result["declarations"] = a.declaration_evidence(owner)?;
        }
        Ok(result)
    }
}

fn diagnostics(doc: &Value) -> Value {
    let projections = doc["projections"]
        .as_array()
        .map(Vec::as_slice)
        .unwrap_or_default();
    let mut markers = Vec::new();
    if projections.iter().any(|p| p != "singleton") {
        markers.push("Java only:");
    }
    if projections.iter().any(|p| p == "singleton") {
        markers.push("DEX singleton:");
    }
    let mut result = json!({"selector":doc["selector"],"domain":doc["domain"],"backend":doc["backend"].as_str().unwrap_or("radguard"),
        "source_sha256":doc["source_sha256"],"total":doc["total"],"fallback_markers":markers,"projections":projections,"compiled":null,
        "next_class_offset":doc["next_class_offset"]});
    if let Some(project) = doc.get("project") {
        result["project"] = project.clone();
    }
    result
}

// A one-character page selects the physical render and refreshes its metadata.
// Read the immutable in-memory source directly, without cloning the entire
// class, serializing every DEX token link, or launching a second JVM.
fn rendered<'a>(
    doc: &Value,
    dex: &'a Option<dex::Rendered>,
    jvm: &'a Option<crate::jvm_source::Rendered>,
) -> Result<&'a str> {
    if doc["domain"] == "jvm" {
        jvm.as_ref().map(|r| r.source.as_str())
    } else {
        dex.as_ref().map(|r| r.source.as_str())
    }
    .context("missing rendered source")
}

pub struct LineCache {
    digest: String,
    query: String,
    matches: Vec<(usize, usize)>,
    _reservation: crate::storage::Reservation,
}

impl LineCache {
    fn new(digest: &str, query: &str, source: &str) -> Option<Self> {
        let bytes = query.len().checked_add(digest.len())?;
        let mut reservation = crate::storage::reserve(bytes as u64).ok()?;
        let mut start = 0;
        let mut matches = Vec::new();
        for (i, line) in source.split_inclusive('\n').enumerate() {
            if line.lines().next().is_some_and(|s| s.contains(query)) {
                if matches.len() == matches.capacity() {
                    let extra = matches.len().max(1);
                    let bytes = extra.checked_mul(size_of::<(usize, usize)>())?;
                    reservation.grow(bytes as u64).ok()?;
                    matches.try_reserve_exact(extra).ok()?;
                }
                matches.push((i + 1, start));
            }
            start += line.len();
        }
        Some(Self {
            digest: digest.to_owned(),
            query: query.to_owned(),
            matches,
            _reservation: reservation,
        })
    }
    fn rows(&self, source: &str, offset: usize, limit: usize) -> Vec<Value> {
        self.matches
            .get(offset..)
            .unwrap_or_default()
            .iter()
            .take(limit)
            .map(|&(line, byte)| {
                let text = source[byte..].lines().next().unwrap_or_default();
                json!({"line":line,"text":text})
            })
            .collect()
    }
}

#[derive(Deserialize, schemars::JsonSchema)]
pub struct SourceSearch {
    #[serde(flatten)]
    pub source: SourcePage,
    query: String,
}
impl SourceSearch {
    pub fn search(&self, a: &mut Artifact) -> Result<Value> {
        let offset = self.source.offset.unwrap_or(0);
        let limit = self.source.limit.unwrap_or(200);
        ensure!(
            limit > 0 && !self.query.is_empty(),
            "expected positive limit and nonempty query"
        );
        let doc = self.source.read(a, 0, 1)?;
        let source = rendered(&doc, &a.source, &a.jvm_rendered)?;
        let digest = doc["source_sha256"]
            .as_str()
            .context("missing source digest")?;
        let hit = a
            .line_cache
            .as_ref()
            .is_some_and(|c| c.digest == digest && c.query == self.query);
        if !hit {
            a.line_cache = None;
            a.line_cache = LineCache::new(digest, &self.query, source);
        }
        let (items, total) = if let Some(cache) = &a.line_cache {
            (cache.rows(source, offset, limit), cache.matches.len())
        } else {
            // A full session must still be able to serve a page without caching.
            let mut total = 0;
            let mut items = vec![];
            for (i, line) in source
                .lines()
                .enumerate()
                .filter(|(_, line)| line.contains(&self.query))
            {
                if total >= offset && items.len() < limit {
                    items.push(json!({"line":i+1,"text":line}));
                }
                total += 1;
            }
            (items, total)
        };
        let end = offset + items.len();
        let mut result = json!({"selector":doc["selector"],"items":items,"total":total,"offset":offset,"query_cache":{"hit":hit,"stored":a.line_cache.is_some()},
            "source_sha256":doc["source_sha256"],"next_offset":(end<total).then_some(end),
            "next_class_offset":if end<total{Value::Null}else{doc["next_class_offset"].clone()}});
        if self.source.include_diagnostics.unwrap_or(false) {
            result["diagnostics"] = diagnostics(&doc);
        }
        Ok(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn source_markers_come_from_renderer_not_literals() {
        let mut doc = json!({"source":"String x = \"Java only: DEX singleton:\";"});
        assert_eq!(diagnostics(&doc)["fallback_markers"], json!([]));
        doc["projections"] = json!(["exact_calls", "erased_contract", "singleton"]);
        assert_eq!(
            diagnostics(&doc)["fallback_markers"],
            json!(["Java only:", "DEX singleton:"])
        );
        assert_eq!(diagnostics(&doc)["projections"], doc["projections"]);
    }

    #[test]
    fn line_offsets_keep_utf8_crlf_and_last_unterminated_line() {
        let source = "λ\r\n\r\nabc λ\nlast λ";
        let cache = LineCache::new("digest", "λ", source).unwrap();
        assert_eq!(cache.rows(source, 0, 1), vec![json!({"line":1,"text":"λ"})]);
        assert_eq!(
            cache.rows(source, 1, usize::MAX),
            vec![
                json!({"line":3,"text":"abc λ"}),
                json!({"line":4,"text":"last λ"})
            ]
        );
        assert!(cache.rows(source, usize::MAX, 1).is_empty());
    }
}

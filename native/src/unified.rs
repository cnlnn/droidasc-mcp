use super::{Artifact, Graph, Reference, Search, cursor, dex};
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
        }
    }
    pub fn jvm(&self, a: &Artifact) -> Result<bool> {
        is_jvm(a, self.domain.as_deref(), self.path.as_deref())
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
                a.jvm_relations()?.calls(
                    &target,
                    self.path.as_deref(),
                    direction,
                    depth,
                    offset,
                    limit,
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
            self.path.is_none(),
            "references span all physical entries; omit path"
        );
        let q = &self.target;
        let (o, n) = (q.offset.unwrap_or(0), q.limit.unwrap_or(200));
        if self.jvm(a)? {
            a.jvm_relations()?.references(&q.kind, &q.descriptor, o, n)
        } else {
            a.references(&q.kind, &q.descriptor, o, n)
        }
    }
}

impl Query<Search> {
    pub fn search(&self, a: &mut Artifact) -> Result<Value> {
        ensure!(
            self.path.is_none(),
            "symbol search spans all entries; omit path"
        );
        let q = &self.target;
        let kind = q.kind.as_deref().unwrap_or("all");
        let n = q.limit.unwrap_or(200);
        let jvm = self.jvm(a)?;
        ensure!(
            n > 0 && !q.query.is_empty(),
            "expected positive limit and nonempty query"
        );
        cursor::page(
            ("search_symbols", &q.analysis_id, jvm, &q.query, kind),
            q.offset,
            q.cursor.as_deref(),
            None,
            |offset| {
                if jvm {
                    return a.jvm_relations()?.search(&q.query, kind, offset, n);
                }
                if !matches!(kind, "class" | "all") {
                    return a.search_members(&q.query, kind, offset, n);
                }
                let mut page = a.list("", Some(&q.query), offset, n)?;
                if kind == "class" {
                    return Ok(page);
                }
                let count = page["total"].as_u64().context("missing class count")? as usize;
                let rows = page["items"].as_array_mut().context("missing class rows")?;
                for row in &mut *rows {
                    row["kind"] = json!("class");
                }
                let mut members = a.search_members(
                    &q.query,
                    "all",
                    offset.saturating_sub(count),
                    (n - rows.len()).max(1),
                )?;
                let total =
                    count + members["total"].as_u64().context("missing member count")? as usize;
                if rows.len() < n {
                    rows.append(members["items"].as_array_mut().context("missing members")?);
                }
                let end = offset + rows.len();
                page["total"] = json!(total);
                page["next_offset"] = json!((end < total).then_some(end));
                Ok(page)
            },
        )
    }
}

#[derive(Deserialize, schemars::JsonSchema)]
pub struct SourcePage {
    pub analysis_id: String,
    domain: Option<String>,
    class_name: Option<String>,
    path: Option<String>,
    class_offset: Option<usize>,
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
        let mut doc = if jvm {
            a.jvm_source(&name, offset, limit)?
        } else {
            a.inspect_source(
                &dex::class_descriptor(&name)?,
                None,
                Some((offset, limit)),
                dex::SourceMode::Physical,
            )?
        };
        doc["selector"] = json!(name);
        doc["domain"] = json!(if jvm { "jvm" } else { "dex" });
        if doc["next_offset"].is_null() {
            doc["next_class_offset"] = json!(next);
        }
        Ok(doc)
    }
    pub fn render(&self, a: &mut Artifact) -> Result<Value> {
        self.read(a, self.offset.unwrap_or(0), self.limit.unwrap_or(16384))
    }
    pub fn diagnostics(&self, a: &mut Artifact) -> Result<Value> {
        ensure!(
            self.offset.is_none() && self.limit.is_none(),
            "diagnostics cover a complete class"
        );
        let doc = self.read(a, 0, usize::MAX)?;
        let source = doc["source"].as_str().context("missing source")?;
        let markers = ["Java only:", "DEX singleton:"]
            .into_iter()
            .filter(|m| source.contains(m))
            .collect::<Vec<_>>();
        Ok(
            json!({"selector":doc["selector"],"domain":doc["domain"],"backend":doc["backend"].as_str().unwrap_or("radguard"),
            "source_sha256":doc["source_sha256"],"total":doc["total"],"fallback_markers":markers,"compiled":null,
            "next_class_offset":doc["next_class_offset"]}),
        )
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
        let doc = self.source.read(a, 0, usize::MAX)?;
        let mut items = vec![];
        let mut total = 0;
        for (i, line) in doc["source"]
            .as_str()
            .context("missing source")?
            .lines()
            .enumerate()
        {
            if line.contains(&self.query) {
                if total >= offset && items.len() < limit {
                    items.push(json!({"line":i+1,"text":line}));
                }
                total += 1;
            }
        }
        let end = offset + items.len();
        Ok(
            json!({"selector":doc["selector"],"items":items,"total":total,"offset":offset,
            "source_sha256":doc["source_sha256"],"next_offset":(end<total).then_some(end),
            "next_class_offset":if end<total{Value::Null}else{doc["next_class_offset"].clone()}}),
        )
    }
}

use crate::{
    artifact::Artifact,
    references::{Pending, StoredRows},
};
use anyhow::{Result, ensure};
use radguard::dex::DexFile;
use rmcp::schemars;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::borrow::Cow;

#[derive(Clone, Copy, Default, Serialize, Deserialize, schemars::JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum MatchMode {
    Exact,
    Prefix,
    #[default]
    Contains,
}

pub struct Matcher {
    needle: String,
    mode: MatchMode,
    sensitive: bool,
    descriptor: bool,
}

impl Matcher {
    pub fn new(query: &str, mode: MatchMode, sensitive: bool) -> Self {
        // Descriptors encode type identity. Never case-fold or prefix-match them.
        let descriptor = query.starts_with('L') && (query.ends_with(';') || query.contains(";->"));
        let needle = if sensitive || descriptor {
            query.to_owned()
        } else {
            query.to_lowercase()
        };
        Self {
            needle,
            mode,
            sensitive,
            descriptor,
        }
    }
    fn matches(&self, name: &str) -> bool {
        let name: Cow<'_, str> = if self.sensitive {
            name.into()
        } else {
            name.to_lowercase().into()
        };
        match self.mode {
            MatchMode::Exact => name == self.needle,
            MatchMode::Prefix => name.starts_with(&self.needle),
            MatchMode::Contains => name.contains(&self.needle),
        }
    }
    fn class(&self, desc: &str) -> bool {
        if self.descriptor {
            return desc == self.needle;
        }
        let name = desc
            .strip_prefix('L')
            .and_then(|s| s.strip_suffix(';'))
            .unwrap_or(desc);
        (self.needle.contains('/') && self.needle.starts_with(['L', 'l']) && self.matches(desc))
            || self.matches(name)
            || name
                .rsplit_once('/')
                .is_some_and(|(_, short)| self.matches(short))
            || self.needle.contains('.') && self.matches(&name.replace('/', "."))
    }
    fn member(&self, owner: &str, name: &str, sep: &str, ty: &str) -> bool {
        if self.descriptor {
            self.needle
                .strip_prefix(owner)
                .and_then(|s| s.strip_prefix("->"))
                .and_then(|s| s.strip_prefix(name))
                .and_then(|s| s.strip_prefix(sep))
                == Some(ty)
        } else {
            self.matches(name)
        }
    }
    fn jvm(&self, kind: &str, desc: &str) -> bool {
        if self.descriptor {
            return desc == self.needle;
        }
        if kind == "class" {
            return self.class(desc);
        }
        desc.split_once(";->")
            .and_then(|(_, m)| m.split_once(if kind == "method" { '(' } else { ':' }))
            .is_some_and(|(name, _)| self.matches(name))
    }
}

// Store at most the most recent unified query per artifact. Page boundaries
// and limit may change; the serialized identity covers all semantic options.
pub struct Cache {
    key: Vec<u8>,
    rows: StoredRows,
    metadata: Value,
}

struct Page {
    offset: usize,
    limit: usize,
    items: Vec<Value>,
    total: usize,
    pending: Option<Pending>,
}

impl Page {
    fn new(offset: usize, limit: usize, cache: bool) -> Self {
        Self {
            offset,
            limit,
            items: vec![],
            total: 0,
            pending: if cache { Pending::new().ok() } else { None },
        }
    }
    fn push(&mut self, row: impl FnOnce() -> Value) {
        let visible = self.total >= self.offset && self.items.len() < self.limit;
        if visible || self.pending.is_some() {
            let row = row();
            if self.pending.as_mut().is_some_and(|p| p.push(&row).is_err()) {
                // Keep streaming correct pages if the shared spool is full.
                self.pending = None;
            }
            if visible {
                self.items.push(row);
            }
        }
        self.total += 1;
    }
    fn result(self, mut out: Value) -> Value {
        let end = self.offset + self.items.len();
        out["offset"] = json!(self.offset);
        out["total"] = json!(self.total);
        out["next_offset"] = json!((end < self.total).then_some(end));
        out["items"] = Value::Array(self.items);
        out
    }
}

impl Artifact {
    pub fn search_members(
        &mut self,
        query: &str,
        kind: &str,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(
            matches!(kind, "all" | "method" | "field"),
            "unknown member kind"
        );
        ensure!(!query.is_empty(), "query must be a nonempty literal");
        ensure!(limit > 0, "limit must be positive");
        let mut page = Page::new(offset, limit, false);
        self.directory()?;
        self.collect_members(kind, &mut page, |_, name, _, _| name.contains(query))?;
        Ok(page.result(json!({"sha256":self.digest})))
    }

    pub fn symbols_page(
        &mut self,
        key: Vec<u8>,
        matcher: &Matcher,
        kind: &str,
        jvm: bool,
        release: Option<u32>,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        if let Some(cache) = self.symbol_cache.as_mut()
            && cache.key == key
            && let Ok(items) = cache.rows.read(offset, limit)
        {
            let page = Page {
                offset,
                limit,
                items,
                total: cache.rows.len(),
                pending: None,
            };
            let mut metadata = cache.metadata.clone();
            metadata["query_cache"] = json!({"stored":true,"hit":true});
            return Ok(page.result(metadata));
        }
        self.symbol_cache = None;
        let mut page = Page::new(offset, limit, true);
        let mut metadata = json!({"sha256":self.digest});
        if jvm {
            let view = self.jvm_relations()?.view(release)?;
            for (path, ty, desc) in view.symbols() {
                if (ty == kind || kind == "all") && matcher.jvm(ty, &desc) {
                    page.push(|| json!({"kind":ty,"path":path,"descriptor":desc}));
                }
            }
            view.metadata(&mut metadata);
            metadata["semantics"] = json!("physical_declarations_and_symbolic_member_operands");
            metadata["runtime_resolution"] = json!("not_performed");
        } else {
            let directory = self.directory()?.clone();
            if kind == "class" || kind == "all" {
                for (name, index) in directory.matching("") {
                    if matcher.class(name) {
                        page.push(||json!({"kind":"class","class_name":name,"dex_entry":self.entries[*index].0}));
                    }
                }
            }
            if kind != "class" {
                self.collect_members(kind, &mut page, |owner, name, sep, ty| {
                    matcher.member(owner, name, sep, ty)
                })?;
            }
        }
        if let Some(rows) = page.pending.take().and_then(|p| p.finish().ok()) {
            self.symbol_cache = Some(Cache {
                key,
                rows,
                metadata: metadata.clone(),
            });
        }
        metadata["query_cache"] = json!({"stored":self.symbol_cache.is_some(),"hit":false});
        Ok(page.result(metadata))
    }

    fn collect_members(
        &mut self,
        kind: &str,
        page: &mut Page,
        accepts: impl Fn(&str, &str, &str, &str) -> bool,
    ) -> Result<()> {
        for i in 0..self.entries.len() {
            let bytes = self.bytes(i)?;
            let dex = DexFile::parse(&bytes)?;
            let entry = &self.entries[i].0;
            for class in dex.classes() {
                let owner = dex.class_descriptor(class)?;
                if kind != "field" {
                    for method in class.methods() {
                        let r = dex.method(method.method_idx)?;
                        ensure!(r.class == owner, "method declaration owner mismatch");
                        if accepts(owner, r.name, "", r.descriptor) {
                            page.push(|| json!({
                                "kind":"method", "class_name":owner, "dex_entry":entry,
                                "name":r.name, "descriptor":r.descriptor,
                                "method_descriptor":format!("{owner}->{}{}", r.name, r.descriptor),
                                "access_flags":method.access_flags, "has_code":method.code_off != 0
                            }));
                        }
                    }
                }
                if kind != "method" {
                    for field in class.fields() {
                        let r = dex.field(field.field_idx)?;
                        ensure!(r.class == owner, "field declaration owner mismatch");
                        if accepts(owner, r.name, ":", r.ty) {
                            page.push(|| {
                                json!({
                                    "kind":"field", "class_name":owner, "dex_entry":entry,
                                    "name":r.name, "type":r.ty,
                                    "field_descriptor":format!("{owner}->{}:{}", r.name, r.ty),
                                    "access_flags":field.access_flags
                                })
                            });
                        }
                    }
                }
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_are_matched_consistently() {
        let query = Matcher::new("mArKeR", MatchMode::Exact, false);
        assert!(query.class("Lsample/Marker;"));
        assert!(query.member("Lsample/Probe;", "marker", "", "()V"));
        assert!(query.jvm("method", "Lsample/Probe;->marker()V"));
        assert!(query.jvm("field", "Lsample/Probe;->MARKER:I"));
        assert!(!query.jvm("method", "Lsample/Probe;->markers()V"));
        assert!(Matcher::new("sample.marker", MatchMode::Exact, false).class("Lsample/Marker;"));
        let prefix = Matcher::new("Mar", MatchMode::Prefix, true);
        assert!(prefix.class("Lsample/Marker;"));
        assert!(!prefix.jvm("method", "Lsample/Probe;->marker()V"));
        assert!(!prefix.jvm("field", "Lsample/Probe;->someMarker:I"));
        assert!(
            Matcher::new("arK", MatchMode::Contains, false)
                .jvm("field", "Lsample/Probe;->someMarker:I")
        );
    }

    #[test]
    fn descriptors_are_exact_even_in_insensitive_searches() {
        let method = Matcher::new("Lsample/Probe;->marker()V", MatchMode::Contains, false);
        assert!(method.member("Lsample/Probe;", "marker", "", "()V"));
        assert!(!method.member("Lsample/Probe;", "markeR", "", "()V"));
        assert!(!method.jvm("method", "Lsample/Probe;->marker(I)V"));
        assert!(!method.class("Lsample/Probe;"));
        let field = Matcher::new("Lsample/Probe;->field:I", MatchMode::Prefix, false);
        assert!(field.member("Lsample/Probe;", "field", ":", "I"));
        assert!(!field.jvm("field", "Lsample/probe;->field:I"));
    }

    #[test]
    fn stored_rows_allow_changed_page_sizes() {
        let mut page = Page::new(0, 1, true);
        for i in 0..4 {
            page.push(|| json!(i));
        }
        let mut stored = page.pending.take().unwrap().finish().unwrap();
        assert_eq!(page.result(json!({}))["items"], json!([0]));
        assert_eq!(stored.read(1, 2).unwrap(), vec![json!(1), json!(2)]);
        assert_eq!(stored.read(3, 5).unwrap(), vec![json!(3)]);
    }
}

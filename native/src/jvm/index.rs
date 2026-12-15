//! Static JVM facts scoped to the immutable artifact, not the host classpath.
use super::{
    Artifact, Snapshot, read_entry,
    relations::{self, Relations},
};
use anyhow::{Context, Result, bail, ensure};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashMap, HashSet, VecDeque},
    io::Seek,
    sync::Arc,
};
use zip::ZipArchive;

#[derive(Default)]
pub(crate) struct Index {
    classes: BTreeMap<String, Relations>,
    owners: HashMap<String, Vec<String>>,
    incoming: HashMap<String, Vec<(Arc<str>, usize)>>,
    dynamic: usize,
}

fn symbol(owner: &str, member: &str) -> String {
    format!("L{owner};->{member}")
}

impl Index {
    fn add(&mut self, path: String, bytes: &[u8]) -> Result<()> {
        let class =
            relations::parse(bytes).with_context(|| format!("invalid JVM class: {path}"))?;
        self.dynamic += class.dynamic;
        self.owners
            .entry(class.name.clone())
            .or_default()
            .push(path.clone());
        let origin: Arc<str> = Arc::from(path.as_str());
        for (i, e) in class.edges.iter().enumerate() {
            self.incoming
                .entry(symbol(&e.owner, &e.member))
                .or_default()
                .push((origin.clone(), i));
        }
        ensure!(
            self.classes.insert(path, class).is_none(),
            "duplicate JVM class path"
        );
        Ok(())
    }

    fn select(&self, owner: &str, path: Option<&str>) -> Result<&str> {
        if let Some(p) = path {
            let (key, class) = self
                .classes
                .get_key_value(p)
                .context("class entry not found")?;
            ensure!(class.name == owner, "class name and path disagree");
            return Ok(key);
        }
        let entries = self.owners.get(owner).context("JVM class not found")?;
        ensure!(
            entries.len() == 1,
            "multiple physical definitions; specify path from apk_list_jvm_classes"
        );
        Ok(&entries[0])
    }

    pub fn hierarchy(&self, descriptor: &str, path: Option<&str>) -> Result<Value> {
        let owner = &descriptor[1..descriptor.len() - 1];
        let selected = self.select(owner, path)?;
        let parents = &self.classes[selected].parents;
        let children = self
            .classes
            .iter()
            .filter(|(_, c)| c.parents.iter().any(|p| p == owner))
            .map(|(p, c)| json!({"path":p,"class_name":c.name}))
            .collect::<Vec<_>>();
        Ok(
            json!({"path":selected,"class_name":owner,"parents":parents,"children":children,
            "semantics":"direct_symbolic_parents_and_children","physical_definitions":self.owners[owner]}),
        )
    }

    pub fn search(&self, query: &str, kind: &str, offset: usize, limit: usize) -> Result<Value> {
        ensure!(
            !query.is_empty() && matches!(kind, "all" | "class" | "field" | "method"),
            "expected literal and class, method, field or all"
        );
        let mut page = Page::new(offset, limit)?;
        for (path, c) in &self.classes {
            if matches!(kind, "all" | "class")
                && (c.name.contains(query) || c.name.replace('/', ".").contains(query))
            {
                page.push(
                    || json!({"path":path,"kind":"class","descriptor":format!("L{};",c.name)}),
                );
            }
            for (ty, members) in [("method", &c.methods), ("field", &c.fields)] {
                if kind != "all" && kind != ty {
                    continue;
                }
                for member in members
                    .iter()
                    .filter(|m| m.split(['(', ':']).next().unwrap_or("").contains(query))
                {
                    page.push(
                        || json!({"path":path,"kind":ty,"descriptor":symbol(&c.name,member)}),
                    );
                }
            }
        }
        Ok(page.finish(self.dynamic))
    }

    pub fn references(
        &self,
        kind: &str,
        descriptor: &str,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(
            matches!(kind, "method" | "field" | "type"),
            "expected method, field or type"
        );
        let mut page = Page::new(offset, limit)?;
        if kind == "type" {
            let d = crate::dex::class_descriptor(descriptor)?;
            let owner = &d[1..d.len() - 1];
            for (p, c) in &self.classes {
                for e in c.edges.iter().filter(|e| e.owner == owner) {
                    page.push(|| row(p, c, e, 1));
                }
            }
        } else {
            let (owner, m) = descriptor
                .split_once("->")
                .context("expected Lowner;->member")?;
            ensure!(
                crate::dex::class_descriptor(owner)? == owner
                    && !m.is_empty()
                    && if kind == "method" {
                        m.contains('(')
                    } else {
                        m.contains(':')
                    },
                "descriptor and kind disagree"
            );
            for (p, i) in self.incoming.get(descriptor).into_iter().flatten() {
                let c = &self.classes[p.as_ref()];
                page.push(|| row(p, c, &c.edges[*i], 1));
            }
        }
        Ok(page.finish(self.dynamic))
    }

    pub fn calls(
        &self,
        descriptor: &str,
        path: Option<&str>,
        direction: &str,
        depth: usize,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(
            matches!(direction, "callers" | "callees"),
            "expected callers or callees"
        );
        ensure!(depth > 0, "depth must be positive");
        let (owner, member) = descriptor
            .split_once("->")
            .context("expected Lowner;->name(args)return")?;
        ensure!(
            crate::dex::class_descriptor(owner)? == owner,
            "expected Lowner;"
        );
        let selected = self.select(&owner[1..owner.len() - 1], path)?;
        ensure!(
            self.classes[selected].methods.iter().any(|s| s == member),
            "method not declared in selected class"
        );
        let mut page = Page::new(offset, limit)?;
        let mut queue = VecDeque::from([(selected, member, 1usize)]);
        let mut seen = HashSet::from([(selected, member)]);
        let mut ambiguous = 0;
        while let Some((p, m, level)) = queue.pop_front() {
            let class = &self.classes[p];
            if direction == "callers" {
                for (source, i) in self
                    .incoming
                    .get(&symbol(&class.name, m))
                    .into_iter()
                    .flatten()
                {
                    let c = &self.classes[source.as_ref()];
                    let e = &c.edges[*i];
                    page.push(|| row(source, c, e, level));
                    let next = (source.as_ref(), e.caller.as_str());
                    if level < depth && seen.insert(next) {
                        queue.push_back((next.0, next.1, level + 1));
                    }
                }
            } else {
                for e in class
                    .edges
                    .iter()
                    .filter(|e| e.caller == m && e.kind.starts_with("invoke"))
                {
                    page.push(|| row(p, class, e, level));
                    if level >= depth {
                        continue;
                    }
                    let target = if e.owner == class.name {
                        p
                    } else if let Some(paths) = self.owners.get(&e.owner) {
                        if paths.len() != 1 {
                            ambiguous += 1;
                            continue;
                        }
                        paths[0].as_str()
                    } else {
                        continue;
                    };
                    let next = (target, e.member.as_str());
                    if seen.insert(next) {
                        queue.push_back((target, next.1, level + 1));
                    }
                }
            }
        }
        let mut result = page.finish(self.dynamic);
        result["direction"] = json!(direction);
        result["ambiguous_expansions"] = json!(ambiguous);
        result["path"] = json!(selected);
        Ok(result)
    }
}

fn row(path: &str, c: &Relations, e: &relations::Edge, level: usize) -> Value {
    json!({"path":path,"from":symbol(&c.name,&e.caller),"to":symbol(&e.owner,&e.member),
        "opcode":e.kind,"bytecode_offset":e.offset,"depth":level})
}

struct Page {
    offset: usize,
    limit: usize,
    total: usize,
    items: Vec<Value>,
}
impl Page {
    fn new(offset: usize, limit: usize) -> Result<Self> {
        ensure!(limit > 0, "limit must be positive");
        Ok(Self {
            offset,
            limit,
            total: 0,
            items: vec![],
        })
    }
    fn push(&mut self, make: impl FnOnce() -> Value) {
        if self.total >= self.offset && self.items.len() < self.limit {
            self.items.push(make());
        }
        self.total += 1;
    }
    fn finish(self, dynamic: usize) -> Value {
        let end = self.offset + self.items.len();
        json!({"items":self.items,"total":self.total,"offset":self.offset,"next_offset":(end<self.total).then_some(end),
            "semantics":"physical_declarations_and_symbolic_member_operands","runtime_resolution":"not_performed",
            "artifact_unresolved_invokedynamic":dynamic})
    }
}

impl Artifact {
    pub fn jvm_relations(&mut self) -> Result<&Index> {
        if self.jvm_index.is_none() {
            let Snapshot::Archive(zip) = &mut self.snapshot else {
                bail!("expected JAR or AAR")
            };
            let mut index = Index::default();
            let mut remaining = self.max;
            let mut bytes = Vec::new();
            for member in self.members.iter().filter(|m| m.is_file) {
                let path = &member.path;
                if path.ends_with(".class") {
                    bytes.clear();
                    remaining -= read_entry(zip, path, remaining, &mut bytes)?;
                    index.add(path.clone(), &bytes)?;
                } else if path.to_ascii_lowercase().ends_with(".jar") {
                    let mut tmp = tempfile::tempfile()?;
                    remaining -= read_entry(zip, path, remaining, &mut tmp)?;
                    tmp.rewind()?;
                    let mut jar = ZipArchive::new(tmp).context("invalid nested JAR")?;
                    for i in 0..jar.len() {
                        let file = jar.by_index_raw(i)?;
                        if !file.is_file() || !file.name().ends_with(".class") {
                            continue;
                        }
                        let name = file.name().to_owned();
                        drop(file);
                        let selector = format!("{path}!/{name}");
                        ensure!(
                            !path.contains("!/") && zip.index_for_name(&selector).is_none(),
                            "ambiguous nested path"
                        );
                        bytes.clear();
                        remaining -= read_entry(&mut jar, &name, remaining, &mut bytes)?;
                        index.add(selector, &bytes)?;
                    }
                }
            }
            self.jvm_index = Some(index);
        }
        self.jvm_index.as_ref().context("missing index")
    }
}

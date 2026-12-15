//! Static JVM facts scoped to the immutable artifact, not the host classpath.
use super::{
    Artifact, logical_entry,
    relations::{self, Relations},
};
use crate::storage::Reservation;
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, HashMap, HashSet, VecDeque},
    sync::Arc,
};

#[derive(Default)]
pub(crate) struct Index {
    classes: BTreeMap<String, Relations>,
    owners: HashMap<String, Vec<String>>,
    incoming: HashMap<String, Vec<(Arc<str>, usize)>>,
    dynamic: usize,
    lambda_count: usize,
    skipped: Vec<String>,
    memory: Reservation,
}

fn symbol(owner: &str, member: &str) -> String {
    format!("L{owner};->{member}")
}

impl Index {
    fn add(&mut self, path: String, bytes: &[u8]) -> Result<()> {
        let class =
            relations::parse(bytes).with_context(|| format!("invalid JVM class: {path}"))?;
        // Account for retained strings, collection capacity and reverse edge records.
        // This estimate is shared across handles; the worker also has an OS memory limit.
        let strings = |v: &Vec<String>| {
            v.capacity() * size_of::<String>() + v.iter().map(String::capacity).sum::<usize>()
        };
        let edges = class
            .edges
            .iter()
            .map(|e| {
                e.caller.capacity()
                    + e.owner.capacity()
                    + e.member.capacity()
                    + e.owner.len()
                    + e.member.len()
                    + 4
                    + size_of::<(String, Vec<(Arc<str>, usize)>)>()
                    + size_of::<(Arc<str>, usize)>()
            })
            .sum::<usize>();
        let bytes = size_of::<Relations>()
            + 3 * path.len()
            + 2 * class.name.len()
            + strings(&class.methods)
            + strings(&class.parents)
            + strings(&class.fields)
            + class.virtual_bodies.capacity() * size_of::<usize>()
            + class.edges.capacity() * size_of::<relations::Edge>()
            + class.lambdas.capacity() * size_of::<relations::Edge>()
            + class
                .lambdas
                .iter()
                .map(|e| e.caller.capacity() + e.owner.capacity() + e.member.capacity())
                .sum::<usize>()
            + edges;
        self.memory.grow(bytes as u64)?;
        self.lambda_count += class.lambdas.len();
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

    pub(crate) fn view(&self, release: Option<u32>) -> Result<View<'_>> {
        ensure!(release != Some(0), "jvm_release must be positive");
        Ok(View {
            index: self,
            release,
        })
    }
}

fn origin(path: &str) -> (&str, u32) {
    let (jar, entry) = path.split_once("!/").unwrap_or(("", path));
    (jar, logical_entry(entry).0.unwrap_or(0))
}

pub(crate) struct View<'a> {
    index: &'a Index,
    release: Option<u32>,
}
impl View<'_> {
    // Apply an explicit physical overlay independently inside each nested JAR.
    // Without a requested version inventory queries show all physical entries.
    fn visible(&self, path: &str) -> bool {
        let Some(target) = self.release else {
            return true;
        };
        let (jar, version) = origin(path);
        version <= target
            && !self.index.owners[&self.index.classes[path].name]
                .iter()
                .any(|other| {
                    let (container, v) = origin(other);
                    container == jar && v > version && v <= target
                })
    }

    pub(crate) fn metadata(&self, out: &mut Value) {
        out["artifact_unresolved_invokedynamic"] = json!(self.index.dynamic);
        out["artifact_lambda_sites"] = json!(self.index.lambda_count);
        out["skipped_non_zip_jars"] = json!(self.index.skipped);
        out["inventory_complete"] = json!(self.index.skipped.is_empty());
        out["jvm_release"] = json!(self.release);
    }

    pub(crate) fn symbols(&self) -> impl Iterator<Item = (&str, &'static str, String)> {
        self.index
            .classes
            .iter()
            .filter(|(path, _)| self.visible(path))
            .flat_map(|(p, c)| {
                let path = p.as_str();
                std::iter::once((path, "class", format!("L{};", c.name)))
                    .chain(
                        c.methods
                            .iter()
                            .map(move |m| (path, "method", symbol(&c.name, m))),
                    )
                    .chain(
                        c.fields
                            .iter()
                            .map(move |m| (path, "field", symbol(&c.name, m))),
                    )
            })
    }

    fn definitions<'a>(&'a self, owner: &str) -> impl Iterator<Item = &'a str> {
        self.index
            .owners
            .get(owner)
            .into_iter()
            .flatten()
            .map(String::as_str)
            .filter(|p| self.visible(p))
    }

    fn select(&self, owner: &str, path: Option<&str>) -> Result<&str> {
        if let Some(p) = path {
            let (key, class) = self
                .index
                .classes
                .get_key_value(p)
                .context("class entry not found")?;
            ensure!(class.name == owner, "class name and path disagree");
            ensure!(
                self.visible(key),
                "physical path not selected for jvm_release"
            );
            return Ok(key);
        }
        let mut entries = self.definitions(owner);
        let selected = entries.next().context("JVM class not found for release")?;
        ensure!(
            entries.next().is_none(),
            "multiple physical definitions; specify path from apk_list_jvm_classes"
        );
        Ok(selected)
    }

    pub fn hierarchy(&self, descriptor: &str, path: Option<&str>) -> Result<Value> {
        let owner = &descriptor[1..descriptor.len() - 1];
        let selected = self.select(owner, path)?;
        if let Some(release) = self.pinned_release(selected) {
            return self.index.view(Some(release))?.hierarchy(descriptor, path);
        }
        let parents = &self.index.classes[selected].parents;
        let children = self
            .index
            .classes
            .iter()
            .filter(|(p, c)| self.visible(p) && c.parents.iter().any(|x| x == owner))
            .map(|(p, c)| json!({"path":p,"class_name":c.name}))
            .collect::<Vec<_>>();
        let mut out = json!({"path":selected,"class_name":owner,"parents":parents,"children":children,
            "semantics":"direct_symbolic_parents_and_children","physical_definitions":self.index.owners[owner]});
        self.metadata(&mut out);
        Ok(out)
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
            for (p, c) in &self.index.classes {
                if !self.visible(p) {
                    continue;
                }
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
            for (p, i) in self.index.incoming.get(descriptor).into_iter().flatten() {
                if !self.visible(p) {
                    continue;
                }
                let c = &self.index.classes[p.as_ref()];
                page.push(|| row(p, c, &c.edges[*i], 1));
            }
        }
        let mut result = page.finish(self.index.dynamic);
        self.metadata(&mut result);
        Ok(result)
    }

    // Only enumerate in-archive implementations; never turn inferred
    // dispatch into observed bytecode edges.
    fn candidates(&self, target: &str) -> Vec<&str> {
        let Some((owner, m)) = target.split_once("->") else {
            return vec![];
        };
        let root = &owner[1..owner.len() - 1];
        let mut children: HashMap<&str, Vec<&str>> = HashMap::new();
        for (p, c) in &self.index.classes {
            if self.visible(p) {
                for parent in &c.parents {
                    children.entry(parent).or_default().push(&c.name);
                }
            }
        }
        let mut pending = vec![root];
        let mut seen = HashSet::new();
        let mut results = vec![];
        while let Some(name) = pending.pop() {
            if !seen.insert(name) {
                continue;
            }
            for path in self.definitions(name) {
                let c = &self.index.classes[path];
                if c.virtual_bodies.iter().any(|&i| c.methods[i] == m) {
                    results.push(path);
                }
            }
            if let Some(nodes) = children.get(name) {
                pending.extend(nodes.iter().copied());
            }
        }
        results.sort_unstable();
        results
    }

    fn pinned_release(&self, selected: &str) -> Option<u32> {
        if self.release.is_some() {
            return None;
        }
        let (container, version) = origin(selected);
        let owners = &self.index.owners[&self.index.classes[selected].name];
        (version != 0
            || owners
                .iter()
                .any(|p| origin(p).0 == container && origin(p).1 != 0))
        .then_some(version.max(8))
    }

    pub fn calls(
        &self,
        descriptor: &str,
        path: Option<&str>,
        direction: &str,
        depth: usize,
        offset: usize,
        limit: usize,
        mode: &str,
    ) -> Result<Value> {
        ensure!(
            matches!(direction, "callers" | "callees"),
            "expected callers or callees"
        );
        ensure!(
            matches!(mode, "exact" | "candidates"),
            "unknown resolution_mode"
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
        if let Some(release) = self.pinned_release(selected) {
            return self
                .index
                .view(Some(release))?
                .calls(descriptor, path, direction, depth, offset, limit, mode);
        }
        ensure!(
            self.index.classes[selected]
                .methods
                .iter()
                .any(|s| s == member),
            "method not declared in selected class"
        );
        let mut page = Page::new(offset, limit)?;
        // A physical root pins its own version even when no overlay was requested.
        let pinned = &self.index.classes[selected].name;
        let eligible = |p: &str| {
            let owner = &self.index.classes[p].name;
            self.visible(p) && (owner != pinned || p == selected)
        };
        let mut queue = VecDeque::from([(selected, member, 1usize)]);
        let mut seen = HashSet::from([(selected, member)]);
        let mut ambiguous = 0;
        while let Some((p, m, level)) = queue.pop_front() {
            let class = &self.index.classes[p];
            if direction == "callers" {
                for (source, i) in self
                    .index
                    .incoming
                    .get(&symbol(&class.name, m))
                    .into_iter()
                    .flatten()
                {
                    if !eligible(source) {
                        continue;
                    }
                    let c = &self.index.classes[source.as_ref()];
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
                    } else {
                        let mut paths = self.definitions(&e.owner).filter(|path| eligible(path));
                        let Some(first) = paths.next() else { continue };
                        if paths.next().is_some() {
                            ambiguous += 1;
                            continue;
                        }
                        first
                    };
                    let next = (target, e.member.as_str());
                    if seen.insert(next) {
                        queue.push_back((target, next.1, level + 1));
                    }
                }
            }
        }
        let mut result = page.finish(self.index.dynamic);
        self.metadata(&mut result);
        result["resolution_mode"] = json!(mode);
        if mode == "candidates" {
            if direction == "callees" && offset == 0 {
                result["lambda_implementations"]=json!(self.index.classes[selected].lambdas.iter()
                    .filter(|e|e.caller==member)
                    .map(|e|json!({"bytecode_offset":e.offset,"implementation":symbol(&e.owner,&e.member),"handle_kind":e.kind})).collect::<Vec<_>>());
            }
            let mut cache = HashMap::new();
            for item in result["items"].as_array_mut().unwrap() {
                if matches!(
                    item["opcode"].as_str(),
                    Some("invokeinterface" | "invokevirtual")
                ) {
                    let target = item["to"].as_str().unwrap();
                    let paths = cache
                        .entry(target.to_owned())
                        .or_insert_with(|| self.candidates(target));
                    item["candidate_paths"] = json!(paths);
                }
            }
        }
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
            let mut index = Index::default();
            index.skipped = self.visit_jvm_bytes(|path, bytes| index.add(path, bytes))?;
            self.jvm_index = Some(index);
        }
        self.jvm_index.as_ref().context("missing index")
    }
}

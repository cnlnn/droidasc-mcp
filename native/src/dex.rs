use crate::artifact::Artifact;
use anyhow::{Context, Result, ensure};
use radguard::Decompiler;
use radguard::dex::{ClassDef, DexFile};
use radguard::writer::{MemberKind, MemberReference};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
#[path = "source_unit.rs"]
mod source_unit;

pub fn class_descriptor(input: &str) -> Result<String> {
    let body = if input.ends_with(';') {
        input
            .strip_prefix('L')
            .and_then(|s| s.strip_suffix(';'))
            .filter(|s| !s.contains('.'))
            .context("invalid DEX class descriptor")?
    } else {
        ensure!(
            !(input.contains('.') && input.contains('/')),
            "mixed class separators"
        );
        input
    };
    ensure!(
        !body.contains([';', '[', ']', '(', ')', ':', '<', '>', '\\'])
            && !body.chars().any(char::is_control)
            && body.split(['.', '/']).all(|part| !part.trim().is_empty()),
        "invalid class_name"
    );
    Ok(format!("L{};", body.replace('.', "/")))
}

pub(crate) fn exact_method(
    exact: &str,
    class: Option<&str>,
    name: Option<&str>,
    descriptor: Option<&str>,
) -> Result<String> {
    ensure!(
        name.is_none() && descriptor.is_none(),
        "method_descriptor conflicts with method_name or descriptor"
    );
    let (owner, signature) = exact
        .split_once("->")
        .context("invalid method_descriptor")?;
    ensure!(
        owner.starts_with('L')
            && owner.ends_with(';')
            && signature.find('(').is_some_and(|i| i > 0)
            && signature
                .split_once(')')
                .is_some_and(|(_, ret)| !ret.is_empty()),
        "invalid method_descriptor"
    );
    if let Some(class) = class {
        ensure!(
            class_descriptor(class)? == owner,
            "class_name conflicts with method_descriptor"
        );
    }
    Ok(exact.to_owned())
}

fn choose_method<'a>(
    owner: &str,
    name: &str,
    descriptor: Option<&str>,
    prototypes: impl IntoIterator<Item = &'a str>,
) -> Result<String> {
    let mut candidates = prototypes
        .into_iter()
        .map(|p| format!("{owner}->{name}{p}"))
        .collect::<Vec<_>>();
    candidates.sort_unstable();
    if let Some(proto) = descriptor {
        let exact = format!("{owner}->{name}{proto}");
        ensure!(
            candidates.contains(&exact),
            "method not found: {exact}. Candidates: {}",
            candidates.join(", ")
        );
        return Ok(exact);
    }
    ensure!(!candidates.is_empty(), "method not found: {owner}->{name}");
    ensure!(
        candidates.len() == 1,
        "ambiguous method; specify descriptor. Candidates: {}",
        candidates.join(", ")
    );
    Ok(candidates.remove(0))
}

#[derive(Debug)]
pub struct Directory {
    owners: Vec<(String, usize)>,
    local_adapters: BTreeMap<usize, radguard::decompiler::LocalAdapters>,
}

impl Directory {
    fn parse(inputs: impl IntoIterator<Item = Result<Vec<u8>>>) -> Result<Self> {
        let mut entries = Vec::new();
        let mut adapters = BTreeMap::<String,Option<usize>>::new();
        for (index, input) in inputs.into_iter().enumerate() {
            let bytes = input?;
            entries.extend(
                DexFile::class_descriptors_with_strings(&bytes, |strings| {
                    Self::index_adapters(&mut adapters, index, strings);
                })?
                    .into_iter()
                    .map(|name| (name, index)),
            );
        }
        let mut directory = Self::build(entries)?;
        for (name, index) in adapters {
            if let Some(entry) = index && directory.get(&name) == Some(&entry) {
                directory.local_adapters.entry(entry).or_default().register(name);
            }
        }
        Ok(directory)
    }

    // Every type reference has a string-pool descriptor. Dotted names and
    // descriptors in a second DEX veto inlining, not just second definitions.
    fn index_adapters(adapters: &mut BTreeMap<String,Option<usize>>, index: usize, strings: &[String]) {
        for s in strings {
            if !(s.contains("$$ExternalSyntheticLambda") || s.contains("-$$Lambda$")) {
                continue;
            }
            let raw = s.trim_start_matches('[');
            if raw.starts_with('L') && raw.ends_with(';') {
                let entry = adapters.entry(raw.to_owned()).or_insert(Some(index));
                if *entry != Some(index) { *entry = None; }
            } else if !raw.contains([';', '(', ')', ' ']) {
                adapters.insert(format!("L{};", raw.replace('.', "/")), None);
            }
        }
    }

    fn read(inputs: impl Iterator<Item = Result<Vec<u8>>>, pipeline: bool) -> Result<Self> {
        if !pipeline {
            return Self::parse(inputs);
        }
        std::thread::scope(|scope| {
            // A rendezvous channel allows one read in flight and no queued DEX.
            // Only the producer touches the ZIP reader and its CRC state.
            let (tx, rx) = std::sync::mpsc::sync_channel(0);
            let Ok(worker) = std::thread::Builder::new()
                .name("dex-directory".into())
                .spawn_scoped(scope, move || Self::parse(rx))
            else {
                return Self::parse(inputs);
            };
            for input in inputs {
                // Send read failures in order: an earlier parser error must win.
                let failed = input.is_err();
                if tx.send(input).is_err() || failed {
                    break;
                }
            }
            drop(tx);
            worker
                .join()
                .unwrap_or_else(|panic| std::panic::resume_unwind(panic))
        })
    }

    pub fn build(mut entries: Vec<(String, usize)>) -> Result<Self> {
        entries.sort_unstable_by(|a, b| a.0.cmp(&b.0));
        for adjacent in entries.windows(2) {
            ensure!(
                adjacent[0].0 != adjacent[1].0,
                "ambiguous duplicate class: {}",
                adjacent[0].0
            );
        }
        Ok(Self {owners: entries, local_adapters: BTreeMap::new()})
    }
    pub fn get(&self, name: &str) -> Option<&usize> {
        let i = self
            .owners
            .binary_search_by(|(s, _)| s.as_str().cmp(name))
            .ok()?;
        Some(&self.owners[i].1)
    }
    pub fn keys(&self) -> impl Iterator<Item = &String> {
        self.owners.iter().map(|(name, _)| name)
    }
    pub(crate) fn matching(&self, prefix: &str) -> &[(String, usize)] {
        if prefix.is_empty() {
            return &self.owners;
        }
        let start = self.owners.partition_point(|(s, _)| s.as_str() < prefix);
        let tail = &self.owners[start..];
        &tail[..tail.partition_point(|(s, _)| s.starts_with(prefix))]
    }
}

fn method_rows(
    dex: &DexFile<'_>,
    class: &ClassDef,
    offset: usize,
    limit: usize,
) -> Result<Vec<Value>> {
    let owner = dex.class_descriptor(class)?;
    class
        .methods()
        .skip(offset)
        .take(limit)
        .map(|m| {
            let r = dex.method(m.method_idx)?;
            ensure!(r.class == owner, "method declaration owner mismatch");
            Ok(
                json!({"method_descriptor":format!("{owner}->{}{}",r.name,r.descriptor),
            "name":r.name,"descriptor":r.descriptor,"access_flags":m.access_flags,
            "has_code":m.code_off!=0}),
            )
        })
        .collect()
}

// RadGuard offsets are UTF-8 bytes. Translate both endpoints in a single
// forward sweep, including references sharing a boundary.
fn normalize_links(source: &str, links: &mut [MemberReference]) -> Result<()> {
    let mut offsets: BTreeMap<usize, usize> = links
        .iter()
        .flat_map(|r| [(r.start, 0), (r.end, 0)])
        .collect();
    let (mut byte, mut chars) = (0, 0);
    for (&next, pos) in &mut offsets {
        chars += source
            .get(byte..next)
            .context("invalid source token boundary")?
            .chars()
            .count();
        *pos = chars;
        byte = next;
    }
    for r in links.iter_mut() {
        ensure!(r.start <= r.end, "invalid source token span");
        r.start = offsets[&r.start];
        r.end = offsets[&r.end];
    }
    links.sort_by_key(|r| r.start);
    Ok(())
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum SourceMode {
    Physical,
    Project,
    Companions,
    Enclosing,
    Nested,
    Inline,
    Kotlin,
}

impl SourceMode {
    pub fn select(
        language: Option<&str>,
        nested: bool,
        inline: bool,
        enclosing: bool,
        member_classes: bool,
    ) -> Result<Self> {
        match language.unwrap_or("java") {
            "java" if (enclosing || member_classes) && inline => {
                anyhow::bail!("include_enclosing / nested_classes and inline_anonymous are separate Java layouts")
            }
            "java" if member_classes => Ok(Self::Nested),
            "java" if enclosing => Ok(Self::Enclosing),
            "java" if inline => Ok(Self::Inline),
            "java" if nested => Ok(Self::Companions),
            "java" => Ok(Self::Physical),
            "kotlin" if !nested && !inline && !enclosing && !member_classes => Ok(Self::Kotlin),
            "kotlin" => anyhow::bail!("Kotlin rendering requires a single physical class"),
            _ => anyhow::bail!("source_language must be java or kotlin"),
        }
    }
}

pub struct Rendered {
    mode: SourceMode,
    owner: String,
    method: Option<String>,
    header: Value,
    pub(crate) source: String,
    links: Vec<MemberReference>,
    total: usize,
    cursor: (usize, usize),
}

impl Rendered {
    fn page(&mut self, offset: usize, limit: usize) -> Result<Value> {
        ensure!(offset <= self.total && limit > 0, "invalid source page");
        let (start, byte) = if offset >= self.cursor.0 {
            self.cursor
        } else {
            (0, 0)
        };
        let text: String = self.source[byte..]
            .chars()
            .skip(offset - start)
            .take(limit)
            .collect();
        let end = offset + text.chars().count();
        if start == offset {
            self.cursor = (end, byte + text.len());
        }
        let mut out = self.header.clone();
        out["source"] = Value::String(text);
        out["offset"] = json!(offset);
        let first = self.links.partition_point(|r| r.start < offset);
        let last = self.links.partition_point(|r| r.start < end);
        out["member_references"]=Value::Array(self.links[first..last].iter().map(|r|{
            let kind=match r.kind {MemberKind::Method=>"method",MemberKind::Field=>"field"};
            json!({"start":r.start,"end":r.end,"kind":kind,"declaring_class":r.class,
                "name":r.name,"descriptor":r.descriptor,"declaration":r.declaration,"synthetic":r.synthetic})
        }).collect());
        out["next_offset"] = json!((end < self.total).then_some(end));
        Ok(out)
    }
}

#[cfg(target_os = "linux")]
fn pipeline_fits(limit: u64, used: u64, total: u64, adjacent: u64) -> bool {
    // A scheduling heuristic, not an upper bound on parsed object sizes.
    // Keep tight inherited worker budgets on the single-input path.
    limit >= crate::runtime::DEFAULT_WORKER_BYTES
        && limit.saturating_sub(used) > total.saturating_add(adjacent.saturating_mul(4))
}

impl Artifact {
    pub fn select_method(
        &mut self,
        exact: Option<&str>,
        class: Option<&str>,
        name: Option<&str>,
        descriptor: Option<&str>,
    ) -> Result<String> {
        // Existing exact lookups already verify the declaration in their own DEX pass.
        if let Some(exact) = exact {
            return exact_method(exact, class, name, descriptor);
        }
        let owner =
            class_descriptor(class.context("class_name required without method_descriptor")?)?;
        let name = name
            .filter(|s| !s.is_empty())
            .context("method_name required without method_descriptor")?;
        let declarations = self.declarations(&owner)?;
        choose_method(&owner, name, descriptor, declarations.prototypes(name))
    }

    #[cfg(target_os = "linux")]
    fn pipeline_headroom(&self) -> Option<bool> {
        if self.entries.len() < 2
            || self.logical_headers.iter().any(Option::is_some)
            || std::thread::available_parallelism().ok()?.get() < 2
        {
            return Some(false);
        }
        let (limit, used) = crate::runtime::address_space()?;
        let total = self
            .entries
            .iter()
            .try_fold(0u64, |n, e| n.checked_add(e.2))?;
        let peak = self
            .entries
            .windows(2)
            .map(|pair| pair[0].2.saturating_add(pair[1].2))
            .max()?;
        Some(pipeline_fits(limit, used, total, peak))
    }

    pub fn directory(&mut self) -> Result<&std::sync::Arc<Directory>> {
        ensure!(!self.entries.is_empty(), "no direct DEX entries");
        if self.classes.get().is_none() {
            #[cfg(target_os = "linux")]
            let pipeline = self.pipeline_headroom().unwrap_or(false);
            #[cfg(not(target_os = "linux"))]
            let pipeline = false;
            let inputs = (0..self.entries.len()).map(|i| self.bytes(i));
            let dir = Directory::read(inputs, pipeline)?;
            self.classes.set(dir.into()).unwrap();
        }
        Ok(self.classes.get().unwrap())
    }
    pub fn list(
        &mut self,
        prefix: &str,
        query: Option<&str>,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let directory = self.directory()?.clone();
        let matches = directory.matching(prefix);
        if let Some(query) = query.filter(|q| !q.is_empty()) {
            let query = query.replace('.', "/").to_lowercase();
            let mut total = 0usize;
            let mut rows = Vec::new();
            for (name, index) in matches {
                if name.to_lowercase().contains(&query) {
                    if total >= offset && rows.len() < limit {
                        rows.push(json!({"class_name":name,"dex_entry":self.entries[*index].0}));
                    }
                    total += 1;
                }
            }
            let end = offset + rows.len();
            return Ok(
                json!({"items":rows,"total":total,"next_offset":(end<total).then_some(end),"sha256":self.digest}),
            );
        }
        let count = matches.len();
        let rows: Vec<_> = matches
            .iter()
            .skip(offset)
            .take(limit)
            .map(|(name, index)| json!({"class_name":name,"dex_entry":self.entries[*index].0}))
            .collect();
        let end = offset + rows.len();
        Ok(
            json!({"items":rows,"total":count,"next_offset":(end<count).then_some(end),"sha256":self.digest}),
        )
    }
    pub fn methods(&mut self, name: &str, offset: usize, limit: usize) -> Result<Value> {
        ensure!(limit > 0, "limit must be positive");
        let index = *self.directory()?.get(name).context("class not found")?;
        let bytes = self.bytes(index)?;
        let dex = DexFile::parse(&bytes)?;
        let class = dex.class(name).context("class not found")?;
        let total = class.direct_methods.len() + class.virtual_methods.len();
        let rows = method_rows(&dex, class, offset, limit)?;
        let end = offset + rows.len();
        Ok(
            json!({"class_name":name,"dex_entry":self.entries[index].0,"sha256":self.digest,
            "items":rows,"total":total,"offset":offset,"next_offset":(end<total).then_some(end)}),
        )
    }

    pub fn hierarchy(&mut self, name: &str) -> Result<Value> {
        let dir = self.directory()?.clone();
        let root = *dir.get(name).context("class not found")?;
        let mut pending = VecDeque::from([(root, name.to_owned(), 0usize)]);
        let mut seen = BTreeSet::from([name.to_owned()]);
        let mut external = BTreeSet::new();
        let mut edges = vec![];
        // Keep at most one DEX parser alive while traversing reachable declarations.
        while let Some(&(index, _, _)) = pending.front() {
            let bytes = self.bytes(index)?;
            let dex = DexFile::parse(&bytes)?;
            while pending.front().is_some_and(|item| item.0 == index) {
                let (_, owner, depth) = pending.pop_front().unwrap();
                let class = dex.class(&owner).context("missing indexed class")?;
                let interface = class.access_flags & 0x200 != 0;
                let relation = if interface {
                    "superinterface"
                } else {
                    "implemented_interface"
                };
                let superclass = dex
                    .class_superclass(class)?
                    .into_iter()
                    .map(|s| ("superclass", s));
                let interfaces = dex
                    .class_interfaces(class)?
                    .into_iter()
                    .map(|s| (relation, s));
                for (relation, target) in superclass.chain(interfaces) {
                    let entry = dir.get(target).copied();
                    if let Some(i) = entry {
                        if seen.insert(target.to_owned()) {
                            pending.push_back((i, target.to_owned(), depth + 1));
                        }
                    } else {
                        external.insert(target.to_owned());
                    }
                    edges.push(json!({"from":owner,"to":target,"relation":relation,"depth":depth+1,
                        "dex_entry":self.entries[index].0,"target_dex_entry":entry.map(|i|&self.entries[i].0),
                        "definition_resolution":if entry.is_some(){"supplied"}else{"external"}}));
                }
            }
        }
        Ok(
            json!({"class_name":name,"dex_entry":self.entries[root].0,"sha256":self.digest,
            "items":edges,"external_types":external,"total":edges.len()}),
        )
    }

    pub fn inspect(
        &mut self,
        name: &str,
        method: Option<&str>,
        page: Option<(usize, usize)>,
    ) -> Result<Value> {
        self.inspect_source(name, method, page, SourceMode::Physical)
    }

    pub fn inspect_source(
        &mut self,
        name: &str,
        method: Option<&str>,
        page: Option<(usize, usize)>,
        mode: SourceMode,
    ) -> Result<Value> {
        ensure!(
            mode == SourceMode::Physical || method.is_none(),
            "selected rendering mode requires a whole class"
        );
        if let (Some((offset, limit)), Some(cached)) = (page, self.source.as_mut()) {
            if cached.owner == name && cached.method.as_deref() == method && cached.mode == mode {
                return cached.page(offset, limit);
            }
        }
        let requested = name;
        let root = if matches!(mode, SourceMode::Enclosing | SourceMode::Nested) {
            Some(source_unit::outermost(self, requested)?)
        } else {
            None
        };
        let name = root.as_deref().unwrap_or(requested);
        let index = *self.directory()?.get(name).context("class not found")?;
        let bytes = self.bytes(index)?;
        let engine = Decompiler::parse(&bytes)?
            .with_nested_classes((mode == SourceMode::Nested).then_some(name));
        let engine = if mode == SourceMode::Project {
            let constructors = self.dex_symbols.constructors(index, engine.dex())?;
            engine.with_project_constructors(constructors)
        } else {
            engine
        };
        let engine = if page.is_some() && mode != SourceMode::Kotlin {
            let directory = self.directory()?.clone();
            let mut roots = vec![name];
            if matches!(
                mode,
                SourceMode::Companions | SourceMode::Enclosing | SourceMode::Nested | SourceMode::Inline
            ) {
                let prefix = format!("{}$", name.trim_end_matches(';'));
                roots.extend(directory.matching(&prefix).iter().filter_map(|(s, i)| {
                    (*i == index && !s[prefix.len()..].contains('/')).then_some(s.as_str())
                }));
            }
            source_unit::resolve_dependencies(self, index, engine, &roots, method)?
        } else {
            engine
        };
        let dex = engine.dex();
        let class = dex.class(name).context("class not found")?;
        let mut out =
            json!({"class_name":name,"dex_entry":self.entries[index].0,"sha256":self.digest});
        out["origin"] = source_unit::origin(dex, class)?;
        if method.is_none() && mode != SourceMode::Kotlin && engine.recovers_enum(class) {
            out["origin"]["enum_form"] = json!("declaration");
        }
        if let Some((offset, limit)) = page {
            ensure!(limit > 0, "limit must be positive");
            let mut rendered = if mode == SourceMode::Kotlin {
                crate::kotlin::render(dex, class)?
            } else if let Some(selector) = method {
                let mut selected = None;
                for m in class.methods() {
                    let r = dex.method(m.method_idx)?;
                    if format!("{name}->{}{}", r.name, r.descriptor) == selector {
                        ensure!(selected.replace(m).is_none(), "duplicate declaration");
                    }
                }
                out["method_descriptor"] = json!(selector);
                engine.render_method(class, selected.context("method not found")?)?
            } else if mode == SourceMode::Project {
                let body = name.strip_prefix('L').and_then(|s| s.strip_suffix(';'))
                    .context("invalid project descriptor")?;
                out["project"] = json!({
                    "descriptor":name,
                    "java_name":radguard::types::project_class_name(body),
                    "unnamed_package":radguard::types::PROJECT_PACKAGE,
                });
                radguard::types::with_project_names(|| engine.decompile_class(name))?
                    .context("source unavailable")?
            } else if mode != SourceMode::Physical {
                engine.render_unit_root(class)?
            } else {
                engine
                    .decompile_class(name)?
                    .context("source unavailable")?
            };
            if mode == SourceMode::Inline {
                out["source_unit"] =
                    source_unit::inline(self, name, index, &engine, &mut rendered)?;
            } else if matches!(mode, SourceMode::Companions | SourceMode::Enclosing | SourceMode::Nested) {
                out["source_unit"] = source_unit::assemble(
                    self, name, index, &engine, &mut rendered, mode == SourceMode::Nested,
                )?;
                // A private accessor may already have been projected assuming
                // nestmate access. Never leak that projection into flat Java.
                if mode == SourceMode::Nested
                    && out["source_unit"]["layout"] != "nested_classes"
                    && out["source_unit"]["members"].as_array().is_some_and(|m| m.len() > 1)
                {
                    let fallback = self.inspect_source(requested, None, page, SourceMode::Enclosing)?;
                    if let Some(cached) = self.source.as_mut() {
                        cached.mode = SourceMode::Nested;
                    }
                    return Ok(fallback);
                }
                if mode != SourceMode::Companions {
                    let selected = out["source_unit"]["members"]
                        .as_array()
                        .and_then(|members| {
                            members.iter().position(|m| m["class_name"] == requested)
                        })
                        .context("requested class not in verified enclosing chain")?;
                    out["requested_class"] = json!(requested);
                    out["source_unit"]["selected_member"] = json!(selected);
                }
            }
            out["projections"] = json!(rendered.projections);
            let source = rendered.source;
            let mut links = rendered.member_references;
            normalize_links(&source, &mut links)?;
            out["span_unit"] = json!("unicode_code_points");
            out["reference_semantics"] = json!("decompiler_token_links_not_instruction_xrefs");
            let total = source.chars().count();
            out["source_sha256"] = json!(format!("{:x}", Sha256::digest(source.as_bytes())));
            out["format"] = if mode == SourceMode::Kotlin {
                json!("kotlin")
            } else {
                json!("java_like_pseudocode")
            };
            out["page_unit"] = json!("unicode_code_points");
            out["total"] = json!(total);
            return self
                .source
                .insert(Rendered {
                    mode,
                    owner: requested.to_owned(),
                    method: method.map(str::to_owned),
                    header: out,
                    links,
                    source,
                    total,
                    cursor: (0, 0),
                })
                .page(offset, limit);
        } else {
            let mut fields = vec![];
            for f in class.fields() {
                let r = dex.field(f.field_idx)?;
                ensure!(r.class == name, "field declaration owner mismatch");
                fields.push(
                    json!({"field_descriptor":format!("{name}->{}:{}",r.name,r.ty),
                    "name":r.name,"type":r.ty,"access_flags":f.access_flags,
                    "storage":if f.access_flags & 8!=0{"static"}else{"instance"}}),
                );
            }
            out["access_flags"] = json!(class.access_flags);
            out["fields"] = Value::Array(fields);
            out["methods"] = Value::Array(method_rows(dex, class, 0, usize::MAX)?);
            out["superclass"] = json!(dex.class_superclass(class)?);
            out["interfaces"] = json!(dex.class_interfaces(class)?);
        }
        Ok(out)
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn canonical_class_forms() {
        for input in ["pkg.甲$A B", "pkg/甲$A B", "Lpkg/甲$A B;"] {
            assert_eq!(class_descriptor(input).unwrap(), "Lpkg/甲$A B;");
        }
        assert_eq!(class_descriptor("List").unwrap(), "LList;");
        for input in [
            "",
            " ",
            "L;",
            "[LFoo;",
            "pkg.Foo;",
            "a..b",
            "/foo",
            "x.y/z",
            "Lx;->f()V",
        ] {
            assert!(class_descriptor(input).is_err(), "{input}");
        }
    }

    #[test]
    fn exact_method_preserves_legacy_class_and_rejects_conflicts() {
        let exact = "Lpkg/A;-><init>(Lpkg/A B;)V";
        assert_eq!(
            exact_method(exact, Some("pkg.A"), None, None).unwrap(),
            exact
        );
        assert!(exact_method(exact, Some("pkg.B"), None, None).is_err());
        assert!(exact_method(exact, None, Some("f"), None).is_err());
        assert!(exact_method(exact, None, None, Some("()V")).is_err());
        assert!(exact_method("pkg.A->f()V", None, None, None).is_err());
    }

    #[test]
    fn method_selection_preserves_all_overloads_including_bridges() {
        let choices = ["()V", "(I)Z", "()Ljava/lang/Object;"];
        let err = choose_method("LA;", "f", None, choices)
            .unwrap_err()
            .to_string();
        for proto in choices {
            let expected = format!("LA;->f{proto}");
            assert!(err.contains(&expected));
            assert_eq!(
                choose_method("LA;", "f", Some(proto), choices).unwrap(),
                expected
            );
        }
        assert_eq!(
            choose_method("LA;", "f", None, ["()V"]).unwrap(),
            "LA;->f()V"
        );
        assert!(choose_method("LA;", "f", Some("()I"), choices).is_err());
        assert!(choose_method("LA;", "f", None, []).is_err());
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn pipeline_defers_to_constrained_address_space() {
        let default = crate::runtime::DEFAULT_WORKER_BYTES;
        assert!(pipeline_fits(default, 0, 4096, 2048));
        assert!(!pipeline_fits(default / 2, 0, 4096, 2048));
        assert!(!pipeline_fits(default, default - 8192, 4096, 2048));
        assert!(!pipeline_fits(default, 0, u64::MAX, u64::MAX));
    }

    #[test]
    fn pipeline_preserves_first_failure_and_bounds_lookahead() {
        let mut results = Vec::new();
        for pipeline in [false, true] {
            let mut reads = 0;
            let inputs = (0..10).map(|i| {
                reads += 1;
                if i == 0 {
                    Ok(vec![0; 4])
                } else {
                    anyhow::bail!("later read failure")
                }
            });
            results.push(Directory::read(inputs, pipeline).unwrap_err().to_string());
            assert!(reads <= 2);
        }
        assert_eq!(results[0], results[1]);
        assert_ne!(results[0], "later read failure");
    }

    #[test]
    fn pipeline_stops_at_first_read_error() {
        let mut reads = 0;
        let inputs = (0..10).map(|_| {
            reads += 1;
            anyhow::bail!("failed reading entry")
        });
        let err = Directory::read(inputs, true).unwrap_err();
        assert_eq!(err.to_string(), "failed reading entry");
        assert_eq!(reads, 1);
    }

    #[test]
    fn local_adapter_rejects_other_dex_and_reflection_names() {
        let mut index = BTreeMap::new();
        let a = "Lpkg/Owner$$ExternalSyntheticLambda0;";
        let b = "Lpkg/-$$Lambda$Owner$old;";
        Directory::index_adapters(&mut index, 0, &[a.into(), b.into(), "Lpkg/Ordinary;".into()]);
        assert_eq!(index.len(), 2);
        assert_eq!(index[a], Some(0));
        Directory::index_adapters(&mut index, 1, &[format!("[{a}"), "pkg.-$$Lambda$Owner$old".into()]);
        Directory::index_adapters(&mut index, 0, &[a.into(), b.into()]);
        assert_eq!(index[a], None);
        assert_eq!(index[b], None);
    }

    #[test]
    fn prefix_boundaries_and_duplicate_owners() {
        let dir = super::Directory::build(vec![
            ("L甲Z;".into(), 1),
            ("LA;".into(), 0),
            ("L甲;".into(), 2),
            ("L乙;".into(), 3),
        ])
        .unwrap();
        assert_eq!(dir.matching("L甲").len(), 2);
        assert_eq!(dir.matching("L甲;")[0].1, 2);
        assert_eq!(dir.matching("").len(), 4);
        assert!(dir.matching("L丙").is_empty());
        assert!(dir.matching("Z").is_empty());
        assert!(super::Directory::build(vec![("LB;".into(), 0), ("LB;".into(), 1)]).is_err());
    }
    #[test]
    fn canonical_prototype_keeps_identifier_spaces() {
        assert_eq!(
            radguard::types::split_method_descriptor("([[Lpkg/A B;JZ)V"),
            Some((vec!["[[Lpkg/A B;", "J", "Z"], "V"))
        );
    }
    use super::*;

    fn link(start: usize, end: usize) -> MemberReference {
        MemberReference {
            start,
            end,
            kind: MemberKind::Method,
            class: "Ldemo/Test;".into(),
            name: "run".into(),
            descriptor: "()V".into(),
            declaration: true,
            synthetic: false,
        }
    }

    #[test]
    fn token_offsets_are_global_and_emitted_once_across_pages() {
        let source = "\u{1d400}run\u{e9}".to_string();
        let mut links = vec![link(4, 7)];
        normalize_links(&source, &mut links).unwrap();
        let mut doc = Rendered {
            mode: SourceMode::Physical,
            owner: "Ldemo/Test;".into(),
            method: None,
            header: json!({}),
            source,
            links,
            total: 5,
            cursor: (0, 0),
        };
        let page = doc.page(0, 2).unwrap();
        assert_eq!(page["member_references"][0]["start"], 1);
        assert_eq!(page["member_references"][0]["end"], 4);
        let tail = doc.page(2, 3).unwrap();
        assert_eq!(tail["source"], "un\u{e9}");
        assert_eq!(tail["member_references"], json!([]));
        assert_eq!(doc.page(1, 3).unwrap()["source"], "run");
    }

    #[test]
    fn invalid_token_boundaries_are_rejected() {
        assert!(normalize_links("\u{e9}", &mut [link(1, 2)]).is_err());
        assert!(normalize_links("abc", &mut [link(2, 1)]).is_err());
    }
}

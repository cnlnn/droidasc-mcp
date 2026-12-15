use super::*;
use radguard::dex::EncodedValue;
use radguard::writer::SourceOutput;
#[path = "inline_anonymous.rs"]
mod inline_anonymous;
#[path = "nested_classes.rs"]
mod nested_classes;

#[path = "source_dependencies.rs"]
mod dependencies;
pub(super) use dependencies::resolve as resolve_dependencies;

pub(super) fn inline(
    a: &mut Artifact,
    root: &str,
    primary: usize,
    engine: &Decompiler<'_>,
    output: &mut SourceOutput,
) -> Result<Value> {
    let root_end = output.source.len();
    let mut unit = assemble(a, root, primary, engine, output, false)?;
    if let Some((rewritten, start, end, constructor)) =
        inline_anonymous::rewrite(engine.dex(), root, root_end, output, &unit)
    {
        *output = rewritten;
        unit["layout"] = json!("inline_anonymous");
        unit["members"][0]["end"] = json!(output.source.chars().count());
        let member = &mut unit["members"][1];
        member["start"] = json!(start);
        member["end"] = json!(end);
        member["inlined_constructor"] = json!(constructor);
    }
    Ok(unit)
}

pub(super) fn origin(dex: &DexFile<'_>, class: &ClassDef) -> Result<Value> {
    let lowered_enum = class.access_flags & 0x4000 != 0;
    let mut out = json!({"source_file":class.source_file_idx.map(|i|dex.string(i)).transpose()?});
    for annotation in dex.class_annotations(class)? {
        let ty = dex.type_descriptor(annotation.type_idx)?;
        if ty == "Lkotlin/Metadata;" {
            out["kotlin_metadata"] = json!({});
        }
        for element in annotation.elements {
            let key = dex.string(element.name_idx)?;
            match (ty, key, element.value) {
                ("Ldalvik/annotation/EnclosingClass;", "value", EncodedValue::Type(i)) => {
                    out["enclosing_class"] = json!(dex.type_descriptor(i)?);
                }
                ("Ldalvik/annotation/EnclosingMethod;", "value", EncodedValue::Method(i)) => {
                    let m = dex.method(i)?;
                    out["enclosing_class"] = json!(m.class);
                    out["enclosing_method"] =
                        json!(format!("{}->{}{}", m.class, m.name, m.descriptor));
                }
                ("Ldalvik/annotation/InnerClass;", "name", EncodedValue::Null) => {
                    out["anonymous"] = json!(true);
                }
                ("Ldalvik/annotation/InnerClass;", "accessFlags", EncodedValue::Int(flags)) => {
                    out["inner_access_flags"] = json!(flags);
                }
                ("Ldalvik/annotation/InnerClass;", "name", EncodedValue::String(i)) => {
                    out["anonymous"] = json!(false);
                    out["inner_name"] = json!(dex.string(i)?);
                }
                ("Lkotlin/Metadata;", "k", EncodedValue::Int(kind)) => {
                    out["kotlin_metadata"]["kind"] = json!(kind)
                }
                ("Lkotlin/Metadata;", "mv", EncodedValue::Array(values)) => {
                    let version = values
                        .into_iter()
                        .map(|v| match v {
                            EncodedValue::Int(n) => Some(n),
                            _ => None,
                        })
                        .collect::<Option<Vec<_>>>();
                    out["kotlin_metadata"]["version"] = json!(version);
                }
                _ => {}
            }
        }
    }
    if lowered_enum {
        out["enum_form"] = json!("lowered_class");
    }
    Ok(out)
}

// Desugared lambdas often have no EnclosingClass. Require evidence in
// both directions: the host constructs this exact prototype, and the SAM
// calls a declared synthetic method on that host. Never infer from '$' alone.
fn calls(
    dex: &DexFile<'_>,
    method: &radguard::dex::EncodedMethod,
) -> Result<Vec<(String, String, String)>> {
    let mut targets = Vec::new();
    for_each_call(dex, method, |owner, name, proto, _, _| {
        targets.push((owner.into(), name.into(), proto.into()));
    })?;
    Ok(targets)
}

fn for_each_call(
    dex: &DexFile<'_>,
    method: &radguard::dex::EncodedMethod,
    mut visit: impl FnMut(&str, &str, &str, bool, bool),
) -> Result<()> {
    if let Some(body) = dex.code(method)? {
        // A library-specific catch may outlive the callee's DEX Throws
        // metadata. Resolve only guarded virtual/interface call sites.
        let typed: BTreeSet<_> = body.handlers.iter().filter(|h| h.catch_all_addr.is_none()
            && h.handlers.iter().any(|(ty,_)| dex.type_descriptor(*ty).is_ok_and(|t|
                !t.starts_with("Ljava/") && !t.starts_with("Landroid/"))))
            .map(|h| h.offset).collect();
        for op in body.decode()? {
            if !matches!(op.opcode, 0x6e..=0x72 | 0x74..=0x78) {continue}
            let call=op.invocation()?;
            let m = dex.method(call.index)?;
            let guarded = !typed.is_empty() && matches!(call.opcode,0x6e|0x72) && {
                let pc=op.offset/2;
                let count=body.tries.partition_point(|t|t.start_addr<=pc);
                count!=0 && body.tries.get(count-1).is_some_and(|t|
                    pc-t.start_addr<u32::from(t.insn_count) && typed.contains(&u32::from(t.handler_off)))
            };
            let static_or_init = matches!(op.opcode, 0x71 | 0x77) || m.name == "<init>";
            visit(m.class, m.name, m.descriptor, guarded, static_or_init);
        }
    }
    Ok(())
}

#[derive(Default)]
struct LambdaOwner {
    constructors: BTreeMap<String, BTreeSet<String>>,
    callbacks: BTreeSet<(String, String, String)>,
}

fn legacy_lambda_prefix(root: &str) -> String {
    let body = root.trim_end_matches(';').strip_prefix('L').unwrap_or(root);
    let split = body.rfind('/').map_or(0, |i| i + 1);
    format!("L{}-$$Lambda${}$", &body[..split], &body[split..])
}

impl LambdaOwner {
    fn read(dex: &DexFile<'_>, root: &str) -> Result<Self> {
        let mut owner = Self::default();
        let prefix = format!("{}$$ExternalSyntheticLambda", root.trim_end_matches(';'));
        let legacy = legacy_lambda_prefix(root);
        for method in dex.class(root).context("missing host")?.methods() {
            let m = dex.method(method.method_idx)?;
            if method.access_flags & 0x1000 != 0 {
                owner
                    .callbacks
                    .insert((root.into(), m.name.into(), m.descriptor.into()));
            }
            for (target, name, proto) in calls(dex, method)? {
                if name == "<init>"
                    && [prefix.as_str(), legacy.as_str()].iter().any(|&p| {
                        target
                            .strip_prefix(p)
                            .is_some_and(|tail| !tail.contains('/'))
                    })
                {
                    owner.constructors.entry(target).or_default().insert(proto);
                }
            }
        }
        Ok(owner)
    }

    fn owns(&self, dex: &DexFile<'_>, class: &ClassDef, name: &str) -> Result<bool> {
        let Some(constructors) = self.constructors.get(name) else {
            return Ok(false);
        };
        let ([ctor], [sam]) = (
            class.direct_methods.as_slice(),
            class.virtual_methods.as_slice(),
        ) else {
            return Ok(false);
        };
        let init = dex.method(ctor.method_idx)?;
        if class.access_flags & 0x1010 != 0x1010
            || class.interfaces.len() != 1
            || dex.class_superclass(class)? != Some("Ljava/lang/Object;")
            || init.name != "<init>"
            || !constructors.contains(init.descriptor)
            || !class.static_fields.is_empty()
            || class
                .instance_fields
                .iter()
                .any(|f| f.access_flags & 0x10 == 0)
        {
            return Ok(false);
        }
        Ok(calls(dex, sam)?
            .iter()
            .any(|target| self.callbacks.contains(target)))
    }
}

fn host_evidence(dex: &DexFile<'_>, directory: &Directory, name: &str) -> Result<LambdaOwner> {
    let prefix = format!("{}$$ExternalSyntheticLambda", name.trim_end_matches(';'));
    if directory.matching(&prefix).is_empty()
        && directory.matching(&legacy_lambda_prefix(name)).is_empty()
    {
        return Ok(LambdaOwner::default());
    }
    LambdaOwner::read(dex, name)
}

pub(super) fn outermost(a: &mut Artifact, requested: &str) -> Result<String> {
    let directory = a.directory()?.clone();
    let mut name = requested.to_owned();
    let mut seen = BTreeSet::new();
    let mut cached = None;
    loop {
        ensure!(seen.insert(name.clone()), "cyclic enclosing metadata");
        let i = *directory.get(&name).context("class not found")?;
        if cached.as_ref().is_none_or(|(entry, _)| *entry != i) {
            cached = Some((i, DexFile::parse_owned(a.bytes(i)?.into())?));
        }
        let dex = &cached.as_ref().context("missing enclosing DEX")?.1;
        let class = dex.class(&name).context("missing indexed class")?;
        if let Some(parent) = origin(dex, class)?["enclosing_class"].as_str() {
            if directory.get(parent).is_none()
                || !name
                    .strip_prefix(parent.trim_end_matches(';'))
                    .is_some_and(|rest| rest.starts_with('$') && !rest.contains('/'))
            {
                return Ok(name);
            }
            name = parent.into();
            continue;
        }
        // Legacy D8 names put the owner after the lambda prefix. Resolve
        // through the referenced method rather than splitting on '$'.
        if class.access_flags & 0x1010 != 0x1010
            || class.virtual_methods.len() != 1
            || !(name.contains("-$$Lambda$") || name.contains("$$ExternalSyntheticLambda"))
        {
            return Ok(name);
        }
        let mut parent = None;
        let candidates = calls(dex, &class.virtual_methods[0])?
            .into_iter()
            .map(|m| m.0)
            .collect::<BTreeSet<_>>();
        for owner in candidates {
            if !(name.starts_with(&legacy_lambda_prefix(&owner))
                || name.starts_with(&format!(
                    "{}$$ExternalSyntheticLambda",
                    owner.trim_end_matches(';')
                )))
            {
                continue;
            }
            let Some(&j) = directory.get(&owner) else {
                continue;
            };
            let other;
            let host = if i == j {
                dex
            } else {
                other = DexFile::parse_owned(a.bytes(j)?.into())?;
                &other
            };
            if LambdaOwner::read(host, &owner)?.owns(dex, class, &name)? {
                ensure!(parent.is_none(), "ambiguous lambda owner");
                parent = Some(owner);
            }
        }
        let Some(owner) = parent else { return Ok(name) };
        name = owner;
    }
}

// Binary names do not sort in enclosing order: '$' precedes the final ';'.
// Emit each host before its children and ignore disconnected metadata chains.
fn enclosing_order(root: &str, parts: &BTreeMap<String, (Value, SourceOutput)>) -> Vec<String> {
    let mut children = BTreeMap::<&str, Vec<&str>>::new();
    for (name, (info, _)) in parts {
        if let Some(parent) = info["enclosing_class"].as_str() {
            children.entry(parent).or_default().push(name);
        }
    }
    let mut order = vec![root.to_owned()];
    let mut i = 0;
    while i < order.len() {
        if let Some(names) = children.remove(order[i].as_str()) {
            order.extend(names.into_iter().map(str::to_owned));
        }
        i += 1;
    }
    order
}

pub(super) fn assemble(
    a: &mut Artifact,
    root: &str,
    primary: usize,
    engine: &Decompiler<'_>,
    output: &mut SourceOutput,
    nested: bool,
) -> Result<Value> {
    let directory = a.directory()?.clone();
    let prefix = format!("{}$", root.trim_end_matches(';'));
    let mut by_entry: BTreeMap<usize, Vec<&str>> = BTreeMap::new();
    for (name, i) in directory.matching(&prefix) {
        if !name[prefix.len()..].contains('/') {
            by_entry.entry(*i).or_default().push(name);
        }
    }
    let mut parts = BTreeMap::new();
    let mut hosts = BTreeMap::from([(
        root.to_owned(),
        host_evidence(engine.dex(), &directory, root)?,
    )]);
    for (index, names) in by_entry {
        let bytes;
        let additional;
        let renderer = if index == primary {
            engine
        } else {
            bytes = a.bytes(index)?;
            additional = resolve_dependencies(a, index, Decompiler::parse(&bytes)?, &names, None)?
                .with_nested_classes(nested.then_some(root));
            &additional
        };
        let dex = renderer.dex();
        for name in names {
            let class = dex.class(name).context("missing indexed class")?;
            let mut info = origin(dex, class)?;
            let Some(owner) = info["enclosing_class"].as_str() else {
                continue;
            };
            if !name
                .strip_prefix(owner.trim_end_matches(';'))
                .is_some_and(|s| s.starts_with('$'))
            {
                continue;
            }
            hosts.insert(name.to_owned(), host_evidence(dex, &directory, name)?);
            info["class_name"] = json!(name);
            info["dex_entry"] = json!(a.entries[index].0);
            if nested {
                nested_classes::capture_evidence(dex, class, &mut info);
            }
            parts.insert(name.to_owned(), (info, renderer.render_companion(class)?));
        }
    }

    // Restrict both modern and legacy D8 candidates to exact constructors
    // invoked by an annotation-confirmed host (or the requested root).
    let mut targets = BTreeMap::<usize, BTreeMap<&str, Vec<&str>>>::new();
    let owners = enclosing_order(root, &parts);
    for host in &owners {
        for target in hosts[host].constructors.keys() {
            if let Some(&i) = directory.get(target)
                && !parts.contains_key(target)
                && target != root
            {
                targets
                    .entry(i)
                    .or_default()
                    .entry(target)
                    .or_default()
                    .push(host);
            }
        }
    }
    for (index, names) in targets {
        let bytes;
        let additional;
        let renderer = if index == primary {
            engine
        } else {
            bytes = a.bytes(index)?;
            additional = Decompiler::parse(&bytes)?;
            &additional
        };
        let dex = renderer.dex();
        for (name, candidates) in names {
            let class = dex.class(name).context("missing indexed SAM")?;
            let mut info = origin(dex, class)?;
            if info.get("enclosing_class").is_some() {
                continue;
            }
            let mut matches = Vec::new();
            for owner in candidates {
                if hosts[owner].owns(dex, class, name)? {
                    matches.push(owner);
                }
            }
            let [owner] = matches.as_slice() else {
                continue;
            };
            info["class_name"] = json!(name);
            info["dex_entry"] = json!(a.entries[index].0);
            info["enclosing_class"] = json!(owner);
            info["ownership_evidence"] = json!("synthetic_sam_constructor_and_callback");
            parts.insert(name.to_owned(), (info, renderer.render_companion(class)?));
        }
    }
    if nested && let Some((rewritten, unit)) =
        nested_classes::rewrite(root, &a.entries[primary].0, output, &parts)
    {
        *output = rewritten;
        return Ok(unit);
    }
    let mut end = output.source.chars().count();
    let mut members =
        vec![json!({"class_name":root,"dex_entry":a.entries[primary].0,"start":0,"end":end})];
    for name in enclosing_order(root, &parts).into_iter().skip(1) {
        let (mut info, part) = parts.remove(&name).context("missing source companion")?;
        output.source.push('\n');
        end += 1;
        info["start"] = json!(end);
        end += part.source.chars().count();
        info["end"] = json!(end);
        output.append(part);
        members.push(info);
    }
    let ownership = if members
        .iter()
        .any(|m| m.get("ownership_evidence").is_some())
    {
        "enclosing_annotation_or_verified_sam"
    } else {
        "binary_prefix_and_enclosing_annotation"
    };
    Ok(json!({"layout":"package_companions","ownership":ownership,
        "span_unit":"unicode_code_points","members":members}))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hosts_precede_nested_and_legacy_sams() {
        let mut parts = BTreeMap::new();
        for (child, parent) in [
            ("Lp/-$$Lambda$Host$Inner$x;", "Lp/Host$Inner;"),
            ("Lp/Host$Inner$$ExternalSyntheticLambda0;", "Lp/Host$Inner;"),
            ("Lp/Host$Inner;", "Lp/Host;"),
            ("Lp/Host$Missing$Other;", "Lp/Host$Missing;"),
        ] {
            parts.insert(
                child.to_owned(),
                (json!({"enclosing_class":parent}), SourceOutput::default()),
            );
        }
        assert_eq!(
            enclosing_order("Lp/Host;", &parts),
            [
                "Lp/Host;",
                "Lp/Host$Inner;",
                "Lp/-$$Lambda$Host$Inner$x;",
                "Lp/Host$Inner$$ExternalSyntheticLambda0;"
            ]
        );
    }
    #[test]
    fn legacy_lambda_stays_in_host_package() {
        assert_eq!(
            legacy_lambda_prefix("Ldemo/pkg/Owner$Inner;"),
            "Ldemo/pkg/-$$Lambda$Owner$Inner$"
        );
        assert_eq!(legacy_lambda_prefix("LHost;"), "L-$$Lambda$Host$");
    }
}

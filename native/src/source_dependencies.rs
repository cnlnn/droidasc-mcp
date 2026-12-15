//! Group lookups by DEX so handlers, default bridges and callbacks can share a parser.
use super::{Artifact, BTreeMap, BTreeSet, Decompiler, DexFile, Directory, Result, for_each_call};
use radguard::decompiler::{InheritedContracts, PendingSam};

type Signature = (String, String);

#[derive(Default)]
struct ClassNeeds {
    parent_contract: bool,
    delegate_parent: bool,
    hierarchy: bool,
    bridge: bool,
    exact: bool,
    masks: BTreeSet<Signature>,
    guarded: BTreeSet<Signature>,
}

#[derive(Default)]
struct EntryNeeds {
    classes: BTreeMap<String, ClassNeeds>,
    callbacks: Vec<PendingSam>,
}

#[derive(Default)]
struct Requests {
    pending: BTreeMap<usize, EntryNeeds>,
    adapters: BTreeSet<String>,
}

impl Requests {
    fn class(&mut self, entry: usize, name: &str) -> &mut ClassNeeds {
        self.pending
            .entry(entry)
            .or_default()
            .classes
            .entry(name.to_owned())
            .or_default()
    }

    fn collect(
        &mut self,
        dex: &DexFile<'_>,
        directory: &Directory,
        primary: usize,
        root: &str,
        selector: Option<&str>,
    ) -> Result<()> {
        let Some(class) = dex.class(root) else {
            return Ok(());
        };
        if let Some(parent) = dex.class_superclass(class)?
            && let Some(&i) = directory.get(parent)
        {
            if selector.is_none() && i != primary && class.access_flags & 0x4600 == 0 {
                self.class(i, parent).parent_contract = true;
            }
            if selector.is_none_or(|m| m.contains("-><init>("))
                && class
                    .instance_fields
                    .iter()
                    .any(|f| f.access_flags & 0x1058 == 0x1010)
            {
                self.class(i, parent).hierarchy = true;
            }
        }

        for method in class.methods() {
            if let Some(exact) = selector {
                let m = dex.method(method.method_idx)?;
                if exact != format!("{root}->{}{}", m.name, m.descriptor) {
                    continue;
                }
            }
            for_each_call(dex, method, |owner, name, proto, guarded, static_or_init| {
                if name == "<init>" {
                    if proto.ends_with("-IA;)V")
                        && let Some(adapter) = dex.class(owner)
                        && let Ok(Some(parent)) = dex.class_superclass(adapter)
                        && let Some(&i) = directory.get(parent)
                        && i != primary
                    {
                        self.class(i, parent).delegate_parent = true;
                    }
                    if selector.is_none()
                        && owner.contains("$$ExternalSyntheticLambda")
                        && !self.adapters.contains(owner)
                        && let Some(sam) = PendingSam::resolve(dex, root, owner)
                        && let Some(&i) = directory.get(sam.interface())
                    {
                        self.adapters.insert(owner.to_owned());
                        self.pending.entry(i).or_default().callbacks.push(sam);
                    }
                }
                let bridge = radguard::value_bridge::is_candidate(owner, name, proto);
                if (bridge || guarded || static_or_init)
                    && let Some(&i) = directory.get(owner)
                    && (bridge || guarded || i != primary)
                {
                    let request = self.class(i, owner);
                    request.exact |= static_or_init && i != primary;
                    if guarded {
                        request.guarded.insert((name.into(), proto.into()));
                    }
                    if bridge {
                        request.bridge = true;
                        request.hierarchy = true;
                        if name.ends_with("$default") {
                            request.masks.insert((name.into(), proto.into()));
                        }
                    }
                }
            })?;
        }
        Ok(())
    }
}

pub(in super::super) fn resolve<'d>(
    a: &mut Artifact,
    primary: usize,
    engine: Decompiler<'d>,
    roots: &[&str],
    selector: Option<&str>,
) -> Result<Decompiler<'d>> {
    let directory = a.directory()?.clone();
    let dex = engine.dex();
    let mut requests = Requests::default();
    for &root in roots {
        requests.collect(dex, &directory, primary, root, selector)?;
    }

    let mut parents = radguard::constructor::ParentIndex::default();
    let mut contracts = InheritedContracts::default();
    let mut bridges = radguard::value_bridge::Bridges::default();
    let mut seen = BTreeSet::new();
    while let Some((i, mut entry)) = requests.pending.pop_first() {
        let bytes;
        let extra;
        let current = if i == primary {
            dex
        } else {
            bytes = a.bytes(i)?;
            extra = DexFile::parse(&bytes)?;
            &extra
        };
        for sam in entry.callbacks {
            contracts.add_sam(dex, current, sam);
        }
        while let Some((name, needs)) = entry.classes.pop_first() {
            let Some(class) = current.class(&name) else {
                continue;
            };
            for (method, proto) in needs.guarded {
                bridges.record_throws(current, &name, &method, &proto);
            }
            if needs.delegate_parent {
                contracts.record_delegate_parent(current, &name);
            }
            if needs.parent_contract {
                contracts.add(current, &name);
            }
            if needs.bridge {
                bridges.add(current, dex, &name);
                for (method, proto) in needs.masks {
                    bridges.add_mask_call(current, &name, &method, &proto);
                }
            } else if needs.exact {
                bridges.collect_exact(current, &name);
            }

            // Only the constructor proof traverses ancestors. A missing
            // framework class is not permission to reorder stores past super.
            if !needs.hierarchy || !seen.insert(name.clone()) {
                continue;
            }
            parents.add(current, &name);
            if let Some(parent) = current.class_superclass(class)?
                && !seen.contains(parent)
                && let Some(&j) = directory.get(parent)
            {
                if i == j {
                    entry.classes.entry(parent.into()).or_default().hierarchy = true;
                } else {
                    requests.class(j, parent).hierarchy = true;
                }
            }
        }
    }
    let engine = if let Some(local) = directory.local_adapters.get(&primary)
        && roots.iter().any(|name| local.contains(name))
    {
        engine.with_adapter_evidence(local, a.entries.len() == 1)
    } else {
        engine
    };
    Ok(engine
        .with_parent_evidence(parents)
        .with_bridges(bridges)
        .with_inherited_contracts(contracts))
}

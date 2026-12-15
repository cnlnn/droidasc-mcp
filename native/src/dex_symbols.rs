//! Lazy declaration index. Each key is the physical DEX owner, never the
//! projected Java name. No bytecode or per-DEX string index escapes a read.
use crate::{artifact::Artifact, storage};
use anyhow::{Context, Result, ensure};
use radguard::{Decompiler, DexFile, constructor::ProjectConstructors, dex::EncodedAnnotation};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::Arc,
};

struct Member {
    name: String,
    descriptor: String,
    flags: u32,
    signature: Option<String>,
}

pub struct Declarations {
    flags: u32,
    parent: Option<String>,
    interfaces: Vec<String>,
    signature: Option<String>,
    fields: Vec<Member>,
    methods: Vec<Member>,
}

fn signature(dex: &DexFile<'_>, list: Option<&Vec<EncodedAnnotation>>) -> Option<String> {
    Decompiler::signature_string(dex, list?)
}

impl Declarations {
    fn read(dex: &DexFile<'_>, owner: &str) -> Result<Self> {
        let class = dex.class(owner).context("class not found")?;
        let methods = dex.method_annotations(class)?;
        let fields = dex.field_annotations(class)?;
        let mut result = Self {
            flags: class.access_flags,
            parent: dex.class_superclass(class)?.map(str::to_owned),
            interfaces: dex
                .class_interfaces(class)?
                .into_iter()
                .map(str::to_owned)
                .collect(),
            signature: Decompiler::signature_string(dex, &dex.class_annotations(class)?),
            fields: Vec::new(),
            methods: Vec::new(),
        };
        for m in class.methods() {
            let r = dex.method(m.method_idx)?;
            ensure!(r.class == owner, "method declaration owner mismatch");
            result.methods.push(Member {
                name: r.name.into(),
                descriptor: r.descriptor.into(),
                flags: m.access_flags,
                signature: signature(dex, methods.get(&m.method_idx)),
            });
        }
        for f in class.fields() {
            let r = dex.field(f.field_idx)?;
            ensure!(r.class == owner, "field declaration owner mismatch");
            result.fields.push(Member {
                name: r.name.into(),
                descriptor: r.ty.into(),
                flags: f.access_flags,
                signature: signature(dex, fields.get(&f.field_idx)),
            });
        }
        Ok(result)
    }

    fn bytes(&self) -> usize {
        size_of::<Self>()
            + self.parent.as_ref().map_or(0, String::capacity)
            + self.signature.as_ref().map_or(0, String::capacity)
            + self.interfaces.capacity() * size_of::<String>()
            + self.interfaces.iter().map(String::capacity).sum::<usize>()
            + (self.fields.capacity() + self.methods.capacity()) * size_of::<Member>()
            + self
                .fields
                .iter()
                .chain(&self.methods)
                .map(|m| {
                    m.name.capacity()
                        + m.descriptor.capacity()
                        + m.signature.as_ref().map_or(0, String::capacity)
                })
                .sum::<usize>()
    }

    pub fn prototypes(&self, name: &str) -> Vec<&str> {
        self.methods
            .iter()
            .filter(|m| m.name == name)
            .map(|m| m.descriptor.as_str())
            .collect()
    }

    fn evidence(&self, owner: &str, dir: &crate::dex::Directory) -> Value {
        let mut unnamed = BTreeSet::new();
        let mut consider = |ty: &str| {
            let t = ty.trim_start_matches('[');
            if owner.contains('/') && t.starts_with('L') && !t.contains('/') && dir.get(t).is_some()
            {
                unnamed.insert(t.to_owned());
            }
        };
        for ty in self.parent.iter().chain(&self.interfaces) {
            consider(ty)
        }
        for f in &self.fields {
            consider(&f.descriptor)
        }
        let mut constructors = 0;
        let mut hidden = 0;
        let mut seen = BTreeSet::new();
        let mut collisions = BTreeSet::new();
        for m in &self.methods {
            if let Some((args, ret)) = radguard::types::split_method_descriptor(&m.descriptor) {
                for arg in args {
                    consider(arg)
                }
                consider(ret);
            }
            if m.name == "<init>" {
                constructors += 1;
                if m.flags & 0x1000 != 0 {
                    hidden += 1
                }
            }
            if m.flags & 0x1040 == 0
                && let Some((params, _)) = m.descriptor.split_once(')')
                && !seen.insert((&m.name, params))
            {
                collisions.insert(format!("{}{})", m.name, params));
            }
        }
        json!({"owner":owner,"access_flags":self.flags,"superclass":self.parent,
            "interfaces":self.interfaces,"generic_signature":self.signature,
            "fields":self.fields.len(),"methods":self.methods.len(),
            "synthetic_fields":self.fields.iter().filter(|m|m.flags&0x1000!=0).count(),
            "constructors":constructors,"synthetic_constructors":hidden,
            "unnamed_signature_types":unnamed,"return_only_overloads":collisions})
    }
}

type Cached<T> = (Arc<T>, storage::Reservation);

#[derive(Default)]
pub struct Index {
    owners: BTreeMap<String, Cached<Declarations>>,
    constructors: BTreeMap<usize, Cached<ProjectConstructors>>,
}

impl Index {
    pub fn constructors(
        &mut self,
        entry: usize,
        dex: &DexFile<'_>,
    ) -> Result<Arc<ProjectConstructors>> {
        if let Some((plan, _)) = self.constructors.get(&entry) {
            return Ok(plan.clone());
        }
        let plan = Arc::new(ProjectConstructors::collect(dex));
        let reservation = storage::reserve(plan.storage_bytes() as u64)?;
        self.constructors.insert(entry, (plan.clone(), reservation));
        Ok(plan)
    }
}

impl Artifact {
    pub fn declarations(&mut self, owner: &str) -> Result<Arc<Declarations>> {
        if let Some((entry, _)) = self.dex_symbols.owners.get(owner) {
            return Ok(entry.clone());
        }
        let index = *self.directory()?.get(owner).context("class not found")?;
        let bytes = self.bytes(index)?;
        let dex = DexFile::parse(&bytes)?;
        let entry = Arc::new(Declarations::read(&dex, owner)?);
        if let Ok(reservation) = storage::reserve(
            (entry.bytes()
                + owner.len()
                + size_of::<(String, Arc<Declarations>, storage::Reservation)>())
                as u64,
        ) {
            self.dex_symbols
                .owners
                .insert(owner.to_owned(), (entry.clone(), reservation));
        }
        Ok(entry)
    }

    pub fn declaration_evidence(&mut self, owner: &str) -> Result<Value> {
        let decl = self.declarations(owner)?;
        Ok(decl.evidence(owner, self.directory()?))
    }
}

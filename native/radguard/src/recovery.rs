//! Check visibility and initialization separately. Inlining a visible
//! invokestatic can skip the class initializer.
use crate::dex::{ClassDef, DexFile, EncodedAnnotation, EncodedMethod, EncodedValue};
use crate::error::{Error, Result};
use crate::ir::MethodReference;
use std::collections::HashSet;

pub(crate) fn same_package(host: &str, owner: &str) -> bool {
    host.rsplit_once('/').map(|p| p.0) == owner.rsplit_once('/').map(|p| p.0)
}

/// Read the explicit DEX exception contract. Do not infer that a forwarding
/// bridge declares all exceptions thrown by its implementation.
pub(crate) fn declared_throws(
    dex: &DexFile<'_>,
    annotations: &[EncodedAnnotation],
) -> Result<Vec<String>> {
    let mut exceptions = Vec::new();
    for annotation in annotations {
        if dex.type_descriptor(annotation.type_idx)? != "Ldalvik/annotation/Throws;" {
            continue;
        }
        for element in &annotation.elements {
            if let EncodedValue::Array(values) = &element.value {
                for value in values {
                    let EncodedValue::Type(index) = value else {
                        return Err(Error::data(0, "invalid exception type"));
                    };
                    exceptions.push(crate::types::descriptor_to_java(
                        dex.type_descriptor(*index)?,
                    ));
                }
            }
        }
    }
    Ok(exceptions)
}

/// Look up an exact declaration, not an overload or an inherited method.
/// The same proof is needed for inlining and for preserving a synthetic call.
pub(crate) fn exact_method<'a>(
    dex: &DexFile<'_>,
    methods: &'a [EncodedMethod],
    target: &MethodReference,
) -> Option<&'a EncodedMethod> {
    let proto = format!("({}){}", target.parameters.concat(), target.return_type);
    let mut found = None;
    for member in methods {
        let r = dex.method(member.method_idx).ok()?;
        if r.class == target.class
            && r.name == target.name
            && r.descriptor == proto
            && found.replace(member).is_some()
        {
            return None;
        }
    }
    found
}

// The projection root comes from the source-unit assembler. A companion
// printed as a second top-level class does not have one, even with metadata.
pub(crate) fn belongs(dex: &DexFile<'_>, name: &str, root: &str) -> Option<()> {
    let mut child = name;
    let prefix = root.strip_suffix(';')?;
    while child != root {
        if !child.strip_prefix(prefix)?.starts_with('$') {
            return None;
        }
        let mut parent = None;
        for annotation in dex.class_annotations(dex.class(child)?).ok()? {
            let ty = dex.type_descriptor(annotation.type_idx).ok()?;
            for field in annotation.elements {
                if dex.string(field.name_idx).ok()? != "value" {
                    continue;
                }
                let owner = match (ty, field.value) {
                    ("Ldalvik/annotation/EnclosingClass;", EncodedValue::Type(i)) => {
                        dex.type_descriptor(i).ok()?
                    }
                    ("Ldalvik/annotation/EnclosingMethod;", EncodedValue::Method(i)) => {
                        dex.method(i).ok()?.class
                    }
                    _ => continue,
                };
                if parent.replace(owner).is_some() {
                    return None;
                }
            }
        }
        let owner = parent?;
        // Also ensures strict progress and rejects cyclic metadata.
        let suffix = child
            .strip_prefix(owner.strip_suffix(';')?)?
            .strip_prefix('$')?;
        if suffix == ";" || suffix.contains('/') {
            return None;
        }
        child = owner;
    }
    Some(())
}

pub(crate) struct Access {
    pub(crate) nestmate: bool,
    pub(crate) package: bool,
}

impl Access {
    pub(crate) fn between(dex: &DexFile<'_>, host: &str, owner: &str, root: Option<&str>) -> Self {
        let package = same_package(host, owner);
        let nestmate = host == owner
            || (package
                && root.is_some_and(|root| {
                    belongs(dex, host, root).is_some() && belongs(dex, owner, root).is_some()
                }));
        Self { nestmate, package }
    }

    pub(crate) fn visible(&self, flags: u32) -> bool {
        self.nestmate
            || match flags & 7 {
                1 => true,
                0 | 4 => self.package,
                _ => false,
            }
    }
}

fn no_initializer(dex: &DexFile<'_>, class: &ClassDef) -> bool {
    class
        .direct_methods
        .iter()
        .all(|m| dex.method(m.method_idx).is_ok_and(|r| r.name != "<clinit>"))
}

pub(crate) fn inert_leaf(dex: &DexFile<'_>, class: &ClassDef) -> bool {
    dex.class_superclass(class).ok().flatten() == Some("Ljava/lang/Object;")
        && class.interfaces.is_empty()
        && no_initializer(dex, class)
}

pub(crate) fn stateless_holder(dex: &DexFile<'_>, class: &ClassDef) -> bool {
    class.static_fields.is_empty() && inert_leaf(dex, class)
}

// Follow only definitions available in the selected DEX. Missing ancestors,
// cycles or executable initializers make invokestatic observable.
pub(crate) fn inert_hierarchy(dex: &DexFile<'_>, owner: &str) -> Option<()> {
    let mut stack = vec![(owner.to_owned(), false)];
    let mut pending = HashSet::new();
    let mut done = HashSet::new();
    while let Some((name, finish)) = stack.pop() {
        if finish {
            pending.remove(&name);
            done.insert(name);
            continue;
        }
        if name == "Ljava/lang/Object;" || done.contains(&name) {
            continue;
        }
        if !pending.insert(name.clone()) {
            return None;
        }
        let class = dex.class(&name)?;
        if !no_initializer(dex, class) {
            return None;
        }
        stack.push((name, true));
        stack.push((dex.class_superclass(class).ok()??.into(), false));
        for interface in dex.class_interfaces(class).ok()? {
            stack.push((interface.into(), false));
        }
    }
    Some(())
}

pub(crate) fn readable_field(dex: &DexFile<'_>, owner: &str, index: u32) -> bool {
    dex.class(owner).is_some_and(|class| {
        class
            .instance_fields
            .iter()
            .any(|f| f.field_idx == index && f.access_flags & 0x100a == 0)
    })
}

// The caller has established that the source class is in the host package.
// Neither a private implementation nor a synthetic bridge is Java-callable.
pub(crate) fn visible_call(dex: &DexFile<'_>, owner: &str, index: u32, opcode: u16) -> bool {
    matches!(opcode, 0x6e | 0x71 | 0x74 | 0x77)
        && dex
            .method(index)
            .is_ok_and(|m| m.class == owner && !m.name.starts_with('<'))
        && dex.class(owner).is_some_and(|class| {
            class.methods().any(|d| {
                d.method_idx == index
                    && (d.access_flags & 8 != 0) == matches!(opcode, 0x71 | 0x77)
                    && d.access_flags & 0x1002 == 0
            })
        })
}

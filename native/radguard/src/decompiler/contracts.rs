//! Java source contracts can differ from the DEX dispatch descriptor. Never
//! add an entry to the DEX member graph for a source-only forwarding override.
use super::{
    ClassDef, Decompiler, DexFile, EncodedAnnotation, EncodedMethod, descriptor_to_java,
    java_identifier,
};
use crate::dex::instruction::Operands;
use std::collections::HashMap;
mod sam;
pub use sam::PendingSam;
pub(super) use sam::callable_exception;
pub(crate) use sam::{SamBody, virtual_callback};

// javac will recreate the erased Comparable bridge. Removing an arbitrary
// Object overload would lose behavior, so require the exact cast and call.
pub(super) fn comparable_bridge(
    dex: &DexFile<'_>,
    class: &ClassDef,
    method: &EncodedMethod,
    interfaces: &[String],
) -> Option<()> {
    let m = dex.method(method.method_idx).ok()?;
    if m.name != "compareTo"
        || m.descriptor != "(Ljava/lang/Object;)I"
        || dex.class_descriptor(class).ok()? != m.class
    {
        return None;
    }
    let rendered = crate::types::descriptor_to_java_enhanced(m.class);
    let iface = format!("Comparable<{rendered}>");
    if !dex
        .class_interfaces(class)
        .ok()?
        .iter()
        .zip(interfaces)
        .any(|(raw, name)| *raw == "Ljava/lang/Comparable;" && name == &iface)
    {
        return None;
    }
    let code = dex.code(method).ok()??;
    if code.ins_size != 2 || !code.tries.is_empty() {
        return None;
    }
    let this = code.registers_size.checked_sub(2)?;
    let [cast, invoke, mv, ret] = &code.decode().ok()?[..] else {
        return None;
    };
    let index = invoke.invoke_target(0x6e, &[this, this + 1])?;
    let target = dex.method(index).ok()?;
    if cast.opcode != 0x1f
        || cast.operands
            != (Operands::RegisterIndex {
                a: this + 1,
                index: class.class_idx,
            })
        || target.class != m.class
        || target.name != m.name
        || target.descriptor != format!("({})I", m.class)
        || mv.opcode != 0x0a
        || ret.opcode != 0x0f
        || mv.operands != ret.operands
        || !class
            .virtual_methods
            .iter()
            .any(|v| v.method_idx == index && v.access_flags & 0x104f == 1)
    {
        return None;
    }
    Some(())
}

fn annotation(dex: &DexFile<'_>, list: &[EncodedAnnotation], ty: &str) -> bool {
    list.iter()
        .any(|a| dex.type_descriptor(a.type_idx).map_or(true, |t| t == ty))
}

fn no_throws(dex: &DexFile<'_>, list: &[EncodedAnnotation]) -> bool {
    !annotation(dex, list, "Ldalvik/annotation/Throws;")
        && (!annotation(dex, list, "Ldalvik/annotation/Signature;")
            || Decompiler::signature_string(dex, list).is_some_and(|s| !s.contains('^')))
}

fn bare_interface_method(
    dex: &DexFile<'_>,
    owner: &str,
    name: &str,
    descriptor: &str,
) -> Option<()> {
    let class = dex.class(owner)?;
    if class.access_flags & 0x600 != 0x600
        || annotation(
            dex,
            &dex.class_annotations(class).ok()?,
            "Ldalvik/annotation/Signature;",
        )
    {
        return None;
    }
    for method in &class.virtual_methods {
        let m = dex.method(method.method_idx).ok()?;
        if m.class == owner
            && m.name == name
            && m.descriptor == descriptor
            && method.access_flags == 0x401
            && method.code_off == 0
        {
            let annotations = dex.method_annotations(class).ok()?;
            let list = annotations
                .get(&method.method_idx)
                .map(Vec::as_slice)
                .unwrap_or_default();
            return (no_throws(dex, list)
                && !annotation(dex, list, "Ldalvik/annotation/Signature;"))
            .then_some(());
        }
    }
    None
}

// Check the *Java declarations*, not the absence of runtime exceptions.
// Exception metadata is not enforced by the VM, especially for Kotlin
// targets. Retain the original throws list as a comment without wrapping
// the body or intercepting exceptions.
pub(super) fn project_throws(
    dex: &DexFile<'_>,
    method: &EncodedMethod,
    exceptions: &[String],
) -> bool {
    if method.access_flags != 1
        || !exceptions.iter().all(|e| {
            matches!(
                e.as_str(),
                "java.io.IOException"
                    | "java.net.UnknownHostException"
                    | "java.io.FileNotFoundException"
                    | "java.sql.SQLException"
                    | "java.text.ParseException"
            )
        })
    {
        return false;
    }
    projection_proof(dex, method).is_some()
}

fn projection_proof(dex: &DexFile<'_>, method: &EncodedMethod) -> Option<()> {
    let m = dex.method(method.method_idx).ok()?;
    let class = dex.class(m.class)?;
    if !dex
        .class_interfaces(class)
        .ok()?
        .into_iter()
        .any(|i| bare_interface_method(dex, i, m.name, m.descriptor).is_some())
    {
        return None;
    }
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    for op in code.decode().ok()? {
        let index = match (op.opcode, op.operands) {
            // No throw, catch, constructor, dynamic or signature-polymorphic calls.
            (
                0x00..=0x0c | 0x0e..=0x1c | 0x1f..=0x21 | 0x28..=0x3d | 0x52..=0x58 | 0x60..=0x66,
                _,
            ) => continue,
            (0x6e | 0x71 | 0x72, Operands::Invoke { index, .. })
            | (0x74 | 0x77 | 0x78, Operands::InvokeRange { index, .. }) => index,
            _ => return None,
        };
        let target = dex.method(index).ok()?;
        let owner = dex.class(target.class)?;
        let callee = owner.methods().find(|m| m.method_idx == index)?;
        if index == method.method_idx
            || callee.access_flags & (0x100 | 0x1040) != 0
            || (callee.access_flags & 8 != 0) != matches!(op.opcode, 0x71 | 0x77)
        {
            return None;
        }
        if let Some(list) = dex.method_annotations(owner).ok()?.get(&index)
            && !no_throws(dex, list)
        {
            return None;
        }
    }
    Some(())
}

#[derive(Default)]
pub struct InheritedContracts {
    pub(crate) delegates: HashMap<String, (String, String)>,
    parents: HashMap<String, Vec<Override>>,
    sam: HashMap<String, SamBody>,
    rethrows: std::collections::HashSet<u32>,
    nested_targets: std::collections::HashSet<u32>,
}

struct Override {
    name: String,
    params: Vec<String>,
    result: String,
}

impl InheritedContracts {
    /// Only retain the exact inherited method shape, never the extra DEX.
    pub fn add(&mut self, dex: &DexFile<'_>, parent: &str) {
        if let Some(contracts) = collect(dex, parent)
            && !contracts.is_empty()
        {
            self.parents.insert(parent.into(), contracts);
        }
    }

    pub(super) fn write_overrides(&self, dex: &DexFile<'_>, class: &ClassDef, source: &mut String) {
        if class.access_flags & (0x200 | 0x400 | 0x4000) != 0 {
            return;
        }
        let Ok(Some(parent)) = dex.class_superclass(class) else {
            return;
        };
        let local;
        let contracts = if let Some(c) = self.parents.get(parent) {
            c
        } else if let Some(c) = collect(dex, parent) {
            local = c;
            &local
        } else {
            return;
        };
        for contract in contracts {
            if class.methods().any(|method| {
                dex.method(method.method_idx)
                    .map_or(true, |m| java_identifier(m.name) == contract.name)
            }) {
                continue;
            }
            let args: Vec<_> = (0..contract.params.len())
                .map(|i| format!("p{i}"))
                .collect();
            let params: Vec<_> = contract
                .params
                .iter()
                .zip(&args)
                .map(|(ty, arg)| format!("{ty} {arg}"))
                .collect();
            source.push_str("\n    // Java only: forward the erased interface contract to the inherited generic method.\n");
            source.push_str(&format!(
                "    @Override public {} {}({}) {{\n        return super.{}({});\n    }}\n",
                contract.result,
                contract.name,
                params.join(", "),
                contract.name,
                args.join(", ")
            ));
        }
    }
}

// An optimizer can strip the generic signature on the interface only:
// <T extends R> T get(A) and R get(A) then have the same DEX descriptor,
// but the inherited method does not implement the Java interface.
fn collect(dex: &DexFile<'_>, parent: &str) -> Option<Vec<Override>> {
    let class = dex.class(parent)?;
    if class.access_flags & (0x400 | 0x200 | 0x10) != 0x400
        || class.interfaces.is_empty()
        || annotation(
            dex,
            &dex.class_annotations(class).ok()?,
            "Ldalvik/annotation/Signature;",
        )
    {
        return None;
    }
    let annotations = dex.method_annotations(class).ok()?;
    let mut contracts = Vec::new();
    for method in &class.virtual_methods {
        if method.access_flags != 1 || method.code_off == 0 {
            continue;
        }
        let Some(list) = annotations.get(&method.method_idx) else {
            continue;
        };
        let Some(sig) = Decompiler::signature_string(dex, list) else {
            continue;
        };
        let Some((var, _)) = sig.strip_prefix('<').and_then(|s| s.split_once(':')) else {
            continue;
        };
        let m = dex.method(method.method_idx).ok()?;
        let params = m.descriptor.strip_suffix(m.return_type)?;
        if var.is_empty()
            || !var.chars().all(|c| c.is_ascii_alphanumeric() || c == '_')
            || m.class != parent
            || !m.return_type.starts_with('L')
            || java_identifier(m.name) != m.name
            || sig != format!("<{var}:{}>{params}T{var};", m.return_type)
            || !no_throws(dex, list)
            || !dex
                .class_interfaces(class)
                .ok()?
                .into_iter()
                .any(|i| bare_interface_method(dex, i, m.name, m.descriptor).is_some())
        {
            continue;
        }
        contracts.push(Override {
            name: m.name.into(),
            result: descriptor_to_java(m.return_type),
            params: m
                .parameter_type_indices
                .iter()
                .map(|i| dex.type_descriptor(*i).ok().map(descriptor_to_java))
                .collect::<Option<_>>()?,
        });
    }
    Some(contracts)
}

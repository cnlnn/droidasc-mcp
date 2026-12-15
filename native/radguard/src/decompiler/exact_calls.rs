//! A public or package DEX bridge can be callable by the VM but hidden by
//! javac or mangled with a non-Java name. If we cannot recover the original
//! operation, keep the actual bridge, its descriptor and normal access checks.
//! Only a complete physical class can own these source-only methods.
use crate::dex::{ClassDef, DexFile, EncodedAnnotation, EncodedMethod};
use crate::ir::{InvokeExpression, InvokeKind, MethodReference, Value};
use crate::recovery::{Access, exact_method};
use crate::types::{descriptor_to_java, java_identifier};
use crate::writer::escape_java_string;
use std::collections::{BTreeMap, HashMap};
use std::fmt::Write;

#[derive(Default)]
pub(crate) struct ExactCalls(BTreeMap<Slot, Target>);

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Slot {
    Local(u32),
    External(usize),
}

pub(crate) fn candidate(name: &str) -> bool {
    name.contains('-')
        || name.ends_with("$default")
        || crate::access_bridge::is_accessor(name)
        || name.starts_with("$r8$lambda$")
        || name.starts_with("lambda$")
}

struct Declaration {
    slot: Slot,
    owner_flags: u32,
    flags: u32,
    exceptions: Vec<String>,
}

impl Declaration {
    fn resolve(
        dex: &DexFile<'_>,
        class: &ClassDef,
        member: &EncodedMethod,
        slot: Slot,
        annotations: &HashMap<u32, Vec<EncodedAnnotation>>,
    ) -> Option<Self> {
        let m = dex.method(member.method_idx).ok()?;
        if member.code_off == 0
            || class.access_flags & 0x200 != 0
            || (member.access_flags & 0x1000 == 0 && !m.name.contains('-'))
        {
            return None;
        }
        let list = annotations
            .get(&member.method_idx)
            .map(Vec::as_slice)
            .unwrap_or_default();
        Some(Self {
            slot,
            owner_flags: class.access_flags,
            flags: member.access_flags,
            exceptions: crate::recovery::declared_throws(dex, list).ok()?,
        })
    }
}

// Method indices belong to one DEX. Keep the full symbol and use a disjoint
// helper namespace for methods declared in sibling files.
#[derive(Default)]
pub(crate) struct External(HashMap<String, Option<Declaration>>);

impl External {
    pub(crate) fn collect(&mut self, dex: &DexFile<'_>, class: &ClassDef, owner: &str) {
        let mut annotations = None;
        for member in class.methods() {
            let Ok(m) = dex.method(member.method_idx) else {
                continue;
            };
            if m.class != owner || !candidate(m.name) {
                continue;
            }
            let key = format!("{owner}->{}{}", m.name, m.descriptor);
            let slot = Slot::External(self.0.len());
            self.0
                .entry(key)
                .and_modify(|entry| *entry = None)
                .or_insert_with(|| {
                    let table =
                        annotations.get_or_insert_with(|| dex.method_annotations(class).ok());
                    Declaration::resolve(dex, class, member, slot, table.as_ref()?)
                });
        }
    }

    fn lookup(&self, m: &MethodReference) -> Option<&Declaration> {
        self.0
            .get(&format!(
                "{}->{}({}){}",
                m.class,
                m.name,
                m.parameters.concat(),
                m.return_type
            ))?
            .as_ref()
    }
}

struct Target {
    method: MethodReference,
    receiver: bool,
    exceptions: Vec<String>,
}

fn spellable(ty: &str) -> bool {
    let ty = ty.trim_start_matches('[');
    !ty.starts_with('L')
        || ty
            .strip_prefix('L')
            .and_then(|s| s.strip_suffix(';'))
            .is_some_and(|s| s.split('/').all(|part| java_identifier(part) == part))
}

fn prefix(index: Slot) -> String {
    match index {
        Slot::Local(id) => format!("$dex$invoke{id}$"),
        Slot::External(id) => format!("$dex$invokex{id}$"),
    }
}

impl ExactCalls {
    pub(crate) fn record(
        &mut self,
        dex: &DexFile<'_>,
        host: &str,
        call: &InvokeExpression,
        bridges: Option<&crate::value_bridge::Bridges>,
    ) -> Option<String> {
        let m = &call.method;
        if host == m.class
            || call.arguments.len() != m.parameters.len()
            || !candidate(&m.name)
            || !m.name.is_ascii()
            || !spellable(&m.class)
            || !spellable(&m.return_type)
            || !m.parameters.iter().all(|ty| spellable(ty))
        {
            return None;
        }
        let receiver = match (&call.kind, &call.base) {
            (InvokeKind::Static, Value::BaseClass { .. }) => false,
            (InvokeKind::Virtual, _) => true,
            _ => return None,
        };
        let local;
        let declaration = if let Some(class) = dex.class(&m.class) {
            let methods = if receiver {
                &class.virtual_methods
            } else {
                &class.direct_methods
            };
            let member = exact_method(dex, methods, m)?;
            let slot = Slot::Local(member.method_idx);
            if self.0.contains_key(&slot) {
                return Some(prefix(slot));
            }
            local = Declaration::resolve(
                dex,
                class,
                member,
                slot,
                &dex.method_annotations(class).ok()?,
            )?;
            &local
        } else {
            bridges?.external.lookup(m)?
        };
        let access = Access::between(dex, host, &m.class, None);
        if !access.visible(declaration.owner_flags)
            || !access.visible(declaration.flags)
            || (declaration.flags & 8 != 0) == receiver
        {
            return None;
        }
        self.0.entry(declaration.slot).or_insert_with(|| Target {
            method: m.clone(),
            receiver,
            exceptions: declaration.exceptions.clone(),
        });
        Some(prefix(declaration.slot))
    }

    pub(crate) fn emit(self, out: &mut String) {
        if self.0.is_empty() {
            return;
        }
        if self.0.values().any(|target| {
            target.method.name.contains('-')
                && !crate::access_bridge::is_accessor(&target.method.name)
        }) {
            out.push_str("\n    // Java only: exact DEX calls to hidden or mangled methods.\n");
        } else {
            out.push_str(
                "\n    // Java only: exact DEX calls to synthetic methods hidden by javac.\n",
            );
        }
        for (
            index,
            Target {
                method: m,
                receiver,
                mut exceptions,
            },
        ) in self.0
        {
            let name = format!("{}{}", prefix(index), java_identifier(&m.name));
            let owner = descriptor_to_java(&m.class);
            let result = descriptor_to_java(&m.return_type);
            let params = m
                .parameters
                .iter()
                .map(|p| descriptor_to_java(p))
                .collect::<Vec<_>>();
            let mut formals = Vec::new();
            let mut args = Vec::new();
            if receiver {
                formals.push(format!("{owner} receiver"));
                args.push("receiver".to_owned());
            }
            let mut types = vec![format!("{result}.class")];
            for (i, ty) in params.iter().enumerate() {
                formals.push(format!("{ty} a{i}"));
                args.push(format!("a{i}"));
                types.push(format!("{ty}.class"));
            }
            let lookup = if receiver {
                "findVirtual"
            } else {
                "findStatic"
            };
            let ret = if m.return_type == "V" {
                String::new()
            } else {
                format!("return ({result}) ")
            };
            // Typed formals give invokeExact its original descriptor, including
            // nulls, narrow primitives and the receiver. Resolve inside the
            // helper, after argument evaluation, never in an eager initializer.
            writeln!(out, "    @java.lang.SuppressWarnings(\"unchecked\")").unwrap();
            exceptions.push("E".into());
            writeln!(out, "    private static <E extends java.lang.Throwable> {result} {name}({}) throws {} {{", formals.join(", "), exceptions.join(", ")).unwrap();
            writeln!(out, "        try {{").unwrap();
            writeln!(out, "            java.lang.invoke.MethodHandle target = java.lang.invoke.MethodHandles.lookup()").unwrap();
            writeln!(
                out,
                "                .{lookup}({owner}.class, {},",
                escape_java_string(&m.name)
            )
            .unwrap();
            writeln!(
                out,
                "                    java.lang.invoke.MethodType.methodType({}));",
                types.join(", ")
            )
            .unwrap();
            writeln!(
                out,
                "            {ret}target.invokeExact({});",
                args.join(", ")
            )
            .unwrap();
            writeln!(out, "        }} catch (java.lang.Throwable thrown) {{").unwrap();
            writeln!(out, "            throw (E) thrown;").unwrap();
            writeln!(out, "        }}\n    }}").unwrap();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sibling_overloads_keep_the_raw_name_and_descriptor() {
        let mut external = External::default();
        let slot = Slot::External(0);
        assert_ne!(prefix(slot), prefix(Slot::Local(0)));
        external.0.insert(
            "Lpkg/Width;->draw-a1B(F)I".into(),
            Some(Declaration {
                slot,
                owner_flags: 1,
                flags: 9,
                exceptions: vec![],
            }),
        );
        let mut method = MethodReference {
            class: "Lpkg/Width;".into(),
            name: "draw-a1B".into(),
            parameters: vec!["F".into()],
            return_type: "I".into(),
        };
        assert!(candidate(&method.name));
        assert!(external.lookup(&method).is_some());
        method.parameters[0] = "D".into();
        assert!(external.lookup(&method).is_none());
        method.parameters[0] = "F".into();
        method.return_type = "Z".into();
        assert!(external.lookup(&method).is_none());
        method.return_type = "I".into();
        let mut calls = ExactCalls::default();
        calls.0.insert(
            slot,
            Target {
                method,
                receiver: false,
                exceptions: vec![],
            },
        );
        let mut output = String::new();
        calls.emit(&mut output);
        assert!(output.contains(r#".findStatic(pkg.Width.class, "draw-a1B","#));
        assert!(output.contains("methodType(int.class, float.class)"));
        assert!(output.contains("return (int) target.invokeExact(a0);"));
    }
}

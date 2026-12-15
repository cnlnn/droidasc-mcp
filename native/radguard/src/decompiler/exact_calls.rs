//! A public or package DEX bridge can be callable by the VM but hidden by
//! javac or mangled with a non-Java name. If we cannot recover the original
//! operation, keep the actual bridge, its descriptor and normal access checks.
//! Only a complete physical class can own these source-only methods.
use crate::dex::{ClassDef, DexFile, EncodedAnnotation, EncodedMethod};
use crate::ir::{InvokeExpression, InvokeKind, MethodReference, Value};
use crate::recovery::Access;
use crate::types::{descriptor_to_java, java_identifier};
use crate::writer::escape_java_string;
use std::collections::{BTreeMap, HashMap, HashSet};
use std::fmt::Write;
mod throwing;

#[derive(Default)]
pub(crate) struct ExactCalls {
    targets: BTreeMap<Slot, Target>,
    scanned: HashSet<String>,
    local: External,
}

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
    thrown: Option<String>,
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
        if member.code_off == 0 || class.access_flags & 0x200 != 0 || m.name == "<clinit>" {
            return None;
        }
        let list = annotations
            .get(&member.method_idx)
            .map(Vec::as_slice)
            .unwrap_or_default();
        Some(Self {
            thrown: throwing::exception(dex, member, m).map(str::to_owned),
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
        self.index(dex, class, owner, false);
    }

    fn index(&mut self, dex: &DexFile<'_>, class: &ClassDef, owner: &str, local: bool) {
        // DEX can overload by return type alone. javac cannot select either
        // static method even when the surrounding expression fixes the type.
        let mut signatures = HashSet::new();
        let mut ambiguous = HashSet::new();
        for member in &class.direct_methods {
            if member.access_flags & 0x104a != 8 {
                continue;
            }
            if let Ok(m) = dex.method(member.method_idx) {
                let key = (m.name, m.parameter_type_indices);
                if !signatures.insert(key) {
                    ambiguous.insert(key);
                }
            }
        }
        let mut annotations = None;
        for member in class.methods() {
            let Ok(m) = dex.method(member.method_idx) else {
                continue;
            };
            let collision = member.access_flags & 8 != 0
                && ambiguous.contains(&(m.name, m.parameter_type_indices));
            if m.class != owner
                || !(collision || member.access_flags & 0x1000 != 0 || m.name.contains('-'))
            {
                continue;
            }
            let key = format!("{owner}->{}{}", m.name, m.descriptor);
            let slot = if local {
                Slot::Local(member.method_idx)
            } else {
                Slot::External(self.0.len())
            };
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
    fn lookup<'a>(
        &'a mut self,
        dex: &DexFile<'_>,
        m: &MethodReference,
        bridges: Option<&'a crate::value_bridge::Bridges>,
    ) -> Option<&'a Declaration> {
        let Some(class) = dex.class(&m.class) else {
            return bridges?.external.lookup(m);
        };
        if self.scanned.insert(m.class.clone()) {
            self.local.index(dex, class, &m.class, true);
        }
        self.local.lookup(m)
    }

    pub(crate) fn thrown<'a>(
        &'a mut self,
        dex: &DexFile<'_>,
        host: &str,
        m: &MethodReference,
        bridges: Option<&'a crate::value_bridge::Bridges>,
    ) -> Option<&'a str> {
        let decl = self.lookup(dex, m, bridges)?;
        let access = Access::between(dex, host, &m.class, None);
        if !access.visible(decl.owner_flags)
            || !access.visible(decl.flags)
            || !decl.exceptions.is_empty()
        {
            return None;
        }
        decl.thrown.as_deref()
    }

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
            || !m.name.is_ascii()
            || !spellable(&m.class)
            || !spellable(&m.return_type)
            || !m.parameters.iter().all(|ty| spellable(ty))
        {
            return None;
        }
        // A constructor handle allocates a new object. It cannot initialize
        // an existing receiver, including a super(...) or this(...) call.
        let constructor = m.name == "<init>";
        let receiver = match (&call.kind, &call.base) {
            (InvokeKind::Direct, Value::NewInstance { ty })
                if constructor && ty == &m.class && m.return_type == "V" =>
            {
                false
            }
            (InvokeKind::Static, Value::BaseClass { .. }) if !m.name.starts_with('<') => false,
            (InvokeKind::Virtual, _) if candidate(&m.name) => true,
            _ => return None,
        };
        let declaration = self.lookup(dex, m, bridges)?;
        let access = Access::between(dex, host, &m.class, None);
        if !access.visible(declaration.owner_flags)
            || !access.visible(declaration.flags)
            || (declaration.flags & 8 != 0) != (!receiver && !constructor)
            || (constructor && declaration.owner_flags & 0x4400 != 0)
        {
            return None;
        }
        let slot = declaration.slot;
        let exceptions = declaration.exceptions.clone();
        self.targets.entry(slot).or_insert_with(|| Target {
            method: m.clone(),
            receiver,
            exceptions,
        });
        Some(prefix(slot))
    }

    pub(crate) fn emit(self, out: &mut String) {
        if self.targets.is_empty() {
            return;
        }
        if self.targets.values().any(|target| {
            (target.method.name.contains('-') || !candidate(&target.method.name))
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
        ) in self.targets
        {
            let name = format!("{}{}", prefix(index), java_identifier(&m.name));
            let owner = descriptor_to_java(&m.class);
            let constructor = m.name == "<init>";
            let result = if constructor {
                owner.clone()
            } else {
                descriptor_to_java(&m.return_type)
            };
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
            let mut types = vec![format!("{}.class", descriptor_to_java(&m.return_type))];
            for (i, ty) in params.iter().enumerate() {
                formals.push(format!("{ty} a{i}"));
                args.push(format!("a{i}"));
                types.push(format!("{ty}.class"));
            }
            let lookup = if constructor {
                format!("findConstructor({owner}.class,")
            } else {
                let kind = if receiver {
                    "findVirtual"
                } else {
                    "findStatic"
                };
                format!("{kind}({owner}.class, {},", escape_java_string(&m.name))
            };
            let ret = if !constructor && m.return_type == "V" {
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
            writeln!(out, "                .{lookup}").unwrap();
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
                thrown: None,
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
        calls.targets.insert(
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

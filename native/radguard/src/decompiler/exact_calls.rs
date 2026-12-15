//! A public or package DEX bridge is callable by the VM but javac filters
//! ACC_SYNTHETIC during name resolution. If we cannot recover the original
//! operation, keep the actual bridge, its descriptor and normal access checks.
//! Only a complete physical class can own these source-only methods.
use crate::dex::DexFile;
use crate::ir::{InvokeExpression, InvokeKind, MethodReference, Value};
use crate::recovery::{Access, exact_method};
use crate::types::{descriptor_to_java, java_identifier};
use crate::writer::escape_java_string;
use std::collections::BTreeMap;
use std::fmt::Write;

#[derive(Default)]
pub(crate) struct ExactCalls(BTreeMap<u32, Target>);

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

fn prefix(index: u32) -> String {
    format!("$dex$invoke{index}$")
}

impl ExactCalls {
    pub(crate) fn record(
        &mut self,
        dex: &DexFile<'_>,
        host: &str,
        call: &InvokeExpression,
    ) -> Option<String> {
        let m = &call.method;
        if host == m.class
            || call.arguments.len() != m.parameters.len()
            || !(crate::access_bridge::is_accessor(&m.name)
                || m.name.starts_with("$r8$lambda$")
                || m.name.starts_with("lambda$"))
            || !m.name.is_ascii()
            || !spellable(&m.class)
            || !spellable(&m.return_type)
            || !m.parameters.iter().all(|ty| spellable(ty))
        {
            return None;
        }
        let class = dex.class(&m.class)?;
        let access = Access::between(dex, host, &m.class, None);
        if !access.visible(class.access_flags) || class.access_flags & 0x200 != 0 {
            return None;
        }
        let (methods, receiver) = match (&call.kind, &call.base) {
            (InvokeKind::Static, Value::BaseClass { .. }) => (&class.direct_methods, false),
            (InvokeKind::Virtual, _) => (&class.virtual_methods, true),
            _ => return None,
        };
        let member = exact_method(dex, methods, m)?;
        let flags = member.access_flags;
        if !access.visible(flags)
            || flags & 0x1000 == 0
            || (flags & 8 != 0) == receiver
            || member.code_off == 0
        {
            return None;
        }
        if let std::collections::btree_map::Entry::Vacant(slot) = self.0.entry(member.method_idx) {
            let annotations = dex.method_annotations(class).ok()?;
            let list = annotations
                .get(&member.method_idx)
                .map(Vec::as_slice)
                .unwrap_or_default();
            let exceptions = crate::recovery::declared_throws(dex, list).ok()?;
            slot.insert(Target {
                method: m.clone(),
                receiver,
                exceptions,
            });
        }
        Some(prefix(member.method_idx))
    }

    pub(crate) fn emit(self, out: &mut String) {
        if self.0.is_empty() {
            return;
        }
        out.push_str("\n    // Java only: exact DEX calls to synthetic methods hidden by javac.\n");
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

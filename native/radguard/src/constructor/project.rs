//! Project-only constructor pairs eliminated by the optimizer. Never invent
//! a descriptor from the superclass API: require a concrete allocation site.
use crate::dex::{DexFile, instruction::Operands};
use crate::graph::Graph;
use crate::ir::{InvokeKind, Statement, Value};
use crate::types::{descriptor_to_java_enhanced, split_method_descriptor};
use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write;

#[derive(Default)]
pub struct ProjectConstructors {
    pairs: BTreeMap<String, (String, BTreeSet<String>)>,
}

impl ProjectConstructors {
    pub fn collect(dex: &DexFile<'_>) -> Self {
        let mut index = Self::default();
        for owner in dex.classes() {
            for method in owner.methods() {
                let Ok(Some(body)) = dex.code(method) else {
                    continue;
                };
                let Ok(code) = body.decode() else { continue };
                for pair in code.windows(2) {
                    if pair[0].opcode != 0x22 || !matches!(pair[1].opcode, 0x70 | 0x76) {
                        continue;
                    }
                    let Operands::RegisterIndex { a, index: ty } = pair[0].operands else {
                        continue;
                    };
                    let Ok(call) = pair[1].invocation() else {
                        continue;
                    };
                    let Some((&receiver, args)) = call.registers.split_first() else {
                        continue;
                    };
                    if a != receiver || args.contains(&a) {
                        continue;
                    }
                    let Ok(target) = dex.method(call.index) else {
                        continue;
                    };
                    let Ok(child) = dex.type_descriptor(ty) else {
                        continue;
                    };
                    if child == target.class || target.name != "<init>" || target.return_type != "V"
                    {
                        continue;
                    }
                    let Some(class) = dex.class(child) else {
                        continue;
                    };
                    if class.access_flags & 0x4600 != 0
                        || dex.class_superclass(class).ok().flatten() != Some(target.class)
                        || class.direct_methods.iter().any(|m| {
                            dex.method(m.method_idx)
                                .map_or(true, |r| r.name == "<init>")
                        })
                        || class
                            .instance_fields
                            .iter()
                            .any(|f| f.access_flags & 0x10 != 0)
                    {
                        continue;
                    }
                    let Some((params, _)) = split_method_descriptor(target.descriptor) else {
                        continue;
                    };
                    if !matches_parameters(&params, args) {
                        continue;
                    }
                    if let Some(parent) = dex.class(target.class) {
                        let Some(init) = parent
                            .direct_methods
                            .iter()
                            .find(|m| m.method_idx == call.index)
                        else {
                            continue;
                        };
                        if init.access_flags & 0x100a != 0
                            || (init.access_flags & 5 == 0
                                && !crate::recovery::same_package(child, target.class))
                        {
                            continue;
                        }
                    } else if !target.class.starts_with("Ljava/lang/") {
                        continue;
                    }
                    index
                        .pairs
                        .entry(child.to_owned())
                        .or_insert_with(|| (target.class.to_owned(), BTreeSet::new()))
                        .1
                        .insert(target.descriptor.to_owned());
                }
            }
        }
        index
    }

    pub fn storage_bytes(&self) -> usize {
        self.pairs
            .iter()
            .map(|(owner, (parent, protos))| {
                owner.capacity()
                    + parent.capacity()
                    + size_of::<(String, String, BTreeSet<String>)>()
                    + protos
                        .iter()
                        .map(|s| s.capacity() + size_of::<String>())
                        .sum::<usize>()
            })
            .sum()
    }

    pub(crate) fn emit(&self, owner: &str, name: &str, out: &mut String) -> bool {
        let Some((_, protos)) = self.pairs.get(owner) else {
            return false;
        };
        for proto in protos {
            let Some((params, _)) = split_method_descriptor(proto) else {
                continue;
            };
            let args: Vec<_> = (0..params.len()).map(|i| format!("p{i}")).collect();
            let formals: Vec<_> = params
                .iter()
                .zip(&args)
                .map(|(p, a)| format!("{} {a}", descriptor_to_java_enhanced(p)))
                .collect();
            writeln!(
                out,
                "\n    // Java only: DEX allocates this class and invokes its parent directly."
            )
            .unwrap();
            writeln!(
                out,
                "    public {name}({}) {{\n        super({});\n    }}",
                formals.join(", "),
                args.join(", ")
            )
            .unwrap();
        }
        true
    }

    pub(crate) fn recover(&self, graph: &mut Graph) -> bool {
        let mut changed = false;
        for node in &mut graph.nodes {
            for i in (1..node.statements.len()).rev() {
                let (head, tail) = node.statements.split_at_mut(i);
                let Statement::Assign {
                    lhs: Some(reg),
                    rhs: Value::NewInstance { ty },
                    ..
                } = &head[i - 1]
                else {
                    continue;
                };
                let Some((parent, protos)) = self.pairs.get(ty) else {
                    continue;
                };
                let Statement::Assign {
                    lhs,
                    rhs: Value::Invoke(call),
                    ..
                } = &mut tail[0]
                else {
                    continue;
                };
                if call.kind != InvokeKind::Direct
                    || call.method.name != "<init>"
                    || call.method.return_type != "V"
                    || call.method.class != *parent
                    || !matches!(call.base,Value::Variable(r) if r==*reg)
                    || lhs.is_some_and(|v| v != *reg)
                    || call
                        .arguments
                        .iter()
                        .any(|arg| !matches!(arg,Value::Variable(v) if v != reg))
                    || !protos.contains(&format!("({})V", call.method.parameters.concat()))
                {
                    continue;
                }
                // Bind the allocation before SSA splits the receiver into
                // input and output versions inside a protected region.
                call.method.class.clone_from(ty);
                call.base = Value::NewInstance { ty: ty.clone() };
                *lhs = Some(*reg);
                node.statements.remove(i - 1);
                changed = true;
            }
        }
        changed
    }
}

fn matches_parameters(params: &[&str], words: &[u16]) -> bool {
    let mut args = words.iter().copied();
    for ty in params {
        let Some(reg) = args.next() else { return false };
        if matches!(*ty, "J" | "D") && (reg == u16::MAX || args.next() != Some(reg + 1)) {
            return false;
        }
    }
    args.next().is_none()
}

#[cfg(test)]
mod tests {
    use super::matches_parameters;
    #[test]
    fn wide_arguments_use_two_consecutive_registers() {
        assert!(matches_parameters(&["J", "I", "D"], &[2, 3, 1, 5, 6]));
        assert!(!matches_parameters(&["J"], &[2, 4]));
        assert!(!matches_parameters(&["D"], &[u16::MAX]));
        assert!(!matches_parameters(&["I"], &[1, 2]));
    }
}

//! Kotlin file properties can cache Host::class.java.simpleName behind an
//! inaccessible synthetic accessor. Substitute only value consumers: a caller
//! comparing the identity of the cached string must still use the getter.
use crate::dex::{DexFile, instruction::Operands};
use crate::graph::Graph;
use crate::ir::{InvokeExpression, InvokeKind, MethodReference, Statement, Value, VariableId};
use crate::types::descriptor_to_java_enhanced;

const STRING: &str = "Ljava/lang/String;";

fn simple_name(dex: &DexFile<'_>, host: &str, expression: &Value) -> Option<Value> {
    let Value::Invoke(inv) = expression else {
        return None;
    };
    let m = &inv.method;
    if inv.kind != InvokeKind::Static
        || !inv.arguments.is_empty()
        || !m.parameters.is_empty()
        || m.return_type != STRING
        || !m.name.starts_with("access$get")
        || !m.name.ends_with("$p")
        || m.class == host
        || !m.class.ends_with("Kt;")
    {
        return None;
    }
    let class = dex.class(&m.class)?;
    let ([field], [init, get]) = (
        class.static_fields.as_slice(),
        class.direct_methods.as_slice(),
    ) else {
        return None;
    };
    if !class.interfaces.is_empty()
        || !class.virtual_methods.is_empty()
        || !class.instance_fields.is_empty()
        || dex.class_superclass(class).ok()?? != "Ljava/lang/Object;"
        || class.access_flags & 0x210 != 0x10
        || field.access_flags != 0x1a
        || field.initial_value.is_some()
        || init.access_flags & !0x10000 != 8
        || get.access_flags & !0x10 != 0x1009
    {
        return None;
    }
    let field_ref = dex.field(field.field_idx).ok()?;
    let accessor = dex.method(get.method_idx).ok()?;
    let initializer = dex.method(init.method_idx).ok()?;
    if field_ref.class != m.class
        || field_ref.ty != STRING
        || accessor.name != m.name
        || accessor.class != m.class
        || accessor.descriptor != "()Ljava/lang/String;"
        || initializer.class != m.class
        || initializer.name != "<clinit>"
        || initializer.descriptor != "()V"
    {
        return None;
    }
    let getter = dex.code(get).ok()??;
    let [read, ret] = &getter.decode().ok()?[..] else {
        return None;
    };
    let Operands::RegisterIndex { a, index } = read.operands else {
        return None;
    };
    if !getter.tries.is_empty()
        || read.opcode != 0x62
        || index != field.field_idx
        || ret.opcode != 0x11
        || ret.operands != Operands::Register(a)
    {
        return None;
    }
    let init = dex.code(init).ok()??;
    let [literal, call, result, store, ret] = &init.decode().ok()?[..] else {
        return None;
    };
    let Operands::RegisterIndex { a, index } = literal.operands else {
        return None;
    };
    let target = call.invoke_target(0x6e, &[a])?;
    let Operands::Register(out) = result.operands else {
        return None;
    };
    let name = dex.method(target).ok()?;
    if !init.tries.is_empty()
        || literal.opcode != 0x1c
        || dex.type_descriptor(index).ok()? != host
        || name.class != "Ljava/lang/Class;"
        || name.name != "getSimpleName"
        || name.descriptor != "()Ljava/lang/String;"
        || result.opcode != 0x0c
        || store.opcode != 0x69
        || ret.opcode != 0x0e
        || store.operands
            != (Operands::RegisterIndex {
                a: out,
                index: field.field_idx,
            })
    {
        return None;
    }
    Some(Value::Invoke(Box::new(InvokeExpression {
        kind: InvokeKind::Virtual,
        base: Value::BaseClass {
            name: descriptor_to_java_enhanced(host),
        },
        method: MethodReference {
            class: name.class.into(),
            name: name.name.into(),
            parameters: vec![],
            return_type: STRING.into(),
        },
        arguments: vec![],
    })))
}

fn logger(call: &InvokeExpression) -> bool {
    call.kind == InvokeKind::Static
        && call.method.class == "Landroid/util/Log;"
        && matches!(
            call.method.name.as_str(),
            "v" | "d" | "i" | "w" | "e" | "wtf"
        )
        && call.method.parameters.first().is_some_and(|p| p == STRING)
        && call.method.return_type == "I"
        && !call.arguments.is_empty()
}

fn log_only(graph: &Graph, id: VariableId) -> bool {
    let mut used = false;
    for s in graph
        .nodes
        .iter()
        .filter(|n| n.active)
        .flat_map(|n| &n.statements)
    {
        if !s.used_variables().contains(&id) {
            continue;
        }
        let Statement::Assign {
            rhs: Value::Invoke(call),
            ..
        } = s
        else {
            return false;
        };
        if !logger(call) || call.arguments[0] != Value::Variable(id) {
            return false;
        }
        let mut rest = std::collections::HashSet::new();
        for arg in &call.arguments[1..] {
            arg.used_variables(&mut rest);
        }
        if rest.contains(&id) {
            return false;
        }
        used = true;
    }
    used
}

pub(crate) fn recover(dex: &DexFile<'_>, host: &str, graph: &mut Graph) {
    for i in 0..graph.nodes.len() {
        if !graph.nodes[i].active {
            continue;
        }
        for j in 0..graph.nodes[i].statements.len() {
            let Statement::Assign {
                lhs,
                rhs: rhs @ Value::Invoke(inv),
                ..
            } = &graph.nodes[i].statements[j]
            else {
                continue;
            };
            let is_log = logger(inv);
            let Some(value) = simple_name(dex, host, if is_log { &inv.arguments[0] } else { rhs })
            else {
                continue;
            };
            if !is_log && !lhs.is_some_and(|id| log_only(graph, id)) {
                continue;
            }
            if let Statement::Assign { rhs, .. } = &mut graph.nodes[i].statements[j] {
                if is_log {
                    if let Value::Invoke(call) = rhs {
                        call.arguments[0] = value
                    }
                } else {
                    *rhs = value
                }
            }
        }
    }
}

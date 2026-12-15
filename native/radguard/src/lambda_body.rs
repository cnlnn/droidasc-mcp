//! Recover a lambda implementation in a desugared SAM.
//! The original DEX method and call graph remain intact. Do not guess an
//! implementation from the synthetic name when its definition is unavailable.
use std::collections::{HashMap, HashSet};

use crate::dataflow;
use crate::dex::{DexFile, EncodedMethod, ResolvedMethod, instruction::Operands};
use crate::graph::Graph;
use crate::ir::{
    AssignKind, InvokeExpression, InvokeKind, MethodReference, Statement, Value,
    opcode::lower_method_with_resolved,
};
mod captured;
mod closed;
mod delegate;
pub(crate) use closed::{can_check_adapter, verify_local_adapters};

pub(crate) struct HostCallback {
    pub interface: String,
    pub name: String,
    pub parameters: Vec<String>,
    pub result: String,
    pub calls: Vec<ForwardCall>,
    pub exceptions: Vec<String>,
}

pub(crate) struct ForwardCall {
    pub receiver: Option<usize>,
    pub target: MethodReference,
    pub args: Vec<ForwardArg>,
}

pub(crate) enum ForwardArg {
    Capture(usize),
    This,
    Parameter {
        index: usize,
        cast: Option<String>,
        unbox: Option<MethodReference>,
    },
}

pub(crate) fn captured_field(arg: &Value, ty: &str, graph: &Graph, owner: &str) -> bool {
    matches!(arg, Value::InstanceField(field)
        if matches!(field.object,Value::Variable(id) if graph.variables.is_this(id))
        && field.field.class.as_ref()==owner && field.field.ty.as_ref()==ty)
}

// An adapter stored in a local cannot be replaced at its use: doing so
// changes identity and capture timing. Retype only when every definition
// is a verified SAM and every read is an argument of the same interface.
pub(crate) fn recover_local_callbacks(
    dex: &DexFile<'_>,
    host: &str,
    method: u32,
    graph: &mut Graph,
) {
    let mut candidates = HashMap::new();
    for (id, info) in graph.variables.iter() {
        let Some(ty) = info.ty.as_deref() else {
            continue;
        };
        if !graph.variables.is_declared(id)
            && (ty.contains("-$$Lambda$") || ty.contains("$$ExternalSyntheticLambda"))
            && let Some(class) = dex.class(ty)
            && let [interface] = class.interfaces.as_slice()
            && let Ok(interface) = dex.type_descriptor(*interface)
        {
            candidates.insert(id, (ty.to_string(), interface.to_string(), false, false));
        }
    }
    if candidates.is_empty() {
        return;
    }
    let mut used = Vec::new();
    for stmt in graph.rpo.iter().flat_map(|&n| &graph.nodes[n].statements) {
        let call = match stmt {
            Statement::Assign {
                rhs: Value::Invoke(v),
                ..
            }
            | Statement::Return(Some(Value::Invoke(v))) => Some(v.as_ref()),
            _ => None,
        };
        if let Some(id) = stmt.defined_variable()
            && let Some((ty, interface, defined, _)) = candidates.get_mut(&id)
        {
            if call.is_some_and(|v| {
                v.kind == InvokeKind::Direct
                    && v.method.name == "<init>"
                    && v.method.class == *ty
                    && matches!(&v.base,Value::NewInstance{ty:t} if t==ty)
                    && v.arguments.iter().zip(&v.method.parameters).all(|(a, t)| {
                        captured_field(a, t, graph, host)
                            || matches!(a,Value::Variable(p)
                        if graph.variables.is_this(*p) && t==host)
                    })
                    && host_callback(dex, host, method, v, interface).is_some()
            }) {
                *defined = true;
            } else {
                candidates.remove(&id);
            }
        }
        stmt.collect_used_variables_vec(&mut used);
        for &id in &used {
            let Some((_, interface, _, read)) = candidates.get_mut(&id) else {
                continue;
            };
            let direct = call.is_some_and(|v| {
                v.arguments
                    .iter()
                    .zip(&v.method.parameters)
                    .filter(|(a, t)| **a == Value::Variable(id) && *t == interface)
                    .count()
                    == used.iter().filter(|&&p| p == id).count()
            });
            if direct {
                *read = true;
            } else {
                candidates.remove(&id);
            }
        }
        used.clear();
        if candidates.is_empty() {
            return;
        }
    }
    for (id, (_, interface, defined, read)) in candidates {
        if defined
            && read
            && let Some(var) = graph.variables.get_mut(id)
        {
            var.ty = Some(interface.into());
        }
    }
}

// Prove the trampoline before optimization: no discarded effects, conversions
// or permuted arguments, including the receiver and both halves of wide values.
pub(crate) fn forwarded_method<'d>(
    dex: &'d DexFile<'_>,
    method: &EncodedMethod,
) -> Option<(&'d EncodedMethod, ResolvedMethod<'d>)> {
    let m = dex.method(method.method_idx).ok()?;
    let static_bridge = method.access_flags & 8 != 0;
    if method.access_flags & 0x21520 != 0x1000
        || if static_bridge {
            !m.name.starts_with("$r8$lambda$")
        } else {
            !m.name.starts_with("lambda$")
        }
    {
        return None;
    }
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    let ops = code.decode().ok()?;
    let (call, rest) = ops.split_first()?;
    let forwarded = call.invocation().ok()?;
    if !matches!(forwarded.opcode, 0x70 | 0x71)
        || !forwarded.forwards(code.registers_size.checked_sub(code.ins_size)?..code.registers_size)
        || !crate::dex::instruction::returns_invoke_result(rest, m.return_type)
    {
        return None;
    }
    let index = forwarded.index;

    let callee = dex.method(index).ok()?;
    let instance = matches!(call.opcode, 0x70 | 0x76);
    let parameters = if instance && static_bridge {
        let (receiver, rest) = m.parameter_type_indices.split_first()?;
        if dex.type_descriptor(*receiver).ok()? != m.class {
            return None;
        }
        rest
    } else {
        m.parameter_type_indices
    };
    if (!static_bridge && !instance)
        || callee.class != m.class
        || callee.name.starts_with("$r8$")
        || !(callee.name.starts_with("lambda$") || callee.name.contains("$lambda$"))
        || callee.return_type != m.return_type
        || callee.parameter_type_indices != parameters
    {
        return None;
    }
    let target = dex
        .class(m.class)?
        .direct_methods
        .iter()
        .find(|t| t.method_idx == index)?;
    let flags = target.access_flags;
    if flags & 0x20528 != if instance { 0 } else { 8 }
        || (instance && flags & 7 != 2)
        || !(flags & 0x1000 != 0 || (callee.name.contains("$lambda$") && flags & 0x17 == 0x12))
    {
        return None;
    }
    Some((target, callee))
}

// R8 drops the Throws attribute on the synthetic bridge even when the
// implementation retains it.
pub(crate) fn bridge_exceptions(dex: &DexFile<'_>, method: &EncodedMethod) -> Option<Vec<String>> {
    if method.access_flags & 8 == 0 {
        return None;
    }
    let (target, callee) = forwarded_method(dex, method)?;
    let host = dex.class(callee.class)?;
    let index = target.method_idx;
    let annotations = dex.method_annotations(host).ok()?;
    crate::recovery::declared_throws(dex, annotations.get(&index)?).ok()
}

// Rebuild the anonymous listener at the call site, where access to the
// enclosing instance is legal. Match raw IR: even a dead store or extra
// call in the constructor disqualifies a seemingly trivial adapter.
pub(crate) fn host_callback(
    dex: &DexFile<'_>,
    host: &str,
    host_method: u32,
    creation: &InvokeExpression,
    interface: &str,
) -> Option<HostCallback> {
    let init = &creation.method;
    let class = dex.class(&init.class)?;
    let ([ctor], [sam], [implemented]) = (
        class.direct_methods.as_slice(),
        class.virtual_methods.as_slice(),
        class.interfaces.as_slice(),
    ) else {
        return None;
    };
    let implemented = dex.type_descriptor(*implemented).ok()?;
    let lambda = class.access_flags & 0x1010 == 0x1010
        && (init.class.contains("-$$Lambda$") || init.class.contains("$$ExternalSyntheticLambda"));
    if !lambda {
        use crate::dex::EncodedValue;
        let mut owner = false;
        let mut anonymous = false;
        for annotation in dex.class_annotations(class).ok()? {
            let ty = dex.type_descriptor(annotation.type_idx).ok()?;
            for element in annotation.elements {
                match (ty, dex.string(element.name_idx).ok()?, element.value) {
                    ("Ldalvik/annotation/EnclosingMethod;", "value", EncodedValue::Method(id)) => {
                        owner = id == host_method && dex.method(id).ok()?.class == host
                    }
                    ("Ldalvik/annotation/InnerClass;", "name", EncodedValue::Null) => {
                        anonymous = true
                    }
                    _ => {}
                }
            }
        }
        if !owner || !anonymous || implemented != interface {
            return None;
        }
    }
    if !class.static_fields.is_empty()
        || class.instance_fields.len() != init.parameters.len()
        || dex.class_superclass(class).ok()?? != "Ljava/lang/Object;"
        || (implemented != interface && interface != "Ljava/lang/Object;")
        || init.parameters.len() != creation.arguments.len()
        || sam.access_flags & (0x20000 | 0x20 | 0x8 | 1) != 1
    {
        return None;
    }
    let constructor = dex.method(ctor.method_idx).ok()?;
    let method = dex.method(sam.method_idx).ok()?;
    if constructor.name != "<init>"
        || constructor.descriptor != format!("({})V", init.parameters.concat())
        || ctor.access_flags & (0x20000 | 0x20 | 0x8) != 0
        || method.class != init.class
        || constructor.class != init.class
    {
        return None;
    }
    let raw = |m: &EncodedMethod, resolved| {
        if !dex.code(m).ok()??.tries.is_empty() {
            return None;
        }
        let lowered = lower_method_with_resolved(dex, m, resolved, true).ok()??;
        (lowered.blocks.len() == 1).then(|| Graph::from_lowered(lowered))
    };
    let setup = raw(ctor, constructor)?;
    let params = setup.variables.parameter_ids();
    let (receiver, values) = params.split_first()?;
    let (parent, stores) = match setup.nodes[setup.entry].statements.as_slice() {
        [
            Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(parent),
                ..
            },
            stores @ ..,
            Statement::Return(None),
        ] => (parent, stores),
        [
            stores @ ..,
            Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(parent),
                ..
            },
            Statement::Return(None),
        ] => (parent, stores),
        _ => return None,
    };
    if parent.kind != InvokeKind::Direct
        || parent.method.class != "Ljava/lang/Object;"
        || parent.method.name != "<init>"
        || !parent.arguments.is_empty()
        || parent.base != Value::Variable(*receiver)
        || stores.len() != init.parameters.len()
        || values.len() != stores.len()
    {
        return None;
    }
    let mut fields = Vec::new();
    for ((stmt, param), ty) in stores.iter().zip(values).zip(&init.parameters) {
        let Statement::InstancePut(store) = stmt else {
            return None;
        };
        let field = &store.field;
        if store.object != Value::Variable(*receiver)
            || store.value != Value::Variable(*param)
            || field.class.as_ref() != init.class
            || field.ty.as_ref() != ty
            || fields.contains(&field)
            || !class.instance_fields.iter().any(|f| {
                f.access_flags & 0x10 != 0
                    && dex.field(f.field_idx).is_ok_and(|v| {
                        v.class == init.class && v.name == field.name.as_ref() && v.ty == ty
                    })
            })
        {
            return None;
        }
        fields.push(field);
    }
    // SAM bridges can cast an erased Object and unbox it before the call.
    // Refuse monitors and hidden control flow before optimization; the final
    // expression must still forward every capture and parameter in order.
    for ins in dex.code(sam).ok()??.decode().ok()? {
        if !matches!(ins.opcode, 0x00..=0x0c | 0x0e..=0x11 | 0x1f | 0x52..=0x58
            | 0x6e | 0x71 | 0x72 | 0x74 | 0x77 | 0x78)
        {
            return None;
        }
    }
    let mut body = raw(sam, method)?;
    dataflow::optimize_for_decompilation_enhanced(&mut body, method.return_type);
    let inputs = body.variables.parameter_ids();
    let (this, args) = inputs.split_first()?;
    let parameters = method
        .parameter_type_indices
        .iter()
        .map(|&i| dex.type_descriptor(i).ok().map(str::to_owned))
        .collect::<Option<Vec<_>>>()?;
    let capture = |value: &Value| {
        let Value::InstanceField(read) = value else {
            return None;
        };
        if read.object != Value::Variable(*this) {
            return None;
        }
        fields.iter().position(|&f| f == &read.field)
    };
    let statements = &body.nodes[body.entry].statements;
    let result = method.return_type;
    let mut calls = Vec::new();
    let mut exceptions = Vec::new();
    for (i, stmt) in statements.iter().enumerate() {
        let last = i + 1 == statements.len();
        let call = match stmt {
            Statement::Return(None) if last && result == "V" => break,
            Statement::Return(Some(Value::Invoke(v)))
                if last
                    && result != "V"
                    && (v.method.return_type == result
                        || (result == "Ljava/lang/Object;"
                            && v.method.return_type.starts_with(['L', '[']))) =>
            {
                v
            }
            Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(v),
                ..
            } if !last
                && result == "V"
                && (v.method.return_type == "V" || (lambda && v.kind == InvokeKind::Virtual)) =>
            {
                v
            }
            _ => return None,
        };
        let target = &call.method;
        let receiver = match call.kind {
            InvokeKind::Static if target.class == host => None,
            InvokeKind::Virtual | InvokeKind::Interface => {
                let id = capture(&call.base)?;
                if init.parameters[id] != target.class
                    // No overload choice for a zero-argument virtual call,
                    // including one inherited from the capture's superclass.
                    && !(lambda && call.kind == InvokeKind::Virtual
                        && target.parameters.is_empty()
                        && dex.class_superclass(dex.class(&init.parameters[id])?).ok()??
                            == target.class)
                {
                    return None;
                }
                Some(id)
            }
            _ => return None,
        };
        if target.class == host {
            let descriptor = format!("({}){}", target.parameters.concat(), target.return_type);
            if !(target.name.starts_with("lambda$") || target.name.starts_with("$r8$lambda$")) {
                return None;
            }
            let bridge = dex.class(host)?.methods().find(|m| {
                m.access_flags & 0x1000 != 0
                    && (m.access_flags & 8 != 0) == receiver.is_none()
                    && dex
                        .method(m.method_idx)
                        .is_ok_and(|v| v.name == target.name && v.descriptor == descriptor)
            })?;
            exceptions = bridge_exceptions(dex, bridge).unwrap_or_default();
        } else if lambda && call.kind != InvokeKind::Interface {
            // Bound method references can implement void SAMs by discarding
            // the result of a virtual call. Keep dispatch on the exact
            // captured type and retain the original adapter's package access.
            if call.kind != InvokeKind::Virtual
                || receiver.is_none()
                || target.name.starts_with('<')
                || !same_package(&init.class, host)
            {
                return None;
            }
        }
        if target.parameters.len() != call.arguments.len() {
            return None;
        }
        let mut forwarded = Vec::new();
        for (actual, expected) in call.arguments.iter().zip(&target.parameters) {
            if let Some(id) = capture(actual) {
                if &init.parameters[id] != expected {
                    return None;
                }
                forwarded.push(ForwardArg::Capture(id));
                continue;
            }
            if *actual == Value::Variable(*this) && !lambda && expected == implemented {
                forwarded.push(ForwardArg::This);
                continue;
            }
            let mut value = actual;
            let unbox = if let Value::Invoke(convert) = value {
                if convert.kind != InvokeKind::Virtual
                    || !convert.arguments.is_empty()
                    || !convert.method.parameters.is_empty()
                    || !convert.method.class.starts_with("Ljava/lang/")
                    || !convert.method.name.ends_with("Value")
                {
                    return None;
                }
                value = &convert.base;
                Some(convert.method.clone())
            } else {
                None
            };
            let cast = if let Value::CheckCast(cast) = value {
                value = &cast.value;
                Some(cast.descriptor.clone())
            } else {
                None
            };
            let Value::Variable(id) = value else {
                return None;
            };
            let index = args.iter().position(|p| p == id)?;
            let ty = cast.as_ref().unwrap_or(parameters.get(index)?);
            if unbox.as_ref().is_some_and(|m| &m.class != ty)
                || expected != unbox.as_ref().map_or(ty, |m| &m.return_type)
            {
                return None;
            }
            forwarded.push(ForwardArg::Parameter { index, cast, unbox });
        }
        calls.push(ForwardCall {
            receiver,
            target: target.clone(),
            args: forwarded,
        });
    }
    if calls.is_empty() || lambda && calls.len() != 1 {
        return None;
    }
    Some(HostCallback {
        interface: implemented.into(),
        name: method.name.into(),
        parameters,
        result: result.into(),
        calls,
        exceptions,
    })
}

pub(crate) fn tail(body: &[Statement]) -> Option<&InvokeExpression> {
    match body {
        [Statement::Return(Some(Value::Invoke(call)))] => Some(call),
        [
            Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(call),
                ..
            },
            Statement::Return(None),
        ] if call.method.return_type == "V" => Some(call),
        _ => None,
    }
}

use crate::recovery::{inert_hierarchy, readable_field, same_package, visible_call};

pub(crate) fn resolve<'d>(
    dex: &'d DexFile<'_>,
    m: &MethodReference,
    kind: InvokeKind,
    closed_adapter: bool,
) -> Option<(&'d EncodedMethod, ResolvedMethod<'d>)> {
    let r8 = m.name.starts_with("$r8$lambda$");
    if !(m.name.starts_with("lambda$") || r8) {
        return None;
    }
    let host = dex.class(&m.class)?;
    let methods = match kind {
        InvokeKind::Static => {
            if !closed_adapter {
                inert_hierarchy(dex, &m.class)?;
            }
            &host.direct_methods
        }
        InvokeKind::Virtual if !r8 => &host.virtual_methods,
        _ => return None,
    };
    let proto = format!("({}){}", m.parameters.concat(), m.return_type);
    let mut found = None;
    for method in methods {
        let target = dex.method(method.method_idx).ok()?;
        if target.class == m.class && target.name == m.name && target.descriptor == proto {
            let flags = method.access_flags;
            if found.is_some()
                || flags & 0x21522 != 0x1000
                || (flags & 8 != 0) != (kind == InvokeKind::Static)
                // The closed-adapter proof additionally rules out any DEX
                // subclass for a non-final virtual bridge.
                || (kind == InvokeKind::Virtual && (host.access_flags | flags) & 0x10 == 0 && !closed_adapter)
            {
                return None;
            }
            found = Some((method, target));
        }
    }
    let (method, target) = found?;
    if r8 || kind == InvokeKind::Virtual {
        return forwarded_method(dex, method);
    }
    Some((method, target))
}

fn implementation(
    dex: &DexFile<'_>,
    m: &MethodReference,
    kind: InvokeKind,
    closed_adapter: bool,
) -> Option<(Graph, bool)> {
    let (method, target) = resolve(dex, m, kind, closed_adapter)?;
    let graph = implementation_body(dex, method, target, Body::Adapter)?;
    Some((graph, method.access_flags & 8 == 0))
}

enum Body {
    Adapter,
    PrivateTail,
    UnitCallback,
}

fn implementation_body(
    dex: &DexFile<'_>,
    method: &EncodedMethod,
    target: ResolvedMethod<'_>,
    mode: Body,
) -> Option<Graph> {
    let adapter = matches!(mode, Body::Adapter);
    let instance = method.access_flags & 8 == 0;
    let code = dex.code(method).ok()??;
    // A protected body cannot be spliced into a statement list. Keep its
    // complete graph, including catch predecessors, and bind only captures
    // from an exact zero-parameter adapter before the first protected range.
    let protected = !code.tries.is_empty();
    let full_graph = protected || matches!(mode, Body::UnitCallback);
    if protected
        && (!adapter
            || instance
            || method.access_flags & !0x10 != 0x100a
            || !target.return_type.starts_with('L'))
    {
        return None;
    }
    let mut delegates = Vec::new();
    let mut direct_tail = None;
    let ops = code.decode().ok()?;
    for (pos, ins) in ops.iter().enumerate() {
        match ins.opcode {
            0x27..=0x2a | 0x32..=0x3d if full_graph => (),
            // Monitors, branches, throws, special dispatch and payloads
            // cannot safely be reconstructed as a simple expression sequence.
            0x1d | 0x1e | 0x26..=0x2c | 0x32..=0x3d | 0x6f | 0x75 | 0xfa..=0xff => return None,
            0x52..=0x6d => {
                let (Operands::RegisterIndex { index, .. }
                | Operands::Registers2Index { index, .. }) = ins.operands
                else {
                    return None;
                };
                let field = dex.field(index).ok()?;
                if field.class == target.class {
                    if !instance
                        || !matches!(ins.opcode, 0x52..=0x58)
                        || !readable_field(dex, target.class, index)
                    {
                        return None;
                    }
                }
            }
            0x6e..=0x72 | 0x74..=0x78 => {
                let (Operands::Invoke { index, .. } | Operands::InvokeRange { index, .. }) =
                    ins.operands
                else {
                    return None;
                };
                let callee = dex.method(index).ok()?;
                if callee.class == target.class {
                    // A Compose body may call the public composable on its
                    // own file class. Never move a private or synthetic call.
                    let owner = dex.class(target.class)?;
                    let decl = owner.methods().find(|d| d.method_idx == index)?;
                    // A synthetic instance wrapper may simply supply a constant
                    // to a private helper on this. Only accept a tail transfer
                    // with no prior effects; validate the helper by the same
                    // straight-line visibility rules before moving its body.
                    if adapter
                        && instance
                        && matches!(ins.opcode, 0x70 | 0x76)
                        && decl.access_flags & !0x10 == 2
                        && !callee.name.starts_with('<')
                        && target.return_type == "V"
                        && callee.return_type == "V"
                        && pos + 2 == ops.len()
                        && ops[pos + 1].opcode == 0x0e
                        && ops[..pos].iter().all(|op| matches!(op.opcode, 0x12..=0x15))
                    {
                        direct_tail = Some((decl, callee));
                        continue;
                    }
                    if matches!(ins.opcode, 0x71 | 0x77) && decl.access_flags & 2 != 0 {
                        delegates.push(delegate::Delegate::resolve(dex, decl, callee)?);
                        continue;
                    }
                    if !visible_call(dex, target.class, index, ins.opcode) {
                        return None;
                    }
                }
                if matches!(ins.opcode, 0x70 | 0x76) && callee.name != "<init>" {
                    return None;
                }
            }
            _ => {}
        }
    }
    let lowered = lower_method_with_resolved(dex, method, target, true).ok()??;
    if full_graph && !delegates.is_empty()
        || protected && lowered.blocks.len() < 2
        || !full_graph && lowered.blocks.len() != 1
    {
        return None;
    }
    let mut graph = Graph::from_lowered(lowered);
    if !delegates.is_empty() {
        delegate::expand(&mut graph.nodes[graph.entry].statements, &delegates)?;
    }
    dataflow::optimize_for_decompilation_enhanced(&mut graph, target.return_type);
    if full_graph {
        return Some(graph);
    }
    let block = &mut graph.nodes[graph.entry];
    block.statements.retain(|s| !matches!(s, Statement::Nop));
    if !matches!(block.statements.last(), Some(Statement::Return(_))) {
        return None;
    }
    if let Some((decl, callee)) = direct_tail {
        let call = tail(&block.statements)?;
        if call.kind != InvokeKind::Direct
            || !matches!(call.base,Value::Variable(id) if graph.variables.is_this(id))
            || call.method.class != target.class
            || call.method.name != callee.name
            || !call
                .arguments
                .iter()
                .all(|v| matches!(v, Value::Variable(_) | Value::Constant(_)))
        {
            return None;
        }
        let body = implementation_body(dex, decl, callee, Body::PrivateTail)?;
        bind_tail(&mut graph, body, false)?;
    }
    Some(graph)
}

// A recovered SAM may in turn construct another callback. Reuse the same
// dispatch and accessibility proof instead of calling a hidden D8 trampoline.
pub(crate) fn nested_instance(
    dex: &DexFile<'_>,
    owner: &str,
    m: &MethodReference,
    closed: bool,
) -> Option<Graph> {
    if m.class == owner || !same_package(&m.class, owner) {
        return None;
    }
    let (graph, instance) = implementation(dex, m, InvokeKind::Virtual, closed)?;
    (instance && graph.variables.parameter_ids().len() == m.parameters.len() + 1).then_some(graph)
}

pub(crate) fn recover(
    dex: &DexFile<'_>,
    owner: &str,
    graph: &mut Graph,
    closed_adapter: bool,
) -> Option<()> {
    let class = dex.class(owner)?;
    if class.access_flags & 0x1010 != 0x1010 || class.interfaces.len() != 1 || graph.rpo.len() != 1
    {
        return None;
    }
    let block = &graph.nodes[graph.entry];
    let call = tail(&block.statements)?;
    if !same_package(&call.method.class, owner) || owner == call.method.class {
        return None;
    }
    if closed_adapter
        && call.kind == InvokeKind::Static
        && call.method.return_type == "Lkotlin/Unit;"
        && let Some(restored) = captured::unit_callback(dex, owner, graph, call)
    {
        *graph = restored;
        return Some(());
    }
    let (body, instance) = implementation(dex, &call.method, call.kind, closed_adapter)?;
    if body.nodes.len() > 1 {
        if !closed_adapter || instance || call.kind != InvokeKind::Static {
            return None;
        }
        let restored = captured::bind(dex, owner, graph, call, body, None)?;
        *graph = restored;
        return Some(());
    }
    bind_tail(graph, body, instance)
}

fn bind_tail(graph: &mut Graph, mut body: Graph, check_receiver: bool) -> Option<()> {
    let block = &mut graph.nodes[graph.entry];
    let call = tail(&block.statements)?;
    let params = body.variables.parameter_ids();
    let receiver =
        matches!(call.kind, InvokeKind::Virtual | InvokeKind::Direct).then_some(&call.base);
    if params.len() != receiver.iter().len() + call.arguments.len() {
        return None;
    }
    let code = &mut body.nodes[body.entry].statements;
    let mut defined: HashSet<_> = params.iter().copied().collect();
    for stmt in code.iter() {
        if !stmt.used_variables().is_subset(&defined) {
            return None;
        }
        if let Some(id) = stmt.defined_variable()
            && !defined.insert(id)
        {
            return None;
        }
    }
    // Bind arguments left-to-right, including unused casts. Never substitute
    // an expression into several uses or merge caller/callee register IDs.
    let mut names = HashMap::new();
    let mut statements = Vec::new();
    for (&id, arg) in params
        .iter()
        .zip(receiver.into_iter().chain(&call.arguments))
    {
        if let Value::Variable(src) = arg
            && graph.variables.get(*src)?.ty == body.variables.get(id)?.ty
        {
            names.insert(id, *src);
            continue;
        }
        let local = graph.variables.temporary();
        graph.variables.get_mut(local)?.ty = body.variables.get(id)?.ty.clone();
        names.insert(id, local);
        statements.push(Statement::Assign {
            lhs: Some(local),
            rhs: arg.clone(),
            kind: AssignKind::Normal,
        });
    }
    // invokevirtual and invoke-direct check the receiver after argument
    // evaluation, even for a body that never dereferences its receiver.
    if check_receiver {
        statements.push(Statement::Assign {
            lhs: None,
            rhs: Value::Invoke(Box::new(InvokeExpression {
                kind: InvokeKind::Static,
                base: Value::BaseClass {
                    name: "java.util.Objects".into(),
                },
                method: MethodReference {
                    class: "Ljava/util/Objects;".into(),
                    name: "requireNonNull".into(),
                    parameters: vec!["Ljava/lang/Object;".into()],
                    return_type: "Ljava/lang/Object;".into(),
                },
                arguments: vec![Value::Variable(names[params.first()?])],
            })),
            kind: AssignKind::Normal,
        });
    }
    for mut stmt in code.drain(..) {
        stmt.remap_used_variables(&mut |id| names[&id]);
        if let Some(id) = stmt.defined_variable() {
            let local = graph.variables.temporary();
            graph.variables.get_mut(local)?.ty = body.variables.get(id)?.ty.clone();
            names.insert(id, local);
            stmt.replace_defined_variable(local);
        }
        statements.push(stmt);
    }
    block.statements = statements;
    Some(())
}

//! Lower stateless value-class bridges only when their actual DEX body
//! proves the operation and invoking the owner cannot run initialization.
use crate::dex::{DexFile, EncodedMethod, instruction::Operands};
use crate::graph::{Graph, Node};
use crate::ir::{
    BinaryOp, InvokeKind, MethodReference, Statement, Value, VariableId,
    opcode::lower_method_with_resolved,
};
use std::collections::HashMap;
use crate::ir::outline::Forward;
mod mask;
pub(crate) mod class_name;

pub fn is_candidate(owner: &str, name: &str, descriptor: &str) -> bool {
    crate::decompiler::exact_calls::candidate(name)
        || (name == "<init>" && descriptor.ends_with("ILkotlin/jvm/internal/DefaultConstructorMarker;)V"))
        || is_outline(owner, name)
}

pub fn is_outline(owner: &str, name: &str) -> bool {
    owner.contains("$$ExternalSyntheticApiModelOutline")
        || (owner.ends_with("$-CC;") && name.starts_with("$default$"))
}

pub(crate) enum Plan {
    Mask(mask::Program),
    Forward(Forward),
    Defaults {
        target: MethodReference,
        choices: Vec<(usize, i64, Value)>,
        instance: bool,
    },
    Identity,
    Guarded {
        params: Vec<VariableId>,
        tests: [(Value, bool); 2],
        actions: Vec<Value>,
    },
}

#[derive(Default)]
pub struct Bridges {
    plans: HashMap<String, Plan>,
    pub(crate) external: crate::decompiler::exact_calls::External,
    undeclared: std::collections::HashSet<String>,
}

impl Bridges {
    pub fn collect_exact(&mut self, dex: &DexFile<'_>, owner: &str) {
        if let Some(class) = dex.class(owner) {
            self.external.collect(dex, class, owner);
        }
    }

    pub fn record_throws(&mut self, dex:&DexFile<'_>, owner:&str, name:&str, proto:&str) {
        let Some(class)=dex.class(owner) else{return};
        let Some(method)=class.virtual_methods.iter().find(|m|
            dex.method(m.method_idx).is_ok_and(|r|r.class==owner && r.name==name && r.descriptor==proto)) else{return};
        let Ok(annotations)=dex.method_annotations(class) else{return};
        if annotations.get(&method.method_idx).is_none_or(|list|list.iter().all(|a|
            dex.type_descriptor(a.type_idx).is_ok_and(|ty|
                !matches!(ty,"Ldalvik/annotation/Throws;"|"Ldalvik/annotation/Signature;")))){
            self.undeclared.insert(format!("{owner}->{name}{proto}"));
        }
    }

    pub(crate) fn lacks_throws(&self, m:&MethodReference)->bool {
        !self.undeclared.is_empty() && self.undeclared.contains(&format!(
            "{}->{}({}){}",m.class,m.name,m.parameters.concat(),m.return_type))
    }
    pub fn add_mask_call(&mut self, dex:&DexFile<'_>, owner:&str, name:&str, proto:&str) {
        let key = format!("{owner}->{name}{proto}");
        if !self.plans.contains_key(&key)
            && let Some(program) = mask::Program::resolve(dex,owner,name,proto)
        {
            self.plans.insert(key,Plan::Mask(program));
        }
    }
    pub fn add(&mut self, dex: &DexFile<'_>, caller: &DexFile<'_>, name: &str) {
        let Some(class) = dex.class(name) else { return };
        if !std::ptr::eq(dex, caller) {
            self.external.collect(dex, class, name);
        }
        let inert = crate::recovery::stateless_holder(dex, class);

        for method in &class.direct_methods {
            let Ok(m) = dex.method(method.method_idx) else {
                continue;
            };
            if inert && m.class == name && is_outline(name,m.name)
                && class.access_flags & 0x1201 == 0x1001 && class.instance_fields.is_empty()
                && method.access_flags & 0x20529 == 9
            {
                let forward = if name.ends_with("$-CC;") {
                    Forward::parameter_check(dex,caller,method,m)
                } else {
                    Forward::platform(dex,method.method_idx,m)
                };
                if let Some(forward) = forward {
                    self.plans.insert(format!("{name}->{}{}", m.name, m.descriptor),Plan::Forward(forward));
                }
            } else if m.class == name && class.access_flags & 1 != 0
                && (m.name.ends_with("$default") ||
                    (m.name == "<init>" && m.descriptor.ends_with("ILkotlin/jvm/internal/DefaultConstructorMarker;)V"))) {
                if let Some(plan) = defaults(dex, method) {
                    self.plans
                        .insert(format!("{name}->{}{}", m.name, m.descriptor), plan);
                }
            } else if inert
                && m.class == name
                && matches!(m.name, "constructor-impl" | "set-impl")
                && let Some(plan) = analyze(dex, caller, method)
            {
                self.plans
                    .insert(format!("{name}->{}{}", m.name, m.descriptor), plan);
            }
        }
    }
    pub(crate) fn get(&self, m: &MethodReference) -> Option<&Plan> {
        if self.plans.is_empty() || !(m.name.ends_with("-impl") || m.name.ends_with("$default")
            || m.name == "<init>" || is_outline(&m.class,&m.name)) {
            return None;
        }
        self.plans.get(&format!(
            "{}->{}({}){}",
            m.class,
            m.name,
            m.parameters.concat(),
            m.return_type
        ))
    }
}

impl Plan {
    pub(crate) fn expand_defaults(&self, args: &[Value]) -> Option<(&MethodReference, Option<Value>, Vec<Value>)> {
        use crate::ir::{Constant, ConstantValue};
        let [
            actual @ ..,
            Value::Constant(Constant {
                value:
                    ConstantValue::Integer {
                        value: mask,
                        ty: "I",
                    },
            }),
            Value::Constant(Constant {
                value: ConstantValue::Integer { value: 0, .. },
            }),
        ] = args
        else {
            return None;
        };
        if let Self::Mask(program) = self {
            let (target, values) = program.expand(actual,*mask)?;
            return Some((target, None, values));
        }
        let Self::Defaults { target, choices, instance } = self else {
            return None;
        };
        if actual.len() != target.parameters.len() + usize::from(*instance) {
            return None;
        }
        let mut values = actual.to_vec();
        for (index, bit, default) in choices {
            if mask & bit != 0 {
                // The original call evaluates its placeholder before applying
                // the mask. Never discard a potentially observable expression.
                if !matches!(values[*index], Value::Variable(_) | Value::Constant(_)) {
                    return None;
                }
                values[*index] = default.clone();
            }
        }
        let receiver = instance.then(|| values.remove(0));
        Some((target, receiver, values))
    }
}

// Kotlin extension receivers shift the bit positions. Read the tested bit
// and its assigned parameter independently from each verified diamond.
fn defaults(dex: &DexFile<'_>, method: &EncodedMethod) -> Option<Plan> {
    use crate::ir::{Constant, ConstantValue};
    let m = dex.method(method.method_idx).ok()?;
    let constructor = m.name == "<init>";
    let (name, marker_type, invoke_kind) = if constructor {
        ("<init>", "Lkotlin/jvm/internal/DefaultConstructorMarker;", InvokeKind::Direct)
    } else {
        (m.name.strip_suffix("$default")?, "Ljava/lang/Object;", InvokeKind::Static)
    };
    if name.ends_with("$default") || name.contains('-')
        || method.access_flags & 0x21028 != (if constructor { 0x1000 } else { 0x1008 })
        || (constructor && method.access_flags & 1 == 0)
    {
        return None;
    }
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    let mut calls = 0;
    for op in code.decode().ok()? {
        match op.opcode {
            0x70 | 0x76 if constructor => calls += 1,
            0x6e | 0x74 | 0x71 | 0x77 if !constructor => calls += 1,
            0x00..=0x0c | 0x0e..=0x1b | 0x38 | 0x39 | 0x95 | 0xb5 | 0xd5 | 0xdd => (),
            _ => return None,
        }
    }
    if calls != 1 {
        return None;
    }
    let mut g = Graph::from_lowered(lower_method_with_resolved(dex, method, m, true).ok()??);
    crate::dataflow::optimize_for_decompilation_enhanced(&mut g, m.return_type);
    let ids = g.variables.parameter_ids();
    let [args @ .., mask, _] = ids.get(usize::from(constructor)..)? else {
        return None;
    };
    let [types @ .., mask_ty, marker] = m.parameter_type_indices else {
        return None;
    };
    if g.entry != 0
        || types.len() != args.len()
        || dex.type_descriptor(*mask_ty).ok()? != "I"
        || dex.type_descriptor(*marker).ok()? != marker_type
    {
        return None;
    }
    if constructor {
        // A narrowed argument expression could bind a different overload
        // after removing the marker. Keep ambiguous calls in DEX form.
        for other in &dex.class(m.class)?.direct_methods {
            let candidate = dex.method(other.method_idx).ok()?;
            if candidate.name == "<init>" && other.access_flags & 0x1000 == 0
                && candidate.parameter_type_indices != types
                && (candidate.parameter_type_indices.len() == types.len()
                    || other.access_flags & 0x80 != 0)
            {
                return None;
            }
        }
    }
    let (end, blocks) = g.nodes.split_last()?;
    let call = match end.statements.as_slice() {
        [Statement::Return(Some(Value::Invoke(c)))] => c,
        [
            Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(c),
                ..
            },
            Statement::Return(None),
        ] if m.return_type == "V" => c,
        _ => return None,
    };
    let target = &call.method;
    let instance = !constructor && call.kind == InvokeKind::Virtual;
    let class = dex.class(m.class)?;
    let (params, forwarded, candidates) = if instance {
        // A member default bridge has an explicit first receiver. Removing
        // invokestatic is legal only when it cannot trigger initialization.
        let (receiver, params) = types.split_first()?;
        if dex.type_descriptor(*receiver).ok()? != m.class
            || call.base != Value::Variable(*args.first()?)
            || class.access_flags & 0x210 != 0x10
            || !crate::recovery::stateless_holder(dex, class)

        {
            return None;
        }
        for other in class.methods() {
            let r = dex.method(other.method_idx).ok()?;
            if r.name == name && r.parameter_type_indices != params
                && (r.parameter_type_indices.len() == params.len() || other.access_flags & 0x80 != 0)
            {
                return None;
            }
        }
        (params, &args[1..], &class.virtual_methods)
    } else {
        (types, args, &class.direct_methods)
    };
    let target_access = if constructor || instance { 0x1 } else { 0x9 };
    if (!instance && call.kind != invoke_kind)
        || (constructor && (!g.variables.is_this(ids[0]) || call.base != Value::Variable(ids[0])))
        || target.class != m.class
        || target.name != name
        || target.return_type != m.return_type
        || !call.arguments.iter().eq(forwarded
            .iter()
            .copied()
            .map(Value::Variable)
            .collect::<Vec<_>>()
            .iter())
        || !candidates.iter().any(|t| {
            t.access_flags & 0x1009 == target_access
                && dex.method(t.method_idx).is_ok_and(|r| {
                    r.name == name
                        && r.parameter_type_indices == params
                        && r.return_type == m.return_type
                })
        })
        || target.parameters.len() != params.len()
        || !target
            .parameters
            .iter()
            .zip(params)
            .all(|(t, i)| dex.type_descriptor(*i).ok() == Some(t))
    {
        return None;
    }
    if blocks.is_empty() || blocks.len() % 2 != 0 {
        return None;
    }
    let mut choices = Vec::new();
    for (i, pair) in blocks.chunks_exact(2).enumerate() {
        let [
            Statement::Condition {
                op: BinaryOp::Equal,
                left: Value::Binary(b),
                right: None,
            },
        ] = pair[0].statements.as_slice()
        else {
            return None;
        };
        if b.op != BinaryOp::And
            || b.left != Value::Variable(*mask)
            || pair[0].branch_true != Some(2 * i + 2)
            || pair[0].branch_false != Some(2 * i + 1)
            || pair[1].successors != [2 * i + 2]
        {
            return None;
        }
        let Value::Constant(Constant {
            value:
                ConstantValue::Integer {
                    value: bit,
                    ty: "I",
                },
        }) = b.right
        else {
            return None;
        };
        let [
            Statement::Assign {
                lhs: Some(id),
                rhs: default @ Value::Constant(_),
                ..
            },
        ] = pair[1].statements.as_slice()
        else {
            return None;
        };
        let index = args.iter().position(|v| v == id)?;
        if !(bit as u32).is_power_of_two() || (instance && index == 0) {
            return None;
        }
        choices.push((index, bit, default.clone()));
    }
    Some(Plan::Defaults { target:target.clone(), choices, instance })
}

fn analyze(dex: &DexFile<'_>, caller: &DexFile<'_>, method: &EncodedMethod) -> Option<Plan> {
    let m = dex.method(method.method_idx).ok()?;
    if method.access_flags & (0x20000 | 0x20 | 0x8) != 8 {
        return None;
    }
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    let ops = code.decode().ok()?;
    if m.name == "constructor-impl" {
        let [op] = ops.as_slice() else { return None };
        let [param] = m.parameter_type_indices else {
            return None;
        };
        return (dex.type_descriptor(*param).ok()? == m.return_type
            && matches!(op.opcode, 0xf..=0x11)
            && op.operands == Operands::Register(code.registers_size.checked_sub(code.ins_size)?))
        .then_some(Plan::Identity);
    }
    if m.return_type != "V"
        || !m
            .parameter_type_indices
            .iter()
            .all(|&i| dex.type_descriptor(i).is_ok_and(|t| t.starts_with('L')))
    {
        return None;
    }
    if ops.iter().any(|op| {
        !matches!(
            op.opcode,
            0x00..=0x0c | 0x0e | 0x38 | 0x39 | 0x71 | 0x72 | 0x77 | 0x78
        )
    }) {
        return None;
    }
    let lowered = lower_method_with_resolved(dex, method, m, true).ok()??;
    if lowered.blocks.len() != 4 {
        return None;
    }
    let mut graph = Graph::from_lowered(lowered);
    crate::dataflow::optimize_for_decompilation_enhanced(&mut graph, "V");
    let params = graph.variables.parameter_ids();
    // Both tests jump to the same update block, or return without updating.
    let [first, second, body, end] = graph.nodes.as_slice() else {
        return None;
    };
    if graph.entry != 0
        || body.successors != [3]
        || !matches!(end.statements.as_slice(), [Statement::Return(None)])
    {
        return None;
    }
    let test = |n: &Node, other: usize| {
        let [
            Statement::Condition {
                op,
                left: Value::Invoke(call),
                right: None,
            },
        ] = n.statements.as_slice()
        else {
            return None;
        };
        if call.method.return_type != "Z"
            || !matches!(op, BinaryOp::Equal | BinaryOp::NotEqual)
            || !matches!((n.branch_true,n.branch_false),(Some(2),Some(o))|(Some(o),Some(2)) if o==other)
        {
            return None;
        }
        Some((
            Value::Invoke(call.clone()),
            (*op == BinaryOp::Equal) == (n.branch_true == Some(2)),
        ))
    };
    let tests = [test(first, 1)?, test(second, 3)?];
    let mut actions = Vec::new();
    for s in &body.statements {
        let Statement::Assign {
            lhs: None,
            rhs: Value::Invoke(call),
            ..
        } = s
        else {
            return None;
        };
        actions.push(Value::Invoke(call.clone()));
    }
    let mut pending: Vec<_> = tests.iter().map(|v| &v.0).chain(&actions).collect();
    while let Some(v) = pending.pop() {
        match v {
            Value::Variable(id) if params.contains(id) => (),
            Value::Invoke(call) => {
                let t = &call.method;
                let scope = if dex.class(&t.class).is_some() {
                    dex
                } else {
                    caller
                };
                let owner = scope.class(&t.class)?;
                let proto = format!("({}){}", t.parameters.concat(), t.return_type);
                if owner.access_flags & 1 == 0
                    || t.name.contains('-')
                    || !owner.methods().any(|m| {
                        m.access_flags & 1 != 0
                            && scope
                                .method(m.method_idx)
                                .is_ok_and(|r| r.name == t.name && r.descriptor == proto)
                    })
                {
                    return None;
                }
                match call.kind {
                    InvokeKind::Interface => pending.push(&call.base),
                    InvokeKind::Static => (),
                    _ => return None,
                }
                pending.extend(&call.arguments);
            }
            _ => return None,
        }
    }
    Some(Plan::Guarded {
        params,
        tests,
        actions,
    })
}

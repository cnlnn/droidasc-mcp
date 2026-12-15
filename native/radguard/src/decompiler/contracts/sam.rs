//! Resolve the SAM declaration before deciding whether its Java source
//! can forward to a method with a broader checked exception declaration.
use super::{InheritedContracts, annotation, bare_interface_method, no_throws};
use crate::dex::{DexFile, EncodedMethod, ResolvedMethod, instruction::Operands};
use crate::ir::opcode::lower_method_with_resolved;
use crate::lambda_body::{bridge_exceptions, forwarded_method};

pub struct PendingSam {
    adapter: String,
    interface: String,
    name: String,
    descriptor: String,
    target: u32,
    nested: bool,
}

pub(crate) enum SamBody {
    Inline {
        graph: Box<crate::graph::Graph>,
        instance: bool,
    },
    Rethrow(String),
}

impl PendingSam {
    pub fn interface(&self) -> &str {
        &self.interface
    }

    pub fn resolve(dex: &DexFile<'_>, host: &str, adapter: &str) -> Option<Self> {
        let class = dex.class(adapter)?;
        let ([method], [implemented]) = (
            class.virtual_methods.as_slice(),
            class.interfaces.as_slice(),
        ) else {
            return None;
        };
        if class.access_flags & 0x1010 != 0x1010
            || method.access_flags & !0x10 != 1
            || !adapter.contains("$$ExternalSyntheticLambda")
        {
            return None;
        }
        let sam = dex.method(method.method_idx).ok()?;
        let code = dex.code(method).ok()??;
        if !code.tries.is_empty() {
            return None;
        }
        let mut bridge = None;
        for op in code.decode().ok()? {
            match (op.opcode, op.operands) {
                (0x71, Operands::Invoke { index, .. })
                | (0x77, Operands::InvokeRange { index, .. })
                    if bridge.is_none() =>
                {
                    bridge = Some(index)
                }
                (0x00..=0x0c | 0x0e..=0x11 | 0x1f | 0x52..=0x58, _) => (),
                _ => return None,
            }
        }
        let index = bridge?;
        let owner = dex.class(host)?;
        let bridge = owner
            .direct_methods
            .iter()
            .find(|m| m.method_idx == index)?;
        let (target, callee) = forwarded_method(dex, bridge)?;
        if callee.class != host
            || target.access_flags & !8 != 0x1002
            || bridge_exceptions(dex, bridge)?.as_slice() != ["Throwable"]
            || !no_throws(
                dex,
                dex.method_annotations(class)
                    .ok()?
                    .get(&method.method_idx)
                    .map(Vec::as_slice)
                    .unwrap_or_default(),
            )
        {
            return None;
        }
        let annotations = dex.method_annotations(owner).ok()?;
        if annotation(
            dex,
            annotations.get(&target.method_idx)?,
            "Ldalvik/annotation/Signature;",
        ) {
            return None;
        }
        let nested = scoped_adapter(dex, host, adapter).is_some()
            && no_throws(
                dex,
                annotations
                    .get(&bridge.method_idx)
                    .map(Vec::as_slice)
                    .unwrap_or_default(),
            );
        Some(Self {
            adapter: adapter.into(),
            interface: dex.type_descriptor(*implemented).ok()?.into(),
            name: sam.name.into(),
            descriptor: sam.descriptor.into(),
            target: target.method_idx,
            nested,
        })
    }
}

impl InheritedContracts {
    pub fn add_sam(&mut self, dex: &DexFile<'_>, interface_dex: &DexFile<'_>, sam: PendingSam) {
        if bare_interface_method(interface_dex, &sam.interface, &sam.name, &sam.descriptor)
            .is_some()
            && let Some(body) = project(dex, sam.target)
        {
            if matches!(body, SamBody::Rethrow(_)) {
                self.rethrows.insert(sam.target);
            }
            if sam.nested {
                self.nested_targets.insert(sam.target);
            }
            self.sam.insert(sam.adapter, body);
        }
    }

    pub(crate) fn rethrows(&self, index: u32) -> bool {
        self.rethrows.contains(&index)
    }
    pub(crate) fn sam_body(&self, adapter: &str) -> Option<&SamBody> {
        self.sam.get(adapter)
    }
    pub(in super::super) fn nested_target(&self, index: u32) -> bool {
        self.nested_targets.contains(&index)
    }

    // A nested adapter calls the host bridge as well as the anonymous form.
    // A stripped SAM cannot call a bridge with a reconstructed throws clause.
    // Only omit inference for an exact target that was itself projected.
    pub(in super::super) fn nested_bridge(
        &self,
        dex: &DexFile<'_>,
        method: &EncodedMethod,
    ) -> bool {
        !self.nested_targets.is_empty()
            && forwarded_method(dex, method)
                .is_some_and(|(target, _)| self.nested_target(target.method_idx))
    }
}

fn scoped_adapter(dex: &DexFile<'_>, host: &str, adapter: &str) -> Option<()> {
    let suffix = adapter
        .strip_prefix(host.strip_suffix(';')?)?
        .strip_prefix("$$ExternalSyntheticLambda")?;
    let class = dex.class(adapter)?;
    let [ctor] = class.direct_methods.as_slice() else {
        return None;
    };
    (suffix != ";"
        && !suffix.contains('/')
        && class.access_flags & 0x1010 == 0x1010
        && class.virtual_methods.len() == 1
        && class.interfaces.len() == 1
        && class.static_fields.is_empty()
        && class
            .instance_fields
            .iter()
            .all(|f| f.access_flags & 0x10 != 0)
        && dex.class_superclass(class).ok()?? == "Ljava/lang/Object;"
        && dex.method(ctor.method_idx).ok()?.name == "<init>")
        .then_some(())
}

// java.util.concurrent.Callable.call is allowed to forward Exception, but
// not Throwable. Infer exactly the single forwarded host declaration; do not
// infer checked exceptions from unrelated calls or from the SAM name alone.
pub(in super::super) fn callable_exception(
    dex: &DexFile<'_>,
    host: &str,
    method: &EncodedMethod,
) -> Option<Vec<String>> {
    let sam = dex.method(method.method_idx).ok()?;
    if sam.name != "call"
        || sam.descriptor != "()Ljava/lang/Object;"
        || method.access_flags & !0x10 != 1
    {
        return None;
    }
    scoped_adapter(dex, host, sam.class)?;
    let class = dex.class(sam.class)?;
    if dex.class_interfaces(class).ok()?.as_slice() != ["Ljava/util/concurrent/Callable;"]
        || dex.class("Ljava/util/concurrent/Callable;").is_some()
    {
        return None;
    }
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    let ops = code.decode().ok()?;
    let [fields @ .., call, mv, ret] = ops.as_slice() else {
        return None;
    };
    let index = match (call.opcode, &call.operands) {
        (0x71, Operands::Invoke { index, .. }) | (0x77, Operands::InvokeRange { index, .. }) => {
            *index
        }
        _ => return None,
    };
    if fields.iter().any(|op| !matches!(op.opcode, 0x52..=0x58))
        || mv.opcode != 0x0c
        || ret.opcode != 0x11
        || mv.operands != ret.operands
    {
        return None;
    }
    let owner = dex.class(host)?;
    let bridge = owner
        .direct_methods
        .iter()
        .find(|m| m.method_idx == index)?;
    if !no_throws(
        dex,
        dex.method_annotations(owner)
            .ok()?
            .get(&index)
            .map(Vec::as_slice)
            .unwrap_or_default(),
    ) {
        return None;
    }
    let exceptions = bridge_exceptions(dex, bridge)?;
    (exceptions.as_slice() == ["Exception"]).then_some(exceptions)
}

fn project(dex: &DexFile<'_>, index: u32) -> Option<SamBody> {
    let target = dex.method(index).ok()?;
    let method = dex
        .class(target.class)?
        .direct_methods
        .iter()
        .find(|m| m.method_idx == index)?;
    let instance = method.access_flags & 8 == 0;
    let code = dex.code(method).ok()??;
    if !code.tries.is_empty() {
        return None;
    }
    let ops = code.decode().ok()?;
    // Only the exact private synthetic identity rethrow. Preserve Throwable
    // erasure, never intercept or wrap exceptions, and leave the R8 bridge alone.
    if !instance
        && target.descriptor == "(Ljava/lang/Throwable;)V"
        && code.ins_size == 1
        && let [op] = ops.as_slice()
        && op.opcode == 0x27
        && op.operands == Operands::Register(code.registers_size.checked_sub(1)?)
    {
        return Some(SamBody::Rethrow(target.name.into()));
    }
    let graph = callback_graph(dex, method, target, &ops)?;
    Some(SamBody::Inline {
        graph: Box::new(graph),
        instance,
    })
}

fn callback_graph(
    dex: &DexFile<'_>,
    method: &EncodedMethod,
    target: ResolvedMethod<'_>,
    ops: &[crate::dex::instruction::DecodedInstruction],
) -> Option<crate::graph::Graph> {
    let instance = method.access_flags & 8 == 0;
    if !matches!(target.return_type, "V" | "Z")
        || ops.iter().any(|op| {
            matches!(
                op.opcode,
                0x1d | 0x1e | 0x26 | 0x27 | 0x2b | 0x2c | 0x6f | 0x75 | 0xfa..=0xff
            )
        })
    {
        return None;
    }
    let lowered = lower_method_with_resolved(dex, method, target, true).ok()??;
    let mut graph = crate::graph::Graph::from_lowered(lowered);
    if graph
        .nodes
        .iter()
        .enumerate()
        .any(|(id, n)| n.successors.iter().any(|&to| to <= id))
    {
        return None;
    }
    crate::dataflow::optimize_for_decompilation_enhanced(&mut graph, target.return_type);
    graph.split_condition_nodes();
    graph.simplify();
    graph.compute_rpo();
    crate::control_flow::identify_structures(&mut graph);
    let params = graph.variables.parameter_ids();
    if params.len() != target.parameter_type_indices.len() + usize::from(instance) {
        return None;
    }
    Some(graph)
}

// A physical SAM has no nest privileges. Check its code before moving a
// virtual trampoline's body into it, then reuse the normal callback CFG.
pub(crate) fn virtual_callback(
    dex: &DexFile<'_>,
    owner: &str,
    index: u32,
    call: &crate::ir::InvokeExpression,
    closed: bool,
) -> Option<crate::graph::Graph> {
    use crate::lambda_body::{can_check_adapter, resolve};
    use crate::recovery::{same_package, readable_field, visible_call};
    let host = &call.method.class;
    if call.kind != crate::ir::InvokeKind::Virtual
        || call.method.return_type != "V"
        || call.method.parameters.len() != call.arguments.len()
        || host == owner
        || !same_package(host, owner)
        || !can_check_adapter(dex, owner)
    {
        return None;
    }
    let class = dex.class(owner)?;
    let sam = class.virtual_methods.first()?;
    if sam.method_idx != index {
        return None;
    }
    let body = dex.code(sam).ok()??;
    let ops = body.decode().ok()?;
    let [reads @ .., invoke, end] = ops.as_slice() else {
        return None;
    };
    if !body.tries.is_empty()
        || end.opcode != 0x0e
        || !matches!(invoke.opcode, 0x6e | 0x74)
        || reads.iter().any(|r| !matches!(r.opcode, 0x52..=0x58))
    {
        return None;
    }

    let (method, target) = resolve(dex, &call.method, call.kind, closed)?;
    if method.access_flags != 0x1002
        || target.class != host
        || !no_throws(
            dex,
            dex.method_annotations(dex.class(host)?)
                .ok()?
                .get(&method.method_idx)
                .map(Vec::as_slice)
                .unwrap_or_default(),
        )
    {
        return None;
    }
    let code = dex.code(method).ok()??;
    let ops = code.decode().ok()?;
    if !ops.iter().any(|i| matches!(i.opcode, 0x32..=0x3d)) {
        return None;
    }
    // Keep a terminal typed catch in place. A catch-all, continuation
    // after the handler, or handler with side effects needs a separate proof.
    if !code.tries.is_empty() {
        let ([region], [handler]) = (code.tries.as_slice(), code.handlers.as_slice()) else {
            return None;
        };
        let [(_, pc)] = handler.handlers.as_slice() else {
            return None;
        };
        if handler.catch_all_addr.is_some()
            || handler.offset != u32::from(region.handler_off)
            || region
                .start_addr
                .checked_add(u32::from(region.insn_count))?
                != *pc
            || ops.last()?.offset / 2 != *pc
            || ops.last()?.opcode != 0x0e
        {
            return None;
        }
    }
    for op in &ops {
        match op.operands {
            Operands::Registers2Index { index, .. } if (0x52..=0x5f).contains(&op.opcode) => {
                if !matches!(op.opcode, 0x52..=0x58) || !readable_field(dex, host, index) {
                    return None;
                }
            }
            Operands::RegisterIndex { .. } if (0x60..=0x6d).contains(&op.opcode) => return None,
            Operands::Invoke { index, .. } | Operands::InvokeRange { index, .. } => {
                let called = dex.method(index).ok()?;
                if (called.class == host && !visible_call(dex, host, index, op.opcode))
                    || (matches!(op.opcode, 0x70 | 0x76) && called.name != "<init>")
                {
                    return None;
                }
            }
            _ => (),
        }
    }
    callback_graph(dex, method, target, &ops)
}

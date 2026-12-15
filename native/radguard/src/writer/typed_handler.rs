//! A DEX exception edge is authoritative even when a library declaration
//! has no Throws attribute. Translate a flat handler list into ordered
//! type tests; javac's precise rethrow propagates the same unmatched object.
use super::*;

impl MethodWriter<'_> {
    // A returned expression can combine several protected static calls.
    // Require an exact local declaration for every one of them; an external
    // API or a generic method could actually declare the checked exception.
    fn undeclared_static_chain(&self, call: &crate::ir::InvokeExpression) -> Option<()> {
        if call.kind != InvokeKind::Static { return None; }
        let dex = self.dex?;
        let m = &call.method;
        let class = dex.class(&m.class)?;
        let proto = format!("({}){}",m.parameters.concat(),m.return_type);
        let method = class.direct_methods.iter().find(|d|
            d.access_flags & (0x100 | 0x1000 | 8) == 8 && d.code_off != 0
                && dex.method(d.method_idx).is_ok_and(|r|
                    r.class == m.class && r.name == m.name && r.descriptor == proto))?;
        if let Some(list) = dex.method_annotations(class).ok()?.get(&method.method_idx) {
            for a in list {
                if matches!(dex.type_descriptor(a.type_idx).ok()?,
                    "Ldalvik/annotation/Throws;" | "Ldalvik/annotation/Signature;") { return None; }
            }
        }
        for arg in &call.arguments {
            match arg {
                Value::Variable(_) | Value::Constant(_) => (),
                Value::Invoke(inner) => self.undeclared_static_chain(inner)?,
                _ => return None,
            }
        }
        Some(())
    }

    fn isolated_handler(&self, start: NodeId) -> Option<()> {
        let mut pending = vec![start];
        let mut seen = std::collections::HashSet::new();
        while let Some(id) = pending.pop() {
            if !seen.insert(id) { continue; }
            let n = self.graph.nodes.get(id)?;
            if !self.can_visit_node(id) || n.catch_source || (id != start && n.catch_target)
                || !matches!(n.kind, BlockKind::Statement | BlockKind::Condition | BlockKind::Return)
                || (n.successors.is_empty() != (n.kind == BlockKind::Return))
                || n.successors.iter().any(|&to| self.graph.nodes[to].rpo <= n.rpo)
            { return None; }
            pending.extend_from_slice(&n.successors);
        }
        seen.iter().all(|&id| self.graph.nodes[id].predecessors.iter().all(|p|seen.contains(p))).then_some(())
    }

    pub(super) fn needs_typed_dispatch(&self, id: NodeId) -> Option<()> {
        let t = &self.graph.nodes[id];
        let start = t.wrapped?;
        let n = &self.graph.nodes[start];
        if !self.enhanced
            || t.finally_body.is_some()
            || t.try_resource.is_some()
            || t.catches.is_empty()
            || n.catch_handlers.len() != t.catches.len()
        {
            return None;
        }
        let call = match n.statements.as_slice() {
            [
                Statement::Assign {
                    rhs: Value::Invoke(call),
                    ..
                },
            ] if n.kind == BlockKind::Statement && n.successors == [t.try_follow?] => call,
            [Statement::Return(Some(Value::Invoke(call)))]
                if n.kind == BlockKind::Return && n.successors.is_empty() =>
            {
                call
            }
            _ => return None,
        };
        let terminal = call.kind == InvokeKind::Static && n.kind == BlockKind::Return
            && t.catches.len() == 1 && t.try_follow.is_none();
        if terminal {
            self.undeclared_static_chain(call)?;
        } else if !matches!(call.kind, InvokeKind::Interface | InvokeKind::Virtual)
            || !self.bridges?.lacks_throws(&call.method) {
                return None;
        }
        for (&wrapper, (target, ty)) in t.catches.iter().zip(&n.catch_handlers) {
            let catch = &self.graph.nodes[wrapper];
            let arm = &self.graph.nodes[*target];
            let ty = ty.as_ref()?;
            if matches!(
                ty.as_str(),
                "Ljava/lang/Throwable;" | "Ljava/lang/Exception;" | "Ljava/lang/RuntimeException;"
            ) || catch.wrapped != Some(*target)
                || catch.catch_types.as_slice() != std::slice::from_ref(ty)
                || !arm.predecessors.is_empty()
                || arm.catch_predecessors != [start]
                || arm.catch_source
                || !self.can_visit_node(*target)
                || self.shared_exception(wrapper).is_some()
                || !(arm.kind == BlockKind::Return
                    || (terminal && self.isolated_handler(*target).is_some())
                    || (arm.kind == BlockKind::Statement
                        && !arm.successors.is_empty()
                        && arm.successors == n.successors))
            {
                return None;
            }
        }
        Some(())
    }

    pub(super) fn write_typed_dispatch(&mut self, id: NodeId) {
        let error = format!("caught{id}");
        self.write(&format!(" catch (java.lang.Throwable {error}) {{\n"));
        self.indentation += 4;
        self.write_indent();
        for &wrapper in &self.graph.nodes[id].catches {
            self.visited[wrapper] = true;
            let catch = &self.graph.nodes[wrapper];
            let start = catch.wrapped.unwrap();
            let body = &self.graph.nodes[start].statements;
            let ty = self.format_descriptor(&catch.catch_types[0]);
            self.write(&format!("if ({error} instanceof {ty}) {{\n"));
            self.indentation += 4;
            if let [Statement::MoveException { lhs, .. }, rest @ ..] = body.as_slice() {
                self.write_indent();
                self.write(&ty);
                self.write(" ");
                self.write_catch_parameter(wrapper, *lhs, rest);
                self.write(&format!(" = ({ty}) {error};\n"));
            }
            self.visit_scoped(start);
            self.indentation -= 4;
            self.write_indent();
            self.write("} else ");
        }
        self.write("{\n");
        self.indentation += 4;
        self.write_indent();
        self.write(&format!("throw {error};\n"));
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        self.indentation -= 4;
        self.write_indent();
        self.write("}");
    }
}

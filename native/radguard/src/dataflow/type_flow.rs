//! Resolve producer types before interpreting ambiguous DEX constants at their uses.
//! A variable can only progress from unknown to a register family to a concrete
//! descriptor. Revisit just the statements incident to a changed variable.
use super::*;

#[derive(Default)]
struct Sites {
    definitions: Vec<Location>,
    uses: Vec<Location>,
    definite_int: bool,
    comparison: bool,
}

struct Worklist {
    locations: LocationIndex,
    sites: Vec<Sites>,
    pending: VecDeque<Location>,
    queued: Vec<bool>,
}

fn slot(graph: &Graph, id: VariableId) -> usize {
    graph
        .variables
        .dense_index(id)
        .expect("registered SSA variable")
}

fn statement<'a>(graph: &'a Graph, locations: &LocationIndex, loc: Location) -> &'a Statement {
    let StatementLocation { node, index } = locations.get(loc);
    &graph.nodes[node].statements[index]
}

impl Worklist {
    fn new(graph: &Graph) -> Self {
        let locations = LocationIndex::build(graph);
        let mut sites = Vec::new();
        sites.resize_with(graph.variables.dense_len(), Sites::default);
        let len = locations.statements.len();
        let mut inputs = Vec::new();
        for loc in 0..len {
            let stmt = statement(graph, &locations, loc);
            if let Some(id) = stmt.defined_variable() {
                let site = &mut sites[slot(graph, id)];
                site.definitions.push(loc);
                // A use as a flag cannot change an API result or an arithmetic
                // count into a boolean. Leave coercion to the typed boundary.
                site.definite_int |= match stmt.rhs() {
                    Some(Value::Binary(b)) => {
                        site.comparison |= b.op.is_compare();
                        site.comparison
                            || b.ty == "I"
                                && matches!(
                                    b.op,
                                    BinaryOp::Add
                                        | BinaryOp::Subtract
                                        | BinaryOp::Multiply
                                        | BinaryOp::Divide
                                        | BinaryOp::Remainder
                                )
                    }
                    Some(Value::ArrayLength(_)) => true,
                    Some(Value::Invoke(call)) => call.method.return_type == "I",
                    Some(Value::StaticField(field)) => field.ty.as_ref() == "I",
                    Some(Value::InstanceField(read)) => read.field.ty.as_ref() == "I",
                    _ => false,
                };
            }
            inputs.clear();
            stmt.collect_used_variables_vec(&mut inputs);
            for &id in &inputs {
                let uses = &mut sites[slot(graph, id)].uses;
                if uses.last() != Some(&loc) {
                    uses.push(loc);
                }
            }
        }
        Self {
            locations,
            sites,
            pending: (0..len).collect(),
            queued: vec![true; len],
        }
    }

    fn pop(&mut self) -> Option<StatementLocation> {
        let loc = self.pending.pop_front()?;
        self.queued[loc] = false;
        Some(self.locations.get(loc))
    }

    fn changed(&mut self, graph: &Graph, id: VariableId) {
        let sites = &self.sites[slot(graph, id)];
        for &loc in sites.uses.iter().chain(&sites.definitions) {
            if !self.queued[loc] {
                self.pending.push_back(loc);
                self.queued[loc] = true;
            }
        }
    }

    fn infer(
        &self,
        graph: &Graph,
        stmt: &Statement,
        result: &str,
    ) -> Option<(VariableId, Cow<'static, str>)> {
        let id = match stmt {
            Statement::Assign { lhs: Some(id), .. }
            | Statement::Return(Some(Value::Variable(id)))
            | Statement::FillArray {
                array: Value::Variable(id),
                ..
            } => *id,
            _ => return None,
        };
        if graph.variables.is_declared(id) {
            return None;
        }
        let current = graph.variables.get(id)?.ty.as_deref();
        let site = &self.sites[slot(graph, id)];
        if site.comparison
            || site.definite_int
                && matches!(
                    current,
                    None | Some("I" | "Z" | "U" | "O" | "W" | "unknownType")
                )
        {
            return (current != Some("I")).then_some((id, Cow::Borrowed("I")));
        }
        let unknown = current.is_none_or(unresolved);
        let ty = match stmt {
            Statement::Assign { rhs, .. } => {
                if !unknown && !matches!(current, Some("I" | "Ljava/lang/Object;")) {
                    return None;
                }
                let inferred = match rhs {
                    Value::Invoke(call)
                        if call.method.name == "<init>" && call.method.return_type == "V" =>
                    {
                        value_type(&call.base, graph)?
                    }
                    _ => value_type(rhs, graph)?,
                };
                if unresolved(&inferred) || current == Some(inferred.as_ref()) {
                    return None;
                }
                let reference = inferred.starts_with(['L', '[']);
                let boolean = inferred == "Z";
                if !unknown && !(reference || (current == Some("I") && boolean)) {
                    return None;
                }
                if (reference || boolean)
                    && site.definitions.iter().any(|&loc| {
                        let Some(other) = statement(graph, &self.locations, loc).rhs() else {
                            return false;
                        };
                        match other {
                            Value::Constant(Constant {
                                value: ConstantValue::Integer { value: 0, ty: "I" },
                            }) => false,
                            Value::Constant(Constant {
                                value: ConstantValue::Integer { value: 1, ty: "I" },
                            }) if boolean => false,
                            _ => value_type(other, graph).as_deref() == Some("I"),
                        }
                    })
                {
                    return None;
                }
                inferred
            }
            Statement::FillArray { element_width, .. } if unknown => {
                Cow::Borrowed(match element_width {
                    1 => "[B",
                    2 => "[S",
                    4 => "[I",
                    8 => "[J",
                    _ => return None,
                })
            }
            Statement::Return(_)
                if !unresolved(result)
                    && (unknown
                        || current == Some("I")
                            && matches!(result, "Z" | "F" | "B" | "S" | "C")
                        || current == Some("J") && result == "D") =>
            {
                Cow::Owned(result.to_owned())
            }
            _ => return None,
        };
        Some((id, ty))
    }

    fn refresh_boolean(&self, graph: &mut Graph, id: VariableId) -> bool {
        let current = graph.variables.get(id).and_then(|v| v.ty.as_deref());
        if graph.variables.is_declared(id) || !matches!(current, None | Some("I")) {
            return false;
        }
        let site = &self.sites[slot(graph, id)];
        if site.definite_int
            || !site.definitions.iter().all(|&loc| {
                statement(graph, &self.locations, loc)
                    .rhs()
                    .is_some_and(|rhs| value_type(rhs, graph).as_deref() == Some("Z"))
            })
        {
            return false;
        }
        graph.variables.get_mut(id).unwrap().ty = Some(Cow::Borrowed("Z"));
        true
    }
}

fn unresolved(ty: &str) -> bool {
    matches!(ty, "V" | "U" | "W" | "O" | "unknownType")
}

pub(super) fn infer(graph: &mut Graph, result: &str) {
    let mut work = Worklist::new(graph);
    while let Some(StatementLocation { node, index }) = work.pop() {
        if let Some((id, ty)) = work.infer(graph, &graph.nodes[node].statements[index], result) {
            graph.variables.get_mut(id).unwrap().ty = Some(ty);
            work.changed(graph, id);
        }
    }
}

pub(super) fn propagate(graph: &mut Graph, result: &str) {
    // Identity removal changes both statement offsets and variable incidence.
    let mut work = Worklist::new(graph);
    let mut inputs = Vec::new();
    let mut previous = Vec::new();
    while let Some(StatementLocation { node, index }) = work.pop() {
        let mut stmt = std::mem::replace(&mut graph.nodes[node].statements[index], Statement::Nop);
        inputs.clear();
        stmt.collect_used_variables_vec(&mut inputs);
        previous.clear();
        // Expected types only refine unknown, integer or wide registers.
        // Avoid copying arbitrary class descriptors at every use.
        previous.extend(inputs.iter().filter_map(|&id| {
            let ty = graph.variables.get(id)?.ty.as_deref();
            (ty.is_none_or(unresolved) || matches!(ty, Some("I" | "J")))
                .then(|| (id, graph.variables.get(id).unwrap().ty.clone()))
        }));
        propagate_statement_expected_types(&mut stmt, graph, result);
        let lhs = stmt.defined_variable();
        graph.nodes[node].statements[index] = stmt;
        for (id, old) in previous.drain(..) {
            let info = graph.variables.get(id).unwrap();
            if old.as_deref() == Some("I")
                && info.ty.as_deref() == Some("Z")
                && work.sites[slot(graph, id)].definite_int
            {
                graph.variables.get_mut(id).unwrap().ty = old;
            } else if info.ty != old {
                work.changed(graph, id);
            }
        }
        if let Some(id) = lhs
            && work.refresh_boolean(graph, id)
        {
            work.changed(graph, id);
        }
    }
}

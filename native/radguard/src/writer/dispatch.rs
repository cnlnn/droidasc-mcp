//! Forward-only switches with disjoint protected arms. A handler's normal
//! continuation is a join, not the end of the entire switch's try region.
use super::*;
use std::collections::{HashMap, HashSet};

pub(crate) struct DispatchPlan {
    joins: HashSet<NodeId>,
    locals: Vec<VariableId>,
}

fn merge(slot: &mut Option<HashSet<VariableId>>, incoming: &HashSet<VariableId>) {
    match slot {
        None => *slot = Some(incoming.clone()),
        Some(set) => set.retain(|id| incoming.contains(id)),
    }
}

impl DispatchPlan {
    pub(crate) fn analyze(g: &Graph) -> Option<Self> {
        let entry = &g.nodes[g.entry];
        if entry.kind != BlockKind::Switch
            || !entry.catch_handlers.is_empty()
            || entry.switch_default.is_none()
            || entry.switch_cases.is_empty()
            || !matches!(entry.statements.last(), Some(Statement::Switch { .. }))
        {
            return None;
        }
        // The same catch type at different targets cannot be collapsed into
        // sibling Java catch clauses. Require simple edge-copy trampolines.
        let mut targets = HashMap::new();
        let mut conflict = false;
        let mut joins = HashSet::new();
        for &id in &g.rpo {
            let n = &g.nodes[id];
            if !n.active
                || n.successors
                    .iter()
                    .chain(&n.catch_successors)
                    .any(|&s| !g.nodes[s].active || g.nodes[s].rpo <= n.rpo)
            {
                return None;
            }
            if n.predecessors.len() > 1 {
                joins.insert(id);
            }
            if n.catch_handlers.len() != n.catch_successors.len() {
                return None;
            }
            if !n.catch_handlers.is_empty() {
                let [(h, Some(ty))] = n.catch_handlers.as_slice() else {
                    return None;
                };
                if n.catch_successors != [*h] {
                    return None;
                }
                conflict |= targets.insert(ty, *h).is_some_and(|prev| prev != *h);
                let handler = &g.nodes[*h];
                let [Statement::MoveException { .. }, copies @ ..] = handler.statements.as_slice()
                else {
                    return None;
                };
                let [next] = handler.successors.as_slice() else {
                    return None;
                };
                if !handler.predecessors.is_empty()
                    || !handler.catch_handlers.is_empty()
                    || !copies.iter().all(|s| {
                        matches!(
                            s,
                            Statement::Assign {
                                lhs: Some(_),
                                rhs: Value::Variable(_),
                                kind: AssignKind::Move
                            }
                        )
                    })
                {
                    return None;
                }
                joins.insert(*next);
            }
            match n.kind {
                BlockKind::Switch if id == g.entry => {
                    let arms = n
                        .switch_cases
                        .iter()
                        .map(|&(_, t)| t)
                        .chain(n.switch_default)
                        .collect::<HashSet<_>>();
                    if arms.len() != n.successors.len()
                        || !n.successors.iter().all(|t| arms.contains(t))
                    {
                        return None;
                    }
                }
                BlockKind::Condition
                    if n.successors.len() == 2
                        && n.branch_true != n.branch_false
                        && n.successors.contains(&n.branch_true?)
                        && n.successors.contains(&n.branch_false?)
                        && matches!(n.statements.last(), Some(Statement::Condition { .. })) => {}
                BlockKind::Statement if n.successors.len() == 1 => {}
                BlockKind::Return | BlockKind::Throw if n.successors.is_empty() => {}
                _ => return None,
            }
        }
        if !conflict {
            return None;
        }
        // Each chain needs at most one fall-through edge. Keep a terminal
        // arm inline only when it has the very same protection.
        for &id in &g.rpo {
            let n = &g.nodes[id];
            if let (Some(t), Some(f)) = (n.branch_true, n.branch_false)
                && ![t, f].iter().any(|s| {
                    joins.contains(s)
                        || (g.nodes[*s].successors.is_empty()
                            && g.nodes[*s].catch_handlers == n.catch_handlers)
                })
            {
                joins.insert(t);
            }
        }
        let locals = Self::definite_inputs(g)?;
        Some(Self { joins, locals })
    }

    // Normal edges see all writes. A protected call can fail before assigning
    // its result, so a handler can rely only on facts true at block entry.
    // Intersection prevents rescuing an undefined input by inventing a value.
    fn definite_inputs(g: &Graph) -> Option<Vec<VariableId>> {
        let mut incoming = vec![None; g.nodes.len()];
        incoming[g.entry] = Some(g.variables.parameter_ids().into_iter().collect());
        let mut first = HashMap::new();
        let mut shared = HashSet::new();
        let mut locals = Vec::new();
        let mut uses = Vec::new();
        for &id in &g.rpo {
            let n = &g.nodes[id];
            let mut defined = incoming[id].take()?;
            for &to in &n.catch_successors {
                merge(&mut incoming[to], &defined);
            }
            for stmt in &n.statements {
                if matches!(stmt, Statement::MonitorEnter(_) | Statement::MonitorExit(_)) {
                    return None;
                }
                uses.clear();
                stmt.collect_used_variables_vec(&mut uses);
                for &v in &uses {
                    if !defined.contains(&v) && !g.variables.is_this(v) && !g.variables.is_super(v)
                    {
                        return None;
                    }
                    if first.get(&v).is_some_and(|&from| from != id) {
                        shared.insert(v);
                    }
                }
                if let Some(v) = stmt.defined_variable() {
                    if first.insert(v, id).is_none() {
                        locals.push(v);
                    } else {
                        shared.insert(v);
                    }
                    if n.catch_target {
                        shared.insert(v);
                    }
                    defined.insert(v);
                }
            }
            if let Some((&last, others)) = n.successors.split_last() {
                for &to in others {
                    merge(&mut incoming[to], &defined);
                }
                if incoming[last].is_none() {
                    incoming[last] = Some(defined);
                } else {
                    merge(&mut incoming[last], &defined);
                }
            }
        }
        locals.retain(|v| shared.contains(v));
        Some(locals)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::ir::opcode::{LoweredBlock, LoweredMethod};

    #[test]
    fn exceptional_edges_do_not_inherit_normal_results() {
        let mut variables = crate::ir::VariableTable::default();
        let result = variables.register(0);
        let assign = Statement::Assign {
            lhs: Some(result),
            rhs: Value::Constant(Constant {
                value: ConstantValue::Integer { value: 1, ty: "I" },
            }),
            kind: AssignKind::Normal,
        };
        let mut blocks: Vec<_> = (0..3)
            .map(|i| LoweredBlock {
                start: i,
                end: i + 1,
                kind: BlockKind::Statement,
                statements: vec![],
                predecessors: vec![],
                successors: vec![],
                exception_successors: vec![],
                exception_handlers: vec![],
                branch_true: None,
                branch_false: None,
                exception: None,
            })
            .collect();
        blocks[0].statements.push(assign.clone());
        blocks[0].successors.push(2);
        blocks[0].exception_successors.push(1);
        blocks[0].exception_handlers.push((1, None));
        blocks[1].successors.push(2);
        blocks[2].predecessors = vec![0, 1];
        blocks[2].kind = BlockKind::Return;
        blocks[2]
            .statements
            .push(Statement::Return(Some(Value::Variable(result))));
        let mut g = Graph::from_lowered(LoweredMethod { variables, blocks });
        assert!(DispatchPlan::definite_inputs(&g).is_none());
        g.nodes[1].statements.push(assign);
        assert_eq!(DispatchPlan::definite_inputs(&g), Some(vec![result]));
    }
}

impl MethodWriter<'_> {
    pub(super) fn write_dispatch(&mut self, plan: DispatchPlan) {
        let g = self.graph;
        for &v in &plan.locals {
            self.write_declaration(v);
        }
        let joins: Vec<_> = g
            .rpo
            .iter()
            .copied()
            .filter(|i| plan.joins.contains(i))
            .collect();
        let entry = &g.nodes[g.entry];
        for stmt in &entry.statements {
            self.write_statement(stmt);
        }
        for &id in joins.iter().rev() {
            self.write_indent();
            self.write(&format!("join{id}: {{\n"));
            self.indentation += 4;
        }
        self.write_indent();
        self.write("switch (");
        if let Some(Statement::Switch { value, .. }) = entry.statements.last() {
            self.write_value(value);
        }
        self.write(") {\n");
        self.indentation += 4;
        let mut seen = HashSet::new();
        let mut labels = HashMap::<_, Vec<_>>::new();
        for &(key, t) in &entry.switch_cases {
            labels.entry(t).or_default().push(key);
        }
        for t in entry
            .switch_cases
            .iter()
            .map(|&(_, t)| t)
            .chain(entry.switch_default)
        {
            if !seen.insert(t) {
                continue;
            }
            for key in labels.remove(&t).unwrap_or_default() {
                self.write_indent();
                self.write(&format!("case {key}:\n"));
            }
            if Some(t) == entry.switch_default {
                self.write_indent();
                self.write("default:\n");
            }
            self.indentation += 4;
            if plan.joins.contains(&t) {
                self.jump_to_join(t);
            } else {
                self.write_dispatch_chain(&plan, t);
            }
            self.indentation -= 4;
        }
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        for id in joins {
            self.indentation -= 4;
            self.write_indent();
            self.write("}\n");
            self.write_dispatch_chain(&plan, id);
        }
    }

    fn jump_to_join(&mut self, id: NodeId) {
        self.write_indent();
        self.write(&format!("break join{id};\n"));
    }

    fn write_dispatch_chain(&mut self, plan: &DispatchPlan, mut id: NodeId) {
        let nodes = &self.graph.nodes;
        let mut inside_try = false;
        loop {
            let n = &nodes[id];
            let handler = n.catch_handlers.first();
            if handler.is_some() && !inside_try {
                self.write_indent();
                self.write("try {\n");
                self.indentation += 4;
            }
            for stmt in &n.statements {
                self.write_statement(stmt);
            }
            let next = if let (Some(t), Some(f)) = (n.branch_true, n.branch_false) {
                let inline = |s: NodeId| {
                    !plan.joins.contains(&s)
                        && nodes[s].successors.is_empty()
                        && nodes[s].catch_handlers == n.catch_handlers
                };
                let negate = inline(f) || (!inline(t) && !plan.joins.contains(&t));
                let (arm, next) = if negate { (f, t) } else { (t, f) };
                self.write_indent();
                self.write("if (");
                self.write_condition(id, negate);
                self.write(") {\n");
                self.indentation += 4;
                if inline(arm) {
                    for stmt in &nodes[arm].statements {
                        self.write_statement(stmt);
                    }
                } else {
                    self.jump_to_join(arm);
                }
                self.indentation -= 4;
                self.write_indent();
                self.write("}\n");
                Some(next)
            } else {
                n.successors.first().copied()
            };
            if let Some((target, Some(ty))) = handler {
                // Extension is safe only down a single-entry fall-through
                // with exactly the same ordered set of handlers.
                if let Some(to) = next
                    && !plan.joins.contains(&to)
                    && nodes[to].catch_handlers == n.catch_handlers
                {
                    inside_try = true;
                    id = to;
                    continue;
                }
                inside_try = false;
                let h = &nodes[*target];
                self.indentation -= 4;
                self.write_indent();
                self.write(&format!(
                    "}} catch ({} caught{id}) {{\n",
                    self.format_descriptor(ty)
                ));
                self.indentation += 4;
                if let Statement::MoveException { lhs, .. } = h.statements[0] {
                    self.write_indent();
                    self.write_variable(lhs);
                    self.write(&format!(" = caught{id};\n"));
                }
                for copy in &h.statements[1..] {
                    self.write_statement(copy);
                }
                self.jump_to_join(h.successors[0]);
                self.indentation -= 4;
                self.write_indent();
                self.write("}\n");
            }
            let Some(to) = next else { return };
            if plan.joins.contains(&to) {
                self.jump_to_join(to);
                return;
            }
            id = to;
        }
    }
}

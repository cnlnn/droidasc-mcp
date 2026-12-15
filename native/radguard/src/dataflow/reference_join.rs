//! Recover a local type only when all uses of a split register agree.
//! A null definition contributes nullability but not a second concrete type.
use super::*;

#[derive(Default)]
struct Evidence {
    expected: String,
    incoming: HashSet<Cow<'static, str>>,
    nullable: bool,
    returned: bool,
    extra_use: bool,
    conflict: bool,
}

fn sink(stmt: &Statement, graph: &Graph, result: &str) -> Option<(VariableId, String)> {
    let (value, ty) = match stmt {
        Statement::Return(Some(value)) => (value, result.to_owned()),
        Statement::StaticPut { value, field } => (value, field.ty.to_string()),
        Statement::InstancePut(store) => (&store.value, store.field.ty.to_string()),
        Statement::ArrayStore(store) => (
            &store.value,
            value_type(&store.array, graph)?
                .strip_prefix('[')?
                .to_owned(),
        ),
        _ => return None,
    };
    let Value::Variable(id) = value else {
        return None;
    };
    (ty.starts_with('L') && ty.ends_with(';') && !graph.variables.is_declared(*id))
        .then_some((*id, ty))
}

fn allows_extra(
    stmt: &Statement,
    graph: &Graph,
    id: VariableId,
    expected: &str,
    uses: &[VariableId],
) -> bool {
    match stmt {
        Statement::Condition {
            op: BinaryOp::Equal | BinaryOp::NotEqual,
            left: Value::Variable(left),
            right: Some(Value::Variable(right)),
        } => {
            let other = if *left == id { *right } else { *left };
            graph.variables.get(other).and_then(|v| v.ty.as_deref()) == Some(expected)
        }
        Statement::Assign {
            rhs: Value::Invoke(call),
            ..
        } => {
            uses.iter().filter(|&&v| v == id).count() == 1
                && call
                    .arguments
                    .iter()
                    .zip(&call.method.parameters)
                    .any(|(arg, ty)| *arg == Value::Variable(id) && ty == expected)
        }
        _ => false,
    }
}

pub(super) fn recover(graph: &mut Graph, result: &str) {
    let statements = || graph.rpo.iter().flat_map(|&n| &graph.nodes[n].statements);
    let mut joins = HashMap::<VariableId, Evidence>::new();
    for stmt in statements() {
        if let Some((id, expected)) = sink(stmt, graph, result) {
            let facts = joins.entry(id).or_default();
            if !facts.expected.is_empty() && facts.expected != expected {
                facts.conflict = true;
            }
            facts.expected = expected;
            facts.returned |= matches!(stmt, Statement::Return(_));
        }
    }
    joins.retain(|&id, f| {
        !f.conflict
            && graph
                .variables
                .get(id)
                .and_then(|v| v.ty.as_deref())
                .is_some_and(|ty| ty.starts_with('L') && ty != f.expected)
    });
    if joins.is_empty() {
        return;
    }
    let mut uses = Vec::new();
    for stmt in statements() {
        let mut accepted = sink(stmt, graph, result).map(|(id, _)| id);
        stmt.collect_used_variables_vec(&mut uses);
        for &id in &uses {
            let Some(f) = joins.get_mut(&id) else {
                continue;
            };
            if accepted == Some(id) {
                accepted = None;
                continue;
            }
            // Do not widen an unrelated receiver, array index, or invocation argument.
            if f.returned && allows_extra(stmt, graph, id, &f.expected, &uses) {
                f.extra_use = true;
            } else {
                f.conflict = true;
            }
        }
        uses.clear();
        let Some(id) = stmt.defined_variable() else {
            continue;
        };
        let Some(f) = joins.get_mut(&id) else {
            continue;
        };
        let ty = match stmt {
            Statement::Assign {
                rhs:
                    Value::Constant(Constant {
                        value: ConstantValue::Integer { value: 0, ty: "L" },
                    }),
                ..
            } => {
                f.nullable = true;
                continue;
            }
            Statement::Assign {
                rhs: Value::Invoke(call),
                ..
            } if call.method.name == "<init>" => value_type(&call.base, graph),
            Statement::Assign { rhs, .. } => value_type(rhs, graph),
            _ => None,
        };
        if let Some(ty) = ty.filter(|t| t.starts_with('L') && t.ends_with(';')) {
            f.incoming.insert(ty);
        } else {
            f.conflict = true;
        }
    }
    for (id, f) in joins {
        if f.conflict {
            continue;
        }
        let exact = f.incoming.contains(f.expected.as_str());
        let mixed = f.incoming.len() > 1 && (f.returned || f.expected == "Ljava/lang/Object;");
        if (!f.extra_use || exact)
            && (mixed || (f.nullable && exact && f.incoming.len() == 1))
            && let Some(info) = graph.variables.get_mut(id)
        {
            info.ty = Some(Cow::Owned(f.expected));
        }
    }
}

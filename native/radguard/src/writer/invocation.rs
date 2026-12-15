//! A single decision point for call rendering. A discarded result must
//! remain a legal Java statement: do not turn it into a bare field or value.
use super::*;
use crate::ir::{CheckCastExpression, InvokeExpression};
use crate::value_bridge::Plan;

#[derive(Clone, Copy, PartialEq)]
pub(super) enum Position {
    Expression,
    Statement,
}

impl MethodWriter<'_> {
    pub(super) fn write_terminal_throw(&mut self, tail: &[Statement]) -> Option<()> {
        let [
            Statement::Assign {
                lhs: None,
                rhs: Value::Invoke(call),
                ..
            },
            Statement::Return(_) | Statement::Throw(_),
        ] = tail
        else {
            return None;
        };
        // Inlining must not move side effects past exception allocation.
        if call.kind != InvokeKind::Static
            || call.method.return_type != "V"
            || !matches!(call.base, Value::BaseClass { .. })
            || call.arguments.len() != call.method.parameters.len()
            || !call
                .arguments
                .iter()
                .all(|v| matches!(v, Value::Variable(_) | Value::Constant(_)))
        {
            return None;
        }
        let class = self
            .exact_calls
            .as_deref_mut()?
            .thrown(self.dex?, self.current_class, &call.method, self.bridges)?
            .to_owned();
        self.write_indent();
        self.write("throw new ");
        self.write(&self.format_descriptor(&class));
        self.write("(");
        for (index, arg) in call.arguments.iter().enumerate() {
            if index > 0 {
                self.write(", ");
            }
            if matches!(
                arg,
                Value::Constant(Constant {
                    value: ConstantValue::Integer { value: 0, .. }
                })
            ) {
                self.write(&format!(
                    "({}) null",
                    self.format_descriptor(&call.method.parameters[index])
                ));
            } else {
                self.write_call_argument(&call.method, index, arg);
            }
        }
        self.write(");\n");
        Some(())
    }

    fn resolve_call(&self, call: &InvokeExpression) -> Option<Value> {
        let InvokeExpression {
            kind,
            method,
            base,
            arguments,
        } = call;
        if !self.enhanced {
            return None;
        }
        if *kind == InvokeKind::Direct
            && method.name == "<init>"
            && let Some((method, arguments)) = crate::access_bridge::marker::target(
                self.dex?,
                self.current_class,
                method,
                arguments,
                self.nested_root,
            )
        {
            return Some(Value::Invoke(Box::new(InvokeExpression {
                kind: *kind,
                method,
                base: base.clone(),
                arguments,
            })));
        }
        if *kind == InvokeKind::Direct
            && method.name == "<init>"
            && let Some(overload) =
                crate::constructor::default_overload(self.dex?, self.graph, call)
        {
            return Some(overload);
        }
        if let Some(plan) = self.bridges.and_then(|b| b.get(method)) {
            if let Plan::Forward(forward) = plan
                && *kind == InvokeKind::Static
                && matches!(base, Value::BaseClass { .. })
            {
                return forward.expand(
                    arguments,
                    arguments.first().is_some_and(|v| self.is_this(v)),
                );
            }
            if ((*kind == InvokeKind::Static && method.name.ends_with("$default"))
                || (*kind == InvokeKind::Direct
                    && method.name == "<init>"
                    && matches!(base, Value::NewInstance { .. })))
                && let Some((target, receiver, arguments)) = plan.expand_defaults(arguments)
            {
                let (kind, base) = match receiver {
                    None => (*kind, base.clone()),
                    Some(receiver) if value_type(&receiver, self.graph) == Some(&target.class) => {
                        (InvokeKind::Virtual, receiver)
                    }
                    Some(receiver) => (
                        InvokeKind::Virtual,
                        Value::CheckCast(Box::new(CheckCastExpression {
                            value: receiver,
                            ty: self.format_descriptor(&target.class),
                            descriptor: target.class.clone(),
                        })),
                    ),
                };
                return Some(Value::Invoke(Box::new(InvokeExpression {
                    kind,
                    base,
                    method: target.clone(),
                    arguments,
                })));
            }
        }
        crate::access_bridge::resolve(self.dex?, self.current_class, call, self.nested_root)
    }

    pub(super) fn write_call(&mut self, original: &InvokeExpression, position: Position) {
        let replacement = self.resolve_call(original);
        let call = match replacement.as_ref() {
            Some(Value::Invoke(c)) => c.as_ref(),
            Some(other) if position == Position::Expression => return self.write_value(other),
            _ => original,
        };
        if self.enhanced && position == Position::Expression {
            if call.kind == InvokeKind::Static
                && let [arg] = call.arguments.as_slice()
                && matches!(
                    self.bridges.and_then(|b| b.get(&call.method)),
                    Some(Plan::Identity)
                )
            {
                let ty = &call.method.return_type;
                if value_type(arg, self.graph) != Some(ty.as_str()) {
                    self.write(&format!("(({}) ", self.format_descriptor(ty)));
                    self.write_typed_value(arg, ty);
                    self.write(")");
                } else {
                    self.write_value(arg);
                }
                return;
            }
            if call.method.class == "Ljava/lang/StringBuilder;"
                && call.method.name == "toString"
                && call.arguments.is_empty()
                && let Some(parts) = Self::extract_string_builder_parts(&call.base)
            {
                self.write("(");
                for (index, part) in parts.iter().enumerate() {
                    if index != 0 {
                        self.write(" + ");
                    }
                    self.write_value(part);
                }
                self.write(")");
                return;
            }
        }
        let InvokeExpression {
            kind,
            method,
            base,
            arguments,
        } = call;
        let kind = *kind;
        let constructor = method.name == "<init>";
        let exact = self
            .exact_calls
            .as_deref_mut()
            .and_then(|links| links.record(self.dex?, self.current_class, call, self.bridges));
        if let Some(prefix) = &exact {
            self.write(prefix);
            self.write_called_method(method);
            self.output.member_references.last_mut().unwrap().synthetic = true;
        } else if constructor && self.is_this(base) && method.class != self.current_class {
            self.write("super");
        } else if let Value::BaseClass { name } = base
            && matches!(kind, InvokeKind::Static | InvokeKind::Super)
        {
            self.write(name);
        } else {
            self.write_value(base);
        }
        if !constructor && exact.is_none() {
            self.write(".");
            self.write_called_method(method);
        }
        self.write("(");
        let pass_receiver = exact.is_some() && kind == InvokeKind::Virtual;
        if pass_receiver {
            self.write_typed_value(base, &method.class);
        }
        for (index, argument) in arguments.iter().enumerate() {
            if index != 0 || pass_receiver {
                self.write(", ");
            }
            if index == 0
                && self.leading_checks != 0
                && constructor
                && self.is_this(base)
                && method.class != self.current_class
            {
                // A Java 17 switch expression provides a block without a helper
                // call frame (Kotlin constructs null diagnostics from the stack).
                self.output.projections.insert("pre_super_check");
                self.write("switch (0) { /* Java only: checks before super */\n");
                self.indentation += 4;
                self.write_indent();
                self.write("default -> {\n");
                self.indentation += 4;
                for check in &self.graph.nodes[self.graph.entry].statements[..self.leading_checks] {
                    self.write_statement(check);
                }
                self.write_indent();
                self.write("yield ");
                self.write_call_argument(method, index, argument);
                self.write(";\n");
                self.indentation -= 4;
                self.write_indent();
                self.write("}\n");
                self.indentation -= 4;
                self.write_indent();
                self.write("}");
            } else {
                self.write_call_argument(method, index, argument);
            }
        }
        self.write(")");
    }

    fn write_call_argument(&mut self, method: &MethodReference, index: usize, argument: &Value) {
        let Some(ty) = method.parameters.get(index) else {
            return self.write_value(argument);
        };
        if self.write_host_callback(argument, ty).is_some() {
            return;
        }
        // Unlike assignment, Java invocation conversion does not narrow int
        // literals. An uncast literal can silently select the int overload.
        if self.enhanced
            && matches!(ty.as_str(), "B" | "S" | "C")
            && matches!(
                argument,
                Value::Constant(Constant {
                    value: ConstantValue::Integer {
                        ty: "B" | "S" | "I",
                        ..
                    }
                })
            )
        {
            self.write(&format!("({}) ", self.format_descriptor(ty)));
        }
        // Cast ambiguous reference arguments to their original DEX parameter
        // type. File filters can implement both sibling interfaces.
        let ambiguous_filter = method.class == "Ljava/io/File;"
            && method.name == "listFiles"
            && method.parameters.len() == 1
            && matches!(
                ty.as_str(),
                "Ljava/io/FileFilter;" | "Ljava/io/FilenameFilter;"
            );
        let null = matches!(
            argument,
            Value::Constant(Constant {
                value: ConstantValue::Integer {
                    value: 0,
                    ty: "L" | "I"
                }
            })
        );
        if self.enhanced
            && ty.starts_with(['L', '['])
            && ((method.name == "<init>" && null)
                || (ambiguous_filter && value_type(argument, self.graph) != Some(ty)))
        {
            self.write(&format!("({}) ", self.format_descriptor(ty)));
            if null {
                self.write("null");
                return;
            }
        }
        self.write_typed_value(argument, ty);
    }
}

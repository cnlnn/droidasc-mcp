//! Inline proven static adapters without changing the Android API level.
use super::*;
use crate::access_bridge::codec::{Codec, prove};

impl MethodWriter<'_> {
    pub(super) fn write_marker_delegate(
        &mut self,
        creation: &crate::ir::InvokeExpression,
        parent: &str,
    ) -> Option<()> {
        let method = crate::access_bridge::marker::delegate::resolve(
            self.dex?,
            self.contracts?,
            self.current_class,
            creation,
            parent,
        )?;
        let arg = creation.arguments.first()?;
        let Value::Variable(id) = arg else {
            return None;
        };
        if self.graph.variables.get(*id)?.ty.as_deref()? != method.class || self.is_this(arg) {
            return None;
        }
        let mut defs = self
            .graph
            .nodes
            .iter()
            .filter(|n| n.active)
            .flat_map(|n| &n.statements)
            .filter(|s| s.defined_variable() == Some(*id));
        if !self.graph.variables.is_declared(*id)
            && (!self.is_declared(*id) || !matches!(defs.next(), Some(Statement::Assign { .. })))
        {
            return None;
        }
        if defs.next().is_some() {
            return None;
        }
        self.write(&format!("new {}() {{\n", self.format_descriptor(parent)));
        self.indentation += 4;
        self.write_indent();
        self.output.projections.insert("private_forwarder");
        self.write("/* Java only: anonymous projection of private forwarding class */\n");
        self.write_indent();
        self.write(&format!(
            "private final {} delegate = ",
            self.format_descriptor(&method.class)
        ));
        self.write_value(arg);
        self.write(";\n");
        self.write_indent();
        self.write(&format!(
            "@Override public {} {}(",
            self.format_descriptor(&method.return_type),
            crate::types::java_identifier(&method.name)
        ));
        for (i, ty) in method.parameters.iter().enumerate() {
            if i != 0 {
                self.write(", ");
            }
            self.write(&format!("{} arg{i}", self.format_descriptor(ty)));
        }
        self.write(") {\n");
        self.indentation += 4;
        self.write_indent();
        self.write("return this.delegate.");
        self.write_called_method(&method);
        self.write("(");
        for i in 0..method.parameters.len() {
            if i != 0 {
                self.write(", ");
            }
            self.write(&format!("arg{i}"));
        }
        self.write(");\n");
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        self.indentation -= 4;
        self.write_indent();
        self.write("}");
        Some(())
    }

    pub(super) fn write_inline_accessor(&mut self, rhs: &Value) -> Option<()> {
        if !self.enhanced {
            return None;
        }
        let Value::Invoke(outer) = rhs else {
            return None;
        };
        let (call, cast) = match outer.kind {
            InvokeKind::Static => (outer, None),
            InvokeKind::Interface | InvokeKind::Virtual if self.is_this(&outer.base) => {
                // No earlier argument or observable receiver evaluation can
                // move across the read; the remaining arguments stay in place.
                let Value::CheckCast(cast) = outer.arguments.first()? else {
                    return None;
                };
                let Value::Invoke(call) = &cast.value else {
                    return None;
                };
                if outer.method.parameters.first()? != &cast.descriptor {
                    return None;
                }
                (call, Some(cast))
            }
            _ => return None,
        };
        let codec = prove(self.dex?, self.current_class, call, self.nested_root)?;
        let aliases: &[&str] = match (&codec, cast) {
            (Codec::Read { .. }, Some(_)) => &["$parcel", "$creator"],
            (Codec::Write { list: Some(_), .. }, None) => &["$parcel", "$items", "$flags"],
            (Codec::Write { list: None, .. }, None) => &["$parcel", "$item", "$flags"],
            _ => return None,
        };
        if let Some(cast) = cast
            && (outer.arguments.len() != outer.method.parameters.len()
                || !cast.descriptor.starts_with(['L', '[']))
        {
            return None;
        }
        self.codec_line("{\n");
        self.indentation += 4;
        // Snapshot once, in DEX order. In particular a static Creator field
        // is read before the marker even when the decoded object is null.
        for ((arg, ty), name) in call
            .arguments
            .iter()
            .zip(&call.method.parameters)
            .zip(aliases)
        {
            self.codec_line(&format!("final {} {name} = ", self.format_descriptor(ty)));
            self.write_typed_value(arg, ty);
            self.write(";\n");
        }
        match codec {
            Codec::Read { marker, create } => {
                self.codec_line("this.");
                self.write_called_method(&outer.method);
                self.write(&format!(
                    "(({}) ($parcel.",
                    self.format_descriptor(&outer.method.parameters[0])
                ));
                self.write_called_method(&marker);
                self.write("() == 0 ? null : $creator.");
                self.write_called_method(&create);
                self.write("($parcel))");
                for (arg, ty) in outer.arguments.iter().zip(&outer.method.parameters).skip(1) {
                    self.write(", ");
                    self.write_typed_value(arg, ty);
                }
                self.write(");\n");
            }
            Codec::Write {
                marker,
                encode,
                list,
            } => {
                if let Some((size, get)) = list {
                    self.codec_line("if ($items == null) {\n");
                    self.indentation += 4;
                    self.codec_int(&marker, "-1");
                    self.indentation -= 4;
                    self.codec_line("} else {\n");
                    self.indentation += 4;
                    self.codec_line("final int $count = $items.");
                    self.write_called_method(&size);
                    self.write("();\n");
                    self.codec_int(&marker, "$count");
                    self.codec_line("for (int $index = 0; $index < $count; $index++) {\n");
                    self.indentation += 4;
                    self.codec_line(
                        "final android.os.Parcelable $item = (android.os.Parcelable) $items.",
                    );
                    self.write_called_method(&get);
                    self.write("($index);\n");
                    self.codec_item(&marker, &encode);
                    self.indentation -= 4;
                    self.codec_line("}\n");
                    self.indentation -= 4;
                    self.codec_line("}\n");
                } else {
                    self.codec_item(&marker, &encode);
                }
            }
        }
        self.indentation -= 4;
        self.codec_line("}\n");
        Some(())
    }

    fn codec_line(&mut self, text: &str) {
        self.write_indent();
        self.write(text);
    }

    fn codec_int(&mut self, marker: &MethodReference, value: &str) {
        self.codec_line("$parcel.");
        self.write_called_method(marker);
        self.write(&format!("({value});\n"));
    }

    fn codec_item(&mut self, marker: &MethodReference, encode: &MethodReference) {
        self.codec_line("if ($item == null) {\n");
        self.indentation += 4;
        self.codec_int(marker, "0");
        self.indentation -= 4;
        self.codec_line("} else {\n");
        self.indentation += 4;
        self.codec_int(marker, "1");
        self.codec_line("$item.");
        self.write_called_method(encode);
        self.write("($parcel, $flags);\n");
        self.indentation -= 4;
        self.codec_line("}\n");
    }
}

//! Recognize D8's synthetic int[enum.ordinal()] tables by their complete
//! initializer, not by assuming that the case key is ordinal + 1.
use super::*;
use crate::dex::instruction::Operands;
use std::collections::{BTreeMap, HashSet};

pub(super) struct EnumSwitch<'v> {
    pub selector: &'v Value,
    pub cases: BTreeMap<i32, FieldReference>,
}

impl MethodWriter<'_> {
    pub(super) fn enum_switch<'v>(&self, value: &'v Value) -> Option<EnumSwitch<'v>> {
        if !self.enhanced {
            return None;
        }
        let Value::ArrayLoad(load) = value else {
            return None;
        };
        let (Value::StaticField(map), Value::Invoke(index)) = (&load.array, &load.index) else {
            return None;
        };
        if !map.name.starts_with("$SwitchMap$")
            || map.ty.as_ref() != "[I"
            || index.kind != InvokeKind::Virtual
            || index.method.name != "ordinal"
            || index.method.return_type != "I"
            || !index.arguments.is_empty()
        {
            return None;
        }
        let dex = self.dex?;
        let ty = value_type(&index.base, self.graph)?;
        let enumeration = dex.class(ty)?;
        if enumeration.access_flags & 0x4000 == 0
            || dex.class_superclass(enumeration).ok()?? != "Ljava/lang/Enum;"
            || (index.method.class != ty && index.method.class != "Ljava/lang/Enum;")
        {
            return None;
        }
        let holder = dex.class(&map.class)?;
        let ([slot], [init]) = (
            holder.static_fields.as_slice(),
            holder.direct_methods.as_slice(),
        ) else {
            return None;
        };
        if holder.access_flags & 0x1000 == 0
            || slot.access_flags & 0x1018 != 0x1018
            || !holder.instance_fields.is_empty()
            || !holder.virtual_methods.is_empty()
            || !holder.interfaces.is_empty()
            || dex.class_superclass(holder).ok()?? != "Ljava/lang/Object;"
            || dex.field(slot.field_idx).ok()?.name != map.name.as_ref()
            || dex.method(init.method_idx).ok()?.name != "<clinit>"
        {
            return None;
        }
        let code = dex.code(init).ok()??;
        let ops = code.decode().ok()?;
        let [values, mv, len, alloc, save, rest @ ..] = ops.as_slice() else {
            return None;
        };
        let mut rest = rest;
        let Operands::Invoke {
            count: 0,
            index: method,
            ..
        } = values.operands
        else {
            return None;
        };
        let values_method = dex.method(method).ok()?;
        let Operands::Register(array) = mv.operands else {
            return None;
        };
        let Operands::Registers2Index {
            a,
            b,
            index: array_type,
        } = alloc.operands
        else {
            return None;
        };
        if values.opcode != 0x71
            || values_method.class != ty
            || values_method.name != "values"
            || values_method.descriptor != format!("()[{ty}")
            || mv.opcode != 0x0c
            || len.opcode != 0x21
            || len.operands != (Operands::Registers2 { a: array, b: array })
            || alloc.opcode != 0x23
            || a != array
            || b != array
            || dex.type_descriptor(array_type).ok()? != "[I"
            || save.opcode != 0x69
            || save.operands
                != (Operands::RegisterIndex {
                    a: array,
                    index: slot.field_idx,
                })
        {
            return None;
        }
        let mut cases = BTreeMap::new();
        let mut fields = HashSet::new();
        for region in &code.tries {
            let start = rest.first()?.offset / 2;
            if !cases.is_empty() || rest.first()?.operands == save.operands {
                let (reload, tail) = rest.split_first()?;
                if reload.opcode != 0x62 || reload.operands != save.operands {
                    return None;
                }
                rest = tail;
            }
            let [get, ordinal, result, literal, put, tail @ ..] = rest else {
                return None;
            };
            let Operands::RegisterIndex {
                a: obj,
                index: field,
            } = get.operands
            else {
                return None;
            };
            let Operands::Invoke {
                count: 1,
                registers,
                index: ord,
            } = ordinal.operands
            else {
                return None;
            };
            let Operands::Register(pos) = result.operands else {
                return None;
            };
            let Operands::RegisterLiteral { a: key, value } = literal.operands else {
                return None;
            };
            let symbol = dex.field(field).ok()?;
            let ord = dex.method(ord).ok()?;
            if get.opcode != 0x62
                || obj == array
                || symbol.ty != ty
                || symbol.class != ty
                || !enumeration
                    .static_fields
                    .iter()
                    .any(|f| f.field_idx == field && f.access_flags & 0x4009 == 0x4009)
                || !fields.insert(field)
                || crate::types::java_identifier(symbol.name) != symbol.name
                || ordinal.opcode != 0x6e
                || registers[0] != obj
                || ord.name != "ordinal"
                || ord.descriptor != "()I"
                || (ord.class != ty && ord.class != "Ljava/lang/Enum;")
                || result.opcode != 0x0a
                || pos == array
                || key == array
                || key == pos
                || !matches!(literal.opcode, 0x12..=0x14)
                || value == 0
                || put.opcode != 0x4b
                || put.operands
                    != (Operands::Registers3 {
                        a: key,
                        b: array,
                        c: pos,
                    })
            {
                return None;
            }
            // Only an ignored missing enum field may skip to the next entry.
            let end = tail.first()?.offset / 2;
            let handler = code
                .handlers
                .iter()
                .find(|h| h.offset == u32::from(region.handler_off))?;
            let &[(exc, dest)] = handler.handlers.as_slice() else {
                return None;
            };
            if handler.catch_all_addr.is_some()
                || dex.type_descriptor(exc).ok()? != "Ljava/lang/NoSuchFieldError;"
                || start != region.start_addr
                || start + u32::from(region.insn_count) != end
            {
                return None;
            }
            if cases
                .insert(
                    i32::try_from(value).ok()?,
                    FieldReference {
                        class: ty.into(),
                        name: symbol.name.into(),
                        ty: ty.into(),
                    },
                )
                .is_some()
            {
                return None;
            }
            rest = if dest == end {
                tail
            } else {
                // Debug D8 keeps a goto around a dead move-exception.
                let [jump, ignored, after @ ..] = tail else {
                    return None;
                };
                if !matches!(jump.opcode, 0x28..=0x2a)
                    || ignored.opcode != 0x0d
                    || dest != ignored.offset / 2
                    || jump.branch_targets()?.as_slice() != [Some(after.first()?.offset)]
                {
                    return None;
                }
                after
            };
        }
        if cases.is_empty() || rest.len() != 1 || rest[0].opcode != 0x0e {
            return None;
        }
        Some(EnumSwitch {
            selector: &index.base,
            cases,
        })
    }

    pub(super) fn write_enum_assignment(&mut self, id: VariableId, value: &Value) -> Option<()> {
        let table = self.enum_switch(value)?;
        if self.graph.variables.get(id)?.ty.as_deref() != Some("I") {
            return None;
        }
        self.write_declaration(id);
        self.write_indent();
        self.write("switch (");
        self.write_value(table.selector);
        self.write(") {\n");
        self.indentation += 4;
        for (key, field) in table.cases {
            self.write_indent();
            self.write("case ");
            self.write_field_name(&field, false);
            self.write(": ");
            self.write_variable(id);
            self.write(&format!(" = {key}; break;\n"));
        }
        self.write_indent();
        self.write("default: ");
        self.write_variable(id);
        self.write(" = 0;\n");
        self.indentation -= 4;
        self.write_indent();
        self.write("}\n");
        Some(())
    }
}

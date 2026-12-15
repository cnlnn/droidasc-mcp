//! Keep only proven call templates when the helper lives in another DEX.
//! Never carry a dex-local method, register, or string index into the caller.
use super::{
    Constant, ConstantValue, FieldReference, InvokeExpression, InvokeKind, MethodReference, Value,
};
use crate::dex::{DexFile, EncodedMethod, ResolvedMethod, instruction::Operands};
use crate::types::descriptor_to_java_enhanced;

pub(crate) enum Forward {
    Field(FieldReference),
    Call(InvokeKind, MethodReference),
    ParameterCheck(MethodReference, String),
}

fn reference(dex: &DexFile<'_>, target: ResolvedMethod<'_>) -> Option<MethodReference> {
    Some(MethodReference {
        class: target.class.into(),
        name: target.name.into(),
        return_type: target.return_type.into(),
        parameters: target
            .parameter_type_indices
            .iter()
            .map(|&i| dex.type_descriptor(i).ok().map(str::to_owned))
            .collect::<Option<Vec<_>>>()?,
    })
}

impl Forward {
    // D8 API outlines split a platform call into a synthetic static method.
    // Only fold exact, ordered forwarding (no conversions, catches or stores).
    pub(crate) fn platform(
        dex: &DexFile<'_>,
        index: u32,
        wrapper: ResolvedMethod<'_>,
    ) -> Option<Self> {
        if !wrapper.class.contains("$$ExternalSyntheticApiModelOutline") {
            return None;
        }
        let class = dex.class(wrapper.class)?;
        if class.access_flags & 0x1000 == 0
            || !class.instance_fields.is_empty()
            || !crate::recovery::stateless_holder(dex, class)

        {
            return None;
        }
        let method = class
            .direct_methods
            .iter()
            .find(|m| m.method_idx == index)?;
        if method.access_flags & (0x1008 | 0x20 | 0x20000) != 0x1008 {
            return None;
        }
        let body = dex.code(method).ok()??;
        if !body.tries.is_empty() {
            return None;
        }
        let code = body.decode().ok()?;
        let platform = |owner: &str| owner.starts_with("Landroid/") || owner.starts_with("Ljava/");
        let ret = match wrapper.return_type.as_bytes().first()? {
            b'V' => 0x0e,
            b'L' | b'[' => 0x11,
            b'D' | b'J' => 0x10,
            _ => 0x0f,
        };
        let call = match code.as_slice() {
            [get, end]
                if wrapper.parameter_type_indices.is_empty()
                    && get.opcode == 0x62
                    && ret == 0x11 =>
            {
                let Operands::RegisterIndex { a, index } = get.operands else {
                    return None;
                };
                let field = dex.field_metadata(index).ok()?;
                return (platform(&field.class)
                    && field.ty.as_ref() == wrapper.return_type
                    && end.opcode == ret
                    && end.operands == Operands::Register(a))
                .then(|| {
                    Self::Field(FieldReference {
                        class: field.class,
                        name: field.name,
                        ty: field.ty,
                    })
                });
            }
            [call, end] if ret == 0x0e && end.opcode == ret => call,
            [call, mv, end]
                if ret != 0x0e
                    && mv.opcode == ret - 5
                    && end.opcode == ret
                    && mv.operands == end.operands =>
            {
                call
            }
            _ => return None,
        };
        let kind = match call.opcode {
            0x6e | 0x74 => InvokeKind::Virtual,
            0x71 | 0x77 => InvokeKind::Static,
            0x72 | 0x78 => InvokeKind::Interface,
            _ => return None,
        };
        let invoke = call.invocation().ok()?;
        let first = body.registers_size.checked_sub(body.ins_size)?;
        if !invoke.forwards(first..body.registers_size) {
            return None;
        }
        let target = dex.method(invoke.index).ok()?;
        if !platform(target.class)
            || target.class.contains("$ExternalSyntheticApiModelOutline")
            || target.return_type != wrapper.return_type
        {
            return None;
        }

        let params = if kind == InvokeKind::Static {
            wrapper.parameter_type_indices
        } else {
            let (&receiver, rest) = wrapper.parameter_type_indices.split_first()?;
            if dex.type_descriptor(receiver).ok()? != target.class {
                return None;
            }
            rest
        };
        if params != target.parameter_type_indices {
            return None;
        }
        Some(Self::Call(kind, reference(dex, target)?))
    }

    // Kotlin interface defaults sometimes consist solely of an argument
    // null check. Keep that check and its literal; dropping a receiver is
    // allowed only at a call site passing the current instance.
    pub(crate) fn parameter_check(
        dex: &DexFile<'_>,
        caller: &DexFile<'_>,
        method: &EncodedMethod,
        wrapper: ResolvedMethod<'_>,
    ) -> Option<Self> {
        let &[interface, parameter] = wrapper.parameter_type_indices else {
            return None;
        };
        if wrapper.return_type != "V"
            || !wrapper.name.starts_with("$default$")
            || dex.type_descriptor(interface).ok()?.strip_suffix(';')
                != wrapper.class.strip_suffix("$-CC;")
            || !dex.type_descriptor(parameter).ok()?.starts_with(['L', '['])
        {
            return None;
        }
        let body = dex.code(method).ok()??;
        if !body.tries.is_empty() || body.ins_size != 2 {
            return None;
        }
        let ops = body.decode().ok()?;
        let [label, call, end] = ops.as_slice() else {
            return None;
        };
        if !matches!(label.opcode, 0x1a | 0x1b)
            || !matches!(call.opcode, 0x71 | 0x77)
            || end.opcode != 0x0e
        {
            return None;
        }
        let Operands::RegisterIndex { a, index } = label.operands else {
            return None;
        };
        let param = body.registers_size.checked_sub(1)?;
        if a == param {
            return None;
        }
        let target = dex.method(call.invoke_target(0x71, &[param, a])?).ok()?;
        if target.class != "Lkotlin/jvm/internal/Intrinsics;"
            || target.name != "checkNotNullParameter"
            || target.descriptor != "(Ljava/lang/Object;Ljava/lang/String;)V"
        {
            return None;
        }
        let scope = if dex.class(target.class).is_some() {
            dex
        } else {
            caller
        };
        let class = scope.class(target.class)?;
        if class.access_flags & 1 == 0
            || !class.direct_methods.iter().any(|m| {
                m.access_flags & 0x1009 == 9
                    && scope
                        .method(m.method_idx)
                        .is_ok_and(|r| r.name == target.name && r.descriptor == target.descriptor)
            })
        {
            return None;
        }
        Some(Self::ParameterCheck(
            reference(dex, target)?,
            dex.string(index).ok()?.into(),
        ))
    }

    pub(crate) fn expand(&self, args: &[Value], receiver_is_this: bool) -> Option<Value> {
        let (kind, method, arguments) = match self {
            Self::Field(field) => {
                return args
                    .is_empty()
                    .then(|| Value::StaticField(Box::new(field.clone())));
            }
            Self::ParameterCheck(m, text) => {
                let [_, arg] = args else { return None };
                if !receiver_is_this {
                    return None;
                }
                (
                    InvokeKind::Static,
                    m,
                    vec![
                        arg.clone(),
                        Value::Constant(Constant {
                            value: ConstantValue::String(text.clone()),
                        }),
                    ],
                )
            }
            Self::Call(kind, m) => (*kind, m, args.to_vec()),
        };
        let (base, arguments) = if kind == InvokeKind::Static {
            (
                Value::BaseClass {
                    name: descriptor_to_java_enhanced(&method.class),
                },
                arguments,
            )
        } else {
            let mut iter = arguments.into_iter();
            (iter.next()?, iter.collect())
        };
        if method.parameters.len() != arguments.len() {
            return None;
        }
        Some(Value::Invoke(Box::new(InvokeExpression {
            kind,
            method: method.clone(),
            base,
            arguments,
        })))
    }
}

//! Kotlin may lower reads and writes of a delegated property to private
//! static methods. A physical SAM cannot name those methods. Recover only
//! the exact erased interface call, including a getter's checked cast.
use crate::dex::{DexFile, EncodedMethod, ResolvedMethod, instruction::Operands};
use crate::ir::{
    CheckCastExpression, InvokeExpression, InvokeKind, MethodReference, Statement, Value,
};
use crate::types::descriptor_to_java_enhanced;

pub(super) struct Delegate<'a> {
    helper: ResolvedMethod<'a>,
    target: ResolvedMethod<'a>,
}

impl<'a> Delegate<'a> {
    pub(super) fn resolve(
        dex: &'a DexFile<'_>,
        method: &EncodedMethod,
        helper: ResolvedMethod<'a>,
    ) -> Option<Self> {
        if method.access_flags & 0x2053f != 0x1a || !helper.name.contains("$lambda$") {
            return None;
        }
        let code = dex.code(method).ok()??;
        let ops = code.decode().ok()?;
        let (call, tail) = ops.split_first()?;
        if !code.tries.is_empty()
            || !matches!(call.opcode, 0x72 | 0x78)
            || usize::from(code.ins_size) != helper.parameter_type_indices.len()
            || !helper.parameter_type_indices.iter().all(|&id| {
                dex.type_descriptor(id)
                    .is_ok_and(|ty| ty.starts_with(['L', '[']))
            })
        {
            return None;
        }
        let first = code.registers_size.checked_sub(code.ins_size)?;
        let invocation = call.invocation().ok()?;
        if !invocation.forwards(first..code.registers_size) {
            return None;
        }
        let index = invocation.index;

        let target = dex.method(index).ok()?;
        match (code.ins_size, target.descriptor, tail) {
            (1, "()Ljava/lang/Object;", [moved, cast, ret])
                if moved.opcode == 0x0c && cast.opcode == 0x1f && ret.opcode == 0x11 =>
            {
                let Operands::RegisterIndex { a, index } = cast.operands else {
                    return None;
                };
                if moved.operands != Operands::Register(a)
                    || ret.operands != moved.operands
                    || dex.type_descriptor(index).ok()? != helper.return_type
                {
                    return None;
                }
            }
            (2, "(Ljava/lang/Object;)V", [ret])
                if ret.opcode == 0x0e && helper.return_type == "V" =>
            {
                ()
            }
            _ => return None,
        }
        Some(Self { helper, target })
    }

    fn matches(&self, method: &MethodReference) -> bool {
        self.helper.class == method.class
            && self.helper.name == method.name
            && self.helper.descriptor
                == format!("({}){}", method.parameters.concat(), method.return_type)
    }

    fn invoke(&self, args: &[Value]) -> Option<Value> {
        let (base, values) = args.split_first()?;
        let cast = |value: Value, ty: &str| {
            Value::CheckCast(Box::new(CheckCastExpression {
                value,
                ty: descriptor_to_java_enhanced(ty),
                descriptor: ty.to_owned(),
            }))
        };
        let value = Value::Invoke(Box::new(InvokeExpression {
            kind: InvokeKind::Interface,
            base: base.clone(),
            arguments: values
                .iter()
                .map(|v| cast(v.clone(), "Ljava/lang/Object;"))
                .collect(),
            method: MethodReference {
                class: self.target.class.into(),
                name: self.target.name.into(),
                parameters: vec!["Ljava/lang/Object;".into(); values.len()],
                return_type: self.target.return_type.into(),
            },
        }));
        Some(if values.is_empty() {
            cast(value, self.helper.return_type)
        } else {
            value
        })
    }
}

pub(super) fn expand(statements: &mut [Statement], delegates: &[Delegate<'_>]) -> Option<()> {
    let mut pending = delegates.iter().peekable();
    for stmt in statements {
        let Some(next) = pending.peek() else { break };
        let Statement::Assign { rhs, .. } = stmt else {
            continue;
        };
        if let Value::Invoke(call) = rhs
            && call.kind == InvokeKind::Static
            && next.matches(&call.method)
        {
            *rhs = next.invoke(&call.arguments)?;
            pending.next();
        }
    }
    pending.next().is_none().then_some(())
}

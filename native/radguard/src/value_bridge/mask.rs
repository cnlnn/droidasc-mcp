//! Kotlin facade methods may be declared on a package-private ancestor.
//! D8 turns their default diamonds into forward jumps and shared temporaries.
//! Keep a closed, side-effect-free register program, never DEX-local indices.
use crate::dex::{DexFile, instruction::Operands};
use crate::ir::{Constant, ConstantValue, MethodReference, Value};
use std::collections::HashSet;

enum Step {
    Move(u16, u16),
    Literal(u16, ConstantValue),
    And(u16, u16, i32),
    Test(u16, bool, usize),
    Jump(usize),
}

pub(crate) struct Program {
    target: MethodReference,
    steps: Vec<Step>,
    first: u16,
    output: u16,
    registers: u16,
}

#[derive(Clone)]
enum Slot {
    Argument(usize),
    Mask,
    Test(bool),
    Literal(ConstantValue),
}

impl Program {
    pub(super) fn resolve(
        dex: &DexFile<'_>,
        facade: &str,
        name: &str,
        proto: &str,
    ) -> Option<Self> {
        let base = name.strip_suffix("$default")?;
        if base.contains('-')
            || base.ends_with("$default")
            || dex.class(facade)?.access_flags & 1 == 0
        {
            return None;
        }
        let (params, result) = proto.split_once(')')?;
        let params = params.strip_suffix("ILjava/lang/Object;")?;
        let mut owner = facade;
        let mut seen = HashSet::new();
        let (decl, m) = loop {
            if !seen.insert(owner) {
                return None;
            }
            let class = dex.class(owner)?;
            let mut found = None;
            let mut shadows = false;
            for method in class.methods() {
                let m = dex.method(method.method_idx).ok()?;
                if m.class != owner {
                    return None;
                }
                if m.name == name && m.descriptor == proto {
                    if found.replace((method, m)).is_some() {
                        return None;
                    }
                }
                // Do not bind a hidden target through a child facade.
                if m.name == base {
                    shadows = true;
                    if m.descriptor.split_once(')')?.0 == params && m.return_type != result {
                        return None;
                    }
                }
            }
            if let Some(pair) = found {
                break pair;
            }
            if shadows {
                return None;
            }
            owner = dex.class_superclass(class).ok()??;
        };
        let [params @ .., mask, marker] = m.parameter_type_indices else {
            return None;
        };
        if decl.access_flags & 0x21529 != 0x1009
            || dex.type_descriptor(*mask).ok()? != "I"
            || dex.type_descriptor(*marker).ok()? != "Ljava/lang/Object;"
            || !m.return_type.starts_with(['L', '['])
        {
            return None;
        }
        let code = dex.code(decl).ok()??;
        if !code.tries.is_empty() || usize::from(code.ins_size) != params.len() + 2 {
            return None;
        }
        let ops = code.decode().ok()?;
        let [head @ .., call, mv, ret] = ops.as_slice() else {
            return None;
        };
        let Operands::InvokeRange {
            start,
            count,
            index,
        } = call.operands
        else {
            return None;
        };
        let target = dex.method(index).ok()?;
        if call.opcode != 0x77
            || target.class != owner
            || target.name != base
            || target.parameter_type_indices != params
            || target.return_type != m.return_type
            || usize::from(count) != params.len()
            || start.checked_add(u16::from(count))? > code.registers_size
            || mv.opcode != 0x0c
            || ret.opcode != 0x11
            || mv.operands != ret.operands
            || !dex
                .class(owner)?
                .direct_methods
                .iter()
                .any(|d| d.method_idx == index && d.access_flags & 0x100f == 9)
        {
            return None;
        }
        let mut steps = Vec::new();
        for (i, op) in head.iter().enumerate() {
            let dest = || {
                let targets = op.branch_targets()?;
                let offset = (*targets.as_slice().last()?)?;
                let t = ops.binary_search_by_key(&offset, |s| s.offset).ok()?;
                (i < t && t <= head.len()).then_some(t)
            };
            steps.push(match (op.opcode, &op.operands) {
                (0x01..=0x03 | 0x07..=0x09, Operands::Registers2 { a, b }) => Step::Move(*a, *b),
                (0x12..=0x15, Operands::RegisterLiteral { a, value }) => Step::Literal(
                    *a,
                    ConstantValue::Integer {
                        value: *value,
                        ty: "I",
                    },
                ),
                (0x1a | 0x1b, Operands::RegisterIndex { a, index }) => {
                    Step::Literal(*a, ConstantValue::String(dex.string(*index).ok()?.into()))
                }
                (0xd5 | 0xdd, Operands::Registers2Literal { a, b, value })
                    if (*value as u32).is_power_of_two() =>
                {
                    Step::And(*a, *b, *value)
                }
                (
                    0x38 | 0x39,
                    Operands::Branch {
                        count: 1,
                        registers,
                        ..
                    },
                ) => Step::Test(registers[0], op.opcode == 0x39, dest()?),
                (0x28..=0x2a, Operands::Branch { .. }) => Step::Jump(dest()?),
                _ => return None,
            });
        }
        if !steps.iter().any(|s| matches!(s, Step::Test(..))) {
            return None;
        }
        Some(Self {
            target: MethodReference {
                class: facade.into(),
                name: base.into(),
                return_type: m.return_type.into(),
                parameters: params
                    .iter()
                    .map(|p| dex.type_descriptor(*p).ok().map(str::to_owned))
                    .collect::<Option<_>>()?,
            },
            first: code.registers_size.checked_sub(code.ins_size)?,
            output: start,
            registers: code.registers_size,
            steps,
        })
    }

    pub(super) fn expand(
        &self,
        args: &[Value],
        mask: i64,
    ) -> Option<(&MethodReference, Vec<Value>)> {
        if args.len() != self.target.parameters.len() {
            return None;
        }
        let mut regs = vec![None; usize::from(self.registers)];
        let first = usize::from(self.first);
        for i in 0..args.len() {
            regs[first + i] = Some(Slot::Argument(i));
        }
        regs[first + args.len()] = Some(Slot::Mask);
        let mut ip = 0;
        while let Some(step) = self.steps.get(ip) {
            ip += 1;
            let (dst, slot) = match *step {
                Step::Move(d, s) => (d, regs.get(usize::from(s))?.clone()?),
                Step::Literal(d, ref value) => (d, Slot::Literal(value.clone())),
                Step::And(d, s, bit) => {
                    if !matches!(regs.get(usize::from(s))?, Some(Slot::Mask)) {
                        return None;
                    }
                    (d, Slot::Test(mask & i64::from(bit) != 0))
                }
                Step::Test(s, expected, to) => {
                    let Some(Slot::Test(test)) = regs.get(usize::from(s))? else {
                        return None;
                    };
                    if *test == expected {
                        ip = to;
                    }
                    continue;
                }
                Step::Jump(to) => {
                    ip = to;
                    continue;
                }
            };
            *regs.get_mut(usize::from(dst))? = Some(slot);
        }
        let mut values = Vec::new();
        for (i, arg) in args.iter().enumerate() {
            let ty = self.target.parameters[i].as_str();
            let value = match regs[usize::from(self.output) + i].as_ref()? {
                Slot::Argument(j) if *j == i => arg.clone(),
                Slot::Literal(v) if matches!(arg, Value::Variable(_) | Value::Constant(_)) => {
                    let value = match v {
                        ConstantValue::Integer { value: 0, .. } if ty.starts_with(['L', '[']) => {
                            ConstantValue::Integer { value: 0, ty: "L" }
                        }
                        ConstantValue::Integer { .. } if ty == "I" => v.clone(),
                        ConstantValue::String(_)
                            if matches!(
                                ty,
                                "Ljava/lang/String;"
                                    | "Ljava/lang/CharSequence;"
                                    | "Ljava/lang/Object;"
                            ) =>
                        {
                            v.clone()
                        }
                        _ => return None,
                    };
                    Value::Constant(Constant { value })
                }
                _ => return None,
            };
            values.push(value);
        }
        Some((&self.target, values))
    }
}

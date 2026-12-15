use crate::artifact::Artifact;
use anyhow::{Context, Result, bail, ensure};
use radguard::dex::{
    DexFile,
    instruction::{DecodedInstruction, Operands},
};
use serde_json::{Value, json};
use std::collections::HashSet;

fn direct_call(insn: &DecodedInstruction) -> Result<Option<u32>> {
    match (insn.opcode, &insn.operands) {
        (0x6e..=0x72, Operands::Invoke { index, .. })
        | (0x74..=0x78, Operands::InvokeRange { index, .. }) => Ok(Some(*index)),
        (0xfa, Operands::InvokePolymorphic { method_idx, .. })
        | (0xfb, Operands::InvokePolymorphicRange { method_idx, .. }) => Ok(Some(*method_idx)),
        (0x6e..=0x72 | 0x74..=0x78 | 0xfa | 0xfb, _) => bail!("malformed invoke operands"),
        // invoke-custom addresses a call-site, not a method ID.
        _ => Ok(None),
    }
}

fn identity(dex: &DexFile<'_>, index: u32) -> Result<String> {
    let m = dex.method(index)?;
    Ok(format!("{}->{}{}", m.class, m.name, m.descriptor))
}

struct Frontier {
    seen: HashSet<String>,
    current: HashSet<String>,
    next: HashSet<String>,
}

impl Frontier {
    fn new(root: &str) -> Self {
        let current = HashSet::from([root.to_owned()]);
        Self {
            seen: current.clone(),
            current,
            next: HashSet::new(),
        }
    }
    fn discover(&mut self, name: &str) {
        // Keep all edges, including recursion, but expand each node only once.
        if self.seen.insert(name.to_owned()) {
            self.next.insert(name.to_owned());
        }
    }
    fn advance(&mut self) {
        self.current = std::mem::take(&mut self.next);
    }
}

impl Artifact {
    pub fn call_graph(
        &mut self,
        method_descriptor: &str,
        direction: &str,
        depth: usize,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(depth > 0 && limit > 0, "depth and limit must be positive");
        let incoming = match direction {
            "callers" => true,
            "callees" => false,
            _ => bail!("direction must be callers or callees"),
        };
        let (owner, signature) = method_descriptor
            .split_once("->")
            .context("full method descriptor required")?;
        ensure!(
            owner.starts_with('L')
                && owner.ends_with(';')
                && signature.contains('(')
                && signature
                    .split_once(')')
                    .is_some_and(|(_, ret)| !ret.is_empty()),
            "full method descriptor required"
        );
        let directory = self.directory()?.clone();
        let mut frontier = Frontier::new(method_descriptor);
        let mut items = Vec::new();
        let mut total = 0;
        let mut root_defined = false;
        // Stream each breadth in physical entry / class / method / instruction
        // order. Do not retain unrequested edges or an APK-wide decoded graph.
        for level in 1..=depth {
            if frontier.current.is_empty() {
                break;
            }
            let relevant: HashSet<usize> = frontier
                .current
                .iter()
                .filter_map(|name| {
                    let (owner, _) = name.split_once("->")?;
                    directory.get(owner).copied()
                })
                .collect();
            for i in 0..self.entries.len() {
                if !incoming && !relevant.contains(&i) {
                    continue;
                }
                let data = self.bytes(i)?;
                let dex = DexFile::parse(&data)?;
                let selected = (0..dex.method_ids().len() as u32)
                    .map(|index| Ok(frontier.current.contains(&identity(&dex, index)?)))
                    .collect::<Result<Vec<bool>>>()?;
                for class in dex.classes() {
                    let owner = dex.class_descriptor(class)?;
                    for method in class.methods() {
                        let is_selected = *selected
                            .get(method.method_idx as usize)
                            .context("invalid method index")?;
                        if level == 1 && is_selected {
                            ensure!(!root_defined, "duplicate method declaration");
                            root_defined = true;
                        }
                        if !incoming && !is_selected {
                            continue;
                        }
                        let caller = dex.method(method.method_idx)?;
                        ensure!(caller.class == owner, "method declaration owner mismatch");
                        let Some(code) = dex.code(method)? else {
                            continue;
                        };
                        let decoded = code.decode().with_context(|| {
                            format!(
                                "invalid code in {owner}->{}{}",
                                caller.name, caller.descriptor
                            )
                        })?;
                        for insn in decoded {
                            let Some(index) = direct_call(&insn)? else {
                                continue;
                            };
                            if incoming
                                && !*selected
                                    .get(index as usize)
                                    .context("invalid method operand")?
                            {
                                continue;
                            }
                            let caller = identity(&dex, method.method_idx)?;
                            let callee = identity(&dex, index)?;
                            if total >= offset && items.len() < limit {
                                items.push(json!({
                                    "depth":level,"caller":caller,"callee":callee,
                                    "dex_entry":self.entries[i].0,"instruction_offset":insn.offset/2,
                                    "opcode":insn.mnemonic(),
                                }));
                            }
                            total += 1;
                            frontier.discover(if incoming { &caller } else { &callee });
                        }
                    }
                }
            }
            if level == 1 && !incoming {
                ensure!(root_defined, "method not found");
            }
            frontier.advance();
        }
        let end = offset + items.len();
        Ok(json!({
            "method_descriptor":method_descriptor,"direction":direction,"depth":depth,
            "root_defined":root_defined,"sha256":self.digest,"total":total,"offset":offset,
            "items":items,"next_offset":(end<total).then_some(end),
            "offset_unit":"code_units_from_method_start",
            "reference_semantics":"exact_static_instruction_operand",
            "runtime_target_resolution":"not_performed",
            "unexpanded_frontier_count":frontier.current.len(),
        }))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_children_and_cycles_do_not_reexpand() {
        let mut f = Frontier::new("root");
        f.discover("root");
        f.discover("A");
        f.discover("B");
        f.advance();
        assert_eq!(f.current.len(), 2);
        f.discover("C");
        f.discover("C");
        f.discover("B");
        f.advance();
        assert_eq!(f.current, HashSet::from(["C".to_owned()]));
        f.discover("root");
        f.advance();
        assert!(f.current.is_empty());
    }
}

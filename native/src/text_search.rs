use crate::{artifact::Artifact, instructions::instruction_row};
use anyhow::{Context, Result, ensure};
use radguard::dex::{DexFile, instruction::Operands};
use serde_json::{Value, json};

#[derive(Clone, Copy)]
pub enum Query<'a> {
    Pool(&'a str),
    Class(&'a str),
    Usage(&'a str),
    Body(&'a str),
}

struct Page {
    offset: usize,
    limit: usize,
    total: usize,
    items: Vec<Value>,
}

impl Page {
    fn record(&mut self, row: impl FnOnce() -> Value) {
        if self.total >= self.offset && self.items.len() < self.limit {
            self.items.push(row());
        }
        self.total += 1;
    }
}

fn render(row: &Value, constant: Option<&str>) -> String {
    let mut parts = vec![row["opcode"].as_str().unwrap().to_owned()];
    if let Some(regs) = row["registers"].as_array() {
        parts.extend(regs.iter().map(|n| format!("v{n}")));
    }
    if let Some(s) = constant {
        parts.push(json!(s).to_string());
    }
    if let Some(d) = row["target_descriptor"].as_str() {
        parts.push(d.to_owned());
    }
    for key in ["literal", "branch_target", "payload_at"] {
        if let Some(value) = row.get(key) {
            parts.push(value.to_string());
        }
    }
    parts.join(" ")
}

impl Artifact {
    pub fn text_page(
        &mut self,
        query: Query<'_>,
        offset: Option<usize>,
        limit: Option<usize>,
    ) -> Result<Value> {
        let mut page = Page {
            offset: offset.unwrap_or(0),
            limit: limit.unwrap_or(200),
            total: 0,
            items: vec![],
        };
        ensure!(page.limit > 0, "limit must be positive");
        let needle = match query {
            Query::Pool(v) | Query::Body(v) => v.to_lowercase(),
            Query::Usage(v) | Query::Class(v) => v.to_owned(),
        };
        ensure!(!needle.is_empty(), "expected nonempty literal or class");
        let directory = self.directory()?.clone();
        let range = if let Query::Class(name) = query {
            let i = *directory.get(name).context("class not found")?;
            i..i + 1
        } else {
            0..self.entries.len()
        };
        for i in range {
            let data = self.bytes(i)?;
            let dex = DexFile::parse(&data)?;
            let entry = &self.entries[i].0;
            if matches!(query, Query::Pool(_)) {
                for (index, value) in dex.strings().iter().enumerate() {
                    if value.to_lowercase().contains(&needle) {
                        page.record(
                            || json!({"dex_entry":entry,"string_index":index,"value":value}),
                        );
                    }
                }
                continue;
            }
            for class in dex.classes() {
                let owner = dex.class_descriptor(class)?;
                if matches!(query,Query::Class(name) if owner!=name) {
                    continue;
                }
                for method in class.methods() {
                    let Some(body) = dex.code(method)? else {
                        continue;
                    };
                    let decl = dex.method(method.method_idx)?;
                    ensure!(decl.class == owner, "method owner mismatch");
                    let code = body.decode()?;
                    for insn in &code {
                        let constant = match (&insn.operands, insn.opcode) {
                            (Operands::RegisterIndex { index, .. }, 0x1a | 0x1b) => {
                                Some((*index, dex.string(*index)?))
                            }
                            _ => None,
                        };
                        let text = match query {
                            Query::Body(_) => {
                                let row =
                                    instruction_row(&dex, &data, &code, insn, body.registers_size)?;
                                let text = render(&row, constant.map(|(_, s)| s));
                                if !text.to_lowercase().contains(&needle) {
                                    continue;
                                }
                                Some(text)
                            }
                            Query::Class(_) if constant.is_some() => None,
                            Query::Usage(_)
                                if constant.is_some_and(|(_, s)| s.contains(&needle)) =>
                            {
                                None
                            }
                            _ => continue,
                        };
                        page.record(||{
                            let mut row=json!({"dex_entry":entry,"class_name":owner,"method_name":decl.name,
                            "method_descriptor":format!("{owner}->{}{}",decl.name,decl.descriptor),
                            "instruction_offset":insn.offset/2,"opcode":insn.mnemonic()});
                            if let Some((index,value))=constant{
                                row["string_index"]=json!(index);
                                row["value"]=json!(value);
                            }
                            if let Some(text)=text{row["instruction"]=Value::String(text);}
                            row
                        });
                    }
                }
            }
        }
        let end = page.offset + page.items.len();
        Ok(
            json!({"sha256":self.digest,"items":page.items,"offset":page.offset,"total":page.total,
            "next_offset":(end<page.total).then_some(end),"offset_unit":"code_units_from_method_start"}),
        )
    }
}

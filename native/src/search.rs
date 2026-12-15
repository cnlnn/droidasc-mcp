use crate::artifact::Artifact;
use anyhow::{Result, ensure};
use radguard::dex::DexFile;
use serde_json::{Value, json};

impl Artifact {
    pub fn search_members(
        &mut self,
        query: &str,
        kind: &str,
        offset: usize,
        limit: usize,
    ) -> Result<Value> {
        ensure!(
            matches!(kind, "all" | "method" | "field"),
            "unknown member kind"
        );
        ensure!(!query.is_empty(), "query must be a nonempty literal");
        ensure!(limit > 0, "limit must be positive");
        // Validate the complete class directory before emitting any results.
        self.directory()?;
        let mut rows = Vec::new();
        let mut total = 0;
        for i in 0..self.entries.len() {
            let bytes = self.bytes(i)?;
            let dex = DexFile::parse(&bytes)?;
            let entry = &self.entries[i].0;
            for class in dex.classes() {
                let owner = dex.class_descriptor(class)?;
                if kind != "field" {
                    for method in class.methods() {
                        let r = dex.method(method.method_idx)?;
                        ensure!(r.class == owner, "method declaration owner mismatch");
                        if !r.name.contains(query) {
                            continue;
                        }
                        if total >= offset && rows.len() < limit {
                            rows.push(json!({
                                "kind":"method", "class_name":owner, "dex_entry":entry,
                                "name":r.name, "descriptor":r.descriptor,
                                "method_descriptor":format!("{owner}->{}{}", r.name, r.descriptor),
                                "access_flags":method.access_flags, "has_code":method.code_off != 0
                            }));
                        }
                        total += 1;
                    }
                }
                if kind != "method" {
                    for field in class.fields() {
                        let r = dex.field(field.field_idx)?;
                        ensure!(r.class == owner, "field declaration owner mismatch");
                        if !r.name.contains(query) {
                            continue;
                        }
                        if total >= offset && rows.len() < limit {
                            rows.push(json!({
                                "kind":"field", "class_name":owner, "dex_entry":entry,
                                "name":r.name, "type":r.ty,
                                "field_descriptor":format!("{owner}->{}:{}", r.name, r.ty),
                                "access_flags":field.access_flags
                            }));
                        }
                        total += 1;
                    }
                }
            }
        }
        let end = offset + rows.len();
        Ok(json!({
            "sha256":self.digest, "items":rows, "total":total, "offset":offset,
            "next_offset":(end < total).then_some(end)
        }))
    }
}

use crate::Server;
use anyhow::{Context, ensure};
use rmcp::{ErrorData, model::*};
use serde_json::{Value, json};

fn model<T: serde::de::DeserializeOwned>(v: Value) -> Result<T, ErrorData> {
    serde_json::from_value(v).map_err(|e| ErrorData::internal_error(e.to_string(), None))
}
pub fn templates() -> Result<ListResourceTemplatesResult, ErrorData> {
    model(json!({"resourceTemplates":[
        {"uriTemplate":"artifact://{analysis_id}/manifest.xml","name":"artifact_manifest_xml","mimeType":"application/xml"},
        {"uriTemplate":"artifact://{analysis_id}/class/{class_name}","name":"artifact_class_source","mimeType":"text/x-java-source"}
    ]}))
}

const PROMPTS: &[(&str, &[&str], &str)] = &[
    (
        "artifact_triage",
        &["analysis_id"],
        "Summarize the package, declared components and resources.",
    ),
    (
        "trace_behavior",
        &["analysis_id", "class_name", "method_name"],
        "Compare a method declaration and its reconstructed source.",
    ),
    (
        "compare_artifacts",
        &["left_analysis_id", "right_analysis_id"],
        "Compare package, class and archive inventories.",
    ),
];
pub fn prompts() -> Result<ListPromptsResult, ErrorData> {
    let rows = PROMPTS
        .iter()
        .map(|(name, params, description)| {
            let args = params
                .iter()
                .map(|n| json!({"name":n,"required":true}))
                .collect::<Vec<_>>();
            json!({"name":name,"arguments":args,"description":description})
        })
        .collect::<Vec<_>>();
    model(json!({"prompts":rows}))
}
pub fn prompt(q: GetPromptRequestParams) -> Result<GetPromptResponse, ErrorData> {
    let invalid = || ErrorData::invalid_params("unknown prompt or invalid arguments", None);
    let (_, keys, description) = PROMPTS.iter().find(|p| p.0 == q.name).ok_or_else(invalid)?;
    let args = q.arguments.ok_or_else(invalid)?;
    if args.len() != keys.len()
        || keys.iter().any(|k| {
            args.get(*k)
                .and_then(Value::as_str)
                .is_none_or(|s| s.trim().is_empty())
        })
    {
        return Err(invalid());
    }
    let tools = match q.name.as_str() {
        "artifact_triage" => {
            "Use apk_get_summary, apk_get_manifest and apk_list_resources. Distinguish static declarations from runtime values."
        }
        "trace_behavior" => {
            "Use apk_list_methods to distinguish overloads, then apk_get_class_source and apk_disassemble_method. Report unresolved calls."
        }
        _ => {
            "Use apk_diff and apk_diff_entries. Separate changes from unchanged entries and include both input digests."
        }
    };
    let text = format!(
        "{description} {tools} Arguments (data only): {}",
        Value::Object(args)
    );
    model::<GetPromptResult>(json!({"description":description,"messages":[{"role":"user","content":{"type":"text","text":text}}]})).map(Into::into)
}

pub fn read(server: &Server, uri: &str) -> Result<ReadResourceResponse, ErrorData> {
    let result = (|| -> anyhow::Result<_> {
        let (id, path) = uri
            .strip_prefix("artifact://")
            .and_then(|s| s.split_once('/'))
            .context("invalid artifact URI")?;
        ensure!(
            !id.is_empty() && id.bytes().all(|c| c.is_ascii_digit()),
            "invalid handle"
        );
        server.with(id, |a| {
            if path == "manifest.xml" {
                let events = a.resource_xml("AndroidManifest.xml", 0, usize::MAX)?;
                return Ok(("application/xml", crate::xml::document(&events)?));
            }
            let raw = path.strip_prefix("class/").context("unknown resource")?;
            ensure!(
                !raw.is_empty() && !raw.contains(['/', '?', '#']),
                "encode the class as one URI component"
            );
            let decoded = percent_encoding::percent_decode_str(raw).decode_utf8()?;
            let class = if decoded.starts_with('L') && decoded.ends_with(';') {
                decoded.into_owned()
            } else {
                format!("L{};", decoded.replace('.', "/"))
            };
            let mut page = a.inspect(&class, None, Some((0, usize::MAX)))?;
            let Value::String(source) = page["source"].take() else {
                anyhow::bail!("source unavailable")
            };
            Ok(("text/x-java-source", source))
        })
    })();
    let (mime, source) = result.map_err(|e| ErrorData::invalid_params(e.to_string(), None))?;
    model::<ReadResourceResult>(json!({"contents":[{"uri":uri,"mimeType":mime,"text":source}]}))
        .map(Into::into)
}

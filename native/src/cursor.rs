use anyhow::{Result, bail, ensure};
use base64::{Engine, engine::general_purpose::URL_SAFE_NO_PAD};
use serde_json::{Value, json};
use std::{
    hash::{BuildHasher, RandomState},
    sync::OnceLock,
};

// A cursor is a continuation within one worker, not an authorization token.
fn token(key: &[u8], offset: u64) -> String {
    static SEED: OnceLock<RandomState> = OnceLock::new();
    let tag = SEED.get_or_init(RandomState::new).hash_one((key, offset));
    URL_SAFE_NO_PAD.encode([offset.to_be_bytes(), tag.to_be_bytes()].concat())
}

pub fn page(
    key: impl serde::Serialize,
    offset: Option<usize>,
    cursor: Option<&str>,
    hint: Option<&str>,
    read: impl FnOnce(usize) -> Result<Value>,
) -> Result<Value> {
    let key = serde_json::to_vec(&key)?;
    let start = if let Some(c) = cursor {
        ensure!(offset.is_none(), "cursor and offset are mutually exclusive");
        let mut bytes = [0; 16];
        if c.len() != 22 || URL_SAFE_NO_PAD.decode_slice(c, &mut bytes) != Ok(16) {
            bail!("invalid cursor")
        }
        let pos = u64::from_be_bytes(bytes[..8].try_into()?);
        ensure!(
            token(&key, pos) == c,
            "invalid cursor for this query or session"
        );
        usize::try_from(pos)?
    } else {
        offset.unwrap_or_default()
    };
    let mut result = read(start)?;
    result["next_cursor"] = json!(result["next_offset"].as_u64().map(|n| token(&key, n)));
    if let Some(h) = hint
        && result["total"] == 0
    {
        result["hint"] = json!(h);
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn bound_continuation() -> Result<()> {
        let first = page("one", None, None, None, |_| Ok(json!({"next_offset":3})))?;
        let c = first["next_cursor"].as_str();
        for (key, offset, cursor) in [
            ("two", None, c),
            ("one", Some(0), c),
            ("one", None, Some("!")),
        ] {
            assert!(page(key, offset, cursor, None, |_| unreachable!()).is_err());
        }
        let tail = page("one", None, c, Some("empty"), |start| {
            assert_eq!(start, 3);
            Ok(json!({"total":3}))
        })?;
        assert!(tail["next_cursor"].is_null() && tail.get("hint").is_none());
        Ok(())
    }
}

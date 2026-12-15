use crate::dex::Directory;
use anyhow::{Result, ensure};
use serde_json::{Value, json};

pub fn classes(left: &Directory, right: &Directory, offset: usize, limit: usize) -> Result<Value> {
    ensure!(limit > 0, "limit must be positive");
    let mut a = left.keys().peekable();
    let mut b = right.keys().peekable();
    let mut items = vec![];
    let mut total = 0;
    loop {
        let (name, change) = match (a.peek(), b.peek()) {
            (None, None) => break,
            (Some(x), Some(y)) if x == y => {
                a.next();
                b.next();
                continue;
            }
            (Some(x), Some(y)) if x < y => (a.next().unwrap(), "removed"),
            (Some(_), None) => (a.next().unwrap(), "removed"),
            _ => (b.next().unwrap(), "added"),
        };
        if total >= offset && items.len() < limit {
            items.push(json!({"class_name":name,"change":change}));
        }
        total += 1;
    }
    let end = offset + items.len();
    Ok(
        json!({"scope":"direct_dex_class_identity","items":items,"total":total,"next_offset":(end<total).then_some(end)}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ignores_relocation_and_pages_both_directions() {
        let a = Directory::build(vec![("LA;".into(), 1), ("LC;".into(), 1)]).unwrap();
        let b = Directory::build(vec![("LB;".into(), 1), ("LC;".into(), 2)]).unwrap();
        let first = classes(&a, &b, 0, 1).unwrap();
        assert_eq!(first["total"], 2);
        assert_eq!(first["items"][0]["change"], "removed");
        assert_eq!(first["next_offset"], 1);
        let last = classes(&a, &b, 1, 1).unwrap();
        assert_eq!(last["items"][0]["change"], "added");
        assert!(last["next_offset"].is_null());
        assert!(classes(&a, &b, 0, 0).is_err());
    }
}

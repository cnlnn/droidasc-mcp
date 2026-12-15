use crate::writer::SourceOutput;
use std::ops::Range;

impl SourceOutput {
    /// Rewrite byte-aligned tokens. A complete deleted span may consume links;
    /// neither a partial link nor overlapping edits have a safe interpretation.
    pub fn edited(&self, mut edits: Vec<(Range<usize>, String)>) -> Option<Self> {
        edits.sort_by_key(|(r, _)| (r.start, r.end));
        let mut result = Self::default();
        result.projections.clone_from(&self.projections);
        let mut pos = 0;
        let mut deltas = Vec::new();
        for (r, text) in &edits {
            result.source.push_str(self.source.get(pos..r.start)?);
            self.source.get(r.clone())?;
            result.source.push_str(text);
            pos = r.end;
            deltas.push(result.source.len() as isize - pos as isize);
        }
        result.source.push_str(self.source.get(pos..)?);
        for link in &self.member_references {
            let i = edits.partition_point(|(r, _)| r.end <= link.start);
            let delta = if i == 0 { 0 } else { deltas[i - 1] };
            let mut moved = link.clone();
            moved.start = link.start.checked_add_signed(delta)?;
            moved.end = link.end.checked_add_signed(delta)?;
            if let Some((r, text)) = edits.get(i)
                && r.start < link.end
            {
                if r.start > link.start || r.end < link.end {
                    return None;
                }
                if text.is_empty() {
                    continue;
                }
                if r.start != link.start || r.end != link.end {
                    return None;
                }
                moved.end = moved.start + text.len();
            }
            result.source.get(moved.start..moved.end)?;
            result.member_references.push(moved);
        }
        Some(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::writer::{MemberKind, MemberReference};
    #[test]
    fn utf8_and_link_boundaries() {
        let input = SourceOutput {
            projections: ["exact_calls"].into_iter().collect(),
            source: "é.foo()".into(),
            member_references: vec![MemberReference {
                start: 3,
                end: 6,
                kind: MemberKind::Method,
                class: "Lp/T;".into(),
                name: "foo".into(),
                descriptor: "()V".into(),
                declaration: false,
                synthetic: false,
            }],
        };
        let out = input
            .edited(vec![(3..6, "č".into()), (0..0, "  ".into())])
            .unwrap();
        assert_eq!(input.projections, out.projections);
        let r = &out.member_references[0];
        assert_eq!(&out.source[r.start..r.end], "č");
        assert!(input.edited(vec![(4..5, String::new())]).is_none());
        assert!(input.edited(vec![(1..2, String::new())]).is_none());
        assert!(
            input
                .edited(vec![(0..3, String::new()), (2..4, String::new())])
                .is_none()
        );
        assert!(
            input
                .edited(vec![(0..8, String::new())])
                .unwrap()
                .member_references
                .is_empty()
        );
    }
}

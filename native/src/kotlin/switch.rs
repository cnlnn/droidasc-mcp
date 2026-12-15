//! Int when expressions with a leading packed/sparse switch and one
//! expression per arm. All offsets are in code units relative to PC 0.
use super::operand;
use anyhow::{Context, Result, bail, ensure};
use std::{collections::BTreeMap, fmt::Write};

fn signed(lo: u16, hi: u16) -> i32 {
    i32::from(lo) | (i32::from(hi) << 16)
}

pub(super) fn render<'a>(
    words: &[u16],
    regs: u16,
    param: &impl Fn(u16, &str) -> Result<&'a str>,
    ret: &str,
) -> Result<String> {
    let [op, lo, hi, ..] = words else {
        bail!("short Kotlin switch")
    };
    let subject = param(op >> 8, "I")?;
    let offset = usize::try_from(signed(*lo, *hi))?;
    ensure!(
        offset >= 4 && offset % 2 == 0,
        "unaligned Kotlin switch payload"
    );
    let (code, payload) = words
        .split_at_checked(offset)
        .context("switch payload out of bounds")?;
    let [kind, size, table @ ..] = payload else {
        bail!("short Kotlin switch payload")
    };
    let count = usize::from(*size);
    ensure!(count > 0, "empty Kotlin switch");
    let packed = match (op & 255, *kind) {
        (0x2b, 0x100) => true,
        (0x2c, 0x200) => false,
        _ => bail!("Kotlin switch payload kind mismatch"),
    };
    let key_units = if packed { 2 } else { 2 * count };
    ensure!(
        table.len() == key_units + 2 * count,
        "unexpected Kotlin switch payload length"
    );
    let (keys, targets) = table.split_at(key_units);
    // DEX permits one alignment nop after the final return.
    let code = code.strip_suffix(&[0]).unwrap_or(code);
    let join = code.len() - 1;
    ensure!(
        code[join] & 255 == 15 && code[join] >> 8 < regs,
        "invalid Kotlin switch return"
    );

    // Order by PC to delimit instruction ranges; output in key order instead.
    // PC 3 is the implicit default, also used for gaps in packed tables.
    let mut arms = BTreeMap::<usize, Vec<i32>>::new();
    arms.insert(3, Vec::new());
    let mut previous = None;
    for (i, pair) in targets.chunks_exact(2).enumerate() {
        let key = if packed {
            signed(keys[0], keys[1])
                .checked_add(i as i32)
                .context("packed switch key overflow")?
        } else {
            signed(keys[i * 2], keys[i * 2 + 1])
        };
        ensure!(
            previous.is_none_or(|old| old < key),
            "unordered Kotlin switch keys"
        );
        previous = Some(key);
        let target = usize::try_from(signed(pair[0], pair[1]))?;
        ensure!(
            (3..=join).contains(&target),
            "Kotlin switch arm out of bounds"
        );
        arms.entry(target).or_default().push(key);
    }
    ensure!(arms.len() > 1, "no distinct Kotlin switch cases");
    let mut ordered = BTreeMap::new();
    let mut default = None;
    let mut arms = arms.into_iter().peekable();
    while let Some((pc, labels)) = arms.next() {
        let end = arms.peek().map_or(code.len(), |(next, _)| *next);
        let (&exit, body) = code[pc..end]
            .split_last()
            .context("empty Kotlin switch arm")?;
        let dest = match exit & 255 {
            15 if exit >> 8 < regs => exit >> 8,
            0x28 if end <= join
                && usize::try_from((exit as i16) >> 8).ok() == Some(join - (end - 1)) =>
            {
                code[join] >> 8
            }
            _ => bail!("Kotlin switch arm must return or jump to the final return"),
        };
        let value = operand(body, dest, param, ret)?;
        if pc == 3 {
            default = Some(value);
        } else {
            ordered.insert(labels[0], (labels, value));
        }
    }
    let mut result = format!("when ({subject}) {{\n");
    for (labels, value) in ordered.into_values() {
        let keys = labels
            .into_iter()
            .map(|n| {
                if n == i32::MIN {
                    "(-2147483647 - 1)".into()
                } else {
                    n.to_string()
                }
            })
            .collect::<Vec<_>>()
            .join(", ");
        writeln!(result, "        {keys} -> {value}")?;
    }
    write!(
        result,
        "        else -> {}\n    }}",
        default.context("missing Kotlin switch default")?
    )?;
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::super::expression;
    #[test]
    fn sparse_offsets_are_not_in_key_order() {
        let code = [
            0x022c, 12, 0, 0x0012, 0x0628, 0x1012, 0x0428, 0x2012, 0x0228, 0x3012, 15, 0, 0x200, 3,
            5, 0, 20, 0, 99, 0, 9, 0, 5, 0, 7, 0,
        ];
        let run = |w: &[u16]| expression(w, 3, &[("x", 'I')], "I");
        assert_eq!(
            run(&code).unwrap(),
            "when (x) {\n        5 -> 3\n        20 -> 1\n        99 -> 2\n        else -> 0\n    }"
        );
        for (at, value) in [
            (1, 11),
            (1, 14),
            (12, 0x100),
            (13, 4),
            (16, 5),
            (20, 8),
            (20, 2),
            (20, 12),
            (6, 0x0328),
            (9, 0x3112),
            (11, 15),
        ] {
            let mut bad = code;
            bad[at] = value;
            assert!(run(&bad).is_err(), "accepted {bad:?}");
        }
        let mut packed = code[..12].to_vec();
        packed[0] = 0x022b;
        packed.extend([0x100, 4, 0xffff, 0xffff, 9, 0, 5, 0, 7, 0, 7, 0]);
        assert!(run(&packed).unwrap().contains("1, 2 -> 2"));
        packed[15] = 0x7fff;
        assert!(run(&packed).is_err());
    }
}

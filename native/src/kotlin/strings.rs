//! A nullable String join is only an Elvis expression if the non-null arm
//! returns the tested parameter and the other arm defines the same result.
use anyhow::{Context, Result, bail, ensure};
use radguard::{dex::DexFile, writer::escape_java_string};

pub(super) fn render(
    dex: &DexFile<'_>,
    words: &[u16],
    regs: u16,
    params: &[(&str, char)],
    nullable: bool,
) -> Result<String> {
    let (&ret, code) = words.split_last().context("missing object return")?;
    let dest = ret >> 8;
    ensure!(ret & 255 == 0x11 && dest < regs, "expected return-object");
    let parameter = |id: u16| -> Result<&str> {
        let base = usize::from(regs)
            .checked_sub(params.len())
            .context("bad parameter count")?;
        let &(name, '?') = params
            .get(
                usize::from(id)
                    .checked_sub(base)
                    .context("not a parameter")?,
            )
            .context("unknown string parameter")?
        else {
            bail!("expected nullable String")
        };
        Ok(name)
    };
    let value = |arm: &[u16]| -> Result<String> {
        let string = |index: u32| -> Result<String> {
            Ok(escape_java_string(dex.string(index)?).replace('$', "\\$"))
        };
        match arm {
            [] if nullable => Ok(parameter(dest)?.into()),
            [op] if nullable && op & 255 == 7 && (op >> 8) & 15 == dest => {
                Ok(parameter(op >> 12)?.into())
            }
            [op] if nullable && op & 255 == 0x12 && op >> 8 == dest && dest < 16 => {
                Ok("null".into())
            }
            [op, idx] if op & 255 == 0x1a && op >> 8 == dest => string((*idx).into()),
            [op, lo, hi] if op & 255 == 0x1b && op >> 8 == dest => {
                string(u32::from(*lo) | (u32::from(*hi) << 16))
            }
            _ => bail!("unsupported String definition"),
        }
    };
    let [test, delta, ..] = code else {
        return value(code);
    };
    if test & 255 != 0x39 {
        return value(code);
    }
    let tested = test >> 8;
    let target = usize::try_from(*delta as i16)?;
    ensure!(
        target > 2 && target <= code.len(),
        "invalid nullable branch"
    );
    let (fallback, non_null) = code.split_at(target);
    if non_null.is_empty() {
        ensure!(dest == tested, "nullable join changes register");
        return Ok(format!(
            "{} ?: {}",
            parameter(tested)?,
            value(&fallback[2..])?
        ));
    }
    let [copy] = non_null else {
        bail!("non-null branch is not a copy")
    };
    ensure!(
        copy & 255 == 7 && copy >> 12 == tested && (copy >> 8) & 15 == dest,
        "non-null branch changes value"
    );
    let (&jump, arm) = fallback[2..].split_last().context("empty null arm")?;
    ensure!(jump == 0x0228, "null arm does not join at return");
    Ok(format!("{} ?: {}", parameter(tested)?, value(arm)?))
}

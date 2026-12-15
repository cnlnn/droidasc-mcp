//! Symbolic bytecode references. Do not infer dispatch targets from the host JVM.
use super::{Constant, Pool, Reader};
use anyhow::{Context, Result, bail, ensure};

#[derive(Debug)]
pub(crate) struct Edge {
    pub(crate) caller: String,
    pub(crate) owner: String,
    pub(crate) member: String,
    pub(crate) kind: &'static str,
    pub(crate) offset: usize,
}

#[derive(Default, Debug)]
pub(crate) struct Relations {
    pub(crate) name: String,
    pub(crate) parents: Vec<String>,
    pub(crate) methods: Vec<String>,
    pub(crate) fields: Vec<String>,
    pub(crate) edges: Vec<Edge>,
    pub(crate) dynamic: usize,
    pub(crate) lambdas: Vec<Edge>,
    pending: Vec<(u16, String, usize)>,
    pub(crate) virtual_bodies: Vec<usize>,
}

impl Pool<'_> {
    fn pair(&self, index: u16) -> Result<(u8, u16, u16)> {
        match self.0.get(usize::from(index)) {
            Some(Constant::Pair(tag, a, b)) => Ok((*tag, *a, *b)),
            _ => bail!("invalid constant pair {index}"),
        }
    }

    fn member(&self, name: u16, desc: u16, method: bool) -> Result<String> {
        let mut symbol = self.text(name)?;
        let descriptor = self.text(desc)?;
        ensure!(
            !symbol.is_empty() && !descriptor.is_empty() && descriptor.starts_with('(') == method,
            "invalid JVM member descriptor"
        );
        if !method {
            symbol.push(':');
        }
        symbol.push_str(&descriptor);
        Ok(symbol)
    }

    fn attribute<'a>(&self, r: &mut Reader<'a>) -> Result<(&[u8], &'a [u8])> {
        let Some(Constant::Text(name)) = self.0.get(usize::from(r.word()?)) else {
            bail!("invalid attribute name")
        };
        let size = r.dword()? as usize;
        Ok((name, r.take(size)?))
    }

    fn method_handle(&self, index: u16) -> Result<(u16, String, String)> {
        let (15, kind, reference) = self.pair(index)? else {
            bail!("expected method handle")
        };
        let (10 | 11, owner, nt) = self.pair(reference)? else {
            bail!("expected method reference")
        };
        let (12, name, descriptor) = self.pair(nt)? else {
            bail!("expected method signature")
        };
        Ok((
            kind,
            self.class(owner)?,
            self.member(name, descriptor, true)?,
        ))
    }
}

// Operands may themselves contain opcode values. Consume exactly one instruction
// at a time; switch padding is relative to the start of this Code array.
fn operands(op: u8, pc: usize, r: &mut Reader) -> Result<()> {
    let n = match op {
        0x10 | 0x12 | 0x15..=0x19 | 0x36..=0x3a | 0xa9 | 0xbc => 1,
        0x11 | 0x13 | 0x14 | 0x84 | 0x99..=0xa8 | 0xbb | 0xbd | 0xc0 | 0xc1 | 0xc6 | 0xc7 => 2,
        0xc5 => 3,
        0xc8 | 0xc9 => 4,
        0xc4 => match r.take(1)?[0] {
            0x15..=0x19 | 0x36..=0x3a | 0xa9 => 2,
            0x84 => 4,
            _ => bail!("invalid wide opcode"),
        },
        0xaa | 0xab => {
            ensure!(
                r.take(3 - pc % 4)?.iter().all(|&b| b == 0),
                "invalid switch padding"
            );
            r.dword()?; // default
            let first = r.dword()? as i32;
            if op == 0xaa {
                let high = r.dword()? as i32;
                ensure!(high >= first, "invalid tableswitch bounds");
                (i64::from(high) - i64::from(first) + 1) * 4
            } else {
                ensure!(first >= 0, "invalid lookupswitch count");
                i64::from(first) * 8
            }
        }
        0xca..=0xff => bail!("reserved JVM opcode {op}"),
        _ => 0,
    };
    r.take(usize::try_from(n)?)?;
    Ok(())
}

// The same long symbolic name can occur at thousands of short call sites.
// Charge expanded records, not just the input class's constant pool bytes.
fn charge(remaining: &mut usize, size: usize) -> Result<()> {
    *remaining = remaining
        .checked_sub(size)
        .context("JVM relation budget exceeded")?;
    Ok(())
}

impl Relations {
    // The factory invocation creates an object, not a direct call to its body.
    // Keep the implementation handle separate from exact instruction edges.
    fn bootstrap(&mut self, pool: &Pool, data: &[u8], remaining: &mut usize) -> Result<()> {
        let mut r = Reader(data);
        let mut handles = Vec::new();
        for _ in 0..r.word()? {
            let reference = r.word()?;
            let count = usize::from(r.word()?);
            let mut args = Reader(r.take(count * 2)?);
            let handle = if count >= 3
                && let Ok((6, owner, method)) = pool.method_handle(reference)
                && owner == "java/lang/invoke/LambdaMetafactory"
                && (method.starts_with("metafactory(") || method.starts_with("altMetafactory("))
            {
                args.word()?;
                Some(args.word()?)
            } else {
                None
            };
            handles.push(handle);
        }
        ensure!(r.0.is_empty(), "trailing BootstrapMethods data");
        for (bootstrap, caller, offset) in std::mem::take(&mut self.pending) {
            let handle = handles
                .get(usize::from(bootstrap))
                .context("invalid bootstrap method index")?;
            if let Some(index) = handle {
                let (kind, owner, member) = pool.method_handle(*index)?;
                let kind = match kind {
                    5 => "invokevirtual",
                    6 => "invokestatic",
                    7 => "invokespecial",
                    8 => "newinvokespecial",
                    9 => "invokeinterface",
                    _ => bail!("invalid lambda implementation handle"),
                };
                charge(remaining, size_of::<Edge>() + owner.len() + member.len())?;
                self.lambdas.push(Edge {
                    caller,
                    owner,
                    member,
                    offset,
                    kind,
                });
                self.dynamic -= 1;
            }
        }
        Ok(())
    }

    fn instructions(
        &mut self,
        pool: &Pool,
        caller: &str,
        code: &[u8],
        remaining: &mut usize,
    ) -> Result<()> {
        const KINDS: [&str; 8] = [
            "getstatic",
            "putstatic",
            "getfield",
            "putfield",
            "invokevirtual",
            "invokespecial",
            "invokestatic",
            "invokeinterface",
        ];
        let mut r = Reader(code);
        while !r.0.is_empty() {
            let offset = code.len() - r.0.len();
            let op = r.take(1)?[0];
            if !(0xb2..=0xba).contains(&op) {
                operands(op, offset, &mut r)?;
                continue;
            }
            let (tag, owner, target) = pool.pair(r.word()?)?;
            let (12, name, descriptor) = pool.pair(target)? else {
                bail!("expected CONSTANT_NameAndType")
            };
            if op == 0xba {
                ensure!(tag == 18 && r.word()? == 0, "invalid invokedynamic");
                charge(remaining, size_of::<(u16, String, usize)>() + caller.len())?;
                self.pending.push((owner, caller.to_owned(), offset));
                self.dynamic += 1;
                continue;
            }
            let valid = match op {
                0xb2..=0xb5 => tag == 9,
                0xb6 => tag == 10,
                0xb7 | 0xb8 => matches!(tag, 10 | 11),
                0xb9 => {
                    let tail = r.take(2)?;
                    tag == 11 && tail[0] != 0 && tail[1] == 0
                }
                _ => false,
            };
            ensure!(valid, "invalid JVM reference at offset {offset}");
            let owner = pool.class(owner)?;
            let member = pool.member(name, descriptor, op >= 0xb6)?;
            charge(
                remaining,
                size_of::<Edge>() + caller.len() + owner.len() + member.len(),
            )?;
            self.edges.push(Edge {
                caller: caller.to_owned(),
                owner,
                member,
                kind: KINDS[usize::from(op - 0xb2)],
                offset,
            });
        }
        Ok(())
    }

    fn code(
        &mut self,
        pool: &Pool,
        caller: &str,
        data: &[u8],
        remaining: &mut usize,
    ) -> Result<()> {
        let mut r = Reader(data);
        r.take(4)?; // max_stack, max_locals
        let length = r.dword()? as usize;
        ensure!((1..65536).contains(&length), "invalid JVM code length");
        self.instructions(pool, caller, r.take(length)?, remaining)?;
        let handlers = usize::from(r.word()?);
        r.take(handlers * 8)?;
        for _ in 0..r.word()? {
            pool.attribute(&mut r)?;
        }
        ensure!(r.0.is_empty(), "trailing Code bytes");
        Ok(())
    }
}

pub(crate) fn parse(bytes: &[u8]) -> Result<Relations> {
    let mut remaining =
        std::env::var("DROIDASC_MCP_MAX_OUTPUT_BYTES").map_or(Ok(64usize << 20), |s| s.parse())?;
    let mut r = Reader(bytes);
    ensure!(r.dword()? == 0xcafebabe, "not a JVM class");
    r.take(4)?;
    let pool = Pool::read(&mut r)?;
    let flags = r.word()?;
    let mut out = Relations {
        name: pool.class(r.word()?)?,
        ..Default::default()
    };
    let superclass = r.word()?;
    if superclass != 0 && flags & 0x200 == 0 {
        out.parents.push(pool.class(superclass)?);
    }
    for _ in 0..r.word()? {
        let parent = pool.class(r.word()?)?;
        charge(&mut remaining, size_of::<String>() + parent.len())?;
        out.parents.push(parent);
    }
    for method in [false, true] {
        for _ in 0..r.word()? {
            let flags = r.word()?;
            let symbol = pool.member(r.word()?, r.word()?, method)?;
            charge(&mut remaining, size_of::<String>() + symbol.len())?;
            let mut has_code = false;
            for _ in 0..r.word()? {
                let (code, data) = pool.attribute(&mut r)?;
                if code == b"Code" && method {
                    ensure!(!has_code, "duplicate Code attribute");
                    out.code(&pool, &symbol, data, &mut remaining)?;
                    has_code = true;
                }
            }
            if method {
                ensure!(
                    has_code == (flags & 0x0500 == 0),
                    "invalid abstract/native method body"
                );
                if has_code && flags & (0x0002 | 0x0008) == 0 && !symbol.starts_with('<') {
                    out.virtual_bodies.push(out.methods.len());
                }
                out.methods.push(symbol);
            } else {
                out.fields.push(symbol);
            }
        }
    }
    let mut bootstrap_seen = false;
    for _ in 0..r.word()? {
        let (name, data) = pool.attribute(&mut r)?;
        if name == b"BootstrapMethods" {
            ensure!(!bootstrap_seen, "duplicate BootstrapMethods");
            bootstrap_seen = true;
            out.bootstrap(&pool, data, &mut remaining)?;
        }
    }
    ensure!(out.pending.is_empty(), "missing BootstrapMethods");
    ensure!(r.0.is_empty(), "trailing class bytes");
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn decode(code: &[u8], mut budget: usize) -> Result<Relations> {
        let pool = Pool(vec![
            Constant::Other,
            Constant::Text(b"p/Target"),
            Constant::Class(1),
            Constant::Text(b"run"),
            Constant::Text(b"(I)V"),
            Constant::Pair(12, 3, 4),
            Constant::Pair(10, 2, 5),
            Constant::Pair(11, 2, 5),
            Constant::Text(b"count"),
            Constant::Text(b"I"),
            Constant::Pair(12, 8, 9),
            Constant::Pair(9, 2, 10),
            Constant::Pair(18, 0, 5),
        ]);
        let mut out = Relations::default();
        out.instructions(&pool, "main()V", code, &mut budget)?;
        Ok(out)
    }

    #[test]
    fn declarations_and_code_boundaries() -> Result<()> {
        let class = b"\xca\xfe\xba\xbe\x00\x00\x00\x34\x00\x0a\
            \x01\x00\x03p/A\x07\x00\x01\x01\x00\x10java/lang/Object\x07\x00\x03\
            \x01\x00\x06<init>\x01\x00\x03()V\x01\x00\x04Code\
            \x0c\x00\x05\x00\x06\x0a\x00\x04\x00\x08\
            \x00\x21\x00\x02\x00\x04\x00\x00\x00\x00\x00\x01\
            \x00\x01\x00\x05\x00\x06\x00\x01\x00\x07\x00\x00\x00\x11\
            \x00\x01\x00\x01\x00\x00\x00\x05\x2a\xb7\x00\x09\xb1\
            \x00\x00\x00\x00\x00\x00";
        let out = parse(class)?;
        assert_eq!(out.name, "p/A");
        assert_eq!(out.parents, ["java/lang/Object"]);
        assert_eq!(out.methods, ["<init>()V"]);
        assert_eq!(out.edges[0].offset, 1);
        assert_eq!(out.edges[0].kind, "invokespecial");
        for i in 0..class.len() {
            assert!(parse(&class[..i]).is_err());
        }
        Ok(())
    }

    #[test]
    fn operands_and_switch_offsets_are_not_calls() -> Result<()> {
        let mut code = vec![0xaa, 0, 0, 0];
        for word in [0, -1, 0, 0xb60006, 0xb90007_i32] {
            code.extend(word.to_be_bytes());
        }
        code.extend([0x99, 0xb2, 0xb3, 0xab]);
        for word in [0, 1, 0xb80006, 0xb5000b_i32] {
            code.extend(word.to_be_bytes());
        }
        code.extend([0xc4, 0x84, 0xb6, 0, 6, 0, 0xc4, 0x15, 0xb2, 0xb5]);
        let offset = code.len();
        code.extend([0xb9, 0, 7, 2, 0, 0xba, 0, 12, 0, 0, 0xb5, 0, 11]);
        let out = decode(&code, usize::MAX)?;
        assert_eq!(out.dynamic, 1);
        assert_eq!(out.edges.len(), 2);
        assert_eq!(out.edges[0].offset, offset);
        assert_eq!(out.edges[0].caller, "main()V");
        assert_eq!(out.edges[0].member, "run(I)V");
        assert_eq!(out.edges[0].kind, "invokeinterface");
        assert_eq!(out.edges[1].owner, "p/Target");
        assert_eq!(out.edges[1].member, "count:I");
        assert_eq!(out.edges[1].kind, "putfield");
        Ok(())
    }

    #[test]
    fn invalid_references_and_truncated_operands_fail_closed() {
        for code in [
            &[0xb2, 0, 6][..],
            &[0xb9, 0, 7, 0, 0],
            &[0xba, 0, 12, 0, 1],
            &[0xb6, 0],
            &[0xc4, 0x12],
            &[0xc8, 0, 0],
            &[0xaa, 0],
            &[0xca],
            &[0xab, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xff, 0xff, 0xff],
        ] {
            assert!(decode(code, usize::MAX).is_err());
        }
        assert!(decode(&[0xb6, 0, 6], 0).is_err());
    }
}

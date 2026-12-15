use anyhow::{Context, Result, ensure};
use sha1::{Digest, Sha1};
use std::io::Read;

const HEADER: usize = 120;
const MAGIC: &[u8; 8] = b"dex\n041\0";

fn word(h: &[u8], i: usize) -> usize {
    u32::from_le_bytes(h[i..i + 4].try_into().unwrap()) as usize
}

// Read ordinary DEX entries only through the version prefix. Shared pools in
// 041 use physical offsets, so validate their bounds against the whole file.
pub fn headers(mut input: impl Read, size: u64) -> Result<Vec<usize>> {
    if size < 8 {
        return Ok(vec![]);
    }
    let mut magic = [0; 8];
    input.read_exact(&mut magic)?;
    if &magic != MAGIC {
        return Ok(vec![]);
    }
    ensure!(
        u32::try_from(size).is_ok(),
        "DEX 041 exceeds physical address range"
    );
    let mut data = Vec::from(magic);
    input.take(size - 7).read_to_end(&mut data)?;
    ensure!(data.len() as u64 == size, "invalid DEX 041 input length");
    let mut offsets = vec![];
    let mut cursor = 0;
    while cursor < data.len() {
        let logical = &data[cursor..];
        let h = logical.get(..HEADER).context("incomplete DEX 041 header")?;
        let length = word(h, 32);
        ensure!(
            &h[..8] == MAGIC
                && length >= HEADER
                && length % 4 == 0
                && word(h, 36) == HEADER
                && word(h, 40) == 0x12345678
                && word(h, 112) == data.len()
                && word(h, 116) == cursor,
            "inconsistent DEX 041 header"
        );
        let body = logical
            .get(..length)
            .context("truncated DEX 041 logical file")?;
        for (start, width) in [(56, 4), (64, 4), (72, 12), (80, 8), (88, 8), (96, 32)] {
            let count = word(h, start);
            let offset = word(h, start + 4);
            ensure!(
                (count == 0 && offset == 0)
                    || (count != 0
                        && offset >= HEADER
                        && offset % 4 == 0
                        && count <= data.len().saturating_sub(offset) / width),
                "invalid DEX 041 ID table"
            );
        }
        ensure!(
            Sha1::digest(&body[32..])[..] == h[12..32]
                && simd_adler32::adler32(&&body[12..]) as usize == word(h, 8),
            "DEX 041 checksum or signature mismatch"
        );
        offsets.push(cursor);
        cursor += length;
    }
    Ok(offsets)
}

pub fn select(data: &mut [u8], offset: usize) -> Result<()> {
    ensure!(
        data.get(offset..)
            .is_some_and(|tail| tail.len() >= HEADER && tail.starts_with(MAGIC)),
        "invalid DEX 041 logical selector"
    );
    // This is a private parser view, never written to the snapshot. No
    // absolute address in a valid ID or data pool changes.
    data.copy_within(offset..offset + HEADER, 0);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn two_headers() -> Vec<u8> {
        let mut data = vec![0; 2 * HEADER];
        for (index, h) in data.chunks_mut(HEADER).enumerate() {
            h[..8].copy_from_slice(MAGIC);
            for (at, value) in [
                (32, HEADER),
                (36, HEADER),
                (40, 0x12345678),
                (112, 2 * HEADER),
                (116, index * HEADER),
            ] {
                h[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
            }
            let signature = Sha1::digest(&h[32..]);
            h[12..32].copy_from_slice(&signature);
            let checksum = simd_adler32::adler32(&&h[12..]);
            h[8..12].copy_from_slice(&checksum.to_le_bytes());
        }
        data
    }

    #[test]
    fn validates_all_logical_headers_and_preserves_offsets() {
        let mut data = two_headers();
        assert_eq!(
            headers(data.as_slice(), data.len() as u64).unwrap(),
            [0, HEADER]
        );
        select(&mut data, HEADER).unwrap();
        assert_eq!(word(&data, 116), HEADER);
        assert_eq!(&data[..HEADER], &data[HEADER..]);
        assert!(radguard::DexFile::parse(&data).is_ok());
    }

    #[test]
    fn rejects_corrupt_secondary_header() {
        for field in [0, 8, 12, 32, 36, 40, 56, 112, 116] {
            let mut data = two_headers();
            data[HEADER + field] ^= 1;
            assert!(headers(data.as_slice(), data.len() as u64).is_err());
        }
    }
}

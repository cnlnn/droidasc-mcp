//! Account private snapshot and decompressed member files in one worker budget.
use anyhow::{Context, Result, ensure};
use std::sync::Mutex;

static USED: Mutex<u64> = Mutex::new(0);

#[derive(Default)]
pub struct Reservation(u64);

pub fn used() -> u64 {
    *USED.lock().unwrap()
}
pub fn reserve(bytes: u64) -> Result<Reservation> {
    let capacity = std::env::var("DROIDASC_MCP_MAX_DEX_SESSION_BYTES")
        .map_or(Ok(4_u64 << 30), |v| v.parse())
        .context("invalid session storage budget")?;
    let mut used = USED.lock().unwrap();
    *used = used
        .checked_add(bytes)
        .filter(|&v| v <= capacity)
        .context("session_capacity: private storage budget exceeded")?;
    Ok(Reservation(bytes))
}

impl Reservation {
    pub fn grow(&mut self, bytes: u64) -> Result<()> {
        let mut extra = reserve(bytes)?;
        self.0 += std::mem::take(&mut extra.0);
        Ok(())
    }

    pub fn check(&self, size: u64) -> Result<()> {
        ensure!(self.0 == size, "input size changed");
        Ok(())
    }
}
impl Drop for Reservation {
    fn drop(&mut self) {
        *USED.lock().unwrap() -= self.0;
    }
}

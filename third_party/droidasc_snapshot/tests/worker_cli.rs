use std::process::{self, Command};

const WORKER: &str = env!("CARGO_BIN_EXE_native-snapshot-probe");

#[test]
fn rejects_invocation_without_worker_arguments() {
    let result = Command::new(WORKER).output().unwrap();
    assert_eq!(result.status.code(), Some(2));
    assert!(result.stdout.is_empty());
}

#[test]
fn invalid_request_runs_original_worker() {
    let result = Command::new(WORKER)
        .arg(process::id().to_string())
        .args(["true", "-m", "droidasc_mcp.analysis_session", "/dev/null"])
        .env("DROIDASC_PROBE_REPORT", "1")
        .env_remove("DROIDASC_MCP_WORKER_MEMORY_BYTES")
        .output()
        .unwrap();
    assert!(result.status.success());
    assert!(result.stdout.is_empty());
    assert_eq!(
        result.stderr,
        b"DROIDASC_NATIVE_SNAPSHOT:fallback:request\n"
    );
}

//! Optional JVM decompilers. Input is one class, never the classpath.
use crate::{artifact::Artifact, storage};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    env, fs,
    path::PathBuf,
    process::{Command, Stdio},
    time::{Duration, Instant},
};
use tokio::io::AsyncReadExt;

fn timeout() -> Result<Duration> {
    let request = env::var("DROIDASC_MCP_TIMEOUT_SECONDS").map_or(Ok(120), |s| s.parse())?;
    let java = env::var("DROIDASC_MCP_JAVA_TIMEOUT_SECONDS")
        .map_or(Ok(request), |s| s.parse())
        .context("invalid DROIDASC_MCP_JAVA_TIMEOUT_SECONDS")?;
    Ok(Duration::from_secs(request.min(java)))
}

// The MCP worker runs its synchronous handlers on a current-thread executor.
// Drive the Java pipes independently, without detaching Java from the worker's
// process group / Windows job (which still owns cancellation of the tree).
fn run_java(command: Command, backend: &'static str, max: u64) -> Result<Vec<u8>> {
    let budget = timeout()?;
    let start = Instant::now();
    std::thread::Builder::new()
        .name("jvm-render".into())
        .spawn(move || {
            let runtime = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()?;
            runtime.block_on(async move {
                let mut child = tokio::process::Command::from(command)
                    .stdin(Stdio::null())
                    .stderr(Stdio::null())
                    .stdout(Stdio::piped())
                    .kill_on_drop(true)
                    .spawn()
                    .context("backend_unavailable: cannot launch configured Java")?;
                let mut stdout = child.stdout.take().context("missing Java stdout")?;
                let collect = async {
                    let mut output = Vec::new();
                    (&mut stdout)
                        .take(max.saturating_add(1))
                        .read_to_end(&mut output)
                        .await?;
                    ensure!(
                        output.len() as u64 <= max,
                        "{backend} output exceeds configured budget"
                    );
                    let status = child.wait().await?;
                    ensure!(status.success(), "{backend} process failed: {status}");
                    Ok(output)
                };
                let result = tokio::time::timeout(budget.saturating_sub(start.elapsed()), collect)
                    .await
                    .unwrap_or_else(|_| {
                        Err(anyhow::anyhow!(
                            "{backend} deadline exceeded after {}s",
                            budget.as_secs()
                        ))
                    });
                if result.is_err() && child.id().is_some() {
                    // Reap before releasing the temporary workspace, even if stdout
                    // closed early or the backend exceeded the byte budget.
                    let _ = child.start_kill();
                    child.wait().await.context("cannot reap Java process")?;
                }
                result
            })
        })?
        .join()
        .map_err(|_| anyhow::anyhow!("JVM render thread failed"))?
}

fn java_path(path: PathBuf) -> Result<PathBuf> {
    let canonical = path.canonicalize()?;
    // HotSpot cannot reliably locate its modules or load a JAR via a verbatim path.
    #[cfg(windows)]
    {
        use std::path::{Component, Prefix};
        let mut parts = canonical.components();
        if let Some(Component::Prefix(prefix)) = parts.next() {
            let mut plain = match prefix.kind() {
                Prefix::VerbatimDisk(drive) => PathBuf::from(format!("{}:\\", drive as char)),
                Prefix::VerbatimUNC(host, share) => {
                    let mut unc = std::ffi::OsString::from(r"\\");
                    unc.push(host);
                    unc.push(r"\");
                    unc.push(share);
                    PathBuf::from(unc)
                }
                _ => return Ok(canonical),
            };
            ensure!(parts.next() == Some(Component::RootDir), "invalid JVM path");
            plain.push(parts.as_path());
            ensure!(plain.canonicalize()? == canonical, "ambiguous JVM path");
            return Ok(plain);
        }
    }
    Ok(canonical)
}

fn render(bytes: &[u8], max: u64) -> Result<(&'static str, String)> {
    let (backend, jar) = match (
        env::var_os("DROIDASC_MCP_VINEFLOWER_JAR"),
        env::var_os("DROIDASC_MCP_CFR_JAR"),
    ) {
        (Some(path), _) => ("vineflower", path),
        (None, Some(path)) => ("cfr", path),
        _ => anyhow::bail!(
            "backend_unavailable: configure DROIDASC_MCP_VINEFLOWER_JAR or DROIDASC_MCP_CFR_JAR"
        ),
    };
    let jar = java_path(jar.into()).context("backend_unavailable: JVM backend JAR not found")?;
    ensure!(jar.is_file(), "backend_unavailable: expected a JAR file");
    let java = env::var_os("DROIDASC_MCP_JAVA").unwrap_or_else(|| "java".into());
    let java = PathBuf::from(java);
    let java = if java.components().count() > 1 {
        java_path(java)?
    } else {
        java
    };
    let _reservation = storage::reserve(bytes.len() as u64)?;
    let workspace = tempfile::tempdir()?;
    fs::write(workspace.path().join("selected.class"), bytes)?;
    let mut command = Command::new(java);
    command.current_dir(workspace.path()).env_clear();
    for var in ["PATH", "SystemRoot"] {
        if let Some(value) = env::var_os(var) {
            command.env(var, value);
        }
    }
    // One input path and no destination select the console saver. Never allow
    // class names from an archive to become output paths or command arguments.
    if backend == "vineflower" {
        command.arg("-XX:-CreateCoredumpOnCrash");
    }
    command
        .args([
            "-Xmx256m",
            "-XX:+UseSerialGC",
            "-XX:CompressedClassSpaceSize=64m",
            "-XX:ReservedCodeCacheSize=64m",
            "-XX:ActiveProcessorCount=2",
            "-XX:-UsePerfData",
            "-Djava.io.tmpdir=.",
            "-Duser.home=.",
            "-Dfile.encoding=UTF-8",
            "-Dstdout.encoding=UTF-8",
            "-Dsun.stdout.encoding=UTF-8",
            "-jar",
        ])
        .arg(jar);
    if backend == "cfr" {
        command.args([
            "selected.class",
            "--silent",
            "true",
            "--innerclasses",
            "false",
        ]);
    } else {
        command.args([
            "--thread-count=1",
            "--include-runtime=0",
            "--log-level=error",
            "selected.class",
        ]);
    }
    let output = run_java(command, backend, max)?;
    let mut response = String::from_utf8(output)?;
    if backend == "cfr" {
        let (_, source) = response.split_once("*/").context("missing CFR source")?;
        ensure!(
            response.starts_with("/*") && !source.trim().is_empty(),
            "invalid CFR source"
        );
        return Ok((backend, source.trim_start().to_owned()));
    }
    let (header, _) = response
        .split_once('\n')
        .context("missing Vineflower source")?;
    ensure!(
        header.starts_with("==== ") && header.trim_end().ends_with(".java ===="),
        "Vineflower emitted diagnostics instead of a source file"
    );
    response.drain(..=header.len());
    ensure!(
        !response.trim().is_empty() && !response.lines().any(|line| line.starts_with("ERROR:")),
        "Vineflower failed to render the selected class"
    );
    Ok((backend, response))
}

pub struct Rendered {
    header: Value,
    pub(crate) source: String,
    total: usize,
    cursor: (usize, usize),
}

impl Artifact {
    fn render_jvm_class(&mut self, path: &str) -> Result<Rendered> {
        let max =
            env::var("DROIDASC_MCP_MAX_OUTPUT_BYTES").map_or(Ok(64u64 << 20), |s| s.parse())?;
        let (mut out, bytes) = self.jvm_class(path)?;
        let (backend, source) = render(&bytes, max)?;
        let total = source.chars().count();
        let metadata = out.as_object_mut().context("invalid class metadata")?;
        for key in ["fields", "methods", "interfaces"] {
            metadata.remove(key);
        }
        out["backend"] = json!(backend);
        out["source_scope"] = json!("single_physical_jvm_class");
        out["source_format"] = json!("java");
        out["page_unit"] = json!("unicode_code_points");
        out["source_sha256"] = json!(format!("{:x}", Sha256::digest(source.as_bytes())));
        out["total"] = json!(total);
        Ok(Rendered {
            header: out,
            source,
            total,
            cursor: (0, 0),
        })
    }

    pub fn jvm_source(&mut self, path: &str, offset: usize, limit: usize) -> Result<Value> {
        ensure!(limit > 0, "source limit must be positive");
        let hit = self
            .jvm_rendered
            .as_ref()
            .is_some_and(|r| r.header["path"] == path);
        if !hit {
            self.jvm_rendered = None;
            self.jvm_rendered = Some(self.render_jvm_class(path)?);
        }
        let cached = self.jvm_rendered.as_mut().context("no JVM source")?;
        let total = cached.total;
        ensure!(offset <= total, "offset beyond end");
        let byte = if cached.cursor.0 == offset {
            cached.cursor.1
        } else {
            cached
                .source
                .char_indices()
                .nth(offset)
                .map_or(cached.source.len(), |(i, _)| i)
        };
        let page: String = cached.source[byte..].chars().take(limit).collect();
        let end = offset + page.chars().count();
        cached.cursor = (end, byte + page.len());
        let mut out = cached.header.clone();
        out["source"] = Value::String(page);
        out["source_reused"] = json!(hit);
        out["offset"] = json!(offset);
        out["next_offset"] = json!((end < total).then_some(end));
        out["has_more"] = json!(end < total);
        Ok(out)
    }
}

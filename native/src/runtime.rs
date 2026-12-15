use crate::Server;
use anyhow::{Context, Result};
use rmcp::{
    ErrorData, RoleClient, RoleServer, ServerHandler, ServiceExt,
    model::{
        CallToolRequestParams, CallToolResponse, ListToolsResult, PaginatedRequestParams,
        ServerConfig, Tool,
    },
    service::{RequestContext, RunningService},
    transport::streamable_http_server::{
        StreamableHttpServerConfig, StreamableHttpService, session::local::LocalSessionManager,
    },
};
use std::{process::Stdio, time::Duration};
use tokio::{
    process::{Child, Command},
    sync::Mutex,
};

struct Worker {
    #[cfg(windows)]
    _job: std::os::windows::io::OwnedHandle,
    child: Child,
    client: RunningService<RoleClient, ()>,
}

impl Worker {
    async fn start() -> Result<Self> {
        let mut command = Command::new(std::env::current_exe()?);
        #[cfg(unix)]
        command.process_group(0);
        let mut child = command
            .arg("--worker")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .kill_on_drop(true)
            .spawn()?;
        #[cfg(windows)]
        let job = attach_job(&child)?;
        let client = ().serve((child.stdout.take().unwrap(), child.stdin.take().unwrap())).await?;
        Ok(Self {
            child,
            client,
            #[cfg(windows)]
            _job: job,
        })
    }
}

// Never reuse a restarted process's handles in an existing client session.
enum State {
    New,
    Live(Worker),
    Lost,
}
struct Gateway {
    catalog: Server,
    state: Mutex<State>,
    timeout: Duration,
}
impl Gateway {
    fn new(timeout: Duration) -> Self {
        Self {
            catalog: Server::new(),
            state: Mutex::new(State::New),
            timeout,
        }
    }
    async fn dispatch<T>(
        &self,
        request: impl AsyncFnOnce(&Worker) -> Result<T, rmcp::service::ServiceError>,
    ) -> Result<T> {
        let mut state = self.state.lock().await;
        // While in flight the future owns the worker. Cancellation drops it and
        // kill_on_drop terminates the process before any further RPC can run.
        let worker = match std::mem::replace(&mut *state, State::Lost) {
            State::New => Worker::start().await?,
            State::Live(w) => w,
            State::Lost => anyhow::bail!("analysis worker stopped; reopen the session"),
        };
        let result = request(&worker).await;
        let result = match result {
            Err(err) if !matches!(err, rmcp::service::ServiceError::McpError(_)) => {
                return Err(err).context("analysis worker request failed");
            }
            other => other,
        };
        *state = State::Live(worker);
        Ok(result?)
    }
    async fn execute<T>(
        &self,
        ctx: RequestContext<RoleServer>,
        request: impl AsyncFnOnce(&Worker) -> Result<T, rmcp::service::ServiceError>,
    ) -> Result<T, ErrorData> {
        tokio::select! {
            _=ctx.ct.cancelled()=>Err(ErrorData::internal_error("cancelled",None)),
            result=tokio::time::timeout(self.timeout,self.dispatch(request))=>result
                .map_err(|_|ErrorData::internal_error("analysis deadline exceeded",None))?
                .map_err(|e|match e.downcast_ref::<rmcp::service::ServiceError>(){
                    Some(rmcp::service::ServiceError::McpError(err))=>err.clone(),
                    _=>ErrorData::internal_error(format!("{e:#}"),None)
                })
        }
    }
}
impl ServerHandler for Gateway {
    fn get_info(&self) -> ServerConfig {
        let mut info = ServerHandler::get_info(&self.catalog);
        info.capabilities.prompts = Some(Default::default());
        info.capabilities.resources = Some(Default::default());
        info
    }
    fn get_tool(&self, name: &str) -> Option<Tool> {
        self.catalog.get_tool(name)
    }
    async fn list_tools(
        &self,
        q: Option<PaginatedRequestParams>,
        ctx: RequestContext<RoleServer>,
    ) -> Result<ListToolsResult, ErrorData> {
        self.catalog.list_tools(q, ctx).await
    }
    async fn call_tool(
        &self,
        q: CallToolRequestParams,
        ctx: RequestContext<RoleServer>,
    ) -> Result<CallToolResponse, ErrorData> {
        self.execute(ctx, async move |w| w.client.call_tool(q).await)
            .await
            .map(CallToolResponse::Complete)
    }
    async fn read_resource(
        &self,
        q: rmcp::model::ReadResourceRequestParams,
        ctx: RequestContext<RoleServer>,
    ) -> Result<rmcp::model::ReadResourceResponse, ErrorData> {
        self.execute(ctx, async move |w| w.client.read_resource(q).await)
            .await
            .map(rmcp::model::ReadResourceResponse::Complete)
    }
    async fn list_resource_templates(
        &self,
        _: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<rmcp::model::ListResourceTemplatesResult, ErrorData> {
        crate::discovery::templates()
    }
    async fn list_prompts(
        &self,
        _: Option<PaginatedRequestParams>,
        _: RequestContext<RoleServer>,
    ) -> Result<rmcp::model::ListPromptsResult, ErrorData> {
        crate::discovery::prompts()
    }
    async fn get_prompt(
        &self,
        q: rmcp::model::GetPromptRequestParams,
        _: RequestContext<RoleServer>,
    ) -> Result<rmcp::model::GetPromptResponse, ErrorData> {
        crate::discovery::prompt(q)
    }
}
impl Drop for Worker {
    fn drop(&mut self) {
        // Optional renderers inherit this dedicated group, never the client's.
        #[cfg(unix)]
        if let Some(id) = self.child.id().filter(|&id| id > 1) {
            unsafe {
                libc::kill(-(id as i32), libc::SIGKILL);
            }
        }
        let _ = self.child.start_kill();
    }
}

#[cfg(windows)]
fn attach_job(child: &Child) -> Result<std::os::windows::io::OwnedHandle> {
    use std::os::windows::io::{FromRawHandle, OwnedHandle};
    use windows_sys::Win32::System::JobObjects::*;
    let process = child
        .raw_handle()
        .context("worker ended before job assignment")?;
    let bytes = std::env::var("DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES")
        .map_or(Ok(2usize << 30), |v| v.parse())?;
    // The worker cannot receive client requests before the job is configured.
    unsafe {
        let job = CreateJobObjectW(std::ptr::null(), std::ptr::null());
        if job.is_null() {
            return Err(std::io::Error::last_os_error().into());
        }
        let owned = OwnedHandle::from_raw_handle(job);
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
        info.BasicLimitInformation.LimitFlags =
            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_JOB_MEMORY;
        info.JobMemoryLimit = bytes;
        if SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            (&raw const info).cast(),
            std::mem::size_of_val(&info) as u32,
        ) == 0
            || AssignProcessToJobObject(job, process) == 0
        {
            return Err(std::io::Error::last_os_error().into());
        }
        Ok(owned)
    }
}

#[cfg(target_os = "linux")]
pub const DEFAULT_WORKER_BYTES: u64 = 2 << 30;

#[cfg(target_os = "linux")]
pub fn address_space() -> Option<(u64, u64)> {
    let mut limit = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    // SAFETY: getrlimit writes one initialized rlimit without changing it.
    if unsafe { libc::getrlimit(libc::RLIMIT_AS, &mut limit) } != 0 {
        return None;
    }
    let status = std::fs::read_to_string("/proc/self/status").ok()?;
    let used = status
        .lines()
        .find_map(|line| line.strip_prefix("VmSize:"))?
        .split_whitespace()
        .next()?
        .parse::<u64>()
        .ok()?
        .checked_mul(1024)?;
    Some((limit.rlim_cur, used))
}

pub fn limit_worker() -> Result<()> {
    #[cfg(target_os = "linux")]
    {
        let max = std::env::var("DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES")
            .map_or(Ok(DEFAULT_WORKER_BYTES), |v| v.parse())?;
        let mut limit = libc::rlimit {
            rlim_cur: max,
            rlim_max: max,
        };
        // Do not raise a stricter limit inherited from the launcher.
        unsafe {
            if libc::getrlimit(libc::RLIMIT_AS, &mut limit) != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            limit.rlim_cur = limit.rlim_cur.min(max);
            if libc::setrlimit(libc::RLIMIT_AS, &limit) != 0 {
                return Err(std::io::Error::last_os_error().into());
            }
        }
    }
    Ok(())
}

pub async fn serve(port: Option<u16>) -> Result<()> {
    let timeout = Duration::from_secs(
        std::env::var("DROIDASC_MCP_TIMEOUT_SECONDS").map_or(Ok(120), |v| v.parse())?,
    );
    if let Some(port) = port {
        let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await?;
        let service: StreamableHttpService<Gateway, LocalSessionManager> =
            StreamableHttpService::new(
                move || Ok(Gateway::new(timeout)),
                Default::default(),
                StreamableHttpServerConfig::default()
                    .with_legacy_session_mode(true)
                    .with_json_response(true),
            );
        eprintln!("http://{}/mcp", listener.local_addr()?);
        axum::serve(listener, axum::Router::new().route_service("/mcp", service)).await?;
    } else {
        Gateway::new(timeout)
            .serve(rmcp::transport::stdio())
            .await?
            .waiting()
            .await?;
    }
    Ok(())
}

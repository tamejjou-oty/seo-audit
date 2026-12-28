use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{Sender, channel};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter, Manager};

// ---------------------------------------------------------------------------
// Windows Job Object Lifecycle Support
// ---------------------------------------------------------------------------
// When a parent process terminates abnormally on Windows (e.g. crash or kill),
// child processes survive as orphans unless bound to a Win32 Job Object with
// the JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE flag.
#[cfg(windows)]
mod win_job {
    use std::os::windows::io::RawHandle;

    #[repr(C)]
    struct IoCounters {
        read_operation_count: u64,
        write_operation_count: u64,
        other_operation_count: u64,
        read_transfer_count: u64,
        write_transfer_count: u64,
        other_transfer_count: u64,
    }

    #[repr(C)]
    struct JobObjectBasicLimitInformation {
        per_process_user_time_limit: i64,
        per_job_user_time_limit: i64,
        limit_flags: u32,
        minimum_working_set_size: usize,
        maximum_working_set_size: usize,
        active_process_limit: u32,
        affinity: usize,
        priority_class: u32,
        scheduling_class: u32,
    }

    #[repr(C)]
    struct JobObjectExtendedLimitInformation {
        basic_limit_information: JobObjectBasicLimitInformation,
        io_info: IoCounters,
        process_memory_limit: usize,
        job_memory_limit: usize,
        peak_process_memory_used: usize,
        peak_job_memory_used: usize,
    }

    const JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: u32 = 0x2000;
    const JOB_OBJECT_EXTENDED_LIMIT_INFORMATION: u32 = 9;

    unsafe extern "system" {
        fn CreateJobObjectW(
            lp_job_attributes: *const std::ffi::c_void,
            lp_name: *const u16,
        ) -> RawHandle;
        fn SetInformationJobObject(
            h_job: RawHandle,
            job_object_information_class: u32,
            lp_job_object_information: *const std::ffi::c_void,
            cb_job_object_information_length: u32,
        ) -> i32;
        fn AssignProcessToJobObject(h_job: RawHandle, h_process: RawHandle) -> i32;
        fn CloseHandle(h_object: RawHandle) -> i32;
    }

    pub struct JobObject {
        pub handle: RawHandle,
    }

    unsafe impl Send for JobObject {}
    unsafe impl Sync for JobObject {}

    impl JobObject {
        pub fn create() -> Result<Self, String> {
            unsafe {
                let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if handle.is_null() {
                    return Err("Failed to create Win32 JobObject".to_string());
                }

                let mut info: JobObjectExtendedLimitInformation = std::mem::zeroed();
                info.basic_limit_information.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

                let res = SetInformationJobObject(
                    handle,
                    JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                    &info as *const _ as *const std::ffi::c_void,
                    std::mem::size_of::<JobObjectExtendedLimitInformation>() as u32,
                );

                if res == 0 {
                    CloseHandle(handle);
                    return Err("Failed to configure JobObject limits".to_string());
                }

                Ok(Self { handle })
            }
        }

        pub fn assign_process(&self, process_handle: RawHandle) -> Result<(), String> {
            unsafe {
                let res = AssignProcessToJobObject(self.handle, process_handle);
                if res == 0 {
                    return Err("Failed to assign child process to JobObject".to_string());
                }
                Ok(())
            }
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            unsafe {
                if !self.handle.is_null() {
                    CloseHandle(self.handle);
                }
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Executable / Sidecar Resolution Strategy
// ---------------------------------------------------------------------------

pub fn resolve_engine_command() -> Result<(PathBuf, Vec<String>, PathBuf), String> {
    // 1. Explicit override via environment variable
    if let Ok(custom_path) = std::env::var("SEO_AUDIT_ENGINE_PATH") {
        let path = PathBuf::from(&custom_path);
        if path.exists() {
            let working_dir = path.parent().unwrap_or(Path::new(".")).to_path_buf();
            return Ok((path, vec![], working_dir));
        }
    }

    // 2. Production packaged sidecar resolution (relative to current exe)
    if let Ok(current_exe) = std::env::current_exe() {
        if let Some(exe_dir) = current_exe.parent() {
            let sidecar_candidates = [
                exe_dir.join("engine-desktop-x86_64-pc-windows-msvc.exe"),
                exe_dir.join("engine-desktop.exe"),
                exe_dir
                    .join("bin")
                    .join("engine-desktop-x86_64-pc-windows-msvc.exe"),
            ];
            for candidate in &sidecar_candidates {
                if candidate.exists() {
                    return Ok((candidate.clone(), vec![], exe_dir.to_path_buf()));
                }
            }
        }
    }

    // 3. Development mode: locate project root containing engine/desktop_bridge.py
    let mut search_dir = std::env::current_dir().map_err(|e| e.to_string())?;
    let mut project_root: Option<PathBuf> = None;

    for _ in 0..6 {
        if search_dir.join("engine").join("desktop_bridge.py").exists() {
            project_root = Some(search_dir.clone());
            break;
        }
        if let Some(parent) = search_dir.parent() {
            search_dir = parent.to_path_buf();
        } else {
            break;
        }
    }

    let root = project_root.ok_or_else(|| {
        "Could not locate project root containing 'engine/desktop_bridge.py'".to_string()
    })?;

    // Check virtualenv Python candidates in root
    let venv_python_candidates = [
        root.join(".venv").join("Scripts").join("python.exe"),
        root.join(".venv").join("bin").join("python"),
        PathBuf::from("python.exe"),
        PathBuf::from("python"),
    ];

    for candidate in &venv_python_candidates {
        if candidate.exists()
            || candidate.as_os_str() == "python.exe"
            || candidate.as_os_str() == "python"
        {
            let args = vec![
                "-u".to_string(),
                "-m".to_string(),
                "engine.desktop_bridge".to_string(),
            ];
            return Ok((candidate.clone(), args, root));
        }
    }

    Err("No Python executable found in virtual environment or system PATH".to_string())
}

// ---------------------------------------------------------------------------
// Protocol Event Reply Filtering
// ---------------------------------------------------------------------------

/// Determines if an NDJSON protocol event qualifies as a synchronous command reply.
/// Continuous streaming events such as `progress` and `analysis_progress` must never
/// consume synchronous request reply channels.
pub fn is_synchronous_reply(val: &serde_json::Value) -> bool {
    let event_type = val.get("type").and_then(|v| v.as_str()).unwrap_or("");
    if event_type == "progress" || event_type == "analysis_progress" {
        return false;
    }
    matches!(
        event_type,
        "ready" | "ack" | "finished" | "report_generated" | "shutdown_complete" | "error"
    )
}

/// Dispatches an event to the corresponding pending reply channel if it qualifies
/// as a synchronous command response. Returns true if a pending sender was resolved.
pub fn try_resolve_pending_reply(
    val: &serde_json::Value,
    replies_map: &Mutex<HashMap<String, Sender<serde_json::Value>>>,
) -> bool {
    if !is_synchronous_reply(val) {
        return false;
    }

    if let Some(req_id) = val.get("request_id").and_then(|v| v.as_str()) {
        let mut map = replies_map.lock().unwrap();
        if let Some(sender) = map.remove(req_id) {
            let _ = sender.send(val.clone());
            return true;
        }
    }
    false
}

// ---------------------------------------------------------------------------
// Process Supervisor
// ---------------------------------------------------------------------------

pub struct EngineSupervisor {
    app_handle: AppHandle,
    stdin: Arc<Mutex<Option<ChildStdin>>>,
    child: Arc<Mutex<Option<Child>>>,
    pending_replies: Arc<Mutex<HashMap<String, Sender<serde_json::Value>>>>,
    is_running: Arc<AtomicBool>,
    request_counter: AtomicU64,
    #[cfg(windows)]
    _job_object: Mutex<Option<win_job::JobObject>>,
}

impl EngineSupervisor {
    pub fn new(app_handle: AppHandle) -> Self {
        Self {
            app_handle,
            stdin: Arc::new(Mutex::new(None)),
            child: Arc::new(Mutex::new(None)),
            pending_replies: Arc::new(Mutex::new(HashMap::new())),
            is_running: Arc::new(AtomicBool::new(false)),
            request_counter: AtomicU64::new(1),
            #[cfg(windows)]
            _job_object: Mutex::new(None),
        }
    }

    pub fn is_alive(&self) -> bool {
        self.is_running.load(Ordering::SeqCst)
    }

    /// Resolves the default production SQLite database path.
    /// Priority:
    ///   1. `SEO_AUDIT_DB_PATH` environment variable (explicit override).
    ///   2. `D:\SEO-Audit\data\seo_audit.db` when the D: project directory exists
    ///      (keeps all new data off C: without touching the legacy 4.85 GB DB on C:).
    ///   3. Fallback to `%LOCALAPPDATA%\com.seoaudit.desktop\seo_audit.db`.
    pub fn default_db_path(&self) -> Result<PathBuf, String> {
        if let Ok(env_path) = std::env::var("SEO_AUDIT_DB_PATH") {
            let trimmed = env_path.trim();
            if !trimmed.is_empty() {
                let pb = PathBuf::from(trimmed);
                if let Some(parent) = pb.parent() {
                    let _ = std::fs::create_dir_all(parent);
                }
                return Ok(pb);
            }
        }
        #[cfg(windows)]
        {
            let d_root = PathBuf::from(r"D:\SEO-Audit");
            if d_root.is_dir() {
                let data_dir = d_root.join("data");
                let _ = std::fs::create_dir_all(&data_dir);
                return Ok(data_dir.join("seo_audit.db"));
            }
        }
        let base_dir =
            self.app_handle.path().app_local_data_dir().map_err(|e| {
                format!("Failed to resolve application local data directory: {}", e)
            })?;
        Ok(base_dir.join("seo_audit.db"))
    }

    /// Resolves an explicit or default database path for engine initialization.
    /// If custom_path is provided and non-empty, it is used directly; otherwise,
    /// the default_resolver is invoked to resolve the native path.
    pub fn resolve_db_path_with_resolver<F>(
        custom_path: Option<&str>,
        default_resolver: F,
    ) -> Result<String, String>
    where
        F: FnOnce() -> Result<PathBuf, String>,
    {
        match custom_path {
            Some(p) if !p.trim().is_empty() => Ok(p.trim().to_string()),
            _ => {
                let path_buf = default_resolver()?;
                Ok(path_buf.to_string_lossy().to_string())
            }
        }
    }

    /// Resolves an explicit or default database path for engine initialization.
    /// If custom_path is provided and non-empty, it is used directly; otherwise,
    /// the native application local data path is resolved.
    pub fn resolve_db_path(&self, custom_path: Option<&str>) -> Result<String, String> {
        Self::resolve_db_path_with_resolver(custom_path, || self.default_db_path())
    }

    pub fn start(&self) -> Result<(), String> {
        if self.is_alive() {
            return Ok(());
        }

        let (exe, args, working_dir) = resolve_engine_command()?;
        log::info!(
            "Spawning Python engine bridge: {:?} {:?} in {:?}",
            exe,
            args,
            working_dir
        );

        let mut cmd = Command::new(&exe);
        cmd.args(&args)
            .current_dir(&working_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        // On Windows, prevent allocating a visible console window for the Python
        // sidecar process while preserving stdin/stdout/stderr pipes and NDJSON IPC.
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child_proc = cmd
            .spawn()
            .map_err(|e| format!("Failed to spawn engine bridge: {}", e))?;

        // On Windows, attach child to Job Object to guarantee termination if parent dies
        #[cfg(windows)]
        {
            use std::os::windows::io::AsRawHandle;
            match win_job::JobObject::create() {
                Ok(job) => {
                    let raw_handle = child_proc.as_raw_handle() as std::os::windows::io::RawHandle;
                    if let Err(e) = job.assign_process(raw_handle) {
                        log::warn!("Could not assign child to Windows JobObject: {}", e);
                    } else {
                        log::info!("Child engine process assigned to Windows JobObject");
                    }
                    *self._job_object.lock().unwrap() = Some(job);
                }
                Err(err) => {
                    log::warn!("Failed to create Windows JobObject: {}", err);
                }
            }
        }

        let child_stdin = child_proc
            .stdin
            .take()
            .ok_or_else(|| "Failed to capture engine stdin".to_string())?;
        let child_stdout = child_proc
            .stdout
            .take()
            .ok_or_else(|| "Failed to capture engine stdout".to_string())?;
        let child_stderr = child_proc
            .stderr
            .take()
            .ok_or_else(|| "Failed to capture engine stderr".to_string())?;

        *self.stdin.lock().unwrap() = Some(child_stdin);
        *self.child.lock().unwrap() = Some(child_proc);
        self.is_running.store(true, Ordering::SeqCst);

        // Spawn async stdout reader thread
        let app_handle_stdout = self.app_handle.clone();
        let replies_map = Arc::clone(&self.pending_replies);
        let running_flag = Arc::clone(&self.is_running);

        std::thread::spawn(move || {
            let reader = BufReader::new(child_stdout);
            for line_result in reader.lines() {
                match line_result {
                    Ok(line) => {
                        let clean = line.trim();
                        if clean.is_empty() {
                            continue;
                        }

                        if let Ok(val) = serde_json::from_str::<serde_json::Value>(clean) {
                            // 1. Dispatch response to pending synchronous caller FIRST
                            // with sub-microsecond latency before any IPC event emit.
                            let was_resolved = try_resolve_pending_reply(&val, &replies_map);

                            // 2. Forward protocol events to frontend
                            let _ = app_handle_stdout.emit("engine-event", &val);

                            if was_resolved {
                                if let Some(req_id) = val.get("request_id").and_then(|v| v.as_str())
                                {
                                    log::debug!("[IPC] [RESOLVED_EARLY] request_id={}", req_id);
                                }
                            }
                        } else {
                            log::warn!("Non-JSON received from engine stdout: {}", clean);
                        }
                    }
                    Err(err) => {
                        log::error!("Error reading engine stdout: {}", err);
                        break;
                    }
                }
            }

            running_flag.store(false, Ordering::SeqCst);
            // Immediately drain all pending reply channels to unblock waiting callers on process exit
            {
                let mut map = replies_map.lock().unwrap();
                let pending_count = map.len();
                map.clear();
                if pending_count > 0 {
                    log::warn!(
                        "[IPC] Dropped {} pending reply channels due to engine process termination",
                        pending_count
                    );
                }
            }

            let _ = app_handle_stdout.emit(
                "engine-event",
                serde_json::json!({
                    "type": "process_terminated"
                }),
            );
            log::info!("Engine stdout reader thread exited");
        });

        // Spawn async stderr reader thread for diagnostics
        std::thread::spawn(move || {
            let reader = BufReader::new(child_stderr);
            for line_result in reader.lines() {
                if let Ok(line) = line_result {
                    log::info!("[Engine stderr] {}", line);
                }
            }
        });

        Ok(())
    }

    pub fn send_command(
        &self,
        action: &str,
        mut payload: serde_json::Map<String, serde_json::Value>,
        timeout: Duration,
    ) -> Result<serde_json::Value, String> {
        self.start()?;

        let start_time = std::time::Instant::now();
        let request_id = format!(
            "req-{}",
            self.request_counter.fetch_add(1, Ordering::SeqCst)
        );
        payload.insert("action".to_string(), serde_json::json!(action));
        payload.insert("request_id".to_string(), serde_json::json!(request_id));

        log::info!(
            "[IPC] [RUST->PY] action={} request_id={}",
            action,
            request_id
        );

        let (tx, rx) = channel();
        {
            let mut map = self.pending_replies.lock().unwrap();
            map.insert(request_id.clone(), tx);
        }

        let cmd_string = match serde_json::to_string(&payload) {
            Ok(s) => s + "\n",
            Err(e) => {
                let mut map = self.pending_replies.lock().unwrap();
                map.remove(&request_id);
                log::error!(
                    "[IPC] [SERIALIZE_ERROR] action={} request_id={} error={}",
                    action,
                    request_id,
                    e
                );
                return Err(format!("Failed to serialize command: {}", e));
            }
        };

        {
            let mut stdin_guard = self.stdin.lock().unwrap();
            if let Some(ref mut stdin) = *stdin_guard {
                if let Err(e) = stdin.write_all(cmd_string.as_bytes()) {
                    let mut map = self.pending_replies.lock().unwrap();
                    map.remove(&request_id);
                    log::error!(
                        "[IPC] [WRITE_ERROR] action={} request_id={} error={}",
                        action,
                        request_id,
                        e
                    );
                    return Err(format!("Failed to write to engine stdin: {}", e));
                }
                if let Err(e) = stdin.flush() {
                    let mut map = self.pending_replies.lock().unwrap();
                    map.remove(&request_id);
                    log::error!(
                        "[IPC] [FLUSH_ERROR] action={} request_id={} error={}",
                        action,
                        request_id,
                        e
                    );
                    return Err(format!("Failed to flush engine stdin: {}", e));
                }
            } else {
                let mut map = self.pending_replies.lock().unwrap();
                map.remove(&request_id);
                log::error!(
                    "[IPC] [STDIN_UNAVAILABLE] action={} request_id={}",
                    action,
                    request_id
                );
                return Err("Engine stdin is not available".to_string());
            }
        }

        match rx.recv_timeout(timeout) {
            Ok(response) => {
                let elapsed = start_time.elapsed();
                if response.get("type").and_then(|v| v.as_str()) == Some("error") {
                    let code = response
                        .get("error_code")
                        .and_then(|v| v.as_str())
                        .unwrap_or("ERROR");
                    let msg = response
                        .get("message")
                        .and_then(|v| v.as_str())
                        .unwrap_or("Unknown engine error");
                    log::warn!(
                        "[IPC] [RESOLVED_ERROR] action={} request_id={} error_code={} elapsed_ms={}",
                        action,
                        request_id,
                        code,
                        elapsed.as_millis()
                    );
                    Err(format!("{}: {}", code, msg))
                } else {
                    log::info!(
                        "[IPC] [RESOLVED_OK] action={} request_id={} elapsed_ms={}",
                        action,
                        request_id,
                        elapsed.as_millis()
                    );
                    Ok(response)
                }
            }
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => {
                let elapsed = start_time.elapsed();
                let mut map = self.pending_replies.lock().unwrap();
                map.remove(&request_id);
                log::error!(
                    "[IPC] [TIMEOUT] action={} request_id={} elapsed_ms={}",
                    action,
                    request_id,
                    elapsed.as_millis()
                );
                Err(format!(
                    "Timeout waiting for response to action '{}'",
                    action
                ))
            }
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => {
                let elapsed = start_time.elapsed();
                let mut map = self.pending_replies.lock().unwrap();
                map.remove(&request_id);
                log::error!(
                    "[IPC] [DISCONNECTED] action={} request_id={} elapsed_ms={}",
                    action,
                    request_id,
                    elapsed.as_millis()
                );
                Err("Engine bridge process disconnected unexpectedly".to_string())
            }
        }
    }

    /// Asynchronous non-blocking wrapper that offloads `send_command` execution
    /// to Tokio's blocking worker threadpool, guaranteeing that the async runtime
    /// worker threads are never starved by `recv_timeout` during concurrent commands.
    pub async fn send_command_async(
        self: &Arc<Self>,
        action: &'static str,
        payload: serde_json::Map<String, serde_json::Value>,
        timeout: Duration,
    ) -> Result<serde_json::Value, String> {
        let supervisor = Arc::clone(self);
        tauri::async_runtime::spawn_blocking(move || {
            supervisor.send_command(action, payload, timeout)
        })
        .await
        .map_err(|e| format!("Task execution failed for action '{}': {}", action, e))?
    }

    pub fn stop(&self) {
        log::info!("Stopping engine bridge process...");
        let empty_payload = serde_json::Map::new();
        let _ = self.send_command("shutdown", empty_payload, Duration::from_secs(2));

        // Close stdin to signal EOF
        if let Ok(mut stdin_guard) = self.stdin.lock() {
            *stdin_guard = None;
        }

        // Extract child out of mutex so we do not hold the lock while waiting for exit
        let mut child_to_reap = {
            if let Ok(mut child_guard) = self.child.lock() {
                child_guard.take()
            } else {
                None
            }
        };

        if let Some(ref mut child) = child_to_reap {
            // Check if already exited; if not, kill and reap
            match child.try_wait() {
                Ok(Some(status)) => {
                    log::info!("Engine process already exited with status: {}", status);
                }
                Ok(None) => {
                    if let Err(e) = child.kill() {
                        log::warn!(
                            "Could not kill engine process (may have already exited): {}",
                            e
                        );
                    }
                    match child.wait() {
                        Ok(status) => log::info!("Engine process reaped with status: {}", status),
                        Err(e) => log::warn!("Error waiting on engine process: {}", e),
                    }
                }
                Err(e) => {
                    log::warn!("Error checking engine process status: {}", e);
                    let _ = child.kill();
                    let _ = child.wait();
                }
            }
        }

        self.is_running.store(false, Ordering::SeqCst);
    }
}

// ---------------------------------------------------------------------------
// Tauri IPC Commands
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn init_engine(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    db_path: Option<String>,
) -> Result<serde_json::Value, String> {
    let resolved_path = state.resolve_db_path(db_path.as_deref())?;
    let mut payload = serde_json::Map::new();
    payload.insert("db_path".to_string(), serde_json::json!(resolved_path));
    state
        .send_command_async("init", payload, Duration::from_secs(15))
        .await
}

#[tauri::command]
pub async fn get_system_status(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
) -> Result<serde_json::Value, String> {
    let payload = serde_json::Map::new();
    state
        .send_command_async("get_system_status", payload, Duration::from_secs(5))
        .await
}

#[tauri::command]
pub async fn start_audit(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    seed_url: String,
    project_id: Option<String>,
    config: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert("seed_url".to_string(), serde_json::json!(seed_url));
    if let Some(pid) = project_id {
        payload.insert("project_id".to_string(), serde_json::json!(pid));
    }
    if let Some(cfg) = config {
        payload.insert("config".to_string(), cfg);
    }
    state
        .send_command_async("start_audit", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn cancel_audit(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    if let Some(aid) = audit_run_id {
        payload.insert("audit_run_id".to_string(), serde_json::json!(aid));
    }
    state
        .send_command_async("cancel_audit", payload, Duration::from_secs(5))
        .await
}

#[tauri::command]
pub async fn pause_audit(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    if let Some(aid) = audit_run_id {
        payload.insert("audit_run_id".to_string(), serde_json::json!(aid));
    }
    state
        .send_command_async("pause_audit", payload, Duration::from_secs(5))
        .await
}

#[tauri::command]
pub async fn resume_audit(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    if let Some(aid) = audit_run_id {
        payload.insert("audit_run_id".to_string(), serde_json::json!(aid));
    }
    state
        .send_command_async("resume_audit", payload, Duration::from_secs(5))
        .await
}

pub fn build_list_projects_payload(
    limit: Option<u32>,
    offset: Option<u32>,
) -> serde_json::Map<String, serde_json::Value> {
    let mut payload = serde_json::Map::new();
    if let Some(lim) = limit {
        payload.insert("limit".to_string(), serde_json::json!(lim));
    }
    if let Some(off) = offset {
        payload.insert("offset".to_string(), serde_json::json!(off));
    }
    payload
}

pub fn build_list_audit_runs_payload(
    project_id: Option<String>,
    limit: Option<u32>,
    offset: Option<u32>,
) -> serde_json::Map<String, serde_json::Value> {
    let mut payload = serde_json::Map::new();
    if let Some(pid) = project_id {
        payload.insert("project_id".to_string(), serde_json::json!(pid));
    }
    if let Some(lim) = limit {
        payload.insert("limit".to_string(), serde_json::json!(lim));
    }
    if let Some(off) = offset {
        payload.insert("offset".to_string(), serde_json::json!(off));
    }
    payload
}

pub fn build_get_audit_details_payload(
    audit_run_id: &str,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    if audit_run_id.trim().is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    Ok(payload)
}

#[tauri::command]
pub async fn list_projects(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    limit: Option<u32>,
    offset: Option<u32>,
) -> Result<serde_json::Value, String> {
    let payload = build_list_projects_payload(limit, offset);
    state
        .send_command_async("list_projects", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn list_audit_runs(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: Option<String>,
    limit: Option<u32>,
    offset: Option<u32>,
) -> Result<serde_json::Value, String> {
    let payload = build_list_audit_runs_payload(project_id, limit, offset);
    state
        .send_command_async("list_audit_runs", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn get_audit_details(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
) -> Result<serde_json::Value, String> {
    let payload = build_get_audit_details_payload(&audit_run_id)?;
    state
        .send_command_async("get_audit_details", payload, Duration::from_secs(10))
        .await
}

pub fn build_list_pages_payload(
    audit_run_id: &str,
    limit: Option<u32>,
    offset: Option<u32>,
    status_code: Option<u16>,
    search: Option<&str>,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed_id = audit_run_id.trim();
    if trimmed_id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed_id));

    if let Some(lim) = limit {
        payload.insert("limit".to_string(), serde_json::json!(lim));
    }
    if let Some(off) = offset {
        payload.insert("offset".to_string(), serde_json::json!(off));
    }
    if let Some(sc) = status_code {
        payload.insert("status_code".to_string(), serde_json::json!(sc));
    }
    if let Some(s) = search {
        let trimmed_s = s.trim();
        if !trimmed_s.is_empty() {
            payload.insert("search".to_string(), serde_json::json!(trimmed_s));
        }
    }
    Ok(payload)
}

pub fn build_list_issues_payload(
    audit_run_id: &str,
    limit: Option<u32>,
    offset: Option<u32>,
    category: Option<&str>,
    severity: Option<&str>,
    page_id: Option<i64>,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed_id = audit_run_id.trim();
    if trimmed_id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed_id));

    if let Some(lim) = limit {
        payload.insert("limit".to_string(), serde_json::json!(lim));
    }
    if let Some(off) = offset {
        payload.insert("offset".to_string(), serde_json::json!(off));
    }
    if let Some(cat) = category {
        let trimmed_cat = cat.trim();
        if !trimmed_cat.is_empty() && !trimmed_cat.eq_ignore_ascii_case("all") {
            payload.insert("category".to_string(), serde_json::json!(trimmed_cat));
        }
    }
    if let Some(sev) = severity {
        let trimmed_sev = sev.trim();
        if !trimmed_sev.is_empty() && !trimmed_sev.eq_ignore_ascii_case("all") {
            payload.insert("severity".to_string(), serde_json::json!(trimmed_sev));
        }
    }
    if let Some(pid) = page_id {
        if pid <= 0 {
            return Err("INVALID_PARAMETER: page_id must be a positive integer".to_string());
        }
        payload.insert("page_id".to_string(), serde_json::json!(pid));
    }
    Ok(payload)
}

pub fn build_get_page_details_payload(
    audit_run_id: &str,
    page_id: i64,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed_id = audit_run_id.trim();
    if trimmed_id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    if page_id <= 0 {
        return Err("INVALID_PARAMETER: page_id must be a positive integer".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed_id));
    payload.insert("page_id".to_string(), serde_json::json!(page_id));
    Ok(payload)
}

#[tauri::command]
pub async fn list_pages(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    limit: Option<u32>,
    offset: Option<u32>,
    status_code: Option<u16>,
    search: Option<String>,
) -> Result<serde_json::Value, String> {
    let payload =
        build_list_pages_payload(&audit_run_id, limit, offset, status_code, search.as_deref())?;
    state
        .send_command_async("list_pages", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn list_issues(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    limit: Option<u32>,
    offset: Option<u32>,
    category: Option<String>,
    severity: Option<String>,
    page_id: Option<i64>,
) -> Result<serde_json::Value, String> {
    let payload = build_list_issues_payload(
        &audit_run_id,
        limit,
        offset,
        category.as_deref(),
        severity.as_deref(),
        page_id,
    )?;
    state
        .send_command_async("list_issues", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn get_page_details(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    page_id: i64,
) -> Result<serde_json::Value, String> {
    let payload = build_get_page_details_payload(&audit_run_id, page_id)?;
    state
        .send_command_async("get_page_details", payload, Duration::from_secs(10))
        .await
}

pub fn build_list_links_payload(
    audit_run_id: &str,
    limit: Option<u32>,
    offset: Option<u32>,
    source_page_id: Option<i64>,
    target_page_id: Option<i64>,
    is_internal: Option<bool>,
    is_nofollow: Option<bool>,
    is_sponsored: Option<bool>,
    is_ugc: Option<bool>,
    search: Option<&str>,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed_id = audit_run_id.trim();
    if trimmed_id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed_id));

    if let Some(lim) = limit {
        payload.insert("limit".to_string(), serde_json::json!(lim));
    }
    if let Some(off) = offset {
        payload.insert("offset".to_string(), serde_json::json!(off));
    }
    if let Some(spid) = source_page_id {
        if spid <= 0 {
            return Err("INVALID_PARAMETER: source_page_id must be a positive integer".to_string());
        }
        payload.insert("source_page_id".to_string(), serde_json::json!(spid));
    }
    if let Some(tpid) = target_page_id {
        if tpid <= 0 {
            return Err("INVALID_PARAMETER: target_page_id must be a positive integer".to_string());
        }
        payload.insert("target_page_id".to_string(), serde_json::json!(tpid));
    }
    if let Some(internal) = is_internal {
        payload.insert("is_internal".to_string(), serde_json::json!(internal));
    }
    if let Some(nf) = is_nofollow {
        payload.insert("is_nofollow".to_string(), serde_json::json!(nf));
    }
    if let Some(sp) = is_sponsored {
        payload.insert("is_sponsored".to_string(), serde_json::json!(sp));
    }
    if let Some(ugc) = is_ugc {
        payload.insert("is_ugc".to_string(), serde_json::json!(ugc));
    }
    if let Some(s) = search {
        let trimmed_s = s.trim();
        if !trimmed_s.is_empty() {
            payload.insert("search".to_string(), serde_json::json!(trimmed_s));
        }
    }
    Ok(payload)
}

#[tauri::command]
pub async fn list_links(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    limit: Option<u32>,
    offset: Option<u32>,
    source_page_id: Option<i64>,
    target_page_id: Option<i64>,
    is_internal: Option<bool>,
    is_nofollow: Option<bool>,
    is_sponsored: Option<bool>,
    is_ugc: Option<bool>,
    search: Option<String>,
) -> Result<serde_json::Value, String> {
    let payload = build_list_links_payload(
        &audit_run_id,
        limit,
        offset,
        source_page_id,
        target_page_id,
        is_internal,
        is_nofollow,
        is_sponsored,
        is_ugc,
        search.as_deref(),
    )?;
    state
        .send_command_async("list_links", payload, Duration::from_secs(10))
        .await
}

pub fn build_generate_report_payload(
    audit_run_id: &str,
    report_type: Option<&str>,
    output_path: Option<&str>,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    build_generate_report_payload_with_language(audit_run_id, report_type, output_path, None)
}

pub fn build_generate_report_payload_with_language(
    audit_run_id: &str,
    report_type: Option<&str>,
    output_path: Option<&str>,
    language: Option<&str>,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed_id = audit_run_id.trim();
    if trimmed_id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }

    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed_id));

    if let Some(rt) = report_type {
        let trimmed_rt = rt.trim().to_lowercase();
        if trimmed_rt != "client" && trimmed_rt != "developer" {
            return Err(format!(
                "INVALID_PARAMETER: report_type must be 'client' or 'developer', got '{}'",
                rt
            ));
        }
        payload.insert("report_type".to_string(), serde_json::json!(trimmed_rt));
    }

    if let Some(op) = output_path {
        let trimmed_op = op.trim();
        if !trimmed_op.is_empty() {
            payload.insert("output_path".to_string(), serde_json::json!(trimmed_op));
        }
    }

    if let Some(lang) = language {
        let norm_lang = lang.trim().to_lowercase();
        if norm_lang == "en" || norm_lang == "fr" || norm_lang == "ar" {
            payload.insert("language".to_string(), serde_json::json!(norm_lang));
        }
    }

    Ok(payload)
}

pub fn validate_report_file_path(path: &str) -> Result<PathBuf, String> {
    let trimmed = path.trim();
    if trimmed.is_empty() {
        return Err("INVALID_PATH: Report path cannot be empty".to_string());
    }

    let p = Path::new(trimmed);
    if !p.exists() {
        return Err(format!(
            "FILE_NOT_FOUND: Report file does not exist: {}",
            trimmed
        ));
    }

    if !p.is_file() {
        return Err(format!(
            "NOT_A_FILE: Path is not a regular file: {}",
            trimmed
        ));
    }

    Ok(p.to_path_buf())
}

#[cfg(target_os = "windows")]
fn launch_viewer_for_path(path: &Path) -> Result<(), String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    // Windows: `cmd.exe /C start "" "<path>"`
    // Passing separate arguments ensures no shell string interpolation or injection.
    // The empty string `""` is the window title parameter required by Windows `start`
    // when the target path is quoted or contains spaces.
    // CREATE_NO_WINDOW prevents a brief CMD window flash when opening reports/exports.
    Command::new("cmd")
        .args(["/C", "start", ""])
        .arg(path)
        .creation_flags(CREATE_NO_WINDOW)
        .spawn()
        .map_err(|e| format!("LAUNCH_FAILED: Failed to launch viewer: {}", e))?;
    Ok(())
}

#[cfg(target_os = "macos")]
fn launch_viewer_for_path(path: &Path) -> Result<(), String> {
    Command::new("open")
        .arg(path)
        .spawn()
        .map_err(|e| format!("LAUNCH_FAILED: Failed to launch viewer: {}", e))?;
    Ok(())
}

#[cfg(not(any(target_os = "windows", target_os = "macos")))]
fn launch_viewer_for_path(path: &Path) -> Result<(), String> {
    Command::new("xdg-open")
        .arg(path)
        .spawn()
        .map_err(|e| format!("LAUNCH_FAILED: Failed to launch viewer: {}", e))?;
    Ok(())
}

#[tauri::command]
pub async fn generate_report(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    report_type: Option<String>,
    output_path: Option<String>,
    language: Option<String>,
) -> Result<serde_json::Value, String> {
    let payload = build_generate_report_payload_with_language(
        &audit_run_id,
        report_type.as_deref(),
        output_path.as_deref(),
        language.as_deref(),
    )?;
    state
        .send_command_async("generate_report", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn open_report_file(path: String) -> Result<(), String> {
    let valid_path = validate_report_file_path(&path)?;
    launch_viewer_for_path(&valid_path)
}

#[cfg(target_os = "windows")]
fn prompt_save_pdf_dialog(default_name: &str) -> Result<Option<PathBuf>, String> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;

    let script = r#"
Add-Type -AssemblyName System.Windows.Forms
$dlg = New-Object System.Windows.Forms.SaveFileDialog
$dlg.Title = 'Save SEO TOP AUDIT Report As'
$dlg.Filter = 'PDF Documents (*.pdf)|*.pdf|All Files (*.*)|*.*'
$dlg.DefaultExt = 'pdf'
$dlg.AddExtension = $true
$dlg.OverwritePrompt = $true
$dlg.FileName = $env:SEO_AUDIT_SUGGESTED_NAME
$docs = [Environment]::GetFolderPath('MyDocuments')
if ($docs -and (Test-Path $docs)) { $dlg.InitialDirectory = $docs }
if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
    [Console]::Out.Write($dlg.FileName)
}
"#;

    let output = Command::new("powershell.exe")
        .args(["-NoProfile", "-NonInteractive", "-STA", "-Command", script])
        .env("SEO_AUDIT_SUGGESTED_NAME", default_name)
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .map_err(|e| format!("SAVE_DIALOG_FAILED: Could not open save dialog: {}", e))?;

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr);
        return Err(format!("SAVE_DIALOG_FAILED: {}", stderr.trim()));
    }

    let selected = String::from_utf8_lossy(&output.stdout).trim().to_string();
    if selected.is_empty() {
        Ok(None)
    } else {
        Ok(Some(PathBuf::from(selected)))
    }
}

#[cfg(not(target_os = "windows"))]
fn prompt_save_pdf_dialog(_default_name: &str) -> Result<Option<PathBuf>, String> {
    Err(
        "SAVE_DIALOG_UNSUPPORTED: Native save dialog is currently implemented for Windows."
            .to_string(),
    )
}

#[tauri::command]
pub async fn save_report_file(
    source_path: String,
    suggested_name: Option<String>,
) -> Result<Option<String>, String> {
    let valid_source = validate_report_file_path(&source_path)?;
    let default_name = suggested_name
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .map(ToString::to_string)
        .or_else(|| {
            valid_source
                .file_name()
                .and_then(|n| n.to_str())
                .map(ToString::to_string)
        })
        .unwrap_or_else(|| "seo-top-audit-report.pdf".to_string());

    let dest_opt = prompt_save_pdf_dialog(&default_name)?;
    match dest_opt {
        None => Ok(None),
        Some(dest_path) => {
            if dest_path == valid_source {
                return Ok(Some(dest_path.to_string_lossy().to_string()));
            }
            if let Some(parent) = dest_path.parent() {
                if !parent.as_os_str().is_empty() && !parent.exists() {
                    std::fs::create_dir_all(parent).map_err(|e| {
                        format!("SAVE_FAILED: Could not create target directory: {}", e)
                    })?;
                }
            }
            std::fs::copy(&valid_source, &dest_path)
                .map_err(|e| format!("SAVE_FAILED: Could not save PDF report: {}", e))?;
            Ok(Some(dest_path.to_string_lossy().to_string()))
        }
    }
}

pub fn build_export_data_payload(
    audit_run_id: &str,
    dataset_type: &str,
    file_format: Option<&str>,
    output_path: Option<&str>,
    filters: Option<serde_json::Value>,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed_id = audit_run_id.trim();
    if trimmed_id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }

    let trimmed_dt = dataset_type.trim().to_lowercase();
    if trimmed_dt != "pages"
        && trimmed_dt != "links"
        && trimmed_dt != "issues"
        && trimmed_dt != "workbook"
    {
        return Err(format!(
            "INVALID_PARAMETER: dataset_type must be 'pages', 'links', 'issues', or 'workbook', got '{}'",
            dataset_type
        ));
    }

    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed_id));
    payload.insert("dataset_type".to_string(), serde_json::json!(trimmed_dt));

    if let Some(ff) = file_format {
        let trimmed_ff = ff.trim().to_lowercase();
        if trimmed_ff != "csv"
            && trimmed_ff != "tsv"
            && trimmed_ff != "json"
            && trimmed_ff != "xlsx"
            && trimmed_ff != "html"
        {
            return Err(format!(
                "INVALID_PARAMETER: file_format must be 'csv', 'tsv', 'json', 'xlsx', or 'html', got '{}'",
                ff
            ));
        }
        payload.insert("file_format".to_string(), serde_json::json!(trimmed_ff));
    } else {
        payload.insert("file_format".to_string(), serde_json::json!("csv"));
    }

    if let Some(op) = output_path {
        let trimmed_op = op.trim();
        if !trimmed_op.is_empty() {
            payload.insert("output_path".to_string(), serde_json::json!(trimmed_op));
        }
    }

    if let Some(f) = filters {
        if f.is_object() {
            payload.insert("filters".to_string(), f);
        } else if !f.is_null() {
            return Err("INVALID_PARAMETER: filters must be a JSON object".to_string());
        }
    }

    Ok(payload)
}

#[tauri::command]
pub async fn export_data(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    dataset_type: String,
    file_format: Option<String>,
    output_path: Option<String>,
    filters: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let payload = build_export_data_payload(
        &audit_run_id,
        &dataset_type,
        file_format.as_deref(),
        output_path.as_deref(),
        filters,
    )?;
    state
        .send_command_async("export_data", payload, Duration::from_secs(30))
        .await
}

pub fn build_delete_project_payload(
    project_id: &str,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed = project_id.trim();
    if trimmed.is_empty() {
        return Err("MISSING_FIELD: project_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("project_id".to_string(), serde_json::json!(trimmed));
    Ok(payload)
}

#[tauri::command]
pub async fn delete_project(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
) -> Result<serde_json::Value, String> {
    let payload = build_delete_project_payload(&project_id)?;
    state
        .send_command_async("delete_project", payload, Duration::from_secs(15))
        .await
}

#[tauri::command]
pub async fn compare_audit_runs(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    previous_run_id: String,
    current_run_id: String,
    allow_cross_domain: Option<bool>,
) -> Result<serde_json::Value, String> {
    let prev = previous_run_id.trim();
    let curr = current_run_id.trim();
    if prev.is_empty() || curr.is_empty() {
        return Err(
            "MISSING_FIELD: Both previous_run_id and current_run_id are required".to_string(),
        );
    }
    if prev == curr {
        return Err("SAME_AUDIT_RUN: Cannot compare a crawl run with itself".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("previous_run_id".to_string(), serde_json::json!(prev));
    payload.insert("current_run_id".to_string(), serde_json::json!(curr));
    if let Some(acd) = allow_cross_domain {
        payload.insert("allow_cross_domain".to_string(), serde_json::json!(acd));
    }
    state
        .send_command_async("compare_audit_runs", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn export_comparison(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    previous_run_id: String,
    current_run_id: String,
    format: String,
    output_path: Option<String>,
) -> Result<serde_json::Value, String> {
    let prev = previous_run_id.trim();
    let curr = current_run_id.trim();
    if prev.is_empty() || curr.is_empty() {
        return Err(
            "MISSING_FIELD: Both previous_run_id and current_run_id are required".to_string(),
        );
    }
    if prev == curr {
        return Err("SAME_AUDIT_RUN: Cannot compare a crawl run with itself".to_string());
    }
    let fmt = format.trim().to_lowercase();
    if fmt != "json" && fmt != "csv" && fmt != "pdf" {
        return Err(format!(
            "INVALID_PARAMETER: format must be 'json', 'csv', or 'pdf', got '{}'",
            format
        ));
    }
    let mut payload = serde_json::Map::new();
    payload.insert("previous_run_id".to_string(), serde_json::json!(prev));
    payload.insert("current_run_id".to_string(), serde_json::json!(curr));
    payload.insert("format".to_string(), serde_json::json!(fmt));
    if let Some(op) = output_path {
        let trimmed_op = op.trim();
        if !trimmed_op.is_empty() {
            payload.insert("output_path".to_string(), serde_json::json!(trimmed_op));
        }
    }
    state
        .send_command_async("export_comparison", payload, Duration::from_secs(45))
        .await
}

// ---------------------------------------------------------------------------
// Intelligence Suite IPC Commands (Phases 06-14)
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn discover_keywords(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    seed_keywords: Option<Vec<String>>,
    country: Option<String>,
    language: Option<String>,
    max_keywords: Option<u32>,
    persist: Option<bool>,
) -> Result<serde_json::Value, String> {
    let id = audit_run_id.trim();
    if id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(id));
    if let Some(seeds) = seed_keywords {
        payload.insert("seed_keywords".to_string(), serde_json::json!(seeds));
    }
    if let Some(cc) = country {
        let t = cc.trim();
        if !t.is_empty() {
            payload.insert("country".to_string(), serde_json::json!(t));
        }
    }
    if let Some(lc) = language {
        let t = lc.trim();
        if !t.is_empty() {
            payload.insert("language".to_string(), serde_json::json!(t));
        }
    }
    if let Some(mk) = max_keywords {
        payload.insert("max_keywords".to_string(), serde_json::json!(mk));
    }
    if let Some(p) = persist {
        payload.insert("persist".to_string(), serde_json::json!(p));
    }
    state
        .send_command_async("discover_keywords", payload, Duration::from_secs(60))
        .await
}

#[tauri::command]
pub async fn list_keywords(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    search: Option<String>,
    intent: Option<String>,
    origin: Option<String>,
    cluster: Option<String>,
    cannibalized_only: Option<bool>,
    limit: Option<u32>,
    offset: Option<u32>,
) -> Result<serde_json::Value, String> {
    let id = audit_run_id.trim();
    if id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(id));
    if let Some(s) = search {
        payload.insert("search".to_string(), serde_json::json!(s));
    }
    if let Some(i) = intent {
        payload.insert("intent".to_string(), serde_json::json!(i));
    }
    if let Some(o) = origin {
        payload.insert("origin".to_string(), serde_json::json!(o));
    }
    if let Some(c) = cluster {
        payload.insert("cluster".to_string(), serde_json::json!(c));
    }
    if let Some(co) = cannibalized_only {
        payload.insert("cannibalized_only".to_string(), serde_json::json!(co));
    }
    if let Some(l) = limit {
        payload.insert("limit".to_string(), serde_json::json!(l));
    }
    if let Some(off) = offset {
        payload.insert("offset".to_string(), serde_json::json!(off));
    }
    state
        .send_command_async("list_keywords", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn export_keywords(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    format: String,
    output_path: Option<String>,
) -> Result<serde_json::Value, String> {
    let id = audit_run_id.trim();
    if id.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let fmt = format.trim().to_lowercase();
    if fmt != "csv" && fmt != "json" && fmt != "xlsx" {
        return Err("INVALID_PARAMETER: format must be csv, json, or xlsx".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(id));
    payload.insert("format".to_string(), serde_json::json!(fmt));
    if let Some(op) = output_path {
        if !op.trim().is_empty() {
            payload.insert("output_path".to_string(), serde_json::json!(op.trim()));
        }
    }
    state
        .send_command_async("export_keywords", payload, Duration::from_secs(45))
        .await
}

#[tauri::command]
pub async fn import_keyword_metrics(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    records: Vec<serde_json::Value>,
    source: Option<String>,
    country: Option<String>,
    language: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    payload.insert("records".to_string(), serde_json::json!(records));
    if let Some(s) = source {
        payload.insert("source".to_string(), serde_json::json!(s));
    }
    if let Some(c) = country {
        payload.insert("country".to_string(), serde_json::json!(c));
    }
    if let Some(l) = language {
        payload.insert("language".to_string(), serde_json::json!(l));
    }
    state
        .send_command_async("import_keyword_metrics", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn import_serp_snapshots(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
    snapshots: Vec<serde_json::Value>,
    audit_run_id: Option<String>,
    source: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    payload.insert("snapshots".to_string(), serde_json::json!(snapshots));
    if let Some(aid) = audit_run_id {
        payload.insert("audit_run_id".to_string(), serde_json::json!(aid));
    }
    if let Some(s) = source {
        payload.insert("source".to_string(), serde_json::json!(s));
    }
    state
        .send_command_async("import_serp_snapshots", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn analyze_serp(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
    target_domain: String,
    keyword: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    payload.insert(
        "target_domain".to_string(),
        serde_json::json!(target_domain.trim()),
    );
    if let Some(kw) = keyword {
        if !kw.trim().is_empty() {
            payload.insert("keyword".to_string(), serde_json::json!(kw.trim()));
        }
    }
    state
        .send_command_async("analyze_serp", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn compute_organic_visibility(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    target_domain: String,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    payload.insert(
        "target_domain".to_string(),
        serde_json::json!(target_domain.trim()),
    );
    state
        .send_command_async(
            "compute_organic_visibility",
            payload,
            Duration::from_secs(30),
        )
        .await
}

#[tauri::command]
pub async fn add_competitor(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
    domain: String,
    audit_run_id: Option<String>,
    source: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    payload.insert("domain".to_string(), serde_json::json!(domain.trim()));
    if let Some(aid) = audit_run_id {
        payload.insert("audit_run_id".to_string(), serde_json::json!(aid));
    }
    if let Some(s) = source {
        payload.insert("source".to_string(), serde_json::json!(s));
    }
    state
        .send_command_async("add_competitor", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn analyze_competitors(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
    audit_run_id: String,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    state
        .send_command_async("analyze_competitors", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn analyze_keyword_gap(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
    audit_run_id: String,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    state
        .send_command_async("analyze_keyword_gap", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn import_backlinks(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
    records: Vec<serde_json::Value>,
    source: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    payload.insert("records".to_string(), serde_json::json!(records));
    if let Some(s) = source {
        payload.insert("source".to_string(), serde_json::json!(s));
    }
    state
        .send_command_async("import_backlinks", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn analyze_backlinks(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    project_id: String,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "project_id".to_string(),
        serde_json::json!(project_id.trim()),
    );
    state
        .send_command_async("analyze_backlinks", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn build_seo_strategy(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    state
        .send_command_async("build_seo_strategy", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn optimize_page_content(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    page_id: i64,
    target_keyword: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    payload.insert("page_id".to_string(), serde_json::json!(page_id));
    if let Some(kw) = target_keyword {
        if !kw.trim().is_empty() {
            payload.insert("target_keyword".to_string(), serde_json::json!(kw.trim()));
        }
    }
    state
        .send_command_async("optimize_page_content", payload, Duration::from_secs(30))
        .await
}

#[tauri::command]
pub async fn check_ollama_status(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    base_url: Option<String>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    if let Some(url) = base_url {
        payload.insert("base_url".to_string(), serde_json::json!(url));
    }
    state
        .send_command_async("check_ollama_status", payload, Duration::from_secs(10))
        .await
}

#[tauri::command]
pub async fn extract_page_keywords(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
    page_id: i64,
    max_keywords: Option<u32>,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert(
        "audit_run_id".to_string(),
        serde_json::json!(audit_run_id.trim()),
    );
    payload.insert("page_id".to_string(), serde_json::json!(page_id));
    if let Some(mk) = max_keywords {
        payload.insert("max_keywords".to_string(), serde_json::json!(mk));
    }
    state
        .send_command_async("extract_page_keywords", payload, Duration::from_secs(30))
        .await
}

const ALLOWED_V2_ACTIONS: &[&str] = &[
    "generate_xml_sitemap",
    "detect_near_duplicates",
    "compute_segmentation",
    "analyze_semantic_clusters",
    "audit_spelling",
    "export_looker_dataset",
    "run_custom_extraction",
    "execute_custom_js",
    "list_schedules",
    "add_schedule",
    "remove_schedule",
    "toggle_schedule",
    "get_integrations_settings",
    "save_integrations_settings",
    "disconnect_google",
    "ai_provider_status",
    "ai_generate",
    "google_status",
    "google_pagespeed",
    "google_gsc_query",
    "google_ga4_query",
    "send_notification_test",
    "get_sitebulb_parity_diagnostics",
];

#[tauri::command]
pub async fn v2_engine_action(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    action: String,
    payload: Option<serde_json::Value>,
) -> Result<serde_json::Value, String> {
    let Some(&static_action) = ALLOWED_V2_ACTIONS.iter().find(|&&a| a == action.trim()) else {
        return Err(format!(
            "UNKNOWN_ACTION: Unsupported v2 action '{}'",
            action.trim()
        ));
    };
    let map = match payload {
        Some(serde_json::Value::Object(m)) => m,
        Some(_) => return Err("INVALID_COMMAND: payload must be a JSON object".to_string()),
        None => serde_json::Map::new(),
    };
    state
        .send_command_async(static_action, map, Duration::from_secs(60))
        .await
}

pub fn build_delete_audit_run_payload(
    audit_run_id: &str,
) -> Result<serde_json::Map<String, serde_json::Value>, String> {
    let trimmed = audit_run_id.trim();
    if trimmed.is_empty() {
        return Err("MISSING_FIELD: audit_run_id cannot be empty".to_string());
    }
    let mut payload = serde_json::Map::new();
    payload.insert("audit_run_id".to_string(), serde_json::json!(trimmed));
    Ok(payload)
}

#[tauri::command]
pub async fn delete_audit_run(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
    audit_run_id: String,
) -> Result<serde_json::Value, String> {
    let payload = build_delete_audit_run_payload(&audit_run_id)?;
    state
        .send_command_async("delete_audit_run", payload, Duration::from_secs(15))
        .await
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_resolve_engine_command() {
        let (exe, args, working_dir) =
            resolve_engine_command().expect("Failed to resolve engine command");
        assert!(exe.exists() || exe.to_string_lossy().contains("python"));
        assert_eq!(args, vec!["-u", "-m", "engine.desktop_bridge"]);
        assert!(
            working_dir
                .join("engine")
                .join("desktop_bridge.py")
                .exists()
        );
    }

    #[cfg(windows)]
    #[test]
    fn test_win_job_creation() {
        let job = win_job::JobObject::create().expect("Failed to create Win32 JobObject");
        assert!(!job.handle.is_null());
    }

    #[test]
    fn test_command_serialization() {
        let mut map = serde_json::Map::new();
        map.insert("action".to_string(), serde_json::json!("init"));
        map.insert("request_id".to_string(), serde_json::json!("req-test-1"));
        map.insert("db_path".to_string(), serde_json::json!("test.db"));

        let serialized = serde_json::to_string(&map).unwrap() + "\n";
        assert!(serialized.ends_with('\n'));
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "init");
        assert_eq!(parsed["request_id"], "req-test-1");
    }

    #[test]
    fn test_progress_event_does_not_consume_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-prog-1".to_string(), tx);

        let progress_event = serde_json::json!({
            "type": "progress",
            "request_id": "req-prog-1",
            "audit_run_id": "run-123",
            "crawled_count": 5
        });

        assert!(!is_synchronous_reply(&progress_event));
        let resolved = try_resolve_pending_reply(&progress_event, &replies);
        assert!(!resolved);
        assert!(rx.try_recv().is_err());
        assert!(replies.lock().unwrap().contains_key("req-prog-1"));
    }

    #[test]
    fn test_analysis_progress_event_does_not_consume_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-ap-1".to_string(), tx);

        let ap_event = serde_json::json!({
            "type": "analysis_progress",
            "request_id": "req-ap-1",
            "rule": "broken_links",
            "issues_count": 2
        });

        assert!(!is_synchronous_reply(&ap_event));
        let resolved = try_resolve_pending_reply(&ap_event, &replies);
        assert!(!resolved);
        assert!(rx.try_recv().is_err());
        assert!(replies.lock().unwrap().contains_key("req-ap-1"));
    }

    #[test]
    fn test_ack_event_correctly_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-ack-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-ack-1",
            "action": "start_audit",
            "status": "starting"
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected event on channel");
        assert_eq!(received["status"], "starting");
        assert_eq!(received["action"], "start_audit");
        assert!(!replies.lock().unwrap().contains_key("req-ack-1"));
    }

    #[test]
    fn test_finished_event_correctly_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-fin-1".to_string(), tx);

        let finished_event = serde_json::json!({
            "type": "finished",
            "request_id": "req-fin-1",
            "audit_run_id": "run-456",
            "status": "completed",
            "pages_crawled": 10
        });

        assert!(is_synchronous_reply(&finished_event));
        let resolved = try_resolve_pending_reply(&finished_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected event on channel");
        assert_eq!(received["status"], "completed");
        assert_eq!(received["pages_crawled"], 10);
        assert!(!replies.lock().unwrap().contains_key("req-fin-1"));
    }

    #[test]
    fn test_error_event_correctly_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-err-1".to_string(), tx);

        let error_event = serde_json::json!({
            "type": "error",
            "request_id": "req-err-1",
            "error_code": "ALREADY_RUNNING",
            "message": "Audit is currently active"
        });

        assert!(is_synchronous_reply(&error_event));
        let resolved = try_resolve_pending_reply(&error_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected event on channel");
        assert_eq!(received["error_code"], "ALREADY_RUNNING");
        assert!(!replies.lock().unwrap().contains_key("req-err-1"));
    }

    #[test]
    fn test_resolve_db_path() {
        let mock_default = || {
            Ok(PathBuf::from(
                r"C:\Users\test\AppData\Local\com.seoaudit.desktop\seo_audit.db",
            ))
        };

        // Case 1: None falls back to default
        let default_path = EngineSupervisor::resolve_db_path_with_resolver(None, mock_default)
            .expect("Failed to resolve default db path");
        assert!(default_path.ends_with("seo_audit.db"));
        assert!(default_path.contains("com.seoaudit.desktop"));

        // Case 2: Custom path override is preserved
        let custom_path =
            EngineSupervisor::resolve_db_path_with_resolver(Some("my_custom.db"), mock_default)
                .expect("Failed to resolve custom db path");
        assert_eq!(custom_path, "my_custom.db");

        // Case 3: Empty or whitespace string falls back to default
        let empty_override =
            EngineSupervisor::resolve_db_path_with_resolver(Some("   "), mock_default)
                .expect("Failed to resolve fallback db path");
        assert_eq!(empty_override, default_path);
    }

    #[test]
    fn test_list_projects_payload_serialization() {
        // Without limit & offset
        let empty_payload = build_list_projects_payload(None, None);
        assert!(empty_payload.is_empty());

        // With limit & offset
        let payload = build_list_projects_payload(Some(25), Some(50));
        assert_eq!(payload.get("limit"), Some(&serde_json::json!(25)));
        assert_eq!(payload.get("offset"), Some(&serde_json::json!(50)));

        // Complete command serialization
        let mut cmd = payload;
        cmd.insert("action".to_string(), serde_json::json!("list_projects"));
        cmd.insert("request_id".to_string(), serde_json::json!("req-lp-test"));
        let serialized = serde_json::to_string(&cmd).unwrap() + "\n";
        assert!(serialized.ends_with('\n'));
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "list_projects");
        assert_eq!(parsed["limit"], 25);
        assert_eq!(parsed["offset"], 50);
    }

    #[test]
    fn test_list_audit_runs_payload_serialization() {
        // Without optional parameters
        let empty_payload = build_list_audit_runs_payload(None, None, None);
        assert!(empty_payload.is_empty());

        // With project_id, limit, and offset
        let payload =
            build_list_audit_runs_payload(Some("proj-abc-123".to_string()), Some(10), Some(0));
        assert_eq!(
            payload.get("project_id"),
            Some(&serde_json::json!("proj-abc-123"))
        );
        assert_eq!(payload.get("limit"), Some(&serde_json::json!(10)));
        assert_eq!(payload.get("offset"), Some(&serde_json::json!(0)));

        // Complete command serialization
        let mut cmd = payload;
        cmd.insert("action".to_string(), serde_json::json!("list_audit_runs"));
        cmd.insert("request_id".to_string(), serde_json::json!("req-lar-test"));
        let serialized = serde_json::to_string(&cmd).unwrap() + "\n";
        assert!(serialized.ends_with('\n'));
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "list_audit_runs");
        assert_eq!(parsed["project_id"], "proj-abc-123");
        assert_eq!(parsed["limit"], 10);
        assert_eq!(parsed["offset"], 0);
    }

    #[test]
    fn test_list_audit_runs_pagination_payload_variations() {
        // All projects with pagination
        let payload = build_list_audit_runs_payload(None, Some(25), Some(50));
        assert!(!payload.contains_key("project_id"));
        assert_eq!(payload.get("limit"), Some(&serde_json::json!(25)));
        assert_eq!(payload.get("offset"), Some(&serde_json::json!(50)));

        // Pagination with offset 0 and limit 50
        let payload2 = build_list_audit_runs_payload(Some("p-99".to_string()), Some(50), Some(0));
        assert_eq!(payload2.get("project_id"), Some(&serde_json::json!("p-99")));
        assert_eq!(payload2.get("limit"), Some(&serde_json::json!(50)));
        assert_eq!(payload2.get("offset"), Some(&serde_json::json!(0)));

        // Unlimited mode with limit 0 (Site Audit selector)
        let payload3 = build_list_audit_runs_payload(None, Some(0), Some(0));
        assert!(!payload3.contains_key("project_id"));
        assert_eq!(payload3.get("limit"), Some(&serde_json::json!(0)));
        assert_eq!(payload3.get("offset"), Some(&serde_json::json!(0)));
    }

    #[test]
    fn test_list_audit_runs_reply_with_total_resolution() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies
            .lock()
            .unwrap()
            .insert("req-lar-total".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-lar-total",
            "action": "list_audit_runs",
            "status": "ok",
            "data": {
                "audit_runs": [{"id": "run-1"}],
                "count": 1,
                "total": 17,
                "limit": 10,
                "offset": 0
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        assert!(try_resolve_pending_reply(&ack_event, &replies));
        let reply = rx.try_recv().expect("Expected response");
        assert_eq!(reply["data"]["total"], 17);
        assert_eq!(reply["data"]["count"], 1);
        assert_eq!(reply["data"]["limit"], 10);
        assert_eq!(reply["data"]["offset"], 0);
    }

    #[test]
    fn test_get_audit_details_payload_validation() {
        // Valid audit_run_id
        let payload =
            build_get_audit_details_payload("run-xyz-789").expect("Expected valid payload");
        assert_eq!(
            payload.get("audit_run_id"),
            Some(&serde_json::json!("run-xyz-789"))
        );

        // Whitespace trimmed
        let trimmed_payload = build_get_audit_details_payload("  run-padded  ")
            .expect("Expected valid payload with trimmed id");
        assert_eq!(
            trimmed_payload.get("audit_run_id"),
            Some(&serde_json::json!("run-padded"))
        );

        // Empty audit_run_id rejected
        let empty_err =
            build_get_audit_details_payload("").expect_err("Expected error for empty audit_run_id");
        assert!(empty_err.contains("MISSING_FIELD"));

        // Whitespace-only audit_run_id rejected
        let ws_err = build_get_audit_details_payload("   ")
            .expect_err("Expected error for whitespace-only audit_run_id");
        assert!(ws_err.contains("MISSING_FIELD"));
    }

    #[test]
    fn test_query_ack_event_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-lp-42".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-lp-42",
            "action": "list_projects",
            "status": "ok",
            "data": {
                "projects": [
                    {
                        "id": "p-1",
                        "name": "Alpha",
                        "domain": "alpha.com",
                        "audit_count": 2
                    }
                ],
                "count": 1
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["action"], "list_projects");
        assert_eq!(received["data"]["count"], 1);
        assert_eq!(received["data"]["projects"][0]["name"], "Alpha");
        assert!(!replies.lock().unwrap().contains_key("req-lp-42"));
    }

    #[test]
    fn test_query_audit_details_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-gad-99".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-gad-99",
            "action": "get_audit_details",
            "status": "ok",
            "audit_run_id": "run-details-1",
            "data": {
                "audit_run": {
                    "id": "run-details-1",
                    "status": "completed"
                },
                "pages_count": 15,
                "issues_count": {
                    "total": 4,
                    "by_severity": {
                        "critical": 1,
                        "warning": 2,
                        "info": 1
                    }
                }
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["audit_run_id"], "run-details-1");
        assert_eq!(received["data"]["pages_count"], 15);
        assert_eq!(received["data"]["issues_count"]["total"], 4);
        assert!(!replies.lock().unwrap().contains_key("req-gad-99"));
    }

    #[test]
    fn test_query_error_response_propagation() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies
            .lock()
            .unwrap()
            .insert("req-err-audit".to_string(), tx);

        let error_event = serde_json::json!({
            "type": "error",
            "request_id": "req-err-audit",
            "error_code": "AUDIT_NOT_FOUND",
            "message": "Audit run 'run-nonexistent' not found.",
            "audit_run_id": "run-nonexistent"
        });

        assert!(is_synchronous_reply(&error_event));
        let resolved = try_resolve_pending_reply(&error_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["type"], "error");
        assert_eq!(received["error_code"], "AUDIT_NOT_FOUND");
        assert_eq!(
            received["message"],
            "Audit run 'run-nonexistent' not found."
        );
        assert!(!replies.lock().unwrap().contains_key("req-err-audit"));
    }

    #[test]
    fn test_query_not_initialized_error_propagation() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies
            .lock()
            .unwrap()
            .insert("req-not-init".to_string(), tx);

        let error_event = serde_json::json!({
            "type": "error",
            "request_id": "req-not-init",
            "error_code": "NOT_INITIALIZED",
            "message": "Database not initialized. Call init first."
        });

        assert!(is_synchronous_reply(&error_event));
        let resolved = try_resolve_pending_reply(&error_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["type"], "error");
        assert_eq!(received["error_code"], "NOT_INITIALIZED");
        assert!(!replies.lock().unwrap().contains_key("req-not-init"));
    }

    #[test]
    fn test_request_id_correlation_multiple_queries() {
        let replies = Mutex::new(HashMap::new());
        let (tx1, rx1) = channel();
        let (tx2, rx2) = channel();
        let (tx3, rx3) = channel();

        {
            let mut map = replies.lock().unwrap();
            map.insert("req-lp-corr".to_string(), tx1);
            map.insert("req-lar-corr".to_string(), tx2);
            map.insert("req-gad-corr".to_string(), tx3);
        }

        // Deliver responses out of order
        let ev3 = serde_json::json!({
            "type": "ack",
            "request_id": "req-gad-corr",
            "action": "get_audit_details",
            "status": "ok",
            "data": { "id": "3" }
        });
        let ev1 = serde_json::json!({
            "type": "ack",
            "request_id": "req-lp-corr",
            "action": "list_projects",
            "status": "ok",
            "data": { "id": "1" }
        });
        let ev2 = serde_json::json!({
            "type": "ack",
            "request_id": "req-lar-corr",
            "action": "list_audit_runs",
            "status": "ok",
            "data": { "id": "2" }
        });

        assert!(try_resolve_pending_reply(&ev3, &replies));
        assert!(try_resolve_pending_reply(&ev1, &replies));
        assert!(try_resolve_pending_reply(&ev2, &replies));

        assert_eq!(rx1.try_recv().unwrap()["data"]["id"], "1");
        assert_eq!(rx2.try_recv().unwrap()["data"]["id"], "2");
        assert_eq!(rx3.try_recv().unwrap()["data"]["id"], "3");
        assert!(replies.lock().unwrap().is_empty());
    }

    #[test]
    fn test_build_generate_report_payload_client() {
        let payload =
            build_generate_report_payload("audit-run-123", Some("client"), Some("/tmp/out.pdf"))
                .expect("Expected payload to succeed");
        assert_eq!(payload["audit_run_id"], "audit-run-123");
        assert_eq!(payload["report_type"], "client");
        assert_eq!(payload["output_path"], "/tmp/out.pdf");
    }

    #[test]
    fn test_build_generate_report_payload_developer() {
        let payload = build_generate_report_payload("audit-run-456", Some("developer"), None)
            .expect("Expected payload to succeed");
        assert_eq!(payload["audit_run_id"], "audit-run-456");
        assert_eq!(payload["report_type"], "developer");
        assert!(!payload.contains_key("output_path"));
    }

    #[test]
    fn test_build_generate_report_payload_case_insensitivity() {
        let payload = build_generate_report_payload(
            "audit-run-789",
            Some("  CLIENT  "),
            Some("  /tmp/c.pdf  "),
        )
        .expect("Expected payload to succeed");
        assert_eq!(payload["audit_run_id"], "audit-run-789");
        assert_eq!(payload["report_type"], "client");
        assert_eq!(payload["output_path"], "/tmp/c.pdf");
    }

    #[test]
    fn test_build_generate_report_payload_omitted_type() {
        let payload = build_generate_report_payload("audit-run-999", None, None)
            .expect("Expected payload to succeed");
        assert_eq!(payload["audit_run_id"], "audit-run-999");
        assert!(!payload.contains_key("report_type"));
        assert!(!payload.contains_key("output_path"));
    }

    #[test]
    fn test_build_generate_report_payload_empty_audit_id() {
        let err1 = build_generate_report_payload("", Some("client"), None)
            .expect_err("Expected empty audit_run_id to fail");
        assert!(err1.contains("MISSING_FIELD"));

        let err2 = build_generate_report_payload("   ", Some("client"), None)
            .expect_err("Expected whitespace audit_run_id to fail");
        assert!(err2.contains("MISSING_FIELD"));
    }

    #[test]
    fn test_build_generate_report_payload_invalid_type() {
        let err = build_generate_report_payload("audit-run-1", Some("unsupported_format"), None)
            .expect_err("Expected invalid report_type to fail");
        assert!(err.contains("INVALID_PARAMETER"));
    }

    #[test]
    fn test_validate_report_file_path_empty() {
        let err1 = validate_report_file_path("").expect_err("Expected empty path to fail");
        assert!(err1.contains("INVALID_PATH"));

        let err2 = validate_report_file_path("   ").expect_err("Expected whitespace path to fail");
        assert!(err2.contains("INVALID_PATH"));
    }

    #[test]
    fn test_validate_report_file_path_nonexistent() {
        let err = validate_report_file_path("C:\\nonexistent_dir_12345\\report.pdf")
            .expect_err("Expected nonexistent path to fail");
        assert!(err.contains("FILE_NOT_FOUND"));
    }

    #[test]
    fn test_validate_report_file_path_directory_not_file() {
        let temp_dir = std::env::temp_dir();
        let err = validate_report_file_path(temp_dir.to_str().unwrap())
            .expect_err("Expected directory path to fail");
        assert!(err.contains("NOT_A_FILE"));
    }

    #[test]
    fn test_validate_report_file_path_valid_file() {
        let temp_dir = std::env::temp_dir();
        let test_file = temp_dir.join("test_report_validation_12345.pdf");
        std::fs::write(&test_file, b"%PDF-1.4 mock").expect("Failed to write mock test PDF");

        let validated = validate_report_file_path(test_file.to_str().unwrap())
            .expect("Expected existing file to succeed");
        assert_eq!(validated, test_file);

        let _ = std::fs::remove_file(test_file);
    }

    #[test]
    fn test_generate_report_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies
            .lock()
            .unwrap()
            .insert("req-rep-ack".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-rep-ack",
            "action": "generate_report",
            "status": "generating",
            "audit_run_id": "audit-rep-1"
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "generating");
        assert_eq!(received["audit_run_id"], "audit-rep-1");
        assert!(!replies.lock().unwrap().contains_key("req-rep-ack"));
    }

    #[test]
    fn test_list_pages_payload_construction_and_defaults() {
        // Minimal payload with required audit_run_id only
        let minimal = build_list_pages_payload("run-123", None, None, None, None)
            .expect("Expected valid payload");
        assert_eq!(
            minimal.get("audit_run_id"),
            Some(&serde_json::json!("run-123"))
        );
        assert!(!minimal.contains_key("limit"));
        assert!(!minimal.contains_key("offset"));
        assert!(!minimal.contains_key("status_code"));
        assert!(!minimal.contains_key("search"));

        // Full payload with all options
        let full = build_list_pages_payload(
            "  run-456  ",
            Some(25),
            Some(10),
            Some(404),
            Some("  blog/article  "),
        )
        .expect("Expected valid full payload");
        assert_eq!(
            full.get("audit_run_id"),
            Some(&serde_json::json!("run-456"))
        );
        assert_eq!(full.get("limit"), Some(&serde_json::json!(25)));
        assert_eq!(full.get("offset"), Some(&serde_json::json!(10)));
        assert_eq!(full.get("status_code"), Some(&serde_json::json!(404)));
        assert_eq!(full.get("search"), Some(&serde_json::json!("blog/article")));

        // Empty search is omitted
        let empty_search = build_list_pages_payload("run-789", None, None, None, Some("   "))
            .expect("Expected valid payload with empty search omitted");
        assert!(!empty_search.contains_key("search"));

        // Empty and whitespace audit_run_id rejected
        let err_empty = build_list_pages_payload("", None, None, None, None)
            .expect_err("Expected error for empty audit_run_id");
        assert!(err_empty.contains("MISSING_FIELD"));

        let err_ws = build_list_pages_payload("   ", None, None, None, None)
            .expect_err("Expected error for whitespace audit_run_id");
        assert!(err_ws.contains("MISSING_FIELD"));

        // Complete command serialization
        let mut cmd = full;
        cmd.insert("action".to_string(), serde_json::json!("list_pages"));
        cmd.insert("request_id".to_string(), serde_json::json!("req-lp-test"));
        let serialized = serde_json::to_string(&cmd).unwrap() + "\n";
        assert!(serialized.ends_with('\n'));
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "list_pages");
        assert_eq!(parsed["audit_run_id"], "run-456");
        assert_eq!(parsed["status_code"], 404);
        assert_eq!(parsed["limit"], 25);
        assert_eq!(parsed["offset"], 10);
    }

    #[test]
    fn test_list_issues_payload_construction_and_validation() {
        // Minimal payload with required audit_run_id only
        let minimal = build_list_issues_payload("run-iss-1", None, None, None, None, None)
            .expect("Expected valid payload");
        assert_eq!(
            minimal.get("audit_run_id"),
            Some(&serde_json::json!("run-iss-1"))
        );
        assert!(!minimal.contains_key("limit"));
        assert!(!minimal.contains_key("offset"));
        assert!(!minimal.contains_key("category"));
        assert!(!minimal.contains_key("severity"));
        assert!(!minimal.contains_key("page_id"));

        // Full payload with all options
        let full = build_list_issues_payload(
            "run-iss-2",
            Some(100),
            Some(20),
            Some("  content  "),
            Some("  critical  "),
            Some(15),
        )
        .expect("Expected valid full payload");
        assert_eq!(
            full.get("audit_run_id"),
            Some(&serde_json::json!("run-iss-2"))
        );
        assert_eq!(full.get("limit"), Some(&serde_json::json!(100)));
        assert_eq!(full.get("offset"), Some(&serde_json::json!(20)));
        assert_eq!(full.get("category"), Some(&serde_json::json!("content")));
        assert_eq!(full.get("severity"), Some(&serde_json::json!("critical")));
        assert_eq!(full.get("page_id"), Some(&serde_json::json!(15)));

        // Empty category/severity strings or "all" are omitted
        let empty_filters =
            build_list_issues_payload("run-iss-3", None, None, Some("   "), Some("   "), None)
                .expect("Expected valid payload with empty filters omitted");
        assert!(!empty_filters.contains_key("category"));
        assert!(!empty_filters.contains_key("severity"));

        let all_filters =
            build_list_issues_payload("run-iss-3b", None, None, Some("All"), Some("ALL"), None)
                .expect("Expected valid payload with 'all' filters omitted");
        assert!(!all_filters.contains_key("category"));
        assert!(!all_filters.contains_key("severity"));

        // Non-positive page_id rejected
        let err_zero = build_list_issues_payload("run-iss-4", None, None, None, None, Some(0))
            .expect_err("Expected error for page_id = 0");
        assert!(err_zero.contains("INVALID_PARAMETER"));

        let err_neg = build_list_issues_payload("run-iss-5", None, None, None, None, Some(-5))
            .expect_err("Expected error for negative page_id");
        assert!(err_neg.contains("INVALID_PARAMETER"));

        // Empty audit_run_id rejected
        let err_empty = build_list_issues_payload("", None, None, None, None, None)
            .expect_err("Expected error for empty audit_run_id");
        assert!(err_empty.contains("MISSING_FIELD"));

        // Complete command serialization
        let mut cmd = full;
        cmd.insert("action".to_string(), serde_json::json!("list_issues"));
        cmd.insert("request_id".to_string(), serde_json::json!("req-li-test"));
        let serialized = serde_json::to_string(&cmd).unwrap() + "\n";
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "list_issues");
        assert_eq!(parsed["category"], "content");
        assert_eq!(parsed["page_id"], 15);
    }

    #[test]
    fn test_get_page_details_payload_construction_and_validation() {
        // Valid payload
        let payload = build_get_page_details_payload("  run-details-1  ", 42)
            .expect("Expected valid payload");
        assert_eq!(
            payload.get("audit_run_id"),
            Some(&serde_json::json!("run-details-1"))
        );
        assert_eq!(payload.get("page_id"), Some(&serde_json::json!(42)));

        // Non-positive page_id rejected
        let err_zero =
            build_get_page_details_payload("run-1", 0).expect_err("Expected error for page_id = 0");
        assert!(err_zero.contains("INVALID_PARAMETER"));

        let err_neg = build_get_page_details_payload("run-1", -1)
            .expect_err("Expected error for negative page_id");
        assert!(err_neg.contains("INVALID_PARAMETER"));

        // Empty audit_run_id rejected
        let err_empty = build_get_page_details_payload("", 10)
            .expect_err("Expected error for empty audit_run_id");
        assert!(err_empty.contains("MISSING_FIELD"));

        let err_ws = build_get_page_details_payload("   ", 10)
            .expect_err("Expected error for whitespace audit_run_id");
        assert!(err_ws.contains("MISSING_FIELD"));

        // Complete command serialization
        let mut cmd = payload;
        cmd.insert("action".to_string(), serde_json::json!("get_page_details"));
        cmd.insert("request_id".to_string(), serde_json::json!("req-gpd-test"));
        let serialized = serde_json::to_string(&cmd).unwrap() + "\n";
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "get_page_details");
        assert_eq!(parsed["audit_run_id"], "run-details-1");
        assert_eq!(parsed["page_id"], 42);
    }

    #[test]
    fn test_query_list_pages_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-lpg-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-lpg-1",
            "action": "list_pages",
            "status": "ok",
            "audit_run_id": "run-lpg-1",
            "data": {
                "audit_run_id": "run-lpg-1",
                "pages": [
                    {
                        "id": 1,
                        "url": "https://example.com/",
                        "status_code": 200,
                        "depth": 0
                    }
                ],
                "total": 1,
                "limit": 50,
                "offset": 0
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["action"], "list_pages");
        assert_eq!(received["data"]["total"], 1);
        assert_eq!(received["data"]["pages"][0]["status_code"], 200);
        assert!(!replies.lock().unwrap().contains_key("req-lpg-1"));
    }

    #[test]
    fn test_query_list_issues_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-lis-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-lis-1",
            "action": "list_issues",
            "status": "ok",
            "audit_run_id": "run-lis-1",
            "data": {
                "audit_run_id": "run-lis-1",
                "issues": [
                    {
                        "id": 101,
                        "code": "h1_missing",
                        "category": "content",
                        "severity": "warning"
                    }
                ],
                "total": 1,
                "limit": 50,
                "offset": 0
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["action"], "list_issues");
        assert_eq!(received["data"]["issues"][0]["code"], "h1_missing");
        assert!(!replies.lock().unwrap().contains_key("req-lis-1"));
    }

    #[test]
    fn test_query_get_page_details_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-gpd-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-gpd-1",
            "action": "get_page_details",
            "status": "ok",
            "audit_run_id": "run-gpd-1",
            "data": {
                "audit_run_id": "run-gpd-1",
                "page_id": 7,
                "page": {
                    "id": 7,
                    "url": "https://example.com/details",
                    "status_code": 200
                },
                "seo_metadata": {
                    "title": "Page Details",
                    "word_count": 320
                },
                "issues": [],
                "inlinks_count": 3,
                "outlinks_count": 5,
                "links_count": {
                    "inlinks": 3,
                    "outlinks": 5
                }
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["action"], "get_page_details");
        assert_eq!(received["data"]["page_id"], 7);
        assert_eq!(received["data"]["seo_metadata"]["title"], "Page Details");
        assert_eq!(received["data"]["inlinks_count"], 3);
        assert_eq!(received["data"]["outlinks_count"], 5);
        assert!(!replies.lock().unwrap().contains_key("req-gpd-1"));
    }

    #[test]
    fn test_query_page_not_found_error_propagation() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-pnf".to_string(), tx);

        let error_event = serde_json::json!({
            "type": "error",
            "request_id": "req-pnf",
            "error_code": "PAGE_NOT_FOUND",
            "message": "Page '999' not found.",
            "audit_run_id": "run-1"
        });

        assert!(is_synchronous_reply(&error_event));
        let resolved = try_resolve_pending_reply(&error_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["type"], "error");
        assert_eq!(received["error_code"], "PAGE_NOT_FOUND");
        assert_eq!(received["message"], "Page '999' not found.");
        assert!(!replies.lock().unwrap().contains_key("req-pnf"));
    }

    #[test]
    fn test_list_links_payload_construction_and_validation() {
        // 1. Minimal payload with required audit_run_id only
        let minimal = build_list_links_payload(
            "run-llk-1",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        )
        .expect("Expected valid payload");
        assert_eq!(
            minimal.get("audit_run_id"),
            Some(&serde_json::json!("run-llk-1"))
        );
        assert!(!minimal.contains_key("limit"));
        assert!(!minimal.contains_key("offset"));
        assert!(!minimal.contains_key("source_page_id"));
        assert!(!minimal.contains_key("target_page_id"));
        assert!(!minimal.contains_key("is_internal"));
        assert!(!minimal.contains_key("is_nofollow"));
        assert!(!minimal.contains_key("is_sponsored"));
        assert!(!minimal.contains_key("is_ugc"));
        assert!(!minimal.contains_key("search"));

        // 2. Full payload with all options (testing false values preserved)
        let full = build_list_links_payload(
            "  run-llk-2  ",
            Some(25),
            Some(10),
            Some(3),
            Some(8),
            Some(true),
            Some(false),
            Some(true),
            Some(false),
            Some("  anchor keyword  "),
        )
        .expect("Expected valid full payload");
        assert_eq!(
            full.get("audit_run_id"),
            Some(&serde_json::json!("run-llk-2"))
        );
        assert_eq!(full.get("limit"), Some(&serde_json::json!(25)));
        assert_eq!(full.get("offset"), Some(&serde_json::json!(10)));
        assert_eq!(full.get("source_page_id"), Some(&serde_json::json!(3)));
        assert_eq!(full.get("target_page_id"), Some(&serde_json::json!(8)));
        assert_eq!(full.get("is_internal"), Some(&serde_json::json!(true)));
        assert_eq!(full.get("is_nofollow"), Some(&serde_json::json!(false)));
        assert_eq!(full.get("is_sponsored"), Some(&serde_json::json!(true)));
        assert_eq!(full.get("is_ugc"), Some(&serde_json::json!(false)));
        assert_eq!(
            full.get("search"),
            Some(&serde_json::json!("anchor keyword"))
        );

        // 3. Empty/whitespace search is omitted
        let empty_search = build_list_links_payload(
            "run-llk-3",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            Some("   "),
        )
        .expect("Expected valid payload with empty search omitted");
        assert!(!empty_search.contains_key("search"));

        // 4. Non-positive source_page_id rejected
        let err_src_zero = build_list_links_payload(
            "run-llk-4",
            None,
            None,
            Some(0),
            None,
            None,
            None,
            None,
            None,
            None,
        )
        .expect_err("Expected error for source_page_id = 0");
        assert!(err_src_zero.contains("INVALID_PARAMETER"));

        let err_src_neg = build_list_links_payload(
            "run-llk-5",
            None,
            None,
            Some(-1),
            None,
            None,
            None,
            None,
            None,
            None,
        )
        .expect_err("Expected error for negative source_page_id");
        assert!(err_src_neg.contains("INVALID_PARAMETER"));

        // 5. Non-positive target_page_id rejected
        let err_tgt_zero = build_list_links_payload(
            "run-llk-6",
            None,
            None,
            None,
            Some(0),
            None,
            None,
            None,
            None,
            None,
        )
        .expect_err("Expected error for target_page_id = 0");
        assert!(err_tgt_zero.contains("INVALID_PARAMETER"));

        let err_tgt_neg = build_list_links_payload(
            "run-llk-7",
            None,
            None,
            None,
            Some(-2),
            None,
            None,
            None,
            None,
            None,
        )
        .expect_err("Expected error for negative target_page_id");
        assert!(err_tgt_neg.contains("INVALID_PARAMETER"));

        // 6. Empty / whitespace audit_run_id rejected
        let err_empty =
            build_list_links_payload("", None, None, None, None, None, None, None, None, None)
                .expect_err("Expected error for empty audit_run_id");
        assert!(err_empty.contains("MISSING_FIELD"));

        let err_ws =
            build_list_links_payload("   ", None, None, None, None, None, None, None, None, None)
                .expect_err("Expected error for whitespace audit_run_id");
        assert!(err_ws.contains("MISSING_FIELD"));

        // 7. Complete command serialization check
        let mut cmd = full;
        cmd.insert("action".to_string(), serde_json::json!("list_links"));
        cmd.insert("request_id".to_string(), serde_json::json!("req-llk-test"));
        let serialized = serde_json::to_string(&cmd).unwrap() + "\n";
        assert!(serialized.ends_with('\n'));
        let parsed: serde_json::Value = serde_json::from_str(&serialized).unwrap();
        assert_eq!(parsed["action"], "list_links");
        assert_eq!(parsed["audit_run_id"], "run-llk-2");
        assert_eq!(parsed["source_page_id"], 3);
        assert_eq!(parsed["target_page_id"], 8);
        assert_eq!(parsed["is_internal"], true);
        assert_eq!(parsed["is_nofollow"], false);
        assert_eq!(parsed["is_sponsored"], true);
        assert_eq!(parsed["is_ugc"], false);
        assert_eq!(parsed["search"], "anchor keyword");
    }

    #[test]
    fn test_query_list_links_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-llk-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-llk-1",
            "action": "list_links",
            "status": "ok",
            "audit_run_id": "run-llk-1",
            "data": {
                "audit_run_id": "run-llk-1",
                "items": [
                    {
                        "id": 1,
                        "source_page_id": 10,
                        "source_url": "https://example.com/",
                        "target_page_id": 20,
                        "url": "https://example.com/about",
                        "target_url": "https://example.com/about",
                        "raw_href": "/about",
                        "anchor_text": "About Us",
                        "is_internal": true,
                        "is_nofollow": false,
                        "is_sponsored": false,
                        "is_ugc": false,
                        "target_status_code": 200,
                        "target_final_url": "https://example.com/about"
                    }
                ],
                "links": [
                    {
                        "id": 1,
                        "source_page_id": 10,
                        "source_url": "https://example.com/",
                        "target_page_id": 20,
                        "url": "https://example.com/about",
                        "target_url": "https://example.com/about",
                        "raw_href": "/about",
                        "anchor_text": "About Us",
                        "is_internal": true,
                        "is_nofollow": false,
                        "is_sponsored": false,
                        "is_ugc": false,
                        "target_status_code": 200,
                        "target_final_url": "https://example.com/about"
                    }
                ],
                "total": 1,
                "limit": 50,
                "offset": 0
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["action"], "list_links");
        assert_eq!(received["data"]["total"], 1);
        assert_eq!(received["data"]["items"][0]["anchor_text"], "About Us");
        assert_eq!(received["data"]["items"][0]["target_status_code"], 200);
        assert!(!replies.lock().unwrap().contains_key("req-llk-1"));
    }

    #[test]
    fn test_query_list_links_error_propagation() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies
            .lock()
            .unwrap()
            .insert("req-llk-err".to_string(), tx);

        let error_event = serde_json::json!({
            "type": "error",
            "request_id": "req-llk-err",
            "error_code": "AUDIT_NOT_FOUND",
            "message": "Audit run 'fake-id' not found.",
            "audit_run_id": "fake-id"
        });

        assert!(is_synchronous_reply(&error_event));
        let resolved = try_resolve_pending_reply(&error_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["type"], "error");
        assert_eq!(received["error_code"], "AUDIT_NOT_FOUND");
        assert_eq!(received["message"], "Audit run 'fake-id' not found.");
        assert!(!replies.lock().unwrap().contains_key("req-llk-err"));
    }

    #[test]
    fn test_build_export_data_payload_pages_csv() {
        let payload = build_export_data_payload(
            "audit-123",
            "pages",
            Some("csv"),
            Some("/tmp/out.csv"),
            None,
        )
        .expect("Expected payload to succeed");
        assert_eq!(payload["audit_run_id"], "audit-123");
        assert_eq!(payload["dataset_type"], "pages");
        assert_eq!(payload["file_format"], "csv");
        assert_eq!(payload["output_path"], "/tmp/out.csv");
        assert!(!payload.contains_key("filters"));
    }

    #[test]
    fn test_build_export_data_payload_with_filters() {
        let filters = serde_json::json!({ "search": "about", "status_code": 200 });
        let payload =
            build_export_data_payload("audit-456", "links", Some("tsv"), None, Some(filters))
                .expect("Expected payload to succeed");
        assert_eq!(payload["audit_run_id"], "audit-456");
        assert_eq!(payload["dataset_type"], "links");
        assert_eq!(payload["file_format"], "tsv");
        assert_eq!(payload["filters"]["search"], "about");
        assert_eq!(payload["filters"]["status_code"], 200);
        assert!(!payload.contains_key("output_path"));
    }

    #[test]
    fn test_build_export_data_payload_defaults_and_validation() {
        let payload = build_export_data_payload("audit-789", "issues", None, None, None)
            .expect("Expected payload to succeed");
        assert_eq!(payload["file_format"], "csv");

        assert!(build_export_data_payload("", "pages", None, None, None).is_err());
        assert!(build_export_data_payload("   ", "pages", None, None, None).is_err());
        assert!(build_export_data_payload("audit-1", "unknown_type", None, None, None).is_err());
        assert!(build_export_data_payload("audit-1", "pages", Some("pdf"), None, None).is_err());
    }

    #[test]
    fn test_export_data_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-exp-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-exp-1",
            "action": "export_data",
            "status": "ok",
            "audit_run_id": "audit-exp-1",
            "data": {
                "file_path": "/tmp/out.csv",
                "filename": "out.csv",
                "dataset_type": "pages",
                "file_format": "csv",
                "row_count": 42,
                "file_size_bytes": 1024,
                "generated_at": "2026-11-23T18:00:00Z"
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        let resolved = try_resolve_pending_reply(&ack_event, &replies);
        assert!(resolved);

        let received = rx.try_recv().expect("Expected response on channel");
        assert_eq!(received["status"], "ok");
        assert_eq!(received["action"], "export_data");
        assert_eq!(received["data"]["row_count"], 42);
        assert_eq!(received["data"]["file_path"], "/tmp/out.csv");
        assert!(!replies.lock().unwrap().contains_key("req-exp-1"));
    }

    #[test]
    fn test_build_delete_project_payload() {
        let payload = build_delete_project_payload("proj-123").expect("Payload should succeed");
        assert_eq!(payload["project_id"], "proj-123");

        assert!(build_delete_project_payload("").is_err());
        assert!(build_delete_project_payload("   ").is_err());
    }

    #[test]
    fn test_build_delete_audit_run_payload() {
        let payload = build_delete_audit_run_payload("run-456").expect("Payload should succeed");
        assert_eq!(payload["audit_run_id"], "run-456");

        assert!(build_delete_audit_run_payload("").is_err());
        assert!(build_delete_audit_run_payload("   ").is_err());
    }

    #[test]
    fn test_delete_project_and_run_ack_resolves_pending_reply() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies
            .lock()
            .unwrap()
            .insert("req-del-proj-1".to_string(), tx);

        let ack_event = serde_json::json!({
            "type": "ack",
            "request_id": "req-del-proj-1",
            "action": "delete_project",
            "status": "ok",
            "data": {
                "deleted": true,
                "project_id": "proj-del-1"
            }
        });

        assert!(is_synchronous_reply(&ack_event));
        assert!(try_resolve_pending_reply(&ack_event, &replies));
        let received = rx.try_recv().expect("Expected response");
        assert_eq!(received["action"], "delete_project");
        assert_eq!(received["data"]["deleted"], true);
    }

    #[test]
    fn test_try_resolve_pending_reply_immediate_resolution() {
        let replies = Mutex::new(HashMap::new());
        let (tx, rx) = channel();
        replies.lock().unwrap().insert("req-imm-1".to_string(), tx);

        let ack = serde_json::json!({
            "type": "ack",
            "request_id": "req-imm-1",
            "action": "start_audit",
            "status": "starting"
        });

        assert!(try_resolve_pending_reply(&ack, &replies));
        // Must be removed immediately from map
        assert!(!replies.lock().unwrap().contains_key("req-imm-1"));
        // Receiver must have payload immediately
        let res = rx.try_recv().expect("Expected response on channel");
        assert_eq!(res["action"], "start_audit");
        assert_eq!(res["status"], "starting");
    }

    #[test]
    fn test_pending_replies_drain_on_process_termination() {
        let replies = Mutex::new(HashMap::new());
        let (tx1, rx1) = channel::<serde_json::Value>();
        let (tx2, rx2) = channel::<serde_json::Value>();
        let (tx3, rx3) = channel::<serde_json::Value>();

        replies.lock().unwrap().insert("req-t1".to_string(), tx1);
        replies.lock().unwrap().insert("req-t2".to_string(), tx2);
        replies.lock().unwrap().insert("req-t3".to_string(), tx3);

        assert_eq!(replies.lock().unwrap().len(), 3);

        // Simulate reader thread termination logic:
        {
            let mut map = replies.lock().unwrap();
            map.clear();
        }

        // All receivers must be immediately notified of Disconnected without hanging
        assert_eq!(
            rx1.try_recv(),
            Err(std::sync::mpsc::TryRecvError::Disconnected)
        );
        assert_eq!(
            rx2.try_recv(),
            Err(std::sync::mpsc::TryRecvError::Disconnected)
        );
        assert_eq!(
            rx3.try_recv(),
            Err(std::sync::mpsc::TryRecvError::Disconnected)
        );
    }

    #[test]
    fn test_multiple_concurrent_pending_replies_out_of_order() {
        let replies = Mutex::new(HashMap::new());
        let (tx_a, rx_a) = channel();
        let (tx_b, rx_b) = channel();
        let (tx_c, rx_c) = channel();

        replies.lock().unwrap().insert("req-a".to_string(), tx_a);
        replies.lock().unwrap().insert("req-b".to_string(), tx_b);
        replies.lock().unwrap().insert("req-c".to_string(), tx_c);

        // B arrives first
        let reply_b = serde_json::json!({
            "type": "ack",
            "request_id": "req-b",
            "action": "list_projects",
            "status": "ok"
        });
        assert!(try_resolve_pending_reply(&reply_b, &replies));

        // C arrives second (with error)
        let reply_c = serde_json::json!({
            "type": "error",
            "request_id": "req-c",
            "error_code": "AUDIT_NOT_FOUND",
            "message": "Not found"
        });
        assert!(try_resolve_pending_reply(&reply_c, &replies));

        // A arrives third
        let reply_a = serde_json::json!({
            "type": "ack",
            "request_id": "req-a",
            "action": "get_system_status",
            "status": "ok"
        });
        assert!(try_resolve_pending_reply(&reply_a, &replies));

        // Verify each receiver got its exact corresponding reply
        let val_b = rx_b.try_recv().unwrap();
        assert_eq!(val_b["action"], "list_projects");

        let val_c = rx_c.try_recv().unwrap();
        assert_eq!(val_c["error_code"], "AUDIT_NOT_FOUND");

        let val_a = rx_a.try_recv().unwrap();
        assert_eq!(val_a["action"], "get_system_status");

        assert!(replies.lock().unwrap().is_empty());
    }

    #[test]
    fn test_is_synchronous_reply_extended_coverage() {
        // Must reject progress and analysis_progress
        assert!(!is_synchronous_reply(
            &serde_json::json!({"type": "progress"})
        ));
        assert!(!is_synchronous_reply(
            &serde_json::json!({"type": "analysis_progress"})
        ));

        // Must accept standard command terminal events
        assert!(is_synchronous_reply(&serde_json::json!({"type": "ack"})));
        assert!(is_synchronous_reply(&serde_json::json!({"type": "ready"})));
        assert!(is_synchronous_reply(&serde_json::json!({"type": "error"})));
        assert!(is_synchronous_reply(
            &serde_json::json!({"type": "finished"})
        ));
        assert!(is_synchronous_reply(
            &serde_json::json!({"type": "report_generated"})
        ));
        assert!(is_synchronous_reply(
            &serde_json::json!({"type": "shutdown_complete"})
        ));
    }
}

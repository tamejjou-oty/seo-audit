use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::mpsc::{channel, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tauri::{AppHandle, Emitter};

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
        fn CreateJobObjectW(lp_job_attributes: *const std::ffi::c_void, lp_name: *const u16) -> RawHandle;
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
                exe_dir.join("bin").join("engine-desktop-x86_64-pc-windows-msvc.exe"),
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
        if candidate.exists() || candidate.as_os_str() == "python.exe" || candidate.as_os_str() == "python" {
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
                            // Forward all valid protocol events to frontend
                            let _ = app_handle_stdout.emit("engine-event", &val);

                            // Dispatch response to pending synchronous caller only if this is
                            // a terminal/acknowledgement event (never consume for streaming progress)
                            try_resolve_pending_reply(&val, &replies_map);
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

        let request_id = format!("req-{}", self.request_counter.fetch_add(1, Ordering::SeqCst));
        payload.insert("action".to_string(), serde_json::json!(action));
        payload.insert("request_id".to_string(), serde_json::json!(request_id));

        let (tx, rx) = channel();
        {
            let mut map = self.pending_replies.lock().unwrap();
            map.insert(request_id.clone(), tx);
        }

        let cmd_string = serde_json::to_string(&payload)
            .map_err(|e| format!("Failed to serialize command: {}", e))?
            + "\n";

        {
            let mut stdin_guard = self.stdin.lock().unwrap();
            if let Some(ref mut stdin) = *stdin_guard {
                stdin
                    .write_all(cmd_string.as_bytes())
                    .map_err(|e| format!("Failed to write to engine stdin: {}", e))?;
                stdin
                    .flush()
                    .map_err(|e| format!("Failed to flush engine stdin: {}", e))?;
            } else {
                return Err("Engine stdin is not available".to_string());
            }
        }

        match rx.recv_timeout(timeout) {
            Ok(response) => {
                if response.get("type").and_then(|v| v.as_str()) == Some("error") {
                    let code = response
                        .get("error_code")
                        .and_then(|v| v.as_str())
                        .unwrap_or("ERROR");
                    let msg = response
                        .get("message")
                        .and_then(|v| v.as_str())
                        .unwrap_or("Unknown engine error");
                    Err(format!("{}: {}", code, msg))
                } else {
                    Ok(response)
                }
            }
            Err(std::sync::mpsc::RecvTimeoutError::Timeout) => {
                let mut map = self.pending_replies.lock().unwrap();
                map.remove(&request_id);
                Err(format!("Timeout waiting for response to action '{}'", action))
            }
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => {
                Err("Engine bridge process disconnected unexpectedly".to_string())
            }
        }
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
                        log::warn!("Could not kill engine process (may have already exited): {}", e);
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
    db_path: String,
) -> Result<serde_json::Value, String> {
    let mut payload = serde_json::Map::new();
    payload.insert("db_path".to_string(), serde_json::json!(db_path));
    state.send_command("init", payload, Duration::from_secs(15))
}

#[tauri::command]
pub async fn get_system_status(
    state: tauri::State<'_, Arc<EngineSupervisor>>,
) -> Result<serde_json::Value, String> {
    let payload = serde_json::Map::new();
    state.send_command("get_system_status", payload, Duration::from_secs(5))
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
    state.send_command("start_audit", payload, Duration::from_secs(10))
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
    state.send_command("cancel_audit", payload, Duration::from_secs(5))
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
        assert!(working_dir.join("engine").join("desktop_bridge.py").exists());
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
}


//! Supervised child processes: timeout, cancellation of the whole tree, bounded output.
use crate::bus::EventBus;
use crate::guard::check_command;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::collections::HashMap;
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio::process::Command;
use tokio::sync::oneshot;

#[derive(Debug, Deserialize)]
pub struct RunSpec {
    pub task_id: String,
    pub program: String,
    #[serde(default)]
    pub args: Vec<String>,
    pub cwd: Option<String>,
    /// Complete environment of the child: nothing is inherited, so secrets held by TITAN never leak.
    #[serde(default)]
    pub env: HashMap<String, String>,
    #[serde(default = "default_timeout")]
    pub timeout_ms: u64,
    #[serde(default)]
    pub stdin: String,
    #[serde(default = "default_max_output")]
    pub max_output: usize,
}
fn default_timeout() -> u64 {
    60_000
}
fn default_max_output() -> usize {
    1_000_000
}

#[derive(Debug, Serialize)]
pub struct RunResult {
    pub exit_code: Option<i32>,
    pub stdout: String,
    pub stderr: String,
    pub truncated: bool,
    pub timed_out: bool,
    pub cancelled: bool,
    pub duration_ms: u64,
}

pub struct Supervisor {
    running: Mutex<HashMap<String, Option<oneshot::Sender<()>>>>,
    stopped: AtomicBool,
    bus: Arc<EventBus>,
}

impl Supervisor {
    pub fn new(bus: Arc<EventBus>) -> Self {
        Self {
            running: Mutex::new(HashMap::new()),
            stopped: AtomicBool::new(false),
            bus,
        }
    }

    pub fn active(&self) -> usize {
        self.running.lock().unwrap().len()
    }

    pub fn cancel(&self, task_id: &str) -> bool {
        match self.running.lock().unwrap().get_mut(task_id).and_then(Option::take) {
            Some(tx) => tx.send(()).is_ok(),
            None => false,
        }
    }

    /// Kill everything and refuse new work until `reset`.
    pub fn emergency_stop(&self) -> usize {
        self.stopped.store(true, Ordering::SeqCst);
        let n = self
            .running
            .lock()
            .unwrap()
            .values_mut()
            .filter_map(Option::take)
            .map(|tx| tx.send(()).is_ok())
            .filter(|sent| *sent)
            .count();
        self.bus.publish("core.emergency_stop", json!({ "cancelled": n }));
        n
    }

    pub fn reset(&self) {
        self.stopped.store(false, Ordering::SeqCst);
    }

    /// Validates and registers a task. Synchronous on purpose: the IPC loop admits requests in
    /// arrival order, so a `cancel` can never overtake the `run` it targets.
    pub fn admit(&self, spec: &RunSpec) -> Result<oneshot::Receiver<()>, String> {
        check_command(&spec.program, &spec.args, spec.cwd.as_deref())?;
        let (cancel_tx, cancel_rx) = oneshot::channel();
        let mut running = self.running.lock().unwrap();
        // Checked under the lock so a concurrent emergency stop cannot miss this task.
        if self.stopped.load(Ordering::SeqCst) {
            return Err("emergency stop is active".into());
        }
        if running.contains_key(&spec.task_id) {
            return Err(format!("task '{}' is already running", spec.task_id));
        }
        running.insert(spec.task_id.clone(), Some(cancel_tx));
        Ok(cancel_rx)
    }

    pub async fn execute(&self, spec: RunSpec, cancel_rx: oneshot::Receiver<()>) -> Result<RunResult, String> {
        let result = self.run_child(&spec, cancel_rx).await;
        self.running.lock().unwrap().remove(&spec.task_id);
        let exit = result.as_ref().ok().and_then(|r| r.exit_code);
        self.bus
            .publish("core.process_exit", json!({ "task_id": spec.task_id, "exit_code": exit }));
        result
    }

    async fn run_child(&self, spec: &RunSpec, cancel_rx: oneshot::Receiver<()>) -> Result<RunResult, String> {
        let started = Instant::now();
        let mut cmd = Command::new(&spec.program);
        cmd.args(&spec.args)
            .env_clear()
            .envs(&spec.env)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .kill_on_drop(true);
        if let Some(dir) = &spec.cwd {
            cmd.current_dir(dir);
        }
        #[cfg(unix)]
        cmd.process_group(0);
        #[cfg(windows)]
        {
            cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
            for key in ["SystemRoot", "SystemDrive", "TEMP", "TMP"] {
                if let (Ok(v), false) = (std::env::var(key), spec.env.contains_key(key)) {
                    cmd.env(key, v);
                }
            }
        }
        let mut child = cmd.spawn().map_err(|e| format!("cannot start '{}': {e}", spec.program))?;
        let pid = child.id();
        self.bus
            .publish("core.process_start", json!({ "task_id": spec.task_id, "pid": pid }));

        let mut stdin = child.stdin.take().unwrap();
        let input = spec.stdin.clone();
        tokio::spawn(async move {
            let _ = stdin.write_all(input.as_bytes()).await;
        });
        let out = tokio::spawn(read_bounded(child.stdout.take().unwrap(), spec.max_output));
        let err = tokio::spawn(read_bounded(child.stderr.take().unwrap(), spec.max_output));

        let (mut timed_out, mut cancelled) = (false, false);
        let status = tokio::select! {
            s = child.wait() => s.ok(),
            _ = tokio::time::sleep(Duration::from_millis(spec.timeout_ms)) => { timed_out = true; None }
            _ = cancel_rx => { cancelled = true; None }
        };
        if timed_out || cancelled {
            kill_tree(pid).await;
            let _ = child.kill().await;
        }
        // A grandchild may keep the pipe open after its parent died: never wait for it forever.
        let (stdout, t1) = collect(out).await;
        let (stderr, t2) = collect(err).await;
        Ok(RunResult {
            exit_code: status.and_then(|s| s.code()),
            stdout,
            stderr,
            truncated: t1 || t2,
            timed_out,
            cancelled,
            duration_ms: started.elapsed().as_millis() as u64,
        })
    }
}

async fn collect(handle: tokio::task::JoinHandle<(Vec<u8>, bool)>) -> (String, bool) {
    match tokio::time::timeout(Duration::from_secs(3), handle).await {
        Ok(Ok((bytes, truncated))) => (String::from_utf8_lossy(&bytes).into_owned(), truncated),
        _ => (String::new(), true),
    }
}

async fn read_bounded<R: AsyncRead + Unpin>(mut reader: R, max: usize) -> (Vec<u8>, bool) {
    let (mut buf, mut chunk, mut truncated) = (Vec::new(), [0u8; 8192], false);
    while let Ok(n) = reader.read(&mut chunk).await {
        if n == 0 {
            break;
        }
        let room = max.saturating_sub(buf.len()).min(n);
        buf.extend_from_slice(&chunk[..room]);
        truncated |= room < n; // keep draining so the child never blocks on a full pipe
    }
    (buf, truncated)
}

async fn kill_tree(pid: Option<u32>) {
    let Some(pid) = pid else { return };
    #[cfg(unix)]
    unsafe {
        libc::kill(-(pid as i32), libc::SIGKILL);
    }
    #[cfg(windows)]
    {
        let _ = Command::new("taskkill")
            .args(["/T", "/F", "/PID", &pid.to_string()])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .await;
    }
}

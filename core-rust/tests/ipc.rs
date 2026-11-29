//! End-to-end tests: the real binary, driven through its real pipes.
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::{Duration, Instant};

struct Client {
    child: Child,
    stdin: Option<ChildStdin>,
    out: BufReader<ChildStdout>,
    next: u64,
}

impl Client {
    fn new() -> Self {
        let mut child = Command::new(env!("CARGO_BIN_EXE_titan-core"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let (stdin, out) = (child.stdin.take(), BufReader::new(child.stdout.take().unwrap()));
        Self {
            child,
            stdin,
            out,
            next: 0,
        }
    }
    fn send(&mut self, method: &str, params: Value) -> u64 {
        self.next += 1;
        let line = json!({"id": self.next, "method": method, "params": params}).to_string();
        let w = self.stdin.as_mut().unwrap();
        writeln!(w, "{line}").unwrap();
        w.flush().unwrap();
        self.next
    }
    fn read(&mut self) -> Value {
        let mut line = String::new();
        self.out.read_line(&mut line).unwrap();
        serde_json::from_str(&line).unwrap()
    }
    fn wait(&mut self, id: u64) -> Value {
        loop {
            let v = self.read();
            if v["id"] == id {
                return v;
            }
        }
    }
    fn call(&mut self, method: &str, params: Value) -> Value {
        let id = self.send(method, params);
        self.wait(id)
    }
}
impl Drop for Client {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

fn sleep_cmd(task: &str, timeout: u64) -> Value {
    if cfg!(windows) {
        json!({"task_id": task, "program": "C:\\Windows\\System32\\ping.exe", "args": ["-n", "30", "127.0.0.1"], "timeout_ms": timeout})
    } else {
        json!({"task_id": task, "program": "/bin/sleep", "args": ["30"], "timeout_ms": timeout})
    }
}

#[test]
fn ping_version_unknown_and_bad_json() {
    let mut c = Client::new();
    assert_eq!(c.call("ping", json!({}))["result"], "pong");
    assert_eq!(c.call("version", json!({}))["result"], env!("CARGO_PKG_VERSION"));
    assert_eq!(c.call("nope", json!({}))["ok"], false);
    writeln!(c.stdin.as_mut().unwrap(), "{{broken").unwrap();
    assert_eq!(c.read()["ok"], false);
    assert_eq!(c.call("ping", json!({}))["result"], "pong");
}

#[test]
fn timeout_kills_the_process() {
    let mut c = Client::new();
    let t = Instant::now();
    let r = c.call("run", sleep_cmd("t", 300));
    assert_eq!(r["result"]["timed_out"], true, "{r}");
    assert!(t.elapsed() < Duration::from_secs(6));
}

#[test]
fn cancel_stops_a_running_task_while_others_are_served() {
    let mut c = Client::new();
    // No pause on purpose: a control message must never overtake the run before it.
    let run = c.send("run", sleep_cmd("job", 60_000));
    assert_eq!(c.call("active", json!({}))["result"], 1);
    assert_eq!(c.call("cancel", json!({"task_id": "job"}))["result"], true);
    assert_eq!(c.wait(run)["result"]["cancelled"], true);
    assert_eq!(c.call("cancel", json!({"task_id": "job"}))["result"], false);
}

#[test]
fn emergency_stop_blocks_until_reset() {
    let mut c = Client::new();
    let a = c.send("run", sleep_cmd("a", 60_000));
    let b = c.send("run", sleep_cmd("b", 60_000));
    let stop = c.send("emergency_stop", json!({}));
    let mut seen = std::collections::HashMap::new();
    while seen.len() < 3 {
        let v = c.read();
        seen.insert(v["id"].as_u64().unwrap(), v);
    }
    assert_eq!(seen[&stop]["result"], 2);
    assert_eq!(seen[&a]["result"]["cancelled"], true);
    assert_eq!(seen[&b]["result"]["cancelled"], true);
    assert_eq!(c.call("run", sleep_cmd("c", 100))["ok"], false);
    c.call("reset_stop", json!({}));
    assert_eq!(c.call("run", sleep_cmd("d", 100))["ok"], true);
}

#[test]
fn environment_is_not_inherited_and_guard_applies() {
    std::env::set_var("TITAN_SECRET_PROBE", "leak");
    let mut c = Client::new();
    #[cfg(unix)]
    {
        let r = c.call("run", json!({"task_id": "e", "program": "/usr/bin/env", "env": {"A": "1"}}));
        assert_eq!(r["result"]["stdout"], "A=1\n");
    }
    assert_eq!(
        c.call("run", json!({"task_id": "s", "program": "sudo", "args": ["ls"]}))["ok"],
        false
    );
    assert_eq!(
        c.call("run", json!({"task_id": "s", "program": "bash", "args": ["-c", "ls"]}))["ok"],
        false
    );
}

#[cfg(unix)]
#[test]
fn output_is_bounded_and_stdin_forwarded() {
    let mut c = Client::new();
    let r = c.call(
        "run",
        json!({"task_id": "o", "program": "/bin/cat", "stdin": "x".repeat(5000), "max_output": 100}),
    );
    assert_eq!(r["result"]["stdout"].as_str().unwrap().len(), 100);
    assert_eq!(r["result"]["truncated"], true);
}

#[cfg(unix)]
#[test]
fn closing_the_pipe_leaves_no_orphan() {
    let mut c = Client::new();
    c.call("subscribe", json!({}));
    c.send("run", sleep_cmd("orphan", 60_000));
    let pid = loop {
        let v = c.read();
        if v["event"]["topic"] == "core.process_start" {
            break v["event"]["payload"]["pid"].as_i64().unwrap() as i32;
        }
    };
    assert_eq!(unsafe { libc::kill(pid, 0) }, 0);
    drop(c.stdin.take());
    c.child.wait().unwrap();
    std::thread::sleep(Duration::from_millis(400));
    assert_ne!(unsafe { libc::kill(pid, 0) }, 0, "child {pid} survived");
}

#[test]
fn events_are_pushed_to_subscribers() {
    let mut c = Client::new();
    c.call("subscribe", json!({}));
    c.send("publish", json!({"topic": "demo", "payload": {"n": 7}}));
    loop {
        let v = c.read();
        if v["event"]["topic"] == "demo" {
            assert_eq!(v["event"]["payload"]["n"], 7);
            break;
        }
    }
}

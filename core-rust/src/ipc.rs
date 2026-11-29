//! JSON-lines request/response protocol over stdin/stdout.
//! Request:  {"id":1,"method":"ping","params":{}}
//! Response: {"id":1,"ok":true,"result":...} or {"id":1,"ok":false,"error":"..."}
//! Event:    {"event":{...}} (after "subscribe")
use crate::bus::EventBus;
use crate::files::hash_tree;
use crate::guard::check_command;
use crate::metrics::Metrics;
use crate::process::{RunSpec, Supervisor};
use serde_json::{json, Value};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use tokio::io::{AsyncBufReadExt, AsyncRead, AsyncWrite, AsyncWriteExt, BufReader};
use tokio::sync::mpsc;

pub struct Core {
    pub bus: Arc<EventBus>,
    pub supervisor: Supervisor,
    pub metrics: Metrics,
}

impl Default for Core {
    fn default() -> Self {
        let bus = Arc::new(EventBus::new(256));
        Self {
            supervisor: Supervisor::new(bus.clone()),
            bus,
            metrics: Metrics::default(),
        }
    }
}

fn strings(v: &Value) -> Vec<String> {
    v.as_array()
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

impl Core {
    /// Control messages are answered in arrival order by the reader loop itself.
    fn handle_ordered(&self, method: &str, p: &Value) -> Option<Value> {
        match method {
            "cancel" => Some(json!(self.supervisor.cancel(p["task_id"].as_str().unwrap_or("")))),
            "active" => Some(json!(self.supervisor.active())),
            "emergency_stop" => Some(json!(self.supervisor.emergency_stop())),
            "reset_stop" => {
                self.supervisor.reset();
                Some(json!(true))
            }
            _ => None,
        }
    }

    pub async fn handle(self: &Arc<Self>, method: &str, p: Value) -> Result<Value, String> {
        match method {
            "ping" => Ok(json!("pong")),
            "version" => Ok(json!(env!("CARGO_PKG_VERSION"))),
            "check" => {
                check_command(p["program"].as_str().unwrap_or(""), &strings(&p["args"]), p["cwd"].as_str()).map(|_| json!(true))
            }
            "metrics" => {
                let me = self.clone();
                tokio::task::spawn_blocking(move || me.metrics.snapshot())
                    .await
                    .map_err(|e| e.to_string())
            }
            "processes" => {
                let (me, limit) = (self.clone(), p["limit"].as_u64().unwrap_or(30) as usize);
                tokio::task::spawn_blocking(move || me.metrics.processes(limit))
                    .await
                    .map_err(|e| e.to_string())
            }
            "hash_tree" => tokio::task::spawn_blocking(move || {
                hash_tree(
                    p["root"].as_str().unwrap_or(""),
                    &strings(&p["excludes"]),
                    p["max_bytes"].as_u64().unwrap_or(200 << 20),
                    p["max_files"].as_u64().unwrap_or(20_000) as usize,
                )
            })
            .await
            .map_err(|e| e.to_string())?,
            "publish" => Ok(json!(self
                .bus
                .publish(p["topic"].as_str().unwrap_or("custom"), p["payload"].clone()))),
            other => Err(format!("unknown method '{other}'")),
        }
    }
}

/// Serves until the input closes, then kills every child: no orphan survives the parent application.
pub async fn serve<R, W>(core: Arc<Core>, input: R, mut output: W)
where
    R: AsyncRead + Unpin,
    W: AsyncWrite + Unpin + Send + 'static,
{
    let (tx, mut rx) = mpsc::channel::<String>(256);
    let writer = tokio::spawn(async move {
        while let Some(line) = rx.recv().await {
            if output.write_all(line.as_bytes()).await.is_err() || output.write_all(b"\n").await.is_err() {
                break;
            }
            let _ = output.flush().await;
        }
    });
    let subscribed = Arc::new(AtomicBool::new(false));
    let mut lines = BufReader::new(input).lines();
    while let Ok(Some(line)) = lines.next_line().await {
        if line.trim().is_empty() {
            continue;
        }
        let req: Value = match serde_json::from_str(&line) {
            Ok(v) => v,
            Err(e) => {
                let _ = tx
                    .send(json!({"id": null, "ok": false, "error": format!("invalid JSON: {e}")}).to_string())
                    .await;
                continue;
            }
        };
        let id = req["id"].clone();
        let method = req["method"].as_str().unwrap_or("").to_string();
        if method == "subscribe" {
            if !subscribed.swap(true, Ordering::SeqCst) {
                let (mut events, etx) = (core.bus.subscribe(), tx.clone());
                tokio::spawn(async move {
                    loop {
                        match events.recv().await {
                            Ok(e) => {
                                if etx.send(json!({ "event": e }).to_string()).await.is_err() {
                                    break;
                                }
                            }
                            Err(tokio::sync::broadcast::error::RecvError::Lagged(_)) => continue,
                            Err(_) => break,
                        }
                    }
                });
            }
            let _ = tx.send(json!({"id": id, "ok": true, "result": true}).to_string()).await;
            continue;
        }
        if let Some(result) = core.handle_ordered(&method, &req["params"]) {
            let _ = tx.send(json!({"id": id, "ok": true, "result": result}).to_string()).await;
            continue;
        }
        let (core, tx) = (core.clone(), tx.clone());
        if method == "run" {
            let admitted = serde_json::from_value::<RunSpec>(req["params"].clone())
                .map_err(|e| e.to_string())
                .and_then(|spec| core.supervisor.admit(&spec).map(|rx| (spec, rx)));
            tokio::spawn(async move {
                let result = match admitted {
                    Ok((spec, rx)) => core.supervisor.execute(spec, rx).await,
                    Err(e) => Err(e),
                };
                let reply = match result {
                    Ok(r) => json!({"id": id, "ok": true, "result": r}),
                    Err(e) => json!({"id": id, "ok": false, "error": e}),
                };
                let _ = tx.send(reply.to_string()).await;
            });
            continue;
        }
        tokio::spawn(async move {
            let reply = match core.handle(&method, req["params"].clone()).await {
                Ok(v) => json!({"id": id, "ok": true, "result": v}),
                Err(e) => json!({"id": id, "ok": false, "error": e}),
            };
            let _ = tx.send(reply.to_string()).await;
        });
    }
    if core.supervisor.active() > 0 {
        core.supervisor.emergency_stop();
        tokio::time::sleep(std::time::Duration::from_millis(300)).await;
    }
    writer.abort();
}

use std::sync::Arc;
use titan_core::ipc::{serve, Core};

#[tokio::main(flavor = "multi_thread", worker_threads = 2)]
async fn main() {
    // stdout carries the protocol, so logs go to stderr.
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "warn".into()))
        .with_writer(std::io::stderr)
        .init();
    if std::env::args().any(|a| a == "--version") {
        println!("titan-core {}", env!("CARGO_PKG_VERSION"));
        return;
    }
    tracing::info!("titan-core started");
    serve(Arc::new(Core::default()), tokio::io::stdin(), tokio::io::stdout()).await;
    tracing::info!("titan-core stopped");
    // tokio's stdin reader uses a blocking thread; exit explicitly instead of waiting for it.
    std::process::exit(0);
}

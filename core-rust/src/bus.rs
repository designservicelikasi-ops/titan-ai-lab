//! In-process event bus. Slow subscribers lose old events rather than blocking publishers.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{SystemTime, UNIX_EPOCH};
use tokio::sync::broadcast;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Event {
    pub seq: u64,
    pub ts_ms: u64,
    pub topic: String,
    pub payload: Value,
}

pub struct EventBus {
    tx: broadcast::Sender<Event>,
    seq: AtomicU64,
}

impl EventBus {
    pub fn new(capacity: usize) -> Self {
        let (tx, _) = broadcast::channel(capacity);
        Self {
            tx,
            seq: AtomicU64::new(0),
        }
    }

    pub fn publish(&self, topic: &str, payload: Value) -> u64 {
        let seq = self.seq.fetch_add(1, Ordering::SeqCst) + 1;
        let ts_ms = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_millis() as u64)
            .unwrap_or(0);
        // send() only fails when nobody listens, which is fine.
        let _ = self.tx.send(Event {
            seq,
            ts_ms,
            topic: topic.to_string(),
            payload,
        });
        seq
    }

    pub fn subscribe(&self) -> broadcast::Receiver<Event> {
        self.tx.subscribe()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[tokio::test]
    async fn events_are_ordered_and_delivered() {
        let bus = EventBus::new(16);
        let mut rx = bus.subscribe();
        bus.publish("a", json!(1));
        bus.publish("b", json!(2));
        let (e1, e2) = (rx.recv().await.unwrap(), rx.recv().await.unwrap());
        assert_eq!((e1.seq, e1.topic.as_str()), (1, "a"));
        assert_eq!((e2.seq, e2.payload), (2, json!(2)));
    }

    #[tokio::test]
    async fn publishing_without_subscriber_does_not_fail() {
        assert_eq!(EventBus::new(4).publish("x", json!(null)), 1);
    }

    #[tokio::test]
    async fn slow_subscriber_lags_instead_of_blocking() {
        let bus = EventBus::new(2);
        let mut rx = bus.subscribe();
        for i in 0..10 {
            bus.publish("t", json!(i));
        }
        assert!(matches!(rx.recv().await, Err(broadcast::error::RecvError::Lagged(_))));
    }
}

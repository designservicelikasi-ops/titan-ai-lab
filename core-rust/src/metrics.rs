//! Machine metrics, sampled on demand (no background polling).
use serde_json::{json, Value};
use std::sync::Mutex;
use sysinfo::{Disks, Networks, ProcessesToUpdate, System};

pub struct Metrics {
    sys: Mutex<System>,
}

impl Default for Metrics {
    fn default() -> Self {
        let mut sys = System::new();
        sys.refresh_cpu_usage();
        Self { sys: Mutex::new(sys) }
    }
}

impl Metrics {
    pub fn snapshot(&self) -> Value {
        let mut sys = self.sys.lock().unwrap();
        sys.refresh_cpu_usage();
        sys.refresh_memory();
        let disks = Disks::new_with_refreshed_list();
        let disk = disks.iter().max_by_key(|d| d.total_space());
        let nets = Networks::new_with_refreshed_list();
        let (rx, tx) = nets.iter().fold((0u64, 0u64), |(r, t), (_, n)| {
            (r + n.total_received(), t + n.total_transmitted())
        });
        json!({
            "cpu_percent": sys.global_cpu_usage(),
            "cpus": sys.cpus().len(),
            "ram_total": sys.total_memory(),
            "ram_used": sys.used_memory(),
            "disk_total": disk.map(|d| d.total_space()).unwrap_or(0),
            "disk_free": disk.map(|d| d.available_space()).unwrap_or(0),
            "net_rx": rx,
            "net_tx": tx,
        })
    }

    pub fn processes(&self, limit: usize) -> Value {
        let mut sys = self.sys.lock().unwrap();
        sys.refresh_processes(ProcessesToUpdate::All, true);
        let mut list: Vec<_> = sys
            .processes()
            .values()
            .map(|p| {
                (
                    p.pid().as_u32(),
                    p.name().to_string_lossy().into_owned(),
                    p.memory(),
                    p.cpu_usage(),
                )
            })
            .collect();
        list.sort_by_key(|p| std::cmp::Reverse(p.2));
        list.truncate(limit);
        json!(list
            .into_iter()
            .map(|(pid, name, memory, cpu)| json!({"pid": pid, "name": name, "memory": memory, "cpu": cpu}))
            .collect::<Vec<_>>())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn snapshot_reports_real_values() {
        let m = Metrics::default().snapshot();
        assert!(m["ram_total"].as_u64().unwrap() > 0);
        assert!(m["ram_used"].as_u64().unwrap() <= m["ram_total"].as_u64().unwrap());
        assert!(m["cpus"].as_u64().unwrap() >= 1);
    }

    #[test]
    fn process_list_is_limited_and_sorted() {
        let v = Metrics::default().processes(5);
        let list = v.as_array().unwrap();
        assert!(!list.is_empty() && list.len() <= 5);
        let mem: Vec<u64> = list.iter().map(|p| p["memory"].as_u64().unwrap()).collect();
        assert!(mem.windows(2).all(|w| w[0] >= w[1]));
    }
}

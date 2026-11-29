//! TITAN core: the small native process that owns anything which must stay
//! responsive and killable (child processes, resource sampling, file hashing).
pub mod bus;
pub mod files;
pub mod guard;
pub mod ipc;
pub mod metrics;
pub mod process;

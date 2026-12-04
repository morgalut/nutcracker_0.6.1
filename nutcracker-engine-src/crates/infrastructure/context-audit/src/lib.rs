//! Local persistent audit/outbox store for Unix filesystems.
//! After an uncertain commit, reads show the last confirmed snapshot and mutations
//! require all handles to close and the file to be reopened.
//!
//! * One exclusive owner per file. The full filename plus `.ctxlock` names its exclusive
//!   lock. A shared legacy `.lock` lock excludes older writers using the same legacy path.
//!   Locks are released when the last handle drops or the process exits.
//! * The data path must name a regular file or a new file. File symlinks and names ending in
//!   `.lock`, `.tmp`, `.ctxlock`, `.ctxtmp` (case-insensitive), a dot or a space are rejected.
//!   Stop all owners before migrating such paths and configure the real file path for
//!   mixed-version use. Hard-link aliases, path swaps after open and network filesystems
//!   are outside the locking guarantee.
//! * Audit records and their outbox entries are written in ONE atomic snapshot replacement
//!   (write temp, fsync, rename, fsync directory) and the snapshot is integrity-checked on open.
//! * Event ids are tenant-scoped. Idempotency keys are scoped by tenant and principal.
//!   Use older binaries only for reads once multiple principals share a key in a snapshot.
//! * Implements [`AuditSink`](context_application::ports::AuditSink), so a repository can make
//!   audit mandatory inside its commit.
//!
//! Still NOT provided: multi-process sharing, append-only tamper evidence (the digest detects
//! corruption, not an attacker who can rewrite the file), compaction/retention, or an exporter.
//! Snapshot rewrites are O(total history); use a database backend for large deployments.

mod codec;
mod error;
mod record;
mod sink;
mod snapshot;
mod store;

pub use error::AuditError;
pub use record::{AppendReceipt, AuditEvent, Delivery, DeliveryState};
pub use store::AuditStore;

#![cfg(unix)]

use context_audit::{AuditEvent, AuditStore};
use std::{env, fs};

#[test]
fn m5b4_008_bare_relative_path_commits_and_survives_chdir() {
    // This integration test has its own process because the current directory is global.
    let root = env::temp_dir().join(format!("ctx-audit-relative-{}", std::process::id()));
    let elsewhere = root.join("elsewhere");
    fs::create_dir_all(&elsewhere).unwrap();
    env::set_current_dir(&root).unwrap();
    let store = AuditStore::open("audit.json").unwrap();

    for id in ["first", "second"] {
        store
            .append(
                AuditEvent {
                    event_id: id.into(),
                    tenant_id: "tenant".into(),
                    kind: "context.committed".into(),
                    correlation_id: id.into(),
                    occurred_at_ms: 1,
                    principal_id: "alice".into(),
                    subject_id: id.into(),
                },
                id,
                "digest",
            )
            .unwrap();
        env::set_current_dir(&elsewhere).unwrap();
    }
    drop(store);

    assert!(!elsewhere.join("audit.json").exists());
    assert_eq!(
        AuditStore::open(root.join("audit.json"))
            .unwrap()
            .audit_count(),
        2
    );
    env::set_current_dir(env::temp_dir()).unwrap();
    fs::remove_dir_all(root).unwrap();
}

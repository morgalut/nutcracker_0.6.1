use super::*;
use crate::model::{Kind, NewEntry, Role};
use context_application::ports::{AuditSink, AuditSinkError, DurableAuditRecord};
use std::sync::atomic::{AtomicBool, Ordering};

#[derive(Default)]
struct SwitchableSink(AtomicBool);

impl AuditSink for SwitchableSink {
    fn append(&self, _: &DurableAuditRecord) -> Result<(), AuditSinkError> {
        if self.0.load(Ordering::Relaxed) {
            Err(AuditSinkError::Uncertain)
        } else {
            Ok(())
        }
    }
}

#[test]
fn cm_audit_01_uncertain_commit_leaves_the_engine_consistent() {
    let sink = Arc::new(SwitchableSink::default());
    let mut engine = ContextManager::new(Policy::default()).unwrap();
    engine.store.attach_audit(sink.clone());
    let original = engine.add(NewEntry::new(Role::User, "original")).unwrap();
    let history = engine.history();
    let tool_call = |content| {
        let mut entry = NewEntry::new(Role::Assistant, content);
        entry.kind = Kind::ToolCall;
        entry.tool_name = Some("tool".into());
        entry.tool_call_id = Some("call".into());
        entry
    };

    sink.0.store(true, Ordering::Relaxed);
    for content in ["attempt", "attempt", "different"] {
        let add = engine.add(tool_call(content)).unwrap_err();
        let correct = engine.correct(original, content.into(), None).unwrap_err();
        let compact = engine
            .compact(vec![original], content.into(), None, 0)
            .unwrap_err();
        for error in [add, correct, compact] {
            assert_eq!(error.code(), "AUDIT_UNCERTAIN");
        }
    }
    let batch = engine
        .add_many(vec![tool_call("attempt")], None)
        .unwrap_err();
    assert_eq!(batch.index, 0);
    assert!(batch.added.is_empty());
    assert_eq!(batch.error.code(), "AUDIT_UNCERTAIN");
    assert_eq!(engine.len(), 1);
    assert_eq!(engine.versions(original).unwrap().len(), 1);
    assert_eq!(engine.history(), history);
    assert_eq!(engine.restore(original).unwrap(), "original");

    engine.quarantine(original, "test").unwrap();
    assert!(engine.build().unwrap().items.is_empty());
    let loaded = ContextManager::load(&engine.save().unwrap()).unwrap();
    assert_eq!(loaded.history(), engine.history());
    assert_eq!(loaded.restore(original).unwrap(), "original");

    sink.0.store(false, Ordering::Relaxed);
    assert_eq!(engine.add(tool_call("recovered")).unwrap(), original + 1);
}

#[test]
fn cm_audit_08_load_fails_closed_when_the_loaded_record_cannot_be_written() {
    struct FailingSink(AuditSinkError);

    impl AuditSink for FailingSink {
        fn append(&self, _: &DurableAuditRecord) -> Result<(), AuditSinkError> {
            Err(self.0.clone())
        }
    }

    for (failure, code) in [
        (AuditSinkError::Unavailable, "AUDIT_UNAVAILABLE"),
        (AuditSinkError::Rejected, "AUDIT_UNAVAILABLE"),
        (AuditSinkError::Uncertain, "AUDIT_UNCERTAIN"),
    ] {
        let data = ContextManager::new(Policy::default())
            .unwrap()
            .save()
            .unwrap();
        let loaded = ContextManager::load(&data).and_then(|mut engine| {
            engine.store.audit_session_load(
                Arc::new(FailingSink(failure)),
                serde_json::from_str::<serde_json::Value>(&data).unwrap()["checksum"]
                    .as_str()
                    .unwrap()
                    .to_owned(),
                engine.journal.len(),
                true,
            )?;
            Ok(engine)
        });
        assert_eq!(loaded.unwrap_err().code(), code);
    }
}

#[cfg(unix)]
#[test]
fn audited_checkpoint_preserves_identity_after_uncertain_correction() {
    use context_audit::AuditStore;

    struct LoseAcknowledgement(Arc<AuditStore>);
    impl AuditSink for LoseAcknowledgement {
        fn append(&self, record: &DurableAuditRecord) -> Result<(), AuditSinkError> {
            AuditSink::append(self.0.as_ref(), record)?;
            Err(AuditSinkError::Uncertain)
        }
    }

    let dir = std::env::temp_dir().join(format!("cm-audit-checkpoint-{}", std::process::id()));
    std::fs::create_dir(&dir).unwrap();
    struct Cleanup(std::path::PathBuf);
    impl Drop for Cleanup {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }
    let dir = Cleanup(dir);
    let path = dir.0.join("audit.json");

    let mut engine = ContextManager::with_audit_file(Policy::default(), &path).unwrap();
    let id = engine.add(NewEntry::new(Role::User, "original")).unwrap();
    let slot = &engine.slots[0];
    let (item, version) = (slot.item_id, slot.version_id);
    let checkpoint = engine.save().unwrap();
    drop(engine);

    let audit = Arc::new(AuditStore::open(&path).unwrap());
    let mut engine = ContextManager::load(&checkpoint).unwrap();
    engine
        .store
        .attach_audit(Arc::new(LoseAcknowledgement(audit.clone())));
    assert_eq!(
        engine
            .correct(id, "corrected".into(), None)
            .unwrap_err()
            .code(),
        "AUDIT_UNCERTAIN"
    );
    assert_eq!(engine.restore(id).unwrap(), "original");
    assert_eq!(audit.audit_count(), 2);
    drop(engine);
    drop(audit);

    let mut engine = ContextManager::load_with_audit_file(&checkpoint, &path).unwrap();
    let slot = &engine.slots[0];
    assert_eq!((slot.item_id, slot.version_id), (item, version));
    engine.correct(id, "corrected".into(), None).unwrap();
    let corrected_version = engine.slots[0].version_id;
    assert_ne!(version, corrected_version);
    assert_eq!(engine.restore_revision(id, 1).unwrap(), "original");
    assert_eq!(engine.restore(id).unwrap(), "corrected");
    let corrected = engine.save().unwrap();
    drop(engine);

    let engine = ContextManager::load(&corrected).unwrap();
    assert_eq!(engine.slots[0].version_id, corrected_version);
    let checkpoint: serde_json::Value = serde_json::from_str(&checkpoint).unwrap();
    let tenant = checkpoint["tenant_id"].as_str().unwrap();
    let audit = AuditStore::open(&path).unwrap();
    assert_eq!(audit.audit_count(), 3);
    assert_eq!(audit.pending_count(), 3);
    let events = audit.events_for_tenant(tenant);
    assert_eq!(events.len(), 3);
    for kind in ["context.create", "context.correct"] {
        let event = events.iter().find(|e| e.kind == kind).unwrap();
        assert_eq!(event.subject_id, item.to_string());
    }
}

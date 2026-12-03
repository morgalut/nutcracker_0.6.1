use context_domain::ids::{ContextItemId, ContextVersionId, TenantId};
use std::str::FromStr;
use uuid::Uuid;
#[test]
fn id_001_uuidv7_roundtrip() {
    let id = ContextItemId::new();
    assert_eq!(id.as_uuid().get_version_num(), 7);
    assert_eq!(ContextItemId::from_str(&id.to_string()).unwrap(), id);
    assert_eq!(
        serde_json::from_str::<ContextItemId>(&serde_json::to_string(&id).unwrap()).unwrap(),
        id
    );
}
#[test]
fn id_002_reject_wrong_version_and_invalid_input() {
    assert!(ContextItemId::try_from_uuid(Uuid::nil()).is_err());
    assert!(ContextItemId::from_str("not-an-id").is_err());
    assert!(serde_json::from_str::<TenantId>("\"not-an-id\"").is_err());
}
#[test]
fn id_003_separate_types_are_distinct() {
    let item = ContextItemId::new();
    let version = ContextVersionId::new();
    assert_ne!(item.to_string(), version.to_string());
    // Compile-time distinction: functions accepting ContextItemId cannot accept ContextVersionId.
}

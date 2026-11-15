use context_domain::errors::DomainError;
#[test]
fn err_001_stable_codes() {
    assert_eq!(DomainError::InvalidId.code(), "INVALID_ID");
    assert_eq!(DomainError::TenantMismatch.code(), "TENANT_MISMATCH");
}
#[test]
fn err_002_safe_messages() {
    let rendered = DomainError::AuthorizationDenied.to_string();
    assert_eq!(rendered, "access denied");
    assert!(!rendered.contains("secret"));
}

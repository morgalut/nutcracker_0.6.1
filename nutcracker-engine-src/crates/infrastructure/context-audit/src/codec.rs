use crate::{
    error::AuditError,
    snapshot::{composite, Snapshot},
};
use context_domain::digest::DigestBuilder;

const FORMAT_HEADER: &str = "ctxaudit.v2 ";

fn digest_of(body: &[u8]) -> String {
    DigestBuilder::new("audit.snapshot")
        .field(body)
        .finish()
        .to_hex()
}
pub(super) fn encode(snapshot: &Snapshot) -> Result<Vec<u8>, AuditError> {
    let body = serde_json::to_vec(snapshot).map_err(|_| AuditError::Storage)?;
    let mut out = format!("{FORMAT_HEADER}{}\n", digest_of(&body)).into_bytes();
    out.extend_from_slice(&body);
    Ok(out)
}
pub(super) fn decode(bytes: &[u8]) -> Result<Snapshot, AuditError> {
    if let Some(rest) = bytes.strip_prefix(FORMAT_HEADER.as_bytes()) {
        let nl = rest
            .iter()
            .position(|b| *b == b'\n')
            .ok_or(AuditError::Corrupt)?;
        let (header, body) = (&rest[..nl], &rest[nl + 1..]);
        if header != digest_of(body).as_bytes() {
            return Err(AuditError::Corrupt);
        }
        return serde_json::from_slice(body).map_err(|_| AuditError::Corrupt);
    }
    // Legacy (pre-v2) snapshot: plain JSON keyed by bare event id. Migrate in memory; the next
    // write persists the v2 format.
    if bytes.first() == Some(&b'{') {
        let mut legacy: Snapshot =
            serde_json::from_slice(bytes).map_err(|_| AuditError::Corrupt)?;
        let audit = std::mem::take(&mut legacy.audit);
        let outbox = std::mem::take(&mut legacy.outbox);
        legacy.audit = audit
            .into_values()
            .map(|e| (composite(&e.tenant_id, &e.event_id), e))
            .collect();
        legacy.outbox = outbox
            .into_values()
            .map(|d| (composite(&d.event.tenant_id, &d.event.event_id), d))
            .collect();
        return Ok(legacy);
    }
    Err(AuditError::Corrupt)
}

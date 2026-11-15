use context_domain::{
    digest::{ContentDigest, DigestBuilder},
    errors::DomainError,
    ids::{ContextItemId, ContextVersionId},
    version::{payload_digest, ContextVersion},
};

// Golden vectors were produced independently with Python hashlib per the frozen profile.
#[test]
fn m1_digest_golden_vectors_match_frozen_profile() {
    assert_eq!(
        payload_digest(b"first").to_hex(),
        "97c0ad48d6abd87557ea959db96947030e0325cd17968c93938c6b2ab850b31a"
    );
    assert_eq!(
        DigestBuilder::new("x").field(b"").finish().to_hex(),
        "106613617b7ee67e2bd8426043c7e87433c6506050ad68f78b0742f910c4c489"
    );
}
#[test]
fn m1_digest_field_boundaries_are_unambiguous() {
    let a = DigestBuilder::new("x").field(b"ab").field(b"c").finish();
    let b = DigestBuilder::new("x").field(b"a").field(b"bc").finish();
    assert_eq!(
        a.to_hex(),
        "20a45230923336c0f5fae3252aa6748c4a3996b4e24597b040ff7edd2899bd81"
    );
    assert_ne!(a, b);
}
#[test]
fn m1_digest_domains_are_separated() {
    let a = DigestBuilder::new("one").field(b"same").finish();
    let b = DigestBuilder::new("two").field(b"same").finish();
    assert_ne!(a, b);
}
#[test]
fn m1_digest_hex_roundtrip_and_rejection() {
    let d = payload_digest(b"x");
    assert_eq!(ContentDigest::from_hex(&d.to_hex()).unwrap(), d);
    for bad in ["", "zz", &"g".repeat(64), &"a".repeat(63)] {
        assert_eq!(
            ContentDigest::from_hex(bad),
            Err(DomainError::IntegrityViolation)
        );
    }
}
#[test]
fn m1_version_digest_is_content_only_and_verifiable() {
    let v1 = ContextVersion::try_new(
        ContextVersionId::new(),
        ContextItemId::new(),
        1,
        None,
        b"first".to_vec(),
    )
    .unwrap();
    let v2 = ContextVersion::try_new(
        ContextVersionId::new(),
        ContextItemId::new(),
        1,
        None,
        b"first".to_vec(),
    )
    .unwrap();
    assert_eq!(v1.digest(), v2.digest());
    assert_eq!(v1.digest(), payload_digest(b"first"));
    assert!(v1.verify_integrity().is_ok());
}

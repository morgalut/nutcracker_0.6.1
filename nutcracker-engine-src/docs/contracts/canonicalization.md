# Canonical digest contract

## Frozen: `ctxeng.digest.v1` (binary framing) — implemented and tested

SHA-256 over:

```
"ctxeng.digest.v1" 0x00 | u64be(len(domain)) domain | { u64be(len(field)) field }*
```

* Every field is length-prefixed, so boundaries are unambiguous (`["ab","c"]` != `["a","bc"]`).
* `domain` separates object kinds; identical bytes under different domains never collide.
* Integers are encoded as 8-byte big-endian fields.
* Digests render as 64 lowercase hex characters.

Domains in use: `version.content` (payload bytes only), `assembly.manifest`, `audit.snapshot`.

Golden vectors were generated independently with Python `hashlib` and are asserted in
`crates/domain/context-domain/tests/digest_contract.rs`. Any change to this profile is a new profile
(`v2`), never an edit.

## NOT frozen: canonical JSON

M0 chose canonical JSON for `json` content parts. Key ordering, Unicode normalization, numeric
normalization (the `1e9999` fixture), and schema-version handling are still unspecified. Until
that profile is written and has gold vectors, cross-language (Rust/Python/Node) hash parity must
not be claimed, and no `json` content part digest exists.

## Limits

A digest is integrity evidence, not authentication. It detects accidental corruption; it does not
stop an attacker who can rewrite both data and digest. Guessable content should use a keyed digest
(not implemented).

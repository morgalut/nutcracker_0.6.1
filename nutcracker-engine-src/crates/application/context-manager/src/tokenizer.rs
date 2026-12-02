//! Optional exact token counting for OpenAI encodings, using the `tiktoken-rs` crate.
//! Vocabularies are embedded in the binary, so counting works offline (the Python `tiktoken`
//! package downloads them at first use). Exact for OpenAI models only; for other providers it is an
//! approximation, and callers should say so (Anthropic documents that its newer tokenizers produce
//! different, usually higher, counts).
use crate::error::Error;

/// Encoding or model names accepted by [`count_tokens`] (model names such as "gpt-4o" also work).
pub const ENCODINGS: &[&str] = &["o200k_base", "cl100k_base", "p50k_base", "r50k_base"];

#[cfg(feature = "openai-tokenizers")]
pub fn count_tokens(name: &str, text: &str) -> Result<u64, Error> {
    use tiktoken_rs as t;
    let bpe: &'static t::CoreBPE = match name {
        "o200k_base" => t::o200k_base_singleton(),
        "cl100k_base" => t::cl100k_base_singleton(),
        "p50k_base" => t::p50k_base_singleton(),
        "r50k_base" => t::r50k_base_singleton(),
        other => t::bpe_for_model(other)
            .map_err(|_| Error::InvalidPolicy("unknown tokenizer encoding or model name"))?,
    };
    // `encode_ordinary`: special-token text inside untrusted content is counted as plain text.
    Ok(bpe.encode_ordinary(text).len() as u64)
}

#[cfg(not(feature = "openai-tokenizers"))]
pub fn count_tokens(_name: &str, _text: &str) -> Result<u64, Error> {
    Err(Error::InvalidPolicy(
        "this build has no built-in tokenizers (feature openai-tokenizers is off)",
    ))
}

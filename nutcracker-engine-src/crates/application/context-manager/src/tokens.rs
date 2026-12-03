//! Token estimation. This is a HEURISTIC, not a provider tokenizer. Callers who have an exact
//! count (from tiktoken, the provider's count endpoint, ...) should pass it; the engine then
//! marks the entry `exact` and the report says whether any figure is only an estimate.

/// ~4 ASCII bytes per token, plus one token per non-ASCII character (a conservative stand-in for
/// CJK and emoji, where bytes/4 would badly under-count). Never returns 0.
pub fn estimate_tokens(text: &str) -> u64 {
    let (mut ascii, mut other) = (0_u64, 0_u64);
    for c in text.chars() {
        if c.is_ascii() {
            ascii += 1;
        } else {
            other += 1;
        }
    }
    (ascii.div_ceil(4) + other).max(1)
}

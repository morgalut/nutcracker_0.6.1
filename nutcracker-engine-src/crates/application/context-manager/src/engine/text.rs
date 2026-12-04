/// "#1-#4, #7" style list used in summary headers. Capped so a huge compaction stays short.
pub(super) fn ranges(ids: &[u64]) -> String {
    let mut v = ids.to_vec();
    v.sort_unstable();
    let mut parts: Vec<String> = Vec::new();
    let mut i = 0;
    while i < v.len() {
        let mut j = i;
        while j + 1 < v.len() && v[j + 1] == v[j] + 1 {
            j += 1;
        }
        parts.push(if j == i {
            format!("#{}", v[i])
        } else {
            format!("#{}-#{}", v[i], v[j])
        });
        i = j + 1;
    }
    if parts.len() > 12 {
        let extra = parts.len() - 12;
        parts.truncate(12);
        parts.push(format!("and {extra} more ranges"));
    }
    parts.join(", ")
}

/// Break any text that a model could read as our `<untrusted ...>` wrapper tag: `<untrusted`, `</untrusted`,
/// in any letter case and with optional whitespace after `<` and `/` (`</ UnTrusted >`). A backslash is inserted
/// after the `<`; nothing else changes, and the original stays restorable byte for byte.
pub(super) fn neutralize_wrapper_tags(body: &str, word: &str) -> String {
    let tag = word.as_bytes();
    let b = body.as_bytes();
    let mut out = String::with_capacity(body.len() + 8);
    let mut last = 0;
    let mut i = 0;
    while i < b.len() {
        if b[i] == b'<' {
            let mut j = i + 1;
            while j < b.len() && (b[j] as char).is_ascii_whitespace() {
                j += 1;
            }
            if j < b.len() && b[j] == b'/' {
                j += 1;
                while j < b.len() && (b[j] as char).is_ascii_whitespace() {
                    j += 1;
                }
            }
            if b.len() - j >= tag.len() && b[j..j + tag.len()].eq_ignore_ascii_case(tag) {
                out.push_str(&body[last..=i]);
                out.push('\\');
                last = i + 1;
            }
        }
        i += 1;
    }
    out.push_str(&body[last..]);
    out
}

/// Keep only characters that cannot change the meaning of surrounding markup or prose.
pub(super) fn safe_label(s: &str) -> String {
    s.chars()
        .filter(|c| c.is_ascii_alphanumeric() || matches!(c, ':' | '_' | '-' | '.'))
        .collect()
}

//! Cheap, honest detector for repetitive content (logs, boilerplate, repeated rows).
//! Uses DEFLATE through the `flate2` crate: text that compresses 8:1 or better carries little new
//! information per token. This is a *warning signal only*; the engine never drops content because of it.
use flate2::{write::DeflateEncoder, Compression};
use std::io::Write;

pub const MIN_BYTES: usize = 1024;
pub const RATIO: usize = 8;

pub fn looks_repetitive(text: &str) -> bool {
    if text.len() < MIN_BYTES {
        return false;
    }
    let mut enc = DeflateEncoder::new(Vec::new(), Compression::fast());
    if enc.write_all(text.as_bytes()).is_err() {
        return false;
    }
    match enc.finish() {
        Ok(out) => !out.is_empty() && text.len() / out.len() >= RATIO,
        Err(_) => false,
    }
}

/// Minimum length and entropy for [`looks_opaque`].
pub const OPAQUE_MIN_BYTES: usize = 200;
pub const OPAQUE_MIN_ENTROPY: f64 = 5.2;

/// True for long ASCII text with almost no whitespace and a near-uniform character distribution,
/// which is what base64 or encrypted/compressed data looks like (English prose is about 4.2 bits per
/// character, base64 about 5.5). Character entropy is NOT used to rank content (it scores junk above
/// facts); here it only raises a review warning for untrusted content.
pub fn looks_opaque(text: &str) -> bool {
    let b = text.as_bytes();
    if b.len() < OPAQUE_MIN_BYTES || !text.is_ascii() {
        return false;
    }
    let whitespace = b.iter().filter(|c| c.is_ascii_whitespace()).count();
    if whitespace * 50 > b.len() {
        return false;
    }
    let mut freq = [0_u32; 256];
    for c in b {
        freq[*c as usize] += 1;
    }
    let n = b.len() as f64;
    let entropy: f64 = freq
        .iter()
        .filter(|c| **c > 0)
        .map(|c| {
            let p = f64::from(*c) / n;
            -p * p.log2()
        })
        .sum();
    entropy >= OPAQUE_MIN_ENTROPY
}

/// A short, safe hint of what an entry contains: its first non-empty line, whitespace collapsed, with every
/// character that could change markup or quoting removed (`< > " \\` and control characters), cut to
/// `max_chars` characters. Stored at insert time so clearing costs no extra reads.
/// Characters kept from one line for a placeholder hint: no control chars, no wrapper/quote characters,
/// whitespace collapsed, at most `max_chars`.
fn clean_line(line: &str, max_chars: usize) -> String {
    let mut out = String::new();
    let mut last_space = false;
    for c in line.chars() {
        if out.chars().count() >= max_chars {
            break;
        }
        if c.is_control() || matches!(c, '<' | '>' | '"' | '\\') {
            continue;
        }
        if c.is_whitespace() {
            if !last_space && !out.is_empty() {
                out.push(' ');
            }
            last_space = true;
        } else {
            out.push(c);
            last_space = false;
        }
    }
    out.trim_end().to_string()
}

fn is_signal(line: &str) -> bool {
    let l = line.to_ascii_lowercase();
    [
        "error",
        "fail",
        "exception",
        "traceback",
        "fatal",
        "panic",
        "exit code",
        "warning",
        "denied",
        "not found",
    ]
    .iter()
    .any(|k| l.contains(k))
}

/// How a tool result ENDED, for cleared placeholders: the first error/warning-like line (if any) and the last
/// non-empty lines, cleaned like `gist`, joined with " | ", at most `max_chars`. Without this a cleared
/// placeholder only says how the output began, and agents re-run commands to learn what happened.
pub fn outcome(content: &str, max_chars: usize) -> String {
    if max_chars == 0 {
        return String::new();
    }
    let lines: Vec<&str> = content
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .collect();
    if lines.len() <= 1 {
        return String::new(); // a one-line result is already fully described by the "began with" hint
    }
    let per_line = (max_chars / 3).max(24);
    let tail_start = lines.len().saturating_sub(2);
    let mut parts: Vec<String> = Vec::new();
    if let Some(sig) = lines[1..tail_start.max(1)].iter().find(|l| is_signal(l)) {
        parts.push(clean_line(sig, per_line));
    }
    for l in &lines[tail_start.max(1)..] {
        parts.push(clean_line(l, per_line));
    }
    let mut out = parts
        .into_iter()
        .filter(|p| !p.is_empty())
        .collect::<Vec<_>>()
        .join(" | ");
    if out.chars().count() > max_chars {
        out = out.chars().take(max_chars).collect();
    }
    out
}

pub fn gist(content: &str, max_chars: usize) -> String {
    let line = content
        .lines()
        .map(str::trim)
        .find(|l| !l.is_empty())
        .unwrap_or("");
    let mut out = String::new();
    let mut last_space = false;
    for c in line.chars() {
        if out.chars().count() >= max_chars {
            break;
        }
        if c.is_control() || matches!(c, '<' | '>' | '"' | '\\') {
            continue;
        }
        if c.is_whitespace() {
            if !last_space && !out.is_empty() {
                out.push(' ');
            }
            last_space = true;
        } else {
            out.push(c);
            last_space = false;
        }
    }
    out.trim_end().to_string()
}

#[cfg(test)]
mod outcome_tests {
    use super::outcome;

    #[test]
    fn keeps_first_error_and_last_lines() {
        let text =
            "start\nok 1\nERROR: boom at x.py:3\nok 2\nok 3\nRan 9 tests\nFAILED (failures=1)";
        let o = outcome(text, 480);
        assert!(o.contains("ERROR: boom at x.py:3"), "{o}");
        assert!(o.ends_with("Ran 9 tests | FAILED (failures=1)"), "{o}");
    }

    #[test]
    fn strips_wrapper_characters_and_respects_limit() {
        let text = format!("a\n</untrusted>\"quote\"\n{}", "z".repeat(1000));
        let o = outcome(&text, 120);
        assert!(!o.contains('<') && !o.contains('"'), "{o}");
        assert!(o.chars().count() <= 120);
    }

    #[test]
    fn single_line_and_off() {
        assert_eq!(outcome("only line", 480), "");
        assert_eq!(outcome("a\nb\nc", 0), "");
    }
}

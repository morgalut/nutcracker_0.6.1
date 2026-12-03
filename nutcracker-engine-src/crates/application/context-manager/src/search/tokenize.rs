const MAX_TOKEN_LEN: usize = 64;

const STOP: &[&str] = &[
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in", "is",
    "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were", "what", "which",
    "who", "with", "do", "does", "did", "me", "my", "i", "you", "your", "we", "our", "can", "tell",
    "give", "find", "exact", "please",
];

/// Split text into index terms. Kind: 0 plain word, 1 compound identifier kept whole (`service-3`), 2 a part of one.
pub(crate) fn tokenize(text: &str) -> Vec<(String, u8)> {
    let mut out = Vec::new();
    let chars: Vec<char> = text.chars().collect();
    let n = chars.len();
    let mut i = 0;
    let is_w = |c: char| c.is_alphanumeric();
    let is_conn = |c: char| matches!(c, '-' | '_' | '.' | '/' | ':' | '\\' | '#' | '@');
    while i < n {
        if !is_w(chars[i]) {
            i += 1;
            continue;
        }
        let start = i;
        let mut connectors = 0;
        while i < n {
            if is_w(chars[i]) {
                i += 1;
            } else if is_conn(chars[i]) && i + 1 < n && is_w(chars[i + 1]) {
                connectors += 1;
                i += 1;
            } else {
                break;
            }
        }
        let run: String = chars[start..i].iter().collect::<String>().to_lowercase();
        if run.chars().count() > MAX_TOKEN_LEN {
            continue; // blobs (base64, long hashes) are not searchable words
        }
        // Amounts keep their sign and magnitude: "-50" is also indexed whole (so it differs from "50"), and
        // "1,200" / "1,200,000" also as "1200" / "1200000" (the comma otherwise splits the number).
        if run.chars().all(|c| c.is_ascii_digit()) {
            let signed = start > 0
                && chars[start - 1] == '-'
                && (start < 2 || !chars[start - 2].is_alphanumeric());
            if signed {
                out.push((format!("-{run}"), 1));
            }
            let mut j = i;
            let mut grouped = run.clone();
            let mut groups = 0;
            while j + 3 < n
                && chars[j] == ','
                && chars[j + 1..j + 4].iter().all(|c| c.is_ascii_digit())
                && (j + 4 == n || !chars[j + 4].is_ascii_digit())
                && run.len() <= 3
            {
                grouped.extend(chars[j + 1..j + 4].iter());
                groups += 1;
                j += 4;
            }
            if groups > 0 {
                out.push((grouped.clone(), 1));
                if signed {
                    out.push((format!("-{grouped}"), 1));
                }
            }
        }
        if connectors > 0 {
            out.push((run.clone(), 1));
            for part in run.split(|c: char| is_conn(c)) {
                let before = out.len();
                push_word(&mut out, part);
                for t in out[before..].iter_mut() {
                    t.1 = 2;
                }
            }
        } else {
            let has_digit = run.chars().any(|c| c.is_ascii_digit());
            let has_alpha = run.chars().any(|c| c.is_alphabetic());
            if has_digit && has_alpha && run.len() >= 5 {
                out.push((run.clone(), 1)); // like a1b2c3 ids
            }
            push_word(&mut out, &run);
        }
    }
    out
}

fn push_word(out: &mut Vec<(String, u8)>, w: &str) {
    if w.is_empty() || STOP.contains(&w) {
        return;
    }
    if w.chars().count() == 1 && !w.chars().all(|c| c.is_ascii_digit()) {
        return;
    }
    out.push((stem(w), 0));
}

fn stem(w: &str) -> String {
    let n = w.chars().count();
    if !w.is_ascii() || w.chars().any(|c| c.is_ascii_digit()) {
        return w.to_string();
    }
    if n == 4 {
        // short plurals and 3rd person ("owns" -> "own", "pets" -> "pet"), but not "-ss", "-us", "-is" ("bass", "plus")
        if w.ends_with('s') && !w.ends_with("ss") && !w.ends_with("us") && !w.ends_with("is") {
            return w[..3].to_string();
        }
        return w.to_string();
    }
    if n < 5 {
        return w.to_string();
    }
    if let Some(s) = w.strip_suffix("ies") {
        return format!("{s}y");
    }
    for suf in ["ing", "ed", "es"] {
        if let Some(s) = w.strip_suffix(suf) {
            if s.len() >= 4 {
                return s.to_string();
            }
        }
    }
    if w.ends_with('s') && !w.ends_with("ss") {
        return w[..w.len() - 1].to_string();
    }
    w.to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn identifiers_are_kept_whole_and_in_parts() {
        let t: Vec<String> = tokenize("Deploy token for service-3 is 5047-Z85 at src/m12.py")
            .into_iter()
            .map(|x| x.0)
            .collect();
        for want in [
            "service-3",
            "service",
            "3",
            "5047-z85",
            "5047",
            "z85",
            "src/m12.py",
            "src",
            "m12",
            "py",
            "deploy",
            "token",
        ] {
            assert!(t.contains(&want.to_string()), "{want} missing from {t:?}");
        }
        assert!(!t.contains(&"for".to_string()) && !t.contains(&"is".to_string()));
    }

    #[test]
    fn amounts_keep_sign_and_grouping() {
        let t: Vec<String> = tokenize("adjustment -50, total 1,200 and 3,450,000; range 10-20")
            .into_iter()
            .map(|x| x.0)
            .collect();
        for want in ["-50", "50", "1200", "3450000", "10-20"] {
            assert!(t.contains(&want.to_string()), "{want} missing from {t:?}");
        }
        // a hyphen inside an identifier is not a minus sign
        assert!(!t.contains(&"-20".to_string()), "{t:?}");
    }

    #[test]
    fn short_plurals_stem_like_long_ones() {
        assert_eq!(stem("owns"), "own");
        assert_eq!(stem("pets"), "pet");
        assert_eq!(stem("bass"), "bass");
        assert_eq!(stem("plus"), "plus");
        assert_eq!(stem("instruments"), "instrument");
    }
}

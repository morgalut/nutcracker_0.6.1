use super::{tokenize, SearchIndex};
use rustc_hash::FxHashMap;

impl SearchIndex {
    /// Query terms with weights: exact vocabulary hits weigh 1.0; unknown words are expanded to near matches.
    pub(super) fn expand(&self, query: &str) -> Vec<(u32, f64)> {
        let mut w: FxHashMap<u32, f64> = FxHashMap::default();
        for (tok, kind) in tokenize(query) {
            // a whole identifier is strong evidence; its parts, and bare numbers, are weak
            let base = match kind {
                1 => 1.6,
                2 if tok.chars().all(|c| c.is_ascii_digit()) => 0.25,
                2 => 0.6,
                _ if tok.chars().all(|c| c.is_ascii_digit()) => 0.5,
                _ => 1.0,
            };
            if let Some(&id) = self.vocab.get(tok.as_str()) {
                let e = w.entry(id).or_insert(0.0);
                *e = e.max(base);
            } else if tok.chars().count() >= 4 {
                let mut near: Vec<(u32, usize)> = Vec::new();
                for (i, name) in self.names.iter().enumerate() {
                    if self.postings[i].is_empty() {
                        continue;
                    }
                    let ok = name.starts_with(tok.as_str())
                        || (name.len().abs_diff(tok.len()) <= 1
                            && name.as_bytes().first() == tok.as_bytes().first()
                            && within_one_edit(name.as_bytes(), tok.as_bytes()));
                    if ok {
                        near.push((i as u32, self.postings[i].len()));
                    }
                }
                near.sort_by_key(|x| x.1);
                for (id, _) in near.into_iter().take(4) {
                    let e = w.entry(id).or_insert(0.0);
                    *e = e.max(0.6 * base.min(1.0));
                }
            }
        }
        let mut v: Vec<_> = w.into_iter().collect();
        v.sort_by_key(|x| x.0);
        v
    }
}

fn within_one_edit(a: &[u8], b: &[u8]) -> bool {
    if a == b {
        return true;
    }
    let (s, l) = if a.len() <= b.len() { (a, b) } else { (b, a) };
    if l.len() - s.len() > 1 {
        return false;
    }
    let mut i = 0;
    while i < s.len() && s[i] == l[i] {
        i += 1;
    }
    if s.len() == l.len() {
        // one substitution, or one adjacent transposition
        i += 1;
        if s[i.min(s.len())..] == l[i.min(l.len())..] {
            return true;
        }
        return i < s.len() && s[i - 1] == l[i] && s[i] == l[i - 1] && s[i + 1..] == l[i + 1..];
    }
    s[i..] == l[i + 1..]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn one_edit_matching() {
        assert!(within_one_edit(b"deploy", b"deploi"));
        assert!(within_one_edit(b"deploy", b"depoly"));
        assert!(within_one_edit(b"deploy", b"deploys"));
        assert!(!within_one_edit(b"deploy", b"employ"));
    }
}

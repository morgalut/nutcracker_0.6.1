/// A short window of `text` around the best-matching query term, for showing why an entry matched.
pub(crate) fn snippet(text: &str, matched: &[String], width: usize) -> String {
    let take = |from: usize| -> String {
        let s: String = text.chars().skip(from).take(width).collect();
        s.split_whitespace().collect::<Vec<_>>().join(" ")
    };
    if !text.is_ascii() {
        return take(0);
    }
    let lower = text.to_ascii_lowercase();
    let mut best: Option<usize> = None;
    // prefer the longest (most specific) matched term that occurs literally
    let mut ms: Vec<&String> = matched.iter().collect();
    ms.sort_by_key(|m| std::cmp::Reverse(m.len()));
    for m in ms {
        if let Some(p) = lower.find(m.as_str()) {
            best = Some(p);
            break;
        }
    }
    match best {
        Some(p) => take(p.saturating_sub(width / 3)),
        None => take(0),
    }
}

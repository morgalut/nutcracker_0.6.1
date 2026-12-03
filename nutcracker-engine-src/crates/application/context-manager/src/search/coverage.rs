use super::{tokenize, SearchIndex, COMMON_SHARE};
use rustc_hash::FxHashSet;

/// Question and function words that carry no subject. Only `coverage` skips them; indexing and ranking are unchanged.
const COVERAGE_STOP: &[&str] = &[
    "how",
    "many",
    "much",
    "when",
    "where",
    "why",
    "whose",
    "whom",
    "there",
    "their",
    "they",
    "them",
    "been",
    "will",
    "would",
    "should",
    "could",
    "about",
    "into",
    "than",
    "then",
    "also",
    "just",
    "all",
    "any",
    "some",
    "not",
    "no",
    "yes",
    "now",
    "ago",
    "since",
    "last",
    "first",
    "currently",
    "current",
    "recently",
    "know",
    "remember",
    "said",
    "mention",
    "mentioned",
    "told",
    "tell",
    "ever",
    "before",
    "after",
    "if",
    "so",
    "but",
    "am",
    "he",
    "she",
    "his",
    "her",
    "us",
    "up",
    "out",
    "get",
    "got",
    "go",
    "went",
    "one",
    "two",
    "time",
    "day",
    "days",
    "week",
    "weeks",
];

impl SearchIndex {
    /// Coverage of the informative terms of `text` by the documents `in_view` (pinned documents excluded on both
    /// sides, since the task trivially contains its own words). Returns (terms present in the history, terms present
    /// in the view, idf-weighted coverage in [0, 1]). A term the history never contains counts with the highest idf,
    /// so a question about something never mentioned scores low: the cue for abstaining.
    pub(crate) fn coverage(
        &self,
        text: &str,
        in_view: &[u32],
        pinned: &[u32],
    ) -> (usize, usize, f64) {
        let mut seen: FxHashSet<String> = FxHashSet::default();
        let (mut num, mut den) = (0.0_f64, 0.0_f64);
        let (mut in_hist, mut in_v) = (0usize, 0usize);
        let max_idf = self.idf(0);
        for (tok, kind) in tokenize(text) {
            if kind == 2 || COVERAGE_STOP.contains(&tok.as_str()) || !seen.insert(tok.clone()) {
                continue; // identifier parts count through the whole identifier; question words say nothing
            }
            let Some(&t) = self.vocab.get(tok.as_str()) else {
                den += max_idf;
                continue;
            };
            let p = &self.postings[t as usize];
            let outside: Vec<u32> = p
                .iter()
                .map(|x| x.0)
                .filter(|d| !pinned.contains(d))
                .collect();
            if outside.is_empty() {
                den += max_idf;
                continue;
            }
            if outside.len() as f64 > self.live as f64 * COMMON_SHARE && self.live >= 20 {
                continue; // a word in most entries says nothing about coverage
            }
            let w = self.idf(outside.len());
            den += w;
            in_hist += 1;
            if outside.iter().any(|d| in_view.contains(d)) {
                num += w;
                in_v += 1;
            }
        }
        (in_hist, in_v, if den > 0.0 { num / den } else { 1.0 })
    }
}

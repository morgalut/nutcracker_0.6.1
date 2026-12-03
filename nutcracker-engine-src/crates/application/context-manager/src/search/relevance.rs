use super::{lexical::bm25_tf, links::MAX_ENTITY_DF, SearchIndex, COMMON_SHARE};
use rustc_hash::FxHashMap;

impl SearchIndex {
    /// Task-relevance of every eligible entry, for `build_with(focus)`: normalised BM25 of the task terms (weight 1)
    /// and query terms (weight `wq`), then `hops` rounds of spreading through rare shared identifiers
    /// (`s_k(u) = max(s_{k-1}(u), gamma * s_{k-1}(v) * idf(e) / idf_max)` for an identifier `e` in both `u` and `v`).
    /// Returns doc index -> score in [0, 1]; entries that never match are absent (score 0).
    /// Cost: the postings of the query terms plus, per seed, the postings of its rare identifiers.
    pub(crate) fn relevance(
        &self,
        task: &str,
        query: &str,
        wq: f64,
        hops: usize,
        gamma: f64,
        eligible: &dyn Fn(u32) -> bool,
    ) -> FxHashMap<u32, f64> {
        let mut weights: FxHashMap<u32, f64> = FxHashMap::default();
        for (t, w) in self.expand(task) {
            weights.insert(t, w);
        }
        for (t, w) in self.expand(query) {
            let e = weights.entry(t).or_insert(0.0);
            *e = e.max(w * wq);
        }
        let mut raw: FxHashMap<u32, f64> = FxHashMap::default();
        if self.live == 0 || weights.is_empty() {
            return raw;
        }
        let avg = self.avg_len();
        let common_df = ((self.live as f64 * COMMON_SHARE) as usize).max(50);
        for (&t, &qw) in &weights {
            let p = &self.postings[t as usize];
            if p.is_empty() || p.len() > common_df {
                continue; // a word in most entries ranks nothing and would make the cost linear
            }
            let idf = self.idf(p.len());
            for &(d, tf) in p {
                if eligible(d) {
                    *raw.entry(d).or_insert(0.0) +=
                        qw * idf * bm25_tf(tf as f64, self.docs[d as usize].len as f64, avg);
                }
            }
        }
        let top = raw.values().copied().fold(0.0_f64, f64::max);
        if top <= 0.0 {
            return FxHashMap::default();
        }
        let mut rel: FxHashMap<u32, f64> = raw.into_iter().map(|(d, v)| (d, v / top)).collect();
        let idf_max = self.idf(2).max(1e-9);
        for _ in 0..hops {
            let mut next = rel.clone();
            for (&v, &sv) in &rel {
                if sv < 0.2 {
                    continue;
                }
                let Some(doc) = self.docs.get(v as usize) else {
                    continue;
                };
                for &(t, _) in &doc.terms {
                    if !self.entity[t as usize] {
                        continue;
                    }
                    let p = &self.postings[t as usize];
                    if p.len() < 2 || p.len() > MAX_ENTITY_DF {
                        continue;
                    }
                    let w = gamma * sv * (self.idf(p.len()) / idf_max).min(1.0);
                    for &(u, _) in p {
                        if u != v && eligible(u) {
                            let e = next.entry(u).or_insert(0.0);
                            if w > *e {
                                *e = w;
                            }
                        }
                    }
                }
            }
            rel = next;
        }
        rel
    }
}

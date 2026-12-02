use super::{lexical::bm25_tf, Links, RawHit, SearchIndex, COMMON_SHARE};
use rustc_hash::{FxHashMap, FxHashSet};

pub(super) fn retain_top_scores(scores: &mut Vec<(u32, f64)>, limit: usize) {
    let order = |a: &(u32, f64), b: &(u32, f64)| b.1.partial_cmp(&a.1).unwrap().then(b.0.cmp(&a.0));
    if scores.len() > limit {
        scores.select_nth_unstable_by(limit, order);
        scores.truncate(limit);
    }
    scores.sort_unstable_by(order);
}

const CANDIDATES: usize = 400;
const SEEDS: usize = 24;
const GRAPH_SEEDS: usize = 4;
/// Largest graph bonus, as a share of the best fused score (so a neighbour never outranks a strong direct hit).
const GRAPH_SHARE: f64 = 0.45;

impl SearchIndex {
    pub(crate) fn search(
        &self,
        query: &str,
        limit: usize,
        links: &dyn Links,
        mask: u8,
        dense_q: Option<&[f32]>,
    ) -> Vec<RawHit> {
        let q = self.expand(query);
        if (q.is_empty() && dense_q.is_none()) || self.live == 0 {
            return Vec::new();
        }
        let avg = self.avg_len();
        // --- candidates from the rarer query terms
        let mut cand: FxHashMap<u32, f64> = FxHashMap::default();
        let common_df = (self.live as f64 * COMMON_SHARE) as usize;
        for &(t, qw) in &q {
            let p = &self.postings[t as usize];
            if p.is_empty() || p.len() > common_df.max(50) {
                continue;
            }
            let idf = self.idf(p.len());
            for &(d, tf) in p {
                if !links.searchable(d) {
                    continue;
                }
                *cand.entry(d).or_insert(0.0) +=
                    qw * idf * bm25_tf(tf as f64, self.docs[d as usize].len as f64, avg);
            }
        }
        if cand.is_empty() {
            // every query word is common: score by the postings anyway (bounded by the largest list)
            for &(t, qw) in &q {
                let p = &self.postings[t as usize];
                let idf = self.idf(p.len());
                for &(d, tf) in p {
                    if links.searchable(d) {
                        *cand.entry(d).or_insert(0.0) +=
                            qw * idf * bm25_tf(tf as f64, self.docs[d as usize].len as f64, avg);
                    }
                }
            }
        }
        let dense: Vec<(u32, f64)> = match dense_q {
            Some(dq) if mask & 8 != 0 => self.dense_scores(dq, links, 50),
            _ => Vec::new(),
        };
        if cand.is_empty() && dense.is_empty() {
            return Vec::new();
        }
        // the common terms still count for candidates we already have
        for &(t, qw) in &q {
            let p = &self.postings[t as usize];
            if p.len() > common_df.max(50) {
                let idf = self.idf(p.len());
                for (d, s) in cand.iter_mut() {
                    if let Ok(i) = p.binary_search_by_key(d, |x| x.0) {
                        *s += qw
                            * idf
                            * bm25_tf(p[i].1 as f64, self.docs[*d as usize].len as f64, avg);
                    }
                }
            }
        }
        let mut bm: Vec<(u32, f64)> = cand.into_iter().collect();
        retain_top_scores(&mut bm, CANDIDATES);

        // --- cosine over TF-IDF vectors for the candidates
        let qvec: FxHashMap<u32, f64> = q
            .iter()
            .map(|&(t, w)| (t, w * self.idf(self.postings[t as usize].len().max(1))))
            .collect();
        let qnorm = qvec.values().map(|x| x * x).sum::<f64>().sqrt().max(1e-9);
        let mut cos: Vec<(u32, f64)> = bm
            .iter()
            .map(|&(d, _)| {
                let doc = &self.docs[d as usize];
                let mut dot = 0.0;
                let mut norm = 0.0;
                for &(t, tf) in &doc.terms {
                    let w =
                        (1.0 + (tf as f64).ln()) * self.idf(self.postings[t as usize].len().max(1));
                    norm += w * w;
                    if let Some(qw) = qvec.get(&t) {
                        dot += w * qw;
                    }
                }
                (d, dot / (norm.sqrt().max(1e-9) * qnorm))
            })
            .collect();
        cos.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(b.0.cmp(&a.0)));

        // --- score-aware fusion: each ranker's score relative to its own best, so a clear lead stays a clear lead
        // (rank-only fusion would flatten "the one entry with the whole identifier" into "one of the top five")
        let use_cos = mask & 2 != 0;
        let use_kw = mask & 1 != 0;
        let bm_top = bm.first().map(|x| x.1).unwrap_or(1.0).max(1e-12);
        let cos_top = cos.iter().map(|x| x.1).fold(0.0_f64, f64::max).max(1e-12);
        let cos_of: FxHashMap<u32, f64> = cos.iter().cloned().collect();
        let rank_cos: FxHashMap<u32, usize> =
            cos.iter().enumerate().map(|(i, x)| (x.0, i + 1)).collect();
        let rank_bm: FxHashMap<u32, usize> =
            bm.iter().enumerate().map(|(i, x)| (x.0, i + 1)).collect();
        let use_dense = !dense.is_empty();
        let dense_of: FxHashMap<u32, f64> = dense.iter().cloned().collect();
        let dense_top = dense.first().map(|x| x.1).unwrap_or(1.0).max(1e-12);
        let rank_dense: FxHashMap<u32, usize> = dense
            .iter()
            .enumerate()
            .map(|(i, x)| (x.0, i + 1))
            .collect();
        let w_kw = if use_kw { 1.0 } else { 0.0 };
        let w_cos = if use_cos { 0.8 } else { 0.0 };
        let w_dense = if use_dense { 1.0 } else { 0.0 };
        let unit = w_kw
            + w_cos
            + w_dense
            + if !use_kw && !use_cos && !use_dense {
                1.0
            } else {
                0.0
            };
        let mut seed: Vec<(u32, f64)> = bm
            .iter()
            .map(|&(d, b)| {
                let direct = if !use_kw && !use_cos && !use_dense {
                    b / bm_top
                } else {
                    w_kw * b / bm_top
                        + w_cos * cos_of[&d] / cos_top
                        + w_dense * dense_of.get(&d).copied().unwrap_or(0.0) / dense_top
                };
                (d, direct)
            })
            .collect();
        // The lexical cap applies only to lexical candidates. Dense hits also seed graph expansion.
        seed.extend(
            dense
                .iter()
                .filter(|(doc, _)| !rank_bm.contains_key(doc))
                .map(|&(doc, score)| (doc, score / dense_top)),
        );
        seed.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(b.0.cmp(&a.0)));
        seed.truncate(SEEDS);
        let top = seed.first().map(|x| x.1).unwrap_or(1.0).max(1e-12);
        // The graph is a bonus for neighbours of the few best hits, never an independent ranking: it can lift the
        // call that produced a matching result, or the result of a matching call, but not outrank a strong direct hit.
        let mut graph: FxHashMap<u32, f64> = FxHashMap::default();
        if mask & 4 != 0 {
            for &(d, s) in seed.iter().take(GRAPH_SEEDS) {
                let strength = s / top;
                let mut nb = links.neighbours(d);
                nb.extend(self.shared_identifier_neighbours(d));
                for (n, w) in nb {
                    if n != d && links.searchable(n) {
                        let e = graph.entry(n).or_insert(0.0);
                        *e = e.max(strength * w);
                    }
                }
            }
        }

        // --- final scores
        let mut all: FxHashSet<u32> = FxHashSet::default();
        all.extend(bm.iter().map(|x| x.0));
        all.extend(dense_of.keys());
        all.extend(graph.keys());
        let bm_of: FxHashMap<u32, f64> = bm.iter().cloned().collect();
        let qterms: Vec<u32> = q.iter().map(|x| x.0).collect();
        let mut hits: Vec<RawHit> = all
            .into_iter()
            .map(|d| {
                let mut s = 0.0;
                let mut ch = Vec::new();
                if let Some(&b) = bm_of.get(&d) {
                    if use_kw {
                        s += w_kw * b / bm_top;
                        if b > 0.0 {
                            ch.push(("keywords", rank_bm[&d]));
                        }
                    }
                    if use_cos {
                        s += w_cos * cos_of[&d] / cos_top;
                        if b > 0.0 {
                            ch.push(("cosine", rank_cos[&d]));
                        }
                    }
                    if !use_kw && !use_cos && !use_dense {
                        s += b / bm_top;
                    }
                }
                if let Some(&ds) = dense_of.get(&d) {
                    s += w_dense * ds / dense_top;
                    ch.push(("dense", rank_dense[&d]));
                }
                if let Some(&g) = graph.get(&d) {
                    s += GRAPH_SHARE * unit * g;
                    ch.push(("graph", (g * 100.0).round() as usize));
                }
                let doc = &self.docs[d as usize];
                let matched = qterms
                    .iter()
                    .filter(|&&t| doc.terms.binary_search_by_key(&t, |x| x.0).is_ok())
                    .map(|t| self.names[*t as usize].to_string())
                    .collect();
                RawHit {
                    doc: d,
                    score: s,
                    channels: ch,
                    matched,
                }
            })
            .collect();
        hits.sort_by(|a, b| {
            b.score
                .partial_cmp(&a.score)
                .unwrap()
                .then(b.doc.cmp(&a.doc))
        });
        hits.truncate(limit);
        hits
    }
}

#[cfg(test)]
mod tests {
    use super::retain_top_scores;

    #[test]
    fn partial_top_k_matches_full_sort_with_ties_and_near_ties() {
        let candidates: Vec<_> = (0..4096)
            .map(|i| (i * 13 % 4096, 1.0 + f64::EPSILON * f64::from(i % 11)))
            .collect();
        let mut sorted = candidates.clone();
        sorted.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(b.0.cmp(&a.0)));
        for k in [0, 1, 50, 400, 4095, 4096, 4097] {
            let mut selected = candidates.clone();
            retain_top_scores(&mut selected, k);
            assert_eq!(selected, sorted[..k.min(sorted.len())]);
        }
    }
}

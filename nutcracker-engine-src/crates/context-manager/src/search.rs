//! Local hybrid retrieval over the stored entries.
//!
//! The model (or the developer) often needs to find *which* stored entry holds a detail without knowing the
//! exact words. This index answers that offline, with no model call and no new dependency:
//!
//! 1. **Keywords (BM25)** over identifier-aware tokens, so `service-3`, `5047-Z85`, `src/m12.py` are searchable
//!    both whole and in parts, with light stemming and typo/prefix expansion for words the index has not seen.
//! 2. **Cosine similarity** (TF-IDF vectors) re-ranks the keyword candidates, which favours short, focused
//!    entries over long logs that merely mention a word.
//! 3. **Connection graph**: a score spreads from the best hits to their neighbours — the call/result pair,
//!    derived-from and summary links, adjacent turns, and entries that share a rare identifier — so a question
//!    about a result also surfaces the call that produced it and vice versa.
//!
//! The three rankings are fused with reciprocal-rank fusion. The index is *derived* data: it is rebuilt by
//! replaying the journal (so `save`/`load` need nothing extra), it is incremental, and a query costs time
//! proportional to the postings of the query's rare words, not to the size of the session.
use rustc_hash::{FxHashMap, FxHashSet};

const K1: f64 = 1.2;
const B: f64 = 0.75;
const MAX_TOKEN_LEN: usize = 64;
const CANDIDATES: usize = 400;
const SEEDS: usize = 24;
const GRAPH_SEEDS: usize = 4;
/// Largest graph bonus, as a share of the best fused score (so a neighbour never outranks a strong direct hit).
const GRAPH_SHARE: f64 = 0.45;
/// A word in more than this share of entries adds almost nothing to ranking and is not used to find candidates.
const COMMON_SHARE: f64 = 0.5;
/// An identifier shared by more entries than this is not a useful connection.
const MAX_ENTITY_DF: usize = 25;

const STOP: &[&str] = &[
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in", "is",
    "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "were", "what", "which",
    "who", "with", "do", "does", "did", "me", "my", "i", "you", "your", "we", "our", "can", "tell",
    "give", "find", "exact", "please",
];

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

#[derive(Default)]
struct Doc {
    /// (term, tf) sorted by term id; also the forward index used for cosine and graph links.
    terms: Vec<(u32, u16)>,
    len: u32,
    live: bool,
}

#[derive(Default)]
pub(crate) struct SearchIndex {
    vocab: FxHashMap<Box<str>, u32>,
    names: Vec<Box<str>>,
    entity: Vec<bool>,
    /// Per term: (doc index, tf), sorted by doc index.
    postings: Vec<Vec<(u32, u16)>>,
    docs: Vec<Doc>,
    total_len: u64,
    live: usize,
    /// Optional dense vectors (supplied by the caller's embedder), flat, L2-normalised, `dense_dim` floats each.
    /// One entry can own several chunk vectors; removed chunks are tombstoned (`owner == u32::MAX`).
    dense_dim: usize,
    dense_vecs: Vec<f32>,
    dense_owner: Vec<u32>,
}

/// One ranked result before the engine adds text-derived fields.
#[derive(Debug, Clone)]
pub struct RawHit {
    pub doc: u32,
    pub score: f64,
    pub channels: Vec<(&'static str, usize)>,
    pub matched: Vec<String>,
}

/// How the engine tells the index about structural links between entries (doc indexes, not ids).
pub(crate) trait Links {
    fn neighbours(&self, doc: u32) -> Vec<(u32, f64)>;
    fn searchable(&self, doc: u32) -> bool;
}

impl SearchIndex {
    fn term_id(&mut self, t: &str, entity: bool) -> u32 {
        if let Some(&id) = self.vocab.get(t) {
            if entity {
                self.entity[id as usize] = true;
            }
            return id;
        }
        let id = self.names.len() as u32;
        self.vocab.insert(t.into(), id);
        self.names.push(t.into());
        self.entity.push(entity);
        self.postings.push(Vec::new());
        id
    }

    pub(crate) fn index(&mut self, doc: u32, text: &str) {
        self.remove(doc);
        for o in self.dense_owner.iter_mut() {
            if *o == doc {
                *o = u32::MAX; // the text changed: its old vectors no longer describe it
            }
        }
        let mut tf: FxHashMap<u32, u16> = FxHashMap::default();
        let mut len = 0u32;
        for (tok, kind) in tokenize(text) {
            let id = self.term_id(&tok, kind == 1);
            let e = tf.entry(id).or_insert(0);
            *e = e.saturating_add(1);
            len += 1;
        }
        let mut terms: Vec<(u32, u16)> = tf.into_iter().collect();
        terms.sort_unstable();
        for &(t, f) in &terms {
            let p = &mut self.postings[t as usize];
            match p.binary_search_by_key(&doc, |x| x.0) {
                Ok(i) => p[i].1 = f,
                Err(i) => p.insert(i, (doc, f)),
            }
        }
        while self.docs.len() <= doc as usize {
            self.docs.push(Doc::default());
        }
        self.total_len += len as u64;
        self.live += 1;
        self.docs[doc as usize] = Doc {
            terms,
            len,
            live: true,
        };
    }

    /// Replace the chunk vectors of `doc`. Vectors must all have the same length as the first ever stored.
    pub(crate) fn set_vectors(
        &mut self,
        doc: u32,
        vectors: &[Vec<f32>],
    ) -> Result<(), &'static str> {
        for v in vectors {
            if v.is_empty() || v.iter().any(|x| !x.is_finite()) {
                return Err("vectors must be non-empty and finite");
            }
            if self.dense_dim != 0 && v.len() != self.dense_dim {
                return Err("vector length differs from the vectors already stored");
            }
        }
        for o in self.dense_owner.iter_mut() {
            if *o == doc {
                *o = u32::MAX;
            }
        }
        for v in vectors {
            if self.dense_dim == 0 {
                self.dense_dim = v.len();
            }
            let norm = v.iter().map(|x| x * x).sum::<f32>().sqrt();
            if norm <= 0.0 {
                continue;
            }
            self.dense_vecs.extend(v.iter().map(|x| x / norm));
            self.dense_owner.push(doc);
        }
        Ok(())
    }

    pub(crate) fn vector_docs(&self) -> usize {
        let mut seen: FxHashSet<u32> = FxHashSet::default();
        seen.extend(self.dense_owner.iter().filter(|o| **o != u32::MAX));
        seen.len()
    }

    /// Best chunk similarity per entry, top `n` above zero, searchable entries only.
    fn dense_scores(&self, q: &[f32], links: &dyn Links, n: usize) -> Vec<(u32, f64)> {
        if self.dense_dim == 0 || q.len() != self.dense_dim {
            return Vec::new();
        }
        let qn = q.iter().map(|x| x * x).sum::<f32>().sqrt();
        if qn <= 0.0 || q.iter().any(|x| !x.is_finite()) {
            return Vec::new();
        }
        let mut best: FxHashMap<u32, f32> = FxHashMap::default();
        for (i, owner) in self.dense_owner.iter().enumerate() {
            if *owner == u32::MAX || !links.searchable(*owner) {
                continue;
            }
            let v = &self.dense_vecs[i * self.dense_dim..(i + 1) * self.dense_dim];
            let sim = v.iter().zip(q).map(|(a, b)| a * b).sum::<f32>() / qn;
            let e = best.entry(*owner).or_insert(f32::MIN);
            if sim > *e {
                *e = sim;
            }
        }
        let mut v: Vec<(u32, f64)> = best
            .into_iter()
            .filter(|x| x.1 > 0.0)
            .map(|x| (x.0, x.1 as f64))
            .collect();
        v.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(b.0.cmp(&a.0)));
        v.truncate(n);
        v
    }

    pub(crate) fn remove(&mut self, doc: u32) {
        let Some(d) = self.docs.get_mut(doc as usize) else {
            return;
        };
        if !d.live {
            return;
        }
        let old = std::mem::take(&mut d.terms);
        self.total_len -= d.len as u64;
        self.live -= 1;
        d.live = false;
        d.len = 0;
        for (t, _) in old {
            let p = &mut self.postings[t as usize];
            if let Ok(i) = p.binary_search_by_key(&doc, |x| x.0) {
                p.remove(i);
            }
        }
    }

    pub(crate) fn stats(&self) -> (usize, usize, usize) {
        let posting_bytes: usize = self.postings.iter().map(|p| p.len() * 8).sum();
        let fwd: usize = self.docs.iter().map(|d| d.terms.len() * 8).sum();
        (self.live, self.names.len(), posting_bytes + fwd)
    }

    fn idf(&self, df: usize) -> f64 {
        let n = self.live.max(1) as f64;
        (1.0 + (n - df as f64 + 0.5) / (df as f64 + 0.5)).ln()
    }

    fn avg_len(&self) -> f64 {
        if self.live == 0 {
            1.0
        } else {
            (self.total_len as f64 / self.live as f64).max(1.0)
        }
    }

    /// Query terms with weights: exact vocabulary hits weigh 1.0; unknown words are expanded to near matches.
    fn expand(&self, query: &str) -> Vec<(u32, f64)> {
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
        let mut any_rare = false;
        for &(t, qw) in &q {
            let p = &self.postings[t as usize];
            if p.is_empty() || p.len() > common_df.max(50) {
                continue;
            }
            any_rare = true;
            let idf = self.idf(p.len());
            for &(d, tf) in p {
                if !links.searchable(d) {
                    continue;
                }
                *cand.entry(d).or_insert(0.0) +=
                    qw * idf * bm25_tf(tf as f64, self.docs[d as usize].len as f64, avg);
            }
        }
        if !any_rare {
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
        for (d, _) in &dense {
            cand.entry(*d).or_insert(0.0); // a synonym match has no keyword score but is still a candidate
        }
        if cand.is_empty() {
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
        bm.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap().then(b.0.cmp(&a.0)));
        bm.truncate(CANDIDATES);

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

    /// Entries sharing a rare identifier (an `entity` term) with `doc`.
    fn shared_identifier_neighbours(&self, doc: u32) -> Vec<(u32, f64)> {
        let mut out = Vec::new();
        let Some(d) = self.docs.get(doc as usize) else {
            return out;
        };
        for &(t, _) in &d.terms {
            if !self.entity[t as usize] {
                continue;
            }
            let p = &self.postings[t as usize];
            if p.len() < 2 || p.len() > MAX_ENTITY_DF {
                continue;
            }
            let w = 0.7 / (1.0 + (p.len() as f64).ln());
            for &(o, _) in p {
                if o != doc {
                    out.push((o, w));
                }
            }
        }
        out
    }
}

fn bm25_tf(tf: f64, dl: f64, avg: f64) -> f64 {
    tf * (K1 + 1.0) / (tf + K1 * (1.0 - B + B * dl / avg))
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

    #[test]
    fn one_edit_matching() {
        assert!(within_one_edit(b"deploy", b"deploi"));
        assert!(within_one_edit(b"deploy", b"depoly"));
        assert!(within_one_edit(b"deploy", b"deploys"));
        assert!(!within_one_edit(b"deploy", b"employ"));
    }
}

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

mod coverage;
mod expand;
mod lexical;
mod links;
mod ranking;
mod relevance;
mod snippet;
mod tokenize;
mod vectors;

pub(crate) use links::Links;
use rustc_hash::FxHashMap;
pub(crate) use snippet::snippet;
pub(crate) use tokenize::tokenize;

/// A word in more than this share of entries adds almost nothing to ranking and is not used to find candidates.
const COMMON_SHARE: f64 = 0.5;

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
    /// One entry can own several chunk vectors. Each row has one corresponding owner.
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

#[cfg(test)]
mod tests {
    use super::*;
    use std::fmt::Write;

    #[test]
    fn ranks_search_channels_consistently() {
        struct TestLinks;

        impl Links for TestLinks {
            fn neighbours(&self, doc: u32) -> Vec<(u32, f64)> {
                if doc == 0 {
                    vec![(1, 0.5)]
                } else {
                    Vec::new()
                }
            }

            fn searchable(&self, _doc: u32) -> bool {
                true
            }
        }

        let mut index = SearchIndex::default();
        index.index(0, "billing service-3");
        index.index(1, "payment service-3");
        index.index(2, "gardening");
        index.set_vectors(0, &[vec![0.6, 0.8]]).unwrap();
        index
            .set_vectors(1, &[vec![1.0, 0.0], vec![0.0, 1.0]])
            .unwrap();
        assert_eq!(index.vector_docs(), 2);

        let mut results = String::new();
        for mask in 0..16 {
            let hits = index.search("billing service-3", 3, &TestLinks, mask, Some(&[1.0, 0.0]));
            let ranked: Vec<_> = hits
                .iter()
                .map(|hit| {
                    (
                        hit.doc,
                        format!("{:.6}", hit.score),
                        &hit.channels,
                        &hit.matched,
                    )
                })
                .collect();
            writeln!(results, "{mask}: {ranked:?}").unwrap();
        }
        assert_eq!(
            results,
            include_str!("../../tests/fixtures/search_ranking.txt").replace("\r\n", "\n")
        );
    }
}

use super::{ContextManager, SearchHit, Slot};
use crate::error::Error;
use crate::model::Kind;
use rustc_hash::{FxHashMap, FxHashSet};

impl ContextManager {
    /// Find stored entries by meaning-ish keywords, without knowing the exact text: ranked keyword match,
    /// cosine similarity and a connection graph, fused. Looks inside cleared, summarized and over-budget entries.
    /// Quarantined entries, anything derived from them, and summaries are never returned.
    pub fn search(&self, query: &str, limit: usize) -> Vec<SearchHit> {
        self.search_with(query, limit, 15, None)
    }

    /// Store embedding vectors (one per chunk of text) for an entry, from the caller's embedder. Optional: without
    /// any, search is keywords + cosine + graph. The first vector fixes the dimension; mismatches are rejected.
    pub fn set_vectors(&mut self, id: u64, vectors: &[Vec<f32>]) -> Result<(), Error> {
        self.slot(id)?;
        self.index
            .set_vectors((id - 1) as u32, vectors)
            .map_err(Error::InvalidEntry)
    }

    /// Number of entries that have at least one stored vector.
    pub fn vector_count(&self) -> usize {
        self.index.vector_docs()
    }

    /// Like [`search`](Self::search), with rankers chosen by bitmask (1 keywords, 2 cosine, 4 graph, 8 dense vectors). For ablations.
    pub fn search_with(
        &self,
        query: &str,
        limit: usize,
        channels: u8,
        query_vector: Option<&[f32]>,
    ) -> Vec<SearchHit> {
        let mut tainted: FxHashSet<u64> = FxHashSet::default();
        for s in &self.slots {
            if s.quarantined.is_some() || s.derived_from.iter().any(|d| tainted.contains(d)) {
                tainted.insert(s.id);
            }
        }
        let mut by_cid: FxHashMap<&str, Vec<u32>> = FxHashMap::default();
        for (i, s) in self.slots.iter().enumerate() {
            if let Some(c) = &s.tool_call_id {
                by_cid.entry(c.as_str()).or_default().push(i as u32);
            }
        }
        struct L<'a> {
            slots: &'a [Slot],
            tainted: &'a FxHashSet<u64>,
            by_cid: &'a FxHashMap<&'a str, Vec<u32>>,
        }
        impl crate::search::Links for L<'_> {
            fn searchable(&self, doc: u32) -> bool {
                self.slots
                    .get(doc as usize)
                    .map(|s| s.kind != Kind::Summary && !self.tainted.contains(&s.id))
                    .unwrap_or(false)
            }
            fn neighbours(&self, doc: u32) -> Vec<(u32, f64)> {
                let mut out = Vec::new();
                let Some(s) = self.slots.get(doc as usize) else {
                    return out;
                };
                if let Some(c) = &s.tool_call_id {
                    for &o in self.by_cid.get(c.as_str()).into_iter().flatten() {
                        if o != doc {
                            out.push((o, 1.0));
                        }
                    }
                }
                for d in s.derived_from.iter().chain(s.covers.iter()) {
                    out.push(((*d - 1) as u32, 0.8));
                }
                if doc > 0 {
                    out.push((doc - 1, 0.15));
                }
                if (doc as usize) + 1 < self.slots.len() {
                    out.push((doc + 1, 0.15));
                }
                out
            }
        }
        let links = L {
            slots: &self.slots,
            tainted: &tainted,
            by_cid: &by_cid,
        };
        let limit = limit.clamp(1, 50);
        self.index
            .search(
                query,
                limit,
                &links,
                if channels & 15 == 0 { 15 } else { channels },
                query_vector,
            )
            .into_iter()
            .filter_map(|h| {
                let s = self.slots.get(h.doc as usize)?;
                let text = self.restore(s.id).ok()?;
                Some(SearchHit {
                    id: s.id,
                    kind: s.kind,
                    role: s.role,
                    tool_name: s.tool_name.clone(),
                    score: h.score,
                    channels: h
                        .channels
                        .iter()
                        .map(|(n, r)| {
                            if *n == "graph" {
                                format!("graph:{r}%")
                            } else {
                                format!("{n}#{r}")
                            }
                        })
                        .collect(),
                    snippet: crate::search::snippet(&text, &h.matched, 160),
                })
            })
            .collect()
    }

    /// (indexed entries, distinct terms, approximate bytes) of the search index.
    pub fn search_stats(&self) -> (usize, usize, usize) {
        self.index.stats()
    }
}

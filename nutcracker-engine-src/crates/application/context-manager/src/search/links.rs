use super::SearchIndex;

/// An identifier shared by more entries than this is not a useful connection.
pub(super) const MAX_ENTITY_DF: usize = 25;

/// How the engine tells the index about structural links between entries (doc indexes, not ids).
pub(crate) trait Links {
    fn neighbours(&self, doc: u32) -> Vec<(u32, f64)>;
    fn searchable(&self, doc: u32) -> bool;
}

impl SearchIndex {
    /// Entries sharing a rare identifier (an `entity` term) with `doc`.
    pub(super) fn shared_identifier_neighbours(&self, doc: u32) -> Vec<(u32, f64)> {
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

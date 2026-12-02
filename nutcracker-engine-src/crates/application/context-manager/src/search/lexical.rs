use super::{tokenize, Doc, SearchIndex};
use rustc_hash::FxHashMap;

const K1: f64 = 1.2;
const B: f64 = 0.75;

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
        self.remove_vectors(doc); // The old vectors no longer describe the indexed text.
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

    pub(super) fn idf(&self, df: usize) -> f64 {
        let n = self.live.max(1) as f64;
        (1.0 + (n - df as f64 + 0.5) / (df as f64 + 0.5)).ln()
    }

    pub(super) fn avg_len(&self) -> f64 {
        if self.live == 0 {
            1.0
        } else {
            (self.total_len as f64 / self.live as f64).max(1.0)
        }
    }
}

pub(super) fn bm25_tf(tf: f64, dl: f64, avg: f64) -> f64 {
    tf * (K1 + 1.0) / (tf + K1 * (1.0 - B + B * dl / avg))
}

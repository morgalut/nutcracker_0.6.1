use super::{Links, SearchIndex};
use rustc_hash::{FxHashMap, FxHashSet};

type Similarity = fn(&[f32], &[f32]) -> f32;

fn scalar_similarity(row: &[f32], query: &[f32]) -> f32 {
    // An f32 running sum can drift past 1e-5 on long embeddings.
    let dot: f64 = row
        .iter()
        .zip(query)
        .map(|(&a, &b)| f64::from(a) * f64::from(b))
        .sum();
    dot.clamp(-1.0, 1.0) as f32
}

fn similarity_kernel(dimensions: usize) -> Similarity {
    #[cfg(target_arch = "x86_64")]
    if (256..=3072).contains(&dimensions) && std::arch::is_x86_feature_detected!("avx") {
        return |row, query| {
            // SAFETY: This function pointer is selected only on an AVX-capable CPU.
            let dot = unsafe { avx_dot(row, query) };
            // Products of f32 values are exact in f64. For these normalized rows
            // the sum of absolute products is below 2 by Cauchy–Schwarz. Each
            // accumulation uses at most len + 4 additions, so this bound covers
            // both summation orders and rounding of the interval endpoints.
            let error = 4.0 * row.len() as f64 * f64::EPSILON;
            let lower = (dot - error).clamp(-1.0, 1.0) as f32;
            let upper = (dot + error).clamp(-1.0, 1.0) as f32;
            if lower.to_bits() == upper.to_bits() {
                lower
            } else {
                scalar_similarity(row, query)
            }
        };
    }
    #[cfg(not(target_arch = "x86_64"))]
    let _ = dimensions;
    scalar_similarity
}

#[cfg(target_arch = "x86_64")]
#[target_feature(enable = "avx")]
unsafe fn avx_dot(row: &[f32], query: &[f32]) -> f64 {
    use std::arch::x86_64::*;

    let mut sum = _mm256_setzero_pd();
    let (rows, row_tail) = row.as_chunks::<4>();
    let (queries, query_tail) = query.as_chunks::<4>();
    for (a, b) in rows.iter().zip(queries) {
        // SAFETY: Each chunk has four readable floats and the loads allow unaligned addresses.
        let a = unsafe { _mm256_cvtps_pd(_mm_loadu_ps(a.as_ptr())) };
        let b = unsafe { _mm256_cvtps_pd(_mm_loadu_ps(b.as_ptr())) };
        sum = _mm256_add_pd(sum, _mm256_mul_pd(a, b));
    }
    let mut lanes = [0.0; 4];
    // SAFETY: lanes has space for four doubles and the store allows unaligned addresses.
    unsafe { _mm256_storeu_pd(lanes.as_mut_ptr(), sum) };
    lanes.iter().sum::<f64>()
        + row_tail
            .iter()
            .zip(query_tail)
            .map(|(&a, &b)| f64::from(a) * f64::from(b))
            .sum::<f64>()
}

/// Normalize finite components, returning `None` for a zero vector.
fn normalize(vector: &[f32]) -> Option<impl Iterator<Item = f32> + '_> {
    let norm = vector
        .iter()
        .map(|&value| f64::from(value).powi(2))
        .sum::<f64>()
        .sqrt();
    if norm == 0.0 {
        return None;
    }
    Some(
        vector
            .iter()
            .map(move |&value| (f64::from(value) / norm) as f32),
    )
}

impl SearchIndex {
    /// Replace the chunk vectors of `doc`. Vectors must all have the same length as the first ever stored.
    pub(crate) fn set_vectors(
        &mut self,
        doc: u32,
        vectors: &[Vec<f32>],
    ) -> Result<(), &'static str> {
        let expected_dim = if self.dense_dim == 0 {
            vectors.first().map_or(0, Vec::len)
        } else {
            self.dense_dim
        };
        for v in vectors {
            if v.is_empty() || v.iter().any(|x| !x.is_finite()) {
                return Err("vectors must be non-empty and finite");
            }
            if v.len() != expected_dim {
                return Err("vector length differs from the vectors already stored");
            }
        }
        self.remove_vectors(doc);
        for v in vectors {
            if self.dense_dim == 0 {
                self.dense_dim = v.len();
            }
            let Some(normalized) = normalize(v) else {
                continue;
            };
            self.dense_vecs.extend(normalized);
            self.dense_owner.push(doc);
        }
        Ok(())
    }

    pub(super) fn remove_vectors(&mut self, doc: u32) {
        // Walk backwards so rows moved from the tail have already been checked.
        for row in (0..self.dense_owner.len()).rev() {
            if self.dense_owner[row] != doc {
                continue;
            }
            self.dense_owner.swap_remove(row);
            let tail = self.dense_owner.len() * self.dense_dim;
            self.dense_vecs.copy_within(tail.., row * self.dense_dim);
            self.dense_vecs.truncate(tail);
        }
    }

    pub(crate) fn vector_docs(&self) -> usize {
        let mut seen: FxHashSet<u32> = FxHashSet::default();
        seen.extend(self.dense_owner.iter().copied());
        seen.len()
    }

    /// Best chunk similarity per entry, top `n` above zero, searchable entries only.
    pub(super) fn dense_scores(&self, q: &[f32], links: &dyn Links, n: usize) -> Vec<(u32, f64)> {
        if self.dense_dim == 0 || q.len() != self.dense_dim || q.iter().any(|x| !x.is_finite()) {
            return Vec::new();
        }
        let Some(query) = normalize(q) else {
            return Vec::new();
        };
        let query: Vec<_> = query.collect();
        let similarity = similarity_kernel(self.dense_dim);
        let mut best: FxHashMap<u32, f32> = FxHashMap::default();
        for (i, owner) in self.dense_owner.iter().enumerate() {
            if !links.searchable(*owner) {
                continue;
            }
            let v = &self.dense_vecs[i * self.dense_dim..(i + 1) * self.dense_dim];
            let sim = similarity(v, &query);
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
        super::ranking::retain_top_scores(&mut v, n);
        v
    }
}

#[cfg(test)]
mod tests {
    use super::{Links, SearchIndex};

    struct Searchable;

    impl Links for Searchable {
        fn neighbours(&self, _doc: u32) -> Vec<(u32, f64)> {
            Vec::new()
        }

        fn searchable(&self, _doc: u32) -> bool {
            true
        }
    }

    #[test]
    fn dense_search_preserves_scalar_top_k_at_rounding_boundaries() {
        // An incomplete SIMD chunk exercises the scalar tail.
        let mut query = vec![1.0_f32; 257];
        query[256] = 2.0;
        let mut cancellation = vec![0.0; query.len()];
        cancellation[..5].copy_from_slice(&[1.0, 1e-20, 0.0, 0.0, -1.0]);
        let mut nearly_equal = query.clone();
        nearly_equal[256] = f32::from_bits(query[256].to_bits() + 1);
        let documents = [
            vec![query.clone()],
            vec![cancellation.clone()],
            vec![cancellation, nearly_equal],
            vec![query.iter().map(|&x| -x).collect()],
        ];
        let normalized_query: Vec<_> = super::normalize(&query).unwrap().collect();
        #[cfg(target_arch = "x86_64")]
        if std::arch::is_x86_feature_detected!("avx") {
            let row: Vec<_> = super::normalize(&documents[1][0]).unwrap().collect();
            // SAFETY: The feature check above guarantees AVX support.
            assert!(unsafe { super::avx_dot(&row, &normalized_query) } > 0.0);
        }
        let mut expected = Vec::new();
        let mut index = SearchIndex::default();
        for (doc, chunks) in documents.iter().enumerate() {
            index.set_vectors(doc as u32, chunks).unwrap();
            let score = chunks
                .iter()
                .map(|chunk| {
                    let row: Vec<_> = super::normalize(chunk).unwrap().collect();
                    super::scalar_similarity(&row, &normalized_query)
                })
                .fold(0.0_f32, f32::max);
            if score > 0.0 {
                expected.push((doc as u32, f64::from(score)));
            }
        }
        expected.sort_by(|a, b| b.1.total_cmp(&a.1).then(b.0.cmp(&a.0)));
        assert_eq!(expected.iter().map(|x| x.0).collect::<Vec<_>>(), [2, 0]);
        for k in 0..=documents.len() {
            assert_eq!(
                index.dense_scores(&query, &Searchable, k),
                expected[..k.min(expected.len())]
            );
        }
    }

    // Work from the original components so the oracle does not round normalized
    // components to f32 before accumulating their dot product.
    fn reference_cosine(a: &[f32], b: &[f32]) -> f64 {
        let (dot, a_squared, b_squared) =
            a.iter()
                .zip(b)
                .fold((0.0, 0.0, 0.0), |(dot, a_squared, b_squared), (&a, &b)| {
                    let (a, b) = (f64::from(a), f64::from(b));
                    (dot + a * b, a_squared + a * a, b_squared + b * b)
                });
        if a_squared == 0.0 || b_squared == 0.0 {
            return 0.0;
        }
        dot / (a_squared * b_squared).sqrt()
    }

    #[test]
    fn generated_dense_search_matches_reference_cosine() {
        let directions: Vec<_> = (-2..=2)
            .flat_map(|x| (-2..=2).map(move |y| [x as f32, y as f32]))
            .collect();
        let scales = [f32::from_bits(1), 1.0, f32::MAX / 2.0];
        for scale in scales {
            let documents: Vec<Vec<_>> = directions
                .chunks(2)
                .map(|pair| {
                    pair.iter()
                        .map(|direction| direction.map(|x| x * scale).to_vec())
                        .collect()
                })
                .collect();
            let mut index = SearchIndex::default();
            for (doc, chunks) in documents.iter().enumerate() {
                index.set_vectors(doc as u32, chunks).unwrap();
            }

            for query_scale in scales {
                for direction in &directions {
                    let query = direction.map(|x| x * query_scale);
                    let scores = index.dense_scores(&query, &Searchable, documents.len());
                    let context = (scale, query_scale, direction);
                    let mut seen = vec![false; documents.len()];
                    for &(doc, score) in &scores {
                        let doc = doc as usize;
                        assert!(!seen[doc], "duplicate document {doc}: {context:?}");
                        seen[doc] = true;
                        let expected = documents[doc]
                            .iter()
                            .map(|chunk| reference_cosine(&query, chunk))
                            .fold(0.0_f64, f64::max);
                        assert!(
                            expected > 0.0
                                && score > 0.0
                                && score <= 1.0
                                && (score - expected).abs() <= 1e-5,
                            "document {doc}: {score} vs {expected}, {context:?}"
                        );
                    }
                    for (doc, chunks) in documents.iter().enumerate() {
                        let positive = chunks.iter().any(|v| reference_cosine(&query, v) > 0.0);
                        assert_eq!(seen[doc], positive, "document {doc}: {context:?}");
                    }
                    for pair in scores.windows(2) {
                        let [(a_id, a_score), (b_id, b_score)] = pair else {
                            unreachable!("windows(2) always returns pairs");
                        };
                        assert!(
                            a_score > b_score || (a_score == b_score && a_id > b_id),
                            "{pair:?}: {context:?}"
                        );
                    }
                    for k in [0, 1, 3] {
                        assert_eq!(
                            index.dense_scores(&query, &Searchable, k),
                            scores[..k.min(scores.len())],
                            "top {k}: {context:?}"
                        );
                    }
                }
            }
        }
    }

    fn assert_parallel_vectors_match(stored: f32, query: f32) {
        let mut index = SearchIndex::default();
        index.set_vectors(0, &[vec![stored, 2.0 * stored]]).unwrap();

        let scores = index.dense_scores(&[query, 2.0 * query], &Searchable, 1);
        assert_eq!(scores.len(), 1, "{stored:e}, {query:e}: {scores:?}");
        assert_eq!(scores[0].0, 0);
        assert!((scores[0].1 - 1.0).abs() <= 1e-5, "{scores:?}");
        assert!(scores[0].1 <= 1.0, "{scores:?}");
    }

    #[test]
    fn long_vectors_keep_cosine_error_within_tolerance() {
        // A vector matches itself exactly. Summing the dot product in f32 drifted by 2.4e-5 here.
        let vector = vec![1.0_f32; 3072];
        let mut index = SearchIndex::default();
        index.set_vectors(0, std::slice::from_ref(&vector)).unwrap();

        let scores = index.dense_scores(&vector, &Searchable, 1);
        assert!((scores[0].1 - 1.0).abs() <= 1e-5, "{scores:?}");
    }

    #[test]
    fn large_vectors_remain_searchable() {
        assert_parallel_vectors_match(1e30, 2e30);
    }

    #[test]
    fn tiny_vectors_remain_searchable() {
        assert_parallel_vectors_match(1e-30, 2e-30);
    }

    #[test]
    fn vectors_near_f32_limits_remain_searchable() {
        assert_parallel_vectors_match(f32::MAX / 4.0, f32::MAX / 2.0);
    }

    #[test]
    fn smallest_subnormal_vectors_remain_searchable() {
        assert_parallel_vectors_match(f32::from_bits(1), f32::from_bits(2));
    }

    #[test]
    fn mixed_magnitude_vectors_remain_searchable() {
        assert_parallel_vectors_match(1e30, 2e-30);
    }

    #[test]
    fn mixed_magnitude_queries_remain_searchable() {
        assert_parallel_vectors_match(1e-30, 2e30);
    }

    #[test]
    fn repeated_replacement_keeps_only_active_chunks() {
        let mut index = SearchIndex::default();
        let original = vec![1.0, 0.0];
        let replacement = vec![-1.0, 0.0];
        let other = vec![0.0, 1.0];
        index
            .set_vectors(0, &[original.clone(), original.clone()])
            .unwrap();
        index.set_vectors(1, std::slice::from_ref(&other)).unwrap();
        let capacities = (index.dense_owner.capacity(), index.dense_vecs.capacity());

        for _ in 0..100 {
            index
                .set_vectors(0, &[replacement.clone(), vec![0.0, 0.0]])
                .unwrap();
            assert_eq!(index.dense_owner.len(), 2);
            assert_eq!(index.dense_vecs.len(), 4);
            assert!(index.dense_scores(&original, &Searchable, 2).is_empty());
            assert_eq!(index.dense_scores(&replacement, &Searchable, 2), [(0, 1.0)]);
            assert_eq!(index.dense_scores(&other, &Searchable, 2), [(1, 1.0)]);

            index
                .set_vectors(0, &[original.clone(), original.clone()])
                .unwrap();
            assert_eq!(index.dense_owner.len(), 3);
            assert_eq!(index.dense_vecs.len(), 6);
            assert_eq!(
                (index.dense_owner.capacity(), index.dense_vecs.capacity()),
                capacities
            );
        }
    }

    #[test]
    fn clearing_and_reindexing_remove_vector_rows() {
        let mut index = SearchIndex::default();
        index.index(0, "original text");
        index.set_vectors(0, &[vec![1.0, 0.0]]).unwrap();
        index.set_vectors(0, &[]).unwrap();
        assert!(index.dense_owner.is_empty());
        assert!(index.dense_vecs.is_empty());
        assert!(index.set_vectors(0, &[vec![1.0]]).is_err());

        index.set_vectors(0, &[vec![1.0, 0.0]]).unwrap();
        assert!(index
            .set_vectors(0, &[vec![0.0, 1.0], vec![f32::NAN, 0.0]])
            .is_err());
        assert_eq!(index.dense_scores(&[1.0, 0.0], &Searchable, 1), [(0, 1.0)]);

        index.index(0, "new text");
        assert_eq!(index.vector_docs(), 0);
        assert!(index.dense_owner.is_empty());
        assert!(index.dense_vecs.is_empty());
    }

    #[test]
    fn rejects_mixed_dimensions_before_modifying_vectors() {
        let mut index = SearchIndex::default();
        let expected = Err("vector length differs from the vectors already stored");

        assert_eq!(index.set_vectors(0, &[vec![1.0, 0.0], vec![1.0]]), expected);
        assert_eq!(index.vector_docs(), 0);

        index.set_vectors(0, &[vec![1.0]]).unwrap();
        assert_eq!(index.set_vectors(0, &[vec![1.0, 0.0]]), expected);
        assert_eq!(index.vector_docs(), 1);
    }
}

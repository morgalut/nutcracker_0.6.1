//! Statistical tail and chronological edge diagnostics. These metrics never override
//! the engine's authorization, trust, pinned, or dependency constraints.

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct ContextEdges {
    pub head_coverage: f64,
    pub tail_coverage: f64,
    pub interior_coverage: f64,
    pub total_coverage: f64,
    pub edge_imbalance: f64,
}

pub fn quantile(values: &[f64], q: f64) -> Option<f64> {
    if values.is_empty()
        || !q.is_finite()
        || !(0.0..=1.0).contains(&q)
        || values.iter().any(|x| !x.is_finite())
    {
        return None;
    }
    let mut xs = values.to_vec();
    xs.sort_by(|a, b| a.total_cmp(b));
    let h = (xs.len() - 1) as f64 * q;
    let lo = h.floor() as usize;
    let hi = (lo + 1).min(xs.len() - 1);
    Some(xs[lo] + (xs[hi] - xs[lo]) * (h - lo as f64))
}

pub fn tail_conditional_mean(values: &[f64], q: f64, right: bool) -> Option<f64> {
    let threshold = quantile(values, if right { q } else { 1.0 - q })?;
    let selected: Vec<f64> = values
        .iter()
        .copied()
        .filter(|x| {
            if right {
                *x >= threshold
            } else {
                *x <= threshold
            }
        })
        .collect();
    Some(selected.iter().sum::<f64>() / selected.len() as f64)
}

pub fn truncated_empirical(values: &[f64], lower: f64, upper: f64) -> Option<(Vec<f64>, f64)> {
    if values.is_empty()
        || lower.is_nan()
        || upper.is_nan()
        || lower > upper
        || values.iter().any(|x| !x.is_finite())
    {
        return None;
    }
    let kept: Vec<f64> = values
        .iter()
        .copied()
        .filter(|x| *x >= lower && *x <= upper)
        .collect();
    if kept.is_empty() {
        return None;
    }
    let mass = kept.len() as f64 / values.len() as f64;
    Some((kept, mass))
}

pub fn wilson_interval(successes: usize, trials: usize, z: f64) -> Option<(f64, f64)> {
    if trials == 0 || successes > trials || !z.is_finite() || z <= 0.0 {
        return None;
    }
    let n = trials as f64;
    let p = successes as f64 / n;
    let d = 1.0 + z * z / n;
    let center = (p + z * z / (2.0 * n)) / d;
    let half = z * (p * (1.0 - p) / n + z * z / (4.0 * n * n)).sqrt() / d;
    Some(((center - half).max(0.0), (center + half).min(1.0)))
}

pub fn context_edges(total: usize, selected: &[usize], k: usize) -> Option<ContextEdges> {
    if total == 0 || k == 0 || selected.iter().any(|&i| i >= total) {
        return None;
    }
    let mut flags = vec![false; total];
    for &i in selected {
        flags[i] = true;
    }
    let width = k.min(total);
    let h = flags[..width].iter().filter(|&&x| x).count() as f64 / width as f64;
    let t = flags[total - width..].iter().filter(|&&x| x).count() as f64 / width as f64;
    let start = width;
    let end = total.saturating_sub(width).max(start);
    let interior = if end > start {
        flags[start..end].iter().filter(|&&x| x).count() as f64 / (end - start) as f64
    } else {
        1.0
    };
    Some(ContextEdges {
        head_coverage: h,
        tail_coverage: t,
        interior_coverage: interior,
        total_coverage: flags.iter().filter(|&&x| x).count() as f64 / total as f64,
        edge_imbalance: (h - t).abs(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quantiles_and_tails() {
        assert_eq!(quantile(&[1., 2., 3., 4.], 0.5), Some(2.5));
        assert_eq!(
            tail_conditional_mean(&[1., 2., 3., 100.], 0.75, true),
            Some(100.)
        );
        assert_eq!(
            tail_conditional_mean(&[1., 2., 3., 100.], 0.75, false),
            Some(1.)
        );
    }
    #[test]
    fn truncation_and_edges() {
        assert_eq!(
            truncated_empirical(&[1., 2., 3., 4.], 2., 3.),
            Some((vec![2., 3.], 0.5))
        );
        let e = context_edges(10, &[0, 1, 8, 9], 2).unwrap();
        assert_eq!(
            (e.head_coverage, e.tail_coverage, e.interior_coverage),
            (1., 1., 0.)
        );
    }
    #[test]
    fn wilson_and_invalid() {
        let (lo, hi) = wilson_interval(3, 3, 1.959963984540054).unwrap();
        assert!(lo > 0. && lo < 1. && (hi - 1.).abs() < 1e-12);
        assert!(quantile(&[f64::NAN], 0.5).is_none());
    }
}

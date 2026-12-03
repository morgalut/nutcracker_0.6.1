use super::{ContextManager, Visibility};
use crate::model::{Focus, Role};

impl ContextManager {
    pub(super) fn focus_relevance(
        &self,
        focus: Option<&Focus>,
        visibility: &Visibility,
    ) -> Option<Vec<f64>> {
        let n = self.slots.len();
        focus.map(|f| {
            let eligible = |d: u32| -> bool {
                let i = d as usize;
                i < n && visibility.vis_set.contains(&(d as u64 + 1)) && !self.slots[i].pinned
            };
            // An empty task means: the pinned user entries (the task the developer pinned).
            let task_text = if f.task.trim().is_empty() {
                self.slots
                    .iter()
                    .filter(|s| {
                        s.pinned && s.role == Role::User && visibility.vis_set.contains(&s.id)
                    })
                    .filter_map(|s| self.restore(s.id).ok())
                    .collect::<Vec<_>>()
                    .join("\n")
            } else {
                f.task.clone()
            };
            let scores = self.index.relevance(
                &task_text,
                &f.query,
                f.query_weight.unwrap_or(0.6),
                2,
                0.7,
                &eligible,
            );
            let mut v = vec![0.0_f64; n];
            for (d, sc) in scores {
                v[d as usize] = sc;
            }
            // a call and its result share their best score
            for i in 0..n {
                let p = visibility.partner[i];
                if p != 0 {
                    let m = v[i].max(v[(p - 1) as usize]);
                    v[i] = m;
                }
            }
            for (x, sup) in v.iter_mut().zip(&self.eff_sup) {
                if sup.is_some() {
                    *x *= 0.15;
                }
            }
            if let Some([lo, hi]) = f.time_range {
                for (i, s) in self.slots.iter().enumerate() {
                    if let Some(t) = s.eff_time {
                        if t < lo || t > hi {
                            v[i] *= 0.1;
                        }
                    }
                }
            }
            v
        })
    }
}

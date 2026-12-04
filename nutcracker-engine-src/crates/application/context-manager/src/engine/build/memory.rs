use rustc_hash::FxHashSet;

/// Build state retained across builds and policy changes.
#[derive(Default)]
pub(in crate::engine) struct BuildMemory {
    /// Entries cleared during the clearing phase, even if the build fails later.
    cleared: FxHashSet<u64>,
    /// Message digests and token counts from the previous assembled view.
    previous_prefix: Vec<([u8; 32], u64)>,
}

impl BuildMemory {
    pub(super) fn cleared_ids(&self) -> impl Iterator<Item = u64> + '_ {
        self.cleared.iter().copied()
    }

    pub(super) fn mark_cleared(&mut self, id: u64) {
        self.cleared.insert(id);
    }

    pub(super) fn replace_prefix(&mut self, digests: Vec<([u8; 32], u64)>) -> (usize, u64) {
        let reused = digests
            .iter()
            .zip(&self.previous_prefix)
            .take_while(|(a, b)| a.0 == b.0)
            .fold((0_usize, 0_u64), |(n, t), (a, _)| (n + 1, t + a.1));
        self.previous_prefix = digests;
        reused
    }
}

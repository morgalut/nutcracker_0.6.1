//! Thin binding. All logic lives in `context-manager`; this file only converts types.
//! Inputs are plain Python arguments (or JSON for batches); outputs are JSON strings that the
//! pure-Python package turns into lazily created objects. Errors become `CoreError(code, message)`.
//!
//! Every call that can take noticeable time releases the Python GIL, so other Python threads (and
//! `asyncio.to_thread`) keep running while the Rust engine works.
use context_manager::{
    BatchError, ContextManager, Error, Kind, NewEntry, Policy, Role, TokenizerSpec, Trust, View,
};
use pyo3::create_exception;
use pyo3::exceptions::PyException;
use pyo3::prelude::*;
use serde::Deserialize;
use std::sync::Mutex;

create_exception!(_core, CoreError, PyException);

fn core_err(code: &str, message: String) -> PyErr {
    CoreError::new_err((code.to_string(), message))
}
fn err(e: Error) -> PyErr {
    core_err(e.code(), e.to_string())
}
fn json<T: serde::Serialize + ?Sized>(v: &T) -> PyResult<String> {
    serde_json::to_string(v).map_err(|e| core_err("STORAGE", e.to_string()))
}

/// Wire form of a `View`. A 50,000-entry session excludes almost everything every turn, so the excluded rows
/// travel as parallel columns (about a tenth of the bytes and parse time of one object per row). The reason
/// code is an index into `reason_types`; `detail` holds the few non-trivial reasons as `[row, value]` pairs
/// (the related entry id, or the quarantine reason text).
#[derive(serde::Serialize)]
struct WireExcluded<'a> {
    id: Vec<u64>,
    role: Vec<&'static str>,
    kind: Vec<&'static str>,
    tokens: Vec<u64>,
    reason: Vec<u8>,
    detail: Vec<(usize, serde_json::Value)>,
    #[serde(skip)]
    _p: std::marker::PhantomData<&'a ()>,
}

#[derive(serde::Serialize)]
struct WireView<'a> {
    items: &'a [context_manager::ViewItem],
    excluded: WireExcluded<'a>,
    reason_types: [&'static str; 7],
    report: &'a context_manager::Report,
}

impl<'a> WireView<'a> {
    fn new(v: &'a View) -> Self {
        use context_manager::ExclusionReason as R;
        let n = v.excluded.len();
        let mut w = WireExcluded {
            id: Vec::with_capacity(n),
            role: Vec::with_capacity(n),
            kind: Vec::with_capacity(n),
            tokens: Vec::with_capacity(n),
            reason: Vec::with_capacity(n),
            detail: Vec::new(),
            _p: std::marker::PhantomData,
        };
        for (i, e) in v.excluded.iter().enumerate() {
            w.id.push(e.id);
            w.role.push(e.role.as_str());
            w.kind.push(e.kind.as_str());
            w.tokens.push(e.tokens);
            let (code, detail) = match &e.reason {
                R::Budget => (0, None),
                R::Quarantined { reason } => (1, Some(("reason", serde_json::json!(reason)))),
                R::DerivedFromQuarantined { source } => {
                    (2, Some(("source", serde_json::json!(source))))
                }
                R::CoveredBySummary { summary } => {
                    (3, Some(("summary", serde_json::json!(summary))))
                }
                R::OrphanedToolPair { partner } => {
                    (4, Some(("partner", serde_json::json!(partner))))
                }
                R::Duplicate { of } => (5, Some(("of", serde_json::json!(of)))),
                R::NotRelevant => (6, None),
            };
            w.reason.push(code);
            if let Some((k, val)) = detail {
                w.detail.push((i, serde_json::json!({ k: val })));
            }
        }
        WireView {
            items: &v.items,
            excluded: w,
            reason_types: [
                "budget",
                "quarantined",
                "derived_from_quarantined",
                "covered_by_summary",
                "orphaned_tool_pair",
                "duplicate",
                "not_relevant",
            ],
            report: &v.report,
        }
    }
}

#[pyclass(frozen, module = "nutcracker_ai._core")]
struct Core {
    inner: Mutex<ContextManager>,
    last_view: Mutex<Option<View>>,
}

impl Core {
    fn lock(&self) -> PyResult<std::sync::MutexGuard<'_, ContextManager>> {
        self.inner
            .lock()
            .map_err(|_| core_err("STORAGE", "engine lock poisoned".into()))
    }
    /// Run `f` on the engine with the GIL released.
    fn with<T: Send>(
        &self,
        py: Python<'_>,
        f: impl FnOnce(&mut ContextManager) -> Result<T, Error> + Send,
    ) -> PyResult<T> {
        py.detach(|| {
            let mut g = self.lock()?;
            f(&mut g).map_err(err)
        })
    }
}

/// One entry of a batch, as JSON. Only `role` and `content` are required.
#[derive(Deserialize)]
struct EntryIn {
    role: String,
    content: String,
    kind: Option<String>,
    tool_name: Option<String>,
    tool_call_id: Option<String>,
    trust: Option<String>,
    #[serde(default)]
    pinned: bool,
    #[serde(default)]
    importance: i32,
    tokens: Option<u64>,
    #[serde(default)]
    approx: bool,
    #[serde(default)]
    derived_from: Vec<u64>,
    timestamp: Option<i64>,
    version_key: Option<String>,
    #[serde(default)]
    keys: Vec<String>,
}

impl EntryIn {
    fn into_entry(self) -> Result<NewEntry, Error> {
        let mut e = NewEntry::new(Role::parse(&self.role)?, self.content);
        if let Some(k) = self.kind {
            e.kind = Kind::parse(&k)?;
        }
        e.tool_name = self.tool_name;
        e.tool_call_id = self.tool_call_id;
        e.trust = self.trust.as_deref().map(Trust::parse).transpose()?;
        e.pinned = self.pinned;
        e.importance = self.importance;
        e.tokens = self.tokens;
        e.approx = self.approx;
        e.derived_from = self.derived_from;
        e.timestamp = self.timestamp;
        e.version_key = self.version_key;
        e.keys = self.keys;
        Ok(e)
    }
}

#[pymethods]
impl Core {
    #[new]
    #[pyo3(signature = (policy_json, audit_path=None))]
    fn new(policy_json: &str, audit_path: Option<&str>) -> PyResult<Self> {
        let policy: Policy = serde_json::from_str(policy_json)
            .map_err(|e| core_err("INVALID_POLICY", e.to_string()))?;
        let m = match audit_path {
            Some(p) => ContextManager::with_audit_file(policy, p),
            None => ContextManager::new(policy),
        }
        .map_err(err)?;
        Ok(Self {
            inner: Mutex::new(m),
            last_view: Mutex::new(None),
        })
    }

    #[staticmethod]
    #[pyo3(signature = (session_json, audit_path=None))]
    fn load(py: Python<'_>, session_json: &str, audit_path: Option<&str>) -> PyResult<Self> {
        let m = py
            .detach(|| match audit_path {
                Some(path) => ContextManager::load_with_audit_file(session_json, path),
                None => ContextManager::load(session_json),
            })
            .map_err(err)?;
        Ok(Self {
            inner: Mutex::new(m),
            last_view: Mutex::new(None),
        })
    }

    #[pyo3(signature = (role, content, kind=None, tool_name=None, tool_call_id=None, trust=None, pinned=false, importance=0, tokens=None, derived_from=None, approx=false, timestamp=None, version_key=None, keys=None))]
    #[allow(clippy::too_many_arguments)]
    fn add(
        &self,
        py: Python<'_>,
        role: &str,
        content: String,
        kind: Option<&str>,
        tool_name: Option<String>,
        tool_call_id: Option<String>,
        trust: Option<&str>,
        pinned: bool,
        importance: i32,
        tokens: Option<u64>,
        derived_from: Option<Vec<u64>>,
        approx: bool,
        timestamp: Option<i64>,
        version_key: Option<String>,
        keys: Option<Vec<String>>,
    ) -> PyResult<u64> {
        let mut e = NewEntry::new(Role::parse(role).map_err(err)?, content);
        if let Some(k) = kind {
            e.kind = Kind::parse(k).map_err(err)?;
        }
        e.tool_name = tool_name;
        e.tool_call_id = tool_call_id;
        e.trust = trust.map(Trust::parse).transpose().map_err(err)?;
        e.pinned = pinned;
        e.importance = importance;
        e.tokens = tokens;
        e.approx = approx;
        e.derived_from = derived_from.unwrap_or_default();
        e.timestamp = timestamp;
        e.version_key = version_key;
        e.keys = keys.unwrap_or_default();
        self.with(py, |m| m.add(e))
    }

    /// Add a JSON list of entries; counts tokens in parallel if `tokenizer` is given (`scale` multiplies
    /// the count; `exact=False` keeps the report saying "estimated"). Returns the new ids. On failure
    /// raises `CoreError` whose message names the failing index; entries before it stay added.
    #[pyo3(signature = (entries_json, tokenizer=None, scale=1.0, exact=true))]
    fn add_many(
        &self,
        py: Python<'_>,
        entries_json: &str,
        tokenizer: Option<&str>,
        scale: f64,
        exact: bool,
    ) -> PyResult<Vec<u64>> {
        if !(scale.is_finite() && scale > 0.0) {
            return Err(core_err(
                "INVALID_POLICY",
                "scale must be a positive number".into(),
            ));
        }
        let spec = tokenizer.map(|name| TokenizerSpec {
            name: name.to_string(),
            scale,
            exact,
        });
        let raw: Vec<EntryIn> = serde_json::from_str(entries_json)
            // serde's message quotes the offending value; report only where and what kind, never the content.
            .map_err(|e| {
                core_err(
                    "INVALID_ENTRY",
                    format!(
                        "bad entry list at line {} column {} ({:?}); check field names and types",
                        e.line(),
                        e.column(),
                        e.classify()
                    ),
                )
            })?;
        py.detach(|| {
            let entries = raw
                .into_iter()
                .enumerate()
                .map(|(i, e)| e.into_entry().map_err(|er| (i, er)))
                .collect::<Result<Vec<_>, _>>()
                .map_err(|(i, er)| core_err(er.code(), format!("entry {i}: {er}")))?;
            let mut g = self.lock()?;
            g.add_many(entries, spec.as_ref()).map_err(|b: BatchError| {
                let e = core_err(
                    b.error.code(),
                    format!(
                        "entry {} (after {} added): {}",
                        b.index,
                        b.added.len(),
                        b.error
                    ),
                );
                // Structured partial-commit details so callers can retry safely.
                Python::attach(|py| {
                    let v = e.value(py);
                    let _ = v.setattr("committed", b.added.clone());
                    let _ = v.setattr("failed_index", b.index);
                });
                e
            })
        })
    }

    /// Ranked search (keywords + cosine + connection graph). JSON list of hits; see `ContextManager::search`.
    #[pyo3(signature = (query, limit=5, channels=15, query_vector=None))]
    fn search(
        &self,
        py: Python<'_>,
        query: &str,
        limit: usize,
        channels: u8,
        query_vector: Option<Vec<f32>>,
    ) -> PyResult<String> {
        let hits = self.with(py, |m| {
            Ok(m.search_with(query, limit, channels, query_vector.as_deref()))
        })?;
        json(&hits)
    }

    /// Store the caller's embedding vectors (one per text chunk) for an entry.
    fn set_vectors(&self, py: Python<'_>, id: u64, vectors: Vec<Vec<f32>>) -> PyResult<()> {
        self.with(py, |m| m.set_vectors(id, &vectors))
    }

    /// Number of entries that have stored vectors.
    fn vector_count(&self, py: Python<'_>) -> PyResult<usize> {
        self.with(py, |m| Ok(m.vector_count()))
    }

    /// `[entries indexed, distinct terms, approximate index bytes]`.
    fn search_stats(&self, py: Python<'_>) -> PyResult<(usize, usize, usize)> {
        self.with(py, |m| Ok(m.search_stats()))
    }

    /// Where does `needle` appear? JSON list of `{"id", "revision", "current"}` for every stored revision
    /// whose text contains it. Used by `NutCracker.why_missing`; the needle is never put in an error.
    fn locate(&self, py: Python<'_>, needle: &str) -> PyResult<String> {
        let hits = self.with(py, |m| m.locate(needle))?;
        let rows: Vec<_> = hits
            .into_iter()
            .map(|(id, revision, current)| serde_json::json!({"id": id, "revision": revision, "current": current}))
            .collect();
        json(&rows)
    }

    #[pyo3(signature = (id, content, tokens=None))]
    fn correct(
        &self,
        py: Python<'_>,
        id: u64,
        content: String,
        tokens: Option<u64>,
    ) -> PyResult<()> {
        self.with(py, |m| m.correct(id, content, tokens))
    }
    fn quarantine(&self, py: Python<'_>, id: u64, reason: &str) -> PyResult<()> {
        self.with(py, |m| m.quarantine(id, reason))
    }
    fn release(&self, py: Python<'_>, id: u64) -> PyResult<()> {
        self.with(py, |m| m.release(id))
    }
    fn pin(&self, py: Python<'_>, id: u64) -> PyResult<()> {
        self.with(py, |m| m.pin(id))
    }
    fn unpin(&self, py: Python<'_>, id: u64) -> PyResult<()> {
        self.with(py, |m| m.unpin(id))
    }
    fn supersede(&self, py: Python<'_>, id: u64, by: u64) -> PyResult<()> {
        self.with(py, |m| m.supersede(id, by))
    }
    fn add_keys(&self, py: Python<'_>, id: u64, keys: Vec<String>) -> PyResult<()> {
        self.with(py, |m| m.add_keys(id, keys))
    }
    #[pyo3(signature = (covers, summary, tokens=None, importance=0))]
    fn compact(
        &self,
        py: Python<'_>,
        covers: Vec<u64>,
        summary: String,
        tokens: Option<u64>,
        importance: i32,
    ) -> PyResult<u64> {
        self.with(py, |m| m.compact(covers, summary, tokens, importance))
    }
    fn restore(&self, py: Python<'_>, id: u64) -> PyResult<String> {
        self.with(py, |m| m.restore(id))
    }
    fn restore_revision(&self, py: Python<'_>, id: u64, revision: u64) -> PyResult<String> {
        self.with(py, |m| m.restore_revision(id, revision))
    }
    fn get(&self, py: Python<'_>, id: u64) -> PyResult<String> {
        let v = self.with(py, |m| m.get(id))?;
        json(&v)
    }
    fn entries(&self, py: Python<'_>) -> PyResult<String> {
        let v = self.with(py, |m| Ok(m.entries()))?;
        json(&v)
    }
    fn versions(&self, py: Python<'_>, id: u64) -> PyResult<String> {
        let v = self.with(py, |m| m.versions(id))?;
        json(&v)
    }
    fn history(&self, py: Python<'_>) -> PyResult<Vec<String>> {
        self.with(py, |m| Ok(m.history()))
    }
    fn policy(&self, py: Python<'_>) -> PyResult<String> {
        let p = self.with(py, |m| Ok(m.policy().clone()))?;
        json(&p)
    }
    fn set_policy(&self, py: Python<'_>, policy_json: &str) -> PyResult<()> {
        let p: Policy = serde_json::from_str(policy_json)
            .map_err(|e| core_err("INVALID_POLICY", e.to_string()))?;
        self.with(py, |m| m.set_policy(p))
    }
    fn close_audit(&self, py: Python<'_>) -> PyResult<()> {
        self.with(py, |m| {
            m.close_audit();
            Ok(())
        })
    }

    fn save(&self, py: Python<'_>) -> PyResult<String> {
        self.with(py, |m| m.save())
    }
    fn __len__(&self, py: Python<'_>) -> PyResult<usize> {
        self.with(py, |m| Ok(m.len()))
    }

    /// Build the view; returns it as JSON. The text report is rendered on demand by `explain()`
    /// (a 100k-entry session would otherwise pay for text nobody reads).
    #[pyo3(signature = (focus_json=None))]
    fn build(&self, py: Python<'_>, focus_json: Option<&str>) -> PyResult<String> {
        let focus: Option<context_manager::Focus> = match focus_json {
            None => None,
            Some(j) => Some(
                serde_json::from_str(j).map_err(|e| core_err("INVALID_ENTRY", e.to_string()))?,
            ),
        };
        py.detach(|| {
            let mut g = self.lock()?;
            let view = g.build_with(focus.as_ref()).map_err(err)?;
            let text = json(&WireView::new(&view))?;
            // Publish under the engine lock so explain and cache-prefix tracking agree on build order.
            *self
                .last_view
                .lock()
                .map_err(|_| core_err("STORAGE", "view lock poisoned".into()))? = Some(view);
            Ok(text)
        })
    }

    /// Text report of the most recent `build()` (capped to 200 rows per section).
    fn explain(&self) -> PyResult<String> {
        let g = self
            .last_view
            .lock()
            .map_err(|_| core_err("STORAGE", "view lock poisoned".into()))?;
        match g.as_ref() {
            Some(v) => Ok(v.explain()),
            None => Err(core_err(
                "INVALID_ENTRY",
                "call build() before explain()".into(),
            )),
        }
    }
}

/// Exact token count for an OpenAI encoding ("o200k_base", "cl100k_base", ...) or model name ("gpt-4o"),
/// computed offline by the Rust `tiktoken-rs` crate.
#[pyfunction]
fn count_tokens(py: Python<'_>, name: &str, text: &str) -> PyResult<u64> {
    py.detach(|| context_manager::count_tokens(name, text))
        .map_err(err)
}

#[pyfunction]
fn encodings() -> Vec<String> {
    context_manager::ENCODINGS
        .iter()
        .map(|s| s.to_string())
        .collect()
}

#[pyfunction]
fn estimate_tokens(text: &str) -> u64 {
    context_manager::estimate_tokens(text)
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<Core>()?;
    m.add_function(wrap_pyfunction!(estimate_tokens, m)?)?;
    m.add_function(wrap_pyfunction!(count_tokens, m)?)?;
    m.add_function(wrap_pyfunction!(encodings, m)?)?;
    m.add("CoreError", m.py().get_type::<CoreError>())?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}

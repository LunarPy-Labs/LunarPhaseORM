use pyo3::prelude::*;
use pyo3::sync::PyOnceLock;
use pyo3::types::{PyBool, PyBytes, PyDict, PyFloat, PyInt, PyString};
use rustc_hash::FxHashMap;
use std::time::Instant;

static DEEPCOPY: PyOnceLock<Py<PyAny>> = PyOnceLock::new();

/// Snapshot value for `value`: immutable primitives are shared, anything else
/// (dict, list, custom objects...) is deep-copied so in-place mutation of the
/// current value shows up as a change.
fn snapshot_copy(py: Python<'_>, value: &Bound<'_, PyAny>) -> PyResult<Py<PyAny>> {
    if value.is_none()
        || value.is_exact_instance_of::<PyString>()
        || value.is_exact_instance_of::<PyInt>()
        || value.is_exact_instance_of::<PyBool>()
        || value.is_exact_instance_of::<PyFloat>()
        || value.is_exact_instance_of::<PyBytes>()
    {
        return Ok(value.clone().unbind());
    }
    let deepcopy = DEEPCOPY.get_or_try_init(py, || -> PyResult<Py<PyAny>> {
        Ok(py.import("copy")?.getattr("deepcopy")?.unbind())
    })?;
    deepcopy.call1(py, (value.clone(),))
}

/// Python `!=` semantics: a missing snapshot or a failing comparison counts as changed.
fn differs(py: Python<'_>, snapshot: &Option<Py<PyAny>>, current: &Py<PyAny>) -> bool {
    match snapshot {
        None => true,
        Some(snap) => {
            if snap.is(current) {
                return false;
            }
            match snap.bind(py).eq(current.bind(py)) {
                Ok(equal) => !equal,
                Err(_) => true,
            }
        }
    }
}

struct FieldEntry {
    name: String,
    /// `None` when the field did not exist when the snapshot was taken.
    snapshot: Option<Py<PyAny>>,
    current: Py<PyAny>,
}

/// Dirty tracker with the same semantics as the Python `PyStateTracker`.
/// Fields keep insertion order so generated UPDATE statements are stable.
#[pyclass]
#[derive(Default)]
pub struct StateTracker {
    entries: Vec<FieldEntry>,
    index: FxHashMap<String, usize>,
}

impl StateTracker {
    fn rebuild_index(&mut self) {
        self.index.clear();
        for (i, entry) in self.entries.iter().enumerate() {
            self.index.insert(entry.name.clone(), i);
        }
    }
}

#[pymethods]
impl StateTracker {
    #[new]
    pub fn new(py: Python<'_>) -> PyResult<Self> {
        crate::warn_deprecated(
            py,
            c"StateTracker is deprecated and will be removed in 1.0.0; Model no longer uses it",
        )?;
        Ok(Self::default())
    }

    pub fn set_initial_state(&mut self, py: Python<'_>, data: &Bound<'_, PyDict>) -> PyResult<()> {
        self.entries.clear();
        self.index.clear();
        self.entries.reserve(data.len());
        self.index.reserve(data.len());

        for (k, v) in data.iter() {
            let name = k.extract::<String>()?;
            let snapshot = snapshot_copy(py, &v)?;
            self.index.insert(name.clone(), self.entries.len());
            self.entries.push(FieldEntry {
                name,
                snapshot: Some(snapshot),
                current: v.unbind(),
            });
        }
        Ok(())
    }

    pub fn set_field(&mut self, field: String, value: &Bound<'_, PyAny>) -> PyResult<()> {
        let obj = value.clone().unbind();
        if let Some(&i) = self.index.get(&field) {
            self.entries[i].current = obj;
        } else {
            self.index.insert(field.clone(), self.entries.len());
            self.entries.push(FieldEntry {
                name: field,
                snapshot: None,
                current: obj,
            });
        }
        Ok(())
    }

    pub fn get_field(&self, py: Python<'_>, field: &str) -> Py<PyAny> {
        match self.index.get(field) {
            Some(&i) => self.entries[i].current.clone_ref(py),
            None => py.None(),
        }
    }

    pub fn is_dirty(&self, py: Python<'_>) -> bool {
        self.entries
            .iter()
            .any(|e| differs(py, &e.snapshot, &e.current))
    }

    pub fn dirty_fields(&self, py: Python<'_>) -> Vec<String> {
        self.entries
            .iter()
            .filter(|e| differs(py, &e.snapshot, &e.current))
            .map(|e| e.name.clone())
            .collect()
    }

    pub fn get_dirty_changes<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let dict = PyDict::new(py);
        for e in &self.entries {
            if differs(py, &e.snapshot, &e.current) {
                dict.set_item(&e.name, e.current.clone_ref(py))?;
            }
        }
        Ok(dict)
    }

    pub fn hydrate_snapshot(&mut self, py: Python<'_>) -> PyResult<()> {
        for e in self.entries.iter_mut() {
            let snapshot = snapshot_copy(py, e.current.bind(py))?;
            e.snapshot = Some(snapshot);
        }
        Ok(())
    }

    pub fn get_current_dict<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let dict = PyDict::new(py);
        for e in &self.entries {
            dict.set_item(&e.name, e.current.clone_ref(py))?;
        }
        Ok(dict)
    }

    pub fn get_snapshot_dict<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let dict = PyDict::new(py);
        for e in &self.entries {
            if let Some(snap) = &e.snapshot {
                dict.set_item(&e.name, snap.clone_ref(py))?;
            }
        }
        Ok(dict)
    }

    /// Replace the snapshot (used to undo a failed Unit of Work commit).
    pub fn restore_snapshot(&mut self, py: Python<'_>, data: &Bound<'_, PyDict>) -> PyResult<()> {
        for e in self.entries.iter_mut() {
            e.snapshot = match data.get_item(&e.name)? {
                Some(value) => Some(snapshot_copy(py, &value)?),
                None => None,
            };
        }
        Ok(())
    }

    /// Discard unsaved changes: current values go back to the snapshot.
    pub fn revert_changes(&mut self, py: Python<'_>) -> PyResult<()> {
        let mut kept = Vec::with_capacity(self.entries.len());
        for mut e in std::mem::take(&mut self.entries) {
            if let Some(snap) = &e.snapshot {
                e.current = snapshot_copy(py, snap.bind(py))?;
                kept.push(e);
            }
        }
        self.entries = kept;
        self.rebuild_index();
        Ok(())
    }

    /// Pure Rust Native Benchmark (Rust -> Rust) executing 100% in C/Rust memory using FxHashMap
    #[staticmethod]
    pub fn benchmark_pure_rust(count: usize) -> f64 {
        let start = Instant::now();
        let mut trackers: Vec<NativeRustTracker> = (0..count).map(NativeRustTracker::new).collect();

        for tracker in &mut trackers {
            tracker.set_field("age", "26");
            let _ = tracker.is_dirty();
            tracker.hydrate();
        }

        start.elapsed().as_secs_f64()
    }
}

/// Standalone Pure Rust Native Tracker using FxHashMap for exact Rust -> Rust timing
struct NativeRustTracker {
    fields: FxHashMap<String, (String, String)>, // (snapshot, current)
}

impl NativeRustTracker {
    fn new(id: usize) -> Self {
        let mut fields = FxHashMap::default();
        fields.insert("id".to_string(), (id.to_string(), id.to_string()));
        fields.insert(
            "name".to_string(),
            ("Alice".to_string(), "Alice".to_string()),
        );
        fields.insert("age".to_string(), ("25".to_string(), "25".to_string()));
        fields.insert(
            "active".to_string(),
            ("true".to_string(), "true".to_string()),
        );
        Self { fields }
    }

    fn set_field(&mut self, field: &str, value: &str) {
        if let Some(entry) = self.fields.get_mut(field) {
            entry.1 = value.to_string();
        }
    }

    fn is_dirty(&self) -> bool {
        self.fields.values().any(|(snap, curr)| snap != curr)
    }

    fn hydrate(&mut self) {
        for entry in self.fields.values_mut() {
            entry.0 = entry.1.clone();
        }
    }
}

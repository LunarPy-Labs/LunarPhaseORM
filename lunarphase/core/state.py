"""Legacy per-instance state trackers. Deprecated: ``Model`` no longer uses them.

Field values are plain instance attributes compared with a tuple snapshot
(see ``lunarphase.core.model``). Every public name here warns and will be
removed in 1.0.0.
"""
import copy
from typing import TYPE_CHECKING, Any, Dict, List

from lunarphase._deprecation import warn_deprecated
from lunarphase._rust import rust_attr

_RustStateTracker = rust_attr(
    "StateTracker", "get_snapshot_dict", "restore_snapshot", "revert_changes"
)
_HAS_RUST_CORE = _RustStateTracker is not None

# Values of these exact types are immutable, so the snapshot can share them.
# Everything else (dict, list, custom objects...) is deep-copied so in-place
# mutation of the current value is detected as a change.
_IMMUTABLE_TYPES = frozenset({type(None), bool, int, float, complex, str, bytes})


def _snapshot_copy(value: Any) -> Any:
    if type(value) in _IMMUTABLE_TYPES:
        return value
    return copy.deepcopy(value)


def _differs(snapshot: Any, current: Any) -> bool:
    if snapshot is current:
        return False
    try:
        return bool(snapshot != current)
    except Exception:
        # Objects whose comparison raises (e.g. numpy arrays) count as changed.
        return True


_MISSING = object()


class _PyStateTracker:
    """Pure Python StateTracker; semantics match the Rust implementation.

    A field is dirty when its current value differs (by ``==``) from the
    snapshot, or when it did not exist in the snapshot at all.
    """

    def __init__(self):
        self._snapshot: Dict[str, Any] = {}
        self._current: Dict[str, Any] = {}

    def set_initial_state(self, data: Dict[str, Any]):
        self._current = dict(data)
        self._snapshot = {k: _snapshot_copy(v) for k, v in data.items()}

    def set_field(self, field: str, value: Any):
        self._current[field] = value

    def get_field(self, field: str) -> Any:
        return self._current.get(field)

    def is_dirty(self) -> bool:
        snapshot = self._snapshot
        return any(_differs(snapshot.get(k, _MISSING), v) for k, v in self._current.items())

    def dirty_fields(self) -> List[str]:
        snapshot = self._snapshot
        return [k for k, v in self._current.items() if _differs(snapshot.get(k, _MISSING), v)]

    def get_dirty_changes(self) -> Dict[str, Any]:
        return {k: self._current[k] for k in self.dirty_fields()}

    def hydrate_snapshot(self):
        self._snapshot = {k: _snapshot_copy(v) for k, v in self._current.items()}

    def get_current_dict(self) -> Dict[str, Any]:
        return dict(self._current)

    def get_snapshot_dict(self) -> Dict[str, Any]:
        return dict(self._snapshot)

    def restore_snapshot(self, data: Dict[str, Any]):
        """Replace the snapshot (used to undo a failed Unit of Work commit)."""
        self._snapshot = {
            k: _snapshot_copy(data[k]) for k in self._current if k in data
        }

    def revert_changes(self):
        """Discard unsaved changes: current values go back to the snapshot."""
        self._current = {k: _snapshot_copy(v) for k, v in self._snapshot.items()}


def _create_state_tracker():
    """Factory function returning RustStateTracker if available, otherwise PyStateTracker."""
    if _HAS_RUST_CORE:
        return _RustStateTracker()
    return _PyStateTracker()


_DEPRECATED = {
    "PyStateTracker": lambda: _PyStateTracker,
    "RustStateTracker": lambda: _RustStateTracker,
    "HAS_RUST_CORE": lambda: _HAS_RUST_CORE,
    "create_state_tracker": lambda: _create_state_tracker,
}

if TYPE_CHECKING:
    PyStateTracker = _PyStateTracker
    RustStateTracker: Any = _RustStateTracker
    HAS_RUST_CORE: bool = _HAS_RUST_CORE
    create_state_tracker = _create_state_tracker
else:
    def __getattr__(name: str) -> Any:
        get = _DEPRECATED.get(name)
        if get is None:
            raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
        warn_deprecated(f"lunarphase.core.state.{name}", "Model keeps field values as plain attributes")
        return get()

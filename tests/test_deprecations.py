"""Legacy names that Model no longer uses warn and will be removed in 1.0.0."""
import importlib
import subprocess
import sys
import warnings

import pytest

import lunarphase.core.state as state_module
from lunarphase._rust import rust_attr

PYTHON_NAMES = [
    ("lunarphase.core.state", "PyStateTracker"),
    ("lunarphase.core.state", "RustStateTracker"),
    ("lunarphase.core.state", "HAS_RUST_CORE"),
    ("lunarphase.core.state", "create_state_tracker"),
    ("lunarphase.core.model", "RustQueryCompiler"),
    ("lunarphase.core.model", "HAS_RUST_COMPILER"),
    ("lunarphase.query.builder", "RustQueryCompiler"),
    ("lunarphase.query.builder", "HAS_RUST_COMPILER"),
]


@pytest.mark.parametrize("module_name, name", PYTHON_NAMES)
def test_python_names_warn_and_still_work(module_name, name):
    module = importlib.import_module(module_name)
    with pytest.warns(DeprecationWarning, match=rf"{module_name}\.{name} is deprecated and will be removed in 1\.0\.0"):
        value = getattr(module, name)
    if name == "PyStateTracker":
        assert value is state_module._PyStateTracker
    elif name.startswith("HAS_"):
        assert isinstance(value, bool)


def test_warnings_point_at_the_caller():
    with pytest.warns(DeprecationWarning) as caught:
        from lunarphase.core.state import PyStateTracker  # noqa: F401
    assert caught[0].filename == __file__


def test_unknown_names_still_raise_attribute_error():
    for module_name in ("lunarphase.core.state", "lunarphase.core.model", "lunarphase.query.builder"):
        with pytest.raises(AttributeError, match="has no attribute 'nope'"):
            getattr(importlib.import_module(module_name), "nope")


def test_importing_the_package_does_not_warn():
    code = "import lunarphase, lunarphase.core.state, lunarphase.core.model, lunarphase.query.builder"
    result = subprocess.run([sys.executable, "-W", "error::DeprecationWarning", "-c", code],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["StateTracker", "QueryCompiler", "BatchAggregator"])
def test_rust_classes_warn_when_created(name):
    cls = rust_attr(name)
    if cls is None:
        pytest.skip("Rust extension not built")
    with pytest.warns(DeprecationWarning, match=f"{name} is deprecated and will be removed in 1.0.0") as caught:
        cls()
    assert caught[0].filename == __file__


def test_schema_diff_engine_is_not_deprecated():
    cls = rust_attr("SchemaDiffEngine")
    if cls is None:
        pytest.skip("Rust extension not built")
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        cls()

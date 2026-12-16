"""APIs removed in 1.0.0, after being deprecated in the 0.x development line.

The Rust StateTracker, QueryCompiler and BatchAggregator were never used by
the ORM (crossing the Python/Rust boundary cost more than the work they did;
see BENCHMARK.md). Only SchemaDiffEngine remains in the compiled extension.
"""
import importlib

import pytest


def test_the_extension_only_has_schema_diff_engine():
    rs = pytest.importorskip("lunarphase._lunarphase_rs")
    assert hasattr(rs, "SchemaDiffEngine")
    for name in ("StateTracker", "QueryCompiler", "BatchAggregator"):
        assert not hasattr(rs, name), name


def test_the_state_tracker_module_is_gone():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("lunarphase.core.state")


@pytest.mark.parametrize("module", ["lunarphase.core.model", "lunarphase.query.builder"])
@pytest.mark.parametrize("name", ["RustQueryCompiler", "HAS_RUST_COMPILER"])
def test_the_compiler_aliases_are_gone(module, name):
    assert not hasattr(importlib.import_module(module), name)

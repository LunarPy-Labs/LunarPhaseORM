"""Single entry point for the optional Rust extension (``_lunarphase_rs``).

Set ``LUNARPHASE_DISABLE_RUST=1`` to force the pure-Python fallbacks, which is
how the test suite checks that both implementations behave the same.
"""

import os
from typing import Any, Optional

_rs: Optional[Any] = None

if os.environ.get("LUNARPHASE_DISABLE_RUST", "").strip().lower() not in ("1", "true", "yes"):
    try:
        from lunarphase import _lunarphase_rs as _rs  # type: ignore[attr-defined, no-redef]
    except ImportError:
        _rs = None


def rust_attr(name: str, *required_methods: str) -> Optional[Any]:
    """Return a class from the Rust extension, or None when it is unavailable.

    ``required_methods`` guards against a stale compiled extension that predates
    methods the Python layer now relies on; such a build falls back to Python.
    """
    if _rs is None:
        return None
    obj = getattr(_rs, name, None)
    if obj is None:
        return None
    if any(not hasattr(obj, method) for method in required_methods):
        return None
    return obj

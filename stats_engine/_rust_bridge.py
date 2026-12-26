"""Optional Rust PyO3 backend loader with transparent pure-Python fallback."""
from __future__ import annotations

import os
from typing import Any

_BACKEND: Any = None
_LOADED = False


def get_rust_backend() -> Any | None:
    """Return the compiled `_aco_rust` PyO3 module unless disabled via ACO_DISABLE_RUST=1."""
    global _BACKEND, _LOADED
    if os.environ.get("ACO_DISABLE_RUST") == "1":
        return None
    if not _LOADED:
        _LOADED = True
        try:
            import _aco_rust  # type: ignore[import-not-found]

            _BACKEND = _aco_rust
        except ImportError:
            _BACKEND = None
    return _BACKEND

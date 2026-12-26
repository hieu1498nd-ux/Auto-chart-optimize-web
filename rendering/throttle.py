"""Debounce utility for interactive UI events."""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer


class Debouncer(QObject):
    """Delays execution until input settles (text filter, slider release, resize)."""

    def __init__(self, delay_ms: int = 100, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._delay_ms = max(1, int(delay_ms))
        self._fn: Callable[..., Any] | None = None
        self._args: tuple[Any, ...] = ()
        self._kwargs: dict[str, Any] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fire)

    def trigger(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        self._timer.start(self._delay_ms)

    def cancel(self) -> None:
        self._timer.stop()
        self._fn = None

    def _fire(self) -> None:
        fn = self._fn
        if fn is None:
            return
        args = self._args
        kwargs = self._kwargs
        self._fn = None
        fn(*args, **kwargs)

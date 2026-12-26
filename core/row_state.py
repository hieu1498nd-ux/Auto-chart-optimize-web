"""Centralized row-state bitmask array for O(1) linked brushing across all views."""
from __future__ import annotations

from typing import Iterable, Literal

import numpy as np
from PySide6.QtCore import QObject, Signal

FLAG_SELECTED: int = 1 << 0  # 1
FLAG_EXCLUDED: int = 1 << 1  # 2
FLAG_HIDDEN: int = 1 << 2    # 4
FLAG_LABELED: int = 1 << 3   # 8

SelectionMode = Literal["replace", "add", "subtract", "toggle"]


class RowStateArray(QObject):
    """Vectorized per-row state array backed by contiguous NumPy arrays.

    Manages:
      - ``flags`` (`np.uint8`): bitmask of SELECTED, EXCLUDED, HIDDEN, LABELED.
      - ``color_idx`` (`np.int16`): custom row color index (-1 = default).
      - ``marker_idx`` (`np.int8`): custom row marker index (0 = default).
    """

    selectionChanged = Signal(object)
    statesChanged = Signal()
    colorsChanged = Signal()

    def __init__(self, n_rows: int = 0, parent: QObject | None = None) -> None:
        super().__init__(parent)
        n = max(0, int(n_rows))
        self.flags: np.ndarray = np.zeros(n, dtype=np.uint8)
        self.color_idx: np.ndarray = np.full(n, -1, dtype=np.int16)
        self.marker_idx: np.ndarray = np.zeros(n, dtype=np.int8)

    def __len__(self) -> int:
        return int(self.flags.shape[0])

    # ── Mask queries (zero-loop C-speed NumPy) ───────────────────────────
    def selected_mask(self) -> np.ndarray:
        return (self.flags & FLAG_SELECTED) != 0

    def excluded_mask(self) -> np.ndarray:
        return (self.flags & FLAG_EXCLUDED) != 0

    def hidden_mask(self) -> np.ndarray:
        return (self.flags & FLAG_HIDDEN) != 0

    def labeled_mask(self) -> np.ndarray:
        return (self.flags & FLAG_LABELED) != 0

    def active_mask(self) -> np.ndarray:
        """Rows not excluded from analysis."""
        return (self.flags & FLAG_EXCLUDED) == 0

    def visible_mask(self) -> np.ndarray:
        """Rows neither excluded nor hidden from plots."""
        return (self.flags & (FLAG_EXCLUDED | FLAG_HIDDEN)) == 0

    def selected_indices(self) -> np.ndarray:
        return np.flatnonzero(self.selected_mask())

    def excluded_indices(self) -> np.ndarray:
        return np.flatnonzero(self.excluded_mask())

    def hidden_indices(self) -> np.ndarray:
        return np.flatnonzero(self.hidden_mask())

    def labeled_indices(self) -> np.ndarray:
        return np.flatnonzero(self.labeled_mask())

    # ── Helpers ──────────────────────────────────────────────────────────
    def _to_mask(self, indices_or_mask: Iterable[int] | np.ndarray | None) -> np.ndarray:
        n = len(self.flags)
        if indices_or_mask is None:
            return np.zeros(n, dtype=bool)
        if isinstance(indices_or_mask, np.ndarray):
            if indices_or_mask.dtype == bool:
                if indices_or_mask.shape[0] != n:
                    raise ValueError(f"Boolean mask length {indices_or_mask.shape[0]} != {n}")
                return indices_or_mask
            idx = indices_or_mask.astype(np.int64, copy=False)
            idx = idx[(idx >= 0) & (idx < n)]
            mask = np.zeros(n, dtype=bool)
            mask[idx] = True
            return mask
        arr = np.fromiter((int(i) for i in indices_or_mask), dtype=np.int64)
        arr = arr[(arr >= 0) & (arr < n)]
        mask = np.zeros(n, dtype=bool)
        if arr.size:
            mask[arr] = True
        return mask

    # ── Selection operations ─────────────────────────────────────────────
    def set_selected(
        self,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        mode: SelectionMode = "replace",
        *,
        emit: bool = True,
    ) -> None:
        target = self._to_mask(indices_or_mask)
        if mode == "replace":
            self.flags &= np.uint8(~FLAG_SELECTED & 0xFF)
            self.flags[target] |= np.uint8(FLAG_SELECTED)
        elif mode == "add":
            self.flags[target] |= np.uint8(FLAG_SELECTED)
        elif mode == "subtract":
            self.flags[target] &= np.uint8(~FLAG_SELECTED & 0xFF)
        elif mode == "toggle":
            self.flags[target] ^= np.uint8(FLAG_SELECTED)
        else:
            raise ValueError(f"Unsupported selection mode: {mode}")
        if emit:
            self.selectionChanged.emit(self.selected_mask())

    def invert_selection(self, *, emit: bool = True) -> None:
        self.flags ^= np.uint8(FLAG_SELECTED)
        if emit:
            self.selectionChanged.emit(self.selected_mask())

    def clear_selection(self, *, emit: bool = True) -> None:
        self.flags &= np.uint8(~FLAG_SELECTED & 0xFF)
        if emit:
            self.selectionChanged.emit(self.selected_mask())

    # ── Excluded / Hidden / Labeled operations ───────────────────────────
    def _set_flag(
        self,
        flag: int,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        value: bool,
        *,
        emit: bool = True,
    ) -> None:
        target = self._to_mask(indices_or_mask)
        if value:
            self.flags[target] |= np.uint8(flag)
        else:
            self.flags[target] &= np.uint8(~flag & 0xFF)
        if emit:
            self.statesChanged.emit()

    def set_excluded(
        self,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        value: bool = True,
        *,
        emit: bool = True,
    ) -> None:
        self._set_flag(FLAG_EXCLUDED, indices_or_mask, value, emit=emit)

    def clear_exclusions(self, *, emit: bool = True) -> None:
        self.flags &= np.uint8(~FLAG_EXCLUDED & 0xFF)
        if emit:
            self.statesChanged.emit()

    def set_hidden(
        self,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        value: bool = True,
        *,
        emit: bool = True,
    ) -> None:
        self._set_flag(FLAG_HIDDEN, indices_or_mask, value, emit=emit)

    def clear_hidden(self, *, emit: bool = True) -> None:
        self.flags &= np.uint8(~FLAG_HIDDEN & 0xFF)
        if emit:
            self.statesChanged.emit()

    def set_labeled(
        self,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        value: bool = True,
        *,
        emit: bool = True,
    ) -> None:
        self._set_flag(FLAG_LABELED, indices_or_mask, value, emit=emit)

    def clear_labeled(self, *, emit: bool = True) -> None:
        self.flags &= np.uint8(~FLAG_LABELED & 0xFF)
        if emit:
            self.statesChanged.emit()

    # ── Color / Marker index operations ──────────────────────────────────
    def set_color_index(
        self,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        idx: int,
        *,
        emit: bool = True,
    ) -> None:
        target = self._to_mask(indices_or_mask)
        self.color_idx[target] = np.int16(idx)
        if emit:
            self.colorsChanged.emit()

    def set_marker_index(
        self,
        indices_or_mask: Iterable[int] | np.ndarray | None,
        idx: int,
        *,
        emit: bool = True,
    ) -> None:
        target = self._to_mask(indices_or_mask)
        self.marker_idx[target] = np.int8(idx)
        if emit:
            self.colorsChanged.emit()

    # ── Lifecycle & Subsetting ───────────────────────────────────────────
    def resize(self, n_rows: int) -> None:
        n = max(0, int(n_rows))
        old_n = len(self.flags)
        if n == old_n:
            return
        new_flags = np.zeros(n, dtype=np.uint8)
        new_colors = np.full(n, -1, dtype=np.int16)
        new_markers = np.zeros(n, dtype=np.int8)
        keep = min(n, old_n)
        if keep > 0:
            new_flags[:keep] = self.flags[:keep]
            new_colors[:keep] = self.color_idx[:keep]
            new_markers[:keep] = self.marker_idx[:keep]
        self.flags = new_flags
        self.color_idx = new_colors
        self.marker_idx = new_markers

    def subset(self, indices: np.ndarray) -> "RowStateArray":
        idx = np.asarray(indices, dtype=np.int64)
        out = RowStateArray(len(idx))
        if idx.size:
            out.flags = self.flags[idx].copy()
            out.color_idx = self.color_idx[idx].copy()
            out.marker_idx = self.marker_idx[idx].copy()
        return out

    def counts(self) -> dict[str, int]:
        return {
            "total": int(len(self.flags)),
            "selected": int(np.count_nonzero(self.flags & FLAG_SELECTED)),
            "excluded": int(np.count_nonzero(self.flags & FLAG_EXCLUDED)),
            "hidden": int(np.count_nonzero(self.flags & FLAG_HIDDEN)),
            "labeled": int(np.count_nonzero(self.flags & FLAG_LABELED)),
            "active": int(np.count_nonzero((self.flags & FLAG_EXCLUDED) == 0)),
        }

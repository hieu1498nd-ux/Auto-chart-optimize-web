"""JMP-style interactive Tabulate pivot table window."""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
from typing import Any
import uuid

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pandas as pd
from PySide6.QtCore import QMimeData, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QDrag,
    QFont,
    QFontMetrics,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from i18n import DEFAULT_LANGUAGE
from jmp_icons import (
    ensure_checkbox_check_path,
    ensure_combobox_chevron_path,
    make_column_icon,
    make_red_triangle_badge_icon,
    make_search_icon,
    make_tabulate_toolbar_icon,
)
from jmp_models import JMPDataTableModel
from ui_shared import apply_app_theme, get_current_language, get_current_theme, get_language_bus, get_theme_bus

JMP_COLUMN_MIME = "application/x-jmp-column"
JMP_STAT_MIME = "application/x-jmp-stat"
JMP_NODE_MIME = "application/x-jmp-tabulate-node"

TABULATE_TOOLBAR_TOOLS: tuple[str, ...] = (
    "Arrow",
    "Help",
    "Selection",
    "Scroller",
    "Grabber",
    "Brush",
    "Lasso",
    "Magnifier",
    "Crosshair",
    "Ruler",
    "Home",
    "Data Table",
)

TABULATE_STATISTICS: tuple[str, ...] = (
    "N",
    "Mean",
    "Std Dev",
    "Min",
    "Max",
    "Range",
    "% of Total",
    "N Missing",
    "N Categories",
    "Sum",
    "Sum Wgt",
    "Variance",
    "Std Err",
    "CV",
    "Median",
    "Median Absolute Deviation",
    "Geometric Mean",
    "Interquartile Range",
    "Quantiles",
    "Column %",
    "Row %",
    "All",
)

_PERCENT_STATS = frozenset({"% of Total", "Column %", "Row %"})
_COUNT_STATS = frozenset({"N", "All", "N Missing", "N Categories"})
_NUMERIC_STATS = frozenset({
    "Mean",
    "Std Dev",
    "Min",
    "Max",
    "Range",
    "N Missing",
    "Sum",
    "Sum Wgt",
    "Variance",
    "Std Err",
    "CV",
    "Median",
    "Median Absolute Deviation",
    "Geometric Mean",
    "Interquartile Range",
    "Quantiles",
})


def _new_node_id() -> str:
    return uuid.uuid4().hex[:10]


def _make_node(kind: str, name: str, children: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": _new_node_id(),
        "kind": str(kind),
        "name": str(name),
        "children": list(children) if children is not None else [],
    }


def _normalize_display_name(name: str) -> str:
    """Strip embedded line breaks for single-line display while preserving raw DataFrame keys."""
    return str(name).replace("\r\n", "").replace("\n", "").replace("\r", "")


def _safe_groupby(
    cur_df: pd.DataFrame,
    col_name: str,
    dropna: bool,
    order_by_count: bool,
    freq_col: str = "",
) -> list[tuple[Any, pd.DataFrame]]:
    """Group DataFrame safely across pandas 2.3+ / 3.x including NaN values without Categorical crash."""
    if cur_df.empty or col_name not in cur_df.columns:
        return []
    series = cur_df[col_name]
    na_mask = series.isna()
    has_na = bool(na_mask.any())
    non_na_df = cur_df.loc[~na_mask] if has_na else cur_df

    groups: list[tuple[Any, pd.DataFrame]] = []
    if not non_na_df.empty:
        # Iterate explicitly — never call len(gb) or gb.groups, which can fail in pandas 2.3.3
        # when constructing Categorical codes on certain dtypes.
        gb = non_na_df.groupby(col_name, dropna=True, sort=not order_by_count, observed=True)
        for g_val, g_df in gb:
            groups.append((g_val, g_df))
    if not dropna and has_na:
        groups.append((np.nan, cur_df.loc[na_mask]))

    if order_by_count and len(groups) > 1:
        use_freq = bool(freq_col and freq_col in cur_df.columns)

        def _count_key(pair: tuple[Any, pd.DataFrame]) -> float:
            g_df = pair[1]
            if use_freq:
                return float(pd.to_numeric(g_df[freq_col], errors="coerce").fillna(0.0).sum())
            return float(len(g_df))

        groups.sort(key=_count_key, reverse=True)
    return groups


def _make_drag_pill_pixmap(label: str, is_dark: bool = False) -> tuple[QPixmap, QPoint]:
    """Render a crisp 2x HiDPI drag pill pixmap and return (pixmap, logical_hotspot)."""
    dpr = 2.0
    text = _normalize_display_name(label)
    if len(text) > 32:
        text = text[:29] + "…"
    font = QFont("Helvetica Neue", 11)
    fm = QFontMetrics(font)
    lw = max(48, fm.horizontalAdvance(text) + 18)
    lh = 22
    pm = QPixmap(int(lw * dpr), int(lh * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    bg = QColor("#1e293b") if is_dark else QColor("#dbeafe")
    border = QColor("#60a5fa") if is_dark else QColor("#2b7cf6")
    fg = QColor("#f8fafc") if is_dark else QColor("#111827")
    p.setBrush(bg)
    p.setPen(QPen(border, 1.0))
    p.drawRoundedRect(QRectF(0.5, 0.5, lw - 1.0, lh - 1.0), 4.0, 4.0)
    p.setFont(font)
    p.setPen(fg)
    p.drawText(QRectF(8.0, 0.0, lw - 16.0, lh), Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return pm, QPoint(lw // 2, lh // 2)


# ── Tree Manipulation Helpers ─────────────────────────────────────────────
def _tree_to_entries(nodes: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Flatten a tree back to unique (kind, name) pairs for backward-compatible callers."""
    out: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def _walk(items: list[dict[str, Any]]) -> None:
        for nd in items:
            kind = nd.get("kind", "col")
            name = str(nd.get("name", ""))
            entry = ("stat", "All") if kind == "all" else (kind, name)
            if entry not in seen:
                seen.add(entry)
                out.append(entry)
            _walk(nd.get("children", []))

    _walk(nodes)
    return out


def _entries_to_tree(entries: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """Convert flat (kind, name) list into a nested column tree with stat/All branches."""
    col_names: list[str] = []
    stat_names: list[str] = []
    has_all = False
    for kind, name in entries:
        k = str(kind)
        n = str(name)
        if k == "all" or (n == "All" and k in ("stat", "all")):
            has_all = True
        elif k == "col":
            col_names.append(n)
        elif k == "stat":
            stat_names.append(n)

    roots: list[dict[str, Any]] = []
    if col_names:
        cur: dict[str, Any] | None = None
        for cname in col_names:
            node = _make_node("col", cname)
            if cur is None:
                roots.append(node)
            else:
                cur["children"].append(node)
            cur = node
        if cur is not None:
            for sname in stat_names:
                cur["children"].append(_make_node("stat", sname))
    else:
        for sname in stat_names:
            roots.append(_make_node("stat", sname))

    if has_all:
        roots.append(_make_node("all", "All"))
    return roots


def _find_node_with_parent(
    nodes: list[dict[str, Any]],
    node_id: str,
    parent: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], int, dict[str, Any] | None] | None:
    for idx, nd in enumerate(nodes):
        if nd.get("id") == node_id:
            return nodes, idx, parent
        found = _find_node_with_parent(nd.get("children", []), node_id, nd)
        if found is not None:
            return found
    return None


def _remove_node_by_id(nodes: list[dict[str, Any]], node_id: str) -> dict[str, Any] | None:
    found = _find_node_with_parent(nodes, node_id)
    if found is None:
        return None
    container, idx, _parent = found
    return container.pop(idx)


def _node_contains_id(node: dict[str, Any], target_id: str) -> bool:
    if node.get("id") == target_id:
        return True
    return any(_node_contains_id(ch, target_id) for ch in node.get("children", []))


def _insert_node_relative(
    nodes: list[dict[str, Any]],
    new_node: dict[str, Any],
    target_id: str | None,
    relation: str,
) -> None:
    """Insert new_node into nodes relative to target_id ('before'|'after'|'child'|'append')."""
    if target_id is None or relation == "append":
        nodes.append(new_node)
        return
    found = _find_node_with_parent(nodes, target_id)
    if found is None:
        nodes.append(new_node)
        return
    container, idx, _parent = found
    target = container[idx]
    if relation == "before":
        container.insert(idx, new_node)
    elif relation == "after":
        container.insert(idx + 1, new_node)
    elif relation == "child":
        target.setdefault("children", []).append(new_node)
    elif relation == "wrap":
        wrapped = container.pop(idx)
        new_node.setdefault("children", []).append(wrapped)
        container.insert(idx, new_node)
    else:
        container.insert(idx + 1, new_node)


def _node_depth(node: dict[str, Any], is_col_axis: bool) -> int:
    """Compute header depth required by a single node subtree."""
    kind = node.get("kind", "col")
    children = node.get("children", [])
    if kind == "stat" or kind == "all":
        if not children:
            return 1
        return 1 + max(_node_depth(ch, is_col_axis) for ch in children)
    # Column grouping node contributes 2 levels on the column axis (col name + value)
    own = 2 if is_col_axis else 1
    if not children:
        return own
    return own + max(_node_depth(ch, is_col_axis) for ch in children)


def _tree_has_stat(nodes: list[dict[str, Any]]) -> bool:
    for nd in nodes:
        if nd.get("kind") == "stat":
            return True
        if _tree_has_stat(nd.get("children", [])):
            return True
    return False


# ── Draggable Source Lists ────────────────────────────────────────────────
class _DraggableColumnList(QListWidget):
    """Column list supporting drag-and-drop with application/x-jmp-column (no text/plain MIME)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(13, 13))

    def startDrag(self, supportedActions: Qt.DropAction) -> None:  # noqa: N802
        item = self.currentItem()
        if item is None:
            return
        col_name = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
        mime = QMimeData()
        mime.setData(JMP_COLUMN_MIME, col_name.encode("utf-8"))
        # Intentionally NO mime.setText() to prevent text/plain drops & conflicts
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm, hotspot = _make_drag_pill_pixmap(col_name, get_current_theme() == "dark")
        drag.setPixmap(pm)
        drag.setHotSpot(hotspot)
        drag.exec(Qt.DropAction.CopyAction)


class _DraggableStatList(QListWidget):
    """Statistics list with middle-elision and application/x-jmp-stat (no text/plain MIME)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setUniformItemSizes(True)

    def startDrag(self, supportedActions: Qt.DropAction) -> None:  # noqa: N802
        item = self.currentItem()
        if item is None:
            return
        stat_name = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
        mime = QMimeData()
        mime.setData(JMP_STAT_MIME, stat_name.encode("utf-8"))
        # Intentionally NO mime.setText()
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm, hotspot = _make_drag_pill_pixmap(stat_name, get_current_theme() == "dark")
        drag.setPixmap(pm)
        drag.setHotSpot(hotspot)
        drag.exec(Qt.DropAction.CopyAction)


class _SingleColumnDropField(QLineEdit):
    """Crisp 0px-radius single-column drop target for Freq, Weight, and Page Column."""

    changed = Signal()

    def __init__(self, role_name: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._role_name = role_name
        self._column_name: str = ""
        self._drag_start_pos: QPoint | None = None
        self._dropped_inside_valid_target = False
        self._locked = False
        self._accept_validator = None
        self._on_rejected = None
        self.setReadOnly(True)
        self.setAcceptDrops(True)
        self.setPlaceholderText("")  # Exact JMP parity: no placeholder text
        self.setClearButtonEnabled(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def set_validator(self, fn, on_rejected=None) -> None:
        self._accept_validator = fn
        self._on_rejected = on_rejected

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        self.setAcceptDrops(not self._locked)

    def column_name(self) -> str:
        return self._column_name

    def set_column_name(self, name: str) -> None:
        clean = str(name).strip()
        if clean and self._accept_validator is not None and not self._accept_validator(clean):
            if self._on_rejected is not None:
                self._on_rejected(self._role_name, clean)
            return
        if clean == self._column_name:
            return
        self._column_name = clean
        self.setText(_normalize_display_name(clean))
        self.setToolTip(clean if clean else "")
        self.changed.emit()

    def clear_column(self) -> None:
        self.set_column_name("")

    def _show_context_menu(self, pos: QPoint) -> None:
        if not self._column_name or self._locked:
            return
        menu = QMenu(self)
        act_clear = QAction("Remove", self)
        act_clear.triggered.connect(self.clear_column)
        menu.addAction(act_clear)
        menu.exec(self.mapToGlobal(pos))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if not self._locked and event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.clear_column()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._column_name and not self._locked:
            self._drag_start_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._drag_start_pos is None
            or not self._column_name
            or self._locked
            or not (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            super().mouseMoveEvent(event)
            return
        dist = (event.position().toPoint() - self._drag_start_pos).manhattanLength()
        if dist < QApplication.startDragDistance():
            return
        self._drag_start_pos = None
        col_name = self._column_name
        mime = QMimeData()
        mime.setData(JMP_COLUMN_MIME, col_name.encode("utf-8"))
        # Intentionally NO mime.setText()
        drag = QDrag(self)
        drag.setMimeData(mime)
        pm, hotspot = _make_drag_pill_pixmap(col_name, get_current_theme() == "dark")
        drag.setPixmap(pm)
        drag.setHotSpot(hotspot)
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction)
        cursor_local = self.mapFromGlobal(QCursor.pos())
        if not self.rect().contains(cursor_local):
            if self._column_name == col_name:
                self.clear_column()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if not self._locked and event.mimeData().hasFormat(JMP_COLUMN_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        if self._locked:
            event.ignore()
            return
        md = event.mimeData()
        if md.hasFormat(JMP_COLUMN_MIME):
            name = bytes(md.data(JMP_COLUMN_MIME)).decode("utf-8")
            self.set_column_name(name)
            event.acceptProposedAction()
        else:
            event.ignore()


# ── Drop Zone Widget (Backward-Compatible Adapter + Live Empty-Axis Zone) ─
class _TabulateDropZone(QFrame):
    """Axis drop zone holding a recursive tree with backward-compatible entries() adapter."""

    changed = Signal()
    nodeDropped = Signal(str, str, str, str)  # axis, source_kind, name, payload_json
    nodeRemoved = Signal(str, str)  # axis, node_id

    def __init__(
        self,
        placeholder: str,
        axis: str = "row",
        orientation: str = "vertical",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._placeholder = placeholder
        self._axis = axis
        self._orientation = orientation
        self._tree: list[dict[str, Any]] = []
        self._locked = False
        self._hovered = False
        self.setAcceptDrops(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(2)

        self.lbl_placeholder = QLabel(placeholder)
        self.lbl_placeholder.setWordWrap(True)
        self.lbl_placeholder.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.lbl_placeholder.setStyleSheet("border: none; background: transparent;")
        lay.addWidget(self.lbl_placeholder, 1)

    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        self.lbl_placeholder.setText(text)

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        self.setAcceptDrops(not self._locked)

    def tree(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._tree)

    def set_tree(self, tree: list[dict[str, Any]], emit_signal: bool = True) -> None:
        self._tree = copy.deepcopy(tree)
        self.lbl_placeholder.setVisible(len(self._tree) == 0)
        if emit_signal:
            self.changed.emit()

    def entries(self) -> list[tuple[str, str]]:
        return _tree_to_entries(self._tree)

    def set_entries(self, entries: list[tuple[str, str]]) -> None:
        self._tree = _entries_to_tree(entries)
        self.lbl_placeholder.setVisible(len(self._tree) == 0)
        self.changed.emit()

    def clear_entries(self) -> None:
        if not self._tree:
            return
        self._tree.clear()
        self.lbl_placeholder.setVisible(True)
        self.changed.emit()

    def add_entry(self, kind: str, name: str) -> None:
        k = "all" if (kind == "all" or name == "All") else kind
        cur_entries = self.entries()
        entry = ("stat", "All") if k == "all" else (k, str(name))
        if entry in cur_entries:
            return
        if k == "all":
            self._tree.append(_make_node("all", "All"))
        elif k == "col":
            # Nest columns linearly when appended sequentially
            cur_cols = [nd for nd in self._tree if nd.get("kind") == "col"]
            if not cur_cols:
                self._tree.insert(0, _make_node("col", str(name)))
            else:
                leaf = cur_cols[0]
                while True:
                    sub_cols = [ch for ch in leaf.get("children", []) if ch.get("kind") == "col"]
                    if not sub_cols:
                        break
                    leaf = sub_cols[0]
                non_cols = [ch for ch in leaf.get("children", []) if ch.get("kind") != "col"]
                new_col = _make_node("col", str(name), non_cols)
                leaf["children"] = [new_col]
        else:
            # Attach stat to innermost column leaf if present, else root
            cur_cols = [nd for nd in self._tree if nd.get("kind") == "col"]
            if not cur_cols:
                self._tree.append(_make_node("stat", str(name)))
            else:
                leaf = cur_cols[0]
                while True:
                    sub_cols = [ch for ch in leaf.get("children", []) if ch.get("kind") == "col"]
                    if not sub_cols:
                        break
                    leaf = sub_cols[0]
                leaf.setdefault("children", []).append(_make_node("stat", str(name)))
        self.lbl_placeholder.setVisible(len(self._tree) == 0)
        self.changed.emit()

    def _show_context_menu(self, pos: QPoint) -> None:
        if self._locked or not self._tree:
            return
        menu = QMenu(self)
        act_clear = QAction("Clear", self)
        act_clear.triggered.connect(self.clear_entries)
        menu.addAction(act_clear)
        menu.exec(self.mapToGlobal(pos))

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._locked:
            event.ignore()
            return
        md = event.mimeData()
        if md.hasFormat(JMP_COLUMN_MIME) or md.hasFormat(JMP_STAT_MIME) or md.hasFormat(JMP_NODE_MIME):
            self._hovered = True
            self.update()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        if self._locked:
            event.ignore()
            return
        md = event.mimeData()
        if md.hasFormat(JMP_NODE_MIME):
            raw = bytes(md.data(JMP_NODE_MIME)).decode("utf-8")
            self.nodeDropped.emit(self._axis, "node", "", raw)
            event.acceptProposedAction()
        elif md.hasFormat(JMP_COLUMN_MIME):
            name = bytes(md.data(JMP_COLUMN_MIME)).decode("utf-8")
            self.nodeDropped.emit(self._axis, "col", name, "")
            event.acceptProposedAction()
        elif md.hasFormat(JMP_STAT_MIME):
            name = bytes(md.data(JMP_STAT_MIME)).decode("utf-8")
            kind = "all" if name == "All" else "stat"
            self.nodeDropped.emit(self._axis, kind, name, "")
            event.acceptProposedAction()
        else:
            event.ignore()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._hovered:
            p = QPainter(self)
            p.setPen(QPen(QColor("#2b7cf6"), 2.0))
            p.drawRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0))
            p.end()


# ── Custom Border-Free Delegate + JMP Tabulate Table Widget ───────────────
class _JMPTabulateItemDelegate(QStyledItemDelegate):
    """Paints cell background & text cleanly with zero Qt gridlines or focus rects."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        painter.save()
        bg = index.data(Qt.ItemDataRole.BackgroundRole)
        if bg is not None:
            painter.fillRect(option.rect, bg)
        text = index.data(Qt.ItemDataRole.DisplayRole)
        if text:
            font = index.data(Qt.ItemDataRole.FontRole) or option.font
            fg = index.data(Qt.ItemDataRole.ForegroundRole)
            fg_color = fg.color() if hasattr(fg, "color") else (fg if isinstance(fg, QColor) else QColor("#111111"))
            align = index.data(Qt.ItemDataRole.TextAlignmentRole)
            if align is None:
                align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            painter.setFont(font)
            painter.setPen(fg_color)
            txt_rect = option.rect.adjusted(6, 1, -6, -2)
            painter.drawText(txt_rect, int(align), str(text))
        painter.restore()


class _TabulateTableWidget(QTableWidget):
    """JMP Tabulate table with exact border topology, drag-in drop indicators, and drag-out-to-delete."""

    dropAccepted = Signal(str, str, str, str, str, str)  # axis, target_id, relation, src_kind, name, payload_json
    nodeDraggedOut = Signal(str, str)  # axis, node_id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._border_meta: dict[str, Any] = {}
        self._cell_meta: dict[tuple[int, int], dict[str, Any]] = {}
        self._is_dark = False
        self._locked = False
        self._drag_start_pos: QPoint | None = None
        self._drag_source_meta: dict[str, Any] | None = None
        self._drop_indicator: tuple[str, int, int, int, int] | None = None  # (edge, x1, y1, x2, y2)
        self._last_drop_target: tuple[str, str | None, str] | None = None

        self.setShowGrid(False)
        self.setAcceptDrops(True)
        self.setDragEnabled(False)  # handled manually for full control & zero text/plain MIME
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setItemDelegate(_JMPTabulateItemDelegate(self))
        self.horizontalHeader().setVisible(False)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setMinimumSectionSize(24)
        self.verticalHeader().setMinimumSectionSize(16)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.viewport().setAcceptDrops(True)
        self.viewport().setMouseTracking(True)

    def set_theme(self, is_dark: bool) -> None:
        self._is_dark = bool(is_dark)
        self.viewport().update()

    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        self.setAcceptDrops(not self._locked)
        self.viewport().setAcceptDrops(not self._locked)
        if self._locked:
            self._clear_drag_state()

    def set_render_meta(
        self,
        border_meta: dict[str, Any],
        cell_meta: dict[tuple[int, int], dict[str, Any]],
    ) -> None:
        self._border_meta = dict(border_meta)
        self._cell_meta = dict(cell_meta)
        self._clear_drag_state()
        self.unsetCursor()
        self.viewport().unsetCursor()
        self.viewport().update()

    def _clear_drag_state(self) -> None:
        self._drag_start_pos = None
        self._drag_source_meta = None
        self._drop_indicator = None
        self._last_drop_target = None

    def _lookup_cell_meta(self, row: int, col: int) -> dict[str, Any] | None:
        if (row, col) in self._cell_meta:
            return self._cell_meta[(row, col)]
        # Walk back for spanned cells
        for (mr, mc), info in self._cell_meta.items():
            rs = info.get("rspan", 1)
            cs = info.get("cspan", 1)
            if mr <= row < mr + rs and mc <= col < mc + cs:
                return info
        return None

    def _table_geometry_bounds(self) -> tuple[list[int], list[int], int, int]:
        rows = self.rowCount()
        cols = self.columnCount()
        xs = [0]
        for c in range(cols):
            xs.append(xs[-1] + self.columnWidth(c))
        ys = [0]
        for r in range(rows):
            ys.append(ys[-1] + self.rowHeight(r))
        return xs, ys, rows, cols

    def _compute_drop_target(self, pos: QPoint) -> tuple[str, str | None, str, tuple[str, int, int, int, int]] | None:
        rows = self.rowCount()
        cols = self.columnCount()
        if rows == 0 or cols == 0:
            return None
        n_hdr = int(self._border_meta.get("n_hdr_rows", 1))
        n_row_cols = int(self._border_meta.get("n_row_cols", 0))
        idx = self.indexAt(pos)
        r = idx.row()
        c = idx.column()
        if r < 0 or c < 0:
            # Outside exact cells -> check closest edge to append to col or row axis
            xs, ys, _, _ = self._table_geometry_bounds()
            tw = xs[-1]
            th = ys[-1]
            if pos.x() > tw and pos.y() <= max(ys[min(n_hdr, rows)], 40):
                line = ("right", tw, 0, tw, ys[min(n_hdr, rows)])
                return ("col", None, "append", line)
            if pos.y() > th and pos.x() <= max(xs[min(n_row_cols, cols)], 90):
                line = ("bottom", 0, th, xs[max(1, n_row_cols)], th)
                return ("row", None, "append", line)
            if pos.y() <= ys[min(n_hdr, rows)]:
                line = ("right", tw, 0, tw, ys[min(n_hdr, rows)])
                return ("col", None, "append", line)
            line = ("bottom", 0, th, tw, th)
            return ("row", None, "append", line)

        cell_rect = self.visualRect(idx)
        rel_x = (pos.x() - cell_rect.left()) / max(1, cell_rect.width())
        rel_y = (pos.y() - cell_rect.top()) / max(1, cell_rect.height())
        info = self._lookup_cell_meta(r, c)
        node_id = info.get("node_id") if info else None

        # Column header area
        if r < n_hdr and c >= n_row_cols:
            if node_id is None:
                return ("col", None, "append", ("right", cell_rect.right(), cell_rect.top(), cell_rect.right(), cell_rect.bottom()))
            if rel_x < 0.22:
                return ("col", node_id, "before", ("left", cell_rect.left(), cell_rect.top(), cell_rect.left(), cell_rect.bottom()))
            if rel_x > 0.78:
                return ("col", node_id, "after", ("right", cell_rect.right(), cell_rect.top(), cell_rect.right(), cell_rect.bottom()))
            if info and info.get("kind") == "col" and rel_y >= 0.45:
                return ("col", node_id, "child", ("bottom", cell_rect.left(), cell_rect.bottom(), cell_rect.right(), cell_rect.bottom()))
            if info and info.get("kind") == "col" and rel_y < 0.45:
                return ("col", node_id, "wrap", ("top", cell_rect.left(), cell_rect.top(), cell_rect.right(), cell_rect.top()))
            return ("col", node_id, "after", ("right", cell_rect.right(), cell_rect.top(), cell_rect.right(), cell_rect.bottom()))

        # Row header / row value area
        if c < n_row_cols:
            if r >= n_hdr - 1 and info and info.get("axis") == "row" and node_id:
                if rel_x < 0.22 and r == n_hdr - 1:
                    return ("row", node_id, "before", ("left", cell_rect.left(), cell_rect.top(), cell_rect.left(), cell_rect.bottom()))
                if rel_x > 0.78 and r == n_hdr - 1:
                    return ("row", node_id, "after", ("right", cell_rect.right(), cell_rect.top(), cell_rect.right(), cell_rect.bottom()))
                if info.get("kind") == "all":
                    return ("row", node_id, "after", ("bottom", cell_rect.left(), cell_rect.bottom(), cell_rect.right(), cell_rect.bottom()))
                if rel_y > 0.72:
                    return ("row", node_id, "after", ("bottom", cell_rect.left(), cell_rect.bottom(), cell_rect.right(), cell_rect.bottom()))
                return ("row", node_id, "child", ("right", cell_rect.right(), cell_rect.top(), cell_rect.right(), cell_rect.bottom()))
            return ("row", None, "append", ("bottom", cell_rect.left(), cell_rect.bottom(), cell_rect.right(), cell_rect.bottom()))

        # Data cell area -> append to col header on right or row bottom
        if rel_x > 0.65:
            return ("col", None, "append", ("right", cell_rect.right(), 0, cell_rect.right(), cell_rect.bottom()))
        return ("row", None, "append", ("bottom", 0, cell_rect.bottom(), cell_rect.right(), cell_rect.bottom()))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and not self._locked:
            pos = event.position().toPoint()
            idx = self.indexAt(pos)
            if idx.isValid():
                info = self._lookup_cell_meta(idx.row(), idx.column())
                if info and info.get("draggable") and info.get("node_id"):
                    self._drag_start_pos = pos
                    self._drag_source_meta = dict(info)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._drag_start_pos is None
            or self._drag_source_meta is None
            or self._locked
            or not (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            super().mouseMoveEvent(event)
            return
        dist = (event.position().toPoint() - self._drag_start_pos).manhattanLength()
        if dist < QApplication.startDragDistance():
            return
        src = dict(self._drag_source_meta)
        self._drag_start_pos = None
        self._drag_source_meta = None

        axis = str(src["axis"])
        node_id = str(src["node_id"])
        kind = str(src["kind"])
        name = str(src["name"])
        payload = json.dumps({"axis": axis, "node_id": node_id, "kind": kind, "name": name})

        mime = QMimeData()
        mime.setData(JMP_NODE_MIME, payload.encode("utf-8"))
        if kind in ("col", "val"):
            mime.setData(JMP_COLUMN_MIME, name.encode("utf-8"))
        else:
            mime.setData(JMP_STAT_MIME, name.encode("utf-8"))
        # Intentionally NO mime.setText()

        drag = QDrag(self)
        drag.setMimeData(mime)
        pm, hotspot = _make_drag_pill_pixmap(name, self._is_dark)
        drag.setPixmap(pm)
        drag.setHotSpot(hotspot)
        drag.exec(Qt.DropAction.MoveAction | Qt.DropAction.CopyAction)
        self._drop_indicator = None
        self.viewport().update()

        cursor_local = self.viewport().mapFromGlobal(QCursor.pos())
        if not self.viewport().rect().contains(cursor_local):
            self.nodeDraggedOut.emit(axis, node_id)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_start_pos = None
        self._drag_source_meta = None
        super().mouseReleaseEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._locked:
            event.ignore()
            return
        md = event.mimeData()
        if md.hasFormat(JMP_COLUMN_MIME) or md.hasFormat(JMP_STAT_MIME) or md.hasFormat(JMP_NODE_MIME):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._locked:
            event.ignore()
            return
        md = event.mimeData()
        if not (md.hasFormat(JMP_COLUMN_MIME) or md.hasFormat(JMP_STAT_MIME) or md.hasFormat(JMP_NODE_MIME)):
            event.ignore()
            return
        target = self._compute_drop_target(event.position().toPoint())
        if target is not None:
            axis, target_id, relation, indicator = target
            self._last_drop_target = (axis, target_id, relation)
            self._drop_indicator = indicator
            self.viewport().update()
            event.acceptProposedAction()
        else:
            self._drop_indicator = None
            self.viewport().update()
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._drop_indicator = None
        self._last_drop_target = None
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        if self._locked:
            self._clear_drag_state()
            self.viewport().update()
            event.ignore()
            return
        target = self._compute_drop_target(event.position().toPoint()) or (
            (*self._last_drop_target, ("", 0, 0, 0, 0)) if self._last_drop_target else None
        )
        self._drop_indicator = None
        self._last_drop_target = None
        self.viewport().update()
        if target is None:
            event.ignore()
            return
        axis, target_id, relation, _ind = target
        md = event.mimeData()
        if md.hasFormat(JMP_NODE_MIME):
            payload = bytes(md.data(JMP_NODE_MIME)).decode("utf-8")
            self.dropAccepted.emit(axis, target_id or "", relation, "node", "", payload)
            event.acceptProposedAction()
        elif md.hasFormat(JMP_COLUMN_MIME):
            name = bytes(md.data(JMP_COLUMN_MIME)).decode("utf-8")
            self.dropAccepted.emit(axis, target_id or "", relation, "col", name, "")
            event.acceptProposedAction()
        elif md.hasFormat(JMP_STAT_MIME):
            name = bytes(md.data(JMP_STAT_MIME)).decode("utf-8")
            kind = "all" if name == "All" else "stat"
            self.dropAccepted.emit(axis, target_id or "", relation, kind, name, "")
            event.acceptProposedAction()
        else:
            event.ignore()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        rows = self.rowCount()
        cols = self.columnCount()
        if rows == 0 or cols == 0:
            return

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        xs, ys, _, _ = self._table_geometry_bounds()
        ox = -self.horizontalScrollBar().value()
        oy = -self.verticalScrollBar().value()
        xs = [x + ox for x in xs]
        ys = [y + oy for y in ys]

        n_hdr = max(1, int(self._border_meta.get("n_hdr_rows", 1)))
        hdr_border_color = QColor("#64748b") if self._is_dark else QColor("#222220")
        body_border_color = QColor("#475569") if self._is_dark else QColor("#787876")
        hdr_pen = QPen(hdr_border_color, 1.0)
        body_pen = QPen(body_border_color, 1.0)

        # 1. Upper header rows (0 .. n_hdr-2): closed box including right border,
        #    respecting merged empty 2x2 corner and merged 2x1 above sibling top-level stats.
        upper_rows = max(0, n_hdr - 1)
        if upper_rows > 0:
            painter.setPen(hdr_pen)
            # Top outer border across full width
            painter.drawLine(xs[0], ys[0], xs[cols] - 1, ys[0])
            # Outer left & closed far-right border down to row n_hdr-2 bottom
            painter.drawLine(xs[0], ys[0], xs[0], ys[upper_rows])
            painter.drawLine(xs[cols] - 1, ys[0], xs[cols] - 1, ys[upper_rows])

            # Draw internal cell borders only on non-covered span edges
            covered: set[tuple[int, int]] = set()
            for r in range(upper_rows):
                for c in range(cols):
                    if (r, c) in covered:
                        continue
                    rs = max(1, self.rowSpan(r, c))
                    cs = max(1, self.columnSpan(r, c))
                    for dr in range(rs):
                        for dc in range(cs):
                            if dr != 0 or dc != 0:
                                covered.add((r + dr, c + dc))
                    r_end = min(r + rs, upper_rows)
                    c_end = min(c + cs, cols)
                    # Right border of span (except far-right already drawn)
                    if c_end < cols:
                        painter.drawLine(xs[c_end], ys[r], xs[c_end], ys[r_end])
                    # Bottom border between stacked header levels only inside upper_rows
                    if r_end < upper_rows:
                        painter.drawLine(xs[c], ys[r_end], xs[c_end], ys[r_end])

            # Full-width horizontal divider separating upper header rows from row n_hdr-1
            painter.drawLine(xs[0], ys[upper_rows], xs[cols] - 1, ys[upper_rows])
        else:
            # Single header row: draw top border (open far-right on row 0)
            painter.setPen(body_pen)
            painter.drawLine(xs[0], ys[0], xs[cols] - 1, ys[0])

        # 2. Row n_hdr-1 (label row) + data rows + All row:
        #    OPEN far-right border, NO horizontal rules between data rows or above All,
        #    ONE crisp bottom rule under the last row.
        painter.setPen(body_pen)
        lbl_r = n_hdr - 1
        # Left outer border from label row to bottom of last row
        painter.drawLine(xs[0], ys[lbl_r], xs[0], ys[rows] - 1)
        # Internal vertical dividers (cols 1 .. cols-1) — intentionally skipping far-right xs[cols]
        for c in range(1, cols):
            painter.drawLine(xs[c], ys[lbl_r], xs[c], ys[rows] - 1)
        # Bottom border of the label header row (n_hdr-1)
        painter.drawLine(xs[0], ys[lbl_r + 1], xs[cols] - 1, ys[lbl_r + 1])
        # Single crisp bottom rule under the last row
        painter.drawLine(xs[0], ys[rows] - 1, xs[cols] - 1, ys[rows] - 1)

        # 3. Live drag-drop indicator bar
        if self._drop_indicator is not None:
            _edge, x1, y1, x2, y2 = self._drop_indicator
            ind_pen = QPen(QColor("#2b7cf6"), 2.5)
            painter.setPen(ind_pen)
            painter.drawLine(x1, y1, x2, y2)

        painter.end()


# ── Configuration Dialogs ─────────────────────────────────────────────────
class DefaultStatisticsDialog(QDialog):
    """Dialog to configure default statistics for categorical/numeric drops and quantile %."""

    def __init__(
        self,
        cat_stats: list[str],
        num_stats: list[str],
        quantile_pct: float = 50.0,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        from i18n import tr as _tr
        lg = get_current_language()
        self.setWindowTitle(_tr("tab_default_stats", lg))
        self.resize(360, 340)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        lbl_cat = QLabel(_tr("tab_ds_cat_lbl", lg))
        lbl_cat.setStyleSheet("font-weight: 600; font-size: 11.5px;")
        lay.addWidget(lbl_cat)
        self.lst_cat = QListWidget()
        for st in ("N", "% of Total", "Column %", "Row %", "N Categories", "N Missing"):
            it = QListWidgetItem(st)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if st in cat_stats else Qt.CheckState.Unchecked)
            self.lst_cat.addItem(it)
        self.lst_cat.setMaximumHeight(110)
        lay.addWidget(self.lst_cat)

        lbl_num = QLabel(_tr("tab_ds_num_lbl", lg))
        lbl_num.setStyleSheet("font-weight: 600; font-size: 11.5px;")
        lay.addWidget(lbl_num)
        self.lst_num = QListWidget()
        for st in ("Mean", "Std Dev", "N", "Min", "Max", "Median", "Sum", "Interquartile Range"):
            it = QListWidgetItem(st)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if st in num_stats else Qt.CheckState.Unchecked)
            self.lst_num.addItem(it)
        self.lst_num.setMaximumHeight(120)
        lay.addWidget(self.lst_num)

        q_row = QHBoxLayout()
        q_row.addWidget(QLabel(_tr("tab_ds_quantile", lg)))
        self.spn_quantile = QDoubleSpinBox()
        self.spn_quantile.setRange(0.0, 100.0)
        self.spn_quantile.setDecimals(1)
        self.spn_quantile.setValue(float(quantile_pct))
        q_row.addWidget(self.spn_quantile)
        q_row.addStretch(1)
        lay.addLayout(q_row)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        if (b := btns.button(QDialogButtonBox.StandardButton.Ok)) is not None:
            b.setText(_tr("btn_ok", lg))
        if (b := btns.button(QDialogButtonBox.StandardButton.Cancel)) is not None:
            b.setText(_tr("btn_cancel", lg))
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def selected_cat_stats(self) -> list[str]:
        return [
            self.lst_cat.item(i).text()
            for i in range(self.lst_cat.count())
            if self.lst_cat.item(i).checkState() == Qt.CheckState.Checked
        ] or ["N"]

    def selected_num_stats(self) -> list[str]:
        return [
            self.lst_num.item(i).text()
            for i in range(self.lst_num.count())
            if self.lst_num.item(i).checkState() == Qt.CheckState.Checked
        ] or ["Mean"]

    def quantile_pct(self) -> float:
        return float(self.spn_quantile.value())


class ChangeFormatDialog(QDialog):
    """Dialog to customize decimal precision for counts, percentages, and numeric statistics."""

    def __init__(self, fmt_cfg: dict[str, Any], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from i18n import tr as _tr
        lg = get_current_language()
        self.setWindowTitle(_tr("tab_change_fmt", lg))
        self.resize(320, 200)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.spn_count_dec = QSpinBox()
        self.spn_count_dec.setRange(0, 6)
        self.spn_count_dec.setValue(int(fmt_cfg.get("count_decimals", 0)))
        form.addRow(_tr("tab_cf_count_dec", lg), self.spn_count_dec)

        self.spn_pct_dec = QSpinBox()
        self.spn_pct_dec.setRange(0, 6)
        self.spn_pct_dec.setValue(int(fmt_cfg.get("pct_decimals", 2)))
        form.addRow(_tr("tab_cf_pct_dec", lg), self.spn_pct_dec)

        self.spn_num_dec = QSpinBox()
        self.spn_num_dec.setRange(-1, 6)
        self.spn_num_dec.setSpecialValueText(_tr("tab_cf_auto", lg))
        self.spn_num_dec.setValue(int(fmt_cfg.get("num_decimals", -1)))
        form.addRow(_tr("tab_cf_num_dec", lg), self.spn_num_dec)

        self.cmb_stat_override = QComboBox()
        self.cmb_stat_override.addItem("(None)")
        for st in TABULATE_STATISTICS:
            self.cmb_stat_override.addItem(st)
        form.addRow(_tr("tab_cf_override_stat", lg), self.cmb_stat_override)

        self.spn_override_dec = QSpinBox()
        self.spn_override_dec.setRange(0, 6)
        self.spn_override_dec.setValue(2)
        form.addRow(_tr("tab_cf_override_dec", lg), self.spn_override_dec)

        lay.addLayout(form)
        self._overrides: dict[str, int] = dict(fmt_cfg.get("overrides", {}))

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        if (b := btns.button(QDialogButtonBox.StandardButton.Ok)) is not None:
            b.setText(_tr("btn_ok", lg))
        if (b := btns.button(QDialogButtonBox.StandardButton.Cancel)) is not None:
            b.setText(_tr("btn_cancel", lg))
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def format_config(self) -> dict[str, Any]:
        overrides = dict(self._overrides)
        st = self.cmb_stat_override.currentText()
        if st and st != "(None)":
            overrides[st] = int(self.spn_override_dec.value())
        return {
            "count_decimals": int(self.spn_count_dec.value()),
            "pct_decimals": int(self.spn_pct_dec.value()),
            "num_decimals": int(self.spn_num_dec.value()),
            "overrides": overrides,
        }


# ── Main JMP Tabulate Window ──────────────────────────────────────────────
class JMPTabulateWindow(QMainWindow):
    """JMP-style interactive Tabulate pivot window with dual-state parity and tree drag-drop."""

    def __init__(
        self,
        model: JMPDataTableModel,
        lang: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._explicit_lang = lang is not None
        self._lang = str(lang) if lang is not None else DEFAULT_LANGUAGE
        self._suppress_close_prompt = False
        self._current_df = pd.DataFrame()
        self._last_pivot_meta: dict[str, Any] | None = None
        self._is_done = False

        # Tree-based pivot state (source of truth)
        self._row_tree: list[dict[str, Any]] = []
        self._col_tree: list[dict[str, Any]] = []

        # History & Recall memory
        self._history: list[dict[str, Any]] = []
        self._last_non_empty_spec: dict[str, Any] | None = None

        # Statistics & format settings
        self._default_cat_stats: list[str] = ["N"]
        self._default_num_stats: list[str] = ["Mean"]
        self._quantile_pct: float = 50.0
        self._format_cfg: dict[str, Any] = {
            "count_decimals": 0,
            "pct_decimals": 2,
            "num_decimals": -1,
            "overrides": {},
        }

        self.setWindowTitle(f"{model.name} - Tabulate")
        self.resize(830, 820)
        apply_app_theme()
        self._theme_slot = lambda t: self._on_theme_changed(t)
        self._lang_slot = lambda lg: self._apply_language(lg)
        get_theme_bus().themeChanged.connect(self._theme_slot)
        get_language_bus().languageChanged.connect(self._lang_slot)

        self._build_ui()
        self._on_theme_changed(get_current_theme())
        if self._explicit_lang:
            self._apply_language(self._lang)
        self._populate_columns()
        self._sync_ui_state()

        self._model.dataChanged.connect(self._populate_columns)
        self._model.dataChanged.connect(self._recompute_table)
        self._model.specsChanged.connect(self._recompute_table)
        self._model.rowStatesChanged.connect(self._recompute_table)

    # ── UI Construction ───────────────────────────────────────────────────
    def _build_ui(self) -> None:
        central = QWidget(self)
        central.setObjectName("tabCentral")
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. Exact 12-icon JMP Tabulate Top Toolbar Strip (NO 13th Reset View)
        self._toolbar_strip = QFrame()
        self._toolbar_strip.setObjectName("tabToolbarStrip")
        self._toolbar_strip.setFixedHeight(34)
        tb_lay = QHBoxLayout(self._toolbar_strip)
        tb_lay.setContentsMargins(10, 3, 10, 3)
        tb_lay.setSpacing(4)
        tb_lay.addStretch(1)

        self._toolbar_buttons: dict[str, QToolButton] = {}
        tb_tooltips = {
            "Arrow": "Arrow",
            "Help": "Help",
            "Selection": "Selection",
            "Scroller": "Scroller",
            "Grabber": "Grabber",
            "Brush": "Brush",
            "Lasso": "Lasso",
            "Magnifier": "Magnifier",
            "Crosshair": "Crosshair",
            "Ruler": "Ruler",
            "Home": "Home Window",
            "Data Table": "Show Data Table",
        }
        for tname in TABULATE_TOOLBAR_TOOLS:
            btn = QToolButton()
            btn.setObjectName("tabToolBtn")
            btn.setIcon(make_tabulate_toolbar_icon(tname, size=20))
            btn.setIconSize(QSize(20, 20))
            btn.setFixedSize(28, 26)
            btn.setAutoRaise(True)
            btn.setToolTip(tb_tooltips.get(tname, tname))
            if tname in ("Home", "Data Table"):
                btn.setCheckable(False)
                btn.clicked.connect(lambda _=False, n=tname: self._on_toolbar_action(n))
            else:
                btn.setCheckable(True)
                btn.setChecked(tname == "Arrow")
                btn.clicked.connect(lambda _=False, n=tname: self._on_toolbar_tool_selected(n))
            self._toolbar_buttons[tname] = btn
            tb_lay.addWidget(btn)
        outer.addWidget(self._toolbar_strip)

        # 2. Clean #ebece7 Tabulate Disclosure Bar
        bar_wrap = QWidget()
        bar_wrap.setObjectName("tabBarWrap")
        bw_lay = QHBoxLayout(bar_wrap)
        bw_lay.setContentsMargins(0, 6, 8, 2)
        bw_lay.setSpacing(2)

        lbl_disc = QLabel("▾")
        lbl_disc.setStyleSheet(
            "font-size: 13px; color: #666762; background: transparent; border: none; "
            "padding-left: 2px; padding-right: 1px; min-width: 11px;"
        )
        bw_lay.addWidget(lbl_disc)

        self._tabulate_bar = QFrame()
        self._tabulate_bar.setObjectName("tabDisclosureBar")
        self._tabulate_bar.setFixedHeight(23)
        bar_lay = QHBoxLayout(self._tabulate_bar)
        bar_lay.setContentsMargins(4, 0, 8, 0)
        bar_lay.setSpacing(4)

        self.btn_tabulate_menu = QToolButton()
        self.btn_tabulate_menu.setObjectName("tabRedTriBtn")
        self.btn_tabulate_menu.setIcon(make_red_triangle_badge_icon(14))
        self.btn_tabulate_menu.setIconSize(QSize(14, 14))
        self.btn_tabulate_menu.setFixedSize(16, 16)
        self.btn_tabulate_menu.setAutoRaise(True)
        self.btn_tabulate_menu.setToolTip("Tabulate options (Export, Copy Image, Format)")
        self.btn_tabulate_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self._build_tabulate_menu()
        bar_lay.addWidget(self.btn_tabulate_menu)

        self._lbl_tab_title = QLabel("Tabulate")
        self._lbl_tab_title.setObjectName("tabDisclosureTitle")
        bar_lay.addWidget(self._lbl_tab_title)
        bar_lay.addStretch(1)

        # Compact Show Controls button revealed on the Tabulate bar when Done collapses the left panel
        self.btn_show_controls = QPushButton("Show Controls")
        self.btn_show_controls.setObjectName("tabShowControlsBtn")
        self.btn_show_controls.setFixedHeight(18)
        self.btn_show_controls.setVisible(False)
        self.btn_show_controls.clicked.connect(self._on_show_controls)
        bar_lay.addWidget(self.btn_show_controls)

        bw_lay.addWidget(self._tabulate_bar, 1)
        outer.addWidget(bar_wrap)

        # 3. Main Body Splitter (freely resizable left panel | right canvas)
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setObjectName("tabSplitter")
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.setOpaqueResize(True)
        outer.addWidget(self.main_splitter, 1)

        # ── Left Sidebar (header controls above rounded #eff0eb card) ───
        self.sidebar = QWidget()
        self.sidebar.setObjectName("tabSidebar")
        self.sidebar.setMinimumWidth(250)
        side_lay = QVBoxLayout(self.sidebar)
        side_lay.setContentsMargins(8, 2, 2, 8)
        side_lay.setSpacing(4)

        # Empty-state combobox (hidden when populated)
        self.cmb_mode = QComboBox()
        self.cmb_mode.setObjectName("tabModeCombo")
        self.cmb_mode.addItems(["Interactive table"])
        self.cmb_mode.setFixedWidth(160)
        self.cmb_mode.setFixedHeight(21)
        side_lay.addWidget(self.cmb_mode, 0, Qt.AlignmentFlag.AlignLeft)

        # Instruction text (2 lines in empty state, 3 lines in populated state)
        self._lbl_instr = QLabel(
            "To use the interactive table, drag and drop columns\nor statistics into a drop zone."
        )
        self._lbl_instr.setObjectName("tabInstrLabel")
        self._lbl_instr.setWordWrap(True)
        side_lay.addWidget(self._lbl_instr)

        # Rounded #eff0eb Control Card
        self._left_card = QFrame()
        self._left_card.setObjectName("tabLeftCard")
        card_lay = QVBoxLayout(self._left_card)
        card_lay.setContentsMargins(12, 16, 10, 14)
        card_lay.setSpacing(6)

        # Action pill buttons: Recall/Undo | Start Over | Done
        btn_row1 = QHBoxLayout()
        btn_row1.setContentsMargins(0, 0, 0, 2)
        btn_row1.setSpacing(8)

        self.btn_recall = QPushButton("Recall")
        self.btn_recall.setProperty("class", "tabPillBtn")
        self.btn_recall.setFixedHeight(22)
        self.btn_recall.setMinimumWidth(54)
        self.btn_recall.clicked.connect(self._on_recall_or_undo)
        self.btn_undo = self.btn_recall  # alias when populated

        self.btn_start_over = QPushButton("Start Over")
        self.btn_start_over.setProperty("class", "tabPillBtn")
        self.btn_start_over.setFixedHeight(22)
        self.btn_start_over.setMinimumWidth(76)
        self.btn_start_over.clicked.connect(self._on_start_over)

        self.btn_done = QPushButton("Done")
        self.btn_done.setProperty("class", "tabPillBtn")
        self.btn_done.setFixedHeight(22)
        self.btn_done.setMinimumWidth(48)
        self.btn_done.clicked.connect(self._on_done)

        btn_row1.addWidget(self.btn_recall)
        btn_row1.addWidget(self.btn_start_over)
        btn_row1.addWidget(self.btn_done)
        btn_row1.addStretch(1)
        card_lay.addLayout(btn_row1)

        # Dual Lists Row: [Columns block] | [Statistics list flush with "<N> Columns" header]
        lists_row = QHBoxLayout()
        lists_row.setContentsMargins(0, 0, 0, 0)
        lists_row.setSpacing(8)

        cols_col = QVBoxLayout()
        cols_col.setContentsMargins(0, 0, 0, 0)
        cols_col.setSpacing(3)

        col_hdr_row = QHBoxLayout()
        col_hdr_row.setContentsMargins(0, 0, 0, 0)
        col_hdr_row.setSpacing(3)
        lbl_col_rt = QLabel()
        lbl_col_rt.setPixmap(make_red_triangle_badge_icon(12).pixmap(12, 12))
        lbl_col_rt.setStyleSheet("background: transparent; border: none;")
        self.lbl_columns_hdr = QLabel(f"{len(self._model.df.columns)} Columns")
        self.lbl_columns_hdr.setObjectName("tabColsHeader")
        col_hdr_row.addWidget(lbl_col_rt)
        col_hdr_row.addWidget(self.lbl_columns_hdr)
        col_hdr_row.addStretch(1)
        cols_col.addLayout(col_hdr_row)

        self.ed_search = QLineEdit()
        self.ed_search.setObjectName("tabSearchBox")
        self.ed_search.setPlaceholderText("Enter column name")
        self.ed_search.setFixedHeight(20)
        self.ed_search.addAction(make_search_icon(12), QLineEdit.ActionPosition.LeadingPosition)
        self.ed_search.textChanged.connect(self._populate_columns)
        cols_col.addWidget(self.ed_search)

        self.col_list = _DraggableColumnList()
        self.col_list.setObjectName("tabColList")
        self.col_list.setIconSize(QSize(12, 12))
        self.col_list.setFixedHeight(379)
        self.col_list.itemDoubleClicked.connect(self._on_col_double_clicked)
        cols_col.addWidget(self.col_list)
        lists_row.addLayout(cols_col, 3)

        # Right: Statistics list — NO "Statistics" header, top-aligned flush with "<N> Columns",
        # sized to match JMP's exact 379px list height (same as col_list) so all 22 items
        # (N..All) fit without scrolling while longer stat names elide cleanly.
        self.stat_list = _DraggableStatList()
        self.stat_list.setObjectName("tabStatList")
        self.stat_list.setFixedWidth(92)
        self.stat_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.stat_list.setFixedHeight(379)
        for stat in TABULATE_STATISTICS:
            it = QListWidgetItem(stat)
            it.setData(Qt.ItemDataRole.UserRole, stat)
            it.setToolTip(stat)
            self.stat_list.addItem(it)
        # Pre-select "All" to match reference screenshot, keeping "N" visible at top
        self.stat_list.setCurrentRow(len(TABULATE_STATISTICS) - 1)
        self.stat_list.scrollToTop()
        self.stat_list.itemDoubleClicked.connect(self._on_stat_double_clicked)
        lists_row.addWidget(self.stat_list, 0, Qt.AlignmentFlag.AlignTop)

        card_lay.addLayout(lists_row, 0)

        # Role Drop Fields: Freq, Weight, Page Column (NO placeholder text, crisp 0px radius)
        roles_grid = QGridLayout()
        roles_grid.setContentsMargins(0, 4, 0, 2)
        roles_grid.setHorizontalSpacing(6)
        roles_grid.setVerticalSpacing(5)

        self.freq_drop = _SingleColumnDropField("Freq")
        self.weight_drop = _SingleColumnDropField("Weight")
        self.page_drop = _SingleColumnDropField("Page Column")
        for num_field in (self.freq_drop, self.weight_drop):
            num_field.set_validator(self._is_numeric_role_column, self._on_role_rejected)
        for f_w in (self.freq_drop, self.weight_drop, self.page_drop):
            f_w.setFixedHeight(19)
            f_w.setFixedWidth(100)
        self.freq_drop.changed.connect(self._on_role_changed)
        self.weight_drop.changed.connect(self._on_role_changed)
        self.page_drop.changed.connect(self._on_page_col_changed)

        self._role_labels: dict[str, QLabel] = {}
        for row_idx, (label_text, widget) in enumerate([
            ("Freq", self.freq_drop),
            ("Weight", self.weight_drop),
            ("Page Column", self.page_drop),
        ]):
            lbl = QLabel(label_text)
            lbl.setObjectName("tabRoleLabel")
            self._role_labels[label_text] = lbl
            roles_grid.addWidget(lbl, row_idx, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            roles_grid.addWidget(widget, row_idx, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        roles_grid.setColumnStretch(2, 1)
        card_lay.addLayout(roles_grid)

        # 3 Checkboxes — ALL unchecked by default
        chk_wrap = QVBoxLayout()
        chk_wrap.setContentsMargins(0, 2, 0, 2)
        chk_wrap.setSpacing(3)
        self.chk_include_missing = QCheckBox("Include missing for grouping columns")
        self.chk_include_missing.setChecked(False)
        self.chk_order_by_count = QCheckBox("Order by count of grouping columns")
        self.chk_order_by_count.setChecked(False)
        self.chk_add_agg_stats = QCheckBox("Add Aggregate Statistics")
        self.chk_add_agg_stats.setChecked(False)

        for chk in (self.chk_include_missing, self.chk_order_by_count, self.chk_add_agg_stats):
            chk.setObjectName("tabCheckBox")
            chk.toggled.connect(self._on_checkbox_toggled)
            chk_wrap.addWidget(chk)
        card_lay.addLayout(chk_wrap)

        # Bottom Buttons: Default Statistics | Change Format
        self.btn_default_stats = QPushButton("Default Statistics")
        self.btn_default_stats.setProperty("class", "tabPillBtn")
        self.btn_default_stats.setFixedHeight(22)
        self.btn_default_stats.clicked.connect(self._open_default_stats_dialog)
        card_lay.addWidget(self.btn_default_stats, 0, Qt.AlignmentFlag.AlignLeft)

        card_lay.addSpacing(2)

        self.btn_change_format = QPushButton("Change Format")
        self.btn_change_format.setProperty("class", "tabPillBtn")
        self.btn_change_format.setFixedHeight(22)
        self.btn_change_format.clicked.connect(self._open_change_format_dialog)
        card_lay.addWidget(self.btn_change_format, 0, Qt.AlignmentFlag.AlignLeft)

        side_lay.addWidget(self._left_card, 0)
        side_lay.addStretch(1)
        self.main_splitter.addWidget(self.sidebar)

        # ── Right Area (Stacked Empty 2x2 Card vs Active Table + Live Drop Zones) ─
        right = QWidget()
        right.setObjectName("tabRightCanvas")
        r_lay = QVBoxLayout(right)
        r_lay.setContentsMargins(6, 6, 8, 10)
        r_lay.setSpacing(6)

        # Optional Page filter bar (visible only when a Page Column is set)
        self._page_bar = QWidget()
        pb_lay = QHBoxLayout(self._page_bar)
        pb_lay.setContentsMargins(0, 0, 0, 0)
        pb_lay.setSpacing(6)
        self._lbl_page_name = QLabel("Page:")
        self._lbl_page_name.setStyleSheet("font-weight: 600; font-size: 11px;")
        self._cmb_page_value = QComboBox()
        self._cmb_page_value.currentIndexChanged.connect(self._recompute_table)
        pb_lay.addWidget(self._lbl_page_name)
        pb_lay.addWidget(self._cmb_page_value)
        pb_lay.addStretch(1)
        self._page_bar.setVisible(False)
        r_lay.addWidget(self._page_bar)

        self._right_stack = QStackedWidget()
        r_lay.addWidget(self._right_stack, 1)

        # Page 0: Empty-state rounded #eff0eb card with crisp 1px dark-bordered 2x2 grid
        empty_page = QWidget()
        ep_lay = QVBoxLayout(empty_page)
        ep_lay.setContentsMargins(0, 0, 0, 0)
        ep_lay.setSpacing(0)

        self._empty_card = QFrame()
        self._empty_card.setObjectName("tabEmptyCard")
        self._empty_card.setFixedSize(356, 356)
        ec_outer = QVBoxLayout(self._empty_card)
        ec_outer.setContentsMargins(18, 22, 18, 16)
        ec_outer.setSpacing(0)

        self._empty_grid_frame = QFrame()
        self._empty_grid_frame.setObjectName("tabEmptyGridFrame")
        eg = QGridLayout(self._empty_grid_frame)
        eg.setContentsMargins(0, 0, 0, 0)
        eg.setSpacing(0)

        self._empty_corner = QFrame()
        self._empty_corner.setObjectName("tabEmptyCorner")
        self._empty_corner.setFixedSize(110, 108)
        eg.addWidget(self._empty_corner, 0, 0)

        self.col_drop_zone = _TabulateDropZone("Drop zone for columns", axis="col", orientation="horizontal")
        self.col_drop_zone.setObjectName("tabEmptyColZone")
        self.col_drop_zone.setMinimumHeight(108)
        self.col_drop_zone.changed.connect(self._on_adapter_zone_changed)
        self.col_drop_zone.nodeDropped.connect(self._on_zone_drop)
        eg.addWidget(self.col_drop_zone, 0, 1)

        self.row_drop_zone = _TabulateDropZone("Drop zone for rows", axis="row", orientation="vertical")
        self.row_drop_zone.setObjectName("tabEmptyRowZone")
        self.row_drop_zone.setFixedWidth(110)
        self.row_drop_zone.changed.connect(self._on_adapter_zone_changed)
        self.row_drop_zone.nodeDropped.connect(self._on_zone_drop)
        eg.addWidget(self.row_drop_zone, 1, 0)

        self._empty_cells = QFrame()
        self._empty_cells.setObjectName("tabEmptyCells")
        ec_lay = QVBoxLayout(self._empty_cells)
        ec_lay.setContentsMargins(6, 5, 6, 5)
        self._lbl_res_empty = QLabel("Resulting Cells")
        self._lbl_res_empty.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self._lbl_res_empty.setStyleSheet("border: none; background: transparent;")
        ec_lay.addWidget(self._lbl_res_empty)
        eg.addWidget(self._empty_cells, 1, 1)

        eg.setColumnStretch(1, 1)
        eg.setRowStretch(1, 1)
        ec_outer.addWidget(self._empty_grid_frame, 1)
        ep_lay.addWidget(self._empty_card, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        ep_lay.addStretch(1)
        self._right_stack.addWidget(empty_page)

        # Page 1: Active table floating directly on #f7f8f3 canvas + independent live drop zones
        active_page = QWidget()
        active_page.setObjectName("tabActivePage")
        ap_grid = QGridLayout(active_page)
        ap_grid.setContentsMargins(0, 0, 0, 0)
        ap_grid.setSpacing(4)

        self._live_col_drop_zone = _TabulateDropZone("Drop zone for columns", axis="col", orientation="horizontal")
        self._live_col_drop_zone.setObjectName("tabLiveColZone")
        self._live_col_drop_zone.setFixedHeight(44)
        self._live_col_drop_zone.nodeDropped.connect(self._on_zone_drop)
        self._live_col_drop_zone.setVisible(False)
        ap_grid.addWidget(self._live_col_drop_zone, 0, 1)

        self._live_row_drop_zone = _TabulateDropZone("Drop zone for rows", axis="row", orientation="vertical")
        self._live_row_drop_zone.setObjectName("tabLiveRowZone")
        self._live_row_drop_zone.setFixedWidth(100)
        self._live_row_drop_zone.nodeDropped.connect(self._on_zone_drop)
        self._live_row_drop_zone.setVisible(False)
        ap_grid.addWidget(self._live_row_drop_zone, 1, 0)

        self.result_table = _TabulateTableWidget()
        self.result_table.setObjectName("tabResultTable")
        self.result_table.dropAccepted.connect(self._on_table_drop)
        self.result_table.nodeDraggedOut.connect(self._on_node_dragged_out)
        ap_grid.addWidget(self.result_table, 1, 1)

        ap_grid.setColumnStretch(1, 1)
        ap_grid.setRowStretch(1, 1)
        self._right_stack.addWidget(active_page)

        # Backward-compatible attribute for existing callers checking _result_stack.currentIndex()
        self._result_stack = self._right_stack

        self.main_splitter.addWidget(right)
        self.main_splitter.setSizes([328, 502])
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)

    def _build_tabulate_menu(self) -> None:
        menu = QMenu(self.btn_tabulate_menu)
        act_export = QAction("Export Excel/CSV…", menu)
        act_export.triggered.connect(self._export_table)
        menu.addAction(act_export)

        act_copy = QAction("Copy Table as Image", menu)
        act_copy.triggered.connect(self._copy_table_image)
        menu.addAction(act_copy)

        menu.addSeparator()

        act_def_stats = QAction("Default Statistics…", menu)
        act_def_stats.triggered.connect(self._open_default_stats_dialog)
        menu.addAction(act_def_stats)

        act_fmt = QAction("Change Format…", menu)
        act_fmt.triggered.connect(self._open_change_format_dialog)
        menu.addAction(act_fmt)

        menu.addSeparator()

        self._act_menu_start_over = QAction("Start Over", menu)
        self._act_menu_start_over.triggered.connect(self._on_start_over)
        menu.addAction(self._act_menu_start_over)

        self._act_menu_toggle_ctrl = QAction("Hide Controls", menu)
        self._act_menu_toggle_ctrl.triggered.connect(self._toggle_controls)
        menu.addAction(self._act_menu_toggle_ctrl)

        self.btn_tabulate_menu.setMenu(menu)

    # ── Theme Sync ────────────────────────────────────────────────────────
    def _on_theme_changed(self, theme: str) -> None:
        is_dark = str(theme).lower() == "dark"
        self.result_table.set_theme(is_dark)

        chevron_url = ensure_combobox_chevron_path()
        check_url = ensure_checkbox_check_path()

        if is_dark:
            self.setStyleSheet(
                """
                QMainWindow, QWidget#tabCentral, QWidget#tabBarWrap, QWidget#tabSidebar,
                QWidget#tabRightCanvas, QWidget#tabActivePage {
                    background-color: #0f172a; color: #f1f5f9;
                }
                QFrame#tabToolbarStrip {
                    background-color: #1e293b; border-bottom: 1px solid #334155;
                }
                QToolButton#tabToolBtn {
                    background: transparent; border: 1px solid transparent; border-radius: 5px;
                }
                QToolButton#tabToolBtn:checked {
                    background-color: #334155; border: 1px solid #60a5fa;
                }
                QToolButton#tabToolBtn:hover {
                    background-color: #334155;
                }
                QFrame#tabDisclosureBar {
                    background-color: #1e293b; border: 1px solid #334155;
                }
                QLabel#tabDisclosureTitle {
                    font-weight: 700; font-size: 16px; color: #f8fafc; background: transparent; border: none;
                }
                QFrame#tabLeftCard, QFrame#tabEmptyCard {
                    background-color: #1e293b; border: 1px solid #334155; border-radius: 8px;
                }
                QLabel#tabInstrLabel, QLabel#tabColsHeader, QLabel#tabRoleLabel {
                    color: #e2e8f0; font-size: 11.5px; background: transparent; border: none;
                }
                QPushButton.tabPillBtn, QPushButton#tabShowControlsBtn {
                    background-color: #334155; border: 1px solid #475569; border-radius: 5px;
                    color: #f8fafc; font-size: 11.5px; font-weight: 400; padding: 1px 10px;
                }
                QPushButton.tabPillBtn:disabled {
                    background-color: #1e293b; color: #64748b; border: 1px solid #334155;
                }
                QPushButton.tabPillBtn:hover:enabled, QPushButton#tabShowControlsBtn:hover {
                    background-color: #475569;
                }
                QLineEdit#tabSearchBox {
                    background-color: #0f172a; border: 1px solid #475569; border-radius: 4px;
                    color: #f1f5f9; font-size: 11.5px; padding: 0px 4px;
                }
                QListWidget#tabColList, QListWidget#tabStatList {
                    background-color: #0f172a; border: 1px solid #475569; border-radius: 0px;
                    color: #f1f5f9; font-size: 11.5px; outline: 0;
                }
                QListWidget#tabColList::item, QListWidget#tabStatList::item {
                    padding: 1px 3px;
                }
                QListWidget#tabColList::item:selected, QListWidget#tabStatList::item:selected {
                    background-color: #1d4ed8; color: #ffffff;
                }
                _SingleColumnDropField {
                    background-color: #0f172a; border: 1px solid #475569; border-radius: 0px;
                    color: #f1f5f9; font-size: 11px; padding: 0px 4px;
                }
                QFrame#tabEmptyGridFrame { background: transparent; border: none; }
                QFrame#tabEmptyCorner {
                    background: #1e293b; border-top: 1px solid #64748b; border-left: 1px solid #64748b;
                    border-right: 1px solid #64748b; border-bottom: 1px solid #64748b;
                }
                _TabulateDropZone#tabEmptyColZone {
                    background: #1e293b; border-top: 1px solid #64748b; border-right: 1px solid #64748b;
                    border-bottom: 1px solid #64748b; border-left: none; color: #cbd5e1;
                }
                _TabulateDropZone#tabEmptyRowZone {
                    background: #1e293b; border-left: 1px solid #64748b; border-right: 1px solid #64748b;
                    border-bottom: 1px solid #64748b; border-top: none; color: #cbd5e1;
                }
                QFrame#tabEmptyCells {
                    background: #1e293b; border-right: 1px solid #64748b; border-bottom: 1px solid #64748b;
                    border-top: none; border-left: none; color: #cbd5e1;
                }
                _TabulateDropZone#tabLiveColZone, _TabulateDropZone#tabLiveRowZone {
                    background: #1e293b; border: 1px dashed #64748b; color: #cbd5e1; font-size: 11px;
                }
                QTableWidget#tabResultTable {
                    background-color: #0f172a; color: #f1f5f9; border: none;
                }
                QComboBox#tabModeCombo {
                    background-color: #1e293b; border: 1px solid #475569; border-radius: 5px;
                    padding: 0px 22px 0px 8px; font-size: 11.5px; color: #f1f5f9;
                }
                QComboBox#tabModeCombo::drop-down {
                    subcontrol-origin: border; subcontrol-position: top right; width: 17px;
                    background-color: #2b7cf6; border-top-right-radius: 4px; border-bottom-right-radius: 4px;
                    border: none;
                }
                QComboBox#tabModeCombo::down-arrow {
                    image: url("__CHEVRON__"); width: 10px; height: 10px;
                }
                QCheckBox#tabCheckBox {
                    color: #e2e8f0; font-size: 11.5px; spacing: 5px;
                }
                QCheckBox#tabCheckBox::indicator {
                    width: 13px; height: 13px; border: 1px solid #64748b; border-radius: 3px; background: #0f172a;
                }
                QCheckBox#tabCheckBox::indicator:checked {
                    background-color: #2b7cf6; border: 1px solid #1d4ed8; image: url("__CHECK__");
                }
                QSplitter#tabSplitter::handle:horizontal {
                    background: transparent;
                }
                QSplitter#tabSplitter::handle:horizontal:hover {
                    background: rgba(59, 130, 246, 0.35);
                }
                """.replace("__CHEVRON__", chevron_url).replace("__CHECK__", check_url)
            )
        else:
            self.setStyleSheet(
                """
                QMainWindow, QWidget#tabCentral, QWidget#tabBarWrap, QWidget#tabSidebar,
                QWidget#tabRightCanvas, QWidget#tabActivePage {
                    background-color: #f7f8f3; color: #111111;
                }
                QFrame#tabToolbarStrip {
                    background-color: #fdfeff; border-bottom: 1px solid #dadbd6;
                }
                QToolButton#tabToolBtn {
                    background: transparent; border: 1px solid transparent; border-radius: 5px;
                }
                QToolButton#tabToolBtn:checked {
                    background-color: #eceee9; border: 1px solid #dcdcda;
                }
                QToolButton#tabToolBtn:hover {
                    background-color: #eceee9;
                }
                QFrame#tabDisclosureBar {
                    background-color: #ebece7; border: 1px solid #d0d1cc;
                }
                QToolButton#tabRedTriBtn {
                    background: transparent; border: none; padding: 0px;
                }
                QToolButton#tabRedTriBtn::menu-indicator {
                    image: none; width: 0px;
                }
                QLabel#tabDisclosureTitle {
                    font-weight: 700; font-size: 16px; color: #111111; background: transparent; border: none;
                }
                QFrame#tabLeftCard, QFrame#tabEmptyCard {
                    background-color: #eff0eb; border: 1px solid #e4e5e0; border-radius: 8px;
                }
                QLabel#tabInstrLabel {
                    color: #111111; font-size: 11.5px; line-height: 1.25; background: transparent; border: none;
                }
                QLabel#tabColsHeader {
                    color: #111111; font-weight: 400; font-size: 11.5px; background: transparent; border: none;
                }
                QLabel#tabRoleLabel {
                    color: #111111; font-size: 11.5px; background: transparent; border: none;
                }
                QPushButton.tabPillBtn, QPushButton#tabShowControlsBtn {
                    background-color: #ffffff; border: 1px solid #cecfc9; border-radius: 5px;
                    color: #111111; font-size: 11.5px; font-weight: 400; padding: 1px 10px;
                }
                QPushButton.tabPillBtn:hover:enabled, QPushButton#tabShowControlsBtn:hover {
                    background-color: #f3f4ef;
                }
                QPushButton.tabPillBtn:pressed:enabled {
                    background-color: #e4e5e0;
                }
                QPushButton.tabPillBtn:disabled {
                    background-color: #f5f6f1; color: #a8a9a4; border: 1px solid #dcdcd7;
                }
                QPushButton#tabShowControlsBtn {
                    font-size: 10.5px; padding: 0px 8px;
                }
                QLineEdit#tabSearchBox {
                    background-color: #ffffff; border: 1px solid #c9cac4; border-radius: 4px;
                    color: #111111; font-size: 11.5px; padding: 0px 4px;
                }
                QLineEdit#tabSearchBox:focus {
                    border: 1.5px solid #4c91f0;
                }
                QListWidget#tabColList, QListWidget#tabStatList {
                    background-color: #ffffff; border: 1px solid #a8a9a4; border-radius: 0px;
                    color: #111111; font-size: 11px; outline: 0;
                }
                QListWidget#tabColList::item {
                    height: 16px; padding: 0px 3px;
                }
                QListWidget#tabStatList::item {
                    height: 17px; padding: 0px 2px;
                }
                QListWidget#tabColList::item:selected, QListWidget#tabStatList::item:selected {
                    background-color: #bcd5fd; color: #111111;
                }
                _SingleColumnDropField {
                    background-color: #ffffff; border: 1px solid #9e9f9a; border-radius: 0px;
                    color: #111111; font-size: 11px; padding: 0px 3px;
                }
                QFrame#tabEmptyGridFrame { background: transparent; border: none; }
                QFrame#tabEmptyCorner {
                    background: #eff0eb;
                    border-top: 1px solid #2b2b29; border-left: 1px solid #2b2b29;
                    border-right: 1px solid #2b2b29; border-bottom: 1px solid #2b2b29;
                }
                _TabulateDropZone#tabEmptyColZone {
                    background: #eff0eb;
                    border-top: 1px solid #2b2b29; border-right: 1px solid #2b2b29;
                    border-bottom: 1px solid #2b2b29; border-left: none;
                    color: #111111; font-size: 11.5px;
                }
                _TabulateDropZone#tabEmptyRowZone {
                    background: #eff0eb;
                    border-left: 1px solid #2b2b29; border-right: 1px solid #2b2b29;
                    border-bottom: 1px solid #2b2b29; border-top: none;
                    color: #111111; font-size: 11.5px;
                }
                QFrame#tabEmptyCells {
                    background: #eff0eb;
                    border-right: 1px solid #2b2b29; border-bottom: 1px solid #2b2b29;
                    border-top: none; border-left: none;
                    color: #111111; font-size: 11.5px;
                }
                _TabulateDropZone#tabLiveColZone, _TabulateDropZone#tabLiveRowZone {
                    background: #eff0eb; border: 1px solid #2b2b29;
                    color: #111111; font-size: 11px;
                }
                QTableWidget#tabResultTable {
                    background-color: #f7f8f3; color: #111111; border: none;
                }
                QComboBox#tabModeCombo {
                    background-color: #ffffff; border: 1px solid #c9cac4; border-radius: 5px;
                    padding: 0px 22px 0px 8px; font-size: 11.5px; color: #111111;
                }
                QComboBox#tabModeCombo::drop-down {
                    subcontrol-origin: border; subcontrol-position: top right; width: 17px;
                    background-color: #2b7cf6; border-top-right-radius: 4px; border-bottom-right-radius: 4px;
                    border: none;
                }
                QComboBox#tabModeCombo::down-arrow {
                    image: url("__CHEVRON__"); width: 10px; height: 10px;
                }
                QCheckBox#tabCheckBox {
                    color: #111111; font-size: 11.5px; spacing: 5px; background: transparent;
                }
                QCheckBox#tabCheckBox::indicator {
                    width: 13px; height: 13px; border: 1px solid #b8b8b4; border-radius: 3px; background: #ffffff;
                }
                QCheckBox#tabCheckBox::indicator:checked {
                    background-color: #2b7cf6; border: 1px solid #1e62cc; image: url("__CHECK__");
                }
                QSplitter#tabSplitter::handle:horizontal {
                    background: transparent;
                }
                QSplitter#tabSplitter::handle:horizontal:hover {
                    background: rgba(43, 124, 246, 0.22);
                }
                """.replace("__CHEVRON__", chevron_url).replace("__CHECK__", check_url)
            )
        if self._last_pivot_meta is not None:
            self._recompute_table()

    # ── Toolbar & Controls ────────────────────────────────────────────────
    def _on_toolbar_tool_selected(self, tool_name: str) -> None:
        for name, btn in self._toolbar_buttons.items():
            if btn.isCheckable():
                btn.setChecked(name == tool_name)
        if tool_name == "Help":
            self.statusBar().showMessage("Drag columns or statistics into the drop zones or table headers.", 3000)

    def _on_toolbar_action(self, action_name: str) -> None:
        if action_name == "Data Table":
            parent_win = self.parentWidget()
            if parent_win is not None and hasattr(parent_win, "show"):
                parent_win.show()
                parent_win.raise_()
                parent_win.activateWindow()
        elif action_name == "Home":
            self.statusBar().showMessage(f"Active table: {self._model.name} ({len(self._model.df)} rows)", 2500)

    def _populate_columns(self) -> None:
        from i18n import tr as _tr
        query = self.ed_search.text().strip().lower()
        self.lbl_columns_hdr.setText(_tr("tab_cols_hdr", self._lang, n=len(self._model.df.columns)))
        self.col_list.clear()
        for col in self._model.df.columns:
            col_name = str(col)
            display_name = _normalize_display_name(self._model.display_column_name(col_name))
            if query and query not in col_name.lower() and query not in display_name.lower():
                continue
            col_type = self._model.column_types.get(col_name, "Character")
            item = QListWidgetItem(make_column_icon(col_type, 13), display_name)
            item.setData(Qt.ItemDataRole.UserRole, col_name)
            item.setToolTip(display_name)
            self.col_list.addItem(item)

    # ── State Snapshot / History / Recall ─────────────────────────────────
    def _capture_spec(self) -> dict[str, Any]:
        return {
            "row_tree": copy.deepcopy(self._row_tree),
            "col_tree": copy.deepcopy(self._col_tree),
            "freq": self.freq_drop.column_name(),
            "weight": self.weight_drop.column_name(),
            "page": self.page_drop.column_name(),
            "include_missing": self.chk_include_missing.isChecked(),
            "order_by_count": self.chk_order_by_count.isChecked(),
            "add_agg": self.chk_add_agg_stats.isChecked(),
        }

    def _apply_spec(self, spec: dict[str, Any]) -> None:
        self._row_tree = copy.deepcopy(spec.get("row_tree", []))
        self._col_tree = copy.deepcopy(spec.get("col_tree", []))
        self._sync_adapter_zones()

        for fw, key in (
            (self.freq_drop, "freq"),
            (self.weight_drop, "weight"),
            (self.page_drop, "page"),
        ):
            fw.blockSignals(True)
            fw.set_column_name(str(spec.get(key, "")))
            fw.blockSignals(False)
        for chk, key in (
            (self.chk_include_missing, "include_missing"),
            (self.chk_order_by_count, "order_by_count"),
            (self.chk_add_agg_stats, "add_agg"),
        ):
            chk.blockSignals(True)
            chk.setChecked(bool(spec.get(key, False)))
            chk.blockSignals(False)
        self._update_page_bar_items()
        self._sync_ui_state()
        self._recompute_table()

    def _push_history(self) -> None:
        snap = self._capture_spec()
        self._history.append(snap)
        if len(self._history) > 30:
            self._history.pop(0)
        if self._row_tree or self._col_tree:
            self._last_non_empty_spec = copy.deepcopy(snap)

    def _sync_adapter_zones(self) -> None:
        self.row_drop_zone.blockSignals(True)
        self.col_drop_zone.blockSignals(True)
        self.row_drop_zone.set_tree(self._row_tree, emit_signal=False)
        self.col_drop_zone.set_tree(self._col_tree, emit_signal=False)
        self.row_drop_zone.blockSignals(False)
        self.col_drop_zone.blockSignals(False)

    def _is_populated(self) -> bool:
        return bool(self._row_tree or self._col_tree)

    def _sync_ui_state(self) -> None:
        from i18n import tr as _tr
        L = self._lang
        populated = self._is_populated()
        self.cmb_mode.setVisible(not populated)
        if populated:
            self._lbl_instr.setText(_tr("tab_instr_pop", L))
            self.btn_recall.setText(_tr("gb_undo", L))
            self.btn_recall.setEnabled(bool(self._history))
            self.btn_start_over.setEnabled(True)
            self.btn_done.setEnabled(True)
            self.btn_change_format.setEnabled(True)
            self._act_menu_start_over.setEnabled(True)
            self._right_stack.setCurrentIndex(1)
            # Independent empty drop-zone visibility
            self._live_row_drop_zone.setVisible(len(self._row_tree) == 0)
            self._live_col_drop_zone.setVisible(len(self._col_tree) == 0)
        else:
            self._lbl_instr.setText(_tr("tab_instr", L))
            self.btn_recall.setText(_tr("tab_recall", L))
            self.btn_recall.setEnabled(True)
            self.btn_start_over.setEnabled(False)
            self.btn_done.setEnabled(False)
            self.btn_change_format.setEnabled(False)
            self._act_menu_start_over.setEnabled(False)
            self._right_stack.setCurrentIndex(0)
            self._live_row_drop_zone.setVisible(False)
            self._live_col_drop_zone.setVisible(False)
            if self._is_done:
                self._is_done = False
                self.sidebar.setVisible(True)
                self.btn_show_controls.setVisible(False)
                self._set_editing_locked(False)

        self._act_menu_toggle_ctrl.setText(
            _tr("tab_show_controls", L) if not self.sidebar.isVisible() else _tr("tab_hide_controls", L)
        )

    def _set_editing_locked(self, locked: bool) -> None:
        self.result_table.set_locked(locked)
        self.row_drop_zone.set_locked(locked)
        self.col_drop_zone.set_locked(locked)
        self._live_row_drop_zone.set_locked(locked)
        self._live_col_drop_zone.set_locked(locked)
        self.freq_drop.set_locked(locked)
        self.weight_drop.set_locked(locked)
        self.page_drop.set_locked(locked)

    # ── Tree Configuration API (for harnesses & tests) ────────────────────
    def set_trees(
        self,
        row_tree: list[dict[str, Any]],
        col_tree: list[dict[str, Any]],
        record_history: bool = True,
    ) -> None:
        if record_history:
            self._push_history()
        self._row_tree = copy.deepcopy(row_tree)
        self._col_tree = copy.deepcopy(col_tree)
        self._sync_adapter_zones()
        if self._row_tree or self._col_tree:
            self._last_non_empty_spec = self._capture_spec()
        self._sync_ui_state()
        self._recompute_table()

    # ── Event Handlers & Mutations ────────────────────────────────────────
    def _on_adapter_zone_changed(self) -> None:
        self._push_history()
        self._row_tree = self.row_drop_zone.tree()
        self._col_tree = self.col_drop_zone.tree()
        if self._row_tree or self._col_tree:
            self._last_non_empty_spec = self._capture_spec()
        self._sync_ui_state()
        self._recompute_table()

    def _is_numeric_role_column(self, col_name: str) -> bool:
        return col_name in self._model.df.columns and col_name in self._model.numeric_columns()

    def _on_role_rejected(self, role_name: str, col_name: str) -> None:
        self.statusBar().showMessage(
            f"{role_name} requires a numeric column ('{_normalize_display_name(col_name)}' is non-numeric).",
            3500,
        )

    def _on_role_changed(self) -> None:
        self._push_history()
        self._recompute_table()

    def _on_checkbox_toggled(self) -> None:
        self._push_history()
        self._recompute_table()

    def _on_col_double_clicked(self, item: QListWidgetItem) -> None:
        if self._is_done:
            return
        col_name = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
        self._push_history()
        self._insert_new_item("row", None, "append", "col", col_name)

    def _on_stat_double_clicked(self, item: QListWidgetItem) -> None:
        if self._is_done:
            return
        stat_name = str(item.data(Qt.ItemDataRole.UserRole) or item.text())
        kind = "all" if stat_name == "All" else "stat"
        self._push_history()
        target_axis = "row" if (kind == "all" and self._row_tree and not self._col_tree) else "col"
        self._insert_new_item(target_axis, None, "append", kind, stat_name)

    def _insert_new_item(
        self,
        axis: str,
        target_id: str | None,
        relation: str,
        kind: str,
        name: str,
    ) -> None:
        tree = self._row_tree if axis == "row" else self._col_tree
        node = _make_node(kind, name)
        _insert_node_relative(tree, node, target_id, relation)
        self._sync_adapter_zones()
        if self._row_tree or self._col_tree:
            self._last_non_empty_spec = self._capture_spec()
        self._sync_ui_state()
        self._recompute_table()

    def _on_zone_drop(self, axis: str, src_kind: str, name: str, payload_json: str) -> None:
        if self._is_done:
            return
        self._push_history()
        if src_kind == "node" and payload_json:
            try:
                data = json.loads(payload_json)
            except Exception:
                return
            src_axis = str(data.get("axis", axis))
            src_id = str(data.get("node_id", ""))
            src_tree = self._row_tree if src_axis == "row" else self._col_tree
            dst_tree = self._row_tree if axis == "row" else self._col_tree
            moved = _remove_node_by_id(src_tree, src_id)
            if moved is not None:
                dst_tree.append(moved)
                self._sync_adapter_zones()
                if self._row_tree or self._col_tree:
                    self._last_non_empty_spec = self._capture_spec()
                self._sync_ui_state()
                self._recompute_table()
        else:
            self._insert_new_item(axis, None, "append", src_kind, name)

    def _on_table_drop(
        self,
        axis: str,
        target_id: str,
        relation: str,
        src_kind: str,
        name: str,
        payload_json: str,
    ) -> None:
        if self._is_done:
            return
        tid = target_id if target_id else None
        self._push_history()
        if src_kind == "node" and payload_json:
            try:
                data = json.loads(payload_json)
            except Exception:
                return
            src_axis = str(data.get("axis", axis))
            src_id = str(data.get("node_id", ""))
            if src_axis == axis and tid == src_id:
                self._history.pop()
                return
            src_tree = self._row_tree if src_axis == "row" else self._col_tree
            dst_tree = self._row_tree if axis == "row" else self._col_tree
            # Guard against dropping a parent node inside its own descendant
            found = _find_node_with_parent(src_tree, src_id)
            if found is not None and tid is not None:
                if _node_contains_id(found[0][found[1]], tid):
                    self._history.pop()
                    return
            moved = _remove_node_by_id(src_tree, src_id)
            if moved is not None:
                _insert_node_relative(dst_tree, moved, tid, relation)
                self._sync_adapter_zones()
                if self._row_tree or self._col_tree:
                    self._last_non_empty_spec = self._capture_spec()
                self._sync_ui_state()
                self._recompute_table()
        else:
            self._insert_new_item(axis, tid, relation, src_kind, name)

    def _on_node_dragged_out(self, axis: str, node_id: str) -> None:
        if self._is_done:
            return
        tree = self._row_tree if axis == "row" else self._col_tree
        if _find_node_with_parent(tree, node_id) is None:
            return
        self._push_history()
        _remove_node_by_id(tree, node_id)
        self._sync_adapter_zones()
        self._sync_ui_state()
        self._recompute_table()

    def _update_page_bar_items(self) -> None:
        page_col = self.page_drop.column_name()
        df = self._model.active_dataframe()
        self._cmb_page_value.blockSignals(True)
        self._cmb_page_value.clear()
        if page_col and page_col in df.columns:
            self._lbl_page_name.setText(f"Page ({_normalize_display_name(page_col)}):")
            self._cmb_page_value.addItem("All", None)
            vals = df[page_col].dropna().unique().tolist()
            for v in sorted(vals, key=str):
                self._cmb_page_value.addItem(str(v), v)
            self._page_bar.setVisible(True)
        else:
            self._page_bar.setVisible(False)
        self._cmb_page_value.blockSignals(False)

    def _on_page_col_changed(self) -> None:
        self._push_history()
        self._update_page_bar_items()
        self._recompute_table()

    def _on_recall_or_undo(self) -> None:
        if self._is_populated():
            # Undo mode
            if not self._history:
                return
            snap = self._history.pop()
            self._apply_spec(snap)
        else:
            # Recall mode
            if self._last_non_empty_spec is not None:
                self._push_history()
                self._apply_spec(self._last_non_empty_spec)
            elif self._history:
                snap = self._history.pop()
                self._apply_spec(snap)

    def _on_start_over(self) -> None:
        if self._row_tree or self._col_tree:
            self._last_non_empty_spec = self._capture_spec()
        self._push_history()
        self._row_tree.clear()
        self._col_tree.clear()
        self._sync_adapter_zones()
        for fw in (self.freq_drop, self.weight_drop, self.page_drop):
            fw.blockSignals(True)
            fw.clear_column()
            fw.blockSignals(False)
        self._page_bar.setVisible(False)
        self._sync_ui_state()
        self._recompute_table()

    def _on_done(self) -> None:
        if not self._is_populated():
            return
        self._is_done = True
        self.sidebar.setVisible(False)
        self.btn_show_controls.setVisible(True)
        self._set_editing_locked(True)
        self._act_menu_toggle_ctrl.setText("Show Controls")

    def _on_show_controls(self) -> None:
        self._is_done = False
        self.sidebar.setVisible(True)
        self.btn_show_controls.setVisible(False)
        self._set_editing_locked(False)
        self._act_menu_toggle_ctrl.setText("Hide Controls")

    def _toggle_controls(self) -> None:
        if self.sidebar.isVisible():
            self._on_done()
        else:
            self._on_show_controls()

    def _open_default_stats_dialog(self) -> None:
        dlg = DefaultStatisticsDialog(
            self._default_cat_stats,
            self._default_num_stats,
            self._quantile_pct,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._default_cat_stats = dlg.selected_cat_stats()
            self._default_num_stats = dlg.selected_num_stats()
            self._quantile_pct = dlg.quantile_pct()
            self._recompute_table()

    def _open_change_format_dialog(self) -> None:
        if not self._is_populated():
            return
        dlg = ChangeFormatDialog(self._format_cfg, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._format_cfg = dlg.format_config()
            self._recompute_table()

    # ── Statistics Computation (All 22 JMP Stats) ─────────────────────────
    def _compute_stat_value(
        self,
        stat: str,
        sub_df: pd.DataFrame,
        num_col: str | None,
        total_n: float,
        row_total: float,
        col_total: float,
        freq_col: str = "",
        weight_col: str = "",
    ) -> Any:
        if freq_col and freq_col in sub_df.columns:
            freq_vals = pd.to_numeric(sub_df[freq_col], errors="coerce").fillna(0.0)
            n = float(freq_vals.sum())
            n_disp: int | float = int(n) if float(n).is_integer() else n
        else:
            n = float(len(sub_df))
            n_disp = len(sub_df)

        if stat in ("N", "All"):
            return n_disp
        if stat == "% of Total":
            return (n / total_n * 100.0) if total_n > 0 else 0.0
        if stat == "Row %":
            return (n / row_total * 100.0) if row_total > 0 else 0.0
        if stat == "Column %":
            return (n / col_total * 100.0) if col_total > 0 else 0.0
        if stat == "Sum Wgt":
            if weight_col and weight_col in sub_df.columns:
                w_vals = pd.to_numeric(sub_df[weight_col], errors="coerce").fillna(0.0)
                return float(w_vals.sum())
            return float(n)

        if not num_col or num_col not in sub_df.columns:
            if stat == "N Categories":
                return len(sub_df)
            if stat == "N Missing":
                return 0
            return np.nan

        raw_series = sub_df[num_col]
        if stat == "N Categories":
            return int(raw_series.nunique(dropna=True))

        is_num_dtype = pd.api.types.is_numeric_dtype(raw_series)
        if stat == "N Missing":
            if is_num_dtype:
                arr = raw_series.to_numpy(dtype=np.float64, copy=False)
                return int(arr.size - np.count_nonzero(np.isfinite(arr)))
            return int(raw_series.isna().sum())

        if is_num_dtype:
            num_arr = raw_series.to_numpy(dtype=np.float64, copy=False)
        else:
            num_arr = pd.to_numeric(raw_series, errors="coerce").to_numpy(dtype=np.float64, copy=False)

        fin_mask = np.isfinite(num_arr)
        vals_np = num_arr[fin_mask]
        if vals_np.size == 0:
            return np.nan

        eff_w: np.ndarray | None = None
        if freq_col and freq_col in sub_df.columns:
            f_arr = pd.to_numeric(sub_df[freq_col], errors="coerce").to_numpy(dtype=np.float64, copy=False)[fin_mask]
            f_arr = np.where(np.isfinite(f_arr), f_arr, 0.0)
            eff_w = f_arr
        if weight_col and weight_col in sub_df.columns:
            w_arr = pd.to_numeric(sub_df[weight_col], errors="coerce").to_numpy(dtype=np.float64, copy=False)[fin_mask]
            w_arr = np.where(np.isfinite(w_arr), w_arr, 0.0)
            eff_w = w_arr if eff_w is None else (eff_w * w_arr)

        if eff_w is not None:
            w_sum = float(np.sum(eff_w))
            if w_sum > 0:
                if stat == "Mean":
                    return float(np.dot(vals_np, eff_w) / w_sum)
                if stat == "Sum":
                    return float(np.dot(vals_np, eff_w))

        if stat == "Mean":
            return float(np.mean(vals_np))
        if stat == "Std Dev":
            return float(np.std(vals_np, ddof=1)) if vals_np.size > 1 else np.nan
        if stat == "Variance":
            return float(np.var(vals_np, ddof=1)) if vals_np.size > 1 else np.nan
        if stat == "Std Err":
            return float(np.std(vals_np, ddof=1) / np.sqrt(vals_np.size)) if vals_np.size > 1 else np.nan
        if stat == "CV":
            mean_val = float(np.mean(vals_np))
            return float(np.std(vals_np, ddof=1) / mean_val * 100.0) if vals_np.size > 1 and mean_val != 0 else np.nan
        if stat == "Min":
            return float(np.min(vals_np))
        if stat == "Max":
            return float(np.max(vals_np))
        if stat == "Range":
            return float(np.max(vals_np) - np.min(vals_np))
        if stat == "Sum":
            return float(np.sum(vals_np))
        if stat == "Median":
            return float(np.median(vals_np))
        if stat == "Median Absolute Deviation":
            med = float(np.median(vals_np))
            return float(np.median(np.abs(vals_np - med)))
        if stat == "Geometric Mean":
            if np.any(vals_np <= 0):
                return np.nan
            return float(np.exp(np.mean(np.log(vals_np))))
        if stat == "Interquartile Range":
            q75, q25 = np.percentile(vals_np, [75.0, 25.0])
            return float(q75 - q25)
        if stat == "Quantiles":
            return float(np.percentile(vals_np, self._quantile_pct))
        return np.nan

    def _format_cell_value(self, val: Any, stat: str = "") -> str:
        if pd.isna(val):
            return ""
        overrides = self._format_cfg.get("overrides", {})
        if stat in overrides:
            dec = int(overrides[stat])
            if stat in _PERCENT_STATS:
                return f"{float(val):.{dec}f}%"
            return f"{float(val):.{dec}f}"
        if stat in _PERCENT_STATS:
            dec = int(self._format_cfg.get("pct_decimals", 2))
            return f"{float(val):.{dec}f}%"
        if stat in _COUNT_STATS:
            dec = int(self._format_cfg.get("count_decimals", 0))
            if dec == 0 and float(val).is_integer():
                return str(int(round(float(val))))
            return f"{float(val):.{dec}f}"
        if isinstance(val, (int, np.integer)):
            return str(int(val))
        if isinstance(val, (float, np.floating)):
            num_dec = int(self._format_cfg.get("num_decimals", -1))
            if num_dec >= 0:
                return f"{float(val):.{num_dec}f}"
            return f"{float(val):.4g}"
        return str(val)

    # ── Recursive Tree Expansion & Pivot Rendering ────────────────────────
    def _expand_row_tree(
        self,
        nodes: list[dict[str, Any]],
        df: pd.DataFrame,
        dropna: bool,
        order_by_count: bool,
        freq_col: str = "",
    ) -> tuple[list[str], list[dict[str, Any]], list[str]]:
        """Expand row tree into (row_group_cols, row_specs, row_node_ids)."""
        row_group_cols_by_depth: list[list[str]] = []
        row_node_ids: list[str] = []
        row_specs: list[dict[str, Any]] = []

        # Collect column names along grouping branches (preserving siblings at same depth)
        def _collect_cols(items: list[dict[str, Any]], depth: int = 0) -> None:
            for nd in items:
                if nd.get("kind") == "col" and nd.get("name") in df.columns:
                    cname = str(nd["name"])
                    if depth >= len(row_group_cols_by_depth):
                        row_group_cols_by_depth.append([cname])
                        row_node_ids.append(str(nd["id"]))
                    elif cname not in row_group_cols_by_depth[depth]:
                        row_group_cols_by_depth[depth].append(cname)
                    _collect_cols(nd.get("children", []), depth + 1)

        _collect_cols(nodes)
        row_group_cols = [
            col_names[0] if len(col_names) == 1 else " / ".join(_normalize_display_name(c) for c in col_names)
            for col_names in row_group_cols_by_depth
        ]
        n_rc = len(row_group_cols)

        def _expand_nodes(
            items: list[dict[str, Any]],
            cur_df: pd.DataFrame,
            key_prefix: tuple[str, ...],
            measure_col: str | None,
            stat_override: str | None,
            depth: int,
        ) -> None:
            for nd in items:
                kind = nd.get("kind", "col")
                name = str(nd.get("name", ""))
                nid = str(nd.get("id", ""))
                children = nd.get("children", [])
                if kind == "all":
                    keys = list(key_prefix) + ["All"] * max(0, n_rc - len(key_prefix))
                    row_specs.append({
                        "keys": tuple(keys),
                        "df": cur_df,
                        "measure": measure_col,
                        "stat": stat_override,
                        "is_all": True,
                        "node_id": nid,
                    })
                    continue
                if kind == "stat":
                    keys = list(key_prefix) + [name] + [""] * max(0, n_rc - len(key_prefix) - 1)
                    row_specs.append({
                        "keys": tuple(keys),
                        "df": cur_df,
                        "measure": measure_col,
                        "stat": name,
                        "is_all": False,
                        "node_id": nid,
                    })
                    continue
                # kind == "col"
                if name not in df.columns:
                    continue
                is_num = name in self._model.numeric_columns()
                if is_num and depth >= n_rc:
                    if children:
                        _expand_nodes(children, cur_df, key_prefix, name, stat_override, depth)
                    else:
                        row_specs.append({
                            "keys": key_prefix,
                            "df": cur_df,
                            "measure": name,
                            "stat": stat_override,
                            "is_all": False,
                            "node_id": nid,
                        })
                    continue

                groups = _safe_groupby(cur_df, name, dropna, order_by_count, freq_col)
                for g_val, g_df in groups:
                    lbl = "Missing" if pd.isna(g_val) else str(g_val)
                    next_prefix = key_prefix + (lbl,)
                    child_col_or_all = [ch for ch in children if ch.get("kind") in ("col", "all", "stat")]
                    if child_col_or_all:
                        _expand_nodes(child_col_or_all, g_df, next_prefix, measure_col, stat_override, depth + 1)
                    else:
                        padded = next_prefix + ("",) * max(0, n_rc - len(next_prefix))
                        row_specs.append({
                            "keys": padded,
                            "df": g_df,
                            "measure": measure_col,
                            "stat": stat_override,
                            "is_all": False,
                            "node_id": nid,
                        })

        if nodes:
            _expand_nodes(nodes, df, (), None, None, 0)
        if not row_specs:
            row_specs.append({
                "keys": tuple(),
                "df": df,
                "measure": None,
                "stat": None,
                "is_all": False,
                "node_id": "",
            })
        return row_group_cols, row_specs, row_node_ids

    def _expand_col_tree(
        self,
        nodes: list[dict[str, Any]],
        df: pd.DataFrame,
        dropna: bool,
        order_by_count: bool,
        default_stats: list[str],
        fallback_measure: str | None,
        freq_col: str = "",
        default_num_stats: list[str] | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        """Expand column tree into (n_hdr_rows, col_leaves).

        Each leaf dict carries:
          segments: list[dict]  (each segment has text, kind, axis, node_id, draggable)
          df: pd.DataFrame      (filtered column slice)
          measure: str | None
          stat: str
          is_sibling_top: bool  (True if stat sits directly at top level without parent col)
        """
        num_cols = set(self._model.numeric_columns())
        num_defaults = list(default_num_stats) if default_num_stats else ["Mean"]

        def _build_leaves(
            items: list[dict[str, Any]],
            cur_df: pd.DataFrame,
            segs: list[dict[str, Any]],
            cur_measure: str | None,
            is_root: bool,
        ) -> list[dict[str, Any]]:
            leaves: list[dict[str, Any]] = []
            for nd in items:
                kind = nd.get("kind", "col")
                name = str(nd.get("name", ""))
                nid = str(nd.get("id", ""))
                children = nd.get("children", [])
                if kind == "all":
                    leaves.append({
                        "segments": segs + [{"text": "All", "kind": "all", "node_id": nid, "draggable": True}],
                        "df": cur_df,
                        "measure": cur_measure,
                        "stat": "All",
                        "is_sibling_top": is_root,
                    })
                    continue
                if kind == "stat":
                    m_use = cur_measure
                    if m_use is None and name in _NUMERIC_STATS:
                        m_use = fallback_measure
                    leaves.append({
                        "segments": segs + [{"text": name, "kind": "stat", "node_id": nid, "draggable": True}],
                        "df": cur_df,
                        "measure": m_use,
                        "stat": name,
                        "is_sibling_top": is_root,
                    })
                    continue
                # kind == "col"
                if name not in df.columns:
                    continue
                disp = _normalize_display_name(self._model.display_column_name(name))
                col_seg = {"text": disp, "kind": "col", "node_id": nid, "draggable": True, "raw_name": name}
                if name in num_cols and (not children or all(ch.get("kind") == "stat" for ch in children)):
                    # Numeric measure column: use explicit stat children or configured Default Statistics
                    if children:
                        for ch in children:
                            sname = str(ch.get("name", "N"))
                            leaves.append({
                                "segments": segs + [col_seg, {"text": sname, "kind": "stat", "node_id": str(ch["id"]), "draggable": True}],
                                "df": cur_df,
                                "measure": name,
                                "stat": sname,
                                "is_sibling_top": False,
                            })
                    else:
                        for sname in num_defaults:
                            leaves.append({
                                "segments": segs + [col_seg, {"text": sname, "kind": "stat", "node_id": nid, "draggable": False}],
                                "df": cur_df,
                                "measure": name,
                                "stat": sname,
                                "is_sibling_top": False,
                            })
                    continue

                groups = _safe_groupby(cur_df, name, dropna, order_by_count, freq_col)
                for g_val, g_df in groups:
                    val_lbl = "Missing" if pd.isna(g_val) else str(g_val)
                    val_seg = {"text": val_lbl, "kind": "val", "node_id": nid, "draggable": True, "raw_name": name}
                    if children:
                        leaves.extend(_build_leaves(children, g_df, segs + [col_seg, val_seg], cur_measure, False))
                    else:
                        for dst in default_stats:
                            m_use = cur_measure if cur_measure else (fallback_measure if dst in _NUMERIC_STATS else None)
                            leaves.append({
                                "segments": segs + [col_seg, val_seg, {"text": dst, "kind": "stat", "node_id": nid, "draggable": False}],
                                "df": g_df,
                                "measure": m_use,
                                "stat": dst,
                                "is_sibling_top": False,
                            })
            return leaves

        raw_leaves = _build_leaves(nodes, df, [], None, True) if nodes else []
        if not raw_leaves:
            for dst in default_stats:
                raw_leaves.append({
                    "segments": [{"text": dst, "kind": "stat", "node_id": "", "draggable": False}],
                    "df": df,
                    "measure": fallback_measure if dst in _NUMERIC_STATS else None,
                    "stat": dst,
                    "is_sibling_top": True,
                })
        n_hdr_rows = max(1, max(len(lf["segments"]) for lf in raw_leaves))
        return n_hdr_rows, raw_leaves

    def _recompute_table(self) -> None:
        df = self._model.active_dataframe()
        page_col = self.page_drop.column_name()
        if page_col and page_col in df.columns and self._page_bar.isVisible():
            page_val = self._cmb_page_value.currentData()
            if page_val is not None:
                df = df[df[page_col] == page_val]

        if df.empty or not self._is_populated():
            self._last_pivot_meta = None
            self._current_df = pd.DataFrame()
            self.result_table.clear()
            self.result_table.clearSpans()
            self.result_table.setRowCount(0)
            self.result_table.setColumnCount(0)
            self._sync_ui_state()
            return

        dropna = not self.chk_include_missing.isChecked()
        order_by_count = self.chk_order_by_count.isChecked()
        add_agg = self.chk_add_agg_stats.isChecked()
        freq_col = self.freq_drop.column_name()
        weight_col = self.weight_drop.column_name()

        if freq_col and freq_col in df.columns:
            total_n = float(pd.to_numeric(df[freq_col], errors="coerce").fillna(0.0).sum())
        else:
            total_n = float(len(df))

        num_cols = self._model.numeric_columns()
        fallback_measure = num_cols[0] if num_cols else None
        default_stats = list(self._default_cat_stats) if self._default_cat_stats else ["N"]

        row_group_cols, row_specs, row_node_ids = self._expand_row_tree(
            self._row_tree, df, dropna, order_by_count, freq_col=freq_col
        )
        n_hdr_rows, col_leaves = self._expand_col_tree(
            self._col_tree,
            df,
            dropna,
            order_by_count,
            default_stats,
            fallback_measure,
            freq_col=freq_col,
            default_num_stats=self._default_num_stats,
        )

        # Optionally append an aggregate All row if Add Aggregate Statistics is checked
        # and no explicit All node is already at the bottom.
        has_explicit_all = any(rs.get("is_all") for rs in row_specs)
        if add_agg and not has_explicit_all and len(col_leaves) > 0 and len(row_group_cols) > 0:
            row_specs.append({
                "keys": tuple(["All"] * len(row_group_cols)),
                "df": df,
                "measure": None,
                "stat": None,
                "is_all": True,
                "node_id": "",
            })

        def _group_n(g_df: pd.DataFrame) -> float:
            if freq_col and freq_col in g_df.columns:
                return float(pd.to_numeric(g_df[freq_col], errors="coerce").fillna(0.0).sum())
            return float(len(g_df))

        # Precompute col totals
        col_totals = [_group_n(lf["df"]) for lf in col_leaves]

        # Build matrix by intersecting row index with column slice index cleanly (fast O(N))
        data_matrix: list[list[Any]] = []
        for rs in row_specs:
            r_df = rs["df"]
            r_idx = r_df.index
            row_total = _group_n(r_df)
            row_vals: list[Any] = []
            for ci, lf in enumerate(col_leaves):
                c_df = lf["df"]
                if len(r_df) == len(df):
                    sub_df = c_df
                elif len(c_df) == len(df):
                    sub_df = r_df
                else:
                    sub_df = r_df.loc[r_idx.intersection(c_df.index)]
                stat = str(rs.get("stat") or lf["stat"] or "N")
                m_col = lf.get("measure") or rs.get("measure")
                if not m_col and stat in _NUMERIC_STATS:
                    m_col = fallback_measure
                row_vals.append(
                    self._compute_stat_value(
                        stat,
                        sub_df,
                        m_col,
                        total_n,
                        row_total,
                        col_totals[ci],
                        freq_col=freq_col,
                        weight_col=weight_col,
                    )
                )
            data_matrix.append(row_vals)

        self._render_pivot_table(
            row_group_cols=row_group_cols,
            row_node_ids=row_node_ids,
            row_specs=row_specs,
            col_leaves=col_leaves,
            n_hdr_rows=n_hdr_rows,
            data_matrix=data_matrix,
        )

    def _render_pivot_table(
        self,
        row_group_cols: list[str],
        row_node_ids: list[str],
        row_specs: list[dict[str, Any]],
        col_leaves: list[dict[str, Any]],
        n_hdr_rows: int,
        data_matrix: list[list[Any]],
    ) -> None:
        """Render exact JMP Tabulate pivot table with merged header topology & custom borders."""
        self._sync_ui_state()

        n_row_cols = len(row_group_cols)
        n_data_cols = len(col_leaves)
        total_cols = n_row_cols + n_data_cols
        n_data_rows = len(row_specs)
        total_rows = n_hdr_rows + n_data_rows
        has_all_row = bool(row_specs and row_specs[-1].get("is_all", False))

        # Build padded header tuples (top-aligned for grouping cols, bottom-aligned for sibling stats!)
        # For a sibling top-level stat (e.g. "% of Total" beside "Status -> Pass -> N"),
        # upper rows (0..n_hdr_rows-2) are empty and merged vertically (2x1), label sits on row n_hdr_rows-1!
        col_tuples: list[tuple[str, ...]] = []
        col_seg_grid: list[list[dict[str, Any] | None]] = []
        for lf in col_leaves:
            segs = lf["segments"]
            pad_top = n_hdr_rows - len(segs)
            padded_segs: list[dict[str, Any] | None] = [None] * pad_top + list(segs)
            col_seg_grid.append(padded_segs)
            col_tuples.append(tuple(s["text"] if s is not None else "" for s in padded_segs))

        self._last_pivot_meta = {
            "row_group_cols": list(row_group_cols),
            "row_keys_list": [rs["keys"] for rs in row_specs],
            "col_tuples": list(col_tuples),
            "col_stats": [str(lf.get("stat", "")) for lf in col_leaves],
            "n_hdr_rows": n_hdr_rows,
            "data_matrix": [list(r) for r in data_matrix],
            "all_row_vals": list(data_matrix[-1]) if has_all_row else [],
            "has_all_row": has_all_row,
            "is_all_flags": [bool(rs.get("is_all", False)) for rs in row_specs],
        }

        # Build flat DataFrame for CSV export
        flat_cols = [_normalize_display_name(c) for c in row_group_cols] + [
            " - ".join(x for x in hdr if x) for hdr in col_tuples
        ]
        flat_records: list[list[Any]] = []
        for r_idx, vals in enumerate(data_matrix):
            keys = list(row_specs[r_idx]["keys"]) if r_idx < len(row_specs) else []
            flat_records.append(keys + vals)
        self._current_df = pd.DataFrame(flat_records, columns=flat_cols)

        self.result_table.clear()
        self.result_table.clearSpans()
        self.result_table.setColumnCount(total_cols)
        self.result_table.setRowCount(total_rows)
        self.result_table.horizontalHeader().setVisible(False)
        self.result_table.verticalHeader().setVisible(False)

        is_dark = get_current_theme() == "dark"
        hdr_bg = QColor("#1e293b") if is_dark else QColor("#f7f8f3")
        data_bg = QColor("#0f172a") if is_dark else QColor("#ffffff")
        hdr_fg = QColor("#f1f5f9") if is_dark else QColor("#111111")
        data_fg = QColor("#f1f5f9") if is_dark else QColor("#111111")

        reg_font = QFont(self.font())
        reg_font.setPointSizeF(10.0)
        reg_font.setBold(False)
        bold_font = QFont(reg_font)
        bold_font.setBold(True)

        cell_meta: dict[tuple[int, int], dict[str, Any]] = {}

        # 1. Top-left empty corner merged across (n_hdr_rows - 1) x n_row_cols
        if n_row_cols > 0 and n_hdr_rows > 1:
            corner_item = QTableWidgetItem("")
            corner_item.setBackground(hdr_bg)
            corner_item.setFlags(corner_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.result_table.setItem(0, 0, corner_item)
            if n_hdr_rows - 1 > 1 or n_row_cols > 1:
                self.result_table.setSpan(0, 0, n_hdr_rows - 1, n_row_cols)
            cell_meta[(0, 0)] = {
                "rspan": n_hdr_rows - 1,
                "cspan": n_row_cols,
                "axis": "row",
                "kind": "corner",
                "node_id": "",
                "draggable": False,
            }

        # 2. Row-group column headers on bottom header row (n_hdr_rows - 1)
        lbl_row = n_hdr_rows - 1
        for c in range(n_row_cols):
            disp = _normalize_display_name(
                self._model.display_column_name(row_group_cols[c])
                if row_group_cols[c] in self._model.df.columns
                else row_group_cols[c]
            )
            it = QTableWidgetItem(disp)
            it.setFont(bold_font)
            it.setBackground(hdr_bg)
            it.setForeground(hdr_fg)
            it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
            it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.result_table.setItem(lbl_row, c, it)
            nid = row_node_ids[c] if c < len(row_node_ids) else ""
            cell_meta[(lbl_row, c)] = {
                "rspan": 1,
                "cspan": 1,
                "axis": "row",
                "kind": "col",
                "name": row_group_cols[c],
                "node_id": nid,
                "draggable": bool(nid),
            }

        # 3. Column header tree with horizontal & vertical merges (including empty 2x1 above sibling stats)
        placed: set[tuple[int, int]] = set()
        for lvl in range(n_hdr_rows):
            c_idx = 0
            while c_idx < n_data_cols:
                if (lvl, c_idx) in placed:
                    c_idx += 1
                    continue
                seg = col_seg_grid[c_idx][lvl]
                if seg is None:
                    # Merge empty vertical cells above sibling top-level stat
                    r_end = lvl + 1
                    while r_end < n_hdr_rows and col_seg_grid[c_idx][r_end] is None:
                        r_end += 1
                    rspan = r_end - lvl
                    it = QTableWidgetItem("")
                    it.setBackground(hdr_bg)
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    self.result_table.setItem(lvl, n_row_cols + c_idx, it)
                    if rspan > 1:
                        self.result_table.setSpan(lvl, n_row_cols + c_idx, rspan, 1)
                    for rr in range(lvl, r_end):
                        placed.add((rr, c_idx))
                    cell_meta[(lvl, n_row_cols + c_idx)] = {
                        "rspan": rspan,
                        "cspan": 1,
                        "axis": "col",
                        "kind": "empty",
                        "node_id": "",
                        "draggable": False,
                    }
                    c_idx += 1
                    continue

                # Merge identical consecutive prefix across columns at this header level
                prefix = col_tuples[c_idx][: lvl + 1]
                span_end = c_idx + 1
                while span_end < n_data_cols and col_tuples[span_end][: lvl + 1] == prefix:
                    span_end += 1
                cspan = span_end - c_idx
                it = QTableWidgetItem(seg["text"])
                it.setFont(bold_font)
                it.setBackground(hdr_bg)
                it.setForeground(hdr_fg)
                align = Qt.AlignmentFlag.AlignHCenter if cspan > 1 else Qt.AlignmentFlag.AlignRight
                it.setTextAlignment(align | Qt.AlignmentFlag.AlignBottom)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.result_table.setItem(lvl, n_row_cols + c_idx, it)
                if cspan > 1:
                    self.result_table.setSpan(lvl, n_row_cols + c_idx, 1, cspan)
                for cc in range(c_idx, span_end):
                    placed.add((lvl, cc))
                cell_meta[(lvl, n_row_cols + c_idx)] = {
                    "rspan": 1,
                    "cspan": cspan,
                    "axis": "col",
                    "kind": seg.get("kind", "col"),
                    "name": seg.get("raw_name", seg["text"]),
                    "node_id": seg.get("node_id", ""),
                    "draggable": bool(seg.get("draggable", False)),
                }
                c_idx = span_end

        # 4. Data & All rows (regular non-bold font, pure #ffffff bg, NO zebra striping, NO tinted All)
        prev_keys: tuple[str, ...] | None = None
        for r_idx, rs in enumerate(row_specs):
            tbl_row = n_hdr_rows + r_idx
            cur_keys = rs["keys"]
            is_all = bool(rs.get("is_all", False))
            for c in range(n_row_cols):
                if is_all:
                    txt = cur_keys[c] if c < len(cur_keys) else "All"
                else:
                    is_outer = c < n_row_cols - 1
                    if is_outer and prev_keys is not None and cur_keys[: c + 1] == prev_keys[: c + 1]:
                        txt = ""
                    else:
                        txt = cur_keys[c] if c < len(cur_keys) else ""
                it = QTableWidgetItem(txt)
                it.setFont(reg_font)
                it.setBackground(data_bg)
                it.setForeground(data_fg)
                it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.result_table.setItem(tbl_row, c, it)
                cell_meta[(tbl_row, c)] = {
                    "rspan": 1,
                    "cspan": 1,
                    "axis": "row",
                    "kind": "all" if is_all else "row_val",
                    "name": "All" if is_all else (row_group_cols[c] if c < len(row_group_cols) else ""),
                    "node_id": rs.get("node_id", "") if is_all else (row_node_ids[c] if c < len(row_node_ids) else ""),
                    "draggable": bool(rs.get("node_id", "")) if is_all else False,
                }
            prev_keys = None if is_all else cur_keys

            row_vals = data_matrix[r_idx]
            for c_idx, val in enumerate(row_vals):
                stat_lbl = str(rs.get("stat") or col_leaves[c_idx].get("stat") or "N")
                txt = self._format_cell_value(val, stat_lbl)
                it = QTableWidgetItem(txt)
                it.setFont(reg_font)
                it.setBackground(data_bg)
                it.setForeground(data_fg)
                it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.result_table.setItem(tbl_row, n_row_cols + c_idx, it)

        # Crisp JMP column widths & row heights
        fm_bold = QFontMetrics(bold_font)
        fm_reg = QFontMetrics(reg_font)
        for c in range(total_cols):
            max_w = 50
            for r in range(total_rows):
                it = self.result_table.item(r, c)
                if it is None or not it.text():
                    continue
                if self.result_table.columnSpan(r, c) > 1:
                    continue
                fm = fm_bold if it.font().bold() else fm_reg
                max_w = max(max_w, fm.horizontalAdvance(it.text()) + 12)
            self.result_table.setColumnWidth(c, max_w)
        # Ensure spanning column headers fit comfortably
        for r in range(n_hdr_rows):
            for c in range(total_cols):
                cs = self.result_table.columnSpan(r, c)
                if cs > 1:
                    it = self.result_table.item(r, c)
                    if it and it.text():
                        needed = fm_bold.horizontalAdvance(it.text()) + 12
                        cur_sum = sum(self.result_table.columnWidth(c + k) for k in range(cs))
                        if needed > cur_sum:
                            extra = math.ceil((needed - cur_sum) / cs)
                            for k in range(cs):
                                self.result_table.setColumnWidth(c + k, self.result_table.columnWidth(c + k) + extra)

        for r in range(total_rows):
            h = 18 if r < n_hdr_rows else 16
            self.result_table.setRowHeight(r, h)

        self.result_table.set_render_meta(
            border_meta={
                "n_hdr_rows": n_hdr_rows,
                "n_row_cols": n_row_cols,
                "n_data_cols": n_data_cols,
                "has_all_row": has_all_row,
            },
            cell_meta=cell_meta,
        )

    # ── Export & High-DPI Rendering ───────────────────────────────────────
    def _export_to_file(self, out_path: str | Path | None = None) -> bool:
        """Export the Tabulate table to .xlsx (with merged multi-level headers) or .csv."""
        if out_path is None:
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "Export Tabulate Table",
                f"{self._model.name}_Tabulate.xlsx",
                "Excel Workbook (*.xlsx);;CSV File (*.csv)",
            )
            if not path_str:
                return False
            target = Path(path_str)
        else:
            target = Path(out_path)

        try:
            if target.suffix.lower() == ".csv":
                self._current_df.to_csv(target, index=False, encoding="utf-8-sig")
                return True

            if target.suffix.lower() != ".xlsx":
                target = target.with_suffix(".xlsx")

            meta = self._last_pivot_meta
            if not meta:
                self._current_df.to_excel(target, index=False)
                return True
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Could not export Tabulate table:\n{exc}")
            return False

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Tabulate"

        thin = Side(style="thin", color="787876")
        cell_border = Border(left=thin, right=thin, top=thin, bottom=thin)
        hdr_fill = PatternFill(start_color="F7F8F3", end_color="F7F8F3", fill_type="solid")
        data_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
        bold_font = Font(bold=True, color="111111")
        data_font = Font(color="111111")

        rows = self.result_table.rowCount()
        cols = self.result_table.columnCount()
        n_hdr_rows = int(meta["n_hdr_rows"])
        covered: set[tuple[int, int]] = set()
        for r in range(rows):
            for c in range(cols):
                if (r, c) in covered:
                    continue
                rspan = max(1, int(self.result_table.rowSpan(r, c)))
                cspan = max(1, int(self.result_table.columnSpan(r, c)))
                for dr in range(rspan):
                    for dc in range(cspan):
                        if dr != 0 or dc != 0:
                            covered.add((r + dr, c + dc))
                item = self.result_table.item(r, c)
                txt = item.text() if item is not None else ""
                is_hdr = r < n_hdr_rows
                cell = ws.cell(row=r + 1, column=c + 1)
                if not is_hdr and txt:
                    try:
                        if txt.endswith("%"):
                            cell.value = float(txt[:-1]) / 100.0
                            cell.number_format = "0.00%"
                        elif "." in txt:
                            cell.value = float(txt)
                        else:
                            cell.value = int(txt)
                    except ValueError:
                        cell.value = txt
                else:
                    cell.value = txt
                cell.font = bold_font if is_hdr else data_font
                cell.fill = hdr_fill if is_hdr else data_fill
                cell.border = cell_border
                align = int(item.textAlignment()) if item is not None else int(Qt.AlignmentFlag.AlignLeft)
                h_al = "right" if (align & int(Qt.AlignmentFlag.AlignRight)) else ("center" if (align & int(Qt.AlignmentFlag.AlignHCenter)) else "left")
                v_al = "bottom" if is_hdr else "center"
                cell.alignment = Alignment(horizontal=h_al, vertical=v_al)
                if rspan > 1 or cspan > 1:
                    ws.merge_cells(start_row=r + 1, start_column=c + 1, end_row=r + rspan, end_column=c + cspan)

        for col_idx in range(1, cols + 1):
            max_len = 8
            for row_idx in range(1, ws.max_row + 1):
                val = ws.cell(row=row_idx, column=col_idx).value
                if val is not None:
                    max_len = max(max_len, len(str(val)) + 3)
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len, 40)

        try:
            wb.save(target)
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Could not save Excel file:\n{exc}")
            return False
        return True

    def get_table_dataframe(self) -> pd.DataFrame:
        return self._current_df.copy()

    def export_table_dataframe(self) -> pd.DataFrame:
        return self.get_table_dataframe()

    def get_table_export_grid(self) -> dict[str, Any] | None:
        """Extract exact unclipped table cells, merged spans, and styles for PPTX/PDF/image export."""
        rows = self.result_table.rowCount()
        cols = self.result_table.columnCount()
        if rows == 0 or cols == 0 or self._right_stack.currentIndex() == 0:
            return None

        covered: set[tuple[int, int]] = set()
        cells: list[dict[str, Any]] = []
        meta = getattr(self, "_last_pivot_meta", None)
        n_hdr_rows = int(meta.get("n_hdr_rows", 1)) if isinstance(meta, dict) else 1
        has_all_row = bool(isinstance(meta, dict) and meta.get("has_all_row", False))

        for r in range(rows):
            for c in range(cols):
                if (r, c) in covered:
                    continue
                rspan = max(1, int(self.result_table.rowSpan(r, c)))
                cspan = max(1, int(self.result_table.columnSpan(r, c)))
                for dr in range(rspan):
                    for dc in range(cspan):
                        if dr != 0 or dc != 0:
                            covered.add((r + dr, c + dc))
                item = self.result_table.item(r, c)
                txt = item.text() if item is not None else ""
                is_bold = bool(item.font().bold()) if item is not None else (r < n_hdr_rows)
                align_flags = int(item.textAlignment()) if item is not None else int(Qt.AlignmentFlag.AlignCenter)
                if align_flags & int(Qt.AlignmentFlag.AlignRight):
                    h_align = "right"
                elif align_flags & int(Qt.AlignmentFlag.AlignLeft):
                    h_align = "left"
                else:
                    h_align = "center"
                is_header = r < n_hdr_rows
                is_total = has_all_row and (r == rows - 1)
                bg_hex = "#f7f8f3" if is_header else "#ffffff"
                cells.append(
                    {
                        "r": r,
                        "c": c,
                        "rspan": rspan,
                        "cspan": cspan,
                        "text": txt,
                        "bold": is_bold,
                        "h_align": h_align,
                        "is_header": is_header,
                        "is_total": is_total,
                        "bg": bg_hex,
                    }
                )

        return {
            "title": f"{self._model.name} — Tabulate Summary",
            "rows": rows,
            "cols": cols,
            "n_hdr_rows": n_hdr_rows,
            "has_all_row": has_all_row,
            "cells": cells,
        }

    def render_table_pixmap(self, dpr: float = 2.0) -> QPixmap:
        """Render the complete Tabulate grid via QPainter matching exact JMP border topology."""
        grid = self.get_table_export_grid()
        if not grid:
            return QPixmap()

        rows = grid["rows"]
        cols = grid["cols"]
        n_hdr = max(1, int(grid["n_hdr_rows"]))
        cells = grid["cells"]

        base_font = QFont(self.font())
        base_font.setPointSizeF(11.0)
        bold_font = QFont(base_font)
        bold_font.setBold(True)
        fm_reg = QFontMetrics(base_font)
        fm_bold = QFontMetrics(bold_font)

        col_widths = [64.0] * cols
        for cell in cells:
            txt = str(cell["text"] or "")
            if not txt:
                continue
            fm = fm_bold if cell["bold"] else fm_reg
            lines = txt.splitlines() or [txt]
            needed = max(fm.horizontalAdvance(ln) for ln in lines) + 22.0
            c0 = cell["c"]
            cspan = cell["cspan"]
            if cspan == 1:
                col_widths[c0] = max(col_widths[c0], needed)
            else:
                cur_sum = sum(col_widths[c0 : c0 + cspan])
                if needed > cur_sum:
                    extra = (needed - cur_sum) / cspan
                    for ci in range(c0, c0 + cspan):
                        col_widths[ci] += extra

        row_heights = [20.0] * rows
        for cell in cells:
            txt = str(cell["text"] or "")
            n_lines = max(1, len(txt.splitlines()))
            fm = fm_bold if cell["bold"] else fm_reg
            needed_h = n_lines * (fm.height() + 2.0) + 6.0
            r0 = cell["r"]
            rspan = cell["rspan"]
            if rspan == 1:
                row_heights[r0] = max(row_heights[r0], needed_h)
            else:
                cur_h = sum(row_heights[r0 : r0 + rspan])
                if needed_h > cur_h:
                    extra = (needed_h - cur_h) / rspan
                    for ri in range(r0, r0 + rspan):
                        row_heights[ri] += extra

        pad = 10.0
        total_w = int(math.ceil(sum(col_widths) + 2 * pad))
        total_h = int(math.ceil(sum(row_heights) + 2 * pad))

        pix = QPixmap(int(total_w * dpr), int(total_h * dpr))
        pix.setDevicePixelRatio(dpr)
        pix.fill(QColor("#f7f8f3"))

        col_x = [pad]
        for w in col_widths:
            col_x.append(col_x[-1] + w)
        row_y = [pad]
        for h in row_heights:
            row_y.append(row_y[-1] + h)

        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        text_pen = QPen(QColor("#111111"))
        for cell in cells:
            r0, c0 = cell["r"], cell["c"]
            r1 = r0 + cell["rspan"]
            c1 = c0 + cell["cspan"]
            rect = QRectF(col_x[c0], row_y[r0], col_x[c1] - col_x[c0], row_y[r1] - row_y[r0])
            painter.fillRect(rect, QColor(cell["bg"]))
            txt = str(cell["text"] or "")
            if txt:
                painter.setFont(bold_font if cell["bold"] else base_font)
                painter.setPen(text_pen)
                if cell["h_align"] == "right":
                    qt_align = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                elif cell["h_align"] == "left":
                    qt_align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                else:
                    qt_align = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter
                painter.drawText(rect.adjusted(6.0, 1.0, -6.0, -1.0), qt_align, txt)

        # Borders matching exact Tabulate topology
        hdr_pen = QPen(QColor("#222220"), 1.0)
        body_pen = QPen(QColor("#787876"), 1.0)
        upper_rows = max(0, n_hdr - 1)
        if upper_rows > 0:
            painter.setPen(hdr_pen)
            painter.drawLine(int(col_x[0]), int(row_y[0]), int(col_x[cols]), int(row_y[0]))
            painter.drawLine(int(col_x[0]), int(row_y[0]), int(col_x[0]), int(row_y[upper_rows]))
            painter.drawLine(int(col_x[cols]), int(row_y[0]), int(col_x[cols]), int(row_y[upper_rows]))
            for cell in cells:
                r0, c0 = cell["r"], cell["c"]
                if r0 >= upper_rows:
                    continue
                r1 = min(r0 + cell["rspan"], upper_rows)
                c1 = min(c0 + cell["cspan"], cols)
                if c1 < cols:
                    painter.drawLine(int(col_x[c1]), int(row_y[r0]), int(col_x[c1]), int(row_y[r1]))
                if r1 < upper_rows:
                    painter.drawLine(int(col_x[c0]), int(row_y[r1]), int(col_x[c1]), int(row_y[r1]))
            painter.drawLine(int(col_x[0]), int(row_y[upper_rows]), int(col_x[cols]), int(row_y[upper_rows]))
        else:
            painter.setPen(body_pen)
            painter.drawLine(int(col_x[0]), int(row_y[0]), int(col_x[cols]), int(row_y[0]))

        painter.setPen(body_pen)
        lbl_r = n_hdr - 1
        painter.drawLine(int(col_x[0]), int(row_y[lbl_r]), int(col_x[0]), int(row_y[rows]))
        for c in range(1, cols):
            painter.drawLine(int(col_x[c]), int(row_y[lbl_r]), int(col_x[c]), int(row_y[rows]))
        painter.drawLine(int(col_x[0]), int(row_y[lbl_r + 1]), int(col_x[cols]), int(row_y[lbl_r + 1]))
        painter.drawLine(int(col_x[0]), int(row_y[rows]), int(col_x[cols]), int(row_y[rows]))
        painter.end()
        return pix

    def _copy_table_image(self) -> None:
        pix = self.render_table_pixmap()
        if pix.isNull():
            self.statusBar().showMessage("No Tabulate table to copy.", 4000)
            return
        QApplication.clipboard().setPixmap(pix)
        self.statusBar().showMessage("Copied Tabulate table image to clipboard.", 4000)

    def _export_table(self) -> bool:
        return self._export_to_file()

    def _apply_language(self, lang: str | None = None) -> None:
        from i18n import tr as _tr
        if lang:
            self._lang = str(lang)
        L = self._lang
        self.setWindowTitle(f"{self._model.name} - {_tr('tab_title', L)}")
        if hasattr(self, "_lbl_tab_title"):
            self._lbl_tab_title.setText(_tr("tab_title", L))
        if hasattr(self, "cmb_mode") and self.cmb_mode.count() >= 1:
            self.cmb_mode.setItemText(0, _tr("tab_interactive", L))
        if hasattr(self, "_lbl_instr"):
            self._lbl_instr.setText(_tr("tab_instr_pop" if self._is_populated() else "tab_instr", L))
        if hasattr(self, "btn_recall"):
            self.btn_recall.setText(_tr("gb_undo", L) if self._is_populated() else _tr("tab_recall", L))
        if hasattr(self, "col_drop_zone"):
            self.col_drop_zone.set_placeholder(_tr("tab_drop_cols", L))
        if hasattr(self, "row_drop_zone"):
            self.row_drop_zone.set_placeholder(_tr("tab_drop_rows", L))
        if hasattr(self, "_live_col_drop_zone"):
            self._live_col_drop_zone.set_placeholder(_tr("tab_drop_cols", L))
        if hasattr(self, "_live_row_drop_zone"):
            self._live_row_drop_zone.set_placeholder(_tr("tab_drop_rows", L))
        if hasattr(self, "_lbl_res_empty"):
            self._lbl_res_empty.setText(_tr("tab_res_cells", L))
        if hasattr(self, "_act_menu_start_over"):
            self._act_menu_start_over.setText(_tr("tab_start_over", L))
        if hasattr(self, "_act_menu_toggle_ctrl") and hasattr(self, "sidebar"):
            self._act_menu_toggle_ctrl.setText(
                _tr("tab_show_controls", L) if not self.sidebar.isVisible() else _tr("tab_hide_controls", L)
            )
        if hasattr(self, "btn_start_over"):
            self.btn_start_over.setText(_tr("tab_start_over", L))
        if hasattr(self, "btn_show_controls"):
            self.btn_show_controls.setText(_tr("tab_show_controls", L))
        if hasattr(self, "btn_done"):
            txt = _tr("tab_show_controls", L) if getattr(self, "_done_mode", False) else _tr("tab_done", L)
            self.btn_done.setText(txt)
        if hasattr(self, "lbl_columns_hdr"):
            self.lbl_columns_hdr.setText(_tr("tab_cols_hdr", L, n=len(self._model.df.columns)))
        if hasattr(self, "ed_search"):
            self.ed_search.setPlaceholderText(_tr("tab_search_ph", L))
        if hasattr(self, "_role_labels"):
            for k, tkey in (("Freq", "tab_role_freq"), ("Weight", "tab_role_weight"), ("Page Column", "tab_role_page")):
                if k in self._role_labels:
                    self._role_labels[k].setText(_tr(tkey, L))
        if hasattr(self, "chk_include_missing"):
            self.chk_include_missing.setText(_tr("tab_chk_inc_miss", L))
        if hasattr(self, "chk_order_by_count"):
            self.chk_order_by_count.setText(_tr("tab_chk_ord_cnt", L))
        if hasattr(self, "chk_add_agg_stats"):
            self.chk_add_agg_stats.setText(_tr("tab_add_agg", L))
        if hasattr(self, "btn_default_stats"):
            self.btn_default_stats.setText(_tr("tab_default_stats", L))
        if hasattr(self, "btn_change_format"):
            self.btn_change_format.setText(_tr("tab_change_fmt", L))
        if hasattr(self, "_lbl_page_name"):
            self._lbl_page_name.setText(_tr("tab_lbl_page", L))

    def _disconnect_signals(self) -> None:
        for sig, slot in (
            (get_theme_bus().themeChanged, self._theme_slot),
            (get_language_bus().languageChanged, self._lang_slot),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        for sig, slot in (
            (self._model.dataChanged, self._populate_columns),
            (self._model.dataChanged, self._recompute_table),
            (self._model.specsChanged, self._recompute_table),
            (self._model.rowStatesChanged, self._recompute_table),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass

    def closeEvent(self, event) -> None:  # noqa: N802
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or getattr(self, "_suppress_close_prompt", False):
            self._disconnect_signals()
            event.accept()
            return
        msg = QMessageBox(self)
        msg.setWindowTitle("Save Tabulate Results?")
        msg.setText("Do you want to save the Tabulate table before closing?")
        btn_save = msg.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        btn_dont = msg.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_save)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked == btn_save:
            if self._export_to_file():
                self._disconnect_signals()
                event.accept()
            else:
                event.ignore()
        elif clicked == btn_dont:
            self._disconnect_signals()
            event.accept()
        elif clicked == btn_cancel:
            event.ignore()
        else:
            event.ignore()

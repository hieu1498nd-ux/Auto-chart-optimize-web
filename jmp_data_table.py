"""JMP-style Data Table window with virtualized QTableView, live row/column sidebars, and JMP toolbar."""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QItemSelection,
    QItemSelectionModel,
    QItemSelectionRange,
    QModelIndex,
    QObject,
    QSize,
    Qt,
)
from PySide6.QtGui import QAction, QBrush, QCloseEvent, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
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
    QStatusBar,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core import data_ops
from core.columnar_table import ColumnarTable, ModelingType
from i18n import DEFAULT_LANGUAGE, tr
from insight_raw_reader import fast_read_excel
from jmp_icons import make_datatable_toolbar_icon
from jmp_models import JMPDataTableModel, _extract_spec_bounds
from jmp_stack_dialog import JMPStackDialog, make_column_type_icon
from rendering.throttle import Debouncer
from ui_shared import (
    apply_app_theme,
    disable_wheel_on_combos,
    fit_window_to_screen,
    get_current_theme,
    get_language_bus,
    get_theme_bus,
    set_app_theme,
)
from version import APP_DISPLAY_TITLE


class _VirtualDataFrameModel(QAbstractTableModel):
    """High-performance virtualized table model backed by JMPDataTableModel."""

    def __init__(self, data_model: JMPDataTableModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._data_model = data_model
        self._icon_numeric = make_column_type_icon("Numeric")
        self._icon_char = make_column_type_icon("Character")

        self._col_names: list[str] = []
        self._col_arrays: list[np.ndarray] = []
        self._col_is_numeric: list[bool] = []
        self._spec_bounds: list[tuple[float | None, float | None]] = []
        self._visible_rows: np.ndarray = np.arange(len(data_model.df), dtype=np.int64)

        # Active filter state
        self._filter_col: str = ""
        self._filter_text: str = ""
        self._filter_fail_only: bool = False

        # Cached fonts & brushes to avoid per-cell allocations during fast scroll
        self._strike_font = QFont()
        self._strike_font.setStrikeOut(True)
        self._muted_fg = QBrush(QColor("#94a3b8"))
        self._fail_fg = QBrush(QColor("#dc2626"))
        self._excl_bg_light = QBrush(QColor("#f1f5f9"))
        self._excl_bg_dark = QBrush(QColor("#1e293b"))
        self._fail_bg_light = QBrush(QColor(254, 226, 226))
        self._fail_bg_dark = QBrush(QColor(127, 29, 29, 95))

        self.reload_from_model()

    def reload_from_model(self) -> None:
        """Refresh cached column arrays and apply current filter."""
        self.beginResetModel()
        df = self._data_model.df
        tbl = self._data_model.table
        col_names = [str(c) for c in df.columns]
        if tbl.n_rows != len(df) or tbl.columns != col_names:
            self._data_model.sync_table_from_df()
            tbl = self._data_model.table
        self._col_names = col_names
        self._col_arrays = [
            tbl.get_array(c) if c in tbl else df[c].to_numpy(copy=False)
            for c in self._col_names
        ]
        self._col_is_numeric = [
            self._data_model.column_types.get(c, "Character") == "Numeric"
            for c in self._col_names
        ]
        self._refresh_spec_bounds()
        self._recompute_visible_rows()
        self.endResetModel()

    def refresh_specs(self) -> None:
        """Re-cache spec bounds and trigger repaint."""
        self._refresh_spec_bounds()
        if self._filter_fail_only:
            self.apply_filter(self._filter_col, self._filter_text, self._filter_fail_only)
        elif self.rowCount() > 0 and self.columnCount() > 0:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
                [Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ForegroundRole],
            )

    def refresh_row_states(self) -> None:
        """Repaint rows when excluded/hidden/labeled states change."""
        if self.rowCount() > 0 and self.columnCount() > 0:
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
                [Qt.ItemDataRole.BackgroundRole, Qt.ItemDataRole.ForegroundRole, Qt.ItemDataRole.FontRole],
            )
            self.headerDataChanged.emit(Qt.Orientation.Vertical, 0, self.rowCount() - 1)

    def _refresh_spec_bounds(self) -> None:
        bounds: list[tuple[float | None, float | None]] = []
        for c in self._col_names:
            lsl, _, usl = _extract_spec_bounds(self._data_model.specs_by_col.get(c))
            bounds.append((lsl, usl))
        self._spec_bounds = bounds

    def apply_filter(self, col_name: str, text: str, fail_only: bool) -> None:
        """Filter visible rows using vectorized pandas/numpy operations."""
        self.beginResetModel()
        self._filter_col = col_name
        self._filter_text = text.strip()
        self._filter_fail_only = fail_only
        self._recompute_visible_rows()
        self.endResetModel()

    def _recompute_visible_rows(self) -> None:
        df = self._data_model.df
        n_rows = len(df)
        if n_rows == 0:
            self._visible_rows = np.empty(0, dtype=np.int64)
            return

        mask = np.ones(n_rows, dtype=bool)
        if self._filter_fail_only:
            cols = [self._filter_col] if self._filter_col and self._filter_col in df.columns else None
            mask &= self._data_model.compute_fail_mask(cols)

        if self._filter_text:
            needle = self._filter_text.lower()

            def _col_contains_mask(series: pd.Series) -> np.ndarray:
                if isinstance(series.dtype, pd.CategoricalDtype):
                    cats = series.cat.categories
                    matched_codes = np.array(
                        [i for i, c in enumerate(cats) if needle in str(c).lower()],
                        dtype=np.int64,
                    )
                    if matched_codes.size == 0:
                        return np.zeros(n_rows, dtype=bool)
                    return np.isin(series.cat.codes.to_numpy(copy=False), matched_codes)
                return series.astype(str).str.lower().str.contains(needle, regex=False, na=False).to_numpy()

            if self._filter_col and self._filter_col in df.columns:
                mask &= _col_contains_mask(df[self._filter_col])
            else:
                text_mask = np.zeros(n_rows, dtype=bool)
                for col_i in range(len(df.columns)):
                    text_mask |= _col_contains_mask(df.iloc[:, col_i])
                mask &= text_mask

        self._visible_rows = np.flatnonzero(mask)

    def source_row(self, visual_row: int) -> int:
        return int(self._visible_rows[visual_row])

    def visual_row(self, source_row: int) -> int | None:
        if self._visible_rows.size == 0:
            return None
        pos = int(np.searchsorted(self._visible_rows, source_row))
        if pos < len(self._visible_rows) and int(self._visible_rows[pos]) == source_row:
            return pos
        return None

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return int(len(self._visible_rows))

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._col_names)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal:
            if not (0 <= section < len(self._col_names)):
                return None
            if role == Qt.ItemDataRole.DisplayRole:
                return self._data_model.display_column_name(self._col_names[section])
            if role == Qt.ItemDataRole.DecorationRole:
                return self._icon_numeric if self._col_is_numeric[section] else self._icon_char
            if role == Qt.ItemDataRole.ToolTipRole:
                ctype = "Numeric" if self._col_is_numeric[section] else "Character"
                lsl, usl = self._spec_bounds[section]
                spec_str = ""
                if lsl is not None or usl is not None:
                    spec_str = f"\nLSL={lsl}, USL={usl}"
                disp = self._data_model.display_column_name(self._col_names[section])
                return f"{disp} ({ctype}){spec_str}"
            return None

        if orientation == Qt.Orientation.Vertical:
            if not (0 <= section < len(self._visible_rows)):
                return None
            src_row = int(self._visible_rows[section])
            rs_flags = int(self._data_model.row_state.flags[src_row]) if src_row < len(self._data_model.row_state) else 0
            is_excl = bool(rs_flags & 2)
            is_hid = bool(rs_flags & 4)
            is_lbl = bool(rs_flags & 8)
            if role == Qt.ItemDataRole.DisplayRole:
                prefix = ("⊘ " if is_excl else "") + ("◌ " if is_hid else "") + ("⚑ " if is_lbl else "")
                return f"{prefix}{src_row + 1}"
            if role == Qt.ItemDataRole.ForegroundRole and (is_excl or is_hid):
                return self._muted_fg
            return None
        return None

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None
        v_row = index.row()
        col = index.column()
        if not (0 <= v_row < len(self._visible_rows)) or not (0 <= col < len(self._col_arrays)):
            return None

        src_row = int(self._visible_rows[v_row])
        val = self._col_arrays[col][src_row]

        if role == Qt.ItemDataRole.DisplayRole:
            if val is None or (isinstance(val, float) and np.isnan(val)):
                return ""
            try:
                if pd.isna(val):
                    return ""
            except (TypeError, ValueError):
                pass
            if isinstance(val, (float, np.floating)):
                return f"{float(val):.6g}"
            return str(val)

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if self._col_is_numeric[col]:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        rs_flags = int(self._data_model.row_state.flags[src_row]) if src_row < len(self._data_model.row_state) else 0
        is_excluded = bool(rs_flags & 2)
        if role == Qt.ItemDataRole.FontRole and is_excluded:
            return self._strike_font

        if role == Qt.ItemDataRole.ForegroundRole:
            if is_excluded:
                return self._muted_fg
            lsl, usl = self._spec_bounds[col]
            if (lsl is not None or usl is not None) and self._is_out_of_spec(val, lsl, usl):
                return self._fail_fg
            return None

        if role == Qt.ItemDataRole.BackgroundRole:
            if is_excluded:
                return self._excl_bg_dark if get_current_theme() == "dark" else self._excl_bg_light
            lsl, usl = self._spec_bounds[col]
            if (lsl is not None or usl is not None) and self._is_out_of_spec(val, lsl, usl):
                return self._fail_bg_dark if get_current_theme() == "dark" else self._fail_bg_light
            return None

        return None

    @staticmethod
    def _is_out_of_spec(val: Any, lsl: float | None, usl: float | None) -> bool:
        try:
            fval = float(val)
        except (TypeError, ValueError):
            return False
        if np.isnan(fval):
            return False
        if lsl is not None and fval < lsl:
            return True
        if usl is not None and fval > usl:
            return True
        return False


class SpecLimitsDialog(QDialog):
    """Dialog to view and edit per-column LSL / Target / USL spec limits."""

    def __init__(self, model: JMPDataTableModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model = model
        self.setWindowTitle("Spec Limits")
        self.resize(680, 440)
        self._build_ui()
        self._populate()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        info = QLabel(
            "Edit LSL, Target, and USL for numeric columns (supports Ctrl/Cmd+C and Ctrl/Cmd+V). "
            "Leave blank to clear a bound."
        )
        info.setObjectName("mutedLabel")
        info.setWordWrap(True)
        lay.addWidget(info)

        # Excel-style header filter bar
        filter_bar = QHBoxLayout()
        filter_bar.setContentsMargins(0, 0, 0, 0)
        filter_bar.setSpacing(6)

        self.edit_search = QLineEdit()
        self.edit_search.setPlaceholderText("Search columns...")
        self.edit_search.setClearButtonEnabled(True)
        self.edit_search.textChanged.connect(self._apply_filter)
        filter_bar.addWidget(self.edit_search, 1)

        self.combo_filter = QComboBox()
        self.combo_filter.addItems(["All", "Missing Spec", "Has Spec"])
        self.combo_filter.currentIndexChanged.connect(self._apply_filter)
        filter_bar.addWidget(self.combo_filter)

        self.btn_spec_from_image = QPushButton("Spec from Image")
        self.btn_spec_from_image.clicked.connect(self._on_spec_from_image)
        filter_bar.addWidget(self.btn_spec_from_image)

        lay.addLayout(filter_bar)

        # Quick Apply to Filtered bar
        quick_bar = QHBoxLayout()
        quick_bar.setContentsMargins(0, 0, 0, 0)
        quick_bar.setSpacing(6)

        self.edit_quick_lsl = QLineEdit()
        self.edit_quick_lsl.setPlaceholderText("LSL")
        self.edit_quick_lsl.setFixedWidth(90)
        quick_bar.addWidget(self.edit_quick_lsl)

        self.edit_quick_target = QLineEdit()
        self.edit_quick_target.setPlaceholderText("Target")
        self.edit_quick_target.setFixedWidth(90)
        quick_bar.addWidget(self.edit_quick_target)

        self.edit_quick_usl = QLineEdit()
        self.edit_quick_usl.setPlaceholderText("USL")
        self.edit_quick_usl.setFixedWidth(90)
        quick_bar.addWidget(self.edit_quick_usl)

        self.btn_apply_filtered = QPushButton("Apply to Filtered")
        self.btn_apply_filtered.setToolTip("Apply non-blank LSL / Target / USL values to all visible rows")
        self.btn_apply_filtered.clicked.connect(self._apply_to_filtered)
        quick_bar.addWidget(self.btn_apply_filtered)
        quick_bar.addStretch(1)

        lay.addLayout(quick_bar)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["Column", "LSL", "Target", "USL", "Current Fail"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 5):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.installEventFilter(self)
        lay.addWidget(self.table, 1)

        self._copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.table)
        self._copy_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._copy_shortcut.activated.connect(self.copy_selection)

        self._paste_shortcut = QShortcut(QKeySequence.StandardKey.Paste, self.table)
        self._paste_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._paste_shortcut.activated.connect(self.paste_selection)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._on_save)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _on_spec_from_image(self) -> None:
        from spec_ocr import SpecOCRDialog, expand_spec_rows_to_dict

        # Support BOTH wide tables (column names) AND stacked tables (Label / Label 2 categories + existing specs)
        known_codes: list[str] = [str(c) for c in self._model.df.columns]
        for c in self._model.df.columns:
            cs = str(c)
            if cs.lower().startswith("label") and self._model.column_types.get(cs) != "Numeric":
                s = self._model.df[c]
                if isinstance(s.dtype, pd.CategoricalDtype):
                    known_codes.extend(str(v) for v in s.cat.categories)
                elif s.nunique(dropna=True) <= 500:
                    known_codes.extend(str(v) for v in s.dropna().unique().tolist())
        known_codes.extend(str(k) for k in self._model.specs_by_col.keys())
        known_codes = list(dict.fromkeys(known_codes))

        dlg = SpecOCRDialog(parent=self, known_codes=known_codes)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.parsed_rows:
            expanded = expand_spec_rows_to_dict(dlg.parsed_rows, known_codes)
            if expanded:
                # Apply edits directly to dialog table ONLY — commit to model only on OK (Cancel discards cleanly!)
                row_by_col: dict[str, int] = {}
                for r in range(self.table.rowCount()):
                    it0 = self.table.item(r, 0)
                    if it0 is not None:
                        row_by_col[it0.text()] = r
                for col, spec_d in expanded.items():
                    r = row_by_col.get(col)
                    if r is None:
                        r = self.table.rowCount()
                        self.table.insertRow(r)
                        nm = QTableWidgetItem(col)
                        nm.setFlags(nm.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        self.table.setItem(r, 0, nm)
                        fi = QTableWidgetItem("0")
                        fi.setFlags(fi.flags() & ~Qt.ItemFlag.ItemIsEditable)
                        fi.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        self.table.setItem(r, 4, fi)
                        row_by_col[col] = r
                    for idx_c, key in ((1, "LSL"), (2, "Target"), (3, "USL")):
                        val = spec_d.get(key)
                        txt = "" if val is None else f"{val:g}"
                        it = self.table.item(r, idx_c)
                        if it is None:
                            self.table.setItem(r, idx_c, QTableWidgetItem(txt))
                        else:
                            it.setText(txt)
                self._apply_filter()

    def _populate(self) -> None:
        cols = list(
            dict.fromkeys(
                self._model.numeric_columns() + list(self._model.specs_by_col.keys())
            )
        )
        fail_df = self._model.fail_summary_df()
        fail_map: dict[str, int] = {}
        if not fail_df.empty:
            for _, row in fail_df.iterrows():
                fail_map[str(row["Column"])] = int(row["Fail Total"])

        self.table.setRowCount(len(cols))
        for r, col in enumerate(cols):
            name_item = QTableWidgetItem(col)
            name_item.setFlags(name_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(r, 0, name_item)

            lsl, target, usl = _extract_spec_bounds(self._model.specs_by_col.get(col))
            for idx, val in enumerate((lsl, target, usl), start=1):
                txt = "" if val is None else f"{val:g}"
                self.table.setItem(r, idx, QTableWidgetItem(txt))

            fail_item = QTableWidgetItem(str(fail_map.get(col, 0)))
            fail_item.setFlags(fail_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            fail_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(r, 4, fail_item)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.table and event.type() == QEvent.Type.KeyPress:
            if event.matches(QKeySequence.StandardKey.Copy):
                self.copy_selection()
                return True
            if event.matches(QKeySequence.StandardKey.Paste):
                self.paste_selection()
                return True
        return super().eventFilter(watched, event)

    def _apply_filter(self) -> None:
        query = self.edit_search.text().strip().lower()
        mode = self.combo_filter.currentText()
        for r in range(self.table.rowCount()):
            col_item = self.table.item(r, 0)
            col_name = col_item.text() if col_item is not None else ""
            has_spec = any(
                (self.table.item(r, c).text().strip() if self.table.item(r, c) is not None else "") != ""
                for c in (1, 2, 3)
            )
            match_search = not query or query in col_name.lower()
            if mode == "Missing Spec":
                match_mode = not has_spec
            elif mode == "Has Spec":
                match_mode = has_spec
            else:
                match_mode = True
            self.table.setRowHidden(r, not (match_search and match_mode))

    def _apply_to_filtered(self) -> None:
        updates: dict[int, str] = {}
        for col_idx, edit in (
            (1, self.edit_quick_lsl),
            (2, self.edit_quick_target),
            (3, self.edit_quick_usl),
        ):
            raw = edit.text().strip()
            if not raw:
                continue
            try:
                val = self._parse_float(raw)
            except ValueError:
                QMessageBox.warning(self, "Spec Limits", f"Invalid numeric value: '{raw}'.")
                return
            updates[col_idx] = "" if val is None else f"{val:g}"

        if not updates:
            return

        for r in range(self.table.rowCount()):
            if self.table.isRowHidden(r):
                continue
            for col_idx, txt in updates.items():
                item = self.table.item(r, col_idx)
                if item is None:
                    item = QTableWidgetItem(txt)
                    self.table.setItem(r, col_idx, item)
                else:
                    item.setText(txt)
        self._apply_filter()

    def copy_selection(self) -> None:
        """Copy selected cells as rectangular TSV text to the system clipboard."""
        indexes = [idx for idx in self.table.selectedIndexes() if not self.table.isRowHidden(idx.row())]
        if not indexes:
            r, c = self.table.currentRow(), self.table.currentColumn()
            if r < 0 or c < 0 or self.table.isRowHidden(r):
                return
            item = self.table.item(r, c)
            QApplication.clipboard().setText(item.text() if item is not None else "")
            return

        rows = sorted({idx.row() for idx in indexes})
        cols = sorted({idx.column() for idx in indexes})
        selected_set = {(idx.row(), idx.column()) for idx in indexes}
        lines: list[str] = []
        for r in rows:
            row_vals: list[str] = []
            for c in cols:
                if (r, c) in selected_set:
                    item = self.table.item(r, c)
                    row_vals.append(item.text() if item is not None else "")
                else:
                    row_vals.append("")
            lines.append("\t".join(row_vals))
        QApplication.clipboard().setText("\n".join(lines))

    def paste_selection(self, text: str | None = None) -> None:
        """Paste rectangular TSV data (Excel or internal cells) starting at current cell."""
        raw = QApplication.clipboard().text() if text is None else text
        if not raw:
            return
        lines = raw.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        if not lines:
            return

        start_row = self.table.currentRow()
        start_col = self.table.currentColumn()
        if start_row < 0:
            start_row = 0
        if start_col < 1 or start_col > 3:
            start_col = 1

        visible_rows = [
            r for r in range(start_row, self.table.rowCount()) if not self.table.isRowHidden(r)
        ]
        for row_offset, line in enumerate(lines):
            if row_offset >= len(visible_rows):
                break
            target_row = visible_rows[row_offset]
            cells = line.split("\t")
            for col_offset, val in enumerate(cells):
                target_col = start_col + col_offset
                if target_col < 1 or target_col > 3:
                    continue
                item = self.table.item(target_row, target_col)
                if item is None:
                    item = QTableWidgetItem(val.strip())
                    self.table.setItem(target_row, target_col, item)
                else:
                    item.setText(val.strip())
        self._apply_filter()

    @staticmethod
    def _parse_float(text: str) -> float | None:
        cleaned = text.strip()
        if not cleaned:
            return None
        val = float(cleaned)
        if not math.isfinite(val):
            raise ValueError(f"Non-finite value: {cleaned!r}")
        return val

    def _on_save(self) -> None:
        new_specs: dict[str, dict[str, float | None]] = {}
        for r in range(self.table.rowCount()):
            col = self.table.item(r, 0).text()
            try:
                lsl = self._parse_float(self.table.item(r, 1).text() if self.table.item(r, 1) else "")
                target = self._parse_float(self.table.item(r, 2).text() if self.table.item(r, 2) else "")
                usl = self._parse_float(self.table.item(r, 3).text() if self.table.item(r, 3) else "")
            except ValueError:
                QMessageBox.warning(self, "Spec Limits", f"Invalid numeric limit for column '{col}'.")
                return
            if lsl is not None and usl is not None and lsl >= usl:
                QMessageBox.warning(
                    self, "Spec Limits", f"Invalid spec limits for '{col}': LSL ({lsl:g}) must be strictly less than USL ({usl:g})."
                )
                return
            if lsl is not None or target is not None or usl is not None:
                new_specs[col] = {"LSL": lsl, "Target": target, "USL": usl}

        self._model.specs_by_col = new_specs
        self._model.specsChanged.emit()
        self.accept()


class JMPDataTableWindow(QMainWindow):
    """JMP-style Data Table window with virtualized grid, live sidebars, and analysis launchers."""

    def __init__(
        self,
        model: JMPDataTableModel,
        lang: str = DEFAULT_LANGUAGE,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = model
        self._lang = lang
        self._syncing_selection = False
        self._child_windows: list[QMainWindow] = []

        self._icon_numeric = make_column_type_icon("Numeric")
        self._icon_char = make_column_type_icon("Character")

        apply_app_theme()
        get_theme_bus().themeChanged.connect(self._on_global_theme_changed)
        get_language_bus().languageChanged.connect(self._on_global_language_changed)
        self.setWindowTitle(f"{self._model.name} — {APP_DISPLAY_TITLE}")
        self.setMinimumSize(960, 600)
        fit_window_to_screen(self, 1440, 880)

        self._build_menubar()
        self._build_toolbar()
        self._build_central()
        self._connect_model_signals()
        self._populate_sidebar()
        self._sync_model_to_table(self._model.selected_rows)
        disable_wheel_on_combos(self)

    def _build_menubar(self) -> None:
        mb = self.menuBar()

        # Cols menu
        m_cols = mb.addMenu("Cols")
        m_cols.addAction("New Formula Column...", self._on_formula_column)
        m_cols.addAction("Make Binning Formula...", self._on_binning_column)
        m_cols.addAction("Standardize / Rank...", self._on_standardize_column)
        m_cols.addSeparator()
        m_cols.addAction("Set Modeling Type: Continuous", lambda: self._convert_columns_type(self._selected_sidebar_columns(), "Continuous"))
        m_cols.addAction("Set Modeling Type: Ordinal", lambda: self._convert_columns_type(self._selected_sidebar_columns(), "Ordinal"))
        m_cols.addAction("Set Modeling Type: Nominal", lambda: self._convert_columns_type(self._selected_sidebar_columns(), "Nominal"))

        # Rows menu
        m_rows = mb.addMenu("Rows")
        m_rows.addAction("Select Where (Query)...", self._on_select_where)
        m_rows.addAction("Invert Selection", self._invert_selection)
        m_rows.addAction("Clear Selection", lambda: self._model.set_selected_rows(set()))
        m_rows.addSeparator()
        m_rows.addAction("Exclude / Unexclude Selected", self._on_toggle_exclude_selected)
        m_rows.addAction("Hide / Unhide Selected", self._on_toggle_hide_selected)
        m_rows.addAction("Label / Unlabel Selected", self._on_toggle_label_selected)
        m_rows.addAction("Clear All Exclusions", self._model.clear_exclusions)
        m_rows.addAction("Clear All Row States", self._on_clear_all_row_states)
        m_rows.addSeparator()
        m_rows.addAction("Subset Selected Rows", lambda: self._on_subset_rows(selected_only=True))
        m_rows.addAction("Subset Active (Non-Excluded) Rows", lambda: self._on_subset_rows(selected_only=False))

        # Tables menu
        m_tables = mb.addMenu("Tables")
        m_tables.addAction("Stack...", self._on_open_stack)
        m_tables.addAction("Split...", self._on_split_table)
        m_tables.addAction("Transpose...", self._on_transpose_table)
        m_tables.addAction("Summary...", self._on_summary_table)
        m_tables.addAction("Tabulate...", self._on_open_tabulate)
        m_tables.addSeparator()
        m_tables.addAction("Subset...", lambda: self._on_subset_rows(selected_only=bool(self._model.selected_rows)))
        m_tables.addAction("Join (CSV/Excel)...", self._on_join_table)
        m_tables.addAction("Concatenate (CSV/Excel)...", self._on_concatenate_table)

        # Analyze menu
        m_analyze = mb.addMenu("Analyze")
        m_analyze.addAction("Graph Builder", self._on_open_graph_builder)
        m_analyze.addAction("Distribution (Histogram + KDE + Box)", lambda: self._on_open_graph_preset("Distribution"))
        m_analyze.addAction("Fit Y by X (Scatter + Linear Fit)", lambda: self._on_open_graph_preset("Fit Y by X"))
        m_analyze.addAction("Variability Chart", lambda: self._on_open_graph_preset("Variability"))
        m_analyze.addAction("Control Chart (I-MR / Xbar-R)", lambda: self._on_open_graph_preset("Control Chart"))

    def _build_toolbar(self) -> None:
        tb = QToolBar("JMP Tools", self)
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(24, 24))
        tb.setMinimumHeight(54)
        tb.setStyleSheet(
            "QToolBar { spacing: 4px; padding: 3px 6px; border-bottom: 1px solid #cbd5e1; }"
            "QToolBar QToolButton { padding: 4px 10px; border: 1px solid transparent; border-radius: 4px; font-size: 8.5pt; }"
            "QToolBar QToolButton:hover { background: rgba(37, 99, 235, 0.10); border: 1px solid rgba(37, 99, 235, 0.35); }"
            "QToolBar QToolButton:checked { background: rgba(37, 99, 235, 0.16); border: 1px solid #2563eb; }"
        )
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, tb)

        self.act_stack = QAction(make_datatable_toolbar_icon("Stack", 24), "Stack", self)
        self.act_stack.setToolTip("Stack measurement columns into Label + Data (JMP Stack)")
        self.act_stack.triggered.connect(self._on_open_stack)
        tb.addAction(self.act_stack)

        self.act_filter = QAction(make_datatable_toolbar_icon("Data Filter", 24), "Data Filter", self)
        self.act_filter.setCheckable(True)
        self.act_filter.setToolTip("Toggle inline Data Filter bar")
        self.act_filter.toggled.connect(self._on_toggle_filter_bar)
        tb.addAction(self.act_filter)

        self.act_convert_type = QAction(self._make_convert_type_icon(), "Num ↔ Char", self)
        self.act_convert_type.setToolTip(
            "Convert selected column(s) between Numeric (Continuous) and Character (Nominal)"
        )
        self.act_convert_type.triggered.connect(self._on_toggle_selected_column_types)
        tb.addAction(self.act_convert_type)

        tb.addSeparator()

        self.act_graph_builder = QAction(make_datatable_toolbar_icon("Graph Builder", 24), "Graph Builder", self)
        self.act_graph_builder.setToolTip("Open JMP Drag & Drop Graph Builder")
        self.act_graph_builder.triggered.connect(self._on_open_graph_builder)
        tb.addAction(self.act_graph_builder)

        self.act_tabulate = QAction(make_datatable_toolbar_icon("Tabulate", 24), "Tabulate", self)
        self.act_tabulate.setToolTip("Open JMP Tabulate summary table builder")
        self.act_tabulate.triggered.connect(self._on_open_tabulate)
        tb.addAction(self.act_tabulate)

        self.act_spec_limits = QAction(make_datatable_toolbar_icon("Spec Limits", 24), "Spec Limits", self)
        self.act_spec_limits.setToolTip("View and edit USL / Target / LSL spec limits")
        self.act_spec_limits.triggered.connect(self._on_open_spec_limits)
        tb.addAction(self.act_spec_limits)

        tb.addSeparator()

        self.act_topsub = QAction(make_datatable_toolbar_icon("TopSub vs FATP", 24), "TopSub vs FATP", self)
        self.act_topsub.setToolTip("Open TopSub vs FATP Comparison Window")
        self.act_topsub.triggered.connect(self._on_open_topsub)
        tb.addAction(self.act_topsub)

        self.act_flatness = QAction(make_datatable_toolbar_icon("Flatness 2D/3D", 24), "Flatness 2D/3D", self)
        self.act_flatness.setToolTip("Open Flatness 2D/3D Heatmap Window")
        self.act_flatness.triggered.connect(self._on_open_flatness)
        tb.addAction(self.act_flatness)

        tb.addSeparator()

        self.act_export = QAction(make_datatable_toolbar_icon("Export", 24), "Export Excel/CSV", self)
        self.act_export.setToolTip("Export active table rows to Excel (.xlsx) or CSV (.csv)")
        self.act_export.triggered.connect(self._on_export)
        tb.addAction(self.act_export)

        self.act_auto_pptx = QAction(make_datatable_toolbar_icon("Export", 24), tr("btn_quick_summary_report", self._lang), self)
        self.act_auto_pptx.setToolTip("Auto-analyze metrics & vendors and export Keynote (.key) or PowerPoint (.pptx) summary report")
        self.act_auto_pptx.triggered.connect(self._on_open_auto_pptx)
        tb.addAction(self.act_auto_pptx)

        spacer = QWidget(self)
        spacer.setSizePolicy(
            spacer.sizePolicy().horizontalPolicy().Expanding,
            spacer.sizePolicy().verticalPolicy().Preferred,
        )
        tb.addWidget(spacer)

        self.btn_theme = QToolButton(self)
        self.btn_theme.setIcon(make_datatable_toolbar_icon("Theme", 24))
        self.btn_theme.setIconSize(QSize(24, 24))
        self.btn_theme.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self._update_theme_button_text()
        self.btn_theme.clicked.connect(self._on_toggle_theme)
        tb.addWidget(self.btn_theme)

    def _build_central(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.setCentralWidget(splitter)

        # Left sidebar
        sidebar = QWidget()
        sidebar.setMinimumWidth(240)
        sidebar.setMaximumWidth(340)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(8, 8, 6, 8)
        sb_lay.setSpacing(8)

        # 1. Table Info
        info_box = QGroupBox("Table Info")
        info_lay = QVBoxLayout(info_box)
        info_lay.setSpacing(3)
        self.lbl_table_name = QLabel(self._model.name)
        self.lbl_table_name.setObjectName("sectionTitle")
        self.lbl_table_name.setWordWrap(True)
        info_lay.addWidget(self.lbl_table_name)

        source_txt = self._model.source_info or "In-memory DataFrame"
        self.lbl_source = QLabel(f"Source: {source_txt}")
        self.lbl_source.setObjectName("mutedLabel")
        self.lbl_source.setWordWrap(True)
        info_lay.addWidget(self.lbl_source)

        self.lbl_sn_col = QLabel(f"SN Column: {self._model.sn_column or '—'}")
        self.lbl_sn_col.setObjectName("mutedLabel")
        info_lay.addWidget(self.lbl_sn_col)
        sb_lay.addWidget(info_box)

        # 2. Columns (N/selected)
        self.cols_box = QGroupBox("Columns (0/0)")
        cols_lay = QVBoxLayout(self.cols_box)
        cols_lay.setSpacing(6)

        self.edit_col_search = QLineEdit()
        self.edit_col_search.setPlaceholderText("Filter columns...")
        self.edit_col_search.setClearButtonEnabled(True)
        self.edit_col_search.textChanged.connect(self._filter_sidebar_columns)
        cols_lay.addWidget(self.edit_col_search)

        self.list_columns = QListWidget()
        self.list_columns.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_columns.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_columns.customContextMenuRequested.connect(self._on_sidebar_col_context_menu)
        self.list_columns.itemSelectionChanged.connect(self._on_sidebar_col_selection_changed)
        self.list_columns.itemClicked.connect(self._on_sidebar_col_clicked)
        cols_lay.addWidget(self.list_columns, 1)
        sb_lay.addWidget(self.cols_box, 1)

        # 3. Rows summary
        rows_box = QGroupBox("Rows")
        rows_lay = QVBoxLayout(rows_box)
        rows_lay.setSpacing(4)
        self.lbl_rows_all = QLabel("All rows: 0")
        self.lbl_rows_selected = QLabel("Selected: 0")
        self.lbl_rows_excluded = QLabel("Excluded: 0")
        self.lbl_rows_hidden = QLabel("Hidden: 0")
        self.lbl_rows_labeled = QLabel("Labeled: 0")
        for lbl in (
            self.lbl_rows_all,
            self.lbl_rows_selected,
            self.lbl_rows_excluded,
            self.lbl_rows_hidden,
            self.lbl_rows_labeled,
        ):
            rows_lay.addWidget(lbl)
        sb_lay.addWidget(rows_box)

        splitter.addWidget(sidebar)

        # Right area: optional filter bar + virtualized QTableView
        right_panel = QWidget()
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(0, 8, 8, 8)
        right_lay.setSpacing(6)

        # Inline Data Filter bar (hidden by default)
        self.filter_bar = QFrame()
        self.filter_bar.setObjectName("tableCard")
        self.filter_bar.setVisible(False)
        fb_lay = QHBoxLayout(self.filter_bar)
        fb_lay.setContentsMargins(8, 6, 8, 6)
        fb_lay.setSpacing(8)

        fb_lay.addWidget(QLabel("Filter:"))
        self.combo_filter_col = QComboBox()
        self.combo_filter_col.addItem("All Columns", "")
        self.combo_filter_col.currentIndexChanged.connect(self._apply_table_filter)
        fb_lay.addWidget(self.combo_filter_col)

        self._filter_debouncer = Debouncer(delay_ms=180, parent=self)
        self.edit_filter_val = QLineEdit()
        self.edit_filter_val.setPlaceholderText("Contains text / value...")
        self.edit_filter_val.setClearButtonEnabled(True)
        self.edit_filter_val.textChanged.connect(
            lambda _t: self._filter_debouncer.trigger(self._apply_table_filter)
        )
        fb_lay.addWidget(self.edit_filter_val, 1)

        self.chk_fail_only = QCheckBox("Fail Only")
        self.chk_fail_only.toggled.connect(self._apply_table_filter)
        fb_lay.addWidget(self.chk_fail_only)

        btn_clear_filter = QPushButton("Clear")
        btn_clear_filter.clicked.connect(self._clear_table_filter)
        fb_lay.addWidget(btn_clear_filter)

        right_lay.addWidget(self.filter_bar)

        # Virtualized QTableView
        self._table_model = _VirtualDataFrameModel(self._model, self)
        self.table_view = QTableView()
        self.table_view.setModel(self._table_model)
        self.table_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table_view.customContextMenuRequested.connect(self._on_table_context_menu)
        self.table_view.horizontalHeader().setSectionsMovable(True)
        self.table_view.verticalHeader().setDefaultSectionSize(24)

        self.table_view.selectionModel().selectionChanged.connect(self._on_table_selection_changed)
        right_lay.addWidget(self.table_view, 1)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([270, 1170])

        self._status_bar = QStatusBar(self)
        self.setStatusBar(self._status_bar)
        self._update_status_bar()

    def _connect_model_signals(self) -> None:
        self._model.selectionChanged.connect(self._on_model_selection_changed)
        self._model.rowStatesChanged.connect(self._on_model_row_states_changed)
        self._model.specsChanged.connect(self._on_model_specs_changed)
        self._model.dataChanged.connect(self._on_model_data_changed)

    def _populate_sidebar(self) -> None:
        self.list_columns.clear()
        self.combo_filter_col.blockSignals(True)
        self.combo_filter_col.clear()
        self.combo_filter_col.addItem("All Columns", "")

        for col in self._model.df.columns:
            col_name = str(col)
            display_name = self._model.display_column_name(col_name)
            col_type = self._model.column_types.get(col_name, "Character")
            icon = self._icon_numeric if col_type == "Numeric" else self._icon_char
            item = QListWidgetItem(icon, display_name)
            item.setData(Qt.ItemDataRole.UserRole, col_name)
            self.list_columns.addItem(item)
            self.combo_filter_col.addItem(display_name, col_name)

        self.combo_filter_col.blockSignals(False)
        self._update_column_count_label()
        self._update_rows_summary()

    def _update_column_count_label(self) -> None:
        total = len(self._model.df.columns)
        sel = len(self.list_columns.selectedItems())
        self.cols_box.setTitle(f"Columns ({total}/{sel})")

    def _update_rows_summary(self) -> None:
        cnt = self._model.row_state.counts()
        self.lbl_rows_all.setText(f"All rows: {len(self._model.df):,}")
        self.lbl_rows_selected.setText(f"Selected: {cnt.get('selected', 0):,}")
        self.lbl_rows_excluded.setText(f"Excluded: {cnt.get('excluded', 0):,}")
        self.lbl_rows_hidden.setText(f"Hidden: {cnt.get('hidden', 0):,}")
        self.lbl_rows_labeled.setText(f"Labeled: {cnt.get('labeled', 0):,}")

    def _update_status_bar(self) -> None:
        vis = self._table_model.rowCount()
        tot = len(self._model.df)
        cols = len(self._model.df.columns)
        cnt = self._model.row_state.counts()
        self._status_bar.showMessage(
            f"Showing {vis:,} / {tot:,} rows  |  {cols} columns  |  "
            f"Selected: {cnt.get('selected', 0):,}  |  "
            f"Excluded: {cnt.get('excluded', 0):,}"
        )

    def _filter_sidebar_columns(self, text: str) -> None:
        query = text.strip().lower()
        for i in range(self.list_columns.count()):
            item = self.list_columns.item(i)
            col_name = str(item.data(Qt.ItemDataRole.UserRole))
            disp_name = item.text().lower()
            item.setHidden(bool(query) and query not in col_name.lower() and query not in disp_name)

    @staticmethod
    def _make_convert_type_icon() -> QIcon:
        pm = QPixmap(24, 24)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        f = QFont("Arial", 8, QFont.Weight.Bold)
        p.setFont(f)
        p.setPen(QColor("#2563eb"))
        p.drawText(0, 0, 24, 12, Qt.AlignmentFlag.AlignCenter, "123")
        p.setPen(QColor("#dc2626"))
        p.drawText(0, 11, 24, 12, Qt.AlignmentFlag.AlignCenter, "Abc")
        p.end()
        return QIcon(pm)

    def _selected_sidebar_columns(self) -> list[str]:
        return [
            str(item.data(Qt.ItemDataRole.UserRole))
            for item in self.list_columns.selectedItems()
            if item.data(Qt.ItemDataRole.UserRole)
        ]

    def _convert_columns_type(self, cols: list[str], target_type: str) -> None:
        if not cols:
            return
        changed = 0
        for col in cols:
            if self._model.set_column_type(col, target_type, emit_signal=False):
                changed += 1
        if changed == 0:
            return
        self._model.dataChanged.emit()
        # Re-select converted columns in the sidebar
        target_set = set(cols)
        for i in range(self.list_columns.count()):
            item = self.list_columns.item(i)
            if str(item.data(Qt.ItemDataRole.UserRole)) in target_set:
                item.setSelected(True)
        norm = target_type.strip().lower()
        if norm in ("numeric", "continuous"):
            label = "Numeric (Continuous)"
        elif norm == "ordinal":
            label = "Ordinal"
        else:
            label = "Character (Nominal)"
        self._status_bar.showMessage(f"Converted {changed} column(s) to {label}", 4000)

    def _on_sidebar_col_context_menu(self, pos) -> None:
        clicked_item = self.list_columns.itemAt(pos)
        if clicked_item is not None and not clicked_item.isSelected():
            self.list_columns.clearSelection()
            clicked_item.setSelected(True)
        cols = self._selected_sidebar_columns()
        if not cols:
            return
        menu = QMenu(self)
        act_num = menu.addAction("Modeling Type: Continuous (Numeric)")
        act_num.triggered.connect(lambda: self._convert_columns_type(cols, "Continuous"))
        act_ord = menu.addAction("Modeling Type: Ordinal")
        act_ord.triggered.connect(lambda: self._convert_columns_type(cols, "Ordinal"))
        act_char = menu.addAction("Modeling Type: Nominal (Character)")
        act_char.triggered.connect(lambda: self._convert_columns_type(cols, "Nominal"))
        menu.addSeparator()
        menu.addAction("Make Binning Formula...", lambda: self._on_binning_column(cols[0]))
        menu.addAction("Standardize (Z-Score)", lambda: self._on_standardize_column(cols[0], "zscore"))
        menu.addAction("Rank Column", lambda: self._on_standardize_column(cols[0], "rank"))
        menu.exec(self.list_columns.viewport().mapToGlobal(pos))

    def _on_toggle_selected_column_types(self) -> None:
        cols = self._selected_sidebar_columns()
        if not cols:
            self._status_bar.showMessage("Select one or more columns in the Columns list to convert type.", 4000)
            return
        all_numeric = all(self._model.column_types.get(c, "Character") == "Numeric" for c in cols)
        target_type = "Character" if all_numeric else "Numeric"
        self._convert_columns_type(cols, target_type)

    def _on_sidebar_col_selection_changed(self) -> None:
        self._update_column_count_label()

    def _on_sidebar_col_clicked(self, item: QListWidgetItem) -> None:
        col_name = str(item.data(Qt.ItemDataRole.UserRole))
        col_names = [str(c) for c in self._model.df.columns]
        if col_name in col_names:
            col_idx = col_names.index(col_name)
            idx = self._table_model.index(0, col_idx)
            if idx.isValid():
                self.table_view.scrollTo(idx, QAbstractItemView.ScrollHint.EnsureVisible)

    # --- 2-way selection synchronization ---

    def _on_table_selection_changed(self) -> None:
        if self._syncing_selection:
            return
        sel_rows = {
            self._table_model.source_row(idx.row())
            for idx in self.table_view.selectionModel().selectedRows()
        }
        self._syncing_selection = True
        try:
            self._model.set_selected_rows(sel_rows)
        finally:
            self._syncing_selection = False
        self._update_rows_summary()
        self._update_status_bar()

    def _on_model_selection_changed(self, rows: object) -> None:
        self._update_rows_summary()
        self._update_status_bar()
        if self._syncing_selection:
            return
        row_set = set(rows) if isinstance(rows, (set, list, tuple)) else set(self._model.selected_rows)
        self._sync_model_to_table(row_set)

    def _sync_model_to_table(self, selected_source_rows: set[int]) -> None:
        sel_model = self.table_view.selectionModel()
        if sel_model is None:
            return
        self._syncing_selection = True
        try:
            col_count = self._table_model.columnCount()
            if not selected_source_rows or col_count == 0 or self._table_model.rowCount() == 0:
                sel_model.clearSelection()
                return

            vis_rows = sorted(
                vis
                for src in selected_source_rows
                if (vis := self._table_model.visual_row(src)) is not None
            )
            selection = QItemSelection()
            if vis_rows:
                start = prev = vis_rows[0]
                max_ranges = 250
                n_ranges = 0
                for r in vis_rows[1:]:
                    if r == prev + 1:
                        prev = r
                    else:
                        if n_ranges < max_ranges:
                            selection.append(
                                QItemSelectionRange(
                                    self._table_model.index(start, 0),
                                    self._table_model.index(prev, col_count - 1),
                                )
                            )
                            n_ranges += 1
                        start = prev = r
                if n_ranges < max_ranges:
                    selection.append(
                        QItemSelectionRange(
                            self._table_model.index(start, 0),
                            self._table_model.index(prev, col_count - 1),
                        )
                    )

            sel_model.select(
                selection,
                QItemSelectionModel.SelectionFlag.ClearAndSelect
                | QItemSelectionModel.SelectionFlag.Rows,
            )
            if vis_rows:
                self.table_view.scrollTo(
                    self._table_model.index(vis_rows[0], 0),
                    QAbstractItemView.ScrollHint.EnsureVisible,
                )
        finally:
            self._syncing_selection = False

    def _on_model_row_states_changed(self) -> None:
        self._table_model.refresh_row_states()
        self._update_rows_summary()
        self._update_status_bar()

    def _on_model_specs_changed(self) -> None:
        self._table_model.refresh_specs()
        self._update_status_bar()

    def _on_model_data_changed(self) -> None:
        self._table_model.reload_from_model()
        self._populate_sidebar()
        self._sync_model_to_table(self._model.selected_rows)
        self._update_status_bar()

    # --- Context menu ---

    def _on_table_context_menu(self, pos) -> None:
        menu = QMenu(self)
        sel = set(self._model.selected_rows)

        if sel:
            all_excluded = sel.issubset(self._model.excluded_rows)
            if all_excluded:
                act_toggle_excl = menu.addAction(f"Include Selected Rows ({len(sel)})")
                act_toggle_excl.triggered.connect(lambda: self._include_rows(sel))
            else:
                act_toggle_excl = menu.addAction(f"Exclude Selected Rows ({len(sel)})")
                act_toggle_excl.triggered.connect(lambda: self._model.exclude_rows(sel))
            menu.addAction("Hide / Unhide Selected", self._on_toggle_hide_selected)
            menu.addAction("Label / Unlabel Selected", self._on_toggle_label_selected)
            menu.addAction("Subset Selected Rows", lambda: self._on_subset_rows(selected_only=True))

        if self._model.excluded_rows:
            act_clear_excl = menu.addAction(
                f"Clear All Exclusions ({len(self._model.excluded_rows)})"
            )
            act_clear_excl.triggered.connect(self._model.clear_exclusions)

        menu.addSeparator()

        act_clear_sel = menu.addAction("Clear Selection")
        act_clear_sel.setEnabled(bool(sel))
        act_clear_sel.triggered.connect(lambda: self._model.set_selected_rows(set()))

        act_invert_sel = menu.addAction("Invert Selection")
        act_invert_sel.triggered.connect(self._invert_selection)

        menu.exec(self.table_view.viewport().mapToGlobal(pos))

    def _include_rows(self, rows: set[int]) -> None:
        self._model.row_state.set_excluded(rows, False, emit=True)

    def _invert_selection(self) -> None:
        self._model.row_state.invert_selection(emit=True)

    # --- JMP Data Ops & Row State Actions ---

    def _sync_derived_col_to_df(self, col_name: str) -> None:
        tbl = self._model.table
        self._model.df[col_name] = tbl.get_array(col_name)
        mt = tbl.meta[col_name].modeling_type
        self._model.column_types[col_name] = "Numeric" if mt == ModelingType.CONTINUOUS else "Character"
        self._model.dataChanged.emit()

    def _open_derived_table(self, tbl: ColumnarTable, title: str) -> None:
        derived_model = JMPDataTableModel.from_columnar_table(
            tbl,
            name=title,
            source_info=f"Derived from {self._model.name}",
            sn_column=self._model.sn_column if self._model.sn_column in tbl else "",
            specs_by_col=self._model.specs_by_col,
            parent_model=self._model,
            stack_depth=self._model.stack_depth,
        )
        win = JMPDataTableWindow(derived_model, lang=self._lang)
        self._child_windows.append(win)
        win.show()

    def _on_formula_column(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("New Formula Column")
        lay = QFormLayout(dlg)
        ed_name = QLineEdit("Formula_Col")
        ed_expr = QLineEdit()
        ed_expr.setPlaceholderText('e.g. col("Gap_Top") - col("Gap_Bot") or zscore(Gap_Top)')
        lay.addRow("Column Name:", ed_name)
        lay.addRow("Formula Expression:", ed_expr)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = ed_name.text().strip()
        expr = ed_expr.text().strip()
        if not name or not expr:
            return
        try:
            self._model.sync_table_from_df()
            data_ops.add_formula_column(self._model.table, name, expr)
            self._sync_derived_col_to_df(name)
            self._status_bar.showMessage(f"Added formula column '{name}'", 4000)
        except Exception as exc:
            QMessageBox.warning(self, "Formula Error", str(exc))

    def _on_binning_column(self, default_col: str | None = None) -> None:
        num_cols = self._model.numeric_columns()
        if not num_cols:
            QMessageBox.information(self, "Make Binning", "No numeric columns available.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Make Binning Formula")
        lay = QFormLayout(dlg)
        cb_col = QComboBox()
        cb_col.addItems(num_cols)
        if default_col and default_col in num_cols:
            cb_col.setCurrentText(default_col)
        sp_bins = QSpinBox()
        sp_bins.setRange(2, 50)
        sp_bins.setValue(5)
        cb_method = QComboBox()
        cb_method.addItems(["equal_width", "quantile"])
        lay.addRow("Source Column:", cb_col)
        lay.addRow("Number of Bins:", sp_bins)
        lay.addRow("Method:", cb_method)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        col = cb_col.currentText()
        out_name = f"{col} (Binned)"
        try:
            self._model.sync_table_from_df()
            data_ops.make_binning_column(self._model.table, col, new_col=out_name, bins=sp_bins.value(), method=cb_method.currentText())
            self._sync_derived_col_to_df(out_name)
            self._status_bar.showMessage(f"Created binned column '{out_name}'", 4000)
        except Exception as exc:
            QMessageBox.critical(self, "Binning Error", str(exc))

    def _on_standardize_column(self, default_col: str | None = None, default_method: str | None = None) -> None:
        num_cols = self._model.numeric_columns()
        if not num_cols:
            return
        col = default_col if (default_col and default_col in num_cols) else None
        method = default_method
        if col is None or method is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Standardize / Rank Column")
            lay = QFormLayout(dlg)
            cb_col = QComboBox()
            cb_col.addItems(num_cols)
            cb_method = QComboBox()
            cb_method.addItems(["zscore", "minmax", "robust", "rank"])
            lay.addRow("Column:", cb_col)
            lay.addRow("Method:", cb_method)
            bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            bb.accepted.connect(dlg.accept)
            bb.rejected.connect(dlg.reject)
            lay.addRow(bb)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            col = cb_col.currentText()
            method = cb_method.currentText()
        try:
            self._model.sync_table_from_df()
            out_name = f"{col} ({method.upper() if method != 'zscore' else 'Z-Score'})"
            data_ops.standardize_column(self._model.table, col, new_col=out_name, method=method)
            self._sync_derived_col_to_df(out_name)
            self._status_bar.showMessage(f"Created column '{out_name}'", 4000)
        except Exception as exc:
            QMessageBox.critical(self, "Standardize Error", str(exc))

    def _on_select_where(self) -> None:
        expr, ok = QInputDialog.getText(self, "Select Where", 'Condition (e.g. col("Gap_Top") > 0.1):')
        if not ok or not expr.strip():
            return
        try:
            self._model.sync_table_from_df()
            mask = data_ops.select_where(self._model.table, expr.strip())
            self._status_bar.showMessage(f"Selected {int(np.count_nonzero(mask)):,} matching rows", 4000)
        except Exception as exc:
            QMessageBox.warning(self, "Select Where Error", str(exc))

    def _on_toggle_exclude_selected(self) -> None:
        sel = self._model.row_state.selected_mask()
        if not np.any(sel):
            return
        all_excl = bool(np.all(self._model.row_state.excluded_mask()[sel]))
        self._model.row_state.set_excluded(sel, not all_excl, emit=True)

    def _on_toggle_hide_selected(self) -> None:
        sel = self._model.row_state.selected_mask()
        if not np.any(sel):
            return
        all_hid = bool(np.all(self._model.row_state.hidden_mask()[sel]))
        self._model.row_state.set_hidden(sel, not all_hid, emit=True)

    def _on_toggle_label_selected(self) -> None:
        sel = self._model.row_state.selected_mask()
        if not np.any(sel):
            return
        all_lbl = bool(np.all(self._model.row_state.labeled_mask()[sel]))
        self._model.row_state.set_labeled(sel, not all_lbl, emit=True)

    def _on_clear_all_row_states(self) -> None:
        self._model.row_state.clear_exclusions(emit=False)
        self._model.row_state.clear_hidden(emit=False)
        self._model.row_state.clear_labeled(emit=True)

    def _on_subset_rows(self, *, selected_only: bool = True) -> None:
        self._model.sync_table_from_df()
        sub_tbl = data_ops.subset_table(self._model.table, selected_only=selected_only, active_only=not selected_only)
        self._open_derived_table(sub_tbl, f"Subset of {self._model.name}")

    def _on_split_table(self) -> None:
        cols = [str(c) for c in self._model.df.columns]
        if len(cols) < 2:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Split Table")
        lay = QFormLayout(dlg)
        cb_by = QComboBox()
        cb_by.addItems(cols)
        cb_val = QComboBox()
        cb_val.addItems(cols)
        if len(cols) > 1:
            cb_val.setCurrentIndex(1)
        lay.addRow("Split By (Key Column):", cb_by)
        lay.addRow("Split Column (Values):", cb_val)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            self._model.sync_table_from_df()
            out = data_ops.split_table(self._model.table, cb_by.currentText(), cb_val.currentText())
            self._open_derived_table(out, f"Split of {self._model.name}")
        except Exception as exc:
            QMessageBox.critical(self, "Split Table Error", str(exc))

    def _on_transpose_table(self) -> None:
        self._model.sync_table_from_df()
        out = data_ops.transpose_table(self._model.table)
        self._open_derived_table(out, f"Transpose of {self._model.name}")

    def _on_summary_table(self) -> None:
        cols = [str(c) for c in self._model.df.columns]
        num_cols = self._model.numeric_columns()
        if not num_cols:
            QMessageBox.information(self, "Summary", "No numeric columns to summarize.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Summary Table")
        lay = QFormLayout(dlg)
        cb_grp = QComboBox()
        cb_grp.addItem("(None)", "")
        for c in cols:
            cb_grp.addItem(c, c)
        cb_val = QComboBox()
        cb_val.addItems(num_cols)
        lay.addRow("Group By:", cb_grp)
        lay.addRow("Summary Column:", cb_val)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        gcol = cb_grp.currentData()
        gcols = [gcol] if gcol else []
        self._model.sync_table_from_df()
        out = data_ops.summary_table(self._model.table, gcols, [cb_val.currentText()])
        self._open_derived_table(out, f"Summary of {self._model.name}")

    def _load_external_table(self, title: str) -> ColumnarTable | None:
        path, _ = QFileDialog.getOpenFileName(self, title, "", "Data Files (*.csv *.tsv *.xlsx *.xlsm *.xls)")
        if not path:
            return None
        try:
            low = path.lower()
            if low.endswith((".csv", ".tsv")):
                sep = "\t" if low.endswith(".tsv") else ","
                df2 = None
                for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
                    try:
                        df2 = pd.read_csv(path, sep=sep, encoding=enc)
                        break
                    except UnicodeDecodeError:
                        continue
                if df2 is None:
                    df2 = pd.read_csv(path, sep=sep, encoding="utf-8", errors="replace")
            else:
                df2 = fast_read_excel(path)
            return ColumnarTable.from_dataframe(df2)
        except Exception as exc:
            QMessageBox.critical(self, "Load Table Error", f"Could not load '{Path(path).name}':\n{exc}")
            return None

    def _on_join_table(self) -> None:
        other = self._load_external_table("Select Table to Join")
        if other is None:
            return
        common = [c for c in self._model.df.columns if str(c) in other]
        if not common:
            QMessageBox.warning(self, "Join", "No common key column found between the two tables.")
            return
        key, ok = QInputDialog.getItem(self, "Join Key", "Select key column:", [str(c) for c in common], 0, False)
        if not ok or not key:
            return
        try:
            self._model.sync_table_from_df()
            out = data_ops.join_tables(self._model.table, other, on=key, how="inner")
            self._open_derived_table(out, f"Joined {self._model.name}")
        except Exception as exc:
            QMessageBox.critical(self, "Join Error", str(exc))

    def _on_concatenate_table(self) -> None:
        other = self._load_external_table("Select Table to Concatenate")
        if other is None:
            return
        try:
            self._model.sync_table_from_df()
            out = data_ops.concatenate_tables([self._model.table, other])
            self._open_derived_table(out, f"Concatenated {self._model.name}")
        except Exception as exc:
            QMessageBox.critical(self, "Concatenate Error", str(exc))

    def _on_open_graph_preset(self, preset: str) -> None:
        from jmp_graph_builder import JMPGraphBuilderWindow

        gb = JMPGraphBuilderWindow(self._model, lang=self._lang, parent=None)
        gb._source_table_window = self
        if hasattr(gb, "apply_preset"):
            gb.apply_preset(preset)
        self._child_windows.append(gb)
        gb.show()

    # --- Data Filter bar ---

    def _on_toggle_filter_bar(self, checked: bool) -> None:
        self.filter_bar.setVisible(checked)
        if not checked:
            self._clear_table_filter()

    def _apply_table_filter(self) -> None:
        col_name = str(self.combo_filter_col.currentData() or "")
        text = self.edit_filter_val.text()
        fail_only = self.chk_fail_only.isChecked()
        self._table_model.apply_filter(col_name, text, fail_only)
        self._sync_model_to_table(self._model.selected_rows)
        self._update_status_bar()

    def _clear_table_filter(self) -> None:
        self.combo_filter_col.blockSignals(True)
        self.combo_filter_col.setCurrentIndex(0)
        self.combo_filter_col.blockSignals(False)
        self.edit_filter_val.blockSignals(True)
        self.edit_filter_val.clear()
        self.edit_filter_val.blockSignals(False)
        self.chk_fail_only.blockSignals(True)
        self.chk_fail_only.setChecked(False)
        self.chk_fail_only.blockSignals(False)
        self._table_model.apply_filter("", "", False)
        self._sync_model_to_table(self._model.selected_rows)
        self._update_status_bar()

    # --- Toolbar actions ---

    def _on_open_stack(self) -> None:
        dlg = JMPStackDialog(self._model, lang=self._lang, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_model is not None:
            win = JMPDataTableWindow(dlg.result_model, lang=self._lang)
            self._child_windows.append(win)
            win.show()

    def _on_open_graph_builder(self) -> None:
        try:
            from jmp_graph_builder import JMPGraphBuilderWindow
        except ImportError as exc:
            QMessageBox.warning(
                self,
                "Graph Builder",
                f"Graph Builder module is not available:\n{exc}",
            )
            return
        gb = JMPGraphBuilderWindow(self._model, lang=self._lang, parent=None)
        gb._source_table_window = self
        self._child_windows.append(gb)
        gb.show()

    def _on_open_tabulate(self) -> None:
        try:
            from jmp_tabulate import JMPTabulateWindow
        except ImportError as exc:
            QMessageBox.warning(
                self,
                "Tabulate",
                f"Tabulate module is not available:\n{exc}",
            )
            return
        win = JMPTabulateWindow(self._model, lang=self._lang)
        self._child_windows.append(win)
        win.show()

    def _on_open_spec_limits(self) -> None:
        dlg = SpecLimitsDialog(self._model, parent=self)
        dlg.exec()

    def _on_open_topsub(self) -> None:
        from topsub_comparison_window import TopSubComparisonWindow

        win = TopSubComparisonWindow(language=self._lang)
        self._child_windows.append(win)
        win.show()

    def _on_open_flatness(self) -> None:
        from flatness_heatmap import FlatnessHeatmapWindow

        win = FlatnessHeatmapWindow(lang=self._lang)
        self._child_windows.append(win)
        win.show()

    def _export_to_file(self) -> bool:
        default_name = f"{self._model.name.replace(' ', '_')}.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Data Table",
            default_name,
            "Excel Workbook (*.xlsx);;CSV File (*.csv)",
        )
        if not path:
            return False
        df_out = self._model.export_dataframe(active_only=True)
        out_path = Path(path)
        try:
            if out_path.suffix.lower() == ".csv":
                df_out.to_csv(out_path, index=False)
            else:
                if out_path.suffix.lower() != ".xlsx":
                    out_path = out_path.with_suffix(".xlsx")
                df_out.to_excel(out_path, index=False)
            self._status_bar.showMessage(f"Exported {len(df_out):,} rows to {out_path.name}", 5000)
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Failed to export table:\n{exc}")
            return False

    def _on_export(self) -> None:
        self._export_to_file()

    def _on_open_auto_pptx(self) -> None:
        from auto_pptx_report import AutoPptxExportDialog

        target = self._model.root_model if hasattr(self._model, "root_model") else self._model
        dlg = AutoPptxExportDialog(target, parent=self, lang=self._lang)
        dlg.exec()

    def _on_global_language_changed(self, lang: str) -> None:
        self._lang = str(lang)
        self._apply_language()

    def _apply_language(self) -> None:
        L = self._lang
        if hasattr(self, "act_graph_builder"):
            self.act_graph_builder.setText(tr("dt_graph_builder", L))
        if hasattr(self, "act_tabulate"):
            self.act_tabulate.setText(tr("dt_tabulate", L))
        if hasattr(self, "act_stack"):
            self.act_stack.setText(tr("dt_stack", L))
        if hasattr(self, "act_export"):
            self.act_export.setText(tr("dt_export", L))
        if hasattr(self, "act_auto_pptx"):
            self.act_auto_pptx.setText(tr("btn_quick_summary_report", L))
        if hasattr(self, "act_spec_limits"):
            self.act_spec_limits.setText(tr("dt_spec_limits", L))
        if hasattr(self, "act_spec_ocr"):
            self.act_spec_ocr.setText(tr("dt_spec_ocr", L))
        if hasattr(self, "act_flatness"):
            self.act_flatness.setText(tr("dt_flatness", L))
        if hasattr(self, "act_topsub"):
            self.act_topsub.setText(tr("dt_topsub", L))
        self._update_theme_button_text()

    def _disconnect_signals(self) -> None:
        for sig, slot in (
            (get_theme_bus().themeChanged, self._on_global_theme_changed),
            (get_language_bus().languageChanged, self._on_global_language_changed),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        for sig, slot in (
            (self._model.selectionChanged, self._on_model_selection_changed),
            (self._model.rowStatesChanged, self._on_model_row_states_changed),
            (self._model.specsChanged, self._on_model_specs_changed),
            (self._model.dataChanged, self._on_model_data_changed),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass

    def closeEvent(self, event: QCloseEvent) -> None:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or getattr(
            self, "_suppress_close_prompt", False
        ):
            self._disconnect_signals()
            event.accept()
            return

        msg = QMessageBox(self)
        msg.setWindowTitle("Save Data Table")
        msg.setText(f"Do you want to save '{self._model.name}' before closing?")
        msg.setIcon(QMessageBox.Icon.Question)
        btn_save = msg.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        btn_dont_save = msg.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_save)
        msg.exec()

        clicked = msg.clickedButton()
        if clicked == btn_cancel:
            event.ignore()
            return
        if clicked == btn_save and not self._export_to_file():
            event.ignore()
            return
        self._disconnect_signals()
        event.accept()

    def _on_global_theme_changed(self, _theme: str) -> None:
        self._update_theme_button_text()
        self._table_model.refresh_row_states()

    def _on_toggle_theme(self) -> None:
        next_theme = "dark" if get_current_theme() == "light" else "light"
        set_app_theme(next_theme)

    def _update_theme_button_text(self) -> None:
        if get_current_theme() == "dark":
            self.btn_theme.setText("☀ Light")
        else:
            self.btn_theme.setText("☾ Dark")

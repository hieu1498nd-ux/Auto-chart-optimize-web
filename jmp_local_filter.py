"""JMP-style Local Data Filter panel with Character value toggles, Numeric Min/Max, and AND/OR groups."""
from __future__ import annotations

import pandas as pd
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from i18n import tr
from jmp_icons import make_column_icon
from jmp_models import JMPDataTableModel
from ui_shared import disable_wheel_on_combos, get_current_language, get_current_theme, get_language_bus, get_theme_bus


class _FilterCard(QFrame):
    """Single column filter card inside JMPLocalDataFilterPanel."""

    changed = Signal()
    removed = Signal(object)

    def __init__(
        self,
        col_name: str,
        col_type: str,
        series: pd.Series,
        join_op: str = "AND",
        show_join: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.col_name = col_name
        self.col_type = col_type
        self.join_op = "OR" if str(join_op).upper() == "OR" else "AND"
        self._collapsed = False
        self._value_buttons: list[QPushButton] = []
        self._val_list: QListWidget | None = None
        self._all_unique_vals: list[str] = []
        self._val_search: QLineEdit | None = None
        self._min_spin: QDoubleSpinBox | None = None
        self._max_spin: QDoubleSpinBox | None = None
        self._range_modified = False

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            """
            _FilterCard {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
            }
            QPushButton#joinBtn {
                background: #eff6ff;
                color: #1d4ed8;
                border: 1px solid #93c5fd;
                border-radius: 3px;
                font-size: 10px;
                font-weight: 600;
                padding: 1px 6px;
            }
            QPushButton#valBtn {
                background: #f8fafc;
                color: #1e293b;
                border: 1px solid #cbd5e1;
                border-radius: 3px;
                padding: 2px 6px;
                font-size: 11px;
                text-align: left;
            }
            QPushButton#valBtn:checked {
                background: #2563eb;
                color: #ffffff;
                border-color: #1d4ed8;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 5, 6, 6)
        root.setSpacing(4)

        # Header row
        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(4)

        self._join_btn = QPushButton(self.join_op)
        self._join_btn.setObjectName("joinBtn")
        self._join_btn.setFixedHeight(18)
        self._join_btn.setVisible(show_join)
        self._join_btn.clicked.connect(self._toggle_join)
        hdr.addWidget(self._join_btn)

        n_vals = int(series.dropna().nunique())
        self._toggle_btn = QPushButton(f"▾ {col_name} ({n_vals})")
        self._toggle_btn.setFlat(True)
        self._toggle_btn.setStyleSheet(
            "text-align: left; font-weight: 600; font-size: 11px; color: #0f172a; padding: 0px;"
        )
        self._toggle_btn.clicked.connect(self._toggle_collapse)
        hdr.addWidget(self._toggle_btn, 1)

        self._remove_btn = QPushButton("×")
        self._remove_btn.setFixedSize(18, 18)
        self._remove_btn.setFlat(True)
        self._remove_btn.setToolTip(f"Remove {col_name} filter")
        self._remove_btn.setStyleSheet("font-weight: bold; color: #64748b; border: none;")
        self._remove_btn.clicked.connect(lambda: self.removed.emit(self))
        hdr.addWidget(self._remove_btn)
        root.addLayout(hdr)

        # Body
        self._body = QWidget()
        body_layout = QVBoxLayout(self._body)
        body_layout.setContentsMargins(2, 2, 2, 0)
        body_layout.setSpacing(4)

        if col_type == "Numeric":
            num = pd.to_numeric(series, errors="coerce").dropna()
            min_v = float(num.min()) if len(num) else 0.0
            max_v = float(num.max()) if len(num) else 0.0
            span = max(abs(max_v - min_v), 1e-6)
            step = max(span / 20.0, 1e-4)

            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(4)

            lg = get_current_language()
            lbl_min = QLabel(tr("lf_min", lg))
            self._lbl_min = lbl_min
            lbl_min.setStyleSheet("font-size: 11px; color: #475569;")
            self._min_spin = QDoubleSpinBox()
            self._min_spin.setDecimals(4)
            self._min_spin.setRange(-1e12, 1e12)
            self._min_spin.setSingleStep(step)
            self._min_spin.setValue(min_v)
            self._min_spin.valueChanged.connect(self._on_range_changed)

            lbl_max = QLabel(tr("lf_max", lg))
            self._lbl_max = lbl_max
            lbl_max.setStyleSheet("font-size: 11px; color: #475569;")
            self._max_spin = QDoubleSpinBox()
            self._max_spin.setDecimals(4)
            self._max_spin.setRange(-1e12, 1e12)
            self._max_spin.setSingleStep(step)
            self._max_spin.setValue(max_v)
            self._max_spin.valueChanged.connect(self._on_range_changed)

            grid.addWidget(lbl_min, 0, 0)
            grid.addWidget(self._min_spin, 0, 1)
            grid.addWidget(lbl_max, 1, 0)
            grid.addWidget(self._max_spin, 1, 1)
            body_layout.addLayout(grid)
        else:
            unique_vals = sorted({str(v) for v in series.dropna()})
            self._all_unique_vals = unique_vals

            self._val_search = QLineEdit()
            self._val_search.setPlaceholderText(tr("lf_search_vals", get_current_language()))
            self._val_search.setClearButtonEnabled(True)
            self._val_search.textChanged.connect(self._filter_value_buttons)
            body_layout.addWidget(self._val_search)

            if len(unique_vals) <= 60:
                grid = QGridLayout()
                grid.setContentsMargins(0, 0, 0, 0)
                grid.setSpacing(3)
                for idx, val in enumerate(unique_vals):
                    btn = QPushButton(val)
                    btn.setObjectName("valBtn")
                    btn.setCheckable(True)
                    btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                    btn.toggled.connect(lambda _checked: self.changed.emit())
                    self._value_buttons.append(btn)
                    grid.addWidget(btn, idx // 2, idx % 2)
                body_layout.addLayout(grid)
            else:
                # Full searchable checkable list — zero truncation for >60 unique values!
                self._val_list = QListWidget()
                self._val_list.setMaximumHeight(170)
                self._val_list.blockSignals(True)
                for val in unique_vals:
                    it = QListWidgetItem(val)
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(Qt.CheckState.Unchecked)
                    self._val_list.addItem(it)
                self._val_list.blockSignals(False)
                self._val_list.itemChanged.connect(lambda _it: self.changed.emit())
                body_layout.addWidget(self._val_list)

        root.addWidget(self._body)
        self.apply_theme(get_current_theme())

    def apply_theme(self, theme: str) -> None:
        is_dark = str(theme).lower() == "dark"
        if is_dark:
            self.setStyleSheet(
                """
                _FilterCard { background: #1e293b; border: 1px solid #334155; border-radius: 4px; }
                QPushButton#joinBtn { background: #172554; color: #93c5fd; border: 1px solid #3b82f6; border-radius: 3px; font-size: 10px; font-weight: 600; padding: 1px 6px; }
                QPushButton#valBtn { background: #0f172a; color: #e2e8f0; border: 1px solid #475569; border-radius: 3px; padding: 2px 6px; font-size: 11px; text-align: left; }
                QPushButton#valBtn:checked { background: #2563eb; color: #ffffff; border-color: #3b82f6; }
                """
            )
            self._toggle_btn.setStyleSheet("text-align: left; font-weight: 600; font-size: 11px; color: #f1f5f9; padding: 0px;")
        else:
            self.setStyleSheet(
                """
                _FilterCard { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 4px; }
                QPushButton#joinBtn { background: #eff6ff; color: #1d4ed8; border: 1px solid #93c5fd; border-radius: 3px; font-size: 10px; font-weight: 600; padding: 1px 6px; }
                QPushButton#valBtn { background: #f8fafc; color: #1e293b; border: 1px solid #cbd5e1; border-radius: 3px; padding: 2px 6px; font-size: 11px; text-align: left; }
                QPushButton#valBtn:checked { background: #2563eb; color: #ffffff; border-color: #1d4ed8; }
                """
            )
            self._toggle_btn.setStyleSheet("text-align: left; font-weight: 600; font-size: 11px; color: #0f172a; padding: 0px;")

    def set_show_join(self, show: bool) -> None:
        self._join_btn.setVisible(show)

    def _toggle_join(self) -> None:
        self.join_op = "OR" if self.join_op == "AND" else "AND"
        self._join_btn.setText(self.join_op)
        self.changed.emit()

    def _toggle_collapse(self) -> None:
        self._collapsed = not self._collapsed
        self._body.setVisible(not self._collapsed)
        prefix = "▸" if self._collapsed else "▾"
        txt = self._toggle_btn.text()
        self._toggle_btn.setText(f"{prefix}{txt[1:]}")

    def _on_range_changed(self) -> None:
        self._range_modified = True
        self.changed.emit()

    def _filter_value_buttons(self, text: str) -> None:
        query = text.strip().lower()
        for btn in self._value_buttons:
            btn.setVisible(not query or query in btn.text().lower())
        if self._val_list is not None:
            for i in range(self._val_list.count()):
                it = self._val_list.item(i)
                it.setHidden(bool(query) and query not in it.text().lower())

    def get_state(self) -> dict[str, object]:
        if self.col_type == "Numeric":
            return {
                "col_name": self.col_name,
                "join_op": self.join_op,
                "range_modified": self._range_modified,
                "min_val": self._min_spin.value() if self._min_spin is not None else None,
                "max_val": self._max_spin.value() if self._max_spin is not None else None,
            }
        selected = sorted(self._get_selected_values())
        return {"col_name": self.col_name, "join_op": self.join_op, "selected_values": selected}

    def apply_state(self, state: dict[str, object]) -> None:
        if self.col_type == "Numeric":
            if state.get("range_modified") and self._min_spin is not None and self._max_spin is not None:
                self._min_spin.blockSignals(True)
                self._max_spin.blockSignals(True)
                if state.get("min_val") is not None:
                    self._min_spin.setValue(float(state["min_val"]))  # type: ignore[arg-type]
                if state.get("max_val") is not None:
                    self._max_spin.setValue(float(state["max_val"]))  # type: ignore[arg-type]
                self._min_spin.blockSignals(False)
                self._max_spin.blockSignals(False)
                self._range_modified = True
            return
        sel_set = {str(v) for v in (state.get("selected_values") or [])}  # type: ignore[union-attr]
        for btn in self._value_buttons:
            btn.blockSignals(True)
            btn.setChecked(btn.text() in sel_set)
            btn.blockSignals(False)
        if self._val_list is not None:
            self._val_list.blockSignals(True)
            for i in range(self._val_list.count()):
                it = self._val_list.item(i)
                it.setCheckState(Qt.CheckState.Checked if it.text() in sel_set else Qt.CheckState.Unchecked)
            self._val_list.blockSignals(False)

    def _get_selected_values(self) -> set[str]:
        selected = {b.text() for b in self._value_buttons if b.isChecked()}
        if self._val_list is not None:
            for i in range(self._val_list.count()):
                it = self._val_list.item(i)
                if it.checkState() == Qt.CheckState.Checked:
                    selected.add(it.text())
        return selected

    def card_mask(self, df: pd.DataFrame) -> pd.Series:
        """Compute boolean mask for this card against df."""
        if self.col_name not in df.columns:
            return pd.Series(True, index=df.index, dtype=bool)
        if self.col_type == "Numeric":
            if not self._range_modified or self._min_spin is None or self._max_spin is None:
                return pd.Series(True, index=df.index, dtype=bool)
            s = pd.to_numeric(df[self.col_name], errors="coerce")
            lo = self._min_spin.value()
            hi = self._max_spin.value()
            return ((s >= lo) & (s <= hi)).fillna(False)

        selected = self._get_selected_values()
        if not selected:
            return pd.Series(True, index=df.index, dtype=bool)
        s = df[self.col_name]
        return s.notna() & s.astype(str).isin(selected)


class JMPLocalDataFilterPanel(QFrame):
    """JMP-style Local Data Filter panel with AND/OR card groups and Inverse toggle."""

    filterChanged = Signal()

    def __init__(self, model: JMPDataTableModel, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model = model
        self._cards: list[_FilterCard] = []
        self._favorites: dict[str, list[tuple[str, str]]] = {}
        self._body_collapsed = False

        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(230)
        self.setStyleSheet(
            """
            JMPLocalDataFilterPanel {
                background: #f8fafc;
                border: 1px solid #cbd5e1;
                border-radius: 4px;
            }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Header row: ▾ Local Data Filter | Clear | Favorites | Inverse
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)

        self._title_btn = QPushButton(f"▾ {tr('lf_title', get_current_language())}")
        self._title_btn.setFlat(True)
        get_language_bus().languageChanged.connect(self._apply_language)
        self.destroyed.connect(self._disconnect_lang)
        self._title_btn.setStyleSheet(
            "text-align: left; font-weight: 700; font-size: 12px; color: #0f172a; padding: 0px;"
        )
        self._title_btn.clicked.connect(self._toggle_panel_body)
        header.addWidget(self._title_btn, 1)

        lg = get_current_language()
        self._clear_btn = QPushButton(tr("btn_clear", lg))
        self._clear_btn.setFixedHeight(22)
        self._clear_btn.clicked.connect(self.clear_filters)
        header.addWidget(self._clear_btn)

        self._fav_btn = QPushButton(tr("lf_fav", lg))
        self._fav_btn.setFixedHeight(22)
        self._fav_btn.clicked.connect(self._open_favorites_menu)
        header.addWidget(self._fav_btn)

        self._inverse_chk = QCheckBox(tr("lf_inverse", lg))
        self._inverse_chk.toggled.connect(lambda _c: self.filterChanged.emit())
        header.addWidget(self._inverse_chk)

        root.addLayout(header)

        # Collapsible body container
        self._body_widget = QWidget()
        body = QVBoxLayout(self._body_widget)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(6)

        # Add Filter Columns box
        add_box = QFrame()
        add_box.setFrameShape(QFrame.Shape.StyledPanel)
        add_box.setStyleSheet(
            "QFrame { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 4px; }"
        )
        add_layout = QVBoxLayout(add_box)
        add_layout.setContentsMargins(6, 6, 6, 6)
        add_layout.setSpacing(4)

        add_hdr = QHBoxLayout()
        add_hdr.setContentsMargins(0, 0, 0, 0)
        add_hdr.setSpacing(4)
        add_lbl = QLabel(tr("lf_add_cols", get_current_language()))
        add_lbl.setStyleSheet("font-weight: 600; font-size: 11px; color: #334155; border: none;")
        add_hdr.addWidget(add_lbl, 1)

        self._add_btn = QPushButton("+")
        self._add_btn.setFixedSize(22, 20)
        self._add_btn.setToolTip("Add selected column as filter (AND)")
        self._add_btn.clicked.connect(lambda: self._add_selected_column("AND"))
        add_hdr.addWidget(self._add_btn)

        self._and_btn = QPushButton("AND")
        self._and_btn.setFixedHeight(20)
        self._and_btn.setToolTip("Add selected column with AND")
        self._and_btn.clicked.connect(lambda: self._add_selected_column("AND"))
        add_hdr.addWidget(self._and_btn)

        self._or_btn = QPushButton("OR")
        self._or_btn.setFixedHeight(20)
        self._or_btn.setToolTip("Add selected column with OR")
        self._or_btn.clicked.connect(lambda: self._add_selected_column("OR"))
        add_hdr.addWidget(self._or_btn)

        add_layout.addLayout(add_hdr)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText(tr("lf_search_cols", get_current_language()))
        self._search_edit.textChanged.connect(self._populate_column_list)
        add_layout.addWidget(self._search_edit)

        self._col_list = QListWidget()
        self._col_list.setMaximumHeight(130)
        self._col_list.itemDoubleClicked.connect(
            lambda item: self.add_filter_column(item.data(Qt.ItemDataRole.UserRole), "AND")
        )
        add_layout.addWidget(self._col_list)

        body.addWidget(add_box)

        # Scroll area for filter cards
        self._cards_scroll = QScrollArea()
        self._cards_scroll.setWidgetResizable(True)
        self._cards_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._cards_container = QWidget()
        self._cards_layout = QVBoxLayout(self._cards_container)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(6)
        self._cards_layout.addStretch(1)
        self._cards_scroll.setWidget(self._cards_container)
        body.addWidget(self._cards_scroll, 1)

        root.addWidget(self._body_widget, 1)

        self._populate_column_list()
        self._model.dataChanged.connect(self._populate_column_list)
        get_theme_bus().themeChanged.connect(self.apply_theme)
        self._add_box = add_box
        self._add_lbl = add_lbl
        self.apply_theme(get_current_theme())
        disable_wheel_on_combos(self)

    def apply_theme(self, theme: str) -> None:
        is_dark = str(theme).lower() == "dark"
        if is_dark:
            self.setStyleSheet("JMPLocalDataFilterPanel { background: #0f172a; border: 1px solid #334155; border-radius: 4px; }")
            self._title_btn.setStyleSheet("text-align: left; font-weight: 700; font-size: 12px; color: #f1f5f9; padding: 0px;")
            self._add_box.setStyleSheet("QFrame { background: #1e293b; border: 1px solid #334155; border-radius: 4px; }")
            self._add_lbl.setStyleSheet("font-weight: 600; font-size: 11px; color: #e2e8f0; border: none;")
        else:
            self.setStyleSheet("JMPLocalDataFilterPanel { background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 4px; }")
            self._title_btn.setStyleSheet("text-align: left; font-weight: 700; font-size: 12px; color: #0f172a; padding: 0px;")
            self._add_box.setStyleSheet("QFrame { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 4px; }")
            self._add_lbl.setStyleSheet("font-weight: 600; font-size: 11px; color: #334155; border: none;")
        for card in self._cards:
            card.apply_theme(theme)

    def disconnect_signals(self) -> None:
        try:
            self._model.dataChanged.disconnect(self._populate_column_list)
        except Exception:
            pass
        try:
            get_theme_bus().themeChanged.disconnect(self.apply_theme)
        except Exception:
            pass

    def _disconnect_lang(self, *_args) -> None:
        try:
            get_language_bus().languageChanged.disconnect(self._apply_language)
        except Exception:
            pass

    def _apply_language(self, lang: str | None = None) -> None:
        lg = str(lang) if lang else get_current_language()
        arrow = "▸" if self._body_collapsed else "▾"
        self._title_btn.setText(f"{arrow} {tr('lf_title', lg)}")
        self._clear_btn.setText(tr("btn_clear", lg))
        self._fav_btn.setText(tr("lf_fav", lg))
        self._inverse_chk.setText(tr("lf_inverse", lg))
        self._add_lbl.setText(tr("lf_add_cols", lg))
        self._search_edit.setPlaceholderText(tr("lf_search_cols", lg))
        for card in self._cards:
            if hasattr(card, "_lbl_min"):
                card._lbl_min.setText(tr("lf_min", lg))
                card._lbl_max.setText(tr("lf_max", lg))
            if card._val_search is not None:
                card._val_search.setPlaceholderText(tr("lf_search_vals", lg))

    def _toggle_panel_body(self) -> None:
        self._body_collapsed = not self._body_collapsed
        self._body_widget.setVisible(not self._body_collapsed)
        arrow = "▸" if self._body_collapsed else "▾"
        self._title_btn.setText(f"{arrow} {tr('lf_title', get_current_language())}")

    def _populate_column_list(self) -> None:
        query = self._search_edit.text().strip().lower()
        self._col_list.clear()
        for col in self._model.df.columns:
            col_name = str(col)
            if query and query not in col_name.lower():
                continue
            col_type = self._model.column_types.get(col_name, "Character")
            item = QListWidgetItem(make_column_icon(col_type), col_name)
            item.setData(Qt.ItemDataRole.UserRole, col_name)
            self._col_list.addItem(item)

    def _add_selected_column(self, join_op: str = "AND") -> None:
        item = self._col_list.currentItem()
        if item is None:
            return
        col = item.data(Qt.ItemDataRole.UserRole)
        if col:
            self.add_filter_column(str(col), join_op=join_op)

    def _open_favorites_menu(self) -> None:
        menu = QMenu(self)
        save_act = menu.addAction("Save Current as Favorite")
        save_act.setEnabled(bool(self._cards))
        save_act.triggered.connect(self._save_current_favorite)
        if self._favorites:
            menu.addSeparator()
            for name, spec in self._favorites.items():
                act = menu.addAction(f"Load: {name}")
                act.triggered.connect(lambda _checked=False, s=spec: self._load_favorite(s))
        menu.exec(self._fav_btn.mapToGlobal(self._fav_btn.rect().bottomLeft()))

    def _save_current_favorite(self) -> None:
        idx = len(self._favorites) + 1
        card_states = [c.get_state() for c in self._cards]
        if card_states:
            names = [str(s["col_name"]) for s in card_states[:2]]
            label = f"Filter {idx} ({', '.join(names)})"
            self._favorites[label] = {
                "inverse": bool(self._inverse_chk.isChecked()),
                "cards": card_states,
            }  # type: ignore[assignment]

    def _load_favorite(self, spec: object) -> None:
        self.clear_filters()
        if isinstance(spec, dict):
            cards_spec = spec.get("cards") or []
            inv = bool(spec.get("inverse", False))
        else:
            cards_spec = [{"col_name": col, "join_op": jop} for col, jop in spec]  # type: ignore[union-attr]
            inv = False
        for c_state in cards_spec:
            col = str(c_state["col_name"])
            jop = str(c_state.get("join_op", "AND"))
            self.add_filter_column(col, join_op=jop)
            if self._cards and self._cards[-1].col_name == col:
                self._cards[-1].apply_state(c_state)
        self._inverse_chk.setChecked(inv)
        self.filterChanged.emit()

    def add_filter_column(self, col: str, join_op: str = "AND") -> None:
        """Add a filter card for col with the specified join operator ('AND' or 'OR')."""
        if col not in self._model.df.columns:
            return
        col_type = self._model.column_types.get(col, "Character")
        card = _FilterCard(
            col_name=col,
            col_type=col_type,
            series=self._model.df[col],
            join_op=join_op,
            show_join=len(self._cards) > 0,
            parent=self._cards_container,
        )
        card.changed.connect(self.filterChanged.emit)
        card.removed.connect(self._remove_card)
        self._cards.append(card)
        # Insert before trailing stretch
        self._cards_layout.insertWidget(self._cards_layout.count() - 1, card)
        self._refresh_card_joins()
        self.filterChanged.emit()

    def _remove_card(self, card: _FilterCard) -> None:
        if card in self._cards:
            self._cards.remove(card)
        self._cards_layout.removeWidget(card)
        card.deleteLater()
        self._refresh_card_joins()
        self.filterChanged.emit()

    def _refresh_card_joins(self) -> None:
        for i, card in enumerate(self._cards):
            card.set_show_join(i > 0)

    def clear_filters(self) -> None:
        """Remove all active filter cards and reset Inverse."""
        for card in self._cards:
            self._cards_layout.removeWidget(card)
            card.deleteLater()
        self._cards.clear()
        if self._inverse_chk.isChecked():
            self._inverse_chk.blockSignals(True)
            self._inverse_chk.setChecked(False)
            self._inverse_chk.blockSignals(False)
        self.filterChanged.emit()

    def has_active_filters(self) -> bool:
        """Return True when at least one filter card is active."""
        return bool(self._cards)

    def compute_mask(self, df: pd.DataFrame) -> pd.Series:
        """Return a boolean pd.Series aligned to df.index combining all cards with AND/OR and Inverse."""
        if not self._cards:
            return pd.Series(True, index=df.index, dtype=bool)

        groups: list[pd.Series] = []
        current_group: pd.Series | None = None

        for idx, card in enumerate(self._cards):
            m = card.card_mask(df)
            if idx == 0 or current_group is None:
                current_group = m
            elif card.join_op == "OR":
                groups.append(current_group)
                current_group = m
            else:
                current_group = current_group & m

        if current_group is not None:
            groups.append(current_group)

        combined = groups[0]
        for g in groups[1:]:
            combined = combined | g

        if self._inverse_chk.isChecked():
            return ~combined
        return combined

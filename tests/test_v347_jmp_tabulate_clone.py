"""Comprehensive regression tests for JMP Tabulate clone UI, tree pivot, and drag-drop."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QColor, QDrag
from PySide6.QtWidgets import QApplication, QDialog, QLabel

from jmp_icons import make_red_triangle_badge_icon, make_tabulate_toolbar_icon
from jmp_models import JMPDataTableModel
from jmp_tabulate import (
    JMP_COLUMN_MIME,
    JMP_NODE_MIME,
    JMP_STAT_MIME,
    TABULATE_STATISTICS,
    TABULATE_TOOLBAR_TOOLS,
    ChangeFormatDialog,
    DefaultStatisticsDialog,
    JMPTabulateWindow,
    _make_node,
    _normalize_display_name,
)
from ui_shared import set_app_theme


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _synthetic_df() -> pd.DataFrame:
    rows = []
    # Group counts: (A, X)=2, (A, Y)=3, (B, X)=4, (B, Y)=1 => total 10
    combos = [("A", "X", 2), ("A", "Y", 3), ("B", "X", 4), ("B", "Y", 1)]
    idx = 0
    for g1, g2, cnt in combos:
        for _ in range(cnt):
            idx += 1
            rows.append({
                "GroupA": g1,
                "GroupB": g2,
                "Status\n(Check)": "Pass",
                "Metric": float(idx * 2.0),
                "Wgt": float(idx),
                "Freq": 1,
                "Page": "P1" if idx <= 5 else "P2",
            })
    return pd.DataFrame(rows)


def test_tabulate_toolbar_and_badge_icons(qapp):
    assert len(TABULATE_TOOLBAR_TOOLS) == 12
    assert "Reset View" not in TABULATE_TOOLBAR_TOOLS
    for name in TABULATE_TOOLBAR_TOOLS:
        ico = make_tabulate_toolbar_icon(name, 20)
        assert not ico.isNull()
        pm = ico.pixmap(20, 20)
        assert pm.width() >= 20 and pm.height() >= 20
    badge = make_red_triangle_badge_icon(14)
    assert not badge.isNull()


def test_empty_vs_populated_state_machine_and_recall_undo(qapp):
    model = JMPDataTableModel(df=_synthetic_df(), name="SynthSheet")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()

    # Window title & toolbar count
    assert win.windowTitle() == "SynthSheet - Tabulate"
    assert len(win._toolbar_buttons) == 12
    assert "Reset View" not in win._toolbar_buttons

    # Empty state parity
    assert win.cmb_mode.isVisible() is True
    assert win.cmb_mode.currentText() == "Interactive table"
    assert win.btn_recall.text() == "Recall"
    assert win.btn_recall.isEnabled() is True
    assert win.btn_start_over.isEnabled() is False
    assert win.btn_done.isEnabled() is False
    assert win.btn_change_format.isEnabled() is False
    assert win._right_stack.currentIndex() == 0
    assert win.chk_include_missing.isChecked() is False
    assert win.chk_order_by_count.isChecked() is False
    assert win.chk_add_agg_stats.isChecked() is False

    # Populate via tree API -> Populated state parity
    r_tree = [_make_node("col", "GroupA", [_make_node("col", "GroupB")]), _make_node("all", "All")]
    c_tree = [_make_node("col", "Status\n(Check)", [_make_node("stat", "N")]), _make_node("stat", "% of Total")]
    win.set_trees(r_tree, c_tree)
    qapp.processEvents()

    assert win.cmb_mode.isVisible() is False
    assert win.btn_recall.text() == "Undo"
    assert win.btn_recall.isEnabled() is True
    assert win.btn_start_over.isEnabled() is True
    assert win.btn_done.isEnabled() is True
    assert win.btn_change_format.isEnabled() is True
    assert win._right_stack.currentIndex() == 1
    assert win._live_row_drop_zone.isVisible() is False
    assert win._live_col_drop_zone.isVisible() is False

    # Start Over -> Empty state, then Recall restores populated spec
    win.btn_start_over.click()
    qapp.processEvents()
    assert win._right_stack.currentIndex() == 0
    assert win.btn_recall.text() == "Recall"
    assert win.btn_done.isEnabled() is False

    win.btn_recall.click()
    qapp.processEvents()
    assert win._right_stack.currentIndex() == 1
    assert win.result_table.rowCount() >= 5
    win.close()


def test_22_statistics_elide_middle_and_no_header(qapp):
    model = JMPDataTableModel(df=_synthetic_df(), name="StatsCheck")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()

    expected_22 = (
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
    assert TABULATE_STATISTICS == expected_22
    assert win.stat_list.count() == 22
    assert [win.stat_list.item(i).text() for i in range(22)] == list(expected_22)
    assert win.stat_list.textElideMode() == Qt.TextElideMode.ElideMiddle
    # No "Statistics" header label inside sidebar
    all_labels = [lbl.text() for lbl in win.sidebar.findChildren(QLabel)]
    assert "Statistics" not in all_labels
    # Role drop fields have no placeholder text
    assert win.freq_drop.placeholderText() == ""
    assert win.weight_drop.placeholderText() == ""
    assert win.page_drop.placeholderText() == ""
    win.close()


def test_newline_normalization_preserves_raw_columns(qapp):
    df = _synthetic_df()
    model = JMPDataTableModel(df=df, name="NLTest")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()

    assert "Status\n(Check)" in model.df.columns
    assert _normalize_display_name("Status\n(Check)") == "Status(Check)"
    items = [win.col_list.item(i) for i in range(win.col_list.count())]
    assert len(items) == len(df.columns)
    match = [it for it in items if it.data(Qt.ItemDataRole.UserRole) == "Status\n(Check)"]
    assert len(match) == 1
    assert match[0].text() == "Status(Check)"
    win.close()


def test_sibling_nested_tree_and_all_summary_node(qapp):
    model = JMPDataTableModel(df=_synthetic_df(), name="TreePivot")
    win = JMPTabulateWindow(model)
    win.show()
    # Explicit All node works even when chk_add_agg_stats is UNCHECKED
    assert win.chk_add_agg_stats.isChecked() is False
    r_tree = [_make_node("col", "GroupA", [_make_node("col", "GroupB")]), _make_node("all", "All")]
    c_tree = [_make_node("col", "Status\n(Check)", [_make_node("stat", "N")]), _make_node("stat", "% of Total")]
    win.set_trees(r_tree, c_tree)
    qapp.processEvents()

    tbl = win.result_table
    # 3 header rows + 4 data rows + 1 All row = 8 rows; 4 cols
    assert tbl.rowCount() == 8
    assert tbl.columnCount() == 4
    # Merged 2x2 top-left empty corner
    assert tbl.rowSpan(0, 0) == 2 and tbl.columnSpan(0, 0) == 2
    # Merged 2x1 empty cell above sibling "% of Total"
    assert tbl.rowSpan(0, 3) == 2 and tbl.columnSpan(0, 3) == 1
    assert tbl.item(0, 2).text() == "Status(Check)"
    assert tbl.item(1, 2).text() == "Pass"
    assert tbl.item(2, 0).text() == "GroupA"
    assert tbl.item(2, 1).text() == "GroupB"
    assert tbl.item(2, 2).text() == "N"
    assert tbl.item(2, 3).text() == "% of Total"
    # Verify data values & percentages
    assert tbl.item(3, 2).text() == "2" and tbl.item(3, 3).text() == "20.00%"
    assert tbl.item(4, 2).text() == "3" and tbl.item(4, 3).text() == "30.00%"
    assert tbl.item(5, 2).text() == "4" and tbl.item(5, 3).text() == "40.00%"
    assert tbl.item(6, 2).text() == "1" and tbl.item(6, 3).text() == "10.00%"
    # All row repeats "All" across row-group columns & regular non-bold font
    assert tbl.item(7, 0).text() == "All" and tbl.item(7, 1).text() == "All"
    assert tbl.item(7, 2).text() == "10" and tbl.item(7, 3).text() == "100.00%"
    assert tbl.item(7, 2).font().bold() is False
    assert tbl.item(3, 2).font().bold() is False
    assert tbl.item(2, 2).font().bold() is True
    # Export grid compatibility
    grid = win.get_table_export_grid()
    assert grid is not None and grid["rows"] == 8 and grid["cols"] == 4
    win.close()


def test_independent_empty_drop_zone_visibility(qapp):
    model = JMPDataTableModel(df=_synthetic_df(), name="IndZones")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()

    # Only Rows populated -> Column drop zone stays visible!
    win.set_trees([_make_node("col", "GroupA")], [])
    qapp.processEvents()
    assert win._live_row_drop_zone.isVisible() is False
    assert win._live_col_drop_zone.isVisible() is True

    # Only Columns populated -> Row drop zone stays visible!
    win.set_trees([], [_make_node("col", "Status\n(Check)")])
    qapp.processEvents()
    assert win._live_row_drop_zone.isVisible() is True
    assert win._live_col_drop_zone.isVisible() is False

    # Both populated -> Both live empty zones hidden
    win.set_trees([_make_node("col", "GroupA")], [_make_node("col", "Status\n(Check)")])
    qapp.processEvents()
    assert win._live_row_drop_zone.isVisible() is False
    assert win._live_col_drop_zone.isVisible() is False
    win.close()


def test_internal_drags_have_no_text_plain_mime_and_drag_out_deletes(qapp, monkeypatch):
    model = JMPDataTableModel(df=_synthetic_df(), name="MimeTest")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()

    captured_mimes: list[QMimeData] = []

    def _fake_exec(self_drag, *_args, **_kwargs):
        captured_mimes.append(self_drag.mimeData())
        return Qt.DropAction.IgnoreAction

    monkeypatch.setattr(QDrag, "exec", _fake_exec)

    win.col_list.setCurrentRow(0)
    win.col_list.startDrag(Qt.DropAction.CopyAction)
    assert len(captured_mimes) == 1
    assert captured_mimes[-1].hasFormat(JMP_COLUMN_MIME)
    assert not captured_mimes[-1].hasText()

    win.stat_list.setCurrentRow(0)
    win.stat_list.startDrag(Qt.DropAction.CopyAction)
    assert len(captured_mimes) == 2
    assert captured_mimes[-1].hasFormat(JMP_STAT_MIME)
    assert not captured_mimes[-1].hasText()

    # Drag-out-to-delete on populated node
    n_col = _make_node("col", "GroupA")
    n_stat = _make_node("stat", "N")
    win.set_trees([n_col], [n_stat])
    qapp.processEvents()
    assert len(win._col_tree) == 1
    win._on_node_dragged_out("col", n_stat["id"])
    qapp.processEvents()
    assert len(win._col_tree) == 0
    assert win._live_col_drop_zone.isVisible() is True

    # Role drop field drag-in & clear via key
    win.freq_drop.set_column_name("Freq")
    assert win.freq_drop.column_name() == "Freq"
    win.freq_drop.clear_column()
    assert win.freq_drop.column_name() == ""
    win.close()


def test_done_mode_locks_editing_and_dialogs_work(qapp):
    model = JMPDataTableModel(df=_synthetic_df(), name="DoneTest")
    win = JMPTabulateWindow(model)
    win.show()
    win.set_trees([_make_node("col", "GroupA")], [_make_node("stat", "N"), _make_node("stat", "% of Total")])
    qapp.processEvents()

    # Done collapses sidebar and locks drops
    win.btn_done.click()
    qapp.processEvents()
    assert win.sidebar.isHidden() is True
    assert win.btn_show_controls.isVisible() is True
    assert win.result_table._locked is True
    assert win.freq_drop._locked is True

    # Attempted drop while locked is ignored
    win._on_node_dragged_out("row", win._row_tree[0]["id"])
    assert len(win._row_tree) == 1

    # Show Controls unlocks
    win.btn_show_controls.click()
    qapp.processEvents()
    assert win.sidebar.isHidden() is False
    assert win.result_table._locked is False

    # Dialogs construct & return valid configs
    ds_dlg = DefaultStatisticsDialog(["N"], ["Mean"], 75.0, parent=win)
    assert ds_dlg.selected_cat_stats() == ["N"]
    assert ds_dlg.quantile_pct() == 75.0
    ds_dlg.close()

    cf_dlg = ChangeFormatDialog(win._format_cfg, parent=win)
    cf_dlg.spn_pct_dec.setValue(1)
    win._format_cfg = cf_dlg.format_config()
    cf_dlg.close()
    win._recompute_table()
    assert win.result_table.item(1, 2).text().endswith("%")
    assert ".0%" in win.result_table.item(1, 2).text() or win.result_table.item(1, 2).text().count(".") == 1
    assert len(win.result_table.item(1, 2).text().split(".")[1]) == 2  # 1 digit + "%"
    win.close()


def test_missing_stats_calculations_and_n1_nan(qapp):
    df = pd.DataFrame({"G": ["A", "A", "A", "A"], "X": [1.0, 2.0, 4.0, 8.0], "W": [2.0, 3.0, 5.0, 10.0]})
    model = JMPDataTableModel(df=df, name="StatMath")
    win = JMPTabulateWindow(model)
    assert win._compute_stat_value("Sum Wgt", df, "X", 4.0, 4.0, 4.0, weight_col="W") == pytest.approx(20.0)
    assert win._compute_stat_value("Median Absolute Deviation", df, "X", 4.0, 4.0, 4.0) == pytest.approx(1.5)
    assert win._compute_stat_value("Geometric Mean", df, "X", 4.0, 4.0, 4.0) == pytest.approx((1 * 2 * 4 * 8) ** 0.25)
    assert win._compute_stat_value("Interquartile Range", df, "X", 4.0, 4.0, 4.0) == pytest.approx(3.25)
    assert win._compute_stat_value("Quantiles", df, "X", 4.0, 4.0, 4.0) == pytest.approx(3.0)

    df1 = pd.DataFrame({"G": ["A"], "X": [5.0]})
    for st in ("Std Dev", "Variance", "Std Err"):
        assert np.isnan(win._compute_stat_value(st, df1, "X", 1.0, 1.0, 1.0))

    # Theme switching sanity
    set_app_theme("dark", qapp)
    qapp.processEvents()
    set_app_theme("light", qapp)
    qapp.processEvents()
    win.close()


def test_open_right_border_topology_in_rendered_pixmap(qapp):
    model = JMPDataTableModel(df=_synthetic_df(), name="BorderTest")
    win = JMPTabulateWindow(model)
    win.show()
    r_tree = [_make_node("col", "GroupA", [_make_node("col", "GroupB")]), _make_node("all", "All")]
    c_tree = [_make_node("col", "Status\n(Check)", [_make_node("stat", "N")]), _make_node("stat", "% of Total")]
    win.set_trees(r_tree, c_tree)
    qapp.processEvents()

    pm = win.render_table_pixmap(dpr=1.0)
    assert not pm.isNull()
    img = pm.toImage()
    # Find rightmost vertical dark line in upper header band (closed right border)
    pad = 10
    upper_y = pad + 8
    right_x = -1
    for x in range(img.width() - 1, img.width() // 2, -1):
        if QColor(img.pixel(x, upper_y)).red() < 120:
            right_x = x
            break
    assert right_x > img.width() // 2
    # At the same x coordinate in a data row (middle of row 3), far-right border must be OPEN (canvas bg #f7f8f3 / #ffffff)
    data_y = int(img.height() * 0.65)
    assert QColor(img.pixel(right_x, data_y)).red() > 220
    # Zero zebra striping: data rows & All row have pure #ffffff background inside interior empty spot
    assert QColor(img.pixel(pad + 55, data_y)).name().lower() == "#ffffff"
    win.close()


def test_regression_nan_grouping_n_missing_mime_nested_all_and_escape_cancel(qapp, monkeypatch):
    from PySide6.QtCore import QEvent, QPoint, QPointF
    from PySide6.QtGui import QCursor, QMouseEvent

    df = pd.DataFrame({
        "G1": ["A", "A", "B", "B", np.nan, "C"],
        "G2": ["X", "Y", "X", "Y", "X", "Z"],
        "Cat": ["Pass", "Fail", "Pass", "Pass", "Fail", "Pass"],
        "Metric": [1.0, 2.0, 4.0, 8.0, 16.0, 32.0],
        "Frq": [3, 2, 1, 4, 2, 5],
    })
    model = JMPDataTableModel(df=df, name="RegFixes")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()

    # 1. Include missing for grouping columns must NOT crash on NaN (pandas Categorical bug)
    win.chk_include_missing.setChecked(True)
    win.set_trees([_make_node("col", "G1")], [_make_node("stat", "N")])
    qapp.processEvents()
    row_labels = [win.result_table.item(r, 0).text() for r in range(1, win.result_table.rowCount())]
    assert "Missing" in row_labels
    win.chk_include_missing.setChecked(False)

    # 2. N Missing on non-numeric (Character) column returns exact missing count (1), NOT len(df) (6)
    assert win._compute_stat_value("N Missing", df, "G1", 6, 6, 6) == 1

    # 3. Dragging a column VALUE header cell emits JMP_COLUMN_MIME (not JMP_STAT_MIME) and no text/plain
    win.set_trees([_make_node("col", "G1")], [_make_node("col", "Cat", [_make_node("stat", "N")])])
    qapp.processEvents()
    val_meta = win.result_table._lookup_cell_meta(1, 1)
    assert val_meta is not None and val_meta["kind"] == "val"
    captured = {}

    def _fake_exec_inside(self_drag, *_a, **_k):
        md = self_drag.mimeData()
        captured["formats"] = md.formats()
        captured["has_text"] = md.hasText()
        return Qt.DropAction.IgnoreAction

    monkeypatch.setattr(QDrag, "exec", _fake_exec_inside)
    # 4. Escape-cancelling drag while cursor is INSIDE table viewport must NOT delete node
    rect_val = win.result_table.visualRect(win.result_table.model().index(1, 1))
    global_inside = win.result_table.viewport().mapToGlobal(rect_val.center())
    monkeypatch.setattr(QCursor, "pos", lambda: global_inside)
    win.result_table._drag_start_pos = rect_val.center()
    win.result_table._drag_source_meta = dict(val_meta)
    ev = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(rect_val.center() + QPoint(30, 0)),
        QPointF(global_inside + QPoint(30, 0)),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    win.result_table.mouseMoveEvent(ev)
    assert JMP_COLUMN_MIME in captured["formats"]
    assert JMP_STAT_MIME not in captured["formats"]
    assert captured["has_text"] is False
    assert len(win._col_tree) == 1  # Escape inside table kept node!

    # Dragging cursor OUTSIDE viewport deletes node
    global_outside = win.result_table.viewport().mapToGlobal(QPoint(-200, -200))
    monkeypatch.setattr(QCursor, "pos", lambda: global_outside)
    win.result_table._drag_start_pos = rect_val.center()
    win.result_table._drag_source_meta = dict(val_meta)
    win.result_table.mouseMoveEvent(ev)
    assert len(win._col_tree) == 0

    # 5. Nested All inside column branch totals parent slice, not full DataFrame
    win.set_trees(
        [_make_node("col", "G1")],
        [_make_node("col", "Cat", [_make_node("stat", "N"), _make_node("all", "All")])],
    )
    qapp.processEvents()
    # Header row 1: Fail (cols 1,2), Pass (cols 3,4); Row A (row 3) has 1 Fail, 1 Pass
    assert win.result_table.item(3, 1).text() == "1"  # Fail N
    assert win.result_table.item(3, 2).text() == "1"  # Fail All (slice total, not 2!)
    assert win.result_table.item(3, 3).text() == "1"  # Pass N
    assert win.result_table.item(3, 4).text() == "1"  # Pass All

    # 6. Numeric column dropped without stat children applies _default_num_stats (Mean)
    win._default_num_stats = ["Mean"]
    win.set_trees([_make_node("col", "Cat")], [_make_node("col", "Metric")])
    qapp.processEvents()
    assert win.result_table.columnCount() == 2
    assert win.result_table.item(1, 1).text() == "Mean"

    # 7. Order by count respects Freq column
    win.freq_drop.set_column_name("Frq")
    win.chk_order_by_count.setChecked(True)
    win.set_trees([_make_node("col", "G1")], [_make_node("stat", "N")])
    qapp.processEvents()
    # A=5, B=5, C=5 (with NaN skipped for C=5 -> wait: C has 1 row with Frq=5, A=3+2=5, B=1+4=5)
    # Use Cat instead: Pass=3+1+4+5=13, Fail=2+2=4 -> Pass first
    win.set_trees([_make_node("col", "Cat")], [_make_node("stat", "N"), _make_node("col", "Metric", [_make_node("stat", "Sum")])])
    qapp.processEvents()
    assert win.result_table.item(2, 0).text() == "Pass"
    assert win.result_table.item(3, 0).text() == "Fail"
    # Freq multiplies Sum: Fail has (2*2) + (16*2) = 36
    assert win.result_table.item(3, 2).text() == "36"

    # 8. Non-numeric column rejected on Freq/Weight role fields
    win.freq_drop.set_column_name("Cat")
    assert win.freq_drop.column_name() == "Frq"  # unchanged!
    win.weight_drop.set_column_name("Cat")
    assert win.weight_drop.column_name() == ""  # rejected!

    # 9. Sibling row columns display combined header instead of dropping second column name
    win.freq_drop.clear_column()
    win.chk_order_by_count.setChecked(False)
    win.set_trees([_make_node("col", "G1"), _make_node("col", "G2")], [_make_node("stat", "N")])
    qapp.processEvents()
    assert win.result_table.item(0, 0).text() == "G1 / G2"
    win.close()

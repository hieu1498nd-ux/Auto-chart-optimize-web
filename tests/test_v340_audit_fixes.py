"""Regression tests for Auto Charting Tool v3.4.0 comprehensive audit fixes."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QDialog, QSpinBox

from auto_pptx_report import (
    analyze_dataset_for_report,
    generate_auto_pptx_report,
    render_metric_chart_png,
)
from core.columnar_table import ColumnarTable, IndexedColumnView
from cosmetic_charts import _stats, auto_map_units
from flatness_heatmap import _build_3d_scan_surface
from i18n import tr
from jmp_axis_dialog import AxisSettings, JMPAxisSettingsDialog, JMPXAxisSettingsDialog
from jmp_data_table import SpecLimitsDialog
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_launcher import JMPLauncherWindow
from jmp_local_filter import JMPLocalDataFilterPanel
from jmp_models import JMPDataTableModel, stack_dataframe
from jmp_tabulate import JMPTabulateWindow
from run_app import REQUIRED_MODULES
from spec_ocr import evaluate_spec_formula, expand_spec_rows_to_dict


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_bug01_fuzzy_threshold_normalization_and_hidden_spinbox(qapp):
    meas = pd.DataFrame({"SN": ["ABC12345", "XYZ99999"], "Val": [1.0, 2.0]})
    mapping = pd.DataFrame({"SN": ["ABC12345", "DEF00000"], "Vendor": ["V1", "V2"]})
    out_frac, _ = auto_map_units(meas, mapping, "SN", "SN", fuzzy_threshold=0.85)
    out_pct, _ = auto_map_units(meas, mapping, "SN", "SN", fuzzy_threshold=85)
    assert out_frac["Vendor"].tolist() == out_pct["Vendor"].tolist()
    assert out_frac.loc[0, "Vendor"] == "V1"

    win = JMPLauncherWindow()
    assert isinstance(win.fuzzy_threshold, QSpinBox)
    assert not win.fuzzy_threshold.isVisible()
    assert win.fuzzy_threshold.minimum() == 50
    assert win.fuzzy_threshold.maximum() == 100
    assert win.fuzzy_threshold.value() == 85
    win.close()


def test_bug02_required_modules_clean():
    assert "pyqtgraph" not in REQUIRED_MODULES
    assert "python_calamine" in REQUIRED_MODULES
    assert "xlrd" in REQUIRED_MODULES


def test_bug03_tabulate_done_button_stays_visible(qapp):
    df = pd.DataFrame({"Vendor": ["A", "B", "A"], "Val": [1.0, 2.0, 3.0]})
    model = JMPDataTableModel(df=df, name="TabTest")
    win = JMPTabulateWindow(model)
    win.show()
    qapp.processEvents()
    # Populate table so Done is enabled (JMP disables Done in Empty state)
    win.row_drop_zone.set_entries([("col", "Vendor")])
    qapp.processEvents()
    assert win.btn_done.isVisible()
    assert win.btn_done.isEnabled()
    assert not win.sidebar.isHidden()
    win.btn_done.click()
    qapp.processEvents()
    assert win.sidebar.isHidden()
    assert win.btn_show_controls.isVisible()
    assert win.btn_show_controls.text() == "Show Controls"
    win.btn_show_controls.click()
    qapp.processEvents()
    assert not win.sidebar.isHidden()
    assert not win.btn_show_controls.isVisible()
    win.close()


def test_bug04_faceted_sharey_and_outside_nominal(qapp):
    rows = []
    for gx in ("FX", "EVW"):
        for gy in ("A", "B"):
            for i in range(6):
                rows.append({"GX": gx, "GY": gy, "SN": f"{gx}_{gy}_{i}", "P1": 0.1 + 0.02 * i, "P2": 0.12 + 0.01 * i})
    df = pd.DataFrame(rows)
    specs = {
        "P1": {"LSL": 0.0, "Target": 0.10, "USL": 0.30},
        "P2": {"LSL": 0.0, "Target": 0.10, "USL": 0.30},
    }
    m0 = JMPDataTableModel(df=df, name="FacNom", specs_by_col=specs, sn_column="SN")
    m1 = stack_dataframe(m0, ["P1", "P2"], output_name="S1")
    gb = JMPGraphBuilderWindow(m1)
    gb.set_zones({"X": "Label", "Y": "Data", "Group X": "GX", "Group Y": "GY"})
    gb.render_graph()
    axes = gb._rendered_axes
    assert axes is not None and axes.shape == (2, 2)
    y0 = axes[0, 0].get_ylim()
    y1 = axes[0, 1].get_ylim()
    assert pytest.approx(y0[0], abs=1e-6) == y1[0]
    assert pytest.approx(y0[1], abs=1e-6) == y1[1]
    left_texts = [t.get_text() for t in axes[0, 0].texts if "Nominal" in t.get_text()]
    assert any("0.1" in txt for txt in left_texts)
    gb.close()


def test_bug05_indexed_column_view_mixed_codes_and_empty():
    base = pd.DataFrame({"Cat": [1, "1", "2"], "Num": [10.0, 20.0, 30.0]})
    tbl = ColumnarTable.from_dataframe(base)
    view_empty = IndexedColumnView(tbl._columns["Num"], np.array([], dtype=np.int32))
    assert view_empty.get_numeric().size == 0
    view_cat = IndexedColumnView(tbl._columns["Cat"], np.array([0, 1, 2], dtype=np.int32))
    codes, labels = view_cat.get_codes()
    assert len(labels) == 2
    assert codes[0] == codes[1]

    tbl.meta["Cat"].value_labels = {"1": "One", "2": "Two"}
    codes_vl, labels_vl = tbl.get_codes("Cat")
    assert "One" in labels_vl
    assert len(codes_vl) == 3


def test_bug06_ordinal_and_empty_stack_lineage_and_meta():
    df = pd.DataFrame({"SN": ["S1", "S2"], "V": ["A", "B"], "P1": [1.0, 2.0], "P2": [3.0, 4.0]})
    m0 = JMPDataTableModel(df=df, name="M0", sn_column="SN")
    m0.set_modeling_type("V", "Ordinal")
    assert m0.column_types["V"] == "Character"

    m0.table.meta["V"].value_labels = {"A": "Alpha", "B": "Beta"}
    m1 = stack_dataframe(m0, ["P1", "P2"], output_name="M1")
    assert m1.parent_model is m0
    assert m1.stack_depth == 1
    assert m1.table.meta["V"].value_labels == {"A": "Alpha", "B": "Beta"}

    m_empty = JMPDataTableModel(df=df.iloc[0:0].copy(), name="Empty", sn_column="SN")
    m_empty_s = stack_dataframe(m_empty, ["P1", "P2"], output_name="EmptyS")
    assert m_empty_s.parent_model is m_empty
    assert m_empty_s.stack_depth == 1


def test_bug07_spec_ocr_pow_guard_and_range_prefix():
    assert evaluate_spec_formula("2**10") == 1024.0
    assert evaluate_spec_formula("2**99999") is None

    rows = [{"Start Point": "20AA", "End Point": "20AC", "USL": "1.0", "Target": "0.5", "LSL": "0.0"}]
    expanded = expand_spec_rows_to_dict(rows, ["10AA", "20AA", "20AB", "20AC"])
    assert "20AA" in expanded and "20AB" in expanded and "20AC" in expanded
    assert "10AA" not in expanded

    rev_rows = [{"Start Point": "20AC", "End Point": "20AA", "USL": "2.0", "Target": "1.0", "LSL": "0.0"}]
    rev_exp = expand_spec_rows_to_dict(rev_rows, ["20AA", "20AB", "20AC"])
    assert set(rev_exp.keys()) == {"20AA", "20AB", "20AC"}


def test_bug08_axis_and_spec_dialogs_validation(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    warnings: list[str] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: warnings.append(str(args[2] if len(args) > 2 else "")) or QMessageBox.StandardButton.Ok)

    s = AxisSettings(minimum=10.0, maximum=5.0)
    dlg_y = JMPAxisSettingsDialog(s, default_min=0.0, default_max=1.0)
    dlg_y._on_ok_validated()
    assert dlg_y.result() != QDialog.DialogCode.Accepted
    assert len(warnings) >= 1
    dlg_y.close()

    warnings.clear()
    s_log = AxisSettings(scale_type="Log", minimum=-1.0, maximum=5.0)
    dlg_x = JMPXAxisSettingsDialog(s_log, default_min=1.0, default_max=10.0)
    dlg_x._on_ok_validated()
    assert dlg_x.result() != QDialog.DialogCode.Accepted
    assert len(warnings) >= 1
    dlg_x.close()

    df = pd.DataFrame({"P1": [1.0, 2.0]})
    model = JMPDataTableModel(df=df, name="SpecVal")
    sdlg = SpecLimitsDialog(model)
    with pytest.raises(ValueError):
        sdlg._parse_float("inf")
    with pytest.raises(ValueError):
        sdlg._parse_float("nan")
    assert sdlg._parse_float("1.5") == 1.5
    sdlg.close()


def test_bug09_imp04_pptx_pagination_and_missing(tmp_path: Path):
    rows = []
    for i in range(6):
        gx = f"Vendor_{i}" if i < 5 else None
        rows.append({"SN": f"S{i}", "GX": gx, "GY": "T1", "20AA": 0.1 + 0.01 * i, "20AB": 0.2})
    df = pd.DataFrame(rows)
    model = JMPDataTableModel(df=df, name="Paginate", sn_column="SN")
    analysis = analyze_dataset_for_report(model)
    mg = analysis.metrics[0]
    out_pptx = tmp_path / "paginated.pptx"
    generate_auto_pptx_report(
        model,
        out_pptx,
        [mg],
        group_x="GX",
        group_y="GY",
        chart_kinds=["line"],
        include_tabulate=False,
    )
    from pptx import Presentation

    prs = Presentation(str(out_pptx))
    assert len(prs.slides) == 2  # 6 distinct GX values (5 + "(Missing)") -> 2 pages of <=4

    png_bytes = render_metric_chart_png(model, mg, chart_kind="line", group_x="GX", group_y="GY", page_suffix=" (1/2)")
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"


def test_bug13_points_and_line_distinct_widgets_and_hexbin(qapp):
    rng = np.random.default_rng(7)
    df = pd.DataFrame({"X": rng.normal(size=40), "Y": rng.normal(size=40), "Cat": ["A", "B"] * 20})
    model = JMPDataTableModel(df=df, name="GBWidgets")
    gb = JMPGraphBuilderWindow(model)
    gb.set_zones({"X": "Cat", "Y": "Y"})
    gb.set_active_elements(["Points", "Line"])
    assert gb.cb_summary_stat is not gb.cb_line_summary_stat
    assert gb.cb_err_interval is not gb.cb_line_err_interval
    assert gb.cb_summary_stat.parent() is not None
    assert gb.cb_line_summary_stat.parent() is not None

    gb.set_zones({"X": "X", "Y": "Y"})
    gb.set_active_elements(["Hexbin"])
    qapp.processEvents()
    assert gb._rendered_axes is not None
    assert len(gb._rendered_axes[0, 0].collections) >= 1
    gb.close()


def test_bug16_one_sided_cpk_ppk():
    vals = pd.Series([1.0, 2.2, 2.8, 4.1, 5.0])
    st_u = _stats(vals, lsl=None, usl=10.0)
    assert np.isfinite(st_u["Cpk"]) and np.isfinite(st_u["Ppk"])
    st_l = _stats(vals, lsl=0.0, usl=None)
    assert np.isfinite(st_l["Cpk"]) and np.isfinite(st_l["Ppk"])


def test_bug18_tabulate_single_row_std_nan(qapp):
    df = pd.DataFrame({"Grp": ["OnlyOne"], "Val": [5.0]})
    model = JMPDataTableModel(df=df, name="SingleTab")
    win = JMPTabulateWindow(model)
    for stat in ("Std Dev", "Variance", "Std Err"):
        v = win._compute_stat_value(stat, df, "Val", 1.0, 1.0, 1.0)
        assert np.isnan(v), f"Expected NaN for {stat} when N=1, got {v}"
    win.close()


def test_bug21_local_filter_gt60_and_state_roundtrip(qapp):
    cats = [f"C{i:03d}" for i in range(80)]
    df = pd.DataFrame({"Cat": cats, "Val": np.arange(80, dtype=float)})
    model = JMPDataTableModel(df=df, name="LFTest")
    panel = JMPLocalDataFilterPanel(model)
    panel.add_filter_column("Cat")
    assert len(panel._cards) == 1
    card = panel._cards[0]
    assert card._val_list.count() == 80
    from PySide6.QtCore import Qt

    card._val_list.item(0).setCheckState(Qt.CheckState.Checked)
    st = card.get_state()
    panel2 = JMPLocalDataFilterPanel(model)
    panel2.add_filter_column("Cat")
    panel2._cards[0].apply_state(st)
    assert panel2._cards[0]._val_list.count() == 80
    assert panel2._cards[0]._val_list.item(0).checkState() == Qt.CheckState.Checked
    panel.close()
    panel2.close()


def test_bug26_flatness_3d_all_nan_guard():
    z_grid = np.full((6, 6), np.nan, dtype=float)
    pc = (np.array([np.nan, np.nan]), np.array([np.nan, np.nan]), np.array([np.nan, np.nan]))
    gx, gy, gz = _build_3d_scan_surface(pc, z_grid, None, None, "Top Case")
    assert gx.shape == gy.shape == gz.shape
    assert np.all(np.isnan(gz))


def test_bug27_vendor_columns_filters_high_cardinality_numeric():
    df = pd.DataFrame({
        "SN": [f"S{i}" for i in range(40)],
        "Case_Temp_ID": np.linspace(0.0, 100.0, 40),
        "Bottom Case VEndor": ["FX", "EVW"] * 20,
        "20AA": np.linspace(0.1, 0.2, 40),
    })
    model = JMPDataTableModel(df=df, name="VendorCard", sn_column="SN")
    analysis = analyze_dataset_for_report(model)
    assert "Bottom Case VEndor" in analysis.vendor_columns
    assert "Case_Temp_ID" not in analysis.vendor_columns


def test_i18n_missing_keys_added():
    for lang in ("en", "vi", "zh"):
        for key in ("btn_build", "sec_export", "status_saved_report"):
            val = tr(key, lang, path="report.pdf")
            assert val != key and len(val.strip()) > 0

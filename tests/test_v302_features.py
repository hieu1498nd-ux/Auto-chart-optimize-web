"""Comprehensive unit & offscreen UI tests for v3.0.2 features (Items 1–10)."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication

from auto_charting_app import AutoChartingWindow
from jmp_data_table import JMPDataTableWindow
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_launcher import JMPLauncherWindow
from jmp_models import JMPDataTableModel
from spec_ocr import evaluate_spec_formula, expand_cos_codes, parse_spec_table_text
from ui_shared import get_current_theme, set_app_theme


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _sample_jmp_df() -> pd.DataFrame:
    return pd.DataFrame({
        "SN": [f"SN{i:02d}" for i in range(18)],
        "Housing Vendor": ["EVW", "EVW", "FX", "FX", "EVW", "FX"] * 3,
        "Top Case Vendor": ["EVW", "EVW", "EVW", "EVW", "EVW", "EVW"] * 3,
        "Label": ["12A", "12B", "12C", "12D", "12E", "12F"] * 3,
        "Data": [0.19, 0.20, 0.21, 0.22, 0.23, 0.24, 0.18, 0.19, 0.20, 0.21, 0.22, 0.25, 0.17, 0.21, 0.22, 0.20, 0.23, 0.26],
    })


def test_v302_balanced_y_axis_and_blank_when_empty(qapp):
    df = _sample_jmp_df()
    model = JMPDataTableModel(df=df, specs_by_col={"Data": {"LSL": 0.10, "Target": 0.20, "USL": 0.35}})
    gb = JMPGraphBuilderWindow(model)
    gb.set_zones({"X": "Label", "Y": "Data"})

    # Item 2: Blank when no element is selected
    gb.set_active_elements([])
    assert gb.get_active_elements() == []
    ax = gb.figure.axes[0]
    assert len(ax.collections) == 0
    # Only spec tolerance band patches may exist (no Bar/Area/Histogram/Violin patches)
    assert all(p.get_facecolor()[:3] != (0.3568627450980392, 0.4745098039215686, 0.7764705882352941) for p in ax.patches)

    # Item 1: Balanced Y-axis around data & spec bounds (not [0, 1.0])
    gb.set_active_elements(["Points"])
    ymin, ymax = gb.figure.axes[0].get_ylim()
    assert ymin < 0.10 and ymax > 0.35 and ymax < 0.55
    gb.close()


@pytest.mark.parametrize(
    "elem",
    ["Smoother", "Line of Fit", "Ellipse", "Contour", "Bar", "Area", "Histogram", "Pie", "Treemap"],
)
def test_v302_all_9_jmp_chart_types_mpl_and_pyqtgraph(qapp, elem):
    df = _sample_jmp_df()
    model = JMPDataTableModel(df=df, specs_by_col={"Data": {"LSL": 0.10, "Target": 0.20, "USL": 0.35}})
    gb = JMPGraphBuilderWindow(model)
    gb.set_zones({"X": "Label", "Y": "Data"})
    gb.set_active_elements([elem])
    assert len(gb.figure.axes) >= 1
    gb.close()


def test_v302_box_plot_plus_colored_line_by_vendor_and_empty_panels(qapp):
    df = pd.DataFrame({
        "SN": ["S1", "S1", "S2", "S2", "S3", "S3", "S4", "S4"],
        "Housing Vendor": ["EVW", "EVW", "FX", "FX", "EVW", "EVW", "FX", "FX"],
        "Top Case Vendor": ["EVW", "EVW", "EVW", "EVW", "EVW", "EVW", "EVW", "EVW"],
        "Label": ["12A", "12B", "12A", "12B", "12A", "12B", "12A", "12B"],
        "Data": [0.19, 0.21, 0.20, 0.23, 0.18, 0.20, 0.22, 0.24],
    })
    model = JMPDataTableModel(df=df)
    gb = JMPGraphBuilderWindow(model)
    # Item 10: Box Plot + Line + Color by Vendor
    gb.set_zones({"X": "Label", "Y": "Data", "Color": "Housing Vendor"})
    gb.set_active_elements(["Box Plot", "Line"])
    ax = gb.figure.axes[0]
    line_colors = {ln.get_color() for ln in ax.lines if len(ln.get_xdata()) == 2}
    assert len(line_colors) >= 2  # Distinct colors per vendor

    # Item 8: Empty vendor combination panel still framed & titled
    gb.set_zones({"X": "Label", "Y": "Data", "Group X": "Housing Vendor"})
    assert len(gb.figure.axes) == 2
    assert hasattr(gb, "btn_spec_limits")
    gb.close()


def test_v302_global_theme_sync_across_windows(qapp):
    set_app_theme("light", qapp)
    launcher = JMPLauncherWindow()
    launcher._suppress_close_prompt = True
    tbl_win = JMPDataTableWindow(JMPDataTableModel(df=_sample_jmp_df()))
    tbl_win._suppress_close_prompt = True

    set_app_theme("dark", qapp)
    qapp.processEvents()
    assert get_current_theme() == "dark"
    assert "☀" in launcher.btn_theme.text()
    assert "☀" in tbl_win.btn_theme.text()

    set_app_theme("light", qapp)
    qapp.processEvents()
    launcher.close()
    tbl_win.close()


def test_v302_fuzzy_jargon_removed_and_unified_classic_handoff(qapp):
    launcher = JMPLauncherWindow()
    launcher._suppress_close_prompt = True
    assert "fuzzy" not in launcher.fuzzy_enabled.text().lower()
    assert not launcher.fuzzy_threshold.isVisible()

    # Unified pre-mapped Classic Mode handoff
    classic = AutoChartingWindow()
    classic.load_pre_mapped_data(_sample_jmp_df(), specs_by_col={"Data": {"USL": 0.35, "LSL": 0.10}}, sn_column="SN")
    assert classic.data is not None and len(classic.data) == 18
    assert "Data" in classic._sheet_limits
    classic.close()
    launcher.close()


def test_v302_spec_ocr_formulas_cos_expansion_and_table_parser():
    assert np.isclose(evaluate_spec_formula("=0.56+0.44"), 1.0)
    assert np.isclose(evaluate_spec_formula("0.56 - 0.20"), 0.36)
    assert evaluate_spec_formula("invalid") is None

    pairs = expand_cos_codes("10AA-10AC, 10DE-10DG")
    assert pairs == [("10AA", "10AC"), ("10DE", "10DG")]

    sample_ocr = """
    DESCRIPTION | COS # | NOMINAL DIMENSION | +TOL | -TOL
    DISPLAY HOUSING TO TOPCASE GAP (REAR) 10AA-10AC, 10DE-10DG 0.56 0.44 0.20
    VALENCE WALL TO TOPCASE GAP 12A-12F 0.20 0.2 0.17
    """
    rows = parse_spec_table_text(sample_ocr)
    assert len(rows) == 3
    assert rows[0]["Start Point"] == "10AA" and rows[0]["End Point"] == "10AC"
    assert rows[0]["USL"] == "1" and rows[0]["LSL"] == "0.36"
    assert rows[2]["Start Point"] == "12A" and rows[2]["USL"] == "0.4"


def test_v302_round2_spec_ocr_col3_minus_tol_col4_nom_col5_plus_tol():
    from spec_ocr import reconstruct_table_lines_from_boxes

    # Simulated Apple Vision bounding-box lines (y_mid, x_min, text)
    raw_obs = [
        "0.10\t0.05\tDISPLAY HOUSING TO TOPCASE OFFSET (REAR)",
        "0.10\t0.40\t11AA-11AC, 11DE-11DG",
        "0.10\t0.62\t0.10",
        "0.10\t0.75\t-0.01",
        "0.10\t0.88\t0.10",
        "0.22\t0.05\tDISPLAY HOUSING TO TOPCASE OFFSET (FRONT)",
        "0.22\t0.40\t11BA-11BM; 11BU -11CG",
        "0.22\t0.62\t0.17",
        "0.22\t0.75\t-0.01",
        "0.22\t0.88\t0.14",
    ]
    reconstructed = reconstruct_table_lines_from_boxes(raw_obs)
    rows = parse_spec_table_text(reconstructed, column_layout="minus_nom_plus")
    assert len(rows) == 4
    # Row 1: Nom = -0.01, -TOL = 0.10 -> LSL = -0.11, +TOL = 0.10 -> USL = 0.09
    assert rows[0]["Start Point"] == "11AA" and rows[0]["End Point"] == "11AC"
    assert rows[0]["Target"] == "-0.01"
    assert rows[0]["LSL"] == "-0.11"
    assert rows[0]["USL"] == "0.09"
    # Row 4: 11BU-11CG wrapped hyphen
    assert rows[3]["Start Point"] == "11BU" and rows[3]["End Point"] == "11CG"
    assert rows[3]["LSL"] == "-0.18" and rows[3]["USL"] == "0.13"


def test_v302_round2_gb_dark_mode_framed_headers_and_colored_boxplots(qapp):
    from jmp_tabulate import JMPTabulateWindow

    df = _sample_jmp_df()
    model = JMPDataTableModel(df=df, specs_by_col={"Data": {"LSL": 0.10, "Target": 0.20, "USL": 0.35}})
    gb = JMPGraphBuilderWindow(model)
    tab = JMPTabulateWindow(model)
    gb.set_zones({"X": "Label", "Y": "Data", "Group X": "Housing Vendor", "Color": "Housing Vendor"})
    gb.set_active_elements(["Box Plot", "Line"])

    # Framed outer Group X header rectangle
    assert len(gb.figure.patches) >= 1

    # Dodged colored Box Plots: 2 distinct box colors for EVW and FX (patches or PatchCollections)
    box_edges = {
        tuple(round(float(c), 2) for c in p.get_edgecolor()[:3])
        for ax in gb.figure.axes
        for p in ax.patches
        if p.get_linewidth() >= 0.85
    }
    for ax in gb.figure.axes:
        for col in ax.collections:
            ecs = col.get_edgecolor()
            lws = col.get_linewidths()
            if len(ecs) and len(lws) and float(lws[0]) >= 0.85:
                for ec in ecs:
                    box_edges.add(tuple(round(float(c), 2) for c in ec[:3]))
    assert len(box_edges) >= 2

    # Dark mode toggle from Graph Builder syncs globally & updates plot colors
    assert hasattr(gb, "btn_theme")
    set_app_theme("dark", qapp)
    qapp.processEvents()
    assert get_current_theme() == "dark"
    assert "☀" in gb.btn_theme.text()
    assert gb.figure.axes[0].get_facecolor()[:3] != (1.0, 1.0, 1.0)

    set_app_theme("light", qapp)
    qapp.processEvents()
    tab.close()
    gb.close()


def test_v302_round2_launcher_two_branches_and_classic_hide_mapping(qapp):
    launcher = JMPLauncherWindow()
    launcher._suppress_close_prompt = True
    assert hasattr(launcher, "btn_open_jmp_table")
    assert hasattr(launcher, "btn_open_classic_mode")
    assert launcher.btn_open_jmp_table.text() == "JMP Mode"
    assert launcher.btn_open_classic_mode.text() == "Quick Graph Mode"

    classic = AutoChartingWindow()
    classic.load_pre_mapped_data(_sample_jmp_df(), specs_by_col={"Data": {"USL": 0.35, "LSL": 0.10}}, hide_mapping_card=True)
    assert not classic.grp_mapping.isVisible()
    # Calling _rename_classic_chart when no chart built yet should not crash
    classic._rename_classic_chart()
    classic.close()
    launcher.close()

"""Comprehensive tests for v3.6.0 (Round 3): Multi-Vendor CPK + Interactive Axes + Batch FA Split-Pane."""
from __future__ import annotations

from datetime import datetime
import math
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")

from matplotlib.backend_bases import MouseEvent
import numpy as np
import openpyxl
import pandas as pd
import pytest

from cpk_fa_engine import (
    _match_anchor,
    compute_cpk_stats,
    compute_multi_vendor_summary_rows,
    detect_iqr_outliers,
    discover_multi_vendor_groups,
    discover_workbook_all_sheets,
    export_multi_vendor_cpk_comparison,
    load_fa_batch_files,
)
from cpk_fa_window import (
    CpkFaAnalysisWindow,
    _FaUnitPane,
    _JmpAxisInteractor,
    _NumericTableItem,
    _short_vendor_label,
)
from i18n import tr
from jmp_launcher import JMPLauncherWindow
from ui_shared import set_app_language, set_app_theme


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _build_rev_sheet(
    ws,
    *,
    label_col: int,
    row_offset: int,
    dims: list[dict],
    sample_rows: list[tuple[list[object], list[object]]],
    left_headers: list[str],
    merge_dim_no: bool = False,
) -> None:
    r_dim = 6 + row_offset
    r_desc = 7 + row_offset
    r_type = 8 + row_offset
    r_pt = 9 + row_offset
    r_dist = 13 + row_offset
    r_nom = 14 + row_offset
    r_tmax = 15 + row_offset
    r_tmin = 16 + row_offset
    r_inst = 17 + row_offset
    r_usl = 19 + row_offset
    r_lsl = 20 + row_offset
    r_std = 21 + row_offset
    r_mean = 22 + row_offset
    r_cp = 25 + row_offset
    r_cpkl = 26 + row_offset
    r_cpku = 27 + row_offset
    r_cpk = 28 + row_offset
    r_start = 40 + row_offset

    labels = [
        (r_dim, "Dim. No."),
        (r_desc, "Dimension Description"),
        (r_type, "Dimension Type"),
        (r_pt, "Point Number"),
        (r_dist, "Distribution Type"),
        (r_nom, "Nominal Dim."),
        (r_tmax, "Tol. Max. (+)"),
        (r_tmin, "Tol. Min. (-)"),
        (r_inst, "Instrument"),
        (r_usl, "USL"),
        (r_lsl, "LSL"),
        (r_std, "Std Dev"),
        (r_mean, "Mean"),
        (r_cp, "Cp"),
        (r_cpkl, "Cpkl"),
        (r_cpku, "Cpku"),
        (r_cpk, "Cpk"),
        (r_start, "Start Point"),
    ]
    for r, text in labels:
        ws.cell(r, label_col, text)

    start_meta_col = max(1, label_col - len(left_headers))
    for i, h in enumerate(left_headers):
        if h:
            ws.cell(r_start, start_meta_col + i, h)

    for idx, d in enumerate(dims):
        col = label_col + 1 + idx
        if not merge_dim_no or idx == 0:
            ws.cell(r_dim, col, d["dim_no"])
        ws.cell(r_desc, col, d.get("description", ""))
        ws.cell(r_type, col, d.get("dim_type", "Linear"))
        ws.cell(r_pt, col, d.get("point_no", ""))
        ws.cell(r_dist, col, d.get("dist_type", "DoubleSides"))
        ws.cell(r_nom, col, d.get("nominal"))
        ws.cell(r_tmax, col, d.get("tol_max"))
        ws.cell(r_tmin, col, d.get("tol_min"))
        ws.cell(r_inst, col, d.get("instrument", ""))
        ws.cell(r_usl, col, d.get("usl"))
        ws.cell(r_lsl, col, d.get("lsl"))
        ws.cell(r_std, col, d.get("excel_std"))
        ws.cell(r_mean, col, d.get("excel_mean"))
        ws.cell(r_cpk, col, d.get("excel_cpk"))

    if merge_dim_no and len(dims) > 1:
        ws.merge_cells(
            start_row=r_dim,
            start_column=label_col + 1,
            end_row=r_dim,
            end_column=label_col + len(dims),
        )

    cur_row = r_start + 1
    for left_vals, data_vals in sample_rows:
        if left_vals is None and data_vals is None:
            cur_row += 1
            continue
        for i, lv in enumerate(left_vals or []):
            ws.cell(cur_row, start_meta_col + i, lv)
        for j, dv in enumerate(data_vals or []):
            ws.cell(cur_row, label_col + 1 + j, dv)
        cur_row += 1


def _make_vendor_a_workbook(path: Path, *, inject_dirty: bool = False) -> Path:
    rng = np.random.default_rng(101)
    wb = openpyxl.Workbook()

    ws_in = wb.active
    ws_in.title = "Data Input"
    s_in = rng.normal(0.105, 0.040, size=32)
    mean_in = float(np.mean(s_in))
    std_in = float(np.std(s_in, ddof=1))
    excel_min_cpk = min((mean_in - 0.0) / (3 * std_in), (0.29 - mean_in) / (3 * std_in))
    _build_rev_sheet(
        ws_in,
        label_col=7,
        row_offset=0,
        dims=[{
            "dim_no": "SPC_KG",
            "point_no": "18x",
            "description": "Flatness Summary",
            "dist_type": "SingleSide-USL",
            "instrument": "OMM",
            "nominal": 0.0,
            "lsl": 0.0,
            "usl": 0.29,
            "excel_mean": mean_in,
            "excel_std": std_in,
            "excel_cpk": excel_min_cpk,
        }],
        sample_rows=[
            (["CNC1", "CNC2", "CNC3", f"BC_A_{i:03d}", i + 1], [float(s_in[i])])
            for i in range(32)
        ],
        left_headers=["CNC1", "CNC2", "CNC3", "2D Barcode", "Row"],
    )

    ws_raw = wb.create_sheet("Raw data")
    pts = ["1_P1", "1_P2", "2_P1", "4_P5"]
    mat = np.column_stack([rng.normal(-0.010, 0.014, size=32) for _ in pts])
    dims_raw = [
        {
            "dim_no": "SPC_KG",
            "point_no": pt,
            "description": f"Point {pt}",
            "dist_type": "DoubleSides",
            "instrument": "OMM",
            "nominal": 0.0,
            "lsl": -0.145,
            "usl": 0.145,
        }
        for pt in pts
    ]
    sample_rows: list[tuple[list[object], list[object]]] = []
    for i in range(32):
        row_vals: list[object] = [float(mat[i, j]) for j in range(len(pts))]
        if inject_dirty and i == 3:
            row_vals[0] = "#VALUE!"
        if inject_dirty and i == 5:
            row_vals[1] = "N/A"
        if inject_dirty and i == 7:
            row_vals[2] = None
        if inject_dirty and i == 9:
            row_vals[3] = 999999.0
        sample_rows.append((["A1", "A2", "A3", f"BC_A_{i:03d}", i + 1], row_vals))
        if inject_dirty and i == 10:
            sample_rows.append((None, None))

    _build_rev_sheet(
        ws_raw,
        label_col=7,
        row_offset=0,
        dims=dims_raw,
        sample_rows=sample_rows,
        left_headers=["CNC1", "CNC2", "CNC3", "2D Barcode", "Row"],
        merge_dim_no=True,
    )
    wb.save(path)
    return path


def _make_vendor_b_workbook(path: Path) -> Path:
    rng = np.random.default_rng(202)
    wb = openpyxl.Workbook()

    ws_help = wb.active
    ws_help.title = "Chart Help"
    ws_help["A1"] = "#REF!"

    ws_in = wb.create_sheet("Data Input")
    s_in = rng.normal(0.111, 0.047, size=120)
    mean_in = float(np.mean(s_in))
    std_in = float(np.std(s_in, ddof=1))
    excel_min_cpk = min((mean_in - 0.0) / (3 * std_in), (0.29 - mean_in) / (3 * std_in))
    _build_rev_sheet(
        ws_in,
        label_col=19,
        row_offset=2,
        dims=[{
            "dim_no": "SPC_KG",
            "point_no": "18x",
            "description": "Flatness Summary",
            "dist_type": "SingleSide-USL",
            "instrument": "CMM",
            "nominal": 0.0,
            "lsl": 0.0,
            "usl": 0.29,
            "excel_mean": mean_in,
            "excel_std": std_in,
            "excel_cpk": excel_min_cpk,
        }],
        sample_rows=[
            ([f"BC_B_{i:03d}", "October" if i < 60 else "November"], [float(s_in[i])])
            for i in range(120)
        ],
        left_headers=["2D Barcode", ""],
    )

    ws_raw = wb.create_sheet("Raw Data")
    pts = ["1_P1", "1_P2", "2_P1", "UNPAIRED_B"]
    mat = np.column_stack([
        rng.normal(-0.014, 0.020, size=120),
        rng.normal(0.060, 0.040, size=120),
        rng.normal(-0.005, 0.015, size=120),
        rng.normal(0.0, 0.012, size=120),
    ])
    dims_raw = [
        {
            "dim_no": "SPC_KG",
            "point_no": pt,
            "description": f"Point {pt}",
            "dist_type": "DoubleSides",
            "instrument": "CMM",
            "nominal": 0.0,
            "lsl": -0.145,
            "usl": 0.145,
        }
        for pt in pts
    ]
    sample_rows = [
        ([f"BC_B_{i:03d}", "October" if i < 60 else "November"], [float(mat[i, j]) for j in range(len(pts))])
        for i in range(120)
    ]
    _build_rev_sheet(
        ws_raw,
        label_col=19,
        row_offset=2,
        dims=dims_raw,
        sample_rows=sample_rows,
        left_headers=["2D Barcode", ""],
    )
    wb.save(path)
    return path


def _make_realistic_cpk_wb(path: Path, shift: float, *, inject_outlier: bool = False, seed: int = 11) -> Path:
    rng = np.random.default_rng(seed)
    wb = openpyxl.Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.cell(1, 1, "Cover / Executive Summary — no Dim. No. anchor")

    ws_di = wb.create_sheet("Data Input")
    for r, t in [
        (6, "Dim. No."), (7, "Dimension Description"), (9, "Point Number (If Applicable)"),
        (13, "Distribution Type"), (14, "Nominal Dim."), (19, "USL"), (20, "LSL"), (40, "Start Point"),
    ]:
        ws_di.cell(r, 7, t)
    ws_di.cell(6, 8, "SPC_KG")
    ws_di.cell(7, 8, "Local datum flatness summary")
    ws_di.cell(9, 8, "18x")
    ws_di.cell(13, 8, "SingleSide-USL")
    ws_di.cell(14, 8, 0.0)
    ws_di.cell(19, 8, 0.29)
    ws_di.cell(20, 8, 0.0)
    vals_1pt = rng.normal(0.10 + shift, 0.025, 32).tolist()
    if inject_outlier:
        vals_1pt[0] = 0.42
        vals_1pt[1] = -0.05
    for i, v in enumerate(vals_1pt):
        ws_di.cell(41 + i, 8, float(v))

    ws_raw = wb.create_sheet("Raw data")
    for r, t in [
        (6, "Dim. No."), (7, "Dimension Description"), (9, "Point Number (If Applicable)"),
        (13, "Distribution Type"), (14, "Nominal Dim."), (19, "USL"), (20, "LSL"), (40, "Start Point"),
    ]:
        ws_raw.cell(r, 7, t)
    pts_18 = [f"{g}_P{p}" for g in range(1, 5) for p in range(1, 6)][:18]
    for j, pt in enumerate(pts_18):
        ws_raw.cell(6, 8 + j, "SPC_KG")
        ws_raw.cell(7, 8 + j, "Local datum 18 points")
        ws_raw.cell(9, 8 + j, pt)
        ws_raw.cell(13, 8 + j, "DoubleSides")
        ws_raw.cell(14, 8 + j, 0.0)
        ws_raw.cell(19, 8 + j, 0.145)
        ws_raw.cell(20, 8 + j, -0.145)
        col_vals = rng.normal(shift * 0.5, 0.015, 24).tolist()
        if inject_outlier and j == 0:
            col_vals[0] = 0.19
        for i, v in enumerate(col_vals):
            ws_raw.cell(41 + i, 8 + j, float(v))
    wb.save(path)
    return path


# ── Preserved Core Engine Tests ───────────────────────────────────────────────

def test_cpk_stats_math_and_edge_cases():
    st_true = compute_cpk_stats(
        [0.104875 - 0.040463245 / math.sqrt(2), 0.104875 + 0.040463245 / math.sqrt(2)],
        0.0, 0.29, "SingleSide-USL",
    )
    assert st_true.cpku == pytest.approx(1.525047, abs=1e-4)
    assert st_true.cpkl == pytest.approx(0.863953, abs=1e-4)
    assert st_true.cpk == pytest.approx(1.525047, abs=1e-4)
    assert st_true.cp is None

    st_excel = compute_cpk_stats(
        [0.104875 - 0.040463245 / math.sqrt(2), 0.104875 + 0.040463245 / math.sqrt(2)],
        0.0, 0.29, "SingleSide-USL", match_excel_min_cpk=True,
    )
    assert st_excel.cpk == pytest.approx(0.863953, abs=1e-4)
    assert st_excel.cp is not None

    st_lsl = compute_cpk_stats([0.2, 0.4, 0.6], 0.0, 1.0, "SingleSide-LSL")
    assert st_lsl.cpk == pytest.approx(st_lsl.cpkl)

    st_const_ok = compute_cpk_stats([0.1, 0.1, 0.1], 0.0, 0.2, "DoubleSides")
    assert math.isinf(st_const_ok.cpk) and st_const_ok.oos_count == 0
    st_const_bad = compute_cpk_stats([0.5, 0.5, 0.5], 0.0, 0.2, "DoubleSides")
    assert st_const_bad.cpk == 0.0 and st_const_bad.oos_count == 3

    st_empty = compute_cpk_stats([], 0.0, 1.0)
    assert st_empty.n == 0 and st_empty.cpk is None
    st_one = compute_cpk_stats([0.5], 0.0, 1.0)
    assert st_one.n == 1 and st_one.cpk is None and st_one.oos_count == 0
    st_nospec = compute_cpk_stats([1.0, 2.0, 3.0], None, None)
    assert st_nospec.cpk is None and st_nospec.oos_count == 0


def test_engine_edge_regressions(tmp_path: Path):
    # CSV multi-vendor pairing
    ca = tmp_path / "VendorA.csv"
    cb = tmp_path / "VendorB.csv"
    cc = tmp_path / "VendorC.csv"
    ca.write_text("SN,P1,P2\nUSL,0.3,0.5\nLSL,-0.3,-0.5\nU1,0.01,0.02\nU2,0.05,0.03\n", encoding="utf-8")
    cb.write_text("SN,P1,P2\nUSL,0.3,0.5\nLSL,-0.3,-0.5\nU1,0.02,0.04\nU2,0.04,0.06\n", encoding="utf-8")
    cc.write_text("SN,P1,P2\nUSL,0.3,0.5\nLSL,-0.3,-0.5\nU1,0.03,0.05\nU2,0.06,0.07\n", encoding="utf-8")
    grps_3 = discover_multi_vendor_groups([
        discover_workbook_all_sheets(ca),
        discover_workbook_all_sheets(cb),
        discover_workbook_all_sheets(cc),
    ])
    assert len(grps_3) == 2
    assert all(g.status == "3/3 vendors · 1/1 pt" for g in grps_3)

    # Hidden sheet skipped
    ph = tmp_path / "hidden_sheet.xlsx"
    wb = openpyxl.Workbook()
    ws_vis = wb.active
    ws_vis.title = "Raw Data"
    ws_hid = wb.create_sheet("Template_Hidden")
    ws_hid.sheet_state = "hidden"
    for ws, dim in ((ws_vis, "SPC_REAL"), (ws_hid, "SPC_HIDDEN")):
        for r, t in [
            (6, "Dim. No."), (9, "Point Number"), (13, "Distribution Type"),
            (14, "Nominal Dim."), (19, "USL"), (20, "LSL"), (40, "Start Point"),
        ]:
            ws.cell(r, 7, t)
        ws.cell(6, 8, dim)
        ws.cell(9, 8, "1_P1")
        ws.cell(13, 8, "DoubleSides")
        ws.cell(14, 8, 0.0)
        ws.cell(19, 8, 0.2)
        ws.cell(20, 8, -0.2)
        for i in range(6):
            ws.cell(41 + i, 8, 0.01 * i)
    wb.save(ph)
    ds_h = discover_workbook_all_sheets(ph)
    assert ds_h.sheets_loaded == ["Raw Data"]
    assert any(i.category == "hidden_sheet_skipped" for i in ds_h.issues)

    # _NumericTableItem total ordering
    items = [
        _NumericTableItem("—", None),
        _NumericTableItem("32", 32.0),
        _NumericTableItem("200", 200.0),
        _NumericTableItem("inf", float("inf")),
        _NumericTableItem("nan", float("nan")),
    ]
    assert [it.text() for it in sorted(items)][:3] == ["32", "200", "inf"]



# ── Round 3 Tests: Multi-Vendor CPK (A, B, C, D... + NO Bottom Table) ─────────

def test_multi_vendor_cpk_dynamic_slots_and_no_bottom_table(qapp, tmp_path: Path):
    pa = _make_realistic_cpk_wb(tmp_path / "EVW_A.xlsx", shift=0.0, inject_outlier=True, seed=1)
    pb = _make_realistic_cpk_wb(tmp_path / "PJQ_B.xlsx", shift=0.02, inject_outlier=False, seed=2)
    pc = _make_realistic_cpk_wb(tmp_path / "FXD_C.xlsx", shift=-0.015, inject_outlier=True, seed=3)

    launcher = JMPLauncherWindow(language="en")
    assert hasattr(launcher, "btn_cpk_fa_mode")
    assert launcher.btn_cpk_fa_mode.objectName() == "modeButton"
    launcher.open_cpk_fa_analysis()
    win = launcher._cpk_fa_window
    assert isinstance(win, CpkFaAnalysisWindow)

    try:
        # Bottom summary table & KPI/filter bar MUST be removed!
        assert not hasattr(win, "cpk_table")
        assert not hasattr(win, "lbl_kpi_strip")
        assert not hasattr(win, "ed_cpk_search")
        assert not hasattr(win, "cmb_cpk_filter")

        # Starts with 2 empty vendor slots (A, B)
        assert [v["id"] for v in win._vendors] == ["A", "B"]

        # Add Vendor C and Vendor D dynamically
        vid_c = win.add_vendor()
        vid_d = win.add_vendor()
        assert vid_c == "C" and vid_d == "D"
        assert [v["id"] for v in win._vendors] == ["A", "B", "C", "D"]

        # Load 3 real multi-sheet workbooks into A, B, C
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        win.load_vendor("C", str(pc))
        qapp.processEvents()

        assert len(win._groups) == 2
        g_single = next(g for g in win._groups if not g.is_multi_point)
        g_multi = next(g for g in win._groups if g.is_multi_point)
        assert g_single.status == "3/3 vendors · 1/1 pt"
        assert g_multi.status == "3/3 vendors · 18/18 pts"

        # Single-point chart: 3 box plots (A, B, C) + full stats in right legend + subtitle strip
        win._render_group_chart(g_single)
        qapp.processEvents()
        ax_s = win.cpk_fig.axes[0]
        assert len(ax_s.get_xticks()) == 3
        tick_str = " ".join(t.get_text() for t in ax_s.get_xticklabels())
        assert "N=32" in tick_str and "Cpk=" in tick_str
        leg_str = " ".join(t.get_text() for t in ax_s.get_legend().get_texts())
        assert "A:" in leg_str and "B:" in leg_str and "C:" in leg_str
        assert "μ=" in leg_str and "σ=" in leg_str and "OOS=" in leg_str and "Out=" in leg_str
        fig_texts = " ".join(t.get_text() for t in win.cpk_fig.texts)
        assert "Spec:" in fig_texts and "Target Cpk" in fig_texts and "OOS:" in fig_texts
        assert any(ln.get_marker() == "D" for ln in ax_s.lines)

        # Multi-point chart: 18 pts × 3 vendors side-by-side + right legend stats
        win._render_group_chart(g_multi)
        qapp.processEvents()
        ax_m = win.cpk_fig.axes[0]
        assert len(ax_m.get_xticks()) == 18
        leg_m = " ".join(t.get_text() for t in ax_m.get_legend().get_texts())
        assert "A:" in leg_m and "B:" in leg_m and "C:" in leg_m and "Cpk min=" in leg_m
        assert any(ln.get_marker() == "D" for ln in ax_m.lines)

        # Export multi-vendor matrix to Excel (3 sheets) & CSV
        loaded = win._loaded_vendors()
        df_sum = compute_multi_vendor_summary_rows(loaded, win._groups, cpk_target=1.33)
        assert {"N (A)", "Cpk (A)", "Cpk (B)", "Cpk (C)", "Out (C)"}.issubset(df_sum.columns)
        xlsx_out = export_multi_vendor_cpk_comparison(loaded, win._groups, win._cpk_issues, tmp_path / "mv_cmp.xlsx")
        wb_out = openpyxl.load_workbook(xlsx_out)
        assert set(wb_out.sheetnames) == {"Comparison", "Data Health Log", "Formulas"}
        wb_out.close()
        csv_out = export_multi_vendor_cpk_comparison(loaded, win._groups, win._cpk_issues, tmp_path / "mv_cmp.csv")
        assert csv_out.exists() and len(pd.read_csv(csv_out)) == 19

        # Remove loaded Vendor B and empty Vendor D safely without crashing!
        win.remove_vendor("D")
        win.remove_vendor("B")
        qapp.processEvents()
        assert [v["id"] for v in win._vendors] == ["A", "C"]
        assert all(g.status.startswith("2/2 vendors") for g in win._groups)
        assert len(win.cpk_fig.axes[0].get_xticks()) in (2, 18)

        # Removing down to 1 vendor keeps the last slot safely and hides its remove button
        win.remove_vendor("C")
        qapp.processEvents()
        assert [v["id"] for v in win._vendors] == ["A"]
        assert not win._vendors[0]["btn_remove"].isVisible()
        # Attempting to remove last slot is a safe no-op
        win.remove_vendor("A")
        assert len(win._vendors) == 1

        # Save 300-DPI PNG
        png_path = tmp_path / "cpk_multi.png"
        win.cpk_fig.savefig(str(png_path), dpi=300)
        assert png_path.exists() and png_path.stat().st_size > 1000
    finally:
        win.close()
        launcher._suppress_close_prompt = True
        launcher.close()


# ── Round 3 Tests: Interactive JMP-Style Axis Scaling / Pan / Zoom / Reset ────

def test_jmp_axis_interactor_drag_scroll_and_reset(qapp, tmp_path: Path):
    pa = _make_realistic_cpk_wb(tmp_path / "AX_A.xlsx", shift=0.0, seed=7)
    pb = _make_realistic_cpk_wb(tmp_path / "AX_B.xlsx", shift=0.02, seed=8)
    win = CpkFaAnalysisWindow(language="en")
    win.resize(1100, 740)
    win.show()
    try:
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        qapp.processEvents()
        win.cpk_canvas.draw()
        ax = win.cpk_fig.axes[0]
        bb = ax.bbox
        orig_xl = tuple(ax.get_xlim())
        orig_yl = tuple(ax.get_ylim())
        orig_x_span = orig_xl[1] - orig_xl[0]
        orig_y_span = orig_yl[1] - orig_yl[0]

        it = win._cpk_interactor
        assert isinstance(it, _JmpAxisInteractor)

        # 1. Drag UP on Y-axis strip (left of ax.bbox.x0) -> zooms Y in (smaller span)
        y_strip_x = bb.x0 - 25.0
        y_mid = 0.5 * (bb.y0 + bb.y1)
        ev_p = MouseEvent("button_press_event", win.cpk_canvas, y_strip_x, y_mid, button=1)
        ev_m = MouseEvent("motion_notify_event", win.cpk_canvas, y_strip_x, y_mid + 80.0, button=1)
        ev_r = MouseEvent("button_release_event", win.cpk_canvas, y_strip_x, y_mid + 80.0, button=1)
        it._on_press(ev_p)
        it._on_motion(ev_m)
        it._on_release(ev_r)
        new_y_span = ax.get_ylim()[1] - ax.get_ylim()[0]
        assert new_y_span < orig_y_span * 0.85

        # Drag DOWN on Y-axis strip -> expands Y out
        ev_p2 = MouseEvent("button_press_event", win.cpk_canvas, y_strip_x, y_mid, button=1)
        ev_m2 = MouseEvent("motion_notify_event", win.cpk_canvas, y_strip_x, y_mid - 140.0, button=1)
        it._on_press(ev_p2)
        it._on_motion(ev_m2)
        it._on_release(ev_r)
        assert (ax.get_ylim()[1] - ax.get_ylim()[0]) > new_y_span * 1.4

        # 2. Drag RIGHT on X-axis strip (below ax.bbox.y0) -> zooms X in
        x_strip_y = bb.y0 - 25.0
        x_mid = 0.5 * (bb.x0 + bb.x1)
        it._on_press(MouseEvent("button_press_event", win.cpk_canvas, x_mid, x_strip_y, button=1))
        it._on_motion(MouseEvent("motion_notify_event", win.cpk_canvas, x_mid + 90.0, x_strip_y, button=1))
        it._on_release(MouseEvent("button_release_event", win.cpk_canvas, x_mid + 90.0, x_strip_y, button=1))
        assert (ax.get_xlim()[1] - ax.get_xlim()[0]) < orig_x_span * 0.85

        # 3. Double-click resets both X & Y exactly back to auto-fit home bounds
        it._on_press(MouseEvent("button_press_event", win.cpk_canvas, x_mid, y_mid, button=1, dblclick=True))
        assert ax.get_xlim() == pytest.approx(orig_xl)
        assert ax.get_ylim() == pytest.approx(orig_yl)

        # 4. Scroll wheel over plot zooms centered on cursor; right-click resets
        it._on_scroll(MouseEvent("scroll_event", win.cpk_canvas, x_mid, y_mid, step=1.0))
        assert (ax.get_xlim()[1] - ax.get_xlim()[0]) < orig_x_span
        assert (ax.get_ylim()[1] - ax.get_ylim()[0]) < orig_y_span
        it._on_press(MouseEvent("button_press_event", win.cpk_canvas, x_mid, y_mid, button=3))
        assert ax.get_xlim() == pytest.approx(orig_xl)
        assert ax.get_ylim() == pytest.approx(orig_yl)

        # 5. Drag inside plot pans X & Y without changing span
        it._on_press(MouseEvent("button_press_event", win.cpk_canvas, x_mid, y_mid, button=1))
        it._on_motion(MouseEvent("motion_notify_event", win.cpk_canvas, x_mid - 40.0, y_mid + 30.0, button=1))
        it._on_release(MouseEvent("button_release_event", win.cpk_canvas, x_mid - 40.0, y_mid + 30.0, button=1))
        assert ax.get_xlim()[0] > orig_xl[0]
        assert (ax.get_xlim()[1] - ax.get_xlim()[0]) == pytest.approx(orig_x_span)
        it.reset()
        assert ax.get_xlim() == pytest.approx(orig_xl)

        # 6. Click inside legend bbox is ignored (preserves legend click-to-highlight!)
        leg = ax.get_legend()
        lb = leg.get_window_extent(win.cpk_canvas.get_renderer())
        zone, _ = it._hit_zone(0.5 * (lb.x0 + lb.x1), 0.5 * (lb.y0 + lb.y1))
        assert zone is None
    finally:
        win.close()


# ── Round 3 Tests: Batch FA Units Loader + Dynamic Split-Pane UI ──────────────

def _make_insight_raw_fa_xlsx(path: Path, rows: list[dict], *, sheet_name: str = "Raw") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    # Row 1: metadata title (header is row 2 — NEVER use pd.read_excel(..., header=1)!)
    ws.append(["Fleet Insight Raw Export"])
    headers = [
        "Snapshot", "StartTime", "SerialNumber",
        "31AA_Offset", "31AB_Offset", "31AC_Offset",
        "31AA_TC_Raw", "31AB_TC_Raw", "31AC_TC_Raw",
    ]
    ws.append(headers)
    # Embedded limits rows (blank SerialNumber)
    ws.append(["Upper Limit", "", "", 0.08, 0.08, 0.08, 1.50, 1.50, 1.50])
    ws.append(["Nominal", "", "", 0.00, 0.00, 0.00, 1.00, 1.00, 1.00])
    ws.append(["Lower Limit", "", "", -0.08, -0.08, -0.08, 0.50, 0.50, 0.50])
    for r in rows:
        ws.append([r.get(h, "") for h in headers])
    wb.save(path)
    return path


def test_batch_fa_loader_sn_matching_timestamps_and_metrics(tmp_path: Path):
    # Create 3 batch files intentionally passed OUT OF chronological order!
    f_t2 = _make_insight_raw_fa_xlsx(
        tmp_path / "Run_ReAssy_Fleet.xlsx",
        [
            {"Snapshot": "S3", "StartTime": "2026-10-05 09:15:00", "SerialNumber": "SN_OVERLAP_1", "31AA_Offset": 0.11, "31AB_Offset": 0.04, "31AC_Offset": 0.03, "31AA_TC_Raw": 1.4, "31AB_TC_Raw": 1.1, "31AC_TC_Raw": 1.0},
            {"Snapshot": "S3", "StartTime": "2026-10-05 09:20:00", "SerialNumber": "SN_OVERLAP_2", "31AA_Offset": 0.02, "31AB_Offset": 0.03, "31AC_Offset": 0.02, "31AA_TC_Raw": 1.1, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
            {"Snapshot": "S3", "StartTime": "2026-10-05 09:25:00", "SerialNumber": "SN_ONLY_T2", "31AA_Offset": 0.01, "31AB_Offset": 0.01, "31AC_Offset": 0.01, "31AA_TC_Raw": 1.0, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
        ],
    )
    f_t0 = _make_insight_raw_fa_xlsx(
        tmp_path / "Run_Initial_T0.xlsx",
        [
            {"Snapshot": "S1", "StartTime": "2026-10-01 13:32:15", "SerialNumber": "SN_OVERLAP_1", "31AA_Offset": 0.01, "31AB_Offset": 0.01, "31AC_Offset": 0.00, "31AA_TC_Raw": 1.0, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
            {"Snapshot": "S1", "StartTime": "2026-10-01 14:00:00", "SerialNumber": "SN_OVERLAP_2", "31AA_Offset": 0.00, "31AB_Offset": 0.01, "31AC_Offset": 0.00, "31AA_TC_Raw": 1.0, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
            {"Snapshot": "S1", "StartTime": "2026-10-01 14:10:00", "SerialNumber": "SN_OVERLAP_3", "31AA_Offset": 0.02, "31AB_Offset": 0.01, "31AC_Offset": 999999, "31AA_TC_Raw": 1.1, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
        ],
    )
    # CSV with NO timestamp column -> falls back to file mtime (set deterministically between T0 and T2!)
    f_t1 = tmp_path / "Run_ReAssy_TopSub.csv"
    f_t1.write_text(
        "SN,31AA_Offset,31AB_Offset,31AC_Offset,31AA_TC_Raw,31AB_TC_Raw,31AC_TC_Raw\n"
        "SN_OVERLAP_1,0.06,0.03,0.02,1.25,1.08,1.02\n"
        "SN_OVERLAP_2,0.01,0.02,0.01,1.05,1.02,1.01\n"
        "SN_OVERLAP_3,0.05,0.02,0.02,1.15,1.04,1.01\n",
        encoding="utf-8",
    )
    ts_mid = datetime(2026, 10, 3, 12, 0, 0).timestamp()
    os.utime(f_t1, (ts_mid, ts_mid))

    batch = load_fa_batch_files([f_t2, f_t0, f_t1])

    # Overlapping SNs prioritized first!
    assert batch.sn_order[:2] == ["SN_OVERLAP_1", "SN_OVERLAP_2"]
    assert batch.sn_order[2] == "SN_OVERLAP_3"
    assert batch.sn_order[-1] == "SN_ONLY_T2"
    assert batch.sn_counts["SN_OVERLAP_1"] == 3
    assert batch.sn_file_counts["SN_OVERLAP_1"] == 3

    # Chronological sorting T0 < T1 < T2 regardless of input order!
    runs_1 = batch.runs_by_sn["SN_OVERLAP_1"]
    assert [r.file_name for r in runs_1] == [
        "Run_Initial_T0.xlsx",
        "Run_ReAssy_TopSub.csv",
        "Run_ReAssy_Fleet.xlsx",
    ]
    assert runs_1[0].default_label.startswith("T0 (")
    assert runs_1[1].default_label.startswith("T1 (")
    assert runs_1[2].default_label.startswith("T2 (")
    assert runs_1[1].timestamp_source == "file mtime"
    assert "(mtime)" in runs_1[1].timestamp_str
    assert any(i.category == "timestamp_mtime_fallback" for i in batch.issues)

    # Sentinel 999999 cleaned cleanly (not stored as value!)
    runs_3 = batch.runs_by_sn["SN_OVERLAP_3"]
    assert "31AC_Offset" not in runs_3[0].values_by_col
    assert any(i.category == "sentinel_value" for i in batch.issues)

    # Metric grouping prioritizes Offset first and strips suffix for clean station tick labels
    assert len(batch.metric_groups) == 2
    assert batch.metric_groups[0].label.startswith("Offset")
    assert batch.metric_groups[0].station_labels == ["31AA", "31AB", "31AC"]
    assert batch.metric_groups[0].limits_by_col["31AA_Offset"]["USL"] == pytest.approx(0.08)


def test_batch_fa_split_panes_live_labels_and_export(qapp, tmp_path: Path):
    f_t0 = _make_insight_raw_fa_xlsx(
        tmp_path / "T0_Base.xlsx",
        [
            {"Snapshot": "A", "StartTime": "2026-10-01 10:00:00", "SerialNumber": "SN_001", "31AA_Offset": 0.01, "31AB_Offset": 0.02, "31AC_Offset": 0.00, "31AA_TC_Raw": 1.0, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
            {"Snapshot": "A", "StartTime": "2026-10-01 10:05:00", "SerialNumber": "SN_002", "31AA_Offset": 0.02, "31AB_Offset": 0.01, "31AC_Offset": 0.01, "31AA_TC_Raw": 1.1, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
            {"Snapshot": "A", "StartTime": "2026-10-01 10:10:00", "SerialNumber": "SN_003", "31AA_Offset": 0.00, "31AB_Offset": 0.00, "31AC_Offset": 0.01, "31AA_TC_Raw": 0.9, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
        ],
    )
    f_t1 = _make_insight_raw_fa_xlsx(
        tmp_path / "T1_TopSub.xlsx",
        [
            {"Snapshot": "B", "StartTime": "2026-10-02 10:00:00", "SerialNumber": "SN_001", "31AA_Offset": 0.05, "31AB_Offset": 0.04, "31AC_Offset": 0.02, "31AA_TC_Raw": 1.2, "31AB_TC_Raw": 1.1, "31AC_TC_Raw": 1.0},
            {"Snapshot": "B", "StartTime": "2026-10-02 10:05:00", "SerialNumber": "SN_002", "31AA_Offset": 0.04, "31AB_Offset": 0.03, "31AC_Offset": 0.01, "31AA_TC_Raw": 1.2, "31AB_TC_Raw": 1.1, "31AC_TC_Raw": 1.0},
            {"Snapshot": "B", "StartTime": "2026-10-02 10:10:00", "SerialNumber": "SN_003", "31AA_Offset": 0.03, "31AB_Offset": 0.02, "31AC_Offset": 0.02, "31AA_TC_Raw": 1.1, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
        ],
    )
    f_t2 = _make_insight_raw_fa_xlsx(
        tmp_path / "T2_Fleet.xlsx",
        [
            {"Snapshot": "C", "StartTime": "2026-10-03 10:00:00", "SerialNumber": "SN_001", "31AA_Offset": 0.11, "31AB_Offset": 0.06, "31AC_Offset": 0.03, "31AA_TC_Raw": 1.4, "31AB_TC_Raw": 1.2, "31AC_TC_Raw": 1.1},
            {"Snapshot": "C", "StartTime": "2026-10-03 10:05:00", "SerialNumber": "SN_002", "31AA_Offset": 0.06, "31AB_Offset": 0.04, "31AC_Offset": 0.02, "31AA_TC_Raw": 1.3, "31AB_TC_Raw": 1.1, "31AC_TC_Raw": 1.0},
            {"Snapshot": "C", "StartTime": "2026-10-03 10:10:00", "SerialNumber": "SN_003", "31AA_Offset": 0.09, "31AB_Offset": 0.05, "31AC_Offset": 0.04, "31AA_TC_Raw": 1.35, "31AB_TC_Raw": 1.15, "31AC_TC_Raw": 1.05},
        ],
    )

    win = CpkFaAnalysisWindow(language="en")
    win.resize(1380, 820)
    win.show()
    try:
        # Unnecessary old Tab 2 bloat MUST be gone!
        assert not hasattr(win, "fa_subtabs")
        assert not hasattr(win, "btn_fa_paste")
        assert not hasattr(win, "cmb_fa_mode")
        assert not hasattr(win, "btn_fa_select_fais")

        # Initially 1 full-width pane
        assert len(win._fa_panes) == 1
        assert isinstance(win._fa_panes[0], _FaUnitPane)

        # Load T0 & T1 first, then append T2 incrementally!
        win.load_fa_paths([str(f_t0), str(f_t1)], append=False)
        win.load_fa_paths([str(f_t2)], append=True)
        qapp.processEvents()
        assert len(win._fa_batch.file_names) == 3

        p0 = win._fa_panes[0]
        assert p0.current_sn() == "SN_001"
        assert p0.run_table.rowCount() == 3

        # Live edit custom legend label -> updates JMP legend IMMEDIATELY!
        runs = win._fa_batch.runs_by_sn["SN_001"]
        p0.set_run_label(runs[0].run_id, "T0")
        p0.set_run_label(runs[1].run_id, "T1 - re-assy Top sub")
        p0.set_run_label(runs[2].run_id, "T2 - re-assy fleet")
        qapp.processEvents()
        leg_texts = [t.get_text() for t in p0.fig.axes[0].get_legend().get_texts()]
        assert leg_texts == ["T0", "T1 - re-assy Top sub", "T2 - re-assy fleet"]

        # OOS diamond marker rendered for SN_001 T2 (0.11 > USL 0.08)!
        assert any(ln.get_marker() == "D" for ln in p0.fig.axes[0].lines)

        # Hide T0 line -> legend drops to 2 lines
        p0.set_run_enabled(runs[0].run_id, False)
        assert len(p0.fig.axes[0].get_legend().get_texts()) == 2
        p0.set_run_enabled(runs[0].run_id, True)
        assert len(p0.fig.axes[0].get_legend().get_texts()) == 3

        # Split into 2 side-by-side panes -> 3 side-by-side panes -> 4 in 2x2 grid
        p1 = win.add_fa_unit_pane()
        assert len(win._fa_panes) == 2
        assert p1.current_sn() == "SN_002"
        assert win._fa_grid.getItemPosition(0)[:2] == (0, 0)
        assert win._fa_grid.getItemPosition(1)[:2] == (0, 1)

        p2 = win.add_fa_unit_pane()
        assert len(win._fa_panes) == 3
        assert p2.current_sn() == "SN_003"
        assert win._fa_grid.getItemPosition(2)[:2] == (0, 2)

        p3 = win.add_fa_unit_pane()
        assert len(win._fa_panes) == 4
        assert win._fa_grid.getItemPosition(2)[:2] == (1, 0)
        assert win._fa_grid.getItemPosition(3)[:2] == (1, 1)

        # Switching metric updates ALL open panes live!
        win.cmb_fa_metric.setCurrentIndex(1)  # TC_Raw
        qapp.processEvents()
        assert "TC_Raw" in p0.fig.axes[0].get_ylabel()
        assert "TC_Raw" in p1.fig.axes[0].get_ylabel()

        # Inline USL override updates chart spec line live
        win.ed_fa_usl.setText("1.30")
        win._on_fa_spec_edited()
        qapp.processEvents()
        assert any("1.3" in t.get_text() for t in p0.fig.axes[0].texts)

        # Export CSV collects all visible pane rows with custom label preserved
        rows_exp = p0.export_rows()
        assert any(r["Line Name"] == "T1 - re-assy Top sub" for r in rows_exp)

        # Close panes safely down to 1
        win.remove_fa_unit_pane(p3)
        win.remove_fa_unit_pane(p2)
        win.remove_fa_unit_pane(p1)
        assert len(win._fa_panes) == 1
        assert not p0.btn_close.isVisible()
        win.remove_fa_unit_pane(p0)
        assert len(win._fa_panes) == 1

        # Clear button resets state cleanly
        win.clear_fa_files()
        assert win._fa_batch is None
        assert win.cmb_fa_metric.count() == 0
    finally:
        win.close()


def test_round3_i18n_theme_and_width_hygiene(qapp, tmp_path: Path):
    pa = _make_realistic_cpk_wb(tmp_path / "I18N_A.xlsx", shift=0.0, seed=1)
    pb = _make_realistic_cpk_wb(tmp_path / "I18N_B.xlsx", shift=0.02, seed=2)
    win = CpkFaAnalysisWindow(language="en")
    win.resize(980, 660)
    win.show()
    try:
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        qapp.processEvents()

        # Ensure i18n '&&' escaping works cleanly on QPushButton / QTabWidget
        assert "&&" in tr("mode_cpk_fa", "en")

        for lang in ("en", "zh", "vi"):
            set_app_language(lang)
            qapp.processEvents()
            assert "CPK" in win.tabs.tabText(0)
            assert "FA" in win.tabs.tabText(1)
            assert win.tab_cpk.minimumSizeHint().width() <= 980, f"Tab 1 too wide in {lang}: {win.tab_cpk.minimumSizeHint().width()}"
            assert win.tab_fa.minimumSizeHint().width() <= 980, f"Tab 2 too wide in {lang}: {win.tab_fa.minimumSizeHint().width()}"

        set_app_theme("dark")
        qapp.processEvents()
        assert win._theme == "dark"
        assert win.cpk_fig.get_facecolor()[:3] != (1.0, 1.0, 1.0)
    finally:
        set_app_language("en")
        set_app_theme("light")
        win.close()


# ── Adversarial Review Regression Tests (Round 3 Fixes) ───────────────────────

def test_round3_review_regressions(qapp, tmp_path: Path):
    from datetime import date, time
    from unittest.mock import patch
    from cpk_fa_engine import _detect_timestamp_series, _parse_single_datetime

    # 1. Date + Time openpyxl objects combine properly
    df_dt = pd.DataFrame({
        "Date": [datetime(2026, 10, 3, 0, 0), date(2026, 10, 4)],
        "Time": [time(13, 32, 15), time(9, 15, 0)],
        "SN": ["S1", "S2"],
    })
    parsed_dt, src_dt = _detect_timestamp_series(df_dt)
    assert src_dt == "Date+Time"
    assert parsed_dt == [datetime(2026, 10, 3, 13, 32, 15), datetime(2026, 10, 4, 9, 15, 0)]

    # 2. Extra real-world timestamp string formats parse cleanly
    assert _parse_single_datetime("03-Oct-2026 13:32:15") == datetime(2026, 10, 3, 13, 32, 15)
    assert _parse_single_datetime("2026/10/03 1:32 PM") == datetime(2026, 10, 3, 13, 32, 0)
    assert _parse_single_datetime("2026/10/03 1:32:15 PM") == datetime(2026, 10, 3, 13, 32, 15)

    # 3. Hidden sheets in FA batch workbooks are skipped cleanly
    ph = tmp_path / "fa_hidden.xlsx"
    wb = openpyxl.Workbook()
    ws_v = wb.active
    ws_v.title = "Raw"
    ws_v.append(["Title"])
    ws_v.append(["StartTime", "SerialNumber", "P1_Offset", "P2_Offset"])
    ws_v.append(["2026-10-01 10:00:00", "SN_A", 0.01, 0.02])
    ws_h = wb.create_sheet("HiddenBackup")
    ws_h.sheet_state = "hidden"
    ws_h.append(["Title"])
    ws_h.append(["StartTime", "SerialNumber", "P1_Offset", "P2_Offset"])
    ws_h.append(["2026-10-01 10:00:00", "SN_A", 0.99, 0.99])
    wb.save(ph)
    b_hid = load_fa_batch_files([ph])
    assert len(b_hid.runs_by_sn["SN_A"]) == 1
    assert b_hid.runs_by_sn["SN_A"][0].source_sheet == "Raw"
    assert any(i.category == "hidden_sheet_skipped" for i in b_hid.issues)

    # 4. clear_fa_files() resets pane custom labels / checkboxes completely
    f_old = tmp_path / "b1.csv"
    f_old.write_text("SN,StartTime,P1,P2\nSN_001,2026-10-01 10:00:00,0.1,0.2\nSN_002,2026-10-01 10:05:00,0.2,0.3\n", encoding="utf-8")
    f_old2 = tmp_path / "b2.csv"
    f_old2.write_text("SN,StartTime,P1,P2\nSN_001,2026-10-02 10:00:00,0.2,0.3\nSN_002,2026-10-02 10:05:00,0.3,0.4\n", encoding="utf-8")
    win = CpkFaAnalysisWindow(language="en")
    win.resize(980, 660)
    win.show()
    try:
        win.load_fa_paths([str(f_old), str(f_old2)], append=False)
        p0 = win._fa_panes[0]
        r0 = win._fa_batch.runs_by_sn["SN_001"][0].run_id
        p0.set_run_label(r0, "OLD_SESSION_CUSTOM")
        p0.set_run_enabled(r0, False)

        # In-place inline QLineEdit textChanged updates legend synchronously
        r1 = win._fa_batch.runs_by_sn["SN_001"][1].run_id
        p0._label_edits[r1].setText("LIVE_INLINE_LABEL")
        assert any(t.get_text() == "LIVE_INLINE_LABEL" for t in p0.fig.axes[0].get_legend().get_texts())

        # Searchable SN combobox responds to typing + Enter
        p0.cmb_sn.setEditText("SN_002")
        p0.cmb_sn.lineEdit().returnPressed.emit()
        qapp.processEvents()
        assert p0.current_sn() == "SN_002"

        # Clear and reload same file path -> zero stale label or disabled state
        win.clear_fa_files()
        win.load_fa_paths([str(f_old), str(f_old2)], append=False)
        r0_new = win._fa_batch.runs_by_sn["SN_001"][0].run_id
        assert p0.run_label(r0_new).startswith("T0 (")
        assert p0._enabled_by_run.get(r0_new) is True

        # 5. Scroll wheel zoom clamping (100 steps stays >= 1e-4 of home span)
        ax_f = p0.fig.axes[0]
        orig_span = ax_f.get_xlim()[1] - ax_f.get_xlim()[0]
        bb = ax_f.bbox
        cx, cy = 0.5 * (bb.x0 + bb.x1), 0.5 * (bb.y0 + bb.y1)
        for _ in range(100):
            p0.interactor._on_scroll(MouseEvent("scroll_event", p0.canvas, cx, cy, step=1.0))
        assert (ax_f.get_xlim()[1] - ax_f.get_xlim()[0]) >= orig_span * 1e-4 * 0.99
        # Full Y-axis strip hit zone works near left edge (x=2.0)
        z_left, _ = p0.interactor._hit_zone(2.0, cy)
        assert z_left == "y_strip"

        # 6. Composite PNG stitching (3 panes) & CSV export end-to-end
        win.add_fa_unit_pane()
        win.add_fa_unit_pane()
        png_out = tmp_path / "fa_3pane.png"
        csv_out = tmp_path / "fa_3pane.csv"
        with patch("cpk_fa_window.QFileDialog.getSaveFileName", return_value=(str(png_out), "PNG")):
            win._save_fa_png()
        with patch("cpk_fa_window.QFileDialog.getSaveFileName", return_value=(str(csv_out), "CSV")):
            win._export_fa_csv()
        assert png_out.exists() and png_out.stat().st_size > 2000
        assert csv_out.exists() and len(pd.read_csv(csv_out)) >= 4

        # 7. Tab 1 short window (980x660): subtitle does not overlap header & 4-vendor legend fits vertically
        pa = tmp_path / "A.csv"
        pb = tmp_path / "B.csv"
        pc = tmp_path / "C.csv"
        pd_f = tmp_path / "D.csv"
        for pf, v in ((pa, 0.01), (pb, 0.02), (pc, -0.01), (pd_f, 0.0)):
            pf.write_text(f"SN,P1\nUSL,0.3\nLSL,-0.3\nU1,{v}\nU2,{v+0.02}\nU3,{v+0.04}\n", encoding="utf-8")
        win.add_vendor()
        win.add_vendor()
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        win.load_vendor("C", str(pc))
        win.load_vendor("D", str(pd_f))
        qapp.processEvents()
        win.cpk_canvas.draw()
        rend = win.cpk_canvas.get_renderer()
        ax_c = win.cpk_fig.axes[0]
        hdr_top = max(
            p.get_window_extent(rend).y1
            for p in ax_c.patches
            if p.get_window_extent(rend).y0 >= ax_c.bbox.y1 - 2
        )
        sub_y0 = win.cpk_fig.texts[0].get_window_extent(rend).y0
        assert sub_y0 - hdr_top >= 4.0, f"Subtitle too close to header strip: {sub_y0 - hdr_top:.1f}px"
        lb = ax_c.get_legend().get_window_extent(rend)
        assert lb.y0 >= 0.0 and lb.y1 <= win.cpk_fig.bbox.height

        # 8. Multi-point consensus specs & N=min..max when Vendor B omits specs
        def _mk_mp(path: Path, with_specs: bool, n_p1: int, n_p2: int) -> None:
            wb_m = openpyxl.Workbook()
            ws_m = wb_m.active
            ws_m.title = "Raw Data"
            for r, t in [
                (6, "Dim. No."), (9, "Point Number"), (13, "Distribution Type"),
                (14, "Nominal Dim."), (19, "USL"), (20, "LSL"), (40, "Start Point"),
            ]:
                ws_m.cell(r, 7, t)
            for j, (pt, n_rows) in enumerate([("P1", n_p1), ("P2", n_p2)]):
                ws_m.cell(6, 8 + j, "SPC_X")
                ws_m.cell(9, 8 + j, pt)
                ws_m.cell(13, 8 + j, "DoubleSides")
                if with_specs:
                    ws_m.cell(14, 8 + j, 0.0)
                    ws_m.cell(19, 8 + j, 0.1)
                    ws_m.cell(20, 8 + j, -0.1)
                for i in range(n_rows):
                    ws_m.cell(41 + i, 8 + j, 0.01 * i if i < n_rows - 1 else 0.25)
            wb_m.save(path)

        mp_a = tmp_path / "mp_a.xlsx"
        mp_b = tmp_path / "mp_b.xlsx"
        _mk_mp(mp_a, True, 6, 6)
        _mk_mp(mp_b, False, 6, 3)
        win.remove_vendor("D")
        win.remove_vendor("C")
        win.load_vendor("A", str(mp_a))
        win.load_vendor("B", str(mp_b))
        qapp.processEvents()
        leg_mp = " | ".join(t.get_text() for t in win.cpk_fig.axes[0].get_legend().get_texts())
        assert "N=3..6" in leg_mp
        assert "OOS=2" in leg_mp
        assert "Cpk=—" not in leg_mp

        # 9. discover_multi_vendor_groups respects manual_mapping
        ds_a = discover_workbook_all_sheets(pa)
        pb_ren = tmp_path / "B_ren.csv"
        pb_ren.write_text("SN,P1_ALT\nUSL,0.3\nLSL,-0.3\nU1,0.02\nU2,0.04\nU3,0.05\n", encoding="utf-8")
        ds_b = discover_workbook_all_sheets(pb_ren)
        grps_unmapped = discover_multi_vendor_groups([ds_a, ds_b])
        assert len(grps_unmapped) == 2
        grps_mapped = discover_multi_vendor_groups([ds_a, ds_b], manual_mapping={"P1": "P1_ALT"})
        assert len(grps_mapped) == 1
        assert grps_mapped[0].status == "2/2 vendors · 1/1 pt"
    finally:
        win.close()


# ── Round 4 Tests: Metric Filter + Auto-Fill Specs + Sheet Tabs + Hover/Click ──

def test_round4_fa_smart_grouping_limit_autofill_and_filter(qapp, tmp_path: Path):
    from cpk_fa_engine import filter_fa_columns_group
    from insight_raw_reader import extract_insight_raw_limits, read_insight_raw_sheet

    fa_path = tmp_path / "Top_sub_TP2TC_like.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Raw"
    ws.append(["Insight Raw Export Title"])
    headers = [
        "Label", "StartTime", "SerialNumber",
        "31AA_TC_Raw", "31AB_TC_Raw",
        "31AA_TP_Raw", "31AB_TP_Raw",
        "31AA_Gap", "31AB_Gap",
        "31AA_Offset", "31AB_Offset",
        "41Front", "41Left", "41Rear", "41Right",
        "42A", "42B",
    ]
    ws.append(headers)
    ws.append(["Display", "", "", "NA", "NA", "NA", "NA", "mm", "mm", "mm", "mm", "mm", "mm", "mm", "mm", "mm", "mm"])
    ws.append(["Note", "", "", "", "", "", "", "", "", "", "", "", "", "", "", "", ""])
    ws.append([
        "Upper Limit ----->", "", "", "NA", "NA", "NA", "NA",
        0.08, 0.10, 0.05, 0.05, 0.14, 0.14, 0.14, 0.14, 0.20, 0.20,
    ])
    ws.append([
        "Lower Limit ----->", "", "", "NA", "NA", "NA", "NA",
        -0.08, -0.10, -0.05, -0.05, -0.14, -0.14, -0.14, -0.14, -0.20, -0.20,
    ])
    ws.append([
        "", "2026-10-01 08:00:00", "SN_100", 1.1, 1.2, 2.1, 2.2,
        0.02, 0.12, 0.01, -0.02, 0.05, -0.04, 0.06, 0.16, 0.03, 0.04,
    ])
    ws.append([
        "", "2026-10-01 08:05:00", "SN_101", 1.0, 1.1, 2.0, 2.1,
        0.01, 0.03, 0.00, 0.01, 0.02, 0.01, 0.00, 0.03, 0.01, 0.02,
    ])
    wb.save(fa_path)

    # insight_raw_reader extracts Upper/Lower Limit even when marker sits in SerialNumber col!
    df_r, lims_r = read_insight_raw_sheet(fa_path, "Raw", header_row=2, return_limits=True)
    assert len(df_r) == 2
    assert lims_r["41Front"] == {"USL": 0.14, "LSL": -0.14}
    assert "31AA_TC_Raw" not in lims_r
    lims_e = extract_insight_raw_limits(fa_path, "Raw", header_row=2)
    assert lims_e["41Front"] == {"USL": 0.14, "LSL": -0.14}

    # Spec High / Spec Low marker placed past column 5 is also supported
    spec_path = tmp_path / "spec_high_low.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(["SN", "C1", "C2", "C3", "C4", "Marker", "M1"])
    ws2.append(["", "", "", "", "", "Spec High:", 0.25])
    ws2.append(["", "", "", "", "", "Spec Low:", -0.25])
    ws2.append(["U1", 1, 2, 3, 4, "", 0.05])
    wb2.save(spec_path)
    _, lims_s = read_insight_raw_sheet(spec_path, ws2.title, header_row=1, return_limits=True)
    assert lims_s["M1"] == {"USL": 0.25, "LSL": -0.25}

    # Smart grouping splits 41*, 42*, Gap, Offset, TC_Raw, TP_Raw — no giant "Other" bucket!
    batch = load_fa_batch_files([fa_path])
    g_labels = [g.label for g in batch.metric_groups]
    assert not any(l.startswith("Other") for l in g_labels), f"Unexpected Other bucket: {g_labels}"
    assert any(l.startswith("41*") and "[spec]" in l for l in g_labels)
    assert any(l.startswith("42*") and "[spec]" in l for l in g_labels)
    assert any(l.startswith("Gap") and "[spec]" in l for l in g_labels)
    assert any(l.startswith("Offset") and "[spec]" in l for l in g_labels)
    # Spec'd groups ranked before unspec'd TC_Raw / TP_Raw
    first_unspec = next(i for i, l in enumerate(g_labels) if "[spec]" not in l)
    assert all("[spec]" in l for l in g_labels[:first_unspec])

    # Custom filter & checklist helper
    fg = filter_fa_columns_group(batch, "41")
    assert fg is not None and fg.columns == ["41Front", "41Left", "41Rear", "41Right"]

    # UI auto-fill & metric filter
    win = CpkFaAnalysisWindow(language="en")
    win.resize(1100, 760)
    win.show()
    try:
        win.load_fa_paths([str(fa_path)], append=False)
        qapp.processEvents()

        # Default first group is Offset (uniform ±0.05 -> auto-filled!)
        assert win.cmb_fa_metric.currentText().startswith("Offset")
        assert win.ed_fa_lsl.text() == "-0.05"
        assert win.ed_fa_usl.text() == "0.05"
        assert win.ed_fa_nom.placeholderText() == "(0)"
        assert "2/2" in win.lbl_fa_spec_badge.text()

        # Switch to Gap (varying 0.08 vs 0.10 -> empty text + range placeholder + exact step chart!)
        gap_idx = next(i for i in range(win.cmb_fa_metric.count()) if "Gap" in win.cmb_fa_metric.itemText(i))
        win.cmb_fa_metric.setCurrentIndex(gap_idx)
        qapp.processEvents()
        assert win.ed_fa_lsl.text() == ""
        assert win.ed_fa_usl.text() == ""
        assert "-0.1..-0.08" in win.ed_fa_lsl.placeholderText()
        assert "0.08..0.1" in win.ed_fa_usl.placeholderText()
        assert "Varying" in win.lbl_fa_spec_badge.text()

        # Switch to TC_Raw (no limits)
        tc_idx = next(i for i in range(win.cmb_fa_metric.count()) if "TC_Raw" in win.cmb_fa_metric.itemText(i))
        win.cmb_fa_metric.setCurrentIndex(tc_idx)
        qapp.processEvents()
        assert "No raw spec" in win.lbl_fa_spec_badge.text()

        # Metric keyword filter ("41") narrows options and auto-fills uniform ±0.14!
        win.ed_fa_metric_filter.setText("41")
        qapp.processEvents()
        assert win.cmb_fa_metric.count() >= 1
        assert "41" in win.cmb_fa_metric.currentText()
        assert win.ed_fa_lsl.text() == "-0.14"
        assert win.ed_fa_usl.text() == "0.14"
    finally:
        win.close()


def test_round4_cpk_multi_sheet_tabs_and_batch_export(qapp, tmp_path: Path):
    pa = _make_vendor_a_workbook(tmp_path / "MV_A.xlsx")
    pb = _make_vendor_b_workbook(tmp_path / "MV_B.xlsx")
    win = CpkFaAnalysisWindow(language="en")
    win.resize(1120, 740)
    win.show()
    try:
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        qapp.processEvents()

        # Both discovered SPC_KG groups (Data Input 1 pt & Raw data 4/5 pts) checked -> 2 switchable sheet tabs!
        assert len(win._groups) == 2
        win._set_visible_groups_checked(True)
        win.run_comparison()
        qapp.processEvents()
        assert win.cpk_sheet_tabs.count() == 2
        tab_labels = [win.cpk_sheet_tabs.tabText(i) for i in range(2)]
        assert all("SPC_KG" in lbl for lbl in tab_labels)

        # Switching sheet tabs updates active group and figure seamlessly
        g0_id = win._active_group.group_id
        win.cpk_sheet_tabs.setCurrentIndex(1)
        qapp.processEvents()
        assert win._active_group.group_id != g0_id

        # Clicking an unchecked row opens a single reusable Preview tab
        win._checked_group_ids = {win._groups[0].group_id}
        win.run_comparison()
        qapp.processEvents()
        assert win.cpk_sheet_tabs.count() == 1
        win.group_table.selectRow(1)
        qapp.processEvents()
        assert win.cpk_sheet_tabs.count() == 2
        assert "Preview:" in win.cpk_sheet_tabs.tabText(1)
        # Re-selecting row 1 reuses preview tab (no spam!)
        win.group_table.selectRow(0)
        win.group_table.selectRow(1)
        qapp.processEvents()
        assert win.cpk_sheet_tabs.count() == 2

        # Batch export ALL checked charts: multi-page PDF + PNG folder (300 DPI)
        win._set_visible_groups_checked(True)
        win.run_comparison()
        pdf_out = tmp_path / "all_cpk.pdf"
        saved_pdf = win.export_all_cpk_charts(pdf_out, fmt="pdf")
        assert len(saved_pdf) == 1 and pdf_out.exists() and pdf_out.stat().st_size > 5000

        png_dir = tmp_path / "cpk_pngs"
        saved_pngs = win.export_all_cpk_charts(png_dir, fmt="png_dir")
        assert len(saved_pngs) == 2 and all(p.exists() and p.stat().st_size > 3000 for p in saved_pngs)
    finally:
        win.close()


def test_round4_interactive_hover_click_unit_highlight_and_jmp_chrome(qapp, tmp_path: Path):
    from cpk_fa_window import _JmpBoxLegendHandler

    # ── Tab 1: JMP Chrome + Hover Tooltip + Click Unit Trajectory Highlight ──
    pa = _make_realistic_cpk_wb(tmp_path / "HL_A.xlsx", shift=0.0, inject_outlier=True, seed=11)
    pb = _make_realistic_cpk_wb(tmp_path / "HL_B.xlsx", shift=0.015, inject_outlier=False, seed=12)
    fa = _make_insight_raw_fa_xlsx(
        tmp_path / "HL_FA.xlsx",
        [
            {"Snapshot": "S1", "StartTime": "2026-10-01 10:00:00", "SerialNumber": "SN_HL", "31AA_Offset": 0.01, "31AB_Offset": 0.02, "31AC_Offset": 0.00, "31AA_TC_Raw": 1.0, "31AB_TC_Raw": 1.0, "31AC_TC_Raw": 1.0},
            {"Snapshot": "S2", "StartTime": "2026-10-02 10:00:00", "SerialNumber": "SN_HL", "31AA_Offset": 0.12, "31AB_Offset": 0.03, "31AC_Offset": 0.01, "31AA_TC_Raw": 1.2, "31AB_TC_Raw": 1.1, "31AC_TC_Raw": 1.0},
        ],
    )
    win = CpkFaAnalysisWindow(language="en")
    win.resize(1120, 740)
    win.show()
    try:
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        qapp.processEvents()

        # Select multi-point SPC (18 pts: 1_P1..4_P3)
        g_multi = next(g for g in win._groups if g.is_multi_point)
        win._render_group_chart(g_multi)
        sh = win._active_cpk_sheet()
        sh.canvas.draw()
        ax = sh.fig.axes[0]

        # Authentic JMP styling tokens & box legend handler & vertical group dividers
        assert ax.spines["left"].get_edgecolor()[:3] == pytest.approx((0xB8 / 255, 0xB6 / 255, 0xAC / 255), abs=0.02)
        leg = ax.get_legend()
        assert leg.get_title().get_text() == "Vendor"
        assert any(isinstance(h, _JmpBoxLegendHandler) for h in leg.get_legend_handler_map().values())
        assert any(
            ln.get_linestyle() == "--" and list(ln.get_xdata()) == [4.5, 4.5]
            for ln in ax.lines
        ), "Expected vertical group divider between 1_P* and 2_P*"

        # Hover over an isolated outlier dot -> JMP callout visible with Unit/SN, Point & [Outlier]!
        rec = next(p for p in sh._points if p.is_outlier)
        px, py = ax.transData.transform((rec.x, rec.y))
        sh._on_hover(MouseEvent("motion_notify_event", sh.canvas, round(px), round(py)))
        assert sh._hover_ann.get_visible()
        tip = sh._hover_ann.get_text()
        assert "Vendor:" in tip and "Unit / SN:" in tip and "Point:" in tip and "Value:" in tip
        assert "[Outlier]" in tip

        # Moving away to empty corner hides hover tooltip
        sh._on_hover(MouseEvent("motion_notify_event", sh.canvas, 2.0, 2.0))
        assert not sh._hover_ann.get_visible()

        # Drag > 4px does NOT trigger click highlight
        sh._on_press(MouseEvent("button_press_event", sh.canvas, round(px), round(py), button=1))
        sh._on_release(MouseEvent("button_release_event", sh.canvas, round(px) + 18, round(py), button=1))
        assert sh.highlighted_unit is None

        # Click dot (< 4px drag) highlights unit across ALL points + dims other dots to 0.18!
        sh._on_press(MouseEvent("button_press_event", sh.canvas, round(px), round(py), button=1))
        sh._on_release(MouseEvent("button_release_event", sh.canvas, round(px), round(py), button=1))
        assert sh.highlighted_unit == (rec.vendor_id, rec.unit_id)
        assert all(sc.get_alpha() == pytest.approx(0.18) for sc, _ in sh._scatter_artists)
        assert len(sh._highlight_artists) >= 2  # trajectory line + highlight markers

        # Esc clears highlight cleanly and restores scatter alphas
        sh._on_key(type("Ev", (), {"key": "escape"})())
        assert sh.highlighted_unit is None
        assert all(sc.get_alpha() == pytest.approx(orig) for sc, orig in sh._scatter_artists)

        # Single-point SPC click highlight shows halo + persistent callout annotation
        g_single = next(g for g in win._groups if not g.is_multi_point)
        win._render_group_chart(g_single)
        sh_s = win._active_cpk_sheet()
        sh_s.canvas.draw()
        rec_s = next((p for p in sh_s._points if p.is_outlier), sh_s._points[0])
        spx, spy = sh_s.fig.axes[0].transData.transform((rec_s.x, rec_s.y))
        sh_s._on_press(MouseEvent("button_press_event", sh_s.canvas, round(spx), round(spy), button=1))
        sh_s._on_release(MouseEvent("button_release_event", sh_s.canvas, round(spx), round(spy), button=1))
        assert sh_s.highlighted_unit == (rec_s.vendor_id, rec_s.unit_id)
        assert len(sh_s._highlight_artists) >= 2  # marker + callout annotation

        # ── Tab 2: FA Hover Vertex Tooltip + Click Bold Run & Station Hairline ──
        win.tabs.setCurrentIndex(1)
        win.load_fa_paths([str(fa)], append=False)
        qapp.processEvents()
        p0 = win._fa_panes[0]
        p0.canvas.draw()
        ax_f = p0.fig.axes[0]
        oos_v = next(v for v in p0._vertices if v.is_oos)
        vx, vy = ax_f.transData.transform((oos_v.x, oos_v.y))

        p0._on_chart_hover(MouseEvent("motion_notify_event", p0.canvas, vx, vy))
        assert p0._hover_ann.get_visible()
        ftip = p0._hover_ann.get_text()
        assert "SN: SN_HL" in ftip and "Station:" in ftip and "[OOS]" in ftip

        p0._on_chart_press(MouseEvent("button_press_event", p0.canvas, vx, vy, button=1))
        p0._on_chart_release(MouseEvent("button_release_event", p0.canvas, vx, vy, button=1))
        assert p0._highlighted_run_id == oos_v.run_id
        assert p0._highlighted_station_idx == oos_v.station_idx
        assert p0._station_vline.get_visible()
        assert p0._vertex_halo.get_visible()

        # Escape clears FA highlight & vertical hairline
        p0._on_chart_key(type("Ev", (), {"key": "escape"})())
        assert p0._highlighted_run_id is None
        assert p0._highlighted_station_idx is None
        assert not p0._station_vline.get_visible()
    finally:
        win.close()


def test_round4_review_bugfixes(qapp, tmp_path: Path):
    """Regression coverage for Round 4 review fixes (placeholder SN limits, suffix leftovers,
    custom gid collision, no-match filter, spurious editingFinished, live label tooltip,
    figure_leave_event, export hover hiding, and >6 lazy CPK sheet tabs)."""
    from cpk_fa_engine import _discover_fa_metric_groups, filter_fa_columns_group
    from insight_raw_reader import extract_insight_raw_limits, read_insight_raw_sheet

    # 1. Limit rows with placeholder SNs ("NA", "-", "----->") are extracted & dropped from data
    fa_ph = tmp_path / "ph_sn_limits.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Title"])
    ws.append(["Label", "StartTime", "SerialNumber", "41Front", "41Left", "A_Gap", "B_Gap", "31AA_TC_Raw"])
    ws.append(["Upper Limit ----->", "", "NA", 0.14, 0.14, 0.08, 0.10, "NA"])
    ws.append(["Lower Limit ----->", "", "-", -0.14, -0.14, -0.08, -0.10, "NA"])
    ws.append(["", "2026-10-01 08:00:00", "SN_REAL", 0.02, -0.01, 0.01, 0.03, 1.1])
    wb.save(fa_ph)

    df_ph, lims_ph = read_insight_raw_sheet(fa_ph, ws.title, header_row=2, return_limits=True)
    assert len(df_ph) == 1 and df_ph["SerialNumber"].iloc[0] == "SN_REAL"
    assert lims_ph["41Front"] == {"USL": 0.14, "LSL": -0.14}
    assert lims_ph["A_Gap"] == {"USL": 0.08, "LSL": -0.08}
    assert extract_insight_raw_limits(fa_ph, ws.title, header_row=2)["B_Gap"] == {"USL": 0.10, "LSL": -0.10}

    # 2. Single multi-suffix family alongside flat numeric-prefix cols does not fall into Other
    grps = _discover_fa_metric_groups(
        ["41Front", "41Left", "41Rear", "41Right", "A_Gap", "B_Gap", "C_Gap"],
        {c: {"LSL": -0.1, "USL": 0.1} for c in ("41Front", "41Left", "41Rear", "41Right", "A_Gap", "B_Gap", "C_Gap")},
    )
    assert any(g.label.startswith("41*") for g in grps)
    assert any(g.label.startswith("Gap") for g in grps)
    assert not any(g.group_id == "other::misc" for g in grps)

    # 3. Custom column selection group_id does not collide on identical column count
    batch = load_fa_batch_files([fa_ph])
    assert batch.limits_by_col["41Front"] == {"USL": 0.14, "LSL": -0.14}
    g_41 = filter_fa_columns_group(batch, "", selected_cols=["41Front", "41Left"])
    g_gap = filter_fa_columns_group(batch, "", selected_cols=["A_Gap", "B_Gap"])
    assert g_41 is not None and g_gap is not None and g_41.group_id != g_gap.group_id

    win = CpkFaAnalysisWindow(language="en")
    win.resize(1120, 740)
    win.show()
    try:
        win.tabs.setCurrentIndex(1)
        win.load_fa_paths([str(fa_ph)], append=False)
        qapp.processEvents()

        # 4. Non-matching filter returns None instead of silently showing metric_groups[0]
        win.ed_fa_metric_filter.setText("zzzz_no_match")
        qapp.processEvents()
        assert win.cmb_fa_metric.count() == 0
        assert win._current_fa_metric() is None
        assert win.ed_fa_lsl.text() == "" and win.ed_fa_usl.text() == ""
        assert win.lbl_fa_spec_badge.text() == ""
        win.ed_fa_metric_filter.clear()
        qapp.processEvents()

        # 5. Unmodified editingFinished on varying group must NOT record a bogus manual override
        gap_idx = next(i for i in range(win.cmb_fa_metric.count()) if "Gap" in win.cmb_fa_metric.itemText(i))
        win.cmb_fa_metric.setCurrentIndex(gap_idx)
        qapp.processEvents()
        gap_gid = win._current_fa_metric().group_id
        win.ed_fa_lsl.editingFinished.emit()
        qapp.processEvents()
        assert gap_gid not in win._fa_spec_overrides
        assert "Varying" in win.lbl_fa_spec_badge.text()

        # 6. Live inline Line Name edit updates vertex tooltip metadata immediately
        p0 = win._fa_panes[0]
        p0.canvas.draw()
        rid = p0._run_order[0].run_id
        p0._on_inline_label_edited(rid, "LIVE_RENAMED_T0")
        assert "Run: LIVE_RENAMED_T0" in p0.format_vertex_tooltip(p0._vertices[0])

        # 7. Hover tooltip hides on figure_leave_event (Tab 2)
        v0 = p0._vertices[0]
        vx, vy = p0.fig.axes[0].transData.transform((v0.x, v0.y))
        p0._on_chart_hover(MouseEvent("motion_notify_event", p0.canvas, round(vx), round(vy)))
        assert p0._hover_ann.get_visible()
        p0._on_chart_leave(None)
        assert not p0._hover_ann.get_visible()

        # 8. >6 CPK sheet tabs render lazily; hover hides on leave and during PDF export
        pa = tmp_path / "lazy_a.csv"
        pb = tmp_path / "lazy_b.csv"
        cols = ["SN"] + [f"SPC{i}" for i in range(1, 9)]
        rows_a = [",".join(cols), "USL," + ",".join(["0.5"] * 8), "LSL," + ",".join(["-0.5"] * 8)]
        rows_b = [",".join(cols), "USL," + ",".join(["0.5"] * 8), "LSL," + ",".join(["-0.5"] * 8)]
        for u in range(1, 10):
            rows_a.append(f"UA{u}," + ",".join([f"{(u - 5) * 0.03:.3f}"] * 8))
            rows_b.append(f"UB{u}," + ",".join([f"{(u - 5) * 0.025 + 0.02:.3f}"] * 8))
        pa.write_text("\n".join(rows_a), encoding="utf-8")
        pb.write_text("\n".join(rows_b), encoding="utf-8")

        win.tabs.setCurrentIndex(0)
        win.load_vendor("A", str(pa))
        win.load_vendor("B", str(pb))
        qapp.processEvents()
        assert win.cpk_sheet_tabs.count() == 8
        assert win._cpk_sheets[win._cpk_sheet_order[0]]._dirty is False
        assert all(win._cpk_sheets[gid]._dirty for gid in win._cpk_sheet_order[1:])

        win.cpk_sheet_tabs.setCurrentIndex(2)
        qapp.processEvents()
        sh2 = win._active_cpk_sheet()
        assert sh2._dirty is False
        sh2.canvas.draw()
        rec0 = sh2._points[0]
        px, py = sh2.fig.axes[0].transData.transform((rec0.x, rec0.y))
        sh2._on_hover(MouseEvent("motion_notify_event", sh2.canvas, round(px), round(py)))
        assert sh2._hover_ann.get_visible()
        sh2._on_leave(None)
        assert not sh2._hover_ann.get_visible()

        # Re-show hover, export PDF -> all dirty tabs rendered & hover restored cleanly
        sh2._on_hover(MouseEvent("motion_notify_event", sh2.canvas, round(px), round(py)))
        assert sh2._hover_ann.get_visible()
        pdf_out = tmp_path / "lazy_all.pdf"
        win.export_all_cpk_charts(pdf_out, fmt="pdf")
        assert pdf_out.exists() and pdf_out.stat().st_size > 10000
        assert all(not win._cpk_sheets[gid]._dirty for gid in win._cpk_sheet_order)
        assert sh2._hover_ann.get_visible()
    finally:
        win.close()

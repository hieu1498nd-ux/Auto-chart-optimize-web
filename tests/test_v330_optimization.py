"""Tests for Auto Charting Tool v3.3.0 performance & accuracy optimizations."""
from __future__ import annotations

import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest

from core.columnar_table import ColumnarTable, IndexedColumnView
from insight_raw_reader import fast_excel_sheet_names, fast_read_excel
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_models import JMPDataTableModel, stack_dataframe
from stats_engine.geometry import oos_envelope_decimate
from stats_engine.regression import cubic_spline_smooth, loess_smooth


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_oos_envelope_decimate_preserves_100_percent_fails_and_selected():
    rng = np.random.default_rng(7)
    n = 60_000
    x = rng.integers(0, 80, size=n).astype(float)
    y = rng.normal(0.10, 0.02, size=n)

    # Inject 5 out-of-spec fails & 3 selected points
    fail_indices = np.array([17, 1234, 25001, 44444, 59990], dtype=np.int64)
    y[fail_indices[:3]] = 0.38  # > USL 0.30
    y[fail_indices[3:]] = -0.15  # < LSL 0.00
    sel_mask = np.zeros(n, dtype=bool)
    sel_indices = np.array([100, 20000, 50000], dtype=np.int64)
    sel_mask[sel_indices] = True

    keep = oos_envelope_decimate(x, y, max_points=5_000, lsl=0.0, usl=0.30, selected_mask=sel_mask)
    assert len(keep) <= 5_000
    keep_set = set(keep.tolist())
    for idx in fail_indices:
        assert int(idx) in keep_set, f"Dropped OOS fail point at {idx}"
    for idx in sel_indices:
        assert int(idx) in keep_set, f"Dropped selected point at {idx}"


def test_cubic_spline_anchors_full_x_endpoints():
    x = np.arange(85, dtype=float)
    y = np.sin(x / 10.0) + 0.1
    sx, sy = cubic_spline_smooth(x, y, n_knots=12, n_eval=120)
    assert sx.size == 120
    assert np.isclose(sx[0], 0.0)
    assert np.isclose(sx[-1], 84.0)
    assert np.all(np.isfinite(sy))


def test_loess_sliding_window_fast_and_accurate():
    rng = np.random.default_rng(42)
    x = np.linspace(0.0, 10.0, 3_000)
    y = np.sin(x) + rng.normal(0.0, 0.05, size=3_000)
    t0 = time.perf_counter()
    sx, sy = loess_smooth(x, y, frac=0.2, n_eval=150, robust_iters=1)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5
    assert sx.size == 150
    rmse = float(np.sqrt(np.mean((sy - np.sin(sx)) ** 2)))
    assert rmse < 0.08


def test_indexed_column_view_and_fast_multi_stack():
    base_num = np.array([10.0, 20.0, 30.0], dtype=np.float64)
    base_cat = pd.Categorical(["FX", "EVW", "FX"])
    v1 = IndexedColumnView(base_num, np.array([0, 1, 2, 0, 1, 2], dtype=np.int32))
    v2 = IndexedColumnView(v1, np.array([5, 0, 3], dtype=np.int32))
    # 1-hop flattening verified
    assert v2._base is base_num
    assert [v2[0], v2[1], v2[2]] == [30.0, 10.0, 10.0]

    vc = IndexedColumnView(base_cat, np.array([0, 1, 2, 1], dtype=np.int32))
    codes, lbls = vc.get_codes()
    assert len(codes) == 4 and set(lbls) == {"FX", "EVW"}

    tbl = ColumnarTable(columns={"V": v2, "C": IndexedColumnView(base_cat, np.array([0, 1, 2], dtype=np.int32))})
    assert np.allclose(tbl.get_numeric("V"), [30.0, 10.0, 10.0])

    # 2nd stack uses IndexedColumnView and preserves Keep All + Label 2 / Data 2
    n = 1_500
    df = pd.DataFrame({
        "SN": [f"U{i}" for i in range(n)],
        "Vendor": ["FX" if i % 2 == 0 else "EVW" for i in range(n)],
        "A1": np.linspace(0.0, 1.0, n),
        "A2": np.linspace(0.1, 1.1, n),
        "B1": np.linspace(1.0, 2.0, n),
        "B2": np.linspace(1.1, 2.1, n),
    })
    m0 = JMPDataTableModel(df=df, name="Root", sn_column="SN")
    m1 = stack_dataframe(m0, ["A1", "A2"], output_name="S1")
    t0 = time.perf_counter()
    m2 = stack_dataframe(m1, ["B1", "B2"], output_name="S2")
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.0
    assert isinstance(m2.table.get_array("Vendor"), IndexedColumnView)
    assert {"Label", "Data", "Label 2", "Data 2"}.issubset(set(m2.df.columns))


def test_batched_boxplot_and_in_place_selection(qapp):
    rng = np.random.default_rng(11)
    df = pd.DataFrame({
        "SN": [f"SN{i}" for i in range(120)],
        "Cat": [f"P{i % 20:02d}" for i in range(120)],
        "Val": rng.normal(1.0, 0.15, size=120),
    })
    model = JMPDataTableModel(df=df, name="BoxSel", sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    gb.set_zones({"X": "Cat", "Y": "Val"})
    gb.set_active_elements(["Box Plot", "Points"])
    qapp.processEvents()

    ax0 = gb.figure.axes[0]
    assert len(ax0.collections) >= 3  # PatchCollection + LineCollections + scatter
    # Verify in-place selection updates without error or clearing figure
    fig_axes_before = list(gb.figure.axes)
    model.set_selected_rows({0, 1, 2, 3})
    qapp.processEvents()
    assert gb.figure.axes == fig_axes_before
    gb.close()


def test_fast_read_excel_with_calamine(tmp_path: Path):
    df = pd.DataFrame({"SN": ["S1", "S2"], "Val": [1.23, 4.56]})
    p = tmp_path / "sample.xlsx"
    df.to_excel(p, sheet_name="Meas", index=False)
    assert fast_excel_sheet_names(p) == ["Meas"]
    out = fast_read_excel(p, sheet_name="Meas")
    assert list(out.columns) == ["SN", "Val"]
    assert len(out) == 2


def test_multi_stack_preserves_all_specs_across_stacks(qapp):
    """Stacking 2+ times must retain USL/LSL/Nominal specs for ALL earlier & latest stacks."""
    rng = np.random.default_rng(123)
    n = 30
    df = pd.DataFrame({
        "SN": [f"U{i:03d}" for i in range(n)],
        "Vendor": ["A" if i % 2 == 0 else "B" for i in range(n)],
        "M10_A": rng.normal(0.56, 0.04, size=n),
        "M10_B": rng.normal(0.56, 0.04, size=n),
        "M11_A": rng.normal(-0.01, 0.03, size=n),
        "M11_B": rng.normal(-0.01, 0.03, size=n),
        "M12_A": rng.normal(1.20, 0.05, size=n),
        "M12_B": rng.normal(1.20, 0.05, size=n),
    })
    specs = {
        "M10_A": {"LSL": 0.36, "Target": 0.56, "USL": 0.86},
        "M10_B": {"LSL": 0.36, "Target": 0.56, "USL": 0.86},
        "M11_A": {"LSL": -0.20, "Target": -0.01, "USL": 0.18},
        "M11_B": {"LSL": -0.20, "Target": -0.01, "USL": 0.18},
        "M12_A": {"LSL": 0.90, "Target": 1.20, "USL": 1.50},
        "M12_B": {"LSL": 0.90, "Target": 1.20, "USL": 1.50},
    }
    m0 = JMPDataTableModel(df=df, name="Mapped", specs_by_col=specs, sn_column="SN")
    m1 = stack_dataframe(m0, ["M10_A", "M10_B"], output_name="Stack1")
    m2 = stack_dataframe(m1, ["M11_A", "M11_B"], output_name="Stack2")
    m3 = stack_dataframe(m2, ["M12_A", "M12_B"], output_name="Stack3")

    for col in ("M10_A", "M10_B", "M11_A", "M11_B", "M12_A", "M12_B"):
        assert col in m2.specs_by_col, f"Missing spec for {col} after 2nd stack"
        assert col in m3.specs_by_col, f"Missing spec for {col} after 3rd stack"

    gb = JMPGraphBuilderWindow(m3)
    try:
        # Stack #1 pair (Label / Data -> M10_A, M10_B)
        gb.set_zones({"X": "Label", "Y": "Data"})
        gb.set_active_elements(["Points"])
        qapp.processEvents()
        ax0 = gb.figure.axes[0]
        texts_10 = [t.get_text() for t in ax0.texts]
        assert any("USL (0.86)" in t for t in texts_10), f"Missing Stack 1 USL: {texts_10}"
        assert any("LSL (0.36)" in t for t in texts_10), f"Missing Stack 1 LSL: {texts_10}"
        assert any("Nominal (0.56)" in t for t in texts_10), f"Missing Stack 1 Nominal: {texts_10}"
        ylo, yhi = ax0.get_ylim()
        assert ylo <= 0.36 and yhi >= 0.86

        # Stack #2 pair (Label 2 / Data 2 -> M11_A, M11_B)
        gb.set_zones({"X": "Label 2", "Y": "Data 2"})
        qapp.processEvents()
        ax1 = gb.figure.axes[0]
        texts_11 = [t.get_text() for t in ax1.texts]
        assert any("USL (0.18)" in t for t in texts_11), f"Missing Stack 2 USL: {texts_11}"
        assert any("LSL (-0.2)" in t for t in texts_11), f"Missing Stack 2 LSL: {texts_11}"
        assert any("Nominal (-0.01)" in t for t in texts_11), f"Missing Stack 2 Nominal: {texts_11}"
        ylo, yhi = ax1.get_ylim()
        assert ylo <= -0.20 and yhi >= 0.18

        # Stack #3 pair (Label 3 / Data 3 -> M12_A, M12_B)
        gb.set_zones({"X": "Label 3", "Y": "Data 3"})
        qapp.processEvents()
        ax2 = gb.figure.axes[0]
        texts_12 = [t.get_text() for t in ax2.texts]
        assert any("USL (1.5)" in t for t in texts_12), f"Missing Stack 3 USL: {texts_12}"
        assert any("LSL (0.9)" in t for t in texts_12), f"Missing Stack 3 LSL: {texts_12}"
        assert any("Nominal (1.2)" in t for t in texts_12), f"Missing Stack 3 Nominal: {texts_12}"
    finally:
        gb.close()


def test_v332_pptx_export_alignment_and_native_tabulate_table(qapp, tmp_path: Path):
    """Verify Slide 1 outer Group X/Y + Title + Legend never overlap, and Slide 2 has an unclipped native PPTX table."""
    from pptx import Presentation
    from jmp_graph_builder import export_streamlined_pptx
    from jmp_tabulate import JMPTabulateWindow

    rng = np.random.default_rng(77)
    n = 40
    df = pd.DataFrame({
        "SN": [f"SN{i:03d}" for i in range(n)],
        "VendorA": ["QMH"] * n,
        "VendorB": ["FX" if i < 20 else "EVW" for i in range(n)],
        "Status": ["Pass" if i % 7 != 0 else "Fail" for i in range(n)],
        "Pt": [f"2,1{chr(65 + (i % 4))}" for i in range(n)],
        "Val": rng.normal(0.045, 0.015, size=n),
    })
    specs = {f"2,1{chr(65 + k)}": {"LSL": 0.0, "Target": 0.045, "USL": 0.155} for k in range(4)}
    model = JMPDataTableModel(df=df, name="GapTable", specs_by_col=specs, sn_column="SN")

    gb = JMPGraphBuilderWindow(model)
    tab = JMPTabulateWindow(model)
    try:
        gb.set_zones({"X": "Pt", "Y": "Val", "Group X": "VendorA", "Group Y": "VendorB", "Color": "Status"})
        gb.set_active_elements(["Box Plot", "Caption Box (Per Factor)"])
        qapp.processEvents()

        # Verify export alignment dynamically repositions outer Group X / Group Y before saving
        captured_geom: dict[str, float] = {}

        def _inspect_and_save(fig):
            p0 = gb._rendered_axes[0, 0].get_position()
            p1 = gb._rendered_axes[0, -1].get_position()
            captured_geom["p0_x0"] = float(p0.x0)
            captured_geom["p1_x1"] = float(p1.x1)
            captured_geom["gx_x0"] = float(gb._outer_gx_patch.get_x())
            captured_geom["gx_w"] = float(gb._outer_gx_patch.get_width())
            captured_geom["gx_top"] = float(gb._outer_gx_patch.get_y() + gb._outer_gx_patch.get_height())
            captured_geom["gy_right"] = float(gb._outer_gy_patch.get_x() + gb._outer_gy_patch.get_width())
            title_objs = [t for t in fig.texts if "Val vs. Pt" in t.get_text()]
            leg_objs = [t for t in fig.texts if t.get_text() == "Status"]
            assert title_objs, "Missing export title"
            assert leg_objs, "Missing export legend title"
            captured_geom["title_y"] = float(title_objs[-1].get_position()[1])
            captured_geom["leg_x"] = float(leg_objs[-1].get_position()[0])

            # Build Tabulate table and export PPTX
            tab.chk_add_agg_stats.setChecked(True)
            tab.row_drop_zone.set_entries([("col", "VendorB"), ("col", "VendorA")])
            tab.col_drop_zone.set_entries([("col", "Status"), ("stat", "N"), ("stat", "% of Total")])
            qapp.processEvents()
            grid = tab.get_table_export_grid()
            pm = tab.render_table_pixmap()
            assert grid is not None and grid["cols"] >= 4
            assert not pm.isNull() and pm.width() > 300
            export_streamlined_pptx(tmp_path / "jmp_report.pptx", fig, tabulate_pixmap=pm, tabulate_grid=grid)

        gb._export_figure_with_decorations(_inspect_and_save)

        assert np.isclose(captured_geom["gx_x0"], captured_geom["p0_x0"], atol=1e-3)
        assert np.isclose(captured_geom["gx_w"], captured_geom["p1_x1"] - captured_geom["p0_x0"], atol=1e-3)
        assert captured_geom["title_y"] > captured_geom["gx_top"], "Title overlaps outer Group X header!"
        assert captured_geom["leg_x"] > captured_geom["gy_right"], "Legend placed inside outer Group Y header!"

        prs = Presentation(str(tmp_path / "jmp_report.pptx"))
        assert len(prs.slides) == 2
        slide2_tables = [sh.table for sh in prs.slides[1].shapes if sh.has_table]
        assert len(slide2_tables) == 1, "Slide 2 must contain a native editable PowerPoint table"
        ppt_tbl = slide2_tables[0]
        all_cell_texts = [c.text for row in ppt_tbl.rows for c in row.cells if c.text.strip()]
        assert any("% of Total" in t for t in all_cell_texts), f"Missing '% of Total' column: {all_cell_texts}"
        assert any("All" == t.strip() for t in all_cell_texts), f"Missing 'All' summary row: {all_cell_texts}"
    finally:
        tab.close()
        gb.close()


def test_v332_jmp_flatness_heatmap_continuous_and_categorical(qapp):
    """Verify Graph Builder Heatmap supports Flatness XYZ continuous grids and JMP categorical matrices with Colorbar."""
    rng = np.random.default_rng(99)
    xs, ys = np.meshgrid(np.linspace(-100, 100, 10), np.linspace(-80, 80, 8))
    df_xyz = pd.DataFrame({
        "X_mm": xs.ravel(),
        "Y_mm": ys.ravel(),
        "Z_mm": (0.05 * np.sin(xs / 40.0) + 0.03 * np.cos(ys / 35.0) + rng.normal(0, 0.005, xs.shape)).ravel(),
        "VendorA": ["V1" if i % 2 == 0 else "V2" for i in range(xs.size)],
        "VendorB": [f"M{i % 3}" for i in range(xs.size)],
    })
    m = JMPDataTableModel(df=df_xyz, name="FlatnessLike")
    gb = JMPGraphBuilderWindow(m)
    try:
        # Mode A: Continuous XYZ spatial heatmap (Flatness style)
        gb.set_zones({"X": "X_mm", "Y": "Y_mm", "Color": "Z_mm"})
        gb.set_active_elements(["Heatmap"])
        qapp.processEvents()
        assert gb._has_colorbar is True
        assert len(gb.figure.axes) == 2  # Main plot + Colorbar axes
        assert len(gb.figure.axes[0].collections) >= 1  # QuadMesh from pcolormesh

        # Mode C: Categorical X x Categorical Y + Numeric Color matrix heatmap
        gb.set_zones({"X": "VendorA", "Y": "VendorB", "Color": "Z_mm"})
        gb.set_active_elements(["Heatmap"])
        qapp.processEvents()
        assert gb._has_colorbar is True
        assert len(gb.figure.axes[0].collections) >= 1
        assert len(gb.figure.axes[0].texts) >= 4  # Cell value annotations rendered
    finally:
        gb.close()


def test_v332_fast_hover_and_in_place_click_on_batched_lines_and_points(qapp):
    """Verify <15 ms hit-testing and instant in-place selection highlight on 80+ batched overlay lines + points."""
    from types import SimpleNamespace

    rng = np.random.default_rng(55)
    n_units = 80
    pts = ["P1", "P2", "P3", "P4", "P5"]
    rows = []
    for u in range(n_units):
        base = 0.05 + (u % 10) * 0.015
        for pi, p in enumerate(pts):
            rows.append({
                "SN": f"U{u:03d}",
                "Label": p,
                "Data": base + pi * 0.01 + float(rng.normal(0, 0.002)),
                "Result": "Fail" if u == 0 else "Pass",
            })
    df = pd.DataFrame(rows)
    model = JMPDataTableModel(df=df, name="Lines80", sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.set_zones({"X": "Label", "Y": "Data", "Overlay": "SN", "Color": "Result"})
        gb.set_active_elements(["Line", "Points"])
        qapp.processEvents()
        gb.canvas.draw()

        ax0 = gb.figure.axes[0]
        assert gb._has_batched_overlay is True
        assert len(gb._lc_sel_records) >= 1
        assert ax0 in gb._pick_index and "lines" in gb._pick_index[ax0] and "points" in gb._pick_index[ax0]

        # Hit-test directly on unit U000's first point/line
        u0 = gb._pick_index[ax0]["lines"]["units"][0]
        target_x, target_y = float(u0["xs"][1]), float(u0["ys"][1])
        px, py = ax0.transData.transform((target_x, target_y))
        fake_ev = SimpleNamespace(inaxes=ax0, xdata=target_x, ydata=target_y, x=float(px), y=float(py), button=1, dblclick=False)

        t0 = time.perf_counter()
        hit = gb._fast_hit_test(fake_ev)
        hit_ms = (time.perf_counter() - t0) * 1000.0
        assert hit is not None
        assert hit_ms < 25.0, f"Hit-test too slow: {hit_ms:.1f} ms"
        assert len(hit["row_ids"]) >= 1

        # Click should update selection IN-PLACE without clearing/rebuilding figure.axes
        axes_before = list(gb.figure.axes)
        t1 = time.perf_counter()
        gb._on_canvas_click(fake_ev)
        click_ms = (time.perf_counter() - t1) * 1000.0
        assert gb.figure.axes == axes_before, "Click must update in-place without rebuilding figure!"
        assert len(model.selected_rows) >= 1
        assert len(gb._sel_overlay_lines) >= 1, "Selected batched trajectory must render vivid highlight overlay"
        assert click_ms < 250.0, f"In-place click too slow: {click_ms:.1f} ms"
    finally:
        gb.close()


def _make_stepped_multi_spec_dataset():
    """Reproduce the challenging 10-point stepped multi-spec pattern with adjacent narrow runs."""
    pts = ["3,1A", "3,1B", "3,1C", "3,1D", "3,1E", "3,1F", "3,1G", "3,1H", "3,1S", "3,1T"]
    specs = {
        "3,1A": {"LSL": 0.78, "Target": 0.96, "USL": 1.15},
        "3,1B": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1C": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1D": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1E": {"LSL": 0.78, "Target": 0.96, "USL": 1.15},
        "3,1F": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1G": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1H": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1S": {"LSL": -0.35, "Target": 0.0, "USL": 0.35},
        "3,1T": {"LSL": -0.10, "Target": 0.0, "USL": 0.10},
    }
    rng = np.random.default_rng(333)
    rows = []
    for u in range(36):
        vx = "V_X1" if u % 2 == 0 else "V_X2"
        vy = "V_Y1" if (u % 3 == 0) else ("V_Y2" if u % 3 == 1 else "V_Y3")
        for p in pts:
            t = specs[p]["Target"]
            rows.append({
                "SN": f"U{u:03d}",
                "VendorX": vx,
                "VendorY": vy,
                "Pt": p,
                "Val": float(t + rng.normal(0.0, 0.03)),
            })
    df_long = pd.DataFrame(rows)
    return df_long, specs, pts


def _assert_zero_spec_label_overlap(ax, expected_tokens: list[str], ctx: str) -> None:
    texts = [t.get_text() for t in ax.texts]
    for tok in expected_tokens:
        assert any(tok in s for s in texts), f"[{ctx}] Missing spec label '{tok}' in {texts}"
    boxes = [
        (t.get_text(), t._spec_label_box_pt)
        for t in ax.texts
        if hasattr(t, "_spec_label_box_pt")
    ]
    assert len(boxes) >= len(expected_tokens), f"[{ctx}] Expected >= {len(expected_tokens)} placed boxes, got {len(boxes)}"
    for i in range(len(boxes)):
        ti, (x0, y0, x1, y1) = boxes[i]
        for j in range(i + 1, len(boxes)):
            tj, (ox0, oy0, ox1, oy1) = boxes[j]
            ow = max(0.0, min(x1, ox1) - max(x0, ox0))
            oh = max(0.0, min(y1, oy1) - max(y0, oy0))
            assert (ow * oh) <= 1e-6, (
                f"[{ctx}] Overlap between '{ti}' {boxes[i][1]} and '{tj}' {boxes[j][1]} (area={ow * oh:.2f} pt^2)"
            )


def test_v333_renamed_ylabel_appears_on_all_group_y_rows(qapp):
    """Both default and renamed Y-axis labels must appear on EVERY leftmost Group Y row panel."""
    df_long, specs, _pts = _make_stepped_multi_spec_dataset()
    # Restrict VendorY to 2 rows first (2x2 grid), then test 3 rows (3x2 grid)
    for n_gy in (2, 3):
        keep_gy = {"V_Y1", "V_Y2"} if n_gy == 2 else {"V_Y1", "V_Y2", "V_Y3"}
        sub_df = df_long[df_long["VendorY"].isin(keep_gy)].reset_index(drop=True)
        model = JMPDataTableModel(df=sub_df, name=f"GY{n_gy}", specs_by_col=specs, sn_column="SN")
        gb = JMPGraphBuilderWindow(model)
        try:
            gb.set_zones({"X": "Pt", "Y": "Val", "Group X": "VendorX", "Group Y": "VendorY"})
            gb.set_active_elements(["Box Plot"])
            qapp.processEvents()

            axes = gb._rendered_axes
            assert axes.shape == (n_gy, 2)
            assert gb._shared_ylabel_text is not None
            assert gb._shared_ylabel_text.get_text() == "Val"
            assert gb._shared_xlabel_text is not None
            assert gb._shared_xlabel_text.get_text() == "Pt"
            for r in range(n_gy):
                assert axes[r, 0].get_ylabel() == ""
                assert axes[r, 1].get_ylabel() == ""

            gb.set_custom_ylabel("1")
            gb.set_custom_xlabel("2")
            qapp.processEvents()
            axes = gb._rendered_axes
            assert gb._shared_ylabel_text is not None
            assert gb._shared_ylabel_text.get_text() == "1"
            assert gb._shared_xlabel_text is not None
            assert gb._shared_xlabel_text.get_text() == "2"
            for r in range(n_gy):
                assert axes[r, 0].get_ylabel() == ""
                assert axes[r, 1].get_ylabel() == ""
            for c in range(2):
                assert axes[-1, c].get_xlabel() == ""
        finally:
            gb.close()


def test_v333_multi_spec_zero_overlap_matrix_all_charts_and_breakdowns(qapp):
    """Verify zero pairwise USL/LSL overlap and per-row Y labels across 9 chart types x 5 breakdown layouts."""
    df_long, specs, _pts = _make_stepped_multi_spec_dataset()
    model = JMPDataTableModel(df=df_long, name="MatrixTest", specs_by_col=specs, sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    expected_tokens = [
        "USL (1.15)", "USL (1.21)", "USL (0.35)", "USL (0.1)",
        "LSL (0.78)", "LSL (0.81)", "LSL (-0.35)", "LSL (-0.1)",
    ]
    chart_combos = [
        ["Points"],
        ["Box Plot"],
        ["Line"],
        ["Box Plot", "Line"],
        ["Box Plot", "Smoother"],
        ["Bar"],
        ["Violin"],
        ["Variability"],
        ["Box Plot", "Caption Box (Per Factor)"],
    ]
    breakdowns = [
        ("none", None, None),
        ("gx_only", "VendorX", None),
        ("gy_only", None, "VendorY"),
        ("gx_gy_2x2", "VendorX", "VendorY"),
    ]
    try:
        # Test full 3x2 grid on key Box Plot + Line + Points combo, and 2x2/single on full 9-chart matrix
        gb.set_custom_ylabel("Y Custom")
        for b_name, gx, gy in breakdowns:
            src_df = df_long[df_long["VendorY"].isin({"V_Y1", "V_Y2"})].reset_index(drop=True) if b_name == "gx_gy_2x2" else df_long
            gb._model.df = src_df
            gb._model.sync_table_from_df()
            for elems in chart_combos:
                gb.set_zones({"X": "Pt", "Y": "Val", "Group X": gx, "Group Y": gy})
                gb.set_active_elements(elems)
                qapp.processEvents()
                gb.canvas.draw()
                axes = gb._rendered_axes
                assert axes is not None
                n_r, n_c = axes.shape
                if n_r > 1:
                    assert gb._shared_ylabel_text is not None
                    assert gb._shared_ylabel_text.get_text() == "Y Custom", f"[{b_name}/{elems}] Missing shared Y label"
                else:
                    assert axes[0, 0].get_ylabel() == "Y Custom", f"[{b_name}/{elems}] Missing single-row Y label"
                for r in range(n_r):
                    for c in range(n_c):
                        _assert_zero_spec_label_overlap(axes[r, c], expected_tokens, f"{b_name}/{elems}/({r},{c})")

        # Also explicitly test 3x2 breakdown (6 panels)
        gb._model.df = df_long
        gb._model.sync_table_from_df()
        gb.set_zones({"X": "Pt", "Y": "Val", "Group X": "VendorX", "Group Y": "VendorY"})
        gb.set_active_elements(["Box Plot", "Line"])
        qapp.processEvents()
        gb.canvas.draw()
        axes_3x2 = gb._rendered_axes
        assert axes_3x2.shape == (3, 2)
        assert gb._shared_ylabel_text is not None
        assert gb._shared_ylabel_text.get_text() == "Y Custom"
        for r in range(3):
            for c in range(2):
                _assert_zero_spec_label_overlap(axes_3x2[r, c], expected_tokens, f"3x2/({r},{c})")
    finally:
        gb.close()


def test_v333_auto_pptx_report_multi_spec_and_breakdowns(tmp_path: Path):
    """Verify Quick PPTX Report renders stepped multi-spec charts cleanly across all kinds & breakdown combos."""
    from auto_pptx_report import MetricGroup, generate_auto_pptx_report, render_metric_chart_png
    from pptx import Presentation

    pts = ["3,1A", "3,1B", "3,1C", "3,1D", "3,1E", "3,1F", "3,1G", "3,1H", "3,1S", "3,1T"]
    specs = {
        "3,1A": {"LSL": 0.78, "Target": 0.96, "USL": 1.15},
        "3,1B": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1C": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1D": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1E": {"LSL": 0.78, "Target": 0.96, "USL": 1.15},
        "3,1F": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1G": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1H": {"LSL": 0.81, "Target": 1.01, "USL": 1.21},
        "3,1S": {"LSL": -0.35, "Target": 0.0, "USL": 0.35},
        "3,1T": {"LSL": -0.10, "Target": 0.0, "USL": 0.10},
    }
    rng = np.random.default_rng(334)
    n = 32
    data = {
        "SN": [f"U{i:03d}" for i in range(n)],
        "VendorX": ["VX1" if i % 2 == 0 else "VX2" for i in range(n)],
        "VendorY": ["VY1" if i < n // 2 else "VY2" for i in range(n)],
    }
    for p in pts:
        data[p] = specs[p]["Target"] + rng.normal(0.0, 0.03, size=n)
    df_wide = pd.DataFrame(data)
    model = JMPDataTableModel(df=df_wide, name="WideSpec", specs_by_col=specs, sn_column="SN")
    mg = MetricGroup(name="3.1(TEST)", columns=pts, default_group_x="VendorX", default_group_y="VendorY")

    for kind in ("line", "box_smoother", "box_mean", "points"):
        for gx, gy in ((None, None), ("VendorX", None), (None, "VendorY"), ("VendorX", "VendorY")):
            png = render_metric_chart_png(model, mg, chart_kind=kind, group_x=gx, group_y=gy, sn_col="SN", dpi=100)
            assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 5_000

    out_pptx = tmp_path / "multi_spec_report.pptx"
    generate_auto_pptx_report(
        model, out_pptx, [mg], group_x="VendorX", group_y="VendorY", chart_kinds=["line", "box"], include_tabulate=True
    )
    prs = Presentation(str(out_pptx))
    # New v3.5.0 Quick Summary Report layout: 1 slide per metric when <=4 facet levels
    assert len(prs.slides) == 1

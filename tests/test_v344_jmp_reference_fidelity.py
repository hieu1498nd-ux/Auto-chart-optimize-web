"""Regression tests for v3.4.4 exact JMP Multi-Line (Image 1) & Box Plot + Mean Curve (Image 2) fidelity."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.colors import to_hex
import numpy as np
import pandas as pd
import pytest

from auto_pptx_report import MetricGroup, render_metric_chart_png
from jmp_graph_builder import (
    JMP_FAIL_CRIMSON,
    JMP_PASS_BLUE,
    JMP_PASS_SPAGHETTI,
    JMPGraphBuilderWindow,
)
from jmp_models import JMPDataTableModel


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_jmp_reference_df(n_cats: int = 60, n_pass_per_panel: int = 30) -> tuple[pd.DataFrame, list[str]]:
    """Build a 2x2 dataset mirroring uploaded JMP Images 1 & 2 (1 Fail unit in bottom panels, missing NaNs)."""
    rng = np.random.default_rng(7)
    labels = [f"10{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(n_cats)]
    rows = []
    for gy in ("EVW", "FX"):
        for gx in ("EVW", "FX"):
            for u in range(n_pass_per_panel):
                sn = f"{gy}_{gx}_P{u:03d}"
                base_shift = rng.normal(0.0, 0.045)
                for xi, lbl in enumerate(labels):
                    val = 0.65 + base_shift + 0.06 * np.sin(xi / 5.0) + rng.normal(0.0, 0.015)
                    if u == 0 and xi == 10:
                        val = np.nan  # exercise Connect Through
                    if u == 1 and xi == 20:
                        val = 0.88  # genuine Pass outlier
                    rows.append({
                        "SN": sn,
                        "Housing VEndor": gx,
                        "Top Case Vendor": gy,
                        "10(DH2TC GAP)": "Pass",
                        "Label": lbl,
                        "Data": float(val),
                    })
            if gy == "FX":
                sn_f = f"{gy}_{gx}_F001"
                for xi, lbl in enumerate(labels):
                    val = 0.72 + 0.25 * np.exp(-((xi - 24) ** 2) / 36.0)
                    if xi == 15:
                        val = np.nan  # exercise Connect Through on Fail curve
                    rows.append({
                        "SN": sn_f,
                        "Housing VEndor": gx,
                        "Top Case Vendor": gy,
                        "10(DH2TC GAP)": "Fail",
                        "Label": lbl,
                        "Data": float(val),
                    })
    return pd.DataFrame(rows), labels


def test_jmp_image1_multiline_palette_seamless_grid_and_legend(qapp):
    df, labels = _make_jmp_reference_df(n_cats=60, n_pass_per_panel=25)
    model = JMPDataTableModel(df=df, name="JMPRefImg1", sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1280, 780)
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "Housing VEndor",
            "Group Y": "Top Case Vendor",
            "Overlay": "SN",
            "Color": "10(DH2TC GAP)",
        })
        gb.set_active_elements(["Line"])
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        # Title & legend match Image 1
        assert gb.lbl_graph_title.text() == "Data vs. Label"
        assert gb._last_legend_entries == [
            ("Fail", JMP_FAIL_CRIMSON, "line"),
            ("Pass", JMP_PASS_BLUE, "line"),
        ]

        # Seamless touching 2x2 grid & centered single axis titles
        assert gb.figure.subplotpars.wspace == 0.0
        assert gb.figure.subplotpars.hspace == 0.0
        assert gb._shared_xlabel_text is not None and gb._shared_xlabel_text.get_text() == "Label"
        assert gb._shared_ylabel_text is not None and gb._shared_ylabel_text.get_text() == "Data"

        # Bottom-right FX x FX panel has Pass soft periwinkle + Fail deep crimson strictly on top
        ax_br = gb._rendered_axes[1, 1]
        lcs = [c for c in ax_br.collections if isinstance(c, LineCollection)]
        pass_lcs = [c for c in lcs if to_hex(c.get_colors()[0]).casefold() == JMP_PASS_SPAGHETTI.casefold()]
        fail_lcs = [c for c in lcs if to_hex(c.get_colors()[0]).casefold() == JMP_FAIL_CRIMSON.casefold()]
        assert pass_lcs and fail_lcs
        assert fail_lcs[0].get_zorder() > pass_lcs[0].get_zorder()
        assert fail_lcs[0].get_linewidths()[0] > pass_lcs[0].get_linewidths()[0]

        # Single-row 90° auto-strided ticks keeping 100% of positions
        assert len(ax_br.get_xticks()) == len(labels)
        vis_x = [t for t in ax_br.get_xticklabels() if t.get_visible() and t.get_text().strip()]
        assert 10 <= len(vis_x) < len(labels)
        assert all(abs(t.get_rotation() - 90.0) < 1e-3 for t in vis_x)
        assert all(t.get_fontsize() >= 6.5 for t in vis_x)
    finally:
        gb.close()


def test_jmp_image2_box_plot_mean_curve_no_zigzag_and_controls(qapp):
    df, labels = _make_jmp_reference_df(n_cats=60, n_pass_per_panel=25)
    model = JMPDataTableModel(df=df, name="JMPRefImg2", sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1280, 780)
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "Housing VEndor",
            "Group Y": "Top Case Vendor",
            "Overlay": "10(DH2TC GAP)",
        })
        gb.set_active_elements(["Box Plot", "Line"])
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        # Title & dual JMP legend glyphs match Image 2
        assert gb.lbl_graph_title.text() == "Data & Mean(Data) vs. Label"
        assert gb._last_legend_entries == [
            ("Fail", JMP_PASS_BLUE, "box"),
            ("Pass", JMP_PASS_BLUE, "box"),
            ("Fail", JMP_FAIL_CRIMSON, "line"),
            ("Pass", JMP_PASS_BLUE, "line"),
        ]

        ax_br = gb._rendered_axes[1, 1]
        # 1. Mean curves are smooth aggregated curves (<= n_cats points, monotonic X, ZERO zigzag!)
        curve_lines = [ln for ln in ax_br.lines if ln.get_linestyle() != "None"]
        pass_curves = [ln for ln in curve_lines if to_hex(ln.get_color()).casefold() == JMP_PASS_BLUE.casefold()]
        fail_curves = [ln for ln in curve_lines if to_hex(ln.get_color()).casefold() == JMP_FAIL_CRIMSON.casefold()]
        assert len(pass_curves) == 1 and len(fail_curves) == 1
        assert fail_curves[0].get_zorder() > pass_curves[0].get_zorder()
        px_c = np.asarray(pass_curves[0].get_xdata(), dtype=float)
        fx_c = np.asarray(fail_curves[0].get_xdata(), dtype=float)
        assert len(px_c) == len(labels)
        assert len(fx_c) == len(labels) - 1  # NaN at index 15 connected through
        assert np.all(np.diff(px_c) > 0) and np.all(np.diff(fx_c) > 0)

        # 2. Box plots: ONLY Pass draws 60 boxes (N=1 Fail does NOT create a degenerate box or fake blue outlier!)
        pcs = [c for c in ax_br.collections if isinstance(c, PatchCollection)]
        assert len(pcs) == 1
        assert len(pcs[0].get_paths()) == len(labels)
        assert to_hex(pcs[0].get_edgecolor()[0]).casefold() == JMP_PASS_BLUE.casefold()
        # Verify NO horizontal whisker end-caps (2 vertical whisker segments per box = 120 segments, not 240!)
        box_lcs = [c for c in ax_br.collections if isinstance(c, LineCollection)]
        whisker_lcs = [c for c in box_lcs if len(c.get_segments()) == 2 * len(labels)]
        assert len(whisker_lcs) == 1
        # Verify Fail peak (0.97 at xi=24) does NOT appear as a blue Pass outlier dot!
        flier_lines = [ln for ln in ax_br.lines if ln.get_marker() == "o" and ln.get_linestyle() == "None"]
        assert flier_lines
        assert float(np.max(flier_lines[0].get_ydata())) < 0.92

        # 3. Working sidebar controls: Outliers toggle, Width Proportion, Box Style
        gb.chk_box_outliers.setChecked(False)
        qapp.processEvents()
        ax_no_out = gb._rendered_axes[1, 1]
        assert not [ln for ln in ax_no_out.lines if ln.get_marker() == "o" and ln.get_linestyle() == "None"]

        gb.chk_box_outliers.setChecked(True)
        gb.sp_box_width_prop.setValue(0.8)
        gb.cb_box_style.setCurrentText("Solid")
        qapp.processEvents()
        ax_wide = gb._rendered_axes[1, 1]
        pc_wide = [c for c in ax_wide.collections if isinstance(c, PatchCollection)][0]
        assert pc_wide.get_paths()[0].get_extents().width > 0.55
    finally:
        gb.close()


def test_auto_pptx_report_jmp_images_1_and_2_render():
    df_long, labels = _make_jmp_reference_df(n_cats=60, n_pass_per_panel=20)
    wide = df_long.pivot_table(
        index=["SN", "Housing VEndor", "Top Case Vendor", "10(DH2TC GAP)"],
        columns="Label",
        values="Data",
        aggfunc="mean",
    ).reset_index()
    specs = {c: {"LSL": 0.40, "Target": 0.65, "USL": 0.90} for c in labels}
    model = JMPDataTableModel(df=wide, name="PPTXJMPRef", specs_by_col=specs, sn_column="SN")
    mg = MetricGroup(
        name="10(DH2TC GAP)",
        columns=labels,
        status_col="10(DH2TC GAP)",
        default_group_x="Housing VEndor",
        default_group_y="Top Case Vendor",
    )
    png_line = render_metric_chart_png(
        model, mg, chart_kind="line", group_x="Housing VEndor", group_y="Top Case Vendor", dpi=110
    )
    png_box = render_metric_chart_png(
        model, mg, chart_kind="box_mean", group_x="Housing VEndor", group_y="Top Case Vendor", dpi=110
    )
    assert png_line.startswith(b"\x89PNG") and len(png_line) > 20_000
    assert png_box.startswith(b"\x89PNG") and len(png_box) > 20_000

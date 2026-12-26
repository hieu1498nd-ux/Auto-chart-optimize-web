"""Regression tests for v3.4.2 full-point shrinking labels, Data-Y Mean anchor, 4-panel picking & JMP 15-icon toolbar."""
from __future__ import annotations

import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest

from jmp_graph_builder import (
    ELEMENT_NAMES,
    JMPGraphBuilderWindow,
    TOOLBAR_ELEMENT_GROUPS,
    compute_adaptive_axis_layout,
)
from jmp_models import JMPDataTableModel


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _build_dense_df(n_cats: int = 92) -> tuple[pd.DataFrame, dict[str, dict[str, float | None]]]:
    rng = np.random.default_rng(42)
    cats = [f"11{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(n_cats)]
    rows = []
    specs: dict[str, dict[str, float | None]] = {}
    for i, cat in enumerate(cats):
        specs[cat] = {"LSL": -0.18, "Target": 0.0, "USL": 0.18 if i % 30 < 15 else 0.13}
        for gx in ("EVW", "FX"):
            for gy in ("FX", "EVW"):
                for u in range(4):
                    rows.append(
                        {
                            "SN": f"{gx}_{gy}_{u:02d}",
                            "Housing VEndor": gx,
                            "Top Case Vendor": gy,
                            "Label": cat,
                            "Data": float(rng.normal(0.0, 0.03)),
                        }
                    )
    return pd.DataFrame(rows), specs


def _boxes_overlap(b1, b2, pad: float = -0.5) -> bool:
    return not (
        b1.x1 + pad <= b2.x0
        or b2.x1 + pad <= b1.x0
        or b1.y1 + pad <= b2.y0
        or b2.y1 + pad <= b1.y0
    )


def test_adaptive_layout_keeps_all_points_and_staggers_readable():
    ang_s, fs_s, step_s = compute_adaptive_axis_layout(8, panel_w_in=9.0, max_chars=4)
    assert ang_s == 0.0 and step_s == 1 and fs_s >= 7.5

    ang_d, fs_d, step_d = compute_adaptive_axis_layout(92, panel_w_in=3.8, max_chars=4)
    assert ang_d == 90.0
    assert step_d >= 2  # Exact JMP single-row 90° auto-stride (NO vertical staggering!)
    assert fs_d >= 6.5

    ang_w, fs_w, step_w = compute_adaptive_axis_layout(92, panel_w_in=11.0, max_chars=4)
    assert fs_w >= 6.5
    assert step_w <= step_d


def test_dense_2x2_92pts_all_labels_kept_zero_overlap_and_data_y_mean(qapp):
    df, specs = _build_dense_df(92)
    model = JMPDataTableModel(df=df, name="Dense92_v344", specs_by_col=specs, sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    gb.show()
    gb.resize(1280, 780)
    gb.set_zones({
        "X": "Label",
        "Y": "Data",
        "Group X": "Housing VEndor",
        "Group Y": "Top Case Vendor",
        "Overlay": "SN",
    })
    gb.set_active_elements(["Line", "Caption Box (Per Factor)"])
    gb.render_graph()
    gb.canvas.draw()
    qapp.processEvents()

    renderer = gb.canvas.get_renderer()
    axes = gb._rendered_axes
    assert axes is not None and axes.shape == (2, 2)
    assert gb._shared_xlabel_text is not None
    xl_box = gb._shared_xlabel_text.get_window_extent(renderer=renderer)

    for r in range(2):
        for c in range(2):
            ax = axes[r, c]
            # 1. Bottom row keeps ALL 92 tick positions on ONE crisp 90° row with auto-strided readable labels
            if r == 1:
                assert len(ax.get_xticks()) == 92
                vis_ticks = [t for t in ax.get_xticklabels() if t.get_visible() and t.get_text().strip()]
                assert 10 <= len(vis_ticks) < 92
                assert all(t.get_fontsize() >= 6.5 for t in vis_ticks)
                assert all(abs(t.get_rotation() - 90.0) < 1e-3 for t in vis_ticks)
                bboxes = [t.get_window_extent(renderer=renderer) for t in vis_ticks]
                for i in range(len(bboxes)):
                    for j in range(i + 1, min(len(bboxes), i + 5)):
                        assert not _boxes_overlap(bboxes[i], bboxes[j]), (
                            f"Overlapping X ticks in ({r},{c}): {vis_ticks[i].get_text()} vs {vis_ticks[j].get_text()}"
                        )
                # Ensure shared X-axis title does not collide with bottom tick labels
                for i, tb in enumerate(bboxes):
                    assert not _boxes_overlap(xl_box, tb), (
                        f"shared xlabel overlaps X tick {vis_ticks[i].get_text()} in ({r},{c})"
                    )

            # 2. Single-row Mean values aligned with X stride, anchored to ax.transData, zero overlap
            mean_vals = [t for t in ax.texts if t.get_color() == "#1e3a8a" and t.get_text().strip() != "Mean"]
            mean_titles = [t for t in ax.texts if t.get_color() == "#1e3a8a" and t.get_text().strip() == "Mean"]
            assert 8 <= len(mean_vals) <= 92
            assert len(mean_titles) == 1
            assert all(t.get_fontsize() >= 6.0 for t in mean_vals)
            assert mean_vals[0].get_transform() == ax.transData
            assert mean_vals[0].get_position()[1] > 0.18  # strictly above max USL
            # All Mean labels sit on ONE shared Data-Y row (no multi-tier staggering)
            y_positions = {round(t.get_position()[1], 6) for t in mean_vals}
            assert len(y_positions) == 1

            val_boxes = [t.get_window_extent(renderer=renderer) for t in mean_vals]
            for i in range(len(val_boxes)):
                for j in range(i + 1, min(len(val_boxes), i + 5)):
                    assert not _boxes_overlap(val_boxes[i], val_boxes[j]), (
                        f"Overlapping Mean values in ({r},{c}): {mean_vals[i].get_text()} vs {mean_vals[j].get_text()}"
                    )
            title_box = mean_titles[0].get_window_extent(renderer=renderer)
            for i, vb in enumerate(val_boxes):
                assert not _boxes_overlap(title_box, vb), (
                    f"'Mean' title overlaps value {mean_vals[i].get_text()} in ({r},{c})"
                )

    # 3. Dragging/zooming Y-axis moves single-row Mean labels with Data-Y
    orig_y_px = mean_vals[0].get_window_extent(renderer=renderer).y0
    axes[0, 0].set_ylim(-0.25, 0.24)
    gb.canvas.draw()
    qapp.processEvents()
    renderer2 = gb.canvas.get_renderer()
    zoomed_val_y_data = mean_vals[0].get_position()[1]
    zoomed_y_px = mean_vals[0].get_window_extent(renderer=renderer2).y0
    assert zoomed_val_y_data > 0.18
    assert zoomed_y_px > orig_y_px

    gb.close()


def test_spec_ocr_wrapped_semicolon_and_cad_misreads():
    from spec_ocr import parse_spec_table_text

    base_rows = (
        "1IAA-11AC, | 11DE- 11DG | -0.01 | 0.10 | 0.10\n"
        "11AD, IIDD | -0.01 | 0.19 | 0.19\n"
        "11AE-11AY, | 11CI-11DC | -0.01 | 0.19 | 0.19\n"
        "{variant} | -0.01 | 0.14 | 0.17\n"
        "11AZ, 11CH | -0.01 | 0.19 | 0.19\n"
    )
    for variant in (
        "11BA-11BM:|1BU | -ICG",
        "11BA-11BM:1180 | - IICG",
        "11BA-11BM;11BU | -11CG",
    ):
        parsed = parse_spec_table_text(base_rows.format(variant=variant))
        assert len(parsed) == 10, f"Expected 10 rows for {variant!r}, got {parsed}"
        assert any(
            r["Start Point"] == "11BU"
            and r["End Point"] == "11CG"
            and r["USL"] == "0.13"
            and r["Target"] == "-0.01"
            and r["LSL"] == "-0.18"
            for r in parsed
        ), f"Missing 11BU-11CG for {variant!r}: {parsed}"


def test_four_panel_all_axes_pickable_and_brushable(qapp):
    df, specs = _build_dense_df(16)
    model = JMPDataTableModel(df=df, name="Pick4Panels", specs_by_col=specs, sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    gb.show()
    gb.resize(1200, 760)
    gb.set_zones({
        "X": "Label",
        "Y": "Data",
        "Group X": "Housing VEndor",
        "Group Y": "Top Case Vendor",
        "Overlay": "SN",
    })
    gb.set_active_elements(["Line"])
    gb.render_graph()
    gb.canvas.draw()
    qapp.processEvents()

    axes = gb._rendered_axes
    assert axes is not None and axes.shape == (2, 2)
    assert len(gb._rect_selectors) == 4

    for r in range(2):
        for c in range(2):
            ax = axes[r, c]
            bbox = ax.get_window_extent()
            cx = 0.5 * (bbox.x0 + bbox.x1)
            cy = 0.5 * (bbox.y0 + bbox.y1)
            ev_center = SimpleNamespace(x=cx, y=cy, inaxes=ax, xdata=7.5, ydata=0.0)
            assert gb._hit_axis_strip(ev_center) is None, f"Panel ({r},{c}) interior misclassified as axis strip!"
            # Hit-test on a known line vertex inside this exact panel
            pdata = gb._pick_index.get(ax)
            assert pdata and pdata.get("lines")
            u0 = pdata["lines"]["units"][0]
            ux, uy = float(u0["xs"][0]), float(u0["ys"][0])
            px, py = ax.transData.transform([[ux, uy]])[0]
            ev_hit = SimpleNamespace(x=float(px), y=float(py), inaxes=ax, xdata=ux, ydata=uy)
            hit = gb._fast_hit_test(ev_hit)
            assert hit is not None and hit["ax"] is ax, f"Failed to pick unit in panel ({r},{c})"

    gb.close()


def test_jmp_15_icon_grouped_toolbar_and_mosaic(qapp):
    df = pd.DataFrame({
        "X": ["A", "A", "A", "B", "B", "C"],
        "Y": [1.0, 2.0, 1.5, 2.5, 3.0, 1.2],
        "Grp": ["P", "P", "F", "P", "F", "P"],
    })
    model = JMPDataTableModel(df=df, name="Toolbar15")
    gb = JMPGraphBuilderWindow(model)
    assert len(TOOLBAR_ELEMENT_GROUPS) == 4
    assert [len(g) for g in TOOLBAR_ELEMENT_GROUPS] == [5, 5, 4, 1]
    assert len(ELEMENT_NAMES) == 15
    assert list(gb._elem_buttons.keys()) == list(ELEMENT_NAMES)
    assert "Formula" not in gb._elem_buttons
    for ename, btn in gb._elem_buttons.items():
        assert btn.text() == "", f"Button {ename} should be icon-only"
        assert not btn.icon().isNull()

    # Mosaic renders proportional stacked rectangles
    gb.set_zones({"X": "X", "Y": "Y", "Color": "Grp"})
    gb.set_active_elements(["Mosaic"])
    gb.canvas.draw()
    qapp.processEvents()
    ax = gb._rendered_axes[0, 0]
    assert len(ax.patches) >= 4
    gb.close()

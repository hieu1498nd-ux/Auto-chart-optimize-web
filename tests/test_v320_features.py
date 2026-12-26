"""Comprehensive tests for Auto-chart-optimize v3.2.0 features."""
from __future__ import annotations

import io
import os
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest

from auto_pptx_report import (
    analyze_dataset_for_report,
    generate_auto_pptx_report,
    render_metric_chart_png,
    render_metric_tabulate_png,
)
from jmp_graph_builder import ExportModeDialog, JMPGraphBuilderWindow
from jmp_models import JMPDataTableModel, stack_dataframe
from jmp_stack_dialog import JMPStackDialog
from version import APP_NAME, APP_VERSION


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_fleet_df(n_units: int = 24) -> pd.DataFrame:
    rng = np.random.default_rng(123)
    rows: dict[str, object] = {
        "SN": [f"SN{i:04d}" for i in range(n_units)],
        "Top Case VEndor": ["FX" if i % 2 == 0 else "EVW" for i in range(n_units)],
        "Bottom Case VEndor": ["FX" if i % 3 != 0 else "EVW" for i in range(n_units)],
        "Housing VEndor": ["EVW" if i % 2 == 0 else "FX" for i in range(n_units)],
    }
    for col in ("20AA", "20AB", "20AC", "20AD"):
        vals = rng.normal(0.10, 0.03, size=n_units)
        if col == "20AB":
            vals[0] = 0.35  # deliberate USL fail
        rows[col] = vals
    for col in ("10AA", "10AB", "10AC"):
        rows[col] = rng.normal(0.56, 0.05, size=n_units)
    return pd.DataFrame(rows)


def _make_fleet_specs() -> dict[str, dict[str, float | None]]:
    specs: dict[str, dict[str, float | None]] = {}
    for col in ("20AA", "20AB", "20AC", "20AD"):
        specs[col] = {"LSL": 0.0, "Target": 0.1, "USL": 0.3}
    for col in ("10AA", "10AB", "10AC"):
        specs[col] = {"LSL": 0.36, "Target": 0.56, "USL": 0.86}
    return specs


def test_version_is_v360():
    assert APP_NAME == "Auto Charting Tool"
    assert APP_VERSION == "3.6.0"


def test_multi_stack_lineage_and_performance(qapp):
    df = _make_fleet_df(200)
    m0 = JMPDataTableModel(df=df, name="Mapped", specs_by_col=_make_fleet_specs(), sn_column="SN")
    t0 = time.perf_counter()
    m1 = stack_dataframe(m0, ["20AA", "20AB", "20AC", "20AD"], output_name="Stack 1")
    m2 = stack_dataframe(
        m1,
        ["10AA", "10AB", "10AC"],
        keep_non_stacked="selected",
        keep_cols=["SN", "Top Case VEndor", "Label", "Data"],
        output_name="Stack 2",
    )
    elapsed = time.perf_counter() - t0

    assert elapsed < 2.0
    assert m1.stack_depth == 1
    assert m2.stack_depth == 2
    assert m2.parent_model is m1
    assert m2.root_model is m0
    assert [m.name for m in m2.lineage_models()] == ["Mapped", "Stack 1", "Stack 2"]
    assert len(m2.df) == 200 * 4 * 3
    # Verify 2nd stack keeps 1st stack Label/Data separated as Label 2 / Data 2
    assert "Label" in m2.df.columns and "Data" in m2.df.columns
    assert "Label 2" in m2.df.columns and "Data 2" in m2.df.columns

    # JMPStackDialog defaults to Keep All on 2nd+ stack and suggests Label 2 / Data 2
    dlg = JMPStackDialog(m1)
    assert dlg.radio_keep_all.isChecked()
    assert not hasattr(dlg, "radio_keep_id_vendor")
    assert dlg.edit_data_col.text() == "Data 2"
    assert dlg.edit_label_col.text() == "Label 2"
    dlg.close()


def test_graph_builder_no_pyqtgraph_sync_fonts_nominal_and_export(qapp, tmp_path: Path):
    m0 = JMPDataTableModel(df=_make_fleet_df(30), name="Mapped", specs_by_col=_make_fleet_specs(), sn_column="SN")
    m1 = stack_dataframe(m0, ["20AA", "20AB", "20AC", "20AD"], output_name="Stacked")

    gb = JMPGraphBuilderWindow(m1)
    assert not hasattr(gb, "btn_engine")
    assert gb._renderer_mode == "matplotlib"

    gb.set_zones({
        "X": "Label",
        "Y": "Data",
        "Group X": "Bottom Case VEndor",
        "Group Y": "Top Case VEndor",
        "Overlay": "SN",
    })
    gb.set_active_elements(["Line"])
    qapp.processEvents()

    # Verify Nominal is placed outside Y-axis on leftmost axes and colliding Y-tick (0.1) is blanked
    ax0 = gb.figure.axes[0]
    outside_texts = [t.get_text() for t in ax0.texts if "Nominal (0.1)" in t.get_text()]
    assert outside_texts, "Expected Nominal (0.1) outside left Y-axis"
    tick_labels = [tl.get_text() for tl in ax0.get_yticklabels()]
    assert "0.1" not in tick_labels

    # Switch chart types rapidly and verify figure updates without blanking
    gb.set_active_elements(["Box Plot", "Smoother"])
    qapp.processEvents()
    assert len(gb.figure.axes) >= 1

    # Verify newly implemented elements (Violin, CDF, Heatmap, Variability, Control Charts) render cleanly
    for elem in ("Violin", "CDF", "Heatmap", "Variability", "Control Chart (Xbar-R)", "Control Chart (I-MR)"):
        gb.set_active_elements([elem])
        qapp.processEvents()
        assert len(gb.figure.axes) >= 1
        ax_e = gb.figure.axes[0]
        assert (len(ax_e.lines) + len(ax_e.collections) + len(ax_e.images) + len(ax_e.patches)) >= 1

    # Export PNG includes Title & Legend cleanly
    out_png = tmp_path / "test_export.png"
    gb._save_to_path(out_png, "png")
    assert out_png.exists() and out_png.stat().st_size > 5_000

    # ExportModeDialog shows Mapped vs Stacked selector
    exp_dlg = ExportModeDialog(gb, available_models=m1.lineage_models())
    assert exp_dlg.combo_tabulate_sheet.count() == 2
    assert exp_dlg.selected_tabulate_model() is m0
    exp_dlg.close()
    gb.close()


def test_auto_pptx_report_analysis_and_export(qapp, tmp_path: Path):
    m0 = JMPDataTableModel(df=_make_fleet_df(24), name="Fleet", specs_by_col=_make_fleet_specs(), sn_column="SN")
    analysis = analyze_dataset_for_report(m0)

    names = [mg.name for mg in analysis.metrics]
    assert "20(BC2TC GAP)" in names
    assert "10(DH2TC GAP)" in names
    assert "Top Case VEndor" in analysis.vendor_columns
    assert "Bottom Case VEndor" in analysis.vendor_columns

    mg20 = next(mg for mg in analysis.metrics if mg.name == "20(BC2TC GAP)")
    assert mg20.fail_count == 1
    assert mg20.pass_count == 23

    png_line = render_metric_chart_png(m0, mg20, chart_kind="line", group_x="Bottom Case VEndor", group_y="Top Case VEndor")
    png_box = render_metric_chart_png(m0, mg20, chart_kind="box_smoother", group_x="Bottom Case VEndor", group_y="Top Case VEndor")
    png_tab = render_metric_tabulate_png(m0, mg20, group_x="Bottom Case VEndor", group_y="Top Case VEndor")
    assert png_line[:4] == b"\x89PNG"
    assert png_box[:4] == b"\x89PNG"
    assert png_tab[:4] == b"\x89PNG"

    out_pptx = tmp_path / "fleet_auto.pptx"
    generate_auto_pptx_report(
        m0,
        out_pptx,
        analysis.metrics,
        group_x="AUTO",
        group_y="AUTO",
        chart_kinds=["line", "box"],
        include_tabulate=True,
    )
    assert out_pptx.exists()

    from pptx import Presentation

    prs = Presentation(str(out_pptx))
    # New v3.5.0 Quick Summary Report layout: 1 slide per metric (2 metrics = 2 slides)
    assert len(prs.slides) == 2


def test_auto_pptx_non_template_metric_inherits_two_vendors(qapp):
    df = _make_fleet_df(16)
    df["99AA"] = np.linspace(1.0, 2.0, 16)
    df["99AB"] = np.linspace(1.5, 2.5, 16)
    m0 = JMPDataTableModel(df=df, name="FleetExtra", specs_by_col=_make_fleet_specs(), sn_column="SN")
    analysis = analyze_dataset_for_report(m0)

    mg99 = next(mg for mg in analysis.metrics if mg.name == "99")
    assert mg99.default_group_x is not None
    assert mg99.default_group_y is not None
    assert mg99.default_group_x != mg99.default_group_y


def test_launcher_workspace_and_clean_readme(qapp):
    from jmp_launcher import JMPLauncherWindow

    win = JMPLauncherWindow()
    assert "Auto Charting Tool" in win.windowTitle()
    assert win.btn_open_jmp_table.text() == "JMP Mode"
    assert win.btn_open_classic_mode.text() == "Quick Graph Mode"
    assert win.btn_auto_pptx.text() == "Quick Summary Report"
    assert win.btn_export_mapped_excel.text() == "Export Mapped Excel (.xlsx)"
    for b in (win.btn_open_jmp_table, win.btn_open_classic_mode, win.btn_auto_pptx, win.btn_export_mapped_excel):
        assert b.icon().isNull()
        assert b.objectName() == "workspaceModeBtn"
    win.close()

    readme = Path(__file__).resolve().parent.parent / "README.md"
    txt = readme.read_text(encoding="utf-8")
    for forbidden in ("Fleet summary template", "BC2TC", "DH2TC", "Top Case VEndor"):
        assert forbidden not in txt


def test_multi_stack_100k_chart_switching_speed(qapp):
    df = _make_fleet_df(5_000)
    m0 = JMPDataTableModel(df=df, name="Wide5k", specs_by_col=_make_fleet_specs(), sn_column="SN")
    m1 = stack_dataframe(m0, ["20AA", "20AB", "20AC", "20AD"], output_name="Stack1")
    t_s2 = time.perf_counter()
    m2 = stack_dataframe(m1, ["10AA", "10AB", "10AC"], output_name="Stack2")
    stack2_elapsed = time.perf_counter() - t_s2
    assert len(m2.df) == 5_000 * 4 * 3  # 60,000 rows
    assert stack2_elapsed < 1.5

    gb = JMPGraphBuilderWindow(m2)
    gb.set_zones({
        "X": "Label",
        "Y": "Data",
        "Group X": "Bottom Case VEndor",
        "Group Y": "Top Case VEndor",
        "Overlay": "SN",
    })
    t_draw = time.perf_counter()
    for elem in ("Line", "Box Plot", "Points", "Violin", "Heatmap"):
        gb.set_active_elements([elem])
        qapp.processEvents()
    draw_elapsed = time.perf_counter() - t_draw
    assert draw_elapsed < 6.0
    gb.close()

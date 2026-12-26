"""Comprehensive regression tests for Auto Charting Tool v3.5.0 upgrades (Items 1-6)."""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest

from auto_pptx_report import (
    AutoPptxExportDialog,
    MetricGroup,
    QuickSummaryReportDialog,
    _compute_pass_fail_series,
    analyze_dataset_for_report,
    generate_summary_report,
    render_metric_chart_png,
    render_metric_tabulate_png,
)
from data_cleaner import clean_error_measurement_values, is_excluded_from_cleaning, parse_custom_sentinels
from i18n import tr
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_launcher import JMPLauncherWindow
from jmp_models import JMPDataTableModel
from keynote_report_exporter import KeynoteSlideSpec, _build_applescript, _fit_rect
from ui_shared import GuidedTourDialog, InsightHeaderDialog, get_language_bus, set_app_language
from version import APP_VERSION


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_version_bumped_to_v360():
    assert APP_VERSION == "3.6.0"


# ── Item 4: Smart Pre-Mapping Error-Point Cleaning ────────────────────────────
def test_cleaner_unmistakable_and_scale_guarded_sentinels_and_exclusions():
    df = pd.DataFrame({
        "SN": ["SN1", "SN2", "SN3", "SN4", "SN5", "SN6", "SN7", "SN8"],
        "Vendor": ["ERROR", "FX", "EVW", "N/A", "FX", "EVW", "FX", "EVW"],
        "Status": ["Pass", "Pass", "ERROR", "Pass", "Pass", "Pass", "Pass", "Pass"],
        "SNCount": [1, 2, 999, 1, 2, 1, 1, 1],
        "SmallGap": [0.10, 0.12, 123456789.0, 999.99, -999.999, 999.0, np.inf, 0.11],
        "MixedCol": ["0.05", "ERROR", "0.06", "#N/A", "9999", "null", "0.07", "0.08"],
        "BigMetric": [1000.0, 2500.0, 4000.0, 5500.0, 7000.0, 8200.0, 9100.0, 9999.0],
        "CustomCol": [0.2, 0.3, -777.0, 0.4, 0.5, 0.6, 0.7, 0.8],
    })
    limits = {"SmallGap": {"LSL": -0.5, "USL": 0.5}, "MixedCol": {"LSL": -1.0, "USL": 1.0}}
    cleaned, n_cleaned, by_col = clean_error_measurement_values(
        df, limits_by_col=limits, extra_sentinels=parse_custom_sentinels("-777, BAD_VAL")
    )

    # Row count preserved (cell-level cleaning only)
    assert len(cleaned) == len(df)
    # Excluded columns untouched
    assert cleaned["Vendor"].iloc[0] == "ERROR"
    assert cleaned["Status"].iloc[2] == "ERROR"
    assert cleaned["SNCount"].iloc[2] == 999
    # BigMetric [1000..9999] MUST NOT be corrupted!
    assert cleaned["BigMetric"].isna().sum() == 0
    assert cleaned["BigMetric"].iloc[-1] == 9999.0
    # Unmistakable & scale-guarded sentinels scrubbed on SmallGap
    assert cleaned["SmallGap"].isna().sum() == 5
    assert np.isclose(cleaned["SmallGap"].iloc[0], 0.10)
    # String error tokens & guarded 9999 scrubbed on MixedCol
    assert cleaned["MixedCol"].isna().sum() == 4
    # Custom sentinel scrubbed
    assert pd.isna(cleaned["CustomCol"].iloc[2])
    assert n_cleaned == 5 + 4 + 1
    assert by_col["SmallGap"] == 5
    assert by_col["MixedCol"] == 4
    assert by_col["CustomCol"] == 1
    assert is_excluded_from_cleaning("Top Case VEndor")
    assert is_excluded_from_cleaning("Test Count")
    assert is_excluded_from_cleaning("TransDateTime")


def test_pass_fail_recomputes_when_status_col_blank_or_nan():
    df = pd.DataFrame({
        "SN": ["S1", "S2", "S3", "S4"],
        "10\n(DH2TC GAP)": ["Pass", np.nan, "", "Fail"],
        "10AA": [0.50, 0.99, 0.10, 0.50],  # S2 > USL (0.86), S3 < LSL (0.36)
    })
    mg = MetricGroup(name="10(DH2TC GAP)", columns=["10AA"], status_col="10\n(DH2TC GAP)")
    specs = {"10AA": {"LSL": 0.36, "Target": 0.56, "USL": 0.86}}
    pf = _compute_pass_fail_series(df, mg, specs)
    assert list(pf) == ["Pass", "Fail", "Fail", "Fail"]


def test_launcher_cleaning_toggle_restores_raw_data(qapp, tmp_path: Path):
    win = JMPLauncherWindow(language="en")
    try:
        raw_df = pd.DataFrame({
            "SN": ["U1", "U2", "U3", "U4"],
            "10AA": [0.50, 123456789.0, 999.99, 0.52],
        })
        assert win.chk_clean_errors.isChecked()
        win._set_measurements(tmp_path / "m.xlsx", raw_df, "DH2TC ", limits={"10AA": {"LSL": 0.3, "USL": 0.8}})
        assert win._cleaned_count == 2
        assert win.data["10AA"].isna().sum() == 2
        assert "2" in win.lbl_cleaned_count.text()

        # Toggle OFF restores original raw values
        win.chk_clean_errors.setChecked(False)
        qapp.processEvents()
        assert win._cleaned_count == 0
        assert win.data["10AA"].isna().sum() == 0
        assert win.data["10AA"].iloc[1] == 123456789.0

        # Toggle back ON + custom sentinel
        win.chk_clean_errors.setChecked(True)
        win.ed_custom_sentinels.setText("0.52")
        win._on_cleaning_settings_changed()
        qapp.processEvents()
        assert win._cleaned_count == 3
        assert win.data["10AA"].isna().sum() == 3
    finally:
        win._suppress_close_prompt = True
        win.close()


# ── Item 1: Multi-File & Multi-Sheet Batch Analysis ───────────────────────────
def test_launcher_batch_analysis_mode_and_batch_mapping(qapp, tmp_path: Path):
    win = JMPLauncherWindow(language="en")
    try:
        df_dh = pd.DataFrame({
            "SN": ["S1", "S2", "S3", "S4"],
            "10AA": [0.50, 0.55, 123456789.0, 0.60],
            "10AB": [0.52, 0.54, 0.56, 0.58],
        })
        df_bc = pd.DataFrame({
            "SN": ["S1", "S2", "S3", "S4"],
            "20AA": [0.10, 0.12, 0.14, 999.99],
            "20AB": [0.11, 0.13, 0.15, 0.16],
        })
        win.load_batch_datasets([
            {"name": "DH2TC", "path": tmp_path / "pe.xlsx", "sheet_name": "DH2TC ", "raw_df": df_dh, "limits_by_col": {"10AA": {"LSL": 0.3, "USL": 0.8}, "10AB": {"LSL": 0.3, "USL": 0.8}}, "header_row": 1},
            {"name": "BC2TC", "path": tmp_path / "pe.xlsx", "sheet_name": "BC2TC", "raw_df": df_bc, "limits_by_col": {"20AA": {"LSL": 0.0, "USL": 0.3}, "20AB": {"LSL": 0.0, "USL": 0.3}}, "header_row": 1},
        ])
        assert win.is_batch_mode()
        assert not win.batch_banner.isHidden()
        assert not win.batch_switch_row.isHidden()
        assert win.cmb_batch_dataset.count() == 2
        assert win._total_cleaned_count() == 2

        # Switch preview dataset
        win.cmb_batch_dataset.setCurrentIndex(1)
        qapp.processEvents()
        assert win.sheet_name == "BC2TC"

        # Batch mapping applies across ALL datasets in one pass
        win.mapping_data = pd.DataFrame({
            "Unit SN": ["S1", "S2", "S3", "S4"],
            "Top Case VEndor": ["FX", "FX", "EVW", "EVW"],
            "Housing VEndor": ["EVW", "FX", "EVW", "FX"],
            "Bottom Case VEndor": ["FX", "EVW", "FX", "EVW"],
        })
        win._refresh_mapping_key_combo()
        win.unit_key.setCurrentText("SN")
        win.mapping_key.setCurrentText("Unit SN")
        win.run_mapping()

        models = win.build_jmp_models()
        assert len(models) == 2
        for _name, mdl in models:
            assert "Top Case VEndor" in mdl.df.columns
            assert "Housing VEndor" in mdl.df.columns

        # Multi-sheet Quick Summary Report dialog receives all sheets with sheet badges
        dlg = QuickSummaryReportDialog(models, lang="en")
        try:
            labels = [dlg.list_metrics.item(i).text() for i in range(dlg.list_metrics.count())]
            assert any("[DH2TC]" in s for s in labels)
            assert any("[BC2TC]" in s for s in labels)
        finally:
            dlg.close()
    finally:
        win._suppress_close_prompt = True
        win.close()


# ── Item 2 & 3: Quick Summary Report (PPTX + Keynote) ─────────────────────────
def test_vendor_mapping_rules_and_qsr_pptx_layout(qapp, tmp_path: Path):
    rng = np.random.default_rng(7)
    n = 24
    df = pd.DataFrame({
        "SN": [f"U{i:03d}" for i in range(n)],
        "Top Case VEndor": ["EVW" if i % 2 == 0 else "FX" for i in range(n)],
        "Housing VEndor": ["EVW" if i < n // 2 else "FX" for i in range(n)],
        "Bottom Case VEndor": ["FX" if i % 3 == 0 else "EVW" for i in range(n)],
        "TrackPad VEndor": ["EVW" if i % 4 < 2 else "FX" for i in range(n)],
        "10\n(DH2TC GAP)": ["Pass"] * n,
        "10AA": rng.normal(0.55, 0.04, n),
        "10AB": rng.normal(0.56, 0.04, n),
        "20AA": rng.normal(0.12, 0.02, n),
        "20AB": rng.normal(0.13, 0.02, n),
        "30AA": rng.normal(0.20, 0.02, n),
        "30AB": rng.normal(0.21, 0.02, n),
        "2.1A": rng.normal(0.05, 0.01, n),
        "2.1B": rng.normal(0.06, 0.01, n),
    })
    df.loc[0, "10AA"] = 0.99  # deliberate fail while status_col is "Pass" -> blank tests
    df.loc[0, "10\n(DH2TC GAP)"] = np.nan
    specs = {
        "10AA": {"LSL": 0.36, "Target": 0.56, "USL": 0.86},
        "10AB": {"LSL": 0.36, "Target": 0.56, "USL": 0.86},
        "20AA": {"LSL": 0.0, "Target": 0.12, "USL": 0.30},
        "20AB": {"LSL": 0.0, "Target": 0.12, "USL": 0.30},
        "30AA": {"LSL": 0.0, "Target": 0.20, "USL": 0.40},
        "30AB": {"LSL": 0.0, "Target": 0.20, "USL": 0.40},
        "2.1A": {"LSL": 0.0, "Target": 0.05, "USL": 0.15},
        "2.1B": {"LSL": 0.0, "Target": 0.05, "USL": 0.15},
    }
    mdl = JMPDataTableModel(df=df, name="DH2TC ", specs_by_col=specs, sn_column="SN")
    an = analyze_dataset_for_report(mdl, source_sheet="DH2TC ")
    by_name = {m.name: m for m in an.metrics}

    assert by_name["10(DH2TC GAP)"].default_group_x == "Top Case VEndor"
    assert by_name["10(DH2TC GAP)"].default_group_y == "Housing VEndor"
    assert by_name["10(DH2TC GAP)"].fail_count == 1
    assert by_name["20(BC2TC GAP)"].default_group_x == "Top Case VEndor"
    assert by_name["20(BC2TC GAP)"].default_group_y == "Bottom Case VEndor"
    assert by_name["30(TP2TC GAP)"].default_group_x == "Top Case VEndor"
    assert by_name["30(TP2TC GAP)"].default_group_y == "TrackPad VEndor"
    assert by_name["2.1(AJ2TC GAP)"].default_group_x == "Top Case VEndor"

    # Check both chart kinds & tabulate PNG bytes
    mg10 = by_name["10(DH2TC GAP)"]
    tab_png = render_metric_tabulate_png(mdl, mg10, group_x=mg10.default_group_x, group_y=mg10.default_group_y, dpi=150)
    line_png = render_metric_chart_png(mdl, mg10, chart_kind="line", group_x=mg10.default_group_x, group_y=mg10.default_group_y, dpi=150)
    box_png = render_metric_chart_png(mdl, mg10, chart_kind="box_smoother", group_x=mg10.default_group_x, group_y=mg10.default_group_y, overlay_vendor_y=True, dpi=150)
    for b in (tab_png, line_png, box_png):
        assert b[:8] == b"\x89PNG\r\n\x1a\n"

    # Export PPTX and assert 1920x1080 exact geometry (13.3333 x 7.5 in)
    out_pptx = tmp_path / "summary.pptx"
    generate_summary_report(
        mdl,
        out_pptx,
        [mg10],
        fmt="pptx",
        project_build="PJx PxT",
        updated_by="Hiro",
        updated_on="2026-12-24",
    )
    from pptx import Presentation

    prs = Presentation(str(out_pptx))
    assert len(prs.slides) == 1
    assert abs(prs.slide_width.inches - (1920.0 / 144.0)) < 0.01
    assert abs(prs.slide_height.inches - 7.5) < 0.01
    sl = prs.slides[0]
    pics = [sh for sh in sl.shapes if sh.shape_type == 13]
    assert len(pics) == 3  # tabulate, multiline, boxplot

    # Keynote AppleScript builder sanity
    assert _fit_rect(1000, 500, 12, 467, 953, 595)[2] == 953
    spec = KeynoteSlideSpec(
        project_build="PJx PxT",
        metric_title="DH2TC gap",
        updated_by="Hiro",
        updated_on="2026-12-24",
        failure_rate_line="• 4.17% (1/24)",
    )
    script = _build_applescript(
        [spec],
        [{"tabulate": ("/tmp/t.png", 1185, 133, 710, 207)}],
        "/tmp/bg.png",
        "/tmp/div.png",
        "/tmp/out.key",
    )
    assert 'document theme:theme "White", width:1920, height:1080' in script
    assert 'slide layout "Blank"' in script
    assert "Helvetica Neue" in script
    assert "PJx PxT | DH2TC gap" in script


# ── Item 5: Full Simplified Chinese Localization + Live Language Bus ──────────
def test_zh_localization_and_live_language_bus(qapp):
    set_app_language("en")
    win = JMPLauncherWindow(language="en")
    df = pd.DataFrame({"SN": ["S1", "S2"], "Val": [1.0, 2.0]})
    mdl = JMPDataTableModel(df=df, name="LangTest", sn_column="SN")
    gb = JMPGraphBuilderWindow(mdl, lang="en")
    qsr = AutoPptxExportDialog(mdl, lang="en")
    try:
        assert win.btn_auto_pptx.text() == "Quick Summary Report"
        assert "Graph Builder" in gb.windowTitle()
        assert qsr.windowTitle() == "Quick Summary Report"

        set_app_language("zh")
        qapp.processEvents()
        assert win.btn_auto_pptx.text() == "快速汇总报告"
        assert win.btn_open_jmp_table.text() == "JMP 模式"
        assert "图形生成器" in gb.windowTitle()
        assert qsr.windowTitle() == "快速汇总报告"

        tour = GuidedTourDialog([("T", "<p>B</p>")], lang="zh")
        assert tour.btn_prev.text() == "← 上一步"
        assert tour.btn_next.text() == "下一步 →"
        assert tour.btn_close.text() == "完成"
        tour.close()

        ihd = InsightHeaderDialog([["A", "B"], ["1", "2"]], 1, lang="zh")
        assert ihd.preview.verticalHeaderItem(0).text() == "行 1"
        assert ihd.preview.horizontalHeaderItem(0).text() == "列 A"
        ihd.close()

        # Verify strict whitelist keys translate cleanly
        assert tr("dt_tabulate", "zh") == "制表"
        assert tr("dt_stack", "zh") == "堆叠"
        assert tr("dt_graph_builder", "zh") == "图形生成器"
        assert tr("build_chart", "zh") == "生成图表"
        assert tr("fit_to_frame", "zh") == "适应窗口"
    finally:
        set_app_language("en")
        qsr.close()
        gb.close()
        win._suppress_close_prompt = True
        win.close()


# ── Item 6: Graph Builder Full Undo & Redo ────────────────────────────────────
def test_graph_builder_full_undo_redo_and_specs_seeded(qapp):
    df = pd.DataFrame({
        "SN": [f"U{i}" for i in range(12)],
        "Label": ["P1", "P2", "P3"] * 4,
        "Data": np.linspace(0.4, 0.7, 12),
        "Vendor": ["FX", "EVW"] * 6,
    })
    specs = {"Data": {"LSL": 0.30, "Target": 0.55, "USL": 0.80}}
    mdl = JMPDataTableModel(df=df, name="UndoTest", specs_by_col=specs, sn_column="SN")
    gb = JMPGraphBuilderWindow(mdl)
    try:
        gb.set_zones({"X": "Label", "Y": "Data", "Overlay": "SN"})
        gb.set_active_elements(["Box Plot", "Line"])
        qapp.processEvents()

        # Custom title / labels / color override / axis setting / element prop
        gb.set_custom_title("My Custom Title")
        assert gb._custom_title == "My Custom Title"
        gb.set_custom_xlabel("Station")
        assert gb._custom_xlabel == "Station"
        gb.set_custom_ylabel("Gap (mm)")
        assert gb._custom_ylabel == "Gap (mm)"

        # User clears ref lines -> _specs_seeded stays True across undo (fix!)
        gb._push_undo_state()
        gb._y_axis_settings.ref_lines = []
        gb._specs_seeded = True
        gb._push_undo_state()
        gb._y_axis_settings.minimum = -1.0
        gb.undo()
        assert gb._specs_seeded is True
        assert gb._y_axis_settings.ref_lines == [], "undo() must NOT re-seed specs when _specs_seeded was True!"

        # Redo restores minimum = -1.0
        gb.redo()
        assert gb._y_axis_settings.minimum == -1.0

        # Element prop widget change pushes undo snapshot
        orig_stat = gb.cb_line_summary_stat.currentText()
        gb.cb_line_summary_stat.setCurrentText("Median")
        assert gb.cb_line_summary_stat.currentText() == "Median"
        gb.undo()
        assert gb.cb_line_summary_stat.currentText() == orig_stat
        gb.redo()
        assert gb.cb_line_summary_stat.currentText() == "Median"

        # Undo Start Over restores everything cleanly
        gb.start_over()
        assert all(v is None for v in gb.get_zones().values())
        assert not gb.btn_undo.isVisibleTo(gb)
        gb.undo()
        assert gb.get_zones()["X"] == "Label"
        assert gb.get_zones()["Y"] == "Data"

        # Undo stack bounded to 50
        for i in range(60):
            gb.set_custom_title(f"Title {i}")
        assert len(gb._undo_stack) <= 50

        # Focus delegation to QLineEdit inside _on_shortcut_undo
        gb.show()
        gb.activateWindow()
        gb.col_search.setFocus()
        gb.col_search.insert("abc")
        qapp.processEvents()
        if gb.col_search.isUndoAvailable():
            prev_title = gb._custom_title
            gb._on_shortcut_undo()
            assert gb._custom_title == prev_title
            assert gb.col_search.text() == ""
    finally:
        gb.close()


def test_review_regressions_fixed(qapp, tmp_path: Path):
    # 1. Language bus exposes both language_changed (spec) and languageChanged
    bus = get_language_bus()
    seen: list[str] = []
    bus.language_changed.connect(seen.append)
    try:
        set_app_language("zh")
        qapp.processEvents()
        assert "zh" in seen
    finally:
        bus.language_changed.disconnect(seen.append)
        set_app_language("en")

    # 2. ChartOptionsDialog.apply_language updates ALL child labels (was spliced/broken)
    from chart_viewer import ChartOptionsDialog
    cod = ChartOptionsDialog(lang="en")
    try:
        cod.apply_language("zh")
        assert cod.windowTitle() == "图表选项"
        assert cod.lbl_ymin.text() == "Y 下限:"
        assert cod.btn_apply.text() == "应用"
        assert cod.btn_close.text() == "关闭"
    finally:
        cod.close()

    # 3. JMPAxisSettingsDialog & JMPXAxisSettingsDialog react live to language bus
    from jmp_axis_dialog import JMPAxisSettingsDialog, JMPXAxisSettingsDialog
    ay = JMPAxisSettingsDialog(axis_title="Y Axis Settings")
    ax = JMPXAxisSettingsDialog(axis_title="X Axis Settings")
    try:
        set_app_language("zh")
        qapp.processEvents()
        assert ay.windowTitle() == "Y 轴设置"
        assert ax.windowTitle() == "X 轴设置"
    finally:
        set_app_language("en")
        ay.close()
        ax.close()

    # 4. Graph Builder Undo after apply_preset -> prop mutation preserves preset step
    df_gb = pd.DataFrame({"SN": ["U1", "U2", "U3", "U4"], "Label": ["P1", "P2", "P1", "P2"], "Data": [0.5, 0.6, 0.55, 0.65]})
    mdl = JMPDataTableModel(df=df_gb, name="PresetUndo", sn_column="SN")
    gb = JMPGraphBuilderWindow(mdl)
    try:
        gb.set_zones({"X": "Label", "Y": "Data"})
        gb.set_active_elements(["Box Plot", "Line"])
        gb.apply_preset("Fit Y by X")
        assert gb.get_active_elements() == ["Points", "Line of Fit"]
        gb.cb_line_summary_stat.setCurrentText("Median")
        gb.undo()
        assert gb.get_active_elements() == ["Points", "Line of Fit"]
        gb.undo()
        assert gb.get_active_elements() == ["Box Plot", "Line"]
    finally:
        gb.close()

    # 5. Launcher cleaning toggle after mapping auto-remaps instead of dropping vendor columns
    win = JMPLauncherWindow(language="en")
    try:
        raw_df = pd.DataFrame({"SN": ["U1", "U2", "U3"], "10AA": [0.5, 123456789.0, 0.6]})
        win._set_measurements(tmp_path / "m.xlsx", raw_df, "DH2TC ", limits={"10AA": {"LSL": 0.3, "USL": 0.8}})
        win.mapping_data = pd.DataFrame({"Unit SN": ["U1", "U2", "U3"], "Top Case VEndor": ["FX", "EVW", "FX"]})
        win._refresh_mapping_key_combo()
        win.unit_key.setCurrentText("SN")
        win.mapping_key.setCurrentText("Unit SN")
        win.run_mapping()
        assert "Top Case VEndor" in win.data.columns
        assert win.data["10AA"].isna().sum() == 1
        win.chk_clean_errors.setChecked(False)
        qapp.processEvents()
        assert "Top Case VEndor" in win.data.columns
        assert win.data["10AA"].isna().sum() == 0
    finally:
        win._suppress_close_prompt = True
        win.close()

    # 6. No leftover "Quick PPTX Report" in jmp_launcher.py
    launcher_src = (Path(__file__).resolve().parent.parent / "jmp_launcher.py").read_text(encoding="utf-8")
    assert "Quick PPTX Report" not in launcher_src
    assert "Process &amp; Export PPTX" not in launcher_src


def test_round2_visual_diff_and_polish_fixes(qapp):
    from auto_pptx_report import _sorted_levels
    from flatness_heatmap import FlatnessHeatmapWindow
    from jmp_axis_dialog import JMPAxisSettingsDialog, JMPValueOrderDialog, JMPXAxisSettingsDialog
    from jmp_graph_builder import place_non_overlapping_spec_labels
    from jmp_local_filter import JMPLocalDataFilterPanel
    from jmp_stack_dialog import JMPStackDialog
    from jmp_tabulate import ChangeFormatDialog, DefaultStatisticsDialog, JMPTabulateWindow
    from matplotlib.figure import Figure
    from PIL import Image
    from spec_ocr import SpecOCRDialog
    from version import APP_DISPLAY_TITLE
    import io

    # 1. Alphabetical case-insensitive facet sorting (FX fed first -> EVW first!)
    s = pd.Series(["FX", "EVW", "(Missing)", "evw_2", "Alpha"])
    assert _sorted_levels(s) == ["Alpha", "EVW", "evw_2", "FX", "(Missing)"]

    # 2. Descriptive metric names preserved for non-template numeric groups (12, 13, 22)
    df_desc = pd.DataFrame({
        "SN": ["U1", "U2", "U3", "U4"],
        "Top Case VEndor": ["FX", "FX", "EVW", "EVW"],
        "Housing VEndor": ["FX", "EVW", "FX", "EVW"],
        "12\n(VW2TC GAP)": ["Pass"] * 4,
        "12AA": [0.1, 0.2, 0.15, 0.18],
        "12AB": [0.12, 0.22, 0.14, 0.19],
        "13 (VW2TC OFFSET)": ["Pass"] * 4,
        "13AA": [0.0, 0.01, -0.01, 0.02],
        "13AB": [0.01, 0.0, 0.02, -0.02],
        "22AA(VW2BC GAP)": [0.3, 0.31, 0.29, 0.32],
        "22AB(VW2BC GAP)": [0.28, 0.30, 0.31, 0.29],
    })
    mdl_desc = JMPDataTableModel(df=df_desc, name="DescTest", sn_column="SN")
    an = analyze_dataset_for_report(mdl_desc)
    names = {m.name for m in an.metrics}
    assert "12(VW2TC GAP)" in names
    assert "13(VW2TC OFFSET)" in names
    assert "22(VW2BC GAP)" in names

    # 3. Exact 710x207 aspect ratio for standard Pass-only tabulate PNG
    mg12 = next(m for m in an.metrics if m.name == "12(VW2TC GAP)")
    tab_png = render_metric_tabulate_png(mdl_desc, mg12, group_x="Top Case VEndor", group_y="Housing VEndor", dpi=200)
    im_tab = Image.open(io.BytesIO(tab_png))
    assert abs((im_tab.width / im_tab.height) - (710.0 / 207.0)) < 0.02

    # 4. Multi-facet spec labels clamp with ha='left'/'right' & compact font (5.2..5.8pt)
    fig = Figure(figsize=(9.53, 5.95), dpi=100)
    ax = fig.add_subplot(111)
    ax.set_xlim(-0.6, 19.4)
    ax.set_ylim(-0.2, 0.2)
    usl = np.array([0.09] * 2 + [0.16] * 16 + [0.10] * 2, dtype=float)
    lsl = np.array([-0.11] * 2 + [-0.18] * 16 + [-0.12] * 2, dtype=float)
    place_non_overlapping_spec_labels(
        ax, [f"S{i}" for i in range(20)], usl, lsl,
        fig_w_in=9.53, fig_h_in=5.95, n_rows_grid=2, n_cols_grid=2, spec_fs=6.8,
        panel_w_frac=0.78, panel_h_frac=0.80,
    )
    has_left = any(t.get_ha() == "left" for t in ax.texts)
    has_right = any(t.get_ha() == "right" for t in ax.texts)
    assert has_left and has_right
    for t in ax.texts:
        assert 5.2 <= float(t.get_fontsize()) <= 5.8

    # 5. sl_jitter drag pushes exactly ONE undo snapshot on sliderReleased
    gb = JMPGraphBuilderWindow(mdl_desc)
    try:
        gb.set_zones({"X": "Top Case VEndor", "Y": "12AA"})
        gb.set_active_elements(["Box Plot", "Points"])
        qapp.processEvents()
        before_len = len(gb._undo_stack)
        orig_val = gb.sl_jitter.value()
        gb._on_jitter_slider_pressed()
        for v in (50, 60, 70, 80, 90):
            gb.sl_jitter.setValue(v)
        # During drag, zero undo snapshots pushed
        assert len(gb._undo_stack) == before_len
        gb._on_jitter_slider_released()
        # After release, exactly ONE undo snapshot pushed
        assert len(gb._undo_stack) == before_len + 1
        gb.undo()
        assert gb.sl_jitter.value() == orig_val
        assert gb.get_active_elements() == ["Box Plot", "Points"]
    finally:
        gb.close()

    # 6. Flatness heatmap preserves version suffix in zh
    set_app_language("zh")
    hm = FlatnessHeatmapWindow(lang="zh")
    try:
        hm._apply_language()
        assert APP_DISPLAY_TITLE in hm.windowTitle()
        assert "平面度热力图" in hm.windowTitle()
    finally:
        hm._suppress_close_prompt = True
        hm.close()

    # 7. Secondary dialogs translate inner child widgets to Simplified Chinese
    set_app_language("zh")
    widgets = []
    try:
        ay = JMPAxisSettingsDialog(); widgets.append(ay)
        ax_dlg = JMPXAxisSettingsDialog(); widgets.append(ax_dlg)
        vo = JMPValueOrderDialog(["A", "B"]); widgets.append(vo)
        tab = JMPTabulateWindow(mdl_desc, lang="zh"); widgets.append(tab)
        ds = DefaultStatisticsDialog(["N"], ["Mean"]); widgets.append(ds)
        cf = ChangeFormatDialog({}); widgets.append(cf)
        ocr = SpecOCRDialog(); widgets.append(ocr)
        lf = JMPLocalDataFilterPanel(mdl_desc); widgets.append(lf)
        stk = JMPStackDialog(mdl_desc, lang="zh"); widgets.append(stk)
        assert ay._g_scale.title() == "刻度"
        assert ay.btn_ref_add.text() == "添加"
        assert ax_dlg.btn_value_order.text() == "值顺序…"
        assert vo.chk_custom.text() == "自定义顺序"
        assert tab.btn_default_stats.text() == "默认统计量"
        assert tab.chk_include_missing.text() == "分组列包含缺失值"
        assert ds.windowTitle() == "默认统计量"
        assert cf.windowTitle() == "更改格式"
        assert ocr._btn_img.text() == "加载规格图片…"
        assert lf._clear_btn.text() == "清除"
        assert lf._inverse_chk.text() == "反选"
        assert stk.radio_select.text() == "仅保留所选"
        assert stk.btn_select_all_numeric.text() == "全选数值列"
    finally:
        for w in widgets:
            w.close()
        set_app_language("en")

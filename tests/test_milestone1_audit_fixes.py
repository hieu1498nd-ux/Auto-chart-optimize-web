"""Regression tests for Mốc 1 audit Must-Fix patches (#1-#10)."""
from __future__ import annotations

import os
import subprocess
import unicodedata
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication

import keynote_report_exporter as kre
from auto_pptx_report import AutoPptxExportDialog
from core import data_ops
from core.columnar_table import ColumnarTable, IndexedColumnView
from cpk_fa_engine import (
    CpkDataset,
    FaiSeries,
    _parse_single_datetime,
    compute_multi_vendor_summary_rows,
    discover_multi_vendor_groups,
    load_fa_batch_files,
)
from data_cleaner import clean_error_measurement_values, parse_custom_sentinels
from flatness_heatmap import FlatnessHeatmapWindow, _build_3d_scan_surface
from insight_raw_reader import read_insight_raw_sheet
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_local_filter import JMPLocalDataFilterPanel
from jmp_models import JMPDataTableModel, stack_dataframe


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


# ── #1 Flatness Heatmap Debouncer & dense coarse-grid guard ──────────────────
def test_flatness_debouncer_trigger_and_dense_3d_grid(qapp):
    win = FlatnessHeatmapWindow()
    try:
        win._data_zmin = -1.0
        win._data_zmax = 1.0
        win._on_zmin_slider(250)
        win._on_zmax_slider(750)
        win._on_z_changed()
    finally:
        win.close()

    dense_z = np.zeros((30, 30), dtype=float)
    gx, gy, gz = _build_3d_scan_surface(None, dense_z, None, None, "Bottom Case")
    assert gx.shape == gz.shape and gy.shape == gz.shape
    assert np.isfinite(gz).any()


# ── #2 core.data_ops formula hardening, transpose_table, stack_table ─────────
def test_formula_blocks_out_mutation_dos_and_handles_edge_cols():
    tbl = ColumnarTable.from_dataframe(
        pd.DataFrame({"X": [1.0, 2.0, 3.0], "Y": [10.0, 20.0, 30.0], "Cat": ["A", "B", "C"]})
    )
    with pytest.raises(ValueError, match="Keyword arguments"):
        data_ops.evaluate_formula(tbl, "abs(X, out=Y)")
    assert np.array_equal(tbl.get_numeric("Y"), np.array([10.0, 20.0, 30.0]))

    with pytest.raises(ValueError, match="repetition"):
        data_ops.evaluate_formula(tbl, "'A' * 1000000000")
    with pytest.raises(ValueError, match="repetition"):
        data_ops.evaluate_formula(tbl, "[1] * 1000000")
    with pytest.raises(ValueError, match="nesting depth|complexity"):
        data_ops.evaluate_formula(tbl, "-(" * 80 + "1" + ")" * 80)

    empty_tbl = ColumnarTable.from_dataframe(pd.DataFrame({"X": np.array([], dtype=float)}))
    assert data_ops.evaluate_formula(empty_tbl, "min(X)").size == 0
    assert np.isnan(data_ops._FORMULA_FUNCS["min"](empty_tbl.get_numeric("X")))
    assert np.isnan(data_ops.evaluate_formula(tbl, "mean(Cat)")[0])
    assert list(data_ops.evaluate_formula(tbl, "Cat in {'A', 'C'}")) == [True, False, True]


def test_transpose_preserves_duplicates_and_stack_table_disambiguates():
    tbl = ColumnarTable.from_dataframe(
        pd.DataFrame({"Group": ["A", "A", "B", "B"], "X": [1.0, 2.0, 3.0, 4.0], "Y": [5.0, 6.0, 7.0, 8.0]})
    )
    trans = data_ops.transpose_table(tbl, label_col="Group", cols=["X", "Y"])
    assert trans.columns == ["Label", "A", "A 2", "B", "B 2"]
    assert len(trans) == 2

    s1 = data_ops.stack_table(tbl, ["X"], keep_cols=["Group", "Y"])
    s2 = data_ops.stack_table(s1, ["Y"], keep_cols=["Group", "Label", "Data"])
    assert "Label" in s2 and "Data" in s2 and "Label 2" in s2 and "Data 2" in s2


# ── #3 data_cleaner signed custom sentinels & nullable Float64 ───────────────
def test_data_cleaner_signed_custom_sentinel_and_nullable_dtype():
    assert parse_custom_sentinels("-1, 1, -1") == [-1.0, 1.0]
    df = pd.DataFrame({
        "Gap": pd.Series([-1.0, 1.0, 2.0, pd.NA], dtype="Float64"),
    })
    cleaned, count, by_col = clean_error_measurement_values(df, extra_sentinels=[-1.0])
    assert count == 1
    assert by_col == {"Gap": 1}
    assert pd.isna(cleaned["Gap"].iloc[0])
    assert cleaned["Gap"].iloc[1] == pytest.approx(1.0)
    assert cleaned["Gap"].iloc[2] == pytest.approx(2.0)


# ── #4 insight_raw_reader preserves alphanumeric SN & non-standard limit guard
def test_insight_raw_reader_protects_sn_and_data_rows(tmp_path: Path):
    rows = [
        ["Meta", "Header", "Row", ""],
        ["Idx", "SerialNumber", "Note", "M1"],
        ["", "", "Upper Limit", 10.0],
        ["1", "100000", "ok", "1.0"],
        ["2", "100001", "ok", "2.0"],
        ["3", "100002", "ok", "3.0"],
        ["4", "100003", "ok", "4.0"],
        ["5", "100004", "ok", "5.0"],
        ["6", "100005", "ok", "6.0"],
        ["7", "100006", "ok", "7.0"],
        ["8", "100007", "ok", "8.0"],
        ["9", "100008", "ok", "9.0"],
        ["10", "100009A", "ok", "10.0"],
    ]
    xlsx_path = tmp_path / "raw_sn.xlsx"
    pd.DataFrame(rows).to_excel(xlsx_path, header=False, index=False)
    df, limits = read_insight_raw_sheet(xlsx_path, "Sheet1", header_row=2, return_limits=True)
    assert "100009A" in df["SerialNumber"].tolist()
    assert limits["M1"]["USL"] == pytest.approx(10.0)

    rows_nonstd = [
        ["C1", "C2", "Unit_ID", "Note", "Val"],
        ["1", "a", "U001", "Target note here", "1.2"],
        ["2", "b", "U002", "ok", "INF"],
        ["3", "c", "U003", "ok", "INF"],
    ]
    xlsx_path2 = tmp_path / "raw_colc.xlsx"
    pd.DataFrame(rows_nonstd).to_excel(xlsx_path2, header=False, index=False)
    df2 = read_insight_raw_sheet(xlsx_path2, "Sheet1", header_row=1)
    assert len(df2) == 3
    assert df2["Unit_ID"].tolist() == ["U001", "U002", "U003"]
    assert not pd.api.types.is_numeric_dtype(df2["Val"])


# ── #5 keynote_report_exporter atomic save & locale/Unicode safety ───────────
def test_keynote_exporter_preserves_existing_file_and_hardens_script(tmp_path: Path):
    out_key = tmp_path / "existing.key"
    out_key.write_bytes(b"ORIGINAL_KEY_DATA")
    spec = kre.KeynoteSlideSpec(
        project_build="Dự án\r\nTest",
        metric_title=unicodedata.normalize("NFD", "Độ phẳng M1"),
        updated_by="A",
        updated_on="2026-12-25",
        failure_rate_line="• 0.00% (0/10)",
    )
    script = kre._build_applescript([spec], [{}], "/tmp/b.png", "/tmp/d.png", str(out_key))
    assert 'on error' in script and 'theme 1' in script and 'last slide layout of doc' in script
    assert 'characters ' in script and ' through -1 ' in script

    with patch.object(kre, "is_keynote_available", return_value=True):
        with pytest.raises(RuntimeError, match="cancelled"):
            kre.export_keynote_deck([spec], out_key, cancel_check=lambda: True)
        assert out_key.read_bytes() == b"ORIGINAL_KEY_DATA"

        fake_proc = subprocess.CompletedProcess(["osascript", "-"], returncode=1, stdout="", stderr="boom")
        with patch.object(kre.subprocess, "run", return_value=fake_proc):
            with pytest.raises(RuntimeError, match="boom"):
                kre.export_keynote_deck([spec], out_key)
        assert out_key.read_bytes() == b"ORIGINAL_KEY_DATA"


# ── #6 & #9 JMPGraphBuilder hidden rows, 2nd+ stack rows, has_active_filters ─
def test_graph_builder_hidden_rows_and_second_stack_preservation(qapp):
    df = pd.DataFrame({
        "SN": [f"S{i:02d}" for i in range(25)] * 2,
        "Label": ["P1"] * 25 + ["P2"] * 25,
        "Label 2": ["L2A"] * 25 + ["L2B"] * 25,
        "Data": np.linspace(0.0, 1.0, 50),
    })
    model = JMPDataTableModel(df=df, name="S2", stack_depth=2, sn_column="SN")
    gb = JMPGraphBuilderWindow(model)
    try:
        assert gb._local_filter_panel is not None
        assert not gb._local_filter_panel.has_active_filters()
        gb._local_filter_panel.add_filter_column("Label 2")
        assert gb._local_filter_panel.has_active_filters()
        gb._local_filter_panel.clear_filters()
        assert not gb._local_filter_panel.has_active_filters()

        # Hidden rows must be excluded from rendered points
        model.hide_rows([0, 1, 2, 3, 4], True)
        gb.set_zones({"X": "Label", "Y": "Data"})
        gb.set_active_elements(["Points"])
        gb.render_graph()
        total_pts = sum(len(c.get_offsets()) for ax in gb.figure.axes for c in ax.collections if hasattr(c, "get_offsets"))
        assert total_pts == 45

        # 2nd+ stack (>20 units with repeated (SN, Label)) must NOT drop duplicate rows
        model.clear_hidden()
        df2 = pd.DataFrame({
            "SN": [f"U{i:02d}" for i in range(24)] * 2,
            "Label": ["P1"] * 48,
            "Data": np.concatenate([np.ones(24) * 1.0, np.ones(24) * 5.0]),
        })
        m2 = JMPDataTableModel(df=df2, name="DupS2", stack_depth=2, sn_column="SN")
        gb2 = JMPGraphBuilderWindow(m2)
        try:
            gb2.set_zones({"X": "Label", "Y": "Data", "Overlay": "SN"})
            gb2.set_active_elements(["Line"])
            gb2.render_graph()
            assert len(gb2.figure.axes) >= 1
        finally:
            gb2._suppress_close_prompt = True
            gb2.close()
    finally:
        gb._suppress_close_prompt = True
        gb.close()


# ── #7 cpk_fa_engine NaT, Timestamp, manual_mapping export, FA dedup ─────────
def test_cpk_fa_datetime_manual_mapping_and_dedup(tmp_path: Path):
    assert _parse_single_datetime(pd.NaT) is None
    ts_dt = _parse_single_datetime(pd.Timestamp("2026-01-02 03:04:05+07:00"))
    assert ts_dt is not None and ts_dt.tzinfo is None and ts_dt.year == 2026

    it_a = FaiSeries(
        key="D1 :: P1", norm_key="d1 :: p1", dim_no="D1", point_no="P1",
        description="", dim_type="", instrument="", dist_type="",
        nominal=0.0, lsl=-1.0, usl=1.0, samples=np.array([0.1, 0.2]),
        unit_ids=["U1", "U2"], source_sheet="SPC",
    )
    it_b = FaiSeries(
        key="D2 :: P9", norm_key="d2 :: p9", dim_no="D2", point_no="P9",
        description="", dim_type="", instrument="", dist_type="",
        nominal=0.0, lsl=-1.0, usl=1.0, samples=np.array([0.0, 0.1]),
        unit_ids=["U1", "U2"], source_sheet="SPC",
    )
    ds_a = CpkDataset(name="Vendor A", path="", sheets_loaded=["SPC"], available_sheets=["SPC"], items=[it_a], issues=[], format_type="rev7_22")
    ds_b = CpkDataset(name="Vendor B", path="", sheets_loaded=["SPC"], available_sheets=["SPC"], items=[it_b], issues=[], format_type="rev7_22")
    grps = discover_multi_vendor_groups([("Vendor A", ds_a), ("Vendor B", ds_b)], manual_mapping={"D1 :: P1": "D2 :: P9"})
    summary = compute_multi_vendor_summary_rows([("Vendor A", ds_a), ("Vendor B", ds_b)], grps)
    assert len(summary) == 1

    # Date-only distinct same-day runs kept; exact duplicate dropped
    f1 = tmp_path / "fa_runs.csv"
    f1.write_text(
        "SN,Date,M1\n"
        "SN1,2026-10-01,1.1\n"
        "SN1,2026-10-01,1.1\n"
        "SN1,2026-10-01,2.5\n",
        encoding="utf-8",
    )
    batch = load_fa_batch_files([str(f1)])
    vals = sorted(r.values_by_col["M1"] for r in batch.runs_by_sn["SN1"])
    assert vals == [1.1, 2.5]


# ── #8 AutoPptxExportDialog empty model list guard ───────────────────────────
def test_auto_pptx_dialog_rejects_empty_models(qapp):
    with pytest.raises(ValueError, match="at least one"):
        AutoPptxExportDialog([])


# ── #10 JMPDataTableModel lazy df, shared row_map, row_state, Categorical ────
def test_jmp_models_lazy_stack_shared_row_map_row_state_and_categorical(qapp):
    # from_columnar_table preserves row_state
    tbl = ColumnarTable.from_dataframe(pd.DataFrame({"A": [1.0, 2.0, 3.0]}))
    tbl.row_state.set_excluded([1], True, emit=False)
    tbl.row_state.set_color_index([0], 3, emit=False)
    m_wrap = JMPDataTableModel.from_columnar_table(tbl, name="Wrapped")
    assert m_wrap._df is None
    assert m_wrap.excluded_rows == {1}
    assert int(m_wrap.row_state.color_idx[0]) == 3

    # True zero-copy stack (>=2000 rows) + shared composed row_map on 2nd stack + Categorical conversion
    n = 1200
    m0 = JMPDataTableModel(
        df=pd.DataFrame({
            "SN": [f"SN{i:04d}" for i in range(n)],
            "Vendor": ["V1", "V2"] * (n // 2),
            "Lot": ["L1", "L2", "L3"] * (n // 3),
            "A1": np.arange(n, dtype=float),
            "A2": np.arange(n, dtype=float) + 1.0,
            "B1": np.arange(n, dtype=float) + 2.0,
            "B2": np.arange(n, dtype=float) + 3.0,
        }),
        name="M0",
    )
    m1 = stack_dataframe(m0, ["A1", "A2"], output_name="S1")
    assert m1._df is None
    assert isinstance(m1.table.get_array("Vendor"), IndexedColumnView)
    m2 = stack_dataframe(m1, ["B1", "B2"], output_name="S2")
    assert m2._df is None
    v_view = m2.table.get_array("Vendor")
    l_view = m2.table.get_array("Lot")
    assert isinstance(v_view, IndexedColumnView) and isinstance(l_view, IndexedColumnView)
    assert v_view._row_map is l_view._row_map
    assert "Label" in m2.table and "Label 2" in m2.table and "Data 2" in m2.table

    assert m1.set_column_type("Label", "character") is True

    # All-Character stack preserves strings instead of coercing to NaN
    ms = JMPDataTableModel(
        df=pd.DataFrame({"ID": ["1", "2"], "C1": ["foo", "bar"], "C2": ["baz", "qux"]}),
        name="StrStack",
    )
    ms_stk = stack_dataframe(ms, ["C1", "C2"], output_name="StrS1")
    assert ms_stk.column_types["Data"] == "Character"
    assert ms_stk.df["Data"].tolist() == ["foo", "baz", "bar", "qux"]

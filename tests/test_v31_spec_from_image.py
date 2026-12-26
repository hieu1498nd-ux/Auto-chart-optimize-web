"""Tests for v3.1.0: Spec from Image recognition, CAD normalization, no-OCR UI, and JMP Graph Builder integration."""
from __future__ import annotations

import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication

from auto_charting_app import AutoChartingWindow
from jmp_data_table import SpecLimitsDialog
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_models import JMPDataTableModel
from spec_ocr import (
    SpecOCRDialog,
    expand_cos_codes,
    expand_spec_rows_to_dict,
    normalize_cos_code,
    parse_spec_table_text,
    reconstruct_table_lines_from_boxes,
)


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_v31_default_nom_plus_minus_layout_exact_image1():
    # Col 2 = COS #, Col 3 = Nominal, Col 4 = +TOL, Col 5 = -TOL
    raw = """
    0.10\t0.05\tDISPLAY HOUSING TO TOPCASE OFFSET (REAR)
    0.10\t0.40\t11AA-11AC, 11DE-11DG
    0.10\t0.62\t-0.01
    0.10\t0.75\t0.10
    0.10\t0.88\t0.10
    0.22\t0.05\tDISPLAY HOUSING TO TOPCASE OFFSET (FRONT)
    0.22\t0.40\t11BA-11BM; 11BU
    0.25\t0.40\t-11CG
    0.23\t0.62\t-0.01
    0.23\t0.75\t0.14
    0.23\t0.88\t0.17
    """
    text = reconstruct_table_lines_from_boxes([ln.strip() for ln in raw.strip().splitlines()])
    rows = parse_spec_table_text(text)  # default is nom_plus_minus
    assert len(rows) == 4
    # Row 1: Nom = -0.01, +TOL = 0.10 -> USL = 0.09, -TOL = 0.10 -> LSL = -0.11
    assert rows[0]["Start Point"] == "11AA" and rows[0]["End Point"] == "11AC"
    assert rows[0]["Target"] == "-0.01"
    assert rows[0]["USL"] == "0.09"
    assert rows[0]["LSL"] == "-0.11"
    # Row 4: wrapped 11BU -11CG -> Nom = -0.01, +TOL = 0.14 -> USL = 0.13, -TOL = 0.17 -> LSL = -0.18
    assert rows[3]["Start Point"] == "11BU" and rows[3]["End Point"] == "11CG"
    assert rows[3]["USL"] == "0.13"
    assert rows[3]["LSL"] == "-0.18"


def test_v31_cad_font_normalization_fixes_misreads():
    known = ["11AA", "11AB", "11AC", "11AD", "11AE", "11AY", "11AZ", "11CH", "11CI", "11DC"]
    assert normalize_cos_code("1IAA", known) == "11AA"
    assert normalize_cos_code("1IAE", known) == "11AE"
    assert normalize_cos_code("1ICH", known) == "11CH"
    assert normalize_cos_code("1IAD", known) == "11AD"
    assert normalize_cos_code("I1AZ", known) == "11AZ"
    assert expand_cos_codes("11BU | -11CG") == [("11BU", "11CG")]


def test_v31_expand_spec_rows_to_dict():
    labels = ["11AA", "11AB", "11AC", "11AD"]
    rows = [{"Start Point": "11AA", "End Point": "11AC", "USL": "0.09", "Target": "-0.01", "LSL": "-0.11"}]
    expanded = expand_spec_rows_to_dict(rows, labels)
    assert set(expanded.keys()) == {"11AA", "11AB", "11AC"}
    assert expanded["11AB"]["USL"] == 0.09
    assert expanded["11AB"]["LSL"] == -0.11


def test_v31_no_ocr_jargon_and_graph_builder_spec_from_image(qapp):
    dlg = SpecOCRDialog()
    assert "ocr" not in dlg.windowTitle().lower()
    dlg.close()

    classic = AutoChartingWindow()
    assert "ocr" not in classic.btn_ocr_spec.text().lower()
    assert classic.btn_ocr_spec.text() == "Spec from Image"
    classic.close()

    df = pd.DataFrame({"Label": ["11AA", "11AB", "11AC"], "Data": [0.01, 0.02, 0.03]})
    model = JMPDataTableModel(df=df)
    spec_dlg = SpecLimitsDialog(model)
    assert hasattr(spec_dlg, "btn_spec_from_image")
    assert "ocr" not in spec_dlg.btn_spec_from_image.text().lower()
    spec_dlg.close()

    gb = JMPGraphBuilderWindow(model)
    assert hasattr(gb, "btn_spec_from_image")
    assert gb.btn_spec_from_image.text() == "Spec from Image"
    gb.close()

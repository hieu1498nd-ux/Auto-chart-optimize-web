"""Unit tests for Phase 1 core: RowStateArray, ColumnarTable, JMPDataTableModel."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from PySide6.QtWidgets import QApplication

from core.columnar_table import ColumnarTable, ModelingType
from core.row_state import (
    FLAG_EXCLUDED,
    FLAG_HIDDEN,
    FLAG_LABELED,
    FLAG_SELECTED,
    RowStateArray,
)
from jmp_models import JMPDataTableModel


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_row_state_bitmask_operations_and_modes():
    rs = RowStateArray(10)
    assert len(rs) == 10
    assert rs.counts()["active"] == 10

    rs.set_selected([1, 3, 5], mode="replace")
    assert list(rs.selected_indices()) == [1, 3, 5]

    rs.set_selected([3, 7], mode="add")
    assert list(rs.selected_indices()) == [1, 3, 5, 7]

    rs.set_selected([1, 5], mode="subtract")
    assert list(rs.selected_indices()) == [3, 7]

    rs.set_selected([3, 9], mode="toggle")
    assert list(rs.selected_indices()) == [7, 9]

    rs.invert_selection()
    assert 7 not in rs.selected_indices() and 0 in rs.selected_indices()

    rs.set_excluded([0, 2], True)
    rs.set_hidden([2, 4], True)
    rs.set_labeled([5], True)
    assert rs.counts()["excluded"] == 2
    assert rs.counts()["hidden"] == 2
    assert rs.counts()["labeled"] == 1
    assert not rs.visible_mask()[2]
    assert not rs.visible_mask()[4]
    assert rs.active_mask()[4]

    rs.set_color_index([1, 2], 4)
    rs.set_marker_index([1], 2)
    assert rs.color_idx[1] == 4 and rs.marker_idx[1] == 2

    sub = rs.subset(np.array([1, 2, 5]))
    assert len(sub) == 3
    assert bool(sub.flags[1] & FLAG_EXCLUDED)
    assert bool(sub.flags[2] & FLAG_LABELED)


def test_columnar_table_modeling_types_value_labels_and_zero_copy():
    df = pd.DataFrame({
        "Temp": [25.0, 30.0, 35.0],
        "Grade": [1, 2, 1],
        "Lot": ["A", "B", "A"],
    })
    tbl = ColumnarTable.from_dataframe(df)
    assert tbl.meta["Temp"].modeling_type == ModelingType.CONTINUOUS
    assert tbl.meta["Lot"].modeling_type == ModelingType.NOMINAL

    assert tbl.set_modeling_type("Grade", "Ordinal")
    assert tbl.meta["Grade"].modeling_type == ModelingType.ORDINAL
    tbl.set_value_labels("Grade", {1: "Low", 2: "High"})
    assert tbl.format_value("Grade", 1) == "Low"
    codes, labels = tbl.get_codes("Grade")
    assert labels == ["Low", "High"]
    assert list(codes) == [0, 1, 0]

    # Zero-copy / contiguous check
    arr = tbl.get_numeric("Temp")
    assert arr.flags["C_CONTIGUOUS"]
    assert np.allclose(arr, [25.0, 30.0, 35.0])


def test_jmp_data_table_model_backward_compat_and_row_state_facade():
    df = pd.DataFrame({"SN": ["S1", "S2", "S3", "S4"], "Val": [1.0, 2.0, 3.0, 4.0]})
    m = JMPDataTableModel(df=df, sn_column="SN", specs_by_col={"Val": {"LSL": 1.5, "USL": 3.5}})
    m.set_selected_rows({0, 2})
    assert m.selected_rows == {0, 2}
    assert list(m.row_state.selected_indices()) == [0, 2]

    m.exclude_rows({1})
    assert m.excluded_rows == {1}
    act = m.active_dataframe()
    assert len(act) == 3

    m.select_by_sn({"S2", "S4"})
    assert m.selected_rows == {1, 3}

    fail_mask = m.compute_fail_mask(["Val"])
    assert list(fail_mask) == [True, False, False, True]

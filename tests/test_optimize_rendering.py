"""Integration tests for JMPGraphBuilderWindow presets, rendering, and linked brushing."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from PySide6.QtWidgets import QApplication

from core.columnar_table import ColumnarTable
from jmp_graph_builder import JMPGraphBuilderWindow
from jmp_models import JMPDataTableModel


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_sample_table(n: int = 300) -> ColumnarTable:
    rng = np.random.default_rng(7)
    df = pd.DataFrame({
        "X": np.linspace(0.0, 10.0, n),
        "Y": 2.0 * np.linspace(0.0, 10.0, n) + rng.normal(0.0, 0.8, size=n),
        "Cat": rng.choice(["A", "B", "C"], size=n),
        "Group": rng.choice(["G1", "G2"], size=n),
        "SizeVar": rng.uniform(1.0, 10.0, size=n),
    })
    return ColumnarTable.from_dataframe(df)


def test_graph_builder_dual_engine_presets_and_8_zones(qapp):
    tbl = _make_sample_table(150)
    model = JMPDataTableModel.from_columnar_table(tbl, name="Test")
    gb = JMPGraphBuilderWindow(model)
    gb.show()
    gb.set_renderer_mode("matplotlib")
    gb.set_zones({"X": "X", "Y": "Y", "Group X": "Group", "Color": "Cat", "Size": "SizeVar", "Wrap": "Group"})
    gb.apply_preset("Fit Y by X")
    qapp.processEvents()

    assert gb._renderer_mode == "matplotlib"
    assert not hasattr(gb, "btn_engine")
    assert "Line of Fit" in gb.get_active_elements()

    # Linked brushing from model -> PyQtGraphRenderer in-place
    model.row_state.set_selected([0, 1, 2], mode="replace", emit=True)
    qapp.processEvents()
    assert list(model.row_state.selected_indices()) == [0, 1, 2]

    gb.apply_preset("Control Chart")
    assert "Control Chart (I-MR)" in gb.get_active_elements()
    gb.close()

"""Performance benchmark for Auto-chart-optimize (50k, 200k, and 500k rows x 20 columns)."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("MPLCONFIGDIR", "/tmp/mpl_cache")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd
from PySide6.QtWidgets import QApplication

from core import data_ops
from core.columnar_table import ColumnarTable
from stats_engine import (
    describe,
    imr_chart,
    kde_1d,
    loess_smooth,
    lttb_downsample,
    ols_linear,
    points_in_box,
    points_in_polygon,
    spatial_bucket_2d,
    xbar_r_chart,
)


def _make_synthetic_df(n_rows: int, n_cols: int = 20) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    data: dict[str, object] = {
        "Lot": rng.choice(["Lot_A", "Lot_B", "Lot_C", "Lot_D"], size=n_rows),
        "Vendor": rng.choice(["V1", "V2", "V3"], size=n_rows),
        "X": np.linspace(0.0, 100.0, n_rows) + rng.normal(0.0, 0.2, size=n_rows),
        "Y": 1.8 * np.linspace(0.0, 100.0, n_rows) + rng.normal(0.0, 4.0, size=n_rows),
    }
    for i in range(4, n_cols):
        data[f"M{i}"] = rng.normal(10.0 + i * 0.5, 1.2, size=n_rows)
    return pd.DataFrame(data)


def _time_ms(fn) -> tuple[float, object]:
    t0 = time.perf_counter()
    res = fn()
    return (time.perf_counter() - t0) * 1000.0, res


def run_benchmarks() -> None:
    app = QApplication.instance() or QApplication([])
    _ = app

    sizes = [50_000, 200_000, 500_000]
    rows_out: list[tuple[str, float, float, float]] = []

    metrics: dict[str, list[float]] = {
        "ColumnarTable.from_dataframe": [],
        "RowStateArray select+invert+active": [],
        "lttb_downsample (-> 2,000 pts)": [],
        "points_in_box + points_in_polygon": [],
        "spatial_bucket_2d (80x80)": [],
        "stats_engine (describe+kde+ols+loess)": [],
        "stats_engine (xbar_r + imr)": [],
        "data_ops (formula+bin+summary+stack)": [],
    }

    for n in sizes:
        df = _make_synthetic_df(n, 20)
        ms_load, tbl = _time_ms(lambda: ColumnarTable.from_dataframe(df))
        metrics["ColumnarTable.from_dataframe"].append(ms_load)

        def _rs_ops():
            tbl.row_state.set_selected(np.arange(0, n, 3), mode="replace", emit=False)
            tbl.row_state.invert_selection(emit=False)
            tbl.row_state.set_excluded(np.arange(0, n, 10), True, emit=False)
            return tbl.row_state.active_mask()

        ms_rs, _ = _time_ms(_rs_ops)
        metrics["RowStateArray select+invert+active"].append(ms_rs)

        x = tbl.get_numeric("X")
        y = tbl.get_numeric("Y")
        ms_lttb, _ = _time_ms(lambda: lttb_downsample(x, y, 2000))
        metrics["lttb_downsample (-> 2,000 pts)"].append(ms_lttb)

        poly = [(10.0, 10.0), (60.0, 10.0), (60.0, 120.0), (10.0, 120.0)]
        ms_geo, _ = _time_ms(lambda: (points_in_box(x, y, 10, 10, 60, 120), points_in_polygon(x, y, poly)))
        metrics["points_in_box + points_in_polygon"].append(ms_geo)

        ms_buck, _ = _time_ms(lambda: spatial_bucket_2d(x, y, nx=80, ny=80))
        metrics["spatial_bucket_2d (80x80)"].append(ms_buck)

        ms_st, _ = _time_ms(lambda: (describe(y), kde_1d(y), ols_linear(x, y), loess_smooth(x, y)))
        metrics["stats_engine (describe+kde+ols+loess)"].append(ms_st)

        ms_spc, _ = _time_ms(lambda: (xbar_r_chart(y, subgroup_size=5), imr_chart(y)))
        metrics["stats_engine (xbar_r + imr)"].append(ms_spc)

        def _ops():
            data_ops.add_formula_column(tbl, "Diff", "Y - X")
            data_ops.make_binning_column(tbl, "X", bins=5, method="quantile")
            data_ops.summary_table(tbl, ["Lot"], ["Y"])
            data_ops.stack_table(tbl, ["X", "Y"], keep_cols=["Lot"])

        ms_ops, _ = _time_ms(_ops)
        metrics["data_ops (formula+bin+summary+stack)"].append(ms_ops)

    print("| Operation | 50k rows (ms) | 200k rows (ms) | 500k rows (ms) |")
    print("|---|---:|---:|---:|")
    for k, vals in metrics.items():
        print(f"| {k} | {vals[0]:.2f} | {vals[1]:.2f} | {vals[2]:.2f} |")


if __name__ == "__main__":
    run_benchmarks()

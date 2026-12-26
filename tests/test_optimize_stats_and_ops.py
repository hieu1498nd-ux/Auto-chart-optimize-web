"""Unit tests for Phase 2: stats_engine algorithms (with edge cases) and core/data_ops."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core import data_ops
from core.columnar_table import ColumnarTable, ModelingType
from stats_engine import (
    cubic_spline_smooth,
    describe,
    empirical_cdf,
    exponential_smoothing,
    group_summary,
    hexbin_aggregate,
    histogram_bins,
    hit_test_nearest,
    imr_chart,
    kde_1d,
    kde_2d,
    kernel_smooth,
    loess_smooth,
    lttb_downsample,
    moving_average,
    normal_pdf,
    ols_linear,
    points_in_box,
    points_in_polygon,
    quantiles,
    spatial_bucket_2d,
    variability_stats,
    xbar_r_chart,
)


def test_descriptive_and_edge_cases():
    # Empty & all-NaN/Inf
    empty_st = describe(np.array([], dtype=float))
    assert empty_st.n == 0 and np.isnan(empty_st.mean)

    nan_st = describe(np.array([np.nan, np.inf, -np.inf]))
    assert nan_st.n == 0 and nan_st.n_missing == 3

    # Single element
    one_st = describe([42.0])
    assert one_st.n == 1 and one_st.mean == 42.0 and np.isnan(one_st.std)

    # Constant array (zero variance)
    const_st = describe([5.0, 5.0, 5.0, 5.0])
    assert const_st.std == 0.0 and np.isnan(const_st.skewness)

    # Quantiles with methods
    q = quantiles([10, 20, 30, 40, 50], [0.25, 0.5, 0.75], method="linear")
    assert np.allclose(q, [20.0, 30.0, 40.0])
    assert np.all(np.isnan(quantiles([], [0.5])))

    # Group summary
    gs = group_summary(np.array([1.0, 2.0, 10.0, 20.0, np.nan]), np.array([0, 0, 1, 1, 1]), 3)
    assert list(gs["count"]) == [2, 2, 0]
    assert np.isclose(gs["mean"][0], 1.5)
    assert np.isclose(gs["mean"][1], 15.0)
    assert np.isnan(gs["mean"][2])


def test_regression_and_smoothing():
    x = np.linspace(0, 10, 100)
    y = 2.5 * x - 1.0
    res = ols_linear(x, y)
    assert np.isclose(res.slope, 2.5)
    assert np.isclose(res.intercept, -1.0)
    assert np.isclose(res.r_squared, 1.0)

    # Edge: < 2 points or constant x
    res_empty = ols_linear([], [])
    assert res_empty.n == 0 and np.isnan(res_empty.slope)
    res_constx = ols_linear([3.0, 3.0, 3.0], [1.0, 2.0, 3.0])
    assert np.isnan(res_constx.slope)

    ma = moving_average([1.0, 2.0, np.nan, 4.0, 5.0], window=3)
    assert len(ma) == 5 and np.all(np.isfinite(ma))

    ewma = exponential_smoothing([1.0, 2.0, 3.0], alpha=0.5)
    assert np.allclose(ewma, [1.0, 1.5, 2.25])

    kx, ky = kernel_smooth(x, np.sin(x), n_eval=50)
    assert len(kx) == 50 and len(ky) == 50

    lx, ly = loess_smooth(x, np.sin(x), frac=0.3, n_eval=50)
    assert len(lx) == 50 and len(ly) == 50

    sx, sy = cubic_spline_smooth(x, np.sin(x), n_knots=8, n_eval=50)
    assert len(sx) == 50 and len(sy) == 50


def test_density_and_quality():
    rng = np.random.default_rng(0)
    data = rng.normal(10.0, 2.0, size=5000)

    for rule in ("fd", "scott", "sturges", 20):
        cnt, edges = histogram_bins(data, rule=rule)
        assert len(cnt) == len(edges) - 1
        assert int(np.sum(cnt)) == 5000

    gx, gd = kde_1d(data, n_eval=128)
    assert len(gx) == 128 and np.all(gd >= 0)

    gx2, gy2, z2 = kde_2d(data, data * 0.5 + rng.normal(0, 0.5, size=5000), grid_size=32)
    assert z2.shape == (32, 32)

    pdf = normal_pdf(np.array([10.0]), 10.0, 2.0)
    assert pdf[0] > 0

    cx, cy = empirical_cdf([3.0, 1.0, 2.0])
    assert np.allclose(cx, [1.0, 2.0, 3.0])
    assert np.allclose(cy, [1 / 3, 2 / 3, 1.0])

    # Quality charts
    xr = xbar_r_chart(data[:100], subgroup_size=5)
    assert len(xr.xbar) == 20
    assert xr.xbar_ucl > xr.xbar_cl > xr.xbar_lcl

    xr_named = xbar_r_chart([1, 2, 3, 4, 5, 6], subgroups=["A", "A", "B", "B", "C", "C"])
    assert xr_named.subgroup_labels == ["A", "B", "C"]

    imr = imr_chart([10.0, 10.2, 9.8, 10.1, 25.0])
    assert len(imr.individuals) == 5
    assert imr.i_ooc[-1]

    var = variability_stats([1.0, 2.0, 5.0, 6.0], [["L1", "L1", "L2", "L2"], ["M1", "M1", "M2", "M2"]])
    assert len(var.cell_means) == 2 and np.isclose(var.grand_mean, 3.5)


def test_geometry_algorithms():
    x = np.linspace(0, 100, 10_000)
    y = np.sin(x)
    idx = lttb_downsample(x, y, threshold=200)
    assert len(idx) == 200 and idx[0] == 0 and idx[-1] == 9999

    H, xe, ye = spatial_bucket_2d(x, y, nx=20, ny=10)
    assert H.shape == (10, 20) and int(np.sum(H)) == 10_000

    hx, hy, hc = hexbin_aggregate(x, y, gridsize=15)
    assert len(hx) == len(hc) and int(np.sum(hc)) == 10_000

    box_mask = points_in_box(np.array([0, 5, 10]), np.array([0, 5, 10]), 2, 2, 8, 8)
    assert list(box_mask) == [False, True, False]

    poly_mask = points_in_polygon(
        np.array([0.5, 2.0]),
        np.array([0.5, 2.0]),
        [(0, 0), (1, 0), (1, 1), (0, 1)],
    )
    assert list(poly_mask) == [True, False]

    hit = hit_test_nearest(np.array([0.0, 10.0]), np.array([0.0, 10.0]), 9.9, 10.1, radius_px=1.0)
    assert hit == 1


def test_data_ops_full_suite():
    df = pd.DataFrame({
        "Group": ["A", "A", "B", "B", "B"],
        "X": [10.0, 20.0, 30.0, 40.0, 50.0],
        "Y": [1.0, 2.0, 3.0, 4.0, 0.0],
    })
    tbl = ColumnarTable.from_dataframe(df)

    # Formula (with divide-by-zero protection)
    res = data_ops.add_formula_column(tbl, "Ratio", 'col("X") / col("Y")')
    assert np.isclose(res[0], 10.0) and np.isnan(res[4])

    # Binning
    data_ops.make_binning_column(tbl, "X", new_col="X_Bin", bins=3, method="quantile")
    assert tbl.meta["X_Bin"].modeling_type == ModelingType.ORDINAL

    # Standardize
    z = data_ops.standardize_column(tbl, "X", method="zscore")
    assert np.isclose(np.mean(z), 0.0, atol=1e-9)
    rk = data_ops.standardize_column(tbl, "X", method="rank")
    assert list(rk) == [1.0, 2.0, 3.0, 4.0, 5.0]

    # Select Where & Subset
    mask = data_ops.select_where(tbl, "X >= 30")
    assert list(mask) == [False, False, True, True, True]
    sub = data_ops.subset_table(tbl, selected_only=True)
    assert len(sub) == 3

    # Stack & Split
    stacked = data_ops.stack_table(tbl, ["X", "Y"], keep_cols=["Group"])
    assert len(stacked) == 10
    split_back = data_ops.split_table(stacked, "Label", "Data")
    assert "X" in split_back and "Y" in split_back

    # Transpose
    trans = data_ops.transpose_table(tbl, label_col="Group", cols=["X", "Y"])
    assert len(trans) == 2

    # Summary
    summ = data_ops.summary_table(tbl, ["Group"], ["X"])
    assert len(summ) == 2 and "MEAN(X)" in summ

    # Join & Concatenate
    t_left = ColumnarTable.from_dataframe(pd.DataFrame({"ID": [1, 2], "V1": [10, 20]}))
    t_right = ColumnarTable.from_dataframe(pd.DataFrame({"ID": [2, 3], "V2": [200, 300]}))
    joined = data_ops.join_tables(t_left, t_right, on="ID", how="inner")
    assert len(joined) == 1 and joined.get_numeric("V2")[0] == 200.0

    cat = data_ops.concatenate_tables([t_left, t_left])
    assert len(cat) == 4

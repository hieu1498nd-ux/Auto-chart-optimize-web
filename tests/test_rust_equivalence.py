"""Equivalence tests verifying Rust PyO3 (`_aco_rust`) matches pure Python within 1e-9."""
from __future__ import annotations

import os
from contextlib import contextmanager

import numpy as np
import pandas as pd
import pytest

import data_cleaner
import deduplication_fix
import stats_engine
from stats_engine import _rust_bridge
from stats_engine.geometry import oos_envelope_decimate


@contextmanager
def _rust_mode(enabled: bool):
    prev = os.environ.get("ACO_DISABLE_RUST")
    if enabled:
        os.environ.pop("ACO_DISABLE_RUST", None)
    else:
        os.environ["ACO_DISABLE_RUST"] = "1"
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop("ACO_DISABLE_RUST", None)
        else:
            os.environ["ACO_DISABLE_RUST"] = prev


def _assert_close(a, b, tol: float = 1e-9):
    np.testing.assert_allclose(a, b, rtol=tol, atol=tol, equal_nan=True)


def test_rust_backend_loaded_and_fallback_switch():
    with _rust_mode(True):
        rb = _rust_bridge.get_rust_backend()
        assert rb is not None, "_aco_rust extension must be compiled and importable"
    with _rust_mode(False):
        assert _rust_bridge.get_rust_backend() is None


def test_describe_and_group_summary_equivalence():
    rng = np.random.default_rng(7)
    cases = [
        np.array([], dtype=np.float64),
        np.array([42.0]),
        np.array([1.0, 2.0]),
        np.array([np.nan, np.inf, -np.inf]),
        np.array([1e9 + 1.0, 1e9 + 2.0, 1e9 + 3.0]),
        np.concatenate([rng.normal(-5.0, 3.2, 500), [np.nan, np.inf, -np.inf]]),
    ]
    for arr in cases:
        with _rust_mode(True):
            r = stats_engine.describe(arr)
        with _rust_mode(False):
            p = stats_engine.describe(arr)
        assert r.n == p.n
        assert r.n_missing == p.n_missing
        for field in ("mean", "std", "std_pop", "var", "var_pop", "median", "q1", "q3", "iqr", "min", "max", "skewness", "kurtosis"):
            _assert_close(getattr(r, field), getattr(p, field))

    vals = rng.normal(10.0, 2.5, 800)
    vals[::19] = np.nan
    codes = rng.integers(-1, 5, size=800)
    with _rust_mode(True):
        gr = stats_engine.group_summary(vals, codes, 5)
    with _rust_mode(False):
        gp = stats_engine.group_summary(vals, codes, 5)
    np.testing.assert_array_equal(gr["count"], gp["count"])
    for k in ("mean", "std", "se", "min", "max", "median", "q1", "q3"):
        _assert_close(gr[k], gp[k])


def test_regression_and_smoothing_equivalence():
    rng = np.random.default_rng(11)
    x = np.linspace(-10.0, 20.0, 600) + rng.normal(0.0, 0.05, 600)
    y = 2.3 * x - 4.1 + np.sin(x * 0.4) * 2.0 + rng.normal(0.0, 0.5, 600)
    y[::25] = np.nan

    for pair in [(np.array([]), np.array([])), (np.array([1.0]), np.array([2.0])), (np.array([5.0, 5.0, 5.0]), np.array([1.0, 2.0, 3.0])), (x, y)]:
        with _rust_mode(True):
            ro = stats_engine.ols_linear(pair[0], pair[1], 50)
        with _rust_mode(False):
            po = stats_engine.ols_linear(pair[0], pair[1], 50)
        assert ro.n == po.n
        for sc in ("slope", "intercept", "r_squared", "r", "std_err"):
            _assert_close(getattr(ro, sc), getattr(po, sc))
        for ar in ("x_line", "y_line", "ci_low", "ci_high"):
            _assert_close(getattr(ro, ar), getattr(po, ar))

    for w in (1, 5, 11):
        with _rust_mode(True):
            rm = stats_engine.moving_average(y, w)
        with _rust_mode(False):
            pm = stats_engine.moving_average(y, w)
        _assert_close(rm, pm)

    with _rust_mode(True):
        re_ = stats_engine.exponential_smoothing(y, 0.25)
    with _rust_mode(False):
        pe_ = stats_engine.exponential_smoothing(y, 0.25)
    _assert_close(re_, pe_)

    for arr_x, arr_y in [(x, y), (np.linspace(0, 10, 4000), np.sin(np.linspace(0, 10, 4000)))]:
        with _rust_mode(True):
            rlx, rly = stats_engine.loess_smooth(arr_x, arr_y, 0.3, 80, 1)
        with _rust_mode(False):
            plx, ply = stats_engine.loess_smooth(arr_x, arr_y, 0.3, 80, 1)
        _assert_close(rlx, plx)
        _assert_close(rly, ply)

    with _rust_mode(True):
        rsx, rsy = stats_engine.cubic_spline_smooth(x, y, 10, 60)
    with _rust_mode(False):
        psx, psy = stats_engine.cubic_spline_smooth(x, y, 10, 60)
    _assert_close(rsx, psx)
    _assert_close(rsy, psy)


def test_density_equivalence():
    rng = np.random.default_rng(19)
    vals = rng.normal(5.0, 1.5, 600)
    vals_big = rng.normal(5.0, 1.5, 6000)

    for rule in ("fd", "scott", "sturges", 12):
        with _rust_mode(True):
            rc, re_ = stats_engine.histogram_bins(vals, rule)
        with _rust_mode(False):
            pc, pe_ = stats_engine.histogram_bins(vals, rule)
        np.testing.assert_array_equal(rc, pc)
        _assert_close(re_, pe_)

    for arr in (vals, vals_big, np.array([3.0, 3.0, 3.0])):
        with _rust_mode(True):
            rg, rd = stats_engine.kde_1d(arr, 64)
        with _rust_mode(False):
            pg, pd_ = stats_engine.kde_1d(arr, 64)
        _assert_close(rg, pg)
        _assert_close(rd, pd_)

    y2 = rng.normal(1.0, 0.7, 600)
    with _rust_mode(True):
        rgx, rgy, rz = stats_engine.kde_2d(vals, y2, 24)
    with _rust_mode(False):
        pgx, pgy, pz = stats_engine.kde_2d(vals, y2, 24)
    _assert_close(rgx, pgx)
    _assert_close(rgy, pgy)
    _assert_close(rz, pz)

    with _rust_mode(True):
        rex, rey = stats_engine.empirical_cdf(vals)
    with _rust_mode(False):
        pex, pey = stats_engine.empirical_cdf(vals)
    _assert_close(rex, pex)
    _assert_close(rey, pey)


def test_spc_and_variability_equivalence():
    rng = np.random.default_rng(23)
    vals = rng.normal(10.0, 0.4, 500)
    vals[::37] = np.nan
    sgs = rng.choice(["SG_β", "SG_A", "SG_C", "SG_α"], size=500)

    for sg in (None, sgs):
        with _rust_mode(True):
            rx = stats_engine.xbar_r_chart(vals, subgroups=sg, subgroup_size=5)
        with _rust_mode(False):
            px = stats_engine.xbar_r_chart(vals, subgroups=sg, subgroup_size=5)
        assert rx.subgroup_labels == px.subgroup_labels
        assert rx.effective_n == px.effective_n
        for ar in ("xbar", "ranges", "stds"):
            _assert_close(getattr(rx, ar), getattr(px, ar))
        np.testing.assert_array_equal(rx.counts, px.counts)
        np.testing.assert_array_equal(rx.xbar_ooc, px.xbar_ooc)
        np.testing.assert_array_equal(rx.r_ooc, px.r_ooc)
        for sc in ("xbar_cl", "xbar_ucl", "xbar_lcl", "r_cl", "r_ucl", "r_lcl"):
            _assert_close(getattr(rx, sc), getattr(px, sc))

    with _rust_mode(True):
        ri = stats_engine.imr_chart(vals)
    with _rust_mode(False):
        pi = stats_engine.imr_chart(vals)
    _assert_close(ri.individuals, pi.individuals)
    _assert_close(ri.moving_ranges, pi.moving_ranges)
    np.testing.assert_array_equal(ri.i_ooc, pi.i_ooc)
    np.testing.assert_array_equal(ri.mr_ooc, pi.mr_ooc)

    h1 = rng.choice(["V1", "V2", "V3"], size=500)
    h2 = rng.choice(["Lot_Đ", "Lot_A", "Lot_B"], size=500)
    with _rust_mode(True):
        rv = stats_engine.variability_stats(vals, [h1, h2])
    with _rust_mode(False):
        pv = stats_engine.variability_stats(vals, [h1, h2])
    assert rv.cell_labels == pv.cell_labels
    assert rv.cell_tuples == pv.cell_tuples
    for ar in ("cell_means", "cell_stds", "cell_ranges", "cell_mins", "cell_maxs"):
        _assert_close(getattr(rv, ar), getattr(pv, ar))
    np.testing.assert_array_equal(rv.cell_counts, pv.cell_counts)
    _assert_close(rv.grand_mean, pv.grand_mean)
    _assert_close(rv.overall_std, pv.overall_std)


def test_geometry_equivalence():
    rng = np.random.default_rng(31)
    x = np.linspace(0.0, 100.0, 1000) + rng.normal(0.0, 0.2, 1000)
    y = np.sin(x * 0.15) * 10.0 + rng.normal(0.0, 1.0, 1000)
    x[::41] = np.nan

    with _rust_mode(True):
        rl = stats_engine.lttb_downsample(x, y, 80)
    with _rust_mode(False):
        pl = stats_engine.lttb_downsample(x, y, 80)
    np.testing.assert_array_equal(rl, pl)

    with _rust_mode(True):
        rg, rxe, rye = stats_engine.spatial_bucket_2d(x, y, 20, 18)
    with _rust_mode(False):
        pg, pxe, pye = stats_engine.spatial_bucket_2d(x, y, 20, 18)
    _assert_close(rg, pg)
    _assert_close(rxe, pxe)
    _assert_close(rye, pye)

    with _rust_mode(True):
        rhx, rhy, rhc = stats_engine.hexbin_aggregate(x, y, 16)
    with _rust_mode(False):
        phx, phy, phc = stats_engine.hexbin_aggregate(x, y, 16)
    _assert_close(rhx, phx)
    _assert_close(rhy, phy)
    _assert_close(rhc, phc)

    poly = [(10.0, -5.0), (70.0, -2.0), (65.0, 8.0), (15.0, 6.0)]
    with _rust_mode(True):
        rb_ = stats_engine.points_in_box(x, y, 10.0, -5.0, 60.0, 5.0)
        rp_ = stats_engine.points_in_polygon(x, y, poly)
        rh = stats_engine.hit_test_nearest(x, y, 50.0, 0.0, 2.0, 3.0, 15.0)
        rd = oos_envelope_decimate(x, y, 200, lsl=-9.0, usl=9.0)
    with _rust_mode(False):
        pb_ = stats_engine.points_in_box(x, y, 10.0, -5.0, 60.0, 5.0)
        pp_ = stats_engine.points_in_polygon(x, y, poly)
        ph = stats_engine.hit_test_nearest(x, y, 50.0, 0.0, 2.0, 3.0, 15.0)
        pd_ = oos_envelope_decimate(x, y, 200, lsl=-9.0, usl=9.0)
    np.testing.assert_array_equal(rb_, pb_)
    np.testing.assert_array_equal(rp_, pp_)
    assert rh == ph
    # Verify exact OOS preservation on both implementations
    fin_oos = set(np.flatnonzero(np.isfinite(x) & np.isfinite(y) & ((y < -9.0) | (y > 9.0))).tolist())
    assert fin_oos.issubset(set(rd.tolist()))
    assert fin_oos.issubset(set(pd_.tolist()))


def test_dedup_and_cleaner_equivalence():
    df = pd.DataFrame({
        "SN": ["SN-001", "sn001.0", None, "", "   ", "SN-002", 123.0, "123", "SN-001", "SN-003"],
        "V": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10],
    })
    fail = np.array([False, True, False, False, False, False, False, True, False, False])
    for mode in ("Keep first", "Keep last", "Keep last + NG"):
        with _rust_mode(True):
            rd = deduplication_fix.deduplicate_units(df, "SN", mode=mode, fail_mask=fail)
        with _rust_mode(False):
            pd_ = deduplication_fix.deduplicate_units(df, "SN", mode=mode, fail_mask=fail)
        pd.testing.assert_frame_equal(rd, pd_)

    with _rust_mode(True):
        with pytest.raises(ValueError, match="Unsupported duplicate handling mode"):
            deduplication_fix.deduplicate_units(df, "SN", mode="Invalid")

    dfc = pd.DataFrame({
        "M_small": [1.0, -1.0, 99999.0, 999.0, np.inf, np.nan, 2.5],
        "M_large": [500.0, 999.0, 9999.0, 99999.0, -1.0, 600.0, 700.0],
        "SN": [1.0, -1.0, 99999.0, 999.0, 5.0, 6.0, 7.0],
    })
    with _rust_mode(True):
        rc_df, rc_tot, rc_cnt = data_cleaner.clean_error_measurement_values(
            dfc, limits_by_col={"M_small": {"LSL": 0.0, "USL": 10.0}}, extra_sentinels=[-1.0]
        )
    with _rust_mode(False):
        pc_df, pc_tot, pc_cnt = data_cleaner.clean_error_measurement_values(
            dfc, limits_by_col={"M_small": {"LSL": 0.0, "USL": 10.0}}, extra_sentinels=[-1.0]
        )
    assert rc_tot == pc_tot
    assert rc_cnt == pc_cnt
    pd.testing.assert_frame_equal(rc_df, pc_df)

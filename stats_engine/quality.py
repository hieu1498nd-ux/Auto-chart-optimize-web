"""Statistical Process Control (Xbar-R, I-MR) and Variability Chart algorithms."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

# Standard ASTM / Montgomery SPC constants for subgroup size n = 2..25
_SPC_A2: dict[int, float] = {
    2: 1.880, 3: 1.023, 4: 0.729, 5: 0.577, 6: 0.483, 7: 0.419, 8: 0.373,
    9: 0.337, 10: 0.308, 11: 0.285, 12: 0.266, 13: 0.249, 14: 0.235, 15: 0.223,
    16: 0.212, 17: 0.203, 18: 0.194, 19: 0.187, 20: 0.180, 21: 0.173, 22: 0.167,
    23: 0.162, 24: 0.157, 25: 0.153,
}
_SPC_D3: dict[int, float] = {
    2: 0.0, 3: 0.0, 4: 0.0, 5: 0.0, 6: 0.0, 7: 0.076, 8: 0.136,
    9: 0.184, 10: 0.223, 11: 0.256, 12: 0.283, 13: 0.307, 14: 0.328, 15: 0.347,
    16: 0.363, 17: 0.378, 18: 0.391, 19: 0.403, 20: 0.415, 21: 0.425, 22: 0.434,
    23: 0.443, 24: 0.451, 25: 0.459,
}
_SPC_D4: dict[int, float] = {
    2: 3.267, 3: 2.574, 4: 2.282, 5: 2.114, 6: 2.004, 7: 1.924, 8: 1.864,
    9: 1.816, 10: 1.777, 11: 1.744, 12: 1.717, 13: 1.693, 14: 1.672, 15: 1.653,
    16: 1.637, 17: 1.622, 18: 1.608, 19: 1.597, 20: 1.585, 21: 1.575, 22: 1.566,
    23: 1.557, 24: 1.548, 25: 1.541,
}
_SPC_D2: dict[int, float] = {
    2: 1.128, 3: 1.693, 4: 2.059, 5: 2.326, 6: 2.534, 7: 2.704, 8: 2.847,
    9: 2.970, 10: 3.078, 11: 3.173, 12: 3.258, 13: 3.336, 14: 3.407, 15: 3.472,
    16: 3.532, 17: 3.588, 18: 3.640, 19: 3.689, 20: 3.735, 21: 3.778, 22: 3.819,
    23: 3.858, 24: 3.895, 25: 3.931,
}


def get_spc_constants(n: int) -> tuple[float, float, float, float]:
    """Return (A2, D3, D4, d2) for subgroup size n >= 2."""
    n_c = max(2, int(n))
    if n_c in _SPC_A2:
        return _SPC_A2[n_c], _SPC_D3[n_c], _SPC_D4[n_c], _SPC_D2[n_c]
    # Asymptotic approximation for n > 25
    d2 = 2.0 * np.sqrt(2.0 * np.log(n_c))
    d3 = 0.85
    a2 = 3.0 / (d2 * np.sqrt(n_c))
    D3 = max(0.0, 1.0 - 3.0 * d3 / d2)
    D4 = 1.0 + 3.0 * d3 / d2
    return float(a2), float(D3), float(D4), float(d2)


@dataclass(frozen=True)
class XbarRResult:
    subgroup_labels: list[str]
    xbar: np.ndarray
    ranges: np.ndarray
    stds: np.ndarray
    counts: np.ndarray
    xbar_cl: float
    xbar_ucl: float
    xbar_lcl: float
    r_cl: float
    r_ucl: float
    r_lcl: float
    xbar_ooc: np.ndarray
    r_ooc: np.ndarray
    effective_n: int


@dataclass(frozen=True)
class IMRResult:
    individuals: np.ndarray
    moving_ranges: np.ndarray
    i_cl: float
    i_ucl: float
    i_lcl: float
    mr_cl: float
    mr_ucl: float
    mr_lcl: float
    i_ooc: np.ndarray
    mr_ooc: np.ndarray


@dataclass(frozen=True)
class VariabilityResult:
    cell_labels: list[str]
    cell_tuples: list[tuple[str, ...]]
    cell_means: np.ndarray
    cell_stds: np.ndarray
    cell_ranges: np.ndarray
    cell_mins: np.ndarray
    cell_maxs: np.ndarray
    cell_counts: np.ndarray
    grand_mean: float
    overall_std: float


from stats_engine._rust_bridge import get_rust_backend


def xbar_r_chart(
    values: Any,
    subgroups: Any | None = None,
    subgroup_size: int = 5,
) -> XbarRResult:
    """Compute Xbar-R control chart statistics and out-of-control flags."""
    rb = get_rust_backend()
    if rb is not None:
        vals_c = np.ascontiguousarray(values, dtype=np.float64).ravel()
        if subgroups is None:
            return XbarRResult(*rb.xbar_r_chart_fixed(vals_c, max(2, int(subgroup_size))))
        sg_list = [str(s) for s in np.asarray(subgroups).ravel()[: len(vals_c)]]
        return XbarRResult(*rb.xbar_r_chart_grouped(vals_c, sg_list))

    vals = np.asarray(values, dtype=np.float64).ravel()
    if vals.size == 0:
        empty = np.empty(0, dtype=np.float64)
        eb = np.empty(0, dtype=bool)
        nan = float("nan")
        return XbarRResult([], empty, empty, empty, np.empty(0, dtype=np.int64), nan, nan, nan, nan, nan, nan, eb, eb, 0)

    if subgroups is None:
        sg_size = max(2, int(subgroup_size))
        fin = np.isfinite(vals)
        vals = vals[fin]
        n_groups = int(np.ceil(len(vals) / sg_size)) if len(vals) else 0
        sg_labels = [f"G{i + 1}" for i in range(n_groups)]
        xbars = np.empty(n_groups, dtype=np.float64)
        ranges = np.empty(n_groups, dtype=np.float64)
        stds = np.empty(n_groups, dtype=np.float64)
        counts = np.empty(n_groups, dtype=np.int64)
        for i in range(n_groups):
            sl = vals[i * sg_size : (i + 1) * sg_size]
            xbars[i] = float(np.mean(sl))
            ranges[i] = float(np.max(sl) - np.min(sl))
            stds[i] = float(np.std(sl, ddof=1)) if len(sl) > 1 else 0.0
            counts[i] = len(sl)
    else:
        import pandas as pd

        sg_arr = np.asarray(subgroups).ravel()[: len(vals)]
        fin = np.isfinite(vals)
        vals = vals[fin]
        sg_arr = sg_arr[fin]
        if len(vals) == 0:
            n_groups = 0
            sg_labels = []
            xbars = np.empty(0, dtype=np.float64)
            ranges = np.empty(0, dtype=np.float64)
            stds = np.empty(0, dtype=np.float64)
            counts = np.empty(0, dtype=np.int64)
        else:
            codes, uniques = pd.factorize(pd.Series(sg_arr.astype(str), copy=False), sort=False)
            sg_labels = [str(u) for u in uniques]
            n_groups = len(sg_labels)
            order = np.argsort(codes, kind="mergesort")
            sc = codes[order]
            sv = vals[order]
            splits = np.flatnonzero(np.diff(sc)) + 1
            starts = np.concatenate(([0], splits))
            ends = np.concatenate((splits, [len(sc)]))
            xbars = np.empty(n_groups, dtype=np.float64)
            ranges = np.empty(n_groups, dtype=np.float64)
            stds = np.empty(n_groups, dtype=np.float64)
            counts = np.empty(n_groups, dtype=np.int64)
            for g, s, e in zip(sc[starts], starts, ends):
                sl = sv[s:e]
                xbars[g] = float(np.mean(sl))
                ranges[g] = float(np.max(sl) - np.min(sl))
                stds[g] = float(np.std(sl, ddof=1)) if len(sl) > 1 else 0.0
                counts[g] = len(sl)

    if n_groups == 0:
        empty = np.empty(0, dtype=np.float64)
        eb = np.empty(0, dtype=bool)
        nan = float("nan")
        return XbarRResult([], empty, empty, empty, np.empty(0, dtype=np.int64), nan, nan, nan, nan, nan, nan, eb, eb, 0)

    eff_n = max(2, int(np.median(counts)))
    A2, D3, D4, _ = get_spc_constants(eff_n)

    xbar_cl = float(np.mean(xbars))
    r_cl = float(np.mean(ranges))
    xbar_ucl = xbar_cl + A2 * r_cl
    xbar_lcl = xbar_cl - A2 * r_cl
    r_ucl = D4 * r_cl
    r_lcl = D3 * r_cl

    xbar_ooc = (xbars > xbar_ucl) | (xbars < xbar_lcl)
    r_ooc = (ranges > r_ucl) | (ranges < r_lcl)

    return XbarRResult(
        subgroup_labels=sg_labels,
        xbar=xbars,
        ranges=ranges,
        stds=stds,
        counts=counts,
        xbar_cl=xbar_cl,
        xbar_ucl=xbar_ucl,
        xbar_lcl=xbar_lcl,
        r_cl=r_cl,
        r_ucl=r_ucl,
        r_lcl=r_lcl,
        xbar_ooc=xbar_ooc,
        r_ooc=r_ooc,
        effective_n=eff_n,
    )


def imr_chart(values: Any) -> IMRResult:
    """Compute Individuals & Moving Range (I-MR) control chart statistics."""
    rb = get_rust_backend()
    if rb is not None:
        return IMRResult(*rb.imr_chart(np.ascontiguousarray(values, dtype=np.float64).ravel()))

    vals = np.asarray(values, dtype=np.float64).ravel()
    vals = vals[np.isfinite(vals)]
    n = len(vals)
    if n == 0:
        empty = np.empty(0, dtype=np.float64)
        eb = np.empty(0, dtype=bool)
        nan = float("nan")
        return IMRResult(empty, empty, nan, nan, nan, nan, nan, nan, eb, eb)
    if n == 1:
        v0 = float(vals[0])
        return IMRResult(
            vals.copy(),
            np.empty(0, dtype=np.float64),
            v0, v0, v0, 0.0, 0.0, 0.0,
            np.array([False]),
            np.empty(0, dtype=bool),
        )

    mr = np.abs(np.diff(vals))
    i_cl = float(np.mean(vals))
    mr_cl = float(np.mean(mr))
    # Standard n=2 constants: d2 = 1.128, D4 = 3.267, E2 = 2.660
    sigma_hat = mr_cl / 1.128
    i_ucl = i_cl + 3.0 * sigma_hat
    i_lcl = i_cl - 3.0 * sigma_hat
    mr_ucl = 3.267 * mr_cl
    mr_lcl = 0.0

    i_ooc = (vals > i_ucl) | (vals < i_lcl)
    mr_ooc = (mr > mr_ucl) | (mr < mr_lcl)
    return IMRResult(
        individuals=vals,
        moving_ranges=mr,
        i_cl=i_cl,
        i_ucl=i_ucl,
        i_lcl=i_lcl,
        mr_cl=mr_cl,
        mr_ucl=mr_ucl,
        mr_lcl=mr_lcl,
        i_ooc=i_ooc,
        mr_ooc=mr_ooc,
    )


def variability_stats(
    values: Any,
    hierarchy_arrays: list[Any],
) -> VariabilityResult:
    """Compute multi-level hierarchical cell statistics for a JMP Variability Chart."""
    vals = np.asarray(values, dtype=np.float64).ravel()
    n = len(vals)
    if n == 0 or not hierarchy_arrays:
        empty = np.empty(0, dtype=np.float64)
        return VariabilityResult([], [], empty, empty, empty, empty, empty, np.empty(0, dtype=np.int64), float("nan"), float("nan"))

    rb = get_rust_backend()
    if rb is not None:
        h_lists = [
            (h.astype(str).tolist() if isinstance(h, np.ndarray) else [str(x) for x in h])[:n]
            for h in hierarchy_arrays
        ]
        res = rb.variability_stats(np.ascontiguousarray(vals, dtype=np.float64), h_lists)
        return VariabilityResult(
            cell_labels=res[0],
            cell_tuples=[tuple(t) for t in res[1]],
            cell_means=res[2],
            cell_stds=res[3],
            cell_ranges=res[4],
            cell_mins=res[5],
            cell_maxs=res[6],
            cell_counts=res[7],
            grand_mean=res[8],
            overall_std=res[9],
        )

    fin = np.isfinite(vals)
    vf = vals[fin]
    if vf.size == 0:
        empty = np.empty(0, dtype=np.float64)
        return VariabilityResult([], [], empty, empty, empty, empty, empty, np.empty(0, dtype=np.int64), float("nan"), float("nan"))

    cols_str = [np.asarray(h).ravel()[:n][fin].astype(str) for h in hierarchy_arrays]
    keys = list(zip(*cols_str))
    grouped: dict[tuple[str, ...], list[int]] = {}
    for idx, k in enumerate(keys):
        grouped.setdefault(k, []).append(idx)

    # Sort hierarchically for clean nested X-axis display
    sorted_keys = sorted(grouped.keys())
    m = len(sorted_keys)
    means = np.empty(m, dtype=np.float64)
    stds = np.empty(m, dtype=np.float64)
    ranges = np.empty(m, dtype=np.float64)
    mins = np.empty(m, dtype=np.float64)
    maxs = np.empty(m, dtype=np.float64)
    counts = np.empty(m, dtype=np.int64)
    labels: list[str] = []

    for i, k in enumerate(sorted_keys):
        sl = vf[grouped[k]]
        means[i] = float(np.mean(sl))
        stds[i] = float(np.std(sl, ddof=1)) if len(sl) > 1 else 0.0
        mn, mx = float(np.min(sl)), float(np.max(sl))
        mins[i] = mn
        maxs[i] = mx
        ranges[i] = mx - mn
        counts[i] = len(sl)
        labels.append(" | ".join(k))

    return VariabilityResult(
        cell_labels=labels,
        cell_tuples=sorted_keys,
        cell_means=means,
        cell_stds=stds,
        cell_ranges=ranges,
        cell_mins=mins,
        cell_maxs=maxs,
        cell_counts=counts,
        grand_mean=float(np.mean(vf)),
        overall_std=float(np.std(vf, ddof=1)) if vf.size > 1 else 0.0,
    )

"""Descriptive statistics and vectorized group summaries (NaN/Inf/empty safe)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class DescriptiveStats:
    n: int
    n_missing: int
    mean: float
    std: float
    std_pop: float
    var: float
    var_pop: float
    median: float
    q1: float
    q3: float
    iqr: float
    min: float
    max: float
    skewness: float
    kurtosis: float


def _finite_1d(arr: Any) -> tuple[np.ndarray, int]:
    a = np.asarray(arr, dtype=np.float64).ravel()
    total = int(a.size)
    if total == 0:
        return np.empty(0, dtype=np.float64), 0
    mask = np.isfinite(a)
    clean = a[mask]
    return clean, total - int(clean.size)


from stats_engine._rust_bridge import get_rust_backend


def describe(arr: Any, ddof: int = 1) -> DescriptiveStats:
    """Compute descriptive statistics safely handling empty, NaN, Inf, and n=1 arrays."""
    rb = get_rust_backend()
    if rb is not None:
        a = np.ascontiguousarray(arr, dtype=np.float64).ravel()
        res = rb.describe(a, int(ddof))
        return DescriptiveStats(*res)

    clean, n_missing = _finite_1d(arr)
    n = int(clean.size)
    if n == 0:
        nan = float("nan")
        return DescriptiveStats(
            n=0,
            n_missing=n_missing,
            mean=nan,
            std=nan,
            std_pop=nan,
            var=nan,
            var_pop=nan,
            median=nan,
            q1=nan,
            q3=nan,
            iqr=nan,
            min=nan,
            max=nan,
            skewness=nan,
            kurtosis=nan,
        )

    mean_v = float(np.mean(clean))
    var_pop_v = float(np.var(clean, ddof=0))
    std_pop_v = float(np.sqrt(var_pop_v))
    if n > ddof:
        var_v = float(np.var(clean, ddof=ddof))
        std_v = float(np.sqrt(var_v))
    else:
        var_v = float("nan")
        std_v = float("nan")

    q1_v, med_v, q3_v = (float(x) for x in np.quantile(clean, [0.25, 0.5, 0.75]))
    iqr_v = q3_v - q1_v
    min_v = float(np.min(clean))
    max_v = float(np.max(clean))

    if n >= 3 and std_pop_v > 0.0:
        z = (clean - mean_v) / std_pop_v
        skew_v = float(np.mean(z ** 3))
        kurt_v = float(np.mean(z ** 4) - 3.0)
    else:
        skew_v = float("nan")
        kurt_v = float("nan")

    return DescriptiveStats(
        n=n,
        n_missing=n_missing,
        mean=mean_v,
        std=std_v,
        std_pop=std_pop_v,
        var=var_v,
        var_pop=var_pop_v,
        median=med_v,
        q1=q1_v,
        q3=q3_v,
        iqr=iqr_v,
        min=min_v,
        max=max_v,
        skewness=skew_v,
        kurtosis=kurt_v,
    )


def quantiles(
    arr: Any,
    probs: list[float] | np.ndarray = (0.0, 0.25, 0.5, 0.75, 1.0),
    method: str = "linear",
) -> np.ndarray:
    """Compute quantiles/percentiles with NaN/Inf filtering and empty-array safety."""
    clean, _ = _finite_1d(arr)
    p = np.asarray(probs, dtype=np.float64)
    if clean.size == 0:
        return np.full(p.shape, np.nan, dtype=np.float64)
    p = np.clip(p, 0.0, 1.0)
    return np.quantile(clean, p, method=method)


def group_summary(
    values: np.ndarray,
    group_codes: np.ndarray,
    n_groups: int,
) -> dict[str, np.ndarray]:
    """Vectorized per-group Count, Mean, SD, SE, Min, Max, Median, Q1, Q3."""
    vals = np.asarray(values, dtype=np.float64)
    codes = np.asarray(group_codes, dtype=np.int64)
    g = max(0, int(n_groups))
    rb = get_rust_backend()
    if rb is not None:
        return rb.group_summary(
            np.ascontiguousarray(vals.ravel(), dtype=np.float64),
            np.ascontiguousarray(codes.ravel(), dtype=np.int64),
            g,
        )

    counts = np.zeros(g, dtype=np.int64)
    means = np.full(g, np.nan, dtype=np.float64)
    stds = np.full(g, np.nan, dtype=np.float64)
    ses = np.full(g, np.nan, dtype=np.float64)
    mins = np.full(g, np.nan, dtype=np.float64)
    maxs = np.full(g, np.nan, dtype=np.float64)
    medians = np.full(g, np.nan, dtype=np.float64)
    q1s = np.full(g, np.nan, dtype=np.float64)
    q3s = np.full(g, np.nan, dtype=np.float64)

    if g == 0 or vals.size == 0:
        return {
            "count": counts,
            "mean": means,
            "std": stds,
            "se": ses,
            "min": mins,
            "max": maxs,
            "median": medians,
            "q1": q1s,
            "q3": q3s,
        }

    valid = np.isfinite(vals) & (codes >= 0) & (codes < g)
    if not np.any(valid):
        return {
            "count": counts,
            "mean": means,
            "std": stds,
            "se": ses,
            "min": mins,
            "max": maxs,
            "median": medians,
            "q1": q1s,
            "q3": q3s,
        }

    vc = codes[valid]
    vv = vals[valid]

    counts = np.bincount(vc, minlength=g)
    sums = np.bincount(vc, weights=vv, minlength=g)

    nz = counts > 0
    means[nz] = sums[nz] / counts[nz]

    gt1 = counts > 1
    if np.any(gt1):
        # Two-pass sample variance avoids catastrophic cancellation on large offsets (e.g. 1e9 + [1,2,3])
        sq_diff = np.bincount(vc, weights=(vv - means[vc]) ** 2, minlength=g)
        stds[gt1] = np.sqrt(np.maximum(0.0, sq_diff[gt1]) / (counts[gt1] - 1))
        ses[gt1] = stds[gt1] / np.sqrt(counts[gt1])

    # Sort once by group code for O(N log N) exact quantiles/min/max
    order = np.argsort(vc, kind="mergesort")
    sc = vc[order]
    sv = vv[order]
    splits = np.flatnonzero(np.diff(sc)) + 1
    starts = np.concatenate(([0], splits))
    ends = np.concatenate((splits, [len(sc)]))
    grp_ids = sc[starts]

    for idx_g, s, e in zip(grp_ids, starts, ends):
        sl = sv[s:e]
        mins[idx_g] = float(np.min(sl))
        maxs[idx_g] = float(np.max(sl))
        q1_v, med_v, q3_v = np.quantile(sl, [0.25, 0.5, 0.75])
        q1s[idx_g] = float(q1_v)
        medians[idx_g] = float(med_v)
        q3s[idx_g] = float(q3_v)

    return {
        "count": counts,
        "mean": means,
        "std": stds,
        "se": ses,
        "min": mins,
        "max": maxs,
        "median": medians,
        "q1": q1s,
        "q3": q3s,
    }

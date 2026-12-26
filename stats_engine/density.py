"""Density estimation (KDE 1D/2D), histogram binning rules, normal PDF, and empirical CDF."""
from __future__ import annotations

from typing import Any

import numpy as np


def _clean_1d(arr: Any) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64).ravel()
    if a.size == 0:
        return a
    return a[np.isfinite(a)]


from stats_engine._rust_bridge import get_rust_backend


def histogram_bins(
    arr: Any,
    rule: str | int = "fd",
) -> tuple[np.ndarray, np.ndarray]:
    """Compute histogram counts and bin edges using Scott, Freedman-Diaconis, Sturges, or fixed bins."""
    rb = get_rust_backend()
    if rb is not None:
        a = np.ascontiguousarray(arr, dtype=np.float64).ravel()
        if isinstance(rule, (int, np.integer)):
            return rb.histogram_bins(a, "fixed", max(1, int(rule)))
        return rb.histogram_bins(a, str(rule), None)

    clean = _clean_1d(arr)
    if clean.size == 0:
        return np.zeros(1, dtype=np.int64), np.array([0.0, 1.0], dtype=np.float64)

    vmin, vmax = float(np.min(clean)), float(np.max(clean))
    if vmax <= vmin:
        return np.array([clean.size], dtype=np.int64), np.array([vmin - 0.5, vmax + 0.5], dtype=np.float64)

    if isinstance(rule, (int, np.integer)):
        n_bins = max(1, int(rule))
        counts, edges = np.histogram(clean, bins=n_bins)
        return counts.astype(np.int64), edges.astype(np.float64)

    r = str(rule).strip().lower()
    n = clean.size
    if r in ("fd", "freedman-diaconis", "freedman_diaconis"):
        q1, q3 = np.quantile(clean, [0.25, 0.75])
        iqr = float(q3 - q1)
        bw = 2.0 * iqr * (n ** (-1.0 / 3.0))
        n_bins = int(np.ceil((vmax - vmin) / bw)) if bw > 1e-12 else int(np.ceil(np.log2(n) + 1))
    elif r == "scott":
        sd = float(np.std(clean))
        bw = 3.49 * sd * (n ** (-1.0 / 3.0))
        n_bins = int(np.ceil((vmax - vmin) / bw)) if bw > 1e-12 else int(np.ceil(np.log2(n) + 1))
    elif r == "sturges":
        n_bins = int(np.ceil(np.log2(n) + 1.0))
    else:
        counts, edges = np.histogram(clean, bins="auto")
        return counts.astype(np.int64), edges.astype(np.float64)

    n_bins = max(1, min(200, n_bins))
    counts, edges = np.histogram(clean, bins=n_bins)
    return counts.astype(np.int64), edges.astype(np.float64)


def kde_1d(
    arr: Any,
    n_eval: int = 256,
    bandwidth: float | None = None,
    rule: str = "silverman",
) -> tuple[np.ndarray, np.ndarray]:
    """Fast Gaussian 1D KDE (uses histogram-binned FFT-like convolution for large N)."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.kde_1d(
            np.ascontiguousarray(arr, dtype=np.float64).ravel(),
            max(16, int(n_eval)),
            float(bandwidth) if bandwidth is not None else None,
            str(rule),
        )

    clean = _clean_1d(arr)
    n = clean.size
    if n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

    vmin, vmax = float(np.min(clean)), float(np.max(clean))
    sd = float(np.std(clean))
    if sd <= 1e-12 or vmax <= vmin:
        x_grid = np.linspace(vmin - 1.0, vmax + 1.0, max(16, int(n_eval)))
        bw = 0.25
        diff = (x_grid - vmin) / bw
        density = np.exp(-0.5 * diff * diff) / (bw * np.sqrt(2.0 * np.pi))
        return x_grid, density

    if bandwidth is not None and bandwidth > 0:
        bw = float(bandwidth)
    else:
        q1, q3 = np.quantile(clean, [0.25, 0.75])
        iqr_scale = float(q3 - q1) / 1.349
        scale = min(sd, iqr_scale) if iqr_scale > 1e-12 else sd
        if rule.lower() == "scott":
            bw = 1.059 * scale * (n ** -0.2)
        else:
            bw = 0.9 * scale * (n ** -0.2)
        bw = max(bw, 1e-9)

    pad = 3.0 * bw
    x_grid = np.linspace(vmin - pad, vmax + pad, max(16, int(n_eval)))

    if n <= 4096:
        diff = (x_grid[:, None] - clean[None, :]) / bw
        density = np.mean(np.exp(-0.5 * diff * diff), axis=1) / (bw * np.sqrt(2.0 * np.pi))
        return x_grid, density

    # Linear-binned KDE for O(N + G^2) speed on 50k–500k rows
    m = len(x_grid)
    dx = x_grid[1] - x_grid[0]
    counts, _ = np.histogram(clean, bins=np.linspace(x_grid[0] - 0.5 * dx, x_grid[-1] + 0.5 * dx, m + 1))
    weights = counts.astype(np.float64) / float(n)
    diff = (x_grid[:, None] - x_grid[None, :]) / bw
    kernel = np.exp(-0.5 * diff * diff) / (bw * np.sqrt(2.0 * np.pi))
    density = kernel @ weights
    return x_grid, density


def kde_2d(
    x: Any,
    y: Any,
    grid_size: int = 64,
    bandwidth: tuple[float, float] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Fast separable binned 2D Gaussian KDE (O(N + G^2) for 500k+ points)."""
    rb = get_rust_backend()
    if rb is not None:
        bw_x = float(bandwidth[0]) if bandwidth is not None else None
        bw_y = float(bandwidth[1]) if bandwidth is not None else None
        return rb.kde_2d(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            int(grid_size),
            bw_x,
            bw_y,
        )

    xa = np.asarray(x, dtype=np.float64).ravel()
    ya = np.asarray(y, dtype=np.float64).ravel()
    n = min(len(xa), len(ya))
    if n == 0:
        g = np.linspace(0.0, 1.0, max(4, int(grid_size)))
        return g, g, np.zeros((len(g), len(g)), dtype=np.float64)
    xa, ya = xa[:n], ya[:n]
    valid = np.isfinite(xa) & np.isfinite(ya)
    xv, yv = xa[valid], ya[valid]
    if xv.size == 0:
        g = np.linspace(0.0, 1.0, max(4, int(grid_size)))
        return g, g, np.zeros((len(g), len(g)), dtype=np.float64)

    gsize = max(8, int(grid_size))
    xmin, xmax = float(np.min(xv)), float(np.max(xv))
    ymin, ymax = float(np.min(yv)), float(np.max(yv))
    if xmax <= xmin:
        xmin -= 0.5
        xmax += 0.5
    if ymax <= ymin:
        ymin -= 0.5
        ymax += 0.5

    if bandwidth is not None:
        hx, hy = max(1e-9, float(bandwidth[0])), max(1e-9, float(bandwidth[1]))
    else:
        n_eff = xv.size
        sx = max(1e-9, float(np.std(xv)))
        sy = max(1e-9, float(np.std(yv)))
        hx = sx * (n_eff ** (-1.0 / 6.0))
        hy = sy * (n_eff ** (-1.0 / 6.0))

    gx = np.linspace(xmin, xmax, gsize)
    gy = np.linspace(ymin, ymax, gsize)
    dx = (xmax - xmin) / max(1, gsize - 1)
    dy = (ymax - ymin) / max(1, gsize - 1)

    H, _, _ = np.histogram2d(
        yv,
        xv,
        bins=[
            np.linspace(ymin - 0.5 * dy, ymax + 0.5 * dy, gsize + 1),
            np.linspace(xmin - 0.5 * dx, xmax + 0.5 * dx, gsize + 1),
        ],
    )
    P = H.astype(np.float64) / float(xv.size)

    kx_diff = (gx[:, None] - gx[None, :]) / hx
    ky_diff = (gy[:, None] - gy[None, :]) / hy
    Kx = np.exp(-0.5 * kx_diff * kx_diff) / (hx * np.sqrt(2.0 * np.pi))
    Ky = np.exp(-0.5 * ky_diff * ky_diff) / (hy * np.sqrt(2.0 * np.pi))

    Z = Ky @ P @ Kx.T
    return gx, gy, Z


def normal_pdf(x_grid: np.ndarray, mean: float, std: float) -> np.ndarray:
    """Evaluate Gaussian PDF safely."""
    xg = np.asarray(x_grid, dtype=np.float64)
    if not np.isfinite(mean) or not np.isfinite(std) or std <= 1e-15:
        return np.zeros_like(xg, dtype=np.float64)
    z = (xg - mean) / std
    return np.exp(-0.5 * z * z) / (std * np.sqrt(2.0 * np.pi))


def empirical_cdf(arr: Any) -> tuple[np.ndarray, np.ndarray]:
    """Compute sorted values and empirical CDF probabilities in (0, 1]."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.empirical_cdf(np.ascontiguousarray(arr, dtype=np.float64).ravel())

    clean = _clean_1d(arr)
    if clean.size == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    xs = np.sort(clean, kind="mergesort")
    ys = np.arange(1, xs.size + 1, dtype=np.float64) / float(xs.size)
    return xs, ys

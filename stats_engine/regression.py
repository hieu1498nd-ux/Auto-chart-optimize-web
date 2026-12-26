"""Regression and smoothing algorithms (OLS, Moving Avg, EWMA, LOESS, Kernel, Cubic Spline)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class OLSResult:
    slope: float
    intercept: float
    r_squared: float
    r: float
    std_err: float
    n: int
    x_line: np.ndarray
    y_line: np.ndarray
    ci_low: np.ndarray
    ci_high: np.ndarray


def _clean_xy(x: Any, y: Any) -> tuple[np.ndarray, np.ndarray]:
    xa = np.asarray(x, dtype=np.float64).ravel()
    ya = np.asarray(y, dtype=np.float64).ravel()
    n = min(len(xa), len(ya))
    if n == 0:
        return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
    xa = xa[:n]
    ya = ya[:n]
    mask = np.isfinite(xa) & np.isfinite(ya)
    return xa[mask], ya[mask]


from stats_engine._rust_bridge import get_rust_backend


def ols_linear(x: Any, y: Any, n_eval: int = 100) -> OLSResult:
    """Ordinary Least Squares linear fit with 95% confidence band (safe for edge cases)."""
    rb = get_rust_backend()
    if rb is not None:
        xa = np.ascontiguousarray(x, dtype=np.float64).ravel()
        ya = np.ascontiguousarray(y, dtype=np.float64).ravel()
        return OLSResult(*rb.ols_linear(xa, ya, int(n_eval)))

    xc, yc = _clean_xy(x, y)
    n = int(xc.size)
    nan = float("nan")
    if n < 2:
        empty = np.empty(0, dtype=np.float64)
        return OLSResult(nan, nan, nan, nan, nan, n, empty, empty, empty, empty)

    xm = float(np.mean(xc))
    ym = float(np.mean(yc))
    dx = xc - xm
    dy = yc - ym
    ssx = float(np.dot(dx, dx))
    ssy = float(np.dot(dy, dy))
    sxy = float(np.dot(dx, dy))

    if ssx <= 1e-15:
        empty = np.empty(0, dtype=np.float64)
        return OLSResult(nan, ym, nan, nan, nan, n, empty, empty, empty, empty)

    slope = sxy / ssx
    intercept = ym - slope * xm
    if ssy <= 1e-15:
        r = 0.0
        r2 = 1.0 if np.allclose(yc, slope * xc + intercept) else 0.0
    else:
        r = float(np.clip(sxy / np.sqrt(ssx * ssy), -1.0, 1.0))
        r2 = r * r

    resid = yc - (slope * xc + intercept)
    if n > 2:
        s_err = float(np.sqrt(np.dot(resid, resid) / (n - 2)))
    else:
        s_err = 0.0

    xmin, xmax = float(np.min(xc)), float(np.max(xc))
    x_line = np.linspace(xmin, xmax, max(2, int(n_eval)))
    y_line = slope * x_line + intercept

    # Approximate 95% CI (z/t ~ 1.96 for large n, slight t-inflation for small n)
    t_crit = 1.96 if n >= 30 else (2.0 + 4.0 / max(1, n - 2))
    se_fit = s_err * np.sqrt(1.0 / n + ((x_line - xm) ** 2) / ssx)
    ci_low = y_line - t_crit * se_fit
    ci_high = y_line + t_crit * se_fit

    return OLSResult(
        slope=float(slope),
        intercept=float(intercept),
        r_squared=float(r2),
        r=float(r),
        std_err=float(s_err),
        n=n,
        x_line=x_line,
        y_line=y_line,
        ci_low=ci_low,
        ci_high=ci_high,
    )


def moving_average(y: Any, window: int = 5) -> np.ndarray:
    """Centered/causal finite-safe moving average preserving array length."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.moving_average(np.ascontiguousarray(y, dtype=np.float64).ravel(), max(1, int(window)))

    ya = np.asarray(y, dtype=np.float64).ravel()
    n = len(ya)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    w = max(1, int(window))
    if w == 1:
        return ya.copy()

    # Fill non-finite values by linear interpolation on finite indices for smooth windowing
    out = np.full(n, np.nan, dtype=np.float64)
    fin = np.isfinite(ya)
    if not np.any(fin):
        return out
    csum = np.zeros(n + 1, dtype=np.float64)
    ccnt = np.zeros(n + 1, dtype=np.int64)
    csum[1:] = np.cumsum(np.where(fin, ya, 0.0))
    ccnt[1:] = np.cumsum(fin.astype(np.int64))

    half = w // 2
    idx = np.arange(n)
    lo = np.maximum(0, idx - half)
    hi = np.minimum(n, idx + (w - half))
    cnt = ccnt[hi] - ccnt[lo]
    sums = csum[hi] - csum[lo]
    valid = cnt > 0
    out[valid] = sums[valid] / cnt[valid]
    return out


def exponential_smoothing(y: Any, alpha: float = 0.3) -> np.ndarray:
    """Single exponential smoothing (EWMA), skipping NaNs cleanly."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.exponential_smoothing(np.ascontiguousarray(y, dtype=np.float64).ravel(), float(alpha))

    ya = np.asarray(y, dtype=np.float64).ravel()
    n = len(ya)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    a = float(np.clip(alpha, 1e-6, 1.0))
    out = np.full(n, np.nan, dtype=np.float64)
    state: float | None = None
    for i in range(n):
        v = ya[i]
        if np.isfinite(v):
            state = float(v) if state is None else a * float(v) + (1.0 - a) * state
        if state is not None:
            out[i] = state
    return out


def kernel_smooth(
    x: Any,
    y: Any,
    bandwidth: float | None = None,
    n_eval: int = 200,
) -> tuple[np.ndarray, np.ndarray]:
    """Nadaraya-Watson Gaussian kernel smoother."""
    xc, yc = _clean_xy(x, y)
    n = len(xc)
    if n == 0:
        return np.empty(0), np.empty(0)
    if n == 1:
        return xc.copy(), yc.copy()

    xmin, xmax = float(np.min(xc)), float(np.max(xc))
    if xmax <= xmin:
        return np.array([xmin]), np.array([float(np.mean(yc))])

    if bandwidth is None or bandwidth <= 0:
        std_x = float(np.std(xc))
        bw = max(1e-9, 1.06 * std_x * (n ** -0.2) if std_x > 0 else (xmax - xmin) * 0.1)
    else:
        bw = float(bandwidth)

    # Bin to 1024 points if huge so kernel evaluation is O(1024 * n_eval)
    if n > 4000:
        edges = np.linspace(xmin, xmax, 1025)
        idx = np.clip(np.searchsorted(edges, xc, side="right") - 1, 0, 1023)
        cnt = np.bincount(idx, minlength=1024)
        ysum = np.bincount(idx, weights=yc, minlength=1024)
        nz = cnt > 0
        xc = 0.5 * (edges[:-1][nz] + edges[1:][nz])
        yc = ysum[nz] / cnt[nz]
        weights_base = cnt[nz].astype(np.float64)
    else:
        weights_base = np.ones(len(xc), dtype=np.float64)

    x_eval = np.linspace(xmin, xmax, max(2, int(n_eval)))
    diff = (x_eval[:, None] - xc[None, :]) / bw
    w = np.exp(-0.5 * diff * diff) * weights_base[None, :]
    w_sum = np.sum(w, axis=1)
    y_eval = np.where(w_sum > 1e-15, np.dot(w, yc) / np.maximum(w_sum, 1e-15), np.mean(yc))
    return x_eval, y_eval


def loess_smooth(
    x: Any,
    y: Any,
    frac: float = 0.3,
    n_eval: int = 200,
    robust_iters: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    """LOESS local linear regression with tricube weights and optional robustness pass."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.loess_smooth(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            float(frac),
            max(2, int(n_eval)),
            max(0, int(robust_iters)),
        )

    xc, yc = _clean_xy(x, y)
    n = len(xc)
    if n < 3:
        if n == 0:
            return np.empty(0), np.empty(0)
        order = np.argsort(xc)
        return xc[order], yc[order]

    # Sort and downsample/bin if N > 3000 to keep interactive latency < 5ms
    order = np.argsort(xc, kind="mergesort")
    xs = xc[order]
    ys = yc[order]
    if n > 3000:
        idx = np.linspace(0, n - 1, 3000, dtype=np.int64)
        xs = xs[idx]
        ys = ys[idx]
        n = len(xs)

    xmin, xmax = float(xs[0]), float(xs[-1])
    if xmax <= xmin:
        return np.array([xmin]), np.array([float(np.mean(ys))])

    frac_c = float(np.clip(frac, 0.05, 1.0))
    k = max(3, min(n, int(np.ceil(frac_c * n))))
    x_eval = np.linspace(xmin, xmax, max(2, int(n_eval)))

    def _fit_at(targets: np.ndarray, rob_w: np.ndarray) -> np.ndarray:
        """O(N) sliding two-pointer k-NN local linear fit on sorted xs (mathematically identical)."""
        out = np.empty(len(targets), dtype=np.float64)
        left = 0
        right = k - 1  # inclusive window [left, right] of exact size k
        for j, x0 in enumerate(targets):
            # Advance sliding window while xs[right+1] is strictly closer to x0 than xs[left]
            while right + 1 < n and (xs[right + 1] - x0) < (x0 - xs[left]):
                left += 1
                right += 1
            # Ensure window stays valid if targets are not strictly monotonic
            while left > 0 and (x0 - xs[left - 1]) < (xs[right] - x0):
                left -= 1
                right -= 1

            xw = xs[left : right + 1]
            yw = ys[left : right + 1]
            rw = rob_w[left : right + 1]
            dx = xw - x0
            h = max(abs(float(dx[0])), abs(float(dx[-1])), 1e-12)
            u = np.clip(np.abs(dx) / h, 0.0, 1.0)
            w = ((1.0 - u * u * u) ** 3) * rw
            w_sum = float(np.sum(w))
            if w_sum <= 1e-15:
                out[j] = float(np.mean(yw))
                continue
            s0 = w_sum
            s1 = float(np.dot(w, dx))
            s2 = float(np.dot(w, dx * dx))
            sy0 = float(np.dot(w, yw))
            sy1 = float(np.dot(w, dx * yw))
            det = s0 * s2 - s1 * s1
            if abs(det) <= 1e-15:
                out[j] = sy0 / s0
            else:
                out[j] = (s2 * sy0 - s1 * sy1) / det
        return out

    rob_weights = np.ones(n, dtype=np.float64)
    for _ in range(max(0, int(robust_iters))):
        y_fit_pts = _fit_at(xs, rob_weights)
        resid = np.abs(ys - y_fit_pts)
        mad = float(np.median(resid))
        if mad <= 1e-12:
            break
        u_r = np.clip(resid / (6.0 * mad), 0.0, 1.0)
        rob_weights = (1.0 - u_r * u_r) ** 2

    y_eval = _fit_at(x_eval, rob_weights)
    return x_eval, y_eval


def cubic_spline_smooth(
    x: Any,
    y: Any,
    n_knots: int = 12,
    n_eval: int = 200,
) -> tuple[np.ndarray, np.ndarray]:
    """Natural cubic spline interpolation over binned quantile knots in pure NumPy."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.cubic_spline_smooth(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            int(n_knots),
            max(2, int(n_eval)),
        )

    xc, yc = _clean_xy(x, y)
    n = len(xc)
    if n < 4:
        return kernel_smooth(xc, yc, n_eval=n_eval)

    order = np.argsort(xc, kind="mergesort")
    xs, ys = xc[order], yc[order]
    if xs[-1] <= xs[0]:
        return np.array([xs[0]]), np.array([float(np.mean(ys))])

    k = max(4, min(int(n_knots), n // 2))
    edges = np.unique(np.quantile(xs, np.linspace(0.0, 1.0, k + 1)))
    if len(edges) < 4:
        return ols_linear(xs, ys, n_eval=n_eval).x_line, ols_linear(xs, ys, n_eval=n_eval).y_line

    # Compute knot (xk, yk) as bin means
    xk_list: list[float] = []
    yk_list: list[float] = []
    for i in range(len(edges) - 1):
        if i == len(edges) - 2:
            m = (xs >= edges[i]) & (xs <= edges[i + 1])
        else:
            m = (xs >= edges[i]) & (xs < edges[i + 1])
        if np.any(m):
            xk_list.append(float(np.mean(xs[m])))
            yk_list.append(float(np.mean(ys[m])))
    if len(xk_list) < 4:
        res = ols_linear(xs, ys, n_eval=n_eval)
        return res.x_line, res.y_line

    # Anchor exact start and end X endpoints so smoother never truncates the first/last pin
    if xk_list[0] > float(xs[0]) + 1e-12:
        first_m = xs <= float(xs[0]) + 1e-12
        xk_list.insert(0, float(xs[0]))
        yk_list.insert(0, float(np.mean(ys[first_m])))
    if xk_list[-1] < float(xs[-1]) - 1e-12:
        last_m = xs >= float(xs[-1]) - 1e-12
        xk_list.append(float(xs[-1]))
        yk_list.append(float(np.mean(ys[last_m])))

    xk = np.asarray(xk_list, dtype=np.float64)
    yk = np.asarray(yk_list, dtype=np.float64)
    m_k = len(xk)
    h = np.diff(xk)
    h = np.maximum(h, 1e-12)

    # Solve natural cubic spline second derivatives M
    A = np.zeros((m_k, m_k), dtype=np.float64)
    b = np.zeros(m_k, dtype=np.float64)
    A[0, 0] = 1.0
    A[-1, -1] = 1.0
    for i in range(1, m_k - 1):
        A[i, i - 1] = h[i - 1]
        A[i, i] = 2.0 * (h[i - 1] + h[i])
        A[i, i + 1] = h[i]
        b[i] = 6.0 * ((yk[i + 1] - yk[i]) / h[i] - (yk[i] - yk[i - 1]) / h[i - 1])

    M = np.linalg.solve(A, b)
    x_eval = np.linspace(xk[0], xk[-1], max(2, int(n_eval)))
    idx = np.clip(np.searchsorted(xk, x_eval, side="right") - 1, 0, m_k - 2)
    hi = h[idx]
    dx0 = x_eval - xk[idx]
    dx1 = xk[idx + 1] - x_eval
    y_eval = (
        M[idx] * (dx1 ** 3) / (6.0 * hi)
        + M[idx + 1] * (dx0 ** 3) / (6.0 * hi)
        + (yk[idx] / hi - M[idx] * hi / 6.0) * dx1
        + (yk[idx + 1] / hi - M[idx + 1] * hi / 6.0) * dx0
    )
    return x_eval, y_eval

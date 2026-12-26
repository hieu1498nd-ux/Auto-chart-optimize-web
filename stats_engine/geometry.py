"""Geometry, downsampling (LTTB), spatial bucketing, and hit-testing algorithms."""
from __future__ import annotations

import numpy as np


from stats_engine._rust_bridge import get_rust_backend


def lttb_downsample(
    x: np.ndarray,
    y: np.ndarray,
    threshold: int,
) -> np.ndarray:
    """Largest-Triangle-Three-Buckets (LTTB) downsampling returning preserved indices.

    Operates on finite (x, y) pairs; returns original indices into `x`/`y`.
    """
    rb = get_rust_backend()
    if rb is not None:
        return rb.lttb_downsample(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            max(0, int(threshold)),
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    n_total = len(x_arr)
    if n_total == 0 or threshold <= 0:
        return np.empty(0, dtype=np.int64)

    finite_idx = np.flatnonzero(np.isfinite(x_arr) & np.isfinite(y_arr))
    n = len(finite_idx)
    if n <= threshold or threshold < 3:
        if threshold < 3 and n > threshold:
            return finite_idx[np.linspace(0, n - 1, threshold, dtype=np.int64)]
        return finite_idx

    xf = x_arr[finite_idx]
    yf = y_arr[finite_idx]

    # Ensure monotonic X ordering for LTTB
    if n > 1 and np.any(np.diff(xf) < 0):
        order = np.argsort(xf, kind="mergesort")
        xf = xf[order]
        yf = yf[order]
        finite_idx = finite_idx[order]

    sampled = np.empty(threshold, dtype=np.int64)
    sampled[0] = finite_idx[0]
    sampled[threshold - 1] = finite_idx[n - 1]

    every = (n - 2) / float(threshold - 2)
    a_idx = 0

    for i in range(threshold - 2):
        # Next bucket average
        avg_start = int(np.floor((i + 1) * every)) + 1
        avg_end = int(np.floor((i + 2) * every)) + 1
        if avg_end >= n:
            avg_end = n
        if avg_start >= avg_end:
            avg_x = xf[min(avg_start, n - 1)]
            avg_y = yf[min(avg_start, n - 1)]
        else:
            avg_x = float(np.mean(xf[avg_start:avg_end]))
            avg_y = float(np.mean(yf[avg_start:avg_end]))

        # Current bucket range
        range_offs = int(np.floor(i * every)) + 1
        range_to = int(np.floor((i + 1) * every)) + 1
        range_to = min(range_to, n - 1)
        if range_offs >= range_to:
            sampled[i + 1] = finite_idx[range_offs]
            a_idx = range_offs
            continue

        ax = xf[a_idx]
        ay = yf[a_idx]
        bx = xf[range_offs:range_to]
        by = yf[range_offs:range_to]

        # Vectorized triangle area * 2
        areas = np.abs((ax - avg_x) * (by - ay) - (ax - bx) * (avg_y - ay))
        best_rel = int(np.argmax(areas))
        a_idx = range_offs + best_rel
        sampled[i + 1] = finite_idx[a_idx]

    return sampled


def spatial_bucket_2d(
    x: np.ndarray,
    y: np.ndarray,
    nx: int = 80,
    ny: int = 80,
    values: np.ndarray | None = None,
    agg: str = "count",
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Aggregate 2D points into a (ny, nx) grid for fast Heatmap / 2D Histogram."""
    rb = get_rust_backend()
    if rb is not None:
        v_arg = np.ascontiguousarray(values, dtype=np.float64).ravel() if values is not None else None
        return rb.spatial_bucket_2d(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            max(2, int(nx)),
            max(2, int(ny)),
            v_arg,
            str(agg),
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    nx = max(2, int(nx))
    ny = max(2, int(ny))

    valid = np.isfinite(x_arr) & np.isfinite(y_arr)
    if values is not None:
        v_arr = np.asarray(values, dtype=np.float64)
        valid &= np.isfinite(v_arr)
    else:
        v_arr = None

    xv = x_arr[valid]
    yv = y_arr[valid]
    if xv.size == 0:
        return np.zeros((ny, nx), dtype=np.float64), np.linspace(0.0, 1.0, nx + 1), np.linspace(0.0, 1.0, ny + 1)

    xmin, xmax = float(np.min(xv)), float(np.max(xv))
    ymin, ymax = float(np.min(yv)), float(np.max(yv))
    if xmax <= xmin:
        xmin -= 0.5
        xmax += 0.5
    if ymax <= ymin:
        ymin -= 0.5
        ymax += 0.5

    x_edges = np.linspace(xmin, xmax, nx + 1)
    y_edges = np.linspace(ymin, ymax, ny + 1)

    if v_arr is None or agg == "count":
        H, _, _ = np.histogram2d(yv, xv, bins=[y_edges, x_edges])
        return H.astype(np.float64), x_edges, y_edges

    vv = v_arr[valid]
    H_sum, _, _ = np.histogram2d(yv, xv, bins=[y_edges, x_edges], weights=vv)
    if agg == "sum":
        return H_sum.astype(np.float64), x_edges, y_edges
    H_cnt, _, _ = np.histogram2d(yv, xv, bins=[y_edges, x_edges])
    with np.errstate(divide="ignore", invalid="ignore"):
        H_mean = np.where(H_cnt > 0, H_sum / H_cnt, np.nan)
    return H_mean.astype(np.float64), x_edges, y_edges


def hexbin_aggregate(
    x: np.ndarray,
    y: np.ndarray,
    gridsize: int = 25,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute hexagonal bin centers (cx, cy) and counts for non-empty bins."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.hexbin_aggregate(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            max(4, int(gridsize)),
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    valid = np.isfinite(x_arr) & np.isfinite(y_arr)
    xv = x_arr[valid]
    yv = y_arr[valid]
    if xv.size == 0:
        return np.empty(0), np.empty(0), np.empty(0)

    gs = max(4, int(gridsize))
    xmin, xmax = float(np.min(xv)), float(np.max(xv))
    ymin, ymax = float(np.min(yv)), float(np.max(yv))
    dx = max(1e-9, (xmax - xmin) / gs)
    dy = max(1e-9, (ymax - ymin) / (gs * np.sqrt(3) / 2.0))

    # Axial/offset hex quantization
    row = np.round((yv - ymin) / dy).astype(np.int64)
    x_offset = np.where((row & 1) == 1, 0.5 * dx, 0.0)
    col = np.round((xv - xmin - x_offset) / dx).astype(np.int64)

    keys = row * 1_000_000 + col
    uniq_keys, inv, counts = np.unique(keys, return_inverse=True, return_counts=True)
    u_row = np.floor_divide(uniq_keys, 1_000_000)
    u_col = uniq_keys - u_row * 1_000_000
    cx = xmin + u_col * dx + np.where((u_row & 1) == 1, 0.5 * dx, 0.0)
    cy = ymin + u_row * dy
    return cx, cy, counts.astype(np.float64)


def points_in_box(
    x: np.ndarray,
    y: np.ndarray,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> np.ndarray:
    """Vectorized axis-aligned bounding-box hit test."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.points_in_box(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            float(x0),
            float(y0),
            float(x1),
            float(y1),
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    lo_x, hi_x = (x0, x1) if x0 <= x1 else (x1, x0)
    lo_y, hi_y = (y0, y1) if y0 <= y1 else (y1, y0)
    return (
        np.isfinite(x_arr)
        & np.isfinite(y_arr)
        & (x_arr >= lo_x)
        & (x_arr <= hi_x)
        & (y_arr >= lo_y)
        & (y_arr <= hi_y)
    )


def points_in_polygon(
    x: np.ndarray,
    y: np.ndarray,
    poly_xy: np.ndarray | list[tuple[float, float]],
) -> np.ndarray:
    """Vectorized ray-casting point-in-polygon test in pure NumPy."""
    rb = get_rust_backend()
    if rb is not None:
        poly = np.asarray(poly_xy, dtype=np.float64)
        px = np.ascontiguousarray(poly[:, 0], dtype=np.float64) if poly.ndim == 2 and len(poly) > 0 else np.empty(0, dtype=np.float64)
        py = np.ascontiguousarray(poly[:, 1], dtype=np.float64) if poly.ndim == 2 and len(poly) > 0 else np.empty(0, dtype=np.float64)
        return rb.points_in_polygon(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            px,
            py,
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    n_pts = len(x_arr)
    poly = np.asarray(poly_xy, dtype=np.float64)
    if n_pts == 0 or poly.ndim != 2 or len(poly) < 3:
        return np.zeros(n_pts, dtype=bool)

    px = poly[:, 0]
    py = poly[:, 1]
    min_x, max_x = float(np.min(px)), float(np.max(px))
    min_y, max_y = float(np.min(py)), float(np.max(py))

    cand = (
        np.isfinite(x_arr)
        & np.isfinite(y_arr)
        & (x_arr >= min_x)
        & (x_arr <= max_x)
        & (y_arr >= min_y)
        & (y_arr <= max_y)
    )
    if not np.any(cand):
        return cand

    xc = x_arr[cand]
    yc = y_arr[cand]
    inside = np.zeros(len(xc), dtype=bool)

    m = len(poly)
    j = m - 1
    for i in range(m):
        xi, yi = px[i], py[i]
        xj, yj = px[j], py[j]
        denom = (yj - yi)
        if abs(denom) < 1e-15:
            denom = 1e-15 if denom >= 0 else -1e-15
        intersect = ((yi > yc) != (yj > yc)) & (
            xc < (xj - xi) * (yc - yi) / denom + xi
        )
        inside ^= intersect
        j = i

    out = np.zeros(n_pts, dtype=bool)
    out[cand] = inside
    return out


def hit_test_nearest(
    x: np.ndarray,
    y: np.ndarray,
    qx: float,
    qy: float,
    x_scale: float = 1.0,
    y_scale: float = 1.0,
    radius_px: float = 10.0,
) -> int | None:
    """Return index of nearest finite point within `radius_px` in scaled pixel space."""
    rb = get_rust_backend()
    if rb is not None:
        return rb.hit_test_nearest(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            float(qx),
            float(qy),
            float(x_scale),
            float(y_scale),
            float(radius_px),
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    valid = np.isfinite(x_arr) & np.isfinite(y_arr)
    if not np.any(valid):
        return None
    idx = np.flatnonzero(valid)
    dx = (x_arr[idx] - qx) * x_scale
    dy = (y_arr[idx] - qy) * y_scale
    d2 = dx * dx + dy * dy
    best_pos = int(np.argmin(d2))
    if d2[best_pos] <= radius_px * radius_px:
        return int(idx[best_pos])
    return None


def oos_envelope_decimate(
    x: np.ndarray,
    y: np.ndarray,
    max_points: int = 25_000,
    *,
    lsl: float | None = None,
    usl: float | None = None,
    selected_mask: np.ndarray | None = None,
    grid_nx: int = 1200,
    grid_ny: int = 700,
) -> np.ndarray:
    """OOS-preserving & envelope-preserving point decimation for large scatter plots.

    Always preserves:
    1. 100% of out-of-spec points (y < lsl or y > usl),
    2. 100% of selected points,
    3. Exact min and max Y points per X column/bin,
    4. Deduplicated 2D pixel-grid representatives for dense interior overlap.
    """
    rb = get_rust_backend()
    if rb is not None:
        sm = np.ascontiguousarray(selected_mask, dtype=bool).ravel() if selected_mask is not None else None
        return rb.oos_envelope_decimate(
            np.ascontiguousarray(x, dtype=np.float64).ravel(),
            np.ascontiguousarray(y, dtype=np.float64).ravel(),
            max(0, int(max_points)),
            float(lsl) if lsl is not None else None,
            float(usl) if usl is not None else None,
            sm,
            max(16, int(grid_nx)),
            max(16, int(grid_ny)),
        )

    x_arr = np.asarray(x, dtype=np.float64)
    y_arr = np.asarray(y, dtype=np.float64)
    n = min(len(x_arr), len(y_arr))
    if n == 0:
        return np.empty(0, dtype=np.int64)
    if n <= max_points:
        return np.arange(n, dtype=np.int64)

    x_arr = x_arr[:n]
    y_arr = y_arr[:n]
    fin = np.isfinite(x_arr) & np.isfinite(y_arr)
    if not np.any(fin):
        return np.empty(0, dtype=np.int64)

    must_keep = np.zeros(n, dtype=bool)
    if lsl is not None:
        must_keep |= fin & (y_arr < float(lsl))
    if usl is not None:
        must_keep |= fin & (y_arr > float(usl))
    if selected_mask is not None and len(selected_mask) == n:
        must_keep |= fin & np.asarray(selected_mask, dtype=bool)

    fin_idx = np.flatnonzero(fin)
    xf = x_arr[fin_idx]
    yf = y_arr[fin_idx]
    xmin, xmax = float(np.min(xf)), float(np.max(xf))
    ymin, ymax = float(np.min(yf)), float(np.max(yf))
    xspan = max(1e-12, xmax - xmin)
    yspan = max(1e-12, ymax - ymin)

    nx = max(16, int(grid_nx))
    ny = max(16, int(grid_ny))
    bx = np.clip(((xf - xmin) / xspan * (nx - 1)).astype(np.int32), 0, nx - 1)
    by = np.clip(((yf - ymin) / yspan * (ny - 1)).astype(np.int32), 0, ny - 1)

    # Preserve exact min and max Y per X bucket (guarantees visual envelope)
    order_xy = np.lexsort((yf, bx))
    bx_s = bx[order_xy]
    splits = np.flatnonzero(np.diff(bx_s)) + 1
    starts = np.concatenate(([0], splits))
    ends = np.concatenate((splits, [len(bx_s)])) - 1
    must_keep[fin_idx[order_xy[starts]]] = True
    must_keep[fin_idx[order_xy[ends]]] = True

    must_idx = np.flatnonzero(must_keep)
    budget = max(0, int(max_points) - len(must_idx))
    if budget == 0:
        return must_idx

    # 2D pixel-grid occupancy deduplication for remaining interior points
    rem_mask = fin & (~must_keep)
    rem_idx = np.flatnonzero(rem_mask)
    if rem_idx.size == 0:
        return must_idx

    rx = np.clip(((x_arr[rem_idx] - xmin) / xspan * (nx - 1)).astype(np.int64), 0, nx - 1)
    ry = np.clip(((y_arr[rem_idx] - ymin) / yspan * (ny - 1)).astype(np.int64), 0, ny - 1)
    cell_keys = rx * ny + ry
    _, first_occ = np.unique(cell_keys, return_index=True)
    dedup_idx = rem_idx[first_occ]

    if dedup_idx.size > budget:
        pick = np.linspace(0, dedup_idx.size - 1, budget, dtype=np.int64)
        dedup_idx = dedup_idx[pick]

    out = np.concatenate((must_idx, dedup_idx))
    out.sort()
    return out

//! Geometry, LTTB, OOS-preserving decimation, spatial bucketing, hexbin, and hit testing.
//! Matches `stats_engine/geometry.py` exactly.

use std::collections::HashMap;

use crate::stats::{cmp_f64_total, linspace};

pub fn lttb_downsample(x: &[f64], y: &[f64], threshold: usize) -> Vec<i64> {
    let n_total = x.len().min(y.len());
    if n_total == 0 || threshold == 0 {
        return Vec::new();
    }

    let mut finite_idx = Vec::with_capacity(n_total);
    for i in 0..n_total {
        if x[i].is_finite() && y[i].is_finite() {
            finite_idx.push(i);
        }
    }
    let n = finite_idx.len();
    if n <= threshold || threshold < 3 {
        if threshold < 3 && n > threshold {
            let mut out = Vec::with_capacity(threshold);
            if threshold == 1 {
                out.push(finite_idx[0] as i64);
            } else {
                let step = ((n - 1) as f64) / ((threshold - 1) as f64);
                for i in 0..threshold {
                    let pick = ((i as f64) * step) as usize;
                    out.push(finite_idx[pick.min(n - 1)] as i64);
                }
            }
            return out;
        }
        return finite_idx.into_iter().map(|i| i as i64).collect();
    }

    let mut xf: Vec<f64> = finite_idx.iter().map(|&i| x[i]).collect();
    let mut yf: Vec<f64> = finite_idx.iter().map(|&i| y[i]).collect();

    let mut needs_sort = false;
    for i in 1..n {
        if xf[i] < xf[i - 1] {
            needs_sort = true;
            break;
        }
    }
    if needs_sort {
        let mut order: Vec<usize> = (0..n).collect();
        order.sort_by(|&a, &b| cmp_f64_total(&xf[a], &xf[b]));
        xf = order.iter().map(|&i| xf[i]).collect();
        yf = order.iter().map(|&i| yf[i]).collect();
        finite_idx = order.iter().map(|&i| finite_idx[i]).collect();
    }

    let mut sampled = vec![0i64; threshold];
    sampled[0] = finite_idx[0] as i64;
    sampled[threshold - 1] = finite_idx[n - 1] as i64;

    let every = ((n - 2) as f64) / ((threshold - 2) as f64);
    let mut a_idx = 0usize;

    for i in 0..(threshold - 2) {
        let avg_start = (((i + 1) as f64) * every).floor() as usize + 1;
        let avg_end = ((((i + 2) as f64) * every).floor() as usize + 1).min(n);
        let (avg_x, avg_y) = if avg_start >= avg_end {
            let p = avg_start.min(n - 1);
            (xf[p], yf[p])
        } else {
            let mut sx = 0.0;
            let mut sy = 0.0;
            for j in avg_start..avg_end {
                sx += xf[j];
                sy += yf[j];
            }
            let cnt = (avg_end - avg_start) as f64;
            (sx / cnt, sy / cnt)
        };

        let range_offs = ((i as f64) * every).floor() as usize + 1;
        let range_to = ((((i + 1) as f64) * every).floor() as usize + 1).min(n - 1);
        if range_offs >= range_to {
            sampled[i + 1] = finite_idx[range_offs] as i64;
            a_idx = range_offs;
            continue;
        }

        let ax = xf[a_idx];
        let ay = yf[a_idx];
        let dx_avg = ax - avg_x;
        let dy_avg = avg_y - ay;

        let mut best_area = -1.0f64;
        let mut best_idx = range_offs;
        for j in range_offs..range_to {
            let area = (dx_avg * (yf[j] - ay) - (ax - xf[j]) * dy_avg).abs();
            // Strictly '>' keeps the first index on ties, matching np.argmax
            if area > best_area {
                best_area = area;
                best_idx = j;
            }
        }
        a_idx = best_idx;
        sampled[i + 1] = finite_idx[a_idx] as i64;
    }

    sampled
}

#[allow(clippy::too_many_arguments)]
pub fn oos_envelope_decimate(
    x: &[f64],
    y: &[f64],
    max_points: usize,
    lsl: Option<f64>,
    usl: Option<f64>,
    selected_mask: Option<&[bool]>,
    grid_nx: usize,
    grid_ny: usize,
) -> Vec<i64> {
    let n = x.len().min(y.len());
    if n == 0 {
        return Vec::new();
    }
    if n <= max_points {
        return (0..n as i64).collect();
    }

    let mut must_keep = vec![false; n];
    let mut fin_idx = Vec::with_capacity(n);
    let mut xmin = f64::INFINITY;
    let mut xmax = f64::NEG_INFINITY;
    let mut ymin = f64::INFINITY;
    let mut ymax = f64::NEG_INFINITY;

    let sel_ok = selected_mask.filter(|s| s.len() == n);
    for i in 0..n {
        let xv = x[i];
        let yv = y[i];
        if !xv.is_finite() || !yv.is_finite() {
            continue;
        }
        fin_idx.push(i);
        if xv < xmin {
            xmin = xv;
        }
        if xv > xmax {
            xmax = xv;
        }
        if yv < ymin {
            ymin = yv;
        }
        if yv > ymax {
            ymax = yv;
        }
        if lsl.is_some_and(|l| yv < l)
            || usl.is_some_and(|u| yv > u)
            || sel_ok.is_some_and(|sm| sm[i])
        {
            must_keep[i] = true;
        }
    }

    if fin_idx.is_empty() {
        return Vec::new();
    }

    let xspan = (xmax - xmin).max(1e-12);
    let yspan = (ymax - ymin).max(1e-12);
    let nx = grid_nx.max(16);
    let ny = grid_ny.max(16);
    let nx_m1 = (nx - 1) as f64;
    let ny_m1 = (ny - 1) as f64;

    // O(N) exact min/max Y tracking per X bucket (avoids O(N log N) lexsort)
    let mut min_y = vec![f64::INFINITY; nx];
    let mut max_y = vec![f64::NEG_INFINITY; nx];
    let mut min_idx = vec![usize::MAX; nx];
    let mut max_idx = vec![usize::MAX; nx];

    for &i in &fin_idx {
        let bx = (((x[i] - xmin) / xspan * nx_m1) as isize).clamp(0, (nx - 1) as isize) as usize;
        let yv = y[i];
        if yv < min_y[bx] {
            min_y[bx] = yv;
            min_idx[bx] = i;
        }
        if yv > max_y[bx] {
            max_y[bx] = yv;
            max_idx[bx] = i;
        }
    }
    for bx in 0..nx {
        if min_idx[bx] != usize::MAX {
            must_keep[min_idx[bx]] = true;
        }
        if max_idx[bx] != usize::MAX {
            must_keep[max_idx[bx]] = true;
        }
    }

    let mut must_idx = Vec::new();
    for (i, &mk) in must_keep.iter().enumerate() {
        if mk {
            must_idx.push(i as i64);
        }
    }
    let budget = max_points.saturating_sub(must_idx.len());
    if budget == 0 {
        return must_idx;
    }

    // 2D pixel-grid first-occupancy deduplication (flat occupancy bitmap)
    let mut occ = vec![false; nx * ny];
    let mut dedup_idx = Vec::new();
    for &i in &fin_idx {
        if must_keep[i] {
            continue;
        }
        let rx = (((x[i] - xmin) / xspan * nx_m1) as isize).clamp(0, (nx - 1) as isize) as usize;
        let ry = (((y[i] - ymin) / yspan * ny_m1) as isize).clamp(0, (ny - 1) as isize) as usize;
        let cell = rx * ny + ry;
        if !occ[cell] {
            occ[cell] = true;
            dedup_idx.push(i as i64);
        }
    }

    if dedup_idx.len() > budget {
        let mut picked = Vec::with_capacity(budget);
        if budget == 1 {
            picked.push(dedup_idx[0]);
        } else {
            let step = ((dedup_idx.len() - 1) as f64) / ((budget - 1) as f64);
            for k in 0..budget {
                let p = ((k as f64) * step) as usize;
                picked.push(dedup_idx[p.min(dedup_idx.len() - 1)]);
            }
        }
        dedup_idx = picked;
    }

    must_idx.extend_from_slice(&dedup_idx);
    must_idx.sort_unstable();
    must_idx
}

pub fn spatial_bucket_2d(
    x: &[f64],
    y: &[f64],
    nx: usize,
    ny: usize,
    values: Option<&[f64]>,
    agg: &str,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let nx = nx.max(2);
    let ny = ny.max(2);
    let n = x.len().min(y.len());
    let n_eff = match values {
        Some(v) => n.min(v.len()),
        None => n,
    };

    let mut xmin = f64::INFINITY;
    let mut xmax = f64::NEG_INFINITY;
    let mut ymin = f64::INFINITY;
    let mut ymax = f64::NEG_INFINITY;
    let mut any_valid = false;
    for i in 0..n_eff {
        let ok = x[i].is_finite() && y[i].is_finite() && values.is_none_or(|v| v[i].is_finite());
        if ok {
            any_valid = true;
            xmin = xmin.min(x[i]);
            xmax = xmax.max(x[i]);
            ymin = ymin.min(y[i]);
            ymax = ymax.max(y[i]);
        }
    }

    if !any_valid {
        return (
            vec![0.0; ny * nx],
            linspace(0.0, 1.0, nx + 1),
            linspace(0.0, 1.0, ny + 1),
        );
    }

    if xmax <= xmin {
        xmin -= 0.5;
        xmax += 0.5;
    }
    if ymax <= ymin {
        ymin -= 0.5;
        ymax += 0.5;
    }

    let x_edges = linspace(xmin, xmax, nx + 1);
    let y_edges = linspace(ymin, ymax, ny + 1);
    let mut counts = vec![0.0f64; ny * nx];
    let mut sums = vec![0.0f64; ny * nx];
    let use_vals = values.is_some() && agg != "count";

    for i in 0..n_eff {
        let xv = x[i];
        let yv = y[i];
        if !xv.is_finite() || !yv.is_finite() {
            continue;
        }
        let val = match values {
            Some(v) => {
                if !v[i].is_finite() {
                    continue;
                }
                v[i]
            }
            None => 0.0,
        };
        let ix = if xv == xmax {
            nx - 1
        } else {
            x_edges
                .partition_point(|&e| e <= xv)
                .saturating_sub(1)
                .min(nx - 1)
        };
        let iy = if yv == ymax {
            ny - 1
        } else {
            y_edges
                .partition_point(|&e| e <= yv)
                .saturating_sub(1)
                .min(ny - 1)
        };
        let idx = iy * nx + ix;
        counts[idx] += 1.0;
        if use_vals {
            sums[idx] += val;
        }
    }

    let out = if !use_vals {
        counts
    } else if agg == "sum" {
        sums
    } else {
        counts
            .iter()
            .zip(sums.iter())
            .map(|(&c, &s)| if c > 0.0 { s / c } else { f64::NAN })
            .collect()
    };

    (out, x_edges, y_edges)
}

pub fn hexbin_aggregate(x: &[f64], y: &[f64], gridsize: usize) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let n = x.len().min(y.len());
    let mut xmin = f64::INFINITY;
    let mut xmax = f64::NEG_INFINITY;
    let mut ymin = f64::INFINITY;
    let mut ymax = f64::NEG_INFINITY;
    let mut any_valid = false;
    for i in 0..n {
        if x[i].is_finite() && y[i].is_finite() {
            any_valid = true;
            xmin = xmin.min(x[i]);
            xmax = xmax.max(x[i]);
            ymin = ymin.min(y[i]);
            ymax = ymax.max(y[i]);
        }
    }
    if !any_valid {
        return (Vec::new(), Vec::new(), Vec::new());
    }

    let gs = gridsize.max(4) as f64;
    let dx = ((xmax - xmin) / gs).max(1e-9);
    let dy = ((ymax - ymin) / (gs * 3.0_f64.sqrt() / 2.0)).max(1e-9);

    let mut counts: HashMap<i64, i64> = HashMap::new();
    for i in 0..n {
        let xv = x[i];
        let yv = y[i];
        if !xv.is_finite() || !yv.is_finite() {
            continue;
        }
        // np.round uses round-half-to-even -> round_ties_even()
        let row = ((yv - ymin) / dy).round_ties_even() as i64;
        let x_off = if (row & 1) == 1 { 0.5 * dx } else { 0.0 };
        let col = ((xv - xmin - x_off) / dx).round_ties_even() as i64;
        let key = row * 1_000_000 + col;
        *counts.entry(key).or_insert(0) += 1;
    }

    let mut keys: Vec<(i64, i64)> = counts.into_iter().collect();
    keys.sort_unstable_by_key(|&(k, _)| k);

    let mut cx = Vec::with_capacity(keys.len());
    let mut cy = Vec::with_capacity(keys.len());
    let mut out_c = Vec::with_capacity(keys.len());
    for (k, c) in keys {
        let u_row = k.div_euclid(1_000_000);
        let u_col = k - u_row * 1_000_000;
        let x_off = if (u_row & 1) == 1 { 0.5 * dx } else { 0.0 };
        cx.push(xmin + (u_col as f64) * dx + x_off);
        cy.push(ymin + (u_row as f64) * dy);
        out_c.push(c as f64);
    }
    (cx, cy, out_c)
}

pub fn points_in_box(x: &[f64], y: &[f64], x0: f64, y0: f64, x1: f64, y1: f64) -> Vec<bool> {
    let n = x.len().min(y.len());
    let (lo_x, hi_x) = if x0 <= x1 { (x0, x1) } else { (x1, x0) };
    let (lo_y, hi_y) = if y0 <= y1 { (y0, y1) } else { (y1, y0) };
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let xv = x[i];
        let yv = y[i];
        out.push(
            xv.is_finite() && yv.is_finite() && xv >= lo_x && xv <= hi_x && yv >= lo_y && yv <= hi_y,
        );
    }
    out
}

pub fn points_in_polygon(x: &[f64], y: &[f64], poly_xy: &[(f64, f64)]) -> Vec<bool> {
    let n = x.len().min(y.len());
    let m = poly_xy.len();
    if n == 0 || m < 3 {
        return vec![false; n];
    }
    let mut min_x = f64::INFINITY;
    let mut max_x = f64::NEG_INFINITY;
    let mut min_y = f64::INFINITY;
    let mut max_y = f64::NEG_INFINITY;
    for &(px, py) in poly_xy {
        min_x = min_x.min(px);
        max_x = max_x.max(px);
        min_y = min_y.min(py);
        max_y = max_y.max(py);
    }

    let mut out = vec![false; n];
    for idx in 0..n {
        let xv = x[idx];
        let yv = y[idx];
        if !xv.is_finite() || !yv.is_finite() || xv < min_x || xv > max_x || yv < min_y || yv > max_y
        {
            continue;
        }
        let mut inside = false;
        let mut j = m - 1;
        for (i, &(xi, yi)) in poly_xy.iter().enumerate() {
            let (xj, yj) = poly_xy[j];
            let mut denom = yj - yi;
            if denom.abs() < 1e-15 {
                denom = if denom >= 0.0 { 1e-15 } else { -1e-15 };
            }
            if ((yi > yv) != (yj > yv)) && (xv < (xj - xi) * (yv - yi) / denom + xi) {
                inside = !inside;
            }
            j = i;
        }
        out[idx] = inside;
    }
    out
}

pub fn hit_test_nearest(
    x: &[f64],
    y: &[f64],
    qx: f64,
    qy: f64,
    x_scale: f64,
    y_scale: f64,
    radius_px: f64,
) -> Option<usize> {
    let n = x.len().min(y.len());
    let mut best_d2 = f64::INFINITY;
    let mut best_idx: Option<usize> = None;
    for i in 0..n {
        let xv = x[i];
        let yv = y[i];
        if !xv.is_finite() || !yv.is_finite() {
            continue;
        }
        let dx = (xv - qx) * x_scale;
        let dy = (yv - qy) * y_scale;
        let d2 = dx * dx + dy * dy;
        // Strictly '<' keeps first index on ties, matching np.argmin
        if d2 < best_d2 {
            best_d2 = d2;
            best_idx = Some(i);
        }
    }
    let idx = best_idx?;
    if best_d2 <= radius_px * radius_px {
        Some(idx)
    } else {
        None
    }
}

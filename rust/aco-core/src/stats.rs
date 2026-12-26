//! Statistical, regression, smoothing, density, SPC, and capability algorithms.
//! Matches `stats_engine/*.py` within 1e-9 float tolerance (and handles NaN/Inf/empty safely).

use std::collections::HashMap;

use indexmap::IndexMap;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct DescriptiveStats {
    pub n: usize,
    pub n_missing: usize,
    pub mean: f64,
    pub std: f64,
    pub std_pop: f64,
    pub var: f64,
    pub var_pop: f64,
    pub median: f64,
    pub q1: f64,
    pub q3: f64,
    pub iqr: f64,
    pub min: f64,
    pub max: f64,
    pub skewness: f64,
    pub kurtosis: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct GroupSummary {
    pub count: Vec<i64>,
    pub mean: Vec<f64>,
    pub std: Vec<f64>,
    pub se: Vec<f64>,
    pub min: Vec<f64>,
    pub max: Vec<f64>,
    pub median: Vec<f64>,
    pub q1: Vec<f64>,
    pub q3: Vec<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OlsResult {
    pub slope: f64,
    pub intercept: f64,
    pub r_squared: f64,
    pub r: f64,
    pub std_err: f64,
    pub n: usize,
    pub x_line: Vec<f64>,
    pub y_line: Vec<f64>,
    pub ci_low: Vec<f64>,
    pub ci_high: Vec<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct XbarRResult {
    pub subgroup_labels: Vec<String>,
    pub xbar: Vec<f64>,
    pub ranges: Vec<f64>,
    pub stds: Vec<f64>,
    pub counts: Vec<i64>,
    pub xbar_cl: f64,
    pub xbar_ucl: f64,
    pub xbar_lcl: f64,
    pub r_cl: f64,
    pub r_ucl: f64,
    pub r_lcl: f64,
    pub xbar_ooc: Vec<bool>,
    pub r_ooc: Vec<bool>,
    pub effective_n: usize,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ImrResult {
    pub individuals: Vec<f64>,
    pub moving_ranges: Vec<f64>,
    pub i_cl: f64,
    pub i_ucl: f64,
    pub i_lcl: f64,
    pub mr_cl: f64,
    pub mr_ucl: f64,
    pub mr_lcl: f64,
    pub i_ooc: Vec<bool>,
    pub mr_ooc: Vec<bool>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VariabilityResult {
    pub cell_labels: Vec<String>,
    pub cell_tuples: Vec<Vec<String>>,
    pub cell_means: Vec<f64>,
    pub cell_stds: Vec<f64>,
    pub cell_ranges: Vec<f64>,
    pub cell_mins: Vec<f64>,
    pub cell_maxs: Vec<f64>,
    pub cell_counts: Vec<i64>,
    pub grand_mean: f64,
    pub overall_std: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CpkStats {
    pub n: usize,
    pub mean: f64,
    pub std: f64,
    pub min: f64,
    pub max: f64,
    pub cp: f64,
    pub cpkl: f64,
    pub cpku: f64,
    pub cpk: f64,
    pub oos_count: usize,
    pub oos_pct: f64,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HistRule {
    Fixed(usize),
    Fd,
    Scott,
    Sturges,
    Auto,
}

#[inline]
pub fn cmp_f64_total(a: &f64, b: &f64) -> std::cmp::Ordering {
    a.total_cmp(b)
}

#[inline]
pub fn linspace(start: f64, stop: f64, num: usize) -> Vec<f64> {
    if num == 0 {
        return Vec::new();
    }
    if num == 1 {
        return vec![start];
    }
    let step = (stop - start) / ((num - 1) as f64);
    let mut out = Vec::with_capacity(num);
    for i in 0..num - 1 {
        out.push(start + step * (i as f64));
    }
    out.push(stop);
    out
}

#[inline]
pub fn quantile_sorted_linear(sorted: &[f64], p: f64) -> f64 {
    let n = sorted.len();
    if n == 0 {
        return f64::NAN;
    }
    if n == 1 {
        return sorted[0];
    }
    let pc = p.clamp(0.0, 1.0);
    let h = pc * ((n - 1) as f64);
    let lo = h.floor() as usize;
    let hi = h.ceil() as usize;
    let frac = h - (lo as f64);
    sorted[lo] + frac * (sorted[hi] - sorted[lo])
}

pub fn median_copy(vals: &[f64]) -> f64 {
    if vals.is_empty() {
        return f64::NAN;
    }
    let mut s = vals.to_vec();
    s.sort_by(cmp_f64_total);
    quantile_sorted_linear(&s, 0.5)
}

#[inline]
pub fn mean_f64(vals: &[f64]) -> f64 {
    if vals.is_empty() {
        return f64::NAN;
    }
    vals.iter().sum::<f64>() / (vals.len() as f64)
}

#[inline]
pub fn var_two_pass(vals: &[f64], mean: f64, ddof: usize) -> f64 {
    if vals.len() <= ddof {
        return f64::NAN;
    }
    let ss: f64 = vals
        .iter()
        .map(|&v| {
            let d = v - mean;
            d * d
        })
        .sum();
    (ss / ((vals.len() - ddof) as f64)).max(0.0)
}

#[inline]
fn finite_1d(values: &[f64]) -> (Vec<f64>, usize) {
    let mut clean = Vec::with_capacity(values.len());
    let mut missing = 0usize;
    for &v in values {
        if v.is_finite() {
            clean.push(v);
        } else {
            missing += 1;
        }
    }
    (clean, missing)
}

#[inline]
fn finite_xy(x: &[f64], y: &[f64]) -> (Vec<f64>, Vec<f64>) {
    let n = x.len().min(y.len());
    let mut xc = Vec::with_capacity(n);
    let mut yc = Vec::with_capacity(n);
    for i in 0..n {
        let xv = x[i];
        let yv = y[i];
        if xv.is_finite() && yv.is_finite() {
            xc.push(xv);
            yc.push(yv);
        }
    }
    (xc, yc)
}

#[inline]
fn searchsorted_right(sorted: &[f64], val: f64) -> usize {
    sorted.partition_point(|&x| x <= val)
}

pub fn describe(values: &[f64], ddof: usize) -> DescriptiveStats {
    let (mut clean, n_missing) = finite_1d(values);
    let n = clean.len();
    if n == 0 {
        return DescriptiveStats {
            n: 0,
            n_missing,
            mean: f64::NAN,
            std: f64::NAN,
            std_pop: f64::NAN,
            var: f64::NAN,
            var_pop: f64::NAN,
            median: f64::NAN,
            q1: f64::NAN,
            q3: f64::NAN,
            iqr: f64::NAN,
            min: f64::NAN,
            max: f64::NAN,
            skewness: f64::NAN,
            kurtosis: f64::NAN,
        };
    }

    let mean_v = mean_f64(&clean);
    let var_pop_v = var_two_pass(&clean, mean_v, 0);
    let std_pop_v = var_pop_v.sqrt();
    let (var_v, std_v) = if n > ddof {
        let vv = var_two_pass(&clean, mean_v, ddof);
        (vv, vv.sqrt())
    } else {
        (f64::NAN, f64::NAN)
    };

    clean.sort_by(cmp_f64_total);
    let q1_v = quantile_sorted_linear(&clean, 0.25);
    let med_v = quantile_sorted_linear(&clean, 0.5);
    let q3_v = quantile_sorted_linear(&clean, 0.75);
    let iqr_v = q3_v - q1_v;
    let min_v = clean[0];
    let max_v = clean[n - 1];

    let (skew_v, kurt_v) = if n >= 3 && std_pop_v > 0.0 {
        let mut s3 = 0.0;
        let mut s4 = 0.0;
        let inv = 1.0 / std_pop_v;
        for &v in &clean {
            let z = (v - mean_v) * inv;
            let z2 = z * z;
            s3 += z2 * z;
            s4 += z2 * z2;
        }
        let nf = n as f64;
        (s3 / nf, s4 / nf - 3.0)
    } else {
        (f64::NAN, f64::NAN)
    };

    DescriptiveStats {
        n,
        n_missing,
        mean: mean_v,
        std: std_v,
        std_pop: std_pop_v,
        var: var_v,
        var_pop: var_pop_v,
        median: med_v,
        q1: q1_v,
        q3: q3_v,
        iqr: iqr_v,
        min: min_v,
        max: max_v,
        skewness: skew_v,
        kurtosis: kurt_v,
    }
}

pub fn quantiles(values: &[f64], probs: &[f64]) -> Vec<f64> {
    let (mut clean, _) = finite_1d(values);
    if clean.is_empty() {
        return vec![f64::NAN; probs.len()];
    }
    clean.sort_by(cmp_f64_total);
    probs
        .iter()
        .map(|&p| quantile_sorted_linear(&clean, p))
        .collect()
}

pub fn group_summary(values: &[f64], group_codes: &[i64], n_groups: usize) -> GroupSummary {
    let g = n_groups;
    let mut counts = vec![0i64; g];
    let mut means = vec![f64::NAN; g];
    let mut stds = vec![f64::NAN; g];
    let mut ses = vec![f64::NAN; g];
    let mut mins = vec![f64::NAN; g];
    let mut maxs = vec![f64::NAN; g];
    let mut medians = vec![f64::NAN; g];
    let mut q1s = vec![f64::NAN; g];
    let mut q3s = vec![f64::NAN; g];

    if g == 0 || values.is_empty() {
        return GroupSummary {
            count: counts,
            mean: means,
            std: stds,
            se: ses,
            min: mins,
            max: maxs,
            median: medians,
            q1: q1s,
            q3: q3s,
        };
    }

    let n = values.len().min(group_codes.len());
    let mut sums = vec![0.0f64; g];
    let mut buckets: Vec<Vec<f64>> = vec![Vec::new(); g];

    for i in 0..n {
        let v = values[i];
        let c = group_codes[i];
        if v.is_finite() && c >= 0 && (c as usize) < g {
            let gi = c as usize;
            counts[gi] += 1;
            sums[gi] += v;
            buckets[gi].push(v);
        }
    }

    for gi in 0..g {
        let cnt = counts[gi];
        if cnt == 0 {
            continue;
        }
        let m = sums[gi] / (cnt as f64);
        means[gi] = m;
        let sl = &mut buckets[gi];
        if cnt > 1 {
            let var = var_two_pass(sl, m, 1);
            let sd = var.sqrt();
            stds[gi] = sd;
            ses[gi] = sd / (cnt as f64).sqrt();
        }
        sl.sort_by(cmp_f64_total);
        mins[gi] = sl[0];
        maxs[gi] = sl[sl.len() - 1];
        q1s[gi] = quantile_sorted_linear(sl, 0.25);
        medians[gi] = quantile_sorted_linear(sl, 0.5);
        q3s[gi] = quantile_sorted_linear(sl, 0.75);
    }

    GroupSummary {
        count: counts,
        mean: means,
        std: stds,
        se: ses,
        min: mins,
        max: maxs,
        median: medians,
        q1: q1s,
        q3: q3s,
    }
}

pub fn ols_linear(x: &[f64], y: &[f64], n_eval: usize) -> OlsResult {
    let (xc, yc) = finite_xy(x, y);
    let n = xc.len();
    if n < 2 {
        return OlsResult {
            slope: f64::NAN,
            intercept: f64::NAN,
            r_squared: f64::NAN,
            r: f64::NAN,
            std_err: f64::NAN,
            n,
            x_line: Vec::new(),
            y_line: Vec::new(),
            ci_low: Vec::new(),
            ci_high: Vec::new(),
        };
    }

    let xm = mean_f64(&xc);
    let ym = mean_f64(&yc);
    let mut ssx = 0.0;
    let mut ssy = 0.0;
    let mut sxy = 0.0;
    for i in 0..n {
        let dx = xc[i] - xm;
        let dy = yc[i] - ym;
        ssx += dx * dx;
        ssy += dy * dy;
        sxy += dx * dy;
    }

    if ssx <= 1e-15 {
        return OlsResult {
            slope: f64::NAN,
            intercept: ym,
            r_squared: f64::NAN,
            r: f64::NAN,
            std_err: f64::NAN,
            n,
            x_line: Vec::new(),
            y_line: Vec::new(),
            ci_low: Vec::new(),
            ci_high: Vec::new(),
        };
    }

    let slope = sxy / ssx;
    let intercept = ym - slope * xm;
    let (r, r2) = if ssy <= 1e-15 {
        let all_close = (0..n).all(|i| {
            let b = slope * xc[i] + intercept;
            (yc[i] - b).abs() <= 1e-8 + 1e-5 * b.abs()
        });
        (0.0, if all_close { 1.0 } else { 0.0 })
    } else {
        let rv = (sxy / (ssx * ssy).sqrt()).clamp(-1.0, 1.0);
        (rv, rv * rv)
    };

    let s_err = if n > 2 {
        let sse: f64 = (0..n)
            .map(|i| {
                let res = yc[i] - (slope * xc[i] + intercept);
                res * res
            })
            .sum();
        (sse / ((n - 2) as f64)).sqrt()
    } else {
        0.0
    };

    let mut xmin = xc[0];
    let mut xmax = xc[0];
    for &v in &xc[1..] {
        if v < xmin {
            xmin = v;
        }
        if v > xmax {
            xmax = v;
        }
    }

    let ne = n_eval.max(2);
    let x_line = linspace(xmin, xmax, ne);
    let t_crit = if n >= 30 {
        1.96
    } else {
        2.0 + 4.0 / ((n.saturating_sub(2)).max(1) as f64)
    };
    let inv_n = 1.0 / (n as f64);

    let mut y_line = Vec::with_capacity(ne);
    let mut ci_low = Vec::with_capacity(ne);
    let mut ci_high = Vec::with_capacity(ne);
    for &xv in &x_line {
        let yv = slope * xv + intercept;
        let dx = xv - xm;
        let se_fit = s_err * (inv_n + (dx * dx) / ssx).sqrt();
        y_line.push(yv);
        ci_low.push(yv - t_crit * se_fit);
        ci_high.push(yv + t_crit * se_fit);
    }

    OlsResult {
        slope,
        intercept,
        r_squared: r2,
        r,
        std_err: s_err,
        n,
        x_line,
        y_line,
        ci_low,
        ci_high,
    }
}

pub fn moving_average(y: &[f64], window: usize) -> Vec<f64> {
    let n = y.len();
    if n == 0 {
        return Vec::new();
    }
    let w = window.max(1);
    if w == 1 {
        return y.to_vec();
    }

    let mut out = vec![f64::NAN; n];
    let mut any_fin = false;
    let mut csum = vec![0.0f64; n + 1];
    let mut ccnt = vec![0i64; n + 1];
    for i in 0..n {
        if y[i].is_finite() {
            any_fin = true;
            csum[i + 1] = csum[i] + y[i];
            ccnt[i + 1] = ccnt[i] + 1;
        } else {
            csum[i + 1] = csum[i];
            ccnt[i + 1] = ccnt[i];
        }
    }
    if !any_fin {
        return out;
    }

    let half = w / 2;
    let right_ext = w - half;
    for (i, slot) in out.iter_mut().enumerate() {
        let lo = i.saturating_sub(half);
        let hi = (i + right_ext).min(n);
        let cnt = ccnt[hi] - ccnt[lo];
        if cnt > 0 {
            *slot = (csum[hi] - csum[lo]) / (cnt as f64);
        }
    }
    out
}

pub fn exponential_smoothing(y: &[f64], alpha: f64) -> Vec<f64> {
    let n = y.len();
    if n == 0 {
        return Vec::new();
    }
    let a = alpha.clamp(1e-6, 1.0);
    let oma = 1.0 - a;
    let mut out = vec![f64::NAN; n];
    let mut state: Option<f64> = None;
    for i in 0..n {
        let v = y[i];
        if v.is_finite() {
            state = Some(match state {
                None => v,
                Some(s) => a * v + oma * s,
            });
        }
        if let Some(s) = state {
            out[i] = s;
        }
    }
    out
}

pub fn kernel_smooth(
    x: &[f64],
    y: &[f64],
    bandwidth: Option<f64>,
    n_eval: usize,
) -> (Vec<f64>, Vec<f64>) {
    let (mut xc, mut yc) = finite_xy(x, y);
    let n = xc.len();
    if n == 0 {
        return (Vec::new(), Vec::new());
    }
    if n == 1 {
        return (xc, yc);
    }

    let mut xmin = xc[0];
    let mut xmax = xc[0];
    for &v in &xc[1..] {
        if v < xmin {
            xmin = v;
        }
        if v > xmax {
            xmax = v;
        }
    }
    if xmax <= xmin {
        return (vec![xmin], vec![mean_f64(&yc)]);
    }

    let bw = match bandwidth {
        Some(b) if b > 0.0 => b,
        _ => {
            let xm = mean_f64(&xc);
            let std_x = var_two_pass(&xc, xm, 0).sqrt();
            if std_x > 0.0 {
                (1.06 * std_x * (n as f64).powf(-0.2)).max(1e-9)
            } else {
                ((xmax - xmin) * 0.1).max(1e-9)
            }
        }
    };

    let y_mean_all = mean_f64(&yc);
    let weights_base: Vec<f64>;
    if n > 4000 {
        let edges = linspace(xmin, xmax, 1025);
        let mut cnt = vec![0usize; 1024];
        let mut ysum = vec![0.0f64; 1024];
        for i in 0..n {
            let pos = searchsorted_right(&edges, xc[i]).saturating_sub(1).min(1023);
            cnt[pos] += 1;
            ysum[pos] += yc[i];
        }
        let mut nx = Vec::with_capacity(1024);
        let mut ny = Vec::with_capacity(1024);
        let mut nw = Vec::with_capacity(1024);
        for b in 0..1024 {
            if cnt[b] > 0 {
                nx.push(0.5 * (edges[b] + edges[b + 1]));
                ny.push(ysum[b] / (cnt[b] as f64));
                nw.push(cnt[b] as f64);
            }
        }
        xc = nx;
        yc = ny;
        weights_base = nw;
    } else {
        weights_base = vec![1.0; n];
    }

    let ne = n_eval.max(2);
    let x_eval = linspace(xmin, xmax, ne);
    let mut y_eval = Vec::with_capacity(ne);
    let inv_bw = 1.0 / bw;
    for &xe in &x_eval {
        let mut w_sum = 0.0;
        let mut wy_sum = 0.0;
        for i in 0..xc.len() {
            let d = (xe - xc[i]) * inv_bw;
            let w = (-0.5 * d * d).exp() * weights_base[i];
            w_sum += w;
            wy_sum += w * yc[i];
        }
        y_eval.push(if w_sum > 1e-15 {
            wy_sum / w_sum
        } else {
            y_mean_all
        });
    }
    (x_eval, y_eval)
}

pub fn loess_smooth(
    x: &[f64],
    y: &[f64],
    frac: f64,
    n_eval: usize,
    robust_iters: usize,
) -> (Vec<f64>, Vec<f64>) {
    let (xc, yc) = finite_xy(x, y);
    let mut n = xc.len();
    if n < 3 {
        if n == 0 {
            return (Vec::new(), Vec::new());
        }
        let mut idx: Vec<usize> = (0..n).collect();
        idx.sort_by(|&a, &b| cmp_f64_total(&xc[a], &xc[b]));
        return (
            idx.iter().map(|&i| xc[i]).collect(),
            idx.iter().map(|&i| yc[i]).collect(),
        );
    }

    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| cmp_f64_total(&xc[a], &xc[b]));
    let mut xs: Vec<f64> = order.iter().map(|&i| xc[i]).collect();
    let mut ys: Vec<f64> = order.iter().map(|&i| yc[i]).collect();

    if n > 3000 {
        let mut sx = Vec::with_capacity(3000);
        let mut sy = Vec::with_capacity(3000);
        let step = ((n - 1) as f64) / 2999.0;
        for i in 0..3000 {
            let pick = ((i as f64) * step) as usize;
            let p = pick.min(n - 1);
            sx.push(xs[p]);
            sy.push(ys[p]);
        }
        xs = sx;
        ys = sy;
        n = 3000;
    }

    let xmin = xs[0];
    let xmax = xs[n - 1];
    if xmax <= xmin {
        return (vec![xmin], vec![mean_f64(&ys)]);
    }

    let frac_c = frac.clamp(0.05, 1.0);
    let k = ((frac_c * (n as f64)).ceil() as usize).clamp(3, n);
    let x_eval = linspace(xmin, xmax, n_eval.max(2));

    let fit_at = |targets: &[f64], rob_w: &[f64]| -> Vec<f64> {
        let mut out = Vec::with_capacity(targets.len());
        let mut left = 0usize;
        let mut right = k - 1;
        for &x0 in targets {
            while right + 1 < n && (xs[right + 1] - x0) < (x0 - xs[left]) {
                left += 1;
                right += 1;
            }
            while left > 0 && (x0 - xs[left - 1]) < (xs[right] - x0) {
                left -= 1;
                right -= 1;
            }
            let d_left = (xs[left] - x0).abs();
            let d_right = (xs[right] - x0).abs();
            let h = d_left.max(d_right).max(1e-12);
            let inv_h = 1.0 / h;

            let mut s0 = 0.0;
            let mut s1 = 0.0;
            let mut s2 = 0.0;
            let mut sy0 = 0.0;
            let mut sy1 = 0.0;
            let mut y_sum_raw = 0.0;

            for i in left..=right {
                let dx = xs[i] - x0;
                let yv = ys[i];
                y_sum_raw += yv;
                let u = (dx.abs() * inv_h).clamp(0.0, 1.0);
                let t = 1.0 - u * u * u;
                let w = t * t * t * rob_w[i];
                let wdx = w * dx;
                s0 += w;
                s1 += wdx;
                s2 += wdx * dx;
                sy0 += w * yv;
                sy1 += wdx * yv;
            }

            if s0 <= 1e-15 {
                out.push(y_sum_raw / (k as f64));
            } else {
                let det = s0 * s2 - s1 * s1;
                if det.abs() <= 1e-15 {
                    out.push(sy0 / s0);
                } else {
                    out.push((s2 * sy0 - s1 * sy1) / det);
                }
            }
        }
        out
    };

    let mut rob_weights = vec![1.0f64; n];
    let mut resid = vec![0.0f64; n];
    for _ in 0..robust_iters {
        let y_fit = fit_at(&xs, &rob_weights);
        for i in 0..n {
            resid[i] = (ys[i] - y_fit[i]).abs();
        }
        let mad = median_copy(&resid);
        if mad <= 1e-12 {
            break;
        }
        let inv_6mad = 1.0 / (6.0 * mad);
        for i in 0..n {
            let ur = (resid[i] * inv_6mad).clamp(0.0, 1.0);
            let t = 1.0 - ur * ur;
            rob_weights[i] = t * t;
        }
    }

    let y_eval = fit_at(&x_eval, &rob_weights);
    (x_eval, y_eval)
}

pub fn cubic_spline_smooth(
    x: &[f64],
    y: &[f64],
    n_knots: usize,
    n_eval: usize,
) -> (Vec<f64>, Vec<f64>) {
    let (xc, yc) = finite_xy(x, y);
    let n = xc.len();
    if n < 4 {
        return kernel_smooth(&xc, &yc, None, n_eval);
    }

    let mut order: Vec<usize> = (0..n).collect();
    order.sort_by(|&a, &b| cmp_f64_total(&xc[a], &xc[b]));
    let xs: Vec<f64> = order.iter().map(|&i| xc[i]).collect();
    let ys: Vec<f64> = order.iter().map(|&i| yc[i]).collect();
    if xs[n - 1] <= xs[0] {
        return (vec![xs[0]], vec![mean_f64(&ys)]);
    }

    let k = n_knots.min(n / 2).max(4);
    let probs = linspace(0.0, 1.0, k + 1);
    let mut edges: Vec<f64> = probs
        .iter()
        .map(|&p| quantile_sorted_linear(&xs, p))
        .collect();
    edges.sort_by(cmp_f64_total);
    edges.dedup();
    if edges.len() < 4 {
        let res = ols_linear(&xs, &ys, n_eval);
        return (res.x_line, res.y_line);
    }

    let mut xk = Vec::with_capacity(edges.len() + 1);
    let mut yk = Vec::with_capacity(edges.len() + 1);
    let n_bins = edges.len() - 1;
    for i in 0..n_bins {
        let lo = edges[i];
        let hi = edges[i + 1];
        let mut sx = 0.0;
        let mut sy = 0.0;
        let mut c = 0usize;
        for j in 0..n {
            let in_bin = if i == n_bins - 1 {
                xs[j] >= lo && xs[j] <= hi
            } else {
                xs[j] >= lo && xs[j] < hi
            };
            if in_bin {
                sx += xs[j];
                sy += ys[j];
                c += 1;
            }
        }
        if c > 0 {
            let cf = c as f64;
            xk.push(sx / cf);
            yk.push(sy / cf);
        }
    }
    if xk.len() < 4 {
        let res = ols_linear(&xs, &ys, n_eval);
        return (res.x_line, res.y_line);
    }

    // Anchor exact endpoints matching regression.py
    if xk[0] > xs[0] + 1e-12 {
        let thresh = xs[0] + 1e-12;
        let mut sy = 0.0;
        let mut c = 0usize;
        for j in 0..n {
            if xs[j] <= thresh {
                sy += ys[j];
                c += 1;
            }
        }
        xk.insert(0, xs[0]);
        yk.insert(0, sy / (c as f64));
    }
    if xk[xk.len() - 1] < xs[n - 1] - 1e-12 {
        let thresh = xs[n - 1] - 1e-12;
        let mut sy = 0.0;
        let mut c = 0usize;
        for j in 0..n {
            if xs[j] >= thresh {
                sy += ys[j];
                c += 1;
            }
        }
        xk.push(xs[n - 1]);
        yk.push(sy / (c as f64));
    }

    let mk = xk.len();
    let mut h = Vec::with_capacity(mk - 1);
    for i in 0..mk - 1 {
        h.push((xk[i + 1] - xk[i]).max(1e-12));
    }

    // Tridiagonal Thomas algorithm for natural cubic spline second derivatives M
    let mut diag = vec![0.0f64; mk];
    let mut sub = vec![0.0f64; mk];
    let mut sup = vec![0.0f64; mk];
    let mut rhs = vec![0.0f64; mk];
    diag[0] = 1.0;
    diag[mk - 1] = 1.0;
    for i in 1..mk - 1 {
        sub[i] = h[i - 1];
        diag[i] = 2.0 * (h[i - 1] + h[i]);
        sup[i] = h[i];
        rhs[i] = 6.0 * ((yk[i + 1] - yk[i]) / h[i] - (yk[i] - yk[i - 1]) / h[i - 1]);
    }
    for i in 1..mk {
        let w = sub[i] / diag[i - 1];
        diag[i] -= w * sup[i - 1];
        rhs[i] -= w * rhs[i - 1];
    }
    let mut m_vec = vec![0.0f64; mk];
    m_vec[mk - 1] = rhs[mk - 1] / diag[mk - 1];
    for i in (0..mk - 1).rev() {
        m_vec[i] = (rhs[i] - sup[i] * m_vec[i + 1]) / diag[i];
    }

    let ne = n_eval.max(2);
    let x_eval = linspace(xk[0], xk[mk - 1], ne);
    let mut y_eval = Vec::with_capacity(ne);
    for &xe in &x_eval {
        let idx = searchsorted_right(&xk, xe).saturating_sub(1).min(mk - 2);
        let hi = h[idx];
        let dx0 = xe - xk[idx];
        let dx1 = xk[idx + 1] - xe;
        let val = m_vec[idx] * (dx1 * dx1 * dx1) / (6.0 * hi)
            + m_vec[idx + 1] * (dx0 * dx0 * dx0) / (6.0 * hi)
            + (yk[idx] / hi - m_vec[idx] * hi / 6.0) * dx1
            + (yk[idx + 1] / hi - m_vec[idx + 1] * hi / 6.0) * dx0;
        y_eval.push(val);
    }
    (x_eval, y_eval)
}

pub fn histogram_counts(clean: &[f64], edges: &[f64]) -> Vec<i64> {
    let n_bins = edges.len().saturating_sub(1);
    let mut counts = vec![0i64; n_bins];
    if n_bins == 0 {
        return counts;
    }
    let lo = edges[0];
    let hi = edges[n_bins];
    for &v in clean {
        if v < lo || v > hi {
            continue;
        }
        let pos = if v == hi {
            n_bins - 1
        } else {
            searchsorted_right(edges, v)
                .saturating_sub(1)
                .min(n_bins - 1)
        };
        counts[pos] += 1;
    }
    counts
}

pub fn histogram_bins(values: &[f64], rule: HistRule) -> (Vec<i64>, Vec<f64>) {
    let (mut clean, _) = finite_1d(values);
    if clean.is_empty() {
        return (vec![0], vec![0.0, 1.0]);
    }
    clean.sort_by(cmp_f64_total);
    let vmin = clean[0];
    let vmax = clean[clean.len() - 1];
    if vmax <= vmin {
        return (vec![clean.len() as i64], vec![vmin - 0.5, vmax + 0.5]);
    }

    let n = clean.len();
    let nf = n as f64;
    let n_bins = match rule {
        HistRule::Fixed(k) => k.max(1),
        HistRule::Fd => {
            let q1 = quantile_sorted_linear(&clean, 0.25);
            let q3 = quantile_sorted_linear(&clean, 0.75);
            let bw = 2.0 * (q3 - q1) * nf.powf(-1.0 / 3.0);
            let raw = if bw > 1e-12 {
                ((vmax - vmin) / bw).ceil() as usize
            } else {
                (nf.log2() + 1.0).ceil() as usize
            };
            raw.clamp(1, 200)
        }
        HistRule::Scott => {
            let m = mean_f64(&clean);
            let sd = var_two_pass(&clean, m, 0).sqrt();
            let bw = 3.49 * sd * nf.powf(-1.0 / 3.0);
            let raw = if bw > 1e-12 {
                ((vmax - vmin) / bw).ceil() as usize
            } else {
                (nf.log2() + 1.0).ceil() as usize
            };
            raw.clamp(1, 200)
        }
        HistRule::Sturges => ((nf.log2() + 1.0).ceil() as usize).clamp(1, 200),
        HistRule::Auto => {
            let q1 = quantile_sorted_linear(&clean, 0.25);
            let q3 = quantile_sorted_linear(&clean, 0.75);
            let fd_bw = 2.0 * (q3 - q1) * nf.powf(-1.0 / 3.0);
            let st_bw = (vmax - vmin) / (nf.log2() + 1.0);
            let bw = if fd_bw > 0.0 { fd_bw.min(st_bw) } else { st_bw };
            let raw = if bw > 0.0 {
                ((vmax - vmin) / bw).ceil() as usize
            } else {
                1
            };
            raw.clamp(1, 1000)
        }
    };

    let edges = linspace(vmin, vmax, n_bins + 1);
    let counts = histogram_counts(&clean, &edges);
    (counts, edges)
}

pub fn kde_1d(
    values: &[f64],
    n_eval: usize,
    bandwidth: Option<f64>,
    rule: &str,
) -> (Vec<f64>, Vec<f64>) {
    let (mut clean, _) = finite_1d(values);
    let n = clean.len();
    if n == 0 {
        return (Vec::new(), Vec::new());
    }
    clean.sort_by(cmp_f64_total);
    let vmin = clean[0];
    let vmax = clean[n - 1];
    let m = mean_f64(&clean);
    let sd = var_two_pass(&clean, m, 0).sqrt();
    let inv_sqrt2pi = 1.0 / (2.0 * std::f64::consts::PI).sqrt();
    let ne = n_eval.max(16);

    if sd <= 1e-12 || vmax <= vmin {
        let x_grid = linspace(vmin - 1.0, vmax + 1.0, ne);
        let bw = 0.25;
        let norm = inv_sqrt2pi / bw;
        let density = x_grid
            .iter()
            .map(|&xg| {
                let d = (xg - vmin) / bw;
                (-0.5 * d * d).exp() * norm
            })
            .collect();
        return (x_grid, density);
    }

    let bw = match bandwidth {
        Some(b) if b > 0.0 => b,
        _ => {
            let q1 = quantile_sorted_linear(&clean, 0.25);
            let q3 = quantile_sorted_linear(&clean, 0.75);
            let iqr_scale = (q3 - q1) / 1.349;
            let scale = if iqr_scale > 1e-12 {
                sd.min(iqr_scale)
            } else {
                sd
            };
            let coeff = if rule.eq_ignore_ascii_case("scott") {
                1.059
            } else {
                0.9
            };
            (coeff * scale * (n as f64).powf(-0.2)).max(1e-9)
        }
    };

    let pad = 3.0 * bw;
    let x_grid = linspace(vmin - pad, vmax + pad, ne);
    let inv_bw = 1.0 / bw;
    let norm = inv_sqrt2pi * inv_bw;

    if n <= 4096 {
        let inv_n = 1.0 / (n as f64);
        let mut density = Vec::with_capacity(ne);
        for &xg in &x_grid {
            let mut acc = 0.0;
            for &cv in &clean {
                let d = (xg - cv) * inv_bw;
                acc += (-0.5 * d * d).exp();
            }
            density.push(acc * inv_n * norm);
        }
        return (x_grid, density);
    }

    let dx = x_grid[1] - x_grid[0];
    let edges = linspace(x_grid[0] - 0.5 * dx, x_grid[ne - 1] + 0.5 * dx, ne + 1);
    let counts = histogram_counts(&clean, &edges);
    let inv_n = 1.0 / (n as f64);
    let weights: Vec<f64> = counts.iter().map(|&c| (c as f64) * inv_n).collect();
    let mut density = vec![0.0f64; ne];
    for i in 0..ne {
        let xi = x_grid[i];
        let mut acc = 0.0;
        for j in 0..ne {
            let d = (xi - x_grid[j]) * inv_bw;
            acc += (-0.5 * d * d).exp() * weights[j];
        }
        density[i] = acc * norm;
    }
    (x_grid, density)
}

pub fn kde_2d(
    x: &[f64],
    y: &[f64],
    grid_size: usize,
    bandwidth: Option<(f64, f64)>,
) -> (Vec<f64>, Vec<f64>, Vec<f64>) {
    let (xv, yv) = finite_xy(x, y);
    if xv.is_empty() {
        let gs = grid_size.max(4);
        let g = linspace(0.0, 1.0, gs);
        return (g.clone(), g, vec![0.0; gs * gs]);
    }

    let gs = grid_size.max(8);
    let mut xmin = xv[0];
    let mut xmax = xv[0];
    let mut ymin = yv[0];
    let mut ymax = yv[0];
    for i in 1..xv.len() {
        xmin = xmin.min(xv[i]);
        xmax = xmax.max(xv[i]);
        ymin = ymin.min(yv[i]);
        ymax = ymax.max(yv[i]);
    }
    if xmax <= xmin {
        xmin -= 0.5;
        xmax += 0.5;
    }
    if ymax <= ymin {
        ymin -= 0.5;
        ymax += 0.5;
    }

    let (hx, hy) = match bandwidth {
        Some((bx, by)) => (bx.max(1e-9), by.max(1e-9)),
        None => {
            let neff = xv.len() as f64;
            let sx = var_two_pass(&xv, mean_f64(&xv), 0).sqrt().max(1e-9);
            let sy = var_two_pass(&yv, mean_f64(&yv), 0).sqrt().max(1e-9);
            let f = neff.powf(-1.0 / 6.0);
            (sx * f, sy * f)
        }
    };

    let gx = linspace(xmin, xmax, gs);
    let gy = linspace(ymin, ymax, gs);
    let dx = (xmax - xmin) / ((gs - 1).max(1) as f64);
    let dy = (ymax - ymin) / ((gs - 1).max(1) as f64);
    let x_edges = linspace(xmin - 0.5 * dx, xmax + 0.5 * dx, gs + 1);
    let y_edges = linspace(ymin - 0.5 * dy, ymax + 0.5 * dy, gs + 1);

    let mut p = vec![0.0f64; gs * gs];
    let inv_n = 1.0 / (xv.len() as f64);
    let x_lo = x_edges[0];
    let x_hi = x_edges[gs];
    let y_lo = y_edges[0];
    let y_hi = y_edges[gs];
    for i in 0..xv.len() {
        let px = xv[i];
        let py = yv[i];
        if px < x_lo || px > x_hi || py < y_lo || py > y_hi {
            continue;
        }
        let ix = if px == x_hi {
            gs - 1
        } else {
            searchsorted_right(&x_edges, px)
                .saturating_sub(1)
                .min(gs - 1)
        };
        let iy = if py == y_hi {
            gs - 1
        } else {
            searchsorted_right(&y_edges, py)
                .saturating_sub(1)
                .min(gs - 1)
        };
        p[iy * gs + ix] += inv_n;
    }

    let inv_sqrt2pi = 1.0 / (2.0 * std::f64::consts::PI).sqrt();
    let nx = inv_sqrt2pi / hx;
    let ny = inv_sqrt2pi / hy;
    let mut kx = vec![0.0f64; gs * gs];
    let mut ky = vec![0.0f64; gs * gs];
    for i in 0..gs {
        for j in 0..gs {
            let dxk = (gx[i] - gx[j]) / hx;
            let dyk = (gy[i] - gy[j]) / hy;
            kx[i * gs + j] = (-0.5 * dxk * dxk).exp() * nx;
            ky[i * gs + j] = (-0.5 * dyk * dyk).exp() * ny;
        }
    }

    // Z = Ky @ P @ Kx.T (row-major gs x gs)
    let mut tmp = vec![0.0f64; gs * gs];
    for r in 0..gs {
        for k in 0..gs {
            let p_rk = p[r * gs + k];
            if p_rk == 0.0 {
                continue;
            }
            for c in 0..gs {
                tmp[r * gs + c] += p_rk * kx[c * gs + k];
            }
        }
    }
    let mut z = vec![0.0f64; gs * gs];
    for r in 0..gs {
        for k in 0..gs {
            let ky_rk = ky[r * gs + k];
            for c in 0..gs {
                z[r * gs + c] += ky_rk * tmp[k * gs + c];
            }
        }
    }
    (gx, gy, z)
}

pub fn empirical_cdf(values: &[f64]) -> (Vec<f64>, Vec<f64>) {
    let (mut xs, _) = finite_1d(values);
    if xs.is_empty() {
        return (Vec::new(), Vec::new());
    }
    xs.sort_by(cmp_f64_total);
    let nf = xs.len() as f64;
    let ys: Vec<f64> = (1..=xs.len()).map(|i| (i as f64) / nf).collect();
    (xs, ys)
}

const SPC_A2: [f64; 24] = [
    1.880, 1.023, 0.729, 0.577, 0.483, 0.419, 0.373, 0.337, 0.308, 0.285, 0.266, 0.249, 0.235,
    0.223, 0.212, 0.203, 0.194, 0.187, 0.180, 0.173, 0.167, 0.162, 0.157, 0.153,
];
const SPC_D3: [f64; 24] = [
    0.0, 0.0, 0.0, 0.0, 0.0, 0.076, 0.136, 0.184, 0.223, 0.256, 0.283, 0.307, 0.328, 0.347, 0.363,
    0.378, 0.391, 0.403, 0.415, 0.425, 0.434, 0.443, 0.451, 0.459,
];
const SPC_D4: [f64; 24] = [
    3.267, 2.574, 2.282, 2.114, 2.004, 1.924, 1.864, 1.816, 1.777, 1.744, 1.717, 1.693, 1.672,
    1.653, 1.637, 1.622, 1.608, 1.597, 1.585, 1.575, 1.566, 1.557, 1.548, 1.541,
];
const SPC_D2: [f64; 24] = [
    1.128, 1.693, 2.059, 2.326, 2.534, 2.704, 2.847, 2.970, 3.078, 3.173, 3.258, 3.336, 3.407,
    3.472, 3.532, 3.588, 3.640, 3.689, 3.735, 3.778, 3.819, 3.858, 3.895, 3.931,
];

pub fn get_spc_constants(n: usize) -> (f64, f64, f64, f64) {
    let nc = n.max(2);
    if nc <= 25 {
        let i = nc - 2;
        return (SPC_A2[i], SPC_D3[i], SPC_D4[i], SPC_D2[i]);
    }
    let nf = nc as f64;
    let d2 = 2.0 * (2.0 * nf.ln()).sqrt();
    let d3 = 0.85;
    let a2 = 3.0 / (d2 * nf.sqrt());
    let d3_lim = (1.0 - 3.0 * d3 / d2).max(0.0);
    let d4_lim = 1.0 + 3.0 * d3 / d2;
    (a2, d3_lim, d4_lim, d2)
}

fn empty_xbar_r() -> XbarRResult {
    XbarRResult {
        subgroup_labels: Vec::new(),
        xbar: Vec::new(),
        ranges: Vec::new(),
        stds: Vec::new(),
        counts: Vec::new(),
        xbar_cl: f64::NAN,
        xbar_ucl: f64::NAN,
        xbar_lcl: f64::NAN,
        r_cl: f64::NAN,
        r_ucl: f64::NAN,
        r_lcl: f64::NAN,
        xbar_ooc: Vec::new(),
        r_ooc: Vec::new(),
        effective_n: 0,
    }
}

fn finalize_xbar_r(
    sg_labels: Vec<String>,
    xbars: Vec<f64>,
    ranges: Vec<f64>,
    stds: Vec<f64>,
    counts: Vec<i64>,
) -> XbarRResult {
    if sg_labels.is_empty() {
        return empty_xbar_r();
    }
    let counts_f: Vec<f64> = counts.iter().map(|&c| c as f64).collect();
    let eff_n = (median_copy(&counts_f) as i64).max(2) as usize;
    let (a2, d3, d4, _) = get_spc_constants(eff_n);

    let xbar_cl = mean_f64(&xbars);
    let r_cl = mean_f64(&ranges);
    let xbar_ucl = xbar_cl + a2 * r_cl;
    let xbar_lcl = xbar_cl - a2 * r_cl;
    let r_ucl = d4 * r_cl;
    let r_lcl = d3 * r_cl;
    let xbar_ooc = xbars
        .iter()
        .map(|&v| v > xbar_ucl || v < xbar_lcl)
        .collect();
    let r_ooc = ranges.iter().map(|&v| v > r_ucl || v < r_lcl).collect();

    XbarRResult {
        subgroup_labels: sg_labels,
        xbar: xbars,
        ranges,
        stds,
        counts,
        xbar_cl,
        xbar_ucl,
        xbar_lcl,
        r_cl,
        r_ucl,
        r_lcl,
        xbar_ooc,
        r_ooc,
        effective_n: eff_n,
    }
}

pub fn xbar_r_chart_fixed(values: &[f64], subgroup_size: usize) -> XbarRResult {
    let (clean, _) = finite_1d(values);
    if clean.is_empty() {
        return empty_xbar_r();
    }
    let sg = subgroup_size.max(2);
    let n_groups = clean.len().div_ceil(sg);
    let mut labels = Vec::with_capacity(n_groups);
    let mut xbars = Vec::with_capacity(n_groups);
    let mut ranges = Vec::with_capacity(n_groups);
    let mut stds = Vec::with_capacity(n_groups);
    let mut counts = Vec::with_capacity(n_groups);

    for (gi, chunk) in clean.chunks(sg).enumerate() {
        labels.push(format!("G{}", gi + 1));
        let m = mean_f64(chunk);
        let mut mn = chunk[0];
        let mut mx = chunk[0];
        for &v in &chunk[1..] {
            mn = mn.min(v);
            mx = mx.max(v);
        }
        xbars.push(m);
        ranges.push(mx - mn);
        stds.push(if chunk.len() > 1 {
            var_two_pass(chunk, m, 1).sqrt()
        } else {
            0.0
        });
        counts.push(chunk.len() as i64);
    }

    finalize_xbar_r(labels, xbars, ranges, stds, counts)
}

pub fn xbar_r_chart_grouped(values: &[f64], subgroups: &[&str]) -> XbarRResult {
    let n = values.len().min(subgroups.len());
    if n == 0 {
        return empty_xbar_r();
    }
    let mut groups: IndexMap<&str, Vec<f64>> = IndexMap::new();
    for i in 0..n {
        let v = values[i];
        if v.is_finite() {
            groups.entry(subgroups[i]).or_default().push(v);
        }
    }
    if groups.is_empty() {
        return empty_xbar_r();
    }

    let ng = groups.len();
    let mut labels = Vec::with_capacity(ng);
    let mut xbars = Vec::with_capacity(ng);
    let mut ranges = Vec::with_capacity(ng);
    let mut stds = Vec::with_capacity(ng);
    let mut counts = Vec::with_capacity(ng);

    for (k, sl) in groups {
        labels.push(k.to_string());
        let m = mean_f64(&sl);
        let mut mn = sl[0];
        let mut mx = sl[0];
        for &v in &sl[1..] {
            mn = mn.min(v);
            mx = mx.max(v);
        }
        xbars.push(m);
        ranges.push(mx - mn);
        stds.push(if sl.len() > 1 {
            var_two_pass(&sl, m, 1).sqrt()
        } else {
            0.0
        });
        counts.push(sl.len() as i64);
    }

    finalize_xbar_r(labels, xbars, ranges, stds, counts)
}

pub fn imr_chart(values: &[f64]) -> ImrResult {
    let (vals, _) = finite_1d(values);
    let n = vals.len();
    if n == 0 {
        return ImrResult {
            individuals: Vec::new(),
            moving_ranges: Vec::new(),
            i_cl: f64::NAN,
            i_ucl: f64::NAN,
            i_lcl: f64::NAN,
            mr_cl: f64::NAN,
            mr_ucl: f64::NAN,
            mr_lcl: f64::NAN,
            i_ooc: Vec::new(),
            mr_ooc: Vec::new(),
        };
    }
    if n == 1 {
        let v0 = vals[0];
        return ImrResult {
            individuals: vals,
            moving_ranges: Vec::new(),
            i_cl: v0,
            i_ucl: v0,
            i_lcl: v0,
            mr_cl: 0.0,
            mr_ucl: 0.0,
            mr_lcl: 0.0,
            i_ooc: vec![false],
            mr_ooc: Vec::new(),
        };
    }

    let mut mr = Vec::with_capacity(n - 1);
    for i in 1..n {
        mr.push((vals[i] - vals[i - 1]).abs());
    }
    let i_cl = mean_f64(&vals);
    let mr_cl = mean_f64(&mr);
    let sigma_hat = mr_cl / 1.128;
    let i_ucl = i_cl + 3.0 * sigma_hat;
    let i_lcl = i_cl - 3.0 * sigma_hat;
    let mr_ucl = 3.267 * mr_cl;
    let mr_lcl = 0.0;
    let i_ooc = vals.iter().map(|&v| v > i_ucl || v < i_lcl).collect();
    let mr_ooc = mr.iter().map(|&v| v > mr_ucl || v < mr_lcl).collect();

    ImrResult {
        individuals: vals,
        moving_ranges: mr,
        i_cl,
        i_ucl,
        i_lcl,
        mr_cl,
        mr_ucl,
        mr_lcl,
        i_ooc,
        mr_ooc,
    }
}

pub fn variability_stats(values: &[f64], hierarchy_cols: &[Vec<&str>]) -> VariabilityResult {
    let n = values.len();
    if n == 0 || hierarchy_cols.is_empty() {
        return VariabilityResult {
            cell_labels: Vec::new(),
            cell_tuples: Vec::new(),
            cell_means: Vec::new(),
            cell_stds: Vec::new(),
            cell_ranges: Vec::new(),
            cell_mins: Vec::new(),
            cell_maxs: Vec::new(),
            cell_counts: Vec::new(),
            grand_mean: f64::NAN,
            overall_std: f64::NAN,
        };
    }

    // Dictionary-encode each hierarchy column to avoid per-row string allocations.
    let k = hierarchy_cols.len();
    let mut dicts: Vec<Vec<&str>> = Vec::with_capacity(k);
    let mut dict_maps: Vec<HashMap<&str, u32>> = Vec::with_capacity(k);
    let mut codes_cols: Vec<Vec<u32>> = Vec::with_capacity(k);

    let mut row_limit = n;
    for col in hierarchy_cols {
        row_limit = row_limit.min(col.len());
    }

    let mut fin_vals = Vec::with_capacity(row_limit);
    let mut fin_indices = Vec::with_capacity(row_limit);
    for (i, &v) in values[..row_limit].iter().enumerate() {
        if v.is_finite() {
            fin_vals.push(v);
            fin_indices.push(i);
        }
    }
    if fin_vals.is_empty() {
        return VariabilityResult {
            cell_labels: Vec::new(),
            cell_tuples: Vec::new(),
            cell_means: Vec::new(),
            cell_stds: Vec::new(),
            cell_ranges: Vec::new(),
            cell_mins: Vec::new(),
            cell_maxs: Vec::new(),
            cell_counts: Vec::new(),
            grand_mean: f64::NAN,
            overall_std: f64::NAN,
        };
    }

    for col in hierarchy_cols {
        let mut d: Vec<&str> = Vec::new();
        let mut dm: HashMap<&str, u32> = HashMap::new();
        let mut cc = Vec::with_capacity(fin_indices.len());
        for &ri in &fin_indices {
            let s = col[ri];
            let id = *dm.entry(s).or_insert_with(|| {
                let next = d.len() as u32;
                d.push(s);
                next
            });
            cc.push(id);
        }
        dicts.push(d);
        dict_maps.push(dm);
        codes_cols.push(cc);
    }

    // Group finite values by integer code tuple.
    let nf = fin_vals.len();
    struct Acc {
        count: usize,
        sum: f64,
        min: f64,
        max: f64,
        vals: Vec<f64>,
    }
    let mut grouped: HashMap<Vec<u32>, Acc> = HashMap::new();
    let mut key_buf = vec![0u32; k];
    for i in 0..nf {
        for c in 0..k {
            key_buf[c] = codes_cols[c][i];
        }
        let v = fin_vals[i];
        if let Some(acc) = grouped.get_mut(&key_buf) {
            acc.count += 1;
            acc.sum += v;
            if v < acc.min {
                acc.min = v;
            }
            if v > acc.max {
                acc.max = v;
            }
            acc.vals.push(v);
        } else {
            grouped.insert(
                key_buf.clone(),
                Acc {
                    count: 1,
                    sum: v,
                    min: v,
                    max: v,
                    vals: vec![v],
                },
            );
        }
    }

    let mut entries: Vec<(Vec<&str>, Acc)> = grouped
        .into_iter()
        .map(|(code_vec, acc)| {
            let strs: Vec<&str> = code_vec
                .into_iter()
                .enumerate()
                .map(|(ci, id)| dicts[ci][id as usize])
                .collect();
            (strs, acc)
        })
        .collect();
    entries.sort_by(|a, b| a.0.cmp(&b.0));

    let m = entries.len();
    let mut labels = Vec::with_capacity(m);
    let mut tuples = Vec::with_capacity(m);
    let mut means = Vec::with_capacity(m);
    let mut stds = Vec::with_capacity(m);
    let mut ranges = Vec::with_capacity(m);
    let mut mins = Vec::with_capacity(m);
    let mut maxs = Vec::with_capacity(m);
    let mut counts = Vec::with_capacity(m);

    for (str_tup, acc) in entries {
        let mn_v = acc.sum / (acc.count as f64);
        let sd_v = if acc.count > 1 {
            var_two_pass(&acc.vals, mn_v, 1).sqrt()
        } else {
            0.0
        };
        labels.push(str_tup.join(" | "));
        tuples.push(str_tup.into_iter().map(str::to_string).collect());
        means.push(mn_v);
        stds.push(sd_v);
        ranges.push(acc.max - acc.min);
        mins.push(acc.min);
        maxs.push(acc.max);
        counts.push(acc.count as i64);
    }

    let grand_mean = mean_f64(&fin_vals);
    let overall_std = if fin_vals.len() > 1 {
        var_two_pass(&fin_vals, grand_mean, 1).sqrt()
    } else {
        0.0
    };

    VariabilityResult {
        cell_labels: labels,
        cell_tuples: tuples,
        cell_means: means,
        cell_stds: stds,
        cell_ranges: ranges,
        cell_mins: mins,
        cell_maxs: maxs,
        cell_counts: counts,
        grand_mean,
        overall_std,
    }
}

pub fn cpk_stats(values: &[f64], lsl: Option<f64>, usl: Option<f64>) -> CpkStats {
    let (clean, _) = finite_1d(values);
    let n = clean.len();
    if n == 0 {
        return CpkStats {
            n: 0,
            mean: f64::NAN,
            std: f64::NAN,
            min: f64::NAN,
            max: f64::NAN,
            cp: f64::NAN,
            cpkl: f64::NAN,
            cpku: f64::NAN,
            cpk: f64::NAN,
            oos_count: 0,
            oos_pct: 0.0,
        };
    }

    let mean = mean_f64(&clean);
    let std = if n > 1 {
        var_two_pass(&clean, mean, 1).sqrt()
    } else {
        f64::NAN
    };
    let mut mn = clean[0];
    let mut mx = clean[0];
    let mut oos = 0usize;
    for &v in &clean {
        if v < mn {
            mn = v;
        }
        if v > mx {
            mx = v;
        }
        let fail_l = lsl.is_some_and(|l| l.is_finite() && v < l);
        let fail_u = usl.is_some_and(|u| u.is_finite() && v > u);
        if fail_l || fail_u {
            oos += 1;
        }
    }

    let cpkl = match lsl {
        Some(l) if l.is_finite() && std.is_finite() && std > 1e-15 => (mean - l) / (3.0 * std),
        _ => f64::NAN,
    };
    let cpku = match usl {
        Some(u) if u.is_finite() && std.is_finite() && std > 1e-15 => (u - mean) / (3.0 * std),
        _ => f64::NAN,
    };
    let cp = match (lsl, usl) {
        (Some(l), Some(u)) if l.is_finite() && u.is_finite() && std.is_finite() && std > 1e-15 => {
            (u - l) / (6.0 * std)
        }
        _ => f64::NAN,
    };
    let cpk = match (cpkl.is_finite(), cpku.is_finite()) {
        (true, true) => cpkl.min(cpku),
        (true, false) => cpkl,
        (false, true) => cpku,
        (false, false) => f64::NAN,
    };

    CpkStats {
        n,
        mean,
        std,
        min: mn,
        max: mx,
        cp,
        cpkl,
        cpku,
        cpk,
        oos_count: oos,
        oos_pct: (oos as f64) * 100.0 / (n as f64),
    }
}

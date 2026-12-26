//! PyO3 zero-copy NumPy bindings for Auto Charting Tool (`_aco_rust`).

use std::borrow::Cow;

use aco_core::clean::{clean_numeric_slice, deduplicate_indices, DedupMode};
use aco_core::geometry::{
    hexbin_aggregate, hit_test_nearest, lttb_downsample, oos_envelope_decimate, points_in_box,
    points_in_polygon, spatial_bucket_2d,
};
use aco_core::stats::{
    cubic_spline_smooth, describe, empirical_cdf, exponential_smoothing, get_spc_constants,
    group_summary, histogram_bins, imr_chart, kde_1d, kde_2d, loess_smooth, moving_average,
    ols_linear, variability_stats, xbar_r_chart_fixed, xbar_r_chart_grouped, HistRule,
};
use numpy::{
    IntoPyArray, PyArray1, PyArray2, PyReadonlyArray1, PyUntypedArrayMethods,
};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyFloat, PyInt, PyString, PyTuple};

#[inline]
fn to_f64_cow<'a>(arr: &'a PyReadonlyArray1<'a, f64>) -> Cow<'a, [f64]> {
    match arr.as_slice() {
        Ok(sl) => Cow::Borrowed(sl),
        Err(_) => Cow::Owned(arr.as_array().iter().copied().collect()),
    }
}

#[inline]
fn to_i64_cow<'a>(arr: &'a PyReadonlyArray1<'a, i64>) -> Cow<'a, [i64]> {
    match arr.as_slice() {
        Ok(sl) => Cow::Borrowed(sl),
        Err(_) => Cow::Owned(arr.as_array().iter().copied().collect()),
    }
}

#[inline]
fn to_bool_cow<'a>(arr: &'a PyReadonlyArray1<'a, bool>) -> Cow<'a, [bool]> {
    match arr.as_slice() {
        Ok(sl) => Cow::Borrowed(sl),
        Err(_) => Cow::Owned(arr.as_array().iter().copied().collect()),
    }
}

fn py_obj_to_key_string(obj: &Bound<'_, PyAny>) -> PyResult<String> {
    if obj.is_none() {
        return Ok(String::new());
    }
    if let Ok(s) = obj.downcast::<PyString>() {
        return Ok(s.to_str()?.to_string());
    }
    if let Ok(f) = obj.downcast::<PyFloat>() {
        let fv = f.value();
        if fv.is_nan() {
            return Ok(String::new());
        }
        return Ok(format!("{fv}"));
    }
    if let Ok(i) = obj.downcast::<PyInt>() {
        if let Ok(iv) = i.extract::<i64>() {
            return Ok(iv.to_string());
        }
    }
    Ok(obj.str()?.to_str()?.to_string())
}

fn extract_str_list(obj: &Bound<'_, PyAny>) -> PyResult<Vec<String>> {
    let iter = obj.try_iter()?;
    let mut out = Vec::new();
    for item in iter {
        let elem = item?;
        if let Ok(s) = elem.downcast::<PyString>() {
            out.push(s.to_str()?.to_string());
        } else {
            out.push(elem.str()?.to_str()?.to_string());
        }
    }
    Ok(out)
}

#[pyfunction]
#[pyo3(name = "describe")]
fn py_describe<'py>(
    py: Python<'py>,
    arr: PyReadonlyArray1<'_, f64>,
    ddof: usize,
) -> PyResult<Bound<'py, PyTuple>> {
    let sl = to_f64_cow(&arr);
    let d = describe(&sl, ddof);
    PyTuple::new(
        py,
        [
            d.n.into_pyobject(py)?.into_any().unbind(),
            d.n_missing.into_pyobject(py)?.into_any().unbind(),
            d.mean.into_pyobject(py)?.into_any().unbind(),
            d.std.into_pyobject(py)?.into_any().unbind(),
            d.std_pop.into_pyobject(py)?.into_any().unbind(),
            d.var.into_pyobject(py)?.into_any().unbind(),
            d.var_pop.into_pyobject(py)?.into_any().unbind(),
            d.median.into_pyobject(py)?.into_any().unbind(),
            d.q1.into_pyobject(py)?.into_any().unbind(),
            d.q3.into_pyobject(py)?.into_any().unbind(),
            d.iqr.into_pyobject(py)?.into_any().unbind(),
            d.min.into_pyobject(py)?.into_any().unbind(),
            d.max.into_pyobject(py)?.into_any().unbind(),
            d.skewness.into_pyobject(py)?.into_any().unbind(),
            d.kurtosis.into_pyobject(py)?.into_any().unbind(),
        ],
    )
}

#[pyfunction]
#[pyo3(name = "group_summary")]
fn py_group_summary<'py>(
    py: Python<'py>,
    values: PyReadonlyArray1<'_, f64>,
    group_codes: PyReadonlyArray1<'_, i64>,
    n_groups: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let vals = to_f64_cow(&values);
    let codes = to_i64_cow(&group_codes);
    let res = group_summary(&vals, &codes, n_groups);
    let d = PyDict::new(py);
    d.set_item("count", res.count.into_pyarray(py))?;
    d.set_item("mean", res.mean.into_pyarray(py))?;
    d.set_item("std", res.std.into_pyarray(py))?;
    d.set_item("se", res.se.into_pyarray(py))?;
    d.set_item("min", res.min.into_pyarray(py))?;
    d.set_item("max", res.max.into_pyarray(py))?;
    d.set_item("median", res.median.into_pyarray(py))?;
    d.set_item("q1", res.q1.into_pyarray(py))?;
    d.set_item("q3", res.q3.into_pyarray(py))?;
    Ok(d)
}

#[pyfunction]
#[pyo3(name = "ols_linear")]
#[allow(clippy::type_complexity)]
fn py_ols_linear<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    n_eval: usize,
) -> (
    f64,
    f64,
    f64,
    f64,
    f64,
    usize,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
) {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let r = ols_linear(&xs, &ys, n_eval);
    (
        r.slope,
        r.intercept,
        r.r_squared,
        r.r,
        r.std_err,
        r.n,
        r.x_line.into_pyarray(py),
        r.y_line.into_pyarray(py),
        r.ci_low.into_pyarray(py),
        r.ci_high.into_pyarray(py),
    )
}

#[pyfunction]
#[pyo3(name = "moving_average")]
fn py_moving_average<'py>(
    py: Python<'py>,
    y: PyReadonlyArray1<'_, f64>,
    window: usize,
) -> Bound<'py, PyArray1<f64>> {
    let ys = to_f64_cow(&y);
    moving_average(&ys, window).into_pyarray(py)
}

#[pyfunction]
#[pyo3(name = "exponential_smoothing")]
fn py_exponential_smoothing<'py>(
    py: Python<'py>,
    y: PyReadonlyArray1<'_, f64>,
    alpha: f64,
) -> Bound<'py, PyArray1<f64>> {
    let ys = to_f64_cow(&y);
    exponential_smoothing(&ys, alpha).into_pyarray(py)
}

#[pyfunction]
#[pyo3(name = "loess_smooth")]
fn py_loess_smooth<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    frac: f64,
    n_eval: usize,
    robust_iters: usize,
) -> (Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<f64>>) {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let (xo, yo) = loess_smooth(&xs, &ys, frac, n_eval, robust_iters);
    (xo.into_pyarray(py), yo.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "cubic_spline_smooth")]
fn py_cubic_spline_smooth<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    n_knots: usize,
    n_eval: usize,
) -> (Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<f64>>) {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let (xo, yo) = cubic_spline_smooth(&xs, &ys, n_knots, n_eval);
    (xo.into_pyarray(py), yo.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "histogram_bins", signature = (arr, rule_str="fd", fixed_bins=None))]
fn py_histogram_bins<'py>(
    py: Python<'py>,
    arr: PyReadonlyArray1<'_, f64>,
    rule_str: &str,
    fixed_bins: Option<usize>,
) -> (Bound<'py, PyArray1<i64>>, Bound<'py, PyArray1<f64>>) {
    let sl = to_f64_cow(&arr);
    let rule = if let Some(k) = fixed_bins {
        HistRule::Fixed(k)
    } else {
        match rule_str.trim().to_ascii_lowercase().as_str() {
            "fd" | "freedman-diaconis" | "freedman_diaconis" => HistRule::Fd,
            "scott" => HistRule::Scott,
            "sturges" => HistRule::Sturges,
            _ => HistRule::Auto,
        }
    };
    let (counts, edges) = histogram_bins(&sl, rule);
    (counts.into_pyarray(py), edges.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "kde_1d", signature = (arr, n_eval=256, bandwidth=None, rule="silverman"))]
fn py_kde_1d<'py>(
    py: Python<'py>,
    arr: PyReadonlyArray1<'_, f64>,
    n_eval: usize,
    bandwidth: Option<f64>,
    rule: &str,
) -> (Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<f64>>) {
    let sl = to_f64_cow(&arr);
    let (xg, d) = kde_1d(&sl, n_eval, bandwidth, rule);
    (xg.into_pyarray(py), d.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "kde_2d", signature = (x, y, grid_size=64, bw_x=None, bw_y=None))]
fn py_kde_2d<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    grid_size: usize,
    bw_x: Option<f64>,
    bw_y: Option<f64>,
) -> PyResult<(
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray2<f64>>,
)> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let bw = match (bw_x, bw_y) {
        (Some(bx), Some(by)) => Some((bx, by)),
        _ => None,
    };
    let (gx, gy, z) = kde_2d(&xs, &ys, grid_size, bw);
    let gs = gx.len();
    let z2 = PyArray2::from_vec2(
        py,
        &z.chunks(gs).map(|c| c.to_vec()).collect::<Vec<_>>(),
    )?;
    Ok((gx.into_pyarray(py), gy.into_pyarray(py), z2))
}

#[pyfunction]
#[pyo3(name = "empirical_cdf")]
fn py_empirical_cdf<'py>(
    py: Python<'py>,
    arr: PyReadonlyArray1<'_, f64>,
) -> (Bound<'py, PyArray1<f64>>, Bound<'py, PyArray1<f64>>) {
    let sl = to_f64_cow(&arr);
    let (xs, ys) = empirical_cdf(&sl);
    (xs.into_pyarray(py), ys.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "get_spc_constants")]
fn py_get_spc_constants(n: usize) -> (f64, f64, f64, f64) {
    get_spc_constants(n)
}

fn xbar_r_to_py<'py>(
    py: Python<'py>,
    r: aco_core::stats::XbarRResult,
) -> PyResult<Bound<'py, PyTuple>> {
    PyTuple::new(
        py,
        [
            r.subgroup_labels.into_pyobject(py)?.into_any().unbind(),
            r.xbar.into_pyarray(py).into_any().unbind(),
            r.ranges.into_pyarray(py).into_any().unbind(),
            r.stds.into_pyarray(py).into_any().unbind(),
            r.counts.into_pyarray(py).into_any().unbind(),
            r.xbar_cl.into_pyobject(py)?.into_any().unbind(),
            r.xbar_ucl.into_pyobject(py)?.into_any().unbind(),
            r.xbar_lcl.into_pyobject(py)?.into_any().unbind(),
            r.r_cl.into_pyobject(py)?.into_any().unbind(),
            r.r_ucl.into_pyobject(py)?.into_any().unbind(),
            r.r_lcl.into_pyobject(py)?.into_any().unbind(),
            r.xbar_ooc.into_pyarray(py).into_any().unbind(),
            r.r_ooc.into_pyarray(py).into_any().unbind(),
            r.effective_n.into_pyobject(py)?.into_any().unbind(),
        ],
    )
}

#[pyfunction]
#[pyo3(name = "xbar_r_chart_fixed")]
fn py_xbar_r_chart_fixed<'py>(
    py: Python<'py>,
    values: PyReadonlyArray1<'_, f64>,
    subgroup_size: usize,
) -> PyResult<Bound<'py, PyTuple>> {
    let vals = to_f64_cow(&values);
    xbar_r_to_py(py, xbar_r_chart_fixed(&vals, subgroup_size))
}

#[pyfunction]
#[pyo3(name = "xbar_r_chart_grouped")]
fn py_xbar_r_chart_grouped<'py>(
    py: Python<'py>,
    values: PyReadonlyArray1<'_, f64>,
    subgroups: &Bound<'_, PyAny>,
) -> PyResult<Bound<'py, PyTuple>> {
    let vals = to_f64_cow(&values);
    let sg_owned = extract_str_list(subgroups)?;
    let sg_refs: Vec<&str> = sg_owned.iter().map(String::as_str).collect();
    xbar_r_to_py(py, xbar_r_chart_grouped(&vals, &sg_refs))
}

#[pyfunction]
#[pyo3(name = "imr_chart")]
#[allow(clippy::type_complexity)]
fn py_imr_chart<'py>(
    py: Python<'py>,
    values: PyReadonlyArray1<'_, f64>,
) -> (
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    f64,
    f64,
    f64,
    f64,
    f64,
    f64,
    Bound<'py, PyArray1<bool>>,
    Bound<'py, PyArray1<bool>>,
) {
    let vals = to_f64_cow(&values);
    let r = imr_chart(&vals);
    (
        r.individuals.into_pyarray(py),
        r.moving_ranges.into_pyarray(py),
        r.i_cl,
        r.i_ucl,
        r.i_lcl,
        r.mr_cl,
        r.mr_ucl,
        r.mr_lcl,
        r.i_ooc.into_pyarray(py),
        r.mr_ooc.into_pyarray(py),
    )
}

#[pyfunction]
#[pyo3(name = "variability_stats")]
#[allow(clippy::type_complexity)]
fn py_variability_stats<'py>(
    py: Python<'py>,
    values: PyReadonlyArray1<'_, f64>,
    hierarchy_lists: Vec<Bound<'_, PyAny>>,
) -> PyResult<(
    Vec<String>,
    Vec<Vec<String>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<i64>>,
    f64,
    f64,
)> {
    let vals = to_f64_cow(&values);
    let mut owned_cols: Vec<Vec<String>> = Vec::with_capacity(hierarchy_lists.len());
    for h in &hierarchy_lists {
        owned_cols.push(extract_str_list(h)?);
    }
    let ref_cols: Vec<Vec<&str>> = owned_cols
        .iter()
        .map(|col| col.iter().map(String::as_str).collect())
        .collect();
    let r = variability_stats(&vals, &ref_cols);
    Ok((
        r.cell_labels,
        r.cell_tuples,
        r.cell_means.into_pyarray(py),
        r.cell_stds.into_pyarray(py),
        r.cell_ranges.into_pyarray(py),
        r.cell_mins.into_pyarray(py),
        r.cell_maxs.into_pyarray(py),
        r.cell_counts.into_pyarray(py),
        r.grand_mean,
        r.overall_std,
    ))
}

#[pyfunction]
#[pyo3(name = "lttb_downsample")]
fn py_lttb_downsample<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    threshold: usize,
) -> Bound<'py, PyArray1<i64>> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    lttb_downsample(&xs, &ys, threshold).into_pyarray(py)
}

#[pyfunction]
#[pyo3(name = "oos_envelope_decimate", signature = (x, y, max_points=25000, lsl=None, usl=None, selected_mask=None, grid_nx=1200, grid_ny=700))]
#[allow(clippy::too_many_arguments)]
fn py_oos_envelope_decimate<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    max_points: usize,
    lsl: Option<f64>,
    usl: Option<f64>,
    selected_mask: Option<PyReadonlyArray1<'_, bool>>,
    grid_nx: usize,
    grid_ny: usize,
) -> Bound<'py, PyArray1<i64>> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let sm_cow = selected_mask.as_ref().map(to_bool_cow);
    let sm_ref = sm_cow.as_deref();
    oos_envelope_decimate(&xs, &ys, max_points, lsl, usl, sm_ref, grid_nx, grid_ny).into_pyarray(py)
}

#[pyfunction]
#[pyo3(name = "spatial_bucket_2d", signature = (x, y, nx=80, ny=80, values=None, agg="count"))]
fn py_spatial_bucket_2d<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    nx: usize,
    ny: usize,
    values: Option<PyReadonlyArray1<'_, f64>>,
    agg: &str,
) -> PyResult<(
    Bound<'py, PyArray2<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
)> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let v_cow = values.as_ref().map(to_f64_cow);
    let (grid, xe, ye) = spatial_bucket_2d(&xs, &ys, nx, ny, v_cow.as_deref(), agg);
    let n_x = xe.len() - 1;
    let g2 = PyArray2::from_vec2(
        py,
        &grid.chunks(n_x).map(|c| c.to_vec()).collect::<Vec<_>>(),
    )?;
    Ok((g2, xe.into_pyarray(py), ye.into_pyarray(py)))
}

#[pyfunction]
#[pyo3(name = "hexbin_aggregate", signature = (x, y, gridsize=25))]
fn py_hexbin_aggregate<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    gridsize: usize,
) -> (
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
    Bound<'py, PyArray1<f64>>,
) {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let (cx, cy, c) = hexbin_aggregate(&xs, &ys, gridsize);
    (cx.into_pyarray(py), cy.into_pyarray(py), c.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "points_in_box")]
fn py_points_in_box<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    x0: f64,
    y0: f64,
    x1: f64,
    y1: f64,
) -> Bound<'py, PyArray1<bool>> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    points_in_box(&xs, &ys, x0, y0, x1, y1).into_pyarray(py)
}

#[pyfunction]
#[pyo3(name = "points_in_polygon")]
fn py_points_in_polygon<'py>(
    py: Python<'py>,
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    poly_x: PyReadonlyArray1<'_, f64>,
    poly_y: PyReadonlyArray1<'_, f64>,
) -> Bound<'py, PyArray1<bool>> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    let pxs = to_f64_cow(&poly_x);
    let pys = to_f64_cow(&poly_y);
    let poly: Vec<(f64, f64)> = pxs.iter().copied().zip(pys.iter().copied()).collect();
    points_in_polygon(&xs, &ys, &poly).into_pyarray(py)
}

#[pyfunction]
#[pyo3(name = "hit_test_nearest", signature = (x, y, qx, qy, x_scale=1.0, y_scale=1.0, radius_px=10.0))]
fn py_hit_test_nearest(
    x: PyReadonlyArray1<'_, f64>,
    y: PyReadonlyArray1<'_, f64>,
    qx: f64,
    qy: f64,
    x_scale: f64,
    y_scale: f64,
    radius_px: f64,
) -> Option<usize> {
    let xs = to_f64_cow(&x);
    let ys = to_f64_cow(&y);
    hit_test_nearest(&xs, &ys, qx, qy, x_scale, y_scale, radius_px)
}

#[pyfunction]
#[pyo3(name = "deduplicate_positions")]
fn py_deduplicate_positions<'py>(
    py: Python<'py>,
    keys: &Bound<'_, PyAny>,
    fail_mask: PyReadonlyArray1<'_, bool>,
    mode: &str,
) -> PyResult<Bound<'py, PyArray1<i64>>> {
    let dmode = DedupMode::parse(mode).map_err(PyValueError::new_err)?;
    let fm = to_bool_cow(&fail_mask);
    let iter = keys.try_iter()?;
    let mut key_strings: Vec<String> = Vec::with_capacity(fm.len());
    for item in iter {
        key_strings.push(py_obj_to_key_string(&item?)?);
    }
    if key_strings.len() != fm.len() {
        return Err(PyValueError::new_err(format!(
            "Fail mask must contain exactly {} values; got {}.",
            key_strings.len(),
            fm.len()
        )));
    }
    let key_refs: Vec<&str> = key_strings.iter().map(String::as_str).collect();
    let keep = deduplicate_indices(&key_refs, &fm, dmode);
    let out: Vec<i64> = keep.into_iter().map(|i| i as i64).collect();
    Ok(out.into_pyarray(py))
}

#[pyfunction]
#[pyo3(name = "clean_numeric_column", signature = (values, spec_bounds=None, extra_nums=None))]
fn py_clean_numeric_column<'py>(
    py: Python<'py>,
    values: PyReadonlyArray1<'_, f64>,
    spec_bounds: Option<Vec<f64>>,
    extra_nums: Option<Vec<f64>>,
) -> (Bound<'py, PyArray1<f64>>, usize) {
    let mut buf: Vec<f64> = values.as_slice().map(<[f64]>::to_vec).unwrap_or_else(|_| {
        values.as_array().iter().copied().collect()
    });
    let sb = spec_bounds.as_deref();
    let ex = extra_nums.as_deref().unwrap_or(&[]);
    let n_bad = clean_numeric_slice(&mut buf, sb, ex);
    let _ = values.len();
    (buf.into_pyarray(py), n_bad)
}

#[pymodule]
fn _aco_rust(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(py_describe, m)?)?;
    m.add_function(wrap_pyfunction!(py_group_summary, m)?)?;
    m.add_function(wrap_pyfunction!(py_ols_linear, m)?)?;
    m.add_function(wrap_pyfunction!(py_moving_average, m)?)?;
    m.add_function(wrap_pyfunction!(py_exponential_smoothing, m)?)?;
    m.add_function(wrap_pyfunction!(py_loess_smooth, m)?)?;
    m.add_function(wrap_pyfunction!(py_cubic_spline_smooth, m)?)?;
    m.add_function(wrap_pyfunction!(py_histogram_bins, m)?)?;
    m.add_function(wrap_pyfunction!(py_kde_1d, m)?)?;
    m.add_function(wrap_pyfunction!(py_kde_2d, m)?)?;
    m.add_function(wrap_pyfunction!(py_empirical_cdf, m)?)?;
    m.add_function(wrap_pyfunction!(py_get_spc_constants, m)?)?;
    m.add_function(wrap_pyfunction!(py_xbar_r_chart_fixed, m)?)?;
    m.add_function(wrap_pyfunction!(py_xbar_r_chart_grouped, m)?)?;
    m.add_function(wrap_pyfunction!(py_imr_chart, m)?)?;
    m.add_function(wrap_pyfunction!(py_variability_stats, m)?)?;
    m.add_function(wrap_pyfunction!(py_lttb_downsample, m)?)?;
    m.add_function(wrap_pyfunction!(py_oos_envelope_decimate, m)?)?;
    m.add_function(wrap_pyfunction!(py_spatial_bucket_2d, m)?)?;
    m.add_function(wrap_pyfunction!(py_hexbin_aggregate, m)?)?;
    m.add_function(wrap_pyfunction!(py_points_in_box, m)?)?;
    m.add_function(wrap_pyfunction!(py_points_in_polygon, m)?)?;
    m.add_function(wrap_pyfunction!(py_hit_test_nearest, m)?)?;
    m.add_function(wrap_pyfunction!(py_deduplicate_positions, m)?)?;
    m.add_function(wrap_pyfunction!(py_clean_numeric_column, m)?)?;
    Ok(())
}

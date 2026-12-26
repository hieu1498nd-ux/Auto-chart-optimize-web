//! Smart sentinel cleaning and unit-key deduplication.
//! Matches `data_cleaner.py` and `deduplication_fix.py`.

use std::collections::HashMap;

pub const ALWAYS_NUMERIC_SENTINELS: &[f64] = &[
    123_456_789.0,
    12_345_678.0,
    999_999_999.0,
    99_999_999.0,
    9_999_999.0,
    999_999.0,
    99_999.0,
    999.99,
    999.999,
];

pub const SCALE_GUARDED_NUMERIC_SENTINELS: &[f64] = &[999.0, 999.9, 9999.0, 8888.0, 888_888.0];

pub const STRING_ERROR_TOKENS: &[&str] = &[
    "ERROR", "ERR", "#N/A", "N/A", "#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "NULL", "NAN", "INF",
    "-INF",
];

const EXCLUDED_NORM_NAMES: &[&str] = &[
    "sn",
    "serialnumber",
    "serial",
    "date",
    "time",
    "transdatetime",
    "inputdatetime",
    "timestamp",
    "wo",
    "workorder",
    "unit",
    "sncount",
    "n",
    "count",
    "testcount",
    "atestcount",
    "ct",
    "cycletime",
    "fixture",
    "fixturename",
    "cavity",
    "station",
    "lot",
    "config",
    "configs",
    "build",
    "vendor",
    "status",
    "result",
    "pass",
    "fail",
    "judgement",
    "judgment",
    "remark",
    "comment",
    "unitnumber",
    "stationid",
    "version",
    "site",
    "product",
    "specialbuildname",
    "specialbuilddescription",
    "listoffailingtests",
    "starttime",
    "endtime",
    "limit",
];

const EXCLUDED_SUBSTRING_TOKENS: &[&str] = &[
    "vendor",
    "serialnumber",
    "datetime",
    "timestamp",
    "workorder",
    "fixture",
    "cycletime",
    "sncount",
    "testcount",
    "judgement",
    "judgment",
    "remark",
    "comment",
    "result",
    "status",
];

const FLOAT_TOL_REL: f64 = 1e-9;
const FLOAT_TOL_ABS: f64 = 1e-6;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DedupMode {
    KeepFirst,
    KeepLast,
    KeepLastNg,
}

impl DedupMode {
    pub fn parse(mode: &str) -> Result<Self, String> {
        match mode {
            "Keep first" => Ok(Self::KeepFirst),
            "Keep last" => Ok(Self::KeepLast),
            "Keep last + NG" => Ok(Self::KeepLastNg),
            _ => Err(format!("Unsupported duplicate handling mode: {mode}")),
        }
    }
}

pub fn normalize_col_name(col: &str) -> String {
    col.to_lowercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect()
}

pub fn is_excluded_from_cleaning(col: &str) -> bool {
    let norm = normalize_col_name(col);
    if norm.is_empty() {
        return true;
    }
    if EXCLUDED_NORM_NAMES.contains(&norm.as_str()) {
        return true;
    }
    EXCLUDED_SUBSTRING_TOKENS.iter().any(|t| norm.contains(t))
}

pub fn is_string_error_token(s: &str, extra_strs: &[String]) -> bool {
    let upper = s.trim().to_ascii_uppercase();
    STRING_ERROR_TOKENS.contains(&upper.as_str()) || extra_strs.iter().any(|e| e == &upper)
}

pub fn parse_custom_sentinels(text: &str) -> (Vec<f64>, Vec<String>) {
    let mut nums = Vec::new();
    let mut strs = Vec::new();
    if text.is_empty() {
        return (nums, strs);
    }
    for part in text.split([',', ';', '\n']) {
        let tok = part.trim();
        if tok.is_empty() {
            continue;
        }
        if let Ok(v) = tok.parse::<f64>() {
            if v.is_finite() {
                if !nums.contains(&v) {
                    nums.push(v);
                }
                continue;
            }
        }
        let upper = tok.to_uppercase();
        if !strs.iter().any(|s| s == &upper) {
            strs.push(upper);
        }
    }
    (nums, strs)
}

/// Normalize a unit key into `buf` (zero heap allocation on repeated calls).
/// Matches Python:
/// `text = re.sub(r"\.0+$", "", str(value).strip().upper())`
/// `re.sub(r"[^A-Z0-9]", "", text)`
pub fn normalize_unit_key_into(raw: &str, buf: &mut String) {
    buf.clear();
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return;
    }
    // Strip trailing \.0+$ on trimmed text before filtering non-alphanumerics
    let bytes = trimmed.as_bytes();
    let mut end = bytes.len();
    let mut i = end;
    while i > 0 && bytes[i - 1] == b'0' {
        i -= 1;
    }
    if i < end && i > 0 && bytes[i - 1] == b'.' {
        end = i - 1;
    }
    let slice = &trimmed[..end];
    if slice.is_ascii() {
        for &b in slice.as_bytes() {
            let ub = b.to_ascii_uppercase();
            if ub.is_ascii_uppercase() || ub.is_ascii_digit() {
                buf.push(ub as char);
            }
        }
    } else {
        for ch in slice.chars() {
            for uch in ch.to_uppercase() {
                if uch.is_ascii_uppercase() || uch.is_ascii_digit() {
                    buf.push(uch);
                }
            }
        }
    }
}

pub fn deduplicate_indices(keys: &[&str], fail_mask: &[bool], mode: DedupMode) -> Vec<usize> {
    let n = keys.len();
    if n == 0 {
        return Vec::new();
    }
    // Entry stores (first_pos, last_pos, last_fail_pos)
    let mut groups: HashMap<String, (usize, usize, Option<usize>)> =
        HashMap::with_capacity(n / 2 + 16);
    let mut keep_positions = Vec::new();
    let mut buf = String::with_capacity(32);

    for (pos, &raw) in keys.iter().enumerate() {
        normalize_unit_key_into(raw, &mut buf);
        if buf.is_empty() {
            keep_positions.push(pos);
            continue;
        }
        let is_fail = fail_mask.get(pos).copied().unwrap_or(false);
        if let Some(entry) = groups.get_mut(buf.as_str()) {
            entry.1 = pos;
            if is_fail {
                entry.2 = Some(pos);
            }
        } else {
            groups.insert(buf.clone(), (pos, pos, if is_fail { Some(pos) } else { None }));
        }
    }

    keep_positions.reserve(groups.len());
    for (first, last, last_fail) in groups.into_values() {
        let pick = match mode {
            DedupMode::KeepFirst => first,
            DedupMode::KeepLast => last,
            DedupMode::KeepLastNg => last_fail.unwrap_or(last),
        };
        keep_positions.push(pick);
    }
    keep_positions.sort_unstable();
    keep_positions
}

#[inline]
pub fn matches_any_abs(v: f64, targets: &[f64]) -> bool {
    let av = v.abs();
    for &t in targets {
        let at = t.abs();
        let tol = FLOAT_TOL_ABS.max(FLOAT_TOL_REL * at);
        if (av - at).abs() <= tol {
            return true;
        }
    }
    false
}

#[inline]
pub fn matches_any_exact(v: f64, targets: &[f64]) -> bool {
    for &t in targets {
        let tol = FLOAT_TOL_ABS.max(FLOAT_TOL_REL * t.abs());
        if (v - t).abs() <= tol {
            return true;
        }
    }
    false
}

pub fn is_scale_eligible_for_guarded(vals: &[f64], spec_bounds: Option<&[f64]>) -> bool {
    if let Some(bounds) = spec_bounds {
        let finite_bounds: Vec<f64> = bounds.iter().copied().filter(|b| b.is_finite()).collect();
        if !finite_bounds.is_empty() {
            if finite_bounds.iter().all(|&b| (-100.0..=100.0).contains(&b)) {
                return true;
            }
            if finite_bounds.iter().any(|&b| b.abs() > 100.0) {
                return false;
            }
        }
    }

    let mut lt_count = 0usize;
    let mut ge_count = 0usize;
    let mut max_lt = f64::NEG_INFINITY;
    let mut min_ge = f64::INFINITY;
    for &v in vals {
        if !v.is_finite() {
            continue;
        }
        if matches_any_abs(v, ALWAYS_NUMERIC_SENTINELS)
            || matches_any_abs(v, SCALE_GUARDED_NUMERIC_SENTINELS)
        {
            continue;
        }
        let av = v.abs();
        if av < 100.0 {
            lt_count += 1;
            if av > max_lt {
                max_lt = av;
            }
        } else {
            ge_count += 1;
            if av < min_ge {
                min_ge = av;
            }
        }
    }
    let m = lt_count + ge_count;
    if m == 0 {
        return false;
    }
    if m % 2 == 1 {
        lt_count > m / 2
    } else if lt_count > m / 2 {
        true
    } else if lt_count < m / 2 {
        false
    } else {
        0.5 * (max_lt + min_ge) < 100.0
    }
}

/// Scrub Inf, built-in sentinels (abs match), signed custom sentinels (exact match),
/// and scale-guarded sentinels (when spec bounds or non-sentinel median permit) in place.
pub fn clean_numeric_slice(
    vals: &mut [f64],
    spec_bounds: Option<&[f64]>,
    extra_nums: &[f64],
) -> usize {
    if vals.is_empty() {
        return 0;
    }
    let use_guarded = is_scale_eligible_for_guarded(vals, spec_bounds);
    let mut cleaned = 0usize;
    for v in vals.iter_mut() {
        let fv = *v;
        if fv.is_nan() {
            continue;
        }
        let bad = fv.is_infinite()
            || matches_any_abs(fv, ALWAYS_NUMERIC_SENTINELS)
            || (!extra_nums.is_empty() && matches_any_exact(fv, extra_nums))
            || (use_guarded && matches_any_abs(fv, SCALE_GUARDED_NUMERIC_SENTINELS));
        if bad {
            *v = f64::NAN;
            cleaned += 1;
        }
    }
    cleaned
}

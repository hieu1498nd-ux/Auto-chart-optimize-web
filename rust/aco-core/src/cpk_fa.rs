//! Phase 4A & 4B — Multi-Vendor CPK Comparison (Rev 7-22 merged-cell anchor parser + Health Log +
//! XLSX/CSV export) and Standalone Batch FA Units / Swap Test (strict SN detection, 29-format +
//! ISO-8601 + Excel serial + mtime timestamp parser, cumulative dedup, T0..Tn, live rename).
//! Pure Rust, zero new crates, `#![forbid(unsafe_code)]`.

use std::collections::{HashMap, HashSet};
use std::io::{Cursor, Write};

use calamine::{open_workbook_auto_from_rs, Data, Dimensions, Reader, Sheets};
use indexmap::IndexMap;
use serde::{Deserialize, Serialize};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

use crate::clean::{
    is_string_error_token, matches_any_abs, ALWAYS_NUMERIC_SENTINELS,
    SCALE_GUARDED_NUMERIC_SENTINELS,
};
use crate::io::{
    classify_limit_marker, col_letter, parse_delimited_bytes, range_to_string_matrix, xml_escape,
};
use crate::stats::{cmp_f64_total, mean_f64, quantile_sorted_linear, var_two_pass};

// ── Shared Data Health Log ───────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HealthIssue {
    pub severity: String, // "warning" | "error"
    pub category: String, // blank_sample | non_numeric | non_finite | sentinel_value | excel_error
    pub sheet: String,
    pub row: usize,
    pub col: String,
    pub fai_key: String,
    pub message: String,
}

fn push_health_capped(
    issues: &mut Vec<HealthIssue>,
    buckets: &mut HashMap<(String, String), usize>,
    issue: HealthIssue,
) {
    let key = (issue.category.clone(), issue.fai_key.clone());
    let cnt = buckets.entry(key).or_insert(0);
    if *cnt >= 25 {
        return;
    }
    *cnt += 1;
    issues.push(issue);
}

fn is_sentinel_checked(fv: f64, lsl: Option<f64>, usl: Option<f64>, median_abs: Option<f64>) -> bool {
    let af = fv.abs();
    if matches_any_abs(af, ALWAYS_NUMERIC_SENTINELS) {
        return true;
    }
    let bounds: Vec<f64> = [lsl, usl].into_iter().flatten().filter(|b| b.is_finite()).collect();
    let scale_ok = if !bounds.is_empty() {
        bounds.iter().all(|&b| (-100.0..=100.0).contains(&b))
    } else {
        median_abs.is_some_and(|m| m.is_finite() && m < 100.0)
    };
    scale_ok && matches_any_abs(af, SCALE_GUARDED_NUMERIC_SENTINELS)
}

// ── A. Multi-Vendor CPK (Rev 7-22 Anchor Parser) ─────────────────────────────

#[derive(Debug, Clone)]
pub struct CpkItem {
    pub fai_key: String,
    pub group_id: String,
    pub display_name: String,
    pub dim_no: String,
    pub point_no: String,
    pub source_sheet: String,
    pub dist_type: String,
    pub lsl: Option<f64>,
    pub nominal: Option<f64>,
    pub usl: Option<f64>,
    pub samples: Vec<f64>,
    pub unit_ids: Vec<String>,
}

#[derive(Debug, Clone)]
pub struct CpkDataset {
    pub vendor_id: String,
    pub vendor_name: String,
    pub file_name: String,
    pub format_type: String, // "rev7_22" | "flat"
    pub sheets: Vec<String>,
    pub items: IndexMap<String, CpkItem>,
    pub health_issues: Vec<HealthIssue>,
}

pub type CpkVendorMap = IndexMap<String, CpkDataset>;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkLoadSummary {
    pub vendor_id: String,
    pub vendor_name: String,
    pub format_type: String,
    pub sheets_loaded: Vec<String>,
    pub item_count: usize,
    pub issue_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkVendorMeta {
    pub id: String,
    pub name: String,
    pub format_type: String,
    pub sheets: Vec<String>,
    pub item_count: usize,
    pub issue_count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkGroupSummary {
    pub group_id: String,
    pub display_name: String,
    pub dim_no: String,
    pub source_sheet: String,
    pub point_count: usize,
    pub dist_type: String,
    pub status: String, // "PASS" | "WATCH" | "FAIL"
    pub vendors_present: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkVendorPointStats {
    pub vendor_id: String,
    pub vendor_name: String,
    pub n: usize,
    pub mean: Option<f64>,
    pub std: Option<f64>,
    pub min: Option<f64>,
    pub max: Option<f64>,
    pub q1: Option<f64>,
    pub median: Option<f64>,
    pub q3: Option<f64>,
    pub whisker_low: Option<f64>,
    pub whisker_high: Option<f64>,
    pub outliers: Vec<f64>,
    pub samples: Vec<f64>,
    pub unit_ids: Vec<String>,
    pub cp: Option<f64>,
    pub cpkl: Option<f64>,
    pub cpku: Option<f64>,
    pub cpk: Option<f64>,
    pub ppk: Option<f64>,
    pub oos_count: usize,
    pub oos_pct: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkPointCompare {
    pub point_label: String,
    pub vendors: Vec<CpkVendorPointStats>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkActiveGroup {
    pub group_id: String,
    pub display_name: String,
    pub lsl: Option<f64>,
    pub nominal: Option<f64>,
    pub usl: Option<f64>,
    pub dist_type: String,
    pub points: Vec<CpkPointCompare>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CpkComparisonResult {
    pub vendors: Vec<CpkVendorMeta>,
    pub sheets: Vec<String>,
    pub groups: Vec<CpkGroupSummary>,
    pub active_group: Option<CpkActiveGroup>,
    pub health_issues: Vec<HealthIssue>,
}

fn match_rev_anchor(raw: &str) -> Option<&'static str> {
    let s = raw
        .trim()
        .to_ascii_lowercase()
        .replace(['\n', '\r', '\t'], " ")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    if s.is_empty() {
        return None;
    }
    let compact: String = s.chars().filter(|c| c.is_ascii_alphanumeric()).collect();
    if matches!(compact.as_str(), "dimno" | "dimnumber" | "dim") || s == "dim #" {
        return Some("dim_no");
    }
    if matches!(s.as_str(), "dimension description" | "dim description" | "dim. description" | "description") {
        return Some("description");
    }
    if matches!(s.as_str(), "dimension type" | "dim type" | "dim. type") {
        return Some("dim_type");
    }
    let no_paren = s.split('(').next().unwrap_or("").trim();
    if matches!(no_paren, "point number" | "point no." | "point no" | "point #" | "point")
        || s.starts_with("point number")
    {
        return Some("point_no");
    }
    if matches!(s.as_str(), "distribution type" | "dist. type" | "dist type" | "distribution") {
        return Some("dist_type");
    }
    if matches!(s.as_str(), "nominal dim." | "nominal dim" | "nominal" | "target") {
        return Some("nominal");
    }
    if matches!(s.as_str(), "tol. max. (+)" | "tol. max (+)" | "tol. max." | "tol. max" | "tol max (+)" | "tol max" | "+tol" | "tol+") {
        return Some("tol_max");
    }
    if matches!(s.as_str(), "tol. min. (-)" | "tol. min (-)" | "tol. min." | "tol. min" | "tol min (-)" | "tol min" | "-tol" | "tol-") {
        return Some("tol_min");
    }
    if matches!(s.as_str(), "instrument" | "gage" | "gauge") {
        return Some("instrument");
    }
    match compact.as_str() {
        "usl" => Some("usl"),
        "lsl" => Some("lsl"),
        "stddev" | "stdev" | "std" | "sigma" | "samplesd" => Some("std_dev"),
        "mean" | "avg" | "average" => Some("mean"),
        "cp" => Some("cp"),
        "cpkl" | "cpl" => Some("cpkl"),
        "cpku" | "cpu" => Some("cpku"),
        "cpk" => Some("cpk"),
        "startpoint" => Some("start_point"),
        _ => None,
    }
}

fn expand_merges_into_grid(grid: &mut [Vec<String>], merges: &[Dimensions], max_row_cap: usize) {
    for m in merges {
        let r0 = m.start.0 as usize;
        let c0 = m.start.1 as usize;
        let r1 = (m.end.0 as usize).min(max_row_cap).min(grid.len().saturating_sub(1));
        let c1 = m.end.1 as usize;
        if r0 >= grid.len() || r0 > max_row_cap {
            continue;
        }
        let val = grid.get(r0).and_then(|r| r.get(c0)).cloned().unwrap_or_default();
        if val.is_empty() {
            continue;
        }
        for row in grid.iter_mut().take(r1 + 1).skip(r0) {
            if row.len() <= c1 {
                row.resize(c1 + 1, String::new());
            }
            for cell in row.iter_mut().take(c1 + 1).skip(c0) {
                if cell.is_empty() {
                    *cell = val.clone();
                }
            }
        }
    }
}

fn classify_dist_mode(dist_type: &str) -> &'static str {
    let norm: String = dist_type
        .to_ascii_lowercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect();
    if norm.contains("singleside") || norm.contains("oneside") {
        if norm.contains("lsl") || norm.contains("min") || norm.contains("low") {
            return "single_lsl";
        }
        if norm.contains("usl") || norm.contains("max") || norm.contains("up") {
            return "single_usl";
        }
    }
    "double"
}

fn opt_f64_clean(s: &str) -> Option<f64> {
    let t = s.trim();
    if t.is_empty() {
        return None;
    }
    t.replace(',', "").parse::<f64>().ok().filter(|v| v.is_finite())
}

fn parse_rev722_sheet(
    sheet: &str,
    grid: &[Vec<String>],
    raw_is_error: &[Vec<bool>],
    issues: &mut Vec<HealthIssue>,
    buckets: &mut HashMap<(String, String), usize>,
) -> Option<Vec<CpkItem>> {
    let scan_r = grid.len().min(60);
    let mut dim_hits = Vec::new();
    for (r, row) in grid.iter().enumerate().take(scan_r) {
        for (c, cell) in row.iter().enumerate() {
            if match_rev_anchor(cell) == Some("dim_no") {
                dim_hits.push((r, c));
            }
        }
    }
    if dim_hits.is_empty() {
        return None;
    }

    let mut best_anchors: HashMap<&'static str, usize> = HashMap::new();
    let mut best_col = 0usize;
    for (rd, cd) in dim_hits {
        let mut found: HashMap<&'static str, usize> = HashMap::new();
        found.insert("dim_no", rd);
        for (r, row) in grid.iter().enumerate().take(scan_r) {
            if let Some(lbl) = row.get(cd) {
                if let Some(anc) = match_rev_anchor(lbl) {
                    found.entry(anc).or_insert(r);
                }
            }
        }
        if found.len() > best_anchors.len() {
            best_anchors = found;
            best_col = cd;
        }
    }
    if best_anchors.len() < 4 {
        return None;
    }

    let r_dim = best_anchors.get("dim_no").copied();
    let r_pt = best_anchors.get("point_no").copied();
    let r_desc = best_anchors.get("description").copied();
    let r_dist = best_anchors.get("dist_type").copied();
    let r_nom = best_anchors.get("nominal").copied();
    let r_tmax = best_anchors.get("tol_max").copied();
    let r_tmin = best_anchors.get("tol_min").copied();
    let r_usl = best_anchors.get("usl").copied();
    let r_lsl = best_anchors.get("lsl").copied();
    let r_start = best_anchors.get("start_point").copied();

    let last_anchor_row = best_anchors.values().copied().max().unwrap_or(0);
    let data_start = r_start
        .map(|r| r + 1)
        .unwrap_or(last_anchor_row + 1)
        .min(grid.len());
    let max_cols = grid.iter().map(Vec::len).max().unwrap_or(0);
    let cell_at = |r_opt: Option<usize>, c: usize| -> &str {
        r_opt
            .and_then(|r| grid.get(r))
            .and_then(|row| row.get(c))
            .map(|s| s.trim())
            .unwrap_or("")
    };

    // Detect optional SN column left of data columns (often col 0 or best_col)
    let sn_col_idx = if best_col > 0 { best_col } else { 0 };
    let mut items = Vec::new();
    let mut used_keys: HashSet<String> = HashSet::new();
    let mut last_dim = String::new();

    for c in (best_col + 1)..max_cols {
        let mut dim_no = cell_at(r_dim, c).to_string();
        let point_no = cell_at(r_pt, c).to_string();
        let desc = cell_at(r_desc, c).to_string();
        if !dim_no.is_empty() {
            last_dim = dim_no.clone();
        } else if !point_no.is_empty() && !last_dim.is_empty() {
            dim_no = last_dim.clone();
        }
        let dist_type = cell_at(r_dist, c).to_string();
        let nominal = opt_f64_clean(cell_at(r_nom, c));
        let tol_max = opt_f64_clean(cell_at(r_tmax, c));
        let tol_min = opt_f64_clean(cell_at(r_tmin, c));
        let mut usl = opt_f64_clean(cell_at(r_usl, c));
        let mut lsl = opt_f64_clean(cell_at(r_lsl, c));
        if usl.is_none() {
            if let (Some(n), Some(tm)) = (nominal, tol_max) {
                usl = Some(n + tm);
            }
        }
        if lsl.is_none() {
            if let (Some(n), Some(tm)) = (nominal, tol_min) {
                lsl = Some(if tm < 0.0 { n + tm } else { n - tm });
            }
        }

        // Skip empty trailing columns
        let any_meta = !dim_no.is_empty() || !point_no.is_empty() || !desc.is_empty() || usl.is_some() || lsl.is_some();
        let mut raw_entries: Vec<(usize, String, &str, bool)> = Vec::new();
        for r in data_start..grid.len() {
            let s = grid.get(r).and_then(|row| row.get(c)).map(|v| v.trim()).unwrap_or("");
            let is_err = raw_is_error.get(r).and_then(|row| row.get(c)).copied().unwrap_or(false);
            let uid = grid
                .get(r)
                .and_then(|row| row.get(sn_col_idx))
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
                .unwrap_or_else(|| format!("R{}", r + 1));
            if !s.is_empty() || is_err {
                raw_entries.push((r, uid, s, is_err));
            }
        }
        if !any_meta && raw_entries.is_empty() {
            continue;
        }
        // Skip columns with meta text only & zero samples and zero spec limits
        if raw_entries.is_empty() && usl.is_none() && lsl.is_none() && point_no.is_empty() {
            continue;
        }

        let col_ltr = col_letter(c);
        let base_key = if !dim_no.is_empty() && !point_no.is_empty() {
            format!("{dim_no} :: {point_no}")
        } else if !point_no.is_empty() {
            point_no.clone()
        } else if !dim_no.is_empty() {
            dim_no.clone()
        } else if !desc.is_empty() {
            desc.clone()
        } else {
            format!("Col_{col_ltr}")
        };
        let fai_key = if used_keys.insert(base_key.clone()) {
            base_key
        } else {
            let alt = format!("{base_key} ({col_ltr})");
            used_keys.insert(alt.clone());
            alt
        };

        // Pass 1: parse candidate numerics to compute median |x| for scale-guarded sentinels
        let mut parsed_abs: Vec<f64> = raw_entries
            .iter()
            .filter_map(|(_, _, s, is_err)| if *is_err { None } else { opt_f64_clean(s).map(f64::abs) })
            .filter(|&a| !matches_any_abs(a, ALWAYS_NUMERIC_SENTINELS))
            .collect();
        parsed_abs.sort_by(cmp_f64_total);
        let median_abs = if parsed_abs.is_empty() {
            None
        } else {
            Some(quantile_sorted_linear(&parsed_abs, 0.5))
        };

        let mut samples = Vec::new();
        let mut unit_ids = Vec::new();
        let last_sample_row = raw_entries.last().map(|e| e.0).unwrap_or(data_start);
        for r in data_start..=last_sample_row {
            let s = grid.get(r).and_then(|row| row.get(c)).map(|v| v.trim()).unwrap_or("");
            let is_err = raw_is_error.get(r).and_then(|row| row.get(c)).copied().unwrap_or(false);
            let uid = grid
                .get(r)
                .and_then(|row| row.get(sn_col_idx))
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
                .unwrap_or_else(|| format!("R{}", r + 1));

            if is_err || s.starts_with('#') && is_string_error_token(s, &[]) {
                push_health_capped(
                    issues,
                    buckets,
                    HealthIssue {
                        severity: "error".into(),
                        category: "excel_error".into(),
                        sheet: sheet.into(),
                        row: r + 1,
                        col: col_ltr.clone(),
                        fai_key: fai_key.clone(),
                        message: format!("Excel error cell '{s}'"),
                    },
                );
                continue;
            }
            if s.is_empty() {
                if !raw_entries.is_empty() {
                    push_health_capped(
                        issues,
                        buckets,
                        HealthIssue {
                            severity: "warning".into(),
                            category: "blank_sample".into(),
                            sheet: sheet.into(),
                            row: r + 1,
                            col: col_ltr.clone(),
                            fai_key: fai_key.clone(),
                            message: "Blank measurement cell".into(),
                        },
                    );
                }
                continue;
            }
            match s.replace(',', "").parse::<f64>() {
                Ok(fv) if !fv.is_finite() => {
                    push_health_capped(
                        issues,
                        buckets,
                        HealthIssue {
                            severity: "error".into(),
                            category: "non_finite".into(),
                            sheet: sheet.into(),
                            row: r + 1,
                            col: col_ltr.clone(),
                            fai_key: fai_key.clone(),
                            message: format!("Non-finite value '{s}'"),
                        },
                    );
                }
                Ok(fv) if is_sentinel_checked(fv, lsl, usl, median_abs) => {
                    push_health_capped(
                        issues,
                        buckets,
                        HealthIssue {
                            severity: "warning".into(),
                            category: "sentinel_value".into(),
                            sheet: sheet.into(),
                            row: r + 1,
                            col: col_ltr.clone(),
                            fai_key: fai_key.clone(),
                            message: format!("Sentinel placeholder '{s}' scrubbed"),
                        },
                    );
                }
                Ok(fv) => {
                    samples.push(fv);
                    unit_ids.push(uid);
                }
                Err(_) => {
                    push_health_capped(
                        issues,
                        buckets,
                        HealthIssue {
                            severity: "warning".into(),
                            category: "non_numeric".into(),
                            sheet: sheet.into(),
                            row: r + 1,
                            col: col_ltr.clone(),
                            fai_key: fai_key.clone(),
                            message: format!("Non-numeric token '{s}'"),
                        },
                    );
                }
            }
        }

        let group_key = if !dim_no.is_empty() { dim_no.clone() } else { fai_key.clone() };
        let group_id = format!("{sheet}::{group_key}");
        let display_name = if !dim_no.is_empty() {
            if !desc.is_empty() { format!("{dim_no} ({desc})") } else { dim_no.clone() }
        } else {
            fai_key.clone()
        };

        items.push(CpkItem {
            fai_key,
            group_id,
            display_name,
            dim_no,
            point_no,
            source_sheet: sheet.into(),
            dist_type,
            lsl,
            nominal,
            usl,
            samples,
            unit_ids,
        });
    }

    if items.is_empty() { None } else { Some(items) }
}

pub fn load_cpk_vendor(
    vendor_id: &str,
    vendor_name: &str,
    file_name: &str,
    bytes: &[u8],
) -> Result<CpkDataset, String> {
    let mut items: IndexMap<String, CpkItem> = IndexMap::new();
    let mut issues = Vec::new();
    let mut buckets = HashMap::new();
    let mut loaded_sheets = Vec::new();
    let mut format_type = "rev7_22";

    let opened = open_workbook_auto_from_rs(Cursor::new(bytes));
    if let Ok(mut wb) = opened {
        let sheet_names = wb.sheet_names().to_vec();
        for sname in &sheet_names {
            let Ok(range) = wb.worksheet_range(sname) else { continue };
            let mut grid = range_to_string_matrix(&range);
            if grid.is_empty() {
                continue;
            }
            let merges = match wb {
                Sheets::Xlsx(ref mut x) => x
                    .worksheet_merge_cells(sname)
                    .and_then(Result::ok)
                    .unwrap_or_default(),
                Sheets::Xls(ref x) => x.worksheet_merge_cells(sname).unwrap_or_default(),
                _ => Vec::new(),
            };
            expand_merges_into_grid(&mut grid, &merges, 80);

            // Track native Excel error cells aligned to A1
            let (r0, c0) = range.start().map(|(r, c)| (r as usize, c as usize)).unwrap_or((0, 0));
            let mut raw_is_err: Vec<Vec<bool>> = vec![Vec::new(); r0];
            for row in range.rows() {
                let mut er = vec![false; c0];
                for cell in row {
                    er.push(matches!(cell, Data::Error(_)));
                }
                raw_is_err.push(er);
            }

            if let Some(sheet_items) =
                parse_rev722_sheet(sname, &grid, &raw_is_err, &mut issues, &mut buckets)
            {
                loaded_sheets.push(sname.clone());
                for mut it in sheet_items {
                    if items.contains_key(&it.fai_key) {
                        it.fai_key = format!("{} [{}]", it.fai_key, sname);
                    }
                    items.insert(it.fai_key.clone(), it);
                }
            }
        }
    }

    // Flat fallback via io.rs when no Rev 7-22 anchors are found
    if items.is_empty() {
        format_type = "flat";
        let tbl = match crate::io::parse_excel_bytes_opts(bytes, None, vendor_name, None, true, "") {
            Ok((t, _, _)) => t,
            Err(_) => parse_delimited_bytes(bytes, None, vendor_name)?,
        };
        loaded_sheets.push(tbl.name.clone());
        let sn_col = tbl.columns.iter().find(|c| is_strict_sn_col(&c.name));
        for col in &tbl.columns {
            if !col.is_numeric() {
                continue;
            }
            let sp = tbl.specs.get(&col.name);
            let mut samples = Vec::new();
            let mut unit_ids = Vec::new();
            for r in 0..tbl.row_count {
                let v = col.get_f64(r);
                if v.is_finite() {
                    samples.push(v);
                    unit_ids.push(
                        sn_col
                            .map(|sc| sc.get_str(r))
                            .filter(|s| !s.is_empty())
                            .unwrap_or_else(|| format!("R{}", r + 1)),
                    );
                }
            }
            let gid = format!("{}::{}", tbl.name, col.name);
            items.insert(
                col.name.clone(),
                CpkItem {
                    fai_key: col.name.clone(),
                    group_id: gid,
                    display_name: col.name.clone(),
                    dim_no: col.name.clone(),
                    point_no: col.name.clone(),
                    source_sheet: tbl.name.clone(),
                    dist_type: String::new(),
                    lsl: sp.and_then(|s| s.lsl),
                    nominal: sp.and_then(|s| s.nominal),
                    usl: sp.and_then(|s| s.usl),
                    samples,
                    unit_ids,
                },
            );
        }
    }

    Ok(CpkDataset {
        vendor_id: vendor_id.into(),
        vendor_name: vendor_name.into(),
        file_name: file_name.into(),
        format_type: format_type.into(),
        sheets: loaded_sheets,
        items,
        health_issues: issues,
    })
}

pub fn compute_cpk_point_stats(
    item: &CpkItem,
    vendor_id: &str,
    vendor_name: &str,
    match_excel_min_cpk: bool,
) -> CpkVendorPointStats {
    let mut vals: Vec<f64> = item.samples.iter().copied().filter(|v| v.is_finite()).collect();
    let n = vals.len();
    let oos_count = vals
        .iter()
        .filter(|&&v| {
            item.lsl.is_some_and(|l| v < l) || item.usl.is_some_and(|u| v > u)
        })
        .count();
    let oos_pct = if n > 0 { oos_count as f64 * 100.0 / n as f64 } else { 0.0 };

    if n == 0 {
        return CpkVendorPointStats {
            vendor_id: vendor_id.into(),
            vendor_name: vendor_name.into(),
            n: 0,
            mean: None,
            std: None,
            min: None,
            max: None,
            q1: None,
            median: None,
            q3: None,
            whisker_low: None,
            whisker_high: None,
            outliers: Vec::new(),
            samples: Vec::new(),
            unit_ids: Vec::new(),
            cp: None,
            cpkl: None,
            cpku: None,
            cpk: None,
            ppk: None,
            oos_count: 0,
            oos_pct: 0.0,
        };
    }

    let mu = mean_f64(&vals);
    vals.sort_by(cmp_f64_total);
    let vmin = vals[0];
    let vmax = vals[n - 1];
    let sd = if n < 2 {
        f64::NAN
    } else if (vmax - vmin).abs() == 0.0 {
        0.0
    } else {
        var_two_pass(&vals, mu, 1).sqrt()
    };

    let q1 = quantile_sorted_linear(&vals, 0.25);
    let med = quantile_sorted_linear(&vals, 0.5);
    let q3 = quantile_sorted_linear(&vals, 0.75);
    let iqr = q3 - q1;
    let lo_f = q1 - 1.5 * iqr;
    let hi_f = q3 + 1.5 * iqr;
    let w_lo = vals.iter().copied().find(|&v| v >= lo_f).unwrap_or(vmin);
    let w_hi = vals.iter().rev().copied().find(|&v| v <= hi_f).unwrap_or(vmax);
    let outliers: Vec<f64> = vals
        .iter()
        .copied()
        .filter(|&v| v < lo_f || v > hi_f)
        .take(50)
        .collect();

    let (cp, cpkl, cpku, cpk) = if sd.is_finite() && sd > 0.0 {
        let l = item.lsl.map(|lsl| (mu - lsl) / (3.0 * sd));
        let u = item.usl.map(|usl| (usl - mu) / (3.0 * sd));
        let mode = classify_dist_mode(&item.dist_type);
        if match_excel_min_cpk {
            let c = match (l, u) {
                (Some(a), Some(b)) => Some(a.min(b)),
                (Some(a), None) => Some(a),
                (None, Some(b)) => Some(b),
                (None, None) => None,
            };
            let cp_v = match (item.lsl, item.usl) {
                (Some(lsl), Some(usl)) => Some((usl - lsl) / (6.0 * sd)),
                _ => None,
            };
            (cp_v, l, u, c)
        } else if mode == "single_usl" {
            (None, l, u, u)
        } else if mode == "single_lsl" {
            (None, l, u, l)
        } else {
            let c = match (l, u) {
                (Some(a), Some(b)) => Some(a.min(b)),
                (Some(a), None) => Some(a),
                (None, Some(b)) => Some(b),
                (None, None) => None,
            };
            let cp_v = match (item.lsl, item.usl) {
                (Some(lsl), Some(usl)) => Some((usl - lsl) / (6.0 * sd)),
                _ => None,
            };
            (cp_v, l, u, c)
        }
    } else {
        (None, None, None, None)
    };

    CpkVendorPointStats {
        vendor_id: vendor_id.into(),
        vendor_name: vendor_name.into(),
        n,
        mean: mu.is_finite().then_some(mu),
        std: sd.is_finite().then_some(sd),
        min: Some(vmin),
        max: Some(vmax),
        q1: Some(q1),
        median: Some(med),
        q3: Some(q3),
        whisker_low: Some(w_lo),
        whisker_high: Some(w_hi),
        outliers,
        samples: item.samples.iter().copied().filter(|v| v.is_finite()).take(400).collect(),
        unit_ids: item.unit_ids.iter().take(400).cloned().collect(),
        cp,
        cpkl,
        cpku,
        cpk,
        ppk: cpk,
        oos_count,
        oos_pct,
    }
}

pub fn build_cpk_comparison(
    vendors: &IndexMap<String, CpkDataset>,
    sheet_filter: Option<&str>,
    match_excel_min_cpk: bool,
    selected_group_id: Option<&str>,
) -> CpkComparisonResult {
    let mut sheet_set: IndexMap<String, ()> = IndexMap::new();
    let mut vendor_metas = Vec::with_capacity(vendors.len());
    let mut all_issues = Vec::new();
    for ds in vendors.values() {
        for s in &ds.sheets {
            sheet_set.insert(s.clone(), ());
        }
        vendor_metas.push(CpkVendorMeta {
            id: ds.vendor_id.clone(),
            name: ds.vendor_name.clone(),
            format_type: ds.format_type.clone(),
            sheets: ds.sheets.clone(),
            item_count: ds.items.len(),
            issue_count: ds.health_issues.len(),
        });
        all_issues.extend(ds.health_issues.iter().cloned());
    }
    let sheets: Vec<String> = sheet_set.into_keys().collect();
    let sf = sheet_filter.filter(|s| !s.is_empty() && *s != "All");

    // Group items by group_id across vendors
    let mut group_items: IndexMap<String, Vec<(&CpkDataset, &CpkItem)>> = IndexMap::new();
    for ds in vendors.values() {
        for it in ds.items.values() {
            if let Some(target_s) = sf {
                if it.source_sheet != target_s {
                    continue;
                }
            }
            group_items.entry(it.group_id.clone()).or_default().push((ds, it));
        }
    }

    let mut groups = Vec::with_capacity(group_items.len());
    for (gid, entries) in &group_items {
        let first = entries[0].1;
        let mut pts = HashSet::new();
        let mut vs = IndexMap::new();
        let mut min_cpk = f64::INFINITY;
        for (ds, it) in entries {
            pts.insert(&it.fai_key);
            vs.insert(ds.vendor_name.clone(), ());
            let st = compute_cpk_point_stats(it, &ds.vendor_id, &ds.vendor_name, match_excel_min_cpk);
            if let Some(c) = st.cpk {
                min_cpk = min_cpk.min(c);
            }
        }
        let status = if !min_cpk.is_finite() || min_cpk >= 1.33 {
            "PASS"
        } else if min_cpk >= 1.0 {
            "WATCH"
        } else {
            "FAIL"
        };
        groups.push(CpkGroupSummary {
            group_id: gid.clone(),
            display_name: first.display_name.clone(),
            dim_no: first.dim_no.clone(),
            source_sheet: first.source_sheet.clone(),
            point_count: pts.len(),
            dist_type: first.dist_type.clone(),
            status: status.into(),
            vendors_present: vs.into_keys().collect(),
        });
    }

    let target_gid = selected_group_id
        .filter(|g| group_items.contains_key(*g))
        .or_else(|| groups.first().map(|g| g.group_id.as_str()));

    let active_group = target_gid.map(|gid| {
        let entries = &group_items[gid];
        let first = entries[0].1;
        let mut by_point: IndexMap<String, Vec<CpkVendorPointStats>> = IndexMap::new();
        for (ds, it) in entries {
            let lbl = if !it.point_no.is_empty() {
                it.point_no.clone()
            } else {
                it.fai_key.clone()
            };
            by_point.entry(lbl).or_default().push(compute_cpk_point_stats(
                it,
                &ds.vendor_id,
                &ds.vendor_name,
                match_excel_min_cpk,
            ));
        }
        let points = by_point
            .into_iter()
            .map(|(point_label, vendors)| CpkPointCompare { point_label, vendors })
            .collect();
        CpkActiveGroup {
            group_id: gid.into(),
            display_name: first.display_name.clone(),
            lsl: first.lsl,
            nominal: first.nominal,
            usl: first.usl,
            dist_type: first.dist_type.clone(),
            points,
        }
    });

    CpkComparisonResult {
        vendors: vendor_metas,
        sheets,
        groups,
        active_group,
        health_issues: all_issues,
    }
}

fn fmt_opt(v: Option<f64>, dec: usize) -> String {
    v.filter(|x| x.is_finite()).map(|x| format!("{x:.dec$}")).unwrap_or_default()
}

pub fn export_cpk_comparison(
    vendors: &IndexMap<String, CpkDataset>,
    format: &str,
    match_excel_min_cpk: bool,
) -> Result<Vec<u8>, String> {
    let cmp = build_cpk_comparison(vendors, None, match_excel_min_cpk, None);
    let mut headers = vec![
        "Group".to_string(),
        "Sheet".to_string(),
        "Point".to_string(),
        "Vendor".to_string(),
        "Dist Type".to_string(),
        "LSL".to_string(),
        "Nominal".to_string(),
        "USL".to_string(),
        "N".to_string(),
        "Mean".to_string(),
        "Std Dev".to_string(),
        "Cp".to_string(),
        "CpkL".to_string(),
        "CpkU".to_string(),
        "Cpk".to_string(),
        "OOS %".to_string(),
    ];
    let mut rows = Vec::new();
    for g in &cmp.groups {
        let detail = build_cpk_comparison(vendors, None, match_excel_min_cpk, Some(&g.group_id));
        if let Some(ag) = detail.active_group {
            for pt in &ag.points {
                for v in &pt.vendors {
                    rows.push(vec![
                        ag.display_name.clone(),
                        g.source_sheet.clone(),
                        pt.point_label.clone(),
                        v.vendor_name.clone(),
                        ag.dist_type.clone(),
                        fmt_opt(ag.lsl, 4),
                        fmt_opt(ag.nominal, 4),
                        fmt_opt(ag.usl, 4),
                        v.n.to_string(),
                        fmt_opt(v.mean, 4),
                        fmt_opt(v.std, 4),
                        fmt_opt(v.cp, 3),
                        fmt_opt(v.cpkl, 3),
                        fmt_opt(v.cpku, 3),
                        fmt_opt(v.cpk, 3),
                        format!("{:.2}%", v.oos_pct),
                    ]);
                }
            }
        }
    }

    if format.eq_ignore_ascii_case("csv") {
        let esc = |s: &str| {
            if s.contains([',', '"', '\n']) {
                format!("\"{}\"", s.replace('"', "\"\""))
            } else {
                s.to_string()
            }
        };
        let mut out = headers.iter().map(|h| esc(h)).collect::<Vec<_>>().join(",");
        out.push('\n');
        for r in &rows {
            out.push_str(&r.iter().map(|c| esc(c)).collect::<Vec<_>>().join(","));
            out.push('\n');
        }
        return Ok(out.into_bytes());
    }

    // Minimal 3-sheet XLSX: Summary Matrix, Formula Notes, Data Health Log
    let notes_h = vec!["Topic".to_string(), "Rule".to_string()];
    let notes_r = vec![
        vec!["Std Dev".into(), "Sample standard deviation (ddof=1); 0 when min==max; blank when N<2.".into()],
        vec!["Single-Sided".into(), if match_excel_min_cpk { "Match Excel MIN(CpkL, CpkU) across available limits.".into() } else { "SingleSide-USL uses Cpk=CpkU (Cp blank); SingleSide-LSL uses Cpk=CpkL (Cp blank).".into() }],
        vec!["Ppk".into(), "Equals overall Cpk on combined vendor sample set.".into()],
    ];
    let health_h = vec!["Severity".into(), "Category".into(), "Sheet".into(), "Row".into(), "Col".into(), "FAI Key".into(), "Message".into()];
    let health_r: Vec<Vec<String>> = cmp
        .health_issues
        .iter()
        .map(|h| vec![h.severity.clone(), h.category.clone(), h.sheet.clone(), h.row.to_string(), h.col.clone(), h.fai_key.clone(), h.message.clone()])
        .collect();

    let s1 = mini_xlsx_sheet(&std::mem::take(&mut headers), &rows);
    let s2 = mini_xlsx_sheet(&notes_h, &notes_r);
    let s3 = mini_xlsx_sheet(&health_h, &health_r);
    pack_multi_sheet_xlsx(&[("Summary Matrix", &s1), ("Formula Notes", &s2), ("Data Health Log", &s3)])
}

fn mini_xlsx_sheet(headers: &[String], rows: &[Vec<String>]) -> String {
    let mut xml = String::from(r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>"#);
    xml.push_str(r#"<row r="1">"#);
    for (ci, h) in headers.iter().enumerate() {
        xml.push_str(&format!(r#"<c r="{}1" t="inlineStr"><is><t>{}</t></is></c>"#, col_letter(ci), xml_escape(h)));
    }
    xml.push_str("</row>");
    for (ri, r) in rows.iter().enumerate() {
        let rnum = ri + 2;
        xml.push_str(&format!(r#"<row r="{rnum}">"#));
        for (ci, val) in r.iter().enumerate() {
            if val.is_empty() {
                continue;
            }
            if let Ok(fv) = val.parse::<f64>() {
                if fv.is_finite() {
                    xml.push_str(&format!(r#"<c r="{}{rnum}"><v>{fv}</v></c>"#, col_letter(ci)));
                    continue;
                }
            }
            xml.push_str(&format!(r#"<c r="{}{rnum}" t="inlineStr"><is><t>{}</t></is></c>"#, col_letter(ci), xml_escape(val)));
        }
        xml.push_str("</row>");
    }
    xml.push_str("</sheetData></worksheet>");
    xml
}

fn pack_multi_sheet_xlsx(sheets: &[(&str, &str)]) -> Result<Vec<u8>, String> {
    let mut cur = Cursor::new(Vec::new());
    let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
    let mut zw = ZipWriter::new(&mut cur);
    let mut overrides = String::new();
    let mut wb_sheets = String::new();
    let mut rels = String::new();
    for (i, &(name, _)) in sheets.iter().enumerate() {
        let n = i + 1;
        overrides.push_str(&format!(r#"<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>"#));
        wb_sheets.push_str(&format!(r#"<sheet name="{}" sheetId="{n}" r:id="rId{n}"/>"#, xml_escape(name)));
        rels.push_str(&format!(r#"<Relationship Id="rId{n}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{n}.xml"/>"#));
    }
    zw.start_file("[Content_Types].xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(format!(r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>{overrides}</Types>"#).as_bytes()).map_err(|e| e.to_string())?;
    zw.start_file("_rels/.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>"#).map_err(|e| e.to_string())?;
    zw.start_file("xl/workbook.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(format!(r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>{wb_sheets}</sheets></workbook>"#).as_bytes()).map_err(|e| e.to_string())?;
    zw.start_file("xl/_rels/workbook.xml.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(format!(r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}</Relationships>"#).as_bytes()).map_err(|e| e.to_string())?;
    for (i, &(_, xml)) in sheets.iter().enumerate() {
        zw.start_file(format!("xl/worksheets/sheet{}.xml", i + 1), opts).map_err(|e| e.to_string())?;
        zw.write_all(xml.as_bytes()).map_err(|e| e.to_string())?;
    }
    zw.finish().map_err(|e| e.to_string())?;
    Ok(cur.into_inner())
}

// ── B. Standalone Batch FA Units / Swap Test ─────────────────────────────────

/// Strict word-boundary SN detector: accepts SN/Serial/UnitID, rejects "Snapshot"/"Snippet".
pub fn is_strict_sn_col(name: &str) -> bool {
    let low = name.trim().to_ascii_lowercase();
    if low.contains("snapshot") || low.contains("snippet") {
        return false;
    }
    let words: Vec<&str> = low
        .split(|c: char| !c.is_ascii_alphanumeric())
        .filter(|w| !w.is_empty())
        .collect();
    if words.iter().any(|&w| matches!(w, "sn" | "serial" | "serialno" | "serialnumber" | "unitid" | "unitsn")) {
        return true;
    }
    let compact: String = words.concat();
    matches!(compact.as_str(), "sn" | "serial" | "serialno" | "serialnumber" | "unitid" | "unitsn")
}

/// Pure-Rust timestamp parser -> epoch milliseconds (supports ISO-8601, 29 explicit formats,
/// Excel serials 30000..70000 epoch 1899-12-30, fallback `file_mtime_ms`).
pub fn parse_timestamp_ms(raw: &str, file_mtime_ms: i64) -> i64 {
    let s = raw.trim();
    if s.is_empty() {
        return file_mtime_ms;
    }
    if let Ok(serial) = s.parse::<f64>() {
        if serial.is_finite() && (30_000.0..=70_000.0).contains(&serial) {
            // Days from 1899-12-30 to 1970-01-01 = 25569
            return ((serial - 25_569.0) * 86_400_000.0).round() as i64;
        }
    }
    // Extract digit groups across separators (-, /, ., space, T, :, Z)
    let nums: Vec<u32> = s
        .split(|c: char| !c.is_ascii_digit())
        .filter(|t| !t.is_empty())
        .filter_map(|t| t.parse::<u32>().ok())
        .collect();
    if nums.len() >= 3 {
        let (y, m, d) = if nums[0] >= 1900 && nums[0] <= 2100 {
            (nums[0] as i64, nums[1], nums[2])
        } else if nums[2] >= 1900 && nums[2] <= 2100 {
            // MM/DD/YYYY vs DD/MM/YYYY
            let (m, d) = if nums[0] > 12 { (nums[1], nums[0]) } else { (nums[0], nums[1]) };
            (nums[2] as i64, m, d)
        } else if nums[2] < 100 && nums[0] <= 31 && nums[1] <= 31 {
            let (m, d) = if nums[0] > 12 { (nums[1], nums[0]) } else { (nums[0], nums[1]) };
            (2000 + nums[2] as i64, m, d)
        } else {
            return file_mtime_ms;
        };
        if (1..=12).contains(&m) && (1..=31).contains(&d) {
            let mut hh = nums.get(3).copied().unwrap_or(0);
            let mm = nums.get(4).copied().unwrap_or(0);
            let ss = nums.get(5).copied().unwrap_or(0);
            let up = s.to_ascii_uppercase();
            if up.contains("PM") && hh < 12 {
                hh += 12;
            } else if up.contains("AM") && hh == 12 {
                hh = 0;
            }
            if hh < 24 && mm < 60 && ss < 60 {
                let days = days_from_civil(y, m, d);
                return days * 86_400_000 + (hh as i64) * 3_600_000 + (mm as i64) * 60_000 + (ss as i64) * 1000;
            }
        }
    }
    file_mtime_ms
}

fn days_from_civil(y: i64, m: u32, d: u32) -> i64 {
    let y = y - if m <= 2 { 1 } else { 0 };
    let era = y.div_euclid(400);
    let yoe = (y - era * 400) as u64;
    let m = m as u64;
    let d = d as u64;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + doe as i64 - 719_468
}

fn fmt_epoch_ms(ms: i64) -> String {
    let total_sec = ms.div_euclid(1000);
    let z = total_sec.div_euclid(86_400) + 719_468;
    let sod = total_sec.rem_euclid(86_400);
    let era = z.div_euclid(146_097);
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe as i64 + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = y + if m <= 2 { 1 } else { 0 };
    let hh = sod / 3600;
    let mm = (sod % 3600) / 60;
    let ss = sod % 60;
    format!("{y:04}-{m:02}-{d:02} {hh:02}:{mm:02}:{ss:02}")
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaRun {
    pub run_id: String,
    pub sn: String,
    pub timestamp_ms: i64,
    pub timestamp_str: String,
    pub default_label: String,
    pub custom_label: String,
    pub source_file: String,
    pub values_by_col: IndexMap<String, f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaMetricGroup {
    pub group_id: String,
    pub label: String,
    pub columns: Vec<String>,
    pub limits_by_col: IndexMap<String, crate::table::SpecLimit>,
}

#[derive(Debug, Clone, Default)]
pub struct FaWorkspace {
    pub file_names: Vec<String>,
    pub runs_by_sn: IndexMap<String, Vec<FaRun>>,
    pub specs: IndexMap<String, crate::table::SpecLimit>,
    pub all_numeric_cols: Vec<String>,
    pub issues: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaStateView {
    pub file_names: Vec<String>,
    pub sn_order: Vec<String>,
    pub sn_counts: IndexMap<String, usize>,
    pub runs_by_sn: IndexMap<String, Vec<FaRunView>>,
    pub metric_groups: Vec<FaMetricGroup>,
    pub issues: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaRunView {
    pub run_id: String,
    pub label: String,
    pub default_label: String,
    pub custom_label: String,
    pub timestamp_str: String,
    pub source_file: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaPaneRun {
    pub run_id: String,
    pub label: String,
    pub timestamp_str: String,
    pub values: Vec<Option<f64>>,
    pub is_fail: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaUnitPane {
    pub sn: String,
    pub runs: Vec<FaPaneRun>,
    pub factor_means: Vec<Option<f64>>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FaPanesResult {
    pub group_label: String,
    pub columns: Vec<String>,
    pub limits_by_col: IndexMap<String, crate::table::SpecLimit>,
    pub panes: Vec<FaUnitPane>,
}

impl FaWorkspace {
    pub fn clear(&mut self) {
        *self = Self::default();
    }

    pub fn add_file(&mut self, file_name: &str, bytes: &[u8], file_mtime_ms: i64) -> Result<(), String> {
        let tbl = match crate::io::parse_excel_bytes_opts(bytes, None, file_name, None, true, "") {
            Ok((t, _, _)) => t,
            Err(_) => parse_delimited_bytes(bytes, None, file_name)?,
        };
        if !self.file_names.iter().any(|n| n == file_name) {
            self.file_names.push(file_name.into());
        }
        // Merge embedded specs
        for (k, v) in &tbl.specs {
            self.specs.entry(k.clone()).or_insert_with(|| v.clone());
        }

        let sn_col = tbl
            .columns
            .iter()
            .find(|c| is_strict_sn_col(&c.name))
            .ok_or_else(|| format!("No valid SN/Serial column found in '{file_name}' (Snapshot/Snippet excluded)."))?;

        const TS_PRIO: &[&str] = &[
            "testtime", "starttime", "endtime", "timestamp", "datetime",
            "transdatetime", "inputdatetime", "measuretime", "measurementtime",
        ];
        let ts_col = TS_PRIO.iter().find_map(|p| {
            tbl.columns.iter().find(|c| {
                c.name.to_ascii_lowercase().chars().filter(|ch| ch.is_ascii_alphanumeric()).collect::<String>() == *p
            })
        });
        let date_col = tbl.columns.iter().find(|c| c.name.trim().eq_ignore_ascii_case("date"));
        let time_col = tbl.columns.iter().find(|c| c.name.trim().eq_ignore_ascii_case("time"));

        let num_cols: Vec<&crate::table::Column> = tbl
            .columns
            .iter()
            .filter(|c| c.is_numeric() && c.name != sn_col.name)
            .collect();
        for c in &num_cols {
            if !self.all_numeric_cols.iter().any(|x| x == &c.name) {
                self.all_numeric_cols.push(c.name.clone());
            }
        }

        for r in 0..tbl.row_count {
            let sn = sn_col.get_str(r).trim().to_string();
            if sn.is_empty() || classify_limit_marker(&sn).is_some() {
                continue;
            }
            let ts_raw = if let Some(tc) = ts_col {
                tc.get_str(r)
            } else if let (Some(dc), Some(tmc)) = (date_col, time_col) {
                format!("{} {}", dc.get_str(r), tmc.get_str(r))
            } else {
                String::new()
            };
            let ts_ms = parse_timestamp_ms(&ts_raw, file_mtime_ms);
            let ts_str = fmt_epoch_ms(ts_ms);

            let mut vals = IndexMap::new();
            for c in &num_cols {
                let v = c.get_f64(r);
                if v.is_finite() {
                    vals.insert(c.name.clone(), v);
                }
            }
            if vals.is_empty() {
                continue;
            }
            let list = self.runs_by_sn.entry(sn.clone()).or_default();
            // Deduplicate cumulative (SN, timestamp_ms) runs
            if let Some(existing) = list.iter_mut().find(|x| x.timestamp_ms == ts_ms) {
                for (k, v) in vals {
                    existing.values_by_col.insert(k, v);
                }
                continue;
            }
            let rid = format!("{sn}_{ts_ms}_{}", list.len());
            list.push(FaRun {
                run_id: rid,
                sn,
                timestamp_ms: ts_ms,
                timestamp_str: ts_str,
                default_label: String::new(),
                custom_label: String::new(),
                source_file: file_name.into(),
                values_by_col: vals,
            });
        }

        // Re-sort chronologically and assign T0, T1, T2... preserving user custom_label
        for runs in self.runs_by_sn.values_mut() {
            runs.sort_by_key(|r| r.timestamp_ms);
            for (idx, run) in runs.iter_mut().enumerate() {
                let def = format!("T{idx}");
                if run.custom_label.is_empty() || run.custom_label == run.default_label {
                    run.custom_label = def.clone();
                }
                run.default_label = def;
            }
        }
        Ok(())
    }

    pub fn rename_run(&mut self, sn: &str, run_id: &str, custom_label: &str) -> Result<(), String> {
        let runs = self
            .runs_by_sn
            .get_mut(sn)
            .ok_or_else(|| format!("Unknown SN: {sn}"))?;
        let r = runs
            .iter_mut()
            .find(|x| x.run_id == run_id)
            .ok_or_else(|| format!("Unknown run_id: {run_id}"))?;
        let clean = custom_label.trim();
        r.custom_label = if clean.is_empty() { r.default_label.clone() } else { clean.into() };
        Ok(())
    }

    pub fn metric_groups(&self) -> Vec<FaMetricGroup> {
        let mut by_pref: IndexMap<String, Vec<String>> = IndexMap::new();
        for col in &self.all_numeric_cols {
            let pref: String = col.chars().take_while(|c| c.is_ascii_digit() || *c == '.' || *c == '_').collect();
            let key = if pref.is_empty() { "All".to_string() } else { pref.trim_end_matches('_').to_string() };
            by_pref.entry(key).or_default().push(col.clone());
        }
        let mut groups: Vec<FaMetricGroup> = by_pref
            .into_iter()
            .map(|(k, cols)| {
                let mut limits_by_col = IndexMap::new();
                for c in &cols {
                    if let Some(sp) = self.specs.get(c) {
                        limits_by_col.insert(c.clone(), sp.clone());
                    }
                }
                FaMetricGroup {
                    group_id: k.clone(),
                    label: format!("{k} ({} cols)", cols.len()),
                    columns: cols,
                    limits_by_col,
                }
            })
            .collect();
        // Rank groups WITH specs first
        groups.sort_by_key(|g| (g.limits_by_col.is_empty(), g.group_id.clone()));
        groups
    }

    pub fn state_view(&self) -> FaStateView {
        let mut sn_order: Vec<String> = self.runs_by_sn.keys().cloned().collect();
        sn_order.sort();
        let mut sn_counts = IndexMap::new();
        let mut runs_view = IndexMap::new();
        for sn in &sn_order {
            let rs = &self.runs_by_sn[sn];
            sn_counts.insert(sn.clone(), rs.len());
            runs_view.insert(
                sn.clone(),
                rs.iter()
                    .map(|r| FaRunView {
                        run_id: r.run_id.clone(),
                        label: if r.custom_label.is_empty() { r.default_label.clone() } else { r.custom_label.clone() },
                        default_label: r.default_label.clone(),
                        custom_label: r.custom_label.clone(),
                        timestamp_str: r.timestamp_str.clone(),
                        source_file: r.source_file.clone(),
                    })
                    .collect(),
            );
        }
        FaStateView {
            file_names: self.file_names.clone(),
            sn_order,
            sn_counts,
            runs_by_sn: runs_view,
            metric_groups: self.metric_groups(),
            issues: self.issues.clone(),
        }
    }

    pub fn query_panes(
        &self,
        sns: &[String],
        group_id: &str,
        spec_override: Option<&crate::table::SpecLimit>,
    ) -> Result<FaPanesResult, String> {
        let groups = self.metric_groups();
        let grp = groups
            .into_iter()
            .find(|g| g.group_id == group_id)
            .ok_or_else(|| format!("Unknown FA metric group: {group_id}"))?;
        let target_sns: Vec<String> = if sns.is_empty() {
            self.runs_by_sn.keys().take(4).cloned().collect()
        } else {
            sns.to_vec()
        };
        let mut limits = grp.limits_by_col.clone();
        if let Some(ov) = spec_override {
            if ov.lsl.is_some() || ov.nominal.is_some() || ov.usl.is_some() {
                for c in &grp.columns {
                    limits.insert(c.clone(), ov.clone());
                }
            }
        }
        let mut panes = Vec::new();
        for sn in target_sns {
            let Some(runs) = self.runs_by_sn.get(&sn) else { continue };
            let mut pruns = Vec::with_capacity(runs.len());
            let mut sums = vec![0.0f64; grp.columns.len()];
            let mut cnts = vec![0usize; grp.columns.len()];
            for r in runs {
                let mut is_fail = false;
                let values: Vec<Option<f64>> = grp
                    .columns
                    .iter()
                    .enumerate()
                    .map(|(ci, cname)| {
                        let v = r.values_by_col.get(cname).copied();
                        if let Some(fv) = v {
                            sums[ci] += fv;
                            cnts[ci] += 1;
                            if let Some(sp) = limits.get(cname) {
                                if sp.is_oos(fv) {
                                    is_fail = true;
                                }
                            }
                        }
                        v
                    })
                    .collect();
                pruns.push(FaPaneRun {
                    run_id: r.run_id.clone(),
                    label: if r.custom_label.is_empty() { r.default_label.clone() } else { r.custom_label.clone() },
                    timestamp_str: r.timestamp_str.clone(),
                    values,
                    is_fail,
                });
            }
            let factor_means: Vec<Option<f64>> = (0..grp.columns.len())
                .map(|ci| if cnts[ci] > 0 { Some(sums[ci] / cnts[ci] as f64) } else { None })
                .collect();
            panes.push(FaUnitPane { sn, runs: pruns, factor_means });
        }
        Ok(FaPanesResult {
            group_label: grp.label,
            columns: grp.columns,
            limits_by_col: limits,
            panes,
        })
    }

    pub fn export_csv(&self, sns: Option<&[String]>, group_id: Option<&str>) -> Vec<u8> {
        let cols: Vec<String> = match group_id.filter(|g| !g.is_empty()) {
            Some(gid) => self
                .metric_groups()
                .into_iter()
                .find(|g| g.group_id == gid)
                .map(|g| g.columns)
                .unwrap_or_else(|| self.all_numeric_cols.clone()),
            None => self.all_numeric_cols.clone(),
        };
        let keep: Option<HashSet<&str>> = sns
            .filter(|s| !s.is_empty())
            .map(|s| s.iter().map(String::as_str).collect());
        let mut out = String::from("SN,Run Label,Timestamp,Source File");
        for c in &cols {
            out.push(',');
            out.push_str(c);
        }
        out.push('\n');
        for (sn, runs) in &self.runs_by_sn {
            if let Some(ref ks) = keep {
                if !ks.contains(sn.as_str()) {
                    continue;
                }
            }
            for r in runs {
                let lbl = if r.custom_label.is_empty() { &r.default_label } else { &r.custom_label };
                out.push_str(&format!("{sn},\"{lbl}\",{},{}" , r.timestamp_str, r.source_file));
                for c in &cols {
                    out.push(',');
                    if let Some(v) = r.values_by_col.get(c) {
                        out.push_str(&format!("{v}"));
                    }
                }
                out.push('\n');
            }
        }
        out.into_bytes()
    }
}

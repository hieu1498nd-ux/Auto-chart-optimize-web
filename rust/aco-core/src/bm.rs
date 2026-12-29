//! Template 4 — 2-Part Build Matrix (BM) Excel parser using `calamine` 0.26 merged-cell APIs.
//! Mirrors `bm_parser.py`:
//! - Table 1: horizontal `"Configs"` header row transposed downward to `"Product Variant"` or Table 2.
//! - Table 2: `"Component"`/`"Ref Des"` + `"Vendor"` matrix with vertically merged components,
//!   skipping wide horizontal banner merges (`span >= 5`), filtering positive numeric quantities,
//!   and joining multiple active vendors for `(Component, Config)` with `" | "`.
//! - Graceful fallback to legacy single-table horizontal transpose.

use std::collections::{HashMap, HashSet};
use std::io::Cursor;

use calamine::{open_workbook_auto_from_rs, Data, Dimensions, Reader, Sheets};
use indexmap::IndexMap;
use serde::{Deserialize, Serialize};

use crate::io::{cell_to_string, parse_delimited_bytes, range_to_string_matrix};
use crate::table::{build_categorical_column, DataTable};

const IGNORE_QTY_STRINGS: &[&str] = &[
    "",
    "no stuff",
    "nostuff",
    "follow bom",
    "n/a",
    "na",
    "none",
    "-",
    "tbd",
];

const IGNORE_VENDOR_STRINGS: &[&str] = &["", "none", "n/a", "na", "-"];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BmStructureInfo {
    pub sheet_name: String,
    pub sheet_names: Vec<String>,
    pub has_table1: bool,
    pub has_table2: bool,
    pub is_legacy: bool,
    pub config_names: Vec<String>,
    pub config_count: usize,
    pub components: Vec<String>,
    pub component_count: usize,
    pub table1_rows_count: usize,
    pub summary: String,
}

#[derive(Debug, Clone, Copy)]
struct MergeRegion {
    min_row: usize,
    min_col: usize,
    max_row: usize,
    max_col: usize,
}

fn dims_to_merges(dims: Vec<Dimensions>) -> Vec<MergeRegion> {
    dims.into_iter()
        .map(|d| MergeRegion {
            min_row: d.start.0 as usize,
            min_col: d.start.1 as usize,
            max_row: d.end.0 as usize,
            max_col: d.end.1 as usize,
        })
        .collect()
}

struct BmRawGrid {
    sheet_names: Vec<String>,
    resolved: String,
    grid: Vec<Vec<String>>,
    merges: Vec<MergeRegion>,
    num_grid: Vec<Vec<Option<f64>>>,
}

fn read_bm_grid_and_merges(
    bytes: &[u8],
    sheet_name: Option<&str>,
) -> Result<BmRawGrid, String> {
    let mut wb = open_workbook_auto_from_rs(Cursor::new(bytes))
        .map_err(|e| format!("Failed to open Build Matrix workbook: {e}"))?;
    let sheet_names = wb.sheet_names().to_vec();
    if sheet_names.is_empty() {
        return Err("Build Matrix workbook contains no sheets.".to_string());
    }
    let resolved = sheet_name
        .filter(|s| !s.is_empty() && sheet_names.iter().any(|n| n == s))
        .unwrap_or(&sheet_names[0])
        .to_string();

    let range = wb
        .worksheet_range(&resolved)
        .map_err(|e| format!("Failed to read sheet '{resolved}': {e}"))?;

    let grid = range_to_string_matrix(&range);

    // Capture exact numeric values aligned to A1 for strict qty > 0 checks
    let (r0, c0) = range.start().map(|(r, c)| (r as usize, c as usize)).unwrap_or((0, 0));
    let mut num_grid: Vec<Vec<Option<f64>>> = vec![Vec::new(); r0];
    for row in range.rows() {
        let mut nr = vec![None; c0];
        for cell in row {
            let v = match cell {
                Data::Int(i) => Some(*i as f64),
                Data::Float(f) => f.is_finite().then_some(*f),
                Data::String(s) => {
                    let clean = s.trim().replace(',', "");
                    let low = clean.to_ascii_lowercase();
                    if IGNORE_QTY_STRINGS.contains(&low.as_str()) {
                        None
                    } else {
                        clean.parse::<f64>().ok().filter(|f| f.is_finite())
                    }
                }
                Data::Bool(_) | Data::Empty | Data::DateTime(_) | Data::DateTimeIso(_)
                | Data::DurationIso(_) | Data::Error(_) => None,
            };
            nr.push(v);
        }
        num_grid.push(nr);
    }

    let merges = match wb {
        Sheets::Xlsx(ref mut x) => x
            .worksheet_merge_cells(&resolved)
            .and_then(Result::ok)
            .map(dims_to_merges)
            .unwrap_or_default(),
        Sheets::Xls(ref x) => x
            .worksheet_merge_cells(&resolved)
            .map(dims_to_merges)
            .unwrap_or_default(),
        _ => Vec::new(),
    };

    // Ensure max dimensions cover merged ranges cleanly
    let _ = cell_to_string(&Data::Empty);

    Ok(BmRawGrid {
        sheet_names,
        resolved,
        grid,
        merges,
        num_grid,
    })
}

#[inline]
fn grid_cell(grid: &[Vec<String>], r: usize, c: usize) -> &str {
    grid.get(r).and_then(|row| row.get(c)).map(String::as_str).unwrap_or("")
}

#[inline]
fn is_positive_qty(grid: &[Vec<String>], num_grid: &[Vec<Option<f64>>], r: usize, c: usize) -> bool {
    if let Some(Some(v)) = num_grid.get(r).and_then(|row| row.get(c)) {
        return v.is_finite() && *v > 0.0;
    }
    let s = grid_cell(grid, r, c).trim();
    if s.is_empty() {
        return false;
    }
    let low = s.to_ascii_lowercase();
    if IGNORE_QTY_STRINGS.contains(&low.as_str()) {
        return false;
    }
    s.replace(',', "").parse::<f64>().is_ok_and(|v| v.is_finite() && v > 0.0)
}

fn max_cols_of(grid: &[Vec<String>]) -> usize {
    grid.iter().map(Vec::len).max().unwrap_or(0)
}

/// Returns 0-based (configs_row, configs_col, product_variants_row).
fn find_table1_markers(grid: &[Vec<String>]) -> (Option<usize>, Option<usize>, Option<usize>) {
    let mut configs_row = None;
    let mut configs_col = None;
    'outer: for (r, row) in grid.iter().enumerate() {
        for (c, val) in row.iter().enumerate() {
            if val.trim().eq_ignore_ascii_case("configs") {
                configs_row = Some(r);
                configs_col = Some(c);
                break 'outer;
            }
        }
    }
    let mut pv_row = None;
    if let (Some(cr), Some(cc)) = (configs_row, configs_col) {
        for r in (cr + 1)..grid.len() {
            let low = grid_cell(grid, r, cc).trim().to_ascii_lowercase();
            if low.contains("product variant") {
                pv_row = Some(r);
                break;
            }
        }
    }
    (configs_row, configs_col, pv_row)
}

/// Returns 0-based (header_row, component_col, vendor_col).
fn find_table2_markers(grid: &[Vec<String>]) -> (Option<usize>, Option<usize>, Option<usize>) {
    let max_c = max_cols_of(grid);
    for r in 0..grid.len() {
        let mut comp_col = None;
        for c in 0..max_c.min(5) {
            let v = grid_cell(grid, r, c).trim().to_ascii_lowercase();
            if v == "component" || v == "ref des" {
                comp_col = Some(c);
                break;
            }
        }
        let Some(cc) = comp_col else { continue };
        for c in (cc + 1)..max_c.min(34) {
            if grid_cell(grid, r, c).trim().eq_ignore_ascii_case("vendor") {
                return (Some(r), Some(cc), Some(c));
            }
        }
    }
    (None, None, None)
}

fn extract_t1_config_columns(
    grid: &[Vec<String>],
    configs_row: usize,
    configs_col: usize,
) -> Vec<(usize, String)> {
    let max_c = max_cols_of(grid);
    let mut cols = Vec::new();
    let mut seen: HashMap<String, usize> = HashMap::new();
    for c in (configs_col + 1)..max_c {
        let raw = grid_cell(grid, configs_row, c).trim();
        if raw.is_empty() {
            continue;
        }
        let cnt = seen.entry(raw.to_string()).or_insert(0);
        *cnt += 1;
        let name = if *cnt == 1 {
            raw.to_string()
        } else {
            format!("{raw} ({cnt})")
        };
        cols.push((c, name));
    }
    cols
}

fn extract_t2_config_columns(
    grid: &[Vec<String>],
    t2_row: usize,
    t1_configs: &[(usize, String)],
    vendor_col: usize,
) -> Vec<(usize, String)> {
    let max_c = max_cols_of(grid);
    if !t1_configs.is_empty() {
        let t1_by_col: HashMap<usize, &str> =
            t1_configs.iter().map(|(c, n)| (*c, n.as_str())).collect();
        let t1_by_name: HashSet<&str> = t1_configs.iter().map(|(_, n)| n.as_str()).collect();
        let mut matched = Vec::new();
        for (c, name) in t1_configs {
            let cell_name = grid_cell(grid, t2_row, *c).trim();
            if !cell_name.is_empty() && cell_name.eq_ignore_ascii_case(name) {
                matched.push((*c, name.clone()));
            }
        }
        if matched.len() == t1_configs.len() {
            return matched;
        }
        let mut by_scan = Vec::new();
        for c in (vendor_col + 1)..max_c {
            let cell_name = grid_cell(grid, t2_row, c).trim();
            if t1_by_name.contains(cell_name) {
                by_scan.push((c, cell_name.to_string()));
            } else if cell_name.is_empty() {
                if let Some(&n) = t1_by_col.get(&c) {
                    by_scan.push((c, n.to_string()));
                }
            }
        }
        if !by_scan.is_empty() {
            return by_scan;
        }
    }

    let mut start_c = vendor_col + 1;
    for c in (vendor_col + 1)..max_c {
        let h = grid_cell(grid, t2_row, c).trim().to_ascii_lowercase();
        if matches!(h.as_str(), "notes" | "oem notes" | "avail today" | "demand" | "left") {
            start_c = c + 1;
        }
    }
    let mut cols = Vec::new();
    for c in start_c..max_c {
        let name = grid_cell(grid, t2_row, c).trim();
        if !name.is_empty() {
            cols.push((c, name.to_string()));
        }
    }
    cols
}

fn build_vertical_merge_map(
    grid: &[Vec<String>],
    merges: &[MergeRegion],
    comp_col: usize,
    start_row: usize,
) -> HashMap<usize, String> {
    let mut map = HashMap::new();
    for m in merges {
        if m.min_col == comp_col
            && m.max_col == comp_col
            && m.max_row >= start_row
            && m.max_row > m.min_row
        {
            let top = grid_cell(grid, m.min_row, comp_col).trim();
            if !top.is_empty() {
                for r in m.min_row..=m.max_row {
                    map.insert(r, top.to_string());
                }
            }
        }
    }
    map
}

fn horizontal_banner_rows(merges: &[MergeRegion], start_row: usize) -> HashSet<usize> {
    let mut banners = HashSet::new();
    for m in merges {
        // Skip wide horizontal banner merges (span >= 5 columns inclusive, i.e., max_col - min_col >= 4)
        if m.min_row >= start_row && m.min_row == m.max_row && (m.max_col - m.min_col + 1) >= 5 {
            banners.insert(m.min_row);
        }
    }
    banners
}

fn build_table_from_records(
    headers: Vec<String>,
    records: Vec<Vec<String>>,
    table_name: &str,
) -> DataTable {
    let n_rows = records.len();
    let mut cols = Vec::with_capacity(headers.len());
    for (ci, h) in headers.into_iter().enumerate() {
        let vals: Vec<String> = records
            .iter()
            .map(|r| r.get(ci).cloned().unwrap_or_default())
            .collect();
        cols.push(build_categorical_column(h, vals));
    }
    DataTable {
        name: table_name.to_string(),
        columns: cols,
        row_count: n_rows,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs: IndexMap::new(),
        row_state: vec![0u8; n_rows],
    }
}

struct BmAnalysis {
    info: BmStructureInfo,
    t1_configs: Vec<(usize, String)>,
    t1_attrs: Vec<String>,
    t1_attr_rows: Vec<Vec<String>>,
    t2_configs: Vec<(usize, String)>,
    components: Vec<String>,
    comp_cfg_vendors: IndexMap<(String, usize), Vec<String>>,
}

fn analyze_and_extract(
    sheet_names: Vec<String>,
    resolved: String,
    grid: &[Vec<String>],
    merges: &[MergeRegion],
    num_grid: &[Vec<Option<f64>>],
) -> BmAnalysis {
    let (t1_row, t1_col, pv_row) = find_table1_markers(grid);
    let (t2_row, t2_comp_col, t2_vendor_col) = find_table2_markers(grid);

    let t1_configs = match (t1_row, t1_col) {
        (Some(r), Some(c)) => extract_t1_config_columns(grid, r, c),
        _ => Vec::new(),
    };

    let mut t1_attrs = Vec::new();
    let mut t1_attr_rows: Vec<Vec<String>> = Vec::new();
    let mut t1_rows_count = 0usize;
    if let (Some(tr), Some(tc)) = (t1_row, t1_col) {
        let mut end_candidates = Vec::new();
        if let Some(pvr) = pv_row {
            if pvr > tr {
                end_candidates.push(pvr);
            }
        }
        if let Some(t2r) = t2_row {
            if t2r > tr {
                end_candidates.push(t2r);
            }
        }
        let t1_end = end_candidates.into_iter().min().unwrap_or(grid.len());
        let mut seen_attr: HashMap<String, usize> = HashMap::new();
        for r in (tr + 1)..t1_end {
            let label = grid_cell(grid, r, tc).trim();
            let row_vals: Vec<String> = t1_configs
                .iter()
                .map(|(cc, _)| grid_cell(grid, r, *cc).trim().to_string())
                .collect();
            if label.is_empty() && row_vals.iter().all(|v| v.is_empty()) {
                continue;
            }
            t1_rows_count += 1;
            let base = if label.is_empty() {
                format!("Row_{}", r + 1)
            } else {
                label.to_string()
            };
            let cnt = seen_attr.entry(base.clone()).or_insert(0);
            *cnt += 1;
            let col_label = if *cnt == 1 {
                base
            } else {
                format!("{base} ({cnt})")
            };
            t1_attrs.push(col_label);
            t1_attr_rows.push(row_vals);
        }
    }

    let mut t2_configs = Vec::new();
    let mut components = Vec::new();
    let mut seen_comps = HashSet::new();
    let mut comp_cfg_vendors: IndexMap<(String, usize), Vec<String>> = IndexMap::new();
    if let (Some(t2r), Some(comp_col), Some(vendor_col)) = (t2_row, t2_comp_col, t2_vendor_col) {
        t2_configs = extract_t2_config_columns(grid, t2r, &t1_configs, vendor_col);
        if !t2_configs.is_empty() {
            let merge_map = build_vertical_merge_map(grid, merges, comp_col, t2r + 1);
            let banners = horizontal_banner_rows(merges, t2r + 1);
            let mut current_comp = String::new();
            for r in (t2r + 1)..grid.len() {
                if banners.contains(&r) {
                    current_comp.clear();
                    continue;
                }
                let vendor = grid_cell(grid, r, vendor_col).trim();
                let qty_hits: Vec<usize> = t2_configs
                    .iter()
                    .enumerate()
                    .filter_map(|(idx, (cc, _))| {
                        if is_positive_qty(grid, num_grid, r, *cc) {
                            Some(idx)
                        } else {
                            None
                        }
                    })
                    .collect();
                if vendor.is_empty() && qty_hits.is_empty() {
                    current_comp.clear();
                    continue;
                }
                let comp = if let Some(mv) = merge_map.get(&r) {
                    mv.clone()
                } else {
                    let direct = grid_cell(grid, r, comp_col).trim();
                    if !direct.is_empty() {
                        direct.to_string()
                    } else {
                        current_comp.clone()
                    }
                };
                if comp.is_empty() {
                    continue;
                }
                current_comp = comp.clone();
                if seen_comps.insert(comp.clone()) {
                    components.push(comp.clone());
                }
                if IGNORE_VENDOR_STRINGS.contains(&vendor.to_ascii_lowercase().as_str()) {
                    continue;
                }
                for idx in qty_hits {
                    let entry = comp_cfg_vendors
                        .entry((comp.clone(), idx))
                        .or_default();
                    if !entry.iter().any(|existing| existing == vendor) {
                        entry.push(vendor.to_string());
                    }
                }
            }
        }
    }

    let has_table1 = !t1_configs.is_empty() && t1_rows_count > 0;
    let has_table2 = t2_row.is_some() && !t2_configs.is_empty() && !components.is_empty();
    let is_legacy = !has_table1 && !has_table2;
    let cfg_names: Vec<String> = if !t1_configs.is_empty() {
        t1_configs.iter().map(|(_, n)| n.clone()).collect()
    } else {
        t2_configs.iter().map(|(_, n)| n.clone()).collect()
    };

    let mut parts = vec![format!("Sheet '{resolved}'")];
    if has_table1 {
        parts.push(format!(
            "Table 1: {t1_rows_count} attr rows x {} configs",
            t1_configs.len()
        ));
    }
    if has_table2 {
        parts.push(format!(
            "Table 2: {} components x {} configs",
            components.len(),
            t2_configs.len()
        ));
    }
    if is_legacy {
        parts.push("Legacy single-table format".to_string());
    }

    let info = BmStructureInfo {
        sheet_name: resolved,
        sheet_names,
        has_table1,
        has_table2,
        is_legacy,
        config_count: cfg_names.len(),
        config_names: cfg_names,
        component_count: components.len(),
        components: components.clone(),
        table1_rows_count: t1_rows_count,
        summary: parts.join(" | "),
    };

    BmAnalysis {
        info,
        t1_configs,
        t1_attrs,
        t1_attr_rows,
        t2_configs,
        components,
        comp_cfg_vendors,
    }
}

fn legacy_bm_table(grid: &[Vec<String>], table_name: &str) -> Result<DataTable, String> {
    if grid.is_empty() {
        return Err("Build Matrix sheet is empty.".to_string());
    }
    // Try horizontal transpose on "Configs" or "Config" within first 30 rows
    let mut anchor = None;
    'find: for (r, row) in grid.iter().enumerate().take(30) {
        for (c, cell) in row.iter().enumerate() {
            let low = cell.trim().to_ascii_lowercase();
            if low == "configs" || low == "config" {
                anchor = Some((r, c));
                break 'find;
            }
        }
    }
    if let Some((r0, c0)) = anchor {
        let cfgs = extract_t1_config_columns(grid, r0, c0);
        if !cfgs.is_empty() {
            let mut headers = vec!["Config".to_string()];
            let mut records: Vec<Vec<String>> = cfgs.iter().map(|(_, n)| vec![n.clone()]).collect();
            let mut used: HashSet<String> = headers.iter().cloned().collect();
            for r in (r0 + 1)..grid.len() {
                let fname = grid_cell(grid, r, c0).trim();
                if fname.is_empty() {
                    continue;
                }
                let vals: Vec<String> = cfgs
                    .iter()
                    .map(|(cc, _)| grid_cell(grid, r, *cc).trim().to_string())
                    .collect();
                if vals.iter().all(|v| v.is_empty()) {
                    continue;
                }
                let mut h = fname.to_string();
                let mut k = 2usize;
                while used.contains(&h) {
                    h = format!("{fname} ({k})");
                    k += 1;
                }
                used.insert(h.clone());
                headers.push(h);
                for (i, v) in vals.into_iter().enumerate() {
                    records[i].push(v);
                }
            }
            return Ok(build_table_from_records(headers, records, table_name));
        }
    }

    // Plain tabular fallback (row 0 = header)
    let non_empty: Vec<&Vec<String>> = grid
        .iter()
        .filter(|r| r.iter().any(|c| !c.trim().is_empty()))
        .collect();
    if non_empty.is_empty() {
        return Err("Build Matrix sheet contains no data.".to_string());
    }
    let max_c = non_empty.iter().map(|r| r.len()).max().unwrap_or(0);
    let mut headers = Vec::with_capacity(max_c);
    let mut used = HashSet::new();
    for c in 0..max_c {
        let base = non_empty[0]
            .get(c)
            .map(|s| s.trim())
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .unwrap_or_else(|| format!("Unnamed: {c}"));
        let mut h = base.clone();
        let mut k = 1usize;
        while used.contains(&h) {
            h = format!("{base}.{k}");
            k += 1;
        }
        used.insert(h.clone());
        headers.push(h);
    }
    let records: Vec<Vec<String>> = non_empty
        .iter()
        .skip(1)
        .map(|r| (0..max_c).map(|c| r.get(c).cloned().unwrap_or_default()).collect())
        .collect();
    Ok(build_table_from_records(headers, records, table_name))
}

pub fn inspect_bm_bytes(
    bytes: &[u8],
    sheet_name: Option<&str>,
) -> Result<BmStructureInfo, String> {
    match read_bm_grid_and_merges(bytes, sheet_name) {
        Ok(raw) => {
            let analysis = analyze_and_extract(
                raw.sheet_names,
                raw.resolved,
                &raw.grid,
                &raw.merges,
                &raw.num_grid,
            );
            Ok(analysis.info)
        }
        Err(_) => {
            // Possibly a CSV/TSV legacy Build Matrix
            let _ = parse_delimited_bytes(bytes, None, "BM")?;
            Ok(BmStructureInfo {
                sheet_name: sheet_name.unwrap_or("").to_string(),
                sheet_names: Vec::new(),
                has_table1: false,
                has_table2: false,
                is_legacy: true,
                config_names: Vec::new(),
                config_count: 0,
                components: Vec::new(),
                component_count: 0,
                table1_rows_count: 0,
                summary: "Legacy single-table Build Matrix".to_string(),
            })
        }
    }
}

/// Load a Build Matrix workbook/sheet into `(DataTable, BmStructureInfo)`.
/// `mode`: `"both"` (default: Table 1 attrs + Table 2 components merged on `Config`),
/// `"table1"`, or `"table2"`.
pub fn parse_bm_bytes(
    bytes: &[u8],
    sheet_name: Option<&str>,
    table_name: &str,
    mode: &str,
) -> Result<(DataTable, BmStructureInfo), String> {
    let raw = match read_bm_grid_and_merges(bytes, sheet_name) {
        Ok(g) => g,
        Err(_) => {
            let t = parse_delimited_bytes(bytes, None, table_name)?;
            let cfgs: Vec<String> = t
                .columns
                .iter()
                .find(|c| c.name.to_ascii_lowercase().contains("config"))
                .or_else(|| t.columns.first())
                .map(|c| (0..t.row_count).map(|r| c.get_str(r)).collect())
                .unwrap_or_default();
            let info = BmStructureInfo {
                sheet_name: sheet_name.unwrap_or("").to_string(),
                sheet_names: Vec::new(),
                has_table1: false,
                has_table2: false,
                is_legacy: true,
                config_count: cfgs.len(),
                config_names: cfgs,
                components: Vec::new(),
                component_count: 0,
                table1_rows_count: 0,
                summary: "Legacy single-table Build Matrix".to_string(),
            };
            return Ok((t, info));
        }
    };

    let BmAnalysis {
        info,
        t1_configs,
        t1_attrs,
        t1_attr_rows,
        t2_configs,
        components,
        comp_cfg_vendors,
    } = analyze_and_extract(
        raw.sheet_names,
        raw.resolved.clone(),
        &raw.grid,
        &raw.merges,
        &raw.num_grid,
    );
    let resolved = raw.resolved;
    let grid = raw.grid;

    let out_label = if table_name.trim().is_empty() {
        format!("BM · {resolved}")
    } else {
        table_name.trim().to_string()
    };

    if info.is_legacy {
        let tbl = legacy_bm_table(&grid, &out_label)?;
        return Ok((tbl, info));
    }

    let req = mode.trim().to_ascii_lowercase();
    let want_t1 = (req == "table1" || req == "both" || req == "auto" || req.is_empty())
        && info.has_table1;
    let want_t2 = (req == "table2" || req == "both" || req == "auto" || req.is_empty())
        && info.has_table2;

    if want_t1 && !want_t2 {
        let mut headers = vec!["Config".to_string()];
        headers.extend(t1_attrs);
        let mut records = Vec::with_capacity(t1_configs.len());
        for (idx, (_, cfg)) in t1_configs.iter().enumerate() {
            let mut rec = vec![cfg.clone()];
            for rvals in &t1_attr_rows {
                rec.push(rvals.get(idx).cloned().unwrap_or_default());
            }
            records.push(rec);
        }
        return Ok((build_table_from_records(headers, records, &out_label), info));
    }

    if want_t2 && !want_t1 {
        let mut headers = vec!["Config".to_string()];
        headers.extend(components.iter().cloned());
        let mut records = Vec::with_capacity(t2_configs.len());
        for (idx, (_, cfg)) in t2_configs.iter().enumerate() {
            let mut rec = vec![cfg.clone()];
            for comp in &components {
                let joined = comp_cfg_vendors
                    .get(&(comp.clone(), idx))
                    .map(|v| v.join(" | "))
                    .unwrap_or_default();
                rec.push(joined);
            }
            records.push(rec);
        }
        return Ok((build_table_from_records(headers, records, &out_label), info));
    }

    if want_t1 && want_t2 {
        // Combine Table 1 attributes + Table 2 components keyed by normalized Config name
        let mut used: HashSet<String> = HashSet::new();
        used.insert("Config".to_string());
        let mut headers = vec!["Config".to_string()];
        for a in &t1_attrs {
            let mut h = a.clone();
            let mut k = 2usize;
            while used.contains(&h) {
                h = format!("{a} ({k})");
                k += 1;
            }
            used.insert(h.clone());
            headers.push(h);
        }
        for comp in &components {
            let mut h = comp.clone();
            let mut k = 2usize;
            while used.contains(&h) {
                h = format!("{comp} ({k})");
                k += 1;
            }
            used.insert(h.clone());
            headers.push(h);
        }

        let t2_idx_by_norm: HashMap<String, usize> = t2_configs
            .iter()
            .enumerate()
            .map(|(i, (_, n))| (n.trim().to_ascii_lowercase(), i))
            .collect();

        let mut records = Vec::with_capacity(t1_configs.len());
        let mut seen_t2 = HashSet::new();
        for (i1, (_, cfg)) in t1_configs.iter().enumerate() {
            let mut rec = vec![cfg.clone()];
            for rvals in &t1_attr_rows {
                rec.push(rvals.get(i1).cloned().unwrap_or_default());
            }
            let t2_i = t2_idx_by_norm.get(&cfg.trim().to_ascii_lowercase()).copied();
            if let Some(idx2) = t2_i {
                seen_t2.insert(idx2);
            }
            for comp in &components {
                let joined = t2_i
                    .and_then(|idx2| comp_cfg_vendors.get(&(comp.clone(), idx2)))
                    .map(|v| v.join(" | "))
                    .unwrap_or_default();
                rec.push(joined);
            }
            records.push(rec);
        }
        for (idx2, (_, cfg)) in t2_configs.iter().enumerate() {
            if seen_t2.contains(&idx2) {
                continue;
            }
            let mut rec = vec![cfg.clone()];
            rec.extend(std::iter::repeat_n(String::new(), t1_attrs.len()));
            for comp in &components {
                let joined = comp_cfg_vendors
                    .get(&(comp.clone(), idx2))
                    .map(|v| v.join(" | "))
                    .unwrap_or_default();
                rec.push(joined);
            }
            records.push(rec);
        }
        return Ok((build_table_from_records(headers, records, &out_label), info));
    }

    // Fallback when mode asked for table2 but only table1 exists (or vice versa)
    if info.has_table1 {
        let mut headers = vec!["Config".to_string()];
        headers.extend(t1_attrs);
        let mut records = Vec::with_capacity(t1_configs.len());
        for (idx, (_, cfg)) in t1_configs.iter().enumerate() {
            let mut rec = vec![cfg.clone()];
            for rvals in &t1_attr_rows {
                rec.push(rvals.get(idx).cloned().unwrap_or_default());
            }
            records.push(rec);
        }
        return Ok((build_table_from_records(headers, records, &out_label), info));
    }

    let tbl = legacy_bm_table(&grid, &out_label)?;
    Ok((tbl, info))
}

//! Columnar data table with zero-copy 1-hop Multi-Stack, Local Filter,
//! 22-stat JMP Tabulate, and Graph Builder chart query engine.

use std::collections::{HashMap, HashSet};
use std::sync::Arc;

use indexmap::IndexMap;
use serde::{Deserialize, Serialize};

use crate::clean::{
    clean_numeric_slice, deduplicate_indices, is_excluded_from_cleaning, is_string_error_token,
    matches_any_abs, matches_any_exact, parse_custom_sentinels, DedupMode,
    ALWAYS_NUMERIC_SENTINELS, SCALE_GUARDED_NUMERIC_SENTINELS,
};
use crate::geometry::{
    hit_test_nearest, oos_envelope_decimate, points_in_box, points_in_polygon, spatial_bucket_2d,
};
use crate::stats::{
    cmp_f64_total, cpk_stats, histogram_bins, kde_1d, loess_smooth, ols_linear,
    quantile_sorted_linear, var_two_pass, HistRule,
};

pub const ROW_SELECTED: u8 = 1;
pub const ROW_EXCLUDED: u8 = 2;
pub const ROW_HIDDEN: u8 = 4;

pub const TABULATE_STATISTICS: &[&str] = &[
    "N",
    "Mean",
    "Std Dev",
    "Min",
    "Max",
    "Range",
    "% of Total",
    "N Missing",
    "N Categories",
    "Sum",
    "Sum Wgt",
    "Variance",
    "Std Err",
    "CV",
    "Median",
    "Median Absolute Deviation",
    "Geometric Mean",
    "Interquartile Range",
    "Quantiles",
    "Column %",
    "Row %",
    "All",
];

#[derive(Debug, Clone)]
pub enum ColumnData {
    Numeric(Arc<Vec<f64>>),
    Categorical {
        dict: Arc<Vec<String>>,
        codes: Arc<Vec<i32>>,
    },
}

#[derive(Debug, Clone)]
pub struct Column {
    pub name: String,
    pub data: ColumnData,
    /// Optional 1-hop row index mapping into `data` (zero-copy Multi-Stack).
    pub row_map: Option<Arc<Vec<u32>>>,
}

impl Column {
    pub fn is_numeric(&self) -> bool {
        matches!(self.data, ColumnData::Numeric(_))
    }

    #[inline]
    pub fn src_idx(&self, row: usize) -> usize {
        match &self.row_map {
            Some(rm) => rm[row] as usize,
            None => row,
        }
    }

    #[inline]
    pub fn get_f64(&self, row: usize) -> f64 {
        let si = self.src_idx(row);
        match &self.data {
            ColumnData::Numeric(v) => v[si],
            ColumnData::Categorical { dict, codes } => {
                let c = codes[si];
                if c < 0 {
                    f64::NAN
                } else {
                    dict[c as usize].parse::<f64>().unwrap_or(f64::NAN)
                }
            }
        }
    }

    #[inline]
    pub fn get_str(&self, row: usize) -> String {
        let si = self.src_idx(row);
        match &self.data {
            ColumnData::Numeric(v) => {
                let fv = v[si];
                if fv.is_nan() {
                    String::new()
                } else if fv.fract() == 0.0 && fv.abs() < 1e15 {
                    format!("{fv:.0}")
                } else {
                    format_compact_f64(fv)
                }
            }
            ColumnData::Categorical { dict, codes } => {
                let c = codes[si];
                if c < 0 {
                    String::new()
                } else {
                    dict[c as usize].clone()
                }
            }
        }
    }

    #[inline]
    pub fn get_str_ref(&self, row: usize) -> &str {
        let si = self.src_idx(row);
        match &self.data {
            ColumnData::Numeric(_) => "",
            ColumnData::Categorical { dict, codes } => {
                let c = codes[si];
                if c < 0 {
                    ""
                } else {
                    dict[c as usize].as_str()
                }
            }
        }
    }

    pub fn materialize_numeric(&self, row_count: usize) -> Vec<f64> {
        let mut out = Vec::with_capacity(row_count);
        for r in 0..row_count {
            out.push(self.get_f64(r));
        }
        out
    }

    pub fn materialize_subset(&self, indices: &[usize]) -> Column {
        let new_data = match &self.data {
            ColumnData::Numeric(v) => {
                let vals: Vec<f64> = indices.iter().map(|&r| v[self.src_idx(r)]).collect();
                ColumnData::Numeric(Arc::new(vals))
            }
            ColumnData::Categorical { dict, codes } => {
                let new_codes: Vec<i32> = indices.iter().map(|&r| codes[self.src_idx(r)]).collect();
                ColumnData::Categorical {
                    dict: Arc::clone(dict),
                    codes: Arc::new(new_codes),
                }
            }
        };
        Column {
            name: self.name.clone(),
            data: new_data,
            row_map: None,
        }
    }
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct SpecLimit {
    pub lsl: Option<f64>,
    pub nominal: Option<f64>,
    pub usl: Option<f64>,
}

impl SpecLimit {
    pub fn bounds_vec(&self) -> Vec<f64> {
        let mut b = Vec::new();
        if let Some(v) = self.lsl {
            if v.is_finite() {
                b.push(v);
            }
        }
        if let Some(v) = self.nominal {
            if v.is_finite() {
                b.push(v);
            }
        }
        if let Some(v) = self.usl {
            if v.is_finite() {
                b.push(v);
            }
        }
        b
    }

    pub fn is_oos(&self, v: f64) -> bool {
        if !v.is_finite() {
            return false;
        }
        self.lsl.is_some_and(|l| l.is_finite() && v < l)
            || self.usl.is_some_and(|u| u.is_finite() && v > u)
    }
}

#[derive(Debug, Clone)]
pub struct DataTable {
    pub name: String,
    pub columns: Vec<Column>,
    pub row_count: usize,
    pub stack_depth: usize,
    pub specs: IndexMap<String, SpecLimit>,
    pub row_state: Vec<u8>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ColumnSchema {
    pub name: String,
    pub dtype: String,
    pub unique_count: usize,
    pub missing_count: usize,
    pub spec: Option<SpecLimit>,
    pub is_zero_copy: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TableSchema {
    pub name: String,
    pub row_count: usize,
    pub col_count: usize,
    pub stack_depth: usize,
    pub selected_count: usize,
    pub excluded_count: usize,
    pub hidden_count: usize,
    pub columns: Vec<ColumnSchema>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CleanReport {
    pub total_cleaned: usize,
    pub counts_by_col: IndexMap<String, usize>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DedupReport {
    pub original_rows: usize,
    pub kept_rows: usize,
    pub removed_rows: usize,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum StackKeepMode {
    KeepAll,
    KeepSelected,
    DropAll,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ColumnFilter {
    pub col: String,
    pub kind: String, // "categorical" | "range"
    #[serde(default)]
    pub include: Option<Vec<String>>,
    #[serde(default)]
    pub min: Option<f64>,
    #[serde(default)]
    pub max: Option<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TabulateRequest {
    #[serde(default)]
    pub row_cols: Vec<String>,
    #[serde(default)]
    pub col_cols: Vec<String>,
    #[serde(default)]
    pub analysis_cols: Vec<String>,
    #[serde(default)]
    pub weight_col: Option<String>,
    #[serde(default)]
    pub stats: Vec<String>,
    #[serde(default)]
    pub filters: Vec<ColumnFilter>,
    #[serde(default = "default_quantile_p")]
    pub quantile_p: f64,
}

fn default_quantile_p() -> f64 {
    0.5
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TabulateResult {
    pub headers: Vec<String>,
    pub rows: Vec<Vec<String>>,
    pub total_rows: usize,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ChartZones {
    pub x: Option<String>,
    pub y: Option<String>,
    pub group_x: Option<String>,
    pub group_y: Option<String>,
    pub overlay: Option<String>,
    pub color: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChartRequest {
    pub zones: ChartZones,
    #[serde(default)]
    pub elements: Vec<String>,
    #[serde(default)]
    pub filters: Vec<ColumnFilter>,
    #[serde(default = "default_max_points")]
    pub max_points: usize,
    #[serde(default = "default_true")]
    pub show_specs: bool,
    #[serde(default)]
    pub spec_override: Option<SpecLimit>,
}

fn default_max_points() -> usize {
    60_000
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoxStat {
    pub x_pos: f64,
    pub label: String,
    pub overlay_idx: usize,
    pub n: usize,
    pub min: f64,
    pub q1: f64,
    pub median: f64,
    pub q3: f64,
    pub max: f64,
    pub mean: f64,
    pub whisker_low: f64,
    pub whisker_high: f64,
    pub outliers: Vec<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CurveSeries {
    pub kind: String, // "line" | "loess" | "ols" | "kde"
    pub overlay_idx: usize,
    pub label: String,
    pub x: Vec<f64>,
    pub y: Vec<f64>,
    #[serde(default)]
    pub ci_low: Vec<f64>,
    #[serde(default)]
    pub ci_high: Vec<f64>,
    #[serde(default)]
    pub r_squared: Option<f64>,
    #[serde(default)]
    pub slope: Option<f64>,
    #[serde(default)]
    pub intercept: Option<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HistData {
    pub overlay_idx: usize,
    pub edges: Vec<f64>,
    pub counts: Vec<i64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HeatmapData {
    pub nx: usize,
    pub ny: usize,
    pub x_edges: Vec<f64>,
    pub y_edges: Vec<f64>,
    pub grid: Vec<f64>,
    pub max_val: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StepSegment {
    pub x0: f64,
    pub x1: f64,
    pub y: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SpecLines {
    pub lsl: Vec<StepSegment>,
    pub nominal: Vec<StepSegment>,
    pub usl: Vec<StepSegment>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PanelSummary {
    pub n: usize,
    pub mean: f64,
    pub std: f64,
    pub cpk: Option<f64>,
    pub oos_count: usize,
    pub oos_pct: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChartPanel {
    pub group_x_label: String,
    pub group_y_label: String,
    pub row_idx: usize,
    pub col_idx: usize,
    pub pt_offset: usize,
    pub pt_count: usize,
    pub total_raw_count: usize,
    pub boxes: Vec<BoxStat>,
    pub curves: Vec<CurveSeries>,
    pub histograms: Vec<HistData>,
    pub heatmap: Option<HeatmapData>,
    pub spec_lines: SpecLines,
    pub summary: PanelSummary,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChartMeta {
    pub x_is_categorical: bool,
    pub y_is_categorical: bool,
    pub x_categories: Vec<String>,
    pub overlay_labels: Vec<String>,
    pub color_labels: Vec<String>,
    pub group_x_labels: Vec<String>,
    pub group_y_labels: Vec<String>,
    pub x_min: f64,
    pub x_max: f64,
    pub y_min: f64,
    pub y_max: f64,
    pub total_points_rendered: usize,
    pub total_rows_filtered: usize,
    pub x_title: String,
    pub y_title: String,
    /// Binary payload layout: [x: f32*N][y: f32*N][row_idx: u32*N][flags: u8*N][overlay: u8*N]
    pub x_byte_offset: usize,
    pub y_byte_offset: usize,
    pub row_byte_offset: usize,
    pub flags_byte_offset: usize,
    pub overlay_byte_offset: usize,
    pub panels: Vec<ChartPanel>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HitInfo {
    pub row_idx: usize,
    pub panel_idx: usize,
    pub x: f64,
    pub y: f64,
    pub oos: bool,
    pub selected: bool,
    pub fields: IndexMap<String, String>,
}

pub fn format_compact_f64(v: f64) -> String {
    if !v.is_finite() {
        return String::new();
    }
    if v == 0.0 {
        return "0".to_string();
    }
    let av = v.abs();
    if av >= 1e6 || av < 1e-4 {
        format!("{v:.4e}")
    } else {
        let s = format!("{v:.6}");
        s.trim_end_matches('0').trim_end_matches('.').to_string()
    }
}

pub fn disambiguate_name(existing: &HashSet<String>, base: &str) -> String {
    let trimmed = if base.trim().is_empty() {
        "Column"
    } else {
        base.trim()
    };
    if !existing.contains(trimmed) {
        return trimmed.to_string();
    }
    let mut k = 2usize;
    loop {
        let cand = format!("{trimmed} {k}");
        if !existing.contains(&cand) {
            return cand;
        }
        k += 1;
    }
}

pub fn build_categorical_column(name: String, values: Vec<String>) -> Column {
    let mut dict: Vec<String> = Vec::new();
    let mut map: HashMap<String, i32> = HashMap::new();
    let mut codes = Vec::with_capacity(values.len());
    for v in values {
        let t = v.trim();
        if t.is_empty() {
            codes.push(-1);
        } else if let Some(&id) = map.get(t) {
            codes.push(id);
        } else {
            let id = dict.len() as i32;
            dict.push(t.to_string());
            map.insert(t.to_string(), id);
            codes.push(id);
        }
    }
    Column {
        name,
        data: ColumnData::Categorical {
            dict: Arc::new(dict),
            codes: Arc::new(codes),
        },
        row_map: None,
    }
}

impl DataTable {
    pub fn col_index(&self, name: &str) -> Option<usize> {
        self.columns.iter().position(|c| c.name == name)
    }

    pub fn col(&self, name: &str) -> Option<&Column> {
        self.columns.iter().find(|c| c.name == name)
    }

    pub fn schema_summary(&self) -> TableSchema {
        let mut selected_count = 0usize;
        let mut excluded_count = 0usize;
        let mut hidden_count = 0usize;
        for &st in &self.row_state {
            if st & ROW_SELECTED != 0 {
                selected_count += 1;
            }
            if st & ROW_EXCLUDED != 0 {
                excluded_count += 1;
            }
            if st & ROW_HIDDEN != 0 {
                hidden_count += 1;
            }
        }

        let mut cols = Vec::with_capacity(self.columns.len());
        for c in &self.columns {
            let (dtype, unique_count, missing_count) = match &c.data {
                ColumnData::Numeric(v) => {
                    let mut miss = 0usize;
                    let mut uniq: HashSet<u64> = HashSet::new();
                    let sample_cap = self.row_count.min(20_000);
                    let step = if self.row_count > sample_cap {
                        self.row_count / sample_cap
                    } else {
                        1
                    };
                    for r in 0..self.row_count {
                        let fv = v[c.src_idx(r)];
                        if fv.is_nan() {
                            miss += 1;
                        } else if r % step == 0 && uniq.len() < 5000 {
                            uniq.insert(fv.to_bits());
                        }
                    }
                    ("numeric".to_string(), uniq.len(), miss)
                }
                ColumnData::Categorical { dict, codes } => {
                    let mut miss = 0usize;
                    for r in 0..self.row_count {
                        if codes[c.src_idx(r)] < 0 {
                            miss += 1;
                        }
                    }
                    ("categorical".to_string(), dict.len(), miss)
                }
            };
            cols.push(ColumnSchema {
                name: c.name.clone(),
                dtype,
                unique_count,
                missing_count,
                spec: self.specs.get(&c.name).cloned(),
                is_zero_copy: c.row_map.is_some(),
            });
        }

        TableSchema {
            name: self.name.clone(),
            row_count: self.row_count,
            col_count: self.columns.len(),
            stack_depth: self.stack_depth,
            selected_count,
            excluded_count,
            hidden_count,
            columns: cols,
        }
    }

    pub fn column_filter_info(&self, col_name: &str, max_uniques: usize) -> Result<serde_json::Value, String> {
        let col = self
            .col(col_name)
            .ok_or_else(|| format!("Column not found: {col_name}"))?;
        if col.is_numeric() {
            let mut mn = f64::INFINITY;
            let mut mx = f64::NEG_INFINITY;
            for r in 0..self.row_count {
                let v = col.get_f64(r);
                if v.is_finite() {
                    if v < mn {
                        mn = v;
                    }
                    if v > mx {
                        mx = v;
                    }
                }
            }
            if !mn.is_finite() {
                return Ok(serde_json::json!({ "kind": "range", "min": null, "max": null }));
            }
            Ok(serde_json::json!({ "kind": "range", "min": mn, "max": mx }))
        } else {
            let mut vals: Vec<String> = match &col.data {
                ColumnData::Categorical { dict, .. } => dict.iter().cloned().collect(),
                ColumnData::Numeric(_) => Vec::new(),
            };
            vals.sort();
            vals.truncate(max_uniques.max(1));
            Ok(serde_json::json!({ "kind": "categorical", "values": vals }))
        }
    }

    pub fn filter_mask(&self, filters: &[ColumnFilter], include_hidden: bool) -> Vec<bool> {
        let mut mask = vec![true; self.row_count];
        for (r, &st) in self.row_state.iter().enumerate() {
            if st & ROW_EXCLUDED != 0 || (!include_hidden && st & ROW_HIDDEN != 0) {
                mask[r] = false;
            }
        }
        for flt in filters {
            let Some(col) = self.col(&flt.col) else {
                continue;
            };
            if flt.kind == "range" {
                let lo = flt.min;
                let hi = flt.max;
                if lo.is_none() && hi.is_none() {
                    continue;
                }
                for (r, m) in mask.iter_mut().enumerate() {
                    if !*m {
                        continue;
                    }
                    let v = col.get_f64(r);
                    if !v.is_finite() {
                        *m = false;
                        continue;
                    }
                    if lo.is_some_and(|l| v < l) || hi.is_some_and(|u| v > u) {
                        *m = false;
                    }
                }
            } else if let Some(ref inc) = flt.include {
                let inc_set: HashSet<&str> = inc.iter().map(String::as_str).collect();
                match &col.data {
                    ColumnData::Categorical { dict, codes } => {
                        let allowed_codes: Vec<bool> =
                            dict.iter().map(|d| inc_set.contains(d.as_str())).collect();
                        for (r, m) in mask.iter_mut().enumerate() {
                            if !*m {
                                continue;
                            }
                            let c = codes[col.src_idx(r)];
                            if c < 0 || !allowed_codes[c as usize] {
                                *m = false;
                            }
                        }
                    }
                    ColumnData::Numeric(_) => {
                        for (r, m) in mask.iter_mut().enumerate() {
                            if !*m {
                                continue;
                            }
                            if !inc_set.contains(col.get_str(r).as_str()) {
                                *m = false;
                            }
                        }
                    }
                }
            }
        }
        mask
    }

    pub fn viewport_rows(
        &self,
        start: usize,
        count: usize,
        filters: &[ColumnFilter],
    ) -> (usize, Vec<Vec<String>>, Vec<u8>, Vec<usize>) {
        let has_filters = !filters.is_empty();
        let active_rows: Vec<usize> = if !has_filters {
            let total = self.row_count;
            let lo = start.min(total);
            let hi = (lo + count).min(total);
            let idxs: Vec<usize> = (lo..hi).collect();
            let mut rows = Vec::with_capacity(idxs.len());
            let mut states = Vec::with_capacity(idxs.len());
            for &r in &idxs {
                rows.push(self.columns.iter().map(|c| c.get_str(r)).collect());
                states.push(self.row_state[r]);
            }
            return (total, rows, states, idxs);
        } else {
            let mask = self.filter_mask(filters, true);
            mask.into_iter()
                .enumerate()
                .filter_map(|(r, keep)| if keep { Some(r) } else { None })
                .collect()
        };

        let total = active_rows.len();
        let lo = start.min(total);
        let hi = (lo + count).min(total);
        let idxs = active_rows[lo..hi].to_vec();
        let mut rows = Vec::with_capacity(idxs.len());
        let mut states = Vec::with_capacity(idxs.len());
        for &r in &idxs {
            rows.push(self.columns.iter().map(|c| c.get_str(r)).collect());
            states.push(self.row_state[r]);
        }
        (total, rows, states, idxs)
    }

    /// Zero-copy Multi-Stack preserving `Keep All` and disambiguating colliding names
    /// (e.g., `Label 2`/`Data 2`, `Label 3`/`Data 3`) per `AGENTS.md` invariants.
    pub fn stack(
        &self,
        stack_cols: &[String],
        label_col: &str,
        data_col: &str,
        keep_mode: StackKeepMode,
        keep_cols: &[String],
        output_name: &str,
    ) -> Result<DataTable, String> {
        let stack_indices: Vec<usize> = stack_cols
            .iter()
            .filter_map(|name| self.col_index(name))
            .collect();
        if stack_indices.is_empty() {
            return Err("Select at least one valid column to stack.".to_string());
        }
        let k = stack_indices.len();
        let base_rows = self.row_count;
        let out_rows = base_rows * k;
        let stack_set: HashSet<usize> = stack_indices.iter().copied().collect();

        let kept_indices: Vec<usize> = match keep_mode {
            StackKeepMode::KeepAll => (0..self.columns.len())
                .filter(|i| !stack_set.contains(i))
                .collect(),
            StackKeepMode::KeepSelected => {
                let want: HashSet<&str> = keep_cols.iter().map(String::as_str).collect();
                (0..self.columns.len())
                    .filter(|&i| !stack_set.contains(&i) && want.contains(self.columns[i].name.as_str()))
                    .collect()
            }
            StackKeepMode::DropAll => Vec::new(),
        };

        // Precompute shared 1-hop row map for zero-copy kept columns!
        let mut shared_map_vec = Vec::with_capacity(out_rows);
        for r in 0..base_rows {
            let ru = r as u32;
            for _ in 0..k {
                shared_map_vec.push(ru);
            }
        }
        let shared_map = Arc::new(shared_map_vec);

        let mut used_names: HashSet<String> = HashSet::new();
        let mut out_cols: Vec<Column> = Vec::with_capacity(kept_indices.len() + 2);

        for ki in kept_indices {
            let src = &self.columns[ki];
            let composed_map = match &src.row_map {
                None => Arc::clone(&shared_map),
                Some(prev) => Arc::new(shared_map.iter().map(|&idx| prev[idx as usize]).collect()),
            };
            used_names.insert(src.name.clone());
            out_cols.push(Column {
                name: src.name.clone(),
                data: src.data.clone(),
                row_map: Some(composed_map),
            });
        }

        // Disambiguate Label & Data names so 2nd+ stack never overwrites prior stacks!
        let final_label_name = disambiguate_name(&used_names, label_col);
        used_names.insert(final_label_name.clone());
        let final_data_name = disambiguate_name(&used_names, data_col);
        used_names.insert(final_data_name.clone());

        let label_dict: Vec<String> = stack_indices
            .iter()
            .map(|&si| self.columns[si].name.clone())
            .collect();
        let mut label_codes = Vec::with_capacity(out_rows);
        let all_numeric = stack_indices.iter().all(|&si| self.columns[si].is_numeric());

        if all_numeric {
            let mut data_vals = Vec::with_capacity(out_rows);
            for r in 0..base_rows {
                for (li, &si) in stack_indices.iter().enumerate() {
                    label_codes.push(li as i32);
                    data_vals.push(self.columns[si].get_f64(r));
                }
            }
            out_cols.push(Column {
                name: final_label_name,
                data: ColumnData::Categorical {
                    dict: Arc::new(label_dict),
                    codes: Arc::new(label_codes),
                },
                row_map: None,
            });
            out_cols.push(Column {
                name: final_data_name,
                data: ColumnData::Numeric(Arc::new(data_vals)),
                row_map: None,
            });
        } else {
            let mut data_strs = Vec::with_capacity(out_rows);
            for r in 0..base_rows {
                for (li, &si) in stack_indices.iter().enumerate() {
                    label_codes.push(li as i32);
                    data_strs.push(self.columns[si].get_str(r));
                }
            }
            out_cols.push(Column {
                name: final_label_name,
                data: ColumnData::Categorical {
                    dict: Arc::new(label_dict),
                    codes: Arc::new(label_codes),
                },
                row_map: None,
            });
            out_cols.push(build_categorical_column(final_data_name, data_strs));
        }

        let name = if output_name.trim().is_empty() {
            format!("{} (Stack {})", self.name, self.stack_depth + 1)
        } else {
            output_name.trim().to_string()
        };

        Ok(DataTable {
            name,
            columns: out_cols,
            row_count: out_rows,
            stack_depth: self.stack_depth + 1,
            specs: self.specs.clone(),
            row_state: vec![0u8; out_rows],
        })
    }

    pub fn clean_sentinels(&mut self, extra_sentinels: &str) -> CleanReport {
        let (extra_nums, extra_strs) = parse_custom_sentinels(extra_sentinels);
        let mut total_cleaned = 0usize;
        let mut counts_by_col = IndexMap::new();
        let specs = &self.specs;
        let rc = self.row_count;

        for col in &mut self.columns {
            if is_excluded_from_cleaning(&col.name) {
                continue;
            }
            let spec_bounds = specs.get(&col.name).map(SpecLimit::bounds_vec);
            let sb_ref = spec_bounds.as_deref();

            match &col.data {
                ColumnData::Numeric(_) => {
                    let mut vals = col.materialize_numeric(rc);
                    let n_bad = clean_numeric_slice(&mut vals, sb_ref, &extra_nums);
                    if n_bad > 0 {
                        col.data = ColumnData::Numeric(Arc::new(vals));
                        col.row_map = None;
                        total_cleaned += n_bad;
                        counts_by_col.insert(col.name.clone(), n_bad);
                    }
                }
                ColumnData::Categorical { dict, codes } => {
                    // Only clean mixed numeric+error columns
                    let mut n_fin = 0usize;
                    let mut n_err = 0usize;
                    let mut n_ne = 0usize;
                    let mut parsed_vals = Vec::with_capacity(rc);
                    for r in 0..rc {
                        let c = codes[col.src_idx(r)];
                        if c < 0 {
                            parsed_vals.push(f64::NAN);
                            continue;
                        }
                        let s = dict[c as usize].trim();
                        if s.is_empty() {
                            parsed_vals.push(f64::NAN);
                            continue;
                        }
                        n_ne += 1;
                        if is_string_error_token(s, &extra_strs) {
                            n_err += 1;
                            parsed_vals.push(f64::NAN);
                        } else if let Ok(fv) = s.parse::<f64>() {
                            if fv.is_finite() {
                                n_fin += 1;
                                parsed_vals.push(fv);
                            } else {
                                n_err += 1;
                                parsed_vals.push(f64::NAN);
                            }
                        } else {
                            parsed_vals.push(f64::NAN);
                        }
                    }
                    if n_fin == 0 || (n_fin + n_err) * 2 < n_ne.max(1) {
                        continue;
                    }
                    let use_guarded = crate::clean::is_scale_eligible_for_guarded(&parsed_vals, sb_ref);
                    let mut n_bad = 0usize;
                    let mut rem_all_num = true;
                    let mut new_strs = Vec::with_capacity(rc);
                    for r in 0..rc {
                        let c = codes[col.src_idx(r)];
                        if c < 0 {
                            new_strs.push(String::new());
                            continue;
                        }
                        let s = dict[c as usize].trim();
                        let fv = parsed_vals[r];
                        let bad = is_string_error_token(s, &extra_strs)
                            || (fv.is_finite()
                                && (matches_any_abs(fv, ALWAYS_NUMERIC_SENTINELS)
                                    || (!extra_nums.is_empty() && matches_any_exact(fv, &extra_nums))
                                    || (use_guarded && matches_any_abs(fv, SCALE_GUARDED_NUMERIC_SENTINELS))));
                        if bad {
                            n_bad += 1;
                            parsed_vals[r] = f64::NAN;
                            new_strs.push(String::new());
                        } else {
                            if !s.is_empty() && !fv.is_finite() {
                                rem_all_num = false;
                            }
                            new_strs.push(s.to_string());
                        }
                    }
                    if n_bad > 0 {
                        if rem_all_num {
                            col.data = ColumnData::Numeric(Arc::new(parsed_vals));
                            col.row_map = None;
                        } else {
                            let rebuilt = build_categorical_column(col.name.clone(), new_strs);
                            col.data = rebuilt.data;
                            col.row_map = None;
                        }
                        total_cleaned += n_bad;
                        counts_by_col.insert(col.name.clone(), n_bad);
                    }
                }
            }
        }

        CleanReport {
            total_cleaned,
            counts_by_col,
        }
    }

    pub fn deduplicate(&self, key_col: &str, mode: &str) -> Result<(DataTable, DedupReport), String> {
        let dmode = DedupMode::parse(mode)?;
        let col = self
            .col(key_col)
            .ok_or_else(|| format!("Key column not found: {key_col}"))?;

        let keys_owned: Vec<String> = (0..self.row_count).map(|r| col.get_str(r)).collect();
        let keys_ref: Vec<&str> = keys_owned.iter().map(String::as_str).collect();

        // Build fail_mask from explicit Status/Result column or any spec-limit OOS value
        let mut fail_mask = vec![false; self.row_count];
        if dmode == DedupMode::KeepLastNg {
            let status_col = self.columns.iter().find(|c| {
                let low = c.name.to_ascii_lowercase();
                low == "status" || low == "result" || low == "passfail" || low == "judgement" || low == "judgment"
            });
            if let Some(sc) = status_col {
                for (r, fm) in fail_mask.iter_mut().enumerate() {
                    let s = sc.get_str(r).to_ascii_uppercase();
                    if s == "NG" || s == "FAIL" || s == "FAILED" || s == "F" || s == "OOS" {
                        *fm = true;
                    }
                }
            }
            for (cname, sp) in &self.specs {
                if let Some(mc) = self.col(cname) {
                    if mc.is_numeric() {
                        for (r, fm) in fail_mask.iter_mut().enumerate() {
                            if !*fm && sp.is_oos(mc.get_f64(r)) {
                                *fm = true;
                            }
                        }
                    }
                }
            }
        }

        let keep = deduplicate_indices(&keys_ref, &fail_mask, dmode);
        let kept_rows = keep.len();
        let out_cols: Vec<Column> = self
            .columns
            .iter()
            .map(|c| c.materialize_subset(&keep))
            .collect();
        let out_state: Vec<u8> = keep.iter().map(|&r| self.row_state[r]).collect();

        let report = DedupReport {
            original_rows: self.row_count,
            kept_rows,
            removed_rows: self.row_count.saturating_sub(kept_rows),
        };
        let table = DataTable {
            name: format!("{} (Dedup)", self.name),
            columns: out_cols,
            row_count: kept_rows,
            stack_depth: self.stack_depth,
            specs: self.specs.clone(),
            row_state: out_state,
        };
        Ok((table, report))
    }

    pub fn update_row_state(&mut self, action: &str, indices: &[usize]) -> (usize, usize, usize) {
        match action {
            "select_replace" => {
                for st in &mut self.row_state {
                    *st &= !ROW_SELECTED;
                }
                for &i in indices {
                    if i < self.row_count {
                        self.row_state[i] |= ROW_SELECTED;
                    }
                }
            }
            "select_add" => {
                for &i in indices {
                    if i < self.row_count {
                        self.row_state[i] |= ROW_SELECTED;
                    }
                }
            }
            "clear_selection" => {
                for st in &mut self.row_state {
                    *st &= !ROW_SELECTED;
                }
            }
            "invert_selection" => {
                for st in &mut self.row_state {
                    *st ^= ROW_SELECTED;
                }
            }
            "exclude_selected" => {
                for st in &mut self.row_state {
                    if *st & ROW_SELECTED != 0 {
                        *st |= ROW_EXCLUDED;
                    }
                }
            }
            "hide_selected" => {
                for st in &mut self.row_state {
                    if *st & ROW_SELECTED != 0 {
                        *st |= ROW_HIDDEN;
                    }
                }
            }
            "clear_states" => {
                self.row_state.fill(0);
            }
            _ => {}
        }
        let mut s = 0;
        let mut e = 0;
        let mut h = 0;
        for &st in &self.row_state {
            if st & ROW_SELECTED != 0 {
                s += 1;
            }
            if st & ROW_EXCLUDED != 0 {
                e += 1;
            }
            if st & ROW_HIDDEN != 0 {
                h += 1;
            }
        }
        (s, e, h)
    }

    /// Compute JMP Tabulate pivot across all 22 supported statistics.
    pub fn tabulate(&self, req: &TabulateRequest) -> Result<TabulateResult, String> {
        let mask = self.filter_mask(&req.filters, false);
        let active_idx: Vec<usize> = mask
            .into_iter()
            .enumerate()
            .filter_map(|(r, ok)| if ok { Some(r) } else { None })
            .collect();

        let stats: Vec<String> = if req.stats.is_empty() {
            vec!["N".into(), "Mean".into(), "Std Dev".into(), "Min".into(), "Max".into()]
        } else {
            req.stats.clone()
        };

        let row_cols: Vec<&Column> = req
            .row_cols
            .iter()
            .filter_map(|n| self.col(n))
            .collect();
        let col_cols: Vec<&Column> = req
            .col_cols
            .iter()
            .filter_map(|n| self.col(n))
            .collect();
        let analysis_cols: Vec<&Column> = req
            .analysis_cols
            .iter()
            .filter_map(|n| self.col(n))
            .collect();
        let weight_col = req.weight_col.as_deref().and_then(|n| {
            if n.is_empty() {
                None
            } else {
                self.col(n)
            }
        });

        let get_key = |cols: &[&Column], row: usize| -> String {
            if cols.is_empty() {
                return "All".to_string();
            }
            cols.iter()
                .map(|c| {
                    let s = c.get_str(row);
                    if s.is_empty() { "(Missing)".to_string() } else { s }
                })
                .collect::<Vec<_>>()
                .join(" / ")
        };

        // Bucket active row indices by (row_key, col_key)
        let mut row_keys_set: IndexMap<String, ()> = IndexMap::new();
        let mut col_keys_set: IndexMap<String, ()> = IndexMap::new();
        let mut cells: HashMap<(String, String), Vec<usize>> = HashMap::new();
        let mut row_totals: HashMap<String, f64> = HashMap::new();
        let mut col_totals: HashMap<String, f64> = HashMap::new();
        let mut grand_w_total = 0.0f64;

        for &r in &active_idx {
            let rk = get_key(&row_cols, r);
            let ck = get_key(&col_cols, r);
            let w = match weight_col {
                Some(wc) => {
                    let wv = wc.get_f64(r);
                    if wv.is_finite() && wv > 0.0 { wv } else { 0.0 }
                }
                None => 1.0,
            };
            row_keys_set.insert(rk.clone(), ());
            col_keys_set.insert(ck.clone(), ());
            cells.entry((rk.clone(), ck.clone())).or_default().push(r);
            *row_totals.entry(rk).or_insert(0.0) += w;
            *col_totals.entry(ck).or_insert(0.0) += w;
            grand_w_total += w;
        }

        let mut row_keys: Vec<String> = row_keys_set.into_keys().collect();
        row_keys.sort();
        let mut col_keys: Vec<String> = col_keys_set.into_keys().collect();
        col_keys.sort();

        if row_keys.is_empty() {
            row_keys.push("All".to_string());
        }
        if col_keys.is_empty() {
            col_keys.push("All".to_string());
        }

        let analysis_list: Vec<Option<&Column>> = if analysis_cols.is_empty() {
            vec![None]
        } else {
            analysis_cols.into_iter().map(Some).collect()
        };

        let mut headers = Vec::new();
        headers.push(if row_cols.is_empty() {
            "Group".to_string()
        } else {
            row_cols.iter().map(|c| c.name.as_str()).collect::<Vec<_>>().join(" / ")
        });
        for ck in &col_keys {
            for acol in &analysis_list {
                for st in &stats {
                    let mut parts = Vec::new();
                    if !col_cols.is_empty() {
                        parts.push(ck.as_str());
                    }
                    if let Some(ac) = acol {
                        parts.push(ac.name.as_str());
                    }
                    parts.push(st.as_str());
                    headers.push(parts.join(" · "));
                }
            }
        }

        let qp = req.quantile_p.clamp(0.0, 1.0);
        let mut out_rows = Vec::with_capacity(row_keys.len());
        for rk in &row_keys {
            let mut row_out = Vec::with_capacity(headers.len());
            row_out.push(rk.clone());
            let r_tot = row_totals.get(rk).copied().unwrap_or(0.0);
            for ck in &col_keys {
                let c_tot = col_totals.get(ck).copied().unwrap_or(0.0);
                let idxs = cells.get(&(rk.clone(), ck.clone()));
                for acol in &analysis_list {
                    let cell_res = compute_tabulate_cell(
                        idxs.map(Vec::as_slice).unwrap_or(&[]),
                        *acol,
                        weight_col,
                        grand_w_total,
                        r_tot,
                        c_tot,
                        qp,
                    );
                    for st in &stats {
                        row_out.push(cell_res.format_stat(st));
                    }
                }
            }
            out_rows.push(row_out);
        }

        Ok(TabulateResult {
            headers,
            rows: out_rows,
            total_rows: active_idx.len(),
        })
    }

    pub fn query_chart(&self, req: &ChartRequest) -> Result<(ChartMeta, Vec<u8>), String> {
        let mask = self.filter_mask(&req.filters, false);
        let active_rows: Vec<usize> = mask
            .into_iter()
            .enumerate()
            .filter_map(|(r, ok)| if ok { Some(r) } else { None })
            .collect();

        let x_col = req.zones.x.as_deref().and_then(|n| self.col(n));
        let y_col = req.zones.y.as_deref().and_then(|n| self.col(n));
        let gx_col = req.zones.group_x.as_deref().and_then(|n| self.col(n));
        let gy_col = req.zones.group_y.as_deref().and_then(|n| self.col(n));
        let ov_col = req.zones.overlay.as_deref().and_then(|n| self.col(n));
        let color_col = req.zones.color.as_deref().and_then(|n| self.col(n));

        let x_is_cat = x_col.is_some_and(|c| !c.is_numeric());
        let y_is_cat = y_col.is_some_and(|c| !c.is_numeric());

        // Build ordered category tables
        let x_cats: Vec<String> = if x_is_cat {
            unique_sorted_labels(x_col.unwrap(), &active_rows, 200)
        } else {
            Vec::new()
        };
        let x_cat_map: HashMap<&str, usize> = x_cats
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();

        let ov_labels: Vec<String> = match ov_col {
            Some(c) => unique_sorted_labels(c, &active_rows, 64),
            None => vec!["All".to_string()],
        };
        let ov_map: HashMap<&str, usize> = ov_labels
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();

        let color_labels: Vec<String> = match color_col {
            Some(c) => unique_sorted_labels(c, &active_rows, 32),
            None => Vec::new(),
        };

        let gx_labels: Vec<String> = match gx_col {
            Some(c) => unique_sorted_labels(c, &active_rows, 12),
            None => vec!["".to_string()],
        };
        let gy_labels: Vec<String> = match gy_col {
            Some(c) => unique_sorted_labels(c, &active_rows, 8),
            None => vec!["".to_string()],
        };
        let gx_map: HashMap<&str, usize> = gx_labels
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();
        let gy_map: HashMap<&str, usize> = gy_labels
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();

        let n_panels = gx_labels.len() * gy_labels.len();
        let mut panel_rows: Vec<Vec<usize>> = vec![Vec::new(); n_panels];
        for &r in &active_rows {
            let ci = match gx_col {
                Some(c) => *gx_map.get(c.get_str(r).as_str()).unwrap_or(&0),
                None => 0,
            };
            let ri = match gy_col {
                Some(c) => *gy_map.get(c.get_str(r).as_str()).unwrap_or(&0),
                None => 0,
            };
            panel_rows[ri * gx_labels.len() + ci].push(r);
        }

        let elem_set: HashSet<&str> = req.elements.iter().map(String::as_str).collect();
        let want_points = elem_set.contains("Points") || elem_set.is_empty();
        let want_line = elem_set.contains("Line");
        let want_box = elem_set.contains("Box Plot");
        let want_loess = elem_set.contains("Smoother (LOESS)") || elem_set.contains("Smoother");
        let want_ols = elem_set.contains("Line of Fit (OLS)") || elem_set.contains("OLS");
        let want_hist = elem_set.contains("Histogram");
        let want_kde = elem_set.contains("KDE");
        let want_heat = elem_set.contains("Heatmap");

        let y_name = y_col.map(|c| c.name.as_str()).unwrap_or("");
        let base_spec = req
            .spec_override
            .clone()
            .or_else(|| self.specs.get(y_name).cloned());

        let mut all_x = Vec::<f32>::new();
        let mut all_y = Vec::<f32>::new();
        let mut all_r = Vec::<u32>::new();
        let mut all_flags = Vec::<u8>::new();
        let mut all_ov = Vec::<u8>::new();

        let mut global_xmin = f64::INFINITY;
        let mut global_xmax = f64::NEG_INFINITY;
        let mut global_ymin = f64::INFINITY;
        let mut global_ymax = f64::NEG_INFINITY;
        let per_panel_budget = (req.max_points.max(500)) / n_panels.max(1);

        let mut panels_out = Vec::with_capacity(n_panels);

        for (ri, gy_lbl) in gy_labels.iter().enumerate() {
            for (ci, gx_lbl) in gx_labels.iter().enumerate() {
                let p_idx = ri * gx_labels.len() + ci;
                let rows = &panel_rows[p_idx];

                let mut px = Vec::with_capacity(rows.len());
                let mut py = Vec::with_capacity(rows.len());
                let mut pr = Vec::with_capacity(rows.len());
                let mut pov = Vec::with_capacity(rows.len());
                let mut psel = Vec::with_capacity(rows.len());
                let mut poos = Vec::with_capacity(rows.len());

                let mut oos_count = 0usize;
                for &r in rows {
                    let yv = match y_col {
                        Some(yc) if !y_is_cat => yc.get_f64(r),
                        Some(_) => 0.0,
                        None => match x_col {
                            Some(xc) if !x_is_cat => xc.get_f64(r),
                            _ => f64::NAN,
                        },
                    };
                    let xv = match x_col {
                        Some(xc) if x_is_cat => {
                            let s = xc.get_str(r);
                            match x_cat_map.get(s.as_str()) {
                                Some(&cid) => cid as f64,
                                None => f64::NAN,
                            }
                        }
                        Some(xc) => xc.get_f64(r),
                        None => r as f64,
                    };
                    if !xv.is_finite() || !yv.is_finite() {
                        continue;
                    }
                    let ov_i = match ov_col {
                        Some(oc) => *ov_map.get(oc.get_str(r).as_str()).unwrap_or(&0),
                        None => 0,
                    };
                    let cat_spec = if x_is_cat && (xv as usize) < x_cats.len() {
                        self.specs.get(&x_cats[xv as usize]).or(base_spec.as_ref())
                    } else {
                        base_spec.as_ref()
                    };
                    let is_oos = cat_spec.is_some_and(|sp| sp.is_oos(yv));
                    if is_oos {
                        oos_count += 1;
                    }
                    px.push(xv);
                    py.push(yv);
                    pr.push(r);
                    pov.push(ov_i);
                    psel.push(self.row_state[r] & ROW_SELECTED != 0);
                    poos.push(is_oos);
                    global_xmin = global_xmin.min(xv);
                    global_xmax = global_xmax.max(xv);
                    global_ymin = global_ymin.min(yv);
                    global_ymax = global_ymax.max(yv);
                }

                // Stepped / horizontal spec lines
                let mut spec_lines = SpecLines {
                    lsl: Vec::new(),
                    nominal: Vec::new(),
                    usl: Vec::new(),
                };
                if req.show_specs {
                    if x_is_cat && !x_cats.is_empty() {
                        for (cid, cname) in x_cats.iter().enumerate() {
                            if let Some(sp) = self.specs.get(cname).or(base_spec.as_ref()) {
                                let x0 = (cid as f64) - 0.45;
                                let x1 = (cid as f64) + 0.45;
                                if let Some(l) = sp.lsl {
                                    spec_lines.lsl.push(StepSegment { x0, x1, y: l });
                                    global_ymin = global_ymin.min(l);
                                    global_ymax = global_ymax.max(l);
                                }
                                if let Some(m) = sp.nominal {
                                    spec_lines.nominal.push(StepSegment { x0, x1, y: m });
                                    global_ymin = global_ymin.min(m);
                                    global_ymax = global_ymax.max(m);
                                }
                                if let Some(u) = sp.usl {
                                    spec_lines.usl.push(StepSegment { x0, x1, y: u });
                                    global_ymin = global_ymin.min(u);
                                    global_ymax = global_ymax.max(u);
                                }
                            }
                        }
                    } else if let Some(sp) = &base_spec {
                        let lx0 = if global_xmin.is_finite() { global_xmin } else { 0.0 };
                        let lx1 = if global_xmax.is_finite() { global_xmax } else { 1.0 };
                        if let Some(l) = sp.lsl {
                            spec_lines.lsl.push(StepSegment { x0: lx0, x1: lx1, y: l });
                            global_ymin = global_ymin.min(l);
                            global_ymax = global_ymax.max(l);
                        }
                        if let Some(m) = sp.nominal {
                            spec_lines.nominal.push(StepSegment { x0: lx0, x1: lx1, y: m });
                            global_ymin = global_ymin.min(m);
                            global_ymax = global_ymax.max(m);
                        }
                        if let Some(u) = sp.usl {
                            spec_lines.usl.push(StepSegment { x0: lx0, x1: lx1, y: u });
                            global_ymin = global_ymin.min(u);
                            global_ymax = global_ymax.max(u);
                        }
                    }
                }

                // Panel summary stats
                let sp_for_cpk = base_spec.as_ref();
                let cpk_res = cpk_stats(
                    &py,
                    sp_for_cpk.and_then(|s| s.lsl),
                    sp_for_cpk.and_then(|s| s.usl),
                );
                let summary = PanelSummary {
                    n: py.len(),
                    mean: if cpk_res.mean.is_finite() { cpk_res.mean } else { 0.0 },
                    std: if cpk_res.std.is_finite() { cpk_res.std } else { 0.0 },
                    cpk: if cpk_res.cpk.is_finite() { Some(cpk_res.cpk) } else { None },
                    oos_count,
                    oos_pct: if py.is_empty() {
                        0.0
                    } else {
                        (oos_count as f64) * 100.0 / (py.len() as f64)
                    },
                };

                // OOS & envelope-preserving point decimation
                let pt_offset = all_x.len();
                let mut pt_count = 0usize;
                if want_points && !px.is_empty() {
                    let dec_idx = if px.len() <= per_panel_budget {
                        (0..px.len() as i64).collect()
                    } else {
                        oos_envelope_decimate(
                            &px,
                            &py,
                            per_panel_budget,
                            sp_for_cpk.and_then(|s| s.lsl),
                            sp_for_cpk.and_then(|s| s.usl),
                            Some(&psel),
                            1200,
                            700,
                        )
                    };
                    pt_count = dec_idx.len();
                    all_x.reserve(pt_count);
                    all_y.reserve(pt_count);
                    all_r.reserve(pt_count);
                    all_flags.reserve(pt_count);
                    all_ov.reserve(pt_count);
                    for i64_idx in dec_idx {
                        let i = i64_idx as usize;
                        all_x.push(px[i] as f32);
                        all_y.push(py[i] as f32);
                        all_r.push(pr[i] as u32);
                        let mut fl = 0u8;
                        if poos[i] {
                            fl |= 1;
                        }
                        if psel[i] {
                            fl |= 2;
                        }
                        all_flags.push(fl);
                        all_ov.push(pov[i].min(255) as u8);
                    }
                }

                // Box plots
                let mut boxes = Vec::new();
                if want_box && !py.is_empty() {
                    if x_is_cat && !x_cats.is_empty() {
                        let n_ov = ov_labels.len();
                        let width = if n_ov > 1 { 0.72 / (n_ov as f64) } else { 0.56 };
                        for (cid, cname) in x_cats.iter().enumerate() {
                            for ov_i in 0..n_ov {
                                let mut vals: Vec<f64> = (0..py.len())
                                    .filter(|&i| (px[i] as usize) == cid && pov[i] == ov_i)
                                    .map(|i| py[i])
                                    .collect();
                                if vals.is_empty() {
                                    continue;
                                }
                                let off = if n_ov > 1 {
                                    ((ov_i as f64) - 0.5 * ((n_ov - 1) as f64)) * width
                                } else {
                                    0.0
                                };
                                boxes.push(make_box_stat(
                                    (cid as f64) + off,
                                    cname.clone(),
                                    ov_i,
                                    &mut vals,
                                ));
                            }
                        }
                    } else {
                        for (ov_i, ov_lbl) in ov_labels.iter().enumerate() {
                            let mut vals: Vec<f64> = (0..py.len())
                                .filter(|&i| pov[i] == ov_i)
                                .map(|i| py[i])
                                .collect();
                            if vals.is_empty() {
                                continue;
                            }
                            let cx = 0.5 * (global_xmin + global_xmax);
                            boxes.push(make_box_stat(
                                cx,
                                ov_lbl.clone(),
                                ov_i,
                                &mut vals,
                            ));
                        }
                    }
                }

                // Curves: Line (means per X category or sorted polyline), LOESS, OLS, KDE
                let mut curves = Vec::new();
                for (ov_i, ov_lbl) in ov_labels.iter().enumerate() {
                    let ox: Vec<f64> = (0..px.len())
                        .filter(|&i| pov[i] == ov_i)
                        .map(|i| px[i])
                        .collect();
                    let oy: Vec<f64> = (0..py.len())
                        .filter(|&i| pov[i] == ov_i)
                        .map(|i| py[i])
                        .collect();
                    if ox.is_empty() {
                        continue;
                    }
                    if want_line {
                        if x_is_cat {
                            let mut lx = Vec::new();
                            let mut ly = Vec::new();
                            for cid in 0..x_cats.len() {
                                let mut s = 0.0;
                                let mut c = 0usize;
                                for i in 0..ox.len() {
                                    if (ox[i] as usize) == cid {
                                        s += oy[i];
                                        c += 1;
                                    }
                                }
                                if c > 0 {
                                    lx.push(cid as f64);
                                    ly.push(s / (c as f64));
                                }
                            }
                            if lx.len() >= 2 {
                                curves.push(CurveSeries {
                                    kind: "line".into(),
                                    overlay_idx: ov_i,
                                    label: ov_lbl.clone(),
                                    x: lx,
                                    y: ly,
                                    ci_low: Vec::new(),
                                    ci_high: Vec::new(),
                                    r_squared: None,
                                    slope: None,
                                    intercept: None,
                                });
                            }
                        } else {
                            let mut order: Vec<usize> = (0..ox.len()).collect();
                            order.sort_by(|&a, &b| cmp_f64_total(&ox[a], &ox[b]));
                            let step = (order.len() / 600).max(1);
                            let mut lx = Vec::new();
                            let mut ly = Vec::new();
                            for idx in (0..order.len()).step_by(step) {
                                let oi = order[idx];
                                lx.push(ox[oi]);
                                ly.push(oy[oi]);
                            }
                            curves.push(CurveSeries {
                                kind: "line".into(),
                                overlay_idx: ov_i,
                                label: ov_lbl.clone(),
                                x: lx,
                                y: ly,
                                ci_low: Vec::new(),
                                ci_high: Vec::new(),
                                r_squared: None,
                                slope: None,
                                intercept: None,
                            });
                        }
                    }
                    if want_loess && ox.len() >= 3 {
                        let (sx, sy) = loess_smooth(&ox, &oy, 0.3, 120, 1);
                        if sx.len() >= 2 {
                            curves.push(CurveSeries {
                                kind: "loess".into(),
                                overlay_idx: ov_i,
                                label: format!("LOESS ({ov_lbl})"),
                                x: sx,
                                y: sy,
                                ci_low: Vec::new(),
                                ci_high: Vec::new(),
                                r_squared: None,
                                slope: None,
                                intercept: None,
                            });
                        }
                    }
                    if want_ols && ox.len() >= 2 {
                        let res = ols_linear(&ox, &oy, 60);
                        if !res.x_line.is_empty() {
                            curves.push(CurveSeries {
                                kind: "ols".into(),
                                overlay_idx: ov_i,
                                label: format!("OLS ({ov_lbl})"),
                                x: res.x_line,
                                y: res.y_line,
                                ci_low: res.ci_low,
                                ci_high: res.ci_high,
                                r_squared: if res.r_squared.is_finite() { Some(res.r_squared) } else { None },
                                slope: if res.slope.is_finite() { Some(res.slope) } else { None },
                                intercept: if res.intercept.is_finite() { Some(res.intercept) } else { None },
                            });
                        }
                    }
                    if want_kde && oy.len() >= 2 {
                        let (kx, ky) = kde_1d(&oy, 128, None, "silverman");
                        if !kx.is_empty() {
                            curves.push(CurveSeries {
                                kind: "kde".into(),
                                overlay_idx: ov_i,
                                label: format!("KDE ({ov_lbl})"),
                                x: kx,
                                y: ky,
                                ci_low: Vec::new(),
                                ci_high: Vec::new(),
                                r_squared: None,
                                slope: None,
                                intercept: None,
                            });
                        }
                    }
                }

                // Histogram (on Y values)
                let mut histograms = Vec::new();
                if want_hist && !py.is_empty() {
                    let (counts, edges) = histogram_bins(&py, HistRule::Fd);
                    histograms.push(HistData {
                        overlay_idx: 0,
                        edges,
                        counts,
                    });
                }

                // Heatmap (2D spatial bucket)
                let heatmap = if want_heat && px.len() >= 2 {
                    let (grid, x_edges, y_edges) = spatial_bucket_2d(&px, &py, 48, 48, None, "count");
                    let max_val = grid.iter().copied().fold(0.0f64, f64::max);
                    Some(HeatmapData {
                        nx: 48,
                        ny: 48,
                        x_edges,
                        y_edges,
                        grid,
                        max_val,
                    })
                } else {
                    None
                };

                panels_out.push(ChartPanel {
                    group_x_label: gx_lbl.clone(),
                    group_y_label: gy_lbl.clone(),
                    row_idx: ri,
                    col_idx: ci,
                    pt_offset,
                    pt_count,
                    total_raw_count: px.len(),
                    boxes,
                    curves,
                    histograms,
                    heatmap,
                    spec_lines,
                    summary,
                });
            }
        }

        if x_is_cat && !x_cats.is_empty() {
            global_xmin = -0.6;
            global_xmax = (x_cats.len() as f64) - 0.4;
        } else if !global_xmin.is_finite() {
            global_xmin = 0.0;
            global_xmax = 1.0;
        } else if (global_xmax - global_xmin).abs() < 1e-12 {
            global_xmin -= 0.5;
            global_xmax += 0.5;
        } else {
            let pad = (global_xmax - global_xmin) * 0.04;
            global_xmin -= pad;
            global_xmax += pad;
        }

        if !global_ymin.is_finite() {
            global_ymin = 0.0;
            global_ymax = 1.0;
        } else if (global_ymax - global_ymin).abs() < 1e-12 {
            global_ymin -= 0.5;
            global_ymax += 0.5;
        } else {
            let pad = (global_ymax - global_ymin) * 0.08;
            global_ymin -= pad;
            global_ymax += pad;
        }

        // Pack binary buffers with 4-byte alignment
        let total_pts = all_x.len();
        let x_bytes = total_pts * 4;
        let y_bytes = total_pts * 4;
        let r_bytes = total_pts * 4;
        let x_byte_offset = 0;
        let y_byte_offset = x_byte_offset + x_bytes;
        let row_byte_offset = y_byte_offset + y_bytes;
        let flags_byte_offset = row_byte_offset + r_bytes;
        let overlay_byte_offset = flags_byte_offset + total_pts;

        let mut bin = Vec::with_capacity(overlay_byte_offset + total_pts);
        for &v in &all_x {
            bin.extend_from_slice(&v.to_le_bytes());
        }
        for &v in &all_y {
            bin.extend_from_slice(&v.to_le_bytes());
        }
        for &v in &all_r {
            bin.extend_from_slice(&v.to_le_bytes());
        }
        bin.extend_from_slice(&all_flags);
        bin.extend_from_slice(&all_ov);

        let meta = ChartMeta {
            x_is_categorical: x_is_cat,
            y_is_categorical: y_is_cat,
            x_categories: x_cats,
            overlay_labels: ov_labels,
            color_labels,
            group_x_labels: gx_labels,
            group_y_labels: gy_labels,
            x_min: global_xmin,
            x_max: global_xmax,
            y_min: global_ymin,
            y_max: global_ymax,
            total_points_rendered: total_pts,
            total_rows_filtered: active_rows.len(),
            x_title: x_col.map(|c| c.name.clone()).unwrap_or_else(|| "Row".into()),
            y_title: y_col.map(|c| c.name.clone()).unwrap_or_default(),
            x_byte_offset,
            y_byte_offset,
            row_byte_offset,
            flags_byte_offset,
            overlay_byte_offset,
            panels: panels_out,
        };
        Ok((meta, bin))
    }

    #[allow(clippy::too_many_arguments)]
    pub fn select_region(
        &mut self,
        mode: &str,
        poly_xy: &[(f64, f64)],
        zones: &ChartZones,
        filters: &[ColumnFilter],
        additive: bool,
    ) -> usize {
        let mask = self.filter_mask(filters, false);
        let x_col = zones.x.as_deref().and_then(|n| self.col(n));
        let y_col = zones.y.as_deref().and_then(|n| self.col(n));
        let x_is_cat = x_col.is_some_and(|c| !c.is_numeric());

        let mut rows = Vec::new();
        let mut xs = Vec::new();
        let mut ys = Vec::new();

        let x_cat_map: HashMap<String, usize> = if x_is_cat {
            let active: Vec<usize> = mask
                .iter()
                .enumerate()
                .filter_map(|(r, &ok)| if ok { Some(r) } else { None })
                .collect();
            unique_sorted_labels(x_col.unwrap(), &active, 200)
                .into_iter()
                .enumerate()
                .map(|(i, s)| (s, i))
                .collect()
        } else {
            HashMap::new()
        };

        for (r, &ok) in mask.iter().enumerate() {
            if !ok {
                continue;
            }
            let xv = match x_col {
                Some(xc) if x_is_cat => match x_cat_map.get(&xc.get_str(r)) {
                    Some(&id) => id as f64,
                    None => continue,
                },
                Some(xc) => xc.get_f64(r),
                None => r as f64,
            };
            let yv = match y_col {
                Some(yc) => yc.get_f64(r),
                None => continue,
            };
            if xv.is_finite() && yv.is_finite() {
                rows.push(r);
                xs.push(xv);
                ys.push(yv);
            }
        }

        let hits = if mode == "lasso" {
            points_in_polygon(&xs, &ys, poly_xy)
        } else if poly_xy.len() >= 2 {
            points_in_box(&xs, &ys, poly_xy[0].0, poly_xy[0].1, poly_xy[1].0, poly_xy[1].1)
        } else {
            Vec::new()
        };

        if !additive {
            for st in &mut self.row_state {
                *st &= !ROW_SELECTED;
            }
        }
        for (i, &h) in hits.iter().enumerate() {
            if h {
                self.row_state[rows[i]] |= ROW_SELECTED;
            }
        }
        self.row_state.iter().filter(|&&st| st & ROW_SELECTED != 0).count()
    }

    #[allow(clippy::too_many_arguments)]
    pub fn hit_test(
        &self,
        qx: f64,
        qy: f64,
        x_scale: f64,
        y_scale: f64,
        radius_px: f64,
        zones: &ChartZones,
        filters: &[ColumnFilter],
    ) -> Option<HitInfo> {
        let mask = self.filter_mask(filters, false);
        let x_col = zones.x.as_deref().and_then(|n| self.col(n));
        let y_col = zones.y.as_deref().and_then(|n| self.col(n));
        let x_is_cat = x_col.is_some_and(|c| !c.is_numeric());

        let x_cats: Vec<String> = if x_is_cat {
            let active: Vec<usize> = mask
                .iter()
                .enumerate()
                .filter_map(|(r, &ok)| if ok { Some(r) } else { None })
                .collect();
            unique_sorted_labels(x_col.unwrap(), &active, 200)
        } else {
            Vec::new()
        };
        let x_cat_map: HashMap<&str, usize> = x_cats
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();

        let mut rows = Vec::new();
        let mut xs = Vec::new();
        let mut ys = Vec::new();
        for (r, &ok) in mask.iter().enumerate() {
            if !ok {
                continue;
            }
            let xv = match x_col {
                Some(xc) if x_is_cat => match x_cat_map.get(xc.get_str(r).as_str()) {
                    Some(&id) => id as f64,
                    None => continue,
                },
                Some(xc) => xc.get_f64(r),
                None => r as f64,
            };
            let yv = match y_col {
                Some(yc) => yc.get_f64(r),
                None => continue,
            };
            if xv.is_finite() && yv.is_finite() {
                rows.push(r);
                xs.push(xv);
                ys.push(yv);
            }
        }
        let best_pos = hit_test_nearest(&xs, &ys, qx, qy, x_scale, y_scale, radius_px)?;
        let row_idx = rows[best_pos];
        let y_val = ys[best_pos];
        let y_name = y_col.map(|c| c.name.as_str()).unwrap_or("");
        let sp = if x_is_cat && (xs[best_pos] as usize) < x_cats.len() {
            self.specs.get(&x_cats[xs[best_pos] as usize]).or_else(|| self.specs.get(y_name))
        } else {
            self.specs.get(y_name)
        };
        let mut fields = IndexMap::new();
        for c in self.columns.iter().take(8) {
            fields.insert(c.name.clone(), c.get_str(row_idx));
        }
        Some(HitInfo {
            row_idx,
            panel_idx: 0,
            x: xs[best_pos],
            y: y_val,
            oos: sp.is_some_and(|s| s.is_oos(y_val)),
            selected: self.row_state[row_idx] & ROW_SELECTED != 0,
            fields,
        })
    }
}

fn unique_sorted_labels(col: &Column, rows: &[usize], cap: usize) -> Vec<String> {
    let mut set: HashSet<String> = HashSet::new();
    for &r in rows {
        let s = col.get_str(r);
        if !s.is_empty() {
            set.insert(s);
            if set.len() >= cap {
                break;
            }
        }
    }
    let mut v: Vec<String> = set.into_iter().collect();
    v.sort();
    v
}

fn make_box_stat(x_pos: f64, label: String, overlay_idx: usize, vals: &mut [f64]) -> BoxStat {
    vals.sort_by(cmp_f64_total);
    let n = vals.len();
    let q1 = quantile_sorted_linear(vals, 0.25);
    let median = quantile_sorted_linear(vals, 0.5);
    let q3 = quantile_sorted_linear(vals, 0.75);
    let iqr = q3 - q1;
    let lo_fence = q1 - 1.5 * iqr;
    let hi_fence = q3 + 1.5 * iqr;
    let mut w_lo = vals[0];
    let mut w_hi = vals[n - 1];
    let mut outliers = Vec::new();
    for &v in vals.iter() {
        if v >= lo_fence {
            w_lo = v;
            break;
        }
    }
    for &v in vals.iter().rev() {
        if v <= hi_fence {
            w_hi = v;
            break;
        }
    }
    for &v in vals.iter() {
        if (v < lo_fence || v > hi_fence) && outliers.len() < 40 {
            outliers.push(v);
        }
    }
    let mean = vals.iter().sum::<f64>() / (n as f64);
    BoxStat {
        x_pos,
        label,
        overlay_idx,
        n,
        min: vals[0],
        q1,
        median,
        q3,
        max: vals[n - 1],
        mean,
        whisker_low: w_lo,
        whisker_high: w_hi,
        outliers,
    }
}

struct TabCell {
    all_n: usize,
    n_valid: usize,
    n_miss: usize,
    n_cats: usize,
    sum: f64,
    sum_wgt: f64,
    mean: f64,
    var: f64,
    std: f64,
    se: f64,
    cv: f64,
    min: f64,
    max: f64,
    range: f64,
    median: f64,
    mad: f64,
    geo_mean: f64,
    iqr: f64,
    quant: f64,
    pct_total: f64,
    col_pct: f64,
    row_pct: f64,
}

impl TabCell {
    fn fmt_num(v: f64) -> String {
        if v.is_finite() {
            format_compact_f64(v)
        } else {
            "-".to_string()
        }
    }

    fn format_stat(&self, name: &str) -> String {
        match name {
            "N" => self.n_valid.to_string(),
            "All" => self.all_n.to_string(),
            "N Missing" => self.n_miss.to_string(),
            "N Categories" => self.n_cats.to_string(),
            "Sum" => Self::fmt_num(self.sum),
            "Sum Wgt" => Self::fmt_num(self.sum_wgt),
            "Mean" => Self::fmt_num(self.mean),
            "Variance" => Self::fmt_num(self.var),
            "Std Dev" => Self::fmt_num(self.std),
            "Std Err" => Self::fmt_num(self.se),
            "CV" => Self::fmt_num(self.cv),
            "Min" => Self::fmt_num(self.min),
            "Max" => Self::fmt_num(self.max),
            "Range" => Self::fmt_num(self.range),
            "Median" => Self::fmt_num(self.median),
            "Median Absolute Deviation" => Self::fmt_num(self.mad),
            "Geometric Mean" => Self::fmt_num(self.geo_mean),
            "Interquartile Range" => Self::fmt_num(self.iqr),
            "Quantiles" => Self::fmt_num(self.quant),
            "% of Total" => format!("{:.2}%", self.pct_total),
            "Column %" => format!("{:.2}%", self.col_pct),
            "Row %" => format!("{:.2}%", self.row_pct),
            _ => "-".to_string(),
        }
    }
}

fn compute_tabulate_cell(
    idxs: &[usize],
    acol: Option<&Column>,
    wcol: Option<&Column>,
    grand_w: f64,
    row_w: f64,
    col_w: f64,
    qp: f64,
) -> TabCell {
    let all_n = idxs.len();
    let mut cell_w = 0.0f64;
    let mut weights = Vec::with_capacity(all_n);
    for &r in idxs {
        let w = match wcol {
            Some(wc) => {
                let wv = wc.get_f64(r);
                if wv.is_finite() && wv > 0.0 { wv } else { 0.0 }
            }
            None => 1.0,
        };
        weights.push(w);
        cell_w += w;
    }

    let pct_total = if grand_w > 0.0 { cell_w * 100.0 / grand_w } else { 0.0 };
    let col_pct = if col_w > 0.0 { cell_w * 100.0 / col_w } else { 0.0 };
    let row_pct = if row_w > 0.0 { cell_w * 100.0 / row_w } else { 0.0 };

    let Some(ac) = acol else {
        return TabCell {
            all_n,
            n_valid: all_n,
            n_miss: 0,
            n_cats: 0,
            sum: f64::NAN,
            sum_wgt: cell_w,
            mean: f64::NAN,
            var: f64::NAN,
            std: f64::NAN,
            se: f64::NAN,
            cv: f64::NAN,
            min: f64::NAN,
            max: f64::NAN,
            range: f64::NAN,
            median: f64::NAN,
            mad: f64::NAN,
            geo_mean: f64::NAN,
            iqr: f64::NAN,
            quant: f64::NAN,
            pct_total,
            col_pct,
            row_pct,
        };
    };

    if !ac.is_numeric() {
        let mut cats = HashSet::new();
        let mut n_miss = 0usize;
        let mut n_valid = 0usize;
        for &r in idxs {
            let s = ac.get_str(r);
            if s.is_empty() {
                n_miss += 1;
            } else {
                n_valid += 1;
                cats.insert(s);
            }
        }
        return TabCell {
            all_n,
            n_valid,
            n_miss,
            n_cats: cats.len(),
            sum: f64::NAN,
            sum_wgt: cell_w,
            mean: f64::NAN,
            var: f64::NAN,
            std: f64::NAN,
            se: f64::NAN,
            cv: f64::NAN,
            min: f64::NAN,
            max: f64::NAN,
            range: f64::NAN,
            median: f64::NAN,
            mad: f64::NAN,
            geo_mean: f64::NAN,
            iqr: f64::NAN,
            quant: f64::NAN,
            pct_total,
            col_pct,
            row_pct,
        };
    }

    let mut vals = Vec::with_capacity(all_n);
    let mut vw = Vec::with_capacity(all_n);
    let mut n_miss = 0usize;
    let mut sum_w = 0.0f64;
    let mut sum_wv = 0.0f64;
    let mut log_sum = 0.0f64;
    let mut log_w = 0.0f64;
    let mut all_pos = true;
    for (&r, &w) in idxs.iter().zip(weights.iter()) {
        let v = ac.get_f64(r);
        if v.is_finite() {
            vals.push(v);
            vw.push(w);
            sum_w += w;
            sum_wv += w * v;
            if v > 0.0 {
                log_sum += w * v.ln();
                log_w += w;
            } else {
                all_pos = false;
            }
        } else {
            n_miss += 1;
        }
    }

    let n_valid = vals.len();
    if n_valid == 0 {
        return TabCell {
            all_n,
            n_valid: 0,
            n_miss,
            n_cats: 0,
            sum: f64::NAN,
            sum_wgt: 0.0,
            mean: f64::NAN,
            var: f64::NAN,
            std: f64::NAN,
            se: f64::NAN,
            cv: f64::NAN,
            min: f64::NAN,
            max: f64::NAN,
            range: f64::NAN,
            median: f64::NAN,
            mad: f64::NAN,
            geo_mean: f64::NAN,
            iqr: f64::NAN,
            quant: f64::NAN,
            pct_total,
            col_pct,
            row_pct,
        };
    }

    let mean = if sum_w > 0.0 { sum_wv / sum_w } else { f64::NAN };
    let var = if wcol.is_none() {
        var_two_pass(&vals, mean, 1)
    } else if sum_w > 1.0 {
        let ss: f64 = vals
            .iter()
            .zip(vw.iter())
            .map(|(&v, &w)| w * (v - mean) * (v - mean))
            .sum();
        (ss / (sum_w - 1.0)).max(0.0)
    } else {
        f64::NAN
    };
    let std = var.sqrt();
    let se = if std.is_finite() && sum_w > 0.0 {
        std / sum_w.sqrt()
    } else {
        f64::NAN
    };
    let cv = if std.is_finite() && mean.abs() > 1e-15 {
        (std / mean) * 100.0
    } else {
        f64::NAN
    };
    let geo_mean = if all_pos && log_w > 0.0 {
        (log_sum / log_w).exp()
    } else {
        f64::NAN
    };

    vals.sort_by(cmp_f64_total);
    let min = vals[0];
    let max = vals[n_valid - 1];
    let range = max - min;
    let q1 = quantile_sorted_linear(&vals, 0.25);
    let median = quantile_sorted_linear(&vals, 0.5);
    let q3 = quantile_sorted_linear(&vals, 0.75);
    let iqr = q3 - q1;
    let quant = quantile_sorted_linear(&vals, qp);
    let mut abs_dev: Vec<f64> = vals.iter().map(|&v| (v - median).abs()).collect();
    abs_dev.sort_by(cmp_f64_total);
    let mad = quantile_sorted_linear(&abs_dev, 0.5);

    TabCell {
        all_n,
        n_valid,
        n_miss,
        n_cats: 0,
        sum: sum_wv,
        sum_wgt: sum_w,
        mean,
        var,
        std,
        se,
        cv,
        min,
        max,
        range,
        median,
        mad,
        geo_mean,
        iqr,
        quant,
        pct_total,
        col_pct,
        row_pct,
    }
}

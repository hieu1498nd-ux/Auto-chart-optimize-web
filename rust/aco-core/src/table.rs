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
    hexbin_aggregate, hit_test_nearest, oos_envelope_decimate, points_in_box, points_in_polygon,
    spatial_bucket_2d,
};
use crate::io::strip_display_prefix;
use crate::stats::{
    cmp_f64_total, cpk_stats, cubic_spline_smooth, empirical_cdf, histogram_bins, imr_chart,
    kde_1d, kde_2d, loess_smooth, mean_f64, ols_linear, quantile_sorted_linear, var_two_pass,
    variability_stats, xbar_r_chart_fixed, xbar_r_chart_grouped, HistRule,
};

pub const ROW_SELECTED: u8 = 1;
pub const ROW_EXCLUDED: u8 = 2;
pub const ROW_HIDDEN: u8 = 4;
pub const ROW_LABELED: u8 = 8;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ModelingType {
    Continuous,
    Nominal,
    Ordinal,
}

impl ModelingType {
    pub fn as_str(self) -> &'static str {
        match self {
            ModelingType::Continuous => "Continuous",
            ModelingType::Nominal => "Nominal",
            ModelingType::Ordinal => "Ordinal",
        }
    }
}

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
    /// Explicit modeling type override (`None` infers Continuous for numeric, Nominal otherwise).
    pub modeling_type: Option<ModelingType>,
}

impl Column {
    pub fn is_numeric(&self) -> bool {
        matches!(self.data, ColumnData::Numeric(_))
    }

    pub fn resolved_modeling_type(&self) -> ModelingType {
        self.modeling_type.unwrap_or_else(|| {
            if self.is_numeric() {
                ModelingType::Continuous
            } else {
                ModelingType::Nominal
            }
        })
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
            modeling_type: self.modeling_type,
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
    pub parent_id: Option<u32>,
    pub root_id: Option<u32>,
    pub specs: IndexMap<String, SpecLimit>,
    pub row_state: Vec<u8>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ColumnSchema {
    pub name: String,
    pub dtype: String,
    pub modeling_type: String,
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
    pub parent_id: Option<u32>,
    pub root_id: Option<u32>,
    pub selected_count: usize,
    pub excluded_count: usize,
    pub hidden_count: usize,
    pub labeled_count: usize,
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
    pub freq_col: Option<String>,
    #[serde(default)]
    pub page_col: Option<String>,
    #[serde(default)]
    pub page_value: Option<String>,
    #[serde(default)]
    pub include_row_all: bool,
    #[serde(default)]
    pub include_col_all: bool,
    #[serde(default)]
    pub stats: Vec<String>,
    #[serde(default)]
    pub filters: Vec<ColumnFilter>,
    #[serde(default = "default_filter_combinator")]
    pub filter_combinator: String,
    #[serde(default = "default_quantile_p")]
    pub quantile_p: f64,
    #[serde(default)]
    pub format_decimals: Option<usize>,
}

fn default_quantile_p() -> f64 {
    0.5
}

fn default_filter_combinator() -> String {
    "AND".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HeaderCell {
    pub label: String,
    pub colspan: usize,
    pub rowspan: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TabulateResult {
    pub headers: Vec<String>,
    pub rows: Vec<Vec<String>>,
    pub total_rows: usize,
    #[serde(default)]
    pub col_header_rows: Vec<Vec<HeaderCell>>,
    #[serde(default = "default_one")]
    pub row_header_cols: usize,
    #[serde(default)]
    pub is_all_row: Vec<bool>,
    #[serde(default)]
    pub page_values: Vec<String>,
    #[serde(default)]
    pub active_page: Option<String>,
}

fn default_one() -> usize {
    1
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct ChartZones {
    #[serde(default)]
    pub x: Option<String>,
    #[serde(default)]
    pub y: Option<String>,
    #[serde(default)]
    pub group_x: Option<String>,
    #[serde(default)]
    pub group_y: Option<String>,
    #[serde(default)]
    pub overlay: Option<String>,
    #[serde(default)]
    pub color: Option<String>,
    #[serde(default)]
    pub size: Option<String>,
    #[serde(default)]
    pub map_shape: Option<String>,
    #[serde(default)]
    pub freq: Option<String>,
    #[serde(default)]
    pub wrap: Option<String>,
    #[serde(default)]
    pub page: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BoxOptions {
    #[serde(default = "default_true")]
    pub show_outliers: bool,
    #[serde(default = "default_box_style")]
    pub box_style: String,
    #[serde(default = "default_width_prop")]
    pub width_prop: f64,
}

impl Default for BoxOptions {
    fn default() -> Self {
        Self {
            show_outliers: true,
            box_style: default_box_style(),
            width_prop: default_width_prop(),
        }
    }
}

fn default_box_style() -> String {
    "Outlier".to_string()
}

fn default_width_prop() -> f64 {
    0.55
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SmootherOptions {
    #[serde(default = "default_smoother_kind")]
    pub kind: String,
    #[serde(default = "default_smoother_span")]
    pub span: f64,
}

impl Default for SmootherOptions {
    fn default() -> Self {
        Self {
            kind: default_smoother_kind(),
            span: default_smoother_span(),
        }
    }
}

fn default_smoother_kind() -> String {
    "loess".to_string()
}

fn default_smoother_span() -> f64 {
    0.35
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct LineOptions {
    #[serde(default = "default_line_summary")]
    pub summary: String,
    #[serde(default = "default_true")]
    pub connect_through: bool,
    #[serde(default)]
    pub unit_col: Option<String>,
}

impl Default for LineOptions {
    fn default() -> Self {
        Self {
            summary: default_line_summary(),
            connect_through: true,
            unit_col: None,
        }
    }
}

fn default_line_summary() -> String {
    "Mean".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptionOptions {
    #[serde(default = "default_caption_stat")]
    pub stat: String,
    #[serde(default = "default_caption_decimals")]
    pub decimals: usize,
}

impl Default for CaptionOptions {
    fn default() -> Self {
        Self {
            stat: default_caption_stat(),
            decimals: default_caption_decimals(),
        }
    }
}

fn default_caption_stat() -> String {
    "Mean".to_string()
}

fn default_caption_decimals() -> usize {
    3
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ControlOptions {
    #[serde(default = "default_subgroup_size")]
    pub subgroup_size: usize,
}

impl Default for ControlOptions {
    fn default() -> Self {
        Self {
            subgroup_size: default_subgroup_size(),
        }
    }
}

fn default_subgroup_size() -> usize {
    5
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ChartRequest {
    pub zones: ChartZones,
    #[serde(default)]
    pub elements: Vec<String>,
    #[serde(default)]
    pub filters: Vec<ColumnFilter>,
    #[serde(default = "default_filter_combinator")]
    pub filter_combinator: String,
    #[serde(default)]
    pub page_value: Option<String>,
    #[serde(default = "default_max_points")]
    pub max_points: usize,
    #[serde(default = "default_true")]
    pub show_specs: bool,
    #[serde(default)]
    pub spec_override: Option<SpecLimit>,
    #[serde(default)]
    pub box_options: BoxOptions,
    #[serde(default)]
    pub smoother_options: SmootherOptions,
    #[serde(default)]
    pub line_options: LineOptions,
    #[serde(default)]
    pub caption_options: CaptionOptions,
    #[serde(default)]
    pub control_options: ControlOptions,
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
    pub kind: String, // "line" | "loess" | "spline" | "ols" | "kde" | "area" | "cdf"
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
pub struct TrajectoryLine {
    pub unit_id: String,
    pub x: Vec<f64>,
    pub y: Vec<f64>,
    pub is_fail: bool,
    pub is_selected: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BarStat {
    pub x_pos: f64,
    pub label: String,
    pub overlay_idx: usize,
    pub value: f64,
    pub err_low: f64,
    pub err_high: f64,
    pub n: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EllipseStat {
    pub overlay_idx: usize,
    pub cx: f64,
    pub cy: f64,
    pub rx: f64,
    pub ry: f64,
    pub angle_rad: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ContourData {
    pub nx: usize,
    pub ny: usize,
    pub x_edges: Vec<f64>,
    pub y_edges: Vec<f64>,
    pub grid: Vec<f64>,
    pub levels: Vec<f64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PartSlice {
    pub label: String,
    pub value: f64,
    pub pct: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MosaicSeg {
    pub y_label: String,
    pub frac: f64,
    pub count: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MosaicCol {
    pub x_label: String,
    pub width_frac: f64,
    pub total: usize,
    pub segments: Vec<MosaicSeg>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CaptionStat {
    pub x_pos: f64,
    pub label: String,
    pub value: f64,
    pub n: usize,
    pub stat_name: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ViolinStat {
    pub x_pos: f64,
    pub overlay_idx: usize,
    pub y_grid: Vec<f64>,
    pub density: Vec<f64>,
    pub median: f64,
    pub q1: f64,
    pub q3: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HexCell {
    pub cx: f64,
    pub cy: f64,
    pub count: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VariabilityPayload {
    pub cell_labels: Vec<String>,
    pub means: Vec<f64>,
    pub stds: Vec<f64>,
    pub counts: Vec<usize>,
    pub grand_mean: f64,
    pub pooled_std: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ControlChartPayload {
    pub kind: String, // "xbar_r" | "imr"
    pub x_labels: Vec<String>,
    pub primary: Vec<f64>,
    pub secondary: Vec<f64>,
    pub cl1: f64,
    pub ucl1: f64,
    pub lcl1: f64,
    pub cl2: f64,
    pub ucl2: f64,
    pub lcl2: f64,
    pub ooc_indices: Vec<usize>,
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
    #[serde(default)]
    pub x_labels: Vec<String>,
    #[serde(default)]
    pub y_labels: Vec<String>,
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
    #[serde(default)]
    pub wrap_label: Option<String>,
    pub row_idx: usize,
    pub col_idx: usize,
    pub pt_offset: usize,
    pub pt_count: usize,
    pub total_raw_count: usize,
    pub boxes: Vec<BoxStat>,
    pub curves: Vec<CurveSeries>,
    #[serde(default)]
    pub trajectories: Vec<TrajectoryLine>,
    #[serde(default)]
    pub bars: Vec<BarStat>,
    #[serde(default)]
    pub ellipses: Vec<EllipseStat>,
    #[serde(default)]
    pub contours: Option<ContourData>,
    pub histograms: Vec<HistData>,
    pub heatmap: Option<HeatmapData>,
    #[serde(default)]
    pub pies: Vec<PartSlice>,
    #[serde(default)]
    pub treemap: Vec<PartSlice>,
    #[serde(default)]
    pub mosaic: Vec<MosaicCol>,
    #[serde(default)]
    pub captions: Vec<CaptionStat>,
    #[serde(default)]
    pub violins: Vec<ViolinStat>,
    #[serde(default)]
    pub hexbins: Vec<HexCell>,
    #[serde(default)]
    pub variability: Option<VariabilityPayload>,
    #[serde(default)]
    pub control_chart: Option<ControlChartPayload>,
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
    #[serde(default)]
    pub page_values: Vec<String>,
    #[serde(default)]
    pub active_page: Option<String>,
    #[serde(default)]
    pub wrap_cols: usize,
    #[serde(default)]
    pub wrap_rows: usize,
    pub x_min: f64,
    pub x_max: f64,
    pub y_min: f64,
    pub y_max: f64,
    pub total_points_rendered: usize,
    pub total_rows_filtered: usize,
    pub x_title: String,
    pub y_title: String,
    /// Binary payload layout: [x: f32*N][y: f32*N][row_idx: u32*N][flags: u8*N][overlay: u8*N][pad][size?: f32*N]
    pub x_byte_offset: usize,
    pub y_byte_offset: usize,
    pub row_byte_offset: usize,
    pub flags_byte_offset: usize,
    pub overlay_byte_offset: usize,
    #[serde(default)]
    pub size_byte_offset: Option<usize>,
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
        modeling_type: None,
    }
}

impl DataTable {
    pub fn col_index(&self, name: &str) -> Option<usize> {
        self.columns.iter().position(|c| c.name == name)
    }

    pub fn col(&self, name: &str) -> Option<&Column> {
        self.columns.iter().find(|c| c.name == name)
    }

    pub fn row_state_counts(&self) -> (usize, usize, usize, usize) {
        let mut s = 0usize;
        let mut e = 0usize;
        let mut h = 0usize;
        let mut l = 0usize;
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
            if st & ROW_LABELED != 0 {
                l += 1;
            }
        }
        (s, e, h, l)
    }

    pub fn set_specs_batch(&mut self, updates: &[(String, SpecLimit)]) {
        for (col, sp) in updates {
            let trimmed = col.trim();
            if trimmed.is_empty() {
                continue;
            }
            if sp.lsl.is_none() && sp.nominal.is_none() && sp.usl.is_none() {
                self.specs.shift_remove(trimmed);
            } else {
                self.specs.insert(trimmed.to_string(), sp.clone());
            }
        }
    }

    pub fn schema_summary(&self) -> TableSchema {
        let (selected_count, excluded_count, hidden_count, labeled_count) = self.row_state_counts();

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
                modeling_type: c.resolved_modeling_type().as_str().to_string(),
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
            parent_id: self.parent_id,
            root_id: self.root_id,
            selected_count,
            excluded_count,
            hidden_count,
            labeled_count,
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
            let mut uniq: HashSet<u64> = HashSet::new();
            for r in 0..self.row_count {
                let v = col.get_f64(r);
                if v.is_finite() {
                    if v < mn {
                        mn = v;
                    }
                    if v > mx {
                        mx = v;
                    }
                    if uniq.len() < 10_000 {
                        uniq.insert(v.to_bits());
                    }
                }
            }
            if !mn.is_finite() {
                return Ok(serde_json::json!({ "kind": "range", "min": null, "max": null, "total_uniques": 0 }));
            }
            Ok(serde_json::json!({ "kind": "range", "min": mn, "max": mx, "total_uniques": uniq.len() }))
        } else {
            let mut vals: Vec<String> = match &col.data {
                ColumnData::Categorical { dict, .. } => dict.iter().cloned().collect(),
                ColumnData::Numeric(_) => Vec::new(),
            };
            let total_uniques = vals.len();
            vals.sort();
            vals.truncate(max_uniques.max(1));
            Ok(serde_json::json!({ "kind": "categorical", "values": vals, "total_uniques": total_uniques }))
        }
    }

    pub fn filter_mask(&self, filters: &[ColumnFilter], include_hidden: bool) -> Vec<bool> {
        self.filter_mask_combined(filters, include_hidden, "AND")
    }

    pub fn filter_mask_combined(
        &self,
        filters: &[ColumnFilter],
        include_hidden: bool,
        combinator: &str,
    ) -> Vec<bool> {
        let mut base = vec![true; self.row_count];
        for (r, &st) in self.row_state.iter().enumerate() {
            if st & ROW_EXCLUDED != 0 || (!include_hidden && st & ROW_HIDDEN != 0) {
                base[r] = false;
            }
        }
        if filters.is_empty() {
            return base;
        }
        let is_or = combinator.trim().eq_ignore_ascii_case("OR");
        let mut combined = if is_or {
            vec![false; self.row_count]
        } else {
            base.clone()
        };
        let mut any_active_filter = false;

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
                any_active_filter = true;
                for r in 0..self.row_count {
                    if !base[r] {
                        continue;
                    }
                    let v = col.get_f64(r);
                    let hit = v.is_finite()
                        && !lo.is_some_and(|l| v < l)
                        && !hi.is_some_and(|u| v > u);
                    if is_or {
                        combined[r] |= hit;
                    } else {
                        combined[r] &= hit;
                    }
                }
            } else if let Some(ref inc) = flt.include {
                any_active_filter = true;
                let inc_set: HashSet<&str> = inc.iter().map(String::as_str).collect();
                match &col.data {
                    ColumnData::Categorical { dict, codes } => {
                        let allowed_codes: Vec<bool> =
                            dict.iter().map(|d| inc_set.contains(d.as_str())).collect();
                        let allow_missing = inc_set.contains("") || inc_set.contains("(Missing)");
                        for r in 0..self.row_count {
                            if !base[r] {
                                continue;
                            }
                            let c = codes[col.src_idx(r)];
                            let hit = if c < 0 {
                                allow_missing
                            } else {
                                allowed_codes[c as usize]
                            };
                            if is_or {
                                combined[r] |= hit;
                            } else {
                                combined[r] &= hit;
                            }
                        }
                    }
                    ColumnData::Numeric(_) => {
                        for r in 0..self.row_count {
                            if !base[r] {
                                continue;
                            }
                            let hit = inc_set.contains(col.get_str(r).as_str());
                            if is_or {
                                combined[r] |= hit;
                            } else {
                                combined[r] &= hit;
                            }
                        }
                    }
                }
            }
        }
        if is_or && !any_active_filter {
            return base;
        }
        combined
    }

    pub fn viewport_rows(
        &self,
        start: usize,
        count: usize,
        filters: &[ColumnFilter],
    ) -> (usize, Vec<Vec<String>>, Vec<u8>, Vec<usize>) {
        let (total, rows, states, idxs, _) =
            self.viewport_rows_full(start, count, filters, "AND", None, None, false);
        (total, rows, states, idxs)
    }

    #[allow(clippy::type_complexity)]
    pub fn viewport_rows_ext(
        &self,
        start: usize,
        count: usize,
        filters: &[ColumnFilter],
        search_text: Option<&str>,
        search_col: Option<&str>,
        fail_only: bool,
    ) -> (usize, Vec<Vec<String>>, Vec<u8>, Vec<usize>, Vec<Vec<usize>>) {
        self.viewport_rows_full(start, count, filters, "AND", search_text, search_col, fail_only)
    }

    #[allow(clippy::type_complexity, clippy::too_many_arguments)]
    pub fn viewport_rows_full(
        &self,
        start: usize,
        count: usize,
        filters: &[ColumnFilter],
        filter_combinator: &str,
        search_text: Option<&str>,
        search_col: Option<&str>,
        fail_only: bool,
    ) -> (usize, Vec<Vec<String>>, Vec<u8>, Vec<usize>, Vec<Vec<usize>>) {
        // Precompute direct spec lookup and paired Label column for stacked Data columns
        let col_specs: Vec<Option<&SpecLimit>> = self
            .columns
            .iter()
            .map(|c| self.specs.get(&c.name))
            .collect();
        let paired_label_for: Vec<Option<usize>> = self
            .columns
            .iter()
            .enumerate()
            .map(|(ci, c)| {
                if col_specs[ci].is_some() || !c.is_numeric() {
                    return None;
                }
                if c.name == "Data" {
                    self.col_index("Label")
                } else if let Some(suf) = c.name.strip_prefix("Data ") {
                    self.col_index(&format!("Label {suf}"))
                } else {
                    None
                }
            })
            .collect();

        let row_fail_cols = |r: usize| -> Vec<usize> {
            let mut fails = Vec::new();
            for (ci, col) in self.columns.iter().enumerate() {
                if !col.is_numeric() {
                    continue;
                }
                let val = col.get_f64(r);
                if !val.is_finite() {
                    continue;
                }
                if let Some(sp) = col_specs[ci] {
                    if sp.is_oos(val) {
                        fails.push(ci);
                    }
                } else if let Some(li) = paired_label_for[ci] {
                    let lbl = self.columns[li].get_str(r);
                    if let Some(sp) = self.specs.get(&lbl) {
                        if sp.is_oos(val) {
                            fails.push(ci);
                        }
                    }
                }
            }
            fails
        };

        let q_low = search_text
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(str::to_ascii_lowercase);
        let target_col_idx = search_col
            .map(str::trim)
            .filter(|s| !s.is_empty() && *s != "__all__" && !s.eq_ignore_ascii_case("all"))
            .and_then(|n| self.col_index(n));

        let has_filters = !filters.is_empty();
        let needs_scan = has_filters || q_low.is_some() || fail_only;

        let active_rows: Vec<usize> = if !needs_scan {
            let total = self.row_count;
            let lo = start.min(total);
            let hi = (lo + count).min(total);
            let idxs: Vec<usize> = (lo..hi).collect();
            let mut rows = Vec::with_capacity(idxs.len());
            let mut states = Vec::with_capacity(idxs.len());
            let mut fail_cells = Vec::with_capacity(idxs.len());
            for &r in &idxs {
                rows.push(self.columns.iter().map(|c| c.get_str(r)).collect());
                states.push(self.row_state[r]);
                fail_cells.push(row_fail_cols(r));
            }
            return (total, rows, states, idxs, fail_cells);
        } else {
            let mask = if has_filters {
                self.filter_mask_combined(filters, true, filter_combinator)
            } else {
                vec![true; self.row_count]
            };
            let mut out = Vec::new();
            for (r, keep) in mask.into_iter().enumerate() {
                if !keep {
                    continue;
                }
                if let Some(ref q) = q_low {
                    let hit = match target_col_idx {
                        Some(ci) => self.columns[ci].get_str(r).to_ascii_lowercase().contains(q),
                        None => self
                            .columns
                            .iter()
                            .any(|c| c.get_str(r).to_ascii_lowercase().contains(q)),
                    };
                    if !hit {
                        continue;
                    }
                }
                if fail_only && row_fail_cols(r).is_empty() {
                    continue;
                }
                out.push(r);
            }
            out
        };

        let total = active_rows.len();
        let lo = start.min(total);
        let hi = (lo + count).min(total);
        let idxs = active_rows[lo..hi].to_vec();
        let mut rows = Vec::with_capacity(idxs.len());
        let mut states = Vec::with_capacity(idxs.len());
        let mut fail_cells = Vec::with_capacity(idxs.len());
        for &r in &idxs {
            rows.push(self.columns.iter().map(|c| c.get_str(r)).collect());
            states.push(self.row_state[r]);
            fail_cells.push(row_fail_cols(r));
        }
        (total, rows, states, idxs, fail_cells)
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
        self.stack_with_options(
            stack_cols,
            label_col,
            data_col,
            keep_mode,
            keep_cols,
            output_name,
            true,
            false,
            "last",
        )
    }

    #[allow(clippy::too_many_arguments)]
    pub fn stack_with_options(
        &self,
        stack_cols: &[String],
        label_col: &str,
        data_col: &str,
        keep_mode: StackKeepMode,
        keep_cols: &[String],
        output_name: &str,
        stack_by_row: bool,
        eliminate_missing: bool,
        move_cols: &str,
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
        let full_rows = base_rows * k;
        let stack_set: HashSet<usize> = stack_indices.iter().copied().collect();

        let kept_indices: Vec<usize> = match keep_mode {
            StackKeepMode::KeepAll => (0..self.columns.len())
                .filter(|i| !stack_set.contains(i))
                .collect(),
            StackKeepMode::KeepSelected => {
                let want: HashSet<&str> = keep_cols.iter().map(String::as_str).collect();
                (0..self.columns.len())
                    .filter(|&i| {
                        !stack_set.contains(&i) && want.contains(self.columns[i].name.as_str())
                    })
                    .collect()
            }
            StackKeepMode::DropAll => Vec::new(),
        };

        let mut used_names: HashSet<String> = HashSet::new();
        for &ki in &kept_indices {
            used_names.insert(self.columns[ki].name.clone());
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
        let all_numeric = stack_indices.iter().all(|&si| self.columns[si].is_numeric());

        let mut shared_map_vec = Vec::with_capacity(full_rows);
        let mut label_codes = Vec::with_capacity(full_rows);

        let (label_col_obj, data_col_obj) = if all_numeric {
            let mut data_vals = Vec::with_capacity(full_rows);
            if stack_by_row {
                for r in 0..base_rows {
                    let ru = r as u32;
                    for (li, &si) in stack_indices.iter().enumerate() {
                        let v = self.columns[si].get_f64(r);
                        if eliminate_missing && !v.is_finite() {
                            continue;
                        }
                        shared_map_vec.push(ru);
                        label_codes.push(li as i32);
                        data_vals.push(v);
                    }
                }
            } else {
                for (li, &si) in stack_indices.iter().enumerate() {
                    let col_ref = &self.columns[si];
                    for r in 0..base_rows {
                        let v = col_ref.get_f64(r);
                        if eliminate_missing && !v.is_finite() {
                            continue;
                        }
                        shared_map_vec.push(r as u32);
                        label_codes.push(li as i32);
                        data_vals.push(v);
                    }
                }
            }
            (
                Column {
                    name: final_label_name,
                    data: ColumnData::Categorical {
                        dict: Arc::new(label_dict),
                        codes: Arc::new(label_codes),
                    },
                    row_map: None,
                    modeling_type: Some(ModelingType::Nominal),
                },
                Column {
                    name: final_data_name,
                    data: ColumnData::Numeric(Arc::new(data_vals)),
                    row_map: None,
                    modeling_type: Some(ModelingType::Continuous),
                },
            )
        } else {
            let mut data_strs = Vec::with_capacity(full_rows);
            if stack_by_row {
                for r in 0..base_rows {
                    let ru = r as u32;
                    for (li, &si) in stack_indices.iter().enumerate() {
                        let s = self.columns[si].get_str(r);
                        if eliminate_missing && s.trim().is_empty() {
                            continue;
                        }
                        shared_map_vec.push(ru);
                        label_codes.push(li as i32);
                        data_strs.push(s);
                    }
                }
            } else {
                for (li, &si) in stack_indices.iter().enumerate() {
                    let col_ref = &self.columns[si];
                    for r in 0..base_rows {
                        let s = col_ref.get_str(r);
                        if eliminate_missing && s.trim().is_empty() {
                            continue;
                        }
                        shared_map_vec.push(r as u32);
                        label_codes.push(li as i32);
                        data_strs.push(s);
                    }
                }
            }
            let mut dc = build_categorical_column(final_data_name, data_strs);
            dc.modeling_type = Some(ModelingType::Nominal);
            (
                Column {
                    name: final_label_name,
                    data: ColumnData::Categorical {
                        dict: Arc::new(label_dict),
                        codes: Arc::new(label_codes),
                    },
                    row_map: None,
                    modeling_type: Some(ModelingType::Nominal),
                },
                dc,
            )
        };

        let out_rows = shared_map_vec.len();
        let shared_map = Arc::new(shared_map_vec);
        let mut kept_out = Vec::with_capacity(kept_indices.len());
        for ki in kept_indices {
            let src = &self.columns[ki];
            let composed_map = match &src.row_map {
                None => Arc::clone(&shared_map),
                Some(prev) => Arc::new(shared_map.iter().map(|&idx| prev[idx as usize]).collect()),
            };
            kept_out.push(Column {
                name: src.name.clone(),
                data: src.data.clone(),
                row_map: Some(composed_map),
                modeling_type: src.modeling_type,
            });
        }

        let mut out_cols = Vec::with_capacity(kept_out.len() + 2);
        if move_cols.trim().eq_ignore_ascii_case("first") {
            out_cols.push(label_col_obj);
            out_cols.push(data_col_obj);
            out_cols.extend(kept_out);
        } else {
            out_cols.extend(kept_out);
            out_cols.push(label_col_obj);
            out_cols.push(data_col_obj);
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
            parent_id: None,
            root_id: self.root_id,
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
            parent_id: None,
            root_id: self.root_id,
            specs: self.specs.clone(),
            row_state: out_state,
        };
        Ok((table, report))
    }

    pub fn update_row_state(
        &mut self,
        action: &str,
        indices: &[usize],
    ) -> (usize, usize, usize, usize) {
        match action {
            "select" | "select_replace" => {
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
            "deselect" => {
                if indices.is_empty() {
                    for st in &mut self.row_state {
                        *st &= !ROW_SELECTED;
                    }
                } else {
                    for &i in indices {
                        if i < self.row_count {
                            self.row_state[i] &= !ROW_SELECTED;
                        }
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
            "unexclude_selected" => {
                for st in &mut self.row_state {
                    if *st & ROW_SELECTED != 0 {
                        *st &= !ROW_EXCLUDED;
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
            "unhide_selected" => {
                for st in &mut self.row_state {
                    if *st & ROW_SELECTED != 0 {
                        *st &= !ROW_HIDDEN;
                    }
                }
            }
            "label_selected" => {
                for st in &mut self.row_state {
                    if *st & ROW_SELECTED != 0 {
                        *st |= ROW_LABELED;
                    }
                }
            }
            "unlabel_selected" => {
                for st in &mut self.row_state {
                    if *st & ROW_SELECTED != 0 {
                        *st &= !ROW_LABELED;
                    }
                }
            }
            "reset_all" | "clear_states" => {
                self.row_state.fill(0);
            }
            _ => {}
        }
        self.row_state_counts()
    }

    /// Compute JMP Tabulate pivot across all 22 supported statistics with Freq/Weight,
    /// Page, nested multi-level column/row headers, All totals, and AND/OR filters.
    pub fn tabulate(&self, req: &TabulateRequest) -> Result<TabulateResult, String> {
        let mask = self.filter_mask_combined(&req.filters, false, &req.filter_combinator);
        let base_idx: Vec<usize> = mask
            .into_iter()
            .enumerate()
            .filter_map(|(r, ok)| if ok { Some(r) } else { None })
            .collect();

        let page_col = req
            .page_col
            .as_deref()
            .filter(|s| !s.is_empty())
            .and_then(|n| self.col(n));
        let (page_values, active_page, active_idx) = if let Some(pc) = page_col {
            let mut pset: HashSet<String> = HashSet::new();
            for &r in &base_idx {
                let s = pc.get_str(r);
                pset.insert(if s.is_empty() {
                    "(Missing)".to_string()
                } else {
                    s
                });
            }
            let mut pvals: Vec<String> = pset.into_iter().collect();
            pvals.sort();
            pvals.truncate(200);
            let chosen = req
                .page_value
                .as_deref()
                .filter(|pv| pvals.iter().any(|x| x == *pv))
                .map(str::to_string)
                .or_else(|| pvals.first().cloned());
            let filtered = match chosen.as_deref() {
                Some(pv) => base_idx
                    .into_iter()
                    .filter(|&r| {
                        let s = pc.get_str(r);
                        let key = if s.is_empty() { "(Missing)" } else { s.as_str() };
                        key == pv
                    })
                    .collect(),
                None => base_idx,
            };
            (pvals, chosen, filtered)
        } else {
            (Vec::new(), None, base_idx)
        };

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
        let freq_or_weight = req
            .freq_col
            .as_deref()
            .filter(|n| !n.is_empty())
            .or_else(|| req.weight_col.as_deref().filter(|n| !n.is_empty()))
            .and_then(|n| self.col(n));

        let get_parts = |cols: &[&Column], row: usize| -> Vec<String> {
            if cols.is_empty() {
                return vec!["All".to_string()];
            }
            cols.iter()
                .map(|c| {
                    let s = c.get_str(row);
                    if s.is_empty() {
                        "(Missing)".to_string()
                    } else {
                        s
                    }
                })
                .collect()
        };

        let mut row_keys_set: IndexMap<Vec<String>, ()> = IndexMap::new();
        let mut col_keys_set: IndexMap<Vec<String>, ()> = IndexMap::new();
        let mut cells: HashMap<(Vec<String>, Vec<String>), Vec<usize>> = HashMap::new();
        let mut row_buckets: HashMap<Vec<String>, Vec<usize>> = HashMap::new();
        let mut col_buckets: HashMap<Vec<String>, Vec<usize>> = HashMap::new();
        let mut row_totals: HashMap<Vec<String>, f64> = HashMap::new();
        let mut col_totals: HashMap<Vec<String>, f64> = HashMap::new();
        let mut grand_w_total = 0.0f64;

        for &r in &active_idx {
            let rk = get_parts(&row_cols, r);
            let ck = get_parts(&col_cols, r);
            let w = match freq_or_weight {
                Some(wc) => {
                    let wv = wc.get_f64(r);
                    if wv.is_finite() && wv > 0.0 { wv } else { 0.0 }
                }
                None => 1.0,
            };
            row_keys_set.insert(rk.clone(), ());
            col_keys_set.insert(ck.clone(), ());
            cells.entry((rk.clone(), ck.clone())).or_default().push(r);
            row_buckets.entry(rk.clone()).or_default().push(r);
            col_buckets.entry(ck.clone()).or_default().push(r);
            *row_totals.entry(rk).or_insert(0.0) += w;
            *col_totals.entry(ck).or_insert(0.0) += w;
            grand_w_total += w;
        }

        let mut row_keys: Vec<Vec<String>> = row_keys_set.into_keys().collect();
        row_keys.sort();
        let mut col_keys: Vec<Vec<String>> = col_keys_set.into_keys().collect();
        col_keys.sort();

        if row_keys.is_empty() {
            row_keys.push(vec!["All".to_string(); row_cols.len().max(1)]);
        }
        if col_keys.is_empty() {
            col_keys.push(vec!["All".to_string()]);
        }

        let row_header_cols = row_cols.len().max(1);
        let all_row_marker = vec!["All".to_string()];
        let all_col_marker = vec!["All".to_string()];
        let has_col_all = req.include_col_all && !col_cols.is_empty();
        let has_row_all = req.include_row_all && !row_cols.is_empty();

        let display_col_keys: Vec<(Vec<String>, bool)> = {
            let mut v: Vec<(Vec<String>, bool)> = col_keys.iter().map(|k| (k.clone(), false)).collect();
            if has_col_all {
                v.push((all_col_marker.clone(), true));
            }
            v
        };

        let analysis_list: Vec<Option<&Column>> = if analysis_cols.is_empty() {
            vec![None]
        } else {
            analysis_cols.iter().copied().map(Some).collect()
        };

        let mut headers = Vec::new();
        if row_cols.is_empty() {
            headers.push("Group".to_string());
        } else {
            for rc in &row_cols {
                headers.push(rc.name.clone());
            }
        }
        for (ck, is_all_c) in &display_col_keys {
            let ck_label = ck.join(" / ");
            for acol in &analysis_list {
                for st in &stats {
                    let mut parts = Vec::new();
                    if !col_cols.is_empty() || *is_all_c {
                        parts.push(ck_label.as_str());
                    }
                    if let Some(ac) = acol {
                        parts.push(ac.name.as_str());
                    }
                    parts.push(st.as_str());
                    headers.push(parts.join(" · "));
                }
            }
        }

        // Build nested multi-row JMP column headers
        let has_col_tier = !col_cols.is_empty();
        let has_analysis_tier = !analysis_cols.is_empty();
        let n_hdr_rows = 1 + usize::from(has_col_tier) + usize::from(has_analysis_tier);
        let mut col_header_rows: Vec<Vec<HeaderCell>> = Vec::with_capacity(n_hdr_rows);
        let per_col_span = analysis_list.len() * stats.len();

        let row_leading_cells: Vec<HeaderCell> = if row_cols.is_empty() {
            vec![HeaderCell {
                label: "Group".to_string(),
                colspan: 1,
                rowspan: n_hdr_rows,
            }]
        } else {
            row_cols
                .iter()
                .map(|c| HeaderCell {
                    label: c.name.clone(),
                    colspan: 1,
                    rowspan: n_hdr_rows,
                })
                .collect()
        };

        if has_col_tier {
            let mut tier0 = row_leading_cells.clone();
            for (ck, _) in &display_col_keys {
                tier0.push(HeaderCell {
                    label: ck.join(" / "),
                    colspan: per_col_span,
                    rowspan: 1,
                });
            }
            col_header_rows.push(tier0);
        }
        if has_analysis_tier {
            let mut tier_a = if !has_col_tier {
                row_leading_cells.clone()
            } else {
                Vec::new()
            };
            for _ in &display_col_keys {
                for ac in analysis_list.iter().flatten() {
                    tier_a.push(HeaderCell {
                        label: ac.name.clone(),
                        colspan: stats.len(),
                        rowspan: 1,
                    });
                }
            }
            col_header_rows.push(tier_a);
        }
        let mut tier_s = if !has_col_tier && !has_analysis_tier {
            row_leading_cells
        } else {
            Vec::new()
        };
        for _ in &display_col_keys {
            for _ in &analysis_list {
                for st in &stats {
                    tier_s.push(HeaderCell {
                        label: st.clone(),
                        colspan: 1,
                        rowspan: 1,
                    });
                }
            }
        }
        col_header_rows.push(tier_s);

        let qp = req.quantile_p.clamp(0.0, 1.0);
        let dec = req.format_decimals.map(|d| d.min(10));
        let mut display_row_keys: Vec<(Vec<String>, bool)> =
            row_keys.into_iter().map(|k| (k, false)).collect();
        if has_row_all {
            display_row_keys.push((all_row_marker, true));
        }

        let mut out_rows = Vec::with_capacity(display_row_keys.len());
        let mut is_all_row = Vec::with_capacity(display_row_keys.len());
        for (rk, is_all_r) in &display_row_keys {
            is_all_row.push(*is_all_r);
            let mut row_out = Vec::with_capacity(headers.len());
            if *is_all_r {
                row_out.push("All".to_string());
                for _ in 1..row_header_cols {
                    row_out.push(String::new());
                }
            } else {
                for p in rk {
                    row_out.push(p.clone());
                }
                while row_out.len() < row_header_cols {
                    row_out.push(String::new());
                }
            }
            let r_tot = if *is_all_r {
                grand_w_total
            } else {
                row_totals.get(rk).copied().unwrap_or(0.0)
            };
            for (ck, is_all_c) in &display_col_keys {
                let c_tot = if *is_all_c {
                    grand_w_total
                } else {
                    col_totals.get(ck).copied().unwrap_or(0.0)
                };
                let idxs: &[usize] = match (*is_all_r, *is_all_c) {
                    (true, true) => &active_idx,
                    (true, false) => col_buckets.get(ck).map(Vec::as_slice).unwrap_or(&[]),
                    (false, true) => row_buckets.get(rk).map(Vec::as_slice).unwrap_or(&[]),
                    (false, false) => cells
                        .get(&(rk.clone(), ck.clone()))
                        .map(Vec::as_slice)
                        .unwrap_or(&[]),
                };
                for acol in &analysis_list {
                    let cell_res = compute_tabulate_cell(
                        idxs,
                        *acol,
                        freq_or_weight,
                        grand_w_total,
                        r_tot,
                        c_tot,
                        qp,
                    );
                    for st in &stats {
                        row_out.push(cell_res.format_stat(st, dec));
                    }
                }
            }
            out_rows.push(row_out);
        }

        Ok(TabulateResult {
            headers,
            rows: out_rows,
            total_rows: active_idx.len(),
            col_header_rows,
            row_header_cols,
            is_all_row,
            page_values,
            active_page,
        })
    }

    pub fn query_chart(&self, req: &ChartRequest) -> Result<(ChartMeta, Vec<u8>), String> {
        let mask = self.filter_mask_combined(&req.filters, false, &req.filter_combinator);
        let base_rows: Vec<usize> = mask
            .into_iter()
            .enumerate()
            .filter_map(|(r, ok)| if ok { Some(r) } else { None })
            .collect();

        let page_col = req
            .zones
            .page
            .as_deref()
            .filter(|s| !s.is_empty())
            .and_then(|n| self.col(n));
        let (page_values, active_page, active_rows) = if let Some(pc) = page_col {
            let pvals = unique_sorted_labels(pc, &base_rows, 200);
            let chosen = req
                .page_value
                .as_deref()
                .filter(|pv| pvals.iter().any(|x| x == *pv))
                .map(str::to_string)
                .or_else(|| pvals.first().cloned());
            let filtered = match chosen.as_deref() {
                Some(pv) => base_rows
                    .into_iter()
                    .filter(|&r| pc.get_str(r) == pv)
                    .collect(),
                None => base_rows,
            };
            (pvals, chosen, filtered)
        } else {
            (Vec::new(), None, base_rows)
        };

        let x_col = req.zones.x.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let y_col = req.zones.y.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let gx_col = req.zones.group_x.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let gy_col = req.zones.group_y.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let wrap_col = req.zones.wrap.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let ov_col = req.zones.overlay.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let color_col = req.zones.color.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let size_col = req.zones.size.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));
        let freq_col = req.zones.freq.as_deref().filter(|s| !s.is_empty()).and_then(|n| self.col(n));

        let x_is_cat = x_col.is_some_and(|c| !c.is_numeric());
        let y_is_cat = y_col.is_some_and(|c| !c.is_numeric());

        // Precompute size min/max across active rows for [0..1] normalization
        let size_range: Option<(f64, f64)> = size_col.and_then(|sc| {
            let mut mn = f64::INFINITY;
            let mut mx = f64::NEG_INFINITY;
            for &r in &active_rows {
                let v = sc.get_f64(r);
                if v.is_finite() {
                    mn = mn.min(v);
                    mx = mx.max(v);
                }
            }
            if mn.is_finite() && mx.is_finite() { Some((mn, mx)) } else { None }
        });

        let x_cats: Vec<String> = if x_is_cat {
            unique_sorted_labels(x_col.unwrap(), &active_rows, 500)
        } else {
            Vec::new()
        };
        let x_cat_map: HashMap<&str, usize> = x_cats
            .iter()
            .enumerate()
            .map(|(i, s)| (s.as_str(), i))
            .collect();

        let y_cats: Vec<String> = if y_is_cat {
            unique_sorted_labels(y_col.unwrap(), &active_rows, 200)
        } else {
            Vec::new()
        };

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

        struct PanelGridLayout {
            gx_labels: Vec<String>,
            gy_labels: Vec<String>,
            wrap_labels: Vec<String>,
            wrap_cols: usize,
            wrap_rows: usize,
            panel_rows: Vec<Vec<usize>>,
        }
        let use_wrap = wrap_col.is_some() && gx_col.is_none() && gy_col.is_none();
        let PanelGridLayout {
            gx_labels,
            gy_labels,
            wrap_labels,
            wrap_cols,
            wrap_rows,
            panel_rows,
        } = if use_wrap {
            let wc = wrap_col.unwrap();
            let wlabels = unique_sorted_labels(wc, &active_rows, 36);
            let k = wlabels.len().max(1);
            let ncols = (k as f64).sqrt().ceil() as usize;
            let nrows = k.div_ceil(ncols);
            let wmap: HashMap<&str, usize> = wlabels
                .iter()
                .enumerate()
                .map(|(i, s)| (s.as_str(), i))
                .collect();
            let mut prows = vec![Vec::new(); wlabels.len().max(1)];
            if wlabels.is_empty() {
                prows[0] = active_rows.clone();
            } else {
                for &r in &active_rows {
                    if let Some(&wi) = wmap.get(wc.get_str(r).as_str()) {
                        prows[wi].push(r);
                    }
                }
            }
            PanelGridLayout {
                gx_labels: vec![String::new()],
                gy_labels: vec![String::new()],
                wrap_labels: wlabels,
                wrap_cols: ncols,
                wrap_rows: nrows,
                panel_rows: prows,
            }
        } else {
            let gxl: Vec<String> = match gx_col {
                Some(c) => unique_sorted_labels(c, &active_rows, 24),
                None => vec![String::new()],
            };
            let gyl: Vec<String> = match gy_col {
                Some(c) => unique_sorted_labels(c, &active_rows, 16),
                None => vec![String::new()],
            };
            let gxm: HashMap<&str, usize> =
                gxl.iter().enumerate().map(|(i, s)| (s.as_str(), i)).collect();
            let gym: HashMap<&str, usize> =
                gyl.iter().enumerate().map(|(i, s)| (s.as_str(), i)).collect();
            let mut prows = vec![Vec::new(); gxl.len() * gyl.len()];
            for &r in &active_rows {
                let ci = match gx_col {
                    Some(c) => *gxm.get(c.get_str(r).as_str()).unwrap_or(&0),
                    None => 0,
                };
                let ri = match gy_col {
                    Some(c) => *gym.get(c.get_str(r).as_str()).unwrap_or(&0),
                    None => 0,
                };
                prows[ri * gxl.len() + ci].push(r);
            }
            PanelGridLayout {
                gx_labels: gxl,
                gy_labels: gyl,
                wrap_labels: Vec::new(),
                wrap_cols: 0,
                wrap_rows: 0,
                panel_rows: prows,
            }
        };

        let elem_flags = parse_chart_elements(&req.elements);
        let y_name = y_col.map(|c| c.name.as_str()).unwrap_or("");
        let base_spec = req
            .spec_override
            .clone()
            .or_else(|| self.specs.get(y_name).cloned())
            .or_else(|| self.specs.get(strip_display_prefix(y_name)).cloned());

        let lookup_cat_spec = |cat_name: &str| -> Option<&SpecLimit> {
            self.specs
                .get(cat_name)
                .or_else(|| self.specs.get(strip_display_prefix(cat_name)))
                .or(base_spec.as_ref())
        };

        // Unit column for Connect Through trajectories
        let unit_col_opt = req
            .line_options
            .unit_col
            .as_deref()
            .filter(|s| !s.is_empty())
            .and_then(|n| self.col(n))
            .or_else(|| {
                self.columns.iter().find(|c| {
                    let low = strip_display_prefix(&c.name).to_ascii_lowercase();
                    matches!(low.as_str(), "sn" | "serialnumber" | "serial number" | "unitid" | "unit_id")
                })
            });

        let mut all_x = Vec::<f32>::new();
        let mut all_y = Vec::<f32>::new();
        let mut all_r = Vec::<u32>::new();
        let mut all_flags = Vec::<u8>::new();
        let mut all_ov = Vec::<u8>::new();
        let mut all_size = Vec::<f32>::new();

        let mut global_xmin = f64::INFINITY;
        let mut global_xmax = f64::NEG_INFINITY;
        let mut global_ymin = f64::INFINITY;
        let mut global_ymax = f64::NEG_INFINITY;
        let n_panels = panel_rows.len().max(1);
        let per_panel_budget = (req.max_points.max(500)) / n_panels;

        let mut panels_out = Vec::with_capacity(n_panels);

        for (p_idx, rows) in panel_rows.iter().enumerate() {
            let (ri, ci, gx_lbl, gy_lbl, wrap_label) = if use_wrap {
                let r_i = p_idx / wrap_cols.max(1);
                let c_i = p_idx % wrap_cols.max(1);
                let wl = wrap_labels.get(p_idx).cloned();
                (r_i, c_i, String::new(), String::new(), wl)
            } else {
                let r_i = p_idx / gx_labels.len().max(1);
                let c_i = p_idx % gx_labels.len().max(1);
                (r_i, c_i, gx_labels[c_i].clone(), gy_labels[r_i].clone(), None)
            };

            let mut px = Vec::with_capacity(rows.len());
            let mut py = Vec::with_capacity(rows.len());
            let mut pr = Vec::with_capacity(rows.len());
            let mut pov = Vec::with_capacity(rows.len());
            let mut psel = Vec::with_capacity(rows.len());
            let mut poos = Vec::with_capacity(rows.len());
            let mut pwt = Vec::with_capacity(rows.len());
            let mut psz = Vec::with_capacity(rows.len());

            let mut oos_count = 0usize;
            for &r in rows {
                let yv = match y_col {
                    Some(yc) if !y_is_cat => yc.get_f64(r),
                    Some(_) => 0.0,
                    None => match x_col {
                        Some(xc) if !x_is_cat => xc.get_f64(r),
                        _ => 1.0,
                    },
                };
                let xv = match x_col {
                    Some(xc) if x_is_cat => match x_cat_map.get(xc.get_str(r).as_str()) {
                        Some(&cid) => cid as f64,
                        None => f64::NAN,
                    },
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
                    lookup_cat_spec(&x_cats[xv as usize])
                } else {
                    base_spec.as_ref()
                };
                let is_oos = cat_spec.is_some_and(|sp| sp.is_oos(yv));
                if is_oos {
                    oos_count += 1;
                }
                let w = match freq_col {
                    Some(fc) => {
                        let wv = fc.get_f64(r);
                        if wv.is_finite() && wv > 0.0 { wv } else { 0.0 }
                    }
                    None => 1.0,
                };
                let snorm = match (size_col, size_range) {
                    (Some(sc), Some((mn, mx))) => {
                        let sv = sc.get_f64(r);
                        if !sv.is_finite() || (mx - mn).abs() <= 1e-15 {
                            0.5
                        } else {
                            ((sv - mn) / (mx - mn)).clamp(0.0, 1.0)
                        }
                    }
                    _ => 0.5,
                };
                px.push(xv);
                py.push(yv);
                pr.push(r);
                pov.push(ov_i);
                psel.push(self.row_state[r] & ROW_SELECTED != 0);
                poos.push(is_oos);
                pwt.push(w);
                psz.push(snorm as f32);
                global_xmin = global_xmin.min(xv);
                global_xmax = global_xmax.max(xv);
                global_ymin = global_ymin.min(yv);
                global_ymax = global_ymax.max(yv);
            }

            // Stepped multi-spec lines (works on Label, Label 2, Label 3, ...) merged into contiguous runs
            let mut spec_lines = SpecLines {
                lsl: Vec::new(),
                nominal: Vec::new(),
                usl: Vec::new(),
            };
            if req.show_specs {
                if x_is_cat && !x_cats.is_empty() {
                    let mut raw_lsl = Vec::new();
                    let mut raw_nom = Vec::new();
                    let mut raw_usl = Vec::new();
                    for (cid, cname) in x_cats.iter().enumerate() {
                        if let Some(sp) = lookup_cat_spec(cname) {
                            if let Some(l) = sp.lsl.filter(|v| v.is_finite()) {
                                raw_lsl.push((cid, l));
                                global_ymin = global_ymin.min(l);
                                global_ymax = global_ymax.max(l);
                            }
                            if let Some(m) = sp.nominal.filter(|v| v.is_finite()) {
                                raw_nom.push((cid, m));
                                global_ymin = global_ymin.min(m);
                                global_ymax = global_ymax.max(m);
                            }
                            if let Some(u) = sp.usl.filter(|v| v.is_finite()) {
                                raw_usl.push((cid, u));
                                global_ymin = global_ymin.min(u);
                                global_ymax = global_ymax.max(u);
                            }
                        }
                    }
                    spec_lines.lsl = merge_contiguous_spec_segments(&raw_lsl);
                    spec_lines.nominal = merge_contiguous_spec_segments(&raw_nom);
                    spec_lines.usl = merge_contiguous_spec_segments(&raw_usl);
                } else if let Some(sp) = &base_spec {
                    let lx0 = if global_xmin.is_finite() { global_xmin } else { 0.0 };
                    let lx1 = if global_xmax.is_finite() { global_xmax } else { 1.0 };
                    if let Some(l) = sp.lsl.filter(|v| v.is_finite()) {
                        spec_lines.lsl.push(StepSegment { x0: lx0, x1: lx1, y: l });
                        global_ymin = global_ymin.min(l);
                        global_ymax = global_ymax.max(l);
                    }
                    if let Some(m) = sp.nominal.filter(|v| v.is_finite()) {
                        spec_lines.nominal.push(StepSegment { x0: lx0, x1: lx1, y: m });
                        global_ymin = global_ymin.min(m);
                        global_ymax = global_ymax.max(m);
                    }
                    if let Some(u) = sp.usl.filter(|v| v.is_finite()) {
                        spec_lines.usl.push(StepSegment { x0: lx0, x1: lx1, y: u });
                        global_ymin = global_ymin.min(u);
                        global_ymax = global_ymax.max(u);
                    }
                }
            }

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
            if elem_flags.points && !px.is_empty() {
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
                if size_col.is_some() {
                    all_size.reserve(pt_count);
                }
                for i64_idx in dec_idx {
                    let i = i64_idx as usize;
                    all_x.push(px[i] as f32);
                    all_y.push(py[i] as f32);
                    all_r.push(pr[i] as u32);
                    let mut fl = 0u8;
                    if poos[i] { fl |= 1; }
                    if psel[i] { fl |= 2; }
                    all_flags.push(fl);
                    all_ov.push(pov[i].min(255) as u8);
                    if size_col.is_some() {
                        all_size.push(psz[i]);
                    }
                }
            }

            // Box plots — CRITICAL JMP RULE: exclude groups with n < 3 unless ALL groups in panel have n < 3!
            let boxes = if elem_flags.box_plot && !py.is_empty() {
                compute_panel_boxes(
                    &px,
                    &py,
                    &pov,
                    x_is_cat,
                    &x_cats,
                    &ov_labels,
                    global_xmin,
                    global_xmax,
                    &req.box_options,
                )
            } else {
                Vec::new()
            };

            // Curves (Line mean/median, Smoother LOESS/Spline, OLS, KDE, Area, CDF)
            let want_connect = elem_flags.line && req.line_options.summary.eq_ignore_ascii_case("Connect");
            let mut curves = Vec::new();
            let mut trajectories = Vec::new();
            let mut ellipses = Vec::new();
            if want_connect && !px.is_empty() {
                trajectories = compute_trajectories(
                    unit_col_opt,
                    &pr,
                    &px,
                    &py,
                    &poos,
                    &psel,
                    req.line_options.connect_through,
                );
            }
            for (ov_i, ov_lbl) in ov_labels.iter().enumerate() {
                let ox: Vec<f64> = (0..px.len()).filter(|&i| pov[i] == ov_i).map(|i| px[i]).collect();
                let oy: Vec<f64> = (0..py.len()).filter(|&i| pov[i] == ov_i).map(|i| py[i]).collect();
                if ox.is_empty() {
                    continue;
                }
                if elem_flags.line && !want_connect {
                    let use_median = req.line_options.summary.eq_ignore_ascii_case("Median");
                    if let Some(curve) = compute_aggregated_curve("line", &ox, &oy, x_is_cat, x_cats.len(), ov_i, ov_lbl, use_median) {
                        curves.push(curve);
                    }
                }
                if elem_flags.area {
                    if let Some(curve) = compute_aggregated_curve("area", &ox, &oy, x_is_cat, x_cats.len(), ov_i, ov_lbl, false) {
                        curves.push(curve);
                    }
                }
                if elem_flags.smoother && ox.len() >= 3 {
                    let span = req.smoother_options.span.clamp(0.08, 0.95);
                    let is_spline = req.smoother_options.kind.eq_ignore_ascii_case("spline");
                    let (sx, sy, kind) = if is_spline {
                        let (a, b) = cubic_spline_smooth(&ox, &oy, 10, 120);
                        (a, b, "spline")
                    } else {
                        let (a, b) = loess_smooth(&ox, &oy, span, 120, 1);
                        (a, b, "loess")
                    };
                    if sx.len() >= 2 {
                        curves.push(CurveSeries {
                            kind: kind.into(),
                            overlay_idx: ov_i,
                            label: format!("{} ({ov_lbl})", if is_spline { "Spline" } else { "LOESS" }),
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
                if elem_flags.ols && ox.len() >= 2 {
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
                            r_squared: res.r_squared.is_finite().then_some(res.r_squared),
                            slope: res.slope.is_finite().then_some(res.slope),
                            intercept: res.intercept.is_finite().then_some(res.intercept),
                        });
                    }
                }
                if elem_flags.kde && oy.len() >= 2 {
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
                if elem_flags.cdf && !oy.is_empty() {
                    let (cx, cy) = empirical_cdf(&oy);
                    if !cx.is_empty() {
                        curves.push(CurveSeries {
                            kind: "cdf".into(),
                            overlay_idx: ov_i,
                            label: format!("CDF ({ov_lbl})"),
                            x: cx,
                            y: cy,
                            ci_low: Vec::new(),
                            ci_high: Vec::new(),
                            r_squared: None,
                            slope: None,
                            intercept: None,
                        });
                    }
                }
                if elem_flags.ellipse {
                    if let Some(el) = compute_confidence_ellipse(&ox, &oy, ov_i) {
                        ellipses.push(el);
                    }
                }
            }

            let contours = if elem_flags.contour && px.len() >= 4 {
                let (gx, gy, grid) = kde_2d(&px, &py, 28, None);
                let mx = grid.iter().copied().fold(0.0f64, f64::max);
                let levels = if mx > 0.0 {
                    vec![0.15 * mx, 0.30 * mx, 0.50 * mx, 0.70 * mx, 0.90 * mx]
                } else {
                    Vec::new()
                };
                Some(ContourData { nx: 28, ny: 28, x_edges: gx, y_edges: gy, grid, levels })
            } else {
                None
            };

            let bars = if elem_flags.bar && !py.is_empty() {
                compute_panel_bars(&px, &py, &pov, &pwt, x_is_cat, &x_cats, ov_labels.len())
            } else {
                Vec::new()
            };

            let mut histograms = Vec::new();
            if elem_flags.histogram && !py.is_empty() {
                let (counts, edges) = histogram_bins(&py, HistRule::Fd);
                histograms.push(HistData { overlay_idx: 0, edges, counts });
            }

            let heatmap = if elem_flags.heatmap && !rows.is_empty() {
                if x_is_cat && y_is_cat && !x_cats.is_empty() && !y_cats.is_empty() {
                    Some(compute_cat_heatmap(x_col.unwrap(), y_col.unwrap(), rows, &x_cats, &y_cats))
                } else if px.len() >= 2 {
                    let (grid, x_edges, y_edges) = spatial_bucket_2d(&px, &py, 48, 48, None, "count");
                    let max_val = grid.iter().copied().fold(0.0f64, f64::max);
                    Some(HeatmapData {
                        nx: 48, ny: 48, x_edges, y_edges, grid, max_val,
                        x_labels: Vec::new(), y_labels: Vec::new(),
                    })
                } else {
                    None
                }
            } else {
                None
            };

            let (pies, treemap) = if elem_flags.pie || elem_flags.treemap {
                let slices = compute_part_slices(x_col, ov_col, y_col, y_is_cat, rows, freq_col);
                (
                    if elem_flags.pie { slices.clone() } else { Vec::new() },
                    if elem_flags.treemap { slices } else { Vec::new() },
                )
            } else {
                (Vec::new(), Vec::new())
            };

            let mosaic = if elem_flags.mosaic {
                compute_mosaic(x_col, y_col, y_is_cat, ov_col, rows)
            } else {
                Vec::new()
            };

            let captions = if elem_flags.caption && !py.is_empty() {
                compute_captions(&px, &py, x_is_cat, &x_cats, sp_for_cpk, &req.caption_options.stat)
            } else {
                Vec::new()
            };

            let violins = if elem_flags.violin && !py.is_empty() {
                compute_violins(&px, &py, &pov, x_is_cat, &x_cats, ov_labels.len())
            } else {
                Vec::new()
            };

            let hexbins = if elem_flags.hexbin && px.len() >= 2 {
                let (hx, hy, hc) = hexbin_aggregate(&px, &py, 20);
                hx.into_iter()
                    .zip(hy)
                    .zip(hc)
                    .map(|((cx, cy), count)| HexCell { cx, cy, count })
                    .collect()
            } else {
                Vec::new()
            };

            let variability = if elem_flags.variability && !py.is_empty() {
                let mut h_owned: Vec<Vec<String>> = Vec::new();
                if let Some(c) = x_col {
                    h_owned.push(pr.iter().map(|&r| c.get_str(r)).collect());
                }
                if let Some(c) = ov_col {
                    h_owned.push(pr.iter().map(|&r| c.get_str(r)).collect());
                }
                if h_owned.is_empty() {
                    h_owned.push(vec!["All".to_string(); py.len()]);
                }
                let h_refs: Vec<Vec<&str>> = h_owned
                    .iter()
                    .map(|col_v| col_v.iter().map(String::as_str).collect())
                    .collect();
                let vr = variability_stats(&py, &h_refs);
                Some(VariabilityPayload {
                    cell_labels: vr.cell_labels,
                    means: vr.cell_means,
                    stds: vr.cell_stds,
                    counts: vr.cell_counts.into_iter().map(|c| c as usize).collect(),
                    grand_mean: vr.grand_mean,
                    pooled_std: vr.overall_std,
                })
            } else {
                None
            };

            let control_chart = if (elem_flags.xbar_r || elem_flags.imr) && !py.is_empty() {
                if elem_flags.imr {
                    let imr = imr_chart(&py);
                    let mut ooc = Vec::new();
                    for (i, &f) in imr.i_ooc.iter().enumerate() {
                        if f { ooc.push(i); }
                    }
                    let x_labels: Vec<String> = (1..=imr.individuals.len()).map(|i| i.to_string()).collect();
                    Some(ControlChartPayload {
                        kind: "imr".into(),
                        x_labels,
                        primary: imr.individuals,
                        secondary: imr.moving_ranges,
                        cl1: imr.i_cl,
                        ucl1: imr.i_ucl,
                        lcl1: imr.i_lcl,
                        cl2: imr.mr_cl,
                        ucl2: imr.mr_ucl,
                        lcl2: imr.mr_lcl,
                        ooc_indices: ooc,
                    })
                } else {
                    let xr = if let Some(xc) = x_col.filter(|_| x_is_cat) {
                        let sgs: Vec<String> = pr.iter().map(|&r| xc.get_str(r)).collect();
                        let sgr: Vec<&str> = sgs.iter().map(String::as_str).collect();
                        xbar_r_chart_grouped(&py, &sgr)
                    } else {
                        xbar_r_chart_fixed(&py, req.control_options.subgroup_size.max(2))
                    };
                    let mut ooc = Vec::new();
                    for (i, &f) in xr.xbar_ooc.iter().enumerate() {
                        if f { ooc.push(i); }
                    }
                    Some(ControlChartPayload {
                        kind: "xbar_r".into(),
                        x_labels: xr.subgroup_labels,
                        primary: xr.xbar,
                        secondary: xr.ranges,
                        cl1: xr.xbar_cl,
                        ucl1: xr.xbar_ucl,
                        lcl1: xr.xbar_lcl,
                        cl2: xr.r_cl,
                        ucl2: xr.r_ucl,
                        lcl2: xr.r_lcl,
                        ooc_indices: ooc,
                    })
                }
            } else {
                None
            };

            panels_out.push(ChartPanel {
                group_x_label: gx_lbl,
                group_y_label: gy_lbl,
                wrap_label,
                row_idx: ri,
                col_idx: ci,
                pt_offset,
                pt_count,
                total_raw_count: px.len(),
                boxes,
                curves,
                trajectories,
                bars,
                ellipses,
                contours,
                histograms,
                heatmap,
                pies,
                treemap,
                mosaic,
                captions,
                violins,
                hexbins,
                variability,
                control_chart,
                spec_lines,
                summary,
            });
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

        // Backfill continuous X spec lines to full [global_xmin, global_xmax]
        if !x_is_cat && req.show_specs {
            for p in &mut panels_out {
                for seg in p.spec_lines.lsl.iter_mut()
                    .chain(p.spec_lines.nominal.iter_mut())
                    .chain(p.spec_lines.usl.iter_mut())
                {
                    seg.x0 = global_xmin;
                    seg.x1 = global_xmax;
                }
            }
        }

        // Union auto-Y framing with ~13% padding
        if !global_ymin.is_finite() {
            global_ymin = 0.0;
            global_ymax = 1.0;
        } else if (global_ymax - global_ymin).abs() < 1e-12 {
            global_ymin -= 0.5;
            global_ymax += 0.5;
        } else {
            let pad = (global_ymax - global_ymin) * 0.13;
            global_ymin -= pad;
            global_ymax += pad;
        }

        // Pack binary buffers with 4-byte alignment (including optional aligned `size` f32 array)
        let total_pts = all_x.len();
        let x_bytes = total_pts * 4;
        let y_bytes = total_pts * 4;
        let r_bytes = total_pts * 4;
        let x_byte_offset = 0;
        let y_byte_offset = x_byte_offset + x_bytes;
        let row_byte_offset = y_byte_offset + y_bytes;
        let flags_byte_offset = row_byte_offset + r_bytes;
        let overlay_byte_offset = flags_byte_offset + total_pts;

        let mut bin = Vec::with_capacity(overlay_byte_offset + total_pts + 4 + all_size.len() * 4);
        for &v in &all_x { bin.extend_from_slice(&v.to_le_bytes()); }
        for &v in &all_y { bin.extend_from_slice(&v.to_le_bytes()); }
        for &v in &all_r { bin.extend_from_slice(&v.to_le_bytes()); }
        bin.extend_from_slice(&all_flags);
        bin.extend_from_slice(&all_ov);

        let size_byte_offset = if size_col.is_some() {
            while !bin.len().is_multiple_of(4) {
                bin.push(0);
            }
            let off = bin.len();
            for &v in &all_size {
                bin.extend_from_slice(&v.to_le_bytes());
            }
            Some(off)
        } else {
            None
        };

        let meta = ChartMeta {
            x_is_categorical: x_is_cat,
            y_is_categorical: y_is_cat,
            x_categories: x_cats,
            overlay_labels: ov_labels,
            color_labels,
            group_x_labels: gx_labels,
            group_y_labels: gy_labels,
            page_values,
            active_page,
            wrap_cols,
            wrap_rows,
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
            size_byte_offset,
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
        self.select_region_combined(mode, poly_xy, zones, filters, "AND", additive)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn select_region_combined(
        &mut self,
        mode: &str,
        poly_xy: &[(f64, f64)],
        zones: &ChartZones,
        filters: &[ColumnFilter],
        filter_combinator: &str,
        additive: bool,
    ) -> usize {
        let mask = self.filter_mask_combined(filters, false, filter_combinator);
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
            unique_sorted_labels(x_col.unwrap(), &active, 500)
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
        self.hit_test_combined(qx, qy, x_scale, y_scale, radius_px, zones, filters, "AND")
    }

    #[allow(clippy::too_many_arguments)]
    pub fn hit_test_combined(
        &self,
        qx: f64,
        qy: f64,
        x_scale: f64,
        y_scale: f64,
        radius_px: f64,
        zones: &ChartZones,
        filters: &[ColumnFilter],
        filter_combinator: &str,
    ) -> Option<HitInfo> {
        let mask = self.filter_mask_combined(filters, false, filter_combinator);
        let x_col = zones.x.as_deref().and_then(|n| self.col(n));
        let y_col = zones.y.as_deref().and_then(|n| self.col(n));
        let x_is_cat = x_col.is_some_and(|c| !c.is_numeric());

        let x_cats: Vec<String> = if x_is_cat {
            let active: Vec<usize> = mask
                .iter()
                .enumerate()
                .filter_map(|(r, &ok)| if ok { Some(r) } else { None })
                .collect();
            unique_sorted_labels(x_col.unwrap(), &active, 500)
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

struct ElementFlags {
    points: bool,
    line: bool,
    box_plot: bool,
    smoother: bool,
    ols: bool,
    kde: bool,
    histogram: bool,
    heatmap: bool,
    ellipse: bool,
    contour: bool,
    bar: bool,
    area: bool,
    pie: bool,
    treemap: bool,
    mosaic: bool,
    caption: bool,
    violin: bool,
    cdf: bool,
    hexbin: bool,
    variability: bool,
    xbar_r: bool,
    imr: bool,
}

fn parse_chart_elements(elements: &[String]) -> ElementFlags {
    let mut f = ElementFlags {
        points: elements.is_empty(),
        line: false,
        box_plot: false,
        smoother: false,
        ols: false,
        kde: false,
        histogram: false,
        heatmap: false,
        ellipse: false,
        contour: false,
        bar: false,
        area: false,
        pie: false,
        treemap: false,
        mosaic: false,
        caption: false,
        violin: false,
        cdf: false,
        hexbin: false,
        variability: false,
        xbar_r: false,
        imr: false,
    };
    for raw in elements {
        let low = raw.trim().to_ascii_lowercase();
        match low.as_str() {
            "points" | "point" => f.points = true,
            "line" | "multi-line" | "multiline" => f.line = true,
            "box plot" | "boxplot" | "box" => f.box_plot = true,
            "smoother" | "smoother (loess)" | "loess" | "spline" | "smoother (spline)" => f.smoother = true,
            "line of fit" | "line of fit (ols)" | "ols" => f.ols = true,
            "kde" | "density" => f.kde = true,
            "histogram" | "hist" => f.histogram = true,
            "heatmap" | "heat map" => f.heatmap = true,
            "ellipse" | "confidence ellipse" => f.ellipse = true,
            "contour" | "contours" => f.contour = true,
            "bar" | "bars" => f.bar = true,
            "area" => f.area = true,
            "pie" => f.pie = true,
            "treemap" | "tree map" => f.treemap = true,
            "mosaic" => f.mosaic = true,
            "caption box (per factor)" | "caption box" | "caption" => f.caption = true,
            "violin" => f.violin = true,
            "cdf" | "empirical cdf" => f.cdf = true,
            "hexbin" | "hex bin" => f.hexbin = true,
            "variability" | "variability chart" => f.variability = true,
            "control chart (xbar-r)" | "xbar-r" | "xbar_r" | "control chart" => f.xbar_r = true,
            "control chart (i-mr)" | "i-mr" | "imr" => f.imr = true,
            _ => {}
        }
    }
    f
}

fn merge_contiguous_spec_segments(pts: &[(usize, f64)]) -> Vec<StepSegment> {
    let mut out = Vec::new();
    for &(cid, y) in pts {
        if let Some(last) = out.last_mut() {
            let last_seg: &mut StepSegment = last;
            if ((cid as f64) - 0.45 - last_seg.x1).abs() < 1e-6 && (last_seg.y - y).abs() <= 1e-12 {
                last_seg.x1 = (cid as f64) + 0.45;
                continue;
            }
        }
        out.push(StepSegment {
            x0: (cid as f64) - 0.45,
            x1: (cid as f64) + 0.45,
            y,
        });
    }
    out
}

#[allow(clippy::too_many_arguments)]
fn compute_panel_boxes(
    px: &[f64],
    py: &[f64],
    pov: &[usize],
    x_is_cat: bool,
    x_cats: &[String],
    ov_labels: &[String],
    global_xmin: f64,
    global_xmax: f64,
    opts: &BoxOptions,
) -> Vec<BoxStat> {
    let mut groups: Vec<(f64, String, usize, Vec<f64>)> = Vec::new();
    if x_is_cat && !x_cats.is_empty() {
        let n_ov = ov_labels.len();
        let w_prop = opts.width_prop.clamp(0.15, 0.95);
        let width = if n_ov > 1 { (w_prop + 0.16).min(0.86) / (n_ov as f64) } else { w_prop };
        for (cid, cname) in x_cats.iter().enumerate() {
            for ov_i in 0..n_ov {
                let vals: Vec<f64> = (0..py.len())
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
                groups.push(((cid as f64) + off, cname.clone(), ov_i, vals));
            }
        }
    } else {
        let cx = if global_xmin.is_finite() && global_xmax.is_finite() {
            0.5 * (global_xmin + global_xmax)
        } else {
            0.0
        };
        for (ov_i, ov_lbl) in ov_labels.iter().enumerate() {
            let vals: Vec<f64> = (0..py.len())
                .filter(|&i| pov[i] == ov_i)
                .map(|i| py[i])
                .collect();
            if !vals.is_empty() {
                groups.push((cx, ov_lbl.clone(), ov_i, vals));
            }
        }
    }

    // JMP invariant: exclude groups with N < 3 unless ALL groups in panel have N < 3
    let any_ge3 = groups.iter().any(|(_, _, _, v)| v.len() >= 3);
    groups
        .into_iter()
        .filter(|(_, _, _, v)| !any_ge3 || v.len() >= 3)
        .map(|(x_pos, label, ov_i, mut vals)| {
            let mut b = make_box_stat(x_pos, label, ov_i, &mut vals);
            if !opts.show_outliers {
                b.outliers.clear();
            }
            b
        })
        .collect()
}

#[allow(clippy::too_many_arguments)]
fn compute_aggregated_curve(
    kind: &str,
    ox: &[f64],
    oy: &[f64],
    x_is_cat: bool,
    n_cats: usize,
    ov_i: usize,
    ov_lbl: &str,
    use_median: bool,
) -> Option<CurveSeries> {
    let agg_fn = |vals: &mut Vec<f64>| -> f64 {
        if use_median {
            vals.sort_by(cmp_f64_total);
            quantile_sorted_linear(vals, 0.5)
        } else {
            mean_f64(vals)
        }
    };
    let mut lx = Vec::new();
    let mut ly = Vec::new();
    if x_is_cat {
        for cid in 0..n_cats {
            let mut bucket: Vec<f64> = ox
                .iter()
                .zip(oy.iter())
                .filter(|(&xv, _)| (xv as usize) == cid)
                .map(|(_, &yv)| yv)
                .collect();
            if !bucket.is_empty() {
                lx.push(cid as f64);
                ly.push(agg_fn(&mut bucket));
            }
        }
    } else {
        let mut by_x: IndexMap<u64, (f64, Vec<f64>)> = IndexMap::new();
        for (&xv, &yv) in ox.iter().zip(oy.iter()) {
            by_x.entry(xv.to_bits()).or_insert_with(|| (xv, Vec::new())).1.push(yv);
        }
        if by_x.len() <= 250 {
            let mut entries: Vec<(f64, Vec<f64>)> = by_x.into_values().collect();
            entries.sort_by(|a, b| cmp_f64_total(&a.0, &b.0));
            for (xv, mut ys) in entries {
                lx.push(xv);
                ly.push(agg_fn(&mut ys));
            }
        } else {
            let xmin = ox.iter().copied().fold(f64::INFINITY, f64::min);
            let xmax = ox.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            let nbins = 40usize;
            let span = (xmax - xmin).max(1e-12);
            let mut buckets: Vec<Vec<f64>> = vec![Vec::new(); nbins];
            let mut xsum = vec![0.0f64; nbins];
            let mut xcnt = vec![0usize; nbins];
            for (&xv, &yv) in ox.iter().zip(oy.iter()) {
                let bi = (((xv - xmin) / span) * (nbins as f64)).floor().clamp(0.0, (nbins - 1) as f64) as usize;
                buckets[bi].push(yv);
                xsum[bi] += xv;
                xcnt[bi] += 1;
            }
            for bi in 0..nbins {
                if xcnt[bi] > 0 {
                    lx.push(xsum[bi] / (xcnt[bi] as f64));
                    ly.push(agg_fn(&mut buckets[bi]));
                }
            }
        }
    }
    if lx.is_empty() {
        return None;
    }
    Some(CurveSeries {
        kind: kind.into(),
        overlay_idx: ov_i,
        label: ov_lbl.to_string(),
        x: lx,
        y: ly,
        ci_low: Vec::new(),
        ci_high: Vec::new(),
        r_squared: None,
        slope: None,
        intercept: None,
    })
}

fn compute_trajectories(
    unit_col: Option<&Column>,
    pr: &[usize],
    px: &[f64],
    py: &[f64],
    poos: &[bool],
    psel: &[bool],
    connect_through: bool,
) -> Vec<TrajectoryLine> {
    struct TrajectoryAccum {
        pts: Vec<(f64, f64)>,
        is_fail: bool,
        is_selected: bool,
    }
    let mut grouped: IndexMap<String, TrajectoryAccum> = IndexMap::new();
    for i in 0..pr.len() {
        let uid = match unit_col {
            Some(c) => {
                let s = c.get_str(pr[i]);
                if s.is_empty() { format!("Row_{}", pr[i]) } else { s }
            }
            None => "All".to_string(),
        };
        let entry = grouped.entry(uid).or_insert_with(|| TrajectoryAccum {
            pts: Vec::new(),
            is_fail: false,
            is_selected: false,
        });
        if connect_through && (!px[i].is_finite() || !py[i].is_finite()) {
            continue;
        }
        entry.pts.push((px[i], py[i]));
        entry.is_fail |= poos[i];
        entry.is_selected |= psel[i];
    }

    // Prioritize selected and failing trajectories so capping never hides failures!
    let mut all: Vec<TrajectoryLine> = grouped
        .into_iter()
        .filter(|(_, acc)| acc.pts.len() >= 2)
        .map(|(unit_id, mut acc)| {
            acc.pts.sort_by(|a, b| cmp_f64_total(&a.0, &b.0));
            let x = acc.pts.iter().map(|p| p.0).collect();
            let y = acc.pts.iter().map(|p| p.1).collect();
            TrajectoryLine {
                unit_id,
                x,
                y,
                is_fail: acc.is_fail,
                is_selected: acc.is_selected,
            }
        })
        .collect();
    all.sort_by_key(|t| (!(t.is_selected || t.is_fail), !t.is_selected, !t.is_fail));
    all.truncate(600);
    all
}

fn compute_confidence_ellipse(ox: &[f64], oy: &[f64], ov_i: usize) -> Option<EllipseStat> {
    let n = ox.len().min(oy.len());
    if n < 3 {
        return None;
    }
    let mx = mean_f64(ox);
    let my = mean_f64(oy);
    let denom = (n - 1) as f64;
    let mut sxx = 0.0;
    let mut syy = 0.0;
    let mut sxy = 0.0;
    for i in 0..n {
        let dx = ox[i] - mx;
        let dy = oy[i] - my;
        sxx += dx * dx;
        syy += dy * dy;
        sxy += dx * dy;
    }
    sxx /= denom;
    syy /= denom;
    sxy /= denom;
    let trace = sxx + syy;
    let diff = sxx - syy;
    let disc = (diff * diff + 4.0 * sxy * sxy).sqrt();
    let lam1 = (0.5 * (trace + disc)).max(0.0);
    let lam2 = (0.5 * (trace - disc)).max(0.0);
    let chi2_95 = 5.991_464_547_107_979_f64;
    let rx = (chi2_95 * lam1).sqrt();
    let ry = (chi2_95 * lam2).sqrt();
    if !rx.is_finite() || !ry.is_finite() || (rx == 0.0 && ry == 0.0) {
        return None;
    }
    let angle_rad = if sxy.abs() > 1e-15 || diff.abs() > 1e-15 {
        0.5 * (2.0 * sxy).atan2(diff)
    } else {
        0.0
    };
    Some(EllipseStat { overlay_idx: ov_i, cx: mx, cy: my, rx, ry, angle_rad })
}

fn compute_panel_bars(
    px: &[f64],
    py: &[f64],
    pov: &[usize],
    pwt: &[f64],
    x_is_cat: bool,
    x_cats: &[String],
    n_ov: usize,
) -> Vec<BarStat> {
    let mut out = Vec::new();
    let n_ov = n_ov.max(1);
    let width = if n_ov > 1 { 0.72 / (n_ov as f64) } else { 0.62 };
    if x_is_cat && !x_cats.is_empty() {
        for (cid, cname) in x_cats.iter().enumerate() {
            for ov_i in 0..n_ov {
                let mut sum_w = 0.0;
                let mut sum_wv = 0.0;
                let mut vals = Vec::new();
                for i in 0..py.len() {
                    if (px[i] as usize) == cid && pov[i] == ov_i {
                        sum_w += pwt[i];
                        sum_wv += pwt[i] * py[i];
                        vals.push(py[i]);
                    }
                }
                if vals.is_empty() || sum_w <= 0.0 {
                    continue;
                }
                let mean = sum_wv / sum_w;
                let se = if vals.len() > 1 {
                    var_two_pass(&vals, mean_f64(&vals), 1).sqrt() / (vals.len() as f64).sqrt()
                } else {
                    0.0
                };
                let off = if n_ov > 1 { ((ov_i as f64) - 0.5 * ((n_ov - 1) as f64)) * width } else { 0.0 };
                out.push(BarStat {
                    x_pos: (cid as f64) + off,
                    label: cname.clone(),
                    overlay_idx: ov_i,
                    value: mean,
                    err_low: mean - se,
                    err_high: mean + se,
                    n: vals.len(),
                });
            }
        }
    } else {
        for ov_i in 0..n_ov {
            let mut sum_w = 0.0;
            let mut sum_wv = 0.0;
            let mut vals = Vec::new();
            for i in 0..py.len() {
                if pov[i] == ov_i {
                    sum_w += pwt[i];
                    sum_wv += pwt[i] * py[i];
                    vals.push(py[i]);
                }
            }
            if vals.is_empty() || sum_w <= 0.0 {
                continue;
            }
            let mean = sum_wv / sum_w;
            let se = if vals.len() > 1 {
                var_two_pass(&vals, mean_f64(&vals), 1).sqrt() / (vals.len() as f64).sqrt()
            } else {
                0.0
            };
            out.push(BarStat {
                x_pos: ov_i as f64,
                label: format!("Series {}", ov_i + 1),
                overlay_idx: ov_i,
                value: mean,
                err_low: mean - se,
                err_high: mean + se,
                n: vals.len(),
            });
        }
    }
    out
}

fn compute_cat_heatmap(
    x_col: &Column,
    y_col: &Column,
    rows: &[usize],
    x_cats: &[String],
    y_cats: &[String],
) -> HeatmapData {
    let nx = x_cats.len();
    let ny = y_cats.len();
    let xmap: HashMap<&str, usize> = x_cats.iter().enumerate().map(|(i, s)| (s.as_str(), i)).collect();
    let ymap: HashMap<&str, usize> = y_cats.iter().enumerate().map(|(i, s)| (s.as_str(), i)).collect();
    let mut grid = vec![0.0f64; nx * ny];
    let mut max_val = 0.0f64;
    for &r in rows {
        if let (Some(&xi), Some(&yi)) = (xmap.get(x_col.get_str(r).as_str()), ymap.get(y_col.get_str(r).as_str())) {
            let cell = &mut grid[yi * nx + xi];
            *cell += 1.0;
            max_val = max_val.max(*cell);
        }
    }
    let x_edges: Vec<f64> = (0..=nx).map(|i| (i as f64) - 0.5).collect();
    let y_edges: Vec<f64> = (0..=ny).map(|i| (i as f64) - 0.5).collect();
    HeatmapData {
        nx,
        ny,
        x_edges,
        y_edges,
        grid,
        max_val,
        x_labels: x_cats.to_vec(),
        y_labels: y_cats.to_vec(),
    }
}

fn compute_part_slices(
    x_col: Option<&Column>,
    ov_col: Option<&Column>,
    y_col: Option<&Column>,
    y_is_cat: bool,
    rows: &[usize],
    freq_col: Option<&Column>,
) -> Vec<PartSlice> {
    let key_col = x_col.or(ov_col).or(y_col);
    let Some(kc) = key_col else { return Vec::new() };
    let val_col = y_col.filter(|_| !y_is_cat).or(freq_col);
    let mut totals: IndexMap<String, f64> = IndexMap::new();
    for &r in rows {
        let lbl = {
            let s = kc.get_str(r);
            if s.is_empty() { "(Missing)".to_string() } else { s }
        };
        let v = match val_col {
            Some(vc) => {
                let fv = vc.get_f64(r);
                if fv.is_finite() && fv > 0.0 { fv } else { 0.0 }
            }
            None => 1.0,
        };
        *totals.entry(lbl).or_insert(0.0) += v;
    }
    let grand: f64 = totals.values().sum();
    let mut slices: Vec<PartSlice> = totals
        .into_iter()
        .map(|(label, value)| PartSlice {
            label,
            value,
            pct: if grand > 0.0 { value * 100.0 / grand } else { 0.0 },
        })
        .collect();
    slices.sort_by(|a, b| cmp_f64_total(&b.value, &a.value));
    slices.truncate(24);
    slices
}

fn compute_mosaic(
    x_col: Option<&Column>,
    y_col: Option<&Column>,
    y_is_cat: bool,
    ov_col: Option<&Column>,
    rows: &[usize],
) -> Vec<MosaicCol> {
    let Some(xc) = x_col else { return Vec::new() };
    let seg_col = if y_is_cat { y_col } else { ov_col.or(y_col) };
    let Some(yc) = seg_col else { return Vec::new() };
    let mut by_x: IndexMap<String, IndexMap<String, usize>> = IndexMap::new();
    let mut y_set: HashSet<String> = HashSet::new();
    let mut total_all = 0usize;
    for &r in rows {
        let xv = { let s = xc.get_str(r); if s.is_empty() { "(Missing)".into() } else { s } };
        let yv = { let s = yc.get_str(r); if s.is_empty() { "(Missing)".into() } else { s } };
        y_set.insert(yv.clone());
        *by_x.entry(xv).or_default().entry(yv).or_insert(0) += 1;
        total_all += 1;
    }
    if total_all == 0 {
        return Vec::new();
    }
    let mut x_keys: Vec<String> = by_x.keys().cloned().collect();
    x_keys.sort();
    x_keys.truncate(30);
    let mut y_keys: Vec<String> = y_set.into_iter().collect();
    y_keys.sort();
    y_keys.truncate(20);

    let mut out = Vec::with_capacity(x_keys.len());
    for xk in x_keys {
        if let Some(m) = by_x.get(&xk) {
            let col_tot: usize = m.values().sum();
            let segments: Vec<MosaicSeg> = y_keys
                .iter()
                .filter_map(|yk| {
                    let cnt = m.get(yk).copied().unwrap_or(0);
                    if cnt == 0 {
                        None
                    } else {
                        Some(MosaicSeg {
                            y_label: yk.clone(),
                            frac: (cnt as f64) / (col_tot as f64),
                            count: cnt,
                        })
                    }
                })
                .collect();
            out.push(MosaicCol {
                x_label: xk,
                width_frac: (col_tot as f64) / (total_all as f64),
                total: col_tot,
                segments,
            });
        }
    }
    out
}

fn compute_captions(
    px: &[f64],
    py: &[f64],
    x_is_cat: bool,
    x_cats: &[String],
    spec: Option<&SpecLimit>,
    stat_name: &str,
) -> Vec<CaptionStat> {
    let eval_stat = |vals: &mut Vec<f64>| -> f64 {
        let low = stat_name.trim().to_ascii_lowercase();
        match low.as_str() {
            "median" => { vals.sort_by(cmp_f64_total); quantile_sorted_linear(vals, 0.5) }
            "std dev" | "std" | "sd" => {
                if vals.len() > 1 { var_two_pass(vals, mean_f64(vals), 1).sqrt() } else { f64::NAN }
            }
            "n" | "count" => vals.len() as f64,
            "min" => vals.iter().copied().fold(f64::INFINITY, f64::min),
            "max" => vals.iter().copied().fold(f64::NEG_INFINITY, f64::max),
            "cpk" => cpk_stats(vals, spec.and_then(|s| s.lsl), spec.and_then(|s| s.usl)).cpk,
            _ => mean_f64(vals),
        }
    };
    let mut out = Vec::new();
    if x_is_cat && !x_cats.is_empty() {
        for (cid, cname) in x_cats.iter().enumerate() {
            let mut vals: Vec<f64> = (0..py.len()).filter(|&i| (px[i] as usize) == cid).map(|i| py[i]).collect();
            if vals.is_empty() { continue; }
            let n = vals.len();
            let v = eval_stat(&mut vals);
            if v.is_finite() {
                out.push(CaptionStat { x_pos: cid as f64, label: cname.clone(), value: v, n, stat_name: stat_name.to_string() });
            }
        }
    } else {
        let mut vals = py.to_vec();
        let n = vals.len();
        let cx = mean_f64(px);
        let v = eval_stat(&mut vals);
        if v.is_finite() && cx.is_finite() {
            out.push(CaptionStat { x_pos: cx, label: "All".into(), value: v, n, stat_name: stat_name.to_string() });
        }
    }
    out
}

fn compute_violins(
    px: &[f64],
    py: &[f64],
    pov: &[usize],
    x_is_cat: bool,
    x_cats: &[String],
    n_ov: usize,
) -> Vec<ViolinStat> {
    let mut out = Vec::new();
    let n_ov = n_ov.max(1);
    let width = if n_ov > 1 { 0.72 / (n_ov as f64) } else { 0.62 };
    let build_one = |x_pos: f64, ov_i: usize, mut vals: Vec<f64>| -> Option<ViolinStat> {
        if vals.len() < 2 {
            return None;
        }
        vals.sort_by(cmp_f64_total);
        let q1 = quantile_sorted_linear(&vals, 0.25);
        let median = quantile_sorted_linear(&vals, 0.5);
        let q3 = quantile_sorted_linear(&vals, 0.75);
        let (y_grid, density) = kde_1d(&vals, 40, None, "silverman");
        if y_grid.is_empty() {
            return None;
        }
        Some(ViolinStat { x_pos, overlay_idx: ov_i, y_grid, density, median, q1, q3 })
    };
    if x_is_cat && !x_cats.is_empty() {
        for cid in 0..x_cats.len() {
            for ov_i in 0..n_ov {
                let vals: Vec<f64> = (0..py.len())
                    .filter(|&i| (px[i] as usize) == cid && pov[i] == ov_i)
                    .map(|i| py[i])
                    .collect();
                let off = if n_ov > 1 { ((ov_i as f64) - 0.5 * ((n_ov - 1) as f64)) * width } else { 0.0 };
                if let Some(v) = build_one((cid as f64) + off, ov_i, vals) {
                    out.push(v);
                }
            }
        }
    } else {
        for ov_i in 0..n_ov {
            let vals: Vec<f64> = (0..py.len()).filter(|&i| pov[i] == ov_i).map(|i| py[i]).collect();
            if let Some(v) = build_one(ov_i as f64, ov_i, vals) {
                out.push(v);
            }
        }
    }
    out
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
    all_n: f64,
    n_valid: f64,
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
    fn fmt_num(v: f64, decimals: Option<usize>) -> String {
        if !v.is_finite() {
            return String::new();
        }
        if let Some(d) = decimals {
            format!("{v:.d$}")
        } else {
            format_compact_f64(v)
        }
    }

    fn fmt_count(v: f64) -> String {
        if !v.is_finite() {
            return String::new();
        }
        if (v - v.round()).abs() < 1e-9 && v.abs() < 1e15 {
            format!("{:.0}", v.round())
        } else {
            format_compact_f64(v)
        }
    }

    fn format_stat(&self, name: &str, decimals: Option<usize>) -> String {
        match name {
            "N" => Self::fmt_count(self.n_valid),
            "All" => Self::fmt_count(self.all_n),
            "N Missing" => self.n_miss.to_string(),
            "N Categories" => self.n_cats.to_string(),
            "Sum" => Self::fmt_num(self.sum, decimals),
            "Sum Wgt" => Self::fmt_num(self.sum_wgt, decimals),
            "Mean" => Self::fmt_num(self.mean, decimals),
            "Variance" => Self::fmt_num(self.var, decimals),
            "Std Dev" => Self::fmt_num(self.std, decimals),
            "Std Err" => Self::fmt_num(self.se, decimals),
            "CV" => Self::fmt_num(self.cv, decimals),
            "Min" => Self::fmt_num(self.min, decimals),
            "Max" => Self::fmt_num(self.max, decimals),
            "Range" => Self::fmt_num(self.range, decimals),
            "Median" => Self::fmt_num(self.median, decimals),
            "Median Absolute Deviation" => Self::fmt_num(self.mad, decimals),
            "Geometric Mean" => Self::fmt_num(self.geo_mean, decimals),
            "Interquartile Range" => Self::fmt_num(self.iqr, decimals),
            "Quantiles" => Self::fmt_num(self.quant, decimals),
            "% of Total" => format!("{:.*}%", decimals.unwrap_or(2), self.pct_total),
            "Column %" => format!("{:.*}%", decimals.unwrap_or(2), self.col_pct),
            "Row %" => format!("{:.*}%", decimals.unwrap_or(2), self.row_pct),
            _ => String::new(),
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
    let raw_n = idxs.len();
    let mut cell_w = 0.0f64;
    let mut weights = Vec::with_capacity(raw_n);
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
    let all_n = if wcol.is_some() { cell_w } else { raw_n as f64 };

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
        let mut n_valid_w = 0.0f64;
        for (&r, &w) in idxs.iter().zip(weights.iter()) {
            let s = ac.get_str(r);
            if s.is_empty() {
                n_miss += 1;
            } else {
                n_valid_w += w;
                cats.insert(s);
            }
        }
        return TabCell {
            all_n,
            n_valid: n_valid_w,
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

    let mut vals = Vec::with_capacity(raw_n);
    let mut vw = Vec::with_capacity(raw_n);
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
            n_valid: 0.0,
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

    let eff_n = if wcol.is_some() { sum_w } else { n_valid as f64 };
    let mean = if sum_w > 0.0 { sum_wv / sum_w } else { f64::NAN };
    let var = if wcol.is_none() {
        var_two_pass(&vals, mean, 1)
    } else if sum_w > 1.0 && n_valid > 1 {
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
        n_valid: eff_n,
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

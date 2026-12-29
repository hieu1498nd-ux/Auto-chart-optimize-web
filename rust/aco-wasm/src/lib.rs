//! Zero-dependency C-ABI WASM bridge for the single-file offline HTML Web Edition.
//! Frame format returned by `aco_exec`: `[meta_len: u32 LE][meta_json: utf8][raw_bin_bytes]`.

use std::cell::RefCell;
use std::collections::HashMap;
use std::slice;

use aco_core::bm::{inspect_bm_bytes, parse_bm_bytes};
use aco_core::cpk_fa::{
    build_cpk_comparison, export_cpk_comparison, load_cpk_vendor, CpkLoadSummary, CpkVendorMap,
    FaWorkspace,
};
use aco_core::flatness::{load_flatness, FlatnessDataset};
use aco_core::geometry::{lttb_downsample, oos_envelope_decimate};
use aco_core::io::{
    export_csv_bytes, export_pptx_bytes, export_xlsx_bytes, generate_demo_table, list_excel_sheets,
    parse_delimited_bytes_opts, parse_excel_bytes_opts, preview_excel_rows, PptxSlide,
};
use aco_core::mapping::{
    auto_map_units, detect_best_mapping_key, detect_config_column, detect_key_column,
    detect_vendor_columns, map_build_matrix,
};
use aco_core::ops::{
    add_formula_column, concat_tables, convert_column_type, join_tables, make_binning_column,
    select_where, sort_table, split_table, standardize_column, subset_table, summary_table,
    transpose_table,
};
use aco_core::pptx_report::{
    build_report_slide_data, detect_report_metrics, export_summary_pptx, quick_graph_chart,
    quick_graph_summary, MetricTemplate, SummarySlideMeta,
};
use aco_core::spec_parser::parse_spec_table_text;
use aco_core::stats::{loess_smooth, variability_stats, xbar_r_chart_fixed};
use aco_core::table::{
    ChartRequest, ChartZones, ColumnFilter, DataTable, SpecLimit, StackKeepMode, TabulateRequest,
    TABULATE_STATISTICS,
};
use aco_core::topsub::{bridge_topsub_and_fatp, BridgedDataset};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Default)]
struct Workspace {
    next_id: u32,
    tables: HashMap<u32, DataTable>,
    cpk_vendors: CpkVendorMap,
    fa_runs: FaWorkspace,
    flatness_ds: Option<FlatnessDataset>,
    next_bridged_id: u32,
    bridged_store: HashMap<u32, BridgedDataset>,
}

impl Workspace {
    fn insert_root(&mut self, mut table: DataTable) -> u32 {
        self.next_id += 1;
        let id = self.next_id;
        table.parent_id = None;
        table.root_id = Some(id);
        self.tables.insert(id, table);
        id
    }

    fn insert_derived(&mut self, parent_id: u32, parent_root: Option<u32>, mut table: DataTable) -> u32 {
        self.next_id += 1;
        let id = self.next_id;
        table.parent_id = Some(parent_id);
        table.root_id = parent_root.or(Some(parent_id));
        self.tables.insert(id, table);
        id
    }
}

thread_local! {
    static WS: RefCell<Workspace> = RefCell::new(Workspace::default());
}

#[no_mangle]
pub extern "C" fn aco_alloc(len: usize) -> *mut u8 {
    let mut buf = Vec::<u8>::with_capacity(len.max(1));
    let ptr = buf.as_mut_ptr();
    std::mem::forget(buf);
    ptr
}

/// # Safety
/// `ptr` must have been returned by `aco_alloc(len)` or `aco_exec(...)` with exact matching `len`.
#[no_mangle]
pub unsafe extern "C" fn aco_dealloc(ptr: *mut u8, len: usize) {
    if !ptr.is_null() {
        let cap = len.max(1);
        // SAFETY: caller passes the exact pointer and allocated length returned by aco_alloc/pack_frame.
        unsafe {
            drop(Vec::from_raw_parts(ptr, 0, cap));
        }
    }
}

fn pack_frame(meta: &Value, bin: &[u8]) -> u64 {
    let json_bytes = serde_json::to_vec(meta).unwrap_or_else(|e| {
        format!(r#"{{"ok":false,"error":"serialize: {e}"}}"#).into_bytes()
    });
    let total = 4 + json_bytes.len() + bin.len();
    let mut frame = Vec::with_capacity(total);
    frame.extend_from_slice(&(json_bytes.len() as u32).to_le_bytes());
    frame.extend_from_slice(&json_bytes);
    frame.extend_from_slice(bin);
    let len = frame.len();
    let ptr = frame.as_mut_ptr();
    std::mem::forget(frame);
    ((ptr as u32 as u64) << 32) | (len as u32 as u64)
}

fn err_frame(msg: impl Into<String>) -> u64 {
    pack_frame(&json!({ "ok": false, "error": msg.into() }), &[])
}

#[derive(Deserialize)]
struct PptxSlideMeta {
    title: String,
    subtitle: String,
    png_offset: usize,
    png_len: usize,
}

fn parse_spec_updates(val: &Value) -> Result<Vec<(String, SpecLimit)>, String> {
    let mut out = Vec::new();
    match val {
        Value::Object(map) => {
            for (col, entry) in map {
                let lsl = entry.get("lsl").or_else(|| entry.get("LSL")).and_then(value_to_opt_f64);
                let nominal = entry
                    .get("nominal")
                    .or_else(|| entry.get("target"))
                    .or_else(|| entry.get("Target"))
                    .and_then(value_to_opt_f64);
                let usl = entry.get("usl").or_else(|| entry.get("USL")).and_then(value_to_opt_f64);
                out.push((col.clone(), SpecLimit { lsl, nominal, usl }));
            }
        }
        Value::Array(arr) => {
            for item in arr {
                let col = item
                    .get("col")
                    .or_else(|| item.get("column"))
                    .or_else(|| item.get("name"))
                    .and_then(Value::as_str)
                    .ok_or_else(|| "Each spec item requires 'col'.".to_string())?;
                let lsl = item.get("lsl").or_else(|| item.get("LSL")).and_then(value_to_opt_f64);
                let nominal = item
                    .get("nominal")
                    .or_else(|| item.get("target"))
                    .or_else(|| item.get("Target"))
                    .and_then(value_to_opt_f64);
                let usl = item.get("usl").or_else(|| item.get("USL")).and_then(value_to_opt_f64);
                out.push((col.to_string(), SpecLimit { lsl, nominal, usl }));
            }
        }
        _ => return Err("Expected 'specs' to be an object map or array.".to_string()),
    }
    Ok(out)
}

fn value_to_opt_f64(v: &Value) -> Option<f64> {
    match v {
        Value::Number(n) => n.as_f64().filter(|f| f.is_finite()),
        Value::String(s) => {
            let t = s.trim();
            if t.is_empty() {
                None
            } else {
                aco_core::spec_parser::evaluate_spec_formula(t)
            }
        }
        _ => None,
    }
}

fn get_str_vec(cmd: &Value, key: &str) -> Vec<String> {
    cmd.get(key)
        .cloned()
        .and_then(|v| serde_json::from_value(v).ok())
        .unwrap_or_default()
}

fn dispatch(cmd: &Value, bin: &[u8]) -> Result<(Value, Vec<u8>), String> {
    let op = cmd
        .get("op")
        .and_then(Value::as_str)
        .ok_or_else(|| "Missing 'op' field".to_string())?;

    match op {
        "ping" => Ok((json!({ "ok": true, "engine": "aco-wasm" }), Vec::new())),

        "list_sheets" => {
            let sheets = list_excel_sheets(bin)?;
            Ok((json!({ "ok": true, "sheets": sheets }), Vec::new()))
        }

        "preview_excel" => {
            let sheet = cmd.get("sheet").and_then(Value::as_str);
            let max_rows = cmd.get("max_rows").and_then(Value::as_u64).unwrap_or(50) as usize;
            let max_cols = cmd.get("max_cols").and_then(Value::as_u64).unwrap_or(30) as usize;
            let prev = preview_excel_rows(bin, sheet, max_rows, max_cols)?;
            Ok((
                json!({
                    "ok": true,
                    "sheet_name": prev.sheet_name,
                    "sheet_names": prev.sheet_names,
                    "rows": prev.rows,
                    "suggested_header_row": prev.suggested_header_row,
                    "detected_limits": prev.detected_limits,
                }),
                Vec::new(),
            ))
        }

        "load_excel" => {
            let sheet = cmd.get("sheet").and_then(Value::as_str);
            let name = cmd.get("name").and_then(Value::as_str).unwrap_or("Excel");
            let header_row = cmd
                .get("header_row")
                .and_then(Value::as_u64)
                .map(|v| v as usize);
            let auto_clean = cmd
                .get("auto_clean")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let extra_sentinels = cmd
                .get("extra_sentinels")
                .and_then(Value::as_str)
                .unwrap_or("");
            let (table, cleaned_count, detected_limits_count) =
                parse_excel_bytes_opts(bin, sheet, name, header_row, auto_clean, extra_sentinels)?;
            let id = WS.with(|ws| ws.borrow_mut().insert_root(table));
            let schema = WS.with(|ws| ws.borrow().tables.get(&id).unwrap().schema_summary());
            Ok((
                json!({
                    "ok": true,
                    "table_id": id,
                    "schema": schema,
                    "cleaned_count": cleaned_count,
                    "detected_limits_count": detected_limits_count
                }),
                Vec::new(),
            ))
        }

        "load_csv" => {
            let name = cmd.get("name").and_then(Value::as_str).unwrap_or("CSV");
            let delim = cmd
                .get("delimiter")
                .and_then(Value::as_str)
                .and_then(|s| s.bytes().next());
            let header_row = cmd
                .get("header_row")
                .and_then(Value::as_u64)
                .map(|v| v as usize);
            let auto_clean = cmd
                .get("auto_clean")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let extra_sentinels = cmd
                .get("extra_sentinels")
                .and_then(Value::as_str)
                .unwrap_or("");
            let (table, cleaned_count, detected_limits_count) =
                parse_delimited_bytes_opts(bin, delim, name, header_row, auto_clean, extra_sentinels)?;
            let id = WS.with(|ws| ws.borrow_mut().insert_root(table));
            let schema = WS.with(|ws| ws.borrow().tables.get(&id).unwrap().schema_summary());
            Ok((
                json!({
                    "ok": true,
                    "table_id": id,
                    "schema": schema,
                    "cleaned_count": cleaned_count,
                    "detected_limits_count": detected_limits_count
                }),
                Vec::new(),
            ))
        }

        "inspect_bm" => {
            let sheet = cmd.get("sheet").and_then(Value::as_str);
            let info = inspect_bm_bytes(bin, sheet)?;
            let mut val = serde_json::to_value(&info).map_err(|e| e.to_string())?;
            if let Value::Object(ref mut map) = val {
                map.insert("ok".into(), Value::Bool(true));
                map.insert("info".into(), serde_json::to_value(&info).unwrap_or(Value::Null));
            }
            Ok((val, Vec::new()))
        }

        "load_bm" => {
            let sheet = cmd.get("sheet").and_then(Value::as_str);
            let name = cmd.get("name").and_then(Value::as_str).unwrap_or("Build Matrix");
            let mode = cmd.get("mode").and_then(Value::as_str).unwrap_or("both");
            let (table, info) = parse_bm_bytes(bin, sheet, name, mode)?;
            let id = WS.with(|ws| ws.borrow_mut().insert_root(table));
            let schema = WS.with(|ws| ws.borrow().tables.get(&id).unwrap().schema_summary());
            Ok((
                json!({
                    "ok": true,
                    "table_id": id,
                    "schema": schema,
                    "info": info,
                    "summary": info.summary,
                    "config_count": info.config_count,
                    "component_count": info.component_count,
                }),
                Vec::new(),
            ))
        }

        "detect_keys" => {
            let unit_id = cmd
                .get("unit_table_id")
                .or_else(|| cmd.get("raw_table_id"))
                .or_else(|| cmd.get("table_id"))
                .and_then(Value::as_u64)
                .map(|v| v as u32);
            let map_id = cmd
                .get("mapping_table_id")
                .or_else(|| cmd.get("ml_table_id"))
                .and_then(Value::as_u64)
                .map(|v| v as u32);
            let bm_id = cmd.get("bm_table_id").and_then(Value::as_u64).map(|v| v as u32);
            let res = WS.with(|ws| {
                let b = ws.borrow();
                let ut = unit_id.and_then(|id| b.tables.get(&id));
                let mt = map_id.and_then(|id| b.tables.get(&id));
                let bt = bm_id.and_then(|id| b.tables.get(&id));
                let unit_key = ut.and_then(detect_key_column);
                let mapping_key = match (ut, mt) {
                    (Some(u), Some(m)) => detect_best_mapping_key(u, unit_key.as_deref(), m),
                    (_, Some(m)) => detect_key_column(m),
                    _ => None,
                };
                let config_col = ut.and_then(detect_config_column);
                let mapping_config_col = mt.and_then(detect_config_column);
                let bm_config_col = bt.and_then(detect_config_column);
                let vendor_cols = mt
                    .map(detect_vendor_columns)
                    .or_else(|| ut.map(detect_vendor_columns))
                    .unwrap_or_default();
                json!({
                    "ok": true,
                    "unit_key": unit_key,
                    "raw_key": unit_key,
                    "key_col": unit_key,
                    "mapping_key": mapping_key,
                    "ml_key": mapping_key,
                    "config_col": config_col,
                    "mapping_config_col": mapping_config_col,
                    "bm_config_col": bm_config_col,
                    "vendor_cols": vendor_cols,
                })
            });
            Ok((res, Vec::new()))
        }

        "auto_map" => {
            let unit_id = cmd
                .get("unit_table_id")
                .or_else(|| cmd.get("raw_table_id"))
                .or_else(|| cmd.get("table_id"))
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'unit_table_id' or 'table_id'".to_string())?;
            let map_id = cmd
                .get("mapping_table_id")
                .or_else(|| cmd.get("ml_table_id"))
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'mapping_table_id'".to_string())?;
            let unit_key = cmd
                .get("unit_key")
                .or_else(|| cmd.get("raw_key"))
                .and_then(Value::as_str);
            let mapping_key = cmd
                .get("mapping_key")
                .or_else(|| cmd.get("ml_key"))
                .and_then(Value::as_str);
            let mut append_cols_vec = get_str_vec(cmd, "append_columns");
            if append_cols_vec.is_empty() {
                append_cols_vec = get_str_vec(cmd, "selected_cols");
            }
            let vendor_only = cmd
                .get("vendor_only")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let fuzzy = cmd
                .get("fuzzy")
                .or_else(|| cmd.get("fuzzy_enabled"))
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let fuzzy_threshold = cmd
                .get("fuzzy_threshold")
                .and_then(Value::as_f64)
                .unwrap_or(90.0);
            let dedup_mode = cmd.get("dedup_mode").and_then(Value::as_str);
            let out_name = cmd.get("name").and_then(Value::as_str).unwrap_or("");

            let (mapped, report, root) = WS.with(|ws| {
                let b = ws.borrow();
                let ut = b
                    .tables
                    .get(&unit_id)
                    .ok_or_else(|| format!("Unknown unit table_id: {unit_id}"))?;
                let mt = b
                    .tables
                    .get(&map_id)
                    .ok_or_else(|| format!("Unknown mapping_table_id: {map_id}"))?;
                let eff_append = if !append_cols_vec.is_empty() {
                    Some(append_cols_vec.clone())
                } else if vendor_only {
                    let vc = detect_vendor_columns(mt);
                    if vc.is_empty() { None } else { Some(vc) }
                } else {
                    None
                };
                let (m, rep) = auto_map_units(
                    ut,
                    mt,
                    unit_key,
                    mapping_key,
                    eff_append.as_deref(),
                    fuzzy,
                    fuzzy_threshold,
                    dedup_mode,
                    out_name,
                )?;
                Ok::<_, String>((m, rep, ut.root_id))
            })?;
            let new_id = WS.with(|ws| ws.borrow_mut().insert_derived(unit_id, root, mapped));
            let schema = WS.with(|ws| ws.borrow().tables.get(&new_id).unwrap().schema_summary());
            Ok((
                json!({
                    "ok": true,
                    "table_id": new_id,
                    "schema": schema,
                    "report": report,
                    "matched_rows": report.matched_rows,
                    "matched_count": report.matched_rows,
                    "unmatched_rows": report.unmatched_rows,
                    "unmatched_count": report.unmatched_rows,
                    "exact_matches": report.exact_matches,
                    "exact_count": report.exact_matches,
                    "fuzzy_matches": report.fuzzy_matches,
                    "fuzzy_count": report.fuzzy_matches,
                    "match_rate_pct": report.match_rate_pct,
                    "mapped_columns": report.mapped_columns,
                    "added_cols": report.mapped_columns,
                }),
                Vec::new(),
            ))
        }

        "map_bm" => {
            let data_id = cmd
                .get("table_id")
                .or_else(|| cmd.get("unit_table_id"))
                .or_else(|| cmd.get("raw_table_id"))
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'table_id'".to_string())?;
            let bm_id = cmd
                .get("bm_table_id")
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'bm_table_id'".to_string())?;
            let data_cfg = cmd
                .get("data_config_col")
                .or_else(|| cmd.get("config_col"))
                .and_then(Value::as_str);
            let bm_cfg = cmd.get("bm_config_col").and_then(Value::as_str);
            let out_name = cmd.get("name").and_then(Value::as_str).unwrap_or("");

            let (mapped, report, root) = WS.with(|ws| {
                let b = ws.borrow();
                let dt = b
                    .tables
                    .get(&data_id)
                    .ok_or_else(|| format!("Unknown table_id: {data_id}"))?;
                let bt = b
                    .tables
                    .get(&bm_id)
                    .ok_or_else(|| format!("Unknown bm_table_id: {bm_id}"))?;
                let (m, rep) = map_build_matrix(dt, bt, data_cfg, bm_cfg, out_name)?;
                Ok::<_, String>((m, rep, dt.root_id))
            })?;
            let new_id = WS.with(|ws| ws.borrow_mut().insert_derived(data_id, root, mapped));
            let schema = WS.with(|ws| ws.borrow().tables.get(&new_id).unwrap().schema_summary());
            Ok((
                json!({
                    "ok": true,
                    "table_id": new_id,
                    "schema": schema,
                    "report": report,
                    "matched_rows": report.matched_rows,
                    "matched_count": report.matched_rows,
                    "unmatched_rows": report.unmatched_rows,
                    "unmatched_count": report.unmatched_rows,
                    "match_rate_pct": report.match_rate_pct,
                    "bm_columns": report.bm_columns,
                    "added_cols": report.bm_columns,
                }),
                Vec::new(),
            ))
        }

        "load_demo" => {
            let rows = cmd.get("rows").and_then(Value::as_u64).unwrap_or(50_000) as usize;
            let table = generate_demo_table(rows);
            let id = WS.with(|ws| ws.borrow_mut().insert_root(table));
            let schema = WS.with(|ws| ws.borrow().tables.get(&id).unwrap().schema_summary());
            Ok((json!({ "ok": true, "table_id": id, "schema": schema }), Vec::new()))
        }

        "get_schema" => {
            let id = get_table_id(cmd)?;
            let schema = WS.with(|ws| {
                let b = ws.borrow();
                b.tables
                    .get(&id)
                    .map(DataTable::schema_summary)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))
            })?;
            Ok((json!({ "ok": true, "schema": schema }), Vec::new()))
        }

        "get_rows" => {
            let id = get_table_id(cmd)?;
            let start = cmd.get("start").and_then(Value::as_u64).unwrap_or(0) as usize;
            let count = cmd.get("count").and_then(Value::as_u64).unwrap_or(60) as usize;
            let filters: Vec<ColumnFilter> = cmd
                .get("filters")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let filter_combinator = cmd
                .get("filter_combinator")
                .and_then(Value::as_str)
                .unwrap_or("AND");
            let search_text = cmd.get("search_text").and_then(Value::as_str);
            let search_col = cmd.get("search_col").and_then(Value::as_str);
            let fail_only = cmd
                .get("fail_only")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let (total, rows, states, idxs, fail_cells) = WS.with(|ws| {
                let b = ws.borrow();
                b.tables
                    .get(&id)
                    .map(|t| {
                        t.viewport_rows_full(
                            start,
                            count,
                            &filters,
                            filter_combinator,
                            search_text,
                            search_col,
                            fail_only,
                        )
                    })
                    .ok_or_else(|| format!("Unknown table_id: {id}"))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "total_filtered": total,
                    "rows": rows,
                    "states": states,
                    "row_indices": idxs,
                    "fail_cells": fail_cells
                }),
                Vec::new(),
            ))
        }

        "get_column_values" => {
            let id = get_table_id(cmd)?;
            let col = cmd
                .get("col")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'col'".to_string())?;
            let max_u = cmd.get("max_uniques").and_then(Value::as_u64).unwrap_or(2000) as usize;
            let info = WS.with(|ws| {
                let b = ws.borrow();
                b.tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?
                    .column_filter_info(col, max_u)
            })?;
            let total_uniques = info.get("total_uniques").cloned().unwrap_or(json!(0));
            Ok((
                json!({ "ok": true, "info": info, "total_uniques": total_uniques }),
                Vec::new(),
            ))
        }

        "clean_sentinels" => {
            let id = get_table_id(cmd)?;
            let extra = cmd
                .get("extra_sentinels")
                .and_then(Value::as_str)
                .unwrap_or("");
            let (report, schema) = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let rep = t.clean_sentinels(extra);
                Ok::<_, String>((rep, t.schema_summary()))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "total_cleaned": report.total_cleaned,
                    "counts_by_col": report.counts_by_col,
                    "schema": schema
                }),
                Vec::new(),
            ))
        }

        "deduplicate" => {
            let id = get_table_id(cmd)?;
            let key_col = cmd
                .get("key_col")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'key_col'".to_string())?;
            let mode = cmd
                .get("mode")
                .and_then(Value::as_str)
                .unwrap_or("Keep last + NG");
            let (new_table, report, root) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let (nt, rep) = t.deduplicate(key_col, mode)?;
                Ok::<_, String>((nt, rep, t.root_id))
            })?;
            let new_id = WS.with(|ws| ws.borrow_mut().insert_derived(id, root, new_table));
            let schema = WS.with(|ws| ws.borrow().tables.get(&new_id).unwrap().schema_summary());
            Ok((
                json!({
                    "ok": true,
                    "table_id": new_id,
                    "original_rows": report.original_rows,
                    "kept_rows": report.kept_rows,
                    "removed_rows": report.removed_rows,
                    "schema": schema
                }),
                Vec::new(),
            ))
        }

        "stack" => {
            let id = get_table_id(cmd)?;
            let stack_cols = get_str_vec(cmd, "stack_cols");
            let label_col = cmd
                .get("label_col")
                .and_then(Value::as_str)
                .unwrap_or("Label");
            let data_col = cmd
                .get("data_col")
                .and_then(Value::as_str)
                .unwrap_or("Data");
            // Default strictly to KeepAll per AGENTS.md invariant!
            let keep_mode: StackKeepMode = cmd
                .get("keep_mode")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or(StackKeepMode::KeepAll);
            let keep_cols = get_str_vec(cmd, "keep_cols");
            let output_name = cmd
                .get("output_name")
                .and_then(Value::as_str)
                .unwrap_or("");
            let stack_by_row = cmd
                .get("stack_by_row")
                .and_then(Value::as_bool)
                .unwrap_or(true);
            let eliminate_missing = cmd
                .get("eliminate_missing")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let move_cols = cmd
                .get("move_cols")
                .and_then(Value::as_str)
                .unwrap_or("last");
            let (stacked, root) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let st = t.stack_with_options(
                    &stack_cols,
                    label_col,
                    data_col,
                    keep_mode,
                    &keep_cols,
                    output_name,
                    stack_by_row,
                    eliminate_missing,
                    move_cols,
                )?;
                Ok::<_, String>((st, t.root_id))
            })?;
            let new_id = WS.with(|ws| ws.borrow_mut().insert_derived(id, root, stacked));
            let schema = WS.with(|ws| ws.borrow().tables.get(&new_id).unwrap().schema_summary());
            Ok((
                json!({ "ok": true, "table_id": new_id, "schema": schema }),
                Vec::new(),
            ))
        }

        "set_specs" => {
            let id = get_table_id(cmd)?;
            let col = cmd
                .get("col")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'col'".to_string())?;
            let lsl = cmd.get("lsl").and_then(value_to_opt_f64);
            let nominal = cmd.get("nominal").and_then(value_to_opt_f64);
            let usl = cmd.get("usl").and_then(value_to_opt_f64);
            let schema = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.set_specs_batch(&[(col.to_string(), SpecLimit { lsl, nominal, usl })]);
                Ok::<_, String>(t.schema_summary())
            })?;
            Ok((json!({ "ok": true, "schema": schema }), Vec::new()))
        }

        "set_specs_batch" => {
            let id = get_table_id(cmd)?;
            let raw = cmd
                .get("specs")
                .ok_or_else(|| "Missing 'specs' field".to_string())?;
            let updates = parse_spec_updates(raw)?;
            let updated_count = updates.len();
            let schema = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.set_specs_batch(&updates);
                Ok::<_, String>(t.schema_summary())
            })?;
            Ok((
                json!({ "ok": true, "updated_count": updated_count, "schema": schema }),
                Vec::new(),
            ))
        }

        "parse_spec_text" => {
            let text = cmd.get("text").and_then(Value::as_str).unwrap_or("");
            let mode = cmd.get("mode").and_then(Value::as_str).unwrap_or("auto");
            let known = get_str_vec(cmd, "known_codes");
            let known_ref = if known.is_empty() {
                None
            } else {
                Some(known.as_slice())
            };
            let res = parse_spec_table_text(text, mode, known_ref);
            Ok((
                json!({
                    "ok": true,
                    "rows": res.rows,
                    "warnings": res.warnings
                }),
                Vec::new(),
            ))
        }

        "eval_formula" => {
            let id = get_table_id(cmd)?;
            let col_name = cmd
                .get("col")
                .or_else(|| cmd.get("col_name"))
                .or_else(|| cmd.get("name"))
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'col' name for formula column".to_string())?;
            let expr = cmd
                .get("expression")
                .or_else(|| cmd.get("formula"))
                .or_else(|| cmd.get("expr"))
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'expression' field".to_string())?;
            let schema = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                add_formula_column(t, col_name, expr)?;
                Ok::<_, String>(t.schema_summary())
            })?;
            Ok((
                json!({ "ok": true, "table_id": id, "col": col_name, "schema": schema }),
                Vec::new(),
            ))
        }

        "transform_col" => {
            let id = get_table_id(cmd)?;
            let kind = cmd
                .get("kind")
                .or_else(|| cmd.get("action"))
                .or_else(|| cmd.get("transform"))
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'kind' (convert_dtype|bin|standardize)".to_string())?;
            let col = cmd
                .get("col")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'col'".to_string())?;
            let new_col = cmd.get("new_col").and_then(Value::as_str);
            let (out_col, schema) = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let produced = match kind.trim().to_ascii_lowercase().as_str() {
                    "convert_dtype" | "convert" | "dtype" => {
                        let target = cmd
                            .get("target_type")
                            .or_else(|| cmd.get("dtype"))
                            .and_then(Value::as_str)
                            .unwrap_or("Numeric");
                        convert_column_type(t, col, target)?;
                        col.to_string()
                    }
                    "bin" | "binning" => {
                        let method = cmd
                            .get("method")
                            .and_then(Value::as_str)
                            .unwrap_or("equal_width");
                        let bins = cmd.get("bins").and_then(Value::as_u64).unwrap_or(5) as usize;
                        let edges: Vec<f64> = cmd
                            .get("edges")
                            .cloned()
                            .and_then(|v| serde_json::from_value(v).ok())
                            .unwrap_or_default();
                        let labels = get_str_vec(cmd, "labels");
                        make_binning_column(
                            t,
                            col,
                            new_col,
                            method,
                            bins,
                            if edges.is_empty() { None } else { Some(&edges) },
                            if labels.is_empty() { None } else { Some(&labels) },
                        )?
                    }
                    "standardize" | "zscore" => {
                        let method = cmd
                            .get("method")
                            .and_then(Value::as_str)
                            .unwrap_or("zscore");
                        standardize_column(t, col, new_col, method)?
                    }
                    other => return Err(format!("Unsupported transform_col kind: {other}")),
                };
                Ok::<_, String>((produced, t.schema_summary()))
            })?;
            Ok((
                json!({ "ok": true, "table_id": id, "col": out_col, "schema": schema }),
                Vec::new(),
            ))
        }

        "select_where" => {
            let id = get_table_id(cmd)?;
            let mode = cmd.get("mode").and_then(Value::as_str).unwrap_or("replace");
            let ((matched, s, e, h, l), schema) = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let counts = if let Some(expr) = cmd
                    .get("expression")
                    .or_else(|| cmd.get("formula"))
                    .or_else(|| cmd.get("expr"))
                    .and_then(Value::as_str)
                {
                    select_where(t, expr, mode)?
                } else {
                    let col_name = cmd
                        .get("col")
                        .and_then(Value::as_str)
                        .ok_or_else(|| "Missing 'expression' or 'col'".to_string())?;
                    let cmp = cmd
                        .get("operator")
                        .or_else(|| cmd.get("cmp"))
                        .and_then(Value::as_str)
                        .unwrap_or("==");
                    let raw_val = match cmd.get("value") {
                        Some(Value::String(sv)) => sv.clone(),
                        Some(Value::Number(nv)) => nv.to_string(),
                        Some(Value::Bool(bv)) => bv.to_string(),
                        _ => String::new(),
                    };
                    if cmp.eq_ignore_ascii_case("contains") {
                        let col = t
                            .col(col_name)
                            .ok_or_else(|| format!("Column not found: {col_name}"))?;
                        let needle = raw_val.to_ascii_lowercase();
                        let mask: Vec<bool> = (0..t.row_count)
                            .map(|r| col.get_str(r).to_ascii_lowercase().contains(&needle))
                            .collect();
                        let matched = mask.iter().filter(|&&b| b).count();
                        match mode.trim().to_ascii_lowercase().as_str() {
                            "add" => {
                                for (r, &m) in mask.iter().enumerate() {
                                    if m { t.row_state[r] |= aco_core::table::ROW_SELECTED; }
                                }
                            }
                            "subtract" => {
                                for (r, &m) in mask.iter().enumerate() {
                                    if m { t.row_state[r] &= !aco_core::table::ROW_SELECTED; }
                                }
                            }
                            _ => {
                                for (r, &m) in mask.iter().enumerate() {
                                    if m {
                                        t.row_state[r] |= aco_core::table::ROW_SELECTED;
                                    } else {
                                        t.row_state[r] &= !aco_core::table::ROW_SELECTED;
                                    }
                                }
                            }
                        }
                        let (s, e, h, l) = t.row_state_counts();
                        (matched, s, e, h, l)
                    } else {
                        let escaped_col = col_name.replace('\\', "\\\\").replace('"', "\\\"");
                        let rhs_expr = if let Ok(num) = raw_val.trim().parse::<f64>() {
                            if num.is_finite() {
                                raw_val.trim().to_string()
                            } else {
                                format!("\"{}\"", raw_val.replace('\\', "\\\\").replace('"', "\\\""))
                            }
                        } else {
                            format!("\"{}\"", raw_val.replace('\\', "\\\\").replace('"', "\\\""))
                        };
                        let expr = format!("col(\"{escaped_col}\") {cmp} {rhs_expr}");
                        select_where(t, &expr, mode)?
                    }
                };
                Ok::<_, String>((counts, t.schema_summary()))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "matched_count": matched,
                    "selected_count": s,
                    "excluded_count": e,
                    "hidden_count": h,
                    "labeled_count": l,
                    "schema": schema
                }),
                Vec::new(),
            ))
        }

        "table_op" => {
            let id = get_table_id(cmd)?;
            let kind = cmd
                .get("kind")
                .or_else(|| cmd.get("action"))
                .or_else(|| cmd.get("op_kind"))
                .or_else(|| cmd.get("sub_op"))
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'kind' (subset|sort|join|concat|split|transpose|summary)".to_string())?;
            let output_name = cmd
                .get("output_name")
                .or_else(|| cmd.get("name"))
                .and_then(Value::as_str)
                .unwrap_or("");

            let (derived, root) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let out_t = match kind.trim().to_ascii_lowercase().as_str() {
                    "subset" => {
                        let selected_only = cmd
                            .get("selected_only")
                            .and_then(Value::as_bool)
                            .unwrap_or(false);
                        let active_only = cmd
                            .get("active_only")
                            .and_then(Value::as_bool)
                            .unwrap_or(false);
                        let indices: Vec<usize> = cmd
                            .get("indices")
                            .cloned()
                            .and_then(|v| serde_json::from_value(v).ok())
                            .unwrap_or_default();
                        let cols = get_str_vec(cmd, "cols");
                        subset_table(
                            t,
                            if indices.is_empty() { None } else { Some(&indices) },
                            selected_only,
                            active_only,
                            if cols.is_empty() { None } else { Some(&cols) },
                            output_name,
                        )
                    }
                    "sort" => {
                        let mut cols = get_str_vec(cmd, "cols");
                        if cols.is_empty() {
                            if let Some(c) = cmd.get("col").and_then(Value::as_str) {
                                cols.push(c.to_string());
                            }
                        }
                        let asc = if let Some(desc) = cmd.get("descending").and_then(Value::as_bool) {
                            !desc
                        } else {
                            cmd.get("ascending").and_then(Value::as_bool).unwrap_or(true)
                        };
                        sort_table(t, &cols, asc, output_name)?
                    }
                    "join" => {
                        let right_id = cmd
                            .get("right_table_id")
                            .or_else(|| cmd.get("other_table_id"))
                            .and_then(Value::as_u64)
                            .map(|v| v as u32)
                            .ok_or_else(|| "Missing 'right_table_id'".to_string())?;
                        let rt = b
                            .tables
                            .get(&right_id)
                            .ok_or_else(|| format!("Unknown right_table_id: {right_id}"))?;
                        let left_on = cmd
                            .get("left_on")
                            .or_else(|| cmd.get("on"))
                            .or_else(|| cmd.get("key_col"))
                            .and_then(Value::as_str)
                            .ok_or_else(|| "Missing 'left_on'/'on'".to_string())?;
                        let right_on = cmd
                            .get("right_on")
                            .or_else(|| cmd.get("on"))
                            .or_else(|| cmd.get("key_col"))
                            .and_then(Value::as_str)
                            .ok_or_else(|| "Missing 'right_on'/'on'".to_string())?;
                        let how = cmd.get("how").and_then(Value::as_str).unwrap_or("left");
                        join_tables(t, rt, left_on, right_on, how, output_name)?
                    }
                    "concat" => {
                        let mut ids: Vec<u32> = cmd
                            .get("table_ids")
                            .cloned()
                            .and_then(|v| serde_json::from_value(v).ok())
                            .unwrap_or_default();
                        if ids.is_empty() {
                            ids.push(id);
                            if let Some(oid) = cmd.get("other_table_id").and_then(Value::as_u64) {
                                ids.push(oid as u32);
                            }
                        }
                        let mut refs = Vec::with_capacity(ids.len());
                        for tid in &ids {
                            let tbl = b
                                .tables
                                .get(tid)
                                .ok_or_else(|| format!("Unknown table_id in concat: {tid}"))?;
                            refs.push(tbl);
                        }
                        concat_tables(&refs, output_name)?
                    }
                    "split" => {
                        let (split_by, split_col) = if let Some(sb) = cmd.get("split_by").and_then(Value::as_str) {
                            let sc = cmd
                                .get("split_col")
                                .or_else(|| cmd.get("value_col"))
                                .or_else(|| cmd.get("data_col"))
                                .and_then(Value::as_str)
                                .ok_or_else(|| "Missing 'split_col'".to_string())?;
                            (sb, sc)
                        } else {
                            let sb = cmd
                                .get("split_col")
                                .or_else(|| cmd.get("col"))
                                .and_then(Value::as_str)
                                .ok_or_else(|| "Missing 'split_by'/'split_col'".to_string())?;
                            let sc = cmd
                                .get("value_col")
                                .or_else(|| cmd.get("data_col"))
                                .and_then(Value::as_str)
                                .ok_or_else(|| "Missing 'value_col'/'data_col'".to_string())?;
                            (sb, sc)
                        };
                        let mut group_cols = get_str_vec(cmd, "group_cols");
                        if cmd.get("split_by").is_none() {
                            group_cols.clear();
                            if let Some(idc) = cmd.get("id_col").and_then(Value::as_str) {
                                if !idc.is_empty() {
                                    group_cols.push(idc.to_string());
                                }
                            }
                        }
                        let agg = cmd.get("agg").and_then(Value::as_str).unwrap_or("first");
                        split_table(t, split_by, split_col, &group_cols, agg, output_name)?
                    }
                    "transpose" => {
                        let label_col = cmd.get("label_col").and_then(Value::as_str);
                        let cols = get_str_vec(cmd, "cols");
                        transpose_table(
                            t,
                            label_col,
                            if cols.is_empty() { None } else { Some(&cols) },
                            output_name,
                        )
                    }
                    "summary" => {
                        let group_cols = get_str_vec(cmd, "group_cols");
                        let mut value_cols = get_str_vec(cmd, "value_cols");
                        if value_cols.is_empty() {
                            if let Some(vc) = cmd.get("value_col").and_then(Value::as_str) {
                                value_cols.push(vc.to_string());
                            }
                        }
                        let stats = get_str_vec(cmd, "stats");
                        summary_table(t, &group_cols, &value_cols, &stats, output_name)?
                    }
                    other => return Err(format!("Unsupported table_op kind: {other}")),
                };
                Ok::<_, String>((out_t, t.root_id))
            })?;
            let new_id = WS.with(|ws| ws.borrow_mut().insert_derived(id, root, derived));
            let schema = WS.with(|ws| ws.borrow().tables.get(&new_id).unwrap().schema_summary());
            Ok((
                json!({ "ok": true, "table_id": new_id, "schema": schema }),
                Vec::new(),
            ))
        }

        "update_row_state" => {
            let id = get_table_id(cmd)?;
            let raw_action = cmd
                .get("action")
                .and_then(Value::as_str)
                .unwrap_or("clear_selection");
            let additive = cmd.get("additive").and_then(Value::as_bool).unwrap_or(false);
            let action = if raw_action == "select" && additive {
                "select_add"
            } else {
                raw_action
            };
            let indices: Vec<usize> = cmd
                .get("indices")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let (s, e, h, l) = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(t.update_row_state(action, &indices))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "selected_count": s,
                    "excluded_count": e,
                    "hidden_count": h,
                    "labeled_count": l
                }),
                Vec::new(),
            ))
        }

        "query_chart" => {
            let id = get_table_id(cmd)?;
            let req: ChartRequest = serde_json::from_value(cmd.clone())
                .map_err(|e| format!("Invalid chart request: {e}"))?;
            let (meta, bin_out) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.query_chart(&req)
            })?;
            Ok((json!({ "ok": true, "meta": meta }), bin_out))
        }

        "select_region" => {
            let id = get_table_id(cmd)?;
            let mode = cmd.get("mode").and_then(Value::as_str).unwrap_or("box");
            let poly: Vec<(f64, f64)> = serde_json::from_value(
                cmd.get("points").cloned().unwrap_or_else(|| json!([])),
            )
            .map_err(|e| format!("Invalid region points: {e}"))?;
            let zones: ChartZones = serde_json::from_value(
                cmd.get("zones").cloned().unwrap_or_else(|| json!({})),
            )
            .map_err(|e| format!("Invalid zones: {e}"))?;
            let filters: Vec<ColumnFilter> = cmd
                .get("filters")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let filter_combinator = cmd
                .get("filter_combinator")
                .and_then(Value::as_str)
                .unwrap_or("AND");
            let additive = cmd.get("additive").and_then(Value::as_bool).unwrap_or(false);
            let count = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(t.select_region_combined(
                    mode,
                    &poly,
                    &zones,
                    &filters,
                    filter_combinator,
                    additive,
                ))
            })?;
            Ok((json!({ "ok": true, "selected_count": count }), Vec::new()))
        }

        "hit_test" => {
            let id = get_table_id(cmd)?;
            let qx = cmd.get("x").and_then(Value::as_f64).unwrap_or(0.0);
            let qy = cmd.get("y").and_then(Value::as_f64).unwrap_or(0.0);
            let xs = cmd.get("x_scale").and_then(Value::as_f64).unwrap_or(1.0);
            let ys = cmd.get("y_scale").and_then(Value::as_f64).unwrap_or(1.0);
            let rad = cmd.get("radius_px").and_then(Value::as_f64).unwrap_or(12.0);
            let zones: ChartZones = serde_json::from_value(
                cmd.get("zones").cloned().unwrap_or_else(|| json!({})),
            )
            .map_err(|e| format!("Invalid zones: {e}"))?;
            let filters: Vec<ColumnFilter> = cmd
                .get("filters")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let filter_combinator = cmd
                .get("filter_combinator")
                .and_then(Value::as_str)
                .unwrap_or("AND");
            let hit = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(t.hit_test_combined(
                    qx,
                    qy,
                    xs,
                    ys,
                    rad,
                    &zones,
                    &filters,
                    filter_combinator,
                ))
            })?;
            Ok((json!({ "ok": true, "hit": hit }), Vec::new()))
        }

        "tabulate" => {
            let id = get_table_id(cmd)?;
            let req: TabulateRequest = serde_json::from_value(cmd.clone())
                .map_err(|e| format!("Invalid tabulate request: {e}"))?;
            let res = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.tabulate(&req)
            })?;
            Ok((json!({ "ok": true, "result": res }), Vec::new()))
        }

        "export_csv" => {
            let id = get_table_id(cmd)?;
            let only_vis = cmd
                .get("only_visible")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let csv = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(export_csv_bytes(t, only_vis))
            })?;
            Ok((json!({ "ok": true, "bytes": csv.len() }), csv))
        }

        "export_xlsx" => {
            let id = get_table_id(cmd)?;
            let tab_req: Option<TabulateRequest> = cmd
                .get("tabulate_req")
                .filter(|v| !v.is_null())
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok());
            let xlsx = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                let tab_res = match tab_req {
                    Some(req) => Some(t.tabulate(&req)?),
                    None => None,
                };
                export_xlsx_bytes(t, tab_res.as_ref())
            })?;
            Ok((json!({ "ok": true, "bytes": xlsx.len() }), xlsx))
        }

        "export_pptx" => {
            let slides_meta: Vec<PptxSlideMeta> = serde_json::from_value(
                cmd.get("slides").cloned().unwrap_or_else(|| json!([])),
            )
            .map_err(|e| format!("Invalid slides: {e}"))?;
            let mut slides = Vec::with_capacity(slides_meta.len());
            for sm in slides_meta {
                let end = sm
                    .png_offset
                    .checked_add(sm.png_len)
                    .ok_or_else(|| "PNG offset overflow".to_string())?;
                if end > bin.len() {
                    return Err("PNG slice out of bounds".to_string());
                }
                slides.push(PptxSlide {
                    title: sm.title,
                    subtitle: sm.subtitle,
                    png_bytes: bin[sm.png_offset..end].to_vec(),
                });
            }
            let pptx = export_pptx_bytes(&slides)?;
            Ok((json!({ "ok": true, "bytes": pptx.len() }), pptx))
        }

        "detect_report_metrics" => {
            let id = get_table_id(cmd)?;
            let custom: Vec<MetricTemplate> = cmd
                .get("custom_templates")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let res = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(detect_report_metrics(
                    t,
                    if custom.is_empty() { None } else { Some(&custom) },
                ))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "metrics": res.metrics,
                    "vendor_columns": res.vendor_columns,
                    "default_templates": res.default_templates,
                }),
                Vec::new(),
            ))
        }

        "build_report_slide_data" => {
            let id = get_table_id(cmd)?;
            let metric_key = cmd
                .get("metric_key")
                .and_then(Value::as_str)
                .unwrap_or("");
            let columns = get_str_vec(cmd, "columns");
            let group_x = cmd.get("group_x").and_then(Value::as_str);
            let group_y = cmd.get("group_y").and_then(Value::as_str);
            let sn_col = cmd.get("sn_col").and_then(Value::as_str);
            let gx_sub = get_str_vec(cmd, "gx_subset");
            let gy_sub = get_str_vec(cmd, "gy_subset");
            let (meta, combined_bin) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                build_report_slide_data(
                    t,
                    metric_key,
                    &columns,
                    group_x,
                    group_y,
                    sn_col,
                    if gx_sub.is_empty() { None } else { Some(&gx_sub) },
                    if gy_sub.is_empty() { None } else { Some(&gy_sub) },
                )
            })?;
            Ok((
                json!({
                    "ok": true,
                    "failure_rate_line": meta.failure_rate_line,
                    "total_units": meta.total_units,
                    "fail_units": meta.fail_units,
                    "fail_rate_pct": meta.fail_rate_pct,
                    "tabulate": meta.tabulate,
                    "multiline_meta": meta.multiline_meta,
                    "boxplot_meta": meta.boxplot_meta,
                    "multiline_bin_len": meta.multiline_bin_len,
                    "boxplot_bin_len": meta.boxplot_bin_len,
                }),
                combined_bin,
            ))
        }

        "export_summary_pptx" => {
            let slides: Vec<SummarySlideMeta> = serde_json::from_value(
                cmd.get("slides").cloned().unwrap_or_else(|| json!([])),
            )
            .map_err(|e| format!("Invalid summary slides: {e}"))?;
            let slide_count = slides.len();
            let pptx = export_summary_pptx(&slides, bin)?;
            Ok((
                json!({ "ok": true, "bytes": pptx.len(), "slide_count": slide_count }),
                pptx,
            ))
        }

        "quick_graph_summary" => {
            let id = get_table_id(cmd)?;
            let columns = get_str_vec(cmd, "columns");
            let sn_col = cmd.get("sn_col").and_then(Value::as_str);
            let vendor_col = cmd.get("vendor_col").and_then(Value::as_str);
            let facet_col = cmd.get("facet_col").and_then(Value::as_str);
            let single_spec: Option<SpecLimit> = cmd
                .get("single_spec")
                .filter(|v| !v.is_null())
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok());
            let res = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                quick_graph_summary(
                    t,
                    &columns,
                    sn_col,
                    vendor_col,
                    facet_col,
                    single_spec.as_ref(),
                )
            })?;
            Ok((
                json!({
                    "ok": true,
                    "auto_spec": res.auto_spec,
                    "fail_sn_detailed": res.fail_sn_detailed,
                    "fail_sn_summary": res.fail_sn_summary,
                    "all_sns": res.all_sns,
                    "vendor_commonality": res.vendor_commonality,
                    "total_units": res.total_units,
                    "pass_units": res.pass_units,
                    "fail_units": res.fail_units,
                    "fail_rate_pct": res.fail_rate_pct,
                }),
                Vec::new(),
            ))
        }

        "quick_graph_chart" => {
            let id = get_table_id(cmd)?;
            let columns = get_str_vec(cmd, "columns");
            let chart_kind = cmd
                .get("chart_kind")
                .and_then(Value::as_str)
                .unwrap_or("multiline");
            let sn_col = cmd.get("sn_col").and_then(Value::as_str);
            let group_x = cmd.get("group_x").and_then(Value::as_str);
            let group_y = cmd.get("group_y").and_then(Value::as_str);
            let single_spec: Option<SpecLimit> = cmd
                .get("single_spec")
                .filter(|v| !v.is_null())
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok());
            let sel_fails: Option<Vec<String>> = cmd
                .get("selected_fail_sns")
                .filter(|v| !v.is_null())
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok());
            let hi_sns = get_str_vec(cmd, "highlighted_sns");
            let (meta, bin_out) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                quick_graph_chart(
                    t,
                    &columns,
                    chart_kind,
                    sn_col,
                    group_x,
                    group_y,
                    single_spec.as_ref(),
                    sel_fails.as_deref(),
                    if hi_sns.is_empty() { None } else { Some(&hi_sns) },
                )
            })?;
            Ok((json!({ "ok": true, "meta": meta }), bin_out))
        }

        "cpk_load_vendor" => {
            let vendor_id = cmd
                .get("vendor_id")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'vendor_id'".to_string())?;
            let vendor_name = cmd
                .get("vendor_name")
                .and_then(Value::as_str)
                .unwrap_or(vendor_id);
            let file_name = cmd
                .get("file_name")
                .and_then(Value::as_str)
                .unwrap_or("vendor.xlsx");
            let ds = load_cpk_vendor(vendor_id, vendor_name, file_name, bin)?;
            let summary = CpkLoadSummary {
                vendor_id: ds.vendor_id.clone(),
                vendor_name: ds.vendor_name.clone(),
                format_type: ds.format_type.clone(),
                sheets_loaded: ds.sheets.clone(),
                item_count: ds.items.len(),
                issue_count: ds.health_issues.len(),
            };
            WS.with(|ws| ws.borrow_mut().cpk_vendors.insert(vendor_id.into(), ds));
            Ok((
                json!({
                    "ok": true,
                    "vendor_id": summary.vendor_id,
                    "vendor_name": summary.vendor_name,
                    "format_type": summary.format_type,
                    "sheets_loaded": summary.sheets_loaded,
                    "item_count": summary.item_count,
                    "issue_count": summary.issue_count,
                }),
                Vec::new(),
            ))
        }

        "cpk_remove_vendor" => {
            let vendor_id = cmd
                .get("vendor_id")
                .and_then(Value::as_str)
                .unwrap_or("");
            let remaining = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                if vendor_id == "*" {
                    b.cpk_vendors.clear();
                } else {
                    b.cpk_vendors.shift_remove(vendor_id);
                }
                b.cpk_vendors.len()
            });
            Ok((json!({ "ok": true, "remaining_vendors": remaining }), Vec::new()))
        }

        "cpk_get_comparison" => {
            let sheet_filter = cmd.get("sheet_filter").and_then(Value::as_str);
            let match_min = cmd
                .get("match_excel_min_cpk")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let sel_group = cmd.get("selected_group_id").and_then(Value::as_str);
            let res = WS.with(|ws| {
                build_cpk_comparison(&ws.borrow().cpk_vendors, sheet_filter, match_min, sel_group)
            });
            Ok((
                json!({
                    "ok": true,
                    "vendors": res.vendors,
                    "sheets": res.sheets,
                    "groups": res.groups,
                    "active_group": res.active_group,
                    "health_issues": res.health_issues,
                }),
                Vec::new(),
            ))
        }

        "cpk_export" => {
            let format = cmd.get("format").and_then(Value::as_str).unwrap_or("xlsx");
            let match_min = cmd
                .get("match_excel_min_cpk")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let out = WS.with(|ws| export_cpk_comparison(&ws.borrow().cpk_vendors, format, match_min))?;
            Ok((json!({ "ok": true, "bytes": out.len() }), out))
        }

        "fa_add_file" => {
            let file_name = cmd
                .get("file_name")
                .and_then(Value::as_str)
                .unwrap_or("fa_unit.csv");
            let mtime = cmd
                .get("file_mtime_ms")
                .and_then(Value::as_i64)
                .unwrap_or(0);
            let state = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                b.fa_runs.add_file(file_name, bin, mtime)?;
                Ok::<_, String>(b.fa_runs.state_view())
            })?;
            Ok((json!({ "ok": true, "state": state }), Vec::new()))
        }

        "fa_rename_run" => {
            let sn = cmd
                .get("sn")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'sn'".to_string())?;
            let run_id = cmd
                .get("run_id")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'run_id'".to_string())?;
            let custom_label = cmd
                .get("custom_label")
                .and_then(Value::as_str)
                .unwrap_or("");
            let state = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                b.fa_runs.rename_run(sn, run_id, custom_label)?;
                Ok::<_, String>(b.fa_runs.state_view())
            })?;
            Ok((json!({ "ok": true, "state": state }), Vec::new()))
        }

        "fa_query_panes" => {
            let sns = get_str_vec(cmd, "sns");
            let group_id = cmd
                .get("group_id")
                .and_then(Value::as_str)
                .ok_or_else(|| "Missing 'group_id'".to_string())?;
            let spec_ov: Option<SpecLimit> = cmd
                .get("spec_override")
                .filter(|v| !v.is_null())
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok());
            let res = WS.with(|ws| {
                ws.borrow().fa_runs.query_panes(&sns, group_id, spec_ov.as_ref())
            })?;
            Ok((
                json!({
                    "ok": true,
                    "group_label": res.group_label,
                    "columns": res.columns,
                    "limits_by_col": res.limits_by_col,
                    "panes": res.panes,
                }),
                Vec::new(),
            ))
        }

        "fa_clear" => {
            WS.with(|ws| ws.borrow_mut().fa_runs.clear());
            Ok((json!({ "ok": true }), Vec::new()))
        }

        "fa_export_csv" => {
            let sns = get_str_vec(cmd, "sns");
            let group_id = cmd.get("group_id").and_then(Value::as_str);
            let csv = WS.with(|ws| {
                ws.borrow().fa_runs.export_csv(
                    if sns.is_empty() { None } else { Some(&sns) },
                    group_id,
                )
            });
            Ok((json!({ "ok": true, "bytes": csv.len() }), csv))
        }

        "flatness_load" => {
            let file_name = cmd
                .get("file_name")
                .and_then(Value::as_str)
                .unwrap_or("flatness.txt");
            let sheet = cmd.get("sheet").and_then(Value::as_str);
            let ds = load_flatness(file_name, sheet, bin)?;
            let m = ds.meta();
            WS.with(|ws| ws.borrow_mut().flatness_ds = Some(ds));
            Ok((
                json!({
                    "ok": true,
                    "mode": m.mode,
                    "source_name": m.source_name,
                    "case_type": m.case_type,
                    "units": m.units,
                    "default_nx": m.default_nx,
                    "default_ny": m.default_ny,
                    "x_domain": m.x_domain,
                    "y_domain": m.y_domain,
                }),
                Vec::new(),
            ))
        }

        "flatness_query" => {
            let unit = cmd.get("unit").and_then(Value::as_str).unwrap_or("");
            let case_type = cmd
                .get("case_type")
                .and_then(Value::as_str)
                .unwrap_or("Top Case");
            let nx = cmd.get("nx").and_then(Value::as_u64).unwrap_or(6) as usize;
            let ny = cmd.get("ny").and_then(Value::as_u64).unwrap_or(8) as usize;
            let include_3d = cmd
                .get("include_3d")
                .and_then(Value::as_bool)
                .unwrap_or(false);
            let contour_levels = cmd
                .get("contour_levels")
                .and_then(Value::as_u64)
                .unwrap_or(6) as usize;
            let res = WS.with(|ws| {
                let b = ws.borrow();
                let ds = b
                    .flatness_ds
                    .as_ref()
                    .ok_or_else(|| "No flatness dataset loaded.".to_string())?;
                ds.query(unit, case_type, nx, ny, include_3d, contour_levels)
            })?;
            Ok((
                json!({
                    "ok": true,
                    "grid": res.grid,
                    "x_edges": res.x_edges,
                    "y_edges": res.y_edges,
                    "z_min": res.z_min,
                    "z_max": res.z_max,
                    "flatness_pv": res.flatness_pv,
                    "mean": res.mean,
                    "std": res.std,
                    "valid_count": res.valid_count,
                    "contours": res.contours,
                    "mesh_3d": res.mesh_3d,
                }),
                Vec::new(),
            ))
        }

        "topsub_bridge" => {
            let ts_id = cmd
                .get("topsub_table_id")
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'topsub_table_id'".to_string())?;
            let fp_id = cmd
                .get("fatp_table_id")
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'fatp_table_id'".to_string())?;
            let mp_id = cmd
                .get("mapping_table_id")
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'mapping_table_id'".to_string())?;
            let bm_id = cmd
                .get("bm_table_id")
                .and_then(Value::as_u64)
                .map(|v| v as u32);
            let topsub_sn_col = cmd.get("topsub_sn_col").and_then(Value::as_str);
            let map_tc_col = cmd.get("map_tc_col").and_then(Value::as_str);
            let map_unit_col = cmd.get("map_unit_col").and_then(Value::as_str);
            let fatp_sn_col = cmd.get("fatp_sn_col").and_then(Value::as_str);
            let bm_config_col = cmd.get("bm_config_col").and_then(Value::as_str);
            let dup_mode = cmd.get("dup_mode").and_then(Value::as_str);
            let fuzzy = cmd.get("fuzzy").and_then(Value::as_bool).unwrap_or(false);
            let fuzzy_thr = cmd
                .get("fuzzy_threshold")
                .and_then(Value::as_f64)
                .unwrap_or(85.0);

            let (bridged_id, meta) = WS.with(|ws| {
                let b = ws.borrow();
                let ts = b.tables.get(&ts_id).ok_or_else(|| format!("Unknown topsub_table_id: {ts_id}"))?;
                let fp = b.tables.get(&fp_id).ok_or_else(|| format!("Unknown fatp_table_id: {fp_id}"))?;
                let mp = b.tables.get(&mp_id).ok_or_else(|| format!("Unknown mapping_table_id: {mp_id}"))?;
                let bm = bm_id.and_then(|id| b.tables.get(&id));
                let bd = bridge_topsub_and_fatp(
                    ts,
                    fp,
                    mp,
                    bm,
                    topsub_sn_col,
                    map_tc_col,
                    map_unit_col,
                    fatp_sn_col,
                    bm_config_col,
                    dup_mode,
                    fuzzy,
                    fuzzy_thr,
                )?;
                let meta = bd.meta.clone();
                drop(b);
                let mut bm_ws = ws.borrow_mut();
                bm_ws.next_bridged_id += 1;
                let bid = bm_ws.next_bridged_id;
                bm_ws.bridged_store.insert(bid, bd);
                Ok::<_, String>((bid, meta))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "bridged_id": bridged_id,
                    "paired_columns": meta.paired_columns,
                    "matched_units": meta.matched_units,
                    "fuzzy_matches": meta.fuzzy_matches,
                    "topsub_only": meta.topsub_only,
                    "fatp_only": meta.fatp_only,
                    "sn_aliases": meta.sn_aliases,
                    "fail_sns": meta.fail_sns,
                    "vendor_cols": meta.vendor_cols,
                }),
                Vec::new(),
            ))
        }

        "topsub_to_table" => {
            let bid = cmd
                .get("bridged_id")
                .and_then(Value::as_u64)
                .map(|v| v as u32)
                .ok_or_else(|| "Missing 'bridged_id'".to_string())?;
            let custom_name = cmd.get("name").and_then(Value::as_str);
            let (tid, schema) = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let mut tbl = b
                    .bridged_store
                    .get(&bid)
                    .ok_or_else(|| format!("Unknown bridged_id: {bid}"))?
                    .table
                    .clone();
                if let Some(nm) = custom_name.filter(|s| !s.trim().is_empty()) {
                    tbl.name = nm.trim().to_string();
                }
                let tid = b.insert_root(tbl);
                let schema = b.tables.get(&tid).unwrap().schema_summary();
                Ok::<_, String>((tid, schema))
            })?;
            Ok((json!({ "ok": true, "table_id": tid, "schema": schema }), Vec::new()))
        }

        // Pure computation benchmark helper (JS measures wall-clock with performance.now())
        "bench_step" => {
            let rows = cmd.get("rows").and_then(Value::as_u64).unwrap_or(50_000) as usize;
            let step = cmd.get("step").and_then(Value::as_str).unwrap_or("all");
            let mut t = generate_demo_table(rows);
            let mut info = json!({});
            if step == "generate" {
                info = json!({ "rows": t.row_count });
            } else if step == "clean" {
                let r = t.clean_sentinels("");
                info = json!({ "cleaned": r.total_cleaned });
            } else if step == "dedup" {
                let (_, r) = t.deduplicate("SN", "Keep last + NG")?;
                info = json!({ "kept": r.kept_rows });
            } else if step == "stack1" {
                let s1 = t.stack(
                    &["Dim_A".into(), "Dim_B".into(), "Dim_C".into()],
                    "Label",
                    "Data",
                    StackKeepMode::KeepAll,
                    &[],
                    "S1",
                )?;
                info = json!({ "rows": s1.row_count });
            } else if step == "stack2" {
                let s1 = t.stack(
                    &["Dim_A".into(), "Dim_B".into()],
                    "Label",
                    "Data",
                    StackKeepMode::KeepAll,
                    &[],
                    "S1",
                )?;
                let s2 = s1.stack(
                    &["Gap_1".into(), "Gap_2".into()],
                    "Label",
                    "Data",
                    StackKeepMode::KeepAll,
                    &[],
                    "S2",
                )?;
                info = json!({ "rows": s2.row_count, "depth": s2.stack_depth });
            } else if step == "stats" {
                let y = t.col("Dim_A").unwrap().materialize_numeric(t.row_count);
                let x: Vec<f64> = (0..y.len()).map(|i| i as f64).collect();
                let (lx, _) = loess_smooth(&x, &y, 0.3, 200, 1);
                let lt = lttb_downsample(&x, &y, 2000);
                let oos = oos_envelope_decimate(&x, &y, 25_000, Some(9.8), Some(10.2), None, 1200, 700);
                let xr = xbar_r_chart_fixed(&y, 5);
                let vc = t.col("Vendor").unwrap();
                let lc = t.col("Lot").unwrap();
                let vs: Vec<String> = (0..t.row_count).map(|r| vc.get_str(r)).collect();
                let ls: Vec<String> = (0..t.row_count).map(|r| lc.get_str(r)).collect();
                let vr = variability_stats(
                    &y,
                    &[
                        vs.iter().map(String::as_str).collect(),
                        ls.iter().map(String::as_str).collect(),
                    ],
                );
                info = json!({
                    "loess": lx.len(),
                    "lttb": lt.len(),
                    "oos_dec": oos.len(),
                    "xbar": xr.xbar.len(),
                    "var_cells": vr.cell_labels.len()
                });
            } else if step == "tabulate" {
                let tab = t.tabulate(&TabulateRequest {
                    row_cols: vec!["Vendor".into(), "Lot".into()],
                    col_cols: vec![],
                    analysis_cols: vec!["Dim_A".into()],
                    weight_col: None,
                    freq_col: None,
                    page_col: None,
                    page_value: None,
                    include_row_all: false,
                    include_col_all: false,
                    stats: TABULATE_STATISTICS.iter().map(|s| (*s).to_string()).collect(),
                    filters: vec![],
                    filter_combinator: "AND".into(),
                    quantile_p: 0.9,
                    format_decimals: None,
                })?;
                info = json!({ "rows": tab.rows.len(), "cols": tab.headers.len() });
            }
            Ok((json!({ "ok": true, "step": step, "info": info }), Vec::new()))
        }

        _ => Err(format!("Unknown op: {op}")),
    }
}

fn get_table_id(cmd: &Value) -> Result<u32, String> {
    cmd.get("table_id")
        .and_then(Value::as_u64)
        .map(|v| v as u32)
        .ok_or_else(|| "Missing 'table_id'".to_string())
}

/// # Safety
/// `cmd_ptr[..cmd_len]` and (if `bin_len > 0`) `bin_ptr[..bin_len]` must point to valid initialized bytes.
#[no_mangle]
pub unsafe extern "C" fn aco_exec(
    cmd_ptr: *const u8,
    cmd_len: usize,
    bin_ptr: *const u8,
    bin_len: usize,
) -> u64 {
    // SAFETY: caller allocates and fills cmd/bin buffers via aco_alloc before invoking aco_exec.
    let cmd_bytes = unsafe { slice::from_raw_parts(cmd_ptr, cmd_len) };
    let bin_bytes = if bin_len > 0 && !bin_ptr.is_null() {
        // SAFETY: caller verified non-null buffer of exact length `bin_len`.
        unsafe { slice::from_raw_parts(bin_ptr, bin_len) }
    } else {
        &[]
    };

    let cmd: Value = match serde_json::from_slice(cmd_bytes) {
        Ok(v) => v,
        Err(e) => return err_frame(format!("Invalid command JSON: {e}")),
    };

    match dispatch(&cmd, bin_bytes) {
        Ok((meta, bin_out)) => pack_frame(&meta, &bin_out),
        Err(e) => err_frame(e),
    }
}

//! Zero-dependency C-ABI WASM bridge for the single-file offline HTML Web Edition.
//! Frame format returned by `aco_exec`: `[meta_len: u32 LE][meta_json: utf8][raw_bin_bytes]`.

use std::cell::RefCell;
use std::collections::HashMap;
use std::slice;

use aco_core::geometry::{lttb_downsample, oos_envelope_decimate};
use aco_core::io::{
    export_csv_bytes, export_pptx_bytes, export_xlsx_bytes, generate_demo_table, list_excel_sheets,
    parse_delimited_bytes, parse_excel_bytes, PptxSlide,
};
use aco_core::stats::{loess_smooth, variability_stats, xbar_r_chart_fixed};
use aco_core::table::{
    ChartRequest, ChartZones, ColumnFilter, DataTable, SpecLimit, StackKeepMode, TabulateRequest,
    TABULATE_STATISTICS,
};
use serde::Deserialize;
use serde_json::{json, Value};

#[derive(Default)]
struct Workspace {
    next_id: u32,
    tables: HashMap<u32, DataTable>,
}

impl Workspace {
    fn insert(&mut self, table: DataTable) -> u32 {
        self.next_id += 1;
        let id = self.next_id;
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

        "load_excel" => {
            let sheet = cmd.get("sheet").and_then(Value::as_str);
            let name = cmd.get("name").and_then(Value::as_str).unwrap_or("Excel");
            let table = parse_excel_bytes(bin, sheet, name)?;
            let schema = table.schema_summary();
            let id = WS.with(|ws| ws.borrow_mut().insert(table));
            Ok((json!({ "ok": true, "table_id": id, "schema": schema }), Vec::new()))
        }

        "load_csv" => {
            let name = cmd.get("name").and_then(Value::as_str).unwrap_or("CSV");
            let delim = cmd
                .get("delimiter")
                .and_then(Value::as_str)
                .and_then(|s| s.bytes().next());
            let table = parse_delimited_bytes(bin, delim, name)?;
            let schema = table.schema_summary();
            let id = WS.with(|ws| ws.borrow_mut().insert(table));
            Ok((json!({ "ok": true, "table_id": id, "schema": schema }), Vec::new()))
        }

        "load_demo" => {
            let rows = cmd.get("rows").and_then(Value::as_u64).unwrap_or(50_000) as usize;
            let table = generate_demo_table(rows);
            let schema = table.schema_summary();
            let id = WS.with(|ws| ws.borrow_mut().insert(table));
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
            let (total, rows, states, idxs) = WS.with(|ws| {
                let b = ws.borrow();
                b.tables
                    .get(&id)
                    .map(|t| t.viewport_rows(start, count, &filters))
                    .ok_or_else(|| format!("Unknown table_id: {id}"))
            })?;
            Ok((
                json!({
                    "ok": true,
                    "total_filtered": total,
                    "rows": rows,
                    "states": states,
                    "row_indices": idxs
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
            let max_u = cmd.get("max_uniques").and_then(Value::as_u64).unwrap_or(200) as usize;
            let info = WS.with(|ws| {
                let b = ws.borrow();
                b.tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?
                    .column_filter_info(col, max_u)
            })?;
            Ok((json!({ "ok": true, "info": info }), Vec::new()))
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
            let (new_table, report) = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.deduplicate(key_col, mode)
            })?;
            let schema = new_table.schema_summary();
            let new_id = WS.with(|ws| ws.borrow_mut().insert(new_table));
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
            let stack_cols: Vec<String> = serde_json::from_value(
                cmd.get("stack_cols").cloned().unwrap_or_else(|| json!([])),
            )
            .map_err(|e| format!("Invalid stack_cols: {e}"))?;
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
            let keep_cols: Vec<String> = cmd
                .get("keep_cols")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let output_name = cmd
                .get("output_name")
                .and_then(Value::as_str)
                .unwrap_or("");
            let stacked = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.stack(&stack_cols, label_col, data_col, keep_mode, &keep_cols, output_name)
            })?;
            let schema = stacked.schema_summary();
            let new_id = WS.with(|ws| ws.borrow_mut().insert(stacked));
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
            let lsl = cmd.get("lsl").and_then(Value::as_f64);
            let nominal = cmd.get("nominal").and_then(Value::as_f64);
            let usl = cmd.get("usl").and_then(Value::as_f64);
            let schema = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                t.specs
                    .insert(col.to_string(), SpecLimit { lsl, nominal, usl });
                Ok::<_, String>(t.schema_summary())
            })?;
            Ok((json!({ "ok": true, "schema": schema }), Vec::new()))
        }

        "update_row_state" => {
            let id = get_table_id(cmd)?;
            let action = cmd
                .get("action")
                .and_then(Value::as_str)
                .unwrap_or("clear_selection");
            let indices: Vec<usize> = cmd
                .get("indices")
                .cloned()
                .and_then(|v| serde_json::from_value(v).ok())
                .unwrap_or_default();
            let (s, e, h) = WS.with(|ws| {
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
                    "hidden_count": h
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
            let additive = cmd.get("additive").and_then(Value::as_bool).unwrap_or(false);
            let count = WS.with(|ws| {
                let mut b = ws.borrow_mut();
                let t = b
                    .tables
                    .get_mut(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(t.select_region(mode, &poly, &zones, &filters, additive))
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
            let hit = WS.with(|ws| {
                let b = ws.borrow();
                let t = b
                    .tables
                    .get(&id)
                    .ok_or_else(|| format!("Unknown table_id: {id}"))?;
                Ok::<_, String>(t.hit_test(qx, qy, xs, ys, rad, &zones, &filters))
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
                    stats: TABULATE_STATISTICS.iter().map(|s| (*s).to_string()).collect(),
                    filters: vec![],
                    quantile_p: 0.9,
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

//! Excel (calamine), CSV/TSV parser, deterministic demo generator, and CSV/XLSX/PPTX OOXML writers.

use std::io::{Cursor, Write};
use std::sync::Arc;

use calamine::{open_workbook_auto_from_rs, Data, Range, Reader};
use indexmap::IndexMap;
use serde::{Deserialize, Serialize};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

use crate::clean::{is_excluded_from_cleaning, is_string_error_token, normalize_col_name, parse_custom_sentinels};
use crate::table::{
    build_categorical_column, Column, ColumnData, DataTable, SpecLimit,
    TabulateResult, ROW_EXCLUDED, ROW_HIDDEN,
};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PptxSlide {
    pub title: String,
    pub subtitle: String,
    pub png_bytes: Vec<u8>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PreviewExcelResult {
    pub sheet_name: String,
    pub sheet_names: Vec<String>,
    pub rows: Vec<Vec<String>>,
    pub suggested_header_row: usize,
    pub detected_limits: IndexMap<String, SpecLimit>,
}

/// Strip UI-only source display prefixes (`Raw:`, `ML:`, `BM:`) from column/export headers.
pub fn strip_display_prefix(name: &str) -> &str {
    let trimmed = name.trim();
    for pref in ["Raw:", "ML:", "BM:", "raw:", "ml:", "bm:", "RAW:", "Ml:", "Bm:"] {
        if let Some(rest) = trimmed.strip_prefix(pref) {
            return rest.trim_start();
        }
    }
    trimmed
}

pub(crate) fn xml_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for ch in s.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            c if (c as u32) < 0x20 && c != '\n' && c != '\r' && c != '\t' => {}
            c => out.push(c),
        }
    }
    out
}

pub(crate) fn col_letter(idx: usize) -> String {
    let mut n = idx;
    let mut buf = Vec::new();
    loop {
        buf.push((b'A' + (n % 26) as u8) as char);
        if n < 26 {
            break;
        }
        n = n / 26 - 1;
    }
    buf.into_iter().rev().collect()
}

pub fn cell_to_string(cell: &Data) -> String {
    match cell {
        Data::Empty => String::new(),
        Data::String(s) => s.trim().to_string(),
        Data::Float(f) => {
            if f.fract() == 0.0 && f.abs() < 1e15 {
                format!("{f:.0}")
            } else {
                f.to_string()
            }
        }
        Data::Int(i) => i.to_string(),
        Data::Bool(b) => if *b { "TRUE".into() } else { "FALSE".into() },
        Data::DateTime(dt) => dt.to_string(),
        Data::DateTimeIso(s) | Data::DurationIso(s) => s.clone(),
        Data::Error(e) => format!("#{e:?}"),
    }
}

/// Convert a calamine `Range<Data>` into a dense string matrix aligned to Excel A1 `(0, 0)`.
pub fn range_to_string_matrix(range: &Range<Data>) -> Vec<Vec<String>> {
    let (r0, c0) = range
        .start()
        .map(|(r, c)| (r as usize, c as usize))
        .unwrap_or((0, 0));
    let mut rows = Vec::with_capacity(r0 + range.height());
    for _ in 0..r0 {
        rows.push(Vec::new());
    }
    for row in range.rows() {
        let mut out_row = Vec::with_capacity(c0 + row.len());
        out_row.extend(std::iter::repeat_n(String::new(), c0));
        out_row.extend(row.iter().map(cell_to_string));
        rows.push(out_row);
    }
    rows
}

fn match_prefix_words(s: &str, words: &[&str]) -> bool {
    let mut rest = s;
    for (idx, w) in words.iter().enumerate() {
        if idx > 0 {
            rest = rest.trim_start();
        }
        if let Some(after) = rest.strip_prefix(w) {
            rest = after;
        } else {
            return false;
        }
    }
    match rest.chars().next() {
        None => true,
        Some(c) => {
            !c.is_ascii_alphanumeric() || matches!(c, ' ' | '\t' | '(' | '[' | ':' | '_' | '-')
        }
    }
}

/// Matches `_LIMIT_ROW_PATTERN` from `insight_raw_reader.py`:
/// `^\s*(usl|lsl|upper\s*limit|lower\s*limit|upper\s*spec|lower\s*spec|spec\s*high|spec\s*low|spec\s*max|spec\s*min|high\s*limit|low\s*limit|nominal|target)(?:\b|[\s(\[:_-])`
pub fn classify_limit_marker(label: &str) -> Option<&'static str> {
    let low = label.trim().to_ascii_lowercase();
    if low.is_empty() {
        return None;
    }
    const PATTERNS: &[(&[&str], &str)] = &[
        (&["upper", "limit"], "usl"),
        (&["upper", "spec"], "usl"),
        (&["spec", "high"], "usl"),
        (&["spec", "max"], "usl"),
        (&["high", "limit"], "usl"),
        (&["usl"], "usl"),
        (&["lower", "limit"], "lsl"),
        (&["lower", "spec"], "lsl"),
        (&["spec", "low"], "lsl"),
        (&["spec", "min"], "lsl"),
        (&["low", "limit"], "lsl"),
        (&["lsl"], "lsl"),
        (&["nominal"], "nominal"),
        (&["target"], "nominal"),
    ];
    for &(words, kind) in PATTERNS {
        if match_prefix_words(&low, words) {
            return Some(kind);
        }
    }
    None
}

pub fn is_non_data_sn_cell(val: &str) -> bool {
    let s = val.trim();
    if s.is_empty() {
        return true;
    }
    let low = s.to_ascii_lowercase();
    if matches!(
        low.as_str(),
        "" | "na" | "n/a" | "none" | "null" | "nan" | "-" | "--" | "---" | "—"
    ) {
        return true;
    }
    if classify_limit_marker(s).is_some() {
        return true;
    }
    // Pure arrow/dash placeholder matching ^[\-=~_>]+$ (e.g. "----->")
    s.chars()
        .all(|c| matches!(c, '-' | '=' | '~' | '_' | '>'))
}

fn has_leading_zero_id(s: &str) -> bool {
    let t = s.trim();
    if t.len() > 1 && t.starts_with('0') && !t.starts_with("0.") {
        return t.bytes().all(|b| b.is_ascii_digit());
    }
    if t.len() > 2 && t.starts_with("-0") && !t.starts_with("-0.") {
        return t[1..].bytes().all(|b| b.is_ascii_digit());
    }
    false
}

fn build_column_names(header_raw: &[String], n_cols: usize) -> Vec<String> {
    let mut seen_counts: IndexMap<String, usize> = IndexMap::new();
    let mut headers = Vec::with_capacity(n_cols);
    for c in 0..n_cols {
        let base = header_raw
            .get(c)
            .map(|s| s.trim())
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .unwrap_or_else(|| format!("Unnamed: {c}"));
        if let Some(cnt) = seen_counts.get_mut(&base) {
            *cnt += 1;
            headers.push(format!("{base}.{cnt}"));
        } else {
            seen_counts.insert(base.clone(), 0);
            headers.push(base);
        }
    }
    headers
}

fn find_sn_col_indices(headers: &[String]) -> Vec<usize> {
    headers
        .iter()
        .enumerate()
        .filter_map(|(idx, h)| {
            let norm = normalize_col_name(strip_display_prefix(h));
            if matches!(
                norm.as_str(),
                "sn" | "serial" | "serialnumber" | "serialno" | "unitsn" | "unitid"
            ) {
                Some(idx)
            } else {
                None
            }
        })
        .collect()
}

fn suggest_header_row_1based(rows: &[Vec<String>]) -> usize {
    for (r_idx, row) in rows.iter().enumerate() {
        let mut joined = String::new();
        let mut exact_hit = false;
        for cell in row {
            let trimmed = cell.trim().to_ascii_lowercase();
            if matches!(
                trimmed.as_str(),
                "sn" | "serial" | "serialnumber" | "serial number"
            ) {
                exact_hit = true;
                break;
            }
            let norm: String = trimmed
                .chars()
                .filter(|c| *c != '_' && !c.is_whitespace())
                .collect();
            joined.push_str(&norm);
            joined.push(' ');
        }
        if exact_hit
            || joined.contains("serialnumber")
            || joined.contains("serialno")
            || joined.contains("unitid")
        {
            return r_idx + 1;
        }
    }
    1
}

fn scan_embedded_limits(
    raw_rows: &[Vec<String>],
    header_idx: usize,
    headers: &[String],
    sn_cols: &[usize],
) -> (IndexMap<String, SpecLimit>, Vec<usize>) {
    let n_cols = headers.len();
    let scan_end = raw_rows.len().min(header_idx + 11);
    let mut specs: IndexMap<String, SpecLimit> = IndexMap::new();
    let mut limit_rows = Vec::new();

    for (ri, row) in raw_rows
        .iter()
        .enumerate()
        .take(scan_end)
        .skip(header_idx + 1)
    {
        if !sn_cols.is_empty() {
            let has_real_sn = sn_cols.iter().any(|&si| {
                let cell = row.get(si).map(String::as_str).unwrap_or("");
                !is_non_data_sn_cell(cell)
            });
            if has_real_sn {
                continue;
            }
        }
        let kind = row.iter().find_map(|s| classify_limit_marker(s));
        let Some(kind) = kind else { continue };

        let mut parsed_hits = 0usize;
        for (ci, cell) in row.iter().enumerate() {
            if ci >= n_cols {
                break;
            }
            if let Ok(v) = cell.trim().parse::<f64>() {
                if v.is_finite() {
                    parsed_hits += 1;
                    let entry = specs.entry(headers[ci].clone()).or_default();
                    match kind {
                        "usl" => entry.usl = Some(v),
                        "lsl" => entry.lsl = Some(v),
                        "nominal" => entry.nominal = Some(v),
                        _ => {}
                    }
                }
            }
        }
        if parsed_hits > 0 || !sn_cols.is_empty() {
            limit_rows.push(ri);
        }
    }
    (specs, limit_rows)
}

fn build_table_from_rows_opts(
    raw_rows: Vec<Vec<String>>,
    table_name: &str,
    header_row: Option<usize>,
    auto_clean: bool,
    extra_sentinels: &str,
) -> Result<(DataTable, usize, usize), String> {
    if raw_rows.is_empty() {
        return Err("Empty file or sheet.".to_string());
    }
    let header_idx = match header_row {
        Some(hr) => {
            if hr < 1 || hr > raw_rows.len() {
                return Err(format!(
                    "Header row {hr} is outside the worksheet (1-{}).",
                    raw_rows.len()
                ));
            }
            hr - 1
        }
        None => 0,
    };

    let header_raw = &raw_rows[header_idx];
    let n_cols = raw_rows
        .iter()
        .skip(header_idx)
        .map(Vec::len)
        .max()
        .unwrap_or(0)
        .max(header_raw.len());
    if n_cols == 0 {
        return Err("No columns found.".to_string());
    }

    let headers = build_column_names(header_raw, n_cols);
    let sn_cols = find_sn_col_indices(&headers);
    let (specs, limit_row_indices) = scan_embedded_limits(&raw_rows, header_idx, &headers, &sn_cols);
    let detected_limits_count = specs.len();

    let mut data_rows: Vec<&Vec<String>> = Vec::with_capacity(raw_rows.len());
    for (ri, row) in raw_rows.iter().enumerate().skip(header_idx + 1) {
        if limit_row_indices.contains(&ri) {
            continue;
        }
        // Skip completely blank rows
        if row.iter().all(|s| s.trim().is_empty()) {
            continue;
        }
        // Strip non-data SN rows (e.g. "----->", "-", "N/A", blank SN) BEFORE numeric coercion
        if !sn_cols.is_empty() {
            let has_real_sn = sn_cols.iter().any(|&si| {
                let cell = row.get(si).map(String::as_str).unwrap_or("");
                !is_non_data_sn_cell(cell)
            });
            if !has_real_sn {
                continue;
            }
        }
        data_rows.push(row);
    }

    let (_, extra_strs) = if auto_clean {
        parse_custom_sentinels(extra_sentinels)
    } else {
        (Vec::new(), Vec::new())
    };
    let mut coerced_err_count = 0usize;

    let n_rows = data_rows.len();
    let mut columns = Vec::with_capacity(n_cols);
    for (ci, cname) in headers.into_iter().enumerate() {
        let excluded = is_excluded_from_cleaning(&cname);
        let mut n_nonempty = 0usize;
        let mut n_numeric = 0usize;
        let mut any_leading_zero = false;
        for row in &data_rows {
            if let Some(cell) = row.get(ci) {
                let t = cell.trim();
                if !t.is_empty() {
                    n_nonempty += 1;
                    if has_leading_zero_id(t) {
                        any_leading_zero = true;
                    }
                    if let Ok(v) = t.parse::<f64>() {
                        if v.is_finite() {
                            n_numeric += 1;
                        }
                    }
                }
            }
        }

        let is_num = !excluded
            && !any_leading_zero
            && n_nonempty > 0
            && (n_numeric as f64) / (n_nonempty as f64) >= 0.80;

        if is_num {
            let mut vals = Vec::with_capacity(n_rows);
            for row in &data_rows {
                let raw = row.get(ci).map(|s| s.trim()).unwrap_or("");
                if raw.is_empty() {
                    vals.push(f64::NAN);
                    continue;
                }
                match raw.parse::<f64>() {
                    Ok(fv) if fv.is_finite() => vals.push(fv),
                    Ok(_) => {
                        if auto_clean {
                            coerced_err_count += 1;
                        }
                        vals.push(f64::NAN);
                    }
                    Err(_) => {
                        if auto_clean && is_string_error_token(raw, &extra_strs) {
                            coerced_err_count += 1;
                        }
                        vals.push(f64::NAN);
                    }
                }
            }
            columns.push(Column {
                name: cname,
                data: ColumnData::Numeric(Arc::new(vals)),
                row_map: None,
                modeling_type: None,
            });
        } else {
            let strs: Vec<String> = data_rows
                .iter()
                .map(|r| r.get(ci).cloned().unwrap_or_default())
                .collect();
            columns.push(build_categorical_column(cname, strs));
        }
    }

    let mut table = DataTable {
        name: table_name.to_string(),
        columns,
        row_count: n_rows,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs,
        row_state: vec![0u8; n_rows],
    };

    let cleaned_count = if auto_clean {
        let rep = table.clean_sentinels(extra_sentinels);
        rep.total_cleaned + coerced_err_count
    } else {
        0
    };

    Ok((table, cleaned_count, detected_limits_count))
}

pub fn list_excel_sheets(bytes: &[u8]) -> Result<Vec<String>, String> {
    let wb = open_workbook_auto_from_rs(Cursor::new(bytes))
        .map_err(|e| format!("Failed to open Excel workbook: {e}"))?;
    Ok(wb.sheet_names().to_vec())
}

pub fn preview_excel_rows(
    bytes: &[u8],
    sheet_name: Option<&str>,
    max_rows: usize,
    max_cols: usize,
) -> Result<PreviewExcelResult, String> {
    let mut wb = open_workbook_auto_from_rs(Cursor::new(bytes))
        .map_err(|e| format!("Failed to open Excel workbook: {e}"))?;
    let sheet_names = wb.sheet_names().to_vec();
    if sheet_names.is_empty() {
        return Err("Excel workbook contains no sheets.".to_string());
    }
    let target = sheet_name
        .filter(|s| !s.is_empty() && sheet_names.iter().any(|n| n == s))
        .unwrap_or(&sheet_names[0])
        .to_string();
    let range = wb
        .worksheet_range(&target)
        .map_err(|e| format!("Failed to read sheet '{target}': {e}"))?;
    let all_rows = range_to_string_matrix(&range);
    let r_lim = max_rows.max(1);
    let c_lim = max_cols.max(1);
    let rows: Vec<Vec<String>> = all_rows
        .iter()
        .take(r_lim)
        .map(|r| r.iter().take(c_lim).cloned().collect())
        .collect();
    let suggested_header_row = suggest_header_row_1based(&rows);
    let h_idx = suggested_header_row.saturating_sub(1);
    let detected_limits = if h_idx < all_rows.len() {
        let n_cols = all_rows
            .iter()
            .skip(h_idx)
            .take(12)
            .map(Vec::len)
            .max()
            .unwrap_or(0);
        let headers = build_column_names(&all_rows[h_idx], n_cols);
        let sn_cols = find_sn_col_indices(&headers);
        scan_embedded_limits(&all_rows, h_idx, &headers, &sn_cols).0
    } else {
        IndexMap::new()
    };

    Ok(PreviewExcelResult {
        sheet_name: target,
        sheet_names,
        rows,
        suggested_header_row,
        detected_limits,
    })
}

pub fn parse_excel_bytes_opts(
    bytes: &[u8],
    sheet_name: Option<&str>,
    table_name: &str,
    header_row: Option<usize>,
    auto_clean: bool,
    extra_sentinels: &str,
) -> Result<(DataTable, usize, usize), String> {
    let mut wb = open_workbook_auto_from_rs(Cursor::new(bytes))
        .map_err(|e| format!("Failed to open Excel workbook: {e}"))?;
    let sheets = wb.sheet_names().to_vec();
    if sheets.is_empty() {
        return Err("Excel workbook contains no sheets.".to_string());
    }
    let target = sheet_name
        .filter(|s| !s.is_empty() && sheets.iter().any(|n| n == s))
        .unwrap_or(&sheets[0])
        .to_string();
    let range = wb
        .worksheet_range(&target)
        .map_err(|e| format!("Failed to read sheet '{target}': {e}"))?;
    let raw_rows = range_to_string_matrix(&range);
    let label = if table_name.trim().is_empty() {
        target
    } else {
        format!("{table_name} · {target}")
    };
    build_table_from_rows_opts(raw_rows, &label, header_row, auto_clean, extra_sentinels)
}

pub fn parse_excel_bytes(
    bytes: &[u8],
    sheet_name: Option<&str>,
    table_name: &str,
) -> Result<DataTable, String> {
    parse_excel_bytes_opts(bytes, sheet_name, table_name, None, false, "").map(|(t, _, _)| t)
}

pub fn parse_delimited_bytes_opts(
    bytes: &[u8],
    delimiter: Option<u8>,
    table_name: &str,
    header_row: Option<usize>,
    auto_clean: bool,
    extra_sentinels: &str,
) -> Result<(DataTable, usize, usize), String> {
    let slice = if bytes.starts_with(&[0xEF, 0xBB, 0xBF]) {
        &bytes[3..]
    } else {
        bytes
    };
    let text = String::from_utf8_lossy(slice);
    let first_line = text.lines().next().unwrap_or("");
    let delim = delimiter.unwrap_or_else(|| {
        let tabs = first_line.matches('\t').count();
        let semis = first_line.matches(';').count();
        let commas = first_line.matches(',').count();
        if tabs > commas && tabs >= semis {
            b'\t'
        } else if semis > commas {
            b';'
        } else {
            b','
        }
    }) as char;

    let mut rows: Vec<Vec<String>> = Vec::new();
    let mut cur_row: Vec<String> = Vec::new();
    let mut cur_field = String::new();
    let mut in_quotes = false;
    let mut chars = text.chars().peekable();

    while let Some(ch) = chars.next() {
        if in_quotes {
            if ch == '"' {
                if chars.peek() == Some(&'"') {
                    cur_field.push('"');
                    chars.next();
                } else {
                    in_quotes = false;
                }
            } else {
                cur_field.push(ch);
            }
        } else if ch == '"' && cur_field.is_empty() {
            in_quotes = true;
        } else if ch == delim {
            cur_row.push(std::mem::take(&mut cur_field));
        } else if ch == '\n' {
            cur_row.push(std::mem::take(&mut cur_field));
            rows.push(std::mem::take(&mut cur_row));
        } else if ch == '\r' {
            continue;
        } else {
            cur_field.push(ch);
        }
    }
    if !cur_field.is_empty() || !cur_row.is_empty() {
        cur_row.push(cur_field);
        rows.push(cur_row);
    }

    build_table_from_rows_opts(rows, table_name, header_row, auto_clean, extra_sentinels)
}

pub fn parse_delimited_bytes(
    bytes: &[u8],
    delimiter: Option<u8>,
    table_name: &str,
) -> Result<DataTable, String> {
    parse_delimited_bytes_opts(bytes, delimiter, table_name, None, false, "").map(|(t, _, _)| t)
}

/// Deterministic xorshift64 PRNG so no extra `rand` crate is pulled into WASM.
struct XorShift64(u64);
impl XorShift64 {
    fn next_u64(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }
    fn next_f64(&mut self) -> f64 {
        ((self.next_u64() >> 11) as f64) / ((1u64 << 53) as f64)
    }
    fn normal(&mut self) -> f64 {
        let u1 = self.next_f64().max(1e-12);
        let u2 = self.next_f64();
        (-2.0 * u1.ln()).sqrt() * (2.0 * std::f64::consts::PI * u2).cos()
    }
}

/// Generates a realistic metrology demo dataset with specs, ~2% OOS, ~0.2% sentinels, and ~5% duplicate SNs.
pub fn generate_demo_table(n_rows: usize) -> DataTable {
    let n = n_rows.clamp(10, 600_000);
    let mut rng = XorShift64(0x5EED_CAFE_1234_5678);

    let vendors = ["Vendor A", "Vendor B", "Vendor C"];
    let lots = ["Lot-01", "Lot-02", "Lot-03", "Lot-04"];
    let stations = ["ST-1", "ST-2", "ST-3"];
    let cavities = ["C1", "C2", "C3", "C4"];

    let mut sn_codes = Vec::with_capacity(n);
    let mut sn_dict: Vec<String> = Vec::with_capacity(n);
    let mut v_codes = Vec::with_capacity(n);
    let mut l_codes = Vec::with_capacity(n);
    let mut s_codes = Vec::with_capacity(n);
    let mut c_codes = Vec::with_capacity(n);
    let mut st_codes = Vec::with_capacity(n);

    let metric_specs: [(&str, f64, f64, f64, f64); 6] = [
        ("Dim_A", 9.80, 10.00, 10.20, 0.065),
        ("Dim_B", 4.85, 5.00, 5.15, 0.050),
        ("Dim_C", 1.90, 2.00, 2.10, 0.032),
        ("Gap_1", 0.05, 0.15, 0.25, 0.030),
        ("Gap_2", 0.05, 0.18, 0.30, 0.036),
        ("Flatness", 0.00, 0.04, 0.12, 0.025),
    ];
    let mut metrics: Vec<Vec<f64>> = vec![Vec::with_capacity(n); metric_specs.len()];

    for i in 0..n {
        // ~5% duplicate retest SNs
        if i > 20 && rng.next_f64() < 0.05 {
            let prev = (rng.next_u64() as usize) % sn_dict.len();
            sn_codes.push(prev as i32);
        } else {
            let id = sn_dict.len() as i32;
            sn_dict.push(format!("SN{:06}", sn_dict.len() + 1));
            sn_codes.push(id);
        }
        let vi = (rng.next_u64() as usize) % vendors.len();
        let li = (rng.next_u64() as usize) % lots.len();
        let si = (rng.next_u64() as usize) % stations.len();
        let ci = (rng.next_u64() as usize) % cavities.len();
        v_codes.push(vi as i32);
        l_codes.push(li as i32);
        s_codes.push(si as i32);
        c_codes.push(ci as i32);

        let vendor_shift = match vi {
            0 => -0.015,
            1 => 0.0,
            _ => 0.028,
        };
        let mut any_oos = false;
        for (mi, &(_, lsl, nom, usl, sd)) in metric_specs.iter().enumerate() {
            let mut val = nom + vendor_shift * (usl - lsl) * 2.0 + rng.normal() * sd;
            if mi == 5 {
                val = val.abs();
            }
            if rng.next_f64() < 0.002 {
                val = 99999.0; // probe sentinel for cleaning demo
            } else if val < lsl || val > usl {
                any_oos = true;
            }
            metrics[mi].push((val * 10_000.0).round() / 10_000.0);
        }
        st_codes.push(if any_oos { 1 } else { 0 });
    }

    let mut columns = vec![
        Column {
            name: "SN".into(),
            data: ColumnData::Categorical {
                dict: Arc::new(sn_dict),
                codes: Arc::new(sn_codes),
            },
            row_map: None,
            modeling_type: None,
        },
        Column {
            name: "Vendor".into(),
            data: ColumnData::Categorical {
                dict: Arc::new(vendors.iter().map(|s| (*s).to_string()).collect()),
                codes: Arc::new(v_codes),
            },
            row_map: None,
            modeling_type: None,
        },
        Column {
            name: "Lot".into(),
            data: ColumnData::Categorical {
                dict: Arc::new(lots.iter().map(|s| (*s).to_string()).collect()),
                codes: Arc::new(l_codes),
            },
            row_map: None,
            modeling_type: None,
        },
        Column {
            name: "Station".into(),
            data: ColumnData::Categorical {
                dict: Arc::new(stations.iter().map(|s| (*s).to_string()).collect()),
                codes: Arc::new(s_codes),
            },
            row_map: None,
            modeling_type: None,
        },
        Column {
            name: "Cavity".into(),
            data: ColumnData::Categorical {
                dict: Arc::new(cavities.iter().map(|s| (*s).to_string()).collect()),
                codes: Arc::new(c_codes),
            },
            row_map: None,
            modeling_type: None,
        },
        Column {
            name: "Status".into(),
            data: ColumnData::Categorical {
                dict: Arc::new(vec!["OK".into(), "NG".into()]),
                codes: Arc::new(st_codes),
            },
            row_map: None,
            modeling_type: None,
        },
    ];

    let mut specs = IndexMap::new();
    for (mi, &(mname, lsl, nom, usl, _)) in metric_specs.iter().enumerate() {
        columns.push(Column {
            name: mname.into(),
            data: ColumnData::Numeric(Arc::new(std::mem::take(&mut metrics[mi]))),
            row_map: None,
            modeling_type: None,
        });
        specs.insert(
            mname.into(),
            SpecLimit {
                lsl: Some(lsl),
                nominal: Some(nom),
                usl: Some(usl),
            },
        );
    }

    DataTable {
        name: format!("Demo_{}k", n / 1000),
        columns,
        row_count: n,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs,
        row_state: vec![0u8; n],
    }
}

fn csv_escape(s: &str) -> String {
    if s.contains([',', '"', '\n', '\r']) {
        format!("\"{}\"", s.replace('"', "\"\""))
    } else {
        s.to_string()
    }
}

pub fn export_csv_bytes(table: &DataTable, only_visible: bool) -> Vec<u8> {
    let mut out = String::new();
    let header_line: Vec<String> = table
        .columns
        .iter()
        .map(|c| csv_escape(strip_display_prefix(&c.name)))
        .collect();
    out.push_str(&header_line.join(","));
    out.push('\n');

    for r in 0..table.row_count {
        if only_visible && (table.row_state[r] & (ROW_EXCLUDED | ROW_HIDDEN) != 0) {
            continue;
        }
        let line: Vec<String> = table
            .columns
            .iter()
            .map(|c| csv_escape(&c.get_str(r)))
            .collect();
        out.push_str(&line.join(","));
        out.push('\n');
    }
    out.into_bytes()
}

fn write_xlsx_sheet_xml(
    headers: &[String],
    rows: impl Iterator<Item = Vec<String>>,
) -> String {
    let mut xml = String::from(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>"#,
    );
    xml.push_str(r#"<row r="1">"#);
    for (ci, h) in headers.iter().enumerate() {
        let cell_ref = format!("{}1", col_letter(ci));
        xml.push_str(&format!(
            r#"<c r="{cell_ref}" s="1" t="inlineStr"><is><t xml:space="preserve">{}</t></is></c>"#,
            xml_escape(h)
        ));
    }
    xml.push_str("</row>");

    for (ri, row) in rows.enumerate() {
        let rnum = ri + 2;
        xml.push_str(&format!(r#"<row r="{rnum}">"#));
        for (ci, val) in row.iter().enumerate() {
            let cell_ref = format!("{}{rnum}", col_letter(ci));
            if let Ok(fv) = val.parse::<f64>() {
                if fv.is_finite() && !val.is_empty() && !has_leading_zero_id(val) {
                    xml.push_str(&format!(r#"<c r="{cell_ref}"><v>{val}</v></c>"#));
                    continue;
                }
            }
            if !val.is_empty() {
                xml.push_str(&format!(
                    r#"<c r="{cell_ref}" t="inlineStr"><is><t xml:space="preserve">{}</t></is></c>"#,
                    xml_escape(val)
                ));
            }
        }
        xml.push_str("</row>");
    }
    xml.push_str("</sheetData></worksheet>");
    xml
}

pub fn export_xlsx_bytes(
    table: &DataTable,
    tabulate: Option<&TabulateResult>,
) -> Result<Vec<u8>, String> {
    let mut cursor = Cursor::new(Vec::new());
    let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
    let mut zw = ZipWriter::new(&mut cursor);

    let has_tab = tabulate.is_some();
    let content_types = if has_tab {
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"#
    } else {
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"#
    };

    zw.start_file("[Content_Types].xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(content_types.as_bytes()).map_err(|e| e.to_string())?;

    zw.start_file("_rels/.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"#,
    )
    .map_err(|e| e.to_string())?;

    let workbook_xml = if has_tab {
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Data" sheetId="1" r:id="rId1"/>
    <sheet name="Tabulate" sheetId="2" r:id="rId2"/>
  </sheets>
</workbook>"#
    } else {
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Data" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>"#
    };
    zw.start_file("xl/workbook.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(workbook_xml.as_bytes()).map_err(|e| e.to_string())?;

    let wb_rels = if has_tab {
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"#
    } else {
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"#
    };
    zw.start_file("xl/_rels/workbook.xml.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(wb_rels.as_bytes()).map_err(|e| e.to_string())?;

    zw.start_file("xl/styles.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>
  <fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>
</styleSheet>"#,
    )
    .map_err(|e| e.to_string())?;

    let data_headers: Vec<String> = table
        .columns
        .iter()
        .map(|c| strip_display_prefix(&c.name).to_string())
        .collect();
    let cap_rows = table.row_count.min(200_000);
    let sheet1 = write_xlsx_sheet_xml(
        &data_headers,
        (0..cap_rows).map(|r| table.columns.iter().map(|c| c.get_str(r)).collect()),
    );
    zw.start_file("xl/worksheets/sheet1.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(sheet1.as_bytes()).map_err(|e| e.to_string())?;

    if let Some(tab) = tabulate {
        let sheet2 = write_xlsx_sheet_xml(&tab.headers, tab.rows.iter().cloned());
        zw.start_file("xl/worksheets/sheet2.xml", opts).map_err(|e| e.to_string())?;
        zw.write_all(sheet2.as_bytes()).map_err(|e| e.to_string())?;
    }

    zw.finish().map_err(|e| e.to_string())?;
    Ok(cursor.into_inner())
}

/// Write a valid 16:9 widescreen (12192000 x 6858000 EMU) OOXML `.pptx` deck embedding PNG slides.
pub fn export_pptx_bytes(slides: &[PptxSlide]) -> Result<Vec<u8>, String> {
    if slides.is_empty() {
        return Err("No slides to export.".to_string());
    }
    let mut cursor = Cursor::new(Vec::new());
    let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
    let mut zw = ZipWriter::new(&mut cursor);

    let mut slide_overrides = String::new();
    let mut pres_sld_ids = String::new();
    let mut pres_rels = String::new();
    for i in 1..=slides.len() {
        slide_overrides.push_str(&format!(
            r#"  <Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>
"#
        ));
        pres_sld_ids.push_str(&format!(
            r#"    <p:sldId id="{}" r:id="rId{}"/>
"#,
            255 + i,
            i + 2
        ));
        pres_rels.push_str(&format!(
            r#"  <Relationship Id="rId{}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>
"#,
            i + 2
        ));
    }

    let content_types = format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>
{slide_overrides}</Types>"#
    );
    zw.start_file("[Content_Types].xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(content_types.as_bytes()).map_err(|e| e.to_string())?;

    zw.start_file("_rels/.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>"#,
    )
    .map_err(|e| e.to_string())?;

    let presentation_xml = format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:sldIdLst>
{pres_sld_ids}  </p:sldIdLst>
  <p:sldSz cx="12192000" cy="6858000"/>
  <p:notesSz cx="6858000" cy="9144000"/>
</p:presentation>"#
    );
    zw.start_file("ppt/presentation.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(presentation_xml.as_bytes()).map_err(|e| e.to_string())?;

    let pres_rels_xml = format!(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>
{pres_rels}</Relationships>"#
    );
    zw.start_file("ppt/_rels/presentation.xml.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(pres_rels_xml.as_bytes()).map_err(|e| e.to_string())?;

    zw.start_file("ppt/slideMasters/slideMaster1.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>
</p:sldMaster>"#,
    )
    .map_err(|e| e.to_string())?;

    zw.start_file("ppt/slideMasters/_rels/slideMaster1.xml.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>
</Relationships>"#,
    )
    .map_err(|e| e.to_string())?;

    zw.start_file("ppt/slideLayouts/slideLayout1.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" type="blank" preserve="1">
  <p:cSld name="Blank"><p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr/></p:spTree></p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sldLayout>"#,
    )
    .map_err(|e| e.to_string())?;

    zw.start_file("ppt/slideLayouts/_rels/slideLayout1.xml.rels", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>"#,
    )
    .map_err(|e| e.to_string())?;

    zw.start_file("ppt/theme/theme1.xml", opts).map_err(|e| e.to_string())?;
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office Theme">
  <a:themeElements>
    <a:clrScheme name="Office">
      <a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="1F2937"/></a:dk2><a:lt2><a:srgbClr val="F3F4F6"/></a:lt2>
      <a:accent1><a:srgbClr val="2563EB"/></a:accent1><a:accent2><a:srgbClr val="DC2626"/></a:accent2>
      <a:accent3><a:srgbClr val="16A34A"/></a:accent3><a:accent4><a:srgbClr val="D97706"/></a:accent4>
      <a:accent5><a:srgbClr val="7C3AED"/></a:accent5><a:accent6><a:srgbClr val="0891B2"/></a:accent6>
      <a:hlink><a:srgbClr val="2563EB"/></a:hlink><a:folHlink><a:srgbClr val="7C3AED"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="Office"><a:majorFont><a:latin typeface="Calibri"/></a:majorFont><a:minorFont><a:latin typeface="Calibri"/></a:minorFont></a:fontScheme>
    <a:fmtScheme name="Office"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>
  </a:themeElements>
</a:theme>"#,
    )
    .map_err(|e| e.to_string())?;

    for (idx, slide) in slides.iter().enumerate() {
        let i = idx + 1;
        zw.start_file(format!("ppt/media/image{i}.png"), opts)
            .map_err(|e| e.to_string())?;
        zw.write_all(&slide.png_bytes).map_err(|e| e.to_string())?;

        let slide_xml = format!(
            r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="457200" y="228600"/><a:ext cx="11277600" cy="457200"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="2200" b="1"><a:solidFill><a:srgbClr val="111827"/></a:solidFill></a:rPr><a:t>{}</a:t></a:r></a:p></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="Subtitle"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="457200" y="655320"/><a:ext cx="11277600" cy="274320"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1200"><a:solidFill><a:srgbClr val="4B5563"/></a:solidFill></a:rPr><a:t>{}</a:t></a:r></a:p></p:txBody>
      </p:sp>
      <p:pic>
        <p:nvPicPr><p:cNvPr id="4" name="Chart"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>
        <p:blipFill><a:blip r:embed="rId2"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
        <p:spPr><a:xfrm><a:off x="457200" y="1005840"/><a:ext cx="11277600" cy="5486400"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
      </p:pic>
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>"#,
            xml_escape(&slide.title),
            xml_escape(&slide.subtitle),
        );
        zw.start_file(format!("ppt/slides/slide{i}.xml"), opts)
            .map_err(|e| e.to_string())?;
        zw.write_all(slide_xml.as_bytes()).map_err(|e| e.to_string())?;

        let srels = format!(
            r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image{i}.png"/>
</Relationships>"#
        );
        zw.start_file(format!("ppt/slides/_rels/slide{i}.xml.rels"), opts)
            .map_err(|e| e.to_string())?;
        zw.write_all(srels.as_bytes()).map_err(|e| e.to_string())?;
    }

    zw.finish().map_err(|e| e.to_string())?;
    Ok(cursor.into_inner())
}

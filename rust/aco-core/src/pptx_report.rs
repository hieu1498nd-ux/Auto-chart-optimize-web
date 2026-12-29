//! Phase 3 — Quick Summary Report Studio (11 Fleet Metric Templates + generic 2-vendor fallback,
//! 4×4 pagination, editable 1920×1080 OOXML `.pptx` with native `<a:tbl>` tables) and
//! Quick Graph / Classic Mode diagnostics (strict selected-only `auto_spec`, Fail SN, Vendor Commonality).
//! Zero new crates; pure Rust string/byte matchers; `#![forbid(unsafe_code)]`.

use std::collections::{HashMap, HashSet};
use std::io::{Cursor, Write};
use std::sync::Arc;

use indexmap::IndexMap;
use serde::{Deserialize, Serialize};
use zip::write::SimpleFileOptions;
use zip::{CompressionMethod, ZipWriter};

use crate::clean::is_excluded_from_cleaning;
use crate::io::{strip_display_prefix, xml_escape};
use crate::stats::{cpk_stats, mean_f64, var_two_pass};
use crate::table::{
    build_categorical_column, ChartMeta, ChartRequest, ChartZones, Column, ColumnData, DataTable,
    HeaderCell, LineOptions, ModelingType, SpecLimit, ROW_EXCLUDED, ROW_HIDDEN,
};

// ── Constants & 11 Standard Fleet Metric Templates ───────────────────────────

const EMU_PER_PX: i64 = 6350; // 1920*6350 = 12192000, 1080*6350 = 6858000

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MetricTemplate {
    pub key: String,
    pub pattern: String,
    pub group_x: String,
    pub group_y: String,
    #[serde(default)]
    pub group_y_fallbacks: Vec<String>,
}

pub fn default_metric_templates() -> Vec<MetricTemplate> {
    let specs: &[(&str, &str, &str, &str, &[&str])] = &[
        ("20(BC2TC GAP)", r"^20[A-Z]{2}$", "Top Case VEndor", "Bottom Case VEndor", &[]),
        ("21(BC2TC OFFSET)", r"^(?:21[A-Z]{2}|221[A-Z])$", "Top Case VEndor", "Bottom Case VEndor", &[]),
        (
            "2.1(AJ2TC GAP)",
            r"^2[.,]1[A-Z]$",
            "Top Case VEndor",
            "IO Vendor",
            &["AudioJack Board VEndor", "Housing VEndor"],
        ),
        (
            "2.2(AJ2TC OFFSET)",
            r"^2[.,]2[A-Z]$",
            "Top Case VEndor",
            "IO Vendor",
            &["AudioJack Board VEndor", "Housing VEndor"],
        ),
        (
            "3.1(USB2TC GAP)",
            r"^3[.,]1[A-Z]$",
            "Top Case VEndor",
            "IO Vendor",
            &["USBC Flex VEndor", "Housing VEndor"],
        ),
        (
            "4.1(USB2TC GAP)",
            r"^4[.,]1[A-Z]$",
            "Top Case VEndor",
            "IO Vendor",
            &["USBC Flex VEndor", "Housing VEndor"],
        ),
        (
            "3.2&4.2Offset",
            r"^(?:3[.,]2|4[.,]2)[A-Z]$",
            "Top Case VEndor",
            "IO Vendor",
            &["USBC Flex VEndor", "Housing VEndor"],
        ),
        ("10(DH2TC GAP)", r"^10[A-Z]{2}$", "Top Case VEndor", "Housing VEndor", &[]),
        ("11(DH2TC OFFSET)", r"^11[A-Z]{2}$", "Top Case VEndor", "Housing VEndor", &[]),
        ("30(TP2TC GAP)", r"^30[A-Z]{2}$", "Top Case VEndor", "TrackPad VEndor", &[]),
        ("31(TP2TC offset)", r"^31[A-Z]{2}$", "Top Case VEndor", "TrackPad VEndor", &[]),
    ];
    specs
        .iter()
        .map(|&(k, p, gx, gy, fbs)| MetricTemplate {
            key: k.to_string(),
            pattern: p.to_string(),
            group_x: gx.to_string(),
            group_y: gy.to_string(),
            group_y_fallbacks: fbs.iter().map(|s| (*s).to_string()).collect(),
        })
        .collect()
}

// ── Pure-Rust Template & Pattern Matchers (zero regex crate) ─────────────────

#[inline]
fn clean_col_name(raw: &str) -> String {
    strip_display_prefix(raw)
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

#[inline]
fn norm_token(s: &str) -> String {
    clean_col_name(s)
        .to_ascii_lowercase()
        .chars()
        .filter(|c| c.is_ascii_alphanumeric())
        .collect()
}

fn match_digits_alpha2(s: &str, pref: &str) -> bool {
    if let Some(rest) = s.strip_prefix(pref) {
        let b = rest.as_bytes();
        b.len() == 2 && b[0].is_ascii_alphabetic() && b[1].is_ascii_alphabetic()
    } else {
        false
    }
}

fn match_dot_comma_alpha1(s: &str, a: u8, b: u8) -> bool {
    let bytes = s.as_bytes();
    bytes.len() == 4
        && bytes[0] == a
        && (bytes[1] == b'.' || bytes[1] == b',')
        && bytes[2] == b
        && bytes[3].is_ascii_alphabetic()
}

fn match_builtin_pattern(col: &str, template_key: &str) -> bool {
    let s = clean_col_name(col);
    match template_key {
        "20(BC2TC GAP)" => match_digits_alpha2(&s, "20"),
        "21(BC2TC OFFSET)" => {
            match_digits_alpha2(&s, "21")
                || s.strip_prefix("221")
                    .is_some_and(|r| r.len() == 1 && r.as_bytes()[0].is_ascii_alphabetic())
        }
        "2.1(AJ2TC GAP)" => match_dot_comma_alpha1(&s, b'2', b'1'),
        "2.2(AJ2TC OFFSET)" => match_dot_comma_alpha1(&s, b'2', b'2'),
        "3.1(USB2TC GAP)" => match_dot_comma_alpha1(&s, b'3', b'1'),
        "4.1(USB2TC GAP)" => match_dot_comma_alpha1(&s, b'4', b'1'),
        "3.2&4.2Offset" => {
            match_dot_comma_alpha1(&s, b'3', b'2') || match_dot_comma_alpha1(&s, b'4', b'2')
        }
        "10(DH2TC GAP)" => match_digits_alpha2(&s, "10"),
        "11(DH2TC OFFSET)" => match_digits_alpha2(&s, "11"),
        "30(TP2TC GAP)" => match_digits_alpha2(&s, "30"),
        "31(TP2TC offset)" => match_digits_alpha2(&s, "31"),
        _ => false,
    }
}

/// Lightweight pure-Rust regex-subset / wildcard matcher for user `custom_templates`.
/// Supports: exact, `^`/`$` anchors, `(?:a|b)` alternation, `[A-Z]`/`[0-9]`/`[.,]` classes,
/// `{n}` repeats, `.*`, and wildcard `*` / prefix matching.
fn matches_custom_pattern(col: &str, pat: &str) -> bool {
    let s = clean_col_name(col);
    let p = pat.trim();
    if p.is_empty() {
        return false;
    }
    let su = s.to_ascii_uppercase();
    let pu = p.to_ascii_uppercase();

    // Check alternation inside ^(?:...|...)$
    if let Some(inner) = pu.strip_prefix("^(?:").and_then(|r| r.strip_suffix(")$")) {
        return inner.split('|').any(|branch| match_simple_anchored(&su, branch));
    }
    if let Some(inner) = pu.strip_prefix('^').and_then(|r| r.strip_suffix('$')) {
        return match_simple_anchored(&su, inner);
    }
    if let Some(rest) = pu.strip_prefix('^') {
        return match_simple_prefix(&su, rest);
    }
    if pu.contains('*') && !pu.contains(".*") && !pu.contains('[') {
        return match_wildcard(&su, &pu);
    }
    if pu.contains('[') || pu.contains(".*") || pu.contains('{') {
        return match_simple_anchored(&su, &pu) || match_simple_prefix(&su, &pu);
    }
    su.contains(&pu)
}

fn match_wildcard(s: &str, p: &str) -> bool {
    let parts: Vec<&str> = p.split('*').collect();
    let mut pos = 0usize;
    for (idx, part) in parts.iter().enumerate() {
        if part.is_empty() {
            continue;
        }
        if idx == 0 && !p.starts_with('*') {
            if !s.starts_with(part) {
                return false;
            }
            pos = part.len();
        } else if idx + 1 == parts.len() && !p.ends_with('*') {
            return s[pos..].ends_with(part);
        } else if let Some(found) = s[pos..].find(part) {
            pos += found + part.len();
        } else {
            return false;
        }
    }
    true
}

fn match_simple_anchored(s: &str, pat: &str) -> bool {
    match_simple_at(s.as_bytes(), 0, pat.as_bytes(), 0, true)
}

fn match_simple_prefix(s: &str, pat: &str) -> bool {
    match_simple_at(s.as_bytes(), 0, pat.as_bytes(), 0, false)
}

fn match_char_class(ch: u8, cls: &[u8]) -> bool {
    let mut i = 0usize;
    while i < cls.len() {
        if i + 2 < cls.len() && cls[i + 1] == b'-' {
            if ch >= cls[i] && ch <= cls[i + 2] {
                return true;
            }
            i += 3;
        } else {
            if ch == cls[i] {
                return true;
            }
            i += 1;
        }
    }
    false
}

fn match_simple_at(s: &[u8], si: usize, p: &[u8], pi: usize, anchor_end: bool) -> bool {
    if pi >= p.len() {
        return !anchor_end || si == s.len();
    }
    if p[pi] == b'.' && pi + 1 < p.len() && p[pi + 1] == b'*' {
        for next_si in si..=s.len() {
            if match_simple_at(s, next_si, p, pi + 2, anchor_end) {
                return true;
            }
        }
        return false;
    }
    if p[pi] == b'[' {
        if let Some(close_rel) = p[pi + 1..].iter().position(|&b| b == b']') {
            let cls = &p[pi + 1..pi + 1 + close_rel];
            let after_cls = pi + 1 + close_rel + 1;
            let (rep, next_pi) = parse_brace_repeat(p, after_cls);
            if si + rep > s.len() {
                return false;
            }
            for k in 0..rep {
                if !match_char_class(s[si + k], cls) {
                    return false;
                }
            }
            return match_simple_at(s, si + rep, p, next_pi, anchor_end);
        }
    }
    if p[pi] == b'\\' && pi + 1 < p.len() {
        return si < s.len()
            && s[si] == p[pi + 1]
            && match_simple_at(s, si + 1, p, pi + 2, anchor_end);
    }
    if p[pi] == b'.' {
        return si < s.len() && match_simple_at(s, si + 1, p, pi + 1, anchor_end);
    }
    let (rep, next_pi) = parse_brace_repeat(p, pi + 1);
    if si + rep > s.len() {
        return false;
    }
    for k in 0..rep {
        if s[si + k] != p[pi] {
            return false;
        }
    }
    match_simple_at(s, si + rep, p, next_pi, anchor_end)
}

fn parse_brace_repeat(p: &[u8], pi: usize) -> (usize, usize) {
    if pi < p.len() && p[pi] == b'{' {
        if let Some(close_rel) = p[pi + 1..].iter().position(|&b| b == b'}') {
            if let Ok(s) = std::str::from_utf8(&p[pi + 1..pi + 1 + close_rel]) {
                if let Ok(n) = s.parse::<usize>() {
                    return (n, pi + 1 + close_rel + 1);
                }
            }
        }
    }
    (1, pi)
}

fn extract_numeric_prefix(col: &str) -> Option<String> {
    let s = clean_col_name(col);
    let b = s.as_bytes();
    if b.is_empty() || !b[0].is_ascii_digit() {
        return None;
    }
    let mut i = 0usize;
    while i < b.len() && b[i].is_ascii_digit() {
        i += 1;
    }
    if i + 1 < b.len() && (b[i] == b'.' || b[i] == b',') && b[i + 1].is_ascii_digit() {
        i += 1;
        while i < b.len() && b[i].is_ascii_digit() {
            i += 1;
        }
    }
    // Must be followed by letters (e.g. 12AA) or '(' (e.g. 12(VW2TC GAP)) to avoid pure integers
    if i < b.len() && (b[i].is_ascii_alphabetic() || b[i] == b'(' || b[i] == b' ') {
        Some(s[..i].to_string())
    } else {
        None
    }
}

fn extract_paren_suffix(col: &str, pref: &str) -> Option<String> {
    let s = clean_col_name(col);
    let rest = s.strip_prefix(pref)?.trim_start();
    if rest.starts_with('(') {
        let end = rest.find(')')?;
        let inner = rest[1..end].trim();
        if !inner.is_empty() {
            return Some(format!("{pref}({inner})"));
        }
    }
    None
}

fn trailing_paren_text(col: &str) -> Option<String> {
    let s = clean_col_name(col);
    let trimmed = s.trim_end();
    if trimmed.ends_with(')') {
        let open = trimmed.rfind('(')?;
        let inner = trimmed[open + 1..trimmed.len() - 1].trim();
        if !inner.is_empty() {
            return Some(inner.to_string());
        }
    }
    None
}

fn sorted_levels(vals: impl IntoIterator<Item = String>) -> Vec<String> {
    let mut seen: HashSet<String> = HashSet::new();
    let mut uniq = Vec::new();
    for v in vals {
        let key = if v.trim().is_empty() {
            "(Missing)".to_string()
        } else {
            v
        };
        if seen.insert(key.clone()) {
            uniq.push(key);
        }
    }
    uniq.sort_by(|a, b| {
        let am = a == "(Missing)";
        let bm = b == "(Missing)";
        am.cmp(&bm)
            .then_with(|| a.to_ascii_lowercase().cmp(&b.to_ascii_lowercase()))
            .then_with(|| a.cmp(b))
    });
    uniq
}

fn is_vendor_col(name: &str) -> bool {
    let low = clean_col_name(name).to_ascii_lowercase();
    low.contains("vendor") || low.contains("supplier") || low.contains("maker")
}

fn is_meta_or_status_col(name: &str) -> bool {
    if is_excluded_from_cleaning(name) || is_vendor_col(name) {
        return true;
    }
    let low = clean_col_name(name).to_ascii_lowercase();
    matches!(
        low.as_str(),
        "status" | "result" | "passfail" | "judgment" | "judgement" | "config" | "configs"
            | "lot" | "station" | "cavity" | "notes" | "note" | "remark" | "date" | "time"
    ) || low.contains("status")
        || low.contains("timestamp")
}

fn short_vendor_label(col_name: &str) -> String {
    let s = clean_col_name(col_name);
    let low = s.to_ascii_lowercase();
    if low.contains("top case") {
        "TC vendor".into()
    } else if low.contains("bottom case") {
        "BC vendor".into()
    } else if low.contains("housing") {
        "HSG vendor".into()
    } else if low.contains("trackpad") {
        "TP vendor".into()
    } else if low.contains("audiojack") || low.contains("audio jack") {
        "AJ vendor".into()
    } else if low.contains("usbc") || low.contains("usb") {
        "USB vendor".into()
    } else if low.contains("io ") || low == "iovendor" {
        "IO vendor".into()
    } else {
        s
    }
}

fn find_col_fuzzy<'a>(table: &'a DataTable, target: &str) -> Option<&'a Column> {
    let nt = norm_token(target);
    if nt.is_empty() {
        return None;
    }
    table
        .columns
        .iter()
        .find(|c| norm_token(&c.name) == nt)
        .or_else(|| {
            table
                .columns
                .iter()
                .find(|c| norm_token(&c.name).contains(&nt) || nt.contains(&norm_token(&c.name)))
        })
}

fn resolve_vendor_pair(
    table: &DataTable,
    vendor_cols: &[String],
    tpl: Option<&MetricTemplate>,
) -> (Option<String>, Option<String>) {
    let mut gx: Option<String> = None;
    let mut gy: Option<String> = None;
    if let Some(t) = tpl {
        gx = find_col_fuzzy(table, &t.group_x).map(|c| c.name.clone());
        gy = find_col_fuzzy(table, &t.group_y).map(|c| c.name.clone());
        if gy.is_none() {
            for fb in &t.group_y_fallbacks {
                if let Some(found) = find_col_fuzzy(table, fb) {
                    if gx.as_deref() != Some(found.name.as_str()) {
                        gy = Some(found.name.clone());
                        break;
                    }
                }
            }
        }
    }
    // Always inherit primary 2-vendor pair when missing so generic groups never silently drop to 1 factor
    if gx.is_none() {
        if let Some(tc) = vendor_cols.iter().find(|v| v.to_ascii_lowercase().contains("top case")) {
            gx = Some(tc.clone());
        } else {
            gx = vendor_cols.first().cloned();
        }
    }
    if gy.is_none() || gy == gx {
        gy = vendor_cols
            .iter()
            .find(|v| Some(v.as_str()) != gx.as_deref())
            .cloned();
    }
    // Fallback to categorical non-SN/non-status cols if fewer than 2 vendor columns exist
    if gx.is_none() || gy.is_none() {
        let cat_fallbacks: Vec<String> = table
            .columns
            .iter()
            .filter(|c| !c.is_numeric() && !is_excluded_from_cleaning(&c.name) && !is_meta_or_status_col(&c.name))
            .map(|c| c.name.clone())
            .collect();
        if gx.is_none() {
            gx = cat_fallbacks.first().cloned();
        }
        if gy.is_none() || gy == gx {
            gy = cat_fallbacks
                .iter()
                .find(|v| Some(v.as_str()) != gx.as_deref())
                .cloned();
        }
    }
    (gx, gy)
}

fn find_sn_col<'a>(table: &'a DataTable, requested: Option<&str>) -> Option<&'a Column> {
    if let Some(r) = requested.filter(|s| !s.trim().is_empty()) {
        if let Some(c) = table.col(r) {
            return Some(c);
        }
    }
    table.columns.iter().find(|c| {
        let nt = norm_token(&c.name);
        matches!(nt.as_str(), "sn" | "serialnumber" | "serialno" | "serial" | "unitid" | "unitsn")
            || nt.contains("serialnumber")
            || nt.ends_with("sn")
    })
}

fn lookup_col_spec(table: &DataTable, col_name: &str, single_override: Option<&SpecLimit>) -> Option<SpecLimit> {
    if let Some(ov) = single_override {
        if ov.lsl.is_some() || ov.nominal.is_some() || ov.usl.is_some() {
            return Some(ov.clone());
        }
    }
    table
        .specs
        .get(col_name)
        .or_else(|| table.specs.get(strip_display_prefix(col_name)))
        .cloned()
}

fn active_row_indices(table: &DataTable) -> Vec<usize> {
    (0..table.row_count)
        .filter(|&r| table.row_state[r] & (ROW_EXCLUDED | ROW_HIDDEN) == 0)
        .collect()
}

fn compute_unit_pass_fail(
    table: &DataTable,
    rows: &[usize],
    columns: &[String],
    sn_col: Option<&Column>,
    single_override: Option<&SpecLimit>,
) -> (usize, usize, f64) {
    let col_refs: Vec<(&Column, Option<SpecLimit>)> = columns
        .iter()
        .filter_map(|n| table.col(n).map(|c| (c, lookup_col_spec(table, n, single_override))))
        .collect();
    let mut unit_fail: IndexMap<String, bool> = IndexMap::new();
    for (idx_pos, &r) in rows.iter().enumerate() {
        let uid = match sn_col {
            Some(sc) => {
                let s = sc.get_str(r);
                if s.is_empty() { format!("Row_{}", r + 1) } else { s }
            }
            None => format!("Row_{}", idx_pos + 1),
        };
        let mut any_oos = false;
        for (c, sp_opt) in &col_refs {
            if let Some(sp) = sp_opt {
                if sp.is_oos(c.get_f64(r)) {
                    any_oos = true;
                    break;
                }
            }
        }
        unit_fail
            .entry(uid)
            .and_modify(|f| *f |= any_oos)
            .or_insert(any_oos);
    }
    let total = unit_fail.len();
    let fail = unit_fail.values().filter(|&&f| f).count();
    let pct = if total > 0 { fail as f64 * 100.0 / total as f64 } else { 0.0 };
    (total, fail, pct)
}

// ── 1. detect_report_metrics ─────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DetectedMetricGroup {
    pub key: String,
    pub friendly_title: String,
    pub columns: Vec<String>,
    pub default_group_x: Option<String>,
    pub default_group_y: Option<String>,
    pub gx_levels: Vec<String>,
    pub gy_levels: Vec<String>,
    pub page_count: usize,
    pub total_units: usize,
    pub fail_units: usize,
    pub fail_rate_pct: f64,
    pub is_template: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DetectMetricsResult {
    pub metrics: Vec<DetectedMetricGroup>,
    pub vendor_columns: Vec<String>,
    pub default_templates: Vec<MetricTemplate>,
}

pub fn detect_report_metrics(
    table: &DataTable,
    custom_templates: Option<&[MetricTemplate]>,
) -> DetectMetricsResult {
    let default_tpls = default_metric_templates();
    let templates: Vec<MetricTemplate> = match custom_templates {
        Some(ct) if !ct.is_empty() => ct.to_vec(),
        _ => default_tpls.clone(),
    };
    let is_custom_list = custom_templates.is_some_and(|ct| !ct.is_empty());

    let vendor_columns: Vec<String> = table
        .columns
        .iter()
        .filter(|c| is_vendor_col(&c.name))
        .map(|c| c.name.clone())
        .collect();
    let sn_col = find_sn_col(table, None);
    let rows = active_row_indices(table);

    let numeric_cols: Vec<&Column> = table
        .columns
        .iter()
        .filter(|c| c.is_numeric() && !is_meta_or_status_col(&c.name))
        .collect();
    let all_col_names: Vec<String> = table.columns.iter().map(|c| c.name.clone()).collect();

    let mut assigned: HashSet<String> = HashSet::new();
    let mut metrics = Vec::new();

    // Pass 1: match against templates (11 built-in or user custom_templates)
    for tpl in &templates {
        let mut matched: Vec<String> = Vec::new();
        for c in &numeric_cols {
            if assigned.contains(&c.name) {
                continue;
            }
            let hit = if is_custom_list {
                match_builtin_pattern(&c.name, &tpl.key) || matches_custom_pattern(&c.name, &tpl.pattern)
            } else {
                match_builtin_pattern(&c.name, &tpl.key)
            };
            if hit {
                matched.push(c.name.clone());
            }
        }
        if matched.is_empty() {
            continue;
        }
        for m in &matched {
            assigned.insert(m.clone());
        }
        let (gx, gy) = resolve_vendor_pair(table, &vendor_columns, Some(tpl));
        let gx_levels = gx
            .as_deref()
            .and_then(|n| table.col(n))
            .map(|c| sorted_levels(rows.iter().map(|&r| c.get_str(r))))
            .unwrap_or_default();
        let gy_levels = gy
            .as_deref()
            .and_then(|n| table.col(n))
            .map(|c| sorted_levels(rows.iter().map(|&r| c.get_str(r))))
            .unwrap_or_default();
        let page_count = gx_levels.len().div_ceil(4).max(1) * gy_levels.len().div_ceil(4).max(1);
        let (total_units, fail_units, fail_rate_pct) =
            compute_unit_pass_fail(table, &rows, &matched, sn_col, None);
        metrics.push(DetectedMetricGroup {
            friendly_title: tpl.key.clone(),
            key: tpl.key.clone(),
            columns: matched,
            default_group_x: gx,
            default_group_y: gy,
            gx_levels,
            gy_levels,
            page_count,
            total_units,
            fail_units,
            fail_rate_pct,
            is_template: true,
        });
    }

    // Pass 2: generic fallback grouping remaining numeric measurement columns by numeric prefix
    let mut prefix_groups: IndexMap<String, Vec<String>> = IndexMap::new();
    for c in &numeric_cols {
        if assigned.contains(&c.name) {
            continue;
        }
        if let Some(pref) = extract_numeric_prefix(&c.name) {
            prefix_groups.entry(pref).or_default().push(c.name.clone());
            assigned.insert(c.name.clone());
        }
    }
    for (pref, cols) in prefix_groups {
        // Resolve descriptive parenthetical suffix from any column header matching '<pref>(...)'
        let mut friendly = pref.clone();
        for hdr in &all_col_names {
            if cols.contains(hdr) {
                continue;
            }
            if let Some(desc) = extract_paren_suffix(hdr, &pref) {
                friendly = desc;
                break;
            }
        }
        if friendly == pref {
            let sufs: Vec<String> = cols.iter().filter_map(|c| trailing_paren_text(c)).collect();
            if !sufs.is_empty() && sufs.len() == cols.len() {
                let first_low = sufs[0].to_ascii_lowercase();
                if sufs.iter().all(|s| s.to_ascii_lowercase() == first_low) {
                    friendly = format!("{pref}({})", sufs[0]);
                }
            }
        }
        let (gx, gy) = resolve_vendor_pair(table, &vendor_columns, None);
        let gx_levels = gx
            .as_deref()
            .and_then(|n| table.col(n))
            .map(|c| sorted_levels(rows.iter().map(|&r| c.get_str(r))))
            .unwrap_or_default();
        let gy_levels = gy
            .as_deref()
            .and_then(|n| table.col(n))
            .map(|c| sorted_levels(rows.iter().map(|&r| c.get_str(r))))
            .unwrap_or_default();
        let page_count = gx_levels.len().div_ceil(4).max(1) * gy_levels.len().div_ceil(4).max(1);
        let (total_units, fail_units, fail_rate_pct) =
            compute_unit_pass_fail(table, &rows, &cols, sn_col, None);
        metrics.push(DetectedMetricGroup {
            key: friendly.clone(),
            friendly_title: friendly,
            columns: cols,
            default_group_x: gx,
            default_group_y: gy,
            gx_levels,
            gy_levels,
            page_count,
            total_units,
            fail_units,
            fail_rate_pct,
            is_template: false,
        });
    }

    DetectMetricsResult {
        metrics,
        vendor_columns,
        default_templates: default_tpls,
    }
}

// ── Ephemeral Stacked Table Builder (zero leaked workspace tables) ───────────

fn build_ephemeral_stacked(
    table: &DataTable,
    rows: &[usize],
    columns: &[String],
    sn_col: Option<&Column>,
    gx_col: Option<&Column>,
    gy_col: Option<&Column>,
    single_override: Option<&SpecLimit>,
) -> Result<(DataTable, Vec<String>), String> {
    let valid_cols: Vec<&Column> = columns.iter().filter_map(|n| table.col(n)).collect();
    if valid_cols.is_empty() {
        return Err("Select at least one valid numeric measurement column.".to_string());
    }
    let k = valid_cols.len();
    let out_rows = rows.len() * k;

    let mut sn_vals = Vec::with_capacity(out_rows);
    let mut gx_vals = Vec::with_capacity(out_rows);
    let mut gy_vals = Vec::with_capacity(out_rows);
    let mut label_codes = Vec::with_capacity(out_rows);
    let mut data_vals = Vec::with_capacity(out_rows);
    let label_dict: Vec<String> = valid_cols.iter().map(|c| c.name.clone()).collect();

    for (ri_pos, &r) in rows.iter().enumerate() {
        let sn = match sn_col {
            Some(c) => {
                let s = c.get_str(r);
                if s.is_empty() { format!("Row_{}", r + 1) } else { s }
            }
            None => format!("Row_{}", ri_pos + 1),
        };
        let gx = match gx_col {
            Some(c) => {
                let s = c.get_str(r);
                if s.trim().is_empty() { "(Missing)".to_string() } else { s }
            }
            None => String::new(),
        };
        let gy = match gy_col {
            Some(c) => {
                let s = c.get_str(r);
                if s.trim().is_empty() { "(Missing)".to_string() } else { s }
            }
            None => String::new(),
        };
        for (li, vc) in valid_cols.iter().enumerate() {
            sn_vals.push(sn.clone());
            if gx_col.is_some() {
                gx_vals.push(gx.clone());
            }
            if gy_col.is_some() {
                gy_vals.push(gy.clone());
            }
            label_codes.push(li as i32);
            data_vals.push(vc.get_f64(r));
        }
    }

    let mut out_cols = vec![build_categorical_column("SN".to_string(), sn_vals)];
    if let Some(gc) = gx_col {
        out_cols.push(build_categorical_column(gc.name.clone(), gx_vals));
    }
    if let Some(gc) = gy_col {
        out_cols.push(build_categorical_column(gc.name.clone(), gy_vals));
    }
    out_cols.push(Column {
        name: "Label".to_string(),
        data: ColumnData::Categorical {
            dict: Arc::new(label_dict.clone()),
            codes: Arc::new(label_codes),
        },
        row_map: None,
        modeling_type: Some(ModelingType::Nominal),
    });
    out_cols.push(Column {
        name: "Data".to_string(),
        data: ColumnData::Numeric(Arc::new(data_vals)),
        row_map: None,
        modeling_type: Some(ModelingType::Continuous),
    });

    // Strict selected-only specs copied to ephemeral stacked table
    let mut specs = IndexMap::new();
    for cname in &label_dict {
        if let Some(sp) = lookup_col_spec(table, cname, single_override) {
            specs.insert(cname.clone(), sp);
        }
    }

    let eph = DataTable {
        name: "_ephemeral_report".to_string(),
        columns: out_cols,
        row_count: out_rows,
        stack_depth: 1,
        parent_id: None,
        root_id: None,
        specs,
        row_state: vec![0u8; out_rows],
    };
    Ok((eph, label_dict))
}

fn reorder_missing_last(meta: &mut ChartMeta) {
    let sort_key = |s: &str| (s == "(Missing)", s.to_ascii_lowercase(), s.to_string());
    let mut gx_order: Vec<usize> = (0..meta.group_x_labels.len()).collect();
    gx_order.sort_by(|&a, &b| sort_key(&meta.group_x_labels[a]).cmp(&sort_key(&meta.group_x_labels[b])));
    let mut gy_order: Vec<usize> = (0..meta.group_y_labels.len()).collect();
    gy_order.sort_by(|&a, &b| sort_key(&meta.group_y_labels[a]).cmp(&sort_key(&meta.group_y_labels[b])));

    let gx_remap: HashMap<usize, usize> = gx_order.iter().enumerate().map(|(ni, &oi)| (oi, ni)).collect();
    let gy_remap: HashMap<usize, usize> = gy_order.iter().enumerate().map(|(ni, &oi)| (oi, ni)).collect();

    meta.group_x_labels = gx_order.iter().map(|&i| meta.group_x_labels[i].clone()).collect();
    meta.group_y_labels = gy_order.iter().map(|&i| meta.group_y_labels[i].clone()).collect();
    for p in &mut meta.panels {
        if let Some(&nc) = gx_remap.get(&p.col_idx) {
            p.col_idx = nc;
        }
        if let Some(&nr) = gy_remap.get(&p.row_idx) {
            p.row_idx = nr;
        }
    }
    meta.panels.sort_by_key(|p| (p.row_idx, p.col_idx));
}

// ── 2. build_report_slide_data ───────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ReportTabulateData {
    pub header_rows: Vec<Vec<HeaderCell>>,
    pub rows: Vec<Vec<String>>,
    pub is_all_row: Vec<bool>,
    pub col_alignments: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ReportSlideDataMeta {
    pub failure_rate_line: String,
    pub total_units: usize,
    pub fail_units: usize,
    pub fail_rate_pct: f64,
    pub tabulate: ReportTabulateData,
    pub multiline_meta: ChartMeta,
    pub boxplot_meta: ChartMeta,
    pub multiline_bin_len: usize,
    pub boxplot_bin_len: usize,
}

#[allow(clippy::too_many_arguments)]
pub fn build_report_slide_data(
    table: &DataTable,
    _metric_key: &str,
    columns: &[String],
    group_x: Option<&str>,
    group_y: Option<&str>,
    sn_col_name: Option<&str>,
    gx_subset: Option<&[String]>,
    gy_subset: Option<&[String]>,
) -> Result<(ReportSlideDataMeta, Vec<u8>), String> {
    let base_rows = active_row_indices(table);
    let sn_col = find_sn_col(table, sn_col_name);
    let gx_col = group_x.filter(|s| !s.is_empty()).and_then(|n| table.col(n));
    let gy_col = group_y
        .filter(|s| !s.is_empty() && Some(*s) != group_x)
        .and_then(|n| table.col(n));

    let gx_keep: Option<HashSet<&str>> = gx_subset
        .filter(|s| !s.is_empty())
        .map(|s| s.iter().map(String::as_str).collect());
    let gy_keep: Option<HashSet<&str>> = gy_subset
        .filter(|s| !s.is_empty())
        .map(|s| s.iter().map(String::as_str).collect());

    let filtered_rows: Vec<usize> = base_rows
        .into_iter()
        .filter(|&r| {
            if let (Some(c), Some(ref keep)) = (gx_col, &gx_keep) {
                let raw = c.get_str(r);
                let v = if raw.trim().is_empty() { "(Missing)" } else { raw.as_str() };
                if !keep.contains(v) {
                    return false;
                }
            }
            if let (Some(c), Some(ref keep)) = (gy_col, &gy_keep) {
                let raw = c.get_str(r);
                let v = if raw.trim().is_empty() { "(Missing)" } else { raw.as_str() };
                if !keep.contains(v) {
                    return false;
                }
            }
            true
        })
        .collect();

    let (total_units, fail_units, fail_rate_pct) =
        compute_unit_pass_fail(table, &filtered_rows, columns, sn_col, None);
    let failure_rate_line = format!("{fail_units} / {total_units} units fail ({fail_rate_pct:.1}%)");

    // Build native editable summary Tabulate table (factor cols + Total/Pass/Fail/Fail Rate %/Mean/Std Dev/Cpk + All row)
    let tabulate = build_yield_tabulate(table, &filtered_rows, columns, sn_col, gx_col, gy_col);

    // Ephemeral stacked table + charts
    let (eph, _) = build_ephemeral_stacked(table, &filtered_rows, columns, sn_col, gx_col, gy_col, None)?;

    let (mut ml_meta, ml_bin) = eph.query_chart(&ChartRequest {
        zones: ChartZones {
            x: Some("Label".into()),
            y: Some("Data".into()),
            group_x: gx_col.map(|c| c.name.clone()),
            group_y: gy_col.map(|c| c.name.clone()),
            ..Default::default()
        },
        elements: vec!["Line".into()],
        filters: vec![],
        filter_combinator: "AND".into(),
        page_value: None,
        max_points: 12_000,
        show_specs: true,
        spec_override: None,
        box_options: Default::default(),
        smoother_options: Default::default(),
        line_options: LineOptions {
            summary: "Connect".into(),
            connect_through: true,
            unit_col: Some("SN".into()),
        },
        caption_options: Default::default(),
        control_options: Default::default(),
    })?;
    reorder_missing_last(&mut ml_meta);

    let (mut bp_meta, bp_bin) = eph.query_chart(&ChartRequest {
        zones: ChartZones {
            x: Some("Label".into()),
            y: Some("Data".into()),
            overlay: gy_col.map(|c| c.name.clone()),
            group_x: gx_col.map(|c| c.name.clone()),
            ..Default::default()
        },
        elements: vec!["Box Plot".into(), "Line".into(), "Smoother".into()],
        filters: vec![],
        filter_combinator: "AND".into(),
        page_value: None,
        max_points: 12_000,
        show_specs: true,
        spec_override: None,
        box_options: Default::default(),
        smoother_options: Default::default(),
        line_options: LineOptions {
            summary: "Mean".into(),
            connect_through: true,
            unit_col: None,
        },
        caption_options: Default::default(),
        control_options: Default::default(),
    })?;
    reorder_missing_last(&mut bp_meta);

    let multiline_bin_len = ml_bin.len();
    let boxplot_bin_len = bp_bin.len();
    let mut combined = Vec::with_capacity(multiline_bin_len + boxplot_bin_len);
    combined.extend_from_slice(&ml_bin);
    combined.extend_from_slice(&bp_bin);

    Ok((
        ReportSlideDataMeta {
            failure_rate_line,
            total_units,
            fail_units,
            fail_rate_pct,
            tabulate,
            multiline_meta: ml_meta,
            boxplot_meta: bp_meta,
            multiline_bin_len,
            boxplot_bin_len,
        },
        combined,
    ))
}

fn build_yield_tabulate(
    table: &DataTable,
    rows: &[usize],
    columns: &[String],
    sn_col: Option<&Column>,
    gx_col: Option<&Column>,
    gy_col: Option<&Column>,
) -> ReportTabulateData {
    let mut factor_names = Vec::new();
    if let Some(c) = gx_col {
        factor_names.push(short_vendor_label(&c.name));
    }
    if let Some(c) = gy_col {
        factor_names.push(short_vendor_label(&c.name));
    }
    if factor_names.is_empty() {
        factor_names.push("Group".to_string());
    }

    let n_factors = factor_names.len();
    let col_refs: Vec<(&Column, Option<SpecLimit>)> = columns
        .iter()
        .filter_map(|n| table.col(n).map(|c| (c, lookup_col_spec(table, n, None))))
        .collect();

    struct Bucket {
        units: IndexMap<String, bool>,
        vals: Vec<f64>,
    }
    let mut buckets: HashMap<Vec<String>, Bucket> = HashMap::new();
    let mut all_units: IndexMap<String, bool> = IndexMap::new();
    let mut all_vals = Vec::new();

    for (pos, &r) in rows.iter().enumerate() {
        let mut key = Vec::with_capacity(n_factors);
        if let Some(c) = gx_col {
            let s = c.get_str(r);
            key.push(if s.trim().is_empty() { "(Missing)".into() } else { s });
        }
        if let Some(c) = gy_col {
            let s = c.get_str(r);
            key.push(if s.trim().is_empty() { "(Missing)".into() } else { s });
        }
        if key.is_empty() {
            key.push("All".to_string());
        }
        let uid = match sn_col {
            Some(sc) => {
                let s = sc.get_str(r);
                if s.is_empty() { format!("Row_{}", r + 1) } else { s }
            }
            None => format!("Row_{}", pos + 1),
        };
        let b = buckets.entry(key).or_insert_with(|| Bucket {
            units: IndexMap::new(),
            vals: Vec::new(),
        });
        let mut row_oos = false;
        for (c, sp_opt) in &col_refs {
            let v = c.get_f64(r);
            if v.is_finite() {
                b.vals.push(v);
                all_vals.push(v);
                if let Some(sp) = sp_opt {
                    if sp.is_oos(v) {
                        row_oos = true;
                    }
                }
            }
        }
        b.units.entry(uid.clone()).and_modify(|f| *f |= row_oos).or_insert(row_oos);
        all_units.entry(uid).and_modify(|f| *f |= row_oos).or_insert(row_oos);
    }

    let mut keys: Vec<Vec<String>> = buckets.keys().cloned().collect();
    keys.sort_by(|a, b| {
        for (pa, pb) in a.iter().zip(b.iter()) {
            let ord = (pa == "(Missing)")
                .cmp(&(pb == "(Missing)"))
                .then_with(|| pa.to_ascii_lowercase().cmp(&pb.to_ascii_lowercase()))
                .then_with(|| pa.cmp(pb));
            if ord != std::cmp::Ordering::Equal {
                return ord;
            }
        }
        std::cmp::Ordering::Equal
    });

    // Uniform spec for Cpk summary if all selected columns agree
    let first_spec = col_refs.iter().find_map(|(_, sp)| sp.clone());
    let format_bucket_metrics = |units: &IndexMap<String, bool>, vals: &[f64]| -> Vec<String> {
        let tot = units.len();
        let fail = units.values().filter(|&&f| f).count();
        let pass = tot.saturating_sub(fail);
        let rate = if tot > 0 { fail as f64 * 100.0 / tot as f64 } else { 0.0 };
        let mean_s = if vals.is_empty() { String::new() } else { format!("{:.3}", mean_f64(vals)) };
        let std_s = if vals.len() > 1 {
            format!("{:.3}", var_two_pass(vals, mean_f64(vals), 1).sqrt())
        } else {
            String::new()
        };
        let cpk_s = match &first_spec {
            Some(sp) if vals.len() > 1 => {
                let c = cpk_stats(vals, sp.lsl, sp.usl).cpk;
                if c.is_finite() { format!("{c:.2}") } else { String::new() }
            }
            _ => String::new(),
        };
        vec![
            tot.to_string(),
            pass.to_string(),
            fail.to_string(),
            format!("{rate:.1}%"),
            mean_s,
            std_s,
            cpk_s,
        ]
    };

    let mut row0: Vec<HeaderCell> = factor_names
        .iter()
        .map(|f| HeaderCell { label: f.clone(), colspan: 1, rowspan: 2 })
        .collect();
    row0.push(HeaderCell { label: "Unit Yield".into(), colspan: 4, rowspan: 1 });
    row0.push(HeaderCell { label: "Summary Statistics".into(), colspan: 3, rowspan: 1 });
    let row1: Vec<HeaderCell> = ["Total", "Pass", "Fail", "Fail Rate (%)", "Mean", "Std Dev", "Cpk"]
        .into_iter()
        .map(|s| HeaderCell { label: s.into(), colspan: 1, rowspan: 1 })
        .collect();

    let mut out_rows = Vec::with_capacity(keys.len() + 1);
    let mut is_all_row = Vec::with_capacity(keys.len() + 1);
    for k in &keys {
        let b = &buckets[k];
        let mut r_vec = k.clone();
        r_vec.extend(format_bucket_metrics(&b.units, &b.vals));
        out_rows.push(r_vec);
        is_all_row.push(false);
    }
    let mut all_row = vec!["All".to_string()];
    for _ in 1..n_factors {
        all_row.push(String::new());
    }
    all_row.extend(format_bucket_metrics(&all_units, &all_vals));
    out_rows.push(all_row);
    is_all_row.push(true);

    let mut col_alignments = vec!["l".to_string(); n_factors];
    col_alignments.extend(vec!["r".to_string(); 7]);

    ReportTabulateData {
        header_rows: vec![row0, row1],
        rows: out_rows,
        is_all_row,
        col_alignments,
    }
}

// ── 3. export_summary_pptx (1920×1080 Native Editable OOXML <a:tbl>) ─────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SummarySlideMeta {
    #[serde(default = "default_slide_kind")]
    pub kind: String, // "summary" | "table_only" | "chart_only"
    #[serde(default)]
    pub project_build: String,
    #[serde(default)]
    pub metric_title: String,
    #[serde(default)]
    pub updated_by: String,
    #[serde(default)]
    pub updated_on: String,
    #[serde(default)]
    pub failure_rate_line: String,
    #[serde(default)]
    pub findings_text: String,
    #[serde(default = "default_include_table")]
    pub include_table: bool,
    #[serde(default)]
    pub tabulate: Option<ReportTabulateData>,
    #[serde(default)]
    pub multiline_offset: usize,
    #[serde(default)]
    pub multiline_len: usize,
    #[serde(default)]
    pub boxplot_offset: usize,
    #[serde(default)]
    pub boxplot_len: usize,
}

fn default_slide_kind() -> String {
    "summary".to_string()
}

fn default_include_table() -> bool {
    true
}

fn png_dimensions(bytes: &[u8]) -> Option<(u32, u32)> {
    // PNG signature (8) + IHDR len (4) + "IHDR" (4) + width (4 BE) + height (4 BE)
    if bytes.len() >= 24 && &bytes[0..8] == b"\x89PNG\r\n\x1a\n" && &bytes[12..16] == b"IHDR" {
        let w = u32::from_be_bytes([bytes[16], bytes[17], bytes[18], bytes[19]]);
        let h = u32::from_be_bytes([bytes[20], bytes[21], bytes[22], bytes[23]]);
        if w > 0 && h > 0 {
            return Some((w, h));
        }
    }
    None
}

fn aspect_fit_emu(png: &[u8], bx: i64, by: i64, bw: i64, bh: i64) -> (i64, i64, i64, i64) {
    let (off_x, off_y, w, h) = (bx * EMU_PER_PX, by * EMU_PER_PX, bw * EMU_PER_PX, bh * EMU_PER_PX);
    if let Some((pw, ph)) = png_dimensions(png) {
        let scale = (w as f64 / pw as f64).min(h as f64 / ph as f64);
        let fw = ((pw as f64) * scale).round().max(1.0) as i64;
        let fh = ((ph as f64) * scale).round().max(1.0) as i64;
        (off_x + (w - fw) / 2, off_y, fw, fh)
    } else {
        (off_x, off_y, w, h)
    }
}

fn build_ooxml_table_xml(tab: &ReportTabulateData, x_px: i64, y_px: i64, w_px: i64, h_px: i64, shape_id: u32) -> String {
    // Compute total column count from header row 0 or data row 0
    let n_cols = tab
        .header_rows
        .first()
        .map(|hr| hr.iter().map(|c| c.colspan.max(1)).sum::<usize>())
        .filter(|&n| n > 0)
        .or_else(|| tab.rows.first().map(Vec::len))
        .unwrap_or(1);

    let total_w = w_px * EMU_PER_PX;
    let total_h = h_px * EMU_PER_PX;
    let base_col_w = total_w / (n_cols as i64);
    let mut grid_xml = String::new();
    for ci in 0..n_cols {
        let cw = if ci + 1 == n_cols {
            total_w - base_col_w * (n_cols as i64 - 1)
        } else {
            base_col_w
        };
        grid_xml.push_str(&format!(r#"<a:gridCol w="{cw}"/>"#));
    }

    let n_hdr = tab.header_rows.len();
    let n_rows_total = (n_hdr + tab.rows.len()).max(1);
    let row_h = (total_h / (n_rows_total as i64)).clamp(150_000, 320_000);
    let cell_borders = r#"<a:lnL w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:srgbClr val="D0D2D6"/></a:solidFill></a:lnL><a:lnR w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:srgbClr val="D0D2D6"/></a:solidFill></a:lnR><a:lnT w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:srgbClr val="D0D2D6"/></a:solidFill></a:lnT><a:lnB w="6350" cap="flat" cmpd="sng" algn="ctr"><a:solidFill><a:srgbClr val="D0D2D6"/></a:solidFill></a:lnB>"#;

    // Track occupied (row, col) slots for merged OOXML header placeholders
    let mut occupied = vec![vec![false; n_cols]; n_hdr];
    let mut rows_xml = String::new();
    let font_sz = if n_cols > 10 { 700 } else { 850 };

    for (ri, hrow) in tab.header_rows.iter().enumerate() {
        rows_xml.push_str(&format!(r#"<a:tr h="{row_h}">"#));
        let mut cursor = 0usize;
        let mut cell_iter = hrow.iter();
        while cursor < n_cols {
            if occupied[ri][cursor] {
                rows_xml.push_str(&format!(
                    r#"<a:tc vMerge="1"><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></a:txBody><a:tcPr marL="38100" marR="38100" marT="19050" marB="19050" anchor="ctr">{cell_borders}<a:solidFill><a:srgbClr val="EBECE7"/></a:solidFill></a:tcPr></a:tc>"#
                ));
                cursor += 1;
                continue;
            }
            let Some(hc) = cell_iter.next() else {
                rows_xml.push_str(&format!(
                    r#"<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></a:txBody><a:tcPr>{cell_borders}<a:solidFill><a:srgbClr val="EBECE7"/></a:solidFill></a:tcPr></a:tc>"#
                ));
                cursor += 1;
                continue;
            };
            let cs = hc.colspan.max(1).min(n_cols - cursor);
            let rs = hc.rowspan.max(1).min(n_hdr - ri);
            for occ_row in occupied.iter_mut().take(ri + rs).skip(ri) {
                for slot in occ_row.iter_mut().take(cursor + cs).skip(cursor) {
                    *slot = true;
                }
            }
            let gs_attr = if cs > 1 { format!(r#" gridSpan="{cs}""#) } else { String::new() };
            let rs_attr = if rs > 1 { format!(r#" rowSpan="{rs}""#) } else { String::new() };
            let algn = "ctr";
            rows_xml.push_str(&format!(
                r#"<a:tc{gs_attr}{rs_attr}><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="{algn}"/><a:r><a:rPr lang="en-US" sz="{font_sz}" b="1"><a:solidFill><a:srgbClr val="1D1D1F"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>{}</a:t></a:r></a:p></a:txBody><a:tcPr marL="38100" marR="38100" marT="19050" marB="19050" anchor="ctr">{cell_borders}<a:solidFill><a:srgbClr val="EBECE7"/></a:solidFill></a:tcPr></a:tc>"#,
                xml_escape(&hc.label)
            ));
            for _ in 1..cs {
                rows_xml.push_str(&format!(
                    r#"<a:tc hMerge="1"><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr lang="en-US"/></a:p></a:txBody><a:tcPr>{cell_borders}<a:solidFill><a:srgbClr val="EBECE7"/></a:solidFill></a:tcPr></a:tc>"#
                ));
            }
            cursor += cs;
        }
        rows_xml.push_str("</a:tr>");
    }

    for (ri, rdata) in tab.rows.iter().enumerate() {
        let is_all = tab.is_all_row.get(ri).copied().unwrap_or(false);
        let fill_hex = if is_all { "F3F4F6" } else { "FFFFFF" };
        let bold_attr = if is_all { r#" b="1""# } else { "" };
        rows_xml.push_str(&format!(r#"<a:tr h="{row_h}">"#));
        for ci in 0..n_cols {
            let txt = rdata.get(ci).map(String::as_str).unwrap_or("");
            let algn = match tab.col_alignments.get(ci).map(String::as_str) {
                Some("r") | Some("right") => "r",
                Some("c") | Some("center") | Some("ctr") => "ctr",
                _ => "l",
            };
            rows_xml.push_str(&format!(
                r#"<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:pPr algn="{algn}"/><a:r><a:rPr lang="en-US" sz="{font_sz}"{bold_attr}><a:solidFill><a:srgbClr val="1D1D1F"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>{}</a:t></a:r></a:p></a:txBody><a:tcPr marL="38100" marR="38100" marT="19050" marB="19050" anchor="ctr">{cell_borders}<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill></a:tcPr></a:tc>"#,
                xml_escape(txt)
            ));
        }
        rows_xml.push_str("</a:tr>");
    }

    format!(
        r#"<p:graphicFrame>
        <p:nvGraphicFramePr><p:cNvPr id="{shape_id}" name="SummaryTable"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/></p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>
        <p:xfrm><a:off x="{}" y="{}"/><a:ext cx="{total_w}" cy="{total_h}"/></p:xfrm>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">
          <a:tbl><a:tblPr firstRow="1" bandRow="0"/><a:tblGrid>{grid_xml}</a:tblGrid>{rows_xml}</a:tbl>
        </a:graphicData></a:graphic>
      </p:graphicFrame>"#,
        x_px * EMU_PER_PX,
        y_px * EMU_PER_PX,
    )
}

fn build_header_chrome_xml(slide: &SummarySlideMeta) -> String {
    let proj = if slide.project_build.trim().is_empty() {
        "PJx PxT"
    } else {
        slide.project_build.trim()
    };
    let metric = slide.metric_title.trim();
    let by = if slide.updated_by.trim().is_empty() { "blank" } else { slide.updated_by.trim() };
    let on = if slide.updated_on.trim().is_empty() { "blank" } else { slide.updated_on.trim() };

    format!(
        r#"<p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="{}" y="{}"/><a:ext cx="{}" cy="{}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr wrap="none" lIns="0" tIns="0" rIns="0" bIns="0"/><a:lstStyle/><a:p>
          <a:r><a:rPr lang="en-US" sz="2400" b="1"><a:solidFill><a:srgbClr val="4294F7"/></a:solidFill><a:latin typeface="Helvetica Neue"/></a:rPr><a:t>{}</a:t></a:r>
          <a:r><a:rPr lang="en-US" sz="2400" b="1"><a:solidFill><a:srgbClr val="919191"/></a:solidFill><a:latin typeface="Helvetica Neue"/></a:rPr><a:t> | {}</a:t></a:r>
        </a:p></p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="Badge"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="{}" y="{}"/><a:ext cx="{}" cy="{}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:srgbClr val="DEEBFC"/></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr>
        <p:txBody><a:bodyPr anchor="ctr" lIns="{}" tIns="12700" rIns="38100" bIns="12700"/><a:lstStyle/>
          <a:p><a:pPr algn="l"><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="0"/></a:spcAft></a:pPr><a:r><a:rPr lang="en-US" sz="850"><a:solidFill><a:srgbClr val="54585E"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>Last Updated by: {}</a:t></a:r></a:p>
          <a:p><a:pPr algn="l"><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="0"/></a:spcAft></a:pPr><a:r><a:rPr lang="en-US" sz="850"><a:solidFill><a:srgbClr val="54585E"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>Last Updated on: {}</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="4" name="Divider"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="{}" y="{}"/><a:ext cx="{}" cy="{}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill><a:srgbClr val="B0B0B0"/></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr>
      </p:sp>"#,
        24 * EMU_PER_PX,
        24 * EMU_PER_PX,
        1520 * EMU_PER_PX,
        72 * EMU_PER_PX,
        xml_escape(proj),
        xml_escape(metric),
        1577 * EMU_PER_PX,
        30 * EMU_PER_PX,
        317 * EMU_PER_PX,
        55 * EMU_PER_PX,
        8 * EMU_PER_PX,
        xml_escape(by),
        xml_escape(on),
        40 * EMU_PER_PX,
        108 * EMU_PER_PX,
        1840 * EMU_PER_PX,
        2 * EMU_PER_PX,
    )
}

fn build_pic_xml(shape_id: u32, name: &str, rel_id: &str, png: &[u8], rect: (i64, i64, i64, i64)) -> String {
    let (x, y, w, h) = rect;
    let (ox, oy, fw, fh) = aspect_fit_emu(png, x, y, w, h);
    format!(
        r#"<p:pic>
        <p:nvPicPr><p:cNvPr id="{shape_id}" name="{name}"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr>
        <p:blipFill><a:blip r:embed="{rel_id}"/><a:stretch><a:fillRect/></a:stretch></p:blipFill>
        <p:spPr><a:xfrm><a:off x="{ox}" y="{oy}"/><a:ext cx="{fw}" cy="{fh}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
      </p:pic>"#
    )
}

pub fn export_summary_pptx(slides: &[SummarySlideMeta], bin: &[u8]) -> Result<Vec<u8>, String> {
    if slides.is_empty() {
        return Err("No report slides to export.".to_string());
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
      <a:accent1><a:srgbClr val="4294F7"/></a:accent1><a:accent2><a:srgbClr val="C8372D"/></a:accent2>
      <a:accent3><a:srgbClr val="2E8B57"/></a:accent3><a:accent4><a:srgbClr val="D97706"/></a:accent4>
      <a:accent5><a:srgbClr val="7C3AED"/></a:accent5><a:accent6><a:srgbClr val="0891B2"/></a:accent6>
      <a:hlink><a:srgbClr val="4294F7"/></a:hlink><a:folHlink><a:srgbClr val="7C3AED"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="Office"><a:majorFont><a:latin typeface="Helvetica Neue"/></a:majorFont><a:minorFont><a:latin typeface="Helvetica"/></a:minorFont></a:fontScheme>
    <a:fmtScheme name="Office"><a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst><a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst><a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst><a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst></a:fmtScheme>
  </a:themeElements>
</a:theme>"#,
    )
    .map_err(|e| e.to_string())?;

    let mut media_seq = 0usize;
    for (idx, slide) in slides.iter().enumerate() {
        let snum = idx + 1;
        let kind = slide.kind.trim().to_ascii_lowercase();
        let mut body = build_header_chrome_xml(slide);
        let mut rels_extra = String::new();
        let mut next_rid = 2usize;

        let ml_slice = if slide.multiline_len > 0 {
            let end = slide
                .multiline_offset
                .checked_add(slide.multiline_len)
                .ok_or_else(|| "multiline PNG offset overflow".to_string())?;
            if end > bin.len() {
                return Err("multiline PNG slice out of bounds".to_string());
            }
            Some(&bin[slide.multiline_offset..end])
        } else {
            None
        };
        let bp_slice = if slide.boxplot_len > 0 {
            let end = slide
                .boxplot_offset
                .checked_add(slide.boxplot_len)
                .ok_or_else(|| "boxplot PNG offset overflow".to_string())?;
            if end > bin.len() {
                return Err("boxplot PNG slice out of bounds".to_string());
            }
            Some(&bin[slide.boxplot_offset..end])
        } else {
            None
        };

        if kind == "table_only" {
            if let Some(ref tab) = slide.tabulate {
                body.push_str(&build_ooxml_table_xml(tab, 40, 133, 1840, 880, 6));
            }
        } else if kind == "chart_only" {
            if let Some(ml) = ml_slice {
                media_seq += 1;
                let fname = format!("image{media_seq}.png");
                zw.start_file(format!("ppt/media/{fname}"), opts).map_err(|e| e.to_string())?;
                zw.write_all(ml).map_err(|e| e.to_string())?;
                let rid = format!("rId{next_rid}");
                next_rid += 1;
                rels_extra.push_str(&format!(
                    r#"  <Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{fname}"/>
"#
                ));
                if bp_slice.is_some() {
                    body.push_str(&build_pic_xml(7, "MultiLineChart", &rid, ml, (12, 133, 953, 920)));
                } else {
                    body.push_str(&build_pic_xml(7, "Chart", &rid, ml, (40, 133, 1840, 910)));
                }
            }
            if let Some(bp) = bp_slice {
                media_seq += 1;
                let fname = format!("image{media_seq}.png");
                zw.start_file(format!("ppt/media/{fname}"), opts).map_err(|e| e.to_string())?;
                zw.write_all(bp).map_err(|e| e.to_string())?;
                let rid = format!("rId{next_rid}");
                rels_extra.push_str(&format!(
                    r#"  <Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{fname}"/>
"#
                ));
                body.push_str(&build_pic_xml(8, "BoxPlotChart", &rid, bp, (979, 133, 926, 920)));
            }
        } else {
            // Default "summary" layout matching exact 1920x1080 template geometry
            let findings = if slide.findings_text.trim().is_empty() {
                "• Blank"
            } else {
                slide.findings_text.trim()
            };
            let findings_paras: String = findings
                .lines()
                .map(|ln| {
                    format!(
                        r#"<a:p><a:pPr><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="2"/></a:spcAft></a:pPr><a:r><a:rPr lang="en-US" sz="1000"><a:solidFill><a:srgbClr val="1D1D1F"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>{}</a:t></a:r></a:p>"#,
                        xml_escape(ln)
                    )
                })
                .collect();
            body.push_str(&format!(
                r#"<p:sp>
        <p:nvSpPr><p:cNvPr id="5" name="SummaryText"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="{}" y="{}"/><a:ext cx="{}" cy="{}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>
        <p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0"/><a:lstStyle/>
          <a:p><a:pPr><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="2"/></a:spcAft></a:pPr><a:r><a:rPr lang="en-US" sz="1000" b="1"><a:solidFill><a:srgbClr val="479FF8"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>Failure rate</a:t></a:r></a:p>
          <a:p><a:pPr><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="14"/></a:spcAft></a:pPr><a:r><a:rPr lang="en-US" sz="1000"><a:solidFill><a:srgbClr val="1D1D1F"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>{}</a:t></a:r></a:p>
          <a:p><a:pPr><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="2"/></a:spcAft></a:pPr><a:r><a:rPr lang="en-US" sz="1000" b="1"><a:solidFill><a:srgbClr val="479FF8"/></a:solidFill><a:latin typeface="Helvetica"/></a:rPr><a:t>Findings</a:t></a:r></a:p>
          {findings_paras}
        </p:txBody>
      </p:sp>"#,
                29 * EMU_PER_PX,
                118 * EMU_PER_PX,
                1120 * EMU_PER_PX,
                310 * EMU_PER_PX,
                xml_escape(&slide.failure_rate_line),
            ));

            if slide.include_table {
                if let Some(ref tab) = slide.tabulate {
                    body.push_str(&build_ooxml_table_xml(tab, 1185, 133, 710, 207, 6));
                }
            }
            if let Some(ml) = ml_slice {
                media_seq += 1;
                let fname = format!("image{media_seq}.png");
                zw.start_file(format!("ppt/media/{fname}"), opts).map_err(|e| e.to_string())?;
                zw.write_all(ml).map_err(|e| e.to_string())?;
                let rid = format!("rId{next_rid}");
                next_rid += 1;
                rels_extra.push_str(&format!(
                    r#"  <Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{fname}"/>
"#
                ));
                body.push_str(&build_pic_xml(7, "MultiLineChart", &rid, ml, (12, 467, 953, 595)));
            }
            if let Some(bp) = bp_slice {
                media_seq += 1;
                let fname = format!("image{media_seq}.png");
                zw.start_file(format!("ppt/media/{fname}"), opts).map_err(|e| e.to_string())?;
                zw.write_all(bp).map_err(|e| e.to_string())?;
                let rid = format!("rId{next_rid}");
                rels_extra.push_str(&format!(
                    r#"  <Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{fname}"/>
"#
                ));
                body.push_str(&build_pic_xml(8, "BoxPlotChart", &rid, bp, (979, 467, 926, 595)));
            }
        }

        let slide_xml = format!(
            r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
      {body}
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>"#
        );
        zw.start_file(format!("ppt/slides/slide{snum}.xml"), opts).map_err(|e| e.to_string())?;
        zw.write_all(slide_xml.as_bytes()).map_err(|e| e.to_string())?;

        let srels = format!(
            r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
{rels_extra}</Relationships>"#
        );
        zw.start_file(format!("ppt/slides/_rels/slide{snum}.xml.rels"), opts).map_err(|e| e.to_string())?;
        zw.write_all(srels.as_bytes()).map_err(|e| e.to_string())?;
    }

    zw.finish().map_err(|e| e.to_string())?;
    Ok(cursor.into_inner())
}

// ── 4. quick_graph_summary ───────────────────────────────────────────────────

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AutoSpecInfo {
    pub lsl: Option<f64>,
    pub nominal: Option<f64>,
    pub usl: Option<f64>,
    pub is_uniform: bool,
    pub count_with_spec: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FailSnDetailRow {
    pub sn: String,
    pub position: String,
    pub value: f64,
    pub lsl: Option<f64>,
    pub usl: Option<f64>,
    pub vendor: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FailSnSummaryRow {
    pub sn: String,
    pub failed_points: String,
    pub fail_count: usize,
    pub vendor: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VendorCommonalityRow {
    pub vendor: String,
    pub breakdown: String,
    pub total_units: usize,
    pub pass_units: usize,
    pub fail_units: usize,
    pub fail_rate_pct: f64,
    pub oos_points: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QuickGraphSummary {
    pub auto_spec: AutoSpecInfo,
    pub fail_sn_detailed: Vec<FailSnDetailRow>,
    pub fail_sn_summary: Vec<FailSnSummaryRow>,
    pub all_sns: Vec<String>,
    pub vendor_commonality: Vec<VendorCommonalityRow>,
    pub total_units: usize,
    pub pass_units: usize,
    pub fail_units: usize,
    pub fail_rate_pct: f64,
}

pub fn quick_graph_summary(
    table: &DataTable,
    columns: &[String],
    sn_col_name: Option<&str>,
    vendor_col_name: Option<&str>,
    facet_col_name: Option<&str>,
    single_spec: Option<&SpecLimit>,
) -> Result<QuickGraphSummary, String> {
    if columns.is_empty() {
        return Err("Select at least one measurement column.".to_string());
    }
    let rows = active_row_indices(table);
    let sn_col = find_sn_col(table, sn_col_name);
    let v_col = vendor_col_name
        .filter(|s| !s.is_empty())
        .and_then(|n| table.col(n))
        .or_else(|| table.columns.iter().find(|c| is_vendor_col(&c.name)));
    let f_col = facet_col_name
        .filter(|s| !s.is_empty() && Some(*s) != vendor_col_name)
        .and_then(|n| table.col(n));

    // Strict selected-only auto_spec (NEVER leaks unselected column specs!)
    let mut spec_sigs: HashSet<(Option<u64>, Option<u64>, Option<u64>)> = HashSet::new();
    let mut count_with_spec = 0usize;
    let mut first_spec: Option<SpecLimit> = None;
    for col_name in columns {
        if let Some(sp) = table
            .specs
            .get(col_name)
            .or_else(|| table.specs.get(strip_display_prefix(col_name)))
        {
            if sp.lsl.is_some() || sp.nominal.is_some() || sp.usl.is_some() {
                count_with_spec += 1;
                spec_sigs.insert((
                    sp.lsl.map(f64::to_bits),
                    sp.nominal.map(f64::to_bits),
                    sp.usl.map(f64::to_bits),
                ));
                if first_spec.is_none() {
                    first_spec = Some(sp.clone());
                }
            }
        }
    }
    let auto_spec = AutoSpecInfo {
        lsl: first_spec.as_ref().and_then(|s| s.lsl),
        nominal: first_spec.as_ref().and_then(|s| s.nominal),
        usl: first_spec.as_ref().and_then(|s| s.usl),
        is_uniform: spec_sigs.len() <= 1,
        count_with_spec,
    };

    let col_refs: Vec<(&Column, Option<SpecLimit>)> = columns
        .iter()
        .filter_map(|n| table.col(n).map(|c| (c, lookup_col_spec(table, n, single_spec))))
        .collect();

    let mut fail_sn_detailed = Vec::new();
    struct SnFailAccum {
        points: Vec<String>,
        vendor: String,
    }
    let mut sn_fail_map: IndexMap<String, SnFailAccum> = IndexMap::new();
    let mut all_units_map: IndexMap<String, bool> = IndexMap::new();

    struct VAccum {
        vendor: String,
        breakdown: String,
        units: IndexMap<String, bool>,
        oos_points: usize,
    }
    let mut v_map: IndexMap<String, VAccum> = IndexMap::new();

    for (pos, &r) in rows.iter().enumerate() {
        let sn = match sn_col {
            Some(sc) => {
                let s = sc.get_str(r);
                if s.is_empty() { format!("Row_{}", r + 1) } else { s }
            }
            None => format!("Row_{}", pos + 1),
        };
        let vendor = match v_col {
            Some(vc) => {
                let s = vc.get_str(r);
                if s.trim().is_empty() { "(Missing)".into() } else { s }
            }
            None => "All".into(),
        };
        let breakdown = match f_col {
            Some(fc) => {
                let s = fc.get_str(r);
                let fv = if s.trim().is_empty() { "(Missing)" } else { s.as_str() };
                format!("{vendor} | {fv}")
            }
            None => vendor.clone(),
        };

        let mut row_oos = false;
        let mut row_oos_cnt = 0usize;
        for (c, sp_opt) in &col_refs {
            let val = c.get_f64(r);
            if let Some(sp) = sp_opt {
                if sp.is_oos(val) {
                    row_oos = true;
                    row_oos_cnt += 1;
                    fail_sn_detailed.push(FailSnDetailRow {
                        sn: sn.clone(),
                        position: c.name.clone(),
                        value: val,
                        lsl: sp.lsl,
                        usl: sp.usl,
                        vendor: vendor.clone(),
                    });
                    let acc = sn_fail_map.entry(sn.clone()).or_insert_with(|| SnFailAccum {
                        points: Vec::new(),
                        vendor: vendor.clone(),
                    });
                    if !acc.points.iter().any(|p| p == &c.name) {
                        acc.points.push(c.name.clone());
                    }
                }
            }
        }

        all_units_map
            .entry(sn.clone())
            .and_modify(|f| *f |= row_oos)
            .or_insert(row_oos);

        let va = v_map.entry(breakdown.clone()).or_insert_with(|| VAccum {
            vendor: vendor.clone(),
            breakdown: breakdown.clone(),
            units: IndexMap::new(),
            oos_points: 0,
        });
        va.units
            .entry(sn)
            .and_modify(|f| *f |= row_oos)
            .or_insert(row_oos);
        va.oos_points += row_oos_cnt;
    }

    let mut fail_sn_summary: Vec<FailSnSummaryRow> = sn_fail_map
        .into_iter()
        .map(|(sn, acc)| FailSnSummaryRow {
            sn,
            fail_count: acc.points.len(),
            failed_points: acc.points.join(", "),
            vendor: acc.vendor,
        })
        .collect();
    fail_sn_summary.sort_by(|a, b| b.fail_count.cmp(&a.fail_count).then_with(|| a.sn.cmp(&b.sn)));

    let mut all_sns: Vec<String> = all_units_map.keys().cloned().collect();
    all_sns.sort();
    all_sns.truncate(5000);

    let total_units = all_units_map.len();
    let fail_units = all_units_map.values().filter(|&&f| f).count();
    let pass_units = total_units.saturating_sub(fail_units);
    let fail_rate_pct = if total_units > 0 {
        fail_units as f64 * 100.0 / total_units as f64
    } else {
        0.0
    };

    let mut vendor_commonality: Vec<VendorCommonalityRow> = v_map
        .into_values()
        .map(|va| {
            let tot = va.units.len();
            let fail = va.units.values().filter(|&&f| f).count();
            let pass = tot.saturating_sub(fail);
            let rate = if tot > 0 { fail as f64 * 100.0 / tot as f64 } else { 0.0 };
            VendorCommonalityRow {
                vendor: va.vendor,
                breakdown: va.breakdown,
                total_units: tot,
                pass_units: pass,
                fail_units: fail,
                fail_rate_pct: rate,
                oos_points: va.oos_points,
            }
        })
        .collect();
    vendor_commonality.sort_by(|a, b| {
        (a.vendor == "(Missing)")
            .cmp(&(b.vendor == "(Missing)"))
            .then_with(|| b.fail_rate_pct.total_cmp(&a.fail_rate_pct))
            .then_with(|| a.breakdown.cmp(&b.breakdown))
    });

    Ok(QuickGraphSummary {
        auto_spec,
        fail_sn_detailed,
        fail_sn_summary,
        all_sns,
        vendor_commonality,
        total_units,
        pass_units,
        fail_units,
        fail_rate_pct,
    })
}

// ── 5. quick_graph_chart ─────────────────────────────────────────────────────

#[allow(clippy::too_many_arguments)]
pub fn quick_graph_chart(
    table: &DataTable,
    columns: &[String],
    chart_kind: &str,
    sn_col_name: Option<&str>,
    group_x: Option<&str>,
    group_y: Option<&str>,
    single_spec: Option<&SpecLimit>,
    selected_fail_sns: Option<&[String]>,
    highlighted_sns: Option<&[String]>,
) -> Result<(ChartMeta, Vec<u8>), String> {
    let rows = active_row_indices(table);
    let sn_col = find_sn_col(table, sn_col_name);
    let gx_col = group_x.filter(|s| !s.is_empty()).and_then(|n| table.col(n));
    let gy_col = group_y
        .filter(|s| !s.is_empty() && Some(*s) != group_x)
        .and_then(|n| table.col(n));

    let (eph, _) = build_ephemeral_stacked(table, &rows, columns, sn_col, gx_col, gy_col, single_spec)?;
    let is_multiline = chart_kind.trim().eq_ignore_ascii_case("multiline");

    let (mut meta, bin) = if is_multiline {
        eph.query_chart(&ChartRequest {
            zones: ChartZones {
                x: Some("Label".into()),
                y: Some("Data".into()),
                group_x: gx_col.map(|c| c.name.clone()),
                group_y: gy_col.map(|c| c.name.clone()),
                ..Default::default()
            },
            elements: vec!["Line".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 20_000,
            show_specs: true,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: LineOptions {
                summary: "Connect".into(),
                connect_through: true,
                unit_col: Some("SN".into()),
            },
            caption_options: Default::default(),
            control_options: Default::default(),
        })?
    } else {
        eph.query_chart(&ChartRequest {
            zones: ChartZones {
                x: Some("Label".into()),
                y: Some("Data".into()),
                overlay: gy_col.map(|c| c.name.clone()),
                group_x: gx_col.map(|c| c.name.clone()),
                ..Default::default()
            },
            elements: vec!["Box Plot".into(), "Line".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 20_000,
            show_specs: true,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: LineOptions {
                summary: "Mean".into(),
                connect_through: true,
                unit_col: None,
            },
            caption_options: Default::default(),
            control_options: Default::default(),
        })?
    };

    reorder_missing_last(&mut meta);

    // Apply selected_fail_sns filter & highlighted_sns flags to trajectories
    let fail_filter: Option<HashSet<&str>> =
        selected_fail_sns.map(|s| s.iter().map(String::as_str).collect());
    let hl_set: HashSet<&str> = highlighted_sns
        .map(|s| s.iter().map(String::as_str).collect())
        .unwrap_or_default();
    if fail_filter.is_some() || !hl_set.is_empty() {
        for p in &mut meta.panels {
            for tr in &mut p.trajectories {
                if let Some(ref keep_fails) = fail_filter {
                    tr.is_fail = tr.is_fail && keep_fails.contains(tr.unit_id.as_str());
                }
                if !hl_set.is_empty() {
                    tr.is_selected = hl_set.contains(tr.unit_id.as_str());
                }
            }
        }
    }

    Ok((meta, bin))
}

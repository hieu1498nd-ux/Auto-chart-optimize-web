//! Template 3 — Unit Mapping List key/config/vendor detection, Indel fuzzy ratio matching,
//! `auto_map_units`, and `map_build_matrix`. Mirrors `cosmetic_charts.py`.

use std::collections::{HashMap, HashSet};

use indexmap::IndexMap;
use serde::{Deserialize, Serialize};

use crate::clean::{deduplicate_indices, normalize_col_name, normalize_unit_key_into, DedupMode};
use crate::io::strip_display_prefix;
use crate::table::{
    build_categorical_column, disambiguate_name, Column, ColumnData, DataTable, SpecLimit,
};

const KEY_HINTS: &[&str] = &[
    "serialnumber",
    "unitid",
    "serial",
    "sn",
    "palsn111",
    "palsn",
    "fgsn",
    "unitsn",
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DetectedKeys {
    pub unit_key: Option<String>,
    pub mapping_key: Option<String>,
    pub config_col: Option<String>,
    pub mapping_config_col: Option<String>,
    pub vendor_cols: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct AutoMapReport {
    pub unit_rows: usize,
    pub matched_rows: usize,
    pub unmatched_rows: usize,
    pub exact_matches: usize,
    pub fuzzy_matches: usize,
    pub match_rate_pct: f64,
    pub unit_key: String,
    pub mapping_key: String,
    pub mapped_columns: Vec<String>,
    pub fuzzy_threshold: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MapBmReport {
    pub unit_rows: usize,
    pub matched_rows: usize,
    pub unmatched_rows: usize,
    pub match_rate_pct: f64,
    pub data_config_col: String,
    pub bm_config_col: String,
    pub bm_columns: Vec<String>,
}

pub fn is_sn_like_column(col_name: &str) -> bool {
    let norm = normalize_col_name(strip_display_prefix(col_name));
    if norm.is_empty() || norm.contains("count") || norm.contains("compsn") || norm.contains("comp")
    {
        return false;
    }
    if matches!(
        norm.as_str(),
        "sn" | "serial"
            | "serialno"
            | "serialnumber"
            | "unitid"
            | "unitnumber"
            | "palsn"
            | "palsn111"
            | "fgsn"
            | "unitsn"
    ) {
        return true;
    }
    norm.contains("serialnumber") || norm.ends_with("sn") || norm.starts_with("palsn")
}

pub fn detect_key_column(table: &DataTable) -> Option<String> {
    if table.columns.is_empty() {
        return None;
    }
    let mut norm_map: IndexMap<String, &str> = IndexMap::new();
    for c in &table.columns {
        norm_map
            .entry(normalize_col_name(strip_display_prefix(&c.name)))
            .or_insert(c.name.as_str());
    }
    for hint in KEY_HINTS {
        if let Some(&col_name) = norm_map.get(*hint) {
            return Some(col_name.to_string());
        }
    }
    for c in &table.columns {
        if is_sn_like_column(&c.name) {
            return Some(c.name.clone());
        }
    }
    None
}

pub fn detect_best_mapping_key(
    unit_table: &DataTable,
    unit_key: Option<&str>,
    mapping_table: &DataTable,
) -> Option<String> {
    let fallback = detect_key_column(mapping_table);
    let Some(uk) = unit_key.and_then(|k| unit_table.col(k)) else {
        return fallback;
    };
    if unit_table.row_count == 0 || mapping_table.row_count == 0 {
        return fallback;
    }

    let mut buf = String::with_capacity(32);
    let mut sample_units = HashSet::new();
    for r in 0..unit_table.row_count.min(250) {
        let raw = uk.get_str(r);
        normalize_unit_key_into(&raw, &mut buf);
        if !buf.is_empty() {
            sample_units.insert(buf.clone());
        }
    }
    if sample_units.is_empty() {
        return fallback;
    }

    let mut candidates: Vec<&Column> = mapping_table
        .columns
        .iter()
        .filter(|c| is_sn_like_column(&c.name))
        .collect();
    if candidates.is_empty() {
        candidates = mapping_table.columns.iter().take(10).collect();
    }

    let mut best_col = fallback;
    let mut best_hits = 0usize;
    for col in candidates {
        let mut seen = HashSet::new();
        let mut hits = 0usize;
        for r in 0..mapping_table.row_count.min(5000) {
            let raw = col.get_str(r);
            normalize_unit_key_into(&raw, &mut buf);
            if !buf.is_empty() && seen.insert(buf.clone()) && sample_units.contains(&buf) {
                hits += 1;
            }
        }
        if hits > best_hits {
            best_hits = hits;
            best_col = Some(col.name.clone());
        }
    }
    best_col
}

pub fn detect_config_column(table: &DataTable) -> Option<String> {
    if table.columns.is_empty() {
        return None;
    }
    let mut norm_map: IndexMap<String, &str> = IndexMap::new();
    for c in &table.columns {
        norm_map
            .entry(normalize_col_name(strip_display_prefix(&c.name)))
            .or_insert(c.name.as_str());
    }
    for hint in ["configs", "config", "specialbuildname", "buildconfig"] {
        if let Some(&name) = norm_map.get(hint) {
            return Some(name.to_string());
        }
    }
    for c in &table.columns {
        if normalize_col_name(strip_display_prefix(&c.name)).contains("config") {
            return Some(c.name.clone());
        }
    }
    None
}

pub fn detect_vendor_columns(table: &DataTable) -> Vec<String> {
    table
        .columns
        .iter()
        .filter(|c| strip_display_prefix(&c.name).to_ascii_lowercase().contains("vendor"))
        .map(|c| c.name.clone())
        .collect()
}

pub fn normalize_config_key(value: &str) -> String {
    value
        .trim()
        .to_ascii_lowercase()
        .chars()
        .filter(|c| !c.is_whitespace())
        .collect()
}

/// Indel similarity ratio matching `rapidfuzz.fuzz.ratio`:
/// `100.0 * 2.0 * LCS(a, b) / (len(a) + len(b))`.
pub fn indel_similarity_ratio(a: &str, b: &str) -> f64 {
    if a.is_empty() && b.is_empty() {
        return 100.0;
    }
    if a == b {
        return 100.0;
    }
    let ac: Vec<char> = a.chars().collect();
    let bc: Vec<char> = b.chars().collect();
    let denom = ac.len() + bc.len();
    if denom == 0 {
        return 100.0;
    }
    let (short, long) = if ac.len() <= bc.len() {
        (&ac, &bc)
    } else {
        (&bc, &ac)
    };
    let mut prev = vec![0usize; short.len() + 1];
    let mut cur = vec![0usize; short.len() + 1];
    for &lc in long {
        cur[0] = 0;
        for (j, &sc) in short.iter().enumerate() {
            if lc == sc {
                cur[j + 1] = prev[j] + 1;
            } else {
                cur[j + 1] = prev[j + 1].max(cur[j]);
            }
        }
        std::mem::swap(&mut prev, &mut cur);
    }
    let lcs = prev[short.len()];
    (200.0 * lcs as f64) / (denom as f64)
}

/// Normalize fuzzy threshold so `0.0 < v <= 1.0` multiplies by `100.0`.
pub fn normalize_fuzzy_threshold(value: f64) -> Result<f64, String> {
    if !value.is_finite() {
        return Err("Fuzzy threshold must be a finite number.".to_string());
    }
    let v = if value > 0.0 && value <= 1.0 {
        value * 100.0
    } else {
        value
    };
    if !(0.0..=100.0).contains(&v) {
        return Err("Fuzzy threshold must be between 0 and 100.".to_string());
    }
    Ok(v)
}

fn find_col<'a>(table: &'a DataTable, name: &str) -> Option<&'a Column> {
    table.col(name).or_else(|| {
        let stripped = strip_display_prefix(name);
        table
            .columns
            .iter()
            .find(|c| strip_display_prefix(&c.name) == stripped)
    })
}

fn strip_specs(specs: &IndexMap<String, SpecLimit>, out: &mut IndexMap<String, SpecLimit>) {
    for (k, v) in specs {
        let clean_k = strip_display_prefix(k).to_string();
        out.entry(clean_k).or_insert_with(|| v.clone());
    }
}

#[allow(clippy::too_many_arguments)]
pub fn auto_map_units(
    unit_table: &DataTable,
    mapping_table: &DataTable,
    unit_key: Option<&str>,
    mapping_key: Option<&str>,
    append_columns: Option<&[String]>,
    fuzzy: bool,
    fuzzy_threshold: f64,
    dedup_mode: Option<&str>,
    output_name: &str,
) -> Result<(DataTable, AutoMapReport), String> {
    let uk_name = unit_key
        .filter(|s| !s.trim().is_empty())
        .map(str::to_string)
        .or_else(|| detect_key_column(unit_table))
        .ok_or_else(|| "Select a valid unit serial-number column.".to_string())?;
    let mk_name = mapping_key
        .filter(|s| !s.trim().is_empty())
        .map(str::to_string)
        .or_else(|| detect_best_mapping_key(unit_table, Some(&uk_name), mapping_table))
        .ok_or_else(|| "Select a valid mapping serial-number column.".to_string())?;

    let uk_col = find_col(unit_table, &uk_name)
        .ok_or_else(|| format!("Unit key column not found: {uk_name}"))?;
    let mk_col = find_col(mapping_table, &mk_name)
        .ok_or_else(|| format!("Mapping key column not found: {mk_name}"))?;

    let threshold = normalize_fuzzy_threshold(fuzzy_threshold)?;

    // Determine which base columns exist (stripped of Raw:/ML:/BM: prefixes)
    let mut used_names: HashSet<String> = HashSet::new();
    let mut base_cols: Vec<Column> = Vec::with_capacity(unit_table.columns.len());
    for c in &unit_table.columns {
        let clean_base = strip_display_prefix(&c.name);
        let final_name = disambiguate_name(&used_names, clean_base);
        used_names.insert(final_name.clone());
        let mut cloned = c.clone();
        cloned.name = final_name;
        base_cols.push(cloned);
    }

    let base_norm_set: HashSet<String> = used_names.iter().map(|s| s.to_ascii_lowercase()).collect();

    let requested_append: Vec<&Column> = match append_columns {
        Some(list) if !list.is_empty() => {
            let mut seen = HashSet::new();
            let mut out = Vec::new();
            for req in list {
                if let Some(col) = find_col(mapping_table, req) {
                    if col.name != mk_col.name && seen.insert(col.name.as_str()) {
                        let stripped = strip_display_prefix(&col.name);
                        if !base_norm_set.contains(&stripped.to_ascii_lowercase()) {
                            out.push(col);
                        }
                    }
                }
            }
            out
        }
        _ => mapping_table
            .columns
            .iter()
            .filter(|c| {
                c.name != mk_col.name
                    && !base_norm_set
                        .contains(&strip_display_prefix(&c.name).to_ascii_lowercase())
            })
            .collect(),
    };

    // Deduplicate mapping rows deterministically before building lookup
    let mode_str = dedup_mode.unwrap_or("Keep first").trim();
    let keep_rows: Vec<usize> = if !mode_str.is_empty() {
        let dmode = DedupMode::parse(mode_str).unwrap_or(DedupMode::KeepFirst);
        let keys_owned: Vec<String> = (0..mapping_table.row_count)
            .map(|r| mk_col.get_str(r))
            .collect();
        let keys_ref: Vec<&str> = keys_owned.iter().map(String::as_str).collect();
        let mut fail_mask = vec![false; mapping_table.row_count];
        if dmode == DedupMode::KeepLastNg {
            if let Some(sc) = mapping_table.columns.iter().find(|c| {
                let low = strip_display_prefix(&c.name).to_ascii_lowercase();
                matches!(low.as_str(), "status" | "result" | "passfail" | "judgement" | "judgment")
            }) {
                for (r, fm) in fail_mask.iter_mut().enumerate() {
                    let s = sc.get_str(r).to_ascii_uppercase();
                    if matches!(s.as_str(), "NG" | "FAIL" | "FAILED" | "F" | "OOS") {
                        *fm = true;
                    }
                }
            }
        }
        deduplicate_indices(&keys_ref, &fail_mask, dmode)
    } else {
        (0..mapping_table.row_count).collect()
    };

    let mut buf = String::with_capacity(32);
    let mut lookup: HashMap<String, usize> = HashMap::with_capacity(keep_rows.len());
    let mut lookup_keys: Vec<String> = Vec::with_capacity(keep_rows.len());
    for r in keep_rows {
        let raw = mk_col.get_str(r);
        normalize_unit_key_into(&raw, &mut buf);
        if buf.is_empty() || lookup.contains_key(&buf) {
            continue;
        }
        lookup.insert(buf.clone(), r);
        lookup_keys.push(buf.clone());
    }

    let n_units = unit_table.row_count;
    let mut matched_map_row: Vec<Option<usize>> = Vec::with_capacity(n_units);
    let mut exact_matches = 0usize;
    let mut fuzzy_matches = 0usize;

    for r in 0..n_units {
        let raw = uk_col.get_str(r);
        normalize_unit_key_into(&raw, &mut buf);
        if buf.is_empty() {
            matched_map_row.push(None);
            continue;
        }
        if let Some(&mr) = lookup.get(&buf) {
            exact_matches += 1;
            matched_map_row.push(Some(mr));
        } else if fuzzy {
            let mut best: Option<(usize, f64)> = None;
            let qlen = buf.chars().count();
            for cand_key in &lookup_keys {
                let clen = cand_key.chars().count();
                // Fast upper-bound prune for Indel ratio: max possible = 200 * min(a,b)/(a+b)
                let max_possible = (200.0 * qlen.min(clen) as f64) / ((qlen + clen).max(1) as f64);
                if max_possible + 1e-9 < threshold {
                    continue;
                }
                let score = indel_similarity_ratio(&buf, cand_key);
                if score >= threshold && best.is_none_or(|(_, bs)| score > bs) {
                    best = Some((lookup[cand_key], score));
                }
            }
            if let Some((mr, _)) = best {
                fuzzy_matches += 1;
                matched_map_row.push(Some(mr));
            } else {
                matched_map_row.push(None);
            }
        } else {
            matched_map_row.push(None);
        }
    }

    let mut mapped_col_names = Vec::with_capacity(requested_append.len());
    let mut out_cols = base_cols;
    for src in requested_append {
        let clean = strip_display_prefix(&src.name);
        let final_name = disambiguate_name(&used_names, clean);
        used_names.insert(final_name.clone());
        mapped_col_names.push(final_name.clone());
        match &src.data {
            ColumnData::Numeric(_) => {
                let vals: Vec<f64> = matched_map_row
                    .iter()
                    .map(|mr| mr.map(|r| src.get_f64(r)).unwrap_or(f64::NAN))
                    .collect();
                out_cols.push(Column {
                    name: final_name,
                    data: ColumnData::Numeric(std::sync::Arc::new(vals)),
                    row_map: None,
                    modeling_type: src.modeling_type,
                });
            }
            ColumnData::Categorical { .. } => {
                let strs: Vec<String> = matched_map_row
                    .iter()
                    .map(|mr| mr.map(|r| src.get_str(r)).unwrap_or_default())
                    .collect();
                let mut col = build_categorical_column(final_name, strs);
                col.modeling_type = src.modeling_type;
                out_cols.push(col);
            }
        }
    }

    let mut out_specs = IndexMap::new();
    strip_specs(&unit_table.specs, &mut out_specs);
    strip_specs(&mapping_table.specs, &mut out_specs);

    let matched_rows = exact_matches + fuzzy_matches;
    let name = if output_name.trim().is_empty() {
        format!("{} (Mapped)", strip_display_prefix(&unit_table.name))
    } else {
        output_name.trim().to_string()
    };

    let result = DataTable {
        name,
        columns: out_cols,
        row_count: n_units,
        stack_depth: unit_table.stack_depth,
        parent_id: None,
        root_id: None,
        specs: out_specs,
        row_state: unit_table.row_state.clone(),
    };

    let report = AutoMapReport {
        unit_rows: n_units,
        matched_rows,
        unmatched_rows: n_units.saturating_sub(matched_rows),
        exact_matches,
        fuzzy_matches,
        match_rate_pct: if n_units > 0 {
            matched_rows as f64 * 100.0 / n_units as f64
        } else {
            0.0
        },
        unit_key: uk_col.name.clone(),
        mapping_key: mk_col.name.clone(),
        mapped_columns: mapped_col_names,
        fuzzy_threshold: threshold,
    };

    Ok((result, report))
}

pub fn map_build_matrix(
    data_table: &DataTable,
    bm_table: &DataTable,
    data_config_col: Option<&str>,
    bm_config_col: Option<&str>,
    output_name: &str,
) -> Result<(DataTable, MapBmReport), String> {
    let dc_name = data_config_col
        .filter(|s| !s.trim().is_empty())
        .map(str::to_string)
        .or_else(|| detect_config_column(data_table))
        .ok_or_else(|| "Select a valid Config column in your measurement/mapping data.".to_string())?;
    let bc_name = bm_config_col
        .filter(|s| !s.trim().is_empty())
        .map(str::to_string)
        .or_else(|| detect_config_column(bm_table))
        .ok_or_else(|| "Select a valid Config column in the Build Matrix.".to_string())?;

    let dc_col = find_col(data_table, &dc_name)
        .ok_or_else(|| format!("Config column not found in data table: {dc_name}"))?;
    let bc_col = find_col(bm_table, &bc_name)
        .ok_or_else(|| format!("Config column not found in Build Matrix: {bc_name}"))?;

    let mut lookup: HashMap<String, usize> = HashMap::with_capacity(bm_table.row_count);
    for r in 0..bm_table.row_count {
        let key = normalize_config_key(&bc_col.get_str(r));
        if !key.is_empty() {
            lookup.entry(key).or_insert(r);
        }
    }

    let n_rows = data_table.row_count;
    let mut matches: Vec<Option<usize>> = Vec::with_capacity(n_rows);
    let mut matched_rows = 0usize;
    for r in 0..n_rows {
        let key = normalize_config_key(&dc_col.get_str(r));
        if let Some(&br) = lookup.get(&key) {
            matched_rows += 1;
            matches.push(Some(br));
        } else {
            matches.push(None);
        }
    }

    let mut used_names: HashSet<String> = HashSet::new();
    let mut out_cols: Vec<Column> = Vec::with_capacity(data_table.columns.len() + bm_table.columns.len());
    for c in &data_table.columns {
        let clean = strip_display_prefix(&c.name);
        let final_name = disambiguate_name(&used_names, clean);
        used_names.insert(final_name.clone());
        let mut cloned = c.clone();
        cloned.name = final_name;
        out_cols.push(cloned);
    }

    let mut added_names = Vec::new();
    for c in &bm_table.columns {
        if c.name == bc_col.name {
            continue;
        }
        let clean = strip_display_prefix(&c.name);
        let final_name = disambiguate_name(&used_names, clean);
        used_names.insert(final_name.clone());
        added_names.push(final_name.clone());
        let strs: Vec<String> = matches
            .iter()
            .map(|mr| mr.map(|r| c.get_str(r)).unwrap_or_default())
            .collect();
        let mut col = build_categorical_column(final_name, strs);
        col.modeling_type = c.modeling_type;
        out_cols.push(col);
    }

    let mut out_specs = IndexMap::new();
    strip_specs(&data_table.specs, &mut out_specs);
    strip_specs(&bm_table.specs, &mut out_specs);

    let name = if output_name.trim().is_empty() {
        format!("{} (BM Mapped)", strip_display_prefix(&data_table.name))
    } else {
        output_name.trim().to_string()
    };

    let result = DataTable {
        name,
        columns: out_cols,
        row_count: n_rows,
        stack_depth: data_table.stack_depth,
        parent_id: None,
        root_id: None,
        specs: out_specs,
        row_state: data_table.row_state.clone(),
    };

    let report = MapBmReport {
        unit_rows: n_rows,
        matched_rows,
        unmatched_rows: n_rows.saturating_sub(matched_rows),
        match_rate_pct: if n_rows > 0 {
            matched_rows as f64 * 100.0 / n_rows as f64
        } else {
            0.0
        },
        data_config_col: dc_col.name.clone(),
        bm_config_col: bc_col.name.clone(),
        bm_columns: added_names,
    };

    Ok((result, report))
}

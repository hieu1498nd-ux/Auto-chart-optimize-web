//! Phase 4D — TopSub vs FATP bridge & paired comparison engine.
//! Ports `detect_topcase_sn_column`, `pair_measurement_columns`, and `bridge_topsub_and_fatp`
//! with `sn_aliases`, exact + Indel fuzzy matching, and spec-preserving `topsub_to_table`.

use std::collections::{HashMap, HashSet};

use indexmap::IndexMap;
use serde::{Deserialize, Serialize};

use crate::clean::{deduplicate_indices, normalize_unit_key_into, DedupMode};
use crate::io::strip_display_prefix;
use crate::mapping::{
    detect_best_mapping_key, detect_config_column, detect_key_column, detect_vendor_columns,
    indel_similarity_ratio, normalize_config_key, normalize_fuzzy_threshold,
};
use crate::table::{build_categorical_column, Column, ColumnData, DataTable, SpecLimit};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PairedColumnSpec {
    pub label: String,
    pub topsub_col: String,
    pub fatp_col: String,
    pub spec: Option<SpecLimit>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TopSubFailSn {
    pub fatp_sn: String,
    pub unit_key: String,
    pub failed_points: Vec<String>,
    pub topsub_values: IndexMap<String, Option<f64>>,
    pub fatp_values: IndexMap<String, Option<f64>>,
}

#[derive(Debug, Clone)]
pub struct BridgedDataset {
    pub table: DataTable,
    pub meta: TopSubBridgeMeta,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TopSubBridgeMeta {
    pub paired_columns: Vec<PairedColumnSpec>,
    pub matched_units: usize,
    pub fuzzy_matches: usize,
    pub topsub_only: usize,
    pub fatp_only: usize,
    pub sn_aliases: IndexMap<String, String>,
    pub fail_sns: Vec<TopSubFailSn>,
    pub vendor_cols: Vec<String>,
}

pub fn detect_topcase_sn_column(table: &DataTable) -> Option<String> {
    let hints = ["tcsn", "topcasesn", "topsubsn", "subsn", "compsn", "serialnumber", "sn", "unitid"];
    for hint in hints {
        if let Some(c) = table.columns.iter().find(|c| {
            strip_display_prefix(&c.name)
                .to_ascii_lowercase()
                .chars()
                .filter(|ch| ch.is_ascii_alphanumeric())
                .collect::<String>()
                .contains(hint)
        }) {
            return Some(c.name.clone());
        }
    }
    detect_key_column(table)
}

pub fn pair_measurement_columns(topsub: &DataTable, fatp: &DataTable) -> Vec<PairedColumnSpec> {
    let norm = |s: &str| -> String {
        strip_display_prefix(s)
            .to_ascii_lowercase()
            .chars()
            .filter(|c| c.is_ascii_alphanumeric())
            .collect()
    };
    let mut f_map: IndexMap<String, &Column> = IndexMap::new();
    for c in &fatp.columns {
        if c.is_numeric() {
            f_map.entry(norm(&c.name)).or_insert(c);
        }
    }
    let mut out = Vec::new();
    for tc in &topsub.columns {
        if !tc.is_numeric() {
            continue;
        }
        let k = norm(&tc.name);
        if let Some(fc) = f_map.get(&k) {
            let clean = strip_display_prefix(&fc.name).to_string();
            let sp = fatp
                .specs
                .get(&fc.name)
                .or_else(|| fatp.specs.get(&clean))
                .or_else(|| topsub.specs.get(&tc.name))
                .cloned();
            out.push(PairedColumnSpec {
                label: clean,
                topsub_col: tc.name.clone(),
                fatp_col: fc.name.clone(),
                spec: sp,
            });
        }
    }
    out
}

#[allow(clippy::too_many_arguments)]
pub fn bridge_topsub_and_fatp(
    topsub: &DataTable,
    fatp: &DataTable,
    mapping: &DataTable,
    bm: Option<&DataTable>,
    topsub_sn_col: Option<&str>,
    map_tc_col: Option<&str>,
    map_unit_col: Option<&str>,
    fatp_sn_col: Option<&str>,
    bm_config_col: Option<&str>,
    dup_mode: Option<&str>,
    fuzzy: bool,
    fuzzy_threshold: f64,
) -> Result<BridgedDataset, String> {
    let thr = normalize_fuzzy_threshold(fuzzy_threshold)?;

    let ts_sn_name = topsub_sn_col
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| detect_topcase_sn_column(topsub))
        .ok_or_else(|| "Select TopSub SN column.".to_string())?;
    let map_tc_name = map_tc_col
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| detect_topcase_sn_column(mapping))
        .ok_or_else(|| "Select Mapping Top Case SN column.".to_string())?;
    let fatp_sn_name = fatp_sn_col
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| detect_key_column(fatp))
        .ok_or_else(|| "Select FATP SN column.".to_string())?;
    let map_unit_name = map_unit_col
        .filter(|s| !s.is_empty())
        .map(str::to_string)
        .or_else(|| detect_best_mapping_key(fatp, Some(&fatp_sn_name), mapping))
        .ok_or_else(|| "Select Mapping Unit/FATP SN column.".to_string())?;

    let ts_sn = topsub.col(&ts_sn_name).ok_or_else(|| format!("Column not found: {ts_sn_name}"))?;
    let mt_tc = mapping.col(&map_tc_name).ok_or_else(|| format!("Column not found: {map_tc_name}"))?;
    let mt_un = mapping.col(&map_unit_name).ok_or_else(|| format!("Column not found: {map_unit_name}"))?;
    let fp_sn = fatp.col(&fatp_sn_name).ok_or_else(|| format!("Column not found: {fatp_sn_name}"))?;

    let dmode = DedupMode::parse(dup_mode.unwrap_or("Keep last + NG")).unwrap_or(DedupMode::KeepLastNg);
    let dedup_idx = |tbl: &DataTable, key_col: &Column| -> Vec<usize> {
        let keys_o: Vec<String> = (0..tbl.row_count).map(|r| key_col.get_str(r)).collect();
        let keys_r: Vec<&str> = keys_o.iter().map(String::as_str).collect();
        let flags = vec![false; tbl.row_count];
        deduplicate_indices(&keys_r, &flags, dmode)
    };

    let mut buf = String::with_capacity(32);
    // Mapping: tc_key -> unit_key
    let mut tc_to_unit: HashMap<String, String> = HashMap::new();
    let mut unit_to_map_row: HashMap<String, usize> = HashMap::new();
    for r in 0..mapping.row_count {
        let mut tck = String::new();
        normalize_unit_key_into(&mt_tc.get_str(r), &mut tck);
        let mut uk = String::new();
        normalize_unit_key_into(&mt_un.get_str(r), &mut uk);
        if !tck.is_empty() && !uk.is_empty() {
            tc_to_unit.entry(tck).or_insert_with(|| uk.clone());
            unit_to_map_row.entry(uk).or_insert(r);
        }
    }

    // FATP lookup: fatp_key -> (row_idx, raw_sn)
    let mut fatp_by_key: IndexMap<String, (usize, String)> = IndexMap::new();
    for r in dedup_idx(fatp, fp_sn) {
        let raw = fp_sn.get_str(r);
        normalize_unit_key_into(&raw, &mut buf);
        if !buf.is_empty() {
            fatp_by_key.entry(buf.clone()).or_insert((r, raw));
        }
    }
    let fatp_keys: Vec<String> = fatp_by_key.keys().cloned().collect();

    // TopSub rows deduplicated by TopSub SN
    let ts_rows = dedup_idx(topsub, ts_sn);
    let paired = pair_measurement_columns(topsub, fatp);
    let vendor_cols = detect_vendor_columns(mapping);

    // Optional Build Matrix lookup
    let bm_cfg = bm.and_then(|b| {
        bm_config_col
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .or_else(|| detect_config_column(b))
    });
    let bm_lookup: HashMap<String, usize> = match (bm, bm_cfg.as_deref()) {
        (Some(bt), Some(bc)) => bt
            .col(bc)
            .map(|c| {
                (0..bt.row_count)
                    .map(|r| (normalize_config_key(&c.get_str(r)), r))
                    .filter(|(k, _)| !k.is_empty())
                    .collect()
            })
            .unwrap_or_default(),
        _ => HashMap::new(),
    };
    let map_cfg_col = detect_config_column(mapping).or_else(|| detect_config_column(fatp));

    let mut matched_pairs: Vec<(usize, usize, String, String)> = Vec::new(); // (ts_r, fp_r, unit_key, fatp_sn)
    let mut sn_aliases: IndexMap<String, String> = IndexMap::new();
    let mut matched_fatp_keys: HashSet<String> = HashSet::new();
    let mut fuzzy_matches = 0usize;
    let mut topsub_only = 0usize;

    for tr in ts_rows {
        let mut tck = String::new();
        normalize_unit_key_into(&ts_sn.get_str(tr), &mut tck);
        if tck.is_empty() {
            continue;
        }
        let target_unit = tc_to_unit.get(&tck).cloned().unwrap_or_else(|| tck.clone());
        let found = if let Some(&(fr, ref fsn)) = fatp_by_key.get(&target_unit) {
            Some((target_unit.clone(), fr, fsn.clone(), false))
        } else if fuzzy {
            let mut best: Option<(String, usize, String, f64)> = None;
            let qlen = target_unit.chars().count();
            for cand in &fatp_keys {
                let clen = cand.chars().count();
                let max_p = (200.0 * qlen.min(clen) as f64) / ((qlen + clen).max(1) as f64);
                if max_p + 1e-9 < thr {
                    continue;
                }
                let sc = indel_similarity_ratio(&target_unit, cand);
                if sc >= thr && best.as_ref().is_none_or(|b| sc > b.3) {
                    let (fr, ref fsn) = fatp_by_key[cand];
                    best = Some((cand.clone(), fr, fsn.clone(), sc));
                }
            }
            best.map(|(fk, fr, fsn, _)| (fk, fr, fsn, true))
        } else {
            None
        };

        if let Some((fk, fr, fsn, is_fuz)) = found {
            if is_fuz {
                fuzzy_matches += 1;
            }
            matched_fatp_keys.insert(fk.clone());
            sn_aliases.insert(fsn.clone(), target_unit.clone());
            sn_aliases.insert(fk, target_unit.clone());
            matched_pairs.push((tr, fr, target_unit, fsn));
        } else {
            topsub_only += 1;
        }
    }
    let fatp_only = fatp_keys.len().saturating_sub(matched_fatp_keys.len());

    // Build bridged DataTable (Unit_Key, FATP_SN, Vendor cols, TopSub/FATP paired cols)
    let n_out = matched_pairs.len();
    let mut unit_keys_col = Vec::with_capacity(n_out);
    let mut fatp_sns_col = Vec::with_capacity(n_out);
    let mut fail_sns = Vec::new();
    let mut pair_ts_vals: Vec<Vec<f64>> = vec![Vec::with_capacity(n_out); paired.len()];
    let mut pair_fp_vals: Vec<Vec<f64>> = vec![Vec::with_capacity(n_out); paired.len()];

    for &(tr, fr, ref uk, ref fsn) in &matched_pairs {
        unit_keys_col.push(uk.clone());
        fatp_sns_col.push(fsn.clone());
        let mut failed_pts = Vec::new();
        let mut ts_map = IndexMap::new();
        let mut fp_map = IndexMap::new();
        for (pi, p) in paired.iter().enumerate() {
            let tv = topsub.col(&p.topsub_col).map(|c| c.get_f64(tr)).unwrap_or(f64::NAN);
            let fv = fatp.col(&p.fatp_col).map(|c| c.get_f64(fr)).unwrap_or(f64::NAN);
            pair_ts_vals[pi].push(tv);
            pair_fp_vals[pi].push(fv);
            ts_map.insert(p.label.clone(), tv.is_finite().then_some(tv));
            fp_map.insert(p.label.clone(), fv.is_finite().then_some(fv));
            if p.spec.as_ref().is_some_and(|sp| sp.is_oos(tv) || sp.is_oos(fv)) {
                failed_pts.push(p.label.clone());
            }
        }
        if !failed_pts.is_empty() {
            fail_sns.push(TopSubFailSn {
                fatp_sn: fsn.clone(),
                unit_key: uk.clone(),
                failed_points: failed_pts,
                topsub_values: ts_map,
                fatp_values: fp_map,
            });
        }
    }

    let mut cols = vec![
        build_categorical_column("Unit_Key".into(), unit_keys_col),
        build_categorical_column("FATP_SN".into(), fatp_sns_col),
    ];
    for vc in &vendor_cols {
        if let Some(mc) = mapping.col(vc) {
            let vals: Vec<String> = matched_pairs
                .iter()
                .map(|(_, _, uk, _)| unit_to_map_row.get(uk).map(|&mr| mc.get_str(mr)).unwrap_or_default())
                .collect();
            cols.push(build_categorical_column(strip_display_prefix(vc).to_string(), vals));
        }
    }
    if let (Some(bt), Some(ref cfg_name)) = (bm, &map_cfg_col) {
        if let Some(mcol) = mapping.col(cfg_name).or_else(|| fatp.col(cfg_name)) {
            let is_map = mapping.col(cfg_name).is_some();
            for bcol in &bt.columns {
                if Some(bcol.name.as_str()) == bm_cfg.as_deref() {
                    continue;
                }
                let vals: Vec<String> = matched_pairs
                    .iter()
                    .map(|(_, fr, uk, _)| {
                        let cval = if is_map {
                            unit_to_map_row.get(uk).map(|&mr| mcol.get_str(mr)).unwrap_or_default()
                        } else {
                            mcol.get_str(*fr)
                        };
                        bm_lookup.get(&normalize_config_key(&cval)).map(|&br| bcol.get_str(br)).unwrap_or_default()
                    })
                    .collect();
                cols.push(build_categorical_column(strip_display_prefix(&bcol.name).to_string(), vals));
            }
        }
    }

    let mut specs = IndexMap::new();
    for (pi, p) in paired.iter().enumerate() {
        let tname = format!("TopSub_{}", p.label);
        let fname = format!("FATP_{}", p.label);
        if let Some(ref sp) = p.spec {
            specs.insert(tname.clone(), sp.clone());
            specs.insert(fname.clone(), sp.clone());
            specs.insert(p.label.clone(), sp.clone());
        }
        cols.push(Column {
            name: tname,
            data: ColumnData::Numeric(std::sync::Arc::new(std::mem::take(&mut pair_ts_vals[pi]))),
            row_map: None,
            modeling_type: None,
        });
        cols.push(Column {
            name: fname,
            data: ColumnData::Numeric(std::sync::Arc::new(std::mem::take(&mut pair_fp_vals[pi]))),
            row_map: None,
            modeling_type: None,
        });
    }

    let meta = TopSubBridgeMeta {
        paired_columns: paired,
        matched_units: n_out,
        fuzzy_matches,
        topsub_only,
        fatp_only,
        sn_aliases,
        fail_sns,
        vendor_cols: vendor_cols.into_iter().map(|v| strip_display_prefix(&v).to_string()).collect(),
    };
    let table = DataTable {
        name: "TopSub vs FATP".into(),
        columns: cols,
        row_count: n_out,
        stack_depth: 0,
        parent_id: None,
        root_id: None,
        specs,
        row_state: vec![0u8; n_out],
    };
    Ok(BridgedDataset { table, meta })
}

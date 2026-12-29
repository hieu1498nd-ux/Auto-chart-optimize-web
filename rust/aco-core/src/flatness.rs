//! Phase 4C — Flatness Heatmap 2D/3D parser and grid/contour/3D-mesh engine.
//! Supports all 5 formats: CMM `:BEGIN/:END` (UTF-16LE/BE, UTF-8, Latin-1), JMP `.jrp`,
//! 2D Grid, XYZ point cloud, and Multi-Unit table. Zero new crates, `#![forbid(unsafe_code)]`.

use std::io::Cursor;

use calamine::{open_workbook_auto_from_rs, Reader};
use indexmap::IndexMap;
use serde::{Deserialize, Serialize};

use crate::io::{parse_delimited_bytes, range_to_string_matrix};
use crate::stats::{mean_f64, var_two_pass};

type XyzUnit = (Vec<f64>, Vec<f64>, Vec<f64>);
type XyzUnits = IndexMap<String, XyzUnit>;

#[derive(Debug, Clone)]
pub struct FlatnessDataset {
    pub mode: String, // "cmm" | "jrp" | "grid2d" | "xyz" | "multi_unit"
    pub source_name: String,
    pub case_type: String, // "Top Case" | "Bottom Case"
    pub units: XyzUnits,
    pub default_nx: usize,
    pub default_ny: usize,
    pub x_domain: [f64; 2],
    pub y_domain: [f64; 2],
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FlatnessLoadMeta {
    pub mode: String,
    pub source_name: String,
    pub case_type: String,
    pub units: Vec<String>,
    pub default_nx: usize,
    pub default_ny: usize,
    pub x_domain: [f64; 2],
    pub y_domain: [f64; 2],
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ContourLine {
    pub level: f64,
    pub segments: Vec<[f64; 4]>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FlatnessMesh3D {
    pub nx: usize,
    pub ny: usize,
    pub x0: f64,
    pub x1: f64,
    pub y0: f64,
    pub y1: f64,
    pub z: Vec<Option<f64>>,
    pub has_finite: bool,
    pub rubber_feet: Vec<[f64; 2]>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct FlatnessQueryResult {
    pub grid: Vec<Option<f64>>,
    pub x_edges: Vec<f64>,
    pub y_edges: Vec<f64>,
    pub z_min: f64,
    pub z_max: f64,
    pub flatness_pv: f64,
    pub mean: f64,
    pub std: f64,
    pub valid_count: usize,
    pub contours: Vec<ContourLine>,
    pub mesh_3d: Option<FlatnessMesh3D>,
}

fn decode_text_auto(bytes: &[u8]) -> String {
    if bytes.starts_with(&[0xFF, 0xFE]) {
        let u16s: Vec<u16> = bytes[2..]
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&c| u16::from_le_bytes(c))
            .collect();
        return String::from_utf16_lossy(&u16s);
    }
    if bytes.starts_with(&[0xFE, 0xFF]) {
        let u16s: Vec<u16> = bytes[2..]
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&c| u16::from_be_bytes(c))
            .collect();
        return String::from_utf16_lossy(&u16s);
    }
    if bytes.starts_with(&[0xEF, 0xBB, 0xBF]) {
        return String::from_utf8_lossy(&bytes[3..]).into_owned();
    }
    match std::str::from_utf8(bytes) {
        Ok(s) => s.to_string(),
        Err(_) => bytes.iter().map(|&b| b as char).collect(),
    }
}

fn extract_after_keyword(line: &str, keyword: &str) -> Option<String> {
    let up = line.to_ascii_uppercase();
    let idx = up.find(keyword)?;
    let val = line[idx + keyword.len()..].trim();
    if val.is_empty() { None } else { Some(val.to_string()) }
}

fn parse_loc_xyz(line: &str) -> Option<(f64, f64, f64)> {
    let up = line.to_ascii_uppercase();
    let pos = up.find("LOCATION")?;
    let tail = &line[pos + 8..];
    let nums: Vec<f64> = tail
        .split(|c: char| !(c.is_ascii_digit() || matches!(c, '.' | '-' | '+' | 'e' | 'E')))
        .filter(|t| !t.is_empty())
        .filter_map(|t| t.parse::<f64>().ok())
        .filter(|v| v.is_finite())
        .collect();
    if nums.len() >= 3 {
        Some((nums[0], nums[1], nums[2]))
    } else {
        None
    }
}

fn parse_cmm_text(text: &str) -> Option<XyzUnits> {
    let mut normalized = String::with_capacity(text.len() + 64);
    for raw in text.lines() {
        let mut rest = raw;
        while let Some(end_i) = rest.to_ascii_uppercase().find(":END") {
            let after_end = &rest[end_i + 4..];
            if let Some(beg_rel) = after_end.to_ascii_uppercase().find(":BEGIN") {
                normalized.push_str(&rest[..end_i + 4]);
                normalized.push('\n');
                rest = &after_end[beg_rel..];
            } else {
                break;
            }
        }
        normalized.push_str(rest);
        normalized.push('\n');
    }

    let mut units: XyzUnits = IndexMap::new();
    let mut cur_unit: Option<String> = None;
    let (mut xs, mut ys, mut zs) = (Vec::new(), Vec::new(), Vec::new());

    let flush = |u: &mut XyzUnits,
                 cu: &mut Option<String>,
                 xs: &mut Vec<f64>,
                 ys: &mut Vec<f64>,
                 zs: &mut Vec<f64>| {
        if xs.is_empty() {
            *cu = None;
            return;
        }
        let base = cu
            .take()
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| format!("Unit {}", u.len() + 1));
        let mut name = base.clone();
        let mut k = 2usize;
        while u.contains_key(&name) {
            name = format!("{base} ({k})");
            k += 1;
        }
        u.insert(name, (std::mem::take(xs), std::mem::take(ys), std::mem::take(zs)));
    };

    for raw in normalized.lines() {
        let line = raw.trim();
        if line.is_empty() {
            continue;
        }
        let up = line.to_ascii_uppercase();
        if up.contains(":BEGIN") {
            flush(&mut units, &mut cur_unit, &mut xs, &mut ys, &mut zs);
            if let Some(sn) = extract_after_keyword(line, "INPUT") {
                cur_unit = Some(sn.trim_start_matches([':', ' ', '\t']).to_string());
            }
            continue;
        }
        if up.contains(":END") {
            flush(&mut units, &mut cur_unit, &mut xs, &mut ys, &mut zs);
            continue;
        }
        if up.contains("PROMPT") && up.contains("INPUT") {
            if let Some(sn) = extract_after_keyword(line, "INPUT") {
                cur_unit = Some(sn.trim_start_matches([':', ' ', '\t']).to_string());
            }
            continue;
        }
        if let Some((x, y, z)) = parse_loc_xyz(line) {
            xs.push(x);
            ys.push(y);
            zs.push(z);
        }
    }
    flush(&mut units, &mut cur_unit, &mut xs, &mut ys, &mut zs);
    if units.is_empty() { None } else { Some(units) }
}

fn parse_jrp_text(text: &str, source_name: &str) -> Option<XyzUnits> {
    let mut cols: IndexMap<String, Vec<f64>> = IndexMap::new();
    let up = text.to_ascii_uppercase();
    let mut pos = 0usize;
    while let Some(rel) = up[pos..].find("NEW COLUMN") {
        let start = pos + rel;
        let after = &text[start..];
        let q1 = after.find('"')?;
        let rest1 = &after[q1 + 1..];
        let q2 = rest1.find('"')?;
        let col_name = rest1[..q2].trim().to_string();
        let rest_up = rest1[q2 + 1..].to_ascii_uppercase();
        if let Some(sv_rel) = rest_up.find("SET VALUES") {
            let sv_after = &rest1[q2 + 1 + sv_rel..];
            if let (Some(lb), Some(rb)) = (sv_after.find('['), sv_after.find(']')) {
                let vals: Vec<f64> = sv_after[lb + 1..rb]
                    .split(|c: char| c.is_whitespace() || c == ',')
                    .filter(|t| !t.is_empty())
                    .filter_map(|t| t.parse::<f64>().ok())
                    .collect();
                if !vals.is_empty() {
                    cols.insert(col_name, vals);
                }
            }
        }
        pos = start + q1 + 1 + q2 + 1;
    }
    let find_k = |names: &[&str]| -> Option<String> {
        names.iter().find_map(|&n| cols.keys().find(|k| k.trim().eq_ignore_ascii_case(n)).cloned())
    };
    let xk = find_k(&["x"])?;
    let yk = find_k(&["y"])?;
    let zk = find_k(&["raw data", "data", "z", "flatness", "height", "value"])
        .or_else(|| cols.keys().find(|k| **k != xk && **k != yk).cloned())?;
    let (xs, ys, zs) = (&cols[&xk], &cols[&yk], &cols[&zk]);
    let n = xs.len().min(ys.len()).min(zs.len());
    if n == 0 {
        return None;
    }
    let label = source_name
        .rsplit(['/', '\\'])
        .next()
        .unwrap_or("JRP Data")
        .split('.')
        .next()
        .unwrap_or("JRP Data")
        .to_string();
    let mut u = IndexMap::new();
    u.insert(label, (xs[..n].to_vec(), ys[..n].to_vec(), zs[..n].to_vec()));
    Some(u)
}

fn detect_case_type(source_name: &str, units: &XyzUnits) -> String {
    let low = format!(
        "{} {}",
        source_name.to_ascii_lowercase(),
        units.keys().take(4).cloned().collect::<Vec<_>>().join(" ").to_ascii_lowercase()
    );
    if low.contains("-tc") || low.contains("tc_") || low.contains("top case") || low.contains("topcase") {
        return "Top Case".into();
    }
    if low.contains("-bc") || low.contains("bc_") || low.contains("bottom case") || low.contains("bottomcase") {
        return "Bottom Case".into();
    }
    let (mut ymin, mut ymax) = (f64::INFINITY, f64::NEG_INFINITY);
    for (_, ys, _) in units.values() {
        for &y in ys {
            if y.is_finite() {
                ymin = ymin.min(y);
                ymax = ymax.max(y);
            }
        }
    }
    if ymin.is_finite() && ymax.is_finite() && ymin < -110.0 && ymax <= 15.0 {
        "Top Case".into()
    } else {
        "Bottom Case".into()
    }
}

pub fn load_flatness(file_name: &str, sheet: Option<&str>, bytes: &[u8]) -> Result<FlatnessDataset, String> {
    let text = decode_text_auto(bytes);
    let text_up = text.to_ascii_uppercase();

    let (mode, units) = if text_up.contains(":BEGIN") && text_up.contains("LOCATION") {
        let u = parse_cmm_text(&text).ok_or_else(|| "Failed to parse CMM :BEGIN/:END blocks.".to_string())?;
        ("cmm", u)
    } else if text_up.contains("NEW COLUMN") && text_up.contains("SET VALUES") {
        let u = parse_jrp_text(&text, file_name).ok_or_else(|| "Failed to parse JMP .jrp columns.".to_string())?;
        ("jrp", u)
    } else if let Ok(mut wb) = open_workbook_auto_from_rs(Cursor::new(bytes)) {
        let sheets = wb.sheet_names().to_vec();
        let target = sheet
            .filter(|s| !s.is_empty() && sheets.iter().any(|n| n == s))
            .unwrap_or(&sheets[0])
            .to_string();
        let range = wb.worksheet_range(&target).map_err(|e| e.to_string())?;
        let grid = range_to_string_matrix(&range);
        let blob = grid.iter().take(40).map(|r| r.join("\t")).collect::<Vec<_>>().join("\n");
        if blob.to_ascii_uppercase().contains(":BEGIN") && blob.to_ascii_uppercase().contains("LOCATION") {
            let full = grid.iter().map(|r| r.join("\t")).collect::<Vec<_>>().join("\n");
            let u = parse_cmm_text(&full).ok_or_else(|| "Failed to parse CMM Excel sheet.".to_string())?;
            ("cmm", u)
        } else {
            parse_tabular_flatness_grid(&grid, file_name)?
        }
    } else {
        let tbl = parse_delimited_bytes(bytes, None, file_name)?;
        parse_tabular_flatness_table(&tbl, file_name)?
    };

    let case_type = detect_case_type(file_name, &units);
    let (default_nx, default_ny, x_domain, y_domain) = if case_type == "Top Case" {
        (6, 8, [-150.0, 150.0], [-200.0, 0.0])
    } else {
        (12, 8, [-150.0, 150.0], [-100.0, 100.0])
    };

    Ok(FlatnessDataset {
        mode: mode.into(),
        source_name: file_name.into(),
        case_type,
        units,
        default_nx,
        default_ny,
        x_domain,
        y_domain,
    })
}

fn parse_tabular_flatness_grid(
    grid: &[Vec<String>],
    source_name: &str,
) -> Result<(&'static str, XyzUnits), String> {
    if grid.is_empty() {
        return Err("Empty flatness sheet.".into());
    }
    let headers = &grid[0];
    let find_h = |cands: &[&str]| {
        headers.iter().position(|h| cands.iter().any(|c| h.trim().eq_ignore_ascii_case(c)))
    };
    if let (Some(xi), Some(yi), Some(zi)) = (
        find_h(&["x", "loc_x", "pos_x"]),
        find_h(&["y", "loc_y", "pos_y"]),
        find_h(&["z", "flatness", "data", "raw data", "value", "height"]),
    ) {
        let ui = find_h(&["sn", "unit", "unit_id", "serialnumber"]);
        let mut units: XyzUnits = IndexMap::new();
        for row in grid.iter().skip(1) {
            let (Some(x), Some(y), Some(z)) = (
                row.get(xi).and_then(|s| s.parse::<f64>().ok()),
                row.get(yi).and_then(|s| s.parse::<f64>().ok()),
                row.get(zi).and_then(|s| s.parse::<f64>().ok()),
            ) else { continue };
            let key = ui
                .and_then(|i| row.get(i))
                .map(|s| s.trim())
                .filter(|s| !s.is_empty())
                .unwrap_or(source_name)
                .to_string();
            let e = units.entry(key).or_default();
            e.0.push(x);
            e.1.push(y);
            e.2.push(z);
        }
        let mode = if units.len() > 1 { "multi_unit" } else { "xyz" };
        return Ok((mode, units));
    }

    let (mut xs, mut ys, mut zs) = (Vec::new(), Vec::new(), Vec::new());
    for (ri, row) in grid.iter().enumerate() {
        for (ci, cell) in row.iter().enumerate() {
            if let Ok(z) = cell.trim().parse::<f64>() {
                if z.is_finite() {
                    xs.push(ci as f64);
                    ys.push(ri as f64);
                    zs.push(z);
                }
            }
        }
    }
    if zs.is_empty() {
        return Err("No valid flatness points found in file.".into());
    }
    let mut u = IndexMap::new();
    u.insert(source_name.into(), (xs, ys, zs));
    Ok(("grid2d", u))
}

fn parse_tabular_flatness_table(
    tbl: &crate::table::DataTable,
    source_name: &str,
) -> Result<(&'static str, XyzUnits), String> {
    let mut grid = Vec::with_capacity(tbl.row_count + 1);
    grid.push(tbl.columns.iter().map(|c| c.name.clone()).collect());
    for r in 0..tbl.row_count {
        grid.push(tbl.columns.iter().map(|c| c.get_str(r)).collect());
    }
    parse_tabular_flatness_grid(&grid, source_name)
}

impl FlatnessDataset {
    pub fn meta(&self) -> FlatnessLoadMeta {
        let mut units = Vec::with_capacity(self.units.len() + 1);
        if self.units.len() > 1 {
            units.push("Mean (All Units)".to_string());
        }
        units.extend(self.units.keys().cloned());
        FlatnessLoadMeta {
            mode: self.mode.clone(),
            source_name: self.source_name.clone(),
            case_type: self.case_type.clone(),
            units,
            default_nx: self.default_nx,
            default_ny: self.default_ny,
            x_domain: self.x_domain,
            y_domain: self.y_domain,
        }
    }

    pub fn query(
        &self,
        unit: &str,
        case_type: &str,
        nx: usize,
        ny: usize,
        include_3d: bool,
        contour_levels: usize,
    ) -> Result<FlatnessQueryResult, String> {
        let nx = nx.clamp(2, 64);
        let ny = ny.clamp(2, 64);

        let mut xs = Vec::new();
        let mut ys = Vec::new();
        let mut zs = Vec::new();
        if unit == "Mean (All Units)" || unit.is_empty() {
            for (ux, uy, uz) in self.units.values() {
                xs.extend_from_slice(ux);
                ys.extend_from_slice(uy);
                zs.extend_from_slice(uz);
            }
        } else {
            let (ux, uy, uz) = self
                .units
                .get(unit)
                .ok_or_else(|| format!("Unknown flatness unit: {unit}"))?;
            xs.extend_from_slice(ux);
            ys.extend_from_slice(uy);
            zs.extend_from_slice(uz);
        }

        let is_top = case_type.to_ascii_lowercase().contains("top");
        let (x0, x1, y0, y1) = if self.mode == "grid2d" {
            let xmin = xs.iter().copied().fold(0.0f64, f64::min);
            let xmax = xs.iter().copied().fold(1.0f64, f64::max).max(xmin + 1.0);
            let ymin = ys.iter().copied().fold(0.0f64, f64::min);
            let ymax = ys.iter().copied().fold(1.0f64, f64::max).max(ymin + 1.0);
            (xmin, xmax, ymin, ymax)
        } else if is_top {
            (-150.0, 150.0, -200.0, 0.0)
        } else {
            (-150.0, 150.0, -100.0, 100.0)
        };

        let x_edges: Vec<f64> = (0..=nx).map(|i| x0 + (x1 - x0) * (i as f64 / nx as f64)).collect();
        let y_edges: Vec<f64> = (0..=ny).map(|i| y0 + (y1 - y0) * (i as f64 / ny as f64)).collect();

        let mut sums = vec![0.0f64; nx * ny];
        let mut cnts = vec![0usize; nx * ny];
        let mut finite_zs = Vec::new();
        for i in 0..zs.len() {
            let (x, y, z) = (xs[i], ys[i], zs[i]);
            if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                continue;
            }
            finite_zs.push(z);
            let xi = (((x - x0) / (x1 - x0)) * nx as f64).floor().clamp(0.0, (nx - 1) as f64) as usize;
            let yi = (((y - y0) / (y1 - y0)) * ny as f64).floor().clamp(0.0, (ny - 1) as f64) as usize;
            sums[yi * nx + xi] += z;
            cnts[yi * nx + xi] += 1;
        }

        let valid_count = finite_zs.len();
        let (z_min, z_max, mean, std) = if valid_count == 0 {
            (0.0, 0.0, 0.0, 0.0)
        } else {
            let mn = finite_zs.iter().copied().fold(f64::INFINITY, f64::min);
            let mx = finite_zs.iter().copied().fold(f64::NEG_INFINITY, f64::max);
            let mu = mean_f64(&finite_zs);
            let sd = if valid_count > 1 { var_two_pass(&finite_zs, mu, 1).sqrt() } else { 0.0 };
            (mn, mx, mu, sd)
        };

        let grid: Vec<Option<f64>> = (0..nx * ny)
            .map(|k| if cnts[k] > 0 { Some(sums[k] / cnts[k] as f64) } else { None })
            .collect();

        let mut contours = Vec::new();
        if contour_levels > 0 && valid_count > 0 && (z_max - z_min) > 1e-12 {
            let filled: Vec<f64> = grid.iter().map(|v| v.unwrap_or(f64::NAN)).collect();
            for li in 1..=contour_levels {
                let lvl = z_min + (z_max - z_min) * (li as f64 / (contour_levels + 1) as f64);
                let segs = marching_squares(&filled, nx, ny, &x_edges, &y_edges, lvl);
                if !segs.is_empty() {
                    contours.push(ContourLine { level: lvl, segments: segs });
                }
            }
        }

        let mesh_3d = if include_3d {
            Some(build_mesh_3d(&xs, &ys, &zs, (x0, x1, y0, y1), is_top))
        } else {
            None
        };

        Ok(FlatnessQueryResult {
            grid,
            x_edges,
            y_edges,
            z_min,
            z_max,
            flatness_pv: z_max - z_min,
            mean,
            std,
            valid_count,
            contours,
            mesh_3d,
        })
    }
}

fn marching_squares(z: &[f64], nx: usize, ny: usize, xe: &[f64], ye: &[f64], lvl: f64) -> Vec<[f64; 4]> {
    let mut segs = Vec::new();
    let interp = |a: f64, b: f64, pa: f64, pb: f64| -> f64 {
        let d = b - a;
        if d.abs() < 1e-15 { 0.5 * (pa + pb) } else { pa + ((lvl - a) / d).clamp(0.0, 1.0) * (pb - pa) }
    };
    for r in 0..ny.saturating_sub(1) {
        let yc0 = 0.5 * (ye[r] + ye[r + 1]);
        let yc1 = 0.5 * (ye[r + 1] + ye[r + 2]);
        for c in 0..nx.saturating_sub(1) {
            let xc0 = 0.5 * (xe[c] + xe[c + 1]);
            let xc1 = 0.5 * (xe[c + 1] + xe[c + 2]);
            let v00 = z[r * nx + c];
            let v10 = z[r * nx + c + 1];
            let v11 = z[(r + 1) * nx + c + 1];
            let v01 = z[(r + 1) * nx + c];
            if !v00.is_finite() || !v10.is_finite() || !v11.is_finite() || !v01.is_finite() {
                continue;
            }
            let pts: Vec<(f64, f64)> = [
                (v00, v10, (interp(v00, v10, xc0, xc1), yc0)),
                (v10, v11, (xc1, interp(v10, v11, yc0, yc1))),
                (v11, v01, (interp(v11, v01, xc1, xc0), yc1)),
                (v01, v00, (xc0, interp(v01, v00, yc1, yc0))),
            ]
            .into_iter()
            .filter_map(|(a, b, pt)| if (a < lvl) != (b < lvl) { Some(pt) } else { None })
            .collect();
            if pts.len() >= 2 {
                segs.push([pts[0].0, pts[0].1, pts[1].0, pts[1].1]);
                if pts.len() == 4 {
                    segs.push([pts[2].0, pts[2].1, pts[3].0, pts[3].1]);
                }
            }
        }
    }
    segs
}

fn build_mesh_3d(
    xs: &[f64],
    ys: &[f64],
    zs: &[f64],
    bounds: (f64, f64, f64, f64),
    is_top: bool,
) -> FlatnessMesh3D {
    let (x0, x1, y0, y1) = bounds;
    let nx = 60usize;
    let ny = 40usize;
    let pts: Vec<(f64, f64, f64)> = (0..zs.len())
        .filter(|&i| xs[i].is_finite() && ys[i].is_finite() && zs[i].is_finite())
        .map(|i| (xs[i], ys[i], zs[i]))
        .collect();
    let has_finite = !pts.is_empty();
    let mut z = Vec::with_capacity(nx * ny);
    for r in 0..ny {
        let gy = y0 + (y1 - y0) * (r as f64 / (ny - 1) as f64);
        for c in 0..nx {
            let gx = x0 + (x1 - x0) * (c as f64 / (nx - 1) as f64);
            let cutout = is_top
                && (((-130.0..=130.0).contains(&gx) && (-174.0..=-98.0).contains(&gy))
                    || ((-52.0..=52.0).contains(&gx) && (-76.0..=-24.0).contains(&gy)));
            if !has_finite || cutout {
                z.push(None);
                continue;
            }
            let mut wsum = 0.0;
            let mut vzsum = 0.0;
            let mut exact = None;
            for &(px, py, pz) in &pts {
                let d2 = (gx - px) * (gx - px) + (gy - py) * (gy - py);
                if d2 < 1e-6 {
                    exact = Some(pz);
                    break;
                }
                let w = 1.0 / d2;
                wsum += w;
                vzsum += w * pz;
            }
            z.push(exact.or_else(|| (wsum > 0.0).then_some(vzsum / wsum)));
        }
    }
    let rubber_feet = if is_top {
        Vec::new()
    } else {
        vec![[-132.0, -82.0], [132.0, -82.0], [-132.0, 82.0], [132.0, 82.0]]
    };
    FlatnessMesh3D { nx, ny, x0, x1, y0, y1, z, has_finite, rubber_feet }
}

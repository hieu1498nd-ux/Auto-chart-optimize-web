use aco_core::clean::{clean_numeric_slice, deduplicate_indices, normalize_unit_key_into, DedupMode};
use aco_core::geometry::{
    hexbin_aggregate, hit_test_nearest, lttb_downsample, oos_envelope_decimate, points_in_box,
    points_in_polygon, spatial_bucket_2d,
};
use aco_core::io::{
    export_csv_bytes, export_pptx_bytes, export_xlsx_bytes, generate_demo_table, list_excel_sheets,
    parse_delimited_bytes, parse_excel_bytes, PptxSlide,
};
use aco_core::stats::{
    cpk_stats, cubic_spline_smooth, describe, empirical_cdf, exponential_smoothing,
    get_spc_constants, group_summary, histogram_bins, imr_chart, kde_1d, kde_2d, loess_smooth,
    moving_average, ols_linear, variability_stats, xbar_r_chart_fixed, xbar_r_chart_grouped,
    HistRule,
};
use aco_core::table::{
    ChartRequest, ChartZones, StackKeepMode, TabulateRequest, TABULATE_STATISTICS,
};

#[test]
fn test_stats_edge_and_basic() {
    let empty = describe(&[], 1);
    assert_eq!(empty.n, 0);
    assert!(empty.mean.is_nan());

    let d = describe(&[1.0, 2.0, 3.0, 4.0, 5.0, f64::NAN, f64::INFINITY], 1);
    assert_eq!(d.n, 5);
    assert_eq!(d.n_missing, 2);
    assert!((d.mean - 3.0).abs() < 1e-12);
    assert!((d.median - 3.0).abs() < 1e-12);
    assert!((d.var - 2.5).abs() < 1e-12);

    let gs = group_summary(&[1.0, 3.0, 10.0, 20.0], &[0, 0, 1, 1], 2);
    assert_eq!(gs.count, vec![2, 2]);
    assert!((gs.mean[0] - 2.0).abs() < 1e-12);
    assert!((gs.mean[1] - 15.0).abs() < 1e-12);

    let x: Vec<f64> = (0..50).map(|i| i as f64).collect();
    let y: Vec<f64> = x.iter().map(|&v| 2.0 * v + 1.0).collect();
    let ols = ols_linear(&x, &y, 10);
    assert!((ols.slope - 2.0).abs() < 1e-12);
    assert!((ols.intercept - 1.0).abs() < 1e-12);
    assert!((ols.r_squared - 1.0).abs() < 1e-12);

    assert_eq!(moving_average(&[1.0, 2.0, 3.0], 1), vec![1.0, 2.0, 3.0]);
    assert_eq!(exponential_smoothing(&[], 0.3).len(), 0);
    let (lx, ly) = loess_smooth(&x, &y, 0.3, 20, 1);
    assert_eq!(lx.len(), 20);
    assert!((ly[10] - (2.0 * lx[10] + 1.0)).abs() < 1e-6);

    let (sx, sy) = cubic_spline_smooth(&x, &y, 8, 25);
    assert_eq!(sx.len(), 25);
    assert!((sy[12] - (2.0 * sx[12] + 1.0)).abs() < 1e-6);

    let (hc, he) = histogram_bins(&y, HistRule::Fd);
    assert_eq!(hc.iter().sum::<i64>(), 50);
    assert_eq!(he.len(), hc.len() + 1);

    let (kx, kd) = kde_1d(&y, 32, None, "silverman");
    assert_eq!(kx.len(), 32);
    assert!(kd.iter().all(|&v| v >= 0.0));

    let (_, _, kz) = kde_2d(&x, &y, 12, None);
    assert_eq!(kz.len(), 144);

    let (ex, ey) = empirical_cdf(&[3.0, 1.0, 2.0]);
    assert_eq!(ex, vec![1.0, 2.0, 3.0]);
    assert!((ey[2] - 1.0).abs() < 1e-12);

    let (a2, _, _, d2) = get_spc_constants(5);
    assert!((a2 - 0.577).abs() < 1e-12);
    assert!((d2 - 2.326).abs() < 1e-12);
    let (a2_big, _, _, _) = get_spc_constants(30);
    assert!(a2_big > 0.0 && a2_big.is_finite());

    let xr = xbar_r_chart_fixed(&y, 5);
    assert_eq!(xr.counts.len(), 10);
    let xrg = xbar_r_chart_grouped(&[1.0, 2.0, 5.0, 6.0], &["B", "B", "A", "A"]);
    assert_eq!(xrg.subgroup_labels, vec!["B", "A"]);

    let imr = imr_chart(&y);
    assert_eq!(imr.moving_ranges.len(), 49);

    let vr = variability_stats(
        &[1.0, 2.0, 3.0, 4.0],
        &[vec!["V2", "V2", "V1", "V1"], vec!["L1", "L1", "L1", "L1"]],
    );
    assert_eq!(vr.cell_labels, vec!["V1 | L1", "V2 | L1"]);

    let cpk = cpk_stats(&[9.9, 10.0, 10.1, 10.3], Some(9.8), Some(10.2));
    assert_eq!(cpk.oos_count, 1);
    assert!((cpk.oos_pct - 25.0).abs() < 1e-12);
}

#[test]
fn test_geometry() {
    let x: Vec<f64> = (0..100).map(|i| i as f64).collect();
    let y: Vec<f64> = x.iter().map(|&v| (v * 0.2).sin()).collect();
    let idx = lttb_downsample(&x, &y, 15);
    assert_eq!(idx.len(), 15);
    assert_eq!(idx[0], 0);
    assert_eq!(idx[14], 99);

    let dec = oos_envelope_decimate(&x, &y, 40, Some(-0.9), Some(0.9), None, 20, 20);
    assert!(dec.len() <= 100);
    for (i, &yv) in y.iter().enumerate() {
        if !(-0.9..=0.9).contains(&yv) {
            assert!(dec.contains(&(i as i64)));
        }
    }

    let (grid, xe, ye) = spatial_bucket_2d(&x, &y, 10, 10, None, "count");
    assert_eq!(xe.len(), 11);
    assert_eq!(ye.len(), 11);
    assert!((grid.iter().sum::<f64>() - 100.0).abs() < 1e-12);

    let (hx, _, hc) = hexbin_aggregate(&x, &y, 10);
    assert_eq!(hx.len(), hc.len());
    assert!((hc.iter().sum::<f64>() - 100.0).abs() < 1e-12);

    let b = points_in_box(&[0.0, 5.0, 10.0], &[0.0, 5.0, 10.0], 2.0, 2.0, 6.0, 6.0);
    assert_eq!(b, vec![false, true, false]);

    let p = points_in_polygon(
        &[0.5, 2.0],
        &[0.5, 2.0],
        &[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)],
    );
    assert_eq!(p, vec![true, false]);

    assert_eq!(
        hit_test_nearest(&[0.0, 10.0], &[0.0, 10.0], 9.8, 10.1, 1.0, 1.0, 1.0),
        Some(1)
    );
}

#[test]
fn test_clean_and_dedup() {
    let mut buf = String::new();
    normalize_unit_key_into("  sn-001.00 ", &mut buf);
    assert_eq!(buf, "SN001");
    normalize_unit_key_into("12.30", &mut buf);
    assert_eq!(buf, "1230");

    let keys = ["SN-1", "sn1.0", "", "SN-2", "SN-1", "   "];
    let fails = [false, true, false, false, false, false];
    let keep = deduplicate_indices(&keys, &fails, DedupMode::KeepLastNg);
    assert_eq!(keep, vec![1, 2, 3, 5]);

    let mut vals = vec![1.0, -1.0, 99999.0, 999.0, f64::INFINITY];
    let cleaned = clean_numeric_slice(&mut vals, Some(&[0.0, 10.0]), &[-1.0]);
    assert_eq!(cleaned, 4);
    assert!((vals[0] - 1.0).abs() < 1e-12);
    assert!(vals[1..].iter().all(|v| v.is_nan()));
}

#[test]
fn test_multi_stack_invariants_tabulate_and_io() {
    let mut t = generate_demo_table(500);
    let rep = t.clean_sentinels("");
    let _ = rep.total_cleaned;

    let (deduped, drep) = t.deduplicate("SN", "Keep last + NG").unwrap();
    assert!(drep.kept_rows <= drep.original_rows);

    // 1st stack (Keep All default)
    let s1 = deduped
        .stack(
            &["Dim_A".into(), "Dim_B".into()],
            "Label",
            "Data",
            StackKeepMode::KeepAll,
            &[],
            "S1",
        )
        .unwrap();
    assert_eq!(s1.stack_depth, 1);
    assert!(s1.col("Label").is_some());
    assert!(s1.col("Data").is_some());
    assert!(s1.col("Dim_C").is_some());

    // 2nd stack (Keep All default, must NOT overwrite Label/Data!)
    let s2 = s1
        .stack(
            &["Dim_C".into(), "Gap_1".into()],
            "Label",
            "Data",
            StackKeepMode::KeepAll,
            &[],
            "S2",
        )
        .unwrap();
    assert_eq!(s2.stack_depth, 2);
    assert!(s2.col("Label").is_some());
    assert!(s2.col("Data").is_some());
    assert!(s2.col("Label 2").is_some());
    assert!(s2.col("Data 2").is_some());
    assert_eq!(s2.row_count, s1.row_count * 2);

    // Tabulate all 22 stats
    let tab = s1
        .tabulate(&TabulateRequest {
            row_cols: vec!["Vendor".into()],
            col_cols: vec![],
            analysis_cols: vec!["Data".into()],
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
        })
        .unwrap();
    assert_eq!(tab.headers.len(), 1 + TABULATE_STATISTICS.len());
    assert_eq!(tab.rows.len(), 3);

    // Chart query
    let (meta, bin) = s1
        .query_chart(&ChartRequest {
            zones: ChartZones {
                x: Some("Label".into()),
                y: Some("Data".into()),
                overlay: Some("Vendor".into()),
                ..Default::default()
            },
            elements: vec!["Points".into(), "Box Plot".into(), "Smoother (LOESS)".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 1000,
            show_specs: true,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: Default::default(),
            caption_options: Default::default(),
            control_options: Default::default(),
        })
        .unwrap();
    assert!(!meta.panels.is_empty());
    assert!(!bin.is_empty());
    assert!(!meta.panels[0].spec_lines.usl.is_empty());

    // CSV roundtrip
    let csv = export_csv_bytes(&deduped, false);
    let parsed_csv = parse_delimited_bytes(&csv, None, "Roundtrip").unwrap();
    assert_eq!(parsed_csv.row_count, deduped.row_count);

    // XLSX write + calamine read roundtrip
    let xlsx = export_xlsx_bytes(&deduped, Some(&tab)).unwrap();
    let sheets = list_excel_sheets(&xlsx).unwrap();
    assert_eq!(sheets, vec!["Data", "Tabulate"]);
    let parsed_xlsx = parse_excel_bytes(&xlsx, Some("Data"), "XlsxRT").unwrap();
    assert_eq!(parsed_xlsx.row_count, deduped.row_count);

    // Embedded limit row parsing in CSV
    let csv_with_spec = b"SN,Dim_X,Dim_Y\nUSL,10.5,20.5\nLSL,9.5,19.5\nSN1,10.0,20.0\nSN2,10.2,19.8\n";
    let t_spec = parse_delimited_bytes(csv_with_spec, Some(b','), "SpecTest").unwrap();
    assert_eq!(t_spec.row_count, 2);
    assert_eq!(t_spec.specs.get("Dim_X").unwrap().usl, Some(10.5));
    assert_eq!(t_spec.specs.get("Dim_Y").unwrap().lsl, Some(19.5));

    // PPTX write (minimal 1x1 PNG)
    let tiny_png: Vec<u8> = vec![
        137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 1, 0, 0, 0, 1, 8,
        6, 0, 0, 0, 31, 21, 196, 137, 0, 0, 0, 13, 73, 68, 65, 84, 120, 156, 99, 248, 207, 192,
        240, 31, 0, 5, 0, 1, 255, 137, 153, 61, 29, 0, 0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130,
    ];
    let pptx = export_pptx_bytes(&[PptxSlide {
        title: "Test Slide".into(),
        subtitle: "Sub".into(),
        png_bytes: tiny_png,
    }])
    .unwrap();
    assert!(pptx.starts_with(b"PK"));
}

// Helper to build minimal in-memory XLSX workbooks (with optional merged cells) for testing Templates 1-4.
fn build_test_xlsx(sheet_name: &str, rows: &[Vec<&str>], merges: &[&str]) -> Vec<u8> {
    use std::io::{Cursor, Write};
    use zip::write::SimpleFileOptions;
    use zip::{CompressionMethod, ZipWriter};

    fn col_ltr(mut idx: usize) -> String {
        let mut buf = Vec::new();
        loop {
            buf.push((b'A' + (idx % 26) as u8) as char);
            if idx < 26 {
                break;
            }
            idx = idx / 26 - 1;
        }
        buf.into_iter().rev().collect()
    }
    fn esc(s: &str) -> String {
        s.replace('&', "&amp;")
            .replace('<', "&lt;")
            .replace('>', "&gt;")
    }

    let mut cur = Cursor::new(Vec::new());
    let opts = SimpleFileOptions::default().compression_method(CompressionMethod::Deflated);
    let mut zw = ZipWriter::new(&mut cur);

    zw.start_file("[Content_Types].xml", opts).unwrap();
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>"#,
    )
    .unwrap();

    zw.start_file("_rels/.rels", opts).unwrap();
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"#,
    )
    .unwrap();

    zw.start_file("xl/workbook.xml", opts).unwrap();
    zw.write_all(
        format!(
            r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets><sheet name="{}" sheetId="1" r:id="rId1"/></sheets>
</workbook>"#,
            esc(sheet_name)
        )
        .as_bytes(),
    )
    .unwrap();

    zw.start_file("xl/_rels/workbook.xml.rels", opts).unwrap();
    zw.write_all(
        br#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>"#,
    )
    .unwrap();

    let mut xml = String::from(
        r#"<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>"#,
    );
    for (ri, row) in rows.iter().enumerate() {
        let rnum = ri + 1;
        xml.push_str(&format!(r#"<row r="{rnum}">"#));
        for (ci, &val) in row.iter().enumerate() {
            if val.is_empty() {
                continue;
            }
            let rref = format!("{}{rnum}", col_ltr(ci));
            xml.push_str(&format!(
                r#"<c r="{rref}" t="inlineStr"><is><t xml:space="preserve">{}</t></is></c>"#,
                esc(val)
            ));
        }
        xml.push_str("</row>");
    }
    xml.push_str("</sheetData>");
    if !merges.is_empty() {
        xml.push_str(&format!(r#"<mergeCells count="{}">"#, merges.len()));
        for m in merges {
            xml.push_str(&format!(r#"<mergeCell ref="{m}"/>"#));
        }
        xml.push_str("</mergeCells>");
    }
    xml.push_str("</worksheet>");

    zw.start_file("xl/worksheets/sheet1.xml", opts).unwrap();
    zw.write_all(xml.as_bytes()).unwrap();
    zw.finish().unwrap();
    cur.into_inner()
}

#[test]
fn test_template1_insight_raw_sentinels_and_leading_zeros() {
    use aco_core::io::{parse_excel_bytes_opts, preview_excel_rows};

    let rows = vec![
        vec!["Project Banner Metadata", "", "", "", "", ""],
        vec!["SerialNumber", "BatchCode", "Config", "Dim_A", "Cycle_Count", "Dim_A"],
        vec!["USL", "", "", "0.35", "", ""],
        vec!["Nominal", "", "", "0.15", "", ""],
        vec!["LSL", "", "", "0.00", "", ""],
        vec!["----->", "", "", "", "", ""],
        vec!["UNIT_001", "0042", "CFG-A", "0.15", "1200", "1.0"],
        vec!["UNIT_002", "0007", "CFG-A", "999", "999", "2.0"],
        vec!["UNIT_003", "00123", "CFG-B", "123456789", "1300", "3.0"],
        vec!["UNIT_004", "0099", "CFG-B", "0.20", "1400", "4.0"],
        vec!["UNIT_005", "0100", "CFG-B", "0.50", "1500", "5.0"],
    ];
    let xlsx = build_test_xlsx("Raw", &rows, &[]);

    let prev = preview_excel_rows(&xlsx, Some("Raw"), 50, 30).unwrap();
    assert_eq!(prev.suggested_header_row, 2);
    assert_eq!(prev.detected_limits.get("Dim_A").unwrap().usl, Some(0.35));
    assert_eq!(prev.detected_limits.get("Dim_A").unwrap().nominal, Some(0.15));
    assert_eq!(prev.detected_limits.get("Dim_A").unwrap().lsl, Some(0.0));

    let (tbl, cleaned, lim_cnt) =
        parse_excel_bytes_opts(&xlsx, Some("Raw"), "T1", Some(2), true, "").unwrap();
    assert_eq!(tbl.row_count, 5, "arrow row '----->' and limit rows must be stripped");
    assert_eq!(lim_cnt, 1);
    assert_eq!(cleaned, 2, "999 and 123456789 scrubbed in Dim_A, 999 preserved in Cycle_Count");

    // Duplicate header deduplicated as Dim_A and Dim_A.1
    assert!(tbl.col("Dim_A").is_some());
    assert!(tbl.col("Dim_A.1").is_some());

    // Leading zeros preserved as categorical string
    let batch = tbl.col("BatchCode").unwrap();
    assert!(!batch.is_numeric());
    assert_eq!(batch.get_str(0), "0042");
    assert_eq!(batch.get_str(1), "0007");
    assert_eq!(batch.get_str(2), "00123");

    // Scale-guarded sentinel: 999 scrubbed in Dim_A (median < 100), preserved in Cycle_Count (median >= 100)
    let dim_a = tbl.col("Dim_A").unwrap();
    assert!(dim_a.get_f64(1).is_nan(), "999 in low-magnitude Dim_A must be NaN");
    assert!(dim_a.get_f64(2).is_nan(), "123456789 always scrubbed");
    let cc = tbl.col("Cycle_Count").unwrap();
    assert!((cc.get_f64(1) - 999.0).abs() < 1e-12, "999 in high-magnitude Cycle_Count must be preserved");

    // Viewport fail_cells & fail_only check (row 4 has Dim_A = 0.50 > USL 0.35)
    let (tot_fail, _, _, idxs_fail, fcells) =
        tbl.viewport_rows_ext(0, 50, &[], None, None, true);
    assert_eq!(tot_fail, 1);
    assert_eq!(idxs_fail, vec![4]);
    assert_eq!(fcells[0], vec![3]);
}

#[test]
fn test_template2_pe_limit_column_and_blank_header() {
    use aco_core::io::parse_excel_bytes_opts;

    let rows = vec![
        vec!["SN", "Limit", "20AA", "20AB", ""],
        vec!["-", "USL(mm)", "0.40", "0.45", ""],
        vec!["-", "Nominal", "0.20", "0.22", ""],
        vec!["-", "LSL(mm)", "0.00", "0.05", ""],
        vec!["UNIT_A", "", "0.19", "0.21", "note"],
        vec!["UNIT_B", "", "0.25", "0.23", "ok"],
    ];
    let xlsx = build_test_xlsx("PE", &rows, &[]);
    let (tbl, _, lim_cnt) =
        parse_excel_bytes_opts(&xlsx, Some("PE"), "T2", Some(1), true, "").unwrap();
    assert_eq!(tbl.row_count, 2);
    assert_eq!(lim_cnt, 2);
    assert!(tbl.col("Unnamed: 4").is_some());
    assert_eq!(tbl.specs.get("20AA").unwrap().usl, Some(0.40));
    assert_eq!(tbl.specs.get("20AB").unwrap().nominal, Some(0.22));
    assert_eq!(tbl.specs.get("20AA").unwrap().lsl, Some(0.00));
}

#[test]
fn test_template3_mapping_and_prefix_stripping() {
    use aco_core::io::{export_csv_bytes, export_xlsx_bytes, parse_delimited_bytes};
    use aco_core::mapping::{
        auto_map_units, detect_vendor_columns, indel_similarity_ratio, normalize_fuzzy_threshold,
    };

    assert!((indel_similarity_ratio("UNIT001", "UNIT001") - 100.0).abs() < 1e-12);
    assert!((indel_similarity_ratio("UNIT001", "UNIT00X") - (200.0 * 6.0 / 14.0)).abs() < 1e-9);
    assert!((normalize_fuzzy_threshold(0.85).unwrap() - 85.0).abs() < 1e-12);
    assert!((normalize_fuzzy_threshold(85.0).unwrap() - 85.0).abs() < 1e-12);

    let unit_csv = b"Raw: SN,Raw: Dim_A\nUSL,10.5\nUNIT001,10.0\nUNIT002,10.2\nUNIT003X,10.3\n";
    let unit_tbl = parse_delimited_bytes(unit_csv, Some(b','), "Units").unwrap();

    let ml_csv = b"ML: SN,ML: Top Case Vendor,Notes\nUNIT-001,Vendor A,first\nUNIT-001,Vendor Z,dup\nUNIT-002,Vendor B,ok\nUNIT-003,Vendor C,typo_target\n";
    let ml_tbl = parse_delimited_bytes(ml_csv, Some(b','), "ML").unwrap();

    let vcols = detect_vendor_columns(&ml_tbl);
    assert_eq!(vcols, vec!["ML: Top Case Vendor"]);

    let (mapped, rep) = auto_map_units(
        &unit_tbl,
        &ml_tbl,
        None,
        None,
        Some(&vcols),
        true,
        0.85,
        Some("Keep first"),
        "Mapped",
    )
    .unwrap();
    assert_eq!(rep.exact_matches, 2);
    assert_eq!(rep.fuzzy_matches, 1);
    assert_eq!(rep.matched_rows, 3);
    assert!(mapped.col("SN").is_some(), "Raw: prefix stripped");
    assert!(mapped.col("Top Case Vendor").is_some(), "ML: prefix stripped");
    assert_eq!(mapped.col("Top Case Vendor").unwrap().get_str(0), "Vendor A");
    assert_eq!(mapped.col("Top Case Vendor").unwrap().get_str(2), "Vendor C");
    assert_eq!(mapped.specs.get("Dim_A").unwrap().usl, Some(10.5));

    // Export CSV/XLSX strips display prefixes even on unmapped tables
    let csv = export_csv_bytes(&ml_tbl, false);
    let first_line = std::str::from_utf8(&csv).unwrap().lines().next().unwrap();
    assert_eq!(first_line, "SN,Top Case Vendor,Notes");

    let xlsx = export_xlsx_bytes(&ml_tbl, None).unwrap();
    let rt = parse_excel_bytes(&xlsx, Some("Data"), "RT").unwrap();
    assert_eq!(rt.columns[0].name, "SN");
    assert_eq!(rt.columns[1].name, "Top Case Vendor");
}

#[test]
fn test_template4_2part_build_matrix_merges_and_mapping() {
    use aco_core::bm::parse_bm_bytes;
    use aco_core::io::parse_delimited_bytes;
    use aco_core::mapping::map_build_matrix;

    // Row 1: Table 1 Configs
    // Row 2: Build Date attr
    // Row 3: Product Variant (stops Table 1)
    // Row 4: Table 2 Header (Component | Vendor | CFG-A | CFG-B | Notes | Extra)
    // Row 5: Wide banner merge A5:F5 (must be skipped!)
    // Row 6-7: Vertically merged Component A6:A7 ("Top Case") with two active vendors in CFG-A -> "Alpha | Beta"
    // Row 8: "Bottom Case" with "no stuff" / "TBD" ignored
    let rows = vec![
        vec!["Configs", "", "CFG-A", "CFG-B", "", ""],
        vec!["Build Date", "", "2026-01", "2026-02", "", ""],
        vec!["Product Variant", "", "PV1", "PV2", "", ""],
        vec!["Component", "Vendor", "CFG-A", "CFG-B", "Notes", "Extra"],
        vec!["SECTION BANNER", "", "", "", "", ""],
        vec!["Top Case", "Alpha", "1", "no stuff", "", ""],
        vec!["", "Beta", "2", "1", "", ""],
        vec!["Bottom Case", "Gamma", "TBD", "1", "", ""],
    ];
    let merges = vec!["A5:F5", "A6:A7"];
    let xlsx = build_test_xlsx("FATP", &rows, &merges);

    let (bm_tbl, info) = parse_bm_bytes(&xlsx, Some("FATP"), "BM", "both").unwrap();
    assert!(info.has_table1);
    assert!(info.has_table2);
    assert!(!info.is_legacy);
    assert_eq!(info.config_names, vec!["CFG-A", "CFG-B"]);
    assert_eq!(info.components, vec!["Top Case", "Bottom Case"]);
    assert_eq!(bm_tbl.row_count, 2);

    let tc = bm_tbl.col("Top Case").unwrap();
    assert_eq!(tc.get_str(0), "Alpha | Beta");
    assert_eq!(tc.get_str(1), "Beta");

    let bc = bm_tbl.col("Bottom Case").unwrap();
    assert_eq!(bc.get_str(0), "");
    assert_eq!(bc.get_str(1), "Gamma");

    // Map onto measurement table
    let data = parse_delimited_bytes(
        b"SN,Config,Dim_A\nUSL, ,1.0\nS1,CFG-A,0.5\nS2,cfg-b,0.6\n",
        Some(b','),
        "Data",
    )
    .unwrap();
    let (joined, rep) = map_build_matrix(&data, &bm_tbl, None, None, "Joined").unwrap();
    assert_eq!(rep.matched_rows, 2);
    assert_eq!(joined.col("Top Case").unwrap().get_str(0), "Alpha | Beta");
    assert_eq!(joined.specs.get("Dim_A").unwrap().usl, Some(1.0));
}

#[test]
fn test_ops_formula_bin_standardize_and_table_ops() {
    use aco_core::ops::{
        add_formula_column, concat_tables, convert_column_type, join_tables, make_binning_column,
        select_where, sort_table, split_table, standardize_column, subset_table, summary_table,
        transpose_table,
    };
    use aco_core::table::{ModelingType, ROW_LABELED};

    let mut t = generate_demo_table(60);
    // Formula AST: arithmetic, zero-div -> NaN, where, col(), _row_, exp clamp
    add_formula_column(&mut t, "Calc", r#"col("Dim_A") * 2 + 1"#).unwrap();
    let a0 = t.col("Dim_A").unwrap().get_f64(0);
    assert!((t.col("Calc").unwrap().get_f64(0) - (a0 * 2.0 + 1.0)).abs() < 1e-12);

    add_formula_column(&mut t, "ZeroDiv", "Dim_A / 0").unwrap();
    assert!(t.col("ZeroDiv").unwrap().get_f64(0).is_nan());

    add_formula_column(&mut t, "BigExp", "exp(101)").unwrap();
    assert!(t.col("BigExp").unwrap().get_f64(0).is_nan());

    add_formula_column(&mut t, "RowTag", r#"where(_row_ <= 5, "HEAD", "TAIL")"#).unwrap();
    assert_eq!(t.col("RowTag").unwrap().get_str(0), "HEAD");
    assert_eq!(t.col("RowTag").unwrap().get_str(10), "TAIL");

    add_formula_column(&mut t, "Z_Formula", "zscore(Dim_A)").unwrap();
    let std_col = standardize_column(&mut t, "Dim_A", Some("Z_Std"), "zscore").unwrap();
    assert_eq!(std_col, "Z_Std");
    assert!(
        (t.col("Z_Formula").unwrap().get_f64(0) - t.col("Z_Std").unwrap().get_f64(0)).abs() < 1e-12
    );

    // Binning -> Ordinal
    let bcol = make_binning_column(&mut t, "Dim_A", Some("Dim_A_Bin"), "quantile", 4, None, None)
        .unwrap();
    assert_eq!(
        t.col(&bcol).unwrap().resolved_modeling_type(),
        ModelingType::Ordinal
    );

    // Convert dtype Numeric <-> Character
    convert_column_type(&mut t, "Calc", "Character").unwrap();
    assert!(!t.col("Calc").unwrap().is_numeric());
    convert_column_type(&mut t, "Calc", "Numeric").unwrap();
    assert!(t.col("Calc").unwrap().is_numeric());

    // select_where + ROW_LABELED
    let (matched, sel, _, _, _) = select_where(&mut t, "_row_ <= 4", "replace").unwrap();
    assert_eq!(matched, 4);
    assert_eq!(sel, 4);
    let (_, _, _, lbl) = t.update_row_state("label_selected", &[]);
    assert_eq!(lbl, 4);
    assert_eq!(t.row_state[0] & ROW_LABELED, ROW_LABELED);
    let (_, _, _, lbl2) = t.update_row_state("unlabel_selected", &[]);
    assert_eq!(lbl2, 0);

    // Subset, Sort, Concat, Join, Summary, Transpose, Split (all propagate specs)
    let sub = subset_table(&t, None, true, false, None, "Sub");
    assert_eq!(sub.row_count, 4);
    assert!(sub.specs.contains_key("Dim_A"));

    let sorted = sort_table(&sub, &["Dim_A".into()], false, "Sorted").unwrap();
    assert!(sorted.col("Dim_A").unwrap().get_f64(0) >= sorted.col("Dim_A").unwrap().get_f64(3));

    let cat = concat_tables(&[&sub, &sorted], "Cat").unwrap();
    assert_eq!(cat.row_count, 8);
    assert!(cat.specs.contains_key("Dim_A"));

    let sum = summary_table(
        &sub,
        &["Vendor".into()],
        &["Dim_A".into()],
        &["count".into(), "mean".into(), "std".into()],
        "Sum",
    )
    .unwrap();
    assert!(sum.specs.contains_key("Dim_A"));
    assert!(sum.col("MEAN(Dim_A)").is_some());

    let joined = join_tables(&sub, &sum, "Vendor", "Vendor", "left", "Joined").unwrap();
    assert_eq!(joined.row_count, 4);
    assert!(joined.specs.contains_key("Dim_A"));

    let tr = transpose_table(&sub, Some("SN"), Some(&["Dim_A".into(), "Dim_B".into()]), "Tr");
    assert_eq!(tr.row_count, 2);
    assert!(tr.specs.contains_key("Dim_A"));

    // Multi-stack 1st -> 2nd -> 3rd with options & specs propagation
    let s1 = sub
        .stack_with_options(
            &["Dim_A".into(), "Dim_B".into()],
            "Label",
            "Data",
            StackKeepMode::KeepAll,
            &[],
            "S1",
            false,
            false,
            "first",
        )
        .unwrap();
    assert_eq!(s1.columns[0].name, "Label");
    assert_eq!(s1.columns[1].name, "Data");
    assert_eq!(s1.col("Label").unwrap().get_str(0), "Dim_A");
    assert_eq!(s1.col("Label").unwrap().get_str(1), "Dim_A");

    let s2 = s1
        .stack_with_options(
            &["Dim_C".into(), "Gap_1".into()],
            "Label",
            "Data",
            StackKeepMode::KeepAll,
            &[],
            "S2",
            true,
            true,
            "last",
        )
        .unwrap();
    assert!(s2.col("Label 2").is_some());
    assert!(s2.col("Data 2").is_some());
    assert!(s2.specs.contains_key("Dim_A"));

    let s3 = s2
        .stack(
            &["Gap_2".into(), "Flatness".into()],
            "Label",
            "Data",
            StackKeepMode::KeepAll,
            &[],
            "S3",
        )
        .unwrap();
    assert!(s3.col("Label 3").is_some());
    assert!(s3.col("Data 3").is_some());
    assert!(s3.specs.contains_key("Dim_A"));

    let sp = split_table(&s1, "Label", "Data", &["SN".into()], "first", "Split").unwrap();
    assert!(sp.col("Dim_A").is_some());
    assert!(sp.col("Dim_B").is_some());
    assert!(sp.specs.contains_key("Dim_A"));
}

#[test]
fn test_spec_parser_cos_recovery_and_formula() {
    use aco_core::spec_parser::{evaluate_spec_formula, expand_cos_codes, parse_spec_table_text};

    assert_eq!(evaluate_spec_formula("=0.56+0.44"), Some(1.0));
    assert_eq!(evaluate_spec_formula("=1/0"), None);
    assert_eq!(evaluate_spec_formula("=2**101"), None);
    assert_eq!(evaluate_spec_formula("0.25"), Some(0.25));

    // OCR confusion recovery for both prefixed rows and standalone "|1BU | -ICG"
    assert_eq!(expand_cos_codes("|1BU | -ICG", None), vec![("11BU".into(), "11CG".into())]);
    assert_eq!(
        expand_cos_codes("11BA-11BM:1180 | - IICG", None),
        vec![("11BA".into(), "11BM".into()), ("11BU".into(), "11CG".into())]
    );

    let sample = "COS # | Nominal | +TOL | -TOL\n11BA-11BM:|1BU | -ICG | -0.01 | 0.14 | 0.17\n";
    let parsed = parse_spec_table_text(sample, "auto", None);
    assert_eq!(parsed.rows.len(), 2);
    assert_eq!(parsed.rows[1].start_point, "11BU");
    assert_eq!(parsed.rows[1].end_point, "11CG");
    assert_eq!(parsed.rows[1].usl, "0.13");
    assert_eq!(parsed.rows[1].target, "-0.01");
    assert_eq!(parsed.rows[1].lsl, "-0.18");

    let minus_sample = "COS # | -TOL | Nominal | +TOL\n11AA-11AC | 0.05 | 0.20 | 0.10\n";
    let parsed2 = parse_spec_table_text(minus_sample, "auto", None);
    assert_eq!(parsed2.rows[0].lsl, "0.15");
    assert_eq!(parsed2.rows[0].target, "0.2");
    assert_eq!(parsed2.rows[0].usl, "0.3");
}

#[test]
fn test_phase2_all_21_elements_wrap_page_and_size() {
    use aco_core::table::{LineOptions, SmootherOptions};

    let t = generate_demo_table(180);
    let base_req = |elements: Vec<&str>| ChartRequest {
        zones: ChartZones {
            x: Some("Station".into()),
            y: Some("Dim_A".into()),
            overlay: Some("Vendor".into()),
            size: Some("Gap_1".into()),
            ..Default::default()
        },
        elements: elements.into_iter().map(String::from).collect(),
        filters: vec![],
        filter_combinator: "AND".into(),
        page_value: None,
        max_points: 2000,
        show_specs: true,
        spec_override: None,
        box_options: Default::default(),
        smoother_options: SmootherOptions { kind: "spline".into(), span: 0.35 },
        line_options: LineOptions::default(),
        caption_options: Default::default(),
        control_options: Default::default(),
    };

    // Numeric X elements + aligned size binary buffer
    let mut num_req = base_req(vec![
        "Points", "Smoother", "Line of Fit", "Ellipse", "Contour",
        "Line", "Bar", "Area", "Box Plot", "Histogram", "Heatmap",
        "Pie", "Treemap", "Mosaic", "Caption Box (Per Factor)",
        "Violin", "CDF", "Hexbin", "Variability", "Control Chart (Xbar-R)",
    ]);
    num_req.zones.x = Some("Dim_B".into());
    let (meta, bin) = t.query_chart(&num_req).unwrap();
    let p = &meta.panels[0];
    assert!(meta.size_byte_offset.is_some());
    assert_eq!(meta.size_byte_offset.unwrap() % 4, 0, "size offset must be 4-byte aligned");
    assert_eq!(bin.len(), meta.size_byte_offset.unwrap() + meta.total_points_rendered * 4);
    assert!(p.curves.iter().any(|c| c.kind == "spline"));
    assert!(p.curves.iter().any(|c| c.kind == "ols"));
    assert!(p.curves.iter().any(|c| c.kind == "area"));
    assert!(p.curves.iter().any(|c| c.kind == "cdf"));
    assert!(p.curves.iter().any(|c| c.kind == "line"));
    assert!(!p.ellipses.is_empty());
    assert!(p.contours.is_some());
    assert!(!p.bars.is_empty());
    assert!(!p.boxes.is_empty());
    assert!(!p.histograms.is_empty());
    assert!(p.heatmap.is_some());
    assert!(!p.pies.is_empty());
    assert!(!p.treemap.is_empty());
    assert!(!p.mosaic.is_empty());
    assert!(!p.captions.is_empty());
    assert!(!p.violins.is_empty());
    assert!(!p.hexbins.is_empty());
    assert!(p.variability.is_some());
    assert_eq!(p.control_chart.as_ref().unwrap().kind, "xbar_r");

    // I-MR control chart + Wrap + Page + categorical×categorical Heatmap
    let mut imr_req = base_req(vec!["Control Chart (I-MR)"]);
    imr_req.zones.wrap = Some("Lot".into());
    imr_req.zones.page = Some("Status".into());
    imr_req.zones.size = None;
    let (wm, _) = t.query_chart(&imr_req).unwrap();
    assert!(!wm.page_values.is_empty());
    assert!(wm.active_page.is_some());
    assert!(wm.wrap_cols >= 1 && wm.wrap_rows >= 1);
    assert!(wm.panels[0].wrap_label.is_some());
    assert_eq!(wm.panels[0].control_chart.as_ref().unwrap().kind, "imr");

    let mut cat_hm = base_req(vec!["Heatmap"]);
    cat_hm.zones.y = Some("Vendor".into());
    let (chm, _) = t.query_chart(&cat_hm).unwrap();
    let hm = chm.panels[0].heatmap.as_ref().unwrap();
    assert!(!hm.x_labels.is_empty() && !hm.y_labels.is_empty());
}

#[test]
fn test_phase2_box_n_lt_3_overlay_line_connect_and_multispec_union_y() {
    use aco_core::table::{LineOptions, SpecLimit};

    // Mix of N=4 group ("A") and singleton N=1 group ("B") -> Box Plot MUST exclude "B"
    let csv = b"SN,Grp,Overlay,XVal,YVal\n\
U1,A,V1,0,1.0\n\
U1,A,V1,1,\n\
U1,A,V1,2,2.0\n\
U2,A,V1,0,1.2\n\
U2,A,V1,2,2.2\n\
U3,A,V2,0,3.0\n\
U4,A,V2,0,3.2\n\
U5,A,V2,0,3.4\n\
U6,B,V1,0,1.5\n";
    let mut t = parse_delimited_bytes(csv, Some(b','), "Mix").unwrap();
    t.specs.insert("A".into(), SpecLimit { lsl: Some(-5.0), nominal: Some(0.0), usl: Some(12.0) });

    let (meta, _) = t
        .query_chart(&ChartRequest {
            zones: ChartZones {
                x: Some("Grp".into()),
                y: Some("YVal".into()),
                overlay: Some("Overlay".into()),
                ..Default::default()
            },
            elements: vec!["Box Plot".into(), "Line".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 1000,
            show_specs: true,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: LineOptions { summary: "Mean".into(), connect_through: true, unit_col: None },
            caption_options: Default::default(),
            control_options: Default::default(),
        })
        .unwrap();
    let p = &meta.panels[0];
    assert!(p.boxes.iter().all(|b| b.n >= 3), "N<3 group B must be excluded when panel has N>=3 groups");
    assert!(p.boxes.iter().all(|b| b.label != "B"));
    // Overlay + Line Mean produces exact mean per (Overlay, X) with no raw zigzags
    let v1_line = p.curves.iter().find(|c| c.kind == "line" && c.label == "V1").unwrap();
    assert!((v1_line.y[0] - ((1.0 + 2.0 + 1.2 + 2.2 + 1.5) / 4.0)).abs() > 0.01); // B is separate x=1
    assert!((v1_line.y[0] - 1.6).abs() < 1e-12); // (1.0 + 2.0 + 1.2 + 2.2)/4
    // Union auto-Y includes extreme USL=12 and LSL=-5 plus ~13% padding
    assert!(meta.y_max > 12.0 && meta.y_min < -5.0);

    // Panel where ALL groups have N < 3 keeps them
    let tiny = parse_delimited_bytes(b"SN,Grp,YVal\nU1,A,1.0\nU2,B,2.0\n", Some(b','), "Tiny").unwrap();
    let (tm, _) = tiny
        .query_chart(&ChartRequest {
            zones: ChartZones { x: Some("Grp".into()), y: Some("YVal".into()), ..Default::default() },
            elements: vec!["Box Plot".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 1000,
            show_specs: false,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: Default::default(),
            caption_options: Default::default(),
            control_options: Default::default(),
        })
        .unwrap();
    assert_eq!(tm.panels[0].boxes.len(), 2, "must keep N<3 groups when ALL groups in panel have N<3");

    // Connect Through trajectories bridging NaN gap for U1
    let (cm, _) = t
        .query_chart(&ChartRequest {
            zones: ChartZones { x: Some("XVal".into()), y: Some("YVal".into()), ..Default::default() },
            elements: vec!["Line".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 1000,
            show_specs: false,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: LineOptions { summary: "Connect".into(), connect_through: true, unit_col: Some("SN".into()) },
            caption_options: Default::default(),
            control_options: Default::default(),
        })
        .unwrap();
    let u1_tr = cm.panels[0].trajectories.iter().find(|tr| tr.unit_id == "U1").unwrap();
    assert_eq!(u1_tr.x, vec![0.0, 2.0], "Connect Through must bridge the missing X=1 row");

    // Stacked Label 2 multi-spec lookup
    let base = generate_demo_table(20);
    let s1 = base.stack(&["Dim_A".into(), "Dim_B".into()], "Label", "Data", StackKeepMode::KeepAll, &[], "S1").unwrap();
    let s2 = s1.stack(&["Dim_C".into(), "Gap_1".into()], "Label", "Data", StackKeepMode::KeepAll, &[], "S2").unwrap();
    let (ms, _) = s2
        .query_chart(&ChartRequest {
            zones: ChartZones { x: Some("Label 2".into()), y: Some("Data 2".into()), ..Default::default() },
            elements: vec!["Points".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            page_value: None,
            max_points: 1000,
            show_specs: true,
            spec_override: None,
            box_options: Default::default(),
            smoother_options: Default::default(),
            line_options: Default::default(),
            caption_options: Default::default(),
            control_options: Default::default(),
        })
        .unwrap();
    assert!(!ms.panels[0].spec_lines.usl.is_empty(), "Label 2 must resolve stacked multi-specs");
    assert!(!ms.panels[0].spec_lines.lsl.is_empty());
}

#[test]
fn test_phase2_tabulate_freq_page_all_missing_and_and_or_filter() {
    use aco_core::table::ColumnFilter;

    let mut csv = String::from("ID75,Grp,Sub,Val,Cat,Freq,Pg\n");
    // 75 unique IDs (>60 cardinality test) + blank category + singleton group + Freq weights
    for i in 0..75 {
        let id = format!("ID_{i:03}");
        let grp = if i == 0 { "Solo" } else if i % 2 == 0 { "Alpha" } else { "Beta" };
        let sub = if i % 3 == 0 { "X" } else { "Y" };
        let val = if i == 0 { "10".to_string() } else { format!("{}", (i % 10) + 1) };
        let cat = if i % 5 == 0 { "" } else { "OK" };
        let freq = if i == 0 { "1" } else { "2" };
        let pg = if i < 40 { "P1" } else { "P2" };
        csv.push_str(&format!("{id},{grp},{sub},{val},{cat},{freq},{pg}\n"));
    }
    let t = parse_delimited_bytes(csv.as_bytes(), Some(b','), "Tab2").unwrap();

    // >60 cardinality check
    let info = t.column_filter_info("ID75", 2000).unwrap();
    assert_eq!(info["total_uniques"].as_u64().unwrap(), 75);
    assert_eq!(info["values"].as_array().unwrap().len(), 75);

    // AND vs OR filter combinator check
    let flts = vec![
        ColumnFilter { col: "Grp".into(), kind: "categorical".into(), include: Some(vec!["Solo".into()]), min: None, max: None },
        ColumnFilter { col: "Sub".into(), kind: "categorical".into(), include: Some(vec!["X".into()]), min: None, max: None },
    ];
    let and_cnt = t.filter_mask_combined(&flts, false, "AND").into_iter().filter(|&b| b).count();
    let or_cnt = t.filter_mask_combined(&flts, false, "OR").into_iter().filter(|&b| b).count();
    assert_eq!(and_cnt, 1);
    assert_eq!(or_cnt, 25); // indices divisible by 3 (0,3,...,72 -> 25 rows, includes index 0)

    // Tabulate with Freq, Page, Row/Col All, nested headers, N<=1 blank std/var/SE, categorical N Missing
    let tab = t
        .tabulate(&TabulateRequest {
            row_cols: vec!["Grp".into()],
            col_cols: vec!["Sub".into()],
            analysis_cols: vec!["Val".into(), "Cat".into()],
            weight_col: None,
            freq_col: Some("Freq".into()),
            page_col: Some("Pg".into()),
            page_value: Some("P1".into()),
            include_row_all: true,
            include_col_all: true,
            stats: vec!["N".into(), "Mean".into(), "Std Dev".into(), "Variance".into(), "N Missing".into()],
            filters: vec![],
            filter_combinator: "AND".into(),
            quantile_p: 0.5,
            format_decimals: Some(2),
        })
        .unwrap();
    assert_eq!(tab.page_values, vec!["P1", "P2"]);
    assert_eq!(tab.active_page.as_deref(), Some("P1"));
    assert_eq!(tab.row_header_cols, 1);
    assert_eq!(tab.col_header_rows.len(), 3); // col_cols tier + analysis tier + stats tier
    assert!(tab.is_all_row.contains(&true));

    // Solo row (i=0, Sub=X, Val=10, Freq=1, Cat="") must have blank Std Dev & Variance, Cat N Missing == 1
    let solo_idx = tab.rows.iter().position(|r| r[0] == "Solo").unwrap();
    let solo = &tab.rows[solo_idx];
    // Headers: [Grp, X·Val·N, X·Val·Mean, X·Val·Std Dev, X·Val·Variance, X·Val·N Missing, X·Cat·N, ..., X·Cat·N Missing, ...]
    assert_eq!(solo[1], "1"); // Freq-weighted N
    assert_eq!(solo[2], "10.00");
    assert_eq!(solo[3], "", "N<=1 Std Dev must render blank");
    assert_eq!(solo[4], "", "N<=1 Variance must render blank");
    assert_eq!(solo[10], "1", "categorical N Missing must count blank string");

    // Alpha row in P1 (even i in 2..40 -> 19 rows, Freq=2 each -> weighted N=38 total across X+Y)
    let alpha_idx = tab.rows.iter().position(|r| r[0] == "Alpha").unwrap();
    let all_col_n_idx = tab.headers.iter().position(|h| h == "All · Val · N").unwrap();
    assert_eq!(tab.rows[alpha_idx][all_col_n_idx], "38");
}

#[test]
fn test_phase3_11_templates_fallback_4x4_ooxml_pptx_and_quick_graph() {
    use std::io::{Cursor, Read};
    use aco_core::pptx_report::{
        build_report_slide_data, detect_report_metrics, export_summary_pptx, quick_graph_chart,
        quick_graph_summary, SummarySlideMeta,
    };
    use aco_core::table::SpecLimit;
    use zip::ZipArchive;

    let mut csv = String::from(
        "SerialNumber,Top Case VEndor,Bottom Case VEndor,Housing VEndor,TrackPad VEndor,\
AudioJack Board VEndor,USBC Flex VEndor,12(VW2TC GAP),\
20AA,20AB,21AA,221A,2.1A,2.2A,3.1A,4.1A,3.2A,4.2B,10AA,11AA,30AA,31AA,12AA,12AB\n",
    );
    let tcs = ["TC_A", "TC_B", "TC_C", "TC_D", ""];
    let bcs = ["BC_1", "BC_2", "BC_3", "BC_4", "BC_5"];
    for i in 0..25 {
        let tc = tcs[i / 5];
        let bc = bcs[i % 5];
        let hsg = if i % 2 == 0 { "HSG_1" } else { "HSG_2" };
        let tp = if i % 2 == 0 { "TP_1" } else { "TP_2" };
        let aj = "AJ_1";
        let usb = "USB_1";
        // Make SN_000 and SN_005 fail 20AA (USL=0.50), SN_001 fail 10AA (USL=1.00)
        let v20aa = if i == 0 || i == 5 { "0.80" } else { "0.20" };
        let v10aa = if i == 1 { "1.50" } else { "0.50" };
        csv.push_str(&format!(
            "SN_{i:03},{tc},{bc},{hsg},{tp},{aj},{usb},OK,\
{v20aa},0.22,0.10,0.11,0.12,0.13,0.14,0.15,0.16,0.17,{v10aa},0.51,0.30,0.31,0.40,0.41\n"
        ));
    }
    let mut t = parse_delimited_bytes(csv.as_bytes(), Some(b','), "Fleet").unwrap();
    t.specs.insert("20AA".into(), SpecLimit { lsl: Some(0.0), nominal: Some(0.25), usl: Some(0.50) });
    t.specs.insert("20AB".into(), SpecLimit { lsl: Some(0.0), nominal: Some(0.25), usl: Some(0.50) });
    t.specs.insert("10AA".into(), SpecLimit { lsl: Some(0.0), nominal: Some(0.50), usl: Some(1.00) });

    // 1. All 11 templates + generic fallback 12(VW2TC GAP) inheriting 2 vendors + 4x4 pagination + (Missing) last
    let det = detect_report_metrics(&t, None);
    let keys: Vec<&str> = det.metrics.iter().map(|m| m.key.as_str()).collect();
    for expected in [
        "20(BC2TC GAP)",
        "21(BC2TC OFFSET)",
        "2.1(AJ2TC GAP)",
        "2.2(AJ2TC OFFSET)",
        "3.1(USB2TC GAP)",
        "4.1(USB2TC GAP)",
        "3.2&4.2Offset",
        "10(DH2TC GAP)",
        "11(DH2TC OFFSET)",
        "30(TP2TC GAP)",
        "31(TP2TC offset)",
        "12(VW2TC GAP)",
    ] {
        assert!(keys.contains(&expected), "Missing metric group {expected}; got {keys:?}");
    }
    let m20 = det.metrics.iter().find(|m| m.key == "20(BC2TC GAP)").unwrap();
    assert_eq!(m20.default_group_x.as_deref(), Some("Top Case VEndor"));
    assert_eq!(m20.default_group_y.as_deref(), Some("Bottom Case VEndor"));
    assert_eq!(m20.gx_levels.last().map(String::as_str), Some("(Missing)"));
    assert_eq!(m20.page_count, 4, "5x5 vendors must paginate to 2x2=4 pages of 4x4");
    assert_eq!(m20.total_units, 25);
    assert_eq!(m20.fail_units, 2);

    let m12 = det.metrics.iter().find(|m| m.key == "12(VW2TC GAP)").unwrap();
    assert!(!m12.is_template);
    assert!(m12.default_group_x.is_some() && m12.default_group_y.is_some(), "generic fallback must inherit 2 vendors");

    // 2. build_report_slide_data + 1920x1080 editable OOXML PPTX ZIP inspection
    let (sdata, _sbytes) = build_report_slide_data(
        &t,
        "20(BC2TC GAP)",
        &m20.columns,
        m20.default_group_x.as_deref(),
        m20.default_group_y.as_deref(),
        Some("SerialNumber"),
        Some(&m20.gx_levels[..4]),
        Some(&m20.gy_levels[..4]),
    )
    .unwrap();
    assert_eq!(sdata.fail_units, 2);
    assert_eq!(sdata.total_units, 16);
    assert!(sdata.tabulate.is_all_row.last().copied().unwrap_or(false));
    assert!(!sdata.multiline_meta.panels.is_empty());
    assert!(!sdata.boxplot_meta.panels.is_empty());

    let tiny_png: Vec<u8> = vec![
        137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82, 0, 0, 0, 1, 0, 0, 0, 1, 8,
        6, 0, 0, 0, 31, 21, 196, 137, 0, 0, 0, 13, 73, 68, 65, 84, 120, 156, 99, 248, 207, 192,
        240, 31, 0, 5, 0, 1, 255, 137, 153, 61, 29, 0, 0, 0, 0, 73, 69, 78, 68, 174, 66, 96, 130,
    ];
    let mut png_buf = Vec::new();
    png_buf.extend_from_slice(&tiny_png);
    png_buf.extend_from_slice(&tiny_png);
    let pptx = export_summary_pptx(
        &[SummarySlideMeta {
            kind: "summary".into(),
            project_build: "SYNTH EVT".into(),
            metric_title: "20(BC2TC GAP) (1/4)".into(),
            updated_by: "QA Bot".into(),
            updated_on: "2026-12-28".into(),
            failure_rate_line: sdata.failure_rate_line.clone(),
            findings_text: "• Custom finding line".into(),
            include_table: true,
            tabulate: Some(sdata.tabulate.clone()),
            multiline_offset: 0,
            multiline_len: tiny_png.len(),
            boxplot_offset: tiny_png.len(),
            boxplot_len: tiny_png.len(),
        }],
        &png_buf,
    )
    .unwrap();
    let mut zip = ZipArchive::new(Cursor::new(&pptx)).unwrap();
    let mut pres_xml = String::new();
    zip.by_name("ppt/presentation.xml").unwrap().read_to_string(&mut pres_xml).unwrap();
    assert!(pres_xml.contains(r#"cx="12192000" cy="6858000""#));
    let mut slide1_xml = String::new();
    zip.by_name("ppt/slides/slide1.xml").unwrap().read_to_string(&mut slide1_xml).unwrap();
    for needle in [
        "<a:tbl>",
        "<a:gridCol",
        "<a:tr",
        "4294F7",
        "DEEBFC",
        "B0B0B0",
        "Custom finding line",
        &sdata.failure_rate_line,
    ] {
        assert!(slide1_xml.contains(needle), "Missing {needle} in slide1.xml");
    }
    assert!(zip.by_name("ppt/media/image1.png").is_ok());
    assert!(zip.by_name("ppt/media/image2.png").is_ok());

    // 3. quick_graph_summary strict selected-only auto_spec + Fail SN + Vendor Commonality
    let qg = quick_graph_summary(
        &t,
        &["20AA".into(), "20AB".into()],
        Some("SerialNumber"),
        Some("Top Case VEndor"),
        None,
        None,
    )
    .unwrap();
    assert_eq!(qg.auto_spec.usl, Some(0.50), "must use 20AA spec, never leak 10AA spec (1.00)");
    assert!(qg.auto_spec.is_uniform);
    assert_eq!(qg.auto_spec.count_with_spec, 2);
    assert_eq!(qg.fail_units, 2);
    assert_eq!(qg.fail_sn_detailed.len(), 2);
    assert_eq!(qg.fail_sn_summary.len(), 2);
    assert_eq!(qg.vendor_commonality.last().unwrap().vendor, "(Missing)");

    // 4. quick_graph_chart filters selected_fail_sns & tags highlighted_sns
    let (qmeta, _) = quick_graph_chart(
        &t,
        &["20AA".into(), "20AB".into()],
        "multiline",
        Some("SerialNumber"),
        None,
        None,
        None,
        Some(&["SN_000".into()]),
        Some(&["SN_002".into()]),
    )
    .unwrap();
    let trs = &qmeta.panels[0].trajectories;
    let t0 = trs.iter().find(|x| x.unit_id == "SN_000").unwrap();
    let t5 = trs.iter().find(|x| x.unit_id == "SN_005").unwrap();
    let t2 = trs.iter().find(|x| x.unit_id == "SN_002").unwrap();
    assert!(t0.is_fail, "selected fail SN_000 must stay fail");
    assert!(!t5.is_fail, "unselected fail SN_005 must not render as crimson fail");
    assert!(t2.is_selected, "highlighted SN_002 must be marked selected");
}

#[test]
fn test_phase4_templates_5_to_8_cpk_fa_flatness_topsub() {
    use std::io::Cursor;
    use aco_core::cpk_fa::{
        build_cpk_comparison, export_cpk_comparison, is_strict_sn_col, load_cpk_vendor,
        parse_timestamp_ms, FaWorkspace,
    };
    use aco_core::flatness::load_flatness;
    use aco_core::table::SpecLimit;
    use aco_core::topsub::bridge_topsub_and_fatp;
    use indexmap::IndexMap;
    use zip::ZipArchive;

    // ── Template 5: Rev 7-22 CPK with merged Dim No, SingleSide-USL vs MIN, Health Log, 3-sheet XLSX ──
    let rev_rows = vec![
        vec!["Dim No.", "FAI_1", "", "FAI_2"],
        vec!["Point Number", "P1", "P2", "P3"],
        vec!["Distribution Type", "Double", "Double", "SingleSide-USL"],
        vec!["Nominal Dim.", "1.0", "1.0", "0.0"],
        vec!["Tol. Max. (+)", "0.5", "0.5", "0.4"],
        vec!["Tol. Min. (-)", "-0.5", "-0.5", ""],
        vec!["Start Point", "", "", ""],
        vec!["U1", "1.1", "1.0", "0.1"],
        vec!["U2", "1.2", "99999", "0.2"],
        vec!["U3", "0.9", "1.1", "0.3"],
        vec!["U4", "#VALUE!", "1.0", "0.15"],
    ];
    let rev_xlsx = build_test_xlsx("SheetA", &rev_rows, &["B1:C1"]);
    let va = load_cpk_vendor("A", "Vendor A", "va.xlsx", &rev_xlsx).unwrap();
    assert_eq!(va.format_type, "rev7_22");
    assert_eq!(va.items.len(), 3);
    assert!(va.health_issues.iter().any(|h| h.category == "sentinel_value"));
    assert!(va.health_issues.iter().any(|h| h.category == "excel_error"));

    let mut vendors = IndexMap::new();
    vendors.insert("A".into(), va);
    let cmp_std = build_cpk_comparison(&vendors, None, false, Some("SheetA::FAI_2"));
    let p3_std = &cmp_std.active_group.as_ref().unwrap().points[0].vendors[0];
    assert!(p3_std.cp.is_none(), "SingleSide-USL must have Cp=None when match_excel_min_cpk=false");
    assert!(p3_std.cpk.is_some() && p3_std.cpku.is_some());
    assert!((p3_std.cpk.unwrap() - p3_std.cpku.unwrap()).abs() < 1e-12);

    let cmp_min = build_cpk_comparison(&vendors, None, true, Some("SheetA::FAI_2"));
    let p3_min = &cmp_min.active_group.as_ref().unwrap().points[0].vendors[0];
    assert!(p3_min.cpk.is_some());

    let xlsx_out = export_cpk_comparison(&vendors, "xlsx", false).unwrap();
    let z = ZipArchive::new(Cursor::new(&xlsx_out)).unwrap();
    assert!(z.len() >= 5);
    let csv_out = export_cpk_comparison(&vendors, "csv", false).unwrap();
    assert!(std::str::from_utf8(&csv_out).unwrap().contains("FAI_2"));

    // ── Template 6: Standalone Batch FA / Swap Test ──
    assert!(!is_strict_sn_col("Snapshot"));
    assert!(!is_strict_sn_col("Snippet"));
    assert!(is_strict_sn_col("SerialNumber"));
    assert!(is_strict_sn_col("Unit SN"));

    let mtime_fallback = 1_700_000_000_000i64;
    assert_eq!(parse_timestamp_ms("not-a-date", mtime_fallback), mtime_fallback);
    let ms_iso = parse_timestamp_ms("2026-06-01T10:00:00", 0);
    let ms_xls = parse_timestamp_ms("46023", 0); // 2026-01-01 Excel serial
    assert!(ms_iso > ms_xls && ms_xls > 1_700_000_000_000);

    let mut fa = FaWorkspace::default();
    let fa_t0 = b"Snapshot,SN,TestTime,20AA,20AB\nUSL,,,0.50,0.50\nimg0,FA_01,2026-06-01 09:00:00,0.20,0.22\nimg0,FA_01,2026-06-01 09:00:00,0.20,0.22\n";
    let fa_t1 = b"Snapshot,SN,TestTime,20AA,20AB\nimg1,FA_01,2026-06-02 09:00:00,0.65,0.24\n";
    fa.add_file("fa_t0.csv", fa_t0, 0).unwrap();
    fa.add_file("fa_t1.csv", fa_t1, 0).unwrap();
    let st = fa.state_view();
    assert_eq!(st.sn_counts["FA_01"], 2, "duplicate (SN, timestamp) must be deduped");
    let r1_id = st.runs_by_sn["FA_01"][1].run_id.clone();
    fa.rename_run("FA_01", &r1_id, "T1 - re-assy Top sub").unwrap();
    let panes = fa.query_panes(&["FA_01".into()], "20", None).unwrap();
    assert_eq!(panes.panes[0].runs[1].label, "T1 - re-assy Top sub");
    assert!(panes.panes[0].runs[1].is_fail);
    let fa_csv = fa.export_csv(None, None);
    assert!(std::str::from_utf8(&fa_csv).unwrap().contains("T1 - re-assy Top sub"));

    // ── Template 7: Flatness UTF-16LE CMM + .jrp + cutouts + all-NaN guard ──
    let cmm_txt = ":BEGIN\nPrompt 2: Input UNIT_A\nPoint 1 Location -120.0 -180.0 0.02\nPoint 2 Location 120.0 -10.0 0.08\nPoint 3 Location 0.0 -100.0 -0.01\nPoint 4 Location 10.0 -150.0 0.05\n:END:BEGIN\nPrompt 2: Input UNIT_B\nPoint 1 Location -100.0 -190.0 0.01\nPoint 2 Location 100.0 -20.0 0.04\n:END\n";
    let mut utf16le = vec![0xFFu8, 0xFEu8];
    for u in cmm_txt.encode_utf16() {
        utf16le.extend_from_slice(&u.to_le_bytes());
    }
    let fl_cmm = load_flatness("scan-tc.txt", None, &utf16le).unwrap();
    assert_eq!(fl_cmm.mode, "cmm");
    assert_eq!(fl_cmm.case_type, "Top Case");
    assert_eq!(fl_cmm.default_nx, 6);
    assert_eq!(fl_cmm.default_ny, 8);
    assert_eq!(fl_cmm.units.len(), 2);
    let q_tc = fl_cmm.query("Mean (All Units)", "Top Case", 6, 8, true, 6).unwrap();
    let mesh = q_tc.mesh_3d.unwrap();
    assert!(mesh.has_finite);
    assert_eq!(mesh.nx, 60);
    assert_eq!(mesh.ny, 40);
    // Verify hollow keyboard cutout cells inside [-130,130]x[-174,-98] are None
    let any_cutout_none = mesh.z.iter().any(|v| v.is_none());
    assert!(any_cutout_none, "Top Case 3D mesh must carve hollow cutouts");

    let jrp_txt = b"New Column(\"X\", Set Values([-120, 0, 120, -100, 100])); New Column(\"Y\", Set Values([-80, 0, 80, 60, -60])); New Column(\"raw data\", Set Values([0.01, 0.03, -0.02, 0.04, 0.00]));";
    let fl_jrp = load_flatness("bottom_bc.jrp", None, jrp_txt).unwrap();
    assert_eq!(fl_jrp.mode, "jrp");
    assert_eq!(fl_jrp.case_type, "Bottom Case");
    assert_eq!(fl_jrp.default_nx, 12);
    assert_eq!(fl_jrp.default_ny, 8);

    // All-NaN safe guard
    let nan_jrp = b"New Column(\"X\", Set Values([0, 1])); New Column(\"Y\", Set Values([0, 1])); New Column(\"Z\", Set Values([., .]));";
    let _ = nan_jrp;
    let mut nan_ds = fl_jrp.clone();
    nan_ds.units.insert("Empty".into(), (vec![0.0], vec![0.0], vec![f64::NAN]));
    let q_nan = nan_ds.query("Empty", "Bottom Case", 6, 6, true, 4).unwrap();
    assert!(!q_nan.mesh_3d.unwrap().has_finite);

    // ── Template 8: TopSub vs FATP Bridge + sn_aliases + specs propagation ──
    let mut ts = parse_delimited_bytes(b"TC_SN,20AA,20AB\nTC001,0.20,0.21\nTC002,0.75,0.22\n", Some(b','), "TopSub").unwrap();
    let mut fp = parse_delimited_bytes(b"SerialNumber,20AA,20AB\nFP001,0.22,0.23\nFP002X,0.65,0.24\n", Some(b','), "FATP").unwrap();
    let mp = parse_delimited_bytes(b"TopCaseSN,UnitSN,Top Case VEndor\nTC001,FP001,VA\nTC002,FP002,VB\n", Some(b','), "Map").unwrap();
    let sp = SpecLimit { lsl: Some(0.0), nominal: Some(0.25), usl: Some(0.50) };
    ts.specs.insert("20AA".into(), sp.clone());
    fp.specs.insert("20AA".into(), sp);

    let bridged = bridge_topsub_and_fatp(&ts, &fp, &mp, None, None, None, None, None, None, Some("Keep last + NG"), true, 0.85).unwrap();
    assert_eq!(bridged.meta.matched_units, 2);
    assert_eq!(bridged.meta.fuzzy_matches, 1);
    assert_eq!(bridged.meta.sn_aliases.get("FP002X").map(String::as_str), Some("FP002"));
    assert_eq!(bridged.meta.fail_sns.len(), 1);
    assert!(bridged.table.specs.contains_key("TopSub_20AA"));
    assert!(bridged.table.specs.contains_key("FATP_20AA"));
}

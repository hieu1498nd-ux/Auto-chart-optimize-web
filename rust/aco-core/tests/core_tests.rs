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
            stats: TABULATE_STATISTICS.iter().map(|s| (*s).to_string()).collect(),
            filters: vec![],
            quantile_p: 0.9,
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
            max_points: 1000,
            show_specs: true,
            spec_override: None,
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

"""Deterministic synthetic .xlsx / .csv / .png fixtures for Playwright Phase 1 gates.

All identifiers, serial numbers, vendors, and measurements are 100% synthetic.
"""
from __future__ import annotations

import argparse
import csv
from pathlib import Path

import openpyxl


def create_template1_insight_raw(out_path: Path) -> Path:
    """Template 1: Insight Raw workbook with banner row, embedded limits, '----->',
    scale-guarded sentinel 999 (low-mag vs high-mag), always-scrubbed 123456789,
    and leading-zero categorical BatchCode IDs.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "RawData"

    headers = [
        "Site",
        "Product",
        "SerialNumber",
        "Config",
        "Station",
        "BatchCode",
        "Dim_A",
        "Dim_B",
        "Dim_C",
        "Dim_D",
        "Cycle_Count",
    ]
    # Row 1: banner row
    ws.append(["Synthetic Lab Raw Export - Rev 1"] + [""] * (len(headers) - 1))
    # Row 2: header row (suggested_header_row == 2)
    ws.append(headers)
    # Rows 3-5: embedded USL / Nominal / LSL (Dim_C & Dim_D intentionally blank for Missing Spec test)
    ws.append(["", "", "Upper Limit", "", "", "", 10.5, 5.2, None, None, 2000.0])
    ws.append(["", "", "Nominal", "", "", "", 10.0, 5.0, None, None, 1200.0])
    ws.append(["", "", "Lower Limit", "", "", "", 9.5, 4.8, None, None, 500.0])
    # Row 6: pure arrow placeholder row (must be dropped)
    ws.append(["", "", "----->", "", "", "", None, None, None, None, None])

    rows = [
        ("LAB1", "PRD-X", "SYNTH0000001", "CFG-A", "ST-1", "0042", 10.02, 4.98, 2.10, 1.10, 1100),
        ("LAB1", "PRD-X", "SYNTH0000002", "CFG-A", "ST-1", "0007", 10.15, 5.05, 2.25, 1.20, 1150),
        ("LAB1", "PRD-X", "SYNTH0000003", "CFG-A", "ST-2", "0042", 9.88, 4.92, 2.05, 1.05, 1200),
        ("LAB1", "PRD-X", "SYNTH0000004", "CFG-B", "ST-1", "0015", 999, 5.01, 2.30, 1.25, 1250),
        ("LAB1", "PRD-X", "SYNTH0000005", "CFG-B", "ST-2", "0099", 123456789, 5.10, 2.18, 1.15, 1300),
        ("LAB1", "PRD-X", "SYNTH0000006", "CFG-B", "ST-1", "0007", 11.20, 5.48, 2.40, 1.35, 1350),  # OOS high
        ("LAB1", "PRD-X", "SYNTH0000007", "CFG-C", "ST-2", "0012", 9.10, 4.65, 1.95, 0.98, 1400),  # OOS low
        ("LAB1", "PRD-X", "SYNTH0000008", "CFG-C", "ST-1", "0042", 10.05, 5.00, 2.12, 1.12, 999),  # preserve 999!
        ("LAB1", "PRD-X", "SYNTH0000009", "CFG-C", "ST-2", "0007", 9.95, 4.95, 2.08, 1.08, 1500),  # fuzzy match
        ("LAB1", "PRD-X", "SYNTH0000010", "CFG-A", "ST-1", "0015", 10.08, 5.03, 2.15, 1.14, 1600),
        ("LAB1", "PRD-X", "SYNTH0000011", "CFG-B", "ST-2", "0042", 9.92, 4.97, 2.04, 1.04, 1450),
        ("LAB1", "PRD-X", "SYNTH0000012", "CFG-C", "ST-1", "0099", 10.22, 5.09, 2.28, 1.22, 1380),
    ]

    for row in rows:
        ws.append(list(row))
        r_idx = ws.max_row
        # Force BatchCode column (F) to text so leading zeros are preserved in XLSX
        cell = ws.cell(row=r_idx, column=6)
        cell.number_format = "@"
        cell.data_type = "s"

    # Secondary sheet for multi-sheet awareness
    ws2 = wb.create_sheet("RawAlt")
    ws2.append(["SerialNumber", "Config", "Alt_Dim"])
    ws2.append(["SYNTH0000001", "CFG-A", 1.5])
    ws2.append(["SYNTH0000002", "CFG-B", 1.8])

    wb.save(out_path)
    wb.close()
    return out_path


def create_template2_pe_format(out_path: Path) -> Path:
    """Template 2: PE-format workbook (`SN | Limit | 20AA | 20AB | 20AC`) with
    `USL(mm)`, `Nominal`, `LSL(mm)` rows.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "PE_Data"

    ws.append(["SN", "Limit", "20AA", "20AB", "20AC"])
    ws.append(["", "USL(mm)", 0.50, 0.80, 1.20])
    ws.append(["", "Nominal", 0.25, 0.50, 0.90])
    ws.append(["", "LSL(mm)", 0.00, 0.20, 0.60])

    data = [
        ("PE0001", None, 0.24, 0.49, 0.88),
        ("PE0002", None, 0.26, 0.51, 0.92),
        ("PE0003", None, 0.62, 0.53, 0.95),  # OOS on 20AA
        ("PE0004", None, 0.19, 0.46, 0.85),
        ("PE0005", None, 0.28, 0.84, 0.91),  # OOS on 20AB
        ("PE0006", None, 0.25, 0.50, 0.90),
    ]
    for row in data:
        ws.append(list(row))

    wb.save(out_path)
    wb.close()
    return out_path


def create_template3_mapping_list(out_path: Path) -> Path:
    """Template 3: Unit Mapping List with exact SNs, 1-char typo SN (fuzzy match),
    duplicate SN rows, `*vendor*` columns, and a non-vendor `Notes` column.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Mapping"

    ws.append(["Serial Number", "Config", "Top Case Vendor", "Bottom Case Vendor", "Result", "Notes"])
    rows = [
        ("SYNTH0000001", "CFG-A", "VendorAlpha", "SubVendor1", "PASS", "Note 1"),
        ("SYNTH0000002", "CFG-A", "VendorAlpha", "SubVendor2", "PASS", "Note 2"),
        ("SYNTH0000003", "CFG-A", "VendorBeta", "SubVendor1", "PASS", "Dup first"),
        ("SYNTH0000003", "CFG-A", "VendorGamma", "SubVendor2", "NG", "Dup second"),
        ("SYNTH0000004", "CFG-B", "VendorBeta", "SubVendor1", "PASS", "Note 4"),
        ("SYNTH0000005", "CFG-B", "VendorAlpha", "SubVendor2", "PASS", "Note 5"),
        ("SYNTH0000006", "CFG-B", "VendorGamma", "SubVendor1", "NG", "Note 6"),
        ("SYNTH0000007", "CFG-C", "VendorAlpha", "SubVendor1", "PASS", "Note 7"),
        ("SYNTH0000008", "CFG-C", "VendorBeta", "SubVendor2", "PASS", "Note 8"),
        # 1-char typo vs SYNTH0000009 (12 chars, LCS=11 => Indel ratio = 91.67%)
        ("SYNTH00000X9", "CFG-C", "VendorFuzzy", "SubVendor3", "PASS", "Fuzzy row"),
        ("SYNTH0000010", "CFG-A", "VendorAlpha", "SubVendor1", "PASS", "Note 10"),
        ("SYNTH0000011", "CFG-B", "VendorBeta", "SubVendor2", "PASS", "Note 11"),
        ("SYNTH0000012", "CFG-C", "VendorGamma", "SubVendor1", "PASS", "Note 12"),
    ]
    for row in rows:
        ws.append(list(row))

    wb.save(out_path)
    wb.close()
    return out_path


def create_template4_build_matrix(out_path: Path) -> Path:
    """Template 4: 2-Part Build Matrix workbook with real openpyxl merged cells:
    - Table 1: 'Configs' row (CFG-A, CFG-B, CFG-C) down to 'Product Variant'
    - Table 2: vertically merged Component blocks, Vendor col, positive qtys 1/2,
      'no stuff', 'TBD', 'follow bom', 0, multi-vendor ' | ' joins, and wide
      horizontal banner merges (span >= 6 cols).
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BM_FATP"

    # Row 1: top workbook title banner (wide merge A1:G1)
    ws.cell(1, 1, "Synthetic 2-Part Build Matrix")
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=7)

    # Table 1: Configs in col 2 (B), values in cols 3-5 (C-E)
    ws.cell(2, 2, "Configs")
    ws.cell(2, 3, "CFG-A")
    ws.cell(2, 4, "CFG-B")
    ws.cell(2, 5, "CFG-C")

    ws.cell(3, 2, "Build Stage")
    ws.cell(3, 3, "EVT")
    ws.cell(3, 4, "EVT")
    ws.cell(3, 5, "DVT")

    ws.cell(4, 2, "Finish")
    ws.cell(4, 3, "Matte")
    ws.cell(4, 4, "Gloss")
    ws.cell(4, 5, "Matte")

    ws.cell(5, 2, "Product Variant")
    ws.cell(5, 3, "STD")
    ws.cell(5, 4, "STD")
    ws.cell(5, 5, "PRO")

    # Row 6: blank separator

    # Table 2 header (Row 7): Component col A(1), Vendor col B(2), configs cols C-E(3-5)
    ws.cell(7, 1, "Component")
    ws.cell(7, 2, "Vendor")
    ws.cell(7, 3, "CFG-A")
    ws.cell(7, 4, "CFG-B")
    ws.cell(7, 5, "CFG-C")

    # Row 8: wide horizontal section banner merge (A8:G8, span = 6 >= 5)
    ws.cell(8, 1, "Mechanical Section")
    ws.merge_cells(start_row=8, start_column=1, end_row=8, end_column=7)

    # Rows 9-11: vertically merged Component "Top Cover"
    ws.cell(9, 1, "Top Cover")
    ws.merge_cells(start_row=9, start_column=1, end_row=11, end_column=1)
    ws.cell(9, 2, "AlphaMfg")
    ws.cell(9, 3, 1)
    ws.cell(9, 4, "no stuff")
    ws.cell(9, 5, 1)

    ws.cell(10, 2, "BetaMfg")
    ws.cell(10, 3, 2)
    ws.cell(10, 4, 1)
    ws.cell(10, 5, "TBD")

    ws.cell(11, 2, "GammaMfg")
    ws.cell(11, 3, "follow bom")
    ws.cell(11, 4, "N/A")
    ws.cell(11, 5, 2)

    # Rows 12-13: vertically merged Component "Display Module"
    ws.cell(12, 1, "Display Module")
    ws.merge_cells(start_row=12, start_column=1, end_row=13, end_column=1)
    ws.cell(12, 2, "OptiCorp")
    ws.cell(12, 3, 1)
    ws.cell(12, 4, 1)
    ws.cell(12, 5, "TBD")

    ws.cell(13, 2, "LumiTech")
    ws.cell(13, 3, 0)
    ws.cell(13, 4, 1)
    ws.cell(13, 5, 1)

    # Row 14: second wide horizontal section banner merge (A14:G14)
    ws.cell(14, 1, "Secondary Hardware Section")
    ws.merge_cells(start_row=14, start_column=1, end_row=14, end_column=7)

    # Row 15: single unmerged Component "Bracket"
    ws.cell(15, 1, "Bracket")
    ws.cell(15, 2, "DeltaWorks")
    ws.cell(15, 3, 1)
    ws.cell(15, 4, "")
    ws.cell(15, 5, 1)

    # Secondary sheet for sheet selector verification
    ws2 = wb.create_sheet("BM_Alt")
    ws2.cell(1, 1, "Component")
    ws2.cell(1, 2, "Vendor")
    ws2.cell(1, 3, "CFG-A")
    ws2.cell(2, 1, "Frame")
    ws2.cell(2, 2, "ZetaMfg")
    ws2.cell(2, 3, 1)

    wb.save(out_path)
    wb.close()
    return out_path


def create_synthetic_csv(out_path: Path) -> Path:
    """Create a small synthetic CSV with leading zeros and sentinels."""
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["SerialNumber", "Config", "BatchCode", "Val_A", "Big_Count"])
        w.writerow(["", "Upper Limit", "", 10.5, 2000])
        w.writerow(["", "Lower Limit", "", 9.5, 500])
        w.writerow(["----->", "", "", "", ""])
        w.writerow(["CSV00001", "CFG-A", "0042", 10.1, 1200])
        w.writerow(["CSV00002", "CFG-A", "0007", 999, 999])
        w.writerow(["CSV00003", "CFG-B", "0015", 123456789, 1300])
        w.writerow(["CSV00004", "CFG-B", "0099", 10.9, 1400])
    return out_path


def create_all_fixtures(out_dir: Path) -> dict[str, Path]:
    """Generate all synthetic Phase 1 fixture files into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    return {
        "insight_raw": create_template1_insight_raw(out_dir / "template1_insight_raw.xlsx"),
        "pe_format": create_template2_pe_format(out_dir / "template2_pe_format.xlsx"),
        "mapping_list": create_template3_mapping_list(out_dir / "template3_mapping_list.xlsx"),
        "build_matrix": create_template4_build_matrix(out_dir / "template4_build_matrix.xlsx"),
        "csv_sample": create_synthetic_csv(out_dir / "synthetic_sample.csv"),
    }


def dense90_specs() -> dict[str, dict[str, float]]:
    """Return varying LSL / Nominal / USL specs for categories P01..P90."""
    specs: dict[str, dict[str, float]] = {}
    bands = [
        (1, 15, 0.00, 0.25, 0.50),
        (16, 30, 0.10, 0.35, 0.60),
        (31, 45, 0.12, 0.37, 0.62),  # close step to exercise vertical stagger
        (46, 60, -0.10, 0.15, 0.40),
        (61, 75, 0.20, 0.50, 0.80),
        (76, 90, 0.22, 0.52, 0.82),  # close step to exercise multi-tier labels
    ]
    for lo, hi, lsl, nom, usl in bands:
        for idx in range(lo, hi + 1):
            specs[f"P{idx:02d}"] = {"lsl": lsl, "nominal": nom, "usl": usl}
    return specs


def create_phase2_dense90_stacked_csv(out_path: Path) -> Path:
    """90-category stacked synthetic dataset with 2x2 & 3x2 facets, >60 cardinality
    LotID (75 unique), blank categorical strings, Pass/Fail flags, and Freq weights.
    """
    import math

    specs = dense90_specs()
    vendors2 = ("VendorA", "VendorB")
    vendors3 = ("V1", "V2", "V3")
    sites = ("Site1", "Site2")

    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([
            "SerialNumber",
            "Vendor",
            "Vendor3",
            "Site",
            "PageTag",
            "LotID",
            "CatWithBlank",
            "Status",
            "Label",
            "Data",
            "FreqWt",
            "MeasX",
            "MeasY",
            "SizeVal",
        ])
        row_num = 0
        for p_idx in range(1, 91):
            cat = f"P{p_idx:02d}"
            sp = specs[cat]
            nom = sp["nominal"]
            half = (sp["usl"] - sp["lsl"]) * 0.5
            for s_i, site in enumerate(sites):
                for v3_i, v3 in enumerate(vendors3):
                    v2 = vendors2[(v3_i + s_i) % 2]
                    for rep in range(3):
                        row_num += 1
                        sn = f"SN2_{s_i}{v3_i}{rep}_{p_idx:02d}"
                        page_tag = "Page1" if (v3_i + rep) % 2 == 0 else "Page2"
                        lot = f"LOT-{(row_num % 75) + 1:03d}"
                        cat_blank = "" if (row_num % 17 == 0) else ("Alpha" if row_num % 2 == 0 else "Beta")
                        # Deterministic spread around Nominal with occasional OOS points
                        wave = math.sin(row_num * 0.73) * half * 0.58 + math.cos(p_idx * 0.31) * half * 0.22
                        bias = (0.04 if v2 == "VendorB" else -0.02) + (0.02 if site == "Site2" else -0.01)
                        val = nom + wave + bias
                        if row_num % 43 == 0:
                            val = sp["usl"] + 0.08  # deliberate OOS high
                        elif row_num % 59 == 0:
                            val = sp["lsl"] - 0.06  # deliberate OOS low
                        status = "FAIL" if (val > sp["usl"] or val < sp["lsl"]) else "PASS"
                        data_str = f"{val:.5f}"
                        # Leave explicit gaps for Connect Through trajectory checks
                        if rep == 0 and p_idx in (10, 45) and v3 == "V1":
                            data_str = ""
                        freq_wt = 1 + (row_num % 3)
                        mx = (p_idx - 45.0) * 0.1 + math.sin(row_num * 0.41) * 0.4
                        my = mx * 0.65 + math.cos(row_num * 0.53) * 0.8 + (0.5 if v2 == "VendorB" else -0.3)
                        sz = 1.0 + (row_num % 5) * 0.4
                        w.writerow([
                            sn, v2, v3, site, page_tag, lot, cat_blank, status,
                            cat, data_str, freq_wt, f"{mx:.4f}", f"{my:.4f}", f"{sz:.2f}",
                        ])
    return out_path


def create_phase2_stats_edge_csv(out_path: Path) -> Path:
    """Edge-case dataset for Box Plot N<3 rule, Tabulate N<=1 -> blank std/var/SE,
    categorical N Missing, Pass/Fail unit trajectories with NaN gaps, >60 unique LotID,
    and Freq/Page/All totals.
    """
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([
            "UnitID",
            "Group",
            "Vendor",
            "Site",
            "PageKey",
            "Step",
            "Outcome",
            "CatMissing",
            "LotID",
            "Val",
            "XVal",
            "YVal",
            "Weight",
        ])
        row_idx = 0
        # Normal groups (n=10 each)
        for grp, base in (("G_Alpha", 10.0), ("G_Beta", 12.0)):
            for i in range(10):
                row_idx += 1
                val = base + (i - 4.5) * 0.35
                w.writerow([
                    f"U{row_idx:03d}",
                    grp,
                    "VendorA" if i % 2 == 0 else "VendorB",
                    "Site1" if i < 5 else "Site2",
                    "P1" if i % 2 == 0 else "P2",
                    f"S{(i % 5) + 1:02d}",
                    "FAIL" if (grp == "G_Beta" and i == 9) else "PASS",
                    "" if i == 3 else ("TypeX" if i % 2 == 0 else "TypeY"),
                    f"ID-{(row_idx % 75) + 1:02d}",
                    f"{val:.4f}",
                    f"{i * 1.1:.3f}",
                    f"{val * 0.8 + (i % 3) * 0.2:.4f}",
                    1 + (i % 3),
                ])
        # G_Pair (n=2): excluded from Box Plot (n < 3), valid std/var
        for i in range(2):
            row_idx += 1
            w.writerow([
                f"U{row_idx:03d}", "G_Pair", "VendorA", "Site1", "P1",
                f"S{i + 1:02d}", "PASS", "TypeX", f"ID-{(row_idx % 75) + 1:02d}",
                f"{11.0 + i * 0.5:.4f}", f"{i:.3f}", f"{5.0 + i:.4f}", 2,
            ])
        # G_Singleton (n=1): excluded from Box Plot AND blank Std Dev / Var / SE / CV in Tabulate
        row_idx += 1
        w.writerow([
            f"U{row_idx:03d}", "G_Singleton", "VendorB", "Site2", "P2",
            "S01", "PASS", "", "ID-75", "14.2500", "2.500", "7.1000", 1,
        ])

        # Multi-step Pass/Fail unit trajectories with NaN gaps (Step S03 blank on FAIL unit)
        for u_num in range(1, 9):
            is_fail = u_num in (3, 7)
            uid = f"TRJ-{u_num:02d}"
            for st in range(1, 7):
                row_idx += 1
                if is_fail and st == 3:
                    val_s = ""  # deliberate NaN gap for Connect Through
                else:
                    v = (13.6 if (is_fail and st >= 4) else 10.2) + st * 0.15 + (u_num - 4) * 0.12
                    val_s = f"{v:.4f}"
                w.writerow([
                    uid,
                    "G_Traj",
                    "VendorA" if u_num % 2 == 1 else "VendorB",
                    "Site1" if u_num <= 4 else "Site2",
                    "P1" if u_num <= 4 else "P2",
                    f"S{st:02d}",
                    "FAIL" if is_fail else "PASS",
                    "" if (st == 6 and u_num % 3 == 0) else "TypeZ",
                    f"ID-{(row_idx % 75) + 1:02d}",
                    val_s,
                    f"{st:.3f}",
                    val_s,
                    1,
                ])
    return out_path


def create_phase2_fixtures(out_dir: Path) -> dict[str, Path]:
    """Generate deterministic Phase 2 Playwright fixtures into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    return {
        "dense90_csv": create_phase2_dense90_stacked_csv(out_dir / "phase2_dense90_stacked.csv"),
        "stats_edge_csv": create_phase2_stats_edge_csv(out_dir / "phase2_stats_edge.csv"),
    }


def phase3_fleet_specs() -> dict[str, dict[str, float]]:
    """Spec limits for the Phase 3 synthetic Fleet workbook (10AA intentionally distinct from 20AA)."""
    return {
        "20AA": {"lsl": 0.00, "nominal": 0.25, "usl": 0.50},
        "20AB": {"lsl": 0.00, "nominal": 0.25, "usl": 0.50},
        "20AC": {"lsl": 0.00, "nominal": 0.25, "usl": 0.50},
        "21AA": {"lsl": -0.20, "nominal": 0.00, "usl": 0.20},
        "221A": {"lsl": -0.20, "nominal": 0.00, "usl": 0.20},
        "2.1A": {"lsl": 0.00, "nominal": 0.20, "usl": 0.40},
        "2.2A": {"lsl": -0.15, "nominal": 0.00, "usl": 0.15},
        "3.1A": {"lsl": 0.00, "nominal": 0.20, "usl": 0.40},
        "4.1A": {"lsl": 0.00, "nominal": 0.20, "usl": 0.40},
        "3.2A": {"lsl": -0.15, "nominal": 0.00, "usl": 0.15},
        "4.2B": {"lsl": -0.15, "nominal": 0.00, "usl": 0.15},
        "10AA": {"lsl": 1.00, "nominal": 1.50, "usl": 2.00},
        "11AA": {"lsl": -0.20, "nominal": 0.00, "usl": 0.20},
        "30AA": {"lsl": 0.00, "nominal": 0.30, "usl": 0.60},
        "31AA": {"lsl": -0.20, "nominal": 0.00, "usl": 0.20},
        "12AA": {"lsl": 0.10, "nominal": 0.40, "usl": 0.70},
        "12AB": {"lsl": 0.10, "nominal": 0.40, "usl": 0.70},
    }


def create_phase3_fleet_xlsx(out_path: Path) -> Path:
    """Synthetic Fleet workbook covering all 11 regex metric templates + generic
    `12(VW2TC GAP)` fallback, 5x5+blank vendor levels (forcing 4x4 pagination),
    exact deterministic Pass/Fail SNs, and distinct `10AA` vs `20AA` specs.
    """
    specs = phase3_fleet_specs()
    meas_cols = list(specs.keys())
    headers = [
        "SerialNumber",
        "Top Case VEndor",
        "Bottom Case VEndor",
        "Housing VEndor",
        "TrackPad VEndor",
        "AudioJack Board VEndor",
        "USBC Flex VEndor",
        "12(VW2TC GAP)",
        *meas_cols,
    ]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FleetData"
    ws.append(headers)

    # Embedded USL / Nominal / LSL limit rows (header_row = 1)
    ws.append(["Upper Limit"] + [""] * 7 + [specs[c]["usl"] for c in meas_cols])
    ws.append(["Nominal"] + [""] * 7 + [specs[c]["nominal"] for c in meas_cols])
    ws.append(["Lower Limit"] + [""] * 7 + [specs[c]["lsl"] for c in meas_cols])

    tc_vendors = ["TC_A", "TC_B", "TC_C", "TC_D", "TC_E"]
    bc_vendors = ["BC_1", "BC_2", "BC_3", "BC_4", "BC_5"]

    # Deterministic 20(BC2TC GAP) OOS overrides:
    # 4 failing SNs / 40 total = 10.0% fail rate, 5 OOS points total
    oos_overrides: dict[str, dict[str, float]] = {
        "FLT0005": {"20AA": 0.62},                   # TC_A (1 fail, 1 oos)
        "FLT0012": {"20AB": -0.08},                  # TC_B (1 fail, 1 oos)
        "FLT0019": {"20AA": 0.58, "20AC": 0.65},     # TC_A (1 fail, 2 oos)
        "FLT0026": {"20AC": 0.55},                   # TC_C (1 fail, 1 oos)
    }

    for i in range(40):
        sn = f"FLT{i + 1:04d}"
        # Explicit TC assignments for failing units + blank "" for FLT0039/FLT0040 -> "(Missing)"
        if i >= 38:
            tc = ""
        elif sn == "FLT0005" or sn == "FLT0019":
            tc = "TC_A"
        elif sn == "FLT0012":
            tc = "TC_B"
        elif sn == "FLT0026":
            tc = "TC_C"
        else:
            tc = tc_vendors[i % len(tc_vendors)]
        bc = bc_vendors[i % len(bc_vendors)]
        hs = "HS_1" if i % 2 == 0 else "HS_2"
        tp = "TP_1" if (i // 2) % 2 == 0 else "TP_2"
        aj = "AJ_1" if (i % 3) != 0 else "AJ_2"
        usb = "USB_1" if i < 20 else "USB_2"

        vals: dict[str, float] = {}
        for c_idx, col in enumerate(meas_cols):
            sp = specs[col]
            span = sp["usl"] - sp["lsl"]
            # Keep non-overridden points cleanly inside specs (around +/- 25% of span)
            offset = (((i * 7 + c_idx * 3) % 11) - 5) * 0.045 * span
            vals[col] = round(sp["nominal"] + offset, 4)
        # Apply deliberate 20xx OOS failures
        for col, ov in oos_overrides.get(sn, {}).items():
            vals[col] = ov
        # Make 12AA also fail on FLT0003 for generic fallback fail-rate visibility
        if sn == "FLT0003":
            vals["12AA"] = 0.85
        status_12 = "FAIL" if (vals["12AA"] > 0.70 or vals["12AB"] > 0.70) else "PASS"

        ws.append([sn, tc, bc, hs, tp, aj, usb, status_12, *[vals[c] for c in meas_cols]])

    wb.save(out_path)
    wb.close()
    return out_path


def create_phase3_fixtures(out_dir: Path) -> dict[str, Path]:
    """Generate deterministic Phase 3 Playwright fixtures into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    return {
        "fleet_xlsx": create_phase3_fleet_xlsx(out_dir / "phase3_fleet.xlsx"),
    }


def _build_rev722_workbook(out_path: Path, shift: float, inject_health_issues: bool) -> Path:
    """Create a multi-sheet Rev 7-22 CPK workbook with real merged cells through row 80."""
    wb = openpyxl.Workbook()

    # Sheet 1: FAI_Gap (2 two-sided points + 1 SingleSide-USL point)
    ws1 = wb.active
    ws1.title = "FAI_Gap"
    ws1.cell(1, 1, "Synthetic Rev 7-22 CPK Report — Gap")
    ws1.merge_cells(start_row=1, start_column=1, end_row=1, end_column=4)

    # Row 2: Dim. No. merged across cols 2-3 for DIM01
    ws1.cell(2, 1, "Dim. No.")
    ws1.cell(2, 2, "DIM01")
    ws1.merge_cells(start_row=2, start_column=2, end_row=2, end_column=3)
    ws1.cell(2, 4, "DIM02")

    ws1.cell(3, 1, "Description")
    ws1.cell(3, 2, "Gap Check A")
    ws1.cell(3, 3, "Gap Check A")
    ws1.cell(3, 4, "One-Sided Flush")

    ws1.cell(4, 1, "Dim. Type")
    ws1.cell(4, 2, "TwoSide")
    ws1.cell(4, 3, "TwoSide")
    ws1.cell(4, 4, "SingleSide-USL")

    ws1.cell(5, 1, "Point No.")
    ws1.cell(5, 2, "P01")
    ws1.cell(5, 3, "P02")
    ws1.cell(5, 4, "P01")

    ws1.cell(6, 1, "Nominal")
    ws1.cell(6, 2, 0.50)
    ws1.cell(6, 3, 0.50)
    ws1.cell(6, 4, 0.00)

    ws1.cell(7, 1, "Tol. Max. (+)")
    ws1.cell(7, 2, 0.50)
    ws1.cell(7, 3, 0.50)
    ws1.cell(7, 4, 0.40)

    ws1.cell(8, 1, "Tol. Min. (-)")
    ws1.cell(8, 2, -0.50)
    ws1.cell(8, 3, -0.50)
    ws1.cell(8, 4, None)

    ws1.cell(9, 1, "USL")
    ws1.cell(9, 2, 1.00)
    ws1.cell(9, 3, 1.00)
    ws1.cell(9, 4, 0.40)

    ws1.cell(10, 1, "LSL")
    ws1.cell(10, 2, 0.00)
    ws1.cell(10, 3, 0.00)
    ws1.cell(10, 4, None)

    ws1.cell(11, 1, "Mean")
    ws1.cell(12, 1, "Std Dev")
    ws1.cell(13, 1, "Cp")
    ws1.cell(14, 1, "Cpkl")
    ws1.cell(15, 1, "Cpku")
    ws1.cell(16, 1, "Cpk")

    for s_idx in range(1, 13):
        r = 16 + s_idx
        ws1.cell(r, 1, f"S{s_idx:02d}")
        v1 = round(0.48 + shift + ((s_idx % 5) - 2) * 0.06, 4)
        v2 = round(0.52 - shift + ((s_idx % 4) - 1.5) * 0.05, 4)
        v3 = round(0.18 + shift * 0.4 + ((s_idx % 3) - 1) * 0.04, 4)
        if inject_health_issues and s_idx == 4:
            ws1.cell(r, 2, "#VALUE!")
        elif inject_health_issues and s_idx == 7:
            ws1.cell(r, 2, 99999)
        else:
            ws1.cell(r, 2, v1)
        ws1.cell(r, 3, v2)
        ws1.cell(r, 4, v3)

    # Merged footer note touching row 80 to confirm merged-cell expansion up to row 80
    ws1.cell(78, 1, "Note: Merged region through row 80")
    ws1.merge_cells(start_row=78, start_column=1, end_row=80, end_column=4)

    # Sheet 2: FAI_Profile (proves multi-sheet FAI tabs)
    ws2 = wb.create_sheet("FAI_Profile")
    ws2.cell(1, 1, "Dim. No.")
    ws2.cell(1, 2, "PROF01")
    ws2.cell(2, 1, "Point No.")
    ws2.cell(2, 2, "PR1")
    ws2.cell(3, 1, "USL")
    ws2.cell(3, 2, 0.30)
    ws2.cell(4, 1, "Nominal")
    ws2.cell(4, 2, 0.00)
    ws2.cell(5, 1, "LSL")
    ws2.cell(5, 2, -0.30)
    ws2.cell(6, 1, "Cpk")
    for s_idx in range(1, 11):
        ws2.cell(6 + s_idx, 1, f"P{s_idx:02d}")
        ws2.cell(6 + s_idx, 2, round(0.02 + shift * 0.5 + ((s_idx % 5) - 2) * 0.03, 4))

    wb.save(out_path)
    wb.close()
    return out_path


def create_phase4_fa_csv(out_path: Path, run_ts: str, delta: float, with_dup: bool) -> Path:
    """Create synthetic Batch FA CSV with decoy 'Snapshot' column, timestamps, and embedded specs."""
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Snapshot", "SerialNumber", "TestTime", "20AA", "20AB", "20AC", "10AA"])
        w.writerow(["", "Upper Limit", "", 0.50, 0.50, 0.50, 2.00])
        w.writerow(["", "Nominal", "", 0.25, 0.25, 0.25, 1.50])
        w.writerow(["", "Lower Limit", "", 0.00, 0.00, 0.00, 1.00])
        w.writerow(["Snap1", "FA_SYN_01", run_ts, round(0.24 + delta, 4), round(0.28 + delta, 4), round(0.22 + delta, 4), round(1.48 + delta, 4)])
        if with_dup:
            w.writerow(["Snap1_dup", "FA_SYN_01", run_ts, round(0.24 + delta, 4), round(0.28 + delta, 4), round(0.22 + delta, 4), round(1.48 + delta, 4)])
        w.writerow(["Snap2", "FA_SYN_02", run_ts, round(0.30 + delta, 4), round(0.20 + delta, 4), round(0.56 if delta > 0 else 0.26, 4), round(1.55 + delta, 4)])
        if with_dup:
            w.writerow(["Snap3", "FA_SYN_03", run_ts, 0.23, 0.25, 0.27, 1.49])
    return out_path


def create_phase4_cmm_utf16le(out_path: Path) -> Path:
    """UTF-16LE BOM CMM :BEGIN/:END file with concatenated :END:BEGIN and Top Case Y in [-200, 0]."""
    import math

    lines: list[str] = []
    for u_idx, unit in enumerate(("UNIT_TC_1", "UNIT_TC_2")):
        if u_idx == 0:
            lines.append(":BEGIN")
        else:
            lines.append(":END\t:BEGIN")
        lines.append(f"Prompt 2: Input\t{unit}")
        pt = 0
        for ix in range(8):
            x = -140.0 + ix * 40.0
            for iy in range(6):
                y = -190.0 + iy * 36.0
                if -115.0 < x < 115.0 and -165.0 < y < -105.0:
                    continue
                pt += 1
                z = 0.04 * math.sin(x / 60.0) + 0.05 * math.cos(y / 50.0) + u_idx * 0.015
                lines.append(f"Point {pt}\tLocation X\t{x:.3f}\tLocation Y\t{y:.3f}\tLocation Z\t{z:.5f}")
    lines.append(":END")
    content = "\r\n".join(lines) + "\r\n"
    out_path.write_bytes(b"\xff\xfe" + content.encode("utf-16-le"))
    return out_path


def create_phase4_bottomcase_jrp(out_path: Path) -> Path:
    """JMP .jrp script for Bottom Case flatness (Y in [-100, 100])."""
    import math

    xs, ys, zs = [], [], []
    for ix in range(12):
        x = -140.0 + ix * (280.0 / 11.0)
        for iy in range(8):
            y = -92.0 + iy * (184.0 / 7.0)
            z = 0.03 * ((x / 140.0) ** 2 - (y / 92.0) ** 2) + 0.02 * math.sin(x / 50.0)
            xs.append(f"{x:.3f}")
            ys.append(f"{y:.3f}")
            zs.append(f"{z:.5f}")
    jrp = (
        'New Table( "Bottom_Case_Synthetic",\n'
        f'    New Column( "X", Numeric, "Continuous", Set Values( [{", ".join(xs)}] ) ),\n'
        f'    New Column( "Y", Numeric, "Continuous", Set Values( [{", ".join(ys)}] ) ),\n'
        f'    New Column( "Z", Numeric, "Continuous", Set Values( [{", ".join(zs)}] ) )\n'
        ');\n'
    )
    out_path.write_text(jrp, encoding="utf-8")
    return out_path


def create_phase4_topsub_bundle(out_dir: Path) -> dict[str, Path]:
    """Template 8: paired TopSub + FATP + Mapping List .xlsx with 1-char fuzzy SN."""
    ts_path = out_dir / "template8_topsub.xlsx"
    fa_path = out_dir / "template8_fatp.xlsx"
    mp_path = out_dir / "template8_mapping.xlsx"

    wb_ts = openpyxl.Workbook()
    ws_ts = wb_ts.active
    ws_ts.title = "TopSub"
    ws_ts.append(["TC_SN", "20AA", "20AB", "20AC"])
    ws_ts.append(["Upper Limit", 0.50, 0.50, 0.50])
    ws_ts.append(["Nominal", 0.25, 0.25, 0.25])
    ws_ts.append(["Lower Limit", 0.00, 0.00, 0.00])

    wb_fa = openpyxl.Workbook()
    ws_fa = wb_fa.active
    ws_fa.title = "FATP"
    ws_fa.append(["SerialNumber", "Config", "20AA", "20AB", "20AC"])
    ws_fa.append(["Upper Limit", "", 0.50, 0.50, 0.50])
    ws_fa.append(["Nominal", "", 0.25, 0.25, 0.25])
    ws_fa.append(["Lower Limit", "", 0.00, 0.00, 0.00])

    wb_mp = openpyxl.Workbook()
    ws_mp = wb_mp.active
    ws_mp.title = "Mapping"
    ws_mp.append(["TC_SN", "SerialNumber", "Top Case Vendor", "Bottom Case Vendor"])

    for i in range(1, 11):
        tc_sn = f"TC_SYN_{i:04d}"
        ft_sn = f"FT_SYN_{i:04d}"
        a_ts = round(0.20 + (i % 4) * 0.03, 4)
        b_ts = round(0.22 + (i % 3) * 0.03, 4)
        c_ts = round(0.24 + (i % 5) * 0.02, 4)
        ws_ts.append([tc_sn, a_ts, b_ts, c_ts])

        a_ft = 0.68 if i == 4 else round(a_ts + 0.04, 4)
        b_ft = round(b_ts + 0.03, 4)
        c_ft = -0.09 if i == 8 else round(c_ts + 0.02, 4)
        ws_fa.append([ft_sn, "CFG-A" if i <= 5 else "CFG-B", a_ft, b_ft, c_ft])

        # 1-char typo on unit 7 (11 chars, LCS=10 => Indel ratio = 90.9% >= 85%)
        mp_tc = "TC_SYN_00X7" if i == 7 else tc_sn
        ws_mp.append([mp_tc, ft_sn, "TC_V1" if i % 2 == 1 else "TC_V2", "BC_V1" if i <= 5 else "BC_V2"])

    wb_ts.save(ts_path)
    wb_ts.close()
    wb_fa.save(fa_path)
    wb_fa.close()
    wb_mp.save(mp_path)
    wb_mp.close()
    return {"topsub_xlsx": ts_path, "fatp_xlsx": fa_path, "topsub_map_xlsx": mp_path}


def create_phase4_fixtures(out_dir: Path) -> dict[str, Path]:
    """Generate deterministic Phase 4 Playwright fixtures (Templates 5-8) into ``out_dir``."""
    out_dir.mkdir(parents=True, exist_ok=True)
    out = {
        "cpk_vendor_a": _build_rev722_workbook(out_dir / "vendor_a_rev722.xlsx", shift=-0.03, inject_health_issues=True),
        "cpk_vendor_b": _build_rev722_workbook(out_dir / "vendor_b_rev722.xlsx", shift=0.05, inject_health_issues=False),
        "fa_t0": create_phase4_fa_csv(out_dir / "fa_t0.csv", "2026-12-01 08:00:00", delta=0.0, with_dup=True),
        "fa_t1": create_phase4_fa_csv(out_dir / "fa_t1.csv", "2026-12-02 10:30:00", delta=0.04, with_dup=False),
        "flat_top_cmm": create_phase4_cmm_utf16le(out_dir / "flatness_topcase_cmm_utf16le.txt"),
        "flat_bot_jrp": create_phase4_bottomcase_jrp(out_dir / "flatness_bottomcase.jrp"),
    }
    out.update(create_phase4_topsub_bundle(out_dir))
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate synthetic Phase 1/2/3/4 QA fixtures.")
    parser.add_argument(
        "--out",
        type=Path,
        default=Path(__file__).resolve().parent / "fixtures",
        help="Output directory for synthetic fixtures.",
    )
    args = parser.parse_args()
    paths = create_all_fixtures(args.out)
    paths.update(create_phase2_fixtures(args.out))
    paths.update(create_phase3_fixtures(args.out))
    paths.update(create_phase4_fixtures(args.out))
    for key, path in paths.items():
        print(f"{key}: {path}")


if __name__ == "__main__":
    main()

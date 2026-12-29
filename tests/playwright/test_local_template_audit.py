"""Automated canary-leak and functional verification for scripts/local_template_audit.py."""
from __future__ import annotations

import csv
import getpass
import json
import shutil
import subprocess
import sys
import zlib
import struct
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures_gen  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_SCRIPT = REPO_ROOT / "scripts" / "local_template_audit.py"
DOCS_HTML = REPO_ROOT / "docs" / "index.html"


def _write_tiny_png(out_path: Path) -> Path:
    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    raw = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + _chunk(b"IEND", b"")
    )
    out_path.write_bytes(raw)
    return out_path


def _write_canary_csv(out_path: Path) -> Path:
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["SerialNumber", "Vendor_SecretCorp", "Site_Code", "Gap_A", "Gap_B", "Gap_C", "Gap_D"])
        for i in range(1, 11):
            w.writerow([
                f"CANARYSN98765{i}",
                "SecretFactoryAlpha" if i % 2 == 0 else "SecretFactoryBeta",
                "HiddenSiteZ",
                round(1.0 + i * 0.01, 3),
                round(2.0 + i * 0.02, 3),
                round(3.0 + i * 0.01, 3),
                round(4.0 - i * 0.01, 3),
            ])
    return out_path


def test_local_template_audit_zero_leak_and_roles(tmp_path: Path) -> None:
    data_dir = tmp_path / "SecretClient_CanaryDir"
    sub_vendor = data_dir / "Subfolder_VendorSecretOmega"
    sub_vendor.mkdir(parents=True)
    out_dir = tmp_path / "audit_out"

    p1_tmp = tmp_path / "_gen_p1"
    p3_tmp = tmp_path / "_gen_p3"
    p4_tmp = tmp_path / "_gen_p4"
    p1 = fixtures_gen.create_all_fixtures(p1_tmp)
    p3 = fixtures_gen.create_phase3_fixtures(p3_tmp)
    p4 = fixtures_gen.create_phase4_fixtures(p4_tmp)

    shutil.copy2(p3["fleet_xlsx"], data_dir / "CanaryProj_CanaryPersonXYZ_FleetRaw.xlsx")
    shutil.copy2(p4["cpk_vendor_a"], sub_vendor / "C02CANARY8888_CPK_V1.xlsx")
    shutil.copy2(p4["cpk_vendor_b"], sub_vendor / "C02CANARY8889_CPK_V2.xlsx")
    shutil.copy2(p4["fa_t0"], data_dir / "CanaryFA_T0.csv")
    shutil.copy2(p4["fa_t1"], data_dir / "CanaryFA_T1.csv")
    shutil.copy2(p4["flat_top_cmm"], data_dir / "CanaryFlat_TC.txt")
    shutil.copy2(p4["flat_bot_jrp"], data_dir / "CanaryFlat_BC.jrp")
    shutil.copy2(p4["topsub_xlsx"], data_dir / "CanaryTopSub.xlsx")
    shutil.copy2(p4["fatp_xlsx"], data_dir / "CanaryFATP.xlsx")
    shutil.copy2(p4["topsub_map_xlsx"], data_dir / "CanaryMappingList.xlsx")
    shutil.copy2(p1["build_matrix"], data_dir / "CanaryBuildMatrix.xlsx")
    shutil.copy2(p1["insight_raw"], data_dir / "CanaryInsightRaw.xlsx")
    shutil.copy2(p1["mapping_list"], data_dir / "CanaryUnitMap.xlsx")
    _write_canary_csv(data_dir / "CanaryCols_Measurements.csv")
    _write_tiny_png(data_dir / "CanaryDrawing_CAD.png")
    (data_dir / "CorruptCanaryWorkbook.xlsx").write_bytes(b"NOT_A_ZIP_CANARY_ERR_SECRET999")

    proc = subprocess.run(
        [
            sys.executable,
            str(AUDIT_SCRIPT),
            "--data-dir", str(data_dir),
            "--html", str(DOCS_HTML),
            "--out-dir", str(out_dir),
            "--timeout", "45",
        ],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert proc.returncode == 0, f"Audit failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    md_path = out_dir / "audit_report_redacted.md"
    json_path = out_dir / "audit_report_redacted.json"
    map_path = out_dir / "LOCAL_ONLY_DO_NOT_SHARE_map.json"
    assert md_path.is_file()
    assert json_path.is_file()
    assert map_path.is_file()

    md_txt = md_path.read_text(encoding="utf-8")
    json_txt = json_path.read_text(encoding="utf-8")
    combined_low = (md_txt + "\n" + json_txt).lower()

    canary_secrets = [
        "SecretClient_CanaryDir",
        "CanaryProj",
        "CanaryPersonXYZ",
        "VendorSecretOmega",
        "C02CANARY8888",
        "C02CANARY8889",
        "CanaryDrawing",
        "CorruptCanaryWorkbook",
        "Vendor_SecretCorp",
        "CANARYSN987654",
        "CANARYSN987651",
        "SecretFactoryAlpha",
        "SecretFactoryBeta",
        "HiddenSiteZ",
        "FA_SYN_01",
        "FT_SYN_0004",
        "UNIT_TC_1",
        "FAI_Gap",
        "NOT_A_ZIP_CANARY_ERR",
        str(tmp_path),
    ]
    user = getpass.getuser()
    if user and len(user) >= 3:
        canary_secrets.append(user)

    leaked = [s for s in canary_secrets if s.lower() in combined_low]
    assert not leaked, f"Canary secrets leaked into redacted report: {leaked}"

    report = json.loads(json_txt)
    assert report["boot"]["file_uri_ok"] is True, report["boot"]
    assert report["boot"]["http_ok"] is True, report["boot"]
    assert report["network"]["external_requests_blocked"] == 0, report["network"]

    all_roles = {r for f in report["files"] for r in f.get("roles", [])}
    assert {"cpk_rev722", "flatness", "measurement", "build_matrix", "mapping_list"}.issubset(all_roles), all_roles

    local_map = json.loads(map_path.read_text(encoding="utf-8"))
    by_name = {v: k for k, v in local_map.items()}
    by_id = {f["file_id"]: f for f in report["files"]}

    corrupt_rec = by_id[by_name["CorruptCanaryWorkbook.xlsx"]]
    assert corrupt_rec["status"] == "FAIL", corrupt_rec
    assert corrupt_rec["errors"], corrupt_rec

    png_rec = by_id[by_name["CanaryDrawing_CAD.png"]]
    assert png_rec["status"] == "SKIPPED_NON_DATA", png_rec

    cf = report["cross_file"]
    assert cf["cpk_multi_vendor"] and cf["cpk_multi_vendor"]["vendor_count"] >= 2, cf["cpk_multi_vendor"]
    assert cf["fa_multi_file"] and cf["fa_multi_file"]["overlap_sn_count"] >= 1, cf["fa_multi_file"]
    assert len(cf["auto_map"]) >= 1, cf["auto_map"]
    assert len(cf["topsub_bridge"]) >= 1, cf["topsub_bridge"]

    ui = report["ui_smoke"]
    assert ui, "Expected UI smoke results"
    for role, info in ui.items():
        assert info["console_errors_count"] == 0, (role, info)
        assert info["page_errors_count"] == 0, (role, info)
        assert info["ok"] is True, (role, info)

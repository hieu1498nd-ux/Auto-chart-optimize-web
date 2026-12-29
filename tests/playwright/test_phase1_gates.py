"""Phase 1 Playwright E2E Quality Gates for Auto Charting Tool Web Edition.

Verifies Gates 1-5 on both `file://` and ephemeral `http://127.0.0.1:<port>` origins
with zero console errors, zero page errors, and zero external network requests.
"""
from __future__ import annotations

import base64
import functools
import http.server
import io
import os
import re
import socketserver
import sys
import threading
from pathlib import Path
from typing import Iterator

import openpyxl
import pytest
from playwright.sync_api import Browser, Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
DOCS_HTML = DOCS_DIR / "index.html"
SCREENSHOT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "2945d51c-6805-4f13-9b17-e5ae53678590/phase1_screenshots"
)
MAX_HTML_BYTES = int(3.0 * 1024 * 1024)

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures_gen  # noqa: E402


@pytest.fixture(scope="session")
def synthetic_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out_dir = tmp_path_factory.mktemp("aco_phase1_fixtures")
    return fixtures_gen.create_all_fixtures(out_dir)


def _origin_url(mode: str, http_base_url: str) -> str:
    if mode == "file":
        return DOCS_HTML.resolve().as_uri()
    return f"{http_base_url}/index.html"


def _is_allowed_url(url: str) -> bool:
    return (
        url.startswith("file:")
        or url.startswith("http://127.0.0.1")
        or url.startswith("https://127.0.0.1")
        or url.startswith("blob:")
        or url.startswith("data:")
        or url.startswith("about:")
    )


def _open_app(
    browser: Browser,
    url: str,
    viewport: dict[str, int] | None = None,
) -> tuple[Page, list[str], list[str], list[str]]:
    ctx = browser.new_context(viewport=viewport or {"width": 1280, "height": 820})
    page = ctx.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    external_reqs: list[str] = []

    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )
    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on(
        "request",
        lambda req: external_reqs.append(req.url) if not _is_allowed_url(req.url) else None,
    )
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector("#engine-badge.ok", state="attached", timeout=20000)
    return page, console_errors, page_errors, external_reqs


def _assert_clean(console_errors: list[str], page_errors: list[str], external_reqs: list[str]) -> None:
    assert not external_reqs, f"Forbidden external requests: {external_reqs}"
    assert not page_errors, f"Uncaught page errors: {page_errors}"
    assert not console_errors, f"Console errors: {console_errors}"


def _load_template1_via_ui(page: Page, path: Path) -> None:
    page.locator("#file-input").set_input_files(str(path))
    page.wait_for_selector("#modal-backdrop.open #preview-header-row", timeout=15000)
    page.wait_for_selector("#preview-grid-wrap tbody tr", timeout=15000)
    assert page.locator("#preview-header-row").input_value() == "2"
    page.locator("#preview-btn-load").click()
    page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
    page.wait_for_function(
        "() => window.Aco && window.Aco.state && window.Aco.state.schema && window.Aco.state.schema.row_count === 12",
        timeout=15000,
    )


def _assert_cancel_left_of_primary(page: Page, modal_label: str) -> None:
    page.wait_for_selector("#modal-backdrop.open #modal-footer button", timeout=10000)
    boxes = page.evaluate(
        """() => {
            const foot = document.querySelector('#modal-footer');
            const btns = Array.from(foot.querySelectorAll('button')).filter(b => b.offsetParent !== null);
            return btns.map(b => {
                const r = b.getBoundingClientRect();
                return { text: b.textContent.trim(), role: b.dataset.role || '', cls: b.className, x: r.x, w: r.width };
            });
        }"""
    )
    cancel_btns = [
        b
        for b in boxes
        if b["role"] == "cancel" or re.search(r"^(cancel|close|hủy|đóng|取消|关闭)$", b["text"], re.I)
    ]
    primary_btns = [b for b in boxes if b["role"] == "primary" or "btn-primary" in b["cls"]]
    assert cancel_btns, f"{modal_label}: no Cancel/Close button found in {boxes}"
    assert primary_btns, f"{modal_label}: no primary button found in {boxes}"
    assert cancel_btns[0]["x"] < primary_btns[-1]["x"], (
        f"{modal_label}: Cancel/Close ({cancel_btns[0]}) must be strictly LEFT of primary ({primary_btns[-1]})"
    )


def _exec_wasm(page: Page, cmd: dict) -> dict:
    return page.evaluate(
        """async (cmd) => {
            const res = await window.AcoEngine.exec(cmd);
            return res.meta;
        }""",
        cmd,
    )


def _export_bytes(page: Page, op: str, table_id: int) -> bytes:
    b64 = page.evaluate(
        """async ({ op, table_id }) => {
            const { bin } = await window.AcoEngine.exec({ op, table_id });
            let s = '';
            for (let i = 0; i < bin.length; i++) s += String.fromCharCode(bin[i]);
            return btoa(s);
        }""",
        {"op": op, "table_id": table_id},
    )
    return base64.b64decode(b64)


# ---------------------------------------------------------------------------
# Gate 1: Boot & Offline Invariants
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["file", "http"])
def test_gate1_boot_and_offline(browser: Browser, http_base_url: str, mode: str) -> None:
    assert DOCS_HTML.exists(), f"Missing built bundle: {DOCS_HTML}"
    html_size = DOCS_HTML.stat().st_size
    assert html_size <= MAX_HTML_BYTES, f"Bundle size {html_size} exceeds 3.0 MB ({MAX_HTML_BYTES})"

    html_text = DOCS_HTML.read_text(encoding="utf-8")
    ext_tags = re.findall(r'<(?:script|link)[^>]+(?:src|href)\s*=\s*["\']https?://', html_text, flags=re.I)
    assert not ext_tags, f"External CDN tags found: {ext_tags}"

    page, c_errs, p_errs, ext_reqs = _open_app(browser, _origin_url(mode, http_base_url))
    try:
        badge_text = page.locator("#engine-badge").text_content() or ""
        assert re.search(r"worker|main", badge_text, re.I), f"Unexpected WASM badge text: {badge_text!r}"
        assert page.locator("#engine-badge").is_visible()
        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 2: JMP 17/18 Pro Visual, Theme, Zero Zebra, Header <= 960, Modals
# ---------------------------------------------------------------------------
def test_gate2_visual_theme_i18n_and_modals(
    browser: Browser, http_base_url: str, synthetic_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, _origin_url("http", http_base_url))
    try:
        # Light mode exact colors
        light_colors = page.evaluate(
            """() => ({
                theme: document.documentElement.dataset.theme,
                bodyBg: getComputedStyle(document.body).backgroundColor,
                statusBg: getComputedStyle(document.querySelector('#status-bar')).backgroundColor,
            })"""
        )
        assert light_colors["theme"] == "light"
        assert light_colors["bodyBg"] == "rgb(247, 248, 243)", light_colors
        assert light_colors["statusBg"] == "rgb(239, 240, 235)", light_colors

        # Dark mode live flip + status bar flips cleanly
        page.locator("#btn-theme").click()
        dark_colors = page.evaluate(
            """() => ({
                theme: document.documentElement.dataset.theme,
                bodyBg: getComputedStyle(document.body).backgroundColor,
                statusBg: getComputedStyle(document.querySelector('#status-bar')).backgroundColor,
            })"""
        )
        assert dark_colors["theme"] == "dark"
        assert dark_colors["bodyBg"] == "rgb(15, 23, 42)", dark_colors
        assert dark_colors["statusBg"] == "rgb(22, 32, 50)", dark_colors
        assert dark_colors["statusBg"] != light_colors["statusBg"]

        # Header scrollWidth <= 960 at 960x620 across EN, VI, ZH
        page.set_viewport_size({"width": 960, "height": 620})
        for lang in ("en", "vi", "zh"):
            page.locator("#lang-select").select_option(lang)
            hdr = page.evaluate(
                """() => {
                    const el = document.querySelector('#top-header');
                    const rect = el.getBoundingClientRect();
                    const children = Array.from(el.querySelectorAll('button, select')).filter(c => c.offsetParent !== null);
                    const maxRight = Math.max(0, ...children.map(c => c.getBoundingClientRect().right));
                    return { scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, right: rect.right, maxRight };
                }"""
            )
            assert hdr["scrollWidth"] <= 960, f"lang={lang} header scrollWidth={hdr['scrollWidth']} > 960"
            assert hdr["maxRight"] <= hdr["right"] + 1, f"lang={lang} header child overflows right edge: {hdr}"

        page.locator("#lang-select").select_option("en")
        page.set_viewport_size({"width": 1280, "height": 820})

        # Modal 1: Preview modal (Template 1)
        page.locator("#file-input").set_input_files(str(synthetic_fixtures["insight_raw"]))
        page.wait_for_selector("#modal-backdrop.open #preview-header-row", timeout=15000)
        _assert_cancel_left_of_primary(page, "Preview Modal")
        page.locator("#preview-btn-load").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
        page.wait_for_function("() => window.Aco.state.schema && window.Aco.state.schema.row_count === 12")

        # Zero zebra striping check in Data Table (Dark mode, then Light mode)
        page.locator('.navtab[data-tab="data"]').click()
        page.wait_for_selector(".vtable-grid-row", timeout=10000)
        for theme_label in ("dark", "light"):
            if theme_label == "light":
                page.locator("#btn-theme").click()
            row_bgs = page.evaluate(
                """() => Array.from(document.querySelectorAll('.vtable-grid-row:not(.selected):not(.excluded):not(.hidden-row)'))
                    .slice(0, 6)
                    .map(r => getComputedStyle(r).backgroundColor)"""
            )
            assert len(row_bgs) >= 4, f"Expected >= 4 data rows, got {row_bgs}"
            assert len(set(row_bgs)) == 1, f"Zebra striping detected in {theme_label} mode: {row_bgs}"

        # Modal 2: Guided Tour
        page.locator("#btn-guide").click()
        _assert_cancel_left_of_primary(page, "Guided Tour Modal")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # Modal 3: Stack
        page.locator("#btn-stack").click()
        _assert_cancel_left_of_primary(page, "Stack Modal")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # Modal 4: Spec Limits
        page.locator("#btn-specs").click()
        _assert_cancel_left_of_primary(page, "Spec Limits Modal")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # Modal 5: Formula
        page.locator("#btn-formula").click()
        _assert_cancel_left_of_primary(page, "Formula Modal")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 3: Templates 1-4 End-to-End (both http:// and file:// smoke for T1)
# ---------------------------------------------------------------------------
def test_gate3_templates_1_to_4_end_to_end(
    browser: Browser, http_base_url: str, synthetic_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, _origin_url("http", http_base_url))
    try:
        # ---- Template 1: Insight Raw ----
        page.locator("#file-input").set_input_files(str(synthetic_fixtures["insight_raw"]))
        page.wait_for_selector("#modal-backdrop.open #preview-header-row", timeout=15000)
        page.wait_for_selector("#preview-grid-wrap tbody tr", timeout=15000)
        assert page.locator("#preview-header-row").input_value() == "2"
        lim_text = page.locator("#preview-limits-summary").text_content() or ""
        assert "Suggested Header Row: 2" in lim_text, lim_text
        assert "USL" in lim_text and "LSL" in lim_text, lim_text
        assert page.locator("#preview-auto-clean").is_checked()
        page.locator("#preview-btn-load").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
        page.wait_for_function("() => window.Aco.state.schema && window.Aco.state.schema.row_count === 12")

        t1_id = page.evaluate("() => window.Aco.state.activeTableId")
        t1_schema = page.evaluate("() => window.Aco.state.schema")
        col_names = [c["name"] for c in t1_schema["columns"]]
        rows_meta = _exec_wasm(
            page, {"op": "get_rows", "table_id": t1_id, "start": 0, "count": 50}
        )
        rows = rows_meta["rows"]
        assert len(rows) == 12, f"Expected 12 rows after dropping limits & '----->', got {len(rows)}"

        sn_i = col_names.index("SerialNumber")
        bc_i = col_names.index("BatchCode")
        da_i = col_names.index("Dim_A")
        cc_i = col_names.index("Cycle_Count")
        by_sn = {r[sn_i]: r for r in rows}

        assert all("----->" not in r[sn_i] for r in rows), "Arrow placeholder row was not dropped"
        assert by_sn["SYNTH0000001"][bc_i] == "0042", f"Leading zero lost: {by_sn['SYNTH0000001'][bc_i]!r}"
        assert by_sn["SYNTH0000002"][bc_i] == "0007", f"Leading zero lost: {by_sn['SYNTH0000002'][bc_i]!r}"
        assert by_sn["SYNTH0000004"][da_i] == "", f"Low-mag 999 should be scrubbed, got {by_sn['SYNTH0000004'][da_i]!r}"
        assert by_sn["SYNTH0000005"][da_i] == "", f"123456789 should be scrubbed, got {by_sn['SYNTH0000005'][da_i]!r}"
        assert by_sn["SYNTH0000008"][cc_i].strip() in ("999", "999.0"), (
            f"High-mag Cycle_Count 999 must be preserved, got {by_sn['SYNTH0000008'][cc_i]!r}"
        )

        spec_map = {c["name"]: c.get("spec") for c in t1_schema["columns"]}
        assert spec_map["Dim_A"]["usl"] == pytest.approx(10.5)
        assert spec_map["Dim_A"]["nominal"] == pytest.approx(10.0)
        assert spec_map["Dim_A"]["lsl"] == pytest.approx(9.5)
        assert spec_map["Dim_B"]["usl"] == pytest.approx(5.2)
        assert spec_map["Dim_C"] is None and spec_map["Dim_D"] is None

        # ---- Template 2: PE-Format ----
        page.locator("#file-input").set_input_files(str(synthetic_fixtures["pe_format"]))
        page.wait_for_selector("#modal-backdrop.open #preview-header-row", timeout=15000)
        page.wait_for_selector("#preview-grid-wrap tbody tr", timeout=15000)
        assert page.locator("#preview-header-row").input_value() == "1"
        pe_lim = page.locator("#preview-limits-summary").text_content() or ""
        assert "20AA" in pe_lim or "spec limit" in pe_lim.lower(), pe_lim
        page.locator("#preview-btn-load").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
        page.wait_for_function("() => window.Aco.state.schema && window.Aco.state.schema.row_count === 6")

        pe_schema = page.evaluate("() => window.Aco.state.schema")
        pe_specs = {c["name"]: c.get("spec") for c in pe_schema["columns"]}
        assert pe_specs["20AA"]["usl"] == pytest.approx(0.50)
        assert pe_specs["20AA"]["nominal"] == pytest.approx(0.25)
        assert pe_specs["20AA"]["lsl"] == pytest.approx(0.00)
        assert pe_specs["20AB"]["usl"] == pytest.approx(0.80)
        assert pe_specs["20AC"]["lsl"] == pytest.approx(0.60)

        # ---- Template 3 (Mapping List) + Template 4 (2-Part BM) on Template 1 ----
        page.locator("#file-input").set_input_files(str(synthetic_fixtures["insight_raw"]))
        page.wait_for_selector("#modal-backdrop.open #preview-btn-load", timeout=15000)
        page.locator("#preview-btn-load").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
        page.wait_for_function("() => window.Aco.state.schema && window.Aco.state.schema.row_count === 12")

        page.locator("#lnc-ml-input").set_input_files(str(synthetic_fixtures["mapping_list"]))
        page.wait_for_function("() => window.Aco.state.mlSchema !== null", timeout=15000)
        assert page.locator("#chk-ml-vendor-filter").is_checked()
        tags_txt = page.locator("#ml-col-tags").text_content() or ""
        assert "Top Case Vendor" in tags_txt and "Bottom Case Vendor" in tags_txt, tags_txt
        assert "Notes" not in tags_txt, f"*vendor* filter should exclude Notes: {tags_txt}"

        assert page.locator("#chk-fuzzy-enabled").is_checked()
        page.locator("#btn-auto-map").click()
        page.wait_for_function(
            "() => (document.querySelector('#ml-result-box').textContent || '').includes('Mapped')",
            timeout=15000,
        )
        ml_res_txt = page.locator("#ml-result-box").text_content() or ""
        assert "fuzzy: 1" in ml_res_txt, f"Expected 1 fuzzy match for SYNTH00000X9, got: {ml_res_txt}"

        # Template 4: 2-Part Build Matrix
        page.locator("#lnc-bm-input").set_input_files(str(synthetic_fixtures["build_matrix"]))
        page.wait_for_function(
            "() => (document.querySelector('#bm-structure-summary').textContent || '').includes('Table 2')",
            timeout=15000,
        )
        bm_sum = page.locator("#bm-structure-summary").text_content() or ""
        assert "Table 1: Yes" in bm_sum and "Table 2: Yes" in bm_sum, bm_sum
        assert "Configs: 3" in bm_sum and "Components: 3" in bm_sum, bm_sum

        page.locator("#sel-bm-mode").select_option("table2")
        page.locator("#sel-bm-config").select_option("Config")
        page.locator("#btn-map-bm").click()
        page.wait_for_function(
            "() => window.Aco.state.schema.columns.some(c => c.name === 'Top Cover')",
            timeout=15000,
        )

        mapped_id = page.evaluate("() => window.Aco.state.activeTableId")
        mapped_schema = page.evaluate("() => window.Aco.state.schema")
        m_cols = [c["name"] for c in mapped_schema["columns"]]
        for bad_prefix in ("Raw:", "ML:", "BM:"):
            assert not any(c.startswith(bad_prefix) for c in m_cols), f"Prefix leaked in schema: {m_cols}"

        m_rows = _exec_wasm(
            page, {"op": "get_rows", "table_id": mapped_id, "start": 0, "count": 50}
        )["rows"]
        cfg_i = m_cols.index("Config")
        tc_i = m_cols.index("Top Cover")
        dm_i = m_cols.index("Display Module")
        by_cfg: dict[str, list[str]] = {}
        for r in m_rows:
            by_cfg.setdefault(r[cfg_i], []).append(r[tc_i])
        assert all(v == "AlphaMfg | BetaMfg" for v in by_cfg["CFG-A"]), by_cfg
        assert all(v == "BetaMfg" for v in by_cfg["CFG-B"]), by_cfg
        assert all(v == "AlphaMfg | GammaMfg" for v in by_cfg["CFG-C"]), by_cfg

        dm_b = [r[dm_i] for r in m_rows if r[cfg_i] == "CFG-B"]
        assert all(v == "OptiCorp | LumiTech" for v in dm_b), dm_b

        # Verify Data Table header displays zero Raw:/ML:/BM: prefixes
        page.locator('.navtab[data-tab="data"]').click()
        page.wait_for_selector("#vtable-header .hdr-cell-name", timeout=10000)
        hdr_names = page.evaluate(
            "() => Array.from(document.querySelectorAll('#vtable-header .hdr-cell-name')).map(e => e.textContent.trim())"
        )
        for prefix in ("Raw:", "ML:", "BM:"):
            assert not any(h.startswith(prefix) for h in hdr_names), f"Prefix leaked in Data Table: {hdr_names}"

        # Verify exported CSV & XLSX strip Raw:/ML:/BM: prefixes
        csv_bytes = _export_bytes(page, "export_csv", mapped_id)
        csv_header = csv_bytes.decode("utf-8").splitlines()[0]
        for prefix in ("Raw:", "ML:", "BM:"):
            assert prefix not in csv_header, f"Prefix leaked in CSV header: {csv_header}"

        xlsx_bytes = _export_bytes(page, "export_xlsx", mapped_id)
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
        ws = wb.active
        xlsx_headers = [str(ws.cell(1, c).value or "") for c in range(1, ws.max_column + 1)]
        wb.close()
        for prefix in ("Raw:", "ML:", "BM:"):
            assert not any(h.startswith(prefix) for h in xlsx_headers), f"Prefix leaked in XLSX: {xlsx_headers}"
        assert "Top Cover" in xlsx_headers and "Top Case Vendor" in xlsx_headers

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


def test_gate3_template1_file_protocol(
    browser: Browser, http_base_url: str, synthetic_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, _origin_url("file", http_base_url))
    try:
        _load_template1_via_ui(page, synthetic_fixtures["insight_raw"])
        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 4: Data Table, Transforms, Multi-Stack (#1 & #2) & Spec Limits
# ---------------------------------------------------------------------------
def test_gate4_datatable_transforms_multistack_speclimits(
    browser: Browser, http_base_url: str, synthetic_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, _origin_url("http", http_base_url))
    try:
        _load_template1_via_ui(page, synthetic_fixtures["insight_raw"])
        base_id = page.evaluate("() => window.Aco.state.activeTableId")
        page.locator('.navtab[data-tab="data"]').click()
        page.wait_for_selector(".vtable-grid-row", timeout=10000)

        # Formula column: Dim_A * 2 + 1
        page.locator("#btn-formula").click()
        page.wait_for_selector("#fm-name", timeout=5000)
        page.locator("#fm-name").fill("Dim_A_2x1")
        page.locator("#fm-expr").fill("Dim_A * 2 + 1")
        page.locator("#fm-btn-ok").click()
        page.wait_for_function(
            "() => window.Aco.state.schema.columns.some(c => c.name === 'Dim_A_2x1')",
            timeout=10000,
        )
        cols = page.evaluate("() => window.Aco.state.schema.columns.map(c => c.name)")
        rows_after_f = _exec_wasm(
            page, {"op": "get_rows", "table_id": base_id, "start": 0, "count": 5}
        )["rows"]
        val_f = float(rows_after_f[0][cols.index("Dim_A_2x1")])
        assert val_f == pytest.approx(10.02 * 2 + 1, abs=1e-4), f"Unexpected formula result: {val_f}"

        # Binning
        page.locator("#btn-transforms").click()
        page.locator(".dropdown-item", has_text="Binning Column").click()
        page.wait_for_selector("#bin-col", timeout=5000)
        page.locator("#bin-col").select_option("Dim_A")
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_function(
            "() => window.Aco.state.schema.columns.some(c => c.name === 'Dim_A_Bin')",
            timeout=10000,
        )

        # Standardize
        page.locator("#btn-transforms").click()
        page.locator(".dropdown-item", has_text="Standardize").click()
        page.wait_for_selector("#std-col", timeout=5000)
        page.locator("#std-col").select_option("Dim_A")
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_function(
            "() => window.Aco.state.schema.columns.some(c => c.name === 'Dim_A_Z')",
            timeout=10000,
        )

        # Select Where: Config == CFG-A -> 4 rows
        page.locator("#btn-transforms").click()
        page.locator(".dropdown-item", has_text="Select Where").click()
        page.wait_for_selector("#sw-col", timeout=5000)
        page.locator("#sw-col").select_option("Config")
        page.locator("#sw-op").select_option("==")
        page.locator("#sw-val").fill("CFG-A")
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_function("() => document.querySelector('#rc-sel').textContent.trim() === '4'", timeout=10000)

        # Subset from selected -> 4 rows, then switch back to base_id
        page.locator("#btn-transforms").click()
        page.locator(".dropdown-item", has_text="Subset").click()
        page.wait_for_selector("#to-scope", timeout=5000)
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_function(
            "() => window.Aco.state.schema && window.Aco.state.schema.row_count === 4",
            timeout=10000,
        )
        page.locator("#table-select").select_option(str(base_id))
        page.wait_for_function(
            "(id) => window.Aco.state.activeTableId === id",
            arg=base_id,
            timeout=10000,
        )

        # Fail Only filter
        page.locator("#dt-fail-only").check()
        page.wait_for_function(
            "() => document.querySelectorAll('.vtable-grid-row').length > 0 && document.querySelectorAll('.vtable-grid-row').length < 12",
            timeout=10000,
        )
        fail_row_count = page.locator(".vtable-grid-row").count()
        fail_cell_count = page.locator(".vtable-cell.fail-cell").count()
        assert fail_row_count >= 2, f"Expected >= 2 OOS rows, got {fail_row_count}"
        assert fail_cell_count >= 2, f"Expected >= 2 fail-cell highlights, got {fail_cell_count}"
        page.locator("#dt-fail-only").uncheck()
        page.wait_for_function("() => document.querySelectorAll('.vtable-grid-row').length === 12", timeout=10000)

        # ---- Multi-Stack #1 ----
        page.locator("#btn-stack").click()
        page.wait_for_selector("#stk-keep-all", timeout=5000)
        assert page.locator("#stk-keep-all").is_checked(), "Stack #1 must default to Keep All"
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_A"]').dblclick()
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_B"]').dblclick()
        assert page.locator("#stk-label-col").input_value() == "Label"
        assert page.locator("#stk-data-col").input_value() == "Data"
        page.locator("#stk-btn-ok").click()
        page.wait_for_function(
            "() => window.Aco.state.schema && window.Aco.state.schema.stack_depth === 1",
            timeout=15000,
        )
        s1 = page.evaluate("() => window.Aco.state.schema")
        s1_cols = [c["name"] for c in s1["columns"]]
        assert s1["row_count"] == 24
        assert "Label" in s1_cols and "Data" in s1_cols
        assert "Dim_C" in s1_cols and "Dim_D" in s1_cols and "Cycle_Count" in s1_cols
        s1_specs = {c["name"]: c.get("spec") for c in s1["columns"] if c.get("spec")}
        assert "Cycle_Count" in s1_specs, f"Cycle_Count spec lost on Stack #1: {s1_specs}"

        # ---- Multi-Stack #2 ----
        page.locator("#btn-stack").click()
        page.wait_for_selector("#stk-keep-all", timeout=5000)
        assert page.locator("#stk-keep-all").is_checked(), "Stack #2 MUST default to Keep All!"
        assert page.locator("#stk-label-col").input_value() == "Label 2"
        assert page.locator("#stk-data-col").input_value() == "Data 2"
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_C"]').dblclick()
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_D"]').dblclick()
        page.locator("#stk-btn-ok").click()
        page.wait_for_function(
            "() => window.Aco.state.schema && window.Aco.state.schema.stack_depth === 2",
            timeout=15000,
        )
        s2 = page.evaluate("() => window.Aco.state.schema")
        s2_cols = [c["name"] for c in s2["columns"]]
        assert s2["row_count"] == 48
        for expected_col in ("Label", "Data", "Label 2", "Data 2", "Cycle_Count"):
            assert expected_col in s2_cols, f"Missing {expected_col} after Stack #2: {s2_cols}"
        s2_specs = {c["name"]: c.get("spec") for c in s2["columns"] if c.get("spec")}
        assert "Cycle_Count" in s2_specs, f"Specs lost on Stack #2: {s2_specs}"

        # ---- Spec Limits Modal ----
        page.locator("#table-select").select_option(str(base_id))
        page.wait_for_function(
            "(id) => window.Aco.state.activeTableId === id",
            arg=base_id,
            timeout=10000,
        )
        page.locator("#btn-specs").click()
        page.wait_for_selector("#spec-editor-tbody tr", timeout=5000)

        # Missing Spec filter
        page.locator("#spec-filter-mode").select_option("missing")
        missing_cols = page.evaluate(
            "() => Array.from(document.querySelectorAll('#spec-editor-tbody tr')).map(tr => tr.dataset.col)"
        )
        assert "Dim_C" in missing_cols and "Dim_D" in missing_cols, missing_cols
        assert "Dim_A" not in missing_cols and "Dim_B" not in missing_cols, missing_cols

        # Apply to Filtered
        page.locator("#spec-quick-lsl").fill("1.0")
        page.locator("#spec-quick-nom").fill("2.0")
        page.locator("#spec-quick-usl").fill("3.0")
        page.locator("#btn-spec-apply-filtered").click()
        # Newly populated rows immediately leave "Missing Spec"; switch back to "all" to assert values
        page.locator("#spec-filter-mode").select_option("all")
        assert page.locator('input.spec-cell-input[data-col="Dim_C"][data-field="lsl"]').input_value() == "1"
        assert page.locator('input.spec-cell-input[data-col="Dim_D"][data-field="usl"]').input_value() == "3"

        # Rectangular multi-cell TSV paste (including `=0.56+0.44` -> 1)
        first_lsl = page.locator("#spec-editor-tbody tr").nth(0).locator('input[data-field="lsl"]')
        first_lsl.focus()
        page.evaluate(
            """() => {
                const inp = document.querySelector('#spec-editor-tbody tr input[data-field="lsl"]');
                const dt = new DataTransfer();
                dt.setData('text/plain', '=0.56+0.44\\t2.5\\t4.0\\n0.5\\t1.5\\t2.5');
                const ev = new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true });
                inp.dispatchEvent(ev);
            }"""
        )
        assert page.locator("#spec-editor-tbody tr").nth(0).locator('input[data-field="lsl"]').input_value() == "1"
        assert page.locator("#spec-editor-tbody tr").nth(0).locator('input[data-field="nominal"]').input_value() == "2.5"
        assert page.locator("#spec-editor-tbody tr").nth(0).locator('input[data-field="usl"]').input_value() == "4"
        assert page.locator("#spec-editor-tbody tr").nth(1).locator('input[data-field="lsl"]').input_value() == "0.5"
        assert page.locator("#spec-editor-tbody tr").nth(1).locator('input[data-field="usl"]').input_value() == "2.5"

        # COS # range recovery (`|1BU | -ICG` -> `11BU-11CG` with 3-column Nominal +TOL -TOL)
        page.locator("#spec-ocr-panel .jmp-disc-header").click()
        page.wait_for_selector("#spec-ocr-text", state="visible", timeout=5000)
        page.locator("#spec-ocr-text").fill("|1BU | -ICG  1.00  0.15  0.15")
        page.locator("#btn-spec-parse-text").click()
        page.wait_for_selector("#spec-ocr-preview table tbody tr", timeout=5000)
        preview_txt = page.locator("#spec-ocr-preview").text_content() or ""
        assert "11BU" in preview_txt and "11CG" in preview_txt, f"COS range recovery failed: {preview_txt}"
        assert "0.85" in preview_txt and "1.15" in preview_txt, f"Bounds failed: {preview_txt}"

        # Also assert direct Rust parse_spec_text RPC
        parsed_meta = _exec_wasm(
            page,
            {
                "op": "parse_spec_text",
                "text": "|1BU | -ICG  1.00  0.15  0.15",
                "mode": "nom_plus_minus",
            },
        )
        assert parsed_meta["rows"], f"Empty rows from parse_spec_text: {parsed_meta}"
        r0 = parsed_meta["rows"][0]
        assert r0.get("Start Point") == "11BU" and r0.get("End Point") == "11CG", r0
        assert float(r0.get("Target", r0.get("nominal"))) == pytest.approx(1.0, abs=1e-6)
        assert float(r0.get("LSL", r0.get("lsl"))) == pytest.approx(0.85, abs=1e-6)
        assert float(r0.get("USL", r0.get("usl"))) == pytest.approx(1.15, abs=1e-6)

        page.locator("#spec-btn-ok").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=10000)

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 5: Split View 2-Way Sync & 6 Clean Screenshots (1280x820)
# ---------------------------------------------------------------------------
def test_gate5_split_view_and_screenshots(
    browser: Browser, http_base_url: str, synthetic_fixtures: dict[str, Path]
) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page, c_errs, p_errs, ext_reqs = _open_app(
        browser, _origin_url("http", http_base_url), viewport={"width": 1280, "height": 820}
    )
    try:
        _load_template1_via_ui(page, synthetic_fixtures["insight_raw"])
        base_id = page.evaluate("() => window.Aco.state.activeTableId")

        # 01: Launcher Light EN
        page.screenshot(path=str(SCREENSHOT_DIR / "01_launcher_light_en.png"))

        # 02: Launcher Dark VI
        page.locator("#lang-select").select_option("vi")
        page.locator("#btn-theme").click()
        page.wait_for_timeout(120)
        page.screenshot(path=str(SCREENSHOT_DIR / "02_launcher_dark_vi.png"))

        # Switch back to Light EN
        page.locator("#btn-theme").click()
        page.locator("#lang-select").select_option("en")
        page.wait_for_timeout(120)

        # 03: Data Table Light
        page.locator('.navtab[data-tab="data"]').click()
        page.wait_for_selector(".vtable-grid-row", timeout=10000)
        page.wait_for_timeout(150)
        page.screenshot(path=str(SCREENSHOT_DIR / "03_datatable_light.png"))

        # Run Stack #1 silently to open Stack #2 modal for screenshot 04
        page.locator("#btn-stack").click()
        page.wait_for_selector('#stk-source-list .stack-list-item[data-col="Dim_A"]', timeout=5000)
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_A"]').dblclick()
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_B"]').dblclick()
        page.locator("#stk-btn-ok").click()
        page.wait_for_function("() => window.Aco.state.schema.stack_depth === 1", timeout=10000)

        # 04: Multi-Stack #2 Modal (Keep All checked, Label 2 / Data 2)
        page.locator("#btn-stack").click()
        page.wait_for_selector('#stk-source-list .stack-list-item[data-col="Dim_C"]', timeout=5000)
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_C"]').dblclick()
        page.locator('#stk-source-list .stack-list-item[data-col="Dim_D"]').dblclick()
        page.wait_for_timeout(120)
        page.screenshot(path=str(SCREENSHOT_DIR / "04_multistack_modal.png"))
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # Switch back to base table for Spec Limits screenshot
        page.locator("#table-select").select_option(str(base_id))
        page.wait_for_function("(id) => window.Aco.state.activeTableId === id", arg=base_id, timeout=10000)

        # 05: Spec Limits Modal with COS # preview expanded
        page.locator("#btn-specs").click()
        page.wait_for_selector("#spec-ocr-panel .jmp-disc-header", timeout=5000)
        page.locator("#spec-ocr-panel .jmp-disc-header").click()
        page.locator("#spec-ocr-text").fill("|1BU | -ICG  1.00  0.15  0.15")
        page.locator("#btn-spec-parse-text").click()
        page.wait_for_selector("#spec-ocr-preview table tbody tr", timeout=5000)
        preview5 = page.locator("#spec-ocr-preview").text_content() or ""
        assert "11BU" in preview5 and "11CG" in preview5, preview5
        page.wait_for_timeout(120)
        page.screenshot(path=str(SCREENSHOT_DIR / "05_speclimits_modal.png"))
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # 06: Split View Light with 2-way selection sync
        page.locator("#btn-split-view").click()
        page.wait_for_selector("#workspace-main.split-active", timeout=10000)
        page.wait_for_selector("#vtable-rows .vtable-grid-row", timeout=10000)
        page.locator("#vtable-rows .vtable-grid-row").nth(0).click()
        page.wait_for_function("() => document.querySelector('#rc-sel').textContent.trim() === '1'", timeout=5000)
        page.locator("#vtable-rows .vtable-grid-row").nth(2).click(modifiers=["Shift"])
        page.wait_for_function("() => document.querySelector('#rc-sel').textContent.trim() === '2'", timeout=5000)
        page.wait_for_function(
            "() => (document.querySelector('#gb-sel-badge').textContent || '').includes('2')",
            timeout=5000,
        )
        page.wait_for_timeout(200)
        page.screenshot(path=str(SCREENSHOT_DIR / "06_splitview_light.png"))

        expected_shots = [
            "01_launcher_light_en.png",
            "02_launcher_dark_vi.png",
            "03_datatable_light.png",
            "04_multistack_modal.png",
            "05_speclimits_modal.png",
            "06_splitview_light.png",
        ]
        for fname in expected_shots:
            p = SCREENSHOT_DIR / fname
            assert p.exists() and p.stat().st_size > 10000, f"Screenshot missing or tiny: {p}"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()

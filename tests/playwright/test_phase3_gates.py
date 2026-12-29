"""Phase 3 Playwright E2E Quality Gates: Quick Summary Report Studio (editable OOXML PPTX),
Quick Graph / Classic Mode, semantic Pass/Fail colors, centered top toast, and <=960px navtabs.
"""
from __future__ import annotations

import io
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page

SCREENSHOT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "2945d51c-6805-4f13-9b17-e5ae53678590/phase3_screenshots"
)

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures_gen  # noqa: E402


@pytest.fixture(scope="session")
def phase3_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out_dir = tmp_path_factory.mktemp("aco_phase3_fixtures")
    return fixtures_gen.create_phase3_fixtures(out_dir)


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
    ctx = browser.new_context(
        viewport=viewport or {"width": 1280, "height": 820},
        accept_downloads=True,
    )
    page = ctx.new_page()
    c_errs: list[str] = []
    p_errs: list[str] = []
    ext_reqs: list[str] = []
    page.on("console", lambda m: c_errs.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: p_errs.append(str(e)))
    page.on("request", lambda r: ext_reqs.append(r.url) if not _is_allowed_url(r.url) else None)
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_selector("#engine-badge.ok", state="attached", timeout=20000)
    return page, c_errs, p_errs, ext_reqs


def _assert_clean(c_errs: list[str], p_errs: list[str], ext_reqs: list[str]) -> None:
    assert not ext_reqs, f"Forbidden external requests: {ext_reqs}"
    assert not p_errs, f"Uncaught page errors: {p_errs}"
    assert not c_errs, f"Console errors: {c_errs}"


def _load_fleet_xlsx(page: Page, path: Path) -> int:
    page.locator("#file-input").set_input_files(str(path))
    page.wait_for_selector("#modal-backdrop.open #preview-header-row", timeout=15000)
    page.wait_for_selector("#preview-grid-wrap tbody tr", timeout=15000)
    assert page.locator("#preview-header-row").input_value() == "1"
    page.locator("#preview-btn-load").click()
    page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
    page.wait_for_function(
        "() => window.Aco && window.Aco.state && window.Aco.state.schema && window.Aco.state.schema.row_count === 40",
        timeout=15000,
    )
    return page.evaluate("() => window.Aco.state.activeTableId")


def _assert_cancel_left_of_primary(page: Page, modal_label: str) -> None:
    page.wait_for_selector("#modal-backdrop.open #modal-footer button", timeout=10000)
    boxes = page.evaluate(
        """() => Array.from(document.querySelectorAll('#modal-footer button'))
            .filter(b => b.offsetParent !== null)
            .map(b => ({ text: b.textContent.trim(), role: b.dataset.role || '', cls: b.className, x: b.getBoundingClientRect().x }))"""
    )
    cancels = [b for b in boxes if b["role"] == "cancel" or b["text"].lower() in ("cancel", "close")]
    primaries = [b for b in boxes if b["role"] == "primary" or "btn-primary" in b["cls"]]
    assert cancels and primaries, f"{modal_label}: missing cancel/primary buttons in {boxes}"
    assert cancels[0]["x"] < primaries[-1]["x"], f"{modal_label}: Cancel must be strictly LEFT of primary: {boxes}"


# ---------------------------------------------------------------------------
# Gate 1: 11 Fleet Templates + Generic 2-Vendor Fallback + 4x4 Pagination
# ---------------------------------------------------------------------------
def test_phase3_gate1_11_templates_generic_pagination_and_custom_json(
    browser: Browser, http_base_url: str, phase3_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        tid = _load_fleet_xlsx(page, phase3_fixtures["fleet_xlsx"])
        page.locator('.navtab[data-tab="report"]').click()
        page.wait_for_selector("#rpt-btn-detect", timeout=10000)

        # Direct Rust detect_report_metrics verification
        det = page.evaluate(
            """async (table_id) => {
                const res = await window.AcoEngine.exec({ op: "detect_report_metrics", table_id });
                return res.meta;
            }""",
            tid,
        )
        by_key = {m["key"]: m for m in det["metrics"]}
        expected_11 = [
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
        ]
        for k in expected_11:
            assert k in by_key, f"Missing Fleet template {k!r}; got {list(by_key.keys())}"

        # Generic fallback 12(VW2TC GAP) inherits BOTH Group X and Group Y!
        gen_hits = [m for m in det["metrics"] if "12" in m["key"] or "VW2TC" in m["key"]]
        assert gen_hits, f"Missing generic fallback 12(VW2TC GAP) in {list(by_key.keys())}"
        g12 = gen_hits[0]
        assert set(["12AA", "12AB"]).issubset(set(g12["columns"])), g12
        assert g12["default_group_x"] and g12["default_group_y"], (
            f"Generic fallback must inherit 2 vendors: {g12}"
        )

        # 20(BC2TC GAP): 6 TC levels incl. "(Missing)" LAST, 5 BC levels -> 4x4 pagination = 4 pages
        m20 = by_key["20(BC2TC GAP)"]
        assert m20["gx_levels"][-1] == "(Missing)", m20["gx_levels"]
        assert len(m20["gx_levels"]) == 6 and len(m20["gy_levels"]) == 5, m20
        assert m20["page_count"] == 4, f"Expected ceil(6/4)*ceil(5/4)=4 pages, got {m20['page_count']}"
        assert m20["total_units"] == 40 and m20["fail_units"] == 4, m20
        assert m20["fail_rate_pct"] == pytest.approx(10.0, abs=0.05), m20

        # UI detect + Custom Templates JSON modal Cancel left of Apply + round-trip
        page.locator("#rpt-btn-detect").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#rpt-metric-list input[type=\"checkbox\"]').length >= 12",
            timeout=10000,
        )
        page.locator("#rpt-btn-tpl").click()
        _assert_cancel_left_of_primary(page, "Custom Templates JSON Modal")
        # Round-trip valid JSON preset edit
        ta = page.locator("#modal-body textarea")
        assert ta.count() == 1
        raw_json = ta.input_value()
        assert "20(BC2TC GAP)" in raw_json
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 2: 1920x1080 Editable OOXML PPTX Validation
# ---------------------------------------------------------------------------
def test_phase3_gate2_editable_ooxml_pptx_validation(
    browser: Browser, http_base_url: str, phase3_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        _load_fleet_xlsx(page, phase3_fixtures["fleet_xlsx"])
        page.locator('.navtab[data-tab="report"]').click()
        page.wait_for_selector("#rpt-btn-detect", timeout=10000)
        page.locator("#rpt-btn-detect").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#rpt-metric-list input[type=\"checkbox\"]').length >= 12",
            timeout=10000,
        )

        # Select ONLY 20(BC2TC GAP) for fast focused PPTX export (4 paginated slides)
        page.locator("#rpt-sel-none").click()
        page.locator('#rpt-metric-list label', has_text="20(BC2TC GAP)").locator('input[type="checkbox"]').check()
        page.locator("#rpt-project").fill("SynthBuild_P3")
        page.locator("#rpt-by").fill("QA Bot")
        page.locator("#rpt-findings").fill("• Synthetic finding line A")
        page.locator("#rpt-findings").dispatch_event("input")
        page.locator("#rpt-btn-preview").click()
        page.wait_for_selector("#rpt-sl-table-wrap table tbody tr", timeout=15000)

        with page.expect_download(timeout=30000) as dl_info:
            page.locator("#rpt-btn-export").click()
        dl = dl_info.value
        assert dl.suggested_filename.endswith(".pptx"), dl.suggested_filename
        pptx_bytes = Path(dl.path()).read_bytes()
        assert len(pptx_bytes) > 15000

        with zipfile.ZipFile(io.BytesIO(pptx_bytes)) as zf:
            names = zf.namelist()
            pres_xml = zf.read("ppt/presentation.xml").decode("utf-8")
            assert 'cx="12192000"' in pres_xml and 'cy="6858000"' in pres_xml, pres_xml

            slide1_xml = zf.read("ppt/slides/slide1.xml").decode("utf-8")
            # Confirm valid XML parse
            ET.fromstring(slide1_xml)
            for token in ("<a:tbl", "<a:gridCol", "<a:tr", "4294F7", "DEEBFC", "B0B0B0", "Synthetic finding line A"):
                assert token in slide1_xml, f"Missing {token!r} in slide1.xml"
            # Page 1 is the 4x4 slice (TC_A..TC_D x BC_1..BC_4): 31 units, 3 fail = 9.7%
            assert "9.7%" in slide1_xml and "3 / 31" in slide1_xml, "Page 1 failure rate (3 / 31, 9.7%) missing in slide1.xml"

            media_pngs = [n for n in names if n.startswith("ppt/media/") and n.endswith(".png")]
            assert len(media_pngs) >= 2, f"Expected >=2 embedded PNGs in ppt/media/, got {media_pngs}"
            for mp in media_pngs[:2]:
                data = zf.read(mp)
                assert data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) > 2000, mp

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 3: Quick Graph / Classic Mode
# ---------------------------------------------------------------------------
def test_phase3_gate3_quick_graph_classic_mode(
    browser: Browser, http_base_url: str, phase3_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        _load_fleet_xlsx(page, phase3_fixtures["fleet_xlsx"])
        page.locator('.navtab[data-tab="quickgraph"]').click()
        page.wait_for_selector("#qg-col-list", timeout=10000)

        # Select strictly 20AA, 20AB, 20AC (leave 10AA unselected!)
        page.evaluate(
            """() => {
                document.querySelectorAll('#qg-col-list input[type="checkbox"]').forEach(chk => {
                    const should = ['20AA', '20AB', '20AC'].includes(chk.value);
                    if (chk.checked !== should) chk.click();
                });
            }"""
        )
        page.wait_for_function(
            "() => document.querySelector('#qg-spec-usl').value !== ''",
            timeout=10000,
        )
        # Strict Single-Spec Auto-Fill: must match 20AA (0 / 0.25 / 0.5), NOT 10AA (1 / 1.5 / 2)!
        assert float(page.locator("#qg-spec-lsl").input_value()) == pytest.approx(0.0)
        assert float(page.locator("#qg-spec-nom").input_value()) == pytest.approx(0.25)
        assert float(page.locator("#qg-spec-usl").input_value()) == pytest.approx(0.5)

        # JMPChartControlsBar Y Min / Y Max / colors / Reset
        page.locator("#qg-ymin").fill("-0.2")
        page.locator("#qg-ymax").fill("0.8")
        page.locator("#qg-ymax").dispatch_event("change")
        page.locator("#qg-col-pass").fill("#155e75")
        page.locator("#qg-col-fail").fill("#be123c")
        page.locator("#qg-col-hi").fill("#f59e0b")
        page.locator("#qg-reset-view").click()

        # Multi-SN Highlight comma search
        page.locator("#qg-sn-search").fill("FLT0005, FLT0019")
        page.locator("#qg-hi-match").click()
        hi_checked = page.evaluate(
            "() => Array.from(document.querySelectorAll('#qg-sn-list input[type=\"checkbox\"]:checked')).map(i => i.value)"
        )
        assert "FLT0005" in hi_checked and "FLT0019" in hi_checked, hi_checked
        page.locator("#qg-hi-clear").click()

        # Fail SN Table: Summary (4 failing SNs) -> Detailed (5 OOS points) + zero zebra striping
        page.wait_for_selector("#qg-diag-wrap table tbody tr", timeout=10000)
        assert page.locator("#qg-diag-wrap table tbody tr").count() == 4
        fail_bgs = page.evaluate(
            "() => Array.from(document.querySelectorAll('#qg-diag-wrap table tbody tr')).map(r => getComputedStyle(r).backgroundColor)"
        )
        assert len(set(fail_bgs)) == 1, f"Zebra striping in Fail SN table: {fail_bgs}"

        page.locator("#qg-fail-mode").select_option("detailed")
        page.wait_for_function("() => document.querySelectorAll('#qg-diag-wrap table tbody tr').length === 5", timeout=5000)
        page.locator("#qg-fail-none").click()
        page.wait_for_timeout(80)
        page.locator("#qg-fail-all").click()
        page.wait_for_timeout(80)

        # Vendor Commonality tab + exact Fail Rate % math + zero zebra striping
        page.locator("#qg-tab-vendor").click()
        page.wait_for_function(
            "() => (document.querySelector('#qg-diag-wrap').textContent || '').includes('TC_A')",
            timeout=5000,
        )
        vc_bgs = page.evaluate(
            "() => Array.from(document.querySelectorAll('#qg-diag-wrap table tbody tr')).map(r => getComputedStyle(r).backgroundColor)"
        )
        assert len(set(vc_bgs)) == 1, f"Zebra striping in Vendor Commonality: {vc_bgs}"
        summary_data = page.evaluate("() => window.Aco.quickGraphApi.getSummary()")
        tc_a_rows = [r for r in summary_data["vendor_commonality"] if r["vendor"] == "TC_A"]
        assert tc_a_rows, summary_data["vendor_commonality"]
        tc_a_total = sum(r["total_units"] for r in tc_a_rows)
        tc_a_fail = sum(r["fail_units"] for r in tc_a_rows)
        tc_a_oos = sum(r["oos_points"] for r in tc_a_rows)
        assert tc_a_total == 9 or tc_a_total == 10, tc_a_rows
        assert tc_a_fail == 2 and tc_a_oos == 3, tc_a_rows
        assert (100.0 * tc_a_fail / tc_a_total) == pytest.approx(20.0 if tc_a_total == 10 else 22.22, abs=0.2), tc_a_rows

        # Editable PPTX download from Quick Graph has native editable <a:tbl>
        with page.expect_download(timeout=30000) as dl_info:
            page.locator("#qg-exp-pptx").click()
        qg_pptx = Path(dl_info.value.path()).read_bytes()
        with zipfile.ZipFile(io.BytesIO(qg_pptx)) as zf:
            slide_xmls = [zf.read(n).decode("utf-8") for n in zf.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
            assert len(slide_xmls) >= 2, zf.namelist()
            assert any("<a:tbl" in sx for sx in slide_xmls), "Quick Graph PPTX missing editable <a:tbl> slide"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 4: Semantic Pass/Fail Colors, Centered Top Toast, Header/Navtabs <=960
# ---------------------------------------------------------------------------
def test_phase3_gate4_passfail_semantics_toast_and_header_960(
    browser: Browser, http_base_url: str, phase3_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        # 1. Semantic Pass/Fail colors mapped cleanly
        colors = page.evaluate(
            """() => {
                const pal = { pass: '#1F5AA6', fail: '#9E0B22' };
                const f = window.Aco.resolveOverlayColor;
                return {
                    pass: f('PASS', 0, pal).toUpperCase(),
                    ok: f('OK', 1, pal).toUpperCase(),
                    fail: f('FAIL', 0, pal).toUpperCase(),
                    ng: f('NG', 1, pal).toUpperCase(),
                    vA: f('VendorA', 0, pal).toUpperCase(),
                    vB: f('VendorB', 1, pal).toUpperCase(),
                };
            }"""
        )
        assert colors["pass"] == "#1F5AA6" and colors["ok"] == "#1F5AA6", colors
        assert colors["fail"] == "#9E0B22" and colors["ng"] == "#9E0B22", colors
        assert colors["vA"] != colors["vB"], colors

        # 2. Toast centered at top without overlapping Split / Theme / chart-hint / status-msg
        _load_fleet_xlsx(page, phase3_fixtures["fleet_xlsx"])
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-canvas-static", timeout=10000)
        tchk = page.evaluate(
            """() => {
                window.Aco.toast("Centered toast polish verification");
                const hit = (a, b) => Math.min(a.right, b.right) > Math.max(a.left, b.left) && Math.min(a.bottom, b.bottom) > Math.max(a.top, b.top);
                const t = document.querySelector('#toast').getBoundingClientRect();
                const cx = (t.left + t.right) / 2;
                return {
                    top: t.top,
                    centerDelta: Math.abs(cx - window.innerWidth / 2),
                    hitSplit: hit(t, document.querySelector('#btn-split-view').getBoundingClientRect()),
                    hitTheme: hit(t, document.querySelector('#btn-theme').getBoundingClientRect()),
                    hitHint: hit(t, document.querySelector('.chart-hint').getBoundingClientRect()),
                    hitStatus: hit(t, document.querySelector('#status-msg').getBoundingClientRect()),
                };
            }"""
        )
        assert tchk["top"] <= 20, f"Toast not anchored near top: {tchk}"
        assert tchk["centerDelta"] <= 16, f"Toast not horizontally centered: {tchk}"
        assert not any([tchk["hitSplit"], tchk["hitTheme"], tchk["hitHint"], tchk["hitStatus"]]), tchk

        # 3. Header & navtab bar scrollWidth <= 960 across EN / VI / ZH
        page.set_viewport_size({"width": 960, "height": 620})
        for lang in ("en", "vi", "zh"):
            page.locator("#lang-select").select_option(lang)
            page.wait_for_timeout(60)
            w = page.evaluate(
                """() => ({
                    hdr: document.querySelector('#top-header').scrollWidth,
                    nav: document.querySelector('#navtabs').scrollWidth,
                })"""
            )
            assert w["hdr"] <= 960, f"lang={lang} header overflow: {w}"
            assert w["nav"] <= 960, f"lang={lang} navtabs overflow: {w}"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 5: 6 Crisp 1280x820 Phase 3 Screenshots
# ---------------------------------------------------------------------------
def test_phase3_gate5_screenshots(
    browser: Browser, http_base_url: str, phase3_fixtures: dict[str, Path]
) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page, c_errs, p_errs, ext_reqs = _open_app(
        browser, f"{http_base_url}/index.html", viewport={"width": 1280, "height": 820}
    )
    try:
        _load_fleet_xlsx(page, phase3_fixtures["fleet_xlsx"])

        # 06: Home Launcher showing live Quick Graph & Summary Report tabs + launch bar buttons
        page.wait_for_timeout(120)
        page.screenshot(path=str(SCREENSHOT_DIR / "06_launcher_updated_tabs.png"))

        # 01: Report Studio Light EN
        page.locator('.navtab[data-tab="report"]').click()
        page.wait_for_selector("#rpt-btn-detect", timeout=10000)
        page.locator("#rpt-btn-detect").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#rpt-metric-list input[type=\"checkbox\"]').length >= 12",
            timeout=10000,
        )
        page.locator("#rpt-project").fill("Build_Review_P3")
        page.locator("#rpt-findings").fill("• TC_A drives 2/4 fails on 20(BC2TC GAP)\n• Verify fixture flatness on Page 1")
        page.locator("#rpt-findings").dispatch_event("input")
        page.locator("#rpt-btn-preview").click()
        page.wait_for_selector("#rpt-sl-table-wrap table tbody tr", timeout=15000)
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "01_report_studio_light_en.png"))

        # 02: Report Studio Dark VI
        page.locator("#lang-select").select_option("vi")
        page.locator("#btn-theme").click()
        page.wait_for_timeout(200)
        page.screenshot(path=str(SCREENSHOT_DIR / "02_report_studio_dark_vi.png"))

        # 03: Quick Graph Multi-Line Light
        page.locator("#btn-theme").click()
        page.locator("#lang-select").select_option("en")
        page.locator('.navtab[data-tab="quickgraph"]').click()
        page.wait_for_selector("#qg-col-list", timeout=10000)
        page.evaluate(
            """() => {
                document.querySelectorAll('#qg-col-list input[type="checkbox"]').forEach(chk => {
                    const should = ['20AA', '20AB', '20AC'].includes(chk.value);
                    if (chk.checked !== should) chk.click();
                });
            }"""
        )
        page.wait_for_selector("#qg-diag-wrap table tbody tr", timeout=10000)
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "03_quick_graph_multiline_light.png"))

        # 04: Quick Graph Vendor Commonality Dark
        page.locator("#btn-theme").click()
        page.locator("#qg-tab-vendor").click()
        page.wait_for_timeout(200)
        page.screenshot(path=str(SCREENSHOT_DIR / "04_quick_graph_commonality_dark.png"))

        # 05: Graph Builder Pass/Fail Semantic Polish (Light)
        page.locator("#btn-theme").click()
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-canvas-static", timeout=10000)
        page.evaluate(
            """async () => {
                const st = window.Aco.state;
                for (const k of Object.keys(st.zones)) st.zones[k] = null;
                st.zones.x = 'Top Case VEndor';
                st.zones.y = '12AA';
                st.zones.overlay = '12(VW2TC GAP)';
                st.elements = new Set(['Points', 'Box Plot']);
                window.Aco.syncGraphControls();
                await window.Aco.refreshChart();
            }"""
        )
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "05_gb_passfail_semantic_polish.png"))

        expected = [
            "01_report_studio_light_en.png",
            "02_report_studio_dark_vi.png",
            "03_quick_graph_multiline_light.png",
            "04_quick_graph_commonality_dark.png",
            "05_gb_passfail_semantic_polish.png",
            "06_launcher_updated_tabs.png",
        ]
        for fname in expected:
            p = SCREENSHOT_DIR / fname
            assert p.exists() and p.stat().st_size > 10000, f"Screenshot missing/tiny: {p}"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()

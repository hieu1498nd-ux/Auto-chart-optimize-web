"""Phase 4 (FINAL) Playwright E2E Quality Gates: Multi-Vendor CPK (Rev 7-22),
Batch FA / Swap Test, Flatness 2D/3D, TopSub vs FATP Bridge, 50k Benchmark,
Final Bundle Size/Hygiene Audit, and 6 crisp 1280x820 screenshots.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_HTML = REPO_ROOT / "docs" / "index.html"
README_MD = REPO_ROOT / "README.md"
MAX_HTML_BYTES = 3_145_728  # 3.00 MiB
SCREENSHOT_DIR = Path(
    "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/"
    "2945d51c-6805-4f13-9b17-e5ae53678590/phase4_screenshots"
)

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures_gen  # noqa: E402


@pytest.fixture(scope="session")
def phase4_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    p4 = fixtures_gen.create_phase4_fixtures(tmp_path_factory.mktemp("aco_phase4_fixtures"))
    p3 = fixtures_gen.create_phase3_fixtures(tmp_path_factory.mktemp("aco_phase4_p3_polish"))
    p4.update(p3)
    return p4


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
    assert cancels[0]["x"] < primaries[-1]["x"], f"{modal_label}: Cancel/Close must be strictly LEFT of primary: {boxes}"


# ---------------------------------------------------------------------------
# Gate 1: Multi-Vendor CPK Rev 7-22
# ---------------------------------------------------------------------------
def test_phase4_gate1_cpk_rev722_multivendor(
    browser: Browser, http_base_url: str, phase4_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        page.locator('.navtab[data-tab="cpk"]').click()
        page.wait_for_selector("#cpk-file-inp", state="attached", timeout=10000)
        page.locator("#cpk-file-inp").set_input_files(
            [str(phase4_fixtures["cpk_vendor_a"]), str(phase4_fixtures["cpk_vendor_b"])]
        )
        page.wait_for_function(
            "() => window.Aco.cpkApi.getData() && window.Aco.cpkApi.getData().vendors && window.Aco.cpkApi.getData().vendors.length === 2",
            timeout=15000,
        )
        data = page.evaluate("() => window.Aco.cpkApi.getData()")
        assert set(data["sheets"]) >= {"FAI_Gap", "FAI_Profile"}, data["sheets"]
        assert len(data["health_issues"]) >= 2, f"Expected #VALUE! + 99999 health issues: {data['health_issues']}"

        # Select SingleSide-USL group (DIM02) -> verify cpk == cpku and cp is None
        dim02 = next(g for g in data["groups"] if "DIM02" in (g.get("dim_no") or g.get("display_name") or ""))
        page.locator(f'#cpk-group-list .col-sidebar-item[data-gid="{dim02["group_id"]}"]').click()
        page.wait_for_function(
            "(gid) => window.Aco.cpkApi.getData().active_group && window.Aco.cpkApi.getData().active_group.group_id === gid",
            arg=dim02["group_id"],
            timeout=10000,
        )
        pt0 = page.evaluate("() => window.Aco.cpkApi.getData().active_group.points[0].vendors[0]")
        assert pt0["cp"] is None and pt0["cpk"] == pytest.approx(pt0["cpku"], abs=1e-6), pt0

        # Toggle Match Excel MIN
        page.locator("#cpk-match-min").check()
        page.wait_for_timeout(150)

        # Health Log modal: Close strictly LEFT of primary Export
        page.locator("#cpk-health-btn").click()
        _assert_cancel_left_of_primary(page, "CPK Data Health Log Modal")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # Canvas rendered
        box = page.locator("#cpk-canvas").bounding_box()
        assert box is not None and box["width"] > 200 and box["height"] > 150

        # Exports (.xlsx, .csv, .png)
        for btn_id, ext, magic in (
            ("#cpk-exp-xlsx", ".xlsx", b"PK"),
            ("#cpk-exp-csv", ".csv", b""),
            ("#cpk-exp-png", ".png", b"\x89PNG"),
        ):
            with page.expect_download(timeout=20000) as dl_info:
                page.locator(btn_id).click()
            dl = dl_info.value
            assert dl.suggested_filename.endswith(ext), dl.suggested_filename
            raw = Path(dl.path()).read_bytes()
            assert len(raw) > 100 and raw.startswith(magic), (btn_id, len(raw))

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 2: Standalone Batch FA Units / Swap Test
# ---------------------------------------------------------------------------
def test_phase4_gate2_batch_fa_swap_test(
    browser: Browser, http_base_url: str, phase4_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        page.locator('.navtab[data-tab="fa"]').click()
        page.wait_for_selector("#fa-file-inp", state="attached", timeout=10000)
        page.locator("#fa-file-inp").set_input_files(
            [str(phase4_fixtures["fa_t0"]), str(phase4_fixtures["fa_t1"])]
        )
        page.wait_for_function(
            "() => window.Aco.faApi.getState() && window.Aco.faApi.getState().file_names && window.Aco.faApi.getState().file_names.length === 2",
            timeout=15000,
        )
        fa_st = page.evaluate("() => window.Aco.faApi.getState()")
        # Decoy "Snapshot" column must NEVER be picked as SN
        assert "FA_SYN_01" in fa_st["sn_order"] and "FA_SYN_02" in fa_st["sn_order"], fa_st["sn_order"]
        assert all(not sn.startswith("Snap") for sn in fa_st["sn_order"]), fa_st["sn_order"]
        # Duplicate (FA_SYN_01, 2026-12-01 08:00:00) inside fa_t0.csv must be deduped -> exactly 2 runs (T0, T1)
        r_list = fa_st["runs_by_sn"]["FA_SYN_01"]
        assert len(r_list) == 2, f"Expected 2 deduped chronological runs for FA_SYN_01, got {r_list}"

        # Live edit T1 run label for FA_SYN_01
        t1_rid = r_list[1]["run_id"]
        inp = page.locator(f'.fa-run-inp[data-sn="FA_SYN_01"][data-rid="{t1_rid}"]')
        inp.fill("T1 - re-assy Top sub")
        inp.dispatch_event("change")
        page.wait_for_function(
            "() => window.Aco.faApi.getState().runs_by_sn['FA_SYN_01'][1].custom_label === 'T1 - re-assy Top sub'",
            timeout=8000,
        )

        # Select 2 overlapping SNs -> 2 synchronized panes
        page.evaluate(
            """() => {
                document.querySelectorAll('#fa-sn-list input[type="checkbox"]').forEach(chk => {
                    const want = ['FA_SYN_01', 'FA_SYN_02'].includes(chk.value);
                    if (chk.checked !== want) chk.click();
                });
            }"""
        )
        page.wait_for_function("() => document.querySelectorAll('#fa-panes-wrap canvas').length === 2", timeout=10000)

        # Export CSV contains edited custom run label
        with page.expect_download(timeout=15000) as dl_info:
            page.locator("#fa-exp-csv").click()
        csv_txt = Path(dl_info.value.path()).read_text(encoding="utf-8")
        assert "T1 - re-assy Top sub" in csv_txt, csv_txt[:300]

        # Start Over clears state cleanly
        page.locator("#fa-clear-btn").click()
        page.wait_for_function("() => (document.querySelector('#fa-files-badge').textContent || '').startsWith('0 ')", timeout=5000)

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 3: Flatness Heatmap 2D & 3D
# ---------------------------------------------------------------------------
def test_phase4_gate3_flatness_2d_and_3d(
    browser: Browser, http_base_url: str, phase4_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        page.locator('.navtab[data-tab="flatness"]').click()
        page.wait_for_selector("#flt-file-inp", state="attached", timeout=10000)

        # 1. UTF-16LE CMM Top Case (:END\t:BEGIN concatenated)
        page.locator("#flt-file-inp").set_input_files(str(phase4_fixtures["flat_top_cmm"]))
        page.wait_for_function(
            "() => document.querySelectorAll('#flt-unit option').length >= 3",
            timeout=15000,
        )
        assert page.locator("#flt-case").input_value() == "Top Case"
        assert page.locator("#flt-nx").input_value() == "6"
        assert page.locator("#flt-ny").input_value() == "8"
        units = page.evaluate("() => Array.from(document.querySelectorAll('#flt-unit option')).map(o => o.value)")
        assert "UNIT_TC_1" in units and "UNIT_TC_2" in units, units

        # Toggle Contours & Cell Values, then switch to 3D 14-Band Rainbow & drag-rotate
        page.locator("#flt-cnt").uncheck()
        page.locator("#flt-cnt").check()
        page.locator("#flt-vals").uncheck()
        page.locator("#flt-vals").check()

        # Verify 3D mesh_3d has finite values & contours via WASM directly
        q3d = page.evaluate(
            """async () => {
                const res = await window.AcoEngine.exec({
                    op: "flatness_query", unit: "UNIT_TC_1", case_type: "Top Case",
                    nx: 6, ny: 8, include_3d: true, contour_levels: 6
                });
                return res.meta;
            }"""
        )
        assert q3d["mesh_3d"]["has_finite"] is True
        assert q3d["valid_count"] > 10 and len(q3d["contours"]) > 0

        page.locator("#flt-mode-3d").click()
        page.wait_for_timeout(150)
        box = page.locator("#flt-canvas").bounding_box()
        assert box is not None and box["width"] > 200
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] / 2 + 80, box["y"] + box["height"] / 2 - 40, steps=6)
        page.mouse.up()
        page.wait_for_timeout(120)

        # PNG & PDF downloads
        for btn_id, ext, magic in (("#flt-exp-png", ".png", b"\x89PNG"), ("#flt-exp-pdf", ".pdf", b"%PDF-1.")):
            with page.expect_download(timeout=20000) as dl_info:
                page.locator(btn_id).click()
            dl = dl_info.value
            assert dl.suggested_filename.endswith(ext), dl.suggested_filename
            raw = Path(dl.path()).read_bytes()
            assert len(raw) > 5000 and raw.startswith(magic), (btn_id, len(raw))

        # 2. JMP .jrp Bottom Case auto-detection (12x8)
        page.locator("#flt-file-inp").set_input_files(str(phase4_fixtures["flat_bot_jrp"]))
        page.wait_for_function(
            "() => document.querySelector('#flt-case').value === 'Bottom Case'",
            timeout=15000,
        )
        assert page.locator("#flt-nx").input_value() == "12"
        assert page.locator("#flt-ny").input_value() == "8"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 4: TopSub vs FATP Bridge
# ---------------------------------------------------------------------------
def test_phase4_gate4_topsub_vs_fatp(
    browser: Browser, http_base_url: str, phase4_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        page.locator('.navtab[data-tab="topsub"]').click()
        page.wait_for_selector("#ts-inp-ts", state="attached", timeout=10000)

        page.locator("#ts-inp-ts").set_input_files(str(phase4_fixtures["topsub_xlsx"]))
        page.wait_for_function("() => !(document.querySelector('#ts-badge-ts').textContent || '').includes('not loaded')", timeout=15000)
        page.locator("#ts-inp-fatp").set_input_files(str(phase4_fixtures["fatp_xlsx"]))
        page.wait_for_function("() => !(document.querySelector('#ts-badge-fatp').textContent || '').includes('not loaded')", timeout=15000)
        page.locator("#ts-inp-map").set_input_files(str(phase4_fixtures["topsub_map_xlsx"]))
        page.wait_for_function("() => !(document.querySelector('#ts-badge-map').textContent || '').includes('not loaded')", timeout=15000)

        assert page.locator("#ts-fuzzy").is_checked()
        page.locator("#ts-btn-bridge").click()
        page.wait_for_function("() => window.Aco.topSubApi.getBridged() !== null", timeout=15000)

        br = page.evaluate("() => window.Aco.topSubApi.getBridged()")
        assert br["matched_units"] == 10, br
        assert br["fuzzy_matches"] >= 1, f"Expected fuzzy match for TC_SYN_0007 <-> TC_SYN_00X7: {br}"
        fail_fatp = {f["fatp_sn"] for f in br["fail_sns"]}
        assert {"FT_SYN_0004", "FT_SYN_0008"}.issubset(fail_fatp), br["fail_sns"]
        assert "FT_SYN_0004" in br["sn_aliases"], br["sn_aliases"]

        # Open in JMP Data Table with propagated specs
        page.locator("#ts-open-dt").click()
        page.wait_for_selector("#view-data.active", timeout=10000)
        schema = page.evaluate("() => window.Aco.state.schema")
        spec_cols = [c["name"] for c in schema["columns"] if c.get("spec")]
        assert spec_cols, f"Expected propagated specs in bridged Data Table, got {schema['columns']}"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 5: Final Audit — 50k Bench, Bundle Size, 0 CDN, <=960 EN/VI/ZH, README, P3 Polish
# ---------------------------------------------------------------------------
def test_phase4_gate5_final_audit_bench_hygiene_and_p3_polish(
    browser: Browser, http_base_url: str, phase4_fixtures: dict[str, Path]
) -> None:
    # 1. Bundle size <= 3.00 MiB & 0 external CDN refs
    assert DOCS_HTML.exists()
    html_bytes = DOCS_HTML.stat().st_size
    assert html_bytes <= MAX_HTML_BYTES, f"docs/index.html size {html_bytes} > {MAX_HTML_BYTES}"
    html_txt = DOCS_HTML.read_text(encoding="utf-8")
    ext_tags = re.findall(r'<(?:script|link)[^>]+(?:src|href)\s*=\s*["\']https?://', html_txt, flags=re.I)
    assert not ext_tags, f"External CDN references found: {ext_tags}"

    # 2. README.md hygiene (AGENTS.md Rule #4)
    readme = README_MD.read_text(encoding="utf-8")
    for bad in ("/Users/", "Hiro", ".key"):
        assert bad not in readme, f"Forbidden token {bad!r} found in README.md"

    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        # 3. Phase 3 polish: "1 col" singular & live "Detected Metric Groups (12)"
        page.locator("#file-input").set_input_files(str(phase4_fixtures["fleet_xlsx"]))
        page.wait_for_selector("#modal-backdrop.open #preview-btn-load", timeout=15000)
        page.locator("#preview-btn-load").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=15000)
        page.locator('.navtab[data-tab="report"]').click()
        page.locator("#rpt-btn-detect").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#rpt-metric-list input[type=\"checkbox\"]').length >= 12",
            timeout=10000,
        )
        rpt_txt = page.locator("#view-report").text_content() or ""
        assert "1 cols" not in rpt_txt, "Singular '1 col' polish regression!"
        assert "1 col" in rpt_txt, "Expected singular '1 col' badge in Report Studio"
        assert "Detected Metric Groups (12)" in rpt_txt, "Expected live count 'Detected Metric Groups (12)'"

        # 4. Run 50k in-browser Rust/WASM benchmark
        page.locator('.navtab[data-tab="export"]').click()
        page.wait_for_selector("#btn-bench-50k", timeout=10000)
        page.locator("#btn-bench-50k").click()
        page.wait_for_function(
            "() => document.querySelectorAll('#bench-table tbody tr').length >= 3 && !(document.querySelector('#bench-table').textContent || '').includes('Click Run')",
            timeout=30000,
        )
        bench_rows = page.evaluate(
            "() => Array.from(document.querySelectorAll('#bench-table tbody tr')).map(tr => Array.from(tr.children).map(td => td.textContent.trim()))"
        )
        print("BENCH_50K:", bench_rows)
        assert len(bench_rows) >= 3

        # 5. Header + navtabs scrollWidth <= 960 across EN / VI / ZH at 960x620
        page.set_viewport_size({"width": 960, "height": 620})
        for lang in ("en", "vi", "zh"):
            page.locator("#lang-select").select_option(lang)
            page.wait_for_timeout(80)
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
# Gate 6: 6 Crisp 1280x820 Phase 4 Screenshots
# ---------------------------------------------------------------------------
def test_phase4_gate6_screenshots(
    browser: Browser, http_base_url: str, phase4_fixtures: dict[str, Path]
) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page, c_errs, p_errs, ext_reqs = _open_app(
        browser, f"{http_base_url}/index.html", viewport={"width": 1280, "height": 820}
    )
    try:
        # 01: CPK Rev 7-22 Multi-Vendor Light
        page.locator('.navtab[data-tab="cpk"]').click()
        page.locator("#cpk-file-inp").set_input_files(
            [str(phase4_fixtures["cpk_vendor_a"]), str(phase4_fixtures["cpk_vendor_b"])]
        )
        page.wait_for_function(
            "() => window.Aco.cpkApi.getData() && window.Aco.cpkApi.getData().vendors.length === 2",
            timeout=15000,
        )
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "01_cpk_rev722_multivendor_light.png"))

        # 02: CPK Health Log Dark
        page.locator("#btn-theme").click()
        page.locator("#cpk-health-btn").click()
        page.wait_for_selector("#modal-backdrop.open", timeout=5000)
        page.wait_for_timeout(150)
        page.screenshot(path=str(SCREENSHOT_DIR / "02_cpk_health_log_dark.png"))
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # 03: Batch FA / Swap Test 2-Pane Light
        page.locator("#btn-theme").click()
        page.locator('.navtab[data-tab="fa"]').click()
        page.locator("#fa-file-inp").set_input_files(
            [str(phase4_fixtures["fa_t0"]), str(phase4_fixtures["fa_t1"])]
        )
        page.wait_for_function(
            "() => window.Aco.faApi.getState() && window.Aco.faApi.getState().file_names && window.Aco.faApi.getState().file_names.length === 2",
            timeout=15000,
        )
        page.evaluate(
            """() => {
                document.querySelectorAll('#fa-sn-list input[type="checkbox"]').forEach(chk => {
                    const want = ['FA_SYN_01', 'FA_SYN_02'].includes(chk.value);
                    if (chk.checked !== want) chk.click();
                });
            }"""
        )
        page.wait_for_function("() => document.querySelectorAll('#fa-panes-wrap canvas').length === 2", timeout=10000)
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "03_fa_swaptest_2pane_light.png"))

        # 04: Flatness 2D Top Case w/ Cutouts Light
        page.locator('.navtab[data-tab="flatness"]').click()
        page.locator("#flt-file-inp").set_input_files(str(phase4_fixtures["flat_top_cmm"]))
        page.wait_for_function("() => document.querySelectorAll('#flt-unit option').length >= 3", timeout=15000)
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "04_flatness_2d_topcase_cutouts.png"))

        # 05: Flatness 3D 14-Band Rainbow Dark
        page.locator("#btn-theme").click()
        page.locator("#flt-mode-3d").click()
        page.wait_for_timeout(240)
        page.screenshot(path=str(SCREENSHOT_DIR / "05_flatness_3d_rainbow_dark.png"))

        # 06: TopSub vs FATP Bridge Light
        page.locator("#btn-theme").click()
        page.locator('.navtab[data-tab="topsub"]').click()
        page.locator("#ts-inp-ts").set_input_files(str(phase4_fixtures["topsub_xlsx"]))
        page.wait_for_function("() => !(document.querySelector('#ts-badge-ts').textContent || '').includes('not loaded')", timeout=15000)
        page.locator("#ts-inp-fatp").set_input_files(str(phase4_fixtures["fatp_xlsx"]))
        page.wait_for_function("() => !(document.querySelector('#ts-badge-fatp').textContent || '').includes('not loaded')", timeout=15000)
        page.locator("#ts-inp-map").set_input_files(str(phase4_fixtures["topsub_map_xlsx"]))
        page.wait_for_function("() => !(document.querySelector('#ts-badge-map').textContent || '').includes('not loaded')", timeout=15000)
        page.locator("#ts-btn-bridge").click()
        page.wait_for_function("() => window.Aco.topSubApi.getBridged() !== null", timeout=15000)
        page.wait_for_timeout(220)
        page.screenshot(path=str(SCREENSHOT_DIR / "06_topsub_vs_fatp_bridge_light.png"))

        expected = [
            "01_cpk_rev722_multivendor_light.png",
            "02_cpk_health_log_dark.png",
            "03_fa_swaptest_2pane_light.png",
            "04_flatness_2d_topcase_cutouts.png",
            "05_flatness_3d_rainbow_dark.png",
            "06_topsub_vs_fatp_bridge_light.png",
        ]
        for fname in expected:
            p = SCREENSHOT_DIR / fname
            assert p.exists() and p.stat().st_size > 10000, f"Screenshot missing/tiny: {p}"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()

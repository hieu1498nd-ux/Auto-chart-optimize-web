"""Phase 2 Playwright E2E Quality Gates: Dual-Layer Canvas 2D Graph Builder & Dual-State JMP Tabulate.

Covers Gates 1-6 on http://127.0.0.1:<port> with zero console errors, zero page errors,
zero external network requests, zero `text/plain` drag-drop MIME leakage, and 6 crisp
1280x820 screenshots.
"""
from __future__ import annotations

import base64
import functools
import http.server
import io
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
    "2945d51c-6805-4f13-9b17-e5ae53678590/phase2_screenshots"
)

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures_gen  # noqa: E402


@pytest.fixture(scope="session")
def phase2_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    out_dir = tmp_path_factory.mktemp("aco_phase2_fixtures")
    return fixtures_gen.create_phase2_fixtures(out_dir)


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


def _assert_clean(c_errs: list[str], p_errs: list[str], ext_reqs: list[str]) -> None:
    assert not ext_reqs, f"Forbidden external requests: {ext_reqs}"
    assert not p_errs, f"Uncaught page errors: {p_errs}"
    assert not c_errs, f"Console errors: {c_errs}"


def _load_csv_via_input(page: Page, csv_path: Path, expected_rows: int) -> int:
    page.locator("#file-input").set_input_files(str(csv_path))
    page.wait_for_function(
        f"() => window.Aco && window.Aco.state && window.Aco.state.schema && window.Aco.state.schema.row_count === {expected_rows}",
        timeout=20000,
    )
    return page.evaluate("() => window.Aco.state.activeTableId")


def _apply_dense90_specs(page: Page, table_id: int) -> None:
    specs = fixtures_gen.dense90_specs()
    page.evaluate(
        """async ({ table_id, specs }) => {
            await window.AcoEngine.exec({ op: "set_specs_batch", table_id, specs });
            await window.Aco.refreshActiveSchema("specs-updated");
        }""",
        {"table_id": table_id, "specs": specs},
    )


def _set_gb_config(
    page: Page,
    zones: dict[str, str | None],
    elements: list[str],
    extra_opts: dict | None = None,
) -> dict:
    """Configure Graph Builder zones & elements and await fresh Rust/WASM render."""
    page.evaluate(
        """async ({ zones, elements }) => {
            const st = window.Aco.state;
            for (const k of Object.keys(st.zones)) st.zones[k] = null;
            for (const [k, v] of Object.entries(zones)) st.zones[k] = v;
            st.elements = new Set(elements);
            window.Aco.syncGraphControls();
        }""",
        {"zones": zones, "elements": elements},
    )
    if extra_opts:
        def _reveal_and_use(sel: str) -> None:
            page.evaluate(
                """(s) => {
                    const el = document.querySelector(s);
                    const disc = el && el.closest('.jmp-disc.collapsed');
                    if (disc) {
                        disc.classList.remove('collapsed');
                        const h = disc.querySelector('.jmp-disc-header');
                        if (h) h.setAttribute('aria-expanded', 'true');
                    }
                }""",
                sel,
            )

        lo = extra_opts.get("lineOptions") or {}
        if "summary" in lo:
            _reveal_and_use("#opt-line-sum")
            page.locator("#opt-line-sum").select_option(lo["summary"])
        if "connect_through" in lo:
            _reveal_and_use("#opt-line-conn")
            chk = page.locator("#opt-line-conn")
            if lo["connect_through"]:
                chk.check()
            else:
                chk.uncheck()
        co = extra_opts.get("captionOptions") or {}
        if "stat" in co:
            _reveal_and_use("#opt-cap-stat")
            page.locator("#opt-cap-stat").select_option(co["stat"])
        if "decimals" in co:
            _reveal_and_use("#opt-cap-dec")
            page.locator("#opt-cap-dec").fill(str(co["decimals"]))
            page.locator("#opt-cap-dec").dispatch_event("change")
    page.evaluate("async () => { await window.Aco.refreshChart(); }")
    page.wait_for_timeout(120)
    return page.evaluate(
        """() => ({
            debug: window.Aco.gbDebugLayout(),
            meta: {
                y_min: window.Aco.state.chartMeta ? window.Aco.state.chartMeta.y_min : null,
                y_max: window.Aco.state.chartMeta ? window.Aco.state.chartMeta.y_max : null,
                panel_count: window.Aco.state.chartMeta && window.Aco.state.chartMeta.panels ? window.Aco.state.chartMeta.panels.length : 0,
            },
            renderMs: window.Aco.state.chartMeta ? (document.querySelector('#gb-render-ms').textContent || '') : '',
        })"""
    )


def _pairwise_overlaps(boxes: list[dict], group_key: str | None = None, pad: float = -0.5) -> list[tuple[dict, dict]]:
    """Return pairs of boxes intersecting beyond `pad` px tolerance."""
    hits: list[tuple[dict, dict]] = []
    for i in range(len(boxes)):
        a = boxes[i]
        for j in range(i + 1, len(boxes)):
            b = boxes[j]
            if group_key is not None and a.get(group_key) != b.get(group_key):
                continue
            ow = min(a["x1"], b["x1"]) - max(a["x0"], b["x0"])
            oh = min(a["y1"], b["y1"]) - max(a["y0"], b["y0"])
            if ow > -pad and oh > -pad:
                hits.append((a, b))
    return hits


def _assert_cancel_left_of_primary(page: Page, modal_label: str) -> None:
    page.wait_for_selector("#modal-backdrop.open #modal-footer button", timeout=10000)
    boxes = page.evaluate(
        """() => Array.from(document.querySelectorAll('#modal-footer button'))
            .filter(b => b.offsetParent !== null)
            .map(b => {
                const r = b.getBoundingClientRect();
                return { text: b.textContent.trim(), role: b.dataset.role || '', cls: b.className, x: r.x };
            })"""
    )
    cancels = [b for b in boxes if b["role"] == "cancel" or b["text"].lower() in ("cancel", "close")]
    primaries = [b for b in boxes if b["role"] == "primary" or "btn-primary" in b["cls"]]
    assert cancels and primaries, f"{modal_label}: missing cancel/primary buttons in {boxes}"
    assert cancels[0]["x"] < primaries[-1]["x"], f"{modal_label}: Cancel must be strictly LEFT of OK: {boxes}"


# ---------------------------------------------------------------------------
# Gate 1: Cross-Chart x Breakdown 0-Overlap Matrix + Union Auto-Y Framing
# ---------------------------------------------------------------------------
def test_phase2_gate1_cross_chart_zero_overlap_matrix(
    browser: Browser, http_base_url: str, phase2_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        tid = _load_csv_via_input(page, phase2_fixtures["dense90_csv"], 1620)
        _apply_dense90_specs(page, tid)
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-canvas-static", timeout=10000)
        page.wait_for_selector("#gb-canvas-overlay", timeout=10000)
        assert page.locator("#chart-gl").count() == 0, "Legacy WebGL2 #chart-gl must be retired!"

        # Check dense 90-category matrix across charts x facet breakdowns
        breakdowns = [
            ("None", {}),
            ("GroupX", {"group_x": "Vendor"}),
            ("GroupY", {"group_y": "Site"}),
            ("2x2", {"group_x": "Vendor", "group_y": "Site"}),
            ("3x2", {"group_x": "Vendor3", "group_y": "Site"}),
        ]
        # Representative chart element sets spanning all 9 required types
        chart_sets = [
            ("Points", {"x": "Label", "y": "Data"}, ["Points"]),
            ("Line", {"x": "Label", "y": "Data", "overlay": "Vendor"}, ["Line"]),
            ("BoxPlot", {"x": "Label", "y": "Data"}, ["Box Plot"]),
            ("Smoother", {"x": "MeasX", "y": "MeasY"}, ["Points", "Smoother"]),
            ("Bar", {"x": "Label", "y": "Data"}, ["Bar"]),
            ("Histogram", {"x": "Data"}, ["Histogram"]),
            ("Heatmap", {"x": "Vendor", "y": "Site"}, ["Heatmap"]),
            ("Mosaic", {"x": "Vendor", "y": "Status"}, ["Mosaic"]),
            ("CaptionBox", {"x": "Label", "y": "Data"}, ["Box Plot", "Caption Box (Per Factor)"]),
        ]

        specs = fixtures_gen.dense90_specs()
        spec_min = min(s["lsl"] for s in specs.values())   # -0.10
        spec_max = max(s["usl"] for s in specs.values())   #  0.82

        for chart_name, base_zones, elems in chart_sets:
            for bd_name, bd_zones in breakdowns:
                zones = dict(base_zones)
                if chart_name in ("Histogram", "Heatmap", "Mosaic") and bd_name in ("2x2", "3x2"):
                    continue  # skip degenerate self-facet of same x/y categorical
                zones.update(bd_zones)
                info = _set_gb_config(page, zones, elems)
                dbg = info["debug"]
                tag = f"{chart_name} x {bd_name}"

                # 1. Spec labels zero pairwise overlap per panel
                spec_hits = _pairwise_overlaps(dbg.get("specLabels", []), group_key="panel", pad=-0.5)
                assert not spec_hits, f"{tag}: overlapping USL/LSL labels: {spec_hits[:3]}"

                # 2. Outside-Y Nominals zero pairwise overlap per row
                nom_hits = _pairwise_overlaps(dbg.get("nominalLabels", []), group_key="r", pad=-0.5)
                assert not nom_hits, f"{tag}: overlapping outside-Y Nominals: {nom_hits[:3]}"

                # 3. Single-row X ticks zero pairwise overlap per column
                xt_hits = _pairwise_overlaps(dbg.get("xTicks", []), group_key="c", pad=-0.5)
                assert not xt_hits, f"{tag}: overlapping X ticks: {xt_hits[:3]}"

                # 4. Caption Box labels zero pairwise overlap
                cap_hits = _pairwise_overlaps(dbg.get("captionLabels", []), pad=-0.5)
                assert not cap_hits, f"{tag}: overlapping Caption Box labels: {cap_hits[:3]}"

                # 5. Union auto-Y range contains all active specs on multi-spec Y=Data charts
                if base_zones.get("y") == "Data" and chart_name in ("Points", "Line", "BoxPlot", "CaptionBox"):
                    ymin = info["meta"]["y_min"]
                    ymax = info["meta"]["y_max"]
                    assert ymin is not None and ymax is not None, f"{tag}: missing y_min/y_max"
                    assert ymin <= spec_min + 1e-6, f"{tag}: y_min={ymin} clips spec_min={spec_min}"
                    assert ymax >= spec_max - 1e-6, f"{tag}: y_max={ymax} clips spec_max={spec_max}"

        # Box Plot N<3 exclusion rule on stats_edge_csv (G_Pair n=2 and G_Singleton n=1 excluded!)
        _load_csv_via_input(page, phase2_fixtures["stats_edge_csv"], 71)
        bp_meta = page.evaluate(
            """async () => {
                const res = await window.AcoEngine.exec({
                    op: "query_chart",
                    table_id: window.Aco.state.activeTableId,
                    zones: { x: "Group", y: "Val" },
                    elements: ["Box Plot"],
                    max_points: 5000
                });
                return res.meta;
            }"""
        )
        p0 = bp_meta["meta"]["panels"][0]
        box_groups = {b.get("label") or b.get("x_label") for b in p0.get("boxes", [])}
        # Only groups with n >= 3 should have boxes (G_Alpha, G_Beta, G_Traj; NOT G_Pair or G_Singleton)
        assert len(p0.get("boxes", [])) == 3, f"Expected 3 boxes (excluding N<3 groups), got {p0.get('boxes')}"
        assert "G_Pair" not in box_groups and "G_Singleton" not in box_groups, box_groups

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 2: Visual Palette, Seamless Facets, Axis Dialog, Inline Title, Exports, Toast
# ---------------------------------------------------------------------------
def test_phase2_gate2_axis_dialog_title_rename_exports_and_toast(
    browser: Browser, http_base_url: str, phase2_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        tid = _load_csv_via_input(page, phase2_fixtures["dense90_csv"], 1620)
        _apply_dense90_specs(page, tid)
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-canvas-static", timeout=10000)

        # Verify toast does NOT overlap .chart-hint or #status-bar
        toast_check = page.evaluate(
            """() => {
                window.Aco.toast("Phase 2 toast placement check");
                const t = document.querySelector('#toast').getBoundingClientRect();
                const h = document.querySelector('.chart-hint').getBoundingClientRect();
                const s = document.querySelector('#status-bar').getBoundingClientRect();
                const hit = (a, b) => Math.min(a.right, b.right) > Math.max(a.left, b.left) && Math.min(a.bottom, b.bottom) > Math.max(a.top, b.top);
                return { toastTop: t.top, hintTop: h.top, hitHint: hit(t, h), hitStatus: hit(t, s) };
            }"""
        )
        assert not toast_check["hitHint"], f"Toast overlaps .chart-hint: {toast_check}"
        assert not toast_check["hitStatus"], f"Toast overlaps #status-bar: {toast_check}"

        # Seamless 2x2 facet layout (gap == 0) + true legend rail
        info = _set_gb_config(
            page,
            {"x": "Label", "y": "Data", "group_x": "Vendor", "group_y": "Site", "overlay": "Vendor"},
            ["Box Plot", "Points"],
        )
        panels = info["debug"].get("panels", [])
        assert len(panels) == 4, f"Expected 4 panels for 2x2 facet, got {len(panels)}"
        # Verify adjacent panels touch with gap <= 1px
        p_r0 = sorted([p for p in panels if p.get("r", 0) == 0], key=lambda x: x["x"])
        if len(p_r0) == 2:
            gap_x = abs(p_r0[1]["x"] - (p_r0[0]["x"] + p_r0[0]["w"]))
            assert gap_x <= 1.5, f"Expected seamless gap=0 facets, got gap_x={gap_x}"

        # Legend rail rendered with SVG glyph
        assert page.locator("#gb-legend-rail svg, .gb-legend-rail svg, .gb-legend svg").count() >= 1

        # JMPAxisSettingsDialog via red-triangle menu -> Cancel left of OK + Log/Ref line
        page.locator("#gb-red-menu").click()
        page.locator(".dropdown-item", has_text="Y Axis Settings").click()
        page.wait_for_selector("#ax-scale", timeout=5000)
        _assert_cancel_left_of_primary(page, "JMPAxisSettingsDialog")
        page.locator("#ax-rl-val").fill("0.45")
        page.locator("#ax-rl-lbl").fill("TargetRef")
        page.locator("#ax-rl-add").click()
        assert "TargetRef" in (page.locator("#ax-rl-list").text_content() or "")
        page.locator("#ax-maj-grid").check()
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # Inline double-click main title rename
        main_title_rect = page.evaluate(
            """() => {
                const t = (window.Aco.gbDebugLayout().titles || []).find(x => x.role === 'main');
                const c = document.querySelector('#gb-canvas-overlay').getBoundingClientRect();
                return t ? { x: c.left + (t.x0 + t.x1) / 2, y: c.top + (t.y0 + t.y1) / 2 } : null;
            }"""
        )
        assert main_title_rect is not None, "Main title bbox missing in gbDebugLayout"
        page.mouse.dblclick(main_title_rect["x"], main_title_rect["y"])
        page.wait_for_selector("#gb-title-inp", timeout=5000)
        page.locator("#gb-title-inp").fill("Custom Renamed JMP Chart")
        page.locator("#modal-footer button.btn-primary").click()
        page.wait_for_timeout(120)
        renamed = page.evaluate(
            "() => ((window.Aco.gbDebugLayout().titles || []).find(x => x.role === 'main') || {}).text"
        )
        assert renamed == "Custom Renamed JMP Chart", renamed

        # Verify 300-DPI PNG, Vector SVG, and pure-JS PDF exports non-empty & valid magic bytes
        exports = page.evaluate(
            """async () => {
                const r = window.Aco.state.renderer;
                const png = await r.toPngBytes(3);
                const svg = r.toSvgString();
                const pdf = await r.toPdfBytes();
                const head = (arr, n) => Array.from(arr.slice(0, n));
                return {
                    pngLen: png.length, pngHead: head(png, 8),
                    svgLen: svg.length, svgStart: svg.slice(0, 60),
                    pdfLen: pdf.length, pdfStart: new TextDecoder().decode(pdf.slice(0, 8)),
                };
            }"""
        )
        assert exports["pngLen"] > 50000 and exports["pngHead"][:4] == [137, 80, 78, 71], exports
        assert exports["svgLen"] > 1000 and "<svg" in exports["svgStart"], exports
        assert exports["pdfLen"] > 20000 and exports["pdfStart"].startswith("%PDF-1."), exports

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 3: Bidirectional Drag-Drop (0 text/plain MIME), Undo/Redo, Done, Local Filter
# ---------------------------------------------------------------------------
def test_phase2_gate3_drag_drop_mime_undo_done_and_local_filter(
    browser: Browser, http_base_url: str, phase2_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        tid = _load_csv_via_input(page, phase2_fixtures["dense90_csv"], 1620)
        _apply_dense90_specs(page, tid)
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-zones-bar", timeout=10000)

        # Verify ALL 11 independent zones remain visible simultaneously even when X/Y assigned
        zone_count_empty = page.locator("#gb-zones-bar .gb-zone-slot").count()
        assert zone_count_empty == 11, f"Expected 11 zones, got {zone_count_empty}"
        page.evaluate(
            """() => {
                for (const k of Object.keys(window.Aco.state.zones)) window.Aco.state.zones[k] = null;
                window.Aco.syncGraphControls();
            }"""
        )
        assert page.locator("#gb-zones-bar .gb-zone-empty").count() == 11

        # Perform real HTML5 dragstart/drop inspecting DataTransfer types for ZERO text/plain
        mime_audit = page.evaluate(
            """() => {
                const src = Array.from(document.querySelectorAll('#gb-col-list .col-item, #gb-col-list [draggable="true"]'))
                    .find(el => (el.textContent || '').includes('Label'));
                const target = Array.from(document.querySelectorAll('#gb-zones-bar .gb-zone-slot'))
                    .find(el => (el.querySelector('.gb-zone-label').textContent || '').trim() === 'X');
                if (!src || !target) return { ok: false, reason: 'missing src/target' };
                const dt = new DataTransfer();
                src.dispatchEvent(new DragEvent('dragstart', { dataTransfer: dt, bubbles: true, cancelable: true }));
                const types = Array.from(dt.types);
                target.dispatchEvent(new DragEvent('dragover', { dataTransfer: dt, bubbles: true, cancelable: true }));
                target.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
                src.dispatchEvent(new DragEvent('dragend', { dataTransfer: dt, bubbles: true, cancelable: true }));
                return { ok: true, types, xVal: window.Aco.state.zones.x };
            }"""
        )
        assert mime_audit["ok"] and mime_audit["xVal"] == "Label", mime_audit
        assert "text/plain" not in mime_audit["types"], f"FORBIDDEN text/plain MIME leaked: {mime_audit['types']}"
        assert any(t.startswith("application/x-aco-") for t in mime_audit["types"]), mime_audit["types"]

        # Confirm other 10 empty zones STAY visible after assigning X!
        assert page.locator("#gb-zones-bar .gb-zone-slot").count() == 11
        assert page.locator("#gb-zones-bar .gb-zone-empty").count() == 10

        # Drag assigned chip off-target to remove + verify Undo/Redo restores it
        rm_audit = page.evaluate(
            """() => {
                const chip = document.querySelector('#gb-zones-bar .gb-zone-chip[data-zone="x"]');
                const dt = new DataTransfer();
                chip.dispatchEvent(new DragEvent('dragstart', { dataTransfer: dt, bubbles: true, cancelable: true }));
                const types = Array.from(dt.types);
                chip.dispatchEvent(new DragEvent('dragend', { dataTransfer: dt, bubbles: true, cancelable: true }));
                return { types, xAfterRm: window.Aco.state.zones.x };
            }"""
        )
        assert "text/plain" not in rm_audit["types"], rm_audit
        assert not rm_audit["xAfterRm"], f"Drag-off should remove X chip: {rm_audit}"

        page.locator("#gb-undo").click()
        page.wait_for_function("() => window.Aco.state.zones.x === 'Label'", timeout=5000)
        page.locator("#gb-redo").click()
        page.wait_for_function("() => !window.Aco.state.zones.x", timeout=5000)
        page.locator("#gb-undo").click()
        page.wait_for_function("() => window.Aco.state.zones.x === 'Label'", timeout=5000)

        # Escape cancels drag safely without removing chip
        esc_audit = page.evaluate(
            """() => {
                const chip = document.querySelector('#gb-zones-bar .gb-zone-chip[data-zone="x"]');
                const dt = new DataTransfer();
                chip.dispatchEvent(new DragEvent('dragstart', { dataTransfer: dt, bubbles: true, cancelable: true }));
                document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
                chip.dispatchEvent(new DragEvent('dragend', { dataTransfer: dt, bubbles: true, cancelable: true }));
                return window.Aco.state.zones.x;
            }"""
        )
        assert esc_audit == "Label", f"Escape should cancel drag and keep X: {esc_audit}"

        # Done mode locks & hides drop zones, clicking Done again unlocks
        page.locator("#gb-done").click()
        page.wait_for_timeout(100)
        assert not page.locator("#gb-zones-bar").is_visible()
        page.locator("#gb-done").click()
        page.wait_for_timeout(100)
        assert page.locator("#gb-zones-bar").is_visible()

        # Local Data Filter: toggle from 12-icon strip, >60 cardinality (LotID=75), Search, AND/OR, Favorites
        _set_gb_config(page, {"x": "Label", "y": "Data"}, ["Box Plot"])
        page.locator('.gb-tool-btn[data-tool="filter"]').click()
        page.wait_for_selector("#lf-add-col", state="visible", timeout=5000)
        page.locator("#lf-add-col").select_option("LotID")
        page.locator("#lf-add-btn").click()
        page.wait_for_selector("#lf-cards input[placeholder*='Search' i]", timeout=8000)
        # Verify >60 cardinality (all 75 unique LotID values fetched via max_uniques: 2000!)
        lot_count = page.evaluate(
            "() => document.querySelectorAll('#lf-cards input[type=\"checkbox\"]').length"
        )
        assert lot_count >= 75, f"Expected >= 75 unique LotID items (>60 cap removed), got {lot_count}"

        # Filter search inside card
        page.locator("#lf-cards input[placeholder*='Search' i]").fill("LOT-075")
        page.wait_for_timeout(100)
        vis_after_search = page.evaluate(
            "() => Array.from(document.querySelectorAll('#lf-cards label')).filter(l => l.offsetParent !== null).length"
        )
        assert vis_after_search == 1, f"Expected 1 matching LotID for LOT-075, got {vis_after_search}"

        # AND <-> OR toggle
        assert page.locator("#lf-combinator-btn").text_content().strip() == "AND"
        page.locator("#lf-combinator-btn").click()
        assert page.locator("#lf-combinator-btn").text_content().strip() == "OR"

        # Favorites save/load/delete round-trip
        page.locator("#lf-fav-save").click()
        page.wait_for_function("() => document.querySelectorAll('#lf-fav-sel option').length >= 2", timeout=5000)
        fav_val = page.evaluate("() => document.querySelectorAll('#lf-fav-sel option')[1].value")
        page.locator("#lf-fav-sel").select_option(fav_val)
        page.locator("#lf-fav-load").click()
        page.wait_for_timeout(100)
        page.locator("#lf-fav-del").click()
        page.wait_for_function("() => document.querySelectorAll('#lf-fav-sel option').length === 1", timeout=5000)

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 4: 50k Interactive Hover Frame Timing (<16 ms avg) + Split View 2-Way Sync
# ---------------------------------------------------------------------------
def test_phase2_gate4_50k_hover_perf_and_split_sync(
    browser: Browser, http_base_url: str
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        page.locator("#btn-demo-50k").click()
        page.wait_for_function(
            "() => window.Aco.state.schema && window.Aco.state.schema.row_count === 50000",
            timeout=25000,
        )
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-canvas-overlay", timeout=10000)
        page.wait_for_timeout(250)

        # Sweep 20 mousemove events across canvas & measure pure client-side overlay hoverTimingMs
        box = page.locator("#gb-canvas-overlay").bounding_box()
        assert box is not None and box["width"] > 200
        timings: list[float] = []
        for i in range(20):
            x = box["x"] + box["width"] * (0.2 + 0.6 * (i / 19))
            y = box["y"] + box["height"] * (0.3 + 0.4 * ((i % 5) / 4))
            page.mouse.move(x, y)
            ms = page.evaluate("() => window.Aco.state.renderer ? window.Aco.state.renderer.hoverTimingMs : -1")
            timings.append(ms)
        avg_ms = sum(timings) / len(timings)
        assert avg_ms >= 0 and avg_ms < 16.0, f"50k hover avg {avg_ms:.2f} ms >= 16 ms budget! {timings}"

        # Split View 2-way selection sync
        page.locator("#btn-split-view").click()
        page.wait_for_selector("#workspace-main.split-active", timeout=10000)
        page.wait_for_selector("#vtable-rows .vtable-grid-row", timeout=10000)
        page.locator("#vtable-rows .vtable-grid-row").nth(0).click()
        page.locator("#vtable-rows .vtable-grid-row").nth(1).click(modifiers=["Shift"])
        page.wait_for_function("() => (document.querySelector('#gb-sel-badge').textContent || '').includes('2')", timeout=5000)

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 5: Dual-State JMP Tabulate Clone
# ---------------------------------------------------------------------------
def test_phase2_gate5_tabulate_dual_state_and_stats(
    browser: Browser, http_base_url: str, phase2_fixtures: dict[str, Path]
) -> None:
    page, c_errs, p_errs, ext_reqs = _open_app(browser, f"{http_base_url}/index.html")
    try:
        _load_csv_via_input(page, phase2_fixtures["stats_edge_csv"], 71)
        page.locator('.navtab[data-tab="tabulate"]').click()
        page.wait_for_selector("#tab-drop-grid", timeout=10000)

        # 1. Empty state check + MIME check on dragging a stat chip (ZERO text/plain!)
        mime_tab = page.evaluate(
            """() => {
                const chip = document.querySelector('#tab-stat-list .tab-stat-chip');
                const dt = new DataTransfer();
                chip.dispatchEvent(new DragEvent('dragstart', { dataTransfer: dt, bubbles: true, cancelable: true }));
                const types = Array.from(dt.types);
                chip.dispatchEvent(new DragEvent('dragend', { dataTransfer: dt, bubbles: true, cancelable: true }));
                return types;
            }"""
        )
        assert "text/plain" not in mime_tab, f"Tabulate leaked text/plain MIME: {mime_tab}"
        assert any(t.startswith("application/x-aco-tab-") for t in mime_tab), mime_tab

        # 2. Populate via tabulateApi: Row=[Group], Col=[Vendor], Analysis=[Val], Freq=Weight, Page=PageKey, All=true
        page.evaluate(
            """() => {
                window.Aco.tabulateApi.setState({
                    rowCols: ["Group"],
                    colCols: ["Vendor"],
                    analysisCols: ["Val"],
                    stats: ["N", "Mean", "Std Dev", "Variance", "Std Err", "N Missing"],
                    freqCol: "Weight",
                    pageCol: "PageKey",
                    includeRowAll: true,
                    includeColAll: true,
                });
            }"""
        )
        page.wait_for_selector("#tab-output table tbody tr", timeout=10000)
        assert page.locator("#tab-page-bar").is_visible(), "Page selector bar should show when PageKey assigned"

        # Verify zero zebra striping & open-right-edge border style
        tbl_style = page.evaluate(
            """() => {
                const rows = Array.from(document.querySelectorAll('#tab-output table tbody tr')).slice(0, 6);
                const bgs = rows.map(r => getComputedStyle(r).backgroundColor);
                const lastTd = rows[0].querySelector('td:last-child');
                const rightBorder = lastTd ? getComputedStyle(lastTd).borderRightWidth : '';
                return { bgs, rightBorder };
            }"""
        )
        assert len(set(tbl_style["bgs"])) == 1, f"Zebra striping found in Tabulate: {tbl_style['bgs']}"
        assert tbl_style["rightBorder"] in ("0px", ""), f"Expected open-right-edge border, got {tbl_style}"

        # 3. Verify N<=1 -> blank Std Dev / Variance / Std Err on G_Singleton (unweighted, no Page)
        edge_meta = page.evaluate(
            """async () => {
                const res = await window.AcoEngine.exec({
                    op: "tabulate",
                    table_id: window.Aco.state.activeTableId,
                    row_cols: ["Group"],
                    col_cols: [],
                    analysis_cols: ["Val"],
                    stats: ["N", "Std Dev", "Variance", "Std Err", "N Missing"],
                });
                return res.meta;
            }"""
        )
        by_grp = {r[0]: r for r in edge_meta["result"]["rows"]}
        sing = by_grp["G_Singleton"]
        # Headers: Group, N, Std Dev, Variance, Std Err, N Missing
        assert sing[1] in ("1", 1, "1.0", 1.0), sing
        for idx in (2, 3, 4):
            val = sing[idx]
            assert val in ("", None) or (isinstance(val, str) and val.lower() == "nan"), (
                f"Expected blank/NaN for N<=1 stat idx={idx}, got {val!r} in {sing}"
            )

        # 4. Accurate categorical N Missing on CatMissing (5 blanks in stats_edge_csv)
        cat_meta = page.evaluate(
            """async () => {
                const res = await window.AcoEngine.exec({
                    op: "tabulate",
                    table_id: window.Aco.state.activeTableId,
                    row_cols: [],
                    col_cols: [],
                    analysis_cols: ["CatMissing"],
                    stats: ["N", "N Missing"],
                });
                return res.meta;
            }"""
        )
        flat_vals = " ".join(str(x) for row in cat_meta["result"]["rows"] for x in row)
        assert "5" in flat_vals, f"Expected categorical N Missing=5 in {cat_meta}"

        # 5. Undo <-> Recall round-trip + Done state collapses control panel
        page.locator("#tab-btn-start-over").click()
        page.wait_for_timeout(100)
        page.locator("#tab-btn-recall").click()
        page.wait_for_selector("#tab-output table tbody tr", timeout=8000)
        page.locator("#tab-btn-done").click()
        page.wait_for_timeout(100)
        assert not page.locator("#tab-controls").is_visible(), "Done state should collapse left control panel"
        page.locator("#tab-btn-done").click()
        page.wait_for_timeout(100)
        assert page.locator("#tab-controls").is_visible()

        # 6. DefaultStatisticsDialog & ChangeFormatDialog Cancel strictly LEFT of OK
        page.locator("#tab-red-menu").click()
        page.locator(".dropdown-item", has_text="Default Statistics").click()
        _assert_cancel_left_of_primary(page, "DefaultStatisticsDialog")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        page.locator("#tab-red-menu").click()
        page.locator(".dropdown-item", has_text="Change Format").click()
        _assert_cancel_left_of_primary(page, "ChangeFormatDialog")
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # 7. PNG & CSV export non-empty
        exp = page.evaluate(
            """async () => {
                const png = await window.Aco.tabulateApi.exportPngBytes();
                return { pngLen: png.length, pngHead: Array.from(png.slice(0, 4)) };
            }"""
        )
        assert exp["pngLen"] > 5000 and exp["pngHead"] == [137, 80, 78, 71], exp

        xlsx_b64 = page.evaluate(
            """async () => {
                const { bin } = await window.AcoEngine.exec({
                    op: "export_xlsx",
                    table_id: window.Aco.state.activeTableId,
                    tabulate: { row_cols: ["Group"], analysis_cols: ["Val"], stats: ["N", "Mean"] }
                });
                let s = ''; for (let i = 0; i < bin.length; i++) s += String.fromCharCode(bin[i]);
                return btoa(s);
            }"""
        )
        wb = openpyxl.load_workbook(io.BytesIO(base64.b64decode(xlsx_b64)), data_only=True)
        assert len(wb.sheetnames) >= 1
        wb.close()

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()


# ---------------------------------------------------------------------------
# Gate 6: 6 Crisp 1280x820 Phase 2 Screenshots
# ---------------------------------------------------------------------------
def test_phase2_gate6_screenshots(
    browser: Browser, http_base_url: str, phase2_fixtures: dict[str, Path]
) -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page, c_errs, p_errs, ext_reqs = _open_app(
        browser, f"{http_base_url}/index.html", viewport={"width": 1280, "height": 820}
    )
    try:
        tid = _load_csv_via_input(page, phase2_fixtures["dense90_csv"], 1620)
        _apply_dense90_specs(page, tid)
        page.locator('.navtab[data-tab="graph"]').click()
        page.wait_for_selector("#gb-canvas-static", timeout=10000)

        # 01: Box Plot + Mean 2x2 Light
        _set_gb_config(
            page,
            {"x": "Vendor", "y": "Data", "group_x": "Site", "group_y": "PageTag", "overlay": "Vendor"},
            ["Box Plot", "Points", "Line"],
            {"lineOptions": {"summary": "Mean"}},
        )
        page.wait_for_timeout(180)
        page.screenshot(path=str(SCREENSHOT_DIR / "01_gb_boxplot_mean_2x2_light.png"))

        # 02: Dense 90-category strided + Caption Box Dark
        page.locator("#btn-theme").click()
        _set_gb_config(
            page,
            {"x": "Label", "y": "Data"},
            ["Box Plot", "Points", "Caption Box (Per Factor)"],
            {"captionOptions": {"stat": "Mean", "decimals": 2}},
        )
        page.wait_for_timeout(180)
        page.screenshot(path=str(SCREENSHOT_DIR / "02_gb_dense90_strided_caption_dark.png"))

        # 03: Multi-line Pass/Fail Connect Through + Local Data Filter Light
        page.locator("#btn-theme").click()
        _load_csv_via_input(page, phase2_fixtures["stats_edge_csv"], 71)
        page.locator('.navtab[data-tab="graph"]').click()
        _set_gb_config(
            page,
            {"x": "Step", "y": "Val", "overlay": "Outcome"},
            ["Line", "Points"],
            {"lineOptions": {"summary": "Connect", "connect_through": True, "unit_col": "UnitID"}},
        )
        page.locator('.gb-tool-btn[data-tool="filter"]').click()
        page.wait_for_selector("#lf-add-col", state="visible", timeout=5000)
        page.locator("#lf-add-col").select_option("Vendor")
        page.locator("#lf-add-btn").click()
        page.wait_for_timeout(200)
        page.screenshot(path=str(SCREENSHOT_DIR / "03_gb_multiline_passfail_filter.png"))
        page.locator("#lf-close-btn").click()

        # 04: Mosaic + JMPAxisSettingsDialog open
        _set_gb_config(page, {"x": "Vendor", "y": "Outcome"}, ["Mosaic"])
        page.locator("#gb-red-menu").click()
        page.locator(".dropdown-item", has_text="Y Axis Settings").click()
        page.wait_for_selector("#ax-scale", timeout=5000)
        page.wait_for_timeout(150)
        page.screenshot(path=str(SCREENSHOT_DIR / "04_gb_axis_dialog_and_mosaic.png"))
        page.keyboard.press("Escape")
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=5000)

        # 05: Tabulate Populated Nested Light
        page.locator('.navtab[data-tab="tabulate"]').click()
        page.wait_for_selector("#tab-drop-grid", timeout=10000)
        page.evaluate(
            """() => {
                window.Aco.tabulateApi.setState({
                    rowCols: ["Group", "Vendor"],
                    colCols: ["Site"],
                    analysisCols: ["Val"],
                    stats: ["N", "Mean", "Std Dev", "Min", "Max"],
                    includeRowAll: true,
                    includeColAll: true,
                });
            }"""
        )
        page.wait_for_selector("#tab-output table tbody tr", timeout=10000)
        page.wait_for_timeout(150)
        page.screenshot(path=str(SCREENSHOT_DIR / "05_tabulate_populated_nested_light.png"))

        # 06: Tabulate Done Dark VI
        page.locator("#lang-select").select_option("vi")
        page.locator("#btn-theme").click()
        page.locator("#tab-btn-done").click()
        page.wait_for_timeout(180)
        page.screenshot(path=str(SCREENSHOT_DIR / "06_tabulate_done_dark_vi.png"))

        expected = [
            "01_gb_boxplot_mean_2x2_light.png",
            "02_gb_dense90_strided_caption_dark.png",
            "03_gb_multiline_passfail_filter.png",
            "04_gb_axis_dialog_and_mosaic.png",
            "05_tabulate_populated_nested_light.png",
            "06_tabulate_done_dark_vi.png",
        ]
        for fname in expected:
            p = SCREENSHOT_DIR / fname
            assert p.exists() and p.stat().st_size > 10000, f"Screenshot missing/tiny: {p}"

        _assert_clean(c_errs, p_errs, ext_reqs)
    finally:
        page.context.close()

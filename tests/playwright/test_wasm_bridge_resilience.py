"""Regression tests for AcoEngine Worker/WASM init resilience and sandbox CSP handling."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Route

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import fixtures_gen  # noqa: E402


@pytest.fixture(scope="session")
def resilience_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return fixtures_gen.create_all_fixtures(tmp_path_factory.mktemp("aco_resilience_fixtures"))


def test_hanging_worker_immediate_demo_click_falls_back_cleanly(
    browser: Browser, http_base_url: str
) -> None:
    """When Worker hangs silently and user clicks Demo 50k at t=100ms, exec() must
    await fallback main-thread WASM (<= 3.5s) and terminate the stalled Worker.
    """
    ctx = browser.new_context(viewport={"width": 1280, "height": 820})
    page = ctx.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    page.add_init_script(
        """
        window.__mockWorkerTerminated = 0;
        window.Worker = class HangingWorker {
            constructor() { this.onmessage = null; this.onerror = null; }
            postMessage() { /* intentionally hang */ }
            terminate() { window.__mockWorkerTerminated += 1; }
        };
        """
    )
    try:
        t0 = time.monotonic()
        page.goto(f"{http_base_url}/index.html", wait_until="domcontentloaded")
        page.wait_for_timeout(100)
        # Click immediately while Worker init timeout is still in flight
        page.locator("#btn-demo-50k").click()
        page.wait_for_function(
            "() => window.Aco && window.Aco.state && window.Aco.state.schema && window.Aco.state.schema.row_count === 50000",
            timeout=6000,
        )
        elapsed = time.monotonic() - t0
        badge = page.locator("#engine-badge").text_content() or ""
        status = page.locator("#status-msg").text_content() or ""
        toast_txt = page.locator("#toast").text_content() or ""
        terminated = page.evaluate("() => window.__mockWorkerTerminated")

        assert elapsed <= 4.0, f"Fallback took too long: {elapsed:.2f}s"
        assert "Main" in badge, f"Expected fallback to WASM Main badge, got {badge!r}"
        assert terminated >= 1, "Stalled Worker was never terminated on fallback"
        for src_name, txt in (("status", status), ("toast", toast_txt)):
            assert "not initialized" not in txt.lower(), f"{src_name} leaked raw init error: {txt!r}"
        assert not any("not initialized" in e.lower() for e in console_errors), console_errors
        assert not page_errors, page_errors
    finally:
        ctx.close()


def test_throwing_worker_security_error_loads_xlsx_via_main_wasm(
    browser: Browser, http_base_url: str, resilience_fixtures: dict[str, Path]
) -> None:
    """When new Worker() throws SecurityError (e.g. strict Safari/file:// origin),
    AcoEngine falls back transparently to main-thread WASM and parses Template 1 .xlsx.
    """
    ctx = browser.new_context(viewport={"width": 1280, "height": 820})
    page = ctx.new_page()
    console_errors: list[str] = []
    page_errors: list[str] = []
    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page_errors.append(str(e)))
    page.add_init_script(
        """
        window.Worker = function () {
            throw new DOMException("Blocked by origin policy", "SecurityError");
        };
        """
    )
    try:
        page.goto(f"{http_base_url}/index.html", wait_until="domcontentloaded")
        page.wait_for_selector("#engine-badge.ok", state="attached", timeout=10000)
        badge = page.locator("#engine-badge").text_content() or ""
        assert "Main" in badge, f"Expected Main fallback badge, got {badge!r}"

        page.locator("#file-input").set_input_files(str(resilience_fixtures["insight_raw"]))
        page.wait_for_selector("#modal-backdrop.open #preview-header-row", timeout=10000)
        assert page.locator("#preview-header-row").input_value() == "2"
        page.locator("#preview-btn-load").click()
        page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=10000)
        page.wait_for_function(
            "() => window.Aco && window.Aco.state && window.Aco.state.schema && window.Aco.state.schema.row_count === 12",
            timeout=10000,
        )
        assert not console_errors, console_errors
        assert not page_errors, page_errors
    finally:
        ctx.close()


def test_csp_blocked_wasm_shows_actionable_banner_en_vi_zh(
    browser: Browser, http_base_url: str
) -> None:
    """When embedder CSP omits 'wasm-unsafe-eval', show a clear persistent banner in
    EN/VI/ZH instructing the user to download & open directly — never generic 'not initialized'.
    """
    ctx = browser.new_context(viewport={"width": 1280, "height": 820})
    page = ctx.new_page()

    def _inject_strict_csp(route: Route) -> None:
        resp = route.fetch()
        headers = dict(resp.headers)
        # Strict CSP blocking WebAssembly compilation (no 'wasm-unsafe-eval')
        headers["content-security-policy"] = "default-src 'self' 'unsafe-inline' blob: data:; script-src 'self' 'unsafe-inline' blob: data:;"
        route.fulfill(status=resp.status, headers=headers, body=resp.body())

    page.route(f"{http_base_url}/index.html", _inject_strict_csp)
    try:
        page.goto(f"{http_base_url}/index.html", wait_until="domcontentloaded")
        # Wait for WASM init attempt to fail cleanly and show the warning banner
        banner = page.locator("#wasm-warn-banner")
        banner.wait_for(state="visible", timeout=10000)
        pos = page.evaluate(
            """() => ({
                navBottom: document.querySelector('#navtabs').getBoundingClientRect().bottom,
                bannerTop: document.querySelector('#wasm-warn-banner').getBoundingClientRect().top,
            })"""
        )
        assert pos["bannerTop"] >= pos["navBottom"] - 1, pos

        for lang, expected_kw in (
            ("en", ("webassembly", "chrome", "safari")),
            ("vi", ("webassembly", "chrome", "safari")),
            ("zh", ("webassembly", "chrome", "safari")),
        ):
            page.locator("#lang-select").select_option(lang)
            page.wait_for_timeout(60)
            btxt = (banner.first.text_content() or "").lower()
            assert "not initialized" not in btxt, f"lang={lang} banner leaked raw error: {btxt!r}"
            assert all(kw in btxt for kw in expected_kw), f"lang={lang} banner missing guidance {expected_kw}: {btxt!r}"

        # Clicking Demo 50k should also report actionable error, NOT 'AcoEngine not initialized.'
        page.locator("#lang-select").select_option("en")
        page.locator("#btn-demo-50k").click()
        page.wait_for_timeout(250)
        status_txt = (page.locator("#status-msg").text_content() or "").lower()
        toast_txt = (page.locator("#toast").text_content() or "").lower()
        assert "not initialized" not in status_txt, f"Status leaked raw error: {status_txt!r}"
        assert "not initialized" not in toast_txt, f"Toast leaked raw error: {toast_txt!r}"
        assert "webassembly" in status_txt or "webassembly" in toast_txt, (status_txt, toast_txt)
    finally:
        ctx.close()

#!/usr/bin/env python3
"""Offline, zero-leak local template audit runner for Auto Charting Tool Web Edition.

Runs entirely on localhost (127.0.0.1) with Playwright and aborts every external
network request. Outputs:
  - <out-dir>/audit_report_redacted.md      (safe summary to share back)
  - <out-dir>/audit_report_redacted.json    (structured redacted report)
  - <out-dir>/LOCAL_ONLY_DO_NOT_SHARE_map.json  (FILE_NNN -> real path, keep local!)

Setup on macOS (avoids Homebrew PEP 668 externally-managed errors):
    python3 -m venv .audit-venv
    source .audit-venv/bin/activate
    python3 -m pip install playwright
    python3 -m playwright install chromium
    python3 scripts/local_template_audit.py "/path/to/Data template"
"""
from __future__ import annotations

import argparse
import getpass
import http.server
import json
import os
import re
import secrets
import socketserver
import sys
import threading
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Friendly check before heavy imports so macOS users get an actionable setup command.
try:
    from playwright.sync_api import Browser, BrowserContext, Error as PlaywrightError, Page, sync_playwright
except ImportError:
    print(
        "\n[Missing dependency / Thiếu thư viện] Playwright is not installed.\n"
        "Chạy các lệnh sau trên macOS / Run on macOS:\n\n"
        "  python3 -m venv .audit-venv\n"
        "  source .audit-venv/bin/activate\n"
        "  python3 -m pip install playwright\n"
        "  python3 -m playwright install chromium\n\n"
        "Sau đó chạy lại script này / Then re-run this script.\n",
        file=sys.stderr,
    )
    raise SystemExit(2)


SUPPORTED_EXTS = {".xlsx", ".xlsm", ".xlsb", ".xls", ".csv", ".tsv", ".txt", ".jrp"}
EXCEL_EXTS = {".xlsx", ".xlsm", ".xlsb", ".xls"}
DELIM_EXTS = {".csv", ".tsv"}
FLAT_FIRST_EXTS = {".jrp", ".txt"}
JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}

TABULATE_STATS = ["N", "Mean", "Std Dev", "Min", "Max", "Range", "Median"]

# Technical tokens that are safe to leave intact inside redacted errors and report schema.
SAFE_TOKENS = frozenset({
    "usl", "lsl", "nominal", "target", "label", "data", "label 2", "data 2",
    "keep all", "keepall", "top case", "bottom case", "top_case", "bottom_case",
    "missing", "and", "or", "rev7_22", "flat", "cmm", "jrp", "grid2d", "xyz",
    "multi_unit", "points", "box plot", "boxplot", "boxplot_mean", "line",
    "multiline", "pass", "fail", "ok", "ng", "csv", "tsv", "xlsx", "xls",
    "xlsm", "xlsb", "txt", "png", "pdf", "pptx", "cpk", "cp", "mean", "std",
    "std dev", "min", "max", "range", "median", "n", "table", "sheet", "column",
    "row", "rows", "cols", "error", "warning", "worker", "main", "wasm",
    "engine", "canvas", "modal", "timeout", "unknown", "invalid", "empty",
    "numeric", "categorical", "continuous", "ordinal", "table1", "table2",
    "both", "measurement", "mapping", "mapping_list", "build_matrix", "cpk_rev722",
    "flatness", "skipped_non_data", "skipped_too_large", "blank_sample",
    "non_numeric", "non_finite", "sentinel_value", "excel_error", "vendor",
    "vendors", "config", "configs", "component", "components", "summary",
    "status", "true", "false", "null", "none", "file", "files", "info",
    "boot", "network", "cross_file", "ui_smoke", "audit", "report", "redacted",
    "local", "roles", "role", "ext", "mode", "chrome", "chromium", "msedge",
    "http", "tabulate", "stack", "chart", "clean", "dedup", "export", "fa",
    "topsub", "auto_map", "map_bm", "bridge", "health", "issues", "overlap",
    "exact", "fuzzy", "matched", "unmatched", "added", "paired", "propagated",
    "valid", "contour", "mesh", "bbox", "console", "page", "external",
    "blocked", "redaction", "post_scrubs", "bytes", "specs", "spec", "count",
    "unit", "units", "groups", "group", "key", "keys", "header", "headers",
    "sheets", "format", "zip", "archive", "workbook", "calamine", "utf-8",
    "utf8", "utf-16", "utf16", "json", "string", "number", "float", "index",
    "length", "found", "failed", "parse", "parsing", "load", "read", "open",
    "missing", "expected", "unexpected", "corrupt", "unsupported", "not",
    "no", "yes", "all", "eof", "bad", "magic", "end", "central", "directory",
    "central directory", "zip archive", "not a zip", "end of central directory",
    "data descriptor", "sheet1", "table_id", "unit_table_id", "mapping_table_id",
    "bm_table_id", "topsub_table_id", "fatp_table_id", "bridged_id", "group_id",
    "run_id", "vendor_id", "file_name", "op", "ping", "aco-wasm", "ok",
    "skip", "skipped", "partial", "note", "notes", "meta", "result", "results",
    "duration", "total", "size", "max", "min", "avg", "pct", "rate", "depth",
    "name", "type", "kind", "size_kb", "ms", "sec", "sha", "id",
})

_RE_POSIX_PATH = re.compile(r"/(?:Users|home|Volumes|private|var|tmp)/[^\s'\"`,;)\]]+")
_RE_WIN_PATH = re.compile(r"[A-Za-z]:\\[^\s'\"`,;)\]]+")
_RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_RE_QUOTED_SINGLE = re.compile(r"'([^'\n]{1,120})'")
_RE_QUOTED_DOUBLE = re.compile(r'"([^"\n]{1,120})"')
_RE_ID_TOKEN = re.compile(r"\b(?=[A-Za-z0-9_-]{6,}\b)(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]+\b")
_RE_FLOAT = re.compile(r"-?\d+\.\d+")
_RE_ANON_TOKEN = re.compile(r"^(?:FILE_\d{3}|SHEET_\d+|S\d+|BM_\d+|CPK_\d+)$", re.I)
_RE_SAFE_QUOTED = re.compile(r"^[+-]?\d+(?:\.\d+)?$|^[\W_]+$|^[a-z0-9_]{1,3}$", re.I)
_RE_STRUCT_ID = re.compile(r"^(?:rev7_22|grid2d|utf-?8|utf-?16(?:le|be)?|iso-?8601|1280x820|16x9|x64|arm64|v\d+)$", re.I)
_RE_TOP_HINT = re.compile(r"(?:^|[^a-z])(?:tc|top[\s_-]*case)(?:[^a-z]|$)", re.I)
_RE_BOT_HINT = re.compile(r"(?:^|[^a-z])(?:bc|bottom[\s_-]*case)(?:[^a-z]|$)", re.I)


class Redactor:
    """Multi-layer privacy redactor that harvests sensitive strings dynamically."""

    def __init__(self, data_dir: Path) -> None:
        self._secrets: set[str] = set()
        self._short_word_secrets: set[str] = set()
        self._compiled_dirty = True
        self._sorted_secrets: list[str] = []
        self._secret_pattern: re.Pattern[str] | None = None
        self._short_pattern: re.Pattern[str] | None = None
        self.post_scrubs = 0

        try:
            user = getpass.getuser()
            if user and user.lower() not in SAFE_TOKENS:
                if len(user) >= 3:
                    self._secrets.add(user)
                elif len(user) >= 2:
                    self._short_word_secrets.add(user)
        except Exception:
            pass

        for p in (Path.home(), data_dir.resolve(), data_dir):
            s = str(p)
            if len(s) >= 4:
                self._secrets.add(s)
        if data_dir.name and len(data_dir.name) >= 3:
            self.harvest(data_dir.name)

    def harvest(self, *values: Any) -> None:
        for val in values:
            if val is None:
                continue
            if isinstance(val, (list, tuple, set)):
                for item in val:
                    self.harvest(item)
                continue
            if isinstance(val, dict):
                for k, v in val.items():
                    self.harvest(k, v)
                continue
            s = str(val).strip()
            if not s or len(s) < 3:
                continue
            low = s.lower()
            if low in SAFE_TOKENS or _RE_ANON_TOKEN.match(s) or _RE_STRUCT_ID.match(s):
                continue
            if s.isdigit():
                continue
            if s not in self._secrets:
                self._secrets.add(s)
                self._compiled_dirty = True
            # Also harvest path/identifier sub-tokens split on slashes or punctuation if meaningful.
            if any(sep in s for sep in ("/", "\\")):
                for part in re.split(r"[/\\]+", s):
                    p = part.strip()
                    if len(p) >= 4 and p.lower() not in SAFE_TOKENS and not _RE_ANON_TOKEN.match(p):
                        if p not in self._secrets:
                            self._secrets.add(p)
                            self._compiled_dirty = True

    def harvest_path(self, rel_path: str) -> None:
        self.harvest(rel_path)
        p = Path(rel_path)
        for part in p.parts:
            self.harvest(part)
            stem = Path(part).stem
            if stem != part:
                self.harvest(stem)

    def _compile(self) -> None:
        if not self._compiled_dirty:
            return
        self._sorted_secrets = sorted(self._secrets, key=len, reverse=True)
        if self._sorted_secrets:
            # Cap single regex size safely if thousands of SNs were harvested.
            if len(self._sorted_secrets) <= 2500:
                escaped = "|".join(re.escape(s) for s in self._sorted_secrets)
                self._secret_pattern = re.compile(escaped, re.I)
            else:
                self._secret_pattern = None
        else:
            self._secret_pattern = None
        if self._short_word_secrets:
            escaped_s = "|".join(re.escape(s) for s in sorted(self._short_word_secrets, key=len, reverse=True))
            self._short_pattern = re.compile(rf"\b(?:{escaped_s})\b", re.I)
        else:
            self._short_pattern = None
        self._compiled_dirty = False

    def _replace_secrets(self, text: str) -> str:
        self._compile()
        out = text
        if self._secret_pattern is not None:
            out = self._secret_pattern.sub("[SECRET]", out)
        elif self._sorted_secrets:
            low_out = out.lower()
            for sec in self._sorted_secrets:
                if sec.lower() in low_out:
                    out = re.sub(re.escape(sec), "[SECRET]", out, flags=re.I)
                    low_out = out.lower()
        if self._short_pattern is not None:
            out = self._short_pattern.sub("[SECRET]", out)
        return out

    def redact_text(self, text: Any, scrub_floats: bool = True) -> str:
        if text is None:
            return ""
        s = str(text)
        if not s:
            return ""
        # Truncate huge raw stack/body dumps first.
        if len(s) > 400:
            s = s[:400] + "…"
        s = _RE_POSIX_PATH.sub("<PATH>", s)
        s = _RE_WIN_PATH.sub("<PATH>", s)
        s = _RE_EMAIL.sub("<EMAIL>", s)
        s = self._replace_secrets(s)

        def _scrub_q(quote: str, m: re.Match[str]) -> str:
            inner = m.group(1).strip()
            low = inner.lower()
            if (
                low in SAFE_TOKENS
                or _RE_ANON_TOKEN.match(inner)
                or _RE_STRUCT_ID.match(inner)
                or _RE_SAFE_QUOTED.match(inner)
                or inner in ("[SECRET]", "<PATH>", "<EMAIL>", "<ID>", "<NUM>", "<REDACTED>")
            ):
                return m.group(0)
            return f"{quote}<REDACTED>{quote}"

        s = _RE_QUOTED_SINGLE.sub(lambda m: _scrub_q("'", m), s)
        s = _RE_QUOTED_DOUBLE.sub(lambda m: _scrub_q('"', m), s)

        def _scrub_id(m: re.Match[str]) -> str:
            tok = m.group(0)
            if _RE_ANON_TOKEN.match(tok) or _RE_STRUCT_ID.match(tok) or tok.lower() in SAFE_TOKENS:
                return tok
            return "<ID>"

        s = _RE_ID_TOKEN.sub(_scrub_id, s)
        if scrub_floats:
            s = _RE_FLOAT.sub("<NUM>", s)
        return s

    def self_audit_scrub(self, serialized: str) -> str:
        """Final gate: guarantee no harvested secret >= 4 chars survives in output."""
        self._compile()
        out = serialized
        checks = [
            s for s in self._sorted_secrets
            if len(s) >= 4 and s.lower() not in SAFE_TOKENS and not _RE_ANON_TOKEN.match(s)
        ]
        # Also catch any raw secret path regardless of length.
        for s in checks:
            if s.lower() in out.lower():
                new_out, n = re.subn(re.escape(s), "[SECRET]", out, flags=re.I)
                if n > 0:
                    self.post_scrubs += n
                    out = new_out
        if self._short_pattern is not None:
            new_out, n = self._short_pattern.subn("[SECRET]", out)
            if n > 0:
                self.post_scrubs += n
                out = new_out
        return out

    def self_audit_scrub_obj(self, obj: Any) -> Any:
        """Recursively scrub all string values in a JSON-like structure without mutating schema keys."""
        if isinstance(obj, dict):
            return {k: self.self_audit_scrub_obj(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.self_audit_scrub_obj(v) for v in obj]
        if isinstance(obj, str):
            return self.self_audit_scrub(obj)
        return obj


def anon_wasm_filename(file_id: str, ext: str, real_name: str, flatness_hint: bool = False) -> str:
    """Return anonymous filename preserving only extension and optional generic tc/bc hint."""
    suffix = ""
    if flatness_hint:
        if _RE_TOP_HINT.search(real_name):
            suffix = "_tc"
        elif _RE_BOT_HINT.search(real_name):
            suffix = "_bc"
    return f"{file_id}{suffix}{ext}"


def is_junk_path(rel_path: Path) -> bool:
    for part in rel_path.parts:
        if part == "__MACOSX" or part in JUNK_NAMES or part.startswith("~$") or part.startswith("."):
            return True
    return False


class _ReusableTCPServer(socketserver.TCPServer):
    allow_reuse_address = True


def _make_handler(html_bytes: bytes, file_registry: dict[str, Path], token: str):
    class _AuditHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html_bytes)
                return

            if parsed.path == "/__local_file__":
                qs = urllib.parse.parse_qs(parsed.query)
                req_tok = (qs.get("token") or [""])[0]
                file_id = (qs.get("id") or [""])[0]
                if not secrets.compare_digest(req_tok, token):
                    self.send_response(403)
                    self.end_headers()
                    return
                fp = file_registry.get(file_id)
                if fp is None or not fp.is_file():
                    self.send_response(404)
                    self.end_headers()
                    return
                data = fp.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return

            self.send_response(404)
            self.end_headers()

    return _AuditHandler


def launch_browser(p: Any) -> tuple[Browser, str]:
    """Launch headless Chromium, falling back to system Chrome/Edge on macOS."""
    attempts: list[tuple[str, dict[str, Any]]] = [
        ("chromium", {"headless": True}),
        ("chrome", {"headless": True, "channel": "chrome"}),
        ("msedge", {"headless": True, "channel": "msedge"}),
    ]
    errors: list[str] = []
    for label, kwargs in attempts:
        try:
            return p.chromium.launch(**kwargs), label
        except PlaywrightError as exc:
            errors.append(f"{label}: {str(exc).splitlines()[0]}")
    print(
        "\n[Browser unavailable / Không mở được trình duyệt headless]\n"
        "Cài Chromium cho Playwright hoặc cài Google Chrome:\n"
        "  python3 -m playwright install chromium\n"
        f"Details: {'; '.join(errors)}\n",
        file=sys.stderr,
    )
    raise SystemExit(2)


def _allowed_url(url: str, base_origin: str) -> bool:
    return (
        url.startswith(base_origin + "/")
        or url == base_origin
        or url.startswith("file:")
        or url.startswith("blob:")
        or url.startswith("data:")
        or url.startswith("about:")
    )


def _open_isolated_context(
    browser: Browser,
    base_origin: str,
    ext_blocked: list[str],
    redactor: Redactor,
    viewport: dict[str, int] | None = None,
) -> tuple[BrowserContext, Page, list[str], list[str]]:
    ctx = browser.new_context(
        viewport=viewport or {"width": 1280, "height": 820},
        accept_downloads=True,
    )

    def _route_guard(route: Any) -> None:
        url = route.request.url
        if _allowed_url(url, base_origin):
            route.continue_()
        else:
            parsed = urllib.parse.urlparse(url)
            label = f"{parsed.scheme}://{parsed.netloc}/<REDACTED>"
            ext_blocked.append(redactor.redact_text(label, scrub_floats=False))
            route.abort()

    ctx.route("**/*", _route_guard)
    page = ctx.new_page()
    console_errs: list[str] = []
    page_errs: list[str] = []
    page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: page_errs.append(str(e)))
    return ctx, page, console_errs, page_errs


_JS_HELPERS = r"""
window.__auditHelpers = {
  async fetchBytes(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error("Local fetch HTTP " + r.status);
    return new Uint8Array(await r.arrayBuffer());
  },
  async execTimed(cmd, bin, timeoutMs) {
    const t0 = performance.now();
    let timer = null;
    try {
      const work = window.AcoEngine.exec(cmd, bin || new Uint8Array(0));
      const guard = new Promise((_, rej) => {
        timer = setTimeout(() => rej(new Error("WASM timeout after " + timeoutMs + "ms")), timeoutMs);
      });
      const res = await Promise.race([work, guard]);
      return { ok: true, ms: +(performance.now() - t0).toFixed(1), meta: res.meta, binLen: res.bin ? res.bin.length : 0, bin: res.bin };
    } catch (err) {
      return { ok: false, ms: +(performance.now() - t0).toFixed(1), error: String(err && err.message ? err.message : err) };
    } finally {
      if (timer) clearTimeout(timer);
    }
  },
  isZipMagic(bin) {
    return !!(bin && bin.length >= 2 && bin[0] === 0x50 && bin[1] === 0x4b);
  },
  pickCols(schema) {
    const cols = (schema && schema.columns) || [];
    const numCols = cols.filter(c => c.dtype === "numeric");
    const catCols = cols.filter(c => c.dtype !== "numeric");
    const specNum = numCols.filter(c => c.spec && (c.spec.lsl != null || c.spec.usl != null || c.spec.nominal != null));
    return {
      colNames: cols.map(c => c.name),
      numNames: numCols.map(c => c.name),
      catNames: catCols.map(c => c.name),
      specCount: specNum.length,
      bestNum: (specNum[0] || numCols[0] || {}).name || null,
      bestCat: (catCols[0] || {}).name || null
    };
  },
  summarizeHealth(issues) {
    const out = {};
    const harvested = [];
    for (const it of (issues || [])) {
      const sev = String(it.severity || "warning").toLowerCase();
      const cat = String(it.category || "unknown").toLowerCase();
      if (!out[sev]) out[sev] = {};
      out[sev][cat] = (out[sev][cat] || 0) + 1;
      if (it.sheet) harvested.push(String(it.sheet));
      if (it.fai_key) harvested.push(String(it.fai_key));
      if (it.col) harvested.push(String(it.col));
    }
    return { counts: out, harvested };
  }
};
"""


def _load_app_page(
    page: Page,
    url: str,
    timeout_ms: int,
) -> tuple[bool, str, str]:
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        page.wait_for_selector("#engine-badge.ok", state="attached", timeout=min(timeout_ms, 20000))
        mode = page.evaluate("() => (window.AcoEngine && window.AcoEngine.mode) || 'unknown'")
        page.evaluate(_JS_HELPERS)
        return True, str(mode), ""
    except Exception as exc:
        return False, "failed", str(exc)


def _file_url(base_origin: str, token: str, file_id: str) -> str:
    return f"{base_origin}/__local_file__?token={urllib.parse.quote(token)}&id={urllib.parse.quote(file_id)}"


def _audit_single_file(
    browser: Browser,
    base_origin: str,
    token: str,
    entry: dict[str, Any],
    max_sheets: int,
    timeout_ms: int,
    ext_blocked: list[str],
    redactor: Redactor,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run isolated WASM audit for a single file. Returns (redacted_record, local_meta)."""
    fid = entry["file_id"]
    ext = entry["ext"]
    real_path: Path = entry["path"]
    mtime_ms = int(real_path.stat().st_mtime * 1000)
    anon_name = anon_wasm_filename(fid, ext, real_path.name, flatness_hint=True)
    anon_plain = anon_wasm_filename(fid, ext, real_path.name, flatness_hint=False)
    url = _file_url(base_origin, token, fid)

    rec: dict[str, Any] = {
        "file_id": fid,
        "ext": ext,
        "size_kb": entry["size_kb"],
        "status": "FAIL",
        "roles": [],
        "steps": {},
        "console_errors": 0,
        "page_errors": 0,
        "errors": [],
    }
    local_meta: dict[str, Any] = {
        "file_id": fid,
        "roles": set(),
        "best_sheet": None,
        "best_header_row": 1,
        "has_key_col": False,
        "has_config_col": False,
        "fa_capable": False,
        "numeric_col_count": 0,
        "vendor_col_count": 0,
    }

    ctx, page, c_errs, p_errs = _open_isolated_context(browser, base_origin, ext_blocked, redactor)
    try:
        ok, mode, boot_err = _load_app_page(page, f"{base_origin}/index.html", timeout_ms)
        if not ok:
            rec["errors"].append(redactor.redact_text(f"Boot failed: {boot_err}"))
            return rec, local_meta

        js_res = page.evaluate(
            """async (cfg) => {
                const H = window.__auditHelpers;
                const T = cfg.timeoutMs;
                const out = {
                    roles: [], steps: {}, errors: [], harvested: [],
                    sheetsSummary: [], bestSheet: null, bestHeaderRow: 1,
                    hasKeyCol: false, hasConfigCol: false, faCapable: false,
                    numericColCount: 0, vendorColCount: 0
                };
                let bytes;
                try {
                    bytes = await H.fetchBytes(cfg.fileUrl);
                } catch (e) {
                    out.errors.push(String(e && e.message ? e.message : e));
                    return out;
                }

                async function runCorePipeline(tableId, rawBytesForFa) {
                    const s = out.steps;
                    const scRes = await H.execTimed({ op: "get_schema", table_id: tableId }, null, T);
                    if (!scRes.ok) { s.schema = { ok: false, error: scRes.error }; return; }
                    const schema = scRes.meta.schema;
                    const picked = H.pickCols(schema);
                    out.harvested.push(...picked.colNames);
                    out.numericColCount = Math.max(out.numericColCount, picked.numNames.length);

                    // 1. detect_keys
                    const dk = await H.execTimed({ op: "detect_keys", table_id: tableId }, null, T);
                    let keyCol = null;
                    if (dk.ok) {
                        keyCol = dk.meta.key_col || dk.meta.unit_key || null;
                        const cfgCol = dk.meta.config_col || null;
                        const vCols = dk.meta.vendor_cols || [];
                        out.hasKeyCol = !!keyCol;
                        out.hasConfigCol = !!cfgCol;
                        out.vendorColCount = vCols.length;
                        out.harvested.push(...vCols);
                        if (keyCol) out.harvested.push(keyCol);
                        if (cfgCol) out.harvested.push(cfgCol);
                        s.detect_keys = {
                            ok: true, ms: dk.ms,
                            has_key: !!keyCol, has_config: !!cfgCol,
                            vendor_col_count: vCols.length
                        };
                        if (vCols.length >= 1 && picked.numNames.length <= 2) {
                            out.roles.push("mapping_list");
                        } else if (keyCol && picked.catNames.length >= picked.numNames.length && picked.numNames.length <= 1) {
                            out.roles.push("mapping_list");
                        }
                        if (picked.numNames.length >= 2) {
                            out.roles.push("measurement");
                        }
                    } else {
                        s.detect_keys = { ok: false, ms: dk.ms, error: dk.error };
                    }

                    // 2. clean_sentinels
                    const cl = await H.execTimed({ op: "clean_sentinels", table_id: tableId, extra_sentinels: "" }, null, T);
                    if (cl.ok) {
                        s.clean = { ok: true, ms: cl.ms, cleaned: cl.meta.total_cleaned || 0 };
                    } else {
                        s.clean = { ok: false, ms: cl.ms, error: cl.error };
                    }

                    // 3. deduplicate
                    if (keyCol) {
                        const dd = await H.execTimed({ op: "deduplicate", table_id: tableId, key_col: keyCol, mode: "Keep last + NG" }, null, T);
                        if (dd.ok) {
                            s.dedup = {
                                ok: true, ms: dd.ms,
                                orig: dd.meta.original_rows, kept: dd.meta.kept_rows, removed: dd.meta.removed_rows
                            };
                        } else {
                            s.dedup = { ok: false, ms: dd.ms, error: dd.error };
                        }
                    }

                    // 4. Multi-Stack 2-level Keep All invariant
                    if (picked.numNames.length >= 4) {
                        const st1 = await H.execTimed({
                            op: "stack", table_id: tableId,
                            stack_cols: picked.numNames.slice(0, 2),
                            label_col: "Label", data_col: "Data",
                            keep_mode: "KeepAll", output_name: "S1"
                        }, null, T);
                        if (st1.ok) {
                            const st2 = await H.execTimed({
                                op: "stack", table_id: st1.meta.table_id,
                                stack_cols: picked.numNames.slice(2, 4),
                                label_col: "Label", data_col: "Data",
                                keep_mode: "KeepAll", output_name: "S2"
                            }, null, T);
                            if (st2.ok) {
                                const sc2 = st2.meta.schema;
                                const names2 = (sc2.columns || []).map(c => c.name);
                                const keptBoth = names2.includes("Label") && names2.includes("Data") && names2.includes("Label 2") && names2.includes("Data 2");
                                const specCnt2 = (sc2.columns || []).filter(c => c.spec && (c.spec.lsl != null || c.spec.usl != null || c.spec.nominal != null)).length;
                                s.stack2 = {
                                    ok: sc2.stack_depth === 2 && keptBoth,
                                    ms: +(st1.ms + st2.ms).toFixed(1),
                                    depth: sc2.stack_depth,
                                    disambiguated: keptBoth,
                                    rows: sc2.row_count,
                                    spec_count: specCnt2
                                };
                            } else {
                                s.stack2 = { ok: false, ms: +(st1.ms + st2.ms).toFixed(1), error: st2.error };
                            }
                        } else {
                            s.stack2 = { ok: false, ms: st1.ms, error: st1.error };
                        }
                    }

                    // 5. query_chart
                    if (picked.bestNum) {
                        const qc = await H.execTimed({
                            op: "query_chart", table_id: tableId,
                            zones: { x: picked.bestCat || undefined, y: picked.bestNum },
                            elements: ["Points", "Box Plot"],
                            show_specs: true
                        }, null, T);
                        if (qc.ok) {
                            s.query_chart = { ok: true, ms: qc.ms, has_specs: picked.specCount > 0, bin_bytes: qc.binLen };
                        } else {
                            s.query_chart = { ok: false, ms: qc.ms, error: qc.error };
                        }
                    }

                    // 6. tabulate
                    if (picked.bestNum) {
                        const tb = await H.execTimed({
                            op: "tabulate", table_id: tableId,
                            row_cols: picked.bestCat ? [picked.bestCat] : [],
                            analysis_cols: [picked.bestNum],
                            stats: cfg.tabStats
                        }, null, T);
                        if (tb.ok) {
                            const r = tb.meta.result || {};
                            s.tabulate = {
                                ok: true, ms: tb.ms,
                                out_rows: (r.rows || []).length,
                                out_cols: (r.headers || []).length
                            };
                        } else {
                            s.tabulate = { ok: false, ms: tb.ms, error: tb.error };
                        }
                    }

                    // 7. detect_report_metrics + slide + quick_graph
                    const dm = await H.execTimed({ op: "detect_report_metrics", table_id: tableId }, null, T);
                    if (dm.ok) {
                        const metrics = dm.meta.metrics || [];
                        const vCols = dm.meta.vendor_columns || [];
                        out.harvested.push(...vCols);
                        const repInfo = {
                            ok: true, ms: dm.ms,
                            detected_groups: metrics.length,
                            vendor_col_count: vCols.length
                        };
                        if (metrics.length > 0) {
                            const m0 = metrics[0];
                            out.harvested.push(m0.key, m0.friendly_title, ...(m0.columns || []), ...(m0.gx_levels || []), ...(m0.gy_levels || []));
                            if (m0.default_group_x) out.harvested.push(m0.default_group_x);
                            if (m0.default_group_y) out.harvested.push(m0.default_group_y);
                            const sl = await H.execTimed({
                                op: "build_report_slide_data", table_id: tableId,
                                metric_key: m0.key,
                                columns: m0.columns || [],
                                group_x: m0.default_group_x || undefined,
                                group_y: m0.default_group_y || undefined,
                                sn_col: keyCol || undefined,
                                gx_subset: (m0.gx_levels || []).slice(0, 4),
                                gy_subset: (m0.gy_levels || []).slice(0, 4)
                            }, null, T);
                            repInfo.slide_ok = sl.ok;
                            repInfo.slide_ms = sl.ms;
                            if (sl.ok) {
                                repInfo.total_units = sl.meta.total_units;
                                repInfo.fail_units = sl.meta.fail_units;
                                repInfo.fail_rate_pct = Math.round((Number(sl.meta.fail_rate_pct) || 0) * 10) / 10;
                            } else {
                                repInfo.slide_error = sl.error;
                            }
                            const qgCols = (m0.columns && m0.columns.length ? m0.columns : picked.numNames).slice(0, 6);
                            const qgs = await H.execTimed({
                                op: "quick_graph_summary", table_id: tableId,
                                columns: qgCols, sn_col: keyCol || undefined
                            }, null, T);
                            if (qgs.ok) out.harvested.push(...(qgs.meta.all_sns || []), ...(qgs.meta.fail_sn_summary || []));
                            const qg1 = await H.execTimed({
                                op: "quick_graph_chart", table_id: tableId,
                                columns: qgCols, chart_kind: "multiline", sn_col: keyCol || undefined
                            }, null, T);
                            const qg2 = await H.execTimed({
                                op: "quick_graph_chart", table_id: tableId,
                                columns: qgCols, chart_kind: "boxplot_mean", sn_col: keyCol || undefined
                            }, null, T);
                            s.quick_graph = {
                                ok: qgs.ok && qg1.ok && qg2.ok,
                                ms: +(qgs.ms + qg1.ms + qg2.ms).toFixed(1),
                                summary_ok: qgs.ok,
                                multiline_ok: qg1.ok,
                                boxplot_ok: qg2.ok
                            };
                        } else if (picked.numNames.length > 0) {
                            const qgCols = picked.numNames.slice(0, 6);
                            const qgs = await H.execTimed({
                                op: "quick_graph_summary", table_id: tableId,
                                columns: qgCols, sn_col: keyCol || undefined
                            }, null, T);
                            if (qgs.ok) out.harvested.push(...(qgs.meta.all_sns || []));
                            s.quick_graph = { ok: qgs.ok, ms: qgs.ms, summary_ok: qgs.ok };
                        }
                        s.report = repInfo;
                    } else {
                        s.report = { ok: false, ms: dm.ms, error: dm.error };
                    }

                    // 8. FA probe on raw bytes
                    if (rawBytesForFa) {
                        const fa = await H.execTimed({
                            op: "fa_add_file", file_name: cfg.anonPlain, file_mtime_ms: cfg.mtimeMs
                        }, rawBytesForFa, T);
                        if (fa.ok && fa.meta.state) {
                            const st = fa.meta.state;
                            const sns = st.sn_order || [];
                            const grps = st.metric_groups || [];
                            out.harvested.push(...sns);
                            for (const g of grps) {
                                out.harvested.push(g.group_id, g.label, ...(g.columns || []));
                            }
                            if (sns.length > 0 && grps.length > 0) {
                                out.faCapable = true;
                                const qp = await H.execTimed({
                                    op: "fa_query_panes",
                                    sns: sns.slice(0, 2),
                                    group_id: grps[0].group_id
                                }, null, T);
                                s.fa = {
                                    ok: qp.ok, ms: +(fa.ms + qp.ms).toFixed(1),
                                    sn_count: sns.length, group_count: grps.length
                                };
                                if (!qp.ok) s.fa.error = qp.error;
                            }
                            await H.execTimed({ op: "fa_clear" }, null, T);
                        }
                    }

                    // 9. Export CSV & XLSX integrity check in memory
                    const ec = await H.execTimed({ op: "export_csv", table_id: tableId, only_visible: false }, null, T);
                    const ex = await H.execTimed({ op: "export_xlsx", table_id: tableId }, null, T);
                    s.exports = {
                        ok: ec.ok && ec.binLen > 0 && ex.ok && ex.binLen > 100 && H.isZipMagic(ex.bin),
                        csv_ok: ec.ok && ec.binLen > 0,
                        csv_bytes: ec.binLen || 0,
                        xlsx_ok: ex.ok && ex.binLen > 100 && H.isZipMagic(ex.bin),
                        xlsx_bytes: ex.binLen || 0,
                        ms: +(ec.ms + ex.ms).toFixed(1)
                    };
                }

                async function runFlatness(fileName) {
                    const fl = await H.execTimed({ op: "flatness_load", file_name: fileName }, bytes, T);
                    if (!fl.ok) {
                        out.steps.flatness = { ok: false, ms: fl.ms, error: fl.error };
                        return false;
                    }
                    const units = fl.meta.units || [];
                    out.harvested.push(...units);
                    const realUnit = units.find(u => u && u !== "Mean (All Units)") || units[0] || "";
                    const fq = await H.execTimed({
                        op: "flatness_query",
                        unit: realUnit,
                        case_type: fl.meta.case_type || "Top Case",
                        nx: fl.meta.default_nx || 6,
                        ny: fl.meta.default_ny || 8,
                        include_3d: true,
                        contour_levels: 6
                    }, null, T);
                    if (fq.ok) {
                        out.roles.push("flatness");
                        out.steps.flatness = {
                            ok: true,
                            ms: +(fl.ms + fq.ms).toFixed(1),
                            mode: fl.meta.mode,
                            case_type: fl.meta.case_type,
                            unit_count: units.filter(u => u !== "Mean (All Units)").length,
                            valid_count: fq.meta.valid_count,
                            contour_count: (fq.meta.contours || []).length,
                            mesh_3d_has_finite: !!(fq.meta.mesh_3d && fq.meta.mesh_3d.has_finite)
                        };
                        return true;
                    }
                    out.steps.flatness = { ok: false, ms: +(fl.ms + fq.ms).toFixed(1), error: fq.error };
                    return false;
                }

                if (cfg.kind === "excel") {
                    const shRes = await H.execTimed({ op: "list_sheets" }, bytes, T);
                    if (!shRes.ok) {
                        out.errors.push(shRes.error);
                        out.steps.list_sheets = { ok: false, ms: shRes.ms, error: shRes.error };
                        return out;
                    }
                    const sheets = shRes.meta.sheets || [];
                    out.harvested.push(...sheets);
                    out.steps.list_sheets = { ok: true, ms: shRes.ms, sheet_count: sheets.length };

                    // Probe 2-part Build Matrix
                    const bmI = await H.execTimed({ op: "inspect_bm" }, bytes, T);
                    if (bmI.ok && bmI.meta.info) {
                        const info = bmI.meta.info;
                        out.harvested.push(...(info.config_names || []), ...(info.components || []), ...(info.sheet_names || []));
                        if (info.has_table1 || info.has_table2 || info.config_count > 0) {
                            out.roles.push("build_matrix");
                            const modes = ["both"];
                            if (info.has_table1) modes.push("table1");
                            if (info.has_table2) modes.push("table2");
                            const bmModes = {};
                            let bmAllOk = true;
                            for (const m of modes) {
                                const bmL = await H.execTimed({ op: "load_bm", name: cfg.fid + "_" + m, mode: m }, bytes, T);
                                if (bmL.ok) {
                                    out.harvested.push(...((bmL.meta.schema && bmL.meta.schema.columns) || []).map(c => c.name));
                                    bmModes[m] = { ok: true, ms: bmL.ms, rows: bmL.meta.schema.row_count, cols: bmL.meta.schema.col_count };
                                } else {
                                    bmAllOk = false;
                                    bmModes[m] = { ok: false, ms: bmL.ms, error: bmL.error };
                                }
                            }
                            out.steps.build_matrix = {
                                ok: bmAllOk,
                                config_count: info.config_count || 0,
                                component_count: info.component_count || 0,
                                modes: bmModes
                            };
                        }
                    }

                    // Probe Rev 7-22 Multi-Vendor CPK
                    const cpkL = await H.execTimed({
                        op: "cpk_load_vendor",
                        vendor_id: cfg.fid, vendor_name: cfg.fid, file_name: cfg.anonPlain
                    }, bytes, T);
                    if (cpkL.ok && cpkL.meta.format_type === "rev7_22" && cpkL.meta.item_count > 0) {
                        out.roles.push("cpk_rev722");
                        out.harvested.push(...(cpkL.meta.sheets_loaded || []));
                        const cmp0 = await H.execTimed({ op: "cpk_get_comparison", match_excel_min_cpk: false }, null, T);
                        const cmp1 = await H.execTimed({ op: "cpk_get_comparison", match_excel_min_cpk: true }, null, T);
                        const expX = await H.execTimed({ op: "cpk_export", format: "xlsx", match_excel_min_cpk: false }, null, T);
                        const expC = await H.execTimed({ op: "cpk_export", format: "csv", match_excel_min_cpk: false }, null, T);
                        const health = cmp0.ok ? H.summarizeHealth(cmp0.meta.health_issues) : { counts: {}, harvested: [] };
                        out.harvested.push(...health.harvested);
                        if (cmp0.ok) {
                            for (const g of (cmp0.meta.groups || [])) {
                                out.harvested.push(g.group_id, g.display_name, g.dim_no, g.point_no, g.source_sheet);
                            }
                        }
                        out.steps.cpk_rev722 = {
                            ok: cmp0.ok && cmp1.ok && expX.ok && H.isZipMagic(expX.bin) && expC.ok && expC.binLen > 0,
                            ms: +(cpkL.ms + cmp0.ms + cmp1.ms + expX.ms + expC.ms).toFixed(1),
                            sheets: (cpkL.meta.sheets_loaded || []).length,
                            items: cpkL.meta.item_count,
                            health_issues: health.counts,
                            xlsx_ok: expX.ok && H.isZipMagic(expX.bin),
                            csv_ok: expC.ok && expC.binLen > 0
                        };
                    }
                    await H.execTimed({ op: "cpk_remove_vendor", vendor_id: "*" }, null, T);

                    // Tabular sheet probe (up to maxSheets)
                    const limit = Math.min(sheets.length, cfg.maxSheets);
                    let bestScore = -1;
                    let bestInfo = null;
                    for (let i = 0; i < limit; i++) {
                        const sh = sheets[i];
                        const shId = "SHEET_" + (i + 1);
                        const prev = await H.execTimed({ op: "preview_excel", sheet: sh, max_rows: 50, max_cols: 30 }, bytes, T);
                        let hdrRow = 1;
                        let prevLim = 0;
                        if (prev.ok) {
                            hdrRow = Math.max(1, Number(prev.meta.suggested_header_row) || 1);
                            const dl = prev.meta.detected_limits;
                            prevLim = Array.isArray(dl) ? dl.length : (dl && typeof dl === "object" ? Object.keys(dl).length : 0);
                        }
                        const ld = await H.execTimed({
                            op: "load_excel", sheet: sh, name: cfg.fid + "_S" + (i + 1),
                            header_row: hdrRow, auto_clean: true, extra_sentinels: ""
                        }, bytes, T);
                        if (!ld.ok) {
                            out.sheetsSummary.push({ sheet_id: shId, ok: false, header_row: hdrRow, error: ld.error });
                            continue;
                        }
                        const sc = ld.meta.schema;
                        const numCnt = (sc.columns || []).filter(c => c.dtype === "numeric").length;
                        const specCnt = (sc.columns || []).filter(c => c.spec && (c.spec.lsl != null || c.spec.usl != null || c.spec.nominal != null)).length;
                        out.harvested.push(...(sc.columns || []).map(c => c.name));
                        out.sheetsSummary.push({
                            sheet_id: shId, ok: true, header_row: hdrRow,
                            rows: sc.row_count, cols: sc.col_count, num_cols: numCnt,
                            specs: specCnt, preview_limits: prevLim,
                            cleaned: ld.meta.cleaned_count || 0, ms: ld.ms
                        });
                        const score = numCnt > 0 ? sc.row_count * numCnt * 10 : sc.row_count * sc.col_count;
                        if (sc.row_count > 0 && sc.col_count >= 2 && score > bestScore) {
                            bestScore = score;
                            bestInfo = { tableId: ld.meta.table_id, sheet: sh, hdrRow, numCnt };
                        }
                    }

                    if (bestInfo) {
                        out.bestSheet = bestInfo.sheet;
                        out.bestHeaderRow = bestInfo.hdrRow;
                        if (bestInfo.numCnt > 0 || !out.roles.length) {
                            await runCorePipeline(bestInfo.tableId, bytes);
                        }
                    }
                    if (!out.roles.includes("build_matrix") && !out.roles.includes("cpk_rev722") && (!bestInfo || bestInfo.numCnt === 0)) {
                        await runFlatness(cfg.anonName);
                    }
                } else if (cfg.kind === "flat_first") {
                    const flatOk = await runFlatness(cfg.anonName);
                    if (!flatOk && cfg.ext === ".txt") {
                        const ld = await H.execTimed({ op: "load_csv", name: cfg.fid, auto_clean: true, extra_sentinels: "" }, bytes, T);
                        if (ld.ok) {
                            const sc = ld.meta.schema;
                            out.steps.load_csv = { ok: true, ms: ld.ms, rows: sc.row_count, cols: sc.col_count, specs: ld.meta.detected_limits_count || 0 };
                            if (sc.row_count > 0 && sc.col_count >= 2) await runCorePipeline(ld.meta.table_id, bytes);
                        } else {
                            out.errors.push(ld.error);
                        }
                    }
                } else {
                    // CSV / TSV
                    const ld = await H.execTimed({ op: "load_csv", name: cfg.fid, auto_clean: true, extra_sentinels: "" }, bytes, T);
                    if (ld.ok) {
                        const sc = ld.meta.schema;
                        out.steps.load_csv = {
                            ok: true, ms: ld.ms, rows: sc.row_count, cols: sc.col_count,
                            specs: ld.meta.detected_limits_count || 0, cleaned: ld.meta.cleaned_count || 0
                        };
                        if (sc.row_count > 0 && sc.col_count >= 2) {
                            await runCorePipeline(ld.meta.table_id, bytes);
                        }
                    } else {
                        out.steps.load_csv = { ok: false, ms: ld.ms, error: ld.error };
                        const flatOk = await runFlatness(cfg.anonName);
                        if (!flatOk) out.errors.push(ld.error);
                    }
                }
                return out;
            }""",
            {
                "fileUrl": url,
                "fid": fid,
                "ext": ext,
                "anonName": anon_name,
                "anonPlain": anon_plain,
                "mtimeMs": mtime_ms,
                "maxSheets": max_sheets,
                "timeoutMs": timeout_ms,
                "tabStats": TABULATE_STATS,
                "kind": (
                    "excel" if ext in EXCEL_EXTS
                    else ("flat_first" if ext in FLAT_FIRST_EXTS else "delim")
                ),
            },
        )

        redactor.harvest(js_res.get("harvested") or [])
        roles = sorted(set(js_res.get("roles") or []))
        rec["roles"] = roles
        local_meta["roles"] = set(roles)
        local_meta["best_sheet"] = js_res.get("bestSheet")
        local_meta["best_header_row"] = js_res.get("bestHeaderRow") or 1
        local_meta["has_key_col"] = bool(js_res.get("hasKeyCol"))
        local_meta["has_config_col"] = bool(js_res.get("hasConfigCol"))
        local_meta["fa_capable"] = bool(js_res.get("faCapable"))
        local_meta["numeric_col_count"] = int(js_res.get("numericColCount") or 0)
        local_meta["vendor_col_count"] = int(js_res.get("vendorColCount") or 0)

        # Redact any error fields inside steps/sheets_summary.
        steps = js_res.get("steps") or {}
        clean_steps: dict[str, Any] = {}
        for sk, sv in steps.items():
            clean_steps[sk] = _redact_obj(sv, redactor)
        rec["steps"] = clean_steps

        sheets_sum = js_res.get("sheetsSummary") or []
        if sheets_sum:
            rec["sheets"] = [_redact_obj(x, redactor) for x in sheets_sum]

        for err in (js_res.get("errors") or []):
            rec["errors"].append(redactor.redact_text(err))

        rec["console_errors"] = len(c_errs)
        rec["page_errors"] = len(p_errs)
        for e in c_errs[:3]:
            rec["errors"].append("console: " + redactor.redact_text(e))
        for e in p_errs[:3]:
            rec["errors"].append("pageerror: " + redactor.redact_text(e))

        any_step_ok = any(isinstance(v, dict) and v.get("ok") is True for v in clean_steps.values())
        any_step_fail = any(isinstance(v, dict) and v.get("ok") is False for v in clean_steps.values())
        # Ignore optional flatness fallback error when another step succeeded cleanly.
        if rec["errors"] or (not any_step_ok):
            rec["status"] = "FAIL"
        elif any_step_fail:
            rec["status"] = "PARTIAL"
        else:
            rec["status"] = "PASS"
    except Exception as exc:
        rec["errors"].append(redactor.redact_text(f"Audit runner exception: {exc}"))
        rec["status"] = "FAIL"
    finally:
        ctx.close()

    return rec, local_meta


def _redact_obj(obj: Any, redactor: Redactor) -> Any:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if k in ("error", "slide_error", "message") and isinstance(v, str):
                out[k] = redactor.redact_text(v)
            else:
                out[k] = _redact_obj(v, redactor)
        return out
    if isinstance(obj, list):
        return [_redact_obj(x, redactor) for x in obj]
    if isinstance(obj, str):
        return redactor.redact_text(obj, scrub_floats=False) if len(obj) > 28 else obj
    return obj


def _load_table_spec(entry: dict[str, Any], meta: dict[str, Any], token: str, base_origin: str) -> dict[str, Any]:
    return {
        "fid": entry["file_id"],
        "ext": entry["ext"],
        "isExcel": entry["ext"] in EXCEL_EXTS,
        "sheet": meta.get("best_sheet"),
        "headerRow": int(meta.get("best_header_row") or 1),
        "fileUrl": _file_url(base_origin, token, entry["file_id"]),
        "mtimeMs": int(entry["path"].stat().st_mtime * 1000),
        "anonPlain": anon_wasm_filename(entry["file_id"], entry["ext"], entry["path"].name, False),
    }


def _run_cross_file_probes(
    browser: Browser,
    base_origin: str,
    token: str,
    entries_by_id: dict[str, dict[str, Any]],
    metas: dict[str, dict[str, Any]],
    timeout_ms: int,
    ext_blocked: list[str],
    redactor: Redactor,
) -> dict[str, Any]:
    cross: dict[str, Any] = {
        "auto_map": [],
        "map_bm": [],
        "cpk_multi_vendor": None,
        "fa_multi_file": None,
        "topsub_bridge": [],
    }

    meas_ids = [fid for fid, m in metas.items() if "measurement" in m["roles"]]
    map_ids = [fid for fid, m in metas.items() if "mapping_list" in m["roles"]]
    bm_ids = [fid for fid, m in metas.items() if "build_matrix" in m["roles"]]
    cpk_ids = [fid for fid, m in metas.items() if "cpk_rev722" in m["roles"]]
    fa_ids = [fid for fid, m in metas.items() if m["fa_capable"]]
    cfg_meas_ids = [fid for fid in meas_ids if metas[fid]["has_config_col"]]

    def _with_page(fn: Any) -> Any:
        ctx, page, _, _ = _open_isolated_context(browser, base_origin, ext_blocked, redactor)
        try:
            ok, _, err = _load_app_page(page, f"{base_origin}/index.html", timeout_ms)
            if not ok:
                return {"ok": False, "error": redactor.redact_text(err)}
            return fn(page)
        finally:
            ctx.close()

    # 1. Auto-Map (up to 3 measurement x 3 mapping candidates)
    for uid in meas_ids[:3]:
        for mid in map_ids[:3]:
            if uid == mid:
                continue
            u_spec = _load_table_spec(entries_by_id[uid], metas[uid], token, base_origin)
            m_spec = _load_table_spec(entries_by_id[mid], metas[mid], token, base_origin)

            def _do_map(page: Page, us: dict[str, Any] = u_spec, ms: dict[str, Any] = m_spec) -> dict[str, Any]:
                return page.evaluate(
                    """async ({us, ms, T}) => {
                        const H = window.__auditHelpers;
                        async function loadOne(s) {
                            const b = await H.fetchBytes(s.fileUrl);
                            if (s.isExcel) {
                                return await H.execTimed({ op: "load_excel", sheet: s.sheet || undefined, name: s.fid, header_row: s.headerRow, auto_clean: true }, b, T);
                            }
                            return await H.execTimed({ op: "load_csv", name: s.fid, auto_clean: true }, b, T);
                        }
                        const lu = await loadOne(us);
                        const lm = await loadOne(ms);
                        if (!lu.ok || !lm.ok) return { ok: false, error: lu.error || lm.error };
                        const dk = await H.execTimed({ op: "detect_keys", unit_table_id: lu.meta.table_id, mapping_table_id: lm.meta.table_id }, null, T);
                        if (!dk.ok) return { ok: false, error: dk.error };
                        const exact = await H.execTimed({
                            op: "auto_map", unit_table_id: lu.meta.table_id, mapping_table_id: lm.meta.table_id,
                            fuzzy: false, fuzzy_threshold: 85
                        }, null, T);
                        const fuzzy = await H.execTimed({
                            op: "auto_map", unit_table_id: lu.meta.table_id, mapping_table_id: lm.meta.table_id,
                            fuzzy: true, fuzzy_threshold: 85
                        }, null, T);
                        const harvested = [];
                        if (exact.ok) harvested.push(...(exact.meta.mapped_columns || []));
                        if (fuzzy.ok) harvested.push(...(fuzzy.meta.mapped_columns || []));
                        const best = (fuzzy.ok && (!exact.ok || (fuzzy.meta.matched_rows || 0) >= (exact.meta.matched_rows || 0))) ? fuzzy : exact;
                        if (!best.ok) return { ok: false, error: best.error, harvested };
                        return {
                            ok: true,
                            ms: best.ms,
                            exact_ok: exact.ok,
                            fuzzy_ok: fuzzy.ok,
                            matched_rows: best.meta.matched_rows || 0,
                            unmatched_rows: best.meta.unmatched_rows || 0,
                            exact_matches: best.meta.exact_matches || 0,
                            fuzzy_matches: best.meta.fuzzy_matches || 0,
                            match_rate_pct: Math.round((Number(best.meta.match_rate_pct) || 0) * 10) / 10,
                            added_col_count: (best.meta.mapped_columns || []).length,
                            harvested
                        };
                    }""",
                    {"us": us, "ms": ms, "T": timeout_ms},
                )

            res = _with_page(_do_map)
            redactor.harvest(res.pop("harvested", []))
            res["unit_file"] = uid
            res["mapping_file"] = mid
            cross["auto_map"].append(_redact_obj(res, redactor))

    # 2. Build Matrix Join (up to 3 cfg measurements x 2 BM files)
    for uid in cfg_meas_ids[:3]:
        for bid in bm_ids[:2]:
            u_spec = _load_table_spec(entries_by_id[uid], metas[uid], token, base_origin)
            b_spec = _load_table_spec(entries_by_id[bid], metas[bid], token, base_origin)

            def _do_bm(page: Page, us: dict[str, Any] = u_spec, bs: dict[str, Any] = b_spec) -> dict[str, Any]:
                return page.evaluate(
                    """async ({us, bs, T}) => {
                        const H = window.__auditHelpers;
                        const ub = await H.fetchBytes(us.fileUrl);
                        const lu = us.isExcel
                            ? await H.execTimed({ op: "load_excel", sheet: us.sheet || undefined, name: us.fid, header_row: us.headerRow, auto_clean: true }, ub, T)
                            : await H.execTimed({ op: "load_csv", name: us.fid, auto_clean: true }, ub, T);
                        const bb = await H.fetchBytes(bs.fileUrl);
                        const lb = await H.execTimed({ op: "load_bm", name: bs.fid, mode: "both" }, bb, T);
                        if (!lu.ok || !lb.ok) return { ok: false, error: lu.error || lb.error };
                        const mp = await H.execTimed({ op: "map_bm", table_id: lu.meta.table_id, bm_table_id: lb.meta.table_id }, null, T);
                        if (!mp.ok) return { ok: false, error: mp.error };
                        return {
                            ok: true, ms: mp.ms,
                            matched_rows: mp.meta.matched_rows || 0,
                            unmatched_rows: mp.meta.unmatched_rows || 0,
                            match_rate_pct: Math.round((Number(mp.meta.match_rate_pct) || 0) * 10) / 10,
                            added_col_count: (mp.meta.bm_columns || []).length,
                            harvested: mp.meta.bm_columns || []
                        };
                    }""",
                    {"us": us, "bs": bs, "T": timeout_ms},
                )

            res = _with_page(_do_bm)
            redactor.harvest(res.pop("harvested", []))
            res["unit_file"] = uid
            res["bm_file"] = bid
            cross["map_bm"].append(_redact_obj(res, redactor))

    # 3. Multi-Vendor CPK Comparison
    if len(cpk_ids) >= 2:
        specs = [_load_table_spec(entries_by_id[cid], metas[cid], token, base_origin) for cid in cpk_ids[:6]]

        def _do_cpk(page: Page) -> dict[str, Any]:
            return page.evaluate(
                """async ({specs, T}) => {
                    const H = window.__auditHelpers;
                    const harvested = [];
                    let loaded = 0;
                    for (const s of specs) {
                        const b = await H.fetchBytes(s.fileUrl);
                        const r = await H.execTimed({ op: "cpk_load_vendor", vendor_id: s.fid, vendor_name: s.fid, file_name: s.anonPlain }, b, T);
                        if (r.ok) { loaded++; harvested.push(...(r.meta.sheets_loaded || [])); }
                    }
                    const c0 = await H.execTimed({ op: "cpk_get_comparison", match_excel_min_cpk: false }, null, T);
                    const c1 = await H.execTimed({ op: "cpk_get_comparison", match_excel_min_cpk: true }, null, T);
                    const ex = await H.execTimed({ op: "cpk_export", format: "xlsx", match_excel_min_cpk: false }, null, T);
                    const health = c0.ok ? H.summarizeHealth(c0.meta.health_issues) : { counts: {}, harvested: [] };
                    harvested.push(...health.harvested);
                    return {
                        ok: loaded >= 2 && c0.ok && c1.ok && ex.ok && H.isZipMagic(ex.bin),
                        vendor_count: loaded,
                        sheet_count: c0.ok ? (c0.meta.sheets || []).length : 0,
                        group_count: c0.ok ? (c0.meta.groups || []).length : 0,
                        health_issue_summary: health.counts,
                        xlsx_bytes: ex.binLen || 0,
                        harvested
                    };
                }""",
                {"specs": specs, "T": timeout_ms},
            )

        res = _with_page(_do_cpk)
        redactor.harvest(res.pop("harvested", []))
        res["files"] = cpk_ids[:6]
        cross["cpk_multi_vendor"] = _redact_obj(res, redactor)

    # 4. Multi-File Batch FA Overlap
    if len(fa_ids) >= 2:
        specs = [_load_table_spec(entries_by_id[fid], metas[fid], token, base_origin) for fid in fa_ids[:6]]

        def _do_fa_clean(page: Page) -> dict[str, Any]:
            return page.evaluate(
                """async ({specs, T}) => {
                    const H = window.__auditHelpers;
                    const harvested = [];
                    let loaded = 0;
                    let lastState = null;
                    for (const s of specs) {
                        const b = await H.fetchBytes(s.fileUrl);
                        const r = await H.execTimed({ op: "fa_add_file", file_name: s.anonPlain, file_mtime_ms: s.mtimeMs }, b, T);
                        if (r.ok) { loaded++; lastState = r.meta.state; }
                    }
                    if (!lastState) return { ok: false, file_count: loaded, overlap_sn_count: 0, harvested };
                    const sns = lastState.sn_order || [];
                    const runsBySn = lastState.runs_by_sn || {};
                    const grps = lastState.metric_groups || [];
                    harvested.push(...sns);
                    const overlap = sns.filter(sn => (runsBySn[sn] || []).length >= 2);
                    let panesOk = false;
                    let csvOk = false;
                    if (overlap.length > 0 && grps.length > 0) {
                        const qp = await H.execTimed({ op: "fa_query_panes", sns: overlap.slice(0, 2), group_id: grps[0].group_id }, null, T);
                        panesOk = qp.ok;
                        const ex = await H.execTimed({ op: "fa_export_csv", sns: overlap.slice(0, 2), group_id: grps[0].group_id }, null, T);
                        csvOk = ex.ok && ex.binLen > 0;
                    }
                    await H.execTimed({ op: "fa_clear" }, null, T);
                    return {
                        ok: loaded >= 2 && (overlap.length === 0 || (panesOk && csvOk)),
                        file_count: loaded,
                        total_sn_count: sns.length,
                        overlap_sn_count: overlap.length,
                        group_count: grps.length,
                        panes_ok: panesOk,
                        csv_ok: csvOk,
                        harvested
                    };
                }""",
                {"specs": specs, "T": timeout_ms},
            )

        res = _with_page(_do_fa_clean)
        redactor.harvest(res.pop("harvested", []))
        res["files"] = fa_ids[:6]
        cross["fa_multi_file"] = _redact_obj(res, redactor)

    # 5. TopSub <-> FATP Bridge (up to 6 combinations)
    if len(meas_ids) >= 2 and len(map_ids) >= 1:
        combos: list[tuple[str, str, str]] = []
        for i, ts_id in enumerate(meas_ids[:4]):
            for j, fp_id in enumerate(meas_ids[:4]):
                if i == j:
                    continue
                for mp_id in map_ids[:2]:
                    if mp_id in (ts_id, fp_id):
                        continue
                    combos.append((ts_id, fp_id, mp_id))
                    if len(combos) >= 6:
                        break
                if len(combos) >= 6:
                    break
            if len(combos) >= 6:
                break

        for ts_id, fp_id, mp_id in combos:
            ts_s = _load_table_spec(entries_by_id[ts_id], metas[ts_id], token, base_origin)
            fp_s = _load_table_spec(entries_by_id[fp_id], metas[fp_id], token, base_origin)
            mp_s = _load_table_spec(entries_by_id[mp_id], metas[mp_id], token, base_origin)

            def _do_ts(page: Page, ts: dict[str, Any] = ts_s, fp: dict[str, Any] = fp_s, mp: dict[str, Any] = mp_s) -> dict[str, Any]:
                return page.evaluate(
                    """async ({ts, fp, mp, T}) => {
                        const H = window.__auditHelpers;
                        async function ld(s) {
                            const b = await H.fetchBytes(s.fileUrl);
                            return s.isExcel
                                ? await H.execTimed({ op: "load_excel", sheet: s.sheet || undefined, name: s.fid, header_row: s.headerRow, auto_clean: true }, b, T)
                                : await H.execTimed({ op: "load_csv", name: s.fid, auto_clean: true }, b, T);
                        }
                        const lt = await ld(ts);
                        const lf = await ld(fp);
                        const lm = await ld(mp);
                        if (!lt.ok || !lf.ok || !lm.ok) return { ok: false, error: lt.error || lf.error || lm.error };
                        const br = await H.execTimed({
                            op: "topsub_bridge",
                            topsub_table_id: lt.meta.table_id,
                            fatp_table_id: lf.meta.table_id,
                            mapping_table_id: lm.meta.table_id,
                            fuzzy: true,
                            fuzzy_threshold: 85.0
                        }, null, T);
                        if (!br.ok) return { ok: false, error: br.error };
                        const m = br.meta;
                        const harvested = [];
                        for (const p of (m.paired_columns || [])) {
                            harvested.push(p.label, p.topsub_col, p.fatp_col);
                        }
                        for (const [k, v] of Object.entries(m.sn_aliases || {})) harvested.push(k, v);
                        for (const f of (m.fail_sns || [])) harvested.push(f.fatp_sn, f.unit_key, ...(f.failed_points || []));
                        harvested.push(...(m.vendor_cols || []));

                        let propagatedSpecs = 0;
                        let toTableOk = null;
                        if ((m.matched_units || 0) > 0 && (m.paired_columns || []).length > 0) {
                            const tt = await H.execTimed({ op: "topsub_to_table", bridged_id: m.bridged_id }, null, T);
                            toTableOk = tt.ok;
                            if (tt.ok && tt.meta.schema) {
                                propagatedSpecs = (tt.meta.schema.columns || []).filter(c => c.spec && (c.spec.lsl != null || c.spec.usl != null || c.spec.nominal != null)).length;
                            }
                        }
                        return {
                            ok: true,
                            ms: br.ms,
                            matched_units: m.matched_units || 0,
                            fuzzy_matches: m.fuzzy_matches || 0,
                            paired_column_count: (m.paired_columns || []).length,
                            topsub_only: m.topsub_only || 0,
                            fatp_only: m.fatp_only || 0,
                            fail_sn_count: (m.fail_sns || []).length,
                            alias_count: Object.keys(m.sn_aliases || {}).length,
                            vendor_col_count: (m.vendor_cols || []).length,
                            to_table_ok: toTableOk,
                            propagated_spec_count: propagatedSpecs,
                            harvested
                        };
                    }""",
                    {"ts": ts, "fp": fp, "mp": mp, "T": timeout_ms},
                )

            res = _with_page(_do_ts)
            redactor.harvest(res.pop("harvested", []))
            res["topsub_file"] = ts_id
            res["fatp_file"] = fp_id
            res["mapping_file"] = mp_id
            cross["topsub_bridge"].append(_redact_obj(res, redactor))

    return cross


def _run_ui_smoke(
    browser: Browser,
    base_origin: str,
    entries_by_id: dict[str, dict[str, Any]],
    metas: dict[str, dict[str, Any]],
    timeout_ms: int,
    ext_blocked: list[str],
    redactor: Redactor,
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    role_pick = {
        "measurement": next((fid for fid, m in metas.items() if "measurement" in m["roles"]), None),
        "cpk_rev722": next((fid for fid, m in metas.items() if "cpk_rev722" in m["roles"]), None),
        "flatness": next((fid for fid, m in metas.items() if "flatness" in m["roles"]), None),
        "fa": next((fid for fid, m in metas.items() if m["fa_capable"]), None),
    }

    for role, fid in role_pick.items():
        if not fid:
            continue
        fp = entries_by_id[fid]["path"]
        is_excel = entries_by_id[fid]["ext"] in EXCEL_EXTS
        ctx, page, c_errs, p_errs = _open_isolated_context(
            browser, base_origin, ext_blocked, redactor, viewport={"width": 1280, "height": 820}
        )
        r: dict[str, Any] = {
            "file_id": fid,
            "ok": False,
            "console_errors_count": 0,
            "page_errors_count": 0,
            "errors": [],
        }
        try:
            ok, _, err = _load_app_page(page, f"{base_origin}/index.html", timeout_ms)
            if not ok:
                r["errors"].append(redactor.redact_text(err))
                results[role] = r
                continue

            if role == "measurement":
                page.locator("#file-input").set_input_files(str(fp))
                if is_excel:
                    page.wait_for_selector("#modal-backdrop.open #preview-btn-load", timeout=min(timeout_ms, 20000))
                    page.locator("#preview-btn-load").click()
                    page.wait_for_selector("#modal-backdrop.open", state="detached", timeout=min(timeout_ms, 20000))
                page.wait_for_function(
                    "() => window.Aco && window.Aco.state && window.Aco.state.schema && window.Aco.state.schema.row_count > 0",
                    timeout=min(timeout_ms, 20000),
                )
                page.locator('.navtab[data-tab="data"]').click()
                page.wait_for_selector(".vtable-grid-row", timeout=10000)
                grid_rows = page.locator(".vtable-grid-row").count()

                page.locator('.navtab[data-tab="graph"]').click()
                page.wait_for_timeout(150)
                # Ensure X/Y are plotted if empty
                page.evaluate(
                    """async () => {
                        if (window.Aco.state && window.Aco.state.schema && window.Aco.refreshChart) {
                            const cols = window.Aco.state.schema.columns || [];
                            const num = cols.find(c => c.dtype === 'numeric');
                            const cat = cols.find(c => c.dtype !== 'numeric');
                            if (window.Aco.state.zones && !window.Aco.state.zones.y && num) {
                                window.Aco.state.zones.y = num.name;
                                if (cat) window.Aco.state.zones.x = cat.name;
                                await window.Aco.refreshChart();
                            }
                        }
                    }"""
                )
                page.wait_for_timeout(180)
                gb_box = page.locator("#gb-canvas-static").bounding_box()

                page.locator('.navtab[data-tab="tabulate"]').click()
                page.wait_for_timeout(120)

                page.locator('.navtab[data-tab="report"]').click()
                page.wait_for_selector("#rpt-btn-detect", timeout=10000)
                page.locator("#rpt-btn-detect").click()
                page.wait_for_timeout(200)

                page.locator('.navtab[data-tab="quickgraph"]').click()
                page.wait_for_timeout(150)
                qg_box = page.locator("#qg-canvas-static").bounding_box()

                r["grid_rows_rendered"] = grid_rows
                r["gb_canvas_ok"] = bool(gb_box and gb_box["width"] > 100 and gb_box["height"] > 100)
                r["qg_canvas_ok"] = bool(qg_box and qg_box["width"] > 100 and qg_box["height"] > 100)
                r["ok"] = grid_rows > 0 and r["gb_canvas_ok"] and len(c_errs) == 0 and len(p_errs) == 0

            elif role == "cpk_rev722":
                page.locator('.navtab[data-tab="cpk"]').click()
                page.wait_for_selector("#cpk-file-inp", state="attached", timeout=10000)
                page.locator("#cpk-file-inp").set_input_files(str(fp))
                page.wait_for_function(
                    "() => window.Aco.cpkApi && window.Aco.cpkApi.getData() && window.Aco.cpkApi.getData().vendors.length >= 1",
                    timeout=min(timeout_ms, 20000),
                )
                box = page.locator("#cpk-canvas").bounding_box()
                r["canvas_ok"] = bool(box and box["width"] > 150 and box["height"] > 100)
                r["ok"] = r["canvas_ok"] and len(c_errs) == 0 and len(p_errs) == 0

            elif role == "flatness":
                page.locator('.navtab[data-tab="flatness"]').click()
                page.wait_for_selector("#flt-file-inp", state="attached", timeout=10000)
                page.locator("#flt-file-inp").set_input_files(str(fp))
                page.wait_for_function(
                    "() => document.querySelectorAll('#flt-unit option').length >= 1",
                    timeout=min(timeout_ms, 20000),
                )
                box2 = page.locator("#flt-canvas").bounding_box()
                page.locator("#flt-mode-3d").click()
                page.wait_for_timeout(180)
                box3 = page.locator("#flt-canvas").bounding_box()
                r["canvas_2d_ok"] = bool(box2 and box2["width"] > 150 and box2["height"] > 100)
                r["canvas_3d_ok"] = bool(box3 and box3["width"] > 150 and box3["height"] > 100)
                r["ok"] = r["canvas_2d_ok"] and r["canvas_3d_ok"] and len(c_errs) == 0 and len(p_errs) == 0

            elif role == "fa":
                page.locator('.navtab[data-tab="fa"]').click()
                page.wait_for_selector("#fa-file-inp", state="attached", timeout=10000)
                page.locator("#fa-file-inp").set_input_files(str(fp))
                page.wait_for_function(
                    "() => window.Aco.faApi && window.Aco.faApi.getState() && (window.Aco.faApi.getState().file_names || []).length >= 1",
                    timeout=min(timeout_ms, 20000),
                )
                st_len = page.evaluate("() => (window.Aco.faApi.getState().sn_order || []).length")
                r["sn_count_loaded"] = st_len
                r["ok"] = st_len > 0 and len(c_errs) == 0 and len(p_errs) == 0

        except Exception as exc:
            r["errors"].append(redactor.redact_text(str(exc)))
        finally:
            r["console_errors_count"] = len(c_errs)
            r["page_errors_count"] = len(p_errs)
            for e in c_errs[:3]:
                r["errors"].append("console: " + redactor.redact_text(e))
            for e in p_errs[:3]:
                r["errors"].append("pageerror: " + redactor.redact_text(e))
            ctx.close()
        results[role] = r

    return results


def _render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = [
        "# Auto Charting Tool — Redacted Local Template Audit",
        "",
        "> **Privacy notice:** Keep `LOCAL_ONLY_DO_NOT_SHARE_map.json` strictly on your local machine.",
        "> Review this file briefly before sharing. Zero raw SNs, column names, vendor names, paths, or measurement values are included.",
        "",
        f"- **Timestamp (UTC):** {report['meta']['timestamp_utc']}",
        f"- **Bundle size:** {report['meta']['html_size_mb']} MB",
        f"- **File URI boot:** `{'PASS' if report['boot']['file_uri_ok'] else 'FAIL'}` (mode: `{report['boot']['file_uri_mode']}`)",
        f"- **Localhost boot:** `{'PASS' if report['boot']['http_ok'] else 'FAIL'}` (mode: `{report['boot']['http_mode']}`)",
        f"- **External requests blocked:** `{report['network']['external_requests_blocked']}`",
        f"- **Post-audit redaction scrubs:** `{report['meta']['redaction_post_scrubs']}`",
        f"- **Summary:** {report['summary']['pass']} PASS · {report['summary']['partial']} PARTIAL · {report['summary']['fail']} FAIL · {report['summary']['skipped']} SKIPPED (total {report['summary']['total_files']})",
        "",
        "## Per-File Results",
        "",
        "| ID | Ext | Size (KB) | Status | Roles | Key Checks | Notes |",
        "| --- | --- | ---: | --- | --- | --- | --- |",
    ]

    for f in report["files"]:
        roles = ", ".join(f["roles"]) or "—"
        checks: list[str] = []
        steps = f.get("steps") or {}
        if "build_matrix" in steps:
            bm = steps["build_matrix"]
            checks.append(f"BM({'OK' if bm.get('ok') else 'FAIL'}: {bm.get('config_count', 0)}cfg/{bm.get('component_count', 0)}cmp)")
        if "cpk_rev722" in steps:
            cp = steps["cpk_rev722"]
            checks.append(f"CPK({'OK' if cp.get('ok') else 'FAIL'}: {cp.get('sheets', 0)}sh/{cp.get('items', 0)}it)")
        if "flatness" in steps and steps["flatness"].get("ok"):
            fl = steps["flatness"]
            checks.append(f"Flat({fl.get('mode')}/{fl.get('case_type')}: {fl.get('valid_count', 0)}pt, 3D={fl.get('mesh_3d_has_finite')})")
        if "stack2" in steps:
            st = steps["stack2"]
            checks.append(f"Stack2({'OK' if st.get('ok') else 'FAIL'}: d={st.get('depth')})")
        if "query_chart" in steps:
            checks.append(f"Chart({'OK' if steps['query_chart'].get('ok') else 'FAIL'})")
        if "tabulate" in steps:
            checks.append(f"Tab({'OK' if steps['tabulate'].get('ok') else 'FAIL'})")
        if "report" in steps:
            checks.append(f"Rpt({steps['report'].get('detected_groups', 0)}g)")
        if "exports" in steps:
            checks.append(f"Exp({'OK' if steps['exports'].get('ok') else 'FAIL'})")
        if f.get("sheets"):
            ok_sh = sum(1 for s in f["sheets"] if s.get("ok"))
            checks.append(f"Sheets({ok_sh}/{len(f['sheets'])})")
        notes = "; ".join(f.get("errors") or [])[:120].replace("|", "/") or "—"
        lines.append(
            f"| {f['file_id']} | `{f['ext']}` | {f['size_kb']} | **{f['status']}** | {roles} | {' · '.join(checks) or '—'} | {notes} |"
        )

    lines.extend(["", "## Cross-File Probes", ""])
    cf = report["cross_file"]
    if cf["auto_map"]:
        lines.append("### Auto-Map")
        for x in cf["auto_map"]:
            lines.append(
                f"- `{x['unit_file']}` × `{x['mapping_file']}`: "
                + (f"OK ({x['match_rate_pct']}%, matched={x['matched_rows']}, fuzzy={x['fuzzy_matches']}, +{x['added_col_count']} cols)"
                   if x.get("ok") else f"FAIL ({x.get('error', '')})")
            )
    if cf["map_bm"]:
        lines.append("### Build Matrix Join")
        for x in cf["map_bm"]:
            lines.append(
                f"- `{x['unit_file']}` × `{x['bm_file']}`: "
                + (f"OK ({x['match_rate_pct']}%, matched={x['matched_rows']}, +{x['added_col_count']} cols)"
                   if x.get("ok") else f"FAIL ({x.get('error', '')})")
            )
    if cf["cpk_multi_vendor"]:
        c = cf["cpk_multi_vendor"]
        lines.append(
            f"### Multi-Vendor CPK\n- `{'OK' if c.get('ok') else 'FAIL'}`: "
            f"{c.get('vendor_count', 0)} vendors, {c.get('sheet_count', 0)} sheets, {c.get('group_count', 0)} groups, "
            f"health={json.dumps(c.get('health_issue_summary', {}), sort_keys=True)}"
        )
    if cf["fa_multi_file"]:
        fa = cf["fa_multi_file"]
        lines.append(
            f"### Multi-File Batch FA\n- `{'OK' if fa.get('ok') else 'FAIL'}`: "
            f"{fa.get('file_count', 0)} files, {fa.get('overlap_sn_count', 0)}/{fa.get('total_sn_count', 0)} overlapping SNs, "
            f"panes={fa.get('panes_ok')}, csv={fa.get('csv_ok')}"
        )
    if cf["topsub_bridge"]:
        lines.append("### TopSub ↔ FATP Bridge")
        for x in cf["topsub_bridge"]:
            lines.append(
                f"- `{x['topsub_file']}` / `{x['fatp_file']}` / `{x['mapping_file']}`: "
                + (f"OK (matched={x['matched_units']}, fuzzy={x['fuzzy_matches']}, paired={x['paired_column_count']}, specs={x['propagated_spec_count']})"
                   if x.get("ok") else f"FAIL ({x.get('error', '')})")
            )

    lines.extend(["", "## UI Smoke Pass (1280×820)", ""])
    if not report["ui_smoke"]:
        lines.append("- Skipped.")
    else:
        for role, info in report["ui_smoke"].items():
            err_txt = "; ".join(info.get("errors") or [])[:120]
            lines.append(
                f"- **{role}** (`{info['file_id']}`): `{'PASS' if info.get('ok') else 'FAIL'}` "
                f"(console_err={info.get('console_errors_count', 0)}, page_err={info.get('page_errors_count', 0)})"
                + (f" — {err_txt}" if err_txt else "")
            )

    if report["network"]["blocked_samples"]:
        lines.extend(["", "## Blocked External Requests", ""])
        for u in report["network"]["blocked_samples"][:10]:
            lines.append(f"- `{u}`")

    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Offline zero-leak Playwright audit runner for Auto Charting Tool Web Edition."
    )
    ap.add_argument("data_dir_pos", nargs="?", help="Path to local template folder (read-only).")
    ap.add_argument("--data-dir", dest="data_dir_opt", help="Path to local template folder (read-only).")
    ap.add_argument(
        "--html",
        default=str(Path(__file__).resolve().parents[1] / "docs" / "index.html"),
        help="Path to single-file docs/index.html.",
    )
    ap.add_argument("--out-dir", default="./audit_output", help="Directory to write redacted reports.")
    ap.add_argument("--timeout", type=int, default=45, help="Per-step timeout in seconds.")
    ap.add_argument("--max-file-mb", type=float, default=120.0, help="Skip files larger than this MB.")
    ap.add_argument("--max-sheets", type=int, default=8, help="Max Excel sheets probed per file.")
    ap.add_argument("--skip-ui", action="store_true", help="Skip DOM/Canvas UI smoke pass.")
    args = ap.parse_args(argv)
    raw_dir = args.data_dir_opt or args.data_dir_pos
    if not raw_dir:
        ap.error("Provide data_dir positional argument or --data-dir PATH.")
    args.data_dir = Path(raw_dir).expanduser().resolve()
    args.html = Path(args.html).expanduser().resolve()
    args.out_dir = Path(args.out_dir).expanduser().resolve()
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if not args.data_dir.is_dir():
        print(f"ERROR: data directory not found: {args.data_dir}", file=sys.stderr)
        return 1
    if not args.html.is_file():
        print(f"ERROR: HTML bundle not found: {args.html}", file=sys.stderr)
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    html_bytes = args.html.read_bytes()
    timeout_ms = max(5, args.timeout) * 1000
    redactor = Redactor(args.data_dir)

    # Deterministic recursive scan (read-only).
    all_files: list[Path] = []
    for root, dirs, files in os.walk(args.data_dir):
        dirs[:] = sorted(d for d in dirs if d != "__MACOSX" and not d.startswith("."))
        for fname in sorted(files):
            p = Path(root) / fname
            rel = p.relative_to(args.data_dir)
            if is_junk_path(rel):
                continue
            all_files.append(p)

    file_registry: dict[str, Path] = {}
    local_map: dict[str, str] = {}
    entries: list[dict[str, Any]] = []
    skipped_records: list[dict[str, Any]] = []
    max_bytes = int(args.max_file_mb * 1024 * 1024)

    for idx, fp in enumerate(all_files, start=1):
        rel_str = fp.relative_to(args.data_dir).as_posix()
        fid = f"FILE_{idx:03d}"
        local_map[fid] = rel_str
        redactor.harvest_path(rel_str)
        ext = fp.suffix.lower() or "(none)"
        size_bytes = fp.stat().st_size
        size_kb = round(size_bytes / 1024.0, 1)

        if ext not in SUPPORTED_EXTS:
            skipped_records.append({
                "file_id": fid, "ext": ext, "size_kb": size_kb,
                "status": "SKIPPED_NON_DATA", "roles": [], "steps": {},
                "console_errors": 0, "page_errors": 0, "errors": [],
            })
            continue
        if size_bytes > max_bytes:
            skipped_records.append({
                "file_id": fid, "ext": ext, "size_kb": size_kb,
                "status": "SKIPPED_TOO_LARGE", "roles": [], "steps": {},
                "console_errors": 0, "page_errors": 0, "errors": [],
            })
            continue

        file_registry[fid] = fp
        entries.append({"file_id": fid, "ext": ext, "size_kb": size_kb, "path": fp})

    # Write local-only mapping immediately (NEVER included in redacted report).
    map_path = args.out_dir / "LOCAL_ONLY_DO_NOT_SHARE_map.json"
    map_path.write_text(json.dumps(local_map, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    token = secrets.token_hex(16)
    handler = _make_handler(html_bytes, file_registry, token)
    ext_blocked: list[str] = []

    with _ReusableTCPServer(("127.0.0.1", 0), handler) as httpd:
        port = httpd.server_address[1]
        base_origin = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as p:
                browser, browser_kind = launch_browser(p)
                try:
                    # Boot smoke 1: direct file:// URI
                    ctx_f, page_f, _, _ = _open_isolated_context(browser, base_origin, ext_blocked, redactor)
                    try:
                        f_ok, f_mode, _ = _load_app_page(page_f, args.html.as_uri(), timeout_ms)
                    finally:
                        ctx_f.close()

                    # Boot smoke 2: 127.0.0.1 loopback + WASM ping
                    ctx_h, page_h, _, _ = _open_isolated_context(browser, base_origin, ext_blocked, redactor)
                    try:
                        h_ok, h_mode, _ = _load_app_page(page_h, f"{base_origin}/index.html", timeout_ms)
                        ping_ok = False
                        if h_ok:
                            pr = page_h.evaluate("async () => (await window.AcoEngine.exec({ op: 'ping' })).meta")
                            ping_ok = bool(pr and pr.get("ok"))
                    finally:
                        ctx_h.close()

                    file_records: list[dict[str, Any]] = []
                    metas: dict[str, dict[str, Any]] = {}
                    entries_by_id = {e["file_id"]: e for e in entries}

                    print(f"Auditing {len(entries)} supported file(s) ({len(skipped_records)} skipped) with {browser_kind}...")
                    for e in entries:
                        rec, meta = _audit_single_file(
                            browser, base_origin, token, e, args.max_sheets, timeout_ms, ext_blocked, redactor
                        )
                        file_records.append(rec)
                        metas[e["file_id"]] = meta
                        print(f"  [{rec['status']:7s}] {e['file_id']} ({e['ext']}) roles={','.join(rec['roles']) or '-'}")

                    cross_file = _run_cross_file_probes(
                        browser, base_origin, token, entries_by_id, metas, timeout_ms, ext_blocked, redactor
                    )
                    ui_smoke = (
                        {} if args.skip_ui
                        else _run_ui_smoke(
                            browser, base_origin, entries_by_id, metas, timeout_ms, ext_blocked, redactor
                        )
                    )
                finally:
                    browser.close()
        finally:
            httpd.shutdown()

    all_records = sorted(file_records + skipped_records, key=lambda x: x["file_id"])
    summary = {
        "total_files": len(all_records),
        "pass": sum(1 for r in all_records if r["status"] == "PASS"),
        "partial": sum(1 for r in all_records if r["status"] == "PARTIAL"),
        "fail": sum(1 for r in all_records if r["status"] == "FAIL"),
        "skipped": sum(1 for r in all_records if r["status"].startswith("SKIPPED_")),
    }

    report: dict[str, Any] = {
        "meta": {
            "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "html_size_mb": round(len(html_bytes) / (1024 * 1024), 2),
            "browser": browser_kind,
            "redaction_post_scrubs": 0,
        },
        "boot": {
            "file_uri_ok": f_ok,
            "file_uri_mode": f_mode,
            "http_ok": h_ok and ping_ok,
            "http_mode": h_mode,
            "ping_ok": ping_ok,
        },
        "network": {
            "external_requests_blocked": len(ext_blocked),
            "blocked_samples": ext_blocked[:15],
        },
        "summary": summary,
        "files": all_records,
        "cross_file": cross_file,
        "ui_smoke": ui_smoke,
    }

    # Final self-audit gate: scrub JSON string values (preserving hardcoded schema keys),
    # then verify rendered Markdown as well.
    report = redactor.self_audit_scrub_obj(report)
    report["meta"]["redaction_post_scrubs"] = redactor.post_scrubs
    raw_md = _render_markdown(report)
    safe_md = redactor.self_audit_scrub(raw_md)
    if redactor.post_scrubs != report["meta"]["redaction_post_scrubs"]:
        report["meta"]["redaction_post_scrubs"] = redactor.post_scrubs
        safe_md = redactor.self_audit_scrub(_render_markdown(report))
    safe_json = json.dumps(report, indent=2, ensure_ascii=False)

    json_path = args.out_dir / "audit_report_redacted.json"
    md_path = args.out_dir / "audit_report_redacted.md"
    json_path.write_text(safe_json + "\n", encoding="utf-8")
    md_path.write_text(safe_md, encoding="utf-8")

    print(
        f"\nDone. Share ONLY: {md_path} (or {json_path})\n"
        f"DO NOT SHARE:     {map_path}\n"
        f"Summary: {summary['pass']} PASS, {summary['partial']} PARTIAL, "
        f"{summary['fail']} FAIL, {summary['skipped']} SKIPPED | "
        f"blocked_ext={len(ext_blocked)} | post_scrubs={redactor.post_scrubs}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

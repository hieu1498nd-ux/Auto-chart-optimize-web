"""Build the single-file offline HTML/WASM Web Edition (`docs/index.html` & `dist/auto_chart_tool.html`).

Compiles `aco-wasm` for `wasm32-unknown-unknown`, base64-inlines the `.wasm` binary,
inlines CSS + JS + EN/VI/ZH translations, and asserts zero external CDN dependencies.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from i18n import TRANSLATIONS  # noqa: E402

WEB_I18N: dict[str, dict[str, str]] = {
    "web_title": {
        "en": "Auto Charting Tool — Web Edition",
        "vi": "Auto Charting Tool — Bản Web Offline",
        "zh": "Auto Charting Tool — 离线网页版",
    },
    "web_open_file": {
        "en": "Open File…",
        "vi": "Mở file…",
        "zh": "打开文件…",
    },
    "web_demo_50k": {
        "en": "Demo 50k",
        "vi": "Mẫu 50k",
        "zh": "演示 50k",
    },
    "web_demo_200k": {
        "en": "Demo 200k",
        "vi": "Mẫu 200k",
        "zh": "演示 200k",
    },
    "web_tab_data": {
        "en": "Data Table",
        "vi": "Bảng dữ liệu",
        "zh": "数据表",
    },
    "web_tab_graph": {
        "en": "Graph Builder",
        "vi": "Graph Builder",
        "zh": "图形生成器",
    },
    "web_tab_tabulate": {
        "en": "Tabulate",
        "vi": "Bảng tổng hợp",
        "zh": "制表汇总",
    },
    "web_tab_export": {
        "en": "Export & Bench",
        "vi": "Xuất file & Benchmark",
        "zh": "导出与性能测试",
    },
    "web_clean": {
        "en": "Clean Sentinels",
        "vi": "Lọc giá trị lỗi",
        "zh": "清洗异常值",
    },
    "web_dedup": {
        "en": "Deduplicate SN",
        "vi": "Lọc trùng SN",
        "zh": "SN 去重",
    },
    "web_stack": {
        "en": "Multi-Stack…",
        "vi": "Stack cột…",
        "zh": "堆叠列…",
    },
    "web_specs": {
        "en": "Spec Limits",
        "vi": "Giới hạn Spec",
        "zh": "规格限",
    },
    "web_exclude": {
        "en": "Exclude Selected",
        "vi": "Loại trừ dòng chọn",
        "zh": "排除选中行",
    },
    "web_hide": {
        "en": "Hide Selected",
        "vi": "Ẩn dòng chọn",
        "zh": "隐藏选中行",
    },
    "web_clear_sel": {
        "en": "Clear Selection",
        "vi": "Bỏ chọn",
        "zh": "清除选择",
    },
    "web_reset_states": {
        "en": "Reset Row States",
        "vi": "Khôi phục trạng thái",
        "zh": "重置行状态",
    },
    "web_export_csv": {
        "en": "Export CSV",
        "vi": "Xuất CSV",
        "zh": "导出 CSV",
    },
    "web_export_xlsx": {
        "en": "Export XLSX",
        "vi": "Xuất XLSX",
        "zh": "导出 XLSX",
    },
    "web_welcome_title": {
        "en": "Drop Excel (.xlsx/.xlsm/.xlsb/.xls) or CSV/TSV here",
        "vi": "Kéo thả file Excel (.xlsx/.xlsm/.xlsb/.xls) hoặc CSV/TSV vào đây",
        "zh": "拖放 Excel (.xlsx/.xlsm/.xlsb/.xls) 或 CSV/TSV 文件到此处",
    },
    "web_welcome_desc": {
        "en": "100% offline in your browser powered by Rust/WebAssembly. No Python, no server, no upload.",
        "vi": "Chạy 100% offline trên trình duyệt bằng Rust/WebAssembly. Không cần Python, không cần server, không tải dữ liệu lên mạng.",
        "zh": "基于 Rust/WebAssembly 在浏览器中 100% 离线运行。无需 Python、无需服务器、无需上传数据。",
    },
    "web_tool": {
        "en": "Tool:",
        "vi": "Công cụ:",
        "zh": "工具:",
    },
    "web_reset_axes": {
        "en": "Reset Axes",
        "vi": "Đặt lại trục",
        "zh": "重置坐标轴",
    },
    "web_show_specs": {
        "en": "Spec Lines",
        "vi": "Đường Spec",
        "zh": "规格线",
    },
    "web_add_slide": {
        "en": "+ Add Slide to PPTX",
        "vi": "+ Thêm Slide PPTX",
        "zh": "+ 添加幻灯片",
    },
    "web_columns": {
        "en": "Columns (click to assign X/Y)",
        "vi": "Cột (nhấp để gán X/Y)",
        "zh": "列 (点击分配 X/Y)",
    },
    "web_zones": {
        "en": "Zones",
        "vi": "Vùng vẽ",
        "zh": "绘图区",
    },
    "web_elements": {
        "en": "Elements",
        "vi": "Thành phần",
        "zh": "图表元素",
    },
    "web_local_filter": {
        "en": "Local Filter",
        "vi": "Bộ lọc cục bộ",
        "zh": "局部筛选",
    },
    "web_chart_hint": {
        "en": "Drag along X or Y axis to stretch limits · Scroll to zoom · Double-click to reset · Shift+Drag to pan",
        "vi": "Kéo dọc trục X/Y để giãn giới hạn · Cuộn chuột để zoom · Nhấp đúp để đặt lại · Shift+Kéo để di chuyển",
        "zh": "沿 X/Y 轴拖动以拉伸范围 · 滚轮缩放 · 双击重置 · Shift+拖动平移",
    },
    "web_run_tabulate": {
        "en": "Compute Tabulate",
        "vi": "Tính bảng tổng hợp",
        "zh": "计算汇总表",
    },
}


def build_i18n_bundle() -> dict[str, dict[str, str]]:
    """Merge clean generic desktop keys from `i18n.py` with Web Edition UI copy."""
    bundle: dict[str, dict[str, str]] = {"en": {}, "vi": {}, "zh": {}}
    skip_tokens = ("cosmetic", "author", "hiro", "fatp", "topsub", "keynote")
    for k, vals in TRANSLATIONS.items():
        if not isinstance(vals, dict):
            continue
        en_val = str(vals.get("en", "")).lower()
        if any(tok in en_val for tok in skip_tokens) or "{" in en_val:
            continue
        for lang in ("en", "vi", "zh"):
            if lang in vals:
                bundle[lang][k] = str(vals[lang])
    for k, vals in WEB_I18N.items():
        for lang in ("en", "vi", "zh"):
            bundle[lang][k] = vals[lang]
    return bundle


def main() -> None:
    cmd = [
        "cargo",
        "build",
        "--manifest-path",
        str(ROOT / "rust" / "Cargo.toml"),
        "-p",
        "aco-wasm",
        "--target",
        "wasm32-unknown-unknown",
        "--profile",
        "wasm-release",
    ]
    print("Building aco-wasm (wasm32-unknown-unknown, wasm-release)...")
    subprocess.run(cmd, check=True, cwd=str(ROOT))

    wasm_path = (
        ROOT
        / "rust"
        / "target"
        / "wasm32-unknown-unknown"
        / "wasm-release"
        / "aco_wasm.wasm"
    )
    if not wasm_path.exists():
        raise FileNotFoundError(f"Expected WASM binary missing: {wasm_path}")

    wasm_bytes = wasm_path.read_bytes()
    wasm_b64 = base64.b64encode(wasm_bytes).decode("ascii")

    web_dir = ROOT / "web"
    template = (web_dir / "index.template.html").read_text(encoding="utf-8")
    css = (web_dir / "styles.css").read_text(encoding="utf-8")
    bridge_js = (web_dir / "wasm_bridge.js").read_text(encoding="utf-8")
    renderer_js = (web_dir / "chart_renderer.js").read_text(encoding="utf-8")
    app_js = (web_dir / "app.js").read_text(encoding="utf-8")
    i18n_json = json.dumps(build_i18n_bundle(), ensure_ascii=False, separators=(",", ":"))

    html = (
        template.replace("/*__INLINE_CSS__*/", css)
        .replace("__INLINE_WASM_B64__", wasm_b64)
        .replace("/*__INLINE_I18N__*/", i18n_json)
        .replace("/*__INLINE_BRIDGE_JS__*/", bridge_js)
        .replace("/*__INLINE_RENDERER_JS__*/", renderer_js)
        .replace("/*__INLINE_APP_JS__*/", app_js)
    )

    # Enforce strict zero-CDN offline invariant
    ext_refs = re.findall(r'<(?:script|link)[^>]+(?:src|href)\s*=\s*["\']https?://', html, flags=re.I)
    if ext_refs:
        raise RuntimeError(f"External CDN references forbidden in offline bundle: {ext_refs}")

    docs_dir = ROOT / "docs"
    dist_dir = ROOT / "dist"
    docs_dir.mkdir(exist_ok=True)
    dist_dir.mkdir(exist_ok=True)

    out_docs = docs_dir / "index.html"
    out_dist = dist_dir / "auto_chart_tool.html"
    out_docs.write_text(html, encoding="utf-8")
    out_dist.write_text(html, encoding="utf-8")
    (docs_dir / ".nojekyll").write_text("", encoding="utf-8")

    print(f"WASM binary : {len(wasm_bytes) / 1024:.1f} KB")
    print(f"Single HTML : {len(html.encode('utf-8')) / (1024 * 1024):.2f} MB -> {out_docs}")
    print(f"Dist copy   : {out_dist}")


if __name__ == "__main__":
    main()

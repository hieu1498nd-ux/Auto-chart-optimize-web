"""Verify Python syntax across all application, core, rendering, stats, and build modules."""
from __future__ import annotations

import py_compile

MODULES = (
    "version.py",
    "i18n.py",
    "app_icon.py",
    "run_app.py",
    "deduplication_fix.py",
    "data_cleaner.py",
    "insight_raw_reader.py",
    "bm_parser.py",
    "cosmetic_charts.py",
    "chart_viewer.py",
    "ui_shared.py",
    "spec_ocr.py",
    "jmp_models.py",
    "jmp_icons.py",
    "jmp_local_filter.py",
    "jmp_axis_dialog.py",
    "jmp_data_table.py",
    "jmp_stack_dialog.py",
    "jmp_graph_builder.py",
    "jmp_tabulate.py",
    "jmp_launcher.py",
    "topsub_comparison_window.py",
    "flatness_heatmap.py",
    "cpk_fa_engine.py",
    "cpk_fa_window.py",
    "auto_charting_app.py",
    "auto_pptx_report.py",
    "keynote_report_exporter.py",
    "build_macos_installer.py",
    "build_windows_installer.py",
    "core/__init__.py",
    "core/row_state.py",
    "core/columnar_table.py",
    "core/data_ops.py",
    "rendering/__init__.py",
    "rendering/throttle.py",
    "stats_engine/__init__.py",
    "stats_engine/_rust_bridge.py",
    "stats_engine/descriptive.py",
    "stats_engine/regression.py",
    "stats_engine/density.py",
    "stats_engine/quality.py",
    "stats_engine/geometry.py",
    "scripts/build_web_singlefile.py",
)

for name in MODULES:
    py_compile.compile(name, doraise=True)
print(f"Python syntax OK ({len(MODULES)} modules)")

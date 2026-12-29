# Auto Charting Tool — v3.8.0

Fast, offline-first measurement yield analytics, multi-spec charting, and native OOXML report generation powered by a Rust/WebAssembly core.

## Capabilities

- **Home — Unit Mapping Launcher:** Multi-file/multi-sheet Excel (`.xlsx`, `.xlsm`, `.xlsb`, `.xls`) & CSV/TSV import with 50×30 header preview, embedded `USL`/`Nominal`/`LSL` detection, scale-guarded sentinel cleaning, exact + fuzzy SN mapping, and 2-part Build Matrix parsing.
- **JMP Data Table:** Virtualized flat grid with live modeling-type toggles, formula/binning/standardize transforms, row states (`Selected`, `Excluded`, `Hidden`, `Labeled`), Multi-Stack (strict `Keep All` default with `Label 2`/`Data 2` disambiguation), and Spec Limits editor with rectangular TSV paste & range parsing.
- **Graph Builder:** Dual-layer HiDPI Canvas 2D engine with 21 elements, 11 independent drag-drop zones, adaptive dense X-tick striding, non-overlapping USL/LSL & outside-Y Nominal labels, Axis Settings dialog, Local Data Filter (`AND`/`OR`, search, favorites), Split View 2-way selection sync, and PNG/SVG/PDF export.
- **Tabulate:** Dual-state nested pivot supporting all 22 statistics, `Freq`/`Weight`/`Page`, `All` totals, `Recall`/`Undo`, format dialogs, and XLSX/CSV/PNG export.
- **Quick Graph:** Guided measurement picker, strict single-spec auto-fill, Multi-SN highlight, Fail SN diagnostics, and Vendor Commonality breakdown.
- **Summary Report Studio:** 11 standard metric templates + generic 2-vendor fallback, 4×4 pagination, live 16:9 preview, and editable native OOXML `.pptx` table export.
- **Specialized Analytics:** Multi-Vendor CPK comparison (multi-sheet anchor parsing + Data Health Log), Batch FA / Swap Test chronological unit panes, 2D/3D Flatness Heatmap (`.jrp`, CMM, grid, XYZ, multi-unit), and TopSub vs FATP bridged comparison.

## Offline Web Edition (Zero Install)

Build the single-file offline HTML bundle (`docs/index.html` & `dist/auto_chart_tool.html`, zero external CDN dependencies, ≤ 3.0 MB):

```bash
python3 scripts/build_web_singlefile.py
```

Open `docs/index.html` directly in Chrome, Safari, or Edge. All parsing, statistics, charting, and `.xlsx`/`.csv`/`.pptx`/`.pdf`/`.png`/`.svg` exports run locally in WebAssembly.

## Desktop & Tests

```bash
# Rust core tests & clippy
cargo test --manifest-path rust/Cargo.toml -p aco-core
cargo clippy --manifest-path rust/Cargo.toml -p aco-core --all-targets -- -D warnings
cargo clippy --manifest-path rust/Cargo.toml -p aco-wasm --target wasm32-unknown-unknown -- -D warnings

# Playwright E2E gates (Phase 1–4 + WASM resilience)
pytest tests/playwright/ -v --tb=short
```

## What's New in v3.8.0

- Completed Phase 4 offline Web Edition workspaces: Multi-Vendor CPK Comparison, Batch FA / Swap Test, 2D/3D Flatness Heatmap (Canvas 2D `Blue-Gray-Red` + rotatable `14-Band Rainbow`), and TopSub vs FATP bridged comparison.
- Added Summary Report Studio editable native OOXML `.pptx` exports, Quick Graph diagnostics, and resilient `AcoEngine` Worker→Main fallback with sandbox CSP guidance.
- Refined mini-facet Y-tick density, singular/plural metric group counts, and centered top notifications.

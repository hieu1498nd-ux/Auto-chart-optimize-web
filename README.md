# Auto Charting Tool v3.7.0

Cross-platform statistical charting & metrology analysis suite combining a PySide6 Desktop app (accelerated by Rust PyO3) with a **zero-install single-file offline HTML/WebAssembly Web Edition**.

## Live Web Edition (Zero-Install)

- **GitHub Pages:** https://hieu1498nd-ux.github.io/Auto-chart-optimize-web/
- **Offline Single-File:** Download [`docs/index.html`](docs/index.html) and double-click to open in any modern browser (Chrome, Edge, Safari, Firefox) — no Python, no server, no internet, and no file uploads required (1.40 MB self-contained HTML + inline Rust/WASM).

## Capabilities

- **Desktop App (PySide6 + Rust PyO3):** Excel reader (`python-calamine`), cell-level sentinel cleaning, SN deduplication (`Keep first`, `Keep last`, `Keep last + NG`), lazy zero-copy multi-stack (`Keep All` default with auto-disambiguated `Label 2`/`Data 2`), JMP-style Graph Builder, 22-stat Tabulate, Quick Summary Report (`.pptx`/`.key`), Multi-Vendor CPK, Batch FA Units analyzer, 2D/3D Flatness Heatmap, and EN/VI/ZH Light/Dark UI.
- **Rust Core (`rust/aco-core`):** Shared `#![forbid(unsafe_code)]` Rust crate powering both `_aco_rust` (PyO3 NumPy bindings with transparent pure-Python fallback) and `aco-wasm` (`wasm32-unknown-unknown` binary).
- **Web Edition Wave 1 (HTML + Rust/WASM):** Drag-and-drop `.xlsx`/`.xlsm`/`.xlsb`/`.xls`/`.csv`/`.tsv` parsing via Rust `calamine`, embedded spec extraction, sentinel cleaning, SN deduplication, virtualized data table, zero-copy Multi-Stack (`Keep All` + `Label 2`/`Data 2`), WebGL2/Canvas2D Graph Builder (drag-to-stretch axes, stepped spec lines, Box Plot, LOESS, OLS + 95% CI, Histogram, KDE, Heatmap, box/lasso selection, undo/redo), 22-stat Tabulate, client-side PNG/SVG/CSV/XLSX/PPTX export, EN/VI/ZH localization, Light/Dark themes, and in-browser benchmarks.

## Installation, Run & Build

```bash
# 1. Desktop app (Python)
pip install -r requirements.txt
python3 run_app.py

# 2. Optional: Build Rust PyO3 accelerator into active virtualenv
pip install maturin
maturin develop --release --manifest-path rust/aco-py/Cargo.toml

# 3. Rebuild zero-install single-file offline HTML/WASM (docs/index.html)
rustup target add wasm32-unknown-unknown
python3 scripts/build_web_singlefile.py
```

Run checks and tests:

```bash
cargo test --manifest-path rust/Cargo.toml -p aco-core
cargo clippy --manifest-path rust/Cargo.toml -p aco-core --all-targets -- -D warnings
cargo clippy --manifest-path rust/Cargo.toml -p aco-wasm --target wasm32-unknown-unknown -- -D warnings
python3 check_syntax.py
QT_QPA_PLATFORM=offscreen MPLCONFIGDIR=/tmp/mpl_cache pytest -q
```

## What's New in v3.7.0

- **Shared Rust Core (`aco-core` + `aco-py`):** Accelerated `stats_engine`, `deduplication_fix`, and numeric sentinel cleaning with transparent pure-Python fallback (`ACO_DISABLE_RUST=1` disables Rust). Verified against Python within `1e-9` float tolerance (`tests/test_rust_equivalence.py`).
- **Zero-Install Offline HTML/WASM Web Edition (`docs/index.html`):** Full Wave 1 interactive analytics suite packed into a single 1.40 MB offline HTML file with Web Worker execution (and automatic main-thread fallback for strict `file://` origins), deployed to GitHub Pages.
- **Mốc 1 Reliability & Multi-Stack Fixes:** Fixed audit bugs across data ops, cleaner, reader, filter, CPK/FA, PPTX exporter, and 2nd+ stack lazy views while strictly preserving `Keep All` and separated `Label 2`/`Data 2` columns.

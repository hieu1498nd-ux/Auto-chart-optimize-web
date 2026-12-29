# Architectural Decision Records (ADR-001 – ADR-011)

This ledger records the frozen architectural decisions governing the Web Edition migration in `Auto-chart-optimize-web`.

## ADR-001: Offline Single-File HTML + WASM, Tauri-Ready Core
- **Decision:** Compile pure Rust (`aco-core`) to `wasm32-unknown-unknown` (`aco-wasm`) and embed the Base64 WASM payload directly into a self-contained single-file `docs/index.html` that runs on `file://` (with Blob Web Worker + main-thread fallback) and HTTP without a backend. Keep `aco-core` platform-agnostic so desktop PyO3 (`aco-py`) and future Tauri v2 shells share identical logic.
- **Rationale:** Zero install friction, offline engineering lab compatibility, deterministic numerics across desktop and browser.

## ADR-002: Synthetic Fixtures First
- **Decision:** Build and commit only deterministic synthetic test fixtures (zero real serial numbers, customer data, or internal workbook filenames).
- **Rationale:** Preserves privacy and repository hygiene while exercising real Excel structural edge cases (limit rows, merged cells, sentinels, leading-zero IDs).

## ADR-003: 4-Phase, 8-Workspace Parity Plan
- **Decision:** Deliver full functional parity with the Python reference (commit `1d47ae6`) across 4 gated phases covering all 8 workspaces:
  - **Phase 1:** Unit Mapping Launcher, JMP Data Table, Multi-Stack, Spec Limits & COS # parser, Templates 1–4.
  - **Phase 2:** JMP Graph Builder (21 elements, 11 drop zones, 12 tools, Local Data Filter, 2D collision-free spec solver).
  - **Phase 3:** JMP Tabulate clone, Quick Graph / Classic, TopSub vs FATP, Quick Summary Report (editable PPTX).
  - **Phase 4:** Multi-Vendor CPK, Standalone Batch FA Units, Flatness Heatmap 2D/3D.

## ADR-004: Target Repository
- **Decision:** All web/WASM implementation happens in `hieu1498nd-ux/Auto-chart-optimize-web`; `nguyenminhhieu140498-ux/Auto-chart-optimize` (commit `1d47ae6`) serves strictly as the read-only Python reference.

## ADR-005: Modular Vanilla JS + Pure CSS Custom Properties
- **Decision:** Avoid React/Tailwind/bundler/CDN runtime overhead. Author modular Vanilla JS files under `web/js/` and CSS Custom Property stylesheets under `web/css/`, assembled deterministically by `scripts/build_web_singlefile.py`.
- **Rationale:** Minimal payload, instant startup on `file://`, zero external dependency risk, exact control over 60 FPS virtualized grids and Canvas rendering.

## ADR-006: JMP Unified Workspace Shell with Split View
- **Decision:** Implement a single unified JMP 17/18 Pro chrome (`#f7f8f3` Light Putty / `#0f172a` Dark Slate, `#2b7cf6` accent, zero zebra striping, `<= 960px` header across EN/VI/ZH) with multi-workspace tabs and live Split View (`Data Table <-> Graph Builder`) with 2-way row selection sync.

## ADR-007: <= 3.0 MB, 0-CDN Single-File Budget
- **Decision:** Enforce **0 external CDN references** and **<= 3.0 MB** final HTML size (including inline Base64 WASM for Excel/BM/mapping/stats/ops/spec-parser, editable OOXML `.pptx`/`.xlsx` writers, and lightweight 3D rendering).

## ADR-008: Unified Dual-Layer HiDPI Canvas 2D Engine
- **Decision:** Use one publication-grade Canvas 2D renderer (static cached bitmap layer + live overlay layer for 60 FPS hover/crosshair/brush/lasso) rather than maintaining competing charting engines.

## ADR-009: 11 Fleet Presets + Clean README Hygiene
- **Decision:** Preserve support for the 11 standard metric regex families in Quick Summary Report while keeping `README.md` concise (overview, install/run commands, latest release notes only) with zero personal data, private template filenames, or internal identifiers.

## ADR-010: `#![forbid(unsafe_code)]` Core + `1e-9` Equivalence Gate
- **Decision:** Keep `#![forbid(unsafe_code)]` in `rust/aco-core/src/lib.rs` (unsafe confined strictly to the minimal C-ABI pointer boundary in `aco-wasm/src/lib.rs`). Verify numerical parity against the Python reference within `<= 1e-9` (`rtol=1e-9, atol=1e-9`).

## ADR-011: 3-Worker Swarm + Phase Approval Gate
- **Decision:** Execute each phase with clear file ownership (`@rust-core`, `@jmp-ui`, `@qa-playwright`), requiring passing `cargo test`, `clippy -D warnings`, Rust-Python equivalence, and Playwright `file://` + HTTP gates before advancing to the next phase.

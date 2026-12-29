# Rust Workspace Map (`rust/`)

```text
rust/
├── Cargo.toml              Workspace manifest (aco-core, aco-py, aco-wasm; wasm-release opt-level="z")
├── DECISIONS.md            ADR-001 .. ADR-011 architectural ledger
├── GLOSSARY.md             Domain and engine terminology
├── MAP.md                  This module map
├── aco-core/               Pure Rust core engine (#![forbid(unsafe_code)])
│   ├── src/
│   │   ├── lib.rs          Module exports + #![forbid(unsafe_code)]
│   │   ├── bm.rs           Template 4: 2-Part Build Matrix parser (merged cells via calamine 0.26)
│   │   ├── clean.rs        Sentinel scrubbing (always + scale-guarded) & SN deduplication
│   │   ├── cpk_fa.rs       Phase 4A/4B: Multi-Vendor CPK (Rev 7-22 anchors + Health Log + 3-sheet XLSX) & Batch FA / Swap Test (strict SN, timestamps, dedup, T0..Tn)
│   │   ├── flatness.rs     Phase 4C: Flatness Heatmap 2D/3D (CMM UTF-16LE/BE, .jrp, Grid, XYZ, Multi-Unit; contours; 60×40 mesh w/ cutouts)
│   │   ├── geometry.rs     LTTB, OOS-envelope decimation, 2D spatial buckets, hexbin, hit-test
│   │   ├── io.rs           Excel/CSV preview + parse (header_row, limit rows, leading zeros), demo, CSV/XLSX/PPTX writers
│   │   ├── mapping.rs      Template 3: key/config/vendor detection, Indel fuzzy join, BM mapping
│   │   ├── ops.rs          Safe AST formula evaluator, dtype convert, bin, standardize, select_where, subset/sort/join/concat/split/transpose/summary
│   │   ├── pptx_report.rs  Phase 3: 11 Fleet Metric Templates + generic 2-vendor fallback, 4×4 pagination, editable 1920×1080 OOXML PPTX (`<a:tbl>`), Quick Graph summary/charts
│   │   ├── spec_parser.rs  Spec table text parser, COS # range recovery, safe spec formula evaluator
│   │   ├── stats.rs        Descriptive stats, OLS, LOESS, cubic spline, KDE, histogram, SPC, Cpk, variability
│   │   ├── table.rs        Columnar DataTable, zero-copy Multi-Stack, row bitmasks, AND/OR filters, viewport/fail_cells, JMP Tabulate, Graph Builder query engine (11 roles, 21 elements)
│   │   └── topsub.rs       Phase 4D: TopSub vs FATP bridge, column pairing, sn_aliases, fuzzy matching, spec-preserving table export
│   └── tests/
│       └── core_tests.rs   Rust unit & integration tests (Phases 1–4, Templates 1–8)
├── aco-py/                 PyO3 NumPy bindings (_aco_rust) for desktop Python equivalence & speed
│   └── src/lib.rs
└── aco-wasm/               Zero-dependency C-ABI WASM bridge (`aco_alloc`, `aco_dealloc`, `aco_exec`)
    └── src/lib.rs          Framed JSON + binary IPC dispatcher for single-file HTML Web Edition (Phases 1–4)
```

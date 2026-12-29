# Auto Charting Tool — Rust/WASM Core Glossary

| Term | Definition |
|---|---|
| **Build Matrix (BM)** | 2-part engineering workbook (Template 4): Table 1 holds horizontal `Configs` summary attributes; Table 2 holds vertically merged `Component`/`Ref Des` + `Vendor` BOM rows with positive-quantity config assignments joined by `" | "`. |
| **COS #** | Alphanumeric cosmetic/dimensional point code (e.g., `11AA`, `11BU-11CG`), parsed with OCR confusion recovery (`I/L/| -> 1`, `O/Q -> 0`, suffix digits `8->B`, `0->U/D/O/Q`, `6->G`, `5->S`, `1->I/L`, `2->Z`, `4->A`). |
| **Display Prefix** | UI-only source tags (`Raw:`, `ML:`, `BM:`) displayed in mapping selectors and automatically stripped from mapped output headers and CSV/XLSX exports. |
| **Indel Similarity Ratio** | `100 * 2 * LCS(a, b) / (len(a) + len(b))`, matching `rapidfuzz.fuzz.ratio` for fuzzy serial-number matching. |
| **Keep All Invariant** | Non-negotiable rule in Multi-Stack: `Non-stacked columns` defaults to `Keep All` regardless of `stack_depth`, and colliding names auto-disambiguate (`Label 2`/`Data 2`, `Label 3`/`Data 3`). |
| **Limit Row** | Embedded metadata row (`USL`, `LSL`, `Upper Limit`, `Lower Limit`, `Nominal`, `Target`, including suffixes like `USL(mm)`) stripped before numeric coercion and stored in `DataTable::specs`. |
| **Modeling Type** | Column semantic role exposed in `ColumnSchema.modeling_type`: `Continuous`, `Nominal`, or `Ordinal`. |
| **Non-Data SN Row** | Rows where the SN cell is blank, placeholder (`na`, `n/a`, `none`, `null`, `nan`, `-`, `--`, `---`, `—`), limit marker, or pure arrow/dash (`^[\-=~_>]+$`). |
| **OOS (Out of Spec)** | Finite numeric value strictly `< LSL` or strictly `> USL`. |
| **Row State Bitmask** | Per-row `u8` flags: `ROW_SELECTED = 1`, `ROW_EXCLUDED = 2`, `ROW_HIDDEN = 4`, `ROW_LABELED = 8`. |
| **Scale-Guarded Sentinel** | Probe placeholder values (`999`, `999.9`, `9999`, `8888`, `888888`) scrubbed only when spec bounds lie within `[-100, 100]` or non-sentinel median magnitude is `< 100`. |
| **Zero-Copy 1-Hop `row_map`** | `Option<Arc<Vec<u32>>>` mapping derived Multi-Stack rows directly back to base column storage without chaining hops or cloning base arrays. |

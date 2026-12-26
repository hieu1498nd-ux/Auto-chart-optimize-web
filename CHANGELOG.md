# Changelog

All notable changes to **Auto Charting Tool** are documented here.
Each update increments `APP_VERSION` in `version.py` and tags the release (`vX.Y.Z`).

## v3.4.7 — 2026-12-24
### Pixel-Perfect JMP Tabulate Clone, Bidirectional Drag-Drop & Recursive Pivot Engine
- **Authentic Dual-State JMP Tabulate Chrome (`jmp_tabulate.py`, `jmp_icons.py`):** Implemented Light/Dark-synced Tabulate window matching macOS JMP layout across Empty, Populated, and `Done` collapsed-controls states, including 12-icon Tabulate toolbar (`make_tabulate_toolbar_icon`), `#ebece7` disclosure bar with red-triangle dropdown menu (`Export Excel/CSV`, `Copy Table as Image`) preserving Graph Builder `statusBar()` integration, resizable `QSplitter` sidebar, matched `379px` `<N> Columns` & 22-item Statistics lists (`N`→`All` visible with zero scrolling, full `N Categories`, clean middle elision), `Freq`/`Weight`/`Page Column` numeric-validated fields, PNG-checked option checkboxes, and working `DefaultStatisticsDialog` and `ChangeFormatDialog`.
- **Bidirectional Drag-Drop & Tree Pivot Fixes (`jmp_tabulate.py`):** Added direct drag-in/reorder/nested/sibling drop zones on headers and empty cells, draggable `All` summary node independent of `Add Aggregate Statistics`, drag-out-to-delete without `text/plain` MIME leakage, Escape-cancel safety, HiDPI 2× drag pills, `Recall` ↔ `Undo` history, custom open-right-edge border painter (`18px` header / `16px` data rows), normalized single-line display column names, `_safe_groupby()` fixing pandas `Categorical` `dropna=False` crashes, accurate `N Missing` on character columns, `Freq`-weighted `Mean`/`Sum`/sorting, and `Default Statistics` wiring.
- **Regression Coverage (`tests/test_v347_jmp_tabulate_clone.py`, `tests/test_jmp_new_ui.py`, `tests/test_v330_optimization.py`, `tests/test_v340_audit_fixes.py`):** Updated 4 conflicting legacy assertions for the new JMP defaults and added 11 synthetic tests covering Empty/Populated/Done states, drag-in/out/Escape cancel, nested/sibling/weighted pivots, dialogs, and export APIs.

## v3.4.6 — 2026-12-24
### JMP Drop-Zone Drag-In/Drag-Out Fixes & Resizable Columns Panel with Live Chart Scaling
- **Independent Drop-Zone Visibility & 4-Edge Canvas Drop (`jmp_graph_builder.py`):** Updated `_sync_drop_zone_visibility()` so unassigned `X`, `Y`, `Group X`, `Group Y`, and `Wrap` drop zones always remain visible until assigned (and kept assigned `Wrap` and all-null `Group X`/`Group Y` visible when no canvas header renders), collapsed only already-rendered axis/header placeholders, added `_DropAwareFigureCanvas` edge drag-in with elided blue highlight overlays, rejected non-column plain-text drops, locked all drop zones in `Done` mode with automatic re-render, and aligned blank/`Start Over` `Group Y` spacers.
- **Full Drag-Out-to-Delete & Drag-to-Move (`jmp_graph_builder.py`):** Added Qt `QDrag` drag-out-to-delete and cross-zone move directly from canvas-rendered `X`, `Y`, `Group X`, and `Group Y` strips with HiDPI 2× drag pills, logical hotspot scaling, hover outlines (minimum `18px` thickness on clipped labels), cursor/overlay cleanup on removal/re-render, omitted `text/plain` on zone drags so `QLineEdit`/external apps never swallow drag-out removal, and restricted `_hit_axis_strip()` to subplot grid axes so Heatmap colorbars never hijack `Y` axis interactions.
- **Resizable Left `Columns` Panel, Live Scaling & Local Filter Fix (`jmp_graph_builder.py`, `tests/test_v345_jmp_pixel_clone.py`):** Enabled horizontal and vertical resizing of the left `Columns` panel so full long column names remain visible while preserving user width on outer-window resizes, switched `_schedule_resize_redraw()` to throttling for smooth live chart/stride redraws during continuous splitter drags, kept inner/outer `Group X`/`Group Y` facet strips pixel-consistent (`18px`, `0px` gap) even on narrow canvases, fixed `Local Data Filter` off-screen collapse via `_apply_main_splitter_sizes()`, and added regression coverage across all drop-zone, drag-out, splitter, and filter edge cases.

## v3.4.5 — 2026-12-24
### Pixel-Perfect JMP Graph Builder Chrome, Fixed-Font Dynamic Scaling & Multi-Group Overlay
- **Native macOS JMP Graph Builder Window (`jmp_graph_builder.py`, `jmp_icons.py`):** Rebuilt Light-mode chrome with utility controls left + 12 JMP tool icons right, full-width `▾ Graph Builder` disclosure header with red-triangle icon, macOS pill buttons (`Undo`, `Start Over`, `Done`), 15-icon grouped element toolbar, fixed-width left sidebar (`238px`) with full `Box Plot` & `Line` disclosure cards (crisp white chevron pills & checkmarks via `ensure_combobox_chevron_path`/`ensure_checkbox_check_path`), fixed-width right rail (`104px`) + live legend panel, and collapsed redundant axis/Group X drop strips while keeping `Group Y`, `Map Shape`, `Freq`, and `Page` drop zones aligned around the plot.
- **Constant Native Fonts, Dynamic X-Stride & Y-Axis Polish (`jmp_graph_builder.py`):** Switched canvas to `dpi=100` with constant native font sizes across window resizes, fixed-pixel 2-tier warm beige facet headers (`#D8D6C8` / `#EAE8DF`), alphabetical facet ordering, clean `"0"` Y-axis `FuncFormatter` + `MaxNLocator` with 4 minor ticks, and calibrated `compute_adaptive_axis_layout()` so dense 78-category X axes smoothly step `stride=3` (compact) → `stride=2` (maximized) → `stride=1` (wide).
- **Multi-Group Categorical Overlay Box Plot + Mean Curve (`jmp_graph_builder.py`, `tests/test_v345_jmp_pixel_clone.py`):** Added `JMP_OV_BLUE` (`#4169C1`) / `JMP_OV_RED` (`#C24149`) overlay palette with hollow white-filled side-by-side dodged capless boxes, solid colored outliers, smooth Mean curves, and dual boxplot+line legend entries while preserving the `Pass/Fail` diagnostic palette and all 168 existing regression tests.

## v3.4.4 — 2026-12-23
### Exact JMP Multi-Line & Box Plot + Mean Curve Reference Fidelity
- **Single-Row 90° Auto-Strided Dense Axis (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Replaced v3.4.3 vertical 2–3 tier label staggering with JMP's crisp single-row 90° auto-strided labels keeping 100% of tick positions and aligned single-row Caption Box (`Mean`) values at readable `~6.5–8.0 pt` fonts.
- **Exact JMP Box Plot + Mean Curve & Multi-Line Palette (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Added `#1F5AA6` JMP Steel Blue, `#9EB5DC` Pass multi-line envelope, and `#9E0B22` deep crimson Fail on top with `Connect Through` missing values; aggregated `Overlay` + `Line (Mean)` per `(Overlay, X)` to eliminate raw-row zigzags; updated `draw_batched_boxplot()` with `show_caps=False`, solid blue outliers, and `N >= 3` group filtering; added `Outliers`, `Box Style`, and `Width Proportion` Box Plot controls; auto-titled combined charts as `Y & Mean(Y) vs. X`.
- **Seamless Facet Grid, Centered Titles & True JMP Legend Glyphs (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Set `wspace=0.0, hspace=0.0` with warm beige headers (`#DFDDD2` / `#ECEAE1`) and `#D0D2D6` dividers, centered single shared `Y`/`X` figure titles (double-click renameable), and rendered authentic boxplot glyphs and horizontal line strokes in both the UI legend panel and PNG/PDF/PPTX exports.

## v3.4.3 — 2026-12-23
### Spec-from-Image OCR Fix & 2–3 Tier Auto-Staggered Readable Dense Labels
- **Halo-Free CAD OCR & Multi-Range Recovery (`spec_ocr.py`):** Switched upscaling to halo-free `4.0×` Lanczos (removed `SHARPEN` ringing), restricted cell-pipe collapsing to whitespace-delimited `" | "`, treated `:` as a separator alongside `;`, and added dominant-prefix + Cartesian suffix digit/letter confusion recovery so wrapped ranges (e.g., `11BU-11CG` misread as `|1BU | -ICG` or `1180 | - IICG`) parse 100% intact.
- **2–3 Tier Staggered X-Axis & `Mean` Labels (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Upgraded `compute_adaptive_axis_layout()` to stagger dense categories (`70–120+` pts) across 2–3 rows via `ScaledTranslation`, doubling readable font size (`~4.6–6.0 pt`) while keeping 100% of labels visible with zero pairwise overlap and automatic `xlabel` / bottom-margin / Data-Y Caption Box clearance.

## v3.4.2 — 2026-12-23
### Full-Point Auto-Shrinking Labels, Data-Y Caption Box, 4-Panel Picking & JMP 15-Icon Toolbar
- **100% Point Retention via Smooth Font Scaling (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Updated `compute_adaptive_axis_layout()` to always return `step=1`, rotating (`0° → 30°/45°/60° → 90°`) and dynamically shrinking font size (`min_fs=2.4`) on dense faceted charts so every single X-axis label and per-factor `Mean` value stays visible without pairwise overlap.
- **Data-Y Anchored Caption Box (`jmp_graph_builder.py`):** Anchored both per-factor `Mean` values (`ax.transData`) and the `Mean` title (`ax.get_yaxis_transform()`) to Data-Y coordinates above `USL`/data (or below `LSL`/data) with shared sibling anchor caching so dragging/zooming the Y-axis moves them together cleanly.
- **All-Panel Picking, Hover & Brush (`jmp_graph_builder.py`):** Scoped `_hit_axis_strip()` strictly to leftmost Y axes (`c == 0`) and bottom X axes (`r == n_rows - 1`), and attached `RectangleSelector` to every rendered facet panel so unit selection works across all 4+ vendor panels.
- **JMP 15-Icon Grouped Toolbar & Real `Mosaic` Plot (`jmp_graph_builder.py`, `jmp_icons.py`):** Replaced cluttered text buttons and unused `Formula` button with the 4-group, 15-icon JMP element bar with redesigned vector icons, while adding proportional stacked `Mosaic` rendering (presets like `Variability` / `Control Chart` remain supported programmatically and via dropdown).

## v3.4.1 — 2026-12-22
### Adaptive Dense-Facet X-Axis & Mean Value De-Crowding
- **Shared Adaptive Axis Layout & Stride Engine (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Added `compute_adaptive_axis_layout()` and `thin_axis_labels()` driven by exact subplot `panel_w_in` / `panel_h_in` computed from actual margins. Fonts scale proportionally with chart size while maintaining crisp legibility, and dense categories (60–120+ points on `2×2+` facets) automatically thin by integer stride so zero X-axis tick labels overlap while keeping every tick mark present.
- **Caption Box (`Mean`) Dedicated Title Band & Aligned Stride (`jmp_graph_builder.py`):** Aligned displayed per-factor `Mean` values with X-axis tick stride, prevented overlapping rotated value smears, and placed the `"Mean"` title in a dedicated vertical band strictly separated from numeric values using actual panel height in points.
- **Regression Verification (`tests/test_v341_dense_labels.py`, `tests/test_jmp_new_ui.py`):** Verified zero pairwise bounding-box overlap on X labels, `Mean` values, and `"Mean"` title across 90-point `2×2` faceted charts and responsive scaling across small vs. large windows.

## v3.4.0 — 2026-12-22
### Comprehensive Audit Fixes, Background PPTX Pagination & Graph Builder Hardening
- **Data, Stats & Dependencies:** Normalized `fuzzy_threshold` (`0..1` and `0..100`) in `auto_map_units` / `bridge_topsub_and_fatp`, replaced `pyqtgraph` with `python_calamine`/`xlrd` in launcher & installers, wrapped `pd.ExcelFile` with context managers and migrated Classic/TopSub/Flatness readers to `fast_excel_sheet_names`/`fast_read_excel`, hardened `IndexedColumnView` and `stack_dataframe` metadata preservation, computed one-sided `Cpk`/`Ppk`, fixed `N <= 1` Tabulate `Std Dev`/`Variance`/`Std Err` to `NaN`, guarded `BackgroundWorkerPool.cancel`, hardened `spec_ocr` `ast.Pow` & range prefix matching, and added axis/spec validation.
- **Reporting & Facet Consistency:** Added thread-safe `_MPL_RENDER_LOCK` around Matplotlib Agg renders, moved `AutoPptxExportDialog` export onto a cancellable `QThread`, added automatic 4×4 pagination and `(Missing)` handling in `generate_auto_pptx_report`, fixed `sharey=True` union-ylim & post-loop outside `Nominal` placement in both Graph Builder and Quick PPTX Report, filtered high-cardinality numeric vendor columns, and switched PPTX PNG sizing to `PIL.Image`.
- **UI, Interactivity & Dark Mode:** Kept Tabulate action bar (`Done`, `Export`, `Copy Image`) persistent outside sidebar, separated `Points` & `Line` summary controls to prevent Qt reparenting, wired `Hexbin` (`hexbin_aggregate`), `Size` zone scaling, summary stats, error intervals/bands, and `label_overrides`, fixed log-scale hit-testing, reversed-axis tooltip flip, crosshair reuse/hide, active-panel brush/lasso scoping, Local Data Filter >60 values & Favorites state round-trip, chunked IDW & all-NaN 3D guard in Flatness Heatmap, `WidgetWithChildrenShortcut` on Classic spec shortcuts, spinbox wheel guards, live Dark Mode parity, `closeEvent` signal disconnects, and missing EN/VI/ZH `i18n` keys.

## v3.3.3 — 2026-12-21
### Per-Row Y-Axis Label Fix & 2D Collision-Free Multi-Spec Label Engine
- **Consistent Per-Row Y-Axis Labels (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Removed the split `supylabel` vs `r_i == n_rows_g // 2` branch so both default and custom-renamed Y-axis labels render on **every** leftmost row panel (`c_i == 0`) with dynamic `labelpad` clear of outside `Nominal (...)` markers.
- **Shared 2D Non-Overlapping Spec & Nominal Solvers (`jmp_graph_builder.py`, `auto_pptx_report.py`):** Added `place_non_overlapping_spec_labels` (adaptive `semibold` sizing, horizontal clamping, multi-tier vertical staggering with hairline leaders, micro-halo background, and auto-Y headroom) and upgraded `place_nominal_outside_y_axis` (vertical deduplication & width return for clean Y-label padding).
- **Cross-Chart & Breakdown Matrix Tests (`tests/test_v330_optimization.py`):** Verified zero pairwise USL/LSL overlap and consistent per-row Y labels across 9 Graph Builder chart types × 5 vendor breakdown layouts and all Quick PPTX Report modes.

## v3.3.2 — 2026-12-19
### JMP PPTX Export Fix, Native Tabulate Tables, JMP/Flatness Heatmap & Instant Hover/Click Highlight
- **Zero-Overlap Export Alignment & Larger Typography (`jmp_graph_builder.py`, `auto_pptx_report.py`, `ui_shared.py`):** Dynamically repositioned outer `Group X` / `Group Y` headers on export margin adjustments so Chart Title sits strictly above `Group X` and Right Legend always sits cleanly to the right of `Group Y`; bumped UI and chart font scales across all windows.
- **Native Editable PPTX Tabulate & Unclipped Pixmap (`jmp_tabulate.py`, `jmp_graph_builder.py`):** Added `get_table_export_grid()` and direct `QPainter` table rendering (eliminating macOS Retina/viewport column clipping and row-index gutter clutter), and upgraded `export_streamlined_pptx` to emit native editable PowerPoint tables with exact merged headers and full column widths.
- **JMP + Flatness Heatmap in Graph Builder (`jmp_graph_builder.py`):** Replaced basic density imshow with JMP Blue-Gray-Red `pcolormesh` supporting Flatness-style continuous XYZ spatial binning, 2D density binning, categorical matrix heatmaps with cell labels, and a shared Colorbar.
- **Instant 60 FPS Hover & Click Highlight (`jmp_graph_builder.py`, `jmp_data_table.py`):** Added vectorized pixel-space hit-testing across Points and batched `LineCollection`s, 60 FPS blitted hover trajectory/point highlight with edge-safe tooltips, and instant in-place selection updates across click, brush, lasso, and legend interactions.

## v3.3.1 — 2026-12-18
### Multi-Stack Spec Preservation & Derived-Table Spec Propagation
- **Preserve All Specs Across 2+ Stacks (`jmp_models.py`):** Fixed `stack_dataframe` dropping `specs_by_col` entries from earlier stacks (e.g., Stack #1 categories) when performing a 2nd or 3rd stack; every stacked group (`Label`/`Data`, `Label 2`/`Data 2`, …) now retains full `USL`, `LSL`, and `Nominal` limits.
- **Multi-Spec Auto-Y Framing & Derived Table Propagation (`jmp_graph_builder.py`, `jmp_data_table.py`, `jmp_models.py`):** Included per-category `LSL`/`USL` bounds in Graph Builder auto-ylim calculation so spec limits are never clipped when switching between stacked label/data pairs, and propagated `specs_by_col` into derived tables (`Subset`, `Sort`, `Join`, etc.).

## v3.3.0 — 2026-12-18
### Performance & Zero-Visual-Regression Engine Optimization
- **Rust Excel Reader & Slim Dependencies (`insight_raw_reader.py`, `jmp_launcher.py`, `requirements.txt`):** Added `python-calamine` with automatic fallback (`fast_read_excel` / `fast_excel_sheet_names`) and removed unused `pyqtgraph` from `requirements.txt`.
- **Zero-Copy Lazy Multi-Stack (`core/columnar_table.py`, `jmp_models.py`):** Added 1-hop `IndexedColumnView` for 2nd+ stacks preserving `Keep All`, separated `Label 2`/`Data 2` columns, and exact `float64` values with dramatically reduced RAM & latency.
- **Batched Box Plot, 60 FPS Blitting & In-Place Selection (`jmp_graph_builder.py`):** Implemented 3-collection `draw_batched_boxplot`, Matplotlib canvas blitting for Hover/Crosshair/RectangleSelector, and in-place RGBA/linewidth selection updates without rebuilding figures.
- **Parallel PPTX Export & Faster Accurate Algorithms (`auto_pptx_report.py`, `stats_engine/geometry.py`, `stats_engine/regression.py`, `jmp_tabulate.py`):** Multi-threaded slide rendering in `generate_auto_pptx_report`, O(N) sliding-window LOESS, endpoint-anchored `cubic_spline_smooth`, OOS & envelope-preserving `oos_envelope_decimate`, and NumPy-vectorized Tabulate statistics.

## v3.2.2 — 2026-12-17
### Uniform Launch Workspace, Beginner Guide, O(1) Categorical Multi-Stack & All 16 Graph Builder Elements
- **Launch Workspace & Typography Unification (`jmp_launcher.py`, `ui_shared.py`, `jmp_graph_builder.py`, `jmp_data_table.py`):** Unified button layout (`JMP Mode`, `Quick Graph Mode`, `Quick PPTX Report`, `Export Mapped Excel (.xlsx)`) with identical color, sizing, centered alignment, no icon clutter, and consistent `pt` font scaling across all windows.
- **Beginner-Friendly Step-by-Step Guide (`ui_shared.py`, `jmp_launcher.py`):** Upgraded `GuidedTourDialog` with scrollable rich text and detailed 6-step onboarding instructions (EN / VI / ZH).
- **2nd+ Stack & Chart-Switching Speed (`core/columnar_table.py`, `jmp_models.py`, `jmp_graph_builder.py`):** Added O(1) dictionary-encoded `pd.Categorical` support in `ColumnarTable` and `stack_dataframe`, vectorized overlay deduplication on multi-stacked tables, cached font setup, and full rendering support for all 16 Graph Builder elements (`Violin`, `CDF`, `Heatmap`, `Variability`, `Control Chart (Xbar-R)`, `Control Chart (I-MR)`).

## v3.2.1 — 2026-12-16
### Auto Charting Tool Rename, Unslop JMP-Authentic UI, Multi-Stack Separation & 2-Vendor Auto PPTX
- **Application Rename (`version.py`):** Renamed project to **Auto Charting Tool** (`v3.2.1`).
- **JMP-Authentic UI Polish (`ui_shared.py`, `jmp_launcher.py`, `auto_pptx_report.py`):** Replaced generic teal/pill button styles with native JMP desktop styling (neutral `#f2f2f4` surfaces, crisp `4px` borders, restrained JMP Cobalt `#1e56a0` primary accent), and redesigned **Launch Workspace** into clear **Analysis Modes** (with 24×24 icons) and **Data Export** sections.
- **Multi-Stack Separation & Speed (`jmp_models.py`, `jmp_stack_dialog.py`):** Restored default `Keep All` behavior on 2nd+ stack while auto-disambiguating output column names (`Label 2` / `Data 2`, etc.) so prior stacked columns are preserved alongside full vectorized speed optimizations.
- **Auto PPTX 2-Vendor Fallback (`auto_pptx_report.py`):** Non-template measurement groups now automatically inherit the dataset's primary 2-vendor `(Group X × Group Y)` breakdown pair instead of defaulting to a single or empty breakdown.

## v3.2.0 — 2026-12-16
### Auto Export PPTX Macro, Multi-Stack Speed, Synchronized Typography & Matplotlib-Only Graph Builder
- **Auto Export PPTX Report (`auto_pptx_report.py`, `jmp_launcher.py`, `jmp_data_table.py`):** Added Macro-style **Auto Export PPTX** analyzing mapped data for all 11 Fleet metrics and generic metric groups, Vendor breakdown columns, selectable chart types (`Line`, `Box Plot + Smoother / Mean`, `Points`), and `Pass/Fail Tabulate` slides using the Matplotlib Print engine.
- **Multi-Stack Performance & Lineage (`jmp_models.py`, `jmp_stack_dialog.py`):** Vectorized `float64` contiguous `stack_dataframe` with `parent_model` / `root_model` / `stack_depth` lineage, `ID / Vendor Only` default on 2nd+ stack, and live `N × K` row estimate.
- **Matplotlib-Only Graph Builder & Fast Chart Switching (`jmp_graph_builder.py`):** Removed PyQtGraph Fast mode and `btn_engine` toggle; vectorized categorical grouping, `LineCollection` overlay batching, and debounced element switching for smooth rendering on 2nd+ stacked tables.
- **Synchronized Typography, Outside-Y Nominal & Export Decorations (`jmp_graph_builder.py`):** Unified X/Y tick & spec label font scaling, `Nominal (...)` placed outside the left Y-axis (replacing colliding Y-ticks), Chart Title + Right-Side Legend in exported PNG/PDF/PPTX, and **Tabulate Data Sheet** selector (`Mapped` vs `Stacked`) in `ExportModeDialog`.

## v3.0.1 — 2026-12-14
### Embedded Spec Extraction Fix & Full-Frame Crisp Graph Builder Canvas
- **Restored Embedded Spec Limits on Data Table Open:** Fixed `insight_raw_reader.py` to detect PE-Format (`USL(mm)` / `LSL(mm)` / `Nominal` / `Target` in any column, including `Limit` col) and Insight Raw limit rows, strip them cleanly before data typing, and preserve all `specs_by_col` into Data Table & Graph Builder.
- **Full-Frame Crisp Graph Builder Canvas:** Removed the `QScrollArea` wrapper around `FigureCanvasQTAgg` that caused chart clipping and macOS Retina horizontal scroll smearing; charts now always fit cleanly within the viewport with debounced `resizeEvent` recalculation, adaptive font scaling, and 300-DPI tight exports.
- **Unified Scrollable Mapping & Clean Column Names:** Scrollable left mapping panel with non-clipping searchable dropdowns across JMP Launcher, Classic Mode, and TopSub vs FATP; no column source prefixes added after mapping; automatic numeric dtype preservation on Data Table open; Tabulate top column-name banner header row.

## v3.0.0 — 2026-12-12
### Legacy v2.5.0 Sync, 2-Part Build Matrix Parser, Column Prefixes & JMP Graph/Tabulate Polish
- **Legacy v2.5.0 Sync:** Synchronized Classic Mode (`auto_charting_app.py`), TopSub vs FATP (`topsub_comparison_window.py`), and Flatness Heatmap (`flatness_heatmap.py`) with the v2.5.0 baseline and latest stability fixes.
- **Streamlined Launcher (`jmp_launcher.py`):**
  - **Direct Measurement Preview:** Removed the redundant format selector for immediate measurement file preview.
  - **`"Open Data Table"` Rename & Direct Excel Export:** Renamed the primary launch button to **"Open Data Table"** and added **Export Mapped Excel** directly from the Launcher.
  - **Searchable Mapping Dropdowns:** Added searchable mapping dropdowns with clear file + role labels.
- **2-Part Build Matrix Parser (`bm_parser.py`):** Splits Build Matrix sheets into **Table 1** (Summary / Notes keeping all rows) and **Table 2** (Detailed BOM `Component -> Vendor` running values joined with `" | "`).
- **UI-Only Column Prefixes (`Raw:` / `ML:` / `BM:`):** Displays source prefixes (`Raw:`, `ML:`, `BM:`) in the UI to distinguish column origins while automatically stripping prefixes on all exports.
- **Data Table Type Conversion (`jmp_data_table.py`):** Added `Numeric <-> Character` column data type conversion in the Data Table.
- **Zero-Overlap, Zero-Skip Faceted Layout & 300-DPI Export (`jmp_graph_builder.py`):** Zero-overlap, zero-skip 2×2+ faceted X-axis and Per-Factor Mean layout with progressive label tilt and crisp 300-DPI export.
- **Thinner JMP-Style Lines & Easier Picking:** Refined line thickness to match JMP styling with a wider hit radius for easier click-to-pick selection.
- **Interactive Legend Swatches & Label Highlight:** Added clickable Legend color swatches (`QColorDialog`) for live color customization and Legend label click-to-highlight.
- **Tabulate Copy Table as Image (`jmp_tabulate.py`):** Added **Copy Table as Image** to copy the formatted Tabulate summary directly to the system clipboard.
- **Streamlined PDF / PPTX Export:** Simplified PDF and PowerPoint export options to **`Chart Only`** vs **`Chart + Tabulate`**.

## v2.9.0 — 2026-12-12
### Exact JMP Tabulate UI, Non-Overlapping Smart-Rotated Labels & Scaled Multi-Spec Labels
- **Exact JMP Tabulate UI (`jmp_tabulate.py`):** Refined Tabulate to match JMP's layout with interactive row/column resizing, merged multi-level Excel export, and no Vendor Commonality clutter.
- **100% Non-Overlapping X-Axis & Per-Factor Mean Labels:** Smart geometry-driven label rotation (`0°`/`38°`/`90°`) with panel-adaptive font scaling ensures X-axis ticks and Per-Factor Mean labels never overlap across dense or faceted panels.
- **Scaled Edge-Safe Multi-Spec Labels:** Multi-spec `USL`, `LSL`, and `Nominal` labels dynamically scale and stay safely inside panel edges.

## v2.8.0 — 2026-12-12
### Graph Builder Polish, Multi-Spec Labels, Data Table Toolbar & Nested Tabulate
- **Non-Overlapping Adaptive X Ticks:** Automatically strides and sizes X-axis tick labels so dense factor axes stay legible without overlap.
- **Multi-Spec Per-Segment Reference Labels:** Renders per-segment `USL`, `LSL`, and `Nominal` labels cleanly across multi-spec plots.
- **Caption Box `"Mean"` Inside Plot Frame:** Places the Caption Box `"Mean"` summary inside the plot frame for a tighter, authentic JMP layout.
- **Double-Click Inline Title Rename:** Supports double-clicking chart and axis titles to edit/rename them inline directly on the canvas.
- **Crisp JMP Box Plots with Small Adaptive Outliers:** Refined JMP Box Plot rendering with crisp edges and small adaptive outlier markers.
- **Prominent 24×24 Icon+Text Data Table Toolbar (`jmp_data_table.py`):** Upgraded the Data Table toolbar with larger 24×24 icons and text labels for key actions.
- **Nested Multi-Level `Tabulate` Pivot Table (`jmp_tabulate.py`):** Added multi-level nested grouping with merged headers and an `All` total summary row.

## v2.7.0 — 2026-12-12
### Spec Limits Excel Paste/Filter, Tabulate, Local Filter Search & Tool Cursors
- **Upgraded `SpecLimitsDialog` (`jmp_data_table.py`):** Added `Ctrl/Cmd+C` copy and `Ctrl/Cmd+V` rectangular multi-cell paste (Excel TSV or internal cells), plus an Excel-style header filter bar (`Search` box, `All / Missing Spec / Has Spec` filter, and `Apply to Filtered` quick action).
- **Data Table `Tabulate` & Close Prompt (`jmp_data_table.py`):** Added **Tabulate** toolbar button opening `JMPTabulateWindow`, and `closeEvent` prompting `Save` (Excel `.xlsx` / CSV `.csv`), `Don't Save`, or `Cancel` (skipped in offscreen/suppressed mode).
- **Local Data Filter Value Search (`jmp_local_filter.py`):** Added a live `"Search values..."` `QLineEdit` inside every filter card right above the value toggle buttons.
- **Toolbar Icons & Custom Tool Cursors (`jmp_icons.py`):** Added `"Reset View"` to `make_toolbar_icon` and `make_tool_cursor(tool_name)` returning custom `QCursor` shapes for all interactive tools (`Arrow`, `Help`, `Selection`, `Scroller`, `Grabber`, `Brush`, `Lasso`, `Magnifier`, `Crosshair`, `Ruler`).

## v2.6.0 — 2026-12-12
### JMP Graph Builder Polish, 12-Icon Toolbar & Local Data Filter
- **JMP Typography & Non-Overlapping X Labels:** Refined Graph Builder typography and adaptive X-axis label layout so dense factor labels remain crisp and non-overlapping.
- **Exact Element Styling:** Exact JMP styling for Box Plot, Points, Line, and Line+Box Plot combinations, plus **Group X / Group Y** faceted beige headers.
- **12-Icon JMP Top-Right Toolbar (`jmp_icons.py`):** Added full 12-icon JMP toolbar with **Selection** (including clipboard copy), **Grabber** pan/zoom, **Show Data Table** (raises/focuses the exact source `JMPDataTableWindow`), and **Local Data Filter** (`jmp_local_filter.py`) supporting multi-column **AND/OR** filtering.
- **Workflow & Axis Interaction:** Added **Undo / Start Over / Done** actions, direct axis drag pan/zoom, and double-click **Axis Settings** dialog.

## v2.5.0 — 2026-12-11
### JMP-Style Multi-Window Architecture (Launcher -> Data Table -> Stack -> Graph Builder)
- **Unit Mapping Launcher (`jmp_launcher.py`):** New default entry window (`JMPLauncherWindow`) preserving all SN + Build Matrix Config mapping, Insight Raw header selection, fuzzy match, deduplication, and sheet spec auto-extraction, with a primary **"Open Data Table (JMP)"** button and quick-launch buttons for **Top Sub vs FATP**, **Flatness Heatmap (2D/3D)**, **Classic Mode**, Light/Dark theme, and EN/ZH/VI language switcher.
- **JMP Data Table (`jmp_data_table.py`) & Reactive Model (`jmp_models.py`):** Virtualized Data Table window with live `Columns` / `Rows` sidebar, `Data Filter`, `Spec Limits` editor, right-click row actions, and 2-way `selectionChanged` sync.
- **Stack Dialog (`jmp_stack_dialog.py`):** JMP-style column stacking into `(Label, Data)` with `Stack By Row`, `Eliminate missing rows`, `Move Columns`, and `Non-stacked columns` options while preserving `specs_by_col`.
- **Drag & Drop Graph Builder (`jmp_graph_builder.py` & `jmp_axis_dialog.py`):** Exact JMP Graph Builder layout with 16 element icon toggles, right-rail Legend, drag-out-to-delete drop zones, **Y/X Axis Settings** dialog (`Scale`, `Tick/Bin Increment`, `Axis Label Row`, `Reference Lines` / shaded `Allow Ranges` Spec Zones, live `Preview`), hover tooltip, 2-way canvas brush/click selection sync, **Done** presentation mode, and `PNG / PDF / PPTX / Excel` export.
- **Top Sub vs FATP JMP Bridge:** Added **"Open in JMP Table / Graph Builder"** button in `TopSubComparisonWindow` to open paired TopSub + FATP data and specs directly in `JMPDataTableWindow`.
- **Classic Mode Preserved:** `AutoChartingWindow` remains intact and accessible via **Classic Mode** in the launcher.

## v2.4.0 — 2026-12-11
### Top-Strip Per-Factor Means, Multi-SN Highlight, TopSub Fail Fix & 3D Scan Model
- **Top-Strip Per-Factor Means:** Moved all per-point mean values (Vendor Comparison, TopSub vs FATP Boxplot, and `Per Factor` Caption Box option) into a clean non-overlapping header strip above the plot with adaptive stride for dense X points.
- **Collapsible JMP Controls & Multi-SN Highlight:** Added collapse/expand toggle to `JMPChartControlsBar`, plus a scrollable checkable Unit SN list and direct comma-separated SN search/input to highlight one or multiple units simultaneously.
- **Fail SN Search & Show All / None:** Added live search/input + `Show All` and `None` buttons to the Fail SN table in both Main App and TopSub vs FATP windows.
- **TopSub vs FATP Fail Trajectory Fix:** Fixed Fail SN selection mapping (`fatp_sn_key` -> `__unit_key`) via `sn_aliases` so selecting Fail SNs in the table reliably renders their TopSub vs FATP trajectories.
- **3D Scan Flatness Model:** Upgraded `view_3d=True` in `flatness_heatmap.py` with discrete 14-band `3D Scan Rainbow` colormap, rounded chassis silhouette, Bottom Case rubber-foot markers, and hollowed-out Top Case Keyboard & Trackpad cutouts.

## v2.3.0 — 2026-12-11
### Interactive JMP Controls, Flatness Heatmap, Dark Mode & TopSub Parity
- **Vendor Breakdown Sync & Flexible Faceting:** Independent vendor/breakdown filter refresh preserving user selections across auto-map; supports row-only, column-only, and same-field breakdowns without empty cross-panels.
- **Interactive JMP Chart Preview:** Added `JMPChartControlsBar` (Y Min/Max, Major Step, Minor Ticks, Pass/Fail/Highlight colors, Caption Box stats) and click-to-highlight unit lines with dimming of other units.
- **Flatness Heatmap Mode (`flatness_heatmap.py`):** Dedicated Top Case / Bottom Case flatness heatmap workspace supporting CMM `:BEGIN/:END` raw data (UTF-16/UTF-8 `.xls`/`.txt`/`.csv`/`.xlsx`), JMP `.jrp` scripts, 2D grids, XYZ, and multi-unit tables; auto-detects Top Case (6×8 bins, preserving empty cutouts) vs Bottom Case (12×8 bins), JMP Blue-Gray-Red colormap, interactive Z-height sliders, X/Y bin controls, contours, and 3D surface view.
- **Vendor Comparison & Commonality:** Paired box plots + connected mean curves + per-point mean annotations on Vendor Comparison Chart; real field titles in Vendor Commonality summary; compact 2-column Fail Unit preview with full 3-column details in exports.
- **TopSub vs FATP Parity:** Added Fuzzy Match + threshold, fixed Vendor/Breakdown faceting, and synced all v2.3.0 enhancements.
- **UX & Polish:** Light/Dark theme switcher, `?` help badges and step-by-step Quick Start Guide, expanded Insight Raw preview (50×30 + load-more), color-coded status bar, Single Spec auto-fill, and mouse-wheel lock on field dropdowns.

## v2.2.0 — 2026-12-10
### Cross-Platform ZIP/Venv Support, Bug Fixes & Precision UI Redesign
- **Python 3.10–3.15 & pandas 3.x Wheel Fix:** Updated `requirements.txt` (`pandas>=2.2,<4`, `pytest>=8`, `Pillow>=10.0`) so Windows and macOS users on Python 3.10–3.15 install prebuilt binary wheels cleanly without C/Meson compiler errors.
- **Smart Launcher (`run_app.py`):** Added active virtual environment detection (`venv` / `conda` / `uv`), fast offline-safe dependency caching via `.auto_charting_deps.json`, macOS Homebrew/Framework Python discovery, Windows Microsoft Store stub filtering, ASCII-safe console output, and `--check`, `--reinstall`, `--upgrade`, `--isolated` flags.
- **Cross-Platform Precision Metrology Light UI:** Applied `Fusion` style with an explicit light `QPalette` immune to macOS/Windows Dark Mode bleed, native macOS/Windows typography, two-tier header + file source bar, 2-row chart toolbar, screen-clamped window sizing (`960×620` minimum for 13" laptops and Windows DPI scaling), and complete `:disabled` / focus states.
- **Bug Fixes:** Fixed `InsightHeaderDialog` column labels beyond `Z` (`AA`, `AB`, ...), `TopSubComparisonWindow.start_over()` full state reset, localized `err_map_topsub_first`, `QIntValidator` + safe parsing for max line count, Matplotlib figure cleanup on re-render/close, and `Ctrl/Cmd+O` / `Ctrl/Cmd+0` shortcuts.

## v2.1.0 — 2026-12-05
### New Capabilities & Improvements
- **Build Matrix Config Transpose & Bridging:** Added `read_build_matrix_sheet` and `map_build_matrix` to automatically transpose horizontal `Configs` Build Matrix sheets (e.g. `FATP`) and bridge the Fleet data.
- **Smart Vendor & Breakdown Field Filtering + Search:** Mapping List columns are filtered strictly to `*vendor*` fields while all Build Matrix columns remain available; added live keyword search.
- **Top Sub vs FATP Fleet Comparison Mode:** Added a dedicated comparison workspace.
- **Interactive Chart Stretch (X / Y):** Added chart stretching controls.
- **Strict Auto-Fill from Sheet Limits:** Auto-fill uses only currently selected measurement columns.
- **PowerPoint Report Export:** Added editable report generation.

## v2.0.1 — 2026-12-05
### Installer Script Fix
- Build scripts resolve and change to their own directory automatically.

## v2.0.0 — 2026-12-05
### Rebranding & Architecture
- Renamed the application and consolidated the modular codebase.
- Added centralized semantic versioning.
- Added multilingual desktop UI, interactive chart preview, chart exports, and cross-platform installer builders.

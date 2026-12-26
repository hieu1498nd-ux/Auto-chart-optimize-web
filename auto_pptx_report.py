"""Quick Summary Report exporter (Keynote .key & PowerPoint .pptx).

Implements the exact 1920x1080 slide layout matching ``Cosmetic summary template.key``:
- Top-left mixed-color title: ``<Project/Build>`` (#4294F7) + `` | <Metric Title>`` (#919191)
- Top-right metadata badge (#DEEBFC fill): ``Last Updated by`` / ``Last Updated on``
- Full-width divider line (x=40..1880, y=108, 1.5 pt, #B0B0B0)
- Upper-left ``Failure rate`` & ``Findings`` summary block
- Upper-right 300-DPI JMP Tabulate table PNG
- Bottom-left 300-DPI Multi-Line chart PNG (Group X top x Group Y right facets + Pass/Fail + specs)
- Bottom-right 300-DPI Box Plot + Smoother chart PNG (Group X top facets, Overlay = Vendor Y + specs)
"""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
import io
import math
import os
import re
import threading
from pathlib import Path
from typing import Callable

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from PIL import Image
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from data_cleaner import normalize_display_text
from i18n import DEFAULT_LANGUAGE, tr
from jmp_graph_builder import (
    JMP_FAIL_CRIMSON,
    JMP_PASS_BLUE,
    JMP_PASS_SPAGHETTI,
    apply_staggered_x_ticks,
    compute_adaptive_axis_layout,
    draw_batched_boxplot,
    place_nominal_outside_y_axis,
    place_non_overlapping_spec_labels,
)
from jmp_models import JMPDataTableModel
from keynote_report_exporter import KeynoteSlideSpec, export_keynote_deck, is_keynote_available
from stats_engine.regression import cubic_spline_smooth
from ui_shared import disable_wheel_on_combos, get_current_language, get_language_bus

_MPL_RENDER_LOCK = threading.Lock()

# Distinct component vendor overlay colors (JMP Graph Builder palette)
_VENDOR_OVERLAY_PALETTE: list[str] = [
    "#406EC8",  # Blue
    "#C84B59",  # Crimson Red
    "#2E8B57",  # Sea Green
    "#D97706",  # Amber
    "#7C3AED",  # Violet
    "#0891B2",  # Cyan
    "#BE185D",  # Magenta
    "#4B5563",  # Slate
]

# ── Standard Template Metric Catalog (11 Standard Groups) ───────────────────
# Note: Vendor Mapping Rules match the Quick Summary Report spec:
#   DH2TC: GX = Top Case VEndor, GY/Overlay = Housing VEndor
#   BC2TC: GX = Top Case VEndor, GY/Overlay = Bottom Case VEndor
#   TP2TC: GX = Top Case VEndor, GY/Overlay = TrackPad VEndor
#   IO2TC: GX = Top Case VEndor, GY/Overlay = IO Vendor (fallback Housing/AudioJack/USB)
_FLEET_TEMPLATES: list[dict[str, object]] = [
    {
        "key": "20(BC2TC GAP)",
        "pattern": re.compile(r"^20[A-Z]{2}$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "Bottom Case VEndor",
        "summary_style": "box_smoother",
    },
    {
        "key": "21(BC2TC OFFSET)",
        "pattern": re.compile(r"^(?:21[A-Z]{2}|221[A-Z])$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "Bottom Case VEndor",
        "summary_style": "box_smoother",
    },
    {
        "key": "2.1(AJ2TC GAP)",
        "pattern": re.compile(r"^2[.,]1[A-Z]$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "IO Vendor",
        "group_y_fallbacks": ("AudioJack Board VEndor", "Housing VEndor"),
        "summary_style": "box_smoother",
    },
    {
        "key": "2.2(AJ2TC OFFSET)",
        "pattern": re.compile(r"^2[.,]2[A-Z]$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "IO Vendor",
        "group_y_fallbacks": ("AudioJack Board VEndor", "Housing VEndor"),
        "summary_style": "box_smoother",
    },
    {
        "key": "3.1(USB2TC GAP)",
        "pattern": re.compile(r"^3[.,]1[A-Z]$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "IO Vendor",
        "group_y_fallbacks": ("USBC Flex VEndor", "Housing VEndor"),
        "summary_style": "box_smoother",
    },
    {
        "key": "4.1(USB2TC GAP)",
        "pattern": re.compile(r"^4[.,]1[A-Z]$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "IO Vendor",
        "group_y_fallbacks": ("USBC Flex VEndor", "Housing VEndor"),
        "summary_style": "box_smoother",
    },
    {
        "key": "3.2&4.2Offset",
        "pattern": re.compile(r"^(?:3[.,]2|4[.,]2)[A-Z]$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "IO Vendor",
        "group_y_fallbacks": ("USBC Flex VEndor", "Housing VEndor"),
        "summary_style": "box_smoother",
    },
    {
        "key": "10(DH2TC GAP)",
        "pattern": re.compile(r"^10[A-Z]{2}$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "Housing VEndor",
        "summary_style": "box_smoother",
    },
    {
        "key": "11(DH2TC OFFSET)",
        "pattern": re.compile(r"^11[A-Z]{2}$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "Housing VEndor",
        "summary_style": "box_smoother",
    },
    {
        "key": "30(TP2TC GAP)",
        "pattern": re.compile(r"^30[A-Z]{2}$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "TrackPad VEndor",
        "summary_style": "box_smoother",
    },
    {
        "key": "31(TP2TC offset)",
        "pattern": re.compile(r"^31[A-Z]{2}$", re.IGNORECASE),
        "group_x": "Top Case VEndor",
        "group_y": "TrackPad VEndor",
        "summary_style": "box_smoother",
    },
]


def _norm_token(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalize_display_text(s).lower())


def _sorted_levels(series: pd.Series) -> list[str]:
    """Return unique string levels sorted ascending case-insensitively, '(Missing)' last."""
    vals = list(dict.fromkeys(series.fillna("(Missing)").astype(str).tolist()))
    return sorted(vals, key=lambda s: (s == "(Missing)", s.casefold(), s))


def _descriptive_metric_group_name(
    pref: str,
    cols: list[str],
    status_col: str | None,
    all_cols: list[str],
) -> str:
    """Preserve descriptive parenthetical suffixes (e.g. '12' -> '12(VW2TC GAP)') when available."""
    clean_pref = normalize_display_text(pref)
    if not re.match(r"^\d+(?:[.,]\d+)?$", clean_pref):
        return clean_pref

    esc = re.escape(clean_pref)
    pat_paren = re.compile(rf"^{esc}(?!\d)\s*\(([^)]+)\)", re.IGNORECASE)

    # 1. Check matched status column first
    if status_col:
        m = pat_paren.match(normalize_display_text(status_col))
        if m:
            return f"{clean_pref}({m.group(1).strip()})"

    # 2. Scan all columns for '<pref>(<desc>)' headers (e.g. '12(VW2TC GAP)', '12\n(VW2TC GAP)')
    for c in all_cols:
        if c in cols:
            continue
        m = pat_paren.match(normalize_display_text(c))
        if m:
            return f"{clean_pref}({m.group(1).strip()})"

    # 3. Scan grouped measurement columns if all share a parenthetical suffix
    suffixes = []
    for c in cols:
        m = re.search(r"\(([^)]+)\)\s*$", normalize_display_text(c))
        if m:
            suffixes.append(m.group(1).strip())
    if suffixes and len(suffixes) == len(cols) and len({s.casefold() for s in suffixes}) == 1:
        return f"{clean_pref}({suffixes[0]})"

    return clean_pref


def _short_vendor_label(col_name: str | None) -> str:
    if not col_name:
        return ""
    s = normalize_display_text(col_name)
    low = s.lower()
    if "top case" in low:
        return "TC vendor"
    if "bottom case" in low:
        return "BC vendor"
    if "housing" in low:
        return "HSG vendor"
    if "trackpad" in low:
        return "TP vendor"
    if "audiojack" in low or "audio jack" in low:
        return "AJ vendor"
    if "usbc" in low or "usb" in low:
        return "USB vendor"
    if "io " in low or low == "iovendor":
        return "IO vendor"
    return s


def _friendly_metric_title(metric_name: str) -> str:
    """Turn '11(DH2TC OFFSET)' -> 'DH2TC offset', keeping clean titles for custom metrics."""
    clean = normalize_display_text(metric_name)
    m = re.match(r"^\d+(?:[.,]\d+)?\s*\(([^)]+)\)$", clean)
    if m:
        inner = m.group(1).strip()
        words = inner.split()
        out_words = [
            w.lower() if w.upper() in {"OFFSET", "GAP", "TEST", "UNIFORMITY", "ROTATION", "STRAIGHTNESS"} else w
            for w in words
        ]
        return " ".join(out_words)
    return clean


@dataclass
class MetricGroup:
    """One detected measurement metric group ready for Quick Summary Report export."""

    name: str
    columns: list[str]
    default_group_x: str | None = None
    default_group_y: str | None = None
    default_summary_style: str = "box_smoother"
    status_col: str | None = None
    pass_count: int = 0
    fail_count: int = 0
    source_sheet: str = ""
    model_index: int = 0


@dataclass
class DatasetReportAnalysis:
    """Detected metrics, vendor breakdown columns, and SN column for a dataset."""

    metrics: list[MetricGroup] = field(default_factory=list)
    vendor_columns: list[str] = field(default_factory=list)
    sn_column: str = ""


def _resolve_col_fuzzy(target: str, columns: list[str]) -> str | None:
    if target in columns:
        return target
    t_norm = _norm_token(target)
    if not t_norm:
        return None
    for c in columns:
        if _norm_token(c) == t_norm:
            return c
    for c in columns:
        if t_norm in _norm_token(c):
            return c
    return None


def _compute_pass_fail_series(
    df: pd.DataFrame,
    metric: MetricGroup,
    specs_by_col: dict[str, dict[str, float | None]],
) -> pd.Series:
    """Return 'Pass'/'Fail' Series per row.

    When ``metric.status_col`` is present, rows with explicit status text use it;
    any row where ``status_col`` is blank/NaN (e.g., after sentinel cleaning) is
    evaluated directly against the metric's LSL/USL limits instead of defaulting
    blindly to ``"Pass"``.
    """
    n_rows = len(df)
    if n_rows == 0:
        return pd.Series([], index=df.index, dtype=object)

    # Precompute spec-limit failure mask (used when status_col is absent or blank/NaN on a row)
    spec_fail_mask = np.zeros(n_rows, dtype=bool)
    has_any_spec = False
    for col in metric.columns:
        if col not in df.columns:
            continue
        sp = specs_by_col.get(col)
        if not sp:
            continue
        lsl = sp.get("LSL")
        usl = sp.get("USL")
        if lsl is None and usl is None:
            continue
        has_any_spec = True
        vals = pd.to_numeric(df[col], errors="coerce").to_numpy(dtype=float)
        fin = np.isfinite(vals)
        if lsl is not None:
            spec_fail_mask |= fin & (vals < float(lsl))
        if usl is not None:
            spec_fail_mask |= fin & (vals > float(usl))

    if metric.status_col and metric.status_col in df.columns:
        raw_series = df[metric.status_col]
        is_blank = raw_series.isna()
        raw_str = raw_series.where(~is_blank, "").astype(str).str.strip().str.casefold()
        is_blank = is_blank | raw_str.isin({"", "nan", "none", "null", "n/a", "#n/a"})
        explicit_fail = raw_str.isin({"fail", "ng", "oos", "false", "0"})
        if has_any_spec:
            final_fail = np.where(is_blank.to_numpy(dtype=bool), spec_fail_mask, explicit_fail.to_numpy(dtype=bool))
        else:
            final_fail = explicit_fail.to_numpy(dtype=bool)
        return pd.Series(np.where(final_fail, "Fail", "Pass"), index=df.index)

    return pd.Series(np.where(spec_fail_mask, "Fail", "Pass"), index=df.index)


def analyze_dataset_for_report(
    model: JMPDataTableModel,
    *,
    source_sheet: str = "",
    model_index: int = 0,
) -> DatasetReportAnalysis:
    """Analyze a mapped/raw JMPDataTableModel to discover available metrics and vendor columns."""
    df = model.df
    all_cols = [str(c) for c in df.columns]
    numeric_cols = [c for c in all_cols if model.column_types.get(c) == "Numeric"]
    used_cols: set[str] = set()
    metrics: list[MetricGroup] = []
    sheet_label = normalize_display_text(source_sheet or model.name or "")

    # 0. Detect candidate Vendor / Breakdown columns upfront
    vendor_kw = (
        "vendor", "supplier", "config", "build", "site", "line",
        "fixture", "cavity", "case", "housing", "trackpad", "flex", "audio", "io",
    )
    vendors: list[str] = []
    for c in all_cols:
        if c == model.sn_column:
            continue
        low = normalize_display_text(c).lower()
        is_char = model.column_types.get(c, "Character") != "Numeric"
        nunique = int(df[c].nunique(dropna=True)) if len(df) else 0
        if (is_char and 1 <= nunique <= 15) or (any(k in low for k in vendor_kw) and (is_char or nunique <= 15)):
            vendors.append(c)

    # 1. Match standard template metric patterns (preserving exact DataFrame column names)
    for tmpl in _FLEET_TEMPLATES:
        pat: re.Pattern[str] = tmpl["pattern"]  # type: ignore[assignment]
        matched = [c for c in numeric_cols if c not in used_cols and pat.match(normalize_display_text(c))]
        if not matched:
            continue
        used_cols.update(matched)
        key = str(tmpl["key"])
        gx = _resolve_col_fuzzy(str(tmpl["group_x"]), all_cols)
        gy = _resolve_col_fuzzy(str(tmpl["group_y"]), all_cols)
        if gy is None:
            for fb in tmpl.get("group_y_fallbacks", ()):  # type: ignore[union-attr]
                gy = _resolve_col_fuzzy(str(fb), all_cols)
                if gy is not None:
                    break
        status_col = _resolve_col_fuzzy(key, all_cols)
        if status_col in matched:
            status_col = None
        mg = MetricGroup(
            name=key,
            columns=matched,
            default_group_x=gx,
            default_group_y=gy,
            default_summary_style=str(tmpl["summary_style"]),
            status_col=status_col,
            source_sheet=sheet_label,
            model_index=model_index,
        )
        pf = _compute_pass_fail_series(df, mg, model.specs_by_col)
        mg.fail_count = int((pf == "Fail").sum())
        mg.pass_count = int((pf == "Pass").sum())
        metrics.append(mg)

    # Determine fallback 2-vendor pair (Group X, Group Y)
    gx_counts = Counter(m.default_group_x for m in metrics if m.default_group_x)
    gy_counts = Counter(m.default_group_y for m in metrics if m.default_group_y)
    fallback_gx = gx_counts.most_common(1)[0][0] if gx_counts else None
    fallback_gy = gy_counts.most_common(1)[0][0] if gy_counts else None

    status_cols_set = {m.status_col for m in metrics if m.status_col}
    clean_vendors = [v for v in vendors if v not in status_cols_set] or vendors
    if fallback_gx is None and clean_vendors:
        fallback_gx = next(
            (v for v in clean_vendors if "top" in normalize_display_text(v).lower() and "vendor" in normalize_display_text(v).lower()),
            clean_vendors[0],
        )
    if fallback_gy is None or fallback_gy == fallback_gx:
        fallback_gy = next(
            (v for v in clean_vendors if v != fallback_gx and "vendor" in normalize_display_text(v).lower()),
            next((v for v in clean_vendors if v != fallback_gx), fallback_gy),
        )
    if fallback_gy is None and clean_vendors:
        fallback_gy = next((v for v in clean_vendors if "config" in v.lower()), None)

    for mg in metrics:
        if mg.default_group_x is None and fallback_gx and fallback_gx != mg.default_group_y:
            mg.default_group_x = fallback_gx
        if mg.default_group_y is None and fallback_gy and fallback_gy != mg.default_group_x:
            mg.default_group_y = fallback_gy

    # 2. Group remaining numeric columns by shared prefix and inherit 2-vendor breakdown
    prefix_buckets: dict[str, list[str]] = {}
    for c in numeric_cols:
        if c in used_cols:
            continue
        clean_c = normalize_display_text(c)
        m_num = re.match(r"^(\d+(?:[.,]\d+)?)[A-Za-z]{1,3}(?:\s*\([^)]+\))?$", clean_c)
        m_sep = re.match(r"^([A-Za-z0-9]+?)[_\-\s]+\d+$", clean_c)
        if m_num:
            pref = m_num.group(1)
        elif m_sep:
            pref = m_sep.group(1)
        else:
            pref = clean_c
        prefix_buckets.setdefault(pref, []).append(c)

    for pref, cols in prefix_buckets.items():
        if len(cols) < 2:
            continue
        used_cols.update(cols)
        clean_pref = normalize_display_text(pref)
        status_col = None
        if re.match(r"^\d+(?:[.,]\d+)?$", clean_pref):
            exact_pat = re.compile(rf"^{re.escape(clean_pref)}(?!\d)(?:\s*\([^)]+\))?$", re.IGNORECASE)
            for c in all_cols:
                if c not in cols and exact_pat.match(normalize_display_text(c)):
                    status_col = c
                    break
        if status_col is None:
            cand = _resolve_col_fuzzy(pref, all_cols)
            if cand not in cols:
                # Guard against bare numeric prefix matching unrelated columns like '120' or '12AA'
                if not re.match(r"^\d+(?:[.,]\d+)?$", clean_pref):
                    status_col = cand
        if status_col in cols:
            status_col = None
        display_name = _descriptive_metric_group_name(pref, cols, status_col, all_cols)
        mg = MetricGroup(
            name=display_name,
            columns=cols,
            default_group_x=fallback_gx,
            default_group_y=fallback_gy,
            default_summary_style="box_smoother" if len(cols) > 15 else "box_mean",
            status_col=status_col,
            source_sheet=sheet_label,
            model_index=model_index,
        )
        pf = _compute_pass_fail_series(df, mg, model.specs_by_col)
        mg.fail_count = int((pf == "Fail").sum())
        mg.pass_count = int((pf == "Pass").sum())
        metrics.append(mg)

    return DatasetReportAnalysis(
        metrics=metrics,
        vendor_columns=clean_vendors,
        sn_column=model.sn_column,
    )


def _contiguous_runs(arr: np.ndarray) -> list[tuple[int, int, float]]:
    runs: list[tuple[int, int, float]] = []
    i = 0
    while i < len(arr):
        if not np.isfinite(arr[i]):
            i += 1
            continue
        v = float(arr[i])
        j = i
        while j + 1 < len(arr) and np.isfinite(arr[j + 1]) and abs(float(arr[j + 1]) - v) <= 1e-9:
            j += 1
        runs.append((i, j, v))
        i = j + 1
    return runs


def render_metric_chart_png(
    model: JMPDataTableModel,
    metric: MetricGroup,
    *,
    chart_kind: str = "line",
    group_x: str | None = None,
    group_y: str | None = None,
    sn_col: str | None = None,
    dpi: int = 300,
    df_override: pd.DataFrame | None = None,
    gx_subset: list[str] | None = None,
    gy_subset: list[str] | None = None,
    page_suffix: str = "",
    overlay_vendor_y: bool = False,
    figsize: tuple[float, float] = (9.53, 5.95),
) -> bytes:
    """Render a crisp JMP Graph Builder chart PNG for Quick Summary Report.

    - ``chart_kind == "line"``: multi-line spaghetti plot faceted by Group X (top) x Group Y (right),
      colored by Pass/Fail with USL/LSL/Nominal spec overlay.
    - ``chart_kind in ("box_smoother", "box_mean")`` with ``overlay_vendor_y=True``:
      Component Vendor overlay box plot + smoother faceted by Group X (top), distinct color per
      ``group_y`` vendor level, right legend titled ``<Vendor Y Col>`` with box+line glyphs,
      plus USL/LSL/Nominal spec overlay.
    """
    df = df_override if df_override is not None else (model.active_dataframe() if model.excluded_rows else model.df)
    pf_series = _compute_pass_fail_series(df, metric, model.specs_by_col)
    has_fail = bool((pf_series == "Fail").any())
    x_categories = list(metric.columns)
    n_cats = len(x_categories)

    gx_col = group_x if (group_x and group_x in df.columns) else None
    gy_col = group_y if (group_y and group_y in df.columns) else None
    gx_norm = df[gx_col].fillna("(Missing)").astype(str) if gx_col else None
    gy_norm = df[gy_col].fillna("(Missing)").astype(str) if gy_col else None

    if gx_col and gx_norm is not None:
        if gx_subset is not None:
            gx_vals = sorted(list(gx_subset), key=lambda s: (s == "(Missing)", s.casefold(), s))
        else:
            gx_vals = _sorted_levels(gx_norm)[:4]
    else:
        gx_vals = [None]

    if overlay_vendor_y:
        # Overlay mode: Vendor Y becomes series overlay inside each Group X panel (1 row of panels)
        row_vals: list[str | None] = [None]
        if gy_col and gy_subset is not None:
            overlay_levels = sorted(list(gy_subset), key=lambda s: (s == "(Missing)", s.casefold(), s))
        elif gy_col and gy_norm is not None:
            overlay_levels = _sorted_levels(gy_norm)[:8]
        else:
            overlay_levels = []
    else:
        if gy_col and gy_norm is not None:
            if gy_subset is not None:
                row_vals = sorted(list(gy_subset), key=lambda s: (s == "(Missing)", s.casefold(), s))
            else:
                row_vals = _sorted_levels(gy_norm)[:4]
        else:
            row_vals = [None]
        overlay_levels = []

    n_rows_g = len(row_vals)
    n_cols_g = len(gx_vals)
    fig_w, fig_h = figsize

    with _MPL_RENDER_LOCK:
        fig = Figure(figsize=(fig_w, fig_h), dpi=dpi, facecolor="#ffffff")
        FigureCanvasAgg(fig)
        axes = fig.subplots(n_rows_g, n_cols_g, squeeze=False, sharex=True, sharey=True)

        # Compute exact layout margins up front so header strips, spec labels, and plot area
        # align tightly onto the reference coordinates inside (12, 467, 953, 595) & (979, 467, 926, 595).
        has_gx_strip = bool(gx_col and gx_vals[0] is not None)
        has_gy_strip = bool((not overlay_vendor_y) and gy_col and row_vals[0] is not None)
        specs = model.specs_by_col
        xs_cat = np.arange(n_cats, dtype=float)
        usl_pts = np.array([specs.get(c, {}).get("USL", np.nan) for c in x_categories], dtype=float)
        lsl_pts = np.array([specs.get(c, {}).get("LSL", np.nan) for c in x_categories], dtype=float)
        tgt_pts = np.array([specs.get(c, {}).get("Target", np.nan) for c in x_categories], dtype=float)
        nom_vals_all = [v for _, _, v in _contiguous_runs(tgt_pts)]
        has_any_tgt = bool(nom_vals_all)
        nom_max_chars = max((len(f"{v:g}") for v in nom_vals_all), default=0)

        left_m = min(0.118, max(0.080, 0.048 + nom_max_chars * 0.0085)) if has_any_tgt else 0.052
        right_m = 0.842 if has_gy_strip else 0.892
        top_m = 0.927 if has_gx_strip else 0.955
        x_max_chars = max((len(normalize_display_text(c)) for c in x_categories), default=1)
        est_wspace = 0.0 if n_cols_g > 1 else 0.04
        est_hspace = 0.0 if n_rows_g > 1 else 0.05
        panel_w_in = max(1.2, fig_w * (right_m - left_m) / (n_cols_g + est_wspace * max(0, n_cols_g - 1)))
        panel_h_in = max(1.0, fig_h * (top_m - 0.08) / (n_rows_g + est_hspace * max(0, n_rows_g - 1)))
        base_panel_fs = min(8.6, max(6.2, 5.2 + min(panel_w_in, panel_h_in * 1.45) * 0.36))
        tick_fs = round(base_panel_fs, 2)
        x_angle, x_tick_fs, x_step = compute_adaptive_axis_layout(
            n_cats,
            panel_w_in,
            x_max_chars,
            preferred_fs=min(tick_fs, 7.2),
            min_fs=min(tick_fs, 5.0),
            max_fs=min(tick_fs, 7.4),
        )
        rad_x = math.radians(x_angle)
        lbl_need_in = max(
            0.48,
            ((x_max_chars * x_tick_fs * 0.64) * math.sin(rad_x) + (x_tick_fs * 1.15) * math.cos(rad_x)) / 72.0 + 0.31,
        )
        bot_m = max(0.088, min(0.24, lbl_need_in / fig_h))
        panel_w_frac = right_m - left_m
        panel_h_frac = top_m - bot_m
        disp_x_labels = [normalize_display_text(c) for c in x_categories]
        spec_fs = max(5.2, min(tick_fs, 6.8))
        hdr_fs = round(min(8.6, max(6.6, tick_fs + 0.15)), 2)
        lbl_fs = round(min(8.8, max(6.8, tick_fs + 0.30)), 2)

        mat_y = np.column_stack([pd.to_numeric(df[c], errors="coerce").to_numpy(dtype=float) for c in x_categories])
        fin_all = mat_y[np.isfinite(mat_y)]

        bounds = []
        if fin_all.size:
            bounds.extend([float(np.min(fin_all)), float(np.max(fin_all))])
        for arr_s in (usl_pts, lsl_pts):
            f_s = arr_s[np.isfinite(arr_s)]
            if f_s.size:
                bounds.extend([float(np.min(f_s)), float(np.max(f_s))])
        if bounds:
            ylo, yhi = min(bounds), max(bounds)
            yspan = yhi - ylo
            ypad = 0.14 * yspan if yspan > 1e-12 else 0.5
            global_ylim = (ylo - ypad, yhi + ypad)
        else:
            global_ylim = (0.0, 1.0)

        axes[0, 0].set_ylim(*global_ylim)
        ylim_lo, ylim_hi = float(global_ylim[0]), float(global_ylim[1])

        gx_arr = gx_norm.to_numpy() if gx_norm is not None else None
        gy_arr = gy_norm.to_numpy() if gy_norm is not None else None
        pf_arr = pf_series.to_numpy()

        has_nominal_outside = False
        pending_nom_axes: list[tuple[object, list[float]]] = []
        pass_blue_hex = JMP_PASS_BLUE
        pass_spaghetti_hex = JMP_PASS_SPAGHETTI if has_fail else JMP_PASS_BLUE
        fail_hex = JMP_FAIL_CRIMSON
        extra_x_pt = 0.0

        for r_i, gy_v in enumerate(row_vals):
            for c_i, gx_v in enumerate(gx_vals):
                ax = axes[r_i, c_i]
                ax.set_facecolor("#ffffff")
                ax.yaxis.grid(True, color="#EFEFE9", linewidth=0.5, zorder=0)
                ax.set_axisbelow(True)
                ax.tick_params(axis="both", which="major", labelsize=tick_fs, colors="#1f2328")
                if c_i > 0:
                    ax.tick_params(axis="y", which="both", left=False, right=False, labelleft=False)
                if r_i < n_rows_g - 1:
                    ax.tick_params(axis="x", which="both", bottom=False, top=False, labelbottom=False)
                for sp_obj in ax.spines.values():
                    sp_obj.set_color("#C6C4BA")
                    sp_obj.set_linewidth(0.65)

                mask = np.ones(len(df), dtype=bool)
                if gx_v is not None and gx_arr is not None:
                    mask &= gx_arr == gx_v
                if (not overlay_vendor_y) and gy_v is not None and gy_arr is not None:
                    mask &= gy_arr == gy_v

                sub_y = mat_y[mask]
                sub_pf = pf_arr[mask]
                sub_gy = gy_arr[mask] if (overlay_vendor_y and gy_arr is not None) else None

                if sub_y.shape[0] > 0:
                    if chart_kind == "line":
                        pass_m = sub_pf != "Fail"
                        fail_m = sub_pf == "Fail"
                        if np.any(pass_m):
                            segs_p = []
                            for row in sub_y[pass_m]:
                                fin_r = np.isfinite(row)
                                if np.count_nonzero(fin_r) >= 2:
                                    segs_p.append(np.column_stack([xs_cat[fin_r], row[fin_r]]))
                            if segs_p:
                                ax.add_collection(
                                    LineCollection(segs_p, colors=pass_spaghetti_hex, linewidths=0.85, alpha=0.85, zorder=4)
                                )
                        if np.any(fail_m):
                            segs_f = []
                            for row in sub_y[fail_m]:
                                fin_r = np.isfinite(row)
                                if np.count_nonzero(fin_r) >= 2:
                                    segs_f.append(np.column_stack([xs_cat[fin_r], row[fin_r]]))
                            if segs_f:
                                ax.add_collection(
                                    LineCollection(segs_f, colors=fail_hex, linewidths=1.55, alpha=0.98, zorder=8)
                                )
                    elif chart_kind in ("box_smoother", "box_mean"):
                        box_w = min(0.56, max(0.24, 15.0 / max(12, n_cats)))
                        flier_ms = 2.1 if n_cats > 40 else (2.6 if n_cats > 18 else 3.2)

                        if overlay_vendor_y and overlay_levels and sub_gy is not None:
                            series_defs = [
                                (str(lvl), sub_gy == lvl, _VENDOR_OVERLAY_PALETTE[idx % len(_VENDOR_OVERLAY_PALETTE)], 5 + idx)
                                for idx, lvl in enumerate(overlay_levels)
                            ]
                        elif overlay_vendor_y:
                            series_defs = [("All", np.ones(sub_y.shape[0], dtype=bool), pass_blue_hex, 5)]
                        else:
                            series_defs = [
                                ("Pass", sub_pf != "Fail", pass_blue_hex, 5),
                                ("Fail", sub_pf == "Fail", fail_hex, 7),
                            ]

                        active_defs = [(lbl_s, m_s, col_s, z_s) for lbl_s, m_s, col_s, z_s in series_defs if np.any(m_s)]
                        k_b = max(1, len(active_defs))
                        sub_bw = box_w if k_b == 1 else (box_w / k_b) * 0.86
                        step_b = 0.0 if k_b == 1 else (box_w / k_b)

                        for gi_b, (_lbl_s, b_mask, col_s, z_s) in enumerate(active_defs):
                            yb = sub_y[b_mask]
                            off_b = 0.0 if k_b == 1 else (gi_b - (k_b - 1) / 2.0) * step_b
                            g_all = [(xi, yb[np.isfinite(yb[:, xi]), xi]) for xi in range(n_cats)]
                            ne_ge3 = [(xi, g) for xi, g in g_all if g.size >= 3]
                            ne_all = [(xi, g) for xi, g in g_all if g.size > 0]
                            draw_list = ne_ge3 if ne_ge3 else ne_all
                            if draw_list:
                                draw_batched_boxplot(
                                    ax,
                                    [g for _, g in draw_list],
                                    [xi + off_b for xi, _ in draw_list],
                                    sub_bw,
                                    box_fc="#ffffff",
                                    box_ec=col_s,
                                    box_alpha=0.92,
                                    box_lw=0.72,
                                    med_color=col_s,
                                    med_lw=0.95,
                                    whisker_color=col_s,
                                    whisker_lw=0.65,
                                    flier_color=col_s,
                                    flier_ms=flier_ms,
                                    flier_alpha=0.88,
                                    show_caps=False,
                                    show_outliers=True,
                                    zorder=3,
                                )

                            # Smooth mean trend curve across stations
                            fin_mat = np.isfinite(yb)
                            cnt_c = np.sum(fin_mat, axis=0)
                            sums_c = np.where(fin_mat, yb, 0.0).sum(axis=0)
                            means_c = np.where(cnt_c > 0, sums_c / np.maximum(cnt_c, 1), np.nan)
                            fin_c = np.isfinite(means_c)
                            if chart_kind == "box_smoother" and np.count_nonzero(fin_c) >= 2:
                                sx, sy = cubic_spline_smooth(xs_cat[fin_c], means_c[fin_c], n_eval=120)
                                ax.plot(sx + off_b * 0.2, sy, color=col_s, linewidth=1.45, zorder=z_s + 2)
                            elif np.any(fin_c):
                                ax.plot(xs_cat[fin_c] + off_b * 0.2, means_c[fin_c], color=col_s, linewidth=1.45, zorder=z_s + 2)
                    else:
                        n_r = sub_y.shape[0]
                        xs_pts = np.tile(xs_cat, n_r)
                        ys_pts = sub_y.ravel()
                        cols_pts = np.repeat(np.where(sub_pf == "Fail", fail_hex, pass_blue_hex), n_cats)
                        fin_p = np.isfinite(ys_pts)
                        if np.any(fin_p):
                            ax.scatter(xs_pts[fin_p], ys_pts[fin_p], c=cols_pts[fin_p], s=6.5, alpha=0.82, edgecolors="none", zorder=4)

                ax.set_xlim(-0.6, n_cats - 0.4)
                extra_x_pt = apply_staggered_x_ticks(ax, disp_x_labels, x_angle, x_tick_fs, x_step)

                # Spec band + USL / LSL / Nominal
                both_fin = np.isfinite(usl_pts) & np.isfinite(lsl_pts)
                if both_fin.any():
                    ax.fill_between(xs_cat, lsl_pts, usl_pts, where=both_fin, step="mid", facecolor="#d8fcfc", alpha=0.65, zorder=0)
                for pts, col, ls in ((usl_pts, "#c84b59", "--"), (tgt_pts, "#2f8f5b", "-."), (lsl_pts, "#c84b59", "--")):
                    if np.isfinite(pts).any():
                        ax.step(xs_cat, pts, where="mid", color=col, linestyle=ls, linewidth=1.05, zorder=6)
                place_non_overlapping_spec_labels(
                    ax,
                    disp_x_labels,
                    usl_pts,
                    lsl_pts,
                    fig_w_in=fig_w,
                    fig_h_in=fig_h,
                    n_rows_grid=n_rows_g,
                    n_cols_grid=n_cols_g,
                    spec_fs=spec_fs,
                    lim_col="#c84b59",
                    ax_bg="#ffffff",
                    allow_ylim_expand=True,
                    panel_w_frac=panel_w_frac,
                    panel_h_frac=panel_h_frac,
                )
                cur_lo, cur_hi = ax.get_ylim()
                ylim_lo = min(ylim_lo, float(cur_lo))
                ylim_hi = max(ylim_hi, float(cur_hi))

                if c_i == 0 and np.isfinite(tgt_pts).any():
                    nom_runs = [v for _, _, v in _contiguous_runs(tgt_pts)]
                    if nom_runs:
                        has_nominal_outside = True
                        pending_nom_axes.append((ax, nom_runs))
                elif n_rows_g == 1 and c_i == 0:
                    ax.set_ylabel("Data", fontsize=lbl_fs, fontweight="bold", color="#1f2328", labelpad=4.0)

                if n_cols_g == 1 and r_i == n_rows_g - 1:
                    ax.set_xlabel("Label", fontsize=lbl_fs, fontweight="bold", color="#1f2328", labelpad=4.0 + extra_x_pt)

        axes[0, 0].set_ylim(ylim_lo, ylim_hi)
        max_nom_w_pt = 0.0
        for ax_nom, nom_runs in pending_nom_axes:
            nom_w_pt = place_nominal_outside_y_axis(
                ax_nom, [(float(v), "#2f8f5b") for v in nom_runs], tick_fs=tick_fs
            )
            max_nom_w_pt = max(max_nom_w_pt, float(nom_w_pt))
            if n_rows_g == 1:
                y_pad = max(4.0, nom_w_pt - 18.0) if nom_w_pt > 0 else 4.0
                ax_nom.set_ylabel("Data", fontsize=lbl_fs, fontweight="bold", color="#1f2328", labelpad=y_pad)

        fig.subplots_adjust(
            left=left_m,
            right=right_m,
            top=top_m,
            bottom=bot_m,
            wspace=0.0 if n_cols_g > 1 else 0.04,
            hspace=0.0 if n_rows_g > 1 else 0.05,
        )

        # Draw inner & outer beige facet strips in FIGURE coordinates so height/width match identically
        # on both 2-row multi-line and 1-row box plot slides (#DBD9CB outer, #E9E8E0 inner).
        inner_h_fig = 0.0235
        outer_h_fig = 0.0235
        inner_w_fig = 0.020
        outer_w_fig = 0.020

        outer_gx_top = top_m
        if has_gx_strip:
            for c_i, gx_v in enumerate(gx_vals):
                p_c = axes[0, c_i].get_position()
                fig.patches.append(
                    Rectangle((p_c.x0, p_c.y1), p_c.width, inner_h_fig, transform=fig.transFigure, clip_on=False,
                              facecolor="#E9E8E0", edgecolor="#C4C2B8", linewidth=0.65, zorder=10)
                )
                fig.text(p_c.x0 + p_c.width * 0.5, p_c.y1 + inner_h_fig * 0.5, str(gx_v),
                         ha="center", va="center", fontsize=hdr_fs, fontweight="bold", color="#1f2328", zorder=11)
            p0 = axes[0, 0].get_position()
            p1 = axes[0, -1].get_position()
            outer_y0 = p0.y1 + inner_h_fig
            outer_gx_top = outer_y0 + outer_h_fig
            fig.patches.append(
                Rectangle((p0.x0, outer_y0), p1.x1 - p0.x0, outer_h_fig, transform=fig.transFigure, clip_on=False,
                          facecolor="#DBD9CB", edgecolor="#C4C2B8", linewidth=0.65, zorder=10)
            )
            fig.text((p0.x0 + p1.x1) / 2.0, outer_y0 + outer_h_fig / 2.0, normalize_display_text(gx_col),
                     ha="center", va="center", fontsize=hdr_fs, fontweight="bold", color="#1f2328", zorder=11)

        outer_gy_right = right_m
        if has_gy_strip:
            for r_i, gy_v in enumerate(row_vals):
                p_r = axes[r_i, -1].get_position()
                fig.patches.append(
                    Rectangle((p_r.x1, p_r.y0), inner_w_fig, p_r.height, transform=fig.transFigure, clip_on=False,
                              facecolor="#E9E8E0", edgecolor="#C4C2B8", linewidth=0.65, zorder=10)
                )
                fig.text(p_r.x1 + inner_w_fig * 0.5, p_r.y0 + p_r.height * 0.5, str(gy_v),
                         ha="center", va="center", rotation=-90, fontsize=hdr_fs, fontweight="bold", color="#1f2328", zorder=11)
            p_top = axes[0, -1].get_position()
            p_bot = axes[-1, -1].get_position()
            outer_x0 = p_top.x1 + inner_w_fig
            outer_gy_right = outer_x0 + outer_w_fig
            fig.patches.append(
                Rectangle((outer_x0, p_bot.y0), outer_w_fig, p_top.y1 - p_bot.y0, transform=fig.transFigure, clip_on=False,
                          facecolor="#DBD9CB", edgecolor="#C4C2B8", linewidth=0.65, zorder=10)
            )
            fig.text(outer_x0 + outer_w_fig / 2.0, (p_bot.y0 + p_top.y1) / 2.0, normalize_display_text(gy_col),
                     ha="center", va="center", rotation=-90, fontsize=hdr_fs, fontweight="bold", color="#1f2328", zorder=11)

        if n_cols_g > 1:
            fig.text(0.5 * (left_m + right_m), 0.004, "Label", ha="center", va="bottom",
                     fontsize=lbl_fs, fontweight="bold", color="#1f2328", zorder=12)
        if n_rows_g > 1:
            y_lbl_x = 0.007 if max_nom_w_pt > 26.0 else max(0.009, left_m - 0.052)
            fig.text(y_lbl_x, 0.5 * (bot_m + top_m), "Data", ha="left", va="center", rotation=90,
                     fontsize=lbl_fs, fontweight="bold", color="#1f2328", zorder=12)

        # Title matching reference: "<Metric> - multi-line by <GX short> vs <GY short>"
        m_friendly = _friendly_metric_title(metric.name)
        gx_s = _short_vendor_label(gx_col)
        gy_s = _short_vendor_label(gy_col)
        kind_phrase = "multi-line" if chart_kind == "line" else ("box plot" if "box" in chart_kind else "points")
        if gx_s and gy_s:
            title_txt = f"{m_friendly} - {kind_phrase} by {gx_s} vs {gy_s}{page_suffix}"
        elif gx_s:
            title_txt = f"{m_friendly} - {kind_phrase} by {gx_s}{page_suffix}"
        else:
            title_txt = f"{m_friendly} - {kind_phrase}{page_suffix}"
        title_y = min(0.992, outer_gx_top + 0.004)
        fig.text(0.5 * (left_m + right_m), title_y, title_txt, ha="center", va="bottom",
                 fontsize=9.4, fontweight="bold", color="#1f2328")

        # Right-side JMP Legend
        leg_x = min(0.935, outer_gy_right + 0.007)
        leg_y = outer_gx_top - 0.003 if has_gx_strip else top_m
        if overlay_vendor_y and gy_col and overlay_levels:
            leg_title = normalize_display_text(gy_col)
            legend_items: list[tuple[str, str, str]] = []
            for idx, lvl in enumerate(overlay_levels):
                legend_items.append((str(lvl), _VENDOR_OVERLAY_PALETTE[idx % len(_VENDOR_OVERLAY_PALETTE)], "box"))
            for idx, lvl in enumerate(overlay_levels):
                legend_items.append((str(lvl), _VENDOR_OVERLAY_PALETTE[idx % len(_VENDOR_OVERLAY_PALETTE)], "line"))
        elif chart_kind in ("box_smoother", "box_mean"):
            leg_title = normalize_display_text(metric.name)
            legend_items = (
                [("Fail", fail_hex, "box"), ("Pass", pass_blue_hex, "box"), ("Fail", fail_hex, "line"), ("Pass", pass_blue_hex, "line")]
                if has_fail
                else [("Pass", pass_blue_hex, "box"), ("Pass", pass_blue_hex, "line")]
            )
        else:
            leg_title = normalize_display_text(metric.name)
            legend_items = [("Pass", pass_blue_hex, "line"), ("Fail", fail_hex, "line")] if has_fail else [("Pass", pass_blue_hex, "line")]

        leg_title_fs = 6.0 if len(leg_title) > 13 else 6.5
        fig.text(leg_x, leg_y, leg_title, ha="left", va="top", fontsize=leg_title_fs, fontweight="bold", color="#1f2328")
        leg_y -= 0.032
        for l_txt, l_hex, l_kind in legend_items:
            yc = leg_y - 0.008
            if l_kind == "box":
                xc = leg_x + 0.007
                bw, bh = 0.0075, 0.011
                fig.lines.extend([
                    Line2D([xc, xc], [yc + bh * 0.5, yc + bh * 0.5 + 0.007], transform=fig.transFigure, clip_on=False, color=l_hex, linewidth=0.95, zorder=20),
                    Line2D([xc, xc], [yc - bh * 0.5 - 0.007, yc - bh * 0.5], transform=fig.transFigure, clip_on=False, color=l_hex, linewidth=0.95, zorder=20),
                    Line2D([xc - bw * 0.5, xc + bw * 0.5], [yc, yc], transform=fig.transFigure, clip_on=False, color=l_hex, linewidth=0.95, zorder=22),
                ])
                fig.patches.append(
                    Rectangle((xc - bw * 0.5, yc - bh * 0.5), bw, bh, transform=fig.transFigure, clip_on=False,
                              facecolor="#ffffff", edgecolor=l_hex, linewidth=0.9, zorder=21)
                )
            else:
                fig.lines.append(
                    Line2D([leg_x, leg_x + 0.015], [yc, yc], transform=fig.transFigure, clip_on=False, color=l_hex, linewidth=1.8, zorder=20)
                )
            fig.text(leg_x + 0.020, yc, l_txt, ha="left", va="center", fontsize=6.6, color="#1f2328")
            leg_y -= 0.034 if l_kind == "box" else 0.028

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, facecolor="#ffffff")
        return buf.getvalue()


def render_metric_tabulate_png(
    model: JMPDataTableModel,
    metric: MetricGroup,
    *,
    group_x: str | None = None,
    group_y: str | None = None,
    dpi: int = 300,
    df_override: pd.DataFrame | None = None,
) -> bytes:
    """Render crisp 300-DPI JMP Tabulate summary PNG matching ``Cosmetic summary template.key``."""
    df = df_override if df_override is not None else (model.active_dataframe() if model.excluded_rows else model.df)
    pf = _compute_pass_fail_series(df, metric, model.specs_by_col)
    total_n = max(1, len(df))
    has_fail = bool((pf == "Fail").any())

    gx_col = group_x if (group_x and group_x in df.columns) else None
    gy_col = group_y if (group_y and group_y in df.columns) else None
    group_cols = [c for c in (gx_col, gy_col) if c is not None]

    work = pd.DataFrame({"_pf_": pf})
    for c in group_cols:
        work[c] = df[c].fillna("(Missing)").astype(str)

    body_rows: list[list[str]] = []
    if group_cols:
        # Sort group keys case-insensitively ascending, '(Missing)' last (matches EVW before FX)
        grouped_items = list(work.groupby(group_cols, sort=False, observed=True))
        def _grp_sort_key(item):
            keys = item[0] if isinstance(item[0], tuple) else (item[0],)
            return tuple((str(k) == "(Missing)", str(k).casefold(), str(k)) for k in keys)
        grouped_items.sort(key=_grp_sort_key)
        prev_p: str | None = None
        for keys, grp in grouped_items:
            if not isinstance(keys, tuple):
                keys = (keys,)
            n_pass = int((grp["_pf_"] == "Pass").sum())
            n_fail = int((grp["_pf_"] == "Fail").sum())
            row_vals = [str(k) for k in keys]
            if len(group_cols) == 2:
                if row_vals[0] == prev_p:
                    row_vals[0] = ""
                else:
                    prev_p = row_vals[0]
            if has_fail:
                row_vals.extend([
                    str(n_pass), f"{(n_pass / total_n) * 100.0:.2f}%",
                    str(n_fail), f"{(n_fail / total_n) * 100.0:.2f}%",
                ])
            else:
                row_vals.extend([str(n_pass), f"{(n_pass / total_n) * 100.0:.2f}%"])
            body_rows.append(row_vals)
        tot_pass = int((work["_pf_"] == "Pass").sum())
        tot_fail = int((work["_pf_"] == "Fail").sum())
        all_row = ["All"] * len(group_cols)
        if has_fail:
            all_row.extend([
                str(tot_pass), f"{(tot_pass / total_n) * 100.0:.2f}%",
                str(tot_fail), f"{(tot_fail / total_n) * 100.0:.2f}%",
            ])
        else:
            all_row.extend([str(tot_pass), f"{(tot_pass / total_n) * 100.0:.2f}%"])
        body_rows.append(all_row)
    else:
        tot_pass = int((work["_pf_"] == "Pass").sum())
        tot_fail = int((work["_pf_"] == "Fail").sum())
        if has_fail:
            body_rows.append([
                "All",
                str(tot_pass), f"{(tot_pass / total_n) * 100.0:.2f}%",
                str(tot_fail), f"{(tot_fail / total_n) * 100.0:.2f}%",
            ])
        else:
            body_rows.append(["All", str(tot_pass), f"{(tot_pass / total_n) * 100.0:.2f}%"])

    n_factor = max(1, len(group_cols))
    n_stat_cols = 4 if has_fail else 2
    n_cols = n_factor + n_stat_cols
    n_hdr_rows = 3
    n_total_rows = n_hdr_rows + len(body_rows)

    metric_hdr = normalize_display_text(metric.name)
    # Match exact reference proportions on 710x207 canvas (195:186:200:126 px) when 2 factors + Pass only
    if not has_fail and n_factor == 2:
        n_col_w = max(0.283, min(0.33, 0.06 + len(metric_hdr) * 0.0145))
        col_weights = [0.275, 0.263, n_col_w, 0.179]
    elif not has_fail and n_factor == 1:
        col_weights = [0.40, 0.34, 0.26]
    else:
        col_weights = [1.30] * n_factor + [0.76, 0.94, 0.76, 0.94]
    total_w = sum(col_weights)
    col_x = [0.0]
    for cw in col_weights:
        col_x.append(col_x[-1] + cw / total_w)

    # Exact 7.10 x 2.07 in fills (1185, 133, 710, 207) edge-to-edge for standard 4-row+All tables
    fig_w = 7.10
    if len(body_rows) <= 5 and not has_fail:
        fig_h = 2.07
    else:
        fig_h = max(2.07, 0.258 * n_total_rows)

    with _MPL_RENDER_LOCK:
        fig = Figure(figsize=(fig_w, fig_h), dpi=dpi, facecolor="#ffffff")
        FigureCanvasAgg(fig)
        ax = fig.add_axes([0.002, 0.006, 0.996, 0.988])
        ax.set_xlim(0.0, 1.0)
        ax.set_ylim(0.0, float(n_total_rows))
        ax.axis("off")

        def _row_y(r_top_idx: int) -> tuple[float, float]:
            y_hi = float(n_total_rows - r_top_idx)
            y_lo = float(n_total_rows - r_top_idx - 1)
            return y_lo, y_hi

        # Warm JMP header fill (#F7F7F3) matching Cosmetic summary template.key
        y_top = float(n_total_rows)
        y_hdr_r0 = float(n_total_rows - 1)
        y_hdr_r1 = float(n_total_rows - 2)
        y_hdr_bot = float(n_total_rows - n_hdr_rows)
        ax.add_patch(Rectangle((0.0, y_hdr_bot), 1.0, float(n_hdr_rows), facecolor="#F7F7F3", edgecolor="none", zorder=0))

        # Data row striping (#FFFFFF / #F2F2F2; All row white)
        for bi in range(len(body_rows)):
            ylo, yhi = _row_y(n_hdr_rows + bi)
            is_all = bi == len(body_rows) - 1
            bg = "#FFFFFF" if (bi % 2 == 0 or is_all) else "#F2F2F2"
            ax.add_patch(Rectangle((0.0, ylo), 1.0, 1.0, facecolor=bg, edgecolor="none", zorder=0))

        # Crisp black horizontal borders framing header rows (full-width top, r1, bot; exact cell-width r0)
        ax.plot([0.0, 1.0], [y_top, y_top], color="#111111", linewidth=1.25, zorder=5)
        ax.plot([0.0, 1.0], [y_hdr_r1, y_hdr_r1], color="#111111", linewidth=1.0, zorder=5)
        ax.plot([0.0, 1.0], [y_hdr_bot, y_hdr_bot], color="#111111", linewidth=1.05, zorder=5)

        # Explicit black vertical box borders for header + vertical column dividers down body rows
        for ci, x in enumerate(col_x):
            if ci == 0 or ci == n_cols:
                ax.plot([x, x], [0.0, y_top], color="#111111", linewidth=1.15, zorder=5)
            elif ci == n_factor:
                ax.plot([x, x], [0.0, y_top], color="#111111", linewidth=1.0, zorder=5)
            elif not has_fail and ci == n_factor + 1:
                ax.plot([x, x], [0.0, y_top], color="#111111", linewidth=1.0, zorder=5)
            elif has_fail and ci == n_factor + 2:
                # Divider between Pass and Fail extends up to y_hdr_r0 (below <Metric> span)
                ax.plot([x, x], [0.0, y_hdr_r0], color="#333333", linewidth=0.9, zorder=5)
            else:
                ax.plot([x, x], [0.0, y_hdr_r1], color="#666666", linewidth=0.75, zorder=4)

        # Larger, bolder, crisp typography (~13-14pt visual scale on 710x207 canvas)
        row_h_pt = (fig_h * 0.988 / n_total_rows) * 72.0
        fs_hdr = round(min(13.6, max(9.6, row_h_pt * 0.72)), 2)
        fs_body = round(min(13.2, max(9.4, row_h_pt * 0.70)), 2)
        if has_fail:
            fs_hdr = round(min(fs_hdr, 11.2), 2)
            fs_body = round(min(fs_body, 10.8), 2)
        # Guard against long metric names overflowing the boxed header cell width
        span_frac = (col_x[n_factor + 1] - col_x[n_factor]) if not has_fail else (col_x[n_cols] - col_x[n_factor])
        span_pt = span_frac * fig_w * 72.0 - 12.0
        if len(metric_hdr) > 0:
            est_w = len(metric_hdr) * fs_hdr * 0.62
            if est_w > span_pt:
                fs_hdr = round(max(8.6, fs_hdr * (span_pt / est_w)), 2)
        pad_x = 0.011
        tab_font = ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"]

        # Header Row 0: <Metric> (boxed edge-to-edge across N col for Pass-only, or spanning Pass+Fail)
        y0_lo, y0_hi = _row_y(0)
        y0_mid = 0.5 * (y0_lo + y0_hi)
        if not has_fail:
            m_x0 = col_x[n_factor]
            m_x1 = col_x[n_factor + 1]
            ax.text(m_x1 - pad_x, y0_mid, metric_hdr, ha="right", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr, fontweight="bold", color="#111111", zorder=6)
            ax.plot([m_x0, m_x1], [y_hdr_r0, y_hdr_r0], color="#111111", linewidth=1.0, zorder=6)
        else:
            stat_x0 = col_x[n_factor]
            stat_x1 = col_x[n_cols]
            ax.text(0.5 * (stat_x0 + stat_x1), y0_mid, metric_hdr, ha="center", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr, fontweight="bold", color="#111111", zorder=6)
            ax.plot([stat_x0, stat_x1], [y_hdr_r0, y_hdr_r0], color="#111111", linewidth=1.0, zorder=6)

        # Header Row 1: Pass (and Fail if failures > 0)
        y1_lo, y1_hi = _row_y(1)
        y1_mid = 0.5 * (y1_lo + y1_hi)
        if not has_fail:
            ax.text(col_x[n_factor + 1] - pad_x, y1_mid, "Pass", ha="right", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr, fontweight="bold", color="#111111", zorder=6)
        else:
            ax.text(col_x[n_factor + 2] - pad_x, y1_mid, "Pass", ha="right", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr, fontweight="bold", color="#111111", zorder=6)
            ax.text(col_x[n_factor + 4] - pad_x, y1_mid, "Fail", ha="right", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr, fontweight="bold", color="#C84B59", zorder=6)

        # Header Row 2: Factor names + N / % of Total
        y2_lo, y2_hi = _row_y(2)
        y2_mid = 0.5 * (y2_lo + y2_hi)
        factor_labels = [normalize_display_text(c) for c in group_cols] if group_cols else ["Group"]
        for fi, flbl in enumerate(factor_labels):
            ax.text(col_x[fi] + pad_x, y2_mid, flbl, ha="left", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr - 0.2, fontweight="bold", color="#111111", zorder=6)
        stat_hdrs = ["N", "% of Total", "N", "% of Total"] if has_fail else ["N", "% of Total"]
        for si, sh in enumerate(stat_hdrs):
            ax.text(col_x[n_factor + si + 1] - pad_x, y2_mid, sh, ha="right", va="center",
                    fontfamily=tab_font, fontsize=fs_hdr - 0.1, fontweight="bold", color="#111111", zorder=6)

        # Body rows (bold All bottom row)
        for bi, row_vals in enumerate(body_rows):
            ylo, yhi = _row_y(n_hdr_rows + bi)
            ymid = 0.5 * (ylo + yhi)
            is_all = bi == len(body_rows) - 1
            fw = "bold" if is_all else "normal"
            for ci, val in enumerate(row_vals):
                if ci < n_factor:
                    ax.text(col_x[ci] + pad_x, ymid, str(val), ha="left", va="center",
                            fontfamily=tab_font, fontsize=fs_body, fontweight=fw, color="#111111", zorder=6)
                else:
                    ax.text(col_x[ci + 1] - pad_x, ymid, str(val), ha="right", va="center",
                            fontfamily=tab_font, fontsize=fs_body, fontweight=fw, color="#111111", zorder=6)

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi, facecolor="#ffffff")
        return buf.getvalue()


def _chunk4(vals: list[str]) -> list[list[str]]:
    return [vals[i : i + 4] for i in range(0, len(vals), 4)] or [[]]


def _build_slide_payloads(
    models: list[JMPDataTableModel],
    metrics: list[MetricGroup],
    *,
    group_x: str | None = "AUTO",
    group_y: str | None = "AUTO",
    project_build: str = "PJx PxT",
    updated_by: str = "blank",
    updated_on: str = "blank",
    box_style: str = "box_smoother",
    include_tabulate: bool = True,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[KeynoteSlideSpec]:
    """Render all 300-DPI PNG assets for every slide in parallel."""
    resolved_box = "box_smoother" if box_style == "auto" else box_style

    tasks: list[tuple[JMPDataTableModel, pd.DataFrame, MetricGroup, str | None, str | None, list[str] | None, list[str] | None, str]] = []
    for mg in metrics:
        m_idx = mg.model_index if 0 <= mg.model_index < len(models) else 0
        mdl = models[m_idx]
        active_df = mdl.active_dataframe() if mdl.excluded_rows else mdl.df
        gx = mg.default_group_x if group_x == "AUTO" else (None if group_x in (None, "(None)") else group_x)
        gy = mg.default_group_y if group_y == "AUTO" else (None if group_y in (None, "(None)") else group_y)
        if gx and gx not in active_df.columns:
            gx = mg.default_group_x if (mg.default_group_x and mg.default_group_x in active_df.columns) else None
        if gy and gy not in active_df.columns:
            gy = mg.default_group_y if (mg.default_group_y and mg.default_group_y in active_df.columns) else None
        gx_all = _sorted_levels(active_df[gx]) if gx else []
        gy_all = _sorted_levels(active_df[gy]) if gy else []
        gx_chunks = _chunk4(gx_all) if gx_all else [None]
        gy_chunks = _chunk4(gy_all) if gy_all else [None]
        page_pairs = [(gxc, gyc) for gyc in gy_chunks for gxc in gx_chunks]
        n_pages = len(page_pairs)
        for p_idx, (gxc, gyc) in enumerate(page_pairs, 1):
            suffix = f" ({p_idx}/{n_pages})" if n_pages > 1 else ""
            tasks.append((mdl, active_df, mg, gx, gy, gxc, gyc, suffix))

    total_tasks = max(1, len(tasks))

    def _render_one(item) -> KeynoteSlideSpec:
        if cancel_check and cancel_check():
            raise RuntimeError("Export cancelled")
        mdl, active_df, mg_t, gx_t, gy_t, gxc_t, gyc_t, suffix_t = item
        pf = _compute_pass_fail_series(active_df, mg_t, mdl.specs_by_col)
        total_n = len(active_df)
        fail_n = int((pf == "Fail").sum())
        pct = (fail_n / total_n * 100.0) if total_n > 0 else 0.0
        fr_line = f"• {pct:.2f}% ({fail_n}/{total_n})"

        tab_png = (
            render_metric_tabulate_png(mdl, mg_t, group_x=gx_t, group_y=gy_t, df_override=active_df, dpi=300)
            if include_tabulate
            else b""
        )
        line_png = render_metric_chart_png(
            mdl,
            mg_t,
            chart_kind="line",
            group_x=gx_t,
            group_y=gy_t,
            sn_col=mdl.sn_column,
            df_override=active_df,
            gx_subset=gxc_t,
            gy_subset=gyc_t,
            page_suffix=suffix_t,
            dpi=220,
            figsize=(9.53, 5.95),
        )
        box_png = render_metric_chart_png(
            mdl,
            mg_t,
            chart_kind=resolved_box,
            group_x=gx_t,
            group_y=gy_t,
            sn_col=mdl.sn_column,
            df_override=active_df,
            gx_subset=gxc_t,
            gy_subset=gyc_t,
            page_suffix=suffix_t,
            overlay_vendor_y=True,
            dpi=220,
            figsize=(9.26, 5.95),
        )
        title_part = f"{_friendly_metric_title(mg_t.name)}{suffix_t}"
        return KeynoteSlideSpec(
            project_build=project_build,
            metric_title=title_part,
            updated_by=updated_by,
            updated_on=updated_on,
            failure_rate_line=fr_line,
            findings_text="• Blank",
            tabulate_png=tab_png,
            multiline_png=line_png,
            boxplot_png=box_png,
        )

    slides: list[KeynoteSlideSpec] = []
    max_workers = min(4, max(1, os.cpu_count() or 2), total_tasks)
    if max_workers > 1 and total_tasks >= 2:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = [pool.submit(_render_one, t) for t in tasks]
            for i, (t, f) in enumerate(zip(tasks, futs), 1):
                if cancel_check and cancel_check():
                    for rem in futs[i - 1 :]:
                        rem.cancel()
                    raise RuntimeError("Export cancelled")
                slides.append(f.result())
                if progress_cb:
                    progress_cb(int(i * 85 / total_tasks), f"Rendered {t[2].name}{t[7]}...")
    else:
        for i, t in enumerate(tasks, 1):
            if cancel_check and cancel_check():
                raise RuntimeError("Export cancelled")
            slides.append(_render_one(t))
            if progress_cb:
                progress_cb(int(i * 85 / total_tasks), f"Rendered {t[2].name}{t[7]}...")
    return slides


def _write_pptx_summary_deck(slide_specs: list[KeynoteSlideSpec], output_path: Path | str) -> Path:
    """Write exact 1920x1080 (13.3333 x 7.5 in, 1 pt = 1/144 in) PPTX matching Cosmetic summary template.key."""
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt

    SCALE = 1.0 / 144.0  # 1920 pt -> 13.3333 in, 1080 pt -> 7.5 in

    def _xy(px: float) -> Inches:
        return Inches(px * SCALE)

    def _rgb(h: str) -> RGBColor:
        hh = h.lstrip("#")
        return RGBColor(int(hh[0:2], 16), int(hh[2:4], 16), int(hh[4:6], 16))

    prs = Presentation()
    prs.slide_width = Inches(1920 * SCALE)
    prs.slide_height = Inches(1080 * SCALE)
    blank_layout = prs.slide_layouts[6]

    def _add_fitted_pic(
        slide, png_bytes: bytes, bx: float, by: float, bw: float, bh: float,
        align_right: bool = False, align_top: bool = False,
    ) -> None:
        if not png_bytes:
            return
        with Image.open(io.BytesIO(png_bytes)) as im:
            iw, ih = im.size
        if iw <= 0 or ih <= 0:
            return
        scale = min(bw / iw, bh / ih)
        w = iw * scale
        h = ih * scale
        x = (bx + (bw - w)) if align_right else (bx + (bw - w) / 2.0)
        y = by if align_top else (by + (bh - h) / 2.0)
        slide.shapes.add_picture(io.BytesIO(png_bytes), _xy(x), _xy(y), width=_xy(w), height=_xy(h))

    for spec in slide_specs:
        slide = prs.slides.add_slide(blank_layout)
        # Pure white background
        bg_fill = slide.background.fill
        bg_fill.solid()
        bg_fill.fore_color.rgb = _rgb("#FFFFFF")

        # 1. Top-left mixed-color title: pos=(24,25), size=(1332,64)
        tb_title = slide.shapes.add_textbox(_xy(24), _xy(25), _xy(1332), _xy(64))
        tf_t = tb_title.text_frame
        tf_t.word_wrap = False
        tf_t.margin_left = tf_t.margin_top = tf_t.margin_right = tf_t.margin_bottom = 0
        p_t = tf_t.paragraphs[0]
        r_proj = p_t.add_run()
        r_proj.text = str(spec.project_build or "PJx PxT")
        r_proj.font.name = "Helvetica Neue"
        r_proj.font.size = Pt(24)  # 48px on 1920px canvas = 24pt on 960pt/13.333in PPTX slide
        r_proj.font.color.rgb = _rgb("#4294F7")
        r_sep = p_t.add_run()
        r_sep.text = f" | {spec.metric_title}"
        r_sep.font.name = "Helvetica Neue"
        r_sep.font.size = Pt(24)
        r_sep.font.color.rgb = _rgb("#919191")

        # 2. Top-right metadata badge: pos=(1577,30), size=(317,55), #DEEBFC fill, left-aligned vertically centered
        badge = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, _xy(1577), _xy(30), _xy(317), _xy(55))
        badge.fill.solid()
        badge.fill.fore_color.rgb = _rgb("#DEEBFC")
        badge.line.fill.background()
        tf_b = badge.text_frame
        tf_b.word_wrap = True
        tf_b.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf_b.margin_left = _xy(8)
        tf_b.margin_right = _xy(6)
        tf_b.margin_top = _xy(2)
        tf_b.margin_bottom = _xy(2)
        p_b1 = tf_b.paragraphs[0]
        p_b1.alignment = PP_ALIGN.LEFT
        p_b1.space_before = p_b1.space_after = Pt(0)
        r_b1 = p_b1.add_run()
        r_b1.text = f"Last Updated by: {spec.updated_by}"
        r_b1.font.name = "Helvetica"
        r_b1.font.size = Pt(8.5)
        r_b1.font.color.rgb = _rgb("#54585E")
        p_b2 = tf_b.add_paragraph()
        p_b2.alignment = PP_ALIGN.LEFT
        p_b2.space_before = p_b2.space_after = Pt(0)
        r_b2 = p_b2.add_run()
        r_b2.text = f"Last Updated on: {spec.updated_on}"
        r_b2.font.name = "Helvetica"
        r_b2.font.size = Pt(8.5)
        r_b2.font.color.rgb = _rgb("#54585E")

        # 3. Horizontal divider line: x=40..1880, y=108, 1.5pt #B0B0B0
        div = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, _xy(40), _xy(108), _xy(1840), _xy(1.5))
        div.fill.solid()
        div.fill.fore_color.rgb = _rgb("#B0B0B0")
        div.line.fill.background()

        # 4. Upper-left Failure rate / Findings block: pos=(29,115), size=(460,272)
        tb_s = slide.shapes.add_textbox(_xy(29), _xy(115), _xy(460), _xy(272))
        tf_s = tb_s.text_frame
        tf_s.word_wrap = True
        tf_s.margin_left = tf_s.margin_top = tf_s.margin_right = tf_s.margin_bottom = 0

        p1 = tf_s.paragraphs[0]
        p1.space_before = Pt(0)
        p1.space_after = Pt(2)
        r1 = p1.add_run()
        r1.text = "Failure rate"
        r1.font.name = "Helvetica"
        r1.font.size = Pt(10)
        r1.font.bold = True
        r1.font.color.rgb = _rgb("#479FF8")

        p2 = tf_s.add_paragraph()
        p2.space_before = Pt(0)
        p2.space_after = Pt(11)
        r2 = p2.add_run()
        r2.text = spec.failure_rate_line
        r2.font.name = "Helvetica"
        r2.font.size = Pt(10)
        r2.font.color.rgb = _rgb("#1D1D1F")

        p4 = tf_s.add_paragraph()
        p4.space_before = Pt(0)
        p4.space_after = Pt(2)
        r4 = p4.add_run()
        r4.text = "Findings"
        r4.font.name = "Helvetica"
        r4.font.size = Pt(10)
        r4.font.bold = True
        r4.font.color.rgb = _rgb("#479FF8")

        p5 = tf_s.add_paragraph()
        p5.space_before = Pt(0)
        p5.space_after = Pt(0)
        r5 = p5.add_run()
        r5.text = spec.findings_text
        r5.font.name = "Helvetica"
        r5.font.size = Pt(10)
        r5.font.color.rgb = _rgb("#1D1D1F")

        # 5. Embedded PNGs matching Cosmetic summary template.key positions
        _add_fitted_pic(slide, spec.tabulate_png, 1185, 133, 710, 207, align_right=True, align_top=True)
        _add_fitted_pic(slide, spec.multiline_png, 12, 467, 953, 595, align_top=True)
        _add_fitted_pic(slide, spec.boxplot_png, 979, 467, 926, 595, align_top=True)

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_p))
    return out_p


def generate_summary_report(
    models: JMPDataTableModel | list[tuple[str, JMPDataTableModel]],
    output_path: Path | str,
    metrics: list[MetricGroup],
    *,
    fmt: str = "pptx",
    group_x: str | None = "AUTO",
    group_y: str | None = "AUTO",
    project_build: str = "PJx PxT",
    updated_by: str = "blank",
    updated_on: str = "blank",
    box_style: str = "box_smoother",
    include_tabulate: bool = True,
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    """Generate a Quick Summary Report in either PowerPoint (``.pptx``) or Keynote (``.key``)."""
    if isinstance(models, list):
        model_list = [m for _name, m in models]
    else:
        model_list = [models]

    slide_specs = _build_slide_payloads(
        model_list,
        metrics,
        group_x=group_x,
        group_y=group_y,
        project_build=project_build,
        updated_by=updated_by,
        updated_on=updated_on,
        box_style=box_style,
        include_tabulate=include_tabulate,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    if cancel_check and cancel_check():
        raise RuntimeError("Export cancelled")

    out_p = Path(output_path)
    if str(fmt).lower() in ("key", "keynote") or out_p.suffix.lower() == ".key":
        return export_keynote_deck(slide_specs, out_p, progress_cb=progress_cb, cancel_check=cancel_check)

    _write_pptx_summary_deck(slide_specs, out_p)
    if progress_cb:
        progress_cb(100, f"Saved {out_p.name}")
    return out_p


def generate_auto_pptx_report(
    model: JMPDataTableModel,
    output_path: Path | str,
    metrics: list[MetricGroup],
    *,
    group_x: str | None = "AUTO",
    group_y: str | None = "AUTO",
    chart_kinds: list[str] | None = None,
    box_style: str = "auto",
    include_tabulate: bool = True,
    project_build: str = "PJx PxT",
    updated_by: str = "blank",
    updated_on: str = "blank",
    progress_cb: Callable[[int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> Path:
    """Generate the 1920x1080 1-slide-per-metric Quick Summary Report (.pptx)."""
    return generate_summary_report(
        model,
        output_path,
        metrics,
        fmt="pptx",
        group_x=group_x,
        group_y=group_y,
        project_build=project_build,
        updated_by=updated_by,
        updated_on=updated_on,
        box_style=box_style,
        include_tabulate=include_tabulate,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )


class _SummaryReportWorker(QThread):
    progressChanged = Signal(int, str)
    finishedOk = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, kwargs: dict[str, object], cancel_event: threading.Event, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kwargs = kwargs
        self._cancel_event = cancel_event

    def run(self) -> None:
        try:
            out_p = generate_summary_report(
                **self._kwargs,  # type: ignore[arg-type]
                progress_cb=lambda pct, msg: self.progressChanged.emit(pct, msg),
                cancel_check=self._cancel_event.is_set,
            )
            if self._cancel_event.is_set():
                self.cancelled.emit()
            else:
                self.finishedOk.emit(str(out_p))
        except RuntimeError as exc:
            if "cancelled" in str(exc).lower() or self._cancel_event.is_set():
                self.cancelled.emit()
            else:
                self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(str(exc))


class AutoPptxExportDialog(QDialog):
    """Quick Summary Report dialog supporting single or multi-sheet Batch Analysis datasets."""

    def __init__(
        self,
        model_or_models: JMPDataTableModel | list[tuple[str, JMPDataTableModel]],
        parent: QWidget | None = None,
        *,
        lang: str | None = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang or get_current_language() or DEFAULT_LANGUAGE
        if isinstance(model_or_models, list):
            if not model_or_models:
                raise ValueError("AutoPptxExportDialog requires at least one data model.")
            self._named_models: list[tuple[str, JMPDataTableModel]] = [
                (normalize_display_text(n), m) for n, m in model_or_models
            ]
        else:
            self._named_models = [(normalize_display_text(model_or_models.name or "Sheet1"), model_or_models)]
        self._model = self._named_models[0][1]

        all_metrics: list[MetricGroup] = []
        all_vendors: list[str] = []
        seen_vendors: set[str] = set()
        total_rows = 0
        for idx, (sheet_name, mdl) in enumerate(self._named_models):
            total_rows += len(mdl.df)
            an = analyze_dataset_for_report(mdl, source_sheet=sheet_name, model_index=idx)
            all_metrics.extend(an.metrics)
            for vc in an.vendor_columns:
                if vc not in seen_vendors:
                    seen_vendors.add(vc)
                    all_vendors.append(vc)

        self._all_metrics = all_metrics
        self._vendor_columns = all_vendors
        self._total_rows = total_rows
        self._worker: _SummaryReportWorker | None = None
        self._cancel_event: threading.Event | None = None

        self.resize(680, 640)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        self.lbl_header = QLabel()
        self.lbl_header.setWordWrap(True)
        self.lbl_header.setStyleSheet("font-weight: 600;")
        root.addWidget(self.lbl_header)

        # Output Format selector (Keynote default on macOS when available)
        self.grp_format = QGroupBox()
        fmt_lay = QHBoxLayout(self.grp_format)
        fmt_lay.setSpacing(16)
        self.fmt_group = QButtonGroup(self)
        self.rb_keynote = QRadioButton()
        self.rb_pptx = QRadioButton()
        self.fmt_group.addButton(self.rb_keynote)
        self.fmt_group.addButton(self.rb_pptx)
        if is_keynote_available():
            self.rb_keynote.setChecked(True)
        else:
            self.rb_keynote.setEnabled(False)
            self.rb_keynote.setToolTip(tr("qsr_keynote_unavailable", self._lang))
            self.rb_pptx.setChecked(True)
        fmt_lay.addWidget(self.rb_keynote)
        fmt_lay.addWidget(self.rb_pptx)
        fmt_lay.addStretch(1)
        root.addWidget(self.grp_format)

        # Slide Header Metadata
        self.grp_meta = QGroupBox()
        meta_form = QFormLayout(self.grp_meta)
        meta_form.setSpacing(8)
        self.lbl_project = QLabel()
        self.ed_project_build = QLineEdit("PJx PxT")
        self.lbl_updated_by = QLabel()
        self.ed_updated_by = QLineEdit("blank")
        self.lbl_updated_on = QLabel()
        date_row = QHBoxLayout()
        self.ed_updated_on = QLineEdit("blank")
        self.btn_today = QPushButton()
        self.btn_today.clicked.connect(lambda: self.ed_updated_on.setText(date.today().strftime("%Y-%m-%d")))
        date_row.addWidget(self.ed_updated_on, 1)
        date_row.addWidget(self.btn_today)
        meta_form.addRow(self.lbl_project, self.ed_project_build)
        meta_form.addRow(self.lbl_updated_by, self.ed_updated_by)
        meta_form.addRow(self.lbl_updated_on, date_row)
        root.addWidget(self.grp_meta)

        # Metrics checklist with sheet badges + search filter
        self.grp_metrics = QGroupBox()
        m_lay = QVBoxLayout(self.grp_metrics)
        m_top_row = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.textChanged.connect(self._filter_metrics)
        self.btn_sel_all = QPushButton()
        self.btn_sel_none = QPushButton()
        self.btn_sel_all.clicked.connect(lambda: self._set_all_metrics(True))
        self.btn_sel_none.clicked.connect(lambda: self._set_all_metrics(False))
        m_top_row.addWidget(self.ed_search, 1)
        m_top_row.addWidget(self.btn_sel_all)
        m_top_row.addWidget(self.btn_sel_none)
        m_lay.addLayout(m_top_row)

        self.list_metrics = QListWidget()
        multi_sheet = len(self._named_models) > 1
        for mg in self._all_metrics:
            badge = f"[{mg.source_sheet}] " if (multi_sheet and mg.source_sheet) else ""
            pair_lbl = ""
            if mg.default_group_x or mg.default_group_y:
                pair_lbl = f" · {_short_vendor_label(mg.default_group_x)} vs {_short_vendor_label(mg.default_group_y)}"
            txt = f"{badge}{mg.name}  ({len(mg.columns)} pts | Pass: {mg.pass_count}, Fail: {mg.fail_count}){pair_lbl}"
            it = QListWidgetItem(txt)
            it.setData(Qt.ItemDataRole.UserRole, mg)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked)
            self.list_metrics.addItem(it)
        m_lay.addWidget(self.list_metrics, 1)
        root.addWidget(self.grp_metrics, 2)

        # Vendor Breakdown override
        self.grp_vendor = QGroupBox()
        v_form = QFormLayout(self.grp_vendor)
        self.lbl_vendor_x = QLabel()
        self.lbl_vendor_y = QLabel()
        self.combo_group_x = QComboBox()
        self.combo_group_y = QComboBox()
        self.combo_group_x.addItem(tr("qsr_vendor_auto", self._lang), "AUTO")
        self.combo_group_y.addItem(tr("qsr_vendor_auto", self._lang), "AUTO")
        self.combo_group_x.addItem(tr("qsr_none", self._lang), None)
        self.combo_group_y.addItem(tr("qsr_none", self._lang), None)
        for vc in self._vendor_columns:
            disp = normalize_display_text(vc)
            self.combo_group_x.addItem(disp, vc)
            self.combo_group_y.addItem(disp, vc)
        v_form.addRow(self.lbl_vendor_x, self.combo_group_x)
        v_form.addRow(self.lbl_vendor_y, self.combo_group_y)
        root.addWidget(self.grp_vendor)

        self.progress = QProgressBar()
        self.progress.setValue(0)
        root.addWidget(self.progress)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.btn_cancel = QPushButton()
        self.btn_cancel.clicked.connect(self._on_cancel_clicked)
        self.btn_process = QPushButton()
        self.btn_process.setObjectName("primaryButton")
        self.btn_process.clicked.connect(self._on_process)
        btn_row.addWidget(self.btn_cancel)
        btn_row.addWidget(self.btn_process)
        root.addLayout(btn_row)

        disable_wheel_on_combos(self)
        get_language_bus().languageChanged.connect(self._on_language_changed)
        self.destroyed.connect(self._disconnect_lang_bus)
        self._apply_language()

    def _disconnect_lang_bus(self, *_args) -> None:
        try:
            get_language_bus().languageChanged.disconnect(self._on_language_changed)
        except Exception:
            pass

    def _on_language_changed(self, lang: str) -> None:
        self._lang = lang
        self._apply_language()

    def _apply_language(self) -> None:
        L = self._lang
        self.setWindowTitle(tr("qsr_title", L))
        self.lbl_header.setText(
            tr("qsr_hdr_summary", L, metrics=len(self._all_metrics), sheets=len(self._named_models), rows=self._total_rows)
        )
        self.grp_format.setTitle(tr("qsr_format_grp", L))
        self.rb_keynote.setText(tr("qsr_fmt_keynote", L))
        self.rb_pptx.setText(tr("qsr_fmt_pptx", L))
        if not is_keynote_available():
            self.rb_keynote.setToolTip(tr("qsr_keynote_unavailable", L))
        self.grp_meta.setTitle(tr("qsr_meta_grp", L))
        self.lbl_project.setText(tr("qsr_project_build", L))
        self.lbl_updated_by.setText(tr("qsr_updated_by", L))
        self.lbl_updated_on.setText(tr("qsr_updated_on", L))
        self.btn_today.setText(tr("qsr_btn_today", L))
        self.grp_metrics.setTitle(tr("qsr_metrics_grp", L))
        self.ed_search.setPlaceholderText(tr("qsr_search_ph", L))
        self.btn_sel_all.setText(tr("select_all", L))
        self.btn_sel_none.setText(tr("select_none", L))
        self.grp_vendor.setTitle(tr("qsr_vendor_grp", L))
        self.lbl_vendor_x.setText(tr("qsr_vendor_x", L))
        self.lbl_vendor_y.setText(tr("qsr_vendor_y", L))
        if self.combo_group_x.count() >= 2:
            self.combo_group_x.setItemText(0, tr("qsr_vendor_auto", L))
            self.combo_group_x.setItemText(1, tr("qsr_none", L))
        if self.combo_group_y.count() >= 2:
            self.combo_group_y.setItemText(0, tr("qsr_vendor_auto", L))
            self.combo_group_y.setItemText(1, tr("qsr_none", L))
        self.btn_process.setText(tr("qsr_btn_export", L))
        if self._worker is None or not self._worker.isRunning():
            self.btn_cancel.setText(tr("btn_close", L))

    def _filter_metrics(self, query: str) -> None:
        q = query.strip().casefold()
        for i in range(self.list_metrics.count()):
            it = self.list_metrics.item(i)
            it.setHidden(bool(q) and q not in it.text().casefold())

    def _on_cancel_clicked(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            if self._cancel_event is not None:
                self._cancel_event.set()
            self.btn_cancel.setEnabled(False)
            self.btn_cancel.setText(tr("qsr_cancelling", self._lang))
            return
        self.reject()

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._on_cancel_clicked()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._worker is not None and self._worker.isRunning():
            self._on_cancel_clicked()
            event.ignore()
            return
        self._disconnect_lang_bus()
        super().closeEvent(event)

    def _set_all_metrics(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.list_metrics.count()):
            it = self.list_metrics.item(i)
            if not it.isHidden():
                it.setCheckState(state)

    def selected_metrics(self) -> list[MetricGroup]:
        out: list[MetricGroup] = []
        for i in range(self.list_metrics.count()):
            it = self.list_metrics.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(it.data(Qt.ItemDataRole.UserRole))
        return out

    def selected_format(self) -> str:
        return "key" if (self.rb_keynote.isChecked() and self.rb_keynote.isEnabled()) else "pptx"

    def _on_process(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        metrics = self.selected_metrics()
        if not metrics:
            QMessageBox.warning(self, tr("qsr_title", self._lang), tr("qsr_select_one", self._lang))
            return

        fmt = self.selected_format()
        proj_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", self.ed_project_build.text().strip() or "Summary").strip("_") or "Summary"
        if fmt == "key":
            default_name = f"{proj_slug}_Quick_Summary.key"
            out_path, _ = QFileDialog.getSaveFileName(self, tr("qsr_title", self._lang), default_name, "Keynote (*.key)")
            if not out_path:
                return
            if not out_path.lower().endswith(".key"):
                out_path += ".key"
        else:
            default_name = f"{proj_slug}_Quick_Summary.pptx"
            out_path, _ = QFileDialog.getSaveFileName(self, tr("qsr_title", self._lang), default_name, "PowerPoint (*.pptx)")
            if not out_path:
                return
            if not out_path.lower().endswith(".pptx"):
                out_path += ".pptx"

        self._cancel_event = threading.Event()
        snapshot_models = [
            (
                s_name,
                JMPDataTableModel(
                    df=mdl.active_dataframe().copy(),
                    name=mdl.name,
                    source_info=mdl.source_info,
                    specs_by_col={str(k): dict(v) for k, v in mdl.specs_by_col.items()},
                    sn_column=mdl.sn_column,
                    column_types=dict(mdl.column_types),
                    column_sources=dict(mdl.column_sources),
                    copy_df=False,
                ),
            )
            for s_name, mdl in self._named_models
        ]
        kwargs: dict[str, object] = {
            "models": snapshot_models,
            "output_path": out_path,
            "metrics": metrics,
            "fmt": fmt,
            "group_x": self.combo_group_x.currentData(),
            "group_y": self.combo_group_y.currentData(),
            "project_build": self.ed_project_build.text().strip() or "PJx PxT",
            "updated_by": self.ed_updated_by.text().strip() or "blank",
            "updated_on": self.ed_updated_on.text().strip() or "blank",
            "box_style": "box_smoother",
            "include_tabulate": True,
        }
        worker = _SummaryReportWorker(kwargs, self._cancel_event, self)
        self._worker = worker
        worker.progressChanged.connect(lambda pct, _msg: self.progress.setValue(pct))
        worker.finishedOk.connect(self._on_worker_ok)
        worker.failed.connect(self._on_worker_failed)
        worker.cancelled.connect(self._on_worker_cancelled)

        self.progress.setValue(0)
        self.btn_process.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText(tr("qsr_cancel_export", self._lang))
        worker.start()

    def _stop_and_wait_worker(self, timeout_ms: int = 5000) -> None:
        w = self._worker
        ev = self._cancel_event
        if ev is not None:
            ev.set()
        self._worker = None
        self._cancel_event = None
        if w is not None:
            if w.isRunning():
                w.wait(timeout_ms)
            w.deleteLater()

    def _reset_after_worker(self) -> None:
        self._stop_and_wait_worker()
        self.btn_process.setEnabled(True)
        self.btn_cancel.setEnabled(True)
        self.btn_cancel.setText(tr("btn_close", self._lang))

    def reject(self) -> None:
        self._stop_and_wait_worker()
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._stop_and_wait_worker()
        super().closeEvent(event)

    def _on_worker_ok(self, out_path: str) -> None:
        self._reset_after_worker()
        QMessageBox.information(self, tr("qsr_title", self._lang), tr("qsr_exported_ok", self._lang, path=out_path))
        self.accept()

    def _on_worker_failed(self, err: str) -> None:
        self._reset_after_worker()
        QMessageBox.critical(self, tr("qsr_title", self._lang), err)

    def _on_worker_cancelled(self) -> None:
        self._reset_after_worker()
        self.progress.setValue(0)


QuickSummaryReportDialog = AutoPptxExportDialog

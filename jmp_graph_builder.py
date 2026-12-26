"""JMP-style interactive Drag & Drop Graph Builder window matching JMP layout, Y Axis Settings, and rendering."""
from __future__ import annotations

from collections.abc import Iterable
import copy
import io
import math
import os
from pathlib import Path
import time
from types import SimpleNamespace
from typing import Any

import matplotlib.image as mpimg
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle, RegularPolygon
from matplotlib.path import Path as MplPath
import numpy as np
import pandas as pd
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import AutoMinorLocator, FixedFormatter, FixedLocator, FuncFormatter, MaxNLocator, MultipleLocator
from matplotlib.transforms import ScaledTranslation
from matplotlib.widgets import RectangleSelector
from PySide6.QtCore import QBuffer, QEvent, QEventLoop, QIODevice, QMimeData, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QDrag, QFontMetrics, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QPolygon, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from cosmetic_charts import configure_matplotlib_fonts
from flatness_heatmap import JMP_COLORMAP_STOPS, _default_bin_edges, bin_xyz_to_grid
from i18n import DEFAULT_LANGUAGE, tr
from jmp_axis_dialog import AxisSettings, JMPAxisSettingsDialog, JMPXAxisSettingsDialog, ReferenceLineSpec
from jmp_icons import (
    ensure_checkbox_check_path,
    ensure_combobox_chevron_path,
    make_column_icon,
    make_element_icon,
    make_red_triangle_icon,
    make_search_icon,
    make_tool_cursor,
    make_toolbar_icon,
)
from jmp_local_filter import JMPLocalDataFilterPanel
from jmp_models import JMPDataTableModel
from rendering.throttle import Debouncer
from stats_engine.density import empirical_cdf, histogram_bins, kde_1d, kde_2d
from stats_engine.geometry import hexbin_aggregate, oos_envelope_decimate, spatial_bucket_2d
from stats_engine.quality import imr_chart, variability_stats, xbar_r_chart
from stats_engine.regression import cubic_spline_smooth, loess_smooth, ols_linear
from ui_shared import apply_app_theme, disable_wheel_on_combos, get_current_theme, get_language_bus, get_theme_bus, set_app_theme

JMP_COLUMN_MIME = "application/x-jmp-column"
JMP_ZONE_SOURCE_MIME = "application/x-jmp-zone-source"


def compute_adaptive_axis_layout(
    n_items: int,
    panel_w_in: float,
    max_chars: int,
    *,
    preferred_fs: float | None = None,
    min_fs: float = 6.5,
    max_fs: float = 9.0,
    orientation: str = "Automatic",
) -> tuple[float, float, int]:
    """Compute (angle_deg, font_pt, stride_step) for a single clean JMP axis row with zero overlap."""
    n = max(1, int(n_items))
    pw_pt = max(60.0, float(panel_w_in) * 72.0)
    slot_pt = pw_pt / n
    mc = max(1, int(max_chars))
    eff_min = max(4.5, float(min_fs))
    eff_max = max(eff_min, float(max_fs))
    base_fs = float(preferred_fs) if preferred_fs is not None else (5.6 + float(panel_w_in) * 0.44)
    base_fs = max(eff_min, min(eff_max, base_fs))

    def _proj_w(deg: float, fs: float) -> float:
        rad = math.radians(deg)
        char_w = fs * 0.62
        line_h = fs * 1.24
        return (mc * char_w) * math.cos(rad) + line_h * math.sin(rad)

    orient = (orientation or "Automatic").strip()
    if orient == "Vertical":
        angles: tuple[float, ...] = (90.0,)
    elif orient == "Slanted":
        angles = (38.0,)
    elif orient == "Horizontal":
        angles = (0.0,)
    else:
        angles = (0.0, 30.0, 45.0, 60.0, 90.0)

    # 1. Try showing every label (step=1) on a single row first
    for deg in angles:
        if _proj_w(deg, base_fs) <= slot_pt * 0.94:
            return deg, round(base_fs, 2), 1
        if _proj_w(deg, eff_min) <= slot_pt * 0.94:
            unit_w = _proj_w(deg, 1.0)
            fit_fs = min(base_fs, max(eff_min, (slot_pt * 0.94) / max(1e-6, unit_w)))
            return deg, round(fit_fs, 2), 1

    # 2. Dense categories: exact JMP style -> ONE crisp row at 90° (or forced angle) with auto-stride (step >= 2)
    deg_use = angles[-1]
    fit_fs = min(base_fs, max(eff_min, 7.0))
    need_w = _proj_w(deg_use, fit_fs) * (0.74 if abs(deg_use - 90.0) < 1e-3 else 1.05)
    step = max(2, int(math.ceil(need_w / max(1e-6, slot_pt))))
    return deg_use, round(fit_fs, 2), step


def apply_staggered_x_ticks(
    ax,
    labels: list[str],
    angle_deg: float,
    font_pt: float,
    step: int,
) -> float:
    """Apply single-row JMP X-axis ticks keeping 100% of tick positions with strided readable labels."""
    n_cats = len(labels)
    disp_labels = thin_axis_labels(labels, max(1, int(step)))
    ax.set_xticks(
        range(n_cats),
        disp_labels,
        rotation=angle_deg,
        fontsize=font_pt,
        ha=("right" if 0 < angle_deg < 90 else "center"),
    )
    ax.tick_params(axis="x", length=3.0, width=0.6, pad=2.5)
    return 0.0


apply_jmp_x_ticks = apply_staggered_x_ticks


def thin_axis_labels(labels: list[str], step: int) -> list[str]:
    """Keep every tick mark position while thinning displayed labels by integer stride."""
    s = max(1, int(step))
    if s <= 1:
        return list(labels)
    return [lbl if (i % s == 0) else "" for i, lbl in enumerate(labels)]


def _contiguous_spec_runs(arr: np.ndarray) -> list[tuple[int, int, float]]:
    """Collapse equal finite consecutive spec values into (start_idx, end_idx, value) runs."""
    runs: list[tuple[int, int, float]] = []
    n = len(arr)
    i = 0
    while i < n:
        if not np.isfinite(arr[i]):
            i += 1
            continue
        v = float(arr[i])
        j = i
        while j + 1 < n and np.isfinite(arr[j + 1]) and abs(float(arr[j + 1]) - v) <= 1e-9:
            j += 1
        runs.append((i, j, v))
        i = j + 1
    return runs


def place_non_overlapping_spec_labels(
    ax,
    x_categories: list[str],
    usl_pts: np.ndarray,
    lsl_pts: np.ndarray,
    *,
    fig_w_in: float,
    fig_h_in: float,
    n_rows_grid: int = 1,
    n_cols_grid: int = 1,
    spec_fs: float = 7.5,
    lim_col: str = "#c84b59",
    ax_bg: str = "#ffffff",
    allow_ylim_expand: bool = True,
    panel_w_frac: float | None = None,
    panel_h_frac: float | None = None,
) -> None:
    """Place multi-spec USL/LSL annotations with guaranteed 2D non-overlap, seam-safe clamping, and hairline leaders."""
    usl_runs = _contiguous_spec_runs(usl_pts)
    lsl_runs = _contiguous_spec_runs(lsl_pts)
    if not usl_runs and not lsl_runs:
        return

    is_multi_col = int(n_cols_grid) > 1
    w_factor = float(panel_w_frac) if panel_w_frac is not None else (0.76 if is_multi_col else 0.78)
    h_factor = float(panel_h_frac) if panel_h_frac is not None else 0.76
    panel_w_pt = max(60.0, (float(fig_w_in) * w_factor / max(1, int(n_cols_grid))) * 72.0)
    panel_h_pt = max(60.0, (float(fig_h_in) * h_factor / max(1, int(n_rows_grid))) * 72.0)

    x_lo, x_hi = ax.get_xlim()
    y_lo, y_hi = ax.get_ylim()
    x_span = max(1e-6, abs(x_hi - x_lo))
    y_span = max(1e-6, abs(y_hi - y_lo))
    x_dir = 1.0 if x_hi >= x_lo else -1.0
    y_dir = 1.0 if y_hi >= y_lo else -1.0
    pt_per_x = panel_w_pt / x_span
    pt_per_y = panel_h_pt / y_span

    n_runs = max(len(usl_runs), len(lsl_runs))
    if is_multi_col:
        if n_runs <= 1:
            eff_spec_fs = min(6.2, max(5.2, float(spec_fs) * 0.85))
        else:
            eff_spec_fs = min(5.8, max(5.2, min(float(spec_fs) * 0.80, panel_w_pt / max(28.0, n_runs * 8.4))))
    elif n_runs <= 2:
        eff_spec_fs = min(8.6, max(6.2, float(spec_fs) * 0.90))
    else:
        eff_spec_fs = min(8.0, max(5.6, min(float(spec_fs) * 0.84, panel_w_pt / max(28.0, n_runs * 7.8))))

    items: list[tuple[str, int, int, float]] = []
    for s, e, val in usl_runs:
        items.append(("USL", s, e, val))
    for s, e, val in lsl_runs:
        items.append(("LSL", s, e, val))
    # Wide contiguous runs claim Tier 0 right on their spec line first; narrow runs resolve cleanly around them.
    items.sort(key=lambda t: (-(t[2] - t[1]), t[1], 0 if t[0] == "USL" else 1))

    placed_boxes: list[tuple[float, float, float, float]] = []
    pad_x = 2.8 if is_multi_col else 2.5
    pad_y = 1.8
    min_by0 = 0.0
    max_by1 = panel_h_pt
    edge_pad_pt = 10.0 if is_multi_col else 3.0

    for kind, seg_start, seg_end, val in items:
        text = f"{kind} ({val:g})"
        lbl_w_pt = len(text) * eff_spec_fs * 0.56 + 4.0
        lbl_h_pt = eff_spec_fs * 1.28 + 2.0

        x_mid = 0.5 * (seg_start + seg_end)
        x_mid_pt = (x_mid - x_lo) * x_dir * pt_per_x
        y_val_pt = (val - y_lo) * y_dir * pt_per_y

        if lbl_w_pt >= panel_w_pt - 2.0 * edge_pad_pt:
            ha_mode = "center"
            anchor_x_pt = panel_w_pt * 0.5
            bx0 = anchor_x_pt - lbl_w_pt * 0.5
            bx1 = anchor_x_pt + lbl_w_pt * 0.5
        elif x_mid_pt < lbl_w_pt * 0.5 + edge_pad_pt:
            ha_mode = "left"
            anchor_x_pt = edge_pad_pt
            bx0 = anchor_x_pt
            bx1 = anchor_x_pt + lbl_w_pt
        elif x_mid_pt > panel_w_pt - lbl_w_pt * 0.5 - edge_pad_pt:
            ha_mode = "right"
            anchor_x_pt = panel_w_pt - edge_pad_pt
            bx0 = anchor_x_pt - lbl_w_pt
            bx1 = anchor_x_pt
        else:
            ha_mode = "center"
            anchor_x_pt = x_mid_pt
            bx0 = anchor_x_pt - lbl_w_pt * 0.5
            bx1 = anchor_x_pt + lbl_w_pt * 0.5
        dx_pt = anchor_x_pt - x_mid_pt

        step_pt = lbl_h_pt + 2.5
        if kind == "USL":
            candidates = [
                (3.0, "bottom"),
                (3.0 + step_pt, "bottom"),
                (3.0 + 2.0 * step_pt, "bottom"),
                (3.0 + 3.0 * step_pt, "bottom"),
                (-3.0, "top"),
                (3.0 + 4.0 * step_pt, "bottom"),
                (-(3.0 + step_pt), "top"),
                (3.0 + 5.0 * step_pt, "bottom"),
            ]
        else:
            candidates = [
                (-3.0, "top"),
                (-(3.0 + step_pt), "top"),
                (-(3.0 + 2.0 * step_pt), "top"),
                (-(3.0 + 3.0 * step_pt), "top"),
                (3.0, "bottom"),
                (-(3.0 + 4.0 * step_pt), "top"),
                (3.0 + step_pt, "bottom"),
                (-(3.0 + 5.0 * step_pt), "top"),
            ]

        best_choice: tuple[float, str, tuple[float, float, float, float]] | None = None
        best_area = float("inf")
        for dy_pt, va in candidates:
            if va == "bottom":
                by0 = y_val_pt + dy_pt
                by1 = by0 + lbl_h_pt
            else:
                by1 = y_val_pt + dy_pt
                by0 = by1 - lbl_h_pt

            overlap_area = 0.0
            for ox0, oy0, ox1, oy1 in placed_boxes:
                ow = max(0.0, min(bx1 + pad_x, ox1) - max(bx0 - pad_x, ox0))
                oh = max(0.0, min(by1 + pad_y, oy1) - max(by0 - pad_y, oy0))
                overlap_area += ow * oh

            if overlap_area <= 0.0:
                best_choice = (dy_pt, va, (bx0, by0, bx1, by1))
                best_area = 0.0
                break
            if overlap_area < best_area:
                best_area = overlap_area
                best_choice = (dy_pt, va, (bx0, by0, bx1, by1))

        assert best_choice is not None
        dy_pt, va, box = best_choice
        placed_boxes.append(box)
        min_by0 = min(min_by0, box[1])
        max_by1 = max(max_by1, box[3])

        needs_leader = (abs(dy_pt) > 5.0) or (abs(dx_pt) > lbl_w_pt * 0.65)
        arrow_kw = (
            dict(arrowstyle="-", color=lim_col, lw=0.65, alpha=0.72, shrinkA=1, shrinkB=1)
            if needs_leader
            else None
        )
        ann = ax.annotate(
            text,
            xy=(x_mid, val),
            xytext=(dx_pt, dy_pt),
            textcoords="offset points",
            color=lim_col,
            fontsize=eff_spec_fs,
            fontweight="bold",
            va=va,
            ha=ha_mode,
            bbox=dict(boxstyle="square,pad=0.06", facecolor=ax_bg, edgecolor="none", alpha=0.86),
            arrowprops=arrow_kw,
            clip_on=True,
            zorder=8,
        )
        ann._spec_label_box_pt = box  # type: ignore[attr-defined]

    if allow_ylim_expand and (min_by0 < 2.0 or max_by1 > panel_h_pt - 2.0):
        extra_lo = max(0.0, (4.0 - min_by0) / pt_per_y)
        extra_hi = max(0.0, (max_by1 - (panel_h_pt - 4.0)) / pt_per_y)
        if y_dir > 0:
            ax.set_ylim(y_lo - extra_lo, y_hi + extra_hi)
        else:
            ax.set_ylim(y_lo + extra_lo, y_hi - extra_hi)


def place_nominal_outside_y_axis(
    ax,
    nominal_markers: list[tuple[float, str]],
    tick_fs: float,
) -> float:
    """Render non-overlapping Nominal labels outside left Y-axis, suppress colliding ticks, return max width in pt."""
    if not nominal_markers:
        return 0.0
    y_lo, y_hi = ax.get_ylim()
    y_min_v, y_max_v = min(y_lo, y_hi), max(y_lo, y_hi)
    y_span = max(1e-9, abs(y_hi - y_lo))

    dedup: list[tuple[float, str]] = []
    for val, col in nominal_markers:
        if not np.isfinite(val):
            continue
        if not (y_min_v - 1e-9 <= val <= y_max_v + 1e-9):
            continue
        if not any(abs(v - val) <= 1e-9 for v, _ in dedup):
            dedup.append((float(val), col))

    if not dedup:
        return 0.0

    # Keep only vertically separated Nominal labels (suppress tightly colliding duplicates)
    min_nom_gap = 0.065 * y_span
    placed: list[tuple[float, str]] = []
    for val, col in sorted(dedup, key=lambda t: t[0]):
        if not any(abs(val - pv) < min_nom_gap for pv, _ in placed):
            placed.append((val, col))

    tol = 0.055 * y_span
    ticks = [float(t) for t in ax.get_yticks() if y_min_v - 1e-9 <= t <= y_max_v + 1e-9]
    if ticks:
        ax.yaxis.set_major_locator(FixedLocator(ticks))
        labels = [
            "" if any(abs(t - nv) <= tol for nv, _ in placed) else f"{t:g}"
            for t in ticks
        ]
        ax.yaxis.set_major_formatter(FixedFormatter(labels))

    max_len = 0
    for val, col in placed:
        lbl = f"Nominal ({val:g})"
        max_len = max(max_len, len(lbl))
        ax.text(
            -0.018,
            val,
            lbl,
            transform=ax.get_yaxis_transform(),
            ha="right",
            va="center",
            fontsize=tick_fs,
            fontweight="semibold",
            color=col,
            clip_on=False,
            zorder=11,
        )
    return max_len * float(tick_fs) * 0.56 + 10.0


def draw_batched_boxplot(
    ax,
    groups: list[np.ndarray],
    positions: list[float] | list[int],
    width: float,
    *,
    box_fc: str,
    box_ec: str,
    box_alpha: float = 1.0,
    box_lw: float = 0.75,
    med_color: str = "#1F5AA6",
    med_lw: float = 0.95,
    whisker_color: str = "#1F5AA6",
    whisker_lw: float = 0.70,
    flier_color: str = "#1F5AA6",
    flier_ms: float = 2.8,
    flier_alpha: float = 0.92,
    show_caps: bool = False,
    show_outliers: bool = True,
    zorder: int = 3,
) -> None:
    """Render JMP outlier box plots using 3 batched Matplotlib collections (no whisker end-caps by default)."""
    if not groups or not positions:
        return
    half_w = float(width) * 0.5
    cap_hw = half_w * 0.52

    box_patches: list[Rectangle] = []
    med_segs: list[np.ndarray] = []
    whisk_segs: list[np.ndarray] = []
    flier_xs: list[np.ndarray] = []
    flier_ys: list[np.ndarray] = []

    for pos, g in zip(positions, groups):
        if g.size == 0:
            continue
        p = float(pos)
        q1, med, q3 = np.quantile(g, [0.25, 0.5, 0.75])
        iqr = q3 - q1
        lo_lim = q1 - 1.5 * iqr
        hi_lim = q3 + 1.5 * iqr
        in_lo = g[g >= lo_lim]
        in_hi = g[g <= hi_lim]
        wlo = float(np.min(in_lo)) if in_lo.size else float(q1)
        whi = float(np.max(in_hi)) if in_hi.size else float(q3)

        box_patches.append(Rectangle((p - half_w, float(q1)), float(width), max(0.0, float(q3 - q1))))
        med_segs.append(np.array([[p - half_w, float(med)], [p + half_w, float(med)]]))
        whisk_segs.append(np.array([[p, float(q1)], [p, wlo]]))
        whisk_segs.append(np.array([[p, float(q3)], [p, whi]]))
        if show_caps:
            whisk_segs.append(np.array([[p - cap_hw, wlo], [p + cap_hw, wlo]]))
            whisk_segs.append(np.array([[p - cap_hw, whi], [p + cap_hw, whi]]))

        if show_outliers:
            fl_mask = (g < wlo) | (g > whi)
            if np.any(fl_mask):
                fy = g[fl_mask]
                flier_xs.append(np.full(fy.size, p, dtype=float))
                flier_ys.append(fy)

    if box_patches:
        pc = PatchCollection(
            box_patches,
            facecolor=box_fc,
            edgecolor=box_ec,
            linewidths=box_lw,
            alpha=box_alpha,
            zorder=zorder,
        )
        ax.add_collection(pc)
    if whisk_segs:
        ax.add_collection(
            LineCollection(whisk_segs, colors=whisker_color, linewidths=whisker_lw, zorder=zorder)
        )
    if med_segs:
        ax.add_collection(
            LineCollection(med_segs, colors=med_color, linewidths=med_lw, zorder=zorder + 0.1)
        )
    if show_outliers and flier_xs:
        ax.plot(
            np.concatenate(flier_xs),
            np.concatenate(flier_ys),
            linestyle="None",
            marker="o",
            markersize=flier_ms,
            markerfacecolor=flier_color,
            markeredgecolor="none",
            alpha=flier_alpha,
            zorder=zorder + 0.05,
        )
    ax.autoscale_view()

ZONE_NAMES: tuple[str, ...] = (
    "X",
    "Y",
    "Group X",
    "Group Y",
    "Overlay",
    "Color",
    "Wrap",
    "Page",
)

TOOLBAR_ELEMENT_GROUPS: tuple[tuple[str, ...], ...] = (
    ("Points", "Smoother", "Line of Fit", "Ellipse", "Contour"),
    ("Line", "Bar", "Area", "Box Plot", "Histogram"),
    ("Heatmap", "Pie", "Treemap", "Mosaic"),
    ("Caption Box (Per Factor)",),
)
ELEMENT_NAMES: tuple[str, ...] = tuple(e for grp in TOOLBAR_ELEMENT_GROUPS for e in grp)
ALL_SUPPORTED_ELEMENTS: frozenset[str] = frozenset(ELEMENT_NAMES) | frozenset(
    {"Violin", "CDF", "Hexbin", "Variability", "Control Chart (Xbar-R)", "Control Chart (I-MR)"}
)

# Canonical JMP reference colors (Graph Builder Multi-Line & Box Plot + Mean Curve)
JMP_PASS_BLUE = "#1F5AA6"
JMP_PASS_SPAGHETTI = "#9EB5DC"
JMP_FAIL_CRIMSON = "#9E0B22"
JMP_PASS_BLUE_DARK = "#60A5FA"
JMP_PASS_SPAGHETTI_DARK = "#6489C4"
JMP_FAIL_CRIMSON_DARK = "#F43F5E"

# Canonical JMP multi-group Overlay colors (e.g. Housing VEndor: Blue vs Red)
JMP_OV_BLUE = "#4169C1"
JMP_OV_RED = "#C24149"
JMP_OV_BLUE_DARK = "#60A5FA"
JMP_OV_RED_DARK = "#F87171"

_JMP_OVERLAY_PALETTE: tuple[str, ...] = (
    JMP_OV_BLUE,
    JMP_OV_RED,
    "#2F8F5B",
    "#D97D2B",
    "#7E57C2",
    "#1F8EA3",
    "#8C564B",
    "#E377C2",
)
_JMP_OVERLAY_PALETTE_DARK: tuple[str, ...] = (
    JMP_OV_BLUE_DARK,
    JMP_OV_RED_DARK,
    "#4ADE80",
    "#FB923C",
    "#A78BFA",
    "#38BDF8",
    "#D6A48E",
    "#F472B6",
)

_JMP_PALETTE: tuple[str, ...] = (
    JMP_PASS_BLUE,
    JMP_FAIL_CRIMSON,
    "#2f8f5b",
    "#d97d2b",
    "#7e57c2",
    "#1f8ea3",
    "#8c564b",
    "#e377c2",
)

TOOLBAR_TOOLS: tuple[str, ...] = (
    "Arrow",
    "Help",
    "Selection",
    "Scroller",
    "Grabber",
    "Brush",
    "Lasso",
    "Magnifier",
    "Crosshair",
    "Ruler",
    "Show Data Table",
    "Local Data Filter",
)

_TOOL_MODE_NAMES: tuple[str, ...] = (
    "Arrow",
    "Help",
    "Selection",
    "Scroller",
    "Grabber",
    "Brush",
    "Lasso",
    "Magnifier",
    "Crosshair",
    "Ruler",
)


def _make_drag_pill_pixmap(text: str, dpr: float = 1.0) -> QPixmap:
    """Create a crisp HiDPI theme-aware JMP drag pill pixmap for column and zone drags."""
    is_dark = get_current_theme() == "dark"
    bg = QColor("#1e3a8a" if is_dark else "#dbeafe")
    bd = QColor("#60a5fa" if is_dark else "#2563eb")
    fg = QColor("#f8fafc" if is_dark else "#1e3a8a")

    font = QApplication.font()
    font.setBold(True)
    font.setPointSize(10)
    fm = QFontMetrics(font)
    elided = fm.elidedText(str(text or "").strip() or "Column", Qt.TextElideMode.ElideRight, 190)
    w = max(56, fm.horizontalAdvance(elided) + 22)
    h = max(24, fm.height() + 10)
    scale = max(1.0, float(dpr or 1.0))
    pm = QPixmap(max(1, int(round(w * scale))), max(1, int(round(h * scale))))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    p.setBrush(bg)
    p.setPen(QPen(bd, 1.5))
    p.drawRoundedRect(1, 1, w - 2, h - 2, 4, 4)
    p.setFont(font)
    p.setPen(fg)
    p.drawText(QRect(0, 0, w, h), Qt.AlignmentFlag.AlignCenter, elided)
    p.end()
    return pm


def _drag_pill_hotspot(pm: QPixmap) -> QPoint:
    """Return logical-pixel center hotspot for a possibly HiDPI drag pill pixmap."""
    scale = max(1.0, float(pm.devicePixelRatio() or 1.0))
    return QPoint(max(1, int(round(pm.width() / scale)) // 2), max(1, int(round(pm.height() / scale)) // 2))


class _DraggableColumnsList(QListWidget):
    """JMP Columns list initiating QDrag with JMP_COLUMN_MIME."""

    def startDrag(self, supportedActions) -> None:  # noqa: N802
        item = self.currentItem()
        if item is None:
            return
        col = item.data(Qt.ItemDataRole.UserRole) or item.text()
        disp = item.text() or str(col)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(JMP_COLUMN_MIME, str(col).encode("utf-8"))
        drag.setMimeData(mime)
        pm = _make_drag_pill_pixmap(disp, dpr=self.devicePixelRatioF())
        drag.setPixmap(pm)
        drag.setHotSpot(_drag_pill_hotspot(pm))
        drag.exec(Qt.DropAction.CopyAction)


class _DropZoneWidget(QFrame):
    """Exact JMP drop zone supporting drop-in, drag-out-to-delete, and drag-to-move."""

    variableDropped = Signal(str, str, str)  # target_zone, col_name, source_zone
    variableRemoved = Signal(str)  # zone_name

    def __init__(
        self,
        zone_name: str,
        *,
        vertical: bool = False,
        min_w: int = 0,
        min_h: int = 24,
        max_w: int | None = None,
        max_h: int | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.zone_name = zone_name
        self._vertical = vertical
        self._column_name: str | None = None
        self._display_name: str | None = None
        self._drag_start_pos: QPoint | None = None
        self._edit_enabled: bool = True
        self._col_validator: Any = None

        self.setAcceptDrops(True)
        if min_w:
            self.setMinimumWidth(min_w)
        if min_h:
            self.setMinimumHeight(min_h)
        if max_w:
            self.setMaximumWidth(max_w)
        if max_h:
            self.setMaximumHeight(max_h)
        self._apply_idle_style()

    def _apply_idle_style(self, highlight: bool = False) -> None:
        is_dark = get_current_theme() == "dark"
        if highlight:
            if is_dark:
                self.setStyleSheet(
                    "QFrame { background-color: #1e3a8a; border: 1.5px solid #60a5fa; border-radius: 1px; }"
                )
            else:
                self.setStyleSheet(
                    "QFrame { background-color: #dbeafe; border: 1.5px solid #3b82f6; border-radius: 0px; }"
                )
        elif self._column_name:
            if is_dark:
                self.setStyleSheet(
                    "QFrame { background-color: #1e293b; border: 1px solid #64748b; border-radius: 1px; }"
                )
            else:
                self.setStyleSheet(
                    "QFrame { background-color: #f6f6f4; border: 1px solid #c8c8c4; border-radius: 0px; }"
                )
        else:
            if is_dark:
                self.setStyleSheet(
                    "QFrame { background-color: #0f172a; border: 1px solid #334155; border-radius: 1px; }"
                )
            else:
                self.setStyleSheet(
                    "QFrame { background-color: #fafafa; border: 1px solid #cfcfcb; border-radius: 0px; }"
                )

    def column_name(self) -> str | None:
        return self._column_name

    def set_column(self, col_name: str | None, display_name: str | None = None) -> None:
        clean = str(col_name).strip() if col_name else None
        self._column_name = clean or None
        disp = str(display_name).strip() if display_name else None
        self._display_name = (disp or self._column_name) if self._column_name else None
        self._drag_start_pos = None
        self._apply_idle_style()
        self.setCursor(
            Qt.CursorShape.OpenHandCursor
            if (self._edit_enabled and self._column_name)
            else Qt.CursorShape.ArrowCursor
        )
        self.setToolTip(
            f"{self.zone_name}: {self._display_name} (drag out to delete, right-click to clear)"
            if self._column_name
            else f"Drop column here for {self.zone_name}"
        )
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        is_dark = get_current_theme() == "dark"
        if self._column_name:
            shown = self._display_name or self._column_name
            text = (
                f"{self.zone_name}:\n{shown}"
                if self.zone_name in ("Overlay", "Color", "Size", "Interval")
                else shown
            )
            p.setPen(QColor("#f1f5f9" if is_dark else "#6e6e6a"))
            font = p.font()
            font.setBold(True)
            font.setPointSize(9 if self.zone_name in ("Overlay", "Color", "Size", "Interval") else 9)
            p.setFont(font)
        else:
            text = self.zone_name
            p.setPen(QColor("#94a3b8" if is_dark else "#b8b8b4"))
            font = p.font()
            font.setBold(True)
            font.setPointSize(9 if self.zone_name in ("Map Shape", "Freq") else 10)
            p.setFont(font)

        if self._vertical:
            p.save()
            p.translate(self.width() / 2.0, self.height() / 2.0)
            p.rotate(-90 if self.zone_name == "Y" else 90)
            p.drawText(
                int(-self.height() / 2.0),
                int(-self.width() / 2.0),
                self.height(),
                self.width(),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )
            p.restore()
        else:
            p.drawText(
                self.rect().adjusted(3, 1, -3, -1),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                text,
            )
        p.end()

    def set_edit_enabled(self, enabled: bool) -> None:
        self._edit_enabled = bool(enabled)
        self.setAcceptDrops(self._edit_enabled)
        self.setCursor(
            Qt.CursorShape.OpenHandCursor
            if (self._edit_enabled and self._column_name)
            else Qt.CursorShape.ArrowCursor
        )
        if not self._edit_enabled:
            self._drag_start_pos = None
            self._apply_idle_style(highlight=False)

    def set_column_validator(self, fn: Any) -> None:
        self._col_validator = fn

    def _extract_valid_column(self, mime: QMimeData | None) -> str | None:
        if mime is None:
            return None
        if mime.hasFormat(JMP_COLUMN_MIME):
            col = bytes(mime.data(JMP_COLUMN_MIME)).decode("utf-8", errors="ignore").strip()
        elif mime.hasText():
            col = mime.text().strip()
        else:
            return None
        if not col:
            return None
        if callable(self._col_validator) and not self._col_validator(col):
            return None
        return col

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self._edit_enabled:
            if event.button() == Qt.MouseButton.LeftButton and self._column_name:
                self._drag_start_pos = event.position().toPoint()
            elif event.button() == Qt.MouseButton.RightButton and self._column_name:
                disp = self._display_name or self._column_name
                menu = QMenu(self)
                act_rm = menu.addAction(f"Remove '{disp}' from {self.zone_name}")
                if menu.exec(event.globalPosition().toPoint()) == act_rm:
                    self.variableRemoved.emit(self.zone_name)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_start_pos = None
        super().mouseReleaseEvent(event)

    def _start_zone_drag(self, col: str, disp: str) -> Qt.DropAction:
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(JMP_COLUMN_MIME, col.encode("utf-8"))
        mime.setData(JMP_ZONE_SOURCE_MIME, self.zone_name.encode("utf-8"))
        # Omit text/plain so QLineEdit and external macOS apps (Finder/Desktop/editors)
        # never hijack a drag-out drop and suppress variable removal.
        drag.setMimeData(mime)
        pm = _make_drag_pill_pixmap(f"{self.zone_name}: {disp}", dpr=self.devicePixelRatioF())
        drag.setPixmap(pm)
        drag.setHotSpot(_drag_pill_hotspot(pm))
        result = drag.exec(Qt.DropAction.MoveAction)
        target = drag.target()
        accepted_by_other = target is not None and not isinstance(target, (_DropZoneWidget, _DropAwareFigureCanvas))
        # Dragged out into empty space (or onto a non-drop widget) -> delete variable from this zone!
        if result == Qt.DropAction.IgnoreAction or accepted_by_other:
            self.variableRemoved.emit(self.zone_name)
        return result

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if (
            self._edit_enabled
            and self._column_name
            and self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength() >= 6
        ):
            col = self._column_name
            disp = self._display_name or col
            self._drag_start_pos = None
            self._start_zone_drag(col, disp)
            return
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._edit_enabled and self._extract_valid_column(event.mimeData()) is not None:
            self._apply_idle_style(highlight=True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._edit_enabled and self._extract_valid_column(event.mimeData()) is not None:
            event.acceptProposedAction()
            return
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._apply_idle_style(highlight=False)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._apply_idle_style(highlight=False)
        if not self._edit_enabled:
            event.setDropAction(Qt.DropAction.IgnoreAction)
            event.ignore()
            return
        mime = event.mimeData()
        col = self._extract_valid_column(mime)
        src_zone = ""
        if mime.hasFormat(JMP_ZONE_SOURCE_MIME):
            src_zone = bytes(mime.data(JMP_ZONE_SOURCE_MIME)).decode("utf-8", errors="ignore").strip()
        if col:
            self.variableDropped.emit(self.zone_name, col, src_zone)
            event.acceptProposedAction()
            return
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()


class _DropAwareFigureCanvas(FigureCanvasQTAgg):
    """FigureCanvasQTAgg supporting direct JMP edge drag-in AND drag-out/move for canvas-rendered zones.

    Edges map directly to Graph Builder roles:
      - Top edge    -> Group X
      - Left edge   -> Y
      - Bottom edge -> X
      - Right edge  -> Group Y
    """

    variableDropped = Signal(str, str, str)  # target_zone, col_name, source_zone
    variableRemoved = Signal(str)  # zone_name
    canvasResized = Signal(int, int)  # width, height

    def __init__(self, figure: Figure, parent: QWidget | None = None):
        super().__init__(figure)
        if parent is not None:
            self.setParent(parent)
        self.setAcceptDrops(True)
        self._drop_hover_zone: str | None = None
        self._drop_hover_rect: QRect | None = None
        self._drop_hover_src_zone: str = ""
        self._drop_enabled: bool = True
        self._zone_lookup_fn: Any = None
        self._col_validator: Any = None
        self._drag_source_fn: Any = None
        self._drag_origin: tuple[QPoint, str, str, str] | None = None
        self._drag_hover_zone: str | None = None
        self._drag_hover_rect: QRect | None = None
        self._drag_tooltip_active: bool = False

    def set_drop_enabled(self, enabled: bool) -> None:
        self._drop_enabled = bool(enabled)
        self.setAcceptDrops(self._drop_enabled)
        if not self._drop_enabled:
            self._drag_origin = None
            dirty = self._drop_hover_zone is not None or self._drag_hover_zone is not None
            self._drop_hover_zone = None
            self._drop_hover_rect = None
            self._drop_hover_src_zone = ""
            self._drag_hover_zone = None
            self._drag_hover_rect = None
            if self._drag_tooltip_active:
                self._drag_tooltip_active = False
                self.setToolTip("")
            if dirty:
                self.update()

    def set_zone_lookup(self, fn: Any) -> None:
        self._zone_lookup_fn = fn

    def set_column_validator(self, fn: Any) -> None:
        self._col_validator = fn

    def set_drag_source_resolver(self, fn: Any) -> None:
        self._drag_source_fn = fn

    def _extract_valid_column(self, mime: QMimeData | None) -> str | None:
        if mime is None:
            return None
        if mime.hasFormat(JMP_COLUMN_MIME):
            col = bytes(mime.data(JMP_COLUMN_MIME)).decode("utf-8", errors="ignore").strip()
        elif mime.hasText():
            col = mime.text().strip()
        else:
            return None
        if not col:
            return None
        if callable(self._col_validator) and not self._col_validator(col):
            return None
        return col

    @staticmethod
    def _extract_source_zone(mime: QMimeData | None) -> str:
        if mime is not None and mime.hasFormat(JMP_ZONE_SOURCE_MIME):
            return bytes(mime.data(JMP_ZONE_SOURCE_MIME)).decode("utf-8", errors="ignore").strip()
        return ""

    def _has_column_mime(self, mime: QMimeData | None) -> bool:
        return self._extract_valid_column(mime) is not None

    def resolve_drop_zone(self, pos: QPoint, src_zone: str = "") -> tuple[str | None, QRect | None]:
        """Map a canvas-local position to ('Group X'|'Y'|'X'|'Group Y', overlay_rect) or (None, None)."""
        w = max(1, int(self.width()))
        h = max(1, int(self.height()))
        x = int(pos.x())
        y = int(pos.y())
        if x < 0 or y < 0 or x > w or y > h:
            return None, None

        top_band = min(max(40, min(92, int(round(h * 0.20)))), max(10, h // 3))
        bot_band = min(max(44, min(100, int(round(h * 0.22)))), max(10, h // 3))
        left_band = min(max(56, min(116, int(round(w * 0.18)))), max(10, w // 3))
        right_band = min(max(44, min(96, int(round(w * 0.16)))), max(10, w // 3))

        # When dragging a zone OUT of itself, keep its self-re-drop band tight to the
        # header/title strip so pulling it into the plot interior immediately removes it.
        eff_top = min(top_band, 42) if src_zone == "Group X" else top_band
        eff_bot = min(bot_band, 44) if src_zone == "X" else bot_band
        eff_left = min(left_band, 48) if src_zone == "Y" else left_band
        eff_right = min(right_band, 42) if src_zone == "Group Y" else right_band

        candidates: list[tuple[float, str]] = []
        if y <= eff_top:
            candidates.append((y / max(1.0, float(eff_top)), "Group X"))
        if y >= h - eff_bot:
            candidates.append(((h - y) / max(1.0, float(eff_bot)), "X"))
        if x <= eff_left:
            candidates.append((x / max(1.0, float(eff_left)), "Y"))
        if x >= w - eff_right:
            candidates.append(((w - x) / max(1.0, float(eff_right)), "Group Y"))

        if not candidates:
            return None, None
        candidates.sort(key=lambda item: item[0])
        zone = candidates[0][1]

        bar_h = min(max(30, min(48, int(round(h * 0.14)))), max(16, h // 3))
        bar_w = min(max(32, min(52, int(round(w * 0.11)))), max(16, w // 3))
        if zone == "Group X":
            rect = QRect(4, 3, max(20, w - 8), bar_h)
        elif zone == "X":
            rect = QRect(4, max(3, h - bar_h - 3), max(20, w - 8), bar_h)
        elif zone == "Y":
            rect = QRect(3, 4, bar_w, max(20, h - 8))
        else:
            rect = QRect(max(3, w - bar_w - 3), 4, bar_w, max(20, h - 8))
        return zone, rect

    def _update_drop_hover(self, pos: QPoint | None, src_zone: str = "") -> str | None:
        zone, rect = self.resolve_drop_zone(pos, src_zone=src_zone) if pos is not None else (None, None)
        eff_src = src_zone if zone is not None else ""
        changed = (
            zone != self._drop_hover_zone
            or rect != self._drop_hover_rect
            or eff_src != self._drop_hover_src_zone
        )
        if zone is not None and self._drag_hover_zone is not None:
            self._drag_hover_zone = None
            self._drag_hover_rect = None
            changed = True
        if changed:
            self._drop_hover_zone = zone
            self._drop_hover_rect = rect
            self._drop_hover_src_zone = eff_src
            self.update()
        return zone

    def _update_drag_hover(self, pos: QPoint | None) -> tuple[str, str, str, QRect] | None:
        if pos is None or not self._drop_enabled or not callable(self._drag_source_fn):
            if self._drag_hover_zone is not None or self._drag_hover_rect is not None:
                self._drag_hover_zone = None
                self._drag_hover_rect = None
                if self._drag_tooltip_active:
                    self._drag_tooltip_active = False
                    self.setToolTip("")
                self.update()
            return None
        hit = self._drag_source_fn(pos)
        if hit is None:
            if self._drag_hover_zone is not None or self._drag_hover_rect is not None:
                self._drag_hover_zone = None
                self._drag_hover_rect = None
                if self._drag_tooltip_active:
                    self._drag_tooltip_active = False
                    self.setToolTip("")
                self.update()
            return None
        zone, _col, disp, rect = hit
        if zone != self._drag_hover_zone or rect != self._drag_hover_rect:
            self._drag_hover_zone = zone
            self._drag_hover_rect = rect
            self._drag_tooltip_active = True
            self.setToolTip(f"{zone}: {disp} (drag out to remove, drag to another zone to move, right-click for menu)")
            self.update()
        return hit

    def clear_interaction_overlays(self) -> None:
        """Clear pending drag origin, hover outlines, drop overlays, and drag tooltip."""
        self._drag_origin = None
        dirty = (
            self._drop_hover_zone is not None
            or self._drop_hover_rect is not None
            or self._drag_hover_zone is not None
            or self._drag_hover_rect is not None
        )
        self._drop_hover_zone = None
        self._drop_hover_rect = None
        self._drop_hover_src_zone = ""
        self._drag_hover_zone = None
        self._drag_hover_rect = None
        if self._drag_tooltip_active:
            self._drag_tooltip_active = False
            self.setToolTip("")
        if dirty:
            self.update()

    def _start_canvas_zone_drag(self, zone: str, col: str, disp: str) -> Qt.DropAction:
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(JMP_COLUMN_MIME, col.encode("utf-8"))
        mime.setData(JMP_ZONE_SOURCE_MIME, zone.encode("utf-8"))
        # Omit text/plain so QLineEdit and external macOS apps never hijack drag-out removal.
        drag.setMimeData(mime)
        pm = _make_drag_pill_pixmap(f"{zone}: {disp}", dpr=self.devicePixelRatioF())
        drag.setPixmap(pm)
        drag.setHotSpot(_drag_pill_hotspot(pm))
        result = drag.exec(Qt.DropAction.MoveAction)
        self._update_drop_hover(None)
        self._update_drag_hover(None)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        target = drag.target()
        accepted_by_other = target is not None and not isinstance(target, (_DropZoneWidget, _DropAwareFigureCanvas))
        if result == Qt.DropAction.IgnoreAction or accepted_by_other:
            self.variableRemoved.emit(zone)
        return result

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._drag_origin = None
        if (
            self._drop_enabled
            and event.button() == Qt.MouseButton.LeftButton
            and callable(self._drag_source_fn)
        ):
            pos = event.position().toPoint()
            hit = self._drag_source_fn(pos)
            if hit is not None:
                zone, col, disp, _rect = hit
                self._drag_origin = (pos, zone, col, disp)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self._drag_origin = None
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_origin = None
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._update_drag_hover(None)
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        sz = event.size()
        old = event.oldSize()
        if sz.width() > 0 and sz.height() > 0 and (sz.width() != old.width() or sz.height() != old.height()):
            self.canvasResized.emit(sz.width(), sz.height())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        if (
            self._drop_enabled
            and self._drag_origin is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
        ):
            start_pos, zone, col, disp = self._drag_origin
            if (pos - start_pos).manhattanLength() >= 6:
                self._drag_origin = None
                self._update_drag_hover(None)
                self._start_canvas_zone_drag(zone, col, disp)
                return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            self._drag_origin = None
            self._update_drag_hover(pos)
        super().mouseMoveEvent(event)

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._drop_enabled and self._has_column_mime(event.mimeData()):
            src_zone = self._extract_source_zone(event.mimeData())
            self._update_drop_hover(event.position().toPoint(), src_zone=src_zone)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._drop_enabled and self._has_column_mime(event.mimeData()):
            src_zone = self._extract_source_zone(event.mimeData())
            zone = self._update_drop_hover(event.position().toPoint(), src_zone=src_zone)
            if zone is not None:
                event.acceptProposedAction()
                return
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._update_drop_hover(None)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        pos = event.position().toPoint()
        mime = event.mimeData()
        src_zone = self._extract_source_zone(mime)
        zone, _rect = self.resolve_drop_zone(pos, src_zone=src_zone)
        self._update_drop_hover(None)
        if not self._drop_enabled or zone is None:
            event.setDropAction(Qt.DropAction.IgnoreAction)
            event.ignore()
            return
        col = self._extract_valid_column(mime)
        if col:
            self.variableDropped.emit(zone, col, src_zone)
            event.acceptProposedAction()
            return
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.ignore()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._drop_hover_zone is not None and self._drop_hover_rect is not None:
            rect = self._drop_hover_rect
            zone = self._drop_hover_zone
            is_dark = get_current_theme() == "dark"
            fill_col = QColor(30, 58, 138, 215) if is_dark else QColor(219, 234, 254, 215)
            border_col = QColor("#60a5fa" if is_dark else "#2563eb")
            text_col = QColor("#f8fafc" if is_dark else "#1e3a8a")

            cur_col = self._zone_lookup_fn(zone) if callable(self._zone_lookup_fn) else None
            if self._drop_hover_src_zone and self._drop_hover_src_zone == zone and cur_col:
                raw_label = f"{zone}: {cur_col}"
            elif cur_col:
                raw_label = f"{zone} (Replace: {cur_col})"
            else:
                raw_label = zone

            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setBrush(fill_col)
            p.setPen(QPen(border_col, 2.0))
            p.drawRoundedRect(rect, 3, 3)

            font = p.font()
            font.setBold(True)
            font.setPointSize(10)
            p.setFont(font)
            p.setPen(text_col)
            avail_px = max(24, (rect.height() - 12) if zone in ("Y", "Group Y") else (rect.width() - 16))
            label = p.fontMetrics().elidedText(raw_label, Qt.TextElideMode.ElideRight, avail_px)
            if zone in ("Y", "Group Y"):
                p.save()
                p.translate(rect.center().x(), rect.center().y())
                p.rotate(-90 if zone == "Y" else 90)
                p.drawText(
                    int(-rect.height() / 2.0),
                    int(-rect.width() / 2.0),
                    rect.height(),
                    rect.width(),
                    Qt.AlignmentFlag.AlignCenter,
                    label,
                )
                p.restore()
            else:
                p.drawText(rect.adjusted(6, 2, -6, -2), Qt.AlignmentFlag.AlignCenter, label)
            p.end()
            return

        if self._drag_hover_zone is not None and self._drag_hover_rect is not None:
            is_dark = get_current_theme() == "dark"
            fill_col = QColor(96, 165, 250, 40) if is_dark else QColor(37, 99, 235, 32)
            border_col = QColor("#60a5fa" if is_dark else "#3b82f6")
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setBrush(fill_col)
            p.setPen(QPen(border_col, 1.25))
            p.drawRoundedRect(self._drag_hover_rect, 3, 3)
            p.end()


class JMPGraphBuilderWindow(QMainWindow):
    """Exact JMP-style Graph Builder with Drag-Out-to-Delete, Y Axis Settings Dialog, and Publication Rendering."""

    def __init__(self, model: JMPDataTableModel, lang: str = DEFAULT_LANGUAGE, parent: QWidget | None = None):
        super().__init__(parent)
        self._model = model
        self._lang = lang
        self._syncing_selection = False
        self._done_mode = False
        self._tool_mode = "Arrow"

        self._zone_values: dict[str, str | None] = {z: None for z in ZONE_NAMES}
        self._extra_zones: dict[str, str | None] = {"Map Shape": None, "Size": None, "Interval": None, "Freq": None}
        self._active_elements: list[str] = ["Points"]
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []
        self._in_undo_redo: bool = False
        self._preset_name: str = ""
        self._y_axis_settings = AxisSettings(minor_ticks=4, dec=2)
        self._x_axis_settings = AxisSettings(minor_ticks=0, dec=2, label_orientation="Automatic")
        self._specs_seeded = False
        self._custom_title: str | None = None
        self._custom_xlabel: str | None = None
        self._custom_ylabel: str | None = None

        self._artist_rows: list[tuple[Any, list[int], str]] = []  # (artist, row_indices, label)
        self._rect_selector: RectangleSelector | None = None
        self._rect_selectors: list[RectangleSelector] = []
        self._hover_annot = None
        self._crosshair_v = None
        self._crosshair_h = None
        self._ruler_pts: list[tuple[Any, float, float]] = []
        self._ruler_line = None
        self._ruler_annot = None
        self._ruler_drag: dict[str, Any] | None = None
        self._help_filter_installed = False
        self._lasso_pts: list[tuple[float, float]] = []
        self._lasso_ax = None
        self._lasso_line = None
        self._pan_drag: dict[str, Any] | None = None
        self._axis_drag: dict[str, Any] | None = None
        self._local_filter_panel: JMPLocalDataFilterPanel | None = None
        self._custom_color_overrides: dict[str, str] = {}
        self._renderer_mode: str = "matplotlib"
        self._last_legend_title: str = ""
        self._last_legend_entries: list[tuple[Any, ...]] = []
        self._fonts_configured_lang: str | None = None
        self._blit_bg = None
        self._scatter_sel_records: list[tuple[Any, np.ndarray, np.ndarray]] = []
        self._line_sel_records: list[tuple[Any, set[int], float, float, int]] = []
        self._lc_sel_records: list[tuple[Any, float, float]] = []
        self._sel_overlay_lines: list[Any] = []
        self._pick_index: dict[Any, dict[str, Any]] = {}
        self._hover_line = None
        self._hover_pt = None
        self._last_hover_ts: float = 0.0
        self._last_hover_key: tuple[Any, ...] | None = None
        self._rendered_axes: Any = None
        self._outer_gx_patch = None
        self._outer_gx_text = None
        self._outer_gy_patch = None
        self._outer_gy_text = None
        self._inner_gx_strips: list[tuple[Any, Any]] = []
        self._inner_gy_strips: list[tuple[Any, Any]] = []
        self._shared_xlabel_text = None
        self._shared_ylabel_text = None
        self._shared_ylabel_pad_pt: float = 6.0
        self._shared_xlabel_labelpad_pt: float = 6.0
        self._shared_x_lbl_str: str = ""
        self._shared_y_lbl_str: str = ""
        self._has_colorbar: bool = False
        self._has_batched_overlay: bool = False
        self._default_left_panel_width: int = 238
        self._saved_left_panel_width: int = 238
        self._default_filter_panel_width: int = 240
        self._saved_filter_panel_width: int = 240
        self._last_splitter_total_width: int = 0
        self._expected_splitter_sizes: tuple[int, int] = (0, 238)
        self._last_rendered_canvas_size: tuple[int, int] | None = None
        self._render_debouncer = Debouncer(delay_ms=15, parent=self)
        get_theme_bus().themeChanged.connect(self._on_global_theme_changed)
        get_language_bus().languageChanged.connect(self._on_global_language_changed)

        self._build_ui()
        self._sc_undo = QShortcut(QKeySequence.StandardKey.Undo, self)
        self._sc_undo.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_undo.activated.connect(self._on_shortcut_undo)
        self._sc_redo = QShortcut(QKeySequence.StandardKey.Redo, self)
        self._sc_redo.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_redo.activated.connect(self._on_shortcut_redo)
        self._sc_redo_y = QShortcut(QKeySequence("Ctrl+Y"), self)
        self._sc_redo_y.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_redo_y.activated.connect(self._on_shortcut_redo)
        disable_wheel_on_combos(self)
        self._apply_gb_theme(get_current_theme())
        self._apply_language()
        self._populate_columns()
        self._seed_specs_into_y_axis()
        self._update_action_buttons()

        self._signals_connected = True
        self._model.selectionChanged.connect(self._on_model_selection_changed)
        self._model.rowStatesChanged.connect(self.render_graph)
        self._model.specsChanged.connect(self._on_specs_changed)
        self._model.dataChanged.connect(self._on_data_changed)
        self._last_saved_state: dict[str, Any] = self._capture_state()
        self.render_graph()

    def _disconnect_signals(self) -> None:
        if not getattr(self, "_signals_connected", False):
            return
        self._signals_connected = False
        for sig, slot in (
            (get_theme_bus().themeChanged, self._on_global_theme_changed),
            (get_language_bus().languageChanged, self._on_global_language_changed),
            (self._model.selectionChanged, self._on_model_selection_changed),
            (self._model.rowStatesChanged, self.render_graph),
            (self._model.specsChanged, self._on_specs_changed),
            (self._model.dataChanged, self._on_data_changed),
        ):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if getattr(self, "_local_filter_panel", None) is not None:
            self._local_filter_panel.disconnect_signals()
        if getattr(self, "_help_filter_installed", False):
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._help_filter_installed = False

    def _build_ui(self) -> None:
        self.setWindowTitle(f"{self._model.name} - Graph Builder")
        self.resize(1260, 820)
        self.setStyleSheet(
            """
            QMainWindow { background-color: #ececee; }
            QToolBar, QFrame#jmpTopStrip { background-color: #f4f4f6; border-bottom: 1px solid #d0d2d8; }
            QToolButton.jmpElemBtn {
                background-color: #ffffff; border: 1px solid #d0d2d8; border-radius: 3px;
                padding: 2px; min-width: 26px; min-height: 26px;
            }
            QToolButton.jmpElemBtn:checked {
                background-color: #dbeafe; border: 1.5px solid #2563eb;
            }
            QToolButton.jmpElemBtn:hover { background-color: #eef2ff; }
            """
        )

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Exact 12-Icon JMP Top Toolbar (Utilities left, 12 Tools right) ──
        top_strip = QFrame()
        top_strip.setObjectName("jmpTopStrip")
        top_strip.setFixedHeight(32)
        ts_lay = QHBoxLayout(top_strip)
        ts_lay.setContentsMargins(10, 3, 10, 3)
        ts_lay.setSpacing(4)

        self.cb_preset = QComboBox()
        self.cb_preset.addItems(["Graph Builder", "Distribution", "Fit Y by X", "Variability", "Control Chart"])
        self.cb_preset.setToolTip("Quick JMP analysis preset")
        self.cb_preset.setFixedHeight(22)
        self.cb_preset.currentTextChanged.connect(self.apply_preset)
        ts_lay.addWidget(self.cb_preset)

        self.btn_spec_limits = QToolButton()
        self.btn_spec_limits.setText("Spec Limits")
        self.btn_spec_limits.setToolTip("Edit USL / Target / LSL spec limits")
        self.btn_spec_limits.setFixedHeight(22)
        self.btn_spec_limits.setAutoRaise(True)
        self.btn_spec_limits.clicked.connect(self._open_spec_limits_dialog)
        ts_lay.addWidget(self.btn_spec_limits)

        self.btn_spec_from_image = QToolButton()
        self.btn_spec_from_image.setText("Spec from Image")
        self.btn_spec_from_image.setToolTip("Import USL / Target / LSL spec limits from an image")
        self.btn_spec_from_image.setFixedHeight(22)
        self.btn_spec_from_image.setAutoRaise(True)
        self.btn_spec_from_image.clicked.connect(self._open_spec_from_image_dialog)
        ts_lay.addWidget(self.btn_spec_from_image)

        self.btn_theme = QToolButton()
        self.btn_theme.setText("☀ Light" if get_current_theme() == "dark" else "☾ Dark")
        self.btn_theme.setToolTip("Toggle Light / Dark theme across all windows")
        self.btn_theme.setFixedHeight(22)
        self.btn_theme.setAutoRaise(True)
        self.btn_theme.clicked.connect(self._on_toggle_theme)
        ts_lay.addWidget(self.btn_theme)

        self.btn_export = QToolButton()
        self.btn_export.setText("Export ▾")
        self.btn_export.setFixedHeight(22)
        self.btn_export.setAutoRaise(True)
        self.btn_export.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        exp_menu = QMenu(self.btn_export)
        for fmt_lbl, fmt_key in [("PNG Image…", "png"), ("PDF Report…", "pdf"), ("PowerPoint (PPTX)…", "pptx"), ("Excel Summary…", "xlsx")]:
            act = QAction(fmt_lbl, exp_menu)
            act.triggered.connect(lambda _=False, fk=fmt_key: self._export_chart(fk))
            exp_menu.addAction(act)
        self.btn_export.setMenu(exp_menu)
        ts_lay.addWidget(self.btn_export)

        ts_lay.addStretch(1)

        self._toolbar_buttons: dict[str, QToolButton] = {}
        tool_tips = {
            "Arrow": "Arrow — Click/drag-drop or select points/lines",
            "Help": "Help — Click any widget or zone for context help",
            "Selection": "Selection — Drag rectangle to copy high-DPI PNG to clipboard",
            "Scroller": "Scroller — Drag inside plot to scroll X/Y axes",
            "Grabber": "Grabber — Drag inside plot to pan X/Y axes live",
            "Brush": "Brush — Drag rectangle to select rows (2-way sync)",
            "Lasso": "Lasso — Freehand polygon to select rows (2-way sync)",
            "Magnifier": "Magnifier — Drag box or click to zoom (double-click resets)",
            "Crosshair": "Crosshair — Live X/Y coordinate readout",
            "Ruler": "Ruler — 2-point ΔX / ΔY distance measurement",
            "Show Data Table": "Show Data Table — Focus or open source JMP Data Table",
            "Local Data Filter": "Local Data Filter — Toggle far-left filter panel",
        }

        for tname in TOOLBAR_TOOLS:
            tb = QToolButton()
            tb.setIcon(make_toolbar_icon(tname, size=18))
            tb.setIconSize(QSize(18, 18))
            tb.setToolTip(tool_tips.get(tname, tname))
            tb.setAutoRaise(True)
            tb.setFixedSize(26, 26)
            if tname == "Show Data Table":
                tb.setCheckable(False)
                tb.clicked.connect(self._on_show_data_table)
            elif tname == "Local Data Filter":
                tb.setCheckable(True)
                tb.setChecked(False)
                tb.toggled.connect(self._on_toggle_local_filter)
            else:
                tb.setCheckable(True)
                tb.setChecked(tname == "Arrow")
                tb.clicked.connect(lambda _=False, m=tname: self._set_tool_mode(m))
            self._toolbar_buttons[tname] = tb
            ts_lay.addWidget(tb)
            if tname == "Arrow":
                self.btn_reset_view = QToolButton()
                self.btn_reset_view.setIcon(make_toolbar_icon("Reset View", size=18))
                self.btn_reset_view.setIconSize(QSize(18, 18))
                self.btn_reset_view.setToolTip("Reset View — Reset zoom, pan, axis limits, and selection")
                self.btn_reset_view.setAutoRaise(True)
                self.btn_reset_view.setFixedSize(26, 26)
                self.btn_reset_view.clicked.connect(self.reset_view)
                ts_lay.addWidget(self.btn_reset_view)
        root.addWidget(top_strip)

        # ── Full-width JMP ▾ Graph Builder Disclosure Header ─────────────
        self._gb_title_bar = QFrame()
        self._gb_title_bar.setObjectName("jmpGbTitleBar")
        self._gb_title_bar.setFixedHeight(25)
        gb_tb_lay = QHBoxLayout(self._gb_title_bar)
        gb_tb_lay.setContentsMargins(6, 1, 8, 1)
        gb_tb_lay.setSpacing(3)
        lbl_disc_gb = QLabel("▾")
        lbl_disc_gb.setStyleSheet("font-size: 10px; color: #7a7a76; background: transparent; border: none;")
        lbl_rt_gb = QLabel()
        lbl_rt_gb.setPixmap(make_red_triangle_icon(11).pixmap(11, 11))
        lbl_rt_gb.setStyleSheet("background: transparent; border: none;")
        self._lbl_gb_banner = QLabel("Graph Builder")
        self._lbl_gb_banner.setStyleSheet("font-weight: 700; font-size: 14px; color: #111111; background: transparent; border: none;")
        gb_tb_lay.addWidget(lbl_disc_gb)
        gb_tb_lay.addWidget(lbl_rt_gb)
        gb_tb_lay.addWidget(self._lbl_gb_banner)
        gb_tb_lay.addStretch(1)
        root.addWidget(self._gb_title_bar)

        # ── Sub-header: Pill Buttons (Undo / Start Over / Done) | 15 Element Icons ──
        self._sub_bar = QFrame()
        self._sub_bar.setObjectName("jmpSubBar")
        self._sub_bar.setFixedHeight(36)
        sub_bar = self._sub_bar
        sb_lay = QHBoxLayout(sub_bar)
        sb_lay.setContentsMargins(8, 3, 8, 3)
        sb_lay.setSpacing(6)

        hdr_left = QWidget()
        hdr_left.setFixedWidth(232)
        btn_row = QHBoxLayout(hdr_left)
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(5)
        self.btn_recall = QPushButton("Recall")
        self.btn_recall.setProperty("class", "jmpPillBtn")
        self.btn_recall.setFixedHeight(22)
        self.btn_recall.clicked.connect(self._recall_defaults)
        self.btn_dialog = QPushButton("Dialog")
        self.btn_dialog.setProperty("class", "jmpPillBtn")
        self.btn_dialog.setFixedHeight(22)
        self.btn_dialog.clicked.connect(self.open_y_axis_settings)
        self.btn_undo = QPushButton("Undo")
        self.btn_undo.setProperty("class", "jmpPillBtn")
        self.btn_undo.setFixedHeight(22)
        self.btn_undo.clicked.connect(self.undo)
        self.btn_start_over = QPushButton("Start Over")
        self.btn_start_over.setProperty("class", "jmpPillBtn")
        self.btn_start_over.setFixedHeight(22)
        self.btn_start_over.clicked.connect(self.start_over)
        self.btn_done = QPushButton("Done")
        self.btn_done.setProperty("class", "jmpPillBtn")
        self.btn_done.setCheckable(True)
        self.btn_done.setFixedHeight(22)
        self.btn_done.toggled.connect(self.set_done_mode)
        btn_row.addWidget(self.btn_recall)
        btn_row.addWidget(self.btn_dialog)
        btn_row.addWidget(self.btn_undo)
        btn_row.addWidget(self.btn_start_over)
        btn_row.addWidget(self.btn_done)
        btn_row.addStretch(1)
        sb_lay.addWidget(hdr_left)

        # Authentic JMP 15-icon element toolbar arranged in 4 separated groups
        self._elem_buttons: dict[str, QToolButton] = {}
        elem_strip = QHBoxLayout()
        elem_strip.setSpacing(2)
        for g_idx, group in enumerate(TOOLBAR_ELEMENT_GROUPS):
            if g_idx > 0:
                elem_strip.addSpacing(8)
            for ename in group:
                tb = QToolButton()
                tb.setProperty("class", "jmpElemBtn")
                tb.setObjectName("jmpElemBtn")
                tb.setIcon(make_element_icon(ename, size=24))
                tb.setIconSize(QSize(24, 24))
                tb.setFixedSize(28, 28)
                tb.setToolTip(ename)
                tb.setCheckable(True)
                tb.setChecked(ename in self._active_elements)
                tb.clicked.connect(lambda _=False, n=ename: self._on_element_toggled(n))
                self._elem_buttons[ename] = tb
                elem_strip.addWidget(tb)
        sb_lay.addLayout(elem_strip)
        sb_lay.addStretch(1)
        root.addWidget(sub_bar)

        # ── Main Body Splitter (Optional Local Filter | Resizable Left Panel | Center JMP Grid) ──
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.setOpaqueResize(True)
        root.addWidget(self.main_splitter, 1)

        self._local_filter_panel = JMPLocalDataFilterPanel(self._model, parent=self)
        self._local_filter_panel.setVisible(False)
        self._local_filter_panel.filterChanged.connect(self.render_graph)
        self.main_splitter.addWidget(self._local_filter_panel)

        # User-resizable Left Panel (Columns + Stacked Element Property Cards) — stable on window resize, freely draggable via splitter
        self.left_panel = QWidget()
        self.left_panel.setObjectName("jmpLeftPanel")
        self.left_panel.setMinimumWidth(150)
        self.left_panel.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        lp_lay = QVBoxLayout(self.left_panel)
        lp_lay.setContentsMargins(6, 2, 4, 4)
        lp_lay.setSpacing(3)

        self.left_splitter = QSplitter(Qt.Orientation.Vertical)
        self.left_splitter.setHandleWidth(5)
        self.left_splitter.setOpaqueResize(True)

        self._cols_pane = QWidget()
        cols_pane_lay = QVBoxLayout(self._cols_pane)
        cols_pane_lay.setContentsMargins(0, 0, 0, 2)
        cols_pane_lay.setSpacing(3)

        cols_hdr_row = QHBoxLayout()
        cols_hdr_row.setContentsMargins(0, 0, 0, 0)
        cols_hdr_row.setSpacing(3)
        self._lbl_cols_rt = QLabel()
        self._lbl_cols_rt.setPixmap(make_red_triangle_icon(10).pixmap(10, 10))
        self.lbl_cols_hdr = QLabel(f"{len(self._model.df.columns)} Columns")
        self.lbl_cols_hdr.setStyleSheet("font-weight: 500; font-size: 12px; color: #111111;")
        cols_hdr_row.addWidget(self._lbl_cols_rt)
        cols_hdr_row.addWidget(self.lbl_cols_hdr)
        cols_hdr_row.addStretch(1)

        self.col_search = QLineEdit()
        self.col_search.setObjectName("jmpColSearch")
        self.col_search.setPlaceholderText("Enter column name")
        self.col_search.setFixedHeight(22)
        self.col_search.addAction(make_search_icon(12), QLineEdit.ActionPosition.LeadingPosition)
        self.col_search.textChanged.connect(self._filter_columns)

        self.col_list = _DraggableColumnsList()
        self.col_list.setObjectName("jmpColList")
        self.col_list.setDragEnabled(True)
        self.col_list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.col_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.col_list.customContextMenuRequested.connect(self._on_col_context_menu)
        self.col_list.setUniformItemSizes(False)
        self.col_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.col_list.setWordWrap(False)
        self.col_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.col_list.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.col_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.col_list.setIconSize(QSize(13, 13))
        self.col_list.setMinimumHeight(88)

        cols_pane_lay.addLayout(cols_hdr_row)
        cols_pane_lay.addWidget(self.col_search)
        cols_pane_lay.addWidget(self.col_list, 1)

        # Scrollable Stacked Element Property Cards container
        self._props_scroll = QScrollArea()
        self._props_scroll.setObjectName("jmpPropsScroll")
        self._props_scroll.setWidgetResizable(True)
        self._props_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._props_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._props_scroll.setMinimumHeight(80)
        self._props_container = QWidget()
        self._props_container.setObjectName("jmpPropsContainer")
        self._props_layout = QVBoxLayout(self._props_container)
        self._props_layout.setContentsMargins(0, 4, 0, 0)
        self._props_layout.setSpacing(6)
        self._props_scroll.setWidget(self._props_container)

        self.lbl_props_hdr = QLabel("Points")
        self.lbl_props_hdr.setStyleSheet("font-weight: 700; border: none;")

        self.cb_summary_stat = QComboBox()
        self.cb_summary_stat.addItems(["None", "Mean", "Median", "Min", "Max"])
        self.cb_summary_stat.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_err_interval = QComboBox()
        self.cb_err_interval.addItems(["Auto", "None", "Std Dev", "Std Err"])
        self.cb_err_interval.currentTextChanged.connect(self._on_prop_mutated)

        # Line property card widgets (matching exact JMP Box Plot + Line card)
        self.chk_line_row_order = QCheckBox()
        self.chk_line_row_order.toggled.connect(self._on_prop_mutated)
        self.cb_line_connection = QComboBox()
        self.cb_line_connection.addItems(["Line", "Step"])
        self.cb_line_connection.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_line_summary_stat = QComboBox()
        self.cb_line_summary_stat.addItems(["None", "Mean", "Median", "Min", "Max"])
        self.cb_line_summary_stat.setCurrentText("Mean")
        self.cb_line_summary_stat.currentTextChanged.connect(self._on_prop_mutated)
        self.chk_line_stack = QCheckBox()
        self.chk_line_stack.toggled.connect(self._on_prop_mutated)
        self.cb_line_fill = QComboBox()
        self.cb_line_fill.addItems(["None", "Fill Below"])
        self.cb_line_fill.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_line_err_interval = QComboBox()
        self.cb_line_err_interval.addItems(["Auto", "None", "Std Dev", "Std Err"])
        self.cb_line_err_interval.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_interval_style = QComboBox()
        self.cb_interval_style.addItems(["Error Bar", "Band"])
        self.cb_interval_style.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_line_missing_factors = QComboBox()
        self.cb_line_missing_factors.addItems(["Skip", "Treat as Zero"])
        self.cb_line_missing_factors.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_line_missing_values = QComboBox()
        self.cb_line_missing_values.addItems(["Connect Through", "Break Line"])
        self.cb_line_missing_values.currentTextChanged.connect(self._on_prop_mutated)

        # Box Plot property card widgets (matching exact JMP Box Plot card)
        self.cb_box_jitter = QComboBox()
        self.cb_box_jitter.addItems(["Auto", "None", "Random Uniform"])
        self.cb_box_jitter.currentTextChanged.connect(self._on_prop_mutated)
        self.chk_box_outliers = QCheckBox()
        self.chk_box_outliers.setChecked(True)
        self.chk_box_outliers.setToolTip("Show outlier dots beyond whiskers")
        self.chk_box_outliers.toggled.connect(self._on_prop_mutated)
        self.cb_box_type = QComboBox()
        self.cb_box_type.addItems(["Outlier", "Quantile"])
        self.cb_box_type.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_box_style = QComboBox()
        self.cb_box_style.addItems(["Normal", "Solid"])
        self.cb_box_style.currentTextChanged.connect(self._on_prop_mutated)
        self.chk_box_5num = QCheckBox()
        self.chk_box_5num.toggled.connect(self._on_prop_mutated)
        self.sp_box_width_prop = QDoubleSpinBox()
        self.sp_box_width_prop.setRange(0.0, 1.0)
        self.sp_box_width_prop.setSingleStep(0.1)
        self.sp_box_width_prop.setDecimals(2)
        self.sp_box_width_prop.setValue(0.0)
        self.sp_box_width_prop.valueChanged.connect(self._on_prop_mutated)

        self.cb_jitter = QComboBox()
        self.cb_jitter.addItems(["Auto", "None", "Random Uniform"])
        self.cb_jitter.currentTextChanged.connect(self._on_prop_mutated)
        self.sl_jitter = QSlider(Qt.Orientation.Horizontal)
        self.sl_jitter.setRange(0, 100)
        self.sl_jitter.setValue(45)
        self._jitter_dragging = False
        self._jitter_pre_drag_state: dict | None = None
        self.sl_jitter.sliderPressed.connect(self._on_jitter_slider_pressed)
        self.sl_jitter.valueChanged.connect(self._on_jitter_value_changed)
        self.sl_jitter.sliderReleased.connect(self._on_jitter_slider_released)

        self.cb_caption_stat = QComboBox()
        self.cb_caption_stat.addItems(["Mean", "Median", "Min", "Max"])
        self.cb_caption_stat.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_caption_xpos = QComboBox()
        self.cb_caption_xpos.addItems(["Center", "Left", "Right"])
        self.cb_caption_xpos.currentTextChanged.connect(self._on_prop_mutated)
        self.cb_caption_ypos = QComboBox()
        self.cb_caption_ypos.addItems(["Top", "Bottom"])
        self.cb_caption_ypos.currentTextChanged.connect(self._on_prop_mutated)
        self.chk_caption_per_factor = QCheckBox("Per Factor")
        self.chk_caption_per_factor.setChecked(True)
        self.chk_caption_per_factor.toggled.connect(self._on_prop_mutated)
        self.cb_caption_fmt = QComboBox()
        self.cb_caption_fmt.addItems(["Fixed Dec", "Best"])
        self.cb_caption_fmt.currentTextChanged.connect(self._on_prop_mutated)
        self.sp_caption_dec = QSpinBox()
        self.sp_caption_dec.setRange(0, 6)
        self.sp_caption_dec.setValue(2)
        self.sp_caption_dec.valueChanged.connect(self._on_prop_mutated)

        self._rebuild_property_cards()
        self.left_splitter.addWidget(self._cols_pane)
        self.left_splitter.addWidget(self._props_scroll)
        self.left_splitter.setCollapsible(0, False)
        self.left_splitter.setCollapsible(1, False)
        self.left_splitter.setStretchFactor(0, 0)
        self.left_splitter.setStretchFactor(1, 1)
        self.left_splitter.setSizes([215, 460])
        if self.left_splitter.handle(1) is not None:
            self.left_splitter.handle(1).setToolTip("Drag vertically to resize Columns list")
        lp_lay.addWidget(self.left_splitter, 1)
        self.main_splitter.addWidget(self.left_panel)

        # ── Center JMP Drop-Zone Grid + Canvas ───────────────────────────
        self._center_host = QWidget()
        self._center_host.setObjectName("jmpCenterHost")
        center_host = self._center_host
        c_grid = QGridLayout(center_host)
        c_grid.setContentsMargins(2, 0, 6, 4)
        c_grid.setHorizontalSpacing(3)
        c_grid.setVerticalSpacing(2)

        self.lbl_graph_title = QLabel("Title")
        self.lbl_graph_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_graph_title.setStyleSheet("font-weight: 700; font-size: 14px; color: #111111;")
        self.lbl_graph_title.setToolTip("Double-click to rename chart title")
        self.lbl_graph_title.installEventFilter(self)
        c_grid.addWidget(self.lbl_graph_title, 0, 1)

        self._zone_widgets: dict[str, _DropZoneWidget] = {}

        def _make_zone(zname: str, **kw) -> _DropZoneWidget:
            zw = _DropZoneWidget(zname, **kw)
            zw.set_column_validator(self._is_valid_column_name)
            zw.variableDropped.connect(self._on_zone_dropped)
            zw.variableRemoved.connect(self._on_zone_removed)
            self._zone_widgets[zname] = zw
            return zw

        # Row 1: Group X | Wrap (collapses when Group X rendered on canvas)
        c_grid.addWidget(_make_zone("Group X", min_h=22, max_h=24), 1, 1)
        c_grid.addWidget(_make_zone("Wrap", min_w=34, max_w=40, min_h=22, max_h=24), 1, 2)

        # Row 2: Y (hidden when active) | Canvas | Group Y (aligned flush with plot spines)
        c_grid.addWidget(_make_zone("Y", vertical=True, min_w=24, max_w=28, min_h=220), 2, 0)

        self.figure = Figure(figsize=(8.6, 5.6), dpi=100)
        self.canvas = _DropAwareFigureCanvas(self.figure)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.canvas.setMinimumSize(320, 220)
        self.canvas.set_zone_lookup(lambda zn: self._display_col(self._zone_values[zn]) if self._zone_values.get(zn) else None)
        self.canvas.set_column_validator(self._is_valid_column_name)
        self.canvas.set_drag_source_resolver(self._resolve_canvas_drag_source)
        self.canvas.variableDropped.connect(self._on_zone_dropped)
        self.canvas.variableRemoved.connect(self._on_zone_removed)
        self.canvas.canvasResized.connect(self._on_canvas_resized)
        self.canvas.mpl_connect("button_press_event", self._on_canvas_click)
        self.canvas.mpl_connect("motion_notify_event", self._on_canvas_hover)
        self.canvas.mpl_connect("button_release_event", self._on_canvas_release)
        self.canvas.mpl_connect("draw_event", self._on_canvas_draw_event)

        c_grid.addWidget(self.canvas, 2, 1)

        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(45)
        self._resize_timer.timeout.connect(self._on_resize_redraw)

        # Group Y holder with dynamic top & bottom spacers so the drop box aligns flush with plot top/bottom spines
        self._group_y_holder = QWidget()
        self._group_y_holder.setFixedWidth(25)
        gyh_lay = QVBoxLayout(self._group_y_holder)
        gyh_lay.setContentsMargins(0, 0, 0, 0)
        gyh_lay.setSpacing(0)
        self._gy_top_spacer = QWidget()
        self._gy_top_spacer.setFixedHeight(38)
        self._gy_bot_spacer = QWidget()
        self._gy_bot_spacer.setFixedHeight(52)
        gyh_lay.addWidget(self._gy_top_spacer)
        gyh_lay.addWidget(_make_zone("Group Y", vertical=True, min_w=23, max_w=25, min_h=120), 1)
        gyh_lay.addWidget(self._gy_bot_spacer)
        c_grid.addWidget(self._group_y_holder, 2, 2)

        # Fixed-width Right Rail (Overlay, Color, Size, Interval, Legend) — never stretches on resize
        self._right_rail = QWidget()
        self._right_rail.setFixedWidth(104)
        rr_lay = QVBoxLayout(self._right_rail)
        rr_lay.setContentsMargins(0, 2, 0, 0)
        rr_lay.setSpacing(3)
        rr_lay.addWidget(_make_zone("Overlay", min_w=102, max_w=104, min_h=46, max_h=50))
        rr_lay.addWidget(_make_zone("Color", min_w=102, max_w=104, min_h=33, max_h=36))
        rr_lay.addWidget(_make_zone("Size", min_w=102, max_w=104, min_h=33, max_h=36))
        rr_lay.addWidget(_make_zone("Interval", min_w=102, max_w=104, min_h=33, max_h=36))

        self.legend_panel = QFrame()
        self.legend_panel.setFixedWidth(104)
        self.legend_panel.setStyleSheet("QFrame { background-color: transparent; border: none; }")
        self.legend_layout = QVBoxLayout(self.legend_panel)
        self.legend_layout.setContentsMargins(2, 8, 2, 4)
        self.legend_layout.setSpacing(2)
        rr_lay.addWidget(self.legend_panel)
        rr_lay.addStretch(1)
        c_grid.addWidget(self._right_rail, 1, 3, 2, 1)

        # Row 3: Map Shape (far left, zero wasted col-0 gutter!) | X | Freq | Page
        self._bottom_strip = QWidget()
        bs_lay = QHBoxLayout(self._bottom_strip)
        bs_lay.setContentsMargins(0, 0, 0, 0)
        bs_lay.setSpacing(3)
        bs_lay.addWidget(_make_zone("Map Shape", min_w=46, max_w=48, min_h=34, max_h=38))
        bs_lay.addWidget(_make_zone("X", min_h=28, max_h=32), 1)
        self._bottom_x_stretch = QWidget()
        bs_lay.addWidget(self._bottom_x_stretch, 1)
        bs_lay.addWidget(_make_zone("Freq", min_w=36, max_w=38, min_h=34, max_h=38))
        c_grid.addWidget(self._bottom_strip, 3, 0, 1, 3)
        c_grid.addWidget(_make_zone("Page", min_w=102, max_w=104, min_h=34, max_h=38), 3, 3)

        c_grid.setColumnStretch(1, 1)
        c_grid.setRowStretch(2, 1)

        self.main_splitter.addWidget(center_host)
        self.main_splitter.setCollapsible(0, False)
        self.main_splitter.setCollapsible(1, False)
        self.main_splitter.setCollapsible(2, False)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 0)
        self.main_splitter.setStretchFactor(2, 1)
        self.main_splitter.setSizes([0, self._default_left_panel_width, max(480, 1260 - self._default_left_panel_width - 5)])
        if self.main_splitter.handle(1) is not None:
            self.main_splitter.handle(1).setToolTip("Drag horizontally to resize Local Data Filter")
        if self.main_splitter.handle(2) is not None:
            self.main_splitter.handle(2).setToolTip("Drag horizontally to resize Columns panel")
        self.main_splitter.splitterMoved.connect(self._on_main_splitter_moved)

    def _display_col(self, col_name: str) -> str:
        fn = getattr(self._model, "display_column_name", None)
        return fn(col_name) if callable(fn) else col_name

    # ── Columns & Drop-Zone Management ───────────────────────────────────
    def _populate_columns(self) -> None:
        self.col_list.clear()
        cols = list(self._model.df.columns)
        self.lbl_cols_hdr.setText(f"{len(cols)} Columns")
        for c in cols:
            ctype = self._model.column_types.get(c, "Character")
            disp = self._display_col(c)
            it = QListWidgetItem(make_column_icon(ctype, size=13), disp)
            it.setData(Qt.ItemDataRole.UserRole, c)
            it.setToolTip(disp)
            self.col_list.addItem(it)

    def _filter_columns(self, text: str) -> None:
        q = text.strip().casefold()
        for i in range(self.col_list.count()):
            it = self.col_list.item(i)
            raw_col = str(it.data(Qt.ItemDataRole.UserRole) or "")
            match = (q in it.text().casefold()) or (q in raw_col.casefold())
            it.setHidden(bool(q) and not match)

    def _on_col_context_menu(self, pos: QPoint) -> None:
        it = self.col_list.itemAt(pos)
        if it is None:
            return
        col = it.data(Qt.ItemDataRole.UserRole) or it.text()
        menu = QMenu(self)
        for z in ZONE_NAMES:
            act = menu.addAction(f"Assign to {z}")
            act.triggered.connect(lambda _=False, zn=z, cn=col: self.assign_zone(zn, cn))
        menu.exec(self.col_list.viewport().mapToGlobal(pos))

    def _has_any_zone_var(self) -> bool:
        return any(self._zone_values.values()) or any(self._extra_zones.values())

    def _update_action_buttons(self) -> None:
        has_vars = self._has_any_zone_var()
        self.btn_recall.setVisible(not has_vars)
        self.btn_dialog.setVisible(not has_vars)
        self.btn_undo.setVisible(has_vars)
        self.btn_start_over.setVisible(has_vars)
        self.btn_undo.setEnabled(bool(self._undo_stack))
        self._sync_drop_zone_visibility()

    def _is_valid_column_name(self, col_name: str | None) -> bool:
        clean = str(col_name).strip() if col_name else ""
        return bool(clean and clean in self._model.df.columns)

    def _group_col_has_values(self, col_name: str | None) -> bool:
        if not self._is_valid_column_name(col_name):
            return False
        tbl = self._model.table
        if tbl.n_rows != len(self._model.df):
            self._model.sync_table_from_df()
            tbl = self._model.table
        if col_name not in tbl:
            return False
        _codes, lbls = tbl.get_codes(col_name)
        return bool(lbls)

    def _sync_drop_zone_visibility(self) -> None:
        """Mirror authentic JMP Graph Builder drop-zone visibility.

        - Unassigned drop zones ALWAYS remain visible in edit mode so assigning X never
          hides Y, Group X, Group Y, or Wrap.
        - Hide only the outer placeholder bar of an already-assigned X/Y/Group X/Group Y
          zone (and unassigned Wrap when Group X is rendered) once rendered on the plot
          canvas so populated charts stay compact like JMP.
        - In Done mode, hide empty drop zones and disable all drop/edit interactions.
        """
        if not hasattr(self, "_zone_widgets"):
            return
        x_assigned = bool(self._zone_values.get("X"))
        y_assigned = bool(self._zone_values.get("Y"))
        has_plot = x_assigned or y_assigned
        gx_rendered = has_plot and self._group_col_has_values(self._zone_values.get("Group X"))
        gy_rendered = has_plot and self._group_col_has_values(self._zone_values.get("Group Y"))
        wrap_assigned = bool(self._zone_values.get("Wrap"))

        for zn, zw in self._zone_widgets.items():
            zw.set_edit_enabled(not self._done_mode)
            if self._done_mode:
                zw.setVisible(zw.column_name() is not None and zn in ("Overlay", "Color", "Size", "Interval", "Page"))
            elif zn == "X":
                zw.setVisible(not x_assigned)
            elif zn == "Y":
                zw.setVisible(not y_assigned)
            elif zn == "Group X":
                zw.setVisible(not gx_rendered)
            elif zn == "Wrap":
                zw.setVisible(not (gx_rendered and not wrap_assigned))
            elif zn == "Group Y":
                zw.setVisible(not gy_rendered)
            else:
                zw.setVisible(True)
        if hasattr(self, "_bottom_x_stretch"):
            self._bottom_x_stretch.setVisible((not self._done_mode) and x_assigned)
        if hasattr(self, "_bottom_strip"):
            self._bottom_strip.setVisible(not self._done_mode)
        if hasattr(self, "_group_y_holder"):
            self._group_y_holder.setVisible((not self._done_mode) and (not gy_rendered))
        if hasattr(self, "canvas") and hasattr(self.canvas, "set_drop_enabled"):
            self.canvas.set_drop_enabled(not self._done_mode)
        if hasattr(self, "_center_host") and self._center_host.isVisible():
            lay = self._center_host.layout()
            if lay is not None:
                lay.activate()

    def _capture_element_props(self) -> dict[str, Any]:
        return {
            "summary_stat": self.cb_summary_stat.currentText(),
            "err_interval": self.cb_err_interval.currentText(),
            "line_row_order": self.chk_line_row_order.isChecked(),
            "line_connection": self.cb_line_connection.currentText(),
            "line_summary_stat": self.cb_line_summary_stat.currentText(),
            "line_stack": self.chk_line_stack.isChecked(),
            "line_fill": self.cb_line_fill.currentText(),
            "line_err_interval": self.cb_line_err_interval.currentText(),
            "interval_style": self.cb_interval_style.currentText(),
            "line_missing_factors": self.cb_line_missing_factors.currentText(),
            "line_missing_values": self.cb_line_missing_values.currentText(),
            "box_jitter": self.cb_box_jitter.currentText(),
            "box_outliers": self.chk_box_outliers.isChecked(),
            "box_type": self.cb_box_type.currentText(),
            "box_style": self.cb_box_style.currentText(),
            "box_5num": self.chk_box_5num.isChecked(),
            "box_width_prop": float(self.sp_box_width_prop.value()),
            "jitter": self.cb_jitter.currentText(),
            "jitter_limit": int(self.sl_jitter.value()),
            "caption_stat": self.cb_caption_stat.currentText(),
            "caption_xpos": self.cb_caption_xpos.currentText(),
            "caption_ypos": self.cb_caption_ypos.currentText(),
            "caption_per_factor": self.chk_caption_per_factor.isChecked(),
            "caption_fmt": self.cb_caption_fmt.currentText(),
            "caption_dec": int(self.sp_caption_dec.value()),
        }

    def _restore_element_props(self, props: dict[str, Any]) -> None:
        if not isinstance(props, dict):
            return
        widgets = (
            (self.cb_summary_stat, "summary_stat", "combo"),
            (self.cb_err_interval, "err_interval", "combo"),
            (self.chk_line_row_order, "line_row_order", "check"),
            (self.cb_line_connection, "line_connection", "combo"),
            (self.cb_line_summary_stat, "line_summary_stat", "combo"),
            (self.chk_line_stack, "line_stack", "check"),
            (self.cb_line_fill, "line_fill", "combo"),
            (self.cb_line_err_interval, "line_err_interval", "combo"),
            (self.cb_interval_style, "interval_style", "combo"),
            (self.cb_line_missing_factors, "line_missing_factors", "combo"),
            (self.cb_line_missing_values, "line_missing_values", "combo"),
            (self.cb_box_jitter, "box_jitter", "combo"),
            (self.chk_box_outliers, "box_outliers", "check"),
            (self.cb_box_type, "box_type", "combo"),
            (self.cb_box_style, "box_style", "combo"),
            (self.chk_box_5num, "box_5num", "check"),
            (self.sp_box_width_prop, "box_width_prop", "val"),
            (self.cb_jitter, "jitter", "combo"),
            (self.sl_jitter, "jitter_limit", "val"),
            (self.cb_caption_stat, "caption_stat", "combo"),
            (self.cb_caption_xpos, "caption_xpos", "combo"),
            (self.cb_caption_ypos, "caption_ypos", "combo"),
            (self.chk_caption_per_factor, "caption_per_factor", "check"),
            (self.cb_caption_fmt, "caption_fmt", "combo"),
            (self.sp_caption_dec, "caption_dec", "val"),
        )
        for w, key, kind in widgets:
            if key not in props:
                continue
            w.blockSignals(True)
            try:
                if kind == "combo":
                    w.setCurrentText(str(props[key]))
                elif kind == "check":
                    w.setChecked(bool(props[key]))
                else:
                    w.setValue(props[key])
            finally:
                w.blockSignals(False)

    def _capture_state(self) -> dict[str, Any]:
        return {
            "zone_values": copy.deepcopy(self._zone_values),
            "extra_zones": copy.deepcopy(self._extra_zones),
            "active_elements": list(self._active_elements),
            "element_props": copy.deepcopy(self._capture_element_props()),
            "_y_axis_settings": copy.deepcopy(self._y_axis_settings),
            "_x_axis_settings": copy.deepcopy(self._x_axis_settings),
            "_specs_seeded": bool(self._specs_seeded),
            "_custom_title": self._custom_title,
            "_custom_xlabel": self._custom_xlabel,
            "_custom_ylabel": self._custom_ylabel,
            "_custom_color_overrides": copy.deepcopy(self._custom_color_overrides),
            "_preset_name": str(getattr(self, "_preset_name", "")),
        }

    def _restore_state(self, snap: dict[str, Any]) -> None:
        self._in_undo_redo = True
        try:
            for zn, cn in snap.get("zone_values", {}).items():
                self._set_zone_internal(zn, cn)
            for zn, cn in snap.get("extra_zones", {}).items():
                self._set_zone_internal(zn, cn)
            elems = snap.get("active_elements", ["Points"])
            self._active_elements = [e for e in elems if e in ALL_SUPPORTED_ELEMENTS] or ["Points"]
            for ename, btn in self._elem_buttons.items():
                btn.blockSignals(True)
                btn.setChecked(ename in self._active_elements)
                btn.blockSignals(False)
            self._restore_element_props(snap.get("element_props", {}))
            if "_y_axis_settings" in snap:
                self._y_axis_settings = copy.deepcopy(snap["_y_axis_settings"])
            if "_x_axis_settings" in snap:
                self._x_axis_settings = copy.deepcopy(snap["_x_axis_settings"])
            self._specs_seeded = bool(snap.get("_specs_seeded", False))
            self._custom_title = snap.get("_custom_title")
            self._custom_xlabel = snap.get("_custom_xlabel")
            self._custom_ylabel = snap.get("_custom_ylabel")
            self._custom_color_overrides = copy.deepcopy(snap.get("_custom_color_overrides", {}))
            self._preset_name = str(snap.get("_preset_name", ""))
            self._rebuild_property_cards()
            self._update_action_buttons()
            # Intentionally do NOT unconditionally call _seed_specs_into_y_axis() when already seeded
            self.render_graph()
        finally:
            self._in_undo_redo = False
            self._last_saved_state = self._capture_state()

    def _push_undo_state(self) -> None:
        if self._in_undo_redo:
            return
        snap = self._capture_state()
        if not self._undo_stack or self._undo_stack[-1] != snap:
            self._undo_stack.append(snap)
            if len(self._undo_stack) > 50:
                self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._last_saved_state = copy.deepcopy(snap)

    def _on_jitter_slider_pressed(self) -> None:
        if self._in_undo_redo:
            return
        self._jitter_dragging = True
        self._jitter_pre_drag_state = self._capture_state()

    def _on_jitter_value_changed(self, *_args) -> None:
        if self._in_undo_redo:
            return
        if getattr(self, "_jitter_dragging", False):
            # Re-render live during drag without pushing per-tick undo snapshots
            self.render_graph()
            return
        self._on_prop_mutated()

    def _on_jitter_slider_released(self) -> None:
        if self._in_undo_redo:
            self._jitter_dragging = False
            self._jitter_pre_drag_state = None
            return
        pre = getattr(self, "_jitter_pre_drag_state", None)
        self._jitter_dragging = False
        self._jitter_pre_drag_state = None
        cur_snap = self._capture_state()
        if pre is not None and pre != cur_snap:
            if not self._undo_stack or self._undo_stack[-1] != pre:
                self._undo_stack.append(copy.deepcopy(pre))
                if len(self._undo_stack) > 50:
                    self._undo_stack.pop(0)
            self._redo_stack.clear()
            self._update_action_buttons()
        self._last_saved_state = cur_snap

    def _on_prop_mutated(self, *_args) -> None:
        if self._in_undo_redo:
            return
        cur_snap = self._capture_state()
        prev_snap = getattr(self, "_last_saved_state", None)
        if prev_snap is not None and prev_snap != cur_snap:
            if not self._undo_stack or self._undo_stack[-1] != prev_snap:
                self._undo_stack.append(copy.deepcopy(prev_snap))
                if len(self._undo_stack) > 50:
                    self._undo_stack.pop(0)
            self._redo_stack.clear()
            self._update_action_buttons()
        self._last_saved_state = cur_snap
        self.render_graph()

    def _on_shortcut_undo(self) -> None:
        w = QApplication.focusWidget()
        if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)):
            if hasattr(w, "isUndoAvailable") and w.isUndoAvailable():
                w.undo()
                return
        elif isinstance(w, QAbstractSpinBox):
            le = w.findChild(QLineEdit)
            if le is not None and le.isUndoAvailable():
                le.undo()
                return
        self.undo()

    def _on_shortcut_redo(self) -> None:
        w = QApplication.focusWidget()
        if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit)):
            if hasattr(w, "isRedoAvailable") and w.isRedoAvailable():
                w.redo()
                return
        elif isinstance(w, QAbstractSpinBox):
            le = w.findChild(QLineEdit)
            if le is not None and le.isRedoAvailable():
                le.redo()
                return
        self.redo()

    def _rebuild_property_cards(self) -> None:
        # Detach shared form widgets before clearing cards so they stay alive
        for w in (
            self.lbl_props_hdr,
            self.cb_summary_stat,
            self.cb_err_interval,
            self.chk_line_row_order,
            self.cb_line_connection,
            self.cb_line_summary_stat,
            self.chk_line_stack,
            self.cb_line_fill,
            self.cb_line_err_interval,
            self.cb_interval_style,
            self.cb_line_missing_factors,
            self.cb_line_missing_values,
            self.cb_box_jitter,
            self.chk_box_outliers,
            self.cb_box_type,
            self.cb_box_style,
            self.chk_box_5num,
            self.sp_box_width_prop,
            self.cb_jitter,
            self.sl_jitter,
            self.cb_caption_stat,
            self.cb_caption_xpos,
            self.cb_caption_ypos,
            self.chk_caption_per_factor,
            self.cb_caption_fmt,
            self.sp_caption_dec,
        ):
            w.setParent(None)
        while self._props_layout.count():
            item = self._props_layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()

        is_dark = get_current_theme() == "dark"
        hdr_bg = "#1e293b" if is_dark else "#e7e7e4"
        hdr_bd = "#334155" if is_dark else "#cececa"
        hdr_fg = "#f1f5f9" if is_dark else "#111111"
        info_fg = "#cbd5e1" if is_dark else "#4b5563"
        lbl_fg = "#e2e8f0" if is_dark else "#1d1d1b"

        def _make_prop_lbl(txt: str) -> QLabel:
            lb = QLabel(txt)
            lb.setStyleSheet(f"font-size: 10.5px; color: {lbl_fg}; border: none; background: transparent;")
            return lb

        elems = self._active_elements or ["Points"]
        last_title = "Caption Box" if elems[-1] == "Caption Box (Per Factor)" else elems[-1]
        self.lbl_props_hdr.setText(f"▾ {last_title}")
        for idx, ename in enumerate(elems):
            card = QFrame()
            card.setStyleSheet("QFrame { background-color: transparent; border: none; }")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(0, 0, 0, 0)
            cl.setSpacing(3)
            disp_name = "Caption Box" if ename == "Caption Box (Per Factor)" else ename

            hdr_bar = QFrame()
            hdr_bar.setFixedHeight(21)
            hdr_bar.setStyleSheet(
                f"QFrame {{ background-color: {hdr_bg}; border-top: 1px solid {hdr_bd}; border-bottom: 1px solid {hdr_bd}; }}"
            )
            hb_lay = QHBoxLayout(hdr_bar)
            hb_lay.setContentsMargins(4, 0, 4, 0)
            hb_lay.setSpacing(3)
            lbl_rt = QLabel()
            lbl_rt.setPixmap(make_red_triangle_icon(9).pixmap(9, 9))
            lbl_rt.setStyleSheet("border: none; background: transparent;")
            hdr = self.lbl_props_hdr if idx == len(elems) - 1 else QLabel(f"▾ {disp_name}")
            hdr.setStyleSheet(f"font-weight: 700; font-size: 11.5px; border: none; background: transparent; color: {hdr_fg};")
            hb_lay.addWidget(hdr)
            hb_lay.addWidget(lbl_rt)
            hb_lay.addStretch(1)
            cl.addWidget(hdr_bar)

            form = QFormLayout()
            form.setContentsMargins(4, 1, 2, 2)
            form.setHorizontalSpacing(4)
            form.setVerticalSpacing(2)
            form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            if ename == "Points":
                form.addRow(_make_prop_lbl("Summary Statistic"), self.cb_summary_stat)
                form.addRow(_make_prop_lbl("Error Interval"), self.cb_err_interval)
                form.addRow(_make_prop_lbl("Jitter"), self.cb_jitter)
                form.addRow(_make_prop_lbl("Jitter Limit"), self.sl_jitter)
            elif ename == "Line":
                form.addRow(_make_prop_lbl("Row order"), self.chk_line_row_order)
                form.addRow(_make_prop_lbl("Connection"), self.cb_line_connection)
                form.addRow(_make_prop_lbl("Summary Statistic"), self.cb_line_summary_stat)
                form.addRow(_make_prop_lbl("Stack"), self.chk_line_stack)
                form.addRow(_make_prop_lbl("Fill"), self.cb_line_fill)
                form.addRow(_make_prop_lbl("Error Interval"), self.cb_line_err_interval)
                form.addRow(_make_prop_lbl("Interval Style"), self.cb_interval_style)
                form.addRow(_make_prop_lbl("Missing Factors"), self.cb_line_missing_factors)
                form.addRow(_make_prop_lbl("Missing Values"), self.cb_line_missing_values)
                lbl_vars_l = QLabel("▸")
                lbl_vars_l.setStyleSheet("font-size: 10px; color: #5f6368; border: none; background: transparent;")
                form.addRow(_make_prop_lbl("Variables"), lbl_vars_l)
            elif ename == "Box Plot":
                form.addRow(_make_prop_lbl("Jitter"), self.cb_box_jitter)
                form.addRow(_make_prop_lbl("Outliers"), self.chk_box_outliers)
                form.addRow(_make_prop_lbl("Box Type"), self.cb_box_type)
                form.addRow(_make_prop_lbl("Box Style"), self.cb_box_style)
                form.addRow(_make_prop_lbl("5 Number Summary"), self.chk_box_5num)
                form.addRow(_make_prop_lbl("Width Proportion"), self.sp_box_width_prop)
                lbl_vars_b = QLabel("▸")
                lbl_vars_b.setStyleSheet("font-size: 10px; color: #5f6368; border: none; background: transparent;")
                form.addRow(_make_prop_lbl("Variables"), lbl_vars_b)
            elif ename == "Caption Box (Per Factor)":
                form.addRow(_make_prop_lbl("Summary Statistic"), self.cb_caption_stat)
                form.addRow(_make_prop_lbl("X Position"), self.cb_caption_xpos)
                form.addRow(_make_prop_lbl("Y Position"), self.cb_caption_ypos)
                form.addRow(_make_prop_lbl(""), self.chk_caption_per_factor)
                form.addRow(_make_prop_lbl("Number Format"), self.cb_caption_fmt)
                form.addRow(_make_prop_lbl("Decimals"), self.sp_caption_dec)
            else:
                lbl_info = QLabel("Active")
                lbl_info.setStyleSheet(f"border: none; color: {info_fg}; font-size: 11px;")
                form.addRow(_make_prop_lbl("Status"), lbl_info)
            cl.addLayout(form)
            self._props_layout.addWidget(card)
        self._props_layout.addStretch(1)

    def _on_zone_dropped(self, target_zone: str, col_name: str, src_zone: str) -> None:
        clean = str(col_name).strip() if col_name else ""
        if not self._is_valid_column_name(clean):
            return
        cur_val = self._zone_values.get(target_zone) if target_zone in self._zone_values else self._extra_zones.get(target_zone)
        if src_zone == target_zone and cur_val == clean:
            return
        self._push_undo_state()
        if src_zone and src_zone != target_zone:
            self._set_zone_internal(src_zone, None)
        self._set_zone_internal(target_zone, clean)
        if target_zone == "Y":
            self._seed_specs_into_y_axis()
        self._update_action_buttons()
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def _on_zone_removed(self, zone_name: str) -> None:
        cur_val = self._zone_values.get(zone_name) if zone_name in self._zone_values else self._extra_zones.get(zone_name)
        if cur_val is None:
            return
        self._push_undo_state()
        self._set_zone_internal(zone_name, None)
        self._update_action_buttons()
        self.render_graph()

    def _set_zone_internal(self, zone_name: str, col_name: str | None) -> None:
        clean = str(col_name).strip() if col_name else None
        if clean and clean not in self._model.df.columns:
            clean = None
        if zone_name in self._zone_values:
            self._zone_values[zone_name] = clean
        elif zone_name in self._extra_zones:
            self._extra_zones[zone_name] = clean
        if zone_name in self._zone_widgets:
            self._zone_widgets[zone_name].set_column(clean, self._display_col(clean) if clean else None)

    def assign_zone(self, zone_name: str, col_name: str | None) -> None:
        self._push_undo_state()
        self._set_zone_internal(zone_name, col_name)
        if zone_name == "Y":
            self._seed_specs_into_y_axis()
        self._update_action_buttons()
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def set_zones(self, mapping: dict[str, str | None] | None = None, /, **kwargs: str | None) -> None:
        self._push_undo_state()
        combined = dict(mapping or {})
        combined.update(kwargs)
        for zn, cn in combined.items():
            self._set_zone_internal(zn, cn)
        self._seed_specs_into_y_axis()
        self._update_action_buttons()
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def get_zones(self) -> dict[str, str | None]:
        return dict(self._zone_values)

    def clear_zones(self) -> None:
        self._push_undo_state()
        for zn in list(self._zone_values) + list(self._extra_zones):
            self._set_zone_internal(zn, None)
        self._update_action_buttons()
        self.render_graph()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        cur = self._capture_state()
        snap = self._undo_stack.pop()
        self._redo_stack.append(cur)
        if len(self._redo_stack) > 50:
            self._redo_stack.pop(0)
        self._restore_state(snap)

    def redo(self) -> None:
        if not self._redo_stack:
            return
        cur = self._capture_state()
        snap = self._redo_stack.pop()
        self._undo_stack.append(cur)
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)
        self._restore_state(snap)

    def start_over(self) -> None:
        if self._has_any_zone_var():
            self._push_undo_state()
        self._in_undo_redo = True
        try:
            for zn in list(self._zone_values) + list(self._extra_zones):
                self._set_zone_internal(zn, None)
            self._active_elements = ["Points"]
            for ename, btn in self._elem_buttons.items():
                btn.blockSignals(True)
                btn.setChecked(ename == "Points")
                btn.blockSignals(False)
            self._custom_title = None
            self._custom_xlabel = None
            self._custom_ylabel = None
            self._custom_color_overrides = {}
            self._preset_name = ""
            self._rebuild_property_cards()
            self._update_action_buttons()
            self.render_graph()
        finally:
            self._in_undo_redo = False
            self._last_saved_state = self._capture_state()

    def _on_element_toggled(self, name: str) -> None:
        self._push_undo_state()
        checked = self._elem_buttons[name].isChecked()
        if checked and name not in self._active_elements:
            self._active_elements.append(name)
        elif not checked and name in self._active_elements:
            self._active_elements.remove(name)
        self._rebuild_property_cards()
        self._update_action_buttons()
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self.render_graph()
        else:
            self._render_debouncer.trigger(self.render_graph)

    def set_active_elements(self, elements: Iterable[str]) -> None:
        self._push_undo_state()
        chosen = [e for e in elements if e in ALL_SUPPORTED_ELEMENTS]
        self._active_elements = chosen
        for ename, btn in self._elem_buttons.items():
            btn.blockSignals(True)
            btn.setChecked(ename in self._active_elements)
            btn.blockSignals(False)
        self._rebuild_property_cards()
        self._update_action_buttons()
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def get_active_elements(self) -> list[str]:
        return list(self._active_elements)

    def _apply_main_splitter_sizes(self) -> None:
        """Apply consistent within-budget sizes to [LocalFilter, LeftPanel, CenterHost]."""
        total_w = self.main_splitter.width()
        if total_w <= 0:
            total_w = max(self.width(), 1260)
        hw = self.main_splitter.handleWidth()
        filt_vis = bool(self._local_filter_panel is not None and self._local_filter_panel.isVisible())
        left_vis = bool(self.left_panel.isVisible())
        n_handles = (1 if filt_vis else 0) + (1 if left_vis else 0)
        min_center = max(320, int(self._center_host.minimumSizeHint().width()))
        budget = max(0, total_w - n_handles * hw - min_center)

        if filt_vis:
            filt_min = max(180, int(self._local_filter_panel.minimumWidth()))
            want_filt = max(filt_min, int(self._saved_filter_panel_width))
        else:
            filt_min = 0
            want_filt = 0

        if left_vis:
            left_min = max(150, int(self.left_panel.minimumWidth()))
            want_left = max(left_min, int(self._saved_left_panel_width))
        else:
            left_min = 0
            want_left = 0

        if filt_vis and left_vis:
            want_left = max(left_min, min(want_left, budget - want_filt))
            if want_filt + want_left > budget:
                want_filt = max(filt_min, budget - want_left)
        elif left_vis:
            want_left = max(left_min, min(want_left, budget))
        elif filt_vis:
            want_filt = max(filt_min, min(want_filt, budget))

        center_w = max(min_center, total_w - n_handles * hw - want_filt - want_left)
        self._expected_splitter_sizes = (int(want_filt), int(want_left))
        self.main_splitter.setSizes([want_filt, want_left, center_w])
        cur_sizes = self.main_splitter.sizes()
        if len(cur_sizes) >= 2:
            self._expected_splitter_sizes = (int(cur_sizes[0]), int(cur_sizes[1]))
        self._last_splitter_total_width = int(self.main_splitter.width() or total_w)
        if self.isVisible():
            cw = self.centralWidget()
            if cw is not None and cw.layout() is not None:
                cw.layout().activate()
            if self._center_host.layout() is not None:
                self._center_host.layout().activate()

    def set_done_mode(self, done: bool) -> None:
        if (
            bool(done)
            and self.left_panel.isVisible()
            and self.left_panel.width() >= self.left_panel.minimumWidth()
            and self._last_splitter_total_width == 0
        ):
            self._saved_left_panel_width = int(self.left_panel.width())
        self._done_mode = bool(done)
        self.left_panel.setVisible(not self._done_mode)
        self._apply_main_splitter_sizes()
        self._sync_drop_zone_visibility()
        self.btn_done.setChecked(self._done_mode)
        if self.isVisible() and (self._zone_values.get("X") or self._zone_values.get("Y")):
            self.render_graph()

    def _recall_defaults(self) -> None:
        self._push_undo_state()
        num_cols = self._model.numeric_columns()
        char_cols = self._model.character_columns()
        y_col = "Data" if "Data" in num_cols else (num_cols[0] if num_cols else None)
        x_col = "Label" if "Label" in char_cols else (char_cols[0] if char_cols else None)
        ov_col = self._model.sn_column if self._model.sn_column in self._model.df.columns else None
        self._in_undo_redo = True
        try:
            for zn, cn in {"X": x_col, "Y": y_col, "Overlay": ov_col}.items():
                self._set_zone_internal(zn, cn)
            self._seed_specs_into_y_axis()
            target_elem = "Line" if ov_col else "Points"
            self._active_elements = [target_elem]
            for ename, btn in self._elem_buttons.items():
                btn.blockSignals(True)
                btn.setChecked(ename == target_elem)
                btn.blockSignals(False)
            self._rebuild_property_cards()
            self._update_action_buttons()
            self.render_graph()
        finally:
            self._in_undo_redo = False
            self._last_saved_state = self._capture_state()

    def _set_tool_mode(self, mode: str) -> None:
        alias = {"select": "Arrow", "brush": "Brush"}
        norm = alias.get(mode, mode)
        if norm not in _TOOL_MODE_NAMES:
            norm = "Arrow"
        self._tool_mode = norm
        for tname in _TOOL_MODE_NAMES:
            btn = self._toolbar_buttons.get(tname)
            if btn is not None:
                btn.setChecked(tname == norm)
        for rs in getattr(self, "_rect_selectors", ()):
            rs.set_active(norm in ("Brush", "Selection", "Magnifier"))
        if not getattr(self, "_rect_selectors", None) and self._rect_selector is not None:
            self._rect_selector.set_active(norm in ("Brush", "Selection", "Magnifier"))

        cursor = make_tool_cursor(norm)
        self.canvas.setCursor(cursor)
        app = QApplication.instance()
        if norm == "Help":
            self.setCursor(cursor)
            if app is not None and not self._help_filter_installed:
                app.installEventFilter(self)
                self._help_filter_installed = True
        else:
            self.unsetCursor()
            if app is not None and self._help_filter_installed:
                app.removeEventFilter(self)
                self._help_filter_installed = False

    def _contextual_help_for(self, widget: QWidget | None) -> str:
        w = widget
        while w is not None:
            if w is self.canvas:
                return (
                    "Graph Builder Canvas: Drag variables into X, Y, Group X, Group Y, Overlay, or Color drop zones. "
                    "Drag axis ends to zoom, drag axis middle to pan, or double-click an axis for Axis Settings."
                )
            if isinstance(w, _DropZoneWidget):
                return f"Drop Zone ({w.zone_name}): Drag a column here to assign it, or drag out / right-click to remove."
            if w is self.col_list or w is self.col_search:
                return "Columns List: Drag columns into Graph Builder drop zones, or right-click to assign directly."
            if w is self.legend_panel:
                return "Legend: Click an entry (e.g. Fail, Pass) to select/highlight matching rows. Ctrl/Cmd+click to multi-select."
            if w is self._props_container:
                return "Element Properties: Adjust summary statistics, error intervals, jitter, or caption box formatting."
            if w is self.btn_reset_view:
                return "Reset View: Restore initial axis limits, zoom, pan, and clear row selection."
            if w is self:
                break
            w = w.parentWidget()
        return "Graph Builder: Select a tool from the top-right toolbar or drag columns into drop zones to build plots."

    def set_custom_title(self, text: str | None) -> None:
        self._push_undo_state()
        val = (text or "").strip()
        self._custom_title = val if val else None
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def set_custom_xlabel(self, text: str | None) -> None:
        self._push_undo_state()
        val = (text or "").strip()
        self._custom_xlabel = val if val else None
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def set_custom_ylabel(self, text: str | None) -> None:
        self._push_undo_state()
        val = (text or "").strip()
        self._custom_ylabel = val if val else None
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def _prompt_rename_title(self) -> None:
        cur = self._custom_title if self._custom_title is not None else self.lbl_graph_title.text()
        text, ok = QInputDialog.getText(self, "Rename Chart Title", "Chart Title:", text=cur)
        if ok:
            self.set_custom_title(text)

    def _prompt_rename_xlabel(self) -> None:
        cur = self._custom_xlabel if self._custom_xlabel is not None else (self._zone_values.get("X") or "")
        text, ok = QInputDialog.getText(self, "Rename X Axis", "X Axis Label:", text=cur)
        if ok:
            self.set_custom_xlabel(text)

    def _prompt_rename_ylabel(self) -> None:
        cur = self._custom_ylabel if self._custom_ylabel is not None else (self._zone_values.get("Y") or "")
        text, ok = QInputDialog.getText(self, "Rename Y Axis", "Y Axis Label:", text=cur)
        if ok:
            self.set_custom_ylabel(text)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.lbl_graph_title and event.type() == QEvent.Type.MouseButtonDblClick:
            self._prompt_rename_title()
            return True
        if (
            self._tool_mode == "Help"
            and event.type() == QEvent.Type.MouseButtonPress
            and isinstance(watched, QWidget)
            and (watched is self or self.isAncestorOf(watched))
        ):
            # Allow clicking toolbar mode buttons to switch out of Help mode
            for btn in self._toolbar_buttons.values():
                if watched is btn or btn.isAncestorOf(watched):
                    return False
            if watched is self.btn_reset_view:
                return False
            if watched is self.canvas:
                return False
            help_text = self._contextual_help_for(watched)
            QToolTip.showText(QCursor.pos(), help_text, watched)
            self.statusBar().showMessage(help_text, 6000)
            return True
        return super().eventFilter(watched, event)

    def reset_view(self) -> None:
        self._push_undo_state()
        self._y_axis_settings.minimum = None
        self._y_axis_settings.maximum = None
        self._y_axis_settings.increment = None
        self._y_axis_settings.reverse_order = False
        self._y_axis_settings.scale_type = "Linear"
        self._x_axis_settings.minimum = None
        self._x_axis_settings.maximum = None
        self._x_axis_settings.increment = None
        self._x_axis_settings.reverse_order = False
        self._x_axis_settings.scale_type = "Linear"
        self._specs_seeded = False
        self._custom_title: str | None = None
        self._custom_xlabel: str | None = None
        self._custom_ylabel: str | None = None
        self._seed_specs_into_y_axis()
        self._syncing_selection = True
        self._model.set_selected_rows(set())
        self._syncing_selection = False
        self._last_saved_state = self._capture_state()
        self.render_graph()

    def _on_show_data_table(self) -> None:
        win = getattr(self, "_source_table_window", None)
        if win is not None:
            win.show()
            win.raise_()
            win.activateWindow()
            return
        from jmp_data_table import JMPDataTableWindow
        win = JMPDataTableWindow(self._model, lang=self._lang, parent=None)
        self._source_table_window = win
        win.show()
        win.raise_()
        win.activateWindow()

    def _on_toggle_local_filter(self, checked: bool) -> None:
        if self._local_filter_panel is not None:
            if not bool(checked) and self._local_filter_panel.isVisible():
                cur_sizes = self.main_splitter.sizes()
                if cur_sizes and cur_sizes[0] >= self._local_filter_panel.minimumWidth():
                    self._saved_filter_panel_width = int(cur_sizes[0])
            self._local_filter_panel.setVisible(bool(checked))
            self._apply_main_splitter_sizes()
        self.render_graph()

    # ── Spec Limits & Y Axis Settings Dialog ─────────────────────────────
    def _seed_specs_into_y_axis(self) -> None:
        if self._specs_seeded and self._y_axis_settings.ref_lines:
            return
        y_col = self._zone_values.get("Y")
        if not y_col:
            return
        refs: list[ReferenceLineSpec] = []
        if y_col in self._model.specs_by_col:
            sp = self._model.specs_by_col[y_col]
            if sp.get("USL") is not None:
                refs.append(ReferenceLineSpec(value=float(sp["USL"]), label=f"USL ({sp['USL']:g})", line_color="#c84b59", line_style="dashed"))
            if sp.get("Target") is not None:
                refs.append(ReferenceLineSpec(value=float(sp["Target"]), label=f"Nominal ({sp['Target']:g})", line_color="#2f8f5b", line_style="dashdot"))
            if sp.get("LSL") is not None:
                refs.append(ReferenceLineSpec(value=float(sp["LSL"]), label=f"LSL ({sp['LSL']:g})", line_color="#c84b59", line_style="dashed"))
        elif len(self._model.specs_by_col) == 1:
            sp = next(iter(self._model.specs_by_col.values()))
            if sp.get("USL") is not None:
                refs.append(ReferenceLineSpec(value=float(sp["USL"]), label=f"USL ({sp['USL']:g})", line_color="#c84b59", line_style="dashed"))
            if sp.get("LSL") is not None:
                refs.append(ReferenceLineSpec(value=float(sp["LSL"]), label=f"LSL ({sp['LSL']:g})", line_color="#c84b59", line_style="dashed"))
        if refs:
            self._y_axis_settings.ref_lines = refs
            self._specs_seeded = True

    def open_y_axis_settings(self) -> None:
        y_col = self._zone_values.get("Y")
        dmin, dmax = -0.35, 0.10
        if y_col and y_col in self._model.df.columns:
            vals = pd.to_numeric(self._model.df[y_col], errors="coerce").dropna()
            if not vals.empty:
                dmin, dmax = float(vals.min()), float(vals.max())
        dlg = JMPAxisSettingsDialog(
            self._y_axis_settings,
            axis_title=f"{y_col or 'Y'} Axis Settings",
            default_min=dmin,
            default_max=dmax,
            parent=self,
        )
        if dlg.exec():
            self._push_undo_state()
            self._y_axis_settings = dlg.get_settings()
            self._specs_seeded = True
            self._last_saved_state = self._capture_state()
            self.render_graph()

    def _current_x_categories(self, df: pd.DataFrame | None = None) -> list[str]:
        x_col = self._zone_values.get("X")
        if not x_col or self._model.column_types.get(x_col) == "Numeric":
            return []
        tbl = self._model.table
        has_filter = self._local_filter_panel is not None and self._local_filter_panel.has_active_filters()
        vis_all = bool(self._model.row_state.visible_mask().all())
        if df is None and not has_filter and vis_all and x_col in tbl:
            _codes, labels = tbl.get_codes(x_col)
            cats = list(labels)
        else:
            if df is not None:
                src_df = df
            elif vis_all:
                src_df = self._model.df
            else:
                src_df = self._model.df.iloc[np.flatnonzero(self._model.row_state.visible_mask())]
            if df is None and has_filter and self._local_filter_panel is not None:
                src_df = src_df.loc[self._local_filter_panel.compute_mask(src_df)]
            if x_col not in src_df.columns:
                return []
            if isinstance(src_df[x_col].dtype, pd.CategoricalDtype):
                cats = [str(c) for c in src_df[x_col].cat.categories]
            else:
                cats = list(dict.fromkeys(src_df[x_col].astype(str).tolist()))
        if self._x_axis_settings.value_order:
            ordered = [v for v in self._x_axis_settings.value_order if v in cats]
            seen = set(ordered)
            cats = ordered + [v for v in cats if v not in seen]
        return cats

    def open_x_axis_settings(self) -> None:
        x_col = self._zone_values.get("X")
        dmin, dmax = 0.0, 10.0
        if x_col and x_col in self._model.df.columns and self._model.column_types.get(x_col) == "Numeric":
            vals = pd.to_numeric(self._model.df[x_col], errors="coerce").dropna()
            if not vals.empty:
                dmin, dmax = float(vals.min()), float(vals.max())
        x_cats = self._current_x_categories()
        dlg = JMPXAxisSettingsDialog(
            self._x_axis_settings,
            categories=x_cats or None,
            axis_title=f"{x_col or 'X'} Axis Settings",
            default_min=dmin,
            default_max=dmax,
            parent=self,
        )
        if dlg.exec():
            self._push_undo_state()
            self._x_axis_settings = dlg.get_settings()
            self._last_saved_state = self._capture_state()
            self.render_graph()

    def _on_toggle_theme(self) -> None:
        nxt = "dark" if get_current_theme() == "light" else "light"
        set_app_theme(nxt, QApplication.instance())

    def _apply_gb_theme(self, theme: str) -> None:
        is_dark = theme == "dark"
        if hasattr(self, "btn_theme"):
            self.btn_theme.setText("☀ Light" if is_dark else "☾ Dark")
        if is_dark:
            self.setStyleSheet(
                """
                QMainWindow { background-color: #0f172a; color: #f1f5f9; }
                QWidget { font-size: 11.5px; color: #f1f5f9; }
                QToolBar, QFrame#jmpTopStrip, QFrame#jmpGbTitleBar, QFrame#jmpSubBar { background-color: #1e293b; border-bottom: 1px solid #334155; }
                QWidget#jmpCenterHost, QWidget#jmpLeftPanel, QWidget#jmpPropsContainer, QScrollArea#jmpPropsScroll { background-color: #0f172a; border: none; }
                QSplitter::handle:horizontal { background-color: #1e293b; border-left: 1px solid #334155; }
                QSplitter::handle:horizontal:hover { background-color: #2563eb; border-left: 1px solid #60a5fa; }
                QSplitter::handle:vertical { background-color: #1e293b; border-top: 1px solid #334155; }
                QSplitter::handle:vertical:hover { background-color: #2563eb; border-top: 1px solid #60a5fa; }
                QListWidget#jmpColList::item { height: 17px; padding: 0px 3px; }
                QToolButton { background-color: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 3px; padding: 2px 6px; }
                QToolButton:hover { background-color: #475569; }
                QToolButton.jmpElemBtn { background-color: #334155; border: 1px solid #475569; border-radius: 3px; padding: 1px; min-width: 26px; min-height: 26px; color: #f8fafc; }
                QToolButton.jmpElemBtn:checked { background-color: #1d4ed8; border: 1.5px solid #60a5fa; color: #ffffff; }
                QToolButton.jmpElemBtn:hover { background-color: #475569; }
                QListWidget, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background-color: #1e293b; color: #f1f5f9; border: 1px solid #334155; }
                QPushButton { background-color: #334155; color: #f8fafc; border: 1px solid #475569; border-radius: 4px; padding: 2px 8px; }
                QPushButton:hover { background-color: #475569; }
                """
            )
            if hasattr(self, "lbl_graph_title"):
                self.lbl_graph_title.setStyleSheet("font-weight: 700; font-size: 14px; color: #f1f5f9;")
            if hasattr(self, "lbl_cols_hdr"):
                self.lbl_cols_hdr.setStyleSheet("font-weight: 600; font-size: 12px; color: #f1f5f9;")
            if hasattr(self, "_lbl_gb_banner"):
                self._lbl_gb_banner.setStyleSheet("font-weight: 700; font-size: 14px; color: #f1f5f9; background: transparent; border: none;")
        else:
            chevron_url = ensure_combobox_chevron_path()
            check_url = ensure_checkbox_check_path()
            self.setStyleSheet(
                """
                QMainWindow { background-color: #f6f6f4; color: #111111; }
                QWidget { font-size: 11.5px; color: #111111; }
                QFrame#jmpTopStrip { background-color: #f3f5f8; border-bottom: 1px solid #d2d4d8; }
                QFrame#jmpGbTitleBar { background-color: #eaebe6; border-bottom: 1px solid #c8c8c4; }
                QFrame#jmpSubBar { background-color: #f6f6f4; border: none; }
                QWidget#jmpCenterHost, QWidget#jmpLeftPanel, QWidget#jmpPropsContainer, QScrollArea#jmpPropsScroll { background-color: #f6f6f4; border: none; }
                QSplitter::handle:horizontal {
                    background-color: #e4e4df;
                    border-left: 1px solid #cfcfc9;
                    border-right: 1px solid #efefeb;
                }
                QSplitter::handle:horizontal:hover {
                    background-color: #b8cce8;
                    border-left: 1px solid #6f97cc;
                    border-right: 1px solid #6f97cc;
                }
                QSplitter::handle:vertical {
                    background-color: #e4e4df;
                    border-top: 1px solid #cfcfc9;
                    border-bottom: 1px solid #efefeb;
                }
                QSplitter::handle:vertical:hover {
                    background-color: #b8cce8;
                    border-top: 1px solid #6f97cc;
                    border-bottom: 1px solid #6f97cc;
                }
                QPushButton.jmpPillBtn {
                    background-color: #ffffff; border: 1px solid #c4c4c0; border-radius: 5px;
                    padding: 1px 10px; font-size: 12px; color: #111111;
                }
                QPushButton.jmpPillBtn:hover { background-color: #f0f0ec; }
                QPushButton.jmpPillBtn:checked { background-color: #dbeafe; border: 1px solid #6b93c9; }
                QToolButton {
                    background-color: transparent; border: 1px solid transparent; border-radius: 3px;
                    padding: 2px 5px; font-size: 11px; color: #374151;
                }
                QToolButton:hover { background-color: #e6e8ec; border: 1px solid #c8ccd2; }
                QToolButton.jmpElemBtn {
                    background-color: transparent; border: 1px solid transparent; border-radius: 2px;
                    padding: 1px; min-width: 26px; min-height: 26px;
                }
                QToolButton.jmpElemBtn:checked { background-color: #b8cce8; border: 1px solid #5a82b8; }
                QToolButton.jmpElemBtn:hover { background-color: #dfe8f6; border: 1px solid #9ab4d6; }
                QLineEdit#jmpColSearch {
                    background-color: #ffffff; border: 1px solid #c6c6c2; border-radius: 4px;
                    padding: 1px 6px; font-size: 11.5px; color: #111111;
                }
                QLineEdit#jmpColSearch:focus { border: 1.5px solid #5b9bf8; }
                QListWidget#jmpColList {
                    background-color: #ffffff; border: 1px solid #9c9c98; border-radius: 0px;
                    font-size: 11.5px; color: #111111; outline: 0;
                }
                QListWidget#jmpColList::item { height: 17px; padding: 0px 3px; }
                QListWidget#jmpColList::item:selected { background-color: #dce9fc; color: #111111; }
                QComboBox {
                    background-color: #ffffff; border: 1px solid #c4c4c0; border-radius: 4px;
                    padding: 0px 16px 0px 5px; min-height: 17px; max-height: 18px; min-width: 72px;
                    font-size: 10.5px; color: #111111;
                }
                QComboBox::drop-down {
                    subcontrol-origin: border; subcontrol-position: top right; width: 14px;
                    background-color: #2b7cf6; border-top-right-radius: 3px; border-bottom-right-radius: 3px;
                    border: none;
                }
                QComboBox::down-arrow {
                    image: url("__CHEVRON__");
                    width: 9px; height: 9px;
                }
                QDoubleSpinBox, QSpinBox {
                    background-color: #ffffff; border: 1px solid #c4c4c0; border-radius: 2px;
                    padding: 0px 4px; min-height: 17px; max-height: 18px; font-size: 10.5px; color: #111111;
                }
                QCheckBox::indicator {
                    width: 13px; height: 13px; border: 1px solid #b8b8b4; border-radius: 3px; background: #ffffff;
                }
                QCheckBox::indicator:checked {
                    background-color: #2b7cf6; border: 1px solid #1e62cc;
                    image: url("__CHECK__");
                }
                """.replace("__CHEVRON__", chevron_url).replace("__CHECK__", check_url)
            )
            if hasattr(self, "lbl_graph_title"):
                self.lbl_graph_title.setStyleSheet("font-weight: 700; font-size: 14px; color: #111111;")
            if hasattr(self, "lbl_cols_hdr"):
                self.lbl_cols_hdr.setStyleSheet("font-weight: 500; font-size: 12px; color: #111111;")
            if hasattr(self, "_lbl_gb_banner"):
                self._lbl_gb_banner.setStyleSheet("font-weight: 700; font-size: 14px; color: #111111; background: transparent; border: none;")

    def _on_global_theme_changed(self, theme: str) -> None:
        self._apply_gb_theme(theme)
        for zw in getattr(self, "_zone_widgets", {}).values():
            zw._apply_idle_style()
            zw.update()
        self._rebuild_property_cards()
        self.render_graph()

    def _on_global_language_changed(self, lang: str) -> None:
        self._lang = lang
        self._apply_language()

    def _apply_language(self) -> None:
        L = self._lang
        self.setWindowTitle(f"{self._model.name} - {tr('gb_title', L)}")
        if hasattr(self, "btn_undo"):
            self.btn_undo.setText(tr("gb_undo", L))
        if hasattr(self, "btn_start_over"):
            self.btn_start_over.setText(tr("gb_start_over", L))
        if hasattr(self, "btn_recall"):
            self.btn_recall.setText(tr("gb_recall", L))
        if hasattr(self, "btn_dialog"):
            self.btn_dialog.setText(tr("gb_dialog", L))
        if hasattr(self, "btn_done"):
            self.btn_done.setText(tr("gb_done", L))
        if hasattr(self, "btn_reset_view"):
            self.btn_reset_view.setToolTip(tr("gb_reset_view", L))
        if hasattr(self, "_toolbar_buttons") and "Local Data Filter" in self._toolbar_buttons:
            self._toolbar_buttons["Local Data Filter"].setToolTip(tr("gb_local_filter", L))

    def _open_spec_limits_dialog(self) -> None:
        from jmp_data_table import SpecLimitsDialog

        dlg = SpecLimitsDialog(self._model, parent=self)
        dlg.exec()

    def _open_spec_from_image_dialog(self) -> None:
        from spec_ocr import SpecOCRDialog, expand_spec_rows_to_dict

        ordered_labels = self._current_x_categories(self._model.active_dataframe())
        col_names = [str(c) for c in self._model.df.columns]
        known = list(dict.fromkeys(ordered_labels + col_names))
        dlg = SpecOCRDialog(parent=self, known_codes=known)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.parsed_rows:
            expanded = expand_spec_rows_to_dict(dlg.parsed_rows, ordered_labels or col_names)
            if expanded:
                self._model.specs_by_col.update(expanded)
                self._model.specsChanged.emit()
                self.render_graph()

    # ── Renderer Mode & Presets ──────────────────────────────────────────
    def set_renderer_mode(self, mode: str) -> None:
        _ = mode
        self._renderer_mode = "matplotlib"
        self.render_graph()

    def apply_preset(self, preset: str) -> None:
        self._push_undo_state()
        p = str(preset).strip()
        self._preset_name = p
        self._in_undo_redo = True
        try:
            if p == "Distribution":
                target = ["Histogram"]
            elif p == "Fit Y by X":
                target = ["Points", "Line of Fit"]
            elif p == "Variability":
                target = ["Variability"]
            elif p == "Control Chart":
                target = ["Control Chart (I-MR)"]
            else:
                target = ["Points"]
            self._active_elements = [e for e in target if e in ALL_SUPPORTED_ELEMENTS]
            for ename, btn in self._elem_buttons.items():
                btn.blockSignals(True)
                btn.setChecked(ename in self._active_elements)
                btn.blockSignals(False)
            self._rebuild_property_cards()
            self._update_action_buttons()
            self.render_graph()
        finally:
            self._in_undo_redo = False
            self._last_saved_state = self._capture_state()

    # ── Model Callbacks ──────────────────────────────────────────────────
    def _on_canvas_draw_event(self, _event) -> None:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self._blit_bg = None
            return
        try:
            self._blit_bg = self.canvas.copy_from_bbox(self.figure.bbox)
        except Exception:
            self._blit_bg = None

    def _blit_interactive_artists(self, artists: list[Any]) -> None:
        if self._blit_bg is None or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            self.canvas.draw_idle()
            return
        try:
            self.canvas.restore_region(self._blit_bg)
            for art in artists:
                if art is not None and art.get_visible() and art.axes is not None:
                    art.axes.draw_artist(art)
            self.canvas.blit(self.figure.bbox)
        except Exception:
            self.canvas.draw_idle()

    def _update_selection_in_place(self, sel_rows: set[int]) -> bool:
        """Fast in-place alpha/linewidth/overlay update without rebuilding the Matplotlib figure."""
        if (
            not self._scatter_sel_records
            and not self._line_sel_records
            and not self._lc_sel_records
        ):
            return False
        has_sel = bool(sel_rows)
        sel_arr_set = (
            np.fromiter(sel_rows, dtype=np.int64, count=len(sel_rows))
            if has_sel
            else np.empty(0, dtype=np.int64)
        )
        for sc, row_ids, base_rgba in self._scatter_sel_records:
            rgba = base_rgba.copy()
            if has_sel:
                in_sel = np.isin(row_ids, sel_arr_set)
                rgba[:, 3] = np.where(in_sel, 1.0, 0.16)
                sc.set_sizes(np.where(in_sel, 22.0, 7.0))
            else:
                rgba[:, 3] = 0.85
                sc.set_sizes(np.full(len(row_ids), 8.5, dtype=float))
            sc.set_facecolors(rgba)

        for ln, r_set, base_lw, base_alpha, base_z in self._line_sel_records:
            is_sel = bool(has_sel and not r_set.isdisjoint(sel_rows))
            ln.set_linewidth(2.3 if is_sel else (0.55 if has_sel else base_lw))
            ln.set_alpha(1.0 if is_sel else (0.14 if has_sel else base_alpha))
            ln.set_zorder(14 if is_sel else base_z)

        # Fast in-place dim + vivid highlight overlay for batched LineCollections (instant even with 500+ units!)
        for ov_ln in self._sel_overlay_lines:
            try:
                ov_ln.remove()
            except Exception:
                pass
        self._sel_overlay_lines.clear()

        if self._lc_sel_records:
            for lc, base_alpha, base_lw in self._lc_sel_records:
                lc.set_alpha(0.14 if has_sel else base_alpha)
                lc.set_linewidth(0.60 if has_sel else base_lw)
            if has_sel:
                for ax_k, pdata in self._pick_index.items():
                    line_info = pdata.get("lines")
                    if not line_info or not line_info.get("is_batched"):
                        continue
                    for unit in line_info.get("units", ()):
                        if not unit["row_set"].isdisjoint(sel_rows):
                            hl = ax_k.plot(
                                unit["xs"],
                                unit["ys"],
                                color=unit["color"],
                                linewidth=2.4,
                                alpha=1.0,
                                zorder=15,
                                antialiased=True,
                            )[0]
                            self._sel_overlay_lines.append(hl)

        # Hide transient hover artists before refreshing static canvas snapshot
        for h_art in (self._hover_line, self._hover_pt, self._hover_annot):
            if h_art is not None:
                h_art.set_visible(False)
        self._last_hover_key = None
        self.canvas.draw_idle()
        return True

    def _on_model_selection_changed(self, _rows: set[int]) -> None:
        if self._syncing_selection:
            return
        if self._update_selection_in_place(self._model.selected_rows):
            return
        self.render_graph()

    def _on_specs_changed(self) -> None:
        self._specs_seeded = False
        self._seed_specs_into_y_axis()
        self.render_graph()

    def _on_data_changed(self) -> None:
        self._populate_columns()
        for zname, zw in self._zone_widgets.items():
            col = zw.column_name()
            if col:
                zw.set_column(col, self._display_col(col))
        self.render_graph()

    # ── Right Legend Panel ───────────────────────────────────────────────
    @staticmethod
    def _make_legend_icon(hex_col: str, kind: str) -> QIcon:
        pm = QPixmap(20, 14)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        qc = QColor(hex_col)
        if kind == "box":
            # Authentic JMP vertical boxplot glyph: top whisker + hollow white box + median + bottom whisker
            pen_w = QPen(qc, 1.15)
            p.setPen(pen_w)
            p.drawLine(10, 1, 10, 4)
            p.drawLine(10, 10, 10, 13)
            p.setBrush(QColor("#ffffff"))
            p.drawRect(6, 4, 8, 6)
            p.drawLine(6, 7, 14, 7)
        else:
            pen = QPen(qc, 1.85)
            p.setPen(pen)
            p.drawLine(2, 7, 18, 7)
        p.end()
        return QIcon(pm)

    def _on_legend_item_clicked(self, label: str, color_source: str | None) -> None:
        if not color_source:
            return
        active_df = self._model.active_dataframe()
        if self._local_filter_panel is not None:
            active_df = active_df.loc[self._local_filter_panel.compute_mask(active_df)]
        if color_source not in active_df.columns:
            return
        matching = set(active_df.index[active_df[color_source].astype(str) == str(label)].tolist())
        if not matching:
            return
        mods = QApplication.keyboardModifiers()
        multi = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
        cur = set(self._model.selected_rows)
        if multi:
            new_sel = (cur - matching) if matching.issubset(cur) else (cur | matching)
        else:
            new_sel = set() if cur == matching else matching
        self._syncing_selection = True
        self._model.set_selected_rows(new_sel)
        self._syncing_selection = False
        if not self._update_selection_in_place(new_sel):
            self.render_graph()

    def _on_legend_color_clicked(self, label: str, current_hex: str) -> None:
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        chosen = QColorDialog.getColor(QColor(str(current_hex)), self, f"Choose Color for {label}")
        if chosen.isValid():
            self._push_undo_state()
            self._custom_color_overrides[label] = chosen.name()
            self._last_saved_state = self._capture_state()
            self.render_graph()

    def _update_legend_panel(
        self,
        title: str,
        entries: list[tuple[Any, ...]],
        *,
        color_source: str | None = None,
        active_df: pd.DataFrame | None = None,
    ) -> None:
        while self.legend_layout.count():
            item = self.legend_layout.takeAt(0)
            if item.widget():
                w = item.widget()
                w.setParent(None)
                w.deleteLater()
        if not entries:
            return
        is_dark = get_current_theme() == "dark"
        lbl_fg = "#f1f5f9" if is_dark else "#1f2328"
        hover_bg = "#334155" if is_dark else "#e5e7eb"
        chk_bg = "#1e3a8a" if is_dark else "#dbeafe"
        chk_fg = "#dbeafe" if is_dark else "#1e3a8a"
        if title:
            lbl_t = QLabel(self._display_col(title))
            lbl_t.setWordWrap(True)
            lbl_t.setStyleSheet(f"font-weight: 500; font-size: 11px; color: {lbl_fg}; background: transparent; border: none;")
            self.legend_layout.addWidget(lbl_t)
            lbl_t.setVisible(True)
        sel_rows = self._model.selected_rows
        for entry in entries[:14]:
            label = str(entry[0])
            hex_col = self._custom_color_overrides.get(label, str(entry[1]))
            kind = str(entry[2]) if len(entry) > 2 else "line"

            row_w = QWidget()
            row_w.setFixedHeight(19)
            row_lay = QHBoxLayout(row_w)
            row_lay.setContentsMargins(0, 0, 0, 0)
            row_lay.setSpacing(2)

            btn_swatch = QPushButton()
            btn_swatch.setFixedSize(21, 16)
            btn_swatch.setIcon(self._make_legend_icon(hex_col, kind))
            btn_swatch.setIconSize(QSize(20, 14))
            btn_swatch.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_swatch.setToolTip(f"Click to change color ({hex_col})")
            btn_swatch.setStyleSheet(
                f"QPushButton {{ background: transparent; border: 1px solid transparent; border-radius: 2px; padding: 0px; }}"
                f"QPushButton:hover {{ border: 1px solid #94a3b8; }}"
            )
            btn_swatch.clicked.connect(
                lambda _=False, lbl=label, hc=hex_col: self._on_legend_color_clicked(lbl, hc)
            )
            row_lay.addWidget(btn_swatch)

            btn = QPushButton(label)
            btn.setCheckable(True)
            is_active = False
            if color_source and active_df is not None and color_source in active_df.columns and sel_rows:
                matching = set(active_df.index[active_df[color_source].astype(str) == label].tolist())
                is_active = bool(matching) and matching.issubset(sel_rows)
            btn.setChecked(is_active)
            btn.setCursor(Qt.CursorShape.PointingHandCursor if color_source else Qt.CursorShape.ArrowCursor)
            is_fail_lbl = label.strip().casefold() in {"fail", "ng", "oos"}
            font_style = "font-style: italic; font-weight: 600;" if is_fail_lbl else ""
            btn.setStyleSheet(
                f"QPushButton {{ text-align: left; border: 1px solid transparent; border-radius: 2px; "
                f"padding: 1px 2px; font-size: 11px; {font_style} color: {lbl_fg}; background: transparent; }}"
                f"QPushButton:hover {{ background-color: {hover_bg}; }}"
                f"QPushButton:checked {{ background-color: {chk_bg}; border: 1px solid #2563eb; font-weight: 700; color: {chk_fg}; }}"
            )
            if color_source:
                btn.clicked.connect(lambda _=False, lbl=label, cs=color_source: self._on_legend_item_clicked(lbl, cs))
            row_lay.addWidget(btn, 1)
            self.legend_layout.addWidget(row_w)
            row_w.setVisible(True)
        self.legend_layout.activate()
        self.legend_panel.adjustSize()
        self.legend_panel.updateGeometry()
        self.legend_panel.setVisible(True)

    # ── Axis Settings & Reference Line Application ───────────────────────
    def _apply_jmp_axis_settings(
        self,
        ax,
        settings: AxisSettings,
        is_y: bool = True,
        *,
        tick_fs: float = 7.5,
        show_nominal_outside: bool = False,
    ) -> list[tuple[float, str]]:
        """Apply axis scale, bounds, ticks, grid, and reference lines; returns outside-Y nominal markers."""
        nominal_markers: list[tuple[float, str]] = []
        if settings.scale_type == "Log":
            if is_y:
                ax.set_yscale("log")
            else:
                ax.set_xscale("log")

        if settings.minimum is not None or settings.maximum is not None:
            lo, hi = ax.get_ylim() if is_y else ax.get_xlim()
            nlo = settings.minimum if settings.minimum is not None else lo
            nhi = settings.maximum if settings.maximum is not None else hi
            if settings.reverse_order:
                nlo, nhi = nhi, nlo
            if is_y:
                ax.set_ylim(nlo, nhi)
            else:
                ax.set_xlim(nlo, nhi)
        elif settings.reverse_order:
            lo, hi = ax.get_ylim() if is_y else ax.get_xlim()
            if is_y:
                ax.set_ylim(hi, lo)
            else:
                ax.set_xlim(hi, lo)

        axis_obj = ax.yaxis if is_y else ax.xaxis
        if settings.increment is not None and settings.increment > 0:
            axis_obj.set_major_locator(MultipleLocator(settings.increment))
        elif is_y:
            axis_obj.set_major_locator(MaxNLocator(nbins=5, steps=[1, 2, 2.5, 5, 10]))
        if is_y:
            axis_obj.set_major_formatter(FuncFormatter(lambda v, _p: "0" if abs(v) < 1e-12 else f"{v:g}"))
        if settings.minor_ticks > 0 and settings.minor_ticks_show:
            axis_obj.set_minor_locator(AutoMinorLocator(settings.minor_ticks + 1))

        direction = "in" if settings.ticks_inside else "out"
        tick_mark_col = "#94a3b8" if get_current_theme() == "dark" else "#7a7a76"
        ax.tick_params(
            axis="y" if is_y else "x",
            which="major",
            direction=direction,
            length=4.0 if settings.major_ticks else 0,
            width=0.65,
            color=tick_mark_col,
            labelsize=tick_fs,
            pad=3.0,
        )
        ax.tick_params(
            axis="y" if is_y else "x",
            which="minor",
            direction=direction,
            length=2.2 if settings.minor_ticks_show else 0,
            width=0.55,
            color=tick_mark_col,
        )

        if settings.major_grid:
            ax.grid(True, which="major", axis="y" if is_y else "x", color=settings.major_grid_color, linewidth=0.6, alpha=0.8)
        if settings.minor_grid:
            ax.grid(True, which="minor", axis="y" if is_y else "x", color=settings.minor_grid_color, linewidth=0.4, alpha=0.7)

        # Reference lines & shaded spec ranges
        if is_y:
            x_lo, x_hi = ax.get_xlim()
            for rl in settings.ref_lines:
                alpha = max(0.1, min(1.0, rl.opacity / 100.0))
                if rl.is_range and rl.max_value is not None:
                    ax.axhspan(min(rl.value, rl.max_value), max(rl.value, rl.max_value), color=rl.line_color, alpha=min(0.22, alpha * 0.22), zorder=1)
                else:
                    ls_map = {"solid": "-", "dashed": "--", "dotted": ":", "dashdot": "-."}
                    ax.axhline(rl.value, color=rl.line_color, linestyle=ls_map.get(rl.line_style, "--"), linewidth=rl.line_width, alpha=alpha, zorder=2)
                    if rl.label:
                        if rl.label.lower().startswith("nominal"):
                            if show_nominal_outside:
                                nominal_markers.append((float(rl.value), rl.label_color))
                        else:
                            ha = "right" if rl.label_position == "Inside" else "left"
                            x_pos = x_hi if rl.label_axis_side == "Opposite" else x_lo
                            ax.text(x_pos, rl.value, f" {rl.label} ", color=rl.label_color, fontsize=tick_fs, va="bottom", ha=ha, zorder=8)
        return nominal_markers

    @staticmethod
    def _compute_label_layout(n_items: int, panel_w_in: float, max_chars: int) -> tuple[float, float]:
        deg, fs, _step = compute_adaptive_axis_layout(n_items, panel_w_in, max_chars)
        return deg, fs

    def _draw_caption_box(
        self,
        ax,
        x_categories: list[str],
        sub: pd.DataFrame,
        x_col: str | None,
        y_col: str | None,
        n_cols_grid: int,
        *,
        panel_w_in: float | None = None,
        panel_h_in: float | None = None,
        tick_fs: float | None = None,
        x_step: int = 1,
    ) -> None:
        if not y_col or y_col not in sub.columns:
            return
        stat_name = self.cb_caption_stat.currentText()
        xpos_mode = self.cb_caption_xpos.currentText()
        ypos_mode = self.cb_caption_ypos.currentText()
        per_factor = self.chk_caption_per_factor.isChecked()
        fmt_mode = self.cb_caption_fmt.currentText()
        dec = self.sp_caption_dec.value()

        def _calc_stat(series: pd.Series) -> float:
            vals = pd.to_numeric(series, errors="coerce").dropna()
            if vals.empty:
                return float("nan")
            if stat_name == "Median":
                return float(vals.median())
            if stat_name == "Min":
                return float(vals.min())
            if stat_name == "Max":
                return float(vals.max())
            return float(vals.mean())

        def _fmt_val(v: float) -> str:
            if fmt_mode == "Fixed Dec":
                return f"{v:.{dec}f}"
            return f"{v:.{max(1, dec + 1)}g}"

        if per_factor and x_categories and x_col and x_col in sub.columns:
            stat_vals = np.array([_calc_stat(sub.loc[sub[x_col].astype(str) == c, y_col]) for c in x_categories], dtype=float)
            n_pts = len(x_categories)
            pw = float(panel_w_in) if panel_w_in is not None else (float(self.figure.get_figwidth()) * 0.80) / max(1, n_cols_grid)
            ph = float(panel_h_in) if panel_h_in is not None else max(1.8, float(self.figure.get_figheight()) * 0.72)
            max_val_chars = max([len(_fmt_val(v)) for v in stat_vals if np.isfinite(v)] or [dec + 3])
            pref_cap_fs = min(8.2, max(6.2, (tick_fs if tick_fs is not None else 7.8) * 0.90))
            angle, fs, cap_step = compute_adaptive_axis_layout(
                n_pts,
                pw,
                max_val_chars,
                preferred_fs=pref_cap_fs,
                min_fs=6.0,
                max_fs=8.2,
            )
            eff_step = max(int(x_step), int(cap_step))

            # Single clean row of Caption Box values aligned with X-axis stride, anchored in Data-Y coords!
            title_fs = max(6.5, min(8.6, fs + 1.0))
            ph_pt = max(72.0, ph * 72.0)
            rad_c = math.radians(angle)
            val_h_pt = (max_val_chars * fs * 0.62) * math.sin(rad_c) + (fs * 1.25) * math.cos(rad_c)
            all_vals_h_pt = val_h_pt
            title_h_pt = title_fs * 1.50
            gap_bot_pt = 5.0
            gap_title_pt = 4.5
            pad_edge_pt = 4.5
            total_pt = gap_bot_pt + all_vals_h_pt + gap_title_pt + title_h_pt + pad_edge_pt
            headroom = max(0.16, min(0.42, total_pt / ph_pt))

            locked_y = self._y_axis_settings.minimum is not None or self._y_axis_settings.maximum is not None
            shared_anchor = next(
                (
                    getattr(a, "_caption_data_anchor", None)
                    for a in ax.get_shared_y_axes().get_siblings(ax)
                    if getattr(a, "_caption_data_anchor", None) is not None
                ),
                None,
            )
            if shared_anchor is None:
                y_lo_cur, y_hi_cur = ax.get_ylim()
                base_lo, base_hi = min(y_lo_cur, y_hi_cur), max(y_lo_cur, y_hi_cur)
                y_span_cur = max(1e-9, base_hi - base_lo)
                is_rev = y_hi_cur < y_lo_cur
                if not locked_y:
                    extra = y_span_cur * (headroom / max(0.35, 1.0 - headroom))
                    if ypos_mode == "Bottom":
                        new_lo = base_lo - extra
                        ax.set_ylim((base_hi, new_lo) if is_rev else (new_lo, base_hi))
                        pt_to_data = (base_hi - new_lo) / ph_pt
                        y_val_data = base_lo - gap_bot_pt * pt_to_data
                        y_title_data = y_val_data - (all_vals_h_pt + gap_title_pt) * pt_to_data
                    else:
                        new_hi = base_hi + extra
                        ax.set_ylim((new_hi, base_lo) if is_rev else (base_lo, new_hi))
                        pt_to_data = (new_hi - base_lo) / ph_pt
                        y_val_data = base_hi + gap_bot_pt * pt_to_data
                        y_title_data = y_val_data + (all_vals_h_pt + gap_title_pt) * pt_to_data
                else:
                    content_bounds: list[float] = []
                    y_num_s = pd.to_numeric(sub[y_col], errors="coerce").dropna()
                    if not y_num_s.empty:
                        content_bounds.extend([float(y_num_s.min()), float(y_num_s.max())])
                    specs_map = self._model.specs_by_col
                    for c_cat in x_categories:
                        sp_c = specs_map.get(c_cat)
                        if not sp_c:
                            continue
                        for lk in ("LSL", "USL"):
                            lv = sp_c.get(lk)
                            if lv is not None and np.isfinite(float(lv)):
                                content_bounds.append(float(lv))
                    if not content_bounds:
                        content_bounds = [base_lo, base_hi]
                    pt_to_data = y_span_cur / ph_pt
                    if ypos_mode == "Bottom":
                        c_bot = min(content_bounds)
                        y_val_data = c_bot - max(gap_bot_pt * pt_to_data, 0.05 * y_span_cur)
                        y_title_data = y_val_data - (all_vals_h_pt + gap_title_pt) * pt_to_data
                    else:
                        c_top = max(content_bounds)
                        y_val_data = c_top + max(gap_bot_pt * pt_to_data, 0.05 * y_span_cur)
                        y_title_data = y_val_data + (all_vals_h_pt + gap_title_pt) * pt_to_data
                ax._caption_data_anchor = (y_val_data, y_title_data, 0.0)
                ax._caption_ylim_padded = True
            else:
                y_val_data, y_title_data, _tier_step_data = shared_anchor

            va_title = "bottom" if ypos_mode == "Top" else "top"
            if angle >= 85.0:
                ha = "left" if ypos_mode == "Top" else "right"
                va = "center"
            elif angle > 0.0:
                ha = "left" if ypos_mode == "Top" else "right"
                va = va_title
            else:
                ha = {"Left": "left", "Right": "right"}.get(xpos_mode, "center")
                va = va_title

            for i in range(n_pts):
                if i % eff_step != 0:
                    continue
                val = stat_vals[i]
                if np.isfinite(val):
                    ax.text(
                        float(i),
                        y_val_data,
                        _fmt_val(val),
                        transform=ax.transData,
                        ha=ha,
                        va=va,
                        rotation=angle,
                        rotation_mode="anchor" if angle > 0.0 else None,
                        fontsize=fs,
                        fontweight="bold",
                        color="#1e3a8a",
                        zorder=9,
                        clip_on=True,
                    )
            ax.text(
                0.992,
                y_title_data,
                stat_name,
                transform=ax.get_yaxis_transform(),
                ha="right",
                va=va_title,
                fontsize=title_fs,
                fontweight="bold",
                color="#1e3a8a",
                zorder=10,
                clip_on=True,
            )
        else:
            overall = _calc_stat(sub[y_col])
            if np.isfinite(overall):
                x_ax = {"Left": 0.02, "Right": 0.98}.get(xpos_mode, 0.5)
                y_ax = 0.96 if ypos_mode == "Top" else 0.04
                ha = {"Left": "left", "Right": "right"}.get(xpos_mode, "center")
                va = "top" if ypos_mode == "Top" else "bottom"
                ax.text(
                    x_ax,
                    y_ax,
                    f"{stat_name}: {_fmt_val(overall)}",
                    transform=ax.transAxes,
                    ha=ha,
                    va=va,
                    fontsize=8.2,
                    fontweight="bold",
                    color="#1e3a8a",
                    bbox=dict(boxstyle="round,pad=0.25", fc="#ffffff", ec="#cbd5e1", lw=0.8),
                    zorder=12,
                )

    def _draw_spec_limits_and_labels(
        self,
        ax,
        x_categories: list[str],
        y_col: str | None,
        n_rows_grid: int = 1,
        n_cols_grid: int = 1,
        *,
        spec_fs: float = 6.8,
        show_nominal_outside: bool = False,
    ) -> list[tuple[float, str]]:
        specs = self._model.specs_by_col
        nominal_markers: list[tuple[float, str]] = []
        if not specs:
            return nominal_markers
        is_dark = get_current_theme() == "dark"
        ax_bg = "#1e293b" if is_dark else "#ffffff"
        lim_col = "#f87171" if is_dark else "#c84b59"
        nom_col = "#34d399" if is_dark else "#2f8f5b"
        x_lo, _x_hi = ax.get_xlim()

        # Multi-spec stacked (Label / Data)
        if x_categories and any(c in specs for c in x_categories):
            xs = np.arange(len(x_categories))
            usl_pts = np.array([specs.get(c, {}).get("USL", np.nan) for c in x_categories], dtype=float)
            lsl_pts = np.array([specs.get(c, {}).get("LSL", np.nan) for c in x_categories], dtype=float)
            tgt_pts = np.array([specs.get(c, {}).get("Target", np.nan) for c in x_categories], dtype=float)

            both_fin = np.isfinite(usl_pts) & np.isfinite(lsl_pts)
            if both_fin.any():
                band_fc = "#0e7490" if is_dark else "#d8fcfc"
                band_alpha = 0.24 if is_dark else 0.75
                ax.fill_between(xs, lsl_pts, usl_pts, where=both_fin, step="mid", facecolor=band_fc, alpha=band_alpha, zorder=0)

            for pts, col, ls in (
                (usl_pts, lim_col, "--"),
                (tgt_pts, nom_col, "-."),
                (lsl_pts, lim_col, "--"),
            ):
                if np.isfinite(pts).any():
                    ax.step(xs, pts, where="mid", color=col, linestyle=ls, linewidth=1.1, zorder=6)

            allow_expand = (self._y_axis_settings.minimum is None and self._y_axis_settings.maximum is None)
            place_non_overlapping_spec_labels(
                ax,
                x_categories,
                usl_pts,
                lsl_pts,
                fig_w_in=float(self.figure.get_figwidth()),
                fig_h_in=float(self.figure.get_figheight()),
                n_rows_grid=n_rows_grid,
                n_cols_grid=n_cols_grid,
                spec_fs=spec_fs,
                lim_col=lim_col,
                ax_bg=ax_bg,
                allow_ylim_expand=allow_expand,
            )

            if show_nominal_outside:
                for _seg_start, _seg_end, val in _contiguous_spec_runs(tgt_pts):
                    nominal_markers.append((float(val), nom_col))
            return nominal_markers

        # Single-spec
        sp = specs.get(y_col) if (y_col and y_col in specs) else (next(iter(specs.values())) if len(specs) == 1 else None)
        if not sp:
            return nominal_markers
        y_usl = float(sp["USL"]) if sp.get("USL") is not None else None
        y_lsl = float(sp["LSL"]) if sp.get("LSL") is not None else None
        y_tgt = float(sp["Target"]) if sp.get("Target") is not None else None
        if y_usl is not None and y_lsl is not None:
            band_fc = "#0e7490" if is_dark else "#d8fcfc"
            band_alpha = 0.24 if is_dark else 0.75
            ax.axhspan(min(y_lsl, y_usl), max(y_lsl, y_usl), facecolor=band_fc, alpha=band_alpha, zorder=0)

        eff_spec_fs = min(8.6, max(6.2, float(spec_fs) * 0.90))
        existing_vals = [rl.value for rl in self._y_axis_settings.ref_lines]
        for val, prefix, col, ls in (
            (y_usl, "USL", lim_col, "--"),
            (y_tgt, "Nominal", nom_col, "-."),
            (y_lsl, "LSL", lim_col, "--"),
        ):
            if val is None:
                continue
            if not any(abs(ev - val) < 1e-9 for ev in existing_vals):
                ax.axhline(val, color=col, linestyle=ls, linewidth=1.1, zorder=6)
                if prefix != "Nominal":
                    va_s = "bottom" if prefix == "USL" else "top"
                    ax.text(
                        x_lo,
                        val,
                        f" {prefix} ({val:g}) ",
                        color=col,
                        fontsize=eff_spec_fs,
                        fontweight="semibold",
                        va=va_s,
                        ha="left",
                        bbox=dict(boxstyle="square,pad=0.06", facecolor=ax_bg, edgecolor="none", alpha=0.82),
                        zorder=8,
                    )
            if prefix == "Nominal" and show_nominal_outside:
                nominal_markers.append((float(val), col))
        return nominal_markers

    @staticmethod
    def _place_nominal_outside_y_axis(
        ax,
        nominal_markers: list[tuple[float, str]],
        tick_fs: float,
    ) -> float:
        """Render non-overlapping Nominal labels outside the left Y-axis and suppress colliding Y-axis ticks."""
        return place_nominal_outside_y_axis(ax, nominal_markers, tick_fs=tick_fs)

    # ── Core JMP Rendering Engine ────────────────────────────────────────
    def render_graph(self) -> None:
        if hasattr(self, "_resize_timer") and self._resize_timer.isActive():
            self._resize_timer.stop()
        if hasattr(self, "canvas"):
            self._last_rendered_canvas_size = (int(self.canvas.width()), int(self.canvas.height()))
        if self._fonts_configured_lang != self._lang:
            configure_matplotlib_fonts(self._lang)
            jmp_fonts = ["Helvetica Neue", "Arial", "DejaVu Sans"]
            cur_fonts = list(plt.rcParams.get("font.sans-serif", []))
            plt.rcParams["font.family"] = "sans-serif"
            plt.rcParams["font.sans-serif"] = jmp_fonts + [f for f in cur_fonts if f not in jmp_fonts]
            self._fonts_configured_lang = self._lang

        is_dark = get_current_theme() == "dark"
        fig_bg = "#0f172a" if is_dark else "#f6f6f4"
        ax_bg = "#1e293b" if is_dark else "#ffffff"
        fg_col = "#f1f5f9" if is_dark else "#111111"
        spine_col = "#475569" if is_dark else "#b8b8b4"
        hdr_bg = "#334155" if is_dark else "#eae8df"
        hdr_outer_bg = "#1e293b" if is_dark else "#d8d6c8"
        hdr_edge = "#64748b" if is_dark else "#c8c6bc"
        ov_palette = _JMP_OVERLAY_PALETTE_DARK if is_dark else _JMP_OVERLAY_PALETTE
        jmp_pass_blue = JMP_PASS_BLUE_DARK if is_dark else JMP_PASS_BLUE
        jmp_pass_spaghetti = JMP_PASS_SPAGHETTI_DARK if is_dark else JMP_PASS_SPAGHETTI
        jmp_fail_crimson = JMP_FAIL_CRIMSON_DARK if is_dark else JMP_FAIL_CRIMSON
        jmp_box_blue = self._custom_color_overrides.get("Data", jmp_pass_blue)

        self.figure.clear()
        self.figure.patch.set_facecolor(fig_bg)
        self._artist_rows.clear()
        self._scatter_sel_records.clear()
        self._line_sel_records.clear()
        self._lc_sel_records.clear()
        self._sel_overlay_lines.clear()
        self._pick_index.clear()
        self._has_batched_overlay = False
        self._blit_bg = None
        self._rect_selector = None
        for _old_rs in self._rect_selectors:
            try:
                _old_rs.disconnect_events()
            except Exception:
                pass
        self._rect_selectors = []
        self._hover_annot = None
        self._hover_line = None
        self._hover_pt = None
        self._last_hover_key = None
        self._rendered_axes = None
        if hasattr(self, "canvas") and hasattr(self.canvas, "clear_interaction_overlays"):
            self.canvas.clear_interaction_overlays()
            self.canvas.setCursor(make_tool_cursor(self._tool_mode))
        self._outer_gx_patch = None
        self._outer_gx_text = None
        self._outer_gy_patch = None
        self._outer_gy_text = None
        self._inner_gx_strips.clear()
        self._inner_gy_strips.clear()
        self._shared_xlabel_text = None
        self._shared_ylabel_text = None
        self._shared_ylabel_pad_pt = 6.0
        self._shared_xlabel_labelpad_pt = 6.0
        self._shared_x_lbl_str = ""
        self._shared_y_lbl_str = ""
        self._has_colorbar = False
        self._crosshair_v = None
        self._crosshair_h = None
        self._ruler_pts.clear()
        self._ruler_line = None
        self._ruler_annot = None

        x_col = self._zone_values.get("X")
        y_col = self._zone_values.get("Y")
        gx_col = self._zone_values.get("Group X")
        gy_col = self._zone_values.get("Group Y")
        ov_col = self._zone_values.get("Overlay")
        col_col = self._zone_values.get("Color")

        if not y_col and not x_col:
            ax = self.figure.add_subplot(111)
            ax.set_facecolor(ax_bg)
            ax.text(0.5, 0.5, "Drag variables into drop zones", ha="center", va="center", fontsize=17, fontweight="bold", color="#64748b" if is_dark else "#b0b4bc", transform=ax.transAxes)
            ax.set_xticks([])
            ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_color(spine_col)
                sp.set_linewidth(0.75)
            self.lbl_graph_title.setText(self._custom_title if self._custom_title else "Title")
            self._last_legend_title = ""
            self._last_legend_entries = []
            self._update_legend_panel("", [])
            self.figure.subplots_adjust(left=0.05, right=0.99, top=0.985, bottom=0.06)
            if hasattr(self, "_gy_top_spacer") and hasattr(self, "_gy_bot_spacer"):
                ch_blank = float(self.canvas.height()) if (hasattr(self, "canvas") and self.canvas.height() > 100) else 500.0
                self._gy_top_spacer.setFixedHeight(max(0, int(round(ch_blank * (1.0 - 0.985))) - 2))
                self._gy_bot_spacer.setFixedHeight(max(0, int(round(ch_blank * 0.06)) + 2))
            self.canvas.draw_idle()
            return

        tbl = self._model.table
        if tbl.n_rows != len(self._model.df):
            self._model.sync_table_from_df()
            tbl = self._model.table

        has_filter = self._local_filter_panel is not None and self._local_filter_panel.has_active_filters()
        vis_mask = self._model.row_state.visible_mask()
        if vis_mask.all() and not has_filter:
            active_df = self._model.df
            active_idx = np.arange(len(active_df), dtype=np.int64)
        else:
            eff_mask = vis_mask.copy()
            if has_filter and self._local_filter_panel is not None:
                lmask = self._local_filter_panel.compute_mask(self._model.df)
                eff_mask &= np.asarray(lmask, dtype=bool)
            active_idx = np.flatnonzero(eff_mask)
            active_df = self._model.df.iloc[active_idx]
        if active_idx.size == 0:
            ax = self.figure.add_subplot(111)
            ax.set_facecolor(ax_bg)
            ax.text(0.5, 0.5, "No matching rows", ha="center", va="center", fontsize=13, color="#94a3b8" if is_dark else "#6b7280", transform=ax.transAxes)
            ax.set_xticks([])
            ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_color(spine_col)
                sp.set_linewidth(0.75)
            self._last_legend_title = ""
            self._last_legend_entries = []
            self.canvas.draw_idle()
            return

        line_stat_cur = self.cb_line_summary_stat.currentText()
        if (
            y_col
            and "Box Plot" in self._active_elements
            and "Line" in self._active_elements
            and line_stat_cur != "None"
        ):
            y_title_part = f"{y_col} & {line_stat_cur}({y_col})"
        else:
            y_title_part = y_col
        title_parts = [p for p in (y_title_part, x_col) if p]
        auto_title = " vs. ".join(title_parts) if len(title_parts) == 2 else (title_parts[0] if title_parts else "Title")
        self.lbl_graph_title.setText(self._custom_title if self._custom_title else auto_title)

        def _fast_col_codes(cname: str | None) -> tuple[np.ndarray | None, list[str]]:
            if not cname or cname not in tbl:
                return None, []
            c_all, lbls = tbl.get_codes(cname)
            return (c_all if active_idx.size == tbl.n_rows else c_all[active_idx]), lbls

        gx_codes_act, gx_lbls = _fast_col_codes(gx_col)
        gy_codes_act, gy_lbls = _fast_col_codes(gy_col)
        gx_vals = sorted(gx_lbls)[:4] if gx_lbls else [None]
        gy_vals = sorted(gy_lbls)[:4] if gy_lbls else [None]
        trunc_msgs: list[str] = []
        if len(gx_lbls) > 4:
            trunc_msgs.append(f"Group X showing 4 of {len(gx_lbls)} values")
        if len(gy_lbls) > 4:
            trunc_msgs.append(f"Group Y showing 4 of {len(gy_lbls)} values")
        if trunc_msgs:
            self.statusBar().showMessage("; ".join(trunc_msgs), 5000)
        n_rows_g = len(gy_vals)
        n_cols_g = len(gx_vals)
        x_categories = self._current_x_categories(active_df if active_idx.size != tbl.n_rows else None)

        axes = self.figure.subplots(n_rows_g, n_cols_g, squeeze=False, sharex=True, sharey=True)

        sel_rows = self._model.selected_rows
        has_sel = bool(sel_rows)

        # Build color map from Color zone (or Overlay if Color is unset) in O(1) via ColumnarTable codes
        color_source = col_col if (col_col and col_col in tbl) else (ov_col if (ov_col and ov_col in tbl) else None)
        legend_entries: list[tuple[Any, ...]] = []
        color_map: dict[str, str] = {}
        has_pass_fail = False
        pass_custom_override = False
        fail_hex = jmp_fail_crimson
        pass_spaghetti_hex = jmp_pass_spaghetti
        cs_codes_act, cs_lbls = _fast_col_codes(color_source)
        if color_source and cs_codes_act is not None:
            valid_cs = cs_codes_act[cs_codes_act >= 0]
            bc = np.bincount(valid_cs, minlength=len(cs_lbls)) if valid_cs.size else np.zeros(len(cs_lbls), dtype=np.int64)
            order_u = np.argsort(-bc, kind="mergesort")
            uniq_vals = [cs_lbls[i] for i in order_u if bc[i] > 0]
            norm_set = {v.strip().casefold() for v in uniq_vals}
            has_pass_fail = bool(norm_set & {"pass", "ok"}) and bool(norm_set & {"fail", "ng", "oos"})
            for idx, v in enumerate(sorted(uniq_vals)):
                cf = v.strip().casefold()
                if has_pass_fail and cf in {"fail", "ng", "oos"}:
                    color_map[v] = jmp_fail_crimson
                elif has_pass_fail and cf in {"pass", "ok"}:
                    color_map[v] = jmp_pass_blue
                elif col_col is None and ov_col is not None:
                    color_map[v] = ov_palette[idx % len(ov_palette)] if len(uniq_vals) <= 12 else jmp_pass_blue
                else:
                    color_map[v] = _JMP_PALETTE[idx % len(_JMP_PALETTE)]
                if v in self._custom_color_overrides:
                    color_map[v] = self._custom_color_overrides[v]
                    if has_pass_fail and cf in {"pass", "ok"}:
                        pass_custom_override = True
                        pass_spaghetti_hex = self._custom_color_overrides[v]
                    elif has_pass_fail and cf in {"fail", "ng", "oos"}:
                        fail_hex = self._custom_color_overrides[v]
            sorted_vals = sorted(uniq_vals)
            has_box_el = "Box Plot" in self._active_elements
            has_line_el = "Line" in self._active_elements
            if (col_col and col_col in tbl) or (ov_col and len(uniq_vals) <= 12):
                if has_box_el and has_line_el:
                    # Exact JMP Image 2 legend: boxplot glyphs first, then horizontal line strokes
                    legend_entries = [
                        (v, jmp_box_blue if has_pass_fail else color_map[v], "box")
                        for v in sorted_vals
                    ] + [
                        (v, color_map[v], "line")
                        for v in sorted_vals
                    ]
                elif has_box_el:
                    legend_entries = [
                        (v, jmp_box_blue if has_pass_fail else color_map[v], "box")
                        for v in sorted_vals
                    ]
                else:
                    legend_entries = [(v, color_map[v], "line") for v in sorted_vals]

        if not legend_entries and "Line" in self._active_elements and "Box Plot" in self._active_elements:
            mean_col = self._custom_color_overrides.get("Mean", jmp_pass_blue)
            data_col = self._custom_color_overrides.get("Data", jmp_box_blue)
            legend_entries = [("Data", data_col, "box"), ("Mean", mean_col, "line")]
            self._last_legend_title = ""
            self._last_legend_entries = list(legend_entries)
            self._update_legend_panel("", legend_entries, color_source=None, active_df=active_df)
        else:
            self._last_legend_title = color_source or ""
            self._last_legend_entries = list(legend_entries)
            self._update_legend_panel(color_source or "", legend_entries, color_source=color_source, active_df=active_df)

        # Compute REAL panel width/height from actual margins so X-axis auto-stride adapts accurately on resize
        orient = self._x_axis_settings.label_orientation
        dpi_cur = max(1.0, float(self.figure.dpi))
        canvas_w_px = float(self.canvas.width()) if (hasattr(self, "canvas") and self.canvas.width() > 100) else (float(self.figure.get_figwidth()) * dpi_cur)
        canvas_h_px = float(self.canvas.height()) if (hasattr(self, "canvas") and self.canvas.height() > 100) else (float(self.figure.get_figheight()) * dpi_cur)
        fig_w = canvas_w_px / dpi_cur
        fig_h = canvas_h_px / dpi_cur
        est_y_lbl = self._custom_ylabel if self._custom_ylabel else (y_col or "")
        est_has_nom = bool(
            any(
                isinstance(sp, dict) and sp.get("Target") is not None
                for sp in self._model.specs_by_col.values()
            )
            or any("nominal" in rl.label.casefold() for rl in self._y_axis_settings.ref_lines)
        )
        est_left_px = (108.0 if est_y_lbl else 82.0) if est_has_nom else (56.0 if est_y_lbl else 38.0)
        est_left_m = min(0.24, max(0.055, est_left_px / max(240.0, canvas_w_px)))
        est_right_m = (1.0 - 44.0 / max(240.0, canvas_w_px)) if (gy_col and gy_vals[0] is not None) else 0.992
        est_top_m = (1.0 - 38.0 / max(200.0, canvas_h_px)) if (gx_col and gx_vals[0] is not None) else 0.985
        est_bot_m = 0.14 if x_categories else 0.10
        est_wspace = 0.0 if n_cols_g > 1 else 0.06
        est_hspace = 0.0 if n_rows_g > 1 else 0.08
        panel_w_in = max(0.75, fig_w * (est_right_m - est_left_m) / (n_cols_g + est_wspace * max(0, n_cols_g - 1)))
        panel_h_in = max(1.0, fig_h * (est_top_m - est_bot_m) / (n_rows_g + est_hspace * max(0, n_rows_g - 1)))

        # Authentic JMP constant crisp native font sizes (sidebar & fonts stay fixed while X auto-strides!)
        tick_fs = 8.5
        x_step = 1
        extra_x_pt = 0.0
        if x_categories:
            lbl_ov_pre = self._x_axis_settings.label_overrides or {}
            x_max_chars = max((len(lbl_ov_pre.get(str(c), str(c))) for c in x_categories), default=1)
            x_angle_used, x_fs_used, x_step = compute_adaptive_axis_layout(
                len(x_categories),
                panel_w_in,
                x_max_chars,
                preferred_fs=7.2,
                min_fs=6.5,
                max_fs=7.6,
                orientation=orient,
            )
            x_tick_fs = x_fs_used
        else:
            x_angle_used = 0.0
            x_max_chars = 1
            x_tick_fs = tick_fs
        spec_fs = 7.8
        hdr_fs = 9.5
        lbl_fs = 9.2

        # Single-Y spec limits for light cyan #d8fcfc tolerance band
        y_usl: float | None = None
        y_lsl: float | None = None
        if y_col and y_col in self._model.specs_by_col:
            sp = self._model.specs_by_col[y_col]
            y_usl = float(sp["USL"]) if sp.get("USL") is not None else None
            y_lsl = float(sp["LSL"]) if sp.get("LSL") is not None else None
        elif len(self._model.specs_by_col) == 1:
            sp = next(iter(self._model.specs_by_col.values()))
            y_usl = float(sp["USL"]) if sp.get("USL") is not None else None
            y_lsl = float(sp["LSL"]) if sp.get("LSL") is not None else None

        has_any_nominal_outside = False
        cat_idx_map = {c: i for i, c in enumerate(x_categories)} if x_categories else {}
        gx_code_map = {lbl: idx for idx, lbl in enumerate(gx_lbls)}
        gy_code_map = {lbl: idx for idx, lbl in enumerate(gy_lbls)}

        # Pre-fetch full numeric/coded columns from ColumnarTable ONCE for zero-overhead panel slicing
        x_codes_act: np.ndarray | None = None
        x_num_act: np.ndarray | None = None
        if x_col and x_col in tbl:
            if x_categories:
                raw_xc, raw_xl = tbl.get_codes(x_col)
                remap = np.array([cat_idx_map.get(lbl, -1) for lbl in raw_xl], dtype=np.int64)
                raw_xc_mapped = np.where(raw_xc >= 0, remap[np.clip(raw_xc, 0, max(0, len(remap) - 1))], -1)
                x_codes_act = raw_xc_mapped if active_idx.size == tbl.n_rows else raw_xc_mapped[active_idx]
            else:
                xn_all = tbl.get_numeric(x_col)
                x_num_act = xn_all if active_idx.size == tbl.n_rows else xn_all[active_idx]

        y_num_act: np.ndarray | None = None
        y_codes_act: np.ndarray | None = None
        y_categories: list[str] = []
        if y_col and y_col in tbl:
            if self._model.column_types.get(y_col) != "Numeric":
                y_codes_act, y_categories = _fast_col_codes(y_col)
            else:
                yn_all = tbl.get_numeric(y_col)
                y_num_act = yn_all if active_idx.size == tbl.n_rows else yn_all[active_idx]

        ov_codes_act, ov_lbls = _fast_col_codes(ov_col)
        col_codes_act, col_lbls = _fast_col_codes(col_col)
        col_num_act: np.ndarray | None = None
        if col_col and col_col in tbl and self._model.column_types.get(col_col) == "Numeric":
            cn_all = tbl.get_numeric(col_col)
            col_num_act = cn_all if active_idx.size == tbl.n_rows else cn_all[active_idx]

        sn_codes_act, sn_lbls = _fast_col_codes(self._model.sn_column if self._model.sn_column and self._model.sn_column in tbl else None)
        size_col = self._extra_zones.get("Size")
        size_num_act: np.ndarray | None = None
        if size_col and size_col in tbl and self._model.column_types.get(size_col) == "Numeric":
            sn_all = tbl.get_numeric(size_col)
            size_num_act = sn_all if active_idx.size == tbl.n_rows else sn_all[active_idx]

        # Precompute shared global auto-ylim ONCE before panel loop so sharey=True never shifts FixedLocator
        shared_auto_ylim: tuple[float, float] | None = None
        if (
            not y_categories
            and self._y_axis_settings.minimum is None
            and self._y_axis_settings.maximum is None
            and not (set(self._active_elements) & {"Pie", "Treemap", "Histogram", "CDF"})
            and y_num_act is not None
        ):
            fin_yg = y_num_act[np.isfinite(y_num_act)]
            bounds_y: list[float] = []
            if fin_yg.size:
                bounds_y.extend([float(np.min(fin_yg)), float(np.max(fin_yg))])
            if y_lsl is not None:
                bounds_y.append(float(y_lsl))
            if y_usl is not None:
                bounds_y.append(float(y_usl))
            if x_categories and self._model.specs_by_col:
                specs_map = self._model.specs_by_col
                for cat in x_categories:
                    sp_cat = specs_map.get(cat)
                    if not sp_cat:
                        continue
                    for lim_key in ("LSL", "USL"):
                        lim_v = sp_cat.get(lim_key)
                        if lim_v is not None and np.isfinite(float(lim_v)):
                            bounds_y.append(float(lim_v))
            if bounds_y:
                ylo_g, yhi_g = min(bounds_y), max(bounds_y)
                yspan_g = yhi_g - ylo_g
                ypad_g = 0.14 * yspan_g if yspan_g > 1e-12 else 0.5
                if self._y_axis_settings.reverse_order:
                    shared_auto_ylim = (yhi_g + ypad_g, ylo_g - ypad_g)
                else:
                    shared_auto_ylim = (ylo_g - ypad_g, yhi_g + ypad_g)

        pending_nominal_rows: list[tuple[Any, list[tuple[float, str]], str]] = []
        global_ylim_lo: float | None = None
        global_ylim_hi: float | None = None

        # Shared JMP Blue-Gray-Red Heatmap colormap & global Z scale across facets
        hm_mesh_ref: Any = None
        hm_cbar_label: str = ""
        hm_cmap = LinearSegmentedColormap.from_list("JMP Blue-Gray-Red", JMP_COLORMAP_STOPS).with_extremes(
            bad=(0.0, 0.0, 0.0, 0.0)
        )
        hm_global_vmin: float | None = None
        hm_global_vmax: float | None = None
        if "Heatmap" in self._active_elements or "Hexbin" in self._active_elements:
            if col_num_act is not None:
                fin_cz = col_num_act[np.isfinite(col_num_act)]
                if fin_cz.size:
                    hm_global_vmin, hm_global_vmax = float(np.min(fin_cz)), float(np.max(fin_cz))
                    hm_cbar_label = self._display_col(col_col or "Value")
            elif x_categories and y_num_act is not None and not y_categories:
                fin_yz = y_num_act[np.isfinite(y_num_act)]
                if fin_yz.size:
                    hm_global_vmin, hm_global_vmax = float(np.min(fin_yz)), float(np.max(fin_yz))
                    hm_cbar_label = self._display_col(y_col or "Value")
            if hm_global_vmin is not None and hm_global_vmax is not None and hm_global_vmax <= hm_global_vmin:
                hm_global_vmax = hm_global_vmin + 1e-6

        for r_i, gy_v in enumerate(gy_vals):
            for c_i, gx_v in enumerate(gx_vals):
                ax = axes[r_i, c_i]
                ax.set_facecolor(ax_bg)
                ax.tick_params(colors=fg_col, which="both")
                for sp in ax.spines.values():
                    sp.set_color(spine_col)
                    sp.set_linewidth(0.75)

                if gx_codes_act is None and gy_codes_act is None:
                    panel_pos = np.arange(active_idx.size, dtype=np.int64)
                    sub = active_df
                else:
                    mask_np = np.ones(active_idx.size, dtype=bool)
                    if gx_v is not None and gx_codes_act is not None:
                        mask_np &= gx_codes_act == gx_code_map.get(gx_v, -2)
                    if gy_v is not None and gy_codes_act is not None:
                        mask_np &= gy_codes_act == gy_code_map.get(gy_v, -2)
                    panel_pos = np.flatnonzero(mask_np)
                    sub = active_df.iloc[panel_pos]

                if panel_pos.size > 0:
                    if x_col and x_col in tbl:
                        if x_categories and x_codes_act is not None:
                            x_codes_sub = x_codes_act[panel_pos]
                            xv_all = np.where(x_codes_sub >= 0, x_codes_sub.astype(float), np.nan)
                        elif x_num_act is not None:
                            x_codes_sub = np.empty(0, dtype=np.int64)
                            xv_all = x_num_act[panel_pos]
                        else:
                            x_codes_sub = np.empty(0, dtype=np.int64)
                            xv_all = np.arange(panel_pos.size, dtype=float)
                    else:
                        x_codes_sub = np.empty(0, dtype=np.int64)
                        xv_all = np.arange(panel_pos.size, dtype=float)

                    if y_categories and y_codes_act is not None:
                        y_codes_sub = y_codes_act[panel_pos]
                        yv_all = np.where(y_codes_sub >= 0, y_codes_sub.astype(float), np.nan)
                    else:
                        y_codes_sub = np.empty(0, dtype=np.int64)
                        yv_all = y_num_act[panel_pos] if y_num_act is not None else np.arange(panel_pos.size, dtype=float)
                    elems = set(self._active_elements)

                    # Pre-group yv_all by x_codes_sub in O(N) for categorical plots
                    def _group_y_by_cat(y_vec: np.ndarray, mask_extra: np.ndarray | None = None) -> tuple[list[np.ndarray], list[int]]:
                        n_c = len(x_categories)
                        valid_m = (x_codes_sub >= 0) & (x_codes_sub < n_c) & np.isfinite(y_vec)
                        if mask_extra is not None:
                            valid_m &= mask_extra
                        xc_v = x_codes_sub[valid_m]
                        yv_v = y_vec[valid_m]
                        if xc_v.size == 0:
                            return [], []
                        ord_c = np.argsort(xc_v, kind="mergesort")
                        xc_s = xc_v[ord_c]
                        yv_s = yv_v[ord_c]
                        splits = np.flatnonzero(np.diff(xc_s)) + 1
                        starts = np.concatenate(([0], splits))
                        ends = np.concatenate((splits, [len(xc_s)]))
                        groups = [yv_s[s:e] for s, e in zip(starts, ends)]
                        pos = [int(xc_s[s]) for s in starts]
                        return groups, pos

                    def _cat_means_and_se(y_vec: np.ndarray, mask_extra: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
                        n_c = len(x_categories)
                        valid_m = (x_codes_sub >= 0) & (x_codes_sub < n_c) & np.isfinite(y_vec)
                        if mask_extra is not None:
                            valid_m &= mask_extra
                        means = np.full(n_c, np.nan, dtype=float)
                        ses = np.zeros(n_c, dtype=float)
                        if not np.any(valid_m):
                            return means, ses
                        xc_v = x_codes_sub[valid_m]
                        yv_v = y_vec[valid_m]
                        cnt = np.bincount(xc_v, minlength=n_c)
                        sums = np.bincount(xc_v, weights=yv_v, minlength=n_c)
                        nz = cnt > 0
                        means[nz] = sums[nz] / cnt[nz]
                        if np.any(cnt > 1):
                            diff_sq = (yv_v - means[xc_v]) ** 2
                            ss = np.bincount(xc_v, weights=diff_sq, minlength=n_c)
                            gt1 = cnt > 1
                            ses[gt1] = np.sqrt(ss[gt1] / (cnt[gt1] - 1.0)) / np.sqrt(cnt[gt1])
                        return means, ses

                    # Pie / Treemap (standalone categorical summaries)
                    if "Pie" in elems and x_categories:
                        groups_p, pos_p = _group_y_by_cat(np.abs(yv_all))
                        pos_pairs = [(x_categories[p], float(np.sum(g)) if np.sum(g) > 0 else 1.0) for p, g in zip(pos_p, groups_p)]
                        if pos_pairs:
                            p_cols = [color_map.get(c, _JMP_PALETTE[idx % len(_JMP_PALETTE)]) for idx, (c, _) in enumerate(pos_pairs)]
                            ax.pie([v for _, v in pos_pairs], colors=p_cols, startangle=90, counterclock=False, wedgeprops={"edgecolor": "#222222", "linewidth": 0.7})
                            ax.set_aspect("equal")
                    elif "Treemap" in elems and x_categories:
                        n_c = len(x_categories)
                        n_cols_t = max(1, int(math.ceil(math.sqrt(n_c))))
                        n_rows_t = max(1, int(math.ceil(n_c / n_cols_t)))
                        w_t, h_t = 1.0 / n_cols_t, 1.0 / n_rows_t
                        for idx_t, cat_t in enumerate(x_categories):
                            rt, ct = divmod(idx_t, n_cols_t)
                            x0_t, y0_t = ct * w_t, 1.0 - (rt + 1) * h_t
                            c_hex_t = color_map.get(cat_t, _JMP_PALETTE[idx_t % len(_JMP_PALETTE)])
                            ax.add_patch(Rectangle((x0_t, y0_t), w_t, h_t, facecolor=c_hex_t, edgecolor="#ffffff", linewidth=1.2, alpha=0.85))
                            ax.text(x0_t + w_t * 0.5, y0_t + h_t * 0.90, str(cat_t), ha="center", va="top", fontsize=lbl_fs, fontweight="bold", color="#1f2328")
                        ax.set_xlim(0.0, 1.0)
                        ax.set_ylim(0.0, 1.0)
                        ax.set_xticks([])
                        ax.set_yticks([])
                    elif "Mosaic" in elems and x_categories:
                        # JMP-style proportional stacked Mosaic plot
                        xc_m = x_codes_sub
                        valid_xm = (xc_m >= 0) & (xc_m < len(x_categories))
                        if np.any(valid_xm):
                            if col_col and col_codes_act is not None:
                                seg_codes_all = col_codes_act[panel_pos]
                                seg_lbls = list(col_lbls)
                            elif y_categories and y_codes_sub.size == panel_pos.size:
                                seg_codes_all = y_codes_sub
                                seg_lbls = list(y_categories)
                            else:
                                seg_codes_all = np.zeros(panel_pos.size, dtype=np.int64)
                                seg_lbls = [y_col or "All"]
                            xc_v = xc_m[valid_xm]
                            sc_v = seg_codes_all[valid_xm]
                            col_counts = np.bincount(xc_v, minlength=len(x_categories)).astype(float)
                            total_cnt = max(1.0, float(np.sum(col_counts)))
                            x_cursor = 0.0
                            x_centers_m: list[float] = []
                            x_names_m: list[str] = []
                            for ci, cat_name in enumerate(x_categories):
                                c_n = col_counts[ci]
                                if c_n <= 0:
                                    continue
                                w_c = c_n / total_cnt
                                m_ci = (xc_v == ci) & (sc_v >= 0)
                                s_ids = sc_v[m_ci]
                                y_cursor = 0.0
                                if s_ids.size > 0:
                                    uniq_s, cnt_s = np.unique(s_ids, return_counts=True)
                                    denom_s = float(np.sum(cnt_s))
                                    for sid, scn in zip(uniq_s, cnt_s):
                                        h_s = float(scn) / denom_s
                                        s_lbl = seg_lbls[int(sid)] if 0 <= int(sid) < len(seg_lbls) else str(sid)
                                        s_hex = color_map.get(s_lbl, _JMP_PALETTE[int(sid) % len(_JMP_PALETTE)])
                                        ax.add_patch(Rectangle((x_cursor, y_cursor), w_c, h_s, facecolor=s_hex, edgecolor="#ffffff", linewidth=1.0, alpha=0.88))
                                        y_cursor += h_s
                                x_centers_m.append(x_cursor + w_c * 0.5)
                                x_names_m.append(cat_name)
                                x_cursor += w_c
                            ax.set_xlim(0.0, 1.0)
                            ax.set_ylim(0.0, 1.0)
                            ax.set_xticks(x_centers_m, x_names_m, fontsize=tick_fs)
                            ax.set_yticks([0.0, 0.25, 0.5, 0.75, 1.0], ["0.0", "0.25", "0.50", "0.75", "1.0"], fontsize=tick_fs)
                    else:
                        # 1. Histogram
                        if "Histogram" in elems:
                            if x_categories and y_col:
                                groups_h, pos_h = _group_y_by_cat(yv_all)
                                for xi, vals_c in zip(pos_h, groups_h):
                                    if vals_c.size < 2:
                                        continue
                                    cnts, edgs = histogram_bins(vals_c, rule="sturges")
                                    cmax = float(np.max(cnts)) if cnts.size else 1.0
                                    if cmax > 0:
                                        w_bars = (cnts / cmax) * 0.76
                                        ys_c = 0.5 * (edgs[:-1] + edgs[1:])
                                        hs = np.diff(edgs)
                                        ax.barh(ys_c, w_bars, height=hs * 0.92, left=xi - 0.38, color="#a9c9c2", edgecolor="#5c7d76", linewidth=0.65, zorder=2)
                                for xi in range(len(x_categories) - 1):
                                    ax.axvline(xi + 0.5, color="#cbd5e1", linewidth=0.7, zorder=1)
                            else:
                                target_v = yv_all if (y_col and not x_col) else xv_all
                                cnts, edgs = histogram_bins(target_v, rule="fd")
                                widths_b = np.diff(edgs)
                                centers_b = 0.5 * (edgs[:-1] + edgs[1:])
                                ax.bar(centers_b, cnts, width=widths_b * 0.92, color="#a9c9c2", edgecolor="#5c7d76", linewidth=0.7, zorder=2)

                        # 2. Bar & Area
                        if "Bar" in elems:
                            if x_categories:
                                means_b, _ = _cat_means_and_se(yv_all)
                                means_b = np.where(np.isfinite(means_b), means_b, 0.0)
                                ax.bar(np.arange(len(x_categories)), means_b, width=0.52, color="#5b79c6", edgecolor="#365187", linewidth=0.6, zorder=3)
                            else:
                                fin_b = yv_all[np.isfinite(yv_all)]
                                if fin_b.size:
                                    ax.bar([0.0], [float(np.mean(fin_b))], width=0.45, color="#5b79c6", edgecolor="#365187", linewidth=0.6, zorder=3)

                        if "Area" in elems:
                            if x_categories:
                                means_a, _ = _cat_means_and_se(yv_all)
                                fin_a = np.isfinite(means_a)
                                if np.any(fin_a):
                                    xs_a = np.arange(len(x_categories))[fin_a]
                                    ys_a = means_a[fin_a]
                                    y_bot = float(np.nanmin(yv_all)) - 0.2 * max(1e-6, float(np.nanmax(yv_all) - np.nanmin(yv_all))) if np.any(np.isfinite(yv_all)) else 0.0
                                    ax.fill_between(xs_a, y_bot, ys_a, color="#7894d4", alpha=0.82, zorder=3)
                                    ax.plot(xs_a, ys_a, color="#365187", linewidth=1.4, zorder=4)
                            else:
                                fin_a = np.isfinite(xv_all) & np.isfinite(yv_all)
                                if np.any(fin_a):
                                    xa, ya = xv_all[fin_a], yv_all[fin_a]
                                    ord_a = np.argsort(xa)
                                    xa, ya = xa[ord_a], ya[ord_a]
                                    y_bot = float(np.min(ya)) - 0.1 * max(1e-6, float(np.max(ya) - np.min(ya)))
                                    ax.fill_between(xa, y_bot, ya, color="#7894d4", alpha=0.72, zorder=3)
                                    ax.plot(xa, ya, color="#365187", linewidth=1.4, zorder=4)

                        # 2b. Violin, CDF, Heatmap, Variability, Control Charts
                        if "Violin" in elems:
                            if x_categories:
                                groups_vi, pos_vi = _group_y_by_cat(yv_all)
                                v_g = [g for g in groups_vi if g.size >= 2]
                                v_p = [p for p, g in zip(pos_vi, groups_vi) if g.size >= 2]
                                if v_g:
                                    vp = ax.violinplot(v_g, positions=v_p, widths=0.65, showmeans=True, showmedians=True, showextrema=False)
                                    for body in vp["bodies"]:
                                        body.set_facecolor("#7fa8e8")
                                        body.set_edgecolor("#365187")
                                        body.set_alpha(0.65)
                            else:
                                fin_vi = yv_all[np.isfinite(yv_all)]
                                if fin_vi.size >= 2:
                                    vp = ax.violinplot([fin_vi], positions=[0], widths=0.5, showmeans=True, showmedians=True)
                                    for body in vp["bodies"]:
                                        body.set_facecolor("#7fa8e8")
                                        body.set_edgecolor("#365187")
                                        body.set_alpha(0.65)

                        if "CDF" in elems:
                            target_cdf = yv_all if (y_col and y_num_act is not None) else xv_all
                            cx_cdf, cy_cdf = empirical_cdf(target_cdf)
                            if cx_cdf.size:
                                ax.plot(cx_cdf, cy_cdf, color="#3b6fd8", linewidth=1.8, zorder=5)

                        if "Heatmap" in elems:
                            cell_edge = "#334155" if is_dark else "#e2e8f0"
                            if x_categories and y_categories and y_codes_sub.size == panel_pos.size:
                                # Mode C1: Categorical X x Categorical Y (JMP Factor Matrix Heatmap)
                                nx_m, ny_m = len(x_categories), len(y_categories)
                                z_src = col_num_act[panel_pos] if col_num_act is not None else None
                                sum_g = np.zeros((ny_m, nx_m), dtype=np.float64)
                                cnt_g = np.zeros((ny_m, nx_m), dtype=np.int64)
                                valid_m = (x_codes_sub >= 0) & (x_codes_sub < nx_m) & (y_codes_sub >= 0) & (y_codes_sub < ny_m)
                                if z_src is not None:
                                    valid_m &= np.isfinite(z_src)
                                    np.add.at(sum_g, (y_codes_sub[valid_m], x_codes_sub[valid_m]), z_src[valid_m])
                                    np.add.at(cnt_g, (y_codes_sub[valid_m], x_codes_sub[valid_m]), 1)
                                    grid_hm = np.where(cnt_g > 0, sum_g / np.maximum(cnt_g, 1), np.nan)
                                    hm_cbar_label = hm_cbar_label or self._display_col(col_col or "Mean")
                                else:
                                    np.add.at(cnt_g, (y_codes_sub[valid_m], x_codes_sub[valid_m]), 1)
                                    grid_hm = np.where(cnt_g > 0, cnt_g.astype(float), np.nan)
                                    hm_cbar_label = hm_cbar_label or "Count"
                                xe_m = np.arange(nx_m + 1, dtype=float) - 0.5
                                ye_m = np.arange(ny_m + 1, dtype=float) - 0.5
                                fin_g = grid_hm[np.isfinite(grid_hm)]
                                if fin_g.size:
                                    vmin_m = hm_global_vmin if hm_global_vmin is not None else float(np.min(fin_g))
                                    vmax_m = hm_global_vmax if hm_global_vmax is not None else float(np.max(fin_g))
                                    if vmax_m <= vmin_m:
                                        vmax_m = vmin_m + 1e-6
                                    mesh = ax.pcolormesh(
                                        xe_m, ye_m, np.ma.masked_invalid(grid_hm),
                                        cmap=hm_cmap, vmin=vmin_m, vmax=vmax_m,
                                        edgecolors=cell_edge, linewidth=0.65, shading="flat", zorder=2,
                                    )
                                    hm_mesh_ref = mesh
                                    if nx_m * ny_m <= 180:
                                        cell_fs = max(6.5, min(9.0, tick_fs - 0.2))
                                        for ri in range(ny_m):
                                            for ci in range(nx_m):
                                                vv = grid_hm[ri, ci]
                                                if np.isfinite(vv):
                                                    txt_v = f"{vv:.3g}" if z_src is not None else f"{int(vv)}"
                                                    norm_v = (vv - vmin_m) / max(1e-9, vmax_m - vmin_m)
                                                    tc_c = "#ffffff" if (norm_v < 0.22 or norm_v > 0.78) else "#0f172a"
                                                    ax.text(ci, ri, txt_v, ha="center", va="center", fontsize=cell_fs, fontweight="bold", color=tc_c, zorder=4)
                            elif x_categories and not y_categories:
                                # Mode C2: Categorical X x Numeric Y (JMP vertical binned strips colored by Color or density)
                                fin_hm = np.isfinite(xv_all) & np.isfinite(yv_all)
                                if np.count_nonzero(fin_hm) >= 1:
                                    nx_m = len(x_categories)
                                    ny_m = max(6, min(20, int(np.sqrt(max(16, np.count_nonzero(fin_hm)) / max(1, nx_m))) * 2))
                                    yv_f = yv_all[fin_hm]
                                    xc_f = x_codes_sub[fin_hm]
                                    y_lo_h, y_hi_h = float(np.min(yv_f)), float(np.max(yv_f))
                                    if y_hi_h <= y_lo_h:
                                        y_lo_h -= 0.5
                                        y_hi_h += 0.5
                                    xe_m = np.arange(nx_m + 1, dtype=float) - 0.5
                                    ye_m = np.linspace(y_lo_h, y_hi_h, ny_m + 1)
                                    z_src = col_num_act[panel_pos][fin_hm] if col_num_act is not None else None
                                    if z_src is not None:
                                        grid_hm = bin_xyz_to_grid(xc_f.astype(float), yv_f, z_src, xe_m, ye_m)
                                        hm_cbar_label = hm_cbar_label or self._display_col(col_col or "Value")
                                    else:
                                        H_cnt, _, _ = np.histogram2d(yv_f, xc_f.astype(float), bins=[ye_m, xe_m])
                                        grid_hm = np.where(H_cnt > 0, H_cnt, np.nan)
                                        hm_cbar_label = hm_cbar_label or "Count"
                                    fin_g = grid_hm[np.isfinite(grid_hm)]
                                    if fin_g.size:
                                        vmin_m = hm_global_vmin if (z_src is not None and hm_global_vmin is not None) else float(np.min(fin_g))
                                        vmax_m = hm_global_vmax if (z_src is not None and hm_global_vmax is not None) else float(np.max(fin_g))
                                        if vmax_m <= vmin_m:
                                            vmax_m = vmin_m + 1e-6
                                        mesh = ax.pcolormesh(
                                            xe_m, ye_m, np.ma.masked_invalid(grid_hm),
                                            cmap=hm_cmap, vmin=vmin_m, vmax=vmax_m,
                                            edgecolors=cell_edge, linewidth=0.55, shading="flat", zorder=2,
                                        )
                                        hm_mesh_ref = mesh
                            else:
                                # Mode A/B: Continuous X x Continuous Y (Flatness Heatmap binned XYZ or 2D Density)
                                fin_hm = np.isfinite(xv_all) & np.isfinite(yv_all)
                                if np.count_nonzero(fin_hm) >= 2:
                                    xf = xv_all[fin_hm]
                                    yf = yv_all[fin_hm]
                                    n_fin = int(xf.size)
                                    ux = int(np.unique(np.round(xf, 6)).size)
                                    uy = int(np.unique(np.round(yf, 6)).size)
                                    nx_b = max(6, min(20, ux if ux <= 16 else int(round(math.sqrt(n_fin / 2.5) * 1.2))))
                                    ny_b = max(6, min(16, uy if uy <= 16 else int(round(math.sqrt(n_fin / 2.5)))))
                                    xe_h, ye_h = _default_bin_edges(xf, yf, "Generic", nx_bins=nx_b, ny_bins=ny_b)
                                    z_src = col_num_act[panel_pos][fin_hm] if col_num_act is not None else None
                                    if z_src is not None:
                                        grid_hm = bin_xyz_to_grid(xf, yf, z_src, xe_h, ye_h)
                                        hm_cbar_label = hm_cbar_label or self._display_col(col_col or "Z Height")
                                    else:
                                        H_cnt, _, _ = np.histogram2d(yf, xf, bins=[ye_h, xe_h])
                                        grid_hm = np.where(H_cnt > 0, H_cnt, np.nan)
                                        hm_cbar_label = hm_cbar_label or "Count"
                                    fin_g = grid_hm[np.isfinite(grid_hm)]
                                    if fin_g.size:
                                        vmin_m = hm_global_vmin if (z_src is not None and hm_global_vmin is not None) else float(np.min(fin_g))
                                        vmax_m = hm_global_vmax if (z_src is not None and hm_global_vmax is not None) else float(np.max(fin_g))
                                        if vmax_m <= vmin_m:
                                            vmax_m = vmin_m + 1e-6
                                        mesh = ax.pcolormesh(
                                            xe_h, ye_h, np.ma.masked_invalid(grid_hm),
                                            cmap=hm_cmap, vmin=vmin_m, vmax=vmax_m,
                                            edgecolors=cell_edge, linewidth=0.55, shading="flat", zorder=2,
                                        )
                                        hm_mesh_ref = mesh
                                        g_ny, g_nx = grid_hm.shape
                                        if g_nx * g_ny <= 120:
                                            xc_h = 0.5 * (xe_h[:-1] + xe_h[1:])
                                            yc_h = 0.5 * (ye_h[:-1] + ye_h[1:])
                                            cell_fs = max(6.2, min(8.2, tick_fs - 0.6))
                                            for ri in range(g_ny):
                                                for ci in range(g_nx):
                                                    vv = grid_hm[ri, ci]
                                                    if np.isfinite(vv):
                                                        txt_v = f"{vv:.3g}" if z_src is not None else f"{int(vv)}"
                                                        norm_v = (vv - vmin_m) / max(1e-9, vmax_m - vmin_m)
                                                        tc_c = "#ffffff" if (norm_v < 0.22 or norm_v > 0.78) else "#0f172a"
                                                        ax.text(xc_h[ci], yc_h[ri], txt_v, ha="center", va="center", fontsize=cell_fs, color=tc_c, zorder=4)

                        if "Hexbin" in elems:
                            fin_hb = np.isfinite(xv_all) & np.isfinite(yv_all)
                            if np.count_nonzero(fin_hb) >= 2:
                                xf_hb = xv_all[fin_hb]
                                yf_hb = yv_all[fin_hb]
                                gs_hb = 22
                                cx_hb, cy_hb, cnt_hb = hexbin_aggregate(xf_hb, yf_hb, gridsize=gs_hb)
                                if cx_hb.size:
                                    x_span_hb = max(1e-9, float(np.max(xf_hb) - np.min(xf_hb)))
                                    dx_hb = x_span_hb / gs_hb
                                    rad_hb = dx_hb / math.sqrt(3.0)
                                    patches_hb = [
                                        RegularPolygon((float(cx), float(cy)), numVertices=6, radius=rad_hb, orientation=0.0)
                                        for cx, cy in zip(cx_hb, cy_hb)
                                    ]
                                    pc_hb = PatchCollection(
                                        patches_hb,
                                        cmap=hm_cmap,
                                        edgecolors="#334155" if is_dark else "#e2e8f0",
                                        linewidths=0.45,
                                        zorder=2,
                                    )
                                    pc_hb.set_array(cnt_hb.astype(float))
                                    c_min_hb = float(np.min(cnt_hb))
                                    c_max_hb = float(np.max(cnt_hb))
                                    if c_max_hb <= c_min_hb:
                                        c_max_hb = c_min_hb + 1.0
                                    pc_hb.set_clim(c_min_hb, c_max_hb)
                                    ax.add_collection(pc_hb)
                                    ax.autoscale_view()
                                    hm_mesh_ref = pc_hb
                                    hm_cbar_label = hm_cbar_label or "Count"

                        if "Variability" in elems:
                            hier = []
                            if x_categories:
                                hier.append(x_codes_sub)
                            elif x_col and x_col in tbl:
                                hx_c, _ = tbl.get_codes(x_col)
                                hier.append(hx_c[active_idx[panel_pos]])
                            if not hier:
                                hier.append(np.zeros(len(yv_all), dtype=np.int32))
                            vres = variability_stats(yv_all, hier)
                            if len(vres.cell_means):
                                cx_v = np.arange(len(vres.cell_means), dtype=float)
                                ax.vlines(cx_v, vres.cell_mins, vres.cell_maxs, color="#64748b", linewidth=1.3, zorder=3)
                                ax.plot(cx_v, vres.cell_means, color="#365187", marker="D", markersize=4.5, linewidth=1.5, zorder=5)
                                if np.isfinite(vres.grand_mean):
                                    ax.axhline(vres.grand_mean, color="#2f8f5b", linestyle="--", linewidth=1.1, zorder=4)

                        if "Control Chart (Xbar-R)" in elems:
                            sg_arr = x_codes_sub if (x_categories and x_codes_sub.size == yv_all.size) else None
                            xr = xbar_r_chart(yv_all, subgroups=sg_arr, subgroup_size=5)
                            if len(xr.xbar):
                                gx_i = np.arange(len(xr.xbar), dtype=float)
                                ax.plot(gx_i, xr.xbar, color="#3b6fd8", marker="o", markersize=3.8, linewidth=1.3, zorder=4)
                                if np.any(xr.xbar_ooc):
                                    ax.scatter(gx_i[xr.xbar_ooc], xr.xbar[xr.xbar_ooc], color="#dc2626", s=34, zorder=6)
                                for val_c, col_c, ls_c in ((xr.xbar_ucl, "#dc2626", "--"), (xr.xbar_cl, "#2f8f5b", "-"), (xr.xbar_lcl, "#dc2626", "--")):
                                    if np.isfinite(val_c):
                                        ax.axhline(float(val_c), color=col_c, linestyle=ls_c, linewidth=1.1, zorder=3)

                        if "Control Chart (I-MR)" in elems:
                            imr = imr_chart(yv_all)
                            if len(imr.individuals):
                                gx_i = np.arange(len(imr.individuals), dtype=float)
                                ax.plot(gx_i, imr.individuals, color="#3b6fd8", linewidth=1.2, zorder=4)
                                if np.any(imr.i_ooc):
                                    ax.scatter(gx_i[imr.i_ooc], imr.individuals[imr.i_ooc], color="#dc2626", s=30, zorder=6)
                                for val_c, col_c, ls_c in ((imr.i_ucl, "#dc2626", "--"), (imr.i_cl, "#2f8f5b", "-"), (imr.i_lcl, "#dc2626", "--")):
                                    if np.isfinite(val_c):
                                        ax.axhline(float(val_c), color=col_c, linestyle=ls_c, linewidth=1.1, zorder=3)

                        # 3. Contour & Ellipse
                        if "Contour" in elems:
                            if x_categories:
                                groups_v, pos_v = _group_y_by_cat(yv_all)
                                v_groups = [g for g in groups_v if g.size >= 3]
                                v_pos = [p for p, g in zip(pos_v, groups_v) if g.size >= 3]
                                if v_groups:
                                    parts = ax.violinplot(v_groups, positions=v_pos, widths=0.65, showmeans=False, showmedians=False, showextrema=False)
                                    for body in parts["bodies"]:
                                        body.set_facecolor("#a8c4ec")
                                        body.set_edgecolor("#7fa8e8")
                                        body.set_alpha(0.68)
                            else:
                                gx2, gy2, Z2 = kde_2d(xv_all, yv_all, grid_size=48)
                                if np.max(Z2) > 0:
                                    ax.contourf(gx2, gy2, Z2, levels=10, cmap="Blues", alpha=0.55, zorder=2)

                        if "Ellipse" in elems:
                            fin_e = np.isfinite(xv_all) & np.isfinite(yv_all)
                            xe, ye = xv_all[fin_e], yv_all[fin_e]
                            if xe.size >= 3:
                                mx_e, my_e = float(np.mean(xe)), float(np.mean(ye))
                                cov_e = np.cov(xe, ye)
                                if cov_e.shape == (2, 2) and np.all(np.isfinite(cov_e)):
                                    ev, evec = np.linalg.eigh(cov_e)
                                    ev = np.maximum(ev, 1e-12)
                                    th = np.linspace(0.0, 2.0 * np.pi, 160)
                                    pts_e = evec @ (np.sqrt(4.60517 * ev)[:, None] * np.vstack([np.cos(th), np.sin(th)]))
                                    ax.fill(mx_e + pts_e[0], my_e + pts_e[1], facecolor="#93b4eb", alpha=0.45, edgecolor="#4a7fd4", linewidth=1.1, zorder=3)

                        # 4. Box Plot (exact JMP style: narrow white #1F5AA6 boxes, no caps, crisp solid blue outliers)
                        if "Box Plot" in elems:
                            show_outliers_bx = self.chk_box_outliers.isChecked()
                            box_style_mode = self.cb_box_style.currentText()
                            box_wp = float(self.sp_box_width_prop.value())
                            box_fc_jmp = ("#1e3a5f" if is_dark else "#DCE7F7") if box_style_mode == "Solid" else ax_bg
                            if not x_categories:
                                fin_bx = yv_all[np.isfinite(yv_all)]
                                if fin_bx.size:
                                    w_single = 0.42 if box_wp <= 0.01 else min(0.78, max(0.16, 0.78 * box_wp))
                                    draw_batched_boxplot(
                                        ax, [fin_bx], [0.0], w_single,
                                        box_fc=box_fc_jmp, box_ec=jmp_box_blue, box_lw=0.80,
                                        med_color=jmp_box_blue, med_lw=1.0, whisker_color=jmp_box_blue, whisker_lw=0.72,
                                        flier_color=jmp_box_blue, flier_ms=3.2, flier_alpha=0.92,
                                        show_caps=False, show_outliers=show_outliers_bx, zorder=3,
                                    )
                            else:
                                n_cats = len(x_categories)
                                if box_wp <= 0.01:
                                    box_w = min(0.46, max(0.24, 14.0 / max(12, n_cats)))
                                else:
                                    box_w = min(0.78, max(0.16, 0.78 * box_wp))
                                flier_ms = 2.6 if n_cats > 40 else (3.0 if n_cats > 18 else 3.4)
                                # Group by Overlay (low-card, e.g. Pass/Fail in JMP Image 2) else Color (low-card)
                                bx_codes_act: np.ndarray | None = None
                                bx_lbls: list[str] = []
                                if ov_col and ov_codes_act is not None and len(ov_lbls) <= 12:
                                    bx_codes_act, bx_lbls = ov_codes_act, ov_lbls
                                elif col_col and col_codes_act is not None and len(col_lbls) <= 12:
                                    bx_codes_act, bx_lbls = col_codes_act, col_lbls

                                if bx_codes_act is not None:
                                    b_codes_sub = bx_codes_act[panel_pos]
                                    present_ids = np.unique(b_codes_sub[b_codes_sub >= 0])
                                    present_names = {bx_lbls[int(i)] for i in present_ids}
                                    active_b_vals = (
                                        sorted(present_names)
                                        if not has_pass_fail
                                        else ([cv for cv in color_map if cv in present_names] or sorted(present_names))
                                    )
                                    b_name_to_id = {lbl: idx for idx, lbl in enumerate(bx_lbls)}
                                    ge3_entries: list[tuple[str, list[np.ndarray], list[int]]] = []
                                    all_entries: list[tuple[str, list[np.ndarray], list[int]]] = []
                                    for cv in active_b_vals:
                                        cid = b_name_to_id.get(cv, -2)
                                        cm_mask = b_codes_sub == cid
                                        groups_c, pos_c_raw = _group_y_by_cat(yv_all, cm_mask)
                                        if groups_c:
                                            all_entries.append((cv, groups_c, pos_c_raw))
                                            g3 = [(g, p) for g, p in zip(groups_c, pos_c_raw) if g.size >= 3]
                                            if g3:
                                                ge3_entries.append((cv, [t[0] for t in g3], [t[1] for t in g3]))
                                    # Keep only groups with >=3 samples/cat so N=1 Fail never draws flat boxes or fake Pass outliers
                                    draw_entries = ge3_entries if ge3_entries else all_entries
                                    k_c = max(1, len(draw_entries))
                                    if k_c >= 2 and not has_pass_fail and box_wp <= 0.01:
                                        grp_span = 0.72
                                        step_c = grp_span / k_c
                                        sub_w = step_c * 0.78
                                    else:
                                        sub_w = box_w if k_c == 1 else (box_w / k_c) * 0.85
                                        step_c = 0.0 if k_c == 1 else (box_w / k_c)
                                    for gi, (cv, groups_c, pos_c_raw) in enumerate(draw_entries):
                                        offset = 0.0 if k_c == 1 else (gi - (k_c - 1) / 2.0) * step_c
                                        c_hex = jmp_box_blue if has_pass_fail else color_map.get(cv, jmp_box_blue)
                                        pos_c = [p + offset for p in pos_c_raw]
                                        fc_use = box_fc_jmp if (has_pass_fail or box_style_mode != "Solid") else c_hex
                                        alpha_use = 0.25 if (not has_pass_fail and box_style_mode == "Solid") else 1.0
                                        draw_batched_boxplot(
                                            ax, groups_c, pos_c, sub_w,
                                            box_fc=fc_use,
                                            box_ec=c_hex,
                                            box_alpha=alpha_use,
                                            box_lw=0.78 if k_c == 1 else 0.72,
                                            med_color=c_hex, med_lw=0.92,
                                            whisker_color=c_hex, whisker_lw=0.68,
                                            flier_color=c_hex, flier_ms=flier_ms if k_c == 1 else max(2.8, flier_ms), flier_alpha=0.95,
                                            show_caps=False, show_outliers=show_outliers_bx, zorder=3,
                                        )
                                else:
                                    groups_x, pos_x = _group_y_by_cat(yv_all)
                                    if groups_x:
                                        draw_batched_boxplot(
                                            ax, groups_x, pos_x, box_w,
                                            box_fc=box_fc_jmp, box_ec=jmp_box_blue, box_alpha=1.0, box_lw=0.78,
                                            med_color=jmp_box_blue, med_lw=0.95,
                                            whisker_color=jmp_box_blue, whisker_lw=0.70,
                                            flier_color=jmp_box_blue, flier_ms=flier_ms, flier_alpha=0.92,
                                            show_caps=False, show_outliers=show_outliers_bx, zorder=3,
                                        )

                        # 5. Line of Fit
                        if "Line of Fit" in elems:
                            if x_categories:
                                means_f, _ = _cat_means_and_se(yv_all)
                                for xi in range(len(x_categories)):
                                    mv = means_f[xi]
                                    if np.isfinite(mv):
                                        ax.plot([xi - 0.28, xi + 0.28], [mv, mv], color="#3b6fd8", linewidth=2.2, zorder=6)
                            else:
                                ols = ols_linear(xv_all, yv_all)
                                if ols.x_line.size >= 2:
                                    ax.plot(ols.x_line, ols.y_line, color="#3b6fd8", linewidth=2.0, zorder=6)
                                    ax.fill_between(ols.x_line, ols.ci_low, ols.ci_high, color="#3b6fd8", alpha=0.14, zorder=5)

                        # 6. Smoother (spline through category means + CI shading, or LOESS for continuous)
                        if "Smoother" in elems:
                            has_color_col = bool(col_col and col_codes_act is not None)
                            if has_color_col:
                                c_codes_sm = col_codes_act[panel_pos]
                                present_sm = np.unique(c_codes_sm[c_codes_sm >= 0])
                                sm_groups = [(col_lbls[int(cid)], c_codes_sm == cid) for cid in present_sm]
                            else:
                                sm_groups = [("Smooth", None)]
                            for g_val, g_mask in sm_groups:
                                c_hex = color_map.get(g_val, "#365187") if has_color_col else "#365187"
                                if x_categories:
                                    means_sm, ses_sm = _cat_means_and_se(yv_all, g_mask)
                                    fin_sm = np.isfinite(means_sm)
                                    if np.count_nonzero(fin_sm) >= 2:
                                        x_pts_sm = np.arange(len(x_categories))[fin_sm]
                                        sx, sy = cubic_spline_smooth(x_pts_sm, means_sm[fin_sm], n_eval=120)
                                        ax.plot(sx, sy, color=c_hex, linewidth=1.8, zorder=7)
                                        if np.any(ses_sm[fin_sm] > 0):
                                            se_interp = np.interp(sx, x_pts_sm, ses_sm[fin_sm]) * 1.96
                                            ax.fill_between(sx, sy - se_interp, sy + se_interp, color=c_hex, alpha=0.16, zorder=5)
                                else:
                                    ym = yv_all[g_mask] if g_mask is not None else yv_all
                                    xm = xv_all[g_mask] if g_mask is not None else xv_all
                                    sx, sy = loess_smooth(xm, ym)
                                    if sx.size >= 2:
                                        ax.plot(sx, sy, color=c_hex, linewidth=1.8, zorder=7)

                if panel_pos.size > 0 and "Line" in self._active_elements:
                    line_stat_mode = self.cb_line_summary_stat.currentText()
                    line_err_mode = self.cb_line_err_interval.currentText()
                    line_iv_style = self.cb_interval_style.currentText()
                    if ov_col and ov_codes_act is not None:
                        ov_codes_panel = ov_codes_act[panel_pos]
                        valid_ov_m = ov_codes_panel >= 0
                        ov_sub_pos = np.flatnonzero(valid_ov_m)
                        ov_codes_v = ov_codes_panel[ov_sub_pos]
                        unique_ov_ids, ov_inverse = np.unique(ov_codes_v, return_inverse=True)
                        n_lines = len(unique_ov_ids)
                        cs_panel = cs_codes_act[panel_pos[ov_sub_pos]] if cs_codes_act is not None else None

                        has_dup_ov_x = False
                        if x_categories and n_lines <= 20 and ov_sub_pos.size > 0:
                            xc_ov = x_codes_sub[ov_sub_pos]
                            valid_ovx = xc_ov >= 0
                            if np.any(valid_ovx):
                                pair_k_ov = ov_inverse[valid_ovx].astype(np.int64) * (len(x_categories) + 1) + xc_ov[valid_ovx]
                                has_dup_ov_x = int(np.unique(pair_k_ov).size) < int(np.count_nonzero(valid_ovx))

                        use_grouped_summary = bool(
                            x_categories
                            and line_stat_mode != "None"
                            and n_lines <= 20
                            and ("Box Plot" in self._active_elements or has_dup_ov_x)
                        )

                        if use_grouped_summary:
                            # Exact JMP Image 2 Overlay + Mean Curve: aggregate per (Overlay, X) to eliminate raw-row zigzag!
                            panel_row_ids = active_idx[panel_pos]
                            grp_items: list[tuple[int, int, str, str, np.ndarray]] = []
                            for ov_uid in unique_ov_ids:
                                ov_id_int = int(ov_uid)
                                ov_val = str(ov_lbls[ov_id_int])
                                ov_mask = ov_codes_panel == ov_id_int
                                c_hex = color_map.get(ov_val, jmp_pass_blue)
                                cf = ov_val.strip().casefold()
                                prio = 1 if (has_pass_fail and cf in {"fail", "ng", "oos"}) else 0
                                grp_items.append((prio, ov_id_int, ov_val, c_hex, ov_mask))
                            grp_items.sort(key=lambda t: (t[0], t[2]))

                            pick_units_ov: list[dict[str, Any]] = []
                            seg_x0_ov: list[np.ndarray] = []
                            seg_y0_ov: list[np.ndarray] = []
                            seg_x1_ov: list[np.ndarray] = []
                            seg_y1_ov: list[np.ndarray] = []
                            seg_uid_ov: list[np.ndarray] = []

                            xs_all_cat = np.arange(len(x_categories), dtype=float)
                            for prio, _ov_id_int, ov_val, c_hex, ov_mask in grp_items:
                                means_ln, ses_m = _cat_means_and_se(yv_all, ov_mask)
                                sds_m = np.zeros(len(x_categories), dtype=float)
                                if line_err_mode == "Std Dev":
                                    grps_sd, pos_sd = _group_y_by_cat(yv_all, ov_mask)
                                    for p_i, g_arr in zip(pos_sd, grps_sd):
                                        if g_arr.size > 1:
                                            sds_m[p_i] = float(np.std(g_arr, ddof=1))
                                if line_stat_mode == "Mean":
                                    ys_m = means_ln
                                else:
                                    ys_m = np.full(len(x_categories), np.nan, dtype=float)
                                    grps_st, pos_st = _group_y_by_cat(yv_all, ov_mask)
                                    stat_fn = {"Median": np.median, "Min": np.min, "Max": np.max}.get(line_stat_mode, np.mean)
                                    for p_i, g_arr in zip(pos_st, grps_st):
                                        if g_arr.size:
                                            ys_m[p_i] = float(stat_fn(g_arr))

                                fin_m = np.isfinite(ys_m)
                                if not np.any(fin_m):
                                    continue
                                # Connect Through missing values across X categories
                                xf_m = xs_all_cat[fin_m]
                                yf_m = ys_m[fin_m]
                                r_ids_np = panel_row_ids[ov_mask]
                                r_ids = r_ids_np.tolist()
                                r_set = set(r_ids)
                                is_sel_m = bool(has_sel and not r_set.isdisjoint(sel_rows))
                                is_fail_ov = has_pass_fail and prio > 0
                                base_lw_m = 1.80 if is_fail_ov else (1.55 if has_pass_fail else 1.35)
                                base_alpha_m = 0.98 if is_fail_ov else 0.96
                                base_z_m = 9 if is_fail_ov else 7
                                lw_m = 2.6 if is_sel_m else (0.7 if has_sel else base_lw_m)
                                alpha_m = 1.0 if is_sel_m else (0.20 if has_sel else base_alpha_m)
                                zord_m = 14 if is_sel_m else base_z_m

                                err_vec = sds_m if line_err_mode == "Std Dev" else (ses_m if line_err_mode == "Std Err" else None)
                                if err_vec is not None and np.any(err_vec[fin_m] > 0):
                                    if line_iv_style == "Band":
                                        ax.fill_between(
                                            xf_m,
                                            yf_m - err_vec[fin_m],
                                            yf_m + err_vec[fin_m],
                                            color=c_hex,
                                            alpha=0.16,
                                            zorder=4,
                                        )
                                    else:
                                        ax.errorbar(
                                            xf_m,
                                            yf_m,
                                            yerr=err_vec[fin_m],
                                            fmt="none",
                                            ecolor=c_hex,
                                            elinewidth=1.0,
                                            capsize=2.5,
                                            alpha=alpha_m * 0.85,
                                            zorder=5,
                                        )

                                lbl_m = f"{ov_col}: {ov_val}"
                                ln = ax.plot(
                                    xf_m, yf_m, color=c_hex, linewidth=lw_m, alpha=alpha_m,
                                    zorder=zord_m, antialiased=True, picker=6,
                                )[0]
                                self._artist_rows.append((ln, r_ids, lbl_m))
                                self._line_sel_records.append((ln, r_set, base_lw_m, base_alpha_m, base_z_m))
                                if xf_m.size >= 2:
                                    uid = len(pick_units_ov)
                                    pick_units_ov.append(
                                        {
                                            "xs": xf_m,
                                            "ys": yf_m,
                                            "row_ids": r_ids_np,
                                            "row_set": r_set,
                                            "label": lbl_m,
                                            "color": c_hex,
                                        }
                                    )
                                    seg_x0_ov.append(xf_m[:-1])
                                    seg_y0_ov.append(yf_m[:-1])
                                    seg_x1_ov.append(xf_m[1:])
                                    seg_y1_ov.append(yf_m[1:])
                                    seg_uid_ov.append(np.full(len(xf_m) - 1, uid, dtype=np.int32))
                            if seg_x0_ov:
                                self._pick_index.setdefault(ax, {})["lines"] = {
                                    "is_batched": False,
                                    "x0": np.concatenate(seg_x0_ov),
                                    "y0": np.concatenate(seg_y0_ov),
                                    "x1": np.concatenate(seg_x1_ov),
                                    "y1": np.concatenate(seg_y1_ov),
                                    "uid": np.concatenate(seg_uid_ov),
                                    "units": pick_units_ov,
                                }
                        elif n_lines > 20:
                            # Ultra-fast batched LineCollection matching JMP Image 1 (soft blue Pass ribbon + crimson Fail on top)
                            gx_base = xv_all[ov_sub_pos]
                            gy_base = yv_all[ov_sub_pos]
                            sub_idx_arr = active_idx[panel_pos[ov_sub_pos]]
                            if (
                                self._model.stack_depth <= 1
                                and x_categories
                                and ov_sub_pos.size > n_lines * len(x_categories)
                            ):
                                xc_v = x_codes_sub[ov_sub_pos]
                                valid_pair = xc_v >= 0
                                if np.any(valid_pair):
                                    pair_key = ov_inverse[valid_pair].astype(np.int64) * (len(x_categories) + 1) + xc_v[valid_pair]
                                    _, first_idx = np.unique(pair_key, return_index=True)
                                    keep_p = np.flatnonzero(valid_pair)[first_idx]
                                    ov_inverse = ov_inverse[keep_p]
                                    gx_base = gx_base[keep_p]
                                    gy_base = gy_base[keep_p]
                                    sub_idx_arr = sub_idx_arr[keep_p]
                                    cs_panel = cs_panel[keep_p] if cs_panel is not None else None
                            ord_ov = np.lexsort((gx_base, ov_inverse))
                            ov_s = ov_inverse[ord_ov]
                            xs_s = gx_base[ord_ov]
                            ys_s = gy_base[ord_ov]
                            idx_s = sub_idx_arr[ord_ov]
                            cs_s = cs_panel[ord_ov] if cs_panel is not None else None
                            splits = np.flatnonzero(np.diff(ov_s)) + 1
                            starts = np.concatenate(([0], splits))
                            ends = np.concatenate((splits, [len(xs_s)]))

                            pass_segs: list[np.ndarray] = []
                            fail_segs: list[np.ndarray] = []
                            other_segs_by_col: dict[str, list[np.ndarray]] = {}
                            fail_code_set = {idx for idx, lbl in enumerate(cs_lbls) if lbl.strip().casefold() in {"fail", "ng", "oos"}}

                            pick_units: list[dict[str, Any]] = []
                            seg_x0_list: list[np.ndarray] = []
                            seg_y0_list: list[np.ndarray] = []
                            seg_x1_list: list[np.ndarray] = []
                            seg_y1_list: list[np.ndarray] = []
                            seg_uid_list: list[np.ndarray] = []

                            for s, e in zip(starts, ends):
                                if e - s < 2:
                                    continue
                                seg_xy = np.column_stack([xs_s[s:e], ys_s[s:e]])
                                fin_seg = np.isfinite(seg_xy[:, 0]) & np.isfinite(seg_xy[:, 1])
                                if np.count_nonzero(fin_seg) < 2:
                                    continue
                                seg_xy = seg_xy[fin_seg]
                                u_rows = idx_s[s:e][fin_seg]
                                ov_val = str(ov_lbls[int(unique_ov_ids[ov_s[s]])])
                                cid = int(cs_s[s]) if cs_s is not None else -1
                                if has_pass_fail and cid in fail_code_set:
                                    fail_segs.append(seg_xy)
                                    u_col = fail_hex
                                    c_val = cs_lbls[cid] if 0 <= cid < len(cs_lbls) else "Fail"
                                elif has_pass_fail:
                                    pass_segs.append(seg_xy)
                                    u_col = jmp_pass_blue if not pass_custom_override else pass_spaghetti_hex
                                    c_val = cs_lbls[cid] if 0 <= cid < len(cs_lbls) else "Pass"
                                else:
                                    c_val = cs_lbls[cid] if 0 <= cid < len(cs_lbls) else ""
                                    u_col = color_map.get(c_val, jmp_pass_spaghetti if (col_col is None) else jmp_pass_blue)
                                    other_segs_by_col.setdefault(u_col, []).append(seg_xy)

                                uid = len(pick_units)
                                lbl_txt = f"{ov_col}: {ov_val}" + (f" ({c_val})" if (col_col and c_val) else "")
                                u_row_set = set(u_rows.tolist())
                                pick_units.append(
                                    {
                                        "xs": seg_xy[:, 0],
                                        "ys": seg_xy[:, 1],
                                        "row_ids": u_rows,
                                        "row_set": u_row_set,
                                        "label": lbl_txt,
                                        "color": u_col,
                                    }
                                )
                                n_sg = len(seg_xy) - 1
                                seg_x0_list.append(seg_xy[:-1, 0])
                                seg_y0_list.append(seg_xy[:-1, 1])
                                seg_x1_list.append(seg_xy[1:, 0])
                                seg_y1_list.append(seg_xy[1:, 1])
                                seg_uid_list.append(np.full(n_sg, uid, dtype=np.int32))

                                if has_sel and not u_row_set.isdisjoint(sel_rows):
                                    hl = ax.plot(seg_xy[:, 0], seg_xy[:, 1], color=u_col, linewidth=2.4, alpha=1.0, zorder=15, antialiased=True)[0]
                                    self._sel_overlay_lines.append(hl)

                            if pass_segs:
                                lc_p = LineCollection(
                                    pass_segs,
                                    colors=pass_spaghetti_hex,
                                    linewidths=0.60 if has_sel else 0.90,
                                    alpha=0.14 if has_sel else 0.85,
                                    zorder=4,
                                )
                                ax.add_collection(lc_p)
                                self._lc_sel_records.append((lc_p, 0.85, 0.90))
                            for c_hex, segs_c in other_segs_by_col.items():
                                lc_o = LineCollection(
                                    segs_c,
                                    colors=c_hex,
                                    linewidths=0.60 if has_sel else 0.85,
                                    alpha=0.14 if has_sel else 0.80,
                                    zorder=4,
                                )
                                ax.add_collection(lc_o)
                                self._lc_sel_records.append((lc_o, 0.80, 0.85))
                            if fail_segs:
                                lc_f = LineCollection(
                                    fail_segs,
                                    colors=fail_hex,
                                    linewidths=0.75 if has_sel else 1.65,
                                    alpha=0.20 if has_sel else 0.98,
                                    zorder=8,
                                )
                                ax.add_collection(lc_f)
                                self._lc_sel_records.append((lc_f, 0.98, 1.65))
                            if seg_x0_list:
                                self._pick_index.setdefault(ax, {})["lines"] = {
                                    "is_batched": True,
                                    "x0": np.concatenate(seg_x0_list),
                                    "y0": np.concatenate(seg_y0_list),
                                    "x1": np.concatenate(seg_x1_list),
                                    "y1": np.concatenate(seg_y1_list),
                                    "uid": np.concatenate(seg_uid_list),
                                    "units": pick_units,
                                }
                            self._has_batched_overlay = True
                            ax.autoscale_view()
                        else:
                            grouped_ov = []
                            gx_base = xv_all[ov_sub_pos]
                            gy_base = yv_all[ov_sub_pos]
                            ord_ov = np.lexsort((gx_base, ov_inverse))
                            ov_s = ov_inverse[ord_ov]
                            splits = np.flatnonzero(np.diff(ov_s)) + 1
                            starts = np.concatenate(([0], splits))
                            ends = np.concatenate((splits, [len(ord_ov)]))
                            sub_idx_arr = active_idx[panel_pos[ov_sub_pos]]
                            for s, e in zip(starts, ends):
                                idx_slice = ord_ov[s:e]
                                ov_val = str(ov_lbls[int(unique_ov_ids[ov_s[s]])])
                                cid = int(cs_panel[idx_slice[0]]) if cs_panel is not None else -1
                                c_val = cs_lbls[cid] if 0 <= cid < len(cs_lbls) else ""
                                cf = c_val.strip().casefold()
                                if has_pass_fail and cf in {"fail", "ng", "oos"}:
                                    c_hex = fail_hex
                                    priority = 1
                                elif has_pass_fail:
                                    c_hex = pass_spaghetti_hex if ("Box Plot" not in self._active_elements) else color_map.get(c_val, jmp_pass_blue)
                                    priority = 0
                                else:
                                    c_hex = color_map.get(c_val, jmp_pass_blue)
                                    priority = 1 if (col_col and c_val in color_map and list(color_map).index(c_val) > 0) else 0
                                grouped_ov.append((priority, ov_val, c_val, c_hex, gx_base[idx_slice], gy_base[idx_slice], sub_idx_arr[idx_slice].tolist()))
                            grouped_ov.sort(key=lambda t: t[0])

                            pick_units_s: list[dict[str, Any]] = []
                            seg_x0_s: list[np.ndarray] = []
                            seg_y0_s: list[np.ndarray] = []
                            seg_x1_s: list[np.ndarray] = []
                            seg_y1_s: list[np.ndarray] = []
                            seg_uid_s: list[np.ndarray] = []

                            for prio, ov_val, c_val, c_hex, gx_pts, gy_pts, row_ids in grouped_ov:
                                fin_m = np.isfinite(gx_pts) & np.isfinite(gy_pts)
                                if not np.any(fin_m):
                                    continue
                                # Connect Through missing values cleanly per unit
                                xf_u = gx_pts[fin_m]
                                yf_u = gy_pts[fin_m]
                                r_arr = np.asarray(row_ids, dtype=np.int64)[fin_m]
                                r_list = r_arr.tolist()
                                r_set = set(r_list)
                                is_sel = bool(has_sel and not r_set.isdisjoint(sel_rows))
                                is_fail_line = has_pass_fail and prio > 0
                                if is_fail_line:
                                    base_lw, base_alpha, base_z = 1.65, 0.98, 8
                                elif has_pass_fail:
                                    base_lw, base_alpha, base_z = 0.95, 0.86, 4
                                else:
                                    base_lw, base_alpha, base_z = 1.05, 0.88, 4
                                lw = 2.4 if is_sel else (0.55 if has_sel else base_lw)
                                alpha = 1.0 if is_sel else (0.14 if has_sel else base_alpha)
                                zord = 14 if is_sel else base_z
                                ln = ax.plot(
                                    xf_u,
                                    yf_u,
                                    color=c_hex,
                                    linewidth=lw,
                                    alpha=alpha,
                                    zorder=zord,
                                    antialiased=True,
                                    picker=6,
                                )[0]
                                lbl_txt = f"{ov_col}: {ov_val}" + (f" ({c_val})" if (col_col and c_val) else "")
                                self._artist_rows.append((ln, r_list, lbl_txt))
                                self._line_sel_records.append((ln, r_set, base_lw, base_alpha, base_z))
                                if xf_u.size >= 2:
                                    uid = len(pick_units_s)
                                    pick_units_s.append(
                                        {
                                            "xs": xf_u,
                                            "ys": yf_u,
                                            "row_ids": r_arr,
                                            "row_set": r_set,
                                            "label": lbl_txt,
                                            "color": c_hex,
                                        }
                                    )
                                    seg_x0_s.append(xf_u[:-1])
                                    seg_y0_s.append(yf_u[:-1])
                                    seg_x1_s.append(xf_u[1:])
                                    seg_y1_s.append(yf_u[1:])
                                    seg_uid_s.append(np.full(len(xf_u) - 1, uid, dtype=np.int32))
                            if seg_x0_s:
                                self._pick_index.setdefault(ax, {})["lines"] = {
                                    "is_batched": False,
                                    "x0": np.concatenate(seg_x0_s),
                                    "y0": np.concatenate(seg_y0_s),
                                    "x1": np.concatenate(seg_x1_s),
                                    "y1": np.concatenate(seg_y1_s),
                                    "uid": np.concatenate(seg_uid_s),
                                    "units": pick_units_s,
                                }
                    else:
                        has_color_col = bool(col_col and col_codes_act is not None)
                        if has_color_col and col_codes_act is not None:
                            c_codes_ln = col_codes_act[panel_pos]
                            present_ln = np.unique(c_codes_ln[c_codes_ln >= 0])
                            ln_groups = [(col_lbls[int(cid)], c_codes_ln == cid) for cid in present_ln]
                            ln_groups.sort(key=lambda t: (1 if (has_pass_fail and t[0].strip().casefold() in {"fail", "ng", "oos"}) else 0, t[0]))
                        else:
                            ln_groups = [("Mean", None)]
                        default_mean_hex = self._custom_color_overrides.get("Mean", jmp_pass_blue)
                        panel_row_ids = active_idx[panel_pos]
                        pick_units_m: list[dict[str, Any]] = []
                        seg_x0_m: list[np.ndarray] = []
                        seg_y0_m: list[np.ndarray] = []
                        seg_x1_m: list[np.ndarray] = []
                        seg_y1_m: list[np.ndarray] = []
                        seg_uid_m: list[np.ndarray] = []
                        for g_val, g_mask in ln_groups:
                            is_fail_g = bool(has_pass_fail and g_val.strip().casefold() in {"fail", "ng", "oos"})
                            c_hex = color_map.get(g_val, default_mean_hex) if has_color_col else default_mean_hex
                            r_ids_np = panel_row_ids[g_mask] if g_mask is not None else panel_row_ids
                            r_ids = r_ids_np.tolist()
                            r_set = set(r_ids)
                            is_sel_m = bool(has_sel and not r_set.isdisjoint(sel_rows))
                            base_lw_m = 1.80 if is_fail_g else 1.55
                            base_alpha_m = 0.98 if is_fail_g else 0.95
                            base_z_m = 9 if is_fail_g else 7
                            lw_m = 2.6 if is_sel_m else (0.7 if has_sel else base_lw_m)
                            alpha_m = 1.0 if is_sel_m else (0.22 if has_sel else base_alpha_m)
                            if x_categories:
                                xs_m = np.arange(len(x_categories), dtype=float)
                                if line_stat_mode == "None":
                                    ys_m = np.full(len(x_categories), np.nan, dtype=float)
                                    ses_m = np.zeros(len(x_categories), dtype=float)
                                    sds_m = np.zeros(len(x_categories), dtype=float)
                                else:
                                    means_ln, ses_m = _cat_means_and_se(yv_all, g_mask)
                                    sds_m = np.zeros(len(x_categories), dtype=float)
                                    if line_err_mode == "Std Dev":
                                        grps_sd, pos_sd = _group_y_by_cat(yv_all, g_mask)
                                        for p_i, g_arr in zip(pos_sd, grps_sd):
                                            if g_arr.size > 1:
                                                sds_m[p_i] = float(np.std(g_arr, ddof=1))
                                    if line_stat_mode == "Mean":
                                        ys_m = means_ln
                                    else:
                                        ys_m = np.full(len(x_categories), np.nan, dtype=float)
                                        grps_st, pos_st = _group_y_by_cat(yv_all, g_mask)
                                        stat_fn = {"Median": np.median, "Min": np.min, "Max": np.max}.get(line_stat_mode, np.mean)
                                        for p_i, g_arr in zip(pos_st, grps_st):
                                            if g_arr.size:
                                                ys_m[p_i] = float(stat_fn(g_arr))
                                fin_cm = np.isfinite(ys_m)
                                err_vec = sds_m if line_err_mode == "Std Dev" else (ses_m if line_err_mode == "Std Err" else None)
                                if err_vec is not None and np.any(err_vec > 0):
                                    fin_err = fin_cm & (err_vec > 0)
                                    if np.any(fin_err):
                                        if line_iv_style == "Band":
                                            ax.fill_between(
                                                xs_m[fin_err],
                                                ys_m[fin_err] - err_vec[fin_err],
                                                ys_m[fin_err] + err_vec[fin_err],
                                                color=c_hex,
                                                alpha=0.18,
                                                zorder=4,
                                            )
                                        else:
                                            ax.errorbar(
                                                xs_m[fin_err],
                                                ys_m[fin_err],
                                                yerr=err_vec[fin_err],
                                                fmt="none",
                                                ecolor=c_hex,
                                                elinewidth=1.0,
                                                capsize=2.5,
                                                alpha=alpha_m * 0.85,
                                                zorder=5,
                                            )
                                xs_m = xs_m[fin_cm]
                                ys_m = ys_m[fin_cm]
                            else:
                                xm = xv_all[g_mask] if g_mask is not None else xv_all
                                ym = yv_all[g_mask] if g_mask is not None else yv_all
                                fin_xy = np.isfinite(xm) & np.isfinite(ym)
                                xm, ym = xm[fin_xy], ym[fin_xy]
                                order = np.argsort(xm)
                                xs_m, ys_m = xm[order], ym[order]
                            lbl_m = f"{line_stat_mode}: {g_val}" if has_color_col else line_stat_mode
                            ln = ax.plot(xs_m, ys_m, color=c_hex, linewidth=lw_m, alpha=alpha_m, zorder=14 if is_sel_m else base_z_m, antialiased=True, picker=6)[0]
                            self._artist_rows.append((ln, r_ids, lbl_m))
                            self._line_sel_records.append((ln, r_set, base_lw_m, base_alpha_m, base_z_m))
                            if xs_m.size >= 2:
                                uid = len(pick_units_m)
                                pick_units_m.append(
                                    {
                                        "xs": xs_m,
                                        "ys": ys_m,
                                        "row_ids": r_ids_np,
                                        "row_set": r_set,
                                        "label": lbl_m,
                                        "color": c_hex,
                                    }
                                )
                                seg_x0_m.append(xs_m[:-1])
                                seg_y0_m.append(ys_m[:-1])
                                seg_x1_m.append(xs_m[1:])
                                seg_y1_m.append(ys_m[1:])
                                seg_uid_m.append(np.full(len(xs_m) - 1, uid, dtype=np.int32))
                        if seg_x0_m:
                            self._pick_index.setdefault(ax, {})["lines"] = {
                                "is_batched": False,
                                "x0": np.concatenate(seg_x0_m),
                                "y0": np.concatenate(seg_y0_m),
                                "x1": np.concatenate(seg_x1_m),
                                "y1": np.concatenate(seg_y1_m),
                                "uid": np.concatenate(seg_uid_m),
                                "units": pick_units_m,
                            }

                if panel_pos.size > 0 and "Points" in self._active_elements:
                    has_col_or_ov = bool((col_col and col_col in tbl) or (ov_col and ov_col in tbl))
                    jit_mode = self.cb_jitter.currentText()
                    use_jit = bool(x_categories) and (
                        jit_mode == "Random Uniform" or (jit_mode == "Auto" and not has_col_or_ov)
                    )
                    jit = (self.sl_jitter.value() / 100.0) * 0.22 if use_jit else 0.0
                    rng = np.random.default_rng(42)
                    x_jit = xv_all + rng.uniform(-jit, jit, size=len(xv_all)) if jit > 0 else xv_all
                    default_pt_hex = "#93c5fd" if is_dark else "#111111"

                    n_pts_sub = int(panel_pos.size)
                    if n_pts_sub > 25_000:
                        sel_sub_mask = (
                            np.isin(active_idx[panel_pos], list(sel_rows)) if has_sel else np.zeros(n_pts_sub, dtype=bool)
                        )
                        if x_categories and self._model.specs_by_col and x_codes_sub.size == n_pts_sub:
                            lsl_arr_p = np.array([self._model.specs_by_col.get(c, {}).get("LSL", np.nan) for c in x_categories], dtype=float)
                            usl_arr_p = np.array([self._model.specs_by_col.get(c, {}).get("USL", np.nan) for c in x_categories], dtype=float)
                            valid_xc = (x_codes_sub >= 0) & (x_codes_sub < len(x_categories))
                            if np.any(valid_xc):
                                fin_yp = np.isfinite(yv_all)
                                l_row = np.full(n_pts_sub, np.nan, dtype=float)
                                u_row = np.full(n_pts_sub, np.nan, dtype=float)
                                l_row[valid_xc] = lsl_arr_p[x_codes_sub[valid_xc]]
                                u_row[valid_xc] = usl_arr_p[x_codes_sub[valid_xc]]
                                cat_oos = fin_yp & (
                                    (np.isfinite(l_row) & (yv_all < l_row))
                                    | (np.isfinite(u_row) & (yv_all > u_row))
                                )
                                sel_sub_mask |= cat_oos
                        keep_idx = oos_envelope_decimate(
                            x_jit,
                            yv_all,
                            max_points=25_000,
                            lsl=y_lsl,
                            usl=y_usl,
                            selected_mask=sel_sub_mask if np.any(sel_sub_mask) else None,
                        )
                    else:
                        keep_idx = np.arange(n_pts_sub, dtype=np.int64)

                    xk = x_jit[keep_idx]
                    yk = yv_all[keep_idx]
                    idx_k = active_idx[panel_pos[keep_idx]]
                    if col_col and col_codes_act is not None:
                        c_codes_k = col_codes_act[panel_pos[keep_idx]]
                        c_palette = np.array([QColor(color_map.get(lbl, default_pt_hex)).getRgbF() for lbl in col_lbls], dtype=float) if col_lbls else np.empty((0, 4))
                        def_rgba = np.array(QColor(default_pt_hex).getRgbF(), dtype=float)
                        rgba_pts = np.where((c_codes_k >= 0)[:, None], c_palette[np.clip(c_codes_k, 0, max(0, len(col_lbls) - 1))], def_rgba) if len(col_lbls) else np.tile(def_rgba, (len(keep_idx), 1))
                    else:
                        def_rgba = np.array(QColor(default_pt_hex).getRgbF(), dtype=float)
                        rgba_pts = np.tile(def_rgba, (len(keep_idx), 1))

                    base_sizes = np.full(len(idx_k), 8.5, dtype=float)
                    if size_num_act is not None:
                        sz_k = size_num_act[panel_pos[keep_idx]]
                        fin_sz = np.isfinite(sz_k)
                        if np.any(fin_sz):
                            s_lo = float(np.min(sz_k[fin_sz]))
                            s_hi = float(np.max(sz_k[fin_sz]))
                            if s_hi > s_lo:
                                base_sizes = np.where(
                                    fin_sz,
                                    8.0 + ((sz_k - s_lo) / (s_hi - s_lo)) * 56.0,
                                    8.5,
                                )

                    base_rgba_pts = rgba_pts.copy()
                    if has_sel:
                        sel_arr = np.isin(idx_k, list(sel_rows))
                        rgba_pts[:, 3] = np.where(sel_arr, 1.0, 0.16)
                        pt_sizes = np.where(sel_arr, np.maximum(22.0, base_sizes * 1.4), np.minimum(base_sizes, 7.0))
                    else:
                        rgba_pts[:, 3] = 0.85
                        pt_sizes = base_sizes

                    sc = ax.scatter(xk, yk, c=rgba_pts, s=pt_sizes, edgecolors="none", zorder=4, picker=True)
                    pt_stat_mode = self.cb_summary_stat.currentText()
                    pt_err_mode = self.cb_err_interval.currentText()
                    if x_categories and (pt_stat_mode != "None" or pt_err_mode in ("Std Dev", "Std Err")):
                        means_p, ses_p = _cat_means_and_se(yv_all)
                        xs_p = np.arange(len(x_categories), dtype=float)
                        if pt_stat_mode in ("None", "Mean"):
                            ys_p = means_p
                        else:
                            ys_p = np.full(len(x_categories), np.nan, dtype=float)
                            grps_p, pos_p = _group_y_by_cat(yv_all)
                            p_fn = {"Median": np.median, "Min": np.min, "Max": np.max}.get(pt_stat_mode, np.mean)
                            for p_i, g_arr in zip(pos_p, grps_p):
                                if g_arr.size:
                                    ys_p[p_i] = float(p_fn(g_arr))
                        fin_ps = np.isfinite(ys_p)
                        if np.any(fin_ps):
                            if pt_stat_mode != "None":
                                ax.plot(xs_p[fin_ps], ys_p[fin_ps], marker="D", markersize=4.5, linestyle="none", color="#1e3a8a" if not is_dark else "#93c5fd", zorder=7)
                            if pt_err_mode in ("Std Dev", "Std Err"):
                                err_p = ses_p.copy()
                                if pt_err_mode == "Std Dev":
                                    err_p = np.zeros(len(x_categories), dtype=float)
                                    grps_sd, pos_sd = _group_y_by_cat(yv_all)
                                    for p_i, g_arr in zip(pos_sd, grps_sd):
                                        if g_arr.size > 1:
                                            err_p[p_i] = float(np.std(g_arr, ddof=1))
                                ax.errorbar(
                                    xs_p[fin_ps], ys_p[fin_ps], yerr=err_p[fin_ps],
                                    fmt="none", ecolor="#1e3a8a" if not is_dark else "#93c5fd",
                                    elinewidth=1.0, capsize=2.5, zorder=6,
                                )
                    self._artist_rows.append((sc, idx_k.tolist(), y_col or ""))
                    self._scatter_sel_records.append((sc, idx_k, base_rgba_pts))

                    # Register vectorized point pick index for instant <1 ms JMP hover & click
                    ov_k = ov_codes_act[panel_pos[keep_idx]] if (ov_codes_act is not None) else None
                    sn_k = sn_codes_act[panel_pos[keep_idx]] if (sn_codes_act is not None) else None
                    self._pick_index.setdefault(ax, {}).setdefault("points", []).append(
                        {
                            "x": np.asarray(xk, dtype=np.float64),
                            "y": np.asarray(yk, dtype=np.float64),
                            "row_ids": idx_k,
                            "ov_codes": ov_k,
                            "ov_lbls": ov_lbls,
                            "ov_col": ov_col,
                            "sn_codes": sn_k,
                            "sn_lbls": sn_lbls,
                            "sn_col": self._model.sn_column,
                            "x_cats": x_categories,
                            "x_col": x_col,
                            "y_col": y_col,
                            "sc": sc,
                        }
                    )

                if y_categories:
                    n_yc = len(y_categories)
                    ax.set_yticks(range(n_yc), y_categories, fontsize=tick_fs)
                    ax.set_ylim(-0.5, n_yc - 0.5)
                    nom_from_settings = []
                else:
                    nom_from_settings = self._apply_jmp_axis_settings(
                        ax,
                        self._y_axis_settings,
                        is_y=True,
                        tick_fs=tick_fs,
                        show_nominal_outside=False,
                    )
                    if r_i == 0 and c_i == 0 and shared_auto_ylim is not None:
                        ax.set_ylim(*shared_auto_ylim)
                if x_categories:
                    n_cats = len(x_categories)
                    lbl_ov = self._x_axis_settings.label_overrides or {}
                    full_x_labels = [lbl_ov.get(str(c), str(c)) for c in x_categories]
                    extra_x_pt = apply_staggered_x_ticks(ax, full_x_labels, x_angle_used, x_tick_fs, x_step)
                    if self._x_axis_settings.reverse_order:
                        ax.set_xlim(n_cats - 0.4, -0.6)
                    else:
                        ax.set_xlim(-0.6, n_cats - 0.4)
                else:
                    self._apply_jmp_axis_settings(ax, self._x_axis_settings, is_y=False, tick_fs=tick_fs)

                if c_i > 0:
                    ax.tick_params(axis="y", which="both", left=False, right=False, labelleft=False)
                if r_i < n_rows_g - 1:
                    ax.tick_params(axis="x", which="both", bottom=False, top=False, labelbottom=False)

                nom_from_specs = self._draw_spec_limits_and_labels(
                    ax,
                    x_categories,
                    y_col,
                    n_rows_g,
                    n_cols_g,
                    spec_fs=spec_fs,
                    show_nominal_outside=(c_i == 0),
                )
                if not y_categories and self._y_axis_settings.ref_lines and c_i == 0:
                    for rl in self._y_axis_settings.ref_lines:
                        if "nominal" in rl.label.casefold():
                            nom_from_settings.append((float(rl.value), rl.line_color))
                all_noms = nom_from_settings + nom_from_specs
                if not sub.empty and "Caption Box (Per Factor)" in self._active_elements:
                    self._draw_caption_box(
                        ax,
                        x_categories,
                        sub,
                        x_col,
                        y_col,
                        n_cols_g,
                        panel_w_in=panel_w_in,
                        panel_h_in=panel_h_in,
                        tick_fs=tick_fs,
                        x_step=x_step,
                    )
                if not y_categories:
                    cur_lo, cur_hi = ax.get_ylim()
                    if global_ylim_lo is None:
                        global_ylim_lo, global_ylim_hi = cur_lo, cur_hi
                    elif cur_lo <= cur_hi:
                        global_ylim_lo = min(global_ylim_lo, cur_lo)
                        global_ylim_hi = max(global_ylim_hi, cur_hi)
                    else:
                        global_ylim_lo = max(global_ylim_lo, cur_lo)
                        global_ylim_hi = min(global_ylim_hi, cur_hi)

                x_lbl_text = self._custom_xlabel if self._custom_xlabel else (x_col or "")
                if n_cols_g == 1 and r_i == n_rows_g - 1 and x_lbl_text:
                    ax.set_xlabel(x_lbl_text, fontsize=lbl_fs, fontweight="normal", color=fg_col, labelpad=4.0 + extra_x_pt)
                y_lbl_text = self._custom_ylabel if self._custom_ylabel else (y_col or "")
                if c_i == 0 and all_noms:
                    has_any_nominal_outside = True
                    pending_nominal_rows.append((ax, all_noms, y_lbl_text))
                elif n_rows_g == 1 and c_i == 0 and y_lbl_text:
                    ax.set_ylabel(y_lbl_text, fontsize=lbl_fs, fontweight="normal", color=fg_col, labelpad=6.0)

                # Group X facet header strip above each column (fixed crisp pixel height)
                if gx_v is not None and r_i == 0:
                    strip_h_ax = (18.0 / max(120.0, canvas_h_px * est_top_m)) * n_rows_g
                    gx_rect = Rectangle(
                        (0.0, 1.0), 1.0, strip_h_ax,
                        transform=ax.transAxes, clip_on=False,
                        facecolor=hdr_bg, edgecolor=hdr_edge, linewidth=0.75, zorder=10,
                    )
                    ax.add_patch(gx_rect)
                    gx_txt = ax.text(
                        0.5, 1.0 + strip_h_ax * 0.5, str(gx_v),
                        transform=ax.transAxes, clip_on=False,
                        ha="center", va="center", fontsize=hdr_fs, fontweight="normal", color=fg_col, zorder=11,
                    )
                    self._inner_gx_strips.append((gx_rect, gx_txt))

                # Group Y rotated facet header strip on the right (fixed crisp pixel width)
                if gy_v is not None and c_i == n_cols_g - 1:
                    gy_rect = Rectangle(
                        (1.0, 0.0), 0.042, 1.0,
                        transform=ax.transAxes, clip_on=False,
                        facecolor=hdr_bg, edgecolor=hdr_edge, linewidth=0.75, zorder=10,
                    )
                    ax.add_patch(gy_rect)
                    gy_txt = ax.text(
                        1.021, 0.5, str(gy_v),
                        transform=ax.transAxes, clip_on=False,
                        ha="center", va="center", rotation=-90, fontsize=hdr_fs, fontweight="normal", color=fg_col, zorder=11,
                    )
                    self._inner_gy_strips.append((gy_rect, gy_txt))

        # Post-loop pass: lock union ylim across shared facets, then place outside-Y Nominal labels ONCE
        if not y_categories and global_ylim_lo is not None and global_ylim_hi is not None:
            axes[0, 0].set_ylim(global_ylim_lo, global_ylim_hi)
        max_nom_w_pt = 0.0
        for ax_nom, noms_list, y_lbl_txt in pending_nominal_rows:
            nom_w_pt = self._place_nominal_outside_y_axis(ax_nom, noms_list, tick_fs=tick_fs)
            max_nom_w_pt = max(max_nom_w_pt, float(nom_w_pt))
            if n_rows_g == 1 and y_lbl_txt:
                y_pad = max(6.0, nom_w_pt - 18.0) if nom_w_pt > 0 else 6.0
                ax_nom.set_ylabel(y_lbl_txt, fontsize=lbl_fs, fontweight="normal", color=fg_col, labelpad=y_pad)

        y_lbl_shared = self._custom_ylabel if self._custom_ylabel else (y_col or "")
        x_lbl_shared = self._custom_xlabel if self._custom_xlabel else (x_col or "")
        if has_any_nominal_outside:
            left_px = 108.0 if y_lbl_shared else 82.0
            left_m = min(0.24, max(0.115, left_px / max(240.0, canvas_w_px)))
        elif y_categories:
            y_max_c = max((len(str(c)) for c in y_categories), default=4)
            left_m = min(0.24, max(0.11, 0.065 + y_max_c * 0.0085))
        else:
            left_px = 56.0 if y_lbl_shared else 38.0
            left_m = min(0.16, max(0.055, left_px / max(240.0, canvas_w_px)))
        strip_px = 18.0
        has_gx_hdr = bool(gx_col and gx_vals[0] is not None)
        top_px = (2.0 * strip_px + 2.0) if has_gx_hdr else 8.0
        top_m = max(0.75, 1.0 - top_px / max(200.0, canvas_h_px))
        has_hm_cbar = hm_mesh_ref is not None
        if has_hm_cbar:
            if gy_col and gy_vals[0] is not None:
                right_m = max(0.70, min(0.84, 1.0 - 96.0 / max(240.0, canvas_w_px)))
            else:
                right_m = max(0.76, min(0.885, 1.0 - 58.0 / max(240.0, canvas_w_px)))
        elif gy_col and gy_vals[0] is not None:
            right_m = max(0.82, 1.0 - 44.0 / max(240.0, canvas_w_px))
        else:
            right_m = 0.992
        fig_h_in = max(2.2, canvas_h_px / dpi_cur)
        if x_categories:
            rad_x = math.radians(x_angle_used)
            tick_h_pt = (x_max_chars * x_tick_fs * 0.62) * math.sin(rad_x) + (x_tick_fs * 1.24) * math.cos(rad_x)
            bot_px = max(40.0, (tick_h_pt / 72.0) * dpi_cur + 30.0)
            bot_m = max(0.082, min(0.36, bot_px / max(200.0, canvas_h_px)))
        else:
            bot_px = 36.0
            bot_m = max(0.075, bot_px / max(200.0, canvas_h_px))
        # Align Group Y drop-zone spacers flush with plot top & bottom spines
        if hasattr(self, "_gy_top_spacer") and hasattr(self, "_gy_bot_spacer"):
            self._gy_top_spacer.setFixedHeight(max(0, int(round(canvas_h_px * (1.0 - top_m))) - 2))
            self._gy_bot_spacer.setFixedHeight(max(0, int(round(canvas_h_px * bot_m)) + 2))
        # Seamless JMP touching grid (zero gap between panels)
        hspace_m = 0.0 if n_rows_g > 1 else 0.08
        wspace_m = 0.0 if n_cols_g > 1 else 0.06
        self.figure.subplots_adjust(left=left_m, right=right_m, top=top_m, bottom=bot_m, wspace=wspace_m, hspace=hspace_m)

        self._rendered_axes = axes
        # Single centered axis titles across multi-row / multi-column JMP grids (default AND custom rename)
        self._shared_x_lbl_str = x_lbl_shared if n_cols_g > 1 else ""
        self._shared_y_lbl_str = y_lbl_shared if n_rows_g > 1 else ""
        self._shared_ylabel_pad_pt = max(6.0, max_nom_w_pt - 18.0) if max_nom_w_pt > 0 else 6.0
        self._shared_xlabel_labelpad_pt = 4.0
        if n_cols_g > 1 and x_lbl_shared:
            self._shared_xlabel_text = self.figure.text(
                0.5 * (left_m + right_m),
                4.0 / max(200.0, canvas_h_px),
                x_lbl_shared,
                ha="center",
                va="bottom",
                fontsize=lbl_fs,
                fontweight="normal",
                color=fg_col,
                zorder=12,
            )
        if n_rows_g > 1 and y_lbl_shared:
            self._shared_ylabel_text = self.figure.text(
                8.0 / max(240.0, canvas_w_px),
                0.5 * (bot_m + top_m),
                y_lbl_shared,
                ha="left",
                va="center",
                rotation=90,
                fontsize=lbl_fs,
                fontweight="normal",
                color=fg_col,
                zorder=12,
            )
        # Framed JMP-style outer Group X / Group Y headers aligned dynamically to adjusted subplots
        if has_gx_hdr:
            outer_h_fig = strip_px / max(200.0, canvas_h_px)
            self._outer_gx_patch = Rectangle(
                (0.0, 0.0), 0.1, outer_h_fig,
                transform=self.figure.transFigure, clip_on=False,
                facecolor=hdr_outer_bg, edgecolor=hdr_edge, linewidth=0.75, zorder=10,
            )
            self.figure.patches.append(self._outer_gx_patch)
            self._outer_gx_text = self.figure.text(
                0.5, 0.95, gx_col,
                ha="center", va="center", fontsize=hdr_fs, fontweight="bold", color=fg_col, zorder=11,
            )
        if gy_col and gy_vals[0] is not None:
            self._outer_gy_patch = Rectangle(
                (0.0, 0.0), 0.028, 0.1,
                transform=self.figure.transFigure, clip_on=False,
                facecolor=hdr_outer_bg, edgecolor=hdr_edge, linewidth=0.75, zorder=10,
            )
            self.figure.patches.append(self._outer_gy_patch)
            self._outer_gy_text = self.figure.text(
                0.95, 0.5, gy_col,
                ha="center", va="center", rotation=-90, fontsize=hdr_fs, fontweight="bold", color=fg_col, zorder=11,
            )
        _outer_gx_top, outer_gy_right = self._reposition_outer_group_headers()

        if has_hm_cbar:
            self._has_colorbar = True
            p_top_cb = axes[0, -1].get_position()
            p_bot_cb = axes[-1, -1].get_position()
            cb_left = min(0.92, outer_gy_right + 0.018)
            cax = self.figure.add_axes([cb_left, p_bot_cb.y0, 0.018, max(0.15, p_top_cb.y1 - p_bot_cb.y0)])
            cbar = self.figure.colorbar(hm_mesh_ref, cax=cax)
            cbar.ax.tick_params(labelsize=tick_fs, colors=fg_col)
            if hm_cbar_label:
                cbar.set_label(hm_cbar_label, fontsize=hdr_fs, fontweight="bold", color=fg_col)

        use_blit = os.environ.get("QT_QPA_PLATFORM") != "offscreen"

        # Animated hover tooltip (line & point highlight overlays are created lazily on first hover)
        self._hover_annot = axes[0, 0].annotate(
            "", xy=(0, 0), xytext=(12, 12), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.35", fc="#ffffff" if not is_dark else "#1e293b", ec="#1e56a0", lw=1.0),
            fontsize=max(8.5, tick_fs), fontweight="bold", color=fg_col, zorder=25,
        )
        self._hover_annot.set_visible(False)
        self._hover_line = None
        self._hover_pt = None
        if use_blit:
            self._hover_annot.set_animated(True)

        # RectangleSelector on EVERY facet panel so Brush / Selection / Magnifier work across all 4+ panels
        is_rs_active = self._tool_mode in ("Brush", "Selection", "Magnifier")
        self._rect_selectors = []
        for rs_ax in axes.ravel():
            rs = RectangleSelector(
                rs_ax,
                self._on_rect_selected,
                useblit=use_blit,
                button=[1],
                minspanx=4,
                minspany=4,
                spancoords="pixels",
                interactive=False,
            )
            rs.set_active(is_rs_active)
            self._rect_selectors.append(rs)
        self._rect_selector = self._rect_selectors[0] if self._rect_selectors else None
        self.canvas.draw_idle()

    def _reposition_outer_group_headers(self) -> tuple[float, float]:
        """Align outer Group X / Group Y figure header boxes flush with current subplot positions."""
        axes = self._rendered_axes
        if axes is None:
            return (float(self.figure.subplotpars.top), float(self.figure.subplotpars.right))
        p0 = axes[0, 0].get_position()
        p1 = axes[0, -1].get_position()
        p_bot = axes[-1, -1].get_position()

        dpi_cur = max(1.0, float(self.figure.dpi))
        canvas_h_px = float(self.canvas.height()) if (hasattr(self, "canvas") and self.canvas.height() > 100) else (float(self.figure.get_figheight()) * dpi_cur)
        canvas_w_px = float(self.canvas.width()) if (hasattr(self, "canvas") and self.canvas.width() > 100) else (float(self.figure.get_figwidth()) * dpi_cur)
        strip_h_fig = 18.0 / max(200.0, canvas_h_px)
        strip_w_fig = min(0.06, 18.0 / max(240.0, canvas_w_px))

        if self._inner_gx_strips and p0.height > 1e-4:
            inner_h_ax = strip_h_fig / p0.height
            for gx_rect, gx_txt in self._inner_gx_strips:
                gx_rect.set_height(inner_h_ax)
                gx_txt.set_position((0.5, 1.0 + inner_h_ax * 0.5))

        outer_gx_top = float(p0.y1)
        if self._outer_gx_patch is not None and self._outer_gx_text is not None:
            outer_y0 = p0.y1 + strip_h_fig
            outer_h = strip_h_fig
            self._outer_gx_patch.set_xy((p0.x0, outer_y0))
            self._outer_gx_patch.set_width(p1.x1 - p0.x0)
            self._outer_gx_patch.set_height(outer_h)
            self._outer_gx_text.set_position(((p0.x0 + p1.x1) / 2.0, outer_y0 + outer_h / 2.0))
            outer_gx_top = outer_y0 + outer_h

        if self._inner_gy_strips and p1.width > 1e-4:
            inner_w_ax = strip_w_fig / p1.width
            for gy_rect, gy_txt in self._inner_gy_strips:
                gy_rect.set_width(inner_w_ax)
                gy_txt.set_position((1.0 + inner_w_ax * 0.5, 0.5))

        outer_gy_right = float(p1.x1)
        if self._outer_gy_patch is not None and self._outer_gy_text is not None:
            outer_x0 = p1.x1 + strip_w_fig
            outer_w = strip_w_fig
            self._outer_gy_patch.set_xy((outer_x0, p_bot.y0))
            self._outer_gy_patch.set_width(outer_w)
            self._outer_gy_patch.set_height(p1.y1 - p_bot.y0)
            self._outer_gy_text.set_position((outer_x0 + outer_w / 2.0, (p_bot.y0 + p1.y1) / 2.0))
            outer_gy_right = outer_x0 + outer_w

        if self._shared_xlabel_text is not None:
            self._shared_xlabel_text.set_position(((p0.x0 + p1.x1) / 2.0, 4.0 / max(200.0, canvas_h_px)))
        if self._shared_ylabel_text is not None:
            y_left_x = (8.0 / max(240.0, canvas_w_px)) if self._shared_ylabel_pad_pt > 12.0 else max(8.0 / max(240.0, canvas_w_px), p0.x0 - 46.0 / max(240.0, canvas_w_px))
            self._shared_ylabel_text.set_position((y_left_x, (p_bot.y0 + p1.y1) / 2.0))

        return (outer_gx_top, outer_gy_right)

    # ── Canvas Interactions (Axis Drag Pan/Zoom, DblClick Settings, Drag-Out, 10 Tools) ──
    def _text_window_extent_safe(self, text_artist) -> Any:
        if text_artist is None or not str(text_artist.get_text() or "").strip():
            return None
        try:
            renderer = self.canvas.get_renderer() if hasattr(self.canvas, "get_renderer") else None
            if renderer is None:
                renderer = self.figure.canvas.get_renderer()
            return text_artist.get_window_extent(renderer=renderer)
        except Exception:
            return None

    def _mpl_bbox_to_qt_rect(self, x0: float, y0: float, x1: float, y1: float, *, pad_x: int = 0, pad_y: int = 0) -> QRect:
        dpr = max(1.0, float(getattr(self.canvas, "device_pixel_ratio", 1.0)))
        cw, ch = self.canvas.get_width_height()
        cw = max(1, int(cw))
        ch = max(1, int(ch))
        qx0 = max(1, min(cw - 2, int(math.floor(x0 / dpr)) - pad_x))
        qx1 = max(qx0 + 2, min(cw - 1, int(math.ceil(x1 / dpr)) + pad_x))
        qy0 = max(1, min(ch - 2, int(math.floor(float(ch) - (y1 / dpr))) - pad_y))
        qy1 = max(qy0 + 2, min(ch - 1, int(math.ceil(float(ch) - (y0 / dpr))) + pad_y))
        return QRect(qx0, qy0, qx1 - qx0, qy1 - qy0)

    def _hit_axis_strip(self, event) -> tuple[str, Any, Any] | None:
        if event.x is None or event.y is None or not self.figure.axes:
            return None
        dpr = max(1.0, float(getattr(self.canvas, "device_pixel_ratio", 1.0)))
        grid_axes = self._rendered_axes
        if grid_axes is None:
            grid_axes = np.array([self.figure.axes], dtype=object)
        n_r, n_c = grid_axes.shape

        if self._shared_xlabel_text is not None:
            hit_sxl, _ = self._shared_xlabel_text.contains(event)
            if not hit_sxl:
                sxl_bb = self._text_window_extent_safe(self._shared_xlabel_text)
                if sxl_bb is not None:
                    hit_sxl = (
                        (sxl_bb.x0 - 6.0 * dpr) <= event.x <= (sxl_bb.x1 + 6.0 * dpr)
                        and (sxl_bb.y0 - 4.0 * dpr) <= event.y <= (sxl_bb.y1 + 4.0 * dpr)
                    )
            if hit_sxl:
                ax_ref = grid_axes[-1, 0]
                return ("xlabel", ax_ref, ax_ref.get_window_extent())
        if self._shared_ylabel_text is not None:
            hit_syl, _ = self._shared_ylabel_text.contains(event)
            if not hit_syl:
                syl_bb = self._text_window_extent_safe(self._shared_ylabel_text)
                if syl_bb is not None:
                    hit_syl = (
                        (syl_bb.x0 - 4.0 * dpr) <= event.x <= (syl_bb.x1 + 4.0 * dpr)
                        and (syl_bb.y0 - 6.0 * dpr) <= event.y <= (syl_bb.y1 + 6.0 * dpr)
                    )
            if hit_syl:
                ax_ref = grid_axes[0, 0]
                return ("ylabel", ax_ref, ax_ref.get_window_extent())
        # Check explicit axis label text hits first across plot grid axes (exclude colorbar cax)
        for ax in grid_axes.ravel():
            bbox = ax.get_window_extent()
            if ax.xaxis.label.get_text():
                hit_xl, _ = ax.xaxis.label.contains(event)
                if not hit_xl:
                    xl_bb = self._text_window_extent_safe(ax.xaxis.label)
                    if xl_bb is not None:
                        hit_xl = (
                            (xl_bb.x0 - 6.0 * dpr) <= event.x <= (xl_bb.x1 + 6.0 * dpr)
                            and (xl_bb.y0 - 4.0 * dpr) <= event.y <= (xl_bb.y1 + 4.0 * dpr)
                        )
                if hit_xl:
                    return ("xlabel", ax, bbox)
            if ax.yaxis.label.get_text():
                hit_yl, _ = ax.yaxis.label.contains(event)
                if not hit_yl:
                    yl_bb = self._text_window_extent_safe(ax.yaxis.label)
                    if yl_bb is not None:
                        hit_yl = (
                            (yl_bb.x0 - 4.0 * dpr) <= event.x <= (yl_bb.x1 + 4.0 * dpr)
                            and (yl_bb.y0 - 6.0 * dpr) <= event.y <= (yl_bb.y1 + 6.0 * dpr)
                        )
                if hit_yl:
                    return ("ylabel", ax, bbox)

        yl_right_limit: float | None = None
        if self._shared_ylabel_text is not None:
            yl_bb = self._text_window_extent_safe(self._shared_ylabel_text)
            if yl_bb is not None:
                yl_right_limit = float(yl_bb.x1) + 4.0 * dpr
        else:
            for r in range(n_r):
                yl_bb = self._text_window_extent_safe(grid_axes[r, 0].yaxis.label)
                if yl_bb is not None:
                    yl_right_limit = max(yl_right_limit or 0.0, float(yl_bb.x1) + 4.0 * dpr)

        xl_top_limit: float | None = None
        if self._shared_xlabel_text is not None:
            xl_bb = self._text_window_extent_safe(self._shared_xlabel_text)
            if xl_bb is not None:
                xl_top_limit = float(xl_bb.y1) + 4.0 * dpr
        else:
            for c in range(n_c):
                xl_bb = self._text_window_extent_safe(grid_axes[n_r - 1, c].xaxis.label)
                if xl_bb is not None:
                    xl_top_limit = max(xl_top_limit or 0.0, float(xl_bb.y1) + 4.0 * dpr)

        # Y-axis strip ONLY belongs to the leftmost column (c == 0) so inner panels stay pickable!
        for r in range(n_r):
            ax = grid_axes[r, 0]
            bbox = ax.get_window_extent()
            if event.x <= bbox.x0 + 4.0 * dpr and bbox.y0 <= event.y <= bbox.y1:
                y_title_cut = (
                    min(bbox.x0 - 24.0 * dpr, yl_right_limit)
                    if yl_right_limit is not None
                    else max(16.0 * dpr, bbox.x0 - 42.0 * dpr)
                )
                if event.x <= max(16.0 * dpr, y_title_cut):
                    return ("ylabel", ax, bbox)
                return ("y", ax, bbox)

        # X-axis strip ONLY belongs to the bottom row (r == n_r - 1) so upper panels stay pickable!
        for c in range(n_c):
            ax = grid_axes[n_r - 1, c]
            bbox = ax.get_window_extent()
            if event.y <= bbox.y0 - 2.0 * dpr and bbox.x0 <= event.x <= bbox.x1:
                x_title_cut = (
                    min(bbox.y0 - 12.0 * dpr, xl_top_limit)
                    if xl_top_limit is not None
                    else 18.0 * dpr
                )
                if event.y <= max(16.0 * dpr, x_title_cut):
                    return ("xlabel", ax, bbox)
                return ("x", ax, bbox)
        return None

    def _hit_group_header(self, event) -> str | None:
        if event.x is None or event.y is None or not self.figure.axes:
            return None
        dpr = max(1.0, float(getattr(self.canvas, "device_pixel_ratio", 1.0)))
        if self._zone_values.get("Group X") and self._outer_gx_patch is not None:
            hit_gx, _ = self._outer_gx_patch.contains(event)
            if hit_gx:
                return "Group X"
            if self._outer_gx_text is not None:
                hit_gxt, _ = self._outer_gx_text.contains(event)
                if hit_gxt:
                    return "Group X"
            grid_axes = self._rendered_axes if self._rendered_axes is not None else np.array([self.figure.axes], dtype=object)
            b_left = grid_axes[0, 0].get_window_extent()
            b_right = grid_axes[0, -1].get_window_extent()
            gx_bb = self.figure.transFigure.transform_bbox(self._outer_gx_patch.get_bbox())
            if b_left.x0 <= event.x <= b_right.x1 and b_left.y1 <= event.y <= gx_bb.y1 + 6.0 * dpr:
                return "Group X"
        if self._zone_values.get("Group Y") and self._outer_gy_patch is not None:
            hit_gy, _ = self._outer_gy_patch.contains(event)
            if hit_gy:
                return "Group Y"
            if self._outer_gy_text is not None:
                hit_gyt, _ = self._outer_gy_text.contains(event)
                if hit_gyt:
                    return "Group Y"
            grid_axes = self._rendered_axes if self._rendered_axes is not None else np.array([self.figure.axes], dtype=object)
            b_top = grid_axes[0, -1].get_window_extent()
            b_bot = grid_axes[-1, -1].get_window_extent()
            gy_bb = self.figure.transFigure.transform_bbox(self._outer_gy_patch.get_bbox())
            if b_bot.y0 <= event.y <= b_top.y1 and b_top.x1 <= event.x <= gy_bb.x1 + 6.0 * dpr:
                return "Group Y"
        return None

    def _resolve_canvas_drag_source(self, pos: QPoint) -> tuple[str, str, str, QRect] | None:
        """Resolve a canvas-local logical QPoint to a draggable assigned zone (zone, col, disp, rect)."""
        if self._done_mode or not self.figure.axes or self._rendered_axes is None:
            return None
        if (
            self._axis_drag is not None
            or self._pan_drag is not None
            or self._lasso_line is not None
            or self._ruler_drag is not None
        ):
            return None
        mx, my = self.canvas.mouseEventCoords(pos)
        ev = SimpleNamespace(x=mx, y=my)
        dpr = max(1.0, float(getattr(self.canvas, "device_pixel_ratio", 1.0)))
        grid_axes = self._rendered_axes

        grp_zone = self._hit_group_header(ev)
        if grp_zone == "Group X" and self._zone_values.get("Group X") and self._outer_gx_patch is not None:
            col = self._zone_values["Group X"]
            b_l = grid_axes[0, 0].get_window_extent()
            b_r = grid_axes[0, -1].get_window_extent()
            gx_bb = self.figure.transFigure.transform_bbox(self._outer_gx_patch.get_bbox())
            rect = self._mpl_bbox_to_qt_rect(b_l.x0, b_l.y1, b_r.x1, gx_bb.y1, pad_x=1, pad_y=1)
            return ("Group X", col, self._display_col(col), rect)
        if grp_zone == "Group Y" and self._zone_values.get("Group Y") and self._outer_gy_patch is not None:
            col = self._zone_values["Group Y"]
            b_t = grid_axes[0, -1].get_window_extent()
            b_b = grid_axes[-1, -1].get_window_extent()
            gy_bb = self.figure.transFigure.transform_bbox(self._outer_gy_patch.get_bbox())
            rect = self._mpl_bbox_to_qt_rect(b_t.x1, b_b.y0, gy_bb.x1, b_t.y1, pad_x=1, pad_y=1)
            return ("Group Y", col, self._display_col(col), rect)

        axis_hit = self._hit_axis_strip(ev)
        if axis_hit is not None:
            axis_kind, ax_hit, _bbox = axis_hit
            if axis_kind == "xlabel" and self._zone_values.get("X"):
                col = self._zone_values["X"]
                lbl_art = self._shared_xlabel_text if self._shared_xlabel_text is not None else ax_hit.xaxis.label
                lbl_bb = self._text_window_extent_safe(lbl_art)
                if lbl_bb is not None:
                    rect = self._mpl_bbox_to_qt_rect(
                        lbl_bb.x0, lbl_bb.y0, lbl_bb.x1, max(lbl_bb.y1, 18.0 * dpr), pad_x=8, pad_y=3
                    )
                else:
                    b_l = grid_axes[-1, 0].get_window_extent()
                    b_r = grid_axes[-1, -1].get_window_extent()
                    rect = self._mpl_bbox_to_qt_rect(b_l.x0, 2.0 * dpr, b_r.x1, 22.0 * dpr)
                return ("X", col, self._display_col(col), rect)
            if axis_kind == "ylabel" and self._zone_values.get("Y"):
                col = self._zone_values["Y"]
                lbl_art = self._shared_ylabel_text if self._shared_ylabel_text is not None else ax_hit.yaxis.label
                lbl_bb = self._text_window_extent_safe(lbl_art)
                if lbl_bb is not None:
                    rect = self._mpl_bbox_to_qt_rect(
                        lbl_bb.x0, lbl_bb.y0, max(lbl_bb.x1, 18.0 * dpr), lbl_bb.y1, pad_x=3, pad_y=8
                    )
                else:
                    b_t = grid_axes[0, 0].get_window_extent()
                    b_b = grid_axes[-1, 0].get_window_extent()
                    rect = self._mpl_bbox_to_qt_rect(2.0 * dpr, b_b.y0, 22.0 * dpr, b_t.y1)
                return ("Y", col, self._display_col(col), rect)
        return None

    def _show_canvas_zone_context_menu(self, zone_name: str) -> None:
        col = self._zone_values.get(zone_name)
        menu = QMenu(self)
        act_rm = None
        if col and not self._done_mode:
            act_rm = menu.addAction(f"Remove '{self._display_col(col)}' from {zone_name}")
        act_settings = None
        act_rename = None
        if zone_name == "X":
            if act_rm is not None:
                menu.addSeparator()
            act_settings = menu.addAction("X Axis Settings…")
            act_rename = menu.addAction("Rename X Axis…")
        elif zone_name == "Y":
            if act_rm is not None:
                menu.addSeparator()
            act_settings = menu.addAction("Y Axis Settings…")
            act_rename = menu.addAction("Rename Y Axis…")
        if menu.isEmpty():
            return
        chosen = menu.exec(QCursor.pos())
        if chosen is None:
            return
        if act_rm is not None and chosen == act_rm:
            self._on_zone_removed(zone_name)
        elif act_settings is not None and chosen == act_settings:
            if zone_name == "X":
                self.open_x_axis_settings()
            else:
                self.open_y_axis_settings()
        elif act_rename is not None and chosen == act_rename:
            if zone_name == "X":
                self._prompt_rename_xlabel()
            else:
                self._prompt_rename_ylabel()

    def _on_canvas_click(self, event) -> None:
        if not self.figure.axes:
            return

        # Right-click on axis or Group X / Group Y header -> quick Remove / Axis Settings menu
        if event.button == 3:
            grp_hit = self._hit_group_header(event)
            if grp_hit is not None:
                self._show_canvas_zone_context_menu(grp_hit)
                return
            axis_hit_rc = self._hit_axis_strip(event)
            if axis_hit_rc is not None:
                kind_rc = axis_hit_rc[0]
                if kind_rc in ("x", "xlabel") and self._zone_values.get("X"):
                    self._show_canvas_zone_context_menu("X")
                    return
                if kind_rc in ("y", "ylabel") and self._zone_values.get("Y"):
                    self._show_canvas_zone_context_menu("Y")
                    return
            return

        # Direct axis double-click -> rename axis label or JMPAxisSettingsDialog; single-click -> pan/zoom drag
        axis_hit = self._hit_axis_strip(event)
        if axis_hit is not None:
            axis_kind, ax, bbox = axis_hit
            if getattr(event, "dblclick", False):
                if axis_kind == "xlabel":
                    self._prompt_rename_xlabel()
                elif axis_kind == "ylabel":
                    self._prompt_rename_ylabel()
                elif axis_kind == "y":
                    self.open_y_axis_settings()
                else:
                    self.open_x_axis_settings()
                return
            if axis_kind in ("xlabel", "ylabel"):
                return
            if event.button == 1:
                self._push_undo_state()
                if axis_kind == "y":
                    rel = (event.y - bbox.y0) / max(1.0, bbox.height)
                    mode = "zoom_high" if rel >= 0.75 else ("zoom_low" if rel <= 0.25 else "pan")
                else:
                    rel = (event.x - bbox.x0) / max(1.0, bbox.width)
                    mode = "zoom_high" if rel >= 0.75 else ("zoom_low" if rel <= 0.25 else "pan")
                self._axis_drag = {
                    "axis": axis_kind,
                    "mode": mode,
                    "ax": ax,
                    "bbox": bbox,
                    "start_x": event.x,
                    "start_y": event.y,
                    "ylim": ax.get_ylim(),
                    "xlim": ax.get_xlim(),
                }
                self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor)
                return

        if not self._done_mode and self._hit_group_header(event) is not None:
            return

        if self._tool_mode == "Help":
            help_text = (
                "Graph Builder Canvas: Drag variables into X, Y, Group X, Group Y, Overlay, or Color drop zones. "
                "Drag axis ends to zoom, drag axis middle to pan, or double-click an axis for Axis Settings."
            )
            QToolTip.showText(QCursor.pos(), help_text, self.canvas)
            self.statusBar().showMessage(help_text, 6000)
            return

        if event.inaxes is None:
            return

        if self._tool_mode == "Magnifier":
            if getattr(event, "dblclick", False):
                self._push_undo_state()
                self._y_axis_settings.minimum = None
                self._y_axis_settings.maximum = None
                self._x_axis_settings.minimum = None
                self._x_axis_settings.maximum = None
                self._last_saved_state = self._capture_state()
                self.render_graph()
                return
            if event.button == 1 and event.xdata is not None and event.ydata is not None:
                self._push_undo_state()
                ax = event.inaxes
                x0, x1 = ax.get_xlim()
                y0, y1 = ax.get_ylim()
                dx = (x1 - x0) / 3.0
                dy = (y1 - y0) / 3.0
                self._y_axis_settings.minimum = event.ydata - dy
                self._y_axis_settings.maximum = event.ydata + dy
                if not self._is_x_categorical():
                    self._x_axis_settings.minimum = event.xdata - dx
                    self._x_axis_settings.maximum = event.xdata + dx
                self._last_saved_state = self._capture_state()
                target_axes = self._rendered_axes.ravel() if self._rendered_axes is not None else self.figure.axes
                for a in target_axes:
                    a.set_ylim(event.ydata - dy, event.ydata + dy)
                    a.set_xlim(event.xdata - dx, event.xdata + dx)
                self.canvas.draw_idle()
            return

        if self._tool_mode in ("Grabber", "Scroller") and event.button == 1:
            self._push_undo_state()
            ax = event.inaxes
            self._pan_drag = {
                "ax": ax,
                "bbox": ax.get_window_extent(),
                "start_x": event.x,
                "start_y": event.y,
                "xlim": ax.get_xlim(),
                "ylim": ax.get_ylim(),
            }
            self.canvas.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        if self._tool_mode == "Lasso" and event.button == 1 and event.xdata is not None and event.ydata is not None:
            self._lasso_ax = event.inaxes
            self._lasso_pts = [(float(event.xdata), float(event.ydata))]
            self._lasso_line = self._lasso_ax.plot(
                [event.xdata], [event.ydata], color="#2563eb", linestyle="--", linewidth=1.2, zorder=25
            )[0]
            self.canvas.draw_idle()
            return

        if self._tool_mode == "Ruler" and event.button == 1 and event.xdata is not None and event.ydata is not None:
            ax = event.inaxes
            if self._ruler_line is not None:
                self._ruler_line.remove()
                self._ruler_line = None
            if self._ruler_annot is not None:
                self._ruler_annot.remove()
                self._ruler_annot = None
            self._ruler_drag = {
                "ax": ax,
                "x0": float(event.xdata),
                "y0": float(event.ydata),
                "px0": float(event.x),
                "py0": float(event.y),
            }
            if len(self._ruler_pts) >= 2:
                self._ruler_pts.clear()
            self._ruler_pts.append((ax, float(event.xdata), float(event.ydata)))
            if len(self._ruler_pts) == 2:
                _a0, x0, y0 = self._ruler_pts[0]
                _a1, x1, y1 = self._ruler_pts[1]
                self._draw_ruler_measurement(ax, x0, y0, x1, y1)
                self._ruler_drag = None
            return

        if self._tool_mode != "Arrow":
            return

        hit = self._fast_hit_test(event)
        hit_rows: set[int] = set()
        if hit is not None:
            hit_rows = set(hit["row_ids"])
        else:
            # Fallback to legacy artist hit-test for bars / non-indexed elements
            for art, row_ids, _lbl in reversed(self._artist_rows):
                if hasattr(art, "get_offsets") or hasattr(art, "get_xdata"):
                    continue
                try:
                    is_hit, _details = art.contains(event)
                except Exception:
                    is_hit = False
                if is_hit:
                    hit_rows.update(row_ids)
                    break

        mods = QApplication.keyboardModifiers()
        multi = bool(mods & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier))
        cur_sel = set(self._model.selected_rows)
        if not hit_rows:
            new_sel: set[int] = set()
        elif multi:
            new_sel = (cur_sel - hit_rows) if hit_rows.issubset(cur_sel) else (cur_sel | hit_rows)
        else:
            new_sel = set() if (cur_sel == hit_rows) else hit_rows

        self._syncing_selection = True
        self._model.set_selected_rows(new_sel)
        self._syncing_selection = False
        if not self._update_selection_in_place(new_sel):
            self.render_graph()

    def _fast_hit_test(self, event) -> dict[str, Any] | None:
        """Vectorized <1 ms pixel-space hit-test for Points and Lines (including batched LineCollections)."""
        ax = getattr(event, "inaxes", None)
        if ax is None or event.xdata is None or event.ydata is None:
            return None
        pdata = self._pick_index.get(ax)
        if not pdata:
            return None

        # Compute data->pixel transform safely for both linear and log axes
        is_log_x = ax.get_xscale() == "log"
        is_log_y = ax.get_yscale() == "log"
        try:
            if is_log_x or is_log_y:
                q_px = ax.transData.transform([[float(event.xdata), float(event.ydata)]])[0]
                sx = sy = 0.0
            else:
                p_origin, p_unit = ax.transData.transform([[0.0, 0.0], [1.0, 1.0]])
                sx = float(p_unit[0] - p_origin[0])
                sy = float(p_unit[1] - p_origin[1])
                q_px = None
                if not (np.isfinite(sx) and np.isfinite(sy)) or (abs(sx) < 1e-9 and abs(sy) < 1e-9):
                    return None
        except Exception:
            return None

        qx = float(event.xdata)
        qy = float(event.ydata)

        best_hit: dict[str, Any] | None = None
        best_dist = 9.5  # px threshold for effortless JMP-feel picking

        # 1. Points hit-test (tightest priority if cursor is right over a point)
        for pt_rec in pdata.get("points", ()):
            px_arr = pt_rec["x"]
            py_arr = pt_rec["y"]
            if px_arr.size == 0:
                continue
            if is_log_x or is_log_y:
                pts_px = ax.transData.transform(np.column_stack([px_arr, py_arr]))
                dx = pts_px[:, 0] - q_px[0]
                dy = pts_px[:, 1] - q_px[1]
            else:
                dx = (px_arr - qx) * sx
                dy = (py_arr - qy) * sy
            d2 = dx * dx + dy * dy
            # Ignore NaNs safely
            if not np.any(np.isfinite(d2)):
                continue
            idx = int(np.nanargmin(d2))
            d_min = float(math.sqrt(max(0.0, float(d2[idx]))))
            if d_min <= best_dist:
                best_dist = d_min
                row_id = int(pt_rec["row_ids"][idx])
                row_set = {row_id}
                x_val = float(px_arr[idx])
                y_val = float(py_arr[idx])
                x_cats = pt_rec.get("x_cats") or []
                if x_cats:
                    ci = int(round(x_val))
                    x_str = x_cats[ci] if 0 <= ci < len(x_cats) else f"{x_val:.4g}"
                else:
                    x_str = f"{x_val:.4g}"
                parts: list[str] = []
                # If Overlay or SN is available, label unit cleanly and link unit rows if Line is also active
                ov_c = pt_rec.get("ov_codes")
                sn_c = pt_rec.get("sn_codes")
                unit_line_xy: tuple[np.ndarray, np.ndarray] | None = None
                unit_color = "#1d4ed8"
                if ov_c is not None and 0 <= int(ov_c[idx]) < len(pt_rec["ov_lbls"]):
                    ov_lbl = str(pt_rec["ov_lbls"][int(ov_c[idx])])
                    parts.append(f"{pt_rec['ov_col']}: {ov_lbl}")
                    # Expand to full unit trajectory if Line overlay is present
                    line_info = pdata.get("lines")
                    if line_info:
                        for u in line_info.get("units", ()):
                            if row_id in u["row_set"]:
                                row_set = set(u["row_set"])
                                unit_line_xy = (u["xs"], u["ys"])
                                unit_color = u["color"]
                                break
                elif sn_c is not None and 0 <= int(sn_c[idx]) < len(pt_rec["sn_lbls"]):
                    parts.append(f"{pt_rec['sn_col']}: {pt_rec['sn_lbls'][int(sn_c[idx])]}")
                parts.append(f"{pt_rec.get('x_col') or 'X'}: {x_str}")
                parts.append(f"{pt_rec.get('y_col') or 'Y'}: {y_val:.4g}")
                best_hit = {
                    "kind": "point",
                    "ax": ax,
                    "key": ("pt", id(ax), row_id),
                    "row_ids": row_set,
                    "x": x_val,
                    "y": y_val,
                    "line_xy": unit_line_xy,
                    "color": unit_color,
                    "label": "\n".join(parts),
                }

        # 2. Vectorized Line segment hit-test (works for BOTH individual Line2D and batched LineCollection!)
        line_info = pdata.get("lines")
        if line_info is not None and best_hit is None:
            x0 = line_info["x0"]
            y0 = line_info["y0"]
            x1 = line_info["x1"]
            y1 = line_info["y1"]
            if x0.size > 0:
                if is_log_x or is_log_y:
                    p0_px = ax.transData.transform(np.column_stack([x0, y0]))
                    p1_px = ax.transData.transform(np.column_stack([x1, y1]))
                    ax_dx = p1_px[:, 0] - p0_px[:, 0]
                    ax_dy = p1_px[:, 1] - p0_px[:, 1]
                    q_dx = q_px[0] - p0_px[:, 0]
                    q_dy = q_px[1] - p0_px[:, 1]
                else:
                    ax_dx = (x1 - x0) * sx
                    ax_dy = (y1 - y0) * sy
                    q_dx = (qx - x0) * sx
                    q_dy = (qy - y0) * sy
                seg_l2 = ax_dx * ax_dx + ax_dy * ax_dy
                t = np.where(seg_l2 > 1e-9, (q_dx * ax_dx + q_dy * ax_dy) / np.maximum(seg_l2, 1e-9), 0.0)
                t = np.clip(t, 0.0, 1.0)
                rx = q_dx - t * ax_dx
                ry = q_dy - t * ax_dy
                d2 = rx * rx + ry * ry
                if np.any(np.isfinite(d2)):
                    s_idx = int(np.nanargmin(d2))
                    d_min = float(math.sqrt(max(0.0, float(d2[s_idx]))))
                    if d_min <= 8.5:
                        uid = int(line_info["uid"][s_idx])
                        unit = line_info["units"][uid]
                        # Snap readout to nearest vertex along the hovered line
                        ux, uy = unit["xs"], unit["ys"]
                        if is_log_x or is_log_y:
                            upx = ax.transData.transform(np.column_stack([ux, uy]))
                            vd2 = (upx[:, 0] - q_px[0]) ** 2 + (upx[:, 1] - q_px[1]) ** 2
                        else:
                            vd2 = ((ux - qx) * sx) ** 2 + ((uy - qy) * sy) ** 2
                        vi = int(np.nanargmin(vd2)) if vd2.size else 0
                        vx = float(ux[vi]) if ux.size else qx
                        vy = float(uy[vi]) if uy.size else qy
                        lbl_full = f"{unit['label']}\nY: {vy:.4g}"
                        best_hit = {
                            "kind": "line",
                            "ax": ax,
                            "key": ("ln", id(ax), uid, vi),
                            "row_ids": set(unit["row_set"]),
                            "x": vx,
                            "y": vy,
                            "line_xy": (ux, uy),
                            "color": unit["color"],
                            "label": lbl_full,
                        }

        return best_hit

    def _is_x_categorical(self) -> bool:
        x_col = self._zone_values.get("X")
        return bool(x_col and self._model.column_types.get(x_col) != "Numeric")

    def _on_canvas_hover(self, event) -> None:
        # 1. Active direct axis pan/zoom drag
        if self._axis_drag is not None and event.x is not None and event.y is not None:
            drag = self._axis_drag
            bbox = drag["bbox"]
            if drag["axis"] == "y":
                y0, y1 = drag["ylim"]
                dy_px = event.y - drag["start_y"]
                if drag["mode"] == "pan":
                    dy_data = (dy_px / max(1.0, bbox.height)) * (y1 - y0)
                    ny0, ny1 = y0 - dy_data, y1 - dy_data
                elif drag["mode"] == "zoom_high":
                    scale = float(np.exp(-dy_px / max(40.0, bbox.height * 0.5)))
                    ny0, ny1 = y0, y0 + (y1 - y0) * scale
                else:
                    scale = float(np.exp(dy_px / max(40.0, bbox.height * 0.5)))
                    ny0, ny1 = y1 - (y1 - y0) * scale, y1
                self._y_axis_settings.minimum = float(min(ny0, ny1))
                self._y_axis_settings.maximum = float(max(ny0, ny1))
                target_axes = self._rendered_axes.ravel() if self._rendered_axes is not None else self.figure.axes
                for a in target_axes:
                    a.set_ylim(ny0, ny1)
            else:
                x0, x1 = drag["xlim"]
                dx_px = event.x - drag["start_x"]
                if drag["mode"] == "pan":
                    dx_data = (dx_px / max(1.0, bbox.width)) * (x1 - x0)
                    nx0, nx1 = x0 - dx_data, x1 - dx_data
                elif drag["mode"] == "zoom_high":
                    scale = float(np.exp(-dx_px / max(40.0, bbox.width * 0.5)))
                    nx0, nx1 = x0, x0 + (x1 - x0) * scale
                else:
                    scale = float(np.exp(dx_px / max(40.0, bbox.width * 0.5)))
                    nx0, nx1 = x1 - (x1 - x0) * scale, x1
                if not self._is_x_categorical():
                    self._x_axis_settings.minimum = float(min(nx0, nx1))
                    self._x_axis_settings.maximum = float(max(nx0, nx1))
                target_axes = self._rendered_axes.ravel() if self._rendered_axes is not None else self.figure.axes
                for a in target_axes:
                    a.set_xlim(nx0, nx1)
            self.canvas.draw_idle()
            return

        # 2. Active Grabber / Scroller plot pan drag
        if self._pan_drag is not None and event.x is not None and event.y is not None:
            drag = self._pan_drag
            bbox = drag["bbox"]
            x0, x1 = drag["xlim"]
            y0, y1 = drag["ylim"]
            dx_data = ((event.x - drag["start_x"]) / max(1.0, bbox.width)) * (x1 - x0)
            dy_data = ((event.y - drag["start_y"]) / max(1.0, bbox.height)) * (y1 - y0)
            nx0, nx1 = x0 - dx_data, x1 - dx_data
            ny0, ny1 = y0 - dy_data, y1 - dy_data
            self._y_axis_settings.minimum = float(min(ny0, ny1))
            self._y_axis_settings.maximum = float(max(ny0, ny1))
            if not self._is_x_categorical():
                self._x_axis_settings.minimum = float(min(nx0, nx1))
                self._x_axis_settings.maximum = float(max(nx0, nx1))
            target_axes = self._rendered_axes.ravel() if self._rendered_axes is not None else self.figure.axes
            for a in target_axes:
                a.set_xlim(nx0, nx1)
                a.set_ylim(ny0, ny1)
            self.canvas.draw_idle()
            return

        # 3. Active Lasso freehand draw
        if self._lasso_line is not None and event.inaxes == self._lasso_ax and event.xdata is not None and event.ydata is not None:
            self._lasso_pts.append((float(event.xdata), float(event.ydata)))
            xs, ys = zip(*self._lasso_pts)
            self._lasso_line.set_data(xs, ys)
            self.canvas.draw_idle()
            return

        # 3b. Active Ruler drag measurement
        if self._ruler_drag is not None and event.inaxes == self._ruler_drag["ax"] and event.xdata is not None and event.ydata is not None:
            self._draw_ruler_measurement(
                self._ruler_drag["ax"],
                self._ruler_drag["x0"],
                self._ruler_drag["y0"],
                float(event.xdata),
                float(event.ydata),
            )
            return

        # 4. Hovering over Y-axis, X-axis strip, or draggable Group X/Y headers sets OpenHandCursor
        if self._hit_axis_strip(event) is not None or (not self._done_mode and self._hit_group_header(event) is not None):
            self.canvas.setCursor(Qt.CursorShape.OpenHandCursor)
            return
        else:
            self.canvas.setCursor(make_tool_cursor(self._tool_mode))

        if event.inaxes is None:
            hid_any = False
            for ch in (self._crosshair_v, self._crosshair_h):
                if ch is not None and ch.get_visible():
                    ch.set_visible(False)
                    hid_any = True
            if hid_any:
                self._blit_interactive_artists([])
            return

        # 5. Crosshair live X/Y coordinate readout (60 FPS blitting)
        if self._tool_mode == "Crosshair" and event.xdata is not None and event.ydata is not None:
            ax = event.inaxes
            use_blit = self._blit_bg is not None and os.environ.get("QT_QPA_PLATFORM") != "offscreen"
            if self._crosshair_v is None or self._crosshair_v.axes is not ax:
                if self._crosshair_v is not None:
                    try:
                        self._crosshair_v.remove()
                    except Exception:
                        pass
                self._crosshair_v = ax.axvline(event.xdata, color="#64748b", linestyle="--", linewidth=0.9, zorder=20, animated=use_blit)
            else:
                self._crosshair_v.set_xdata([event.xdata, event.xdata])
                self._crosshair_v.set_visible(True)
            if self._crosshair_h is None or self._crosshair_h.axes is not ax:
                if self._crosshair_h is not None:
                    try:
                        self._crosshair_h.remove()
                    except Exception:
                        pass
                self._crosshair_h = ax.axhline(event.ydata, color="#64748b", linestyle="--", linewidth=0.9, zorder=20, animated=use_blit)
            else:
                self._crosshair_h.set_ydata([event.ydata, event.ydata])
                self._crosshair_h.set_visible(True)
            msg = f"X={event.xdata:.4g}, Y={event.ydata:.4g}"
            QToolTip.showText(QCursor.pos(), msg, self.canvas)
            self.statusBar().showMessage(msg, 2000)
            self._blit_interactive_artists([self._crosshair_v, self._crosshair_h])
            return

        if self._hover_annot is None or self._tool_mode != "Arrow":
            return

        # 60 FPS hover throttle so rapid cursor motion stays silky smooth
        now_ts = time.perf_counter()
        if (now_ts - self._last_hover_ts) < 0.016:
            return
        self._last_hover_ts = now_ts

        was_visible = bool(
            self._hover_annot.get_visible()
            or (self._hover_line is not None and self._hover_line.get_visible())
            or (self._hover_pt is not None and self._hover_pt.get_visible())
        )
        hit = self._fast_hit_test(event)
        if hit is not None:
            h_key = hit["key"]
            if h_key == self._last_hover_key and was_visible:
                return
            self._last_hover_key = h_key
            ax_h = hit["ax"]
            use_blit = self._blit_bg is not None and os.environ.get("QT_QPA_PLATFORM") != "offscreen"

            # Re-parent animated hover artists if cursor moved across faceted subplot panels
            if self._hover_annot.axes is not ax_h:
                try:
                    self._hover_annot.remove()
                except Exception:
                    pass
                is_dark_h = get_current_theme() == "dark"
                self._hover_annot = ax_h.annotate(
                    "", xy=(0, 0), xytext=(12, 12), textcoords="offset points",
                    bbox=dict(boxstyle="round,pad=0.35", fc="#1e293b" if is_dark_h else "#ffffff", ec="#1e56a0", lw=1.0),
                    fontsize=9.0, fontweight="bold", color="#f1f5f9" if is_dark_h else "#1f2328", zorder=25,
                )
                if use_blit:
                    self._hover_annot.set_animated(True)
            if self._hover_line is None or self._hover_line.axes is not ax_h:
                if self._hover_line is not None:
                    try:
                        self._hover_line.remove()
                    except Exception:
                        pass
                self._hover_line = ax_h.plot([], [], color="#1d4ed8", linewidth=2.6, alpha=0.95, zorder=23, antialiased=True)[0]
                if use_blit:
                    self._hover_line.set_animated(True)
            if self._hover_pt is None or self._hover_pt.axes is not ax_h:
                if self._hover_pt is not None:
                    try:
                        self._hover_pt.remove()
                    except Exception:
                        pass
                self._hover_pt = ax_h.scatter(
                    [], [], s=85, facecolors="none", edgecolors="#1d4ed8", linewidths=2.0, zorder=24
                )
                if use_blit:
                    self._hover_pt.set_animated(True)

            # Smart edge-safe tooltip offset so tooltip never clips past right/top border (reversed-axis safe)
            x_a, x_b = ax_h.get_xlim()
            y_a, y_b = ax_h.get_ylim()
            x_lo_a, x_hi_a = min(x_a, x_b), max(x_a, x_b)
            y_lo_a, y_hi_a = min(y_a, y_b), max(y_a, y_b)
            rel_x = (hit["x"] - x_lo_a) / max(1e-9, x_hi_a - x_lo_a)
            rel_y = (hit["y"] - y_lo_a) / max(1e-9, y_hi_a - y_lo_a)
            if x_b < x_a:
                rel_x = 1.0 - rel_x
            if y_b < y_a:
                rel_y = 1.0 - rel_y
            ox = -12 if rel_x > 0.72 else 12
            oy = -14 if rel_y > 0.78 else 12
            self._hover_annot.xy = (hit["x"], hit["y"])
            self._hover_annot.set_position((ox, oy))
            self._hover_annot.set_ha("right" if ox < 0 else "left")
            self._hover_annot.set_va("top" if oy < 0 else "bottom")
            self._hover_annot.set_text(hit["label"])
            self._hover_annot.set_visible(True)

            if self._hover_line is not None:
                if hit["line_xy"] is not None:
                    self._hover_line.set_data(hit["line_xy"][0], hit["line_xy"][1])
                    self._hover_line.set_color(hit.get("color", "#1d4ed8"))
                    self._hover_line.set_visible(True)
                else:
                    self._hover_line.set_visible(False)

            if self._hover_pt is not None:
                self._hover_pt.set_offsets(np.array([[hit["x"], hit["y"]]], dtype=float))
                self._hover_pt.set_edgecolors([hit.get("color", "#1d4ed8")])
                self._hover_pt.set_visible(True)

            self._blit_interactive_artists([self._hover_line, self._hover_pt, self._hover_annot])
            return

        if was_visible:
            self._last_hover_key = None
            self._hover_annot.set_visible(False)
            if self._hover_line is not None:
                self._hover_line.set_visible(False)
            if self._hover_pt is not None:
                self._hover_pt.set_visible(False)
            self._blit_interactive_artists([])

    def _draw_ruler_measurement(self, ax, x0: float, y0: float, x1: float, y1: float) -> None:
        if self._ruler_line is not None:
            self._ruler_line.remove()
            self._ruler_line = None
        if self._ruler_annot is not None:
            self._ruler_annot.remove()
            self._ruler_annot = None
        dx = x1 - x0
        dy = y1 - y0
        dist = float(np.hypot(dx, dy))
        self._ruler_line = ax.plot([x0, x1], [y0, y1], color="#d97706", marker="o", markersize=4, linewidth=1.4, zorder=25)[0]
        msg = f"ΔX={dx:.4g}, ΔY={dy:.4g}, Dist={dist:.4g}"
        self._ruler_annot = ax.annotate(
            msg, xy=((x0 + x1) / 2.0, (y0 + y1) / 2.0), xytext=(8, 8), textcoords="offset points",
            bbox=dict(boxstyle="round,pad=0.3", fc="#fffbeb", ec="#d97706", lw=0.9),
            fontsize=8, color="#1f2328", zorder=26,
        )
        self.statusBar().showMessage(msg, 6000)
        self.canvas.draw_idle()

    def _on_canvas_release(self, event) -> None:
        if self._axis_drag is not None:
            self._axis_drag = None
            self._last_saved_state = self._capture_state()
            self.canvas.setCursor(Qt.CursorShape.OpenHandCursor if self._hit_axis_strip(event) else make_tool_cursor(self._tool_mode))
            return
        if self._pan_drag is not None:
            self._pan_drag = None
            self._last_saved_state = self._capture_state()
            self.canvas.setCursor(make_tool_cursor(self._tool_mode))
            return
        if self._ruler_drag is not None:
            drag = self._ruler_drag
            self._ruler_drag = None
            if event.x is not None and event.y is not None and event.xdata is not None and event.ydata is not None:
                if np.hypot(event.x - drag["px0"], event.y - drag["py0"]) >= 4.0:
                    self._draw_ruler_measurement(drag["ax"], drag["x0"], drag["y0"], float(event.xdata), float(event.ydata))
                    self._ruler_pts.clear()
            return
        if self._lasso_line is not None:
            lasso_ax = self._lasso_ax
            pts = list(self._lasso_pts)
            self._lasso_pts.clear()
            self._lasso_line.remove()
            self._lasso_line = None
            self._lasso_ax = None
            if len(pts) >= 3:
                poly = MplPath(pts)
                selected: set[int] = set()
                items = [(lasso_ax, self._pick_index[lasso_ax])] if (lasso_ax is not None and lasso_ax in self._pick_index) else list(self._pick_index.items())
                for _ax_p, pdata in items:
                    for pt_rec in pdata.get("points", ()):
                        if pt_rec["x"].size:
                            inside = poly.contains_points(np.column_stack([pt_rec["x"], pt_rec["y"]]))
                            if np.any(inside):
                                selected.update(pt_rec["row_ids"][inside].tolist())
                    line_info = pdata.get("lines")
                    if line_info:
                        for u in line_info.get("units", ()):
                            if u["xs"].size and np.any(poly.contains_points(np.column_stack([u["xs"], u["ys"]]))):
                                selected.update(u["row_set"])
                self._syncing_selection = True
                self._model.set_selected_rows(selected)
                self._syncing_selection = False
                if not self._update_selection_in_place(selected):
                    self.render_graph()
            else:
                self.canvas.draw_idle()

    def _on_rect_selected(self, eclick, erelease) -> None:
        if self._tool_mode == "Selection":
            buf = io.BytesIO()
            self.figure.savefig(buf, format="png", dpi=220, bbox_inches="tight", facecolor=self.figure.get_facecolor())
            img = QImage.fromData(buf.getvalue(), "PNG")
            if not img.isNull():
                QApplication.clipboard().setImage(img)
                self.statusBar().showMessage("Copied high-DPI chart PNG to clipboard", 4000)
            return
        if self._tool_mode == "Magnifier":
            if eclick.xdata is None or erelease.xdata is None:
                return
            self._push_undo_state()
            x0, x1 = sorted([eclick.xdata, erelease.xdata])
            y0, y1 = sorted([eclick.ydata, erelease.ydata])
            self._y_axis_settings.minimum = float(y0)
            self._y_axis_settings.maximum = float(y1)
            if not self._is_x_categorical():
                self._x_axis_settings.minimum = float(x0)
                self._x_axis_settings.maximum = float(x1)
            self._last_saved_state = self._capture_state()
            target_axes = self._rendered_axes.ravel() if self._rendered_axes is not None else self.figure.axes
            for a in target_axes:
                a.set_xlim(x0, x1)
                a.set_ylim(y0, y1)
            self.canvas.draw_idle()
            return
        self._on_box_brush(eclick, erelease)

    def _on_box_brush(self, eclick, erelease) -> None:
        if eclick.xdata is None or erelease.xdata is None:
            return
        x0, x1 = sorted([eclick.xdata, erelease.xdata])
        y0, y1 = sorted([eclick.ydata, erelease.ydata])
        brushed: set[int] = set()
        brush_ax = getattr(eclick, "inaxes", None)
        items = [(brush_ax, self._pick_index[brush_ax])] if (brush_ax is not None and brush_ax in self._pick_index) else list(self._pick_index.items())
        for _ax_p, pdata in items:
            for pt_rec in pdata.get("points", ()):
                if pt_rec["x"].size:
                    in_box = (pt_rec["x"] >= x0) & (pt_rec["x"] <= x1) & (pt_rec["y"] >= y0) & (pt_rec["y"] <= y1)
                    if np.any(in_box):
                        brushed.update(pt_rec["row_ids"][in_box].tolist())
            line_info = pdata.get("lines")
            if line_info:
                for u in line_info.get("units", ()):
                    if u["xs"].size and np.any((u["xs"] >= x0) & (u["xs"] <= x1) & (u["ys"] >= y0) & (u["ys"] <= y1)):
                        brushed.update(u["row_set"])
        self._syncing_selection = True
        self._model.set_selected_rows(brushed)
        self._syncing_selection = False
        if not self._update_selection_in_place(brushed):
            self.render_graph()

    def _schedule_resize_redraw(self) -> None:
        if hasattr(self, "_resize_timer") and (self._zone_values.get("X") or self._zone_values.get("Y")):
            if not self._resize_timer.isActive():
                self._resize_timer.start()

    def _on_main_splitter_moved(self, _pos: int, _index: int) -> None:
        sizes = self.main_splitter.sizes()
        if (
            self._local_filter_panel is not None
            and self._local_filter_panel.isVisible()
            and len(sizes) >= 1
            and sizes[0] >= self._local_filter_panel.minimumWidth()
        ):
            self._saved_filter_panel_width = int(sizes[0])
        if (
            self.left_panel.isVisible()
            and len(sizes) >= 2
            and sizes[1] >= self.left_panel.minimumWidth()
        ):
            self._saved_left_panel_width = int(sizes[1])
        if len(sizes) >= 2:
            self._expected_splitter_sizes = (int(sizes[0]), int(sizes[1]))
        cur_total = int(self.main_splitter.width())
        if cur_total > 0:
            self._last_splitter_total_width = cur_total
        self._schedule_resize_redraw()

    def _on_canvas_resized(self, _w: int, _h: int) -> None:
        cur_total = int(self.main_splitter.width())
        sizes = self.main_splitter.sizes()
        cur_pair = (int(sizes[0]), int(sizes[1])) if len(sizes) >= 2 else None
        if (
            cur_pair is not None
            and cur_total > 0
            and cur_total == self._last_splitter_total_width
            and cur_pair != self._expected_splitter_sizes
        ):
            if (
                self._local_filter_panel is not None
                and self._local_filter_panel.isVisible()
                and cur_pair[0] >= self._local_filter_panel.minimumWidth()
            ):
                self._saved_filter_panel_width = cur_pair[0]
            if self.left_panel.isVisible() and cur_pair[1] >= self.left_panel.minimumWidth():
                self._saved_left_panel_width = cur_pair[1]
            self._expected_splitter_sizes = cur_pair
        if cur_total > 0:
            self._last_splitter_total_width = cur_total
        self._schedule_resize_redraw()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._schedule_resize_redraw()

    def _on_resize_redraw(self) -> None:
        if not (self._zone_values.get("X") or self._zone_values.get("Y")):
            return
        cur_sz = (int(self.canvas.width()), int(self.canvas.height()))
        if cur_sz == self._last_rendered_canvas_size:
            return
        self.render_graph()

    # ── Close Prompt & Exports ───────────────────────────────────────────
    def closeEvent(self, event) -> None:  # noqa: N802
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or getattr(self, "_suppress_close_prompt", False):
            self._disconnect_signals()
            event.accept()
            super().closeEvent(event)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Save Graph?")
        box.setText("Do you want to save this Graph Builder view before closing?")
        btn_save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_cancel:
            event.ignore()
            return
        if clicked == btn_save:
            path_str, selected_filter = QFileDialog.getSaveFileName(
                self,
                "Save Graph",
                f"{self._model.name}_Graph.png",
                "PNG (*.png);;PDF (*.pdf);;PowerPoint (*.pptx)",
            )
            if not path_str:
                event.ignore()
                return
            p = Path(path_str)
            ext = p.suffix.lower()
            if not ext:
                ext = ".pdf" if "PDF" in selected_filter else (".pptx" if "PowerPoint" in selected_filter else ".png")
                p = p.with_suffix(ext)
            fmt = "pdf" if ext == ".pdf" else ("pptx" if ext == ".pptx" else "png")
            if not self._save_to_path(p, fmt):
                event.ignore()
                return
        self._disconnect_signals()
        event.accept()
        super().closeEvent(event)

    def _export_chart(self, fmt: str) -> None:
        tabulate_pixmap: QPixmap | None = None
        tabulate_grid: dict[str, Any] | None = None
        is_offscreen = os.environ.get("QT_QPA_PLATFORM") == "offscreen"
        if fmt in ("pdf", "pptx") and not is_offscreen:
            lineage = self._model.lineage_models() if hasattr(self._model, "lineage_models") else [self._model]
            dlg = ExportModeDialog(self, available_models=lineage)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            if dlg.selected_mode() == "chart_and_tabulate":
                tab_model = dlg.selected_tabulate_model() or self._model
                tabulate_pixmap, tabulate_grid = self._capture_tabulate_for_export(tab_model)
                if tabulate_pixmap is None and tabulate_grid is None:
                    return
        ext_map = {"png": "PNG (*.png)", "pdf": "PDF (*.pdf)", "pptx": "PowerPoint (*.pptx)", "xlsx": "Excel (*.xlsx)"}
        path_str, _ = QFileDialog.getSaveFileName(self, f"Export {fmt.upper()}", f"{self._model.name}_Graph.{fmt}", ext_map[fmt])
        if not path_str:
            return
        self._save_to_path(Path(path_str), fmt, tabulate_pixmap=tabulate_pixmap, tabulate_grid=tabulate_grid)

    def _capture_tabulate_for_export(
        self, tabulate_model: JMPDataTableModel | None = None
    ) -> tuple[QPixmap | None, dict[str, Any] | None]:
        from jmp_tabulate import JMPTabulateWindow

        target_model = tabulate_model or self._model
        tab_win = JMPTabulateWindow(target_model, lang=self._lang, parent=self)
        tab_win.setWindowTitle(f"{target_model.name} - Tabulate (Build Table & Confirm Export)")
        confirmed: dict[str, Any] = {"ok": False, "pixmap": None, "grid": None}
        loop = QEventLoop(self)

        btn_confirm = QPushButton("Confirm & Export Report")
        btn_confirm.setStyleSheet(
            "QPushButton { background-color: #1e56a0; color: #ffffff; font-weight: 700; "
            "padding: 5px 12px; border-radius: 4px; }"
            "QPushButton:hover { background-color: #174584; }"
        )

        def _on_confirm() -> None:
            confirmed["ok"] = True
            grid_fn = getattr(tab_win, "get_table_export_grid", None)
            if callable(grid_fn):
                confirmed["grid"] = grid_fn()
            render_fn = getattr(tab_win, "render_table_pixmap", None)
            if callable(render_fn):
                pm = render_fn()
                if pm is not None and not pm.isNull():
                    confirmed["pixmap"] = pm
            tab_win._suppress_close_prompt = True
            tab_win.close()

        btn_confirm.clicked.connect(_on_confirm)
        if hasattr(tab_win, "statusBar") and tab_win.statusBar() is not None:
            tab_win.statusBar().addPermanentWidget(btn_confirm)

        orig_close = tab_win.closeEvent

        def _on_close(ev) -> None:
            orig_close(ev)
            if ev.isAccepted():
                loop.quit()

        tab_win.closeEvent = _on_close  # type: ignore[method-assign]
        tab_win.show()
        loop.exec()

        if not confirmed["ok"]:
            return None, None
        return confirmed["pixmap"], confirmed["grid"]

    def _export_figure_with_decorations(self, save_fn) -> None:
        """Temporarily draw Chart Title (top) and Right-Side Legend on self.figure with zero-overlap alignment."""
        is_dark = get_current_theme() == "dark"
        fg_col = "#f1f5f9" if is_dark else "#1f2328"
        title_txt = self.lbl_graph_title.text().strip()
        if not title_txt or title_txt == "Title":
            y_c = self._zone_values.get("Y")
            x_c = self._zone_values.get("X")
            title_txt = " vs. ".join([p for p in (y_c, x_c) if p]) or self._model.name

        added_texts: list[Any] = []
        added_patches: list[Any] = []
        added_lines: list[Any] = []
        orig_top = self.figure.subplotpars.top
        orig_right = self.figure.subplotpars.right
        has_legend = bool(self._last_legend_entries) and not self._has_colorbar
        has_gx = self._outer_gx_patch is not None
        has_gy = self._outer_gy_patch is not None

        # Hide transient hover overlays cleanly during export
        for h_art in (self._hover_line, self._hover_pt, self._hover_annot):
            if h_art is not None:
                h_art.set_visible(False)

        try:
            new_top = min(orig_top, 0.805 if has_gx else 0.905)
            if has_legend:
                new_right = min(orig_right, 0.755 if has_gy else 0.815)
            else:
                new_right = orig_right
            if abs(new_top - orig_top) > 1e-4 or abs(new_right - orig_right) > 1e-4:
                self.figure.subplots_adjust(top=new_top, right=new_right)

            # Reposition outer Group X / Group Y headers FLUSH with shifted subplots!
            outer_gx_top, outer_gy_right = self._reposition_outer_group_headers()

            if title_txt:
                title_y = min(0.985, outer_gx_top + 0.018)
                t_obj = self.figure.text(
                    0.5 * (self.figure.subplotpars.left + new_right),
                    title_y,
                    title_txt,
                    ha="center",
                    va="bottom",
                    fontsize=12.5,
                    fontweight="bold",
                    color=fg_col,
                    zorder=20,
                )
                added_texts.append(t_obj)

            if has_legend:
                leg_x = min(0.955, outer_gy_right + 0.024)
                leg_y = min(0.84, new_top)
                if self._last_legend_title:
                    lt = self.figure.text(
                        leg_x,
                        leg_y,
                        self._display_col(self._last_legend_title),
                        ha="left",
                        va="top",
                        fontsize=9.5,
                        fontweight="bold",
                        color=fg_col,
                        zorder=20,
                    )
                    added_texts.append(lt)
                    leg_y -= 0.044

                for entry in self._last_legend_entries[:14]:
                    lbl = str(entry[0])
                    hex_c = self._custom_color_overrides.get(lbl, str(entry[1]))
                    kind = str(entry[2]) if len(entry) > 2 else "line"
                    yc = leg_y - 0.011
                    if kind == "box":
                        # Miniature JMP vertical boxplot glyph: top/bottom whiskers + hollow white box + median
                        xc = leg_x + 0.010
                        bw, bh = 0.010, 0.012
                        wh_top = Line2D([xc, xc], [yc + bh * 0.5, yc + bh * 0.5 + 0.008], transform=self.figure.transFigure, clip_on=False, color=hex_c, linewidth=1.1, zorder=20)
                        wh_bot = Line2D([xc, xc], [yc - bh * 0.5 - 0.008, yc - bh * 0.5], transform=self.figure.transFigure, clip_on=False, color=hex_c, linewidth=1.1, zorder=20)
                        bx = Rectangle((xc - bw * 0.5, yc - bh * 0.5), bw, bh, transform=self.figure.transFigure, clip_on=False, facecolor="#ffffff" if not is_dark else "#1e293b", edgecolor=hex_c, linewidth=1.0, zorder=21)
                        med_l = Line2D([xc - bw * 0.5, xc + bw * 0.5], [yc, yc], transform=self.figure.transFigure, clip_on=False, color=hex_c, linewidth=1.1, zorder=22)
                        self.figure.lines.extend([wh_top, wh_bot, med_l])
                        added_lines.extend([wh_top, wh_bot, med_l])
                        self.figure.patches.append(bx)
                        added_patches.append(bx)
                    else:
                        ln_s = Line2D([leg_x, leg_x + 0.022], [yc, yc], transform=self.figure.transFigure, clip_on=False, color=hex_c, linewidth=2.2, zorder=20)
                        self.figure.lines.append(ln_s)
                        added_lines.append(ln_s)
                    is_fail_lbl = lbl.strip().casefold() in {"fail", "ng", "oos"}
                    lb = self.figure.text(
                        leg_x + 0.028,
                        yc,
                        lbl,
                        ha="left",
                        va="center",
                        fontsize=9.0,
                        fontstyle="italic" if is_fail_lbl else "normal",
                        fontweight="bold" if is_fail_lbl else "normal",
                        color=fg_col,
                        zorder=20,
                    )
                    added_texts.append(lb)
                    leg_y -= 0.044 if kind == "box" else 0.036

            save_fn(self.figure)
        finally:
            for t in added_texts:
                try:
                    t.remove()
                except Exception:
                    pass
            for p in added_patches:
                try:
                    self.figure.patches.remove(p)
                except Exception:
                    pass
            for ln in added_lines:
                try:
                    self.figure.lines.remove(ln)
                except Exception:
                    pass
            self.figure.subplots_adjust(top=orig_top, right=orig_right)
            self._reposition_outer_group_headers()
            self.canvas.draw_idle()

    def _save_to_path(
        self,
        p: Path,
        fmt: str,
        *,
        tabulate_pixmap: QPixmap | None = None,
        tabulate_grid: dict[str, Any] | None = None,
    ) -> bool:
        try:
            if fmt == "png":
                self._export_figure_with_decorations(
                    lambda fig: fig.savefig(p, dpi=300, bbox_inches="tight", pad_inches=0.18, facecolor=fig.get_facecolor())
                )
            elif fmt == "pdf":
                self._export_figure_with_decorations(
                    lambda fig: export_streamlined_pdf(p, fig, tabulate_pixmap=tabulate_pixmap)
                )
            elif fmt == "pptx":
                self._export_figure_with_decorations(
                    lambda fig: export_streamlined_pptx(
                        p, fig, tabulate_pixmap=tabulate_pixmap, tabulate_grid=tabulate_grid
                    )
                )
            elif fmt == "xlsx":
                export_fn = getattr(self._model, "export_dataframe", None)
                export_df = export_fn() if callable(export_fn) else self._model.active_dataframe()
                with pd.ExcelWriter(p, engine="openpyxl") as writer:
                    export_df.to_excel(writer, sheet_name="Data", index=False)
                    self._model.fail_summary_df().to_excel(writer, sheet_name="Fail_SN", index=False)
            self.statusBar().showMessage(f"Saved to {p}", 5000)
            return True
        except Exception as exc:
            QMessageBox.critical(self, "Export Error", f"Failed to save {p.name}:\n{exc}")
            return False


class ExportModeDialog(QDialog):
    """Modal dialog choosing between Chart Only and Chart + Tabulate export, plus Tabulate data sheet."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        available_models: list[JMPDataTableModel] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export Report Mode")
        self.setModal(True)
        self._available_models: list[JMPDataTableModel] = list(available_models or [])
        self.resize(380, 190 if len(self._available_models) > 1 else 145)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        lbl = QLabel("Choose what to include in the exported report:")
        lbl.setStyleSheet("font-weight: 700; color: #1f2328;")
        lay.addWidget(lbl)

        self.rb_chart_only = QRadioButton("Chart Only")
        self.rb_chart_only.setChecked(True)
        self.rb_chart_tabulate = QRadioButton("Chart + Tabulate")
        lay.addWidget(self.rb_chart_only)
        lay.addWidget(self.rb_chart_tabulate)

        self.combo_tabulate_sheet = QComboBox()
        for m in self._available_models:
            tag = "Mapped" if getattr(m, "stack_depth", 0) == 0 else f"Stacked ×{m.stack_depth}"
            self.combo_tabulate_sheet.addItem(f"{m.name} [{tag}] ({len(m.df):,} rows)", m)
        self.combo_tabulate_sheet.setEnabled(False)

        if len(self._available_models) > 1:
            sheet_row = QHBoxLayout()
            sheet_lbl = QLabel("Tabulate Data Sheet:")
            sheet_row.addWidget(sheet_lbl)
            sheet_row.addWidget(self.combo_tabulate_sheet, 1)
            lay.addLayout(sheet_row)
            self.rb_chart_tabulate.toggled.connect(self.combo_tabulate_sheet.setEnabled)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def selected_mode(self) -> str:
        return "chart_and_tabulate" if self.rb_chart_tabulate.isChecked() else "chart_only"

    def selected_tabulate_model(self) -> JMPDataTableModel | None:
        if not self._available_models:
            return None
        data = self.combo_tabulate_sheet.currentData()
        return data if data is not None else self._available_models[0]


def _qpixmap_to_png_bytes(pixmap: QPixmap) -> bytes:
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pixmap.save(buf, "PNG")
    data = bytes(buf.data())
    buf.close()
    return data


def export_streamlined_pdf(
    path: Path | str,
    chart_fig: Figure,
    tabulate_pixmap: QPixmap | None = None,
) -> None:
    """Export high-DPI Chart Only (or Chart + Tabulate) PDF without legacy summary pages."""
    out_path = Path(path)
    with PdfPages(str(out_path)) as pdf:
        pdf.savefig(
            chart_fig,
            dpi=300,
            bbox_inches="tight",
            pad_inches=0.18,
            facecolor=chart_fig.get_facecolor(),
        )
        if tabulate_pixmap is not None and not tabulate_pixmap.isNull():
            png_bytes = _qpixmap_to_png_bytes(tabulate_pixmap)
            img = mpimg.imread(io.BytesIO(png_bytes), format="png")
            ih, iw = img.shape[:2]
            fig_w = 11.0
            fig_h = max(4.0, min(14.0, fig_w * (ih / max(1, iw))))
            tab_fig = Figure(figsize=(fig_w, fig_h), dpi=300, facecolor="#ffffff")
            ax = tab_fig.add_subplot(111)
            ax.imshow(img)
            ax.axis("off")
            tab_fig.subplots_adjust(left=0.02, right=0.98, top=0.98, bottom=0.02)
            pdf.savefig(tab_fig, dpi=300, bbox_inches="tight", pad_inches=0.18, facecolor="#ffffff")


def _add_native_tabulate_slide(prs: Any, blank_layout: Any, grid: dict[str, Any]) -> None:
    """Build a crisp, editable native PowerPoint table slide matching JMP Tabulate spans and template style."""
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt

    rows = int(grid["rows"])
    cols = int(grid["cols"])
    cells = grid["cells"]
    title = str(grid.get("title") or "Tabulate Summary")

    slide = prs.slides.add_slide(blank_layout)

    # Clean template-style slide title
    title_box = slide.shapes.add_textbox(Inches(0.45), Inches(0.28), Inches(12.43), Inches(0.50))
    tf_t = title_box.text_frame
    tf_t.word_wrap = True
    p_t = tf_t.paragraphs[0]
    p_t.text = title
    p_t.font.bold = True
    p_t.font.size = Pt(18)
    p_t.font.color.rgb = RGBColor(0x1F, 0x23, 0x28)

    # Compute proportional column widths from actual text lengths so NO column or label is ever truncated
    col_weights = [6.0] * cols
    for cell in cells:
        txt = str(cell["text"] or "")
        if not txt:
            continue
        max_ln = max(len(ln) for ln in (txt.splitlines() or [txt]))
        needed_w = max(6.0, max_ln * 1.15 + 3.0)
        c0 = int(cell["c"])
        cspan = max(1, int(cell["cspan"]))
        if cspan == 1:
            col_weights[c0] = max(col_weights[c0], needed_w)
        else:
            cur_sum = sum(col_weights[c0 : c0 + cspan])
            if needed_w > cur_sum:
                extra = (needed_w - cur_sum) / cspan
                for ci in range(c0, c0 + cspan):
                    col_weights[ci] += extra

    max_tbl_w = Inches(12.43)
    natural_w = Inches(min(12.43, max(7.2, sum(col_weights) * 0.14)))
    tbl_w = min(max_tbl_w, natural_w)
    left_in = int((prs.slide_width - tbl_w) / 2)

    base_row_h = min(0.52, max(0.30, 5.8 / max(1, rows)))
    tbl_h = Inches(min(6.15, max(1.6, rows * base_row_h)))
    top_in = Inches(0.92)

    tbl_shape = slide.shapes.add_table(rows, cols, left_in, top_in, tbl_w, tbl_h)
    table = tbl_shape.table

    total_wt = max(1.0, sum(col_weights))
    for ci, wt in enumerate(col_weights):
        table.columns[ci].width = int(tbl_w * (wt / total_wt))
    per_row_emu = int(tbl_h / max(1, rows))
    for ri in range(rows):
        table.rows[ri].height = per_row_emu

    font_pt = 11.5 if (cols <= 7 and rows <= 14) else (10.0 if (cols <= 10 and rows <= 20) else 8.5)
    align_map = {"left": PP_ALIGN.LEFT, "right": PP_ALIGN.RIGHT, "center": PP_ALIGN.CENTER}

    def _hex_to_rgb(h: str) -> RGBColor:
        s = h.lstrip("#")
        return RGBColor(int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))

    for cell in cells:
        r0 = int(cell["r"])
        c0 = int(cell["c"])
        rspan = max(1, int(cell["rspan"]))
        cspan = max(1, int(cell["cspan"]))
        ppt_cell = table.cell(r0, c0)
        if rspan > 1 or cspan > 1:
            ppt_cell.merge(table.cell(r0 + rspan - 1, c0 + cspan - 1))
        ppt_cell.fill.solid()
        ppt_cell.fill.fore_color.rgb = _hex_to_rgb(str(cell["bg"]))
        ppt_cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        ppt_cell.margin_left = Inches(0.08)
        ppt_cell.margin_right = Inches(0.08)
        ppt_cell.margin_top = Inches(0.04)
        ppt_cell.margin_bottom = Inches(0.04)

        tf = ppt_cell.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = str(cell["text"] or "")
        p.alignment = align_map.get(str(cell["h_align"]), PP_ALIGN.CENTER)
        p.font.bold = bool(cell["bold"])
        p.font.size = Pt(font_pt)
        p.font.color.rgb = RGBColor(0x1F, 0x23, 0x28)


def export_streamlined_pptx(
    path: Path | str,
    chart_fig: Figure,
    tabulate_pixmap: QPixmap | None = None,
    tabulate_grid: dict[str, Any] | None = None,
) -> None:
    """Export high-DPI Chart Only (or Chart + Native Tabulate) PowerPoint matching template layout."""
    from pptx import Presentation
    from pptx.util import Inches

    out_path = Path(path)
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    def _add_image_slide(png_stream: io.BytesIO, img_w_px: int, img_h_px: int) -> None:
        slide = prs.slides.add_slide(blank_layout)
        max_w = Inches(12.733)
        max_h = Inches(6.95)
        aspect = img_w_px / max(1, img_h_px)
        w = max_w
        h = int(w / aspect)
        if h > max_h:
            h = max_h
            w = int(h * aspect)
        left = int((prs.slide_width - w) / 2)
        top = int((prs.slide_height - h) / 2)
        slide.shapes.add_picture(png_stream, left, top, width=w, height=h)

    chart_buf = io.BytesIO()
    chart_fig.savefig(
        chart_buf,
        format="png",
        dpi=300,
        bbox_inches="tight",
        pad_inches=0.18,
        facecolor=chart_fig.get_facecolor(),
    )
    chart_buf.seek(0)
    chart_arr = mpimg.imread(io.BytesIO(chart_buf.getvalue()), format="png")
    ch, cw = chart_arr.shape[:2]
    _add_image_slide(chart_buf, cw, ch)

    if tabulate_grid is not None and tabulate_grid.get("rows", 0) > 0 and tabulate_grid.get("cols", 0) > 0:
        _add_native_tabulate_slide(prs, blank_layout, tabulate_grid)
    elif tabulate_pixmap is not None and not tabulate_pixmap.isNull():
        tab_bytes = _qpixmap_to_png_bytes(tabulate_pixmap)
        tab_arr = mpimg.imread(io.BytesIO(tab_bytes), format="png")
        th, tw = tab_arr.shape[:2]
        _add_image_slide(io.BytesIO(tab_bytes), tw, th)

    prs.save(str(out_path))

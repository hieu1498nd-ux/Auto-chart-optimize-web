"""Vendor CPK Comparison & Batch FA Units Line Analyzer window (v3.6.0 — Round 3).

Tab 1 — Multi-Vendor CPK Comparison:
  - Dynamic Vendor A, B, C, D… drop cards (+ Add Vendor / × remove).
  - Auto-scans all visible sheets (Rev 7-22 'Dim. No.' anchors + flat CSV/Excel fallback).
  - Compact discovered FAI / SPC selector (Single-point vs Multi-point).
  - Full-canvas JMP Box Plot + Dots + Outliers + Mean Line (NO bottom summary table!).
  - Full inline spec header & per-vendor N / μ / σ / Cpk / OOS% / Out stats in chart/legend.
  - Interactive JMP-style drag-to-stretch X/Y axes, scroll zoom, pan, double-click/right-click reset.

Tab 2 — Batch FA Units Line Analyzer:
  - Drop multiple raw FA files (CSV / TSV / XLSX / XLSM / XLS) or append incrementally.
  - Auto-matches overlapping SNs across files & sorts runs chronologically (T0, T1, T2…).
  - Auto-groups metrics (e.g. Offset, TC_Raw, TP_Raw, or All Stations) + embedded USL/Nom/LSL.
  - Dynamic 1 / 2 / 3+ split-pane workspace (+ Add Unit / × close pane).
  - Live inline Run/Legend editor (show/hide, timestamp, editable Line Name → updates legend LIVE).
  - Interactive JMP-style drag-to-stretch X/Y axes + legend click-to-highlight!
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import re

from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.legend_handler import HandlerBase
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDragEnterEvent,
    QDropEvent,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from cosmetic_charts import configure_matplotlib_fonts
from cpk_fa_engine import (
    CpkDataset,
    CpkMultiGroup,
    FaBatchData,
    FaMetricGroup,
    FaUnitRun,
    FaiSeries,
    HealthIssue,
    compute_cpk_stats,
    discover_multi_vendor_groups,
    discover_workbook_all_sheets,
    export_multi_vendor_cpk_comparison,
    filter_fa_columns_group,
    load_fa_batch_files,
    vendor_slot_label,
)
from i18n import DEFAULT_LANGUAGE, tr
from jmp_graph_builder import (
    compute_adaptive_axis_layout,
    draw_batched_boxplot,
    place_non_overlapping_spec_labels,
    thin_axis_labels,
)
from ui_shared import (
    HelpBadge,
    disable_wheel_on_combos,
    fit_window_to_screen,
    get_current_language,
    get_current_theme,
    get_language_bus,
    get_theme_bus,
    set_status_message,
)
from version import APP_DISPLAY_TITLE

_OUTLIER_EDGE_LIGHT = "#c82333"
_OUTLIER_EDGE_DARK = "#fb7185"
_SUPPORTED_EXTS = {".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}

_JMP_VENDOR_PALETTE_LIGHT = [
    "#406EC8",  # Blue (Vendor A)
    "#C84B59",  # Crimson (Vendor B)
    "#2E8B57",  # Sea Green (Vendor C)
    "#D97706",  # Amber (Vendor D)
    "#7C3AED",  # Violet (Vendor E)
    "#0891B2",  # Cyan (Vendor F)
    "#BE185D",  # Magenta (Vendor G)
    "#4B5563",  # Slate (Vendor H)
]
_JMP_VENDOR_PALETTE_DARK = [
    "#60A5FA",
    "#F87171",
    "#34D399",
    "#FBBF24",
    "#A78BFA",
    "#22D3EE",
    "#F472B6",
    "#9CA3AF",
]


def _vendor_color(slot_index: int, is_dark: bool) -> str:
    pal = _JMP_VENDOR_PALETTE_DARK if is_dark else _JMP_VENDOR_PALETTE_LIGHT
    return pal[slot_index % len(pal)]


def _jmp_style(theme: str) -> dict[str, object]:
    """Canonical JMP Graph Builder palette for Light & Dark modes."""
    is_dark = str(theme).lower() == "dark"
    if is_dark:
        return {
            "is_dark": True,
            "fig_bg": "#0f172a",
            "ax_bg": "#1e293b",
            "fg": "#f1f5f9",
            "muted": "#94a3b8",
            "spine": "#475569",
            "grid": "#334155",
            "hdr_bg": "#2d3b4f",
            "hdr_edge": "#475569",
            "hdr_fg": "#f1f5f9",
            "group_sep": "#475569",
            "band_fc": "#0e7490",
            "band_alpha": 0.24,
            "lim_col": "#f87171",
            "nom_col": "#e2e8f0",
            "outlier_edge": _OUTLIER_EDGE_DARK,
            "palette": _JMP_VENDOR_PALETTE_DARK,
            "leg_bg": "#1e293b",
            "leg_edge": "#475569",
            "box_tint_alpha": 0.22,
            "tip_bg": "#0f172a",
            "tip_edge": "#64748b",
            "tip_fg": "#f8fafc",
            "hl_fill": "#fbbf24",
            "hl_edge": "#ef4444",
        }
    return {
        "is_dark": False,
        "fig_bg": "#f6f6f4",
        "ax_bg": "#ffffff",
        "fg": "#1f2328",
        "muted": "#57606a",
        "spine": "#b8b6ac",
        "grid": "#eaeae4",
        "hdr_bg": "#eceae1",
        "hdr_edge": "#c4c2b8",
        "hdr_fg": "#1f2328",
        "group_sep": "#d2d0c8",
        "band_fc": "#d8f6fa",
        "band_alpha": 0.72,
        "lim_col": "#c84b59",
        "nom_col": "#1f2328",
        "outlier_edge": _OUTLIER_EDGE_LIGHT,
        "palette": _JMP_VENDOR_PALETTE_LIGHT,
        "leg_bg": "#faf9f5",
        "leg_edge": "#c4c2b8",
        "box_tint_alpha": 0.14,
        "tip_bg": "#fffdf5",
        "tip_edge": "#8c897e",
        "tip_fg": "#1f2328",
        "hl_fill": "#f59e0b",
        "hl_edge": "#b91c1c",
    }


def _configure_jmp_fonts(lang: str) -> None:
    """Configure Matplotlib fonts prioritizing authentic JMP sans-serif proportions + CJK fallback."""
    import matplotlib as mpl

    configure_matplotlib_fonts(lang)
    if str(lang).lower().startswith("zh"):
        return  # Keep CJK-capable font first to prevent missing-glyph warnings on macOS
    cur = list(mpl.rcParams.get("font.sans-serif", []))
    pref = ["Helvetica", "Arial", "DejaVu Sans"]
    mpl.rcParams["font.sans-serif"] = pref + [f for f in cur if f not in pref]


def _style_jmp_axes(ax, js: dict[str, object], *, y_grid: bool = True) -> None:
    ax.set_facecolor(str(js["ax_bg"]))
    for sp in ax.spines.values():
        sp.set_color(str(js["spine"]))
        sp.set_linewidth(0.85)
    ax.tick_params(colors=str(js["fg"]), labelsize=8.0, length=3.0, width=0.7, pad=3.5)
    if y_grid:
        ax.grid(True, axis="y", linestyle="-", linewidth=0.55, alpha=0.85, color=str(js["grid"]), zorder=0)
        ax.set_axisbelow(True)


def _draw_jmp_header_strip(
    ax,
    text: str,
    js: dict[str, object],
    fig: Figure,
    *,
    strip_px: float = 20.0,
    fontsize: float = 8.6,
) -> tuple[Rectangle, object]:
    fig_h_px = max(140.0, float(fig.get_figheight()) * float(fig.dpi))
    ax_h_px = max(36.0, float(ax.get_position().height) * fig_h_px)
    strip_h_ax = strip_px / ax_h_px
    rect = Rectangle(
        (0.0, 1.0),
        1.0,
        strip_h_ax,
        transform=ax.transAxes,
        clip_on=False,
        facecolor=str(js["hdr_bg"]),
        edgecolor=str(js["hdr_edge"]),
        linewidth=0.85,
        zorder=10,
    )
    ax.add_patch(rect)
    txt = ax.text(
        0.5,
        1.0 + strip_h_ax * 0.5,
        text,
        transform=ax.transAxes,
        clip_on=False,
        ha="center",
        va="center",
        fontsize=fontsize,
        fontweight="bold",
        color=str(js["hdr_fg"]),
        zorder=11,
    )
    return rect, txt


class _JmpBoxLegendHandler(HandlerBase):
    """Draw an authentic JMP vertical mini box-plot + whisker glyph inside Matplotlib legends."""

    def create_artists(
        self, legend, orig_handle, xdescent, ydescent, width, height, fontsize, trans
    ):
        col = orig_handle.get_color()
        fc = orig_handle.get_markerfacecolor()
        if not fc or fc == "none":
            fc = "#ffffff"
        xc = xdescent + width * 0.5
        yc = ydescent + height * 0.5
        bh = max(4.2, height * 0.56)
        bw = min(width * 0.48, max(5.2, bh * 0.72))
        y_bot = yc - bh * 0.5
        y_top = yc + bh * 0.5
        w_ext = max(1.8, height * 0.24)
        w_lo = Line2D([xc, xc], [max(ydescent, y_bot - w_ext), y_bot], color=col, lw=0.95, transform=trans)
        w_hi = Line2D([xc, xc], [y_top, min(ydescent + height, y_top + w_ext)], color=col, lw=0.95, transform=trans)
        box = Rectangle((xc - bw * 0.5, y_bot), bw, bh, facecolor=fc, edgecolor=col, lw=1.0, transform=trans)
        med = Line2D([xc - bw * 0.5, xc + bw * 0.5], [yc, yc], color=col, lw=1.25, transform=trans)
        return [w_lo, w_hi, box, med]


def _detect_x_group_boundaries(labels: list[str]) -> list[float]:
    """Return X divider positions (i - 0.5) between contiguous numeric group prefixes (e.g. 1_P1..4_P5)."""
    if len(labels) < 3:
        return []
    pref_re = re.compile(r"^([A-Za-z]*\d+)[_\-\.\s]+")
    prefixes: list[str] = []
    for lbl in labels:
        m = pref_re.match(str(lbl or "").strip())
        if not m:
            return []
        prefixes.append(m.group(1).casefold())
    if len(set(prefixes)) < 2:
        return []
    seen_closed: set[str] = set()
    boundaries: list[float] = []
    prev = prefixes[0]
    for i in range(1, len(prefixes)):
        cur = prefixes[i]
        if cur != prev:
            if cur in seen_closed:
                return []  # non-contiguous prefixes -> skip dividers
            seen_closed.add(prev)
            boundaries.append(float(i) - 0.5)
            prev = cur
    return boundaries


def _iqr_outlier_mask(arr: np.ndarray) -> tuple[np.ndarray, float, float]:
    """Return boolean outlier mask aligned 1:1 with ``arr`` plus (lo_fence, hi_fence)."""
    if arr.size < 4:
        return np.zeros(arr.size, dtype=bool), float("-inf"), float("inf")
    q1, q3 = np.percentile(arr, [25.0, 75.0])
    iqr = float(q3 - q1)
    lo_f = float(q1) - 1.5 * iqr
    hi_f = float(q3) + 1.5 * iqr
    return (arr < lo_f) | (arr > hi_f), lo_f, hi_f


def _safe_filename(text: str, max_len: int = 64) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._\-]+", "_", str(text or "").strip()).strip("._-")
    return (cleaned[:max_len] or "chart").strip("._-")


def _position_hover_annotation(ann, ax, x: float, y: float, text: str) -> None:
    """Update and smartly anchor a floating Matplotlib tooltip so it stays inside the plot frame."""
    ann.xy = (x, y)
    ann.set_text(text)
    xl0, xl1 = ax.get_xlim()
    yl0, yl1 = ax.get_ylim()
    x_frac = (x - xl0) / max(abs(xl1 - xl0), 1e-12)
    y_frac = (y - yl0) / max(abs(yl1 - yl0), 1e-12)
    if xl1 < xl0:
        x_frac = 1.0 - x_frac
    if yl1 < yl0:
        y_frac = 1.0 - y_frac
    dx = -11 if x_frac > 0.66 else 11
    dy = -11 if y_frac > 0.66 else 11
    ann.set_position((dx, dy))
    ann.set_ha("right" if dx < 0 else "left")
    ann.set_va("top" if dy < 0 else "bottom")
    ann.set_visible(True)


@dataclass
class _CpkPointRecord:
    vendor_id: str
    vendor_label: str
    point_idx: int
    point_label: str
    unit_id: str
    value: float
    x: float
    y: float
    lsl: float | None
    nom: float | None
    usl: float | None
    is_oos: bool
    is_outlier: bool


@dataclass
class _FaVertexRecord:
    run_id: str
    run_label: str
    sn: str
    timestamp_str: str
    station_idx: int
    station_label: str
    col_name: str
    value: float
    x: float
    y: float
    lsl: float | None
    usl: float | None
    is_oos: bool


def _fit_right_legend(
    fig: Figure,
    canvas: FigureCanvasQTAgg,
    ax,
    leg,
    *,
    left: float,
    base_right: float,
    top: float,
    bottom: float,
    min_right: float = 0.52,
    wspace: float | None = None,
    hspace: float | None = None,
) -> float:
    """Measure rendered right-side legend width and shrink subplots right margin so it never clips."""
    final_right = float(base_right)
    if leg is None:
        return final_right
    try:
        canvas.draw()
        renderer = canvas.get_renderer()
        fw = float(fig.bbox.width)
        if fw <= 20.0:
            return final_right
        lb = leg.get_window_extent(renderer)
        ax_x1 = float(ax.get_window_extent(renderer).x1) if ax is not None else fw * base_right
        gap_px = max(6.0, float(lb.x0) - ax_x1)
        pad_px = 12.0
        fh = float(fig.bbox.height)
        if lb.x1 > fw - 5.0:
            need_w = float(lb.width) + gap_px + pad_px
            new_right = max(min_right, min(base_right, 1.0 - need_w / fw))
            adj: dict[str, float] = {"left": left, "right": new_right, "top": top, "bottom": bottom}
            if wspace is not None:
                adj["wspace"] = wspace
            if hspace is not None:
                adj["hspace"] = hspace
            fig.subplots_adjust(**adj)
            final_right = new_right
            canvas.draw()
            lb2 = leg.get_window_extent(renderer)
            if lb2.x1 > fw - 5.0:
                avail = max(40.0, fw * (1.0 - new_right) - gap_px - pad_px)
                scale = max(0.62, avail / max(1.0, float(lb2.width)))
                for txt in leg.get_texts():
                    txt.set_fontsize(max(6.0, float(txt.get_fontsize()) * scale))
                canvas.draw()
        # Vertical overflow guard (4+ vendors on short windows)
        lb_v = leg.get_window_extent(renderer)
        if fh > 40.0 and lb_v.height > fh - 12.0:
            v_scale = max(0.58, (fh - 16.0) / max(1.0, float(lb_v.height)))
            for txt in leg.get_texts():
                txt.set_fontsize(max(5.8, float(txt.get_fontsize()) * v_scale))
            if hasattr(leg, "labelspacing"):
                leg.labelspacing = max(0.22, float(leg.labelspacing) * v_scale)
            canvas.draw()
    except Exception:
        pass
    return final_right


def _fmt_num(val: float | None, decimals: int = 4) -> str:
    if val is None:
        return "—"
    if isinstance(val, float):
        if math.isinf(val):
            return "∞" if val > 0 else "-∞"
        if math.isnan(val):
            return "—"
    return f"{val:.{decimals}f}"


def _parse_optional_float(text: str) -> float | None:
    s = str(text or "").strip()
    if not s:
        return None
    try:
        v = float(s)
        return v if math.isfinite(v) else None
    except ValueError:
        return None


def _truncate_text(text: str, max_len: int) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= max_len:
        return s
    if max_len <= 1:
        return "…"
    return s[: max_len - 1].rstrip() + "…"


def _short_vendor_label(prefix: str, raw_name: str, max_name_len: int = 14) -> str:
    s = " ".join(str(raw_name or "").split())
    if not s:
        return f"Vendor {prefix}"
    return f"{prefix}: {_truncate_text(s, max_name_len)}"


def _pt_short_label(it: FaiSeries) -> str:
    p = " ".join(str(it.point_no or "").split())
    return p if p else (" ".join(str(it.dim_no or it.key).split()) or it.key)


def _pt_norm_key(it: FaiSeries) -> str:
    p = " ".join(str(it.point_no or "").split()).casefold()
    return p if p else " ".join(str(it.key or "").split()).casefold()


def _hex_with_alpha_tint(hex_col: str, bg_hex: str, alpha: float) -> str:
    c = QColor(hex_col)
    b = QColor(bg_hex)
    r = int(round(c.red() * alpha + b.red() * (1.0 - alpha)))
    g = int(round(c.green() * alpha + b.green() * (1.0 - alpha)))
    bl = int(round(c.blue() * alpha + b.blue() * (1.0 - alpha)))
    return QColor(r, g, bl).name()


def _is_single_sided_inactive(dist_type: str, side: str, match_excel_min: bool) -> bool:
    if match_excel_min:
        return False
    d = str(dist_type or "").casefold().replace("-", "").replace("_", "").replace(" ", "")
    if side == "lsl":
        return "singlesideusl" in d or ("single" in d and "usl" in d and "lsl" not in d)
    if side == "usl":
        return "singlesidelsl" in d or ("single" in d and "lsl" in d and "usl" not in d)
    return False


# ── Reusable JMP-Style Interactive Axis Scaling / Panning / Zoom ──────────────

class _JmpAxisInteractor:
    """Attach JMP Graph Builder–style axis interactions to any Matplotlib FigureCanvasQTAgg.

    - Drag left of Y axis: vertical drag stretches/compresses Y scale (SizeVerCursor).
      Dragging UP zooms Y in; dragging DOWN expands Y out. Shift+drag / middle pans Y.
    - Drag below X axis: horizontal drag stretches/compresses X scale (SizeHorCursor).
      Dragging RIGHT zooms X in; dragging LEFT expands X out. Shift+drag / middle pans X.
    - Drag inside plot area (outside legend): pans X & Y smoothly.
    - Scroll wheel: zooms centered on cursor (Y-only on Y strip, X-only on X strip, both inside plot).
    - Double-click left OR right-click: resets X & Y limits to captured auto-fit bounds.
    """

    def __init__(self, canvas: FigureCanvasQTAgg, fig: Figure):
        self.canvas = canvas
        self.fig = fig
        self._orig_limits: dict[object, tuple[tuple[float, float], tuple[float, float]]] = {}
        self._active_mode: str | None = None
        self._drag_ax = None
        self._start_px: tuple[float, float] = (0.0, 0.0)
        self._start_data: tuple[float, float] = (0.0, 0.0)
        self._start_xlim: tuple[float, float] = (0.0, 1.0)
        self._start_ylim: tuple[float, float] = (0.0, 1.0)

        self._cids = [
            canvas.mpl_connect("button_press_event", self._on_press),
            canvas.mpl_connect("motion_notify_event", self._on_motion),
            canvas.mpl_connect("button_release_event", self._on_release),
            canvas.mpl_connect("scroll_event", self._on_scroll),
        ]

    def detach(self) -> None:
        for cid in self._cids:
            try:
                self.canvas.mpl_disconnect(cid)
            except Exception:
                pass
        self._cids.clear()

    def capture_home(self) -> None:
        """Snapshot current auto-fit axis limits so reset()/double-click restores them cleanly."""
        self._orig_limits.clear()
        for ax in self.fig.axes:
            self._orig_limits[ax] = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))

    def reset(self) -> bool:
        """Restore captured auto-fit X & Y bounds for all axes in the figure."""
        if not self._orig_limits:
            return False
        restored = False
        for ax, (xl, yl) in list(self._orig_limits.items()):
            if ax in self.fig.axes:
                ax.set_xlim(xl)
                ax.set_ylim(yl)
                restored = True
        if restored:
            self.canvas.draw_idle()
        return restored

    def _dpr(self) -> float:
        try:
            fn = getattr(self.canvas, "devicePixelRatioF", None)
            if callable(fn):
                return max(1.0, float(fn()))
        except Exception:
            pass
        return 1.0

    def _hit_zone(self, x: float | None, y: float | None) -> tuple[str | None, object]:
        if x is None or y is None or not self.fig.axes:
            return None, None
        renderer = None
        try:
            renderer = self.canvas.get_renderer()
        except Exception:
            renderer = None
        for ax in self.fig.axes:
            bb = ax.bbox
            if bb.width <= 4 or bb.height <= 4:
                continue
            # Ignore points inside the legend so legend click-to-highlight stays intact!
            leg = ax.get_legend()
            if leg is not None and renderer is not None:
                try:
                    if leg.get_visible() and leg.get_window_extent(renderer).contains(x, y):
                        return None, None
                except Exception:
                    pass
            # Y-axis strip (entire margin left of plot frame — DPR-safe)
            if 0.0 <= x < bb.x0 and bb.y0 <= y <= bb.y1:
                return "y_strip", ax
            # X-axis strip (entire margin below plot frame — DPR-safe)
            if bb.x0 <= x <= bb.x1 and 0.0 <= y < bb.y0:
                return "x_strip", ax
            # Inside plot frame
            if bb.x0 <= x <= bb.x1 and bb.y0 <= y <= bb.y1:
                return "plot", ax
        return None, None

    @staticmethod
    def _clamp_span(lo: float, hi: float, center: float, new_span: float) -> tuple[float, float]:
        if not math.isfinite(new_span):
            return lo, hi
        orig_span = max(abs(hi - lo), 1e-12)
        clamped = max(orig_span * 1e-4, min(orig_span * 1e4, max(abs(new_span), 1e-12)))
        sign = 1.0 if hi >= lo else -1.0
        half = clamped * 0.5
        return center - sign * half, center + sign * half

    def _apply_cursor(self, shape: Qt.CursorShape) -> None:
        try:
            self.canvas.setCursor(shape)
        except Exception:
            pass

    def _ensure_home(self, ax) -> None:
        if ax not in self._orig_limits:
            self._orig_limits[ax] = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))

    def _on_press(self, event) -> None:
        if event is None or not self.fig.axes:
            return
        # Right-click OR double-click left resets bounds cleanly
        if event.button == 3 or (event.button == 1 and getattr(event, "dblclick", False)):
            zone, _ax = self._hit_zone(event.x, event.y)
            if zone is not None or event.inaxes is not None:
                self.reset()
            return
        if event.button not in (1, 2):
            return
        zone, ax = self._hit_zone(event.x, event.y)
        if zone is None or ax is None:
            return
        self._ensure_home(ax)
        self._drag_ax = ax
        self._start_px = (float(event.x), float(event.y))
        self._start_xlim = tuple(ax.get_xlim())
        self._start_ylim = tuple(ax.get_ylim())
        key_mod = str(getattr(event, "key", "") or "").casefold()
        shift_or_mid = ("shift" in key_mod) or ("control" in key_mod) or ("ctrl" in key_mod) or (event.button == 2)

        if zone == "y_strip":
            self._active_mode = "pan_y" if shift_or_mid else "scale_y"
            self._apply_cursor(Qt.CursorShape.SizeVerCursor)
        elif zone == "x_strip":
            self._active_mode = "pan_x" if shift_or_mid else "scale_x"
            self._apply_cursor(Qt.CursorShape.SizeHorCursor)
        else:
            self._active_mode = "pan"
            self._apply_cursor(Qt.CursorShape.ClosedHandCursor)

    def _on_motion(self, event) -> None:
        if event is None:
            return
        if self._active_mode is None or self._drag_ax is None:
            zone, _ax = self._hit_zone(event.x, event.y)
            if zone == "y_strip":
                self._apply_cursor(Qt.CursorShape.SizeVerCursor)
            elif zone == "x_strip":
                self._apply_cursor(Qt.CursorShape.SizeHorCursor)
            else:
                self._apply_cursor(Qt.CursorShape.ArrowCursor)
            return

        ax = self._drag_ax
        if ax not in self.fig.axes:
            self._active_mode = None
            self._drag_ax = None
            return
        if event.x is None or event.y is None:
            return
        dx = float(event.x) - self._start_px[0]
        dy = float(event.y) - self._start_px[1]
        x0, x1 = self._start_xlim
        y0, y1 = self._start_ylim
        bb = ax.bbox
        w_px = max(20.0, float(bb.width))
        h_px = max(20.0, float(bb.height))

        dpr = self._dpr()
        if self._active_mode == "scale_y":
            # Drag UP (dy > 0) zooms Y in; drag DOWN (dy < 0) stretches Y range wider
            factor = math.exp(-dy / (140.0 * dpr))
            mid_y = 0.5 * (y0 + y1)
            n_lo, n_hi = self._clamp_span(y0, y1, mid_y, (y1 - y0) * factor)
            ax.set_ylim(n_lo, n_hi)
            self.canvas.draw_idle()
        elif self._active_mode == "scale_x":
            # Drag RIGHT (dx > 0) zooms X in; drag LEFT (dx < 0) stretches X range wider
            factor = math.exp(-dx / (160.0 * dpr))
            mid_x = 0.5 * (x0 + x1)
            n_lo, n_hi = self._clamp_span(x0, x1, mid_x, (x1 - x0) * factor)
            ax.set_xlim(n_lo, n_hi)
            self.canvas.draw_idle()
        elif self._active_mode == "pan_y":
            shift_y = -(dy / h_px) * (y1 - y0)
            ax.set_ylim(y0 + shift_y, y1 + shift_y)
            self.canvas.draw_idle()
        elif self._active_mode == "pan_x":
            shift_x = -(dx / w_px) * (x1 - x0)
            ax.set_xlim(x0 + shift_x, x1 + shift_x)
            self.canvas.draw_idle()
        elif self._active_mode == "pan":
            shift_x = -(dx / w_px) * (x1 - x0)
            shift_y = -(dy / h_px) * (y1 - y0)
            ax.set_xlim(x0 + shift_x, x1 + shift_x)
            ax.set_ylim(y0 + shift_y, y1 + shift_y)
            self.canvas.draw_idle()

    def _on_release(self, _event) -> None:
        if self._active_mode is not None:
            self._active_mode = None
            self._drag_ax = None
            self._apply_cursor(Qt.CursorShape.ArrowCursor)

    def _on_scroll(self, event) -> None:
        if event is None or not self.fig.axes:
            return
        zone, ax = self._hit_zone(event.x, event.y)
        if zone is None or ax is None:
            return
        self._ensure_home(ax)
        step = getattr(event, "step", 0.0) or (1.0 if getattr(event, "button", "") == "up" else -1.0)
        factor = 0.85 if step > 0 else (1.0 / 0.85)
        x0, x1 = ax.get_xlim()
        y0, y1 = ax.get_ylim()
        inv = ax.transData.inverted()
        try:
            dx_data, dy_data = inv.transform((event.x, event.y))
        except Exception:
            dx_data, dy_data = 0.5 * (x0 + x1), 0.5 * (y0 + y1)

        orig_xl, orig_yl = self._orig_limits.get(ax, ((x0, x1), (y0, y1)))
        orig_x_span = max(abs(orig_xl[1] - orig_xl[0]), 1e-12)
        orig_y_span = max(abs(orig_yl[1] - orig_yl[0]), 1e-12)

        if zone in ("plot", "x_strip"):
            cx = dx_data if (zone == "plot" or min(x0, x1) <= dx_data <= max(x0, x1)) else 0.5 * (x0 + x1)
            cur_span = abs(x1 - x0)
            new_span = max(orig_x_span * 1e-4, min(orig_x_span * 1e4, cur_span * factor))
            eff = new_span / max(cur_span, 1e-12)
            ax.set_xlim(cx - (cx - x0) * eff, cx + (x1 - cx) * eff)
        if zone in ("plot", "y_strip"):
            cy = dy_data if (zone == "plot" or min(y0, y1) <= dy_data <= max(y0, y1)) else 0.5 * (y0 + y1)
            cur_span = abs(y1 - y0)
            new_span = max(orig_y_span * 1e-4, min(orig_y_span * 1e4, cur_span * factor))
            eff = new_span / max(cur_span, 1e-12)
            ax.set_ylim(cy - (cy - y0) * eff, cy + (y1 - cy) * eff)
        self.canvas.draw_idle()


# ── Shared UI Primitives ──────────────────────────────────────────────────────

class _ElidedLabel(QLabel):
    """Single-line label that elides overflow text without expanding its parent layout."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._full_text = ""
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        if text:
            self.setText(text)

    def setText(self, text: str) -> None:
        self._full_text = str(text or "")
        self._update_elided()

    def fullText(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_elided()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        w = self.contentsRect().width()
        if w > 20:
            super().setText(self.fontMetrics().elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, w))
        else:
            super().setText(self._full_text)


class _NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically with None/NaN always placed last."""

    def __init__(self, text: str, sort_val: float | None = None):
        super().__init__(text)
        self._sort_val = sort_val

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericTableItem):
            a_val = self._sort_val
            b_val = other._sort_val
            a_missing = a_val is None or (isinstance(a_val, float) and math.isnan(a_val))
            b_missing = b_val is None or (isinstance(b_val, float) and math.isnan(b_val))
            if a_val is not None or b_val is not None:
                if a_missing and b_missing:
                    return self.text().casefold() < other.text().casefold()
                if a_missing:
                    return False
                if b_missing:
                    return True
                return a_val < b_val
        return self.text().casefold() < other.text().casefold()


class _DropZoneCard(QFrame):
    """Clickable, drag-and-drop friendly file card with optional vendor color accent."""

    filesDropped = Signal(list)
    clicked = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("chartCard")
        self._hover_drag = False
        self._loaded = False
        self._accent_color: str | None = None

    def set_loaded(self, loaded: bool) -> None:
        self._loaded = loaded
        self._refresh_style()

    def set_accent_color(self, hex_color: str | None) -> None:
        self._accent_color = hex_color
        self._refresh_style()

    def _refresh_style(self) -> None:
        is_dark = get_current_theme() == "dark"
        left_accent = f" border-left: 4px solid {self._accent_color};" if self._accent_color else ""
        if self._hover_drag:
            border = "#3b82f6" if not is_dark else "#60a5fa"
            bg = "#eff6ff" if not is_dark else "#1e3a5f"
            self.setStyleSheet(
                f"QFrame#chartCard {{ border: 1.5px dashed {border};{left_accent} background-color: {bg}; border-radius: 6px; }}"
            )
        elif self._loaded:
            border = "#4169c1" if not is_dark else "#60a5fa"
            bg = "#f8fafc" if not is_dark else "#1e293b"
            self.setStyleSheet(
                f"QFrame#chartCard {{ border: 1px solid {border};{left_accent} background-color: {bg}; border-radius: 6px; }}"
            )
        else:
            border = "#94a3b8" if not is_dark else "#475569"
            bg = "#fafafa" if not is_dark else "#172033"
            self.setStyleSheet(
                f"QFrame#chartCard {{ border: 1.5px dashed {border};{left_accent} background-color: {bg}; border-radius: 6px; }}"
            )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
            if any(Path(p).suffix.lower() in _SUPPORTED_EXTS for p in paths):
                self._hover_drag = True
                self._refresh_style()
                event.acceptProposedAction()
                return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._hover_drag = False
        self._refresh_style()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._hover_drag = False
        self._refresh_style()
        paths = [
            u.toLocalFile()
            for u in event.mimeData().urls()
            if u.isLocalFile() and Path(u.toLocalFile()).suffix.lower() in _SUPPORTED_EXTS
        ]
        if paths:
            self.filesDropped.emit(paths)
            event.acceptProposedAction()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class _HealthLogDialog(QDialog):
    """Searchable modal table displaying Data Health & Formula Discrepancy issues."""

    def __init__(self, issues: list[HealthIssue], lang: str = DEFAULT_LANGUAGE, parent: QWidget | None = None):
        super().__init__(parent)
        self._issues = list(issues)
        self._lang = lang
        self.setWindowTitle(tr("cpk_health_title", lang, n=len(issues)))
        self.resize(880, 480)
        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.ed_search = QLineEdit()
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.setPlaceholderText(tr("cpk_health_search_ph", lang))
        self.ed_search.textChanged.connect(self._populate)
        self.cmb_sev = QComboBox()
        self.cmb_sev.addItems(["All", "error", "warning", "info"])
        self.cmb_sev.currentTextChanged.connect(self._populate)
        top.addWidget(self.ed_search, 1)
        top.addWidget(self.cmb_sev)
        lay.addLayout(top)

        self.tbl = QTableWidget()
        self.tbl.setColumnCount(7)
        self.tbl.setHorizontalHeaderLabels(["Severity", "Category", "Sheet", "Row", "Col", "FAI Key", "Message"])
        self.tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl.setSortingEnabled(True)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.tbl, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        lay.addWidget(btns)
        self._populate()

    def _populate(self) -> None:
        q = self.ed_search.text().strip().casefold()
        sev_f = self.cmb_sev.currentText()
        rows = [
            it for it in self._issues
            if (sev_f == "All" or it.severity == sev_f)
            and (not q or q in f"{it.category} {it.sheet} {it.fai_key} {it.message}".casefold())
        ]
        self.tbl.setSortingEnabled(False)
        self.tbl.setRowCount(len(rows))
        is_dark = get_current_theme() == "dark"
        sev_bg = {
            "error": QColor("#450a0a" if is_dark else "#fef2f2"),
            "warning": QColor("#451a03" if is_dark else "#fffbeb"),
            "info": QColor("#172554" if is_dark else "#eff6ff"),
        }
        for r_idx, it in enumerate(rows):
            vals = [
                it.severity,
                it.category,
                it.sheet,
                str(it.row) if it.row else "",
                str(it.col) if it.col else "",
                it.fai_key,
                it.message,
            ]
            bg = sev_bg.get(it.severity)
            for c_idx, val in enumerate(vals):
                item = _NumericTableItem(val, float(it.row or -1) if c_idx == 3 else (float(it.col or -1) if c_idx == 4 else None))
                if bg is not None:
                    item.setBackground(bg)
                self.tbl.setItem(r_idx, c_idx, item)
        self.tbl.resizeColumnsToContents()
        self.tbl.setSortingEnabled(True)


class _ManualMappingDialog(QDialog):
    """Pair unpaired FAIs between the first two loaded vendors."""

    def __init__(
        self,
        unpaired_a: list[str],
        unpaired_b: list[str],
        existing: dict[str, str],
        lang: str = DEFAULT_LANGUAGE,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._lang = lang
        self._mapping = dict(existing)
        self.setWindowTitle(tr("cpk_map_dlg_title", lang))
        self.resize(740, 440)
        lay = QVBoxLayout(self)

        hint = QLabel(tr("cpk_map_dlg_hint", lang))
        hint.setWordWrap(True)
        lay.addWidget(hint)

        lists = QHBoxLayout()
        self.list_a = QListWidget()
        self.list_b = QListWidget()
        self.list_a.addItems(sorted(unpaired_a))
        self.list_b.addItems(sorted(unpaired_b))

        mid = QVBoxLayout()
        mid.addStretch(1)
        self.btn_pair = QPushButton(tr("cpk_map_pair_btn", lang))
        self.btn_pair.clicked.connect(self._add_pair)
        mid.addWidget(self.btn_pair)
        mid.addStretch(1)

        lists.addWidget(self.list_a, 1)
        lists.addLayout(mid)
        lists.addWidget(self.list_b, 1)
        lay.addLayout(lists, 1)

        lay.addWidget(QLabel(tr("cpk_map_active_lbl", lang)))
        self.list_active = QListWidget()
        self.list_active.setMaximumHeight(110)
        lay.addWidget(self.list_active)

        btn_rm = QPushButton(tr("btn_remove", lang))
        btn_rm.clicked.connect(self._remove_pair)
        lay.addWidget(btn_rm, alignment=Qt.AlignmentFlag.AlignLeft)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)
        self._refresh_active()

    def _refresh_active(self) -> None:
        self.list_active.clear()
        for ka, kb in self._mapping.items():
            self.list_active.addItem(f"{ka}  ↔  {kb}")

    def _add_pair(self) -> None:
        it_a = self.list_a.currentItem()
        it_b = self.list_b.currentItem()
        if it_a is None or it_b is None:
            return
        ka, kb = it_a.text(), it_b.text()
        self._mapping[ka] = kb
        self.list_a.takeItem(self.list_a.row(it_a))
        self.list_b.takeItem(self.list_b.row(it_b))
        self._refresh_active()

    def _remove_pair(self) -> None:
        it = self.list_active.currentItem()
        if it is None:
            return
        raw = it.text()
        if "  ↔  " in raw:
            ka, kb = raw.split("  ↔  ", 1)
            self._mapping.pop(ka, None)
            self.list_a.addItem(ka)
            self.list_b.addItem(kb)
            self._refresh_active()

    def mapping(self) -> dict[str, str]:
        return dict(self._mapping)


class _FaColumnPickerDialog(QDialog):
    """Compact searchable checklist dialog for picking specific FA measurement columns."""

    def __init__(
        self,
        all_cols: list[str],
        limits_by_col: dict[str, dict[str, float]],
        selected_cols: list[str] | None = None,
        initial_query: str = "",
        lang: str = DEFAULT_LANGUAGE,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._all_cols = list(all_cols)
        self._limits = limits_by_col
        self._checked: set[str] = set(selected_cols) if selected_cols else set(all_cols)
        self._lang = lang
        self.setWindowTitle(tr("fa_cols_dlg_title", lang))
        self.resize(460, 480)
        lay = QVBoxLayout(self)

        hint = QLabel(tr("fa_cols_dlg_hint", lang))
        hint.setWordWrap(True)
        hint.setObjectName("subtleHint")
        lay.addWidget(hint)

        top = QHBoxLayout()
        self.ed_search = QLineEdit(initial_query)
        self.ed_search.setClearButtonEnabled(True)
        self.ed_search.setPlaceholderText(tr("fa_metric_filter_ph", lang))
        self.ed_search.textChanged.connect(self._populate)
        btn_all = QPushButton(tr("cpk_sel_check_all", lang))
        btn_none = QPushButton(tr("cpk_sel_check_none", lang))
        btn_spec = QPushButton(tr("fa_cols_spec_only", lang))
        btn_all.clicked.connect(lambda: self._set_visible_checked(True))
        btn_none.clicked.connect(lambda: self._set_visible_checked(False))
        btn_spec.clicked.connect(self._check_spec_only)
        top.addWidget(self.ed_search, 1)
        top.addWidget(btn_all)
        top.addWidget(btn_none)
        top.addWidget(btn_spec)
        lay.addLayout(top)

        self.list_cols = QListWidget()
        self.list_cols.itemChanged.connect(self._on_item_changed)
        lay.addWidget(self.list_cols, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self._populate()

    def _has_spec(self, col: str) -> bool:
        lim = self._limits.get(col)
        return bool(lim and (lim.get("LSL") is not None or lim.get("USL") is not None))

    def _populate(self) -> None:
        q = self.ed_search.text().strip().casefold()
        terms = [t for t in q.split() if t]
        self.list_cols.blockSignals(True)
        self.list_cols.clear()
        for col in self._all_cols:
            if terms and not all(t in col.casefold() for t in terms):
                continue
            lim = self._limits.get(col, {})
            tag = ""
            if lim.get("LSL") is not None or lim.get("USL") is not None:
                l_s = f"{lim['LSL']:g}" if lim.get("LSL") is not None else "—"
                u_s = f"{lim['USL']:g}" if lim.get("USL") is not None else "—"
                tag = f"   [{l_s} .. {u_s}]"
            it = QListWidgetItem(f"{col}{tag}")
            it.setData(Qt.ItemDataRole.UserRole, col)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if col in self._checked else Qt.CheckState.Unchecked)
            self.list_cols.addItem(it)
        self.list_cols.blockSignals(False)

    def _on_item_changed(self, item: QListWidgetItem) -> None:
        col = item.data(Qt.ItemDataRole.UserRole)
        if not col:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._checked.add(str(col))
        else:
            self._checked.discard(str(col))

    def _set_visible_checked(self, checked: bool) -> None:
        self.list_cols.blockSignals(True)
        for i in range(self.list_cols.count()):
            it = self.list_cols.item(i)
            col = str(it.data(Qt.ItemDataRole.UserRole) or "")
            it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            if checked:
                self._checked.add(col)
            else:
                self._checked.discard(col)
        self.list_cols.blockSignals(False)

    def _check_spec_only(self) -> None:
        self._checked = {c for c in self._all_cols if self._has_spec(c)}
        self._populate()

    def selected_columns(self) -> list[str]:
        return [c for c in self._all_cols if c in self._checked]


# ── Tab 2 Per-Unit Split Pane Widget ──────────────────────────────────────────

class _FaUnitPane(QFrame):
    """Self-contained FA Unit line-chart pane: SN picker + live Run/Legend editor + JMP Line Chart."""

    removeRequested = Signal(object)

    def __init__(self, get_context, parent: QWidget | None = None):
        super().__init__(parent)
        self._get_context = get_context  # returns dict(batch, metric, lsl, nom, usl, theme, lang)
        self.setObjectName("chartCard")
        self.setMinimumWidth(260)
        self.setMinimumHeight(320)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._sn: str = ""
        self._enabled_by_run: dict[str, bool] = {}
        self._label_by_run: dict[str, str] = {}
        self._highlighted_run_id: str | None = None
        self._highlighted_station_idx: int | None = None
        self._legend_run_map: dict[object, str] = {}
        self._line_artists: list[tuple[str, object, object]] = []
        self._label_edits: dict[str, QLineEdit] = {}
        self._run_order: list[FaUnitRun] = []
        self._vertices: list[_FaVertexRecord] = []
        self._vx: np.ndarray = np.empty(0, dtype=float)
        self._vy: np.ndarray = np.empty(0, dtype=float)
        self._hover_ann = None
        self._hovered_vertex_idx: int | None = None
        self._station_vline = None
        self._vertex_halo = None
        self._press_pos: tuple[float, float] | None = None
        self._press_zone: str | None = None
        self._mpl_cids: list[int] = []

        self._build_ui()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(4)

        # Header row: SN picker + overlap badge + close button
        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        self.lbl_sn = QLabel("SN:")
        self.lbl_sn.setStyleSheet("font-weight: 700; font-size: 8.8pt;")
        self.cmb_sn = QComboBox()
        self.cmb_sn.setEditable(True)
        self.cmb_sn.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cmb_sn.setMinimumHeight(28)
        self.cmb_sn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cmb_sn.currentIndexChanged.connect(self._on_sn_index_changed)
        if self.cmb_sn.lineEdit() is not None:
            self.cmb_sn.lineEdit().returnPressed.connect(self._on_sn_edit_committed)
        comp = self.cmb_sn.completer()
        if comp is not None:
            comp.setFilterMode(Qt.MatchFlag.MatchContains)
            comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
            comp.activated[str].connect(self._on_sn_completer_picked)

        self.lbl_overlap = QLabel("")
        self.lbl_overlap.setObjectName("subtleHint")

        self.btn_close = QPushButton("×")
        self.btn_close.setFixedSize(24, 24)
        self.btn_close.setFlat(True)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.setStyleSheet(
            "QPushButton { font-size: 13pt; font-weight: 600; border-radius: 4px; padding: 0; }"
            "QPushButton:hover { background-color: rgba(200, 75, 89, 0.16); color: #c84b59; }"
        )
        self.btn_close.clicked.connect(lambda: self.removeRequested.emit(self))

        hdr.addWidget(self.lbl_sn)
        hdr.addWidget(self.cmb_sn, 1)
        hdr.addWidget(self.lbl_overlap)
        hdr.addWidget(self.btn_close)
        lay.addLayout(hdr)

        # Compact inline Run / Legend Editor table
        self.run_table = QTableWidget()
        self.run_table.setColumnCount(5)
        self.run_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.run_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.run_table.setAlternatingRowColors(True)
        self.run_table.verticalHeader().setVisible(False)
        self.run_table.verticalHeader().setDefaultSectionSize(25)
        hh = self.run_table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.run_table.setMinimumHeight(56)
        self.run_table.setMaximumHeight(124)
        lay.addWidget(self.run_table)

        # Full-height JMP Line Chart + Interactive Axis Interactor
        self.fig = Figure(figsize=(6.4, 3.6), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.interactor = _JmpAxisInteractor(self.canvas, self.fig)
        self._mpl_cids = [
            self.canvas.mpl_connect("pick_event", self._on_legend_pick),
            self.canvas.mpl_connect("motion_notify_event", self._on_chart_hover),
            self.canvas.mpl_connect("button_press_event", self._on_chart_press),
            self.canvas.mpl_connect("button_release_event", self._on_chart_release),
            self.canvas.mpl_connect("key_press_event", self._on_chart_key),
            self.canvas.mpl_connect("figure_leave_event", self._on_chart_leave),
        ]
        lay.addWidget(self.canvas, 1)

    def detach(self) -> None:
        self.interactor.detach()
        for cid in self._mpl_cids:
            try:
                self.canvas.mpl_disconnect(cid)
            except Exception:
                pass
        self._mpl_cids.clear()

    def apply_language(self, lang: str) -> None:
        self.lbl_sn.setText(tr("fa_pane_sn_lbl", lang))
        self.btn_close.setToolTip(tr("fa_remove_unit_tip", lang))
        self.run_table.setHorizontalHeaderLabels([
            tr("fa_col_show", lang),
            tr("fa_col_order", lang),
            tr("fa_col_time", lang),
            tr("fa_col_label", lang),
            tr("fa_col_file", lang),
        ])

    def set_close_visible(self, visible: bool) -> None:
        self.btn_close.setVisible(visible)

    def current_sn(self) -> str:
        return self._sn

    def run_label(self, run_id: str) -> str:
        run = next((r for r in self._run_order if r.run_id == run_id), None)
        default_lbl = run.default_label if run is not None else ""
        return self._label_by_run.get(run_id, default_lbl)

    def set_run_label(self, run_id: str, new_label: str) -> None:
        """Programmatically or interactively update a run's legend label and redraw live."""
        self._label_by_run[run_id] = str(new_label)
        ed = self._label_edits.get(run_id)
        if ed is not None and ed.text() != str(new_label):
            ed.blockSignals(True)
            ed.setText(str(new_label))
            ed.blockSignals(False)
        for r in self._run_order:
            if r.run_id == run_id:
                r.custom_label = str(new_label)
                break
        self.render_chart()

    def set_run_enabled(self, run_id: str, enabled: bool) -> None:
        self._enabled_by_run[run_id] = bool(enabled)
        self.render_chart()

    def populate_sn_choices(self, batch: FaBatchData | None, preferred_sn: str | None = None) -> None:
        self.cmb_sn.blockSignals(True)
        self.cmb_sn.clear()
        if batch is None or not batch.sn_order:
            self._sn = ""
            self._run_order = []
            self.lbl_overlap.setText("")
            self.cmb_sn.blockSignals(False)
            self._populate_run_table()
            self.render_chart()
            return

        for sn in batch.sn_order:
            n_runs = batch.sn_counts.get(sn, 0)
            n_files = batch.sn_file_counts.get(sn, 0)
            if n_files >= 2:
                disp = f"{sn}  ({n_runs} runs · {n_files} files)"
            elif n_runs >= 2:
                disp = f"{sn}  ({n_runs} runs)"
            else:
                disp = f"{sn}  (1 run)"
            self.cmb_sn.addItem(disp, sn)

        target_sn = preferred_sn if (preferred_sn and preferred_sn in batch.runs_by_sn) else (
            self._sn if self._sn in batch.runs_by_sn else batch.sn_order[0]
        )
        idx = self.cmb_sn.findData(target_sn)
        if idx >= 0:
            self.cmb_sn.setCurrentIndex(idx)
        self._sn = target_sn
        self.cmb_sn.blockSignals(False)
        self._load_runs_for_current_sn()

    def reset_state(self) -> None:
        """Clear all cached per-run labels, enable states, and highlight state."""
        self._sn = ""
        self._enabled_by_run.clear()
        self._label_by_run.clear()
        self._highlighted_run_id = None
        self._highlighted_station_idx = None
        self._legend_run_map.clear()
        self._line_artists.clear()
        self._label_edits.clear()
        self._run_order = []
        self._vertices = []
        self._vx = np.empty(0, dtype=float)
        self._vy = np.empty(0, dtype=float)
        self._hovered_vertex_idx = None
        self._hover_ann = None
        self._station_vline = None
        self._vertex_halo = None

    def _on_sn_completer_picked(self, text: str) -> None:
        idx = self.cmb_sn.findText(text, Qt.MatchFlag.MatchExactly)
        if idx >= 0:
            self.cmb_sn.setCurrentIndex(idx)

    def _on_sn_edit_committed(self) -> None:
        query = self.cmb_sn.currentText().strip()
        if not query:
            return
        q_cf = query.casefold()
        exact_idx = -1
        prefix_idx = -1
        sub_idx = -1
        for i in range(self.cmb_sn.count()):
            sn_val = str(self.cmb_sn.itemData(i) or "")
            disp_val = self.cmb_sn.itemText(i)
            sn_cf = sn_val.casefold()
            if sn_cf == q_cf or disp_val.casefold() == q_cf:
                exact_idx = i
                break
            if prefix_idx < 0 and sn_cf.startswith(q_cf):
                prefix_idx = i
            if sub_idx < 0 and (q_cf in sn_cf or q_cf in disp_val.casefold()):
                sub_idx = i
        pick = exact_idx if exact_idx >= 0 else (prefix_idx if prefix_idx >= 0 else sub_idx)
        if pick >= 0:
            self.cmb_sn.setCurrentIndex(pick)

    def _on_sn_index_changed(self, idx: int) -> None:
        if idx < 0:
            return
        sn = self.cmb_sn.itemData(idx)
        if not sn:
            return
        sn_s = str(sn)
        if sn_s == self._sn:
            return
        self._sn = sn_s
        self._highlighted_run_id = None
        self._highlighted_station_idx = None
        self._load_runs_for_current_sn()

    def _load_runs_for_current_sn(self) -> None:
        ctx = self._get_context()
        batch: FaBatchData | None = ctx["batch"]
        if batch is None or self._sn not in batch.runs_by_sn:
            self._run_order = []
            self.lbl_overlap.setText("")
        else:
            self._run_order = list(batch.runs_by_sn[self._sn])
            n_runs = len(self._run_order)
            n_files = batch.sn_file_counts.get(self._sn, 1)
            self.lbl_overlap.setText(f"{n_runs}×" if n_files < 2 else f"{n_runs} runs / {n_files} files")
            for r in self._run_order:
                self._enabled_by_run.setdefault(r.run_id, True)
                self._label_by_run.setdefault(r.run_id, r.custom_label or r.default_label)
        self._populate_run_table()
        self.render_chart()

    def _populate_run_table(self) -> None:
        ctx = self._get_context()
        is_dark = str(ctx["theme"]).lower() == "dark"
        self._label_edits.clear()
        self.run_table.setRowCount(0)
        self.run_table.setRowCount(len(self._run_order))
        for row_i, run in enumerate(self._run_order):
            col_hex = _vendor_color(row_i, is_dark)

            # Col 0: Checkbox
            chk_wrap = QWidget()
            cl = QHBoxLayout(chk_wrap)
            cl.setContentsMargins(6, 0, 6, 0)
            cl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chk = QCheckBox()
            chk.setChecked(self._enabled_by_run.get(run.run_id, True))
            chk.toggled.connect(lambda checked, rid=run.run_id: self.set_run_enabled(rid, checked))
            cl.addWidget(chk)
            self.run_table.setCellWidget(row_i, 0, chk_wrap)

            # Col 1: Color swatch + Order (T0, T1, T2...)
            ord_wrap = QWidget()
            ol = QHBoxLayout(ord_wrap)
            ol.setContentsMargins(6, 0, 6, 0)
            ol.setSpacing(4)
            sw = QLabel("■")
            sw.setStyleSheet(f"color: {col_hex}; font-size: 9pt; background: transparent;")
            lbl_ord = QLabel(f"T{row_i}")
            lbl_ord.setStyleSheet("font-weight: 700; font-size: 8.3pt; background: transparent;")
            ol.addWidget(sw)
            ol.addWidget(lbl_ord)
            self.run_table.setCellWidget(row_i, 1, ord_wrap)

            # Col 2: Timestamp
            it_ts = QTableWidgetItem(run.timestamp_str)
            it_ts.setToolTip(f"Source: {run.timestamp_source}")
            it_ts.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.run_table.setItem(row_i, 2, it_ts)

            # Col 3: Live Editable Line Name
            ed = QLineEdit(self._label_by_run.get(run.run_id, run.default_label))
            ed.setFrame(True)
            ed.setMinimumHeight(21)
            ed.setStyleSheet("padding: 1px 4px; font-size: 8.3pt;")
            ed.textChanged.connect(lambda text, rid=run.run_id: self._on_inline_label_edited(rid, text))
            self._label_edits[run.run_id] = ed
            self.run_table.setCellWidget(row_i, 3, ed)

            # Col 4: Short file name
            it_file = QTableWidgetItem(_truncate_text(run.file_name, 18))
            it_file.setToolTip(f"{run.file_path}\nSheet: {run.source_sheet}")
            self.run_table.setItem(row_i, 4, it_file)

        # Size compactly so chart keeps maximum vertical height
        row_h = 26
        hdr_h = max(24, self.run_table.horizontalHeader().height())
        n_vis = min(4, max(1, len(self._run_order)))
        self.run_table.setMaximumHeight(hdr_h + row_h * n_vis + 8)
        self.run_table.resizeColumnToContents(2)
        self.run_table.resizeColumnToContents(4)

    def _on_inline_label_edited(self, run_id: str, text: str) -> None:
        new_lbl = str(text)
        self._label_by_run[run_id] = new_lbl
        default_lbl = new_lbl
        for r in self._run_order:
            if r.run_id == run_id:
                r.custom_label = new_lbl
                default_lbl = r.default_label
                break
        # Fast in-place legend text update (avoids full fig.clear() on every keystroke)
        disp = (new_lbl or default_lbl).strip()
        for v in self._vertices:
            if v.run_id == run_id:
                v.run_label = disp
        if self.fig.axes:
            ax = self.fig.axes[0]
            leg = ax.get_legend()
            if leg is not None:
                updated = False
                leg_texts = leg.get_texts()
                for idx_r, (rid, ln, _ll) in enumerate(self._line_artists):
                    if rid == run_id:
                        ln.set_label(disp)
                        if idx_r < len(leg_texts):
                            leg_texts[idx_r].set_text(disp)
                            updated = True
                        break
                if updated:
                    try:
                        self.canvas.draw_idle()
                        renderer = self.canvas.get_renderer()
                        fw = float(self.fig.bbox.width)
                        if fw > 40.0 and leg.get_window_extent(renderer).x1 > fw - 4.0:
                            self.render_chart()
                    except Exception:
                        self.canvas.draw_idle()
                    return
        self.render_chart()

    def _on_legend_pick(self, event) -> None:
        rid = self._legend_run_map.get(event.artist)
        if not rid:
            return
        self._highlighted_run_id = None if self._highlighted_run_id == rid else rid
        self._apply_highlight_styles()

    def _hit_vertex_index(self, px: float | None, py: float | None, radius_px: float = 10.0) -> int | None:
        if px is None or py is None or self._vx.size == 0 or not self.fig.axes:
            return None
        ax = self.fig.axes[0]
        try:
            pts_disp = ax.transData.transform(np.column_stack([self._vx, self._vy]))
        except Exception:
            return None
        d2 = (pts_disp[:, 0] - float(px)) ** 2 + (pts_disp[:, 1] - float(py)) ** 2
        best_i = int(np.argmin(d2))
        dpr = self.interactor._dpr()
        return best_i if d2[best_i] <= (radius_px * dpr) ** 2 else None

    @staticmethod
    def format_vertex_tooltip(rec: _FaVertexRecord) -> str:
        lines = [
            f"SN: {rec.sn}",
            f"Run: {rec.run_label}",
            f"Time: {rec.timestamp_str}" if rec.timestamp_str else "",
            f"Station: {rec.station_label}",
            f"Value: {rec.value:.4f}",
        ]
        if rec.lsl is not None or rec.usl is not None:
            l_s = f"{rec.lsl:g}" if rec.lsl is not None else "—"
            u_s = f"{rec.usl:g}" if rec.usl is not None else "—"
            lines.append(f"Spec: [{l_s}, {u_s}]")
        if rec.is_oos:
            lines.append("[OOS]")
        return "\n".join(s for s in lines if s)

    def _on_chart_hover(self, event) -> None:
        if event is None or self.interactor._active_mode is not None or not self.fig.axes:
            return
        if self._hover_ann is None:
            return
        zone, _ax = self.interactor._hit_zone(event.x, event.y)
        if zone != "plot":
            if self._hover_ann.get_visible():
                self._hover_ann.set_visible(False)
                self._hovered_vertex_idx = None
                self.canvas.draw_idle()
            return
        hit = self._hit_vertex_index(event.x, event.y)
        if hit is None:
            if self._hover_ann.get_visible():
                self._hover_ann.set_visible(False)
                self._hovered_vertex_idx = None
                self.canvas.draw_idle()
            return
        if hit == self._hovered_vertex_idx and self._hover_ann.get_visible():
            return
        self._hovered_vertex_idx = hit
        rec = self._vertices[hit]
        _position_hover_annotation(
            self._hover_ann, self.fig.axes[0], rec.x, rec.y, self.format_vertex_tooltip(rec)
        )
        self.canvas.draw_idle()

    def _on_chart_press(self, event) -> None:
        if event is None or event.button != 1 or getattr(event, "dblclick", False):
            self._press_pos = None
            self._press_zone = None
            return
        zone, _ax = self.interactor._hit_zone(event.x, event.y)
        self._press_zone = zone
        self._press_pos = (float(event.x), float(event.y)) if (event.x is not None and event.y is not None) else None

    def _on_chart_release(self, event) -> None:
        press = self._press_pos
        p_zone = self._press_zone
        self._press_pos = None
        self._press_zone = None
        if event is None or event.button != 1 or press is None or p_zone != "plot":
            return
        if event.x is None or event.y is None:
            return
        dpr = self.interactor._dpr()
        if math.hypot(float(event.x) - press[0], float(event.y) - press[1]) > 4.0 * dpr:
            return
        hit = self._hit_vertex_index(event.x, event.y, radius_px=11.0)
        if hit is not None:
            rec = self._vertices[hit]
            self.highlight_vertex(rec)
        else:
            self.clear_highlight()

    def _on_chart_key(self, event) -> None:
        if event is not None and str(getattr(event, "key", "")).casefold() == "escape":
            self.clear_highlight()

    def _on_chart_leave(self, _event) -> None:
        if self._hover_ann is not None and self._hover_ann.get_visible():
            self._hover_ann.set_visible(False)
            self._hovered_vertex_idx = None
            self.canvas.draw_idle()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clear_highlight()
            event.accept()
            return
        super().keyPressEvent(event)

    def highlight_vertex(self, rec: _FaVertexRecord) -> None:
        """Bold the clicked run's line and draw a subtle vertical hairline at its station X."""
        self._highlighted_run_id = rec.run_id
        self._highlighted_station_idx = rec.station_idx
        self._update_station_indicator(rec.station_idx, focus_xy=(rec.x, rec.y))
        self._apply_highlight_styles()

    def clear_highlight(self) -> None:
        if self._highlighted_run_id is None and self._highlighted_station_idx is None:
            return
        self._highlighted_run_id = None
        self._highlighted_station_idx = None
        if self._station_vline is not None:
            self._station_vline.set_visible(False)
        if self._vertex_halo is not None:
            self._vertex_halo.set_visible(False)
        self._apply_highlight_styles()

    def _update_station_indicator(self, station_idx: int | None, focus_xy: tuple[float, float] | None = None) -> None:
        if self._station_vline is not None:
            if station_idx is not None:
                self._station_vline.set_xdata([float(station_idx), float(station_idx)])
                self._station_vline.set_visible(True)
            else:
                self._station_vline.set_visible(False)
        if self._vertex_halo is not None:
            if focus_xy is not None:
                self._vertex_halo.set_data([focus_xy[0]], [focus_xy[1]])
                self._vertex_halo.set_visible(True)
            else:
                self._vertex_halo.set_visible(False)

    def _apply_highlight_styles(self) -> None:
        hl = self._highlighted_run_id
        for rid, ln, leg_ln in self._line_artists:
            if hl is None or rid == hl:
                ln.set_alpha(1.0)
                ln.set_linewidth(2.4 if hl == rid else 1.75)
                ln.set_zorder(6 if hl == rid else 4)
                if leg_ln is not None:
                    leg_ln.set_alpha(1.0)
                    leg_ln.set_linewidth(2.6 if hl == rid else 1.9)
            else:
                ln.set_alpha(0.18)
                ln.set_linewidth(1.1)
                ln.set_zorder(3)
                if leg_ln is not None:
                    leg_ln.set_alpha(0.30)
                    leg_ln.set_linewidth(1.2)
        self.canvas.draw_idle()

    def render_chart(self) -> None:
        ctx = self._get_context()
        lang: str = str(ctx["lang"])
        theme: str = str(ctx["theme"])
        metric: FaMetricGroup | None = ctx["metric"]
        lsl_ovr: float | None = ctx["lsl"]
        nom_ovr: float | None = ctx["nom"]
        usl_ovr: float | None = ctx["usl"]

        _configure_jmp_fonts(lang)
        js = _jmp_style(theme)
        is_dark = bool(js["is_dark"])
        ax_bg = str(js["ax_bg"])
        lim_col = str(js["lim_col"])
        nom_col = str(js["nom_col"])

        self._legend_run_map.clear()
        self._line_artists.clear()
        self._vertices = []
        self._vx = np.empty(0, dtype=float)
        self._vy = np.empty(0, dtype=float)
        self._hovered_vertex_idx = None
        self._hover_ann = None
        self._station_vline = None
        self._vertex_halo = None
        self.fig.clear()
        self.fig.patch.set_facecolor(str(js["fig_bg"]))
        ax = self.fig.add_subplot(111)
        _style_jmp_axes(ax, js, y_grid=True)

        if not self._run_order or metric is None or not metric.columns:
            ax.text(
                0.5, 0.5, tr("fa_pane_empty", lang),
                ha="center", va="center", color=str(js["muted"]), fontsize=9.2,
                transform=ax.transAxes,
            )
            ax.set_xticks([])
            ax.set_yticks([])
            self.fig.subplots_adjust(left=0.06, right=0.97, top=0.90, bottom=0.10)
            self.interactor.capture_home()
            self.canvas.draw_idle()
            return

        cols = metric.columns
        x_labels = metric.station_labels if len(metric.station_labels) == len(cols) else cols
        n_pts = len(cols)
        xs = np.arange(n_pts, dtype=float)

        # Build per-station spec arrays (overrides take priority over embedded sheet limits)
        lsl_arr = np.full(n_pts, np.nan, dtype=float)
        nom_arr = np.full(n_pts, np.nan, dtype=float)
        usl_arr = np.full(n_pts, np.nan, dtype=float)
        for i, c in enumerate(cols):
            lim = metric.limits_by_col.get(c, {})
            lv = lsl_ovr if lsl_ovr is not None else lim.get("LSL")
            nv = nom_ovr if nom_ovr is not None else lim.get("Target")
            uv = usl_ovr if usl_ovr is not None else lim.get("USL")
            if lv is not None and math.isfinite(lv):
                lsl_arr[i] = float(lv)
            if nv is not None and math.isfinite(nv):
                nom_arr[i] = float(nv)
            if uv is not None and math.isfinite(uv):
                usl_arr[i] = float(uv)

        both_fin = np.isfinite(lsl_arr) & np.isfinite(usl_arr)
        if both_fin.any():
            if n_pts == 1:
                ax.axhspan(float(lsl_arr[0]), float(usl_arr[0]), facecolor=str(js["band_fc"]), alpha=float(js["band_alpha"]), zorder=0)
            else:
                ax.fill_between(
                    xs, lsl_arr, usl_arr, where=both_fin, step="mid",
                    facecolor=str(js["band_fc"]), alpha=float(js["band_alpha"]), zorder=0,
                )

        if np.isfinite(usl_arr).any():
            if np.all(np.isfinite(usl_arr)) and np.nanmin(usl_arr) == np.nanmax(usl_arr):
                ax.axhline(float(np.nanmean(usl_arr)), color=lim_col, linestyle="--", linewidth=1.15, zorder=2)
            else:
                ax.step(xs, usl_arr, where="mid", color=lim_col, linestyle="--", linewidth=1.15, zorder=2)
        if np.isfinite(lsl_arr).any():
            if np.all(np.isfinite(lsl_arr)) and np.nanmin(lsl_arr) == np.nanmax(lsl_arr):
                ax.axhline(float(np.nanmean(lsl_arr)), color=lim_col, linestyle="--", linewidth=1.15, zorder=2)
            else:
                ax.step(xs, lsl_arr, where="mid", color=lim_col, linestyle="--", linewidth=1.15, zorder=2)
        if np.isfinite(nom_arr).any():
            if np.all(np.isfinite(nom_arr)) and np.nanmin(nom_arr) == np.nanmax(nom_arr):
                ax.axhline(float(np.nanmean(nom_arr)), color=nom_col, linestyle="-", linewidth=1.0, alpha=0.85, zorder=2)
            else:
                ax.step(xs, nom_arr, where="mid", color=nom_col, linestyle="-", linewidth=1.0, alpha=0.85, zorder=2)

        y_vals_all: list[float] = []
        for arr_sp in (lsl_arr, nom_arr, usl_arr):
            y_vals_all.extend(arr_sp[np.isfinite(arr_sp)].tolist())

        total_oos = 0
        legend_handles: list[Line2D] = []
        run_ids_plotted: list[str] = []
        for row_i, run in enumerate(self._run_order):
            if not self._enabled_by_run.get(run.run_id, True):
                continue
            ys = np.array([run.values_by_col.get(c, np.nan) for c in cols], dtype=float)
            fin = np.isfinite(ys)
            if not fin.any():
                continue
            y_vals_all.extend(ys[fin].tolist())
            col_hex = _vendor_color(row_i, is_dark)
            lbl_text = (self._label_by_run.get(run.run_id, run.default_label) or run.default_label).strip()
            ln, = ax.plot(
                xs,
                ys,
                color=col_hex,
                linewidth=1.75,
                marker="o",
                markersize=3.8 if n_pts <= 30 else 2.8,
                markerfacecolor=col_hex,
                markeredgecolor=ax_bg,
                markeredgewidth=0.4,
                label=lbl_text,
                zorder=4,
            )
            # Highlight OOS points with subtle hollow red diamond
            oos_mask = np.zeros(n_pts, dtype=bool)
            oos_mask |= fin & np.isfinite(usl_arr) & (ys > usl_arr)
            oos_mask |= fin & np.isfinite(lsl_arr) & (ys < lsl_arr)
            n_oos_r = int(oos_mask.sum())
            total_oos += n_oos_r
            if n_oos_r > 0:
                ax.plot(
                    xs[oos_mask], ys[oos_mask],
                    linestyle="None", marker="D", markersize=6.0,
                    markerfacecolor="none", markeredgecolor=str(js["outlier_edge"]),
                    markeredgewidth=1.25, zorder=7,
                )
            legend_handles.append(
                Line2D([0], [0], color=col_hex, lw=1.9, marker="o", markersize=4.5, label=lbl_text)
            )
            run_ids_plotted.append(run.run_id)
            self._line_artists.append((run.run_id, ln, None))

            # Collect vertex metadata for instant JMP-style hover/click highlighting
            for st_i in np.flatnonzero(fin):
                yv = float(ys[st_i])
                lv_i = float(lsl_arr[st_i]) if math.isfinite(lsl_arr[st_i]) else None
                uv_i = float(usl_arr[st_i]) if math.isfinite(usl_arr[st_i]) else None
                self._vertices.append(_FaVertexRecord(
                    run_id=run.run_id,
                    run_label=lbl_text,
                    sn=run.sn,
                    timestamp_str=run.timestamp_str,
                    station_idx=int(st_i),
                    station_label=str(x_labels[st_i]),
                    col_name=str(cols[st_i]),
                    value=yv,
                    x=float(xs[st_i]),
                    y=yv,
                    lsl=lv_i,
                    usl=uv_i,
                    is_oos=bool(oos_mask[st_i]),
                ))

        if self._vertices:
            self._vx = np.array([v.x for v in self._vertices], dtype=float)
            self._vy = np.array([v.y for v in self._vertices], dtype=float)

        if y_vals_all:
            ylo, yhi = min(y_vals_all), max(y_vals_all)
            span = max(yhi - ylo, 1e-4)
            ax.set_ylim(ylo - span * 0.14, yhi + span * 0.16)
        ax.set_xlim(-0.5, max(0.5, n_pts - 0.5))

        # Adaptive non-overlapping X station ticks
        panel_w_in = max(2.2, float(self.fig.get_figwidth()) * 0.68)
        max_c = max((len(str(s)) for s in x_labels), default=4)
        angle_deg, tick_fs, step = compute_adaptive_axis_layout(
            len(x_labels), panel_w_in=panel_w_in, max_chars=max_c, min_fs=6.4, max_fs=8.2
        )
        disp_lbls = thin_axis_labels(x_labels, step)
        ax.set_xticks(xs)
        ax.set_xticklabels(
            disp_lbls,
            rotation=angle_deg,
            ha="right" if angle_deg > 10 else "center",
            rotation_mode="anchor",
            fontsize=min(8.2, max(6.4, tick_fs)),
            color=str(js["fg"]),
        )
        ax.set_ylabel(metric.label.split(" (", 1)[0], fontsize=8.2, color=str(js["fg"]))

        bottom_m = 0.22 if angle_deg >= 35 else (0.17 if angle_deg >= 15 else 0.12)
        self.fig.subplots_adjust(left=0.11, right=0.76, top=0.86, bottom=bottom_m)

        leg = None
        if legend_handles:
            leg = ax.legend(
                handles=legend_handles,
                title="Run / Stage",
                title_fontsize=7.5,
                loc="center left",
                bbox_to_anchor=(1.02, 0.5),
                fontsize=7.5,
                frameon=True,
                facecolor=str(js["leg_bg"]),
                edgecolor=str(js["leg_edge"]),
                labelcolor=str(js["fg"]),
                borderpad=0.45,
                labelspacing=0.45,
            )
            if leg.get_title() is not None:
                leg.get_title().set_fontweight("bold")
                leg.get_title().set_color(str(js["fg"]))
            leg_lines = leg.get_lines()
            leg_texts = leg.get_texts()
            updated_artists: list[tuple[str, object, object]] = []
            for idx_r, (rid, ln, _old) in enumerate(self._line_artists):
                ll = leg_lines[idx_r] if idx_r < len(leg_lines) else None
                lt = leg_texts[idx_r] if idx_r < len(leg_texts) else None
                if ll is not None:
                    ll.set_picker(True)
                    ll.set_pickradius(6)
                    self._legend_run_map[ll] = rid
                if lt is not None:
                    lt.set_picker(True)
                    self._legend_run_map[lt] = rid
                updated_artists.append((rid, ln, ll))
            self._line_artists = updated_artists

            _fit_right_legend(
                self.fig, self.canvas, ax, leg,
                left=0.11, base_right=0.76, top=0.86, bottom=bottom_m, min_right=0.50,
            )

        # Inline non-overlapping USL/LSL labels
        if np.isfinite(usl_arr).any() or np.isfinite(lsl_arr).any():
            pos_after = ax.get_position()
            uniform_usl = np.isfinite(usl_arr).any() and (np.nanmin(usl_arr) == np.nanmax(usl_arr))
            uniform_lsl = np.isfinite(lsl_arr).any() and (np.nanmin(lsl_arr) == np.nanmax(lsl_arr))
            if (not np.isfinite(usl_arr).any() or uniform_usl) and (not np.isfinite(lsl_arr).any() or uniform_lsl):
                xl0, xl1 = ax.get_xlim()
                x_anchor = xl0 + (xl1 - xl0) * 0.015
                if np.isfinite(usl_arr).any():
                    uv = float(np.nanmean(usl_arr))
                    ax.annotate(
                        f"USL {uv:g}", xy=(x_anchor, uv), xytext=(0, 3), textcoords="offset points",
                        color=lim_col, fontsize=7.2, fontweight="bold", va="bottom", ha="left",
                        bbox={"boxstyle": "square,pad=0.06", "facecolor": ax_bg, "edgecolor": "none", "alpha": 0.88},
                        zorder=8,
                    )
                if np.isfinite(lsl_arr).any():
                    lv = float(np.nanmean(lsl_arr))
                    ax.annotate(
                        f"LSL {lv:g}", xy=(x_anchor, lv), xytext=(0, -3), textcoords="offset points",
                        color=lim_col, fontsize=7.2, fontweight="bold", va="top", ha="left",
                        bbox={"boxstyle": "square,pad=0.06", "facecolor": ax_bg, "edgecolor": "none", "alpha": 0.88},
                        zorder=8,
                    )
            else:
                place_non_overlapping_spec_labels(
                    ax, x_labels, usl_arr, lsl_arr,
                    fig_w_in=float(self.fig.get_figwidth()),
                    fig_h_in=float(self.fig.get_figheight()),
                    n_rows_grid=1, n_cols_grid=1, spec_fs=7.0,
                    lim_col=lim_col, ax_bg=ax_bg, allow_ylim_expand=True,
                    panel_w_frac=float(pos_after.width),
                    panel_h_frac=float(pos_after.height),
                )

        m_short = metric.label.split(" (", 1)[0]
        hdr = f"{self._sn} — {m_short}"
        if total_oos > 0:
            hdr += f"   [OOS: {total_oos}]"
        _draw_jmp_header_strip(ax, hdr, js, self.fig, strip_px=20.0, fontsize=8.6)

        # Reusable lightweight overlay artists (hover tooltip + station vertical hairline + vertex halo)
        self._station_vline = ax.axvline(
            0.0, color=str(js["hl_fill"]), linestyle="--", linewidth=1.15, alpha=0.80, zorder=2, visible=False
        )
        self._vertex_halo, = ax.plot(
            [], [], linestyle="None", marker="o", markersize=8.5,
            markerfacecolor=str(js["hl_fill"]), markeredgecolor=str(js["hl_edge"]),
            markeredgewidth=1.4, zorder=15, visible=False,
        )
        self._hover_ann = ax.annotate(
            "", xy=(0, 0), xytext=(11, 11), textcoords="offset points",
            fontsize=7.5, color=str(js["tip_fg"]),
            bbox={
                "boxstyle": "round,pad=0.35",
                "facecolor": str(js["tip_bg"]),
                "edgecolor": str(js["tip_edge"]),
                "linewidth": 0.9,
                "alpha": 0.96,
            },
            zorder=30, visible=False,
        )
        if self._highlighted_station_idx is not None and 0 <= self._highlighted_station_idx < n_pts:
            self._update_station_indicator(self._highlighted_station_idx)
        else:
            self._highlighted_station_idx = None

        self.interactor.capture_home()
        if self._highlighted_run_id in run_ids_plotted:
            self._apply_highlight_styles()
        else:
            self._highlighted_run_id = None
            self.canvas.draw_idle()

    def export_rows(self) -> list[dict[str, object]]:
        ctx = self._get_context()
        metric: FaMetricGroup | None = ctx["metric"]
        lsl_ovr: float | None = ctx["lsl"]
        nom_ovr: float | None = ctx["nom"]
        usl_ovr: float | None = ctx["usl"]
        if not self._run_order or metric is None:
            return []
        m_short = metric.label.split(" (", 1)[0]
        out: list[dict[str, object]] = []
        x_labels = metric.station_labels if len(metric.station_labels) == len(metric.columns) else metric.columns
        for row_i, run in enumerate(self._run_order):
            if not self._enabled_by_run.get(run.run_id, True):
                continue
            lbl = (self._label_by_run.get(run.run_id, run.default_label) or run.default_label).strip()
            for col, st_lbl in zip(metric.columns, x_labels):
                val = run.values_by_col.get(col)
                lim = metric.limits_by_col.get(col, {})
                lsl = lsl_ovr if lsl_ovr is not None else lim.get("LSL")
                nom = nom_ovr if nom_ovr is not None else lim.get("Target")
                usl = usl_ovr if usl_ovr is not None else lim.get("USL")
                oos = False
                if val is not None and math.isfinite(val):
                    if lsl is not None and val < lsl:
                        oos = True
                    if usl is not None and val > usl:
                        oos = True
                out.append({
                    "SN": run.sn,
                    "Order": f"T{row_i}",
                    "Line Name": lbl,
                    "Timestamp": run.timestamp_str,
                    "Timestamp Source": run.timestamp_source,
                    "File": run.file_name,
                    "Sheet": run.source_sheet,
                    "Metric": m_short,
                    "Station": st_lbl,
                    "Column": col,
                    "Value": val,
                    "LSL": lsl,
                    "Nominal": nom,
                    "USL": usl,
                    "OOS": oos,
                })
        return out


# ── Tab 1 Per-Sheet JMP Box Plot Widget (with Hover & Click Unit Highlight) ──

class _CpkChartSheet(QWidget):
    """Single switchable CPK Box Plot comparison sheet with JMP hover & unit-trajectory highlighting."""

    def __init__(self, get_options, parent: QWidget | None = None):
        super().__init__(parent)
        self._get_options = get_options
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.group: CpkMultiGroup | None = None
        self.chart_mode: str = "empty"
        self._dirty: bool = False
        self._last_js: dict[str, object] = _jmp_style(get_current_theme())

        self.fig = Figure(figsize=(11.0, 5.2), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.interactor = _JmpAxisInteractor(self.canvas, self.fig)
        lay.addWidget(self.canvas, 1)

        # Interactive metadata & lightweight overlay artists (never call fig.clear() on hover/click!)
        self._points: list[_CpkPointRecord] = []
        self._pts_x: np.ndarray = np.empty(0, dtype=float)
        self._pts_y: np.ndarray = np.empty(0, dtype=float)
        self._unit_points: dict[tuple[str, str], list[_CpkPointRecord]] = {}
        self._scatter_artists: list[tuple[object, float]] = []
        self._outlier_artists: list[tuple[object, float]] = []
        self._hover_ann = None
        self._hovered_idx: int | None = None
        self._highlight_artists: list[object] = []
        self.highlighted_unit: tuple[str, str] | None = None
        self.highlighted_point: _CpkPointRecord | None = None
        self._press_pos: tuple[float, float] | None = None
        self._press_zone: str | None = None

        self._mpl_cids = [
            self.canvas.mpl_connect("motion_notify_event", self._on_hover),
            self.canvas.mpl_connect("button_press_event", self._on_press),
            self.canvas.mpl_connect("button_release_event", self._on_release),
            self.canvas.mpl_connect("key_press_event", self._on_key),
            self.canvas.mpl_connect("figure_leave_event", self._on_leave),
        ]

    def detach(self) -> None:
        self.interactor.detach()
        for cid in self._mpl_cids:
            try:
                self.canvas.mpl_disconnect(cid)
            except Exception:
                pass
        self._mpl_cids.clear()

    def _reset_interactive_state(self) -> None:
        self._points = []
        self._pts_x = np.empty(0, dtype=float)
        self._pts_y = np.empty(0, dtype=float)
        self._unit_points = {}
        self._scatter_artists = []
        self._outlier_artists = []
        self._hover_ann = None
        self._hovered_idx = None
        self._highlight_artists = []

    def _compute_top_and_subtitle_y(self, strip_px: float = 21.0) -> tuple[float, float]:
        fig_h_px = max(180.0, float(self.fig.get_figheight()) * float(self.fig.dpi))
        top_margin = max(0.56, min(0.84, 1.0 - (strip_px + 30.0) / fig_h_px))
        ax_top_px = top_margin * fig_h_px
        sub_y = min(0.968, (ax_top_px + strip_px + 13.0) / fig_h_px)
        return top_margin, sub_y

    def _finalize_hover_artist(self, ax, js: dict[str, object]) -> None:
        if self._points:
            self._pts_x = np.array([p.x for p in self._points], dtype=float)
            self._pts_y = np.array([p.y for p in self._points], dtype=float)
        self._hover_ann = ax.annotate(
            "", xy=(0, 0), xytext=(11, 11), textcoords="offset points",
            fontsize=7.6, color=str(js["tip_fg"]),
            bbox={
                "boxstyle": "round,pad=0.38",
                "facecolor": str(js["tip_bg"]),
                "edgecolor": str(js["tip_edge"]),
                "linewidth": 0.9,
                "alpha": 0.97,
            },
            zorder=30, visible=False,
        )

    @staticmethod
    def format_point_tooltip(rec: _CpkPointRecord) -> str:
        lines = [
            f"Vendor: {rec.vendor_label}",
            f"Unit / SN: {rec.unit_id}",
            f"Point: {rec.point_label}",
        ]
        val_line = f"Value: {rec.value:.4f}"
        if rec.nom is not None and math.isfinite(rec.nom):
            val_line += f"  (Δ Nom: {rec.value - rec.nom:+.4f})"
        lines.append(val_line)
        badges: list[str] = []
        if rec.is_oos:
            badges.append("OOS")
        if rec.is_outlier:
            badges.append("Outlier")
        if badges:
            lines.append(" · ".join(f"[{b}]" for b in badges))
        return "\n".join(lines)

    def _hit_point_index(self, px: float | None, py: float | None, radius_px: float = 9.0) -> int | None:
        if px is None or py is None or self._pts_x.size == 0 or not self.fig.axes:
            return None
        ax = self.fig.axes[0]
        try:
            pts_disp = ax.transData.transform(np.column_stack([self._pts_x, self._pts_y]))
        except Exception:
            return None
        d2 = (pts_disp[:, 0] - float(px)) ** 2 + (pts_disp[:, 1] - float(py)) ** 2
        best_i = int(np.argmin(d2))
        dpr = self.interactor._dpr()
        return best_i if d2[best_i] <= (radius_px * dpr) ** 2 else None

    def _on_hover(self, event) -> None:
        if event is None or self.interactor._active_mode is not None or not self.fig.axes:
            return
        if self._hover_ann is None:
            return
        zone, _ax = self.interactor._hit_zone(event.x, event.y)
        if zone != "plot":
            if self._hover_ann.get_visible():
                self._hover_ann.set_visible(False)
                self._hovered_idx = None
                self.canvas.draw_idle()
            return
        hit = self._hit_point_index(event.x, event.y, radius_px=9.0)
        if hit is None:
            if self._hover_ann.get_visible():
                self._hover_ann.set_visible(False)
                self._hovered_idx = None
                self.canvas.draw_idle()
            return
        if hit == self._hovered_idx and self._hover_ann.get_visible():
            return
        self._hovered_idx = hit
        rec = self._points[hit]
        _position_hover_annotation(
            self._hover_ann, self.fig.axes[0], rec.x, rec.y, self.format_point_tooltip(rec)
        )
        self.canvas.draw_idle()

    def _on_press(self, event) -> None:
        if event is None or event.button != 1 or getattr(event, "dblclick", False):
            self._press_pos = None
            self._press_zone = None
            return
        zone, _ax = self.interactor._hit_zone(event.x, event.y)
        self._press_zone = zone
        self._press_pos = (float(event.x), float(event.y)) if (event.x is not None and event.y is not None) else None

    def _on_release(self, event) -> None:
        press = self._press_pos
        p_zone = self._press_zone
        self._press_pos = None
        self._press_zone = None
        if event is None or event.button != 1 or press is None or p_zone != "plot":
            return
        if event.x is None or event.y is None:
            return
        dpr = self.interactor._dpr()
        if math.hypot(float(event.x) - press[0], float(event.y) - press[1]) > 4.0 * dpr:
            return
        hit = self._hit_point_index(event.x, event.y, radius_px=10.5)
        if hit is not None:
            rec = self._points[hit]
            self.highlight_unit(rec.vendor_id, rec.unit_id, focus_point=rec)
        else:
            self.clear_highlight()

    def _on_key(self, event) -> None:
        if event is not None and str(getattr(event, "key", "")).casefold() == "escape":
            self.clear_highlight()

    def _on_leave(self, _event) -> None:
        if self._hover_ann is not None and self._hover_ann.get_visible():
            self._hover_ann.set_visible(False)
            self._hovered_idx = None
            self.canvas.draw_idle()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.clear_highlight()
            event.accept()
            return
        super().keyPressEvent(event)

    def _remove_highlight_artists(self) -> None:
        for art in self._highlight_artists:
            try:
                art.remove()
            except Exception:
                pass
        self._highlight_artists.clear()

    def clear_highlight(self) -> None:
        if self.highlighted_unit is None and not self._highlight_artists:
            return
        self.highlighted_unit = None
        self.highlighted_point = None
        self._remove_highlight_artists()
        for sc, orig_alpha in self._scatter_artists:
            sc.set_alpha(orig_alpha)
        for ln, orig_alpha in self._outlier_artists:
            ln.set_alpha(orig_alpha)
        self.canvas.draw_idle()

    def highlight_unit(
        self,
        vendor_id: str,
        unit_id: str,
        *,
        focus_point: _CpkPointRecord | None = None,
    ) -> bool:
        """Highlight a specific unit across all points of this chart (no fig.clear())."""
        if not self.fig.axes:
            return False
        key = (str(vendor_id), str(unit_id))
        recs = self._unit_points.get(key)
        if not recs:
            return False
        recs_sorted = sorted(recs, key=lambda r: r.point_idx)
        ax = self.fig.axes[0]
        js = self._last_js

        self._remove_highlight_artists()
        self.highlighted_unit = key
        self.highlighted_point = focus_point or recs_sorted[0]

        # Dim unrelated dots and outlier markers gently
        for sc, _orig in self._scatter_artists:
            sc.set_alpha(0.18)
        for ln, _orig in self._outlier_artists:
            ln.set_alpha(0.22)

        xs = [r.x for r in recs_sorted]
        ys = [r.y for r in recs_sorted]
        hl_fill = str(js["hl_fill"])
        hl_edge = str(js["hl_edge"])

        if self.chart_mode == "group_multi" and len(recs_sorted) >= 2:
            bg_ln, = ax.plot(xs, ys, color=str(js["ax_bg"]), linewidth=3.4, alpha=0.85, zorder=23)
            traj_ln, = ax.plot(xs, ys, color=hl_edge, linewidth=1.9, alpha=0.95, zorder=24)
            self._highlight_artists.extend([bg_ln, traj_ln])

        pts_art = ax.scatter(
            xs, ys,
            s=66 if self.chart_mode == "single_point" else 48,
            c=hl_fill, edgecolors=hl_edge, linewidths=1.55, zorder=25,
        )
        self._highlight_artists.append(pts_art)

        # Persistent callout label on focused point (especially crisp on single-point SPCs)
        fp = self.highlighted_point
        if self.chart_mode == "single_point" or len(recs_sorted) == 1:
            lbl_txt = f"{fp.unit_id}\n{fp.value:.4f}"
            if fp.is_oos:
                lbl_txt += " [OOS]"
            ann = ax.annotate(
                lbl_txt, xy=(fp.x, fp.y), xytext=(12, 10), textcoords="offset points",
                fontsize=7.5, fontweight="bold", color=str(js["tip_fg"]),
                bbox={
                    "boxstyle": "round,pad=0.30",
                    "facecolor": hl_fill if not bool(js["is_dark"]) else "#78350f",
                    "edgecolor": hl_edge,
                    "linewidth": 1.0,
                    "alpha": 0.94,
                },
                arrowprops={"arrowstyle": "-", "color": hl_edge, "lw": 0.9},
                zorder=26,
            )
            self._highlight_artists.append(ann)

        self.canvas.draw_idle()
        return True

    def render_empty(self, lang: str, theme: str) -> None:
        _configure_jmp_fonts(lang)
        js = _jmp_style(theme)
        self._last_js = js
        self.group = None
        self.chart_mode = "empty"
        self._dirty = False
        self._reset_interactive_state()
        self.fig.clear()
        self.fig.patch.set_facecolor(str(js["fig_bg"]))
        ax = self.fig.add_subplot(111)
        _style_jmp_axes(ax, js, y_grid=False)
        ax.text(0.5, 0.5, tr("cpk_chart_empty_r3", lang), ha="center", va="center", color=str(js["muted"]), fontsize=10.0)
        ax.set_xticks([])
        ax.set_yticks([])
        self.fig.subplots_adjust(left=0.05, right=0.98, top=0.92, bottom=0.08)
        self.interactor.capture_home()
        self.canvas.draw_idle()

    def render_group(self, grp: CpkMultiGroup) -> None:
        self.group = grp
        self._dirty = False
        if not grp.is_multi_point:
            self._render_single_point(grp)
        else:
            self._render_multi_point(grp)

    def _is_point_oos(self, val: float, lsl: float | None, usl: float | None, dist_type: str, match_min: bool) -> bool:
        if lsl is not None and math.isfinite(lsl) and not _is_single_sided_inactive(dist_type, "lsl", match_min):
            if val < lsl:
                return True
        if usl is not None and math.isfinite(usl) and not _is_single_sided_inactive(dist_type, "usl", match_min):
            if val > usl:
                return True
        return False

    def _render_single_point(self, grp: CpkMultiGroup) -> None:
        opts = self._get_options()
        lang: str = str(opts["lang"])
        theme: str = str(opts["theme"])
        show_dots: bool = bool(opts["show_dots"])
        show_outliers: bool = bool(opts["show_outliers"])
        match_min: bool = bool(opts["match_excel"])
        target_cpk: float = float(opts["target_cpk"])
        vendor_meta = opts["vendor_meta"]  # (vid) -> (slot_idx, name)

        _configure_jmp_fonts(lang)
        js = _jmp_style(theme)
        self._last_js = js
        is_dark = bool(js["is_dark"])
        self.chart_mode = "single_point"
        self._reset_interactive_state()
        rng = np.random.default_rng(42)

        lim_col = str(js["lim_col"])
        nom_col = str(js["nom_col"])
        out_edge = str(js["outlier_edge"])
        ax_bg = str(js["ax_bg"])

        entries: list[tuple[str, str, str, np.ndarray, list[str], FaiSeries]] = []
        ref_item: FaiSeries | None = None
        for vid in grp.vendor_ids:
            items = grp.points_by_vendor.get(vid, [])
            if not items:
                continue
            it = items[0]
            if ref_item is None:
                ref_item = it
            fin_mask = np.isfinite(it.samples)
            fin_idxs = np.flatnonzero(fin_mask)
            arr = it.samples[fin_mask]
            if arr.size == 0:
                continue
            uids = [it.unit_ids[k] if k < len(it.unit_ids) else f"Row {k + 1}" for k in fin_idxs]
            slot_idx, v_name = vendor_meta(vid)
            short_lbl = _short_vendor_label(vid, v_name, max_name_len=14)
            col_hex = _vendor_color(slot_idx, is_dark)
            entries.append((vid, short_lbl, col_hex, arr, uids, it))

        if not entries or ref_item is None:
            self.render_empty(lang, theme)
            return

        lsl = next((e[5].lsl for e in entries if e[5].lsl is not None), None)
        nom = next((e[5].nominal for e in entries if e[5].nominal is not None), None)
        usl = next((e[5].usl for e in entries if e[5].usl is not None), None)
        dist_type = next((e[5].dist_type for e in entries if e[5].dist_type), "")
        pt_lbl = _pt_short_label(ref_item)

        self.fig.clear()
        self.fig.patch.set_facecolor(str(js["fig_bg"]))
        ax = self.fig.add_subplot(111)
        _style_jmp_axes(ax, js, y_grid=True)

        lsl_inactive = _is_single_sided_inactive(dist_type, "lsl", match_min)
        usl_inactive = _is_single_sided_inactive(dist_type, "usl", match_min)
        if lsl is not None and math.isfinite(lsl) and not lsl_inactive and usl is not None and math.isfinite(usl) and not usl_inactive:
            ax.axhspan(min(lsl, usl), max(lsl, usl), facecolor=str(js["band_fc"]), alpha=float(js["band_alpha"]), zorder=0)

        for val, inactive in ((usl, usl_inactive), (lsl, lsl_inactive)):
            if val is not None and math.isfinite(val):
                ax.axhline(
                    val,
                    color=str(js["muted"]) if inactive else lim_col,
                    linestyle=":" if inactive else "--",
                    linewidth=1.0 if inactive else 1.2,
                    alpha=0.72 if inactive else 0.95,
                    zorder=2,
                )
        if nom is not None and math.isfinite(nom):
            ax.axhline(nom, color=nom_col, linestyle="-", linewidth=1.1, alpha=0.88, zorder=2)

        k_cnt = len(entries)
        xs = list(range(k_cnt))
        box_w = min(0.42, max(0.24, 0.72 / max(1.0, k_cnt * 0.55)))
        total_outliers = 0
        total_oos = 0
        legend_handles: list[Line2D] = []
        tick_labels: list[str] = []
        y_vals_all: list[float] = []
        handler_map: dict[object, HandlerBase] = {}
        box_handler = _JmpBoxLegendHandler()

        for pos, (vid, label, col, arr, uids, _it) in zip(xs, entries):
            y_vals_all.extend(arr.tolist())
            out_mask, _lo_f, _hi_f = _iqr_outlier_mask(arr)
            in_idxs = np.flatnonzero(~out_mask)
            out_idxs = np.flatnonzero(out_mask)
            st = compute_cpk_stats(arr, lsl, usl, dist_type, match_excel_min_cpk=match_min)
            total_outliers += int(out_idxs.size)
            total_oos += st.oos_count

            fc_tint = _hex_with_alpha_tint(col, ax_bg, float(js["box_tint_alpha"]))
            draw_batched_boxplot(
                ax, [arr], [float(pos)], box_w,
                box_fc=fc_tint, box_ec=col, box_alpha=1.0, box_lw=1.15,
                med_color=col, med_lw=1.6, whisker_color=col, whisker_lw=1.0,
                flier_color=col, show_caps=False, show_outliers=False, zorder=3,
            )

            # Record jitter positions per finite index (preserves unit_id mapping 1:1!)
            plotted_x: dict[int, float] = {}
            if show_dots and in_idxs.size:
                chosen = in_idxs if in_idxs.size <= 350 else in_idxs[rng.choice(in_idxs.size, size=350, replace=False)]
                jit = rng.uniform(-box_w * 0.28, box_w * 0.28, size=chosen.size)
                sxs = np.full(chosen.size, float(pos)) + jit
                sys = arr[chosen]
                sc = ax.scatter(sxs, sys, s=16, color=col, alpha=0.55, edgecolors="none", zorder=5)
                self._scatter_artists.append((sc, 0.55))
                for idx_k, xv in zip(chosen.tolist(), sxs.tolist()):
                    plotted_x[idx_k] = xv
                    rec = _CpkPointRecord(
                        vendor_id=vid, vendor_label=label, point_idx=0, point_label=pt_lbl,
                        unit_id=uids[idx_k], value=float(arr[idx_k]), x=float(xv), y=float(arr[idx_k]),
                        lsl=lsl, nom=nom, usl=usl,
                        is_oos=self._is_point_oos(float(arr[idx_k]), lsl, usl, dist_type, match_min),
                        is_outlier=False,
                    )
                    self._points.append(rec)
                    self._unit_points.setdefault((vid, uids[idx_k]), []).append(rec)

            if show_outliers and out_idxs.size:
                jit_o = rng.uniform(-box_w * 0.18, box_w * 0.18, size=out_idxs.size)
                oxs = np.full(out_idxs.size, float(pos)) + jit_o
                oys = arr[out_idxs]
                oln, = ax.plot(
                    oxs, oys, linestyle="None", marker="D", markersize=6.2,
                    markerfacecolor="none", markeredgecolor=out_edge,
                    markeredgewidth=1.35, zorder=7,
                )
                self._outlier_artists.append((oln, 1.0))
                for idx_k, xv in zip(out_idxs.tolist(), oxs.tolist()):
                    plotted_x[idx_k] = xv
                    rec = _CpkPointRecord(
                        vendor_id=vid, vendor_label=label, point_idx=0, point_label=pt_lbl,
                        unit_id=uids[idx_k], value=float(arr[idx_k]), x=float(xv), y=float(arr[idx_k]),
                        lsl=lsl, nom=nom, usl=usl,
                        is_oos=self._is_point_oos(float(arr[idx_k]), lsl, usl, dist_type, match_min),
                        is_outlier=True,
                    )
                    self._points.append(rec)
                    self._unit_points.setdefault((vid, uids[idx_k]), []).append(rec)

            # Fallback mapping for non-plotted subsampled points
            for idx_k in range(arr.size):
                if idx_k not in plotted_x:
                    self._unit_points.setdefault((vid, uids[idx_k]), []).append(_CpkPointRecord(
                        vendor_id=vid, vendor_label=label, point_idx=0, point_label=pt_lbl,
                        unit_id=uids[idx_k], value=float(arr[idx_k]), x=float(pos), y=float(arr[idx_k]),
                        lsl=lsl, nom=nom, usl=usl,
                        is_oos=self._is_point_oos(float(arr[idx_k]), lsl, usl, dist_type, match_min),
                        is_outlier=bool(out_mask[idx_k]),
                    ))

            cpk_s = _fmt_num(st.cpk, 3) if st.cpk is not None else "—"
            mu_s = _fmt_num(st.mean, 4)
            sd_s = _fmt_num(st.std, 4)
            oos_s = f"{st.oos_pct:.1f}%"
            tick_labels.append(f"{label}\nN={st.n}  Cpk={cpk_s}" if k_cnt <= 5 else label)
            leg_txt = (
                f"{label}  (N={st.n}  Cpk={cpk_s})\n"
                f"  μ={mu_s}  σ={sd_s}  OOS={oos_s}  Out={out_idxs.size}"
            )
            h_box = Line2D([0], [0], color=col, lw=1.6, marker="s", markersize=6.0, markerfacecolor=fc_tint, label=leg_txt)
            legend_handles.append(h_box)
            handler_map[h_box] = box_handler

        if show_outliers and total_outliers > 0:
            legend_handles.append(
                Line2D(
                    [0], [0], linestyle="None", marker="D", markersize=6.0,
                    markerfacecolor="none", markeredgecolor=out_edge, markeredgewidth=1.35,
                    label=f"Outlier (1.5×IQR): {total_outliers}",
                )
            )

        for sv in (lsl, nom, usl):
            if sv is not None and math.isfinite(sv):
                y_vals_all.append(float(sv))
        y_lo, y_hi = min(y_vals_all), max(y_vals_all)
        span = max(y_hi - y_lo, 1e-4)
        ax.set_ylim(y_lo - span * 0.14, y_hi + span * 0.16)
        ax.set_xlim(-0.55, max(0.55, k_cnt - 0.45))

        placed_y: list[float] = []
        spec_items = []
        if usl is not None and math.isfinite(usl):
            spec_items.append((usl, f"USL (ref) {usl:g}" if usl_inactive else f"USL {usl:g}", str(js["muted"]) if usl_inactive else lim_col, "bottom"))
        if lsl is not None and math.isfinite(lsl):
            spec_items.append((lsl, f"LSL (ref) {lsl:g}" if lsl_inactive else f"LSL {lsl:g}", str(js["muted"]) if lsl_inactive else lim_col, "top"))
        if nom is not None and math.isfinite(nom):
            spec_items.append((nom, f"Nom {nom:g}", nom_col, "bottom"))
        yl0, yl1 = ax.get_ylim()
        y_span_full = max(yl1 - yl0, 1e-6)
        x_lo_ax, x_hi_ax = ax.get_xlim()
        for val, lbl_s, col_s, va_s in spec_items:
            y_draw = val
            while any(abs(y_draw - py) < 0.07 * y_span_full for py in placed_y):
                y_draw += 0.075 * y_span_full if va_s == "bottom" else -0.075 * y_span_full
            if y_draw < yl0 + 0.06 * y_span_full:
                yl0 = y_draw - 0.09 * y_span_full
            if y_draw > yl1 - 0.06 * y_span_full:
                yl1 = y_draw + 0.09 * y_span_full
            placed_y.append(y_draw)
            ax.annotate(
                lbl_s,
                xy=(x_lo_ax + (x_hi_ax - x_lo_ax) * 0.015, y_draw),
                xytext=(0, 3 if va_s == "bottom" else -3),
                textcoords="offset points",
                color=col_s, fontsize=7.5, fontweight="bold",
                va=va_s, ha="left",
                bbox={"boxstyle": "square,pad=0.08", "facecolor": ax_bg, "edgecolor": "none", "alpha": 0.90},
                zorder=8,
            )
        ax.set_ylim(yl0, yl1)

        ax.set_xticks(xs)
        ax.set_xticklabels(tick_labels, fontsize=8.3 if k_cnt <= 4 else 7.8, fontweight="bold", color=str(js["fg"]))
        ax.set_ylabel("Measurement Value", fontsize=8.5, color=str(js["fg"]))

        top_m, sub_y = self._compute_top_and_subtitle_y(strip_px=21.0)
        leg = ax.legend(
            handles=legend_handles,
            handler_map=handler_map,
            title="Vendor",
            title_fontsize=7.6,
            loc="center left",
            bbox_to_anchor=(1.018, 0.5),
            fontsize=7.5,
            frameon=True,
            facecolor=str(js["leg_bg"]),
            edgecolor=str(js["leg_edge"]),
            labelcolor=str(js["fg"]),
            borderpad=0.45,
            labelspacing=0.52,
        )
        if leg.get_title() is not None:
            leg.get_title().set_fontweight("bold")
            leg.get_title().set_color(str(js["fg"]))
        self.fig.subplots_adjust(left=0.08, right=0.73, top=top_m, bottom=0.14)
        _fit_right_legend(
            self.fig, self.canvas, ax, leg,
            left=0.08, base_right=0.73, top=top_m, bottom=0.14, min_right=0.48,
        )

        spec_parts = [
            f"LSL={lsl:g}" if lsl is not None else "LSL=—",
            f"Nom={nom:g}" if nom is not None else "Nom=—",
            f"USL={usl:g}" if usl is not None else "USL=—",
        ]
        dist_s = f" ({dist_type})" if dist_type else ""
        subtitle = f"Spec: {' | '.join(spec_parts)}{dist_s}   ·   Target Cpk ≥ {target_cpk:.2f}   ·   OOS: {total_oos}"
        pos_s = ax.get_position()
        self.fig.text(
            0.5 * (pos_s.x0 + pos_s.x1), sub_y, subtitle,
            ha="center", va="center", fontsize=8.0, color=str(js["muted"]),
        )

        hdr = f"{grp.dim_no} — {pt_lbl} ({grp.source_sheet} · 1 pt)"
        if show_outliers and total_outliers > 0:
            hdr += f"   [Outliers: {total_outliers}]"
        _draw_jmp_header_strip(ax, hdr, js, self.fig, strip_px=21.0, fontsize=8.8)
        self._finalize_hover_artist(ax, js)
        self.interactor.capture_home()
        if self.highlighted_unit and self.highlighted_unit in self._unit_points:
            self.highlight_unit(self.highlighted_unit[0], self.highlighted_unit[1])
        else:
            self.highlighted_unit = None
            self.highlighted_point = None
            self.canvas.draw_idle()

    def _render_multi_point(self, grp: CpkMultiGroup) -> None:
        opts = self._get_options()
        lang: str = str(opts["lang"])
        theme: str = str(opts["theme"])
        show_dots: bool = bool(opts["show_dots"])
        show_outliers: bool = bool(opts["show_outliers"])
        show_mean: bool = bool(opts["show_mean_line"])
        match_min: bool = bool(opts["match_excel"])
        target_cpk: float = float(opts["target_cpk"])
        vendor_meta = opts["vendor_meta"]

        _configure_jmp_fonts(lang)
        js = _jmp_style(theme)
        self._last_js = js
        is_dark = bool(js["is_dark"])
        self.chart_mode = "group_multi"
        self._reset_interactive_state()
        rng = np.random.default_rng(42)

        lim_col = str(js["lim_col"])
        nom_col = str(js["nom_col"])
        out_edge = str(js["outlier_edge"])
        ax_bg = str(js["ax_bg"])

        pt_order: list[str] = []
        pt_labels: dict[str, str] = {}
        map_by_vid: dict[str, dict[str, FaiSeries]] = {}
        for vid in grp.vendor_ids:
            m: dict[str, FaiSeries] = {}
            for it in grp.points_by_vendor.get(vid, []):
                pk = _pt_norm_key(it)
                if pk not in m:
                    m[pk] = it
                if pk not in pt_labels:
                    pt_order.append(pk)
                    pt_labels[pk] = _pt_short_label(it)
            if m:
                map_by_vid[vid] = m

        if not pt_order or not map_by_vid:
            self.render_empty(lang, theme)
            return

        x_cats = [pt_labels[pk] for pk in pt_order]
        n_pts = len(pt_order)
        xs = np.arange(n_pts, dtype=float)
        active_vids = list(map_by_vid.keys())
        k_cnt = len(active_vids)
        if k_cnt == 1:
            offsets = np.array([0.0])
            box_w = 0.44
        else:
            group_span = min(0.80, 0.22 * k_cnt + 0.16)
            slot_w = group_span / k_cnt
            offsets = np.linspace(-group_span * 0.5 + slot_w * 0.5, group_span * 0.5 - slot_w * 0.5, k_cnt)
            box_w = slot_w * 0.82

        self.fig.clear()
        self.fig.patch.set_facecolor(str(js["fig_bg"]))
        ax = self.fig.add_subplot(111)
        _style_jmp_axes(ax, js, y_grid=True)

        # Authentic JMP vertical group dividers between contiguous numeric X-prefix groups (e.g. 1_P* | 2_P* | 3_P*)
        for div_x in _detect_x_group_boundaries(x_cats):
            ax.axvline(div_x, color=str(js["group_sep"]), linestyle="--", linewidth=0.8, alpha=0.92, zorder=1)

        usl_pts = np.full(n_pts, np.nan, dtype=float)
        lsl_pts = np.full(n_pts, np.nan, dtype=float)
        nom_pts = np.full(n_pts, np.nan, dtype=float)
        consensus_specs: list[tuple[float | None, float | None, float | None, str]] = []
        dist_types_seen: set[str] = set()
        for i, pk in enumerate(pt_order):
            refs = [map_by_vid[v][pk] for v in active_vids if pk in map_by_vid[v]]
            if not refs:
                consensus_specs.append((None, None, None, ""))
                continue
            ref_lsl = next((r.lsl for r in refs if r.lsl is not None and math.isfinite(r.lsl)), None)
            ref_usl = next((r.usl for r in refs if r.usl is not None and math.isfinite(r.usl)), None)
            ref_nom = next((r.nominal for r in refs if r.nominal is not None and math.isfinite(r.nominal)), None)
            dt = next((r.dist_type for r in refs if r.dist_type), "")
            consensus_specs.append((ref_lsl, ref_nom, ref_usl, dt))
            if dt:
                dist_types_seen.add(dt)
            if ref_usl is not None and not _is_single_sided_inactive(dt, "usl", match_min):
                usl_pts[i] = ref_usl
            if ref_lsl is not None and not _is_single_sided_inactive(dt, "lsl", match_min):
                lsl_pts[i] = ref_lsl
            if ref_nom is not None:
                nom_pts[i] = ref_nom

        both_fin = np.isfinite(usl_pts) & np.isfinite(lsl_pts)
        if both_fin.any():
            ax.fill_between(
                xs, lsl_pts, usl_pts, where=both_fin, step="mid",
                facecolor=str(js["band_fc"]), alpha=float(js["band_alpha"]), zorder=0,
            )
        if np.isfinite(usl_pts).any():
            ax.step(xs, usl_pts, where="mid", color=lim_col, linestyle="--", linewidth=1.1, zorder=2)
        if np.isfinite(lsl_pts).any():
            ax.step(xs, lsl_pts, where="mid", color=lim_col, linestyle="--", linewidth=1.1, zorder=2)
        if np.isfinite(nom_pts).any():
            ax.step(xs, nom_pts, where="mid", color=nom_col, linestyle="-.", linewidth=1.05, alpha=0.85, zorder=2)

        y_vals_all: list[float] = []
        for arr_sp in (usl_pts, lsl_pts, nom_pts):
            y_vals_all.extend(arr_sp[np.isfinite(arr_sp)].tolist())

        total_out_all = 0
        total_oos_all = 0
        legend_handles: list[Line2D] = []
        handler_map: dict[object, HandlerBase] = {}
        box_handler = _JmpBoxLegendHandler()

        for v_pos, vid in enumerate(active_vids):
            side_map = map_by_vid[vid]
            slot_idx, v_name = vendor_meta(vid)
            col = _vendor_color(slot_idx, is_dark)
            off = float(offsets[v_pos])
            short_lbl = _short_vendor_label(vid, v_name, max_name_len=14)

            bx_groups: list[np.ndarray] = []
            bx_pos: list[float] = []
            mean_xs: list[float] = []
            mean_ys: list[float] = []
            in_xs: list[np.ndarray] = []
            in_ys: list[np.ndarray] = []
            out_xs: list[np.ndarray] = []
            out_ys: list[np.ndarray] = []
            n_out = 0
            n_oos = 0
            cpks_v: list[float] = []
            n_sizes: list[int] = []

            for i, pk in enumerate(pt_order):
                it = side_map.get(pk)
                if it is None:
                    continue
                fin_mask = np.isfinite(it.samples)
                fin_idxs = np.flatnonzero(fin_mask)
                arr = it.samples[fin_mask]
                if arr.size == 0:
                    continue
                uids = [it.unit_ids[k] if k < len(it.unit_ids) else f"Row {k + 1}" for k in fin_idxs]
                n_sizes.append(int(arr.size))
                px = float(i) + off
                y_vals_all.extend(arr.tolist())
                bx_groups.append(arr)
                bx_pos.append(px)
                mean_xs.append(px)
                mean_ys.append(float(np.mean(arr)))
                c_lsl, c_nom, c_usl, c_dt = consensus_specs[i]
                st = compute_cpk_stats(arr, c_lsl, c_usl, c_dt, match_excel_min_cpk=match_min)
                n_oos += st.oos_count
                if st.cpk is not None and math.isfinite(st.cpk):
                    cpks_v.append(st.cpk)

                out_mask, _lo_f, _hi_f = _iqr_outlier_mask(arr)
                in_idxs = np.flatnonzero(~out_mask)
                out_idxs = np.flatnonzero(out_mask)
                plotted_x: dict[int, float] = {}
                if show_dots and in_idxs.size:
                    chosen = in_idxs if in_idxs.size <= 140 else in_idxs[rng.choice(in_idxs.size, size=140, replace=False)]
                    sxs = np.full(chosen.size, px) + rng.uniform(-box_w * 0.28, box_w * 0.28, size=chosen.size)
                    sys = arr[chosen]
                    in_xs.append(sxs)
                    in_ys.append(sys)
                    for idx_k, xv in zip(chosen.tolist(), sxs.tolist()):
                        plotted_x[idx_k] = xv
                        rec = _CpkPointRecord(
                            vendor_id=vid, vendor_label=short_lbl, point_idx=i, point_label=x_cats[i],
                            unit_id=uids[idx_k], value=float(arr[idx_k]), x=float(xv), y=float(arr[idx_k]),
                            lsl=c_lsl, nom=c_nom, usl=c_usl,
                            is_oos=self._is_point_oos(float(arr[idx_k]), c_lsl, c_usl, c_dt, match_min),
                            is_outlier=False,
                        )
                        self._points.append(rec)
                        self._unit_points.setdefault((vid, uids[idx_k]), []).append(rec)
                if out_idxs.size:
                    n_out += int(out_idxs.size)
                    if show_outliers:
                        oxs = np.full(out_idxs.size, px) + rng.uniform(-box_w * 0.16, box_w * 0.16, size=out_idxs.size)
                        oys = arr[out_idxs]
                        out_xs.append(oxs)
                        out_ys.append(oys)
                        for idx_k, xv in zip(out_idxs.tolist(), oxs.tolist()):
                            plotted_x[idx_k] = xv
                            rec = _CpkPointRecord(
                                vendor_id=vid, vendor_label=short_lbl, point_idx=i, point_label=x_cats[i],
                                unit_id=uids[idx_k], value=float(arr[idx_k]), x=float(xv), y=float(arr[idx_k]),
                                lsl=c_lsl, nom=c_nom, usl=c_usl,
                                is_oos=self._is_point_oos(float(arr[idx_k]), c_lsl, c_usl, c_dt, match_min),
                                is_outlier=True,
                            )
                            self._points.append(rec)
                            self._unit_points.setdefault((vid, uids[idx_k]), []).append(rec)
                # Ensure unit trajectory spans ALL points even if this dot was subsampled out
                for idx_k in range(arr.size):
                    if idx_k not in plotted_x:
                        self._unit_points.setdefault((vid, uids[idx_k]), []).append(_CpkPointRecord(
                            vendor_id=vid, vendor_label=short_lbl, point_idx=i, point_label=x_cats[i],
                            unit_id=uids[idx_k], value=float(arr[idx_k]), x=float(px), y=float(arr[idx_k]),
                            lsl=c_lsl, nom=c_nom, usl=c_usl,
                            is_oos=self._is_point_oos(float(arr[idx_k]), c_lsl, c_usl, c_dt, match_min),
                            is_outlier=bool(out_mask[idx_k]),
                        ))

            fc_tint = _hex_with_alpha_tint(col, ax_bg, float(js["box_tint_alpha"]))
            if bx_groups:
                draw_batched_boxplot(
                    ax, bx_groups, bx_pos, box_w,
                    box_fc=fc_tint, box_ec=col, box_alpha=1.0, box_lw=0.85,
                    med_color=col, med_lw=1.1, whisker_color=col, whisker_lw=0.75,
                    flier_color=col, show_caps=False, show_outliers=False, zorder=3,
                )
            if show_dots and in_xs:
                sc = ax.scatter(
                    np.concatenate(in_xs), np.concatenate(in_ys),
                    s=9, color=col, alpha=0.45, edgecolors="none", zorder=4,
                )
                self._scatter_artists.append((sc, 0.45))
            if show_mean and mean_xs:
                ax.plot(mean_xs, mean_ys, color=col, linewidth=1.35, alpha=0.92, zorder=5)
            if show_outliers and out_xs:
                oln, = ax.plot(
                    np.concatenate(out_xs), np.concatenate(out_ys),
                    linestyle="None", marker="D", markersize=4.8,
                    markerfacecolor="none", markeredgecolor=out_edge,
                    markeredgewidth=1.15, zorder=7,
                )
                self._outlier_artists.append((oln, 1.0))

            total_out_all += n_out
            total_oos_all += n_oos
            n_lbl = (
                f"N={n_sizes[0]}"
                if n_sizes and len(set(n_sizes)) == 1
                else (f"N={min(n_sizes)}..{max(n_sizes)}" if n_sizes else "N=0")
            )
            cpk_summary = f"Cpk min={min(cpks_v):.2f} / avg={np.mean(cpks_v):.2f}" if cpks_v else "Cpk=—"
            leg_lbl = f"{short_lbl}\n  {n_lbl} · {cpk_summary}\n  OOS={n_oos} · Out={n_out}"
            h_box = Line2D([0], [0], color=col, lw=1.6, marker="s", markersize=5.8, markerfacecolor=fc_tint, label=leg_lbl)
            legend_handles.append(h_box)
            handler_map[h_box] = box_handler

        if show_outliers and total_out_all > 0:
            legend_handles.append(
                Line2D(
                    [0], [0], linestyle="None", marker="D", markersize=5.4,
                    markerfacecolor="none", markeredgecolor=out_edge, markeredgewidth=1.2,
                    label=f"Outlier (1.5×IQR): {total_out_all}",
                )
            )

        if y_vals_all:
            ylo, yhi = min(y_vals_all), max(y_vals_all)
            sp = max(yhi - ylo, 1e-4)
            ax.set_ylim(ylo - sp * 0.14, yhi + sp * 0.16)
        ax.set_xlim(-0.6, max(0.6, n_pts - 0.4))

        rot = 40 if n_pts > 8 else 0
        ha = "right" if rot else "center"
        ax.set_xticks(xs)
        ax.set_xticklabels(
            x_cats, rotation=rot, ha=ha, rotation_mode="anchor",
            fontsize=7.6 if n_pts > 12 else 8.2, color=str(js["fg"]),
        )
        ax.set_ylabel("Measurement Value", fontsize=8.5, color=str(js["fg"]))

        top_m, sub_y = self._compute_top_and_subtitle_y(strip_px=21.0)
        bottom_m = 0.17 if rot else 0.11
        self.fig.subplots_adjust(left=0.075, right=0.75, top=top_m, bottom=bottom_m)
        leg = ax.legend(
            handles=legend_handles,
            handler_map=handler_map,
            title="Vendor",
            title_fontsize=7.6,
            loc="center left",
            bbox_to_anchor=(1.015, 0.5),
            fontsize=7.3,
            frameon=True,
            facecolor=str(js["leg_bg"]),
            edgecolor=str(js["leg_edge"]),
            labelcolor=str(js["fg"]),
            borderpad=0.45,
            labelspacing=0.50,
        )
        if leg.get_title() is not None:
            leg.get_title().set_fontweight("bold")
            leg.get_title().set_color(str(js["fg"]))
        _fit_right_legend(
            self.fig, self.canvas, ax, leg,
            left=0.075, base_right=0.75, top=top_m, bottom=bottom_m, min_right=0.48,
        )
        pos_after = ax.get_position()
        place_non_overlapping_spec_labels(
            ax, x_cats, usl_pts, lsl_pts,
            fig_w_in=float(self.fig.get_figwidth()),
            fig_h_in=float(self.fig.get_figheight()),
            n_rows_grid=1, n_cols_grid=1, spec_fs=7.2,
            lim_col=lim_col, ax_bg=ax_bg, allow_ylim_expand=True,
            panel_w_frac=float(pos_after.width),
            panel_h_frac=float(pos_after.height),
        )

        lsl_s = f"{np.nanmin(lsl_pts):g}" if np.isfinite(lsl_pts).any() else "—"
        if np.isfinite(lsl_pts).any() and np.nanmin(lsl_pts) != np.nanmax(lsl_pts):
            lsl_s = f"{np.nanmin(lsl_pts):g}..{np.nanmax(lsl_pts):g}"
        nom_s = f"{np.nanmin(nom_pts):g}" if np.isfinite(nom_pts).any() else "—"
        usl_s = f"{np.nanmin(usl_pts):g}" if np.isfinite(usl_pts).any() else "—"
        if np.isfinite(usl_pts).any() and np.nanmin(usl_pts) != np.nanmax(usl_pts):
            usl_s = f"{np.nanmin(usl_pts):g}..{np.nanmax(usl_pts):g}"
        dt_s = f" ({'/'.join(sorted(dist_types_seen))})" if dist_types_seen else ""
        subtitle = (
            f"Spec: LSL={lsl_s} | Nom={nom_s} | USL={usl_s}{dt_s}   ·   "
            f"Target Cpk ≥ {target_cpk:.2f}   ·   OOS: {total_oos_all}"
        )
        self.fig.text(
            0.5 * (pos_after.x0 + pos_after.x1), sub_y, subtitle,
            ha="center", va="center", fontsize=8.0, color=str(js["muted"]),
        )

        hdr = f"{grp.dim_no} ({grp.source_sheet} · {n_pts} pts · {k_cnt} vendor{'s' if k_cnt != 1 else ''})"
        if show_outliers and total_out_all > 0:
            hdr += f"   [Outliers: {total_out_all}]"
        _draw_jmp_header_strip(ax, hdr, js, self.fig, strip_px=21.0, fontsize=8.8)
        self._finalize_hover_artist(ax, js)
        self.interactor.capture_home()
        if self.highlighted_unit and self.highlighted_unit in self._unit_points:
            self.highlight_unit(self.highlighted_unit[0], self.highlighted_unit[1])
        else:
            self.highlighted_unit = None
            self.highlighted_point = None
            self.canvas.draw_idle()


# ── Main Dual-Tab Window ──────────────────────────────────────────────────────

class CpkFaAnalysisWindow(QMainWindow):
    """Dual-tab window: Multi-Vendor CPK Comparison (no bottom table) & Batch FA Units Split-Pane Analyzer."""

    def __init__(self, language: str | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._lang = language or get_current_language() or DEFAULT_LANGUAGE
        self._theme = get_current_theme()

        # Tab 1: Dynamic Multi-Vendor CPK state
        self._vendors: list[dict[str, object]] = []
        self._groups: list[CpkMultiGroup] = []
        self._visible_groups: list[CpkMultiGroup] = []
        self._checked_group_ids: set[str] = set()
        self._group_type_filter: str = "all"  # "all" | "single" | "multi"
        self._active_group: CpkMultiGroup | None = None
        self._manual_mapping: dict[str, str] = {}
        self._cpk_issues: list[HealthIssue] = []
        self._cpk_sheets: dict[str, _CpkChartSheet] = {}
        self._cpk_sheet_order: list[str] = []
        self._empty_cpk_sheet: _CpkChartSheet | None = None
        self._preview_sheet_key: str = "__preview__"

        # Tab 2: Batch FA Units Split-Pane state
        self._fa_batch: FaBatchData | None = None
        self._fa_file_paths: list[str] = []
        self._fa_panes: list[_FaUnitPane] = []
        self._fa_spec_overrides: dict[str, tuple[str, str, str]] = {}
        self._fa_last_synced_specs: dict[str, tuple[str, str, str]] = {}
        self._fa_custom_cols: list[str] | None = None

        self.setMinimumSize(980, 660)
        fit_window_to_screen(self, 1380, 880)

        self._build_ui()
        disable_wheel_on_combos(self)
        get_theme_bus().themeChanged.connect(self._on_theme_changed)
        get_language_bus().languageChanged.connect(self._on_language_changed)
        self._apply_language()
        self._apply_theme_styles()

    # Backward-compatible accessors targeting the currently active CPK sheet tab
    def _active_cpk_sheet(self) -> _CpkChartSheet:
        if hasattr(self, "cpk_sheet_tabs") and self.cpk_sheet_tabs.count() > 0:
            w = self.cpk_sheet_tabs.currentWidget()
            if isinstance(w, _CpkChartSheet):
                return w
        if self._empty_cpk_sheet is None:
            self._empty_cpk_sheet = _CpkChartSheet(self._cpk_sheet_options, self)
        return self._empty_cpk_sheet

    @property
    def cpk_fig(self) -> Figure:
        return self._active_cpk_sheet().fig

    @property
    def cpk_canvas(self) -> FigureCanvasQTAgg:
        return self._active_cpk_sheet().canvas

    @property
    def _cpk_interactor(self) -> _JmpAxisInteractor:
        return self._active_cpk_sheet().interactor

    @property
    def _cpk_chart_mode(self) -> str:
        return self._active_cpk_sheet().chart_mode

    def _cpk_vendor_meta(self, vendor_id: str) -> tuple[int, str]:
        slot_idx = self._vendor_slot_index(vendor_id)
        entry = self._find_vendor(vendor_id)
        v_name = entry["ds"].name if (entry and isinstance(entry["ds"], CpkDataset)) else f"Vendor {vendor_id}"
        return slot_idx, v_name

    def _cpk_sheet_options(self) -> dict[str, object]:
        return {
            "lang": self._lang,
            "theme": self._theme,
            "show_dots": self.chk_cpk_dots.isChecked(),
            "show_outliers": self.chk_cpk_outliers.isChecked(),
            "show_mean_line": self.chk_cpk_mean_line.isChecked(),
            "match_excel": self.chk_match_excel.isChecked(),
            "target_cpk": float(self.spin_cpk_target.value()),
            "vendor_meta": self._cpk_vendor_meta,
        }

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            if self.tabs.currentIndex() == 0:
                self._active_cpk_sheet().clear_highlight()
            else:
                for p in self._fa_panes:
                    p.clear_highlight()
            event.accept()
            return
        super().keyPressEvent(event)

    def _t(self, key: str, **kwargs) -> str:
        return tr(key, self._lang, **kwargs)

    @staticmethod
    def _fit_fixed_button(btn: QPushButton, pad_px: int = 24) -> None:
        btn.ensurePolished()
        text_w = btn.fontMetrics().horizontalAdvance(btn.text()) + pad_px
        btn.setMinimumWidth(max(btn.sizeHint().width(), text_w))

    # ── UI Construction ─────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        self.tabs = QTabWidget()
        self.tab_cpk = self._build_cpk_tab()
        self.tab_fa = self._build_fa_tab()
        self.tabs.addTab(self.tab_cpk, "")
        self.tabs.addTab(self.tab_fa, "")
        root.addWidget(self.tabs, 1)

        self.status_lbl = QLabel()
        self.status_lbl.setWordWrap(True)
        root.addWidget(self.status_lbl)

    def _build_cpk_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # Row 1 — Dynamic Multi-Vendor Cards Strip + '+ Add Vendor'
        vendor_bar = QHBoxLayout()
        vendor_bar.setSpacing(8)

        self._vendor_scroll = QScrollArea()
        self._vendor_scroll.setWidgetResizable(True)
        self._vendor_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._vendor_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._vendor_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._vendor_scroll.setFixedHeight(74)

        self._vendor_host = QWidget()
        self._vendor_cards_lay = QHBoxLayout(self._vendor_host)
        self._vendor_cards_lay.setContentsMargins(0, 2, 0, 2)
        self._vendor_cards_lay.setSpacing(8)
        self._vendor_scroll.setWidget(self._vendor_host)
        vendor_bar.addWidget(self._vendor_scroll, 1)

        self.btn_add_vendor = QPushButton()
        self.btn_add_vendor.setFixedHeight(52)
        self.btn_add_vendor.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_add_vendor.clicked.connect(self.add_vendor)
        vendor_bar.addWidget(self.btn_add_vendor)
        lay.addLayout(vendor_bar)

        # Initially create Vendor A and Vendor B
        self.add_vendor()
        self.add_vendor()

        # Row 2 — Compact Discovered FAI / SPC Selector
        sel_card = QFrame()
        sel_card.setObjectName("chartCard")
        sel_lay = QVBoxLayout(sel_card)
        sel_lay.setContentsMargins(8, 5, 8, 5)
        sel_lay.setSpacing(4)

        sel_hdr = QHBoxLayout()
        sel_hdr.setSpacing(6)
        self.lbl_sel_title = QLabel()
        self.lbl_sel_title.setStyleSheet("font-weight: 700; font-size: 9pt;")
        self.lbl_sel_count = QLabel("(0/0)")
        self.lbl_sel_count.setObjectName("subtleHint")

        self.ed_sel_search = QLineEdit()
        self.ed_sel_search.setClearButtonEnabled(True)
        self.ed_sel_search.setMaximumWidth(220)
        self.ed_sel_search.textChanged.connect(self._populate_group_table)

        self.btn_grp_all = QPushButton()
        self.btn_grp_single = QPushButton()
        self.btn_grp_multi = QPushButton()
        for b, mode in ((self.btn_grp_all, "all"), (self.btn_grp_single, "single"), (self.btn_grp_multi, "multi")):
            b.setCheckable(True)
            b.setFixedHeight(25)
            b.clicked.connect(lambda _c, m=mode: self._set_group_type_filter(m))
        self.btn_grp_all.setChecked(True)

        self.btn_sel_check_all = QPushButton()
        self.btn_sel_check_all.setFixedHeight(25)
        self.btn_sel_check_all.clicked.connect(lambda: self._set_visible_groups_checked(True))
        self.btn_sel_check_none = QPushButton()
        self.btn_sel_check_none.setFixedHeight(25)
        self.btn_sel_check_none.clicked.connect(lambda: self._set_visible_groups_checked(False))

        self.btn_compare = QPushButton()
        self.btn_compare.setObjectName("primaryButton")
        self.btn_compare.setFixedHeight(27)
        self.btn_compare.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_compare.clicked.connect(self.run_comparison)

        sel_hdr.addWidget(self.lbl_sel_title)
        sel_hdr.addWidget(self.lbl_sel_count)
        sel_hdr.addSpacing(4)
        sel_hdr.addWidget(self.ed_sel_search, 1)
        sel_hdr.addWidget(self.btn_grp_all)
        sel_hdr.addWidget(self.btn_grp_single)
        sel_hdr.addWidget(self.btn_grp_multi)
        sel_hdr.addSpacing(4)
        sel_hdr.addWidget(self.btn_sel_check_all)
        sel_hdr.addWidget(self.btn_sel_check_none)
        sel_hdr.addSpacing(6)
        sel_hdr.addWidget(self.btn_compare)
        sel_lay.addLayout(sel_hdr)

        self.group_table = QTableWidget()
        self.group_table.setColumnCount(4)
        self.group_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.group_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.group_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.group_table.setAlternatingRowColors(True)
        self.group_table.verticalHeader().setVisible(False)
        self.group_table.verticalHeader().setDefaultSectionSize(23)
        self.group_table.setMinimumHeight(76)
        self.group_table.setMaximumHeight(118)
        self.group_table.horizontalHeader().setStretchLastSection(True)
        self.group_table.itemChanged.connect(self._on_group_item_changed)
        self.group_table.itemSelectionChanged.connect(self._on_group_row_selected)
        sel_lay.addWidget(self.group_table)
        lay.addWidget(sel_card)

        # Row 3 — Compact Controls Bar (uniform right-aligned action buttons)
        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)
        self.lbl_cpk_target = QLabel()
        self.spin_cpk_target = QDoubleSpinBox()
        self.spin_cpk_target.setRange(0.10, 5.00)
        self.spin_cpk_target.setSingleStep(0.05)
        self.spin_cpk_target.setDecimals(2)
        self.spin_cpk_target.setValue(1.33)
        self.spin_cpk_target.setFixedWidth(64)
        self.spin_cpk_target.valueChanged.connect(lambda _v: self._redraw_current_cpk_chart())

        self.chk_match_excel = QCheckBox()
        self.chk_match_excel.toggled.connect(lambda _c: self._redraw_current_cpk_chart())

        self.help_formula = HelpBadge("CPK Formula", "", self)

        self.btn_manual_map = QPushButton()
        self.btn_manual_map.setFixedHeight(26)
        self.btn_manual_map.clicked.connect(self._open_manual_mapping)

        self.btn_cpk_health = QPushButton()
        self.btn_cpk_health.setFixedHeight(26)
        self.btn_cpk_health.clicked.connect(self._open_cpk_health_log)

        self.btn_cpk_export = QPushButton()
        self.btn_cpk_export.setFixedHeight(26)
        self.btn_cpk_export.clicked.connect(self._export_cpk)

        self.btn_cpk_reset_axes = QPushButton()
        self.btn_cpk_reset_axes.setFixedHeight(26)
        self.btn_cpk_reset_axes.clicked.connect(lambda: self._cpk_interactor.reset())

        self.btn_cpk_save_png = QPushButton()
        self.btn_cpk_save_png.setFixedHeight(26)
        self._cpk_export_menu = QMenu(self)
        self._act_exp_cur_png = QAction(self)
        self._act_exp_cur_png.triggered.connect(self._save_cpk_png)
        self._act_exp_all_png_dir = QAction(self)
        self._act_exp_all_png_dir.triggered.connect(self._export_cpk_all_png_dir)
        self._act_exp_all_pdf = QAction(self)
        self._act_exp_all_pdf.triggered.connect(self._export_cpk_all_pdf)
        self._cpk_export_menu.addAction(self._act_exp_cur_png)
        self._cpk_export_menu.addSeparator()
        self._cpk_export_menu.addAction(self._act_exp_all_png_dir)
        self._cpk_export_menu.addAction(self._act_exp_all_pdf)
        self.btn_cpk_save_png.setMenu(self._cpk_export_menu)

        ctrl.addWidget(self.lbl_cpk_target)
        ctrl.addWidget(self.spin_cpk_target)
        ctrl.addWidget(self.chk_match_excel)
        ctrl.addWidget(self.help_formula)
        ctrl.addStretch(1)
        ctrl.addWidget(self.btn_manual_map)
        ctrl.addWidget(self.btn_cpk_health)
        ctrl.addWidget(self.btn_cpk_export)
        lay.addLayout(ctrl)

        # Row 4 — Multi-SPC/FAI Switchable Sheet Tabs with Full-Canvas JMP Charts
        chart_card = QFrame()
        chart_card.setObjectName("chartCard")
        cc_lay = QVBoxLayout(chart_card)
        cc_lay.setContentsMargins(6, 4, 6, 4)
        cc_lay.setSpacing(2)

        chart_bar = QHBoxLayout()
        chart_bar.setSpacing(8)
        self.chk_cpk_dots = QCheckBox()
        self.chk_cpk_dots.setChecked(True)
        self.chk_cpk_dots.toggled.connect(lambda _c: self._redraw_current_cpk_chart())
        self.chk_cpk_outliers = QCheckBox()
        self.chk_cpk_outliers.setChecked(True)
        self.chk_cpk_outliers.toggled.connect(lambda _c: self._redraw_current_cpk_chart())
        self.chk_cpk_mean_line = QCheckBox()
        self.chk_cpk_mean_line.setChecked(True)
        self.chk_cpk_mean_line.toggled.connect(lambda _c: self._redraw_current_cpk_chart())
        self.lbl_cpk_axis_hint = QLabel()
        self.lbl_cpk_axis_hint.setObjectName("subtleHint")
        self.lbl_cpk_axis_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        chart_bar.addWidget(self.chk_cpk_dots)
        chart_bar.addWidget(self.chk_cpk_outliers)
        chart_bar.addWidget(self.chk_cpk_mean_line)
        chart_bar.addWidget(self.lbl_cpk_axis_hint, 1)
        chart_bar.addSpacing(4)
        chart_bar.addWidget(self.btn_cpk_reset_axes)
        chart_bar.addWidget(self.btn_cpk_save_png)
        cc_lay.addLayout(chart_bar)

        self.cpk_sheet_tabs = QTabWidget()
        self.cpk_sheet_tabs.setTabPosition(QTabWidget.TabPosition.South)
        self.cpk_sheet_tabs.setDocumentMode(True)
        self.cpk_sheet_tabs.setUsesScrollButtons(True)
        self.cpk_sheet_tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.cpk_sheet_tabs.currentChanged.connect(self._on_cpk_sheet_tab_changed)
        cc_lay.addWidget(self.cpk_sheet_tabs, 1)
        lay.addWidget(chart_card, 1)

        self._render_cpk_empty_chart()
        return page

    def _build_fa_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # Row 1: Clean batch raw file drop zone (multi-file + incremental append!)
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        self.fa_drop_zone = _DropZoneCard()
        self.fa_drop_zone.setMinimumHeight(46)
        self.fa_drop_zone.filesDropped.connect(lambda ps: self.load_fa_paths(ps, append=True))
        self.fa_drop_zone.clicked.connect(self._browse_fa_files)
        fz = QVBoxLayout(self.fa_drop_zone)
        fz.setContentsMargins(14, 5, 14, 5)
        fz.setSpacing(1)
        self.lbl_fa_drop_title = QLabel()
        self.lbl_fa_drop_title.setStyleSheet("font-size: 9.5pt; font-weight: 700; border: none; background: transparent;")
        self.lbl_fa_info = _ElidedLabel()
        self.lbl_fa_info.setObjectName("subtleHint")
        self.lbl_fa_info.setStyleSheet("border: none; background: transparent;")
        fz.addWidget(self.lbl_fa_drop_title)
        fz.addWidget(self.lbl_fa_info)
        top_row.addWidget(self.fa_drop_zone, 1)

        self.btn_fa_clear = QPushButton()
        self.btn_fa_clear.setFixedHeight(34)
        self.btn_fa_clear.clicked.connect(self.clear_fa_files)
        self.btn_fa_clear.setVisible(False)
        top_row.addWidget(self.btn_fa_clear)
        lay.addLayout(top_row)

        # Row 2: Tidy 2-row controls bar (keeps width comfortable <980px in EN/ZH/VI!)
        ctrl_card = QFrame()
        ctrl_card.setObjectName("chartCard")
        ctrl_v = QVBoxLayout(ctrl_card)
        ctrl_v.setContentsMargins(8, 5, 8, 5)
        ctrl_v.setSpacing(4)

        ctrl_top = QHBoxLayout()
        ctrl_top.setSpacing(5)
        self.lbl_fa_metric = QLabel()
        self.lbl_fa_metric.setStyleSheet("font-weight: 600;")
        self.cmb_fa_metric = QComboBox()
        self.cmb_fa_metric.setMinimumHeight(26)
        self.cmb_fa_metric.setMinimumWidth(140)
        self.cmb_fa_metric.setMaximumWidth(250)
        self.cmb_fa_metric.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_fa_metric.currentIndexChanged.connect(self._on_fa_metric_changed)

        self.ed_fa_metric_filter = QLineEdit()
        self.ed_fa_metric_filter.setClearButtonEnabled(True)
        self.ed_fa_metric_filter.setMinimumWidth(95)
        self.ed_fa_metric_filter.setMaximumWidth(150)
        self.ed_fa_metric_filter.textChanged.connect(self._on_fa_metric_filter_changed)

        self.btn_fa_cols = QPushButton()
        self.btn_fa_cols.setFixedHeight(26)
        self.btn_fa_cols.clicked.connect(self._open_fa_col_picker)

        self.lbl_fa_lsl = QLabel("LSL:")
        self.ed_fa_lsl = QLineEdit()
        self.ed_fa_lsl.setFixedWidth(84)
        self.ed_fa_lsl.setPlaceholderText("auto")
        self.lbl_fa_nom = QLabel("Nom:")
        self.ed_fa_nom = QLineEdit()
        self.ed_fa_nom.setFixedWidth(64)
        self.ed_fa_nom.setPlaceholderText("auto")
        self.lbl_fa_usl = QLabel("USL:")
        self.ed_fa_usl = QLineEdit()
        self.ed_fa_usl.setFixedWidth(84)
        self.ed_fa_usl.setPlaceholderText("auto")
        for ed in (self.ed_fa_lsl, self.ed_fa_nom, self.ed_fa_usl):
            ed.editingFinished.connect(self._on_fa_spec_edited)

        self.lbl_fa_spec_badge = QLabel("")
        self.lbl_fa_spec_badge.setObjectName("subtleHint")
        self.lbl_fa_spec_badge.setStyleSheet("font-size: 8pt;")

        ctrl_top.addWidget(self.lbl_fa_metric)
        ctrl_top.addWidget(self.cmb_fa_metric)
        ctrl_top.addWidget(self.ed_fa_metric_filter)
        ctrl_top.addWidget(self.btn_fa_cols)
        ctrl_top.addSpacing(8)
        ctrl_top.addWidget(self.lbl_fa_lsl)
        ctrl_top.addWidget(self.ed_fa_lsl)
        ctrl_top.addWidget(self.lbl_fa_nom)
        ctrl_top.addWidget(self.ed_fa_nom)
        ctrl_top.addWidget(self.lbl_fa_usl)
        ctrl_top.addWidget(self.ed_fa_usl)
        ctrl_top.addWidget(self.lbl_fa_spec_badge)
        ctrl_top.addStretch(1)
        ctrl_v.addLayout(ctrl_top)

        ctrl_bot = QHBoxLayout()
        ctrl_bot.setSpacing(6)
        self.btn_fa_add_unit = QPushButton()
        self.btn_fa_add_unit.setObjectName("primaryButton")
        self.btn_fa_add_unit.setFixedHeight(26)
        self.btn_fa_add_unit.clicked.connect(lambda: self.add_fa_unit_pane())

        self.btn_fa_health = QPushButton()
        self.btn_fa_health.setFixedHeight(26)
        self.btn_fa_health.clicked.connect(self._open_fa_health_log)
        self.btn_fa_health.setVisible(False)

        self.btn_fa_reset_axes = QPushButton()
        self.btn_fa_reset_axes.setFixedHeight(26)
        self.btn_fa_reset_axes.clicked.connect(self._reset_all_fa_axes)

        self.btn_fa_export_csv = QPushButton()
        self.btn_fa_export_csv.setFixedHeight(26)
        self.btn_fa_export_csv.clicked.connect(self._export_fa_csv)

        self.btn_fa_save_png = QPushButton()
        self.btn_fa_save_png.setFixedHeight(26)
        self.btn_fa_save_png.clicked.connect(self._save_fa_png)

        ctrl_bot.addWidget(self.btn_fa_add_unit)
        ctrl_bot.addStretch(1)
        ctrl_bot.addWidget(self.btn_fa_health)
        ctrl_bot.addWidget(self.btn_fa_reset_axes)
        ctrl_bot.addWidget(self.btn_fa_export_csv)
        ctrl_bot.addWidget(self.btn_fa_save_png)
        ctrl_v.addLayout(ctrl_bot)
        lay.addWidget(ctrl_card)

        # Row 3: Dynamic 1 / 2 / 3+ Split-Pane Grid
        self._fa_panes_host = QWidget()
        self._fa_grid = QGridLayout(self._fa_panes_host)
        self._fa_grid.setContentsMargins(0, 0, 0, 0)
        self._fa_grid.setSpacing(8)
        lay.addWidget(self._fa_panes_host, 1)

        # Tiny subtle interactive hint line
        self.lbl_fa_axis_hint = QLabel()
        self.lbl_fa_axis_hint.setObjectName("subtleHint")
        self.lbl_fa_axis_hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.lbl_fa_axis_hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.lbl_fa_axis_hint)

        # Start with 1 full-width FA Unit pane
        self.add_fa_unit_pane()
        return page

    # ── Theme & Language Sync ───────────────────────────────────────────────
    def _apply_theme_styles(self) -> None:
        is_dark = self._theme == "dark"
        for i, v in enumerate(self._vendors):
            card: _DropZoneCard = v["card"]  # type: ignore[assignment]
            card.set_accent_color(_vendor_color(i, is_dark))
        self.fa_drop_zone._refresh_style()
        chip_qss = (
            "QPushButton { padding: 2px 10px; border-radius: 4px; }"
            f"QPushButton:checked {{ background-color: {'#2563eb' if is_dark else '#1e56a0'}; color: #ffffff; font-weight: 700; }}"
        )
        for b in (self.btn_grp_all, self.btn_grp_single, self.btn_grp_multi):
            b.setStyleSheet(chip_qss)

    def _on_theme_changed(self, theme: str) -> None:
        self._theme = str(theme).lower()
        self._apply_theme_styles()
        self._populate_group_table()
        self._redraw_current_cpk_chart()
        for pane in self._fa_panes:
            pane._populate_run_table()
            pane.render_chart()

    def _on_language_changed(self, lang: str) -> None:
        self._lang = str(lang)
        self._apply_language()
        self._populate_group_table()
        self._redraw_current_cpk_chart()
        for pane in self._fa_panes:
            pane.apply_language(self._lang)
            pane.render_chart()

    def _apply_language(self) -> None:
        self.setWindowTitle(f"{self._t('cpk_fa_win_title')} — {APP_DISPLAY_TITLE}")
        self.tabs.setTabText(0, self._t("cpk_tab_title"))
        self.tabs.setTabText(1, self._t("fa_tab_title"))

        # Tab 1
        for v in self._vendors:
            vid = str(v["id"])
            lbl_title: QLabel = v["lbl_title"]  # type: ignore[assignment]
            lbl_info: _ElidedLabel = v["lbl_info"]  # type: ignore[assignment]
            btn_rm: QPushButton = v["btn_remove"]  # type: ignore[assignment]
            lbl_title.setText(self._t("cpk_vendor_card_title", v=vid))
            btn_rm.setToolTip(self._t("cpk_remove_vendor_tip"))
            if v["ds"] is None:
                lbl_info.setText(self._t("cpk_vendor_drop_sub"))
        self.btn_add_vendor.setText(self._t("cpk_btn_add_vendor"))
        self._fit_fixed_button(self.btn_add_vendor, pad_px=22)

        self.lbl_sel_title.setText(self._t("cpk_sel_title"))
        self.ed_sel_search.setPlaceholderText(self._t("cpk_sel_search_ph"))
        self.btn_grp_all.setText(self._t("cpk_sel_all"))
        self.btn_grp_single.setText(self._t("cpk_sel_single"))
        self.btn_grp_multi.setText(self._t("cpk_sel_multi"))
        self.btn_sel_check_all.setText(self._t("cpk_sel_check_all"))
        self.btn_sel_check_none.setText(self._t("cpk_sel_check_none"))
        self.btn_compare.setText(self._t("cpk_btn_compare_sel"))
        self._fit_fixed_button(self.btn_compare, pad_px=24)

        self.group_table.setHorizontalHeaderLabels([
            self._t("cpk_col_fai_spc"),
            self._t("cpk_col_type"),
            self._t("cpk_col_sheet"),
            self._t("cpk_col_match"),
        ])

        self.lbl_cpk_target.setText(self._t("cpk_target_lbl"))
        self.chk_match_excel.setText(self._t("cpk_match_excel"))
        self.help_formula.set_help(self._t("cpk_formula_title"), self._t("cpk_formula_body"))
        self.chk_cpk_dots.setText(self._t("cpk_show_dots"))
        self.chk_cpk_outliers.setText(self._t("cpk_show_outliers"))
        self.chk_cpk_mean_line.setText(self._t("cpk_show_mean_line"))
        self.lbl_cpk_axis_hint.setText(self._t("cpk_interact_hint"))

        self.btn_manual_map.setText(self._t("cpk_btn_manual_map"))
        self.btn_cpk_health.setText(self._t("cpk_btn_health_log", n=len(self._cpk_issues)))
        self.btn_cpk_export.setText(self._t("cpk_btn_export"))
        self.btn_cpk_reset_axes.setText(self._t("cpk_btn_reset_axes"))
        self.btn_cpk_save_png.setText(self._t("cpk_btn_export_charts"))
        self._act_exp_cur_png.setText(self._t("cpk_exp_cur_png"))
        self._act_exp_all_png_dir.setText(self._t("cpk_exp_all_png_dir"))
        self._act_exp_all_pdf.setText(self._t("cpk_exp_all_pdf"))

        # Tab 2
        self.lbl_fa_drop_title.setText(self._t("fa_batch_drop_title"))
        if self._fa_batch is None:
            self.lbl_fa_info.setText(self._t("fa_batch_drop_empty"))
        self.btn_fa_clear.setText(self._t("fa_btn_clear_files"))
        self.lbl_fa_metric.setText(self._t("fa_metric_lbl"))
        self.ed_fa_metric_filter.setPlaceholderText(self._t("fa_metric_filter_ph"))
        self.btn_fa_cols.setText(self._t("fa_btn_cols_picker"))
        self.btn_fa_add_unit.setText(self._t("fa_btn_add_unit"))
        self._fit_fixed_button(self.btn_fa_add_unit, pad_px=22)
        n_fa_iss = len(self._fa_batch.issues) if self._fa_batch else 0
        self.btn_fa_health.setText(self._t("cpk_btn_health_log", n=n_fa_iss))
        self.btn_fa_reset_axes.setText(self._t("cpk_btn_reset_axes"))
        self.btn_fa_export_csv.setText(self._t("fa_btn_export_csv"))
        self.btn_fa_save_png.setText(self._t("cpk_btn_save_png"))
        self.lbl_fa_axis_hint.setText(self._t("fa_interact_hint"))
        for pane in self._fa_panes:
            pane.apply_language(self._lang)

        if not self._groups and self._fa_batch is None:
            set_status_message(self.status_lbl, self._t("cpk_status_ready"), level="info")

    # ── Tab 1: Dynamic Multi-Vendor Slot Management ─────────────────────────
    def _next_vendor_id(self) -> str:
        used = {str(v["id"]) for v in self._vendors}
        for i in range(64):
            cand = vendor_slot_label(i)
            if cand not in used:
                return cand
        return f"V{len(self._vendors) + 1}"

    def _update_vendor_remove_buttons(self) -> None:
        can_remove = len(self._vendors) > 1
        for i, v in enumerate(self._vendors):
            btn_rm: QPushButton = v["btn_remove"]  # type: ignore[assignment]
            btn_rm.setVisible(can_remove)
            card: _DropZoneCard = v["card"]  # type: ignore[assignment]
            card.set_accent_color(_vendor_color(i, self._theme == "dark"))

    def add_vendor(self) -> str:
        """Add a new empty Vendor slot card (A, B, C, D...) and return its vendor ID."""
        vid = self._next_vendor_id()
        card = _DropZoneCard()
        card.setMinimumWidth(185)
        card.setFixedHeight(58)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        card.filesDropped.connect(lambda ps, v_id=vid: self.load_vendor(v_id, ps[0]))
        card.clicked.connect(lambda v_id=vid: self._browse_vendor(v_id))

        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 5, 8, 5)
        cl.setSpacing(1)

        top_r = QHBoxLayout()
        top_r.setContentsMargins(0, 0, 0, 0)
        top_r.setSpacing(4)
        lbl_title = QLabel(self._t("cpk_vendor_card_title", v=vid))
        lbl_title.setStyleSheet("font-size: 9pt; font-weight: 700; border: none; background: transparent;")
        btn_rm = QPushButton("×")
        btn_rm.setFixedSize(20, 20)
        btn_rm.setFlat(True)
        btn_rm.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_rm.setToolTip(self._t("cpk_remove_vendor_tip"))
        btn_rm.setStyleSheet(
            "QPushButton { font-size: 12pt; font-weight: 600; border-radius: 3px; padding: 0; border: none; background: transparent; }"
            "QPushButton:hover { background-color: rgba(200, 75, 89, 0.16); color: #c84b59; }"
        )
        btn_rm.clicked.connect(lambda _c=False, v_id=vid: self.remove_vendor(v_id))
        top_r.addWidget(lbl_title, 1)
        top_r.addWidget(btn_rm)

        lbl_info = _ElidedLabel(self._t("cpk_vendor_drop_sub"))
        lbl_info.setObjectName("subtleHint")
        lbl_info.setStyleSheet("border: none; background: transparent; font-size: 8pt;")
        cl.addLayout(top_r)
        cl.addWidget(lbl_info)

        self._vendor_cards_lay.addWidget(card, 1)
        self._vendors.append({
            "id": vid,
            "card": card,
            "lbl_title": lbl_title,
            "lbl_info": lbl_info,
            "btn_remove": btn_rm,
            "path": None,
            "ds": None,
        })
        self._update_vendor_remove_buttons()
        return vid

    def remove_vendor(self, vendor_id: str) -> None:
        """Remove a vendor slot safely (always keeps at least 1 slot)."""
        if len(self._vendors) <= 1:
            return
        idx = next((i for i, v in enumerate(self._vendors) if v["id"] == vendor_id), -1)
        if idx < 0:
            return
        entry = self._vendors.pop(idx)
        card: _DropZoneCard = entry["card"]  # type: ignore[assignment]
        self._vendor_cards_lay.removeWidget(card)
        card.hide()
        card.setParent(None)
        card.deleteLater()
        self._manual_mapping.clear()
        self._update_vendor_remove_buttons()
        self._refresh_discovered_groups(auto_compare=True)

    def _find_vendor(self, vendor_id: str) -> dict[str, object] | None:
        return next((v for v in self._vendors if v["id"] == vendor_id), None)

    def _browse_vendor(self, vendor_id: str) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            self._t("cpk_vendor_card_title", v=vendor_id),
            "",
            "Excel / CSV (*.xlsm *.xlsx *.xls *.csv *.tsv)",
        )
        if path:
            self.load_vendor(vendor_id, path)

    def _format_ds_info(self, ds: CpkDataset) -> str:
        sheets = ", ".join(ds.sheets_loaded) if ds.sheets_loaded else "—"
        n_vals = [len(it.samples) for it in ds.items if len(it.samples) > 0]
        n_str = (
            f"N={n_vals[0]}"
            if n_vals and len(set(n_vals)) == 1
            else (f"N={min(n_vals)}..{max(n_vals)}" if n_vals else "N=0")
        )
        return f"{ds.name} · {len(ds.sheets_loaded)}sh [{sheets}] · {n_str}"

    def load_vendor(self, vendor_id: str, path: str) -> None:
        entry = self._find_vendor(vendor_id)
        if entry is None:
            return
        try:
            ds = discover_workbook_all_sheets(path)
            entry["path"] = path
            entry["ds"] = ds
            lbl_info: _ElidedLabel = entry["lbl_info"]  # type: ignore[assignment]
            card: _DropZoneCard = entry["card"]  # type: ignore[assignment]
            info = self._format_ds_info(ds)
            lbl_info.setText(info)
            lbl_info.setToolTip(f"{path}\n{info}")
            card.set_loaded(True)
            self._manual_mapping.clear()
            self._refresh_discovered_groups(auto_compare=True)
        except Exception as exc:
            QMessageBox.critical(self, APP_DISPLAY_TITLE, str(exc))
            set_status_message(self.status_lbl, str(exc), level="error")

    def _loaded_vendors(self) -> list[tuple[str, CpkDataset]]:
        out: list[tuple[str, CpkDataset]] = []
        for v in self._vendors:
            ds = v["ds"]
            if isinstance(ds, CpkDataset):
                out.append((str(v["id"]), ds))
        return out

    def _vendor_slot_index(self, vendor_id: str) -> int:
        for i, v in enumerate(self._vendors):
            if v["id"] == vendor_id:
                return i
        return 0

    def _refresh_discovered_groups(self, *, auto_compare: bool) -> None:
        loaded = self._loaded_vendors()
        self._groups = discover_multi_vendor_groups(loaded, manual_mapping=self._manual_mapping)
        self._cpk_issues = []
        sheets_set: set[str] = set()
        for _vid, ds in loaded:
            self._cpk_issues.extend(ds.issues)
            sheets_set.update(ds.sheets_loaded)

        # Keep existing checked groups if still present; otherwise auto-check fully paired or all
        valid_ids = {g.group_id for g in self._groups}
        kept = self._checked_group_ids & valid_ids
        if kept:
            self._checked_group_ids = kept
        else:
            full = {g.group_id for g in self._groups if len(g.vendor_ids) == len(loaded) and g.paired_count > 0}
            self._checked_group_ids = full if full else set(valid_ids)

        self.btn_cpk_health.setText(self._t("cpk_btn_health_log", n=len(self._cpk_issues)))
        self._populate_group_table()

        if loaded:
            set_status_message(
                self.status_lbl,
                self._t("cpk_status_multi_discovered", v=len(loaded), g=len(self._groups), sh=len(sheets_set)),
                level="ok",
            )
        else:
            self._active_group = None
            self._render_cpk_empty_chart()
            set_status_message(self.status_lbl, self._t("cpk_status_ready"), level="info")
            return

        if auto_compare and self._groups:
            checked_grps = [g for g in self._groups if g.group_id in self._checked_group_ids] or [self._groups[0]]
            preferred = self._active_group.group_id if (self._active_group and self._active_group.group_id in valid_ids) else checked_grps[0].group_id
            self._rebuild_cpk_sheets(checked_grps, active_gid=preferred)
        elif not self._groups:
            self._active_group = None
            self._render_cpk_empty_chart()

    def _set_group_type_filter(self, mode: str) -> None:
        self._group_type_filter = mode
        self.btn_grp_all.setChecked(mode == "all")
        self.btn_grp_single.setChecked(mode == "single")
        self.btn_grp_multi.setChecked(mode == "multi")
        self._populate_group_table()

    def _populate_group_table(self) -> None:
        q = self.ed_sel_search.text().strip().casefold()
        vis: list[CpkMultiGroup] = []
        for g in self._groups:
            if self._group_type_filter == "single" and g.is_multi_point:
                continue
            if self._group_type_filter == "multi" and not g.is_multi_point:
                continue
            if q and q not in f"{g.dim_no} {g.source_sheet} {g.display_name}".casefold():
                continue
            vis.append(g)
        self._visible_groups = vis

        is_dark = self._theme == "dark"
        multi_bg = QColor("#0f3a4a" if is_dark else "#e0f2fe")
        single_bg = QColor("#1e293b" if is_dark else "#f1f5f9")
        part_bg = QColor("#451a03" if is_dark else "#fffbeb")
        ok_bg = QColor("#052e16" if is_dark else "#f0fdf4")

        self.group_table.blockSignals(True)
        self.group_table.setRowCount(len(vis))
        for r_idx, g in enumerate(vis):
            it_name = QTableWidgetItem(g.dim_no)
            it_name.setFlags(it_name.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it_name.setCheckState(Qt.CheckState.Checked if g.group_id in self._checked_group_ids else Qt.CheckState.Unchecked)
            it_name.setData(Qt.ItemDataRole.UserRole, g.group_id)

            type_txt = self._t("cpk_badge_multi", n=g.point_count) if g.is_multi_point else self._t("cpk_badge_single", n=g.point_count)
            it_type = QTableWidgetItem(type_txt)
            it_type.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_type.setBackground(multi_bg if g.is_multi_point else single_bg)

            it_sheet = QTableWidgetItem(g.source_sheet)

            it_match = QTableWidgetItem(g.status)
            it_match.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it_match.setBackground(ok_bg if len(g.vendor_ids) == g.total_vendors and g.paired_count == g.point_count else part_bg)

            self.group_table.setItem(r_idx, 0, it_name)
            self.group_table.setItem(r_idx, 1, it_type)
            self.group_table.setItem(r_idx, 2, it_sheet)
            self.group_table.setItem(r_idx, 3, it_match)

        self.group_table.resizeColumnsToContents()
        if self.group_table.columnWidth(0) < 150:
            self.group_table.setColumnWidth(0, 150)
        if self.group_table.columnWidth(1) < 105:
            self.group_table.setColumnWidth(1, 105)
        self.group_table.blockSignals(False)
        self._update_sel_count_label()

    def _update_sel_count_label(self) -> None:
        self.lbl_sel_count.setText(f"({len(self._checked_group_ids)}/{len(self._groups)})")

    def _on_group_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        gid = item.data(Qt.ItemDataRole.UserRole)
        if not gid:
            return
        if item.checkState() == Qt.CheckState.Checked:
            self._checked_group_ids.add(str(gid))
        else:
            self._checked_group_ids.discard(str(gid))
        self._update_sel_count_label()

    def _set_visible_groups_checked(self, checked: bool) -> None:
        for g in self._visible_groups:
            if checked:
                self._checked_group_ids.add(g.group_id)
            else:
                self._checked_group_ids.discard(g.group_id)
        self._populate_group_table()

    def _on_group_row_selected(self) -> None:
        sel = self.group_table.selectedItems()
        if not sel:
            return
        it0 = self.group_table.item(sel[0].row(), 0)
        if it0 is None:
            return
        gid = str(it0.data(Qt.ItemDataRole.UserRole) or "")
        grp = next((g for g in self._groups if g.group_id == gid), None)
        if grp is None:
            return
        self._active_group = grp
        if gid in self._cpk_sheets:
            sh = self._cpk_sheets[gid]
            idx = self.cpk_sheet_tabs.indexOf(sh)
            if idx >= 0:
                self.cpk_sheet_tabs.setCurrentIndex(idx)
                if sh._dirty:
                    sh.render_group(grp)
                return
        # Preview unchecked group inside a reusable preview tab without cluttering checked sheets
        self._show_preview_sheet(grp)

    def run_comparison(self) -> None:
        loaded = self._loaded_vendors()
        if not loaded:
            set_status_message(self.status_lbl, self._t("cpk_err_load_one"), level="warning")
            return
        checked_grps = [g for g in self._groups if g.group_id in self._checked_group_ids]
        if not checked_grps:
            set_status_message(self.status_lbl, self._t("cpk_err_select_one"), level="warning")
            return
        preferred = (
            self._active_group.group_id
            if (self._active_group is not None and self._active_group.group_id in self._checked_group_ids)
            else checked_grps[0].group_id
        )
        self._rebuild_cpk_sheets(checked_grps, active_gid=preferred)

    # ── Tab 1: Multi-SPC/FAI Sheet Tabs Management ──────────────────────────
    @staticmethod
    def _sheet_tab_label(grp: CpkMultiGroup) -> str:
        pt_s = f"{grp.point_count} pt" if grp.point_count == 1 else f"{grp.point_count} pts"
        return f"{grp.dim_no} ({grp.source_sheet} · {pt_s})"

    def _clear_all_cpk_sheets(self) -> None:
        self.cpk_sheet_tabs.blockSignals(True)
        while self.cpk_sheet_tabs.count() > 0:
            w = self.cpk_sheet_tabs.widget(0)
            self.cpk_sheet_tabs.removeTab(0)
            if isinstance(w, _CpkChartSheet):
                w.detach()
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.cpk_sheet_tabs.blockSignals(False)
        self._cpk_sheets.clear()
        self._cpk_sheet_order.clear()
        self._empty_cpk_sheet = None

    def _rebuild_cpk_sheets(self, groups: list[CpkMultiGroup], *, active_gid: str | None = None) -> None:
        """Create switchable sheet tabs for every selected SPC/FAI group."""
        if not groups:
            self._render_cpk_empty_chart()
            return
        prev_hl = {gid: sh.highlighted_unit for gid, sh in self._cpk_sheets.items() if sh.highlighted_unit}
        self._clear_all_cpk_sheets()
        eager_all = len(groups) <= 6
        target_idx = 0

        self.cpk_sheet_tabs.blockSignals(True)
        for i, grp in enumerate(groups):
            sh = _CpkChartSheet(self._cpk_sheet_options, self.cpk_sheet_tabs)
            sh.group = grp
            sh._dirty = True
            if grp.group_id in prev_hl:
                sh.highlighted_unit = prev_hl[grp.group_id]
            lbl = self._sheet_tab_label(grp)
            idx = self.cpk_sheet_tabs.addTab(sh, lbl)
            self.cpk_sheet_tabs.setTabToolTip(idx, f"{grp.display_name} — {grp.status}")
            self._cpk_sheets[grp.group_id] = sh
            self._cpk_sheet_order.append(grp.group_id)
            if active_gid and grp.group_id == active_gid:
                target_idx = i
        self.cpk_sheet_tabs.setCurrentIndex(target_idx)
        self.cpk_sheet_tabs.blockSignals(False)

        self._active_group = groups[target_idx]
        if eager_all:
            for grp in groups:
                self._cpk_sheets[grp.group_id].render_group(grp)
        else:
            self._cpk_sheets[groups[target_idx].group_id].render_group(groups[target_idx])

    def _show_preview_sheet(self, grp: CpkMultiGroup) -> None:
        sh = self._cpk_sheets.get(self._preview_sheet_key)
        if sh is None:
            sh = _CpkChartSheet(self._cpk_sheet_options, self.cpk_sheet_tabs)
            self._cpk_sheets[self._preview_sheet_key] = sh
            idx = self.cpk_sheet_tabs.addTab(sh, self._t("cpk_preview_tab", name=self._sheet_tab_label(grp)))
        else:
            idx = self.cpk_sheet_tabs.indexOf(sh)
            self.cpk_sheet_tabs.setTabText(idx, self._t("cpk_preview_tab", name=self._sheet_tab_label(grp)))
        self.cpk_sheet_tabs.setTabToolTip(idx, f"{grp.display_name} — {grp.status}")
        sh.render_group(grp)
        self.cpk_sheet_tabs.blockSignals(True)
        self.cpk_sheet_tabs.setCurrentIndex(idx)
        self.cpk_sheet_tabs.blockSignals(False)

    def _on_cpk_sheet_tab_changed(self, idx: int) -> None:
        if idx < 0:
            return
        w = self.cpk_sheet_tabs.widget(idx)
        if isinstance(w, _CpkChartSheet) and w.group is not None:
            self._active_group = w.group
            if w._dirty:
                w.render_group(w.group)

    def _redraw_current_cpk_chart(self) -> None:
        if not self._cpk_sheets:
            self._render_cpk_empty_chart()
            return
        # Mark non-active sheets dirty so switching tabs stays instantaneous after option/theme change
        active_sh = self._active_cpk_sheet()
        for sh in self._cpk_sheets.values():
            if sh is active_sh:
                if sh.group is not None:
                    sh.render_group(sh.group)
                else:
                    sh.render_empty(self._lang, self._theme)
            else:
                sh._dirty = True

    def _render_cpk_empty_chart(self) -> None:
        self._clear_all_cpk_sheets()
        sh = _CpkChartSheet(self._cpk_sheet_options, self.cpk_sheet_tabs)
        self._empty_cpk_sheet = sh
        self.cpk_sheet_tabs.blockSignals(True)
        self.cpk_sheet_tabs.addTab(sh, "Chart")
        self.cpk_sheet_tabs.blockSignals(False)
        sh.render_empty(self._lang, self._theme)

    def _render_group_chart(self, grp: CpkMultiGroup) -> None:
        """Render ``grp`` into its sheet tab (or create a single sheet if none exist)."""
        self._active_group = grp
        if grp.group_id in self._cpk_sheets:
            sh = self._cpk_sheets[grp.group_id]
            idx = self.cpk_sheet_tabs.indexOf(sh)
            if idx >= 0:
                self.cpk_sheet_tabs.blockSignals(True)
                self.cpk_sheet_tabs.setCurrentIndex(idx)
                self.cpk_sheet_tabs.blockSignals(False)
            sh.render_group(grp)
        else:
            self._rebuild_cpk_sheets([grp], active_gid=grp.group_id)

    def _open_manual_mapping(self) -> None:
        loaded = self._loaded_vendors()
        if len(loaded) < 2:
            set_status_message(self.status_lbl, self._t("cpk_err_load_both"), level="warning")
            return
        ds_a = loaded[0][1]
        ds_b = loaded[1][1]
        keys_a = {it.norm_key: it.key for it in ds_a.items}
        keys_b = {it.norm_key: it.key for it in ds_b.items}
        unpaired_a = [k for nk, k in keys_a.items() if nk not in keys_b]
        unpaired_b = [k for nk, k in keys_b.items() if nk not in keys_a]
        dlg = _ManualMappingDialog(unpaired_a, unpaired_b, self._manual_mapping, lang=self._lang, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._manual_mapping = dlg.mapping()
            self._refresh_discovered_groups(auto_compare=True)

    def _open_cpk_health_log(self) -> None:
        _HealthLogDialog(self._cpk_issues, lang=self._lang, parent=self).exec()

    def _export_cpk(self) -> None:
        loaded = self._loaded_vendors()
        if not loaded or not self._groups:
            set_status_message(self.status_lbl, self._t("cpk_err_load_one"), level="warning")
            return
        checked_grps = [g for g in self._groups if g.group_id in self._checked_group_ids] or list(self._groups)
        out, _ = QFileDialog.getSaveFileName(
            self, self._t("cpk_btn_export"), "vendor_cpk_comparison.xlsx", "Excel (*.xlsx);;CSV (*.csv)"
        )
        if not out:
            return
        try:
            saved = export_multi_vendor_cpk_comparison(
                loaded,
                checked_grps,
                self._cpk_issues,
                out,
                cpk_target=float(self.spin_cpk_target.value()),
                match_excel_min_cpk=self.chk_match_excel.isChecked(),
            )
            set_status_message(self.status_lbl, self._t("status_exported_report", path=str(saved)), level="ok")
        except Exception as exc:
            QMessageBox.critical(self, APP_DISPLAY_TITLE, str(exc))

    def export_all_cpk_charts(self, target_path: str | Path, *, fmt: str = "pdf") -> list[Path]:
        """Batch-export every checked SPC/FAI sheet chart to a multi-page PDF or folder of 300-DPI PNGs."""
        groups = [g for g in self._groups if g.group_id in self._checked_group_ids] or (
            [self._active_group] if self._active_group is not None else []
        )
        if not groups:
            return []
        saved: list[Path] = []
        dest = Path(target_path)

        # Render each group cleanly (reusing existing sheet if present, rendering lazily if dirty)
        def _sheet_for(grp: CpkMultiGroup) -> tuple[_CpkChartSheet, bool]:
            sh = self._cpk_sheets.get(grp.group_id)
            if sh is not None:
                if sh._dirty or sh.chart_mode == "empty":
                    sh.render_group(grp)
                return sh, False
            tmp_sh = _CpkChartSheet(self._cpk_sheet_options, None)
            tmp_sh.render_group(grp)
            return tmp_sh, True

        if fmt == "pdf":
            if dest.suffix.lower() != ".pdf":
                dest = dest.with_suffix(".pdf")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with PdfPages(str(dest)) as pdf:
                for grp in groups:
                    sh, owned = _sheet_for(grp)
                    was_vis = bool(sh._hover_ann is not None and sh._hover_ann.get_visible())
                    if was_vis:
                        sh._hover_ann.set_visible(False)
                    try:
                        pdf.savefig(sh.fig, dpi=220, facecolor=sh.fig.get_facecolor())
                    finally:
                        if was_vis and sh._hover_ann is not None:
                            sh._hover_ann.set_visible(True)
                            sh.canvas.draw_idle()
                        if owned:
                            sh.detach()
                            sh.deleteLater()
            saved.append(dest)
        else:
            dest.mkdir(parents=True, exist_ok=True)
            for idx, grp in enumerate(groups, start=1):
                sh, owned = _sheet_for(grp)
                was_vis = bool(sh._hover_ann is not None and sh._hover_ann.get_visible())
                if was_vis:
                    sh._hover_ann.set_visible(False)
                try:
                    fname = f"{idx:02d}_{_safe_filename(grp.dim_no)}_{_safe_filename(grp.source_sheet)}.png"
                    out_f = dest / fname
                    sh.fig.savefig(str(out_f), dpi=300, facecolor=sh.fig.get_facecolor())
                    saved.append(out_f)
                finally:
                    if was_vis and sh._hover_ann is not None:
                        sh._hover_ann.set_visible(True)
                        sh.canvas.draw_idle()
                    if owned:
                        sh.detach()
                        sh.deleteLater()
        return saved

    def _export_cpk_all_png_dir(self) -> None:
        groups = [g for g in self._groups if g.group_id in self._checked_group_ids] or (
            [self._active_group] if self._active_group is not None else []
        )
        if not groups:
            set_status_message(self.status_lbl, self._t("cpk_err_select_one"), level="warning")
            return
        folder = QFileDialog.getExistingDirectory(self, self._t("cpk_exp_all_png_dir"))
        if not folder:
            return
        try:
            saved = self.export_all_cpk_charts(folder, fmt="png_dir")
            set_status_message(
                self.status_lbl,
                self._t("cpk_status_exported_charts", n=len(saved), path=folder),
                level="ok",
            )
        except Exception as exc:
            QMessageBox.critical(self, APP_DISPLAY_TITLE, str(exc))

    def _export_cpk_all_pdf(self) -> None:
        groups = [g for g in self._groups if g.group_id in self._checked_group_ids] or (
            [self._active_group] if self._active_group is not None else []
        )
        if not groups:
            set_status_message(self.status_lbl, self._t("cpk_err_select_one"), level="warning")
            return
        out, _ = QFileDialog.getSaveFileName(
            self, self._t("cpk_exp_all_pdf"), "cpk_charts_all.pdf", "PDF Document (*.pdf)"
        )
        if not out:
            return
        try:
            saved = self.export_all_cpk_charts(out, fmt="pdf")
            set_status_message(
                self.status_lbl,
                self._t("cpk_status_exported_charts", n=len(groups), path=str(saved[0])),
                level="ok",
            )
        except Exception as exc:
            QMessageBox.critical(self, APP_DISPLAY_TITLE, str(exc))

    def _save_cpk_png(self) -> None:
        if self._cpk_chart_mode == "empty":
            return
        out, _ = QFileDialog.getSaveFileName(
            self, self._t("cpk_btn_save_png"), "cpk_boxplot.png", "PNG Image (*.png)"
        )
        if not out:
            return
        if not out.lower().endswith(".png"):
            out += ".png"
        sh = self._active_cpk_sheet()
        was_vis = bool(sh._hover_ann is not None and sh._hover_ann.get_visible())
        if was_vis:
            sh._hover_ann.set_visible(False)
        try:
            sh.fig.savefig(out, dpi=300, facecolor=sh.fig.get_facecolor())
        finally:
            if was_vis and sh._hover_ann is not None:
                sh._hover_ann.set_visible(True)
                sh.canvas.draw_idle()
        set_status_message(self.status_lbl, self._t("status_saved_png", path=out), level="ok")

    # ── Tab 2: Batch FA Units Split-Pane Line Analyzer ──────────────────────
    def _fa_context(self) -> dict[str, object]:
        metric = self._current_fa_metric()
        return {
            "batch": self._fa_batch,
            "metric": metric,
            "lsl": _parse_optional_float(self.ed_fa_lsl.text()),
            "nom": _parse_optional_float(self.ed_fa_nom.text()),
            "usl": _parse_optional_float(self.ed_fa_usl.text()),
            "theme": self._theme,
            "lang": self._lang,
        }

    def _current_fa_metric(self) -> FaMetricGroup | None:
        if self._fa_batch is None:
            return None
        if self.cmb_fa_metric.count() == 0:
            # Respect active keyword filter producing zero matches instead of falling back silently
            if self.ed_fa_metric_filter.text().strip():
                return None
            return self._fa_batch.metric_groups[0] if self._fa_batch.metric_groups else None
        data = self.cmb_fa_metric.currentData()
        if isinstance(data, FaMetricGroup):
            return data
        if data:
            found = next((m for m in self._fa_batch.metric_groups if m.group_id == data), None)
            if found is not None:
                return found
        return self._fa_batch.metric_groups[0] if self._fa_batch.metric_groups else None

    def _rebuild_fa_metric_combo(self, preserve_gid: str | None = None) -> None:
        """Populate cmb_fa_metric respecting keyword filter and optional custom checklist selection."""
        self.cmb_fa_metric.blockSignals(True)
        self.cmb_fa_metric.clear()
        if self._fa_batch is None:
            self.cmb_fa_metric.blockSignals(False)
            return

        query = self.ed_fa_metric_filter.text().strip()
        q_terms = [t for t in query.casefold().split() if t]

        # If user explicitly picked custom columns, surface that selection first
        if self._fa_custom_cols:
            custom_mg = filter_fa_columns_group(self._fa_batch, "", selected_cols=self._fa_custom_cols)
            if custom_mg is not None:
                self.cmb_fa_metric.addItem(custom_mg.label, custom_mg)

        # If keyword filter is active, add combined matching columns option first
        if q_terms:
            filt_mg = filter_fa_columns_group(self._fa_batch, query)
            if filt_mg is not None and len(filt_mg.columns) < len(self._fa_batch.all_meas_cols):
                self.cmb_fa_metric.addItem(filt_mg.label, filt_mg)

        for mg in self._fa_batch.metric_groups:
            if q_terms:
                hay = f"{mg.label} {' '.join(mg.columns)}".casefold()
                if not all(t in hay for t in q_terms):
                    continue
            self.cmb_fa_metric.addItem(mg.label, mg)

        if preserve_gid:
            for i in range(self.cmb_fa_metric.count()):
                d = self.cmb_fa_metric.itemData(i)
                if isinstance(d, FaMetricGroup) and d.group_id == preserve_gid:
                    self.cmb_fa_metric.setCurrentIndex(i)
                    break
        self.cmb_fa_metric.blockSignals(False)

    def _on_fa_metric_filter_changed(self, _text: str) -> None:
        if self._fa_batch is None:
            return
        self._fa_custom_cols = None
        self._rebuild_fa_metric_combo()
        self._sync_fa_spec_fields()
        for pane in self._fa_panes:
            pane.render_chart()

    def _open_fa_col_picker(self) -> None:
        if self._fa_batch is None or not self._fa_batch.all_meas_cols:
            return
        cur = self._current_fa_metric()
        init_sel = self._fa_custom_cols or (cur.columns if cur else None)
        dlg = _FaColumnPickerDialog(
            self._fa_batch.all_meas_cols,
            self._fa_batch.limits_by_col,
            selected_cols=init_sel,
            initial_query=self.ed_fa_metric_filter.text().strip(),
            lang=self._lang,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            chosen = dlg.selected_columns()
            if chosen:
                self._fa_custom_cols = chosen
                custom_gid = "custom::" + "|".join(chosen)
                self._rebuild_fa_metric_combo(preserve_gid=custom_gid)
                self._sync_fa_spec_fields()
                for pane in self._fa_panes:
                    pane.render_chart()

    def _browse_fa_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, self._t("fa_batch_drop_title"), "", "Excel / CSV (*.xlsx *.xlsm *.xls *.csv *.tsv)"
        )
        if paths:
            self.load_fa_paths(paths, append=True)

    def clear_fa_files(self) -> None:
        self._fa_file_paths.clear()
        self._fa_batch = None
        self._fa_spec_overrides.clear()
        self._fa_last_synced_specs.clear()
        self._fa_custom_cols = None
        self.ed_fa_metric_filter.blockSignals(True)
        self.ed_fa_metric_filter.clear()
        self.ed_fa_metric_filter.blockSignals(False)
        self.cmb_fa_metric.blockSignals(True)
        self.cmb_fa_metric.clear()
        self.cmb_fa_metric.blockSignals(False)
        for ed in (self.ed_fa_lsl, self.ed_fa_nom, self.ed_fa_usl):
            ed.blockSignals(True)
            ed.clear()
            ed.setPlaceholderText("auto")
            ed.setToolTip("")
            ed.blockSignals(False)
        self.lbl_fa_spec_badge.setText("")
        self.fa_drop_zone.set_loaded(False)
        self.lbl_fa_info.setText(self._t("fa_batch_drop_empty"))
        self.lbl_fa_info.setToolTip("")
        self.btn_fa_clear.setVisible(False)
        self.btn_fa_health.setVisible(False)
        for pane in self._fa_panes:
            pane.reset_state()
            pane.populate_sn_choices(None)
        set_status_message(self.status_lbl, self._t("cpk_status_ready"), level="info")

    def load_fa_paths(self, paths: list[str], *, append: bool = True) -> None:
        merged: list[str] = list(self._fa_file_paths) if append else []
        seen = {str(Path(p).resolve()) for p in merged if Path(p).exists()}
        for p in paths:
            if not p:
                continue
            rp = str(Path(p).resolve()) if Path(p).exists() else str(p)
            if rp not in seen:
                seen.add(rp)
                merged.append(str(p))
        if not merged:
            return
        try:
            batch = load_fa_batch_files(merged)
        except Exception as exc:
            QMessageBox.critical(self, APP_DISPLAY_TITLE, str(exc))
            set_status_message(self.status_lbl, str(exc), level="error")
            return

        self._fa_file_paths = list(batch.file_paths)
        self._fa_batch = batch
        self.fa_drop_zone.set_loaded(True)
        self.btn_fa_clear.setVisible(True)

        ov_count = sum(1 for sn in batch.sn_order if batch.sn_counts.get(sn, 0) >= 2)
        f_names = ", ".join(batch.file_names[:4])
        if len(batch.file_names) > 4:
            f_names += f", +{len(batch.file_names) - 4}"
        info = f"{len(batch.file_names)} file(s): [{f_names}] · {len(batch.sn_order)} SN(s) ({ov_count} with ≥2 runs)"
        self.lbl_fa_info.setText(info)
        self.lbl_fa_info.setToolTip("\n".join(batch.file_paths))

        # Populate Metric selector preserving prior selection if still valid
        prev_m = self._current_fa_metric()
        prev_gid = prev_m.group_id if prev_m is not None else None
        if not append:
            self._fa_spec_overrides.clear()
            self._fa_last_synced_specs.clear()
            self._fa_custom_cols = None
            prev_gid = None
        self._rebuild_fa_metric_combo(preserve_gid=prev_gid)
        self._sync_fa_spec_fields()

        # Subtle Health Log badge only if issues > 0
        self.btn_fa_health.setText(self._t("cpk_btn_health_log", n=len(batch.issues)))
        self.btn_fa_health.setVisible(len(batch.issues) > 0)

        # Reset pane caches cleanly when replacing batch files
        if not append:
            for pane in self._fa_panes:
                pane.reset_state()

        # Assign distinct overlapping SNs to open panes by default
        for i, pane in enumerate(self._fa_panes):
            pref = pane.current_sn()
            if not pref or pref not in batch.runs_by_sn:
                pref = batch.sn_order[i % len(batch.sn_order)] if batch.sn_order else None
            pane.populate_sn_choices(batch, preferred_sn=pref)

        set_status_message(
            self.status_lbl,
            self._t(
                "fa_status_batch_loaded",
                f=len(batch.file_names),
                sn=len(batch.sn_order),
                ov=ov_count,
                m=len(batch.metric_groups),
            ),
            level="ok",
        )

    def _sync_fa_spec_fields(self) -> None:
        """Auto-fill LSL / Nom / USL from raw embedded limits; show range placeholder when varying."""
        metric = self._current_fa_metric()
        for ed in (self.ed_fa_lsl, self.ed_fa_nom, self.ed_fa_usl):
            ed.blockSignals(True)
        if metric is None:
            for ed in (self.ed_fa_lsl, self.ed_fa_nom, self.ed_fa_usl):
                ed.clear()
                ed.setPlaceholderText("auto")
                ed.setToolTip("")
            self.lbl_fa_spec_badge.setText("")
        elif metric.group_id in self._fa_spec_overrides:
            l_s, n_s, u_s = self._fa_spec_overrides[metric.group_id]
            self.ed_fa_lsl.setText(l_s)
            self.ed_fa_nom.setText(n_s)
            self.ed_fa_usl.setText(u_s)
            self.lbl_fa_spec_badge.setText("Manual")
        else:
            lsls = sorted({round(v["LSL"], 9) for v in metric.limits_by_col.values() if v.get("LSL") is not None})
            noms = sorted({round(v["Target"], 9) for v in metric.limits_by_col.values() if v.get("Target") is not None})
            usls = sorted({round(v["USL"], 9) for v in metric.limits_by_col.values() if v.get("USL") is not None})

            def _apply_field(ed: QLineEdit, vals: list[float], kind: str) -> None:
                if len(vals) == 1:
                    ed.setText(f"{vals[0]:g}")
                    ed.setPlaceholderText("auto")
                    ed.setToolTip(f"Auto-filled {kind} from raw file: {vals[0]:g}")
                elif len(vals) > 1:
                    rng_s = f"({vals[0]:g}..{vals[-1]:g})"
                    ed.clear()
                    ed.setPlaceholderText(rng_s)
                    ed.setToolTip(
                        f"Varying per-column {kind}: {vals[0]:g} to {vals[-1]:g}. "
                        "Chart draws exact step limits; type a value to override."
                    )
                else:
                    ed.clear()
                    ed.setPlaceholderText("auto")
                    ed.setToolTip(f"No embedded {kind} in raw file.")

            _apply_field(self.ed_fa_lsl, lsls, "LSL")
            _apply_field(self.ed_fa_usl, usls, "USL")
            if noms:
                _apply_field(self.ed_fa_nom, noms, "Nominal")
            elif len(lsls) == 1 and len(usls) == 1:
                mid = 0.5 * (lsls[0] + usls[0])
                self.ed_fa_nom.clear()
                self.ed_fa_nom.setPlaceholderText(f"({mid:g})")
                self.ed_fa_nom.setToolTip(f"No explicit Nominal row; spec midpoint is {mid:g}.")
            else:
                _apply_field(self.ed_fa_nom, noms, "Nominal")

            n_tot = len(metric.columns)
            n_spec = sum(
                1 for c in metric.columns
                if (lim := metric.limits_by_col.get(c)) and (lim.get("LSL") is not None or lim.get("USL") is not None)
            )
            if n_spec == 0:
                self.lbl_fa_spec_badge.setText(self._t("fa_spec_none_badge"))
            elif len(lsls) > 1 or len(usls) > 1:
                self.lbl_fa_spec_badge.setText(self._t("fa_spec_varying_badge", n=n_spec, tot=n_tot))
            else:
                self.lbl_fa_spec_badge.setText(self._t("fa_spec_loaded_badge", n=n_spec, tot=n_tot))
        for ed in (self.ed_fa_lsl, self.ed_fa_nom, self.ed_fa_usl):
            ed.setModified(False)
            ed.blockSignals(False)
        if metric is not None:
            self._fa_last_synced_specs[metric.group_id] = (
                self.ed_fa_lsl.text().strip(),
                self.ed_fa_nom.text().strip(),
                self.ed_fa_usl.text().strip(),
            )

    def _on_fa_metric_changed(self, _idx: int) -> None:
        self._sync_fa_spec_fields()
        for pane in self._fa_panes:
            pane.render_chart()

    def _on_fa_spec_edited(self) -> None:
        metric = self._current_fa_metric()
        if metric is None:
            return
        vals = (
            self.ed_fa_lsl.text().strip(),
            self.ed_fa_nom.text().strip(),
            self.ed_fa_usl.text().strip(),
        )
        if vals == self._fa_last_synced_specs.get(metric.group_id):
            return
        if any(vals):
            self._fa_spec_overrides[metric.group_id] = vals
        else:
            self._fa_spec_overrides.pop(metric.group_id, None)
        self._sync_fa_spec_fields()
        for pane in self._fa_panes:
            pane.render_chart()

    def add_fa_unit_pane(self, preferred_sn: str | None = None) -> _FaUnitPane:
        """Add a new FA Unit line-chart pane and automatically split the grid (1 / 2 / 3 / 2×2...)."""
        pane = _FaUnitPane(self._fa_context, self._fa_panes_host)
        pane.removeRequested.connect(self.remove_fa_unit_pane)
        pane.apply_language(self._lang)
        self._fa_panes.append(pane)

        if self._fa_batch is not None and self._fa_batch.sn_order:
            used = {p.current_sn() for p in self._fa_panes[:-1]}
            pick = preferred_sn
            if not pick or pick not in self._fa_batch.runs_by_sn:
                pick = next((sn for sn in self._fa_batch.sn_order if sn not in used), self._fa_batch.sn_order[0])
            pane.populate_sn_choices(self._fa_batch, preferred_sn=pick)
        else:
            pane.render_chart()

        self._relayout_fa_panes()
        return pane

    def remove_fa_unit_pane(self, pane: _FaUnitPane) -> None:
        """Close an FA Unit pane safely (always keeps at least 1 pane)."""
        if len(self._fa_panes) <= 1 or pane not in self._fa_panes:
            return
        self._fa_panes.remove(pane)
        self._fa_grid.removeWidget(pane)
        pane.detach()
        pane.hide()
        pane.setParent(None)
        pane.deleteLater()
        self._relayout_fa_panes()

    def _relayout_fa_panes(self) -> None:
        while self._fa_grid.count():
            self._fa_grid.takeAt(0)
        n = len(self._fa_panes)
        if n <= 3:
            cols = n
        elif n <= 6:
            cols = 2
        else:
            cols = 3

        # Clear old stretch factors cleanly
        for c in range(6):
            self._fa_grid.setColumnStretch(c, 0)
        for r in range(6):
            self._fa_grid.setRowStretch(r, 0)

        for i, pane in enumerate(self._fa_panes):
            r, c = divmod(i, cols)
            self._fa_grid.addWidget(pane, r, c)
            pane.set_close_visible(n > 1)
            self._fa_grid.setColumnStretch(c, 1)
            self._fa_grid.setRowStretch(r, 1)

    def _reset_all_fa_axes(self) -> None:
        for pane in self._fa_panes:
            pane.interactor.reset()

    def _open_fa_health_log(self) -> None:
        issues = self._fa_batch.issues if self._fa_batch else []
        _HealthLogDialog(issues, lang=self._lang, parent=self).exec()

    def _export_fa_csv(self) -> None:
        rows: list[dict[str, object]] = []
        for pane in self._fa_panes:
            rows.extend(pane.export_rows())
        if not rows:
            set_status_message(self.status_lbl, self._t("fa_export_empty"), level="warning")
            return
        out, _ = QFileDialog.getSaveFileName(
            self, self._t("fa_btn_export_csv"), "fa_units_lines.csv", "CSV (*.csv)"
        )
        if not out:
            return
        if not out.lower().endswith(".csv"):
            out += ".csv"
        pd.DataFrame(rows).to_csv(out, index=False, encoding="utf-8-sig")
        set_status_message(self.status_lbl, self._t("status_exported_report", path=out), level="ok")

    def _save_fa_png(self) -> None:
        if not self._fa_panes:
            return
        out, _ = QFileDialog.getSaveFileName(
            self, self._t("cpk_btn_save_png"), "fa_units_chart.png", "PNG Image (*.png)"
        )
        if not out:
            return
        if not out.lower().endswith(".png"):
            out += ".png"

        if len(self._fa_panes) == 1:
            p0 = self._fa_panes[0]
            was_vis = bool(p0._hover_ann is not None and p0._hover_ann.get_visible())
            if was_vis:
                p0._hover_ann.set_visible(False)
            try:
                p0.fig.savefig(out, dpi=300, facecolor=p0.fig.get_facecolor())
            finally:
                if was_vis and p0._hover_ann is not None:
                    p0._hover_ann.set_visible(True)
                    p0.canvas.draw_idle()
        else:
            # Render each open pane at crisp high-res & stitch side-by-side / grid cleanly
            import io as _io

            pixmaps: list[QPixmap] = []
            for pane in self._fa_panes:
                was_vis = bool(pane._hover_ann is not None and pane._hover_ann.get_visible())
                if was_vis:
                    pane._hover_ann.set_visible(False)
                try:
                    buf = _io.BytesIO()
                    pane.fig.savefig(buf, format="png", dpi=220, facecolor=pane.fig.get_facecolor())
                    img = QImage.fromData(buf.getvalue(), "PNG")
                    pixmaps.append(QPixmap.fromImage(img))
                finally:
                    if was_vis and pane._hover_ann is not None:
                        pane._hover_ann.set_visible(True)
                        pane.canvas.draw_idle()
            n = len(pixmaps)
            cols = n if n <= 3 else (2 if n <= 6 else 3)
            rows = math.ceil(n / cols)
            cell_w = max(p.width() for p in pixmaps)
            cell_h = max(p.height() for p in pixmaps)
            pad = 16
            canvas_px = QPixmap(QSize(cols * cell_w + (cols + 1) * pad, rows * cell_h + (rows + 1) * pad))
            bg_hex = str(_jmp_style(self._theme)["fig_bg"])
            canvas_px.fill(QColor(bg_hex))
            painter = QPainter(canvas_px)
            for i, pm in enumerate(pixmaps):
                r, c = divmod(i, cols)
                x = pad + c * (cell_w + pad)
                y = pad + r * (cell_h + pad)
                painter.drawPixmap(x, y, pm)
            painter.end()
            canvas_px.save(out, "PNG")
        set_status_message(self.status_lbl, self._t("status_saved_png", path=out), level="ok")

    def closeEvent(self, event) -> None:
        try:
            get_theme_bus().themeChanged.disconnect(self._on_theme_changed)
        except Exception:
            pass
        try:
            get_language_bus().languageChanged.disconnect(self._on_language_changed)
        except Exception:
            pass
        for sh in list(self._cpk_sheets.values()):
            sh.detach()
        if self._empty_cpk_sheet is not None:
            self._empty_cpk_sheet.detach()
        for pane in self._fa_panes:
            pane.detach()
        super().closeEvent(event)

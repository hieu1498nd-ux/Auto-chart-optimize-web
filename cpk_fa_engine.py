"""Pure offline calculation & parsing engine for Vendor CPK Comparison & FA Units Quick Check.

Zero network calls, zero third-party dependencies beyond existing stack (NumPy, Pandas, OpenPyXL).
Python 3.15 safe: NEVER calls ``pd.read_excel(..., header=1)``. Uses ``openpyxl.load_workbook(..., data_only=True)``
for Rev 7-22 CPK workbooks and ``insight_raw_reader`` (``header=None``) for flat Excel sheets.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date as _date_cls, datetime, time as _time_cls, timedelta
import io
import math
from pathlib import Path
import re
from typing import Iterable
import warnings

import numpy as np
import openpyxl
import pandas as pd

from data_cleaner import (
    ALWAYS_NUMERIC_SENTINELS,
    SCALE_GUARDED_NUMERIC_SENTINELS,
    clean_error_measurement_values,
    is_excluded_from_cleaning,
    normalize_display_text,
)
from insight_raw_reader import (
    _is_non_data_sn_cell,
    fast_excel_sheet_names,
    fast_read_excel,
)


# ── Dataclasses ───────────────────────────────────────────────────────────────

@dataclass
class HealthIssue:
    severity: str  # "info" | "warning" | "error"
    category: str
    sheet: str
    row: int | None
    col: int | None
    fai_key: str
    message: str


@dataclass
class FaiSeries:
    key: str
    norm_key: str
    dim_no: str
    point_no: str
    description: str
    dim_type: str
    instrument: str
    dist_type: str
    nominal: float | None
    lsl: float | None
    usl: float | None
    samples: np.ndarray
    unit_ids: list[str]
    source_sheet: str
    excel_cpk: float | None = None
    excel_mean: float | None = None
    excel_std: float | None = None
    extra_meta: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class CpkDataset:
    name: str
    path: str
    sheets_loaded: list[str]
    available_sheets: list[str]
    items: list[FaiSeries]
    issues: list[HealthIssue]
    format_type: str  # "rev7_22" | "flat_excel" | "flat_csv"


@dataclass
class CpkMultiGroup:
    group_id: str
    display_name: str
    dim_no: str
    source_sheet: str
    point_count: int
    is_multi_point: bool
    points_by_vendor: dict[str, list[FaiSeries]]
    vendor_ids: list[str]
    total_vendors: int
    paired_count: int
    status: str  # e.g. "3/3 vendors · 18/18 pts"
    manual_pt_overrides: dict[tuple[str, str], str] = field(default_factory=dict)


@dataclass
class CpkStats:
    n: int
    mean: float
    std: float
    min_val: float
    max_val: float
    cp: float | None
    cpkl: float | None
    cpku: float | None
    cpk: float | None
    ppk: float | None
    oos_count: int
    oos_pct: float


@dataclass
class FaUnitRun:
    run_id: str
    sn: str
    file_name: str
    file_path: str
    source_sheet: str
    timestamp: datetime | None
    timestamp_str: str
    timestamp_source: str  # detected column name OR "file mtime"
    default_label: str
    custom_label: str
    values_by_col: dict[str, float]
    status: str = ""
    row_index: int = 0


@dataclass
class FaMetricGroup:
    group_id: str
    label: str
    columns: list[str]
    station_labels: list[str]
    limits_by_col: dict[str, dict[str, float]]


@dataclass
class FaBatchData:
    file_paths: list[str]
    file_names: list[str]
    sn_counts: dict[str, int]
    sn_file_counts: dict[str, int]
    sn_order: list[str]
    runs_by_sn: dict[str, list[FaUnitRun]]
    metric_groups: list[FaMetricGroup]
    all_meas_cols: list[str]
    limits_by_col: dict[str, dict[str, float]]
    issues: list[HealthIssue]


# ── Helpers ───────────────────────────────────────────────────────────────────

_ERROR_TOKENS = frozenset({
    "#N/A", "N/A", "NA", "#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!",
    "ERROR", "ERR", "NULL", "NONE", "NAN", "-", "--", "—", "INF", "-INF",
})

_MONTH_NAMES = frozenset({
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
})

_LIMIT_ROW_RE = re.compile(
    r"^\s*(usl|lsl|upper\s*limit|lower\s*limit|upper\s*spec|lower\s*spec|spec\s*high|spec\s*low|spec\s*max|spec\s*min|high\s*limit|low\s*limit|nominal|target)(?:\b|[\s(\[:_-])",
    re.IGNORECASE,
)


def _classify_limit_row_label(text: str) -> str | None:
    m = _LIMIT_ROW_RE.match(str(text or "").strip())
    if not m:
        return None
    tok = m.group(1).casefold()
    if any(k in tok for k in ("usl", "upper", "high", "max")):
        return "USL"
    if any(k in tok for k in ("lsl", "lower", "low", "min")):
        return "LSL"
    return "Target"

_MAX_ISSUES_PER_BUCKET = 25


def _norm_key(text: object) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip()).casefold()


def _norm_sheet_name(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip()).casefold()


def _norm_anchor_label(text: object) -> str:
    s = re.sub(r"\s+", " ", str(text or "").strip()).casefold()
    return s.rstrip(":").strip()


def _col_letter(idx_1based: int) -> str:
    if idx_1based < 1:
        return "?"
    chars: list[str] = []
    n = idx_1based
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def _to_float_or_none(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        fv = float(val)
        return fv if math.isfinite(fv) else None
    s = str(val).strip()
    if not s or s.upper() in _ERROR_TOKENS:
        return None
    s_clean = s.replace(",", "")
    try:
        fv = float(s_clean)
        return fv if math.isfinite(fv) else None
    except ValueError:
        return None


def _classify_dist_type(dist_type: str) -> str:
    norm = re.sub(r"[^a-z0-9]+", "", str(dist_type or "").casefold())
    if not norm:
        return "double"
    if any(tok in norm for tok in ("singlesideusl", "singleusl", "onesideusl", "onesidedusl", "upperonly", "upperbound")):
        return "single_usl"
    if any(tok in norm for tok in ("singlesidelsl", "singlelsl", "onesidelsl", "onesidedlsl", "loweronly", "lowerbound")):
        return "single_lsl"
    if "single" in norm and "usl" in norm and "lsl" not in norm:
        return "single_usl"
    if "single" in norm and "lsl" in norm and "usl" not in norm:
        return "single_lsl"
    return "double"


def _make_composite_key(dim_no: str, point_no: str) -> str:
    d = normalize_display_text(dim_no)
    p = normalize_display_text(point_no)
    if p and d:
        return f"{d} :: {p}"
    return p or d


def _match_anchor(raw_label: str) -> str | None:
    """Map an Excel cell label to a canonical Rev 7-22 anchor name."""
    s = _norm_anchor_label(raw_label)
    if not s:
        return None
    s_compact = re.sub(r"[.\s_\-]+", "", s)
    if s_compact in {"dimno", "dimnumber", "dim#"} or s in {"dim. no.", "dim. no", "dim no.", "dim no"}:
        return "dim_no"
    if s in {"dimension description", "dim description", "dim. description", "description"}:
        return "description"
    if s in {"dimension type", "dim type", "dim. type"}:
        return "dim_type"
    s_no_paren = re.sub(r"\s*\([^)]*\)\s*", " ", s).strip()
    if s in {"point number", "point no.", "point no", "point #", "point"} or s_no_paren in {"point number", "point no.", "point no", "point #", "point"} or s.startswith("point number"):
        return "point_no"
    if s in {"distribution type", "dist. type", "dist type", "distribution"}:
        return "dist_type"
    if s in {"nominal dim.", "nominal dim", "nominal", "target"}:
        return "nominal"
    if s in {"tol. max. (+)", "tol. max (+)", "tol. max.", "tol. max", "tol max (+)", "tol max", "+tol", "tol+"}:
        return "tol_max"
    if s in {"tol. min. (-)", "tol. min (-)", "tol. min.", "tol. min", "tol min (-)", "tol min", "-tol", "tol-"}:
        return "tol_min"
    if s in {"instrument", "gage", "gauge"}:
        return "instrument"
    if s_compact == "usl":
        return "usl"
    if s_compact == "lsl":
        return "lsl"
    if s_compact in {"stddev", "stdev", "std", "sigma", "samplesd"}:
        return "std_dev"
    if s_compact in {"mean", "avg", "average"}:
        return "mean"
    if s_compact == "cp":
        return "cp"
    if s_compact in {"cpkl", "cpl"}:
        return "cpkl"
    if s_compact in {"cpku", "cpu"}:
        return "cpku"
    if s_compact == "cpk":
        return "cpk"
    if s in {"start point", "start_point", "startpoint"}:
        return "start_point"
    return None


def _is_sentinel_value(fv: float, lsl: float | None, usl: float | None, median_abs: float | None) -> bool:
    af = abs(fv)
    for t in ALWAYS_NUMERIC_SENTINELS:
        if abs(af - t) <= max(1e-6, 1e-9 * t):
            return True
    scale_ok = False
    bounds = [b for b in (lsl, usl) if b is not None and math.isfinite(b)]
    if bounds:
        scale_ok = all(-100.0 <= b <= 100.0 for b in bounds)
    elif median_abs is not None and math.isfinite(median_abs):
        scale_ok = median_abs < 100.0
    if scale_ok:
        for t in SCALE_GUARDED_NUMERIC_SENTINELS:
            if abs(af - t) <= max(1e-6, 1e-9 * t):
                return True
    return False


# ── Core Statistics ───────────────────────────────────────────────────────────

def compute_cpk_stats(
    samples: np.ndarray | Iterable[float],
    lsl: float | None,
    usl: float | None,
    dist_type: str = "",
    *,
    match_excel_min_cpk: bool = False,
) -> CpkStats:
    """Compute Cp, Cpkl, Cpku, Cpk, Ppk (sample std ddof=1), and OOS counts."""
    arr = np.asarray(samples, dtype=np.float64)
    if arr.size > 0:
        arr = arr[np.isfinite(arr)]
    n = int(arr.size)
    if n == 0:
        return CpkStats(0, float("nan"), float("nan"), float("nan"), float("nan"), None, None, None, None, None, 0, 0.0)

    mean = float(np.mean(arr))
    min_val = float(np.min(arr))
    max_val = float(np.max(arr))
    mode = _classify_dist_type(dist_type)

    lsl_v = float(lsl) if lsl is not None and math.isfinite(float(lsl)) else None
    usl_v = float(usl) if usl is not None and math.isfinite(float(usl)) else None

    use_lower = lsl_v is not None and (match_excel_min_cpk or mode != "single_usl")
    use_upper = usl_v is not None and (match_excel_min_cpk or mode != "single_lsl")

    oos_mask = np.zeros(n, dtype=bool)
    if use_lower and lsl_v is not None:
        oos_mask |= arr < lsl_v
    if use_upper and usl_v is not None:
        oos_mask |= arr > usl_v
    oos_count = int(np.count_nonzero(oos_mask))
    oos_pct = (oos_count / n) * 100.0

    if n < 2:
        return CpkStats(n, mean, float("nan"), min_val, max_val, None, None, None, None, None, oos_count, oos_pct)

    std = 0.0 if min_val == max_val else float(np.std(arr, ddof=1))

    cp: float | None = None
    cpkl: float | None = None
    cpku: float | None = None

    if std == 0.0:
        if lsl_v is not None:
            cpkl = math.inf if mean >= lsl_v else 0.0
        if usl_v is not None:
            cpku = math.inf if mean <= usl_v else 0.0
        if use_lower and use_upper and lsl_v is not None and usl_v is not None:
            cp = math.inf if usl_v >= lsl_v else 0.0
    else:
        denom = 3.0 * std
        if lsl_v is not None:
            cpkl = (mean - lsl_v) / denom
        if usl_v is not None:
            cpku = (usl_v - mean) / denom
        if use_lower and use_upper and lsl_v is not None and usl_v is not None:
            cp = (usl_v - lsl_v) / (6.0 * std)

    candidates: list[float] = []
    if use_lower and cpkl is not None:
        candidates.append(cpkl)
    if use_upper and cpku is not None:
        candidates.append(cpku)

    cpk: float | None = min(candidates) if candidates else None
    ppk: float | None = cpk  # Unsubgrouped sample data: overall ddof=1 == within ddof=1

    if not match_excel_min_cpk and mode in {"single_usl", "single_lsl"}:
        cp = None

    return CpkStats(
        n=n,
        mean=mean,
        std=std,
        min_val=min_val,
        max_val=max_val,
        cp=cp,
        cpkl=cpkl,
        cpku=cpku,
        cpk=cpk,
        ppk=ppk,
        oos_count=oos_count,
        oos_pct=oos_pct,
    )


# ── Rev 7-22 Dynamic Anchor Parser ────────────────────────────────────────────

def _read_ws_grid_with_merges(ws, expand_merge_up_to_row: int = 80) -> list[list[object]]:
    """Read worksheet cell values into a 0-based 2D list, expanding merged cells in the header block."""
    max_r = ws.max_row or 0
    max_c = ws.max_column or 0
    if max_r == 0 or max_c == 0:
        return []
    grid: list[list[object]] = [list(row) for row in ws.iter_rows(min_row=1, max_row=max_r, min_col=1, max_col=max_c, values_only=True)]
    if hasattr(ws, "merged_cells") and ws.merged_cells is not None:
        for rng in ws.merged_cells.ranges:
            if rng.min_row > expand_merge_up_to_row:
                continue
            r0 = rng.min_row - 1
            c0 = rng.min_col - 1
            if r0 < 0 or r0 >= len(grid) or c0 < 0 or c0 >= len(grid[r0]):
                continue
            anchor_val = grid[r0][c0]
            if anchor_val is None:
                continue
            end_r = min(rng.max_row, len(grid), expand_merge_up_to_row)
            end_c = min(rng.max_col, max_c)
            for rr in range(r0, end_r):
                row_list = grid[rr]
                for cc in range(c0, end_c):
                    if row_list[cc] is None:
                        row_list[cc] = anchor_val
    return grid


def _find_anchors_in_grid(grid: list[list[object]], max_scan_rows: int = 60) -> tuple[int, dict[str, int]] | None:
    """Locate ``Dim. No.`` label column and all Rev 7-22 anchor row indices (0-based)."""
    scan_rows = min(max_scan_rows, len(grid))
    dim_no_hits: list[tuple[int, int]] = []
    for r_idx in range(scan_rows):
        row = grid[r_idx]
        for c_idx, val in enumerate(row):
            if val is None or isinstance(val, (int, float, bool)):
                continue
            if _match_anchor(str(val)) == "dim_no":
                dim_no_hits.append((r_idx, c_idx))

    if not dim_no_hits:
        return None

    # Choose the dim_no candidate with the most sibling anchors in the same column
    best_score = -1
    best_col = -1
    best_anchors: dict[str, int] = {}
    for r_dim, c_dim in dim_no_hits:
        found: dict[str, int] = {"dim_no": r_dim}
        for r_idx in range(scan_rows):
            if c_dim >= len(grid[r_idx]):
                continue
            val = grid[r_idx][c_dim]
            if val is None or isinstance(val, (int, float, bool)):
                continue
            ak = _match_anchor(str(val))
            if ak and ak not in found:
                found[ak] = r_idx
        score = len(found)
        if score > best_score:
            best_score = score
            best_col = c_dim
            best_anchors = found

    if best_score < 2:
        # Must at least find Dim. No. plus one other template anchor (USL/LSL/Mean/Point Number/Start Point)
        return None

    # Also allow "Start Point" slightly outside exact label_col if it sits in col label_col - 1
    if "start_point" not in best_anchors:
        for r_idx in range(best_anchors["dim_no"], scan_rows):
            for c_idx in range(max(0, best_col - 10), min(best_col + 2, len(grid[r_idx]))):
                val = grid[r_idx][c_idx]
                if isinstance(val, str) and _match_anchor(val) == "start_point":
                    best_anchors["start_point"] = r_idx
                    break
            if "start_point" in best_anchors:
                break

    return best_col, best_anchors


def _parse_rev7_22_sheet(
    grid: list[list[object]],
    sheet_name: str,
    label_col: int,
    anchors: dict[str, int],
) -> tuple[list[FaiSeries], list[HealthIssue]]:
    """Parse one Rev 7-22 formatted worksheet into ``FaiSeries`` objects and ``HealthIssue`` logs."""
    issues: list[HealthIssue] = []
    if not grid:
        return [], issues

    max_cols = max((len(r) for r in grid), default=0)
    data_start_col = label_col + 1

    def _cell(r_idx: int | None, c_idx: int) -> object:
        if r_idx is None or r_idx < 0 or r_idx >= len(grid):
            return None
        row = grid[r_idx]
        return row[c_idx] if 0 <= c_idx < len(row) else None

    def _text(r_idx: int | None, c_idx: int) -> str:
        v = _cell(r_idx, c_idx)
        return "" if v is None else normalize_display_text(v)

    r_dim = anchors.get("dim_no")
    r_desc = anchors.get("description")
    r_type = anchors.get("dim_type")
    r_pt = anchors.get("point_no")
    r_dist = anchors.get("dist_type")
    r_nom = anchors.get("nominal")
    r_tmax = anchors.get("tol_max")
    r_tmin = anchors.get("tol_min")
    r_inst = anchors.get("instrument")
    r_usl = anchors.get("usl")
    r_lsl = anchors.get("lsl")
    r_std = anchors.get("std_dev")
    r_mean = anchors.get("mean")
    r_cpk = anchors.get("cpk")
    r_start = anchors.get("start_point")

    # Determine sample start row (0-based)
    if r_start is not None:
        sample_start_r = r_start + 1
    else:
        max_anchor_r = max(anchors.values())
        sample_start_r = max_anchor_r + 1
        # Search forward for first row with at least one finite numeric value in data cols
        for r_idx in range(max_anchor_r + 1, len(grid)):
            if any(_to_float_or_none(_cell(r_idx, c)) is not None for c in range(data_start_col, max_cols)):
                sample_start_r = r_idx
                break

    # Detect active FAI data columns
    active_cols: list[int] = []
    for c_idx in range(data_start_col, max_cols):
        dim_no = _text(r_dim, c_idx)
        point_no = _text(r_pt, c_idx)
        desc = _text(r_desc, c_idx)
        has_spec = (
            _to_float_or_none(_cell(r_usl, c_idx)) is not None
            or _to_float_or_none(_cell(r_lsl, c_idx)) is not None
        )
        has_samples = any(
            _to_float_or_none(_cell(r, c_idx)) is not None
            for r in range(sample_start_r, min(len(grid), sample_start_r + 25))
        )
        if point_no or desc:
            if not point_no and desc in _ERROR_TOKENS and not has_samples:
                continue
            active_cols.append(c_idx)
        elif dim_no:
            if dim_no in _ERROR_TOKENS and not has_samples:
                continue
            # Ignore unused trailing template columns covered only by a merged Dim. No. cell
            if has_spec or has_samples:
                active_cols.append(c_idx)
        elif has_samples:
            active_cols.append(c_idx)

    if not active_cols:
        issues.append(HealthIssue(
            severity="warning",
            category="empty_data_columns",
            sheet=sheet_name,
            row=(r_dim + 1) if r_dim is not None else None,
            col=label_col + 1,
            fai_key="",
            message=f"No active FAI measurement columns detected to the right of column {_col_letter(label_col + 1)}.",
        ))
        return [], issues

    # Detect metadata & unit ID columns to the left of label_col
    meta_headers: dict[int, str] = {}
    unit_id_col: int | None = None
    row_id_col: int | None = None
    hdr_row_idx = r_start if r_start is not None else (sample_start_r - 1)
    for c_idx in range(0, label_col):
        h_text = _text(hdr_row_idx, c_idx)
        if not h_text and hdr_row_idx > 0:
            h_text = _text(hdr_row_idx - 1, c_idx)
        h_norm = _norm_key(h_text)
        if h_text and h_norm not in _ERROR_TOKENS:
            meta_headers[c_idx] = h_text
            if unit_id_col is None and re.search(
                r"(?:^|[^a-z0-9])(2d\s*barcode|barcode|serial(?:\s*(?:no|num|number))?|unit[\s_]*id|sn)(?:$|[^a-z0-9])",
                h_norm,
            ):
                unit_id_col = c_idx
            elif row_id_col is None and h_norm in {"row", "no", "no.", "index", "#"}:
                row_id_col = c_idx
        else:
            # Check for unnamed month/category column immediately left of label_col (e.g. Vendor B C18)
            sample_strs = [
                _text(r, c_idx)
                for r in range(sample_start_r, min(len(grid), sample_start_r + 50))
            ]
            non_empty_strs = [s for s in sample_strs if s and s.upper() not in _ERROR_TOKENS and _to_float_or_none(s) is None]
            if non_empty_strs:
                if any(s.casefold() in _MONTH_NAMES for s in non_empty_strs):
                    meta_headers[c_idx] = "Month"
                elif c_idx == label_col - 1:
                    meta_headers[c_idx] = f"Meta_{_col_letter(c_idx + 1)}"

    # Forward-fill dim_no in case a workbook didn't use Excel merge metadata
    last_dim_no = ""
    col_specs: dict[int, dict[str, object]] = {}
    for c_idx in active_cols:
        dim_no = _text(r_dim, c_idx)
        point_no = _text(r_pt, c_idx)
        if dim_no:
            last_dim_no = dim_no
        elif point_no and last_dim_no:
            dim_no = last_dim_no

        desc = _text(r_desc, c_idx)
        dim_type = _text(r_type, c_idx)
        inst = _text(r_inst, c_idx)
        dist_type = _text(r_dist, c_idx)
        nom = _to_float_or_none(_cell(r_nom, c_idx))
        tmax = _to_float_or_none(_cell(r_tmax, c_idx))
        tmin = _to_float_or_none(_cell(r_tmin, c_idx))
        usl = _to_float_or_none(_cell(r_usl, c_idx))
        lsl = _to_float_or_none(_cell(r_lsl, c_idx))
        if usl is None and nom is not None and tmax is not None:
            usl = nom + tmax
        if lsl is None and nom is not None and tmin is not None:
            lsl = nom + tmin if tmin < 0 else nom - tmin

        excel_mean = _to_float_or_none(_cell(r_mean, c_idx))
        excel_std = _to_float_or_none(_cell(r_std, c_idx))
        excel_cpk = _to_float_or_none(_cell(r_cpk, c_idx))

        raw_key = _make_composite_key(dim_no, point_no)
        if not raw_key:
            raw_key = desc or f"Col_{_col_letter(c_idx + 1)}"

        col_specs[c_idx] = {
            "key": raw_key,
            "dim_no": dim_no,
            "point_no": point_no,
            "description": desc,
            "dim_type": dim_type,
            "instrument": inst,
            "dist_type": dist_type,
            "nominal": nom,
            "lsl": lsl,
            "usl": usl,
            "excel_mean": excel_mean,
            "excel_std": excel_std,
            "excel_cpk": excel_cpk,
        }

    # Ensure unique keys within the same sheet
    seen_keys: dict[str, int] = {}
    for c_idx in active_cols:
        k = str(col_specs[c_idx]["key"])
        nk = _norm_key(k)
        if nk in seen_keys:
            seen_keys[nk] += 1
            col_specs[c_idx]["key"] = f"{k} ({_col_letter(c_idx + 1)})"
        else:
            seen_keys[nk] = 0

    # Pre-scan numeric medians for scale-guarded sentinel detection
    col_medians: dict[int, float | None] = {}
    for c_idx in active_cols:
        vals: list[float] = []
        for r_idx in range(sample_start_r, len(grid)):
            fv = _to_float_or_none(_cell(r_idx, c_idx))
            if fv is not None and abs(fv) not in ALWAYS_NUMERIC_SENTINELS and abs(fv) not in SCALE_GUARDED_NUMERIC_SENTINELS:
                vals.append(abs(fv))
        col_medians[c_idx] = float(np.median(vals)) if vals else None

    # Read sample rows strictly from sample_start_r to end of sheet (skipping completely empty rows)
    samples_by_col: dict[int, list[float]] = {c: [] for c in active_cols}
    uids_by_col: dict[int, list[str]] = {c: [] for c in active_cols}
    meta_by_col: dict[int, dict[str, list[str]]] = {c: {name: [] for name in meta_headers.values()} for c in active_cols}
    bucket_counts: dict[tuple[str, str], int] = {}
    suppressed_counts: dict[tuple[str, str], int] = {}

    def _log_issue(severity: str, category: str, r_idx: int, c_idx: int, fai_key: str, message: str) -> None:
        bkey = (category, fai_key)
        cnt = bucket_counts.get(bkey, 0)
        if cnt < _MAX_ISSUES_PER_BUCKET:
            issues.append(HealthIssue(severity, category, sheet_name, r_idx + 1, c_idx + 1, fai_key, message))
            bucket_counts[bkey] = cnt + 1
        else:
            suppressed_counts[bkey] = suppressed_counts.get(bkey, 0) + 1

    for r_idx in range(sample_start_r, len(grid)):
        # Check whether the row is completely empty
        any_data = any(
            _cell(r_idx, c) is not None and str(_cell(r_idx, c)).strip() != ""
            for c in active_cols
        )
        any_meta = any(
            _cell(r_idx, c) is not None and str(_cell(r_idx, c)).strip() != ""
            for c in meta_headers
        )
        label_cell = _cell(r_idx, label_col)
        has_label = label_cell is not None and str(label_cell).strip() != ""
        if not any_data and not any_meta and not has_label:
            continue

        # Build unit ID for this row
        if unit_id_col is not None:
            uid_raw = _text(r_idx, unit_id_col)
            uid = uid_raw if uid_raw else f"Row {r_idx + 1}"
        elif row_id_col is not None:
            rid_raw = _text(r_idx, row_id_col)
            uid = f"Row {rid_raw}" if rid_raw else f"Row {r_idx + 1}"
        else:
            uid = f"Row {r_idx + 1}"

        # Skip pre-numbered empty template rows and footer note rows with no measurements
        if not any_data:
            if unit_id_col is None or not _text(r_idx, unit_id_col):
                continue

        row_meta_vals = {name: _text(r_idx, mc) for mc, name in meta_headers.items()}

        for c_idx in active_cols:
            spec = col_specs[c_idx]
            fkey = str(spec["key"])
            lsl_v = spec["lsl"] if isinstance(spec["lsl"], float) else None
            usl_v = spec["usl"] if isinstance(spec["usl"], float) else None
            raw_v = _cell(r_idx, c_idx)

            if raw_v is None or (isinstance(raw_v, str) and not raw_v.strip()):
                _log_issue(
                    "warning", "blank_sample", r_idx, c_idx, fkey,
                    f"Blank cell in sample row {r_idx + 1} for '{fkey}' (unit '{uid}').",
                )
                continue

            if isinstance(raw_v, bool):
                _log_issue(
                    "warning", "non_numeric", r_idx, c_idx, fkey,
                    f"Boolean value '{raw_v}' ignored in numeric sample row {r_idx + 1}.",
                )
                continue

            if isinstance(raw_v, (int, float)):
                fv = float(raw_v)
                if not math.isfinite(fv):
                    _log_issue(
                        "warning", "non_finite", r_idx, c_idx, fkey,
                        f"Non-finite numeric value '{raw_v}' ignored in row {r_idx + 1}.",
                    )
                    continue
                if _is_sentinel_value(fv, lsl_v, usl_v, col_medians[c_idx]):
                    _log_issue(
                        "warning", "sentinel_value", r_idx, c_idx, fkey,
                        f"Sentinel value '{raw_v}' scrubbed from row {r_idx + 1}.",
                    )
                    continue
                samples_by_col[c_idx].append(fv)
                uids_by_col[c_idx].append(uid)
                for mname, mval in row_meta_vals.items():
                    meta_by_col[c_idx][mname].append(mval)
                continue

            s_raw = str(raw_v).strip()
            s_up = s_raw.upper()
            if s_up.startswith("#") or s_up in _ERROR_TOKENS:
                cat = "excel_error" if s_up.startswith("#") else "non_numeric"
                _log_issue(
                    "warning", cat, r_idx, c_idx, fkey,
                    f"Error/placeholder token '{s_raw}' ignored in row {r_idx + 1}.",
                )
                continue

            fv = _to_float_or_none(s_raw)
            if fv is not None:
                if _is_sentinel_value(fv, lsl_v, usl_v, col_medians[c_idx]):
                    _log_issue(
                        "warning", "sentinel_value", r_idx, c_idx, fkey,
                        f"Sentinel value '{s_raw}' scrubbed from row {r_idx + 1}.",
                    )
                    continue
                samples_by_col[c_idx].append(fv)
                uids_by_col[c_idx].append(uid)
                for mname, mval in row_meta_vals.items():
                    meta_by_col[c_idx][mname].append(mval)
                _log_issue(
                    "info", "numeric_string", r_idx, c_idx, fkey,
                    f"Parsed text value '{s_raw}' as float in row {r_idx + 1}.",
                )
            else:
                _log_issue(
                    "warning", "non_numeric", r_idx, c_idx, fkey,
                    f"Non-numeric text '{s_raw}' ignored in row {r_idx + 1}.",
                )

    for (cat, fkey), extra in suppressed_counts.items():
        issues.append(HealthIssue(
            severity="info",
            category=f"{cat}_summary",
            sheet=sheet_name,
            row=None,
            col=None,
            fai_key=fkey,
            message=f"… and {extra} more '{cat}' occurrence(s) on '{fkey}' (truncated for readability).",
        ))

    items: list[FaiSeries] = []
    for c_idx in active_cols:
        spec = col_specs[c_idx]
        key = str(spec["key"])
        dist_type = str(spec["dist_type"])
        lsl_v = spec["lsl"] if isinstance(spec["lsl"], float) else None
        usl_v = spec["usl"] if isinstance(spec["usl"], float) else None
        nom_v = spec["nominal"] if isinstance(spec["nominal"], float) else None
        excel_cpk = spec["excel_cpk"] if isinstance(spec["excel_cpk"], float) else None
        excel_mean = spec["excel_mean"] if isinstance(spec["excel_mean"], float) else None
        excel_std = spec["excel_std"] if isinstance(spec["excel_std"], float) else None

        arr = np.asarray(samples_by_col[c_idx], dtype=np.float64)
        item = FaiSeries(
            key=key,
            norm_key=_norm_key(key),
            dim_no=str(spec["dim_no"]),
            point_no=str(spec["point_no"]),
            description=str(spec["description"]),
            dim_type=str(spec["dim_type"]),
            instrument=str(spec["instrument"]),
            dist_type=dist_type,
            nominal=nom_v,
            lsl=lsl_v,
            usl=usl_v,
            samples=arr,
            unit_ids=uids_by_col[c_idx],
            source_sheet=sheet_name,
            excel_cpk=excel_cpk,
            excel_mean=excel_mean,
            excel_std=excel_std,
            extra_meta=meta_by_col[c_idx],
        )
        items.append(item)

        if lsl_v is None and usl_v is None:
            issues.append(HealthIssue(
                severity="warning",
                category="missing_spec",
                sheet=sheet_name,
                row=(r_usl + 1) if r_usl is not None else None,
                col=c_idx + 1,
                fai_key=key,
                message=f"No USL/LSL spec limits found for '{key}'.",
            ))

        # Verify Excel cached Cpk vs true 1-sided Cpku/Cpkl formula discrepancy
        if excel_cpk is not None and arr.size >= 2:
            mode = _classify_dist_type(dist_type)
            stats_true = compute_cpk_stats(arr, lsl_v, usl_v, dist_type, match_excel_min_cpk=False)
            stats_min = compute_cpk_stats(arr, lsl_v, usl_v, dist_type, match_excel_min_cpk=True)
            if mode in {"single_usl", "single_lsl"}:
                true_one = stats_true.cpku if mode == "single_usl" else stats_true.cpkl
                side_lbl = "Cpku" if mode == "single_usl" else "Cpkl"
                if (
                    true_one is not None
                    and math.isfinite(true_one)
                    and stats_min.cpk is not None
                    and math.isfinite(stats_min.cpk)
                    and abs(excel_cpk - true_one) > 0.02
                    and abs(excel_cpk - stats_min.cpk) <= 0.02
                ):
                    issues.append(HealthIssue(
                        severity="warning",
                        category="excel_cpk_formula_mismatch",
                        sheet=sheet_name,
                        row=(r_cpk + 1) if r_cpk is not None else None,
                        col=c_idx + 1,
                        fai_key=key,
                        message=(
                            f"Excel cached Cpk ({excel_cpk:.6f}) differs from true 1-sided {side_lbl} "
                            f"({true_one:.6f}) on {dist_type} '{key}'; Excel formula used "
                            f"MIN(Cpkl, Cpku) = {stats_min.cpk:.6f}. Toggle 'Match Excel MIN(Cpkl, Cpku)' to compare."
                        ),
                    ))
            elif (
                stats_true.cpk is not None
                and math.isfinite(stats_true.cpk)
                and abs(excel_cpk - stats_true.cpk) > 0.05
            ):
                issues.append(HealthIssue(
                    severity="info",
                    category="excel_cpk_diff",
                    sheet=sheet_name,
                    row=(r_cpk + 1) if r_cpk is not None else None,
                    col=c_idx + 1,
                    fai_key=key,
                    message=(
                        f"Excel cached Cpk ({excel_cpk:.6f}) differs from recomputed Cpk ({stats_true.cpk:.6f}) "
                        f"on '{key}' (check filtered rows, cached formula freshness, or std dev mode)."
                    ),
                ))

        if excel_mean is not None and arr.size >= 1:
            comp_mean = float(np.mean(arr))
            if abs(excel_mean - comp_mean) > 1e-3:
                issues.append(HealthIssue(
                    severity="info",
                    category="excel_mean_diff",
                    sheet=sheet_name,
                    row=(r_mean + 1) if r_mean is not None else None,
                    col=c_idx + 1,
                    fai_key=key,
                    message=f"Excel cached Mean ({excel_mean:.6f}) differs from recomputed Mean ({comp_mean:.6f}).",
                ))

    return items, issues


# ── Flat Table Fallback Parser ────────────────────────────────────────────────

def _read_csv_raw_no_header(path: Path) -> pd.DataFrame:
    sep = "\t" if path.suffix.lower() == ".tsv" else ","
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return pd.read_csv(path, sep=sep, header=None, dtype=object, keep_default_na=False, encoding=enc)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(path, sep=sep, header=None, dtype=object, keep_default_na=False, encoding="utf-8", errors="replace")


def _build_unique_headers(header: list[object]) -> list[str]:
    out: list[str] = []
    seen: dict[str, int] = {}
    for idx, val in enumerate(header):
        base = normalize_display_text(val) if (val is not None and not (isinstance(val, float) and math.isnan(val))) else ""
        if not base:
            base = f"Unnamed: {idx}"
        if base in seen:
            seen[base] += 1
            out.append(f"{base}.{seen[base]}")
        else:
            seen[base] = 0
            out.append(base)
    return out


def _detect_flat_header_row(raw: pd.DataFrame, max_scan: int = 30) -> int:
    n_scan = min(max_scan, len(raw.index))
    for r_idx in range(n_scan):
        vals = ["" if pd.isna(v) else normalize_display_text(v) for v in raw.iloc[r_idx].tolist()]
        norm_vals = [re.sub(r"[^a-z0-9]+", "", v.casefold()) for v in vals]
        if any(nv in {"sn", "serialnumber", "serialno", "serial", "unitid", "barcode", "2dbarcode"} for nv in norm_vals):
            return r_idx
    for r_idx in range(n_scan):
        vals = [v for v in raw.iloc[r_idx].tolist() if pd.notna(v) and str(v).strip() != ""]
        if len(vals) >= 2:
            return r_idx
    return 0


def _extract_embedded_limits(
    raw: pd.DataFrame,
    header_idx: int,
    col_names: list[str],
    sn_col_idx: int | None,
) -> tuple[dict[str, dict[str, float]], set[int]]:
    limits: dict[str, dict[str, float]] = {}
    limit_rows: set[int] = set()
    for r_idx in range(header_idx + 1, min(len(raw.index), header_idx + 11)):
        row = raw.iloc[r_idx]
        if sn_col_idx is not None and sn_col_idx < len(row):
            if not _is_non_data_sn_cell(row.iloc[sn_col_idx]):
                continue
        kind: str | None = None
        for val in row.tolist():
            if pd.isna(val):
                continue
            kind = _classify_limit_row_label(str(val))
            if kind is not None:
                break
        if kind is None:
            continue
        limit_rows.add(r_idx)
        for c_idx, cname in enumerate(col_names):
            fv = _to_float_or_none(row.iloc[c_idx])
            if fv is not None:
                limits.setdefault(cname, {})[kind] = fv
    return limits, limit_rows


def _parse_flat_dataframe_to_cpk(
    raw: pd.DataFrame,
    sheet_name: str,
) -> tuple[list[FaiSeries], list[HealthIssue]]:
    issues: list[HealthIssue] = []
    if raw is None or raw.empty:
        return [], issues

    header_idx = _detect_flat_header_row(raw)
    col_names = _build_unique_headers(raw.iloc[header_idx].tolist())
    sn_col_idx: int | None = None
    for i, cname in enumerate(col_names):
        cn = re.sub(r"[^a-z0-9]+", "", cname.casefold())
        if cn in {"sn", "serialnumber", "serialno", "serial", "unitid", "2dbarcode", "barcode"}:
            sn_col_idx = i
            break

    limits, limit_rows = _extract_embedded_limits(raw, header_idx, col_names, sn_col_idx)
    data = raw.iloc[header_idx + 1:].copy()
    if limit_rows:
        data = data.drop(index=[r for r in limit_rows if r in data.index])
    data.columns = col_names
    data = data.reset_index(drop=True)

    cleaned_df, n_clean, by_col = clean_error_measurement_values(data, limits_by_col=limits)
    if n_clean > 0:
        for cname, cnt in by_col.items():
            issues.append(HealthIssue(
                severity="warning",
                category="sentinel_value",
                sheet=sheet_name,
                row=None,
                col=None,
                fai_key=cname,
                message=f"Cleaned {cnt} sentinel/error cell(s) in flat column '{cname}'.",
            ))

    unit_ids_all: list[str]
    if sn_col_idx is not None:
        sn_col_name = col_names[sn_col_idx]
        unit_ids_all = [
            "" if pd.isna(v) else normalize_display_text(v)
            for v in cleaned_df[sn_col_name].tolist()
        ]
    else:
        unit_ids_all = [f"Row {i + 1}" for i in range(len(cleaned_df))]

    items: list[FaiSeries] = []
    for c_idx, cname in enumerate(col_names):
        if c_idx == sn_col_idx or is_excluded_from_cleaning(cname):
            continue
        series = cleaned_df[cname]
        parsed = pd.to_numeric(series, errors="coerce")
        valid_mask = parsed.notna() & np.isfinite(parsed.to_numpy(dtype=np.float64, na_value=np.nan))
        n_non_empty = int(series.dropna().astype(str).str.strip().ne("").sum())
        n_valid = int(valid_mask.sum())
        if n_valid == 0:
            continue
        if n_non_empty > 0 and (n_valid / n_non_empty) < 0.50:
            continue

        arr = parsed.loc[valid_mask].to_numpy(dtype=np.float64)
        uids = [unit_ids_all[i] or f"Row {i + 1}" for i in np.flatnonzero(valid_mask.to_numpy())]
        lim = limits.get(cname, {})
        lsl_v = lim.get("LSL")
        usl_v = lim.get("USL")
        nom_v = lim.get("Target")
        items.append(FaiSeries(
            key=cname,
            norm_key=_norm_key(cname),
            dim_no=cname,
            point_no="",
            description="",
            dim_type="",
            instrument="",
            dist_type="DoubleSides",
            nominal=nom_v,
            lsl=lsl_v,
            usl=usl_v,
            samples=arr,
            unit_ids=uids,
            source_sheet=sheet_name,
        ))
        if lsl_v is None and usl_v is None:
            issues.append(HealthIssue(
                severity="warning",
                category="missing_spec",
                sheet=sheet_name,
                row=None,
                col=c_idx + 1,
                fai_key=cname,
                message=f"No USL/LSL spec limits found for flat column '{cname}'.",
            ))

    return items, issues


# ── Public Workbook Entry Point ───────────────────────────────────────────────

def detect_iqr_outliers(values: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
    """Split finite values into (inliers, outliers, lo_fence, hi_fence) using 1.5*IQR rule."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64), float("nan"), float("nan")
    q1, q3 = np.quantile(arr, [0.25, 0.75])
    iqr = float(q3 - q1)
    lo = float(q1 - 1.5 * iqr)
    hi = float(q3 + 1.5 * iqr)
    out_mask = (arr < lo) | (arr > hi)
    return arr[~out_mask], arr[out_mask], lo, hi


def _resolve_cross_sheet_collisions(items: list[FaiSeries], sheets_loaded: list[str]) -> list[FaiSeries]:
    if len(sheets_loaded) <= 1:
        return items
    sheets_by_norm: dict[str, set[str]] = {}
    for it in items:
        sheets_by_norm.setdefault(it.norm_key, set()).add(_norm_sheet_name(it.source_sheet))
    colliding = {nk for nk, shs in sheets_by_norm.items() if len(shs) > 1}
    if not colliding:
        return items
    for it in items:
        if it.norm_key in colliding:
            tag = normalize_display_text(it.source_sheet)
            it.key = f"[{tag}] {it.key}"
            it.norm_key = _norm_key(it.key)
    return items


def discover_workbook_all_sheets(path: str | Path) -> CpkDataset:
    """Auto-scan all data sheets (Rev 7-22 'Dim. No.' sheets, or flat fallback) in a workbook."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {p}")

    ext = p.suffix.lower()
    if ext in {".csv", ".tsv"}:
        raw = _read_csv_raw_no_header(p)
        items, issues = _parse_flat_dataframe_to_cpk(raw, p.stem)
        return CpkDataset(
            name=p.stem,
            path=str(p),
            sheets_loaded=[p.stem],
            available_sheets=[p.stem],
            items=items,
            issues=issues,
            format_type="flat_csv",
        )

    if ext == ".xls":
        available = fast_excel_sheet_names(p)
        all_items: list[FaiSeries] = []
        all_issues: list[HealthIssue] = []
        loaded: list[str] = []
        for sname in available:
            try:
                raw = fast_read_excel(p, sheet_name=sname, header=None, dtype=object)
                items, issues = _parse_flat_dataframe_to_cpk(raw, sname)
            except Exception as exc:
                all_issues.append(HealthIssue(
                    severity="warning",
                    category="sheet_skipped",
                    sheet=sname,
                    row=None,
                    col=None,
                    fai_key="",
                    message=f"Skipped sheet '{sname}': {exc}",
                ))
                continue
            if items:
                loaded.append(sname)
                all_items.extend(items)
                all_issues.extend(issues)
        all_items = _resolve_cross_sheet_collisions(all_items, loaded)
        return CpkDataset(
            name=p.stem,
            path=str(p),
            sheets_loaded=loaded,
            available_sheets=available,
            items=all_items,
            issues=all_issues,
            format_type="flat_excel",
        )

    wb = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(str(p), data_only=True, read_only=False, keep_links=False)
    except Exception:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(str(p), data_only=True, read_only=True)

    try:
        available = list(wb.sheetnames)
        visible_sheets = [
            s for s in available
            if getattr(wb[s], "sheet_state", "visible") == "visible"
        ]
        hidden_sheets = [s for s in available if s not in visible_sheets]

        def _scan_sheets(sheet_names: list[str]) -> CpkDataset | None:
            rev_items: list[FaiSeries] = []
            rev_issues: list[HealthIssue] = []
            rev_loaded: list[str] = []
            non_rev_sheets: list[str] = []

            # Pass 1: detect & parse every sheet carrying a Rev 7-22 "Dim. No." anchor
            for sname in sheet_names:
                ws = wb[sname]
                try:
                    preview_rows = [
                        list(r)
                        for r in ws.iter_rows(min_row=1, max_row=min(60, ws.max_row or 60), values_only=True)
                    ]
                except Exception:
                    non_rev_sheets.append(sname)
                    continue
                if _find_anchors_in_grid(preview_rows, max_scan_rows=60) is None:
                    non_rev_sheets.append(sname)
                    continue
                grid = _read_ws_grid_with_merges(ws, expand_merge_up_to_row=80)
                found = _find_anchors_in_grid(grid, max_scan_rows=60)
                if found is None:
                    non_rev_sheets.append(sname)
                    continue
                label_col, anchors = found
                items, issues = _parse_rev7_22_sheet(grid, sname, label_col, anchors)
                if items:
                    rev_loaded.append(sname)
                    rev_items.extend(items)
                    rev_issues.extend(issues)

            if rev_items:
                rev_items = _resolve_cross_sheet_collisions(rev_items, rev_loaded)
                return CpkDataset(
                    name=p.stem,
                    path=str(p),
                    sheets_loaded=rev_loaded,
                    available_sheets=available,
                    items=rev_items,
                    issues=rev_issues,
                    format_type="rev7_22",
                )

            # Pass 2: fallback to flat measurement tables if no Rev 7-22 sheets yielded items
            flat_items: list[FaiSeries] = []
            flat_issues: list[HealthIssue] = []
            flat_loaded: list[str] = []
            for sname in non_rev_sheets or sheet_names:
                ws = wb[sname]
                grid = _read_ws_grid_with_merges(ws, expand_merge_up_to_row=80)
                if not grid:
                    continue
                raw = pd.DataFrame(grid, dtype=object)
                items, issues = _parse_flat_dataframe_to_cpk(raw, sname)
                if items:
                    flat_loaded.append(sname)
                    flat_items.extend(items)
                    flat_issues.extend(issues)
                    flat_issues.append(HealthIssue(
                        severity="info",
                        category="format_fallback",
                        sheet=sname,
                        row=None,
                        col=None,
                        fai_key="",
                        message=f"Sheet '{sname}' has no Rev 7-22 'Dim. No.' anchor; parsed as flat measurement table.",
                    ))

            if flat_items:
                flat_items = _resolve_cross_sheet_collisions(flat_items, flat_loaded)
                return CpkDataset(
                    name=p.stem,
                    path=str(p),
                    sheets_loaded=flat_loaded,
                    available_sheets=available,
                    items=flat_items,
                    issues=flat_issues,
                    format_type="flat_excel",
                )
            return None

        ds_vis = _scan_sheets(visible_sheets) if visible_sheets else None
        if ds_vis is not None:
            for hs in hidden_sheets:
                ds_vis.issues.append(HealthIssue(
                    severity="info",
                    category="hidden_sheet_skipped",
                    sheet=hs,
                    row=None,
                    col=None,
                    fai_key="",
                    message=f"Skipped hidden sheet '{hs}' during auto-scan.",
                ))
            return ds_vis

        if hidden_sheets:
            ds_hid = _scan_sheets(hidden_sheets)
            if ds_hid is not None:
                return ds_hid

        return CpkDataset(
            name=p.stem,
            path=str(p),
            sheets_loaded=[],
            available_sheets=available,
            items=[],
            issues=[],
            format_type="flat_excel",
        )
    finally:
        try:
            wb.close()
        except Exception:
            pass


def vendor_slot_label(index: int) -> str:
    """Map 0 -> 'A', 1 -> 'B', ..., 25 -> 'Z', 26 -> 'V27'."""
    if 0 <= index < 26:
        return chr(65 + index)
    return f"V{index + 1}"


def discover_multi_vendor_groups(
    datasets: list[CpkDataset] | list[tuple[str, CpkDataset]],
    *,
    manual_mapping: dict[str, str] | None = None,
) -> list[CpkMultiGroup]:
    """Group FAI/SPC series by (source_sheet, dim_no) across any number of vendors (A, B, C, D...).

    Accepts either ``list[CpkDataset]`` (auto-labeled A, B, C, ...) or
    ``list[tuple[str, CpkDataset]]`` with explicit vendor IDs.
    Optional ``manual_mapping`` maps Vendor B/other item keys onto Vendor A item keys
    (``{key_a: key_b}``) so manually paired items land in the same group.
    """
    labeled: list[tuple[str, CpkDataset]] = []
    for idx, entry in enumerate(datasets):
        if isinstance(entry, tuple) and len(entry) == 2:
            vid, ds = entry
            if ds is not None:
                labeled.append((str(vid), ds))
        elif entry is not None:
            labeled.append((vendor_slot_label(idx), entry))

    if not labeled:
        return []

    total_vendors = len(labeled)
    all_flat_single = (
        total_vendors >= 2
        and all(ds.format_type != "rev7_22" and len(ds.sheets_loaded) <= 1 for _, ds in labeled)
    )
    all_csv = all_flat_single and all(ds.format_type == "flat_csv" for _, ds in labeled)

    # Resolve optional manual_mapping ({key_a: key_b}) onto Vendor A's (sheet_norm, dim_norm) bucket
    manual_target_by_b: dict[str, tuple[tuple[str, str], str, str, str]] = {}
    if manual_mapping and len(labeled) >= 2:
        items_a = {it.key: it for it in labeled[0][1].items}
        for ka, kb in manual_mapping.items():
            it_a = items_a.get(ka)
            if it_a is not None and kb:
                s_raw_a = normalize_display_text(it_a.source_sheet) or it_a.source_sheet
                s_norm_a = "" if all_flat_single else _norm_sheet_name(s_raw_a)
                d_raw_a = (
                    normalize_display_text(it_a.dim_no)
                    or normalize_display_text(it_a.point_no)
                    or normalize_display_text(it_a.key)
                )
                d_norm_a = _norm_key(d_raw_a)
                p_norm_a = _norm_key(normalize_display_text(it_a.point_no)) if normalize_display_text(it_a.point_no) else _norm_key(it_a.key)
                manual_target_by_b[kb] = ((s_norm_a, d_norm_a), s_raw_a, d_raw_a, p_norm_a)

    buckets: dict[tuple[str, str], dict[str, object]] = {}
    manual_pt_override: dict[int, str] = {}
    for v_idx, (vid, ds) in enumerate(labeled):
        for it in ds.items:
            override = manual_target_by_b.get(it.key) if v_idx > 0 else None
            if override is not None:
                gkey, sheet_raw, dim_raw, forced_pt_norm = override
                manual_pt_override[id(it)] = forced_pt_norm
            else:
                sheet_raw = normalize_display_text(it.source_sheet) or it.source_sheet
                sheet_norm = "" if all_flat_single else _norm_sheet_name(sheet_raw)
                dim_raw = (
                    normalize_display_text(it.dim_no)
                    or normalize_display_text(it.point_no)
                    or normalize_display_text(it.key)
                )
                dim_norm = _norm_key(dim_raw)
                gkey = (sheet_norm, dim_norm)
            bucket = buckets.get(gkey)
            if bucket is None:
                bucket = {
                    "dim_no": dim_raw,
                    "source_sheet": sheet_raw,
                    "sheets_seen": [sheet_raw],
                    "points_by_vendor": {},
                    "manual_pt_overrides": {},
                }
                buckets[gkey] = bucket
            else:
                seen: list[str] = bucket["sheets_seen"]  # type: ignore[assignment]
                if sheet_raw and all(_norm_sheet_name(s) != _norm_sheet_name(sheet_raw) for s in seen):
                    seen.append(sheet_raw)
                    bucket["source_sheet"] = "CSV" if all_csv else " / ".join(seen)
            if override is not None:
                m_ov: dict[tuple[str, str], str] = bucket["manual_pt_overrides"]  # type: ignore[assignment]
                m_ov[(vid, it.key)] = override[3]
            pbv: dict[str, list[FaiSeries]] = bucket["points_by_vendor"]  # type: ignore[assignment]
            pbv.setdefault(vid, []).append(it)

    def _pt_norm(it: FaiSeries) -> str:
        forced = manual_pt_override.get(id(it))
        if forced:
            return forced
        p = normalize_display_text(it.point_no)
        return _norm_key(p) if p else _norm_key(it.key)

    ordered_vids = [vid for vid, _ in labeled]
    groups: list[CpkMultiGroup] = []
    for (sheet_norm, dim_norm), bucket in buckets.items():
        pbv: dict[str, list[FaiSeries]] = bucket["points_by_vendor"]  # type: ignore[assignment]
        dim_no = str(bucket["dim_no"])
        src_sheet = str(bucket["source_sheet"])
        present_vids = [v for v in ordered_vids if pbv.get(v)]
        point_sets = [{_pt_norm(it) for it in pbv[v]} for v in present_vids]
        all_keys: set[str] = set().union(*point_sets) if point_sets else set()
        point_count = len(all_keys)
        if len(present_vids) == total_vendors and point_sets:
            paired_count = len(set.intersection(*point_sets))
        elif len(present_vids) >= 2 and point_sets:
            paired_count = len(set.intersection(*point_sets))
        else:
            paired_count = point_count if total_vendors == 1 else 0
        is_multi = point_count > 1
        pt_word = "pts" if point_count != 1 else "pt"
        v_word = "vendor" if total_vendors == 1 else "vendors"
        status = f"{len(present_vids)}/{total_vendors} {v_word} · {paired_count}/{point_count} {pt_word}"
        display_name = f"{dim_no} ({src_sheet} · {point_count} {pt_word})"
        group_id = f"{sheet_norm}::{dim_norm}"
        groups.append(CpkMultiGroup(
            group_id=group_id,
            display_name=display_name,
            dim_no=dim_no,
            source_sheet=src_sheet,
            point_count=point_count,
            is_multi_point=is_multi,
            points_by_vendor={v: list(pbv[v]) for v in present_vids},
            vendor_ids=present_vids,
            total_vendors=total_vendors,
            paired_count=paired_count,
            status=status,
            manual_pt_overrides=dict(bucket["manual_pt_overrides"]),  # type: ignore[arg-type]
        ))

    groups.sort(
        key=lambda g: (
            -len(g.vendor_ids),
            -g.paired_count,
            _norm_sheet_name(g.source_sheet),
            _norm_key(g.dim_no),
        )
    )
    return groups


# ── Vendor Comparison & Export ────────────────────────────────────────────────

def _issues_to_df(issues: list[HealthIssue]) -> pd.DataFrame:
    return pd.DataFrame([
        {
            "Severity": iss.severity,
            "Category": iss.category,
            "Sheet": iss.sheet,
            "Row": iss.row,
            "Col": _col_letter(iss.col) if iss.col else "",
            "FAI Key": iss.fai_key,
            "Message": iss.message,
        }
        for iss in issues
    ])


def compute_multi_vendor_summary_rows(
    vendors: list[tuple[str, CpkDataset]],
    groups: list[CpkMultiGroup],
    *,
    cpk_target: float = 1.33,
    match_excel_min_cpk: bool = False,
) -> pd.DataFrame:
    """Build a tabular multi-vendor CPK comparison DataFrame across any number of vendors."""
    vids = [vid for vid, _ in vendors]
    recs: list[dict[str, object]] = []
    warn_thresh = max(float(cpk_target) + 0.34, 1.67)

    def _pt_norm(g: CpkMultiGroup, vid: str, it: FaiSeries) -> str:
        forced = g.manual_pt_overrides.get((vid, it.key))
        if forced:
            return forced
        p = normalize_display_text(it.point_no)
        return _norm_key(p) if p else _norm_key(it.key)

    for g in groups:
        pt_order: list[str] = []
        pt_map_by_vid: dict[str, dict[str, FaiSeries]] = {}
        pt_label_map: dict[str, str] = {}
        for vid in vids:
            items = g.points_by_vendor.get(vid, [])
            m: dict[str, FaiSeries] = {}
            for it in items:
                pk = _pt_norm(g, vid, it)
                if pk in m:
                    alt_pk = _norm_key(it.key)
                    suffix = 2
                    while alt_pk in m:
                        alt_pk = f"{_norm_key(it.key)}#{suffix}"
                        suffix += 1
                    pk = alt_pk
                m[pk] = it
                if pk not in pt_label_map:
                    pt_order.append(pk)
                    pt_label_map[pk] = normalize_display_text(it.point_no) or normalize_display_text(it.dim_no) or it.key
            pt_map_by_vid[vid] = m

        for pk in pt_order:
            refs = [pt_map_by_vid[v][pk] for v in vids if pk in pt_map_by_vid[v]]
            if not refs:
                continue
            ref = refs[0]
            lsl = next((r.lsl for r in refs if r.lsl is not None), None)
            nom = next((r.nominal for r in refs if r.nominal is not None), None)
            usl = next((r.usl for r in refs if r.usl is not None), None)
            dist_type = next((r.dist_type for r in refs if r.dist_type), "")
            tol = (usl - lsl) if (lsl is not None and usl is not None and usl > lsl) else None
            pt_lbl = pt_label_map[pk]
            row: dict[str, object] = {
                "Group": g.dim_no,
                "Point": pt_lbl,
                "FAI Key": f"{g.dim_no} :: {pt_lbl}" if pt_lbl and pt_lbl != g.dim_no else g.dim_no,
                "Source Sheet": g.source_sheet,
                "Description": ref.description,
                "Dist Type": dist_type,
                "LSL": lsl,
                "Nominal": nom,
                "USL": usl,
                "Tol": tol,
            }
            cpks: list[float] = []
            total_oos = 0
            present = 0
            for vid in vids:
                it = pt_map_by_vid[vid].get(pk)
                if it is None:
                    row[f"N ({vid})"] = None
                    row[f"Mean ({vid})"] = None
                    row[f"Std ({vid})"] = None
                    row[f"Cpk ({vid})"] = None
                    row[f"OOS ({vid})"] = None
                    row[f"OOS% ({vid})"] = None
                    row[f"Out ({vid})"] = None
                    continue
                present += 1
                st = compute_cpk_stats(it.samples, lsl, usl, dist_type, match_excel_min_cpk=match_excel_min_cpk)
                _, outliers, _, _ = detect_iqr_outliers(it.samples)
                row[f"N ({vid})"] = st.n
                row[f"Mean ({vid})"] = st.mean if math.isfinite(st.mean) else None
                row[f"Std ({vid})"] = st.std if math.isfinite(st.std) else None
                row[f"Cpk ({vid})"] = st.cpk
                row[f"OOS ({vid})"] = st.oos_count
                row[f"OOS% ({vid})"] = st.oos_pct
                row[f"Out ({vid})"] = int(outliers.size)
                total_oos += st.oos_count
                if st.cpk is not None and math.isfinite(st.cpk):
                    cpks.append(st.cpk)

            if len(vids) > 1 and present < len(vids):
                risk = "Partial" if present >= 2 else "Unpaired"
            elif lsl is None and usl is None and not cpks:
                risk = "No Spec"
            elif total_oos > 0 or (cpks and min(cpks) < float(cpk_target)):
                risk = "Critical"
            elif cpks and min(cpks) < warn_thresh:
                risk = "Warning"
            elif cpks:
                risk = "OK"
            else:
                risk = "No Spec"
            row["Vendors Present"] = f"{present}/{len(vids)}"
            row["Risk"] = risk
            recs.append(row)
    return pd.DataFrame(recs)


def export_multi_vendor_cpk_comparison(
    vendors: list[tuple[str, CpkDataset]],
    groups: list[CpkMultiGroup],
    issues: list[HealthIssue],
    output_path: str | Path,
    *,
    cpk_target: float = 1.33,
    match_excel_min_cpk: bool = False,
) -> Path:
    """Export Multi-Vendor CPK Comparison matrix (A, B, C, D...) to `.xlsx` or `.csv`."""
    p = Path(output_path)
    df_cmp = compute_multi_vendor_summary_rows(
        vendors, groups, cpk_target=cpk_target, match_excel_min_cpk=match_excel_min_cpk
    )
    if p.suffix.lower() == ".csv":
        df_cmp.to_csv(p, index=False, encoding="utf-8-sig")
        return p

    if p.suffix.lower() not in {".xlsx", ".xlsm"}:
        p = p.with_suffix(".xlsx")
    df_issues = _issues_to_df(issues)
    df_formulas = pd.DataFrame([
        {"Metric": "Sample Std Dev (s)", "Formula": "sqrt(sum((x_i - mean)^2) / (n - 1))  [ddof=1, matches Excel STDEV]", "Notes": "Requires n >= 2"},
        {"Metric": "Cp", "Formula": "(USL - LSL) / (6 * s)", "Notes": "Double-sided specs only"},
        {"Metric": "Cpkl", "Formula": "(mean - LSL) / (3 * s)", "Notes": "Lower capability index"},
        {"Metric": "Cpku", "Formula": "(USL - mean) / (3 * s)", "Notes": "Upper capability index"},
        {"Metric": "Cpk (DoubleSides)", "Formula": "min(Cpkl, Cpku)", "Notes": "Standard two-sided capability"},
        {"Metric": "Cpk (SingleSide-USL)", "Formula": "Cpku", "Notes": "Uses min(Cpkl, Cpku) when Match Excel MIN is checked"},
        {"Metric": "Cpk (SingleSide-LSL)", "Formula": "Cpkl", "Notes": "Uses min(Cpkl, Cpku) when Match Excel MIN is checked"},
        {"Metric": "Outlier (IQR)", "Formula": "x < Q1 - 1.5*IQR or x > Q3 + 1.5*IQR", "Notes": "Matches JMP Box Plot outliers"},
    ])
    with pd.ExcelWriter(p, engine="openpyxl") as writer:
        df_cmp.to_excel(writer, sheet_name="Comparison", index=False)
        df_issues.to_excel(writer, sheet_name="Data Health Log", index=False)
        df_formulas.to_excel(writer, sheet_name="Formulas", index=False)
    return p


# ── FA Units Quick Check Engine ───────────────────────────────────────────────

# ── Batch FA Units Line Analyzer Engine (v3.6.0 Round 3) ──────────────────────

_SN_EXACT_NORMS = frozenset({
    "sn", "serialnumber", "serialno", "serial", "unitid", "unitsn",
    "2dbarcode", "barcode", "mlbserial", "dutsn", "modulesn",
})
_SN_WORD_RE = re.compile(
    r"\b(sn|serial\s*(?:no|num|number)?|unit\s*(?:id|sn)|2d\s*barcode|barcode|dut\s*sn)\b",
    re.IGNORECASE,
)

_TS_EXACT_PRIORITY = (
    "starttime", "endtime", "transdatetime", "inputdatetime",
    "testtime", "measuretime", "measurementtime", "timestamp",
    "datetime", "createdat", "testedat", "testdate", "measuredate",
    "time", "date",
)
_TS_WORD_RE = re.compile(
    r"(?:^|[_\s\-])(start[_\s\-]?time|end[_\s\-]?time|trans[_\s\-]?date(?:[_\s\-]?time)?|"
    r"input[_\s\-]?date(?:[_\s\-]?time)?|test[_\s\-]?time|measure(?:ment)?[_\s\-]?time|"
    r"time[_\s\-]?stamp|date[_\s\-]?time)(?:$|[_\s\-])",
    re.IGNORECASE,
)
_META_NUM_NORMS = frozenset({
    "row", "index", "idx", "id", "line", "year", "month", "day", "hour", "minute",
    "second", "slot", "nest", "cavity", "fixture", "config", "build", "site",
    "stationid", "errorcode", "errcode", "pass", "fail", "count", "version", "rev",
    "testtime", "starttime", "endtime", "timestamp", "datetime", "date", "time",
    "transdatetime", "inputdatetime", "measuretime", "measurementtime",
})


def _detect_sn_column_strict(cols: list[str]) -> str:
    """Word-boundary-safe SN column detector (never matches 'Snapshot', 'Snippet', etc.)."""
    for c in cols:
        cn = re.sub(r"[^a-z0-9]+", "", str(c).casefold())
        if cn in _SN_EXACT_NORMS:
            return c
    for c in cols:
        if _SN_WORD_RE.search(str(c)):
            return c
    return ""


_TS_FORMATS = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %I:%M:%S.%f %p",
    "%Y/%m/%d %I:%M:%S %p",
    "%Y/%m/%d %I:%M %p",
    "%Y/%m/%d %H:%M:%S.%f",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y-%m-%d %I:%M:%S %p",
    "%Y-%m-%d %I:%M %p",
    "%m/%d/%Y %I:%M:%S.%f %p",
    "%m/%d/%Y %H:%M:%S",
    "%m/%d/%Y %H:%M",
    "%m/%d/%Y %I:%M:%S %p",
    "%m/%d/%Y %I:%M %p",
    "%m/%d/%Y",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
    "%d-%b-%Y %H:%M:%S",
    "%d-%b-%Y %H:%M",
    "%d-%b-%Y",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y%m%d_%H%M%S",
    "%Y%m%d%H%M%S",
    "%Y%m%d",
)
_EXCEL_EPOCH = datetime(1899, 12, 30)


def _parse_single_datetime(val: object) -> datetime | None:
    """Parse one cell into a naive Python datetime (immune to pandas Py 3.15 datetime segfaults)."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        dt = val.to_pydatetime()
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    if val is pd.NaT:
        return None
    if isinstance(val, datetime):
        return val.replace(tzinfo=None) if val.tzinfo is not None else val
    if isinstance(val, _date_cls):
        return datetime(val.year, val.month, val.day)
    if isinstance(val, (int, float)):
        fv = float(val)
        if math.isfinite(fv) and 30000.0 <= fv <= 70000.0:
            try:
                return _EXCEL_EPOCH + timedelta(days=fv)
            except Exception:
                return None
        return None
    s = str(val).strip()
    if not s or s.casefold() in {"nan", "nat", "none", "null", "n/a", "#n/a"}:
        return None
    # Strip trailing 'Z' or timezone offset for ISO strings
    s_iso = s[:-1] if s.endswith("Z") else s
    try:
        dt = datetime.fromisoformat(s_iso)
        return dt.replace(tzinfo=None) if dt.tzinfo is not None else dt
    except ValueError:
        pass
    for fmt in _TS_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    # Numeric Excel serial passed as string
    try:
        fv = float(s)
        if math.isfinite(fv) and 30000.0 <= fv <= 70000.0:
            return _EXCEL_EPOCH + timedelta(days=fv)
    except ValueError:
        pass
    return None


def _parse_timestamp_values(series: pd.Series) -> list[datetime | None]:
    """Parse a Series of timestamps into pure Python naive datetime objects."""
    return [_parse_single_datetime(v) for v in series.tolist()]


def _detect_timestamp_series(df: pd.DataFrame) -> tuple[list[datetime | None] | None, str]:
    """Return (list of naive datetime|None, source column label) or (None, '')."""
    cols = [str(c) for c in df.columns]
    norm_map = {c: re.sub(r"[^a-z0-9]+", "", c.casefold()) for c in cols}

    for target in _TS_EXACT_PRIORITY:
        for c in cols:
            if norm_map[c] == target:
                if target in {"date", "time"}:
                    continue
                parsed = _parse_timestamp_values(df[c])
                if any(dt is not None for dt in parsed):
                    return parsed, c

    date_col = next((c for c in cols if norm_map[c] in {"date", "testdate", "measuredate"}), "")
    time_col = next((c for c in cols if norm_map[c] in {"time", "testtime", "measuretime"}), "")
    if date_col and time_col:
        combined: list[datetime | None] = []
        for d, t in zip(df[date_col].tolist(), df[time_col].tolist()):
            # Handle native openpyxl/pandas datetime/date + time objects cleanly
            d_dt = d if isinstance(d, (datetime, _date_cls, pd.Timestamp)) else None
            t_obj = t if isinstance(t, (_time_cls, datetime)) else None
            if d_dt is not None and t_obj is not None and not pd.isna(d_dt):
                base_d = d_dt.to_pydatetime() if isinstance(d_dt, pd.Timestamp) else d_dt
                t_val = t_obj.time() if isinstance(t_obj, datetime) else t_obj
                combined.append(datetime(base_d.year, base_d.month, base_d.day, t_val.hour, t_val.minute, t_val.second, t_val.microsecond))
                continue
            d_s = "" if (d is None or (isinstance(d, float) and math.isnan(d))) else str(d).strip()
            if isinstance(d, datetime) or isinstance(d, pd.Timestamp):
                d_s = d.strftime("%Y-%m-%d")
            t_s = "" if (t is None or (isinstance(t, float) and math.isnan(t))) else str(t).strip()
            dt_val = _parse_single_datetime(f"{d_s} {t_s}".strip())
            if dt_val is None and d_dt is not None:
                dt_val = _parse_single_datetime(d_dt)
            combined.append(dt_val)
        if any(dt is not None for dt in combined):
            return combined, f"{date_col}+{time_col}"
    if date_col:
        parsed = _parse_timestamp_values(df[date_col])
        if any(dt is not None for dt in parsed):
            return parsed, date_col
    if time_col:
        parsed = _parse_timestamp_values(df[time_col])
        if any(dt is not None for dt in parsed):
            return parsed, time_col

    for c in cols:
        if _TS_WORD_RE.search(c):
            parsed = _parse_timestamp_values(df[c])
            if any(dt is not None for dt in parsed):
                return parsed, c
    return None, ""


def _short_file_tag(file_path: Path, max_len: int = 20) -> str:
    stem = normalize_display_text(file_path.stem) or file_path.stem
    if len(stem) <= max_len:
        return stem
    return stem[: max_len - 1].rstrip() + "…"


def _has_spec_bounds(cols: list[str], limits_by_col: dict[str, dict[str, float]]) -> bool:
    for c in cols:
        lim = limits_by_col.get(c)
        if lim and (lim.get("LSL") is not None or lim.get("USL") is not None):
            return True
    return False


def _format_fa_group_label(name: str, cols: list[str], limits_by_col: dict[str, dict[str, float]]) -> str:
    n = len(cols)
    base = f"{name} ({n} pt{'s' if n != 1 else ''})"
    if _has_spec_bounds(cols, limits_by_col):
        return f"{base} [spec]"
    return base


def _split_leftover_fa_columns(
    leftover: list[str],
    limits_by_col: dict[str, dict[str, float]],
) -> list[FaMetricGroup]:
    """Sub-group leftover columns (e.g. 41Front/41Left/41Rear/41Right -> 41*, 31_X/31_Y -> 31_*)."""
    if not leftover:
        return []

    def _subset_limits(cols: list[str]) -> dict[str, dict[str, float]]:
        return {c: dict(limits_by_col[c]) for c in cols if c in limits_by_col}

    groups: list[FaMetricGroup] = []
    remaining: list[str] = list(leftover)

    # Pass A: Underscore prefix grouping (<prefix>_<station>, e.g. 41_Front, 41_Left)
    by_pre: dict[str, list[tuple[str, str]]] = {}
    for c in remaining:
        if "_" in c:
            head, tail = c.split("_", 1)
            if head.strip() and tail.strip():
                by_pre.setdefault(head.strip(), []).append((c, tail.strip()))
    used: set[str] = set()
    for pre, pairs in sorted(by_pre.items(), key=lambda kv: kv[0].casefold()):
        if len(pairs) >= 2:
            cols_f = [p[0] for p in pairs]
            lbls_f = [p[1] for p in pairs]
            used.update(cols_f)
            groups.append(FaMetricGroup(
                group_id=f"pre::{pre}",
                label=_format_fa_group_label(f"{pre}_*", cols_f, limits_by_col),
                columns=cols_f,
                station_labels=lbls_f,
                limits_by_col=_subset_limits(cols_f),
            ))
    remaining = [c for c in remaining if c not in used]

    # Pass A2: Shared underscore suffix (<station>_<family>, e.g. A_Gap, B_Gap -> Gap)
    by_suf: dict[str, list[tuple[str, str]]] = {}
    for c in remaining:
        if "_" in c:
            head, tail = c.split("_", 1)
            if head.strip() and tail.strip():
                by_suf.setdefault(tail.strip(), []).append((c, head.strip()))
    used_suf: set[str] = set()
    for suf, pairs in sorted(by_suf.items(), key=lambda kv: kv[0].casefold()):
        if len(pairs) >= 2:
            cols_f = [p[0] for p in pairs]
            lbls_f = [p[1] for p in pairs]
            used_suf.update(cols_f)
            groups.append(FaMetricGroup(
                group_id=f"suf::{suf}",
                label=_format_fa_group_label(suf, cols_f, limits_by_col),
                columns=cols_f,
                station_labels=lbls_f,
                limits_by_col=_subset_limits(cols_f),
            ))
    remaining = [c for c in remaining if c not in used_suf]

    # Pass B: Leading numeric group prefix (e.g. 41Front, 41 LEFT, 41 RIGHT -> 41*)
    num_re = re.compile(r"^(\d{2,})\s*([A-Za-z][A-Za-z0-9_.\-]*)$")
    by_num: dict[str, list[tuple[str, str]]] = {}
    for c in remaining:
        m = num_re.match(c.strip())
        if m:
            by_num.setdefault(m.group(1), []).append((c, m.group(2)))
    used_num: set[str] = set()
    for num_p, pairs in sorted(by_num.items(), key=lambda kv: kv[0]):
        if len(pairs) >= 2:
            cols_f = [p[0] for p in pairs]
            lbls_f = [p[1] for p in pairs]
            used_num.update(cols_f)
            groups.append(FaMetricGroup(
                group_id=f"num::{num_p}",
                label=_format_fa_group_label(f"{num_p}*", cols_f, limits_by_col),
                columns=cols_f,
                station_labels=lbls_f,
                limits_by_col=_subset_limits(cols_f),
            ))
    remaining = [c for c in remaining if c not in used_num]

    # Pass C: Leading alpha token before digits/separator (e.g. Gap1, Gap2 -> Gap*, FlatA/FlatB if len>=3)
    alpha_re = re.compile(r"^([A-Za-z]{2,})[\s.\-_]*(\d+[A-Za-z0-9_.\-]*)$")
    by_alpha: dict[str, list[tuple[str, str]]] = {}
    for c in remaining:
        m = alpha_re.match(c.strip())
        if m:
            by_alpha.setdefault(m.group(1), []).append((c, c.strip()))
    used_alpha: set[str] = set()
    for ap, pairs in sorted(by_alpha.items(), key=lambda kv: kv[0].casefold()):
        if len(pairs) >= 2:
            cols_f = [p[0] for p in pairs]
            lbls_f = [p[1] for p in pairs]
            used_alpha.update(cols_f)
            groups.append(FaMetricGroup(
                group_id=f"alpha::{ap}",
                label=_format_fa_group_label(f"{ap}*", cols_f, limits_by_col),
                columns=cols_f,
                station_labels=lbls_f,
                limits_by_col=_subset_limits(cols_f),
            ))
    remaining = [c for c in remaining if c not in used_alpha]

    if remaining:
        groups.append(FaMetricGroup(
            group_id="other::misc",
            label=_format_fa_group_label("Other", remaining, limits_by_col),
            columns=remaining,
            station_labels=list(remaining),
            limits_by_col=_subset_limits(remaining),
        ))
    return groups


def _rank_fa_group(mg: FaMetricGroup, limits_by_col: dict[str, dict[str, float]]) -> tuple[int, int, str]:
    """Rank spec'd groups first, prioritizing Offset/Delta/Shift/Gap/Diff/Err for FA triage."""
    nl = mg.label.casefold()
    has_sp = 0 if _has_spec_bounds(mg.columns, limits_by_col) else 1
    if mg.group_id == "other::misc":
        return (has_sp, 99, nl)
    for idx, tok in enumerate(("offset", "delta", "shift", "gap", "diff", "err")):
        if tok in nl:
            return (has_sp, idx, nl)
    return (has_sp, 50, nl)


def filter_fa_columns_group(
    batch: FaBatchData,
    query: str,
    selected_cols: list[str] | None = None,
) -> FaMetricGroup | None:
    """Build an ad-hoc FaMetricGroup from a column keyword filter or explicit checklist selection."""
    if selected_cols is not None:
        cols = [c for c in batch.all_meas_cols if c in set(selected_cols)]
        gid = "custom::" + "|".join(cols)
        name = "Selected"
    else:
        q = str(query or "").strip().casefold()
        if not q:
            return None
        terms = [t for t in q.split() if t]
        cols = [c for c in batch.all_meas_cols if all(t in c.casefold() for t in terms)]
        gid = f"filter::{q}"
        name = f"Filter: {str(query).strip()}"
    if not cols:
        return None
    lims = {c: dict(batch.limits_by_col[c]) for c in cols if c in batch.limits_by_col}
    return FaMetricGroup(
        group_id=gid,
        label=_format_fa_group_label(name, cols, batch.limits_by_col),
        columns=cols,
        station_labels=list(cols),
        limits_by_col=lims,
    )


def _discover_fa_metric_groups(
    meas_cols: list[str],
    limits_by_col: dict[str, dict[str, float]],
) -> list[FaMetricGroup]:
    """Group measurement columns into selectable metric families (e.g. Offset, Gap, 41*, TC_Raw, TP_Raw)."""
    if not meas_cols:
        return []

    def _subset_limits(cols: list[str]) -> dict[str, dict[str, float]]:
        return {c: dict(limits_by_col[c]) for c in cols if c in limits_by_col}

    # Strategy 1: Split on FIRST '_' for Insight-style '<station>_<metric_family>' (e.g. 31AA_Offset, 31AA_TC_Raw)
    by_suffix: dict[str, list[tuple[str, str]]] = {}
    for c in meas_cols:
        if "_" in c:
            head, tail = c.split("_", 1)
            if head.strip() and tail.strip():
                by_suffix.setdefault(tail.strip(), []).append((c, head.strip()))
    multi_suffixes = {k: v for k, v in by_suffix.items() if len(v) >= 2}
    if len(multi_suffixes) >= 2:
        groups: list[FaMetricGroup] = []
        used_cols: set[str] = set()
        for fam in sorted(multi_suffixes.keys(), key=lambda s: s.casefold()):
            pairs = multi_suffixes[fam]
            cols_f = [p[0] for p in pairs]
            lbls_f = [p[1] for p in pairs]
            used_cols.update(cols_f)
            groups.append(FaMetricGroup(
                group_id=f"suf::{fam}",
                label=_format_fa_group_label(fam, cols_f, limits_by_col),
                columns=cols_f,
                station_labels=lbls_f,
                limits_by_col=_subset_limits(cols_f),
            ))
        leftover = [c for c in meas_cols if c not in used_cols]
        groups.extend(_split_leftover_fa_columns(leftover, limits_by_col))
        groups.sort(key=lambda mg: _rank_fa_group(mg, limits_by_col))
        if len(groups) > 1:
            return groups

    # Strategy 2: Split on LAST '_' for '<metric_family>_<station>' (e.g. DH2TC_GAP_P1, DH2TC_GAP_P2)
    by_prefix: dict[str, list[tuple[str, str]]] = {}
    for c in meas_cols:
        if "_" in c:
            head, tail = c.rsplit("_", 1)
            if head.strip() and tail.strip():
                by_prefix.setdefault(head.strip(), []).append((c, tail.strip()))
    multi_prefixes = {k: v for k, v in by_prefix.items() if len(v) >= 2}
    if len(multi_prefixes) >= 2:
        groups = []
        used_cols = set()
        for fam in sorted(multi_prefixes.keys(), key=lambda s: s.casefold()):
            pairs = multi_prefixes[fam]
            cols_f = [p[0] for p in pairs]
            lbls_f = [p[1] for p in pairs]
            used_cols.update(cols_f)
            groups.append(FaMetricGroup(
                group_id=f"pre::{fam}",
                label=_format_fa_group_label(fam, cols_f, limits_by_col),
                columns=cols_f,
                station_labels=lbls_f,
                limits_by_col=_subset_limits(cols_f),
            ))
        leftover = [c for c in meas_cols if c not in used_cols]
        groups.extend(_split_leftover_fa_columns(leftover, limits_by_col))
        groups.sort(key=lambda mg: _rank_fa_group(mg, limits_by_col))
        if len(groups) > 1:
            return groups

    # Strategy 3: Numeric/alpha prefix grouping for flat column names without underscores (e.g. 41Front, 41Left)
    split_flat = _split_leftover_fa_columns(meas_cols, limits_by_col)
    if len(split_flat) > 1:
        split_flat.sort(key=lambda mg: _rank_fa_group(mg, limits_by_col))
        return split_flat

    # Homogeneous flat measurement columns -> single "All Stations" group
    return [FaMetricGroup(
        group_id="all",
        label=_format_fa_group_label("All Stations", meas_cols, limits_by_col),
        columns=list(meas_cols),
        station_labels=list(meas_cols),
        limits_by_col=_subset_limits(meas_cols),
    )]


def _parse_single_fa_sheet_for_batch(
    raw: pd.DataFrame,
    file_path: Path,
    sheet_name: str,
    file_idx: int,
    file_mtime: datetime,
) -> tuple[list[FaUnitRun], list[str], dict[str, dict[str, float]], list[HealthIssue]]:
    """Parse one raw sheet (header=None) into FaUnitRun rows, preserving timestamps & limits."""
    issues: list[HealthIssue] = []
    if raw is None or raw.empty or raw.shape[1] < 2:
        return [], [], {}, issues

    header_idx = _detect_flat_header_row(raw)
    col_names = _build_unique_headers(raw.iloc[header_idx].tolist())
    sn_col = _detect_sn_column_strict(col_names)
    sn_idx = col_names.index(sn_col) if sn_col else None
    if not sn_col:
        return [], [], {}, issues

    limits, limit_rows = _extract_embedded_limits(raw, header_idx, col_names, sn_idx)
    df = raw.iloc[header_idx + 1:].copy()
    if limit_rows:
        df = df.drop(index=[r for r in limit_rows if r in df.index])
    df.columns = col_names

    # Drop empty rows and rows without SN
    sn_series_raw = df[sn_col].astype(str).str.strip()
    valid_sn_mask = df[sn_col].notna() & sn_series_raw.ne("") & (~sn_series_raw.str.casefold().isin({"nan", "none", "null"}))
    df = df.loc[valid_sn_mask].reset_index(drop=True)
    if df.empty:
        return [], [], limits, issues

    # Detect timestamp & status BEFORE cleaning numeric columns
    ts_series, ts_col_name = _detect_timestamp_series(df)
    status_col = ""
    for c in col_names:
        cn = re.sub(r"[^a-z0-9]+", "", c.casefold())
        if cn in {"status", "result", "passfail", "pf", "judgement", "judgment", "outcome", "testresult"}:
            status_col = c
            break

    # Clean sentinel / error measurement values (999, 999.99, 123456789, #VALUE!, etc.)
    cleaned, n_clean, by_col = clean_error_measurement_values(df, limits_by_col=limits)
    if n_clean > 0:
        for cname, cnt in by_col.items():
            issues.append(HealthIssue(
                "warning", "sentinel_value", f"{file_path.name} / {sheet_name}", None, None, cname,
                f"Cleaned {cnt} sentinel/error cell(s) in '{cname}'.",
            ))

    excluded = {sn_col, status_col}
    if ts_col_name:
        for part in ts_col_name.split("+"):
            excluded.add(part)

    meas_cols: list[str] = []
    for c in col_names:
        if c in excluded or is_excluded_from_cleaning(c):
            continue
        cn = re.sub(r"[^a-z0-9]+", "", c.casefold())
        has_lim = c in limits and (limits[c].get("LSL") is not None or limits[c].get("USL") is not None)
        if cn in _META_NUM_NORMS and not has_lim:
            continue
        s = cleaned[c]
        parsed = pd.to_numeric(s, errors="coerce")
        non_empty = s.dropna().astype(str).str.strip().ne("").sum()
        if non_empty == 0:
            continue
        valid = int(np.isfinite(parsed.to_numpy(dtype=np.float64, na_value=np.nan)).sum())
        if valid > 0 and (valid / max(1, non_empty)) >= 0.50:
            meas_cols.append(c)
            cleaned[c] = parsed

    if not meas_cols:
        return [], [], limits, issues

    # Build FaUnitRun per row
    runs: list[FaUnitRun] = []
    sn_vals = cleaned[sn_col].astype(str).str.strip().tolist()
    st_vals = (
        ["" if pd.isna(v) else str(v).strip() for v in cleaned[status_col].tolist()]
        if status_col and status_col in cleaned.columns
        else [""] * len(cleaned)
    )
    mat_cols: dict[str, np.ndarray] = {
        c: cleaned[c].to_numpy(dtype=np.float64, na_value=np.nan)
        for c in meas_cols
    }
    used_mtime = False
    for r_i in range(len(cleaned)):
        sn_str = normalize_display_text(sn_vals[r_i])
        if not sn_str:
            continue
        ts_val: datetime | None = None
        ts_src = ts_col_name
        ts_str = ""
        if ts_series is not None and r_i < len(ts_series):
            cand = ts_series[r_i]
            if cand is not None:
                ts_val = cand
                ts_str = ts_val.strftime("%Y-%m-%d %H:%M:%S")
        if ts_val is None:
            ts_val = file_mtime
            ts_src = "file mtime"
            ts_str = f"{file_mtime.strftime('%Y-%m-%d %H:%M:%S')} (mtime)"
            used_mtime = True

        vals: dict[str, float] = {}
        for c in meas_cols:
            fv = float(mat_cols[c][r_i])
            if math.isfinite(fv):
                vals[c] = fv

        run_id = f"{file_path.resolve()}:{sheet_name}:{r_i}:{sn_str}"
        runs.append(FaUnitRun(
            run_id=run_id,
            sn=sn_str,
            file_name=file_path.name,
            file_path=str(file_path),
            source_sheet=sheet_name,
            timestamp=ts_val,
            timestamp_str=ts_str,
            timestamp_source=ts_src,
            default_label="",
            custom_label="",
            values_by_col=vals,
            status=st_vals[r_i],
            row_index=r_i,
        ))

    if used_mtime:
        issues.append(HealthIssue(
            "info", "timestamp_mtime_fallback", f"{file_path.name} / {sheet_name}", None, None, "",
            f"No valid measurement timestamp found; fell back to file modified time ({file_mtime.strftime('%Y-%m-%d %H:%M:%S')}).",
        ))
    return runs, meas_cols, limits, issues


def _visible_excel_sheet_names(path: Path) -> tuple[list[str], list[str]]:
    """Return (visible_sheets, hidden_sheets) without reading full cell grids."""
    ext = path.suffix.lower()
    if ext == ".xls":
        return fast_excel_sheet_names(path), []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True, keep_links=False)
        try:
            vis: list[str] = []
            hid: list[str] = []
            for s in wb.sheetnames:
                state = getattr(wb[s], "sheet_state", "visible")
                if state == "visible":
                    vis.append(s)
                else:
                    hid.append(s)
            return vis, hid
        finally:
            wb.close()
    except Exception:
        return fast_excel_sheet_names(path), []


def load_fa_batch_files(paths: list[str | Path]) -> FaBatchData:
    """Load multiple raw FA files (.csv, .tsv, .xlsx, .xlsm, .xls), match overlapping SNs, and sort chronologically."""
    p_list: list[Path] = []
    seen_resolved: set[str] = set()
    for raw_p in paths:
        if not raw_p:
            continue
        p = Path(raw_p)
        if not p.exists():
            continue
        rp = str(p.resolve())
        if rp not in seen_resolved:
            seen_resolved.add(rp)
            p_list.append(p)
    if not p_list:
        raise ValueError("No valid FA files provided.")

    all_runs: list[FaUnitRun] = []
    all_meas_cols: list[str] = []
    seen_cols: set[str] = set()
    merged_limits: dict[str, dict[str, float]] = {}
    all_issues: list[HealthIssue] = []

    for f_idx, p in enumerate(p_list):
        file_mtime = datetime.fromtimestamp(p.stat().st_mtime)
        ext = p.suffix.lower()
        try:
            if ext in {".csv", ".tsv"}:
                raw = _read_csv_raw_no_header(p)
                runs, mcols, lims, iss = _parse_single_fa_sheet_for_batch(raw, p, p.stem, f_idx, file_mtime)
                all_runs.extend(runs)
                all_issues.extend(iss)
                for c in mcols:
                    if c not in seen_cols:
                        seen_cols.add(c)
                        all_meas_cols.append(c)
                for c, lv in lims.items():
                    merged_limits.setdefault(c, {}).update(lv)
            else:
                sheets, hidden_sheets = _visible_excel_sheet_names(p)
                for hs in hidden_sheets:
                    all_issues.append(HealthIssue(
                        "info", "hidden_sheet_skipped", f"{p.name} / {hs}", None, None, "",
                        f"Skipped hidden sheet '{hs}'.",
                    ))
                if not sheets and hidden_sheets:
                    sheets = hidden_sheets
                loaded_any = False
                for sname in sheets:
                    try:
                        raw = fast_read_excel(p, sheet_name=sname, header=None, dtype=object)
                    except Exception as exc:
                        all_issues.append(HealthIssue(
                            "warning", "sheet_skipped", f"{p.name} / {sname}", None, None, "",
                            f"Skipped sheet '{sname}': {exc}",
                        ))
                        continue
                    runs, mcols, lims, iss = _parse_single_fa_sheet_for_batch(raw, p, sname, f_idx, file_mtime)
                    if runs:
                        loaded_any = True
                        all_runs.extend(runs)
                        all_issues.extend(iss)
                        for c in mcols:
                            if c not in seen_cols:
                                seen_cols.add(c)
                                all_meas_cols.append(c)
                        for c, lv in lims.items():
                            merged_limits.setdefault(c, {}).update(lv)
                if not loaded_any:
                    all_issues.append(HealthIssue(
                        "warning", "no_sn_found", p.name, None, None, "",
                        f"No valid SN + numeric measurement sheet detected in '{p.name}'.",
                    ))
        except Exception as exc:
            all_issues.append(HealthIssue(
                "error", "file_read_error", p.name, None, None, "",
                f"Failed to read '{p.name}': {exc}",
            ))

    # Group runs by SN and sort chronologically (oldest = T0, next = T1, T2, ...)
    runs_by_sn: dict[str, list[FaUnitRun]] = {}
    for r in all_runs:
        runs_by_sn.setdefault(r.sn, []).append(r)

    path_idx_map = {str(p): idx for idx, p in enumerate(p_list)}
    sn_counts: dict[str, int] = {}
    sn_file_counts: dict[str, int] = {}
    for sn, sn_runs in runs_by_sn.items():
        sn_runs.sort(
            key=lambda r: (
                r.timestamp is None,
                r.timestamp if r.timestamp is not None else datetime.max,
                path_idx_map.get(r.file_path, 9999),
                r.row_index,
            )
        )
        # Deduplicate cumulative-export rows that share identical (SN, exact measurement timestamp)
        seen_ts_keys: set[object] = set()
        deduped_runs: list[FaUnitRun] = []
        dup_skipped = 0
        for r in sn_runs:
            if r.timestamp_source != "file mtime" and r.timestamp_str:
                if r.timestamp is not None:
                    ts_base = r.timestamp.isoformat()
                    is_date_only = (
                        r.timestamp.hour == 0
                        and r.timestamp.minute == 0
                        and r.timestamp.second == 0
                        and r.timestamp.microsecond == 0
                    )
                    if is_date_only:
                        val_fp = tuple(
                            sorted(
                                (k, round(v, 9) if isinstance(v, (int, float)) and math.isfinite(v) else str(v))
                                for k, v in r.values_by_col.items()
                            )
                        )
                        ts_key: object = (ts_base, val_fp)
                    else:
                        ts_key = ts_base
                else:
                    ts_key = r.timestamp_str.strip()
                if ts_key in seen_ts_keys:
                    dup_skipped += 1
                    continue
                seen_ts_keys.add(ts_key)
            deduped_runs.append(r)
        if dup_skipped:
            all_issues.append(HealthIssue(
                severity="info",
                category="duplicate_run_deduped",
                sheet=deduped_runs[0].source_sheet if deduped_runs else "",
                row=None,
                col=None,
                fai_key=sn,
                message=f"Deduplicated {dup_skipped} cumulative duplicate run(s) for '{sn}' with identical timestamp.",
            ))
        sn_runs = deduped_runs
        runs_by_sn[sn] = sn_runs
        for t_idx, r in enumerate(sn_runs):
            short_f = _short_file_tag(Path(r.file_path), max_len=20)
            lbl = f"T{t_idx} ({short_f})"
            r.default_label = lbl
            r.custom_label = lbl
        sn_counts[sn] = len(sn_runs)
        sn_file_counts[sn] = len({r.file_path for r in sn_runs})

    # Prioritize SNs with the most unique timestamped runs (>= 2 first), then file spread, then alphabetical
    sn_order = sorted(
        runs_by_sn.keys(),
        key=lambda sn: (-sn_counts[sn], -sn_file_counts[sn], sn.casefold()),
    )
    metric_groups = _discover_fa_metric_groups(all_meas_cols, merged_limits)

    return FaBatchData(
        file_paths=[str(p) for p in p_list],
        file_names=[p.name for p in p_list],
        sn_counts=sn_counts,
        sn_file_counts=sn_file_counts,
        sn_order=sn_order,
        runs_by_sn=runs_by_sn,
        metric_groups=metric_groups,
        all_meas_cols=all_meas_cols,
        limits_by_col=merged_limits,
        issues=all_issues,
    )

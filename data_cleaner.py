"""Smart pre-mapping error-point cleaning for engineering & metrology datasets.

Scrubs unmistakable measurement probe sentinels, scale-guarded numeric error codes,
and spreadsheet error tokens at the *cell* level (replacing with ``np.nan``) so
valid sibling measurements on the same unit row are never discarded.
"""
from __future__ import annotations

import math
import re
from typing import Iterable

import numpy as np
import pandas as pd

# Unmistakable probe/instrument error sentinels (always scrubbed on numeric measurement columns).
ALWAYS_NUMERIC_SENTINELS: frozenset[float] = frozenset({
    123456789.0,
    12345678.0,
    999999999.0,
    99999999.0,
    9999999.0,
    999999.0,
    99999.0,
    999.99,
    999.999,
})

# Scale-guarded sentinels: scrubbed ONLY when spec limits lie inside [-100, 100]
# OR the non-sentinel median magnitude is < 100 (protects genuinely large metrics).
SCALE_GUARDED_NUMERIC_SENTINELS: frozenset[float] = frozenset({
    999.0,
    999.9,
    9999.0,
    8888.0,
    888888.0,
})

# Case-insensitive string error tokens scrubbed on numeric/mixed measurement columns.
STRING_ERROR_TOKENS: frozenset[str] = frozenset({
    "ERROR",
    "ERR",
    "#N/A",
    "N/A",
    "#VALUE!",
    "#REF!",
    "#DIV/0!",
    "#NAME?",
    "NULL",
    "NAN",
    "INF",
    "-INF",
})

# Normalized column names that must NEVER be scrubbed.
_EXCLUDED_NORM_NAMES: frozenset[str] = frozenset({
    "sn",
    "serialnumber",
    "serial",
    "date",
    "time",
    "transdatetime",
    "inputdatetime",
    "timestamp",
    "wo",
    "workorder",
    "unit",
    "sncount",
    "n",
    "count",
    "testcount",
    "atestcount",
    "ct",
    "cycletime",
    "fixture",
    "fixturename",
    "cavity",
    "station",
    "lot",
    "config",
    "configs",
    "build",
    "vendor",
    "status",
    "result",
    "pass",
    "fail",
    "judgement",
    "judgment",
    "remark",
    "comment",
    "unitnumber",
    "stationid",
    "version",
    "site",
    "product",
    "specialbuildname",
    "specialbuilddescription",
    "listoffailingtests",
    "starttime",
    "endtime",
    "limit",
})

_EXCLUDED_SUBSTRING_TOKENS: tuple[str, ...] = (
    "vendor",
    "serialnumber",
    "datetime",
    "timestamp",
    "workorder",
    "fixture",
    "cycletime",
    "sncount",
    "testcount",
    "judgement",
    "judgment",
    "remark",
    "comment",
    "result",
    "status",
)

_FLOAT_TOL_REL = 1e-9
_FLOAT_TOL_ABS = 1e-6


def _normalize_col_name(col: object) -> str:
    """Collapse embedded whitespace and strip non-alphanumerics for comparison."""
    return re.sub(r"[^a-z0-9]+", "", str(col).casefold())


def is_excluded_from_cleaning(col: object) -> bool:
    """Return True if a column is an identifier, metadata, count, or status field."""
    norm = _normalize_col_name(col)
    if not norm:
        return True
    if norm in _EXCLUDED_NORM_NAMES:
        return True
    if any(tok in norm for tok in _EXCLUDED_SUBSTRING_TOKENS):
        return True
    return False


def parse_custom_sentinels(text: str | None) -> list[float | str]:
    """Parse comma-separated user sentinel input into numeric floats and/or uppercase strings."""
    if not text:
        return []
    out: list[float | str] = []
    seen_num: set[float] = set()
    seen_str: set[str] = set()
    for raw_part in re.split(r"[,;\n]+", str(text)):
        tok = raw_part.strip()
        if not tok:
            continue
        try:
            val = float(tok)
            if math.isfinite(val):
                if val not in seen_num:
                    seen_num.add(val)
                    out.append(val)
                continue
            else:
                upper = tok.upper()
                if upper not in seen_str:
                    seen_str.add(upper)
                    out.append(upper)
                continue
        except ValueError:
            pass
        upper = tok.upper()
        if upper not in seen_str:
            seen_str.add(upper)
            out.append(upper)
    return out


def _matches_any_abs(vals: np.ndarray, targets: frozenset[float] | set[float]) -> np.ndarray:
    """Vectorized float match checking ``|v| == t`` within floating-point tolerance."""
    if not targets or vals.size == 0:
        return np.zeros(vals.shape, dtype=bool)
    abs_v = np.abs(vals)
    fin = np.isfinite(abs_v)
    mask = np.zeros(vals.shape, dtype=bool)
    if not np.any(fin):
        return mask
    f_abs = abs_v[fin]
    sub_mask = np.zeros(f_abs.shape, dtype=bool)
    for t in targets:
        tol = max(_FLOAT_TOL_ABS, _FLOAT_TOL_REL * abs(t))
        sub_mask |= np.abs(f_abs - abs(t)) <= tol
    mask[fin] = sub_mask
    return mask


def _matches_any_exact(vals: np.ndarray, targets: frozenset[float] | set[float]) -> np.ndarray:
    """Vectorized float match preserving sign (custom -1 never matches valid +1)."""
    if not targets or vals.size == 0:
        return np.zeros(vals.shape, dtype=bool)
    fin = np.isfinite(vals)
    mask = np.zeros(vals.shape, dtype=bool)
    if not np.any(fin):
        return mask
    f_vals = vals[fin]
    sub_mask = np.zeros(f_vals.shape, dtype=bool)
    for t in targets:
        tol = max(_FLOAT_TOL_ABS, _FLOAT_TOL_REL * abs(t))
        sub_mask |= np.abs(f_vals - t) <= tol
    mask[fin] = sub_mask
    return mask


def _is_scale_eligible_for_guarded(
    col_name: str,
    num_vals: np.ndarray,
    limits_by_col: dict | None,
) -> bool:
    """Check whether scale-guarded sentinels (999, 999.9, 9999, 8888, 888888) may be scrubbed."""
    if limits_by_col:
        sp = limits_by_col.get(col_name)
        if not isinstance(sp, dict):
            col_norm = _normalize_col_name(col_name)
            for k, v in limits_by_col.items():
                if _normalize_col_name(k) == col_norm and isinstance(v, dict):
                    sp = v
                    break
        if isinstance(sp, dict):
            bound_vals = []
            for key in ("LSL", "USL", "Target"):
                b = sp.get(key)
                if b is not None:
                    try:
                        bf = float(b)
                        if math.isfinite(bf):
                            bound_vals.append(bf)
                    except (TypeError, ValueError):
                        pass
            if bound_vals and all(-100.0 <= b <= 100.0 for b in bound_vals):
                return True
            if bound_vals and any(abs(b) > 100.0 for b in bound_vals):
                return False

    fin_mask = np.isfinite(num_vals)
    if not np.any(fin_mask):
        return False
    excluded_mask = _matches_any_abs(num_vals, ALWAYS_NUMERIC_SENTINELS | SCALE_GUARDED_NUMERIC_SENTINELS)
    non_sent = np.abs(num_vals[fin_mask & ~excluded_mask])
    if non_sent.size == 0:
        return False
    return float(np.median(non_sent)) < 100.0


def clean_error_measurement_values(
    df: pd.DataFrame,
    limits_by_col: dict | None = None,
    extra_sentinels: Iterable[float | str] = (),
) -> tuple[pd.DataFrame, int, dict[str, int]]:
    """Replace error/sentinel measurement cells with ``np.nan`` without dropping rows.

    Returns
    -------
    cleaned_df : pd.DataFrame
        Copy of ``df`` with error cells replaced by ``np.nan``.
    total_cleaned : int
        Total number of cells replaced.
    counts_by_col : dict[str, int]
        Per-column count of replaced cells (only columns with count > 0).
    """
    if df is None or df.empty or len(df.columns) == 0:
        return (df.copy() if df is not None else pd.DataFrame()), 0, {}

    out = df.copy()
    extra_nums: set[float] = set()
    extra_strs: set[str] = set()
    for item in extra_sentinels or ():
        if isinstance(item, (int, float)) and not isinstance(item, bool):
            fv = float(item)
            if math.isfinite(fv):
                extra_nums.add(fv)
        elif isinstance(item, str):
            tok = item.strip()
            if not tok:
                continue
            try:
                fv = float(tok)
                if math.isfinite(fv):
                    extra_nums.add(fv)
                else:
                    extra_strs.add(tok.upper())
            except ValueError:
                extra_strs.add(tok.upper())

    all_str_tokens = set(STRING_ERROR_TOKENS) | extra_strs

    total_cleaned = 0
    counts_by_col: dict[str, int] = {}

    for col in out.columns:
        col_str = str(col)
        if is_excluded_from_cleaning(col_str):
            continue

        series = out[col]
        if pd.api.types.is_bool_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
            continue

        is_num_dtype = pd.api.types.is_numeric_dtype(series)
        if is_num_dtype:
            from stats_engine._rust_bridge import get_rust_backend

            rb = get_rust_backend()
            if rb is not None:
                arr = series.to_numpy(dtype=np.float64, copy=False, na_value=np.nan)
                spec_bounds = None
                if limits_by_col:
                    sp = limits_by_col.get(col_str)
                    if not isinstance(sp, dict):
                        cn = _normalize_col_name(col_str)
                        for k, v in limits_by_col.items():
                            if _normalize_col_name(k) == cn and isinstance(v, dict):
                                sp = v
                                break
                    if isinstance(sp, dict):
                        b_list = []
                        for key in ("LSL", "USL", "Target"):
                            b = sp.get(key)
                            if b is not None:
                                try:
                                    bf = float(b)
                                    if math.isfinite(bf):
                                        b_list.append(bf)
                                except (TypeError, ValueError):
                                    pass
                        if b_list:
                            spec_bounds = b_list
                cleaned_arr, n_bad = rb.clean_numeric_column(
                    np.ascontiguousarray(arr, dtype=np.float64),
                    spec_bounds,
                    list(extra_nums) if extra_nums else None,
                )
                if n_bad > 0:
                    out[col] = pd.Series(cleaned_arr, index=out.index, dtype=np.float64)
                    total_cleaned += int(n_bad)
                    counts_by_col[col_str] = int(n_bad)
                continue

            arr = series.to_numpy(dtype=np.float64, copy=True, na_value=np.nan)
            bad = (
                np.isinf(arr)
                | _matches_any_abs(arr, ALWAYS_NUMERIC_SENTINELS)
                | _matches_any_exact(arr, extra_nums)
            )
            if _is_scale_eligible_for_guarded(col_str, arr, limits_by_col):
                bad |= _matches_any_abs(arr, SCALE_GUARDED_NUMERIC_SENTINELS)
            n_bad = int(np.count_nonzero(bad))
            if n_bad > 0:
                arr[bad] = np.nan
                out[col] = pd.Series(arr, index=out.index, dtype=np.float64)
                total_cleaned += n_bad
                counts_by_col[col_str] = n_bad
            continue

        # Object / string column: only clean if numeric/mixed measurement column
        non_null = series.dropna()
        if non_null.empty:
            continue
        str_vals = non_null.astype(str).str.strip()
        non_empty = str_vals[str_vals != ""]
        if non_empty.empty:
            continue
        parsed_ne = pd.to_numeric(non_empty, errors="coerce")
        upper_ne = non_empty.str.upper()
        n_tok_err = int(upper_ne.isin(all_str_tokens).sum())
        n_parsed_fin = int(np.isfinite(parsed_ne.to_numpy(dtype=np.float64, na_value=np.nan)).sum())
        # Skip pure text/categorical columns (require numeric majority or explicit numeric+error mix)
        effective_total = len(non_empty)
        if n_parsed_fin == 0 and n_tok_err == 0:
            continue
        if (n_parsed_fin + n_tok_err) / max(1, effective_total) < 0.50:
            continue
        if n_parsed_fin == 0:
            # Pure error strings with zero numbers in column — skip unless it's clearly a custom token
            continue

        # Compute full-column masks
        full_num = pd.to_numeric(series, errors="coerce").to_numpy(dtype=np.float64, copy=True)
        full_str = series.where(series.notna(), "").astype(str).str.strip().str.upper()
        str_bad = series.notna() & full_str.isin(all_str_tokens)
        num_bad = (
            np.isinf(full_num)
            | _matches_any_abs(full_num, ALWAYS_NUMERIC_SENTINELS)
            | _matches_any_exact(full_num, extra_nums)
        )
        if _is_scale_eligible_for_guarded(col_str, full_num, limits_by_col):
            num_bad |= _matches_any_abs(full_num, SCALE_GUARDED_NUMERIC_SENTINELS)

        bad_mask = num_bad | str_bad.to_numpy(dtype=bool)
        n_bad = int(np.count_nonzero(bad_mask))
        if n_bad > 0:
            new_series = series.copy()
            new_series.loc[bad_mask] = np.nan
            # If the remaining non-null values are purely numeric, coerce cleanly to float64
            rem_ne = new_series.dropna().astype(str).str.strip()
            rem_ne = rem_ne[rem_ne != ""]
            if rem_ne.empty or pd.to_numeric(rem_ne, errors="coerce").notna().all():
                new_series = pd.to_numeric(new_series, errors="coerce")
            out[col] = new_series
            total_cleaned += n_bad
            counts_by_col[col_str] = n_bad

    return out, total_cleaned, counts_by_col


def normalize_display_text(text: object) -> str:
    """Collapse embedded newlines and redundant whitespace for display/matching."""
    return re.sub(r"\s+", " ", str(text or "")).strip()

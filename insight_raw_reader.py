"""Raw-cell reader and header auto-detection for Fleet Data - Insight Raw workbooks."""
from __future__ import annotations

import math
from pathlib import Path
import re
import numpy as np
import pandas as pd

try:
    import python_calamine as _python_calamine  # noqa: F401
    _HAS_CALAMINE = True
except Exception:
    _HAS_CALAMINE = False


def _excel_engine_for(file_path) -> str | None:
    ext = Path(str(file_path)).suffix.lower()
    if _HAS_CALAMINE and ext in {".xlsx", ".xlsm", ".xlsb", ".ods"}:
        return "calamine"
    return None


def fast_excel_sheet_names(file_path) -> list[str]:
    """Return workbook sheet names using Rust calamine when available (5-15x faster)."""
    eng = _excel_engine_for(file_path)
    if eng:
        try:
            with pd.ExcelFile(file_path, engine=eng) as xf:
                return list(xf.sheet_names)
        except Exception:
            pass
    with pd.ExcelFile(file_path) as xf:
        return list(xf.sheet_names)


def fast_read_excel(file_path, **kwargs) -> pd.DataFrame:
    """Read Excel sheet using Rust calamine when available, falling back seamlessly to pandas default."""
    if "engine" not in kwargs:
        eng = _excel_engine_for(file_path)
        if eng:
            try:
                return pd.read_excel(file_path, engine=eng, **kwargs)
            except Exception:
                pass
    return pd.read_excel(file_path, **kwargs)

_LIMIT_ROW_PATTERN = re.compile(
    r"^\s*(usl|lsl|upper\s*limit|lower\s*limit|upper\s*spec|lower\s*spec|spec\s*high|spec\s*low|spec\s*max|spec\s*min|high\s*limit|low\s*limit|nominal|target)(?:\b|[\s(\[:_-])",
    re.IGNORECASE,
)


_LIMIT_PLACEHOLDER_SN = frozenset({"", "na", "n/a", "none", "null", "nan", "-", "--", "---", "—"})


def _is_non_data_sn_cell(val: object) -> bool:
    if pd.isna(val):
        return True
    s = str(val).strip()
    if not s or s.casefold() in _LIMIT_PLACEHOLDER_SN:
        return True
    if _classify_limit_marker(s) is not None:
        return True
    # Pure arrow/dash placeholder such as "----->"
    if re.fullmatch(r"[\-=~_>]+", s):
        return True
    return False


def _classify_limit_marker(text: str) -> str | None:
    match = _LIMIT_ROW_PATTERN.match(str(text or "").strip())
    if not match:
        return None
    token = match.group(1).casefold()
    if any(k in token for k in ("usl", "upper", "high", "max")):
        return "USL"
    if any(k in token for k in ("lsl", "lower", "low", "min")):
        return "LSL"
    return "Target"


def preview_insight_raw_rows(
    file_path,
    sheet_name,
    max_rows: int = 50,
    max_cols: int = 30,
) -> tuple[list[list[str]], int]:
    """Return preview rows (1-based row previews) and auto-detected 1-based header row."""
    raw = fast_read_excel(file_path, sheet_name=sheet_name, header=None, nrows=max_rows, dtype=object)
    rows: list[list[str]] = []
    suggested_row = 2
    found_sn = False
    col_limit = min(int(max_cols), raw.shape[1]) if raw.shape[1] else 0
    for r_idx in range(len(raw)):
        vals = [
            "" if pd.isna(v) else str(v).strip()
            for v in raw.iloc[r_idx, :col_limit].tolist()
        ]
        rows.append(vals)
        if not found_sn:
            joined = " ".join(v.casefold().replace("_", "").replace(" ", "") for v in vals)
            if any(tok in joined for tok in ("serialnumber", "serialno", "unitid")) or any(
                v.strip().casefold() in {"sn", "serial", "serialnumber", "serial number"} for v in vals
            ):
                suggested_row = r_idx + 1
                found_sn = True
    return rows, suggested_row


def _build_insight_column_names(header: list) -> list[str]:
    column_names = []
    seen_counts: dict[str, int] = {}
    for index, value in enumerate(header):
        if pd.isna(value) or not str(value).strip():
            base = f"Unnamed: {index}"
        else:
            base = str(value).strip()
        if base in seen_counts:
            seen_counts[base] += 1
            column_names.append(f"{base}.{seen_counts[base]}")
        else:
            seen_counts[base] = 0
            column_names.append(base)
    return column_names


def extract_insight_raw_limits(file_path, sheet_name, header_row: int = 2) -> dict[str, dict[str, float]]:
    """Extract embedded Upper Limit / Lower Limit / Nominal rows below header_row."""
    raw = fast_read_excel(file_path, sheet_name=sheet_name, header=None, nrows=int(header_row) + 10, dtype=object)
    header_index = int(header_row) - 1
    if header_index < 0 or header_index >= len(raw.index):
        return {}
    column_names = _build_insight_column_names(raw.iloc[header_index].tolist())
    sn_col_indices = [
        idx
        for idx, cname in enumerate(column_names)
        if str(cname).strip().casefold().replace("_", " ") in {"sn", "serial", "serial number", "serialnumber", "unit sn", "unit_sn"}
    ]
    limits_by_col: dict[str, dict[str, float]] = {}

    for r_idx in range(header_index + 1, min(len(raw.index), header_index + 11)):
        row = raw.iloc[r_idx]
        if sn_col_indices:
            has_real_sn = any(not _is_non_data_sn_cell(row.iloc[si]) for si in sn_col_indices)
            if has_real_sn:
                continue
        else:
            col_c = row.iloc[2] if len(row) > 2 else None
            if not _is_non_data_sn_cell(col_c):
                continue
        kind = None
        for val in row.tolist():
            if pd.isna(val):
                continue
            kind = _classify_limit_marker(str(val))
            if kind is not None:
                break
        if kind is None:
            continue
        for c_idx, col_name in enumerate(column_names):
            num = pd.to_numeric(row.iloc[c_idx], errors="coerce")
            if pd.notna(num) and math.isfinite(float(num)):
                limits_by_col.setdefault(col_name, {})[kind] = float(num)
    return limits_by_col


def read_insight_raw_sheet(file_path, sheet_name, header_row=2, *, return_limits: bool = False):
    """Load cells as objects and use the user-selected 1-based Excel header row."""
    try:
        raw = fast_read_excel(file_path, sheet_name=sheet_name, header=None, dtype=object)
    except Exception as exc:
        raise ValueError(f"Could not read Insight Raw worksheet '{sheet_name}': {exc}") from exc

    if not isinstance(raw, pd.DataFrame):
        raise ValueError("Insight Raw worksheet did not produce a tabular result.")
    try:
        row_number = int(header_row)
    except (TypeError, ValueError) as exc:
        raise ValueError("Header row must be a whole-number Excel row index.") from exc
    if row_number < 1 or row_number > len(raw.index):
        raise ValueError(f"Header row {row_number} is outside the worksheet (1–{len(raw.index)}).")
    if raw.shape[1] < 3:
        raise ValueError("Insight Raw worksheet must have at least three columns (A-C).")

    header_index = row_number - 1
    header = raw.iloc[header_index].tolist()
    if all(pd.isna(value) or not str(value).strip() for value in header):
        raise ValueError(f"Insight Raw header row {row_number} is empty.")

    column_names = _build_insight_column_names(header)

    sn_col_indices = [
        idx
        for idx, cname in enumerate(column_names)
        if str(cname).strip().casefold().replace("_", " ") in {"sn", "serial", "serial number", "serialnumber", "unit sn", "unit_sn"}
    ]

    limits_by_col: dict[str, dict[str, float]] = {}
    limit_row_indices: set[int] = set()
    for r_idx in range(header_index + 1, min(len(raw.index), header_index + 11)):
        row = raw.iloc[r_idx]
        if sn_col_indices:
            if any(not _is_non_data_sn_cell(row.iloc[si]) for si in sn_col_indices):
                continue
        else:
            col_c = row.iloc[2] if len(row) > 2 else None
            if not _is_non_data_sn_cell(col_c):
                continue
        kind = None
        for val in row.tolist():
            if pd.isna(val):
                continue
            kind = _classify_limit_marker(str(val))
            if kind is not None:
                break
        if kind is None:
            continue
        limit_row_indices.add(r_idx)
        if return_limits:
            for c_idx, col_name in enumerate(column_names):
                num = pd.to_numeric(row.iloc[c_idx], errors="coerce")
                if pd.notna(num) and math.isfinite(float(num)):
                    limits_by_col.setdefault(col_name, {})[kind] = float(num)

    # Keep the selected row as column names; drop limit rows and metadata/blank rows where Column C is empty.
    data = raw.iloc[header_index + 1:].copy()
    if limit_row_indices:
        data = data.drop(index=[idx for idx in limit_row_indices if idx in data.index])
    key_col_idx = sn_col_indices[0] if sn_col_indices else 2
    column_key = data.iloc[:, key_col_idx]
    keep = column_key.notna() & column_key.astype(str).str.strip().ne("")
    data = data.loc[keep].copy()
    data.columns = column_names
    cleaned = data.reset_index(drop=True)
    sn_col_names = {column_names[i] for i in sn_col_indices}
    if not sn_col_indices and len(column_names) > 2:
        sn_col_names.add(column_names[2])
    for col in cleaned.columns:
        if col in sn_col_names:
            continue
        series = cleaned[col]
        if pd.api.types.is_bool_dtype(series) or pd.api.types.is_datetime64_any_dtype(series) or pd.api.types.is_numeric_dtype(series):
            continue
        non_null = series.dropna()
        if non_null.empty:
            continue
        s_str = non_null.astype(str).str.strip()
        non_empty = s_str[s_str != ""]
        if non_empty.empty:
            continue
        has_leading_zero = bool(
            (
                (non_empty.str.len() > 1)
                & non_empty.str.startswith("0")
                & ~non_empty.str.startswith("0.")
            ).any()
            or (
                (non_empty.str.len() > 2)
                & non_empty.str.startswith("-0")
                & ~non_empty.str.startswith("-0.")
            ).any()
        )
        if has_leading_zero:
            continue
        parsed = pd.to_numeric(non_empty, errors="coerce")
        fin_count = int(np.isfinite(parsed.to_numpy(dtype=np.float64, na_value=np.nan)).sum())
        if fin_count > 0 and fin_count / len(non_empty) >= 0.85:
            cleaned[col] = pd.to_numeric(series, errors="coerce")
    if return_limits:
        return cleaned, limits_by_col
    return cleaned

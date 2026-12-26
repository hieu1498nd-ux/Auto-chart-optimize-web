"""Vectorized JMP-style Data Table operations (Formula, Binning, Standardize, Query, Subset, Reshape, Join)."""
from __future__ import annotations

import ast
import operator
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd

from core.columnar_table import ColumnMeta, ColumnarTable, IndexedColumnView, ModelingType
from core.row_state import RowStateArray, SelectionMode

_BIN_OPS: dict[type[ast.AST], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: lambda a, b: np.divide(a, b, out=np.full(np.broadcast_shapes(np.shape(a), np.shape(b)), np.nan, dtype=np.float64), where=np.asarray(b) != 0),
    ast.FloorDiv: lambda a, b: np.floor_divide(a, b, out=np.full(np.broadcast_shapes(np.shape(a), np.shape(b)), np.nan, dtype=np.float64), where=np.asarray(b) != 0),
    ast.Mod: lambda a, b: np.mod(a, b, out=np.full(np.broadcast_shapes(np.shape(a), np.shape(b)), np.nan, dtype=np.float64), where=np.asarray(b) != 0),
    ast.Pow: np.power,
    ast.BitAnd: np.bitwise_and,
    ast.BitOr: np.bitwise_or,
    ast.BitXor: np.bitwise_xor,
}

_CMP_OPS: dict[type[ast.AST], Callable[[Any, Any], Any]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


def _to_float_arr(x: Any) -> np.ndarray:
    if isinstance(x, np.ndarray) and np.issubdtype(x.dtype, np.number) and x.dtype != np.bool_:
        return np.asarray(x, dtype=np.float64)
    if isinstance(x, (int, float, np.number)) and not isinstance(x, (bool, np.bool_)):
        return np.asarray(float(x), dtype=np.float64)
    return pd.to_numeric(pd.Series(np.asarray(x).ravel(), copy=False), errors="coerce").to_numpy(
        dtype=np.float64, na_value=np.nan
    )


def _safe_zscore(x: Any) -> np.ndarray:
    arr = _to_float_arr(x)
    fin = np.isfinite(arr)
    if not np.any(fin):
        return np.full_like(arr, np.nan, dtype=np.float64)
    mu = float(np.mean(arr[fin]))
    sd = float(np.std(arr[fin], ddof=1)) if np.count_nonzero(fin) > 1 else 0.0
    if sd <= 1e-15:
        return np.where(fin, 0.0, np.nan)
    return np.where(fin, (arr - mu) / sd, np.nan)


def _safe_rank(x: Any) -> np.ndarray:
    arr = _to_float_arr(x)
    s = pd.Series(arr, copy=False)
    return s.rank(method="average", na_option="keep").to_numpy(dtype=np.float64)


def _safe_fillna(x: Any, val: Any = 0.0) -> np.ndarray:
    arr = _to_float_arr(x)
    return np.where(np.isfinite(arr), arr, val)


def _safe_nanmin(a: Any, b: Any = None) -> Any:
    if b is None:
        arr = _to_float_arr(a)
        fin = arr[np.isfinite(arr)]
        return float(np.min(fin)) if fin.size else float("nan")
    return np.minimum(a, b)


def _safe_nanmax(a: Any, b: Any = None) -> Any:
    if b is None:
        arr = _to_float_arr(a)
        fin = arr[np.isfinite(arr)]
        return float(np.max(fin)) if fin.size else float("nan")
    return np.maximum(a, b)


def _safe_mean(x: Any) -> float:
    arr = _to_float_arr(x)
    fin = arr[np.isfinite(arr)]
    return float(np.mean(fin)) if fin.size else float("nan")


def _safe_std(x: Any) -> float:
    arr = _to_float_arr(x)
    fin = arr[np.isfinite(arr)]
    return float(np.std(fin, ddof=1)) if fin.size > 1 else float("nan")


def _safe_median(x: Any) -> float:
    arr = _to_float_arr(x)
    fin = arr[np.isfinite(arr)]
    return float(np.median(fin)) if fin.size else float("nan")


def _safe_sum(x: Any) -> float:
    arr = _to_float_arr(x)
    fin = arr[np.isfinite(arr)]
    return float(np.sum(fin)) if fin.size else 0.0


def _safe_isnan(x: Any) -> np.ndarray:
    return ~np.isfinite(_to_float_arr(x))


_FORMULA_FUNCS: dict[str, Callable[..., Any]] = {
    "where": np.where,
    "log": lambda x: np.where((a := _to_float_arr(x)) > 0, np.log(np.maximum(a, 1e-300)), np.nan),
    "log10": lambda x: np.where((a := _to_float_arr(x)) > 0, np.log10(np.maximum(a, 1e-300)), np.nan),
    "log2": lambda x: np.where((a := _to_float_arr(x)) > 0, np.log2(np.maximum(a, 1e-300)), np.nan),
    "exp": np.exp,
    "sqrt": lambda x: np.where((a := _to_float_arr(x)) >= 0, np.sqrt(np.maximum(a, 0.0)), np.nan),
    "abs": np.abs,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "round": np.round,
    "floor": np.floor,
    "ceil": np.ceil,
    "clip": np.clip,
    "min": _safe_nanmin,
    "max": _safe_nanmax,
    "mean": _safe_mean,
    "std": _safe_std,
    "median": _safe_median,
    "sum": _safe_sum,
    "isnan": _safe_isnan,
    "fillna": _safe_fillna,
    "zscore": _safe_zscore,
    "rank": _safe_rank,
}

_MAX_AST_DEPTH = 64
_MAX_AST_NODES = 512


def _col_for_formula(table: ColumnarTable, col_name: str) -> np.ndarray:
    if col_name not in table:
        raise KeyError(f"Unknown column: {col_name!r}")
    meta = table.meta.get(col_name)
    if meta and meta.modeling_type == ModelingType.CONTINUOUS:
        return table.get_numeric(col_name)
    arr = table.get_array(col_name)
    if isinstance(arr, IndexedColumnView):
        arr = arr.materialize()
    if isinstance(arr, pd.Categorical):
        return pd.Series(arr).astype(object).where(pd.Series(arr).notna(), "").astype(str).to_numpy()
    if np.issubdtype(arr.dtype, np.number) and arr.dtype != np.bool_:
        return table.get_numeric(col_name)
    return arr.astype(str)


def _eval_ast(node: ast.AST, table: ColumnarTable) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body, table)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in ("True", "False", "None"):
            return {"True": True, "False": False, "None": None}[node.id]
        if node.id == "pi":
            return float(np.pi)
        if node.id == "e":
            return float(np.e)
        if node.id == "nan":
            return float("nan")
        if node.id == "_row_":
            return np.arange(1, table.n_rows + 1, dtype=np.int64)
        return _col_for_formula(table, node.id)
    if isinstance(node, ast.UnaryOp):
        val = _eval_ast(node.operand, table)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        if isinstance(node.op, (ast.Not, ast.Invert)):
            return ~np.asarray(val, dtype=bool)
        raise ValueError(f"Unsupported unary operator: {type(node.op).__name__}")
    if isinstance(node, ast.BinOp):
        left = _eval_ast(node.left, table)
        right = _eval_ast(node.right, table)
        if isinstance(node.op, ast.Mult) and (
            isinstance(left, (str, bytes, list, tuple)) or isinstance(right, (str, bytes, list, tuple))
        ):
            raise ValueError("Sequence repetition is not allowed in formulas")
        fn = _BIN_OPS.get(type(node.op))
        if fn is None:
            raise ValueError(f"Unsupported binary operator: {type(node.op).__name__}")
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            return fn(left, right)
    if isinstance(node, ast.BoolOp):
        vals = [np.asarray(_eval_ast(v, table), dtype=bool) for v in node.values]
        out = vals[0]
        if isinstance(node.op, ast.And):
            for v in vals[1:]:
                out = out & v
            return out
        if isinstance(node.op, ast.Or):
            for v in vals[1:]:
                out = out | v
            return out
        raise ValueError(f"Unsupported bool operator: {type(node.op).__name__}")
    if isinstance(node, ast.Compare):
        left = _eval_ast(node.left, table)
        acc: np.ndarray | bool = True
        cur = left
        for op, comp in zip(node.ops, node.comparators):
            rhs = _eval_ast(comp, table)
            fn = _CMP_OPS.get(type(op))
            if fn is None:
                if isinstance(op, ast.In):
                    seq = set(rhs) if isinstance(rhs, (list, tuple, set)) else {rhs}
                    res = np.isin(cur, list(seq))
                elif isinstance(op, ast.NotIn):
                    seq = set(rhs) if isinstance(rhs, (list, tuple, set)) else {rhs}
                    res = ~np.isin(cur, list(seq))
                else:
                    raise ValueError(f"Unsupported comparison: {type(op).__name__}")
            else:
                with np.errstate(invalid="ignore"):
                    res = fn(cur, rhs)
            acc = res if acc is True else (np.asarray(acc, dtype=bool) & np.asarray(res, dtype=bool))
            cur = rhs
        return acc
    if isinstance(node, ast.IfExp):
        cond = np.asarray(_eval_ast(node.test, table), dtype=bool)
        a = _eval_ast(node.body, table)
        b = _eval_ast(node.orelse, table)
        return np.where(cond, a, b)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [_eval_ast(elt, table) for elt in node.elts]
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise ValueError("Only direct function calls are allowed in formulas")
        if node.keywords:
            raise ValueError("Keyword arguments are not allowed in formulas")
        fname = node.func.id
        if fname == "col":
            if len(node.args) != 1 or not isinstance(node.args[0], ast.Constant) or not isinstance(node.args[0].value, str):
                raise ValueError('col("Column Name") requires a single string literal')
            return _col_for_formula(table, node.args[0].value)
        fn = _FORMULA_FUNCS.get(fname)
        if fn is None:
            raise ValueError(f"Unknown formula function: {fname!r}")
        args = [_eval_ast(a, table) for a in node.args]
        with np.errstate(divide="ignore", invalid="ignore"):
            return fn(*args)
    raise ValueError(f"Unsupported expression node: {type(node).__name__}")


def _validate_ast_bounds(root: ast.AST) -> None:
    """Iteratively reject overly deep or huge formula ASTs before recursion."""
    stack: list[tuple[ast.AST, int]] = [(root, 0)]
    count = 0
    while stack:
        cur, depth = stack.pop()
        count += 1
        if count > _MAX_AST_NODES:
            raise ValueError(f"Formula exceeds maximum complexity ({_MAX_AST_NODES} nodes)")
        if depth > _MAX_AST_DEPTH:
            raise ValueError(f"Formula exceeds maximum nesting depth ({_MAX_AST_DEPTH})")
        for child in ast.iter_child_nodes(cur):
            stack.append((child, depth + 1))


def evaluate_formula(table: ColumnarTable, expression: str) -> np.ndarray:
    """Safely evaluate a vectorized formula expression against `table`."""
    expr = expression.strip()
    if not expr:
        raise ValueError("Formula expression cannot be empty")
    try:
        tree = ast.parse(expr, mode="eval")
    except RecursionError as exc:
        raise ValueError(f"Formula exceeds maximum nesting depth ({_MAX_AST_DEPTH})") from exc
    _validate_ast_bounds(tree)
    res = _eval_ast(tree, table)
    arr = np.asarray(res)
    if arr.ndim == 0:
        arr = np.full(table.n_rows, arr.item())
    elif len(arr) != table.n_rows:
        raise ValueError(f"Formula result length {len(arr)} != {table.n_rows}")
    return np.ascontiguousarray(arr)


def add_formula_column(
    table: ColumnarTable,
    name: str,
    expression: str,
    *,
    modeling_type: ModelingType | str | None = None,
    overwrite: bool = True,
) -> np.ndarray:
    """Evaluate `expression` and store the result as a new column on `table`."""
    arr = evaluate_formula(table, expression)
    if modeling_type is not None:
        mt = ModelingType.parse(modeling_type)
    elif np.issubdtype(arr.dtype, np.number) and arr.dtype != np.bool_:
        mt = ModelingType.CONTINUOUS
    else:
        mt = ModelingType.NOMINAL
    table.add_column(
        name,
        arr,
        meta=ColumnMeta(name=name, modeling_type=mt, formula=expression),
        overwrite=overwrite,
    )
    return arr


def make_binning_column(
    table: ColumnarTable,
    col: str,
    *,
    new_col: str | None = None,
    bins: int | Sequence[float] = 5,
    method: str = "equal_width",
    labels: Sequence[str] | None = None,
) -> np.ndarray:
    """Create an Ordinal binned column from a numeric column (equal_width, quantile, or custom edges)."""
    if col not in table:
        raise KeyError(f"Column not found: {col!r}")
    out_name = new_col or f"{col} (Binned)"
    vals = table.get_numeric(col)
    n = len(vals)
    fin = np.isfinite(vals)
    if n == 0 or not np.any(fin):
        arr = np.full(n, "", dtype=object)
        table.add_column(out_name, arr, meta=ColumnMeta(name=out_name, modeling_type=ModelingType.ORDINAL))
        return arr

    vf = vals[fin]
    if isinstance(bins, (list, tuple, np.ndarray)):
        edges = np.unique(np.asarray(bins, dtype=np.float64))
    else:
        k = max(2, int(bins))
        if method == "quantile":
            edges = np.unique(np.quantile(vf, np.linspace(0.0, 1.0, k + 1)))
        else:
            vmin, vmax = float(np.min(vf)), float(np.max(vf))
            if vmax <= vmin:
                edges = np.array([vmin - 0.5, vmax + 0.5], dtype=np.float64)
            else:
                edges = np.linspace(vmin, vmax, k + 1)

    if len(edges) < 2:
        edges = np.array([float(np.min(vf)) - 0.5, float(np.max(vf)) + 0.5], dtype=np.float64)

    n_bins = len(edges) - 1
    if labels is not None and len(labels) == n_bins:
        bin_labels = [str(l) for l in labels]
    else:
        bin_labels = [f"[{edges[i]:.4g}, {edges[i + 1]:.4g}{']' if i == n_bins - 1 else ')'}" for i in range(n_bins)]

    idx = np.searchsorted(edges, vf, side="right") - 1
    idx = np.clip(idx, 0, n_bins - 1)
    out = np.full(n, "", dtype=object)
    out_valid = np.asarray(bin_labels, dtype=object)[idx]
    out[fin] = out_valid
    table.add_column(out_name, out, meta=ColumnMeta(name=out_name, modeling_type=ModelingType.ORDINAL))
    return out


def standardize_column(
    table: ColumnarTable,
    col: str,
    *,
    new_col: str | None = None,
    method: str = "zscore",
) -> np.ndarray:
    """Create a standardized/normalized/ranked Continuous column."""
    if col not in table:
        raise KeyError(f"Column not found: {col!r}")
    vals = table.get_numeric(col)
    m = method.strip().lower()
    fin = np.isfinite(vals)

    if m == "zscore":
        out = _safe_zscore(vals)
        suffix = "Z-Score"
    elif m == "minmax":
        if not np.any(fin):
            out = np.full_like(vals, np.nan, dtype=np.float64)
        else:
            lo, hi = float(np.min(vals[fin])), float(np.max(vals[fin]))
            span = hi - lo
            out = np.where(fin, 0.0 if span <= 1e-15 else (vals - lo) / span, np.nan)
        suffix = "MinMax"
    elif m == "robust":
        if not np.any(fin):
            out = np.full_like(vals, np.nan, dtype=np.float64)
        else:
            med = float(np.median(vals[fin]))
            q1, q3 = np.quantile(vals[fin], [0.25, 0.75])
            iqr = float(q3 - q1)
            out = np.where(fin, 0.0 if iqr <= 1e-15 else (vals - med) / iqr, np.nan)
        suffix = "Robust"
    elif m == "rank":
        out = _safe_rank(vals)
        suffix = "Rank"
    else:
        raise ValueError(f"Unsupported standardization method: {method!r}")

    out_name = new_col or f"{col} ({suffix})"
    table.add_column(out_name, out, meta=ColumnMeta(name=out_name, modeling_type=ModelingType.CONTINUOUS))
    return out


# ── Row State & Subsetting ────────────────────────────────────────────────────
def select_where(
    table: ColumnarTable,
    expression: str,
    *,
    mode: SelectionMode = "replace",
) -> np.ndarray:
    """Select rows matching a boolean formula expression via RowStateArray."""
    mask = np.asarray(evaluate_formula(table, expression), dtype=bool)
    table.row_state.set_selected(mask, mode=mode, emit=True)
    return mask


def invert_selection(table: ColumnarTable) -> None:
    table.row_state.invert_selection(emit=True)


def exclude_selected(table: ColumnarTable, *, exclude: bool = True) -> None:
    sel = table.row_state.selected_mask()
    table.row_state.set_excluded(sel, value=exclude, emit=True)


def hide_selected(table: ColumnarTable, *, hide: bool = True) -> None:
    sel = table.row_state.selected_mask()
    table.row_state.set_hidden(sel, value=hide, emit=True)


def label_selected(table: ColumnarTable, *, label: bool = True) -> None:
    sel = table.row_state.selected_mask()
    table.row_state.set_labeled(sel, value=label, emit=True)


def subset_table(
    table: ColumnarTable,
    indices_or_mask: np.ndarray | None = None,
    *,
    selected_only: bool = False,
    active_only: bool = False,
) -> ColumnarTable:
    """Create a new ColumnarTable containing only the requested rows."""
    n = table.n_rows
    if indices_or_mask is not None:
        arr = np.asarray(indices_or_mask)
        idx = np.flatnonzero(arr) if arr.dtype == bool else arr.astype(np.int64)
    else:
        mask = np.ones(n, dtype=bool)
        if selected_only:
            mask &= table.row_state.selected_mask()
        if active_only:
            mask &= table.row_state.active_mask()
        idx = np.flatnonzero(mask)
    return table.subset(idx)


# ── Reshape & Combine ─────────────────────────────────────────────────────────
def stack_table(
    table: ColumnarTable,
    stack_cols: Sequence[str],
    *,
    data_col: str = "Data",
    label_col: str = "Label",
    keep_cols: Sequence[str] | None = None,
    eliminate_missing: bool = False,
) -> ColumnarTable:
    """Stack multiple measurement columns into (Label, Data) columns."""
    valid_stack = [c for c in stack_cols if c in table]
    stack_set = set(valid_stack)
    non_stack = [c for c in table.columns if c not in stack_set]
    kept = [c for c in non_stack if c in set(keep_cols)] if keep_cols is not None else non_stack

    used_kept = set(kept)
    def _unique_name(base: str, used: set[str]) -> str:
        if base not in used:
            return base
        idx = 2
        while f"{base} {idx}" in used:
            idx += 1
        return f"{base} {idx}"

    label_col = _unique_name(label_col, used_kept)
    used_kept.add(label_col)
    data_col = _unique_name(data_col, used_kept)

    if not valid_stack or table.n_rows == 0:
        cols: dict[str, Any] = {}
        for c in kept:
            src_c = table.get_array(c)
            if isinstance(src_c, (pd.Categorical, IndexedColumnView)):
                cols[c] = np.empty(0, dtype=object)
            else:
                cols[c] = np.empty(0, dtype=src_c.dtype)
        cols[label_col] = np.empty(0, dtype=object)
        cols[data_col] = np.empty(0, dtype=np.float64)
        return ColumnarTable(columns=cols)

    n = table.n_rows
    k = len(valid_stack)
    row_idx = np.repeat(np.arange(n, dtype=np.int64), k)
    mat = np.column_stack([table.get_numeric(c) for c in valid_stack])
    data_vals = mat.ravel(order="C")
    labels = np.tile(np.array(valid_stack, dtype=object), n)

    keep_mask = np.isfinite(data_vals) if eliminate_missing else np.ones(len(data_vals), dtype=bool)
    eff_idx = row_idx[keep_mask]
    out_cols: dict[str, Any] = {}
    out_meta: dict[str, ColumnMeta] = {}

    for c in kept:
        src_c = table.get_array(c)
        if isinstance(src_c, IndexedColumnView):
            out_cols[c] = src_c[eff_idx].materialize()
        elif isinstance(src_c, pd.Categorical):
            out_cols[c] = src_c[eff_idx]
        else:
            out_cols[c] = np.ascontiguousarray(src_c[eff_idx])
        m = table.meta[c]
        out_meta[c] = ColumnMeta(name=c, modeling_type=m.modeling_type, value_labels=dict(m.value_labels), fmt=m.fmt, spec=dict(m.spec) if m.spec else None, source=m.source)

    out_cols[label_col] = np.ascontiguousarray(labels[keep_mask])
    out_meta[label_col] = ColumnMeta(name=label_col, modeling_type=ModelingType.NOMINAL)
    out_cols[data_col] = np.ascontiguousarray(data_vals[keep_mask])
    out_meta[data_col] = ColumnMeta(name=data_col, modeling_type=ModelingType.CONTINUOUS)
    return ColumnarTable(columns=out_cols, meta=out_meta)


def split_table(
    table: ColumnarTable,
    split_by: str,
    split_col: str,
    *,
    group_cols: Sequence[str] | None = None,
    agg: str = "first",
) -> ColumnarTable:
    """Split a stacked/long table into wide columns keyed by `split_by`."""
    if split_by not in table or split_col not in table:
        raise KeyError("split_by and split_col must exist in table")
    df = table.to_dataframe(active_only=True)
    gcols = [c for c in (group_cols or []) if c in df.columns and c not in (split_by, split_col)]
    if not gcols:
        # Assign within-group occurrence index so duplicate split_by keys become rows
        df = df.copy()
        df["_row_seq_"] = df.groupby(split_by, sort=False).cumcount()
        piv = df.pivot(index="_row_seq_", columns=split_by, values=split_col).reset_index(drop=True)
    else:
        piv = df.pivot_table(index=gcols, columns=split_by, values=split_col, aggfunc=agg, sort=False).reset_index()
    piv.columns = [str(c) for c in piv.columns]
    return ColumnarTable.from_dataframe(piv)


def transpose_table(
    table: ColumnarTable,
    *,
    label_col: str | None = None,
    cols: Sequence[str] | None = None,
) -> ColumnarTable:
    """Transpose rows and columns of `table`."""
    df = table.to_dataframe(active_only=True)
    target_cols = [c for c in (cols or table.columns) if c in df.columns and c != label_col]
    if not target_cols or df.empty:
        return ColumnarTable()
    sub = df[target_cols]
    t_df = sub.T
    if label_col and label_col in df.columns:
        raw_names = [str(v) for v in df[label_col].tolist()]
        used: set[str] = {"Label"}
        unique_names: list[str] = []
        for nm in raw_names:
            cand = nm
            if cand in used:
                idx = 2
                while f"{nm} {idx}" in used:
                    idx += 1
                cand = f"{nm} {idx}"
            used.add(cand)
            unique_names.append(cand)
        t_df.columns = unique_names
    else:
        t_df.columns = [f"Row {i + 1}" for i in range(len(df))]
    t_df.insert(0, "Label", target_cols)
    t_df = t_df.reset_index(drop=True)
    return ColumnarTable.from_dataframe(t_df)


def summary_table(
    table: ColumnarTable,
    group_cols: Sequence[str],
    value_cols: Sequence[str],
    *,
    stats: Sequence[str] = ("count", "mean", "std", "median", "min", "max", "q25", "q75"),
    active_only: bool = True,
) -> ColumnarTable:
    """JMP-style Summary/Tabulate aggregation over active rows."""
    df = table.to_dataframe(active_only=active_only)
    gcols = [c for c in group_cols if c in df.columns]
    vcols = [c for c in value_cols if c in df.columns]
    if not vcols:
        return ColumnarTable()

    def _agg_df(sub_df: pd.DataFrame) -> dict[str, Any]:
        row: dict[str, Any] = {}
        for vc in vcols:
            arr = pd.to_numeric(sub_df[vc], errors="coerce").to_numpy(dtype=np.float64)
            fin = arr[np.isfinite(arr)]
            n_fin = int(fin.size)
            for st in stats:
                s = st.lower()
                key = f"{st.upper()}({vc})"
                if s == "count":
                    row[key] = n_fin
                elif n_fin == 0:
                    row[key] = np.nan
                elif s == "mean":
                    row[key] = float(np.mean(fin))
                elif s in ("std", "sd"):
                    row[key] = float(np.std(fin, ddof=1)) if n_fin > 1 else np.nan
                elif s == "median":
                    row[key] = float(np.median(fin))
                elif s == "min":
                    row[key] = float(np.min(fin))
                elif s == "max":
                    row[key] = float(np.max(fin))
                elif s in ("q25", "q1"):
                    row[key] = float(np.quantile(fin, 0.25))
                elif s in ("q75", "q3"):
                    row[key] = float(np.quantile(fin, 0.75))
                elif s == "iqr":
                    row[key] = float(np.quantile(fin, 0.75) - np.quantile(fin, 0.25))
                elif s == "sum":
                    row[key] = float(np.sum(fin))
        return row

    if not gcols:
        out_df = pd.DataFrame([_agg_df(df)])
        return ColumnarTable.from_dataframe(out_df)

    rows_out: list[dict[str, Any]] = []
    for keys, grp in df.groupby(gcols, sort=False, dropna=False, observed=True):
        k_tuple = keys if isinstance(keys, tuple) else (keys,)
        rec = {gc: kv for gc, kv in zip(gcols, k_tuple)}
        rec.update(_agg_df(grp))
        rows_out.append(rec)
    out_df = pd.DataFrame(rows_out)
    return ColumnarTable.from_dataframe(out_df)


def join_tables(
    left: ColumnarTable,
    right: ColumnarTable,
    on: str | Sequence[str],
    *,
    how: str = "inner",
) -> ColumnarTable:
    """Relational join of two ColumnarTables on key column(s)."""
    ldf = left.to_dataframe()
    rdf = right.to_dataframe()
    merged = pd.merge(ldf, rdf, on=on, how=how, suffixes=("_left", "_right"))  # type: ignore[arg-type]
    return ColumnarTable.from_dataframe(merged)


def concatenate_tables(tables: Sequence[ColumnarTable]) -> ColumnarTable:
    """Vertically concatenate multiple ColumnarTables, preserving row states."""
    non_empty = [t for t in tables if len(t) > 0 or t.columns]
    if not non_empty:
        return ColumnarTable()
    dfs = [t.to_dataframe() for t in non_empty]
    combined = pd.concat(dfs, ignore_index=True)
    out = ColumnarTable.from_dataframe(combined)
    flags = np.concatenate([t.row_state.flags for t in non_empty])
    colors = np.concatenate([t.row_state.color_idx for t in non_empty])
    markers = np.concatenate([t.row_state.marker_idx for t in non_empty])
    if len(flags) == len(out):
        out.row_state = RowStateArray(len(out))
        out.row_state.flags[:] = flags
        out.row_state.color_idx[:] = colors
        out.row_state.marker_idx[:] = markers
    return out

"""In-memory contiguous columnar table with JMP Modeling Types and zero-copy views."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import numpy as np
import pandas as pd

from core.row_state import RowStateArray


class ModelingType(str, Enum):
    CONTINUOUS = "Continuous"
    ORDINAL = "Ordinal"
    NOMINAL = "Nominal"

    @classmethod
    def parse(cls, value: str | "ModelingType") -> "ModelingType":
        if isinstance(value, ModelingType):
            return value
        norm = str(value).strip().lower()
        if norm in ("continuous", "numeric", "num", "c"):
            return cls.CONTINUOUS
        if norm in ("ordinal", "ord", "o"):
            return cls.ORDINAL
        return cls.NOMINAL


@dataclass
class ColumnMeta:
    name: str
    modeling_type: ModelingType = ModelingType.NOMINAL
    value_labels: dict[Any, str] = field(default_factory=dict)
    fmt: str | None = None
    formula: str | None = None
    spec: dict[str, float | None] | None = None
    source: str = ""


class IndexedColumnView:
    """Zero-copy lazy indexed column view (1-hop int32 row map over a base array/Categorical)."""

    __slots__ = ("_base", "_row_map", "_base_codes_cache", "_base_num_cache")

    def __init__(
        self,
        base: Any,
        row_map: np.ndarray,
        *,
        precomposed_row_map: np.ndarray | None = None,
    ) -> None:
        if isinstance(base, IndexedColumnView):
            self._base = base._base
            if precomposed_row_map is not None:
                self._row_map = precomposed_row_map
            else:
                rm = np.ascontiguousarray(row_map, dtype=np.int32)
                self._row_map = np.ascontiguousarray(base._row_map[rm], dtype=np.int32)
        else:
            self._base = base
            self._row_map = precomposed_row_map if precomposed_row_map is not None else np.ascontiguousarray(row_map, dtype=np.int32)
        self._base_codes_cache: tuple[np.ndarray, list[str]] | None = None
        self._base_num_cache: np.ndarray | None = None

    def __len__(self) -> int:
        return int(len(self._row_map))

    @property
    def dtype(self):
        return self._base.dtype

    def __getitem__(self, idx):
        if isinstance(idx, (int, np.integer)):
            return self._base[int(self._row_map[int(idx)])]
        return IndexedColumnView(self._base, self._row_map[idx])

    def materialize(self) -> Any:
        if isinstance(self._base, pd.Categorical):
            return self._base[self._row_map]
        return np.ascontiguousarray(self._base[self._row_map])

    def get_codes(self) -> tuple[np.ndarray, list[str]]:
        if self._base_codes_cache is None:
            if isinstance(self._base, pd.Categorical):
                bc = np.ascontiguousarray(self._base.codes, dtype=np.int32)
                bl = [str(c) for c in self._base.categories]
            else:
                s = pd.Series(self._base, copy=False)
                if s.dtype == object:
                    s = s.where(s.isna(), s.astype(str))
                codes, uniques = pd.factorize(s, sort=False)
                bc = np.ascontiguousarray(codes, dtype=np.int32)
                bl = [str(u) for u in uniques]
            self._base_codes_cache = (bc, bl)
        bc, bl = self._base_codes_cache
        return np.ascontiguousarray(bc[self._row_map], dtype=np.int32), bl

    def get_numeric(self) -> np.ndarray:
        if self._base_num_cache is None:
            b = self._base
            if isinstance(b, pd.Categorical):
                cat_num = pd.to_numeric(b.categories, errors="coerce").to_numpy(dtype=np.float64, na_value=np.nan)
                c = b.codes
                if len(cat_num) == 0:
                    self._base_num_cache = np.full(len(c), np.nan, dtype=np.float64)
                else:
                    self._base_num_cache = np.where(c >= 0, cat_num[np.clip(c, 0, len(cat_num) - 1)], np.nan)
            elif np.issubdtype(b.dtype, np.floating):
                self._base_num_cache = np.ascontiguousarray(b, dtype=np.float64)
            elif np.issubdtype(b.dtype, np.number) and b.dtype != np.bool_:
                self._base_num_cache = b.astype(np.float64)
            else:
                self._base_num_cache = pd.to_numeric(pd.Series(b, copy=False), errors="coerce").to_numpy(
                    dtype=np.float64, na_value=np.nan
                )
        return np.ascontiguousarray(self._base_num_cache[self._row_map], dtype=np.float64)


class ColumnarTable:
    """Contiguous NumPy columnar store with cached numeric/category projections."""

    def __init__(
        self,
        columns: dict[str, np.ndarray] | None = None,
        meta: dict[str, ColumnMeta] | None = None,
        row_state: RowStateArray | None = None,
    ) -> None:
        self._columns: dict[str, np.ndarray] = {}
        self.meta: dict[str, ColumnMeta] = {}
        self._n_rows: int = 0
        self._numeric_cache: dict[str, np.ndarray] = {}
        self._codes_cache: dict[str, tuple[np.ndarray, list[str]]] = {}

        if columns:
            lengths = {len(v) for v in columns.values()}
            if len(lengths) > 1:
                raise ValueError(f"Column lengths must match, got {lengths}")
            self._n_rows = next(iter(lengths), 0)
            for k, arr in columns.items():
                name = str(k)
                if isinstance(arr, IndexedColumnView):
                    self._columns[name] = arr  # type: ignore[assignment]
                elif isinstance(arr, pd.Categorical):
                    self._columns[name] = arr  # type: ignore[assignment]
                    self._codes_cache[name] = (
                        np.ascontiguousarray(arr.codes, dtype=np.int32),
                        [str(c) for c in arr.categories],
                    )
                else:
                    self._columns[name] = np.ascontiguousarray(arr)
                if meta and name in meta:
                    self.meta[name] = meta[name]
                else:
                    col_obj = self._columns[name]
                    base_obj = col_obj._base if isinstance(col_obj, IndexedColumnView) else col_obj
                    is_num = (
                        not isinstance(base_obj, pd.Categorical)
                        and np.issubdtype(base_obj.dtype, np.number)
                        and base_obj.dtype != np.bool_
                    )
                    mtype = ModelingType.CONTINUOUS if is_num else ModelingType.NOMINAL
                    self.meta[name] = ColumnMeta(name=name, modeling_type=mtype)

        self.row_state: RowStateArray = (
            row_state if row_state is not None else RowStateArray(self._n_rows)
        )
        if len(self.row_state) != self._n_rows:
            self.row_state.resize(self._n_rows)

    @property
    def n_rows(self) -> int:
        return self._n_rows

    @property
    def columns(self) -> list[str]:
        return list(self._columns.keys())

    def __len__(self) -> int:
        return self._n_rows

    def __contains__(self, col: str) -> bool:
        return col in self._columns

    # ── Zero-copy & cached projections ───────────────────────────────────
    def get_array(self, col: str) -> np.ndarray:
        return self._columns[col]

    def get_numeric(self, col: str) -> np.ndarray:
        """Return a contiguous float64 view/array for `col`, coercing non-numeric to NaN."""
        if col in self._numeric_cache:
            return self._numeric_cache[col]
        arr = self._columns[col]
        if isinstance(arr, IndexedColumnView):
            out = arr.get_numeric()
        elif isinstance(arr, pd.Categorical):
            cat_num = pd.to_numeric(arr.categories, errors="coerce").to_numpy(dtype=np.float64, na_value=np.nan)
            codes = arr.codes
            if len(cat_num) == 0:
                out = np.full(len(codes), np.nan, dtype=np.float64)
            else:
                out = np.where(codes >= 0, cat_num[np.clip(codes, 0, len(cat_num) - 1)], np.nan)
        elif np.issubdtype(arr.dtype, np.floating):
            out = np.ascontiguousarray(arr, dtype=np.float64)
        elif np.issubdtype(arr.dtype, np.number) and arr.dtype != np.bool_:
            out = arr.astype(np.float64)
        else:
            out = pd.to_numeric(pd.Series(arr, copy=False), errors="coerce").to_numpy(
                dtype=np.float64, na_value=np.nan
            )
        self._numeric_cache[col] = out
        return out

    def get_codes(self, col: str) -> tuple[np.ndarray, list[str]]:
        """Return (int32 codes array, ordered unique display labels) for fast grouping."""
        if col in self._codes_cache:
            return self._codes_cache[col]
        arr = self._columns[col]
        vlabels = self.meta[col].value_labels if col in self.meta else {}
        if isinstance(arr, IndexedColumnView) and not vlabels:
            codes_i32, labels = arr.get_codes()
            self._codes_cache[col] = (codes_i32, labels)
            return codes_i32, labels
        if isinstance(arr, pd.Categorical) and not vlabels:
            codes_i32 = np.ascontiguousarray(arr.codes, dtype=np.int32)
            labels = [str(u) for u in arr.categories]
            self._codes_cache[col] = (codes_i32, labels)
            return codes_i32, labels
        if isinstance(arr, IndexedColumnView):
            arr = arr.materialize()
        s = pd.Series(arr, copy=False)
        if vlabels:
            s = s.map(lambda v: vlabels.get(v, v))
        codes, uniques = pd.factorize(s, sort=False)
        codes_i32 = np.ascontiguousarray(codes, dtype=np.int32)
        labels = [str(u) for u in uniques]
        self._codes_cache[col] = (codes_i32, labels)
        return codes_i32, labels

    def format_value(self, col: str, val: Any) -> str:
        """Apply Value Labels and numeric format if configured."""
        meta = self.meta.get(col)
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return ""
        if meta and meta.value_labels and val in meta.value_labels:
            return str(meta.value_labels[val])
        if isinstance(val, (float, np.floating)):
            if meta and meta.fmt:
                try:
                    return format(float(val), meta.fmt)
                except Exception:
                    pass
            return f"{float(val):.6g}"
        return str(val)

    def invalidate_column_cache(self, col: str | None = None) -> None:
        if col is None:
            self._numeric_cache.clear()
            self._codes_cache.clear()
        else:
            self._numeric_cache.pop(col, None)
            self._codes_cache.pop(col, None)

    # ── Schema & Metadata mutation ───────────────────────────────────────
    def set_modeling_type(self, col: str, modeling_type: str | ModelingType) -> bool:
        if col not in self._columns:
            return False
        mtype = ModelingType.parse(modeling_type)
        self.meta[col].modeling_type = mtype
        col_arr = self._columns[col]
        base_arr = col_arr._base if isinstance(col_arr, IndexedColumnView) else col_arr
        if mtype == ModelingType.CONTINUOUS and (
            isinstance(base_arr, pd.Categorical) or not np.issubdtype(base_arr.dtype, np.number)
        ):
            self._columns[col] = self.get_numeric(col)
        self.invalidate_column_cache(col)
        return True

    def set_value_labels(self, col: str, labels: dict[Any, str]) -> None:
        if col in self.meta:
            self.meta[col].value_labels = dict(labels)
            self._codes_cache.pop(col, None)

    def add_column(
        self,
        name: str,
        array: np.ndarray,
        meta: ColumnMeta | None = None,
        *,
        overwrite: bool = True,
    ) -> None:
        arr = np.ascontiguousarray(array)
        if self._columns and len(arr) != self._n_rows:
            raise ValueError(f"Expected {self._n_rows} rows, got {len(arr)}")
        if not self._columns:
            self._n_rows = len(arr)
            self.row_state.resize(self._n_rows)
        if not overwrite and name in self._columns:
            raise ValueError(f"Column {name!r} already exists")
        self._columns[name] = arr
        if meta is not None:
            self.meta[name] = meta
        else:
            mtype = (
                ModelingType.CONTINUOUS
                if np.issubdtype(arr.dtype, np.number) and arr.dtype != np.bool_
                else ModelingType.NOMINAL
            )
            self.meta[name] = ColumnMeta(name=name, modeling_type=mtype)
        self.invalidate_column_cache(name)

    def drop_column(self, name: str) -> None:
        self._columns.pop(name, None)
        self.meta.pop(name, None)
        self.invalidate_column_cache(name)

    # ── DataFrame interop ────────────────────────────────────────────────
    @classmethod
    def from_dataframe(
        cls,
        df: pd.DataFrame,
        *,
        modeling_types: dict[str, ModelingType | str] | None = None,
        specs_by_col: dict[str, dict[str, float | None]] | None = None,
        column_sources: dict[str, str] | None = None,
        row_state: RowStateArray | None = None,
    ) -> "ColumnarTable":
        cols: dict[str, np.ndarray] = {}
        metas: dict[str, ColumnMeta] = {}
        mtypes = modeling_types or {}
        specs = specs_by_col or {}
        sources = column_sources or {}

        used_names: set[str] = set()
        for idx_col, col in enumerate(df.columns):
            base_name = str(col)
            name = base_name
            if name in used_names:
                suffix = 2
                while f"{base_name} {suffix}" in used_names:
                    suffix += 1
                name = f"{base_name} {suffix}"
            used_names.add(name)
            series = df.iloc[:, idx_col]
            if isinstance(series.dtype, pd.CategoricalDtype):
                cat_arr = series.array
                mt = ModelingType.parse(mtypes[name]) if name in mtypes else ModelingType.NOMINAL
                cols[name] = cat_arr  # type: ignore[assignment]
            else:
                arr = series.to_numpy(copy=False)
                if name in mtypes:
                    mt = ModelingType.parse(mtypes[name])
                elif pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
                    mt = ModelingType.CONTINUOUS
                else:
                    mt = ModelingType.NOMINAL
                cols[name] = np.ascontiguousarray(arr)
            metas[name] = ColumnMeta(
                name=name,
                modeling_type=mt,
                spec=dict(specs[name]) if name in specs else None,
                source=sources.get(name, ""),
            )
        rs = row_state if row_state is not None else RowStateArray(len(df))
        return cls(columns=cols, meta=metas, row_state=rs)

    def to_dataframe(self, *, active_only: bool = False, visible_only: bool = False) -> pd.DataFrame:
        def _mat(v: Any) -> Any:
            return v.materialize() if isinstance(v, IndexedColumnView) else v

        if visible_only:
            mask = self.row_state.visible_mask()
            idx = np.flatnonzero(mask)
            data = {k: _mat(v[idx]) for k, v in self._columns.items()}
            return pd.DataFrame(data, index=idx)
        if active_only:
            mask = self.row_state.active_mask()
            if mask.all():
                return pd.DataFrame({k: _mat(v) for k, v in self._columns.items()}, copy=False)
            idx = np.flatnonzero(mask)
            data = {k: _mat(v[idx]) for k, v in self._columns.items()}
            return pd.DataFrame(data, index=idx)
        return pd.DataFrame({k: _mat(v) for k, v in self._columns.items()}, copy=False)

    def subset(self, indices: np.ndarray) -> "ColumnarTable":
        idx = np.asarray(indices, dtype=np.int64)
        new_cols = {
            k: (
                v[idx]
                if isinstance(v, (pd.Categorical, IndexedColumnView))
                else np.ascontiguousarray(v[idx])
            )
            for k, v in self._columns.items()
        }
        new_meta = {
            k: ColumnMeta(
                name=m.name,
                modeling_type=m.modeling_type,
                value_labels=dict(m.value_labels),
                fmt=m.fmt,
                formula=m.formula,
                spec=dict(m.spec) if m.spec else None,
                source=m.source,
            )
            for k, m in self.meta.items()
        }
        return ColumnarTable(
            columns=new_cols,
            meta=new_meta,
            row_state=self.row_state.subset(idx),
        )

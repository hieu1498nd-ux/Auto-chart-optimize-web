"""JMP-style data table model backed by ColumnarTable & RowStateArray bitmask."""
from __future__ import annotations

from typing import Any, Iterable

import numpy as np
import pandas as pd
from PySide6.QtCore import QObject, Signal

from core.columnar_table import ColumnMeta, ColumnarTable, IndexedColumnView, ModelingType
from core.row_state import RowStateArray


def _coerce_numeric_series_if_applicable(series: pd.Series) -> tuple[pd.Series, bool]:
    """Coerce an object/string series to numeric when >=85% of non-empty values are valid numbers.

    Preserves leading-zero code strings (e.g. '00123') and bool/datetime columns as non-numeric.
    """
    if pd.api.types.is_bool_dtype(series) or pd.api.types.is_datetime64_any_dtype(series):
        return series, False
    if pd.api.types.is_numeric_dtype(series):
        return series, True

    non_null = series.dropna()
    if non_null.empty:
        return series, False
    s_str = non_null.astype(str).str.strip()
    non_empty = s_str[s_str != ""]
    if non_empty.empty:
        return series, False

    for val in non_empty.iloc[:200]:
        if (len(val) > 1 and val.startswith("0") and not val.startswith("0.")) or (
            len(val) > 2 and val.startswith("-0") and not val.startswith("-0.")
        ):
            return series, False

    parsed = pd.to_numeric(non_empty, errors="coerce")
    finite_count = int(np.isfinite(parsed.to_numpy(dtype=float, na_value=np.nan)).sum())
    if finite_count == 0:
        return series, False
    if finite_count / len(non_empty) >= 0.85:
        coerced = pd.to_numeric(series, errors="coerce")
        return coerced, True
    return series, False


def _detect_column_type(series: pd.Series) -> str:
    """Return 'Numeric' for numeric non-bool series, else 'Character'."""
    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        return "Numeric"
    return "Character"


def _extract_spec_bounds(
    spec: dict[str, float | None] | None,
) -> tuple[float | None, float | None, float | None]:
    """Extract (lsl, target, usl) from a spec dict, supporting common key casings."""
    if not spec:
        return None, None, None
    lsl = spec.get("LSL") if "LSL" in spec else spec.get("lsl")
    usl = spec.get("USL") if "USL" in spec else spec.get("usl")
    target = (
        spec.get("Target")
        if "Target" in spec
        else spec.get("target", spec.get("Nominal", spec.get("nominal")))
    )
    return (
        float(lsl) if lsl is not None else None,
        float(target) if target is not None else None,
        float(usl) if usl is not None else None,
    )


class JMPDataTableModel(QObject):
    """Reactive data-table model holding ColumnarTable, RowStateArray, specs, and DataFrame facade."""

    selectionChanged = Signal(object)
    rowStatesChanged = Signal()
    specsChanged = Signal()
    dataChanged = Signal()

    def __init__(
        self,
        df: pd.DataFrame | None = None,
        name: str = "Data Table",
        source_info: str = "",
        specs_by_col: dict[str, dict[str, float | None]] | None = None,
        sn_column: str = "",
        column_types: dict[str, str] | None = None,
        column_sources: dict[str, str] | None = None,
        modeling_types: dict[str, str | ModelingType] | None = None,
        selected_rows: set[int] | None = None,
        excluded_rows: set[int] | None = None,
        hidden_rows: set[int] | None = None,
        labeled_rows: set[int] | None = None,
        parent_model: "JMPDataTableModel | None" = None,
        stack_depth: int = 0,
        copy_df: bool = True,
        precomputed_table: ColumnarTable | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        if df is None and precomputed_table is not None:
            self._df: pd.DataFrame | None = None
        elif df is None:
            self._df = pd.DataFrame()
        elif copy_df:
            self._df = df.copy()
        else:
            self._df = df
        self.name: str = name
        self.source_info: str = source_info
        self.parent_model: JMPDataTableModel | None = parent_model
        self.stack_depth: int = int(stack_depth)
        self.specs_by_col: dict[str, dict[str, float | None]] = (
            {str(k): dict(v) for k, v in specs_by_col.items()}
            if specs_by_col is not None
            else {}
        )
        self.sn_column: str = sn_column

        provided_types = column_types or {}
        provided_mtypes = modeling_types or {}
        self.column_types: dict[str, str] = {}
        resolved_mtypes: dict[str, ModelingType] = {}

        if self._df is None and precomputed_table is not None:
            for col_name in precomputed_table.columns:
                if col_name in provided_types:
                    self.column_types[col_name] = provided_types[col_name]
                else:
                    m = precomputed_table.meta.get(col_name)
                    if m is not None and m.modeling_type == ModelingType.CONTINUOUS:
                        self.column_types[col_name] = "Numeric"
                    else:
                        self.column_types[col_name] = "Character"
                if col_name in provided_mtypes:
                    resolved_mtypes[col_name] = ModelingType.parse(provided_mtypes[col_name])
                elif col_name in precomputed_table.meta:
                    resolved_mtypes[col_name] = precomputed_table.meta[col_name].modeling_type
                else:
                    resolved_mtypes[col_name] = (
                        ModelingType.CONTINUOUS
                        if self.column_types[col_name] == "Numeric"
                        else ModelingType.NOMINAL
                    )
            n_rows = precomputed_table.n_rows
        else:
            assert self._df is not None
            for col in self._df.columns:
                col_name = str(col)
                if col_name in provided_types:
                    self.column_types[col_name] = provided_types[col_name]
                elif col_name == self.sn_column:
                    self.column_types[col_name] = _detect_column_type(self._df[col])
                else:
                    coerced, is_num = _coerce_numeric_series_if_applicable(self._df[col])
                    if is_num:
                        self._df[col] = coerced
                        self.column_types[col_name] = "Numeric"
                    else:
                        self.column_types[col_name] = "Character"

                if col_name in provided_mtypes:
                    resolved_mtypes[col_name] = ModelingType.parse(provided_mtypes[col_name])
                elif self.column_types[col_name] == "Numeric":
                    resolved_mtypes[col_name] = ModelingType.CONTINUOUS
                else:
                    resolved_mtypes[col_name] = ModelingType.NOMINAL
            n_rows = len(self._df)

        self.column_sources: dict[str, str] = (
            {str(k): str(v) for k, v in column_sources.items()}
            if column_sources is not None
            else {}
        )

        self.row_state = RowStateArray(n_rows, parent=self)
        if precomputed_table is not None and len(precomputed_table.row_state) == n_rows:
            self.row_state.flags[:] = precomputed_table.row_state.flags
            self.row_state.color_idx[:] = precomputed_table.row_state.color_idx
            self.row_state.marker_idx[:] = precomputed_table.row_state.marker_idx
        if selected_rows:
            self.row_state.set_selected(selected_rows, emit=False)
        if excluded_rows:
            self.row_state.set_excluded(excluded_rows, True, emit=False)
        if hidden_rows:
            self.row_state.set_hidden(hidden_rows, True, emit=False)
        if labeled_rows:
            self.row_state.set_labeled(labeled_rows, True, emit=False)

        if precomputed_table is not None:
            self.table = precomputed_table
            self.table.row_state = self.row_state
        else:
            assert self._df is not None
            self.table = ColumnarTable.from_dataframe(
                self._df,
                modeling_types=resolved_mtypes,
                specs_by_col=self.specs_by_col,
                column_sources=self.column_sources,
                row_state=self.row_state,
            )

        self.row_state.selectionChanged.connect(
            lambda _mask: self.selectionChanged.emit(self.selected_rows)
        )
        self.row_state.statesChanged.connect(self.rowStatesChanged.emit)

    @property
    def df(self) -> pd.DataFrame:
        if self._df is None:
            self._df = self.table.to_dataframe()
        return self._df

    @df.setter
    def df(self, value: pd.DataFrame) -> None:
        self._df = value

    @classmethod
    def from_columnar_table(
        cls,
        table: ColumnarTable,
        *,
        name: str = "Data Table",
        source_info: str = "",
        sn_column: str = "",
        specs_by_col: dict[str, dict[str, float | None]] | None = None,
        parent_model: "JMPDataTableModel | None" = None,
        stack_depth: int = 0,
        parent: QObject | None = None,
    ) -> "JMPDataTableModel":
        """Wrap an existing ColumnarTable without duplicating column buffers or losing row states."""
        col_types = {
            c: ("Numeric" if m.modeling_type == ModelingType.CONTINUOUS else "Character")
            for c, m in table.meta.items()
        }
        specs: dict[str, dict[str, float | None]] = (
            {str(k): dict(v) for k, v in specs_by_col.items()} if specs_by_col else {}
        )
        for c, m in table.meta.items():
            if m.spec:
                specs[c] = dict(m.spec)
        sources = {c: m.source for c, m in table.meta.items() if m.source}
        model = cls(
            df=None,
            name=name,
            source_info=source_info,
            specs_by_col=specs,
            sn_column=sn_column,
            column_types=col_types,
            column_sources=sources,
            parent_model=parent_model,
            stack_depth=stack_depth,
            copy_df=False,
            precomputed_table=table,
            parent=parent,
        )
        return model

    @property
    def root_model(self) -> "JMPDataTableModel":
        """Walk parent_model links back to the original unstacked/mapped model."""
        cur: JMPDataTableModel = self
        seen: set[int] = {id(cur)}
        while cur.parent_model is not None and id(cur.parent_model) not in seen:
            cur = cur.parent_model
            seen.add(id(cur))
        return cur

    def lineage_models(self) -> list["JMPDataTableModel"]:
        """Return ordered lineage from root_model down to self without duplicates."""
        chain: list[JMPDataTableModel] = []
        seen: set[int] = set()
        cur: JMPDataTableModel | None = self
        while cur is not None and id(cur) not in seen:
            chain.append(cur)
            seen.add(id(cur))
            cur = cur.parent_model
        chain.reverse()
        return chain

    # ── Backward-compatible set[int] properties backed by RowStateArray ──
    @property
    def selected_rows(self) -> set[int]:
        return set(self.row_state.selected_indices().tolist())

    @selected_rows.setter
    def selected_rows(self, rows: Iterable[int]) -> None:
        self.row_state.set_selected(rows, mode="replace", emit=False)

    @property
    def excluded_rows(self) -> set[int]:
        return set(self.row_state.excluded_indices().tolist())

    @excluded_rows.setter
    def excluded_rows(self, rows: Iterable[int]) -> None:
        self.row_state.clear_exclusions(emit=False)
        self.row_state.set_excluded(rows, True, emit=False)

    @property
    def hidden_rows(self) -> set[int]:
        return set(self.row_state.hidden_indices().tolist())

    @hidden_rows.setter
    def hidden_rows(self, rows: Iterable[int]) -> None:
        self.row_state.clear_hidden(emit=False)
        self.row_state.set_hidden(rows, True, emit=False)

    @property
    def labeled_rows(self) -> set[int]:
        return set(self.row_state.labeled_indices().tolist())

    @labeled_rows.setter
    def labeled_rows(self, rows: Iterable[int]) -> None:
        self.row_state.clear_labeled(emit=False)
        self.row_state.set_labeled(rows, True, emit=False)

    def sync_table_from_df(self) -> None:
        """Rebuild ColumnarTable views after DataFrame column/row mutations."""
        mtypes = {c: self.table.meta[c].modeling_type for c in self.table.columns if c in self.table.meta}
        for col in self.df.columns:
            cn = str(col)
            if cn not in mtypes:
                mtypes[cn] = (
                    ModelingType.CONTINUOUS
                    if self.column_types.get(cn) == "Numeric"
                    else ModelingType.NOMINAL
                )
        if len(self.row_state) != len(self.df):
            self.row_state.resize(len(self.df))
        self.table = ColumnarTable.from_dataframe(
            self.df,
            modeling_types=mtypes,
            specs_by_col=self.specs_by_col,
            column_sources=self.column_sources,
            row_state=self.row_state,
        )

    @staticmethod
    def _filter_valid_rows(rows: Iterable[int], n_rows: int) -> set[int]:
        return {int(r) for r in rows if 0 <= int(r) < n_rows}

    def set_selected_rows(self, rows: Iterable[int] | np.ndarray, mode: str = "replace") -> None:
        """Replace/update active row selection via RowStateArray and emit selectionChanged."""
        self.row_state.set_selected(rows, mode=mode, emit=True)  # type: ignore[arg-type]

    def invert_selection(self) -> None:
        self.row_state.invert_selection(emit=True)

    def select_by_sn(self, sns: set[str]) -> None:
        """Vectorized selection of all rows whose sn_column value matches any string in sns."""
        if not self.sn_column or self.sn_column not in self.df.columns or not sns:
            self.row_state.clear_selection(emit=True)
            return
        target_sns = {str(s) for s in sns}
        col_series = self.df[self.sn_column]
        mask = col_series.notna().to_numpy() & col_series.astype(str).isin(target_sns).to_numpy()
        self.row_state.set_selected(mask, mode="replace", emit=True)

    def exclude_rows(self, rows: Iterable[int] | np.ndarray) -> None:
        self.row_state.set_excluded(rows, True, emit=True)

    def clear_exclusions(self) -> None:
        self.row_state.clear_exclusions(emit=True)

    def hide_rows(self, rows: Iterable[int] | np.ndarray, value: bool = True) -> None:
        self.row_state.set_hidden(rows, value, emit=True)

    def clear_hidden(self) -> None:
        self.row_state.clear_hidden(emit=True)

    def label_rows(self, rows: Iterable[int] | np.ndarray, value: bool = True) -> None:
        self.row_state.set_labeled(rows, value, emit=True)

    def numeric_columns(self) -> list[str]:
        cols = self._df.columns if self._df is not None else self.table.columns
        return [
            str(col)
            for col in cols
            if self.column_types.get(str(col)) == "Numeric"
        ]

    def character_columns(self) -> list[str]:
        cols = self._df.columns if self._df is not None else self.table.columns
        return [
            str(col)
            for col in cols
            if self.column_types.get(str(col)) != "Numeric"
        ]

    def get_modeling_type(self, col: str) -> ModelingType:
        if col in self.table.meta:
            return self.table.meta[col].modeling_type
        return ModelingType.CONTINUOUS if self.column_types.get(col) == "Numeric" else ModelingType.NOMINAL

    def set_modeling_type(self, col: str, modeling_type: str | ModelingType, *, emit_signal: bool = True) -> bool:
        if col not in self.df.columns:
            return False
        mt = ModelingType.parse(modeling_type)
        if mt == ModelingType.CONTINUOUS:
            self.df[col] = pd.to_numeric(self.df[col], errors="coerce")
            self.column_types[col] = "Numeric"
        else:
            if not pd.api.types.is_numeric_dtype(self.df[col]):
                s = self.df[col]
                if isinstance(s.dtype, pd.CategoricalDtype):
                    s = s.astype(object)
                self.df[col] = s.where(s.notna(), "").astype(str)
            self.column_types[col] = "Character"
        self.sync_table_from_df()
        self.table.set_modeling_type(col, mt)
        if emit_signal:
            self.dataChanged.emit()
        return True

    @staticmethod
    def strip_source_prefix(col: str) -> str:
        for prefix in ("ML: ", "BM: ", "Raw: "):
            if col.startswith(prefix):
                return col[len(prefix):]
        return col

    def display_column_name(self, col: str) -> str:
        return self.strip_source_prefix(str(col))

    def export_dataframe(self, active_only: bool = False) -> pd.DataFrame:
        df_out = self.active_dataframe() if active_only else self.df.copy()
        df_out.columns = [self.strip_source_prefix(str(c)) for c in df_out.columns]
        return df_out

    def set_column_type(self, col: str, new_type: str, *, emit_signal: bool = True) -> bool:
        """Convert a column between Numeric ('Continuous'), 'Ordinal', and Character ('Nominal')."""
        if col not in self.df.columns:
            return False
        norm = new_type.strip().lower()
        if norm in ("numeric", "continuous"):
            self.df[col] = pd.to_numeric(self.df[col], errors="coerce")
            self.column_types[col] = "Numeric"
            mt = ModelingType.CONTINUOUS
        elif norm == "ordinal":
            self.column_types[col] = "Character"
            mt = ModelingType.ORDINAL
        elif norm in ("character", "nominal"):
            s = self.df[col]
            if isinstance(s.dtype, pd.CategoricalDtype):
                s = s.astype(object)
            self.df[col] = s.where(s.notna(), "").astype(str)
            self.column_types[col] = "Character"
            mt = ModelingType.NOMINAL
        else:
            return False
        self.sync_table_from_df()
        self.table.set_modeling_type(col, mt)
        if emit_signal:
            self.dataChanged.emit()
        return True

    def active_dataframe(self) -> pd.DataFrame:
        """Return DataFrame with excluded rows removed (vectorized mask, no Python loop)."""
        active_mask = self.row_state.active_mask()
        if active_mask.all():
            return self.df
        return self.df.iloc[np.flatnonzero(active_mask)]

    def compute_fail_mask(self, cols: list[str] | None = None) -> np.ndarray:
        n_rows = len(self.df)
        mask = np.zeros(n_rows, dtype=bool)
        if n_rows == 0:
            return mask

        target_cols = (
            [c for c in cols if c in self.df.columns]
            if cols is not None
            else [str(c) for c in self.df.columns if str(c) in self.specs_by_col]
        )

        for col in target_cols:
            lsl, _, usl = _extract_spec_bounds(self.specs_by_col.get(col))
            if lsl is None and usl is None:
                continue
            vals = self.table.get_numeric(col) if col in self.table else pd.to_numeric(self.df[col], errors="coerce").to_numpy(dtype=float)
            if usl is not None:
                mask |= vals > usl
            if lsl is not None:
                mask |= vals < lsl
        return mask

    def fail_summary_df(self) -> pd.DataFrame:
        summary_cols = [
            "Column",
            "N",
            "LSL",
            "Target",
            "USL",
            "Fail Low",
            "Fail High",
            "Fail Total",
            "Yield (%)",
        ]
        active_df = self.active_dataframe()
        rows: list[dict[str, Any]] = []

        for col in self.df.columns:
            col_name = str(col)
            if col_name not in self.specs_by_col:
                continue
            lsl, target, usl = _extract_spec_bounds(self.specs_by_col[col_name])
            series = pd.to_numeric(active_df[col_name], errors="coerce").dropna()
            n_valid = int(len(series))

            fail_low = int((series < lsl).sum()) if lsl is not None else 0
            fail_high = int((series > usl).sum()) if usl is not None else 0
            fail_mask = pd.Series(False, index=series.index)
            if lsl is not None:
                fail_mask |= series < lsl
            if usl is not None:
                fail_mask |= series > usl
            fail_total = int(fail_mask.sum())
            yield_pct = ((n_valid - fail_total) / n_valid * 100.0) if n_valid > 0 else 0.0

            rows.append(
                {
                    "Column": col_name,
                    "N": n_valid,
                    "LSL": lsl,
                    "Target": target,
                    "USL": usl,
                    "Fail Low": fail_low,
                    "Fail High": fail_high,
                    "Fail Total": fail_total,
                    "Yield (%)": round(yield_pct, 2),
                }
            )

        if not rows:
            return pd.DataFrame(columns=summary_cols)
        return pd.DataFrame(rows, columns=summary_cols)


def stack_dataframe(
    model: JMPDataTableModel,
    stack_cols: list[str],
    *,
    data_col: str = "Data",
    label_col: str = "Label",
    output_name: str = "Stacked Data",
    keep_non_stacked: str = "all",
    keep_cols: list[str] | None = None,
    stack_by_row: bool = True,
    eliminate_missing: bool = False,
    move_to: str = "last",
) -> JMPDataTableModel:
    """Stack measurement columns into (label_col, data_col) while preserving non-stacked columns and specs."""
    src_cols = list(model._df.columns) if model._df is not None else list(model.table.columns)
    src_col_strs = [str(c) for c in src_cols]
    src_col_set = set(src_col_strs)
    valid_stack_cols = [c for c in stack_cols if c in src_col_set]
    stack_set = set(valid_stack_cols)
    all_non_stacked = [c for c in src_col_strs if c not in stack_set]

    if keep_non_stacked == "none":
        kept_non_stacked: list[str] = []
    elif keep_non_stacked in ("selected", "custom") or keep_cols is not None:
        requested = set(keep_cols or [])
        kept_non_stacked = [c for c in all_non_stacked if c in requested]
    else:
        kept_non_stacked = all_non_stacked

    # Separate 2nd+ stack columns cleanly so prior Label/Data columns are never overwritten
    existing_kept_set = set(kept_non_stacked)
    def _unique_col_name(base: str, used: set[str]) -> str:
        if base not in used:
            return base
        idx = 2
        while f"{base} {idx}" in used:
            idx += 1
        return f"{base} {idx}"

    label_col = _unique_col_name(label_col, existing_kept_set)
    existing_kept_set.add(label_col)
    data_col = _unique_col_name(data_col, existing_kept_set)

    n_rows = len(model._df) if model._df is not None else model.table.n_rows
    if not valid_stack_cols or n_rows == 0:
        empty_cols = (
            [label_col, data_col] + kept_non_stacked
            if move_to == "first"
            else kept_non_stacked + [label_col, data_col]
        )
        empty_df = pd.DataFrame(columns=empty_cols)
        col_types = {
            c: model.column_types.get(c, "Character") for c in kept_non_stacked
        }
        col_types[label_col] = "Character"
        col_types[data_col] = "Numeric"
        # Preserve ALL existing specs (including categories stacked in earlier Stack #1, #2, ...)
        new_specs: dict[str, dict[str, float | None]] = {
            str(k): dict(v) for k, v in model.specs_by_col.items()
        }
        new_sources = {
            c: model.column_sources[c]
            for c in kept_non_stacked
            if c in model.column_sources
        }
        return JMPDataTableModel(
            df=empty_df,
            name=output_name,
            source_info=f"Stacked from {model.name}",
            specs_by_col=new_specs,
            sn_column=model.sn_column if model.sn_column in empty_cols else "",
            column_types=col_types,
            column_sources=new_sources,
            parent_model=model,
            stack_depth=model.stack_depth + 1,
        )

    n_stack = len(valid_stack_cols)
    all_non_numeric = all(model.column_types.get(c) != "Numeric" for c in valid_stack_cols)
    if all_non_numeric:
        str_cols = []
        for c in valid_stack_cols:
            arr_s = model.table.get_array(c) if c in model.table else model.df[c].to_numpy(copy=False)
            if isinstance(arr_s, IndexedColumnView):
                arr_s = arr_s.materialize()
            str_cols.append(np.asarray(arr_s, dtype=object))
        stacked_matrix = np.column_stack(str_cols)
        val_dtype = object
    else:
        num_cols = [
            model.table.get_numeric(c)
            if c in model.table
            else pd.to_numeric(model.df[c], errors="coerce").to_numpy(dtype=np.float64)
            for c in valid_stack_cols
        ]
        stacked_matrix = np.column_stack(num_cols)
        val_dtype = np.float64

    use_cat = (n_rows * n_stack) >= 2_000
    if stack_by_row:
        row_idx = np.repeat(np.arange(n_rows, dtype=np.int64), n_stack)
        if use_cat:
            label_codes = np.tile(np.arange(n_stack, dtype=np.int32), n_rows)
        else:
            labels = np.tile(np.array(valid_stack_cols, dtype=object), n_rows)
        values = np.ascontiguousarray(stacked_matrix.ravel(order="C"), dtype=val_dtype)
    else:
        row_idx = np.tile(np.arange(n_rows, dtype=np.int64), n_stack)
        if use_cat:
            label_codes = np.repeat(np.arange(n_stack, dtype=np.int32), n_rows)
        else:
            labels = np.repeat(np.array(valid_stack_cols, dtype=object), n_rows)
        values = np.ascontiguousarray(stacked_matrix.ravel(order="F"), dtype=val_dtype)

    if eliminate_missing:
        if all_non_numeric:
            keep_mask = np.array([v is not None and not (isinstance(v, float) and np.isnan(v)) and str(v) != "" for v in values], dtype=bool)
        else:
            keep_mask = np.isfinite(values)
    else:
        keep_mask = None
    effective_idx = row_idx[keep_mask] if keep_mask is not None else row_idx

    if move_to == "first":
        ordered_cols = [label_col, data_col] + kept_non_stacked
    else:
        ordered_cols = kept_non_stacked + [label_col, data_col]

    row_map_i32 = np.ascontiguousarray(effective_idx, dtype=np.int32) if use_cat else None
    shared_composed_maps: dict[int, np.ndarray] = {}
    data_dict: dict[str, object] | None = None if use_cat else {}
    table_cols: dict[str, Any] = {}
    for col in ordered_cols:
        if col == label_col:
            if use_cat:
                lc = label_codes[keep_mask] if keep_mask is not None else label_codes
                table_cols[col] = pd.Categorical.from_codes(lc, categories=valid_stack_cols)
            else:
                arr_lbl = np.ascontiguousarray(labels[keep_mask] if keep_mask is not None else labels)
                assert data_dict is not None
                data_dict[col] = arr_lbl
                table_cols[col] = arr_lbl
        elif col == data_col:
            arr_val = np.ascontiguousarray(values[keep_mask] if keep_mask is not None else values)
            if data_dict is not None:
                data_dict[col] = arr_val
            table_cols[col] = arr_val
        else:
            src_arr = model.table.get_array(col) if col in model.table else model.df[col].to_numpy(copy=False)
            if use_cat and row_map_i32 is not None:
                # True zero-copy 1-hop IndexedColumnView sharing ONE composed row_map per parent map
                if isinstance(src_arr, IndexedColumnView):
                    rm_key = id(src_arr._row_map)
                    composed = shared_composed_maps.get(rm_key)
                    if composed is None:
                        composed = np.ascontiguousarray(src_arr._row_map[row_map_i32], dtype=np.int32)
                        shared_composed_maps[rm_key] = composed
                    table_cols[col] = IndexedColumnView(src_arr, row_map_i32, precomposed_row_map=composed)
                else:
                    table_cols[col] = IndexedColumnView(src_arr, row_map_i32, precomposed_row_map=row_map_i32)
            else:
                if isinstance(src_arr, IndexedColumnView):
                    mat_arr = src_arr[effective_idx].materialize()
                elif isinstance(src_arr, pd.Categorical):
                    mat_arr = src_arr[effective_idx]
                else:
                    mat_arr = np.ascontiguousarray(src_arr[effective_idx])
                assert data_dict is not None
                data_dict[col] = mat_arr
                table_cols[col] = mat_arr

    result_df = None if use_cat else pd.DataFrame(data_dict, copy=False)

    col_types = {
        c: model.column_types.get(c, "Character")
        for c in kept_non_stacked
    }
    col_types[label_col] = "Character"
    col_types[data_col] = "Character" if all_non_numeric else "Numeric"

    # Preserve ALL existing specs (including label categories from prior stacks)
    new_specs: dict[str, dict[str, float | None]] = {
        str(k): dict(v) for k, v in model.specs_by_col.items()
    }

    sn_col = model.sn_column if model.sn_column in ordered_cols else ""
    new_sources = {
        c: model.column_sources[c]
        for c in kept_non_stacked
        if c in model.column_sources
    }

    tbl_meta: dict[str, ColumnMeta] = {}
    for c in ordered_cols:
        src_m = model.table.meta.get(c) if c in kept_non_stacked else None
        mt = (
            src_m.modeling_type
            if src_m is not None
            else (ModelingType.CONTINUOUS if col_types.get(c) == "Numeric" else ModelingType.NOMINAL)
        )
        tbl_meta[c] = ColumnMeta(
            name=c,
            modeling_type=mt,
            value_labels=dict(src_m.value_labels) if src_m is not None else {},
            fmt=src_m.fmt if src_m is not None else None,
            formula=src_m.formula if src_m is not None else None,
            spec=dict(new_specs[c]) if c in new_specs else None,
            source=new_sources.get(c, ""),
        )
    precomputed_tbl = ColumnarTable(columns=table_cols, meta=tbl_meta)

    return JMPDataTableModel(
        df=result_df,
        name=output_name,
        source_info=f"Stacked from {model.name}",
        specs_by_col=new_specs,
        sn_column=sn_col,
        column_types=col_types,
        column_sources=new_sources,
        parent_model=model,
        stack_depth=model.stack_depth + 1,
        copy_df=False,
        precomputed_table=precomputed_tbl,
    )

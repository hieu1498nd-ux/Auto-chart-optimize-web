"""JMP-style Unit Mapping Launcher — Default Entry Window for Auto Charting Tool."""
from __future__ import annotations

import os
from pathlib import Path
import sys

import pandas as pd
from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QCloseEvent, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bm_parser import (
    detect_bm_structure,
    get_bm_sheet_names,
    parse_build_matrix_table1,
    parse_build_matrix_table2,
)
from cosmetic_charts import (
    auto_map_units,
    detect_best_mapping_key,
    detect_config_column,
    detect_key_column,
    map_build_matrix,
    numeric_columns,
    read_insight_raw_sheet,
)
from cpk_fa_window import CpkFaAnalysisWindow
from data_cleaner import clean_error_measurement_values, normalize_display_text, parse_custom_sentinels
from deduplication_fix import deduplicate_units
from flatness_heatmap import FlatnessHeatmapWindow
from i18n import DEFAULT_LANGUAGE, LANGUAGES, tr
from insight_raw_reader import (
    fast_excel_sheet_names,
    fast_read_excel,
    preview_insight_raw_rows,
)
from jmp_models import JMPDataTableModel
from topsub_comparison_window import TopSubComparisonWindow
from ui_shared import (
    GuidedTourDialog,
    HelpBadge,
    InsightHeaderDialog,
    MultiSheetDialog,
    apply_app_theme,
    apply_combo_filter,
    disable_wheel_on_combos,
    fit_window_to_screen,
    get_current_theme,
    get_language_bus,
    get_theme_bus,
    make_filterable_combo,
    populate_filterable_combo,
    set_app_language,
    set_app_theme,
    set_status_message,
)
from version import APP_AUTHOR, APP_DISPLAY_TITLE, APP_NAME, APP_VERSION_TAG

DUPLICATE_MODES = [
    ("Keep last + NG", "dup_keep_last_ng"),
    ("Keep last", "dup_keep_last"),
    ("Keep first", "dup_keep_first"),
]


class JMPLauncherWindow(QMainWindow):
    """Spacious Unit Mapping Launcher that prepares data and opens JMP Data Table."""

    def __init__(self, language: str | None = None):
        super().__init__()
        self._settings = QSettings("HiroNguyen", "AutoChartingForCosmeticData")
        if language is not None:
            saved_lang = language
        elif os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            saved_lang = DEFAULT_LANGUAGE
        else:
            saved_lang = str(self._settings.value("language", DEFAULT_LANGUAGE))
        valid_codes = {code for code, _ in LANGUAGES}
        self._lang = saved_lang if saved_lang in valid_codes else DEFAULT_LANGUAGE

        apply_app_theme()
        get_theme_bus().themeChanged.connect(self._on_global_theme_changed)
        get_language_bus().languageChanged.connect(self._on_global_language_changed)
        self.setWindowTitle(APP_DISPLAY_TITLE)
        self.setMinimumSize(960, 620)
        fit_window_to_screen(self, 1360, 840)
        self._apply_window_icon()

        # Core state
        self.workbook_path: Path | None = None
        self.sheet_name: str = ""
        self.measurement_data: pd.DataFrame | None = None
        self.mapping_data: pd.DataFrame | None = None
        self.bm_path: Path | None = None
        self.bm_data: pd.DataFrame | None = None
        self._bm_config_col: str = ""
        self._bm_structure: dict | None = None
        self.data: pd.DataFrame | None = None
        self.mapping_info: dict | None = None
        self._mapping_added_cols: set[str] = set()
        self._bm_added_cols: set[str] = set()
        self._sheet_limits: dict[str, dict[str, float]] = {}
        self._raw_measurement_data: pd.DataFrame | None = None
        self._cleaned_count: int = 0
        self.batch_datasets: list[dict] = []
        self._active_batch_index: int = -1

        self._child_windows: list[QMainWindow] = []
        self._heatmap_window: FlatnessHeatmapWindow | None = None
        self._cpk_fa_window: CpkFaAnalysisWindow | None = None
        self._last_status_key: str = "status_ready"
        self._last_status_kwargs: dict = {}

        self._build_ui()
        disable_wheel_on_combos(self)
        self._apply_language()

    def _apply_window_icon(self) -> None:
        base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
        for candidate in (
            base_dir / "assets" / "app_icon.png",
            Path(__file__).resolve().parent / "assets" / "app_icon.png",
        ):
            if candidate.exists():
                self.setWindowIcon(QIcon(str(candidate)))
                break

    def _t(self, key: str, **kwargs) -> str:
        return tr(key, self._lang, **kwargs)

    # ── UI Construction ─────────────────────────────────────────────────────
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Top Header Bar ──────────────────────────────────────────────────
        header = QFrame()
        header.setObjectName("topHeaderBar")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(16, 10, 16, 10)
        h_layout.setSpacing(10)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.title_label = QLabel(APP_NAME)
        self.title_label.setObjectName("appTitleLabel")
        self.version_badge = QLabel(APP_VERSION_TAG)
        self.version_badge.setObjectName("versionBadge")
        title_row.addWidget(self.title_label)
        title_row.addWidget(self.version_badge)
        title_row.addStretch(1)
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("subtleHint")
        title_col.addLayout(title_row)
        title_col.addWidget(self.subtitle_label)
        h_layout.addLayout(title_col)
        h_layout.addStretch(1)

        self.btn_topsub_mode = QPushButton()
        self.btn_topsub_mode.setObjectName("modeButton")
        self.btn_topsub_mode.clicked.connect(self.open_topsub_comparison)
        h_layout.addWidget(self.btn_topsub_mode)

        self.btn_heatmap_mode = QPushButton()
        self.btn_heatmap_mode.setObjectName("modeButton")
        self.btn_heatmap_mode.clicked.connect(self.open_flatness_heatmap)
        h_layout.addWidget(self.btn_heatmap_mode)

        self.btn_cpk_fa_mode = QPushButton()
        self.btn_cpk_fa_mode.setObjectName("modeButton")
        self.btn_cpk_fa_mode.clicked.connect(self.open_cpk_fa_analysis)
        h_layout.addWidget(self.btn_cpk_fa_mode)

        self.btn_theme = QPushButton()
        self.btn_theme.clicked.connect(self.toggle_theme)
        h_layout.addWidget(self.btn_theme)

        self.btn_guide = QPushButton()
        self.btn_guide.clicked.connect(self.open_guided_tour)
        h_layout.addWidget(self.btn_guide)

        self.lang_label = QLabel()
        self.lang_combo = QComboBox()
        for code, display in LANGUAGES:
            self.lang_combo.addItem(display, code)
        idx = next((i for i, (c, _) in enumerate(LANGUAGES) if c == self._lang), 0)
        self.lang_combo.setCurrentIndex(idx)
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)
        h_layout.addWidget(self.lang_label)
        h_layout.addWidget(self.lang_combo)

        root.addWidget(header)

        # ── File Source Bar ─────────────────────────────────────────────────
        source_bar = QFrame()
        source_bar.setObjectName("fileSourceBar")
        s_layout = QHBoxLayout(source_bar)
        s_layout.setContentsMargins(16, 8, 16, 8)
        s_layout.setSpacing(8)

        self.open_meas_btn = QPushButton()
        self.open_meas_btn.setObjectName("accentSecondary")
        self.open_meas_btn.clicked.connect(self.open_measurements)
        s_layout.addWidget(self.open_meas_btn)

        self.data_label = QLabel()
        self.data_label.setObjectName("fileBadge")
        self.data_label.setMinimumWidth(150)
        self.data_label.setMaximumWidth(250)
        s_layout.addWidget(self.data_label)

        s_layout.addSpacing(6)
        self.open_map_btn = QPushButton()
        self.open_map_btn.clicked.connect(self.open_mapping)
        s_layout.addWidget(self.open_map_btn)

        self.mapping_label = QLabel()
        self.mapping_label.setObjectName("fileBadge")
        self.mapping_label.setMinimumWidth(130)
        self.mapping_label.setMaximumWidth(230)
        s_layout.addWidget(self.mapping_label)

        s_layout.addSpacing(6)
        self.open_bm_btn = QPushButton()
        self.open_bm_btn.clicked.connect(self.open_build_matrix)
        s_layout.addWidget(self.open_bm_btn)

        self.bm_label = QLabel()
        self.bm_label.setObjectName("fileBadge")
        self.bm_label.setMinimumWidth(130)
        self.bm_label.setMaximumWidth(230)
        s_layout.addWidget(self.bm_label)

        s_layout.addStretch(1)
        self.btn_reset = QPushButton()
        self.btn_reset.clicked.connect(self.start_over)
        s_layout.addWidget(self.btn_reset)
        root.addWidget(source_bar)

        # ── Main Body Splitter ──────────────────────────────────────────────
        body_wrap = QWidget()
        body_layout = QVBoxLayout(body_wrap)
        body_layout.setContentsMargins(14, 12, 14, 10)
        body_layout.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # Left Panel: Unit Mapping & Build Matrix Controls (scrollable)
        self.left_scroll_area = QScrollArea()
        self.left_scroll_area.setObjectName("inputControlsScrollArea")
        self.left_scroll_area.setWidgetResizable(True)
        self.left_scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.left_scroll_area.setMinimumWidth(520)
        self.left_scroll_area.setMaximumWidth(640)
        self.left_scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.left_scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(2, 2, 12, 8)
        left_layout.setSpacing(12)

        self.grp_mapping = QGroupBox()
        map_form = QFormLayout(self.grp_mapping)
        map_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        map_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        map_form.setSpacing(10)
        map_form.setContentsMargins(14, 16, 14, 14)

        self.help_data = HelpBadge("", "", self)
        hdr_row = QHBoxLayout()
        hdr_row.addStretch(1)
        hdr_row.addWidget(self.help_data)
        map_form.addRow(hdr_row)

        self.lbl_unit_key = QLabel("Measurement File — SN Column")
        unit_wrap, self.unit_key_filter, self.unit_key = self._make_filterable_combo("Filter measurement columns...")
        map_form.addRow(self.lbl_unit_key, unit_wrap)

        self.lbl_mapping_key = QLabel("Mapping List — SN Column")
        map_wrap, self.mapping_key_filter, self.mapping_key = self._make_filterable_combo("Filter mapping columns...")
        map_form.addRow(self.lbl_mapping_key, map_wrap)

        fuzzy_row = QHBoxLayout()
        self.fuzzy_enabled = QCheckBox()
        self.fuzzy_enabled.setChecked(True)
        self.fuzzy_threshold = QSpinBox()
        self.fuzzy_threshold.setRange(50, 100)
        self.fuzzy_threshold.setSingleStep(5)
        self.fuzzy_threshold.setValue(85)
        self.fuzzy_threshold.setSuffix("%")
        self.fuzzy_threshold.setVisible(False)
        fuzzy_row.addWidget(self.fuzzy_enabled)
        fuzzy_row.addWidget(self.fuzzy_threshold)
        map_form.addRow("", fuzzy_row)

        self.lbl_dup_mode = QLabel()
        self.duplicate_mode = QComboBox()
        self.duplicate_mode.setMinimumHeight(30)
        self.duplicate_mode.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for internal_val, tkey in DUPLICATE_MODES:
            self.duplicate_mode.addItem(self._t(tkey), internal_val)
        map_form.addRow(self.lbl_dup_mode, self.duplicate_mode)

        self.chk_dedup_on_open = QCheckBox("Deduplicate units when opening Data Table")
        self.chk_dedup_on_open.setChecked(True)
        map_form.addRow("", self.chk_dedup_on_open)

        self.chk_clean_errors = QCheckBox()
        self.chk_clean_errors.setChecked(True)
        self.chk_clean_errors.toggled.connect(self._on_cleaning_settings_changed)
        map_form.addRow("", self.chk_clean_errors)

        clean_cfg_row = QHBoxLayout()
        clean_cfg_row.setSpacing(6)
        self.lbl_custom_sentinels = QLabel()
        self.ed_custom_sentinels = QLineEdit()
        self.ed_custom_sentinels.setClearButtonEnabled(True)
        self.ed_custom_sentinels.setMinimumHeight(28)
        self.ed_custom_sentinels.editingFinished.connect(self._on_cleaning_settings_changed)
        self.lbl_cleaned_count = QLabel()
        self.lbl_cleaned_count.setObjectName("fileBadge")
        clean_cfg_row.addWidget(self.lbl_custom_sentinels)
        clean_cfg_row.addWidget(self.ed_custom_sentinels, 1)
        clean_cfg_row.addWidget(self.lbl_cleaned_count)
        map_form.addRow("", clean_cfg_row)

        self.auto_map_btn = QPushButton()
        self.auto_map_btn.setObjectName("accentSecondary")
        self.auto_map_btn.clicked.connect(self.run_mapping)
        map_form.addRow(self.auto_map_btn)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        map_form.addRow(sep)

        self.lbl_bm_sheet = QLabel("Build Matrix — Sheet")
        self.bm_sheet_combo = QComboBox()
        self.bm_sheet_combo.setMinimumHeight(30)
        self.bm_sheet_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.bm_sheet_combo.currentIndexChanged.connect(self._reload_build_matrix_from_selection)
        map_form.addRow(self.lbl_bm_sheet, self.bm_sheet_combo)

        self.lbl_bm_mode = QLabel("Build Matrix — Mode")
        self.bm_mode_combo = QComboBox()
        self.bm_mode_combo.setMinimumHeight(30)
        self.bm_mode_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.bm_mode_combo.addItem("Table 1 — Summary / Notes", "table1")
        self.bm_mode_combo.addItem("Table 2 — Detailed BOM (Component → Vendor)", "table2")
        self.bm_mode_combo.setCurrentIndex(1)
        self.bm_mode_combo.currentIndexChanged.connect(self._reload_build_matrix_from_selection)
        map_form.addRow(self.lbl_bm_mode, self.bm_mode_combo)

        self.lbl_bm_structure = QLabel("")
        self.lbl_bm_structure.setObjectName("subtleHint")
        self.lbl_bm_structure.setWordWrap(True)
        map_form.addRow("", self.lbl_bm_structure)

        self.lbl_bm_config = QLabel("Mapped Data — Config Column")
        bm_cfg_wrap, self.bm_config_filter, self.bm_config_key = self._make_filterable_combo("Filter config columns...")
        map_form.addRow(self.lbl_bm_config, bm_cfg_wrap)

        self.btn_bridge_bm = QPushButton()
        self.btn_bridge_bm.setObjectName("accentSecondary")
        self.btn_bridge_bm.clicked.connect(self.run_build_matrix_bridge)
        map_form.addRow(self.btn_bridge_bm)

        left_layout.addWidget(self.grp_mapping)

        # Primary CTA Card — Uniform Workspace Modes
        self.cta_card = QGroupBox("Launch Workspace")
        cta_layout = QVBoxLayout(self.cta_card)
        cta_layout.setContentsMargins(14, 16, 14, 14)
        cta_layout.setSpacing(8)

        self.lbl_cta_hint = QLabel(
            "Select a workspace mode after loading and mapping your dataset."
        )
        self.lbl_cta_hint.setWordWrap(True)
        self.lbl_cta_hint.setObjectName("subtleHint")
        cta_layout.addWidget(self.lbl_cta_hint)

        self.btn_open_jmp_table = QPushButton("JMP Mode")
        self.btn_open_jmp_table.setObjectName("workspaceModeBtn")
        self.btn_open_jmp_table.setMinimumHeight(38)
        self.btn_open_jmp_table.setToolTip(
            "Open the interactive Data Table, Stack, Tabulate, and Drag & Drop Graph Builder"
        )
        self.btn_open_jmp_table.clicked.connect(self.open_data_table)
        cta_layout.addWidget(self.btn_open_jmp_table)

        self.btn_open_classic_mode = QPushButton("Quick Graph Mode")
        self.btn_open_classic_mode.setObjectName("workspaceModeBtn")
        self.btn_open_classic_mode.setMinimumHeight(38)
        self.btn_open_classic_mode.setToolTip(
            "Open Quick Graph Mode for form-based multi-chart creation and batch reports"
        )
        self.btn_open_classic_mode.clicked.connect(self.open_classic_mode)
        cta_layout.addWidget(self.btn_open_classic_mode)
        self.btn_classic_mode = self.btn_open_classic_mode

        self.btn_auto_pptx = QPushButton("Quick Summary Report")
        self.btn_auto_pptx.setObjectName("workspaceModeBtn")
        self.btn_auto_pptx.setMinimumHeight(38)
        self.btn_auto_pptx.setEnabled(False)
        self.btn_auto_pptx.setToolTip(
            "Auto-detect metrics & vendor breakdowns and export a Keynote (.key) or PowerPoint (.pptx) summary report"
        )
        self.btn_auto_pptx.clicked.connect(self.open_auto_pptx_export)
        cta_layout.addWidget(self.btn_auto_pptx)

        self.btn_export_mapped_excel = QPushButton("Export Mapped Excel (.xlsx)")
        self.btn_export_mapped_excel.setObjectName("workspaceModeBtn")
        self.btn_export_mapped_excel.setMinimumHeight(38)
        self.btn_export_mapped_excel.setEnabled(False)
        self.btn_export_mapped_excel.setToolTip(
            "Save the mapped and deduplicated dataset directly as an Excel (.xlsx) workbook"
        )
        self.btn_export_mapped_excel.clicked.connect(self.export_mapped_excel)
        cta_layout.addWidget(self.btn_export_mapped_excel)

        left_layout.addWidget(self.cta_card)
        left_layout.addStretch(1)
        self.left_scroll_area.setWidget(left_panel)
        splitter.addWidget(self.left_scroll_area)

        # Right Panel: Summary Metrics & Live Data Preview
        self.right_panel = QGroupBox("Dataset Summary & Preview")
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(14, 16, 14, 14)
        right_layout.setSpacing(10)

        # Batch Analysis Banner (visible only when >1 datasets loaded)
        self.batch_banner = QFrame()
        self.batch_banner.setObjectName("batchBanner")
        bb_lay = QHBoxLayout(self.batch_banner)
        bb_lay.setContentsMargins(10, 8, 10, 8)
        bb_lay.setSpacing(10)
        self.lbl_batch_banner = QLabel()
        self.lbl_batch_banner.setWordWrap(True)
        self.btn_batch_qsr = QPushButton()
        self.btn_batch_qsr.setObjectName("primaryButton")
        self.btn_batch_qsr.clicked.connect(self.open_auto_pptx_export)
        bb_lay.addWidget(self.lbl_batch_banner, 1)
        bb_lay.addWidget(self.btn_batch_qsr)
        self.batch_banner.setVisible(False)
        right_layout.addWidget(self.batch_banner)

        # Batch Dataset Switcher (visible only in Batch Mode)
        self.batch_switch_row = QWidget()
        bs_lay = QHBoxLayout(self.batch_switch_row)
        bs_lay.setContentsMargins(0, 0, 0, 0)
        bs_lay.setSpacing(8)
        self.lbl_batch_dataset = QLabel()
        self.cmb_batch_dataset = QComboBox()
        self.cmb_batch_dataset.setMinimumHeight(28)
        self.cmb_batch_dataset.currentIndexChanged.connect(self._on_batch_dataset_changed)
        bs_lay.addWidget(self.lbl_batch_dataset)
        bs_lay.addWidget(self.cmb_batch_dataset, 1)
        self.batch_switch_row.setVisible(False)
        right_layout.addWidget(self.batch_switch_row)

        stats_bar = QHBoxLayout()
        stats_bar.setSpacing(12)
        self.lbl_stat_rows = QLabel("Rows: —")
        self.lbl_stat_cols = QLabel("Columns: —")
        self.lbl_stat_numeric = QLabel("Numeric: —")
        self.lbl_stat_specs = QLabel("Auto Specs: —")
        for lbl in (self.lbl_stat_rows, self.lbl_stat_cols, self.lbl_stat_numeric, self.lbl_stat_specs):
            lbl.setObjectName("fileBadge")
            stats_bar.addWidget(lbl)
        stats_bar.addStretch(1)
        right_layout.addLayout(stats_bar)

        self.preview_table = QTableWidget()
        self.preview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.horizontalHeader().setStretchLastSection(False)
        self.preview_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        right_layout.addWidget(self.preview_table, 1)

        splitter.addWidget(self.right_panel)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([540, 820])
        body_layout.addWidget(splitter, 1)

        # ── Bottom Status Bar ───────────────────────────────────────────────
        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(220)
        self.progress.setTextVisible(False)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.version = QLabel()
        self.version.setObjectName("subtleHint")
        status_row.addWidget(self.progress)
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.version)
        body_layout.addLayout(status_row)

        root.addWidget(body_wrap, 1)

        # Shortcuts
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.open_measurements)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.open_data_table)

    # ── Language & Theme ────────────────────────────────────────────────────
    def _on_language_changed(self, index: int) -> None:
        code = self.lang_combo.itemData(index)
        if not code or code == self._lang:
            return
        self._lang = str(code)
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            self._settings.setValue("language", self._lang)
        set_app_language(self._lang)

    def _on_global_language_changed(self, lang: str) -> None:
        self._lang = str(lang)
        idx = self.lang_combo.findData(self._lang)
        if idx >= 0 and self.lang_combo.currentIndex() != idx:
            self.lang_combo.blockSignals(True)
            self.lang_combo.setCurrentIndex(idx)
            self.lang_combo.blockSignals(False)
        self._apply_language()

    def _apply_language(self) -> None:
        self.setWindowTitle(APP_DISPLAY_TITLE)
        self.subtitle_label.setText(self._t("app_subtitle"))
        self.lang_label.setText(self._t("language_label"))
        self.open_meas_btn.setText(self._t("open_measurements"))
        self.open_map_btn.setText(self._t("open_mapping"))
        self.open_bm_btn.setText(self._t("open_build_matrix"))
        self.btn_heatmap_mode.setText(self._t("btn_flatness_heatmap"))
        self.btn_cpk_fa_mode.setText(self._t("mode_cpk_fa"))
        self.btn_topsub_mode.setText(self._t("mode_topsub_fatp"))
        self.btn_theme.setText(self._t("btn_theme_dark") if get_current_theme() == "light" else self._t("btn_theme_light"))
        self.btn_guide.setText(self._t("btn_guide"))
        self.btn_reset.setText(self._t("start_over"))
        self.help_data.set_help(self._t("sec_data_mapping"), self._t("help_sec_data"))

        if self.measurement_data is None:
            self.data_label.setText(self._t("meas_not_loaded"))
        if self.mapping_data is None:
            self.mapping_label.setText(self._t("mapping_optional"))
        if self.bm_data is None:
            self.bm_label.setText(self._t("bm_optional"))

        self.grp_mapping.setTitle(self._t("sec_data_mapping"))
        self.lbl_unit_key.setText(self._t("lbl_meas_sn_col"))
        self.lbl_mapping_key.setText(self._t("lbl_mapping_sn_col"))
        self.unit_key_filter.setPlaceholderText(self._t("ph_filter_meas"))
        self.mapping_key_filter.setPlaceholderText(self._t("ph_filter_map"))
        self.bm_config_filter.setPlaceholderText(self._t("ph_filter_cfg"))
        self.fuzzy_enabled.setText(self._t("fuzzy_enable"))
        self.lbl_dup_mode.setText(self._t("duplicate_mode"))
        self.chk_dedup_on_open.setText(self._t("chk_dedup_on_open"))
        self.chk_clean_errors.setText(self._t("chk_clean_errors"))
        self.lbl_custom_sentinels.setText(self._t("lbl_custom_sentinels"))
        self.ed_custom_sentinels.setPlaceholderText(self._t("ph_custom_sentinels"))
        self.lbl_cleaned_count.setText(self._t("badge_cleaned_count", n=self._total_cleaned_count()))

        cur_dup = self.duplicate_mode.currentData()
        self.duplicate_mode.blockSignals(True)
        for i, (internal_val, tkey) in enumerate(DUPLICATE_MODES):
            self.duplicate_mode.setItemText(i, self._t(tkey))
            self.duplicate_mode.setItemData(i, internal_val)
        if cur_dup:
            idx = self.duplicate_mode.findData(cur_dup)
            if idx >= 0:
                self.duplicate_mode.setCurrentIndex(idx)
        self.duplicate_mode.blockSignals(False)

        self.auto_map_btn.setText(self._t("auto_map_btn"))
        self.lbl_bm_sheet.setText(self._t("lbl_bm_sheet"))
        self.lbl_bm_mode.setText(self._t("lbl_bm_mode"))
        if self.bm_mode_combo.count() >= 2:
            self.bm_mode_combo.setItemText(0, self._t("bm_mode_table1"))
            self.bm_mode_combo.setItemText(1, self._t("bm_mode_table2"))
        self.lbl_bm_config.setText(self._t("lbl_bm_config_col"))
        self.btn_bridge_bm.setText(self._t("bm_bridge_btn"))

        self.cta_card.setTitle(self._t("grp_launch_workspace"))
        self.lbl_cta_hint.setText(self._t("lbl_cta_hint"))
        self.btn_open_jmp_table.setText(self._t("btn_jmp_mode"))
        self.btn_open_classic_mode.setText(self._t("btn_quick_graph_mode"))
        self.btn_auto_pptx.setText(self._t("btn_quick_summary_report"))
        self.btn_export_mapped_excel.setText(self._t("btn_export_mapped_excel"))
        self.right_panel.setTitle(self._t("grp_dataset_preview"))
        self.lbl_batch_dataset.setText(self._t("batch_dataset_lbl"))
        self.btn_batch_qsr.setText(self._t("batch_open_qsr_btn"))
        if self.is_batch_mode():
            self.lbl_batch_banner.setText(self._t("batch_banner_text", count=len(self.batch_datasets)))
        self._apply_batch_banner_style()

        self.version.setText(
            self._t("version_footer", app_name=APP_NAME, version=APP_VERSION_TAG, author=APP_AUTHOR)
        )
        if self._last_status_key:
            self.status.setText(self._t(self._last_status_key, **self._last_status_kwargs))
        self._update_preview_stats_labels()

    def _apply_batch_banner_style(self) -> None:
        is_dark = get_current_theme() == "dark"
        if is_dark:
            self.batch_banner.setStyleSheet(
                "QFrame#batchBanner { background-color: #172554; border: 1px solid #3b82f6; border-radius: 6px; }"
            )
            self.lbl_batch_banner.setStyleSheet("color: #dbeafe; font-weight: 600; background: transparent;")
        else:
            self.batch_banner.setStyleSheet(
                "QFrame#batchBanner { background-color: #eff6ff; border: 1px solid #93c5fd; border-radius: 6px; }"
            )
            self.lbl_batch_banner.setStyleSheet("color: #1e3a8a; font-weight: 600; background: transparent;")

    def _on_global_theme_changed(self, theme: str) -> None:
        self.btn_theme.setText(self._t("btn_theme_dark") if theme == "light" else self._t("btn_theme_light"))
        self._apply_batch_banner_style()

    def toggle_theme(self) -> None:
        nxt = "dark" if get_current_theme() == "light" else "light"
        set_app_theme(nxt, QApplication.instance())

    # ── Status & Error Helpers ──────────────────────────────────────────────
    def _progress(self, value: int, message: str, *, level: str | None = None) -> None:
        self.progress.setValue(value)
        if level is None:
            msg_low = message.casefold()
            if "error" in msg_low or "failed" in msg_low:
                level = "error"
            elif "warning" in msg_low or "no " in msg_low:
                level = "warning"
            elif value >= 100:
                level = "ok"
            else:
                level = "info"
        set_status_message(self.status, message, level=level)
        self._last_status_key = ""

    def _error(self, message: str) -> None:
        self.progress.setValue(0)
        set_status_message(self.status, message, level="error")
        QMessageBox.critical(self, APP_NAME, message)

    # ── Quick-Launch Modes ──────────────────────────────────────────────────
    def open_topsub_comparison(self) -> None:
        self._child_windows = [w for w in self._child_windows if w.isVisible()]
        win = TopSubComparisonWindow(language=self._lang)
        win.show()
        self._child_windows.append(win)

    def open_flatness_heatmap(self) -> None:
        if self._heatmap_window is None:
            self._heatmap_window = FlatnessHeatmapWindow(lang=self._lang, parent=None)
        self._heatmap_window.show()
        self._heatmap_window.raise_()
        self._heatmap_window.activateWindow()

    def open_cpk_fa_analysis(self) -> None:
        if self._cpk_fa_window is None:
            self._cpk_fa_window = CpkFaAnalysisWindow(language=self._lang, parent=None)
        self._cpk_fa_window.show()
        self._cpk_fa_window.raise_()
        self._cpk_fa_window.activateWindow()

    def open_classic_mode(self) -> None:
        from auto_charting_app import AutoChartingWindow

        self._child_windows = [w for w in self._child_windows if w.isVisible()]
        win = AutoChartingWindow(language=self._lang)
        if self.data is not None and self.workbook_path is not None:
            win._set_measurements(
                self.workbook_path,
                self.data.copy(),
                self.sheet_name or "Sheet1",
                limits=self._sheet_limits,
            )
        if self.data is not None:
            jmp_model = self.build_jmp_model()
            win.load_pre_mapped_data(
                jmp_model.df.copy(),
                specs_by_col=jmp_model.specs_by_col,
                sn_column=jmp_model.sn_column,
                hide_mapping_card=True,
            )
        win.show()
        self._child_windows.append(win)

    def open_guided_tour(self) -> None:
        if self._lang == "vi":
            steps = [
                (
                    "Bước 1 — Nhập file dữ liệu & Ghép thông tin (Mapping)",
                    "<p><b>1. Mở file đo:</b> Nhấn <b>Open Measurement File</b> ở thanh trên cùng để chọn file Excel/CSV chứa số liệu đo. Bảng xem trước bên phải sẽ hiển thị ngay các cột và số dòng.</p>"
                    "<p><b>2. Ghép cột thông tin (tùy chọn):</b> Nếu bạn có file Vendor/Unit Mapping hoặc Build Matrix, hãy nhấn <b>Open Mapping File</b> / <b>Open Build Matrix</b>, chọn đúng cột khóa (thường là <i>SN</i> hoặc <i>Serial Number</i>) rồi nhấn <b>Map</b>.</p>"
                    "<p><b>3. Lọc trùng & Giới hạn Spec:</b> Nếu bật <i>Deduplicate Units</i>, ứng dụng tự giữ bản đo chuẩn nhất và tự đọc các dòng USL/Target/LSL có sẵn trong sheet.</p>",
                ),
                (
                    "Bước 2 — Chọn chế độ làm việc (Launch Workspace)",
                    "<p>Sau khi dữ liệu đã sẵn sàng, bạn chọn 1 trong 4 nút ở khung <b>Launch Workspace</b>:</p>"
                    "<ul>"
                    "<li><b>JMP Mode:</b> Mở bảng dữ liệu kiểu JMP để kiểm tra, lọc, gộp cột (Stack), tạo bảng tổng hợp (Tabulate) và vẽ biểu đồ kéo-thả (Graph Builder).</li>"
                    "<li><b>Quick Graph Mode:</b> Mở trình tạo biểu đồ theo biểu mẫu nhanh — chọn cột X, Y, Vendor rồi xuất ảnh/báo cáo hàng loạt.</li>"
                    "<li><b>Quick Summary Report:</b> Tự động phân tích các nhóm chỉ số và Vendor trong dữ liệu để xuất nhanh thành báo cáo Keynote (.key) hoặc PowerPoint (.pptx).</li>"
                    "<li><b>Export Mapped Excel (.xlsx):</b> Lưu trực tiếp dữ liệu đã ghép ra file Excel mới.</li>"
                    "</ul>",
                ),
                (
                    "Bước 3 — Dùng JMP Mode: Bảng dữ liệu & Stack nhiều lần",
                    "<p>Trong cửa sổ <b>Data Table</b>:</p>"
                    "<p>• Dùng <b>Num ↔ Char</b> để đổi kiểu cột giữa Số (Continuous) và Chữ (Nominal) nếu cần.</p>"
                    "<p>• Nhấn <b>Spec Limits</b> để xem, sửa hoặc dán hàng loạt giới hạn USL / Nominal / LSL từ Excel, hoặc nhấn <b>Spec from Image</b> để nhập giới hạn từ ảnh chụp.</p>"
                    "<p>• Nhấn <b>Stack</b> để gộp nhiều cột điểm đo thành 2 cột (<i>Label</i>, <i>Data</i>). Nếu bạn Stack từ lần thứ 2 trở đi trên bảng đã Stack, phần mềm mặc định giữ nguyên toàn bộ cột cũ (<i>Keep All</i>) và tự đặt tên cột mới tách biệt (<i>Label 2</i>, <i>Data 2</i>, …) để không ghi đè dữ liệu trước đó.</p>",
                ),
                (
                    "Bước 4 — Dùng Graph Builder: Vẽ & Xuất biểu đồ",
                    "<p>Trong <b>Graph Builder</b>, kéo tên cột từ danh sách bên trái thả vào các ô:</p>"
                    "<p>• <b>X</b> (trục ngang) và <b>Y</b> (trục dọc) để tạo biểu đồ cơ bản.</p>"
                    "<p>• <b>Group X / Group Y</b> để chia bảng thành nhiều ô theo Vendor hoặc cấu hình.</p>"
                    "<p>• <b>Overlay / Color</b> để nối đường từng máy (SN) và tô màu phân biệt Pass / Fail hoặc theo nhóm.</p>"
                    "<p>Nhấn các biểu tượng ở thanh trên cùng để bật/tắt tức thì: <i>Points, Line, Box Plot, Smoother, Bar, Histogram, Violin, CDF, Heatmap, Variability, Control Chart</i>. Khi xuất <b>PDF / PPTX</b>, bạn có thể chọn xuất kèm bảng <b>Tabulate</b> từ sheet gốc (Mapped) hoặc sheet đã Stack.</p>",
                ),
                (
                    "Bước 5 — Quick Graph Mode & Quick Summary Report",
                    "<p>• <b>Quick Graph Mode:</b> Phù hợp khi bạn muốn chọn nhanh danh sách cột cần vẽ, nhóm Vendor và xuất toàn bộ biểu đồ cùng bảng thống kê chỉ trong vài cú nhấp chuột.</p>"
                    "<p>• <b>Quick Summary Report:</b> Hệ thống tự liệt kê tất cả nhóm chỉ số phát hiện được (hỗ trợ cả nhiều sheet cùng lúc), tự gợi ý cặp Vendor breakdown, bạn chỉ cần tick chọn chỉ số + định dạng Keynote (.key) hoặc PowerPoint (.pptx) rồi nhấn <b>Generate Report…</b>.</p>",
                ),
                (
                    "Bước 6 — Mẹo sử dụng & Các công cụ bổ trợ",
                    "<p>• <b>TopSub vs FATP &amp; Flatness 2D/3D:</b> Có sẵn ở thanh trên cùng của màn hình chính cho các bài toán so sánh trạm và bản đồ độ phẳng 2D/3D.</p>"
                    "<p>• <b>Phóng to / Thu nhỏ trục:</b> Kéo trực tiếp dọc theo trục X hoặc Y để phóng to/cuộn, nhấp đúp vào trục để mở <i>Axis Settings</i>, hoặc nhấn biểu tượng <b>Reset View</b> để khôi phục góc nhìn ban đầu.</p>"
                    "<p>• <b>Giao diện Sáng / Tối &amp; Ngôn ngữ:</b> Nút Light/Dark và bộ chọn ngôn ngữ ở góc phải trên cùng đồng bộ tức thì cho mọi cửa sổ.</p>",
                ),
            ]
        elif self._lang == "zh":
            steps = [
                ("步骤 1 — 导入数据并执行匹配", "<p>点击顶部 <b>打开量测数据…</b> 打开一个或多个量测文件，如有需要可继续打开 <b>Mapping List</b> 或 <b>Build Matrix</b> 并点击 <b>自动匹配供应商信息</b> 完成关联、异常值清洗与去重。</p>"),
                ("步骤 2 — 选择分析工作区", "<p><b>JMP 模式</b>：打开数据表、堆叠、制表与拖拽式图形生成器。<br><b>快速图表模式</b>：基于表单的快速批量绘图。<br><b>快速汇总报告</b>：自动识别指标与供应商分组，一键生成 Keynote (.key) 或 PPTX 报告。<br><b>导出已映射 Excel</b>：直接导出整理后的 Excel。</p>"),
                ("步骤 3 — JMP 模式数据表与多次堆叠", "<p>使用 <b>堆叠</b> 将多列测量点堆叠为 (Label, Data)。多次堆叠时默认保留全部已有列，并自动命名为 Label 2 / Data 2 以避免覆盖。</p>"),
                ("步骤 4 — 图形生成器拖拽绘图与撤销", "<p>将字段拖入 X、Y、Group X、Group Y、Overlay、Color 区域，点击上方图标切换散点、折线、箱线图、平滑曲线等图形。支持 <b>Ctrl/Cmd+Z</b> 撤销与 <b>Ctrl+Y / Cmd+Shift+Z</b> 重做。</p>"),
                ("步骤 5 — 快速汇总报告与批量分析", "<p>同时打开多个文件或多个工作表将自动进入批量分析模式。在「快速汇总报告」中可跨工作表勾选指标并导出 1920×1080 汇报幻灯片。</p>"),
                ("步骤 6 — 快捷操作与辅助工具", "<p>支持拖拽坐标轴缩放、双击坐标轴打开设置、一键重置视图、浅色/深色主题切换以及平面度 2D/3D 热力图。</p>"),
            ]
        else:
            steps = [
                (
                    "Step 1 — Load & Map Your Dataset",
                    "<p><b>1. Open Measurement File:</b> Click <b>Open Measurement File</b> on the top bar to load your Excel/CSV measurement sheet. The right panel immediately previews rows, columns, and auto-extracted spec limits.</p>"
                    "<p><b>2. Optional Mapping &amp; Build Matrix:</b> Load a Mapping file or Build Matrix file, verify the matching key column (usually <i>SN</i>), and click <b>Map</b>.</p>"
                    "<p><b>3. Deduplicate Units:</b> Keep <i>Deduplicate Units</i> checked if you want duplicate unit retests consolidated automatically.</p>",
                ),
                (
                    "Step 2 — Choose a Mode in Launch Workspace",
                    "<ul>"
                    "<li><b>JMP Mode:</b> Opens the interactive Data Table with Stack, Tabulate, Spec Limits, and Drag &amp; Drop Graph Builder.</li>"
                    "<li><b>Quick Graph Mode:</b> Opens the form-based chart builder for fast multi-chart generation and batch exports.</li>"
                    "<li><b>Quick Summary Report:</b> Automatically detects measurement groups and vendor breakdowns to build a 1920×1080 Keynote (.key) or PowerPoint (.pptx) summary deck.</li>"
                    "<li><b>Export Mapped Excel (.xlsx):</b> Saves your mapped dataset directly to an Excel file.</li>"
                    "</ul>",
                ),
                (
                    "Step 3 — JMP Mode: Data Table & Multi-Stack",
                    "<p>• Use <b>Num ↔ Char</b> to switch column types between Continuous and Nominal, and <b>Spec Limits</b> / <b>Spec from Image</b> to manage USL / Target / LSL limits.</p>"
                    "<p>• Click <b>Stack</b> to stack measurement columns into <i>Label</i> and <i>Data</i>. When stacking a 2nd+ time, <b>Keep All</b> remains the default and new columns are automatically named <i>Label 2</i> / <i>Data 2</i> so previous stacked columns stay intact.</p>",
                ),
                (
                    "Step 4 — JMP Mode: Drag & Drop Graph Builder",
                    "<p>Drag columns into <b>X</b>, <b>Y</b>, <b>Group X</b>, <b>Group Y</b>, <b>Overlay</b>, and <b>Color</b>, then toggle chart elements on the top bar (<i>Points, Line, Box Plot, Smoother, Bar, Histogram, Violin, CDF, Heatmap, Variability, Control Charts</i>).</p>"
                    "<p>When exporting <b>PDF</b> or <b>PPTX</b> with <b>Chart + Tabulate</b>, you can choose whether Tabulate uses the original Mapped sheet or the Stacked sheet.</p>",
                ),
                (
                    "Step 5 — Quick Graph Mode & Quick Summary Report",
                    "<p>• <b>Quick Graph Mode</b> lets you pick columns and breakdowns in a guided form and export charts in bulk.</p>"
                    "<p>• <b>Quick Summary Report</b> analyzes all metric groups across one or more sheets (assigning a 2-vendor breakdown automatically even for custom metrics) and exports Keynote (.key) or PowerPoint (.pptx) summary slides in one click.</p>",
                ),
                (
                    "Step 6 — Helpful Tips & Extra Tools",
                    "<p>• Drag along the X or Y axis strip to zoom/pan, double-click an axis to open <b>Axis Settings</b>, or click <b>Reset View</b> to restore defaults.</p>"
                    "<p>• Use the top-right controls for <b>TopSub vs FATP</b>, <b>Flatness 2D/3D</b>, <b>Light/Dark Theme</b>, and <b>Language</b> switching.</p>",
                ),
            ]
        GuidedTourDialog(steps, title=self._t("tour_default_title"), parent=self, lang=self._lang).exec()

    # ── Cleaning & Batch Helpers ────────────────────────────────────────────
    def is_batch_mode(self) -> bool:
        return len(self.batch_datasets) > 1

    def _total_cleaned_count(self) -> int:
        if self.batch_datasets:
            return sum(int(entry.get("cleaned_count", 0)) for entry in self.batch_datasets)
        return int(self._cleaned_count)

    def _apply_cleaning_to_frame(
        self, raw_df: pd.DataFrame, limits_by_col: dict | None = None
    ) -> tuple[pd.DataFrame, int]:
        if not self.chk_clean_errors.isChecked():
            return raw_df.copy(), 0
        extras = parse_custom_sentinels(self.ed_custom_sentinels.text())
        cleaned, n_cleaned, _counts = clean_error_measurement_values(
            raw_df, limits_by_col=limits_by_col, extra_sentinels=extras
        )
        return cleaned, n_cleaned

    def _on_cleaning_settings_changed(self, *_args) -> None:
        was_mapped = self.mapping_data is not None and (
            self.mapping_info is not None
            or any(entry.get("mapping_info") is not None for entry in self.batch_datasets)
        )
        if self.batch_datasets:
            for entry in self.batch_datasets:
                c_df, n_c = self._apply_cleaning_to_frame(entry["raw_df"], entry.get("limits_by_col"))
                entry["cleaned_df"] = c_df
                entry["cleaned_count"] = n_c
                entry["mapped_df"] = c_df.copy()
                entry["mapping_info"] = None
                entry["mapping_added_cols"] = set()
                entry["bm_added_cols"] = set()
                entry["jmp_model"] = None
            if 0 <= self._active_batch_index < len(self.batch_datasets):
                self._sync_active_batch_to_fields(self._active_batch_index)
        elif self._raw_measurement_data is not None:
            c_df, n_c = self._apply_cleaning_to_frame(self._raw_measurement_data, self._sheet_limits)
            self.measurement_data = c_df
            self._cleaned_count = n_c
            self.data = c_df.copy()
            self.mapping_info = None
            self._mapping_added_cols = set()
            self._bm_added_cols = set()
        if was_mapped:
            self.run_mapping()
            return
        self.lbl_cleaned_count.setText(self._t("badge_cleaned_count", n=self._total_cleaned_count()))
        if self.data is not None:
            self._update_preview()

    def _sync_active_batch_to_fields(self, idx: int) -> None:
        if not (0 <= idx < len(self.batch_datasets)):
            return
        entry = self.batch_datasets[idx]
        self._active_batch_index = idx
        self.workbook_path = entry["path"]
        self.sheet_name = entry["sheet_name"]
        self._raw_measurement_data = entry["raw_df"]
        self.measurement_data = entry["cleaned_df"]
        self._cleaned_count = int(entry.get("cleaned_count", 0))
        self._sheet_limits = dict(entry.get("limits_by_col") or {})
        self.data = entry.get("mapped_df", entry["cleaned_df"])
        self.mapping_info = entry.get("mapping_info")
        self._mapping_added_cols = set(entry.get("mapping_added_cols") or set())
        self._bm_added_cols = set(entry.get("bm_added_cols") or set())
        self.data_label.setText(f"{len(self.batch_datasets)} datasets — {entry['name']} ({len(self.data):,})")

    def _on_batch_dataset_changed(self, idx: int) -> None:
        if not self.batch_datasets or idx < 0 or idx >= len(self.batch_datasets):
            return
        self._sync_active_batch_to_fields(idx)
        self._refresh_controls()

    def _refresh_batch_ui(self) -> None:
        batch = self.is_batch_mode()
        self.batch_banner.setVisible(batch)
        self.batch_switch_row.setVisible(batch)
        self._apply_batch_banner_style()
        if batch:
            self.lbl_batch_banner.setText(self._t("batch_banner_text", count=len(self.batch_datasets)))
            self.btn_auto_pptx.setObjectName("primaryButton")
            self.cmb_batch_dataset.blockSignals(True)
            self.cmb_batch_dataset.clear()
            for entry in self.batch_datasets:
                self.cmb_batch_dataset.addItem(f"{entry['name']} ({len(entry['mapped_df']):,} rows)")
            idx = max(0, min(self._active_batch_index, len(self.batch_datasets) - 1))
            self.cmb_batch_dataset.setCurrentIndex(idx)
            self.cmb_batch_dataset.blockSignals(False)
        else:
            self.btn_auto_pptx.setObjectName("workspaceModeBtn")
        # Refresh button style after dynamic objectName change
        self.btn_auto_pptx.style().unpolish(self.btn_auto_pptx)
        self.btn_auto_pptx.style().polish(self.btn_auto_pptx)
        self.lbl_cleaned_count.setText(self._t("badge_cleaned_count", n=self._total_cleaned_count()))

    def load_batch_datasets(self, entries: list[dict]) -> None:
        """Load a list of raw dataset dicts directly into Batch Analysis mode."""
        self.batch_datasets = []
        for raw_entry in entries:
            raw_df = raw_entry["raw_df"]
            limits = dict(raw_entry.get("limits_by_col") or {})
            cleaned_df, n_clean = self._apply_cleaning_to_frame(raw_df, limits)
            sheet_name = str(raw_entry.get("sheet_name", ""))
            path = Path(raw_entry["path"])
            label = normalize_display_text(raw_entry.get("name") or f"{path.stem} — {sheet_name}")
            self.batch_datasets.append({
                "name": label,
                "path": path,
                "sheet_name": sheet_name,
                "raw_df": raw_df,
                "cleaned_df": cleaned_df,
                "cleaned_count": n_clean,
                "limits_by_col": limits,
                "mapped_df": cleaned_df.copy(),
                "jmp_model": None,
                "header_row": int(raw_entry.get("header_row", 1)),
                "mapping_info": None,
                "mapping_added_cols": set(),
                "bm_added_cols": set(),
            })
        if not self.batch_datasets:
            return
        self._sync_active_batch_to_fields(0)
        self._refresh_batch_ui()
        self._refresh_controls()
        total_rows = sum(len(e["raw_df"]) for e in self.batch_datasets)
        self._progress(
            100,
            f"Batch Analysis: loaded {len(self.batch_datasets)} datasets ({total_rows:,} rows, cleaned {self._total_cleaned_count():,} pts).",
            level="ok",
        )

    @staticmethod
    def _read_csv_with_fallback(path: str) -> pd.DataFrame:
        sep = "\t" if path.lower().endswith(".tsv") else ","
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                return pd.read_csv(path, sep=sep, encoding=enc)
            except UnicodeDecodeError:
                continue
        return pd.read_csv(path, sep=sep, encoding="utf-8", errors="replace")

    # ── File Loading ────────────────────────────────────────────────────────
    def open_measurements(self) -> None:
        try:
            paths, _ = QFileDialog.getOpenFileNames(
                self, self._t("dlg_open_meas"), "", "Excel / CSV (*.xlsx *.xlsm *.xls *.csv *.tsv)"
            )
            if not paths:
                return

            # Single file flow
            if len(paths) == 1:
                path = paths[0]
                if path.lower().endswith((".csv", ".tsv")):
                    frame = self._read_csv_with_fallback(path)
                    self._set_measurements(Path(path), frame, Path(path).stem, limits={}, skipped_limit_rows=0)
                    return

                sheets = fast_excel_sheet_names(path)
                dialog = MultiSheetDialog(sheets, self._lang, self)
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    return
                chosen = dialog.selected()
                if not chosen:
                    return

                if len(chosen) == 1:
                    preview_rows, suggested = preview_insight_raw_rows(path, chosen[0], max_rows=50, max_cols=30)
                    hdr_dialog = InsightHeaderDialog(
                        preview_rows,
                        suggested,
                        self._lang,
                        self,
                        load_more_cb=lambda n: preview_insight_raw_rows(path, chosen[0], max_rows=n, max_cols=30)[0],
                    )
                    if hdr_dialog.exec() != QDialog.DialogCode.Accepted:
                        return
                    header_row = hdr_dialog.header_row()
                    frame, limits = read_insight_raw_sheet(path, chosen[0], header_row, return_limits=True)
                    self._set_measurements(Path(path), frame, chosen[0], limits=limits, skipped_limit_rows=0)
                    return

                # Multi-sheet in 1 file: default Batch Analysis mode, optional separate windows
                mb = QMessageBox(self)
                mb.setWindowTitle(self._t("batch_multi_mode_title"))
                mb.setText(self._t("batch_multi_mode_msg", count=len(chosen)))
                mb.setIcon(QMessageBox.Icon.Question)
                btn_batch = mb.addButton(self._t("batch_btn_batch"), QMessageBox.ButtonRole.AcceptRole)
                btn_sep = mb.addButton(self._t("batch_btn_separate"), QMessageBox.ButtonRole.ActionRole)
                btn_cancel = mb.addButton(self._t("btn_cancel"), QMessageBox.ButtonRole.RejectRole)
                mb.setDefaultButton(btn_batch)
                mb.exec()
                clicked = mb.clickedButton()
                if clicked is btn_cancel:
                    return
                if clicked is btn_sep:
                    for sheet in chosen:
                        _prev, sug = preview_insight_raw_rows(path, sheet, max_rows=20, max_cols=25)
                        frame, limits = read_insight_raw_sheet(path, sheet, sug, return_limits=True)
                        child = JMPLauncherWindow(language=self._lang)
                        child._set_measurements(Path(path), frame, sheet, limits=limits, skipped_limit_rows=0)
                        child.show()
                        self._child_windows.append(child)
                    return

                entries: list[dict] = []
                for sheet in chosen:
                    _prev, sug = preview_insight_raw_rows(path, sheet, max_rows=20, max_cols=25)
                    frame, limits = read_insight_raw_sheet(path, sheet, sug, return_limits=True)
                    entries.append({
                        "name": normalize_display_text(sheet),
                        "path": Path(path),
                        "sheet_name": sheet,
                        "raw_df": frame,
                        "limits_by_col": limits,
                        "header_row": sug,
                    })
                self.load_batch_datasets(entries)
                return

            # Multiple files flow -> Batch Analysis mode with auto-detected header row per file/sheet
            entries = []
            for p_str in paths:
                p = Path(p_str)
                if p_str.lower().endswith((".csv", ".tsv")):
                    frame = self._read_csv_with_fallback(p_str)
                    entries.append({
                        "name": p.stem,
                        "path": p,
                        "sheet_name": p.stem,
                        "raw_df": frame,
                        "limits_by_col": {},
                        "header_row": 1,
                    })
                else:
                    sheets = fast_excel_sheet_names(p_str)
                    chosen = sheets
                    if len(sheets) > 1:
                        dlg = MultiSheetDialog(sheets, self._lang, self)
                        dlg.setWindowTitle(f"{self._t('dlg_select_sheets_title')} — {p.name}")
                        if dlg.exec() != QDialog.DialogCode.Accepted:
                            continue
                        chosen = dlg.selected()
                    for sheet in chosen:
                        _prev, sug = preview_insight_raw_rows(p_str, sheet, max_rows=20, max_cols=25)
                        frame, limits = read_insight_raw_sheet(p_str, sheet, sug, return_limits=True)
                        disp = f"{p.stem} — {normalize_display_text(sheet)}" if len(chosen) > 1 or len(paths) > 1 else normalize_display_text(sheet)
                        entries.append({
                            "name": disp,
                            "path": p,
                            "sheet_name": sheet,
                            "raw_df": frame,
                            "limits_by_col": limits,
                            "header_row": sug,
                        })
            if entries:
                if len(entries) == 1:
                    e = entries[0]
                    self._set_measurements(e["path"], e["raw_df"], e["sheet_name"], limits=e["limits_by_col"])
                else:
                    self.load_batch_datasets(entries)
        except Exception as exc:
            self._error(str(exc))

    def _set_measurements(
        self,
        path: Path,
        frame: pd.DataFrame,
        sheet: str,
        *,
        limits: dict[str, dict[str, float]] | None = None,
        skipped_limit_rows: int = 0,
    ) -> None:
        self.batch_datasets = []
        self._active_batch_index = -1
        self.workbook_path = path
        self.sheet_name = sheet
        self._raw_measurement_data = frame
        self._sheet_limits = dict(limits or {})
        cleaned_df, n_clean = self._apply_cleaning_to_frame(frame, self._sheet_limits)
        self.measurement_data = cleaned_df
        self._cleaned_count = n_clean
        self.data = cleaned_df.copy()
        self._mapping_added_cols = set()
        self._bm_added_cols = set()
        self.data_label.setText(f"{path.name} — {normalize_display_text(sheet)} ({len(cleaned_df):,})")
        self._refresh_batch_ui()
        self._refresh_controls()
        extra = self._t("status_skipped_limits", n=skipped_limit_rows) if skipped_limit_rows else ""
        self._progress(100, self._t("status_loaded_rows", rows=len(cleaned_df), sheet=sheet, extra=extra), level="ok")

    def open_mapping(self) -> None:
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, self._t("dlg_open_map"), "", "Excel / CSV (*.xlsx *.xlsm *.xls *.csv *.tsv)"
            )
            if not path:
                return
            if path.lower().endswith((".csv", ".tsv")):
                sep = "\t" if path.lower().endswith(".tsv") else ","
                df_map = None
                for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
                    try:
                        df_map = pd.read_csv(path, sep=sep, encoding=enc)
                        break
                    except UnicodeDecodeError:
                        continue
                if df_map is None:
                    df_map = pd.read_csv(path, sep=sep, encoding="utf-8", errors="replace")
                self.mapping_data = df_map
                self.mapping_label.setText(f"{Path(path).name} — {Path(path).stem}")
                self._refresh_mapping_key_combo()
                self._progress(100, self._t("status_mapping_loaded", rows=len(self.mapping_data)), level="ok")
                return
            sheets = fast_excel_sheet_names(path)
            sheet = sheets[0]
            if len(sheets) > 1:
                sheet, ok = QInputDialog.getItem(self, self._t("dlg_open_map"), "Sheet:", sheets, 0, False)
                if not ok:
                    return
            self.mapping_data = fast_read_excel(path, sheet_name=sheet)
            self.mapping_label.setText(f"{Path(path).name} — {sheet}")
            self._refresh_mapping_key_combo()
            self._progress(100, self._t("status_mapping_loaded", rows=len(self.mapping_data)), level="ok")
        except Exception as exc:
            self._error(str(exc))

    def open_build_matrix(self) -> None:
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, self._t("dlg_open_bm"), "", "Excel / CSV (*.xlsx *.xlsm *.csv *.tsv)"
            )
            if not path:
                return
            self.bm_path = Path(path)
            sheets = get_bm_sheet_names(path)
            self.bm_sheet_combo.blockSignals(True)
            self.bm_sheet_combo.clear()
            if sheets:
                self.bm_sheet_combo.addItems(sheets)
                default_idx = next((i for i, s in enumerate(sheets) if s.strip().casefold() == "fatp"), 0)
                self.bm_sheet_combo.setCurrentIndex(default_idx)
            self.bm_sheet_combo.blockSignals(False)
            self._reload_build_matrix_from_selection()
        except Exception as exc:
            self._error(str(exc))

    def _reload_build_matrix_from_selection(self) -> None:
        if self.bm_path is None:
            return
        try:
            path_str = str(self.bm_path)
            sheet = self.bm_sheet_combo.currentText() or None
            mode = str(self.bm_mode_combo.currentData() or "table2")
            struct = detect_bm_structure(path_str, sheet)
            self._bm_structure = struct
            if mode == "table1":
                df_bm, cfg_col, meta = parse_build_matrix_table1(path_str, sheet)
            else:
                df_bm, cfg_col, meta = parse_build_matrix_table2(path_str, sheet)

            self.bm_data = df_bm
            self._bm_config_col = cfg_col
            sheet_disp = struct.get("sheet_name") or (sheet or "Sheet1")
            self.bm_label.setText(f"{self.bm_path.name} — {sheet_disp} ({len(df_bm)})")
            self.lbl_bm_structure.setText(struct.get("summary", ""))
            self._refresh_bm_config_combo()
            self._progress(
                100,
                self._t("status_bm_loaded", rows=len(self.bm_data), cols=len(self.bm_data.columns)),
                level="ok",
            )
        except Exception as exc:
            self._error(str(exc))

    # ── Combo Refresh & Mapping ─────────────────────────────────────────────
    def _make_filterable_combo(self, placeholder: str = "Filter...") -> tuple[QWidget, QLineEdit, QComboBox]:
        return make_filterable_combo(placeholder)

    @staticmethod
    def _apply_combo_filter(combo: QComboBox, filter_text: str) -> None:
        apply_combo_filter(combo, filter_text)

    @staticmethod
    def _combo(combo: QComboBox, names: list[str], selected: str = "") -> None:
        populate_filterable_combo(combo, names, selected)

    def _refresh_mapping_key_combo(self) -> None:
        if self.mapping_data is None:
            return
        best = detect_best_mapping_key(self.measurement_data, self.unit_key.currentText(), self.mapping_data) or ""
        self._combo(self.mapping_key, [str(c) for c in self.mapping_data.columns], best)

    def _refresh_bm_config_combo(self) -> None:
        if self.data is None:
            return
        names = [str(c) for c in self.data.columns]
        preferred = "Configs" if "Configs" in names else (detect_config_column(self.data) or "")
        self._combo(self.bm_config_key, names, preferred)

    def _refresh_controls(self) -> None:
        if self.measurement_data is None or self.data is None:
            return
        prev_unit_key = self.unit_key.currentText()
        detected_key = detect_key_column(self.measurement_data) or ""
        self._combo(
            self.unit_key,
            [str(c) for c in self.measurement_data.columns],
            prev_unit_key if prev_unit_key in self.measurement_data.columns else detected_key,
        )
        self._refresh_mapping_key_combo()
        self._refresh_bm_config_combo()
        self._update_preview()

    def _update_preview_stats_labels(self) -> None:
        if self.data is None:
            self.lbl_stat_rows.setText(self._t("stat_rows", v="—"))
            self.lbl_stat_cols.setText(self._t("stat_cols", v="—"))
            self.lbl_stat_numeric.setText(self._t("stat_numeric", v="—"))
            self.lbl_stat_specs.setText(self._t("stat_specs", v="—"))
            return
        num_cols = numeric_columns(self.data)
        self.lbl_stat_rows.setText(self._t("stat_rows", v=f"{len(self.data):,}"))
        self.lbl_stat_cols.setText(self._t("stat_cols", v=f"{len(self.data.columns):,}"))
        self.lbl_stat_numeric.setText(self._t("stat_numeric", v=f"{len(num_cols):,}"))
        self.lbl_stat_specs.setText(self._t("stat_specs", v=f"{len(self._sheet_limits):,}"))

    def _update_preview(self) -> None:
        has_data = self.data is not None
        self.btn_export_mapped_excel.setEnabled(has_data)
        if hasattr(self, "btn_auto_pptx"):
            self.btn_auto_pptx.setEnabled(has_data)
        self._update_preview_stats_labels()
        self.lbl_cleaned_count.setText(self._t("badge_cleaned_count", n=self._total_cleaned_count()))
        if self.data is None:
            self.preview_table.setRowCount(0)
            self.preview_table.setColumnCount(0)
            return

        preview_df = self.data.head(50)
        cols = [str(c) for c in preview_df.columns]
        self.preview_table.setColumnCount(len(cols))
        self.preview_table.setHorizontalHeaderLabels([normalize_display_text(c) for c in cols])
        self.preview_table.setRowCount(len(preview_df))
        for r_idx in range(len(preview_df)):
            for c_idx in range(len(cols)):
                val = preview_df.iloc[r_idx, c_idx]
                text = "" if pd.isna(val) else str(val)
                self.preview_table.setItem(r_idx, c_idx, QTableWidgetItem(text))

    def run_mapping(self) -> None:
        if self.measurement_data is None or self.mapping_data is None:
            self._error(self._t("err_load_both_first"))
            return
        try:
            if self.batch_datasets:
                total_matched = 0
                total_units = 0
                total_fuzzy = 0
                for entry in self.batch_datasets:
                    src_df = entry["cleaned_df"]
                    unit_k = self.unit_key.currentText()
                    if unit_k not in src_df.columns:
                        unit_k = detect_key_column(src_df) or ""
                    if not unit_k:
                        continue
                    mapped_df, m_info = auto_map_units(
                        src_df,
                        self.mapping_data,
                        unit_k,
                        self.mapping_key.currentText(),
                        fuzzy=self.fuzzy_enabled.isChecked(),
                        fuzzy_threshold=self.fuzzy_threshold.value(),
                    )
                    entry["mapped_df"] = mapped_df
                    entry["mapping_info"] = m_info
                    entry["mapping_added_cols"] = set(m_info.get("mapped_columns", []))
                    entry["bm_added_cols"] = set()
                    entry["jmp_model"] = None
                    total_matched += int(m_info["matched_rows"])
                    total_units += int(m_info["unit_rows"])
                    total_fuzzy += int(m_info["fuzzy_matches"])
                self._sync_active_batch_to_fields(max(0, self._active_batch_index))
                self._refresh_batch_ui()
                self._refresh_controls()
                rate_pct = (total_matched / max(1, total_units)) * 100.0
                self._progress(
                    100,
                    self._t("status_mapped", matched=total_matched, total=total_units, rate=rate_pct, fuzzy=total_fuzzy),
                    level="ok" if rate_pct >= 50.0 else "warning",
                )
                return

            self.data, self.mapping_info = auto_map_units(
                self.measurement_data,
                self.mapping_data,
                self.unit_key.currentText(),
                self.mapping_key.currentText(),
                fuzzy=self.fuzzy_enabled.isChecked(),
                fuzzy_threshold=self.fuzzy_threshold.value(),
            )
            self._mapping_added_cols = set(self.mapping_info.get("mapped_columns", []))
            self._bm_added_cols = set()
            self._refresh_controls()
            matched_n = int(self.mapping_info["matched_rows"])
            rate_pct = float(self.mapping_info["match_rate_pct"])
            if matched_n == 0:
                self._progress(100, self._t("status_mapping_zero"), level="error")
            elif rate_pct < 50.0:
                self._progress(
                    100,
                    self._t(
                        "status_mapping_low",
                        matched=matched_n,
                        total=self.mapping_info["unit_rows"],
                        rate=rate_pct,
                    ),
                    level="warning",
                )
            else:
                self._progress(
                    100,
                    self._t(
                        "status_mapped",
                        matched=matched_n,
                        total=self.mapping_info["unit_rows"],
                        rate=rate_pct,
                        fuzzy=self.mapping_info["fuzzy_matches"],
                    ),
                    level="ok",
                )
        except Exception as exc:
            self._error(str(exc))

    def run_build_matrix_bridge(self) -> None:
        if self.data is None or self.bm_data is None:
            self._error("Load measurement/mapping data and Build Matrix first.")
            return
        try:
            if self.batch_datasets:
                total_matched = 0
                total_units = 0
                added_cols: set[str] = set()
                for entry in self.batch_datasets:
                    cur_df = entry["mapped_df"]
                    cfg_col = self.bm_config_key.currentText()
                    if cfg_col not in cur_df.columns:
                        cfg_col = detect_config_column(cur_df)
                    if not cfg_col:
                        continue
                    bridged_df, bm_info = map_build_matrix(
                        cur_df,
                        self.bm_data,
                        data_config_col=cfg_col,
                        bm_config_col=self._bm_config_col or None,
                    )
                    entry["mapped_df"] = bridged_df
                    entry["bm_added_cols"] |= set(bm_info.get("bm_columns", []))
                    entry["jmp_model"] = None
                    total_matched += int(bm_info["matched_rows"])
                    total_units += int(bm_info["unit_rows"])
                    added_cols |= set(bm_info.get("bm_columns", []))
                self._sync_active_batch_to_fields(max(0, self._active_batch_index))
                self._refresh_batch_ui()
                self._refresh_controls()
                rate_pct = (total_matched / max(1, total_units)) * 100.0
                self._progress(
                    100,
                    self._t("status_bm_bridged", matched=total_matched, total=total_units, rate=rate_pct, cols=len(added_cols)),
                    level="ok",
                )
                return

            cfg_col = self.bm_config_key.currentText() or detect_config_column(self.data)
            self.data, bm_info = map_build_matrix(
                self.data,
                self.bm_data,
                data_config_col=cfg_col,
                bm_config_col=self._bm_config_col or None,
            )
            self._bm_added_cols |= set(bm_info.get("bm_columns", []))
            self._refresh_controls()
            self._progress(
                100,
                self._t(
                    "status_bm_bridged",
                    matched=bm_info["matched_rows"],
                    total=bm_info["unit_rows"],
                    rate=bm_info["match_rate_pct"],
                    cols=len(bm_info["bm_columns"]),
                ),
                level="ok",
            )
        except Exception as exc:
            self._error(str(exc))

    # ── Open JMP Data Table ─────────────────────────────────────────────────
    def _build_model_for_frame(
        self,
        df_src: pd.DataFrame,
        *,
        name: str,
        source_info: str,
        limits: dict[str, dict[str, float]],
    ) -> JMPDataTableModel:
        df_out = df_src.copy()
        sn_col = self.unit_key.currentText()
        if sn_col not in df_out.columns:
            sn_col = detect_key_column(df_out) or ""
        specs_by_col: dict[str, dict[str, float | None]] = {}
        for col, entry in (limits or {}).items():
            if col in df_out.columns:
                specs_by_col[str(col)] = {
                    "LSL": entry.get("LSL"),
                    "Target": entry.get("Target"),
                    "USL": entry.get("USL"),
                }
        if self.chk_dedup_on_open.isChecked() and sn_col and sn_col in df_out.columns:
            dup_mode = str(self.duplicate_mode.currentData() or "Keep last + NG")
            spec_cols = [c for c in specs_by_col if c in df_out.columns]
            fail_mask = (
                JMPDataTableModel(df=df_out, specs_by_col=specs_by_col).compute_fail_mask(spec_cols)
                if spec_cols
                else None
            )
            df_out = deduplicate_units(df_out, sn_col, dup_mode, fail_mask)
        return JMPDataTableModel(
            df=df_out,
            name=name,
            source_info=source_info,
            specs_by_col=specs_by_col,
            sn_column=sn_col,
        )

    def build_jmp_model(self) -> JMPDataTableModel:
        """Build a JMPDataTableModel from the current mapped/raw dataset and extracted sheet specs."""
        if self.data is None:
            raise ValueError(self._t("err_load_meas_first"))
        table_name = self.sheet_name or (self.workbook_path.stem if self.workbook_path else "Data Table")
        source_info = f"{self.workbook_path.name} — {self.sheet_name}" if self.workbook_path else ""
        return self._build_model_for_frame(
            self.data,
            name=table_name,
            source_info=source_info,
            limits=self._sheet_limits,
        )

    def build_jmp_models(self) -> list[tuple[str, JMPDataTableModel]]:
        """Build JMPDataTableModels for ALL loaded batch datasets (or single active dataset)."""
        if self.batch_datasets:
            out: list[tuple[str, JMPDataTableModel]] = []
            for entry in self.batch_datasets:
                mdl = self._build_model_for_frame(
                    entry["mapped_df"],
                    name=entry["name"],
                    source_info=f"{entry['path'].name} — {entry['sheet_name']}",
                    limits=entry.get("limits_by_col") or {},
                )
                entry["jmp_model"] = mdl
                out.append((entry["name"], mdl))
            return out
        mdl = self.build_jmp_model()
        return [(normalize_display_text(mdl.name), mdl)]

    def open_data_table(self) -> None:
        if self.data is None:
            self._error(self._t("err_load_meas_first"))
            return
        try:
            from jmp_data_table import JMPDataTableWindow

            model = self.build_jmp_model()
            self._child_windows = [w for w in self._child_windows if w.isVisible()]
            win = JMPDataTableWindow(model, lang=self._lang)
            win.show()
            self._child_windows.append(win)
            self._progress(100, f"Opened Data Table: {model.name} ({len(model.df):,} rows)", level="ok")
        except Exception as exc:
            self._error(str(exc))

    def export_mapped_excel(self) -> bool:
        if self.data is None:
            self._error(self._t("err_load_meas_first"))
            return False
        try:
            default_stem = self.workbook_path.stem if self.workbook_path else "mapped_data"
            default_name = f"{default_stem}_mapped.xlsx"
            out_path, _ = QFileDialog.getSaveFileName(self, "Export Mapped Excel", default_name, "Excel (*.xlsx)")
            if not out_path:
                return False
            if not out_path.lower().endswith(".xlsx"):
                out_path += ".xlsx"
            df_export = self.build_jmp_model().export_dataframe()
            df_export.to_excel(out_path, index=False)
            self._progress(100, f"Exported mapped Excel ({len(df_export):,} rows) to {Path(out_path).name}", level="ok")
            return True
        except Exception as exc:
            self._error(str(exc))
            return False

    def open_auto_pptx_export(self) -> None:
        if self.data is None:
            self._error(self._t("err_load_meas_first"))
            return
        try:
            from auto_pptx_report import AutoPptxExportDialog

            target = self.build_jmp_models() if self.is_batch_mode() else self.build_jmp_model()
            dlg = AutoPptxExportDialog(target, parent=self, lang=self._lang)
            dlg.exec()
        except Exception as exc:
            self._error(str(exc))

    def start_over(self) -> None:
        self.workbook_path = None
        self.sheet_name = ""
        self._raw_measurement_data = None
        self._cleaned_count = 0
        self.batch_datasets = []
        self._active_batch_index = -1
        self.measurement_data = None
        self.mapping_data = None
        self.bm_path = None
        self.bm_data = None
        self._bm_config_col = ""
        self._bm_structure = None
        self.data = None
        self.mapping_info = None
        self._mapping_added_cols = set()
        self._bm_added_cols = set()
        self._sheet_limits = {}
        self.data_label.setText(self._t("meas_not_loaded"))
        self.mapping_label.setText(self._t("mapping_optional"))
        self.bm_label.setText(self._t("bm_optional"))
        self.lbl_bm_structure.setText("")
        self.bm_sheet_combo.clear()
        for flt in (self.unit_key_filter, self.mapping_key_filter, self.bm_config_filter):
            flt.clear()
        for cb in (self.unit_key, self.mapping_key, self.bm_config_key):
            cb.setProperty("_all_items", [])
            cb.clear()
        self._refresh_batch_ui()
        self._update_preview()
        self._progress(0, self._t("status_reset"), level="info")

    def closeEvent(self, event: QCloseEvent) -> None:
        def _cleanup() -> None:
            for sig, slot in (
                (get_theme_bus().themeChanged, self._on_global_theme_changed),
                (get_language_bus().languageChanged, self._on_global_language_changed),
            ):
                try:
                    sig.disconnect(slot)
                except Exception:
                    pass

        if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or getattr(
            self, "_suppress_close_prompt", False
        ):
            _cleanup()
            event.accept()
            return
        if self.data is None or self.data.empty:
            _cleanup()
            event.accept()
            return
        msg = QMessageBox(self)
        msg.setWindowTitle(self._t("dlg_close_save_title"))
        msg.setText(self._t("dlg_close_save_msg"))
        msg.setIcon(QMessageBox.Icon.Question)
        btn_save = msg.addButton(self._t("btn_save"), QMessageBox.ButtonRole.AcceptRole)
        btn_dont = msg.addButton(self._t("btn_dont_save"), QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = msg.addButton(self._t("btn_cancel"), QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_save)
        msg.exec()
        clicked = msg.clickedButton()
        if clicked is btn_cancel:
            event.ignore()
            return
        if clicked is btn_save and not self.export_mapped_excel():
            event.ignore()
            return
        _cleanup()
        event.accept()

"""Shared cross-platform Qt theme, light palette protection, and dialogs."""
from __future__ import annotations

import sys

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from i18n import DEFAULT_LANGUAGE, tr

_CURRENT_THEME: str = "light"
_CURRENT_LANGUAGE: str = DEFAULT_LANGUAGE


def get_current_theme() -> str:
    return _CURRENT_THEME


def get_current_language() -> str:
    return _CURRENT_LANGUAGE


def platform_font_family() -> str:
    """Return a crisp, native sans-serif stack for macOS, Windows, or Linux."""
    if sys.platform == "darwin":
        return '".AppleSystemUIFont", "SF Pro Text", "PingFang SC", "Helvetica Neue", sans-serif'
    if sys.platform == "win32":
        return '"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif'
    return '"Noto Sans", "DejaVu Sans", sans-serif'


def build_app_stylesheet(theme: str = "light") -> str:
    """Precision Metrology Light/Dark QSS tailored for Operate-mode engineering tools."""
    font_stack = platform_font_family()
    if str(theme).lower() == "dark":
        return f"""
QMainWindow, QDialog {{
    background-color: #0f172a;
    color: #f1f5f9;
    font-family: {font_stack};
    font-size: 10pt;
}}
QWidget {{
    font-family: {font_stack};
    font-size: 10pt;
    color: #e2e8f0;
}}
QFrame#topHeaderBar {{
    background-color: #1e293b;
    border-bottom: 1px solid #334155;
}}
QFrame#fileSourceBar {{
    background-color: #162032;
    border-bottom: 1px solid #334155;
}}
QFrame#chartCard, QFrame#tableCard, QFrame#jmpControlsCard {{
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
}}
QLabel {{
    color: #e2e8f0;
    background-color: transparent;
}}
QLabel#appTitle, QLabel#appTitleLabel {{
    font-size: 12pt;
    font-weight: 700;
    color: #f8fafc;
}}
QLabel#sectionTitle, QLabel#sectionHeader {{
    font-size: 10pt;
    font-weight: 700;
    color: #38bdf8;
}}
QLabel#mutedLabel, QLabel#subtleHint {{
    font-size: 9pt;
    color: #94a3b8;
}}
QGroupBox {{
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    margin-top: 10px;
    padding: 8px 6px 6px 6px;
    font-weight: 700;
    color: #e2e8f0;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
    color: #38bdf8;
}}
QPushButton, QToolButton {{
    background-color: #334155;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 5px;
    padding: 4px 10px;
    font-weight: 600;
}}
QPushButton:hover, QToolButton:hover {{
    background-color: #475569;
    border-color: #64748b;
}}
QPushButton:pressed {{
    background-color: #1e293b;
}}
QPushButton#primaryBtn, QPushButton#primaryButton, QPushButton#accentPrimary {{
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #1d4ed8;
    border-radius: 4px;
    padding: 6px 12px;
    font-weight: 700;
}}
QPushButton#primaryBtn:hover, QPushButton#primaryButton:hover, QPushButton#accentPrimary:hover {{
    background-color: #1d4ed8;
}}
QPushButton#accentSecondary, QPushButton#modeButton, QPushButton#workspaceModeBtn {{
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: 7px 14px;
    font-size: 9.5pt;
    font-weight: 600;
    text-align: center;
}}
QPushButton#accentSecondary:hover, QPushButton#modeButton:hover, QPushButton#workspaceModeBtn:hover {{
    background-color: #334155;
    border-color: #64748b;
}}
QPushButton#workspaceModeBtn:pressed {{
    background-color: #0f172a;
}}
QPushButton#accentSecondary:disabled, QPushButton#accentPrimary:disabled, QPushButton#workspaceModeBtn:disabled {{
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}}
QPushButton#accentBtn {{
    background-color: #059669;
    color: #ffffff;
    border: 1px solid #047857;
}}
QPushButton#accentBtn:hover {{
    background-color: #047857;
}}
QPushButton#helpBadgeBtn {{
    background-color: #334155;
    color: #38bdf8;
    border: 1px solid #475569;
    border-radius: 9px;
    padding: 0px;
    font-size: 8pt;
    font-weight: 700;
}}
QPushButton#helpBadgeBtn:hover {{
    background-color: #0284c7;
    color: #ffffff;
    border-color: #0284c7;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: #0f172a;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: 4px 8px;
    min-height: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: #1e293b;
    color: #f1f5f9;
    selection-background-color: #0284c7;
}}
QListWidget, QTableWidget, QTableView {{
    background-color: #0f172a;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 5px;
    gridline-color: #334155;
}}
QHeaderView::section {{
    background-color: #1e293b;
    color: #e2e8f0;
    border: 1px solid #334155;
    padding: 4px 6px;
    font-weight: 700;
}}
QTabWidget::pane {{
    border: 1px solid #334155;
    background-color: #1e293b;
    border-radius: 6px;
}}
QTabBar::tab {{
    background-color: #0f172a;
    color: #94a3b8;
    border: 1px solid #334155;
    padding: 5px 12px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
}}
QTabBar::tab:selected {{
    background-color: #1e293b;
    color: #38bdf8;
    font-weight: 700;
}}
QProgressBar {{
    border: 1px solid #334155;
    border-radius: 4px;
    background-color: #0f172a;
    text-align: center;
    color: #f1f5f9;
}}
QProgressBar::chunk {{
    background-color: #0284c7;
    border-radius: 3px;
}}
QScrollArea {{
    border: none;
    background-color: transparent;
}}
QToolTip {{
    background-color: #0f172a;
    color: #f8fafc;
    border: 1px solid #38bdf8;
    border-radius: 4px;
    padding: 5px 8px;
}}
"""
    return f"""
QMainWindow, QDialog {{
    background-color: #f2f2f4;
    color: #1f2328;
    font-family: {font_stack};
    font-size: 10pt;
}}
QWidget {{
    font-family: {font_stack};
    font-size: 10pt;
}}
QFrame#topHeaderBar {{
    background-color: #ffffff;
    border-bottom: 1px solid #d0d4dc;
}}
QFrame#fileSourceBar {{
    background-color: #f7f8fa;
    border-bottom: 1px solid #d8dce3;
}}
QFrame#chartCard, QFrame#tableCard {{
    background-color: #ffffff;
    border: 1px solid #c8ccd2;
    border-radius: 4px;
}}
QFrame#chartToolbar {{
    background-color: #f7f8fa;
    border-bottom: 1px solid #d8dce3;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}}
QGroupBox {{
    background-color: #ffffff;
    border: 1px solid #c8ccd2;
    border-radius: 4px;
    margin-top: 12px;
    padding: 12px 10px 10px 10px;
    font-weight: 700;
    color: #1f2328;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 5px;
    color: #1f2328;
    background-color: #ffffff;
}}
QLabel {{
    color: #1f2328;
}}
QLabel#appTitleLabel {{
    font-size: 12pt;
    font-weight: 700;
    color: #1f2328;
}}
QLabel#versionBadge {{
    background-color: #e8edf4;
    color: #1e3a5f;
    border: 1px solid #c5d2e3;
    border-radius: 4px;
    padding: 2px 7px;
    font-size: 9pt;
    font-weight: 700;
}}
QLabel#fileBadge {{
    background-color: #ffffff;
    border: 1px solid #c8ccd2;
    border-radius: 4px;
    padding: 3px 8px;
    color: #4b5563;
    font-size: 8.5pt;
}}
QLabel#zoomBadge {{
    background-color: #eef1f5;
    border: 1px solid #c8ccd2;
    color: #1f2328;
    border-radius: 4px;
    padding: 3px 8px;
    font-size: 8.5pt;
    font-weight: 600;
}}
QLabel#pageLabel {{
    font-weight: 700;
    color: #1f2328;
    padding: 0 5px;
}}
QLabel#sectionHeader {{
    font-size: 9.5pt;
    font-weight: 700;
    color: #1f2328;
}}
QLabel#subtleHint {{
    font-size: 8.5pt;
    color: #57606a;
}}
QPushButton {{
    background-color: #ffffff;
    color: #1f2328;
    border: 1px solid #c4c9d1;
    border-radius: 4px;
    padding: 5px 10px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: #f3f5f8;
    border-color: #9aa3af;
}}
QPushButton:pressed {{
    background-color: #e5e9ef;
}}
QPushButton:focus {{
    border: 1.5px solid #1e56a0;
}}
QPushButton:checked {{
    background-color: #e8f0fb;
    border-color: #1e56a0;
    color: #1e56a0;
}}
QPushButton:disabled {{
    background-color: #f3f4f6;
    color: #9ca3af;
    border-color: #d8dce3;
}}
QPushButton#primaryButton, QPushButton#accentPrimary, QPushButton#primaryBtn {{
    background-color: #1e56a0;
    color: #ffffff;
    border: 1px solid #174480;
    border-radius: 4px;
    padding: 7px 14px;
    font-size: 9.5pt;
    font-weight: 700;
}}
QPushButton#primaryButton:hover, QPushButton#accentPrimary:hover, QPushButton#primaryBtn:hover {{
    background-color: #174480;
}}
QPushButton#primaryButton:pressed, QPushButton#accentPrimary:pressed, QPushButton#primaryBtn:pressed {{
    background-color: #123666;
}}
QPushButton#primaryButton:disabled, QPushButton#accentPrimary:disabled, QPushButton#primaryBtn:disabled {{
    background-color: #94a3b8;
    border-color: #94a3b8;
    color: #f8fafc;
}}
QPushButton#accentSecondary, QPushButton#modeButton, QPushButton#workspaceModeBtn {{
    background-color: #ffffff;
    color: #1f2328;
    border: 1px solid #c4c9d1;
    border-radius: 4px;
    padding: 7px 14px;
    font-size: 9.5pt;
    font-weight: 600;
    text-align: center;
}}
QPushButton#accentSecondary:hover, QPushButton#modeButton:hover, QPushButton#workspaceModeBtn:hover {{
    background-color: #eef2f7;
    border-color: #8b95a5;
}}
QPushButton#workspaceModeBtn:pressed {{
    background-color: #e2e8f0;
}}
QPushButton#workspaceModeBtn:disabled {{
    background-color: #f3f4f6;
    color: #9ca3af;
    border-color: #d8dce3;
}}
QPushButton#dangerSubtle {{
    color: #b91c1c;
    border-color: #e5b4b4;
    background-color: #fef2f2;
}}
QPushButton#dangerSubtle:hover {{
    background-color: #fee2e2;
}}
QPushButton#miniLinkButton {{
    background-color: transparent;
    border: none;
    color: #1e56a0;
    padding: 2px 6px;
    font-size: 8.5pt;
    font-weight: 600;
}}
QPushButton#miniLinkButton:hover {{
    text-decoration: underline;
    background-color: #eef2f7;
    border-radius: 4px;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: #ffffff;
    border: 1px solid #c4c9d1;
    border-radius: 4px;
    padding: 4px 8px;
    color: #1f2328;
    min-height: 22px;
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1.5px solid #0f4c5c;
}}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    background-color: #f1f5f9;
    color: #94a3b8;
    border-color: #e2e8f0;
}}
QComboBox QAbstractItemView {{
    background-color: #ffffff;
    color: #111827;
    border: 1px solid #cbd5e1;
    selection-background-color: #e6f2f5;
    selection-color: #0f4c5c;
    outline: 0;
}}
QCheckBox, QRadioButton {{
    color: #1f2937;
    spacing: 6px;
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: #94a3b8;
}}
QListWidget, QTableWidget, QTableView {{
    background-color: #ffffff;
    color: #111827;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    alternate-background-color: #f8fafc;
    selection-background-color: #e6f2f5;
    selection-color: #0f4c5c;
    gridline-color: #e2e8f0;
    outline: 0;
}}
QHeaderView::section {{
    background-color: #f1f5f9;
    color: #374151;
    font-weight: 700;
    padding: 5px 7px;
    border: none;
    border-right: 1px solid #e2e8f0;
    border-bottom: 1px solid #cbd5e1;
}}
QProgressBar {{
    background-color: #e2e8f0;
    border: none;
    border-radius: 4px;
    height: 8px;
}}
QProgressBar::chunk {{
    background-color: #0f4c5c;
    border-radius: 4px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: #d6dde6;
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: #0f4c5c;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: #ffffff;
    border: 1.5px solid #0f4c5c;
    width: 13px;
    height: 13px;
    margin: -5px 0;
    border-radius: 7px;
}}
QSlider::handle:horizontal:hover {{
    background: #e6f2f5;
}}
QSplitter::handle {{
    background-color: #e2e8f0;
}}
QSplitter::handle:horizontal {{
    width: 4px;
}}
QSplitter::handle:vertical {{
    height: 4px;
}}
QScrollArea {{
    border: none;
    background-color: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #cbd5e1;
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: #94a3b8;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
    height: 0px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 9px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #cbd5e1;
    border-radius: 4px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: #94a3b8;
}}
QToolTip {{
    background-color: #111827;
    color: #f8fafc;
    border: 1px solid #374151;
    border-radius: 4px;
    padding: 4px 8px;
}}
"""


def _build_light_palette() -> QPalette:
    """Explicit light palette so macOS/Windows Dark Mode never bleeds into light QSS."""
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#f4f5f7"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#111827"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#f8fafc"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#111827"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f8fafc"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#111827"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#64748b"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#1f2937"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#0f4c5c"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#0f4c5c"))
    pal.setColor(QPalette.ColorRole.Light, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Midlight, QColor("#e2e8f0"))
    pal.setColor(QPalette.ColorRole.Mid, QColor("#94a3b8"))
    pal.setColor(QPalette.ColorRole.Dark, QColor("#64748b"))
    pal.setColor(QPalette.ColorRole.Shadow, QColor("#334155"))

    # Disabled group
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor("#94a3b8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#94a3b8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#94a3b8"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Base, QColor("#f1f5f9"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor("#f1f5f9"))
    return pal


def _build_dark_palette() -> QPalette:
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor("#0f172a"))
    pal.setColor(QPalette.ColorRole.WindowText, QColor("#f1f5f9"))
    pal.setColor(QPalette.ColorRole.Base, QColor("#0f172a"))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#1e293b"))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor("#0f172a"))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor("#f8fafc"))
    pal.setColor(QPalette.ColorRole.Text, QColor("#f1f5f9"))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#64748b"))
    pal.setColor(QPalette.ColorRole.Button, QColor("#334155"))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor("#f1f5f9"))
    pal.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#0284c7"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.ColorRole.Link, QColor("#38bdf8"))
    pal.setColor(QPalette.ColorRole.Light, QColor("#334155"))
    pal.setColor(QPalette.ColorRole.Midlight, QColor("#1e293b"))
    pal.setColor(QPalette.ColorRole.Mid, QColor("#475569"))
    pal.setColor(QPalette.ColorRole.Dark, QColor("#0f172a"))
    pal.setColor(QPalette.ColorRole.Shadow, QColor("#020617"))
    return pal


def apply_app_theme(app: QApplication | None = None, theme: str = "light", force: bool = False) -> None:
    """Apply cross-platform Fusion style, light/dark palette, font, and QSS."""
    global _CURRENT_THEME
    instance = app or QApplication.instance()
    if instance is None or not isinstance(instance, QApplication):
        return
    norm_theme = "dark" if str(theme).lower() == "dark" else "light"
    if instance.property("_auto_charting_themed") is True and instance.property("_auto_charting_theme") == norm_theme and not force:
        return
    _CURRENT_THEME = norm_theme
    instance.setStyle("Fusion")
    instance.setPalette(_build_dark_palette() if norm_theme == "dark" else _build_light_palette())
    if not instance.property("_auto_charting_font_set"):
        base_font = QFont()
        if sys.platform == "darwin":
            base_font.setFamily(".AppleSystemUIFont")
            base_font.setPointSize(11)
        elif sys.platform == "win32":
            base_font.setFamily("Segoe UI")
            base_font.setPointSize(9)
        else:
            base_font.setPointSize(9)
        instance.setFont(base_font)
        instance.setProperty("_auto_charting_font_set", True)
    instance.setStyleSheet(build_app_stylesheet(norm_theme))
    instance.setProperty("_auto_charting_themed", True)
    instance.setProperty("_auto_charting_theme", norm_theme)


class _ThemeBus(QObject):
    """Global signal bus broadcasting live Dark/Light theme changes to all open windows."""

    themeChanged = Signal(str)


_THEME_BUS: _ThemeBus | None = None


def get_theme_bus() -> _ThemeBus:
    """Return the process-wide ThemeBus singleton."""
    global _THEME_BUS
    if _THEME_BUS is None:
        _THEME_BUS = _ThemeBus(QApplication.instance())
    return _THEME_BUS


def set_app_theme(theme: str, app: QApplication | None = None) -> str:
    """Switch application theme ('light' or 'dark') live across all windows."""
    apply_app_theme(app=app, theme=theme, force=True)
    get_theme_bus().themeChanged.emit(_CURRENT_THEME)
    return _CURRENT_THEME


class _LanguageBus(QObject):
    """Global signal bus broadcasting live UI language changes to all open windows."""

    languageChanged = Signal(str)
    language_changed = Signal(str)


_LANGUAGE_BUS: _LanguageBus | None = None


def get_language_bus() -> _LanguageBus:
    """Return the process-wide LanguageBus singleton."""
    global _LANGUAGE_BUS
    if _LANGUAGE_BUS is None:
        _LANGUAGE_BUS = _LanguageBus(QApplication.instance())
    return _LANGUAGE_BUS


def set_app_language(lang: str) -> str:
    """Switch application language ('en', 'zh', or 'vi') live across all open windows."""
    global _CURRENT_LANGUAGE
    norm = str(lang or DEFAULT_LANGUAGE).strip().lower()
    if norm not in {"en", "zh", "vi"}:
        norm = DEFAULT_LANGUAGE
    _CURRENT_LANGUAGE = norm
    bus = get_language_bus()
    bus.languageChanged.emit(_CURRENT_LANGUAGE)
    bus.language_changed.emit(_CURRENT_LANGUAGE)
    return _CURRENT_LANGUAGE


class NoWheelEventFilter(QObject):
    """Prevent accidental mouse wheel / trackpad scroll changes on QComboBox and QAbstractSpinBox widgets."""

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel and isinstance(watched, (QComboBox, QAbstractSpinBox)):
            event.ignore()
            return True
        return super().eventFilter(watched, event)


def disable_wheel_on_combos(root: QWidget) -> None:
    """Install NoWheelEventFilter on all QComboBox and QAbstractSpinBox descendants of root."""
    filt = root.findChild(NoWheelEventFilter, "_noWheelComboFilter")
    if filt is None:
        filt = NoWheelEventFilter(root)
        filt.setObjectName("_noWheelComboFilter")
    for w in (*root.findChildren(QComboBox), *root.findChildren(QAbstractSpinBox)):
        w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        w.removeEventFilter(filt)
        w.installEventFilter(filt)


def set_status_message(label: QLabel, message: str, level: str = "info") -> None:
    """Render a color-coded status message with clear icon/badge feedback."""
    is_dark = _CURRENT_THEME == "dark"
    palette_map = {
        "ok": ("✓", "#15803d" if not is_dark else "#4ade80", "#f0fdf4" if not is_dark else "#052e16", "#86efac" if not is_dark else "#166534"),
        "error": ("✕", "#b91c1c" if not is_dark else "#f87171", "#fef2f2" if not is_dark else "#450a0a", "#fca5a5" if not is_dark else "#991b1b"),
        "warning": ("⚠", "#b45309" if not is_dark else "#fbbf24", "#fffbeb" if not is_dark else "#451a03", "#fcd34d" if not is_dark else "#92400e"),
        "info": ("ℹ", "#1e293b" if not is_dark else "#e2e8f0", "#f8fafc" if not is_dark else "#1e293b", "#cbd5e1" if not is_dark else "#334155"),
    }
    icon, fg, bg, border = palette_map.get(level, palette_map["info"])
    label.setText(f"{icon}  {message}")
    label.setStyleSheet(
        f"color: {fg}; background-color: {bg}; border: 1px solid {border}; "
        "border-radius: 5px; padding: 3px 8px; font-weight: 600;"
    )


class HelpBadge(QPushButton):
    """Compact '?' badge showing rich contextual help on hover and click."""

    def __init__(self, title: str, description: str, parent: QWidget | None = None):
        super().__init__("?", parent)
        self.setObjectName("helpBadgeBtn")
        self.setFixedSize(18, 18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._title = title
        self._description = description
        self.setToolTip(f"<b>{title}</b><br>{description}")
        self._apply_badge_theme(_CURRENT_THEME)
        get_theme_bus().themeChanged.connect(self._apply_badge_theme)
        self.destroyed.connect(self._on_destroyed)
        self.clicked.connect(self._show_callout)

    def _apply_badge_theme(self, theme: str) -> None:
        if str(theme).lower() == "dark":
            self.setStyleSheet(
                "QPushButton#helpBadgeBtn { background-color: #1e3a5f; color: #7dd3fc; "
                "border: 1px solid #0284c7; border-radius: 9px; font-size: 8pt; font-weight: 700; padding: 0; }"
                "QPushButton#helpBadgeBtn:hover { background-color: #0284c7; color: #ffffff; }"
            )
        else:
            self.setStyleSheet(
                "QPushButton#helpBadgeBtn { background-color: #e0f2fe; color: #0369a1; "
                "border: 1px solid #bae6fd; border-radius: 9px; font-size: 8pt; font-weight: 700; padding: 0; }"
                "QPushButton#helpBadgeBtn:hover { background-color: #0284c7; color: #ffffff; }"
            )

    def _on_destroyed(self, *_args) -> None:
        try:
            get_theme_bus().themeChanged.disconnect(self._apply_badge_theme)
        except Exception:
            pass

    def set_help(self, title: str, description: str) -> None:
        self._title = title
        self._description = description
        self.setToolTip(f"<b>{title}</b><br>{description}")

    def _show_callout(self) -> None:
        QToolTip.showText(self.mapToGlobal(self.rect().bottomRight()), f"<b>{self._title}</b><br>{self._description}", self)


class GuidedTourDialog(QDialog):
    """Step-by-step onboarding bubble guide for new users."""

    def __init__(
        self,
        steps: list[tuple[str, str]],
        title: str | None = None,
        parent: QWidget | None = None,
        lang: str | None = None,
    ):
        super().__init__(parent)
        self._lang = lang or DEFAULT_LANGUAGE
        self.setWindowTitle(title or tr("tour_default_title", self._lang))
        self.resize(640, 430)
        self._steps = steps
        self._idx = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        self.lbl_step = QLabel()
        self.lbl_step.setStyleSheet("font-size: 11pt; font-weight: 700;")
        self.lbl_body = QLabel()
        self.lbl_body.setWordWrap(True)
        self.lbl_body.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_body.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.lbl_body.setStyleSheet("font-size: 9.5pt; padding: 12px; line-height: 1.45;")

        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.StyledPanel)
        scroll.setWidget(self.lbl_body)

        self.lbl_counter = QLabel()
        self.lbl_counter.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(self.lbl_step)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.lbl_counter)

        nav = QHBoxLayout()
        self.btn_prev = QPushButton(tr("tour_back", self._lang))
        self.btn_next = QPushButton(tr("tour_next", self._lang))
        self.btn_next.setObjectName("primaryBtn")
        self.btn_close = QPushButton(tr("tour_done", self._lang))
        self.btn_prev.clicked.connect(lambda: self._go(-1))
        self.btn_next.clicked.connect(lambda: self._go(1))
        self.btn_close.clicked.connect(self.accept)
        nav.addWidget(self.btn_prev)
        nav.addWidget(self.btn_next)
        nav.addStretch(1)
        nav.addWidget(self.btn_close)
        layout.addLayout(nav)
        self._render()

    def _go(self, delta: int) -> None:
        self._idx = max(0, min(len(self._steps) - 1, self._idx + delta))
        self._render()

    def _render(self) -> None:
        if not self._steps:
            return
        step_title, step_desc = self._steps[self._idx]
        self.lbl_step.setText(tr("tour_step_fmt", self._lang, idx=self._idx + 1, total=len(self._steps), title=step_title))
        self.lbl_body.setText(step_desc)
        self.lbl_counter.setText("  ".join("●" if i == self._idx else "○" for i in range(len(self._steps))))
        self.btn_prev.setEnabled(self._idx > 0)
        self.btn_next.setEnabled(self._idx < len(self._steps) - 1)


def fit_window_to_screen(window: QMainWindow, preferred_w: int = 1500, preferred_h: int = 920) -> None:
    """Size window cleanly within the active screen's available geometry (MacBook & Windows DPI safe)."""
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        window.resize(preferred_w, preferred_h)
        return
    avail = screen.availableGeometry()
    w = min(preferred_w, max(960, int(avail.width() * 0.94)))
    h = min(preferred_h, max(620, int(avail.height() * 0.92)))
    window.resize(w, h)


def excel_column_label(index: int) -> str:
    """Convert 0-based column index to Excel letter (0 -> A, 25 -> Z, 26 -> AA)."""
    if index < 0:
        return "?"
    chars: list[str] = []
    n = index + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


class TableZoomFilter(QObject):
    """Support macOS trackpad pinch and Ctrl/Cmd+Wheel font zoom on summary/fail tables."""

    def __init__(self, targets: dict[QObject, QTableWidget], parent=None):
        super().__init__(parent)
        self._targets = targets

    def eventFilter(self, watched, event):
        table = self._targets.get(watched)
        if table is None:
            return super().eventFilter(watched, event)
        if event.type() == QEvent.Type.NativeGesture and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            val = float(event.value())
            if val:
                factor = max(0.5, min(2.0, 1.0 + val))
                self._zoom_table(table, factor)
                return True
        zoom_mods = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        if event.type() == QEvent.Type.Wheel and (event.modifiers() & zoom_mods):
            steps = event.angleDelta().y() / 120.0
            if steps:
                self._zoom_table(table, 1.12 ** steps)
                return True
        return super().eventFilter(watched, event)

    @staticmethod
    def _zoom_table(table: QTableWidget, factor: float):
        font = table.font()
        size = font.pointSizeF() or 10.0
        font.setPointSizeF(max(7.0, min(24.0, size * factor)))
        table.setFont(font)
        table.horizontalHeader().setFont(font)
        table.verticalHeader().setFont(font)
        table.resizeRowsToContents()


class MultiSheetDialog(QDialog):
    def __init__(self, sheets: list[str], lang: str = DEFAULT_LANGUAGE, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("dlg_select_sheets_title", lang))
        self.resize(420, 340)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("dlg_select_sheets_hint", lang)))
        self.items = QListWidget()
        self.items.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.items.addItems(sheets)
        for i in range(self.items.count()):
            self.items.item(i).setSelected(i == 0)
        layout.addWidget(self.items)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected(self) -> list[str]:
        return [i.text() for i in self.items.selectedItems()]


class InsightHeaderDialog(QDialog):
    """Friendly header-row chooser showing an expanded scrollable preview of worksheet rows & columns."""

    def __init__(
        self,
        preview_rows: list[list[str]],
        suggested_row: int,
        lang: str = DEFAULT_LANGUAGE,
        parent=None,
        load_more_cb=None,
    ):
        super().__init__(parent)
        self._lang = lang
        self.setWindowTitle(tr("dlg_insight_header_title", lang))
        self.resize(980, 580)
        self._load_more_cb = load_more_cb
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("dlg_insight_header_prompt", lang)))

        row_bar = QHBoxLayout()
        self.spin = QSpinBox()
        self.spin.setRange(1, 1_000_000)
        self.spin.setValue(max(1, int(suggested_row)))
        row_bar.addWidget(self.spin)

        if load_more_cb is not None:
            row_bar.addSpacing(12)
            row_bar.addWidget(QLabel(tr("dlg_preview_rows_lbl", lang)))
            self.rows_combo = QComboBox()
            for cnt in (50, 100, 200):
                self.rows_combo.addItem(str(cnt), cnt)
            self.rows_combo.currentIndexChanged.connect(self._on_row_limit_changed)
            row_bar.addWidget(self.rows_combo)

        row_bar.addStretch(1)
        layout.addLayout(row_bar)

        self.preview = QTableWidget()
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.preview.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.preview.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._populate_preview(preview_rows, suggested_row)
        self.preview.cellClicked.connect(lambda r, _c: self.spin.setValue(r + 1))
        self.spin.valueChanged.connect(self._on_spin_changed)
        layout.addWidget(self.preview, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _populate_preview(self, preview_rows: list[list[str]], select_row: int) -> None:
        max_cols = max((len(r) for r in preview_rows), default=0)
        self.preview.setRowCount(len(preview_rows))
        self.preview.setColumnCount(max_cols)
        row_lbl = tr("hdr_row_prefix", self._lang)
        col_lbl = tr("hdr_col_prefix", self._lang)
        self.preview.setVerticalHeaderLabels([f"{row_lbl} {i + 1}" for i in range(len(preview_rows))])
        self.preview.setHorizontalHeaderLabels([f"{col_lbl} {excel_column_label(c)}" for c in range(max_cols)])
        for r_idx, row_vals in enumerate(preview_rows):
            for c_idx, val in enumerate(row_vals):
                self.preview.setItem(r_idx, c_idx, QTableWidgetItem(val))
        self.preview.resizeColumnsToContents()
        for c_idx in range(max_cols):
            if self.preview.columnWidth(c_idx) > 220:
                self.preview.setColumnWidth(c_idx, 220)
        if 1 <= select_row <= len(preview_rows):
            self.preview.selectRow(select_row - 1)

    def _on_spin_changed(self, val: int) -> None:
        if 1 <= val <= self.preview.rowCount():
            self.preview.blockSignals(True)
            self.preview.selectRow(val - 1)
            self.preview.blockSignals(False)

    def _on_row_limit_changed(self) -> None:
        if self._load_more_cb is None:
            return
        cnt = int(self.rows_combo.currentData() or 50)
        rows = self._load_more_cb(cnt)
        self._populate_preview(rows, int(self.spin.value()))

    def header_row(self) -> int:
        return int(self.spin.value())


class ExportOptionsDialog(QDialog):
    def __init__(self, has_fail: bool, lang: str = DEFAULT_LANGUAGE, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("dlg_export_opts_title", lang))
        layout = QVBoxLayout(self)
        self.options: dict[str, QCheckBox] = {}
        for key, label_key, checked in [
            ("charts", "opt_charts", True),
            ("summary", "opt_summary", True),
            ("stats", "opt_stats", True),
            ("failures", "opt_failures", has_fail),
            ("data", "opt_data", True),
        ]:
            cb = QCheckBox(tr(label_key, lang))
            cb.setChecked(checked)
            self.options[key] = cb
            layout.addWidget(cb)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected(self) -> dict[str, bool]:
        return {k: v.isChecked() for k, v in self.options.items()}


def filter_vendor_breakdown_fields(
    all_columns: list[str],
    mapping_added_cols: set[str],
    bm_added_cols: set[str],
    search_query: str = "",
) -> list[str]:
    """Return eligible Vendor/Breakdown fields:
    - Original columns from measurement file (always available)
    - Columns from Mapping List: ONLY those containing 'vendor' (case-insensitive)
    - Columns from Build Matrix: ALL columns
    Filtered optionally by `search_query`.
    """
    q = search_query.strip().casefold()
    eligible: list[str] = []
    for col in all_columns:
        if col in mapping_added_cols and col not in bm_added_cols:
            if "vendor" not in col.casefold():
                continue
        if q and q not in col.casefold():
            continue
        eligible.append(col)
    return eligible


def apply_combo_filter(combo: QComboBox, filter_text: str) -> None:
    """Filter a QComboBox's stored `_all_items` case-insensitively while preserving selection."""
    all_items: list[str] = list(combo.property("_all_items") or [])
    cur = combo.currentText()
    needle = filter_text.strip().casefold()
    filtered = [item for item in all_items if needle in item.casefold()] if needle else all_items
    if cur and cur in all_items and cur not in filtered:
        filtered = [cur] + filtered
    combo.blockSignals(True)
    combo.clear()
    combo.addItem("")
    combo.addItems(filtered)
    if cur and cur in filtered:
        combo.setCurrentText(cur)
    combo.blockSignals(False)


def populate_filterable_combo(
    combo: QComboBox,
    names: list[str],
    selected: str = "",
    filter_edit: QLineEdit | None = None,
) -> None:
    """Populate a filterable QComboBox and re-apply any active filter query."""
    clean_names = [str(n) for n in names]
    combo.setProperty("_all_items", clean_names)
    combo.blockSignals(True)
    combo.clear()
    combo.addItem("")
    combo.addItems(clean_names)
    if selected and selected in clean_names:
        combo.setCurrentText(selected)
    combo.blockSignals(False)
    if filter_edit is not None and filter_edit.text().strip():
        apply_combo_filter(combo, filter_edit.text())


def make_filterable_combo(placeholder: str = "Filter...") -> tuple[QWidget, QLineEdit, QComboBox]:
    """Create a non-squishing (QLineEdit + QComboBox) wrapper suitable for QFormLayout."""
    wrap = QWidget()
    wrap.setMinimumHeight(64)
    wrap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    v = QVBoxLayout(wrap)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(4)

    flt = QLineEdit()
    flt.setPlaceholderText(placeholder)
    flt.setClearButtonEnabled(True)
    flt.setMinimumHeight(28)
    flt.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    combo = QComboBox()
    combo.setMinimumHeight(30)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(8)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.setProperty("_all_items", [])

    flt.textChanged.connect(lambda text, cb=combo: apply_combo_filter(cb, text))
    v.addWidget(flt)
    v.addWidget(combo)
    return wrap, flt, combo


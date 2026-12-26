"""Regression tests for JMP Graph Builder pixel-perfect layout, fixed-font scaling & multi-group Overlay."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace

from matplotlib.collections import LineCollection, PatchCollection
from matplotlib.colors import to_hex
import numpy as np
import pandas as pd
import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QMouseEvent
from PySide6.QtWidgets import QMenu

from jmp_graph_builder import (
    JMP_COLUMN_MIME,
    JMP_OV_BLUE,
    JMP_OV_RED,
    JMP_ZONE_SOURCE_MIME,
    JMPGraphBuilderWindow,
)
from jmp_models import JMPDataTableModel


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_overlay_df(n_cats: int = 78, n_units: int = 24) -> pd.DataFrame:
    rng = np.random.default_rng(123)
    labels = [f"P{i + 1:03d}" for i in range(n_cats)]
    rows = []
    for grp in ("GroupA", "GroupB"):
        for ov in ("Series1", "Series2"):
            shift = 0.01 if ov == "Series1" else -0.025
            for u in range(n_units):
                for xi, lbl in enumerate(labels):
                    val = shift + 0.03 * np.sin(xi / 6.0) + rng.normal(0.0, 0.032)
                    if u == 0 and xi % 7 == 0:
                        val += 0.14 if ov == "Series1" else -0.15
                    rows.append(
                        {
                            "Label": lbl,
                            "Data": float(val),
                            "FacetCol": grp,
                            "OverlayCol": ov,
                        }
                    )
    return pd.DataFrame(rows)


def test_fixed_sidebars_constant_fonts_and_dynamic_x_stride(qapp):
    df = _make_overlay_df(n_cats=78, n_units=16)
    model = JMPDataTableModel(df=df, name="ScaleTest")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "FacetCol",
            "Overlay": "OverlayCol",
        })
        gb.set_active_elements(["Box Plot", "Line"])
        gb.show()

        gb.resize(943, 611)
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        left_sm = gb.left_panel.width()
        right_sm = gb._right_rail.width()
        ax_sm = gb._rendered_axes[0, 0]
        vis_sm = [i for i, t in enumerate(ax_sm.get_xticklabels()) if t.get_visible() and t.get_text().strip()]
        stride_sm = vis_sm[1] - vis_sm[0]
        x_fs_sm = ax_sm.get_xticklabels()[vis_sm[0]].get_fontsize()
        y_fs_sm = ax_sm.get_yticklabels()[0].get_fontsize()
        n_ticks_sm = len(ax_sm.get_xticks())
        y_texts = [t.get_text() for t in ax_sm.get_yticklabels() if t.get_visible() and t.get_text().strip()]

        gb.resize(1380, 815)
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        left_lg = gb.left_panel.width()
        right_lg = gb._right_rail.width()
        ax_lg = gb._rendered_axes[0, 0]
        vis_lg = [i for i, t in enumerate(ax_lg.get_xticklabels()) if t.get_visible() and t.get_text().strip()]
        stride_lg = vis_lg[1] - vis_lg[0]
        x_fs_lg = ax_lg.get_xticklabels()[vis_lg[0]].get_fontsize()
        y_fs_lg = ax_lg.get_yticklabels()[0].get_fontsize()

        # Fixed sidebar widths & constant native font sizes across resize
        assert left_sm == left_lg
        assert right_sm == right_lg
        assert abs(x_fs_sm - x_fs_lg) < 1e-3
        assert abs(y_fs_sm - y_fs_lg) < 1e-3

        # Dynamic X-axis stride loosens when window expands (e.g. 3 -> 2)
        assert stride_sm > stride_lg
        assert stride_lg <= 2
        assert n_ticks_sm == 78
        assert len(ax_lg.get_xticks()) == 78

        # Clean Y-axis "0" formatting (never "0.0") & 4 minor ticks per major interval
        assert "0" in y_texts
        assert "0.0" not in y_texts
        assert len(ax_lg.yaxis.get_minorticklocs()) > len(ax_lg.yaxis.get_majorticklocs())
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_multi_group_overlay_hollow_dodged_boxes_colors_and_legend(qapp):
    df = _make_overlay_df(n_cats=24, n_units=18)
    model = JMPDataTableModel(df=df, name="OverlayTest")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1280, 760)
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "FacetCol",
            "Overlay": "OverlayCol",
        })
        gb.set_active_elements(["Box Plot", "Line"])
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        # Legend lists both box & line entries in sorted order with JMP Blue & Red
        assert gb._last_legend_entries == [
            ("Series1", JMP_OV_BLUE, "box"),
            ("Series2", JMP_OV_RED, "box"),
            ("Series1", JMP_OV_BLUE, "line"),
            ("Series2", JMP_OV_RED, "line"),
        ]
        assert gb.legend_panel.isVisibleTo(gb)
        assert gb.legend_layout.count() == 5  # title + 4 rows

        ax = gb._rendered_axes[0, 0]
        # Facets sorted alphabetically: GroupA left, GroupB right
        pcs = [c for c in ax.collections if isinstance(c, PatchCollection)]
        assert len(pcs) == 2
        ecs = {to_hex(pc.get_edgecolor()[0]).casefold() for pc in pcs}
        assert ecs == {JMP_OV_BLUE.casefold(), JMP_OV_RED.casefold()}
        # Hollow white-filled boxes (alpha == 1.0, facecolor == #ffffff)
        for pc in pcs:
            assert to_hex(pc.get_facecolor()[0]).casefold() == "#ffffff"
            assert pc.get_alpha() == pytest.approx(1.0)
        # Dodged horizontally left/right
        x0 = pcs[0].get_paths()[0].get_extents().x0
        x1 = pcs[1].get_paths()[0].get_extents().x0
        assert abs(x1 - x0) > 0.20

        # Capless whiskers (2 segments per box, not 4)
        lcs = [c for c in ax.collections if isinstance(c, LineCollection)]
        assert sum(1 for c in lcs if len(c.get_segments()) == 2 * 24) == 2

        # Property card controls present for both Box Plot & Line
        for attr in (
            "cb_box_jitter",
            "chk_box_outliers",
            "cb_box_type",
            "cb_box_style",
            "chk_box_5num",
            "sp_box_width_prop",
            "chk_line_row_order",
            "cb_line_connection",
            "cb_line_summary_stat",
            "chk_line_stack",
            "cb_line_fill",
            "cb_line_err_interval",
            "cb_interval_style",
            "cb_line_missing_factors",
            "cb_line_missing_values",
        ):
            assert hasattr(gb, attr)
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def _make_drag_drop_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Label": ["P01", "P01", "P02", "P02", "P03", "P03", "P04", "P04"],
            "AltLabel": ["A1", "A1", "A2", "A2", "A3", "A3", "A4", "A4"],
            "Data": [0.10, 0.14, 0.12, 0.16, 0.08, 0.11, 0.15, 0.19],
            "AltMetric": [1.0, 1.4, 1.2, 1.6, 0.8, 1.1, 1.5, 1.9],
            "FacetCol": ["GroupA", "GroupB", "GroupA", "GroupB", "GroupA", "GroupB", "GroupA", "GroupB"],
            "AltFacet": ["Line1", "Line2", "Line1", "Line2", "Line1", "Line2", "Line1", "Line2"],
            "BatchCol": ["B1", "B1", "B2", "B2", "B1", "B1", "B2", "B2"],
            "OverlayCol": ["Series1", "Series2", "Series1", "Series2", "Series1", "Series2", "Series1", "Series2"],
        }
    )


def _send_canvas_drop(canvas, pos: QPoint, col_name: str, src_zone: str = "") -> tuple[str | None, bool]:
    """Deliver real Qt dragEnter -> dragMove -> drop events to canvas and return (hovered_zone, accepted)."""
    mime = QMimeData()
    mime.setData(JMP_COLUMN_MIME, col_name.encode("utf-8"))
    mime.setText(col_name)
    if src_zone:
        mime.setData(JMP_ZONE_SOURCE_MIME, src_zone.encode("utf-8"))

    enter_ev = QDragEnterEvent(QPointF(pos), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    canvas.dragEnterEvent(enter_ev)
    move_ev = QDragMoveEvent(QPointF(pos), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    canvas.dragMoveEvent(move_ev)
    hovered = canvas._drop_hover_zone
    if hovered is not None:
        # Exercise paintEvent with active blue drop-zone highlight overlay
        canvas.repaint()
    drop_ev = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    canvas.dropEvent(drop_ev)
    return hovered, drop_ev.isAccepted()


def test_step_by_step_drop_zone_visibility_and_done_mode(qapp):
    model = JMPDataTableModel(df=_make_drag_drop_df(), name="DropZoneVisibility")
    gb = JMPGraphBuilderWindow(model)
    all_zones = ("X", "Y", "Group X", "Group Y", "Wrap", "Overlay", "Color", "Size", "Interval", "Map Shape", "Freq", "Page")
    try:
        gb.resize(1220, 740)
        gb.show()
        qapp.processEvents()

        # Blank state: all 12 drop zones are visible
        for zn in all_zones:
            assert gb._zone_widgets[zn].isVisibleTo(gb), f"{zn} should be visible when blank"
        assert gb._group_y_holder.isVisibleTo(gb)
        assert not gb._bottom_x_stretch.isVisibleTo(gb)

        # Step 1: Dragging Label into X hides ONLY X; Y, Group X, Group Y, Wrap & all others stay visible
        gb._on_zone_dropped("X", "Label", "")
        qapp.processEvents()
        assert not gb._zone_widgets["X"].isVisibleTo(gb)
        assert gb._bottom_x_stretch.isVisibleTo(gb)
        for zn in ("Y", "Group X", "Group Y", "Wrap", "Overlay", "Color", "Size", "Interval", "Map Shape", "Freq", "Page"):
            assert gb._zone_widgets[zn].isVisibleTo(gb), f"{zn} must remain visible after assigning X"
        assert gb._group_y_holder.isVisibleTo(gb)

        # Step 2: Dragging Data into Y hides X & Y, keeping Group X, Group Y, Wrap visible
        gb._on_zone_dropped("Y", "Data", "")
        qapp.processEvents()
        assert not gb._zone_widgets["X"].isVisibleTo(gb)
        assert not gb._zone_widgets["Y"].isVisibleTo(gb)
        for zn in ("Group X", "Group Y", "Wrap", "Overlay", "Color", "Size", "Interval", "Map Shape", "Freq", "Page"):
            assert gb._zone_widgets[zn].isVisibleTo(gb), f"{zn} must remain visible after assigning X & Y"

        # Step 3: Dragging FacetCol into Group X hides Group X & Wrap (compact JMP layout), keeping Group Y & Overlay visible
        gb._on_zone_dropped("Group X", "FacetCol", "")
        qapp.processEvents()
        for zn in ("X", "Y", "Group X", "Wrap"):
            assert not gb._zone_widgets[zn].isVisibleTo(gb), f"{zn} placeholder should collapse once populated"
        for zn in ("Group Y", "Overlay", "Color", "Size", "Interval", "Map Shape", "Freq", "Page"):
            assert gb._zone_widgets[zn].isVisibleTo(gb), f"{zn} must remain visible"

        # Step 4: Overlay & Group Y
        gb._on_zone_dropped("Overlay", "OverlayCol", "")
        gb._on_zone_dropped("Group Y", "BatchCol", "")
        qapp.processEvents()
        assert gb._zone_widgets["Overlay"].isVisibleTo(gb)
        assert not gb._zone_widgets["Group Y"].isVisibleTo(gb)
        assert not gb._group_y_holder.isVisibleTo(gb)

        # Removing Group X restores Group X & Wrap drop zones immediately
        gb._on_zone_removed("Group X")
        qapp.processEvents()
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert gb._zone_widgets["Wrap"].isVisibleTo(gb)

        # Done mode hides empty zones & disables canvas drop; exiting Done restores unassigned zones
        gb.set_done_mode(True)
        qapp.processEvents()
        assert not gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert not gb._zone_widgets["Color"].isVisibleTo(gb)
        assert gb._zone_widgets["Overlay"].isVisibleTo(gb)
        assert not gb._bottom_strip.isVisibleTo(gb)
        assert gb.canvas._drop_enabled is False
        assert gb._zone_widgets["Overlay"].acceptDrops() is False

        # In Done mode, visible drop zones reject drops and ignore drag-out / right-click
        mime_done = QMimeData()
        mime_done.setData(JMP_COLUMN_MIME, b"BatchCol")
        ev_done = QDragEnterEvent(QPointF(10, 10), Qt.DropAction.CopyAction, mime_done, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        gb._zone_widgets["Overlay"].dragEnterEvent(ev_done)
        assert not ev_done.isAccepted()
        assert gb.get_zones()["Overlay"] == "OverlayCol"

        gb.set_done_mode(False)
        qapp.processEvents()
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert gb._zone_widgets["Color"].isVisibleTo(gb)
        assert gb.canvas._drop_enabled is True
        assert gb._zone_widgets["Overlay"].acceptDrops() is True

        # Assigned Wrap stays visible even when Group X is also assigned (never stranded invisibly)
        gb._on_zone_dropped("Wrap", "BatchCol", "")
        gb._on_zone_dropped("Group X", "FacetCol", "")
        qapp.processEvents()
        assert not gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert gb._zone_widgets["Wrap"].isVisibleTo(gb)

        # Start Over restores all 12 drop zones and aligns Group Y spacers to blank canvas
        gb.start_over()
        qapp.processEvents()
        for zn in all_zones:
            assert gb._zone_widgets[zn].isVisibleTo(gb)
        assert gb._gy_top_spacer.height() <= 14
        gb._on_zone_dropped("Group X", "FacetCol", "")
        qapp.processEvents()
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
        gb._on_zone_dropped("X", "Label", "")
        qapp.processEvents()
        assert not gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert not gb._zone_widgets["Wrap"].isVisibleTo(gb)
        assert gb._zone_widgets["Y"].isVisibleTo(gb)
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_drop_zone_edge_cases_invalid_text_and_all_null_group(qapp):
    df = _make_drag_drop_df()
    df["AllNullCol"] = np.nan
    model = JMPDataTableModel(df=df, name="DropEdgeCases")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1220, 740)
        gb.set_zones({"X": "Label", "Y": "Data", "Overlay": "OverlayCol"})
        gb.show()
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        # Dropping arbitrary non-column plain text onto canvas edge or drop zone MUST NOT wipe existing assignment
        bad_mime = QMimeData()
        bad_mime.setText("EXTERNAL_NON_COLUMN_TEXT")
        ev_enter = QDragEnterEvent(QPointF(10, gb.canvas.height() // 2), Qt.DropAction.CopyAction, bad_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        gb.canvas.dragEnterEvent(ev_enter)
        ev_drop = QDropEvent(QPointF(10, gb.canvas.height() // 2), Qt.DropAction.CopyAction, bad_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        gb.canvas.dropEvent(ev_drop)
        assert not ev_enter.isAccepted()
        assert not ev_drop.isAccepted()
        assert gb.get_zones()["Y"] == "Data"

        ov_enter = QDragEnterEvent(QPointF(10, 10), Qt.DropAction.CopyAction, bad_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        gb._zone_widgets["Overlay"].dragEnterEvent(ov_enter)
        ov_drop = QDropEvent(QPointF(10, 10), Qt.DropAction.CopyAction, bad_mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        gb._zone_widgets["Overlay"].dropEvent(ov_drop)
        assert not ov_enter.isAccepted()
        assert not ov_drop.isAccepted()
        assert gb.get_zones()["Overlay"] == "OverlayCol"

        # Assigning an all-null column to Group X keeps Group X widget visible since no canvas header renders
        gb._on_zone_dropped("Group X", "AllNullCol", "")
        qapp.processEvents()
        assert gb.get_zones()["Group X"] == "AllNullCol"
        assert gb._outer_gx_patch is None
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_canvas_edge_drag_drop_replacement_and_right_click_removal(qapp, monkeypatch):
    model = JMPDataTableModel(df=_make_drag_drop_df(), name="CanvasEdgeDrop")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1240, 740)
        gb.set_zones({"X": "Label", "Y": "Data", "Group X": "FacetCol", "Overlay": "OverlayCol"})
        gb.show()
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        cw = gb.canvas.width()
        ch = gb.canvas.height()
        assert cw >= 320 and ch >= 220

        # Center drag does NOT highlight and drop is ignored (zero mutation)
        center_zone, center_accepted = _send_canvas_drop(gb.canvas, QPoint(cw // 2, ch // 2), "AltFacet")
        assert center_zone is None
        assert center_accepted is False
        assert gb.get_zones()["Group X"] == "FacetCol"

        # Top edge -> replaces Group X
        top_zone, top_accepted = _send_canvas_drop(gb.canvas, QPoint(cw // 2, 10), "AltFacet")
        assert top_zone == "Group X"
        assert top_accepted is True
        assert gb.get_zones()["Group X"] == "AltFacet"
        assert gb.canvas._drop_hover_zone is None

        # Left edge -> replaces Y
        left_zone, left_accepted = _send_canvas_drop(gb.canvas, QPoint(12, ch // 2), "AltMetric")
        assert left_zone == "Y"
        assert left_accepted is True
        assert gb.get_zones()["Y"] == "AltMetric"

        # Bottom edge -> replaces X
        bot_zone, bot_accepted = _send_canvas_drop(gb.canvas, QPoint(cw // 2, ch - 10), "AltLabel")
        assert bot_zone == "X"
        assert bot_accepted is True
        assert gb.get_zones()["X"] == "AltLabel"

        # Right edge -> assigns Group Y
        right_zone, right_accepted = _send_canvas_drop(gb.canvas, QPoint(cw - 10, ch // 2), "BatchCol")
        assert right_zone == "Group Y"
        assert right_accepted is True
        assert gb.get_zones()["Group Y"] == "BatchCol"
        assert not gb._zone_widgets["Group Y"].isVisibleTo(gb)

        # Moving from Overlay drop zone onto top canvas edge transfers column cleanly
        mv_zone, mv_accepted = _send_canvas_drop(gb.canvas, QPoint(cw // 2, 10), "OverlayCol", src_zone="Overlay")
        assert mv_zone == "Group X"
        assert mv_accepted is True
        assert gb.get_zones()["Group X"] == "OverlayCol"
        assert gb.get_zones()["Overlay"] is None

        # Drag leave clears active overlay cleanly
        mime = QMimeData()
        mime.setData(JMP_COLUMN_MIME, b"Label")
        gb.canvas.dragEnterEvent(QDragEnterEvent(QPointF(10, ch // 2), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        assert gb.canvas._drop_hover_zone == "Y"
        gb.canvas.dragLeaveEvent(QDragLeaveEvent())
        assert gb.canvas._drop_hover_zone is None

        # Right-click Group X outer header -> Remove restores Group X & Wrap drop zones
        import jmp_graph_builder as jgb

        class _AutoFirstMenu(QMenu):
            def exec(self, *args, **kwargs):  # noqa: A003
                acts = self.actions()
                return acts[0] if acts else None

        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        monkeypatch.setattr(jgb, "QMenu", _AutoFirstMenu)

        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        ax_br = gb._rendered_axes[-1, -1].get_window_extent()

        gx_ev = SimpleNamespace(x=0.5 * (ax_tl.x0 + ax_tr.x1), y=ax_tl.y1 + 10.0, button=3, dblclick=False, inaxes=None)
        assert gb._hit_group_header(gx_ev) == "Group X"
        gb._on_canvas_click(gx_ev)
        qapp.processEvents()
        assert gb.get_zones()["Group X"] is None
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert gb._zone_widgets["Wrap"].isVisibleTo(gb)

        # Right-click Group Y outer header -> Remove restores Group Y drop zone
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        ax_br = gb._rendered_axes[-1, -1].get_window_extent()
        gy_ev = SimpleNamespace(x=ax_tr.x1 + 10.0, y=0.5 * (ax_br.y0 + ax_tr.y1), button=3, dblclick=False, inaxes=None)
        assert gb._hit_group_header(gy_ev) == "Group Y"
        gb._on_canvas_click(gy_ev)
        qapp.processEvents()
        assert gb.get_zones()["Group Y"] is None
        assert gb._zone_widgets["Group Y"].isVisibleTo(gb)

        # Right-click X axis -> Remove restores X drop zone
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_bl = gb._rendered_axes[-1, 0].get_window_extent()
        x_ev = SimpleNamespace(x=0.5 * (ax_bl.x0 + ax_bl.x1), y=max(18.0, ax_bl.y0 - 12.0), button=3, dblclick=False, inaxes=None)
        gb._on_canvas_click(x_ev)
        qapp.processEvents()
        assert gb.get_zones()["X"] is None
        assert gb._zone_widgets["X"].isVisibleTo(gb)

        # Right-click Y axis -> Remove restores Y drop zone
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        y_ev = SimpleNamespace(x=max(20.0, ax_tl.x0 - 12.0), y=0.5 * (ax_tl.y0 + ax_tl.y1), button=3, dblclick=False, inaxes=None)
        gb._on_canvas_click(y_ev)
        qapp.processEvents()
        assert gb.get_zones()["Y"] is None
        assert gb._zone_widgets["Y"].isVisibleTo(gb)
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def _mouse_event(ev_type: QEvent.Type, pos: QPoint, button: Qt.MouseButton, buttons: Qt.MouseButton) -> QMouseEvent:
    pt = QPointF(pos)
    return QMouseEvent(ev_type, pt, pt, button, buttons, Qt.KeyboardModifier.NoModifier)


def _deliver_zone_drop(widget, pos: QPoint, mime: QMimeData, action: Qt.DropAction = Qt.DropAction.MoveAction) -> Qt.DropAction:
    """Deliver dragEnter -> dragMove -> drop to a widget and return resulting Qt.DropAction."""
    enter_ev = QDragEnterEvent(QPointF(pos), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dragEnterEvent(enter_ev)
    if not enter_ev.isAccepted():
        return Qt.DropAction.IgnoreAction
    move_ev = QDragMoveEvent(QPointF(pos), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dragMoveEvent(move_ev)
    if not move_ev.isAccepted():
        return Qt.DropAction.IgnoreAction
    drop_ev = QDropEvent(QPointF(pos), action, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    widget.dropEvent(drop_ev)
    return drop_ev.dropAction() if drop_ev.isAccepted() else Qt.DropAction.IgnoreAction


def test_drop_zone_widget_drag_out_delete_and_move(qapp, monkeypatch):
    import jmp_graph_builder as jgb

    model = JMPDataTableModel(df=_make_drag_drop_df(), name="ZoneWidgetDragOut")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1240, 740)
        gb.set_zones({"X": "Label", "Y": "Data", "Overlay": "OverlayCol", "Color": "BatchCol"})
        gb.show()
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        recorded: list[dict] = []
        drop_plan: dict = {"mode": "empty", "target": None, "pos": QPoint(10, 10)}

        class _FakeDrag:
            def __init__(self, source):
                self._source = source
                self._mime: QMimeData | None = None
                self._pixmap = None
                self._hotspot = None
                self._target = None

            def setMimeData(self, mime):  # noqa: N802
                self._mime = mime

            def setPixmap(self, pm):  # noqa: N802
                self._pixmap = pm

            def setHotSpot(self, pt):  # noqa: N802
                self._hotspot = pt

            def target(self):
                return self._target

            def exec(self, supported_actions=Qt.DropAction.MoveAction):  # noqa: A003
                rec = {
                    "source": self._source,
                    "mime": self._mime,
                    "pixmap": self._pixmap,
                    "supported": supported_actions,
                }
                recorded.append(rec)
                mode = drop_plan["mode"]
                if mode == "empty":
                    return Qt.DropAction.IgnoreAction
                if mode == "widget":
                    tgt = drop_plan["target"]
                    res = _deliver_zone_drop(tgt, drop_plan["pos"], self._mime, Qt.DropAction.MoveAction)
                    if res != Qt.DropAction.IgnoreAction:
                        self._target = tgt
                    return res
                if mode == "hijacked_other":
                    self._target = drop_plan["target"]
                    return Qt.DropAction.CopyAction
                return Qt.DropAction.IgnoreAction

        monkeypatch.setattr(jgb, "QDrag", _FakeDrag)

        ov_w = gb._zone_widgets["Overlay"]
        col_w = gb._zone_widgets["Color"]
        assert ov_w.cursor().shape() == Qt.CursorShape.OpenHandCursor

        # Short click + release without dragging does NOT start a drag or remove variable
        ov_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(12, 12), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        ov_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(14, 13), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        ov_w.mouseReleaseEvent(_mouse_event(QEvent.Type.MouseButtonRelease, QPoint(14, 13), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))
        assert len(recorded) == 0
        assert gb.get_zones()["Overlay"] == "OverlayCol"

        # 1. Drag Overlay into neutral center of canvas -> IgnoreAction -> Overlay deleted!
        cw, ch = gb.canvas.width(), gb.canvas.height()
        drop_plan.update({"mode": "widget", "target": gb.canvas, "pos": QPoint(cw // 2, ch // 2)})
        ov_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(12, 12), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        ov_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 12), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert len(recorded) == 1
        mime0 = recorded[-1]["mime"]
        assert bytes(mime0.data(JMP_COLUMN_MIME)).decode("utf-8") == "OverlayCol"
        assert bytes(mime0.data(JMP_ZONE_SOURCE_MIME)).decode("utf-8") == "Overlay"
        # Drag-out omits text/plain so QLineEdit and external macOS apps cannot hijack drops
        assert not mime0.hasText()
        assert recorded[-1]["pixmap"] is not None and not recorded[-1]["pixmap"].isNull()
        assert gb.get_zones()["Overlay"] is None
        assert ov_w.cursor().shape() == Qt.CursorShape.ArrowCursor

        # 2. Drag Color onto Overlay drop zone -> moved cleanly (Color cleared, Overlay populated)
        drop_plan.update({"mode": "widget", "target": ov_w, "pos": QPoint(15, 15)})
        col_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        col_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert gb.get_zones()["Color"] is None
        assert gb.get_zones()["Overlay"] == "BatchCol"

        # 3. Drop Overlay back onto itself -> kept unchanged
        drop_plan.update({"mode": "widget", "target": ov_w, "pos": QPoint(15, 15)})
        ov_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        ov_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert gb.get_zones()["Overlay"] == "BatchCol"

        # 4. Even if an unexpected non-JMP widget (e.g. col_search) hijacked CopyAction, Overlay is still deleted
        drop_plan.update({"mode": "hijacked_other", "target": gb.col_search, "pos": QPoint(5, 5)})
        ov_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        ov_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert gb.get_zones()["Overlay"] is None

        # 5. Dragging out into empty space outside window -> deleted; Done mode blocks drag-out
        gb._on_zone_dropped("Overlay", "OverlayCol", "")
        qapp.processEvents()
        gb.set_done_mode(True)
        qapp.processEvents()
        n_before = len(recorded)
        drop_plan.update({"mode": "empty", "target": None})
        ov_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        ov_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(26, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        assert len(recorded) == n_before
        assert gb.get_zones()["Overlay"] == "OverlayCol"
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_canvas_rendered_zones_drag_out_delete_move_and_preserves_axis_interactions(qapp, monkeypatch):
    import jmp_graph_builder as jgb

    model = JMPDataTableModel(df=_make_drag_drop_df(), name="CanvasDragOut")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1240, 740)
        gb.set_zones({"X": "Label", "Y": "Data", "Group X": "FacetCol", "Group Y": "BatchCol"})
        gb.show()
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        recorded: list[dict] = []
        drop_plan: dict = {"mode": "empty", "target": None, "pos": QPoint(10, 10)}

        class _FakeDrag:
            def __init__(self, source):
                self._source = source
                self._mime: QMimeData | None = None
                self._pixmap = None
                self._target = None

            def setMimeData(self, mime):  # noqa: N802
                self._mime = mime

            def setPixmap(self, pm):  # noqa: N802
                self._pixmap = pm

            def setHotSpot(self, _pt):  # noqa: N802
                pass

            def target(self):
                return self._target

            def exec(self, supported_actions=Qt.DropAction.MoveAction):  # noqa: A003
                recorded.append({
                    "source": self._source,
                    "mime": self._mime,
                    "pixmap": self._pixmap,
                    "supported": supported_actions,
                })
                if drop_plan["mode"] == "empty":
                    return Qt.DropAction.IgnoreAction
                if drop_plan["mode"] == "widget":
                    tgt = drop_plan["target"]
                    res = _deliver_zone_drop(tgt, drop_plan["pos"], self._mime, Qt.DropAction.MoveAction)
                    if res != Qt.DropAction.IgnoreAction:
                        self._target = tgt
                    return res
                return Qt.DropAction.IgnoreAction

        monkeypatch.setattr(jgb, "QDrag", _FakeDrag)

        def _canvas_pt(mx: float, my: float) -> QPoint:
            dpr = max(1.0, float(getattr(gb.canvas, "device_pixel_ratio", 1.0)))
            ch_log = float(gb.canvas.get_width_height()[1])
            return QPoint(int(round(mx / dpr)), int(round(ch_log - (my / dpr))))

        def _drag_from(pt: QPoint, dx: int = 0, dy: int = 16) -> None:
            gb.canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
            gb.canvas.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(pt.x() + dx, pt.y() + dy), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
            qapp.processEvents()

        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        ax_bl = gb._rendered_axes[-1, 0].get_window_extent()
        ax_br = gb._rendered_axes[-1, -1].get_window_extent()
        cw, ch = gb.canvas.width(), gb.canvas.height()

        gx_pt = _canvas_pt(0.5 * (ax_tl.x0 + ax_tr.x1), ax_tl.y1 + 14.0)
        gy_pt = _canvas_pt(ax_tr.x1 + 14.0, 0.5 * (ax_br.y0 + ax_tr.y1))
        x_lbl_pt = _canvas_pt(0.5 * (ax_bl.x0 + ax_br.x1), 10.0)
        y_lbl_pt = _canvas_pt(12.0, 0.5 * (ax_bl.y0 + ax_tl.y1))
        y_tick_pt = _canvas_pt(ax_tl.x0 - 8.0, 0.5 * (ax_tl.y0 + ax_tl.y1))
        x_tick_pt = _canvas_pt(0.5 * (ax_bl.x0 + ax_bl.x1), ax_bl.y0 - 8.0)

        # Hover feedback: hovering Group X highlights it and sets OpenHandCursor; leaveEvent clears it
        gb.canvas.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, gx_pt, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton))
        assert gb.canvas._drag_hover_zone == "Group X"
        assert gb.canvas._drag_hover_rect is not None
        assert gb.canvas.cursor().shape() == Qt.CursorShape.OpenHandCursor
        gb.canvas.repaint()
        gb.canvas.leaveEvent(QEvent(QEvent.Type.Leave))
        assert gb.canvas._drag_hover_zone is None

        # 1. Non-regression: double-click X/Y title still invokes rename, double-click Y tick opens Axis Settings
        calls: list[str] = []
        monkeypatch.setattr(gb, "_prompt_rename_xlabel", lambda: calls.append("rename_x"))
        monkeypatch.setattr(gb, "_prompt_rename_ylabel", lambda: calls.append("rename_y"))
        monkeypatch.setattr(gb, "open_y_axis_settings", lambda: calls.append("y_settings"))

        gb.canvas.mouseDoubleClickEvent(_mouse_event(QEvent.Type.MouseButtonDblClick, x_lbl_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        gb.canvas.mouseDoubleClickEvent(_mouse_event(QEvent.Type.MouseButtonDblClick, y_lbl_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        gb.canvas.mouseDoubleClickEvent(_mouse_event(QEvent.Type.MouseButtonDblClick, y_tick_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        assert calls == ["rename_x", "rename_y", "y_settings"]
        assert len(recorded) == 0

        # 2. Non-regression: single-click + drag on Y tick strip & X tick strip pans/zooms axis (NO QDrag!)
        y0_before, y1_before = gb._rendered_axes[0, 0].get_ylim()
        gb.canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, y_tick_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        assert gb._axis_drag is not None and gb._axis_drag["axis"] == "y"
        gb.canvas.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(y_tick_pt.x(), y_tick_pt.y() - 25), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        gb.canvas.mouseReleaseEvent(_mouse_event(QEvent.Type.MouseButtonRelease, QPoint(y_tick_pt.x(), y_tick_pt.y() - 25), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))
        assert gb._axis_drag is None
        assert len(recorded) == 0
        assert gb._rendered_axes[0, 0].get_ylim() != pytest.approx((y0_before, y1_before))

        gb.canvas.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, x_tick_pt, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        assert gb._axis_drag is not None and gb._axis_drag["axis"] == "x"
        gb.canvas.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(x_tick_pt.x() + 20, x_tick_pt.y()), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        gb.canvas.mouseReleaseEvent(_mouse_event(QEvent.Type.MouseButtonRelease, QPoint(x_tick_pt.x() + 20, x_tick_pt.y()), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton))
        assert gb._axis_drag is None
        assert len(recorded) == 0

        # 3. Done mode blocks canvas drag-out completely
        gb.set_done_mode(True)
        qapp.processEvents()
        drop_plan.update({"mode": "empty", "target": None})
        _drag_from(gx_pt, dy=20)
        assert len(recorded) == 0
        assert gb.get_zones()["Group X"] == "FacetCol"
        gb.set_done_mode(False)
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        # 4. Self-re-drop on Group X top strip keeps Group X; pulling slightly into plot interior (y=55) deletes it!
        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        gx_pt = _canvas_pt(0.5 * (ax_tl.x0 + ax_tr.x1), ax_tl.y1 + 14.0)
        drop_plan.update({"mode": "widget", "target": gb.canvas, "pos": QPoint(cw // 2, 14)})
        _drag_from(gx_pt, dy=14)
        assert gb.get_zones()["Group X"] == "FacetCol"

        drop_plan.update({"mode": "widget", "target": gb.canvas, "pos": QPoint(cw // 2, 58)})
        _drag_from(gx_pt, dy=20)
        assert gb.get_zones()["Group X"] is None
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert gb._zone_widgets["Wrap"].isVisibleTo(gb)
        assert not recorded[-1]["mime"].hasText()
        assert recorded[-1]["pixmap"] is not None and not recorded[-1]["pixmap"].isNull()

        # 5. Drag Group Y out into empty space -> deletes Group Y and restores Group Y bar
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        ax_br = gb._rendered_axes[-1, -1].get_window_extent()
        gy_pt = _canvas_pt(ax_tr.x1 + 14.0, 0.5 * (ax_br.y0 + ax_tr.y1))
        drop_plan.update({"mode": "empty", "target": None})
        _drag_from(gy_pt, dx=-20, dy=0)
        assert gb.get_zones()["Group Y"] is None
        assert gb._zone_widgets["Group Y"].isVisibleTo(gb)

        # 6. Drag X ("Label") from canvas onto Overlay drop zone -> moves cleanly to Overlay & restores X bar
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_bl = gb._rendered_axes[-1, 0].get_window_extent()
        ax_br = gb._rendered_axes[-1, -1].get_window_extent()
        x_lbl_pt = _canvas_pt(0.5 * (ax_bl.x0 + ax_br.x1), 10.0)
        drop_plan.update({"mode": "widget", "target": gb._zone_widgets["Overlay"], "pos": QPoint(15, 15)})
        _drag_from(x_lbl_pt, dx=0, dy=-20)
        assert gb.get_zones()["X"] is None
        assert gb.get_zones()["Overlay"] == "Label"
        assert gb._zone_widgets["X"].isVisibleTo(gb)

        # 7. Drag Y ("Data") out into center of canvas -> deletes Y and restores Y bar
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_bl = gb._rendered_axes[-1, 0].get_window_extent()
        y_lbl_pt = _canvas_pt(12.0, 0.5 * (ax_bl.y0 + ax_tl.y1))
        cw, ch = gb.canvas.width(), gb.canvas.height()
        drop_plan.update({"mode": "widget", "target": gb.canvas, "pos": QPoint(cw // 2, ch // 2)})
        _drag_from(y_lbl_pt, dx=20, dy=0)
        assert gb.get_zones()["Y"] is None
        assert gb._zone_widgets["Y"].isVisibleTo(gb)

        # 8. Drag Group X onto right edge of canvas -> moves Group X to Group Y!
        gb.set_zones({"X": "Label", "Y": "Data", "Group X": "FacetCol"})
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        cw, ch = gb.canvas.width(), gb.canvas.height()
        gx_pt = _canvas_pt(0.5 * (ax_tl.x0 + ax_tr.x1), ax_tl.y1 + 14.0)
        drop_plan.update({"mode": "widget", "target": gb.canvas, "pos": QPoint(cw - 10, ch // 2)})
        _drag_from(gx_pt, dx=0, dy=20)
        assert gb.get_zones()["Group X"] is None
        assert gb.get_zones()["Group Y"] == "FacetCol"
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)
        assert not gb._zone_widgets["Group Y"].isVisibleTo(gb)
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_drag_out_regressions_heatmap_colorbar_stale_hover_hidpi_and_extra_zones(qapp, monkeypatch):
    import jmp_graph_builder as jgb

    df = _make_drag_drop_df()
    df["BigMetric"] = [1000.0, 2500.0, 4000.0, 5500.0, 7000.0, 8200.0, 9100.0, 9999.0]
    model = JMPDataTableModel(df=df, name="DragOutRegressions")
    gb = JMPGraphBuilderWindow(model)
    try:
        gb.resize(1240, 740)
        gb.show()
        qapp.processEvents()

        # 1. HiDPI Retina drag pill renders at 2x physical pixels with logical-pixel center hotspot
        pm_1x = jgb._make_drag_pill_pixmap("X: Label", dpr=1.0)
        pm_2x = jgb._make_drag_pill_pixmap("X: Label", dpr=2.0)
        assert pm_2x.devicePixelRatio() == pytest.approx(2.0)
        assert pm_2x.width() == pm_1x.width() * 2
        assert pm_2x.height() == pm_1x.height() * 2
        hs_1x = jgb._drag_pill_hotspot(pm_1x)
        hs_2x = jgb._drag_pill_hotspot(pm_2x)
        assert abs(hs_2x.x() - hs_1x.x()) <= 1
        assert abs(hs_2x.y() - hs_1x.y()) <= 1

        # 2. Heatmap colorbar on the right edge MUST NEVER be misidentified as Y axis
        gb.set_active_elements(["Heatmap"])
        gb.set_zones({"X": "Label", "Y": "FacetCol", "Color": "Data", "Group Y": "BatchCol"})
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        assert gb._has_colorbar is True
        grid_set = set(gb._rendered_axes.ravel().tolist())
        cbar_axes = [a for a in gb.figure.axes if a not in grid_set]
        assert len(cbar_axes) == 1
        cax = cbar_axes[0]
        cbar_lbl_bb = gb._text_window_extent_safe(cax.yaxis.label)
        assert cbar_lbl_bb is not None
        ch = gb.canvas.height()
        cbar_pt = QPoint(int(round(0.5 * (cbar_lbl_bb.x0 + cbar_lbl_bb.x1))), int(round(ch - 0.5 * (cbar_lbl_bb.y0 + cbar_lbl_bb.y1))))
        assert gb._resolve_canvas_drag_source(cbar_pt) is None
        cbar_ev = SimpleNamespace(x=0.5 * (cbar_lbl_bb.x0 + cbar_lbl_bb.x1), y=0.5 * (cbar_lbl_bb.y0 + cbar_lbl_bb.y1))
        assert gb._hit_axis_strip(cbar_ev) is None

        # Real left Y label & Group Y header STILL resolve cleanly on the same Heatmap
        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        ax_br = gb._rendered_axes[-1, -1].get_window_extent()
        y_hit = gb._resolve_canvas_drag_source(QPoint(10, int(round(ch - 0.5 * (ax_tl.y0 + ax_tl.y1)))))
        gy_hit = gb._resolve_canvas_drag_source(QPoint(int(round(ax_tr.x1 + 14.0)), int(round(ch - 0.5 * (ax_br.y0 + ax_tr.y1)))))
        assert y_hit is not None and y_hit[0] == "Y"
        assert gy_hit is not None and gy_hit[0] == "Group Y"

        # 3. Wide Y ticks (1000..9999): Y drag hover rect stays clearly visible (>= 16px wide)
        gb.set_active_elements(["Box Plot", "Line"])
        gb.start_over()
        gb.set_zones({"X": "Label", "Y": "BigMetric"})
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax0 = gb._rendered_axes[0, 0].get_window_extent()
        ch = gb.canvas.height()
        big_y_hit = gb._resolve_canvas_drag_source(QPoint(8, int(round(ch - 0.5 * (ax0.y0 + ax0.y1)))))
        assert big_y_hit is not None and big_y_hit[0] == "Y"
        assert big_y_hit[3].width() >= 16

        # 4. Stale hover overlay & tooltip clear immediately when zone is removed / rendered
        gb.set_zones({"X": "Label", "Y": "Data", "Group X": "FacetCol"})
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()
        ax_tl = gb._rendered_axes[0, 0].get_window_extent()
        ax_tr = gb._rendered_axes[0, -1].get_window_extent()
        ch = gb.canvas.height()
        gx_pt = QPoint(int(round(0.5 * (ax_tl.x0 + ax_tr.x1))), int(round(ch - (ax_tl.y1 + 14.0))))
        gb.canvas.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, gx_pt, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton))
        assert gb.canvas._drag_hover_zone == "Group X"
        assert gb.canvas.toolTip() != ""
        assert gb.canvas.cursor().shape() == Qt.CursorShape.OpenHandCursor

        # Removing Group X via right-click/zone removal clears ghost hover outline, tooltip, and cursor
        gb._on_zone_removed("Group X")
        qapp.processEvents()
        assert gb.canvas._drag_hover_zone is None
        assert gb.canvas._drag_hover_rect is None
        assert gb.canvas.toolTip() == ""
        assert gb.canvas.cursor().shape() == Qt.CursorShape.ArrowCursor

        # 5. Drag-out-to-delete & drag-to-move on extra _DropZoneWidgets (Size, Interval, Map Shape, Freq, Wrap, Page)
        #    plus moving blank-canvas Group X widget -> X widget (target hides inside dropEvent)
        drop_plan: dict = {"mode": "empty", "target": None, "pos": QPoint(10, 10)}

        class _FakeDrag:
            def __init__(self, source):
                self._mime = None
                self._target = None

            def setMimeData(self, mime):  # noqa: N802
                self._mime = mime

            def setPixmap(self, _pm):  # noqa: N802
                pass

            def setHotSpot(self, _pt):  # noqa: N802
                pass

            def target(self):
                return self._target

            def exec(self, _actions=Qt.DropAction.MoveAction):  # noqa: A003
                if drop_plan["mode"] == "widget":
                    tgt = drop_plan["target"]
                    res = _deliver_zone_drop(tgt, drop_plan["pos"], self._mime, Qt.DropAction.MoveAction)
                    if res != Qt.DropAction.IgnoreAction:
                        self._target = tgt
                    return res
                return Qt.DropAction.IgnoreAction

        monkeypatch.setattr(jgb, "QDrag", _FakeDrag)

        gb.start_over()
        gb._on_zone_dropped("Size", "Data", "")
        gb._on_zone_dropped("Wrap", "FacetCol", "")
        gb._on_zone_dropped("Group X", "BatchCol", "")
        qapp.processEvents()
        assert gb._extra_zones["Size"] == "Data"
        assert gb.get_zones()["Wrap"] == "FacetCol"
        assert gb.get_zones()["Group X"] == "BatchCol"
        assert gb._zone_widgets["Group X"].isVisibleTo(gb)

        # Drag Size out into empty space -> removed from _extra_zones
        drop_plan.update({"mode": "empty", "target": None})
        sz_w = gb._zone_widgets["Size"]
        sz_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        sz_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert gb._extra_zones["Size"] is None

        # Drag Wrap onto Page -> moved cleanly
        drop_plan.update({"mode": "widget", "target": gb._zone_widgets["Page"], "pos": QPoint(12, 12)})
        wr_w = gb._zone_widgets["Wrap"]
        wr_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        wr_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert gb.get_zones()["Wrap"] is None
        assert gb.get_zones()["Page"] == "FacetCol"

        # Drag visible Group X widget onto X widget (X widget hides synchronously inside dropEvent)
        drop_plan.update({"mode": "widget", "target": gb._zone_widgets["X"], "pos": QPoint(12, 12)})
        gx_w = gb._zone_widgets["Group X"]
        gx_w.mousePressEvent(_mouse_event(QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton))
        gx_w.mouseMoveEvent(_mouse_event(QEvent.Type.MouseMove, QPoint(24, 10), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton))
        qapp.processEvents()
        assert gb.get_zones()["Group X"] is None
        assert gb.get_zones()["X"] == "BatchCol"
        assert not gb._zone_widgets["X"].isVisibleTo(gb)
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_resizable_left_columns_panel_full_names_and_dynamic_chart_scale(qapp):
    import time

    long_col = "Station_A_Chamber_Temperature_Calibration_Delta_Offset_Channel_04"
    df = _make_overlay_df(n_cats=78, n_units=10)
    df.insert(0, "ID", np.arange(len(df)))
    df[long_col] = np.linspace(0.0, 1.0, len(df))

    model = JMPDataTableModel(df=df, name="ResizableLeftPanelTest")
    gb = JMPGraphBuilderWindow(model)

    def _wait_auto_redraw(timeout_s: float = 0.6) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            qapp.processEvents()
            if not gb._resize_timer.isActive():
                break
            time.sleep(0.01)
        qapp.processEvents()
        gb.canvas.draw()
        qapp.processEvents()

    try:
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "FacetCol",
            "Overlay": "OverlayCol",
        })
        gb.set_active_elements(["Box Plot", "Line"])
        gb.show()
        gb.resize(1260, 760)
        qapp.processEvents()
        gb.render_graph()
        gb.canvas.draw()
        qapp.processEvents()

        # 1. Default initial width is ~238px even with a 65-character column name
        assert 230 <= gb.left_panel.width() <= 246
        assert gb.col_list.textElideMode() == Qt.TextElideMode.ElideNone
        assert gb.col_list.uniformItemSizes() is False
        long_items = [gb.col_list.item(i) for i in range(gb.col_list.count()) if gb.col_list.item(i).text() == long_col]
        assert len(long_items) == 1
        assert long_items[0].toolTip() == long_col
        # At default 238px width, horizontal scroll exposes the full long column name
        assert gb.col_list.horizontalScrollBar().maximum() > 0

        def _measure_plot():
            ax0 = gb._rendered_axes[0, 0]
            vis = [i for i, t in enumerate(ax0.get_xticklabels()) if t.get_visible() and t.get_text().strip()]
            stride = vis[1] - vis[0]
            x_fs = ax0.get_xticklabels()[vis[0]].get_fontsize()
            ax_w_px = float(ax0.get_window_extent().width)
            return gb.canvas.width(), float(gb.figure.get_figwidth()), ax_w_px, stride, x_fs

        cw_def, figw_def, axw_def, stride_def, xfs_def = _measure_plot()

        # Spy on render_graph to prove automatic redraw fires without manual render_graph() calls
        orig_render = gb.render_graph
        auto_render_calls = 0

        def _counting_render() -> None:
            nonlocal auto_render_calls
            auto_render_calls += 1
            orig_render()

        gb.render_graph = _counting_render  # type: ignore[method-assign]

        # 2. Widen left panel via main_splitter (without resizing outer window!) so full long column name fits without scroll
        gb.main_splitter.setSizes([0, 600, 1260 - 605])
        qapp.processEvents()
        assert gb.left_panel.width() >= 580
        assert gb.canvas.width() < cw_def - 300
        # Do NOT call render_graph() manually — verify automatic resize redraw updates chart geometry & X stride
        _wait_auto_redraw()
        assert auto_render_calls >= 1
        assert gb._last_rendered_canvas_size == (gb.canvas.width(), gb.canvas.height())

        cw_wide, figw_wide, axw_wide, stride_wide, xfs_wide = _measure_plot()
        assert gb.col_list.horizontalScrollBar().maximum() == 0
        assert gb.col_list.viewport().width() >= gb.col_list.sizeHintForColumn(0)
        assert cw_wide < cw_def - 300
        assert figw_wide < figw_def - 2.5
        assert axw_wide < axw_def - 120.0
        assert stride_wide > stride_def
        assert abs(xfs_wide - xfs_def) < 1e-3

        # 3. Real mouse drag on main_splitter handle narrows left panel and automatically expands chart & loosens X stride
        calls_before_drag = auto_render_calls
        handle = gb.main_splitter.handle(2)
        assert handle is not None and handle.isVisibleTo(gb)
        center_pt = QPoint(handle.width() // 2, handle.height() // 2)
        g_start = handle.mapToGlobal(center_pt)
        g_end = QPoint(g_start.x() - 420, g_start.y())
        handle.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(center_pt), QPointF(g_start), Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        handle.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(center_pt.x() - 420, center_pt.y()), QPointF(g_end), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        handle.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, QPointF(center_pt.x() - 420, center_pt.y()), QPointF(g_end), Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        qapp.processEvents()
        _wait_auto_redraw()
        assert auto_render_calls > calls_before_drag
        assert gb._last_rendered_canvas_size == (gb.canvas.width(), gb.canvas.height())

        cw_narrow, figw_narrow, axw_narrow, stride_narrow, xfs_narrow = _measure_plot()
        assert 150 <= gb.left_panel.width() < 210
        assert cw_narrow > cw_def + 30
        assert figw_narrow > figw_def + 0.3
        assert axw_narrow > axw_def + 15.0
        assert stride_narrow <= stride_def < stride_wide
        assert abs(xfs_narrow - xfs_def) < 1e-3

        # 4. Non-collapsible protection: attempting to crush left panel or canvas to 0px enforces safe minimums
        gb.main_splitter.setSizes([0, 0, 1260])
        qapp.processEvents()
        assert gb.left_panel.width() >= 150
        gb.main_splitter.setSizes([0, 1260, 0])
        qapp.processEvents()
        assert gb.canvas.width() >= 320

        # 5. User-chosen left width persists across outer window resize AND Done mode toggle
        gb.main_splitter.setSizes([0, 420, 1260 - 425])
        qapp.processEvents()
        chosen_w = gb.left_panel.width()
        assert 410 <= chosen_w <= 430

        gb.resize(1420, 780)
        qapp.processEvents()
        assert gb.left_panel.width() == chosen_w

        gb.set_done_mode(True)
        qapp.processEvents()
        assert not gb.left_panel.isVisibleTo(gb)
        gb.set_done_mode(False)
        qapp.processEvents()
        assert gb.left_panel.isVisibleTo(gb)
        assert abs(gb.left_panel.width() - chosen_w) <= 2

        # 6. Vertical left_splitter allows expanding col_list well past old 185px cap and shrinking back cleanly
        gb.left_splitter.setSizes([380, 260])
        qapp.processEvents()
        assert gb.col_list.height() >= 300
        gb.left_splitter.setSizes([140, 500])
        qapp.processEvents()
        assert 88 <= gb.col_list.height() <= 140
        assert gb._props_scroll.height() >= 300

        # 7. Dark / Light theme toggle succeeds without breaking splitter or rendering
        gb._apply_gb_theme("dark")
        qapp.processEvents()
        gb._apply_gb_theme("light")
        qapp.processEvents()
    finally:
        gb._suppress_close_prompt = True
        gb.close()


def test_resizable_left_panel_local_filter_continuous_drag_and_narrow_facets(qapp):
    import time

    vn_long_col = "Nhiệt_độ_buồng_đo_hiệu_chuẩn_cảm_biến_kênh_số_04_trung_bình_toàn_phần"
    df = _make_overlay_df(n_cats=54, n_units=8)
    df["FacetY"] = np.where(np.arange(len(df)) % 2 == 0, "RowA", "RowB")
    df[vn_long_col] = np.linspace(0.0, 1.0, len(df))

    model = JMPDataTableModel(df=df, name="ResizableEdgeCases")
    gb = JMPGraphBuilderWindow(model)

    def _pump(ms: float = 90.0) -> None:
        deadline = time.monotonic() + ms / 1000.0
        while time.monotonic() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        qapp.processEvents()

    try:
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "FacetCol",
            "Overlay": "OverlayCol",
        })
        gb.set_active_elements(["Box Plot", "Line"])
        gb.show()
        gb.resize(1260, 760)
        _pump(80)

        # 1. Local Data Filter opens on-screen with real splitter width (never collapsed at size 0)
        gb._on_toggle_local_filter(True)
        _pump(80)
        fp = gb._local_filter_panel
        assert fp is not None and fp.isVisibleTo(gb)
        assert gb.main_splitter.sizes()[0] >= 230
        assert fp.geometry().x() == 0 and fp.geometry().y() == 0 and fp.geometry().width() >= 230
        gb._on_toggle_local_filter(False)
        _pump(80)
        assert gb.main_splitter.sizes()[0] == 0

        # 2. Narrow window (950px) + wide left panel (475px) + Local Data Filter ON/OFF preserves user's left width
        gb.resize(950, 700)
        _pump(80)
        gb.main_splitter.setSizes([0, 475, 950 - 480])
        _pump(80)
        assert gb.left_panel.width() >= 460
        gb._on_toggle_local_filter(True)
        _pump(80)
        assert gb.width() == 950
        assert gb.main_splitter.sizes()[0] >= 230
        assert gb.left_panel.width() >= 150
        assert gb.canvas.width() >= 320
        gb._on_toggle_local_filter(False)
        _pump(80)
        assert gb.left_panel.width() >= 460

        # 3. Done mode preserves open Local Data Filter and clamps cleanly on shrunk window
        gb.resize(1260, 760)
        _pump(80)
        gb.main_splitter.setSizes([0, 380, 1260 - 385])
        _pump(80)
        gb._on_toggle_local_filter(True)
        _pump(80)
        gb.set_done_mode(True)
        _pump(80)
        assert gb.main_splitter.sizes()[0] >= 230
        assert fp.geometry().y() == 0
        gb.set_done_mode(False)
        _pump(80)
        assert gb.main_splitter.sizes()[0] >= 230
        assert abs(gb.left_panel.width() - 380) <= 2
        gb._on_toggle_local_filter(False)
        _pump(80)

        gb.main_splitter.setSizes([0, 620, 1260 - 625])
        _pump(80)
        gb.set_done_mode(True)
        _pump(80)
        gb.resize(750, 650)
        _pump(80)
        w_shrunk = gb.width()
        gb.set_done_mode(False)
        _pump(80)
        assert gb.width() == w_shrunk
        assert gb.canvas.width() >= 320
        assert gb._last_rendered_canvas_size == (gb.canvas.width(), gb.canvas.height())

        # 4. Continuous splitter drag triggers throttled live redraws DURING drag (no debounce starvation)
        gb.resize(1260, 760)
        _pump(80)
        gb.main_splitter.setSizes([0, 238, 1260 - 243])
        _pump(90)
        live_widths: list[int] = []
        orig_render = gb.render_graph

        def _track_render() -> None:
            orig_render()
            live_widths.append(gb.canvas.width())

        gb.render_graph = _track_render  # type: ignore[method-assign]
        try:
            for step in range(1, 14):
                lw = 238 + step * 20
                gb.main_splitter.setSizes([0, lw, 1260 - lw - 5])
                qapp.processEvents()
                time.sleep(0.020)
            renders_during = len(live_widths)
            _pump(90)
        finally:
            gb.render_graph = orig_render  # type: ignore[method-assign]
        assert renders_during >= 2
        assert gb._last_rendered_canvas_size == (gb.canvas.width(), gb.canvas.height())

        # 5. Narrow canvas with Group X + Group Y + Heatmap keeps crisp 18px headers and non-overlapping colorbar
        gb.set_zones({
            "X": "Label",
            "Y": "Data",
            "Group X": "FacetCol",
            "Group Y": "FacetY",
        })
        gb.set_active_elements(["Heatmap"])
        gb.main_splitter.setSizes([0, 680, 1260 - 685])
        _pump(100)
        gb.canvas.draw()
        qapp.processEvents()
        p0 = gb._rendered_axes[0, 0].get_position()
        p1 = gb._rendered_axes[0, -1].get_position()
        gx_rect, _ = gb._inner_gx_strips[0]
        gx_gap_px = abs(gb._outer_gx_patch.get_y() - (p0.y1 + gx_rect.get_height() * p0.height)) * gb.canvas.height()
        gy_rect, _ = gb._inner_gy_strips[0]
        inner_gy_px = gy_rect.get_width() * p1.width * gb.canvas.width()
        outer_gy_px = gb._outer_gy_patch.get_width() * gb.canvas.width()
        gy_gap_px = abs(gb._outer_gy_patch.get_x() - (p1.x1 + gy_rect.get_width() * p1.width)) * gb.canvas.width()
        cax = [a for a in gb.figure.axes if a not in gb._rendered_axes.ravel()][0]
        cax_pos = cax.get_position()
        assert gx_gap_px < 0.5
        assert inner_gy_px >= 16.0
        assert outer_gy_px >= 16.0
        assert gy_gap_px < 0.5
        assert cax_pos.x0 > gb._outer_gy_patch.get_x() + gb._outer_gy_patch.get_width()
        assert cax_pos.x1 < 0.96

        # 6. Unicode/Vietnamese long column name displays in full and filter collapses horizontal scrollbar cleanly
        gb.main_splitter.setSizes([0, 238, 1260 - 243])
        _pump(60)
        assert gb.col_list.horizontalScrollBar().maximum() > 0
        gb.col_search.setText("Label")
        _pump(40)
        assert gb.col_list.horizontalScrollBar().maximum() == 0
        gb.col_search.setText("")
        _pump(40)
        assert gb.col_list.horizontalScrollBar().maximum() > 0
        need_w = gb.col_list.sizeHintForColumn(0) + 40
        gb.main_splitter.setSizes([0, need_w, max(400, 1260 - need_w - 5)])
        _pump(60)
        assert gb.col_list.horizontalScrollBar().maximum() == 0
    finally:
        gb._suppress_close_prompt = True
        gb.close()

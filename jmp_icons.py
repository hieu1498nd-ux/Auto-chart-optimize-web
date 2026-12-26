"""Vector QPainter icons for JMP-style column types, toolbar tools, and Graph Builder elements."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)


def make_column_icon(col_type: str, size: int = 13) -> QIcon:
    """Return a JMP column-type icon: blue triangle for Numeric, red bars for Character."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 13.0
    p.scale(s, s)

    if col_type == "Numeric":
        grad = QLinearGradient(2.0, 2.0, 11.0, 11.0)
        grad.setColorAt(0.0, QColor("#5b9bd5"))
        grad.setColorAt(1.0, QColor("#1e5aa8"))
        p.setBrush(grad)
        p.setPen(QPen(QColor("#16437e"), 0.9))
        poly = QPolygonF([QPointF(11.0, 2.0), QPointF(11.0, 11.0), QPointF(2.0, 11.0)])
        p.drawPolygon(poly)
    else:
        p.setBrush(QColor("#c53030"))
        p.setPen(QPen(QColor("#8e1e1e"), 0.6))
        p.drawRect(QRectF(1.5, 7.5, 2.6, 3.8))
        p.drawRect(QRectF(5.2, 4.8, 2.6, 6.5))
        p.drawRect(QRectF(8.9, 2.0, 2.6, 9.3))

    p.end()
    return QIcon(pm)


def make_red_triangle_icon(size: int = 12) -> QIcon:
    """Return a crisp JMP red-triangle disclosure icon."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 12.0
    p.scale(s, s)
    p.setBrush(QColor("#c8372d"))
    p.setPen(QPen(QColor("#8f221b"), 0.5))
    p.drawPolygon(QPolygonF([QPointF(2.2, 3.0), QPointF(9.8, 3.0), QPointF(6.0, 9.2)]))
    p.end()
    return QIcon(pm)


def make_search_icon(size: int = 13) -> QIcon:
    """Return a crisp macOS-style magnifying glass search icon for column filter boxes."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 13.0
    p.scale(s, s)
    p.setPen(QPen(QColor("#5f6368"), 1.3))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(2.0, 2.0, 6.2, 6.2))
    p.drawLine(QPointF(7.3, 7.3), QPointF(10.8, 10.8))
    p.end()
    return QIcon(pm)


def ensure_combobox_chevron_path() -> str:
    """Generate and cache a crisp white downward chevron PNG for macOS-style QComboBox drop-down pills."""
    import tempfile
    from pathlib import Path

    out = Path(tempfile.gettempdir()) / "jmp_gb_chevron_white.png"
    if not out.exists() or out.stat().st_size == 0:
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#ffffff"), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(4.0, 6.0), QPointF(8.0, 10.2))
        p.drawLine(QPointF(8.0, 10.2), QPointF(12.0, 6.0))
        p.end()
        pm.save(str(out), "PNG")
    return out.as_posix()


def ensure_checkbox_check_path() -> str:
    """Generate and cache a crisp white checkmark PNG for macOS-style checked QCheckBoxes."""
    import tempfile
    from pathlib import Path

    out = Path(tempfile.gettempdir()) / "jmp_gb_check_white.png"
    if not out.exists() or out.stat().st_size == 0:
        pm = QPixmap(16, 16)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor("#ffffff"), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawLine(QPointF(3.5, 8.5), QPointF(6.8, 11.8))
        p.drawLine(QPointF(6.8, 11.8), QPointF(12.6, 4.4))
        p.end()
        pm.save(str(out), "PNG")
    return out.as_posix()


def make_toolbar_icon(tool_name: str, size: int = 20) -> QIcon:
    """Return one of the 12 crisp JMP top-right toolbar icons drawn with QPainter."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 20.0, size / 20.0)

    dark = QColor("#1f2937")
    mid = QColor("#4b5563")
    blue = QColor("#2563eb")
    light_blue = QColor("#93c5fd")
    red = QColor("#dc2626")
    orange = QColor("#ea580c")

    if tool_name == "Arrow":
        # Black pointer arrow
        p.setBrush(dark)
        p.setPen(QPen(QColor("#ffffff"), 0.8))
        poly = QPolygonF(
            [
                QPointF(5.0, 2.5),
                QPointF(5.0, 15.5),
                QPointF(8.4, 12.2),
                QPointF(11.2, 17.2),
                QPointF(13.2, 16.2),
                QPointF(10.5, 11.2),
                QPointF(14.8, 11.2),
            ]
        )
        p.drawPolygon(poly)

    elif tool_name == "Help":
        # Question mark
        p.setPen(QPen(blue, 1.5))
        p.setBrush(QColor("#eff6ff"))
        p.drawEllipse(QRectF(2.5, 2.5, 15.0, 15.0))
        f = QFont("Arial", 10, QFont.Weight.Bold)
        p.setFont(f)
        p.setPen(blue)
        p.drawText(QRectF(2.5, 2.5, 15.0, 15.0), Qt.AlignmentFlag.AlignCenter, "?")

    elif tool_name == "Selection":
        # Thick cross selection cursor (JMP style)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(dark, 1.3))
        poly = QPolygonF(
            [
                QPointF(8.0, 2.5),
                QPointF(12.0, 2.5),
                QPointF(12.0, 8.0),
                QPointF(17.5, 8.0),
                QPointF(17.5, 12.0),
                QPointF(12.0, 12.0),
                QPointF(12.0, 17.5),
                QPointF(8.0, 17.5),
                QPointF(8.0, 12.0),
                QPointF(2.5, 12.0),
                QPointF(2.5, 8.0),
                QPointF(8.0, 8.0),
            ]
        )
        p.drawPolygon(poly)

    elif tool_name == "Scroller":
        # 4-way scroller arrows
        p.setPen(QPen(dark, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(10.0, 3.0), QPointF(10.0, 17.0))
        p.drawLine(QPointF(3.0, 10.0), QPointF(17.0, 10.0))
        p.setBrush(dark)
        p.setPen(Qt.PenStyle.NoPen)
        # Up, Down, Left, Right arrowheads
        p.drawPolygon(QPolygonF([QPointF(10.0, 2.0), QPointF(7.2, 5.5), QPointF(12.8, 5.5)]))
        p.drawPolygon(QPolygonF([QPointF(10.0, 18.0), QPointF(7.2, 14.5), QPointF(12.8, 14.5)]))
        p.drawPolygon(QPolygonF([QPointF(2.0, 10.0), QPointF(5.5, 7.2), QPointF(5.5, 12.8)]))
        p.drawPolygon(QPolygonF([QPointF(18.0, 10.0), QPointF(14.5, 7.2), QPointF(14.5, 12.8)]))

    elif tool_name == "Grabber":
        # Open hand grabber
        p.setBrush(QColor("#fef3c7"))
        p.setPen(QPen(dark, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        # Palm + 4 fingers + thumb
        path = QPainterPath()
        path.moveTo(6.2, 11.0)
        path.lineTo(6.2, 5.5)
        path.quadTo(6.2, 4.3, 7.3, 4.3)
        path.quadTo(8.3, 4.3, 8.3, 5.5)
        path.lineTo(8.3, 9.2)
        path.lineTo(8.3, 4.0)
        path.quadTo(8.3, 2.8, 9.4, 2.8)
        path.quadTo(10.5, 2.8, 10.5, 4.0)
        path.lineTo(10.5, 9.0)
        path.lineTo(10.5, 4.5)
        path.quadTo(10.5, 3.3, 11.6, 3.3)
        path.quadTo(12.7, 3.3, 12.7, 4.5)
        path.lineTo(12.7, 9.3)
        path.lineTo(12.7, 6.0)
        path.quadTo(12.7, 4.9, 13.8, 4.9)
        path.quadTo(14.8, 4.9, 14.8, 6.0)
        path.lineTo(14.8, 12.8)
        path.quadTo(14.8, 16.5, 10.8, 17.2)
        path.lineTo(7.4, 17.2)
        path.quadTo(5.6, 16.8, 4.2, 13.8)
        path.lineTo(3.4, 11.6)
        path.quadTo(3.2, 10.5, 4.3, 10.2)
        path.quadTo(5.2, 10.0, 6.2, 11.8)
        p.drawPath(path)

    elif tool_name == "Brush":
        # Red-tip brush
        # Wooden handle
        p.setBrush(QColor("#d97706"))
        p.setPen(QPen(dark, 1.1))
        p.drawPolygon(QPolygonF([QPointF(14.5, 2.5), QPointF(17.5, 5.5), QPointF(10.2, 12.8), QPointF(7.2, 9.8)]))
        # Ferrule
        p.setBrush(QColor("#9ca3af"))
        p.drawPolygon(QPolygonF([QPointF(7.2, 9.8), QPointF(10.2, 12.8), QPointF(8.6, 14.4), QPointF(5.6, 11.4)]))
        # Red bristles tip
        p.setBrush(red)
        p.setPen(QPen(QColor("#991b1b"), 1.0))
        p.drawPolygon(QPolygonF([QPointF(5.6, 11.4), QPointF(8.6, 14.4), QPointF(4.8, 17.4), QPointF(2.6, 16.8), QPointF(3.5, 14.0)]))

    elif tool_name == "Lasso":
        # Lasso loop
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(dark, 1.5))
        p.drawEllipse(QRectF(3.5, 3.0, 13.0, 9.2))
        p.setBrush(dark)
        p.drawEllipse(QRectF(7.8, 11.0, 2.4, 2.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(9.0, 12.2)
        path.cubicTo(9.0, 15.5, 13.5, 15.5, 15.5, 17.5)
        p.drawPath(path)

    elif tool_name == "Magnifier":
        # Magnifying glass
        p.setBrush(QColor("#dbeafe"))
        p.setPen(QPen(dark, 1.6))
        p.drawEllipse(QRectF(3.0, 3.0, 10.2, 10.2))
        p.setPen(QPen(dark, 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(11.8, 11.8), QPointF(17.0, 17.0))
        # Subtle glare arc
        p.setPen(QPen(QColor("#ffffff"), 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(4.8, 4.8, 6.5, 6.5), 110 * 16, 60 * 16)

    elif tool_name == "Crosshair":
        # y/x crosshair
        p.setPen(QPen(mid, 1.2, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(10.0, 2.0), QPointF(10.0, 18.0))
        p.drawLine(QPointF(2.0, 10.0), QPointF(18.0, 10.0))
        p.setPen(QPen(blue, 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(5.5, 5.5, 9.0, 9.0))
        p.setBrush(red)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(8.7, 8.7, 2.6, 2.6))

    elif tool_name == "Ruler":
        # Angled blue ruler
        p.save()
        p.translate(10.0, 10.0)
        p.rotate(-38.0)
        grad = QLinearGradient(-8.0, -3.0, 8.0, 3.0)
        grad.setColorAt(0.0, QColor("#60a5fa"))
        grad.setColorAt(1.0, QColor("#2563eb"))
        p.setBrush(grad)
        p.setPen(QPen(QColor("#1e3a8a"), 1.0))
        p.drawRect(QRectF(-8.0, -3.0, 16.0, 6.0))
        p.setPen(QPen(QColor("#ffffff"), 1.0))
        for tx in (-5.5, -2.5, 0.5, 3.5, 6.0):
            h = 2.6 if tx in (-5.5, 0.5, 6.0) else 1.6
            p.drawLine(QPointF(tx, -3.0), QPointF(tx, -3.0 + h))
        p.restore()

    elif tool_name == "Show Data Table":
        # JMP table + orange arrow
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(mid, 1.1))
        p.drawRect(QRectF(2.5, 3.0, 12.5, 11.5))
        p.setBrush(light_blue)
        p.drawRect(QRectF(2.5, 3.0, 12.5, 3.2))
        p.setPen(QPen(QColor("#9ca3af"), 0.8))
        p.drawLine(QPointF(6.8, 6.2), QPointF(6.8, 14.5))
        p.drawLine(QPointF(10.8, 6.2), QPointF(10.8, 14.5))
        p.drawLine(QPointF(2.5, 9.0), QPointF(15.0, 9.0))
        p.drawLine(QPointF(2.5, 11.8), QPointF(15.0, 11.8))
        # Orange arrow pointing to table
        p.setBrush(orange)
        p.setPen(QPen(QColor("#9a3412"), 0.8))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(11.0, 14.0),
                    QPointF(15.0, 10.5),
                    QPointF(15.0, 12.6),
                    QPointF(18.5, 12.6),
                    QPointF(18.5, 15.4),
                    QPointF(15.0, 15.4),
                    QPointF(15.0, 17.5),
                ]
            )
        )

    elif tool_name == "Local Data Filter":
        # JMP grid + blue row filter funnel/highlight
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(mid, 1.1))
        p.drawRect(QRectF(2.5, 3.0, 12.0, 12.5))
        p.setBrush(QColor("#dbeafe"))
        p.setPen(QPen(blue, 0.9))
        p.drawRect(QRectF(2.5, 6.8, 12.0, 3.2))
        p.setPen(QPen(QColor("#9ca3af"), 0.8))
        p.drawLine(QPointF(6.5, 3.0), QPointF(6.5, 15.5))
        p.drawLine(QPointF(10.5, 3.0), QPointF(10.5, 15.5))
        p.drawLine(QPointF(2.5, 12.5), QPointF(14.5, 12.5))
        # Blue filter funnel on bottom-right
        p.setBrush(blue)
        p.setPen(QPen(QColor("#1e3a8a"), 0.8))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(11.0, 10.5),
                    QPointF(18.5, 10.5),
                    QPointF(15.8, 14.0),
                    QPointF(15.8, 17.8),
                    QPointF(13.7, 17.8),
                    QPointF(13.7, 14.0),
                ]
            )
        )

    elif tool_name == "Reset View":
        # Circular reset / home-view arrow
        p.setPen(QPen(blue, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(3.5, 3.5, 13.0, 13.0), 40 * 16, 285 * 16)
        p.setBrush(blue)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(16.8, 3.8), QPointF(12.4, 4.3), QPointF(15.8, 8.2)]))

    else:
        p.setPen(QPen(dark, 1.4))
        p.drawRect(QRectF(4.0, 4.0, 12.0, 12.0))

    p.end()
    return QIcon(pm)


def make_tool_cursor(tool_name: str) -> QCursor:
    """Return a crisp custom QCursor matching the active JMP toolbar tool."""
    if tool_name == "Arrow":
        return QCursor(Qt.CursorShape.ArrowCursor)

    size = 24
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    dark = QColor("#1f2937")
    white = QColor("#ffffff")
    blue = QColor("#2563eb")
    red = QColor("#dc2626")
    hot_x, hot_y = 4, 4

    if tool_name == "Help":
        # Small pointer + blue ? badge
        p.setBrush(dark)
        p.setPen(QPen(white, 0.9))
        p.drawPolygon(QPolygonF([QPointF(2.0, 2.0), QPointF(2.0, 13.0), QPointF(5.0, 10.2), QPointF(8.0, 14.0), QPointF(9.5, 13.0), QPointF(6.8, 9.2), QPointF(10.5, 9.2)]))
        p.setBrush(QColor("#eff6ff"))
        p.setPen(QPen(blue, 1.3))
        p.drawEllipse(QRectF(10.5, 10.5, 11.5, 11.5))
        p.setFont(QFont("Arial", 8, QFont.Weight.Bold))
        p.setPen(blue)
        p.drawText(QRectF(10.5, 10.5, 11.5, 11.5), Qt.AlignmentFlag.AlignCenter, "?")
        hot_x, hot_y = 2, 2

    elif tool_name == "Selection":
        # Thick JMP cross selection cursor
        p.setBrush(white)
        p.setPen(QPen(dark, 1.3))
        poly = QPolygonF(
            [
                QPointF(10.0, 3.0), QPointF(14.0, 3.0), QPointF(14.0, 10.0),
                QPointF(21.0, 10.0), QPointF(21.0, 14.0), QPointF(14.0, 14.0),
                QPointF(14.0, 21.0), QPointF(10.0, 21.0), QPointF(10.0, 14.0),
                QPointF(3.0, 14.0), QPointF(3.0, 10.0), QPointF(10.0, 10.0),
            ]
        )
        p.drawPolygon(poly)
        hot_x, hot_y = 12, 12

    elif tool_name == "Scroller":
        p.setPen(QPen(white, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(12.0, 3.5), QPointF(12.0, 20.5))
        p.drawLine(QPointF(3.5, 12.0), QPointF(20.5, 12.0))
        p.setPen(QPen(dark, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(12.0, 3.5), QPointF(12.0, 20.5))
        p.drawLine(QPointF(3.5, 12.0), QPointF(20.5, 12.0))
        p.setBrush(dark)
        p.setPen(QPen(white, 0.7))
        p.drawPolygon(QPolygonF([QPointF(12.0, 1.5), QPointF(9.0, 5.5), QPointF(15.0, 5.5)]))
        p.drawPolygon(QPolygonF([QPointF(12.0, 22.5), QPointF(9.0, 18.5), QPointF(15.0, 18.5)]))
        p.drawPolygon(QPolygonF([QPointF(1.5, 12.0), QPointF(5.5, 9.0), QPointF(5.5, 15.0)]))
        p.drawPolygon(QPolygonF([QPointF(22.5, 12.0), QPointF(18.5, 9.0), QPointF(18.5, 15.0)]))
        hot_x, hot_y = 12, 12

    elif tool_name == "Grabber":
        p.setBrush(QColor("#fef3c7"))
        p.setPen(QPen(dark, 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        path = QPainterPath()
        path.moveTo(7.5, 13.0)
        path.lineTo(7.5, 6.5)
        path.quadTo(7.5, 5.2, 8.7, 5.2)
        path.quadTo(9.9, 5.2, 9.9, 6.5)
        path.lineTo(9.9, 10.8)
        path.lineTo(9.9, 4.8)
        path.quadTo(9.9, 3.5, 11.2, 3.5)
        path.quadTo(12.4, 3.5, 12.4, 4.8)
        path.lineTo(12.4, 10.6)
        path.lineTo(12.4, 5.4)
        path.quadTo(12.4, 4.1, 13.7, 4.1)
        path.quadTo(14.9, 4.1, 14.9, 5.4)
        path.lineTo(14.9, 11.0)
        path.lineTo(14.9, 7.2)
        path.quadTo(14.9, 6.0, 16.1, 6.0)
        path.quadTo(17.3, 6.0, 17.3, 7.2)
        path.lineTo(17.3, 15.0)
        path.quadTo(17.3, 19.8, 12.8, 20.5)
        path.lineTo(8.8, 20.5)
        path.quadTo(6.6, 19.8, 5.0, 16.2)
        path.lineTo(4.0, 13.8)
        path.quadTo(3.8, 12.5, 5.0, 12.2)
        path.quadTo(6.2, 12.0, 7.5, 13.8)
        p.drawPath(path)
        hot_x, hot_y = 12, 12

    elif tool_name == "Brush":
        p.setBrush(QColor("#d97706"))
        p.setPen(QPen(dark, 1.1))
        p.drawPolygon(QPolygonF([QPointF(17.5, 2.5), QPointF(21.0, 6.0), QPointF(12.0, 15.0), QPointF(8.5, 11.5)]))
        p.setBrush(QColor("#9ca3af"))
        p.drawPolygon(QPolygonF([QPointF(8.5, 11.5), QPointF(12.0, 15.0), QPointF(10.0, 17.0), QPointF(6.5, 13.5)]))
        p.setBrush(red)
        p.setPen(QPen(QColor("#991b1b"), 1.0))
        p.drawPolygon(QPolygonF([QPointF(6.5, 13.5), QPointF(10.0, 17.0), QPointF(5.5, 20.8), QPointF(2.8, 20.2), QPointF(4.0, 16.8)]))
        hot_x, hot_y = 3, 20

    elif tool_name == "Lasso":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(white, 2.6))
        p.drawEllipse(QRectF(4.0, 3.5, 15.5, 11.0))
        p.setPen(QPen(dark, 1.5))
        p.drawEllipse(QRectF(4.0, 3.5, 15.5, 11.0))
        p.setBrush(dark)
        p.drawEllipse(QRectF(9.5, 13.2, 3.0, 3.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(11.0, 14.8)
        path.cubicTo(11.0, 18.8, 16.2, 18.8, 19.0, 21.2)
        p.drawPath(path)
        hot_x, hot_y = 11, 14

    elif tool_name == "Magnifier":
        p.setBrush(QColor(219, 234, 254, 180))
        p.setPen(QPen(dark, 1.7))
        p.drawEllipse(QRectF(3.0, 3.0, 12.2, 12.2))
        p.setPen(QPen(dark, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(13.6, 13.6), QPointF(20.5, 20.5))
        p.setPen(QPen(blue, 1.4))
        p.drawLine(QPointF(9.1, 6.4), QPointF(9.1, 11.8))
        p.drawLine(QPointF(6.4, 9.1), QPointF(11.8, 9.1))
        hot_x, hot_y = 9, 9

    elif tool_name == "Crosshair":
        p.setPen(QPen(white, 2.4))
        p.drawLine(QPointF(12.0, 2.0), QPointF(12.0, 22.0))
        p.drawLine(QPointF(2.0, 12.0), QPointF(22.0, 12.0))
        p.setPen(QPen(dark, 1.2))
        p.drawLine(QPointF(12.0, 2.0), QPointF(12.0, 22.0))
        p.drawLine(QPointF(2.0, 12.0), QPointF(22.0, 12.0))
        p.setPen(QPen(blue, 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QRectF(6.5, 6.5, 11.0, 11.0))
        p.setBrush(red)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(10.5, 10.5, 3.0, 3.0))
        hot_x, hot_y = 12, 12

    elif tool_name == "Ruler":
        p.save()
        p.translate(12.0, 12.0)
        p.rotate(-38.0)
        p.setBrush(QColor("#60a5fa"))
        p.setPen(QPen(QColor("#1e3a8a"), 1.1))
        p.drawRect(QRectF(-9.5, -3.5, 19.0, 7.0))
        p.setPen(QPen(white, 1.0))
        for tx in (-6.5, -3.0, 0.5, 4.0, 7.0):
            h = 3.0 if tx in (-6.5, 0.5, 7.0) else 1.8
            p.drawLine(QPointF(tx, -3.5), QPointF(tx, -3.5 + h))
        p.restore()
        hot_x, hot_y = 4, 18

    else:
        p.end()
        return QCursor(Qt.CursorShape.ArrowCursor)

    p.end()
    return QCursor(pm, hot_x, hot_y)


def _draw_l_axes(p: QPainter) -> None:
    """Draw clean L-frame axes in a 24x24 coordinate space."""
    p.setPen(QPen(QColor("#475569"), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
    p.drawLine(QPointF(3.5, 3.0), QPointF(3.5, 20.5))
    p.drawLine(QPointF(3.5, 20.5), QPointF(21.0, 20.5))


def _blue_gradient(x1: float, y1: float, x2: float, y2: float) -> QLinearGradient:
    grad = QLinearGradient(x1, y1, x2, y2)
    grad.setColorAt(0.0, QColor("#a5ccf9"))
    grad.setColorAt(1.0, QColor("#2c6cb8"))
    return grad


def make_element_icon(elem_name: str, size: int = 24) -> QIcon:
    """Return crisp JMP Graph Builder element icons matching JMP's native toolbar style."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)

    stroke = QColor("#15458a")
    bright_blue = QColor("#1d56a8")
    mid_blue = QColor("#5c8fd6")
    soft_blue = QColor("#9cbde8")
    frame_gray = QColor("#6e737b")

    def _sq_pt(cx: float, cy: float, s: float = 2.5, col: QColor = bright_blue) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRect(QRectF(cx - s / 2.0, cy - s / 2.0, s, s))

    if elem_name == "Points":
        _draw_l_axes(p)
        for x, y in [(6.8, 13.8), (8.6, 8.8), (11.2, 17.5), (12.0, 5.2), (14.4, 12.6), (16.4, 16.2), (18.4, 9.6), (19.0, 14.4)]:
            _sq_pt(x, y, 2.5, bright_blue)

    elif elem_name == "Smoother":
        _draw_l_axes(p)
        for x, y in [(6.4, 15.2), (8.4, 7.6), (10.5, 16.6), (12.8, 6.2), (15.0, 14.8), (17.2, 8.0), (19.0, 12.0)]:
            _sq_pt(x, y, 2.2, mid_blue)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(stroke, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.moveTo(4.2, 11.4)
        path.cubicTo(8.5, 8.6, 13.5, 14.8, 20.4, 10.6)
        p.drawPath(path)

    elif elem_name == "Line of Fit":
        _draw_l_axes(p)
        for x, y in [(6.4, 14.0), (8.6, 10.0), (10.4, 16.4), (12.4, 7.0), (14.4, 14.8), (16.6, 8.4), (18.8, 11.8)]:
            _sq_pt(x, y, 2.2, mid_blue)
        p.setPen(QPen(stroke, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(QPointF(4.2, 16.8), QPointF(20.6, 6.6))

    elif elem_name == "Ellipse":
        _draw_l_axes(p)
        for x, y in [(6.2, 9.2), (11.2, 5.2), (15.2, 8.2), (18.6, 14.2), (10.8, 17.6), (6.4, 15.8)]:
            _sq_pt(x, y, 2.1, mid_blue)
        p.save()
        p.translate(12.2, 12.0)
        p.rotate(-26.0)
        p.setBrush(QColor(115, 165, 226, 125))
        p.setPen(QPen(stroke, 1.2))
        p.drawEllipse(QRectF(-7.6, -3.7, 15.2, 7.4))
        p.restore()

    elif elem_name == "Contour":
        p.setBrush(QColor("#8cb3e6"))
        p.setPen(QPen(frame_gray, 1.1))
        p.drawRect(QRectF(3.2, 3.2, 17.6, 17.6))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#4f7cc4"))
        outer = QPainterPath()
        outer.moveTo(6.2, 13.0)
        outer.cubicTo(5.8, 7.2, 11.2, 4.4, 16.8, 4.6)
        outer.cubicTo(19.6, 7.4, 17.2, 12.8, 15.0, 16.6)
        outer.cubicTo(12.0, 19.8, 6.6, 18.6, 6.2, 13.0)
        p.drawPath(outer)
        p.setBrush(stroke)
        inner = QPainterPath()
        inner.moveTo(9.0, 12.4)
        inner.cubicTo(9.2, 9.2, 12.6, 6.2, 16.4, 6.2)
        inner.cubicTo(16.8, 8.8, 14.6, 12.2, 13.0, 15.0)
        inner.cubicTo(11.4, 16.6, 8.8, 15.2, 9.0, 12.4)
        p.drawPath(inner)

    elif elem_name == "Line":
        _draw_l_axes(p)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(stroke, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(
            QPolygonF([QPointF(4.4, 17.2), QPointF(8.6, 10.6), QPointF(12.2, 14.6), QPointF(19.8, 5.2)])
        )

    elif elem_name == "Bar":
        _draw_l_axes(p)
        p.setPen(QPen(stroke, 0.9))
        for x, h in [(5.8, 11.5), (10.6, 8.2), (15.4, 15.0)]:
            y = 20.5 - h
            p.setBrush(_blue_gradient(x, y, x, 20.5))
            p.drawRect(QRectF(x, y, 3.6, h))

    elif elem_name == "Area":
        _draw_l_axes(p)
        p.setBrush(QColor("#a8c9f0"))
        p.setPen(QPen(stroke, 1.0))
        top_poly = QPolygonF([QPointF(4.0, 20.5), QPointF(4.0, 7.2), QPointF(8.8, 11.0), QPointF(13.0, 13.2), QPointF(16.2, 8.6), QPointF(20.4, 12.8), QPointF(20.4, 20.5)])
        p.drawPolygon(top_poly)
        p.setBrush(stroke)
        bot_poly = QPolygonF([QPointF(4.0, 20.5), QPointF(4.0, 15.6), QPointF(8.8, 13.6), QPointF(13.0, 17.4), QPointF(16.2, 14.2), QPointF(20.4, 17.0), QPointF(20.4, 20.5)])
        p.drawPolygon(bot_poly)

    elif elem_name == "Box Plot":
        _draw_l_axes(p)
        for cx, top_w, box_y, box_h, med_y, bot_w in [
            (6.8, 7.4, 9.6, 6.2, 12.8, 18.8),
            (12.2, 4.4, 7.6, 8.6, 11.8, 19.2),
            (17.6, 7.8, 10.0, 4.8, 12.4, 17.6),
        ]:
            p.setPen(QPen(stroke, 1.1))
            p.drawLine(QPointF(cx, top_w), QPointF(cx, bot_w))
            p.drawLine(QPointF(cx - 1.5, top_w), QPointF(cx + 1.5, top_w))
            p.drawLine(QPointF(cx - 1.5, bot_w), QPointF(cx + 1.5, bot_w))
            p.setBrush(_blue_gradient(cx - 1.9, box_y, cx + 1.9, box_y + box_h))
            p.drawRect(QRectF(cx - 1.9, box_y, 3.8, box_h))
            p.drawLine(QPointF(cx - 1.9, med_y), QPointF(cx + 1.9, med_y))

    elif elem_name == "Histogram":
        _draw_l_axes(p)
        p.setPen(QPen(stroke, 0.85))
        for y, w in [(4.2, 7.2), (7.3, 12.0), (10.4, 16.0), (13.5, 10.2), (16.6, 6.8)]:
            p.setBrush(_blue_gradient(3.8, y, 3.8 + w, y))
            p.drawRect(QRectF(3.8, y, w, 2.9))

    elif elem_name == "Heatmap":
        shades = [
            ["#6e9fe0", "#3a72c4", "#8db4e8", "#4d82cf"],
            ["#255eb0", "#7ba6e0", "#2f67b8", "#5b8fd6"],
        ]
        p.setPen(QPen(frame_gray, 1.0))
        p.drawRect(QRectF(3.2, 3.4, 17.6, 17.2))
        p.setPen(Qt.PenStyle.NoPen)
        for r in range(2):
            for c in range(4):
                p.setBrush(QColor(shades[r][c]))
                p.drawRect(QRectF(3.6 + c * 4.2, 3.8 + r * 8.2, 4.2, 8.2))

    elif elem_name == "Pie":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2c6cb8"))
        p.drawPie(QRectF(3.0, 3.0, 18.0, 18.0), 90 * 16, 210 * 16)
        p.setBrush(QColor("#8cb3e6"))
        p.drawPie(QRectF(3.0, 3.0, 18.0, 18.0), 300 * 16, 50 * 16)
        p.setBrush(QColor("#4f7cc4"))
        p.drawPie(QRectF(3.0, 3.0, 18.0, 18.0), 350 * 16, 60 * 16)
        p.setBrush(QColor("#1a4d94"))
        p.drawPie(QRectF(3.0, 3.0, 18.0, 18.0), 50 * 16, 40 * 16)

    elif elem_name == "Treemap":
        p.setPen(QPen(QColor("#4b5563"), 1.0))
        p.setBrush(QColor("#92b8ea"))
        p.drawRect(QRectF(3.4, 3.4, 8.6, 7.6))
        p.setBrush(QColor("#2d6fc4"))
        p.drawRect(QRectF(12.0, 3.4, 8.6, 7.6))
        p.setBrush(QColor("#bfd7f5"))
        p.drawRect(QRectF(3.4, 11.0, 5.2, 7.2))
        p.setBrush(QColor("#3c7ad1"))
        p.drawRect(QRectF(3.4, 18.2, 5.2, 2.4))
        p.setBrush(QColor("#5288d4"))
        p.drawRect(QRectF(8.6, 11.0, 6.2, 9.6))
        p.setBrush(QColor("#8fb5e8"))
        p.drawRect(QRectF(14.8, 11.0, 5.8, 9.6))

    elif elem_name == "Mosaic":
        p.setPen(QPen(QColor("#4b5563"), 0.85))
        # Col 1
        p.setBrush(QColor("#3c7ad1"))
        p.drawRect(QRectF(3.4, 3.4, 5.8, 5.2))
        p.setBrush(QColor("#15458a"))
        p.drawRect(QRectF(3.4, 8.6, 5.8, 3.0))
        p.setBrush(QColor("#a8c9f2"))
        p.drawRect(QRectF(3.4, 11.6, 5.8, 9.0))
        # Col 2
        p.setBrush(QColor("#4f86d6"))
        p.drawRect(QRectF(9.2, 3.4, 5.2, 3.6))
        p.setBrush(QColor("#15458a"))
        p.drawRect(QRectF(9.2, 7.0, 5.2, 2.6))
        p.setBrush(QColor("#92b8ea"))
        p.drawRect(QRectF(9.2, 9.6, 5.2, 11.0))
        # Col 3
        p.setBrush(QColor("#3c7ad1"))
        p.drawRect(QRectF(14.4, 3.4, 6.2, 7.2))
        p.setBrush(QColor("#15458a"))
        p.drawRect(QRectF(14.4, 10.6, 6.2, 3.0))
        p.setBrush(QColor("#bfd7f5"))
        p.drawRect(QRectF(14.4, 13.6, 6.2, 7.0))

    elif elem_name == "Caption Box (Per Factor)":
        _draw_l_axes(p)
        p.setBrush(QColor("#f8fbff"))
        p.setPen(QPen(stroke, 1.3))
        p.drawRect(QRectF(8.6, 4.2, 12.2, 8.2))
        p.setPen(QPen(stroke, 1.3, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(14.7, 5.5), QPointF(14.7, 11.2))
        p.setPen(QPen(stroke, 1.2, Qt.PenStyle.SolidLine))
        p.drawLine(QPointF(10.0, 6.8), QPointF(13.2, 6.8))
        p.drawLine(QPointF(10.0, 9.8), QPointF(13.2, 9.8))
        p.drawLine(QPointF(16.2, 6.8), QPointF(19.4, 6.8))
        p.drawLine(QPointF(16.2, 9.8), QPointF(19.4, 9.8))

    elif elem_name == "Formula":
        p.setBrush(QColor("#eff6ff"))
        p.setPen(QPen(stroke, 1.2))
        p.drawRoundedRect(QRectF(3.0, 4.5, 18.0, 15.0), 2.5, 2.5)
        f = QFont("Georgia", 9, QFont.Weight.Bold)
        f.setItalic(True)
        p.setFont(f)
        p.setPen(stroke)
        p.drawText(QRectF(3.0, 4.5, 18.0, 15.0), Qt.AlignmentFlag.AlignCenter, "f(x)")

    else:
        _draw_l_axes(p)
        p.setBrush(soft_blue)
        p.setPen(QPen(stroke, 1.1))
        p.drawRect(QRectF(7.0, 7.0, 10.0, 10.0))

    p.end()
    return QIcon(pm)


def make_datatable_toolbar_icon(action_name: str, size: int = 24) -> QIcon:
    """Return a crisp 24x24 JMP Data Table toolbar icon drawn with QPainter."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)

    stroke = QColor("#1e3a5f")
    blue = QColor("#2563eb")
    slate = QColor("#475569")
    green = QColor("#16a34a")
    red = QColor("#dc2626")
    amber = QColor("#d97706")

    if action_name == "Stack":
        # Three stacked sheets / columns converging into a vertical stack
        p.setPen(QPen(stroke, 1.1))
        for idx, (y, fill) in enumerate(
            [(3.5, "#dbeafe"), (7.5, "#93c5fd"), (11.5, "#3b82f6")]
        ):
            p.setBrush(QColor(fill))
            p.drawRoundedRect(QRectF(3.0, y, 13.0, 4.2), 1.0, 1.0)
        # Downward stack arrow on the right
        p.setPen(QPen(stroke, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(19.0, 5.0), QPointF(19.0, 18.0))
        p.setBrush(stroke)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(19.0, 20.5), QPointF(15.8, 16.0), QPointF(22.2, 16.0)]))

    elif action_name == "Data Filter":
        # Classic JMP funnel
        p.setBrush(_blue_gradient(3.5, 4.0, 20.5, 20.0))
        p.setPen(QPen(stroke, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        funnel = QPolygonF(
            [
                QPointF(3.5, 4.5),
                QPointF(20.5, 4.5),
                QPointF(14.0, 12.2),
                QPointF(14.0, 19.5),
                QPointF(10.0, 17.5),
                QPointF(10.0, 12.2),
            ]
        )
        p.drawPolygon(funnel)

    elif action_name == "Tabulate":
        # Pivot table with blue header, row band, and cells
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(stroke, 1.2))
        p.drawRoundedRect(QRectF(3.0, 3.5, 18.0, 17.0), 1.5, 1.5)
        p.setBrush(_blue_gradient(3.0, 3.5, 21.0, 8.0))
        p.drawRect(QRectF(3.0, 3.5, 18.0, 4.5))
        p.setBrush(QColor("#dbeafe"))
        p.drawRect(QRectF(3.0, 8.0, 5.2, 12.5))
        p.setPen(QPen(QColor("#94a3b8"), 0.9))
        p.drawLine(QPointF(8.2, 8.0), QPointF(8.2, 20.5))
        p.drawLine(QPointF(14.6, 8.0), QPointF(14.6, 20.5))
        p.drawLine(QPointF(3.0, 12.2), QPointF(21.0, 12.2))
        p.drawLine(QPointF(3.0, 16.4), QPointF(21.0, 16.4))

    elif action_name == "Graph Builder":
        # L-axes with points and smooth curve
        _draw_l_axes(p)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(blue, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.moveTo(5.0, 17.2)
        path.cubicTo(9.0, 8.5, 14.0, 15.0, 19.5, 5.5)
        p.drawPath(path)
        p.setBrush(QColor("#f97316"))
        p.setPen(QPen(stroke, 0.7))
        for x, y in [(6.0, 15.5), (10.5, 10.5), (14.5, 13.0), (18.5, 7.0)]:
            p.drawEllipse(QRectF(x - 1.5, y - 1.5, 3.0, 3.0))

    elif action_name == "Spec Limits":
        # USL / LSL dashed lines with center nominal and data points
        _draw_l_axes(p)
        p.setPen(QPen(red, 1.3, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(4.8, 6.2), QPointF(20.5, 6.2))
        p.drawLine(QPointF(4.8, 17.5), QPointF(20.5, 17.5))
        p.setPen(QPen(green, 1.2))
        p.drawLine(QPointF(4.8, 11.8), QPointF(20.5, 11.8))
        p.setBrush(blue)
        p.setPen(QPen(stroke, 0.6))
        for x, y in [(7.0, 13.2), (10.5, 9.8), (14.0, 12.4), (17.8, 5.0)]:
            if y < 6.2:
                p.setBrush(red)
            else:
                p.setBrush(blue)
            p.drawEllipse(QRectF(x - 1.4, y - 1.4, 2.8, 2.8))

    elif action_name == "TopSub vs FATP":
        # Two side-by-side comparison columns + <-> arrow
        p.setPen(QPen(stroke, 1.1))
        p.setBrush(_blue_gradient(3.0, 6.0, 9.5, 19.5))
        p.drawRoundedRect(QRectF(3.0, 7.5, 6.2, 12.0), 1.2, 1.2)
        grad_orange = QLinearGradient(14.8, 5.5, 21.0, 19.5)
        grad_orange.setColorAt(0.0, QColor("#fed7aa"))
        grad_orange.setColorAt(1.0, QColor("#ea580c"))
        p.setBrush(grad_orange)
        p.drawRoundedRect(QRectF(14.8, 5.5, 6.2, 14.0), 1.2, 1.2)
        # Double-headed comparison arrow
        p.setPen(QPen(stroke, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(9.8, 12.0), QPointF(14.2, 12.0))
        p.drawLine(QPointF(11.0, 10.3), QPointF(9.5, 12.0))
        p.drawLine(QPointF(11.0, 13.7), QPointF(9.5, 12.0))
        p.drawLine(QPointF(13.0, 10.3), QPointF(14.5, 12.0))
        p.drawLine(QPointF(13.0, 13.7), QPointF(14.5, 12.0))

    elif action_name == "Flatness 2D/3D":
        # 3x3 thermal contour grid
        palette = [
            ["#2563eb", "#38bdf8", "#4ade80"],
            ["#38bdf8", "#facc15", "#fb923c"],
            ["#4ade80", "#fb923c", "#ef4444"],
        ]
        p.setPen(QPen(QColor("#ffffff"), 0.7))
        for r in range(3):
            for c in range(3):
                p.setBrush(QColor(palette[r][c]))
                p.drawRect(QRectF(3.5 + c * 5.6, 3.5 + r * 5.6, 5.4, 5.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(stroke, 1.2))
        p.drawRoundedRect(QRectF(3.3, 3.3, 17.2, 17.2), 1.2, 1.2)

    elif action_name == "Export":
        # Sheet with export arrow
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(stroke, 1.2))
        p.drawRoundedRect(QRectF(3.5, 3.5, 13.0, 17.0), 1.5, 1.5)
        p.setPen(QPen(QColor("#94a3b8"), 1.0))
        p.drawLine(QPointF(6.0, 8.0), QPointF(13.5, 8.0))
        p.drawLine(QPointF(6.0, 11.5), QPointF(13.5, 11.5))
        p.drawLine(QPointF(6.0, 15.0), QPointF(11.0, 15.0))
        # Export arrow
        p.setPen(QPen(green, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(12.5, 13.5), QPointF(20.5, 13.5))
        p.setBrush(green)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(21.8, 13.5), QPointF(17.5, 10.2), QPointF(17.5, 16.8)]))

    elif action_name == "Theme":
        # Contrast sun/moon circle
        p.setBrush(QColor("#fef3c7"))
        p.setPen(QPen(slate, 1.3))
        p.drawEllipse(QRectF(3.5, 3.5, 17.0, 17.0))
        p.setBrush(QColor("#1e293b"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPie(QRectF(3.8, 3.8, 16.4, 16.4), 90 * 16, 180 * 16)
        p.setBrush(amber)
        p.drawEllipse(QRectF(12.5, 9.5, 4.0, 4.0))

    else:
        p.setBrush(_blue_gradient(4.0, 4.0, 20.0, 20.0))
        p.setPen(QPen(stroke, 1.2))
        p.drawRoundedRect(QRectF(4.0, 4.0, 16.0, 16.0), 2.5, 2.5)

    p.end()
    return QIcon(pm)


def make_red_triangle_badge_icon(size: int = 14) -> QIcon:
    """Return a JMP square-framed red-triangle disclosure badge icon."""
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    s = size / 14.0
    p.scale(s, s)
    p.setBrush(QColor("#f5f5f2"))
    p.setPen(QPen(QColor("#bcbcb7"), 0.8))
    p.drawRoundedRect(QRectF(1.0, 1.0, 12.0, 12.0), 1.5, 1.5)
    p.setBrush(QColor("#c8372d"))
    p.setPen(QPen(QColor("#8f221b"), 0.5))
    p.drawPolygon(QPolygonF([QPointF(3.3, 4.8), QPointF(10.7, 4.8), QPointF(7.0, 10.2)]))
    p.end()
    return QIcon(pm)


def make_tabulate_toolbar_icon(tool_name: str, size: int = 20) -> QIcon:
    """Return one of the 12 JMP Tabulate top toolbar icons matched to macOS JMP."""
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.scale(size / 20.0, size / 20.0)

    dark = QColor("#181818")
    mid = QColor("#555555")
    light_blue = QColor("#bfd9f2")
    blue_hdr = QColor("#8ab4dc")
    blue_line = QColor("#3f6fa3")

    if tool_name == "Arrow":
        p.setBrush(dark)
        p.setPen(QPen(QColor("#ffffff"), 0.6))
        p.drawPolygon(
            QPolygonF([
                QPointF(6.2, 3.0),
                QPointF(6.2, 15.2),
                QPointF(9.1, 12.3),
                QPointF(11.4, 16.9),
                QPointF(13.0, 16.0),
                QPointF(10.7, 11.4),
                QPointF(14.5, 11.4),
            ])
        )

    elif tool_name == "Help":
        f = QFont("Helvetica Neue", 13)
        f.setBold(False)
        p.setFont(f)
        p.setPen(dark)
        p.drawText(QRectF(0.0, 0.5, 20.0, 19.0), Qt.AlignmentFlag.AlignCenter, "?")

    elif tool_name == "Selection":
        # Thick white hollow cross cursor with crisp dark outline
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(dark, 1.25))
        p.drawPolygon(
            QPolygonF([
                QPointF(8.2, 3.4), QPointF(11.8, 3.4), QPointF(11.8, 8.2),
                QPointF(16.6, 8.2), QPointF(16.6, 11.8), QPointF(11.8, 11.8),
                QPointF(11.8, 16.6), QPointF(8.2, 16.6), QPointF(8.2, 11.8),
                QPointF(3.4, 11.8), QPointF(3.4, 8.2), QPointF(8.2, 8.2),
            ])
        )
        p.setBrush(dark)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(9.3, 9.3, 1.4, 1.4))

    elif tool_name == "Scroller":
        # Compact black 4-way arrows
        p.setPen(QPen(dark, 1.4))
        p.drawLine(QPointF(10.0, 4.4), QPointF(10.0, 15.6))
        p.drawLine(QPointF(4.4, 10.0), QPointF(15.6, 10.0))
        p.setBrush(dark)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(10.0, 2.5), QPointF(7.2, 6.2), QPointF(12.8, 6.2)]))
        p.drawPolygon(QPolygonF([QPointF(10.0, 17.5), QPointF(7.2, 13.8), QPointF(12.8, 13.8)]))
        p.drawPolygon(QPolygonF([QPointF(2.5, 10.0), QPointF(6.2, 7.2), QPointF(6.2, 12.8)]))
        p.drawPolygon(QPolygonF([QPointF(17.5, 10.0), QPointF(13.8, 7.2), QPointF(13.8, 12.8)]))

    elif tool_name == "Grabber":
        # Open white hand with black outline
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(dark, 1.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        path = QPainterPath()
        path.moveTo(6.4, 10.8)
        path.lineTo(6.4, 5.4)
        path.quadTo(6.4, 4.2, 7.4, 4.2)
        path.quadTo(8.4, 4.2, 8.4, 5.4)
        path.lineTo(8.4, 9.0)
        path.lineTo(8.4, 4.0)
        path.quadTo(8.4, 2.8, 9.5, 2.8)
        path.quadTo(10.6, 2.8, 10.6, 4.0)
        path.lineTo(10.6, 8.8)
        path.lineTo(10.6, 4.5)
        path.quadTo(10.6, 3.3, 11.7, 3.3)
        path.quadTo(12.7, 3.3, 12.7, 4.5)
        path.lineTo(12.7, 9.2)
        path.lineTo(12.7, 6.1)
        path.quadTo(12.7, 5.0, 13.7, 5.0)
        path.quadTo(14.7, 5.0, 14.7, 6.1)
        path.lineTo(14.7, 12.6)
        path.quadTo(14.7, 16.4, 10.8, 17.0)
        path.lineTo(7.4, 17.0)
        path.quadTo(5.6, 16.6, 4.2, 13.8)
        path.lineTo(3.4, 11.5)
        path.quadTo(3.2, 10.4, 4.3, 10.1)
        path.quadTo(5.3, 9.9, 6.4, 11.6)
        p.drawPath(path)

    elif tool_name == "Brush":
        # Upright wide paintbrush (wood handle, light ferrule, reddish bristles)
        p.setBrush(QColor("#b8956a"))
        p.setPen(QPen(QColor("#7c5d3a"), 0.8))
        p.drawRoundedRect(QRectF(8.3, 2.2, 3.4, 6.4), 1.2, 1.2)
        p.setBrush(QColor("#d4d4d0"))
        p.setPen(QPen(QColor("#80807b"), 0.8))
        p.drawRect(QRectF(6.2, 8.5, 7.6, 2.3))
        p.setBrush(QColor("#eceae4"))
        p.setPen(QPen(QColor("#8e8e88"), 0.7))
        p.drawRect(QRectF(5.5, 10.8, 9.0, 4.8))
        p.setBrush(QColor("#b84b36"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(5.7, 14.6, 8.6, 2.4))

    elif tool_name == "Lasso":
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(dark, 1.45))
        p.drawEllipse(QRectF(3.6, 3.2, 12.8, 9.0))
        p.setBrush(dark)
        p.drawEllipse(QRectF(7.6, 10.9, 2.6, 2.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.moveTo(8.9, 12.2)
        path.cubicTo(8.8, 15.2, 12.6, 15.6, 13.6, 17.4)
        p.drawPath(path)

    elif tool_name == "Magnifier":
        # Light blue lens with amber/orange handle (JMP style)
        p.setBrush(QColor("#c7e2f8"))
        p.setPen(QPen(QColor("#4f7494"), 1.3))
        p.drawEllipse(QRectF(6.2, 2.8, 10.2, 10.2))
        p.setPen(QPen(QColor("#d96b27"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(7.2, 12.2), QPointF(3.2, 16.4))
        p.setPen(QPen(QColor("#ffffff"), 1.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(QRectF(8.0, 4.5, 6.2, 6.2), 115 * 16, 55 * 16)

    elif tool_name == "Crosshair":
        # Classic JMP y / + / x crosshair icon
        p.setPen(QPen(dark, 1.35))
        p.drawLine(QPointF(10.0, 3.5), QPointF(10.0, 16.5))
        p.drawLine(QPointF(3.5, 10.0), QPointF(16.5, 10.0))
        f = QFont("Helvetica Neue", 6.5)
        f.setBold(True)
        p.setFont(f)
        p.setPen(dark)
        p.drawText(QRectF(3.0, 2.0, 6.0, 6.5), Qt.AlignmentFlag.AlignCenter, "y")
        p.drawText(QRectF(11.4, 11.4, 6.0, 6.5), Qt.AlignmentFlag.AlignCenter, "x")

    elif tool_name == "Ruler":
        # Angled blue-outlined light ruler with ticks
        p.save()
        p.translate(10.0, 10.0)
        p.rotate(-42.0)
        p.setBrush(QColor("#eef4fb"))
        p.setPen(QPen(blue_line, 1.0))
        p.drawRect(QRectF(-8.2, -2.8, 16.4, 5.6))
        p.setPen(QPen(blue_line, 0.9))
        for tx in (-5.8, -3.5, -1.2, 1.1, 3.4, 5.7):
            h = 2.6 if tx in (-5.8, -1.2, 3.4) else 1.5
            p.drawLine(QPointF(tx, -2.8), QPointF(tx, -2.8 + h))
        p.restore()

    elif tool_name == "Home":
        # JMP Home window icon: white card, pale yellow header/curve, crisp orange arrow & "JMP"
        p.setBrush(QColor("#fbfbf8"))
        p.setPen(QPen(QColor("#9a9a94"), 0.9))
        p.drawRect(QRectF(2.8, 2.0, 14.4, 16.0))
        p.setBrush(QColor("#dce9f7"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRect(QRectF(3.3, 2.5, 13.4, 2.6))
        # Yellow shaded badge/curve
        p.setBrush(QColor("#efe18f"))
        p.drawPolygon(QPolygonF([QPointF(3.4, 12.2), QPointF(10.0, 6.2), QPointF(16.6, 12.2), QPointF(16.6, 12.8), QPointF(3.4, 12.8)]))
        # Curved orange arrow
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#d96b1f"), 1.75, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        path = QPainterPath()
        path.moveTo(5.6, 11.4)
        path.cubicTo(6.6, 6.4, 12.2, 6.4, 13.5, 9.8)
        p.drawPath(path)
        p.setBrush(QColor("#d96b1f"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(QPolygonF([QPointF(15.2, 11.6), QPointF(11.3, 10.6), QPointF(14.5, 8.0)]))
        f = QFont("Helvetica Neue", 5.2)
        f.setBold(True)
        p.setFont(f)
        p.setPen(dark)
        p.drawText(QRectF(2.8, 12.6, 14.4, 5.2), Qt.AlignmentFlag.AlignCenter, "JMP")

    elif tool_name == "Data Table":
        # Plain rectangular spreadsheet grid with blue header bar (no funnel, no orange arrow)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(blue_line, 1.0))
        p.drawRect(QRectF(2.5, 3.0, 15.0, 14.0))
        p.setBrush(blue_hdr)
        p.setPen(QPen(blue_line, 0.9))
        p.drawRect(QRectF(2.5, 3.0, 15.0, 3.4))
        p.setPen(QPen(light_blue, 0.9))
        p.drawLine(QPointF(7.5, 6.4), QPointF(7.5, 17.0))
        p.drawLine(QPointF(12.5, 6.4), QPointF(12.5, 17.0))
        p.drawLine(QPointF(2.5, 9.8), QPointF(17.5, 9.8))
        p.drawLine(QPointF(2.5, 13.4), QPointF(17.5, 13.4))

    else:
        p.setPen(QPen(mid, 1.2))
        p.drawRect(QRectF(4.0, 4.0, 12.0, 12.0))

    p.end()
    return QIcon(pm)

"""Graphics items for the objects stored in a board document."""

from math import ulp

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QKeySequence, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap, QTextOption
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsRectItem,
    QGraphicsTextItem,
)

from board_app.model import MAX_BOARD_NUMBER, ObjectData


ALIGNMENTS = {
    "left": Qt.AlignmentFlag.AlignLeft,
    "center": Qt.AlignmentFlag.AlignHCenter,
    "right": Qt.AlignmentFlag.AlignRight,
}


class TextItem(QGraphicsTextItem):
    """Plain text with document-wide formatting and an explicit edit session."""

    edit_finished = pyqtSignal()

    def __init__(self, payload: dict):
        super().__init__()
        style = dict(payload)
        self._source_text = style.pop("text")
        self.setPlainText(self._source_text)
        self._initial_text = self.document().toRawText()
        self._style = style
        self.set_format()
        self.document().contentsChanged.connect(self._fit_text_width)

    def set_format(self, **style) -> None:
        self._style.update(style)
        font = self.font()
        font.setPointSizeF(self._style["font_size"])
        font.setBold(self._style["bold"])
        font.setItalic(self._style["italic"])
        font.setUnderline(self._style["underline"])
        self.setFont(font)
        self.setDefaultTextColor(QColor(self._style["color"]))
        option = self.document().defaultTextOption()
        option.setAlignment(ALIGNMENTS[self._style["alignment"]])
        option.setWrapMode(QTextOption.WrapMode.NoWrap)
        self.document().setDefaultTextOption(option)
        self._fit_text_width()

    def _fit_text_width(self) -> None:
        self.setTextWidth(self.document().idealWidth())

    @property
    def editing(self) -> bool:
        return self.textInteractionFlags() == Qt.TextInteractionFlag.TextEditorInteraction

    def begin_edit(self) -> None:
        self.document().clearUndoRedoStacks()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setAcceptDrops(False)
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def end_edit(self) -> None:
        if self.editing:
            self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            self.edit_finished.emit()

    def keyPressEvent(self, event):
        if self.editing and event.matches(QKeySequence.StandardKey.Paste):
            cursor = self.textCursor()
            text = QApplication.clipboard().text()
            if text:
                cursor.insertText(text)
                self.setTextCursor(cursor)
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.end_edit()

    def payload(self) -> dict:
        raw_text = self.document().toRawText()
        text = (
            self._source_text if raw_text == self._initial_text
            else raw_text.replace("\u2029", "\n").replace("\u2028", "\n")
        )
        return {"text": text, **self._style}


class StrokeItem(QGraphicsPathItem):
    def __init__(self, payload: dict):
        super().__init__()
        self._style = {key: payload[key] for key in ("color", "width", "mode")}
        color = QColor(payload["color"])
        self._stroke_pen = QPen(color)
        self._stroke_pen.setWidthF(payload["width"])
        self._stroke_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self._stroke_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._dot_brush = QBrush(color)
        self.setOpacity(0.35 if payload["mode"] == "highlighter" else 1.0)
        self.set_points(payload["points"])

    def set_points(self, points) -> None:
        self._points = [list(point) for point in points]
        path = QPainterPath()
        first = self._points[0]
        if all(point == first for point in self._points):
            radius = self._style["width"] / 2
            path.addEllipse(QPointF(*first), radius, radius)
            self.setPen(QPen(Qt.PenStyle.NoPen))
            self.setBrush(self._dot_brush)
        else:
            path.moveTo(*first)
            for x, y in self._points[1:]:
                path.lineTo(x, y)
            self.setPen(self._stroke_pen)
            self.setBrush(QBrush())
        self.setPath(path)

    def payload(self) -> dict:
        return {**self._style, "points": [point.copy() for point in self._points]}

    def shape(self):
        if self.pen().style() == Qt.PenStyle.NoPen:
            return self.path()
        return QPainterPathStroker(self.pen()).createStroke(self.path())



class ImageItem(QGraphicsItem):
    HANDLE_SIZE = 8
    CORNERS = {
        "top_left": (0, 0),
        "top_right": (1, 0),
        "bottom_left": (0, 1),
        "bottom_right": (1, 1),
    }

    def __init__(self, payload: dict):
        super().__init__()
        self._data = payload["data"]
        self._pixmap = QPixmap()
        self._pixmap.loadFromData(self._data)
        self._handles = {}
        half_size = self.HANDLE_SIZE / 2
        pen = QPen(QColor("#2553c7"))
        for corner in self.CORNERS:
            handle = QGraphicsRectItem(
                -half_size, -half_size, self.HANDLE_SIZE, self.HANDLE_SIZE, self,
            )
            handle.setPen(pen)
            handle.setBrush(QBrush(QColor("#ffffff")))
            handle.setFlag(self.GraphicsItemFlag.ItemIgnoresTransformations)
            handle.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            handle.hide()
            self._handles[corner] = handle

        self._rect = QRectF(0, 0, payload["width"], payload["height"])
        self._position_handles()

    def boundingRect(self) -> QRectF:
        return QRectF(self._rect)

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(self._rect, self._pixmap, QRectF(self._pixmap.rect()))
        if self.isSelected():
            pen = QPen(QColor("#2553c7"))
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self._rect)

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemSelectedHasChanged:
            for handle in self._handles.values():
                handle.setVisible(value)
        return super().itemChange(change, value)

    def _position_handles(self) -> None:
        for corner, (horizontal, vertical) in self.CORNERS.items():
            self._handles[corner].setPos(
                horizontal * self._rect.width(), vertical * self._rect.height(),
            )

    def corner_at(self, scene_pos: QPointF, tolerance: float = HANDLE_SIZE / 2) -> str | None:
        """Return the closest visible corner within tolerance in scene units."""
        if not self.isSelected():
            return None
        point = self.mapFromScene(scene_pos)
        closest = None
        closest_distance = float("inf")
        for corner, handle in self._handles.items():
            delta = point - handle.pos()
            distance = delta.x() ** 2 + delta.y() ** 2
            if max(abs(delta.x()), abs(delta.y())) <= tolerance and distance < closest_distance:
                closest = corner
                closest_distance = distance
        return closest

    def resize_from_corner(self, corner: str, scene_pos: QPointF, original: ObjectData) -> None:
        """Project a dragged corner onto the original aspect-ratio diagonal."""
        horizontal, vertical = self.CORNERS[corner]
        width = original.payload["width"]
        height = original.payload["height"]
        fixed_x = original.x + (1 - horizontal) * width
        fixed_y = original.y + (1 - vertical) * height
        direction_x = 2 * horizontal - 1
        direction_y = 2 * vertical - 1
        dragged_width = direction_x * (scene_pos.x() - fixed_x)
        dragged_height = direction_y * (scene_pos.y() - fixed_y)
        original_span = max(width, height)
        relative_width = width / original_span
        relative_height = height / original_span
        span = (dragged_width * relative_width + dragged_height * relative_height) / (
            relative_width ** 2 + relative_height ** 2
        )

        min_span = original_span
        if min(width, height) >= self.HANDLE_SIZE:
            min_span = self.HANDLE_SIZE / min(relative_width, relative_height)
        max_span = MAX_BOARD_NUMBER
        for corner_side, position, size, relative_size in (
            (horizontal, original.x, width, relative_width),
            (vertical, original.y, height, relative_height),
        ):
            if not corner_side and relative_size:
                min_size = (position - MAX_BOARD_NUMBER) + size
                max_size = (position + MAX_BOARD_NUMBER) + size
                min_span = max(min_span, min_size / relative_size)
                max_span = min(max_span, max_size / relative_size)
        span = min(max_span, max(min_span, span))

        new_width = max(ulp(0.0), span * relative_width)
        new_height = max(ulp(0.0), span * relative_height)
        x = original.x + (1 - horizontal) * (width - new_width)
        y = original.y + (1 - vertical) * (height - new_height)
        self.prepareGeometryChange()
        self._rect.setRect(0, 0, new_width, new_height)
        self.setPos(min(MAX_BOARD_NUMBER, max(-MAX_BOARD_NUMBER, x)), min(MAX_BOARD_NUMBER, max(-MAX_BOARD_NUMBER, y)))
        self._position_handles()
        self.update()

    def payload(self) -> dict:
        return {"data": self._data, "width": self._rect.width(), "height": self._rect.height()}


ITEM_TYPES = {"text": TextItem, "stroke": StrokeItem, "image": ImageItem}


def make_item(data: ObjectData) -> QGraphicsItem:
    item = ITEM_TYPES[data.kind](data.payload)
    item.object_id = data.id
    item.setPos(data.x, data.y)
    item.setZValue(data.z)
    item.setFlags(
        QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        | QGraphicsItem.GraphicsItemFlag.ItemIsMovable
    )
    return item


def item_to_data(item: QGraphicsItem) -> ObjectData:
    for kind, item_type in ITEM_TYPES.items():
        if isinstance(item, item_type):
            return ObjectData(
                kind=kind, x=item.x(), y=item.y(), z=item.zValue(),
                payload=item.payload(), id=item.object_id,
            )
    raise TypeError("Ожидался объект доски.")

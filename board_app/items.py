"""Graphics items for the objects stored in a board document."""

from math import ulp
from time import monotonic

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QKeySequence, QPainter, QPainterPath, QPainterPathStroker, QPen, QPixmap, QPixmapCache, QTextOption, QTransform
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsEllipseItem,
    QGraphicsTextItem,
    QStyle,
    QStyleOptionGraphicsItem,
)

from board_app.model import MAX_BOARD_NUMBER, ObjectData
from board_app.fonts import load_fonts


ALIGNMENTS = {
    "left": Qt.AlignmentFlag.AlignLeft,
    "center": Qt.AlignmentFlag.AlignHCenter,
    "right": Qt.AlignmentFlag.AlignRight,
}


class ResizeHandles:
    CORNERS = {"top_left": (0, 0), "top_right": (1, 0),
               "bottom_left": (0, 1), "bottom_right": (1, 1)}

    def _init_handles(self):
        self._handles = {}
        for corner in self.CORNERS:
            handle = QGraphicsEllipseItem(-4, -4, 8, 8, self)
            handle.setPen(QPen(QColor("#2553c7")))
            handle.setBrush(QBrush(QColor("#ffffff")))
            handle.setFlag(self.GraphicsItemFlag.ItemIgnoresTransformations)
            handle.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
            handle.hide()
            self._handles[corner] = handle
        self._position_handles()

    def _position_handles(self):
        rect = self.boundingRect()
        for corner, (x, y) in self.CORNERS.items():
            self._handles[corner].setPos(rect.left() + x * rect.width(), rect.top() + y * rect.height())

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemSelectedHasChanged:
            for handle in getattr(self, '_handles', {}).values():
                handle.setVisible(bool(value))
        return super().itemChange(change, value)

    def corner_at(self, scene_pos, tolerance=4):
        if not self.isSelected() or getattr(self, 'editing', False):
            return None
        point = self.mapFromScene(scene_pos)
        hits = [(corner, point - handle.pos()) for corner, handle in self._handles.items()]
        hits = [(c, d) for c, d in hits if max(abs(d.x()), abs(d.y())) <= tolerance]
        return min(hits, key=lambda hit: hit[1].manhattanLength())[0] if hits else None


class TextItem(ResizeHandles, QGraphicsTextItem):
    """Plain text with document-wide formatting and an explicit edit session."""

    edit_finished = pyqtSignal()
    CORNERS = {**ResizeHandles.CORNERS, 'left': (0, .5), 'right': (1, .5)}

    def __init__(self, payload: dict):
        super().__init__()
        style = dict(payload)
        self._source_text = style.pop("text")
        self.setPlainText(self._source_text)
        self._initial_text = self.document().toRawText()
        self._frame_width = style.pop("width", None)
        self._frame_height = style.pop("height", None)
        self._style = style
        self.set_format()
        self._init_handles()
        self.document().contentsChanged.connect(self._fit_text_width)

    def set_format(self, **style) -> None:
        load_fonts()
        self._style.update(style)
        font = self.font()
        font.setFamily('Noto Sans')
        font.setPointSizeF(self._style["font_size"])
        font.setBold(self._style["bold"])
        font.setItalic(self._style["italic"])
        font.setUnderline(self._style["underline"])
        self.setFont(font)
        self.setDefaultTextColor(QColor(self._style["color"]))
        option = self.document().defaultTextOption()
        option.setAlignment(ALIGNMENTS[self._style["alignment"]])
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(option)
        self._fit_text_width()

    def _fit_text_width(self) -> None:
        if self._frame_width is None:
            self.setTextWidth(-1)
            self.setTextWidth(self.document().idealWidth())
        else:
            self.setTextWidth(self._frame_width)
        if hasattr(self, '_handles'):
            self._position_handles()

    def boundingRect(self):
        rect = super().boundingRect()
        if getattr(self, '_frame_height', None) is not None:
            rect.setHeight(max(rect.height(), self._frame_height))
        return rect

    def shape(self):
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def paint(self, painter, option, widget=None):
        text_option = QStyleOptionGraphicsItem(option)
        text_option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_HasFocus)
        super().paint(painter, text_option, widget)
        if self.isSelected():
            painter.save()
            pen = QPen(QColor('#2553c7'))
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.boundingRect())
            painter.restore()

    def resize_from_corner(self, corner, scene_pos, original):
        horizontal, vertical = self.CORNERS[corner]
        width, height = getattr(self, '_resize_original_size',
                                (self.boundingRect().width(), self.boundingRect().height()))
        fixed_x = original.x + (1 - horizontal) * width
        fixed_y = original.y + (1 - vertical) * height
        new_width = min(MAX_BOARD_NUMBER, max(16, (2 * horizontal - 1) * (scene_pos.x() - fixed_x)))
        width_only = vertical == .5
        new_height = (original.payload.get('height') if width_only else
                      min(MAX_BOARD_NUMBER, max(16, (2 * vertical - 1) * (scene_pos.y() - fixed_y))))
        if not horizontal:
            new_width = min(new_width, max(16, fixed_x + MAX_BOARD_NUMBER))
        self.prepareGeometryChange()
        self._frame_width, self._frame_height = new_width, new_height
        self._fit_text_width()
        rect = self.boundingRect()
        y = original.y if width_only else fixed_y - (1 - vertical) * rect.height()
        self.setPos(max(-MAX_BOARD_NUMBER, min(MAX_BOARD_NUMBER, fixed_x - (1 - horizontal) * rect.width())),
                    max(-MAX_BOARD_NUMBER, min(MAX_BOARD_NUMBER, y)))
        self.update()

    def resize_size_limits(self, corner, axis):
        """Size range for snapping a text frame without clipping its contents."""
        side = self.CORNERS[corner][axis]
        minimum = 16 if axis == 0 else max(16, super().boundingRect().height())
        maximum = MAX_BOARD_NUMBER
        if not side:
            bounds = self.sceneBoundingRect()
            fixed = bounds.right() if axis == 0 else bounds.bottom()
            maximum = min(maximum, fixed + MAX_BOARD_NUMBER)
        return minimum, maximum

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
            cursor = self.textCursor()
            cursor.clearSelection()
            self.setTextCursor(cursor)
            self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            self.edit_finished.emit()

    def itemChange(self, change, value):
        if change == self.GraphicsItemChange.ItemSelectedHasChanged and not value:
            self.end_edit()
            cursor = self.textCursor()
            cursor.clearSelection()
            self.setTextCursor(cursor)
        return super().itemChange(change, value)

    def fit_frame(self, height=False):
        """Shrink to the current line breaks, including word/character wrapping."""
        def line_breaks():
            result = []
            block = self.document().begin()
            while block.isValid():
                layout = block.layout()
                result.append(tuple((layout.lineAt(i).textStart(), layout.lineAt(i).textLength())
                                    for i in range(layout.lineCount())))
                block = block.next()
            return result

        self.prepareGeometryChange()
        if height:
            self._frame_height = None
        original = line_breaks()
        # QTextLayout quantizes widths to 1/64 px. Keep the fitting side of
        # the boundary, so a saved/reloaded frame has exactly the same lines.
        low, high = 0.0, self.textWidth()
        while high - low > 1 / 1024:
            middle = (low + high) / 2
            self.setTextWidth(middle)
            if line_breaks() == original:
                high = middle
            else:
                low = middle
        self._frame_width = high
        self._fit_text_width()
        self.update()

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
        # Formatting widgets and their popup belong to this editing session.
        if event.reason() == Qt.FocusReason.PopupFocusReason:
            return
        widget = QApplication.focusWidget()
        while widget is not None:
            if widget.property('boardFormatting'):
                return
            widget = widget.parentWidget()
        self.end_edit()

    def payload(self) -> dict:
        raw_text = self.document().toRawText()
        text = (
            self._source_text if raw_text == self._initial_text
            else raw_text.replace("\u2029", "\n").replace("\u2028", "\n")
        )
        frame = {key: value for key, value in (
            ('width', self._frame_width), ('height', self._frame_height),
        ) if value is not None}
        return {"text": text, **self._style, **frame}


class StrokeItem(QGraphicsPathItem):
    MIN_RASTER_POINTS = 100
    MAX_RASTER_PIXELS = 262_144

    def __init__(self, payload: dict):
        super().__init__()
        self._style = {key: payload[key] for key in ("color", "width", "mode")}
        color = QColor(payload["color"])
        self._stroke_pen = QPen(color)
        self._stroke_pen.setWidthF(payload["width"])
        self._stroke_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self._stroke_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self._dot_brush = QBrush(color)
        self._pixmap_key = None
        self.set_points(payload["points"])

    def set_points(self, points, *, drawing=False) -> None:
        if self._pixmap_key is not None:
            QPixmapCache.remove(self._pixmap_key)
        self._pixmap_key = self._raster_signature = self._last_paint_signature = None
        self._raster_retry_at = 0.0
        self._drawing = drawing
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

    def finish_drawing(self):
        self._drawing = False

    def payload(self) -> dict:
        return {**self._style, "points": [point.copy() for point in self._points]}

    def shape(self):
        if self.pen().style() == Qt.PenStyle.NoPen:
            return self.path()
        return QPainterPathStroker(self.pen()).createStroke(self.path())

    def _paint_vector(self, painter, option, widget):
        # Qt's default path selection outline is inset by half the pen width.
        stroke_option = QStyleOptionGraphicsItem(option)
        stroke_option.state &= ~QStyle.StateFlag.State_Selected
        painter.save()
        if self._style['mode'] == 'highlighter':
            painter.setOpacity(painter.opacity() * .35)
        super().paint(painter, stroke_option, widget)
        painter.restore()

    def _paint_raster(self, painter, option, widget):
        if (self._drawing or len(self._points) < self.MIN_RASTER_POINTS
                or widget is None or painter.opacity() != 1):
            return False
        transform = painter.deviceTransform()
        if transform.type().value > QTransform.TransformationType.TxScale.value:
            return False

        # Round before splitting the origin so float noise near an integer
        # never gives the same physical position two different cache keys.
        phase_units = 100_000_000
        x, phase_x = divmod(round(transform.dx() * phase_units), phase_units)
        y, phase_y = divmod(round(transform.dy() * phase_units), phase_units)
        scale_x, scale_y = transform.m11(), transform.m22()
        phase_x, phase_y = phase_x / phase_units, phase_y / phase_units
        hints = painter.renderHints()
        signature = (scale_x, scale_y, phase_x, phase_y, hints)
        raster_transform = QTransform(scale_x, 0, 0, scale_y, phase_x, phase_y)
        rect = raster_transform.mapRect(self.boundingRect()).toAlignedRect().adjusted(-2, -2, 2, 2)
        if rect.width() * rect.height() > self.MAX_RASTER_PIXELS:
            return False

        pixmap = None
        if signature == self._raster_signature:
            pixmap = QPixmapCache.find(self._pixmap_key)
        repeated = signature == self._last_paint_signature
        self._last_paint_signature = signature
        if pixmap is None:
            # During continuous zoom or fractional movement the transform
            # can change every paint. Cache only when it repeats.
            if not repeated:
                return False
            now = monotonic()
            if signature == self._raster_signature and now < self._raster_retry_at:
                return False
            pixmap = QPixmap(rect.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            raster_painter = QPainter(pixmap)
            raster_painter.setRenderHints(hints)
            raster_painter.setWorldTransform(
                raster_transform * QTransform.fromTranslate(-rect.x(), -rect.y()))
            self._paint_vector(raster_painter, option, None)
            raster_painter.end()
            if self._pixmap_key is not None:
                QPixmapCache.remove(self._pixmap_key)
            self._pixmap_key = QPixmapCache.insert(pixmap)
            self._raster_signature = signature
            # Qt shares this cache with images. Back off if our entry is
            # immediately evicted under pressure.
            self._raster_retry_at = now + 1

        painter.save()
        painter.resetTransform()
        physical_to_logical, _ = painter.deviceTransform().inverted()
        target = physical_to_logical.mapRect(QRectF(rect.translated(x, y)))
        painter.drawPixmap(target, pixmap, QRectF(pixmap.rect()))
        painter.restore()
        return True

    def paint(self, painter, option, widget=None):
        raster_drawn = self._paint_raster(painter, option, widget)
        if not raster_drawn:
            self._paint_vector(painter, option, widget)
        show_cache_bounds = (raster_drawn and widget.property('showStrokeCacheBounds')
                             and self._pixmap_key.isValid())
        selected = self.isSelected()
        if selected or show_cache_bounds:
            painter.save()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            bounds = self.boundingRect()
            if selected:
                pen = QPen(QColor('#2553c7'))
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.drawRect(bounds)
            if show_cache_bounds:
                if selected:
                    # Inset the red frame by two physical pixels to leave the
                    # blue selection frame visible at the object's bounds.
                    transform = painter.deviceTransform()
                    scale_x, scale_y = abs(transform.m11()), abs(transform.m22())
                    if scale_x and scale_y:
                        dx = min(2 / scale_x, bounds.width() / 4)
                        dy = min(2 / scale_y, bounds.height() / 4)
                        bounds.adjust(dx, dy, -dx, -dy)
                pen = QPen(Qt.GlobalColor.red)
                pen.setCosmetic(True)
                painter.setPen(pen)
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                painter.drawRect(bounds)
            painter.restore()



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
        self._last_paint_key = None
        self._cache_attempted = False
        self._handles = {}
        half_size = self.HANDLE_SIZE / 2
        pen = QPen(QColor("#2553c7"))
        for corner in self.CORNERS:
            handle = QGraphicsEllipseItem(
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
        pixmap = self._pixmap
        transform = painter.deviceTransform()
        width = round(self._rect.width() * transform.m11())
        height = round(self._rect.height() * transform.m22())
        if (0 < width < pixmap.width() and 0 < height < pixmap.height()
                and width * height <= 2_000_000):
            key = f"board-image:{pixmap.cacheKey()}:{width}x{height}"
            cached = QPixmapCache.find(key)
            if key != self._last_paint_key:
                self._cache_attempted = False
            elif cached is None and not self._cache_attempted:
                # If Qt evicts this size, avoid rebuilding it on every frame.
                self._cache_attempted = True
                cached = pixmap.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                QPixmapCache.insert(key, cached)
            self._last_paint_key = key
            if cached is not None:
                pixmap = cached
        painter.drawPixmap(self._rect, pixmap, QRectF(pixmap.rect()))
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

        min_span, max_span = self.resize_span_limits(corner, original)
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

    def resize_span_limits(self, corner: str, original: ObjectData) -> tuple[float, float]:
        """Allowed longest side, shared by corner projection and snap selection."""
        width, height = original.payload["width"], original.payload["height"]
        original_span = max(width, height)
        relative_width, relative_height = width / original_span, height / original_span
        min_span = original_span
        if min(width, height) >= self.HANDLE_SIZE:
            min_span = self.HANDLE_SIZE / min(relative_width, relative_height)
        max_span = MAX_BOARD_NUMBER
        for corner_side, position, size, relative_size in (
            (self.CORNERS[corner][0], original.x, width, relative_width),
            (self.CORNERS[corner][1], original.y, height, relative_height),
        ):
            if not corner_side and relative_size:
                min_span = max(min_span, (position - MAX_BOARD_NUMBER + size) / relative_size)
                max_span = min(max_span, (position + MAX_BOARD_NUMBER + size) / relative_size)
        return min_span, max_span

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

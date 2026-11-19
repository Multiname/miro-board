"""Pointer gestures with one history boundary per press and release."""
from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QPainterPath, QPainterPathStroker
from PyQt6.QtWidgets import QRubberBand

from board_app.items import ImageItem, StrokeItem, item_to_data
from board_app.model import MAX_BOARD_NUMBER, ObjectData
from board_app.snapping import SnapIndex


def bounded(value):
    return max(-MAX_BOARD_NUMBER, min(MAX_BOARD_NUMBER, value))


class Gesture:
    def __init__(self, view, event, item):
        self.view = view
        self.scene = view.scene()
        self.before = self.scene.document().objects
        self.pixel = event.position().toPoint()
        self.start = self.last = view.mapToScene(self.pixel)
        self.mode = view.tool
        self.band = None
        self.item = item
        if self.mode in ("brush", "highlighter"):
            self.points = [[0, 0]]
            self.item = self.scene.insert(ObjectData(
                kind="stroke", x=bounded(self.start.x()), y=bounded(self.start.y()),
                z=view.top_z(), payload=dict(view.stroke_styles[self.mode], mode=self.mode, points=self.points),
            ))
        elif self.mode == "eraser":
            self.erase(self.start)
        else:
            self.start_selection(event)

    def start_selection(self, event):
        additive = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if isinstance(self.item, ImageItem):
            self.corner = self.item.corner_at(self.start, 5 / self.view.zoom)
            if self.corner:
                self.mode = "resize"
                self.original = item_to_data(self.item)
                x, y = self.item.CORNERS[self.corner]
                rect = self.item.boundingRect()
                self.offset = self.item.mapToScene(QPointF(x * rect.width(), y * rect.height())) - self.start
                return
        if self.item is None:
            self.mode = "marquee"
            if not additive:
                self.scene.clearSelection()
            self.initial = set(self.scene.selectedItems())
            self.band = QRubberBand(QRubberBand.Shape.Rectangle, self.view.viewport())
            return
        self.mode = "move"
        if not additive and not self.item.isSelected():
            self.scene.clearSelection()
        self.item.setSelected(True)
        self.origins = {i: i.pos() for i in self.scene.selectedItems()}
        self.bounds = QRectF()
        for i in self.origins:
            self.bounds = self.bounds.united(i.sceneBoundingRect())
        self.snap_index = SnapIndex([i.sceneBoundingRect() for i in self.scene.by_id.values()
                                    if i not in self.origins])
        self.dragged = False

    def update(self, pixel):
        point = self.view.mapToScene(pixel)
        if self.mode in ("brush", "highlighter"):
            delta = point - self.start
            pair = [bounded(delta.x()), bounded(delta.y())]
            if pair != self.points[-1]:
                self.points.append(pair)
                self.item.set_points(self.points)
        elif self.mode == "eraser":
            self.erase(point)
        elif self.mode == "resize":
            self.item.resize_from_corner(self.corner, point + self.offset, self.original)
        elif self.mode == "marquee":
            rect = QRect(self.pixel, pixel).normalized()
            self.band.setGeometry(rect)
            self.band.setVisible(pixel != self.pixel)
            region = self.view.mapToScene(rect).boundingRect()
            hits = set(self.scene.items(region)) if pixel != self.pixel else set()
            for i in self.scene.by_id.values():
                i.setSelected(i in self.initial or i in hits)
        elif self.mode == "move":
            if self.dragged or (pixel - self.pixel).manhattanLength() >= 3:
                self.dragged = True
                self.move(point - self.start)
        self.last = point

    def move(self, delta):
        view = self.view
        result = self.snap_index.snap(self.bounds.translated(delta), view.zoom, view.grid_snap, view.object_snap)
        dx = delta.x() + result.dx
        dy = delta.y() + result.dy
        xs = [p.x() for p in self.origins.values()]
        ys = [p.y() for p in self.origins.values()]
        limit = MAX_BOARD_NUMBER
        dx = max(-limit - min(xs), min(limit - max(xs), dx))
        dy = max(-limit - min(ys), min(limit - max(ys), dy))
        for item, origin in self.origins.items():
            item.setPos(origin + QPointF(dx, dy))
        view.guides = result.guides
        view.viewport().update()

    def erase(self, point):
        radius = 3 / self.view.zoom
        path = QPainterPath(self.last)
        if self.last == point:
            path.addEllipse(point, radius, radius)
        else:
            path.lineTo(point)
            stroker = QPainterPathStroker()
            stroker.setWidth(2 * radius)
            stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
            path = stroker.createStroke(path)
        for item in self.scene.items(path):
            if isinstance(item, StrokeItem):
                self.scene.remove(item)

    def finish(self):
        if self.band:
            self.band.hide()
            self.band.deleteLater()
        self.view.guides = []
        self.view.viewport().update()
        labels = {"move": "Перемещение", "resize": "Размер изображения", "eraser": "Ластик",
                  "brush": "Штрих", "highlighter": "Хайлайтер"}
        if self.mode in labels:
            self.view.commit(self.before, labels[self.mode])

"""Pointer gestures with one history boundary per press and release."""
from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import QPainterPath, QPainterPathStroker
from PyQt6.QtWidgets import QRubberBand

from board_app.items import ImageItem, TextItem, StrokeItem, item_to_data
from board_app.model import MAX_BOARD_NUMBER, ObjectData
from board_app.snapping import SnapIndex


def bounded(value):
    return max(-MAX_BOARD_NUMBER, min(MAX_BOARD_NUMBER, value))


class Gesture:
    def __init__(self, view, event, item):
        self.view = view
        self.scene = view.scene()
        self.before = self.scene.document().objects
        self.position = self.current_position = event.position()
        self.pixel = self.position.toPoint()
        self.locked_axis = None
        self.modifiers = event.modifiers()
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
        if isinstance(self.item, (ImageItem, TextItem)):
            self.corner = self.item.corner_at(self.start, 5 / self.view.zoom)
            if self.corner:
                self.mode = "resize"
                self.original = item_to_data(self.item)
                self.item._resize_original_size = (self.item.boundingRect().width(), self.item.boundingRect().height())
                x, y = self.item.CORNERS[self.corner]
                rect = self.item.boundingRect()
                self.offset = self.item.mapToScene(QPointF(x * rect.width(), y * rect.height())) - self.start
                self.snap_index = SnapIndex([i.sceneBoundingRect() for i in self.scene.by_id.values()
                                            if i is not self.item])
                return
        if self.item is None:
            self.mode = "marquee"
            if not additive:
                self.scene.clearSelection()
            self.initial = set(self.scene.selectedItems())
            self.band = QRubberBand(QRubberBand.Shape.Rectangle, self.view.viewport())
            self.band.setStyleSheet('border: 1px solid #2553c7; background: transparent;')
            return
        self.mode = "move"
        self.start = self.last = self.view.viewportTransform().inverted()[0].map(self.position)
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

    def update(self, position, modifiers=Qt.KeyboardModifier.NoModifier):
        self.current_position = position
        self.modifiers = modifiers
        if self.mode == "move":
            if self.dragged or (position - self.position).manhattanLength() >= 3:
                self.dragged = True
                point = self.view.viewportTransform().inverted()[0].map(position)
                self.move(point - self.start, modifiers)
            return

        pixel = position.toPoint()
        point = self.view.mapToScene(pixel)
        if self.mode in ("brush", "highlighter"):
            delta = point - self.start
            pair = [bounded(delta.x()), bounded(delta.y())]
            if pair != self.points[-1]:
                self.points.append(pair)
                self.item.set_points(self.points, drawing=True)
        elif self.mode == "eraser":
            self.erase(point)
        elif self.mode == "resize":
            pointer = point + self.offset
            self.item.resize_from_corner(self.corner, pointer, self.original)
            guides = []
            if not modifiers & Qt.KeyboardModifier.ControlModifier and pixel != self.pixel:
                guides = (self.snap_text_resize(pointer) if isinstance(self.item, TextItem)
                          else self.snap_image_resize())
            self.view.set_guides(guides)
        elif self.mode == "marquee":
            rect = QRect(self.pixel, pixel).normalized()
            self.band.setGeometry(rect)
            self.band.setVisible(pixel != self.pixel)
            region = self.view.mapToScene(rect).boundingRect()
            hits = set(self.scene.items(region)) if pixel != self.pixel else set()
            for i in self.scene.by_id.values():
                i.setSelected(i in self.initial or i in hits)
        self.last = point

    def snap_text_resize(self, pointer):
        view = self.view
        grid_step = view.grid_step if view.grid_visible and view.grid_snap else None
        if grid_step is None and not view.object_snap:
            return []
        candidates = []
        # Resolve the width first because wrapping can change the minimum height.
        for axis, side in enumerate(self.item.CORNERS[self.corner]):
            if side == .5:
                continue
            bounds = self.item.sceneBoundingRect()
            candidate = self.snap_index.snap_resize_edge(
                bounds, axis, side, view.zoom, grid_step, view.object_snap,
                self.item.resize_size_limits(self.corner, axis),
            )
            edge = (bounds.left(), bounds.right()) if axis == 0 else (bounds.top(), bounds.bottom())
            target = edge[side] + candidate.delta
            if candidate.delta:
                if axis == 0:
                    pointer.setX(target)
                else:
                    pointer.setY(target)
                self.item.resize_from_corner(self.corner, pointer, self.original)
            candidates.append((axis, side, target, candidate))
        final = self.item.sceneBoundingRect()
        edges = ((final.left(), final.right()), (final.top(), final.bottom()))
        # Qt's text layout stores widths in 26.6 fixed point. The rendered
        # horizontal edge can differ from the requested width by one step.
        edge_tolerance = (1 / 64 + 1e-6, 1e-6)
        return [guide for axis, side, target, candidate in candidates
                if abs(edges[axis][side] - target) < edge_tolerance[axis]
                for guide in candidate.resize_guides(final, axis)]

    def snap_image_resize(self):
        bounds = self.item.sceneBoundingRect()
        sides = self.item.CORNERS[self.corner]
        span = max(bounds.width(), bounds.height())
        limits = tuple(limit / span - 1 for limit in self.item.resize_span_limits(self.corner, self.original))
        result = self.snap_index.snap_resize(bounds, sides, self.view.zoom,
            self.view.grid_snap and self.view.grid_visible, self.view.object_snap,
            self.view.grid_step, limits)
        edge = QPointF(bounds.right() if sides[0] else bounds.left(),
                       bounds.bottom() if sides[1] else bounds.top())
        target = edge + QPointF(result.dx, result.dy)
        self.item.resize_from_corner(self.corner, target, self.original)
        actual = self.item.sceneBoundingRect()
        final_edge = QPointF(actual.right() if sides[0] else actual.left(),
                             actual.bottom() if sides[1] else actual.top())
        return result.guides if (final_edge - target).manhattanLength() < 1e-6 else []

    def move(self, delta, modifiers=Qt.KeyboardModifier.NoModifier):
        view = self.view
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            if self.locked_axis is None:
                self.locked_axis = 1 if abs(delta.x()) >= abs(delta.y()) else 0
            delta = QPointF(delta.x(), 0) if self.locked_axis == 1 else QPointF(0, delta.y())
        else:
            self.locked_axis = None
        enabled = not modifiers & Qt.KeyboardModifier.ControlModifier
        result = self.snap_index.snap(self.bounds.translated(delta), view.zoom,
            enabled and view.grid_snap and view.grid_visible, enabled and view.object_snap,
            view.grid_step, self.locked_axis)
        dx = delta.x() + result.dx
        dy = delta.y() + result.dy
        xs = [p.x() for p in self.origins.values()]
        ys = [p.y() for p in self.origins.values()]
        limit = MAX_BOARD_NUMBER
        dx = max(-limit - min(xs), min(limit - max(xs), dx))
        dy = max(-limit - min(ys), min(limit - max(ys), dy))
        for item, origin in self.origins.items():
            item.setPos(origin + QPointF(dx, dy))
        view.set_guides(result.guides)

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
        self.view.set_guides([])
        if self.mode in ("brush", "highlighter"):
            self.item.finish_drawing()
        labels = {"move": "Перемещение", "resize": "Размер объекта", "eraser": "Ластик",
                  "brush": "Штрих", "highlighter": "Хайлайтер"}
        if self.mode in labels:
            self.view.commit(self.before, labels[self.mode])

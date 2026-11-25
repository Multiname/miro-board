"""Graphics view, editing sessions and board actions."""
from dataclasses import replace
import json
from time import perf_counter_ns
from uuid import uuid4
from math import ceil, expm1, floor, hypot, trunc, ulp
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QBuffer, QIODevice, QMimeData, QPointF, QRectF, QEvent, QLineF, Qt, QTimer, pyqtSignal
from PyQt6.QtCore import QSignalBlocker
from PyQt6.QtGui import QBrush, QColor, QPixmap, QTransform, QImageReader, QKeySequence, QPainter, QPen, QRegion, QUndoStack
from PyQt6.QtWidgets import QApplication, QGraphicsView, QMessageBox

from board_app.frame_monitor import FrameMonitor
from board_app.gestures import Gesture, bounded
from board_app.history import DocumentCommand
from board_app.items import ImageItem, StrokeItem, TextItem, item_to_data, make_item
from board_app.model import BoardDocument, ObjectData, MAX_BOARD_NUMBER, validate_settings
from board_app.scene import BoardScene
from board_app.storage import MAX_FILE_SIZE
from board_app.snapping import GRID_SUBDIVISIONS, visible_grid_layers, visible_grid_step
from board_app.icons import tool_cursor


OBJECT_MIME = "application/x-local-board-objects+json"
MIN_ZOOM = .1
PAN_RELEASE_WINDOW_MS = 100
PAN_DECAY_SECONDS = .2
PAN_MIN_SPEED = 25.
PAN_MAX_SPEED = 2600.


@lru_cache(maxsize=64)
def pan_grid_period(pitch):
    """Choose the most accurate bounded raster for whole major cells."""
    best = (1, min(512, max(1, round(pitch))))
    best_error = abs(best[1] - pitch)
    for count in range(1, floor(512.5 / pitch) + 1):
        period = count * pitch
        size = round(period)
        if not 1 <= size <= 512:
            continue
        error = abs(size - period)
        if error <= 8 * ulp(period):
            return count, size
        if error / count < best_error:
            best, best_error = (count, size), error / count
    return best


@lru_cache(maxsize=64)
def grid_zoom(nominal, dpr):
    """Choose the closest exact repeat within the same displayed percentage."""
    if nominal == MIN_ZOOM:
        return nominal
    layers = visible_grid_layers(nominal)
    unit = layers[0][0] * dpr
    pitch = nominal * unit
    count, size = pan_grid_period(pitch)
    if abs(count * pitch - size) <= 8 * ulp(count * pitch):
        return nominal
    label = f'{nominal:.0%}'
    low, high = max(MIN_ZOOM, nominal - .01), min(8., nominal + .01)
    best, distance = nominal, float('inf')
    for cells in range(1, floor(512 / (unit * low)) + 1):
        factor = cells * unit
        for pixels in range(max(1, ceil(low * factor)), min(512, floor(high * factor)) + 1):
            candidate = pixels / factor
            delta = abs(candidate - nominal)
            if (delta < distance and f'{candidate:.0%}' == label
                    and visible_grid_layers(candidate) == layers):
                best, distance = candidate, delta
    return best


class BoardView(QGraphicsView):
    viewportMoved = pyqtSignal()
    panningChanged = pyqtSignal(bool)
    editingTextChanged = pyqtSignal()
    toolChanged = pyqtSignal(str)
    zoomChanged = pyqtSignal(float)
    importRequested = pyqtSignal()

    def __init__(self, parent=None, scene=None):
        super().__init__(parent)
        self.setScene(scene if scene is not None else BoardScene(self))
        self.undo_stack = QUndoStack(self)
        self.scene().documentResetting.connect(self._reset)
        self.nominal_zoom = 1.0
        self._grid_tile_key = None
        self._rounded_grid_drawn = False
        self._grid_stationary = False
        self._grid_frame_transform = None
        self._grid_frame_timer = QTimer(self)
        self._grid_frame_timer.setSingleShot(True)
        self._grid_frame_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._grid_frame_timer.timeout.connect(lambda: self.viewport().update(0, 0, 1, 1))
        self.tool = "select"
        self._grid_visible = self.grid_snap = self.object_snap = True
        self.guides = []
        self._gesture = self._editor = self._pan = None
        self._pan_sample_time = 0
        self._pan_sample_delta = QPointF()
        self._pan_velocity = QPointF()
        self._pan_frame_time = 0
        self._pan_frame_period = 0.
        self._pan_frame_deadline = 0.
        self._pan_pixel_remainder = QPointF()
        self._pan_content_bounds = None
        self._pan_timer = QTimer(self)
        self._pan_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._pan_timer.timeout.connect(self._advance_pan)
        self._batching_scroll = False
        self._pan_remainder = QPointF()
        self._pointer = None
        self._frame_monitor = None
        self.setMouseTracking(True)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setTransformationAnchor(self.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(self.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor("#ffffff"))
        self.centerOn(0, 0)
        self.scene().documentChanged.connect(self._constrain_camera)

    @property
    def text_style(self):
        return self.scene().settings["text"]

    @property
    def stroke_styles(self):
        return {mode: self.scene().settings[mode] for mode in ("brush", "highlighter")}

    @property
    def zoom(self):
        return self.transform().m11()

    @property
    def grid_visible(self):
        return self._grid_visible

    @grid_visible.setter
    def grid_visible(self, visible):
        if visible != self._grid_visible:
            self._grid_visible = visible
            self._update_grid_cache_mode()
            self.resetCachedContent()
            self.viewport().update()

    @property
    def grid_step(self):
        return visible_grid_step(self.zoom)

    def set_guides(self, guides):
        if guides == self.guides:
            return
        transform = self.viewportTransform()
        dirty = QRegion()
        for line in (*self.guides, *guides):
            line = transform.map(line)
            bounds = QRectF(line.p1(), line.p2()).normalized().adjusted(-2, -2, 2, 2)
            dirty += bounds.toAlignedRect()
        self.guides = guides
        self.viewport().update(dirty)

    def _reset(self):
        self.finish_interaction()
        self.hide_tool_cursor()
        self.undo_stack.clear()

    def set_tool(self, tool):
        if tool not in ("select", "text", "brush", "highlighter", "eraser"):
            raise ValueError("Неизвестный инструмент.")
        self.finish_interaction()
        previous_ring = self._cursor_ring()
        self.tool = tool
        self._update_cursor()
        self._update_cursor_ring(previous_ring)
        self.toolChanged.emit(tool)

    def top_z(self):
        return min(MAX_BOARD_NUMBER, 1 + max((i.zValue() for i in self.scene().by_id.values()), default=-1))

    def commit(self, before, label):
        after = self.scene().document().objects
        if before != after:
            self.undo_stack.push(DocumentCommand(self.scene(), before, after, label))

    @property
    def gesture_active(self):
        return self._gesture is not None

    @property
    def panning(self):
        return self._pan is not None or self._pan_timer.isActive()

    def finish_interaction(self):
        self._finish_pan()
        if self._gesture is not None:
            self._gesture.finish()
            self._gesture = None
        if self._editor is not None:
            self._editor.end_edit()

    def _edit(self, item, before, new=False):
        self.scene().clearSelection()
        item.setSelected(True)
        self._editor = item
        changed = self.editingTextChanged.emit

        def finished():
            item.document().contentsChanged.disconnect(changed)
            self._editor = None
            item.edit_finished.disconnect(finished)
            if new and not item.toPlainText():
                self.scene().remove(item)
                changed()
            self.commit(before, "Ввод текста")
            changed()
        item.edit_finished.connect(finished)
        item.begin_edit()
        item.document().contentsChanged.connect(changed)
        changed()

    def undo(self):
        if self._editor is not None:
            self._editor.document().undo()
        else:
            self.finish_interaction()
            self.undo_stack.undo()

    def redo(self):
        if self._editor is not None:
            self._editor.document().redo()
        else:
            self.finish_interaction()
            self.undo_stack.redo()

    def _hit(self, pixel):
        point = self.mapToScene(pixel)
        for item in self.scene().selectedItems():
            if isinstance(item, (ImageItem, TextItem)) and item.corner_at(point, 5 / self.zoom):
                return item
        if self.tool == "select":
            for candidate in self.scene().items():
                if candidate.parentItem() is None and candidate.boundingRect().contains(candidate.mapFromScene(point)):
                    return candidate
        item = self.itemAt(pixel)
        while item is not None and item.parentItem() is not None:
            item = item.parentItem()
        return item

    def mousePressEvent(self, event):
        pixel = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton:
            already_panning = self.panning
            self._pan_timer.stop()
            self.hide_tool_cursor()
            self._pan = event.position()
            self._pan_sample_time = event.timestamp()
            self._pan_sample_delta = QPointF()
            self._pan_velocity = QPointF()
            self._grid_stationary = False
            self._update_grid_cache_mode()
            if not self.viewport().devicePixelRatioF().is_integer():
                self.viewport().update()
            if not already_panning:
                self.panningChanged.emit(True)
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        self._finish_pan()
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        self._set_pointer(event.position())
        item = self._hit(pixel)
        if self._editor is not None and item is self._editor:
            return super().mousePressEvent(event)
        self.finish_interaction()
        if self.tool != 'select':
            self.scene().clearSelection()
        if self.tool == "text":
            before = self.scene().document().objects
            point = self.mapToScene(pixel)
            item = self.scene().insert(ObjectData(kind="text", x=bounded(point.x()), y=bounded(point.y()),
                z=self.top_z(), payload=dict(self.text_style, text="")))
            self.set_tool("select")
            self._edit(item, before, new=True)
        elif (self.tool == 'select' and isinstance(item, TextItem) and item.isSelected()
              and not event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
              and not item.corner_at(self.mapToScene(pixel), 5 / self.zoom)
              and item.document().documentLayout().hitTest(
                  item.mapFromScene(self.mapToScene(pixel)), Qt.HitTestAccuracy.ExactHit) >= 0):
            # Keep the press in object mode until release distinguishes a
            # click from dragging. An active editor still receives Qt events.
            self._gesture = Gesture(self, event, item)
            self._gesture.edit_on_click = True
        else:
            self._gesture = Gesture(self, event, item)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        if self._pan_timer.isActive():
            self._finish_pan()
        item = self._hit(event.position().toPoint())
        if self.tool == "select" and isinstance(item, TextItem) and event.button() == Qt.MouseButton.LeftButton:
            corner = item.corner_at(self.mapToScene(event.position().toPoint()), 5 / self.zoom)
            if corner:
                self.finish_interaction()
                before = self.scene().document().objects
                item.fit_frame(height=corner not in ('left', 'right'))
                self.commit(before, 'Оптимизация рамки текста')
                event.accept()
                return
            if self._editor is not item:
                self.finish_interaction()
                self._edit(item, self.scene().document().objects)
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        position = event.position()
        pixel = position.toPoint()
        if self._gesture is None and self._pan is None and self.viewport().childAt(pixel) is not None:
            self.hide_tool_cursor()
            event.accept()
            return
        if self._pan is not None:
            self._pan_to(position, event.timestamp())
        elif self._pan_timer.isActive():
            self._set_pointer(position)
        else:
            self._set_pointer(position)
            if self._gesture is not None:
                self._gesture.update(position, event.modifiers())
            elif self.tool not in ("brush", "highlighter"):
                super().mouseMoveEvent(event)
                self._update_cursor(pixel)
                return
        event.accept()

    def _pan_to(self, position, timestamp=0):
        delta = position - self._pan
        self._pan = position
        if delta.isNull():
            return
        start = self.viewportTransform().map(QPointF()) if timestamp else None
        self._move_pan(self._limit_camera_delta(delta))
        if timestamp:
            self._pan_sample_delta += self.viewportTransform().map(QPointF()) - start
            elapsed = timestamp - self._pan_sample_time
            # Several mouse events can share a timestamp on the same input tick.
            if elapsed:
                self._pan_velocity = (self._pan_sample_delta * (1000 / elapsed)
                                      if 0 < elapsed < PAN_RELEASE_WINDOW_MS else QPointF())
                self._pan_sample_time = timestamp
                self._pan_sample_delta = QPointF()

    def _move_pan(self, delta):
        if delta.isNull():
            return
        if self._grid_stationary:
            self._grid_stationary = False
            self._update_grid_cache_mode()
            if not self.viewport().devicePixelRatioF().is_integer():
                self.viewport().update()
        self._move_camera(delta)

    def _release_pan(self, event):
        position = event.position()
        timestamp = event.timestamp()
        self._pan_to(position, timestamp)
        self._set_pointer(position if self.viewport().rect().contains(position.toPoint()) else None)
        speed = hypot(self._pan_velocity.x(), self._pan_velocity.y())
        if (timestamp and 0 <= timestamp - self._pan_sample_time < PAN_RELEASE_WINDOW_MS
                and speed >= PAN_MIN_SPEED):
            self._pan_velocity *= min(1., PAN_MAX_SPEED / speed)
            self._grid_frame_timer.stop()
            self._pan_pixel_remainder = QPointF()
            self._pan_frame_time = perf_counter_ns()
            self._pan_refresh_hz = self.screen().refreshRate() or 60
            self._pan_frame_period = self._coast_period()
            self._pan_frame_deadline = self._pan_frame_time + self._pan_frame_period
            self._schedule_pan_frame(self._pan_frame_time)
            self._pan = None
            self._update_cursor()
        else:
            self._finish_pan()

    def _coast_period(self):
        # The timer is independent of presentation. Give the compositor a
        # second opportunity while the camera can move a pixel per refresh.
        speed = max(abs(self._pan_velocity.x()), abs(self._pan_velocity.y()))
        fast = speed * self.viewport().devicePixelRatioF() >= self._pan_refresh_hz
        return 1_000_000_000 / (self._pan_refresh_hz * (2 if fast else 1))

    def _schedule_pan_frame(self, now):
        # Round each deadline's remaining delay, rather than rounding the
        # period up on every frame (e.g. 5.56 ms at 180 Hz).
        self._pan_timer.start(max(1, round((self._pan_frame_deadline - now) / 1_000_000)))

    def _advance_pan(self):
        now = perf_counter_ns()
        elapsed = (now - self._pan_frame_time) / 1_000_000_000
        self._pan_frame_time = now
        # Integrate the exponential decay over the measured frame interval.
        lost = -expm1(-elapsed / PAN_DECAY_SECONDS)
        step = self._pan_pixel_remainder + self._pan_velocity * (PAN_DECAY_SECONDS * lost)
        bounded = self._limit_camera_delta(step)
        hit_x = bounded.x() != step.x()
        hit_y = bounded.y() != step.y()
        ratio = self.viewport().devicePixelRatioF()
        # Physical-pixel steps preserve the release phase for stroke rasters.
        # Round toward zero to stay inside the bounds. At a hit use the exact
        # edge instead, even if it is less than one physical pixel away.
        delta = QPointF(bounded.x() if hit_x else trunc(bounded.x() * ratio) / ratio,
                        bounded.y() if hit_y else trunc(bounded.y() * ratio) / ratio)
        self._pan_pixel_remainder = bounded - delta
        self._move_pan(delta)
        self._pan_velocity *= 1 - lost
        if hit_x:
            self._pan_velocity.setX(0)
        if hit_y:
            self._pan_velocity.setY(0)
        if hypot(self._pan_velocity.x(), self._pan_velocity.y()) < PAN_MIN_SPEED:
            self._finish_pan()
        elif self._pan_timer.isActive():
            now = perf_counter_ns()
            self._pan_frame_period = self._coast_period()
            missed = floor((now - self._pan_frame_deadline) / self._pan_frame_period)
            self._pan_frame_deadline += max(1, missed + 1) * self._pan_frame_period
            self._schedule_pan_frame(now)

    def _finish_pan(self):
        if not self.panning:
            return
        self._pan_timer.stop()
        self._pan = None
        self._pan_content_bounds = None
        self._grid_frame_timer.stop()
        self._grid_frame_transform = None
        self._update_grid_cache_mode()
        if self._rounded_grid_drawn:
            self._rounded_grid_drawn = False
            self.viewport().update()
        self.panningChanged.emit(False)
        self._update_cursor(self._pointer.toPoint() if self._pointer is not None else None)
        self._update_cursor_ring(QRectF())

    def _limit_camera_delta(self, delta):
        scene = self.scene()
        viewport = self.viewport()
        transform = self.viewportTransform()
        if not scene.by_id:
            # Fix the travel range in scene units using the viewport at minimum zoom.
            half_width = viewport.width() / 2
            half_height = viewport.height() / 2
            zoom_ratio = self.zoom / MIN_ZOOM
            limit_x = max(0., half_width - 1) * zoom_ratio
            limit_y = max(0., half_height - 1) * zoom_ratio
            offset = transform.map(QPointF()) - QPointF(half_width, half_height)
            return QPointF(
                min(limit_x - offset.x(), max(-limit_x - offset.x(), delta.x())),
                min(limit_y - offset.y(), max(-limit_y - offset.y(), delta.y())),
            )
        content = self._pan_content_bounds
        if content is None:
            content = QRectF()
            for item in scene.by_id.values():
                content = content.united(item.sceneBoundingRect())
            if self.panning:
                self._pan_content_bounds = content
        bounds = transform.mapRect(content)
        # Keep a strip on each axis, even when an object projects to less
        # than one logical pixel at the current zoom.
        overlap_x = min(1., bounds.width() / 2)
        overlap_y = min(1., bounds.height() / 2)
        return QPointF(
            min(viewport.width() - overlap_x - bounds.left(),
                max(overlap_x - bounds.right(), delta.x())),
            min(viewport.height() - overlap_y - bounds.top(),
                max(overlap_y - bounds.bottom(), delta.y())),
        )

    def _constrain_camera(self):
        self._pan_content_bounds = None
        delta = self._limit_camera_delta(QPointF())
        if not delta.isNull():
            self._move_camera(delta)

    def _move_camera(self, delta):
        # Whole-pixel mouse input can scroll the existing viewport directly.
        # Fractional input needs a transform anyway. Batch the scrollbar
        # transfers so most such events only move the camera once.
        horizontal, vertical = self.horizontalScrollBar(), self.verticalScrollBar()
        whole = delta.toPoint()
        if QPointF(whole) == delta:
            x, y = horizontal.value(), vertical.value()
            # Qt calls scrollContentsBy synchronously for each changed bar.
            diagonal = bool(whole.x() and whole.y())
            self._batching_scroll = diagonal
            try:
                horizontal.setValue(x - whole.x())
                vertical.setValue(y - whole.y())
            finally:
                self._batching_scroll = False
            if diagonal:
                dx, dy = x - horizontal.value(), y - vertical.value()
                if dx or dy:
                    self.scrollContentsBy(dx, dy)
            return
        accumulated = self._pan_remainder + delta
        block = 64
        whole = (accumulated / block).toPoint() * block
        remainder = accumulated - QPointF(whole)
        adjustment = remainder - self._pan_remainder
        self._pan_remainder = remainder
        if whole.x():
            horizontal.setValue(horizontal.value() - whole.x())
        if whole.y():
            vertical.setValue(vertical.value() - whole.y())
        self.translate(adjustment.x() / self.zoom, adjustment.y() / self.zoom)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            if self._pan is not None:
                self._release_pan(event)
        elif event.button() == Qt.MouseButton.LeftButton and self._gesture is not None:
            self._set_pointer(event.position())
            gesture = self._gesture
            gesture.update(event.position(), event.modifiers())
            gesture.finish()
            self._gesture = None
            if getattr(gesture, 'edit_on_click', False) and not gesture.dragged:
                item = gesture.item
                self._edit(item, self.scene().document().objects)
                position = item.document().documentLayout().hitTest(
                    item.mapFromScene(self.mapToScene(event.position().toPoint())),
                    Qt.HitTestAccuracy.FuzzyHit)
                cursor = item.textCursor()
                cursor.setPosition(max(0, position))
                item.setTextCursor(cursor)
        else:
            return super().mouseReleaseEvent(event)
        event.accept()

    def wheelEvent(self, event):
        self._finish_pan()
        pixel = event.position().toPoint()
        before = self.mapToScene(pixel)
        steps = max(-32, min(32, event.angleDelta().y() / 120))
        target = self._zoom_target(self.nominal_zoom * 1.2 ** steps)
        ratio = target / self.zoom
        self.scale(ratio, ratio)
        after = self.mapToScene(pixel)
        self.translate(after.x() - before.x(), after.y() - before.y())
        self._constrain_camera()
        self._update_grid_cache_mode()
        self.zoomChanged.emit(self.zoom)
        self.viewport().update()
        event.accept()

    def _zoom_target(self, target):
        self.nominal_zoom = min(8, max(MIN_ZOOM, target))
        return grid_zoom(self.nominal_zoom, self.viewport().devicePixelRatioF())

    def set_zoom(self, target):
        self._finish_pan()
        target = self._zoom_target(target)
        # Use the geometric viewport centre; QRect.center() rounds toward
        # the top-left and introduces cumulative drift between zoom stops.
        center = self.mapToScene(self.viewport().rect()).boundingRect().center()
        self.scale(target / self.zoom, target / self.zoom)
        self.centerOn(center)
        self._constrain_camera()
        self._update_grid_cache_mode()
        self.zoomChanged.emit(self.zoom)
        self.viewport().update()

    @staticmethod
    def _can_tile_grid(layers, scale):
        pitch = layers[-1][0] * scale
        nearest = round(pitch)
        return (nearest > 0 and abs(pitch - nearest) <= 8 * ulp(pitch)
                and round(layers[0][0] * scale) <= 512)

    def _update_grid_cache_mode(self):
        ratio = self.viewport().devicePixelRatioF()
        layers = visible_grid_layers(self.zoom)
        cache_lines = (self.grid_visible and ratio.is_integer()
                       and not self._can_tile_grid(layers, self.zoom * ratio))
        if self.panning and not self._grid_stationary:
            cache_lines = False
        mode = self.CacheModeFlag.CacheBackground if cache_lines else self.CacheModeFlag.CacheNone
        self.setCacheMode(mode)

    def event(self, event):
        if event.type() in (QEvent.Type.Hide, QEvent.Type.WindowDeactivate):
            self._finish_pan()
        if event.type() in (QEvent.Type.Show, QEvent.Type.DevicePixelRatioChange):
            self._update_grid_cache_mode()
            if event.type() == QEvent.Type.DevicePixelRatioChange:
                self.set_zoom(self.nominal_zoom)
                self.resetCachedContent()
        if event.type() == QEvent.Type.ShortcutOverride and getattr(self, "_editor", None) is not None:
            if (event.matches(QKeySequence.StandardKey.Undo) or event.matches(QKeySequence.StandardKey.Redo)
                    or event.matches(QKeySequence.StandardKey.Copy) or event.matches(QKeySequence.StandardKey.Paste)
                    or event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Escape)):
                event.accept()
                return True
        return super().event(event)

    def scrollContentsBy(self, dx, dy):
        if self._batching_scroll:
            return
        # QGraphicsView scrolls viewport children along with the scene. Restore
        # viewport overlays synchronously, before the next paint.
        super().scrollContentsBy(dx, dy)
        if getattr(self, "_pointer", None) is not None:
            ring = self._cursor_ring()
            if not ring.isEmpty():
                self._update_cursor_ring(ring.translated(dx, dy))
        self.viewportMoved.emit()

    def _position_frame_monitor(self):
        panel = self._frame_monitor
        viewport = self.viewport().geometry()
        panel.move(viewport.x() + viewport.width() - panel.width() - 10, viewport.y() + 10)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._constrain_camera()
        if self._frame_monitor is not None:
            self._position_frame_monitor()

    def paintEvent(self, event):
        if self._pan is not None:
            camera = self.viewportTransform()
            if self._rounded_grid_drawn and camera == self._grid_frame_transform:
                self._grid_stationary = True
                self._rounded_grid_drawn = False
                self._grid_frame_timer.stop()
                self._update_grid_cache_mode()
                self.viewport().update()
            self._grid_frame_transform = camera
        panel = self._frame_monitor
        if panel is None or not panel.isVisible():
            return super().paintEvent(event)

        started = perf_counter_ns()
        super().paintEvent(event)
        prep_ms = (perf_counter_ns() - started) / 1_000_000
        panel.record_frame(started, prep_ms)

    def _toggle_frame_monitor(self):
        if self._frame_monitor is None:
            self._frame_monitor = FrameMonitor(self)
        panel = self._frame_monitor
        panel.samples.clear()
        enabled = panel.isHidden()
        if not enabled:
            panel.refresh.stop()
            panel.hide()
        else:
            self._position_frame_monitor()
            panel.show()
            panel.raise_()
            panel.refresh.start()
        self.viewport().setProperty('showStrokeCacheBounds', enabled)
        self.viewport().update()

    def keyPressEvent(self, event):
        physical = {0x2f: Qt.Key.Key_V, 0x14: Qt.Key.Key_T, 0x30: Qt.Key.Key_B,
                    0x23: Qt.Key.Key_H, 0x12: Qt.Key.Key_E, 0x17: Qt.Key.Key_I,
                    0x20: Qt.Key.Key_D, 0x1e: Qt.Key.Key_A}
        key = physical.get(event.nativeScanCode(), event.key())
        if self._update_gesture_modifiers(event, True):
            return
        if event.key() == Qt.Key.Key_Escape:
            self.set_tool("select")
            self.scene().clearSelection()
        elif self._editor is not None:
            return super().keyPressEvent(event)
        elif key == Qt.Key.Key_A and event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if not event.isAutoRepeat():
                self.set_tool("select")
                scene = self.scene()
                unselected = [item for item in scene.by_id.values() if not item.isSelected()]
                if unselected:
                    with QSignalBlocker(scene):
                        for item in unselected:
                            item.setSelected(True)
                    scene.selectionChanged.emit()
        elif event.modifiers() == Qt.KeyboardModifier.NoModifier and key == Qt.Key.Key_D:
            if not event.isAutoRepeat():
                self._toggle_frame_monitor()
        elif event.modifiers() == Qt.KeyboardModifier.NoModifier and key in (
                Qt.Key.Key_V, Qt.Key.Key_T, Qt.Key.Key_B, Qt.Key.Key_H, Qt.Key.Key_E, Qt.Key.Key_I):
            tool = {Qt.Key.Key_V: 'select', Qt.Key.Key_T: 'text', Qt.Key.Key_B: 'brush',
                    Qt.Key.Key_H: 'highlighter', Qt.Key.Key_E: 'eraser'}.get(key)
            if tool:
                self.set_tool(tool)
            else:
                self.importRequested.emit()
        elif event.matches(QKeySequence.StandardKey.Copy):
            self.copy_selected()
        elif event.matches(QKeySequence.StandardKey.Paste):
            self.paste_clipboard()
        elif event.key() == Qt.Key.Key_Delete:
            self.delete_selected()
        elif event.matches(QKeySequence.StandardKey.Undo):
            self.undo()
        elif event.matches(QKeySequence.StandardKey.Redo):
            self.redo()
        else:
            super().keyPressEvent(event)
            self._constrain_camera()
            return
        event.accept()

    def _update_gesture_modifiers(self, event, pressed):
        modifier = {Qt.Key.Key_Shift: Qt.KeyboardModifier.ShiftModifier,
                    Qt.Key.Key_Control: Qt.KeyboardModifier.ControlModifier}.get(event.key())
        if self._gesture is None or modifier is None:
            return False
        modifiers = self._gesture.modifiers
        modifiers = modifiers | modifier if pressed else modifiers & ~modifier
        self._gesture.update(self._gesture.current_position, modifiers)
        event.accept()
        return True

    def keyReleaseEvent(self, event):
        if not self._update_gesture_modifiers(event, False):
            super().keyReleaseEvent(event)

    def apply_style(self, properties):
        if self._gesture is not None:
            self.finish_interaction()
        snapshot = self.scene().document()
        settings = snapshot.settings
        before = snapshot.objects
        text_props = {k: v for k, v in properties.items() if k in self.text_style}
        stroke_props = {k: v for k, v in properties.items() if k in ("color", "width", "mode")}
        selected = self.scene().selectedItems()
        text_targets = []
        if self.tool in ("select", "text"):
            text_targets = [item for item in selected if isinstance(item, TextItem)]
        stroke_targets = [i for i in selected if isinstance(i, StrokeItem) and self.tool == "select"]
        staged = []
        if self.tool == "text" or text_targets:
            settings['text'].update(text_props)
        if self.tool in self.stroke_styles:
            settings[self.tool].update({k: v for k, v in stroke_props.items() if k != 'mode'})
        for item in text_targets + stroke_targets:
            obj = item_to_data(item)
            obj.payload.update(text_props if isinstance(item, TextItem) else stroke_props)
            staged.append(obj)
        # Validate both the object changes and defaults before mutating either.
        BoardDocument(staged).to_dict()
        for item in stroke_targets:
            target_mode = stroke_props.get('mode', item.payload()['mode'])
            settings[target_mode].update({k: v for k, v in stroke_props.items() if k != 'mode'})
        settings = validate_settings(settings)
        settings_changed = settings != self.scene().settings
        previous_ring = self._cursor_ring()
        self.scene().settings = settings
        if staged:
            if self._editor is not None and text_targets == [self._editor] and not stroke_targets:
                self._editor.set_format(**text_props)
                self.scene().documentChanged.emit()
                return
            changes = {obj.id: obj for obj in staged}
            after = [changes.get(obj.id, obj) for obj in before]
            if before != after:
                self.undo_stack.push(DocumentCommand(self.scene(), before, after, "Оформление"))
        if settings_changed:
            self.scene().documentChanged.emit()
            self._update_cursor_ring(previous_ring)

    def _update_cursor(self, pixel=None):
        shape = Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor
        if self.tool == 'text':
            shape = Qt.CursorShape.IBeamCursor
        elif self.tool == 'eraser':
            shape = tool_cursor('eraser')
        elif self.tool in ("brush", "highlighter"):
            shape = tool_cursor('pencil')
        elif self.tool == "select" and pixel is not None:
            item = self._hit(pixel)
            if isinstance(item, (ImageItem, TextItem)):
                corner = item.corner_at(self.mapToScene(pixel), 5 / self.zoom)
                if corner in ('left', 'right'):
                    shape = Qt.CursorShape.SizeHorCursor
                elif corner:
                    shape = (Qt.CursorShape.SizeFDiagCursor if corner in ('top_left', 'bottom_right')
                             else Qt.CursorShape.SizeBDiagCursor)
        self.viewport().setCursor(shape)

    def _cursor_ring(self):
        if self._pointer is None or self.panning or self.tool not in ("brush", "highlighter"):
            return QRectF()
        diameter = self.scene().settings[self.tool]['width'] * self.zoom
        rect = QRectF(0, 0, diameter, diameter)
        rect.moveCenter(self._pointer)
        return rect

    def _update_cursor_ring(self, previous):
        current = self._cursor_ring()
        if previous != current:
            dirty = QRegion()
            for rect in (previous, current):
                if not rect.isEmpty():
                    # Include the outer pen and antialiasing around the ring.
                    dirty += rect.adjusted(-3, -3, 3, 3).toAlignedRect()
            self.viewport().update(dirty)

    def _set_pointer(self, position):
        previous = self._cursor_ring()
        self._pointer = position
        self._update_cursor_ring(previous)

    def hide_tool_cursor(self):
        self._set_pointer(None)

    def leaveEvent(self, event):
        self.hide_tool_cursor()
        super().leaveEvent(event)

    def copy_selected(self):
        if self._editor is not None:
            text = self._editor.textCursor().selectedText().replace('\u2029', '\n')
            if text:
                QApplication.clipboard().setText(text)
            return
        self.finish_interaction()
        objects = [item_to_data(item) for item in reversed(self.scene().items())
                   if item.parentItem() is None and item.isSelected()]
        if not objects:
            return
        objects.sort(key=lambda obj: obj.z)
        mime = QMimeData()
        mime.setData(OBJECT_MIME, json.dumps(BoardDocument(objects).to_dict(), ensure_ascii=False).encode('utf-8'))
        texts = [obj.payload['text'] for obj in objects if obj.kind == 'text']
        if texts:
            mime.setText('\n'.join(texts))
        QApplication.clipboard().setMimeData(mime)

    def _clipboard_image(self, mime):
        image = QApplication.clipboard().image()
        if not image.isNull():
            return image

        paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        text = mime.text().strip()
        if text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
        if text and '\n' not in text and '\r' not in text and Path(text).is_absolute():
            paths.append(text)
        for path in paths:
            image = QImageReader(path).read()
            if not image.isNull():
                break
        return image

    def paste_clipboard(self):
        mime = QApplication.clipboard().mimeData()
        if mime is None:
            return
        if self._editor is not None and not mime.hasImage():
            cursor = self._editor.textCursor()
            cursor.insertText(mime.text())
            self._editor.setTextCursor(cursor)
            return
        self.finish_interaction()
        center = self.mapToScene(self.viewport().rect().center())
        try:
            if mime.hasFormat(OBJECT_MIME):
                raw = bytes(mime.data(OBJECT_MIME))
                if len(raw) > MAX_FILE_SIZE:
                    raise ValueError('Содержимое буфера слишком велико.')
                source = BoardDocument.from_dict(json.loads(raw.decode('utf-8'))).objects
                if not source:
                    return
                bounds = None
                for obj in source:
                    rect = make_item(obj).sceneBoundingRect()
                    bounds = rect if bounds is None else bounds.united(rect)
                delta = center - bounds.center()
                # Preserve group geometry even at the document coordinate limits.
                dx = max(-MAX_BOARD_NUMBER - min(o.x for o in source), min(MAX_BOARD_NUMBER - max(o.x for o in source), delta.x()))
                dy = max(-MAX_BOARD_NUMBER - min(o.y for o in source), min(MAX_BOARD_NUMBER - max(o.y for o in source), delta.y()))
                base_z = self.top_z()
                step = min(1, (MAX_BOARD_NUMBER - base_z) / max(1, len(source)))
                objects = [replace(obj, id=str(uuid4()), x=obj.x + dx, y=obj.y + dy, z=base_z + index * step)
                           for index, obj in enumerate(source)]
            else:
                image = self._clipboard_image(mime)
                if image.isNull():
                    if not mime.hasText() or not mime.text():
                        return
                    objects = [ObjectData('text', x=bounded(center.x()), y=bounded(center.y()), z=self.top_z(),
                                          payload=dict(self.text_style, text=mime.text()))]
                else:
                    buffer = QBuffer()
                    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
                    if not image.save(buffer, 'PNG'):
                        raise ValueError('Не удалось прочитать изображение из буфера.')
                    objects = [ObjectData('image', x=bounded(center.x() - image.width() / 2),
                        y=bounded(center.y() - image.height() / 2), z=self.top_z(),
                        payload=dict(data=bytes(buffer.data()), width=image.width(), height=image.height()))]
            data = BoardDocument(objects).to_dict()
            if len(json.dumps(data).encode('utf-8')) > MAX_FILE_SIZE:
                raise ValueError('Содержимое буфера слишком велико.')
            self.set_tool('select')
            self.scene().clearSelection()
            self.undo_stack.push(DocumentCommand(self.scene(), [], objects, 'Вставка'))
            for obj in objects:
                self.scene().by_id[obj.id].setSelected(True)
        except (ValueError, UnicodeError, RecursionError) as exc:
            QMessageBox.warning(self, 'Не удалось вставить', str(exc))

    def add_image(self, path: Path):
        self.finish_interaction()
        path = Path(path)
        if path.stat().st_size > MAX_FILE_SIZE * 3 // 4:
            raise ValueError("Изображение слишком велико для файла доски.")
        data = path.read_bytes()
        size = QImageReader(str(path)).size()
        if size.isEmpty():
            raise ValueError("Не удалось определить размер изображения.")
        center = self.mapToScene(self.viewport().rect().center())
        obj = ObjectData("image", x=bounded(center.x() - size.width() / 2),
                         y=bounded(center.y() - size.height() / 2), z=self.top_z(),
                         payload=dict(data=data, width=size.width(), height=size.height()))
        BoardDocument([obj]).to_dict()
        self.scene().clearSelection()
        self.undo_stack.push(DocumentCommand(self.scene(), [], [obj], "Добавление изображения"))
        self.scene().by_id[obj.id].setSelected(True)

    def delete_selected(self):
        self.finish_interaction()
        objects = [item_to_data(item) for item in self.scene().selectedItems()]
        if objects:
            self.undo_stack.push(DocumentCommand(self.scene(), objects, [], "Удаление"))

    def change_layer(self, front):
        self.finish_interaction()
        selected = set(self.scene().selectedItems())
        if not selected:
            return
        before = self.scene().document().objects
        order = sorted(before, key=lambda o: o.z)
        chosen = [o for o in order if self.scene().by_id[o.id] in selected]
        other = [o for o in order if self.scene().by_id[o.id] not in selected]
        desired = other + chosen if front else chosen + other
        if desired == order:
            return

        step = min(1, MAX_BOARD_NUMBER / max(1, len(order)))
        after = [replace(o, z=index * step) for index, o in enumerate(desired)]
        self.undo_stack.push(DocumentCommand(self.scene(), before, after, "Порядок слоёв"))

    def _pan_grid_period(self, layers, scale):
        return pan_grid_period(layers[0][0] * scale)

    def _tile_brush(self, layers, scale, count, size):
        key = layers, scale, count, size
        if self._grid_tile_key != key:
            tile = QPixmap(size, size)
            tile.fill(Qt.GlobalColor.white)
            pattern = QPainter(tile)
            for step, contrast in reversed(layers):
                shade = 255 - contrast
                pattern.setPen(QColor(shade, shade, shade))
                lines = count * round(layers[0][0] / step)
                for index in range(lines):
                    n = floor(index * size / lines + .5)
                    pattern.drawLine(n, 0, n, size - 1)
                    pattern.drawLine(0, n, size - 1, n)
            pattern.end()
            self._grid_brush = QBrush(tile)
            # Preserve the scene period even far from the origin.
            units_per_pixel = count * layers[0][0] / size
            self._grid_brush.setTransform(QTransform.fromScale(units_per_pixel, units_per_pixel))
            self._grid_tile_key = key
        return self._grid_brush

    def drawBackground(self, painter, rect):
        layers = visible_grid_layers(self.zoom)
        transform = painter.deviceTransform()
        scale = transform.m11()
        moving = self.panning and not self._grid_stationary
        period = None
        integral = self._can_tile_grid(layers, scale)
        if (self.grid_visible and scale > 0 and scale == transform.m22()
                and transform.type().value <= QTransform.TransformationType.TxScale.value):
            if integral:
                period = (1, round(layers[0][0] * scale))
            elif moving:
                period = self._pan_grid_period(layers, scale)
        dx, dy = transform.dx(), transform.dy()
        if period and (moving or (dx.is_integer() and dy.is_integer())):
            brush = self._tile_brush(layers, scale, *period)
            if moving and (not integral or not (dx.is_integer() and dy.is_integer())):
                self._rounded_grid_drawn = True
                if self._pan is not None and not self._grid_frame_timer.isActive():
                    hz = self.screen().refreshRate() or 60
                    self._grid_frame_timer.start(max(1, round(1000 / hz)))
            if not (dx.is_integer() and dy.is_integer()):
                self._rounded_grid_drawn = True
                painter.save()
                painter.setBrushOrigin(QPointF((floor(dx + .5) - dx) / scale,
                                               (floor(dy + .5) - dy) / scale))
                painter.fillRect(rect, brush)
                painter.restore()
            else:
                painter.fillRect(rect, brush)
            return
        super().drawBackground(painter, rect)
        if not self.grid_visible:
            return
        painter.save()
        # A cosmetic, aliased pen keeps even the faintest grid lines visible
        # when their scene positions fall between screen pixels.
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        left, top, right, bottom = rect.getCoords()
        # Use solid shades on the white canvas and let darker lines cover
        # lighter ones at crossings, avoiding per-pixel alpha blending.
        for level in reversed(range(len(layers))):
            step, contrast = layers[level]
            shade = 255 - contrast
            pen = QPen(QColor(shade, shade, shade))
            pen.setCosmetic(True)
            painter.setPen(pen)
            xs = (i * step for i in range(ceil(left / step), floor(right / step) + 1)
                  if level == 0 or i % GRID_SUBDIVISIONS)
            ys = (i * step for i in range(ceil(top / step), floor(bottom / step) + 1)
                  if level == 0 or i % GRID_SUBDIVISIONS)
            lines = [QLineF(x, top, x, bottom) for x in xs]
            lines.extend(QLineF(left, y, right, y) for y in ys)
            if lines:
                painter.drawLines(lines)
        painter.restore()

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        ring = self._cursor_ring()
        if not ring.isEmpty():
            painter.save()
            painter.resetTransform()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor('#ffffff'), 3))
            painter.drawEllipse(ring)
            painter.setPen(QPen(QColor('#333333'), 1))
            painter.drawEllipse(ring)
            painter.restore()
        if self.guides:
            pen = QPen(QColor("#b444cc"))
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLines(self.guides)

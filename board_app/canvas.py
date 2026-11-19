"""Graphics view, editing sessions and board actions."""
from dataclasses import replace
from math import ceil, floor
from pathlib import Path

from PyQt6.QtCore import QEvent, QLineF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImageReader, QKeySequence, QPainter, QPen, QUndoStack
from PyQt6.QtWidgets import QGraphicsView

from board_app.gestures import Gesture, bounded
from board_app.history import DocumentCommand
from board_app.items import ImageItem, StrokeItem, TextItem, item_to_data
from board_app.model import BoardDocument, ObjectData, MAX_BOARD_NUMBER
from board_app.scene import BoardScene
from board_app.storage import MAX_FILE_SIZE


class BoardView(QGraphicsView):
    editingTextChanged = pyqtSignal()
    toolChanged = pyqtSignal(str)
    zoomChanged = pyqtSignal(float)

    def __init__(self, parent=None, scene=None):
        super().__init__(parent)
        self.setScene(scene if scene is not None else BoardScene(self))
        self.undo_stack = QUndoStack(self)
        self.scene().documentResetting.connect(self._reset)
        self.tool = "select"
        self.grid_visible = self.grid_snap = self.object_snap = True
        self.text_style = dict(color="#202124", font_size=16, alignment="left", bold=False,
                               italic=False, underline=False)
        self.stroke_styles = {"brush": dict(color="#263238", width=4),
                              "highlighter": dict(color="#ffcc00", width=16)}
        self.guides = []
        self._gesture = self._editor = self._pan = None
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setTransformationAnchor(self.ViewportAnchor.NoAnchor)
        self.setBackgroundBrush(QColor("#ffffff"))
        self.centerOn(0, 0)

    @property
    def zoom(self):
        return self.transform().m11()

    def _reset(self):
        self.finish_interaction()
        self.undo_stack.clear()

    def set_tool(self, tool):
        if tool not in ("select", "text", "brush", "highlighter", "eraser"):
            raise ValueError("Неизвестный инструмент.")
        self.finish_interaction()
        self.tool = tool
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor if tool == "select" else Qt.CursorShape.CrossCursor)
        self.toolChanged.emit(tool)

    def top_z(self):
        return min(MAX_BOARD_NUMBER, 1 + max((i.zValue() for i in self.scene().by_id.values()), default=-1))

    def commit(self, before, label):
        after = self.scene().document().objects
        if before != after:
            self.undo_stack.push(DocumentCommand(self.scene(), before, after, label))

    @property
    def interaction_active(self):
        return self._gesture is not None or self._editor is not None

    @property
    def gesture_active(self):
        return self._gesture is not None

    def finish_interaction(self):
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
        item.edit_finished.connect(finished)
        item.begin_edit()
        item.document().contentsChanged.connect(changed)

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
            if isinstance(item, ImageItem) and item.corner_at(point, 5 / self.zoom):
                return item
        item = self.itemAt(pixel)
        while item is not None and item.parentItem() is not None:
            item = item.parentItem()
        return item

    def mousePressEvent(self, event):
        pixel = event.position().toPoint()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan = pixel
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        item = self._hit(pixel)
        if self._editor is not None and item is self._editor:
            return super().mousePressEvent(event)
        self.finish_interaction()
        if self.tool == "text":
            before = self.scene().document().objects
            point = self.mapToScene(pixel)
            item = self.scene().insert(ObjectData(kind="text", x=bounded(point.x()), y=bounded(point.y()),
                z=self.top_z(), payload=dict(self.text_style, text="")))
            self._edit(item, before, new=True)
        else:
            self._gesture = Gesture(self, event, item)
        event.accept()

    def mouseDoubleClickEvent(self, event):
        item = self._hit(event.position().toPoint())
        if self.tool == "select" and isinstance(item, TextItem) and event.button() == Qt.MouseButton.LeftButton:
            if self._editor is not item:
                self.finish_interaction()
                self._edit(item, self.scene().document().objects)
        super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        pixel = event.position().toPoint()
        if self._pan is not None:
            delta = pixel - self._pan
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self._pan = pixel
        elif self._gesture is not None:
            self._gesture.update(pixel)
        else:
            return super().mouseMoveEvent(event)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan = None
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor if self.tool == "select" else Qt.CursorShape.CrossCursor)
        elif event.button() == Qt.MouseButton.LeftButton and self._gesture is not None:
            self._gesture.update(event.position().toPoint())
            self._gesture.finish()
            self._gesture = None
        else:
            return super().mouseReleaseEvent(event)
        event.accept()

    def wheelEvent(self, event):
        pixel = event.position().toPoint()
        before = self.mapToScene(pixel)
        steps = max(-32, min(32, event.angleDelta().y() / 120))
        target = min(8, max(.1, self.zoom * 1.2 ** steps))
        ratio = target / self.zoom
        self.scale(ratio, ratio)
        after = self.mapToScene(pixel)
        self.translate(after.x() - before.x(), after.y() - before.y())
        self.zoomChanged.emit(self.zoom)
        event.accept()

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and getattr(self, "_editor", None) is not None:
            if (event.matches(QKeySequence.StandardKey.Undo) or event.matches(QKeySequence.StandardKey.Redo)
                    or event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Escape)):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.set_tool("select")
            self.scene().clearSelection()
        elif self._editor is not None:
            return super().keyPressEvent(event)
        elif event.key() == Qt.Key.Key_Delete:
            self.delete_selected()
        elif event.matches(QKeySequence.StandardKey.Undo):
            self.undo()
        elif event.matches(QKeySequence.StandardKey.Redo):
            self.redo()
        else:
            return super().keyPressEvent(event)
        event.accept()

    def apply_style(self, properties, *, strokes_only=False):
        self.finish_interaction()
        before = self.scene().document().objects
        text_props = {k: v for k, v in properties.items() if k in self.text_style}
        stroke_props = {k: v for k, v in properties.items() if k in ("color", "width", "mode")}
        selected = self.scene().selectedItems()
        text_targets = []
        if not strokes_only and self.tool in ("select", "text"):
            text_targets = [item for item in selected if isinstance(item, TextItem)]
        stroke_targets = [i for i in selected if isinstance(i, StrokeItem) and self.tool == "select"]
        staged = []
        if not strokes_only and (self.tool == "text" or text_targets):
            style = dict(self.text_style, **text_props)
            BoardDocument([ObjectData("text", payload=dict(style, text=""))]).to_dict()
            self.text_style.update(text_props)
        if self.tool in self.stroke_styles:
            mode = stroke_props.get("mode", self.tool)
            style = dict(self.stroke_styles[self.tool], **stroke_props)
            style["mode"] = mode
            BoardDocument([ObjectData("stroke", payload=dict(style, points=[[0, 0]]))]).to_dict()
            self.stroke_styles[mode].update({k: style[k] for k in ("width", "color")})
            if mode != self.tool:
                self.set_tool(mode)
        for item in text_targets + stroke_targets:
            obj = item_to_data(item)
            obj.payload.update(text_props if isinstance(item, TextItem) else stroke_props)
            staged.append(obj)
        if staged:
            BoardDocument(staged).to_dict()
            changes = {obj.id: obj for obj in staged}
            after = [changes.get(obj.id, obj) for obj in before]
            if before != after:
                self.undo_stack.push(DocumentCommand(self.scene(), before, after, "Оформление"))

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

    def drawBackground(self, painter, rect):
        super().drawBackground(painter, rect)
        if not self.grid_visible:
            return
        step = 20
        while step * self.zoom < 10:
            step *= 2
        pen = QPen(QColor("#e5e8ed"))
        pen.setCosmetic(True)
        painter.setPen(pen)
        for x in range(ceil(rect.left() / step) * step, floor(rect.right()) + 1, step):
            painter.drawLine(QLineF(x, rect.top(), x, rect.bottom()))
        for y in range(ceil(rect.top() / step) * step, floor(rect.bottom()) + 1, step):
            painter.drawLine(QLineF(rect.left(), y, rect.right(), y))

    def drawForeground(self, painter, rect):
        super().drawForeground(painter, rect)
        if self.guides:
            pen = QPen(QColor("#b444cc"))
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawLines(self.guides)

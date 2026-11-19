import unittest
from dataclasses import replace

from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QTextFormat, QUndoStack
from PyQt6.QtWidgets import QApplication, QGraphicsScene, QGraphicsView

from board_app.history import DocumentCommand
from board_app.items import item_to_data, make_item
from board_app.model import BoardDocument
from tests.test_model import board_data


class CanvasItemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.objects = {
            obj.kind: obj for obj in BoardDocument.from_dict(board_data()).objects
        }

    def test_round_trip_preserves_identity_and_layer_for_selected_items(self):
        scene = QGraphicsScene()
        for data in self.objects.values():
            with self.subTest(kind=data.kind):
                item = make_item(data)
                scene.addItem(item)
                item.setSelected(True)
                self.assertTrue(item.isSelected())
                self.assertEqual(item_to_data(item), data)

    def test_text_format_applies_to_document_and_survives_serialization(self):
        data = self.objects["text"]
        item = make_item(data)
        item.setPlainText("Первая строка\nВторая")
        item.set_format(
            color="#aa3377", font_size=22.5, alignment="right",
            bold=True, italic=True, underline=True,
        )
        font = item.font()
        self.assertEqual(font.pointSizeF(), 22.5)
        self.assertTrue(font.bold() and font.italic() and font.underline())
        self.assertEqual(item.defaultTextColor().name(), "#aa3377")
        self.assertEqual(
            item.document().defaultTextOption().alignment(),
            Qt.AlignmentFlag.AlignRight,
        )
        self.assertEqual(item_to_data(item).payload, {
            "text": "Первая строка\nВторая",
            "color": "#aa3377", "font_size": 22.5, "alignment": "right",
            "bold": True, "italic": True, "underline": True,
        })

    def test_shorter_lines_align_within_the_text_object(self):
        item = make_item(self.objects["text"])
        item.setPlainText("AAAAAAAAAA\nB")
        positions = []
        for alignment in ("left", "center", "right"):
            item.set_format(alignment=alignment)
            item.document().size()
            short_line = item.document().lastBlock().layout().lineAt(0)
            positions.append(short_line.naturalTextRect().x())
        self.assertLess(positions[0], positions[1])
        self.assertLess(positions[1], positions[2])

    def test_text_edit_session_signals_finished_once(self):
        scene = QGraphicsScene()
        item = make_item(self.objects["text"])
        scene.addItem(item)
        finished = []
        item.edit_finished.connect(lambda: finished.append(item_to_data(item)))
        item.begin_edit()
        self.assertEqual(item.textInteractionFlags(), Qt.TextInteractionFlag.TextEditorInteraction)
        item.setPlainText("Изменено")
        item.end_edit()
        item.end_edit()
        self.assertEqual(item.textInteractionFlags(), Qt.TextInteractionFlag.NoTextInteraction)
        self.assertEqual([data.payload["text"] for data in finished], ["Изменено"])

    def test_text_edit_finishes_when_scene_focus_moves_to_another_item(self):
        scene = QGraphicsScene()
        first = make_item(self.objects["text"])
        second = make_item(self.objects["text"])
        scene.addItem(first)
        scene.addItem(second)
        view = QGraphicsView(scene)
        view.show()
        self.app.processEvents()
        finished = []
        first.edit_finished.connect(lambda: finished.append(first.editing))
        first.begin_edit()
        self.assertTrue(first.hasFocus())
        second.begin_edit()
        self.assertEqual(finished, [False])
        self.assertTrue(second.hasFocus())

    def test_pasting_rich_text_uses_the_item_format(self):
        scene = QGraphicsScene()
        item = make_item(self.objects["text"])
        scene.addItem(item)
        item.begin_edit()
        item.setPlainText("")
        clipboard = self.app.clipboard()
        mime = QMimeData()
        mime.setHtml('<span style="color: #ff0000; font-size: 30pt;">Текст</span>')
        mime.setText("Текст")
        clipboard.setMimeData(mime)
        try:
            event = QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier,
            )
            scene.sendEvent(item, event)
            cursor = item.textCursor()
            self.assertEqual(item.toPlainText(), "Текст")
            self.assertFalse(cursor.charFormat().hasProperty(QTextFormat.Property.FontPointSize))
            self.assertFalse(cursor.charFormat().hasProperty(QTextFormat.Property.ForegroundBrush))
        finally:
            clipboard.clear()

    def test_highlighter_uses_a_translucent_round_stroke(self):
        data = self.objects["stroke"]
        for mode, opacity in (("brush", 1.0), ("highlighter", 0.35)):
            with self.subTest(mode=mode):
                item = make_item(replace(data, payload={**data.payload, "mode": mode}))
                self.assertEqual(item.opacity(), opacity)
                self.assertEqual(item.pen().capStyle(), Qt.PenCapStyle.RoundCap)
                self.assertEqual(item.pen().joinStyle(), Qt.PenJoinStyle.RoundJoin)

    def test_single_point_stroke_has_a_hittable_dot(self):
        data = self.objects["stroke"]
        item = make_item(replace(data, payload={**data.payload, "points": [[8, 5]], "width": 4}))
        self.assertTrue(item.contains(QPointF(8, 5)))
        self.assertFalse(item.contains(QPointF(8, 8)))

    def test_image_corner_resize_keeps_opposite_corner_and_proportions(self):
        data = self.objects["image"]
        original = replace(data, x=10, y=20, payload={**data.payload, "width": 40, "height": 20})
        item = make_item(original)
        scene = QGraphicsScene()
        scene.addItem(item)
        self.assertIsNone(item.corner_at(QPointF(10, 20)))
        item.setSelected(True)
        corner = item.corner_at(QPointF(10, 20))
        self.assertEqual(corner, "top_left")
        item.resize_from_corner(corner, QPointF(-30, 0), original)
        resized = item_to_data(item)
        self.assertEqual((resized.x, resized.y), (-30, 0))
        self.assertEqual((resized.payload["width"], resized.payload["height"]), (80, 40))
        self.assertEqual(item.boundingRect().bottomRight(), QPointF(80, 40))
        self.assertEqual(resized.id, original.id)
        self.assertEqual(resized.payload["data"], original.payload["data"])

    def test_image_resize_respects_minimum_document_coordinates(self):
        data = self.objects["image"]
        for x, y, pointer in (
            (-1_000_000, 20, QPointF(-1_000_040, 0)),
            (10, -1_000_000, QPointF(-30, -1_000_020)),
        ):
            with self.subTest(x=x, y=y):
                original = replace(
                    data, x=x, y=y, payload={**data.payload, "width": 40, "height": 20},
                )
                item = make_item(original)
                item.resize_from_corner("top_left", pointer, original)
                resized = item_to_data(item)
                self.assertEqual(resized, original)
                self.assertEqual(
                    BoardDocument.from_dict(BoardDocument([resized]).to_dict()).objects,
                    [resized],
                )

    def test_image_resize_respects_maximum_document_coordinates(self):
        data = self.objects["image"]
        for x, y in ((1_000_000, 20), (10, 1_000_000)):
            with self.subTest(x=x, y=y):
                original = replace(
                    data, x=x, y=y, payload={**data.payload, "width": 40, "height": 20},
                )
                item = make_item(original)
                item.resize_from_corner("top_left", QPointF(x + 20, y + 10), original)
                self.assertEqual(item_to_data(item), original)

    def test_image_resize_supports_a_tiny_but_valid_original(self):
        data = self.objects["image"]
        original = replace(data, payload={**data.payload, "width": 1e-200, "height": 2e-200})
        item = make_item(original)
        item.resize_from_corner("bottom_right", QPointF(original.x + 10, original.y + 20), original)
        resized = item_to_data(item)
        self.assertEqual((resized.x, resized.y), (original.x, original.y))
        self.assertAlmostEqual(resized.payload["width"], 10)
        self.assertAlmostEqual(resized.payload["height"], 20)


class MemoryController:
    def __init__(self, objects):
        self.objects = {obj.id: obj for obj in objects}
        self.changes = []

    def replace_objects(self, objects, removed_ids):
        self.changes.append(([obj.id for obj in objects], set(removed_ids)))
        for object_id in removed_ids:
            del self.objects[object_id]
        self.objects.update((obj.id, obj) for obj in objects)


class HistoryTest(unittest.TestCase):
    def test_command_upserts_changed_objects_and_removes_missing_ids(self):
        text, stroke, image = BoardDocument.from_dict(board_data()).objects
        moved = replace(text, x=text.x + 45)
        added = replace(stroke, id="aaf62e3b-db19-48da-afad-ef7c58b5ab21", z=stroke.z + 5)
        controller = MemoryController([text, stroke, image])
        stack = QUndoStack()
        stack.push(DocumentCommand(controller, [text, stroke, image], [moved, added, image], "Изменение"))
        self.assertEqual(controller.objects, {text.id: moved, image.id: image, added.id: added})
        self.assertEqual(controller.changes[-1], ([text.id, added.id], {stroke.id}))
        stack.undo()
        self.assertEqual(controller.objects, {text.id: text, stroke.id: stroke, image.id: image})
        self.assertEqual(controller.changes[-1], ([text.id, stroke.id], {added.id}))
        stack.redo()
        self.assertEqual(controller.objects, {text.id: moved, image.id: image, added.id: added})
        self.assertEqual(controller.changes[-1], ([text.id, added.id], {stroke.id}))


class ViewInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from board_app.canvas import BoardView
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest
        self.view = BoardView()
        self.view.resize(600, 400)
        self.view.show()
        QApplication.processEvents()
        self.addCleanup(self.view.close)
        self.target = self.view.viewport()
        self.p = QPoint(100, 100)
        self.q = QPoint(160, 140)
        self.qt = QTest
        self.left = Qt.MouseButton.LeftButton

    def click(self, point, modifier=Qt.KeyboardModifier.NoModifier):
        self.qt.mouseClick(self.target, self.left, modifier, point)

    def drag(self, a, b, button=None):
        button = button or self.left
        self.qt.mousePress(self.target, button, pos=a)
        self.qt.mouseMove(self.target, b)
        self.qt.mouseRelease(self.target, button, pos=b)

    def test_stroke_eraser_and_pan(self):
        for tool in ("brush", "highlighter"):
            self.view.set_tool(tool)
            before = self.view.mapToScene(self.p)
            self.drag(self.p, self.q, Qt.MouseButton.MiddleButton)
            self.assertNotEqual(before, self.view.mapToScene(self.p))
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        self.click((self.p + self.q) / 2)
        objects = self.view.scene().document().objects
        self.assertEqual(len(objects), 3)
        self.view.set_tool("eraser")
        self.drag(self.p, self.q)
        self.assertEqual(self.view.scene().document().objects, [])
        self.assertEqual(self.view.undo_stack.count(), 4)
        self.view.undo_stack.undo()
        self.assertEqual(self.view.scene().document().objects, objects)

    def test_selection_move_marquee_and_escape(self):
        from PyQt6.QtCore import QPoint
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        self.view.set_tool("select")
        self.click(self.p)
        self.click(self.q, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(len(self.view.scene().selectedItems()), 2)
        before = self.view.scene().document()
        self.drag(self.p, self.p + QPoint(23, 19))
        self.assertEqual(self.view.undo_stack.count(), 3)
        self.view.undo_stack.undo()
        self.assertEqual(before, self.view.scene().document())
        self.click(self.q + QPoint(40, 40))
        self.assertFalse(self.view.scene().selectedItems())
        self.drag(self.p - QPoint(10, 10), self.q + QPoint(10, 10))
        self.assertEqual(len(self.view.scene().selectedItems()), 2)
        self.qt.keyClick(self.view, Qt.Key.Key_Escape)
        self.assertFalse(self.view.scene().selectedItems())

    def test_text_local_keys_then_tool_commit(self):
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "abc")
        self.qt.keyClick(self.view, Qt.Key.Key_Home)
        self.qt.keyClick(self.view, Qt.Key.Key_Delete)
        self.assertEqual(self.view.scene().document().objects[0].payload["text"], "bc")
        self.qt.keyClick(self.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.scene().document().objects[0].payload["text"], "abc")
        self.view.set_tool("brush")
        self.assertEqual(self.view.undo_stack.count(), 1)
        self.view.undo_stack.undo()
        self.assertFalse(self.view.scene().document().objects)


    def test_zoom_anchor_and_limits(self):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QWheelEvent
        def wheel(amount):
            event = QWheelEvent(QPointF(self.p), QPointF(self.target.mapToGlobal(self.p)),
                QPoint(), QPoint(0, amount), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(self.target, event)
        original = self.view.mapToScene(self.p)
        wheel(120)
        self.assertGreater(self.view.zoom, 1)
        self.assertLess((self.view.mapToScene(self.p) - original).manhattanLength(), 2)
        wheel(120 * 50)
        self.assertAlmostEqual(self.view.zoom, 8)
        wheel(-120 * 50)
        self.assertAlmostEqual(self.view.zoom, .1)

    def test_mixed_selection_erase_style_layer_and_image_resize(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from PyQt6.QtCore import QPoint
        scene = self.view.scene()
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "text")
        self.view.set_tool("brush")
        self.drag(self.p, self.q)
        self.view.set_tool("select")
        image_data = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == "image")
        from PyQt6.QtGui import QImage
        with TemporaryDirectory() as folder:
            path = Path(folder) / "карта.png"
            image = QImage.fromData(image_data.payload["data"]).scaled(40, 30)
            self.assertTrue(image.save(str(path)))
            self.view.add_image(path)
        image = scene.selectedItems()[0]
        corner = self.view.mapFromScene(image.sceneBoundingRect().bottomRight())
        initial = scene.document()
        self.drag(corner, corner + QPoint(40, 30))
        self.assertEqual(scene.document().objects[-1].payload["width"], 80)
        self.view.undo()
        self.assertEqual(scene.document(), initial)
        self.view.change_layer(False)
        self.assertLess(scene.document().objects[-1].z, scene.document().objects[0].z)
        self.view.undo()
        for i in scene.by_id.values():
            i.setSelected(True)
        self.view.apply_style({"color": "#ff3311"})
        self.assertEqual([o.payload.get("color") for o in scene.document().objects],
                         ["#ff3311", "#ff3311", None])
        self.view.delete_selected()
        self.assertFalse(scene.document().objects)
        self.view.undo()
        self.view.set_tool("eraser")
        self.drag(self.p, self.view.mapFromScene(QPointF(image_data.x, image_data.y)))
        self.assertEqual([o.kind for o in scene.document().objects], ["text", "image"])
        self.view.undo()
        self.assertEqual(len(scene.document().objects), 3)

    def test_same_layer_restore_preserves_stacking_and_document_order(self):
        scene = self.view.scene()
        base = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == "stroke")
        from uuid import uuid4
        objects = [replace(base, id=str(uuid4())) for _ in range(3)]
        scene.set_document(BoardDocument(objects))
        middle = scene.by_id[objects[1].id]
        middle.setSelected(True)
        self.view.delete_selected()
        self.view.undo()
        self.assertEqual(scene.document().objects, objects)
        self.assertEqual([i.object_id for i in scene.items()], [o.id for o in reversed(objects)])


    def test_double_click_edit_and_board_redo_shortcut(self):
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "abc")
        self.view.set_tool("select")
        item = self.view.scene().selectedItems()[0]
        point = self.view.mapFromScene(item.sceneBoundingRect().center())
        before = self.view.scene().document()
        self.qt.mouseDClick(self.target, self.left, pos=point)
        self.assertTrue(item.editing)
        self.qt.keyClick(self.view, Qt.Key.Key_End)
        self.qt.keyClicks(self.view, "def")
        self.qt.keyClick(self.view, Qt.Key.Key_Escape)
        after = self.view.scene().document()
        self.assertEqual(after.objects[0].payload["text"], "abcdef")
        self.assertFalse(self.view.scene().selectedItems())
        self.qt.keyClick(self.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(before, self.view.scene().document())
        self.qt.keyClick(self.view, Qt.Key.Key_Z,
                         Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(after, self.view.scene().document())


    def test_new_edit_session_undo_stops_at_committed_text(self):
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "previous")
        self.view.set_tool("select")
        item = self.view.scene().selectedItems()[0]
        self.qt.mouseDClick(self.target, self.left,
                            pos=self.view.mapFromScene(item.sceneBoundingRect().center()))
        self.qt.keyClick(self.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(item.toPlainText(), "previous")


    def test_eraser_inside_open_outline_leaves_stroke(self):
        from PyQt6.QtCore import QPoint
        self.view.set_tool("brush")
        self.qt.mousePress(self.target, self.left, pos=self.p)
        self.qt.mouseMove(self.target, self.p + QPoint(100, 0))
        self.qt.mouseRelease(self.target, self.left, pos=self.p + QPoint(100, 100))
        self.view.set_tool("eraser")
        self.click(self.p + QPoint(75, 25))
        self.assertEqual(len(self.view.scene().document().objects), 1)

    def test_stationary_brush_beyond_coordinate_limit_is_a_dot(self):
        from board_app.model import MAX_BOARD_NUMBER
        self.view.centerOn(MAX_BOARD_NUMBER + 500, 0)
        self.view.set_tool("brush")
        self.click(self.p)
        stroke = self.view.scene().document().objects[0]
        self.assertEqual(stroke.x, MAX_BOARD_NUMBER)
        self.assertEqual(stroke.payload["points"], [[0, 0]])

    def test_collapsed_marquee_restores_initial_selection(self):
        from PyQt6.QtCore import QPoint
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        self.view.set_tool("select")
        for mod in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            with self.subTest(mod=mod):
                self.click(self.p)
                first = self.view.scene().selectedItems()[0]
                start = self.p - QPoint(8, 8)
                self.qt.mousePress(self.target, self.left, mod, start)
                self.qt.mouseMove(self.target, self.q + QPoint(8, 8))
                self.assertEqual(len(self.view.scene().selectedItems()), 2)
                self.qt.mouseRelease(self.target, self.left, mod, start)
                expected = [first] if mod == Qt.KeyboardModifier.ShiftModifier else []
                self.assertEqual(self.view.scene().selectedItems(), expected)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

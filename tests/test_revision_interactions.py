import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import QImage
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from board_app.canvas import BoardView
from board_app.items import item_to_data, make_item
from board_app.model import BoardDocument
from tests.test_model import board_data


class RevisionInteractionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = BoardView()
        self.view.resize(600, 400)
        self.view.show()
        self.app.processEvents()
        self.addCleanup(self.view.close)
        self.addCleanup(self.app.clipboard().clear)
        self.view.grid_snap = self.view.object_snap = False

    def key(self, key):
        QTest.keyClick(self.view, key, Qt.KeyboardModifier.ControlModifier)

    def text_item(self, text='hello world', width=250, height=200):
        data = BoardDocument.from_dict(board_data()).objects[0]
        return self.view.scene().insert(replace(data, x=0, y=0, payload={
            **data.payload, 'text': text, 'width': width, 'height': height,
        }))

    @staticmethod
    def lines(item):
        result = []
        block = item.document().begin()
        while block.isValid():
            layout = block.layout()
            result.append([(layout.lineAt(i).textStart(), layout.lineAt(i).textLength())
                           for i in range(layout.lineCount())])
            block = block.next()
        return result

    def test_deselecting_text_clears_character_selection(self):
        item = self.text_item()
        self.view._edit(item, self.view.scene().document().objects)
        QTest.keyClick(self.view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertTrue(item.textCursor().hasSelection())
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
        self.assertFalse(item.textCursor().hasSelection())
        self.assertFalse(item.editing)

    def test_selected_text_single_click_places_caret(self):
        item = self.text_item()
        item.setSelected(True)
        pixel = self.view.mapFromScene(QPointF(125, 14))
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel)
        self.assertTrue(item.editing)
        self.assertFalse(item.textCursor().hasSelection())
        self.assertGreater(item.textCursor().position(), 0)
        self.assertLess(item.textCursor().position(), len(item.toPlainText()))

    def test_selected_text_empty_frame_area_still_moves_object(self):
        item = self.text_item()
        item.setSelected(True)
        pixel = self.view.mapFromScene(QPointF(100, 150))
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel)
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel + QPoint(25, 10))
        self.assertFalse(item.editing)
        self.assertEqual(item.pos(), QPointF(25, 10))

    def test_dragging_selected_text_moves_object_before_entering_editor(self):
        item = self.text_item()
        item.setSelected(True)
        before = item_to_data(item)
        pixel = self.view.mapFromScene(QPointF(125, 14))
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel)
        self.assertFalse(item.editing)
        QTest.mouseMove(self.view.viewport(), pixel + QPoint(40, 25))
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel + QPoint(40, 25))
        self.assertEqual(item.pos(), QPointF(40, 25))
        self.assertFalse(item.editing)
        self.assertFalse(item.textCursor().hasSelection())
        self.assertEqual(self.view.undo_stack.count(), 1)
        self.view.undo()
        self.assertEqual(item_to_data(self.view.scene().by_id[item.object_id]), before)
        self.view.redo()
        self.assertEqual(self.view.scene().by_id[item.object_id].pos(), QPointF(40, 25))

    def test_dragging_inside_active_editor_selects_characters(self):
        item = self.text_item()
        self.view._edit(item, self.view.scene().document().objects)
        pixel = self.view.mapFromScene(QPointF(100, 14))
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel)
        QTest.mouseMove(self.view.viewport(), pixel + QPoint(45, 0))
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel + QPoint(45, 0))
        self.assertTrue(item.editing)
        self.assertTrue(item.textCursor().hasSelection())
        self.assertEqual(item.pos(), QPointF(0, 0))

    def test_double_click_text_handles_fits_frame_without_changing_lines(self):
        for handle in ('left', 'right', 'top_left', 'top_right', 'bottom_left', 'bottom_right'):
            with self.subTest(handle=handle):
                self.view.scene().set_document(BoardDocument([]))
                item = self.text_item('one two three four five six\nlast line', 180, 300)
                item.setSelected(True)
                before = item_to_data(item)
                lines = self.lines(item)
                pixel = self.view.mapFromScene(item.mapToScene(item._handles[handle].pos()))
                QTest.mouseDClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel)
                self.assertFalse(item.editing)
                self.assertTrue(item.isSelected())
                self.assertFalse(item.textCursor().hasSelection())
                self.assertLess(item.boundingRect().width(), 180)
                self.assertEqual(self.lines(item), lines)
                restored = make_item(BoardDocument.from_dict(
                    BoardDocument([item_to_data(item)]).to_dict()).objects[0])
                self.assertEqual(self.lines(restored), lines)
                width = item.textWidth()
                item.setTextWidth(width - .1)
                self.assertNotEqual(self.lines(item), lines)
                item.setTextWidth(width)
                if handle in ('left', 'right'):
                    self.assertEqual(item.boundingRect().height(), 300)
                else:
                    self.assertLess(item.boundingRect().height(), 300)
                self.assertEqual(item.pos(), QPointF(0, 0))
                self.view.undo()
                self.assertEqual(item_to_data(self.view.scene().by_id[item.object_id]), before)

    def test_new_text_returns_to_selection_and_outside_click_commits(self):
        self.view.set_tool('text')
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
        self.assertEqual(self.view.tool, 'select')
        QTest.keyClicks(self.view, 'hello')
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(400, 300))
        self.assertIsNone(self.view._editor)
        self.assertEqual(len(self.view.scene().by_id), 1)
        self.assertEqual(self.view.undo_stack.count(), 1)

    def test_text_side_handles_resize_width_without_moving_top_edge(self):
        for side, direction in (('left', -1), ('right', 1)):
            with self.subTest(side=side):
                data = BoardDocument.from_dict(board_data()).objects[0]
                self.view.scene().set_document(BoardDocument([replace(data, x=0, y=0, payload={
                    **data.payload, 'text': 'one two three four five six', 'width': 180, 'height': 100,
                })]))
                item = self.view.scene().by_id[data.id]
                item.setSelected(True)
                before = item_to_data(item)
                bounds = item.sceneBoundingRect()
                edge = QPointF(bounds.left() if side == 'left' else bounds.right(), bounds.center().y())
                start = self.view.mapFromScene(edge)
                QTest.mouseMove(self.view.viewport(), start)
                self.assertEqual(self.view.viewport().cursor().shape(), Qt.CursorShape.SizeHorCursor)
                QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=start)
                # Vertical pointer movement must not move the text's top edge.
                QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=start + QPoint(direction * 40, 35))
                after = item_to_data(item)
                self.assertEqual(after.payload['width'], 220)
                self.assertEqual(after.payload['height'], 100)
                self.assertEqual(after.y, before.y)
                self.assertEqual(after.payload['font_size'], before.payload['font_size'])
                self.assertEqual(after.x, -40 if side == 'left' else 0)
                self.view.undo()
                self.assertEqual(item_to_data(self.view.scene().by_id[data.id]), before)

    def test_drawing_and_erasing_clear_selection_only_on_pointer_press(self):
        data = BoardDocument.from_dict(board_data()).objects[0]
        for tool in ('brush', 'highlighter', 'eraser'):
            with self.subTest(tool=tool):
                self.view.scene().set_document(BoardDocument([data]))
                item = self.view.scene().by_id[data.id]
                item.setSelected(True)
                self.view.set_tool(tool)
                self.assertTrue(item.isSelected())
                QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(100, 100))
                self.assertFalse(self.view.scene().selectedItems())
                QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(120, 110))

    def test_thick_stroke_selection_border_matches_full_hit_bounds(self):
        from PyQt6.QtCore import QRect
        self.view.grid_visible = False
        data = BoardDocument.from_dict(board_data()).objects[1]
        for mode in ('brush', 'highlighter'):
            with self.subTest(mode=mode):
                self.view.scene().set_document(BoardDocument([replace(data, x=0, y=0, payload={
                    **data.payload, 'points': [[0, 0], [100, 80]], 'width': 40, 'mode': mode,
                })]))
                item = self.view.scene().by_id[data.id]
                corner = self.view.mapFromScene(item.sceneBoundingRect().topLeft())
                before = self.view.viewport().grab().toImage()
                item.setSelected(True)
                after = self.view.viewport().grab().toImage()
                # Check the outer corner of the hit rectangle, away from the ink.
                region = QRect(corner - QPoint(1, 1), corner + QPoint(7, 7))
                changed = sum(before.pixel(x, y) != after.pixel(x, y)
                              for x in range(region.left(), region.right() + 1)
                              for y in range(region.top(), region.bottom() + 1))
                self.assertGreater(changed, 0)

    def test_entering_properties_hides_brush_ring_and_restores_visible_panel_cursor(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from board_app.window import MainWindow

        self.view.hide()
        with TemporaryDirectory() as folder:
            window = MainWindow(Path(folder))
            try:
                window.show()
                self.app.processEvents()
                view, panel = window.view, window.properties
                for tool in ('brush', 'highlighter'):
                    view.set_tool(tool)
                    self.app.processEvents()
                    QTest.mouseMove(view.viewport(), QPoint(100, 200))
                    self.assertIsNotNone(view._pointer)
                    QTest.mouseMove(panel.color, panel.color.rect().center())
                    self.assertIsNone(view._pointer)
                    self.assertEqual(panel.cursor().shape(), Qt.CursorShape.ArrowCursor)
                    self.assertEqual(panel.color.cursor().shape(), Qt.CursorShape.ArrowCursor)
                    QTest.mouseMove(view.viewport(), QPoint(110, 210))
                    self.assertIsNotNone(view._pointer)
                    self.assertEqual(view.viewport().cursor().shape(), Qt.CursorShape.BitmapCursor)
            finally:
                window.close()

    def test_stroke_empty_rectangle_selects_and_moves_but_does_not_erase(self):
        data = BoardDocument.from_dict(board_data()).objects[1]
        data = replace(data, x=0, y=0, payload={**data.payload, 'points': [[0, 0], [100, 0], [100, 100]]})
        item = self.view.scene().insert(data)
        pixel = self.view.mapFromScene(QPointF(30, 60))
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel)
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel + QPoint(20, 15))
        self.assertEqual(item.pos(), QPointF(20, 15))
        self.assertTrue(item.isSelected())
        self.view.set_tool('eraser')
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=pixel + QPoint(20, 15))
        self.assertIn(data.id, self.view.scene().by_id)

    def test_text_resize_wraps_words_and_long_words_and_round_trips(self):
        data = BoardDocument.from_dict(board_data()).objects[0]
        item = self.view.scene().insert(replace(data, x=0, y=0, payload={**data.payload, 'text': 'hello world abcdefghijklmnopqrstuvwxyz'}))
        item.setSelected(True)
        before = item_to_data(item)
        corner = self.view.mapFromScene(item.sceneBoundingRect().bottomRight())
        target = self.view.mapFromScene(QPointF(85, 150))
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=corner)
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=target)
        resized = item_to_data(item)
        self.assertAlmostEqual(item.boundingRect().width(), 85, delta=2)
        self.assertEqual(item.font().pointSizeF(), before.payload['font_size'])
        self.assertGreater(item.document().firstBlock().layout().lineCount(), 2)
        restored = make_item(BoardDocument.from_dict(BoardDocument([resized]).to_dict()).objects[0])
        self.assertEqual(restored.boundingRect(), item.boundingRect())
        self.view.undo()
        self.assertEqual(item_to_data(self.view.scene().by_id[data.id]), before)

    def test_hover_resize_cursor_and_brush_size_follow_zoom(self):
        data = BoardDocument.from_dict(board_data()).objects[2]
        item = self.view.scene().insert(replace(data, x=0, y=0, payload={**data.payload, 'width': 100, 'height': 80}))
        item.setSelected(True)
        QTest.mouseMove(self.view.viewport(), self.view.mapFromScene(item.sceneBoundingRect().bottomRight()))
        self.assertEqual(self.view.viewport().cursor().shape(), Qt.CursorShape.SizeFDiagCursor)
        self.view.set_tool('highlighter')
        self.assertEqual(self.view.viewport().cursor().shape(), Qt.CursorShape.BitmapCursor)
        self.view.grid_visible = False
        pointer = QPoint(180, 180)
        QTest.mouseMove(self.view.viewport(), pointer)
        self.view.set_zoom(2)
        self.app.processEvents()
        image = self.view.viewport().grab().toImage()
        self.assertLess(image.pixelColor(pointer + QPoint(16, 0)).lightness(), 200)
        self.assertGreater(image.pixelColor(pointer + QPoint(8, 0)).lightness(), 240)
        self.view.apply_style({'width': 24})
        image = self.view.viewport().grab().toImage()
        self.assertLess(image.pixelColor(pointer + QPoint(24, 0)).lightness(), 200)
        self.assertGreater(image.pixelColor(pointer + QPoint(16, 0)).lightness(), 240)

    def test_resizing_wrapped_text_keeps_opposite_visible_corner_fixed(self):
        data = BoardDocument.from_dict(board_data()).objects[0]
        item = self.view.scene().insert(replace(data, x=0, y=0, payload={
            **data.payload, 'text': 'many words ' * 15, 'width': 100, 'height': 16,
        }))
        item.setSelected(True)
        fixed = item.sceneBoundingRect().bottomRight()
        start = self.view.mapFromScene(item.sceneBoundingRect().topLeft())
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.LeftButton, pos=start + QPoint(-30, 0))
        self.assertAlmostEqual(item.sceneBoundingRect().bottomRight().x(), fixed.x(), delta=1)
        self.assertAlmostEqual(item.sceneBoundingRect().bottomRight().y(), fixed.y(), delta=1)

    def test_clipboard_mixed_objects_new_ids_relative_positions_and_undo(self):
        objects = BoardDocument.from_dict(board_data()).objects
        self.view.scene().set_document(BoardDocument(objects))
        for item in self.view.scene().by_id.values():
            item.setSelected(True)
        self.key(Qt.Key.Key_C)
        self.key(Qt.Key.Key_V)
        selected = sorted([item_to_data(i) for i in self.view.scene().selectedItems()], key=lambda o: o.z)
        self.assertEqual(len(selected), 3)
        self.assertTrue({o.id for o in objects}.isdisjoint(o.id for o in selected))
        originals = sorted(objects, key=lambda o: o.z)
        self.assertEqual([o.payload for o in selected], [o.payload for o in originals])
        self.assertEqual(selected[1].x - selected[0].x, originals[1].x - originals[0].x)
        self.view.undo()
        self.assertEqual(self.view.scene().document().objects, objects)
        self.view.redo()
        self.assertEqual(len(self.view.scene().by_id), 6)

    def test_external_text_and_image_paste(self):
        self.app.clipboard().setText('Из буфера\nстрока')
        self.key(Qt.Key.Key_V)
        objects = self.view.scene().document().objects
        self.assertEqual(len(objects), 1)
        self.assertEqual(objects[0].payload['text'], 'Из буфера\nстрока')
        image = QImage(30, 20, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        self.app.clipboard().setImage(image)
        self.key(Qt.Key.Key_V)
        pasted = self.view.scene().selectedItems()[0]
        self.assertEqual(pasted.payload()['width'], 30)
        self.assertEqual(pasted.payload()['height'], 20)

    def test_paste_local_image_file_from_urls_or_text(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'Снимок экрана.png'
            image = QImage(30, 20, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.red)
            self.assertTrue(image.save(str(path)))

            for clipboard_format in ('file_url', 'path', 'quoted_path'):
                with self.subTest(clipboard_format=clipboard_format):
                    mime = QMimeData()
                    if clipboard_format == 'file_url':
                        mime.setUrls([QUrl.fromLocalFile(str(path))])
                    elif clipboard_format == 'quoted_path':
                        mime.setText(f'"{path}"')
                    else:
                        mime.setText(str(path))
                    self.app.clipboard().setMimeData(mime)
                    self.key(Qt.Key.Key_V)
                    objects = self.view.scene().document().objects
                    self.assertEqual([obj.kind for obj in objects], ['image'])
                    self.assertEqual(QImage.fromData(objects[0].payload['data']), image)
                    self.view.undo()
                    self.assertEqual(self.view.scene().document().objects, [])

    def test_copy_preserves_stacking_for_objects_on_the_same_layer(self):
        objects = BoardDocument.from_dict(board_data()).objects
        objects = [replace(obj, z=0) for obj in objects]
        self.view.scene().set_document(BoardDocument(objects))
        for item in reversed(list(self.view.scene().by_id.values())):
            item.setSelected(True)
        self.key(Qt.Key.Key_C)
        self.key(Qt.Key.Key_V)
        pasted = [item for item in self.view.scene().items() if item.isSelected()]
        self.assertEqual([item_to_data(i).kind for i in pasted], ['image', 'stroke', 'text'])

    def test_main_window_shortcuts_copy_objects_and_keep_text_clipboard_local(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from board_app.window import MainWindow

        with TemporaryDirectory() as folder:
            window = MainWindow(Path(folder))
            try:
                window.show()
                self.app.processEvents()
                self.assertTrue(window.isMaximized())
                view = window.view
                view.setFocus()
                self.app.clipboard().setText('original')
                QTest.keyClick(view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(len(view.scene().by_id), 1)
                QTest.keyClick(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
                QTest.keyClick(view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(len(view.scene().by_id), 2)
                item = view.scene().selectedItems()[0]
                view._edit(item, view.scene().document().objects)
                QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
                QTest.keyClick(view, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(self.app.clipboard().text(), 'original')
                self.app.clipboard().setText('replacement')
                QTest.keyClick(view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(item.toPlainText(), 'replacement')
                self.assertEqual(len(view.scene().by_id), 2)
                view.finish_interaction()
            finally:
                window.close()


if __name__ == '__main__':
    unittest.main()

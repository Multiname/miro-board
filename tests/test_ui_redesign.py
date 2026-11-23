"""User-facing contracts for the floating board interface."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtGui import QFontInfo, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDockWidget, QGraphicsEllipseItem, QStyleOptionGraphicsItem, QToolBar

from board_app.model import BoardDocument, ObjectData
from board_app import storage


class RedesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from board_app.window import MainWindow
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.window = MainWindow(Path(self.temp.name) / 'session')
        self.addCleanup(self.window.close)
        self.view = self.window.view

    def test_old_file_name_and_rename_history(self):
        path = Path(self.temp.name) / 'Старая.board'
        path.write_text('{"version":1,"objects":[]}', encoding='utf-8')
        self.assertTrue(self.window.open_document(path))
        self.assertEqual(self.view.scene().document().title, 'Старая')
        self.assertFalse(self.window.dirty)
        self.window.rename_board('План')
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.current_path, path)
        self.view.undo()
        self.assertEqual(self.view.scene().document().title, 'Старая')
        self.assertFalse(self.window.dirty)
        self.view.redo()
        self.window.flush_session()
        document, source, dirty = storage.load_session(self.window.session_path)
        self.assertEqual(document.title, 'План')
        self.assertEqual(source, path)
        self.assertTrue(dirty)

    def test_legacy_filename_with_line_separator_can_be_saved(self):
        path = Path(self.temp.name) / 'Старая\u2028доска.board'
        storage.save_document(path, BoardDocument(title=None))
        self.assertTrue(self.window.open_document(path))
        self.addCleanup(self.window.session_lock.unlock)
        self.assertEqual(self.view.scene().title, 'Старая доска')
        self.assertTrue(self.window.save_document())
        self.assertEqual(storage.load_document(path).title, 'Старая доска')

    def test_zoom_steps_from_intermediate_and_boundaries(self):
        for start, direction, expected in ((60, 1, 75), (60, -1, 50),
                                            (100, 1, 125), (100, -1, 75),
                                            (10, -1, 10), (800, 1, 800)):
            self.view.set_zoom(start / 100)
            self.window.step_zoom(direction)
            self.assertAlmostEqual(self.view.zoom, expected / 100)

    def test_tool_keys_and_title_input(self):
        self.window.show()
        self.app.processEvents()
        self.view.setFocus()
        for key, tool in (('b', 'brush'), ('h', 'highlighter'), ('e', 'eraser'),
                          ('t', 'text'), ('v', 'select')):
            QTest.keyClicks(self.view.viewport(), key)
            self.assertEqual(self.view.tool, tool)
        with patch.object(self.window, 'import_image') as imported:
            QTest.keyClicks(self.view.viewport(), 'i')
            imported.assert_called_once()
        editor = self.window.title_editor
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        editor.selectAll()
        QTest.keyClicks(editor, 'vthebi')
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(self.view.scene().document().title, 'vthebi')
        self.assertEqual(self.view.tool, 'select')

    def test_floating_panels_and_menu(self):
        self.window.showNormal()
        self.window.resize(720, 360)
        self.app.processEvents()
        bounds = self.view.viewport().rect()
        for panel in self.window.floating_panels:
            self.assertTrue(bounds.contains(panel.geometry()), panel.objectName())
        self.assertEqual([a.text() for a in self.window.board_menu.actions()], ['Файл', 'Вид'])
        self.assertEqual(len(self.window.file_menu.actions()), 4)
        self.assertEqual(self.window.findChildren(QDockWidget), [])
        self.assertEqual(self.window.findChildren(QToolBar), [])
        self.assertFalse(self.window.statusBar().isVisible())

    def test_panning_reanchors_panels_without_recalculating_their_sizes(self):
        self.window.showNormal()
        self.window.resize(760, 420)
        self.app.processEvents()
        target = self.view.viewport()
        start = target.rect().center()
        middle = Qt.MouseButton.MiddleButton
        geometries = [panel.geometry() for panel in self.window.floating_panels]
        scene_start = self.view.mapToScene(start)
        panel = self.window.tools_panel
        with patch.object(panel, 'adjustSize', wraps=panel.adjustSize) as adjust_size:
            QTest.mousePress(target, middle, pos=start)
            try:
                for point in (start + QPoint(12, 0), start + QPoint(24, 8)):
                    QTest.mouseMove(target, point)
                    self.app.processEvents()
                    self.assertEqual([panel.geometry() for panel in self.window.floating_panels], geometries)
            finally:
                QTest.mouseRelease(target, middle, pos=start + QPoint(24, 8))
            adjust_size.assert_not_called()
        self.assertNotEqual(self.view.mapToScene(start), scene_start)

    def test_tool_panel_and_palette_width(self):
        self.window.show()
        self.app.processEvents()
        self.view.set_tool('brush')
        panel = self.window.properties
        self.assertFalse(panel.mode.isVisible())
        self.assertGreater(panel.x(), self.window.tools_panel.geometry().right())
        palette = panel.palette
        panel.choose_color()
        self.app.processEvents()
        width = palette.width()
        palette.show_picker()
        self.app.processEvents()
        self.assertEqual(palette.width(), width)
        palette.add_color('#123457')
        panel.choose_color()
        self.app.processEvents()
        self.assertEqual(palette.width(), width)
        palette.hide()

    def test_all_zoom_steps_keep_center(self):
        steps = (10, 15, 20, 33, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 600, 700, 800)
        self.window.show()
        self.app.processEvents()
        self.view.centerOn(150, -250)
        for first, second in zip(steps, steps[1:]):
            self.view.set_zoom(first / 100)
            center = self.view.mapToScene(self.view.viewport().rect()).boundingRect().center()
            self.window.step_zoom(1)
            self.assertEqual(self.view.nominal_zoom, second / 100)
            self.assertEqual(f"{self.view.zoom:.0%}", f"{second}%")
            after = self.view.mapToScene(self.view.viewport().rect()).boundingRect().center()
            self.assertLessEqual((after - center).manhattanLength(), 2 / self.view.zoom + 1e-8)
            self.window.step_zoom(-1)
            self.assertEqual(self.view.nominal_zoom, first / 100)
            self.assertEqual(f"{self.view.zoom:.0%}", f"{first}%")

    def test_title_cancel_blank_and_focus_commit(self):
        self.window.show()
        self.app.processEvents()
        editor = self.window.title_editor
        for text in ('', '   ', 'discarded'):
            QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
            editor.setText(text)
            QTest.keyClick(editor, Qt.Key.Key_Escape if text == 'discarded' else Qt.Key.Key_Return)
            self.assertEqual(self.view.scene().document().title, 'Новая доска')
            self.assertFalse(self.window.dirty)
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        editor.setText('  New name  ')
        self.view.setFocus()
        self.app.processEvents()
        self.assertEqual(self.view.scene().document().title, 'New name')

    def test_hotkeys_are_text_inside_object_and_property_fields(self):
        self.window.show()
        self.app.processEvents()
        self.view.set_tool('text')
        QTest.mouseClick(self.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(360, 200))
        item = self.view._editor
        QTest.keyClicks(self.view.viewport(), 'vthebi')
        self.assertEqual(item.toPlainText(), 'vthebi')
        self.assertEqual(self.view.tool, 'select')
        number = self.window.properties.font_size
        number.setFocus()
        QTest.keyClicks(number, 'be')
        self.assertEqual(self.view.tool, 'select')
        self.window.properties.choose_color()
        palette = self.window.properties.palette
        palette.show_picker()
        palette.picker.hex.setFocus()
        palette.picker.hex.selectAll()
        QTest.keyClicks(palette.picker.hex, '#beefee')
        self.assertEqual(palette.picker.hex.text(), '#beefee')
        self.assertEqual(self.view.tool, 'select')
        palette.hide()

    def test_title_survives_object_undo_and_save_as(self):
        self.window.rename_board('Имя внутри доски')
        before = self.view.scene().document().objects
        self.view.scene().insert(ObjectData('text', payload=dict(self.view.text_style, text='a')))
        self.view.commit(before, 'Добавить')
        self.view.undo()
        self.assertEqual(self.view.scene().document().title, 'Имя внутри доски')
        self.view.undo()
        self.assertEqual(self.view.scene().document().title, 'Новая доска')
        self.view.redo()
        self.view.redo()
        path = Path(self.temp.name) / 'другое имя.board'
        self.assertTrue(self.window.save_document(path))
        self.assertEqual(storage.load_document(path).title, 'Имя внутри доски')

    def test_bundled_font_and_round_handles(self):
        from board_app.items import make_item
        item = make_item(ObjectData('text', payload=dict(self.view.text_style, text='Текст')))
        self.assertEqual(QFontInfo(item.font()).family(), 'Noto Sans')
        self.assertTrue(all(isinstance(handle, QGraphicsEllipseItem) for handle in item._handles.values()))
        self.assertEqual(QFontInfo(self.window.properties.font_size.font()).family(), 'Noto Sans')

    def test_highlighter_outline_is_opaque(self):
        from board_app.items import make_item
        item = make_item(ObjectData('stroke', payload=dict(mode='highlighter', color='#ffcc00',
                                                         width=10, points=[[10, 15], [40, 15]])))
        item.setSelected(True)
        image = QImage(60, 30, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        item.paint(painter, QStyleOptionGraphicsItem())
        painter.end()
        self.assertAlmostEqual(image.pixelColor(25, 15).alphaF(), .35, delta=.01)
        border = image.pixelColor(25, 10)
        self.assertEqual(border.name(), '#2553c7')
        self.assertEqual(border.alpha(), 255)

    def test_mixed_modes_switch_and_undo(self):
        for mode in ('brush', 'highlighter'):
            item = self.view.scene().insert(ObjectData('stroke', payload=dict(
                self.view.stroke_styles[mode], mode=mode, points=[[0, 0], [10, 10]])))
            item.setSelected(True)
        before = self.view.scene().document().objects
        self.window.properties.mode.click()
        self.assertTrue(all(item.payload()['mode'] == 'brush' for item in self.view.scene().by_id.values()))
        self.view.undo()
        self.assertEqual(self.view.scene().document().objects, before)

    def test_notification_visible_without_status_bar(self):
        self.window.show()
        self.app.processEvents()
        self.window.statusBar().showMessage('Ошибка записи сессии')
        self.assertTrue(self.window.notification.isVisible())
        self.assertIn('Ошибка', self.window.notification.text())
        self.assertFalse(self.window.statusBar().isVisible())
        self.window.statusBar().clearMessage()
        self.assertFalse(self.window.notification.isVisible())

    def test_panel_background_does_not_draw_on_canvas(self):
        self.window.show()
        self.app.processEvents()
        self.view.set_tool('brush')
        for panel in self.window.floating_panels + [self.window.properties]:
            before = self.view.scene().document().objects
            QTest.mouseClick(panel, Qt.MouseButton.LeftButton, pos=QPoint(3, 3))
            self.assertEqual(self.view.scene().document().objects, before, panel.objectName())

    def test_save_and_close_commit_pending_title(self):
        path = Path(self.temp.name) / 'saved.board'
        self.window.save_document(path)
        self.window.show()
        self.app.processEvents()
        editor = self.window.title_editor
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        editor.setText('Saved title')
        self.window.save_action.trigger()
        self.assertEqual(storage.load_document(path).title, 'Saved title')
        self.assertFalse(self.window.dirty)
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        editor.setText('Session title')
        self.window.close()
        self.assertEqual(storage.load_session(self.window.session_path)[0].title, 'Session title')

    def test_history_state_tracks_entering_and_leaving_text(self):
        self.window.show()
        self.app.processEvents()
        self.window.rename_board('History')
        self.assertTrue(self.window.undo_action.isEnabled())
        item = self.view.scene().insert(ObjectData('text', payload=dict(self.view.text_style, text='abc')))
        self.view._edit(item, self.view.scene().document().objects)
        self.assertFalse(self.window.undo_action.isEnabled())
        self.view.finish_interaction()
        self.assertTrue(self.window.undo_action.isEnabled())

    def test_unmodified_title_exits_editing_on_every_blur(self):
        self.window.show()
        self.app.processEvents()
        for _ in range(3):
            QTest.mouseClick(self.window.title_editor, Qt.MouseButton.LeftButton)
            self.view.setFocus()
            self.app.processEvents()
            self.assertTrue(self.window.title_editor.isReadOnly())

    def test_legacy_untitled_session_stays_named_after_save(self):
        self.window.close()
        storage.save_session(self.window.session_path,
                             BoardDocument.from_dict(dict(version=1, objects=[])), None, False)
        from board_app.window import MainWindow
        restored = MainWindow(self.window.data_dir)
        self.addCleanup(restored.close)
        self.assertEqual(restored.view.scene().title, 'Новая доска')
        self.assertFalse(restored.dirty)
        path = Path(self.temp.name) / 'different.board'
        restored.save_document(path)
        self.assertEqual(storage.load_document(path).title, 'Новая доска')

    def test_ctrl_i_does_not_import(self):
        self.window.show()
        self.app.processEvents()
        self.view.setFocus()
        with patch.object(self.window, 'import_image') as imported:
            QTest.keyClick(self.view.viewport(), Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
            imported.assert_not_called()

    def test_tooltip_keeps_hotkey_after_selection(self):
        self.view.set_tool('brush')
        self.assertIn('B', self.window.tool_buttons['brush'].toolTip())
        self.view.set_tool('text')
        self.assertIn('T', self.window.tool_buttons['text'].toolTip())
        self.window.rename_board('История')
        self.assertIn('Ctrl+Z', self.window.undo_action.toolTip())

    def test_new_board_does_not_inherit_uncommitted_title(self):
        from PyQt6.QtWidgets import QMessageBox
        self.window.show()
        self.app.processEvents()
        editor = self.window.title_editor
        QTest.mouseClick(editor, Qt.MouseButton.LeftButton)
        editor.setText('Old board draft')
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Discard):
            self.assertTrue(self.window.new_document())
        self.assertTrue(editor.isReadOnly())
        self.assertEqual(editor.text(), 'Новая доска')
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.assertEqual(self.view.scene().title, 'Новая доска')
        self.assertFalse(self.window.dirty)

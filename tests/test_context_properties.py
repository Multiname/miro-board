import tempfile
import unittest
from pathlib import Path

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from board_app.model import BoardDocument, ObjectData
from board_app.window import MainWindow


class ContextPropertiesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.window = MainWindow(Path(folder.name))
        self.addCleanup(self.window.close)
        self.window.show()
        self.app.processEvents()

    def test_panel_shows_for_tool_and_selection_only(self):
        panel = self.window.properties
        self.assertFalse(panel.isVisible())
        self.window.view.set_tool('brush')
        self.assertTrue(panel.isVisible())
        self.window.view.set_tool('select')
        self.assertFalse(panel.isVisible())

    def test_palette_add_remove_and_board_isolation(self):
        panel = self.window.properties
        self.window.view.set_tool('text')
        panel.choose_color()
        self.assertTrue(hasattr(panel, 'palette'))
        palette = panel.palette
        palette.add_color('#123abc')
        self.assertEqual(self.window.view.text_style['color'], '#123abc')
        self.assertIn('#123abc', palette.colors)
        palette.remove_color('#123abc')
        self.assertNotIn('#123abc', palette.colors)
        self.assertEqual(self.window.view.text_style['color'], '#123abc')

    def test_format_empty_editor_does_not_delete_it(self):
        view = self.window.view
        view.set_tool('text')
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(350, 250))
        self.assertIsNotNone(view._editor)
        item = view._editor
        self.window.properties.bold.click()
        self.window.properties.font_size.setFocus()
        self.app.processEvents()
        self.window.properties.font_size.setValue(32)
        self.assertIs(view._editor, item)
        self.assertTrue(item.payload()['bold'])
        self.assertEqual(item.payload()['font_size'], 32)
        view.setFocus()
        QTest.keyClicks(view.viewport(), 'hello')
        view.finish_interaction()
        self.assertEqual(len(view.scene().by_id), 1)
        self.assertEqual(next(iter(view.scene().by_id.values())).toPlainText(), 'hello')

    def test_layer_controls_for_image(self):
        from tests.test_model import board_data
        view = self.window.view
        document = BoardDocument.from_dict(board_data())
        view.scene().set_document(document)
        obj = document.objects[-1]
        view.scene().by_id[obj.id].setSelected(True)
        panel = self.window.properties
        self.assertTrue(hasattr(panel, 'back'))
        panel.back.click()
        self.assertEqual(view.scene().by_id[obj.id].zValue(), 0)

    def test_picker_accepts_hex_and_cancel_keeps_palette(self):
        panel = self.window.properties
        view = self.window.view
        view.set_tool('brush')
        panel.choose_color()
        palette = panel.palette
        old = list(palette.colors)
        palette.add.click()
        palette.picker.hex.setText('#bad')
        self.assertFalse(palette.picker.confirm.isEnabled())
        QTest.keyClick(palette, Qt.Key.Key_Escape)
        self.assertFalse(palette.picker.isVisible())
        self.assertEqual(palette.colors, old)
        palette.add.click()
        palette.picker.hex.setText('#12AbEf')
        palette.picker.confirm.click()
        self.assertEqual(view.stroke_styles['brush']['color'], '#12abef')
        self.assertEqual(palette.colors[-1], '#12abef')
        self.assertFalse(palette.isVisible())

    def test_palette_during_empty_text_edit_preserves_cursor(self):
        view = self.window.view
        view.set_tool('text')
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(350, 250))
        item = view._editor
        panel = self.window.properties
        panel.color.click()
        panel.palette.add.click()
        panel.palette.picker.hex.setFocus()
        panel.palette.picker.hex.setText('#456789')
        panel.palette.picker.confirm.click()
        self.app.processEvents()
        self.assertIs(view._editor, item)
        QTest.keyClicks(view.viewport(), 'hello')
        self.assertEqual(item.toPlainText(), 'hello')
        self.assertEqual(item.payload()['color'], '#456789')

    def test_palette_is_global_across_boards_and_restart(self):
        palette = self.window.properties.palette
        palette.add_color('#123abc')
        palette.remove_color('#ffffff')
        self.window.view.scene().set_document(BoardDocument())
        self.assertIn('#123abc', palette.colors)
        self.assertNotIn('#ffffff', palette.colors)
        from board_app.colors import ColorPalette
        restored = ColorPalette(self.window.view, self.window.properties)
        self.assertIn('#123abc', restored.colors)
        self.assertNotIn('#ffffff', restored.colors)
        self.assertNotIn('colors', self.window.view.scene().document().to_dict().get('settings', {}))

    def test_palette_shrinks_and_picker_is_below(self):
        self.window.view.set_tool('brush')
        self.window.properties.choose_color()
        palette = self.window.properties.palette
        before = palette.height()
        for color in list(palette.colors)[4:]:
            palette.remove_color(color)
        self.app.processEvents()
        self.assertLess(palette.height(), before)
        palette.show_picker()
        self.app.processEvents()
        self.assertGreaterEqual(palette.picker.y(), palette.scroll.parentWidget().geometry().bottom())

    def test_panel_stays_inside_viewport_at_zoom_and_edges(self):
        view = self.window.view
        obj = ObjectData('text', x=1000, y=-1000, payload=dict(view.text_style, text='edge'))
        view.scene().set_document(BoardDocument([obj]))
        view.scene().by_id[obj.id].setSelected(True)
        self.window.resize(750, 400)
        view.set_zoom(3)
        self.app.processEvents()
        self.assertTrue(view.viewport().rect().contains(self.window.properties.geometry()))

    def test_switching_toolbar_tools_preserves_independent_brush_defaults(self):
        view = self.window.view
        view.set_tool('highlighter')
        view.apply_style({'color': '#123456', 'width': 22})
        view.set_tool('brush')
        view.apply_style({'color': '#654321', 'width': 9})
        self.window.tool_buttons['highlighter'].click()
        self.assertEqual(view.tool, 'highlighter')
        self.assertEqual(view.stroke_styles['highlighter'], {'color': '#123456', 'width': 22})
        self.assertEqual(view.stroke_styles['brush'], {'color': '#654321', 'width': 9})

    def test_right_click_removes_swatch_without_recoloring(self):
        view = self.window.view
        view.set_tool('brush')
        self.window.properties.choose_color()
        palette = self.window.properties.palette
        button = palette.grid.itemAtPosition(0, 0).widget()
        color = palette.colors[0]
        before = view.stroke_styles['brush'].copy()
        self.app.sendEvent(button, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(10, 10)))
        self.assertNotIn(color, palette.colors)
        self.assertEqual(view.stroke_styles['brush'], before)

    def test_gradient_changes_hex_before_adding_color(self):
        view = self.window.view
        view.set_tool('brush')
        self.window.properties.choose_color()
        palette = self.window.properties.palette
        palette.add.click()
        field = palette.picker.field
        QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(1, 140))
        QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(209, 1))
        self.assertEqual(palette.picker.hex.text().lower(), '#ff0000')
        palette.picker.confirm.click()
        self.assertEqual(view.stroke_styles['brush']['color'], '#ff0000')

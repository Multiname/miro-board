import ctypes
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from board_app.model import BoardDocument
from tests.test_model import board_data


class WindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from board_app.window import MainWindow

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.data_dir = Path(temporary.name)
        self.window = MainWindow(self.data_dir)
        self.addCleanup(self.window.close)
        self.scene = self.window.view.scene()
        self.document = BoardDocument.from_dict(board_data())
        self.scene.set_document(self.document)
        self.text, self.stroke, self.image = self.document.objects

    def select(self, *objects):
        self.scene.clearSelection()
        for obj in objects:
            self.scene.by_id[obj.id].setSelected(True)

    def payload(self, obj):
        return self.scene.by_id[obj.id].payload()

    def test_application_pin_icon(self):
        from board_app.__main__ import make_app

        self.addCleanup(self.app.setWindowIcon, self.app.windowIcon())
        app = make_app()
        self.assertFalse(app.windowIcon().isNull())
        self.assertEqual(app.windowIcon().availableSizes()[0].width(), 128)
        self.assertEqual(self.window.windowIcon().cacheKey(), app.windowIcon().cacheKey())

    def test_native_title_bar_colors(self):
        if (sys.platform != "win32" or sys.getwindowsversion().build < 22000
                or self.app.platformName() != "windows"):
            self.skipTest("Requires the native Qt platform on Windows 11")

        dwmapi = ctypes.windll.dwmapi
        set_attribute = dwmapi.DwmSetWindowAttribute
        applied = {}

        def record_attribute(hwnd, attribute, data, size):
            result = set_attribute(hwnd, attribute, data, size)
            if result == 0:
                color = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint32)).contents.value
                applied[hwnd.value, attribute] = color
            return result

        with patch.object(dwmapi, "DwmSetWindowAttribute", side_effect=record_attribute):
            self.window.show()
            self.app.processEvents()

        hwnd = int(self.window.winId())
        self.assertEqual(applied.get((hwnd, 35)), 0xFFFFFF)
        self.assertEqual(applied.get((hwnd, 36)), 0x000000)

    def test_text_properties_apply_through_controls(self):
        self.select(self.text)
        panel = self.window.properties
        panel.font_size.setValue(25.5)
        panel.alignment.click()
        panel.alignment_buttons['right'].click()
        panel.bold.click()
        panel.italic.click()
        panel.underline.click()
        panel.set_color("#aa2233")
        style = self.payload(self.text)
        self.assertEqual(
            style,
            dict(text="Привет\nмир", font_size=25.5, alignment="right", bold=False,
                 italic=True, underline=False, color="#aa2233"),
        )

    def test_stroke_properties_apply_through_controls(self):
        self.select(self.stroke)
        panel = self.window.properties
        panel.width.setValue(8)
        panel.mode.click()
        panel.set_color("#123456")
        self.assertEqual(
            self.payload(self.stroke),
            dict(points=[[0, 0], [1, 2.5]], color="#123456", width=8, mode="brush"),
        )

    def test_selection_and_mixed_values_do_not_change_document(self):
        different = replace(self.stroke, id=self.text.id, payload={
            **self.stroke.payload, "mode": "brush", "width": 12, "color": "#000000",
        })
        self.scene.set_document(BoardDocument([different, self.stroke]))
        self.select(different, self.stroke)
        panel = self.window.properties
        self.assertIsNone(panel.mode_value)
        self.assertEqual(panel.width.text(), "Разные")
        self.assertIn("разные", panel.color.toolTip())
        self.assertEqual(self.window.view.undo_stack.count(), 0)

    def test_tiny_uniform_width_survives_refresh(self):
        self.stroke.payload["width"] = 1e-9
        self.scene.set_document(self.document)
        self.select(self.stroke)
        panel = self.window.properties
        self.assertEqual(float(panel.width.cleanText().replace(",", ".")), 1e-9)
        panel.width.interpretText()
        self.assertEqual(self.payload(self.stroke)["width"], 1e-9)
        self.assertEqual(self.window.view.undo_stack.count(), 0)

    def test_view_switches_are_independent(self):
        window = self.window
        view = window.view

        def flags():
            return view.grid_visible, view.grid_snap, view.object_snap

        window.grid_action.trigger()
        self.assertEqual(flags(), (False, True, True))
        window.grid_snap_action.trigger()
        self.assertEqual(flags(), (False, False, True))
        window.object_snap_action.trigger()
        self.assertEqual(flags(), (False, False, False))
        self.assertEqual(view.undo_stack.count(), 0)

    def test_layer_buttons_and_history_use_the_board_view(self):
        self.select(self.text)
        self.window.properties.front.click()
        self.assertGreater(self.scene.by_id[self.text.id].zValue(),
                           self.scene.by_id[self.image.id].zValue())
        self.window.undo_action.trigger()
        self.assertEqual(self.scene.document(), self.document)
        self.window.redo_action.trigger()
        self.window.properties.back.click()
        self.assertEqual(self.scene.document(), self.document)

    def test_undo_action_during_text_edit_uses_local_history(self):
        view = self.window.view
        item = self.scene.by_id[self.text.id]
        self.window.show()
        self.app.processEvents()
        view.setFocus()
        view._edit(item, self.document.objects)
        self.app.processEvents()
        original = item.toPlainText()
        QTest.keyClicks(view.viewport(), "q")
        self.assertNotEqual(item.toPlainText(), original)
        self.window.undo_action.trigger()
        self.assertEqual(item.toPlainText(), original)
        self.window.redo_action.trigger()
        self.assertNotEqual(item.toPlainText(), original)
        self.assertEqual(view.undo_stack.count(), 0)
        QTest.keyClick(view.viewport(), Qt.Key.Key_Delete)
        self.assertIn(self.text.id, self.scene.by_id)
        view.finish_interaction()

    def test_matching_color_preserves_redo_branch(self):
        self.select(self.stroke)
        color = self.stroke.payload["color"]
        self.window.properties.width.setValue(12)
        self.window.undo_action.trigger()
        self.assertTrue(self.window.view.undo_stack.canRedo())
        self.window.properties.set_color(color)
        self.assertTrue(self.window.view.undo_stack.canRedo())
        self.window.redo_action.trigger()
        self.assertEqual(self.payload(self.stroke)["width"], 12)

    def test_application_factory_sets_metadata(self):
        from board_app.__main__ import make_app

        app = make_app()
        self.assertIs(app, self.app)
        self.assertEqual(app.applicationName(), "Local Board")
        self.assertEqual(app.organizationName(), "LocalBoard")


if __name__ == "__main__":
    unittest.main()

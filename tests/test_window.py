import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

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

    def test_text_properties_apply_through_controls(self):
        self.select(self.text)
        panel = self.window.properties
        panel.font_size.setValue(25.5)
        panel.alignment.setCurrentIndex(panel.alignment.findData("right"))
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
        panel.mode.setCurrentIndex(panel.mode.findData("brush"))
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
        self.assertEqual(panel.mode.currentIndex(), -1)
        self.assertEqual(panel.width.text(), "Разные")
        self.assertEqual(panel.color.text(), "Разные")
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

    def test_named_preset_restored_and_applied_to_drawing_defaults(self):
        from board_app.window import MainWindow

        view = self.window.view
        view.set_tool("highlighter")
        self.window.properties.width.setValue(13)
        self.window.properties.set_color("#010203")
        self.window.save_current_preset("Заметки")
        self.window.close()
        reopened = MainWindow(self.data_dir)
        self.addCleanup(reopened.close)
        reopened.view.set_tool("brush")
        reopened.properties.presets.setCurrentIndex(0)
        reopened.properties.apply_preset.click()
        self.assertEqual(reopened.view.tool, "highlighter")
        self.assertEqual(reopened.view.stroke_styles["highlighter"],
                         {"color": "#010203", "width": 13})
        self.assertEqual(reopened.view.undo_stack.count(), 0)

    def test_presets_reject_bad_mode_without_replacing_existing_file(self):
        from board_app.storage import load_presets, save_presets

        path = self.data_dir / "presets.json"
        good = dict(name="Мой стиль", color="#aa22cc", width=5, mode="brush")
        save_presets(path, [good])
        for bad in ({"mode": "eraser"}, {"width": True}, {"color": "#fff"},
                    {"font_size": 12}, {"name": "  "}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                save_presets(path, [{**good, **bad}])
        self.assertEqual(load_presets(path), [good])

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

    def test_layer_actions_and_history_use_the_board_view(self):
        self.select(self.text)
        self.window.front_action.trigger()
        self.assertGreater(self.scene.by_id[self.text.id].zValue(),
                           self.scene.by_id[self.image.id].zValue())
        self.window.undo_action.trigger()
        self.assertEqual(self.scene.document(), self.document)
        self.window.redo_action.trigger()
        self.window.back_action.trigger()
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

    def test_brush_preset_leaves_selected_text_and_text_defaults_unchanged(self):
        view = self.window.view
        view.set_tool("brush")
        self.window.properties.set_color("#123456")
        self.window.properties.width.setValue(9)
        self.window.save_current_preset("Пометки")
        view.set_tool("select")
        text_defaults = view.text_style.copy()
        self.select(self.text, self.stroke)
        self.window.properties.apply_preset.click()

        self.assertEqual(self.payload(self.text), self.text.payload)
        self.assertEqual(view.text_style, text_defaults)
        self.assertEqual(self.payload(self.stroke),
                         {**self.stroke.payload, "mode": "brush", "width": 9, "color": "#123456"})
        self.assertEqual(view.undo_stack.count(), 1)

    def test_matching_preset_preserves_redo_branch(self):
        self.select(self.stroke)
        self.window.save_current_preset("Текущая кисть")
        self.window.properties.width.setValue(12)
        self.window.undo_action.trigger()
        self.assertTrue(self.window.view.undo_stack.canRedo())

        self.window.properties.apply_preset.click()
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

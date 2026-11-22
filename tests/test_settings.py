import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtTest import QSignalSpy
from PyQt6.QtWidgets import QApplication

from board_app.model import BoardDocument
from board_app.storage import load_document, load_session, save_document


class SettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_defaults_survive_file_and_are_independent(self):
        from board_app.canvas import BoardView
        view = BoardView()
        view.set_tool('text')
        view.apply_style({'font_size': 27, 'bold': True, 'color': '#123456'})
        view.set_tool('brush')
        view.apply_style({'width': 9, 'color': '#abcdef'})
        view.set_tool('highlighter')
        view.apply_style({'width': 22, 'color': '#fedcba'})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.board'
            save_document(path, view.scene().document())
            view.scene().set_document(BoardDocument())
            self.assertEqual(view.text_style['font_size'], 16)
            self.assertEqual(view.stroke_styles['brush']['width'], 4)
            view.scene().set_document(load_document(path))
        self.assertEqual(view.text_style['font_size'], 27)
        self.assertTrue(view.text_style['bold'])
        self.assertEqual(view.stroke_styles['brush'], {'width': 9, 'color': '#abcdef'})
        self.assertEqual(view.stroke_styles['highlighter'], {'width': 22, 'color': '#fedcba'})

    def test_legacy_defaults_and_snapshot_isolation(self):
        doc = BoardDocument.from_dict({'version': 1, 'objects': []})
        self.assertTrue(hasattr(doc, 'settings'))
        doc.settings['text']['font_size'] = 29
        self.assertEqual(BoardDocument().settings['text']['font_size'], 16)
        raw = doc.to_dict()
        doc.settings['text']['font_size'] = 30
        self.assertEqual(raw['settings']['text']['font_size'], 29)

    def test_invalid_settings_rejected(self):
        for settings in (None, [], {'text': None}, {'brush': []}, {'text': {'font_size': 0}}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                BoardDocument.from_dict({'version': 1, 'objects': [], 'settings': settings})

    @patch('board_app.lifecycle.AUTOSAVE_MS', 20)
    def test_defaults_only_change_is_autosaved(self):
        from board_app.window import MainWindow
        with tempfile.TemporaryDirectory() as folder:
            window = MainWindow(Path(folder))
            try:
                autosaved = QSignalSpy(window._session_timer.timeout)
                window.view.set_tool('brush')
                window.properties.width.setValue(11)
                self.assertFalse(window.dirty)
                self.assertNotIn(' *', window.windowTitle())
                self.assertEqual(window.view.undo_stack.count(), 0)
                self.assertTrue(autosaved.wait(2000))
                document, source, dirty = load_session(window.session_path)
                self.assertEqual(document.settings['brush']['width'], 11)
                self.assertIsNone(source)
                self.assertFalse(dirty)
            finally:
                window.close()
            reopened = MainWindow(Path(folder))
            try:
                self.assertEqual(reopened.view.stroke_styles['brush']['width'], 11)
                self.assertFalse(reopened.dirty)
            finally:
                reopened.close()

    def test_invalid_selection_style_does_not_change_defaults(self):
        from board_app.canvas import BoardView
        from board_app.model import ObjectData
        view = BoardView()
        item = view.scene().insert(ObjectData('stroke', payload=dict(
            view.stroke_styles['brush'], mode='brush', points=[[0, 0]])))
        item.setSelected(True)
        before = view.scene().document()
        with self.assertRaises(ValueError):
            view.apply_style({'width': -2})
        self.assertEqual(view.scene().document(), before)

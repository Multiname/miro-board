import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtTest import QSignalSpy, QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from board_app import storage
from board_app.lifecycle import AUTOSAVE_MS, FIRST_RETRY_MS
from board_app.model import BoardDocument
from board_app.window import MainWindow
from tests.test_model import board_data


class LifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.window = MainWindow(self.directory)
        self.addCleanup(self.window.close)
        self.board = BoardDocument.from_dict(board_data())
        self.scene = self.window.view.scene()
        self.file = self.directory / "Пример.board"

    def test_internal_files_cannot_be_used_as_boards(self):
        self.window.properties.palette.add_color('#123abc')
        self.assertTrue(self.window.flush_session())
        for path in (self.window.session_path, self.window.lock_path, self.directory / 'colors.json'):
            with self.subTest(path=path.name), patch.object(QMessageBox, 'warning') as warning:
                original = path.read_bytes()
                self.assertFalse(self.window.save_document(path))
                warning.assert_called_once()
                warning.reset_mock()
                self.assertFalse(self.window.open_document(path))
                self.assertIn('служебных файлов', warning.call_args.args[2])
                self.assertEqual(path.read_bytes(), original)
                self.assertIsNone(self.window.current_path)

    def test_autosave_restores_edits_separately_from_source(self):
        self.assertFalse(self.window.dirty)
        self.assertTrue(self.window.save_document(self.file))
        autosaved = QSignalSpy(self.window._session_timer.timeout)
        self.scene.set_document(self.board)
        self.assertTrue(autosaved.wait(2000))
        self.assertEqual(storage.load_session(self.window.session_path)[0], self.board)
        self.window.close()
        restored = MainWindow(self.directory)
        self.addCleanup(restored.close)
        self.assertEqual(restored.view.scene().document(), self.board)
        self.assertTrue(restored.dirty)
        self.assertEqual(restored.current_path, self.file)
        self.assertEqual(storage.load_document(self.file), BoardDocument())
        self.assertEqual(restored.view.undo_stack.count(), 0)

    def test_second_launch_cannot_overwrite_first_session(self):
        with self.assertRaises(OSError):
            MainWindow(self.directory)
        self.scene.set_document(self.board)
        self.window.close()
        self.assertEqual(storage.load_session(self.window.session_path)[0], self.board)

    def test_startup_keeps_restored_board_centered_after_maximizing(self):
        self.scene.set_document(self.board)
        self.window.close()
        restored = MainWindow(self.directory)
        self.addCleanup(restored.close)
        restored.show()
        QTest.qWait(100)
        view = restored.view
        expected = view.scene().itemsBoundingRect().center()
        actual = view.mapToScene(view.viewport().rect().center())
        self.assertLessEqual(abs(actual.x() - expected.x()), 2)
        self.assertLessEqual(abs(actual.y() - expected.y()), 2)

    def test_empty_startup_and_resize_keep_current_view_center(self):
        self.window.show()
        QTest.qWait(100)
        view = self.window.view
        center = view.mapToScene(view.viewport().rect().center())
        self.assertLessEqual(abs(center.x()), 2)
        self.assertLessEqual(abs(center.y()), 2)
        view.set_zoom(2)
        view.centerOn(1200, -800)
        center = view.mapToScene(view.viewport().rect().center())
        self.window.showNormal()
        self.window.resize(920, 640)
        QTest.qWait(100)
        actual = view.mapToScene(view.viewport().rect().center())
        self.assertLessEqual(abs(actual.x() - center.x()), 2)
        self.assertLessEqual(abs(actual.y() - center.y()), 2)

    @patch('board_app.lifecycle.AUTOSAVE_MS', 20)
    def test_live_text_is_recoverable_as_one_history_action(self):
        self.scene.set_document(self.board)
        self.window.save_document(self.file)
        item = self.scene.by_id[self.board.objects[0].id]
        view = self.window.view
        view._edit(item, self.scene.document().objects)
        autosaved = QSignalSpy(self.window._session_timer.timeout)
        item.textCursor().insertText("draft")
        self.assertTrue(autosaved.wait(2000))
        self.assertEqual(storage.load_session(self.window.session_path),
                         (self.scene.document(), self.file, True))
        self.assertTrue(item.editing)
        view.undo()
        self.assertEqual(self.scene.document(), self.board)
        self.assertFalse(self.window.dirty)
        view.redo()
        self.assertTrue(item.toPlainText().startswith("draft"))
        self.assertEqual(view.undo_stack.count(), 0)
        view.finish_interaction()
        self.assertEqual(view.undo_stack.count(), 1)
        view.undo()
        self.assertFalse(self.window.dirty)

    def test_close_and_new_flush_before_timer(self):
        self.scene.set_document(self.board)
        self.window.close()
        other = MainWindow(self.directory)
        self.addCleanup(other.close)
        self.assertEqual(other.view.scene().document(), self.board)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            self.assertTrue(other.new_document())
        other.close()
        fresh = MainWindow(self.directory)
        self.addCleanup(fresh.close)
        self.assertEqual(fresh.view.scene().document(), BoardDocument())
        self.assertFalse(fresh.dirty)

    def test_open_cancel_and_invalid_preserve_current_document(self):
        self.scene.set_document(self.board)
        storage.save_document(self.file, BoardDocument())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.window.open_document(self.file))
        self.assertEqual(self.scene.document(), self.board)
        self.file.write_text("damaged")
        with patch.object(QMessageBox, "warning"):
            self.assertFalse(self.window.open_document(self.file))
        self.assertEqual(self.scene.document(), self.board)

    def test_failed_writes_preserve_file_and_recovery(self):
        self.assertTrue(self.window.save_document(self.file))
        previous = self.file.read_bytes()
        recovery = (self.directory / "session.json").read_bytes()
        self.scene.set_document(self.board)
        with patch.object(storage, "_save_bytes", side_effect=OSError("disk")), patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.window.save_document())
            self.assertFalse(self.window.close())
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertEqual((self.directory / "session.json").read_bytes(), recovery)
        self.assertTrue(self.window.dirty)


    def test_undo_back_to_saved_document_clears_dirty(self):
        self.scene.set_document(self.board)
        self.window.save_document(self.file)
        item = self.scene.by_id[self.board.objects[0].id]
        item.setSelected(True)
        self.window.properties.front.click()
        self.assertTrue(self.window.dirty)
        self.window.undo_action.trigger()
        self.assertFalse(self.window.dirty)

    def test_undo_stroke_format_restores_clean_state_and_keeps_tool_setting(self):
        from board_app.model import ObjectData

        view = self.window.view
        stroke = self.scene.insert(ObjectData('stroke', payload=dict(
            view.stroke_styles['brush'], mode='brush', points=[[0, 0]])))
        self.assertTrue(self.window.save_document(self.file))
        stroke.setSelected(True)
        view.apply_style({'width': 11})
        self.assertTrue(self.window.dirty)
        view.undo()
        self.assertFalse(self.window.dirty)
        self.assertEqual(self.scene.by_id[stroke.object_id].payload()['width'], 4)
        self.assertEqual(view.stroke_styles['brush']['width'], 11)
        view.redo()
        self.assertTrue(self.window.dirty)

    def test_legacy_settings_only_session_restores_without_star(self):
        self.assertTrue(self.window.save_document(self.file))
        document = self.scene.document()
        document.settings['highlighter']['width'] = 25
        self.window.close()
        storage.save_session(self.window.session_path, document, self.file, True)
        restored = MainWindow(self.directory)
        self.addCleanup(restored.close)
        self.assertEqual(restored.view.stroke_styles['highlighter']['width'], 25)
        self.assertFalse(restored.dirty)

    def test_damaged_recovery_preserved_after_cancel_and_separate_save(self):
        path = self.directory / "session.json"
        self.window.close()
        path.write_bytes(b"broken")
        other = MainWindow(self.directory)
        other.view.scene().set_document(self.board)
        self.assertFalse(other.flush_session())
        with patch.object(QMessageBox, "question", side_effect=[
            QMessageBox.StandardButton.Discard, QMessageBox.StandardButton.No,
        ]) as questions:
            self.assertFalse(other.new_document())
        self.assertEqual([call.args[1] for call in questions.call_args_list],
                         ["Изменения доски", "Восстановление сессии"])
        self.assertEqual(path.read_bytes(), b"broken")
        self.assertTrue(other.save_document(self.file))
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No), patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
            self.assertTrue(other.close())
        self.assertEqual(path.read_bytes(), b"broken")

    def test_file_actions_open_centered_and_reset_history(self):
        from PyQt6.QtWidgets import QFileDialog

        self.board.objects[0].x = -6000
        doc = BoardDocument(self.board.objects[:1])
        storage.save_document(self.file, doc)
        self.window.show()
        self.app.processEvents()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.file), "")):
            self.window.open_action.trigger()
        self.assertEqual(self.scene.document(), doc)
        center = self.window.view.mapToScene(self.window.view.viewport().rect().center())
        self.assertLess((center - self.scene.itemsBoundingRect().center()).manhattanLength(), 4)
        self.assertFalse(self.window.dirty)
        self.assertEqual(self.window.view.undo_stack.count(), 0)
        copy = self.directory / "копия.board"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(copy), "")):
            self.window.save_as_action.trigger()
        self.assertEqual(storage.load_document(copy), doc)


    def test_application_translates_standard_dialog_buttons(self):
        from PyQt6.QtWidgets import QDialogButtonBox
        from board_app.__main__ import make_app

        make_app()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.assertIn("Отмен", buttons.button(QDialogButtonBox.StandardButton.Cancel).text())

    def test_draw_erase_undo_save_open_and_pending_stroke(self):
        from PyQt6.QtCore import QPoint, Qt

        self.window.show()
        self.app.processEvents()
        view = self.window.view
        target = view.viewport()
        start, end = QPoint(75, 80), QPoint(175, 80)
        view.set_tool("brush")
        QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(target, end)
        self.assertTrue(self.window.save_document(self.file))
        QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=end)
        expected = storage.load_document(self.file)
        self.assertEqual(len(expected.objects), 1)
        view.set_tool("eraser")
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=start)
        self.assertFalse(self.scene.document().objects)
        self.window.undo_action.trigger()
        self.assertEqual(self.scene.document(), expected)
        self.window.save_action.trigger()
        self.assertTrue(self.window.open_document(self.file))
        self.assertEqual(self.scene.document(), expected)
        self.assertEqual(view.undo_stack.count(), 0)


    def test_autosave_retries_after_temporary_write_failure_without_another_edit(self):
        write = storage.save_session
        failures = [OSError("temporary")]

        def fail_once(*args):
            if failures:
                raise failures.pop()
            return write(*args)

        with patch.object(storage, "save_session", side_effect=fail_once):
            timer = self.window._session_timer
            expired = QSignalSpy(timer.timeout)
            self.scene.set_document(self.board)
            self.assertTrue(timer.isActive())
            self.assertEqual(timer.interval(), AUTOSAVE_MS)
            timer.setInterval(0)
            self.assertTrue(expired.wait(2000))
            self.assertIn("temporary", self.window.statusBar().currentMessage())
            self.assertTrue(timer.isActive())
            self.assertEqual(timer.interval(), FIRST_RETRY_MS)
            timer.setInterval(0)
            self.assertTrue(expired.wait(2000))
        session = self.directory / "session.json"
        self.assertTrue(session.exists())
        self.assertEqual(storage.load_session(session), (self.board, None, True))
        self.assertFalse(self.window.statusBar().currentMessage())

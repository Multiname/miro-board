import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QSaveFile

from board_app.model import BoardDocument
from board_app.storage import load_document, save_document
from tests.test_model import board_data


class StorageTest(unittest.TestCase):
    def test_saves_and_loads_utf8_board(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "доска.json"
            document = BoardDocument.from_dict(board_data())
            save_document(path, document)
            self.assertIn("Привет", path.read_text(encoding="utf-8"))
            self.assertEqual(load_document(path), document)

    def test_atomic_save_preserves_previous_on_failure(self):
        class InterruptedSave(QSaveFile):
            def write(self, data):
                return super().write(data[:8])

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.json"
            previous = b'{"version":1,"objects":[]}'
            path.write_bytes(previous)
            with patch("board_app.storage.QSaveFile", InterruptedSave):
                with self.assertRaises(OSError):
                    save_document(path, BoardDocument())
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(Path(directory).iterdir()), [path])

    def test_distinguishes_io_from_format_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.json"
            with self.assertRaises(OSError):
                load_document(path)
            for data in (b"\xff", b"[[", b'{"version":2,"objects":[]}'):
                with self.subTest(data=data):
                    path.write_bytes(data)
                    with self.assertRaises(ValueError):
                        load_document(path)

    def test_rejects_nonfinite_json_constants_in_ignored_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.json"
            for token in ("NaN", "Infinity", "-Infinity"):
                with self.subTest(token=token):
                    path.write_text(
                        '{"version":1,"objects":[],"extra":' + token + '}',
                        encoding="utf-8",
                    )
                    with self.assertRaises(ValueError):
                        load_document(path)

    def test_rejects_oversized_load_and_save(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "board.json"
            path.write_bytes(b" " * 32)
            with patch("board_app.storage.MAX_FILE_SIZE", 16):
                with self.assertRaises(ValueError):
                    load_document(path)
                with self.assertRaises(ValueError):
                    save_document(path, BoardDocument())
            self.assertEqual(path.read_bytes(), b" " * 32)

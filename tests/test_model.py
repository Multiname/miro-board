import base64
import copy
import unittest
from uuid import uuid4

from board_app.model import BoardDocument, ObjectData


PNG_BASE64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAACXBIWXMAAA9hAAAPYQGoP6dpAAAADElEQVQImWP4//8/AAX+Av5Y8msOAAAAAElFTkSuQmCC"
PNG = base64.b64decode(PNG_BASE64)


def board_data():
    return {
        "version": 1,
        "title": "Новая доска",
        "objects": [
            {"id": str(uuid4()), "kind": "text", "x": 1.25, "y": -2, "z": 0,
             "payload": {"text": "Привет\nмир", "color": "#223344", "font_size": 18,
                         "alignment": "center", "bold": True, "italic": False,
                         "underline": True}},
            {"id": str(uuid4()), "kind": "stroke", "x": 0, "y": 0, "z": 1,
             "payload": {"points": [[0, 0], [1, 2.5]], "color": "#ffee00",
                         "width": 5, "mode": "highlighter"}},
            {"id": str(uuid4()), "kind": "image", "x": 3, "y": 4, "z": 2,
             "payload": {"data": PNG_BASE64, "width": 40, "height": 40}},
        ],
    }


class BoardDocumentTest(unittest.TestCase):
    def test_legacy_palette_is_ignored(self):
        raw = {**board_data(), 'settings': {'colors': ['#123abc']}}
        document = BoardDocument.from_dict(raw)
        self.assertNotIn('colors', document.settings)
        self.assertNotIn('settings', document.to_dict())

    def test_title_roundtrip_and_validation(self):
        document = BoardDocument(title='План проекта')
        self.assertEqual(BoardDocument.from_dict(document.to_dict()), document)
        for title in ('', '   ', 42, 'a' * 101, 'line\nbreak'):
            with self.subTest(title=title), self.assertRaises(ValueError):
                BoardDocument.from_dict(dict(version=1, objects=[], title=title))

    def test_roundtrip_all_objects(self):
        raw = board_data()
        payloads = [copy.deepcopy(obj["payload"]) for obj in raw["objects"]]
        payloads[2]["data"] = PNG
        expected = BoardDocument([
            ObjectData(id=obj["id"], kind=obj["kind"], x=obj["x"], y=obj["y"],
                       z=obj["z"], payload=payload)
            for obj, payload in zip(raw["objects"], payloads)
        ])
        self.assertEqual(expected.to_dict(), raw)
        self.assertEqual(BoardDocument.from_dict(raw), expected)

    def test_reject_invalid_document(self):
        raw = board_data()
        text, stroke, image = raw["objects"]
        invalid_objects = [
            {**text, "x": float("nan")},
            {**text, "y": 10**1000},
            {**text, "z": True},
            {**text, "id": "invalid"},
            {**text, "kind": "unknown"},
            {**stroke, "payload": {**stroke["payload"], "width": 0}},
            {**stroke, "payload": {**stroke["payload"], "points": [[0, float("inf")]]}},
            {**image, "payload": {**image["payload"], "width": -1}},
            {**image, "payload": {**image["payload"], "data": "invalid base64!"}},
            {**image, "payload": {**image["payload"], "data": "YWJj"}},
        ]
        cases = [
            {**raw, "version": 2},
            {**raw, "version": True},
            {**raw, "objects": [text, {**text, "id": text["id"].upper()}]},
            *({**raw, "objects": [obj]} for obj in invalid_objects),
        ]
        for index, invalid in enumerate(cases):
            with self.subTest(index=index):
                with self.assertRaises(ValueError):
                    BoardDocument.from_dict(invalid)

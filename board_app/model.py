"""Version 1 board data and its JSON representation."""

import base64
import re
from dataclasses import dataclass, field
from uuid import UUID, uuid4

from PyQt6.QtCore import QBuffer, QIODevice
from PyQt6.QtGui import QImageReader


FORMAT_VERSION = 1
MAX_BOARD_NUMBER = 1_000_000
MAX_IMAGE_PIXELS = 32_000_000


@dataclass
class ObjectData:
    kind: str
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    payload: dict = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid4()))


@dataclass
class BoardDocument:
    objects: list[ObjectData] = field(default_factory=list)

    def to_dict(self) -> dict:
        objects = []
        seen = set()
        for obj in self.objects:
            entry = _read_object(vars(obj), from_json=False)
            _check_unique(entry.id, seen)
            objects.append(vars(entry))
        return {"version": FORMAT_VERSION, "objects": objects}

    @classmethod
    def from_dict(cls, data: dict) -> "BoardDocument":
        if not isinstance(data, dict):
            raise ValueError("Документ должен быть объектом JSON.")
        version = data.get("version")
        if type(version) is not int or version != FORMAT_VERSION:
            raise ValueError("Неподдерживаемая версия формата доски.")
        if not isinstance(data.get("objects"), list):
            raise ValueError("Ожидался список объектов доски.")

        objects = []
        seen = set()
        for raw in data["objects"]:
            obj = _read_object(raw, from_json=True)
            _check_unique(obj.id, seen)
            objects.append(obj)
        return cls(objects)


def _check_unique(object_id: str, seen: set[str]) -> None:
    if object_id in seen:
        raise ValueError("Идентификаторы объектов доски должны быть уникальными.")
    seen.add(object_id)


def _read_object(raw: dict, *, from_json: bool) -> ObjectData:
    if not isinstance(raw, dict):
        raise ValueError("Ожидались данные объекта доски.")
    object_id = raw.get("id")
    if not isinstance(object_id, str):
        raise ValueError("Идентификатор объекта должен быть UUID.")
    try:
        object_id = str(UUID(object_id))
    except ValueError as exc:
        raise ValueError("Некорректный идентификатор объекта.") from exc

    kind = raw.get("kind")
    payload = raw.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("Отсутствуют данные объекта доски.")

    if kind == "text":
        payload = _text_payload(payload)
    elif kind == "stroke":
        payload = _stroke_payload(payload)
    elif kind == "image":
        payload = _image_payload(payload, from_json=from_json)
    else:
        raise ValueError("Неизвестный тип объекта доски.")

    return ObjectData(
        kind=kind,
        x=_number(raw.get("x"), "x"),
        y=_number(raw.get("y"), "y"),
        z=_number(raw.get("z"), "z"),
        payload=payload,
        id=object_id,
    )


def _number(value: object, name: str, *, positive: bool = False) -> float:
    lower = 0 if positive else -MAX_BOARD_NUMBER
    if type(value) not in (int, float) or not lower <= value <= MAX_BOARD_NUMBER:
        raise ValueError(f"Поле «{name}» выходит за допустимый диапазон.")
    if positive and value == 0:
        raise ValueError(f"Поле «{name}» должно быть положительным.")
    return float(value)


def _color(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", value) is None:
        raise ValueError("Цвет должен иметь формат #RRGGBB.")
    return value


def _text_payload(raw: dict) -> dict:
    text = raw.get("text")
    if not isinstance(text, str):
        raise ValueError("Некорректное содержимое текстового объекта.")
    text.encode("utf-8")
    alignment = raw.get("alignment")
    if alignment not in ("left", "center", "right"):
        raise ValueError("Некорректное выравнивание текста.")

    payload = {
        "text": text,
        "color": _color(raw.get("color")),
        "font_size": _number(raw.get("font_size"), "font_size", positive=True),
        "alignment": alignment,
    }
    for name in ("bold", "italic", "underline"):
        value = raw.get(name)
        if type(value) is not bool:
            raise ValueError(f"Поле «{name}» должно иметь логическое значение.")
        payload[name] = value
    return payload


def _stroke_payload(raw: dict) -> dict:
    mode = raw.get("mode")
    if mode not in ("brush", "highlighter"):
        raise ValueError("Неизвестный режим кисти.")
    points = raw.get("points")
    if not isinstance(points, (list, tuple)) or not points:
        raise ValueError("Штрих должен содержать хотя бы одну точку.")
    validated_points = []
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("Ожидалась пара координат точки штриха.")
        validated_points.append([_number(point[0], "x"), _number(point[1], "y")])
    return {
        "mode": mode,
        "width": _number(raw.get("width"), "width", positive=True),
        "color": _color(raw.get("color")),
        "points": validated_points,
    }


def _image_payload(raw: dict, *, from_json: bool) -> dict:
    data = raw.get("data")
    if from_json:
        if not isinstance(data, str):
            raise ValueError("Ожидалось изображение в формате base64.")
        try:
            data = base64.b64decode(data, validate=True)
        except ValueError as exc:
            raise ValueError("Некорректные данные изображения в формате base64.") from exc

    width = _number(raw.get("width"), "width", positive=True)
    height = _number(raw.get("height"), "height", positive=True)
    _check_image(data)
    if not from_json:
        data = base64.b64encode(data).decode("ascii")
    return {"width": width, "height": height, "data": data}


def _check_image(data: object) -> None:
    if not isinstance(data, bytes) or not data:
        raise ValueError("Данные изображения отсутствуют.")

    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buffer)
    size = reader.size()
    if reader.format() in (b"svg", b"svgz"):
        raise ValueError("Ожидалось растровое изображение.")
    if size.isEmpty() or size.width() * size.height() > MAX_IMAGE_PIXELS:
        raise ValueError("Некорректный или слишком большой растр изображения.")
    if reader.read().isNull():
        raise ValueError("Не удалось прочитать встроенное изображение.")

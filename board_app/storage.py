"""File I/O for local board documents."""

import json
from pathlib import Path

from PyQt6.QtCore import QIODevice, QSaveFile

from .model import BoardDocument, _color, _number


MAX_FILE_SIZE = 64 * 1024 * 1024


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"Некорректная числовая константа JSON: {token}")


def load_document(path: Path) -> BoardDocument:
    with path.open("rb") as source:
        contents = source.read(MAX_FILE_SIZE + 1)
    if len(contents) > MAX_FILE_SIZE:
        raise ValueError("Файл доски превышает допустимый размер.")
    try:
        data = json.loads(contents.decode("utf-8"), parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Файл доски должен содержать корректный JSON в UTF-8.") from exc
    return BoardDocument.from_dict(data)


def save_document(path: Path, document: BoardDocument) -> None:
    try:
        contents = json.dumps(
            document.to_dict(), ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Доска содержит данные, которые невозможно сохранить.") from exc
    if len(contents) > MAX_FILE_SIZE:
        raise ValueError("Файл доски превышает допустимый размер.")

    _save_bytes(path, contents)


def _save_bytes(path: Path, contents: bytes) -> None:
    destination = QSaveFile(str(path))
    destination.setDirectWriteFallback(False)
    if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(destination.errorString())
    if destination.write(contents) != len(contents):
        message = destination.errorString()
        destination.cancelWriting()
        raise OSError(message)
    if not destination.commit():
        raise OSError(destination.errorString())


def _validate_presets(presets: object) -> list[dict]:
    if not isinstance(presets, list):
        raise ValueError("Ожидался список пресетов кисти.")
    result = []
    names = set()
    for preset in presets:
        if not isinstance(preset, dict) or set(preset) != {"name", "color", "width", "mode"}:
            raise ValueError("Некорректные поля пресета кисти.")
        name = preset["name"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Укажите имя пресета кисти.")
        name = name.strip()
        if name in names:
            raise ValueError("Имена пресетов кисти должны быть уникальны.")
        names.add(name)
        color = _color(preset["color"])
        width = _number(preset["width"], "width", positive=True)
        mode = preset["mode"]
        if mode not in ("brush", "highlighter"):
            raise ValueError("Неизвестный режим кисти.")
        result.append(dict(name=name, color=color, width=width, mode=mode))
    return result


def load_presets(path: Path) -> list[dict]:
    try:
        with path.open("rb") as source:
            contents = source.read(MAX_FILE_SIZE + 1)
    except FileNotFoundError:
        return []
    if len(contents) > MAX_FILE_SIZE:
        raise ValueError("Файл пресетов превышает допустимый размер.")
    try:
        presets = json.loads(contents.decode("utf-8"), parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Файл пресетов должен содержать корректный JSON в UTF-8.") from exc
    return _validate_presets(presets)


def save_presets(path: Path, presets: list[dict]) -> None:
    validated = _validate_presets(presets)
    contents = json.dumps(validated, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(contents) > MAX_FILE_SIZE:
        raise ValueError("Файл пресетов превышает допустимый размер.")
    _save_bytes(path, contents)

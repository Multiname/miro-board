"""File I/O for local board documents."""

import json
from pathlib import Path

from PyQt6.QtCore import QIODevice, QSaveFile

from .model import BoardDocument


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

"""File I/O for local board documents."""

import json
from pathlib import Path

from PyQt6.QtCore import QIODevice, QSaveFile

from .model import BoardDocument


MAX_FILE_SIZE = 64 * 1024 * 1024


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"Некорректная числовая константа JSON: {token}")


def _read_json(path: Path, limit: int):
    with path.open("rb") as source:
        contents = source.read(limit + 1)
    if len(contents) > limit:
        raise ValueError("Файл доски превышает допустимый размер.")
    try:
        data = json.loads(contents.decode("utf-8"), parse_constant=_reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Файл доски должен содержать корректный JSON в UTF-8.") from exc
    return data


def load_document(path: Path) -> BoardDocument:
    return BoardDocument.from_dict(_read_json(path, MAX_FILE_SIZE))


def _encode_json(data, limit: int) -> bytes:
    try:
        contents = json.dumps(
            data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise ValueError("Доска содержит данные, которые невозможно сохранить.") from exc
    if len(contents) > limit:
        raise ValueError("Файл доски превышает допустимый размер.")

    return contents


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


def save_document(path: Path, document: BoardDocument) -> None:
    _save_bytes(path, _encode_json(document.to_dict(), MAX_FILE_SIZE))


# Source path and snapshot metadata get their own allowance.
SESSION_LIMIT = MAX_FILE_SIZE + 256 * 1024


def save_session(path, document, source, dirty):
    snapshot = {"document": document.to_dict(), "source": str(source) if source else None,
                "dirty": dirty, "version": 1}
    path.parent.mkdir(parents=True, exist_ok=True)
    _save_bytes(path, _encode_json(snapshot, SESSION_LIMIT))


def load_session(path):
    data = _read_json(path, SESSION_LIMIT)
    if (not isinstance(data, dict) or type(data.get("version")) is not int
            or data["version"] != 1 or type(data.get("dirty")) is not bool
            or "source" not in data):
        raise ValueError("Неверный формат сессии.")
    source = data["source"]
    if source is not None:
        if not isinstance(source, str) or "\0" in source or not Path(source).is_absolute():
            raise ValueError("Неверный путь в сессии.")
        source = Path(source)
    return BoardDocument.from_dict(data.get("document")), source, data["dirty"]

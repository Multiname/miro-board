"""File commands and crash recovery for the board window."""
from pathlib import Path
from dataclasses import replace

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from . import storage
from .model import BoardDocument, INVALID_TITLE_CHARACTER, MAX_TITLE_LENGTH


BUTTON = QMessageBox.StandardButton
AUTOSAVE_MS = 750
FIRST_RETRY_MS = 1500
MAX_RETRY_MS = 30_000
BOARD_FILTER = "Доски (*.board);;Все файлы (*)"


def _document_title(document, source):
    if document.title is not None:
        return document.title
    name = INVALID_TITLE_CHARACTER.sub(' ', source.stem) if source else ''
    return name[:MAX_TITLE_LENGTH].strip() or "Новая доска"


def _same_content(document, saved, source):
    return (saved is not None and _document_title(document, source) == _document_title(saved, source)
            and document.objects == saved.objects)


class DocumentLifecycle:
    def _finish_document_edit(self):
        self.title_editor.finish_edit()
        self.view.finish_interaction()

    def _init_lifecycle(self):
        self.session_path = self.data_dir / "session.json"
        self.dirty = False
        self._saved_document = BoardDocument()
        self._recovery_error = ""
        self._session_blocked = False
        self._session_timer = QTimer(self)
        self._session_timer.setSingleShot(True)
        self._retry_ms = FIRST_RETRY_MS
        self._session_timer.timeout.connect(self._autosave)
        self.view.scene().documentChanged.connect(self._document_changed)
        self.view.editingTextChanged.connect(self._document_changed)
        self.new_requested.connect(self.new_document)
        self.open_requested.connect(self.open_document)
        self.save_requested.connect(self.save_document)
        self.save_as_requested.connect(self.save_as_document)
        try:
            document, source, dirty = storage.load_session(self.session_path)
            if source:
                self._check_path(source)
            if dirty:
                # Older sessions may have marked tool settings as board edits.
                try:
                    saved = storage.load_document(source) if source else BoardDocument()
                except (ValueError, OSError):
                    saved = None
                dirty = not _same_content(document, saved, source)
            self._install(document, source, dirty)
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as exc:
            self._session_blocked = True
            self._recovery_error = f"Не удалось восстановить сессию {self.session_path}. {exc}"
            self.statusBar().showMessage(self._recovery_error)

    def _check_path(self, path):
        internal_paths = (self.session_path, self.lock_path, self.colors_path)
        if path.resolve() in {internal.resolve() for internal in internal_paths}:
            raise ValueError("Выберите файл вне служебных файлов приложения.")

    def _set_title(self):
        name = self.view.scene().title or "Новая доска"
        suffix = self.current_path.name if self.current_path is not None else 'Local Board'
        self.setWindowTitle(f"{name}{' *' if self.dirty else ''} — {suffix}")
        self.title_editor.set_title(name)
        self._position_panels()

    def _document_changed(self):
        self.dirty = not _same_content(self.view.scene().document(), self._saved_document, self.current_path)
        self._set_title()
        self._session_timer.start(AUTOSAVE_MS)

    def _install(self, document, source, dirty):
        if document.title is None:
            document = replace(document, title=_document_title(document, source))
        self.view.scene().set_document(document)
        self._session_timer.stop()
        self.current_path = source
        self._saved_document = None if dirty else document
        self.dirty = dirty
        self._set_title()
        self._center_document()
        self._center_on_show = not self.isVisible()

    def _center_document(self):
        scene = self.view.scene()
        if not scene.by_id:
            self.view.centerOn(0, 0)
            return
        self.view.centerOn(scene.itemsBoundingRect().center())

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, "_center_on_show", True):
            self._center_document()
            self._center_on_show = False

    def _autosave(self):
        if self.view.gesture_active:
            self._session_timer.start(AUTOSAVE_MS)
        else:
            self._write_session(self.view.scene().document(), self.current_path, self.dirty)

    def _write_session(self, document, source, dirty):
        if self._session_blocked or not self.session_lock.isLocked():
            return False
        try:
            storage.save_session(self.session_path, document, source, dirty)
        except (ValueError, OSError) as exc:
            self._recovery_error = f"Не удалось записать сессию {self.session_path}. {exc}"
            self.statusBar().showMessage(self._recovery_error)
            if isinstance(exc, OSError):
                self._session_timer.start(self._retry_ms)
                self._retry_ms = min(2 * self._retry_ms, MAX_RETRY_MS)
            return False
        self._retry_ms = FIRST_RETRY_MS
        if self._recovery_error:
            self.statusBar().clearMessage()
        self._recovery_error = ""
        return True

    def flush_session(self):
        self._finish_document_edit()
        self._session_timer.stop()
        return self._write_session(self.view.scene().document(), self.current_path, self.dirty)

    def _can_replace(self):
        if not self.dirty:
            return True
        result = QMessageBox.question(self, "Изменения доски", "Сохранить изменения перед продолжением?",
                                      BUTTON.Save | BUTTON.Discard | BUTTON.Cancel, BUTTON.Cancel)
        return result == BUTTON.Discard or (result == BUTTON.Save and self.save_document())

    def _allow_session_replacement(self):
        if self._session_blocked:
            choice = QMessageBox.question(self, "Восстановление сессии",
                                          self._recovery_error + "\nЗаменить эту сессию новой?",
                                          BUTTON.Yes | BUTTON.No, BUTTON.No)
            if choice != BUTTON.Yes:
                return False
            self._session_blocked = False
        return True

    def _replace(self, document, source):
        if not self._allow_session_replacement():
            return False
        if not self._write_session(document, source, False):
            QMessageBox.warning(self, "Не удалось сменить доску", self._recovery_error)
            return False
        self._install(document, source, False)
        return True

    def new_document(self):
        self._finish_document_edit()
        return self._can_replace() and self._replace(BoardDocument(), None)

    def open_document(self, path=None):
        self._finish_document_edit()
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, "Открыть доску", "", BOARD_FILTER)
        if not path:
            return False
        try:
            path = Path(path).resolve()
            self._check_path(path)
            document = storage.load_document(path)
            was_dirty = self.dirty
            if not self._can_replace():
                return False
            if was_dirty and not self.dirty and path == self.current_path:
                document = storage.load_document(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Не удалось открыть доску", str(exc))
            return False
        return self._replace(document, path)

    def save_as_document(self):
        self._finish_document_edit()
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить доску как",
                                              str(self.current_path or "Доска.board"), BOARD_FILTER)
        return bool(path) and self.save_document(Path(path))

    def save_document(self, path=None):
        self._finish_document_edit()
        if path is None:
            if self.current_path is None:
                return self.save_as_document()
            path = self.current_path
        try:
            path = Path(path).resolve()
            self._check_path(path)
            document = self.view.scene().document()
            storage.save_document(path, document)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Не удалось сохранить доску", f"{path}\n{exc}")
            return False
        self._saved_document = document
        self.current_path = path
        self.dirty = False
        self._set_title()
        self.flush_session()
        return True

    def closeEvent(self, event):
        if not self.session_lock.isLocked():
            event.accept()
            return
        self._finish_document_edit()
        if self._session_blocked and not self.dirty:
            self._session_timer.stop()
            self.session_lock.unlock()
            event.accept()
            return
        while True:
            if self._allow_session_replacement() and self.flush_session():
                self.session_lock.unlock()
                event.accept()
                return
            choice = QMessageBox.warning(
                self, "Не удалось сохранить сессию",
                self._recovery_error + "\nПовторите запись, сохраните доску в отдельный файл или отмените закрытие.",
                BUTTON.Retry | BUTTON.Save | BUTTON.Cancel, BUTTON.Cancel)
            if choice == BUTTON.Retry:
                continue
            if choice == BUTTON.Save and self.save_as_document():
                self._session_timer.stop()
                self.session_lock.unlock()
                event.accept()
            else:
                event.ignore()
            return

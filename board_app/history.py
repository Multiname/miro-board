"""Undo commands that apply only changed board objects."""

from copy import deepcopy

from PyQt6.QtGui import QUndoCommand

from board_app.model import ObjectData


class RenameCommand(QUndoCommand):
    def __init__(self, scene, title):
        super().__init__('Переименовать доску')
        self.scene = scene
        self.before, self.after = scene.title, title
        self.setObsolete(self.before == self.after)

    def _apply(self, title):
        self.scene.title = title
        self.scene.documentChanged.emit()

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


class DocumentCommand(QUndoCommand):
    def __init__(self, controller, before: list[ObjectData], after: list[ObjectData], label: str):
        super().__init__(label)
        self._controller = controller
        before_by_id = {obj.id: obj for obj in before}
        after_by_id = {obj.id: obj for obj in after}
        self._before = deepcopy([obj for obj in before if obj != after_by_id.get(obj.id)])
        self._after = deepcopy([obj for obj in after if obj != before_by_id.get(obj.id)])
        self._added_ids = [obj.id for obj in self._after if obj.id not in before_by_id]
        self._removed_ids = [obj.id for obj in self._before if obj.id not in after_by_id]
        self.setObsolete(not self._before and not self._after)

    def redo(self) -> None:
        self._controller.replace_objects(deepcopy(self._after), self._removed_ids.copy())

    def undo(self) -> None:
        self._controller.replace_objects(deepcopy(self._before), self._added_ids.copy())

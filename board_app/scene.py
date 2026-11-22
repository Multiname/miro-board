"""Board document projection and stable stacking of equal-layer objects."""
from copy import deepcopy

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGraphicsScene

from board_app.items import item_to_data, make_item
from board_app.model import BoardDocument, MAX_BOARD_NUMBER, default_settings


class BoardScene(QGraphicsScene):
    documentChanged = pyqtSignal()
    documentResetting = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.by_id = {}
        self._order = {}
        self.settings = default_settings()
        self.title = 'Новая доска'
        limit = MAX_BOARD_NUMBER
        self.setSceneRect(-2 * limit, -2 * limit, 4 * limit, 4 * limit)

    def document(self):
        return BoardDocument([item_to_data(self.by_id[key]) for key in self._order if key in self.by_id],
                             deepcopy(self.settings), self.title)

    def set_document(self, document):
        self.documentResetting.emit()
        self.clear()
        self.by_id.clear()
        self._order.clear()
        self.settings = deepcopy(document.settings)
        self.title = document.title
        self.replace_objects(document.objects, [])

    def insert(self, obj):
        item = make_item(obj)
        self.addItem(item)
        self.by_id[obj.id] = item
        self._order.setdefault(obj.id, None)
        return item

    def remove(self, item):
        self.removeItem(item)
        del self.by_id[item.object_id]

    def replace_objects(self, objects, removed_ids):
        for key in removed_ids:
            if key in self.by_id:
                self.remove(self.by_id[key])
        restack = False
        for obj in objects:
            old = self.by_id.get(obj.id)
            if old is not None and item_to_data(old) == obj:
                continue
            selected = old is not None and old.isSelected()
            if old is not None:
                self.remove(old)
            self.insert(obj).setSelected(selected)
            restack = True
        if restack:
            above = {}
            for key in reversed(self._order):
                item = self.by_id.get(key)
                if item is not None:
                    z = item.zValue()
                    if z in above:
                        item.stackBefore(above[z])
                    above[z] = item
        self.documentChanged.emit()

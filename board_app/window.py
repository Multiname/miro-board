"""Main application window and actions."""

from pathlib import Path

from PyQt6.QtCore import QLockFile, QStandardPaths, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup
from PyQt6.QtWidgets import (
    QCheckBox, QDockWidget, QFileDialog, QFrame, QGroupBox, QInputDialog, QLabel,
    QMainWindow, QMessageBox, QScrollArea, QToolBar, QVBoxLayout, QWidget,
)

from .canvas import BoardView
from .lifecycle import DocumentLifecycle
from .items import StrokeItem
from .properties import PropertyPanel
from .storage import load_presets, save_presets


TOOLS = (
    ("select", "Выделение", "Выделить или переместить объект"),
    ("text", "Текст", "Добавить текст"),
    ("brush", "Кисть", "Нарисовать непрозрачный штрих"),
    ("highlighter", "Хайлайтер", "Нарисовать полупрозрачный штрих"),
    ("eraser", "Ластик", "Стереть штрих целиком"),
)

WINDOW_STYLE = """
QMainWindow, QDockWidget { background: #f5f7fb; color: #1b2537; }
QMainWindow::separator { background: #d9e0eb; width: 1px; height: 1px; }
QMenuBar, QToolBar { background: #ffffff; padding: 3px 5px; spacing: 4px; }
QToolBar { border: none; }
QToolBar#tools { background: #f5f7fb; padding: 9px 7px; }
QToolButton { color: #1b2537; border: 1px solid transparent; border-radius: 5px;
              padding: 5px 8px; }
QToolButton:hover { background: #eaf0fa; }
QToolButton:checked { color: #154c9e; background: #e1edff; border-color: #a6c6f3; }
QDockWidget::title { background: #ebf0f8; padding: 6px 12px; }
QGroupBox { color: #37455d; font-weight: 600; border: 1px solid #d4dce9;
            border-radius: 6px; margin-top: 9px; padding: 5px; }
QGroupBox::title { subcontrol-origin: margin; left: 9px; padding: 0px 4px; }
QGroupBox QWidget { font-weight: normal; }
QStatusBar { background: #f5f7fb; color: #41516a; }
"""


class MainWindow(DocumentLifecycle, QMainWindow):
    new_requested = pyqtSignal()
    open_requested = pyqtSignal()
    save_requested = pyqtSignal()
    save_as_requested = pyqtSignal()

    def __init__(self, data_dir: Path | None = None):
        super().__init__()
        self.data_dir = Path(data_dir) if data_dir is not None else Path(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
        )
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lock_path = self.data_dir / "session.lock"
        self.session_lock = QLockFile(str(self.lock_path))
        self.session_lock.setStaleLockTime(0)
        if not self.session_lock.tryLock(0):
            raise OSError(f"Не удалось заблокировать каталог {self.data_dir}. "
                          "Закройте другое окно доски или проверьте права записи.")
        self.current_path: Path | None = None
        self.presets_path = self.data_dir / "presets.json"
        self.presets = []
        self.setWindowTitle("Новая доска — Local Board")
        self.resize(1100, 720)
        self.setStyleSheet(WINDOW_STYLE)
        self.view = BoardView(self)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCentralWidget(self.view)

        self._build_commands()
        self._build_tools()
        self._build_properties()
        self.selection_status = QLabel()
        self.zoom_status = QLabel()
        self.statusBar().addPermanentWidget(self.selection_status)
        self.statusBar().addPermanentWidget(self.zoom_status)
        self.statusBar().setSizeGripEnabled(False)

        scene = self.view.scene()
        scene.selectionChanged.connect(self._refresh_selection)
        scene.documentChanged.connect(self._refresh_selection)
        self.view.toolChanged.connect(self._refresh_tool)
        self.view.zoomChanged.connect(self._refresh_status)
        self._refresh_tool(self.view.tool)
        self._refresh_selection()
        try:
            self.presets = load_presets(self.presets_path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(f"Не удалось загрузить пресеты кисти. {exc}")
        self.properties.set_presets(self.presets)
        self._init_lifecycle()

    def _action(self, title, callback, shortcut=None):
        action = QAction(title, self)
        action.triggered.connect(callback)
        if shortcut is not None:
            action.setShortcut(shortcut)
        return action

    def _build_commands(self):
        file_menu = self.menuBar().addMenu("Файл")
        edit_menu = self.menuBar().addMenu("Правка")
        self.view_menu = self.menuBar().addMenu("Вид")
        top = QToolBar("Файл и история", self)
        top.setMovable(False)
        self.addToolBar(top)

        self.new_action = self._action("Новая", lambda: self.new_requested.emit(), "Ctrl+N")
        self.open_action = self._action("Открыть…", lambda: self.open_requested.emit(), "Ctrl+O")
        self.save_action = self._action("Сохранить", lambda: self.save_requested.emit(), "Ctrl+S")
        self.save_as_action = self._action(
            "Сохранить как…", lambda: self.save_as_requested.emit(), "Ctrl+Shift+S"
        )
        self.import_action = self._action("Добавить изображение…", self.import_image, "Ctrl+I")
        file_menu.addActions([self.new_action, self.open_action, self.save_action, self.save_as_action])
        file_menu.addSeparator()
        file_menu.addAction(self.import_action)
        file_menu.addSeparator()
        file_menu.addAction(self._action("Выход", self.close, "Alt+F4"))
        top.addActions([self.new_action, self.open_action, self.save_action])
        top.addSeparator()

        # BoardView also handles local text history while an editor is active.
        self.undo_action = self._action("Отменить", self.view.undo, "Ctrl+Z")
        self.redo_action = self._action("Повторить", self.view.redo, "Ctrl+Shift+Z")
        top.addActions([self.undo_action, self.redo_action])
        edit_menu.addActions([self.undo_action, self.redo_action])
        edit_menu.addSeparator()
        self.front_action = self._action("На передний план", lambda: self.view.change_layer(True))
        self.back_action = self._action("На задний план", lambda: self.view.change_layer(False))
        edit_menu.addActions([self.front_action, self.back_action])

    def _build_tools(self):
        tools_menu = self.menuBar().addMenu("Инструменты")
        rail = QToolBar("Инструменты", self)
        rail.setObjectName("tools")
        rail.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, rail)
        group = QActionGroup(self)
        group.setExclusive(True)
        self.tool_actions = {}
        for key, label, description in TOOLS:
            action = self._action(label, lambda checked, key=key: self.view.set_tool(key))
            action.setToolTip(description)
            action.setCheckable(True)
            group.addAction(action)
            self.tool_actions[key] = action
            tools_menu.addAction(action)
            rail.addAction(action)
            button = rail.widgetForAction(action)
            button.setMinimumWidth(105)
        tools_menu.addSeparator()
        tools_menu.addAction(self.import_action)
        rail.addSeparator()
        import_button = rail.addAction("Изображение…")
        import_button.setToolTip(self.import_action.text())
        import_button.triggered.connect(self.import_image)

    def _build_properties(self):
        dock = QDockWidget("Свойства", self)
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        dock.setMinimumWidth(270)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        scroll = QScrollArea(dock)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        dock.setWidget(scroll)

        content = QWidget()
        scroll.setWidget(content)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.properties = PropertyPanel(self.view)
        self.properties.saveRequested.connect(self._prompt_preset_name)
        self.properties.presetRequested.connect(self.apply_brush_preset)
        layout.addWidget(self.properties)

        view_options = QGroupBox("Холст")
        view_layout = QVBoxLayout(view_options)
        view_layout.setSpacing(4)
        self.grid_action = self._view_switch("Показывать сетку", "grid_visible", view_layout)
        self.grid_snap_action = self._view_switch("Привязка к сетке", "grid_snap", view_layout)
        self.object_snap_action = self._view_switch(
            "Привязка к объектам", "object_snap", view_layout
        )
        outer = QVBoxLayout()
        outer.setContentsMargins(12, 0, 12, 12)
        outer.addWidget(view_options)
        layout.addLayout(outer)
        layout.addStretch()

    def _view_switch(self, label, attribute, layout):
        action = QAction(label, self)
        action.setCheckable(True)
        action.setChecked(getattr(self.view, attribute))
        self.view_menu.addAction(action)
        checkbox = QCheckBox(label)
        checkbox.setChecked(action.isChecked())
        checkbox.toggled.connect(action.setChecked)
        action.toggled.connect(checkbox.setChecked)
        action.toggled.connect(lambda value: self._set_view_option(attribute, value))
        layout.addWidget(checkbox)
        return action

    def _set_view_option(self, attribute, value):
        setattr(self.view, attribute, value)
        self.view.viewport().update()

    def _refresh_tool(self, tool):
        self.tool_actions[tool].setChecked(True)
        self.properties.refresh()

    def _refresh_selection(self):
        self.properties.refresh()
        selected = bool(self.view.scene().selectedItems())
        self.front_action.setEnabled(selected)
        self.back_action.setEnabled(selected)
        self._refresh_status()

    def _refresh_status(self):
        self.selection_status.setText(f"Выбрано: {len(self.view.scene().selectedItems())}")
        self.zoom_status.setText(f"Масштаб: {self.view.zoom:.0%}   ")

    def import_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Добавить изображение", "",
            "Растровые изображения (*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tif *.tiff);;Все файлы (*)",
        )
        if path:
            try:
                self.view.add_image(Path(path))
                self.view.set_tool("select")
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "Не удалось добавить изображение", str(exc))

    def _prompt_preset_name(self):
        name, accepted = QInputDialog.getText(self, "Пресет кисти", "Имя пресета")
        if accepted:
            self.save_current_preset(name)

    def save_current_preset(self, name):
        style = self.properties.stroke_preset()
        if style is None:
            return
        name = name.strip()
        new_preset = dict(name=name, **style)
        replacements = [new_preset if p["name"] == name else p for p in self.presets]
        if all(p["name"] != name for p in self.presets):
            replacements.append(new_preset)
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            save_presets(self.presets_path, replacements)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Не удалось сохранить пресет", str(exc))
            return
        self.presets = replacements
        self.properties.set_presets(self.presets, name)

    def apply_brush_preset(self, style):
        selected = self.view.scene().selectedItems()
        selected_strokes = self.view.tool == "select" and any(
            isinstance(item, StrokeItem) for item in selected
        )
        if not selected_strokes:
            self.view.set_tool(style["mode"])
        self.view.apply_style(style, strokes_only=True)
        self.properties.refresh()

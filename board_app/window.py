"""Main application window and actions."""

import ctypes
import sys
from pathlib import Path

from PyQt6.QtCore import QEvent, QLockFile, QStandardPaths, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QLabel,
    QMainWindow, QMessageBox, QToolButton,
)

from .canvas import BoardView
from .lifecycle import DocumentLifecycle
from .icons import icon
from .properties import PropertyPanel
from .fonts import load_fonts
from .history import RenameCommand
from .model import validate_title
from .ui import STYLE, BoardMenu, PopupState, TitleEdit, ToolButton, floating_panel


TOOLS = (
    ("select", "Выделение"),
    ("text", "Текст"),
    ("brush", "Кисть"),
    ("highlighter", "Хайлайтер"),
    ("eraser", "Ластик"),
)

ZOOM_STEPS = (10, 15, 20, 33, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500, 600, 700, 800)
HOTKEYS = dict(select='V', text='T', brush='B', highlighter='H', eraser='E', image='I')
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def _set_white_title_bar(window):
    if (sys.platform != "win32" or sys.getwindowsversion().build < 22000
            or QApplication.platformName() != "windows"):
        return

    hwnd = ctypes.c_void_p(int(window.winId()))
    set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
    for attribute, value in (
        (DWMWA_USE_IMMERSIVE_DARK_MODE, 0),
        (DWMWA_CAPTION_COLOR, 0xFFFFFF),
        (DWMWA_TEXT_COLOR, 0x000000),
    ):
        data = ctypes.c_uint32(value)
        set_attribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))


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
        self.colors_path = self.data_dir / 'colors.json'
        self.lock_path = self.data_dir / "session.lock"
        self.session_lock = QLockFile(str(self.lock_path))
        self.session_lock.setStaleLockTime(0)
        if not self.session_lock.tryLock(0):
            raise OSError(f"Не удалось заблокировать каталог {self.data_dir}. "
                          "Закройте другое окно доски или проверьте права записи.")
        self.current_path: Path | None = None
        self.setWindowTitle("Новая доска — Local Board")
        self.resize(1100, 720)
        self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)
        self.setMinimumSize(720, 360)
        load_fonts()
        app = QApplication.instance()
        if not getattr(app, '_board_tooltip_style', False):
            app.setStyleSheet(app.styleSheet() + '\nQToolTip { color: white; background: #20201d; '
                              'border: none; border-radius: 7px; padding: 7px 10px; }')
            app._board_tooltip_style = True
        self.setFont(app.font())
        self.setStyleSheet(STYLE)
        self.view = BoardView(self)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setCentralWidget(self.view)

        self._build_commands()
        self._build_tools()
        self._build_properties()
        self._build_header()
        self._build_zoom()
        self.view.viewportMoved.connect(self._anchor_panels)
        self.statusBar().hide()
        self.statusBar().messageChanged.connect(self._show_notification)
        self.notification = QLabel(self.view.viewport())
        self.notification.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.notification.setStyleSheet('background: #fff1d6; color: #332a16; padding: 10px; border-radius: 8px;')
        self.notification.setWordWrap(True)
        self.notification.hide()
        self.view.viewport().installEventFilter(self)
        self.view.importRequested.connect(lambda: self.import_image())
        self.view.undo_stack.canUndoChanged.connect(self._refresh_history)
        self.view.undo_stack.canRedoChanged.connect(self._refresh_history)

        scene = self.view.scene()
        scene.selectionChanged.connect(self._refresh_selection)
        scene.documentChanged.connect(self._refresh_selection)
        self.view.toolChanged.connect(self._refresh_tool)
        self.view.zoomChanged.connect(self._refresh_status)
        self.view.zoomChanged.connect(self._position_panels)
        self.view.editingTextChanged.connect(self._refresh_selection)
        self._refresh_tool(self.view.tool)
        self._refresh_selection()
        self._init_lifecycle()
        self._set_title()
        self._position_panels()

    def showEvent(self, event):
        super().showEvent(event)
        _set_white_title_bar(self)
        QApplication.instance().installEventFilter(self)

    def hideEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        super().hideEvent(event)

    def _action(self, title, callback, shortcut=None):
        action = QAction(title, self)
        action.triggered.connect(callback)
        if shortcut is not None:
            action.setShortcut(shortcut)
        self.addAction(action)
        return action

    def _build_commands(self):
        self.board_menu = BoardMenu(parent=self)
        self.file_menu = file_menu = BoardMenu('Файл', self.board_menu)
        file_menu.width_scale = .75
        self.view_menu = BoardMenu('Вид', self.board_menu)
        self.board_menu.addMenu(file_menu)
        self.board_menu.addMenu(self.view_menu)

        self.new_action = self._action("Новая", lambda: self.new_requested.emit(), "Ctrl+N")
        self.open_action = self._action("Открыть…", lambda: self.open_requested.emit(), "Ctrl+O")
        self.save_action = self._action("Сохранить", lambda: self.save_requested.emit(), "Ctrl+S")
        self.save_as_action = self._action(
            "Сохранить как…", lambda: self.save_as_requested.emit(), "Ctrl+Shift+S"
        )
        self.import_action = self._action("Добавить изображение…", self.import_image)
        file_menu.addActions([self.new_action, self.open_action, self.save_action, self.save_as_action])
        # BoardView also handles local text history while an editor is active.
        self.undo_action = self._action("Отменить", self.view.undo, "Ctrl+Z")
        self.redo_action = self._action("Повторить", self.view.redo, "Ctrl+Shift+Z")
        self.copy_action = self._action("Копировать", self.view.copy_selected, "Ctrl+C")
        self.paste_action = self._action("Вставить", self.view.paste_clipboard, "Ctrl+V")

    def _button(self, panel, action, icon_name, tooltip):
        button = ToolButton(panel)
        action.setIcon(icon(icon_name))
        action.setToolTip(tooltip)
        button.setDefaultAction(action)
        button.setToolTip(tooltip)
        button.setAccessibleName(tooltip)
        button.setIconSize(QSize(22, 22))
        button.setFixedSize(42, 42)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        panel.layout().addWidget(button)
        return button

    def _build_tools(self):
        self.tools_panel = floating_panel(self.view.viewport(), 'tools', True)
        self.history_panel = floating_panel(self.view.viewport(), 'history', True)
        # Keep text editing active when the user clicks history controls.
        self.history_panel.setProperty('boardFormatting', True)
        group = QActionGroup(self)
        group.setExclusive(True)
        self.tool_actions, self.tool_buttons = {}, {}
        for key, label in TOOLS:
            action = self._action(label, lambda checked, key=key: self.view.set_tool(key))
            action.setCheckable(True)
            group.addAction(action)
            self.tool_actions[key] = action
            self.tool_buttons[key] = self._button(self.tools_panel, action, key, f'{label}  {HOTKEYS[key]}')
        self.tool_buttons['image'] = self._button(
            self.tools_panel, self.import_action, 'image', f'Изображение  {HOTKEYS["image"]}'
        )
        self._button(self.history_panel, self.undo_action, 'undo', 'Отменить  Ctrl+Z')
        self._button(self.history_panel, self.redo_action, 'redo', 'Повторить  Ctrl+Shift+Z')

    def _build_header(self):
        self.header_panel = floating_panel(self.view.viewport(), 'header')
        self.title_editor = TitleEdit(self.header_panel)
        self.title_editor.committed.connect(self.rename_board)
        self.header_panel.layout().addWidget(self.title_editor)
        self.more = QToolButton(self.header_panel)
        self.more.setIcon(icon('more'))
        self.more.setFixedSize(36, 36)
        self.more.setAccessibleName('Меню доски')
        self.more.setToolTip('Меню доски')
        self.more.clicked.connect(self._open_board_menu)
        PopupState(self.board_menu, self.more)
        self.header_panel.layout().addWidget(self.more)

    def _open_board_menu(self):
        from PyQt6.QtCore import QPoint
        self.more.setDown(False)
        self.board_menu._prepare_rows()
        self.board_menu.ensurePolished()
        first = self.board_menu.actions()[0]
        inset = self.board_menu.actionGeometry(first).left()
        point = self.more.mapToGlobal(QPoint(-inset, 0))
        point.setY(self.header_panel.mapToGlobal(QPoint(0, self.header_panel.height() + 8 - self.board_menu.shadow_margin)).y())
        self.board_menu.popup(point)

    def _build_zoom(self):
        self.zoom_panel = floating_panel(self.view.viewport(), 'zoom')
        self.zoom_out = self._button(self.zoom_panel, self._action('Уменьшить', lambda: self.step_zoom(-1)), 'minus', 'Уменьшить')
        self.zoom_status = QToolButton(self.zoom_panel)
        self.zoom_status.setFixedSize(66, 36)
        self.zoom_status.setAccessibleName('Масштаб')
        self.zoom_menu = zoom_menu = BoardMenu(parent=self.zoom_status)
        zoom_menu.centered = True
        for percent in (10, 50, 100, 200, 400, 800):
            action = zoom_menu.addAction(f'{percent}%')
            action.triggered.connect(lambda checked=False, value=percent: self.view.set_zoom(value / 100))
        self.zoom_status.clicked.connect(self._open_zoom_menu)
        PopupState(zoom_menu, self.zoom_status)
        self.zoom_panel.layout().addWidget(self.zoom_status)
        self.zoom_in = self._button(self.zoom_panel, self._action('Увеличить', lambda: self.step_zoom(1)), 'plus', 'Увеличить')
        self.zoom_in.setFixedSize(36, 36)
        self.zoom_out.setFixedSize(36, 36)
        self.floating_panels = [self.tools_panel, self.history_panel, self.header_panel, self.zoom_panel]
        for panel in self.floating_panels:
            panel.installEventFilter(self)

    def _open_zoom_menu(self):
        from PyQt6.QtCore import QPoint
        self.zoom_menu._prepare_rows()
        self.zoom_menu.ensurePolished()
        size = self.zoom_menu.sizeHint()
        point = self.zoom_panel.mapToGlobal(QPoint((self.zoom_panel.width() - size.width()) // 2,
                                                  -size.height() - 8 + self.zoom_menu.shadow_margin))
        self.zoom_menu.popup(point)

    def step_zoom(self, direction):
        percent = round(self.view.nominal_zoom * 100, 8)
        values = [value for value in ZOOM_STEPS if (value - percent) * direction > 0]
        if values:
            self.view.set_zoom((min(values) if direction > 0 else max(values)) / 100)

    def rename_board(self, title):
        try:
            title = validate_title(title)
        except ValueError:
            return
        self.view.finish_interaction()
        if title != (self.view.scene().title or 'Новая доска'):
            self.view.undo_stack.push(RenameCommand(self.view.scene(), title))
        self._set_title()
        self._position_panels()

    def _position_panels(self):
        if not hasattr(self, 'floating_panels'):
            return
        viewport = self.view.viewport()
        size = 30 if viewport.height() < 500 else 42
        for panel in (self.tools_panel, self.history_panel):
            for button in panel.findChildren(QToolButton):
                button.setFixedSize(size, size)
        for panel in self.floating_panels:
            panel.adjustSize()
        if hasattr(self, 'notification'):
            self.notification.setFixedWidth(max(200, viewport.width() - 180))
            self.notification.adjustSize()
        self._anchor_panels()

    def _anchor_panels(self):
        viewport = self.view.viewport()
        total = self.tools_panel.height() + self.history_panel.height() + 8
        top = max(64, (viewport.height() - total) // 2)
        self.tools_panel.move(10, top)
        self.history_panel.move(10, top + self.tools_panel.height() + 8)
        self.header_panel.move(10, 10)
        self.zoom_panel.move(viewport.width() - self.zoom_panel.width() - 10,
                             viewport.height() - self.zoom_panel.height() - 10)
        if hasattr(self, 'notification') and self.notification.isVisible():
            self.notification.move(80, 68)
        self.properties.reposition()

    def _show_notification(self, message):
        self.notification.setText(message)
        self.notification.setVisible(bool(message))
        self._position_panels()
        self.notification.raise_()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and self.isActiveWindow():
            # Windows scan codes identify physical keys regardless of layout.
            scan = event.nativeScanCode()
            ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            alt = bool(event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier))
            commands = {0x31: self.new_action, 0x18: self.open_action,
                        0x1f: self.save_as_action if shift else self.save_action}
            focus = QApplication.focusWidget()
            if focus is self.view or focus is self.view.viewport() or focus is None:
                commands.update({0x2c: self.redo_action if shift else self.undo_action,
                                 0x2e: self.copy_action, 0x2f: self.paste_action})
            action = commands.get(scan) if ctrl and not alt else None
            if action is not None:
                if event.type() == QEvent.Type.KeyPress:
                    action.trigger()
                event.accept()
                return True
        if watched is self.view.viewport() and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self._position_panels)
        elif watched in getattr(self, 'floating_panels', ()) and event.type() == QEvent.Type.Enter:
            self.view.hide_tool_cursor()
        return super().eventFilter(watched, event)

    def _refresh_history(self, *args):
        editor = self.view._editor
        self.undo_action.setEnabled(editor.document().isUndoAvailable() if editor else self.view.undo_stack.canUndo())
        self.redo_action.setEnabled(editor.document().isRedoAvailable() if editor else self.view.undo_stack.canRedo())

    def _build_properties(self):
        self.properties = PropertyPanel(self.view)
        self.grid_action = self._view_switch("Показывать сетку", "grid_visible")
        self.grid_snap_action = self._view_switch("Привязка к сетке", "grid_snap")
        self.object_snap_action = self._view_switch("Привязка к объектам", "object_snap")
        self.center_action = QAction("Вернуть фокус в центр холста", self)
        self.center_action.triggered.connect(self._center_document)
        self.view_menu.addAction(self.center_action)

    def _view_switch(self, label, attribute):
        action = QAction(label, self)
        action.setCheckable(True)
        action.setChecked(getattr(self.view, attribute))
        self.view_menu.addAction(action)
        action.toggled.connect(lambda value: self._set_view_option(attribute, value))
        return action

    def _set_view_option(self, attribute, value):
        setattr(self.view, attribute, value)
        self.view.viewport().update()

    def _refresh_tool(self, tool):
        self.tool_actions[tool].setChecked(True)
        self.properties.refresh()

    def _refresh_selection(self):
        self.properties.refresh()
        self._refresh_status()

    def _refresh_status(self):
        self.zoom_status.setText(f'{self.view.nominal_zoom:.0%}')
        self.zoom_out.setEnabled(self.view.nominal_zoom > .1 + 1e-9)
        self.zoom_in.setEnabled(self.view.nominal_zoom < 8 - 1e-9)
        self._refresh_history()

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

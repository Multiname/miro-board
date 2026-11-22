"""Saved board colors and an inline HSV/HEX picker."""
import re
import json

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QLayout,
    QToolButton, QVBoxLayout, QWidget,
)

from .icons import color_icon, icon
from .model import _color


DEFAULT_COLORS = (
    "#fff9b1", "#ffdf43", "#b88600", "#ffffff", "#f8d3b0", "#ff9d48",
    "#a64b00", "#e6e6e6", "#ffc4c4", "#ff5964", "#cc0000", "#aaaaaa",
    "#aff0ca", "#25c653", "#007a2e", "#595959", "#c6dcff", "#6495ed",
    "#305bb5", "#202124", "#dfd9ff", "#9680ef", "#6530df",
)


def tool_button(name, tooltip, parent=None):
    button = QToolButton(parent)
    button.setIcon(icon(name))
    button.setIconSize(QSize(20, 20))
    button.setFixedSize(34, 34)
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return button


class ColorField(QWidget):
    changed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(210, 152)
        self.setAccessibleName('Насыщенность, яркость и оттенок')
        self.setToolTip('Верхнее поле — насыщенность и яркость; нижняя полоса — оттенок')
        self.hue, self.saturation, self.value = 0., 0., .125
        self._drag = None

    def set_color(self, color):
        h, s, v, _ = QColor(color).getHsvF()
        self.hue = h if h >= 0 else self.hue
        self.saturation, self.value = s, v
        self.update()

    def color(self):
        return QColor.fromHsvF(self.hue, self.saturation, self.value).name()

    def paintEvent(self, event):
        p = QPainter(self)
        area = QRectF(1, 1, 208, 120)
        p.fillRect(area, QColor.fromHsvF(self.hue, 1, 1))
        white = QLinearGradient(area.topLeft(), area.topRight())
        white.setColorAt(0, QColor('white'))
        white.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(area, white)
        black = QLinearGradient(area.topLeft(), area.bottomLeft())
        black.setColorAt(0, QColor(0, 0, 0, 0))
        black.setColorAt(1, QColor('black'))
        p.fillRect(area, black)
        hue = QLinearGradient(1, 0, 209, 0)
        for step in range(7):
            hue.setColorAt(step / 6, QColor.fromHsvF(step / 6, 1, 1))
        p.fillRect(QRectF(1, 134, 208, 12), hue)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor('#222222'), 3))
        point = QPointF(1 + 208 * self.saturation, 1 + 120 * (1 - self.value))
        p.drawEllipse(point, 5, 5)
        p.setPen(QPen(QColor('white'), 2))
        p.drawEllipse(point, 5, 5)
        p.setBrush(QColor.fromHsvF(self.hue, 1, 1))
        p.drawEllipse(QPointF(1 + 208 * self.hue, 140), 7, 7)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = 'hue' if event.position().y() >= 128 else 'sv'
            self._pick(event.position())

    def mouseMoveEvent(self, event):
        if self._drag:
            self._pick(event.position())

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = None

    def _pick(self, point):
        x = max(0., min(1., (point.x() - 1) / 208))
        if self._drag == 'hue':
            self.hue = x
        else:
            self.saturation = x
            self.value = 1 - max(0., min(1., (point.y() - 1) / 120))
        self.update()
        self.changed.emit(self.color())


class ColorPicker(QWidget):
    accepted = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        self.field = ColorField()
        layout.addWidget(self.field)
        row = QHBoxLayout()
        self.hex = QLineEdit()
        self.hex.setMaxLength(7)
        self.hex.setAccessibleName('Цвет HEX')
        self.hex.setToolTip('Цвет в формате #RRGGBB')
        self.hex.textChanged.connect(self._hex_changed)
        self.hex.returnPressed.connect(self.accept)
        row.addWidget(self.hex)
        self.confirm = tool_button('check', 'Добавить цвет')
        self.confirm.clicked.connect(self.accept)
        row.addWidget(self.confirm)
        layout.addLayout(row)
        self.field.changed.connect(self.hex.setText)

    def set_color(self, color):
        self.hex.setText(color.upper())

    def _hex_changed(self, text):
        valid = re.fullmatch(r'#[0-9a-fA-F]{6}', text) is not None
        self.confirm.setEnabled(valid)
        self.hex.setStyleSheet('' if valid else 'QLineEdit { border: 1px solid #d44; }')
        if valid:
            self.field.set_color(text)

    def accept(self):
        if self.confirm.isEnabled():
            self.accepted.emit(self.hex.text().lower())


class ColorPalette(QFrame):
    selected = pyqtSignal(str)

    def __init__(self, view, parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setProperty('boardFormatting', True)
        self.setObjectName('colorPalette')
        self.current_color = None
        self.colors_path = view.window().colors_path
        self.colors = list(DEFAULT_COLORS)
        try:
            raw = json.loads(self.colors_path.read_text(encoding='utf-8'))
            if not isinstance(raw, list) or len(raw) > 256:
                raise ValueError('Некорректная палитра')
            self.colors = list(dict.fromkeys(_color(c).lower() for c in raw))
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.warning(self, 'Не удалось загрузить цвета', str(exc))
        self.setStyleSheet('''
            QFrame#colorPalette { background: white; border: 1px solid #e1e5eb; border-radius: 12px; }
            QToolButton { border: none; border-radius: 17px; padding: 0; background: transparent; }
            QToolButton:hover { background: #edf2fa; }
            QLineEdit { padding: 6px; border: 1px solid #dce1e9; border-radius: 4px; color: #202124; background: white; }
            QLabel { color: #505c70; }
            QScrollArea, QScrollArea > QWidget > QWidget { background: white; }
        ''')
        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.setContentsMargins(12, 12, 12, 12)
        palette = QWidget()
        column = QVBoxLayout(palette)
        column.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFixedWidth(230)
        self.swatches = QWidget()
        self.grid = QGridLayout(self.swatches)
        self.grid.setContentsMargins(8, 0, 8, 0)
        self.grid.setSpacing(4)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.scroll.setWidget(self.swatches)
        column.addWidget(self.scroll)
        layout.addWidget(palette)
        self.picker = ColorPicker()
        self.picker.accepted.connect(self.add_color)
        self.picker.setFixedWidth(230)
        layout.addWidget(self.picker, alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.picker.hide()

    def rebuild(self):
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        colors = self.colors
        for index, color in enumerate(colors):
            button = QToolButton()
            button.setFixedSize(34, 34)
            button.setIconSize(QSize(32, 32))
            button.setIcon(color_icon(color, color == self.current_color))
            button.setToolTip(f'{color.upper()} · ПКМ — удалить')
            button.setAccessibleName(color.upper())
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda checked=False, color=color: self.choose(color))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(lambda point, color=color: self.remove_color(color))
            self.grid.addWidget(button, index // 5, index % 5)
        self.add = tool_button('plus', 'Добавить цвет')
        self.add.setEnabled(len(colors) < 256)
        self.add.clicked.connect(self.show_picker)
        self.grid.addWidget(self.add, len(colors) // 5, len(colors) % 5)
        self._fit_height()

    def open_at(self, position, color):
        self.current_color = color
        self.picker.hide()
        self.rebuild()
        self.adjustSize()
        self.move(position)
        self.show()
        self._clamp()

    def _fit_height(self):
        reserved = 30 + (self.picker.sizeHint().height() + 8 if not self.picker.isHidden() else 0)
        available = max(38, self.screen().availableGeometry().height() - reserved)
        self.scroll.setFixedHeight(min(264, available, (len(self.colors) // 5 + 1) * 38))

    def _clamp(self):
        bounds = self.screen().availableGeometry()
        self.move(max(bounds.left(), min(self.x(), bounds.right() - self.width() + 1)),
                  max(bounds.top(), min(self.y(), bounds.bottom() - self.height() + 1)))

    def show_picker(self):
        self.picker.set_color(self.current_color or '#202124')
        self.picker.show()
        self._fit_height()
        self.adjustSize()
        self._clamp()

    def choose(self, color):
        self.current_color = color
        self.selected.emit(color)
        self.hide()

    def add_color(self, color):
        if re.fullmatch(r'#[0-9a-fA-F]{6}', color) is None:
            return
        color = color.lower()
        colors = self.colors
        if color not in colors:
            if len(colors) >= 256:
                return
            colors.append(color)
            self.save_colors()
        self.choose(color)

    def remove_color(self, color):
        colors = self.colors
        if color in colors:
            colors.remove(color)
            self.save_colors()
            self.rebuild()
            self.scroll.parentWidget().layout().invalidate()
            self.scroll.parentWidget().layout().activate()
            self.layout().invalidate()
            self.layout().activate()
            self.adjustSize()
            self._clamp()

    def save_colors(self):
        from .storage import _save_bytes
        from PyQt6.QtWidgets import QMessageBox
        try:
            _save_bytes(self.colors_path, json.dumps(self.colors).encode("utf-8"))
        except OSError as exc:
            QMessageBox.warning(self, "Не удалось сохранить цвета", str(exc))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.picker.isVisible():
            self.picker.hide()
            self._fit_height()
            self.adjustSize()
        else:
            super().keyPressEvent(event)

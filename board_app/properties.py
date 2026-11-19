"""Context-sensitive formatting controls for the board."""

from contextlib import ExitStack

from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout,
    QGroupBox, QHBoxLayout, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from .items import StrokeItem, TextItem
from .model import MAX_BOARD_NUMBER


STROKE_MODES = (("Кисть", "brush"), ("Хайлайтер", "highlighter"))
ALIGNMENTS = (("Слева", "left"), ("По центру", "center"), ("Справа", "right"))
TEXT_STYLES = (("Жирный", "bold"), ("Курсив", "italic"), ("Подчёркивание", "underline"))


class PropertyPanel(QWidget):
    saveRequested = pyqtSignal()
    presetRequested = pyqtSignal(dict)

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(6)

        self.color = QPushButton("Выбрать…")
        self.color.clicked.connect(self.choose_color)
        self.color.setToolTip("Цвет текста или штриха")
        appearance = QGroupBox("Оформление")
        color_layout = self._form(appearance)
        color_layout.addRow("Цвет", self.color)
        layout.addWidget(appearance)

        self.text_group = QGroupBox("Текст")
        text_layout = self._form(self.text_group)
        self.font_size = self._number("font_size")
        self.font_size.setSuffix(" пт")
        self.alignment = self._choice("alignment", ALIGNMENTS)
        text_layout.addRow("Размер", self.font_size)
        text_layout.addRow("Выравнивание", self.alignment)
        for label, key in TEXT_STYLES:
            checkbox = QCheckBox(label)
            setattr(self, key, checkbox)
            checkbox.clicked.connect(lambda value, key=key: self._apply(key, value))
            text_layout.addRow(checkbox)
        layout.addWidget(self.text_group)

        self.stroke_group = QGroupBox("Штрих")
        stroke_layout = self._form(self.stroke_group)
        self.width = self._number("width")
        self.mode = self._choice("mode", STROKE_MODES)
        stroke_layout.addRow("Толщина", self.width)
        stroke_layout.addRow("Режим", self.mode)
        layout.addWidget(self.stroke_group)

        self.preset_group = QGroupBox("Пресеты кисти")
        preset_layout = QVBoxLayout(self.preset_group)
        preset_layout.setSpacing(4)
        self.presets = QComboBox()
        self.presets.setPlaceholderText("Нет пресетов")
        self.presets.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.presets.setMinimumContentsLength(8)
        self.presets.currentIndexChanged.connect(self._preset_choice_changed)
        preset_layout.addWidget(self.presets)
        preset_buttons = QHBoxLayout()
        self.apply_preset = QPushButton("Применить")
        self.apply_preset.clicked.connect(self._request_preset)
        self.save_preset = QPushButton("Записать…")
        self.save_preset.setToolTip("Сохранить текущие цвет, толщину и режим кисти под именем")
        self.save_preset.clicked.connect(self.saveRequested)
        preset_buttons.addWidget(self.apply_preset)
        preset_buttons.addWidget(self.save_preset)
        preset_layout.addLayout(preset_buttons)
        layout.addWidget(self.preset_group)
        layout.addStretch()

        self._controls = [
            self.font_size, self.alignment, self.bold, self.italic, self.underline,
            self.width, self.mode,
        ]

    @staticmethod
    def _form(group):
        layout = QFormLayout(group)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.setVerticalSpacing(3)
        return layout

    def _number(self, key):
        editor = QDoubleSpinBox()
        editor.setRange(0, MAX_BOARD_NUMBER)
        editor.setDecimals(3)
        editor.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        editor.setMinimumWidth(84)
        editor.setSpecialValueText("Разные")
        editor.setKeyboardTracking(False)
        editor.valueChanged.connect(lambda value: self._apply(key, value) if value > 0 else self.refresh())
        return editor

    @staticmethod
    def _show_number(editor, value):
        # A positive imported value can round to the spin box minimum. Keep its
        # exact display there, and reserve the mixed label for an actual mix.
        minimum_text = "Разные" if value is None else str(value)
        editor.setSpecialValueText(minimum_text)
        editor.setValue(value or 0)

    def _choice(self, key, options):
        editor = QComboBox()
        editor.setPlaceholderText("Разные")
        for label, value in options:
            editor.addItem(label, value)
        editor.currentIndexChanged.connect(
            lambda index: self._apply(key, editor.itemData(index)) if index >= 0 else None
        )
        return editor

    def _styles(self):
        tool = self.view.tool
        selected = self.view.scene().selectedItems()
        texts = [item.payload() for item in selected if isinstance(item, TextItem)]
        strokes = [item.payload() for item in selected if isinstance(item, StrokeItem)]
        if tool == "select":
            return texts, strokes
        if tool == "text":
            return texts or [self.view.text_style], []
        if tool in self.view.stroke_styles:
            return [], [dict(self.view.stroke_styles[tool], mode=tool)]
        return [], []

    @staticmethod
    def _common(styles, key):
        values = {style[key] for style in styles}
        return next(iter(values)) if len(values) == 1 else None

    def _apply(self, key, value):
        texts, strokes = self._styles()
        affected = [style for style in texts + strokes if key in style]
        if affected and self._common(affected, key) != value:
            self.view.apply_style({key: value})
        self.refresh()

    def set_color(self, color):
        self._apply("color", color)

    def choose_color(self):
        texts, strokes = self._styles()
        color = QColor(self._common(texts + strokes, "color") or "#202124")
        chosen = QColorDialog.getColor(color, self, "Выберите цвет")
        if chosen.isValid():
            self.set_color(chosen.name())

    def refresh(self):
        texts, strokes = self._styles()
        self.text_group.setVisible(bool(texts))
        self.stroke_group.setVisible(bool(strokes))
        color = self._common(texts + strokes, "color")
        self.color.setEnabled(bool(texts or strokes))
        self.color.setText(color.upper() if color else ("Разные" if texts or strokes else "Выбрать…"))
        if color:
            shade = "#171d2b" if QColor(color).lightnessF() > 0.59 else "#ffffff"
            self.color.setStyleSheet(f"QPushButton {{ background: {color}; color: {shade}; }}")
        else:
            self.color.setStyleSheet("")
        with ExitStack() as blockers:
            for control in self._controls:
                blockers.enter_context(QSignalBlocker(control))
            self._show_number(self.font_size, self._common(texts, "font_size"))
            self.alignment.setCurrentIndex(self.alignment.findData(self._common(texts, "alignment")))
            self._show_number(self.width, self._common(strokes, "width"))
            self.mode.setCurrentIndex(self.mode.findData(self._common(strokes, "mode")))
            for _, key in TEXT_STYLES:
                checkbox = getattr(self, key)
                value = self._common(texts, key)
                checkbox.setTristate(value is None)
                state = Qt.CheckState.PartiallyChecked
                if value is not None:
                    state = Qt.CheckState.Checked if value else Qt.CheckState.Unchecked
                checkbox.setCheckState(state)
        self.save_preset.setEnabled(self.stroke_preset() is not None)
        self._preset_choice_changed()

    def stroke_preset(self):
        _, strokes = self._styles()
        values = {key: self._common(strokes, key) for key in ("color", "width", "mode")}
        return None if None in values.values() else values

    def set_presets(self, presets, selected_name=None):
        with QSignalBlocker(self.presets):
            self.presets.clear()
            for preset in presets:
                self.presets.addItem(preset["name"], preset)
            if selected_name is not None:
                self.presets.setCurrentIndex(self.presets.findText(selected_name))
        self._preset_choice_changed()

    def _preset_choice_changed(self):
        self.apply_preset.setEnabled(self.presets.currentIndex() >= 0)

    def _request_preset(self):
        preset = self.presets.currentData()
        if preset is not None:
            self.presetRequested.emit({key: preset[key] for key in ("color", "width", "mode")})

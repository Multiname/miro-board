"""Floating, selection-sensitive formatting controls for the board."""
from contextlib import ExitStack
from pathlib import Path

from PyQt6.QtCore import QEvent, QPoint, QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QPainter
from PyQt6.QtWidgets import QDoubleSpinBox, QFrame, QHBoxLayout, QWidget, QStyle, QStyleOptionSpinBox
from .ui import BUTTON_STYLE, PopupState, shadow

from .colors import ColorPalette, tool_button
from .icons import color_icon, icon
from .items import StrokeItem, TextItem
from .model import MAX_BOARD_NUMBER

ALIGNMENTS = (("Слева", "left"), ("По центру", "center"), ("Справа", "right"))
TEXT_STYLES = (("Жирный", "bold"), ("Курсив", "italic"), ("Подчёркивание", "underline"))


class PropertyNumber(QDoubleSpinBox):
    finished = pyqtSignal()

    def _apply_pointer_state(self, step, number_hover, tracking):
        changed = (self.property('popupStep') != step
                   or bool(self.property('numberHover')) != number_hover
                   or bool(self.property('popupTracking')) != tracking)
        if not changed:
            return
        self.setProperty('popupStep', step)
        self.setProperty('numberHover', number_hover)
        self.setProperty('popupTracking', tracking)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        if self.property('numberHover'):
            option = QStyleOptionSpinBox()
            self.initStyleOption(option)
            arrow = self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option,
                                               QStyle.SubControl.SC_SpinBoxUp, self)
            number = self.rect()
            number.setRight(arrow.left() - 1)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor('#f1f1ef'))
            painter.drawRoundedRect(number, 4, 4)
            painter.end()
        super().paintEvent(event)

    def set_number_hover(self, global_point):
        hovered = False
        if global_point is not None and self.isVisible():
            option = QStyleOptionSpinBox()
            self.initStyleOption(option)
            local = self.mapFromGlobal(global_point)
            arrows = (QStyle.SubControl.SC_SpinBoxUp, QStyle.SubControl.SC_SpinBoxDown)
            hovered = self.rect().contains(local) and not any(
                self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,
                                            option, control, self).contains(local)
                for control in arrows
            )
        self._apply_pointer_state(self.property('popupStep') or '', hovered,
                                  bool(self.property('popupTracking')))

    def set_popup_pointer(self, point, tracking):
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        step = ''
        number_hover = False
        if point is not None and self.isVisible():
            local = self.mapFromGlobal(point)
            arrows = (('up', QStyle.SubControl.SC_SpinBoxUp),
                      ('down', QStyle.SubControl.SC_SpinBoxDown))
            number_hover = self.rect().contains(local)
            for name, control in arrows:
                if self.style().subControlRect(QStyle.ComplexControl.CC_SpinBox,
                                               option, control, self).contains(local):
                    step = name
                    number_hover = False
        self._apply_pointer_state(step, number_hover, tracking)

    def eventFilter(self, watched, event):
        if watched is self.lineEdit():
            if event.type() in (QEvent.Type.Enter, QEvent.Type.MouseMove):
                self.set_number_hover(QCursor.pos())
            elif event.type() == QEvent.Type.Leave and not self.property('popupTracking'):
                self.set_number_hover(None)
        return super().eventFilter(watched, event)

    def focusInEvent(self, event):
        self._initial_value = self.value()
        self.lineEdit().setReadOnly(False)
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.lineEdit().setReadOnly(True)

    def mousePressEvent(self, event):
        if event.position().x() < self.width() - 22:
            self.lineEdit().setReadOnly(False)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape):
            if event.key() == Qt.Key.Key_Escape:
                self.setValue(getattr(self, '_initial_value', self.value()))
            else:
                self.interpretText()
            self.lineEdit().deselect()
            self.clearFocus()
            self.finished.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def stepBy(self, steps):
        super().stepBy(steps)
        self.lineEdit().deselect()
        self.lineEdit().setReadOnly(True)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.position().x() >= self.width() - 22:
            self.lineEdit().deselect()
            self.clearFocus()
            self.finished.emit()

    def textFromValue(self, value):
        return super().textFromValue(value).rstrip('0').rstrip(self.locale().decimalPoint())


class PropertyPanel(QFrame):
    def __init__(self, view, parent=None):
        super().__init__(parent or view.viewport())
        self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
        self.view = view
        self._formatting = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setProperty('boardFormatting', True)
        self.setObjectName('contextProperties')
        self.setStyleSheet(BUTTON_STYLE + '''
            QFrame#contextProperties { background: white; border: 1px solid #dde3eb; border-radius: 10px; }
            QDoubleSpinBox { font-family: "Noto Sans"; color: #202124; background: white; border: none;
                                      border-radius: 4px; padding: 4px; min-height: 24px; }
        ''')
        shadow(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 6, 7, 6)
        layout.setSpacing(5)
        self.text_group = QWidget()
        text_layout = QHBoxLayout(self.text_group)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(3)
        self.font_size = self._number('font_size', 'Размер текста, пт')
        text_layout.addWidget(self.font_size)
        for label, key in TEXT_STYLES:
            button = tool_button(key, label)
            button.setCheckable(True)
            button.clicked.connect(lambda value, key=key: self._apply(key, value))
            setattr(self, key, button)
            text_layout.addWidget(button)
        self.alignment = tool_button('left', 'Выравнивание текста')
        self.alignment_popup = QWidget(self, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                                       | Qt.WindowType.NoDropShadowWindowHint)
        self.alignment_popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.alignment_popup.setProperty('boardFormatting', True)
        PopupState(self.alignment_popup, self.alignment)
        surface = QFrame(self.alignment_popup)
        surface.setObjectName('alignmentSurface')
        surface.setStyleSheet('QFrame#alignmentSurface { background: white; border: 1px solid #ededeb; border-radius: 10px; }')
        shadow(surface)
        popup_layout = QHBoxLayout(self.alignment_popup)
        popup_layout.setContentsMargins(16, 16, 16, 16)
        popup_layout.addWidget(surface)
        alignment_layout = QHBoxLayout(surface)
        alignment_layout.setContentsMargins(6, 6, 6, 6)
        alignment_layout.setSpacing(2)
        self.alignment_buttons = {}
        for label, value in ALIGNMENTS:
            button = tool_button(value, label)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, value=value: self._choose_alignment(value))
            alignment_layout.addWidget(button)
            self.alignment_buttons[value] = button
        self.alignment.clicked.connect(self._open_alignment)
        text_layout.addWidget(self.alignment)
        layout.addWidget(self.text_group)
        self.stroke_group = QWidget()
        stroke_layout = QHBoxLayout(self.stroke_group)
        stroke_layout.setContentsMargins(0, 0, 0, 0)
        self.mode = tool_button('brush', 'Кисть / хайлайтер')
        self.mode_value = None
        self.mode.clicked.connect(self._toggle_mode)
        stroke_layout.addWidget(self.mode)
        self.width = self._number('width', 'Толщина штриха')
        stroke_layout.addWidget(self.width)
        layout.addWidget(self.stroke_group)
        self.color = tool_button('plus', 'Цвет')
        self.color.clicked.connect(self.choose_color)
        layout.addWidget(self.color)
        self.separator = QFrame()
        self.separator.setFrameShape(QFrame.Shape.VLine)
        self.separator.setStyleSheet('color: #e1e6ed;')
        layout.addWidget(self.separator)
        self.back = tool_button('back', 'На задний план')
        self.front = tool_button('front', 'На передний план')
        self.back.clicked.connect(lambda: self.view.change_layer(False))
        self.front.clicked.connect(lambda: self.view.change_layer(True))
        layout.addWidget(self.back)
        layout.addWidget(self.front)
        self.palette = ColorPalette(view, self)
        self.palette.selected.connect(self.set_color)
        view.scene().documentResetting.connect(self.palette.hide)
        self._controls = [self.font_size, self.alignment, self.bold, self.italic,
                          self.underline, self.width, self.mode]
        view.panningChanged.connect(self._panning_changed)
        view.viewport().installEventFilter(self)
        view.horizontalScrollBar().valueChanged.connect(self.reposition)
        view.verticalScrollBar().valueChanged.connect(self.reposition)
        view.zoomChanged.connect(self.reposition)
        self.hide()

    def _open_alignment(self):
        self.alignment_popup.adjustSize()
        shadow_top = self.alignment_popup.layout().contentsMargins().top()
        point = self.alignment.mapToGlobal(QPoint((self.alignment.width() - self.alignment_popup.width()) // 2,
                                                  self.alignment.height() + 10 - shadow_top))
        bounds = self.screen().availableGeometry()
        self.alignment_popup.move(max(bounds.left(), min(point.x(), bounds.right() - self.alignment_popup.width() + 1)),
                                  max(bounds.top(), min(point.y(), bounds.bottom() - self.alignment_popup.height() + 1)))
        self.alignment_popup.show()

    def _choose_alignment(self, value):
        self._apply('alignment', value)
        self.alignment_popup.hide()
        self._return_to_editor()

    def _toggle_mode(self):
        if self.view.tool == 'select':
            self._apply('mode', 'highlighter' if self.mode_value == 'brush' else 'brush')

    def _number(self, key, tooltip):
        editor = PropertyNumber()
        editor.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.UpDownArrows)
        editor.lineEdit().installEventFilter(editor)
        editor.lineEdit().setMouseTracking(True)
        assets = (Path(__file__).parent / 'assets').as_posix()
        editor.setStyleSheet('''
            QDoubleSpinBox { border: none; border-radius: 4px; padding: 2px 22px 2px 4px;
                background: transparent; }
            QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right;
                width: 20px; height: 16px; border: none; background: transparent; }
            QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
                width: 20px; height: 16px; border: none; background: transparent; }
            QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover { background: #f1f1ef; }
            QDoubleSpinBox[popupTracking="true"]::up-button, QDoubleSpinBox[popupTracking="true"]::down-button { background: transparent; }
            QDoubleSpinBox[popupStep="up"]::up-button, QDoubleSpinBox[popupStep="down"]::down-button { background: #f1f1ef; }
            QDoubleSpinBox::up-arrow { image: url("%s/chevron-up.svg"); width: 12px; height: 8px; }
            QDoubleSpinBox::down-arrow { image: url("%s/chevron-down.svg"); width: 12px; height: 8px; }
        ''' % (assets, assets))
        editor.setRange(0, MAX_BOARD_NUMBER)
        editor.setDecimals(3)
        editor.setFixedWidth(71)
        editor.setToolTip(tooltip)
        editor.setAccessibleName(tooltip)
        editor.setSpecialValueText('Разные')
        editor.setKeyboardTracking(False)
        editor.valueChanged.connect(lambda value: self._apply(key, value) if value > 0 else self.refresh())
        editor.finished.connect(self._finish_number)
        return editor

    def _finish_number(self):
        self.view.setFocus()
        self._return_to_editor()

    def enterEvent(self, event):
        self.view.hide_tool_cursor()
        super().enterEvent(event)

    def _return_to_editor(self):
        if self.view._editor is not None:
            self.view.setFocus()
            self.view._editor.setFocus()

    @staticmethod
    def _show_number(editor, value):
        editor.setSpecialValueText('Разные' if value is None else str(value))
        editor.setValue(value or 0)

    def _styles(self):
        tool = self.view.tool
        selected = self.view.scene().selectedItems()
        texts = [item.payload() for item in selected if isinstance(item, TextItem)]
        strokes = [item.payload() for item in selected if isinstance(item, StrokeItem)]
        if tool == 'select':
            return texts, strokes
        if tool == 'text':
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
        if affected:
            self._formatting = True
            try:
                self.view.apply_style({key: value})
                self.refresh()
            finally:
                self._formatting = False
        else:
            self.refresh()

    def set_color(self, color):
        self._apply('color', color)
        self._return_to_editor()

    def choose_color(self):
        texts, strokes = self._styles()
        self.palette.open_at(self.color.mapToGlobal(QPoint(0, self.color.height() + 9)),
                             self._common(texts + strokes, 'color'))

    def refresh(self):
        texts, strokes = self._styles()
        selected = bool(self.view.scene().selectedItems()) and self.view.tool in ('select', 'text')
        visible = bool(texts or strokes or selected)
        self.text_group.setVisible(bool(texts))
        self.stroke_group.setVisible(bool(strokes))
        self.mode.setVisible(bool(strokes) and self.view.tool == "select")
        self.color.setVisible(bool(texts or strokes))
        self.front.setVisible(selected)
        self.back.setVisible(selected)
        self.separator.setVisible(selected and bool(texts or strokes))
        color = self._common(texts + strokes, 'color')
        self.color.setIcon(color_icon(color))
        self.color.setToolTip('Цвет: ' + (color.upper() if color else 'разные'))
        with ExitStack() as blockers:
            for control in self._controls:
                blockers.enter_context(QSignalBlocker(control))
            self._show_number(self.font_size, self._common(texts, 'font_size'))
            alignment = self._common(texts, 'alignment')
            self.alignment.setIcon(icon(alignment or 'alignment-mixed'))
            self.alignment.setToolTip('Выравнивание: ' + (dict((v, l) for l, v in ALIGNMENTS).get(alignment, 'разное')))
            for value, button in self.alignment_buttons.items():
                button.setChecked(value == alignment)
            self._show_number(self.width, self._common(strokes, 'width'))
            self.mode_value = self._common(strokes, 'mode')
            self.mode.setIcon(icon(self.mode_value or 'brush'))
            label = {'brush': 'Кисть → хайлайтер', 'highlighter': 'Хайлайтер → кисть'}.get(self.mode_value, 'Разные режимы → кисть')
            self.mode.setToolTip(label)
            self.mode.setAccessibleName(label)
            for _, key in TEXT_STYLES:
                getattr(self, key).setChecked(self._common(texts, key) is True)
        self.setVisible(visible and not self.view.panning)
        if visible:
            self.adjustSize()
            self.reposition()
            self.raise_()
        else:
            self.palette.hide()
            self.alignment_popup.hide()

    def _panning_changed(self, active):
        if active:
            self.hide()
            self.palette.hide()
            self.alignment_popup.hide()
        else:
            self.refresh()

    def reposition(self, *args):
        if self._formatting or not self.isVisible():
            return
        viewport = self.view.viewport()
        x = (viewport.width() - self.size().width()) // 2
        y = 14
        selected = self.view.scene().selectedItems()
        if self.view.tool != 'select':
            button = getattr(self.view.window(), 'tool_buttons', {}).get(self.view.tool)
            if button is not None:
                anchor = button.mapTo(viewport, QPoint(button.width() + 16, 0))
                x, y = anchor.x(), anchor.y()
        elif selected:
            bounds = selected[0].sceneBoundingRect()
            for item in selected[1:]:
                bounds = bounds.united(item.sceneBoundingRect())
            anchor = self.view.mapFromScene(bounds.center().x(), bounds.top())
            x = anchor.x() - self.size().width() // 2
            y = anchor.y() - self.height() - 18
        self.move(max(8, min(x, viewport.width() - self.size().width() - 8)),
                  max(8, min(y, viewport.height() - self.height() - 8)))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize or (event.type() in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease) and self.view._gesture is not None):
            QTimer.singleShot(0, self.reposition)
        return super().eventFilter(watched, event)

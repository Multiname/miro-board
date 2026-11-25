"""Reusable floating controls for the desktop board."""
from math import ceil

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QGraphicsScene, QHBoxLayout,
                             QApplication, QDoubleSpinBox, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout)
from .model import MAX_TITLE_LENGTH


STYLE = '''
* { font-family: "Noto Sans"; }
QMainWindow { background: #f5f5f5; color: #202124; }
QFrame[floating="true"] { background: white; border: 1px solid #eaeaea; border-radius: 15px; }
QToolButton { color: #202124; border: none; border-radius: 9px; padding: 4px; background: transparent; }
QToolButton:hover { background: #f1f1ef; }
QToolButton[popupHover="true"] { background: #f1f1ef; }
QToolButton:checked { background: #e7e7e5; }
QToolButton:checked:hover { background: #dcdcd9; }
QToolButton:checked[popupHover="true"] { background: #dcdcd9; }
QToolButton:checked:pressed { background: #d0d0cd; }
QToolButton:pressed { background: #d8d8d5; }
QToolButton:disabled { color: #a5a5a0; }
QToolButton::menu-indicator { image: none; width: 0px; }
QToolButton[popupOpen="true"] { background: #e7e7e5; }
QToolButton[popupOpen="true"]:hover { background: #dcdcd9; }
QToolButton[popupOpen="true"][popupHover="true"] { background: #dcdcd9; }
QToolButton[popupOpen="true"]:pressed { background: #d0d0cd; }
QToolButton[popupTracking="true"] { background: transparent; }
QToolButton:checked[popupTracking="true"], QToolButton[popupOpen="true"][popupTracking="true"] { background: #e7e7e5; }
QToolButton[popupTracking="true"][popupHover="true"] { background: #f1f1ef; }
QToolButton:checked[popupTracking="true"][popupHover="true"], QToolButton[popupOpen="true"][popupTracking="true"][popupHover="true"] { background: #dcdcd9; }
QLineEdit#boardTitle { color: #202124; background: transparent; border: 2px solid transparent; border-radius: 8px; padding: 3px 8px; font-size: 16px; }
QLineEdit#boardTitle:hover { background: #f5f5f3; }
QLineEdit#boardTitle[popupHover="true"] { background: #f5f5f3; }
QLineEdit#boardTitle[popupTracking="true"] { background: transparent; }
QLineEdit#boardTitle[popupTracking="true"][popupHover="true"] { background: #f5f5f3; }
QLineEdit#boardTitle[editing="true"] { background: white; border-color: #4262ff; }
QMenu { color: #202124; background: white; border: 1px solid #ededeb; border-radius: 14px; padding: 8px; }
QMenu::item { padding: 10px 30px 10px 12px; border-radius: 8px; }
QMenu::item:selected { background: #f1f1ef; }
QMenu::item:disabled { color: #999999; }
QMenu::separator { height: 1px; background: #ededeb; margin: 5px 8px; }
QToolTip { color: white; background: #20201d; border: none; border-radius: 7px; padding: 7px 10px; }
'''

# Shared by the main window and property popups; state precedence stays identical.
BUTTON_STYLE = STYLE[STYLE.index('QToolButton {'):STYLE.index('QLineEdit#boardTitle')]


class PopupState(QObject):
    def __init__(self, popup, button):
        super().__init__(popup)
        self.button = button
        self.tracking = False
        popup.installEventFilter(self)

    def _hover(self, point=None):
        scope = self.button.parentWidget()
        while scope is not None and not scope.property('boardFormatting') and not scope.property('floating'):
            scope = scope.parentWidget()
        if scope is None:
            return
        for editor in scope.findChildren(QDoubleSpinBox):
            if hasattr(editor, 'set_popup_pointer'):
                editor.set_popup_pointer(point, self.tracking)
        for widget in scope.findChildren((QToolButton, QLineEdit)):
            hovered = point is not None and widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(point))
            if bool(widget.property('popupHover')) != hovered or bool(widget.property('popupTracking')) != self.tracking:
                widget.setProperty('popupHover', hovered)
                widget.setProperty('popupTracking', self.tracking)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()

    def eventFilter(self, watched, event):
        if watched is self.parent() and event.type() in (QEvent.Type.Show, QEvent.Type.Hide):
            self.tracking = event.type() == QEvent.Type.Show
            if self.tracking:
                QApplication.instance().installEventFilter(self)
                self._hover(QCursor.pos())
            else:
                QApplication.instance().removeEventFilter(self)
                self._hover()
            self.button.setProperty('popupOpen', event.type() == QEvent.Type.Show)
            self.button.style().unpolish(self.button)
            self.button.style().polish(self.button)
            self.button.update()
        elif self.tracking and event.type() == QEvent.Type.MouseMove:
            self._hover(event.globalPosition().toPoint())
        return False


def shadow(widget):
    effect = QGraphicsDropShadowEffect()
    effect.setBlurRadius(14)
    effect.setOffset(0, 2)
    effect.setColor(QColor(0, 0, 0, 30))
    widget.setGraphicsEffect(effect)


def floating_panel(parent, name, vertical=False):
    frame = QFrame(parent)
    frame.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation)
    frame.setObjectName(name)
    frame.setProperty('floating', True)
    frame.setCursor(Qt.CursorShape.ArrowCursor)
    layout = (QVBoxLayout if vertical else QHBoxLayout)(frame)
    layout.setContentsMargins(6, 6, 6, 6)
    layout.setSpacing(2)
    shadow(frame)
    return frame


class BoardMenu(QMenu):
    shadow_margin = 16

    def __init__(self, title='', parent=None):
        super().__init__(title, parent)
        self.centered = False
        self.width_scale = 1.0
        self._background = QPixmap()
        self._background_key = None
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.aboutToShow.connect(self._prepare_rows)

    def surface_rect(self):
        margin = self.shadow_margin
        return self.rect().adjusted(margin, margin, -margin, -margin)

    def _render_background(self):
        dpr = self.devicePixelRatioF()
        key = (self.size(), dpr)
        if key == self._background_key:
            return self._background

        # Keep the effect off the layered window so its dirty region stays inside the menu.
        rect = QRectF(self.rect())
        scene = QGraphicsScene(rect)
        outline = QPainterPath()
        outline.addRoundedRect(QRectF(self.surface_rect()).adjusted(.5, .5, -.5, -.5), 14, 14)
        shadow(scene.addPath(outline, QPen(QColor('#ededeb')), QColor('white')))
        background = QPixmap(ceil(rect.width() * dpr), ceil(rect.height() * dpr))
        background.setDevicePixelRatio(dpr)
        background.fill(Qt.GlobalColor.transparent)
        painter = QPainter(background)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scene.render(painter, rect, rect)
        painter.end()
        self._background = background
        self._background_key = key
        return background

    def _prepare_rows(self):
        # QMenu caches native action rectangles independently of sizeHint().
        # Give its layout the same content width used by our painter.
        metrics = self.fontMetrics()
        content = max((metrics.horizontalAdvance(a.text().split('\t')[0].replace('&', ''))
                       + (metrics.horizontalAdvance(a.shortcut().toString()) + 28 if a.shortcut() else 0)
                       for a in self.actions() if a.isVisible()), default=32)
        row_style = f'QMenu {{ margin: {self.shadow_margin}px; }} QMenu::item {{ min-width: %dpx; margin-bottom: 2px; }}'
        self.setStyleSheet(row_style % (content + 24))
        if self.width_scale != 1.0:
            baseline = super().sizeHint().width() - 2 * self.shadow_margin
            reduction = baseline - round(baseline * self.width_scale)
            self.setStyleSheet(row_style % max(0, content + 24 - reduction))


    def sizeHint(self):
        size = super().sizeHint()
        metrics = self.fontMetrics()
        widths = []
        for action in self.actions():
            label = metrics.horizontalAdvance(action.text().split('\t')[0].replace('&', ''))
            shortcut = metrics.horizontalAdvance(action.shortcut().toString()) if action.shortcut() else 0
            widths.append(label + (shortcut + 28 if shortcut else 0) + 64)
        return QSize(max(size.width(), max(widths, default=80) + 2 * self.shadow_margin), size.height())

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if isinstance(parent, BoardMenu):
            action = next((a for a in parent.actions() if a.menu() is self), None)
            if action:
                row = parent.actionGeometry(action)
                inset = self.actionGeometry(self.actions()[0]).top() if self.actions() else 0
                target = parent.mapToGlobal(QPoint(parent.width() + 8 - parent.shadow_margin - self.shadow_margin,
                                                   row.top() - inset))
                parent.update()
                bounds = self.screen().availableGeometry()
                if target.x() + self.width() > bounds.right() + 1:
                    target.setX(parent.x() - self.width() - 8 + parent.shadow_margin + self.shadow_margin)
                self.move(target.x(), max(bounds.top(), min(target.y(), bounds.bottom() - self.height() + 1)))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.drawPixmap(0, 0, self._render_background())
        painter.setFont(self.font())
        for action in self.actions():
            if not action.isVisible():
                continue
            rect = self.actionGeometry(action).adjusted(0, 0, 0, -2)
            if action.isSeparator():
                painter.setPen(QColor('#ededeb'))
                painter.drawLine(rect.left() + 8, rect.center().y(), rect.right() - 8, rect.center().y())
                continue
            submenu_open = action.menu() is not None and action.menu().isVisible()
            active = action is self.activeAction()
            if (active or submenu_open) and action.isEnabled():
                from PyQt6.QtWidgets import QApplication
                pressed = active and bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor('#d8d8d5' if pressed else '#e7e7e5' if submenu_open else '#f1f1ef'))
                painter.drawRoundedRect(QRectF(rect), 8, 8)
            painter.setPen(QColor('#202124' if action.isEnabled() else '#bdbdb9'))
            text_rect = rect.adjusted(12, 0, -12 if self.centered else -36, 0)
            if action.shortcut():
                text_rect.setRight(rect.right() - 40 - self.fontMetrics().horizontalAdvance(action.shortcut().toString()))
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter if self.centered else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, action.text().split('\t')[0].replace('&', ''))
            if action.shortcut():
                painter.setPen(QColor('#999994'))
                painter.drawText(rect.adjusted(12, 0, -12, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, action.shortcut().toString())
            if action.isChecked():
                from .icons import icon
                icon('check').paint(painter, QRect(rect.right() - 29, rect.center().y() - 11, 22, 22))
            elif action.menu():
                painter.setPen(QPen(QColor('#777772'), 1.4, Qt.PenStyle.SolidLine,
                                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                x, y = rect.right() - 17, rect.center().y()
                path = QPainterPath(QPointF(x - 3, y - 4))
                path.lineTo(x + 1, y)
                path.lineTo(x - 3, y + 4)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
        painter.end()

    def hideEvent(self, event):
        super().hideEvent(event)
        if isinstance(self.parentWidget(), BoardMenu):
            self.parentWidget().update()

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.update()


class ToolTip(QLabel):
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor('#20201d'))
        painter.drawRoundedRect(QRectF(self.rect()), 7, 7)
        painter.end()
        super().paintEvent(event)


class ToolButton(QToolButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tip = ToolTip(self, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
        self.tip.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tip.setStyleSheet('QLabel { color: white; background: transparent; border: none; padding: 7px 10px; }')
        self.tip_timer = QTimer(self)
        self.tip_timer.setSingleShot(True)
        self.tip_timer.timeout.connect(self.tip.hide)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            self.tip.setText(self.toolTip())
            self.tip.adjustSize()
            point = self.mapToGlobal(QPoint(self.width() + 10, 4))
            bounds = self.screen().availableGeometry()
            self.tip.move(min(point.x(), bounds.right() - self.tip.width() + 1),
                          min(point.y(), bounds.bottom() - self.tip.height() + 1))
            self.tip.show()
            self.tip_timer.start(5000)
            return True
        if event.type() in (QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonPress):
            if hasattr(self, 'tip'):
                self.tip.hide()
        return super().event(event)


class TitleEdit(QLineEdit):
    committed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('boardTitle')
        self.setFixedHeight(36)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAccessibleName('Название доски')
        self.setMaxLength(MAX_TITLE_LENGTH)
        self.setReadOnly(True)
        self._title = 'Новая доска'
        self.setText(self._title)
        self.editingFinished.connect(self.finish_edit)

    def set_title(self, title):
        self._title = title
        if self.isReadOnly():
            self.setText(title)
            self.setToolTip(title)
            self.setFixedWidth(max(120, min(300, self.fontMetrics().horizontalAdvance(title) + 28)))

    def _style(self, editing):
        self.setProperty('editing', editing)
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        starting = self.isReadOnly()
        if starting:
            self.setReadOnly(False)
            self._style(True)
        super().mousePressEvent(event)
        if starting:
            self.selectAll()

    def finish_edit(self):
        if self.isReadOnly():
            return
        value = self.text().strip()
        self.setReadOnly(True)
        self._style(False)
        if value:
            self.committed.emit(value)
        self.set_title(self._title)
        self.deselect()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.setReadOnly(True)
            self._style(False)
            self.set_title(self._title)
            self.clearFocus()
            event.accept()
        else:
            super().keyPressEvent(event)
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.finish_edit()

    def focusOutEvent(self, event):
        self.finish_edit()
        super().focusOutEvent(event)

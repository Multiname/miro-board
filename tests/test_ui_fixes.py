import tempfile
import unittest
from pathlib import Path
from PyQt6.QtCore import Qt, QPoint, QEvent
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFrame
from board_app.window import MainWindow
from board_app.model import ObjectData

class UIFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.window = MainWindow(Path(self.temp.name))
        self.addCleanup(self.window.close)
        self.window.showNormal()
        self.app.processEvents()
        self.view = self.window.view

    def test_pan_keeps_chrome_and_restores_properties(self):
        item = self.view.scene().insert(ObjectData('text', payload=dict(self.view.text_style, text='Test')))
        item.setSelected(True)
        self.app.processEvents()
        positions = [p.pos() for p in self.window.floating_panels]
        QTest.mousePress(self.view.viewport(), Qt.MouseButton.MiddleButton, pos=QPoint(500, 350))
        self.assertFalse(self.window.properties.isVisible())
        QTest.mouseMove(self.view.viewport(), QPoint(540, 380))
        self.app.processEvents()
        self.assertEqual(positions, [p.pos() for p in self.window.floating_panels])
        QTest.mouseRelease(self.view.viewport(), Qt.MouseButton.MiddleButton, pos=QPoint(540, 380))
        if self.view.panning:
            self.assertFalse(self.window.properties.isVisible())
            QTest.qWait(1000)
        self.assertTrue(self.window.properties.isVisible())
        self.assertEqual(positions, [p.pos() for p in self.window.floating_panels])

    def test_physical_tool_key(self):
        event = QKeyEvent(QEvent.Type.KeyPress, 0x0418, Qt.KeyboardModifier.NoModifier, 0x30, 0x42, 0, 'и')
        QApplication.sendEvent(self.view, event)
        self.assertEqual(self.view.tool, 'brush')

    def test_tool_stroke_has_no_mode_switch(self):
        self.view.set_tool('brush')
        self.assertFalse(self.window.properties.mode.isVisible())
        self.assertEqual(self.window.properties.width.width(), 71)

    def test_formatting_keeps_position(self):
        item = self.view.scene().insert(ObjectData('text', payload=dict(self.view.text_style, text='Test')))
        item.setSelected(True)
        panel = self.window.properties
        self.app.processEvents()
        position = panel.pos()
        panel.bold.click()
        self.app.processEvents()
        self.assertEqual(panel.pos(), position)

    def test_menu_gaps_and_released_button(self):
        self.window._open_board_menu()
        self.app.processEvents()
        menu = self.window.board_menu
        surface_top = menu.mapToGlobal(menu.surface_rect().topLeft()).y()
        self.assertGreaterEqual(surface_top - self.window.header_panel.mapToGlobal(QPoint(0, self.window.header_panel.height())).y(), 8)
        self.assertFalse(self.window.more.isDown())
        submenu = self.window.file_menu
        submenu.popup(menu.mapToGlobal(QPoint(menu.width(), 0)))
        self.app.processEvents()
        parent_right = menu.mapToGlobal(menu.surface_rect().topRight()).x()
        child_left = submenu.mapToGlobal(submenu.surface_rect().topLeft()).x()
        self.assertEqual(child_left - parent_right - 1, 8)
        submenu.hide()
        menu.hide()

    def test_alignment_center_and_background(self):
        self.view.set_tool('text')
        panel = self.window.properties
        panel._open_alignment()
        self.app.processEvents()
        center = panel.alignment.mapToGlobal(panel.alignment.rect().center()).x()
        popup = panel.alignment_popup
        self.assertLessEqual(abs(popup.geometry().center().x() - center), 1)
        image = popup.grab().toImage()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        scale = image.devicePixelRatio()
        surface = popup.findChild(QFrame, 'alignmentSurface')
        corner = image.pixelColor(round(surface.x() * scale), round(surface.y() * scale))
        self.assertLessEqual(corner.alpha(), panel.graphicsEffect().color().alpha())
        self.assertEqual(image.pixelColor(round((surface.x() + 5) * scale), image.height() // 2).name(), '#ffffff')
        self.assertGreater(image.pixelColor(image.width() // 2, round((surface.geometry().bottom() + 2) * scale)).alpha(), 0)
        effect = surface.graphicsEffect()
        reference = panel.graphicsEffect()
        self.assertEqual((effect.blurRadius(), effect.offset(), effect.color()),
                         (reference.blurRadius(), reference.offset(), reference.color()))
        popup.hide()

    def test_board_submenus_and_zoom_render_panel_shadow(self):
        w = self.window
        for menu, open_menu in (
            (w.board_menu, w._open_board_menu),
            (w.file_menu, lambda: w.file_menu.popup(QPoint(300, 100))),
            (w.view_menu, lambda: w.view_menu.popup(QPoint(300, 100))),
            (w.zoom_menu, w._open_zoom_menu),
        ):
            with self.subTest(menu=menu.title() or menu.actions()[0].text()):
                open_menu()
                self.app.processEvents()
                # A top-level effect expands the Windows layered-window update region.
                self.assertIsNone(menu.graphicsEffect())
                image = menu.grab().toImage()
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                shadow = image.pixelColor(image.width() // 2, image.height() - round(10 * image.devicePixelRatio()))
                self.assertTrue(0 < shadow.alpha() <= w.properties.graphicsEffect().color().alpha(), shadow.getRgb())
                menu.hide()

    def test_physical_ctrl_s(self):
        from PyQt6.QtTest import QSignalSpy
        self.window.activateWindow()
        self.app.processEvents()
        self.window.save_requested.disconnect(self.window.save_document)
        saved = QSignalSpy(self.window.save_requested)
        event = QKeyEvent(QEvent.Type.KeyPress, 0x042b, Qt.KeyboardModifier.ControlModifier, 0x1f, 0x53, 0, 'ы')
        QApplication.sendEvent(self.view, event)
        self.assertEqual(len(saved), 1)

    def test_open_menu_owners_and_row_alignment(self):
        w = self.window
        w._open_board_menu()
        self.app.processEvents()
        self.assertTrue(w.more.property('popupOpen'))
        first = w.board_menu.actions()[0]
        self.assertEqual(w.board_menu.mapToGlobal(w.board_menu.actionGeometry(first).topLeft()).x(), w.more.mapToGlobal(QPoint()).x())
        w.file_menu.popup(QPoint(300, 100))
        self.app.processEvents()
        subfirst = w.file_menu.actions()[0]
        self.assertEqual(w.file_menu.mapToGlobal(w.file_menu.actionGeometry(subfirst).topLeft()).y(), w.board_menu.mapToGlobal(w.board_menu.actionGeometry(first).topLeft()).y())
        w.file_menu.hide()
        w.board_menu.hide()
        self.assertFalse(w.more.property('popupOpen'))

    def test_number_finish_and_cancel_without_selection(self):
        self.view.set_tool('text')
        field = self.window.properties.font_size
        field.setFocus()
        field.lineEdit().selectAll()
        QTest.keyClicks(field, '123')
        QTest.keyClick(field, Qt.Key.Key_Return)
        self.assertEqual(field.value(), 123)
        self.assertFalse(field.hasFocus())
        self.assertFalse(field.lineEdit().hasSelectedText())
        field.setFocus()
        field.lineEdit().selectAll()
        QTest.keyClicks(field, '456')
        QTest.keyClick(field, Qt.Key.Key_Escape)
        self.assertEqual(field.value(), 123)
        self.assertFalse(field.hasFocus())
        self.assertFalse(self.window.title_editor.hasSelectedText())
        field.stepUp()
        self.assertFalse(field.lineEdit().hasSelectedText())

    def test_alignment_owner_and_title_height(self):
        self.view.set_tool('text')
        panel = self.window.properties
        panel._open_alignment()
        self.assertTrue(panel.alignment.property('popupOpen'))
        panel.alignment_popup.hide()
        self.assertFalse(panel.alignment.property('popupOpen'))
        self.assertEqual(self.window.title_editor.height(), self.window.more.height())

    def test_zoom_popup_geometry_and_text_room(self):
        w = self.window
        w.resize(720, 360)
        self.app.processEvents()
        w._open_zoom_menu()
        self.app.processEvents()
        menu = w.zoom_menu
        panel_top = w.zoom_panel.mapToGlobal(QPoint()).y()
        panel_center = w.zoom_panel.mapToGlobal(w.zoom_panel.rect().center()).x()
        self.assertLessEqual(abs(menu.geometry().center().x() - panel_center), 1)
        self.assertEqual(panel_top - menu.mapToGlobal(menu.surface_rect().bottomLeft()).y() - 1, 8)
        self.assertTrue(menu.centered)
        for action in menu.actions():
            self.assertGreaterEqual(menu.actionGeometry(action).width() - 24, menu.fontMetrics().horizontalAdvance(action.text()))
        menu.hide()

    def test_checked_rows_white_and_open_submenu_selected(self):
        w = self.window
        w._open_board_menu()
        w.view_menu.popup(QPoint(300, 100))
        self.app.processEvents()
        parent_action = w.board_menu.actions()[1]
        parent_row = w.board_menu.actionGeometry(parent_action)
        self.assertEqual(w.board_menu.grab().toImage().pixelColor(parent_row.left() + 3, parent_row.center().y()).name(), '#e7e7e5')
        w.view_menu.setActiveAction(None)
        row = w.view_menu.actionGeometry(w.grid_action)
        self.assertTrue(w.grid_action.isChecked())
        self.assertEqual(w.view_menu.grab().toImage().pixelColor(row.left() + 3, row.center().y()).name(), '#ffffff')
        w.view_menu.hide()
        w.board_menu.hide()

    def test_menu_rows_have_room_and_spacing(self):
        w = self.window
        w._open_board_menu()
        self.app.processEvents()
        menu = w.board_menu
        for action in menu.actions():
            rect = menu.actionGeometry(action)
            self.assertGreaterEqual(rect.width() - 48, menu.fontMetrics().horizontalAdvance(action.text()))
        rows = [menu.actionGeometry(a) for a in menu.actions()]
        image = menu.grab().toImage()
        menu.setActiveAction(menu.actions()[0])
        image = menu.grab().toImage()
        self.assertEqual(image.pixelColor(rows[0].left() + 3, rows[0].bottom()).name(), '#ffffff')
        menu.hide()

    def _move_grabbed_pointer(self, popup, target):
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QMouseEvent
        point = target.mapToGlobal(target.rect().center())
        event = QMouseEvent(QEvent.Type.MouseMove, QPointF(popup.mapFromGlobal(point)), QPointF(point), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(popup, event)
        self.app.processEvents()

    def test_hover_through_board_and_alignment_popups(self):
        w = self.window
        w._open_board_menu()
        self._move_grabbed_pointer(w.board_menu, w.more)
        self.assertTrue(w.more.property('popupHover'))
        self.assertEqual(w.more.grab().toImage().pixelColor(8, 18).name(), '#dcdcd9')
        self._move_grabbed_pointer(w.board_menu, w.title_editor)
        self.assertTrue(w.title_editor.property('popupHover'))
        self.assertFalse(w.more.property('popupHover'))
        self.assertEqual(w.more.grab().toImage().pixelColor(8, 18).name(), '#e7e7e5')
        w.board_menu.hide()
        self.view.set_tool('text')
        panel = w.properties
        panel._open_alignment()
        self._move_grabbed_pointer(panel.alignment_popup, panel.bold)
        self.assertTrue(panel.bold.property('popupHover'))
        self.assertEqual(panel.bold.grab().toImage().pixelColor(5, 17).name(), '#f1f1ef')
        panel.alignment_popup.hide()
        self.assertFalse(panel.bold.property('popupHover'))

    def test_tool_number_arrow_leaves_no_caret(self):
        self.view.set_tool('text')
        field = self.window.properties.font_size
        QTest.mouseClick(field, Qt.MouseButton.LeftButton, pos=QPoint(field.width() - 10, 7))
        self.app.processEvents()
        self.assertTrue(field.lineEdit().isReadOnly())
        self.assertFalse(field.lineEdit().hasFocus())

    def test_file_menu_reduced_width_without_clipping(self):
        menu = self.window.file_menu
        menu.width_scale = 1.0
        menu.popup(QPoint(200, 100))
        self.app.processEvents()
        baseline = menu.surface_rect().width()
        menu.hide()
        menu.width_scale = .75
        menu.popup(QPoint(200, 100))
        self.app.processEvents()
        self.assertLessEqual(abs(menu.surface_rect().width() - round(baseline * .75)), 1)
        for action in menu.actions():
            row = menu.actionGeometry(action)
            needed = menu.fontMetrics().horizontalAdvance(action.text()) + menu.fontMetrics().horizontalAdvance(action.shortcut().toString()) + 52
            self.assertGreaterEqual(row.width(), needed)
        menu.hide()

    def test_number_hover_stays_inside_editor(self):
        from PyQt6.QtWidgets import QStyle, QStyleOptionSpinBox

        self.view.set_tool('text')
        field = self.window.properties.font_size
        option = QStyleOptionSpinBox()
        field.initStyleOption(option)
        arrow = field.style().subControlRect(
            QStyle.ComplexControl.CC_SpinBox, option, QStyle.SubControl.SC_SpinBoxUp, field)
        number = QPoint(field.lineEdit().geometry().left() + 2, field.height() // 2)
        field.set_popup_pointer(field.mapToGlobal(number), True)
        image = field.grab().toImage()
        self.assertEqual(image.pixelColor(number.x(), field.lineEdit().geometry().top() + 4).name(), '#f1f1ef')
        self.assertNotEqual(image.pixelColor(arrow.left() + 2, arrow.center().y()).name(), '#f1f1ef')

    def test_drawing_tools_use_native_pencil_cursor(self):
        for tool in ('brush', 'highlighter'):
            self.view.set_tool(tool)
            cursor = self.view.viewport().cursor()
            self.assertEqual(cursor.shape(), Qt.CursorShape.BitmapCursor)
            self.assertEqual(cursor.pixmap().width(), 24)
            self.assertEqual(cursor.pixmap().height(), 24)
            self.assertEqual(cursor.hotSpot(), QPoint(0, 23))

    def test_eraser_cursor_has_white_seam_inside_black_body(self):
        self.view.set_tool('eraser')
        image = self.view.viewport().cursor().pixmap().toImage()
        self.assertEqual(image.pixelColor(16, 17).name(), '#ffffff')
        self.assertEqual(image.pixelColor(19, 12).name(), '#000000')
        self.assertEqual(image.pixelColor(16, 7).getRgb(), (0, 0, 0, 255))
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)

    def test_number_arrows_hover_through_alignment_popup(self):
        from PyQt6.QtWidgets import QStyle, QStyleOptionSpinBox
        from PyQt6.QtCore import QPointF
        from PyQt6.QtGui import QMouseEvent
        self.view.set_tool('text')
        panel = self.window.properties
        field = panel.font_size
        panel._open_alignment()
        for control in (QStyle.SubControl.SC_SpinBoxUp, QStyle.SubControl.SC_SpinBoxDown):
            option = QStyleOptionSpinBox()
            field.initStyleOption(option)
            rect = field.style().subControlRect(QStyle.ComplexControl.CC_SpinBox, option, control, field)
            point = field.mapToGlobal(rect.center())
            popup = panel.alignment_popup
            QApplication.sendEvent(popup, QMouseEvent(QEvent.Type.MouseMove, QPointF(popup.mapFromGlobal(point)), QPointF(point), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
            self.app.processEvents()
            self.assertEqual(field.grab().toImage().pixelColor(rect.left() + 2, rect.center().y()).name(), '#f1f1ef')
        panel.alignment_popup.hide()

import unittest
from dataclasses import replace

from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from board_app.canvas import BoardView
from board_app.model import BoardDocument
from tests.test_model import board_data


class GestureSnappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = BoardView()
        self.view.resize(700, 500)
        self.view.show()
        QApplication.processEvents()
        self.addCleanup(self.view.close)
        self.target = self.view.viewport()
        base = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == 'image')
        self.data = replace(base, x=3, y=7, payload=dict(base.payload, width=80, height=40))
        self.item = self.view.scene().insert(self.data)
        self.item.setSelected(True)
        self.view.object_snap = False

    def begin(self, point):
        pixel = self.view.mapFromScene(point)
        QTest.mousePress(self.target, Qt.MouseButton.LeftButton, pos=pixel)
        self.addCleanup(self.view.finish_interaction)
        return pixel

    def test_drag_uses_subdivisions_only_when_visible(self):
        for zoom, expected in ((.8, QPointF(23, 27)), (1, QPointF(20, 20))):
            with self.subTest(zoom=zoom):
                self.view.set_zoom(zoom)
                self.item.setPos(3, 7)
                start = self.begin(QPointF(30, 20))
                offset = round(20 * zoom)
                QTest.mouseMove(self.target, start + QPoint(offset, offset))
                self.assertEqual(self.item.pos(), expected)
                self.view.finish_interaction()

    def test_free_drag_uses_fractional_pointer_positions(self):
        self.view.grid_snap = False
        start = self.begin(QPointF(30, 20))
        local = QPointF(start) + QPointF(12.25, 2.5)
        QApplication.sendEvent(self.target, QMouseEvent(QEvent.Type.MouseMove, local,
            QPointF(self.target.mapToGlobal(start)) + QPointF(12.25, 2.5),
            Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(self.item.pos(), QPointF(15.25, 9.5))

    def test_drag_repaints_only_damaged_viewport_area(self):
        class PaintProbe(QObject):
            def __init__(self):
                super().__init__()
                self.rects = []

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Paint:
                    self.rects.append(event.rect())
                return False

        self.view.grid_snap = False
        start = self.begin(QPointF(30, 20))
        QApplication.processEvents()
        probe = PaintProbe()
        self.target.installEventFilter(probe)
        QTest.mouseMove(self.target, start + QPoint(12, 0))
        QApplication.processEvents()
        self.assertEqual(self.item.pos(), QPointF(15, 7))
        self.assertTrue(probe.rects)
        self.assertLess(max(rect.width() for rect in probe.rects), self.target.width())

    def test_zoomed_out_grid_ignores_hidden_subdivisions(self):
        self.item.resize_from_corner('bottom_right', QPointF(803, 407), self.data)
        self.view.scale(.125, .125)
        start = self.begin(QPointF(400, 200))
        QTest.mouseMove(self.target, start + QPoint(5, 5))
        self.assertEqual(self.item.pos(), QPointF(0, 0))

    def test_shift_locks_axis_and_ctrl_disables_snap_live(self):
        start = self.begin(QPointF(30, 20))
        QTest.mouseMove(self.target, start + QPoint(35, 20))
        QTest.keyPress(self.view, Qt.Key.Key_Shift)
        self.addCleanup(QTest.keyRelease, self.view, Qt.Key.Key_Shift)
        self.assertEqual(self.item.pos(), QPointF(40, 7))
        QTest.keyPress(self.view, Qt.Key.Key_Control)
        self.addCleanup(QTest.keyRelease, self.view, Qt.Key.Key_Control)
        self.assertEqual(self.item.pos(), QPointF(38, 7))
        pixel = start + QPoint(36, 80)
        QApplication.sendEvent(self.target, QMouseEvent(QEvent.Type.MouseMove, QPointF(pixel),
            QPointF(self.target.mapToGlobal(pixel)), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier))
        self.assertEqual(self.item.pos(), QPointF(39, 7))
        QTest.keyRelease(self.view, Qt.Key.Key_Shift)
        self.assertEqual(self.item.pos(), QPointF(39, 87))
        QTest.keyRelease(self.view, Qt.Key.Key_Control)
        self.assertEqual(self.item.pos(), QPointF(40, 80))

    def test_resize_snaps_each_corner_without_moving_opposite_corner(self):
        self.item.setPos(0, 0)
        for corner, (x, y) in self.item.CORNERS.items():
            with self.subTest(corner=corner):
                self.item.resize_from_corner('bottom_right', QPointF(80, 40), replace(self.data, x=0, y=0))
                start = self.begin(QPointF(x * 80, y * 40))
                direction = QPoint(1 if x else -1, 1 if y else -1)
                QTest.mouseMove(self.target, start + QPoint(direction.x() * 37, direction.y() * 18))
                bounds = self.item.sceneBoundingRect()
                self.assertAlmostEqual(bounds.width(), 120)
                self.assertAlmostEqual(bounds.height(), 60)
                self.assertAlmostEqual(bounds.left() + (1-x)*bounds.width(), (1-x)*80)
                self.assertAlmostEqual(bounds.top() + (1-y)*bounds.height(), (1-y)*40)
                self.view.finish_interaction()

    def test_resize_ctrl_restores_raw_size_and_undo_is_one_step(self):
        self.item.setPos(0, 0)
        start = self.begin(QPointF(80, 40))
        QTest.mouseMove(self.target, start + QPoint(37, 18))
        self.assertAlmostEqual(self.item.boundingRect().width(), 120)
        QTest.keyPress(self.view, Qt.Key.Key_Control)
        self.assertAlmostEqual(self.item.boundingRect().width(), 116.8)
        self.assertEqual(self.view.guides, [])
        QTest.keyRelease(self.view, Qt.Key.Key_Control)
        self.assertAlmostEqual(self.item.boundingRect().width(), 120)
        self.view.finish_interaction()
        self.assertEqual(self.view.undo_stack.count(), 1)
        self.view.undo()
        restored = self.view.scene().by_id[self.data.id]
        self.assertEqual(restored.boundingRect().size().width(), 80)

    def test_hidden_grid_does_not_snap(self):
        self.view.grid_visible = False
        start = self.begin(QPointF(30, 20))
        QTest.mouseMove(self.target, start + QPoint(35, 20))
        self.assertEqual(self.item.pos(), QPointF(38, 27))

    def test_vertical_shift_lock_and_release(self):
        start = self.begin(QPointF(30, 20))
        QTest.mouseMove(self.target, start + QPoint(20, 35))
        QTest.keyPress(self.view, Qt.Key.Key_Shift)
        self.assertEqual(self.item.pos(), QPointF(3, 40))
        QTest.keyRelease(self.view, Qt.Key.Key_Shift)
        self.assertEqual(self.item.pos(), QPointF(20, 40))

    def test_resize_uses_subdivisions_only_when_visible(self):
        for zoom, width in ((.8, 95), (1, 100)):
            with self.subTest(zoom=zoom):
                self.view.set_zoom(zoom)
                self.item.resize_from_corner('bottom_right', QPointF(80, 40), replace(self.data, x=0, y=0))
                self.item.setPos(0, 0)
                start = self.begin(QPointF(80, 40))
                QTest.mouseMove(self.target, start + QPoint(round(15 * zoom), round(7.5 * zoom)))
                self.assertAlmostEqual(self.item.boundingRect().width(), width)
                self.view.finish_interaction()

    def test_resize_aligns_with_separated_object(self):
        self.view.grid_snap = False
        self.view.object_snap = True
        self.item.setPos(0, 0)
        other = replace(self.data, id='11111111-1111-4111-8111-111111111111', x=120, y=200)
        self.view.scene().insert(other)
        start = self.begin(QPointF(80, 40))
        QTest.mouseMove(self.target, start + QPoint(37, 18))
        self.assertAlmostEqual(self.item.boundingRect().width(), 120)
        self.assertTrue(self.view.guides)

    def test_resize_skips_snap_target_below_minimum_size(self):
        self.view.grid_snap = False
        self.view.object_snap = True
        data = replace(self.data, x=0, y=0, payload=dict(self.data.payload, width=12, height=12))
        self.view.scene().set_document(BoardDocument([data]))
        self.item = self.view.scene().by_id[data.id]
        self.item.setSelected(True)
        other = replace(data, id='11111111-1111-4111-8111-111111111111', x=7, y=100,
                        payload=dict(data.payload, width=7, height=30))
        self.view.scene().insert(other)
        start = self.begin(QPointF(12, 12))
        QTest.mouseMove(self.target, start - QPoint(2, 2))
        self.assertAlmostEqual(self.item.boundingRect().width(), 14)
        self.assertTrue(self.view.guides)


if __name__ == '__main__':
    unittest.main()

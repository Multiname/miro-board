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

    def test_drag_snaps_right_and_bottom_edges_of_each_object_and_group(self):
        for kind in ('image', 'text', 'stroke', 'group'):
            with self.subTest(kind=kind):
                data = BoardDocument.from_dict(board_data()).objects
                image = replace(data[2], x=0, y=0, payload=dict(data[2].payload, width=51, height=33))
                label = replace(data[0], x=3, y=7, payload=dict(data[0].payload, width=71, height=73))
                stroke = replace(data[1], x=0, y=0, payload=dict(data[1].payload, points=[[0, 0], [51, 37]]))
                objects = {'image': [image], 'text': [label], 'stroke': [stroke], 'group': [image, label]}[kind]
                self.view.scene().set_document(BoardDocument(objects))
                items = list(self.view.scene().by_id.values())
                for item in items:
                    item.setSelected(True)
                bounds = items[0].sceneBoundingRect().united(items[-1].sceneBoundingRect())
                start = self.begin(items[0].sceneBoundingRect().center())
                delta = QPoint(round(100 - bounds.right()) - 1, round(120 - bounds.bottom()) - 1)
                QTest.mouseMove(self.target, start + delta)
                moved = items[0].sceneBoundingRect().united(items[-1].sceneBoundingRect())
                self.assertAlmostEqual(moved.right(), 100)
                self.assertAlmostEqual(moved.bottom(), 120)
                QTest.keyPress(self.view, Qt.Key.Key_Control)
                try:
                    self.assertEqual(items[-1].pos(), QPointF(objects[-1].x, objects[-1].y) + QPointF(delta))
                finally:
                    QTest.keyRelease(self.view, Qt.Key.Key_Control)
                    self.view.finish_interaction()

    def test_text_corner_resize_snaps_both_axes_to_grid(self):
        base = BoardDocument.from_dict(board_data()).objects[0]
        data = replace(base, x=3, y=7, payload=dict(base.payload, text='text', width=77, height=73))
        for x, y in ((0, 0), (1, 0), (0, 1), (1, 1)):
            with self.subTest(x=x, y=y):
                self.view.scene().set_document(BoardDocument([data]))
                label = self.view.scene().by_id[data.id]
                label.setSelected(True)
                initial = label.sceneBoundingRect()
                self.begin(initial.topLeft() + QPointF(x * initial.width(), y * initial.height()))
                target = QPointF(120 if x else -40, 140 if y else -60)
                raw = target + QPointF(3, -2)
                QTest.mouseMove(self.target, self.view.mapFromScene(raw))
                for control, expected in ((False, target), (True, raw), (False, target)):
                    (QTest.keyPress if control else QTest.keyRelease)(self.view, Qt.Key.Key_Control)
                    actual = label.sceneBoundingRect()
                    self.assertEqual(actual.topLeft() + QPointF(x * actual.width(), y * actual.height()), expected)
                    self.assertEqual(actual.topLeft() + QPointF((1-x) * actual.width(), (1-y) * actual.height()),
                                     initial.topLeft() + QPointF((1-x) * initial.width(), (1-y) * initial.height()))
                self.view.finish_interaction()

    def test_text_side_resize_aligns_with_separated_object_and_ctrl_hides_guide(self):
        self.view.grid_snap = False
        self.view.object_snap = True
        self.item.setPos(123, 200)
        base = BoardDocument.from_dict(board_data()).objects[0]
        label = self.view.scene().insert(replace(base, x=0, y=0, payload=dict(
            base.payload, text='text', width=80, height=100)))
        self.view.scene().clearSelection()
        label.setSelected(True)
        start = self.begin(QPointF(80, 50))
        QTest.mouseMove(self.target, start + QPoint(40, 27))
        self.assertEqual(label.sceneBoundingRect().right(), 123)
        self.assertEqual(label.sceneBoundingRect().bottom(), 100)
        self.assertTrue(self.view.guides)
        QTest.keyPress(self.view, Qt.Key.Key_Control)
        try:
            self.assertEqual(label.sceneBoundingRect().right(), 120)
            self.assertEqual(self.view.guides, [])
        finally:
            QTest.keyRelease(self.view, Qt.Key.Key_Control)
        self.assertEqual(label.sceneBoundingRect().right(), 123)

    def test_text_corner_shows_object_guide_with_grid_enabled(self):
        self.view.object_snap = True
        base = BoardDocument.from_dict(board_data()).objects[0]
        moving = replace(base, x=0, y=0, payload=dict(base.payload, text='Text', width=80, height=100))
        neighbor = replace(base, id=self.data.id, x=43, y=200, payload=moving.payload)
        self.view.scene().set_document(BoardDocument([moving, neighbor]))
        label = self.view.scene().by_id[moving.id]
        label.setSelected(True)
        start = self.begin(QPointF(80, 100))
        QTest.mouseMove(self.target, start + QPoint(40, 20))
        self.assertEqual(label.sceneBoundingRect().bottomRight(), QPointF(123, 120))
        pixel = self.view.mapFromScene(QPointF(123, 160))

        def guide_visible():
            viewport = self.target.grab()
            color = viewport.toImage().pixelColor(pixel * viewport.devicePixelRatio())
            return color.blue() > color.red() > color.green()

        self.assertTrue(guide_visible())
        QTest.keyPress(self.view, Qt.Key.Key_Control)
        try:
            self.assertEqual(label.sceneBoundingRect().bottomRight(), QPointF(120, 120))
            self.assertFalse(guide_visible())
        finally:
            QTest.keyRelease(self.view, Qt.Key.Key_Control)
        self.assertTrue(guide_visible())

    def test_text_side_resize_paints_each_image_edge_on_first_contact(self):
        self.view.object_snap = True
        image_data = replace(self.data, x=123.2, y=200, payload=dict(self.data.payload, width=80.1))
        self.view.scene().set_document(BoardDocument([image_data]))
        base = BoardDocument.from_dict(board_data()).objects[0]
        data = replace(base, x=0, y=0, payload=dict(base.payload, text='Text', width=80, height=100))
        label = self.view.scene().insert(data)
        self.view.scene().clearSelection()
        label.setSelected(True)
        QApplication.processEvents()

        def painted_guide(x):
            QApplication.processEvents()
            pixel = self.target.mapTo(self.view, self.view.mapFromScene(QPointF(x, 150)))
            frame = self.view.screen().grabWindow(int(self.view.winId()))
            image = frame.toImage()
            physical = pixel * frame.devicePixelRatio()
            colors = [image.pixelColor(physical + QPoint(dx, 0)) for dx in range(-2, 3)]
            return any(color.blue() > color.red() > color.green() for color in colors)

        start = self.begin(QPointF(80, 50))
        for x, other_x in ((123.2, 203.3), (203.3, 123.2), (123.2, 203.3)):
            with self.subTest(edge=x):
                QTest.mouseMove(self.target, start + QPoint(round(x) - 82, 0))
                self.assertAlmostEqual(label.sceneBoundingRect().right(), x, delta=0.02)
                self.assertTrue(painted_guide(x), repr(self.view.guides))
                self.assertFalse(painted_guide(other_x))
        QTest.keyPress(self.view, Qt.Key.Key_Control)
        try:
            self.assertFalse(painted_guide(123.2))
        finally:
            QTest.keyRelease(self.view, Qt.Key.Key_Control)
        self.assertTrue(painted_guide(123.2))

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

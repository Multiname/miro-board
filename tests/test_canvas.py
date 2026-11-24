import unittest
from dataclasses import replace
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QMimeData, QObject, QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QImage, QPainter, QKeyEvent, QMouseEvent, QPixmapCache, QRegion, QTextFormat, QUndoStack, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QGraphicsScene, QGraphicsView, QStyleOptionGraphicsItem

from board_app.canvas import BoardView, grid_zoom, pan_grid_period
from board_app.history import DocumentCommand
from board_app.items import item_to_data, make_item
from board_app.model import BoardDocument, ObjectData
from tests.test_model import board_data


class CanvasGridTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_grid_fades_and_subdivides_in_rendered_viewport(self):
        view = BoardView()
        self.addCleanup(view.close)
        view.resize(740, 240)
        view.show()
        self.app.processEvents()

        def contrast(zoom, coordinates, y=8):
            view.set_zoom(zoom)
            view.centerOn(35, 0)
            viewport = view.viewport()
            ratio = viewport.devicePixelRatioF()
            raster = QImage(viewport.size() * ratio, QImage.Format.Format_RGB32)
            raster.setDevicePixelRatio(ratio)
            viewport.render(raster)
            background = raster.pixelColor(view.mapFromScene(QPointF(8, 8)) * ratio).red()
            values = []
            for x in coordinates:
                point = view.mapFromScene(QPointF(x, y)) * ratio
                values.append(background - min(raster.pixelColor(point.x() + dx, point.y()).red()
                                               for dx in (-1, 0, 1)))
            return values

        major, hidden = contrast(.97, (0, 20))
        self.assertGreater(major, 0)
        self.assertEqual(hidden, 0)
        self.assertGreater(contrast(.98, (20,))[0], 0)

        major, minor, middle, negative = contrast(1, (0, 20, 40, -20))
        self.assertGreaterEqual(major, 24)
        self.assertGreater(major, minor)
        self.assertGreaterEqual(minor, 6)
        self.assertEqual(minor, middle)
        self.assertEqual(minor, negative)
        self.assertEqual(contrast(1, (20, 40), y=0), [major, major])
        self.assertGreater(contrast(1.5, (20,))[0], minor)

        major, minor, hidden = contrast(2.2, (0, 20, 5))
        self.assertEqual(major, minor)
        self.assertGreater(minor, 0)
        self.assertEqual(hidden, 0)

        major, minor, middle = contrast(4.3, (20, 25, 30))
        self.assertGreater(major, minor)
        self.assertGreater(minor, 0)
        self.assertEqual(minor, middle)

        view.grid_visible = False
        self.assertEqual(contrast(4.3, (20, 25)), [0, 0])
        view.grid_visible = True
        self.assertGreater(contrast(4.3, (20,))[0], 0)

    def test_grid_tile_matches_line_raster_after_diagonal_pan(self):
        class LineView(BoardView):
            def _can_tile_grid(self, layers, scale):
                return False

        tiled, reference = BoardView(), LineView()
        self.addCleanup(tiled.close)
        self.addCleanup(reference.close)

        def render(view, scale, dx, dy):
            image = QImage(250, 180, QImage.Format.Format_RGB32)
            image.fill(Qt.GlobalColor.white)
            painter = QPainter(image)
            painter.translate(dx, dy)
            painter.scale(scale, scale)
            view.drawBackground(painter, QRectF(-500, -500, 1000, 1000))
            painter.end()
            return image

        for scale in (1., 1.25, 1.5, 2.):
            for dx, dy in ((0, 0), (3, -3), (-41, 41), (2.5, -.5)):
                with self.subTest(scale=scale, dx=dx, dy=dy):
                    self.assertEqual(render(tiled, scale, dx, dy), render(reference, scale, dx, dy))

    def test_grid_rounding_during_middle_drag_and_exact_paint_after_release(self):
        view = BoardView()
        self.addCleanup(view.close)
        view.show()
        target = view.viewport()
        start = target.rect().center()

        def render(offset):
            image = QImage(100, 100, QImage.Format.Format_RGB32)
            image.fill(Qt.GlobalColor.white)
            painter = QPainter(image)
            painter.translate(offset, -offset)
            painter.scale(1.25, 1.25)
            view.drawBackground(painter, QRectF(-100, -100, 300, 300))
            painter.end()
            return image

        exact = render(.75)
        QTest.mousePress(target, Qt.MouseButton.MiddleButton, pos=start)
        for offset, x, y in ((.5, 1, 0), (1.5, 2, -1), (2.75, 3, -3),
                             (1.5, 2, -1), (.5, 1, 0), (-.75, -1, 1)):
            image = render(offset)
            self.assertEqual(image.pixelColor(25 + x, 8).red(), 249)
            self.assertEqual(image.pixelColor(8, 25 + y).red(), 249)
        self.assertTrue(view._rounded_grid_drawn)
        QTest.mouseRelease(target, Qt.MouseButton.MiddleButton, pos=start)
        self.assertFalse(view._rounded_grid_drawn)
        self.assertEqual(render(.75), exact)

    def test_tile_survives_zoom_round_trip(self):
        view = BoardView()
        self.addCleanup(view.close)
        view.set_zoom(1.44)
        view.set_zoom(1.)
        layers = ((80, 24), (20, 6))
        self.assertTrue(view._can_tile_grid(layers, view.zoom))
        self.assertTrue(view._can_tile_grid(layers, 1.0000000000000002))
        self.assertFalse(view._can_tile_grid(layers, .999))
        self.assertFalse(view._can_tile_grid(layers, .799))

    def test_pan_period_and_stationary_frame_with_middle_button_held(self):
        self.assertEqual(pan_grid_period(80 / 1.2), (3, 200))
        count, size = pan_grid_period(97.36)
        self.assertLessEqual(abs(size / (count * 97.36) - 1) * 1280, 1)
        self.assertEqual(pan_grid_period(200.25), (1, 200))
        self.assertEqual(grid_zoom(.47, 1), 451 / 960)
        self.assertEqual(grid_zoom(1 / 1.2, 1), 1 / 1.2)
        view = BoardView()
        self.addCleanup(view.close)
        view.show()
        view.set_zoom(1 / 1.2)
        target = view.viewport()
        center = target.rect().center()
        QTest.mousePress(target, Qt.MouseButton.MiddleButton, pos=center)
        QTest.mouseMove(target, center + QPoint(10, 10))
        self.app.processEvents()
        self.assertEqual(view._grid_tile_key[-2:], pan_grid_period(80 * view.zoom * target.devicePixelRatioF()))
        QTest.qWait(100)
        self.assertTrue(view._grid_stationary)
        self.assertFalse(view._rounded_grid_drawn)
        self.assertFalse(view._grid_frame_timer.isActive())
        QTest.mouseMove(target, center)
        self.assertFalse(view._grid_stationary)
        QTest.mouseRelease(target, Qt.MouseButton.MiddleButton, pos=center)

    def test_pan_tiles_even_when_no_exact_zoom_candidate_exists(self):
        view = BoardView()
        self.addCleanup(view.close)
        view.resize(740, 240)
        view.show()
        # Simulate a very large physical pitch: a single major cell exceeds the budget.
        self.assertEqual(pan_grid_period(640), (1, 512))
        self.assertEqual(grid_zoom(1, 8), 1)
        view.set_zoom(2 / 1.2**8)
        self.assertEqual(view.nominal_zoom, 2 / 1.2**8)
        target = view.viewport()
        start = target.rect().center()
        QTest.mousePress(target, Qt.MouseButton.MiddleButton, pos=start)
        QTest.mouseMove(target, start + QPoint(12, 0))
        self.app.processEvents()
        self.assertEqual(view.cacheMode(), view.CacheModeFlag.CacheNone)
        self.assertIsNotNone(view._grid_tile_key)
        QTest.mouseRelease(target, Qt.MouseButton.MiddleButton, pos=start)


class CanvasItemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.objects = {
            obj.kind: obj for obj in BoardDocument.from_dict(board_data()).objects
        }

    def test_round_trip_preserves_identity_and_layer_for_selected_items(self):
        scene = QGraphicsScene()
        for data in self.objects.values():
            with self.subTest(kind=data.kind):
                item = make_item(data)
                scene.addItem(item)
                item.setSelected(True)
                self.assertTrue(item.isSelected())
                self.assertEqual(item_to_data(item), data)

    def test_text_format_applies_to_document_and_survives_serialization(self):
        data = self.objects["text"]
        item = make_item(data)
        item.setPlainText("Первая строка\nВторая")
        item.set_format(
            color="#aa3377", font_size=22.5, alignment="right",
            bold=True, italic=True, underline=True,
        )
        font = item.font()
        self.assertEqual(font.pointSizeF(), 22.5)
        self.assertTrue(font.bold() and font.italic() and font.underline())
        self.assertEqual(item.defaultTextColor().name(), "#aa3377")
        self.assertEqual(
            item.document().defaultTextOption().alignment(),
            Qt.AlignmentFlag.AlignRight,
        )
        self.assertEqual(item_to_data(item).payload, {
            "text": "Первая строка\nВторая",
            "color": "#aa3377", "font_size": 22.5, "alignment": "right",
            "bold": True, "italic": True, "underline": True,
        })

    def test_shorter_lines_align_within_the_text_object(self):
        item = make_item(self.objects["text"])
        item.setPlainText("AAAAAAAAAA\nB")
        positions = []
        for alignment in ("left", "center", "right"):
            item.set_format(alignment=alignment)
            item.document().size()
            short_line = item.document().lastBlock().layout().lineAt(0)
            positions.append(short_line.naturalTextRect().x())
        self.assertLess(positions[0], positions[1])
        self.assertLess(positions[1], positions[2])

    def test_text_edit_session_signals_finished_once(self):
        scene = QGraphicsScene()
        item = make_item(self.objects["text"])
        scene.addItem(item)
        finished = []
        item.edit_finished.connect(lambda: finished.append(item_to_data(item)))
        item.begin_edit()
        self.assertEqual(item.textInteractionFlags(), Qt.TextInteractionFlag.TextEditorInteraction)
        item.setPlainText("Изменено")
        item.end_edit()
        item.end_edit()
        self.assertEqual(item.textInteractionFlags(), Qt.TextInteractionFlag.NoTextInteraction)
        self.assertEqual([data.payload["text"] for data in finished], ["Изменено"])

    def test_text_edit_finishes_when_scene_focus_moves_to_another_item(self):
        scene = QGraphicsScene()
        first = make_item(self.objects["text"])
        second = make_item(self.objects["text"])
        scene.addItem(first)
        scene.addItem(second)
        view = QGraphicsView(scene)
        view.show()
        self.app.processEvents()
        finished = []
        first.edit_finished.connect(lambda: finished.append(first.editing))
        first.begin_edit()
        self.assertTrue(first.hasFocus())
        second.begin_edit()
        self.assertEqual(finished, [False])
        self.assertTrue(second.hasFocus())

    def test_pasting_rich_text_uses_the_item_format(self):
        scene = QGraphicsScene()
        item = make_item(self.objects["text"])
        scene.addItem(item)
        item.begin_edit()
        item.setPlainText("")
        clipboard = self.app.clipboard()
        mime = QMimeData()
        mime.setHtml('<span style="color: #ff0000; font-size: 30pt;">Текст</span>')
        mime.setText("Текст")
        clipboard.setMimeData(mime)
        try:
            event = QKeyEvent(
                QEvent.Type.KeyPress, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier,
            )
            scene.sendEvent(item, event)
            cursor = item.textCursor()
            self.assertEqual(item.toPlainText(), "Текст")
            self.assertFalse(cursor.charFormat().hasProperty(QTextFormat.Property.FontPointSize))
            self.assertFalse(cursor.charFormat().hasProperty(QTextFormat.Property.ForegroundBrush))
        finally:
            clipboard.clear()

    def test_highlighter_uses_a_translucent_round_stroke(self):
        data = self.objects["stroke"]
        for mode, opacity in (("brush", 1.0), ("highlighter", 0.35)):
            with self.subTest(mode=mode):
                item = make_item(replace(data, payload={**data.payload, "mode": mode,
                                                        "points": [[5, 10], [25, 10]]}))
                image = QImage(32, 20, QImage.Format.Format_ARGB32_Premultiplied)
                image.fill(Qt.GlobalColor.transparent)
                painter = QPainter(image)
                item.paint(painter, QStyleOptionGraphicsItem())
                painter.end()
                self.assertAlmostEqual(image.pixelColor(15, 10).alphaF(), opacity, delta=.01)
                self.assertEqual(item.pen().capStyle(), Qt.PenCapStyle.RoundCap)
                self.assertEqual(item.pen().joinStyle(), Qt.PenJoinStyle.RoundJoin)

    def test_single_point_stroke_has_a_hittable_dot(self):
        data = self.objects["stroke"]
        item = make_item(replace(data, payload={**data.payload, "points": [[8, 5]], "width": 4}))
        self.assertTrue(item.contains(QPointF(8, 5)))
        self.assertFalse(item.contains(QPointF(8, 8)))

    def test_image_corner_resize_keeps_opposite_corner_and_proportions(self):
        data = self.objects["image"]
        original = replace(data, x=10, y=20, payload={**data.payload, "width": 40, "height": 20})
        item = make_item(original)
        scene = QGraphicsScene()
        scene.addItem(item)
        self.assertIsNone(item.corner_at(QPointF(10, 20)))
        item.setSelected(True)
        corner = item.corner_at(QPointF(10, 20))
        self.assertEqual(corner, "top_left")
        item.resize_from_corner(corner, QPointF(-30, 0), original)
        resized = item_to_data(item)
        self.assertEqual((resized.x, resized.y), (-30, 0))
        self.assertEqual((resized.payload["width"], resized.payload["height"]), (80, 40))
        self.assertEqual(item.boundingRect().bottomRight(), QPointF(80, 40))
        self.assertEqual(resized.id, original.id)
        self.assertEqual(resized.payload["data"], original.payload["data"])

    def test_image_resize_respects_minimum_document_coordinates(self):
        data = self.objects["image"]
        for x, y, pointer in (
            (-1_000_000, 20, QPointF(-1_000_040, 0)),
            (10, -1_000_000, QPointF(-30, -1_000_020)),
        ):
            with self.subTest(x=x, y=y):
                original = replace(
                    data, x=x, y=y, payload={**data.payload, "width": 40, "height": 20},
                )
                item = make_item(original)
                item.resize_from_corner("top_left", pointer, original)
                resized = item_to_data(item)
                self.assertEqual(resized, original)
                self.assertEqual(
                    BoardDocument.from_dict(BoardDocument([resized]).to_dict()).objects,
                    [resized],
                )

    def test_image_resize_respects_maximum_document_coordinates(self):
        data = self.objects["image"]
        for x, y in ((1_000_000, 20), (10, 1_000_000)):
            with self.subTest(x=x, y=y):
                original = replace(
                    data, x=x, y=y, payload={**data.payload, "width": 40, "height": 20},
                )
                item = make_item(original)
                item.resize_from_corner("top_left", QPointF(x + 20, y + 10), original)
                self.assertEqual(item_to_data(item), original)

    def test_image_resize_supports_a_tiny_but_valid_original(self):
        data = self.objects["image"]
        original = replace(data, payload={**data.payload, "width": 1e-200, "height": 2e-200})
        item = make_item(original)
        item.resize_from_corner("bottom_right", QPointF(original.x + 10, original.y + 20), original)
        resized = item_to_data(item)
        self.assertEqual((resized.x, resized.y), (original.x, original.y))
        self.assertAlmostEqual(resized.payload["width"], 10)
        self.assertAlmostEqual(resized.payload["height"], 20)


class MemoryController:
    def __init__(self, objects):
        self.objects = {obj.id: obj for obj in objects}
        self.changes = []

    def replace_objects(self, objects, removed_ids):
        self.changes.append(([obj.id for obj in objects], set(removed_ids)))
        for object_id in removed_ids:
            del self.objects[object_id]
        self.objects.update((obj.id, obj) for obj in objects)


class HistoryTest(unittest.TestCase):
    def test_command_upserts_changed_objects_and_removes_missing_ids(self):
        text, stroke, image = BoardDocument.from_dict(board_data()).objects
        moved = replace(text, x=text.x + 45)
        added = replace(stroke, id="aaf62e3b-db19-48da-afad-ef7c58b5ab21", z=stroke.z + 5)
        controller = MemoryController([text, stroke, image])
        stack = QUndoStack()
        stack.push(DocumentCommand(controller, [text, stroke, image], [moved, added, image], "Изменение"))
        self.assertEqual(controller.objects, {text.id: moved, image.id: image, added.id: added})
        self.assertEqual(controller.changes[-1], ([text.id, added.id], {stroke.id}))
        stack.undo()
        self.assertEqual(controller.objects, {text.id: text, stroke.id: stroke, image.id: image})
        self.assertEqual(controller.changes[-1], ([text.id, stroke.id], {added.id}))
        stack.redo()
        self.assertEqual(controller.objects, {text.id: moved, image.id: image, added.id: added})
        self.assertEqual(controller.changes[-1], ([text.id, added.id], {stroke.id}))


class ViewInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from board_app.canvas import BoardView
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest
        self.view = BoardView()
        self.view.resize(600, 400)
        self.view.show()
        QApplication.processEvents()
        self.addCleanup(self.view.close)
        self.target = self.view.viewport()
        self.p = QPoint(100, 100)
        self.q = QPoint(160, 140)
        self.qt = QTest
        self.left = Qt.MouseButton.LeftButton

    def click(self, point, modifier=Qt.KeyboardModifier.NoModifier):
        self.qt.mouseClick(self.target, self.left, modifier, point)

    def drag(self, a, b, button=None):
        button = button or self.left
        self.qt.mousePress(self.target, button, pos=a)
        self.qt.mouseMove(self.target, b)
        self.qt.mouseRelease(self.target, button, pos=b)

    def test_stroke_eraser_and_pan(self):
        for tool in ("brush", "highlighter"):
            self.view.set_tool(tool)
            before = self.view.mapToScene(self.p)
            self.drag(self.p, self.q, Qt.MouseButton.MiddleButton)
            self.assertNotEqual(before, self.view.mapToScene(self.p))
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        self.click((self.p + self.q) / 2)
        objects = self.view.scene().document().objects
        self.assertEqual(len(objects), 3)
        self.view.set_tool("eraser")
        self.drag(self.p, self.q)
        self.assertEqual(self.view.scene().document().objects, [])
        self.assertEqual(self.view.undo_stack.count(), 4)
        self.view.undo_stack.undo()
        self.assertEqual(self.view.scene().document().objects, objects)

    def test_drawing_cursor_repaints_locally_with_fractional_positions(self):
        class PaintProbe(QObject):
            def __init__(self):
                super().__init__()
                self.region = QRegion()

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Paint:
                    self.region |= event.region()
                return False

        probe = PaintProbe()
        self.target.installEventFilter(probe)
        no_button = Qt.MouseButton.NoButton

        def move(position, buttons=no_button):
            event = QMouseEvent(QEvent.Type.MouseMove, position, self.target.mapToGlobal(position),
                                no_button, buttons, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(self.target, event)
            self.app.processEvents()

        for tool in ("brush", "highlighter"):
            with self.subTest(tool=tool):
                self.view.set_tool(tool)
                start = QPointF(self.p) + QPointF(.25, .5)
                move(start)
                end = start + QPointF(80, 0)
                probe.region = QRegion()
                move(end)
                self.assertFalse(probe.region.contains(self.target.rect().center()))
                self.assertTrue(probe.region.contains(start.toPoint()))
                self.assertTrue(probe.region.contains(end.toPoint()))
                self.assertEqual(self.view._pointer, end)

                self.qt.mousePress(self.target, self.left, pos=end.toPoint())
                self.app.processEvents()
                probe.region = QRegion()
                move(end + QPointF(12.5, 0), self.left)
                self.assertFalse(probe.region.contains(self.target.rect().center()))
                self.assertTrue(probe.region.contains(end.toPoint()))
                self.qt.mouseRelease(self.target, self.left, pos=end.toPoint() + QPoint(13, 0))
                self.app.processEvents()

                cursor = end.toPoint() + QPoint(13, 0)
                probe.region = QRegion()
                horizontal = self.view.horizontalScrollBar()
                horizontal.setValue(horizontal.value() + 25)
                self.app.processEvents()
                self.assertTrue(probe.region.contains(cursor - QPoint(25, 0)))
                self.assertTrue(probe.region.contains(cursor))

                probe.region = QRegion()
                self.view.hide_tool_cursor()
                self.app.processEvents()
                self.assertTrue(probe.region.contains(cursor))
                self.assertFalse(probe.region.contains(self.target.rect().center()))

    def test_diagonal_pan_scrolls_once(self):
        origin = self.view.viewportTransform().map(QPointF())
        updates = []
        self.view.viewportMoved.connect(lambda: updates.append(
            self.view.viewportTransform().map(QPointF()) - origin))
        self.view._pan = QPointF()
        self.view._pan_to(QPointF(5, 7))
        self.assertEqual(updates, [QPointF(5, 7)])
        self.view._pan_to(QPointF(3, 4))
        self.assertEqual(updates, [QPointF(5, 7), QPointF(3, 4)])

    def _pan_event(self, kind, position, timestamp):
        class TimedMouseEvent(QMouseEvent):
            def timestamp(self):
                return timestamp

        middle, no_button = Qt.MouseButton.MiddleButton, Qt.MouseButton.NoButton
        button = no_button if kind == QEvent.Type.MouseMove else middle
        buttons = no_button if kind == QEvent.Type.MouseButtonRelease else middle
        event = TimedMouseEvent(kind, position, self.target.mapToGlobal(position),
                                button, buttons, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(self.target, event)

    def _flick(self, delta, release_time=1035, position=None):
        start = QPointF(self.p) if position is None else position
        self._pan_event(QEvent.Type.MouseButtonPress, start, 1000)
        self._pan_event(QEvent.Type.MouseMove, start + delta, 1030)
        self._pan_event(QEvent.Type.MouseButtonRelease, start + delta, release_time)

    def test_pan_coasts_and_restores_the_stationary_grid(self):
        self.view.set_zoom(.1)
        self.view._move_camera(QPointF(.25, .375))
        initial = self.view.viewportTransform().map(QPointF())
        signals = []
        self.view.panningChanged.connect(signals.append)
        self._flick(QPointF(30, -15))
        released = self.view.viewportTransform().map(QPointF())
        self.assertAlmostEqual(released.x() - initial.x(), 30)
        self.assertAlmostEqual(released.y() - initial.y(), -15)
        self.assertEqual(signals, [True])

        self.qt.qWait(60)
        moving = self.view.viewportTransform().map(QPointF())
        self.assertGreater(moving.x(), released.x())
        self.assertLess(moving.y(), released.y())
        self.assertTrue(self.view._rounded_grid_drawn)

        self.qt.qWait(240)
        later = self.view.viewportTransform().map(QPointF())
        self.qt.qWait(60)
        self.assertLess(self.view.viewportTransform().map(QPointF()).x() - later.x(),
                        moving.x() - released.x())
        self.qt.qWait(700)
        stopped = self.view.viewportTransform().map(QPointF())
        self.assertGreater(stopped.x(), moving.x())
        self.assertEqual(signals, [True, False])
        self.assertFalse(self.view._rounded_grid_drawn)
        self.assertFalse(self.view._grid_frame_timer.isActive())
        self.qt.qWait(30)
        self.assertEqual(self.view.viewportTransform().map(QPointF()), stopped)
        self.assertEqual(self.view.undo_stack.count(), 0)

    def test_pan_coast_reuses_stroke_rasters_at_the_release_pixel_phase(self):
        scene = self.view.scene()
        strokes = [
            scene.insert(ObjectData('stroke', x=-180, y=y, payload={
                **self.view.stroke_styles[mode], 'mode': mode,
                'points': [[index * .6, index % 17] for index in range(200)],
            }))
            for mode, y in [('brush', -90), ('highlighter', -50)]
        ]
        self.view._move_camera(QPointF(.25, .375))
        ratio = self.target.devicePixelRatioF()
        now = 1_000_000_000
        with patch('board_app.canvas.perf_counter_ns', side_effect=lambda: now):
            self._flick(QPointF(36, 24) / ratio)
            self.target.grab()
            self.target.grab()
            keys = [stroke._pixmap_key for stroke in strokes]
            for key in keys:
                self.assertIsNotNone(key)
                self.assertFalse(QPixmapCache.find(key).isNull())
            release = self.view.viewportTransform().map(QPointF())
            transform = self.view.transform()
            for _ in range(20):
                now += 6_000_000
                self.view._advance_pan()
                self.target.grab()
                offset = (self.view.viewportTransform().map(QPointF()) - release) * ratio
                self.assertAlmostEqual(offset.x(), round(offset.x()))
                self.assertAlmostEqual(offset.y(), round(offset.y()))
                for stroke, key in zip(strokes, keys):
                    self.assertEqual(stroke._pixmap_key, key)
                    self.assertEqual(stroke._last_paint_signature, stroke._raster_signature)
            self.assertGreater(offset.x(), 65)
            if ratio == 1:
                self.assertEqual(self.view.transform(), transform)

    def test_pan_coast_timer_tracks_a_180_hz_screen_without_rounding_every_frame_up(self):
        now = 1_000_000_000
        with (patch('board_app.canvas.perf_counter_ns', side_effect=lambda: now),
              patch.object(self.view, 'screen') as screen):
            screen.return_value.refreshRate.return_value = 180.
            self._flick(QPointF(30, 15))
            delays = []
            for _ in range(36):
                delay = self.view._pan_timer.interval()
                delays.append(delay)
                now += delay * 1_000_000
                self.view._advance_pan()
            self.assertEqual(set(delays), {2, 3})
            self.assertEqual(sum(delays), 100)
            self.view._pan_velocity = QPointF(140, 70) / self.target.devicePixelRatioF()
            self.view._advance_pan()
            self.assertAlmostEqual(self.view._pan_frame_period, 1_000_000_000 / 180)

    def test_pan_release_after_pause_does_not_coast(self):
        signals = []
        self.view.panningChanged.connect(signals.append)
        self._flick(QPointF(30, -15), release_time=1200)
        released = self.view.viewportTransform()
        self.assertEqual(signals, [True, False])
        self.qt.qWait(60)
        self.assertEqual(self.view.viewportTransform(), released)

    def test_pan_coast_slides_along_content_edge_and_zoom_stops_it(self):
        image = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == 'image')
        item = self.view.scene().insert(image)
        bounds = item.sceneBoundingRect()
        self.view.centerOn(bounds.center())
        limit = self.view._limit_camera_delta(QPointF(10000, 0)).x()
        gap = .25 / self.target.devicePixelRatioF()
        self.view._move_camera(QPointF(limit - 30 - gap, 0))
        self._flick(QPointF(30, 15))
        released = self.view.viewportTransform().mapRect(bounds)
        self.assertAlmostEqual(released.left(), self.target.width() - 1 - gap)
        self.qt.qWait(100)
        moving = self.view.viewportTransform().mapRect(bounds)
        self.assertAlmostEqual(moving.left(), self.target.width() - 1)
        self.assertGreater(moving.top(), released.top() + 10)
        self.assertTrue(self.view.panning)
        self.view.set_zoom(2)
        zoomed = self.view.viewportTransform()
        self.qt.qWait(50)
        self.assertEqual(self.view.viewportTransform(), zoomed)
        self.assertFalse(self.view.panning)

    def test_regrab_stops_the_coast_and_a_click_does_not_restart_it(self):
        signals = []
        self.view.panningChanged.connect(signals.append)
        self._flick(QPointF(30, 15))
        start = QPointF(self.p)
        self._pan_event(QEvent.Type.MouseButtonPress, start, 1040)
        grabbed = self.view.viewportTransform()
        self.qt.qWait(50)
        self.assertEqual(self.view.viewportTransform(), grabbed)
        self._pan_event(QEvent.Type.MouseButtonRelease, start, 1090)
        self.qt.qWait(50)
        self.assertEqual(self.view.viewportTransform(), grabbed)
        self.assertEqual(signals, [True, False])

    def test_pan_coast_stops_at_the_empty_canvas_corner(self):
        self.view.set_zoom(.1)
        limit = self.view._limit_camera_delta(QPointF(10000, -10000))
        self.view._move_camera(limit - QPointF(35, -35))
        initial = self.view.viewportTransform().map(QPointF())
        self._flick(QPointF(30, -30))
        self.qt.qWait(100)
        origin = self.view.viewportTransform().map(QPointF())
        self.assertAlmostEqual(origin.x() - initial.x(), 35)
        self.assertAlmostEqual(origin.y() - initial.y(), -35)
        self.assertTrue(QRectF(self.target.rect()).contains(origin))
        self.assertFalse(self.view.panning)

    def test_pan_coast_uses_the_final_motion_and_stops_before_editing(self):
        self.view.set_tool("brush")
        start = QPointF(self.p)
        self._pan_event(QEvent.Type.MouseButtonPress, start, 1000)
        self._pan_event(QEvent.Type.MouseMove, start + QPointF(30, 0), 1030)
        self._pan_event(QEvent.Type.MouseButtonRelease, start + QPointF(15, 0), 1045)
        released = self.view.viewportTransform().dx()
        self.qt.qWait(60)
        self.assertLess(self.view.viewportTransform().dx(), released)
        self.assertTrue(self.view._cursor_ring().isEmpty())
        self.click(self.q)
        clicked = self.view.viewportTransform()
        self.qt.qWait(60)
        self.assertEqual(self.view.viewportTransform(), clicked)
        self.assertFalse(self.view.panning)
        self.assertFalse(self.view._cursor_ring().isEmpty())
        self.assertEqual(self.view.undo_stack.count(), 1)

    def test_empty_canvas_keeps_the_same_scene_limits_across_zooms(self):
        def pan_to_corner(zoom, direction):
            self.view.set_zoom(zoom)
            self.view._pan = QPointF()
            self.view._pan_to(QPointF(direction * 100000, -direction * 100000))
            transform = self.view.viewportTransform()
            return (transform.map(QPointF()),
                    transform.inverted()[0].map(QRectF(self.target.rect()).center()))

        viewport = QRectF(self.target.rect())
        for direction in (-1, 1):
            with self.subTest(direction=direction):
                origin, minimum_center = pan_to_corner(.1, direction)
                self.assertTrue(viewport.contains(origin))
                origin, closer_center = pan_to_corner(1, direction)
                self.assertFalse(viewport.contains(origin))
                self.assertAlmostEqual(closer_center.x(), minimum_center.x(), places=5)
                self.assertAlmostEqual(closer_center.y(), minimum_center.y(), places=5)
                self.view.set_zoom(.1)
                self.assertTrue(viewport.contains(self.view.viewportTransform().map(QPointF())))

        self.view.resize(300, 180)
        self.assertTrue(QRectF(self.target.rect()).contains(
            self.view.viewportTransform().map(QPointF())))

    def test_pan_keeps_content_bounds_in_view_and_reverses_at_the_edge(self):
        scene = self.view.scene()
        image = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == 'image')
        first = scene.insert(image)
        second = scene.insert(replace(image, id="second-image", x=image.x + 1600))
        first.setSelected(True)
        second.setSelected(True)
        bounds = first.sceneBoundingRect().united(second.sceneBoundingRect())
        self.view.centerOn(bounds.center())
        self.view._pan = QPointF()

        def visible_bounds():
            mapped = self.view.viewportTransform().mapRect(bounds)
            return mapped.intersected(QRectF(self.target.rect()))

        self.assertFalse(visible_bounds().isEmpty())
        for item in scene.by_id.values():
            mapped = self.view.viewportTransform().mapRect(item.sceneBoundingRect())
            self.assertFalse(mapped.intersects(QRectF(self.target.rect())))

        for end in (QPointF(10000.25, -10000.5), QPointF(-10000.5, 10000.25)):
            self.view._pan_to(end)
            visible = visible_bounds()
            self.assertGreater(visible.width(), 0)
            self.assertGreater(visible.height(), 0)
        self.view._pan_to(end + QPointF(4, -4))
        self.assertGreater(visible_bounds().width(), visible.width())
        self.assertGreater(visible_bounds().height(), visible.height())

        pixel = QPointF(self.target.rect().center())
        wheel = QWheelEvent(pixel, self.target.mapToGlobal(pixel), QPoint(), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(self.target, wheel)
        self.assertFalse(visible_bounds().isEmpty())
        self.view.set_zoom(8)
        self.assertFalse(visible_bounds().isEmpty())
        self.view.resize(300, 180)
        self.assertFalse(visible_bounds().isEmpty())

        scene.replace_objects([], ["second-image"])
        bounds = first.sceneBoundingRect()
        self.assertFalse(visible_bounds().isEmpty())

    def test_pan_moves_image_with_fractional_pointer_steps(self):
        image = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == 'image')
        item = self.view.scene().insert(image)
        scene_pos = item.pos()
        initial = self.view.viewportTransform().map(scene_pos)
        start = QPointF(self.p) + QPointF(.2, .4)
        middle, no_button = Qt.MouseButton.MiddleButton, Qt.MouseButton.NoButton

        def send(kind, position, button, buttons):
            global_position = self.target.mapToGlobal(position)
            event = QMouseEvent(kind, position, global_position, button, buttons,
                                Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(self.target, event)

        send(QEvent.Type.MouseButtonPress, start, middle, middle)
        for count in range(1, 6):
            offset = QPointF(.8 * count, -.4 * count)
            send(QEvent.Type.MouseMove, start + offset, no_button, middle)
            mapped = self.view.viewportTransform().map(scene_pos) - initial
            self.assertAlmostEqual(mapped.x(), offset.x())
            self.assertAlmostEqual(mapped.y(), offset.y())
            self.assertEqual(item.pos(), scene_pos)

        offset = QPointF(4.8, -2.4)
        send(QEvent.Type.MouseButtonRelease, start + offset, middle, no_button)
        mapped = self.view.viewportTransform().map(scene_pos) - initial
        self.assertAlmostEqual(mapped.x(), offset.x())
        self.assertAlmostEqual(mapped.y(), offset.y())

    def test_selection_move_marquee_and_escape(self):
        from PyQt6.QtCore import QPoint
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        self.view.set_tool("select")
        self.click(self.p)
        self.click(self.q, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(len(self.view.scene().selectedItems()), 2)
        before = self.view.scene().document()
        self.drag(self.p, self.p + QPoint(23, 19))
        self.assertEqual(self.view.undo_stack.count(), 3)
        self.view.undo_stack.undo()
        self.assertEqual(before, self.view.scene().document())
        self.click(self.q + QPoint(40, 40))
        self.assertFalse(self.view.scene().selectedItems())
        self.drag(self.p - QPoint(10, 10), self.q + QPoint(10, 10))
        self.assertEqual(len(self.view.scene().selectedItems()), 2)
        self.qt.keyClick(self.view, Qt.Key.Key_Escape)
        self.assertFalse(self.view.scene().selectedItems())

    def test_ctrl_a_selects_all_objects_including_offscreen_objects(self):
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        scene = self.view.scene()
        items = list(scene.by_id.values())
        items[1].setX(10000)
        before = scene.document()
        history = self.view.undo_stack.count()

        for key in (Qt.Key.Key_A, ord("Ф")):
            with self.subTest(key=key):
                scene.clearSelection()
                items[0].setSelected(True)
                event = QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.ControlModifier,
                                  0x1e, 0x41, 0)
                QApplication.sendEvent(self.view, event)
                self.assertCountEqual(scene.selectedItems(), items)

        self.assertEqual(self.view.tool, "select")
        self.assertEqual(scene.document(), before)
        self.assertEqual(self.view.undo_stack.count(), history)

    def test_ctrl_a_selects_text_while_editing(self):
        self.view.set_tool("brush")
        self.click(self.q)
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "abc")
        self.qt.keyClick(self.view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)

        self.assertEqual(self.view._editor.textCursor().selectedText(), "abc")
        self.assertEqual(self.view.scene().selectedItems(), [self.view._editor])

    def test_text_local_keys_then_tool_commit(self):
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "abc")
        self.qt.keyClick(self.view, Qt.Key.Key_Home)
        self.qt.keyClick(self.view, Qt.Key.Key_Delete)
        self.assertEqual(self.view.scene().document().objects[0].payload["text"], "bc")
        self.qt.keyClick(self.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.view.scene().document().objects[0].payload["text"], "abc")
        self.view.set_tool("brush")
        self.assertEqual(self.view.undo_stack.count(), 1)
        self.view.undo_stack.undo()
        self.assertFalse(self.view.scene().document().objects)


    def test_zoom_anchor_and_limits(self):
        from PyQt6.QtCore import QPoint
        from PyQt6.QtGui import QWheelEvent
        def wheel(amount):
            event = QWheelEvent(QPointF(self.p), QPointF(self.target.mapToGlobal(self.p)),
                QPoint(), QPoint(0, amount), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(self.target, event)
        original = self.view.mapToScene(self.p)
        wheel(120)
        self.assertGreater(self.view.zoom, 1)
        self.assertLess((self.view.mapToScene(self.p) - original).manhattanLength(), 2)
        wheel(120 * 50)
        self.assertAlmostEqual(self.view.zoom, 8)
        wheel(-120 * 50)
        self.assertAlmostEqual(self.view.zoom, .1)

    def test_mixed_selection_erase_style_layer_and_image_resize(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from PyQt6.QtCore import QPoint
        scene = self.view.scene()
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "text")
        self.view.set_tool("brush")
        self.drag(self.p, self.q)
        self.view.set_tool("select")
        image_data = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == "image")
        from PyQt6.QtGui import QImage
        with TemporaryDirectory() as folder:
            path = Path(folder) / "карта.png"
            image = QImage.fromData(image_data.payload["data"]).scaled(40, 30)
            self.assertTrue(image.save(str(path)))
            self.view.add_image(path)
        image = scene.selectedItems()[0]
        corner = self.view.mapFromScene(image.sceneBoundingRect().bottomRight())
        initial = scene.document()
        # This test checks raw resize geometry; snapping has dedicated gesture tests.
        self.view.grid_snap = self.view.object_snap = False
        self.drag(corner, corner + QPoint(40, 30))
        self.assertEqual(scene.document().objects[-1].payload["width"], 80)
        self.view.undo()
        self.assertEqual(scene.document(), initial)
        self.view.change_layer(False)
        self.assertLess(scene.document().objects[-1].z, scene.document().objects[0].z)
        self.view.undo()
        for i in scene.by_id.values():
            i.setSelected(True)
        self.view.apply_style({"color": "#ff3311"})
        self.assertEqual([o.payload.get("color") for o in scene.document().objects],
                         ["#ff3311", "#ff3311", None])
        self.view.delete_selected()
        self.assertFalse(scene.document().objects)
        self.view.undo()
        self.view.set_tool("eraser")
        self.drag(self.p, self.view.mapFromScene(QPointF(image_data.x, image_data.y)))
        self.assertEqual([o.kind for o in scene.document().objects], ["text", "image"])
        self.view.undo()
        self.assertEqual(len(scene.document().objects), 3)

    def test_same_layer_restore_preserves_stacking_and_document_order(self):
        scene = self.view.scene()
        base = next(o for o in BoardDocument.from_dict(board_data()).objects if o.kind == "stroke")
        from uuid import uuid4
        objects = [replace(base, id=str(uuid4())) for _ in range(3)]
        scene.set_document(BoardDocument(objects))
        middle = scene.by_id[objects[1].id]
        middle.setSelected(True)
        self.view.delete_selected()
        self.view.undo()
        self.assertEqual(scene.document().objects, objects)
        self.assertEqual([i.object_id for i in scene.items()], [o.id for o in reversed(objects)])


    def test_double_click_edit_and_board_redo_shortcut(self):
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "abc")
        self.view.set_tool("select")
        item = self.view.scene().selectedItems()[0]
        point = self.view.mapFromScene(item.sceneBoundingRect().center())
        before = self.view.scene().document()
        self.qt.mouseDClick(self.target, self.left, pos=point)
        self.assertTrue(item.editing)
        self.qt.keyClick(self.view, Qt.Key.Key_End)
        self.qt.keyClicks(self.view, "def")
        self.qt.keyClick(self.view, Qt.Key.Key_Escape)
        after = self.view.scene().document()
        self.assertEqual(after.objects[0].payload["text"], "abcdef")
        self.assertFalse(self.view.scene().selectedItems())
        self.qt.keyClick(self.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(before, self.view.scene().document())
        self.qt.keyClick(self.view, Qt.Key.Key_Z,
                         Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(after, self.view.scene().document())


    def test_new_edit_session_undo_stops_at_committed_text(self):
        self.view.set_tool("text")
        self.click(self.p)
        self.qt.keyClicks(self.view, "previous")
        self.view.set_tool("select")
        item = self.view.scene().selectedItems()[0]
        self.qt.mouseDClick(self.target, self.left,
                            pos=self.view.mapFromScene(item.sceneBoundingRect().center()))
        self.qt.keyClick(self.view, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(item.toPlainText(), "previous")


    def test_eraser_inside_open_outline_leaves_stroke(self):
        from PyQt6.QtCore import QPoint
        self.view.set_tool("brush")
        self.qt.mousePress(self.target, self.left, pos=self.p)
        self.qt.mouseMove(self.target, self.p + QPoint(100, 0))
        self.qt.mouseRelease(self.target, self.left, pos=self.p + QPoint(100, 100))
        self.view.set_tool("eraser")
        self.click(self.p + QPoint(75, 25))
        self.assertEqual(len(self.view.scene().document().objects), 1)

    def test_stationary_brush_beyond_coordinate_limit_is_a_dot(self):
        from board_app.model import MAX_BOARD_NUMBER
        self.view.centerOn(MAX_BOARD_NUMBER + 500, 0)
        self.view.set_tool("brush")
        self.click(self.p)
        stroke = self.view.scene().document().objects[0]
        self.assertEqual(stroke.x, MAX_BOARD_NUMBER)
        self.assertEqual(stroke.payload["points"], [[0, 0]])

    def test_collapsed_marquee_restores_initial_selection(self):
        from PyQt6.QtCore import QPoint
        self.view.set_tool("brush")
        self.click(self.p)
        self.click(self.q)
        self.view.set_tool("select")
        for mod in (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
            with self.subTest(mod=mod):
                self.click(self.p)
                first = self.view.scene().selectedItems()[0]
                start = self.p - QPoint(8, 8)
                self.qt.mousePress(self.target, self.left, mod, start)
                self.qt.mouseMove(self.target, self.q + QPoint(8, 8))
                self.assertEqual(len(self.view.scene().selectedItems()), 2)
                self.qt.mouseRelease(self.target, self.left, mod, start)
                expected = [first] if mod == Qt.KeyboardModifier.ShiftModifier else []
                self.assertEqual(self.view.scene().selectedItems(), expected)


if __name__ == "__main__":
    unittest.main()

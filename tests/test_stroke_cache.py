import unittest
from math import sin

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPixmapCache, QRegion, QTransform
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QStyleOptionGraphicsItem, QWidget

from board_app.canvas import BoardView
from board_app.items import StrokeItem


class StrokeCacheTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def render(self, item, widget, zoom=1., ratio=1., offset=0.):
        image = QImage(400, 360, QImage.Format.Format_RGB32)
        image.setDevicePixelRatio(ratio)
        image.fill(0xffebf2cf)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setWorldTransform(QTransform(zoom, 0, 0, zoom, 15 + offset, 70 + offset))
        item.paint(painter, QStyleOptionGraphicsItem(), widget)
        painter.end()
        return image

    def make_stroke(self, mode):
        return StrokeItem({"mode": mode, "color": "#a837cd", "width": 16,
                           "points": [[i * .3, round(50 * sin(i / 11))] for i in range(600)]})

    def test_cache_threshold_includes_100_points(self):
        widget = QWidget()
        for count in (99, 100):
            with self.subTest(count=count):
                item = self.make_stroke('brush')
                item.set_points(item.payload()['points'][:count])
                self.render(item, widget)
                self.render(item, widget)
                self.assertEqual(item._pixmap_key is not None, count == 100)

    def make_diagnostic_view(self):
        view = BoardView()
        self.addCleanup(view.close)
        view.resize(720, 420)
        view.grid_visible = False
        view.show()
        self.app.processEvents()
        return view

    def test_d_shows_red_bounds_of_each_cached_stroke_and_preserves_selection(self):
        view = self.make_diagnostic_view()
        brush = self.make_stroke('brush')
        highlight = self.make_stroke('highlighter')
        for item, y in ((brush, -73), (highlight, 73)):
            view.scene().addItem(item)
            item.setPos(-100, y)
        brush.setFlag(brush.GraphicsItemFlag.ItemIsSelectable)
        brush.setSelected(True)
        viewport = view.viewport()
        viewport.grab()

        def colors_at_left_edge(image, item):
            rect = view.mapFromScene(item.sceneBoundingRect()).boundingRect()
            ratio = image.devicePixelRatio()
            x, y = round(rect.left() * ratio), round(rect.center().y() * ratio)
            return {image.pixelColor(col, y).name() for col in range(x - 3, x + 6)}

        def has_blue(colors):
            return any(color.blue() > color.red() + 90 and color.green() > color.red() + 25
                       for color in map(QColor, colors))

        original = viewport.grab().toImage()
        self.assertNotIn('#ff0000', colors_at_left_edge(original, brush))
        self.assertNotIn('#ff0000', colors_at_left_edge(original, highlight))

        QTest.keyClick(view, Qt.Key.Key_D)
        image = viewport.grab().toImage()
        self.assertIn('#ff0000', colors_at_left_edge(image, brush))
        self.assertTrue(has_blue(colors_at_left_edge(image, brush)))
        self.assertIn('#ff0000', colors_at_left_edge(image, highlight))

        QTest.keyClick(view, Qt.Key.Key_D)
        image = viewport.grab().toImage()
        self.assertNotIn('#ff0000', colors_at_left_edge(image, brush))
        self.assertTrue(has_blue(colors_at_left_edge(image, brush)))
        self.assertNotIn('#ff0000', colors_at_left_edge(image, highlight))
        self.assertEqual(image, original)

    def test_diagnostic_bounds_follow_raster_creation_zoom_changes_and_eviction(self):
        view = self.make_diagnostic_view()
        item = self.make_stroke('brush')
        widget = view.viewport()
        QTest.keyClick(view, Qt.Key.Key_D)

        def assert_raster_bounds(zoom):
            image = self.render(item, widget, zoom)
            x = round(15 - zoom * 8)
            self.assertTrue(any(image.pixelColor(col, 62) == QColor('#ff0000')
                                for col in range(x - 2, x + 3)))

        self.assertEqual(self.render(item, widget), self.render(item, None))
        assert_raster_bounds(1.)
        self.assertEqual(self.render(item, widget, .5), self.render(item, None, .5))
        assert_raster_bounds(.5)
        QPixmapCache.remove(item._pixmap_key)
        self.assertEqual(self.render(item, widget, .5), self.render(item, None, .5))

    def test_disabling_d_updates_the_canvas_outside_the_monitor_panel(self):
        class PaintRegion(QObject):
            region = QRegion()

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Paint:
                    self.region = self.region.united(event.region())
                return False

        view = self.make_diagnostic_view()
        viewport = view.viewport()
        QTest.keyClick(view, Qt.Key.Key_D)
        self.app.processEvents()
        paints = PaintRegion(viewport)
        viewport.installEventFilter(paints)

        QTest.keyClick(view, Qt.Key.Key_D)
        self.app.processEvents()

        self.assertTrue(paints.region.contains(viewport.rect().center()))

    def test_completed_dense_stroke_reuses_raster_and_matches_vector_render(self):
        widget = QWidget()
        for mode in ("brush", "highlighter"):
            item = self.make_stroke(mode)
            for ratio in (1., 1.25, 1.5, 2.):
                for zoom, phase in ((.5, .2), (1., .5)):
                    with self.subTest(mode=mode, ratio=ratio, zoom=zoom):
                        self.render(item, widget, zoom, ratio, phase)
                        self.render(item, widget, zoom, ratio, phase)
                        key = getattr(item, "_pixmap_key", None)
                        self.assertIsNotNone(key)
                        self.assertFalse(QPixmapCache.find(key).isNull())
                        translated = phase + 1 / ratio
                        self.assertEqual(self.render(item, widget, zoom, ratio, translated),
                                         self.render(item, None, zoom, ratio, translated))
                        self.assertEqual(item._pixmap_key, key)
                        shifted = phase + .37 / ratio
                        self.render(item, widget, zoom, ratio, shifted)
                        self.assertEqual(self.render(item, widget, zoom, ratio, shifted),
                                         self.render(item, None, zoom, ratio, shifted))
                        self.assertNotEqual(item._pixmap_key, key)

    def test_active_short_and_oversized_strokes_do_not_allocate_rasters(self):
        widget = QWidget()
        live = self.make_stroke("brush")
        live.set_points(live.payload()["points"], drawing=True)
        short = self.make_stroke("brush")
        short.set_points([[0, 0], [120, 80]])
        large = self.make_stroke("brush")
        for item, zoom in ((live, 1.), (short, 1.), (large, 8.)):
            with self.subTest(zoom=zoom, points=len(item.payload()["points"])):
                self.render(item, widget, zoom)
                self.render(item, widget, zoom)
                self.assertIsNone(item._pixmap_key)
        live.finish_drawing()
        self.render(live, widget)
        self.render(live, widget)
        self.assertIsNotNone(live._pixmap_key)
        live.set_points([[0, 0], [30, 15]])
        self.assertIsNone(live._pixmap_key)

    def test_pixel_phase_does_not_split_at_an_integer_due_to_roundoff(self):
        widget = QWidget()
        item = self.make_stroke("brush")
        self.render(item, widget)
        expected = self.render(item, widget)
        key = item._pixmap_key
        self.assertIsNotNone(key)
        self.assertEqual(self.render(item, widget, offset=-1e-10), expected)
        self.assertEqual(item._last_paint_signature, item._raster_signature)
        self.assertEqual(item._pixmap_key, key)

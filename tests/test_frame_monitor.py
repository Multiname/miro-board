import unittest
from itertools import count
from time import perf_counter_ns
from unittest.mock import patch

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from board_app.canvas import BoardView


class FrameMonitorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.view = BoardView()
        self.addCleanup(self.view.close)
        self.view.resize(720, 420)
        self.view.show()
        self.app.processEvents()

    def test_physical_d_toggles_measurement_without_autorepeat(self):
        def press_d(repeat=False):
            event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_L, Qt.KeyboardModifier.NoModifier,
                              0x20, 0, 0, 'в', repeat)
            QApplication.sendEvent(self.view, event)

        with patch('board_app.canvas.perf_counter_ns',
                   side_effect=count(1_000_000_000, 2_500_000)) as clock:
            self.view.viewport().repaint()
            self.assertEqual(clock.call_count, 0)

            press_d()
            self.assertTrue(getattr(self.view, '_frame_monitor', None))
            panel = self.view._frame_monitor
            self.assertTrue(panel.isVisible())
            self.view.viewport().repaint()
            self.view.viewport().repaint()
            self.assertEqual(clock.call_count, 4)
            self.assertEqual(list(panel.samples), [
                (1_000_000_000, None, 2.5),
                (1_005_000_000, 200.0, 2.5),
            ])

            press_d(repeat=True)
            self.assertTrue(panel.isVisible())
            press_d()
            self.assertFalse(panel.isVisible())
            clock.reset_mock()
            self.view.viewport().repaint()
            self.app.processEvents()
            self.assertEqual(clock.call_count, 0)

    def test_panel_stays_anchored_and_its_refresh_does_not_paint_the_board(self):
        QTest.keyClick(self.view, Qt.Key.Key_D)
        self.assertTrue(getattr(self.view, '_frame_monitor', None))
        panel = self.view._frame_monitor
        self.view.resize(830, 480)
        self.view.centerOn(QPointF(200, -210))
        self.app.processEvents()
        viewport = self.view.viewport()
        self.assertEqual(panel.geometry().right(), viewport.geometry().right() - 10)
        self.assertEqual(panel.y(), viewport.y() + 10)
        self.assertEqual(panel.focusPolicy(), Qt.FocusPolicy.NoFocus)
        self.assertTrue(panel.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        with patch('board_app.canvas.perf_counter_ns', wraps=perf_counter_ns) as clock:
            QTest.qWait(240)
            self.assertEqual(clock.call_count, 0)

    def test_graph_and_numbers_use_180_hz_threshold(self):
        QTest.keyClick(self.view, Qt.Key.Key_D)
        self.assertTrue(getattr(self.view, '_frame_monitor', None))
        panel = self.view._frame_monitor
        self.app.processEvents()
        panel.samples.clear()

        def red_pixels(image, x_range, y_range):
            ratio = image.devicePixelRatio()
            # Include antialiased red paint while excluding subpixel text fringes.
            return sum(
                color.red() >= 195 and color.green() < 110
                and abs(color.green() - color.blue()) <= 4
                for y in y_range for x in x_range
                for color in (image.pixelColor(round(x * ratio), round(y * ratio)),)
            )

        def check_colors(fps, prep_ms, is_red):
            panel.samples.clear()
            panel.record_frame(1_000_000_000 - round(1_000_000_000 / fps), 2.5)
            panel.record_frame(1_000_000_000, prep_ms)
            with patch('board_app.frame_monitor.perf_counter_ns', return_value=1_000_000_000):
                image = panel.grab().toImage()
            for ys in (range(6, 34), range(35, 64)):
                self.assertEqual(bool(red_pixels(image, range(8, 130), ys)), is_red)
                self.assertEqual(bool(red_pixels(image, range(135, 220), ys)), is_red)

        check_colors(200, 5.0, False)
        check_colors(185, 5.4, False)
        check_colors(175, 5.8, True)

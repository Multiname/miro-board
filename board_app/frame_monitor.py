"""Read-only canvas frame statistics and one-second history."""
from collections import deque
from time import perf_counter_ns

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QWidget


SECOND_NS = 1_000_000_000
TARGET_HZ = 180
TEXT = QColor("#202124")
TRACE = QColor("#4262ff")
SLOW = QColor("#c52222")
BORDER = QColor("#eaeaea")


class FrameMonitor(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(224, 68)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        # Refresh this sibling of the viewport without requesting a canvas paint.
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.samples = deque()
        self.refresh = QTimer(self)
        self.refresh.setInterval(100)
        self.refresh.timeout.connect(self.update)

    def record_frame(self, started, prep_ms):
        interval = started - self.samples[-1][0] if self.samples else 0
        fps = SECOND_NS / interval if interval > 0 else None
        self.samples.append((started, fps, prep_ms))
        while self.samples[0][0] < started - SECOND_NS:
            self.samples.popleft()

    def paintEvent(self, event):
        now = perf_counter_ns()
        since = now - SECOND_NS
        history = [(t, fps, ms) for t, fps, ms in self.samples if t >= since]
        _, fps, prep_ms = self.samples[-1] if self.samples else (None, None, None)
        if not history:
            fps = 0.0

        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.GlobalColor.white)
        painter.setPen(BORDER)
        painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

        self._draw_metric(painter, since, 7, [(t, f) for t, f, _ in history if f is not None],
                          fps, "FPS", minimum_scale=240, limit=TARGET_HZ, low_is_slow=True)
        self._draw_metric(painter, since, 37, [(t, ms) for t, _, ms in history],
                          prep_ms, "мс", minimum_scale=10, limit=1000 / TARGET_HZ)
        painter.end()

    def _draw_metric(self, painter, since, y, history, value, unit, minimum_scale,
                     limit, low_is_slow=False):
        def is_slow(sample):
            return sample < limit if low_is_slow else sample > limit

        axis = QRectF(9, y, 119, 24)
        painter.setPen(BORDER)
        painter.drawLine(axis.bottomLeft(), axis.bottomRight())
        painter.drawLine(axis.bottomLeft(), axis.topLeft())

        scale = max(minimum_scale, max((v for _, v in history), default=0))
        points = QPolygonF()
        slow_points = QPolygonF()
        for timestamp, sample in history:
            point = QPointF(axis.left() + axis.width() * (timestamp - since) / SECOND_NS,
                            axis.bottom() - axis.height() * sample / scale)
            points.append(point)
            if is_slow(sample):
                slow_points.append(point)

        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(TRACE, 1))
        painter.drawPolyline(points)
        painter.setPen(QPen(TRACE, 2))
        painter.drawPoints(points)
        painter.setPen(QPen(SLOW, 3))
        painter.drawPoints(slow_points)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)

        painter.setPen(SLOW if value is not None and is_slow(value) else TEXT)
        precision = 1 if low_is_slow else 2
        number = "—" if value is None else f"{value:.{precision}f}"
        painter.drawText(QRectF(136, y, 80, 24), Qt.AlignmentFlag.AlignRight |
                         Qt.AlignmentFlag.AlignVCenter, f"{number} {unit}")

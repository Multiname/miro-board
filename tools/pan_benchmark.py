"""Measure synchronous Qt pan and paint work. Run with python tools/pan_benchmark.py."""
import argparse
from math import ceil
from statistics import median
from tempfile import TemporaryDirectory
from pathlib import Path
from time import perf_counter_ns

from PyQt6.QtCore import QBuffer, QEvent, QIODevice, QObject, QPointF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from board_app.items import ImageItem
from board_app.window import MainWindow
from board_app.storage import load_document


class Counters(QObject):
    paints = 0
    scrolls = 0

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Paint:
            self.paints += 1
        return False

    def on_scroll(self):
        self.scrolls += 1


def percentile(samples, fraction):
    return sorted(samples)[ceil(len(samples) * fraction) - 1]


def measure_edges(app, window, item):
    view = window.view
    view.grid_visible = False
    view.centerOn(0, 0)
    view._pan = QPointF()
    item.setPos(-200, -150)
    app.processEvents()
    ratio = view.viewport().devicePixelRatioF()
    corner = view.viewport().mapTo(window, view.mapFromScene(item.pos()))
    x, y = round(corner.x() * ratio), round(corner.y() * ratio)
    edges = []
    for offset in [*range(81), *range(79, -1, -1)]:
        view._pan_to(QPointF(offset / ratio, offset / ratio))
        app.processEvents()
        frame = window.screen().grabWindow(int(window.winId())).toImage()
        def inside(px, py):
            return frame.pixelColor(px, py).name() == '#987654'
        left = next(i for i in range(x - 5, x + 90) if inside(i, y + 110))
        top = next(i for i in range(y - 5, y + 90) if inside(x + 110, i))
        edges.append((left - offset, top - offset))
    print("DPR", ratio, "frames", len(edges), "unexpected edge positions",
          sum(edge != edges[0] for edge in edges))
    if any(edge != edges[0] for edge in edges):
        raise AssertionError('Rendered image edge deviated from the input trajectory')


def measure_board(app, view, path):
    view.scene().set_document(load_document(path))
    view.grid_visible = False
    images = [i for i in view.scene().items() if isinstance(i, ImageItem)]
    centers = {"board": view.scene().itemsBoundingRect().center()}
    if images:
        largest = max(images, key=lambda i: i.boundingRect().width() * i.boundingRect().height())
        centers["largest_image"] = largest.sceneBoundingRect().center()
    ratio = view.viewport().devicePixelRatioF()
    print("DPR location direction run p50_ms p95_ms p99_ms over_budget/210")
    for location, center in centers.items():
        for diagonal in (False, True):
            for run in (1, 2):
                view.centerOn(center)
                view._pan = QPointF()
                app.processEvents()
                samples = []
                for index in range(240):
                    distance = index % 60 if index // 60 % 2 == 0 else 59 - index % 60
                    position = QPointF(distance / ratio, distance / ratio if diagonal else 0)
                    start = perf_counter_ns()
                    view._pan_to(position)
                    app.processEvents()
                    if index >= 30:
                        samples.append((perf_counter_ns() - start) / 1e6)
                print(ratio, location, "diagonal" if diagonal else "horizontal", run,
                      *(round(percentile(samples, q), 2) for q in (.5, .95, .99)),
                      sum(t > 1000 / 180 for t in samples))


def measure_grid(app, window, path):
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtGui import QMouseEvent
    from PyQt6.QtTest import QTest

    window.resize(2560, 1369)
    view = window.view
    view.scene().set_document(load_document(path))
    view.centerOn(3711, -143)
    target = view.viewport()
    start = QPoint(1280, 660)
    middle = Qt.MouseButton.MiddleButton
    for grid in (True, False):
        view.grid_visible = grid
        app.processEvents()
        for sign in (1, -1):
            samples = []
            origin = view.viewportTransform().map(QPointF())
            QTest.mousePress(target, middle, pos=start)
            for cycle in range(3):
                for step in (*range(1, 81), *range(79, -1, -1)):
                    delta = QPointF(3 * step, sign * 3 * step)
                    pos = QPointF(start) + delta
                    event = QMouseEvent(QEvent.Type.MouseMove, pos, target.mapToGlobal(pos),
                                        Qt.MouseButton.NoButton, middle, Qt.KeyboardModifier.NoModifier)
                    begin = perf_counter_ns()
                    QApplication.sendEvent(target, event)
                    app.processEvents()
                    samples.append((perf_counter_ns() - begin) / 1e6)
                    assert view.viewportTransform().map(QPointF()) - origin == delta
            QTest.mouseRelease(target, middle, pos=start)
            print("grid", grid, "dy sign", sign, "p50/p95/p99 ms",
                  *(round(percentile(samples, q), 2) for q in (.5, .95, .99)),
                  "over 180Hz budget", sum(t > 1000 / 180 for t in samples), "/", len(samples))


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--edges", action="store_true")
    modes.add_argument("--board", type=Path)
    modes.add_argument('--grid-board', type=Path, help='replay the reference board screenshot trajectory')
    args = parser.parse_args()
    app = QApplication([])
    with TemporaryDirectory() as directory:
        window = MainWindow(Path(directory))
        window.resize(1280, 800)
        window.show()
        app.processEvents()
        view = window.view
        if args.grid_board:
            measure_grid(app, window, args.grid_board)
            window.close()
            return
        if args.board:
            measure_board(app, view, args.board)
            window.close()
            return
        counts = Counters()
        view.viewport().installEventFilter(counts)
        view.viewportMoved.connect(counts.on_scroll)
        image = QImage(4096, 3072, QImage.Format.Format_RGB32)
        image.fill(0xff987654)
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        item = ImageItem(dict(data=bytes(buffer.data()), width=900, height=675))
        view.scene().addItem(item)
        item.setPos(-450, -337)
        if args.edges:
            measure_edges(app, window, item)
            window.close()
            return
        print('image grid diagonal median_ms p95_ms p99_ms paints scrolls max_error_px')
        for visible, grid in [(False, False), (False, True), (True, False), (True, True)]:
            item.setVisible(visible)
            view.grid_visible = grid
            for diagonal in (False, True):
                view.centerOn(0, 0)
                view._pan = QPointF()
                step = 1 / view.viewport().devicePixelRatioF()
                samples = []
                origin = view.viewportTransform().map(item.pos())
                max_error = 0
                for index in range(240):
                    offset = step * (index % 60 if index // 60 % 2 == 0 else 59 - index % 60)
                    if index == 30:
                        counts.paints = counts.scrolls = 0
                    start = perf_counter_ns()
                    view._pan_to(QPointF(offset, offset if diagonal else 0))
                    app.processEvents()
                    if index >= 30:
                        samples.append((perf_counter_ns() - start) / 1e6)
                        actual = view.viewportTransform().map(item.pos()) - origin
                        error = actual - view._pan
                        max_error = max(max_error, abs(error.x()) / step, abs(error.y()) / step)
                print(visible, grid, diagonal, *(round(x, 3) for x in
                      (median(samples), percentile(samples, .95), percentile(samples, .99))), counts.paints, counts.scrolls, round(max_error, 5))
        window.close()


if __name__ == "__main__":
    main()

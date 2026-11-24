"""Measure visible board updates on the primary Windows display using FFmpeg ddagrab."""
import argparse
from fractions import Fraction
from math import ceil, sin
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import perf_counter, sleep

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from board_app.items import StrokeItem
from board_app.storage import load_document
from board_app.window import MainWindow


def measure(app, window, sign, stroke_mode):
    view = window.view
    target = view.viewport()
    # A horizontal strip intersects the textured portrait throughout the sweep.
    corner = target.mapToGlobal(view.mapFromScene(QPointF(2880, -80)))
    x, y = corner.x(), corner.y() + (247 if sign == 1 else 8)
    size = 480
    screen = window.screen()
    if (screen != app.primaryScreen() or target.devicePixelRatioF() != 1
            or not screen.geometry().contains(QPoint(x + size, y + 8))):
        raise RuntimeError("This screenshot trajectory requires the primary screen at 100% DPI")
    for point in (QPoint(x, y), QPoint(x + size - 1, y + 7)):
        if app.widgetAt(point) is not target:
            raise RuntimeError("The capture strip must be visible in the board viewport")
    source = (f"ddagrab=output_idx=0:draw_mouse=0:framerate=1000:dup_frames=0:"
              f"video_size={size}x8:offset_x={x}:offset_y={y},hwdownload,format=bgra")
    # Keep capture timestamps at their original precision for the pause threshold.
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", source,
               "-fps_mode", "passthrough", "-enc_time_base", "filter",
               "-threads:v", "1", "-flush_packets", "1",
               "-f", "framecrc", "-"]
    ready = Event()
    frames = []
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          text=True, creationflags=subprocess.CREATE_NO_WINDOW) as capture:
        def read_frames():
            time_base = None
            for line in capture.stdout:
                if line.startswith("#tb 0:"):
                    time_base = Fraction(line.split(":", 1)[1].strip())
                elif line.startswith("0,") and time_base is not None:
                    fields = line.split(",")
                    frames.append((int(fields[2]) * time_base, fields[-1].strip()))
                    ready.set()

        reader = Thread(target=read_frames)
        reader.start()
        middle = Qt.MouseButton.MiddleButton
        start = QPoint(1280, 660)
        pos = QPointF(start)
        press = QMouseEvent(QEvent.Type.MouseButtonPress, pos, target.mapToGlobal(pos),
                            middle, middle, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target, press)
        try:
            if not ready.wait(5):
                raise RuntimeError("No desktop frames received from FFmpeg")
            sleep(.35)
            baseline = frames[-1][1]
            begin_index = len(frames)
            begin = perf_counter()
            previous = 0
            moves = 0
            while (elapsed := perf_counter() - begin) < 6:
                # One round trip per second, independent of capture and paint speed.
                step = round(240 * (1 - abs(2 * (elapsed % 1) - 1)))
                if step == previous:
                    app.processEvents()
                    continue
                pos = QPointF(start + QPoint(step, sign * step))
                event = QMouseEvent(QEvent.Type.MouseMove, pos, target.mapToGlobal(pos),
                                    Qt.MouseButton.NoButton, middle, Qt.KeyboardModifier.NoModifier)
                QApplication.sendEvent(target, event)
                app.processEvents()
                previous = step
                moves += 1
            # Keep the same untimed synthetic input as the sweep so the
            # measurement ends at the baseline instead of coasting past it.
            pos = QPointF(start)
            release = QMouseEvent(QEvent.Type.MouseButtonRelease, pos, target.mapToGlobal(pos),
                                  middle, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(target, release)
            app.processEvents()
            duration = perf_counter() - begin
            sleep(.35)
            last = baseline
            changes = []
            for timestamp, checksum in frames[begin_index:]:
                if checksum != last:
                    changes.append(timestamp)
                    last = checksum
            if len(changes) < 2 or last != baseline:
                raise RuntimeError("Could not verify movement and return of the desktop strip")
            intervals = sorted(b - a for a, b in zip(changes, changes[1:]))
            p99 = intervals[ceil(.99 * len(intervals)) - 1]
            pauses = sum(interval > Fraction(11, 1000) for interval in intervals)
            print(f"strokes={stroke_mode} grid={view.grid_visible} dy={sign:+d} "
                  f"visible_changes={len(changes)} seconds={duration:.3f} "
                  f"fps={len(changes) / duration:.1f} p99_ms={float(p99 * 1000):.2f} "
                  f"pauses_over_11_ms={pauses} moves={moves}", flush=True)
        finally:
            capture.terminate()
            capture.wait()
            reader.join()


def draw_dense_strokes(app, view):
    target = view.viewport()
    left = Qt.MouseButton.LeftButton
    view.set_tool("brush")
    view.scene().settings["brush"]["width"] = 20
    existing = set(view.scene().by_id)
    for index in range(6):
        x = target.width() - 400 + index % 2 * 20
        y = 245 + index * 60
        points = [QPoint(x + round(330 * step / 599), y + round(115.5 * sin(step / 11)))
                  for step in range(600)]
        QTest.mousePress(target, left, pos=points[0])
        for point in points[1:]:
            position = QPointF(point)
            event = QMouseEvent(QEvent.Type.MouseMove, position, target.mapToGlobal(position),
                                Qt.MouseButton.NoButton, left, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(target, event)
            app.processEvents()
        QTest.mouseRelease(target, left, pos=points[-1])
        app.processEvents()
    view.set_tool("select")
    app.processEvents()
    return [item for key, item in view.scene().by_id.items() if key not in existing]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("--strokes", nargs="+", choices=("current", "uncached", "device", "hidden"),
                        default=("current",))
    parser.add_argument("--grid", nargs="+", choices=("on", "off"),
                        default=("on", "off", "off", "on"))
    parser.add_argument("--draw-dense", action="store_true",
                        help="compare six added brush strokes drawn with synthetic mouse input")
    args = parser.parse_args()
    app = QApplication([])
    with TemporaryDirectory() as directory:
        window = MainWindow(Path(directory))
        try:
            window.showMaximized()
            window.raise_()
            window.activateWindow()
            app.processEvents()
            view = window.view
            view.scene().set_document(load_document(args.board))
            view.centerOn(3711, -143)
            if args.draw_dense:
                strokes = draw_dense_strokes(app, view)
                print("New stroke point counts", [len(item.payload()["points"]) for item in strokes],
                      flush=True)
                # Keep the single delayed session write outside of the pan measurement.
                sleep(.85)
                app.processEvents()
            else:
                strokes = [item for item in view.scene().items() if isinstance(item, StrokeItem)]
            original_cache_modes = [item.cacheMode() for item in strokes]
            raster_threshold = StrokeItem.MIN_RASTER_POINTS
            print("Display", window.screen().name(), window.screen().refreshRate(),
                  "Hz; viewport", view.viewport().size(), "; strokes", len(strokes), flush=True)
            for stroke_mode in args.strokes:
                StrokeItem.MIN_RASTER_POINTS = (raster_threshold if stroke_mode in ("current", "hidden")
                                                else float("inf"))
                for item, original in zip(strokes, original_cache_modes):
                    item.setCacheMode(item.CacheMode.DeviceCoordinateCache
                                      if stroke_mode == "device" else original)
                    item.setVisible(stroke_mode != "hidden")
                for grid in args.grid:
                    view.grid_visible = grid == "on"
                    app.processEvents()
                    for sign in (1, -1):
                        measure(app, window, sign, stroke_mode)
        finally:
            window.close()


if __name__ == "__main__":
    main()

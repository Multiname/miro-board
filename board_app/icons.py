"""Small, resolution-independent icons shared by board controls."""
from functools import lru_cache
from pathlib import Path

from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QColor, QCursor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtSvg import QSvgRenderer


ERASER_OUTLINE = 'M4 14.5 13.1 4.6Q15 2.6 17 4.6l4.3 4.3q1.7 1.8 0 3.6L13 21H7.8l-3.6-3.4q-1.6-1.5-.2-3.1Z'
ERASER_SEAM = 'M8.5 9.6 16.7 17.2'

PATHS = {
    'alignment-mixed': '<path d="M4 5h16M4 10h16M4 15h16M4 20h16"/>',
    'undo': '<path d="M4 5v6h6M4 11c3-7 13-7 16 1"/>',
    'redo': '<path d="M20 5v6h-6M20 11C17 4 7 4 4 12"/>',
    'minus': '<path d="M5 12h14"/>',
    'more': '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',
    'bold': '<path d="M7 4h6a4 4 0 0 1 0 8H7zm0 8h7a4 4 0 0 1 0 8H7z"/>',
    'italic': '<path d="M10 4h9M5 20h9M15 4 9 20"/>',
    'underline': '<path d="M6 4v7a6 6 0 0 0 12 0V4M4 21h16"/>',
    'left': '<path d="M4 5h16M4 10h10M4 15h16M4 20h10"/>',
    'center': '<path d="M4 5h16M7 10h10M4 15h16M7 20h10"/>',
    'right': '<path d="M4 5h16M10 10h10M4 15h16M10 20h10"/>',
    'front': '<rect x="4" y="8" width="12" height="12" rx="1"/><path d="M9 4h11v11"/><path d="M10 17V11m-3 3 3-3 3 3"/>',
    'back': '<rect x="4" y="8" width="12" height="12" rx="1"/><path d="M9 4h11v11"/><path d="M10 11v6m-3-3 3 3 3-3"/>',
    'plus': '<path d="M5 12h14M12 5v14"/>',
    'check': '<path d="m5 12 4 4L19 6"/>',
    'select': '<path d="m5 3 14 10-7 1-3 7z"/>',
    'text': '<path d="M4 5V3h16v2M12 3v18M8 21h8"/>',
    'brush': (
        '<g transform="rotate(45 12 12)">'
        '<path d="M7 4v7.5a3.5 3.5 0 0 0 3.5 3.5h3a3.5 3.5 0 0 0 3.5-3.5V4"/>'
        '<path d="m8 14 4 8 4-8"/>'
        '</g>'
    ),
    'highlighter': (
        '<g transform="rotate(45 12 12)">'
        '<path d="M6.5 4v8.5a2 2 0 0 0 2 2h7a2 2 0 0 0 2-2V4"/>'
        '<path d="M8 14.5V18h8v-3.5m-7 3.5v3.5l2 2 4-4V18"/>'
        '</g>'
    ),
    'eraser': f'<path d="{ERASER_OUTLINE}{ERASER_SEAM}M7.8 21H21"/>',
    'image': '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="2"/><path d="m3 18 6-6 4 4 4-6 4 7"/>',
}


@lru_cache(maxsize=2)
def tool_cursor(name):
    if name == 'pencil':
        source = QPixmap(str(Path(__file__).parent / 'assets' / 'pencil.png'))
        pencil = source.scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        # The tip of the supplied PNG is at its lower-left corner.
        return QCursor(pencil, 0, pencil.height() - 1)
    if name == 'eraser':
        paths = (f'<path d="{ERASER_OUTLINE}" fill="#000"/>'
                 f'<path d="{ERASER_SEAM}" stroke="#fff" stroke-width="1.4" '
                 'stroke-linecap="butt"/>')
        return QCursor(_render_icon(paths, '#000000', 32), 9, 24)
    raise ValueError(f'Unknown tool cursor: {name}')


def _render_icon(paths, color, size):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
           'viewBox="0 0 24 24"><g fill="none" stroke="' + color +
           '" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' +
           paths + '</g></svg>')
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    return pixmap


def icon(name, color='#263247'):
    pixmap = _render_icon(PATHS[name], color, 48)
    pixmap.setDevicePixelRatio(2)
    result = QIcon(pixmap)
    disabled = QPixmap(pixmap.size())
    disabled.fill(Qt.GlobalColor.transparent)
    disabled.setDevicePixelRatio(pixmap.devicePixelRatio())
    fade = QPainter(disabled)
    fade.setOpacity(.22)
    fade.drawPixmap(0, 0, pixmap)
    fade.end()
    result.addPixmap(disabled, QIcon.Mode.Disabled)
    return result


def color_icon(color, selected=False):
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor('#d8dce3'), 2))
    painter.setBrush(QColor(color or '#ffffff'))
    painter.drawEllipse(3, 3, 58, 58)
    if selected:
        painter.setPen(QPen(QColor('#ffffff' if QColor(color).lightnessF() < .6 else '#202124'), 4))
        painter.drawLine(21, 33, 29, 41)
        painter.drawLine(29, 41, 45, 24)
    elif color is None:
        painter.setPen(QPen(QColor('#798496'), 3))
        painter.drawLine(19, 32, 45, 32)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)

"""Locally bundled Noto Sans; no system font installation required."""
from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication


def load_fonts():
    app = QApplication.instance()
    if app is None or getattr(app, '_noto_loaded', False):
        return
    for path in sorted((Path(__file__).parent / 'assets' / 'fonts').glob('*.ttf')):
        if QFontDatabase.addApplicationFont(str(path)) < 0:
            raise OSError(f'Не удалось загрузить шрифт {path.name}')
    app.setFont(QFont('Noto Sans', 10))
    app._noto_loaded = True

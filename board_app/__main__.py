"""Launch the Local Board desktop application."""

import sys
from pathlib import Path

from PyQt6.QtCore import QLibraryInfo, QTranslator
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMessageBox

from .window import MainWindow
from .fonts import load_fonts


def make_app():
    app = QApplication.instance() or QApplication(sys.argv)
    load_fonts()
    app.setApplicationName("Local Board")
    app.setOrganizationName("LocalBoard")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "pin.png")))
    if not hasattr(app, "_board_translator"):
        translator = QTranslator(app)
        directory = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load("qtbase_ru", directory):
            app.installTranslator(translator)
            app._board_translator = translator
    return app


def main():
    app = make_app()
    try:
        window = MainWindow()
    except OSError as exc:
        QMessageBox.warning(None, "Не удалось открыть доску", str(exc))
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

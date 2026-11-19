"""Launch the Local Board desktop application."""

import sys

from PyQt6.QtCore import QLibraryInfo, QTranslator
from PyQt6.QtWidgets import QApplication, QMessageBox

from .window import MainWindow


def make_app():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Local Board")
    app.setOrganizationName("LocalBoard")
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

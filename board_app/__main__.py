"""Launch the Local Board desktop application."""

import sys

from PyQt6.QtWidgets import QApplication

from .window import MainWindow


def make_app():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Local Board")
    app.setOrganizationName("LocalBoard")
    return app


def main():
    app = make_app()
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

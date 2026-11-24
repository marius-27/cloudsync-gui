"""Entry point: builds the application and starts the Qt event loop."""

import sys

from PySide6.QtWidgets import QApplication

from cloudsync_gui.presentation.application import configure_application
from cloudsync_gui.presentation.views import MainWindow


def main() -> int:
    """Run the application and return its exit code."""
    app = QApplication(sys.argv)
    configure_application(app)

    window = MainWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

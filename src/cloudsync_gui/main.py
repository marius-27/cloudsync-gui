"""Entry point: builds the application and starts the Qt event loop."""

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from cloudsync_gui.presentation.application import configure_application


def main() -> int:
    """Run the application and return its exit code."""
    app = QApplication(sys.argv)
    configure_application(app)

    # Temporary placeholder; the main window replaces it in the next commit.
    window = QLabel("CloudSync GUI")
    window.setAlignment(Qt.AlignmentFlag.AlignCenter)
    window.resize(480, 320)
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

"""Start Flowboard.   python run_flowboard.py [board.flow]"""
import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from flowboard.main_window import start_windows

RESOURCES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flowboard", "resources")


def app_icon() -> QIcon:
    """The Flowboard icon at every size, so Windows/macOS/Linux pick a sharp one."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256, 512):
        path = os.path.join(RESOURCES, f"icon_{size}.png")
        if os.path.exists(path):
            icon.addFile(path)
    return icon


def main():
    if sys.platform == "win32":
        # Without this, Windows groups the window under python.exe and shows
        # Python's icon on the taskbar instead of Flowboard's.
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Flowboard.Flowboard")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("Flowboard")
    app.setOrganizationName("Flowboard")
    app.setStyle("Fusion")
    app.setWindowIcon(app_icon())
    windows = start_windows(sys.argv[1] if len(sys.argv) > 1 else None)   # noqa: F841 (keep them alive)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

"""Start Flowboard.   python run_flowboard.py [board.flow]"""
import sys

from PySide6.QtWidgets import QApplication

from flowboard.main_window import MainWindow


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Flowboard")
    app.setOrganizationName("Flowboard")
    app.setStyle("Fusion")
    win = MainWindow(sys.argv[1] if len(sys.argv) > 1 else None)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

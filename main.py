import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from jarvis.config import ensure_workspace, load_config
from jarvis.qt_ui import run_app


def main():
    config = load_config()
    try:
        ensure_workspace(config)
    except OSError as exc:
        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(None, "Malahitt Jarvis", f"Не удалось открыть рабочую папку:\\n{exc}")
        return 1
    return run_app(config)


if __name__ == "__main__":
    raise SystemExit(main())

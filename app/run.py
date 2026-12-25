#!/usr/bin/env python3
"""DBCStudio Lite 启动入口。

用法：python3 run.py [可选的 .dbc / .arxml 文件]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PyQt5.QtWidgets import QApplication  # noqa: E402

from main_window import MainWindow  # noqa: E402


def main() -> None:
    app = QApplication(sys.argv)
    app.setApplicationName("DBCStudio Lite")
    win = MainWindow(sys.argv[1] if len(sys.argv) > 1 else None)
    win.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()

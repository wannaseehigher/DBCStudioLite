# -*- coding: utf-8 -*-
"""DBCStudio Lite Windows 无控制台启动入口。"""
import ctypes
import os
import sys
import traceback

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

try:
    from PyQt5.QtWidgets import QApplication
    from main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("DBCStudio Lite")
    start_file = sys.argv[1] if len(sys.argv) > 1 else None
    win = MainWindow(start_file)
    win.show()
    sys.exit(app.exec_())
except Exception:
    detail = traceback.format_exc()
    try:
        with open(os.path.join(BASE, "error.log"), "w", encoding="utf-8") as fp:
            fp.write(detail)
    except Exception:
        pass
    try:
        ctypes.windll.user32.MessageBoxW(
            0, detail[-1500:], "DBCStudio Lite 启动失败", 0x10
        )
    except Exception:
        pass

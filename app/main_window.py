"""DBCStudio Lite 主窗口。"""
from __future__ import annotations

import json
import os
import traceback
from dataclasses import asdict
from typing import List, Optional, Tuple

from PyQt5.QtCore import QByteArray, QMimeData, Qt, QTimer
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QStyle,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from arxml_io import ArxmlExportOptions, SUPPORTED_VERSIONS, load_arxml, save_arxml
from dbc_model import Message, Network, Signal
from dbc_parser import DbcParseError, load_dbc, save_dbc
from excel_io import _fmt_value_table, _parse_value_table, export_excel, import_excel, merge_networks
from ribbon import RibbonBar
from undo import UndoManager
from validate import Issue, validate_network

APP_TITLE = "DBCStudio Lite"
APP_VERSION = "1.0.0"


def _item(text, align=Qt.AlignLeft | Qt.AlignVCenter, data=None) -> QTableWidgetItem:
    it = QTableWidgetItem(str(text))
    it.setTextAlignment(align)
    if data is not None:
        it.setData(Qt.UserRole, data)
    return it


def _int(text: str, default: int = 0) -> int:
    try:
        return int(str(text).strip(), 0)
    except (ValueError, TypeError):
        return default


def _float(text: str, default: float = 0.0) -> float:
    try:
        return float(str(text).strip())
    except (ValueError, TypeError):
        return default


CLIP_MIME = "application/x-dbcstudio-clip"


def _signal_from_dict(data: dict) -> Signal:
    data = dict(data)
    data["value_table"] = {int(k): v for k, v in data.get("value_table", {}).items()}
    return Signal(**data)


def _message_from_dict(data: dict) -> Message:
    data = dict(data)
    data["signals"] = [_signal_from_dict(s) for s in data.get("signals", [])]
    return Message(**data)


class MessageDialog(QDialog):
    def __init__(self, msg: Optional[Message], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑报文" if msg else "新增报文")
        self.msg = msg.clone() if msg else Message(frame_id=0x100, name="NewMessage")
        form = QFormLayout(self)

        self.id_edit = QLineEdit(f"0x{self.msg.can_id:X}")
        self.ext_cb = QCheckBox("扩展帧 (29-bit)")
        self.ext_cb.setChecked(self.msg.is_extended)
        id_row = QHBoxLayout()
        id_row.addWidget(self.id_edit)
        id_row.addWidget(self.ext_cb)
        form.addRow("CAN ID:", id_row)

        self.name_edit = QLineEdit(self.msg.name)
        self.dlc_spin = QSpinBox()
        self.dlc_spin.setRange(0, 64)
        self.dlc_spin.setValue(self.msg.dlc)
        self.tx_edit = QLineEdit(self.msg.transmitter)
        self.comment_edit = QLineEdit(self.msg.comment)
        form.addRow("报文名称:", self.name_edit)
        form.addRow("DLC:", self.dlc_spin)
        form.addRow("发送节点:", self.tx_edit)
        form.addRow("注释:", self.comment_edit)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def result_message(self) -> Message:
        raw_id = _int(self.id_edit.text(), 0)
        limit = 0x1FFFFFFF if self.ext_cb.isChecked() else 0x7FF
        if raw_id < 0 or raw_id > limit:
            raise ValueError(f"CAN ID 超出{'扩展帧' if self.ext_cb.isChecked() else '标准帧'}范围 (0x0~0x{limit:X})")
        if self.ext_cb.isChecked():
            raw_id |= 0x80000000
        self.msg.frame_id = raw_id
        self.msg.name = self.name_edit.text().strip() or "NewMessage"
        self.msg.dlc = self.dlc_spin.value()
        self.msg.transmitter = self.tx_edit.text().strip() or "Vector__XXX"
        self.msg.comment = self.comment_edit.text().strip()
        return self.msg


class SignalDialog(QDialog):
    def __init__(self, sig: Optional[Signal], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("编辑信号" if sig else "新增信号")
        self.sig = sig.clone() if sig else Signal(name="NewSignal", length=8)
        form = QFormLayout(self)

        self.name_edit = QLineEdit(self.sig.name)
        self.start_spin = QSpinBox()
        self.start_spin.setRange(0, 511)
        self.start_spin.setValue(self.sig.start_bit)
        self.length_spin = QSpinBox()
        self.length_spin.setRange(1, 64)
        self.length_spin.setValue(self.sig.length)
        self.order_cb = QComboBox()
        self.order_cb.addItems(["Intel (小端, 1)", "Motorola (大端, 0)"])
        self.order_cb.setCurrentIndex(0 if self.sig.byte_order == 1 else 1)
        self.signed_cb = QCheckBox("有符号 (-)")
        self.signed_cb.setChecked(self.sig.is_signed)
        self.mux_edit = QLineEdit(self.sig.multiplexer)

        self.factor_edit = QLineEdit(str(self.sig.factor))
        self.offset_edit = QLineEdit(str(self.sig.offset))
        self.min_edit = QLineEdit(str(self.sig.minimum))
        self.max_edit = QLineEdit(str(self.sig.maximum))
        self.unit_edit = QLineEdit(self.sig.unit)
        self.rx_edit = QLineEdit(",".join(self.sig.receivers))
        self.val_edit = QLineEdit(_fmt_value_table(self.sig.value_table))
        self.comment_edit = QLineEdit(self.sig.comment)

        form.addRow("信号名称:", self.name_edit)
        form.addRow("起始位:", self.start_spin)
        form.addRow("长度 (bit):", self.length_spin)
        form.addRow("字节序:", self.order_cb)
        form.addRow("符号:", self.signed_cb)
        form.addRow("复用器 (M / m0):", self.mux_edit)
        form.addRow("Factor:", self.factor_edit)
        form.addRow("Offset:", self.offset_edit)
        form.addRow("最小值:", self.min_edit)
        form.addRow("最大值:", self.max_edit)
        form.addRow("单位:", self.unit_edit)
        form.addRow("接收节点 (逗号分隔):", self.rx_edit)
        form.addRow("值表 (0=Off;1=On):", self.val_edit)
        form.addRow("注释:", self.comment_edit)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def result_signal(self) -> Signal:
        s = self.sig
        s.name = self.name_edit.text().strip() or "NewSignal"
        s.start_bit = self.start_spin.value()
        s.length = self.length_spin.value()
        if s.start_bit + s.length > 64:
            raise ValueError(f"信号位范围越界：起始位 {s.start_bit} + 长度 {s.length} > 64")
        s.byte_order = 1 if self.order_cb.currentIndex() == 0 else 0
        s.is_signed = self.signed_cb.isChecked()
        s.multiplexer = self.mux_edit.text().strip()
        s.factor = _float(self.factor_edit.text(), 1.0)
        s.offset = _float(self.offset_edit.text(), 0.0)
        s.minimum = _float(self.min_edit.text(), 0.0)
        s.maximum = _float(self.max_edit.text(), 0.0)
        s.unit = self.unit_edit.text().strip()
        recv = [r.strip() for r in self.rx_edit.text().replace(";", ",").split(",") if r.strip()]
        s.receivers = recv or ["Vector__XXX"]
        s.value_table = _parse_value_table(self.val_edit.text())
        s.comment = self.comment_edit.text().strip()
        return s


class ArxmlExportDialog(QDialog):
    def __init__(self, net: Network, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("导出 ARXML")
        self.net = net
        form = QFormLayout(self)

        self.network_edit = QLineEdit("CANNetwork")
        self.package_edit = QLineEdit("Communication")
        self.version_cb = QComboBox()
        self.version_cb.addItems(SUPPORTED_VERSIONS)
        self.version_cb.setCurrentText("4.2.2")
        self.path_edit = QLineEdit()
        browse = QPushButton("浏览...")
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit)
        path_row.addWidget(browse)

        form.addRow("Network Name:", self.network_edit)
        form.addRow("Package Name:", self.package_edit)
        form.addRow("AUTOSAR 版本:", self.version_cb)
        form.addRow("输出文件:", path_row)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        form.addRow(btns)

    def _browse(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存 ARXML", "output.arxml", "ARXML (*.arxml *.xml)")
        if path:
            self.path_edit.setText(path)

    def options_and_path(self):
        return (
            ArxmlExportOptions(
                network_name=self.network_edit.text().strip() or "CANNetwork",
                package_name=self.package_edit.text().strip() or "Communication",
                version=self.version_cb.currentText(),
            ),
            self.path_edit.text().strip(),
        )


class ValidationDialog(QDialog):
    def __init__(self, issues: List[Issue], parent=None) -> None:
        super().__init__(parent)
        errors = sum(1 for i in issues if i.level == "error")
        self.setWindowTitle("矩阵一致性校验")
        self.resize(880, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"共发现 {len(issues)} 项问题：错误 {errors} / 警告 {len(issues) - errors}"))
        table = QTableWidget(len(issues), 4)
        table.setHorizontalHeaderLabels(["级别", "报文 ID", "信号", "说明"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.horizontalHeader().setStretchLastSection(True)
        for row, issue in enumerate(issues):
            label = "错误" if issue.level == "error" else "警告"
            frame = f"0x{issue.frame_id:X}" if issue.frame_id is not None else "-"
            for col, text in enumerate([label, frame, issue.signal_name or "-", issue.message]):
                table.setItem(row, col, _item(text))
        table.setColumnWidth(0, 56)
        table.setColumnWidth(1, 84)
        table.setColumnWidth(2, 130)
        lay.addWidget(table, 1)
        btns = QDialogButtonBox(QDialogButtonBox.Close)
        btns.rejected.connect(self.reject)
        btns.accepted.connect(self.accept)
        lay.addWidget(btns)


class MainWindow(QMainWindow):
    MSG_HEADERS = ["ID", "报文名称", "DLC", "发送节点", "信号数", "注释"]
    SIG_HEADERS = [
        "信号名称", "起始位", "长度", "字节序", "符号", "系数", "偏移",
        "最小值", "最大值", "单位", "接收节点", "复用", "值表", "注释",
    ]

    def __init__(self, path: Optional[str] = None) -> None:
        super().__init__()
        self.net = Network(version="DBCStudio Lite")
        self.current_path: Optional[str] = None
        self._dirty = False
        self.undo = UndoManager()
        self.undo.reset(self.net)

        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION}")
        self.resize(1280, 760)
        self._build_ui()
        self._bind_ribbon()
        self._refresh_buttons()
        if path:
            QTimer.singleShot(0, lambda: self._open_file(path))

    # ------------------------------------------------------------------ UI -- #

    def _build_ui(self) -> None:
        self.ribbon = RibbonBar(self)
        self.setMenuWidget(self.ribbon)

        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        search_row.addWidget(QLabel("筛选报文 (ID / 名称 / 节点):"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("输入关键字实时过滤...")
        self.search_edit.textChanged.connect(self._fill_messages)
        search_row.addWidget(self.search_edit, 1)
        root.addLayout(search_row)

        splitter = QSplitter(Qt.Horizontal, central)
        self.msg_table = self._make_table(self.MSG_HEADERS)
        self.sig_table = self._make_table(self.SIG_HEADERS)
        for col, width in enumerate([112, 140, 40, 72, 52]):
            self.msg_table.setColumnWidth(col, width)
        for col, width in enumerate([130, 55, 48, 68, 42, 55, 55, 55, 62, 52, 120, 45, 90]):
            self.sig_table.setColumnWidth(col, width)
        splitter.addWidget(self.msg_table)
        splitter.addWidget(self.sig_table)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([600, 680])
        root.addWidget(splitter, 1)

        self.log_edit = QPlainTextEdit()
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumHeight(72)
        self.log_edit.setPlaceholderText("操作日志")
        root.addWidget(self.log_edit)

        self.setCentralWidget(central)
        self.status = self.statusBar()

        self.msg_table.itemSelectionChanged.connect(self._fill_signals)
        self.msg_table.cellDoubleClicked.connect(lambda r, c: self._edit_message())
        self.sig_table.cellDoubleClicked.connect(lambda r, c: self._edit_signal())

        self._fill_messages()

    def _make_table(self, headers: List[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setSelectionMode(QTableWidget.ExtendedSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        return table

    def _bind_ribbon(self) -> None:
        st = QStyle

        # 文件
        tab = self.ribbon.add_tab("文件")
        g = tab.add_group("文件操作")
        self._reg(g.add_action("new", "新建", self._new_file, "新建空白 DBC",
                               st.SP_FileIcon), "new")
        self._reg(g.add_action("open_dbc", "打开 DBC", self._open_dbc, "打开 .dbc 文件",
                               st.SP_DialogOpenButton), "open_dbc")
        self._reg(g.add_action("open_arxml", "打开 ARXML", self._open_arxml,
                               "读取 AUTOSAR ARXML 并转换为 DBC 模型",
                               st.SP_FileDialogDetailedView), "open_arxml")
        self._reg(g.add_action("save", "保存 DBC", self._save_dbc, "保存当前 .dbc",
                               st.SP_DialogSaveButton), "save")
        self._reg(g.add_action("save_as", "另存为", self._save_dbc_as, "另存 DBC 文件"), "save_as")
        self._reg(g.add_action("exit", "退出", self.close, "退出程序", st.SP_DialogCloseButton), "exit")

        # 开始
        tab = self.ribbon.add_tab("开始")
        g = tab.add_group("撤销重做")
        self._reg(g.add_action("undo", "撤销", self._undo, "Ctrl+Z", st.SP_ArrowBack), "undo")
        self._reg(g.add_action("redo", "重做", self._redo, "Ctrl+Y", st.SP_ArrowForward), "redo")
        g = tab.add_group("报文与信号")
        self._reg(g.add_action("add_msg", "新增报文", self._add_message, "新增 CAN 报文",
                               st.SP_FileDialogNewFolder), "add_msg")
        self._reg(g.add_action("edit_msg", "编辑报文", self._edit_message, "双击也可编辑"), "edit_msg")
        self._reg(g.add_action("del_msg", "删除报文", self._delete_message, "删除选中报文（支持多选）",
                               st.SP_TrashIcon), "del_msg")
        self._reg(g.add_action("add_sig", "新增信号", self._add_signal, "向当前报文添加信号",
                               st.SP_ArrowDown), "add_sig")
        self._reg(g.add_action("edit_sig", "编辑信号", self._edit_signal, "双击也可编辑"), "edit_sig")
        self._reg(g.add_action("del_sig", "删除信号", self._delete_signal, "删除选中信号",
                               st.SP_DialogDiscardButton), "del_sig")
        g = tab.add_group("复制与重组")
        self._reg(g.add_action("copy", "复制", self._copy_selection, "复制选中报文/信号 (Ctrl+C)"), "copy")
        self._reg(g.add_action("paste", "粘贴", self._paste_selection, "粘贴为副本 (Ctrl+V)"), "paste")
        self._reg(g.add_action("merge_dbc", "合并 DBC", self._merge_dbc,
                               "选择一个或多个 DBC 合并到当前网络"), "merge_dbc")
        self._reg(g.add_action("nodes", "节点管理", self._manage_nodes, "增删改网络节点"), "nodes")

        # 导入导出
        tab = self.ribbon.add_tab("导入导出")
        g = tab.add_group("Excel")
        self._reg(g.add_action("excel_import_merge", "Excel 导入(合并)", self._excel_import_merge,
                               "从 Excel 表格导入并合并到当前 DBC",
                               st.SP_DialogOpenButton), "excel_import_merge")
        self._reg(g.add_action("excel_import_replace", "Excel 导入(替换)", self._excel_import_replace,
                               "从 Excel 表格重建整个 DBC"), "excel_import_replace")
        self._reg(g.add_action("excel_export", "导出 Excel", self._excel_export,
                               "将当前网络导出为 Messages/Signals 两张表",
                               st.SP_DialogSaveButton), "excel_export")
        g = tab.add_group("ARXML")
        self._reg(g.add_action("export_arxml", "导出 ARXML", self._export_arxml,
                               "配置 Network/Package/版本并导出 AUTOSAR ARXML",
                               st.SP_DialogSaveButton), "export_arxml")

        # 视图 / 帮助
        tab = self.ribbon.add_tab("视图与帮助")
        g = tab.add_group("视图")
        self._reg(g.add_action("refresh", "刷新", self._fill_messages, "刷新列表",
                               st.SP_BrowserReload), "refresh")
        self._reg(g.add_action("clear_log", "清空日志", lambda: self.log_edit.clear(), "清空输出日志"), "clear_log")
        g = tab.add_group("质量检查")
        self._reg(g.add_action("validate", "校验矩阵", self._validate_matrix,
                               "检查位重叠、位越界、重复 ID/名称与悬空节点",
                               st.SP_DialogApplyButton), "validate")
        g = tab.add_group("帮助")
        self._reg(g.add_action("about", "关于", self._about, "版本与功能说明",
                               st.SP_MessageBoxInformation), "about")

        # 快捷键
        self._bind_shortcut("Ctrl+Z", self._undo)
        self._bind_shortcut("Ctrl+Y", self._redo)
        self._bind_shortcut("Ctrl+Shift+Z", self._redo)
        self._bind_shortcut("Ctrl+S", self._save_dbc)
        self._bind_shortcut("Ctrl+C", self._copy_selection)
        self._bind_shortcut("Ctrl+V", self._paste_selection)
        self._bind_shortcut("Delete", self._delete_selection)

    def _reg(self, button, key: str):
        return self.ribbon.register(key, button)

    def _bind_shortcut(self, seq: str, callback) -> None:
        from PyQt5.QtWidgets import QShortcut
        QShortcut(QKeySequence(seq), self, activated=callback)

    # -------------------------------------------------------------- 状态同步 -- #

    def _log(self, text: str) -> None:
        self.log_edit.appendPlainText(text)
        self.status.showMessage(text, 6000)

    def _error(self, title: str, exc: Exception) -> None:
        self._log(f"[错误] {title}: {exc}")
        QMessageBox.warning(self, title, str(exc))

    def _update_title(self) -> None:
        name = os.path.basename(self.current_path) if self.current_path else "未命名"
        mark = " *" if self._dirty else ""
        self.setWindowTitle(f"{APP_TITLE} v{APP_VERSION} - {name}{mark}")

    def _refresh_buttons(self) -> None:
        self.ribbon.set_enabled("undo", self.undo.can_undo)
        self.ribbon.set_enabled("redo", self.undo.can_redo)
        self.ribbon.set_enabled("save", True)
        self.ribbon.set_enabled("refresh", True)
        has_msg = self._selected_message() is not None
        has_sig = self._selected_signal() is not None
        self.ribbon.set_enabled("edit_msg", has_msg)
        self.ribbon.set_enabled("del_msg", has_msg)
        self.ribbon.set_enabled("add_sig", has_msg)
        self.ribbon.set_enabled("edit_sig", has_sig)
        self.ribbon.set_enabled("del_sig", has_sig)

    def _commit(self, net: Network, label: str) -> None:
        net.rebuild_index()
        self.net = net
        self.undo.push(self.net, label)
        self._dirty = True
        self._update_title()
        self._fill_messages()
        self._refresh_buttons()

    def _fill_messages(self) -> None:
        keyword = self.search_edit.text().strip().lower()
        prev = self._selected_message_id()
        shown = []
        for msg in self.net.messages:
            hay = f"{msg.can_id:x} {msg.name} {msg.transmitter} {msg.comment}"
            if keyword:
                hay += " " + " ".join(sig.name for sig in msg.signals)
                if keyword not in hay.lower():
                    continue
            shown.append(msg)
        self.msg_table.blockSignals(True)
        self.msg_table.setUpdatesEnabled(False)
        try:
            self.msg_table.setRowCount(len(shown))
            for row, msg in enumerate(shown):
                values = [
                    ("0x%08X" % msg.frame_id) if msg.is_extended else ("0x%03X" % msg.can_id),
                    msg.name, msg.dlc, msg.transmitter, len(msg.signals), msg.comment,
                ]
                for col, val in enumerate(values):
                    align = Qt.AlignRight | Qt.AlignVCenter if col in (0, 2, 4) else Qt.AlignLeft | Qt.AlignVCenter
                    self.msg_table.setItem(row, col, _item(val, align, msg.frame_id if col == 0 else None))
        finally:
            self.msg_table.setUpdatesEnabled(True)
            self.msg_table.blockSignals(False)
        if prev is not None:
            for row, msg in enumerate(shown):
                if msg.frame_id == prev:
                    self.msg_table.selectRow(row)
                    break
        self._fill_signals()
        self._update_status()

    def _fill_signals(self) -> None:
        msg = self._selected_message()
        sigs = msg.signals if msg is not None else []
        self.sig_table.blockSignals(True)
        self.sig_table.setUpdatesEnabled(False)
        try:
            self.sig_table.setRowCount(len(sigs))
            for row, sig in enumerate(sigs):
                order = "Intel" if sig.byte_order == 1 else "Motorola"
                typ = "-" if sig.is_signed else "+"
                values = [
                    sig.name, sig.start_bit, sig.length, order, typ, sig.factor,
                    sig.offset, sig.minimum, sig.maximum, sig.unit,
                    ",".join(sig.receivers), sig.multiplexer,
                    _fmt_value_table(sig.value_table), sig.comment,
                ]
                for col, val in enumerate(values):
                    align = Qt.AlignRight | Qt.AlignVCenter if col in (1, 2, 5, 6, 7, 8) else Qt.AlignLeft | Qt.AlignVCenter
                    self.sig_table.setItem(row, col, _item(val, align, sig.name if col == 0 else None))
        finally:
            self.sig_table.setUpdatesEnabled(True)
            self.sig_table.blockSignals(False)
        self._refresh_buttons()

    def _update_status(self) -> None:
        m, s, n = self.net.stats()
        self.status.showMessage(f"报文 {m} | 信号 {s} | 节点 {n} | {self.undo.undo_label()}")

    def _selected_message_id(self) -> Optional[int]:
        rows = self.msg_table.selectionModel().selectedRows()
        if not rows:
            return None
        item = self.msg_table.item(rows[0].row(), 0)
        return item.data(Qt.UserRole) if item is not None else None

    def _selected_message(self) -> Optional[Message]:
        frame_id = self._selected_message_id()
        return self.net.find_message(frame_id) if frame_id is not None else None

    def _selected_signal(self) -> Optional[Signal]:
        msg = self._selected_message()
        rows = self.sig_table.selectionModel().selectedRows()
        if msg is None or not rows:
            return None
        item = self.sig_table.item(rows[0].row(), 0)
        name = item.data(Qt.UserRole) if item is not None else None
        if name is None:
            return None
        return next((s for s in msg.signals if s.name == name), None)

    def _selected_messages(self) -> List[Message]:
        rows = sorted({idx.row() for idx in self.msg_table.selectionModel().selectedRows()})
        result: List[Message] = []
        for row in rows:
            item = self.msg_table.item(row, 0)
            if item is None:
                continue
            msg = self.net.find_message(item.data(Qt.UserRole))
            if msg is not None:
                result.append(msg)
        return result

    def _selected_signals(self) -> List[Signal]:
        msg = self._selected_message()
        if msg is None:
            return []
        rows = sorted({idx.row() for idx in self.sig_table.selectionModel().selectedRows()})
        result: List[Signal] = []
        for row in rows:
            item = self.sig_table.item(row, 0)
            if item is None:
                continue
            name = item.data(Qt.UserRole)
            sig = next((s for s in msg.signals if s.name == name), None)
            if sig is not None:
                result.append(sig)
        return result

    # -------------------------------------------------------------- 文件操作 -- #

    def _new_file(self) -> None:
        self.net = Network(version="DBCStudio Lite")
        self.current_path = None
        self._dirty = False
        self.undo.reset(self.net)
        self._update_title()
        self._fill_messages()
        self._refresh_buttons()
        self._log("已新建空白网络")

    def _open_file(self, path: str) -> None:
        try:
            if path.lower().endswith((".arxml", ".xml")):
                net = load_arxml(path)
            else:
                net = load_dbc(path)
            self.net = net
            self.current_path = path if path.lower().endswith(".dbc") else None
            self._dirty = False
            self.undo.reset(self.net)
            self._update_title()
            self._fill_messages()
            self._refresh_buttons()
            m, s, n = net.stats()
            self._log(f"已打开 {os.path.basename(path)}：{m} 报文 / {s} 信号 / {n} 节点")
        except Exception as exc:
            self._error("打开文件失败", exc)

    def _open_dbc(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "打开 DBC", "", "DBC (*.dbc);;ARXML (*.arxml *.xml);;所有文件 (*)")
        if path:
            self._open_file(path)

    def _open_arxml(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "打开 ARXML", "", "ARXML (*.arxml *.xml);;所有文件 (*)")
        if path:
            self._open_file(path)

    def _save_dbc(self) -> None:
        if not self.current_path:
            self._save_dbc_as()
            return
        try:
            save_dbc(self.net, self.current_path)
            self._dirty = False
            self._update_title()
            self._log(f"已保存 {self.current_path}")
        except OSError as exc:
            self._error("保存失败", exc)

    def _save_dbc_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "另存 DBC", "output.dbc", "DBC (*.dbc)")
        if not path:
            return
        try:
            save_dbc(self.net, path)
            self.current_path = path
            self._dirty = False
            self._update_title()
            self._log(f"已另存为 {path}")
        except OSError as exc:
            self._error("另存失败", exc)

    # -------------------------------------------------------------- 编辑操作 -- #

    def _undo(self) -> None:
        res = self.undo.undo()
        if res is None:
            return
        self.net, label = res
        self._dirty = True
        self._update_title()
        self._fill_messages()
        self._refresh_buttons()
        self._log(f"已撤销：{label}")

    def _redo(self) -> None:
        res = self.undo.redo()
        if res is None:
            return
        self.net, label = res
        self._dirty = True
        self._update_title()
        self._fill_messages()
        self._refresh_buttons()
        self._log(f"已重做：{label}")

    def _add_message(self) -> None:
        next_id = max([m.can_id for m in self.net.messages], default=0xFF) + 1
        dlg = MessageDialog(Message(frame_id=next_id, name=f"NewMessage_{next_id:X}"), self)
        if dlg.exec_() == QDialog.Accepted:
            try:
                msg = dlg.result_message()
            except ValueError as exc:
                self._error("新增报文失败", exc)
                return
            net = self.net.clone()
            if net.find_message(msg.frame_id) is not None:
                self._error("新增报文失败", ValueError(f"ID 0x{msg.can_id:X} 已存在"))
                return
            net.messages.append(msg)
            net.ensure_nodes()
            self._commit(net, f"新增报文 {msg.name}")
            self._log(f"已新增报文 {msg.name} (0x{msg.can_id:X})")

    def _edit_message(self) -> None:
        msg = self._selected_message()
        if msg is None:
            return
        dlg = MessageDialog(msg, self)
        if dlg.exec_() == QDialog.Accepted:
            try:
                updated = dlg.result_message()
            except ValueError as exc:
                self._error("编辑报文失败", exc)
                return
            net = self.net.clone()
            target = net.find_message(msg.frame_id)
            if target is None:
                return
            conflict = net.find_message(updated.frame_id)
            if conflict is not None and conflict is not target:
                self._error("编辑报文失败", ValueError(f"ID 0x{updated.can_id:X} 已被占用"))
                return
            target.frame_id = updated.frame_id
            target.name = updated.name
            target.dlc = updated.dlc
            target.transmitter = updated.transmitter
            target.comment = updated.comment
            net.ensure_nodes()
            self._commit(net, f"编辑报文 {updated.name}")
            self._log(f"已更新报文 {updated.name}")

    def _delete_message(self) -> None:
        selected = self._selected_messages()
        if not selected:
            return
        ids = {m.frame_id for m in selected}
        net = self.net.clone()
        net.messages = [m for m in net.messages if m.frame_id not in ids]
        self._commit(net, f"删除 {len(selected)} 条报文")
        self._log(f"已删除 {len(selected)} 条报文")

    def _add_signal(self) -> None:
        msg = self._selected_message()
        if msg is None:
            self._error("新增信号", ValueError("请先在左侧选中一个报文"))
            return
        dlg = SignalDialog(None, self)
        if dlg.exec_() == QDialog.Accepted:
            try:
                sig = dlg.result_signal()
            except ValueError as exc:
                self._error("新增信号失败", exc)
                return
            net = self.net.clone()
            target = net.find_message(msg.frame_id)
            if target is None:
                return
            if any(s.name == sig.name for s in target.signals):
                self._error("新增信号失败", ValueError(f"信号 {sig.name} 已存在"))
                return
            target.signals.append(sig)
            net.ensure_nodes()
            self._commit(net, f"新增信号 {sig.name}")
            self._log(f"已新增信号 {sig.name}")

    def _edit_signal(self) -> None:
        msg = self._selected_message()
        sig = self._selected_signal()
        if msg is None or sig is None:
            return
        dlg = SignalDialog(sig, self)
        if dlg.exec_() == QDialog.Accepted:
            try:
                updated = dlg.result_signal()
            except ValueError as exc:
                self._error("编辑信号失败", exc)
                return
            net = self.net.clone()
            target_msg = net.find_message(msg.frame_id)
            if target_msg is None:
                return
            target = next((s for s in target_msg.signals if s.name == sig.name), None)
            if target is None:
                return
            if any(s.name == updated.name for s in target_msg.signals if s is not target):
                self._error("编辑信号失败", ValueError(f"信号 {updated.name} 已存在"))
                return
            target_msg.signals[target_msg.signals.index(target)] = updated
            net.ensure_nodes()
            self._commit(net, f"编辑信号 {updated.name}")
            self._log(f"已更新信号 {updated.name}")

    def _delete_signal(self) -> None:
        msg = self._selected_message()
        selected = self._selected_signals()
        if msg is None or not selected:
            return
        names = {s.name for s in selected}
        net = self.net.clone()
        target_msg = net.find_message(msg.frame_id)
        if target_msg is not None:
            target_msg.signals = [s for s in target_msg.signals if s.name not in names]
        self._commit(net, f"删除 {len(selected)} 个信号")
        self._log(f"已删除 {len(selected)} 个信号")

    def _delete_selection(self) -> None:
        if self.sig_table.hasFocus() and self._selected_signals():
            self._delete_signal()
        elif self._selected_messages():
            self._delete_message()

    # ---------------------------------------------------- 复制/粘贴/重组 -- #

    def _copy_selection(self) -> None:
        msg = self._selected_message()
        sig = self._selected_signal()
        mime = QMimeData()
        if self.sig_table.hasFocus() and msg is not None and sig is not None:
            payload = {"kind": "signal", "a": msg.frame_id, "b": asdict(sig)}
            mime.setText("\t".join(str(x) for x in [
                msg.name, sig.name, sig.start_bit, sig.length, sig.byte_order,
                sig.factor, sig.offset, sig.unit, _fmt_value_table(sig.value_table),
            ]))
            self._log("已复制信号")
        elif msg is not None:
            payload = {"kind": "message", "a": asdict(msg), "b": None}
            mime.setText("\t".join(str(x) for x in [
                f"0x{msg.frame_id:X}", msg.name, msg.dlc, msg.transmitter, msg.comment,
            ]))
            self._log("已复制报文")
        else:
            self._log("没有选中可复制的内容")
            return
        mime.setData(CLIP_MIME, QByteArray(json.dumps(payload, ensure_ascii=False).encode("utf-8")))
        QApplication.clipboard().setMimeData(mime)

    @staticmethod
    def _read_clipboard():
        mime = QApplication.clipboard().mimeData()
        if mime is None or not mime.hasFormat(CLIP_MIME):
            return None
        try:
            payload = json.loads(bytes(mime.data(CLIP_MIME)).decode("utf-8"))
            if payload["kind"] == "message":
                return ("message", _message_from_dict(payload["a"]), None)
            if payload["kind"] == "signal":
                return ("signal", int(payload["a"]), _signal_from_dict(payload["b"]))
        except (ValueError, KeyError, TypeError):
            return None
        return None

    def _paste_selection(self) -> None:
        clip = self._read_clipboard()
        if not clip:
            self._log("剪贴板中没有可粘贴的 DBCStudio 内容")
            return
        net = self.net.clone()
        if clip[0] == "message":
            msg: Message = clip[1].clone()
            extended = msg.is_extended
            used = {m.can_id for m in net.messages}
            new_id = max(used, default=0xFF) + 1
            while new_id in used:
                new_id += 1
            if new_id > 0x1FFFFFFF:
                self._error("粘贴报文", ValueError("没有可用的 CAN ID"))
                return
            msg.frame_id = new_id | (0x80000000 if extended else 0)
            names = {m.name for m in net.messages}
            base = msg.name
            i = 1
            while msg.name in names:
                msg.name = f"{base}_Copy{i}"
                i += 1
            net.messages.append(msg)
            net.ensure_nodes()
            self._commit(net, f"粘贴报文 {msg.name}")
            self._log(f"已粘贴报文 {msg.name} (0x{msg.can_id:X})")
        else:
            src_id, sig = clip[1], clip[2].clone()
            msg = net.find_message(src_id) or self._selected_message()
            if msg is None:
                self._error("粘贴信号", ValueError("请先选中要粘贴到的报文"))
                return
            names = {s.name for s in msg.signals}
            base = sig.name
            i = 1
            while sig.name in names:
                sig.name = f"{base}_Copy{i}"
                i += 1
            msg.signals.append(sig)
            net.ensure_nodes()
            self._commit(net, f"粘贴信号 {sig.name}")
            self._log(f"已粘贴信号 {sig.name} 到 {msg.name}")

    def _merge_dbc(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要合并的 DBC", "", "DBC (*.dbc);;ARXML (*.arxml *.xml)")
        if not paths:
            return
        try:
            net = self.net.clone()
            for p in paths:
                other = load_arxml(p) if p.lower().endswith((".arxml", ".xml")) else load_dbc(p)
                net = merge_networks(net, other)
            self._commit(net, f"合并 {len(paths)} 个文件")
            self._log(f"已合并 {len(paths)} 个文件，当前 {net.stats()[0]} 报文 / {net.stats()[1]} 信号")
        except Exception as exc:
            self._error("合并失败", exc)

    def _manage_nodes(self) -> None:
        items = list(self.net.nodes)
        text, ok = QInputDialog.getText(
            self, "节点管理", "输入节点名列表（逗号分隔），将保留现有节点并添加新节点：",
            text=", ".join(items),
        )
        if not ok:
            return
        net = self.net.clone()
        net.nodes = [n.strip() for n in text.replace(";", ",").split(",") if n.strip()]
        net.ensure_nodes()
        self._commit(net, "更新节点列表")
        self._log(f"节点列表已更新，共 {len(net.nodes)} 个节点")

    # ------------------------------------------------------ Excel / ARXML -- #

    def _excel_import(self, replace: bool) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入 Excel", "", "Excel (*.xlsx *.xlsm)")
        if not path:
            return
        try:
            net = import_excel(path, None if replace else self.net)
            self._commit(net, "Excel 导入(替换)" if replace else "Excel 导入(合并)")
            self._log(f"已从 {os.path.basename(path)} 导入：{net.stats()[0]} 报文 / {net.stats()[1]} 信号")
        except Exception as exc:
            self._error("Excel 导入失败", exc)

    def _excel_import_merge(self) -> None:
        self._excel_import(False)

    def _excel_import_replace(self) -> None:
        self._excel_import(True)

    def _excel_export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "导出 Excel", "matrix.xlsx", "Excel (*.xlsx)")
        if not path:
            return
        try:
            export_excel(self.net, path)
            self._log(f"已导出 Excel：{path}")
        except Exception as exc:
            self._error("Excel 导出失败", exc)

    def _export_arxml(self) -> None:
        try:
            dlg = ArxmlExportDialog(self.net, self)
            if dlg.exec_() != QDialog.Accepted:
                return
            options, path = dlg.options_and_path()
            if not path:
                self._error("导出 ARXML", ValueError("请指定输出文件路径"))
                return
            save_arxml(self.net, path, options)
            self._log(f"已导出 ARXML (AUTOSAR {options.version})：{path}")
        except Exception as exc:
            self._error("ARXML 导出失败", exc)

    def _validate_matrix(self) -> None:
        issues = validate_network(self.net)
        if not issues:
            QMessageBox.information(self, "矩阵一致性校验", "未发现一致性问题。")
            self._log("矩阵校验通过，未发现问题")
            return
        errors = sum(1 for i in issues if i.level == "error")
        ValidationDialog(issues, self).exec_()
        self._log(f"矩阵校验发现 {len(issues)} 项问题（错误 {errors} / 警告 {len(issues) - errors}）")

    def _about(self) -> None:
        QMessageBox.information(
            self, f"关于 {APP_TITLE}",
            f"{APP_TITLE} v{APP_VERSION}\n\n"
            "仿 DBCStudio 的开源桌面版 DBC 维护工具，支持：\n"
            "• DBC 报文/信号编辑、节点管理、撤销与重做\n"
            "• 报文/信号复制粘贴、多 DBC 合并重组\n"
            "• Excel 导入（合并/替换）与导出\n"
            "• DBC ↔ AUTOSAR Classic ARXML 双向互转\n\n"
            "本版本为离线单机版，不含联网自动更新与商业授权校验。",
        )

    def closeEvent(self, event) -> None:
        if self._dirty:
            reply = QMessageBox.question(
                self, "未保存的更改", "当前网络有未保存的更改，是否先保存？",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            )
            if reply == QMessageBox.Cancel:
                event.ignore()
                return
            if reply == QMessageBox.Save:
                self._save_dbc()
                if self._dirty:
                    # 另存为被取消或保存失败时，给出明确选择，避免窗口无法关闭
                    discard = QMessageBox.question(
                        self, "未保存的更改", "保存未完成，是否放弃更改并退出？",
                        QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel,
                    )
                    if discard != QMessageBox.Discard:
                        event.ignore()
                        return
        event.accept()

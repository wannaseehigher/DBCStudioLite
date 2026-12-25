"""Excel 导入/导出与 DBC 文件重组。

Excel 工作簿含两个工作表：Messages（报文）、Signals（信号）。
导入时可以选择「替换当前网络」或「合并到当前网络」，用于 DBC 的合并与重组。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional

from openpyxl import Workbook, load_workbook

from dbc_model import AttributeDef, Message, Network, Signal
from io_utils import atomic_file

MSG_HEADERS = ["ID", "Name", "DLC", "Transmitter", "Comment"]
SIG_HEADERS = [
    "Message ID", "Message Name", "Signal Name", "Start Bit", "Length",
    "Byte Order (0=Motorola,1=Intel)", "Signed", "Factor", "Offset",
    "Min", "Max", "Unit", "Receivers", "Multiplexer", "Comment", "Value Table",
]

# 兼容常见英文/中文表头别名
MSG_ALIASES = {
    "id": "id", "报文id": "id", "id(hex)": "id", "frame id": "id", "can id": "id",
    "name": "name", "报文名": "name", "message name": "name",
    "dlc": "dlc", "长度": "dlc",
    "transmitter": "transmitter", "发送节点": "transmitter", "sender": "transmitter",
    "comment": "comment", "注释": "comment", "description": "comment",
}
SIG_ALIASES = {
    "message id": "msg_id", "报文id": "msg_id", "id": "msg_id",
    "message name": "msg_name", "报文名": "msg_name",
    "signal name": "name", "信号名": "name", "name": "name",
    "start bit": "start_bit", "起始位": "start_bit", "startbit": "start_bit",
    "length": "length", "长度": "length", "bit length": "length",
    "byte order (0=motorola,1=intel)": "byte_order",
    "byte order": "byte_order", "字节序": "byte_order",
    "signed": "signed", "有符号": "signed",
    "factor": "factor", "系数": "factor",
    "offset": "offset", "偏移": "offset",
    "min": "minimum", "minimum": "minimum", "最小值": "minimum",
    "max": "maximum", "maximum": "maximum", "最大值": "maximum",
    "unit": "unit", "单位": "unit",
    "receivers": "receivers", "接收节点": "receivers", "receiver": "receivers",
    "multiplexer": "multiplexer", "复用": "multiplexer", "mux": "multiplexer",
    "comment": "comment", "注释": "comment",
    "value table": "value_table", "值表": "value_table", "val": "value_table",
}


def _parse_id(raw) -> int:
    if isinstance(raw, (int, float)):
        return int(raw)
    text = str(raw).strip()
    if not text:
        return 0
    if text.lower().startswith("0x"):
        return int(text, 16)
    # 纯十六进制但含 A-F 字符的按十六进制处理
    if re.fullmatch(r"[0-9A-Fa-f]+", text) and any(c in "abcdefABCDEF" for c in text):
        return int(text, 16)
    return int(text, 0)


def _fmt_id(frame_id: int) -> str:
    return f"0x{frame_id:08X}" if frame_id & 0x80000000 else f"0x{frame_id:03X}"


def _parse_value_table(raw) -> Dict[int, str]:
    if not raw:
        return {}
    table: Dict[int, str] = {}
    for item in re.split(r"[;,]", str(raw)):
        if "=" in item:
            k, v = item.split("=", 1)
            key = k.strip()
            try:
                num = int(key, 10)
            except ValueError:
                try:
                    num = int(key, 0)  # 兼容 0x10 等十六进制写法
                except ValueError:
                    continue
            table[num] = v.strip()
    return table


def _fmt_value_table(table: Dict[int, str]) -> str:
    return ";".join(f"{k}={v}" for k, v in sorted(table.items()))


def _num_or(value, default):
    """避免 0 被当作假值替换成默认值。"""
    return default if value is None or str(value).strip() == "" else value


def _header_map(ws, aliases: Dict[str, str]) -> Dict[int, str]:
    mapping: Dict[int, str] = {}
    for idx, cell in enumerate(ws[1], 1):
        key = str(cell.value or "").strip().lower()
        if key in aliases:
            mapping[idx] = aliases[key]
    return mapping


def export_excel(net: Network, path: str) -> None:
    wb = Workbook()
    ws_msg = wb.active
    ws_msg.title = "Messages"
    ws_msg.append(MSG_HEADERS)
    for msg in net.messages:
        ws_msg.append([_fmt_id(msg.frame_id), msg.name, msg.dlc, msg.transmitter, msg.comment])

    ws_sig = wb.create_sheet("Signals")
    ws_sig.append(SIG_HEADERS)
    for msg in net.messages:
        for sig in msg.signals:
            ws_sig.append([
                _fmt_id(msg.frame_id), msg.name, sig.name, sig.start_bit, sig.length,
                sig.byte_order, "1" if sig.is_signed else "0", sig.factor, sig.offset,
                sig.minimum, sig.maximum, sig.unit, ",".join(sig.receivers),
                sig.multiplexer, sig.comment, _fmt_value_table(sig.value_table),
            ])
    for ws in (ws_msg, ws_sig):
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col) + 2
            ws.column_dimensions[col[0].column_letter].width = min(max(width, 10), 48)
    with atomic_file(path, "wb") as fp:
        wb.save(fp)


def import_excel(path: str, base: Optional[Network] = None) -> Network:
    """从 Excel 导入；base 非空时在其副本上合并（用于重组 DBC）。"""
    net = base.clone() if base is not None else Network(version="From Excel")
    wb = load_workbook(path, data_only=True)
    if "Messages" not in wb.sheetnames or "Signals" not in wb.sheetnames:
        raise ValueError("Excel 需要包含 Messages 与 Signals 两个工作表")

    msg_map = _header_map(wb["Messages"], MSG_ALIASES)
    for row in wb["Messages"].iter_rows(min_row=2, values_only=True):
        data = {field: row[idx - 1] for idx, field in msg_map.items() if idx <= len(row)}
        if not data.get("id"):
            continue
        frame_id = _parse_id(data["id"])
        name = str(data.get("name") or f"Msg_{frame_id:X}").strip()
        existing = net.find_message(frame_id)
        if existing is None:
            existing = Message(
                frame_id=frame_id, name=name,
                dlc=int(float(_num_or(data.get("dlc"), 8))),
                transmitter=str(data.get("transmitter") or "Vector__XXX").strip(),
                comment=str(data.get("comment") or ""),
            )
            net.messages.append(existing)
        else:
            if str(data.get("name") or "").strip():
                existing.name = name
            if data.get("dlc") is not None:
                existing.dlc = int(float(_num_or(data["dlc"], existing.dlc)))
            if data.get("transmitter"):
                existing.transmitter = str(data["transmitter"]).strip()
            if data.get("comment"):
                existing.comment = str(data["comment"])

    sig_map = _header_map(wb["Signals"], SIG_ALIASES)
    for row in wb["Signals"].iter_rows(min_row=2, values_only=True):
        data = {field: row[idx - 1] for idx, field in sig_map.items() if idx <= len(row)}
        if not data.get("name"):
            continue
        if data.get("msg_id"):
            frame_id = _parse_id(data["msg_id"])
        else:
            msg_name = str(data.get("msg_name") or "").strip()
            found = next((m for m in net.messages if m.name == msg_name), None)
            if found is None:
                raise ValueError(f"信号 {data['name']} 所属报文 {msg_name} 不存在")
            frame_id = found.frame_id
        msg = net.find_message(frame_id)
        if msg is None:
            msg = Message(frame_id=frame_id, name=str(data.get("msg_name") or f"Msg_{frame_id:X}"))
            net.messages.append(msg)
        sig_name = str(data["name"]).strip()
        sig = next((s for s in msg.signals if s.name == sig_name), None)
        if sig is None:
            sig = Signal(name=sig_name)
            msg.signals.append(sig)
        sig.start_bit = int(float(_num_or(data.get("start_bit"), 0)))
        sig.length = int(float(_num_or(data.get("length"), 1)))
        sig.byte_order = int(float(_num_or(data.get("byte_order"), 1)))
        signed_raw = str(_num_or(data.get("signed"), "0")).strip().lower()
        sig.is_signed = signed_raw in ("1", "true", "yes", "-", "是")
        sig.factor = float(_num_or(data.get("factor"), 1))
        sig.offset = float(_num_or(data.get("offset"), 0))
        sig.minimum = float(_num_or(data.get("minimum"), 0))
        sig.maximum = float(_num_or(data.get("maximum"), 0))
        sig.unit = str(data.get("unit") or "").strip()
        recv = str(data.get("receivers") or "").strip()
        sig.receivers = [r.strip() for r in recv.replace(";", ",").split(",") if r.strip()] or ["Vector__XXX"]
        sig.multiplexer = str(data.get("multiplexer") or "").strip()
        sig.comment = str(data.get("comment") or "").strip()
        sig.value_table = _parse_value_table(data.get("value_table"))

    net.ensure_nodes()
    net.rebuild_index()
    return net


def merge_networks(target: Network, other: Network, overwrite: bool = True) -> Network:
    """合并两份 DBC 网络：按 frame_id 匹配报文，按信号名匹配信号。"""
    result = target.clone()
    for msg in other.messages:
        existing = result.find_message(msg.frame_id)
        if existing is None:
            result.messages.append(msg.clone())
            continue
        if overwrite:
            existing.dlc = msg.dlc
            if msg.transmitter != "Vector__XXX":
                existing.transmitter = msg.transmitter
            if msg.comment:
                existing.comment = msg.comment
            existing.attributes.update(msg.attributes)
        for tx in msg.senders:
            if tx not in existing.senders:
                existing.senders.append(tx)
        for sig in msg.signals:
            old = next((s for s in existing.signals if s.name == sig.name), None)
            if old is None:
                existing.signals.append(sig.clone())
            elif overwrite:
                old.start_bit = sig.start_bit
                old.length = sig.length
                old.byte_order = sig.byte_order
                old.is_signed = sig.is_signed
                old.factor = sig.factor
                old.offset = sig.offset
                old.minimum = sig.minimum
                old.maximum = sig.maximum
                old.unit = sig.unit
                old.receivers = list(sig.receivers)
                old.multiplexer = sig.multiplexer
                old.comment = sig.comment
                old.value_table = dict(sig.value_table)
                old.attributes.update(sig.attributes)
    for node in other.nodes:
        if node not in result.nodes:
            result.nodes.append(node)
    known_defs = {(a.object_type, a.name) for a in result.attribute_defs}
    for adef in other.attribute_defs:
        key = (adef.object_type, adef.name)
        if key not in known_defs:
            result.attribute_defs.append(AttributeDef(
                name=adef.name, object_type=adef.object_type, attr_type=adef.attr_type,
                min_val=adef.min_val, max_val=adef.max_val, values=list(adef.values),
                default=adef.default,
            ))
            known_defs.add(key)
    result.attribute_defaults.update(other.attribute_defaults)
    result.attributes.update(other.attributes)
    result.node_comments.update(other.node_comments)
    result.value_tables.update(other.value_tables)
    if not result.version and other.version:
        result.version = other.version
    result.ensure_nodes()
    result.rebuild_index()
    return result

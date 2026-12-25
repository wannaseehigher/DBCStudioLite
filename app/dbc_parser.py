"""DBC 文件解析与序列化。

支持标准 CAN DBC 的常用语法：VERSION / NS_ / BS_ / BU_ / BO_ / SG_ /
BO_TX_BU_ / CM_ / BA_DEF_ / BA_DEF_DEF_ / BA_ / VAL_ / VAL_TABLE_。
解析失败时抛出 DbcParseError，附带行号信息。
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from dbc_model import AttributeDef, Message, Network, Signal


class DbcParseError(Exception):
    pass


_SG_RE = re.compile(
    r'^SG_\s+(?P<name>\S+)(?:\s+(?P<mux>M|m\d+))?\s*:\s*'
    r'(?P<start>\d+)\|(?P<length>\d+)@(?P<order>[01])(?P<sign>[+-])\s*'
    r'\(\s*(?P<factor>[^,]+)\s*,\s*(?P<offset>[^)]+)\s*\)\s*'
    r'\[\s*(?P<minimum>[^|]+)\|\s*(?P<maximum>[^\]]+)\s*\]\s*'
    r'"(?P<unit>[^"]*)"\s*(?P<receivers>.*)$'
)
_BO_RE = re.compile(r'^BO_\s+(\d+)\s+(\S+)\s*:\s*(\d+)\s+(\S+)')
_BO_TX_RE = re.compile(r'^BO_TX_BU_\s+(\d+)\s*:\s*(.*?)\s*;?\s*$')
_VAL_PAIRS_RE = re.compile(r'(-?\d+)\s+"((?:[^"\\]|\\.)*)"')
_TAIL_TEXT_RE = re.compile(r'^(.*?)\s*"((?:[^"\\]|\\.)*)"\s*;?\s*$')
_BA_DEF_RE = re.compile(r'^BA_DEF_\s*(?:(BO_|SG_|BU_|EV_)\s+)?"([^"]+)"\s+(.+?)\s*;?\s*$')
_BA_DEF_DEF_RE = re.compile(r'^BA_DEF_DEF_\s*"([^"]+)"\s*(.*?)\s*;?\s*$')
_BA_RE = re.compile(r'^BA_\s*"([^"]+)"\s*(.*?)\s*;?\s*$')


def _fmt_num(value: float) -> str:
    """把数值格式化成 DBC 友好的字符串，避免多余尾零。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f == int(f) and abs(f) < 1e15:
        return str(int(f))
    text = f"{f:.10f}".rstrip("0").rstrip(".")
    if text and text != "0":
        return text
    # 极小非零值（如 1e-12）避免被 10 位小数截断成 0
    return f"{f:.12g}"


def _unescape(text: str) -> str:
    return text.replace('\\"', '"').replace("\\\\", "\\").replace("\\n", "\n")


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _split_receivers(raw: str) -> List[str]:
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    return parts or ["Vector__XXX"]


def _parse_val_pairs(raw: str) -> Dict[int, str]:
    return {int(k): _unescape(v) for k, v in _VAL_PAIRS_RE.findall(raw)}


def read_text(path: str) -> str:
    """DBC 文件可能以 UTF-8 或 Latin-1 保存，兼容两种编码。"""
    with open(path, "rb") as fp:
        data = fp.read()
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def parse_dbc(text: str) -> Network:
    net = Network()
    in_ns = False
    current_msg: Optional[Message] = None
    pending_val_tables: Dict[str, Dict[int, str]] = {}

    for line_no, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("//"):
            continue

        if in_ns:
            if line == "":
                in_ns = False
            elif line.startswith("BS_") or line.startswith("BU_") or line.startswith("BO_"):
                in_ns = False
            else:
                net.ns_entries.append(line.rstrip(":").strip())
                continue

        try:
            if line.startswith("VERSION"):
                m = _TAIL_TEXT_RE.match(line)
                if m:
                    net.version = _unescape(m.group(2))
                else:
                    net.version = line[len("VERSION"):].strip().strip('"')

            elif line.startswith("NS_"):
                in_ns = True

            elif line.startswith("BS_"):
                continue

            elif line.startswith("BU_"):
                net.nodes = line[3:].strip().lstrip(":").strip().split()

            elif line.startswith("BO_ "):
                m = _BO_RE.match(line)
                if not m:
                    raise ValueError("无效的 BO_ 行")
                frame_id, name, dlc, transmitter = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
                current_msg = Message(
                    frame_id=frame_id, name=name, dlc=dlc, transmitter=transmitter
                )
                net.messages.append(current_msg)

            elif line.startswith("SG_ "):
                if current_msg is None:
                    raise ValueError("SG_ 行前没有 BO_ 定义")
                m = _SG_RE.match(line)
                if not m:
                    raise ValueError("无效的 SG_ 行")
                g = m.groupdict()
                sig = Signal(
                    name=g["name"],
                    multiplexer=g["mux"] or "",
                    start_bit=int(g["start"]),
                    length=int(g["length"]),
                    byte_order=int(g["order"]),
                    is_signed=g["sign"] == "-",
                    factor=float(g["factor"]),
                    offset=float(g["offset"]),
                    minimum=float(g["minimum"]),
                    maximum=float(g["maximum"]),
                    unit=_unescape(g["unit"]),
                    receivers=_split_receivers(g["receivers"]),
                )
                current_msg.signals.append(sig)

            elif line.startswith("BO_TX_BU_"):
                m = _BO_TX_RE.match(line)
                if m:
                    msg = net.find_message(int(m.group(1)))
                    if msg is not None:
                        msg.senders = [s.strip() for s in m.group(2).split(",") if s.strip()]

            elif line.startswith("CM_ "):
                m = _TAIL_TEXT_RE.match(line)
                if not m:
                    continue
                head, text = m.group(1).strip(), _unescape(m.group(2))
                parts = head.split()[1:]  # 去掉 CM_ 前缀
                if len(parts) >= 2 and parts[0] == "BO_":
                    msg = net.find_message(int(parts[1]))
                    if msg:
                        msg.comment = text
                elif len(parts) >= 3 and parts[0] == "SG_":
                    msg = net.find_message(int(parts[1]))
                    if msg:
                        for sig in msg.signals:
                            if sig.name == parts[2]:
                                sig.comment = text
                                break
                elif len(parts) >= 2 and parts[0] == "BU_":
                    net.node_comments[parts[1]] = text

            elif line.startswith("VAL_TABLE_ "):
                parts = line.split(None, 2)
                if len(parts) >= 2:
                    pairs = _parse_val_pairs(parts[2] if len(parts) > 2 else "")
                    net.value_tables[parts[1]] = pairs
                    pending_val_tables[parts[1]] = pairs

            elif line.startswith("VAL_ "):
                parts = line.split(None, 2)
                if len(parts) >= 3:
                    msg = net.find_message(int(parts[1]))
                    if msg:
                        val_name, pairs = parts[2].split(None, 1) if " " in parts[2].strip() else (parts[2].strip(), "")
                        for sig in msg.signals:
                            if sig.name == val_name:
                                sig.value_table = _parse_val_pairs(pairs)
                                break

            elif line.startswith("BA_DEF_DEF_ "):
                m = _BA_DEF_DEF_RE.match(line)
                if m:
                    net.attribute_defaults[m.group(1)] = _unescape(m.group(2).strip().strip('"'))

            elif line.startswith("BA_DEF_ "):
                m = _BA_DEF_RE.match(line)
                if m:
                    obj_type, name, body = m.group(1) or "", m.group(2), m.group(3).strip()
                    body_parts = body.split()
                    attr_type = body_parts[0] if body_parts else "STRING"
                    adef = AttributeDef(name=name, object_type=obj_type, attr_type=attr_type)
                    if attr_type == "ENUM":
                        adef.values = [_unescape(v) for v in re.findall(r'"((?:[^"\\]|\\.)*)"', body)]
                    elif len(body_parts) >= 3:
                        try:
                            adef.min_val = float(body_parts[1])
                            adef.max_val = float(body_parts[2])
                        except ValueError:
                            pass
                    net.attribute_defs.append(adef)

            elif line.startswith("BA_ "):
                m = _BA_RE.match(line)
                if m:
                    name, body = m.group(1), m.group(2).strip()
                    parts = body.split(None, 2)
                    value = ""
                    quoted = re.match(r'^"((?:[^"\\]|\\.)*)"\s*;?\s*$', body)
                    if quoted:
                        value = _unescape(quoted.group(1))
                    elif parts:
                        candidate = parts[-1].strip().rstrip(";").strip()
                        if candidate.startswith('"') and candidate.endswith('"'):
                            value = _unescape(candidate[1:-1])
                        else:
                            value = candidate
                    if len(parts) >= 3 and parts[0] in ("BO_", "SG_", "BU_"):
                        obj = parts[0]
                        try:
                            ref = int(parts[1])
                        except ValueError:
                            continue
                        if obj == "BO_":
                            msg = net.find_message(ref)
                            if msg:
                                msg.attributes[name] = value
                        elif obj == "SG_":
                            target = parts[2].strip().strip('"')
                            for msg in net.messages:
                                if msg.frame_id == ref:
                                    for sig in msg.signals:
                                        if sig.name == target:
                                            sig.attributes[name] = value
                                            break
                                    break
                    else:
                        # 网络级属性 BA_ "Name" value; 直接保存
                        net.attributes[name] = value
        except (ValueError, IndexError) as exc:
            raise DbcParseError(f"第 {line_no} 行解析失败: {exc}\n  {raw_line}") from exc

    # 把 VAL_TABLE_ 绑定到同名信号（若信号本身无内联 VAL_）
    if pending_val_tables:
        for msg in net.messages:
            for sig in msg.signals:
                if not sig.value_table and sig.name in pending_val_tables:
                    sig.value_table = dict(pending_val_tables[sig.name])

    net.ensure_nodes()
    return net


def dump_dbc(net: Network) -> str:
    attr_types = {a.name: a.attr_type for a in net.attribute_defs}

    def _fmt_attr_value(name: str, value: str) -> str:
        """按属性定义类型决定 BA_/BA_DEF_DEF_ 的值是否需要加引号。"""
        text = str(value)
        typ = attr_types.get(name, "")
        if typ in ("STRING", "ENUM"):
            return f'"{_escape(text)}"'
        if typ in ("INT", "HEX", "FLOAT"):
            return text
        try:
            float(text)
            return text
        except ValueError:
            return f'"{_escape(text)}"'

    out: List[str] = []
    out.append(f'VERSION "{_escape(net.version)}"')
    out.append("")
    out.append("")
    out.append("NS_ :")
    ns = net.ns_entries or [
        "NS_DESC_", "CM_", "BA_DEF_", "BA_", "VAL_", "CAT_DEF_", "CAT_",
        "FILTER", "BA_DEF_DEF_", "EV_DATA_", "ENVVAR_DATA_", "SGTYPE_",
        "SGTYPE_VAL_", "BA_DEF_SGTYPE_", "BA_SGTYPE_", "SIG_TYPE_REF_",
        "VAL_TABLE_", "SIG_GROUP_", "SIG_VALTYPE_", "BO_TX_BU_",
    ]
    for entry in ns:
        out.append(f"\t{entry}")
    out.append("")
    out.append("BS_:")
    out.append("")
    out.append("BU_: " + " ".join(net.nodes))
    out.append("")

    # VAL_TABLE_
    for table_name, pairs in net.value_tables.items():
        body = " ".join(f'{k} "{_escape(v)}"' for k, v in sorted(pairs.items()))
        out.append(f"VAL_TABLE_ {table_name} {body} ;")
    if net.value_tables:
        out.append("")

    for msg in net.messages:
        out.append(f"BO_ {msg.frame_id} {msg.name}: {msg.dlc} {msg.transmitter}")
        for sig in msg.signals:
            mux = f" {sig.multiplexer}" if sig.multiplexer else ""
            sign = "-" if sig.is_signed else "+"
            vals = " ".join(
                f'{k} "{_escape(v)}"' for k, v in sorted(sig.value_table.items())
            )
            sig_line = (
                f" SG_ {sig.name}{mux} : {sig.start_bit}|{sig.length}@"
                f"{sig.byte_order}{sign} "
                f"({_fmt_num(sig.factor)},{_fmt_num(sig.offset)}) "
                f"[{_fmt_num(sig.minimum)}|{_fmt_num(sig.maximum)}] "
                f'"{_escape(sig.unit)}" {",".join(sig.receivers)}'
            )
            out.append(sig_line)
            if vals:
                out.append(f"VAL_ {msg.frame_id} {sig.name} {vals} ;")
        out.append("")

    for msg in net.messages:
        if msg.senders:
            out.append(f"BO_TX_BU_ {msg.frame_id} : {','.join(msg.senders)};")
    if any(m.senders for m in net.messages):
        out.append("")

    for node, text in net.node_comments.items():
        out.append(f'CM_ BU_ {node} "{_escape(text)}";')
    for msg in net.messages:
        if msg.comment:
            out.append(f'CM_ BO_ {msg.frame_id} "{_escape(msg.comment)}";')
        for sig in msg.signals:
            if sig.comment:
                out.append(f'CM_ SG_ {msg.frame_id} {sig.name} "{_escape(sig.comment)}";')
    out.append("")

    for adef in net.attribute_defs:
        obj = f"{adef.object_type} " if adef.object_type else ""
        if adef.attr_type == "ENUM":
            vals = ",".join(f'"{_escape(v)}"' for v in adef.values)
            out.append(f'BA_DEF_ {obj}"{_escape(adef.name)}" ENUM {vals};')
        elif adef.attr_type in ("INT", "HEX", "FLOAT"):
            out.append(
                f'BA_DEF_ {obj}"{_escape(adef.name)}" {adef.attr_type} '
                f'{_fmt_num(adef.min_val)} {_fmt_num(adef.max_val)};'
            )
        else:
            out.append(f'BA_DEF_ {obj}"{_escape(adef.name)}" STRING;')
    for name, value in net.attribute_defaults.items():
        out.append(f'BA_DEF_DEF_ "{_escape(name)}" {_fmt_attr_value(name, value)};')
    for name, value in net.attributes.items():
        out.append(f'BA_ "{_escape(name)}" {_fmt_attr_value(name, value)};')
    for msg in net.messages:
        for name, value in msg.attributes.items():
            out.append(f'BA_ "{_escape(name)}" BO_ {msg.frame_id} {_fmt_attr_value(name, value)};')
        for sig in msg.signals:
            for name, value in sig.attributes.items():
                out.append(f'BA_ "{_escape(name)}" SG_ {msg.frame_id} {sig.name} {_fmt_attr_value(name, value)};')
    out.append("")
    return "\n".join(out)


def load_dbc(path: str) -> Network:
    return parse_dbc(read_text(path))


def save_dbc(net: Network, path: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fp:
        fp.write(dump_dbc(net))

"""AUTOSAR Classic ARXML 导入与导出（DBC ↔ ARXML 双向互转）。

导出遵循 AUTOSAR 4.x CAN 通信矩阵常见结构：CAN-CLUSTER / CAN-FRAME /
I-SIGNAL-I-PDU / I-SIGNAL / FRAME-TRIGGERING / PDU-TRIGGERING /
I-SIGNAL-I-PDU-TRIGGERING / CAN-NODES，聚焦 AUTOSAR Classic CAN 通信矩阵。
导入兼容上述结构以及常见工具导出的变体；对接第三方工具链前请在目标工具中实测。
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from dbc_model import Message, Network, Signal
from io_utils import atomic_write_text


AUTOSAR_NS = "http://autosar.org/schema/r4.0"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"

SUPPORTED_VERSIONS = [
    "4.0.3", "4.1.1", "4.1.2", "4.2.1", "4.2.2", "4.3.0", "4.3.1", "19.11.0",
]


class ArxmlError(Exception):
    pass


@dataclass
class ArxmlExportOptions:
    network_name: str = "CANNetwork"
    package_name: str = "Communication"
    version: str = "4.2.2"

    @property
    def schema_file(self) -> str:
        return "AUTOSAR_" + self.version.replace(".", "-") + ".xsd"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find(parent: Optional[ET.Element], path: str) -> Optional[ET.Element]:
    if parent is None:
        return None
    parts = path.split("/")
    node: Optional[ET.Element] = parent
    for part in parts:
        if node is None:
            return None
        node = next((c for c in node if _local(c.tag) == part), None)
    return node


def _findall(parent: Optional[ET.Element], path: str) -> List[ET.Element]:
    if parent is None:
        return []
    parts = path.split("/")
    current = [parent]
    for part in parts:
        nxt: List[ET.Element] = []
        for elem in current:
            nxt.extend(c for c in elem if _local(c.tag) == part)
        current = nxt
    return current


def _text(elem: Optional[ET.Element], path: str = "") -> str:
    target = _find(elem, path) if path else elem
    if target is None or target.text is None:
        return ""
    return target.text.strip()


def _desc_text(elem: Optional[ET.Element]) -> str:
    """读取 AUTOSAR 标准 DESC/L-2 多语言文本，兼容纯文本 DESC。"""
    l2 = _find(elem, "DESC/L-2")
    if l2 is not None and l2.text:
        return l2.text.strip()
    return _text(elem, "DESC")


def _desc(parent: ET.Element, text: str) -> None:
    if not text:
        return
    l2 = _sub(_sub(parent, "DESC"), "L-2", text)
    l2.set("L", "FOR-ALL")


def _safe_name(name: str) -> str:
    """AUTOSAR SHORT-NAME 标识符约束。"""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", name.strip())
    if not cleaned:
        cleaned = "Unnamed"
    if cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return cleaned


def _sub(parent: ET.Element, tag: str, text: Optional[str] = None, **attrs: str) -> ET.Element:
    elem = ET.SubElement(parent, tag)
    if text is not None:
        elem.text = str(text)
    for k, v in attrs.items():
        elem.set(k.replace("_", "-"), v)
    return elem


def _add_ref(parent: ET.Element, tag: str, dest: str, ref: str) -> None:
    _sub(parent, tag, ref, DEST=dest)


def _num(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.10g}"


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #

def _build_compu_method(signal: Signal) -> ET.Element:
    cm = ET.Element("COMPU-METHOD")
    if signal.value_table:
        _sub(cm, "CATEGORY", "TEXTTABLE")
        scales = _sub(_sub(cm, "COMPU-INTERNAL-TO-PHYS"), "COMPU-SCALES")
        for key, label in sorted(signal.value_table.items()):
            scale = _sub(scales, "COMPU-SCALE")
            _sub(scale, "LOWER-LIMIT", str(key), **{"INTERVAL-TYPE": "CLOSED"})
            _sub(scale, "UPPER-LIMIT", str(key), **{"INTERVAL-TYPE": "CLOSED"})
            _sub(_sub(scale, "COMPU-CONST"), "VT", label)
    else:
        _sub(cm, "CATEGORY", "LINEAR")
        scales = _sub(_sub(cm, "COMPU-INTERNAL-TO-PHYS"), "COMPU-SCALES")
        scale = _sub(scales, "COMPU-SCALE")
        num = _sub(_sub(scale, "COMPU-RATIONAL-COEFFS"), "COMPU-NUMERATOR")
        _sub(num, "V", _num(signal.offset))
        _sub(num, "V", _num(signal.factor))
        den = _sub(_sub(scale, "COMPU-RATIONAL-COEFFS"), "COMPU-DENOMINATOR")
        _sub(den, "V", "1")
        if signal.minimum != signal.maximum:
            _sub(scale, "LOWER-LIMIT", _num(signal.minimum), **{"INTERVAL-TYPE": "CLOSED"})
            _sub(scale, "UPPER-LIMIT", _num(signal.maximum), **{"INTERVAL-TYPE": "CLOSED"})
    return cm


def dump_arxml(net: Network, options: Optional[ArxmlExportOptions] = None) -> str:
    """将 DBC 网络导出为 AUTOSAR Classic ARXML 文本。"""
    opt = options or ArxmlExportOptions()
    net.ensure_nodes()
    pkg = _safe_name(opt.package_name)
    cluster_name = _safe_name(opt.network_name)
    root_path = f"/{pkg}"

    ET.register_namespace("", AUTOSAR_NS)
    ET.register_namespace("xsi", XSI_NS)
    root = ET.Element(
        f"{{{AUTOSAR_NS}}}AUTOSAR",
        {f"{{{XSI_NS}}}schemaLocation": f"{AUTOSAR_NS} {opt.schema_file}"},
    )
    ar_packages = _sub(root, "AR-PACKAGES")
    top_pkg = _sub(ar_packages, "AR-PACKAGE")
    _sub(top_pkg, "SHORT-NAME", pkg)
    sub_packages = _sub(top_pkg, "AR-PACKAGES")

    def make_subpackage(name: str) -> ET.Element:
        p = _sub(sub_packages, "AR-PACKAGE")
        _sub(p, "SHORT-NAME", name)
        return _sub(p, "ELEMENTS")

    el_cluster = make_subpackage("Clusters")
    el_frames = make_subpackage("Frames")
    el_pdus = make_subpackage("PDUs")
    el_signals = make_subpackage("Signals")
    el_units = make_subpackage("Units")
    el_nodes = make_subpackage("Nodes")
    el_base_types = make_subpackage("BaseTypes")

    unique_units: Dict[str, str] = {}
    base_types: Dict[str, int] = {}  # "A_INT16" -> 16
    for msg in net.messages:
        for sig in msg.signals:
            if sig.unit and sig.unit not in unique_units:
                unique_units[sig.unit] = _safe_name(sig.unit)
            bits = min(64, max(8, ((max(1, sig.length) + 7) // 8) * 8))
            base_types[f"A_{'INT' if sig.is_signed else 'UINT'}{bits}"] = bits

    for unit_name, short in unique_units.items():
        u = _sub(el_units, "UNIT")
        _sub(u, "SHORT-NAME", short)
        _sub(u, "DISPLAY-NAME", unit_name)

    for short, bits in sorted(base_types.items()):
        bt = _sub(el_base_types, "SW-BASE-TYPE")
        _sub(bt, "SHORT-NAME", short)
        _sub(bt, "CATEGORY", short)
        _sub(bt, "BASE-TYPE-SIZE", str(bits))
        _sub(bt, "BASE-TYPE-ENCODING", "NONE")

    for node in net.nodes:
        cnode = _sub(el_nodes, "CAN-NODES")
        _sub(cnode, "SHORT-NAME", _safe_name(node))
        if node in net.node_comments:
            _desc(cnode, net.node_comments[node])
        connectors = _sub(cnode, "CONNECTORS")
        conn = _sub(connectors, "CAN-COMMUNICATION-CONNECTOR")
        _sub(conn, "SHORT-NAME", "CanConnector")
        ports = _sub(conn, "ECU-COMM-PORT-INSTANCES")

        for msg in net.messages:
            msg_name = _safe_name(msg.name)
            if node in ([msg.transmitter] + msg.senders):
                fp = _sub(ports, "FRAME-PORT")
                _sub(fp, "SHORT-NAME", f"FP_{msg_name}")
                _sub(fp, "COMMUNICATION-DIRECTION", "OUT")
            if any(node in sig.receivers for sig in msg.signals):
                for sig in msg.signals:
                    if node in sig.receivers:
                        isp = _sub(ports, "I-SIGNAL-PORT")
                        _sub(isp, "SHORT-NAME", f"ISP_{_safe_name(sig.name)}")
                        _sub(isp, "COMMUNICATION-DIRECTION", "IN")

    # 每个 I-SIGNAL 取首次出现的定义（按信号名去重）
    seen_signals: Dict[str, Signal] = {}
    for msg in net.messages:
        for sig in msg.signals:
            seen_signals.setdefault(_safe_name(sig.name), sig)

    for short, sig in seen_signals.items():
        isig = _sub(el_signals, "I-SIGNAL")
        _sub(isig, "SHORT-NAME", short)
        _sub(isig, "LENGTH", str(sig.length))
        _desc(isig, sig.comment)
        phys = _sub(_sub(isig, "PHYSICAL-PROPS"), "SW-DATA-DEF-PROPS")
        variants = _sub(phys, "SW-DATA-DEF-PROPS-VARIANTS")
        cond = _sub(variants, "SW-DATA-DEF-PROPS-CONDITIONAL")
        bits = min(64, max(8, ((max(1, sig.length) + 7) // 8) * 8))
        base_short = f"A_{'INT' if sig.is_signed else 'UINT'}{bits}"
        _add_ref(cond, "BASE-TYPE-REF", "SW-BASE-TYPE", f"{root_path}/BaseTypes/{base_short}")
        cond.append(_build_compu_method(sig))
        if sig.unit in unique_units:
            _add_ref(cond, "UNIT-REF", "UNIT", f"{root_path}/Units/{unique_units[sig.unit]}")

    for msg in net.messages:
        msg_name = _safe_name(msg.name)
        pdu = _sub(el_pdus, "I-SIGNAL-I-PDU")
        _sub(pdu, "SHORT-NAME", msg_name)
        _sub(pdu, "LENGTH", str(msg.dlc))
        _desc(pdu, msg.comment)
        mappings = _sub(pdu, "SIGNAL-TO-PDU-MAPPINGS")
        for sig in msg.signals:
            m = _sub(mappings, "I-SIGNAL-TO-I-PDU-MAPPING")
            _sub(m, "SHORT-NAME", f"Map_{_safe_name(sig.name)}")
            _add_ref(m, "I-SIGNAL-REF", "I-SIGNAL", f"{root_path}/Signals/{_safe_name(sig.name)}")
            order = "MOST-SIGNIFICANT-BYTE-LAST" if sig.byte_order == 1 else "MOST-SIGNIFICANT-BYTE-FIRST"
            _sub(m, "PACKING-BYTE-ORDER", order)
            _sub(m, "START-POSITION", str(sig.start_bit))

        frame = _sub(el_frames, "CAN-FRAME")
        _sub(frame, "SHORT-NAME", msg_name)
        _sub(frame, "FRAME-LENGTH", str(msg.dlc))
        _desc(frame, msg.comment)
        pdu_maps = _sub(frame, "PDU-TO-FRAME-MAPPINGS")
        pdu_map = _sub(pdu_maps, "PDU-TO-FRAME-MAPPING")
        _sub(pdu_map, "SHORT-NAME", f"PduToFrame_{msg_name}")
        _add_ref(pdu_map, "PDU-REF", "I-SIGNAL-I-PDU", f"{root_path}/PDUs/{msg_name}")

    cluster = _sub(el_cluster, "CAN-CLUSTER")
    _sub(cluster, "SHORT-NAME", cluster_name)
    cluster_cond = _sub(_sub(cluster, "CAN-CLUSTER-VARIANTS"), "CAN-CLUSTER-CONDITIONAL")
    channels = _sub(cluster_cond, "PHYSICAL-CHANNELS")
    channel = _sub(channels, "CAN-PHYSICAL-CHANNEL")
    _sub(channel, "SHORT-NAME", "CanPhysicalChannel")

    frame_triggers = _sub(channel, "FRAME-TRIGGERINGS")
    pdu_triggers = _sub(channel, "PDU-TRIGGERINGS")
    sig_triggers = _sub(channel, "I-SIGNAL-TRIGGERINGS")
    pdu_triggerings = _sub(channel, "I-SIGNAL-I-PDU-TRIGGERINGS")

    for sig_name in seen_signals:
        ist = _sub(sig_triggers, "I-SIGNAL-TRIGGERING")
        _sub(ist, "SHORT-NAME", f"IST_{sig_name}")
        _add_ref(ist, "I-SIGNAL-REF", "I-SIGNAL", f"{root_path}/Signals/{sig_name}")

    for msg in net.messages:
        msg_name = _safe_name(msg.name)
        ft = _sub(frame_triggers, "CAN-FRAME-TRIGGERING")
        _sub(ft, "SHORT-NAME", f"FT_{msg_name}")
        _add_ref(ft, "FRAME-REF", "CAN-FRAME", f"{root_path}/Frames/{msg_name}")
        _sub(ft, "IDENTIFIER", str(msg.can_id))
        senders = [msg.transmitter] + [s for s in msg.senders if s != msg.transmitter]
        senders = [s for s in senders if s and s != "Vector__XXX"]
        if senders:
            fp_refs = _sub(ft, "FRAME-PORT-REFS")
            for tx in senders:
                _add_ref(fp_refs, "FRAME-PORT-REF", "FRAME-PORT",
                         f"{root_path}/Nodes/{_safe_name(tx)}/FP_{msg_name}")

        pt = _sub(pdu_triggers, "PDU-TRIGGERING")
        _sub(pt, "SHORT-NAME", f"PT_{msg_name}")
        _add_ref(pt, "I-SIGNAL-I-PDU-REF", "I-SIGNAL-I-PDU", f"{root_path}/PDUs/{msg_name}")
        _sub(pt, "CAN-ADDRESSING-MODE", "EXTENDED" if msg.is_extended else "STANDARD")
        _sub(pt, "IDENTIFIER", str(msg.can_id))

        ipt = _sub(pdu_triggerings, "I-SIGNAL-I-PDU-TRIGGERING")
        _sub(ipt, "SHORT-NAME", f"IPDUT_{msg_name}")
        _add_ref(ipt, "I-SIGNAL-I-PDU-REF", "I-SIGNAL-I-PDU", f"{root_path}/PDUs/{msg_name}")
        rx_pairs: List[Tuple[str, str]] = []
        for sig in msg.signals:
            for rx in sig.receivers:
                if rx and rx != "Vector__XXX":
                    rx_pairs.append((rx, _safe_name(sig.name)))
        if rx_pairs:
            isp_refs = _sub(ipt, "I-SIGNAL-PORT-REFS")
            for rx, sig_name in dict.fromkeys(rx_pairs):
                _add_ref(isp_refs, "I-SIGNAL-PORT-REF", "I-SIGNAL-PORT",
                         f"{root_path}/Nodes/{_safe_name(rx)}/ISP_{sig_name}")

    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def save_arxml(net: Network, path: str, options: Optional[ArxmlExportOptions] = None) -> None:
    atomic_write_text(path, dump_arxml(net, options))


# --------------------------------------------------------------------------- #
# 导入
# --------------------------------------------------------------------------- #

def _ref_last(ref: str) -> str:
    return ref.strip().rstrip("/").rsplit("/", 1)[-1]


def _parse_compu(isignal: ET.Element) -> Tuple[float, float, Dict[int, str], Optional[float], Optional[float]]:
    """返回 (factor, offset, value_table, minimum, maximum)。"""
    cm = _find(isignal, "PHYSICAL-PROPS/SW-DATA-DEF-PROPS/SW-DATA-DEF-PROPS-VARIANTS/SW-DATA-DEF-PROPS-CONDITIONAL/COMPU-METHOD")
    category = _text(cm, "CATEGORY")
    factor, offset = 1.0, 0.0
    val_table: Dict[int, str] = {}
    lo: Optional[float] = None
    hi: Optional[float] = None

    if category == "TEXTTABLE":
        for scale in _findall(cm, "COMPU-INTERNAL-TO-PHYS/COMPU-SCALES/COMPU-SCALE"):
            low = _text(scale, "LOWER-LIMIT")
            vt = _text(scale, "COMPU-CONST-VALUE") or _text(scale, "COMPU-CONST/VT")
            try:
                val_table[int(float(low))] = vt
            except ValueError:
                continue
    else:
        scale = _find(cm, "COMPU-INTERNAL-TO-PHYS/COMPU-SCALES/COMPU-SCALE")
        if scale is not None:
            nums = [v.text for v in _findall(scale, "COMPU-RATIONAL-COEFFS/COMPU-NUMERATOR/V")]
            dens = [v.text for v in _findall(scale, "COMPU-RATIONAL-COEFFS/COMPU-DENOMINATOR/V")]
            try:
                if len(nums) >= 1:
                    offset = float(nums[0])
                if len(nums) >= 2:
                    factor = float(nums[1])
                den = float(dens[0]) if dens else 1.0
                if den:
                    offset /= den
                    factor /= den
            except ValueError:
                pass
            try:
                lo_txt, hi_txt = _text(scale, "LOWER-LIMIT"), _text(scale, "UPPER-LIMIT")
                if lo_txt:
                    lo = float(lo_txt)
                if hi_txt:
                    hi = float(hi_txt)
            except ValueError:
                pass
    return factor, offset, val_table, lo, hi


def parse_arxml(text: str) -> Network:
    """解析 AUTOSAR Classic ARXML，提取 CAN 通信矩阵并转换为 DBC 网络模型。"""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ArxmlError(f"ARXML XML 解析失败: {exc}") from exc

    net = Network(version="ARXML imported")

    unit_display: Dict[str, str] = {}
    base_type_signed: Dict[str, bool] = {}
    for elem in root.iter():
        tag = _local(elem.tag)
        if tag == "UNIT":
            short, display = _text(elem, "SHORT-NAME"), _text(elem, "DISPLAY-NAME")
            if short and display:
                unit_display[short] = display
        elif tag == "SW-BASE-TYPE":
            short, category = _text(elem, "SHORT-NAME"), _text(elem, "CATEGORY")
            if short:
                base_type_signed[short] = category.startswith("A_INT")

    cond_path = "PHYSICAL-PROPS/SW-DATA-DEF-PROPS/SW-DATA-DEF-PROPS-VARIANTS/SW-DATA-DEF-PROPS-CONDITIONAL"
    isignals: Dict[str, Signal] = {}
    for elem in root.iter():
        if _local(elem.tag) != "I-SIGNAL":
            continue
        name = _text(elem, "SHORT-NAME")
        if not name:
            continue
        factor, offset, val_table, lo, hi = _parse_compu(elem)
        length = int(_text(elem, "LENGTH") or "1")
        cond = _find(elem, cond_path)
        unit_ref = _text(cond, "UNIT-REF")
        unit_short = _ref_last(unit_ref) if unit_ref else ""
        unit = unit_display.get(unit_short, unit_short) if unit_short else ""
        base_ref = _text(cond, "BASE-TYPE-REF")
        is_signed = base_type_signed.get(_ref_last(base_ref), False) if base_ref else False
        sig = Signal(
            name=name,
            length=length,
            is_signed=is_signed,
            factor=factor,
            offset=offset,
            minimum=lo if lo is not None else 0.0,
            maximum=hi if hi is not None else 0.0,
            unit=unit,
            comment=_desc_text(elem),
            value_table=val_table,
        )
        isignals[name] = sig

    pdus: Dict[str, Tuple[int, List[Tuple[str, int, int]]]] = {}
    for elem in root.iter():
        if _local(elem.tag) != "I-SIGNAL-I-PDU":
            continue
        name = _text(elem, "SHORT-NAME")
        if not name:
            continue
        length = int(_text(elem, "LENGTH") or "8")
        mappings: List[Tuple[str, int, int]] = []
        for m in _findall(elem, "SIGNAL-TO-PDU-MAPPINGS/I-SIGNAL-TO-I-PDU-MAPPING"):
            sig_ref = _text(m, "I-SIGNAL-REF")
            sig_name = _ref_last(sig_ref)
            start = int(_text(m, "START-POSITION") or "0")
            order_text = _text(m, "PACKING-BYTE-ORDER")
            byte_order = 0 if order_text == "MOST-SIGNIFICANT-BYTE-FIRST" else 1
            mappings.append((sig_name, start, byte_order))
        pdus[name] = (length, mappings)

    frames: Dict[str, Tuple[str, int, str]] = {}
    for elem in root.iter():
        if _local(elem.tag) != "CAN-FRAME":
            continue
        name = _text(elem, "SHORT-NAME")
        pdu_ref = _text(elem, "PDU-TO-FRAME-MAPPINGS/PDU-TO-FRAME-MAPPING/PDU-REF")
        if name and pdu_ref:
            frames[name] = (
                _ref_last(pdu_ref),
                int(_text(elem, "FRAME-LENGTH") or "8"),
                _desc_text(elem),
            )

    # 帧触发：CAN ID、发送节点
    frame_ids: Dict[str, int] = {}
    frame_extended: Dict[str, bool] = {}
    frame_tx: Dict[str, List[str]] = {}
    for elem in root.iter():
        if _local(elem.tag) != "CAN-FRAME-TRIGGERING":
            continue
        frame_name = _ref_last(_text(elem, "FRAME-REF"))
        ident_raw = _text(elem, "IDENTIFIER")
        if frame_name and ident_raw:
            frame_ids[frame_name] = int(ident_raw, 0) if ident_raw.lower().startswith("0x") else int(ident_raw)
        for ref in _findall(elem, "FRAME-PORT-REFS/FRAME-PORT-REF"):
            parts = [p for p in ref.text.strip().split("/") if p]
            if len(parts) >= 2:
                frame_tx.setdefault(frame_name, []).append(parts[-2])

    for elem in root.iter():
        if _local(elem.tag) != "PDU-TRIGGERING":
            continue
        pdu_name = _ref_last(_text(elem, "I-SIGNAL-I-PDU-REF"))
        mode = _text(elem, "CAN-ADDRESSING-MODE")
        ident_raw = _text(elem, "IDENTIFIER")
        if pdu_name and mode == "EXTENDED":
            frame_extended[pdu_name] = True
        if pdu_name and ident_raw and pdu_name not in frame_ids:
            frame_ids[pdu_name] = int(ident_raw, 0) if ident_raw.lower().startswith("0x") else int(ident_raw)

    # PDU 触发：接收节点（按信号端口或 PDU 级接收）
    pdu_rx: Dict[str, Dict[str, List[str]]] = {}
    for elem in root.iter():
        if _local(elem.tag) != "I-SIGNAL-I-PDU-TRIGGERING":
            continue
        pdu_name = _ref_last(_text(elem, "I-SIGNAL-I-PDU-REF"))
        if not pdu_name:
            continue
        per_signal = pdu_rx.setdefault(pdu_name, {})
        for ref in _findall(elem, "I-SIGNAL-PORT-REFS/I-SIGNAL-PORT-REF"):
            parts = [p for p in ref.text.strip().split("/") if p]
            if len(parts) < 2:
                continue
            node = parts[-2]
            port = parts[-1]
            sig_name = port[4:] if port.startswith("ISP_") else ""
            if sig_name:
                per_signal.setdefault(sig_name, [])
                if node not in per_signal[sig_name]:
                    per_signal[sig_name].append(node)
            else:
                per_signal.setdefault("*", [])
                if node not in per_signal["*"]:
                    per_signal["*"].append(node)

    # 节点列表
    nodes: List[str] = []
    for elem in root.iter():
        if _local(elem.tag) == "CAN-NODES":
            name = _text(elem, "SHORT-NAME")
            if name:
                nodes.append(name)
        elif _local(elem.tag) in ("FRAME-PORT", "I-SIGNAL-PORT"):
            # 端口自身无法直接给出节点名，节点从 CAN-NODES 与引用路径收集
            pass
    for refs in (frame_tx,):
        for lst in refs.values():
            for n in lst:
                if n not in nodes:
                    nodes.append(n)
    for per_signal in pdu_rx.values():
        for lst in per_signal.values():
            for n in lst:
                if n not in nodes:
                    nodes.append(n)
    net.nodes = nodes

    # 组装 Message / Signal
    for frame_name, (pdu_name, frame_len, frame_desc) in frames.items():
        if pdu_name not in pdus:
            continue
        pdu_len, mappings = pdus[pdu_name]
        raw_id = frame_ids.get(frame_name, frame_ids.get(pdu_name, 0))
        extended = frame_extended.get(pdu_name, frame_extended.get(frame_name, False))
        if extended and raw_id < 0x80000000:
            raw_id |= 0x80000000

        tx_list = frame_tx.get(frame_name, [])
        transmitter = tx_list[0] if tx_list else "Vector__XXX"
        msg = Message(
            frame_id=raw_id,
            name=frame_name,
            dlc=frame_len or pdu_len,
            transmitter=transmitter,
            senders=tx_list[1:],
            comment=frame_desc,
        )
        rx_map = pdu_rx.get(pdu_name, {})
        fallback_rx = rx_map.get("*", [])
        for sig_name, start, byte_order in mappings:
            base = isignals.get(sig_name, Signal(name=sig_name))
            sig = base.clone()
            sig.name = sig_name
            sig.start_bit = start
            sig.byte_order = byte_order
            sig.receivers = rx_map.get(sig_name, fallback_rx) or ["Vector__XXX"]
            msg.signals.append(sig)
        net.messages.append(msg)

    # 若某些 ARXML 没有 CAN-FRAME，但存在 I-SIGNAL-I-PDU + PDU-TRIGGERING
    if not net.messages:
        for pdu_name, (pdu_len, mappings) in pdus.items():
            if pdu_name not in frame_ids:
                continue
            msg = Message(frame_id=frame_ids[pdu_name], name=pdu_name, dlc=pdu_len)
            rx_map = pdu_rx.get(pdu_name, {})
            fallback_rx = rx_map.get("*", [])
            for sig_name, start, byte_order in mappings:
                sig = isignals.get(sig_name, Signal(name=sig_name)).clone()
                sig.name = sig_name
                sig.start_bit = start
                sig.byte_order = byte_order
                sig.receivers = rx_map.get(sig_name, fallback_rx) or ["Vector__XXX"]
                msg.signals.append(sig)
            net.messages.append(msg)

    net.messages.sort(key=lambda m: (m.can_id, m.name))
    net.ensure_nodes()
    net.rebuild_index()
    return net


def load_arxml(path: str) -> Network:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fp:
        return parse_arxml(fp.read())

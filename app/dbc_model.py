"""DBC 数据模型。

与 DBC 文件格式对应，同时作为 ARXML / Excel 转换的中间表示（IR）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass
class Signal:
    name: str
    start_bit: int = 0
    length: int = 1
    byte_order: int = 1          # 0=Motorola(大端), 1=Intel(小端)
    is_signed: bool = False
    factor: float = 1.0
    offset: float = 0.0
    minimum: float = 0.0
    maximum: float = 0.0
    unit: str = ""
    receivers: List[str] = field(default_factory=lambda: ["Vector__XXX"])
    multiplexer: str = ""        # "", "M", "m0", "m1" ...
    comment: str = ""
    value_table: Dict[int, str] = field(default_factory=dict)
    attributes: Dict[str, str] = field(default_factory=dict)

    def clone(self) -> "Signal":
        return Signal(
            name=self.name,
            start_bit=self.start_bit,
            length=self.length,
            byte_order=self.byte_order,
            is_signed=self.is_signed,
            factor=self.factor,
            offset=self.offset,
            minimum=self.minimum,
            maximum=self.maximum,
            unit=self.unit,
            receivers=list(self.receivers),
            multiplexer=self.multiplexer,
            comment=self.comment,
            value_table=dict(self.value_table),
            attributes=dict(self.attributes),
        )


@dataclass
class Message:
    frame_id: int                # DBC 中的原始 ID（扩展帧带 0x80000000 标志位）
    name: str
    dlc: int = 8
    transmitter: str = "Vector__XXX"
    signals: List[Signal] = field(default_factory=list)
    comment: str = ""
    attributes: Dict[str, str] = field(default_factory=dict)
    senders: List[str] = field(default_factory=list)   # BO_TX_BU_

    @property
    def can_id(self) -> int:
        return self.frame_id & 0x1FFFFFFF

    @property
    def is_extended(self) -> bool:
        return bool(self.frame_id & 0x80000000)

    @property
    def unique_name(self) -> str:
        suffix = "x" if self.is_extended else ""
        return f"0x{self.can_id:0{8 if self.is_extended else 3}X}{suffix} {self.name}"

    def clone(self) -> "Message":
        return Message(
            frame_id=self.frame_id,
            name=self.name,
            dlc=self.dlc,
            transmitter=self.transmitter,
            signals=[s.clone() for s in self.signals],
            comment=self.comment,
            attributes=dict(self.attributes),
            senders=list(self.senders),
        )


@dataclass
class AttributeDef:
    name: str
    object_type: str = ""        # "", "BO_", "SG_", "BU_", "EV_"
    attr_type: str = "INT"       # INT / HEX / FLOAT / STRING / ENUM
    min_val: float = 0.0
    max_val: float = 0.0
    values: List[str] = field(default_factory=list)  # ENUM 枚举值
    default: str = ""


@dataclass
class Network:
    version: str = ""
    nodes: List[str] = field(default_factory=list)
    messages: List[Message] = field(default_factory=list)
    value_tables: Dict[str, Dict[int, str]] = field(default_factory=dict)
    attribute_defs: List[AttributeDef] = field(default_factory=list)
    attribute_defaults: Dict[str, str] = field(default_factory=dict)
    attributes: Dict[str, str] = field(default_factory=dict)  # 网络级 BA_ 属性
    node_comments: Dict[str, str] = field(default_factory=dict)
    ns_entries: List[str] = field(default_factory=list)
    _msg_index: Optional[Dict[int, Message]] = field(default=None, repr=False, compare=False)

    def rebuild_index(self) -> None:
        """重建 frame_id -> Message 索引；批量修改 messages 或 frame_id 后调用。"""
        self._msg_index = {m.frame_id: m for m in self.messages}

    def clone(self) -> "Network":
        result = Network(
            version=self.version,
            nodes=list(self.nodes),
            messages=[m.clone() for m in self.messages],
            value_tables={k: dict(v) for k, v in self.value_tables.items()},
            attribute_defs=[
                AttributeDef(
                    name=a.name, object_type=a.object_type, attr_type=a.attr_type,
                    min_val=a.min_val, max_val=a.max_val, values=list(a.values),
                    default=a.default,
                ) for a in self.attribute_defs
            ],
            attribute_defaults=dict(self.attribute_defaults),
            attributes=dict(self.attributes),
            node_comments=dict(self.node_comments),
            ns_entries=list(self.ns_entries),
        )
        result.rebuild_index()
        return result

    def used_nodes(self) -> List[str]:
        """返回所有在报文中出现但尚未登记到 BU_ 的节点名。"""
        known = set(self.nodes)
        extra: List[str] = []
        for msg in self.messages:
            for name in [msg.transmitter] + msg.senders + [
                r for sig in msg.signals for r in sig.receivers
            ]:
                if name and name != "Vector__XXX" and name not in known:
                    known.add(name)
                    extra.append(name)
        return extra

    def ensure_nodes(self) -> None:
        for node in self.used_nodes():
            self.nodes.append(node)

    def find_message(self, frame_id: int) -> Optional[Message]:
        if self._msg_index is None or len(self._msg_index) != len(self.messages):
            self.rebuild_index()
        return self._msg_index.get(frame_id)

    def stats(self) -> Tuple[int, int, int]:
        return len(self.messages), sum(len(m.signals) for m in self.messages), len(self.nodes)

"""CAN 通信矩阵一致性校验。

检查 DBC 中容易引发工具链/标定问题的结构性与位布局错误：
重复 ID/名称、ID 与 DLC 越界、信号位越界与重叠、悬空节点、复用器与范围异常。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Set, Tuple

from dbc_model import Message, Network, Signal

IGNORED_NODES = {"Vector__XXX", ""}


@dataclass(frozen=True)
class Issue:
    level: str                   # "error" / "warning"
    code: str
    message: str
    frame_id: Optional[int] = None
    signal_name: str = ""


def signal_bit_indices(sig: Signal) -> Iterator[int]:
    """按 DBC 字节序展开信号占用的绝对 bit 序号（字节内 LSB=0）。"""
    if sig.start_bit < 0 or sig.length <= 0:
        return
    if sig.byte_order == 1:      # Intel / 小端：从 LSB 向高位递增
        for i in range(sig.length):
            yield sig.start_bit + i
    else:                        # Motorola / 大端：从 MSB 向低位递减，跨字节回到 bit 7
        byte, bit = divmod(sig.start_bit, 8)
        for _ in range(sig.length):
            yield byte * 8 + bit
            bit -= 1
            if bit < 0:
                bit = 7
                byte += 1


def _msg_label(msg: Message) -> str:
    return f"0x{msg.can_id:X} {msg.name}"


def _check_message(msg: Message, issues: List[Issue]) -> None:
    label = _msg_label(msg)
    limit = 0x1FFFFFFF if msg.is_extended else 0x7FF
    if msg.can_id > limit:
        issues.append(Issue("error", "ID_RANGE",
                            f"报文 {label} 的 CAN ID 超出{'扩展帧' if msg.is_extended else '标准帧'}上限 0x{limit:X}",
                            msg.frame_id))
    if msg.dlc < 0 or msg.dlc > 64:
        issues.append(Issue("error", "DLC_RANGE", f"报文 {label} 的 DLC={msg.dlc} 超出 0~64", msg.frame_id))

    seen_names: Set[str] = set()
    bit_owner: Dict[int, List[str]] = {}
    mux_masters: List[str] = []
    mux_slaves: List[str] = []
    max_bits = max(msg.dlc, 0) * 8

    for sig in msg.signals:
        if sig.name in seen_names:
            issues.append(Issue("error", "DUP_SIG_NAME", f"报文 {label} 中信号名 {sig.name} 重复",
                                msg.frame_id, sig.name))
        seen_names.add(sig.name)

        if sig.start_bit < 0 or sig.length <= 0:
            issues.append(Issue("error", "BIT_RANGE",
                                f"信号 {label}.{sig.name} 起始位 {sig.start_bit} 或长度 {sig.length} 非法",
                                msg.frame_id, sig.name))
            continue
        if max_bits and sig.start_bit + sig.length > max_bits:
            issues.append(Issue("error", "BIT_OVERFLOW",
                                f"信号 {label}.{sig.name} 位范围 {sig.start_bit}+{sig.length} 超出 DLC={msg.dlc} ({max_bits} bit)",
                                msg.frame_id, sig.name))
        for bit in signal_bit_indices(sig):
            bit_owner.setdefault(bit, []).append(sig.name)

        if sig.factor == 0:
            issues.append(Issue("warning", "ZERO_FACTOR",
                                f"信号 {label}.{sig.name} 的 Factor 为 0", msg.frame_id, sig.name))
        if sig.minimum > sig.maximum:
            issues.append(Issue("warning", "RANGE_INVERTED",
                                f"信号 {label}.{sig.name} 的最小值 {sig.minimum} 大于最大值 {sig.maximum}",
                                msg.frame_id, sig.name))
        if any(k < 0 for k in sig.value_table) and not sig.is_signed:
            issues.append(Issue("warning", "VALTABLE_NEGATIVE",
                                f"无符号信号 {label}.{sig.name} 的值表包含负键",
                                msg.frame_id, sig.name))

        if sig.multiplexer == "M":
            mux_masters.append(sig.name)
        elif sig.multiplexer.startswith("m"):
            mux_slaves.append(sig.name)

    pairs: Set[Tuple[str, str]] = set()
    for bit, owners in bit_owner.items():
        if len(owners) > 1:
            for i, a in enumerate(owners):
                for b in owners[i + 1:]:
                    pair = (a, b) if a < b else (b, a)
                    if pair in pairs:
                        continue
                    pairs.add(pair)
                    issues.append(Issue("error", "BIT_OVERLAP",
                                        f"信号 {label}.{pair[0]} 与 {pair[1]} 在 bit {bit} 重叠",
                                        msg.frame_id, pair[0]))

    if len(mux_masters) > 1:
        issues.append(Issue("error", "MUX_MULTI_MASTER",
                            f"报文 {label} 存在多个复用主信号：{', '.join(mux_masters)}", msg.frame_id))
    if mux_slaves and not mux_masters:
        issues.append(Issue("warning", "MUX_NO_MASTER",
                            f"报文 {label} 有复用从信号但没有 M 主信号", msg.frame_id))


def validate_network(net: Network) -> List[Issue]:
    issues: List[Issue] = []
    by_id: Dict[int, List[Message]] = {}
    by_name: Dict[str, List[Message]] = {}
    for msg in net.messages:
        by_id.setdefault(msg.frame_id, []).append(msg)
        by_name.setdefault(msg.name, []).append(msg)
        _check_message(msg, issues)

    for frame_id, group in by_id.items():
        if len(group) > 1:
            issues.append(Issue("error", "DUP_ID",
                                f"CAN ID 0x{group[0].can_id:X} 被 {len(group)} 条报文重复使用："
                                f"{', '.join(m.name for m in group)}", frame_id))
    for name, group in by_name.items():
        if len(group) > 1:
            issues.append(Issue("error", "DUP_MSG_NAME",
                                f"报文名 {name} 重复出现 {len(group)} 次："
                                f"{', '.join('0x%X' % m.can_id for m in group)}"))

    known = set(net.nodes) | IGNORED_NODES
    for msg in net.messages:
        for node in [msg.transmitter] + msg.senders:
            if node not in known:
                issues.append(Issue("warning", "UNKNOWN_NODE",
                                    f"报文 {_msg_label(msg)} 引用了未登记的节点 {node}", msg.frame_id))
        for sig in msg.signals:
            for node in sig.receivers:
                if node not in known:
                    issues.append(Issue("warning", "UNKNOWN_NODE",
                                        f"信号 {_msg_label(msg)}.{sig.name} 引用了未登记的节点 {node}",
                                        msg.frame_id, sig.name))
    return issues

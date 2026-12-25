"""撤销 / 重做栈（基于网络快照，覆盖所有编辑操作）。"""
from __future__ import annotations

from typing import List, Optional, Tuple

from dbc_model import Network


class UndoManager:
    def __init__(self, limit: int = 60) -> None:
        self.limit = limit
        self._stack: List[Tuple[Network, str]] = []
        self._index = -1

    def reset(self, net: Network, label: str = "初始状态") -> None:
        self._stack = [(net.clone(), label)]
        self._index = 0

    def push(self, net: Network, label: str) -> None:
        if self._index < len(self._stack) - 1:
            self._stack = self._stack[: self._index + 1]
        self._stack.append((net.clone(), label))
        if len(self._stack) > self.limit:
            self._stack.pop(0)
        self._index = len(self._stack) - 1

    @property
    def can_undo(self) -> bool:
        return self._index > 0

    @property
    def can_redo(self) -> bool:
        return 0 <= self._index < len(self._stack) - 1

    def undo(self) -> Optional[Tuple[Network, str]]:
        if not self.can_undo:
            return None
        self._index -= 1
        net, label = self._stack[self._index]
        return net.clone(), label

    def redo(self) -> Optional[Tuple[Network, str]]:
        if not self.can_redo:
            return None
        self._index += 1
        net, label = self._stack[self._index]
        return net.clone(), label

    def undo_label(self) -> str:
        return self._stack[self._index][1] if self._index >= 0 else ""

    def redo_label(self) -> str:
        return self._stack[self._index + 1][1] if self.can_redo else ""

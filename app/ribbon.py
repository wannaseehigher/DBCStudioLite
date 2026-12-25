"""轻量 Ribbon 风格工具栏（PyQt5 自绘，无外部资源依赖）。"""
from __future__ import annotations

from typing import Callable, Dict, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import (
    QApplication, QButtonGroup, QHBoxLayout, QPushButton, QSizePolicy,
    QStyle, QToolButton, QVBoxLayout, QWidget,
)


class RibbonGroup(QWidget):
    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.title = title
        self._buttons: Dict[str, QToolButton] = {}
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(8, 2, 8, 2)
        self._layout.setSpacing(4)

    def add_action(
        self, key: str, text: str, callback: Callable[[], None],
        tooltip: str = "", standard_icon=None, large: bool = True,
    ) -> QToolButton:
        btn = QToolButton(self)
        btn.setText(text)
        btn.setToolTip(tooltip or text)
        btn.setObjectName(key)
        if standard_icon is not None:
            btn.setIcon(QApplication.style().standardIcon(standard_icon))
            btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            btn.setIconSize(self._icon_size(large))
        else:
            btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        btn.setMinimumWidth(66 if large else 56)
        btn.setMinimumHeight(52 if large else 30)
        btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(callback)
        self._layout.addWidget(btn)
        self._buttons[key] = btn
        return btn

    @staticmethod
    def _icon_size(large: bool):
        from PyQt5.QtCore import QSize
        return QSize(24, 24) if large else QSize(16, 16)

    def button(self, key: str) -> Optional[QToolButton]:
        return self._buttons.get(key)


class RibbonGroupCaption(QWidget):
    """Ribbon 分组底部标题。"""
    def __init__(self, text: str, parent: Optional[QWidget] = None) -> None:
        from PyQt5.QtWidgets import QLabel as _QLabel
        super().__init__(parent)
        self._inner = _QLabel(text, self)
        self._inner.setAlignment(Qt.AlignCenter)
        font = QFont()
        font.setPointSize(8)
        self._inner.setFont(font)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._inner)
        self.setFixedHeight(18)


class RibbonTab(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.groups: list[RibbonGroup] = []
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(4, 4, 4, 4)
        self._layout.setSpacing(6)
        self._layout.addStretch(1)

    def add_group(self, title: str) -> RibbonGroup:
        wrapper = QWidget(self)
        wrapper.setStyleSheet(
            "QWidget#RibbonGroupWrapper { border: 1px solid #d0d7de; border-radius: 4px; "
            "background: #fafbfc; }"
        )
        wrapper.setObjectName("RibbonGroupWrapper")
        lay = QVBoxLayout(wrapper)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        group = RibbonGroup(title, wrapper)
        lay.addWidget(group)
        lay.addWidget(RibbonGroupCaption(title, wrapper))
        self._layout.insertWidget(self._layout.count() - 1, wrapper)
        self.groups.append(group)
        return group

    def button(self, key: str) -> Optional[QToolButton]:
        for group in self.groups:
            btn = group.button(key)
            if btn is not None:
                return btn
        return None


class RibbonBar(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.tabs: list[RibbonTab] = []
        self._buttons: Dict[str, QToolButton] = {}
        self._tab_group = QButtonGroup(self)
        self._tab_group.setExclusive(True)
        self.setObjectName("RibbonBar")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._tab_bar = QWidget(self)
        self._tab_bar.setObjectName("RibbonTabBar")
        self._tab_bar.setStyleSheet(
            "QWidget#RibbonTabBar { background: #e8eef5; border-bottom: 1px solid #c8d2de; }"
        )
        self._tab_layout = QHBoxLayout(self._tab_bar)
        self._tab_layout.setContentsMargins(8, 2, 8, 0)
        self._tab_layout.setSpacing(2)
        self._tab_layout.addStretch(1)
        outer.addWidget(self._tab_bar)

        self._stack = QWidget(self)
        self._stack.setStyleSheet("QWidget { background: #ffffff; border-bottom: 1px solid #c8d2de; }")
        self._stack_layout = QHBoxLayout(self._stack)
        self._stack_layout.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._stack)

    def add_tab(self, name: str) -> RibbonTab:
        btn = QPushButton(name, self._tab_bar)
        btn.setCheckable(True)
        btn.setFlat(True)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setStyleSheet(
            "QPushButton { padding: 5px 14px; border: none; border-radius: 3px 3px 0 0; "
            "color: #334155; font-weight: 500; }"
            "QPushButton:checked { background: #ffffff; color: #0f4c81; font-weight: 600; }"
            "QPushButton:hover:!checked { background: #dce6f2; }"
        )
        index = len(self.tabs)
        btn.clicked.connect(lambda: self.set_current_tab(index))
        self._tab_group.addButton(btn)
        self._tab_layout.insertWidget(self._tab_layout.count() - 1, btn)

        tab = RibbonTab(self._stack)
        self._stack_layout.addWidget(tab)
        tab.setVisible(False)
        self.tabs.append(tab)
        if index == 0:
            btn.setChecked(True)
            tab.setVisible(True)
        return tab

    def set_current_tab(self, index: int) -> None:
        for i, tab in enumerate(self.tabs):
            tab.setVisible(i == index)
        for i, btn in enumerate(self._tab_group.buttons()):
            btn.setChecked(i == index)

    def register(self, key: str, button: QToolButton) -> QToolButton:
        self._buttons[key] = button
        return button

    def button(self, key: str) -> Optional[QToolButton]:
        return self._buttons.get(key)

    def set_enabled(self, key: str, enabled: bool) -> None:
        btn = self._buttons.get(key)
        if btn is not None:
            btn.setEnabled(enabled)

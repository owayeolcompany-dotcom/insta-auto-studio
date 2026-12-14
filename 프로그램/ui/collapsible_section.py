"""세부 화면 간소화를 위한 접이식(기본 접힘) 섹션 위젯."""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QPushButton, QVBoxLayout, QWidget


class CollapsibleSection(QWidget):
    """클릭할 때만 펼쳐지는 깔끔한 접이식 컨테이너."""

    def __init__(self, title: str, expanded: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._title = title
        self._expanded = expanded

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        self.btn_toggle = QPushButton()
        self.btn_toggle.setStyleSheet(
            "QPushButton { background-color: #EEF2FF; color: #4338CA; "
            "border: 1px solid #C7D2FE; border-radius: 8px; "
            "padding: 6px 12px; text-align: left; font-weight: bold; }"
            "QPushButton:hover { background-color: #E0E7FF; }"
        )
        self.btn_toggle.clicked.connect(self.toggle)
        root.addWidget(self.btn_toggle)

        self.body = QFrame()
        self.body.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; }"
        )
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(10, 10, 10, 10)
        self.body_layout.setSpacing(6)
        root.addWidget(self.body)

        self.set_expanded(expanded)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self.body.setVisible(expanded)
        arrow = "▲ 접기" if expanded else "▼ 펼치기"
        self.btn_toggle.setText(f"{self._title}  ({arrow})")

    def toggle(self) -> None:
        self.set_expanded(not self._expanded)

    def add_widget(self, widget: QWidget) -> None:
        self.body_layout.addWidget(widget)

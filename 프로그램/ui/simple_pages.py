"""단순화한 화면 묶음: 완성본 목록 · 올리기(폰 연결→올리기→예약) · 설정(연결·기록·쿠키).

40~60대 사용자가 쓰므로 글씨는 크게, 화면마다 할 일은 위에서 아래로 한 줄씩.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

TAB_STYLE = ("QTabBar::tab{font-size:18px;font-weight:bold;padding:12px 26px;margin-right:6px;"
             "border:1px solid #D6D9E8;border-bottom:none;border-top-left-radius:10px;border-top-right-radius:10px;"
             "background:#EEF0F8;color:#3A3F58}"
             "QTabBar::tab:selected{background:#4F46E5;color:#FFFFFF}"
             "QTabWidget::pane{border:1px solid #D6D9E8;border-radius:10px;top:-1px;background:#FFFFFF}")


def _title(text: str, sub: str = "") -> QWidget:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(4, 0, 0, 8)
    lay.setSpacing(2)
    t = QLabel(text)
    t.setStyleSheet("font-size:28px;font-weight:800;color:#1A1C2E")
    lay.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setStyleSheet("font-size:18px;color:#4B5068")
        lay.addWidget(s)
    return box


class TabbedPage(QWidget):
    """여러 기존 화면을 큰 탭 하나로 묶는다. 순서대로 1·2·3 이름을 붙인다."""

    def __init__(self, title: str, sub: str, tabs: list[tuple[str, QWidget]]):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        lay.setSpacing(8)
        lay.addWidget(_title(title, sub))
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(TAB_STYLE)
        self.tabs.setDocumentMode(False)
        for name, widget in tabs:
            self.tabs.addTab(widget, name)
        lay.addWidget(self.tabs, 1)


def finished_folders(limit: int = 40) -> list[tuple[str, Path]]:
    """완성한 캐러셀(제목, 완성 폴더). 최근 것이 위."""
    from core.storage import read_used_topics_rows

    seen: set[str] = set()
    out: list[tuple[str, Path]] = []
    for cols in reversed(read_used_topics_rows()):
        if len(cols) < 6:
            continue
        folder = Path(cols[5]) if cols[5] not in ("", "-") else None
        if folder is None or str(folder) in seen or not folder.is_dir():
            continue
        seen.add(str(folder))
        title = cols[6] if len(cols) > 6 and cols[6] not in ("", "-") else cols[3]
        out.append((f"{cols[0]} · {title}", folder))
        if len(out) >= limit:
            break
    return out


class LibraryPage(QWidget):
    """📁 완성본: 만든 캐러셀을 그림으로 보고, 폴더를 열거나 바로 올리러 간다."""

    def __init__(self, go_upload=None):
        super().__init__()
        self.go_upload = go_upload
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 14)
        top = QHBoxLayout()
        top.addWidget(_title("완성본", "만든 캐러셀이 최근 순서로 나옵니다."), 1)
        again = QPushButton("새로 고침")
        again.setStyleSheet("font-size:17px;padding:10px 18px")
        again.clicked.connect(self.refresh)
        top.addWidget(again, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        lay.addWidget(self.scroll, 1)
        self.refresh()

    def showEvent(self, event):  # noqa: N802
        self.refresh()
        super().showEvent(event)

    def refresh(self):
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setSpacing(10)
        items = finished_folders()
        if not items:
            empty = QLabel("아직 완성한 캐러셀이 없어요. 왼쪽 [✨ 만들기]에서 만들어 보세요.")
            empty.setStyleSheet("font-size:19px;color:#4B5068;padding:30px")
            col.addWidget(empty)
        for title, folder in items:
            col.addWidget(self._row(title, folder))
        col.addStretch(1)
        self.scroll.setWidget(holder)

    def _row(self, title: str, folder: Path) -> QWidget:
        from ui.folder_opener import open_folder_in_ui

        card = QFrame()
        card.setStyleSheet("QFrame{background:#FFFFFF;border:1px solid #E1E3EF;border-radius:14px}"
                           "QLabel{border:none;background:transparent}")
        row = QHBoxLayout(card)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(16)
        thumb = QLabel()
        sheet = folder / "전체_미리보기_시트.jpg"
        first = folder / "01.jpg"
        pic = sheet if sheet.is_file() else first
        if pic.is_file():
            thumb.setPixmap(QPixmap(str(pic)).scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        thumb.setFixedSize(150, 150)
        row.addWidget(thumb)
        info = QVBoxLayout()
        name = QLabel(title)
        name.setWordWrap(True)
        name.setStyleSheet("font-size:19px;font-weight:bold;color:#1A1C2E")
        cards = len(list(folder.glob("[0-9][0-9].jpg")))
        videos = len(list(folder.glob("*_영상.mp4")))
        meta = QLabel(f"카드 {cards}장" + (f" · 곡 장 영상 {videos}개" if videos else ""))
        meta.setStyleSheet("font-size:16px;color:#4B5068")
        info.addWidget(name)
        info.addWidget(meta)
        info.addStretch(1)
        row.addLayout(info, 1)
        open_btn = QPushButton("폴더 열기")
        open_btn.setStyleSheet("font-size:17px;padding:12px 20px")
        open_btn.clicked.connect(lambda _=False, f=folder: open_folder_in_ui(f, self))
        row.addWidget(open_btn)
        if self.go_upload is not None:
            up = QPushButton("올리러 가기 →")
            up.setStyleSheet("font-size:17px;font-weight:bold;padding:12px 20px;background:#4F46E5;color:#FFFFFF;border-radius:10px")
            up.clicked.connect(lambda _=False: self.go_upload())
            row.addWidget(up)
        return card

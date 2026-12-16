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
            up.clicked.connect(lambda _=False, f=folder: self.go_upload(f))
            row.addWidget(up)
        return card


def _step_box(number: str, title: str) -> tuple[QFrame, QVBoxLayout]:
    box = QFrame()
    box.setStyleSheet("QFrame#step{background:#FFFFFF;border:1px solid #E1E3EF;border-radius:14px}"
                      "QLabel{border:none;background:transparent}")
    box.setObjectName("step")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(18, 14, 18, 14)
    lay.setSpacing(10)
    head = QLabel(f"{number}  {title}")
    head.setStyleSheet("font-size:22px;font-weight:800;color:#1A1C2E")
    lay.addWidget(head)
    return box, lay


BIG = "font-size:19px;font-weight:bold;padding:14px 24px;border-radius:10px;background:#4F46E5;color:#FFFFFF"
SMALL = "font-size:16px;padding:10px 16px"


class PublishSimple(QWidget):
    """📱 올리기 첫 화면: ① 폰 연결 → ② 올릴 완성본 → ③ 올리기. 실제 일은 기존 연결·업로드 화면이 한다."""

    def __init__(self, devices, upload, show_detail=None):
        super().__init__()
        from PySide6.QtWidgets import QCheckBox, QComboBox, QProgressBar, QTextEdit

        self.devices = devices
        self.upload = upload
        self.show_detail = show_detail or (lambda _key: None)
        self._watched = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(14)

        # ① 폰 연결
        box, col = _step_box("①", "폰 연결")
        row = QHBoxLayout()
        self.lbl_phone = QLabel("")
        self.lbl_phone.setWordWrap(True)
        row.addWidget(self.lbl_phone, 1)
        self.btn_connect = QPushButton("폰 자동 연결")
        self.btn_connect.setStyleSheet(BIG)
        self.btn_connect.clicked.connect(self.on_connect)
        row.addWidget(self.btn_connect)
        more = QPushButton("자세한 연결 설정")
        more.setStyleSheet(SMALL)
        more.clicked.connect(lambda _=False: self.show_detail("devices"))
        row.addWidget(more)
        col.addLayout(row)
        self.cmb_phone = QComboBox()
        self.cmb_phone.setStyleSheet("font-size:18px;padding:6px")
        self.lbl_which = QLabel("어느 폰(계정)으로 올릴까요?")
        self.lbl_which.setStyleSheet("font-size:17px;color:#4B5068")
        col.addWidget(self.lbl_which)
        col.addWidget(self.cmb_phone)
        lay.addWidget(box)

        # ② 올릴 완성본
        box, col = _step_box("②", "올릴 완성본")
        row = QHBoxLayout()
        row.setSpacing(16)
        self.thumb = QLabel()
        self.thumb.setFixedSize(130, 130)
        row.addWidget(self.thumb)
        right = QVBoxLayout()
        self.cmb_folder = QComboBox()
        self.cmb_folder.setStyleSheet("font-size:18px;padding:6px")
        self.cmb_folder.currentIndexChanged.connect(self._folder_changed)
        self.lbl_folder = QLabel("")
        self.lbl_folder.setWordWrap(True)
        self.lbl_folder.setStyleSheet("font-size:17px;color:#4B5068")
        right.addWidget(self.cmb_folder)
        right.addWidget(self.lbl_folder)
        right.addStretch(1)
        row.addLayout(right, 1)
        col.addLayout(row)
        lay.addWidget(box)

        # ③ 올리기
        box, col = _step_box("③", "올리기")
        cap = QLabel("게시물 설명글 (완성본에 있던 글을 넣어 두었어요. 고쳐도 됩니다)")
        cap.setStyleSheet("font-size:17px;color:#4B5068")
        col.addWidget(cap)
        self.ed_caption = QTextEdit()
        self.ed_caption.setStyleSheet("font-size:18px")
        self.ed_caption.setFixedHeight(110)
        col.addWidget(self.ed_caption)
        self.chk_practice = QCheckBox("연습으로만 해 보기 (폰을 움직이지 않아요)")
        self.chk_practice.setStyleSheet("QCheckBox{font-size:18px}QCheckBox::indicator{width:24px;height:24px}")
        self.chk_practice.setChecked(bool(self.upload.chk_dry.isChecked()))
        col.addWidget(self.chk_practice)
        note = QLabel("사진을 폰으로 보내고 인스타 게시물 준비까지 자동으로 합니다. "
                      "마지막 [공유] 버튼은 폰에서 직접 눌러 주세요.")
        note.setWordWrap(True)
        note.setStyleSheet("font-size:17px;color:#4B5068")
        col.addWidget(note)
        row = QHBoxLayout()
        self.btn_go = QPushButton("📱  폰으로 보내서 올리기")
        self.btn_go.setStyleSheet(BIG.replace("19px", "21px"))
        self.btn_go.clicked.connect(self.on_go)
        self.btn_next = QPushButton("다음 단계 진행")
        self.btn_next.setStyleSheet(SMALL)
        self.btn_next.setEnabled(False)
        self.btn_next.hide()
        self.btn_next.clicked.connect(self.upload.on_approve_step)
        self.btn_stop = QPushButton("멈추기")
        self.btn_stop.setStyleSheet(SMALL)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.upload.on_stop)
        row.addWidget(self.btn_go, 1)
        row.addWidget(self.btn_next)
        row.addWidget(self.btn_stop)
        col.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setFixedHeight(26)
        self.bar.hide()
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("font-size:18px;color:#1A1C2E")
        col.addWidget(self.bar)
        col.addWidget(self.lbl_status)
        lay.addWidget(box)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        for text, key in (("⏰ 예약해서 올리기", "scheduler"), ("업로드 자세히 (여러 계정 대기열)", "upload_detail")):
            b = QPushButton(text)
            b.setStyleSheet(SMALL)
            b.clicked.connect(lambda _=False, k=key: self.show_detail(k))
            bottom.addWidget(b)
        lay.addLayout(bottom)
        lay.addStretch(1)

        devices.devices_updated.connect(self.refresh_phones)
        self.refresh()

    # ---- 화면 갱신 ----
    def showEvent(self, event):  # noqa: N802
        self.refresh()
        super().showEvent(event)

    def refresh(self) -> None:
        self.refresh_phones()
        self.refresh_folders()

    def connected_count(self) -> int:
        table = self.devices.table
        n = 0
        for r in range(table.rowCount()):
            item = table.item(r, 2)
            if item is not None and item.text().startswith("연결됨"):
                n += 1
        return n

    def refresh_phones(self) -> None:
        n = self.connected_count()
        if n:
            self.lbl_phone.setText(f"✓ 폰 {n}대 연결됨")
            self.lbl_phone.setStyleSheet("font-size:20px;font-weight:bold;color:#047857")
        else:
            self.lbl_phone.setText("연결된 폰이 없어요. 폰과 컴퓨터를 같은 와이파이에 두고 [폰 자동 연결]을 눌러 주세요.")
            self.lbl_phone.setStyleSheet("font-size:18px;color:#92400E")
        self.upload.refresh_lists()
        keep = self.cmb_phone.currentData()
        self.cmb_phone.blockSignals(True)
        self.cmb_phone.clear()
        for i in range(self.upload.cmb_device.count()):
            self.cmb_phone.addItem(self.upload.cmb_device.itemText(i), self.upload.cmb_device.itemData(i))
        if keep is not None:
            idx = self.cmb_phone.findData(keep)
            if idx >= 0:
                self.cmb_phone.setCurrentIndex(idx)
        self.cmb_phone.blockSignals(False)
        many = self.cmb_phone.count() > 1
        self.cmb_phone.setVisible(many)
        self.lbl_which.setVisible(many)

    def refresh_folders(self, want: str | None = None) -> None:
        from core.storage import is_folder_already_uploaded

        want = want or self.cmb_folder.currentData()
        self.cmb_folder.blockSignals(True)
        self.cmb_folder.clear()
        for title, folder in finished_folders():
            mark = "  ✓ 이미 올림" if is_folder_already_uploaded(folder.name) else ""
            self.cmb_folder.addItem(title + mark, str(folder))
        if want:
            idx = self.cmb_folder.findData(str(want))
            if idx < 0 and Path(str(want)).is_dir():
                self.cmb_folder.insertItem(0, Path(str(want)).name, str(want))
                idx = 0
            if idx >= 0:
                self.cmb_folder.setCurrentIndex(idx)
        self.cmb_folder.blockSignals(False)
        self._folder_changed()

    def choose(self, folder) -> None:
        """완성본 화면이나 만들기 화면에서 고른 폴더를 ②에 바로 넣는다."""
        self.refresh_folders(str(folder))

    def _folder_changed(self, *_):
        data = self.cmb_folder.currentData()
        self.thumb.clear()
        if not data:
            self.lbl_folder.setText("아직 완성본이 없어요. 왼쪽 [✨ 만들기]에서 먼저 만들어 주세요.")
            self.btn_go.setEnabled(False)
            self.ed_caption.setPlainText("")
            return
        folder = Path(data)
        pic = folder / "전체_미리보기_시트.jpg"
        if not pic.is_file():
            pic = folder / "01.jpg"
        if pic.is_file():
            self.thumb.setPixmap(QPixmap(str(pic)).scaled(130, 130, Qt.AspectRatioMode.KeepAspectRatio,
                                                          Qt.TransformationMode.SmoothTransformation))
        cards = len(list(folder.glob("[0-9][0-9].jpg")))
        self.lbl_folder.setText(f"카드 {cards}장이 폰으로 갑니다.")
        cap = folder / "caption.txt"
        self.ed_caption.setPlainText(cap.read_text(encoding="utf8").strip() if cap.is_file()
                                     else self.upload.ed_caption.text())
        self.btn_go.setEnabled(self.upload.worker is None or not self.upload.worker.isRunning())

    # ---- 동작 ----
    def on_connect(self) -> None:
        self.lbl_phone.setText("폰을 찾는 중이에요… (최대 1분)")
        self.lbl_phone.setStyleSheet("font-size:18px;color:#334155")
        self.devices.start_auto_connect_async(silent_if_none=False)

    def on_go(self) -> None:
        up = self.upload
        folder = self.cmb_folder.currentData()
        if not folder:
            return
        up.refresh_lists()
        phone = self.cmb_phone.currentData()
        if phone is not None:
            idx = up.cmb_device.findData(phone)
            if idx >= 0:
                up.cmb_device.setCurrentIndex(idx)
        idx = up.cmb_folder.findData(str(folder))
        if idx < 0:
            up.cmb_folder.addItem(Path(folder).name, str(folder))
            idx = up.cmb_folder.count() - 1
        up.cmb_folder.setCurrentIndex(idx)
        up.ed_caption.setText(self.ed_caption.toPlainText().strip())
        up.chk_dry.setChecked(self.chk_practice.isChecked())
        up.chk_practice.setChecked(True)  # 마지막 공유는 사람이 폰에서
        up.chk_step.setChecked(False)
        up.on_clear_queue()
        up.on_add_job()
        if not up.jobs:
            return  # 이미 올린 폴더 등: 기존 화면이 이유를 알려 준다
        up.on_start_upload()
        w = up.worker
        if w is None:
            return
        self._watched = w
        w.progress_signal.connect(self._progress)
        w.step_confirm_signal.connect(self._confirm)
        w.finished_signal.connect(self._finished)
        self.btn_go.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.bar.setValue(5)
        self.bar.show()
        self.lbl_status.setStyleSheet("font-size:18px;color:#1A1C2E")
        self.lbl_status.setText("폰으로 사진을 보내는 중…")

    def _progress(self, _step: int, percent: int, text: str) -> None:
        self.bar.setValue(max(0, min(100, int(percent))))
        self.lbl_status.setText(text)

    def _confirm(self, msg: str) -> None:
        self.lbl_status.setText(f"{msg}\n폰 화면을 확인하고 [다음 단계 진행]을 눌러 주세요.")
        self.btn_next.setEnabled(True)
        self.btn_next.show()

    def _finished(self, ok: bool, msg: str) -> None:
        self.btn_stop.setEnabled(False)
        self.btn_next.setEnabled(False)
        self.btn_next.hide()
        self.btn_go.setEnabled(True)
        self.bar.setValue(100 if ok else self.bar.value())
        if ok:
            done = ("✓ 연습이 끝났어요. 실제로 올리려면 [연습으로만 해 보기]를 끄고 다시 눌러 주세요."
                    if self.chk_practice.isChecked() else "✓ 다 됐어요. 폰에서 마지막 [공유]를 눌러 주세요.")
            self.lbl_status.setText(f"{done}\n{msg}")
            self.lbl_status.setStyleSheet("font-size:18px;font-weight:bold;color:#047857")
        else:
            self.lbl_status.setText(f"✕ 멈췄어요: {msg}")
            self.lbl_status.setStyleSheet("font-size:18px;font-weight:bold;color:#B91C1C")
        self.refresh_folders()

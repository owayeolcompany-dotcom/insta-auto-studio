"""칼카피 채널 화면: 즐겨찾기 3칸 + 미리보기.

칸마다 따라 하고 싶은 채널의 캐러셀 화면(캡처 이미지 또는 링크)을 넣고 [분석하기]를 누르면
AI가 템플릿·패턴을 뽑아 저장하고, 오른쪽에 그 템플릿으로 그린 미리보기를 보여 준다.
[캐러셀 기본으로 쓰기]를 누르면 다음 캐러셀부터 그 템플릿으로 만든다.
"""
from __future__ import annotations

from pathlib import Path

from PIL.ImageQt import ImageQt
from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from core import kalcopy_channels as kc

PRIMARY = ("QPushButton{background:#5046df;color:white;border:0;border-radius:8px;padding:9px 16px;font-weight:bold}"
           "QPushButton:hover{background:#3932b8} QPushButton:disabled{background:#a2acc9}")
PLAIN = ("QPushButton{background:white;color:#314269;border:1px solid #d1d9ee;border-radius:8px;padding:8px 13px}"
         "QPushButton:hover{background:#eeedff} QPushButton:disabled{color:#a2acc9}")


class _Job(QThread):
    def __init__(self, fn, parent):
        super().__init__(parent)
        self.fn = fn
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self.fn()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


def _pixmap(img, width: int) -> QPixmap:
    pm = QPixmap.fromImage(ImageQt(img.convert("RGBA")))
    return pm.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)


class SlotCard(QFrame):
    changed = Signal()

    def __init__(self, slot: str, number: int):
        super().__init__()
        self.slot = slot
        self.job: _Job | None = None
        self.setAcceptDrops(True)
        self.setObjectName("KalcopySlot")
        self.setStyleSheet("#KalcopySlot{background:white;border:1px solid #dce2f1;border-radius:12px}")
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(16)

        left = QVBoxLayout()
        left.setSpacing(8)
        head = QHBoxLayout()
        title = QLabel(f"⭐ 즐겨찾기 {number}")
        title.setStyleSheet("font-size:16px;font-weight:bold;color:#192448")
        head.addWidget(title)
        self.badge = QLabel("")
        self.badge.setStyleSheet("color:#4b43d7;font-weight:bold")
        head.addWidget(self.badge, 1)
        left.addLayout(head)

        self.name = QLineEdit()
        self.name.setPlaceholderText("채널 이름 (내가 알아볼 이름) · 예: 경제 썰 채널")
        left.addWidget(self.name)
        self.account = QLineEdit()
        self.account.setPlaceholderText("내 인스타 계정 이름 (카드 왼쪽 위 이름표에 들어감)")
        left.addWidget(self.account)
        self.name.editingFinished.connect(self._save_names)
        self.account.editingFinished.connect(self._save_names)

        add = QHBoxLayout()
        self.btn_files = QPushButton("캡처 이미지 넣기")
        self.btn_files.setStyleSheet(PLAIN)
        self.btn_files.clicked.connect(self.pick_files)
        add.addWidget(self.btn_files)
        self.link = QLineEdit()
        self.link.setPlaceholderText("또는 채널·게시물 링크")
        add.addWidget(self.link, 1)
        self.btn_link = QPushButton("링크로 가져오기")
        self.btn_link.setStyleSheet(PLAIN)
        self.btn_link.clicked.connect(self.fetch_link)
        add.addWidget(self.btn_link)
        left.addLayout(add)

        self.refs = QLabel("")
        self.refs.setStyleSheet("color:#505f81")
        self.refs.setWordWrap(True)
        left.addWidget(self.refs)
        self.thumbs = QHBoxLayout()
        self.thumbs.setSpacing(4)
        left.addLayout(self.thumbs)

        acts = QHBoxLayout()
        self.btn_analyze = QPushButton("분석하기")
        self.btn_analyze.setStyleSheet(PRIMARY)
        self.btn_analyze.clicked.connect(self.analyze)
        acts.addWidget(self.btn_analyze)
        self.btn_use = QPushButton("캐러셀 기본으로 쓰기")
        self.btn_use.setStyleSheet(PRIMARY)
        self.btn_use.clicked.connect(self.toggle_use)
        acts.addWidget(self.btn_use)
        acts.addStretch(1)
        self.btn_clear = QPushButton("비우기")
        self.btn_clear.setStyleSheet(PLAIN)
        self.btn_clear.clicked.connect(self.clear)
        acts.addWidget(self.btn_clear)
        left.addLayout(acts)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#505f81")
        left.addWidget(self.status)
        left.addStretch(1)
        row.addLayout(left, 1)

        right = QVBoxLayout()
        cap = QLabel("미리보기 · 표지 / 본문 / 본문")
        cap.setStyleSheet("color:#505f81;font-weight:bold")
        right.addWidget(cap)
        self.preview = QLabel("분석하면 이 템플릿으로 그린\n미리보기가 여기에 나옵니다.")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(560, 300)
        self.preview.setStyleSheet("background:#f1f4fb;border-radius:10px;color:#7b86a6")
        right.addWidget(self.preview)
        right.addStretch(1)
        row.addLayout(right)
        self.refresh()

    # -------------------------------------------------------------- 상태 표시
    def refresh(self):
        e = kc.entry(self.slot)
        if not self.name.hasFocus():
            self.name.setText(e.get("name", "") if e.get("name") != self.slot else "")
        if not self.account.hasFocus():
            self.account.setText(e.get("account", ""))
        refs = kc.ref_images(self.slot)
        self.refs.setText(f"참고 화면 {len(refs)}장" + (" · 2장 이상 넣고 [분석하기]를 누르세요" if len(refs) < 2 else "")
                          + " · 이미지를 이 칸에 끌어다 놓아도 됩니다.")
        while self.thumbs.count():
            w = self.thumbs.takeAt(0).widget()
            if w:
                w.deleteLater()
        for p in refs[-8:]:
            lab = QLabel()
            lab.setPixmap(QPixmap(str(p)).scaled(46, 58, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self.thumbs.addWidget(lab)
        self.thumbs.addStretch(1)
        analyzed = kc.is_slot(self.slot)
        using = kc.current() == self.slot
        self.badge.setText(("✔ 캐러셀 기본으로 사용 중" if using else "분석 완료") if analyzed else "비어 있음" if not refs else "분석 전")
        self.btn_use.setEnabled(analyzed and not self.job)
        self.btn_use.setText("기본 사용 해제" if using else "캐러셀 기본으로 쓰기")
        self.btn_analyze.setEnabled(len(refs) >= 2 and not self.job)
        for b in (self.btn_files, self.btn_link, self.btn_clear):
            b.setEnabled(not self.job)
        if analyzed:
            if not self.job:
                self.status.setText(e.get("summary") or "")
            try:
                self.preview.setPixmap(_pixmap(kc.preview(self.slot), 560))
            except Exception as exc:
                self.preview.setText(f"미리보기를 그리지 못했습니다\n{exc}")
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("분석하면 이 템플릿으로 그린\n미리보기가 여기에 나옵니다.")

    def _save_names(self):
        e = kc.entry(self.slot)
        if e.get("spec"):
            e.update(name=self.name.text().strip() or self.slot, account=self.account.text().strip())
            kc.save(self.slot, e)
            self.refresh()

    # -------------------------------------------------------------- 참고 화면 넣기
    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        files = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        self._add(files)

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "참고할 캐러셀 캡처 고르기 (3~10장)", "",
                                                "이미지 (*.jpg *.jpeg *.png *.webp)")
        self._add(files)

    def _add(self, files):
        if not files:
            return
        got = kc.add_images(self.slot, files)
        self.status.setText(f"{len(got)}장을 넣었습니다." if got else "넣을 수 있는 이미지가 없습니다(너무 작거나 이미지가 아님).")
        self.refresh()

    def fetch_link(self):
        url = self.link.text().strip()
        if not url:
            self.status.setText("링크를 넣어 주세요.")
            return
        self._run(lambda: kc.collect_link(self.slot, url), "링크에서 이미지를 가져오는 중…",
                  lambda got: f"링크에서 {len(got)}장을 가져왔습니다. [분석하기]를 누르세요.")

    def analyze(self):
        name, account = self.name.text(), self.account.text()
        self._run(lambda: kc.analyze(self.slot, name, account), "AI가 참고 화면을 보고 템플릿을 분석하는 중… (1~2분)",
                  lambda e: "분석 완료 · " + (e.get("summary") or "미리보기를 확인하세요."))

    def _run(self, fn, waiting: str, done):
        if self.job:
            return
        self.job = _Job(fn, self)
        self.job.done_text = done
        self.job.finished.connect(self._finished)
        self.status.setText("⏳ " + waiting)
        self.job.start()
        self.refresh()
        self.changed.emit()

    @Slot()
    def _finished(self):
        job, self.job = self.job, None
        if job.error:
            self.status.setText("확인 필요 · " + job.error)
        else:
            self.status.setText(job.done_text(job.result))
        job.deleteLater()
        self.refresh()
        self.changed.emit()

    def toggle_use(self):
        try:
            kc.use("" if kc.current() == self.slot else self.slot)
        except ValueError as exc:
            self.status.setText(str(exc))
        self.changed.emit()

    def clear(self):
        if QMessageBox.question(self, "즐겨찾기 비우기", "이 칸의 참고 화면과 분석 결과를 지울까요?") != QMessageBox.StandardButton.Yes:
            return
        kc.clear(self.slot)
        self.name.clear()
        self.account.clear()
        self.link.clear()
        self.status.setText("비웠습니다.")
        self.changed.emit()


class KalcopyChannelsPage(QWidget):
    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(12)
        title = QLabel("⭐ 칼카피 채널 · 즐겨찾기 3개")
        title.setStyleSheet("font-size:20px;font-weight:bold;color:#192448")
        lay.addWidget(title)
        info = QLabel(
            "따라 하고 싶은 채널의 캐러셀 화면을 캡처해서 넣거나(표지 1장 + 본문 여러 장, 3~10장 권장) 링크를 넣고 [분석하기]를 누르세요. "
            "AI가 사진 위치·글 위치·색·강조 방식·이름표·장 번호 같은 템플릿과 말투·전개 패턴을 뽑아 저장합니다. "
            "그 채널의 글·사진·로고·계정 이름은 가져오지 않고, 내 소재와 실제 사진으로 새로 만듭니다. "
            "[캐러셀 기본으로 쓰기]를 누르면 [소재 골라 캐러셀 만들기]에서 그 템플릿으로 만들어지고, 설정 바꾸기의 디자인 목록에서도 고를 수 있습니다.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#3e4f78;background:#eef1ff;border-radius:8px;padding:10px")
        lay.addWidget(info)
        self.slots: list[SlotCard] = []
        for n, slot in enumerate(kc.SLOTS, 1):
            card = SlotCard(slot, n)
            card.changed.connect(self.refresh_all)
            self.slots.append(card)
            lay.addWidget(card)
        lay.addStretch(1)

    def refresh_all(self):
        for c in self.slots:
            c.refresh()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.refresh_all()

    def busy(self) -> bool:
        return any(c.job is not None for c in self.slots)

"""칼카피 채널 칸 (소재 골라 캐러셀 만들기 화면 안에 들어감).

맨 위 즐겨찾기 버튼 [기본 디자인] [⭐1] [⭐2] [⭐3] 으로 쓸 템플릿을 고르고,
소재 목록 아래 칸에 따라 할 채널 링크(또는 캡처)를 넣어 [가져와서 분석]을 누르면
선택한 즐겨찾기에 템플릿·패턴이 저장되고 미리보기가 나온다. [캐러셀 만들기]는 이 템플릿으로 만든다.
그 채널의 글·사진·로고·계정 이름은 가져오지 않는다.
"""
from __future__ import annotations

from PIL.ImageQt import ImageQt
from PySide6.QtCore import Qt, QThread, Signal, Slot
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QVBoxLayout, QWidget)

from core import kalcopy_channels as kc

PRIMARY = ("QPushButton{background:#5046df;color:white;border:0;border-radius:8px;padding:10px 18px;font-weight:bold;font-size:16px}"
           "QPushButton:hover{background:#3932b8} QPushButton:disabled{background:#a2acc9}")
PLAIN = ("QPushButton{background:white;color:#314269;border:1px solid #d1d9ee;border-radius:8px;padding:9px 16px;font-size:16px}"
         "QPushButton:hover{background:#eeedff} QPushButton:disabled{color:#a2acc9}")
CHIP = ("QPushButton{background:white;color:#314269;border:1px solid #d1d9ee;border-radius:20px;padding:9px 18px;font-size:17px}"
        "QPushButton:checked{background:#4b43d7;color:white;border:1px solid #413ace;font-weight:bold}"
        "QPushButton:hover:!checked{background:#eeedff}")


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


def slot_title(slot: str, number: int) -> str:
    e = kc.entry(slot)
    if kc.is_slot(slot):
        name = e.get("name") if e.get("name") not in ("", slot) else "칼카피"
        return f"⭐{number} {name}"[:18]
    return f"⭐{number} 비어 있음"


class FavoriteBar(QWidget):
    """맨 위 즐겨찾기 버튼: 기본 디자인 / 즐겨찾기 1·2·3."""
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        lab = QLabel("디자인")
        lab.setStyleSheet("font-weight:bold;color:#3a32c4;font-size:17px")
        row.addWidget(lab)
        self.buttons: dict[str, QPushButton] = {}
        for key in ("", *kc.SLOTS):
            b = QPushButton()
            b.setCheckable(True)
            b.setStyleSheet(CHIP)
            b.clicked.connect(lambda _=False, k=key: self.pick(k))
            row.addWidget(b)
            self.buttons[key] = b
        row.addStretch(1)
        self.target = kc.current() or ""
        self.refresh()

    def pick(self, key: str):
        self.target = key
        # 분석한 즐겨찾기 → 이 디자인으로. 빈 칸 → 채널을 분석하기 전까지는 기본 디자인으로.
        kc.use(key if kc.is_slot(key) else "")
        self.refresh()
        self.picked.emit(key)

    def refresh(self):
        for key, b in self.buttons.items():
            b.setText("기본 디자인" if not key else slot_title(key, kc.SLOTS.index(key) + 1))
            b.setChecked(key == self.target)

    def slot(self) -> str:
        """채널을 넣을 즐겨찾기 칸: 고른 칸, 없으면 첫 빈 칸(다 차 있으면 1번)."""
        if self.target:
            return self.target
        return next((s for s in kc.SLOTS if not kc.is_slot(s)), kc.SLOTS[0])


class KalcopyBox(QFrame):
    """소재 목록 아래 칸: 칼카피 채널 링크/캡처 → 분석 → 미리보기."""
    changed = Signal()

    def __init__(self, bar: FavoriteBar, big: bool = False):
        super().__init__()
        self.big = big
        self.pw, self.ph = (520, 280) if big else (270, 144)
        self.bar = bar
        self.job: _Job | None = None
        self.setAcceptDrops(True)
        self.setObjectName("KalcopyBox")
        self.setStyleSheet("#KalcopyBox{background:white;border:1px solid #c7c3ff;border-radius:10px} #KalcopyBox QLabel{background:transparent}")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        if not big:
            self.setMaximumHeight(168)
        row.setSpacing(12)
        if big:  # 단계 화면: 입력 칸 위, 큰 미리보기 아래
            row.setDirection(QHBoxLayout.Direction.TopToBottom)
        left = QVBoxLayout()
        left.setSpacing(6)
        self.head = QLabel("")
        self.head.setStyleSheet("font-size:17px;font-weight:bold;color:#3a32c4")
        left.addWidget(self.head)
        ln = QHBoxLayout()
        self.link = QLineEdit()
        self.link.setPlaceholderText("🔗 따라 할 채널의 게시물 링크를 붙여 넣으세요 (안 되면 캡처를 넣거나 이 칸에 끌어다 놓기)")
        self.link.setMinimumHeight(42)
        self.link.setStyleSheet("QLineEdit{border:2px solid #8b85f0;border-radius:8px;padding:5px 10px;font-size:16px}")
        self.link.returnPressed.connect(self.analyze)
        ln.addWidget(self.link, 1)
        self.btn_caps = QPushButton("캡처 넣기")
        self.btn_caps.setStyleSheet(PLAIN)
        self.btn_caps.clicked.connect(self.pick_files)
        ln.addWidget(self.btn_caps)
        self.btn_analyze = QPushButton("가져와서 분석")
        self.btn_analyze.setStyleSheet(PRIMARY)
        self.btn_analyze.clicked.connect(self.analyze)
        ln.addWidget(self.btn_analyze)
        left.addLayout(ln)
        acc = QHBoxLayout()
        self.account = QLineEdit()
        self.account.setPlaceholderText("내 인스타 계정 이름 (카드 왼쪽 위 이름표)")
        self.account.editingFinished.connect(self.save_account)
        acc.addWidget(self.account, 1)
        self.btn_clear = QPushButton("이 칸 비우기")
        self.btn_clear.setStyleSheet(PLAIN)
        self.btn_clear.clicked.connect(self.clear)
        acc.addWidget(self.btn_clear)
        left.addLayout(acc)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#26345a;font-size:16px")
        left.addWidget(self.status)
        left.addStretch(1)
        row.addLayout(left, 1)
        self.preview = QLabel("")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(self.pw, self.ph)
        self.preview.setStyleSheet("background:#f1f4fb;border-radius:8px;color:#7b86a6")
        row.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)
        bar.picked.connect(lambda _k: self.refresh())
        self.refresh()

    def slot(self) -> str:
        return self.bar.slot()

    def refresh(self):
        slot = self.slot()
        n = kc.SLOTS.index(slot) + 1
        e = kc.entry(slot)
        self.head.setText(f"⭐ 즐겨찾기 {n}에 저장 · 템플릿과 말투 패턴만 가져옵니다 (그 채널의 글·사진·로고는 안 가져옴)")
        if not self.account.hasFocus():
            self.account.setText(e.get("account", ""))
        idle = self.job is None
        for w in (self.link, self.btn_caps, self.btn_analyze, self.btn_clear):
            w.setEnabled(idle)
        self.btn_clear.setEnabled(idle and (kc.is_slot(slot) or bool(kc.ref_images(slot))))
        if kc.is_slot(slot):
            if idle and not self.status.text().startswith(("✔", "확인 필요")):
                self.status.setText(f"즐겨찾기 {n} · " + (e.get("summary") or "분석 완료") + " · [이 디자인으로 다음 →]을 누르면 이 템플릿으로 만듭니다.")
            try:
                self.preview.setPixmap(_pixmap(kc.preview(slot, self.account.text().strip(), width=170 if self.big else 88), self.pw))
            except Exception as exc:
                self.preview.setText(f"미리보기 실패\n{exc}")
        else:
            refs = len(kc.ref_images(slot))
            if idle and not self.status.text().startswith("확인 필요"):
                self.status.setText(f"참고 화면 {refs}장 · 링크를 넣거나 캡처를 넣고 [가져와서 분석]을 누르세요. "
                                    "지금은 기본 디자인으로 만들어집니다.")
            self.preview.setPixmap(QPixmap())
            self.preview.setText("분석하면 이 템플릿으로 그린\n미리보기 3장이 여기에 나옵니다.")

    def save_account(self):
        text = self.account.text().strip()
        name = kc.clean_account(text)
        if name != text:
            url = kc.clean_link(text)
            if url and not self.link.text().strip() and name == "":
                self.link.setText(url)  # 링크를 계정 칸에 넣었으면 링크 칸으로 옮겨 준다
            self.account.setText(name)
            self.status.setText("확인 필요 · 계정 칸에는 계정 이름만 넣어 주세요 (예: money_note_kr). "
                                "게시물 링크는 위 링크 칸에 넣어 주세요.")
        slot = self.slot()
        e = kc.entry(slot)
        if e.get("spec") and e.get("account", "") != self.account.text().strip():
            e["account"] = self.account.text().strip()
            kc.save(slot, e)
            self.refresh()

    def dragEnterEvent(self, event):  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):  # noqa: N802
        self._add([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])

    def pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "따라 할 채널의 캐러셀 캡처 고르기 (3~10장)", "",
                                                "이미지 (*.jpg *.jpeg *.png *.webp)")
        self._add(files)

    def _add(self, files):
        if not files:
            return
        slot = self.slot()
        if kc.is_slot(slot):
            kc.clear(slot)  # 분석된 칸에 새 화면을 넣으면 새 채널로 본다
        got = kc.add_images(slot, files)
        self.status.setText(f"캡처 {len(got)}장을 넣었습니다. [가져와서 분석]을 누르세요." if got else "넣을 수 있는 이미지가 없습니다.")
        self.after_change()

    def analyze(self):
        if self.job:
            return
        slot = self.slot()
        text = self.link.text().strip()
        url = kc.clean_link(text)
        if text and not url:
            self.status.setText("확인 필요 · 링크는 http로 시작해야 합니다. 게시물 주소만 붙여 넣어 주세요.")
            return
        if url:
            self.link.setText(url)
        if not url and not kc.ref_images(slot):
            self.status.setText("확인 필요 · 따라 할 채널의 게시물 링크를 넣거나 [캡처 넣기]로 화면을 넣어 주세요.")
            return
        if url and kc.is_slot(slot):
            kc.clear(slot)  # 예전 채널 화면과 섞이지 않게
        self.save_account()
        account = self.account.text().strip()
        host = url.split("/")[2] if url else ""
        name = ("인스타 채널" if "instagram" in host else host.replace("www.", "")) or "캡처 채널"

        def work():
            if url:
                kc.collect_link(slot, url)
            return kc.analyze(slot, name, account)

        self.job = _Job(work, self)
        self.job.finished.connect(self._done)
        self.status.setText("⏳ " + ("링크에서 화면을 가져와 " if url else "") + "AI가 템플릿을 분석하는 중… (보통 30초 안팎, 한 번만 하면 저장됩니다)")
        self.job.start()
        self.refresh()

    @Slot()
    def _done(self):
        job, self.job = self.job, None
        slot = self.slot()
        if job.error:
            self.status.setText("확인 필요 · " + job.error)
        else:
            kc.use(slot)
            self.bar.target = slot
            refs = len(kc.ref_images(slot))
            more = " (참고 화면이 적어 대략 분석했습니다. 본문 캡처를 더 넣고 다시 분석하면 더 정확합니다)" if refs < 3 else ""
            self.status.setText("✔ 분석 완료 · 즐겨찾기 " + str(kc.SLOTS.index(slot) + 1) + "에 저장 · "
                                + (job.result.get("summary") or "") + more + " · [이 디자인으로 다음 →]을 누르세요.")
        job.deleteLater()
        self.after_change()

    def clear(self):
        slot = self.slot()
        if QMessageBox.question(self, "즐겨찾기 비우기", f"즐겨찾기 {kc.SLOTS.index(slot) + 1}의 참고 화면과 분석 결과를 지울까요?") \
                != QMessageBox.StandardButton.Yes:
            return
        kc.clear(slot)
        self.link.clear()
        self.account.clear()
        self.status.setText("비웠습니다.")
        self.after_change()

    def after_change(self):
        self.bar.refresh()
        self.refresh()
        self.changed.emit()

    def busy(self) -> bool:
        return self.job is not None

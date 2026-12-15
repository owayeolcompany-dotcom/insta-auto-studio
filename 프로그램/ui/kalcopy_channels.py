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
        self.refs.setText(f"참고 화면 {len(refs)}장" + (" · 캡처를 넣고 [분석하기]를 누르세요" if not refs else " · 3장 이상이면 더 정확합니다" if len(refs) < 3 else "")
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
        self.btn_analyze.setEnabled(bool(refs) and not self.job)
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
        url = kc.clean_link(self.link.text())
        if url:
            self.link.setText(url)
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


MEDIUM = "Realistic editorial photograph, no illustration. "
SECTION = "font-size:15px;font-weight:bold;color:#3730a3"


class _Make(QThread):
    """[바로 만들기] 작업: 소재(또는 대본) + 칼카피 템플릿으로 캐러셀 한 세트."""
    note = Signal(str)

    def __init__(self, plan, parent):
        super().__init__(parent)
        self.plan = plan
        self.result = None
        self.error = ""

    def run(self):
        from ui.simple_studio import produce
        try:
            self.result = produce(self.plan, False, None, self.note.emit)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__


class QuickMake(QFrame):
    """한 화면에서 끝내기: ① 소재·대본 → ② 칼카피 채널 링크 → ③ 미리보기 → ④ 바로 만들기."""
    changed = Signal()

    def __init__(self, topics=None):
        super().__init__()
        from PySide6.QtWidgets import QComboBox, QPlainTextEdit, QProgressBar
        from PySide6.QtCore import QTimer
        self.topics = topics or (lambda: [])
        self.items = []
        self.job = None
        self.make = None
        self.started = 0.0
        self.result = None
        self.setAcceptDrops(True)
        self.setObjectName("QuickMake")
        self.setStyleSheet("#QuickMake{background:white;border:2px solid #c7c3ff;border-radius:12px}")
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(8)
        head = QLabel("🚀 바로 만들기 · 소재 → 칼카피 채널 → 미리보기 → 만들기")
        head.setStyleSheet("font-size:17px;font-weight:bold;color:#192448")
        left.addWidget(head)

        # ① 소재 또는 대본
        left.addWidget(self._section("① 추천 소재를 고르거나, 소재·대본을 바로 붙여 넣기"))
        pick = QHBoxLayout()
        self.combo = QComboBox()
        self.combo.setMinimumContentsLength(24)
        self.combo.activated.connect(self.pick_topic)
        pick.addWidget(self.combo, 1)
        self.btn_topics = QPushButton("추천 새로고침")
        self.btn_topics.setStyleSheet(PLAIN)
        self.btn_topics.clicked.connect(self.load_topics)
        pick.addWidget(self.btn_topics)
        left.addLayout(pick)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("소재 제목 + 원문 링크, 또는 직접 쓴 대본·기사 본문을 붙여 넣으세요.\n(원문 근거가 있어야 내용 검수를 통과합니다)")
        self.text.setFixedHeight(96)
        left.addWidget(self.text)

        # ② 칼카피 채널
        left.addWidget(self._section("② 칼카피 채널 링크 (또는 캡처 이미지)"))
        ch = QHBoxLayout()
        self.slot = QComboBox()
        self.slot.setMinimumWidth(250)
        self.slot.currentIndexChanged.connect(self._slot_changed)
        ch.addWidget(self.slot)
        self.account = QLineEdit()
        self.account.setPlaceholderText("내 인스타 계정 이름 (카드 이름표)")
        ch.addWidget(self.account, 1)
        left.addLayout(ch)
        self.link = QLineEdit()
        self.link.setPlaceholderText("🔗 따라 할 채널의 게시물 링크를 여기에 붙여 넣으세요 · 예: https://www.instagram.com/p/…")
        self.link.setMinimumHeight(36)
        self.link.setStyleSheet("QLineEdit{border:2px solid #8b85f0;border-radius:8px;padding:4px 10px;font-size:14px}")
        self.link.returnPressed.connect(self.fetch_and_analyze)
        left.addWidget(self.link)
        ln = QHBoxLayout()
        self.btn_caps = QPushButton("캡처 넣기")
        self.btn_caps.setStyleSheet(PLAIN)
        self.btn_caps.clicked.connect(self.pick_files)
        ln.addWidget(self.btn_caps)
        self.btn_analyze = QPushButton("가져와서 분석")
        self.btn_analyze.setStyleSheet(PRIMARY)
        self.btn_analyze.clicked.connect(self.fetch_and_analyze)
        ln.addWidget(self.btn_analyze)
        ln.addStretch(1)
        left.addLayout(ln)
        self.refs = QLabel("")
        self.refs.setWordWrap(True)
        self.refs.setStyleSheet("color:#505f81")
        left.addWidget(self.refs)

        # ④ 만들기
        left.addWidget(self._section("④ 바로 만들기"))
        go = QHBoxLayout()
        self.btn_make = QPushButton("이 채널 템플릿으로 캐러셀 만들기")
        self.btn_make.setStyleSheet(PRIMARY.replace("padding:9px 16px", "padding:12px 22px;font-size:15px"))
        self.btn_make.clicked.connect(self.start)
        go.addWidget(self.btn_make)
        self.btn_open = QPushButton("완성 폴더 열기")
        self.btn_open.setStyleSheet(PLAIN)
        self.btn_open.clicked.connect(self.open_result)
        self.btn_open.hide()
        go.addWidget(self.btn_open)
        go.addStretch(1)
        left.addLayout(go)
        self.busy_bar = QProgressBar()
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setFixedHeight(6)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.hide()
        left.addWidget(self.busy_bar)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#3e4f78")
        left.addWidget(self.status)
        left.addStretch(1)
        row.addLayout(left, 1)

        # ③ 미리보기
        right = QVBoxLayout()
        right.addWidget(self._section("③ 미리보기 · 표지 / 본문 / 본문"))
        self.preview = QLabel("채널을 분석하면 이 템플릿으로 그린\n미리보기가 여기에 나옵니다.")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(560, 300)
        self.preview.setStyleSheet("background:#f1f4fb;border-radius:10px;color:#7b86a6")
        right.addWidget(self.preview)
        self.done = QLabel("")
        self.done.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right.addWidget(self.done)
        right.addStretch(1)
        row.addLayout(right)

        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.tick)
        self.last_note = ""
        self.fill_slots()
        self.load_topics()
        self.refresh()

    @staticmethod
    def _section(text):
        lab = QLabel(text)
        lab.setStyleSheet(SECTION)
        return lab

    # ---------------------------------------------------------- ① 소재
    def load_topics(self):
        try:
            self.items = list(self.topics() or [])
        except Exception:
            self.items = []
        self.combo.clear()
        self.combo.addItem("추천 소재 고르기 (" + str(len(self.items)) + "개)" if self.items else "추천 소재가 아직 없습니다 · 직접 붙여 넣으세요")
        for t in self.items[:60]:
            self.combo.addItem(str(getattr(t, "title", t))[:70])

    def pick_topic(self, index):
        if index <= 0 or index - 1 >= len(self.items):
            return
        from ui.four_pack import source
        t = self.items[index - 1]
        self.text.setPlainText(source(t) if hasattr(t, "title") else str(t))
        self.cid = getattr(t, "cmd_id", "04") or "04"

    # ---------------------------------------------------------- ② 채널
    def fill_slots(self):
        keep = self.current_slot()
        self.slot.blockSignals(True)
        self.slot.clear()
        for n, s in enumerate(kc.SLOTS, 1):
            e = kc.entry(s)
            name = e.get("name") if kc.is_slot(s) and e.get("name") not in ("", s) else ("비어 있음" if not kc.ref_images(s) else "분석 전")
            self.slot.addItem(f"⭐ 즐겨찾기 {n} · {name}", s)
        want = keep or kc.current() or next((s for s in kc.SLOTS if kc.is_slot(s)), kc.SLOTS[0])
        self.slot.setCurrentIndex(max(0, kc.SLOTS.index(want)) if want in kc.SLOTS else 0)
        self.slot.blockSignals(False)

    def _slot_changed(self):
        self.result = None
        self.done.setText("")
        self.btn_open.hide()
        self.account.clear()
        self.refresh()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self.items:
            self.load_topics()

    def current_slot(self) -> str:
        return self.slot.currentData() or "" if hasattr(self, "slot") and self.slot.count() else ""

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
        got = kc.add_images(self.current_slot(), files)
        self.status.setText(f"캡처 {len(got)}장을 넣었습니다. [가져와서 분석]을 누르세요." if got else "넣을 수 있는 이미지가 없습니다.")
        self.refresh()
        self.changed.emit()

    def fetch_and_analyze(self):
        """링크가 있으면 이미지를 가져온 뒤, 이어서 바로 분석하고 미리보기까지 그린다."""
        if self.job or self.make:
            return
        slot = self.current_slot()
        url = kc.clean_link(self.link.text())
        if self.link.text().strip() and not url:
            self.status.setText("링크는 http로 시작해야 합니다. 링크 칸에 게시물 주소만 붙여 넣어 주세요.")
            return
        if url:
            self.link.setText(url)
        if not url and not kc.ref_images(slot):
            self.status.setText("따라 할 채널의 게시물 링크를 넣거나 [캡처 넣기]로 화면을 넣어 주세요.")
            return
        account = self.account.text().strip()
        name = kc.entry(slot).get("name") or ""
        if not name or name == slot:
            host = url.split("/")[2] if url else ""
            name = ("인스타 채널" if "instagram" in host else host) or "칼카피 채널"

        if url and kc.is_slot(slot):
            # 이미 분석한 칸에 새 링크를 넣으면 예전 채널 화면과 섞이지 않게 참고 화면을 새로 받는다.
            for old in kc.ref_images(slot):
                old.unlink(missing_ok=True)

        def work():
            got = kc.collect_link(slot, url) if url else []
            return kc.analyze(slot, name, account), len(got)

        self.job = _Job(work, self)
        self.job.finished.connect(self._analyzed)
        self.status.setText("⏳ " + ("링크에서 화면을 가져와 " if url else "") + "AI가 템플릿을 분석하는 중… (1~2분)")
        self.busy_bar.show()
        self.job.start()
        self.refresh()

    @Slot()
    def _analyzed(self):
        job, self.job = self.job, None
        self.busy_bar.hide()
        if job.error:
            self.status.setText("확인 필요 · " + job.error)
        else:
            entry_data, fetched = job.result
            refs = len(kc.ref_images(self.current_slot()))
            more = " 표지 1장만으로 분석했습니다. 본문 캡처를 더 넣고 다시 분석하면 더 정확해집니다." if refs < 3 else ""
            self.status.setText("✔ 분석 완료 · " + (entry_data.get("summary") or "미리보기를 확인하세요.") + more
                                + " 괜찮으면 [이 채널 템플릿으로 캐러셀 만들기]를 누르세요.")
        job.deleteLater()
        self.fill_slots()
        self.refresh()
        self.changed.emit()

    # ---------------------------------------------------------- ③ 미리보기
    def refresh(self):
        slot = self.current_slot()
        if not slot:
            return
        e = kc.entry(slot)
        if not self.account.hasFocus() and e.get("account") and not self.account.text():
            self.account.setText(e.get("account", ""))
        refs = kc.ref_images(slot)
        self.refs.setText(f"이 칸의 참고 화면 {len(refs)}장" + (" · 분석 완료" if kc.is_slot(slot) else "")
                          + " · 링크가 안 되면(인스타 로그인 등) 화면을 캡처해서 넣거나 이 칸에 끌어다 놓으세요.")
        idle = not self.job and not self.make
        for b in (self.btn_analyze, self.btn_caps, self.btn_topics, self.slot, self.link):
            b.setEnabled(idle)
        self.btn_make.setEnabled(idle and kc.is_slot(slot))
        if self.result is not None:
            return
        if kc.is_slot(slot):
            try:
                self.preview.setPixmap(_pixmap(kc.preview(slot, self.account.text().strip()), 560))
            except Exception as exc:
                self.preview.setText(f"미리보기를 그리지 못했습니다\n{exc}")
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("채널을 분석하면 이 템플릿으로 그린\n미리보기가 여기에 나옵니다.")

    # ---------------------------------------------------------- ④ 만들기
    def plan(self):
        from ui.simple_studio import Plan
        slot = self.current_slot()
        text = self.text.toPlainText().strip()
        if not text:
            raise ValueError("① 칸에 추천 소재를 고르거나 소재·대본을 붙여 넣어 주세요.")
        if not kc.is_slot(slot):
            raise ValueError("② 칸에서 칼카피 채널을 먼저 분석해 주세요.")
        e = kc.entry(slot)
        if self.account.text().strip() != e.get("account", ""):
            e["account"] = self.account.text().strip()
            kc.save(slot, e)
        count = max(9, min(20, int(kc.spec(slot).get("slides") or 10)))
        return Plan(1, text, "", MEDIUM, slot, count, getattr(self, "cid", "02") or "02", "")

    def start(self):
        if self.job or self.make:
            return
        try:
            plan = self.plan()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        import time
        kc.use(plan.template)  # 이 채널을 캐러셀 기본 템플릿으로 (소재 골라 만들기에도 같은 템플릿)
        self.result = None
        self.done.setText("")
        self.btn_open.hide()
        self.make = _Make(plan, self)
        self.make.note.connect(self._note)
        self.make.finished.connect(self._made)
        self.started = time.time()
        self.last_note = "제작 준비 중"
        self.busy_bar.show()
        self.clock.start()
        self.tick()
        self.make.start()
        self.refresh()
        self.changed.emit()

    @Slot(str)
    def _note(self, text):
        self.last_note = text
        self.tick()

    def tick(self):
        import time
        if not self.make:
            return
        s = int(time.time() - self.started)
        self.status.setText(f"⏳ 만드는 중 · {self.last_note} · 걸린 시간 {s // 60}분 {s % 60:02d}초 (보통 10~20분)")

    @Slot()
    def _made(self):
        import time
        job, self.make = self.make, None
        self.clock.stop()
        self.busy_bar.hide()
        s = int(time.time() - self.started)
        took = f"걸린 시간 {s // 60}분 {s % 60:02d}초"
        if job.error:
            self.status.setText(f"확인 필요 · {job.error} · {took}")
        else:
            self.result = Path(str(job.result))
            self.status.setText(f"✔ 완성 · {took} · {self.result}")
            self.btn_open.show()
            sheet = self.result / "전체_미리보기_시트.jpg"
            if sheet.exists():
                self.preview.setPixmap(QPixmap(str(sheet)).scaled(560, 300, Qt.AspectRatioMode.KeepAspectRatio,
                                                                  Qt.TransformationMode.SmoothTransformation))
                self.done.setText("완성본 전체 시트 · 다른 소재로 다시 만들려면 ① 칸을 바꾸세요")
        job.deleteLater()
        self.refresh()
        self.result = None if job.error else self.result
        self.changed.emit()

    def open_result(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.result:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result)))


class KalcopyChannelsPage(QWidget):
    def __init__(self, topics=None):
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
            "따라 할 채널의 사진 위치·글 위치·색·강조 방식·장 번호 같은 템플릿과 말투·전개 패턴만 가져옵니다. "
            "그 채널의 글·사진·로고·계정 이름은 가져오지 않고, 내 소재와 실제 사진으로 새로 만듭니다.")
        info.setWordWrap(True)
        info.setStyleSheet("color:#3e4f78;background:#eef1ff;border-radius:8px;padding:10px")
        lay.addWidget(info)
        self.quick = QuickMake(topics)
        self.quick.changed.connect(self.refresh_all)
        lay.addWidget(self.quick)
        fav = QLabel("즐겨찾기 3칸 관리 · 채널 이름, 참고 화면 추가, 기본 사용 설정")
        fav.setStyleSheet("font-size:15px;font-weight:bold;color:#192448;margin-top:6px")
        lay.addWidget(fav)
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
        if not self.quick.job and not self.quick.make:
            self.quick.fill_slots()
            self.quick.refresh()

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self.refresh_all()

    def busy(self) -> bool:
        return any(c.job is not None for c in self.slots) or bool(self.quick.job or self.quick.make)

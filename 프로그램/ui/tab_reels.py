"""위로·좋은 글 릴스(9:16) 5단계 자동 제작 탭 (@life.mentor19 스타일)."""
from __future__ import annotations

from core import studio_ai as ai_session
import logging
import traceback
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.comfort_reels import (
    REEL_STYLES,apply_reel_style,resolve_style,
    ReelCancelled,
    ReelProject,
    clear_cancel,
    create_reel_project,
    generate_cut_image_codex,
    request_cancel,
    run_full_5step_pipeline,
    step1_write_script,
    step2_analyze_script,
    step3_generate_assets,
    step4_qa_check,
    step5_fix_and_bake,
)
from ui.folder_opener import open_folder_in_ui

_BADGE_BASE = "border-radius: 8px; padding: 7px 10px; font-size: 12px; font-weight: bold;"
_BTN_STYLE = (
    "QPushButton:disabled { background-color: #94A3B8; color: #E2E8F0; }"
)


class ReelsWorker(QThread):
    log_signal = Signal(str)
    done_signal = Signal(bool, object, str)

    def __init__(self, fn: Callable[[Callable[[str], None]], ReelProject], parent=None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        clear_cancel()
        try:
            proj = self._fn(self.log_signal.emit)
            self.done_signal.emit(True, proj, "완료")
        except ReelCancelled:
            self.done_signal.emit(False, None, "사용자가 작업을 취소했습니다.")
        except Exception as exc:
            logging.error("릴스 작업 오류\n%s", traceback.format_exc())
            msg = str(exc).strip() or "알 수 없는 오류"
            self.done_signal.emit(False, None, f"{type(exc).__name__}: {msg}")
        finally:
            clear_cancel()


class ReelsTab(QWidget):
    """사용자 지정 5단계 위로·좋은 글 릴스 제작 UI."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._project: Optional[ReelProject] = None
        self._worker: Optional[ReelsWorker] = None
        self._last_result: Optional[tuple[bool, object, str]] = None
        self._shown_project_id: str = ""
        self._preview_src: Optional[QPixmap] = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        # 헤더
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        lbl_t = QLabel("🎬  위로 · 좋은 글 릴스 제작 (9:16 세로 · 1분 미만)")
        lbl_t.setStyleSheet("font-size: 18px; font-weight: bold; color: #0F172A;")
        lbl_s=QLabel(ai_session.LABEL+" 단독 · 대본·이미지 검수  ·  소리 없이 저장한 뒤 인스타그램에서 음악을 추가할 수 있어요.")
        lbl_s.setStyleSheet("font-size:12px;color:#475569")
        lbl_s.setWordWrap(True)
        lbl_tts=QLabel()
        lbl_tts.setWordWrap(True)
        title_box.addWidget(lbl_t)
        title_box.addWidget(lbl_s)
        title_box.addWidget(lbl_tts)
        hdr.addLayout(title_box, 1)

        self.btn_open_folder = QPushButton("📂 결과 폴더 열기")
        self.btn_open_folder.clicked.connect(self._on_open_folder)
        self.btn_resume = QPushButton("이전 작업 불러오기")
        self.btn_resume.clicked.connect(self._resume_project)
        from ui.four_pack import button
        hdr.addWidget(button(self,self.pack_context,True))
        hdr.addWidget(self.btn_resume)
        hdr.addWidget(self.btn_open_folder)
        root.addLayout(hdr)
        from PySide6.QtWidgets import QComboBox,QTabBar
        audio_row=QHBoxLayout()
        audio_row.addWidget(QLabel("오디오"))
        self.audio_choice=QTabBar()
        self.audio_choice.setExpanding(False)
        self.audio_choice.setDrawBase(False)
        self.audio_choice.setStyleSheet("QTabBar::tab{background:#e8ecf6;color:#364565;min-width:68px;padding:9px 15px;margin-right:4px;border-radius:7px;font-weight:bold} QTabBar::tab:selected{background:#5046df;color:white} QTabBar::tab:hover:!selected{background:#d9dff8}")
        for title,key in [("무음","silent"),("TTS 목소리","tts"),("배경음악","music")]:
            self.audio_choice.setTabData(self.audio_choice.addTab(title),key)
        self.music_file=""
        self.btn_track=QPushButton("음악 파일 선택")
        self.btn_track.clicked.connect(self._choose_music)
        self.btn_piano=QPushButton("내장 피아노")
        self.btn_piano.clicked.connect(self._reset_music)
        self.track_label=QLabel()
        audio_row.addWidget(self.audio_choice)
        audio_row.addWidget(self.btn_track)
        audio_row.addWidget(self.btn_piano)
        audio_row.addWidget(self.track_label,1)
        root.addLayout(audio_row)
        self.voice_files=[]
        self.voice_panel=QWidget()
        row=QHBoxLayout(self.voice_panel)
        row.setContentsMargins(0,0,0,0)
        self.voice_source=QComboBox()
        self.voice_source.addItems(["Typecast","ElevenLabs","PC 저장 음성"])
        self.voice_source.currentIndexChanged.connect(lambda *_:self._voices([]))
        self.voice_list=QComboBox()
        self.voice_list.setMinimumWidth(160)
        self.voice_list.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.voice_source)
        row.addWidget(self.voice_list,1)
        for title,fn in [("음성 파일 선택",self._pick_voice),("↑",lambda:self._move_voice(-1)),("↓",lambda:self._move_voice(1)),("미리 듣기",self._listen)]:
            b=QPushButton(title)
            b.clicked.connect(fn)
            row.addWidget(b)
        root.addWidget(self.voice_panel)
        line=QHBoxLayout()
        line.addWidget(QLabel("이미지 스타일"))
        self.style_choice=QComboBox()
        for key,(name,_) in REEL_STYLES.items():self.style_choice.addItem(name,key)
        if ai_session.PHOTOS:
            self.style_choice.clear()
            self.style_choice.addItem("실제 사진 검색","photos")
        self.style_detail=QLineEdit()
        self.style_detail.setPlaceholderText("원하는 화풍을 직접 입력하세요")
        self.style_detail.setMaxLength(300)
        self.style_detail.hide()
        self.style_choice.currentIndexChanged.connect(lambda *_:self.style_detail.setVisible(self.style_choice.currentData()=="custom"))
        line.addWidget(self.style_choice);line.addWidget(self.style_detail,1)
        line.addWidget(QLabel("변경 후 3단계부터 다시 제작하세요."))
        line.addStretch()
        root.addLayout(line)
        from ui.channel_picker import ChannelPicker
        self.channels=ChannelPicker(lambda: self.ed_topic.text() if hasattr(self,"ed_topic") else "",0)
        root.addWidget(self.channels)
        self.tts_info=lbl_tts
        self.audio_choice.currentChanged.connect(self._audio_view)

        # 5단계 진행 배지
        step_row = QHBoxLayout()
        step_row.setSpacing(6)
        self._step_badges: dict[str, QLabel] = {}
        for key, text in [
            ("step1_script", "1단계 · 대본 작성"),
            ("step2_analyze", "2단계 · 대본 분석"),
            ("step3_assets", "3단계 · 이미지·음성"),
            ("step4_qa", "4단계 · 최종 검수"),
            ("step5_bake", "5단계 · 수정·최종굽기"),
        ]:
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(
                "background-color: #1E293B; color: #CBD5E1; border: 1px solid #334155; " + _BADGE_BASE
            )
            step_row.addWidget(lbl, 1)
            self._step_badges[key] = lbl
        root.addLayout(step_row)

        # 입력 · 실행 바
        ctrl_grp = QGroupBox("소재 입력 및 5단계 실행")
        ctrl_lay = QVBoxLayout(ctrl_grp)
        row_in = QHBoxLayout()
        row_in.addWidget(QLabel("주제 / 위로 소재:"))
        self.ed_topic = QLineEdit()
        self.ed_topic.textChanged.connect(self.channels.refresh)
        self.ed_topic.setPlaceholderText("예: 지친 하루 끝에 마음이 놓이는 조용한 위로 (비워 두면 자동 감성 주제)")
        row_in.addWidget(self.ed_topic, 1)

        self.btn_run_all = QPushButton("⚡ 1~5단계 전체 자동 제작")
        self.btn_run_all.setStyleSheet(
            "QPushButton { background-color: #7C3AED; color: #FFFFFF; font-weight: bold; "
            "border-radius: 8px; padding: 8px 16px; } QPushButton:hover { background-color: #6D28D9; } "
            + _BTN_STYLE
        )
        self.btn_run_all.clicked.connect(self._on_run_all)
        row_in.addWidget(self.btn_run_all)
        ctrl_lay.addLayout(row_in)

        row_btns = QHBoxLayout()
        self.btn_s1 = QPushButton("1. 대본 작성")
        self.btn_s2 = QPushButton("2. 대본 분석")
        self.btn_s3 = QPushButton("3. 이미지·음성 생성")
        self.btn_s4 = QPushButton("4. 최종 검수")
        self.btn_s5 = QPushButton("5. 수정 후 최종 굽기")
        self.btn_regen_cut = QPushButton("🔄 선택 컷만 재생성")
        self.btn_cancel = QPushButton("⛔ 작업 취소")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._on_cancel)
        for b in (self.btn_s1, self.btn_s2, self.btn_s3, self.btn_s4, self.btn_s5, self.btn_regen_cut):
            b.setStyleSheet(_BTN_STYLE)
            row_btns.addWidget(b)
        row_btns.addWidget(self.btn_cancel)
        self.btn_s1.clicked.connect(self._on_step1)
        self.btn_s2.clicked.connect(self._on_step2)
        self.btn_s3.clicked.connect(self._on_step3)
        self.btn_s4.clicked.connect(self._on_step4)
        self.btn_s5.clicked.connect(self._on_step5)
        self.btn_regen_cut.clicked.connect(self._on_regen_selected_cut)
        row_btns.addStretch(1)
        ctrl_lay.addLayout(row_btns)
        root.addWidget(ctrl_grp)

        # 중앙 분할: 좌측(컷 목록 테이블 + 대본) / 우측(접촉시트 미리보기)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        left_w = QWidget()
        left_lay = QVBoxLayout(left_w)
        left_lay.setContentsMargins(0, 0, 6, 0)

        t_row = QHBoxLayout()
        t_row.addWidget(QLabel("상단 제목 1줄:"))
        self.ed_title1 = QLineEdit()
        t_row.addWidget(self.ed_title1, 1)
        t_row.addWidget(QLabel("2줄:"))
        self.ed_title2 = QLineEdit()
        t_row.addWidget(self.ed_title2, 1)
        left_lay.addLayout(t_row)

        self.tbl_cuts = QTableWidget(0, 6)
        self.tbl_cuts.setHorizontalHeaderLabels(["#", "대본 문장", "의도 장면", "길이(초)", "점수", "검수 결과"])
        self._audio_view()
        self.tbl_cuts.verticalHeader().setVisible(False)
        self.tbl_cuts.setWordWrap(True)
        self.tbl_cuts.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_cuts.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_cuts.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hh = self.tbl_cuts.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        left_lay.addWidget(self.tbl_cuts, 1)

        self.lbl_qa = QLabel("검수 요약: 아직 실행 전입니다.")
        self.lbl_qa.setTextFormat(Qt.TextFormat.PlainText)  # AI가 만든 글의 <, & 가 HTML 로 해석되지 않게
        self.lbl_qa.setWordWrap(True)
        self.lbl_qa.setStyleSheet(
            "background-color: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 6px; font-size: 12px; font-weight: 500; padding: 8px 10px;"
        )
        left_lay.addWidget(self.lbl_qa)
        splitter.addWidget(left_w)

        right_w = QGroupBox("생성 컷 접촉시트 미리보기")
        right_lay = QVBoxLayout(right_w)
        self._preview_placeholder = "3단계 이미지 생성 또는 4단계 최종 검수 후\n이곳에 전체 컷 접촉시트가 표시됩니다."
        self.lbl_preview = QLabel(self._preview_placeholder)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumWidth(340)
        self.lbl_preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.lbl_preview.setStyleSheet("background-color: #0F172A; color: #CBD5E1; border-radius: 8px; padding: 8px;")
        right_lay.addWidget(self.lbl_preview, 1)
        splitter.addWidget(right_w)
        splitter.setSizes([660, 380])
        root.addWidget(splitter, 1)

        # 하단 진행 로그
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumBlockCount(2000)
        self.txt_log.setMaximumHeight(130)
        self.txt_log.setPlaceholderText("진행 로그가 이곳에 실시간으로 표시됩니다...")
        root.addWidget(self.txt_log)

    # ───────────── 상태 · 잠금 ─────────────

    def pack_context(self):
        p=self._project
        topic=self.ed_topic.text().strip()
        if p and (not topic or topic==p.topic):topic=(p.topic+"\n"+p.full_script).strip()
        return topic,self.channels.key() or "auto",self.style_detail.text() if self.style_choice.currentData()=="custom" else ("실제 사진" if ai_session.PHOTOS else REEL_STYLES[self.style_choice.currentData()][1])

    def _is_busy(self) -> bool:
        return self._worker is not None

    def _set_busy(self, busy: bool) -> None:
        for b in (
            self.channels,self.style_choice,self.style_detail,self.audio_choice,self.voice_panel,self.btn_track,self.btn_piano,self.btn_resume,
            self.btn_run_all,
            self.btn_s1,
            self.btn_s2,
            self.btn_s3,
            self.btn_s4,
            self.btn_s5,
            self.btn_regen_cut,
        ):
            b.setEnabled(not busy)
        # 작업 중에는 제목·주제 수정을 잠가 워커가 읽는 프로젝트와 어긋나지 않게 한다
        for w in (self.ed_title1, self.ed_title2, self.ed_topic):
            w.setEnabled(not busy)
        self.tbl_cuts.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)

    def _append_log(self, msg: str) -> None:
        self.txt_log.appendPlainText(msg)

    def _on_cancel(self) -> None:
        if self._is_busy():
            request_cancel()
            self._append_log("⛔ 취소 요청됨 — 진행 중인 외부 프로그램을 정리하는 중...")
            self.btn_cancel.setEnabled(False)

    def shutdown(self, wait_ms: int = 20000) -> None:
        """창 종료 시 호출: 진행 중인 작업을 취소하고 스레드가 끝나길 기다린다."""
        w = self._worker
        if w is None:
            return
        request_cancel()
        try:
            if w.isRunning():
                w.wait(wait_ms)
        except RuntimeError as exc:  # 이미 삭제된 QThread
            logging.debug("종료 대기 건너뜀(이미 삭제된 스레드): %s", exc)

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown()
        super().closeEvent(event)

    # ───────────── 화면 갱신 ─────────────

    def _reset_view(self) -> None:
        self.ed_title1.clear()
        self.ed_title2.clear()
        self.tbl_cuts.setRowCount(0)
        self.lbl_qa.setText("검수 요약: 아직 실행 전입니다.")
        self._preview_src = None
        self.lbl_preview.clear()
        self.lbl_preview.setText(self._preview_placeholder)

    def _refresh_view(self) -> None:
        p = self._project
        if not p:
            self._reset_view()
            return
        # 프로젝트가 바뀌었거나, 사용자가 제목 칸을 편집 중이 아닐 때만 제목 칸을 덮어쓴다
        changed_proj = self._shown_project_id != p.project_id
        if changed_proj or not self.ed_title1.hasFocus():
            self.ed_title1.setText(p.title_line1)
        if changed_proj or not self.ed_title2.hasFocus():
            self.ed_title2.setText(p.title_line2)
        self._shown_project_id = p.project_id
        for key, lbl in self._step_badges.items():
            st = p.stage_status.get(key, "pending")
            if st == "done":
                css = "background-color: #14532D; color: #BBF7D0; border: 1px solid #22C55E;"
            elif st == "failed":
                css = "background-color: #7F1D1D; color: #FECACA; border: 1px solid #EF4444;"
            else:
                css = "background-color: #1E293B; color: #CBD5E1; border: 1px solid #334155;"
            lbl.setStyleSheet(css + " " + _BADGE_BASE)

        sel_row = self.tbl_cuts.currentRow()
        self.tbl_cuts.setUpdatesEnabled(False)
        try:
            self.tbl_cuts.setRowCount(len(p.cuts))
            for r, c in enumerate(p.cuts):
                dur = float(c.duration_sec or 0.0)
                score = int(c.qa_score or 0)
                self.tbl_cuts.setItem(r, 0, QTableWidgetItem(str(c.index)))
                self.tbl_cuts.setItem(r, 1, QTableWidgetItem(c.narration or ""))
                self.tbl_cuts.setItem(r, 2, QTableWidgetItem(c.scene_ko or ""))
                self.tbl_cuts.setItem(r, 3, QTableWidgetItem(f"{dur:.2f}" if dur > 0 else "-"))
                self.tbl_cuts.setItem(r, 4, QTableWidgetItem(str(score) if score > 0 else "-"))
                status_txt = ""
                if c.qa_reason:
                    status_txt = ("✓ " if c.qa_pass else "✗ ") + c.qa_reason
                it = QTableWidgetItem(status_txt)
                if c.qa_reason:
                    it.setForeground(QColor("#15803D") if c.qa_pass else QColor("#B91C1C"))
                self.tbl_cuts.setItem(r, 5, it)
            self.tbl_cuts.resizeRowsToContents()
            if 0 <= sel_row < len(p.cuts):
                self.tbl_cuts.selectRow(sel_row)  # 선택 행 유지
        finally:
            self.tbl_cuts.setUpdatesEnabled(True)

        summary = (p.qa_summary or "").strip()
        out_txt = ""
        try:
            if p.output_mp4_path and Path(p.output_mp4_path).is_file():
                op = Path(p.output_mp4_path)
                mb = op.stat().st_size / (1024 * 1024)
                out_txt = f"✓ 최종 MP4 완성: {op.name} ({mb:.2f} MB · {p.total_duration_sec:.2f}초)"
        except OSError as exc:
            logging.debug("최종 MP4 정보 읽기 실패: %s", exc)
        if out_txt:
            self.lbl_qa.setText(out_txt + (f" | {summary}" if summary else ""))
        elif summary:
            self.lbl_qa.setText(f"검수 요약: {summary}")
        else:
            self.lbl_qa.setText("검수 요약: 아직 실행 전입니다.")

        self._preview_src = None
        if p.contact_sheet_path and Path(p.contact_sheet_path).is_file():
            pm = QPixmap(p.contact_sheet_path)
            if not pm.isNull():
                self._preview_src = pm
        self._apply_preview()

    def _apply_preview(self) -> None:
        if self._preview_src is None or self._preview_src.isNull():
            self.lbl_preview.clear()
            self.lbl_preview.setText(self._preview_placeholder)
            return
        w = max(300, self.lbl_preview.width() - 16)
        h = max(260, self.lbl_preview.height() - 16)
        self.lbl_preview.setPixmap(
            self._preview_src.scaled(
                w,
                h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._preview_src is not None:
            self._apply_preview()

    def _sync_titles_from_ui(self) -> None:
        if self._project is not None:
            self._project.title_line1 = self.ed_title1.text().strip() or self._project.title_line1
            self._project.title_line2 = self.ed_title2.text().strip() or self._project.title_line2
            try:
                self._project.save()
            except Exception as exc:
                logging.warning("제목 저장 실패: %s", exc)

    # ───────────── 작업 실행 ─────────────

    def _launch(self, fn: Callable[[Callable[[str], None]], ReelProject]) -> bool:
        """워커 시작. 이미 실행 중이면 안내만 하고 False."""
        if self._is_busy() or (self._worker is not None and self._worker.isRunning()):
            self._append_log("… 이전 작업이 아직 끝나지 않았습니다. 잠시 후 다시 눌러 주세요.")
            return False
        self._set_busy(True)
        self._last_result = None
        worker = ReelsWorker(fn, parent=self)
        self._worker = worker
        worker.log_signal.connect(self._append_log)
        worker.done_signal.connect(self._on_worker_done)
        worker.finished.connect(self._on_worker_finished)  # 언락은 스레드가 완전히 끝난 뒤
        worker.finished.connect(worker.deleteLater)
        worker.start()
        return True

    def _on_worker_done(self, ok: bool, proj: object, msg: str) -> None:
        self._last_result = (ok, proj, msg)

    def _on_worker_finished(self) -> None:
        self._worker = None
        self._set_busy(False)
        res = self._last_result
        self._last_result = None
        if res is None:
            self._append_log("✗ 작업이 비정상 종료되었습니다.")
            self._reload_project_from_disk()
            return
        ok, proj, msg = res
        if isinstance(proj, ReelProject):
            self._project = proj
            if proj.narration_files and proj.audio_mode=='tts':self._voices(proj.narration_files)
        else:
            self._reload_project_from_disk()  # 실패해도 디스크에 저장된 단계 상태를 화면에 반영
        self._refresh_view()
        if ok:
            self._append_log("✓ 작업이 정상적으로 완료되었습니다.")
        else:
            text = (msg or "").strip() or "알 수 없는 오류"
            self._append_log(f"✗ 오류: {text}")
            QMessageBox.warning(self, "위로 릴스 작업 오류", text[:800])

    def _resume_project(self):
        if self._is_busy():
            return
        import app_paths
        from PySide6.QtWidgets import QFileDialog
        root = (app_paths.OUTPUT_DIR / "위로릴스").resolve()
        name, _ = QFileDialog.getOpenFileName(self, "이전 작업 선택", str(root), "릴스 (reel_project.json)")
        if not name:
            return
        try:
            path = Path(name).resolve()
            p = ReelProject.load(path)
            if path.name != "reel_project.json" or path.parent.parent != root or Path(p.work_dir).resolve() != path.parent:
                raise ValueError("위로릴스 원본 프로젝트 폴더를 선택하세요.")
            self._project = p
            key=p.reel_style if p.reel_style in REEL_STYLES and REEL_STYLES[p.reel_style][1]==p.style_anchor else "custom"
            self.channels.restore(p.channel_key)
            self.style_choice.setCurrentIndex(max(0,self.style_choice.findData(key)))
            self.style_detail.setText(p.style_anchor if key=="custom" else "")
            self.music_file=p.music_path
            self.voice_source.setCurrentIndex(max(0,self.voice_source.findText(p.narration_source or "PC 저장 음성")))
            self._voices(p.narration_files or [c.audio_path for c in p.cuts if c.audio_path])
            self.audio_choice.setCurrentIndex(next((i for i in range(self.audio_choice.count()) if self.audio_choice.tabData(i)==p.audio_mode),0))
            self._audio_view()
            self._shown_project_id = ""
            self._refresh_view()
            self._append_log("이전 작업 불러옴 · " + path.parent.name)
        except Exception as exc:
            QMessageBox.warning(self, "불러오기 실패", str(exc))

    def _reload_project_from_disk(self) -> None:
        p = self._project
        if p is None:
            return
        try:
            self._project = ReelProject.load(Path(p.work_dir) / "reel_project.json")
        except Exception as exc:
            logging.warning("프로젝트 재로드 실패(화면은 메모리 상태 유지): %s", exc)

    def _stage_done(self, key: str) -> bool:
        p = self._project
        return bool(p and p.stage_status.get(key) == "done")

    def _need(self, key: str, msg: str) -> bool:
        if self._project is None or not self._stage_done(key):
            QMessageBox.information(self, "안내", msg)
            return False
        return True

    def _audio_mode(self):
        return self.audio_choice.tabData(self.audio_choice.currentIndex())

    def _voices(self,files):
        self.voice_files=list(files)
        self.voice_list.clear()
        for i,name in enumerate(files,1):
            self.voice_list.addItem(f"{i}컷 · {Path(name).name}")
        self.tts_info.setText(f"음성 {len(files)}개 · 내려받은 파일을 컷당 1개씩 선택하세요. 01, 02 순으로 정렬됩니다. 기존 작업은 5단계에서 음성을 붙일 수 있습니다.")

    def _pick_voice(self):
        import re
        from PySide6.QtWidgets import QFileDialog
        names,_=QFileDialog.getOpenFileNames(self,self.voice_source.currentText()+" · 음성 불러오기","","음성 (*.mp3 *.wav *.flac *.ogg *.m4a *.aac)")
        if names:self._voices(sorted(names,key=lambda x:[int(p) if p.isdigit() else p for p in re.split(r"(\d+)",Path(x).name.casefold())]))

    def _move_voice(self,delta):
        i=self.voice_list.currentIndex()
        j=i+delta
        if i>=0 and 0<=j<len(self.voice_files):
            self.voice_files[i],self.voice_files[j]=self.voice_files[j],self.voice_files[i]
            self._voices(self.voice_files)
            self.voice_list.setCurrentIndex(j)

    def _listen(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        i=self.voice_list.currentIndex()
        if i<0:return
        path=Path(self.voice_files[i])
        if path.suffix.lower() not in {".mp3",".wav",".flac",".ogg",".m4a",".aac"} or not path.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(self,"음성 확인","재생 가능한 음성 파일을 선택하세요.")

    def _audio_ready(self,p=None):
        if self._audio_mode()=="tts":
            if not self.voice_files or any(not Path(f).is_file() for f in self.voice_files):
                QMessageBox.information(self,"음성 선택","음성 파일을 선택하세요. 대본이 필요하면 먼저 1·2단계를 진행하세요.")
                return False
            if p and len(p.cuts)!=len(self.voice_files):
                QMessageBox.information(self,"음성 개수 확인",f"{len(p.cuts)}컷에 음성 {len(self.voice_files)}개가 선택됐습니다. 컷당 1개씩 선택하세요.")
                return False
        if self._audio_mode()=="music" and self.music_file and not Path(self.music_file).is_file():
            QMessageBox.information(self,"음악 파일 확인","선택한 파일을 찾을 수 없습니다. 음악을 다시 선택하거나 내장 피아노를 눌러 주세요.")
            return False
        return True

    def _audio_view(self,*_):
        mode=self._audio_mode()
        self.tts_info.setVisible(mode=="tts")
        self.voice_panel.setVisible(mode=="tts")
        if mode=="tts":self._voices(self.voice_files)
        self._step_badges["step3_assets"].setText("3단계 · 이미지·음성" if mode=="tts" else "3단계 · 이미지")
        self.tbl_cuts.horizontalHeaderItem(3).setText("음성(초)" if mode=="tts" else "길이(초)")
        self.btn_track.setVisible(mode=="music")
        self.btn_piano.setVisible(mode=="music")
        self.track_label.setText(("선택 음원 · "+Path(self.music_file).name if self.music_file else "내장 피아노 · 오늘의 위로") if mode=="music" else ("목소리와 음악 없이 저장" if mode=="silent" else "목소리만 사용"))
        self.btn_s3.setText("3. 이미지·음성 생성" if mode=="tts" else "3. 이미지 생성")
        self.btn_s5.setText("5. MP4 내보내기")

    def _choose_music(self):
        from PySide6.QtWidgets import QFileDialog
        name,_=QFileDialog.getOpenFileName(self,"음악 파일 선택","","음악 (*.mp3 *.wav *.flac *.ogg *.m4a *.aac)")
        if name:
            self.music_file=name
            self._audio_view()

    def _reset_music(self):
        self.music_file=""
        self._audio_view()

    def _set_audio(self,p):
        mode=self._audio_mode()
        newfile=self.music_file if mode=="music" else ""
        if mode=="tts":
            if p.narration_files!=self.voice_files or p.narration_source!=self.voice_source.currentText():
                p.stage_status["step5_bake"]="pending"
            p.narration_source,p.narration_files=self.voice_source.currentText(),list(self.voice_files)
        if (p.audio_mode,p.music_path)!=(mode,newfile):
            p.stage_status["step5_bake"]="pending"
        p.audio_mode,p.music_path=mode,newfile

    def _style(self,p=None,check=False):
        key,detail=self.style_choice.currentData(),self.style_detail.text().strip()
        try:
            anchor=resolve_style(key,detail)
            if p and p.channel_key!=self.channels.resolved():
                raise ValueError("채널 스타일을 변경했습니다. 새 도입과 전개를 적용하려면 1단계부터 진행하세요.")
            if p and check and p.style_anchor!=anchor:
                raise ValueError("이미지 스타일이 변경되었습니다. 3단계부터 다시 진행하세요.")
            if p and not check:apply_reel_style(p,key,detail)
            return key,detail
        except ValueError as exc:
            QMessageBox.information(self,"이미지 스타일",str(exc))
            return None

    def _on_run_all(self) -> None:
        if self._is_busy():
            return
        topic = self.ed_topic.text().strip()
        mode=self._audio_mode()
        if not self._audio_ready():return
        track=self.music_file if mode=="music" else ""
        if mode=="tts" and self._project and self._project.cuts:
            QMessageBox.information(self,"현재 대본에 음성 붙이기","현재 작업은 3단계 또는 검수 후 5단계를 누르세요. 새 대본은 1단계부터 시작하세요.")
            return
        source,files=(self.voice_source.currentText(),list(self.voice_files)) if mode=="tts" else ("",[])
        style=self._style()
        if not style:return
        channel=self.channels.resolved()
        if self._launch(lambda log: run_full_5step_pipeline(topic=topic,cb=log,audio_mode=mode,music_path=track,narration_source=source,narration_files=files,style_key=style[0],style_detail=style[1],channel_key=channel)):
            self.txt_log.clear()
            self._project = None
            self._shown_project_id = ""
            self._reset_view()

    def _on_step1(self) -> None:
        if self._is_busy():
            return
        topic = self.ed_topic.text().strip()
        channel=self.channels.resolved()
        existing = self._project
        if existing and existing.cuts:
            self._voices([])
        mode=self._audio_mode()
        music=self.music_file if mode=="music" else ""

        def _fn(log: Callable[[str], None]) -> ReelProject:
            p = existing or create_reel_project(topic=topic)  # 프로젝트 폴더 생성도 워커 스레드에서
            p.channel_key=channel
            p.audio_mode,p.music_path=mode,music
            p.narration_source,p.narration_files="",[]
            return step1_write_script(p, topic_hint=topic, cb=log)

        self._launch(_fn)

    def _on_step2(self) -> None:
        if self._is_busy() or not self._need("step1_script", "먼저 1단계 대본 작성을 성공적으로 실행해 주세요."):
            return
        p = self._project
        if not self._style(p,check=False):return
        assert p is not None
        self._launch(lambda log: step2_analyze_script(p, cb=log))

    def _on_step3(self) -> None:
        if self._is_busy() or not self._need("step2_analyze", "먼저 1~2단계(대본 작성·분석)를 성공적으로 실행해 주세요."):
            return
        p = self._project
        if not self._style(p,check=False):return
        assert p is not None
        if not self._audio_ready(p):return
        self._set_audio(p)
        self._launch(lambda log: step3_generate_assets(p, cb=log))

    def _on_step4(self) -> None:
        if self._is_busy() or not self._need("step3_assets", "먼저 3단계 생성을 완료해 주세요."):
            return
        p = self._project
        if not self._style(p,check=True):return
        assert p is not None
        self._launch(lambda log: step4_qa_check(p, cb=log))

    def _on_step5(self) -> None:
        if self._is_busy() or not self._need("step4_qa", "먼저 4단계 최종 검수를 성공적으로 실행해 주세요."):
            return
        p = self._project
        if not self._style(p,check=True):return
        assert p is not None
        if not self._audio_ready(p):return
        self._set_audio(p)
        self._sync_titles_from_ui()
        allow = False
        self._launch(lambda log: step5_fix_and_bake(p, auto_fix_mismatches=True, cb=log, allow_qa_fail=allow))

    def _on_regen_selected_cut(self) -> None:
        if self._is_busy() or self._project is None or not self._stage_done("step3_assets"):
            if not self._is_busy():
                QMessageBox.information(self, "안내", "먼저 3단계 생성을 완료해 주세요.")
            return
        row = self.tbl_cuts.currentRow()
        if row < 0 or row >= len(self._project.cuts):
            QMessageBox.information(self, "안내", "재생성할 컷을 표에서 선택해 주세요.")
            return
        p = self._project
        if not self._style(p,check=True):return
        cut_index = p.cuts[row].index

        def _do(log: Callable[[str], None]) -> ReelProject:
            cut = next((c for c in p.cuts if c.index == cut_index), None)
            if cut is None:
                raise RuntimeError(f"{cut_index}번 컷을 찾을 수 없습니다.")
            log(f"컷 {cut.index}번 이미지 재생성 중...")
            ok, _path, err = generate_cut_image_codex(p, cut, extra_fix=cut.qa_fix_prompt)
            if not ok:
                raise RuntimeError(err)
            cut.regen_count += 1
            cut.qa_pass = False
            p.stage_status["step5_bake"] = "pending"  # 이미 구운 MP4 는 낡은 결과
            p.save()
            log(f"컷 {cut.index}번 재생성 완료 — 4단계 재검수 실행 중...")
            return step4_qa_check(p, cb=log)

        self._launch(_do)

    def _on_open_folder(self) -> None:
        target = Path(self._project.work_dir) if (self._project and self._project.work_dir) else None
        open_folder_in_ui(target, self)

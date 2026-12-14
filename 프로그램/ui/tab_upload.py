"""탭 4: 폰 자동 업로드 + 다계정 실행 대기열 (책 7·8장 · 명령 06)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import app_paths
from core.storage import is_folder_already_uploaded, load_devices_map
from core.upload_worker import UploadJob, UploadWorker
from ui.collapsible_section import CollapsibleSection
from ui.folder_opener import open_folder_in_ui
from ui.step_progress_bar import StepProgressCard


class UploadTab(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.jobs: list[UploadJob] = []
        self.worker: UploadWorker | None = None
        self._build_ui()
        self.refresh_lists()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        self.progress_card = StepProgressCard(
            steps=["폰 사진 전송", "인스타 열기", "게시물 준비", "완료 (공유 직전)"],
            title="실시간 업로드 진행",
            default_status="폴더를 고르고 [대기열에 추가] → [대기열 업로드 시작]을 누르면 진행 단계가 표시됩니다.",
        )
        root.addWidget(self.progress_card)

        from ui.iphone_share import share
        from ui.mobile_actions import controls
        row=QHBoxLayout()
        qr=QPushButton("Android · iPhone 사진 및 영상 전송 QR")
        qr.clicked.connect(lambda:share(self))
        ios=QPushButton("iPhone 단계별 업로드 · WDA 필요")
        ios.clicked.connect(lambda:controls(self,self.ed_caption.text(),self.chk_practice.isChecked()))
        row.addWidget(qr)
        row.addWidget(ios)
        root.addLayout(row)
        root.addWidget(QLabel("iPhone은 별도 실기기 조작입니다. 아래 연습 체크 시 최종 공유가 차단됩니다. 드라이런은 Android 대기열 전용입니다."))
        top_box = QGroupBox("1. Android 사진 자동 전송 · 사진 선택과 공유는 휴대폰에서 직접 진행")
        form = QFormLayout(top_box)

        self.cmb_device = QComboBox()
        self.cmb_folder = QComboBox()
        self.btn_open_folder = QPushButton("완성 폴더 열기")
        self.btn_open_folder.clicked.connect(
            lambda _chk=False: open_folder_in_ui(self.cmb_folder.currentData(), self)
        )
        btn_refresh = QPushButton("기기/결과물 새로고침")
        btn_refresh.clicked.connect(self.refresh_lists)

        folder_row = QHBoxLayout()
        folder_row.addWidget(self.cmb_folder, 1)
        folder_row.addWidget(self.btn_open_folder)
        folder_row.addWidget(btn_refresh)

        self.ed_music = QLineEdit("긴장감 있는 배경음악")
        self.ed_caption = QLineEdit("오늘 내용 꼭 저장해 두고 주변에도 공유해 보세요. #정보 #꿀팁 #생활상식")

        opt_row = QHBoxLayout()
        self.chk_dry = QCheckBox("Android 드라이런(시뮬레이션)")
        self.chk_dry.setChecked(True)
        self.chk_practice = QCheckBox("공유 직전까지만 연습 (책 권장)")
        self.chk_practice.setChecked(True)
        self.chk_step = QCheckBox("단계별 확인하며 진행")
        self.chk_step.setChecked(True)
        opt_row.addWidget(self.chk_dry)
        opt_row.addWidget(self.chk_practice)
        opt_row.addWidget(self.chk_step)

        form.addRow("업로드할 폰/계정:", self.cmb_device)
        form.addRow("결과물 캐러셀 폴더:", folder_row)
        form.addRow("추가할 음원 검색어:", self.ed_music)
        form.addRow("게시물 설명글/해시태그:", self.ed_caption)
        form.addRow("실행 안전 옵션:", opt_row)

        btn_add = QPushButton("다계정 업로드 대기열에 추가")
        btn_add.clicked.connect(self.on_add_job)
        form.addRow("", btn_add)
        root.addWidget(top_box)

        q_box = QGroupBox("2. 다계정 순차 업로드 대기열")
        q_lay = QVBoxLayout(q_box)
        self.tbl_queue = QTableWidget(0, 5)
        self.tbl_queue.setHorizontalHeaderLabels(["폰(Serial)", "계정", "결과물 폴더", "음원", "실행 방식"])
        self.tbl_queue.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        q_lay.addWidget(self.tbl_queue)

        q_btns = QHBoxLayout()
        self.btn_run = QPushButton("대기열 업로드 시작")
        self.btn_run.setStyleSheet("background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px;")
        self.btn_run.clicked.connect(self.on_start_upload)
        self.btn_next_step = QPushButton("다음 단계 확인/진행")
        self.btn_next_step.setEnabled(False)
        self.btn_next_step.clicked.connect(self.on_approve_step)
        self.btn_stop = QPushButton("즉시 중지")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.on_stop)
        btn_clear = QPushButton("대기열 비우기")
        btn_clear.clicked.connect(self.on_clear_queue)
        q_btns.addWidget(self.btn_run)
        q_btns.addWidget(self.btn_next_step)
        q_btns.addWidget(self.btn_stop)
        q_btns.addStretch()
        q_btns.addWidget(btn_clear)
        q_lay.addLayout(q_btns)
        root.addWidget(q_box)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        self.log_view.setPlaceholderText("사진 전송과 휴대폰 확인 단계가 표시됩니다.")
        self.log_section = CollapsibleSection("실행 로그 보기", expanded=False)
        self.log_section.add_widget(self.log_view)
        root.addWidget(self.log_section)
        root.addStretch(1)

    def refresh_lists(self) -> None:
        devices_map = load_devices_map()
        self.cmb_device.clear()
        for serial, info in devices_map.items():
            acc = info.get("account") or "계정 미지정"
            self.cmb_device.addItem(f"{serial} ({acc})", (serial, acc))
        if self.cmb_device.count() == 0:
            self.cmb_device.addItem("SIM-GALAXY-A30-01 (연습용 가상 폰)", ("SIM-GALAXY-A30-01", "연습계정"))

        self.cmb_folder.clear()
        if app_paths.OUTPUT_DIR.exists():
            dirs = sorted([d for d in app_paths.OUTPUT_DIR.iterdir() if d.is_dir()], key=lambda p: p.name)
            for d in dirs:
                uploaded_tag = " [이미 올림]" if is_folder_already_uploaded(d.name) else ""
                self.cmb_folder.addItem(f"{d.name}{uploaded_tag}", str(d))

    def on_add_job(self) -> None:
        dev_data = self.cmb_device.currentData()
        folder_str = self.cmb_folder.currentData()
        if not dev_data or not folder_str:
            QMessageBox.warning(self, "선택 필요", "폰과 결과물 캐러셀 폴더를 먼저 선택해 주세요.")
            return
        serial, account = dev_data
        folder = Path(folder_str)
        if is_folder_already_uploaded(folder.name):
            QMessageBox.warning(
                self,
                "중복 업로드 금지 (책 8장)",
                f"'{folder.name}'은(는) 이미 06_기록/업로드_기록.md에 기록되어 있어 다시 올릴 수 없습니다.",
            )
            return
        if any(j.folder_path.name == folder.name for j in self.jobs):
            QMessageBox.warning(
                self,
                "대기열 중복",
                f"'{folder.name}'은(는) 이미 업로드 대기열에 추가되어 있습니다.",
            )
            return

        job = UploadJob(
            serial=serial,
            account=account,
            folder_path=folder,
            music_keyword=self.ed_music.text().strip(),
            caption=self.ed_caption.text().strip(),
            practice_before_share=self.chk_practice.isChecked(),
            step_confirm=self.chk_step.isChecked(),
            dry_run=self.chk_dry.isChecked(),
        )
        self.jobs.append(job)
        r = self.tbl_queue.rowCount()
        self.tbl_queue.insertRow(r)
        mode_txt = "시뮬레이션" if job.dry_run else ("공유직전 연습" if job.practice_before_share else "실제 업로드")
        for c, val in enumerate([serial, account, folder.name, job.music_keyword, mode_txt]):
            item = QTableWidgetItem(val)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_queue.setItem(r, c, item)

    def on_clear_queue(self) -> None:
        self.jobs.clear()
        self.tbl_queue.setRowCount(0)

    def on_start_upload(self) -> None:
        if not self.jobs:
            QMessageBox.information(self, "대기열 비어 있음", "먼저 [다계정 업로드 대기열에 추가]를 눌러 주세요.")
            return
        self.log_view.clear()
        self.progress_card.set_step(0, 10, "▶ 1단계: 폰으로 사진 전송 준비 중...")
        self.btn_run.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.worker = UploadWorker(list(self.jobs), self)
        self.worker.log_signal.connect(self.log_view.append)
        self.worker.progress_signal.connect(self._on_upload_progress)
        self.worker.step_confirm_signal.connect(self._on_step_confirm)
        self.worker.finished_signal.connect(self._on_finished)
        self.worker.start()

    def _on_upload_progress(self, step_idx: int, percent: int, status_text: str) -> None:
        self.progress_card.set_step(step_idx, percent, status_text)

    def _on_step_confirm(self, msg: str) -> None:
        self.progress_card.set_step(2, 75, msg)
        self.log_view.append(f"[단계 확인 대기] {msg}")
        self.btn_next_step.setEnabled(True)

    def on_approve_step(self) -> None:
        if self.worker:
            self.btn_next_step.setEnabled(False)
            self.worker.approve_next_step()

    def on_stop(self) -> None:
        if self.worker:
            self.worker.stop()

    def _on_finished(self, ok: bool, msg: str) -> None:
        self.btn_run.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.btn_next_step.setEnabled(False)
        if ok:
            self.progress_card.set_completed(f"✓ 4단계 완료! {msg}")
        else:
            self.progress_card.set_error(None, f"✕ {msg}")
        self.log_view.append(f"[종료] {msg}")
        self.refresh_lists()

    def select_folder(self, folder_path: str) -> None:
        """방금 생성된 캐러셀 폴더를 드롭다운에서 자동으로 선택합니다."""
        self.refresh_lists()
        if not folder_path:
            return
        idx = self.cmb_folder.findData(folder_path)
        if idx >= 0:
            self.cmb_folder.setCurrentIndex(idx)
            folder_name = Path(folder_path).name
            self.progress_card.reset(
                f"✓ '{folder_name}' 폴더가 선택되었습니다. [다계정 업로드 대기열에 추가] → [대기열 업로드 시작]을 누르세요."
            )

    def enqueue_from_command(self, payload: dict, auto_start: bool = False) -> None:
        """명령문 06 자동 실행 엔진에서 전달받은 작업으로 대기열을 채우고 필요 시 즉시 시작합니다."""
        self.refresh_lists()
        serial = str(payload.get("serial") or "")
        for i in range(self.cmb_device.count()):
            data = self.cmb_device.itemData(i)
            if isinstance(data, tuple) and data[0] == serial:
                self.cmb_device.setCurrentIndex(i)
                break
        folder_path = str(payload.get("folder_path") or "")
        if folder_path:
            idx = self.cmb_folder.findData(folder_path)
            if idx >= 0:
                self.cmb_folder.setCurrentIndex(idx)
        if payload.get("music_keyword"):
            self.ed_music.setText(str(payload["music_keyword"]))
        if payload.get("caption"):
            self.ed_caption.setText(str(payload["caption"]))
        self.chk_dry.setChecked(bool(payload.get("dry_run", True)))
        self.chk_practice.setChecked(bool(payload.get("practice_before_share", True)))
        self.chk_step.setChecked(False)
        if folder_path and not any(j.folder_path.name == Path(folder_path).name for j in self.jobs):
            self.on_add_job()
        if auto_start and self.jobs and self.btn_run.isEnabled():
            self.on_start_upload()

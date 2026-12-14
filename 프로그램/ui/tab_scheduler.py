"""탭 5: 자동 제작 (원클릭 다량 자동 제작 + 매일 정해진 시간 자동 제작 예약)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import app_paths
from core.carousel_maker import CarouselConfig, generate_carousel_folder
from core.command_engine import execute_builtin_command
from core.connectors import IMAGE_STYLE_OPTIONS, load_connectors_config, normalize_image_style
from ui.kalcopy_selector import KalcopySelector
from core.scheduler_manager import (
    ScheduleItem,
    compute_jittered_time,
    create_schedule,
    load_schedules,
    register_windows_autostart_task,
    save_schedules,
)
from core.storage import append_used_topic, load_devices_map
from core.topic_recommender import generate_topic_recommendations, search_topics
from ui.collapsible_section import CollapsibleSection
from ui.folder_opener import open_folder_in_ui
from ui.theme import GRADIENT_PRIMARY, GRADIENT_PRIMARY_HOVER

MODE_OPTIONS = [
    "자동 추천 혼합",
    "연예인 이슈",
    "이슈성(명령 05)",
    "정보성 꿀팁(명령 04)",
    "유튜브 재가공(명령 02)",
    "국뽕 확장(명령 07)",
]

CATEGORY_OPTIONS = [
    "전체",
    "연예인",
    "시니어",
    "이슈성",
    "정보성",
    "생활꿀팁",
    "직접 입력",
]

MODE_TO_CMD = {
    "연예인 이슈": "05",
    "이슈성(명령 05)": "05",
    "정보성 꿀팁(명령 04)": "04",
    "유튜브 재가공(명령 02)": "02",
    "국뽕 확장(명령 07)": "07",
}


class BatchAutoMakeWorker(QThread):
    """백그라운드에서 지정된 수량(1~20편)만큼 소재 수집·사진 수집·4:5 카드뉴스 제작을 연속 수행합니다."""

    progress_changed = Signal(int, int, str)  # current, total, status_text
    item_finished = Signal(str, str)  # title, out_dir
    completed = Signal(list, str)  # created_dirs, summary_msg
    failed = Signal(str)

    def __init__(
        self,
        mode_type: str,
        category: str,
        keyword: str,
        count: int,
        fetch_images: bool,
        account_name: str = "다시보기 연구소",
        image_style: str = "photo",
        custom_style_prompt: str = "",
        channel_key: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.mode_type = mode_type
        self.category = category
        self.keyword = keyword.strip()
        self.count = max(1, min(20, int(count)))
        self.fetch_images = bool(fetch_images)
        self.account_name = account_name or "다시보기 연구소"
        self.image_style = normalize_image_style(image_style)
        self.channel_key=channel_key
        self.custom_style_prompt = (custom_style_prompt or "").strip()

    def _collect_seed_topics(self) -> list[dict[str, str]]:
        """키워드 또는 카테고리 기반으로 제작할 소재 목록을 확보합니다."""
        seeds: list[dict[str, str]] = []
        search_q = self.keyword
        if not search_q and self.category not in ("전체", "직접 입력"):
            search_q = self.category

        if search_q:
            res = search_topics(query=search_q, source="전체", limit=max(12, self.count + 4), use_network=True, timeout=8)
            for it in res.items:
                seeds.append(
                    {
                        "title": it.title,
                        "source_link": it.source_link,
                        "cmd_id": MODE_TO_CMD.get(self.mode_type, it.cmd_id or "05"),
                    }
                )
        else:
            pref = "연예인" if self.mode_type == "연예인 이슈" else "전체"
            res = generate_topic_recommendations(
                target_count=max(50, self.count),
                use_network=True,
                use_ai=False,
                timeout=8,
                preferred_category=pref,
                per_category=10,
            )
            for it in res.items:
                seeds.append(
                    {
                        "title": it.title,
                        "source_link": it.source_link,
                        "cmd_id": MODE_TO_CMD.get(self.mode_type, it.cmd_id or "05"),
                    }
                )

        # 수량이 부족하면 키워드 변형 또는 추천 풀에서 보충
        idx = 1
        while len(seeds) < self.count:
            base = self.keyword or (self.category if self.category not in ("전체", "직접 입력") else "오늘의 핵심 이슈")
            cmd_id = MODE_TO_CMD.get(self.mode_type, "05")
            seeds.append(
                {
                    "title": f"{base} 핵심 정리 #{idx}",
                    "source_link": "",
                    "cmd_id": cmd_id,
                }
            )
            idx += 1
        return seeds[: self.count]

    def run(self) -> None:
        try:
            self.progress_changed.emit(0, self.count, "▶ 자동 제작할 소재와 관련 자료를 모으는 중...")
            seeds = self._collect_seed_topics()
            created_dirs: list[str] = []

            for idx, seed in enumerate(seeds, start=1):
                title = seed["title"]
                link = seed["source_link"]
                cmd_id = MODE_TO_CMD.get(self.mode_type, seed.get("cmd_id") or "05")

                self.progress_changed.emit(
                    idx - 1,
                    self.count,
                    f"▶ {idx}/{self.count}편 제작 중: {title[:26]}...",
                )
                u_input = f"{title}\n{link}".strip() if link else title
                from core.channel_style import choose,REFS
                channel=choose(self.channel_key,title)
                if channel:self.progress_changed.emit(idx-1,self.count,f"{idx}/{self.count} · {REFS[channel]['name']} · {title[:22]}")
                res = execute_builtin_command(cmd_id, user_input=u_input, account_name=self.account_name,extra={"channel_key":channel})
                if not res.ok or not res.slides:
                    self.progress_changed.emit(idx, self.count, f"✗ {idx}/{self.count}편 건너뜀 ({title[:20]}): {res.summary or res.ai_note or '대본 생성 실패'}")
                    continue

                conn_cfg = load_connectors_config()
                use_ai_bg = bool(conn_cfg.get("image_gen", {}).get("auto_generate_bg", False))
                cfg = CarouselConfig(
                    account_name=self.account_name,
                    topic_title=res.topic_title or title,
                    mode=res.mode_label or self.mode_type,
                    source_link=res.source_link or link,
                    use_ai_images=use_ai_bg,
                    auto_fetch_media=self.fetch_images,
                    image_style=self.image_style,
                    custom_style_prompt=self.custom_style_prompt,
                    channel_key=channel,
                    slides=res.slides,
                )
                try:
                    out_dir, _paths, _sheet = generate_carousel_folder(cfg)
                except Exception as exc:
                    # 한 편이 실패해도 나머지 편은 계속 만든다.
                    self.progress_changed.emit(idx, self.count, f"✗ {idx}/{self.count}편 실패 ({title[:20]}): {exc}")
                    continue
                append_used_topic(
                    account=cfg.account_name,
                    mode=cfg.mode,
                    topic=cfg.topic_title,
                    link=cfg.source_link,
                    output_folder=out_dir.name,
                )
                created_dirs.append(str(out_dir))
                self.item_finished.emit(cfg.topic_title, str(out_dir))
                self.progress_changed.emit(
                    idx,
                    self.count,
                    f"✓ {idx}/{self.count}편 완성 ({cfg.topic_title[:24]})",
                )

            msg = f"총 {len(created_dirs)}편 자동 제작이 완료되었습니다!"
            self.completed.emit(created_dirs, msg)
        except Exception as exc:
            self.failed.emit(f"자동 제작 중 오류: {exc}")


class SchedulerTab(QWidget):
    """자동 제작 (즉시 N편 자동 제작 + 매일 정해진 시각 자동 제작 예약)."""

    trigger_cookie_signal = Signal(str, int)  # 하위 호환 유지
    carousel_generated = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.schedules: list[ScheduleItem] = load_schedules()
        self._batch_worker: BatchAutoMakeWorker | None = None
        self._last_batch_dir: str = str(app_paths.OUTPUT_DIR)
        self._build_ui()
        self.refresh_table()
        self.refresh_devices()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._on_tick)
        self.timer.start(15000)

    def _build_ui(self) -> None:
        from PySide6.QtWidgets import QScrollArea,QTabWidget,QGridLayout
        shell=QVBoxLayout(self);shell.setContentsMargins(0,0,0,0)
        area=QScrollArea();area.setWidgetResizable(True);area.setFrameShape(QFrame.Shape.NoFrame)
        body=QWidget();area.setWidget(body);shell.addWidget(area)
        root=QVBoxLayout(body);root.setContentsMargins(5,4,8,6)
        root.setSpacing(10)

        heading=QHBoxLayout()
        title=QLabel("자동 제작");title.setStyleSheet("color:#172747;font-size:22px;font-weight:bold")
        heading.addWidget(title)
        heading.addSpacing(10);heading.addWidget(QLabel("4:5 카드뉴스   ·   결과물은 완성 폴더에 저장됩니다."))
        heading.addStretch()
        root.addLayout(heading)
        cfg_box=QGroupBox("제작 설정")
        form=QGridLayout(cfg_box)
        form.setContentsMargins(16,20,16,14);form.setHorizontalSpacing(12);form.setVerticalSpacing(10)
        form.setColumnStretch(1,2);form.setColumnStretch(3,3)
        self.cmb_mode_type = QComboBox()
        self.cmb_mode_type.addItems(MODE_OPTIONS)

        topic_row = QHBoxLayout()
        self.cmb_category = QComboBox()
        self.cmb_category.addItems(CATEGORY_OPTIONS)
        self.cmb_category.setMaximumWidth(140)
        self.ed_keyword = QLineEdit()
        self.ed_keyword.setPlaceholderText("예: 베스티, 시니어 건강 (비워두면 실시간 추천 소재에서 자동 선택)")
        topic_row.addWidget(self.cmb_category)
        topic_row.addWidget(self.ed_keyword, 1)

        opt_row = QHBoxLayout()
        self.spin_count = QSpinBox()
        self.spin_count.setRange(1, 20)
        self.spin_count.setValue(3)
        self.spin_count.setSuffix(" 편")
        self.spin_count.valueChanged.connect(self._update_now_button_text)

        self.chk_fetch_images = QCheckBox("관련 사진 자동 수집")
        self.chk_fetch_images.setChecked(True)
        self.chk_fetch_images.setStyleSheet("font-weight: bold; color: #1E293B;")

        self.cmb_account = QComboBox()
        self.cmb_account.setMinimumWidth(180)
        style_row = QHBoxLayout()
        self.cmb_image_style = QComboBox()
        for k, label in IMAGE_STYLE_OPTIONS:
            self.cmb_image_style.addItem(label, k)
        self.cmb_image_style.setMinimumWidth(210)
        self.ed_custom_style = QLineEdit()
        self.ed_custom_style.setPlaceholderText("직접 화풍 문구(선택 · 예: 지브리풍 따뜻한 수채화)")
        style_row.addWidget(self.cmb_image_style)
        style_row.addWidget(self.ed_custom_style, 1)

        # 즉시 실행 바
        now_row = QHBoxLayout()
        self.btn_run_now = QPushButton("⚡ 지금 바로 3편 자동 제작 시작")
        self.btn_run_now.setMinimumHeight(42)
        self.btn_run_now.setStyleSheet(
            f"QPushButton {{ background: {GRADIENT_PRIMARY}; color: #FFFFFF; border: none; "
            "border-radius: 10px; font-size: 14px; font-weight: bold; padding: 8px 20px; }}"
            f"QPushButton:hover {{ background: {GRADIENT_PRIMARY_HOVER}; }}"
            "QPushButton:disabled { background: #94A3B8; }"
        )
        self.btn_run_now.clicked.connect(self.on_run_batch_now)

        self.btn_open_batch_folder = QPushButton("📂 완성 폴더 바로 열기")
        self.btn_open_batch_folder.setMinimumHeight(42)
        self.btn_open_batch_folder.setStyleSheet(
            "QPushButton { background-color: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; "
            "border-radius: 10px; font-size: 13px; font-weight: bold; padding: 8px 16px; }"
            "QPushButton:hover { background-color: #D1FAE5; }"
        )
        self.btn_open_batch_folder.clicked.connect(
            lambda _chk=False: open_folder_in_ui(self._last_batch_dir, self)
        )
        now_row.addWidget(self.btn_run_now, 2)
        now_row.addWidget(self.btn_open_batch_folder, 1)

        # 매일 예약 바
        sched_row = QHBoxLayout()
        self.ed_time = QLineEdit("08:00")
        self.ed_time.setMaximumWidth(80)
        self.spin_jitter = QSpinBox()
        self.spin_jitter.setRange(3, 10)
        self.spin_jitter.setValue(7)
        self.spin_jitter.setSuffix("분")
        self.ed_memo = QLineEdit()
        self.ed_memo.setPlaceholderText("예약 메모 (예: 매일 아침 연예·이슈 3편 자동 제작)")
        btn_add = QPushButton("예약 추가")
        btn_add.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; border-radius: 8px; padding: 7px 14px; font-weight: bold;"
        )
        btn_add.clicked.connect(self.on_add)
        btn_win = QPushButton("Windows 시작 시 실행")
        btn_win.clicked.connect(self.on_register_windows)

        sched_row.addWidget(QLabel("시작 시각"))
        sched_row.addWidget(self.ed_time)
        sched_row.addWidget(QLabel("변동 ±"))
        sched_row.addWidget(self.spin_jitter)
        sched_row.addWidget(self.ed_memo, 1)
        sched_row.addWidget(btn_add)
        from ui.four_pack import button
        heading.addWidget(button(self,self.pack_context))
        heading.addWidget(btn_win)

        form.addWidget(QLabel("계정"),0,0);form.addWidget(self.cmb_account,0,1)
        form.addWidget(QLabel("제작 방식"),0,2);form.addWidget(self.cmb_mode_type,0,3)
        form.addWidget(QLabel("수량"),0,4);form.addWidget(self.spin_count,0,5)
        form.addWidget(QLabel("소재"),1,0);form.addLayout(topic_row,1,1,1,5)
        form.addWidget(QLabel("그림체"),2,0);form.addLayout(style_row,2,1,1,3)
        form.addWidget(self.chk_fetch_images,2,4,1,2)
        self.ed_keyword.setPlaceholderText("키워드를 입력하거나 비워 두면 추천 소재에서 고릅니다.")
        self.ed_custom_style.setPlaceholderText("추가 스타일 설명 (선택)")
        self.design_section=CollapsibleSection("디자인 세부 설정 · 템플릿, 글꼴, 글자 크기",expanded=False)
        self.kalcopy_selector=KalcopySelector(show_preview=False)
        self.design_section.add_widget(self.kalcopy_selector)
        from ui.channel_picker import ChannelPicker
        self.channels=ChannelPicker(self.ed_keyword.text)
        self.ed_keyword.textChanged.connect(self.channels.refresh)
        form.addWidget(self.channels,3,0,1,6)
        form.addWidget(self.design_section,4,0,1,6)
        root.addWidget(cfg_box)
        self.run_tabs=QTabWidget()
        immediate=QWidget();daily=QWidget()
        QVBoxLayout(immediate).addLayout(now_row)
        QVBoxLayout(daily).addLayout(sched_row)
        self.run_tabs.addTab(immediate,"바로 제작")
        self.run_tabs.addTab(daily,"매일 예약")
        self.run_tabs.setFixedHeight(108)
        root.addWidget(self.run_tabs)
        self._update_now_button_text(self.spin_count.value())
        self.refresh_default_image_style()

        # 실시간 자동 제작 진행 바
        prog_card = QFrame()
        prog_card.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #CBD5E1; border-radius: 10px; }"
        )
        prog_lay = QVBoxLayout(prog_card)
        prog_lay.setContentsMargins(12, 8, 12, 8)
        prog_lay.setSpacing(6)
        self.lbl_batch_status = QLabel("대기 중 · 설정을 확인하고 바로 제작 또는 매일 예약을 선택하세요.")
        self.lbl_batch_status.setStyleSheet("font-size: 12px; font-weight: bold; color: #334155; border: none;")
        self.progress_batch = QProgressBar()
        self.progress_batch.setRange(0, 100)
        self.progress_batch.setValue(0)
        self.progress_batch.setFixedHeight(10)
        self.progress_batch.setTextVisible(False)
        self.progress_batch.setStyleSheet(
            "QProgressBar { background-color: #E2E8F0; border: none; border-radius: 5px; }"
            "QProgressBar::chunk { background-color: #2563EB; border-radius: 5px; }"
        )
        prog_lay.addWidget(self.lbl_batch_status)
        prog_lay.addWidget(self.progress_batch)
        root.addWidget(prog_card)

        # 2. 등록된 자동 제작 예약 목록
        tbl_box = QGroupBox("매일 예약")
        tbl_lay = QVBoxLayout(tbl_box)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(
            ["상태","계정","제작 방식","소재","수량","기준 시각","예정 시각","마지막 실행일"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(138)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.empty=QLabel("예약이 없습니다.  위의 ‘매일 예약’에서 시작 시각을 설정하세요.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter);self.empty.setMinimumHeight(95)
        self.empty.setStyleSheet("color:#64748B;background:#f7f9ff;border-radius:8px")
        tbl_lay.addWidget(self.empty,1)
        tbl_lay.addWidget(self.table)

        act_row = QHBoxLayout()
        btn_toggle = QPushButton("예약 켜기 / 끄기")
        btn_toggle.clicked.connect(self.on_toggle_selected)
        btn_reroll = QPushButton("오늘 시각 다시 정하기")
        btn_reroll.clicked.connect(self.on_reroll_selected)
        btn_del = QPushButton("선택 삭제")
        btn_del.clicked.connect(self.on_delete_selected)
        act_row.addWidget(btn_toggle)
        act_row.addWidget(btn_reroll)
        act_row.addStretch()
        act_row.addWidget(btn_del)
        self.actions=[btn_toggle,btn_reroll,btn_del]
        self.table.itemSelectionChanged.connect(self._sync_actions)
        tbl_lay.addLayout(act_row)
        root.addWidget(tbl_box, 1)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(140)
        self.log_view.setPlaceholderText("자동 제작 진행 내역과 예약 실행 기록이 여기에 남습니다.")
        self.log_section = CollapsibleSection("자동 제작 실행 로그 보기", expanded=False)
        self.log_section.add_widget(self.log_view)
        root.addWidget(self.log_section)

    def _update_now_button_text(self, val: int) -> None:
        self.btn_run_now.setText(f"{val}편 제작 시작")

    def refresh_default_image_style(self) -> None:
        img_cfg = load_connectors_config().get("image_gen", {})
        style_key = normalize_image_style(str(img_cfg.get("image_style") or "photo"))
        for i in range(self.cmb_image_style.count()):
            if self.cmb_image_style.itemData(i) == style_key:
                self.cmb_image_style.setCurrentIndex(i)
                break
        self.ed_custom_style.setText(str(img_cfg.get("custom_style_prompt") or "").strip())

    def refresh_devices(self) -> None:
        devices_map = load_devices_map()
        self.cmb_account.clear()
        seen: set[str] = set()
        for serial, info in devices_map.items():
            acc = (info.get("account") or "").strip() or "다시보기 연구소"
            if acc not in seen:
                seen.add(acc)
                self.cmb_account.addItem(acc, (serial, acc))
        if self.cmb_account.count() == 0:
            self.cmb_account.addItem("다시보기 연구소", ("SIM-GALAXY-A30-01", "다시보기 연구소"))

    def _auto_make_schedules(self) -> list[ScheduleItem]:
        """자동 제작 예약만 추려 반환합니다(과거 쿠키/업로드 예약은 목록에서 제외)."""
        return [it for it in self.schedules if it.task_type == "자동 제작"]

    def refresh_table(self) -> None:
        entries=self._auto_make_schedules()
        self.table.setVisible(bool(entries));self.empty.setVisible(not entries)
        self.table.setRowCount(0)
        self._sync_actions()
        for it in self._auto_make_schedules():
            r = self.table.rowCount()
            self.table.insertRow(r)
            topic_desc = f"{it.category}" + (f" · {it.keyword}" if it.keyword else " · 자동추천")
            if it.channel_key:
                from core.channel_style import REFS
                topic_desc+=" · "+REFS.get(it.channel_key,{}).get("name","소재별 스타일 추천")
            vals = [
                "사용 중" if it.enabled else "꺼짐",it.account,
                it.mode_type,
                topic_desc,
                f"{it.count}편",
                it.base_time,
                it.next_effective_time,
                it.last_run_date or "-",
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, it.id)
                item.setToolTip(str(v)+("\n"+it.memo if it.memo else ""))
                self.table.setItem(r, c, item)

    def _sync_actions(self):
        selected=bool(self.table.selectionModel().selectedRows())
        for btn in self.actions:btn.setEnabled(selected)

    def _start_batch(
        self,
        mode_type: str,
        category: str,
        keyword: str,
        count: int,
        fetch_images: bool,
        account_name: str,
        image_style: str = "photo",
        custom_style_prompt: str = "",
        channel_key: str = "",
    ) -> None:
        if self._batch_worker and self._batch_worker.isRunning():
            QMessageBox.information(self, "진행 중", "현재 자동 제작이 진행 중입니다. 완료 후 다시 시도해 주세요.")
            return
        self.btn_run_now.setEnabled(False)
        self.progress_batch.setRange(0, max(1, count))
        self.progress_batch.setValue(0)
        self.lbl_batch_status.setText(f"▶ {count}편 자동 제작을 시작합니다...")

        worker = BatchAutoMakeWorker(
            mode_type=mode_type,
            category=category,
            keyword=keyword,
            count=count,
            fetch_images=fetch_images,
            account_name=account_name,
            image_style=image_style,
            channel_key=channel_key,
            custom_style_prompt=custom_style_prompt,
            parent=self,
        )
        worker.progress_changed.connect(self._on_batch_progress)
        worker.item_finished.connect(self._on_batch_item_finished)
        worker.completed.connect(self._on_batch_completed)
        worker.failed.connect(self._on_batch_failed)
        worker.finished.connect(self._batch_finished)
        worker.finished.connect(worker.deleteLater)
        self._batch_worker = worker
        worker.start()

    def pack_context(self):
        return self.ed_keyword.text(),self.channels.key() or "auto",str(self.cmb_image_style.currentData() or "")+" "+self.ed_custom_style.text()

    def on_run_batch_now(self) -> None:
        dev = self.cmb_account.currentData()
        account = dev[1] if dev else "다시보기 연구소"
        self._start_batch(
            mode_type=self.cmb_mode_type.currentText(),
            category=self.cmb_category.currentText(),
            keyword=self.ed_keyword.text().strip(),
            count=self.spin_count.value(),
            fetch_images=self.chk_fetch_images.isChecked(),
            account_name=account,
            image_style=str(self.cmb_image_style.currentData() or "photo"),
            channel_key=self.channels.key(),
            custom_style_prompt=self.ed_custom_style.text().strip(),
        )

    def _on_batch_progress(self, cur: int, total: int, text: str) -> None:
        self.progress_batch.setRange(0, max(1, total))
        self.progress_batch.setValue(cur)
        self.lbl_batch_status.setText(text)

    def _on_batch_item_finished(self, title: str, out_dir: str) -> None:
        self._last_batch_dir = out_dir
        qa_note = ""
        try:
            from core.auto_qa_gate import load_qa_report

            rep = load_qa_report(Path(out_dir))
            if rep is not None and rep.badge_text:
                qa_note = f" | {rep.badge_text}"
        except Exception as exc:
            logging.debug("자동 검수 결과 로드 건너뜀: %s", exc)
        self.log_view.append(f"[제작 완료] {title} → {out_dir}{qa_note}")
        self.carousel_generated.emit(out_dir)

    def _on_batch_completed(self, created_dirs: list, summary_msg: str) -> None:
        self.btn_run_now.setEnabled(True)
        self.progress_batch.setValue(self.progress_batch.maximum())
        qa_pass = 0
        try:
            from core.auto_qa_gate import load_qa_report

            for d in created_dirs:
                rep = load_qa_report(Path(d))
                if rep is not None and rep.passed:
                    qa_pass += 1
        except Exception as exc:
            logging.debug("일괄 자동 검수 집계 건너뜀: %s", exc)
        qa_suffix = f" · 자동 검수 {qa_pass}/{len(created_dirs)}편 통과" if created_dirs else ""
        self.lbl_batch_status.setText(f"✓ {summary_msg}{qa_suffix} ([완성 폴더 바로 열기]를 눌러 확인하세요)")
        if created_dirs:
            self._last_batch_dir = str(Path(created_dirs[-1]).parent)

    def _on_batch_failed(self, err_msg: str) -> None:
        self.btn_run_now.setEnabled(True)
        self.lbl_batch_status.setText(f"✕ {err_msg}")
        self.log_view.append(f"[오류] {err_msg}")

    def on_add(self) -> None:
        dev = self.cmb_account.currentData()
        serial, account = dev if dev else ("SIM-GALAXY-A30-01", "다시보기 연구소")
        base_t = self.ed_time.text().strip()
        import re
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",base_t):
            QMessageBox.warning(self, "시각 형식 오류", "기준 시각은 08:00 처럼 HH:MM 형식으로 입력해 주세요.")
            return
        item = create_schedule(
            task_type="자동 제작",
            serial=serial,
            account=account,
            base_time=base_t,
            jitter_minutes=self.spin_jitter.value(),
            memo=self.ed_memo.text().strip(),
            mode_type=self.cmb_mode_type.currentText(),
            category=self.cmb_category.currentText(),
            keyword=self.ed_keyword.text().strip(),
            count=self.spin_count.value(),
            fetch_images=self.chk_fetch_images.isChecked(),
            image_style=str(self.cmb_image_style.currentData() or "photo"),
            channel_key=self.channels.key(),
            custom_style_prompt=self.ed_custom_style.text().strip(),
        )
        self.schedules.append(item)
        save_schedules(self.schedules)
        self.refresh_table()
        self.log_view.append(
            f"[예약 등록] {item.mode_type} ({item.count}편) | 기준 {item.base_time} → 오늘 적용 {item.next_effective_time}"
        )

    def _selected_schedule(self) -> ScheduleItem | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        first_cell = self.table.item(rows[0].row(), 0)
        if not first_cell:
            return None
        sid = first_cell.data(Qt.ItemDataRole.UserRole)
        for it in self.schedules:
            if it.id == sid:
                return it
        return None

    def on_toggle_selected(self) -> None:
        it = self._selected_schedule()
        if not it:
            return
        it.enabled = not it.enabled
        save_schedules(self.schedules)
        self.refresh_table()

    def on_reroll_selected(self) -> None:
        it = self._selected_schedule()
        if not it:
            return
        it.next_effective_time = compute_jittered_time(it.base_time, it.jitter_minutes)
        save_schedules(self.schedules)
        self.refresh_table()

    def on_delete_selected(self) -> None:
        it = self._selected_schedule()
        if not it:
            return
        if QMessageBox.question(self,"예약 삭제",f"{it.account} · {it.base_time} 예약을 삭제할까요?")!=QMessageBox.StandardButton.Yes:return
        self.schedules = [x for x in self.schedules if x.id != it.id]
        save_schedules(self.schedules)
        self.refresh_table()

    def on_register_windows(self) -> None:
        ok, msg = register_windows_autostart_task()
        if ok:
            QMessageBox.information(self, "자동 시작 등록 완료", msg)
            self.log_view.append(f"[시스템] {msg}")
        else:
            QMessageBox.warning(self, "등록 실패", msg)

    def _batch_finished(self):
        if self.sender() is self._batch_worker:self._batch_worker=None

    def _on_tick(self) -> None:
        if self._batch_worker is not None:return
        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        now_hms = now.strftime("%H:%M:%S")
        changed = False
        for it in self.schedules:
            if it.task_type != "자동 제작" or not it.enabled or it.last_run_date == today:
                continue
            if it.next_effective_time and now_hms >= it.next_effective_time:
                it.last_run_date = today
                it.next_effective_time = compute_jittered_time(it.base_time, it.jitter_minutes)
                changed = True
                self.log_view.append(
                    f"[예약 자동 제작 시작] {today} {now_hms} | {it.mode_type} · {it.count}편"
                )
                self._start_batch(
                    mode_type=it.mode_type,
                    category=it.category,
                    keyword=it.keyword,
                    count=it.count,
                    fetch_images=it.fetch_images,
                    account_name=it.account or "다시보기 연구소",
                    image_style=getattr(it, "image_style", "photo"),
                    channel_key=it.channel_key,
                    custom_style_prompt=getattr(it, "custom_style_prompt", ""),
                )
                break
        if changed:
            save_schedules(self.schedules)
            self.refresh_table()

    def reload_from_disk(self) -> None:
        """명령문 08 자동 실행 엔진이 저장한 스케줄 목록을 즉시 다시 불러옵니다."""
        self.schedules = load_schedules()
        self.refresh_devices()
        self.refresh_table()
        self.log_view.append("[연동] 자동 제작 예약 목록을 다시 불러왔습니다.")

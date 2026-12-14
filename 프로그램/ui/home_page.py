"""중앙 [홈] 시작 화면 — 가장 많이 누르는 핵심 작업과 오늘의 추천 소재만 깔끔하게 배치."""
from __future__ import annotations

from core import studio_ai as ai_session
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

import version
from core.connectors import load_connectors_config
from core.storage import load_devices_map
from core.topic_recommender import TopicRecommendation, TopicRecommendResult
from ui.folder_opener import open_folder_in_ui
from ui.theme import GRADIENT_PRIMARY, GRADIENT_PRIMARY_HOVER


class HomePage(QWidget):
    """좌측 사이드바 [홈] 선택 시 보이는 깔끔한 대시보드 시작 화면."""

    go_page = Signal(str)  # "content" | "cookie" | "upload" | "scheduler" | "devices" | "dashboard" | "settings"
    oneclick_requested = Signal()
    topic_create_requested = Signal(dict)
    search_requested = Signal(str, str)
    reset_search_requested = Signal()
    refresh_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._latest_topics: list[TopicRecommendation] = []
        self._home_filter: str = "전체"
        self._home_filter_btns: dict[str, QPushButton] = {}
        self._build_ui()
        self.refresh_summary()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")
        outer.addWidget(scroll)

        body = QWidget()
        body.setStyleSheet("background-color: transparent;")
        root = QVBoxLayout(body)
        root.setContentsMargins(24, 22, 24, 22)
        root.setSpacing(18)

        # 1. 상단 히어로 배너 (레퍼런스 스타일 보라→분홍→오렌지 그라데이션)
        hero = QFrame()
        hero.setStyleSheet(
            f"QFrame {{ background-color: {GRADIENT_PRIMARY}; border-radius: 18px; border: none; }}"
        )
        hero_lay = QHBoxLayout(hero)
        hero_lay.setContentsMargins(26, 22, 26, 22)
        hero_lay.setSpacing(16)

        hero_text = QVBoxLayout()
        hero_text.setSpacing(6)
        lbl_hero_title = QLabel("오늘도 꾸준히 자동화")
        lbl_hero_title.setStyleSheet(
            "color: #FFFFFF; font-size: 22px; font-weight: bold; background: transparent; border: none;"
        )
        lbl_hero_sub = QLabel("소재 추천부터 4:5 캐러셀 제작·폰 자동 업로드까지 한 번에 끝내세요.")
        lbl_hero_sub.setStyleSheet(
            "color: rgba(255, 255, 255, 0.92); font-size: 13px; background: transparent; border: none;"
        )
        lbl_hero_sub.setWordWrap(True)
        hero_text.addWidget(lbl_hero_title)
        hero_text.addWidget(lbl_hero_sub)
        hero_lay.addLayout(hero_text, 1)

        btn_hero = QPushButton("✨ 캐러셀 만들러 가기")
        btn_hero.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_hero.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #C026D3; border: none; "
            "border-radius: 12px; padding: 11px 20px; font-size: 13px; font-weight: bold; }"
            "QPushButton:hover { background-color: #FDF4FF; }"
        )
        btn_hero.clicked.connect(lambda: self.go_page.emit("content"))
        hero_lay.addWidget(btn_hero)
        root.addWidget(hero)

        # 2. 한눈에 보는 4칸 상태 요약 카드
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)

        self.card_ai, self.lbl_ai_val = self._make_stat_card("🤖", "#EEF2FF", "AI 연동", "확인 중...")
        self.card_dev, self.lbl_dev_val = self._make_stat_card("📱", "#EFF6FF", "등록한 폰", "0대")
        self.card_topic, self.lbl_topic_val = self._make_stat_card("💡", "#FFF7ED", "오늘 추천 소재", "불러오는 중...")
        self.card_ver, self.lbl_ver_val = self._make_stat_card("🚀", "#F0FDF4", "프로그램 버전", f"v{version.APP_VERSION}")

        for c in (self.card_ai, self.card_dev, self.card_topic, self.card_ver):
            stats_row.addWidget(c, 1)
        root.addLayout(stats_row)

        # 3. 하단 2열 핵심 영역 (왼쪽: 자주 누르는 실행 버튼 / 오른쪽: 오늘의 추천 소재 3~4개)
        lower = QHBoxLayout()
        lower.setSpacing(18)

        # 3-1. 왼쪽 핵심 실행 카드
        left_card = QFrame()
        left_card.setObjectName("CardFrame")
        left_lay = QVBoxLayout(left_card)
        left_lay.setContentsMargins(24, 24, 24, 24)
        left_lay.setSpacing(12)

        lbl_ready = QLabel("이 순서대로 하면 끝")
        lbl_ready.setStyleSheet("color: #0F172A; font-size: 18px; font-weight: bold; border: none;")
        lbl_ready_sub = QLabel("1 → 2 → 3 순서로 누르면 됩니다. 왼쪽 메뉴도 같은 순서예요.")
        lbl_ready_sub.setStyleSheet("color: #64748B; font-size: 12px; border: none;")
        left_lay.addWidget(lbl_ready)
        left_lay.addWidget(lbl_ready_sub)
        left_lay.addSpacing(4)

        sub_style = (
            "QPushButton { background-color: #F8FAFC; color: #1E293B; "
            "border: 1px solid #E2E8F0; border-radius: 10px; font-weight: bold; font-size: 13px; padding: 0 12px; }"
            "QPushButton:hover { background-color: #EEF2FF; border-color: #C7D2FE; color: #4338CA; }"
        )

        def step(num: str, title: str, desc: str) -> QVBoxLayout:
            box = QFrame()
            box.setStyleSheet("QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; }")
            row = QHBoxLayout(box)
            row.setContentsMargins(14, 12, 14, 12)
            row.setSpacing(12)
            badge = QLabel(num)
            badge.setFixedSize(30, 30)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                "background-color: #4F46E5; color: #FFFFFF; border: none; border-radius: 15px; "
                "font-size: 14px; font-weight: bold;"
            )
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(6)
            head = QLabel(title)
            head.setStyleSheet("color: #0F172A; font-size: 14px; font-weight: bold; border: none;")
            info = QLabel(desc)
            info.setWordWrap(True)
            info.setStyleSheet("color: #64748B; font-size: 12px; border: none;")
            col.addWidget(head)
            col.addWidget(info)
            btns = QHBoxLayout()
            btns.setSpacing(8)
            col.addLayout(btns)
            row.addLayout(col, 1)
            left_lay.addWidget(box)
            return btns

        def plain(text: str, slot) -> QPushButton:
            btn = QPushButton(text)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(36)
            btn.setStyleSheet(sub_style)
            btn.clicked.connect(slot)
            return btn

        # 1. 만들기
        make_row = step("1", "만들기", "오른쪽 추천 소재의 [바로 만들기]를 누르거나, 오늘 1순위 소재로 바로 만듭니다.")
        self.btn_home_oneclick = QPushButton("⚡ 오늘의 소재로 바로 만들기")
        self.btn_home_oneclick.setObjectName("PrimaryGradientBtn")
        self.btn_home_oneclick.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_oneclick.setMinimumHeight(36)
        self.btn_home_oneclick.setStyleSheet(
            f"QPushButton {{ background: {GRADIENT_PRIMARY}; color: #FFFFFF; border: none; "
            "border-radius: 10px; padding: 0 14px; font-size: 13px; font-weight: bold; }"
            f"QPushButton:hover {{ background: {GRADIENT_PRIMARY_HOVER}; }}"
        )
        self.btn_home_oneclick.clicked.connect(self.oneclick_requested.emit)
        make_row.addWidget(self.btn_home_oneclick, 1)
        make_row.addWidget(plain("소재 직접 고르기", lambda _chk=False: self.go_page.emit("content")))

        # 2. 확인하기
        check_row = step("2", "확인하기", "완성된 이미지와 영상은 결과 폴더에 저장됩니다. 올리기 전에 한 번 보세요.")
        self.btn_home_open_folder = QPushButton("📂 완성 폴더 열기")
        self.btn_home_open_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_open_folder.setMinimumHeight(36)
        self.btn_home_open_folder.setStyleSheet(
            "QPushButton { background-color: #F0FDF4; color: #15803D; padding: 0 14px; "
            "border: 1px solid #86EFAC; border-radius: 10px; font-weight: bold; font-size: 13px; }"
            "QPushButton:hover { background-color: #DCFCE7; border-color: #4ADE80; color: #166534; }"
        )
        self.btn_home_open_folder.clicked.connect(lambda _chk=False: open_folder_in_ui(None, self))
        check_row.addWidget(self.btn_home_open_folder, 1)

        # 3. 올리기
        up_row = step("3", "올리기", "폰을 연결한 뒤 완성본을 업로드하거나 예약해 둡니다.")
        up_row.addWidget(plain("📱 폰 연결", lambda _chk=False: self.go_page.emit("devices")))
        up_row.addWidget(plain("📲 자동 업로드", lambda _chk=False: self.go_page.emit("upload")))

        left_lay.addSpacing(2)
        btn_ai = QPushButton("🔌 제작 AI 연결 설정")
        btn_ai.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ai.setStyleSheet(
            "QPushButton { background: transparent; color: #64748B; border: none; font-size: 12px; text-align: left; }"
            "QPushButton:hover { color: #4338CA; }"
        )
        btn_ai.clicked.connect(lambda _chk=False: self.go_page.emit("settings"))
        left_lay.addWidget(btn_ai)

        left_lay.addStretch(1)
        lower.addWidget(left_card, 1)

        # 3-2. 오른쪽 오늘의 추천 소재 카드
        right_card = QFrame()
        right_card.setObjectName("CardFrame")
        right_lay = QVBoxLayout(right_card)
        right_lay.setContentsMargins(22, 20, 22, 20)
        right_lay.setSpacing(10)

        r_head = QHBoxLayout()
        lbl_rec_title = QLabel("오늘의 추천 소재")
        lbl_rec_title.setStyleSheet("color: #0F172A; font-size: 16px; font-weight: bold; border: none;")

        self.btn_home_refresh = QPushButton("새로 추천 받기")
        self.btn_home_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_refresh.setStyleSheet(
            "QPushButton { background-color: #4F46E5; color: #FFFFFF; border: none; "
            "border-radius: 8px; padding: 5px 11px; font-size: 12px; font-weight: bold; }"
            "QPushButton:hover { background-color: #4338CA; }"
            "QPushButton:disabled { background-color: #94A3B8; }"
        )
        self.btn_home_refresh.clicked.connect(lambda _chk=False: self.refresh_requested.emit())

        btn_more = QPushButton("더 보기 →")
        btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_more.setStyleSheet(
            "QPushButton { background-color: #EEF2FF; color: #4F46E5; border: none; "
            "border-radius: 8px; padding: 5px 12px; font-size: 12px; font-weight: bold; }"
            "QPushButton:hover { background-color: #E0E7FF; }"
        )
        btn_more.clicked.connect(lambda: self.go_page.emit("content"))
        r_head.addWidget(lbl_rec_title, 1)
        r_head.addWidget(self.btn_home_refresh)
        r_head.addWidget(btn_more)
        right_lay.addLayout(r_head)

        self.lbl_home_rec_status = QLabel("실시간 추천 소재를 불러오는 중...")
        self.lbl_home_rec_status.setStyleSheet("color: #4F46E5; font-size: 11px; font-weight: 600; border: none;")
        right_lay.addWidget(self.lbl_home_rec_status)

        self.home_refresh_progress = QProgressBar()
        self.home_refresh_progress.setRange(0, 0)
        self.home_refresh_progress.setFixedHeight(4)
        self.home_refresh_progress.setTextVisible(False)
        self.home_refresh_progress.setStyleSheet(
            "QProgressBar { background-color: #E2E8F0; border: none; border-radius: 2px; }"
            "QProgressBar::chunk { background-color: #2563EB; border-radius: 2px; }"
        )
        self.home_refresh_progress.setVisible(False)
        right_lay.addWidget(self.home_refresh_progress)

        home_search_row = QHBoxLayout()
        home_search_row.setSpacing(5)
        self.ed_home_search = QLineEdit()
        self.ed_home_search.setPlaceholderText("키워드 검색 (예: 시니어 건강, 임영웅, 다이어트)")
        self.ed_home_search.setMinimumHeight(30)
        self.ed_home_search.setStyleSheet(
            "QLineEdit { background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 7px; padding: 3px 9px; font-size: 12px; }"
            "QLineEdit:focus { border: 1.5px solid #4F46E5; }"
        )
        self.ed_home_search.returnPressed.connect(self._on_home_search_clicked)

        self.cmb_home_source = QComboBox()
        self.cmb_home_source.addItems(["전체", "뉴스·이슈", "유튜브 영상"])
        self.cmb_home_source.setMinimumHeight(30)

        self.btn_home_search = QPushButton("검색")
        self.btn_home_search.setMinimumHeight(30)
        self.btn_home_search.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_search.setStyleSheet(
            f"QPushButton {{ background-color: {GRADIENT_PRIMARY}; color: #FFFFFF; border: none; "
            "border-radius: 7px; padding: 3px 11px; font-size: 12px; font-weight: bold; }"
            f"QPushButton:hover {{ background-color: {GRADIENT_PRIMARY_HOVER}; }}"
        )
        self.btn_home_search.clicked.connect(lambda _chk=False: self._on_home_search_clicked())

        self.btn_home_reset = QPushButton("추천")
        self.btn_home_reset.setMinimumHeight(30)
        self.btn_home_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_reset.setToolTip("오늘의 추천 소재 목록으로 돌아가기")
        self.btn_home_reset.setStyleSheet(
            "QPushButton { background-color: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 7px; padding: 3px 9px; font-size: 12px; font-weight: 600; }"
            "QPushButton:hover { background-color: #E2E8F0; }"
        )
        self.btn_home_reset.clicked.connect(lambda _chk=False: self._on_home_reset_clicked())

        home_search_row.addWidget(self.ed_home_search, 1)
        home_search_row.addWidget(self.cmb_home_source)
        home_search_row.addWidget(self.btn_home_search)
        home_search_row.addWidget(self.btn_home_reset)
        right_lay.addLayout(home_search_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(5)
        for key, label in (
            ("전체", "전체"),
            ("유튜브 재가공", "유튜브"),
            ("정보성 꿀팁", "정보성"),
            ("이슈성", "이슈성"),
            ("국뽕 확장", "국뽕"),
            ("연예인", "연예인"),
        ):
            f_btn = QPushButton(label)
            f_btn.setCheckable(True)
            f_btn.setChecked(key == "전체")
            f_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            f_btn.clicked.connect(lambda _chk=False, k=key: self.set_home_filter(k))
            self._home_filter_btns[key] = f_btn
            filter_row.addWidget(f_btn)
        filter_row.addStretch()
        right_lay.addLayout(filter_row)
        self._update_home_filter_styles()

        self.topics_container = QVBoxLayout()
        self.topics_container.setSpacing(8)
        right_lay.addLayout(self.topics_container)
        right_lay.addStretch(1)

        lower.addWidget(right_card, 1)
        root.addLayout(lower, 1)

        scroll.setWidget(body)
        self._render_topic_rows([])

    def _make_stat_card(self, icon: str, icon_bg: str, label: str, initial: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("CardFrame")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        badge = QLabel(icon)
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(40, 40)
        badge.setStyleSheet(
            f"background-color: {icon_bg}; border-radius: 10px; font-size: 18px; border: none;"
        )
        lay.addWidget(badge)

        txt = QVBoxLayout()
        txt.setSpacing(2)
        lbl_top = QLabel(label)
        lbl_top.setStyleSheet("color: #64748B; font-size: 11px; font-weight: 600; border: none;")
        lbl_val = QLabel(initial)
        lbl_val.setStyleSheet("color: #0F172A; font-size: 14px; font-weight: bold; border: none;")
        txt.addWidget(lbl_top)
        txt.addWidget(lbl_val)
        lay.addLayout(txt, 1)
        return card, lbl_val

    def refresh_summary(self) -> None:
        """등록 폰 수, 활성 AI/커넥터 엔진, 버전 상태를 요약 카드에 반영합니다."""
        devices = load_devices_map()
        self.lbl_dev_val.setText(f"{len(devices)}대")

        conn = load_connectors_config()
        writer = conn.get("roles", {}).get("writer_engine", "builtin")
        label_map = {
            "builtin": "내장 엔진",
            "openai": "GPT 연결됨",
            "codex": "코덱스 CLI",
            "claude": "클로드 연결됨",
            "gemini": "Gemini 연결됨",
        }
        self.lbl_ai_val.setText(ai_session.LABEL+" 단독")

    def set_version_status(self, text: str) -> None:
        self.lbl_ver_val.setText(text)

    def set_home_filter(self, filter_key: str) -> None:
        self._home_filter = filter_key
        self._update_home_filter_styles()
        self._render_home_filtered_topics()

    def _update_home_filter_styles(self) -> None:
        for key, btn in self._home_filter_btns.items():
            active = key == self._home_filter
            btn.setChecked(active)
            if active:
                btn.setStyleSheet(
                    "QPushButton { background-color: #4F46E5; color: #FFFFFF; border: 1px solid #4F46E5; "
                    "border-radius: 7px; padding: 3px 9px; font-size: 11px; font-weight: bold; }"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton { background-color: #F8FAFC; color: #475569; border: 1px solid #CBD5E1; "
                    "border-radius: 7px; padding: 3px 9px; font-size: 11px; }"
                    "QPushButton:hover { background-color: #EEF2FF; color: #4338CA; }"
                )

    def _render_home_filtered_topics(self) -> None:
        if self._home_filter == "전체":
            items = self._latest_topics[:4]
        else:
            items = [x for x in self._latest_topics if x.mode_label == self._home_filter][:4]
        self._render_topic_rows(items)

    def _on_home_search_clicked(self) -> None:
        q = self.ed_home_search.text().strip()
        if not q:
            self._on_home_reset_clicked()
            return
        src = self.cmb_home_source.currentText() or "전체"
        self.btn_home_search.setEnabled(False)
        self.lbl_topic_val.setText("검색 중...")
        self.search_requested.emit(q, src)

    def _on_home_reset_clicked(self) -> None:
        self.ed_home_search.clear()
        self.reset_search_requested.emit()

    def set_refresh_loading(self) -> None:
        self.btn_home_refresh.setEnabled(False)
        self.btn_home_refresh.setText("불러오는 중...")
        self.lbl_home_rec_status.setStyleSheet("color: #2563EB; font-size: 11px; font-weight: bold; border: none;")
        self.lbl_home_rec_status.setText("⏳ 실시간 새 소재를 가져오는 중입니다...")
        self.home_refresh_progress.setVisible(True)
        self.lbl_topic_val.setText("새로 받는 중...")
        self._render_topic_rows([], loading=True)

    def update_topics(self, result: TopicRecommendResult | None) -> None:
        self.btn_home_search.setEnabled(True)
        self.btn_home_refresh.setEnabled(True)
        self.btn_home_refresh.setText("새로 추천 받기")
        self.home_refresh_progress.setVisible(False)
        if result is None:
            return
        self._latest_topics = list(result.items)
        refreshed_at = result.refreshed_at or datetime.now().strftime("%H:%M:%S")
        self.lbl_home_rec_status.setStyleSheet("color: #059669; font-size: 11px; font-weight: bold; border: none;")
        self.lbl_home_rec_status.setText(
            f"✓ 방금 갱신 ({refreshed_at} · 새 추천 {len(self._latest_topics)}건 · 이전 소재 제외)"
        )
        self.lbl_topic_val.setText(f"{len(self._latest_topics)}건 준비")
        self._render_home_filtered_topics()

    def update_search_results(self, result: TopicRecommendResult | None) -> None:
        self.btn_home_search.setEnabled(True)
        self.btn_home_refresh.setEnabled(True)
        self.btn_home_refresh.setText("새로 추천 받기")
        self.home_refresh_progress.setVisible(False)
        if result is None:
            return
        self._latest_topics = list(result.items)
        self._home_filter = "전체"
        self._update_home_filter_styles()
        self.lbl_home_rec_status.setStyleSheet("color: #4F46E5; font-size: 11px; font-weight: 600; border: none;")
        self.lbl_home_rec_status.setText(f"검색 결과 {len(self._latest_topics)}건 · {result.note}")
        self.lbl_topic_val.setText(f"검색 {len(self._latest_topics)}건")
        self._render_home_filtered_topics()

    def _render_topic_rows(self, items: list[TopicRecommendation], loading: bool = False) -> None:
        while self.topics_container.count():
            child = self.topics_container.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if not items:
            msg = (
                "⏳ 실시간 새 소재를 가져오는 중입니다...\n(직전에 본 소재를 제외하고 새 기사를 선별 중)"
                if loading
                else "오늘의 추천 소재를 불러오는 중입니다..."
            )
            lbl = QLabel(msg)
            lbl.setStyleSheet(
                "color: #1D4ED8; background-color: #EFF6FF; border: 1px dashed #60A5FA; "
                "border-radius: 10px; padding: 18px; font-weight: bold;"
                if loading
                else "color: #64748B; padding: 18px; border: none;"
            )
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.topics_container.addWidget(lbl)
            return

        for item in items:
            row = QFrame()
            row.setStyleSheet(
                "QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px; }"
                "QFrame:hover { border-color: #A5B4FC; background-color: #EEF2FF; }"
            )
            rlay = QHBoxLayout(row)
            rlay.setContentsMargins(12, 10, 12, 10)
            rlay.setSpacing(10)

            left = QVBoxLayout()
            left.setSpacing(3)

            lbl_cat = QLabel(f"{item.mode_label} · 명령 {item.cmd_id}")
            lbl_cat.setStyleSheet("color: #4F46E5; font-size: 11px; font-weight: bold; border: none;")
            lbl_title = QLabel(item.title)
            lbl_title.setStyleSheet("color: #0F172A; font-size: 13px; font-weight: bold; border: none;")
            lbl_title.setWordWrap(True)

            left.addWidget(lbl_cat)
            left.addWidget(lbl_title)
            rlay.addLayout(left, 1)

            btn_go = QPushButton("바로 만들기")
            btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_go.setStyleSheet(
                f"QPushButton {{ background-color: {GRADIENT_PRIMARY}; color: #FFFFFF; "
                "border: none; border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: bold; }"
                f"QPushButton:hover {{ background-color: {GRADIENT_PRIMARY_HOVER}; }}"
            )
            btn_go.clicked.connect(
                lambda _chk=False, it=item: self.topic_create_requested.emit(
                    {
                        "cmd_id": it.cmd_id,
                        "title": it.title,
                        "thumbnail_hook": it.thumbnail_hook,
                        "source": it.source,
                        "source_link": it.source_link,
                    }
                )
            )
            from ui.four_pack import button,source
            rlay.addWidget(button(self,lambda it=item:(source(it),),True))
            rlay.addWidget(btn_go)
            self.topics_container.addWidget(row)

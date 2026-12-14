"""오늘의 자동 소재 추천 UI 패널 및 백그라운드 수집 스레드."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCheckBox,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.topic_recommender import (
    TopicRecommendation,
    TopicRecommendResult,
    generate_topic_recommendations,
    search_topics,
)
from ui.theme import GRADIENT_PRIMARY, GRADIENT_PRIMARY_HOVER


class TopicRecommendWorker(QThread):
    """UI 멈춤 없이 백그라운드에서 오늘의 추천 소재를 수집·생성합니다."""

    finished_result = Signal(object)

    def __init__(
        self,
        use_network: bool = True,
        use_ai: bool = True,
        exclude_titles: list[str] | None = None,
        refresh_seq: int = 0,
        preferred_category: str | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.use_network = use_network
        self.use_ai = use_ai
        self.exclude_titles = list(exclude_titles or [])
        self.refresh_seq = refresh_seq
        self.preferred_category = preferred_category

    def run(self) -> None:
        try:
            res = generate_topic_recommendations(
                target_count=100,
                use_network=self.use_network,
                use_ai=self.use_ai,
                timeout=8,
                exclude_titles=self.exclude_titles,
                refresh_seq=self.refresh_seq,
                preferred_category=self.preferred_category,
                per_category=18,
            )
        except Exception as exc:
            res = TopicRecommendResult(
                items=[],
                generated_at="",
                used_ai=False,
                rss_count=0,
                excluded_count=0,
                my_topics=[],
                note=f"추천 수집 중 오류: {exc}",
            )
        self.finished_result.emit(res)


class TopicSearchWorker(QThread):
    """UI 멈춤 없이 백그라운드에서 키워드별 뉴스·유튜브 소재를 검색합니다."""

    finished_result = Signal(object)

    def __init__(self, query: str, source: str = "전체", use_network: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.query = query
        self.source = source
        self.use_network = use_network

    def run(self) -> None:
        try:
            res = search_topics(
                query=self.query,
                source=self.source,
                limit=40,
                use_network=self.use_network,
                timeout=8,
            )
        except Exception as exc:
            res = TopicRecommendResult(
                items=[],
                generated_at="",
                used_ai=False,
                rss_count=0,
                excluded_count=0,
                my_topics=[],
                note=f"소재 검색 중 오류: {exc}",
            )
        self.finished_result.emit(res)


class TopicRecommendationPanel(QGroupBox):
    """메인 창 상단에 표시되는 [오늘의 자동 소재 추천] 패널."""

    create_requested = Signal(dict)
    batch_create_requested = Signal(list)
    recommendations_updated = Signal(object)
    search_finished = Signal(object)
    refresh_started = Signal()

    FILTER_OPTIONS = (
        ("전체", "전체"),
        ("유튜브 재가공", "유튜브 재가공"),
        ("정보성 꿀팁", "정보성"),
        ("예정 정책", "예정 정책"),
        ("이슈성", "이슈성"),
        ("국뽕 확장", "국뽕 확장"),
        ("연예인", "연예인"),
        ("내 계정 주제", "내 계정 주제"),
    )

    def __init__(self, parent=None) -> None:
        super().__init__("오늘의 자동 소재 추천 (켜자마자 자동 수집 · 중복 제외 · 원클릭 제작)", parent)
        self._worker: TopicRecommendWorker | None = None
        self._search_worker: TopicSearchWorker | None = None
        self._result: TopicRecommendResult | None = None
        self._cached_recommend_result: TopicRecommendResult | None = None
        self._is_search_mode: bool = False
        self._active_filter: str = "전체"
        self._filter_buttons: dict[str, QPushButton] = {}
        self._collapsed: bool = False
        self._refresh_seq: int = 0
        self._seen_titles_history: list[str] = []
        self._checked_titles: set[str] = set()
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 8)
        root.setSpacing(6)

        # 최상단 키워드 검색 바: 입력칸 + 검색 범위 + 검색 + 추천으로 돌아가기
        search_bar = QHBoxLayout()
        search_bar.setSpacing(6)

        self.ed_search = QLineEdit()
        self.ed_search.setPlaceholderText("원하는 주제·연예인·키워드 검색 (예: 시니어 건강, 임영웅, 다이어트)")
        self.ed_search.setMinimumHeight(32)
        self.ed_search.setStyleSheet(
            "QLineEdit { background-color: #FFFFFF; color: #0F172A; border: 1px solid #CBD5E1; "
            "border-radius: 8px; padding: 4px 10px; font-size: 12px; }"
            "QLineEdit:focus { border: 1.5px solid #4F46E5; }"
        )
        self.ed_search.returnPressed.connect(lambda: self.run_search())

        self.cmb_search_source = QComboBox()
        self.cmb_search_source.addItems(["전체", "뉴스·이슈", "유튜브 영상"])
        self.cmb_search_source.setMinimumHeight(32)
        self.cmb_search_source.setMinimumWidth(110)

        self.btn_search = QPushButton("검색")
        self.btn_search.setMinimumHeight(32)
        self.btn_search.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_search.setStyleSheet(
            f"QPushButton {{ background-color: {GRADIENT_PRIMARY}; color: #FFFFFF; border: none; "
            "border-radius: 8px; font-weight: bold; padding: 4px 14px; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: {GRADIENT_PRIMARY_HOVER}; }}"
        )
        self.btn_search.clicked.connect(lambda _chk=False: self.run_search())

        self.btn_search_reset = QPushButton("추천으로 돌아가기")
        self.btn_search_reset.setMinimumHeight(32)
        self.btn_search_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_search_reset.setStyleSheet(
            "QPushButton { background-color: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 8px; font-weight: 600; padding: 4px 10px; font-size: 12px; }"
            "QPushButton:hover { background-color: #E2E8F0; }"
        )
        self.btn_search_reset.clicked.connect(lambda _chk=False: self.reset_to_recommendations())

        search_bar.addWidget(self.ed_search, 1)
        search_bar.addWidget(self.cmb_search_source)
        search_bar.addWidget(self.btn_search)
        search_bar.addWidget(self.btn_search_reset)
        root.addLayout(search_bar)

        # 상단 제어 바: 필터 + 상태 + 새로 추천 받기 + 접기/펼치기
        ctrl_bar = QHBoxLayout()
        ctrl_bar.setSpacing(5)
        for key, label in self.FILTER_OPTIONS:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(key == "전체")
            btn.clicked.connect(lambda _chk=False, k=key: self.set_filter(k))
            self._filter_buttons[key] = btn
            ctrl_bar.addWidget(btn)

        from core import benchmark
        self.bench=QPushButton("분야별 분석")
        self.bench.clicked.connect(lambda:benchmark.show(self))
        ctrl_bar.addWidget(self.bench)
        ctrl_bar.addSpacing(8)
        self.lbl_status = QLabel("오늘의 추천 소재를 불러오는 중...")
        self.lbl_status.setStyleSheet("color: #4F46E5; font-size: 12px; font-weight: 600;")
        ctrl_bar.addWidget(self.lbl_status, 1)

        self.btn_refresh = QPushButton("새로 추천 받기")
        self.btn_refresh.setStyleSheet(
            "background-color: #4F46E5; color: #FFFFFF; border: none; border-radius: 8px; font-weight: bold; padding: 5px 12px;"
        )
        self.btn_refresh.clicked.connect(lambda _chk=False: self.refresh_recommendations())

        self.btn_toggle = QPushButton("접기 ▲")
        self.btn_toggle.clicked.connect(self.toggle_collapsed)

        ctrl_bar.addWidget(self.btn_refresh)
        ctrl_bar.addWidget(self.btn_toggle)
        root.addLayout(ctrl_bar)

        # 일괄 제작 바: 전체 선택/해제 + 선택한 N개 일괄 제작
        batch_bar = QHBoxLayout()
        batch_bar.setSpacing(6)
        self.btn_select_all = QPushButton("전체 선택")
        self.btn_select_none = QPushButton("전체 해제")
        for b in (self.btn_select_all, self.btn_select_none):
            b.setStyleSheet(
                "background-color: #F8FAFC; color: #334155; border: 1px solid #CBD5E1; border-radius: 8px; padding: 4px 10px;"
            )
        self.btn_select_all.clicked.connect(lambda _chk=False: self.select_all_visible(True))
        self.btn_select_none.clicked.connect(lambda _chk=False: self.select_all_visible(False))
        self.btn_batch_make = QPushButton("선택한 0개 일괄 제작")
        self.btn_batch_make.setEnabled(False)
        self.btn_batch_make.setStyleSheet(
            "QPushButton { background-color: #059669; color: #FFFFFF; border: none; border-radius: 8px; font-weight: bold; padding: 5px 14px; }"
            "QPushButton:disabled { background-color: #CBD5E1; color: #F8FAFC; }"
        )
        self.btn_batch_make.clicked.connect(lambda _chk=False: self.request_batch_create())
        lbl_batch_hint = QLabel("카드 왼쪽 체크박스로 여러 소재를 고른 뒤 한 번에 순서대로 자동 제작합니다.")
        lbl_batch_hint.setStyleSheet("color: #64748B; font-size: 11px;")
        batch_bar.addWidget(self.btn_select_all)
        batch_bar.addWidget(self.btn_select_none)
        batch_bar.addWidget(self.btn_batch_make)
        batch_bar.addWidget(lbl_batch_hint, 1)
        root.addLayout(batch_bar)

        self.refresh_progress = QProgressBar()
        self.refresh_progress.setRange(0, 0)
        self.refresh_progress.setFixedHeight(5)
        self.refresh_progress.setTextVisible(False)
        self.refresh_progress.setStyleSheet(
            "QProgressBar { background-color: #E2E8F0; border: none; border-radius: 2px; }"
            "QProgressBar::chunk { background-color: #2563EB; border-radius: 2px; }"
        )
        self.refresh_progress.setVisible(False)
        root.addWidget(self.refresh_progress)

        # 카드 스크롤 영역
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFixedHeight(235)
        self.scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")

        self.cards_host = QWidget()
        self.cards_grid = QGridLayout(self.cards_host)
        self.cards_grid.setContentsMargins(0, 0, 4, 0)
        self.cards_grid.setSpacing(8)
        self.scroll.setWidget(self.cards_host)
        root.addWidget(self.scroll)

        self._update_filter_styles()

    def _update_filter_styles(self) -> None:
        for key, btn in self._filter_buttons.items():
            active = key == self._active_filter
            btn.setChecked(active)
            if active:
                btn.setStyleSheet(
                    "background-color: #4F46E5; color: #FFFFFF; border: 1px solid #4F46E5; border-radius: 8px; font-weight: bold; padding: 4px 10px;"
                )
            else:
                btn.setStyleSheet("background-color: #F8FAFC; color: #475569; border: 1px solid #CBD5E1; border-radius: 8px; padding: 4px 10px;")

    def toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        self.scroll.setVisible(not self._collapsed)
        self.btn_toggle.setText("펼치기 ▼" if self._collapsed else "접기 ▲")

    def set_filter(self, filter_key: str) -> None:
        self._active_filter = filter_key
        self._update_filter_styles()
        self._render_cards()
        if self._result and not self._is_search_mode:
            vis_cnt = len(self._filtered_items())
            total_cnt = len(self._result.items)
            refreshed_at = self._result.refreshed_at or datetime.now().strftime("%H:%M:%S")
            if filter_key == "전체":
                self.lbl_status.setText(f"✓ 방금 갱신 ({refreshed_at} · 전체 {total_cnt}건)")
            else:
                self.lbl_status.setText(f"✓ [{filter_key}] {vis_cnt}건 표시 (전체 {total_cnt}건 · {refreshed_at})")

    def _show_loading_placeholder(self) -> None:
        self._clear_grid()
        box = QFrame()
        box.setMinimumHeight(110)
        box.setStyleSheet(
            "QFrame { background-color: #EFF6FF; border: 1px dashed #60A5FA; border-radius: 10px; }"
        )
        blay = QVBoxLayout(box)
        blay.setContentsMargins(16, 20, 16, 20)
        lbl = QLabel("⏳ 실시간 새 소재를 가져오는 중입니다...\n(직전에 본 소재를 제외하고 새로운 이슈·기사를 선별 중)")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("color: #1D4ED8; font-size: 13px; font-weight: bold; border: none;")
        blay.addWidget(lbl)
        self.cards_grid.addWidget(box, 0, 0, 1, 2)
        self.cards_host.setMinimumHeight(124)

    def refresh_recommendations(self, use_network: bool = True, use_ai: bool = False) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._is_search_mode = False
        if self._collapsed:
            self.toggle_collapsed()
        self._refresh_seq += 1
        self.btn_refresh.setEnabled(False)
        self.btn_refresh.setText("불러오는 중...")
        self.lbl_status.setStyleSheet("color: #2563EB; font-size: 12px; font-weight: bold;")
        self.lbl_status.setText("⏳ 실시간 새 소재를 가져오는 중입니다...")
        self.refresh_progress.setVisible(True)
        self._show_loading_placeholder()
        self.refresh_started.emit()
        self._worker = TopicRecommendWorker(
            use_network=use_network,
            use_ai=use_ai,
            exclude_titles=list(self._seen_titles_history),
            refresh_seq=self._refresh_seq,
            preferred_category=self._active_filter,
            parent=self,
        )
        self._worker.finished_result.connect(self._on_worker_finished)
        self._worker.start()

    def _on_worker_finished(self, res: TopicRecommendResult) -> None:
        self.btn_refresh.setEnabled(True)
        self.btn_refresh.setText("새로 추천 받기")
        self.refresh_progress.setVisible(False)
        self.set_recommendation_result(res)

    def set_recommendation_result(self, res: TopicRecommendResult) -> None:
        self._is_search_mode = False
        self._cached_recommend_result = res
        self._result = res
        new_titles = [it.title.strip() for it in res.items if it.title and it.title.strip()]
        seen_lower = {t.lower() for t in self._seen_titles_history}
        if new_titles and all(t.lower() in seen_lower for t in new_titles):
            self._seen_titles_history = list(new_titles)
        else:
            for t in new_titles:
                if t.lower() not in seen_lower:
                    self._seen_titles_history.append(t)
                    seen_lower.add(t.lower())
            if len(self._seen_titles_history) > 160:
                self._seen_titles_history = self._seen_titles_history[-100:]
        count = len(res.items)
        refreshed_at = res.refreshed_at or datetime.now().strftime("%H:%M:%S")
        self.lbl_status.setStyleSheet("color: #059669; font-size: 12px; font-weight: bold;")
        self.lbl_status.setText(f"✓ 방금 갱신 ({refreshed_at} · 새 추천 {count}건)")
        self._render_cards()
        self.recommendations_updated.emit(res)

    def run_search(
        self,
        query: str | None = None,
        source: str | None = None,
        use_network: bool = True,
    ) -> None:
        """키워드로 뉴스·이슈, 유튜브 영상 소재를 백그라운드 검색합니다."""
        if query is not None:
            self.ed_search.setText(query)
        if source is not None and self.cmb_search_source.findText(source) >= 0:
            self.cmb_search_source.setCurrentText(source)

        q = self.ed_search.text().strip()
        if not q:
            self.reset_to_recommendations()
            return
        if self._search_worker is not None and self._search_worker.isRunning():
            return
        if not self._is_search_mode and self._result is not None:
            self._cached_recommend_result = self._result

        src = self.cmb_search_source.currentText() or "전체"
        self._is_search_mode = True
        if self._collapsed:
            self.toggle_collapsed()
        self.btn_search.setEnabled(False)
        self.lbl_status.setText(f"'{q}' ({src}) 실시간 소재를 검색하는 중...")
        self._search_worker = TopicSearchWorker(query=q, source=src, use_network=use_network, parent=self)
        self._search_worker.finished_result.connect(self._on_search_finished)
        self._search_worker.start()

    def _on_search_finished(self, res: TopicRecommendResult) -> None:
        self.btn_search.setEnabled(True)
        self.set_search_result(res)

    def set_search_result(self, res: TopicRecommendResult) -> None:
        self._is_search_mode = True
        self._result = res
        self._active_filter = "전체"
        self._update_filter_styles()
        count = len(res.items)
        self.lbl_status.setText(f"검색 결과 {count}건 · {res.note}")
        self._render_cards()
        self.search_finished.emit(res)

    def reset_to_recommendations(self) -> None:
        """검색 결과를 닫고 오늘의 자동 추천 소재 목록으로 돌아갑니다."""
        self.ed_search.clear()
        self._is_search_mode = False
        self._active_filter = "전체"
        self._update_filter_styles()
        if self._cached_recommend_result is not None:
            self.set_recommendation_result(self._cached_recommend_result)
        else:
            self.refresh_recommendations()

    # --- 체크박스 다중 선택 · 일괄 제작 ---
    def _on_card_checked(self, title: str, on: bool) -> None:
        if on:
            self._checked_titles.add(title)
        else:
            self._checked_titles.discard(title)
        self._update_batch_button()

    def _update_batch_button(self) -> None:
        n = len(self.selected_items())
        self.btn_batch_make.setText(f"선택한 {n}개 일괄 제작")
        self.btn_batch_make.setEnabled(n > 0)

    def selected_items(self) -> list[TopicRecommendation]:
        """현재 목록(검색·추천 중 보이는 것)에서 체크된 소재를 화면 순서대로 반환합니다."""
        return [it for it in self._filtered_items() if it.title.strip() in self._checked_titles]

    def select_all_visible(self, on: bool) -> None:
        for it in self._filtered_items():
            t = it.title.strip()
            if on:
                self._checked_titles.add(t)
            else:
                self._checked_titles.discard(t)
        self._render_cards()

    def request_batch_create(self) -> None:
        chosen = self.selected_items()
        if not chosen:
            return
        search_q = self.ed_search.text().strip() if self._is_search_mode else ""
        payloads = []
        for it in chosen:
            p = asdict(it)
            p["search_query"] = search_q
            payloads.append(p)
        self._checked_titles.difference_update({it.title.strip() for it in chosen})
        self._render_cards()
        self.batch_create_requested.emit(payloads)

    def _filtered_items(self) -> list[TopicRecommendation]:
        if not self._result:
            return []
        items = self._result.items
        if self._active_filter == "전체":
            return items
        if self._active_filter == "예정 정책":
            return [x for x in items if x.source.startswith("예정 정책 · ")]
        if self._active_filter == "내 계정 주제":
            return [x for x in items if x.is_my_topic]
        return [x for x in items if x.mode_label == self._active_filter]

    def _clear_grid(self) -> None:
        while self.cards_grid.count():
            item = self.cards_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _render_cards(self) -> None:
        self._clear_grid()
        self._update_batch_button()
        items = self._filtered_items()
        if not items:
            self.cards_host.setMinimumHeight(0)
            empty = QLabel("선택한 조건에 맞는 추천 소재가 없습니다. [전체] 또는 [새로 추천 받기]를 눌러 주세요.")
            empty.setStyleSheet("color: #94A3B8; padding: 18px;")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.cards_grid.addWidget(empty, 0, 0, 1, 2)
            return

        for idx, item in enumerate(items):
            card = self._build_card(item)
            row = idx // 2
            col = idx % 2
            self.cards_grid.addWidget(card, row, col)

        total_rows = (len(items) + 1) // 2
        self.cards_host.setMinimumHeight(total_rows * 124)
        self.cards_grid.setColumnStretch(0, 1)
        self.cards_grid.setColumnStretch(1, 1)
        self.cards_host.adjustSize()

    def _build_card(self, item: TopicRecommendation) -> QFrame:
        card = QFrame()
        card.setMinimumHeight(118)
        card.setStyleSheet(
            "QFrame { background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 10px; }"
            "QFrame:hover { border-color: #A5B4FC; background-color: #FFFFFF; }"
        )
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(5)

        # 상단 배지 줄
        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        chk = QCheckBox()
        chk.setToolTip("일괄 제작에 포함")
        chk.setChecked(item.title.strip() in self._checked_titles)
        chk.toggled.connect(lambda on, t=item.title.strip(): self._on_card_checked(t, on))
        badge_row.addWidget(chk)
        lbl_mode = QLabel(f"{item.mode_label} · 명령 {item.cmd_id}")
        if item.mode_label == "연예인":
            lbl_mode.setStyleSheet(
                "background-color: #FCE7F3; color: #BE185D; border: none; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: bold;"
            )
        else:
            lbl_mode.setStyleSheet(
                "background-color: #EEF2FF; color: #4338CA; border: none; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: bold;"
            )
        lbl_dup = QLabel(item.duplicate_status)
        if item.duplicate_status == "중복 없음":
            lbl_dup.setStyleSheet(
                "background-color: #DCFCE7; color: #166534; border: none; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )
        else:
            lbl_dup.setStyleSheet(
                "background-color: #FEF3C7; color: #92400E; border: none; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )
        badge_row.addWidget(lbl_mode)
        badge_row.addWidget(lbl_dup)

        if item.is_my_topic:
            lbl_my = QLabel("내 계정 주제")
            lbl_my.setStyleSheet(
                "background-color: #FEF3C7; color: #92400E; border: none; border-radius: 5px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
            )
            badge_row.addWidget(lbl_my)

        badge_row.addStretch()

        btn_make = QPushButton("이 소재로 바로 만들기")
        btn_make.setStyleSheet(
            f"QPushButton {{ background-color: {GRADIENT_PRIMARY}; color: #FFFFFF; border: none; border-radius: 6px; font-weight: bold; padding: 5px 11px; font-size: 12px; }}"
            f"QPushButton:hover {{ background-color: {GRADIENT_PRIMARY_HOVER}; }}"
        )
        payload = asdict(item)
        payload["search_query"] = self.ed_search.text().strip() if self._is_search_mode else ""
        btn_make.clicked.connect(lambda _chk=False, p=payload: self.create_requested.emit(p))
        if hasattr(self,"channel_picker"):
            pick=QPushButton("스타일 추천")
            pick.setToolTip("대본과 실제 표지 1장을 준비해 디자인 3개를 비교합니다. 선택한 AI의 사용량이 발생합니다.")
            pick.clicked.connect(lambda checked=False,p=payload:self.channel_picker.for_topic(p))
            badge_row.addWidget(pick)
            from ui.four_pack import button
            badge_row.addWidget(button(self,lambda it=item:self.pack_context(it),True))
        badge_row.addWidget(btn_make)
        lay.addLayout(badge_row)

        # 제목
        lbl_title = QLabel(item.title)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet("color: #0F172A; font-weight: bold; font-size: 13px; border: none;")
        lay.addWidget(lbl_title)

        # 썸네일 훅 미리보기
        hook_one_line = item.thumbnail_hook.replace("\n", " / ")
        lbl_hook = QLabel(f"첫 장 문구: {hook_one_line}")
        lbl_hook.setWordWrap(True)
        lbl_hook.setStyleSheet("color: #475569; font-size: 12px; border: none;")
        lay.addWidget(lbl_hook)

        # 출처
        from core.benchmark import label
        tip=label(item.title)
        lbl_src = QLabel(f"출처: {item.source}"+("  |  12/13 표본 · "+tip if tip else ""))
        lbl_src.setWordWrap(True)
        lbl_src.setStyleSheet("color: #64748B; font-size: 11px; border: none;")
        lay.addWidget(lbl_src)
        lay.addStretch(1)

        return card

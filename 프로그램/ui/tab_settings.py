"""탭 7: AI(GPT·코덱스·클로드·Gemini/AGY) · 제브서치 · 이미지 생성기 · 외부 도구 · 깃허브 통합 연결 설정."""
from __future__ import annotations

from core import studio_ai as ai_session


def restart_app(widget=None) -> bool:
    """프로그램을 다시 시작한다(제작 AI 변경 적용). 만드는 중이면 창 닫기 확인이 먼저 나온다."""
    import sys
    from PySide6.QtCore import QProcess
    from PySide6.QtWidgets import QApplication

    win = widget.window() if widget is not None else None
    if win is not None and not win.close():
        return False
    exe = sys.executable
    args = sys.argv[1:] if getattr(sys, "frozen", False) else sys.argv
    QProcess.startDetached(exe, args)
    QApplication.quit()
    return True
from pathlib import Path
from typing import Any, Callable, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import app_paths
import version
from core.command_engine import (
    AISettings,
    load_ai_settings,
    save_ai_settings,
)
from core.connectors import (
    CLAUDE_MODELS,
    CODEX_MODELS,
    GEMINI_IMAGE_MODELS,
    GEMINI_TEXT_MODELS,
    IMAGE_STYLE_OPTIONS,
    OPENAI_IMAGE_MODELS,
    OPENAI_TEXT_MODELS,
    ROLE_IMAGE_OPTIONS,
    ROLE_TOPIC_OPTIONS,
    ROLE_WRITER_OPTIONS,
    load_connectors_config,
    reset_connectors_config,
    save_connectors_config,
    test_claude_connection,
    test_cli_tool,
    test_gemini_agy_connection,
    test_image_generator_connection,
    test_openai_connection,
)
from core.settings_manager import (
    check_tool_status,
    load_app_settings,
    open_path_or_url,
    reset_app_settings,
    save_app_settings,
)
from core.updater import (
    UpdateCheckResult,
    load_update_settings,
    normalize_github_repo,
    save_update_settings,
)
from ui.collapsible_section import CollapsibleSection
from ui.update_dialog import UpdateCheckThread, UpdateDialog
from ui.kalcopy_selector import KalcopySelector


class ConnectorTestThread(QThread):
    """네트워크/CLI 연결 테스트를 UI 멈춤 없이 백그라운드에서 실행합니다."""

    finished_test = Signal(str, bool, str, str)

    def __init__(self, key: str, fn: Callable[[], tuple[bool, str, str]], parent=None) -> None:
        super().__init__(parent)
        self._key = key
        self._fn = fn

    def run(self) -> None:
        try:
            ok, resolved, msg = self._fn()
        except Exception as exc:
            ok, resolved, msg = False, "", f"확인 중 오류: {exc}"
        self.finished_test.emit(self._key, ok, resolved, msg)


class ToolCheckThread(QThread):
    finished_check = Signal(str, bool, str, str, str)

    def __init__(self, tool_name: str, custom_path: str, parent=None) -> None:
        super().__init__(parent)
        self._tool_name = tool_name
        self._custom_path = custom_path

    def run(self) -> None:
        ok, resolved, ver_txt, note = check_tool_status(self._tool_name, self._custom_path)
        self.finished_check.emit(self._tool_name, ok, resolved, ver_txt, note)


class SettingsTab(QWidget):
    """[7. 연결 · 설정] 통합 관리 탭."""

    ai_settings_changed = Signal()
    topic_refresh_requested = Signal()
    update_settings_changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._test_threads: dict[str, ConnectorTestThread] = {}
        self._tool_threads: dict[str, ToolCheckThread] = {}
        self._upd_thread: Optional[UpdateCheckThread] = None
        self._build_ui()
        self.load_all_settings()
        self.refresh_all_tool_statuses()
        if ai_session.PHOTOS:self.on_test_claude()
        else:self.on_test_codex()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(8)

        # 상단 요약 헤더 + 빠른 저장/복원 버튼
        header = QHBoxLayout()
        lbl_head = QLabel(
            "제작 AI를 고른 뒤 [모든 설정 저장] → [예]를 누르면 바로 다시 시작해 적용됩니다. 같이 쓰기는 Claude와 Codex 둘 다 로그인해야 합니다."
        )
        lbl_head.setStyleSheet("color: #4338CA; font-weight: bold;")
        lbl_head.setWordWrap(True)

        self.btn_reset_top = QPushButton("기본값 복원")
        self.btn_reset_top.clicked.connect(self.on_reset_defaults)
        self.btn_save_top = QPushButton("모든 설정 저장")
        self.btn_save_top.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; font-weight: bold; padding: 6px 14px;"
        )
        self.btn_save_top.clicked.connect(self.on_save_all)

        header.addWidget(lbl_head, 1)
        header.addWidget(self.btn_reset_top)
        header.addWidget(self.btn_save_top)
        outer.addLayout(header)

        # 최상단 역할별 담당 엔진 한눈에 선택 바
        self.legacy_roles=self._build_role_summary_bar()
        self.legacy_roles.setParent(self)
        self.legacy_roles.hide()
        row=QHBoxLayout()
        row.addWidget(QLabel("제작 AI"))
        self.provider=QComboBox()
        self.provider.addItem("Claude + Codex 같이 쓰기 (추천 · 빠르고 정확)","both")
        self.provider.addItem("Codex 단독","codex")
        self.provider.addItem("Claude 단독","claude")
        row.addWidget(self.provider)
        self.provider_hint=QLabel()
        self.provider_hint.setWordWrap(True)
        row.addWidget(self.provider_hint,1)
        outer.addLayout(row)

        # 4개 연결 창 하위 탭
        self.conn_tabs = QTabWidget()
        self.conn_tabs.addTab(self._wrap_scroll(self._build_ai_connectors_page()), "1. AI 연결 (구독 로그인)")
        self.conn_tabs.addTab(self._wrap_scroll(self._build_jev_topic_page()), "2. 소재 추천 · 키워드")
        self.conn_tabs.addTab(self._wrap_scroll(self._build_image_gen_page()), "3. 이미지 · 칼카피 · 글꼴")
        self.conn_tabs.addTab(self._wrap_scroll(self._build_tools_github_page()), "4. 외부 도구 · 깃허브 · 폴더")
        outer.addWidget(self.conn_tabs, 1)

        # 하단 저장 상태 피드백
        bottom_bar = QHBoxLayout()
        self.lbl_save_feedback = QLabel("")
        self.lbl_save_feedback.setStyleSheet("color: #15803D; font-size: 12px;")
        bottom_bar.addWidget(self.lbl_save_feedback, 1)
        outer.addLayout(bottom_bar)

    def _wrap_scroll(self, content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background-color: transparent; }")
        scroll.setWidget(content)
        return scroll

    def _make_password_row(self, placeholder: str) -> tuple[QHBoxLayout, QLineEdit, QPushButton]:
        row = QHBoxLayout()
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setPlaceholderText(placeholder)
        btn_eye = QPushButton("보기")
        btn_eye.setCheckable(True)
        btn_eye.setFixedWidth(56)
        btn_eye.toggled.connect(
            lambda checked, ed=edit, b=btn_eye: (
                ed.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password),
                b.setText("숨김" if checked else "보기"),
            )
        )
        row.addWidget(edit, 1)
        row.addWidget(btn_eye)
        return row, edit, btn_eye

    def _populate_combo_pairs(self, combo: QComboBox, pairs: list[tuple[str, str]]) -> None:
        combo.clear()
        for val, label in pairs:
            combo.addItem(label, val)

    def _set_combo_by_data(self, combo: QComboBox, data_val: str) -> None:
        idx = combo.findData(data_val)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    # --- 최상단 역할별 담당 엔진 요약 바 ---
    def _build_role_summary_bar(self) -> QGroupBox:
        box = QGroupBox("역할별 담당 엔진 한눈에 선택 (선택 후 [모든 설정 저장]을 누르면 3탭·소재 추천에 즉시 반영)")
        row = QHBoxLayout(box)
        row.setSpacing(10)

        self.cmb_role_topic = QComboBox()
        self._populate_combo_pairs(self.cmb_role_topic, ROLE_TOPIC_OPTIONS)

        self.cmb_role_writer = QComboBox()
        self._populate_combo_pairs(self.cmb_role_writer, ROLE_WRITER_OPTIONS)

        self.cmb_role_image = QComboBox()
        self._populate_combo_pairs(self.cmb_role_image, ROLE_IMAGE_OPTIONS)
        self.cmb_role_image.currentIndexChanged.connect(self._sync_image_combo_from_role)

        for title, cmb in (
            ("소재 찾기 담당:", self.cmb_role_topic),
            ("글/명령문 담당:", self.cmb_role_writer),
            ("이미지 생성 담당:", self.cmb_role_image),
        ):
            col = QVBoxLayout()
            col.setSpacing(3)
            lbl = QLabel(title)
            lbl.setStyleSheet("color: #334155; font-weight: bold; font-size: 12px;")
            col.addWidget(lbl)
            col.addWidget(cmb)
            row.addLayout(col, 1)

        return box

    def _sync_image_combo_from_role(self) -> None:
        if hasattr(self, "cmb_image_provider"):
            val = self.cmb_role_image.currentData()
            self.cmb_image_provider.blockSignals(True)
            self._set_combo_by_data(self.cmb_image_provider, str(val))
            self.cmb_image_provider.blockSignals(False)

    def _sync_role_from_image_combo(self) -> None:
        val = self.cmb_image_provider.currentData()
        self.cmb_role_image.blockSignals(True)
        self._set_combo_by_data(self.cmb_role_image, str(val))
        self.cmb_role_image.blockSignals(False)

    # --- 하위 탭 1: AI 연결 (구독 로그인 우선 + 고급 API 키 접이식) ---
    def _build_ai_connectors_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 6, 8, 12)
        lay.setSpacing(10)

        # 클로드 (Claude 구독 로그인 — API 키 불필요)
        box_claude = QGroupBox("클로드 (Claude 구독 로그인 — API 키 불필요)")
        f_claude = QFormLayout(box_claude)
        f_claude.setSpacing(6)
        self.chk_claude_enabled = QCheckBox("클로드 사용")
        self.chk_claude_prefer_cli = QCheckBox("구독 로그인(CLI) 우선 사용")
        c_top = QHBoxLayout()
        c_top.addWidget(self.chk_claude_enabled)
        c_top.addWidget(self.chk_claude_prefer_cli)
        c_top.addStretch()
        f_claude.addRow("사용 방식:", c_top)

        self.cmb_claude_model = QComboBox()
        self.cmb_claude_model.setEditable(True)
        self.cmb_claude_model.addItems(CLAUDE_MODELS)
        f_claude.addRow("모델 선택:", self.cmb_claude_model)

        p_claude = QHBoxLayout()
        self.ed_claude_cli_path = QLineEdit()
        self.ed_claude_cli_path.setPlaceholderText("비워 두면 PC 내 claude 실행 파일을 자동 탐지합니다")
        btn_claude_browse = QPushButton("찾아보기")
        btn_claude_browse.clicked.connect(lambda _c=False: self._browse_cli_exe("claude", self.ed_claude_cli_path))
        p_claude.addWidget(self.ed_claude_cli_path, 1)
        p_claude.addWidget(btn_claude_browse)
        f_claude.addRow("자동 탐지 경로:", p_claude)

        a_claude = QHBoxLayout()
        self.btn_claude_test = QPushButton("연결 확인")
        self.btn_claude_test.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_claude_test.clicked.connect(self.on_test_claude)
        self.btn_claude_login = QPushButton("브라우저 로그인 안내")
        self.btn_claude_login.clicked.connect(lambda _c=False: self._show_cli_login_guide("claude"))
        self.lbl_claude_status = QLabel("연결 확인을 눌러 주세요")
        self.lbl_claude_status.setWordWrap(True)
        a_claude.addWidget(self.btn_claude_test)
        a_claude.addWidget(self.btn_claude_login)
        a_claude.addWidget(self.lbl_claude_status, 1)
        f_claude.addRow("연결 상태:", a_claude)
        lay.addWidget(box_claude)

        # GPT / 코덱스 (ChatGPT 구독 로그인 — API 키 불필요)
        box_codex = QGroupBox("GPT / 코덱스 (ChatGPT 구독 로그인 — API 키 불필요)")
        f_codex = QFormLayout(box_codex)
        f_codex.setSpacing(6)
        self.chk_codex_enabled = QCheckBox("GPT / 코덱스 사용 (ChatGPT 구독 로그인)")
        f_codex.addRow("사용 여부:", self.chk_codex_enabled)

        self.cmb_codex_model = QComboBox()
        self.cmb_codex_model.setEditable(True)
        self.cmb_codex_model.addItems(CODEX_MODELS)
        f_codex.addRow("모델 선택:", self.cmb_codex_model)

        p_codex = QHBoxLayout()
        self.ed_codex_path = QLineEdit()
        self.ed_codex_path.setPlaceholderText("비워 두면 PC 내 codex 실행 파일을 자동 탐지합니다")
        btn_codex_browse = QPushButton("찾아보기")
        btn_codex_browse.clicked.connect(lambda _c=False: self._browse_cli_exe("codex", self.ed_codex_path))
        p_codex.addWidget(self.ed_codex_path, 1)
        p_codex.addWidget(btn_codex_browse)
        f_codex.addRow("자동 탐지 경로:", p_codex)

        a_codex = QHBoxLayout()
        self.btn_codex_test = QPushButton("연결 확인")
        self.btn_codex_test.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_codex_test.clicked.connect(self.on_test_codex)
        self.btn_codex_login = QPushButton("브라우저 로그인 안내")
        self.btn_codex_login.clicked.connect(lambda _c=False: self._show_cli_login_guide("codex"))
        self.lbl_codex_status = QLabel("연결 확인을 눌러 주세요")
        self.lbl_codex_status.setWordWrap(True)
        a_codex.addWidget(self.btn_codex_test)
        a_codex.addWidget(self.btn_codex_login)
        a_codex.addWidget(self.lbl_codex_status, 1)
        f_codex.addRow("연결 상태:", a_codex)
        lay.addWidget(box_codex)
        self.provider_boxes={"claude":box_claude,"codex":box_codex}
        f_claude.setRowVisible(0,False)
        f_codex.setRowVisible(0,False)
        self.provider.currentIndexChanged.connect(self._choose_provider)

        # 고급: API 키 · 외부 서버 직접 연결 (기본 접힘!)
        self.adv_api_section = CollapsibleSection(
            "고급: API 키 · 외부 서버 직접 연결 (필요할 때만)", expanded=False
        )

        box_claude_api = QGroupBox("Claude API 키 직접 입력 (선택)")
        f_claude_api = QFormLayout(box_claude_api)
        f_claude_api.setSpacing(6)
        k_claude, self.ed_claude_key, _ = self._make_password_row("sk-ant-... Anthropic API 키 (구독 로그인 사용 시 비워두세요)")
        f_claude_api.addRow("API 키:", k_claude)
        self.adv_api_section.add_widget(box_claude_api)

        box_gpt = QGroupBox("GPT (OpenAI API 키)")
        f_gpt = QFormLayout(box_gpt)
        f_gpt.setSpacing(6)
        self.chk_openai_enabled = QCheckBox("OpenAI API 키 사용")
        f_gpt.addRow("사용 여부:", self.chk_openai_enabled)

        k_gpt, self.ed_openai_key, _ = self._make_password_row("sk-... OpenAI API 키 (미입력 시 환경변수 OPENAI_API_KEY 확인)")
        f_gpt.addRow("API 키:", k_gpt)

        m_row = QHBoxLayout()
        self.cmb_openai_text = QComboBox()
        self.cmb_openai_text.setEditable(True)
        self.cmb_openai_text.addItems(OPENAI_TEXT_MODELS)
        self.cmb_openai_image = QComboBox()
        self.cmb_openai_image.setEditable(True)
        self.cmb_openai_image.addItems(OPENAI_IMAGE_MODELS)
        m_row.addWidget(QLabel("글 모델:"))
        m_row.addWidget(self.cmb_openai_text, 1)
        m_row.addWidget(QLabel("이미지 모델:"))
        m_row.addWidget(self.cmb_openai_image, 1)
        f_gpt.addRow("모델 선택:", m_row)

        a_gpt = QHBoxLayout()
        self.btn_openai_test = QPushButton("연결 테스트")
        self.btn_openai_test.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_openai_test.clicked.connect(self.on_test_openai)
        self.lbl_openai_status = QLabel("미확인")
        self.lbl_openai_status.setWordWrap(True)
        a_gpt.addWidget(self.btn_openai_test)
        a_gpt.addWidget(self.lbl_openai_status, 1)
        f_gpt.addRow("상태:", a_gpt)
        self.adv_api_section.add_widget(box_gpt)

        box_gem = QGroupBox("Gemini · AGY 연동 (API 키 / 로컬 브리지)")
        f_gem = QFormLayout(box_gem)
        f_gem.setSpacing(6)
        self.chk_gemini_enabled = QCheckBox("Gemini / AGY API 연동 사용")
        f_gem.addRow("사용 여부:", self.chk_gemini_enabled)

        k_gem, self.ed_gemini_key, _ = self._make_password_row("AIza... Google Gemini API 키")
        f_gem.addRow("Gemini API 키:", k_gem)

        gm_row = QHBoxLayout()
        self.cmb_gemini_text = QComboBox()
        self.cmb_gemini_text.setEditable(True)
        self.cmb_gemini_text.addItems(GEMINI_TEXT_MODELS)
        self.cmb_gemini_image = QComboBox()
        self.cmb_gemini_image.setEditable(True)
        self.cmb_gemini_image.addItems(GEMINI_IMAGE_MODELS)
        gm_row.addWidget(QLabel("글 모델:"))
        gm_row.addWidget(self.cmb_gemini_text, 1)
        gm_row.addWidget(QLabel("이미지 모델:"))
        gm_row.addWidget(self.cmb_gemini_image, 1)
        f_gem.addRow("모델 선택:", gm_row)

        self.ed_agy_endpoint = QLineEdit()
        self.ed_agy_endpoint.setPlaceholderText("(선택) 로컬 호환 엔드포인트 주소 (예: http://127.0.0.1:8080)")
        f_gem.addRow("로컬 브리지 주소:", self.ed_agy_endpoint)

        a_gem = QHBoxLayout()
        self.btn_gemini_test = QPushButton("연결 테스트")
        self.btn_gemini_test.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_gemini_test.clicked.connect(self.on_test_gemini)
        self.lbl_gemini_status = QLabel("미확인")
        self.lbl_gemini_status.setWordWrap(True)
        a_gem.addWidget(self.btn_gemini_test)
        a_gem.addWidget(self.lbl_gemini_status, 1)
        f_gem.addRow("상태:", a_gem)
        self.adv_api_section.add_widget(box_gem)

        lay.addWidget(self.adv_api_section)
        self.adv_api_section.hide()
        lay.addStretch(1)
        return page

    # --- 하위 탭 2: 소재 추천 · 키워드 (볼케이노킷은 고급 접이식) ---
    def _build_jev_topic_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 6, 8, 12)
        lay.setSpacing(10)

        # 소재 자동 추천 설정 (기본 노출)
        box_topic = QGroupBox("소재 자동 추천 키워드 · 유튜브 설정")
        form = QFormLayout(box_topic)
        form.setSpacing(8)

        self.chk_auto_topic = QCheckBox("프로그램을 열면 오늘의 추천 소재를 자동으로 불러오기")
        form.addRow("시작 시 자동 실행:", self.chk_auto_topic)

        cat_row = QHBoxLayout()
        cat_row.setSpacing(10)
        self._topic_cat_checks: dict[str, QCheckBox] = {}
        for cat_key in ("유튜브 재가공", "정보성 꿀팁", "이슈성", "국뽕 확장", "연예인"):
            cb = QCheckBox(cat_key)
            cb.setChecked(True)
            self._topic_cat_checks[cat_key] = cb
            cat_row.addWidget(cb)
        cat_row.addStretch()
        form.addRow("관심 분야:", cat_row)

        self.ed_topic_include = QLineEdit()
        self.ed_topic_include.setPlaceholderText("쉼표로 구분 (예: 생활 법률, 전세, 절약, AI 꿀팁, 연예인)")
        form.addRow("관심/포함 키워드:", self.ed_topic_include)

        self.ed_topic_exclude = QLineEdit()
        self.ed_topic_exclude.setPlaceholderText("추천에서 뺄 단어 (예: 정치, 코인, 사설)")
        form.addRow("제외 키워드:", self.ed_topic_exclude)

        yt_row, self.ed_youtube_key, _ = self._make_password_row(
            "선택 사항 — 없어도 공개 뉴스 RSS로 무료 자동 동작합니다"
        )
        form.addRow("유튜브 API 키:", yt_row)

        btn_row = QHBoxLayout()
        self.btn_topic_refresh = QPushButton("지금 추천 새로고침")
        self.btn_topic_refresh.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_topic_refresh.clicked.connect(self.on_refresh_topics_now)
        lbl_yt_note = QLabel("저장 후 상단 [오늘의 자동 소재 추천]과 3탭 제작에 바로 반영됩니다.")
        lbl_yt_note.setStyleSheet("color: #64748B; font-size: 12px;")
        lbl_yt_note.setWordWrap(True)
        btn_row.addWidget(self.btn_topic_refresh)
        btn_row.addWidget(lbl_yt_note, 1)
        form.addRow("즉시 동기화:", btn_row)
        lay.addWidget(box_topic)

        lay.addStretch(1)
        return page

    # --- 하위 탭 3: 이미지 생성기 연결 ---
    def _build_image_gen_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 6, 8, 12)
        lay.setSpacing(10)

        box_img = QGroupBox("캐러셀 배경 · 삽화 이미지 생성기 연결")
        form = QFormLayout(box_img)
        form.setSpacing(8)

        self.cmb_image_provider = QComboBox()
        self._populate_combo_pairs(self.cmb_image_provider, ROLE_IMAGE_OPTIONS)
        self.cmb_image_provider.currentIndexChanged.connect(self._sync_role_from_image_combo)
        form.addRow("이미지 생성 엔진:", self.cmb_image_provider)

        self.chk_auto_bg_img = QCheckBox("3탭 캐러셀 제작 시 [AI 배경 이미지 함께 생성] 기본으로 켜기")
        form.addRow("자동 배경 생성:", self.chk_auto_bg_img)

        self.cmb_default_image_style = QComboBox()
        self._populate_combo_pairs(self.cmb_default_image_style, IMAGE_STYLE_OPTIONS)
        form.addRow("기본 이미지 스타일:", self.cmb_default_image_style)

        self.kalcopy_selector = KalcopySelector()
        form.addRow("칼카피 · 글꼴 · 글자 크기:", self.kalcopy_selector)

        self.ed_custom_image_style = QLineEdit()
        self.ed_custom_image_style.setPlaceholderText(
            "선택 입력 — 예: 지브리풍 따뜻한 수채화, 파스텔 톤 (비워두면 위 스타일 기본값 사용)"
        )
        form.addRow("직접 화풍 문구(선택):", self.ed_custom_image_style)

        pex_row, self.ed_pexels_key, _ = self._make_password_row("선택 — pexels.com/api 무료 키 (넣으면 최우선 사용)")
        form.addRow("Pexels 무료 키:", pex_row)
        uns_row, self.ed_unsplash_key, _ = self._make_password_row("선택 — unsplash.com/developers 무료 Access Key")
        form.addRow("Unsplash 무료 키:", uns_row)
        pix_row, self.ed_pixabay_key, _ = self._make_password_row("선택 — pixabay.com/api/docs 무료 키")
        form.addRow("Pixabay 무료 키:", pix_row)
        a_img = QHBoxLayout()
        self.btn_image_test = QPushButton("연결 테스트")
        self.btn_image_test.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_image_test.clicked.connect(self.on_test_image)
        self.lbl_image_status = QLabel("준비됨 (실제 관련 사진 자동 수집)")
        self.lbl_image_status.setWordWrap(True)
        a_img.addWidget(self.btn_image_test)
        a_img.addWidget(self.lbl_image_status, 1)
        form.addRow("연결 상태:", a_img)

        lbl_img_note = QLabel(
            "• API 키 없이도 [구독 AI가 장면 검색어 생성 → Openverse·Wikimedia 무료 사진 → 구독 AI가 눈으로 검수]로 동작합니다.\n"
            "• 위 Pexels/Unsplash/Pixabay 무료 키를 넣으면 가장 먼저 사용합니다(추가 비용 없음).\n"            "• GPT / Gemini AI 생성 이미지를 쓰고 싶을 때만 [1. AI 연결 → 고급]에 API 키를 입력해 주세요."
        )
        lbl_img_note.setStyleSheet("color: #64748B; font-size: 12px;")
        lbl_img_note.setWordWrap(True)
        form.addRow("안내:", lbl_img_note)

        lay.addWidget(box_img)
        form.setRowVisible(0,False)
        lbl_img_note.setTextFormat(Qt.TextFormat.RichText)
        lbl_img_note.setOpenExternalLinks(True)
        lbl_img_note.setText(
            "Codex는 새 이미지 제작과 사진 검색을 지원합니다. Claude는 실제 사진을 검색하고 검수합니다.<br>"
            "키가 없어도 무료 사진(Openverse)을 찾지만, 키를 넣으면 더 많은 실사 사진·릴스 영상을 찾습니다.<br><br>"
            "<b>무료 키 받는 곳</b> (가입 · 로그인 후 아래 페이지에서 키 복사 → 위 칸에 붙여 넣고 [모든 설정 저장])<br>"
            "• Pixabay: <a href='https://pixabay.com/api/docs/'>pixabay.com/api/docs</a> "
            "— 로그인 후 페이지 중간 'Search Images' 표의 <b>key</b> 줄에 내 키가 보입니다. (사진 + 릴스 영상)<br>"
            "• Pexels: <a href='https://www.pexels.com/api/'>pexels.com/api</a> "
            "— [Get Started] → 사용 목적 입력 → 내 API 키 표시. (사진 + 릴스 영상)<br>"
            "• Unsplash: <a href='https://unsplash.com/developers'>unsplash.com/developers</a> "
            "— [Your apps] → [New Application] → Access Key 복사. (사진만)<br>"
            "구글 로그인이 하얀 화면에서 멈추면 시크릿 창(Ctrl+Shift+N)에서 하거나 이메일로 가입하세요."
        )

        self.adv_local_img_section = CollapsibleSection(
            "고급: 로컬 이미지 서버 직접 연결 (ComfyUI · WebUI, 필요할 때만)", expanded=False
        )
        box_local_img = QGroupBox("로컬 이미지 서버")
        f_limg = QFormLayout(box_local_img)
        self.ed_local_img_url = QLineEdit()
        self.ed_local_img_url.setPlaceholderText("로컬 서버 선택 시 (예: http://127.0.0.1:8188 또는 WebUI 주소)")
        f_limg.addRow("로컬 이미지 서버 주소:", self.ed_local_img_url)
        self.adv_local_img_section.add_widget(box_local_img)
        lay.addWidget(self.adv_local_img_section)
        self.adv_local_img_section.hide()

        lay.addStretch(1)
        return page

    # --- 하위 탭 4: 외부 도구 · 깃허브 · 폴더 ---
    def _build_tools_github_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(2, 6, 8, 12)
        lay.setSpacing(10)

        lay.addWidget(self._build_tools_group())
        lay.addWidget(self._build_github_group())
        lay.addWidget(self._build_folders_group())
        lay.addStretch(1)
        return page

    def _build_tools_group(self) -> QGroupBox:
        box = QGroupBox("외부 프로그램 · 보조 도구 연결 (ADB · FFmpeg · yt-dlp · 사용자 프로그램)")
        lay = QVBoxLayout(box)
        lay.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(6)
        self.ed_adb_path, self.lbl_adb_status = self._add_tool_row(
            form, "adb", "ADB (폰 연결 도구):", "비워 두면 내장 adb.exe 자동 사용"
        )
        self.ed_ffmpeg_path, self.lbl_ffmpeg_status = self._add_tool_row(
            form, "ffmpeg", "FFmpeg (영상 처리):", "비워 두면 PC에서 자동 탐지"
        )
        self.ed_ytdlp_path, self.lbl_ytdlp_status = self._add_tool_row(
            form, "yt-dlp", "yt-dlp (유튜브 소스):", "비워 두면 PC에서 자동 탐지"
        )
        tik_row, self.ed_tikhub_key, _ = self._make_password_row(
            "TikHub API 키 — 방송 장면·연예인 공식 채널 영상 검색용 (유료 잔액 필요)"
        )
        form.addRow("TikHub (영상 검색):", tik_row)
        tik_help = QLabel("키 받는 곳: <a href='https://user.tikhub.io/'>user.tikhub.io</a> — 가입 · 잔액 충전 후 API Keys 메뉴에서 키 생성 → 위 칸에 붙여 넣고 [모든 설정 저장]. "
                          "비워 두면 PC의 TIKHUB_API_KEY 환경 변수를 씁니다.")
        tik_help.setTextFormat(Qt.TextFormat.RichText)
        tik_help.setOpenExternalLinks(True)
        tik_help.setWordWrap(True)
        tik_help.setStyleSheet("color: #64748B; font-size: 12px;")
        form.addRow("", tik_help)
        lay.addLayout(form)

        sub_title = QLabel("사용자 정의 외부 프로그램 / 웹 도구 바로 열기 목록:")
        sub_title.setStyleSheet("color: #334155; font-weight: bold; margin-top: 6px;")
        lay.addWidget(sub_title)

        self.tbl_custom = QTableWidget(0, 3)
        self.tbl_custom.setHorizontalHeaderLabels(["도구 이름", "프로그램 경로(.exe) 또는 웹 주소(URL)", "실행"])
        self.tbl_custom.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_custom.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_custom.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl_custom.setColumnWidth(2, 92)
        self.tbl_custom.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_custom.setMinimumHeight(130)
        self.tbl_custom.setMaximumHeight(190)
        lay.addWidget(self.tbl_custom)

        add_row = QHBoxLayout()
        self.ed_custom_name = QLineEdit()
        self.ed_custom_name.setPlaceholderText("이름 (예: 포토샵, 유튜브, 캔바)")
        self.ed_custom_target = QLineEdit()
        self.ed_custom_target.setPlaceholderText("실행 파일 경로(.exe) 또는 https:// 웹 주소")
        btn_pick_exe = QPushButton("프로그램 찾기")
        btn_pick_exe.clicked.connect(self.on_browse_custom_exe)
        btn_add_custom = QPushButton("목록 추가")
        btn_add_custom.setStyleSheet("background-color: #15803D; color: #FFFFFF; font-weight: bold;")
        btn_add_custom.clicked.connect(self.on_add_custom_connection)
        btn_del_custom = QPushButton("선택 삭제")
        btn_del_custom.clicked.connect(self.on_delete_custom_connection)

        add_row.addWidget(self.ed_custom_name, 1)
        add_row.addWidget(self.ed_custom_target, 2)
        add_row.addWidget(btn_pick_exe)
        add_row.addWidget(btn_add_custom)
        add_row.addWidget(btn_del_custom)
        lay.addLayout(add_row)
        return box

    def _add_tool_row(
        self,
        form: QFormLayout,
        tool_name: str,
        label_text: str,
        placeholder: str,
    ) -> tuple[QLineEdit, QLabel]:
        wrap = QVBoxLayout()
        wrap.setSpacing(3)
        row = QHBoxLayout()
        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        btn_browse = QPushButton("찾아보기")
        btn_browse.clicked.connect(lambda _chk=False, t=tool_name, ed=edit: self._on_browse_tool(t, ed))
        btn_check = QPushButton("상태 확인")
        btn_check.clicked.connect(lambda _chk=False, t=tool_name: self.check_single_tool(t))
        row.addWidget(edit, 1)
        row.addWidget(btn_browse)
        row.addWidget(btn_check)

        lbl_status = QLabel("연결 확인을 눌러 주세요")
        lbl_status.setStyleSheet("color: #64748B; font-size: 12px;")
        lbl_status.setWordWrap(True)

        wrap.addLayout(row)
        wrap.addWidget(lbl_status)
        form.addRow(label_text, wrap)
        return edit, lbl_status

    def _build_github_group(self) -> QGroupBox:
        box = QGroupBox("깃허브 자동 업데이트 연결")
        form = QFormLayout(box)
        form.setSpacing(8)

        self.ed_gh_repo = QLineEdit()
        self.ed_gh_repo.setPlaceholderText(f"기본값: {version.DEFAULT_GITHUB_REPO}")
        form.addRow("저장소 주소:", self.ed_gh_repo)

        tok_row, self.ed_gh_token, _ = self._make_password_row(
            "비공개 저장소일 때만 입력 (공개 저장소는 비워 두세요)"
        )
        form.addRow("비공개 토큰 (선택):", tok_row)

        self.chk_auto_update = QCheckBox("프로그램 시작 시 새 버전 자동 확인")
        form.addRow("자동 확인:", self.chk_auto_update)

        act_row = QHBoxLayout()
        self.btn_gh_check = QPushButton("지금 업데이트 확인")
        self.btn_gh_check.setStyleSheet("background-color: #1D4ED8; color: #FFFFFF; font-weight: bold;")
        self.btn_gh_check.clicked.connect(self.on_check_update_now)
        self.lbl_gh_status = QLabel(f"현재 설치 버전: v{version.APP_VERSION}")
        self.lbl_gh_status.setWordWrap(True)
        act_row.addWidget(self.btn_gh_check)
        act_row.addWidget(self.lbl_gh_status, 1)
        form.addRow("업데이트 상태:", act_row)
        return box

    def _build_folders_group(self) -> QGroupBox:
        box = QGroupBox("저장 폴더 및 기본 설정")
        lay = QVBoxLayout(box)
        lay.setSpacing(8)

        form = QFormLayout()
        r1 = QHBoxLayout()
        self.ed_output_dir = QLineEdit(str(app_paths.OUTPUT_DIR))
        self.ed_output_dir.setReadOnly(True)
        btn_open_out = QPushButton("폴더 열기")
        btn_open_out.clicked.connect(lambda _chk=False: self._open_folder(app_paths.OUTPUT_DIR))
        r1.addWidget(self.ed_output_dir, 1)
        r1.addWidget(btn_open_out)
        form.addRow("결과물 저장 폴더:", r1)

        log_dir = app_paths.PROGRAM_DIR / "logs"
        r2 = QHBoxLayout()
        self.ed_log_dir = QLineEdit(f"{log_dir}  (설정 로그: {app_paths.LOG_DIR})")
        self.ed_log_dir.setReadOnly(True)
        btn_open_log = QPushButton("로그 폴더 열기")
        btn_open_log.clicked.connect(
            lambda _chk=False: self._open_folder(log_dir if log_dir.exists() else app_paths.LOG_DIR)
        )
        r2.addWidget(self.ed_log_dir, 1)
        r2.addWidget(btn_open_log)
        form.addRow("오류 로그 폴더:", r2)
        lay.addLayout(form)
        return box

    # --- 데이터 로드 / 저장 / 복원 ---
    def reload_ai_settings(self) -> None:
        """3탭 AI 설정 대화상자에서 변경된 키를 커넥터 입력칸에도 동기화합니다."""
        ai = load_ai_settings()
        if ai.api_key:
            prov = ai.provider
            if prov == "openai" or (prov == "auto" and ai.api_key.startswith("sk-") and not ai.api_key.startswith("sk-ant-")):
                self.ed_openai_key.setText(ai.api_key)
                if ai.model:
                    self.cmb_openai_text.setCurrentText(ai.model)
            elif prov == "anthropic" or (prov == "auto" and ai.api_key.startswith("sk-ant-")):
                self.ed_claude_key.setText(ai.api_key)
                if ai.model:
                    self.cmb_claude_model.setCurrentText(ai.model)
            elif prov == "gemini" or (prov == "auto" and ai.api_key.startswith("AIza")):
                self.ed_gemini_key.setText(ai.api_key)
                if ai.model:
                    self.cmb_gemini_text.setCurrentText(ai.model)

    def load_all_settings(self) -> None:
        conn = load_connectors_config()
        roles = conn["roles"]
        self._set_combo_by_data(self.cmb_role_topic, roles["topic_engine"])
        self._set_combo_by_data(self.cmb_role_writer, roles["writer_engine"])
        self._set_combo_by_data(self.cmb_role_image, roles["image_engine"])

        oai = conn["openai"]
        self.chk_openai_enabled.setChecked(oai["enabled"])
        self.ed_openai_key.setText(oai["api_key"])
        self.cmb_openai_text.setCurrentText(oai["text_model"])
        self.cmb_openai_image.setCurrentText(oai["image_model"])

        cdx = conn["codex"]
        self.chk_codex_enabled.setChecked(cdx["enabled"])
        self.cmb_codex_model.setCurrentText(cdx.get("model") or "최신 자동 (CLI 기본)")
        self.ed_codex_path.setText(cdx["cli_path"])

        cld = conn["claude"]
        self.chk_claude_enabled.setChecked(cld["enabled"])
        self.chk_claude_prefer_cli.setChecked(cld["prefer_cli"])
        self.ed_claude_key.setText(cld["api_key"])
        self.cmb_claude_model.setCurrentText(cld["model"])
        self.ed_claude_cli_path.setText(cld["cli_path"])

        gem = conn["gemini"]
        self.chk_gemini_enabled.setChecked(gem["enabled"])
        self.ed_gemini_key.setText(gem["api_key"])
        self.cmb_gemini_text.setCurrentText(gem["text_model"])
        self.cmb_gemini_image.setCurrentText(gem["image_model"])
        self.ed_agy_endpoint.setText(gem["agy_endpoint"])

        img = conn["image_gen"]
        self._set_combo_by_data(self.cmb_image_provider, roles["image_engine"])
        self.ed_local_img_url.setText(img["local_url"])
        self.chk_auto_bg_img.setChecked(img["auto_generate_bg"])
        self._set_combo_by_data(self.cmb_default_image_style, img.get("image_style", "photo"))
        self.ed_custom_image_style.setText(img.get("custom_style_prompt", ""))
        stock = conn.get("stock_images") or {}
        self.ed_pexels_key.setText(stock.get("pexels_key", ""))
        self.ed_unsplash_key.setText(stock.get("unsplash_key", ""))
        self.ed_pixabay_key.setText(stock.get("pixabay_key", ""))
        self.reload_ai_settings()

        app_cfg = load_app_settings()
        tools = app_cfg.get("tools", {})
        self.ed_adb_path.setText(tools.get("adb_path", ""))
        self.ed_ffmpeg_path.setText(tools.get("ffmpeg_path", ""))
        self.ed_ytdlp_path.setText(tools.get("ytdlp_path", ""))
        self.ed_tikhub_key.setText(tools.get("tikhub_key", ""))
        self._populate_custom_table(app_cfg.get("custom_connections", []))

        topic = app_cfg.get("topic", {})
        self.chk_auto_topic.setChecked(bool(topic.get("auto_recommend_on_start", True)))
        cats = topic.get("categories") if isinstance(topic.get("categories"), dict) else {}
        for cat_key, cb in self._topic_cat_checks.items():
            cb.setChecked(bool(cats.get(cat_key, True)))
        self.ed_topic_include.setText(topic.get("include_keywords", ""))
        self.ed_topic_exclude.setText(topic.get("exclude_keywords", ""))
        self.ed_youtube_key.setText(topic.get("youtube_api_key", ""))

        upd = load_update_settings()
        self.ed_gh_repo.setText(upd.get("repo", ""))
        self.ed_gh_token.setText(upd.get("token", ""))
        self.chk_auto_update.setChecked(bool(upd.get("auto_check", True)))

        self.provider.setCurrentIndex(self.provider.findData(ai_session.read()))
        self._choose_provider()

    def _choose_provider(self,*args):
        name=self.provider.currentData()
        for key,box in self.provider_boxes.items():
            box.setVisible(key==name or name=="both")
        self.chk_codex_enabled.setChecked(name in ("codex","both"))
        self.chk_claude_enabled.setChecked(name in ("claude","both"))
        self.chk_claude_prefer_cli.setChecked(True)
        desc={"claude":"실제 사진 검색·검수 전용 · 새 그림과 캐릭터 생성 불가",
              "both":"글·검수는 Claude(빠름), 맞는 실제 사진이 없을 때만 Codex가 사진을 새로 만듦(정확) · 두 구독 모두 로그인 필요"}.get(name,"실제 사진 검색·검수 및 새 이미지 생성")
        self.provider_hint.setText("현재 "+ai_session.LABEL+" · 추천 분류, 대본, 검수 · "+desc)

    def collect_connectors_config(self) -> dict[str, Any]:
        return {
            "roles": {
                "topic_engine": str(self.cmb_role_topic.currentData() or "auto"),
                "writer_engine": str(self.cmb_role_writer.currentData() or "auto"),
                "image_engine": str(self.cmb_role_image.currentData() or "builtin"),
            },
            "openai": {
                "enabled": self.chk_openai_enabled.isChecked(),
                "api_key": self.ed_openai_key.text().strip(),
                "text_model": self.cmb_openai_text.currentText().strip() or "최신 자동 (CLI 기본)",
                "image_model": self.cmb_openai_image.currentText().strip() or "gpt-image-1",
            },
            "codex": {
                "enabled": self.chk_codex_enabled.isChecked(),
                "cli_path": self.ed_codex_path.text().strip(),
                "model": self.cmb_codex_model.currentText().strip() or "최신 자동 (CLI 기본)",
            },
            "claude": {
                "enabled": self.chk_claude_enabled.isChecked(),
                "prefer_cli": self.chk_claude_prefer_cli.isChecked(),
                "api_key": self.ed_claude_key.text().strip(),
                "model": self.cmb_claude_model.currentText().strip() or "최신 자동 (CLI 기본)",
                "cli_path": self.ed_claude_cli_path.text().strip(),
            },
            "gemini": {
                "enabled": self.chk_gemini_enabled.isChecked(),
                "api_key": self.ed_gemini_key.text().strip(),
                "text_model": self.cmb_gemini_text.currentText().strip() or "gemini-2.5-pro",
                "image_model": self.cmb_gemini_image.currentText().strip() or "imagen-3.0-generate-002",
                "agy_endpoint": self.ed_agy_endpoint.text().strip(),
            },
            "jev_search": {"enabled": False, "priority": False},
            "image_gen": {
                "provider": str(self.cmb_role_image.currentData() or "builtin"),
                "local_url": self.ed_local_img_url.text().strip() or "http://127.0.0.1:8188",
                "auto_generate_bg": self.chk_auto_bg_img.isChecked(),
                "image_style": str(self.cmb_default_image_style.currentData() or "photo"),
                "custom_style_prompt": self.ed_custom_image_style.text().strip(),
            },
            "stock_images": {
                "pexels_key": self.ed_pexels_key.text().strip(),
                "unsplash_key": self.ed_unsplash_key.text().strip(),
                "pixabay_key": self.ed_pixabay_key.text().strip(),
            },
        }

    def collect_app_settings(self) -> dict[str, Any]:
        custom_rows: list[dict[str, str]] = []
        for row in range(self.tbl_custom.rowCount()):
            name_item = self.tbl_custom.item(row, 0)
            target_item = self.tbl_custom.item(row, 1)
            name = name_item.text().strip() if name_item else ""
            target = target_item.text().strip() if target_item else ""
            if name and target:
                custom_rows.append({"name": name, "target": target})
        return {
            "tools": {
                "adb_path": self.ed_adb_path.text().strip(),
                "ffmpeg_path": self.ed_ffmpeg_path.text().strip(),
                "ytdlp_path": self.ed_ytdlp_path.text().strip(),
                "tikhub_key": self.ed_tikhub_key.text().strip(),
            },
            "custom_connections": custom_rows,
            "topic": {
                "auto_recommend_on_start": self.chk_auto_topic.isChecked(),
                "include_keywords": self.ed_topic_include.text().strip(),
                "exclude_keywords": self.ed_topic_exclude.text().strip(),
                "youtube_api_key": self.ed_youtube_key.text().strip(),
                "categories": {
                    cat_key: cb.isChecked() for cat_key, cb in self._topic_cat_checks.items()
                },
            },
        }

    def save_all_settings(self) -> None:
        saved_conn = save_connectors_config(
            self.collect_connectors_config(),
            sync_ai_settings=False,
            auto_promote=False,
        )
        roles = saved_conn["roles"]
        self._set_combo_by_data(self.cmb_role_topic, roles["topic_engine"])
        self._set_combo_by_data(self.cmb_role_writer, roles["writer_engine"])
        self._set_combo_by_data(self.cmb_role_image, roles["image_engine"])
        self._set_combo_by_data(self.cmb_image_provider, roles["image_engine"])
        self.chk_auto_bg_img.setChecked(bool(saved_conn["image_gen"].get("auto_generate_bg", False)))

        save_app_settings(self.collect_app_settings())
        repo_norm = normalize_github_repo(self.ed_gh_repo.text()) or version.DEFAULT_GITHUB_REPO
        self.ed_gh_repo.setText(repo_norm)
        save_update_settings(
            repo=repo_norm,
            token=self.ed_gh_token.text().strip(),
            auto_check=self.chk_auto_update.isChecked(),
        )
        ai_session.save(self.provider.currentData())
        self.ai_settings_changed.emit()
        self.update_settings_changed.emit()

    def on_save_all(self) -> None:
        self.save_all_settings()
        if ai_session.read() != ai_session.CHOICE:
            # 제작 AI를 바꿨으면 앱을 다시 열어야 적용된다. 사용자가 직접 끄고 켤 필요 없이 바로 다시 시작한다.
            ans = QMessageBox.question(
                self,
                "제작 AI 변경",
                f"제작 AI를 {self.provider.currentText()}(으)로 바꿨습니다.\n지금 프로그램을 다시 시작해서 바로 적용할까요?",
            )
            if ans == QMessageBox.StandardButton.Yes:
                if not restart_app(self):
                    self.lbl_save_feedback.setText("진행 중인 작업이 끝난 뒤 프로그램을 닫았다 다시 열면 적용됩니다.")
                return

        writer_desc=self.provider.currentText()+" · 앱을 다시 열면 적용됩니다."
        self.lbl_save_feedback.setText(
            f"저장 완료 ({writer_desc}) · 설정 위치: {app_paths.CONNECTORS_JSON}"
        )
        QMessageBox.information(
            self,
            "저장 완료",
            f"모든 연결 및 설정을 저장했습니다.\n\n선택한 제작 AI: {writer_desc}\n설정 파일: {app_paths.CONNECTORS_JSON}",
        )

    def on_reset_defaults(self) -> None:
        ans = QMessageBox.question(
            self,
            "기본값 복원",
            "AI 연결, 이미지 생성기, 외부 도구 및 깃허브 주소를 기본값으로 되돌릴까요?",
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.reset_to_defaults()
        self.lbl_save_feedback.setText("기본값으로 복원했습니다.")

    def reset_to_defaults(self) -> None:
        ai_session.save("codex")
        reset_connectors_config()
        reset_app_settings()
        save_ai_settings(AISettings(provider="auto", api_key="", model=""))
        save_update_settings(
            repo=version.DEFAULT_GITHUB_REPO,
            token="",
            auto_check=True,
        )
        self.load_all_settings()
        self.refresh_all_tool_statuses()
        self.ai_settings_changed.emit()
        self.update_settings_changed.emit()

    # --- 비동기 연결 테스트 ---
    def _run_connector_test(
        self,
        key: str,
        btn: QPushButton,
        lbl: QLabel,
        fn: Callable[[], tuple[bool, str, str]],
    ) -> None:
        prev = self._test_threads.get(key)
        if prev and prev.isRunning():
            return
        btn.setEnabled(False)
        lbl.setText("연결 연결 확인을 눌러 주세요")
        lbl.setStyleSheet("color: #4338CA;")
        th = ConnectorTestThread(key, fn, parent=self)
        th.finished_test.connect(lambda k, ok, res, msg, b=btn, l=lbl: self._on_connector_test_done(k, ok, res, msg, b, l))
        self._test_threads[key] = th
        th.start()

    def _on_connector_test_done(
        self,
        key: str,
        ok: bool,
        resolved: str,
        msg: str,
        btn: QPushButton,
        lbl: QLabel,
    ) -> None:
        btn.setEnabled(True)
        lbl.setText(f"{msg} · {resolved}" if (ok and resolved) else msg)
        lbl.setStyleSheet("color: #15803D;" if ok else "color: #B45309;")
        if key == "codex" and resolved and not self.ed_codex_path.text().strip():
            self.ed_codex_path.setText(resolved)
        if key == "claude" and resolved and not self.ed_claude_cli_path.text().strip():
            self.ed_claude_cli_path.setText(resolved)

    def on_test_openai(self) -> None:
        key = self.ed_openai_key.text().strip()
        model = self.cmb_openai_text.currentText().strip() or "최신 자동 (CLI 기본)"
        self._run_connector_test(
            "openai",
            self.btn_openai_test,
            self.lbl_openai_status,
            lambda: (*test_openai_connection(key, model)[:1], "", test_openai_connection(key, model)[1]),
        )

    def on_test_codex(self) -> None:
        path = self.ed_codex_path.text().strip()
        self._run_connector_test(
            "codex",
            self.btn_codex_test,
            self.lbl_codex_status,
            lambda: test_cli_tool("codex", path),
        )

    def on_test_claude(self) -> None:
        key = self.ed_claude_key.text().strip()
        model = self.cmb_claude_model.currentText().strip() or "최신 자동 (CLI 기본)"
        cli = self.ed_claude_cli_path.text().strip()
        self._run_connector_test(
            "claude",
            self.btn_claude_test,
            self.lbl_claude_status,
            lambda: test_cli_tool('claude', cli),
        )

    def on_test_gemini(self) -> None:
        key = self.ed_gemini_key.text().strip()
        model = self.cmb_gemini_text.currentText().strip() or "gemini-2.5-pro"
        ep = self.ed_agy_endpoint.text().strip()

        def _do() -> tuple[bool, str, str]:
            ok, msg = test_gemini_agy_connection(key, model, ep)
            return ok, "", msg

        self._run_connector_test("gemini", self.btn_gemini_test, self.lbl_gemini_status, _do)

    def on_test_image(self) -> None:
        # 이 칸의 [연결 테스트]는 바로 위 무료 사진 키(Pixabay·Pexels·Unsplash)를 검사한다.
        stock = self.collect_connectors_config().get("stock_images", {})
        keys = {k: str(stock.get(f"{k}_key") or "") for k in ("pixabay", "pexels", "unsplash")}

        def _do() -> tuple[bool, str, str]:
            from core.image_pipeline import test_free_photo_keys
            ok, msg = test_free_photo_keys(keys)
            return ok, "", msg

        self._run_connector_test("image", self.btn_image_test, self.lbl_image_status, _do)

    def _show_cli_login_guide(self, cli_kind: str) -> None:
        """API 키 없이 브라우저 구독 계정으로 로그인하는 쉬운 방법을 안내합니다."""
        if cli_kind == "claude":
            QMessageBox.information(
                self,
                "클로드 (Claude) 브라우저 로그인 안내",
                "API 키를 발급받지 않아도 Claude 구독 계정으로 바로 사용할 수 있습니다.\n\n"
                "1. 윈도우 시작 메뉴에서 [PowerShell] 또는 [명령 프롬프트]를 엽니다.\n"
                "2. 아래 명령어를 입력하고 엔터를 누릅니다:\n"
                "   claude auth login\n"
                "3. 열리는 인터넷 브라우저에서 Claude 계정으로 로그인합니다.\n"
                "4. 이 화면으로 돌아와 [연결 확인]을 누르면 초록불로 바뀝니다.",
            )
        else:
            QMessageBox.information(
                self,
                "GPT / 코덱스 (ChatGPT) 브라우저 로그인 안내",
                "OpenAI API 키를 발급받지 않아도 ChatGPT 구독 계정으로 바로 사용할 수 있습니다.\n\n"
                "1. 윈도우 시작 메뉴에서 [PowerShell] 또는 [명령 프롬프트]를 엽니다.\n"
                "2. 아래 명령어를 입력하고 엔터를 누릅니다:\n"
                "   codex login\n"
                "3. 열리는 인터넷 브라우저에서 ChatGPT 계정으로 로그인합니다.\n"
                "4. 이 화면으로 돌아와 [연결 확인]을 누르면 초록불로 바뀝니다.",
            )

    def _browse_cli_exe(self, cli_name: str, edit: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"{cli_name} 실행 파일 선택",
            str(Path.home()),
            "실행 파일 (*.exe *.cmd *.bat);;모든 파일 (*.*)",
        )
        if path:
            edit.setText(path)

    # --- 사용자 정의 프로그램/웹 목록 ---
    def _populate_custom_table(self, rows: list[dict[str, str]]) -> None:
        self.tbl_custom.setRowCount(0)
        for item in rows:
            self._append_custom_row(item.get("name", ""), item.get("target", ""))

    def _append_custom_row(self, name: str, target: str) -> None:
        r = self.tbl_custom.rowCount()
        self.tbl_custom.insertRow(r)
        self.tbl_custom.setItem(r, 0, QTableWidgetItem(name))
        self.tbl_custom.setItem(r, 1, QTableWidgetItem(target))
        btn = QPushButton("바로 열기")
        btn.setStyleSheet("background-color: #0F766E; color: #FFFFFF; padding: 3px 8px;")
        btn.clicked.connect(lambda _chk=False, row_idx=r: self._open_custom_row(row_idx))
        self.tbl_custom.setCellWidget(r, 2, btn)

    def _open_custom_row(self, row_idx: int) -> None:
        item = self.tbl_custom.item(row_idx, 1)
        target = item.text().strip() if item else ""
        ok, msg = open_path_or_url(target)
        if not ok:
            QMessageBox.warning(self, "열기 실패", msg)

    def on_browse_custom_exe(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "연결할 프로그램 선택",
            str(Path.home()),
            "실행 파일 (*.exe *.bat *.cmd);;모든 파일 (*.*)",
        )
        if path:
            self.ed_custom_target.setText(path)
            if not self.ed_custom_name.text().strip():
                self.ed_custom_name.setText(Path(path).stem)

    def on_add_custom_connection(self) -> None:
        name = self.ed_custom_name.text().strip()
        target = self.ed_custom_target.text().strip()
        if not name or not target:
            QMessageBox.information(self, "입력 필요", "도구 이름과 경로(또는 웹 주소)를 모두 입력해 주세요.")
            return
        self._append_custom_row(name, target)
        self.ed_custom_name.clear()
        self.ed_custom_target.clear()

    def on_delete_custom_connection(self) -> None:
        row = self.tbl_custom.currentRow()
        if row < 0:
            return
        self.tbl_custom.removeRow(row)
        for r in range(self.tbl_custom.rowCount()):
            btn = QPushButton("바로 열기")
            btn.setStyleSheet("background-color: #0F766E; color: #FFFFFF; padding: 3px 8px;")
            btn.clicked.connect(lambda _chk=False, row_idx=r: self._open_custom_row(row_idx))
            self.tbl_custom.setCellWidget(r, 2, btn)

    # --- 외부 도구 탐색 및 상태 확인 ---
    def _on_browse_tool(self, tool_name: str, edit: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"{tool_name} 실행 파일 선택",
            str(app_paths.BIN_DIR),
            "실행 파일 (*.exe);;모든 파일 (*.*)",
        )
        if path:
            edit.setText(path)
            self.check_single_tool(tool_name)

    def refresh_all_tool_statuses(self) -> None:
        for tool in ("adb", "ffmpeg", "yt-dlp"):
            self.check_single_tool(tool)

    def check_single_tool(self, tool_name: str) -> None:
        custom_map = {
            "adb": self.ed_adb_path.text().strip(),
            "ffmpeg": self.ed_ffmpeg_path.text().strip(),
            "yt-dlp": self.ed_ytdlp_path.text().strip(),
        }
        lbl_map = {
            "adb": self.lbl_adb_status,
            "ffmpeg": self.lbl_ffmpeg_status,
            "yt-dlp": self.lbl_ytdlp_status,
        }
        lbl = lbl_map[tool_name]
        lbl.setText("상태 연결 확인을 눌러 주세요")
        lbl.setStyleSheet("color: #4338CA; font-size: 12px;")

        prev = self._tool_threads.get(tool_name)
        if prev and prev.isRunning():
            return
        th = ToolCheckThread(tool_name, custom_map[tool_name], parent=self)
        th.finished_check.connect(self._on_tool_checked)
        self._tool_threads[tool_name] = th
        th.start()

    def _on_tool_checked(self, tool_name: str, ok: bool, resolved: str, _ver: str, note: str) -> None:
        lbl_map = {
            "adb": self.lbl_adb_status,
            "ffmpeg": self.lbl_ffmpeg_status,
            "yt-dlp": self.lbl_ytdlp_status,
        }
        lbl = lbl_map.get(tool_name)
        if not lbl:
            return
        if ok:
            lbl.setText(f"{note} · {resolved}")
            lbl.setStyleSheet("color: #15803D; font-size: 12px;")
        else:
            lbl.setText(note)
            lbl.setStyleSheet("color: #B45309; font-size: 12px;")

    # --- 소재 추천 새로고침 ---
    def on_refresh_topics_now(self) -> None:
        self.save_all_settings()
        self.topic_refresh_requested.emit()
        self.lbl_save_feedback.setText("추천 소재를 새로 불러오도록 요청했습니다.")

    # --- 깃허브 업데이트 확인 ---
    def on_check_update_now(self) -> None:
        if self._upd_thread and self._upd_thread.isRunning():
            return
        self.save_all_settings()
        self.btn_gh_check.setEnabled(False)
        self.lbl_gh_status.setText("깃허브 최신 버전 연결 확인을 눌러 주세요")
        self.lbl_gh_status.setStyleSheet("color: #4338CA;")
        cfg = load_update_settings()
        self._upd_thread = UpdateCheckThread(settings=cfg, parent=self)
        self._upd_thread.finished_result.connect(self._on_update_checked)
        self._upd_thread.start()

    def _on_update_checked(self, res: UpdateCheckResult) -> None:
        self.btn_gh_check.setEnabled(True)
        if not res.ok:
            self.lbl_gh_status.setText(f"확인 실패: {res.error}")
            self.lbl_gh_status.setStyleSheet("color: #DC2626;")
            return
        if res.has_update:
            self.lbl_gh_status.setText(f"새 버전 v{res.latest_version} 발견! 업데이트 창을 엽니다.")
            self.lbl_gh_status.setStyleSheet("color: #15803D; font-weight: bold;")
            dlg = UpdateDialog(initial_result=res, parent=self)
            dlg.exec()
        else:
            self.lbl_gh_status.setText(f"현재 최신 버전입니다 (v{res.current_version}).")
            self.lbl_gh_status.setStyleSheet("color: #15803D;")

    def _open_folder(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        ok, msg = open_path_or_url(str(folder))
        if not ok:
            QMessageBox.warning(self, "폴더 열기 실패", msg)

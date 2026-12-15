"""탭 3: 명령문 1~8 자동 실행 허브 + 4:5 캐러셀 자동 생성기 (책 4·5·6장 · 명령 01~08)."""
from __future__ import annotations

from core import studio_ai as ai_session
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import app_paths
from core.carousel_maker import (
    CarouselConfig,
    SlideSpec,
    _resolve_render_options,
    build_contact_sheet,
    check_carousel_rules,
    find_korean_bold_font,
    generate_carousel_folder,
    load_all_commands,
    load_carousel_meta,
    regenerate_single_slide_image,
    render_single_slide,
    render_thumbnail_slide,
    save_carousel_meta,
)
from core.command_engine import (
    AISettings,
    CommandExecResult,
    detect_ai_connection,
    execute_builtin_command,
    load_ai_settings,
    mask_api_key,
    save_ai_settings,
)
from core.connectors import (
    IMAGE_STYLE_OPTIONS,
    has_connected_image_ai,
    load_connectors_config,
    normalize_image_style,
)
from core.storage import append_used_topic, check_duplicate_topic
from ui.folder_opener import open_folder_in_ui
from ui.kalcopy_selector import KalcopySelector
from ui.step_progress_bar import StepProgressCard


class SingleSlideRegenWorker(QThread):
    """완성된 캐러셀 중 선택한 1장의 이미지만 백그라운드에서 새로 생성합니다."""

    completed = Signal(int, str, str, str, str)
    failed = Signal(str)

    def __init__(
        self,
        out_dir: Path,
        cfg: CarouselConfig,
        slide_index: int,
        custom_query: str = "",
        exclude_urls: list[str] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.out_dir = out_dir
        self.cfg = cfg
        self.slide_index = slide_index
        self.custom_query = custom_query
        self.exclude_urls = list(exclude_urls or [])

    def run(self) -> None:
        try:
            out_file, new_img_path, used_url, sheet_path = regenerate_single_slide_image(
                out_dir=self.out_dir,
                cfg=self.cfg,
                slide_index=self.slide_index,
                custom_query=self.custom_query,
                exclude_urls=self.exclude_urls,
            )
            self.completed.emit(
                self.slide_index,
                str(out_file),
                new_img_path,
                used_url,
                str(sheet_path),
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class ContentExecWorker(QThread):
    """명령문 실행 및 4:5 캐러셀 이미지 생성을 백그라운드에서 처리합니다."""

    step_changed = Signal(int, int, str)
    completed = Signal(object, str, list, str)
    failed = Signal(int, str)

    def __init__(
        self,
        cid: str,
        user_input: str,
        account_name: str,
        extra: dict,
        auto_render: bool,
        accent_hex: str,
        output_format: str,
        use_ai_images: bool,
        record_used: bool,
        image_style: str = "photo",
        custom_style_prompt: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.cid = cid
        self.user_input = user_input
        self.account_name = account_name
        self.extra = dict(extra)
        self.auto_render = auto_render
        self.accent_hex = accent_hex
        self.output_format = output_format
        self.use_ai_images = use_ai_images
        self.record_used = record_used
        self.image_style = normalize_image_style(image_style)
        self.custom_style_prompt = (custom_style_prompt or "").strip()
        self.design = {}
        self.resume_cfg = None
        self.cover_only = False
        self.prepared = None

    def signature(self):
        return (self.cid,self.user_input,self.account_name,self.extra.get("search_query",""),
                self.extra.get("baseline_topic",""),self.image_style,self.custom_style_prompt,
                self.use_ai_images,self.output_format,self.accent_hex,
                tuple(sorted((k,v) for k,v in self.design.items() if k!="channel_key")))

    def run(self) -> None:
        cur_step = 1
        try:
            cfg=self.resume_cfg
            if self.prepared is not None:
                from copy import deepcopy
                res=deepcopy(self.prepared[0])
                self.step_changed.emit(1,25,"선택한 표지와 대본을 불러왔습니다.")
            elif cfg is not None:
                self.step_changed.emit(1,25,"기존 대본 복원 · 중단 작업 이어서 제작")
                res=CommandExecResult(self.cid,True,cfg.topic_title,"기존 대본으로 이어서 제작",topic_title=cfg.topic_title,mode_label=cfg.mode,source_link=cfg.source_link,slides=cfg.slides)
            else:
                self.step_changed.emit(1, 25, "▶ 2단계: 글·대본 및 슬라이드 구성 작성 중...")
                res = execute_builtin_command(
                    self.cid,
                    user_input=self.user_input,
                    account_name=self.account_name,
                    extra=self.extra,
                )
            out_dir_str = ""
            path_strs: list[str] = []
            sheet_str = ""

            if self.auto_render and res.action_type == "carousel" and res.slides:
                cur_step = 2
                if not self.cover_only:self.step_changed.emit(2, 55, "▶ 3단계: 관련 사진 자동 수집 & 4:5 카드뉴스 제작 중...")
                cfg = self.resume_cfg or CarouselConfig(
                    account_name=self.account_name,
                    topic_title=res.topic_title or "캐러셀",
                    mode=res.mode_label or "유튜브 재가공 (대본형 추천)",
                    source_link=res.source_link or "",
                    accent_hex=self.accent_hex,
                    output_format=self.output_format,
                    use_ai_images=self.use_ai_images,
                    auto_fetch_media=True,
                    media_query=str(self.extra.get("search_query") or ""),
                    image_style=self.image_style,
                    custom_style_prompt=self.custom_style_prompt,
                    slides=res.slides,
                    **self.design,
                )
                def report(index,total,attempt,reason):
                    if self.cover_only:
                        self.step_changed.emit(2,55,f"표지 재생성 {attempt}/2" if attempt else "표지 이미지 생성 중")
                        return
                    stage=f"검수 의견 반영 · 장면 재설계 {attempt}/2" if attempt else "이미지 제작 및 대조"
                    self.step_changed.emit(2,55+int(41*(index-1)/total),f"{index}/{total}장 · {stage}")
                if self.cover_only:
                    import hashlib,tempfile
                    from core.carousel_maker import prepare_media,_resolve_render_options
                    from copy import copy
                    tmp=Path(tempfile.mkdtemp(prefix="cover-",dir=app_paths.DATA_ROOT))
                    cover=copy(cfg)
                    cover.slides=cfg.slides[:1]
                    cover._preview_only=True
                    cover._on_review=lambda:self.step_changed.emit(3,85,"AI 표지 검수 중")
                    self.step_changed.emit(2,55,"표지 준비 중" if self.use_ai_images else "표지 사진 수집 중")
                    urls={}
                    prepare_media(cover,tmp,urls,_resolve_render_options(cover)[0],report)
                    src=cover.slides[0].image_path
                    digest=hashlib.sha256(Path(src).read_bytes()).hexdigest() if src else None
                    self.output_cover=(res,cover,digest,urls)
                    return
                if self.prepared is not None and self.prepared[2]:
                    cfg._selected_cover=self.prepared[2:]
                out_dir, paths, sheet_path = generate_carousel_folder(cfg,progress=report)
                for g_note in cfg.generation_notes:
                    if g_note not in res.extra_lines:
                        res.extra_lines.append(g_note)
                if cfg.generation_notes and any("호출 실패" in n for n in cfg.generation_notes):
                    fail_note = next(n for n in cfg.generation_notes if "호출 실패" in n)
                    self.step_changed.emit(2, 80, f"▶ 3단계: {fail_note}")
                unique_imgs = len({s.image_path for s in res.slides if s.image_path})
                if unique_imgs > 0:
                    res.extra_lines.append(f"배경 이미지 {unique_imgs}장 적용 완료")
                if self.record_used or (cfg.slides and cfg.slides[0].policy):
                    append_used_topic(
                        account=cfg.account_name,
                        mode=cfg.mode,
                        topic=cfg.topic_title,
                        link=cfg.source_link,
                        output_folder=out_dir.name,
                    )
                out_dir_str = str(out_dir)
                path_strs = [str(p) for p in paths]
                sheet_str = str(sheet_path)

            if self.cover_only:
                raise ValueError("표지 대본을 준비할 수 없습니다.")
            self.completed.emit(res, out_dir_str, path_strs, sheet_str)
        except Exception as exc:
            self.failed.emit(cur_step, f"✕ 작업 중 오류가 발생했습니다: {exc}")


DEFAULT_SAMPLE_SLIDES = [
    ("경찰서에서 오라고 했다고?\n무조건 바로 가면\n안 되는 진짜 이유..", "바로 가면", ""),
    ("모르는 번호나 문자로\n경찰 출석 요구를 받으면\n당황해서 바로 가기 쉬움", "출석 요구", ""),
    ("하지만 초기 진술 한마디가\n사건 전체 방향을 바꾸므로\n신중하게 움직여야 함", "초기 진술", ""),
    ("법적으로 정당한 사유가 있으면\n출석 날짜와 시간을\n충분히 조율할 수 있음", "조율", ""),
    ("무작정 가서 불리한 말을 남기면\n나중에 뒤집기 어렵다는 점이\n가장 큰 문제로 꼽힘", "불리한 말", ""),
    ("먼저 어떤 혐의인지 확인하고\n정보공개 청구 등으로\n내용부터 파악하는 게 핵심임", "내용부터 파악", ""),
    ("오늘 핵심은 당황하지 말고\n날짜를 미룬 뒤 준비해서\n출석하라는 것임", "날짜를 미룬 뒤", ""),
]


class ContentTab(QWidget):
    job_state = Signal(str)
    submit_job = None
    _submitted = False
    carousel_generated = Signal(str)
    go_upload_requested = Signal(str)
    cookie_command_requested = Signal(dict)
    upload_command_requested = Signal(dict)
    scheduler_command_requested = Signal(dict)
    ai_settings_changed = Signal()

    def __init__(self, topic_panel: QWidget | None = None, parent=None) -> None:
        super().__init__(parent)
        self.topic_panel = topic_panel
        self.commands = load_all_commands()
        self.last_exec_result: CommandExecResult | None = None
        self._exec_worker: ContentExecWorker | None = None
        self._regen_worker: SingleSlideRegenWorker | None = None
        self._last_output_dir: str = ""
        self._selected_slide_idx: int = 0
        self._undo_slide_images: dict[int, str] = {}
        self._slide_used_urls: dict[int, list[str]] = {}
        self._slide_prompts: dict[int, str] = {}
        self._thumb_cards: list[tuple[QFrame, QLabel, QLabel, QPushButton]] = []
        self._build_ui()
        self._load_default_slides()
        self._refresh_saved_folders()
        self.update_thumbnail_preview()
        self._refresh_ai_badge()
        self.refresh_connector_settings()
        if self.commands:
            self.list_cmds.setCurrentRow(0)

    @staticmethod
    def _make_tab_guide(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            "background-color: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; "
            "padding: 8px 12px; color: #334155; font-size: 13px; font-weight: 600;"
        )
        return lbl

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.inner_tabs = QTabWidget()
        from ui.four_pack import button
        self.inner_tabs.setCornerWidget(button(self,self.pack_context))

        # ─────────────────────────────────────────────────────────────
        # 탭 1: 소재 찾기 · 원클릭 제작 (기본 화면 — 전체 높이 사용)
        # ─────────────────────────────────────────────────────────────
        discover_scroll = QScrollArea()
        discover_scroll.setWidgetResizable(True)
        discover_scroll.setFrameShape(QFrame.Shape.NoFrame)
        discover_page = QWidget()
        discover_lay = QVBoxLayout(discover_page)
        discover_lay.setContentsMargins(6, 8, 6, 8)
        discover_lay.setSpacing(10)

        discover_lay.addWidget(
            self._make_tab_guide("실시간 뉴스·추천 소재를 고르거나 검색해서 클릭 한 번으로 4:5 카드뉴스를 만듭니다.")
        )

        # 상단 제작 옵션 줄: 이미지 스타일 (실사 / 그림체 / 웹툰 / 3D / 글자 중심) + 직접 화풍 문구
        opt_bar = QFrame()
        opt_bar.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; }"
        )
        opt_lay = QHBoxLayout(opt_bar)
        opt_lay.setContentsMargins(12, 7, 12, 7)
        opt_lay.setSpacing(8)
        lbl_opt = QLabel("🎨 이미지 스타일:")
        lbl_opt.setStyleSheet("font-weight: bold; color: #0F172A; font-size: 12px; border: none;")
        self.cmb_image_style = QComboBox()
        for k, label in IMAGE_STYLE_OPTIONS:
            self.cmb_image_style.addItem(label, k)
        self.cmb_image_style.setMinimumWidth(215)
        self.cmb_image_style.setMinimumHeight(30)
        self.ed_custom_style = QLineEdit()
        self.ed_custom_style.setMinimumHeight(30)
        self.ed_custom_style.setPlaceholderText("직접 화풍 문구(선택 · 예: 지브리풍 따뜻한 수채화)")
        opt_lay.addWidget(lbl_opt)
        opt_lay.addWidget(self.cmb_image_style)
        self.chk_discover_codex = QCheckBox("Codex 이미지 생성")
        self.chk_discover_codex.setToolTip("켜면 일반 장면은 구독으로 생성 후 Codex 검수 · 끄면 사진 수집만 · 특정 인물은 출처 확인 필수")
        self.chk_discover_codex.setChecked(not ai_session.PHOTOS)
        self.chk_discover_codex.setVisible(not ai_session.PHOTOS)
        opt_lay.addWidget(self.chk_discover_codex)
        opt_lay.addWidget(self.ed_custom_style, 1)
        self.btn_resume_images=QPushButton("중단 작업 이어서")
        self.btn_resume_images.setToolTip("중단된 폴더의 carousel_meta.json을 선택해 기존 대본과 검수된 이미지를 재사용합니다.")
        self.btn_resume_images.clicked.connect(self._resume_images)
        opt_lay.addWidget(self.btn_resume_images)
        discover_lay.addWidget(opt_bar)

        # 칼카피 템플릿(4종) + 글꼴 + 글자 크기: 바꾸는 즉시 저장되어 다음 제작부터 적용
        from ui.channel_picker import ChannelPicker
        self.channels=ChannelPicker(lambda: self.topic_panel.ed_search.text() if self.topic_panel else "")
        if self.topic_panel:
            self.topic_panel.ed_search.textChanged.connect(self.channels.refresh)
            self.topic_panel.channel_picker=self.channels
            self.channels.cover_request=self.cover_request
            self.topic_panel.pack_context=self.pack_context
        discover_lay.addWidget(self.channels)
        self.kalcopy_selector = KalcopySelector()
        discover_lay.addWidget(self.kalcopy_selector)
        self.channel_status=QLabel()
        self.channel_status.setStyleSheet("color:#314298;background:#eff3ff;border-radius:6px;padding:8px;font-weight:600")
        self.channel_status.setWordWrap(True)
        self.channel_status.hide()
        discover_lay.addWidget(self.channel_status)
        self.channels.applied.connect(self.show_channel_status)
        self.channels.group.currentIndexChanged.connect(self.sync_channel_style)
        self.channels.account.currentIndexChanged.connect(self.sync_channel_style)

        if self.topic_panel is not None:
            discover_lay.addWidget(self.topic_panel)

        self.progress_card = StepProgressCard(
            steps=["소재 선택", "사진 수집 · 글 작성", "4:5 카드뉴스 제작", "완성!"],
            title="실시간 제작 진행",
            default_status="소재를 고르거나 [이 소재로 바로 만들기] 버튼을 누르면 관련 사진 수집부터 4:5 카드뉴스 완성까지 자동 진행됩니다.",
        )
        self.cover_bar=QPushButton()
        self.cover_bar.setStyleSheet("background:#eef2ff;color:#3730a3;font-weight:bold;text-align:left;padding:9px;border:1px solid #a5b4fc;border-radius:7px")
        self.cover_bar.hide()
        self.cover_bar.clicked.connect(self.channels.reopen_cover)
        self.channels.cover_state.connect(self.show_cover_state)
        discover_lay.addWidget(self.cover_bar)
        discover_lay.addWidget(self.progress_card)

        self.result_preview_card = QFrame()
        self.result_preview_card.setObjectName("ResultPreviewCard")
        self.result_preview_card.setStyleSheet(
            "QFrame#ResultPreviewCard { background-color: #F0FDF4; border: 2px solid #86EFAC; border-radius: 12px; }"
        )
        prev_lay = QVBoxLayout(self.result_preview_card)
        prev_lay.setContentsMargins(14, 10, 14, 10)
        prev_lay.setSpacing(10)

        prev_top = QHBoxLayout()
        prev_top.setSpacing(10)
        self.lbl_preview_summary = QLabel("총 0장 저장 완료")
        self.lbl_preview_summary.setWordWrap(True)
        self.lbl_preview_summary.setStyleSheet("font-size: 14px; font-weight: bold; color: #15803D; border: none;")
        self.lbl_preview_hint = QLabel("모든 장을 한눈에 보고, 마음에 안 드는 1장만 [이 장 다시 생성]으로 바로 바꿀 수 있습니다.")
        self.lbl_preview_hint.setWordWrap(True)
        self.lbl_preview_hint.setStyleSheet("font-size: 12px; color: #166534; border: none;")
        top_txt_col = QVBoxLayout()
        top_txt_col.setSpacing(4)
        top_txt_col.addWidget(self.lbl_preview_summary)
        top_txt_col.addWidget(self.lbl_preview_hint)
        qa_badge_row = QHBoxLayout()
        qa_badge_row.setSpacing(8)
        self.lbl_qa_badge = QLabel("✓ 자동 검수 통과 (바로 업로드 가능 · 96/100점)")
        self.lbl_qa_badge.setStyleSheet(
            "background-color: #DCFCE7; color: #15803D; border: 1px solid #86EFAC; "
            "border-radius: 8px; padding: 3px 10px; font-size: 12px; font-weight: bold;"
        )
        self.lbl_qa_badge.setVisible(False)
        self._qa_fix_idx = 0
        self.btn_qa_fix_slide = QPushButton("4번 장만 다시 생성")
        self.btn_qa_fix_slide.setMinimumHeight(26)
        self.btn_qa_fix_slide.setStyleSheet(
            "background-color: #F59E0B; color: #FFFFFF; border: none; "
            "border-radius: 6px; padding: 3px 10px; font-size: 11px; font-weight: bold;"
        )
        self.btn_qa_fix_slide.setVisible(False)
        self.btn_qa_fix_slide.clicked.connect(lambda: self._on_regen_single_slide(self._qa_fix_idx))
        qa_badge_row.addWidget(self.lbl_qa_badge)
        qa_badge_row.addWidget(self.btn_qa_fix_slide)
        qa_badge_row.addStretch(1)
        top_txt_col.addLayout(qa_badge_row)
        prev_top.addLayout(top_txt_col, 1)

        self.btn_preview_open_folder = QPushButton("완성 폴더 바로 열기")
        self.btn_preview_open_folder.setMinimumHeight(34)
        self.btn_preview_open_folder.setStyleSheet(
            "background-color: #FFFFFF; color: #15803D; border: 1px solid #86EFAC; "
            "border-radius: 8px; padding: 6px 12px; font-size: 12px; font-weight: bold;"
        )
        self.btn_preview_open_folder.clicked.connect(
            lambda _chk=False: open_folder_in_ui(self._last_output_dir, self)
        )

        self.btn_preview_edit = QPushButton("글·사진 직접 고치기")
        self.btn_preview_edit.setMinimumHeight(34)
        self.btn_preview_edit.clicked.connect(lambda: self.inner_tabs.setCurrentIndex(1))

        self.btn_preview_upload = QPushButton("폰 업로드하러 가기 →")
        self.btn_preview_upload.setMinimumHeight(34)
        self.btn_preview_upload.setStyleSheet(
            "background-color: #2563EB; color: #FFFFFF; border: none; border-radius: 8px; "
            "padding: 6px 14px; font-size: 13px; font-weight: bold;"
        )
        self.btn_preview_upload.clicked.connect(self._on_go_upload_clicked)

        prev_top.addWidget(self.btn_preview_open_folder)
        prev_top.addWidget(self.btn_preview_edit)
        prev_top.addWidget(self.btn_preview_upload)
        prev_lay.addLayout(prev_top)

        thumbs_scroll = QScrollArea()
        thumbs_scroll.setWidgetResizable(True)
        thumbs_scroll.setFixedHeight(218)
        thumbs_scroll.setFrameShape(QFrame.Shape.NoFrame)
        thumbs_scroll.setStyleSheet("background: transparent; border: none;")
        thumbs_wrap = QWidget()
        thumbs_wrap.setStyleSheet("background: transparent;")
        thumbs_row = QHBoxLayout(thumbs_wrap)
        thumbs_row.setContentsMargins(0, 0, 0, 4)
        thumbs_row.setSpacing(8)

        self._thumb_labels: list[QLabel] = []
        self._thumb_cards = []
        for card_idx in range(12):
            card = QFrame()
            card.setFixedWidth(122)
            card.setStyleSheet("background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 8px;")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(5, 4, 5, 5)
            c_lay.setSpacing(4)

            title_lbl = QLabel("1번 썸네일" if card_idx == 0 else f"{card_idx + 1}번 장")
            title_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title_lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #334155; border: none;")

            lbl = QLabel()
            lbl.setFixedSize(110, 138)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet("background-color: #0F172A; border: 1px solid #94A3B8; border-radius: 6px;")

            btn_one = QPushButton("이 장 다시 생성")
            btn_one.setFixedHeight(24)
            btn_one.setStyleSheet(
                "QPushButton { background-color: #EFF6FF; color: #1D4ED8; border: 1px solid #93C5FD; "
                "border-radius: 5px; font-size: 11px; font-weight: bold; padding: 2px 4px; }"
                "QPushButton:hover { background-color: #DBEAFE; }"
                "QPushButton:disabled { color: #94A3B8; background-color: #F1F5F9; }"
            )
            btn_one.clicked.connect(lambda _chk=False, idx=card_idx: self._on_regen_single_slide(idx))

            c_lay.addWidget(title_lbl)
            c_lay.addWidget(lbl)
            c_lay.addWidget(btn_one)
            card.setVisible(False)
            self._thumb_labels.append(lbl)
            self._thumb_cards.append((card, title_lbl, lbl, btn_one))
            thumbs_row.addWidget(card)
        thumbs_row.addStretch(1)
        thumbs_scroll.setWidget(thumbs_wrap)
        prev_lay.addWidget(thumbs_scroll)

        self.result_preview_card.setVisible(False)
        discover_lay.addWidget(self.result_preview_card)
        discover_lay.addStretch(1)
        discover_scroll.setWidget(discover_page)

        # ─────────────────────────────────────────────────────────────
        # 탭 3(고급): 대본 직접 입력 (전자책 명령 1~8)
        # ─────────────────────────────────────────────────────────────
        hub_scroll = QScrollArea()
        hub_scroll.setWidgetResizable(True)
        hub_scroll.setFrameShape(QFrame.Shape.NoFrame)
        hub_page = QWidget()
        hub_lay = QVBoxLayout(hub_page)
        hub_lay.setContentsMargins(6, 8, 6, 8)
        hub_lay.setSpacing(8)
        hub_lay.addWidget(
            self._make_tab_guide(
                "유튜브 링크·대본을 직접 붙여넣거나 전자책 원문 명령(1~8번)을 수동 실행할 때 쓰는 고급 메뉴입니다."
            )
        )

        ai_bar = QHBoxLayout()
        self.lbl_ai_badge = QLabel("AI 상태 확인 중...")
        self.lbl_ai_badge.setStyleSheet(
            "background-color: #EEF2FF; border: 1px solid #C7D2FE; border-radius: 8px; padding: 7px 12px; color: #3730A3; font-weight: 600;"
        )
        btn_ai_cfg = QPushButton("AI 자동 연결 설정")
        btn_ai_cfg.clicked.connect(self.on_open_ai_settings)
        ai_bar.addWidget(self.lbl_ai_badge, 1)
        ai_bar.addWidget(btn_ai_cfg)
        hub_lay.addLayout(ai_bar)

        hub_split = QSplitter(Qt.Orientation.Horizontal)

        # 왼쪽: 명령문 01~08 목록
        cmd_list_box = QGroupBox("명령문 1~8 선택 (코드 내장 · 원클릭 자동 실행)")
        cmd_list_lay = QVBoxLayout(cmd_list_box)
        self.list_cmds = QListWidget()
        for c in self.commands:
            item = QListWidgetItem(f"[{c['category']}] {c['title']}")
            item.setData(Qt.ItemDataRole.UserRole, c["id"])
            self.list_cmds.addItem(item)
        self.list_cmds.currentRowChanged.connect(self.on_hub_cmd_selected)
        cmd_list_lay.addWidget(self.list_cmds)
        hub_split.addWidget(cmd_list_box)

        # 오른쪽: 선택 명령 입력 + 자동 실행 + 결과 + 원문 접기
        exec_box = QGroupBox("선택한 명령문 자동 실행")
        exec_lay = QVBoxLayout(exec_box)

        self.lbl_cmd_title = QLabel("명령문")
        self.lbl_cmd_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #0F172A;")
        self.lbl_cmd_desc = QLabel("")
        self.lbl_cmd_desc.setWordWrap(True)
        self.lbl_cmd_desc.setStyleSheet("color: #475569;")
        exec_lay.addWidget(self.lbl_cmd_title)
        exec_lay.addWidget(self.lbl_cmd_desc)

        in_form = QFormLayout()
        self.ed_hub_account = QLineEdit()
        self.ed_hub_account.setPlaceholderText("선택 사항 · 비우면 카드 이름표 숨김")
        self.ed_hub_baseline = QLineEdit("생활 법률·실전 대처")
        self.lbl_hub_baseline = QLabel("기준 계정 주제:")
        self.chk_hub_test_cookie = QCheckBox("2분 시험 모드로 실행 (명령 01 첫 실행 권장)")
        self.chk_hub_test_cookie.setChecked(True)
        self.lbl_hub_input = QLabel("입력 내용:")
        self.txt_hub_input = QTextEdit()
        self.txt_hub_input.setMaximumHeight(92)

        in_form.addRow("인스타 계정 이름:", self.ed_hub_account)
        in_form.addRow(self.lbl_hub_baseline, self.ed_hub_baseline)
        in_form.addRow("", self.chk_hub_test_cookie)
        in_form.addRow(self.lbl_hub_input, self.txt_hub_input)
        exec_lay.addLayout(in_form)

        act_btns = QHBoxLayout()
        self.btn_exec_cmd = QPushButton("자동 실행 (대본만)")
        self.btn_exec_cmd.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 8px 14px;"
        )
        self.btn_exec_cmd.clicked.connect(lambda: self.on_execute_hub_command(auto_render=False))

        self.btn_exec_and_render = QPushButton("원클릭: 자동 실행 + 4:5 이미지 바로 만들기")
        self.btn_exec_and_render.setStyleSheet(
            "background-color: #16A34A; color: white; font-weight: bold; padding: 8px 16px;"
        )
        self.btn_exec_and_render.clicked.connect(lambda: self.on_execute_hub_command(auto_render=True))

        self.btn_go_editor = QPushButton("글·사진 직접 고치기 →")
        self.btn_go_editor.clicked.connect(lambda: self.inner_tabs.setCurrentIndex(1))

        act_btns.addWidget(self.btn_exec_cmd)
        act_btns.addWidget(self.btn_exec_and_render)
        act_btns.addStretch()
        act_btns.addWidget(self.btn_go_editor)
        exec_lay.addLayout(act_btns)

        lbl_btn_guide = QLabel(
            "※ 초록색 [원클릭] 버튼 하나만 누르면 대본 작성부터 4:5 이미지 완성까지 한 번에 끝납니다. (1·2·3번을 따로 누를 필요 없음)"
        )
        lbl_btn_guide.setWordWrap(True)
        lbl_btn_guide.setStyleSheet("color: #475569; font-size: 11px;")
        exec_lay.addWidget(lbl_btn_guide)

        self.txt_exec_result = QTextEdit()
        self.txt_exec_result.setReadOnly(True)
        self.txt_exec_result.setMinimumHeight(160)
        self.txt_exec_result.setPlaceholderText(
            "여기에 명령문 자동 실행 결과(슬라이드 요약·검사기 판정·연결 탭 실행 결과)가 표시됩니다."
        )
        exec_lay.addWidget(self.txt_exec_result, 1)

        raw_bar = QHBoxLayout()
        self.chk_show_raw = QCheckBox("명령문 원문 보기 (참고용)")
        self.chk_show_raw.toggled.connect(self._on_toggle_raw)
        btn_copy_cmd = QPushButton("원문 복사")
        btn_copy_cmd.clicked.connect(self.on_copy_command)
        raw_bar.addWidget(self.chk_show_raw)
        raw_bar.addStretch()
        raw_bar.addWidget(btn_copy_cmd)
        exec_lay.addLayout(raw_bar)

        self.txt_cmd_raw = QTextEdit()
        self.txt_cmd_raw.setReadOnly(True)
        self.txt_cmd_raw.setMaximumHeight(130)
        self.txt_cmd_raw.setVisible(False)
        exec_lay.addWidget(self.txt_cmd_raw)

        hub_split.addWidget(exec_box)
        hub_split.setSizes([310, 680])
        hub_lay.addWidget(hub_split, 1)
        hub_scroll.setWidget(hub_page)

        # ─────────────────────────────────────────────────────────────
        # 탭 2: 글 · 사진 직접 고치기 (구 4:5 캐러셀 편집·생성기)
        # ─────────────────────────────────────────────────────────────
        maker_scroll = QScrollArea()
        maker_scroll.setWidgetResizable(True)
        maker_scroll.setFrameShape(QFrame.Shape.NoFrame)
        maker_page = QWidget()
        maker_outer = QVBoxLayout(maker_page)
        maker_outer.setContentsMargins(6, 8, 6, 8)
        maker_outer.setSpacing(8)
        maker_outer.addWidget(
            self._make_tab_guide("방금 만든 카드뉴스의 글자·배경 사진을 직접 고쳐서 다시 저장하는 화면입니다.")
        )

        load_row = QHBoxLayout()
        load_row.setSpacing(8)
        load_row.addWidget(QLabel("📁 이전 완성 폴더 불러오기:"))
        self.cmb_saved_folders = QComboBox()
        self.cmb_saved_folders.setMinimumWidth(280)
        btn_load_folder = QPushButton("폴더 불러오기")
        btn_load_folder.setStyleSheet("padding: 5px 12px; font-weight: bold;")
        btn_load_folder.clicked.connect(self._on_load_saved_folder)
        btn_browse_folder = QPushButton("다른 폴더 찾기...")
        btn_browse_folder.clicked.connect(self._on_browse_saved_folder)
        load_row.addWidget(self.cmb_saved_folders, 1)
        load_row.addWidget(btn_load_folder)
        load_row.addWidget(btn_browse_folder)
        maker_outer.addLayout(load_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        left = QWidget()
        left_lay = QVBoxLayout(left)

        meta_box = QGroupBox("1. 콘텐츠 방식 · 기본 정보 (책 4·5·6장 · 최소 7장 이상 · 비율 4:5)")
        form = QFormLayout(meta_box)

        self.cmb_mode = QComboBox()
        self.cmb_mode.addItems(
            [
                "유튜브 재가공 (대본형 추천)",
                "정보성(꿀팁) — 핀셋 카테고리",
                "이슈성 — 같은 이슈 안 다른 이야기",
                "초반 릴스 단계 (팔로워 500~1,000명 목표)",
            ]
        )
        self.ed_account = QLineEdit()
        self.ed_account.setPlaceholderText("선택 사항 · 비우면 카드 이름표 숨김")
        self.ed_account.textChanged.connect(self.update_thumbnail_preview)
        self.ed_topic = QLineEdit("경찰 조사 출석 요구 대처법")
        self.ed_link = QLineEdit()
        self.ed_link.setPlaceholderText("참고 유튜브/기사 링크 (소재 중복 방지 기록용)")

        topic_row = QHBoxLayout()
        topic_row.addWidget(self.ed_topic, 1)
        btn_dup = QPushButton("중복 소재 확인")
        btn_dup.clicked.connect(self.on_check_duplicate)
        topic_row.addWidget(btn_dup)

        style_row = QHBoxLayout()
        self.ed_accent = QLineEdit("#22C55E")
        self.ed_accent.setMaximumWidth(95)
        self.ed_accent.textChanged.connect(self.update_thumbnail_preview)
        self.cmb_fmt = QComboBox()
        self.cmb_fmt.addItems(["JPG", "PNG"])
        self.chk_record_used = QCheckBox("생성 시 사용한_소재.md에 자동 기록")
        self.chk_record_used.setChecked(True)
        self.chk_ai_bg_images = QCheckBox("AI 배경 이미지 함께 생성")
        self.chk_ai_bg_images.setToolTip(
            "7탭 [이미지 생성기 연결]에서 GPT·Gemini·로컬 이미지 서버가 연결된 경우 배경을 자동 생성합니다."
        )
        style_row.addWidget(QLabel("강조색:"))
        style_row.addWidget(self.ed_accent)
        style_row.addWidget(QLabel("형식:"))
        style_row.addWidget(self.cmb_fmt)

        self.cmb_editor_image_style = QComboBox()
        for k, label in IMAGE_STYLE_OPTIONS:
            self.cmb_editor_image_style.addItem(label, k)
        self.cmb_editor_image_style.currentIndexChanged.connect(self._on_editor_style_changed)
        self.cmb_image_style.currentIndexChanged.connect(self._on_discover_style_changed)
        form.addRow("이미지 스타일:", self.cmb_editor_image_style)
        style_row.addWidget(self.chk_record_used)
        style_row.addWidget(self.chk_ai_bg_images)

        form.addRow("콘텐츠 방식:", self.cmb_mode)
        form.addRow("계정 이름표:", self.ed_account)
        form.addRow("주 소재(제목):", topic_row)
        form.addRow("원본 링크:", self.ed_link)
        form.addRow("디자인 설정:", style_row)
        left_lay.addWidget(meta_box)

        slide_box = QGroupBox("2. 슬라이드 구성 (1번 장 = 썸네일 · 기본 7장 이상)")
        slide_lay = QVBoxLayout(slide_box)

        self.tbl_slides = QTableWidget(0, 4)
        self.tbl_slides.setMinimumHeight(250)
        self.tbl_slides.verticalHeader().setDefaultSectionSize(38)
        self.tbl_slides.setHorizontalHeaderLabels(["장", "글 내용 (1번 장은 3줄 이내)", "강조 낱말", "배경 사진 경로"])
        self.tbl_slides.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_slides.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tbl_slides.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_slides.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_slides.cellChanged.connect(self._on_slide_edited)
        self.tbl_slides.currentCellChanged.connect(self._on_slide_selected)
        slide_lay.addWidget(self.tbl_slides)

        s_btns = QHBoxLayout()
        btn_add = QPushButton("+ 장 추가")
        btn_add.clicked.connect(self.on_add_slide)
        btn_del = QPushButton("- 마지막 장 삭제")
        btn_del.clicked.connect(self.on_remove_slide)
        btn_img = QPushButton("선택 장 사진 고르기")
        btn_img.clicked.connect(self.on_pick_image)
        btn_check = QPushButton("명령 02 검사기 실행")
        btn_check.clicked.connect(self.on_run_checker)
        btn_gen = QPushButton("4:5 캐러셀 전체 생성")
        btn_gen.setStyleSheet("background-color: #16A34A; color: white; font-weight: bold; padding: 6px 14px;")
        btn_gen.clicked.connect(self.on_generate)
        self.btn_editor_open_folder = QPushButton("완성 폴더 바로 열기")
        self.btn_editor_open_folder.setStyleSheet("padding: 6px 12px; font-weight: bold;")
        self.btn_editor_open_folder.clicked.connect(
            lambda _chk=False: open_folder_in_ui(self._last_output_dir, self)
        )
        s_btns.addWidget(btn_add)
        s_btns.addWidget(btn_del)
        s_btns.addWidget(btn_img)
        s_btns.addStretch()
        s_btns.addWidget(btn_check)
        slide_lay.addLayout(s_btns)

        gen_row = QHBoxLayout()
        gen_row.addStretch()
        gen_row.addWidget(btn_gen)
        gen_row.addWidget(self.btn_editor_open_folder)
        slide_lay.addLayout(gen_row)
        left_lay.addWidget(slide_box, 1)

        # 오른쪽: 선택한 장 실시간 미리보기 + 한 장만 이미지 다시 생성
        self.grp_preview_right = QGroupBox("3. 선택한 장 미리보기 · 이미지 한 장만 다시 생성")
        right = self.grp_preview_right
        right_lay = QVBoxLayout(right)
        self.lbl_preview = QLabel("미리보기")
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_preview.setMinimumSize(220, 275)
        self.lbl_preview.setStyleSheet("background-color: #0B0D12; border: 1px solid #334155; border-radius: 8px;")
        right_lay.addWidget(self.lbl_preview, 1)

        self.regen_box = QGroupBox("선택한 1번 장 이미지 다시 생성")
        regen_lay = QVBoxLayout(self.regen_box)
        regen_lay.setSpacing(6)
        self.ed_regen_query = QLineEdit()
        self.ed_regen_query.setPlaceholderText("사진 검색어 또는 인물: 이름 | 소속·행사 (예: 인물: 홍길동 | 서울연구소)")
        regen_lay.addWidget(QLabel("장면 설명 / 검색어 (원하는 장면으로 바꿔서 다시 뽑기 가능):"))
        regen_lay.addWidget(self.ed_regen_query)

        regen_btns = QHBoxLayout()
        regen_btns.setSpacing(6)
        self.btn_regen_selected = QPushButton("선택한 이 장만 이미지 다시 생성")
        self.btn_regen_selected.setMinimumHeight(34)
        self.btn_regen_selected.setStyleSheet(
            "QPushButton { background-color: #2563EB; color: #FFFFFF; border: none; border-radius: 7px; font-weight: bold; padding: 6px 10px; }"
            "QPushButton:hover { background-color: #1D4ED8; }"
            "QPushButton:disabled { background-color: #94A3B8; }"
        )
        self.btn_regen_selected.clicked.connect(lambda _chk=False: self._on_regen_single_slide(self._selected_slide_idx, self.ed_regen_query.text()))

        self.btn_undo_slide_img = QPushButton("방금 전 이미지로 되돌리기")
        self.btn_undo_slide_img.setMinimumHeight(34)
        self.btn_undo_slide_img.setEnabled(False)
        self.btn_undo_slide_img.clicked.connect(self._on_undo_slide_image)

        regen_btns.addWidget(self.btn_regen_selected, 1)
        regen_btns.addWidget(self.btn_undo_slide_img)
        regen_lay.addLayout(regen_btns)
        right_lay.addWidget(self.regen_box)

        chk_group = QGroupBox("썸네일 2대 원칙 (책 6장)")
        chk_lay = QVBoxLayout(chk_group)
        self.chk_t1 = QCheckBox("핵심 하나를 숨겼는가? (어디·왜·누가)")
        self.chk_t2 = QCheckBox("꾸미기보다 가독성 위주인가?")
        self.chk_t3 = QCheckBox("소재 1순위 · 썸네일 2순위 원칙 준수?")
        chk_lay.addWidget(self.chk_t1)
        chk_lay.addWidget(self.chk_t2)
        chk_lay.addWidget(self.chk_t3)
        right_lay.addWidget(chk_group)

        self.lbl_gen_result = QLabel("아직 생성된 폴더가 없습니다.")
        self.lbl_gen_result.setWordWrap(True)
        right_lay.addWidget(self.lbl_gen_result)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([590, 350])
        maker_outer.addWidget(splitter, 1)
        maker_scroll.setWidget(maker_page)

        self.inner_tabs.addTab(discover_scroll, "소재 찾기 · 원클릭 제작")
        self.inner_tabs.addTab(maker_scroll, "글 · 사진 직접 고치기")
        self.inner_tabs.addTab(hub_scroll, "고급: 대본 직접 입력 (전자책 명령 1~8)")
        self.simple=None
        if self.topic_panel:
            from ui.simple_studio import SimpleStudio
            self.simple=SimpleStudio(self)
            root.addWidget(self.simple,1)
            back=QPushButton("← 만들기 화면으로 돌아가기")
            back.hide()
            root.addWidget(back)
            self.inner_tabs.hide()
            def change_view(advanced):
                self.simple.setVisible(not advanced)
                back.setVisible(advanced)
                self.inner_tabs.setVisible(advanced)
                if advanced:
                    # 만들기는 새 화면(①~④) 하나로만 한다. 옛 '원클릭 제작'·'대본 직접 입력'은 숨기고 고치기만 보여 준다.
                    self.inner_tabs.setCurrentIndex(1)
                    self.inner_tabs.setTabVisible(0,False)
                    self.inner_tabs.setTabVisible(2,False)
            self.advanced=change_view
            self.simple.more.clicked.connect(lambda:change_view(True))
            back.clicked.connect(lambda:change_view(False))
        root.addWidget(self.inner_tabs, 1)

    def _refresh_ai_badge(self) -> None:
        prov, api_key, model, desc = detect_ai_connection()
        if api_key:
            self.lbl_ai_badge.setText(f"AI 자동 연결됨: {desc} · 모델: {model}")
        else:
            self.lbl_ai_badge.setText(f"AI 연결 상태: {desc} (연결·설정에서 구독 로그인을 확인하세요)")

    def _on_discover_style_changed(self, idx: int) -> None:
        if 0 <= idx < self.cmb_editor_image_style.count() and self.cmb_editor_image_style.currentIndex() != idx:
            self.cmb_editor_image_style.blockSignals(True)
            self.cmb_editor_image_style.setCurrentIndex(idx)
            self.cmb_editor_image_style.blockSignals(False)
            self.update_thumbnail_preview()

    def _on_editor_style_changed(self, idx: int) -> None:
        if 0 <= idx < self.cmb_image_style.count() and self.cmb_image_style.currentIndex() != idx:
            self.cmb_image_style.blockSignals(True)
            self.cmb_image_style.setCurrentIndex(idx)
            self.cmb_image_style.blockSignals(False)
        self.update_thumbnail_preview()

    def refresh_connector_settings(self) -> None:
        cfg = load_connectors_config()
        img_cfg = cfg.get("image_gen", {})
        has_img=not ai_session.PHOTOS
        self.chk_ai_bg_images.setVisible(has_img)
        self.chk_ai_bg_images.setChecked(has_img)
        style_key = normalize_image_style(str(img_cfg.get("image_style") or "photo"))
        for cmb in (self.cmb_image_style, self.cmb_editor_image_style):
            cmb.blockSignals(True)
            for i in range(cmb.count()):
                if cmb.itemData(i) == style_key:
                    cmb.setCurrentIndex(i)
                    break
            cmb.blockSignals(False)
        self.ed_custom_style.setText(str(img_cfg.get("custom_style_prompt") or "").strip())

    def refresh_ai_status(self) -> None:
        self._refresh_ai_badge()
        self.refresh_connector_settings()

    def on_open_ai_settings(self) -> None:
        self.window().navigate_to("settings")

    def _selected_cmd(self) -> dict[str, str] | None:
        row = self.list_cmds.currentRow()
        if 0 <= row < len(self.commands):
            return self.commands[row]
        return None

    def on_hub_cmd_selected(self, row: int) -> None:
        if not (0 <= row < len(self.commands)):
            return
        cmd = self.commands[row]
        self.lbl_cmd_title.setText(f"[{cmd['category']}] {cmd['title']}")
        self.lbl_cmd_desc.setText(f"{cmd['short_desc']}  ({cmd['source']})")
        self.lbl_hub_input.setText(cmd["input_label"] + ":")
        self.txt_hub_input.setPlaceholderText(cmd["input_hint"])
        self.txt_cmd_raw.setPlainText(cmd["content"])

        cid = cmd["id"]
        is_carousel = cid in {"02", "03", "04", "05", "07"}
        self.btn_exec_and_render.setVisible(is_carousel)
        self.btn_go_editor.setVisible(is_carousel)
        self.lbl_hub_baseline.setVisible(cid == "03")
        self.ed_hub_baseline.setVisible(cid == "03")
        self.chk_hub_test_cookie.setVisible(cid == "01")
        if cid == "08" and not self.txt_hub_input.toPlainText().strip():
            self.txt_hub_input.setPlainText("07:00")

    def _on_toggle_raw(self, checked: bool) -> None:
        self.txt_cmd_raw.setVisible(checked)

    def apply_slides_to_editor(self, res: CommandExecResult) -> None:
        """명령문 실행 결과를 4:5 캐러셀 편집기 테이블에 자동으로 채웁니다."""
        if res.mode_label:
            idx = self.cmb_mode.findText(res.mode_label)
            if idx >= 0:
                self.cmb_mode.setCurrentIndex(idx)
        acc = self.ed_hub_account.text().strip()
        self.ed_account.setText(acc)
        if res.topic_title:
            self.ed_topic.setText(res.topic_title)
        self.ed_link.setText(res.source_link)

        self.tbl_slides.blockSignals(True)
        self.tbl_slides.setRowCount(0)
        self._slide_prompts.clear()
        self._undo_slide_images.clear()
        self._slide_used_urls.clear()
        for idx, s in enumerate(res.slides, start=1):
            r = self.tbl_slides.rowCount()
            self.tbl_slides.insertRow(r)
            num_item = QTableWidgetItem("1(썸네일)" if idx == 1 else str(idx))
            num_item.setFlags(num_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_slides.setItem(r, 0, num_item)
            self.tbl_slides.setItem(r, 1, QTableWidgetItem(s.title_or_body))
            self.tbl_slides.setItem(r, 2, QTableWidgetItem(s.keyword))
            self.tbl_slides.setItem(r, 3, QTableWidgetItem(s.image_path))
            if s.image_prompt:
                self._slide_prompts[r] = s.image_prompt
        self.tbl_slides.blockSignals(False)
        self._selected_slide_idx = 0
        if self.tbl_slides.rowCount() > 0:
            self.tbl_slides.setCurrentCell(0, 1)
        self._sync_regen_panel_for_row(0)
        self.update_thumbnail_preview(0)

    def is_busy(self) -> bool:
        return self._submitted or any(w is not None and w.isRunning() for w in (self._exec_worker,self._regen_worker))

    def occupied(self):
        return bool(self.simple and self.simple.jobs) or self.is_busy() or bool(getattr(self,"_batch_total",0)) or getattr(self.channels,"cover_job",None) is not None

    def show_cover_state(self,title,state,action):
        self.cover_bar.setText(f"스타일 추천  ·  {state}   |   {title[:34].replace('&','&&')}   ›  {action}")
        self.cover_bar.setToolTip(title)
        self.cover_bar.show()
        if not self._submitted and not self.is_busy() and not getattr(self,"_batch_total",0):
            self.job_title=title
            self.job_state.emit(state)
            self.progress_card.hide()

    def sync_channel_style(self,*_):
        key=self.channels.key()
        self.kalcopy_selector.setVisible(not key)
        self.channel_status.setVisible(bool(key))
        self.channels.last_title=""
        if key=="auto":
            self.channel_status.setText("소재별 자동 추천 · 다음 제작부터 소재에 맞는 채널 디자인을 사용합니다.")
        elif key:self.show_channel_status(key,"")

    def show_channel_status(self,key,title):
        from core.channel_style import profile
        spec=profile(key)
        self.channels.last_title=title
        self.channel_status.setTextFormat(Qt.TextFormat.PlainText)
        self.channel_status.setText(f"✓ {spec['name']} · {spec['label']} · {spec['layout']} 적용됨  /  이 탭에서 새로 만드는 카드에 적용됩니다. 기존 완성본은 유지됩니다.")
        self.channel_status.show()
        if title and self.topic_panel:
            self.topic_panel.lbl_status.setText(f"✓ {spec['label']} 스타일 적용 · {spec['name']} · 다음 제작부터 사용")
            if hasattr(self.window(),"statusBar"):self.window().statusBar().showMessage(self.channel_status.text(),8000)

    def pack_context(self,item=None):
        from ui.four_pack import source
        panel=self.topic_panel
        if item is None and self.simple and not self.simple.isHidden():return self.simple.context()
        if item is not None:text=source(item)
        elif self.inner_tabs.currentIndex()==2:text=self.txt_hub_input.toPlainText()
        elif self.inner_tabs.currentIndex()==1:
            text="\n".join([self.ed_topic.text(),self.ed_link.text()]+[s.title_or_body for s in self._collect_slides()])
        elif panel:
            selected=panel.selected_items()
            text=source(selected[0]) if len(selected)==1 else panel.ed_search.text()
        else:text=""
        return text,self.channels.key() or "auto",str(self.cmb_image_style.currentData() or "")+" "+self.ed_custom_style.text()

    def selected_design(self):
        template,font,scale=self.kalcopy_selector.current_values()
        return dict(kalcopy_template=template,font_path=font,font_scale=scale)

    def _set_exec_buttons_enabled(self, enabled: bool) -> None:
        self.btn_exec_cmd.setEnabled(enabled)
        self.btn_exec_and_render.setEnabled(enabled)

    def _show_result_preview(self, out_dir_str: str, path_strs: list[str]) -> None:
        self._last_output_dir = out_dir_str
        folder_name = Path(out_dir_str).name if out_dir_str else ""
        self.lbl_preview_summary.setText(f"총 {len(path_strs)}장 저장 완료 ({folder_name})")
        for idx, (card, title_lbl, lbl, btn_one) in enumerate(self._thumb_cards):
            if idx < len(path_strs) and Path(path_strs[idx]).exists():
                pm = QPixmap(path_strs[idx]).scaled(
                    110, 138, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
                lbl.setPixmap(pm)
                title_lbl.setText("1번 썸네일" if idx == 0 else f"{idx + 1}번 장")
                btn_one.setEnabled(True)
                card.setVisible(True)
            else:
                lbl.clear()
                card.setVisible(False)
        self._refresh_qa_badge(out_dir_str)
        self.result_preview_card.setVisible(True)
        self._refresh_saved_folders()

    def _refresh_qa_badge(self, out_dir_str: str) -> None:
        if not out_dir_str:
            self.lbl_qa_badge.setVisible(False)
            self.btn_qa_fix_slide.setVisible(False)
            return
        from core.auto_qa_gate import load_qa_report

        report = load_qa_report(Path(out_dir_str))
        if report is None:
            self.lbl_qa_badge.setVisible(False)
            self.btn_qa_fix_slide.setVisible(False)
            return
        self.lbl_qa_badge.setText(report.badge_text)
        self.lbl_qa_badge.setVisible(True)
        if report.passed:
            self.lbl_qa_badge.setStyleSheet(
                "background-color: #DCFCE7; color: #15803D; border: 1px solid #86EFAC; "
                "border-radius: 8px; padding: 3px 10px; font-size: 12px; font-weight: bold;"
            )
            self.btn_qa_fix_slide.setVisible(False)
        else:
            self.lbl_qa_badge.setStyleSheet(
                "background-color: #FEF3C7; color: #B45309; border: 1px solid #FCD34D; "
                "border-radius: 8px; padding: 3px 10px; font-size: 12px; font-weight: bold;"
            )
            if report.failed_image_slides:
                bad_idx = report.failed_image_slides[0]
                self._qa_fix_idx = bad_idx
                self.btn_qa_fix_slide.setText(f"{bad_idx + 1}번 장만 다시 생성")
                self.btn_qa_fix_slide.setVisible(True)
            else:
                self.btn_qa_fix_slide.setVisible(False)

    def _on_go_upload_clicked(self) -> None:
        if self._last_output_dir:
            self.go_upload_requested.emit(self._last_output_dir)

    def _resume_images(self):
        if self.occupied():
            QMessageBox.information(self,"작업 진행 중","새 작업 탭에서 이어서 제작해 주세요.")
            return
        filename,_=QFileDialog.getOpenFileName(self,"중단된 작업의 carousel_meta.json 선택",str(app_paths.OUTPUT_DIR),"작업 파일 (carousel_meta.json)")
        if not filename:return
        try:
            from core.carousel_maker import resume_config
            path=Path(filename).resolve()
            if path.name!="carousel_meta.json" or not path.is_relative_to(app_paths.OUTPUT_DIR.resolve()):
                raise ValueError("결과물 폴더 안의 carousel_meta.json을 선택하세요.")
            cfg=resume_config(path.parent)
        except Exception as exc:
            QMessageBox.warning(self,"이어서 제작",str(exc))
            return
        self.on_execute_hub_command(True,cfg)

    def on_execute_hub_command(self, auto_render: bool = False, resume_cfg=None) -> None:
        if self.is_busy():
            return
        cmd = self._selected_cmd()
        if not cmd:
            return
        cid = cmd["id"]
        user_input = self.txt_hub_input.toPlainText().strip()
        account = self.ed_hub_account.text().strip()
        extra = {
            "baseline_topic": self.ed_hub_baseline.text().strip(),
            "test_mode": self.chk_hub_test_cookie.isChecked(),
            "search_query": getattr(self, "_pending_search_query", ""),
        }
        self._pending_search_query = ""

        self.cover_bar.hide()
        self.progress_card.show()
        self.result_preview_card.setVisible(False)
        self.progress_card.set_step(0, 10, "✓ 1단계: 소재 선택 완료 → 2단계 준비 중...")
        self._set_exec_buttons_enabled(False)
        self.txt_exec_result.setPlainText("작업을 시작했습니다. 위 진행 바에서 실시간 단계를 확인해 주세요...")

        extra["channel_key"]=resume_cfg.channel_key if resume_cfg else self.channels.resolved((user_input.splitlines() or [""])[0])
        worker = ContentExecWorker(
            cid=cid,
            user_input=user_input,
            account_name=account,
            extra=extra,
            auto_render=auto_render,
            accent_hex=self.ed_accent.text().strip() or "#22C55E",
            output_format=self.cmb_fmt.currentText(),
            use_ai_images=self.chk_discover_codex.isChecked(),
            record_used=self.chk_record_used.isChecked(),
            image_style=str(self.cmb_image_style.currentData() or "photo"),
            custom_style_prompt=self.ed_custom_style.text().strip(),
            parent=self,
        )
        worker.design=self.selected_design()
        worker.design["channel_key"]=extra["channel_key"]
        if not resume_cfg and auto_render:
            worker.prepared=self.channels.match_cover(worker.signature(),extra["channel_key"])
        self._exec_worker=worker
        self._exec_worker.resume_cfg=resume_cfg
        self.job_title = resume_cfg.topic_title if resume_cfg else (user_input.strip().splitlines() or [cid])[0]
        self._exec_worker.step_changed.connect(self._on_exec_step_changed)
        self._exec_worker.completed.connect(self._on_exec_completed)
        self._exec_worker.failed.connect(self._on_exec_failed)
        self._exec_worker.completed.connect(lambda *_a: self._schedule_next_batch_item(True))
        self._exec_worker.failed.connect(lambda *_a: self._schedule_next_batch_item(False))
        if self.submit_job:
            self.submit_job(self,self._exec_worker)
        else:
            self._exec_worker.start()

    # --- 추천 소재 여러 개 일괄 제작 (순차 자동 실행) ---
    def run_batch_from_recommendations(self, payloads: list[dict]) -> None:
        """체크한 추천 소재 N개를 한 번에 대기열에 넣고 하나씩 순차로 자동 제작합니다."""
        items = [dict(p) for p in payloads if str(p.get("title") or "").strip()]
        if not items:
            return
        if self.is_busy() or getattr(self, "_batch_queue", None):
            QMessageBox.information(self, "제작 중", "이미 제작 중인 작업이 있습니다. 끝난 뒤 다시 시도해 주세요.")
            return
        self._batch_total = len(items)
        self._batch_done = 0
        self._batch_failed = 0
        self._batch_queue = items
        self._start_next_batch_item()

    def _start_next_batch_item(self) -> None:
        queue = getattr(self, "_batch_queue", None)
        if not queue:
            return
        if self.is_busy():
            QTimer.singleShot(700, self._start_next_batch_item)
            return
        payload = queue.pop(0)
        pos = self._batch_total - len(queue)
        self.lbl_gen_result.setText(f"일괄 제작 {pos}/{self._batch_total}: {payload.get('title', '')}")
        self.run_from_recommendation(payload, auto_render=True, in_batch=True)

    def _schedule_next_batch_item(self, ok: bool) -> None:
        if not getattr(self, "_batch_total", 0):
            return
        if ok:
            self._batch_done += 1
        else:
            self._batch_failed += 1
        if self._batch_queue:
            QTimer.singleShot(900, self._start_next_batch_item)
            return
        total, done, failed = self._batch_total, self._batch_done, self._batch_failed
        self._batch_total = 0
        self.lbl_gen_result.setText(f"일괄 제작 끝: 성공 {done}건 / 실패 {failed}건 (총 {total}건) — 결과물 폴더에서 확인하세요.")

    def _on_exec_step_changed(self, step_idx: int, percent: int, status_text: str) -> None:
        self.job_state.emit(f"{percent}%")
        self.progress_card.set_step(step_idx, percent, status_text)

    def _on_exec_failed(self, step_idx: int, err_msg: str) -> None:
        self.job_state.emit("오류")
        self._set_exec_buttons_enabled(True)
        summary=err_msg.splitlines()[0]
        self.progress_card.set_error(step_idx,summary[:118]+("…  상세 사유는 고급 탭에서 확인" if len(summary)>118 else ""))
        self.progress_card.setToolTip(err_msg)
        self.txt_exec_result.setPlainText(err_msg)

    def _on_exec_completed(self, res: CommandExecResult, out_dir_str: str, path_strs: list[str], _sheet_str: str) -> None:
        self.job_state.emit("완료")
        self._set_exec_buttons_enabled(True)
        self.last_exec_result = res

        lines = [
            f"[실행 결과] {res.summary}",
            f"[동작 방식] {res.ai_note or ('AI 자동 생성' if res.used_ai else '내장 자동 엔진')}",
        ]
        for ln in res.extra_lines:
            lines.append(f"• {ln}")

        if res.action_type == "carousel" and res.slides:
            self.apply_slides_to_editor(res)
            chk_txt = "통과" if res.checker_ok else f"수정 필요({len(res.checker_issues)}건)"
            lines.append(f"[검사기 판정] {chk_txt} · 총 {len(res.slides)}장 슬라이드 자동 채우기 완료")
            if res.caption:
                lines.append(f"[추천 설명글] {res.caption}")
            if res.hashtags:
                lines.append(f"[추천 해시태그] {res.hashtags}")
            lines.append("--- 생성된 슬라이드 미리보기 ---")
            for idx, s in enumerate(res.slides, start=1):
                one_line = s.title_or_body.replace("\n", " / ")
                lines.append(f"{idx}장 [{s.keyword}]: {one_line}")

            if out_dir_str and path_strs:
                saved, used_urls = load_carousel_meta(Path(out_dir_str))
                if saved:self._editor_channel=(saved.topic_title,saved.channel_key)
                if saved and saved.channel_key:
                    from core.channel_style import REFS
                    lines.append("채널 스타일 · "+REFS[saved.channel_key]["name"])
                self._slide_used_urls = dict(used_urls)
                lines.append(f"[4:5 이미지 자동 생성 완료] {len(path_strs)}장 + 전체 시트 -> {out_dir_str}")
                self.lbl_gen_result.setText(f"생성 완료 ({len(path_strs)}장 + 전체 시트):\n{out_dir_str}")
                self.carousel_generated.emit(out_dir_str)
                self._show_result_preview(out_dir_str, path_strs)
                self.progress_card.set_completed("✓ 완성! 4:5 이미지 제작이 끝났습니다. 아래 버튼으로 바로 업로드하세요!")
            else:
                self.progress_card.set_step(
                    2,
                    55,
                    "✓ 2단계 글·대본 완료! [원클릭] 또는 [4:5 캐러셀 전체 생성]을 누르면 이미지가 만들어집니다.",
                    active_label="4:5 이미지 생성 대기",
                )
        else:
            self.progress_card.set_completed(f"✓ 완료! {res.summary}")

        self.txt_exec_result.setPlainText("\n".join(lines))

        if res.action_type == "run_cookie":
            self.cookie_command_requested.emit(res.action_payload)
        elif res.action_type == "run_upload":
            self.upload_command_requested.emit(res.action_payload)
        elif res.action_type == "sync_scheduler":
            self.scheduler_command_requested.emit(res.action_payload)

    def _load_default_slides(self) -> None:
        self.tbl_slides.blockSignals(True)
        self.tbl_slides.setRowCount(0)
        for idx, (text, kw, img) in enumerate(DEFAULT_SAMPLE_SLIDES, start=1):
            r = self.tbl_slides.rowCount()
            self.tbl_slides.insertRow(r)
            num_item = QTableWidgetItem("1(썸네일)" if idx == 1 else str(idx))
            num_item.setFlags(num_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_slides.setItem(r, 0, num_item)
            self.tbl_slides.setItem(r, 1, QTableWidgetItem(text))
            self.tbl_slides.setItem(r, 2, QTableWidgetItem(kw))
            self.tbl_slides.setItem(r, 3, QTableWidgetItem(img))
        self.tbl_slides.blockSignals(False)

    def _collect_slides(self) -> list[SlideSpec]:
        slides: list[SlideSpec] = []
        for r in range(self.tbl_slides.rowCount()):
            txt = (self.tbl_slides.item(r, 1).text() if self.tbl_slides.item(r, 1) else "").strip()
            kw = (self.tbl_slides.item(r, 2).text() if self.tbl_slides.item(r, 2) else "").strip()
            img = (self.tbl_slides.item(r, 3).text() if self.tbl_slides.item(r, 3) else "").strip()
            slides.append(SlideSpec(title_or_body=txt, keyword=kw, image_path=img, image_prompt=self._slide_prompts.get(r, "")))
        return slides

    def _build_config(self) -> CarouselConfig:
        topic=self.ed_topic.text().strip()
        saved_topic,saved_key=getattr(self,"_editor_channel",("",""))
        key=saved_key if topic==saved_topic and saved_key and self.channels.key()=="auto" else self.channels.resolved(topic)
        return CarouselConfig(
            account_name=self.ed_account.text().strip(),
            topic_title=self.ed_topic.text().strip() or "캐러셀",
            mode=self.cmb_mode.currentText(),
            source_link=self.ed_link.text().strip(),
            accent_hex=self.ed_accent.text().strip() or "#22C55E",
            output_format=self.cmb_fmt.currentText(),
            use_ai_images=self.chk_ai_bg_images.isChecked(),
            image_style=str(self.cmb_editor_image_style.currentData() or "photo"),
            custom_style_prompt=self.ed_custom_style.text().strip(),
            channel_key=key,
            slides=self._collect_slides(),
            **self.selected_design(),
        )

    def _on_slide_edited(self, row: int, _col: int) -> None:
        if row == self._selected_slide_idx:
            self.update_thumbnail_preview(row)

    def _on_slide_selected(self, row: int, _col: int, _prev_row: int, _prev_col: int) -> None:
        if row < 0 or row >= self.tbl_slides.rowCount():
            return
        self._selected_slide_idx = row
        self._sync_regen_panel_for_row(row)
        self.update_thumbnail_preview(row)

    def _sync_regen_panel_for_row(self, row: int) -> None:
        self.regen_box.setTitle(f"선택한 {row + 1}번 장 이미지 다시 생성")
        self.grp_preview_right.setTitle(f"3. 선택한 {row + 1}번 장 미리보기 · 이미지 한 장만 다시 생성")
        prompt = self._slide_prompts.get(row, "").strip()
        if not prompt and 0 <= row < self.tbl_slides.rowCount():
            txt = (self.tbl_slides.item(row, 1).text() if self.tbl_slides.item(row, 1) else "").strip()
            kw = (self.tbl_slides.item(row, 2).text() if self.tbl_slides.item(row, 2) else "").strip()
            prompt = kw or txt.replace("\n", " ")[:28]
        self.ed_regen_query.setText(prompt)
        self.btn_undo_slide_img.setEnabled(bool(self._undo_slide_images.get(row)))

    def _refresh_saved_folders(self) -> None:
        if not hasattr(self, "cmb_saved_folders"):
            return
        cur_data = self.cmb_saved_folders.currentData()
        self.cmb_saved_folders.blockSignals(True)
        self.cmb_saved_folders.clear()
        out_root = app_paths.OUTPUT_DIR
        if out_root.exists():
            dirs = sorted([p for p in out_root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
            for d in dirs[:30]:
                self.cmb_saved_folders.addItem(d.name, str(d))
        if cur_data:
            idx = self.cmb_saved_folders.findData(cur_data)
            if idx >= 0:
                self.cmb_saved_folders.setCurrentIndex(idx)
        self.cmb_saved_folders.blockSignals(False)

    def _on_load_saved_folder(self) -> None:
        if self.occupied():return
        folder_str = str(self.cmb_saved_folders.currentData() or "").strip()
        if folder_str:
            self._load_folder_into_editor(Path(folder_str))

    def _on_browse_saved_folder(self) -> None:
        folder_str = QFileDialog.getExistingDirectory(self, "완성된 캐러셀 폴더 선택", str(app_paths.OUTPUT_DIR))
        if folder_str:
            self._load_folder_into_editor(Path(folder_str))

    def _load_folder_into_editor(self, folder_path: Path) -> None:
        if not folder_path.exists():
            QMessageBox.warning(self, "폴더 없음", f"폴더를 찾을 수 없습니다:\n{folder_path}")
            return
        cfg, used_urls = load_carousel_meta(folder_path)
        if not cfg or not cfg.slides:
            QMessageBox.warning(self, "불러오기 실패", "해당 폴더에서 캐러셀 이미지(01_썸네일 등)를 찾지 못했습니다.")
            return
        self._last_output_dir = str(folder_path)
        self.channels.restore(cfg.channel_key)
        self.ed_account.setText("" if cfg.account_name.replace(" ","") in ("내계정","다시보기연구소") else cfg.account_name)
        self.ed_topic.setText(cfg.topic_title)
        self._editor_channel=(cfg.topic_title,cfg.channel_key)
        self.ed_link.setText(cfg.source_link)
        self.ed_accent.setText(cfg.accent_hex)
        idx_mode = self.cmb_mode.findText(cfg.mode)
        if idx_mode >= 0:
            self.cmb_mode.setCurrentIndex(idx_mode)

        self.tbl_slides.blockSignals(True)
        self.tbl_slides.setRowCount(0)
        self._slide_prompts.clear()
        self._undo_slide_images.clear()
        self._slide_used_urls = dict(used_urls)
        for idx, s in enumerate(cfg.slides, start=1):
            r = self.tbl_slides.rowCount()
            self.tbl_slides.insertRow(r)
            num_item = QTableWidgetItem("1(썸네일)" if idx == 1 else str(idx))
            num_item.setFlags(num_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.tbl_slides.setItem(r, 0, num_item)
            self.tbl_slides.setItem(r, 1, QTableWidgetItem(s.title_or_body))
            self.tbl_slides.setItem(r, 2, QTableWidgetItem(s.keyword))
            self.tbl_slides.setItem(r, 3, QTableWidgetItem(s.image_path))
            if s.image_prompt:
                self._slide_prompts[r] = s.image_prompt
        self.tbl_slides.blockSignals(False)

        slide_files = sorted(
            [p for p in folder_path.iterdir() if p.is_file() and p.stem[:2].isdigit() and ("썸네일" in p.name or "본문" in p.name)],
            key=lambda p: p.name,
        )
        if slide_files:
            self._show_result_preview(str(folder_path), [str(p) for p in slide_files])
        self.lbl_gen_result.setText(f"불러온 폴더 ({len(cfg.slides)}장):\n{folder_path}")
        self._selected_slide_idx = 0
        self.tbl_slides.setCurrentCell(0, 1)
        self._sync_regen_panel_for_row(0)
        self.update_thumbnail_preview(0)

    def _on_regen_single_slide(self, slide_idx: int, custom_query: str = "") -> None:
        if self.occupied():return
        if self._regen_worker is not None and self._regen_worker.isRunning():
            return
        if not (0 <= slide_idx < self.tbl_slides.rowCount()):
            return
        out_dir = Path(self._last_output_dir) if self._last_output_dir else None
        if not out_dir or not out_dir.exists():
            QMessageBox.information(self, "먼저 생성 필요", "먼저 캐러셀을 1회 생성하거나 [이전 완성 폴더 불러오기]로 폴더를 열어 주세요.")
            return

        cfg = self._build_config()
        if not (0 <= slide_idx < len(cfg.slides)):
            return
        prev_img = cfg.slides[slide_idx].image_path
        if prev_img:
            self._undo_slide_images[slide_idx] = prev_img

        self.btn_regen_selected.setEnabled(False)
        self.btn_regen_selected.setText(f"{slide_idx + 1}번 장 새 이미지 생성 중...")
        for _, _, _, b_one in self._thumb_cards:
            b_one.setEnabled(False)
        self.progress_card.show()
        self.progress_card.set_step(2, 75, f"▶ {slide_idx + 1}번 장 이미지만 새로 생성하는 중...")

        self._regen_worker = SingleSlideRegenWorker(
            out_dir=out_dir,
            cfg=cfg,
            slide_index=slide_idx,
            custom_query=(custom_query or "").strip(),
            exclude_urls=self._slide_used_urls.get(slide_idx, []),
            parent=self,
        )
        self._regen_worker.completed.connect(self._on_regen_completed)
        self._regen_worker.failed.connect(self._on_regen_failed)
        if self.submit_job:
            self.job_title=self.ed_topic.text()
            self.submit_job(self,self._regen_worker)
        else:
            self._regen_worker.start()

    def _on_regen_completed(self, slide_idx: int, out_file_str: str, new_img_path: str, used_url: str, sheet_path_str: str) -> None:
        self.job_state.emit("완료")
        self.btn_regen_selected.setEnabled(True)
        self.btn_regen_selected.setText("선택한 이 장만 이미지 다시 생성")
        for _, _, _, b_one in self._thumb_cards:
            b_one.setEnabled(True)

        if used_url:
            self._slide_used_urls.setdefault(slide_idx, [])
            if used_url not in self._slide_used_urls[slide_idx]:
                self._slide_used_urls[slide_idx].append(used_url)

        if 0 <= slide_idx < self.tbl_slides.rowCount():
            self.tbl_slides.blockSignals(True)
            self.tbl_slides.setItem(slide_idx, 3, QTableWidgetItem(new_img_path))
            self.tbl_slides.blockSignals(False)

        if 0 <= slide_idx < len(self._thumb_cards) and Path(out_file_str).exists():
            _card, _tlbl, lbl, _btn = self._thumb_cards[slide_idx]
            pm = QPixmap(out_file_str).scaled(
                110, 138, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            lbl.setPixmap(pm)

        self._selected_slide_idx = slide_idx
        self._sync_regen_panel_for_row(slide_idx)
        self.update_thumbnail_preview(slide_idx)
        self.lbl_gen_result.setText(f"{slide_idx + 1}번 장 이미지 교체 완료 (전체 시트 갱신됨):\n{self._last_output_dir}")
        self.progress_card.set_completed(f"✓ {slide_idx + 1}번 장 이미지만 새 이미지로 교체 완료!")
        self._refresh_qa_badge(self._last_output_dir)

    def _on_regen_failed(self, msg: str) -> None:
        self.job_state.emit("오류")
        self.btn_regen_selected.setEnabled(True)
        self.btn_regen_selected.setText("선택한 이 장만 이미지 다시 생성")
        for _, _, _, b_one in self._thumb_cards:
            b_one.setEnabled(True)
        QMessageBox.warning(self, "한 장 이미지 다시 생성 실패", msg)

    def _on_undo_slide_image(self) -> None:
        idx = self._selected_slide_idx
        prev_img = self._undo_slide_images.get(idx, "")
        if not prev_img or not Path(prev_img).exists():
            QMessageBox.information(self, "되돌리기 불가", "되돌릴 이전 이미지가 없습니다.")
            return
        out_dir = Path(self._last_output_dir) if self._last_output_dir else None
        if not out_dir or not out_dir.exists():
            return

        cur_img = (self.tbl_slides.item(idx, 3).text() if self.tbl_slides.item(idx, 3) else "").strip()
        self.tbl_slides.blockSignals(True)
        self.tbl_slides.setItem(idx, 3, QTableWidgetItem(prev_img))
        self.tbl_slides.blockSignals(False)
        if cur_img:
            self._undo_slide_images[idx] = cur_img

        cfg = self._build_config()
        tpl_key, scale_val, font_path = _resolve_render_options(cfg)
        total = len(cfg.slides)
        img, fname = render_single_slide(cfg, idx, total, tpl_key, scale_val, font_path)
        out_file = out_dir / fname
        if cfg.output_format.upper() == "PNG":
            img.save(out_file, format="PNG")
        else:
            img.save(out_file, format="JPEG", quality=94)

        ext = "png" if cfg.output_format.upper() == "PNG" else "jpg"
        sheet_imgs: list[Image.Image] = []
        for i in range(total):
            fn = f"01_썸네일.{ext}" if i == 0 else f"{i + 1:02d}_본문.{ext}"
            fp = out_dir / fn
            if fp.exists():
                with Image.open(fp) as existing:
                    sheet_imgs.append(existing.convert("RGB"))
            else:
                r_img, _ = render_single_slide(cfg, i, total, tpl_key, scale_val, font_path)
                sheet_imgs.append(r_img)
        build_contact_sheet(sheet_imgs).save(out_dir / "전체_미리보기_시트.jpg", format="JPEG", quality=92)
        save_carousel_meta(out_dir, cfg)

        if 0 <= idx < len(self._thumb_cards) and out_file.exists():
            pm = QPixmap(str(out_file)).scaled(110, 138, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self._thumb_cards[idx][2].setPixmap(pm)
        self.update_thumbnail_preview(idx)
        self.lbl_gen_result.setText(f"{idx + 1}번 장을 방금 전 이미지로 되돌렸습니다.")

    def update_thumbnail_preview(self, slide_idx: int | None = None) -> None:
        cfg = self._build_config()
        if not cfg.slides:
            return
        idx = self._selected_slide_idx if slide_idx is None else slide_idx
        if not (0 <= idx < len(cfg.slides)):
            idx = 0
        from core import font_manager, kalcopy_presets

        design = dict(template=cfg.kalcopy_template,font_path=cfg.font_path,font_scale=cfg.font_scale)
        tpl_key = kalcopy_presets.normalize_template_key(design.get("template", "default"))
        scale_val = font_manager.font_scale_value(design.get("font_scale", "normal"))
        chosen_font = (design.get("font_path", "") or "").strip()
        font_path = font_manager.resolve_font_path(chosen_font, tpl_key) or find_korean_bold_font()
        if tpl_key == "default" and not chosen_font:
            font_path = find_korean_bold_font() or font_path
        pil_img, _ = render_single_slide(cfg, idx, len(cfg.slides), tpl_key, scale_val, font_path)
        w, h = pil_img.size
        qim = QImage(pil_img.tobytes("raw", "RGB"), w, h, w * 3, QImage.Format.Format_RGB888).copy()
        pm = QPixmap.fromImage(qim).scaled(
            240,
            300,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.lbl_preview.setPixmap(pm)

    def on_add_slide(self) -> None:
        self.tbl_slides.blockSignals(True)
        r = self.tbl_slides.rowCount()
        self.tbl_slides.insertRow(r)
        num_item = QTableWidgetItem(str(r + 1))
        num_item.setFlags(num_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.tbl_slides.setItem(r, 0, num_item)
        self.tbl_slides.setItem(r, 1, QTableWidgetItem("새 본문 내용을 입력하세요"))
        self.tbl_slides.setItem(r, 2, QTableWidgetItem(""))
        self.tbl_slides.setItem(r, 3, QTableWidgetItem(""))
        self.tbl_slides.blockSignals(False)

    def on_remove_slide(self) -> None:
        rows = self.tbl_slides.rowCount()
        if rows > 1:
            self.tbl_slides.removeRow(rows - 1)

    def on_pick_image(self) -> None:
        row = self.tbl_slides.currentRow()
        if row < 0:
            row = 0
        path, _ = QFileDialog.getOpenFileName(self, "배경 사진 선택", "", "이미지 (*.jpg *.jpeg *.png *.webp)")
        if path:
            self.tbl_slides.setItem(row, 3, QTableWidgetItem(path))
            if row == 0:
                self.update_thumbnail_preview()

    def on_check_duplicate(self) -> None:
        matches = check_duplicate_topic(self.ed_topic.text())
        if not matches:
            QMessageBox.information(self, "중복 확인 통과", "06_기록/사용한_소재.md에 겹치는 소재가 없습니다.")
        else:
            lines = "\n".join(" | ".join(r[:4]) for r in matches[:5])
            QMessageBox.warning(self, "유사/중복 소재 발견", f"이미 사용한 기록과 겹치는 항목이 있습니다:\n\n{lines}")

    def on_run_checker(self) -> None:
        slides = self._collect_slides()
        ok, issues = check_carousel_rules(slides)
        if ok:
            QMessageBox.information(
                self,
                "명령 02 검사기 통과",
                f"총 {len(slides)}장 — 이어지는 말 연속 3장 제한, 같은 끝말/첫말 금지, 7장 이상 조건을 모두 통과했습니다.",
            )
        else:
            QMessageBox.warning(self, "명령 02 검사기 수정 필요", "\n".join(f"• {x}" for x in issues))

    def _generate_from_editor(self, show_popup: bool = True):
        cfg = self._build_config()
        ok, issues = check_carousel_rules(cfg.slides)
        if not ok and show_popup:
            ans = QMessageBox.question(
                self,
                "검사기 경고",
                "아래 검사 항목을 확인해 주세요:\n" + "\n".join(f"• {x}" for x in issues) + "\n\n그래도 생성할까요?",
            )
            if ans != QMessageBox.StandardButton.Yes:
                return None, [], None

        self.progress_card.set_step(2, 65, "▶ 3단계: 4:5 카드 이미지 생성 중...")
        QApplication.processEvents()
        out_dir, paths, sheet_path = generate_carousel_folder(cfg)
        if self.chk_record_used.isChecked():
            append_used_topic(
                account=cfg.account_name,
                mode=cfg.mode,
                topic=cfg.topic_title,
                link=cfg.source_link,
                output_folder=out_dir.name,
            )

        self.lbl_gen_result.setText(f"생성 완료 ({len(paths)}장 + 전체 시트):\n{out_dir}")
        self.carousel_generated.emit(str(out_dir))
        self._show_result_preview(str(out_dir), [str(p) for p in paths])
        self.progress_card.set_completed("✓ 완성! 4:5 이미지 제작이 끝났습니다. 아래 버튼으로 바로 업로드하세요!")
        if show_popup:
            QMessageBox.information(
                self,
                "캐러셀 생성 완료",
                f"4:5 (1080×1350) {len(paths)}장과 전체 미리보기 시트를 저장했습니다.\n폴더: {out_dir}",
            )
        return out_dir, paths, sheet_path

    def on_generate(self) -> None:
        if self.occupied():return
        self._generate_from_editor(show_popup=True)

    @staticmethod
    def recommendation_input(payload):
        title=str(payload.get("title") or "").strip()
        link=str(payload.get("source_link") or "").strip()
        source=str(payload.get("source") or "").strip()
        return "\n".join(filter(None,[title,link or ("출처: "+source if source else "")]))

    def cover_request(self,payload):
        cid=str(payload.get("cmd_id") or "02")
        if cid not in {"02","03","04","05","07"}:
            raise ValueError("카드뉴스 소재를 선택하세요.")
        worker=ContentExecWorker(cid,self.recommendation_input(payload),self.ed_hub_account.text().strip(),
            dict(baseline_topic=self.ed_hub_baseline.text().strip(),
                 search_query=str(payload.get("search_query") or "").strip(),channel_key=""),
            True,self.ed_accent.text().strip() or "#22C55E",self.cmb_fmt.currentText(),
            self.chk_discover_codex.isChecked(),False,str(self.cmb_image_style.currentData() or "photo"),
            self.ed_custom_style.text().strip(),QApplication.instance())
        worker.design=self.selected_design()
        worker.cover_only=True
        return worker

    def run_from_recommendation(self, payload: dict, auto_render: bool = True, in_batch: bool = False) -> None:
        """오늘의 자동 소재 추천 카드 클릭 시 3탭 명령문 선택·입력·생성까지 원클릭 연결합니다."""
        if self.is_busy() or (self.occupied() and not in_batch):return
        cmd_id = str(payload.get("cmd_id") or "02")
        title = str(payload.get("title") or "").strip()
        source_link = str(payload.get("source_link") or "").strip()
        source = str(payload.get("source") or "").strip()

        if self.simple:self.advanced(True)
        self.inner_tabs.setCurrentIndex(0)
        for idx in range(self.list_cmds.count()):
            item = self.list_cmds.item(idx)
            if item and item.data(Qt.ItemDataRole.UserRole) == cmd_id:
                self.list_cmds.setCurrentRow(idx)
                break

        self.txt_hub_input.setPlainText(self.recommendation_input(payload))
        if title:
            self.ed_topic.setText(title)
        self.ed_link.setText(source_link)
        self._pending_search_query = str(payload.get("search_query") or "").strip()

        self.on_execute_hub_command(auto_render=auto_render)

    def on_copy_command(self) -> None:
        QApplication.clipboard().setText(self.txt_cmd_raw.toPlainText())
        QMessageBox.information(self, "복사 완료", "선택한 명령문 원문을 클립보드에 복사했습니다.")

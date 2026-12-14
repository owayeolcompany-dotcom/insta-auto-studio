"""칼카피 템플릿(4종) + 글꼴(폰트) + 글자 크기 선택 위젯 (3개 탭에서 같은 설정을 공유).

바꾸는 즉시 app_settings.json 에 저장되고, 다른 탭의 같은 위젯도 함께 바뀝니다.
"""
from __future__ import annotations

import logging
import weakref
from pathlib import Path

from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QWidget,
)

from core import font_manager
from core.kalcopy_presets import KALCOPY_TEMPLATES, TEMPLATE_OPTIONS, normalize_template_key
from core.settings_manager import get_design_settings, save_design_settings

_INSTANCES: "weakref.WeakSet[KalcopySelector]" = weakref.WeakSet()

_SAMPLE_TEXT = {
    "story": ("오십견 치료제가\n정말 대안이 될까?", "대안", "방치하면 밤에도\n어깨가 쑤시는 단계로 번짐"),
    "magazine": ("굳어가는 어깨 오십견\n치료제가 정말\n대안이 될까?", "대안", "최근엔 비만 치료제가\n염증 완화에 쓰인다는 연구"),
    "senior": ("어깨가 굳는 이유\n이것 모르면 손해", "손해", "팔이 안 올라가면\n오십견을 의심하세요"),
    "dark_rank": ("어깨 통증 원인\n충격 TOP 5", "TOP", "방치하면 번지는\n어깨 통증 3단계"),
}


def _pil_to_pixmap(img: Image.Image, width: int) -> QPixmap:
    im = img.convert("RGB")
    im = im.resize((width, int(im.height * width / im.width)), Image.Resampling.LANCZOS)
    data = im.tobytes("raw", "RGB")
    qimg = QImage(data, im.width, im.height, im.width * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


class KalcopySelector(QFrame):
    """칼카피 템플릿 + 글꼴 + 글자 크기 한 줄 선택기 (작은 미리보기 포함)."""

    def __init__(self, parent: QWidget | None = None, show_preview: bool = True) -> None:
        super().__init__(parent)
        self.setObjectName("KalcopySelector")
        self.setStyleSheet(
            "QFrame#KalcopySelector { background-color: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 10px; }"
            "QFrame#KalcopySelector QLabel { border: none; }"
        )
        self._loading = False
        self._show_preview = show_preview

        grid = QGridLayout(self)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)

        def _lbl(text: str) -> QLabel:
            lb = QLabel(text)
            lb.setStyleSheet("font-weight: bold; color: #0F172A; font-size: 12px; border: none;")
            return lb

        self.cmb_template = QComboBox()
        for key, label in TEMPLATE_OPTIONS:
            self.cmb_template.addItem(label, key)
        self.cmb_template.setMinimumWidth(300)
        self.cmb_template.setMinimumHeight(30)

        self.cmb_font = QComboBox()
        self.cmb_font.setMinimumWidth(260)
        self.cmb_font.setMinimumHeight(30)
        self.cmb_font.setMaxVisibleItems(18)

        self.cmb_scale = QComboBox()
        for key, label, _ in font_manager.FONT_SCALE_OPTIONS:
            self.cmb_scale.addItem(label, key)
        self.cmb_scale.setMinimumWidth(170)
        self.cmb_scale.setMinimumHeight(30)

        self.btn_pick_font = QPushButton("글꼴 파일 직접 선택…")
        self.btn_pick_font.setMinimumHeight(30)

        self.lbl_desc = QLabel("")
        self.lbl_desc.setWordWrap(True)
        self.lbl_desc.setStyleSheet("color: #475569; font-size: 11px; border: none;")

        grid.addWidget(_lbl("🧩 칼카피 템플릿 (4종):"), 0, 0)
        grid.addWidget(self.cmb_template, 0, 1, 1, 3)
        grid.addWidget(_lbl("🔤 글꼴(폰트):"), 1, 0)
        grid.addWidget(self.cmb_font, 1, 1)
        grid.addWidget(self.btn_pick_font, 1, 2)
        grid.addWidget(_lbl("글자 크기:"), 2, 0)
        grid.addWidget(self.cmb_scale, 2, 1)
        grid.addWidget(self.lbl_desc, 3, 0, 1, 4)

        self.lbl_preview = QLabel()
        self.lbl_preview.setFixedWidth(150)
        self.lbl_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if show_preview:
            grid.addWidget(self.lbl_preview, 0, 4, 4, 1)
        grid.setColumnStretch(3, 1)

        self._populate_fonts()
        self.load_from_settings()

        self.cmb_template.currentIndexChanged.connect(self._on_changed)
        self.cmb_font.currentIndexChanged.connect(self._on_changed)
        self.cmb_scale.currentIndexChanged.connect(self._on_changed)
        self.btn_pick_font.clicked.connect(self._on_pick_font)
        _INSTANCES.add(self)

    # ---------------------------------------------------------------- 목록 채우기
    def _populate_fonts(self, extra_path: str = "") -> None:
        self.cmb_font.blockSignals(True)
        self.cmb_font.clear()
        self.cmb_font.addItem("자동 (템플릿 기본 글꼴)", "")
        added: set[str] = set()
        for label, path in font_manager.recommended_fonts_available():
            self.cmb_font.addItem(f"★ {label}", path)
            added.add(path.lower())
        for label, path in font_manager.detect_installed_korean_fonts():
            if path.lower() in added:
                continue
            self.cmb_font.addItem(label, path)
            added.add(path.lower())
        if extra_path and extra_path.lower() not in added and Path(extra_path).exists():
            self.cmb_font.addItem(f"직접 선택 · {Path(extra_path).name}", extra_path)
        self.cmb_font.blockSignals(False)

    def _select_font(self, path: str) -> None:
        idx = 0
        for i in range(self.cmb_font.count()):
            if str(self.cmb_font.itemData(i) or "").lower() == (path or "").lower():
                idx = i
                break
        else:
            if path and Path(path).exists():
                self.cmb_font.addItem(f"직접 선택 · {Path(path).name}", path)
                idx = self.cmb_font.count() - 1
        self.cmb_font.setCurrentIndex(idx)

    # ---------------------------------------------------------------- 저장·불러오기
    def load_from_settings(self) -> None:
        self._loading = True
        try:
            d = get_design_settings()
            i = self.cmb_template.findData(normalize_template_key(d.get("template", "default")))
            self.cmb_template.setCurrentIndex(max(0, i))
            self._select_font(str(d.get("font_path") or ""))
            j = self.cmb_scale.findData(font_manager.normalize_font_scale_key(d.get("font_scale", "normal")))
            self.cmb_scale.setCurrentIndex(max(0, j))
        finally:
            self._loading = False
        self._refresh_desc_and_preview()

    def current_values(self) -> tuple[str, str, str]:
        return (
            str(self.cmb_template.currentData() or "default"),
            str(self.cmb_font.currentData() or ""),
            str(self.cmb_scale.currentData() or "normal"),
        )

    def _on_changed(self) -> None:
        if self._loading:
            return
        tpl, font, scale = self.current_values()
        try:
            save_design_settings(tpl, font, scale)
        except Exception as exc:
            logging.warning("칼카피 설정 저장 실패: %s", exc)
        self._refresh_desc_and_preview()
        for other in list(_INSTANCES):
            if other is not self:
                other.load_from_settings()

    def _on_pick_font(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "글꼴 파일 선택 (.ttf / .otf)", str(Path(font_manager.font_dirs()[0]) if font_manager.font_dirs() else ""), "글꼴 (*.ttf *.otf *.ttc)"
        )
        if not path:
            return
        if not font_manager.has_korean_glyphs(path):
            QMessageBox.warning(self, "글꼴 확인", "이 글꼴에는 한글이 들어 있지 않아 쓸 수 없습니다. 한글 글꼴 파일을 골라 주세요.")
            return
        self._loading = True
        self._select_font(path)
        self._loading = False
        self._on_changed()

    # ---------------------------------------------------------------- 설명·미리보기
    def _refresh_desc_and_preview(self) -> None:
        tpl, font, scale = self.current_values()
        t = KALCOPY_TEMPLATES.get(tpl)
        self.lbl_desc.setText(
            (t.desc if t else "기존 기본 카드 디자인입니다. 글자 크기 배율은 칼카피 템플릿을 고르면 적용됩니다.")
            + "  ·  바꾸면 자동 저장됩니다."
        )
        if not self._show_preview:
            return
        try:
            self.lbl_preview.setPixmap(_pil_to_pixmap(self.render_sample(), 140))
        except Exception as exc:
            logging.debug("미리보기 실패: %s", exc)
            self.lbl_preview.setText("미리보기\n없음")

    def render_sample(self, body: bool = False) -> Image.Image:
        """현재 선택값으로 견본 1장(1080x1350)을 그려 돌려줍니다."""
        from core.carousel_maker import CarouselConfig, SlideSpec, find_korean_bold_font, render_body_slide, render_thumbnail_slide
        from core.kalcopy_presets import render_kalcopy_slide

        tpl, font, scale = self.current_values()
        key = tpl if tpl != "default" else "default"
        txt = _SAMPLE_TEXT.get(key, _SAMPLE_TEXT["story"])
        slides = [SlideSpec(txt[0], txt[1], ""), SlideSpec(txt[2], "", "")] + [SlideSpec("저장해 두고\n필요할 때 꺼내 보세요", "", "")] * 5
        cfg = CarouselConfig("내 계정", "견본", "정보성", "", slides=slides, auto_fetch_media=False)
        fp = font_manager.resolve_font_path(font, key) or find_korean_bold_font()
        if key == "default":
            fp = (font if font else "") or find_korean_bold_font()
            return render_body_slide(cfg, 1, 8, fp) if body else render_thumbnail_slide(cfg, fp)
        return render_kalcopy_slide(cfg, 1 if body else 0, 8, fp, font_manager.font_scale_value(scale), key)

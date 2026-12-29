"""탭 2: 쿠키 작업(새 계정 키우기) + 랜덤 좌표 박스 설정 (책 3장·8장·명령 01)."""
from __future__ import annotations

import html
from pathlib import Path

from PIL import Image, ImageDraw
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

import app_paths
from core.adb_manager import AdbManager
from core.cookie_worker import COOKIE_CATEGORIES, CookieConfig, CookieWorker, get_cookie_category_info
from core.settings_manager import get_cookie_category_settings, save_cookie_category_settings
from core.storage import load_devices_map, load_touch_zones, save_touch_zones
from ui.collapsible_section import CollapsibleSection
from ui.step_progress_bar import StepProgressCard


class TouchZoneCanvas(QLabel):
    """폰 화면 캡처 위에 마우스로 랜덤 터치 안전 영역(사각형)을 그리는 캔버스."""

    zone_drawn = Signal(str, list)  # zone_name, [x1, y1, x2, y2] (원본 1080x2340 기준)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(270, 560)
        self.setMaximumWidth(340)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("background-color: #111318; border: 1px solid #334155; border-radius: 8px;")
        self.phone_w = 1080
        self.phone_h = 2340
        self.zones: dict[str, list[int]] = {}
        self.active_zone = "릴스_넘기기_영역"
        self._dragging = False
        self._start_pt = QPoint()
        self._end_pt = QPoint()
        self._base_pixmap: QPixmap | None = None
        self.load_sample_preview()

    def load_sample_preview(self) -> None:
        """폰 미연결 시에도 좌표를 설정할 수 있는 샘플 인스타 릴스 프리뷰를 생성합니다."""
        w, h = 540, 1170
        img = Image.new("RGB", (w, h), (18, 20, 26))
        d = ImageDraw.Draw(img)
        d.rectangle([20, 40, w - 20, 110], outline=(60, 70, 90), width=2)
        d.rectangle([20, 130, w - 20, 1020], fill=(28, 33, 44), outline=(55, 65, 85), width=2)
        d.rectangle([20, 1040, w - 20, 1140], fill=(22, 25, 33), outline=(60, 70, 90), width=2)
        # 오른쪽 좋아요/댓글 버튼 위치 표시
        d.ellipse([455, 650, 505, 700], outline=(244, 63, 94), width=3)
        d.ellipse([455, 740, 505, 790], outline=(148, 163, 184), width=3)
        # 하단 탭 5개 표시
        for idx, cx in enumerate([65, 165, 270, 375, 475]):
            color = (34, 197, 94) if idx in (2, 3) else (100, 116, 139)
            d.ellipse([cx - 18, 1072, cx + 18, 1108], outline=color, width=3)

        qim = QImage(img.tobytes("raw", "RGB"), w, h, w * 3, QImage.Format.Format_RGB888)
        self._base_pixmap = QPixmap.fromImage(qim)
        self.phone_w, self.phone_h = 1080, 2340
        self.update()

    def load_image_file(self, path: Path, phone_w: int = 1080, phone_h: int = 2340) -> None:
        pm = QPixmap(str(path))
        if not pm.isNull():
            self._base_pixmap = pm
            self.phone_w = phone_w
            self.phone_h = phone_h
            self.update()

    def set_zones(self, zones: dict[str, list[int]], active_zone: str) -> None:
        self.zones = zones
        self.active_zone = active_zone
        self.update()

    def _display_rect(self) -> QRect:
        if not self._base_pixmap:
            return self.rect()
        scaled = self._base_pixmap.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2
        return QRect(x, y, scaled.width(), scaled.height())

    def _to_phone_coords(self, pt: QPoint) -> tuple[int, int]:
        dr = self._display_rect()
        nx = max(0.0, min(1.0, (pt.x() - dr.left()) / max(1, dr.width())))
        ny = max(0.0, min(1.0, (pt.y() - dr.top()) / max(1, dr.height())))
        return int(nx * self.phone_w), int(ny * self.phone_h)

    def _to_widget_rect(self, coords: list[int]) -> QRect:
        dr = self._display_rect()
        x1 = dr.left() + int((coords[0] / max(1, self.phone_w)) * dr.width())
        y1 = dr.top() + int((coords[1] / max(1, self.phone_h)) * dr.height())
        x2 = dr.left() + int((coords[2] / max(1, self.phone_w)) * dr.width())
        y2 = dr.top() + int((coords[3] / max(1, self.phone_h)) * dr.height())
        return QRect(QPoint(x1, y1), QPoint(x2, y2)).normalized()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_pt = event.position().toPoint()
            self._end_pt = self._start_pt
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self._end_pt = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._end_pt = event.position().toPoint()
            p1 = self._to_phone_coords(self._start_pt)
            p2 = self._to_phone_coords(self._end_pt)
            x1, x2 = min(p1[0], p2[0]), max(p1[0], p2[0])
            y1, y2 = min(p1[1], p2[1]), max(p1[1], p2[1])
            if (x2 - x1) >= 20 and (y2 - y1) >= 20:
                self.zones[self.active_zone] = [x1, y1, x2, y2]
                self.zone_drawn.emit(self.active_zone, [x1, y1, x2, y2])
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0F172A"))
        dr = self._display_rect()
        if self._base_pixmap:
            painter.drawPixmap(dr, self._base_pixmap)

        for name, coords in self.zones.items():
            r = self._to_widget_rect(coords)
            is_active = name == self.active_zone
            color = QColor("#22C55E") if is_active else QColor("#38BDF8")
            pen = QPen(color, 3 if is_active else 1.5)
            painter.setPen(pen)
            fill = QColor(color)
            fill.setAlpha(55 if is_active else 22)
            painter.fillRect(r, fill)
            painter.drawRect(r)
            if is_active:
                painter.drawText(r.topLeft() + QPoint(4, 16), name)

        if self._dragging:
            drag_r = QRect(self._start_pt, self._end_pt).normalized()
            painter.setPen(QPen(QColor("#FACC15"), 2, Qt.PenStyle.DashLine))
            painter.drawRect(drag_r)


SETUP_STEPS = (
    "폰을 <b>USB 선</b>으로 이 PC에 연결",
    "폰 화면에 뜨는 창에서 <b>'이 컴퓨터에서 항상 허용'</b> 체크 → <b>[허용]</b> (PC마다 처음 한 번)",
    "아래 <b>[📱 폰 연결하러 가기]</b> → <b>[USB 꽂은 폰 바로 찾기]</b> → 목록에서 폰 선택 → 계정 입력 → "
    "<b>[선택한 폰에 계정 매핑 저장]</b>",
    "이 화면으로 돌아와 <b>대상 기기/계정</b>에서 실제 폰 선택",
    "<b>'폰 없이 연습'</b>과 <b>'폰 화면이 켜져 있으면 건너뛰기'</b> 체크 끄기",
    "폰 <b>잠금을 풀고</b> [쿠키 작업 시작]",
)
_NOTICE_COLORS = {  # 배경, 테두리, 글자
    "error": ("#FEE2E2", "#DC2626", "#7F1D1D"),
    "warn": ("#FEF3C7", "#D97706", "#78350F"),
    "ok": ("#DCFCE7", "#16A34A", "#14532D"),
}


class CookieTab(QWidget):
    go_devices_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.worker: CookieWorker | None = None
        self._last_failure = ""
        self._notice_serial = ""
        self.adb = AdbManager()
        self._build_ui()
        self.refresh_device_list()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        splitter = QSplitter(Qt.Orientation.Horizontal)

        # 왼쪽: 4단계 실시간 진행 바 + 쿠키 작업 설정 + 실행/중지 + 로그
        left = QWidget()
        left_lay = QVBoxLayout(left)

        # 맨 위 안내판: 지금 실제 폰이 움직이는 상태인지, 아니면 무엇을 해야 하는지 항상 보여 준다
        self.notice = QFrame()
        self.notice.setObjectName("CookieNotice")
        notice_lay = QVBoxLayout(self.notice)
        notice_lay.setContentsMargins(14, 12, 14, 12)
        self.lbl_notice = QLabel()
        self.lbl_notice.setWordWrap(True)
        self.lbl_notice.setTextFormat(Qt.TextFormat.RichText)
        self.lbl_notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        notice_lay.addWidget(self.lbl_notice)
        self.btn_go_devices = QPushButton("📱 폰 연결하러 가기")
        self.btn_go_devices.clicked.connect(self.go_devices_requested.emit)
        notice_lay.addWidget(self.btn_go_devices, 0, Qt.AlignmentFlag.AlignLeft)
        left_lay.addWidget(self.notice)

        self.progress_card = StepProgressCard(
            steps=["폰 확인", "인스타 실행", "쿠키 진행 중", "완료"],
            title="실시간 쿠키 진행",
            default_status="[쿠키 작업 시작]을 누르면 진행 단계와 남은 시간이 실시간으로 표시됩니다.",
        )
        left_lay.addWidget(self.progress_card)

        cfg_box = QGroupBox("1. 쿠키 작업 설정 (책 3장 · 명령 01: 첫 2~3일 릴스 눈팅)")
        form = QFormLayout(cfg_box)

        self.cmb_device = QComboBox()
        self.cmb_device.currentIndexChanged.connect(self.on_device_changed)

        self.cmb_category = QComboBox()
        for cat_key, cat_label, _kws in COOKIE_CATEGORIES:
            self.cmb_category.addItem(cat_label, cat_key)
        self.cmb_category.currentIndexChanged.connect(self.on_category_changed)

        self.ed_category_keywords = QLineEdit()
        self.ed_category_keywords.setPlaceholderText("쉼표로 구분 (예: 시니어건강, 어깨스트레칭, 노후건강)")
        self.ed_category_keywords.editingFinished.connect(self._save_category_settings)

        self.chk_category_search = QCheckBox("선택한 카테고리 검색 탐색 포함")
        self.chk_category_search.setChecked(True)
        self.chk_category_search.stateChanged.connect(lambda _s: self._save_category_settings())

        self.cmb_preset = QComboBox()
        self.cmb_preset.addItems(
            [
                "2분 시험 모드 (처음 권장)",
                "책 기본 (하루 1~2번 · 15분 · 2~3일)",
                "실습 영상 예 (하루 2~3번 · 30분)",
                "직접 설정",
            ]
        )
        self.cmb_preset.currentIndexChanged.connect(self.on_preset_changed)

        self.spin_minutes = QSpinBox()
        self.spin_minutes.setRange(1, 120)
        self.spin_minutes.setValue(2)
        self.spin_minutes.setSuffix(" 분")

        self.spin_like = QDoubleSpinBox()
        self.spin_like.setRange(0.0, 0.5)
        self.spin_like.setSingleStep(0.02)
        self.spin_like.setValue(0.12)

        self.spin_target_likes = QSpinBox()
        self.spin_target_likes.setRange(0, 50)
        self.spin_target_likes.setValue(10)
        self.spin_target_likes.setSuffix(" 개")
        self.spin_target_likes.valueChanged.connect(lambda _v: self._on_target_changed())

        self.spin_target_saves = QSpinBox()
        self.spin_target_saves.setRange(0, 30)
        self.spin_target_saves.setValue(5)
        self.spin_target_saves.setSuffix(" 개")
        self.spin_target_saves.valueChanged.connect(lambda _v: self._on_target_changed())

        self.chk_strict_category = QCheckBox("선택 카테고리 일치 글만 좋아요·저장 (이상한 글 건너뛰기)")
        self.chk_strict_category.setChecked(True)
        self.chk_strict_category.stateChanged.connect(lambda _s: self._save_category_settings())

        self.chk_skip_on = QCheckBox("폰 화면이 켜져 있으면(사용 중이면) 건너뛰기")
        self.chk_skip_on.setChecked(True)
        self.chk_mute = QCheckBox("시작할 때 폰 소리 0(무음)으로 맞추기")
        self.chk_mute.setChecked(True)
        self.chk_close_end = QCheckBox("끝나면 인스타 앱 닫고 폰 화면 끄기")
        self.chk_close_end.setChecked(True)
        self.chk_dry_run = QCheckBox("폰 없이 연습(시뮬레이션)으로 동작 확인")
        self.chk_dry_run.setChecked(True)
        self.chk_dry_run.toggled.connect(self._on_mode_changed)
        self.chk_skip_on.toggled.connect(self._on_mode_changed)

        form.addRow("대상 기기/계정:", self.cmb_device)
        form.addRow("관심 카테고리:", self.cmb_category)
        form.addRow("탐색 키워드/해시태그:", self.ed_category_keywords)
        form.addRow("", self.chk_category_search)
        form.addRow("작업 방식:", self.cmb_preset)
        form.addRow("실행 시간:", self.spin_minutes)
        form.addRow("가끔 좋아요 확률:", self.spin_like)
        target_row = QHBoxLayout()
        target_row.addWidget(QLabel("목표 좋아요:"))
        target_row.addWidget(self.spin_target_likes)
        target_row.addSpacing(12)
        target_row.addWidget(QLabel("목표 저장:"))
        target_row.addWidget(self.spin_target_saves)
        target_row.addStretch(1)
        form.addRow("목표 좋아요 · 저장:", target_row)
        form.addRow("", self.chk_strict_category)
        form.addRow("", self.chk_skip_on)
        form.addRow("", self.chk_mute)
        form.addRow("", self.chk_close_end)
        form.addRow("", self.chk_dry_run)
        left_lay.addWidget(cfg_box)

        self.lbl_cookie_stats = QLabel("좋아요 0/10 · 저장 0/5 · 카테고리 불일치 건너뜀 0건")
        self.lbl_cookie_stats.setStyleSheet(
            "background-color: #1E293B; color: #38BDF8; font-weight: bold; "
            "padding: 8px 12px; border-radius: 6px; border: 1px solid #334155;"
        )
        left_lay.addWidget(self.lbl_cookie_stats)

        btn_row = QHBoxLayout()
        self.btn_start = QPushButton("쿠키 작업 시작")
        self.btn_start.clicked.connect(self.on_start)
        self.btn_stop = QPushButton("즉시 중지")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.on_stop)
        btn_row.addWidget(self.btn_start)
        btn_row.addWidget(self.btn_stop)
        left_lay.addLayout(btn_row)

        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMinimumHeight(140)
        self.log_view.setPlaceholderText("여기에 사람처럼 랜덤 터치·스크롤·체류 로그가 실시간으로 표시됩니다.")
        self.log_section = CollapsibleSection("실행 로그 보기", expanded=False)
        self.log_section.add_widget(self.log_view)
        left_lay.addWidget(self.log_section)
        left_lay.addStretch(1)

        # 오른쪽: 랜덤 좌표 박스 설정
        right = QGroupBox("2. 랜덤 좌표 안전 영역 설정 (마우스로 드래그)")
        right_lay = QVBoxLayout(right)

        top_r = QHBoxLayout()
        self.cmb_zone_name = QComboBox()
        self.cmb_zone_name.currentTextChanged.connect(self.on_zone_selected)
        btn_cap = QPushButton("폰 화면 캡처")
        btn_cap.clicked.connect(self.on_capture_phone)
        btn_sample = QPushButton("샘플 화면")
        btn_sample.clicked.connect(lambda: self.canvas.load_sample_preview())
        top_r.addWidget(self.cmb_zone_name, 1)
        top_r.addWidget(btn_cap)
        top_r.addWidget(btn_sample)
        right_lay.addLayout(top_r)

        self.canvas = TouchZoneCanvas()
        self.canvas.zone_drawn.connect(self.on_zone_drawn)
        right_lay.addWidget(self.canvas, 1, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_zone_coords = QLabel("영역을 마우스로 드래그하면 해당 기기 좌표가 바로 저장됩니다.")
        self.lbl_zone_coords.setWordWrap(True)
        right_lay.addWidget(self.lbl_zone_coords)

        left_scroll = self.left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_scroll.setWidget(left)

        splitter.addWidget(left_scroll)
        splitter.addWidget(right)
        splitter.setSizes([580, 380])
        root.addWidget(splitter)
        self._load_cookie_category_settings()

    def refresh_device_list(self) -> None:
        devices_map = load_devices_map()
        current = self.cmb_device.currentData()
        self.cmb_device.blockSignals(True)
        self.cmb_device.clear()
        for serial, info in devices_map.items():
            acc = info.get("account") or "계정 미지정"
            self.cmb_device.addItem(f"{serial} ({acc})", serial)
        if self.cmb_device.count() == 0:
            self.cmb_device.addItem("SIM-GALAXY-A30-01 (연습용 가상 폰)", "SIM-GALAXY-A30-01")
        self.cmb_device.addItem("iPhone · WDA 연결 필요 (시험 기능)", "iPhone-WDA")
        if current:
            idx = self.cmb_device.findData(current)
            if idx >= 0:
                self.cmb_device.setCurrentIndex(idx)
        self.cmb_device.blockSignals(False)
        self.on_device_changed()

    def _on_mode_changed(self, *_args) -> None:
        self._last_failure = ""
        self.update_notice()

    def _set_notice(self, tone: str, title: str, body: str, show_button: bool) -> None:
        bg, border, fg = _NOTICE_COLORS[tone]
        self.notice.setStyleSheet(
            f"QFrame#CookieNotice {{ background-color: {bg}; border: 2px solid {border}; border-radius: 10px; }}"
        )
        self.lbl_notice.setStyleSheet(f"color: {fg}; font-size: 14px; background: transparent;")
        self.lbl_notice.setText(f"<div style='font-size:17px; font-weight:bold;'>{title}</div>{body}")
        self.btn_go_devices.setVisible(show_button)

    def update_notice(self) -> None:
        """현재 선택과 마지막 실패에 맞춰 맨 위 안내판을 바꿉니다."""
        serial = self._current_serial()
        steps = "<ol style='margin-top:6px; margin-bottom:0px;'>" + "".join(
            f"<li style='margin-bottom:3px;'>{s}</li>" for s in SETUP_STEPS
        ) + "</ol>"
        if self._last_failure:
            reason, _, fix = self._last_failure.partition("\n해결: ")
            body = f"<p style='margin-top:6px;'><b>이유:</b> {html.escape(reason)}</p>"
            if fix:
                body += f"<p style='margin-top:4px;'><b>해결:</b> {html.escape(fix)}</p>"
            self._set_notice("error", "⛔ 쿠키 작업이 실행되지 않았거나 도중에 멈췄습니다", body, serial != "iPhone-WDA")
        elif serial.startswith("SIM-"):
            self._set_notice("error", "⚠ 이 PC에 등록된 폰이 없습니다 — 지금 시작해도 실제 폰은 움직이지 않습니다", steps, True)
        elif self.chk_dry_run.isChecked():
            self._set_notice(
                "warn", "⚠ '폰 없이 연습'이 켜져 있습니다 — 지금 시작해도 실제 폰은 움직이지 않습니다", steps, serial != "iPhone-WDA"
            )
        elif serial == "iPhone-WDA":
            self._set_notice("ok", "iPhone 실제 조작 모드입니다", "WebDriverAgent를 연결하고 폰 잠금을 푼 뒤 시작해 주세요.", False)
        elif self.chk_skip_on.isChecked():
            self._set_notice(
                "warn",
                "실제 폰 모드 · 폰 화면이 켜져 있으면 건너뜁니다",
                "지금 바로 실행하려면 '폰 화면이 켜져 있으면 건너뛰기' 체크를 끄고, 폰 잠금을 푼 뒤 시작해 주세요.",
                False,
            )
        else:
            self._set_notice("ok", "✓ 실제 폰 모드입니다", "폰을 연결하고 잠금을 푼 상태에서 [쿠키 작업 시작]을 눌러 주세요.", False)

    def _show_failure(self, msg: str) -> None:
        self._last_failure = msg
        self.update_notice()
        self.left_scroll.verticalScrollBar().setValue(0)

    def _current_serial(self) -> str:
        return self.cmb_device.currentData() or "SIM-GALAXY-A30-01"

    def on_device_changed(self) -> None:
        serial = self._current_serial()
        if serial != self._notice_serial:  # 목록 새로고침만으로는 실패 안내를 지우지 않는다
            self._notice_serial = serial
            self._last_failure = ""
        self.update_notice()
        zones = load_touch_zones(serial)
        self.cmb_zone_name.blockSignals(True)
        cur = self.cmb_zone_name.currentText()
        self.cmb_zone_name.clear()
        self.cmb_zone_name.addItems(list(zones.keys()))
        if cur and cur in zones:
            self.cmb_zone_name.setCurrentText(cur)
        self.cmb_zone_name.blockSignals(False)
        active = self.cmb_zone_name.currentText()
        self.canvas.set_zones(zones, active)
        if active in zones:
            self.lbl_zone_coords.setText(f"[{active}] 현재 좌표: {zones[active]}")

    def on_zone_selected(self, zone_name: str) -> None:
        serial = self._current_serial()
        zones = load_touch_zones(serial)
        self.canvas.set_zones(zones, zone_name)
        if zone_name in zones:
            self.lbl_zone_coords.setText(f"[{zone_name}] 현재 좌표: {zones[zone_name]}")

    def on_zone_drawn(self, zone_name: str, coords: list[int]) -> None:
        serial = self._current_serial()
        zones = load_touch_zones(serial)
        zones[zone_name] = coords
        save_touch_zones(serial, zones)
        self.lbl_zone_coords.setText(f"[{zone_name}] 저장 완료: {coords}")

    def on_capture_phone(self) -> None:
        serial = self._current_serial()
        if serial=="iPhone-WDA":
            QMessageBox.information(self,"iPhone","아이폰은 좌표 대신 화면 버튼 이름으로 작동합니다.")
            return
        if serial.startswith("SIM-"):
            self.canvas.load_sample_preview()
            QMessageBox.information(self, "샘플 화면", "가상 폰은 샘플 프리뷰 화면을 표시합니다.")
            return
        save_path = app_paths.CAPTURE_DIR / f"zone_{serial.replace(':', '_')}.png"
        ok, msg = self.adb.capture_screen(serial, save_path)
        if ok:
            pw, ph = self.adb.get_screen_size(serial)
            self.canvas.load_image_file(save_path, pw, ph)
        else:
            QMessageBox.warning(self, "캡처 실패", f"{msg}\n샘플 화면으로 대신 표시합니다.")
            self.canvas.load_sample_preview()

    def _load_cookie_category_settings(self) -> None:
        saved = get_cookie_category_settings()
        cat_key = saved.get("category_key", "all")
        self.cmb_category.blockSignals(True)
        idx = self.cmb_category.findData(cat_key)
        self.cmb_category.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_category.blockSignals(False)

        cur_key = str(self.cmb_category.currentData() or "all")
        _, default_kws = get_cookie_category_info(cur_key)
        saved_kws = saved.get("keywords", "")
        self.ed_category_keywords.setText(saved_kws if saved_kws else ", ".join(default_kws))
        self.chk_category_search.blockSignals(True)
        if cur_key == "all":
            self.chk_category_search.setChecked(False)
            self.chk_category_search.setEnabled(False)
            self.ed_category_keywords.setEnabled(False)
        else:
            self.chk_category_search.setEnabled(True)
            self.chk_category_search.setChecked(bool(saved.get("include_category_search", True)))
            self.ed_category_keywords.setEnabled(True)
        self.chk_category_search.blockSignals(False)
        self.spin_target_likes.blockSignals(True)
        self.spin_target_likes.setValue(int(saved.get("target_likes", 10)))
        self.spin_target_likes.blockSignals(False)
        self.spin_target_saves.blockSignals(True)
        self.spin_target_saves.setValue(int(saved.get("target_saves", 5)))
        self.spin_target_saves.blockSignals(False)
        self.chk_strict_category.blockSignals(True)
        self.chk_strict_category.setChecked(bool(saved.get("strict_category_filter", True)))
        self.chk_strict_category.blockSignals(False)
        self._on_stats(0, self.spin_target_likes.value(), 0, self.spin_target_saves.value(), 0)

    def _on_target_changed(self) -> None:
        self._save_category_settings()
        self._on_stats(0, self.spin_target_likes.value(), 0, self.spin_target_saves.value(), 0)

    def _save_category_settings(self) -> None:
        cat_key = str(self.cmb_category.currentData() or "all")
        save_cookie_category_settings(
            category_key=cat_key,
            keywords=self.ed_category_keywords.text().strip(),
            include_category_search=self.chk_category_search.isChecked(),
            target_likes=self.spin_target_likes.value(),
            target_saves=self.spin_target_saves.value(),
            strict_category_filter=self.chk_strict_category.isChecked(),
        )

    def on_category_changed(self) -> None:
        cat_key = str(self.cmb_category.currentData() or "all")
        _, default_kws = get_cookie_category_info(cat_key)
        if cat_key == "all":
            self.ed_category_keywords.setText("")
            self.ed_category_keywords.setEnabled(False)
            self.chk_category_search.setChecked(False)
            self.chk_category_search.setEnabled(False)
        else:
            self.ed_category_keywords.setEnabled(True)
            if default_kws:
                self.ed_category_keywords.setText(", ".join(default_kws))
            elif cat_key == "custom" and not self.ed_category_keywords.text().strip():
                self.ed_category_keywords.setFocus()
            self.chk_category_search.setEnabled(True)
            self.chk_category_search.setChecked(True)
        self._save_category_settings()

    def on_preset_changed(self, idx: int) -> None:
        if idx == 0:
            self.spin_minutes.setValue(2)
        elif idx == 1:
            self.spin_minutes.setValue(15)
        elif idx == 2:
            self.spin_minutes.setValue(30)

    def on_start(self) -> None:
        serial = self._current_serial()
        devices_map = load_devices_map()
        info = devices_map.get(serial, {})
        cat_key = str(self.cmb_category.currentData() or "all")
        cat_label = self.cmb_category.currentText()
        cat_kws = self.ed_category_keywords.text().strip()
        inc_search = self.chk_category_search.isChecked() and (cat_key != "all")
        self._save_category_settings()
        self._last_failure = ""
        self.update_notice()

        if serial.startswith("SIM-") and not self.chk_dry_run.isChecked():
            self.log_view.clear()
            msg = (
                "이 PC에 등록된 폰이 없어 시작하지 않았습니다.\n"
                "해결: 폰을 USB로 연결 → 폰에서 '이 컴퓨터에서 항상 허용' → [폰 연결하러 가기]에서 폰 선택·계정 입력·저장 → "
                "이 화면에서 실제 폰을 고른 뒤 다시 시작해 주세요."
            )
            self.progress_card.set_error(0, "✕ 등록된 폰이 없어 시작하지 않았습니다.")
            self.log_view.append(f"[실패] {msg}")
            self._show_failure(msg)
            return

        if serial=="iPhone-WDA" and not self.chk_dry_run.isChecked():
            if QMessageBox.question(self,"iPhone 실제 조작","WDA 연결 기기에서 Instagram 계정을 확인하고 잠금을 풀어 두세요. 릴스를 탐색하며 설정한 횟수 이내로 좋아요·저장을 실행합니다. 카테고리는 화면 텍스트로만 필터링하며 태그 검색, 화면 꺼짐, 무음, 좌표 설정은 Android 전용입니다. 진행할까요?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        cfg = CookieConfig(
            serial=serial,
            account=info.get("account", ""),
            topic=info.get("topic", ""),
            preset_name=self.cmb_preset.currentText(),
            duration_minutes=self.spin_minutes.value(),
            like_probability=self.spin_like.value(),
            skip_if_screen_on=self.chk_skip_on.isChecked(),
            mute_sound=self.chk_mute.isChecked(),
            close_and_sleep_on_end=self.chk_close_end.isChecked(),
            dry_run=self.chk_dry_run.isChecked(),
            category_key=cat_key,
            category_label=cat_label,
            category_keywords=cat_kws,
            include_category_search=inc_search,
            target_likes=self.spin_target_likes.value(),
            target_saves=self.spin_target_saves.value(),
            strict_category_filter=self.chk_strict_category.isChecked(),
        )
        self.log_view.clear()
        self._on_stats(0, cfg.target_likes, 0, cfg.target_saves, 0)
        self.progress_card.set_step(0, 5, "▶ 1단계: 폰 연결 및 화면 상태 확인 준비 중...")
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

        self.worker = CookieWorker(cfg, self)
        self.worker.log_signal.connect(self.log_view.append)
        self.worker.phase_signal.connect(self._on_phase)
        self.worker.progress_signal.connect(self._on_progress)
        self.worker.stats_signal.connect(self._on_stats)
        self.worker.finished_signal.connect(self._on_finished)
        self.worker.start()

    def _on_stats(self, likes: int, target_likes: int, saves: int, target_saves: int, skipped: int) -> None:
        self.lbl_cookie_stats.setText(
            f"좋아요 {likes}/{target_likes} · 저장 {saves}/{target_saves} · 카테고리 불일치 건너뜀 {skipped}건"
        )

    def on_stop(self) -> None:
        if self.worker:
            self.worker.stop()

    def _on_phase(self, step_idx: int, status_text: str) -> None:
        pct_map = {0: 10, 1: 22, 2: 30}
        self.progress_card.set_step(step_idx, pct_map.get(step_idx, 30), status_text)

    def _on_progress(self, elapsed: int, total: int) -> None:
        rem = max(0, total - elapsed)
        rem_txt = f"{rem // 60:02d}분 {rem % 60:02d}초 남음"
        pct = max(25, min(99, int((elapsed / max(1, total)) * 100)))
        cat_key = str(self.cmb_category.currentData() or "all")
        cat_tag = f"[{self.cmb_category.currentText()}] " if cat_key != "all" else ""
        self.progress_card.set_step(
            2,
            pct,
            f"▶ 3단계: {cat_tag}쿠키 작업 진행 중... ({rem_txt})",
            active_label=f"쿠키 진행 ({rem_txt})",
        )

    def _on_finished(self, ok: bool, msg: str) -> None:
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        if ok:
            self.progress_card.set_completed(f"✓ 4단계 완료! {msg}")
        else:
            self.progress_card.set_error(None, f"✕ {msg.splitlines()[0] if msg else '실패'}")
            if not (self.worker and self.worker.stopped_by_user):
                self._show_failure(msg)
        self.log_view.append(f"[{'완료' if ok else '끝나지 않음'}] {msg}")

    def run_from_command(self, payload: dict) -> None:
        """명령문 01 자동 실행 엔진에서 전달받은 설정으로 쿠키 작업을 즉시 시작합니다."""
        self.refresh_device_list()
        serial = str(payload.get("serial") or "")
        if serial:
            idx = self.cmb_device.findData(serial)
            if idx >= 0:
                self.cmb_device.setCurrentIndex(idx)
        dur = int(payload.get("duration_minutes", 2))
        self.cmb_preset.setCurrentIndex(0 if dur <= 2 else 1)
        self.spin_minutes.setValue(dur)
        self.spin_like.setValue(float(payload.get("like_probability", 0.12)))
        self.chk_skip_on.setChecked(bool(payload.get("skip_if_screen_on", True)))
        self.chk_mute.setChecked(bool(payload.get("mute_sound", True)))
        self.chk_close_end.setChecked(bool(payload.get("close_and_sleep_on_end", True)))
        self.chk_dry_run.setChecked(bool(payload.get("dry_run", True)))
        if not self.btn_start.isEnabled():
            return
        self.on_start()

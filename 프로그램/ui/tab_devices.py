"""탭 1: 폰 연결 및 다계정 관리 (책 3장·7장 — 계정 1개 = 폰 1대 · 숫자 입력 없는 자동 무선 연결)."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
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
    QVBoxLayout,
    QWidget,
)

from core.adb_manager import AdbManager, download_platform_tools, ensure_adb, make_qr_pairing
from core.settings_manager import get_wireless_settings, set_auto_connect_wireless
from core.storage import load_devices_map, save_devices_map
from ui.collapsible_section import CollapsibleSection
from ui.theme import GRADIENT_PRIMARY, GRADIENT_PRIMARY_HOVER


class AutoWirelessThread(QThread):
    """UI 멈춤 없이 백그라운드에서 무선 폰 자동 탐지·연결을 수행합니다."""

    done_signal = Signal(bool, list, str)

    def __init__(self, dry_run: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.dry_run = dry_run

    def run(self) -> None:
        if not self.dry_run:
            ensure_adb()  # 연결 도구가 없으면 스스로 받아 설치
        adb = AdbManager(dry_run=self.dry_run)
        ok, connected, msg = adb.auto_discover_and_connect_wireless()
        self.done_signal.emit(ok, connected, msg)


class UsbToWirelessThread(QThread):
    """USB로 연결된 폰을 선 뽑아도 되는 무선 연결로 백그라운드 전환합니다."""

    done_signal = Signal(bool, str, str)

    def __init__(self, serial: str, dry_run: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.serial = serial
        self.dry_run = dry_run

    def run(self) -> None:
        adb = AdbManager(dry_run=self.dry_run)
        ok, endpoint, msg = adb.switch_usb_to_wireless(self.serial)
        self.done_signal.emit(ok, endpoint, msg)


class QrPairThread(QThread):
    """폰이 QR을 찍을 때까지 기다렸다가 짝 맺기 → 무선 연결까지 한 번에 한다."""

    done_signal = Signal(bool, str)

    def __init__(self, name: str, password: str, dry_run: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.name, self.password, self.dry_run = name, password, dry_run
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        if not self.dry_run and not ensure_adb():
            self.done_signal.emit(False, "폰 연결 도구(adb)를 설치하지 못했습니다. 인터넷 연결을 확인해 주세요.")
            return
        adb = AdbManager(dry_run=self.dry_run)
        ok, msg = adb.pair_with_qr(self.name, self.password, should_stop=lambda: self._stop)
        if not ok:
            self.done_signal.emit(False, msg)
            return
        for _ in range(5):  # 짝 맺은 직후 폰의 연결 주소가 와이파이에 알려질 때까지 잠깐 기다림
            c_ok, eps, c_msg = adb.auto_discover_and_connect_wireless()
            if c_ok:
                self.done_signal.emit(True, f"{msg} · 무선 연결 완료: {', '.join(eps)}")
                return
            self.msleep(2000)
        self.done_signal.emit(False, f"{msg} · 그러나 무선 연결은 아직 안 됨({c_msg})")


class QrPairDialog(QDialog):
    """화면의 QR을 폰으로 찍으면 자동으로 짝 맺고 연결하는 창."""

    def __init__(self, dry_run: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Android 제어 연결")
        self.ok = False
        name, pw, qr_text = make_qr_pairing()
        lay = QVBoxLayout(self)
        guide = QLabel(
            "폰에서: 설정 → 개발자 옵션 → 무선 디버깅 → «QR 코드로 기기 페어링» 을 누르고 아래 QR을 찍어 주세요.\n"
            "폰과 컴퓨터는 같은 와이파이여야 합니다. 찍으면 자동으로 연결됩니다."
        )
        guide.setWordWrap(True)
        lay.addWidget(guide)
        img = QLabel()
        img.setAlignment(Qt.AlignCenter)
        try:
            import io

            import qrcode

            buf = io.BytesIO()
            qrcode.make(qr_text, box_size=8, border=3).save(buf, format="PNG")
            pm = QPixmap()
            pm.loadFromData(buf.getvalue(), "PNG")
            img.setPixmap(pm)
        except Exception as exc:
            img.setText(f"QR 그림을 만들지 못했습니다({exc}).")
        lay.addWidget(img)
        self.status = QLabel("폰이 QR을 찍기를 기다리는 중...")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        btn = QPushButton("닫기")
        btn.clicked.connect(self.reject)
        lay.addWidget(btn)
        self.th = QrPairThread(name, pw, dry_run=dry_run, parent=self)
        self.th.done_signal.connect(self._done)
        self.th.start()

    def _done(self, ok: bool, msg: str) -> None:
        self.ok = ok
        self.status.setText(("✓ " if ok else "⚠ ") + msg)
        if ok:
            self.accept()

    def reject(self) -> None:
        self.th.stop()
        self.th.wait(8000)
        super().reject()


class DevicesTab(QWidget):
    devices_updated = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.adb = AdbManager(dry_run=False)
        self.devices_map = load_devices_map()
        self._auto_thread: AutoWirelessThread | None = None
        self._usb_thread: UsbToWirelessThread | None = None
        self._build_ui()
        self.refresh_adb_status()
        self.refresh_devices()

    def _build_ui(self) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        left_host = QWidget()
        root = QVBoxLayout(left_host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        from ui.iphone_share import share
        from ui.iphone_wizard import wizard
        mobile=QHBoxLayout()
        for title,fn in [("공통 QR 연결",lambda:share(self,True)),("사진·영상 QR 전송",lambda:share(self)),("iPhone 연결 마법사",lambda:wizard(self))]:
            button=QPushButton(title)
            button.clicked.connect(fn)
            mobile.addWidget(button)
        root.addLayout(mobile)
        guide=QLabel("공통 QR은 Android·iPhone 파일 전송용입니다. 쿠키·자동 조작은 아래 Android 제어 QR 또는 iPhone WebDriverAgent 연결이 필요합니다. iPhone 제어는 실기기 검증 전입니다.")
        guide.setWordWrap(True)
        root.addWidget(guide)
        # 1. 원클릭 자동 무선 연결 카드 (최상단)
        auto_card = QFrame()
        auto_card.setStyleSheet(
            "QFrame { background-color: #FFFFFF; border: 2px solid #C7D2FE; border-radius: 14px; }"
        )
        auto_lay = QVBoxLayout(auto_card)
        auto_lay.setContentsMargins(16, 14, 16, 14)
        auto_lay.setSpacing(10)

        top_head = QHBoxLayout()
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        lbl_hero = QLabel("Android 제어 연결 · 무선 디버깅 또는 USB")
        lbl_hero.setStyleSheet("font-size: 15px; font-weight: bold; color: #1E293B; border: none;")
        lbl_sub = QLabel("페어링된 폰은 버튼 한 번으로 자동 연결되며, USB로 꽂힌 폰도 선 없이 무선으로 바꿀 수 있습니다.")
        lbl_sub.setStyleSheet("font-size: 12px; color: #64748B; border: none;")
        lbl_sub.setWordWrap(True)
        title_col.addWidget(lbl_hero)
        title_col.addWidget(lbl_sub)

        self.chk_auto_on_start = QCheckBox("프로그램 켤 때 페어링된 폰 자동 연결")
        self.chk_auto_on_start.setStyleSheet("font-weight: bold; color: #334155; border: none;")
        self.chk_auto_on_start.setChecked(get_wireless_settings().get("auto_connect_on_start", True))
        self.chk_auto_on_start.toggled.connect(self.on_toggle_auto_connect)

        top_head.addLayout(title_col, 1)
        top_head.addWidget(self.chk_auto_on_start, 0, Qt.AlignmentFlag.AlignTop)
        auto_lay.addLayout(top_head)

        btn_main_row = QHBoxLayout()
        btn_main_row.setSpacing(10)

        self.btn_auto_wireless = QPushButton("무선 폰 자동 찾아서 연결하기")
        self.btn_auto_wireless.setMinimumHeight(46)
        self.btn_auto_wireless.setStyleSheet(
            f"QPushButton {{ background: {GRADIENT_PRIMARY}; color: #FFFFFF; border: none; "
            "border-radius: 10px; font-size: 15px; font-weight: bold; padding: 8px 18px; }}"
            f"QPushButton:hover {{ background: {GRADIENT_PRIMARY_HOVER}; }}"
            "QPushButton:disabled { background: #94A3B8; color: #F8FAFC; }"
        )
        self.btn_auto_wireless.clicked.connect(self.on_auto_wireless_clicked)

        self.btn_qr_pair = QPushButton("Android 제어 QR")
        self.btn_qr_pair.setMinimumHeight(46)
        self.btn_qr_pair.clicked.connect(self.on_qr_pair_clicked)

        self.btn_find_usb = QPushButton("USB 꽂은 폰 바로 찾기")
        self.btn_find_usb.setMinimumHeight(46)
        self.btn_find_usb.setStyleSheet(
            "QPushButton { background-color: #EEF2FF; color: #4338CA; border: 1px solid #C7D2FE; "
            "border-radius: 10px; font-size: 13px; font-weight: bold; padding: 8px 14px; }"
            "QPushButton:hover { background-color: #E0E7FF; }"
        )
        self.btn_find_usb.clicked.connect(self.on_find_usb_clicked)

        self.btn_usb_to_wifi = QPushButton("USB → 무선 자동 전환")
        self.btn_usb_to_wifi.setMinimumHeight(46)
        self.btn_usb_to_wifi.setStyleSheet(
            "QPushButton { background-color: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; "
            "border-radius: 10px; font-size: 13px; font-weight: bold; padding: 8px 14px; }"
            "QPushButton:hover { background-color: #D1FAE5; }"
            "QPushButton:disabled { background-color: #E2E8F0; color: #94A3B8; }"
        )
        self.btn_usb_to_wifi.clicked.connect(self.on_usb_to_wireless_clicked)

        self.btn_phone_guide = QPushButton("폰 설정 방법 (고정 보기)")
        self.btn_phone_guide.setMinimumHeight(46)
        self.btn_phone_guide.setCheckable(True)
        self.btn_phone_guide.setStyleSheet(
            "QPushButton { background-color: #FEF3C7; color: #92400E; border: 1px solid #FCD34D; "
            "border-radius: 10px; font-size: 13px; font-weight: bold; padding: 8px 14px; }"
            "QPushButton:hover { background-color: #FDE68A; }"
            "QPushButton:checked { background-color: #D97706; color: #FFFFFF; border: 1px solid #B45309; }"
        )
        self.btn_phone_guide.toggled.connect(self.on_toggle_phone_guide)

        btn_main_row.addWidget(self.btn_auto_wireless, 2)
        btn_main_row.addWidget(self.btn_qr_pair, 1)
        btn_main_row.addWidget(self.btn_find_usb, 1)
        btn_main_row.addWidget(self.btn_usb_to_wifi, 1)
        btn_main_row.addWidget(self.btn_phone_guide, 1)
        auto_lay.addLayout(btn_main_row)

        self.lbl_auto_status = QLabel("대기 중: 위 [무선 폰 자동 찾아서 연결하기] 버튼을 누르거나 USB 선을 꽂아 주세요.")
        self.lbl_auto_status.setWordWrap(True)
        self.lbl_auto_status.setStyleSheet(
            "background-color: #F8FAFC; color: #334155; border: 1px solid #E2E8F0; "
            "border-radius: 8px; padding: 8px 12px; font-size: 12px;"
        )
        auto_lay.addWidget(self.lbl_auto_status)
        root.addWidget(auto_card)

        # 2. 접이식: 처음 1회 페어링 / 직접 주소 입력 (평소엔 접혀 있어 화면 단순화)
        self.sec_manual = CollapsibleSection("처음 1회 페어링 / 직접 주소 입력", expanded=False)

        manual_desc = QLabel(
            "한 번도 연결한 적 없는 새 폰을 무선으로 처음 연결할 때만 사용합니다. "
            "(폰 설정 → 개발자 옵션 → 무선 디버깅 → 페어링 코드로 기기 페어링)"
        )
        manual_desc.setWordWrap(True)
        manual_desc.setStyleSheet("color: #64748B; font-size: 12px; border: none;")
        self.sec_manual.add_widget(manual_desc)

        manual_row = QWidget()
        row2 = QHBoxLayout(manual_row)
        row2.setContentsMargins(0, 0, 0, 0)
        self.ed_pair_addr = QLineEdit()
        self.ed_pair_addr.setPlaceholderText("페어링 주소 (예: 192.168.0.55:37123)")
        self.ed_pair_code = QLineEdit()
        self.ed_pair_code.setPlaceholderText("6자리 페어링 코드")
        self.ed_pair_code.setMaximumWidth(140)
        btn_pair = QPushButton("무선 페어링")
        btn_pair.clicked.connect(self.on_pair_wireless)

        self.ed_conn_addr = QLineEdit()
        self.ed_conn_addr.setPlaceholderText("연결 주소 (예: 192.168.0.55:5555)")
        btn_conn = QPushButton("직접 연결")
        btn_conn.clicked.connect(self.on_connect_wireless)

        row2.addWidget(self.ed_pair_addr, 2)
        row2.addWidget(self.ed_pair_code, 1)
        row2.addWidget(btn_pair)
        row2.addWidget(self.ed_conn_addr, 2)
        row2.addWidget(btn_conn)
        self.sec_manual.add_widget(manual_row)

        # ADB 상태 및 도구 줄도 접이식 섹션 하단에 컴팩트하게 배치
        adb_bar = QWidget()
        row_adb = QHBoxLayout(adb_bar)
        row_adb.setContentsMargins(0, 4, 0, 0)
        self.lbl_adb_status = QLabel("ADB 상태 확인 중...")
        self.lbl_adb_status.setWordWrap(True)
        self.lbl_adb_status.setStyleSheet("border: none; color: #475569; font-size: 12px;")
        self.chk_dry_run = QCheckBox("폰 없이 연습(시뮬레이션) 모드")
        self.chk_dry_run.toggled.connect(self.on_toggle_dry_run)
        self.btn_guide = QPushButton("폰 연결 방법 안내")
        self.btn_guide.clicked.connect(self.on_show_guide)
        self.btn_install_adb = QPushButton("원클릭 ADB 설치/재탐지")
        self.btn_install_adb.clicked.connect(self.on_install_adb)

        row_adb.addWidget(self.lbl_adb_status, 1)
        row_adb.addWidget(self.chk_dry_run)
        row_adb.addWidget(self.btn_guide)
        row_adb.addWidget(self.btn_install_adb)
        self.sec_manual.add_widget(adb_bar)
        root.addWidget(self.sec_manual)

        # 3. 연결된 폰 목록 + 계정 1개 = 폰 1대 매핑
        mid_box = QGroupBox("연결된 폰 목록 및 다계정 매핑 (원칙: 계정 1개 = 폰 1대 · 16포트 허브 지원)")
        mid_layout = QVBoxLayout(mid_box)

        list_top = QHBoxLayout()
        self.lbl_list_summary = QLabel("연결된 실물 폰이 맨 위에 표시됩니다.")
        self.lbl_list_summary.setStyleSheet("color: #64748B; font-size: 12px;")
        btn_refresh = QPushButton("목록 새로고침")
        btn_refresh.clicked.connect(self.refresh_devices)
        list_top.addWidget(self.lbl_list_summary, 1)
        list_top.addWidget(btn_refresh)
        mid_layout.addLayout(list_top)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["기기 번호(Serial)", "연결 방식", "상태/모델", "인스타 계정", "계정 주제", "현재 단계"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.itemSelectionChanged.connect(self.on_select_row)
        mid_layout.addWidget(self.table)

        form = QFormLayout()
        self.ed_serial = QLineEdit()
        self.ed_serial.setPlaceholderText("위 표에서 폰을 고르거나 직접 기기 번호를 입력하세요")
        self.ed_account = QLineEdit()
        self.ed_account.setPlaceholderText("예: @law_tips_kr (이 폰에만 로그인할 인스타 계정 1개)")
        self.ed_topic = QLineEdit()
        self.ed_topic.setPlaceholderText("예: 실생활 법률 상식 / 다이어트 요리 / 생활 꿀팁 / 연예인 이슈")
        self.cmb_step = QComboBox()
        self.cmb_step.addItems(
            [
                "1단계: 새 계정 쿠키 작업 (2~3일)",
                "2단계: 릴스로 팔로워 500~1,000명",
                "3단계: 첫 캐러셀 제작 (7장+ · 4:5)",
                "4단계: 계정의 결 잡기",
                "5단계: 일주일 단위 소재 테스트",
                "6단계: 썸네일 점검",
                "7단계: 폰 자동 업로드",
                "8단계: 매일 정해진 시간 자동",
                "9단계: 수익화 조건 확인 · 정산",
            ]
        )
        self.ed_pin = QLineEdit()
        self.ed_pin.setEchoMode(QLineEdit.EchoMode.Password)
        self.ed_pin.setPlaceholderText("폰 잠금 비밀번호 (설정 파일에만 안전하게 저장)")
        self.ed_memo = QLineEdit()
        self.ed_memo.setPlaceholderText("메모 (예: 16포트 허브 1번 자리, 갤럭시 A30)")

        form.addRow("기기 번호:", self.ed_serial)
        form.addRow("인스타 계정:", self.ed_account)
        form.addRow("계정 주제:", self.ed_topic)
        form.addRow("진행 단계:", self.cmb_step)
        form.addRow("잠금 비밀번호:", self.ed_pin)
        form.addRow("메모:", self.ed_memo)
        mid_layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_save = QPushButton("선택한 폰에 계정 매핑 저장")
        btn_save.clicked.connect(self.on_save_mapping)
        btn_del = QPushButton("선택 매핑 삭제")
        btn_del.clicked.connect(self.on_delete_mapping)
        btn_row.addStretch()
        btn_row.addWidget(btn_del)
        btn_row.addWidget(btn_save)
        mid_layout.addLayout(btn_row)
        root.addWidget(mid_box, 1)

        outer.addWidget(left_host, 1)

        # 4. 오른쪽 고정 폰 설정 방법 패널 (클릭 시 고정 표시, 닫기 전까지 유지)
        self.guide_panel = self._build_fixed_guide_panel()
        self.guide_panel.setVisible(False)
        outer.addWidget(self.guide_panel)

    def _build_fixed_guide_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("PhoneGuideFixedPanel")
        panel.setFixedWidth(345)
        panel.setStyleSheet(
            "QFrame#PhoneGuideFixedPanel { background-color: #FFFBEB; border: 2px solid #FCD34D; border-radius: 14px; }"
        )
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        head_row = QHBoxLayout()
        lbl_title = QLabel("📱 갤럭시 / 안드로이드\n폰 설정 방법 (고정 안내)")
        lbl_title.setStyleSheet("font-size: 15px; font-weight: bold; color: #92400E; border: none;")
        btn_close = QPushButton("접기 ✕")
        btn_close.setStyleSheet(
            "QPushButton { background-color: #FFFFFF; color: #92400E; border: 1px solid #FCD34D; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: bold; }"
        )
        btn_close.clicked.connect(lambda: self.btn_phone_guide.setChecked(False))
        head_row.addWidget(lbl_title, 1)
        head_row.addWidget(btn_close, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")
        body = QWidget()
        body.setStyleSheet("background: transparent;")
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(0, 0, 4, 0)
        body_lay.setSpacing(8)

        steps = [
            ("1. 보안 위험 자동 차단 끄기 (삼성 필수)",
             "폰 [설정] → [보안 및 개인정보 보호] → [보안 위험 자동 차단]을 찾아 '사용 안 함(끄기)'으로 바꿉니다."),
            ("2. 빌드번호 7번 연속 누르기",
             "[설정] → [휴대전화 정보] → [소프트웨어 정보] → [빌드번호]를 7번 빠르게 눌러 '개발자 모드'를 켭니다."),
            ("3. USB 선 빼고 USB 디버깅 켜기",
             "뒤로 나와 [설정] 맨 아래 [개발자 옵션]에 들어갑니다.\n※ 반드시 USB 선을 뺀 상태에서 [USB 디버깅]을 켜세요!"),
            ("4. 무선 디버깅 켜기",
             "같은 [개발자 옵션] 안에서 [무선 디버깅]을 켭니다.\n(폰 와이파이가 PC와 같은 공유기에 연결되어 있어야 합니다.)"),
            ("5. PC 허용 누르기 (가장 중요)",
             "USB 선을 꽂거나 무선 연결 시 폰 화면에 뜨는 창에서\n[항상 이 컴퓨터에서 허용] 체크 → [허용]을 누르면 끝!"),
        ]
        for st_title, st_desc in steps:
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color: #FFFFFF; border: 1px solid #FDE68A; border-radius: 10px; }"
            )
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(10, 8, 10, 8)
            c_lay.setSpacing(4)
            lt = QLabel(st_title)
            lt.setWordWrap(True)
            lt.setStyleSheet("font-size: 13px; font-weight: bold; color: #B45309; border: none;")
            ld = QLabel(st_desc)
            ld.setWordWrap(True)
            ld.setStyleSheet("font-size: 12px; color: #334155; border: none;")
            c_lay.addWidget(lt)
            c_lay.addWidget(ld)
            body_lay.addWidget(card)

        tip = QLabel(
            "💡 연결 팁: 처음 1번만 USB 선을 꽂고 [USB → 무선 자동 전환]을 누르면, "
            "그다음부터는 선을 뽑아도 [무선 폰 자동 찾아서 연결하기]로 바로 붙습니다.\n\n"
            "⚠️ 원칙: 계정 1개 = 폰 1대 (한 기기에 여러 계정 로그인 금지)"
        )
        tip.setWordWrap(True)
        tip.setStyleSheet(
            "background-color: #FEF3C7; color: #78350F; border: 1px solid #FCD34D; "
            "border-radius: 8px; padding: 8px 10px; font-size: 11px;"
        )
        body_lay.addWidget(tip)
        body_lay.addStretch(1)
        scroll.setWidget(body)
        lay.addWidget(scroll, 1)
        return panel

    def on_toggle_phone_guide(self, checked: bool) -> None:
        self.guide_panel.setVisible(checked)
        self.btn_phone_guide.setText("폰 설정 방법 숨기기 (고정됨)" if checked else "폰 설정 방법 (고정 보기)")

    def _set_auto_status(self, text: str, tone: str = "info") -> None:
        styles = {
            "info": "background-color: #F8FAFC; color: #334155; border: 1px solid #E2E8F0;",
            "ok": "background-color: #ECFDF5; color: #065F46; border: 1px solid #A7F3D0;",
            "warn": "background-color: #FFFBEB; color: #92400E; border: 1px solid #FDE68A;",
        }
        base = styles.get(tone, styles["info"])
        self.lbl_auto_status.setStyleSheet(f"{base} border-radius: 8px; padding: 8px 12px; font-size: 12px;")
        self.lbl_auto_status.setText(text)

    def start_auto_connect_async(self, silent_if_none: bool = True) -> None:
        """앱 시작 시 또는 버튼 클릭 시 UI 멈춤 없이 무선 폰을 자동 탐지·연결합니다."""
        if self._auto_thread and self._auto_thread.isRunning():
            return
        self.btn_auto_wireless.setEnabled(False)
        self.btn_auto_wireless.setText("같은 와이파이에서 폰 찾는 중...")
        self._set_auto_status("같은 와이파이의 페어링된 무선 폰과 이전 연결 기기를 자동으로 찾고 있습니다...", "info")

        t = AutoWirelessThread(dry_run=self.adb.dry_run, parent=self)
        t.done_signal.connect(lambda ok, eps, msg: self._on_auto_connect_done(ok, eps, msg, silent_if_none))
        t.finished.connect(t.deleteLater)
        t.finished.connect(lambda: setattr(self, "_auto_thread", None))  # 지워진 작업을 다시 묻지 않게 비운다
        self._auto_thread = t
        t.start()

    def _on_auto_connect_done(
        self,
        ok: bool,
        connected: list[str],
        msg: str,
        silent_if_none: bool,
    ) -> None:
        self.btn_auto_wireless.setEnabled(True)
        self.btn_auto_wireless.setText("무선 폰 자동 찾아서 연결하기")
        self.refresh_devices()
        if ok:
            self._set_auto_status(msg, "ok")
        elif not silent_if_none:
            self._set_auto_status(msg, "warn")
        else:
            self._set_auto_status(msg, "info")

    def on_auto_wireless_clicked(self) -> None:
        self.start_auto_connect_async(silent_if_none=False)

    def on_qr_pair_clicked(self) -> None:
        dlg = QrPairDialog(dry_run=self.adb.dry_run, parent=self)
        dlg.exec()
        self.refresh_adb_status()
        self.refresh_devices()
        if dlg.ok:
            self._set_auto_status(dlg.status.text(), "ok")

    def on_find_usb_clicked(self) -> None:
        self.refresh_devices()
        live = [
            d for d in self.adb.list_devices_sorted()
            if d.state == "device" and ":" not in d.serial and not d.serial.startswith("emulator-")
        ]
        if live:
            names = ", ".join(f"{d.model or d.serial}({d.serial})" for d in live)
            self._set_auto_status(f"USB 폰 {len(live)}대 찾음: {names}", "ok")
        else:
            self._set_auto_status(
                "USB로 연결된 폰이 보이지 않습니다. 선을 다시 꽂고 폰 화면에서 [USB 디버깅 허용]을 눌러 주세요.",
                "warn",
            )

    def on_usb_to_wireless_clicked(self) -> None:
        if self._usb_thread and self._usb_thread.isRunning():
            return
        live_usb = [
            d for d in self.adb.list_devices_sorted()
            if d.state == "device" and ":" not in d.serial and not d.serial.startswith("emulator-")
        ]
        if not live_usb:
            self._set_auto_status(
                "먼저 USB 선으로 폰을 PC에 꽂아 주세요. USB 폰이 확인되면 무선으로 자동 전환합니다.",
                "warn",
            )
            return

        target = live_usb[0]
        self.btn_usb_to_wifi.setEnabled(False)
        self.btn_usb_to_wifi.setText("무선 전환 중...")
        self._set_auto_status(f"{target.model or target.serial} 폰을 무선(Wi-Fi) 모드로 전환하고 있습니다...", "info")

        t = UsbToWirelessThread(serial=target.serial, dry_run=self.adb.dry_run, parent=self)
        t.done_signal.connect(self._on_usb_to_wireless_done)
        t.finished.connect(t.deleteLater)
        t.finished.connect(lambda: setattr(self, "_usb_thread", None))  # 지워진 작업을 다시 묻지 않게 비운다
        self._usb_thread = t
        t.start()

    def _on_usb_to_wireless_done(self, ok: bool, endpoint: str, msg: str) -> None:
        self.btn_usb_to_wifi.setEnabled(True)
        self.btn_usb_to_wifi.setText("USB → 무선 자동 전환")
        self.refresh_devices()
        self._set_auto_status(msg, "ok" if ok else "warn")

    def on_toggle_auto_connect(self, checked: bool) -> None:
        set_auto_connect_wireless(checked)

    def refresh_adb_status(self) -> None:
        p = self.adb.refresh_adb_path()
        if p:
            ver = self.adb.get_version()
            self.lbl_adb_status.setText(f"ADB 준비 완료: {ver} | {p}")
        else:
            self.lbl_adb_status.setText("ADB가 설치되지 않았습니다. 오른쪽 [원클릭 ADB 설치/재탐지]를 눌러 주세요.")

    def on_install_adb(self) -> None:
        self.refresh_adb_status()
        if self.adb.adb_path and self.adb.adb_path.exists():
            QMessageBox.information(self, "ADB 확인", f"이미 ADB가 준비되어 있습니다.\n{self.adb.adb_path}")
            self.refresh_devices()
            return
        ok, msg = download_platform_tools()
        self.refresh_adb_status()
        if ok:
            QMessageBox.information(self, "설치 완료", msg)
            self.refresh_devices()
        else:
            QMessageBox.warning(self, "설치 실패", msg)

    def on_toggle_dry_run(self, checked: bool) -> None:
        self.adb.dry_run = checked
        self.refresh_devices()

    def on_show_guide(self) -> None:
        self.btn_phone_guide.setChecked(not self.btn_phone_guide.isChecked())

    def on_pair_wireless(self) -> None:
        addr = self.ed_pair_addr.text().strip()
        code = self.ed_pair_code.text().strip()
        if not addr or not code:
            QMessageBox.warning(self, "입력 필요", "페어링 IP:포트와 6자리 코드를 모두 입력해 주세요.")
            return
        ok, msg = self.adb.pair_wireless(addr, code)
        if ok:
            self._set_auto_status("무선 페어링 완료! 이제 [무선 폰 자동 찾아서 연결하기]를 누르면 자동 연결됩니다.", "ok")
        QMessageBox.information(self, "무선 페어링 결과", msg if ok else f"실패: {msg}")

    def on_connect_wireless(self) -> None:
        addr = self.ed_conn_addr.text().strip()
        if not addr:
            QMessageBox.warning(self, "입력 필요", "연결할 폰의 IP:포트를 입력해 주세요.")
            return
        ok, msg = self.adb.connect_wireless(addr)
        QMessageBox.information(self, "무선 연결 결과", msg if ok else f"실패: {msg}")
        self.refresh_devices()

    def refresh_devices(self) -> None:
        live = self.adb.list_devices_sorted()
        live_by_serial = {d.serial: d for d in live}
        all_serials = list(dict.fromkeys([d.serial for d in live] + list(self.devices_map.keys())))

        real_count = sum(
            1 for d in live if d.state == "device" and not d.serial.startswith("emulator-")
        )
        ghost_count = sum(1 for d in live if AdbManager.is_ghost_emulator(d))
        summary = f"실물 연결 폰: {real_count}대 (맨 위 표시)"
        if ghost_count:
            summary += f" · 꺼진 에뮬레이터 {ghost_count}개는 아래로 내렸습니다(무시해도 됨)"
        self.lbl_list_summary.setText(summary)

        self.table.setRowCount(0)
        for serial in all_serials:
            d = live_by_serial.get(serial)
            m = self.devices_map.get(serial, {})
            row = self.table.rowCount()
            self.table.insertRow(row)

            if d and AdbManager.is_ghost_emulator(d):
                conn_type = "에뮬레이터"
            else:
                conn_type = d.connection_type if d else ("무선(Wi-Fi)" if ":" in serial else "저장됨(미연결)")
            if d is None:
                state_txt = "미연결"
            elif AdbManager.is_ghost_emulator(d):
                state_txt = "꺼진 에뮬레이터 (무시해도 됨)"
            elif d.state == "device":
                state_txt = f"연결됨 ({d.model})" if d.model else "연결됨"
            elif d.state == "unauthorized":
                state_txt = "폰 화면에서 [허용] 눌러주세요"
            else:
                state_txt = f"{d.state} ({d.model})" if d.model else d.state

            vals = [
                serial,
                conn_type,
                state_txt,
                m.get("account", ""),
                m.get("topic", ""),
                m.get("step", "1단계: 새 계정 쿠키 작업 (2~3일)"),
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, col, item)

        self.devices_updated.emit()

    def on_select_row(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        serial = self.table.item(rows[0].row(), 0).text()
        m = self.devices_map.get(serial, {})
        self.ed_serial.setText(serial)
        self.ed_account.setText(m.get("account", ""))
        self.ed_topic.setText(m.get("topic", ""))
        step = m.get("step", "")
        idx = self.cmb_step.findText(step)
        if idx >= 0:
            self.cmb_step.setCurrentIndex(idx)
        self.ed_pin.setText(m.get("phone_pin", ""))
        self.ed_memo.setText(m.get("memo", ""))

    def on_save_mapping(self) -> None:
        serial = self.ed_serial.text().strip()
        if not serial:
            QMessageBox.warning(self, "기기 번호 필요", "기기 번호를 선택하거나 입력해 주세요.")
            return
        account = self.ed_account.text().strip()
        # 계정 1개 = 폰 1대 중복 체크
        if account:
            for other_serial, info in self.devices_map.items():
                if other_serial != serial and info.get("account", "").strip().lower() == account.lower():
                    QMessageBox.warning(
                        self,
                        "계정 중복 경고 (연좌제 방지)",
                        f"'{account}' 계정은 이미 다른 폰({other_serial})에 배정되어 있습니다.\n"
                        "책 7장 원칙상 계정 1개에는 폰 1대만 연결해야 합니다.",
                    )
                    return

        self.devices_map[serial] = {
            "account": account,
            "topic": self.ed_topic.text().strip(),
            "step": self.cmb_step.currentText(),
            "phone_pin": self.ed_pin.text().strip(),
            "memo": self.ed_memo.text().strip(),
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        save_devices_map(self.devices_map)
        self.refresh_devices()
        QMessageBox.information(self, "저장 완료", f"{serial} 기기에 '{account or '미지정'}' 매핑을 저장했습니다.")

    def on_delete_mapping(self) -> None:
        serial = self.ed_serial.text().strip()
        if serial in self.devices_map:
            del self.devices_map[serial]
            save_devices_map(self.devices_map)
            self.refresh_devices()

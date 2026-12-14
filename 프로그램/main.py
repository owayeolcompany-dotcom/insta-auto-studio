"""인스타 오토 스튜디오 (Insta Auto Studio) — Windows 데스크톱 자동화 프로그램."""
from __future__ import annotations

import datetime
import sys
import traceback
from pathlib import Path


def _report_startup_error(exc: BaseException) -> None:
    """pythonw.exe 등 콘솔 없는 환경에서도 시작 오류를 로그 파일과 메시지 창으로 알린다."""
    base_dir = Path(__file__).resolve().parent
    log_path = base_dir / "logs" / "startup_error.log"
    detail = traceback.format_exc()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = f"[{stamp}] {type(exc).__name__}: {exc}\n{detail}\n{'-' * 60}\n"
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(entry)
    except OSError as log_err:
        sys.stderr.write(f"startup_error.log 기록 실패({log_path}): {log_err}\n")
        log_path = base_dir / "startup_error.log"
        try:
            with log_path.open("a", encoding="utf-8") as f:
                f.write(entry)
        except OSError as fallback_err:
            sys.stderr.write(f"startup_error.log 대체 기록 실패({log_path}): {fallback_err}\n")

    if sys.platform == "win32":
        try:
            import ctypes

            msg = (
                "인스타 오토 스튜디오를 시작하는 중 오류가 발생했습니다.\n\n"
                f"오류 내용: {type(exc).__name__}: {exc}\n\n"
                f"자세한 기록: {log_path}"
            )
            ctypes.windll.user32.MessageBoxW(0, msg, "인스타 오토 스튜디오 실행 오류", 0x10)
        except Exception as ui_err:
            sys.stderr.write(f"오류 안내 창 표시 실패: {ui_err}\n")


try:
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QFont, QIcon, QPixmap
    from PySide6.QtWidgets import (
        QApplication,
        QButtonGroup,
        QFrame,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QPushButton,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )

    import app_paths
    import version
    from core.settings_manager import load_app_settings
    from core.updater import UpdateCheckResult, load_update_settings
    from ui.folder_opener import open_folder_in_ui
    from ui.home_page import HomePage
    from ui.tab_content import ContentTab
    from ui.content_workspace import ContentWorkspace
    from ui.tab_formats import FormatTab
    from ui.tab_cookie import CookieTab
    from ui.tab_dashboard import DashboardTab
    from ui.tab_devices import DevicesTab
    from ui.tab_reels import ReelsTab
    from ui.tab_scheduler import SchedulerTab
    from ui.tab_settings import SettingsTab
    from ui.tab_upload import UploadTab
    from ui.theme import APP_QSS
    from ui.topic_recommender_widget import TopicRecommendationPanel
    from ui.update_dialog import UpdateCheckThread, UpdateDialog
except Exception as _import_exc:
    _report_startup_error(_import_exc)
    raise SystemExit(1)


DARK_QSS = APP_QSS


class InstaAutoStudioMainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{app_paths.APP_TITLE} v{version.APP_VERSION}")
        self.resize(1280, 860)
        icon_path = app_paths.APP_ICON_ICO if app_paths.APP_ICON_ICO.exists() else app_paths.APP_ICON_PNG
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        self._bg_update_thread: UpdateCheckThread | None = None
        self._nav_buttons: dict[str, QPushButton] = {}
        self._page_map: dict[str, QWidget] = {}

        central = QWidget()
        root_layout = QHBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. 좌측 다크 네이비 사이드바
        sidebar = self._build_sidebar()
        root_layout.addWidget(sidebar)

        # 2. 중앙/우측 넓은 작업 영역 (QStackedWidget)
        self.stack = QStackedWidget()
        self.tabs = self.stack  # 하위 호환 별칭

        self.home_page = HomePage()
        self.topic_panel = TopicRecommendationPanel()
        self.tab_content = ContentTab(topic_panel=self.topic_panel)
        self.content_page = self._build_content_page()
        self.tab_reels = ReelsTab()
        self.format_tab = FormatTab()
        self.tab_cookie = CookieTab()
        self.tab_upload = UploadTab()
        self.tab_scheduler = SchedulerTab()
        self.tab_devices = DevicesTab()
        self.tab_dashboard = DashboardTab()
        self.tab_settings = SettingsTab()
        from ui.four_pack import FourDialog
        self.four=FourDialog(self)

        pages = [
            ("home", self.home_page, False),
            ("content", self.content_page, True),
            ("reels", self.tab_reels, True),
            ("cookie", self.tab_cookie, True),
            ("upload", self.tab_upload, True),
            ("scheduler", self.tab_scheduler, True),
            ("devices", self.tab_devices, True),
            ("dashboard", self.tab_dashboard, True),
            ("settings", self.tab_settings, True),
            ("formats", self.format_tab, True),
        ]
        for key, widget, wrap_pad in pages:
            page_widget = self._wrap_page(widget) if wrap_pad else widget
            self._page_map[key] = page_widget
            self.stack.addWidget(page_widget)

        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage(
            f"{app_paths.APP_NAME} v{version.APP_VERSION} | 작업 폴더: {app_paths.DATA_ROOT}"
        )

        # 3. 페이지·위젯 간 실시간 동기화
        self.wire_content(self.tab_content)
        self.format_tab.connect_topics(self.topic_panel)
        self.topic_panel.refresh_started.connect(self.home_page.set_refresh_loading)
        self.topic_panel.recommendations_updated.connect(self.home_page.update_topics)
        self.topic_panel.search_finished.connect(self.home_page.update_search_results)

        self.home_page.go_page.connect(self.navigate_to)
        self.home_page.oneclick_requested.connect(self._on_home_oneclick)
        self.home_page.topic_create_requested.connect(self._on_topic_create_requested)
        self.home_page.search_requested.connect(lambda *a:self.topic_panel.run_search(*a))
        self.home_page.reset_search_requested.connect(lambda *a:self.topic_panel.reset_to_recommendations(*a))
        self.home_page.refresh_requested.connect(lambda *a:self.topic_panel.refresh_recommendations(*a))

        self.tab_devices.devices_updated.connect(self.tab_cookie.refresh_device_list)
        self.tab_devices.devices_updated.connect(self.tab_upload.refresh_lists)
        self.tab_devices.devices_updated.connect(self.tab_scheduler.refresh_devices)
        self.tab_devices.devices_updated.connect(self.home_page.refresh_summary)

        self.tab_scheduler.carousel_generated.connect(lambda _: self.tab_upload.refresh_lists())

        self.tab_settings.ai_settings_changed.connect(self.tab_scheduler.refresh_default_image_style)
        self.tab_settings.ai_settings_changed.connect(self.home_page.refresh_summary)
        self.tab_settings.topic_refresh_requested.connect(lambda:self.topic_panel.refresh_recommendations())

        self.navigate_to("home")

        if "--check-formats" in sys.argv or "--formats" in sys.argv:
            self.navigate_to("formats")
            return
        # 4. 시작 시 백그라운드 소재 추천 및 업데이트 확인
        app_cfg = load_app_settings()
        if app_cfg.get("topic", {}).get("auto_recommend_on_start", True):
            QTimer.singleShot(200, lambda:self.topic_panel.refresh_recommendations())
        else:
            self.topic_panel.lbl_status.setText(
                "자동 추천 꺼짐 — [새로 추천 받기] 또는 [연결 · 설정]에서 켤 수 있습니다."
            )
            self.home_page.lbl_topic_val.setText("자동 추천 꺼짐")
        if app_cfg.get("wireless", {}).get("auto_connect_on_start", True):
            QTimer.singleShot(400, lambda: self.tab_devices.start_auto_connect_async(silent_if_none=True))
        QTimer.singleShot(1500, self._start_background_update_check)

    def closeEvent(self, event) -> None:  # noqa: N802
        """창을 닫을 때 진행 중인 릴스 작업(코덱스/FFmpeg 자식 프로세스 포함)을 안전하게 취소·대기한다."""
        pending = [*self.tab_settings._test_threads.values(), *self.tab_settings._tool_threads.values()]
        for th in pending:
            try:
                if th.isRunning():
                    self.statusBar().showMessage("연결 확인이 끝나는 대로 종료합니다.")
                    QTimer.singleShot(500, self.close)
                    event.ignore()
                    return
            except RuntimeError:
                continue
        if self.tab_scheduler._batch_worker is not None:
            self.statusBar().showMessage("자동 제작이 끝난 뒤 닫아 주세요.")
            event.ignore()
            return
        if self.content_page.busy():
            self.statusBar().showMessage("소재 검색 또는 제작 중인 탭이 있습니다. 끝난 뒤 닫아 주세요.")
            event.ignore()
            return
        if self.format_tab.busy():
            self.statusBar().showMessage("형식별 제작이 끝나면 창을 닫아 주세요.")
            event.ignore()
            return
        try:
            self.tab_reels.shutdown()
        except Exception as exc:
            sys.stderr.write(f"릴스 작업 종료 처리 실패: {exc}\n")
        super().closeEvent(event)

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(218)

        lay = QVBoxLayout(sidebar)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(6)

        # 앱 브랜드 헤더
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        lbl_logo = QLabel()
        lbl_logo.setFixedSize(36, 36)
        lbl_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if app_paths.APP_ICON_PNG.exists():
            pm = QPixmap(str(app_paths.APP_ICON_PNG)).scaled(
                34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            lbl_logo.setPixmap(pm)
        else:
            lbl_logo.setText("G")
            lbl_logo.setStyleSheet(
                "background-color: #A855F7; color: #FFFFFF; border-radius: 10px; font-weight: bold; font-size: 16px;"
            )
        brand_row.addWidget(lbl_logo)

        brand_txt = QVBoxLayout()
        brand_txt.setSpacing(1)
        lbl_t = QLabel("인스타 오토")
        lbl_t.setObjectName("SidebarTitle")
        lbl_s = QLabel("스튜디오")
        lbl_s.setObjectName("SidebarSub")
        brand_txt.addWidget(lbl_t)
        brand_txt.addWidget(lbl_s)
        brand_row.addLayout(brand_txt, 1)
        lay.addLayout(brand_row)
        lay.addSpacing(12)

        # 메인 네비게이션 메뉴
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)

        # 작업 순서대로 묶은 메뉴: 만들기 → 올리기 → 관리
        main_nav = [
            (None, [("home", "🏠  홈 · 오늘 할 일")]),
            ("① 만들기", [
                ("content", "✨  소재 골라 만들기"),
                ("formats", "▦  한 소재로 4종"),
                ("reels", "🎬  위로 릴스"),
            ]),
            ("② 올리기", [
                ("devices", "📱  폰 연결"),
                ("upload", "📲  자동 업로드"),
                ("scheduler", "🤖  예약 자동 제작"),
            ]),
            ("③ 관리", [
                ("dashboard", "📊  진행 · 수익화"),
                ("cookie", "🍪  쿠키 작업"),
            ]),
        ]
        for group, items in main_nav:
            if group:
                lay.addSpacing(8)
                head = QLabel(group)
                head.setObjectName("SidebarGroup")
                lay.addWidget(head)
            for key, label in items:
                lay.addWidget(self._make_nav_button(key, label))

        lay.addStretch(1)

        # 4종 제작 바로가기(진행 중에는 '진행 보기'로 바뀜). 원클릭은 홈 화면에 있음
        from ui.four_pack import button
        self.btn_four=button(self,self.pack_context)
        self.btn_four.setMinimumHeight(38)
        self.btn_four.setToolTip("지금 보고 있는 소재로 릴스 · 캐러셀 · 단일 게시물 · 스토리를 한 번에 만듭니다")
        lay.addWidget(self.btn_four)
        lay.addSpacing(6)

        div = QFrame()
        div.setObjectName("SidebarDivider")
        div.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(div)
        lay.addSpacing(4)

        # 최하단 고정 분리: 완성 폴더 열기 + 연결 · 설정 + 업데이트
        self.btn_sidebar_open_folder = QPushButton("📂  완성 폴더 열기")
        self.btn_sidebar_open_folder.setObjectName("NavBtn")
        self.btn_sidebar_open_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_sidebar_open_folder.clicked.connect(lambda _chk=False: open_folder_in_ui(None, self))
        lay.addWidget(self.btn_sidebar_open_folder)

        btn_settings = self._make_nav_button("settings", "⚙️  연결 · 설정")
        lay.addWidget(btn_settings)

        self.btn_update = QPushButton(f"🔄 업데이트 확인 · v{version.APP_VERSION}")
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.setStyleSheet(
            "QPushButton { background-color: transparent; color: #94A3B8; border: none; "
            "text-align: left; padding: 6px 12px; font-size: 11px; }"
            "QPushButton:hover { color: #FFFFFF; }"
        )
        self.btn_update.clicked.connect(lambda _chk=False: self.open_update_dialog(None))
        lay.addWidget(self.btn_update)

        return sidebar

    def _make_nav_button(self, key: str, label: str) -> QPushButton:
        btn = QPushButton(label)
        btn.setObjectName("NavBtn")
        btn.setCheckable(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _chk=False, k=key: self.navigate_to(k))
        self._nav_group.addButton(btn)
        self._nav_buttons[key] = btn
        return btn

    def _build_content_page(self) -> QWidget:
        return ContentWorkspace(self,self.tab_content)

    def switch_primary(self,page):
        old=self.topic_panel
        self.tab_content=page
        self.topic_panel=page.topic_panel
        for name,slot in [('refresh_started',self.home_page.set_refresh_loading),
                          ('recommendations_updated',self.home_page.update_topics),
                          ('search_finished',self.home_page.update_search_results)]:
            getattr(old,name).disconnect(slot)
            getattr(self.topic_panel,name).connect(slot)
        self.format_tab.connect_topics(self.topic_panel)
        if self.topic_panel._cached_recommend_result:
            self.home_page.update_topics(self.topic_panel._cached_recommend_result)

    def wire_content(self,page):
        page.topic_panel.create_requested.connect(lambda payload: self.content_page.launch(page,payload))
        page.topic_panel.batch_create_requested.connect(lambda items: self.content_page.launch(page,items,True))
        page.carousel_generated.connect(self._refresh_upload_list)
        page.go_upload_requested.connect(self._on_go_upload_with_folder)
        page.cookie_command_requested.connect(self._on_cookie_command)
        page.upload_command_requested.connect(self._on_upload_command)
        page.scheduler_command_requested.connect(self._on_scheduler_command)
        self.tab_settings.ai_settings_changed.connect(page.refresh_ai_status)
        page.ai_settings_changed.connect(self.tab_settings.reload_ai_settings)

    def _refresh_upload_list(self,_):
        self.tab_upload.refresh_lists()

    @staticmethod
    def _wrap_page(widget: QWidget) -> QWidget:
        wrapper = QWidget()
        lay = QVBoxLayout(wrapper)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(0)
        lay.addWidget(widget)
        return wrapper

    def navigate_to(self, target: str | QWidget) -> None:
        if isinstance(target, str):
            page = self._page_map.get(target)
            if page is not None:
                self.stack.setCurrentWidget(page)
            btn = self._nav_buttons.get(target)
            if btn is not None:
                btn.setChecked(True)
            if target == "home":
                self.home_page.refresh_summary()
            return

        for key, page in self._page_map.items():
            if page is target or widget_contains(page, target):
                self.stack.setCurrentWidget(page)
                btn = self._nav_buttons.get(key)
                if btn is not None:
                    btn.setChecked(True)
                return

    def pack_context(self):
        page=self.stack.currentWidget()
        if page==self._page_map['content']:return self.content_page.currentWidget().pack_context()
        if page==self._page_map['formats']:return self.format_tab.pack_context()
        if page==self._page_map['scheduler']:return self.tab_scheduler.pack_context()
        if page==self._page_map['reels']:return self.tab_reels.pack_context()
        if page==self._page_map['home']:return (self.home_page.ed_home_search.text(),)
        return ('',)

    def _on_home_oneclick(self) -> None:
        res = self.topic_panel._result
        if res and res.items:
            first = res.items[0]
            self._on_topic_create_requested(
                {
                    "cmd_id": first.cmd_id,
                    "title": first.title,
                    "thumbnail_hook": first.thumbnail_hook,
                    "source": first.source,
                    "source_link": first.source_link,
                }
            )
            return
        self.navigate_to("content")

    def _on_topic_create_requested(self, payload: dict) -> None:
        self.navigate_to("content")
        self.content_page.launch(self.content_page.currentWidget(),payload)

    def _on_topic_batch_requested(self, payloads: list) -> None:
        self.navigate_to("content")
        self.content_page.launch(self.content_page.currentWidget(),payloads,True)

    def open_update_dialog(self, initial_result: UpdateCheckResult | None = None) -> None:
        dlg = UpdateDialog(initial_result=initial_result, parent=self)
        dlg.exec()
        self.tab_settings.load_all_settings()

    def _start_background_update_check(self) -> None:
        cfg = load_update_settings()
        if not cfg.get("repo") or not cfg.get("auto_check", True):
            return
        self._bg_update_thread = UpdateCheckThread(settings=cfg, parent=self)
        self._bg_update_thread.finished_result.connect(self._on_bg_update_finished)
        self._bg_update_thread.start()

    def _on_bg_update_finished(self, res: UpdateCheckResult) -> None:
        if res.ok and res.has_update:
            self.btn_update.setText(f"🟢 새 버전 v{res.latest_version} 업데이트!")
            self.btn_update.setStyleSheet(
                "QPushButton { background-color: #15803D; color: #FFFFFF; border-radius: 6px; "
                "text-align: left; padding: 6px 10px; font-size: 11px; font-weight: bold; }"
            )
            self.home_page.set_version_status(f"v{res.latest_version} 업데이트!")
            self.open_update_dialog(initial_result=res)
        elif res.ok:
            self.home_page.set_version_status(f"v{version.APP_VERSION} (최신)")

    def _on_cookie_command(self, payload: dict) -> None:
        self.tab_cookie.run_from_command(payload)
        self.navigate_to("cookie")

    def _on_upload_command(self, payload: dict) -> None:
        self.tab_upload.enqueue_from_command(payload, auto_start=bool(payload.get("folder_path")))
        self.navigate_to("upload")

    def _on_go_upload_with_folder(self, folder_path: str) -> None:
        self.tab_upload.select_folder(folder_path)
        self.navigate_to("upload")

    def _on_scheduler_command(self, _payload: dict) -> None:
        self.tab_scheduler.reload_from_disk()
        self.navigate_to("scheduler")


def widget_contains(parent: QWidget, child: QWidget) -> bool:
    cur: QWidget | None = child
    while cur is not None:
        if cur is parent:
            return True
        cur = cur.parentWidget()
    return False


def _use_system_certificates() -> None:
    """인터넷 접속 때 운영체제 인증서 저장소(윈도우 저장소·맥 키체인)를 쓴다.
    맥의 python.org 파이썬은 자체 인증서가 없어 모든 다운로드·기사 읽기가 «인증서 확인 실패»로 막히기 때문."""
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception as exc:
        sys.stderr.write(f"시스템 인증서 연결 건너뜀: {exc}\n")


def main() -> int:
    _use_system_certificates()
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_paths.APP_ID)

    app_paths.ensure_dirs()
    app = QApplication(sys.argv)
    app.setApplicationName(app_paths.APP_NAME)
    app.setStyle("Fusion")
    app.setFont(QFont("Malgun Gothic", 10))
    app.setStyleSheet(APP_QSS)

    icon_path = app_paths.APP_ICON_ICO if app_paths.APP_ICON_ICO.exists() else app_paths.APP_ICON_PNG
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))

    win = InstaAutoStudioMainWindow()
    if "--check-formats" in sys.argv:
        for idx, size in enumerate((4,12,1,3)):
            win.format_tab.fmt.setCurrentIndex(idx)
            if len(win.format_tab.rows()) != size:
                return 7
        for idx in range(10):
            win.format_tab.group.setCurrentIndex(idx)
            if win.format_tab.ref.count()!=11:
                return 8
        # Startup checks run in QThreads, so normal event processing must continue until close.
        win.show()
        QTimer.singleShot(200, win.close)
        return app.exec()
    if "--formats" in sys.argv:
        win.navigate_to("formats")
    win.show()
    return app.exec()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as _main_exc:
        _report_startup_error(_main_exc)
        raise SystemExit(1)


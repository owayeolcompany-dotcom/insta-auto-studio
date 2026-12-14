"""깃허브 자동 업데이트 확인 및 저장소 설정 대화상자."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

import version
from core.updater import (
    UpdateCheckResult,
    apply_update_and_restart,
    check_for_updates,
    download_and_verify,
    load_update_settings,
    normalize_github_repo,
    save_update_settings,
)


class UpdateCheckThread(QThread):
    finished_result = Signal(object)

    def __init__(self, settings: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self._settings = settings

    def run(self) -> None:
        res = check_for_updates(settings=self._settings, timeout=10)
        self.finished_result.emit(res)


class UpdateDownloadThread(QThread):
    progress_changed = Signal(int, int)
    finished_download = Signal(bool, object, str)

    def __init__(self, result: UpdateCheckResult, token: str = "", parent=None) -> None:
        super().__init__(parent)
        self._result = result
        self._token = token

    def run(self) -> None:
        ok, path, msg = download_and_verify(
            self._result,
            token=self._token,
            progress_cb=lambda cur, tot: self.progress_changed.emit(cur, tot),
            timeout=120,
        )
        self.finished_download.emit(ok, path, msg)


class UpdateDialog(QDialog):
    """업데이트 확인, 깃허브 저장소 설정, 원클릭 자동 업데이트 창."""

    def __init__(self, initial_result: Optional[UpdateCheckResult] = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("업데이트 확인 / 깃허브 설정")
        self.resize(560, 480)
        self._latest_result: Optional[UpdateCheckResult] = initial_result
        self._check_thread: Optional[UpdateCheckThread] = None
        self._dl_thread: Optional[UpdateDownloadThread] = None

        cfg = load_update_settings()

        root = QVBoxLayout(self)
        root.setSpacing(10)

        # 1. 현재 버전 & 깃허브 저장소 설정
        cfg_box = QGroupBox("깃허브 자동 업데이트 설정")
        form = QFormLayout(cfg_box)

        self.lbl_version = QLabel(f"v{version.APP_VERSION}")
        self.lbl_version.setStyleSheet("font-weight: bold; color: #4F46E5;")
        form.addRow("현재 설치 버전:", self.lbl_version)

        self.edit_repo = QLineEdit(cfg.get("repo", ""))
        self.edit_repo.setPlaceholderText("예: username/insta-auto-studio 또는 https://github.com/...")
        form.addRow("깃허브 저장소 주소:", self.edit_repo)

        self.edit_token = QLineEdit(cfg.get("token", ""))
        self.edit_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit_token.setPlaceholderText("비공개 저장소일 때만 입력 (공개 저장소는 비워 두세요)")
        form.addRow("선택 토큰 (비공개용):", self.edit_token)

        self.chk_auto = QCheckBox("프로그램 시작 시 새 버전 자동 확인")
        self.chk_auto.setChecked(bool(cfg.get("auto_check", True)))
        form.addRow("", self.chk_auto)

        btn_row = QHBoxLayout()
        self.btn_save = QPushButton("설정 저장")
        self.btn_check = QPushButton("지금 업데이트 확인")
        self.btn_check.setStyleSheet("background-color: #2563EB; color: #FFFFFF; font-weight: bold;")
        btn_row.addWidget(self.btn_save)
        btn_row.addWidget(self.btn_check)
        btn_row.addStretch(1)
        form.addRow("", btn_row)
        root.addWidget(cfg_box)

        # 2. 업데이트 상태 및 변경 내역
        res_box = QGroupBox("최신 버전 확인 결과")
        res_layout = QVBoxLayout(res_box)

        self.lbl_status = QLabel("저장소 주소를 입력한 뒤 [지금 업데이트 확인]을 눌러 주세요.")
        self.lbl_status.setWordWrap(True)
        res_layout.addWidget(self.lbl_status)

        self.txt_notes = QTextEdit()
        self.txt_notes.setReadOnly(True)
        self.txt_notes.setPlaceholderText("새 버전 변경 내역이 여기에 표시됩니다.")
        res_layout.addWidget(self.txt_notes, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        res_layout.addWidget(self.progress)

        act_row = QHBoxLayout()
        self.btn_apply = QPushButton("지금 자동 업데이트")
        self.btn_apply.setStyleSheet("background-color: #16A34A; color: #FFFFFF; font-weight: bold;")
        self.btn_apply.setEnabled(False)
        self.btn_close = QPushButton("나중에")
        act_row.addWidget(self.btn_apply)
        act_row.addStretch(1)
        act_row.addWidget(self.btn_close)
        res_layout.addLayout(act_row)

        root.addWidget(res_box, 1)

        self.btn_save.clicked.connect(self._on_save)
        self.btn_check.clicked.connect(self._on_check)
        self.btn_apply.clicked.connect(self._on_apply)
        self.btn_close.clicked.connect(self.reject)

        if isinstance(initial_result, UpdateCheckResult):
            self._apply_check_result(initial_result)

    def _save_current_inputs(self) -> dict:
        repo_raw = self.edit_repo.text().strip()
        normalized = normalize_github_repo(repo_raw)
        if repo_raw and not normalized:
            QMessageBox.warning(
                self,
                "저장소 주소 확인",
                "깃허브 저장소 주소는 '아이디/저장소이름' 또는 깃허브 URL 형식으로 입력해 주세요.",
            )
        else:
            if normalized:
                self.edit_repo.setText(normalized)
        return save_update_settings(
            repo=normalized or repo_raw,
            token=self.edit_token.text(),
            auto_check=self.chk_auto.isChecked(),
        )

    def _on_save(self) -> None:
        cfg = self._save_current_inputs()
        if cfg["repo"]:
            self.lbl_status.setText(f"저장소 설정이 저장되었습니다: {cfg['repo']}")
        else:
            self.lbl_status.setText("설정이 저장되었습니다. (깃허브 저장소 미설정)")

    def _on_check(self) -> None:
        cfg = self._save_current_inputs()
        if not cfg["repo"]:
            self.lbl_status.setText("먼저 깃허브 저장소 주소를 입력해 주세요.")
            return
        self.btn_check.setEnabled(False)
        self.btn_apply.setEnabled(False)
        self.lbl_status.setText("깃허브에서 최신 버전을 확인하고 있습니다...")
        self._check_thread = UpdateCheckThread(settings=cfg, parent=self)
        self._check_thread.finished_result.connect(self._on_check_finished)
        self._check_thread.start()

    def _on_check_finished(self, res: UpdateCheckResult) -> None:
        self.btn_check.setEnabled(True)
        self._apply_check_result(res)

    def _apply_check_result(self, res: UpdateCheckResult) -> None:
        self._latest_result = res
        if not res.ok:
            self.lbl_status.setText(res.error or "업데이트 확인에 실패했습니다.")
            self.btn_apply.setEnabled(False)
            return

        if res.has_update:
            self.lbl_status.setText(
                f"새 버전 v{res.latest_version} 이(가) 있습니다! (현재: v{res.current_version})"
            )
            self.txt_notes.setPlainText(res.release_notes or f"{res.release_name} 릴리즈가 준비되었습니다.")
            self.btn_apply.setEnabled(bool(res.asset_url))
            if not res.asset_url:
                self.lbl_status.setText(
                    f"새 버전 v{res.latest_version} 이(가) 있지만 설치 파일(.exe/.zip)이 첨부되어 있지 않습니다."
                )
        else:
            self.lbl_status.setText(f"현재 최신 버전(v{res.current_version})을 사용 중입니다.")
            self.txt_notes.setPlainText(res.release_notes or "최신 상태입니다.")
            self.btn_apply.setEnabled(False)

    def _on_apply(self) -> None:
        if not self._latest_result or not self._latest_result.has_update:
            return
        cfg = load_update_settings()
        self.btn_apply.setEnabled(False)
        self.btn_check.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.lbl_status.setText(f"새 버전 파일({self._latest_result.asset_name})을 내려받는 중...")

        self._dl_thread = UpdateDownloadThread(self._latest_result, token=cfg.get("token", ""), parent=self)
        self._dl_thread.progress_changed.connect(self._on_dl_progress)
        self._dl_thread.finished_download.connect(self._on_dl_finished)
        self._dl_thread.start()

    def _on_dl_progress(self, current: int, total: int) -> None:
        if total > 0:
            pct = min(100, int(current * 100 / total))
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)
        else:
            self.progress.setRange(0, 0)

    def _on_dl_finished(self, ok: bool, path: Optional[Path], msg: str) -> None:
        if not ok or path is None:
            self.btn_apply.setEnabled(True)
            self.btn_check.setEnabled(True)
            self.progress.setVisible(False)
            self.lbl_status.setText(msg)
            QMessageBox.warning(self, "업데이트 실패", msg)
            return

        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.lbl_status.setText("무결성 검증 완료! 업데이트를 적용합니다...")

        ok_apply, apply_msg, should_exit = apply_update_and_restart(path)
        if not ok_apply:
            self.btn_apply.setEnabled(True)
            self.btn_check.setEnabled(True)
            self.lbl_status.setText(apply_msg)
            QMessageBox.warning(self, "업데이트 적용 실패", apply_msg)
            return

        if should_exit:
            QMessageBox.information(self, "업데이트 시작", apply_msg)
            self.accept()
            app = QApplication.instance()
            if app is not None:
                app.quit()

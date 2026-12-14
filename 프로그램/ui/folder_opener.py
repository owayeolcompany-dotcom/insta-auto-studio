"""완성 폴더(결과물) 경로 해석 및 Qt 공식 QDesktopServices 기반 폴더 열기 헬퍼."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QWidget

import app_paths


def output_dir() -> Path:
    """전체 결과물 기본 폴더(OUTPUT_DIR)를 생성·보장하고 Path를 반환합니다."""
    app_paths.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    return app_paths.OUTPUT_DIR


def resolve_target_folder(path: str | Path | None = None) -> Path:
    """지정 폴더(또는 방금 생성한 폴더)가 존재하면 그 경로를, 없으면 전체 결과물 폴더를 반환합니다."""
    if path:
        cand = Path(str(path).strip())
        if str(cand) and cand.exists():
            return cand if cand.is_dir() else cand.parent
    return output_dir()


def open_folder_in_ui(path: str | Path | None = None, parent: QWidget | None = None) -> bool:
    """사용자가 GUI에서 버튼을 눌렀을 때 대상 완성 폴더를 탐색기로 엽니다."""
    target = resolve_target_folder(path)
    target.mkdir(parents=True, exist_ok=True)
    ok = QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
    if not ok and parent is not None:
        QMessageBox.warning(parent, "폴더 열기 실패", f"폴더를 열지 못했습니다:\n{target}")
    return ok

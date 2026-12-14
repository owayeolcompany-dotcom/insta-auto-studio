"""프로그램 기준 경로 및 인스타 오토 스튜디오 작업 폴더 경로 관리.

일반 Python 실행과 PyInstaller 단독 .exe 실행(sys.frozen) 모두를 지원합니다.
단독 실행 시 사용자 설정·진행상태·기록·생성 캐러셀은 %LOCALAPPDATA%\\InstaAutoStudio에
보존되어, 프로그램 업데이트(.exe/.zip 덮어쓰기) 시에도 데이터가 지워지지 않습니다.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

APP_NAME = "인스타 오토 스튜디오"
APP_TITLE = "인스타 오토 스튜디오 (Insta Auto Studio)"
APP_ID = "InstaAutoStudio.App.1"

IS_FROZEN = bool(getattr(sys, "frozen", False))

if IS_FROZEN:
    EXE_DIR = Path(sys.executable).resolve().parent
    BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", str(EXE_DIR))).resolve()
    PROGRAM_DIR = EXE_DIR
    if (EXE_DIR / "portable.flag").exists():
        DATA_ROOT = EXE_DIR / "data"
    else:
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        DATA_ROOT = Path(local_app) / "InstaAutoStudio"
    ROOT_DIR = DATA_ROOT
else:
    EXE_DIR = Path(__file__).resolve().parent
    BUNDLE_DIR = EXE_DIR
    PROGRAM_DIR = EXE_DIR
    ROOT_DIR = PROGRAM_DIR.parent  # C:\...\인스타
    DATA_ROOT = ROOT_DIR


def _resolve_bundled_path(*parts: str) -> Path:
    """번들(_MEIPASS) 또는 실행 폴더에서 읽기 전용 리소스 경로를 찾습니다."""
    cand_bundle = BUNDLE_DIR.joinpath(*parts)
    if cand_bundle.exists():
        return cand_bundle
    cand_exe = EXE_DIR.joinpath(*parts)
    if cand_exe.exists():
        return cand_exe
    return cand_bundle


ASSETS_DIR = _resolve_bundled_path("assets")
APP_ICON_ICO = ASSETS_DIR / "app_icon.ico"
APP_ICON_PNG = ASSETS_DIR / "app_icon.png"

BIN_DIR = DATA_ROOT / "bin" if IS_FROZEN else PROGRAM_DIR / "bin"
PLATFORM_TOOLS_DIR = BIN_DIR / "platform-tools"
ADB_NAME = "adb.exe" if sys.platform == "win32" else "adb"  # 맥·리눅스는 확장자 없음
LOCAL_ADB_EXE = _resolve_bundled_path("bin", "platform-tools", ADB_NAME)
if not LOCAL_ADB_EXE.exists():
    LOCAL_ADB_EXE = PLATFORM_TOOLS_DIR / ADB_NAME

CONFIG_DIR = (DATA_ROOT / "config") if IS_FROZEN else (PROGRAM_DIR / "config")
LOG_DIR = CONFIG_DIR / "logs"
CAPTURE_DIR = CONFIG_DIR / "captures"

DEVICES_JSON = CONFIG_DIR / "devices.json"
TOUCH_ZONES_JSON = CONFIG_DIR / "touch_zones.json"
SCHEDULES_JSON = CONFIG_DIR / "schedules.json"
MATERIAL_TESTS_JSON = CONFIG_DIR / "material_tests.json"
MONETIZATION_JSON = CONFIG_DIR / "monetization.json"
AI_SETTINGS_JSON = CONFIG_DIR / "ai_settings.json"
CONNECTORS_JSON = CONFIG_DIR / "connectors.json"
UPDATE_SETTINGS_JSON = CONFIG_DIR / "update_settings.json"
APP_SETTINGS_JSON = CONFIG_DIR / "app_settings.json"

COMMANDS_DIR = _resolve_bundled_path("03_명령문") if IS_FROZEN else (ROOT_DIR / "03_명령문")
PROGRESS_DIR = DATA_ROOT / "04_진행"
CHECKLIST_DIR = DATA_ROOT / "05_체크리스트"
RECORD_DIR = DATA_ROOT / "06_기록"

PROGRESS_JSON = PROGRESS_DIR / "진행상태.json"
CHECKLIST_MD = CHECKLIST_DIR / "체크리스트.md"
USED_TOPICS_MD = RECORD_DIR / "사용한_소재.md"
UPLOAD_LOG_MD = RECORD_DIR / "업로드_기록.md"
OUTPUT_DIR = DATA_ROOT / "결과물"


def ensure_dirs() -> None:
    """프로그램 실행에 필요한 설정·로그·결과물 폴더와 기본 파일을 생성합니다."""
    for d in (
        BIN_DIR,
        CONFIG_DIR,
        LOG_DIR,
        CAPTURE_DIR,
        PROGRESS_DIR,
        CHECKLIST_DIR,
        RECORD_DIR,
        OUTPUT_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)

    # 단독 실행 시 번들에 포함된 기본 체크리스트가 있으면 사용자 폴더로 최초 1회 복사
    if IS_FROZEN and not CHECKLIST_MD.exists():
        bundled_cl = _resolve_bundled_path("05_체크리스트", "체크리스트.md")
        if bundled_cl.exists():
            shutil.copy2(bundled_cl, CHECKLIST_MD)

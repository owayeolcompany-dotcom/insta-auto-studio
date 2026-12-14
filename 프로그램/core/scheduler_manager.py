"""매일 정해진 시간 자동화 스케줄러 — 책 8장(명령 08) 및 정시 고정 방지 흔들기 적용."""
from __future__ import annotations

import random
import sys
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import app_paths
from core.process_utils import run_hidden
from core.storage import load_json, save_json


@dataclass
class ScheduleItem:
    id: str
    enabled: bool
    task_type: str  # "자동 제작" (레거시 호환 포함)
    serial: str
    account: str
    base_time: str  # "HH:MM"
    jitter_minutes: int = 7  # 앞뒤 3~10분 흔들기
    duration_minutes: int = 15  # 레거시 호환용
    last_run_date: str = ""
    next_effective_time: str = ""  # 오늘 적용된 흔들린 시각 "HH:MM:SS"
    memo: str = ""
    mode_type: str = "자동 추천 혼합"
    category: str = "전체"
    keyword: str = ""
    count: int = 3
    fetch_images: bool = True
    image_style: str = "photo"
    channel_key: str = ""
    custom_style_prompt: str = ""


def compute_jittered_time(base_hhmm: str, jitter_min: int = 7) -> str:
    """정시·5분 단위 고정 방지를 위해 지정 시각 앞뒤 3~10분 + 1~59초를 흔듭니다."""
    try:
        hh, mm = map(int, base_hhmm.split(":"))
    except Exception:
        hh, mm = 8, 0
    j = max(3, min(10, int(jitter_min)))
    delta_min = random.choice([-1, 1]) * random.randint(3, j)
    sec = random.randint(1, 59)
    base_dt = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
    eff = base_dt + timedelta(minutes=delta_min, seconds=sec)
    # 5분 단위 정각에 우연히 걸리면 1~2분 더 비틀기
    if eff.minute % 5 == 0:
        eff += timedelta(minutes=random.choice([1, 2]))
    # 00:02 같은 시각을 앞으로 흔들면 전날 23:5x가 되어 하루 늦게 돌고, 23:58을 뒤로 흔들면 다음날로 넘어간다.
    # 같은 날짜 안에 머물도록 반대 방향으로 흔든다.
    if eff.date() != base_dt.date():
        eff = base_dt - (eff - base_dt)
        if eff.date() != base_dt.date():
            eff = base_dt
    return eff.strftime("%H:%M:%S")


def load_schedules() -> list[ScheduleItem]:
    raw = load_json(app_paths.SCHEDULES_JSON, [])
    items: list[ScheduleItem] = []
    for row in raw:
        try:
            items.append(ScheduleItem(**row))
        except Exception:
            continue
    return items


def save_schedules(items: list[ScheduleItem]) -> None:
    save_json(app_paths.SCHEDULES_JSON, [asdict(it) for it in items])


def create_schedule(
    task_type: str,
    serial: str,
    account: str,
    base_time: str,
    jitter_minutes: int = 7,
    duration_minutes: int = 15,
    memo: str = "",
    mode_type: str = "자동 추천 혼합",
    category: str = "전체",
    keyword: str = "",
    count: int = 3,
    fetch_images: bool = True,
    image_style: str = "photo",
    custom_style_prompt: str = "",
    channel_key: str = "",
) -> ScheduleItem:
    eff = compute_jittered_time(base_time, jitter_minutes)
    return ScheduleItem(
        id=uuid.uuid4().hex[:8],
        enabled=True,
        task_type=task_type,
        serial=serial,
        account=account,
        base_time=base_time,
        jitter_minutes=max(3, min(10, jitter_minutes)),
        duration_minutes=duration_minutes,
        last_run_date="",
        next_effective_time=eff,
        memo=memo,
        mode_type=mode_type,
        category=category,
        keyword=keyword,
        count=max(1, min(20, int(count))),
        fetch_images=bool(fetch_images),
        image_style=(image_style or "photo").strip() or "photo",
        channel_key=channel_key,
        custom_style_prompt=(custom_style_prompt or "").strip(),
    )


def register_windows_autostart_task() -> tuple[bool, str]:
    """Windows 작업 스케줄러에 프로그램 자동 시작/대기 작업을 등록합니다."""
    if sys.platform != "win32":
        return False, "자동 시작 등록은 윈도우에서만 됩니다(맥은 «시스템 설정 → 일반 → 로그인 항목»에 실행하기.command 를 넣어 주세요)."
    if app_paths.IS_FROZEN:
        target_path = Path(sys.executable).resolve()
        if not target_path.exists():
            return False, f"실행 파일을 찾을 수 없습니다: {target_path}"
        task_run = f'"{target_path}"'
    else:
        py_exe = Path(sys.executable).resolve()
        pyw_exe = py_exe.with_name("pythonw.exe")
        runner = pyw_exe if pyw_exe.exists() else py_exe
        main_py = app_paths.PROGRAM_DIR / "main.py"
        if not runner.exists() or not main_py.exists():
            return False, f"실행 파일을 찾을 수 없습니다: {main_py}"
        task_run = f'"{runner}" "{main_py}"'
    cmd = [
        "schtasks",
        "/Create",
        "/TN",
        "InstaAutoStudio",
        "/TR",
        task_run,
        "/SC",
        "ONLOGON",
        "/F",
    ]
    try:
        proc = run_hidden(cmd, timeout=15)
        if proc.returncode == 0:
            return True, "Windows 로그인 시 자동 실행 작업(InstaAutoStudio)을 등록했습니다."
        return False, proc.stderr.strip() or proc.stdout.strip() or "작업 스케줄러 등록 실패"
    except Exception as exc:
        return False, f"작업 스케줄러 오류: {exc}"

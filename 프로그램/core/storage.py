"""설정 JSON 및 마크다운 기록/체크리스트 파일 입출력 관리."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import app_paths


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        import logging

        logging.warning("설정 파일을 읽지 못해 기본값을 사용합니다(%s): %s", path, exc)
        return default


def save_json(path: Path, data: Any) -> None:
    """임시 파일에 쓴 뒤 바꿔치기한다. 저장 중 꺼져도 기존 파일이 빈 파일로 깨지지 않는다."""
    import os
    import uuid

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


# --- 기기-계정 매핑 (계정 1개 = 폰 1대) ---
def load_devices_map() -> dict[str, dict[str, Any]]:
    """serial -> {account, topic, step, phone_pin, memo, updated_at}"""
    return load_json(app_paths.DEVICES_JSON, {})


def save_devices_map(data: dict[str, dict[str, Any]]) -> None:
    save_json(app_paths.DEVICES_JSON, data)


# --- 기기별 랜덤 좌표 영역 ---
DEFAULT_TOUCH_ZONES: dict[str, list[int]] = {
    "릴스_넘기기_영역": [180, 420, 900, 1780],
    "좋아요_버튼_영역": [920, 1320, 1040, 1460],
    "댓글_버튼_영역": [920, 1500, 1040, 1630],
    "피드_탭_영역": [60, 2120, 210, 2260],
    "릴스_탭_영역": [660, 2120, 820, 2260],
    "업로드_플러스_영역": [460, 2120, 620, 2260],
    "음원_버튼_영역": [450, 180, 630, 300],
    "다음_공유_버튼_영역": [860, 110, 1040, 220],
}


def load_touch_zones(serial: str) -> dict[str, list[int]]:
    all_zones = load_json(app_paths.TOUCH_ZONES_JSON, {})
    saved = all_zones.get(serial, {})
    merged = {k: list(v) for k, v in DEFAULT_TOUCH_ZONES.items()}
    for k, v in saved.items():
        if isinstance(v, list) and len(v) == 4:
            merged[k] = [int(x) for x in v]
    return merged


def save_touch_zones(serial: str, zones: dict[str, list[int]]) -> None:
    all_zones = load_json(app_paths.TOUCH_ZONES_JSON, {})
    all_zones[serial] = zones
    save_json(app_paths.TOUCH_ZONES_JSON, all_zones)


# --- 04_진행/진행상태.json ---
def load_progress() -> dict[str, Any]:
    return load_json(app_paths.PROGRESS_JSON, {})


def save_progress(data: dict[str, Any]) -> None:
    save_json(app_paths.PROGRESS_JSON, data)


# --- 05_체크리스트/체크리스트.md 파싱/갱신 ---
def parse_checklist() -> list[dict[str, Any]]:
    if not app_paths.CHECKLIST_MD.exists():
        return []
    lines = app_paths.CHECKLIST_MD.read_text(encoding="utf-8").splitlines()
    items: list[dict[str, Any]] = []
    section = "일반"
    for idx, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
        m = re.match(r"^- \[([ xX])\]\s+(.*)$", line)
        if m:
            items.append(
                {
                    "line_idx": idx,
                    "section": section,
                    "checked": m.group(1).lower() == "x",
                    "text": m.group(2).strip(),
                }
            )
    return items


def update_checklist_item(line_idx: int, checked: bool) -> bool:
    if not app_paths.CHECKLIST_MD.exists():
        return False
    lines = app_paths.CHECKLIST_MD.read_text(encoding="utf-8").splitlines()
    if line_idx < 0 or line_idx >= len(lines):
        return False
    mark = "x" if checked else " "
    new_line = re.sub(r"^- \[[ xX]\]", f"- [{mark}]", lines[line_idx], count=1)
    if new_line == lines[line_idx]:
        return False
    lines[line_idx] = new_line
    app_paths.CHECKLIST_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


# --- 06_기록/사용한_소재.md & 업로드_기록.md ---
def read_used_topics_rows() -> list[list[str]]:
    if not app_paths.USED_TOPICS_MD.exists():
        return []
    rows: list[list[str]] = []
    for line in app_paths.USED_TOPICS_MD.read_text(encoding="utf-8").splitlines():
        if line.startswith("|") and not line.startswith("| 날짜") and not line.startswith("|---"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if any(cols):
                rows.append(cols)
    return rows


def check_duplicate_topic(topic_text: str) -> list[list[str]]:
    """기존 사용한 소재 기록과 유사/중복 여부를 확인합니다."""
    keyword = topic_text.strip().lower()
    if not keyword:
        return []
    tokens = [t for t in re.split(r"\s+", keyword) if len(t) >= 2]
    matches: list[list[str]] = []
    for row in read_used_topics_rows():
        joined = " ".join(row).lower()
        if keyword in joined or (tokens and sum(1 for t in tokens if t in joined) >= max(1, len(tokens) // 2)):
            matches.append(row)
    return matches


def append_used_topic(account: str, mode: str, topic: str, link: str, output_folder: str, memo: str = "") -> None:
    if not app_paths.USED_TOPICS_MD.exists():
        app_paths.USED_TOPICS_MD.parent.mkdir(parents=True,exist_ok=True)
        with app_paths.USED_TOPICS_MD.open("a",encoding="utf8") as stream:
            if not stream.tell():stream.write("| 날짜 | 계정 | 방식 | 소재 | 링크 | 폴더 | 메모 |\n|---|---|---|---|---|---|---|")
    today = datetime.now().strftime("%Y-%m-%d")
    safe = lambda s: (s or "-").replace("|", "/").replace("\n", " ").strip()
    row = f"| {today} | {safe(account)} | {safe(mode)} | {safe(topic)} | {safe(link)} | {safe(output_folder)} | {safe(memo)} |"
    with open(app_paths.USED_TOPICS_MD, "a", encoding="utf-8") as f:
        f.write("\n" + row)


def read_upload_log_rows() -> list[list[str]]:
    if not app_paths.UPLOAD_LOG_MD.exists():
        return []
    rows: list[list[str]] = []
    for line in app_paths.UPLOAD_LOG_MD.read_text(encoding="utf-8").splitlines():
        if line.startswith("|") and not line.startswith("| 공유 누른 시각") and not line.startswith("|---"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if any(cols):
                rows.append(cols)
    return rows


def is_folder_already_uploaded(folder_name: str) -> bool:
    for row in read_upload_log_rows():
        if len(row) >= 4 and folder_name in row[3]:
            return True
    return False


def append_upload_log(
    phone: str,
    account: str,
    folder_name: str,
    slide_count: int,
    music: str,
    confirmed: str = "대기",
    memo: str = "",
) -> None:
    if not app_paths.UPLOAD_LOG_MD.exists():
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    safe = lambda s: (s or "-").replace("|", "/").replace("\n", " ").strip()
    row = f"| {now} | {safe(phone)} | {safe(account)} | {safe(folder_name)} | {slide_count} | {safe(music)} | {safe(confirmed)} | {safe(memo)} |"
    with open(app_paths.UPLOAD_LOG_MD, "a", encoding="utf-8") as f:
        f.write("\n" + row)


# --- 일주일 단위 소재 테스트 & 수익화 기록 ---
def load_material_tests() -> list[dict[str, Any]]:
    return load_json(app_paths.MATERIAL_TESTS_JSON, [])


def save_material_tests(rows: list[dict[str, Any]]) -> None:
    save_json(app_paths.MATERIAL_TESTS_JSON, rows)


def load_monetization() -> dict[str, Any]:
    return load_json(
        app_paths.MONETIZATION_JSON,
        {
            "month1_views": 0,
            "month2_views": 0,
            "month3_views": 0,
            "followers": 0,
            "professional_account": False,
            "original_content_ok": True,
            "payout_method": "계좌 이체 (원화 · 최소 $25 · 2~3일)",
            "payout_owner": "",
            "settlement_note": "매월 7~11일, 23~30일 무렵 월 2회 정산 (느릴 수 있어 여유 있게 확인)",
        },
    )


def save_monetization(data: dict[str, Any]) -> None:
    save_json(app_paths.MONETIZATION_JSON, data)

"""카드뉴스 글꼴(폰트) 자동 탐지 · 추천 글꼴 · 글자 크기 배율 관리.

- PC에 실제 설치된 한글 지원 글꼴만 골라 보여 줍니다(한글 '가'가 실제로 그려지는지 검사).
- 추천 글꼴 6종 + PC 설치 한글 글꼴 전체 + 직접 고른 .ttf/.otf 파일을 지원합니다.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Optional

from PIL import ImageFont

# 글자 크기 배율 (키 → (화면 이름, 배율))
FONT_SCALE_OPTIONS: list[tuple[str, str, float]] = [
    ("normal", "보통", 1.0),
    ("large", "크게 (시니어 추천)", 1.18),
    ("xlarge", "아주 크게", 1.35),
]

# 추천 글꼴: (화면 이름, 찾을 파일 이름 후보들)
RECOMMENDED_FONTS: list[tuple[str, list[str]]] = [
    ("프리텐다드 엑스트라볼드 (기본 추천)", ["Pretendard-ExtraBold.otf", "Pretendard-Bold.otf"]),
    ("SUIT 엑스트라볼드", ["SUIT-ExtraBold.otf", "SUIT-Bold.otf"]),
    ("페이퍼로지 8 엑스트라볼드", ["Paperlogy-8ExtraBold.ttf", "Paperlogy-7Bold.ttf"]),
    ("나눔스퀘어네오 헤비", ["NanumSquareNeo-eHv.ttf", "NanumSquareNeo-dEb.ttf"]),
    ("G마켓 산스 볼드", ["GmarketSansTTFBold.ttf"]),
    ("서울남산 장체 EB", ["서울남산 장체EB.ttf", "SeoulNamsanEB.ttf"]),
]

# 프리셋별 자동 기본 글꼴(없으면 다음 후보로 자동 대체)
TEMPLATE_DEFAULT_FONT_FILES: dict[str, list[str]] = {
    "story": ["Pretendard-ExtraBold.otf", "SUIT-ExtraBold.otf", "malgunbd.ttf"],
    "magazine": ["Pretendard-Black.otf", "Paperlogy-9Black.ttf", "SUIT-Heavy.otf", "malgunbd.ttf"],
    "senior": ["Pretendard-ExtraBold.otf", "NanumSquareNeo-eHv.ttf", "malgunbd.ttf"],
    "dark_rank": ["Pretendard-Black.otf", "SUIT-Heavy.otf", "GmarketSansTTFBold.ttf", "malgunbd.ttf"],
    "default": ["Pretendard-Bold.otf", "malgunbd.ttf", "NanumGothic-Bold.ttf", "malgun.ttf"],
}

_FONT_EXTS = {".ttf", ".otf", ".ttc"}
_KOREAN_CACHE: Optional[list[tuple[str, str]]] = None


def font_dirs() -> list[Path]:
    """윈도우 글꼴 폴더와 사용자 글꼴 폴더를 돌려줍니다."""
    dirs: list[Path] = []
    win = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    dirs.append(win)
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    # 맥: 사용자·시스템 글꼴 폴더
    dirs += [Path.home() / "Library" / "Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]
    return [d for d in dirs if d.exists()]


def find_font_file(file_name: str) -> str:
    """글꼴 폴더들에서 파일 이름이 같은 글꼴 경로를 찾습니다(대소문자 무시)."""
    want = file_name.lower()
    for d in font_dirs():
        try:
            for p in d.iterdir():
                if p.name.lower() == want:
                    return str(p)
        except OSError:
            continue
    return ""


def has_korean_glyphs(font_path: str) -> bool:
    """글꼴이 한글을 실제로 그리는지 검사합니다(없는 글자는 모두 같은 빈 칸 모양으로 그려짐)."""
    try:
        f = ImageFont.truetype(font_path, size=40)
        a = f.getmask("가")
        b = f.getmask("힣")
        c = f.getmask("뷁")
        if a.getbbox() is None:
            return False
        return bytes(a) != bytes(b) or bytes(b) != bytes(c)
    except Exception as exc:  # 깨진 글꼴 파일은 목록에서 제외
        logging.debug("글꼴 검사 실패(%s): %s", font_path, exc)
        return False


def _nice_name(path: Path) -> str:
    stem = path.stem.replace("_", " ").replace("-", " ").strip()
    return stem or path.name


def detect_installed_korean_fonts(force: bool = False) -> list[tuple[str, str]]:
    """PC에 설치된 한글 글꼴 [(화면 이름, 파일 경로)] 목록. 첫 호출만 몇 초 걸리고 이후는 기억합니다."""
    global _KOREAN_CACHE
    if _KOREAN_CACHE is not None and not force:
        return list(_KOREAN_CACHE)
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    skip_words = ("symbol", "wingding", "webdings", "marlett", "segmdl", "segoeicons", "mtextra", "l_10646")
    for d in font_dirs():
        try:
            files = sorted(d.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for p in files:
            if p.suffix.lower() not in _FONT_EXTS:
                continue
            low = p.name.lower()
            if any(w in low for w in skip_words) or low in seen:
                continue
            seen.add(low)
            if has_korean_glyphs(str(p)):
                found.append((_nice_name(p), str(p)))
    _KOREAN_CACHE = found
    return list(found)


def recommended_fonts_available() -> list[tuple[str, str]]:
    """추천 글꼴 중 이 PC에 실제로 있는 것만 [(이름, 경로)]로 돌려줍니다."""
    out: list[tuple[str, str]] = []
    for label, files in RECOMMENDED_FONTS:
        for fn in files:
            p = find_font_file(fn)
            if p:
                out.append((label, p))
                break
    return out


def auto_font_for_template(template_key: str) -> str:
    """프리셋 기본 글꼴 경로를 찾습니다(없으면 맑은 고딕 굵게 등으로 대체)."""
    for fn in TEMPLATE_DEFAULT_FONT_FILES.get(template_key, TEMPLATE_DEFAULT_FONT_FILES["default"]):
        p = find_font_file(fn)
        if p:
            return p
    for fn in TEMPLATE_DEFAULT_FONT_FILES["default"]:
        p = find_font_file(fn)
        if p:
            return p
    return ""


def resolve_font_path(chosen_path: str, template_key: str = "default") -> str:
    """사용자가 고른 글꼴이 있으면 그것, 없거나 파일이 없어졌으면 프리셋 기본 글꼴."""
    p = (chosen_path or "").strip()
    if p and Path(p).exists() and has_korean_glyphs(p):
        return p
    return auto_font_for_template(template_key)


def normalize_font_scale_key(value: str) -> str:
    v = (value or "").strip().lower()
    for key, label, _ in FONT_SCALE_OPTIONS:
        if v == key or v == label:
            return key
    return "normal"


def font_scale_value(value: str) -> float:
    key = normalize_font_scale_key(value)
    for k, _label, scale in FONT_SCALE_OPTIONS:
        if k == key:
            return scale
    return 1.0

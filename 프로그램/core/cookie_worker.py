"""쿠키 작업(새 계정 키우기) 백그라운드 실행기 — 책 3장·8장 및 명령 01 반영."""
from __future__ import annotations

import logging
import random
import re
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from core.adb_manager import AdbManager, PhoneActionError
from core.storage import load_touch_zones

COOKIE_CATEGORIES: list[tuple[str, str, list[str]]] = [
    ("all", "전체 피드 (기본 · 홈/릴스)", []),
    ("senior_health", "시니어 · 건강", ["시니어건강", "어깨스트레칭", "노후건강"]),
    ("celeb_issue", "연예인 · 이슈", ["연예인뉴스", "예능클립", "트로트"]),
    ("life_tips", "생활 꿀팁", ["생활꿀팁", "살림노하우", "청소꿀팁"]),
    ("cook_diet", "요리 · 다이어트", ["다이어트식단", "간단레시피", "건강식"]),
    ("car_maint", "자동차 · 정비", ["자동차관리", "운전꿀팁"]),
    ("finance_econ", "재테크 · 경제", ["재테크", "절약꿀팁", "부동산뉴스"]),
    ("touching_story", "감동 실화 · 썰", ["감동실화", "일상공감"]),
    ("custom", "직접 키워드 입력", []),
]

_CATEGORY_MAP: dict[str, tuple[str, list[str]]] = {
    key: (label, list(kws)) for key, label, kws in COOKIE_CATEGORIES
}

_CATEGORY_ALLOW_KEYWORDS: dict[str, tuple[str, ...]] = {
    "senior_health": (
        "시니어", "건강", "운동", "스트레칭", "어깨", "오십견", "무릎", "관절", "혈압", "혈당",
        "식단", "영양", "의사", "병원", "걷기", "근력", "면역", "노후", "50대", "60대", "70대",
        "수면", "치매", "뇌", "자전거", "허리", "척추", "요통", "당뇨", "고혈압", "골다공증",
        "재활", "체조", "호흡", "장수", "노년", "건강식", "비타민",
    ),
    "celeb_issue": (
        "연예", "연예인", "배우", "가수", "아이돌", "예능", "방송", "드라마", "영화", "트로트",
        "뉴스", "이슈", "인터뷰", "무대", "콘서트", "화제", "시상식", "출연",
    ),
    "life_tips": (
        "생활", "꿀팁", "살림", "청소", "정리", "수납", "세탁", "주방", "절약", "노하우",
        "생활정보", "생활꿀팁", "집안일", "가전", "보관",
    ),
    "cook_diet": (
        "요리", "레시피", "다이어트", "식단", "건강식", "반찬", "샐러드", "단백질", "칼로리",
        "저탄수", "간식", "도시락", "집밥", "조리", "체중",
    ),
    "car_maint": (
        "자동차", "차량", "정비", "운전", "엔진", "타이어", "브레이크", "배터리", "세차",
        "중고차", "전기차", "주유", "연비", "주차", "블랙박스",
    ),
    "finance_econ": (
        "재테크", "경제", "절약", "저축", "투자", "주식", "배당", "연금", "부동산", "청약",
        "세금", "금리", "은행", "가계부", "부업", "월급", "자산",
    ),
    "touching_story": (
        "감동", "실화", "사연", "썰", "이야기", "공감", "가족", "부모님", "효도", "눈물",
        "위로", "인생", "명언", "조언", "마음",
    ),
}

_GLOBAL_BLOCK_KEYWORDS: tuple[str, ...] = (
    "도박", "토토", "카지노", "바카라", "슬롯", "사설", "코인", "리딩", "주식리딩", "선물리딩",
    "원금보장", "대출", "유흥", "성인", "19금", "성인용품", "출장", "공구", "광고", "협찬",
    "할인코드", "판매", "문의dm", "dm문의", "카톡문의", "프로필링크", "최저가공구",
)


def _expand_user_keywords(category_key: str, user_keywords: str) -> list[str]:
    raw_list = parse_cookie_keywords(category_key, user_keywords)
    expanded: list[str] = []
    for kw in raw_list:
        low = kw.lower()
        if low and low not in expanded:
            expanded.append(low)
        # 합성 해시태그(예: 시니어건강)에서 2글자 이상 의미 조각도 보조 매칭
        for part in ("시니어", "건강", "운동", "스트레칭", "노후", "연예", "트로트", "꿀팁", "살림",
                     "다이어트", "레시피", "식단", "자동차", "운전", "재테크", "부동산", "감동", "실화"):
            if part in low and part not in expanded:
                expanded.append(part)
    return expanded


def is_post_matching_category(
    screen_text: str,
    category_key: str,
    user_keywords: str = "",
) -> tuple[bool, str]:
    """화면에서 읽은 게시물 텍스트가 선택 카테고리와 일치하고 안전한지 판별합니다."""
    raw = re.sub(r"\s+", " ", (screen_text or "")).strip()
    norm = raw.lower()
    compact = re.sub(r"\s+", "", norm)

    for bad in _GLOBAL_BLOCK_KEYWORDS:
        if bad in norm or bad in compact:
            return False, f"차단 키워드 감지({bad})"

    key = (category_key or "all").strip()
    if key == "all":
        return True, "전체 피드 안전 통과"

    if not raw:
        return False, "화면 텍스트 미감지(안전 차단)"

    allow_pool: list[str] = list(_CATEGORY_ALLOW_KEYWORDS.get(key, ()))
    for uk in _expand_user_keywords(key, user_keywords):
        if uk not in allow_pool:
            allow_pool.append(uk)

    if not allow_pool:
        return False, "허용 키워드 없음(안전 차단)"

    for kw in allow_pool:
        k_low = kw.lower()
        if k_low in norm or k_low in compact:
            return True, f"카테고리 일치({kw})"

    return False, "선택 카테고리와 무관한 게시물"


def _parse_bounds_center(bounds_str: str) -> tuple[int, int] | None:
    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", (bounds_str or "").strip())
    if not m:
        return None
    x1, y1, x2, y2 = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1 + x2) // 2, (y1 + y2) // 2


def parse_uiautomator_screen(xml_text: str) -> dict[str, Any]:
    """Android uiautomator XML에서 화면 텍스트와 좋아요/저장 버튼 좌표·눌림 여부를 추출합니다."""
    texts: list[str] = []
    like_btn: dict[str, Any] | None = None
    save_btn: dict[str, Any] | None = None

    if not (xml_text or "").strip():
        return {"screen_text": "", "like_btn": None, "save_btn": None}

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return {"screen_text": "", "like_btn": None, "save_btn": None}

    for node in root.iter():
        t = (node.attrib.get("text") or "").strip()
        d = (node.attrib.get("content-desc") or "").strip()
        rid = (node.attrib.get("resource-id") or "").lower()
        clickable = node.attrib.get("clickable") == "true"
        selected = node.attrib.get("selected") == "true"
        bounds = node.attrib.get("bounds") or ""

        if t and len(t) >= 2:
            texts.append(t)
        if d and len(d) >= 2 and d not in texts:
            texts.append(d)

        center = _parse_bounds_center(bounds)
        if not center:
            continue

        desc_low = d.lower()
        text_low = t.lower()
        # 좋아요 버튼 탐지 ("좋아요 123개" 카운트 문구는 제외)
        is_like_node = (
            "like_button" in rid
            or "row_feed_button_like" in rid
            or (
                clickable
                and (
                    desc_low in ("좋아요", "좋아요 취소", "like", "unlike")
                    or (("좋아요" in desc_low or "like" in desc_low) and "개" not in desc_low and "count" not in rid)
                    or text_low in ("좋아요", "like")
                )
            )
        )
        if is_like_node and like_btn is None:
            already_liked = selected or ("취소" in desc_low) or ("unlike" in desc_low) or ("liked" in desc_low)
            like_btn = {"x": center[0], "y": center[1], "selected": already_liked}

        # 저장(북마크) 버튼 탐지
        is_save_node = (
            "save_button" in rid
            or "row_feed_button_save" in rid
            or (
                clickable
                and (
                    desc_low in ("저장", "저장됨", "저장 취소", "컬렉션에 저장", "save", "saved", "remove from saved")
                    or ("저장" in desc_low and "공유" not in desc_low)
                    or ("bookmark" in rid)
                    or ("save" in desc_low and "video" not in desc_low)
                )
            )
        )
        if is_save_node and save_btn is None:
            already_saved = selected or ("저장됨" in desc_low) or ("취소" in desc_low) or ("saved" in desc_low and "remove" in desc_low) or desc_low == "saved"
            save_btn = {"x": center[0], "y": center[1], "selected": already_saved}

    return {
        "screen_text": " ".join(texts),
        "like_btn": like_btn,
        "save_btn": save_btn,
    }


def dump_screen_state(
    adb: AdbManager,
    serial: str,
    category_key: str = "all",
    sim_step: int = 0,
) -> dict[str, Any]:
    """현재 폰 화면의 텍스트와 좋아요/저장 버튼 상태를 읽습니다."""
    if adb.dry_run:
        # 시뮬레이션에서는 일치 게시물과 불일치/광고 게시물을 번갈아 테스트
        sim_samples = {
            "senior_health": [
                "시니어 어깨 오십견 스트레칭 하루 5분 #시니어건강 #어깨운동",
                "신차 스포츠카 시승기 튜닝 배기음 #자동차 #슈퍼카",
                "60대 무릎 관절 보호하는 실내 자전거 20분 #건강 #관절",
                "최저가 공구 한정판매 문의DM 할인코드 #광고 #협찬",
                "혈압 혈당 관리하는 아침 식단 3가지 #노후건강 #식단",
            ],
        }
        pool = sim_samples.get(
            category_key,
            [
                f"추천 {get_cookie_category_info(category_key)[0]} 핵심 정보 정리",
                "무료 리딩방 원금보장 코인 대출 #도박 #광고",
                "일상 꿀팁 생활 정보 정리",
            ],
        )
        sample_text = pool[sim_step % len(pool)]
        return {
            "screen_text": sample_text,
            "like_btn": {"x": 960, "y": 1480, "selected": False},
            "save_btn": {"x": 960, "y": 1820, "selected": False},
        }

    rc, _out, _err = adb.run_adb(
        ["shell", "uiautomator", "dump", "/sdcard/insta_ui_dump.xml"],
        serial=serial,
        timeout=10,
    )
    if rc != 0:
        return {"screen_text": "", "like_btn": None, "save_btn": None}
    rc2, xml_out, _err2 = adb.run_adb(
        ["shell", "cat", "/sdcard/insta_ui_dump.xml"],
        serial=serial,
        timeout=8,
    )
    if rc2 != 0:
        return {"screen_text": "", "like_btn": None, "save_btn": None}
    return parse_uiautomator_screen(xml_out)


def get_cookie_category_info(category_key: str) -> tuple[str, list[str]]:
    """카테고리 키에 해당하는 표시 이름과 기본 키워드 목록을 반환합니다."""
    return _CATEGORY_MAP.get((category_key or "all").strip(), _CATEGORY_MAP["all"])


def parse_cookie_keywords(category_key: str, raw_keywords: str) -> list[str]:
    """사용자 입력 키워드(쉼표 구분)를 정리하고 비어 있으면 카테고리 기본 키워드를 반환합니다."""
    tokens = [
        re.sub(r"[\s#]+", "", tok).strip()
        for tok in re.split(r"[,;\n]+", raw_keywords or "")
    ]
    cleaned = [t for t in tokens if t]
    if cleaned:
        return cleaned
    _, defaults = get_cookie_category_info(category_key)
    return list(defaults)


def build_instagram_tag_url(keyword: str) -> str:
    """한글·영문 키워드로 인스타그램 해시태그 탐색 URL을 생성합니다."""
    clean_tag = re.sub(r"[\s#]+", "", (keyword or "").strip())
    encoded = urllib.parse.quote(clean_tag, safe="")
    return f"https://www.instagram.com/explore/tags/{encoded}/"


@dataclass
class CookieConfig:
    serial: str
    account: str
    topic: str
    preset_name: str  # "2분 시험", "책 기본(15분)", "실습 영상(30분)", "직접 설정"
    duration_minutes: int
    like_probability: float = 0.12
    comment_open_probability: float = 0.08
    feed_switch_probability: float = 0.15
    skip_if_screen_on: bool = True
    mute_sound: bool = True
    close_and_sleep_on_end: bool = True
    dry_run: bool = False
    category_key: str = "all"
    category_label: str = "전체 피드 (기본 · 홈/릴스)"
    category_keywords: str = ""
    include_category_search: bool = True
    target_likes: int = 10
    target_saves: int = 5
    strict_category_filter: bool = True


class CookieWorker(QThread):
    """사람처럼 랜덤 좌표·속도·체류 시간으로 릴스/피드 쿠키 작업을 수행합니다."""

    log_signal = Signal(str)
    phase_signal = Signal(int, str)
    progress_signal = Signal(int, int)  # elapsed_sec, total_sec
    stats_signal = Signal(int, int, int, int, int)  # likes_done, target_likes, saves_done, target_saves, skipped
    finished_signal = Signal(bool, str)

    def __init__(self, cfg: CookieConfig, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self._stop_event = threading.Event()

    @property
    def stopped_by_user(self) -> bool:
        return self._stop_event.is_set()

    def stop(self) -> None:
        self._stop_event.set()
        self.log_signal.emit("[중지 요청] 현재 동작을 마치는 대로 안전하게 종료합니다...")

    def _sleep_interruptible(self, seconds: float) -> bool:
        """중지 요청 시 즉시 깨어나는 대기. 중지되면 False 반환."""
        dur = min(seconds, 0.25) if self.cfg.dry_run else seconds
        end = time.time() + dur
        while time.time() < end:
            if self._stop_event.is_set():
                return False
            time.sleep(min(0.25, max(0.05, end - time.time())))
        return True

    def run(self) -> None:
        if self.cfg.serial=="iPhone-WDA":
            from core.ios_control import browse,lock
            if not lock.acquire(False):
                self.finished_signal.emit(False,"다른 iPhone 작업이 진행 중입니다.")
                return
            try:
                browse(self)
                stopped=self._stop_event.is_set()
                self.finished_signal.emit(not stopped,"사용자 중지" if stopped else ("iPhone 모의 탐색 완료" if self.cfg.dry_run else "iPhone 탐색 완료"))
            except Exception as exc:
                self.finished_signal.emit(False,str(exc))
            finally:lock.release()
            return
        adb = AdbManager(dry_run=self.cfg.dry_run)
        self._touched_phone = False
        try:
            self._run_android(adb)
        except PhoneActionError as exc:
            self.log_signal.emit(f"[실패] {exc}")
            if self._touched_phone:
                self._cleanup(adb)
            self.finished_signal.emit(False, str(exc))
        except Exception as exc:  # 예상 못 한 오류도 완료로 숨기지 않고 그대로 보여 준다
            logging.exception("쿠키 작업 오류")
            self.log_signal.emit(f"[실패] {exc}")
            self.finished_signal.emit(
                False, f"쿠키 작업 중 오류가 났습니다. ({exc})\n해결: 폰 연결을 확인하고 다시 시작해 주세요. 계속되면 실행 로그를 보내 주세요."
            )

    def _run_android(self, adb: AdbManager) -> None:
        zones = load_touch_zones(self.cfg.serial)
        total_sec = max(15, self.cfg.duration_minutes * 60)
        start_ts = time.time()

        mode_label = "시뮬레이션(연습)" if self.cfg.dry_run else "실제 폰 제어"
        cat_label = self.cfg.category_label or get_cookie_category_info(self.cfg.category_key)[0]
        cat_keywords = (
            parse_cookie_keywords(self.cfg.category_key, self.cfg.category_keywords)
            if (self.cfg.category_key != "all" and self.cfg.include_category_search)
            else []
        )
        self.phase_signal.emit(0, "▶ 1단계: 폰 연결 및 화면 상태를 확인하는 중...")
        self.log_signal.emit(
            f"=== 쿠키 작업 시작 [{mode_label}] | 기기: {self.cfg.serial} | 계정: {self.cfg.account or '미지정'} | "
            f"카테고리: {cat_label} | 키워드: {', '.join(cat_keywords) if cat_keywords else '전체 피드'} | "
            f"목표: {self.cfg.duration_minutes}분 ==="
        )

        adb.check_phone_ready(self.cfg.serial)

        if self.cfg.skip_if_screen_on and not self.cfg.dry_run:
            if adb.is_screen_interactive(self.cfg.serial):
                msg = (
                    "폰 화면이 켜져 있어(사용 중으로 보고) 이번 작업을 건너뛰었습니다.\n"
                    "해결: 지금 실행하려면 '폰 화면이 켜져 있으면 건너뛰기' 체크를 끄고, 폰 잠금을 푼 채 다시 시작해 주세요."
                )
                self.log_signal.emit(f"[건너뜀] {msg}")
                self.finished_signal.emit(False, msg)
                return

        if not self.cfg.dry_run:
            adb.wake_screen(self.cfg.serial)
            time.sleep(0.8)
            if adb.is_locked(self.cfg.serial):
                raise PhoneActionError(
                    "폰이 잠겨 있어 인스타그램을 조작할 수 없습니다.",
                    "폰 잠금을 직접 풀고, '폰 화면이 켜져 있으면 건너뛰기' 체크를 끈 뒤 다시 시작해 주세요.",
                )

        self._touched_phone = True
        if self.cfg.mute_sound:
            muted = adb.mute_media_volume(self.cfg.serial)
            self.log_signal.emit(
                "미디어 음량을 0(무음)으로 맞췄습니다." if muted else "음량을 바꾸지 못했습니다. 폰에서 직접 줄여 주세요. (작업은 계속합니다)"
            )

        self.phase_signal.emit(1, "▶ 2단계: 인스타그램 앱을 열고 릴스 탭으로 이동 중...")
        ok, msg = adb.open_instagram(self.cfg.serial)
        self.log_signal.emit(f"인스타그램 앱 실행: {'성공' if ok else '실패'} {msg[:200]}".rstrip())
        if not ok:
            raise PhoneActionError(
                f"인스타그램 앱을 열지 못했습니다. ({msg[:120] or '폰 응답 없음'})",
                "폰에서 인스타그램을 직접 한 번 열어 로그인·업데이트 안내를 끝낸 뒤 다시 시작해 주세요.",
            )
        if not self._sleep_interruptible(random.uniform(2.0, 3.8)):
            self._cleanup(adb)
            self.finished_signal.emit(False, "사용자가 작업을 중지했습니다.")
            return
        in_front = adb.instagram_in_front(self.cfg.serial)
        for _ in range(3):  # 느린 폰은 앱이 늦게 뜬다
            if in_front is not False or not self._sleep_interruptible(2.0):
                break
            in_front = adb.instagram_in_front(self.cfg.serial)
        if in_front is False and not self._stop_event.is_set():
            raise PhoneActionError(
                "인스타그램을 열었지만 폰 화면에 나타나지 않았습니다.",
                "폰 화면에 다른 앱이나 안내 창이 떠 있으면 닫고, 인스타그램이 열리는지 직접 확인한 뒤 다시 시작해 주세요.",
            )

        # 카테고리 검색 탐색이 켜져 있으면 해당 해시태그 피드부터 먼저 탐색
        if cat_keywords:
            first_kw = cat_keywords[0]
            self.phase_signal.emit(1, f"▶ 2단계: [{cat_label}] '#{first_kw}' 탐색 피드로 이동 중...")
            self._open_category_tag_feed(adb, first_kw)
            if not self._sleep_interruptible(random.uniform(2.0, 3.5)):
                self._cleanup(adb)
                self.finished_signal.emit(False, "사용자가 작업을 중지했습니다.")
                return
            self.phase_signal.emit(2, f"▶ 3단계: [{cat_label}] '#{first_kw}' 관련 게시물·릴스 탐색 중...")
        else:
            # 릴스 탭 진입
            rx, ry = adb.random_tap(self.cfg.serial, *zones["릴스_탭_영역"])
            self.log_signal.emit(f"릴스 탭 랜덤 터치 ({rx}, {ry})")
            if not self._sleep_interruptible(random.uniform(1.5, 3.0)):
                self._cleanup(adb)
                self.finished_signal.emit(False, "사용자가 작업을 중지했습니다.")
                return
            self.phase_signal.emit(2, "▶ 3단계: 사람처럼 릴스 쿠키 작업 진행 중...")

        step = 0
        kw_idx = 0
        in_category_feed = bool(cat_keywords)
        likes_done = 0
        saves_done = 0
        skipped_mismatch = 0
        target_likes = max(0, int(self.cfg.target_likes))
        target_saves = max(0, int(self.cfg.target_saves))
        self.stats_signal.emit(likes_done, target_likes, saves_done, target_saves, skipped_mismatch)

        while not self._stop_event.is_set():
            elapsed = int(time.time() - start_ts)
            self.progress_signal.emit(min(elapsed, total_sec), total_sec)
            if elapsed >= total_sec:
                break
            if (target_likes > 0 or target_saves > 0) and likes_done >= target_likes and saves_done >= target_saves:
                self.log_signal.emit(
                    f"[목표 달성] 좋아요 {likes_done}/{target_likes} · 저장 {saves_done}/{target_saves} 완료 — 안전 종료합니다."
                )
                break

            step += 1
            if cat_keywords and step > 1 and step % 4 == 0:
                if in_category_feed:
                    rx_rel, ry_rel = adb.random_tap(self.cfg.serial, *zones["릴스_탭_영역"])
                    self.log_signal.emit(f"  └ 일반 릴스 피드 섞어 보기 ({rx_rel}, {ry_rel})")
                    self.phase_signal.emit(2, f"▶ 3단계: [{cat_label}] 일반 릴스 섞어 탐색 중...")
                    in_category_feed = False
                else:
                    kw_idx = (kw_idx + 1) % len(cat_keywords)
                    next_kw = cat_keywords[kw_idx]
                    self._open_category_tag_feed(adb, next_kw)
                    self.phase_signal.emit(2, f"▶ 3단계: [{cat_label}] '#{next_kw}' 탐색 중...")
                    in_category_feed = True
                if not self._sleep_interruptible(random.uniform(1.5, 2.8)):
                    break
            # 시청 시간 패턴 섞기: 바로 넘기기(25%) / 몇 초 보다 넘기기(50%) / 끝까지 보기(25%)
            roll = random.random()
            if roll < 0.25:
                watch_sec = random.uniform(1.2, 2.8)
                watch_kind = "바로 넘기기"
            elif roll < 0.75:
                watch_sec = random.uniform(4.5, 11.0)
                watch_kind = "몇 초 보다 넘기기"
            else:
                watch_sec = random.uniform(14.0, 26.0)
                watch_kind = "끝까지 보기"

            # 실제 남은 시간 초과 방지
            remaining = total_sec - (time.time() - start_ts)
            if remaining <= 0:
                break
            watch_sec = min(watch_sec, max(1.0, remaining))
            actual_sleep = random.uniform(0.15, 0.35) if self.cfg.dry_run else watch_sec

            self.log_signal.emit(f"[{step}회] {watch_kind} ({watch_sec:.1f}초 대기)")
            if not self._sleep_interruptible(actual_sleep):
                break

            # 좋아요·저장 목표가 남아 있으면 실제 화면 텍스트/버튼 상태 판독 후 안전하게 실행
            need_like = likes_done < target_likes
            need_save = saves_done < target_saves
            if need_like or need_save:
                screen_info = dump_screen_state(adb, self.cfg.serial, self.cfg.category_key, step)
                screen_text = str(screen_info.get("screen_text") or "")
                allow_action = True
                match_reason = "필터 꺼짐"
                if self.cfg.strict_category_filter:
                    allow_action, match_reason = is_post_matching_category(
                        screen_text,
                        self.cfg.category_key,
                        self.cfg.category_keywords,
                    )
                if not allow_action:
                    skipped_mismatch += 1
                    self.stats_signal.emit(likes_done, target_likes, saves_done, target_saves, skipped_mismatch)
                    self.log_signal.emit(
                        f"  └ [카테고리 불일치 건너뜀] 사유: {match_reason} | 화면: {screen_text[:48] or '(텍스트 없음)'}"
                    )
                else:
                    like_prob = max(self.cfg.like_probability, 0.55 if in_category_feed else 0.35)
                    if need_like and random.random() < like_prob:
                        like_btn = screen_info.get("like_btn")
                        if like_btn and like_btn.get("selected"):
                            self.log_signal.emit("  └ 이미 좋아요가 눌려 있어 중복 해제 방지 건너뜀")
                        else:
                            if like_btn:
                                lx, ly = int(like_btn["x"]), int(like_btn["y"])
                                lx, ly = adb.random_tap(self.cfg.serial, lx - 6, ly - 6, lx + 6, ly + 6)
                            else:
                                lx, ly = adb.random_tap(self.cfg.serial, *zones["좋아요_버튼_영역"])
                            likes_done += 1
                            self.stats_signal.emit(likes_done, target_likes, saves_done, target_saves, skipped_mismatch)
                            self.log_signal.emit(f"  └ 좋아요 터치 ({lx}, {ly}) [{likes_done}/{target_likes}] · {match_reason}")
                            if not self._sleep_interruptible(random.uniform(0.8, 1.8)):
                                break

                    save_prob = 0.45 if in_category_feed else 0.25
                    if need_save and random.random() < save_prob:
                        save_btn = screen_info.get("save_btn")
                        if save_btn and save_btn.get("selected"):
                            self.log_signal.emit("  └ 이미 저장된 게시물이라 중복 해제 방지 건너뜀")
                        else:
                            if save_btn:
                                sx_b, sy_b = int(save_btn["x"]), int(save_btn["y"])
                                sx_b, sy_b = adb.random_tap(self.cfg.serial, sx_b - 6, sy_b - 6, sx_b + 6, sy_b + 6)
                            else:
                                pw, ph = adb.get_screen_size(self.cfg.serial)
                                sx_b, sy_b = adb.random_tap(
                                    self.cfg.serial,
                                    int(pw * 0.88),
                                    int(ph * 0.74),
                                    int(pw * 0.96),
                                    int(ph * 0.80),
                                )
                            saves_done += 1
                            self.stats_signal.emit(likes_done, target_likes, saves_done, target_saves, skipped_mismatch)
                            self.log_signal.emit(f"  └ 저장 터치 ({sx_b}, {sy_b}) [{saves_done}/{target_saves}] · {match_reason}")
                            if not self._sleep_interruptible(random.uniform(0.8, 1.6)):
                                break

            # 가끔 댓글창 열었다가 닫기
            if random.random() < self.cfg.comment_open_probability:
                cx, cy = adb.random_tap(self.cfg.serial, *zones["댓글_버튼_영역"])
                self.log_signal.emit(f"  └ 댓글창 잠깐 열어 보기 ({cx}, {cy})")
                if not self._sleep_interruptible(random.uniform(2.0, 4.5)):
                    break
                adb.run_adb(["shell", "input", "keyevent", "KEYCODE_BACK"], serial=self.cfg.serial, timeout=8)
                self.log_signal.emit("  └ 댓글창 닫기(뒤로가기)")
                if not self._sleep_interruptible(random.uniform(0.6, 1.5)):
                    break

            # 가끔 피드 구경 섞기
            if random.random() < self.cfg.feed_switch_probability:
                fx, fy = adb.random_tap(self.cfg.serial, *zones["피드_탭_영역"])
                self.log_signal.emit(f"  └ 피드 구경 전환 ({fx}, {fy})")
                if not self._sleep_interruptible(random.uniform(2.0, 4.0)):
                    break
                sx, sy, ex, ey, dur = adb.random_swipe(self.cfg.serial, *zones["릴스_넘기기_영역"], direction="up")
                self.log_signal.emit(f"  └ 피드 랜덤 스크롤 ({sx},{sy}→{ex},{ey}, {dur}ms)")
                if not self._sleep_interruptible(random.uniform(2.0, 4.5)):
                    break
                rx2, ry2 = adb.random_tap(self.cfg.serial, *zones["릴스_탭_영역"])
                self.log_signal.emit(f"  └ 다시 릴스 탭 복귀 ({rx2}, {ry2})")
                if not self._sleep_interruptible(random.uniform(1.0, 2.2)):
                    break

            # 다음 릴스로 랜덤 스크롤 (가끔 역방향/잠깐 멈춤)
            direction = "down" if random.random() < 0.08 else "up"
            sx, sy, ex, ey, dur = adb.random_swipe(self.cfg.serial, *zones["릴스_넘기기_영역"], direction=direction)
            self.log_signal.emit(f"  └ 릴스 넘기기 ({direction}, {sx},{sy}→{ex},{ey}, {dur}ms)")

            # 시뮬레이션 모드에서는 빠르게 확인할 수 있도록 루프가 너무 길어지지 않게 진행
            if self.cfg.dry_run and step >= 6 and self.cfg.duration_minutes <= 2:
                self.log_signal.emit("[시뮬레이션] 2분 시험 대표 동작 6회 시뮬레이션을 완료했습니다.")
                self.progress_signal.emit(total_sec, total_sec)
                break

        self._cleanup(adb)
        if self._stop_event.is_set():
            self.finished_signal.emit(False, "사용자가 쿠키 작업을 중지했습니다.")
        else:
            self.progress_signal.emit(total_sec, total_sec)
            done = "연습 완료 — 실제 폰은 움직이지 않았습니다" if self.cfg.dry_run else "쿠키 작업 완료"
            self.finished_signal.emit(
                True,
                f"{done} (탐색 {step}회 · 좋아요 {likes_done}/{target_likes} · 저장 {saves_done}/{target_saves} · 불일치 건너뜀 {skipped_mismatch}건)",
            )

    def _open_category_tag_feed(self, adb: AdbManager, keyword: str) -> None:
        """선택한 카테고리 키워드의 인스타 해시태그 피드를 인텐트(한글 호환) 또는 검색 탭으로 엽니다."""
        tag_url = build_instagram_tag_url(keyword)
        rc, _out, err = adb.run_adb(
            [
                "shell",
                "am",
                "start",
                "-a",
                "android.intent.action.VIEW",
                "-d",
                tag_url,
                "com.instagram.android",
            ],
            serial=self.cfg.serial,
            timeout=15,
        )
        if rc == 0:
            self.log_signal.emit(f"  └ 카테고리 탐색 이동: #{keyword} ({tag_url})")
            return
        pw, ph = adb.get_screen_size(self.cfg.serial)
        sx, sy = adb.random_tap(
            self.cfg.serial,
            int(pw * 0.24),
            int(ph * 0.93),
            int(pw * 0.34),
            int(ph * 0.98),
        )
        self.log_signal.emit(f"  └ 검색 탭 상대 좌표 터치 ({sx}, {sy}) · #{keyword} (인텐트 대안: {err[:40]})")

    def _cleanup(self, adb: AdbManager) -> None:
        if self.cfg.close_and_sleep_on_end:
            closed = adb.force_stop_instagram(self.cfg.serial)
            slept = self.cfg.dry_run or adb.sleep_screen(self.cfg.serial)
            self.log_signal.emit(
                "인스타그램 앱을 닫고 화면을 껐습니다." if closed and slept
                else "인스타그램 앱을 닫거나 화면을 끄지 못했습니다. 폰에서 직접 확인해 주세요."
            )

"""실제 관련 사진 자동 수집기 (관련성 검증 게이트 · 한→영 시각 매핑 · 오매칭 0건)."""
from __future__ import annotations

import hashlib
import html
import io
import json
import logging
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageFilter, ImageStat

from core.connectors import normalize_image_style

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
WIKIMEDIA_USER_AGENT = "InstaAutoStudio/1.2.3 (https://github.com/owayeolcompany-dotcom/insta-auto-studio)"

_SKIP_URL_PATTERNS = (
    ".svg",
    ".gif",
    ".pdf",
    ".webm",
    ".ogv",
    "favicon",
    "logo",
    "icon",
    "sprite",
    "blank.",
    "pixel.",
    "1x1",
    "avatar",
    "placeholder",
    "noimage",
    "no_image",
    "thumb_default",
    "default_thumb",
    "/default.",
    "default-image",
    "watermark",
    "/ads/",
    "ad_banner",
    "banner_ad",
    "btn_",
)

# 백과사전 잡음(지도·문서스캔·기호·고문서)
_ENCYCLOPEDIA_NOISE_PATTERNS = (
    "locator_map",
    "blank_map",
    "flag_of_",
    "coat_of_arms",
    "seal_of_",
    "signature",
    "manuscript",
    "diagram_blank",
    "page_0",
    "map_of_",
    "(ia ",
    "wellcome",
    "191",
    "192",
    "193",
    "194",
    "agfa",
)

# 게임·애니·굿즈·쇼핑몰 등 기사/정보 주제와 무관한 잡음 도메인/단어
_OFFTOPIC_NOISE_PATTERNS = (
    "roblox",
    "pokemon",
    "pokémon",
    "pikachu",
    "lucario",
    "minecraft",
    "fortnite",
    "genshin",
    "pixiv",
    "wikia",
    "fandom",
    "gamemeca",
    "inven.co.kr",
    "ruliweb",
    "yes24.com",
    "kyobobook",
    "aladin.co.kr",
    "ridibooks",
    "interpark",
    "hanako",
    "mokke",
    "plush",
    "cosplay",
    "tarot",
    "zodiac",
    "sagittarius",
    "horoscope",
    "anime",
    "cartoon",
    "manga",
    "webtoon",
    "cardnews",
    "카드뉴스",
    "clipart",
    "vector",
    "포켓몬",
    "도감",
    "캐릭터",
    "공략",
    "패키지게임",
    "patio",
    "gazebo",
    "pergola",
    "outdoor furniture",
    "tradewheel",
    "halfclub.com",
    "smartstore",
    "coupang",
    "gmarket",
    "11st.co.kr",
    "baemin",
    "yogiyo",
    "istockphoto.com",
    "shutterstock",
    "gettyimages",
    "dreamstime",
    "123rf",
    "alamy.com",
    "depositphotos",
    "vecteezy",
    "freepik",
    "emoticon",
    "sticker",
    "clipart",
    "autoc-one.jp",
    "글렌코",
    "glencoe",
    "horror",
    "공포",
    "귀신",
    "zombie",
    "좀비",
    "meme",
    "밈",
    "grandma max",
    "아녕",
    "먹방",
    "asmr",
    "shorts",
    "disney",
    "mermaid",
    "인어공주",
    "여배우",
    "비수술교정",
    "한방병원",
    "evangelion",
    "ikari",
    "kagawa",
    "okazaki",
    # 포스터·행사·현수막·발음연습 등 텍스트/과거행사 위주 엉뚱 이미지 차단
    "포스터",
    "포럼",
    "세미나",
    "컨퍼런스",
    "시상식",
    "현수막",
    "발음연습",
    "초코칩",
    "받아쓰기",
    "좋은글",
    "모집공고",
    "안내문",
    "poster",
    "seminar",
    "symposium",
    "conference",
    "award",
    "ceremony",
    "leaflet",
    "전단지",
    "oopy.lazyrockets",
    "notion.so",
    "코치마크",
    "낱말연습",
    "타자연습",
    "타이핑",
    "스크린샷",
    "screenshot",
    "tutorial",
    "튜토리얼",
)

_CORONA_NOISE_WORDS: tuple[str, ...] = (
    "코로나", "covid", "covid-19", "covid19", "팬데믹", "pandemic",
    "거리두기", "방역패스", "백신패스", "확진자", "격리해제",
)

# 주제에 자동차/운전 관련 키워드가 없을 때 차단할 차량·기계 잡음 단어
_VEHICLE_BLOCK_WORDS = (
    "car",
    "cars",
    "auto",
    "automobile",
    "vehicle",
    "truck",
    "bus",
    "suv",
    "sedan",
    "toyota",
    "hyundai",
    "kia",
    "passo",
    "자동차",
    "승용차",
    "트럭",
    "버스",
    "차량",
    "오토바이",
    "screw",
    "bolt",
    "fastener",
)

_VEHICLE_TOPIC_HINTS = ("자동차", "중고차", "운전", "차량", "전기차", "교통", "도로", "car", "vehicle", "driving")
_GAME_ANIME_TOPIC_HINTS = ("게임", "애니", "만화", "웹툰", "포켓몬", "로블록스", "game", "anime", "pokemon")

_STOP_WORDS = {
    "최근", "지금", "오늘", "요즘", "다시", "이미", "아직", "결국", "이유", "사람", "사람들", "사람들이",
    "알고보니", "새로운", "대안", "될까", "관련", "화제", "영상", "장면", "장면이", "맥락", "포인트",
    "디테일", "반전", "핵심", "이야기", "소식", "반응", "모습", "모습이", "부분", "흐름", "확인", "정리",
    "요약", "점검", "탔더니", "늘어나", "굳어가는", "놀란", "결정적", "빠르게", "모였음", "보임",
    "있었으니", "바꿔", "놓았음", "때문", "지켜본", "맞았다는", "점임", "기억해", "두고", "나올", "때마다",
    "위해", "위한", "대한", "통해", "에서", "으로", "까지", "부터", "웃는다", "웃음", "속도", "부러워하는",
    "부러워", "세계", "한국은", "한국", "국내", "우리나라", "해외", "외국인", "외국인들이", "위험", "손상",
    "낮아져", "높아져", "끊으면", "금연하면", "중년이", "갱밍아웃", "세대", "x세대", "정말", "너무", "매우",
    "가장", "최고", "최대", "최소", "모든", "여러", "각종", "다양한", "특별한", "중요한", "심각한", "놀라운",
    "의외의", "숨겨진", "감춰진", "보이지", "않던", "따라가면", "놓치기", "쉬운", "지나치기", "겉모습",
    "실제로", "단순한", "공감한", "분명한", "뒤쪽에서", "드러난", "분위기", "충격", "경악", "논란",
    "이목", "집중", "주목", "폭발", "눈길", "공개", "발견", "등장", "출연", "고백", "밝혀", "알려",
    "전해", "대목", "비결", "방법", "기준", "원인", "결과", "과정", "차이", "비교", "꿀팁", "추천",
    "필수", "주의", "조심", "금지", "절대", "무조건", "바로", "누구나", "대부분", "모두", "정도", "이상",
    "이하", "미만", "초과", "그만", "도둑질", "외계어", "복사하면", "만약", "사실", "진짜",
    "세계", "한국", "한국의", "한국인", "해외", "외국", "외국인", "외국인들이", "조회수", "반응",
    "채널", "단일", "시스템", "포인트", "디테일", "비결", "배려", "이야기", "소식", "관련",
    "부러워하는", "놀란", "터진", "화제", "교차", "비슷한", "소재", "입장", "설계한",
    "google", "뉴스", "최신", "전세계", "매체", "종합", "온라인", "대중", "단편", "단편적인",
    "단편적", "기록", "계기", "추측", "공식", "내용", "결정적", "결정적인", "그동안", "쌓인",
    "전해지면서", "맞물리며", "추려낸", "유독", "관심", "관심을", "끄는", "빠르게", "늘었음",
}

# 한국어 구체 개념 -> (영문 시각 검색어, 관련성 판별 동의어 튜플, 안전 한국어 검색어)
_KO_VISUAL_CONCEPT_MAP: list[tuple[tuple[str, ...], str, tuple[str, ...], str]] = [
    (("금연", "담배", "흡연", "니코틴", "전자담배"), "quit smoking cigarette health", ("smoking", "cigarette", "tobacco", "quit", "nicotine", "금연", "담배", "흡연", "건강"), "금연 담배 건강"),
    (("콩팥", "신장", "투석", "요로", "소변"), "kidney medical health doctor", ("kidney", "renal", "nephrology", "medical", "doctor", "health", "콩팥", "신장", "건강", "병원"), "콩팥 신장 건강"),
    (("폐암", "호흡기", "기관지", "폐건강"), "lungs respiratory medical health", ("lung", "lungs", "respiratory", "pulmonary", "medical", "폐", "호흡기", "건강"), "폐 호흡기 건강"),
    (("지방간", "간염", "간수치", "간건강"), "liver medical health doctor", ("liver", "hepatic", "medical", "health", "간", "지방간", "간건강"), "간 건강 검진"),
    (("혈압", "고혈압", "혈당", "당뇨", "콜레스테롤", "혈관"), "blood pressure glucose medical checkup", ("blood", "pressure", "glucose", "diabetes", "cholesterol", "medical", "혈압", "혈당", "당뇨", "혈관"), "혈압 혈당 건강검진"),
    (("오십견", "어깨통증", "어깨 통증", "어깨"), "shoulder pain stretching physical therapy", ("shoulder", "pain", "stretch", "therapy", "어깨", "오십견", "통증", "재활"), "어깨 통증 스트레칭"),
    (("비만치료제", "비만 치료제", "위고비", "비만", "다이어트약", "다이어트 주사"), "medical doctor clinic medicine health", ("obesity", "weight", "doctor", "clinic", "medicine", "medical", "health", "injection", "비만", "치료제", "다이어트", "병원", "의사", "약"), "비만 치료 의사 병원"),
    (("실내자전거", "실내 자전거", "싸이클", "사이클", "스피닝"), "indoor exercise bike stationary cycling", ("indoor", "exercise", "bike", "bicycle", "cycling", "stationary", "fitness", "workout", "자전거", "실내자전거", "실내", "사이클", "싸이클", "운동"), "실내자전거 운동"),
    (("자전거", "라이딩"), "bicycle cycling outdoor exercise", ("bicycle", "bike", "cycling", "자전거", "운동"), "자전거 운동"),
    (("기억력", "기억", "치매", "인지", "뇌신호", "뇌 신호", "뇌건강", "두뇌"), "human brain health memory senior", ("brain", "memory", "neuro", "cognitive", "dementia", "health", "뇌", "기억", "치매", "인지"), "뇌 건강 기억력"),
    (("스트레칭", "재활", "물리치료"), "stretching physical therapy exercise", ("stretch", "stretching", "therapy", "exercise", "rehab", "스트레칭", "재활", "운동"), "스트레칭 재활 운동"),
    (("걷기", "산책", "만보"), "senior walking exercise park morning", ("walking", "walk", "exercise", "park", "걷기", "산책", "운동"), "아침 산책 걷기 운동"),
    (("갱년기", "갱밍아웃", "호르몬", "중년", "중년여성", "중년남성", "x세대", "40대", "50대"), "middle aged korean wellness health lifestyle", ("menopause", "middle", "aged", "wellness", "health", "woman", "lifestyle", "중년", "갱년기", "건강", "운동"), "중년 건강 관리 운동"),
    (("시니어", "노인", "어르신", "고령", "노후"), "healthy senior active lifestyle", ("senior", "elderly", "aging", "older", "시니어", "어르신", "노인", "노후"), "시니어 건강 생활"),
    (("의료진", "병원", "의사", "진료", "진찰", "검사", "건강검진", "치료", "수술", "환자", "응급실", "입원"), "korean hospital doctor medical checkup", ("medical", "doctor", "hospital", "clinic", "checkup", "examination", "병원", "의사", "진료", "검사", "의료진"), "한국 병원 진료 검사"),
    (("예약", "접수", "대기", "진료실"), "hospital reception clinic medical appointment", ("hospital", "clinic", "reception", "appointment", "medical", "병원", "접수", "예약", "진료"), "병원 접수 진료"),
    (("실손보험", "실손", "병원비", "보험", "환급"), "medical insurance hospital clinic", ("insurance", "hospital", "medical", "clinic", "보험", "병원비", "환급"), "병원 실손보험"),
    (("알약", "약국", "영양제", "비타민", "복용", "약물"), "medicine pills vitamin health", ("medicine", "pill", "vitamin", "supplement", "약", "영양제", "비타민"), "영양제 비타민 건강"),
    (("생수", "수분", "공복 물"), "drinking glass of water morning", ("water", "glass", "hydration", "drink", "물", "수분", "공복"), "아침 물 마시기"),
    (("식단", "음식", "요리", "채소", "과일", "다이어트"), "healthy meal nutrition food", ("food", "meal", "diet", "healthy", "nutrition", "음식", "식단", "요리", "다이어트"), "건강 식단 음식"),
    (("수면", "불면", "숙면"), "person sleeping bedroom rest", ("sleep", "sleeping", "rest", "bedroom", "수면", "불면", "숙면"), "수면 숙면"),
    (("무릎", "관절", "허리", "척추", "목통증"), "joint knee back pain physical therapy", ("knee", "joint", "back", "spine", "pain", "무릎", "관절", "허리", "척추"), "무릎 관절 허리 건강"),
    (("해킹", "보안", "개인정보", "유출", "사이버", "랜섬웨어", "크롤링", "저작권", "인공지능", "ai"), "cybersecurity data protection computer screen", ("cybersecurity", "security", "data", "privacy", "server", "computer", "technology", "ai", "보안", "해킹", "개인정보", "데이터"), "사이버 보안 데이터"),
    (("주식", "코스피", "증시", "금리", "환율", "경제", "재테크"), "stock market finance chart", ("stock", "market", "finance", "economy", "chart", "주식", "코스피", "경제", "금리", "재테크"), "주식 증시 경제"),
    (("부동산", "아파트", "전세", "월세", "등기부", "등기부등본", "관리비", "집값"), "apartment building real estate", ("apartment", "building", "real estate", "house", "부동산", "아파트", "전세", "집"), "아파트 부동산"),
    (("자동차", "중고차", "운전", "차량", "전기차"), "car driving automobile", ("car", "auto", "automobile", "driving", "vehicle", "자동차", "중고차", "운전", "전기차"), "자동차 운전"),
    (("법원", "탄핵", "법무부", "재판", "판결", "법률"), "courthouse gavel law justice", ("court", "law", "justice", "gavel", "법원", "탄핵", "재판", "법률"), "법원 재판 법률"),
    (("가수", "트로트", "콘서트", "무대", "아이돌", "배우", "연예"), "korean singer concert stage", ("singer", "concert", "stage", "kpop", "actor", "가수", "콘서트", "무대", "배우"), "가수 무대 공연"),
    (("사생팬", "스토킹", "스토커"), "kpop idol fans crowd airport security", ("fan", "fans", "idol", "kpop", "k-pop", "airport", "security", "stalker", "crowd", "사생", "팬", "아이돌", "공항"), "아이돌 공항 보안"),
    (("위치추적기", "위치추적", "gps"), "gps tracker device smartphone map", ("gps", "tracker", "tracking", "location", "map", "smartphone", "위치", "추적"), "스마트폰 지도 위치"),
    (("숙소", "자택", "집 앞"), "apartment building entrance door security", ("apartment", "building", "entrance", "door", "security", "lock", "숙소", "아파트", "출입"), "아파트 출입 보안"),
    (("침입", "주거침입", "무단침입"), "door lock break-in home security police", ("door", "lock", "break-in", "security", "police", "home", "침입", "경찰", "보안"), "현관문 잠금 보안"),
    (("경찰", "체포", "검거", "수사", "고소", "고발", "형사", "강도", "살인"), "police officers investigation law enforcement", ("police", "officer", "investigation", "law", "arrest", "경찰", "체포", "수사", "형사"), "경찰 수사 현장"),
    (("열애", "결별", "열애설", "불화", "사과문"), "korean celebrity press photographers red carpet", ("celebrity", "press", "photographers", "paparazzi", "red carpet", "연예인", "기자", "포토라인"), "연예인 기자회견"),
    (("귀국", "입국", "출국", "공항", "인천공항"), "incheon airport korea arrival celebrity", ("airport", "arrival", "departure", "incheon", "korea", "공항", "귀국", "입국", "출국"), "인천공항 입국 귀국"),
    (("손등", "손목", "멍", "상처", "부상", "아파", "링거", "수액"), "medical hospital clinic patient care", ("hand", "wrist", "bruise", "injury", "hospital", "clinic", "medical", "treatment", "손등", "멍", "부상", "병원", "치료", "진료"), "병원 치료 진료"),
    (("국회", "대통령", "정치", "의원", "여야", "정부"), "national assembly politics press conference", ("assembly", "parliament", "politics", "press conference", "government", "국회", "정치", "기자회견"), "국회 정치 기자회견"),
]

_KO_CONCEPT_TRIGGERS: set[str] = {
    t.lower()
    for triggers, _en, _syns, _ko in _KO_VISUAL_CONCEPT_MAP
    for t in triggers
}

_GENERIC_INFO_WORDS: set[str] = {
    "사기", "피해", "예방", "예방법", "주의", "주의사항", "관리", "관리법", "절약", "습관", "루틴",
    "혜택", "지원", "지원금", "제도", "신청", "신청법", "조건", "금리", "대출", "세금", "연말정산",
    "보험", "요금", "가격", "할인", "추천", "순위", "비법", "노하우", "사건", "논란", "이슈",
    "특징", "장점", "단점", "문제", "해결", "해결법", "대처", "대처법", "체크", "체크리스트",
    "실수", "오해", "진실", "비밀", "유튜브", "인스타", "블로그", "뉴스", "기사", "영상", "사진",
    "티켓팅", "꿀팁", "가지", "개월", "시간", "순간", "동안", "때문", "정체", "진단", "증상",
    "치료", "치료법", "처방", "사용법", "총정리", "핵심정리", "가이드", "전략", "비교", "분석",
    "원인", "결과", "영향", "변화", "전망", "기준", "절차", "서류", "효과", "부작용", "사례",
    "종류", "단계", "생활", "건강", "경제", "부동산", "재테크", "투자", "주식", "청약", "연금",
    "적금", "예금", "카드", "통장", "신용", "계약", "보증금", "전입신고", "확정일자",
}

_KO_INFO_SUFFIXES = (
    "방법", "사항", "정리", "기준", "절차", "서류", "사례", "종류", "효과", "리스트", "가이드",
)

_KO_VERB_ADJ_ENDINGS = (
    "하는", "되는", "있는", "없는", "않는", "했던", "였던", "하던", "가는", "오는",
    "보는", "주는", "받는", "만든", "들은", "같은", "다른", "많은", "적은", "좋은",
    "나쁜", "높은", "낮은", "쉬운", "어려운", "새로운", "다양한", "필요한", "중요한",
    "하지", "되지", "않지", "만들", "들었", "보였", "나왔", "갔던", "왔던", "봤던",
)


def _extract_entity_anchors(topic_title: str, slides: list | None = None) -> set[str]:
    """주제에 특정 인물·브랜드·고유명사가 있을 때 동명이인·타인 기사 사진 차단을 위한 핵심 엔티티 앵커를 추출합니다."""
    anchors: set[str] = set()
    title_tokens = _clean_korean_tokens(topic_title or "")
    if not title_tokens:
        return anchors

    slide_blob_parts: list[str] = []
    en_proper_counts: dict[str, int] = {}
    _EN_STOP = {
        "korea", "korean", "south", "news", "photo", "image", "video",
        "hand", "bruise", "bruised", "cooking", "pork", "boiled", "kimchi",
        "footage", "american", "stage", "concert", "recounting", "pain",
        "discussing", "describing", "bruises", "showing", "actual", "hospital",
        "clinic", "medical", "doctor", "apartment", "building", "real", "estate",
    }

    for s in (slides or []):
        s_txt = (getattr(s, "title_or_body", "") or "").strip()
        s_kw = (getattr(s, "keyword", "") or "").strip()
        s_vq = (getattr(s, "visual_query_en", "") or "").strip()
        s_rc = " ".join(str(x) for x in (getattr(s, "required_concepts", None) or []))
        slide_blob_parts.extend([s_txt, s_kw, s_rc])
        for tok in re.findall(r"\b[A-Z][a-z]{2,}\b", s_vq):
            low = tok.lower()
            if low not in _EN_STOP:
                en_proper_counts[low] = en_proper_counts.get(low, 0) + 1

    slide_blob = " ".join(slide_blob_parts).lower()

    for tok in title_tokens:
        low = tok.lower()
        if not re.fullmatch(r"[가-힣]{2,5}", low):
            continue
        if low in _STOP_WORDS or low in _KO_CONCEPT_TRIGGERS or low in _GENERIC_INFO_WORDS:
            continue
        if low.endswith(_KO_VERB_ADJ_ENDINGS) or low.endswith(_KO_INFO_SUFFIXES) or (len(low) >= 3 and low.endswith("법")):
            continue
        # 슬라이드가 있으면 본문/필수개념에도 등장하는 핵심 주체(인물/브랜드)만 앵커로 채택
        if slides:
            if not re.search(rf"(?<![가-힣]){re.escape(low)}", slide_blob):
                continue
        anchors.add(low)

    if not anchors:
        return anchors

    # 앵커와 함께 짝지어진 소속/그룹명(예: '코요태 신지' -> '코요태') 및 반복 영문 고유명사 보강
    for s in (slides or []):
        for rc in (getattr(s, "required_concepts", None) or []):
            rc_low = str(rc).strip().lower()
            if any(a in rc_low for a in list(anchors)):
                for part in _clean_korean_tokens(rc_low):
                    p_low = part.lower()
                    if (
                        2 <= len(p_low) <= 6
                        and p_low not in _STOP_WORDS
                        and p_low not in _KO_CONCEPT_TRIGGERS
                        and p_low not in _GENERIC_INFO_WORDS
                        and not p_low.endswith(_KO_VERB_ADJ_ENDINGS)
                    ):
                        anchors.add(p_low)

    for en_p, cnt in en_proper_counts.items():
        if cnt >= 2:
            anchors.add(en_p)

    return anchors


_STYLE_SEARCH_SUFFIXES: dict[str, tuple[str, ...]] = {
    "photo": (),
    "illustration": ("illustration art", "일러스트 그림"),
    "webtoon": ("webtoon comic art", "웹툰 만화"),
    "art3d": ("3D render art", "3D 아트"),
    "typo_card": (),
}


@dataclass
class MediaFetchResult:
    """관련 사진 수집 결과."""

    image_paths: list[str] = field(default_factory=list)
    fetched_count: int = 0
    source_summary: str = ""
    candidate_count: int = 0
    url_by_path: dict[str, str] = field(default_factory=dict)


@dataclass
class _Candidate:
    source_tag: str
    url: str
    meta_text: str = ""
    trusted_source: bool = False


def extract_youtube_video_id(url: str) -> str:
    """유튜브 URL에서 11자리 videoId를 추출합니다."""
    s = (url or "").strip()
    if not s:
        return ""
    m = re.search(r"(?:v=|/v/|youtu\.be/|/shorts/|/embed/)([a-zA-Z0-9_-]{11})", s)
    return m.group(1) if m else ""


def _clean_korean_tokens(text: str) -> list[str]:
    clean = re.sub(r"https?://\S+", " ", text or "")
    clean = re.sub(r"[\[\]()\"'“”‘’<>|•·,.:;!?~…/]+", " ", clean)
    tokens: list[str] = []
    for raw_w in clean.split():
        w = raw_w.strip()
        w = re.sub(r"(에서|으로|까지|부터|에게|한테|에는|에도|과는|와는|이란|라는|들이|제가|가|이|은|는|을|를|의|에|와|과|도|만)$", "", w)
        if len(w) >= 2 and w not in _STOP_WORDS and not w.isdigit():
            tokens.append(w)
    return list(dict.fromkeys(tokens))


def _trigger_in_text(trigger: str, low_text: str) -> bool:
    """짧은 한국어/영문 낱말이 다른 단어의 부분 문자열(예: '전세계'에 '전세')로 오매칭되지 않도록 앞뒤 경계를 검사합니다."""
    t = trigger.lower().strip()
    if not t:
        return False
    if len(t) <= 2:
        if re.fullmatch(r"[a-z0-9]+", t):
            return bool(re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", low_text))
        return bool(
            re.search(
                rf"(?<![가-힣a-z0-9]){re.escape(t)}(?:$|[^가-힣a-z0-9]|(?:은|는|이|가|을|를|의|에|로|과|와|도|만|들)(?![가-힣]))",
                low_text,
            )
        )
    return t in low_text


def extract_visual_keywords(text: str, topic_title: str = "") -> dict[str, object]:
    """대본/제목에서 실제 눈에 보이는 시각 키워드와 한→영 검색어·동의어 풀을 추출합니다."""
    combined = f"{topic_title} {text}".strip()
    low = combined.lower()

    en_queries: list[str] = []
    ko_visual_queries: list[str] = []
    ko_keywords: list[str] = []
    synonyms: set[str] = set()

    # 따옴표 안 키워드: 장면이 되는 개념 매핑이 있으면 뒤로(비유적 낱말 «철퇴» 같은 것이 검색을 엉뚱하게 이끄는 것 방지)
    quoted_kw: list[str] = []
    for q in re.findall(r"['\"‘“]([^'\"’”]{2,18})['\"’”]", combined):
        qc = re.sub(r"\s+", " ", q).strip()
        if qc and qc not in _STOP_WORDS:
            quoted_kw.append(qc)

    # 한→영 정밀 시각 개념 매핑 (긴 구문이 먼저 매칭되고 하위 중복 단어는 제외)
    for triggers, en_phrase, syns, ko_phrase in _KO_VISUAL_CONCEPT_MAP:
        matched_t = next((t for t in triggers if _trigger_in_text(t, low)), "")
        if matched_t:
            if en_phrase not in en_queries:
                en_queries.append(en_phrase)
            if ko_phrase and ko_phrase not in ko_visual_queries:
                ko_visual_queries.append(ko_phrase)
            if len(matched_t) >= 2 and not any(matched_t in existing for existing in ko_keywords):
                ko_keywords.append(matched_t)
            for t in triggers:
                if _trigger_in_text(t, low) and len(t) >= 2:
                    synonyms.add(t.lower())
            for s in syns:
                synonyms.add(s.lower())

    # 일반 명사 토큰 보강
    for tok in _clean_korean_tokens(combined):
        if tok not in ko_keywords and not any(tok in existing for existing in ko_keywords):
            ko_keywords.append(tok)
        synonyms.add(tok.lower())

    for generic_syn in ("korean", "korea", "middle", "aged", "person", "people", "lifestyle", "system"):
        synonyms.discard(generic_syn)

    # 개념 매핑이 있었으면 따옴표 단어는 뒤로, 없으면(고유명사일 수 있음) 맨 앞으로
    for qc in quoted_kw:
        if qc in ko_keywords:
            ko_keywords.remove(qc)
        if en_queries:
            ko_keywords.append(qc)
        else:
            ko_keywords.insert(0, qc)
            synonyms.add(qc.lower())

    # 영문 단어 및 AI가 생성한 영문 장면 구문(visual_query) 추출
    _role_meta_tokens = {
        "hook", "cover", "fact", "insight", "twist", "conclusion", "checklist",
        "photo", "image", "slide", "intro", "background", "summary", "cta",
        "news", "point", "reaction", "detail", "problem", "action", "google",
    }
    for en_tok in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", combined):
        low_tok = en_tok.lower()
        if low_tok not in _role_meta_tokens:
            synonyms.add(low_tok)

    for en_phrase_m in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}(?:\s+[A-Za-z][A-Za-z0-9_-]{2,}){1,4}", text or ""):
        cleaned_words = [
            w for w in en_phrase_m.split()
            if w.lower() not in _role_meta_tokens
        ]
        if len(cleaned_words) >= 2:
            phrase = " ".join(cleaned_words[:4])
            if phrase not in en_queries:
                en_queries.append(phrase)

    allow_years: set[int] = set()
    for ym in re.findall(r"\b(20\d{2})\b", topic_title or ""):
        allow_years.add(int(ym))
    allow_corona = any(cw in (topic_title or "").lower() for cw in _CORONA_NOISE_WORDS)

    return {
        "en_queries": en_queries,
        "ko_visual_queries": ko_visual_queries,
        "ko_keywords": ko_keywords[:6],
        "synonyms": synonyms,
        "allow_vehicle": any(h in low for h in _VEHICLE_TOPIC_HINTS),
        "allow_game_anime": any(h in low for h in _GAME_ANIME_TOPIC_HINTS),
        "allow_years": allow_years,
        "allow_corona": allow_corona,
    }


def _build_search_queries(
    raw_query: str,
    media_query: str = "",
    image_style: str = "photo",
    slide_texts: Iterable[str] | None = None,
    visual_query_en: str = "",
    required_concepts: Iterable[str] | None = None,
) -> tuple[list[str], list[str], dict[str, object]]:
    """한국어 핵심 검색어, 영문 시각 검색어, 관련성 판별 정보를 함께 생성합니다."""
    extra_text = " ".join(t for t in (slide_texts or []) if t)
    vq_en_clean = (visual_query_en or "").strip()
    vk = extract_visual_keywords(f"{vq_en_clean} {media_query} {extra_text}".strip(), topic_title=raw_query)

    synonyms: set[str] = set(vk.get("synonyms") or set())  # type: ignore[arg-type]
    req_set: set[str] = set()
    if vq_en_clean:
        for tok in re.findall(r"[a-zA-Z]{3,}", vq_en_clean):
            low = tok.lower()
            synonyms.add(low)
            req_set.add(low)
    for rc in (required_concepts or []):
        rc_s = str(rc).strip().lower()
        if len(rc_s) >= 2:
            synonyms.add(rc_s)
            req_set.add(rc_s)
            for tok in re.findall(r"[a-zA-Z]{3,}|[가-힣]{2,}", rc_s):
                synonyms.add(tok)
                req_set.add(tok)
    vk["synonyms"] = synonyms
    vk["required_concepts"] = req_set

    ko_queries: list[str] = []
    mq = (media_query or "").strip()
    if mq and len(mq) <= 32:
        ko_queries.append(mq)

    # 구체 시각 개념 매핑에서 나온 안전한 한국어 검색어 + 주제 핵심 명사(인물·브랜드) 결합
    ko_visual = list(vk.get("ko_visual_queries") or [])  # type: ignore[arg-type]
    ko_kw = list(vk["ko_keywords"])  # type: ignore[arg-type]
    if ko_kw:
        if len(ko_kw) >= 2:
            ko_queries.append(" ".join(ko_kw[:2]))
        if ko_visual and ko_kw[0] not in ko_visual[0]:
            ko_queries.append(f"{ko_kw[0]} {ko_visual[0].split()[0]}".strip())
    for vq in ko_visual[:2]:
        ko_queries.append(vq)
    if not ko_visual and ko_kw:
        ko_queries.append(ko_kw[0])

    en_queries = list(vk["en_queries"])  # type: ignore[arg-type]
    if vq_en_clean:
        en_queries = [vq_en_clean] + [q for q in en_queries if q.lower() != vq_en_clean.lower()]
    style_key = normalize_image_style(image_style)
    suffixes = _STYLE_SEARCH_SUFFIXES.get(style_key, ())

    if suffixes:
        styled_ko: list[str] = []
        if ko_queries:
            styled_ko.append(f"{ko_queries[0]} {suffixes[-1]}".strip())
        styled_ko.extend(ko_queries)
        for q in ko_queries[1:2]:
            styled_ko.append(f"{q} {suffixes[-1]}".strip())
        ko_queries = styled_ko

        styled_en: list[str] = []
        if en_queries:
            styled_en.append(f"{en_queries[0]} {suffixes[0]}".strip())
        styled_en.extend(en_queries)
        for q in en_queries[1:2]:
            styled_en.append(f"{q} {suffixes[0]}".strip())
        en_queries = styled_en

    ko_queries = list(dict.fromkeys(q for q in ko_queries if q))
    en_queries = list(dict.fromkeys(q for q in en_queries if q))
    return ko_queries, en_queries, vk


def _has_outdated_year_or_corona(
    url: str,
    meta_text: str = "",
    *,
    allow_years: set[int] | None = None,
    allow_corona: bool = False,
) -> bool:
    """URL·메타텍스트에 코로나 키워드나 현재 연도 이전(2018~작년) 과거 연도 표기가 있으면 차단합니다."""
    combined = f"{urllib.parse.unquote(url or '')} {meta_text or ''}".lower()
    if not allow_corona and any(cw in combined for cw in _CORONA_NOISE_WORDS):
        return True

    cur_year = datetime.now().year
    allowed = allow_years or set()
    for y in range(2018, cur_year):
        if y in allowed:
            continue
        ys = str(y)
        y2 = ys[2:]
        # URL 경로/파일명 날짜 패턴: /2024/, /2025/, 20240516, _2024, -2025 등
        if re.search(rf"(?:^|[/_\-\s\.\(\[]){ys}(?:[/_\-\s\.\)\]]|[01]\d[0-3]\d|년)", combined):
            return True
        # 텍스트 내 축약 연도 표기: 24년, 25년, 25.12.11 등
        if re.search(rf"(?:^|[^0-9]){y2}(?:년|년도)(?![0-9])", combined):
            return True
        if re.search(rf"(?:^|[^0-9])['’`]?{y2}\.(?:0?[1-9]|1[0-2])\.", combined):
            return True
    return False


def _is_blocked_url_or_meta(
    url: str,
    meta_text: str = "",
    *,
    allow_vehicle: bool = False,
    allow_game_anime: bool = False,
    allow_years: set[int] | None = None,
    allow_corona: bool = False,
) -> bool:
    """로고/아이콘/배너/백과사전 잡음/과거연도·코로나/주제 무관 사물 여부를 검사합니다."""
    url_low = (url or "").lower()
    combined = f"{url_low} {(meta_text or '').lower()}"
    if any(p in combined for p in _SKIP_URL_PATTERNS):
        return True
    if any(p in combined for p in ("lorem", "ipsum", "mockup", "placeholder", "magazine_cover", "magazine cover", "sample_text", "cover_page", "cover page", "assignment", "brochure", "flyer", "infographic", "diagram", "인포그래픽", "다이어그램", "blogfiles.naver.net", "cafefiles.naver.net", "postfiles.pstatic.net", "pinimg.com")):
        return True
    if any(p in combined for p in _ENCYCLOPEDIA_NOISE_PATTERNS):
        return True
    if _has_outdated_year_or_corona(url, meta_text, allow_years=allow_years, allow_corona=allow_corona):
        return True
    if not allow_game_anime and any(p in combined for p in _OFFTOPIC_NOISE_PATTERNS):
        return True
    if not allow_vehicle:
        tokens = set(re.findall(r"[a-z0-9가-힣]+", combined))
        if any(w in tokens for w in _VEHICLE_BLOCK_WORDS):
            return True
    return False


def score_candidate_relevance(
    url: str,
    meta_text: str,
    vk: dict[str, object],
    *,
    trusted_source: bool = False,
    source_tag: str = "",
) -> int:
    """후보 이미지의 메타데이터(title/alt/filename/url)가 주제·대본과 실제로 일치하는지 점수화합니다."""
    allow_vehicle = bool(vk.get("allow_vehicle", False))
    allow_game_anime = bool(vk.get("allow_game_anime", False))
    allow_years = vk.get("allow_years") if isinstance(vk.get("allow_years"), set) else set()
    allow_corona = bool(vk.get("allow_corona", False))
    if _is_blocked_url_or_meta(
        url,
        meta_text,
        allow_vehicle=allow_vehicle,
        allow_game_anime=allow_game_anime,
        allow_years=allow_years,
        allow_corona=allow_corona,
    ):
        return -999

    if trusted_source:
        return 12

    combined = f"{meta_text} {urllib.parse.unquote(url)}".lower()
    synonyms: set[str] = set(vk.get("synonyms") or set())  # type: ignore[arg-type]
    if not synonyms:
        return 0

    hits = 0
    en_hits = 0
    _KO_BOUNDARY_SUFFIX = r"(?:$|[^가-힣]|(?:은|는|이|가|을|를|의|에|와|과|도|만|씨|님|측|랑|들|에서|으로|까지|부터)(?![가-힣]))"
    entity_anchors: set[str] = set(vk.get("entity_anchors") or set())  # type: ignore[arg-type]

    def _ko_token_match(tok: str, text_low: str, *, strict: bool = False) -> bool:
        if strict or tok in entity_anchors:
            return bool(re.search(rf"(?<![가-힣]){re.escape(tok)}{_KO_BOUNDARY_SUFFIX}", text_low))
        if tok == "전세":
            return bool(re.search(rf"(?<![가-힣])전세(?!계)|전세{_KO_BOUNDARY_SUFFIX}", text_low))
        return bool(re.search(rf"(?<![가-힣]){re.escape(tok)}|{re.escape(tok)}{_KO_BOUNDARY_SUFFIX}", text_low))

    for syn in synonyms:
        if not syn or len(syn) < 2:
            continue
        if re.fullmatch(r"[a-z0-9_-]+", syn):
            if re.search(rf"(?<![a-z0-9]){re.escape(syn)}(?![a-z0-9])", combined):
                hits += 2
                en_hits += 2
        elif len(syn) <= 4 and re.fullmatch(r"[가-힣]+", syn):
            if _ko_token_match(syn, combined):
                hits += 2
        else:
            if syn in combined:
                hits += 2

    if entity_anchors:
        ko_anchor_hits = 0
        en_anchor_hits = 0
        for anc in entity_anchors:
            if re.fullmatch(r"[a-z0-9_-]+", anc):
                if re.search(rf"(?<![a-z0-9]){re.escape(anc)}(?![a-z0-9])", combined):
                    en_anchor_hits += 1
            elif re.fullmatch(r"[가-힣]+", anc):
                if _ko_token_match(anc, combined, strict=True):
                    ko_anchor_hits += 1
            elif anc in combined:
                ko_anchor_hits += 1
        if ko_anchor_hits == 0 and en_anchor_hits == 0:
            return 0
        # 한국어 인물/엔티티 앵커가 있는 주제에서 빙/위키 영문 검색이 동명이인(예: Shinji Kagawa 등)만 잡는 것 방지
        has_ko_anchor = any(re.fullmatch(r"[가-힣]+", a) for a in entity_anchors)
        if has_ko_anchor and ko_anchor_hits == 0 and en_anchor_hits == 1 and hits < 4:
            return 0
        if ko_anchor_hits >= 1:
            hits += 2

    req_concepts: set[str] = set(vk.get("required_concepts") or set())  # type: ignore[arg-type]
    allow_animal = any(k in combined for k in ())  # checked below against vk
    _WILD_ANIMAL_NOISE = (
        "elephant", "giraffe", "lion", "tiger", "zebra", "monkey", "gorilla",
        "wildlife", "safari", "zoo", "savanna", "herd", "코끼리", "사자", "호랑이", "야생동물",
    )
    vk_text = " ".join(str(x) for x in (list(synonyms) + list(req_concepts))).lower()
    is_animal_topic = any(a in vk_text for a in ("animal", "wildlife", "pet", "dog", "cat", "zoo", "동물", "강아지", "고양이", "반려"))
    if not is_animal_topic and any(w in combined for w in _WILD_ANIMAL_NOISE):
        return -999

    req_hits = 0
    if req_concepts:
        for rc in req_concepts:
            if re.fullmatch(r"[a-z0-9_-]+", rc):
                if re.search(rf"(?<![a-z0-9]){re.escape(rc)}(?![a-z0-9])", combined):
                    req_hits += 1
            elif len(rc) <= 4 and re.fullmatch(r"[가-힣]+", rc):
                if _ko_token_match(rc, combined):
                    req_hits += 1
            elif rc in combined:
                req_hits += 1
        # 필수 개념은 전부(3개 이상이면 2개 이상) 맞아야 한다 — 하나만 맞아도 통과시키면 엉뚱한 사진이 들어간다
        if req_hits >= min(2, len(req_concepts)):
            hits += 2
        else:
            # 보수적 화이트리스트: 필수 개념이 지정됐는데 1개도 안 맞으면 웹 사진 차단
            return 0

    if not trusted_source and "ytimg.com" in combined and (source_tag.startswith("네이버") or source_tag.startswith("빙")):
        return 0

    # 네이버·빙·유튜브 등 비신뢰 웹 검색은 블로그/카페/쇼핑몰/핀터레스트 잡음을 차단하고 핵심 개념이 맞을 때만 채택
    _BLOG_NOISE_DOMAINS = (
        "blog.naver", "cafe.naver", "post.naver", "shopping.naver", "kin.naver",
        "blogfiles.naver.net", "cafefiles.naver.net", "postfiles.pstatic.net", "blogpfthumb",
        "pinimg.com", "i.pinimg.com", "daumcdn.net/cfile",
        "tistory.com", "daum.net/cafe", "brunch.co.kr", "blog.", "egloos",
        "googleusercontent.com", "gstatic.com",
    )
    _NEWS_DOMAINS = (
        "news", "entertain", "yonhap", "yna.co.kr", "chosun", "joongang", "donga", "hankyung",
        "mk.co.kr", "sbs.co.kr", "kbs.co.kr", "imbc.com", "jtbc", "ytn.co.kr", "mbn.co.kr",
        "imgnews.pstatic.net", "newsis.com", "news1.kr", "edaily.co.kr", "mt.co.kr",
        "seoul.co.kr", "heraldcorp.com", "asiae.co.kr", "fnnews.com", "kmib.co.kr",
        "khan.co.kr", "hani.co.kr", "nocutnews.co.kr", "spotvnews", "osen.co.kr",
        "xportsnews", "mydaily", "starnews", "tenasia", "dispatch.co.kr", "tvreport",
        "sportschosun", "sportsseoul", "hankookilbo", "sedaily.com", "etnews.com", "zdnet.co.kr",
    )
    cur_year_str = str(datetime.now().year)
    if cur_year_str in combined and hits > 0:
        hits += 4

    if source_tag.startswith("네이버"):
        if any(bd in combined for bd in _BLOG_NOISE_DOMAINS):
            return 0
        if any(nd in combined for nd in _NEWS_DOMAINS) and hits >= 2:
            return max(hits, 6)
        return hits if hits >= 4 else 0

    if source_tag.startswith("유튜브"):
        return hits if hits >= 4 else 0

    if source_tag.startswith("빙"):
        if any(bd in combined for bd in _BLOG_NOISE_DOMAINS):
            return 0
        if en_hits >= 2 and hits >= 4:
            return hits
        if en_hits >= 2 and len(vk.get("en_queries") or []) > 0:
            return 4
        return hits if hits >= 4 else 0

    return hits


_SSL_CTX = None


def _ssl_context():
    """윈도우 인증서 저장소로 확인한다(중간 인증서를 빠뜨린 국내 언론사도 열림). 없으면 기본 확인."""
    global _SSL_CTX
    if _SSL_CTX is None:
        import ssl

        try:
            import truststore

            _SSL_CTX = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except Exception:
            _SSL_CTX = ssl.create_default_context()
    return _SSL_CTX


def _http_get_bytes(
    url: str,
    timeout: int = 6,
    max_bytes: int = 8 * 1024 * 1024,
    user_agent: str = USER_AGENT,
    referer: str = "",
) -> tuple[bytes, str]:
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_context()) as resp:
        final_url = resp.geturl() or url
        data = resp.read(max_bytes)
        return data, final_url


def resolve_google_news_url(url: str, timeout: int = 10) -> str:
    """news.google.com 기사 주소를 실제 언론사 기사 주소로 바꿉니다. 실패하면 빈 문자열."""
    m = re.search(r"news\.google\.com/(?:rss/)?articles/([A-Za-z0-9_\-]+)", url or "")
    if not m:
        return url if url.startswith("http") and "news.google.com" not in url else ""
    aid = m.group(1)
    try:
        raw, _ = _http_get_bytes(f"https://news.google.com/articles/{aid}", timeout=timeout, max_bytes=2 * 1024 * 1024)
        page = raw.decode("utf-8", errors="replace")
        sg = re.search(r'data-n-a-sg="([^"]+)"', page)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page)
        if not (sg and ts):
            logging.warning("구글 뉴스 주소 풀기 실패(서명 없음): %s", aid[:20])
            return ""
        inner = json.dumps([
            "garturlreq",
            [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
            aid, int(ts.group(1)), sg.group(1),
        ])
        body = "f.req=" + urllib.parse.quote(json.dumps([[["Fbv4je", inner, None, "generic"]]]))
        req = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute",
            data=body.encode("utf-8"),
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            txt = resp.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
        arr = json.loads(txt.split("\n\n", 1)[1])[:-2]
        real = str(json.loads(arr[0][2])[1])
        return real if real.startswith("http") else ""
    except Exception as exc:
        logging.warning("구글 뉴스 주소 풀기 실패: %s", exc)
        return ""


_ARTICLE_IMG_SKIP = ("/layout/", "/common/", "logo", "icon", "banner", "btn", "button", "sprite", "blank", "spacer", "profile", "reporter", "ad_", "/ads/", "favicon", "share", "sns", "kakao", "facebook", "twitter")


_BODY_START = re.compile(
    r"""(itemprop=["']articleBody["']|id=["'](?:article-view-content-div|articleBody|articeBody|newsct_article|dic_area|article_body|articletxt|news_body_area|textBody)["']"""
    r"""|class=["'][^"']*(?:article[_-]?body|articleBody|article_txt|article-text|news[_-]?body|view[_-]?con|story-news|news_view|par|view_txt)[^"']*["'])""",
    re.IGNORECASE,
)
_BODY_END = re.compile(r"(관련\s*기사|관련\s*뉴스|많이\s*본|인기\s*기사|추천\s*기사|최신\s*기사|related[-_ ]?(?:news|article)|copyright\s*ⓒ|무단\s*전재)", re.IGNORECASE)


def _article_body_html(page: str) -> str | None:
    """기사 본문 영역 HTML(시작 표식부터 «관련 기사»·저작권 문구 전까지). 못 찾으면 None."""
    m = _BODY_START.search(page)
    if not m:
        return None
    seg = page[m.start(): m.start() + 120_000]
    e = _BODY_END.search(seg, 200)
    return seg[: e.start()] if e else seg


def fetch_article_images(url: str, timeout: int = 8, limit: int = 10, *, captions: dict[str, str] | None = None) -> list[str]:
    """기사 본문의 대표 사진(og:image)과 본문 사진 주소를 모읍니다(로고·아이콘·광고 제외)."""
    if not url or not url.startswith("http"):
        return []
    found = _fetch_og_images(url, timeout)
    try:
        raw, final_url = _http_get_bytes(url, timeout=timeout, max_bytes=2 * 1024 * 1024)
        page = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        logging.warning("기사 사진 읽기 실패(%s): %s", url, exc)
        return found[:limit]
    page = re.sub(r"<(script|style|noscript|header|footer|nav|aside)[^>]*>.*?</\1>", " ", page, flags=re.IGNORECASE | re.DOTALL)
    # 기사 본문 안의 사진만 쓴다 — 옆·아래에 붙은 다른 기사(관련 기사·많이 본 뉴스) 사진은 처음부터 뺀다
    body = _article_body_html(page)
    if body is None:
        return found[:limit]  # 본문을 못 찾으면 대표 사진(og:image)만
    page = body
    for m in re.finditer(r"<img[^>]+?(?:data-src|src)=[\"']([^\"']+)[\"']", page, flags=re.IGNORECASE):
        u = html.unescape(m.group(1)).strip()
        if u.startswith("//"):
            u = "https:" + u
        elif not u.startswith("http"):
            u = urllib.parse.urljoin(final_url, u)
        low = u.lower()
        if u.startswith("http") and not low.endswith((".gif", ".svg")) and not any(k in low for k in _ARTICLE_IMG_SKIP):
            if captions is not None:
                # Only metadata attached to this exact image. Do not use the article headline.
                end = page.find(">", m.end())
                tag = page[m.start():end] if end >= 0 else m.group()
                alt = re.search(r"""\s(?:alt|title)\s*=\s*(["'])(.*?)\1""", tag, re.I | re.S)
                evidence = [alt.group(2)] if alt else []
                start = page.lower().rfind("<figure", 0, m.start())
                stop = page.lower().find("</figure>", m.end())
                if start >= 0 and stop > start and stop - start < 12000:
                    block = page[start:stop]
                    if len(re.findall(r"<img\b", block, re.I)) == 1 and "</figure>" not in block.lower():
                        cap = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption>", block, re.I | re.S)
                        if cap:
                            evidence.append(re.sub(r"<[^>]*>", " ", cap.group(1)))
                if evidence:
                    captions[u] = " ".join(html.unescape(" ".join(evidence)).split())[:450]
            found.append(u)
    return list(dict.fromkeys(found))[:limit]


def _fetch_og_images(url: str, timeout: int = 6) -> list[str]:
    """기사/웹페이지 URL에서 og:image, twitter:image 메타 태그 URL을 추출합니다."""
    if not url or not url.startswith("http"):
        return []
    try:
        raw, final_url = _http_get_bytes(url, timeout=timeout, max_bytes=1024 * 1024)
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        logging.debug("og:image 조회 실패(%s): %s", url, exc)
        return []

    found: list[str] = []
    patterns = (
        r'<meta[^>]+(?:property|name)=["\'](?:og:image|og:image:secure_url|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|og:image:secure_url|twitter:image)["\']',
    )
    for pat in patterns:
        for m in re.findall(pat, text, flags=re.IGNORECASE):
            u = html.unescape(m).strip()
            if u.startswith("//"):
                u = "https:" + u
            elif u.startswith("/"):
                u = urllib.parse.urljoin(final_url, u)
            if u.startswith("http") and not any(g in u.lower() for g in ("news.google.com", "googleusercontent.com", "gstatic.com")):
                found.append(u)
    return list(dict.fromkeys(found))


def _extract_article_paragraphs(html_text: str) -> str:
    """HTML 본문에서 스크립트·메뉴를 제외한 실제 기사 문단 핵심 문장을 추출합니다."""
    cleaned = re.sub(r"<(script|style|noscript|header|footer|nav|aside)[^>]*>.*?</\1>", " ", html_text, flags=re.IGNORECASE | re.DOTALL)
    paras: list[str] = []
    for pm in re.finditer(r"<p[^>]*>(.*?)</p>", cleaned, flags=re.IGNORECASE | re.DOTALL):
        raw_p = re.sub(r"<[^>]+>", " ", pm.group(1))
        txt = re.sub(r"\s+", " ", html.unescape(raw_p)).strip()
        if len(txt) < 25:
            continue
        if any(skip in txt for skip in ("무단 전재", "재배포 금지", "기자 =", "Copyright", "저작권", "구독하기", "로그인")):
            continue
        paras.append(txt)
        if sum(len(x) for x in paras) >= 560:
            break
    return " ".join(paras)[:600].strip()


def fetch_source_rich_context(url: str, timeout: int = 5) -> str:
    """기사 URL 본문 요약 또는 유튜브 제목·설명을 timeout=8 내에 추출합니다."""
    if not url or not url.startswith("http"):
        return ""
    vid = extract_youtube_video_id(url)
    if vid:
        try:
            yt_url = f"https://www.youtube.com/watch?v={vid}"
            raw, _ = _http_get_bytes(yt_url, timeout=timeout, max_bytes=1024 * 1024)
            text = raw.decode("utf-8", errors="replace")
            parts: list[str] = []
            mt = re.search(r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', text, flags=re.IGNORECASE)
            if mt:
                parts.append(html.unescape(mt.group(1)).strip())
            md = re.search(r'"shortDescription":"((?:[^"\\]|\\.)*)"', text)
            if md:
                try:
                    desc = json.loads('"' + md.group(1) + '"')  # 한글이 깨지지 않게 JSON 문자열로 푼다
                except Exception:
                    desc = md.group(1)
                desc = re.sub(r"https?://\S+", "", desc)
                desc = re.sub(r"\s+", " ", desc).strip()
                if desc:
                    parts.append(desc[:1500])  # 플레이리스트 곡 목록이 잘리지 않게 넉넉히
            return " | ".join(p for p in parts if p)[:1700]
        except Exception:
            return ""

    try:
        raw, _ = _http_get_bytes(url, timeout=timeout, max_bytes=768 * 1024)
        text = raw.decode("utf-8", errors="replace")
    except Exception:
        return ""

    snippets: list[str] = []
    m_desc = re.search(
        r'<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']',
        text,
        flags=re.IGNORECASE,
    )
    if not m_desc:
        m_desc = re.search(
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:name|property)=["\'](?:description|og:description)["\']',
            text,
            flags=re.IGNORECASE,
        )
    if m_desc:
        desc = re.sub(r"\s+", " ", html.unescape(m_desc.group(1))).strip()
        if len(desc) >= 16 and not any(gn in desc for gn in ("Google 뉴스가 전세계", "Google News", "comprehensive up-to-date news")):
            snippets.append(desc[:220])

    body_para = _extract_article_paragraphs(text)
    if body_para and not any(gn in body_para for gn in ("Google 뉴스가 전세계", "comprehensive up-to-date news")):
        snippets.append(body_para[:420])

    return " ".join(snippets)[:600].strip()


def fetch_article_snippet(url: str, timeout: int = 8) -> str:
    """기사 URL에서 제목·요약 메타 설명 및 본문 핵심을 추출합니다."""
    return fetch_source_rich_context(url, timeout=timeout)[:260]


def _search_youtube_thumbnails(query: str, limit: int = 8, timeout: int = 6) -> list[_Candidate]:
    """유튜브 검색 결과에서 영상 제목 메타데이터와 고화질 썸네일을 함께 추출합니다."""
    if not query:
        return []
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query)
    try:
        raw, _ = _http_get_bytes(url, timeout=timeout, max_bytes=2 * 1024 * 1024, referer="https://www.naver.com/")
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        logging.debug("유튜브 썸네일 검색 실패(%s): %s", query, exc)
        return []

    m = re.search(r"var ytInitialData = (\{.*?\});</script>", text)
    search_blob = m.group(1) if m else text
    out: list[_Candidate] = []
    seen_vids: set[str] = set()
    for vm in re.finditer(
        r'"videoRenderer":\{"videoId":"([a-zA-Z0-9_-]{11})".*?"title":\{"runs":\[\{"text":"([^"]+)"',
        search_blob,
    ):
        vid, title = vm.group(1), vm.group(2)
        if vid in seen_vids:
            continue
        seen_vids.add(vid)
        out.append(_Candidate("유튜브검색", f"https://i.ytimg.com/vi/{vid}/maxresdefault.jpg", meta_text=title))
        out.append(_Candidate("유튜브검색", f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", meta_text=title))
        if len(seen_vids) >= limit:
            break
    return out


def _search_bing_images(query: str, limit: int = 16, timeout: int = 6) -> list[_Candidate]:
    """Bing Images에서 동일 JSON 객체(murl+title+purl)를 파싱해 메타데이터와 함께 반환합니다."""
    if not query:
        return []
    url = (
        "https://www.bing.com/images/search?q="
        + urllib.parse.quote(query)
        + "&qft=+filterui:photo-photo&form=HDRSC2&first=1"
    )
    try:
        raw, _ = _http_get_bytes(url, timeout=timeout, max_bytes=2 * 1024 * 1024, referer="https://www.naver.com/")
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        logging.debug("공개 이미지 검색 실패(%s): %s", query, exc)
        return []

    out: list[_Candidate] = []
    for blob in re.findall(r'class="iusc"[^>]*m="(\{[^"]+\})"', text):
        try:
            d = json.loads(html.unescape(blob))
        except Exception:
            continue
        murl = str(d.get("murl") or "").strip()
        if not murl.startswith("http"):
            continue
        meta = f"{d.get('t') or ''} {d.get('purl') or ''}".strip()
        out.append(_Candidate("이미지검색", murl, meta_text=meta))
        if len(out) >= limit:
            break
    return out


def _search_naver_images(query: str, limit: int = 16, timeout: int = 6) -> list[_Candidate]:
    """네이버 이미지 검색에서 뉴스/에디토리얼 원본 이미지 URL을 수집합니다 (블로그/카페/쇼핑 잡음 차단)."""
    if not query:
        return []
    url = "https://search.naver.com/search.naver?where=image&query=" + urllib.parse.quote(query)
    try:
        raw, _ = _http_get_bytes(url, timeout=timeout, max_bytes=2 * 1024 * 1024, referer="https://www.naver.com/")
        text = raw.decode("utf-8", errors="replace")
    except Exception as exc:
        logging.debug("네이버 이미지 검색 실패(%s): %s", query, exc)
        return []

    _NOISE_HOSTS = (
        "shop", "shopping", "blogfiles.naver.net", "cafefiles.naver.net",
        "postfiles.pstatic.net", "blogpfthumb", "pinimg.com", "tistory.com",
        "daumcdn.net/cfile", "smartstore", "coupang",
    )
    out: list[_Candidate] = []
    for m in re.finditer(r'"originalUrl":"(https?://[^"]+)"(.{0,700})', text):
        u = m.group(1).replace("\\u002F", "/").strip()
        tail = m.group(2) or ""
        low = u.lower()
        if any(nh in low for nh in _NOISE_HOSTS):
            continue
        m_svc = re.search(r'"svcDtlCd":"([^"]*)"', tail)
        m_sec = re.search(r'"section":"([^"]*)"', tail)
        m_art = re.search(r'"artclTitle":"([^"]*)"', tail)
        svc = (m_svc.group(1) if m_svc else "").strip().upper()
        sec = (m_sec.group(1) if m_sec else "").strip().lower()
        if svc == "SHOP" or sec in ("blog", "cafe", "post", "kin", "shopping"):
            continue
        is_news = (sec == "news" or svc == "NEWS" or "imgnews." in low)
        real_title = ""
        if m_art:
            raw_art = m_art.group(1).replace("+", " ")
            try:
                real_title = html.unescape(urllib.parse.unquote(raw_art)).strip()
            except Exception:
                real_title = raw_art.strip()
        if not real_title:
            # 같은 항목(originalUrl 뒤쪽 꼬리) 안의 제목만 사용: 앞쪽 1500자를 거슬러 올라가면 이웃 기사 제목이 오매칭됨
            title_matches = list(re.finditer(r'"title":"((?:[^"\\]|\\.)*)"', tail))
            if title_matches:
                raw_t = title_matches[0].group(1)
                try:
                    real_title = html.unescape(json.loads(f'"{raw_t}"')).strip()
                except Exception:
                    real_title = html.unescape(raw_t.replace('\\"', '"')).strip()
        tag = "네이버뉴스" if is_news else "네이버이미지"
        # artclTitle/title(실제 기사 제목)만 메타로 사용해 동명이인(신지호)·타인(트럼프) 기사가 검색어로 거짓 통과하는 것을 차단
        meta = f"{real_title} {sec} {svc}".strip() if real_title else f"{sec} {svc}".strip()
        out.append(_Candidate(tag, u, meta_text=meta, trusted_source=False))
        if len(out) >= limit:
            break
    return out


def _search_wikimedia_images(query: str, limit: int = 8, timeout: int = 6) -> list[_Candidate]:
    """Wikimedia Commons 공개 API에서 제목·설명 메타데이터와 함께 실제 사진만 검색합니다."""
    if not query:
        return []
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": query,
            "gsrlimit": str(limit),
            "prop": "imageinfo",
            "iiprop": "url|size|extmetadata",
            "format": "json",
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    try:
        raw, _ = _http_get_bytes(url, timeout=timeout, max_bytes=1024 * 1024, user_agent=WIKIMEDIA_USER_AGENT)
        data = json.loads(raw.decode("utf-8", errors="replace"))
    except Exception as exc:
        logging.debug("Wikimedia 검색 실패(%s): %s", query, exc)
        return []

    pages = (data.get("query") or {}).get("pages") or {}
    out: list[_Candidate] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        w = int(info.get("width") or 0)
        h = int(info.get("height") or 0)
        img_url = str(info.get("url") or "")
        low = img_url.lower().split("?", 1)[0]
        if w < 400 or h < 250 or not img_url.startswith("http"):
            continue
        if not any(low.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
            continue
        ext_meta = info.get("extmetadata") or {}
        desc = (ext_meta.get("ImageDescription") or {}).get("value") or ""
        obj_name = (ext_meta.get("ObjectName") or {}).get("value") or ""
        title = str(page.get("title") or "")
        meta_clean = re.sub(r"<[^>]+>", " ", f"{title} {obj_name} {desc}")
        out.append(_Candidate("위키미디어", img_url, meta_text=meta_clean))
    return out


def trim_letterbox(rgb: Image.Image) -> Image.Image:
    """유튜브 4:3 썸네일(hqdefault) 등에 흔한 상하좌우 단색 검은/흰 여백 띠를 자동으로 잘라냅니다."""
    w, h = rgb.size
    if w < 120 or h < 120:
        return rgb
    px = rgb.load()
    max_trim_y = int(h * 0.24)
    max_trim_x = int(w * 0.20)
    step_x = max(1, w // 24)
    step_y = max(1, h // 24)

    def _is_bar_samples(samples: list[tuple[int, int, int]]) -> bool:
        n = len(samples)
        if n == 0:
            return False
        dark_cnt = sum(1 for r, g, b in samples if r < 28 and g < 28 and b < 28)
        bright_cnt = sum(1 for r, g, b in samples if r > 236 and g > 236 and b > 236)
        if dark_cnt >= int(n * 0.90) or bright_cnt >= int(n * 0.90):
            return True
        # 단색 여백 띠(회색/네이비 등 분산이 극히 작은 단색 바)도 감지
        r0, g0, b0 = samples[n // 2]
        flat_cnt = sum(
            1 for r, g, b in samples
            if abs(r - r0) < 12 and abs(g - g0) < 12 and abs(b - b0) < 12
        )
        return flat_cnt == n and (max(r0, g0, b0) < 42 or min(r0, g0, b0) > 225)

    def _is_bar_row(y: int) -> bool:
        return _is_bar_samples([px[x, y] for x in range(0, w, step_x)])

    def _is_bar_col(x: int) -> bool:
        return _is_bar_samples([px[x, y] for y in range(0, h, step_y)])

    top = 0
    while top < max_trim_y and _is_bar_row(top):
        top += 1
    bot = h
    while (h - bot) < max_trim_y and bot - 1 > top and _is_bar_row(bot - 1):
        bot -= 1
    left = 0
    while left < max_trim_x and _is_bar_col(left):
        left += 1
    right = w
    while (w - right) < max_trim_x and right - 1 > left and _is_bar_col(right - 1):
        right -= 1

    if (right - left) >= int(w * 0.62) and (bot - top) >= int(h * 0.52):
        if left > 0 or top > 0 or right < w or bot < h:
            return rgb.crop((left, top, right, bot))
    return rgb


def _trim_letterbox_bars(rgb: Image.Image) -> Image.Image:
    """하위 호환용 별칭: trim_letterbox()를 호출합니다."""
    return trim_letterbox(rgb)


def _download_and_validate_image(
    url: str,
    dest_path: Path,
    seen_hashes: set[str],
    min_w: int = 400,
    min_h: int = 250,
    timeout: int = 5,
) -> bool:
    """이미지를 내려받아 최소 해상도(400px 이상)와 정상 이미지 여부를 검증한 뒤 JPG로 저장합니다."""
    try:
        raw, _ = _http_get_bytes(
            url,
            timeout=timeout,
            max_bytes=8 * 1024 * 1024,
            user_agent=WIKIMEDIA_USER_AGENT if "wikimedia.org" in url else USER_AGENT,
        )
        if len(raw) < 4096:
            return False
        digest = hashlib.sha256(raw).hexdigest()[:16]
        if digest in seen_hashes:
            return False
        with Image.open(io.BytesIO(raw)) as im:
            rgb = _trim_letterbox_bars(im.convert("RGB"))
            w, h = rgb.size
            if w < min_w or h < min_h:
                return False
            ratio = max(w / max(1, h), h / max(1, w))
            if ratio > 3.6:
                return False
            # 흰 배경 로고·광고 배너·전단지 및 단색 카드뉴스/인포그래픽 고속 차단 (PIL 네이티브 연산)
            thumb = rgb.resize((48, 48), Image.Resampling.BILINEAR)
            white_cnt = sum(1 for r, g, b in thumb.getdata() if r > 235 and g > 235 and b > 235)
            if white_cnt > int(48 * 48 * 0.42):
                return False
            gray_small = rgb.resize((96, 96), Image.Resampling.BILINEAR).convert("L")
            if float(ImageStat.Stat(gray_small).stddev[0]) < 8.0:
                return False
            edge_std = float(ImageStat.Stat(gray_small.filter(ImageFilter.FIND_EDGES)).stddev[0])
            if edge_std < 4.5:
                return False
            from core.auto_qa_gate import _has_residual_letterbox
            if _has_residual_letterbox(rgb):
                return False
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            rgb.save(dest_path, format="JPEG", quality=92)
        seen_hashes.add(digest)
        return True
    except Exception:
        return False


def fetch_related_images(
    query: str,
    out_dir: Path,
    needed_count: int = 7,
    source_link: str = "",
    timeout: int = 6,
    media_query: str = "",
    image_style: str = "photo",
    slide_texts: Iterable[str] | None = None,
    exclude_urls: Iterable[str] | None = None,
    exclude_hashes: Iterable[str] | None = None,
    visual_query_en: str = "",
    required_concepts: Iterable[str] | None = None,
) -> MediaFetchResult:
    """한 장용 이미지를 구독 CLI 정밀 검색어 + 무료 스톡 + Vision 검수 파이프라인으로 수집합니다."""
    style_key = normalize_image_style(image_style)
    if style_key == "typo_card":
        return MediaFetchResult(
            image_paths=[],
            fetched_count=0,
            source_summary="글자 중심 카드 디자인 (사진 미사용)",
            candidate_count=0,
        )

    from core.carousel_maker import SlideSpec
    from core.image_pipeline import PipelineReport, select_images_for_slides

    texts = [str(t).strip() for t in (slide_texts or []) if t and str(t).strip()]
    body = texts[0] if texts else query
    slide = SlideSpec(
        title_or_body=body,
        visual_query_en=visual_query_en,
        required_concepts=list(required_concepts or []),
    )
    rep = PipelineReport()
    picked = select_images_for_slides(
        topic_title=media_query or query,
        slides=[slide],
        search_override=query,
        out_dir=out_dir,
        source_link=source_link,
        timeout=max(6, timeout),
        report=rep,
        exclude_urls=exclude_urls,
        exclude_hashes=exclude_hashes,
    )
    paths = [p for p, _u in picked.values()]
    return MediaFetchResult(
        image_paths=paths,
        fetched_count=len(paths),
        source_summary=" / ".join(rep.per_slide.values()) or "검증 통과 사진 없음",
        candidate_count=len(paths),
        url_by_path={p: u for p, u in picked.values()},
    )


def fetch_images_for_slides(
    topic_title: str,
    slides: list,
    out_dir: Path,
    source_link: str = "",
    timeout: int = 6,
    media_query: str = "",
    image_style: str = "photo",
    report: object | None = None,
) -> dict[int, tuple[str, str]]:
    """각 장의 실제 대본에 맞는 이미지를 정밀 검색어 → 무료 스톡 → 구독 Vision 검수 순서로 고릅니다."""
    style_key = normalize_image_style(image_style)
    if style_key == "typo_card" or not slides:
        return {}
    from core.image_pipeline import select_images_for_slides

    return select_images_for_slides(
        topic_title=topic_title,
        slides=slides,
        out_dir=out_dir,
        source_link=source_link,
        timeout=max(6, timeout),
        search_override=media_query,
        report=report,  # type: ignore[arg-type]
    )

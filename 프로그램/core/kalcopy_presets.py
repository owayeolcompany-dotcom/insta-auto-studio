"""칼카피 4대 캐러셀 프리셋 (실측 분석: 02_가이드/인스타_유튜브_캐러셀_칼카피_완전분석.md).

① story     스토리·썰 컷분할형  — 사진 위 + 검은 그라데이션 + 초록 세로바 2줄 자막 + n / N + 진행바 (실물 12장 실측)
② magazine  매거진 포토 이슈형  — 검정 카드 + 흰 테두리 사진틀 + 굵은 3줄(마지막 줄 노랑) (양산형 매거진 썸네일 실측)
③ senior    시니어·건강 초대형  — 아이보리 배경 + 초대형 남색 글씨 + 번호 배지 + 노랑 형광펜
④ dark_rank 다크 임팩트 랭킹형  — 딥블랙 + 큰 순위 숫자(역순 공개) + 1장 결과 숨김

사진이 있으면 모두 사진 위에 얹고(이미지 스타일 실사/그림체/웹툰/3D 톤 적용), 없으면 그라데이션 배경으로 대체합니다.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps, ImageStat

CANVAS_W = 1080
CANVAS_H = 1350

DEFAULT_TEMPLATE = "default"


@dataclass(frozen=True)
class KalcopyTemplate:
    key: str
    label: str
    desc: str
    cover_chars: int  # 1장 줄당 글자 수(대본 정리용 목표)
    body_chars: int  # 본문 줄당 글자 수
    ai_hint: str
    default_accent: str


KALCOPY_TEMPLATES: dict[str, KalcopyTemplate] = {
    "story": KalcopyTemplate(
        "story",
        "스토리·썰 컷분할형 (감동실화·썰·법률·예능)",
        "사진 위 + 검은 그라데이션 + 초록 세로바 2줄 자막 + 페이지 n / N + 진행바",
        11,
        13,
        "각 장은 12~14자씩 2줄(총 24~30자)의 짧은 자막 문장. 장마다 핵심 낱말 1개. 1장은 3줄 질문형 후킹으로 답을 숨긴다. "
        "구성: 후킹→상황→통념→위험→핵심3(한 장 한 가지)→반전→행동→한 줄 정리. 마지막 장은 저장·공유 유도.",
        "#22C55E",
    ),
    "magazine": KalcopyTemplate(
        "magazine",
        "매거진 포토 이슈형 (연예·이슈·뉴스·국뽕)",
        "검정 카드 + 흰 테두리 사진틀 + 굵은 3줄(마지막 줄 노랑) + 출처",
        11,
        12,
        "1장은 3줄 굵은 제목(줄당 9~12자)으로 어디·왜·누가·어떤 모습 중 하나를 숨긴 불친절한 질문형. 마지막 줄에 숨긴 궁금증. "
        "2장 이후는 사실 한 가지씩 2~3줄. 원본 기사 제목을 그대로 쓰지 말고, 같은 이슈 안에서 남들이 안 다룬 이야기로 쓴다.",
        "#FFD400",
    ),
    "senior": KalcopyTemplate(
        "senior",
        "시니어·건강 초대형 가독성형 (시니어·건강·정보)",
        "아이보리 배경 + 초대형 남색 굵은 글씨 + 번호 배지 01~ + 노랑 형광 밑줄",
        10,
        13,
        "한 장에 한 메시지만. 문장은 짧고 쉬운 말로 3~4줄(줄당 10~13자). 어려운 전문용어 금지, 숫자·실천법을 구체적으로. "
        "1장은 «이것 모르면 손해/위험» 같은 궁금증 질문. 마지막 장은 저장해 두고 가족에게 알리라는 문구.",
        "#E53935",
    ),
    "dark_rank": KalcopyTemplate(
        "dark_rank",
        "다크 임팩트 랭킹형 (TOP5·반전·유튜브 재가공)",
        "딥블랙 + 큰 순위 숫자(5위→1위 역순) + 포인트 빨강 + 1장 결과 숨김",
        10,
        12,
        "TOP N 랭킹 구성: 1장은 결과(1위)를 숨긴 제목, 본문은 N위부터 1위까지 역순으로 한 장에 한 항목(항목명 12자 이내+이유 한 줄). "
        "마지막 장에서 1위를 공개하고 저장·공유·팔로우 유도.",
        "#FF3B30",
    ),
}

# 화면 선택지: ("기본" + 칼카피 4종)
TEMPLATE_OPTIONS: list[tuple[str, str]] = [(DEFAULT_TEMPLATE, "기본 디자인 (기존)")] + [
    (k, t.label) for k, t in KALCOPY_TEMPLATES.items()
]

LAST_SLIDE_CTA = {
    "story": "저장해 두고 소중한 분께 바로 보내 주세요",
    "magazine": "저장 · DM 공유 · 팔로우하고 다음 이슈도 받아 보세요",
    "senior": "저장해 두고 가족 · 지인에게 꼭 보내 주세요",
    "dark_rank": "저장 · 친구에게 공유 — 다음 순위도 놓치지 마세요",
}

DEFAULT_FORBIDDEN_TOPICS: tuple[str, ...] = (
    "사망", "자살", "극단적 선택", "살인", "성범죄", "성폭력", "성추행",
    "미성년자 성", "아동학대", "음란물",
)


def has_forbidden_topic(text: str) -> str:
    """금지 소재(사망·성범죄·미성년자 사건 등) 포함 시 해당 키워드를 반환합니다."""
    low = (text or "").strip().lower()
    for kw in DEFAULT_FORBIDDEN_TOPICS:
        if kw in low:
            return kw
    return ""


# 2026 종합리포트 14유형 (100% 한글)
FORMAT_CATALOG: tuple[dict[str, object], ...] = (
    {
        "id": "fmt-01",
        "title": "실시간 이슈 · 매거진 우회 시선형",
        "badge": "조회수 최상위",
        "slides_range": (7, 12),
        "preset_key": "magazine",
        "structure": "1장 불친절 질문(핵심 1가지 숨김) → 2장 배경·공감 → 3~7장 숨겨진 사실·비하인드 → 후반 1/3 정답 공개 → 마지막 장 저장·공유 유도",
        "hook_formula": "남들이 다 쓰는 기사 제목 대신, 사건 이면의 의외의 인물·숫자·시점을 3줄 질문으로 찌른다",
        "cta_rule": "저장 · 친구에게 보내기 · 팔로우 유도",
    },
    {
        "id": "fmt-02",
        "title": "유튜브 대본 재가공 스토리형",
        "badge": "완독률 최상위",
        "slides_range": (9, 15),
        "preset_key": "story",
        "structure": "표지 1장(결말 숨김) + 본문 8장 이상(상황 → 오해 → 결정적 전환점 → 반전 → 여운)",
        "hook_formula": "3줄 요약 후킹으로 시선을 멈추고, 2~3장에서도 새로운 단서를 던져 재노출 시에도 넘기게 만든다",
        "cta_rule": "저장해 두고 다시 보기 · 지인 공유 유도",
    },
    {
        "id": "fmt-03",
        "title": "썸네일+릴스 혼합 · 인기 음원형",
        "badge": "삼중 노출",
        "slides_range": (4, 10),
        "preset_key": "magazine",
        "structure": "1장 강렬한 4:5 표지 → 2~8장 핵심 컷 요약 + 업로드 시 인기 음원 삽입(릴스 탭 동시 노출)",
        "hook_formula": "모바일 4:5 화면 꽉 채운 굵은 고딕 제목 + 노란 핵심어 박스",
        "cta_rule": "음원 추가 업로드 안내 + 저장·팔로우 유도",
    },
    {
        "id": "fmt-04",
        "title": "불친절한 호기심 갭 3줄 흑백형",
        "badge": "스와이프율 최강",
        "slides_range": (8, 14),
        "preset_key": "dark_rank",
        "structure": "1장 3줄 질문형 표지 → 2~6장 근거·사례 → 뒤 1/3 지점(7~10장) 핵심 정답 공개 → 마지막 장 정리",
        "hook_formula": "1장에 결론을 절대 쓰지 않고 «이것만은 몰랐죠?» 식으로 빈틈을 만든다",
        "cta_rule": "뒤 1/3 지점 정답 공개 후 저장·공유 유도",
    },
    {
        "id": "fmt-05",
        "title": "실용 정보 · 체크리스트 저장 유발형",
        "badge": "저장 9배",
        "slides_range": (10, 15),
        "preset_key": "senior",
        "structure": "1장 시한·숫자 표지 → 2장 공감 문제 → 3~12장 번호별 실천 체크리스트 → 마지막 장 저장·가족 공유",
        "hook_formula": "«언제까지·몇 가지·얼마 손해»처럼 구체적 숫자 2개 이상을 표지에 넣는다",
        "cta_rule": "나중에 꺼내 보도록 저장 + 가족·친구에게 바로 보내기",
    },
    {
        "id": "fmt-06",
        "title": "댓글 키워드 → DM 자동 안내형",
        "badge": "수익 전환 최상위",
        "slides_range": (7, 10),
        "preset_key": "story",
        "structure": "1장 무료 혜택/요약 예고 → 2~6장 핵심 맛보기 3가지 → 7~9장 댓글 키워드 참여 안내",
        "hook_formula": "«전체 표·체크리스트가 필요하면 댓글에 키워드 남기세요» 흐름으로 자연스럽게 연결",
        "cta_rule": "댓글에 특정 낱말 남기면 핵심 요약 보내드린다는 안내 문구",
    },
    {
        "id": "fmt-07",
        "title": "인간관계 · 심리 초공감 공유형",
        "badge": "DM 공유 1위",
        "slides_range": (5, 10),
        "preset_key": "story",
        "structure": "1장 찔리는 한 문장 → 2~6장 상황별 대사·심리 → 마지막 장 «이 사람에게 보내세요»",
        "hook_formula": "누군가 바로 떠올라 메시지로 보내고 싶어지는 구체적 말투·상황 묘사",
        "cta_rule": "좋아요보다 3~5배 힘센 친구·연인에게 바로 보내기 유도",
    },
    {
        "id": "fmt-08",
        "title": "데이터 · 수치 비교 요약형",
        "badge": "신뢰·협찬 강점",
        "slides_range": (7, 12),
        "preset_key": "dark_rank",
        "structure": "1장 충격 수치 비교 → 2~8장 1장 1숫자·비교표 → 마지막 장 한눈에 보는 요약",
        "hook_formula": "«64만·9배·30분»처럼 머리에 남는 숫자를 크게 키우고 짧은 해석 2줄만 붙인다",
        "cta_rule": "비교표 저장 유도 + 다음 통계 편 팔로우",
    },
    {
        "id": "fmt-09",
        "title": "전후 비교 · 대조 스와이프형",
        "badge": "전환율 최강",
        "slides_range": (6, 10),
        "preset_key": "magazine",
        "structure": "1장 극적인 전후 대비 → 2~7장 바뀐 기준과 핵심 차이 → 마지막 장 바로 따라하기",
        "hook_formula": "«예전 방식 vs 바뀐 방식»을 한 줄로 대비해 차이를 즉각 보여준다",
        "cta_rule": "저장 후 그대로 따라 해 보기 유도",
    },
    {
        "id": "fmt-10",
        "title": "단계별 따라하기 · 레시피·실행형",
        "badge": "재방문·저장 강세",
        "slides_range": (7, 12),
        "preset_key": "senior",
        "structure": "1장 완성 결과·시간(예: 10분) → 2장 준비물 → 3~9장 1단계씩 순서대로 → 마지막 장 저장",
        "hook_formula": "«재료 2개·10분 완성»처럼 진입 장벽이 낮고 바로 해볼 수 있는 약속",
        "cta_rule": "실전 때 다시 보도록 저장하기 유도",
    },
    {
        "id": "fmt-11",
        "title": "개념 해체 · 주의 신호 지적형",
        "badge": "전문직 신뢰 1위",
        "slides_range": (7, 10),
        "preset_key": "story",
        "structure": "1장 흔한 실수·경고 → 2~6장 놓치기 쉬운 위험 신호 3~5가지 → 7~9장 대처 순서",
        "hook_formula": "«이 단어 보이면 바로 멈추세요» 같은 실전 경고형 문장",
        "cta_rule": "피해 막기 위해 주변에 공유·저장 유도",
    },
    {
        "id": "fmt-12",
        "title": "흐름 연결 · 연속 컷 스토리형",
        "badge": "체류시간 극대화",
        "slides_range": (8, 15),
        "preset_key": "story",
        "structure": "1장 시선 고정 → 2~11장 앞 장의 끝말을 다음 장이 자연스럽게 이어받는 연속 호흡",
        "hook_formula": "각 장 끝을 살짝 열어두어 손가락이 저절로 다음 장으로 넘어가게 만든다",
        "cta_rule": "끝까지 넘긴 독자에게 한 줄 핵심 정리 + 저장",
    },
    {
        "id": "fmt-13",
        "title": "메모장 · 노트 날것 감성형",
        "badge": "신뢰감 급상승",
        "slides_range": (5, 9),
        "preset_key": "senior",
        "structure": "종이·메모지 질감 + 번호 배지 + 형광 밑줄로 꾸밈 없이 핵심만 콕 짚는 카드",
        "hook_formula": "화려한 광고 느낌을 빼고 진짜 노트 정리한 듯한 담백한 문장",
        "cta_rule": "메모 저장해 두고 필요할 때 꺼내 보기",
    },
    {
        "id": "fmt-14",
        "title": "선택형 퀴즈 · 참여 유도형",
        "badge": "댓글 폭증",
        "slides_range": (8, 12),
        "preset_key": "dark_rank",
        "structure": "1장 퀴즈 질문 → 2~7장 보기·함정 풀이 → 뒤 1/3 지점 정답과 이유 공개 → 마지막 장 댓글 질문",
        "hook_formula": "«당신이라면 몇 번을 고르시겠어요?»로 댓글 참여를 이끈다",
        "cta_rule": "댓글에 내 선택 남기기 + 친구에게 물어보기 공유",
    },
)

# 2026 종합리포트 16대 카테고리 (100% 한글 · 자동 틀 매핑)
CATEGORY_CATALOG: tuple[dict[str, object], ...] = (
    {
        "id": "cat-01",
        "label": "이슈·연예",
        "aliases": ("이슈", "연예", "연예인", "팝컬처", "방송", "가수", "배우"),
        "preset_key": "magazine",
        "format_id": "fmt-01",
        "rec_slides": 8,
        "hook_example": "1년 전 인터뷰 발언이 지금 다시 소환되는 진짜 이유..",
        "structure_guide": "우회 시선 질문 표지 → 화제 배경 → 숨겨진 맥락 4컷 → 뒤 1/3 핵심 공개 → 저장·공유",
        "dm_share_cta": "저장 · 친구에게 바로 보내고 의견 남기기",
        "tags": ["#이슈카드뉴스", "#연예이슈", "#오늘의화제", "#카드뉴스", "#알고보면", "#트렌드정리"],
    },
    {
        "id": "cat-02",
        "label": "패션·트렌드",
        "aliases": ("패션", "라이프스타일", "팝업", "코디", "브랜드"),
        "preset_key": "magazine",
        "format_id": "fmt-01",
        "rec_slides": 8,
        "hook_example": "방금 공개된 협업 제품, 가격 보고 다들 놀란 이유",
        "structure_guide": "시선 끄는 비주얼 표지 → 화제 포인트 → 핵심 비교 4컷 → 구매·방문 팁 → 저장",
        "dm_share_cta": "같이 가고 싶은 친구에게 바로 보내 보세요",
        "tags": ["#패션트렌드", "#팝업정보", "#코디꿀팁", "#카드뉴스", "#신상정리", "#트렌드리포트"],
    },
    {
        "id": "cat-03",
        "label": "재테크·지원금",
        "aliases": ("재테크", "금융", "절세", "지원금", "정부지원금", "돈", "연금", "세금"),
        "preset_key": "senior",
        "format_id": "fmt-05",
        "rec_slides": 10,
        "hook_example": "신청 안 하면 1인당 최대 120만 원 놓치는 지원금 4가지",
        "structure_guide": "금액·기한 표지 → 대상자 오해 풀기 → 조건별 1장 1항목 → 신청 방법 → 저장·가족 공유",
        "dm_share_cta": "저장해 두고 가족·부모님께 꼭 보내 주세요",
        "tags": ["#재테크꿀팁", "#정부지원금", "#절세꿀팁", "#생활경제", "#모르면손해", "#돈모으기"],
    },
    {
        "id": "cat-04",
        "label": "AI·업무자동화",
        "aliases": ("ai", "인공지능", "자동화", "프롬프트", "업무", "클로드", "챗지피티"),
        "preset_key": "dark_rank",
        "format_id": "fmt-05",
        "rec_slides": 10,
        "hook_example": "아직도 손으로 정리하세요? AI로 매일 1시간 아끼는 3단계",
        "structure_guide": "시간 절약 표지 → 기존 방식의 한계 → 단계별 실전 활용법 → 주의할 점 → 댓글 키워드 안내",
        "dm_share_cta": "저장해 두고 동료에게도 공유해 보세요",
        "tags": ["#AI활용법", "#업무자동화", "#직장인꿀팁", "#생산성", "#카드뉴스", "#스마트워크"],
    },
    {
        "id": "cat-05",
        "label": "유튜브 대본 재가공",
        "aliases": ("유튜브", "대본", "국뽕", "실화", "인물", "감동", "썰"),
        "preset_key": "story",
        "format_id": "fmt-02",
        "rec_slides": 10,
        "hook_example": "한국에 처음 온 외국인이 편의점 앞에서 멈춰 선 진짜 이유",
        "structure_guide": "결말 숨긴 3줄 표지 → 사건 시작 → 의외의 전개 → 결정적 반전(뒤 1/3) → 여운과 저장",
        "dm_share_cta": "끝까지 보셨다면 저장 · 지인에게 보내기",
        "tags": ["#실화스토리", "#카드뉴스", "#감동실화", "#한국생활", "#이야기정리", "#오늘의스토리"],
    },
    {
        "id": "cat-06",
        "label": "살림·정리수납",
        "aliases": ("살림", "정리", "수납", "청소", "리빙", "주방", "생활꿀팁"),
        "preset_key": "senior",
        "format_id": "fmt-05",
        "rec_slides": 10,
        "hook_example": "주방 좁은 틈새 2배 넓히는 만 원 이하 살림 비법 5가지",
        "structure_guide": "공감 불편함 표지 → 흔한 실수 → 공간별 해결책 → 전후 비교 → 저장 후 바로 적용",
        "dm_share_cta": "저장해 두고 자취 친구에게 바로 보내 주세요",
        "tags": ["#살림꿀팁", "#정리수납", "#생활꿀팁", "#자취꿀팁", "#주방정리", "#집안일"],
    },
    {
        "id": "cat-07",
        "label": "육아·가족",
        "aliases": ("육아", "키즈", "유아식", "아이", "가족", "부모"),
        "preset_key": "senior",
        "format_id": "fmt-10",
        "rec_slides": 9,
        "hook_example": "밥 안 먹는 아이도 10분 만에 한 그릇 비우는 반찬 3가지",
        "structure_guide": "부모 공감 표지 → 실패 원인 1가지 → 따라하기 쉬운 단계 → 주의사항 → 저장·배우자 공유",
        "dm_share_cta": "저장해 두고 육아 동지에게 바로 보내 주세요",
        "tags": ["#육아꿀팁", "#유아식레시피", "#육아정보", "#엄마표", "#가족생활", "#육아공감"],
    },
    {
        "id": "cat-08",
        "label": "뷰티·다이어트",
        "aliases": ("뷰티", "스킨케어", "다이어트", "피부", "화장품", "식단"),
        "preset_key": "magazine",
        "format_id": "fmt-09",
        "rec_slides": 9,
        "hook_example": "피부과에서도 강조하는 아침 스킨케어 순서 차이 4가지",
        "structure_guide": "전후·오해 표지 → 잘못된 습관 → 성분·순서 핵심 → 루틴 정리 → 저장",
        "dm_share_cta": "저장해 두고 오늘 밤부터 바로 바꿔 보세요",
        "tags": ["#뷰티꿀팁", "#스킨케어", "#다이어트식단", "#피부관리", "#생활건강", "#자기관리"],
    },
    {
        "id": "cat-09",
        "label": "심리·인간관계",
        "aliases": ("심리", "인간관계", "멘탈", "동기부여", "화법", "관계", "감정"),
        "preset_key": "story",
        "format_id": "fmt-07",
        "rec_slides": 8,
        "hook_example": "이 한 마디 바꿨을 뿐인데 인간관계 스트레스가 확 줄었습니다",
        "structure_guide": "찔리는 질문 표지 → 공감 상황 → 심리 원리 → 바로 쓰는 말투 예시 → 공유·저장",
        "dm_share_cta": "지금 떠오르는 그분께 조용히 보내 보세요",
        "tags": ["#인간관계", "#심리글귀", "#말투공부", "#마음정리", "#공감글", "#멘탈관리"],
    },
    {
        "id": "cat-10",
        "label": "부동산·청약",
        "aliases": ("부동산", "청약", "전세", "월세", "임대차", "등기부등본", "재개발"),
        "preset_key": "senior",
        "format_id": "fmt-05",
        "rec_slides": 10,
        "hook_example": "계약 도장 찍기 전 등기부등본에서 이 글자 보이면 멈추세요",
        "structure_guide": "계약 경고 표지 → 피해 사례 수치 → 반드시 볼 항목 5가지 → 대처 순서 → 저장·공유",
        "dm_share_cta": "이사 준비 중인 지인에게 지금 바로 보내 주세요",
        "tags": ["#부동산공부", "#전세계약", "#청약정보", "#내집마련", "#임대차꿀팁", "#모르면손해"],
    },
    {
        "id": "cat-11",
        "label": "법률·노무·세무",
        "aliases": ("법률", "노무", "세무", "권리", "경찰", "과태료", "교통", "근로"),
        "preset_key": "story",
        "format_id": "fmt-11",
        "rec_slides": 9,
        "hook_example": "출석 요구 연락 받았을 때 절대 바로 가면 안 되는 이유",
        "structure_guide": "위험 상황 표지 → 흔한 오해 → 법적 핵심 기준 → 실전 대응 3단계 → 저장·공유",
        "dm_share_cta": "살면서 꼭 필요한 정보, 저장하고 주변에 알려 주세요",
        "tags": ["#생활법률", "#직장인권리", "#세무상식", "#교통법규", "#알아두면좋은", "#모르면손해"],
    },
    {
        "id": "cat-12",
        "label": "비즈니스·마케팅",
        "aliases": ("비즈니스", "마케팅", "브랜딩", "장사", "창업", "수익화", "매출"),
        "preset_key": "dark_rank",
        "format_id": "fmt-08",
        "rec_slides": 10,
        "hook_example": "작은 계정으로도 꾸준히 문의 들어오는 프로필 구조의 비밀",
        "structure_guide": "수치 성과 표지 → 흔한 실패 원인 → 전환 구조 4단계 → 실행 체크 → 저장·팔로우",
        "dm_share_cta": "저장해 두고 내 계정 프로필부터 바로 점검해 보세요",
        "tags": ["#마케팅꿀팁", "#브랜딩", "#비즈니스", "#인스타운영", "#수익화전략", "#콘텐츠기획"],
    },
    {
        "id": "cat-13",
        "label": "IT·생활가젯",
        "aliases": ("it", "가젯", "테크", "데스크", "스마트폰", "자동차", "기기"),
        "preset_key": "dark_rank",
        "format_id": "fmt-05",
        "rec_slides": 9,
        "hook_example": "5만 원 이하로 삶의 질 확 올라간 숨은 생활 기기 5가지",
        "structure_guide": "가격·만족도 표지 → 불편함 공감 → 순위별 장단점 → 추천 대상 → 저장",
        "dm_share_cta": "저장해 두고 필요할 때 비교해 보세요",
        "tags": ["#생활가젯", "#꿀템추천", "#데스크셋업", "#스마트폰꿀팁", "#가성비템", "#테크정리"],
    },
    {
        "id": "cat-14",
        "label": "푸드·요리",
        "aliases": ("푸드", "요리", "레시피", "음식", "냉파", "야식", "반찬", "식재료"),
        "preset_key": "senior",
        "format_id": "fmt-10",
        "rec_slides": 9,
        "hook_example": "편의점 재료 2개 + 전자레인지 2분으로 끝나는 초간단 야식",
        "structure_guide": "완성 요리·시간 표지 → 재료 목록 → 1단계씩 순서 → 맛있게 먹는 팁 → 저장",
        "dm_share_cta": "오늘 저녁 해 먹으려면 저장해 두세요",
        "tags": ["#자취요리", "#초간단레시피", "#10분요리", "#집밥메뉴", "#야식추천", "#요리꿀팁"],
    },
    {
        "id": "cat-15",
        "label": "피트니스·건강",
        "aliases": ("피트니스", "건강", "시니어", "운동", "영양제", "홈트", "혈당", "수면", "병원"),
        "preset_key": "senior",
        "format_id": "fmt-05",
        "rec_slides": 10,
        "hook_example": "매일 걷기만 해도 놓치고 있던 관절 지키는 핵심 습관 4가지",
        "structure_guide": "건강 경고·공감 표지 → 잘못된 상식 → 수치 기반 의학/운동 이유 → 하루 실천법 → 가족 공유",
        "dm_share_cta": "저장해 두고 부모님·가족에게 꼭 보내 주세요",
        "tags": ["#건강상식", "#시니어건강", "#운동꿀팁", "#영양제추천", "#생활건강", "#하루습관"],
    },
    {
        "id": "cat-16",
        "label": "반려동물",
        "aliases": ("반려동물", "강아지", "고양이", "댕댕이", "냥이", "펫"),
        "preset_key": "story",
        "format_id": "fmt-07",
        "rec_slides": 8,
        "hook_example": "강아지가 산책 중에 갑자기 멈춰 서서 쳐다보는 진짜 이유 5가지",
        "structure_guide": "귀여운 행동 질문 표지 → 보호자 오해 → 행동 심리 1~5 → 올바른 대처 → 집사 공유",
        "dm_share_cta": "강아지·고양이 키우는 친구에게 바로 보내 주세요",
        "tags": ["#반려동물", "#강아지상식", "#고양이집사", "#댕댕이그램", "#반려생활", "#펫꿀팁"],
    },
)


def format_spec_by_id(fmt_id: str) -> dict[str, object]:
    for f in FORMAT_CATALOG:
        if f["id"] == fmt_id:
            return dict(f)
    return dict(FORMAT_CATALOG[0])


_CATEGORY_BY_LABEL: dict[str, dict[str, object]] = {
    str(c["label"]).lower(): c for c in CATEGORY_CATALOG
}
_CATEGORY_BY_ID: dict[str, dict[str, object]] = {
    str(c["id"]).lower(): c for c in CATEGORY_CATALOG
}


def resolve_category_spec(category_or_topic: str) -> dict[str, object]:
    """선택한 카테고리명 또는 주제 키워드로 2026 종합리포트 16카테고리 + 14유형 틀을 자동 매칭합니다."""
    q = (category_or_topic or "").strip().lower()
    best = _CATEGORY_BY_LABEL.get(q) or _CATEGORY_BY_ID.get(q)
    if best is None and q:
        for cat in CATEGORY_CATALOG:
            aliases = cat.get("aliases") or ()
            if any(str(a) in q for a in aliases):
                best = cat
                break
    if best is None:
        best = CATEGORY_CATALOG[0]
    out = dict(best)
    out["format_spec"] = format_spec_by_id(str(best.get("format_id") or "fmt-01"))
    return out


def normalize_template_key(value: str) -> str:
    v = (value or "").strip()
    if v in KALCOPY_TEMPLATES:
        return v
    if v in ("fav1", "fav2", "fav3"):
        # 칼카피 채널 즐겨찾기 템플릿
        return v
    for key, label in TEMPLATE_OPTIONS:
        if v == label:
            return key
    return DEFAULT_TEMPLATE


def template_label(key: str) -> str:
    k = normalize_template_key(key)
    for kk, label in TEMPLATE_OPTIONS:
        if kk == k:
            return label
    return TEMPLATE_OPTIONS[0][1]


# ------------------------------------------------------------------ 대본 다듬기 (command_engine 연동)
def _balance_word_lines(words: list[str], max_chars: int) -> list[str]:
    """어절(공백) 단위로 줄을 나누고, 마지막 줄 1글자 외톨이(고아 글자)를 방지해 균형 있게 배분합니다."""
    if not words:
        return [""]
    norm_words: list[str] = []
    for w in words:
        if len(w) <= max_chars + 3:
            norm_words.append(w)
        else:
            for pos in range(0, len(w), max_chars):
                norm_words.append(w[pos : pos + max_chars])

    lines: list[str] = []
    cur = ""
    for w in norm_words:
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= max_chars + 1:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)

    # 마지막 줄이 1~2글자 외톨이이면 앞 줄에서 한 어절을 내려 균형 맞춤
    if len(lines) >= 2 and len(lines[-1].strip()) <= 2:
        prev_words = lines[-2].split(" ")
        if len(prev_words) >= 2:
            moved = prev_words.pop()
            cand_prev = " ".join(prev_words)
            cand_last = moved + " " + lines[-1]
            if len(cand_last) <= max_chars + 4 and len(cand_prev) >= 2:
                lines[-2] = cand_prev
                lines[-1] = cand_last
    return lines


def _rewrap(text: str, per_line: int, max_lines: int) -> str:
    segs = [s.strip() for s in (text or "").splitlines() if s.strip()]
    if 1 < len(segs) <= max_lines and all(len(s) <= per_line + 4 for s in segs):
        if len(segs[-1]) > 2:
            return "\n".join(segs)
    flat = " ".join((text or "").split())
    if not flat:
        return ""
    words = flat.split(" ")
    lines = _balance_word_lines(words, per_line)
    if len(lines) > max_lines:
        head = lines[: max_lines - 1]
        tail = " ".join(lines[max_lines - 1 :])
        lines = head + [tail]
    return "\n".join(lines)


def shape_slides(slides: list, template_key: str) -> list[str]:
    """프리셋 규격(줄 길이·1장 줄 수·마지막 장 저장 유도)에 맞게 대본을 정리하고 적용 내역을 돌려줍니다."""
    key = normalize_template_key(template_key)
    notes: list[str] = []
    tpl = KALCOPY_TEMPLATES.get(key)
    if not tpl or not slides:
        return notes
    for i, s in enumerate(slides):
        txt = (s.title_or_body or "").strip()
        if not txt:
            continue
        if i == 0:
            txt = re.sub(r"[.。]+$", "", txt)
            s.title_or_body = _rewrap(txt, tpl.cover_chars, 3)
        else:
            max_l = 4 if key == "senior" else 3
            s.title_or_body = _rewrap(txt, tpl.body_chars, max_l)
    # 마지막 장의 저장 유도는 그림 쪽 CTA 바(render_*)가 항상 그리므로 글에는 덧붙이지 않는다(중복·작은 글씨 방지)
    notes.append(f"칼카피 «{tpl.label.split(' (')[0]}» 규격 적용: 1장 줄당 {tpl.cover_chars}자·본문 줄당 {tpl.body_chars}자, 마지막 장 저장 유도 바")
    return notes


def shape_caption(caption: str, hashtags: str, topic: str, template_key: str, category: str = "") -> tuple[str, str]:
    """캡션 구조: 1줄 후킹 → 핵심 요약 → 저장/DM 공유 유도, 100% 한글 니치 해시태그 최대 8개."""
    key = normalize_template_key(template_key)
    cat_spec = resolve_category_spec(category or topic)
    cap = (caption or "").strip() or f"{topic}, 끝까지 넘겨 보면 핵심 답이 나옵니다."
    if key != DEFAULT_TEMPLATE and "저장" not in cap and "공유" not in cap:
        cta_line = str(cat_spec.get("dm_share_cta") or "저장해 두고 필요할 때 꺼내 보세요. 지인에게도 공유해 보세요!")
        cap += f"\n{cta_line}"

    tags: list[str] = []
    for t in re.findall(r"#\S+", hashtags or ""):
        if re.search(r"[가-힣]", t) and t not in tags:
            tags.append(t)
    for ct in (cat_spec.get("tags") or []):
        if ct not in tags:
            tags.append(str(ct))
        if len(tags) >= 8:
            break
    if not tags:
        tags = ["#카드뉴스", "#생활꿀팁", "#정보정리"]
    return cap, " ".join(tags[:8])


# ------------------------------------------------------------------ 그리기 도구
def _font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if path:
        try:
            return ImageFont.truetype(path, size=max(8, int(size)))
        except OSError as exc:
            logging.debug("글꼴 로드 실패(%s): %s", path, exc)
    return ImageFont.load_default()


def _tl(draw: ImageDraw.ImageDraw, s: str, font) -> float:
    try:
        return float(draw.textlength(s, font=font))
    except Exception:
        b = draw.textbbox((0, 0), s, font=font)
        return float(b[2] - b[0])


def _wrap_long_words_fallback(draw: ImageDraw.ImageDraw, words: list[str], font, max_w: int) -> list[str]:
    lines: list[str] = []
    cur = ""
    for w in words:
        trial = (cur + " " + w).strip()
        if _tl(draw, trial, font) <= max_w:
            cur = trial
            continue
        if cur:
            lines.append(cur)
            cur = ""
        if _tl(draw, w, font) <= max_w:
            cur = w
        else:
            piece = ""
            for ch in w:
                if _tl(draw, piece + ch, font) <= max_w:
                    piece += ch
                else:
                    if piece:
                        lines.append(piece)
                    piece = ch
            cur = piece
    if cur:
        lines.append(cur)
    return lines or [""]


def wrap_korean_balanced(
    draw: ImageDraw.ImageDraw,
    text: str,
    font,
    max_w: int,
    max_lines: Optional[int] = None,
) -> list[str]:
    """어절(공백) 단위로 균형 있게 줄바꿈하며 단어 중간 절단과 마지막 줄 1글자 외톨이를 방지합니다."""
    flat = " ".join((text or "").split())
    if not flat:
        return [""]
    words = flat.split(" ")
    # 1차: 전체 폭이 max_w 안에 들어오면 한 줄
    if _tl(draw, flat, font) <= max_w:
        return [flat]

    # 2차: 동적 계획법으로 각 줄 폭 편차를 최소화하고 마지막 줄 외톨이(<=2자) 억제
    n = len(words)
    if any(_tl(draw, w, font) > max_w for w in words):
        return _wrap_long_words_fallback(draw, words, font, max_w)

    # 어절별 누적 폭 계산
    prefix_lines: list[list[float]] = []
    for i in range(n):
        row = []
        s = ""
        for j in range(i, n):
            s = words[j] if j == i else f"{s} {words[j]}"
            row.append(_tl(draw, s, font))
        prefix_lines.append(row)

    target_w = max_w * 0.86
    inf = 1e18
    dp = [inf] * (n + 1)
    nxt = [n] * (n + 1)
    dp[n] = 0.0
    for i in range(n - 1, -1, -1):
        for j in range(i, n):
            w_len = prefix_lines[i][j - i]
            if w_len > max_w:
                break
            line_str = " ".join(words[i : j + 1])
            if j == n - 1:
                # 마지막 줄이 1~2글자 외톨이면 큰 패널티
                orphan_pen = 50000.0 if len(line_str) <= 2 else (12000.0 if len(line_str) <= 3 and w_len < max_w * 0.22 else 0.0)
                cost = orphan_pen + ((max_w * 0.5 - w_len) ** 2) * 0.15
            else:
                cost = (target_w - w_len) ** 2
            total_cost = cost + dp[j + 1]
            if total_cost < dp[i]:
                dp[i] = total_cost
                nxt[i] = j + 1

    lines = []
    idx = 0
    while idx < n:
        end = nxt[idx]
        lines.append(" ".join(words[idx:end]))
        idx = end

    if max_lines and len(lines) > max_lines:
        # max_lines 이내로 강제해야 할 때는 뒤 줄을 합치되 단어는 자르지 않음
        head = lines[: max_lines - 1]
        tail = " ".join(lines[max_lines - 1 :])
        lines = head + [tail]
    return lines or [""]


def _greedy_wrap(draw, text: str, font, max_w: int) -> list[str]:
    return wrap_korean_balanced(draw, text, font, max_w)


def auto_fit_font_size(
    draw,
    text: str,
    font_path: str,
    base_size: int,
    scale: float,
    max_w: int,
    max_lines: int,
    prefer_lines: Optional[int] = None,
    max_h: Optional[int] = None,
    line_spacing: float = 1.35,
    min_size: int = 22,
) -> tuple[list[str], "ImageFont.FreeTypeFont", int]:
    """어절 단위 균형 줄바꿈 + 폰트 크기 자동 미세 조정으로 박스 탈출·단어 쪼개짐·문장 잘림을 0건으로 막습니다."""
    segs = [s.strip() for s in (text or "").splitlines() if s.strip()]
    flat = " ".join(segs)
    words = flat.split(" ") if flat else [""]
    factors = (1.0, 0.94, 0.88, 0.82, 0.76, 0.70, 0.64, 0.58, 0.52, 0.46)
    want = prefer_lines or max_lines
    best = None

    def _fits_height(line_cnt: int, sz: int) -> bool:
        if max_h is None:
            return True
        return int(sz * line_spacing) * line_cnt <= max_h

    def _no_word_overflow(fnt) -> bool:
        return all(_tl(draw, w, fnt) <= max_w for w in words if w)

    for limit_lines in (want, max_lines):
        for f in factors:
            size = max(min_size, int(base_size * scale * f))
            font = _font(font_path, size)
            if not _no_word_overflow(font):
                continue
            if 1 < len(segs) <= limit_lines and all(_tl(draw, sg, font) <= max_w for sg in segs) and len(segs[-1]) > 2:
                if _fits_height(len(segs), size):
                    return segs, font, size
            lines = wrap_korean_balanced(draw, flat, font, max_w)
            best = (lines, font, size)
            if len(lines) <= limit_lines and _fits_height(len(lines), size):
                return lines, font, size

    if best is None:
        size = max(min_size, int(base_size * scale * 0.46))
        font = _font(font_path, size)
        lines = wrap_korean_balanced(draw, flat, font, max_w, max_lines=max_lines)
        return lines, font, size
    lines, font, size = best
    if len(lines) > max_lines:
        lines = wrap_korean_balanced(draw, flat, font, max_w, max_lines=max_lines)
    return lines, font, size


def fit_text(
    draw,
    text: str,
    font_path: str,
    base_size: int,
    scale: float,
    max_w: int,
    max_lines: int,
    prefer_lines: Optional[int] = None,
    max_h: Optional[int] = None,
    line_spacing: float = 1.35,
) -> tuple[list[str], "ImageFont.FreeTypeFont", int]:
    """글자 크기 배율을 지키되, 어절 줄바꿈과 자동 폰트 축소로 영역 탈출·글자 잘림 0건을 보장합니다."""
    return auto_fit_font_size(
        draw,
        text,
        font_path,
        base_size,
        scale,
        max_w,
        max_lines,
        prefer_lines=prefer_lines,
        max_h=max_h,
        line_spacing=line_spacing,
    )


def _overlay_rr(canvas: Image.Image, box, radius: int, fill, outline=None, width: int = 2) -> Image.Image:
    """반투명 둥근 사각형을 합성합니다."""
    ov = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    return Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")


def _gradient_fade(img: Image.Image, start: float, end: float, rgb=(0, 0, 0), power: float = 1.0) -> Image.Image:
    """start~end 높이 비율 구간에서 다단 알파(smoothstep)로 부드럽게 투명→불투명(rgb)로 번지게 합니다."""
    w, h = img.size
    ov = Image.new("RGBA", (w, h), (*rgb, 0))
    d = ImageDraw.Draw(ov)
    y0, y1 = int(h * start), int(h * end)
    span = max(1, y1 - y0)
    for y in range(y0, h):
        if y >= y1:
            alpha = 255
        else:
            u = (y - y0) / span
            smooth = u * u * (3.0 - 2.0 * u)
            alpha = int(255 * ((0.45 * smooth + 0.55 * u) ** power))
        d.line([(0, y), (w, y)], fill=(*rgb, min(255, max(0, alpha))))
    return Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")


def _top_shade(img: Image.Image, end: float = 0.16, alpha: int = 120, rgb=(0, 0, 0)) -> Image.Image:
    w, h = img.size
    ov = Image.new("RGBA", (w, h), (*rgb, 0))
    d = ImageDraw.Draw(ov)
    ey = int(h * end)
    for y in range(ey):
        d.line([(0, y), (w, y)], fill=(*rgb, int(alpha * (1 - y / ey) ** 1.5)))
    return Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")


def _draw_kw_line(
    draw,
    x: int,
    y: int,
    line: str,
    font,
    size: int,
    fg,
    kw: str,
    mode: str,
    accent,
    kw_fg=None,
    stroke: int = 0,
    stroke_fill=(0, 0, 0),
    marker=(255, 225, 77),
) -> None:
    """한 줄을 그리되 핵심어는 mode(underline/box/marker/color)로 강조합니다."""
    kw = (kw or "").strip()
    if not kw or kw not in line:
        draw.text((x, y), line, font=font, fill=fg, stroke_width=stroke, stroke_fill=stroke_fill)
        return
    pre, post = line.split(kw, 1)
    cx = float(x)
    if pre:
        draw.text((cx, y), pre, font=font, fill=fg, stroke_width=stroke, stroke_fill=stroke_fill)
        cx += _tl(draw, pre, font)
    kw_w = _tl(draw, kw, font)
    if mode == "box":
        pad = max(8, size // 9)
        draw.rounded_rectangle([cx - pad, y - 2, cx + kw_w + pad, y + int(size * 1.18)], radius=max(10, size // 7), fill=accent)
        draw.text((cx, y), kw, font=font, fill=kw_fg or (255, 255, 255))
        cx += kw_w + pad
    elif mode == "marker":
        draw.rectangle([cx - 4, y + int(size * 0.52), cx + kw_w + 4, y + int(size * 1.06)], fill=marker)
        draw.text((cx, y), kw, font=font, fill=fg)
        cx += kw_w
    elif mode == "underline":
        draw.text((cx, y), kw, font=font, fill=accent, stroke_width=stroke, stroke_fill=stroke_fill)
        uy = y + int(size * 1.08)
        draw.line([(cx, uy), (cx + kw_w, uy)], fill=accent, width=max(3, size // 18))
        cx += kw_w
    else:  # color
        draw.text((cx, y), kw, font=font, fill=accent, stroke_width=stroke, stroke_fill=stroke_fill)
        cx += kw_w
    if post:
        draw.text((cx, y), post, font=font, fill=fg, stroke_width=stroke, stroke_fill=stroke_fill)


def _account_pill(canvas: Image.Image, account: str, font_path: str, accent, x: int = 50, y: int = 50, light: bool = False) -> Image.Image:
    return canvas
    name=(account or "").strip()
    if name.replace(" ","") in ("","내계정","다시보기연구소"):return canvas
    font = _font(font_path, 26)
    tmp = ImageDraw.Draw(canvas)
    tw = _tl(tmp, name, font)
    d = 40
    w = int(d + 14 + tw + 26)
    h = 56
    canvas = _overlay_rr(canvas, [x, y, x + w, y + h], h // 2, (255, 255, 255, 215) if light else (0, 0, 0, 150))
    dr = ImageDraw.Draw(canvas)
    dr.ellipse([x + 8, y + 8, x + 8 + d, y + 8 + d], fill=accent)
    first = name[0].upper()
    fw = _tl(dr, first, font)
    dr.text((x + 8 + (d - fw) / 2, y + 8 + 3), first, font=font, fill=(255, 255, 255))
    dr.text((x + 8 + d + 12, y + 11), name, font=font, fill=(20, 20, 20) if light else (255, 255, 255))
    return canvas


def _page_text(draw, idx: int, total: int, font_path: str, right: int, y: int, fill=(154, 160, 166), size: int = 26) -> None:
    font = _font(font_path, size)
    txt = f"{idx + 1:02d} / {total:02d}"
    draw.text((right - _tl(draw, txt, font), y), txt, font=font, fill=fill)


def _progress(draw, idx: int, total: int, x1: int, x2: int, y: int, accent, bg=(59, 59, 59), th: int = 4) -> None:
    draw.rounded_rectangle([x1, y, x2, y + th], radius=th // 2, fill=bg)
    fx = x1 + int((x2 - x1) * (idx + 1) / max(1, total))
    draw.rounded_rectangle([x1, y, max(x1 + th * 3, fx), y + th], radius=th // 2, fill=accent)


def _add_film_grain(img: Image.Image, strength: int = 5, seed: int = 1) -> Image.Image:
    """단색/사진 경계 이질감을 없애고 인쇄물·에디토리얼 질감을 주는 미세 필름 노이즈를 더합니다."""
    if strength <= 0:
        return img
    try:
        import random as _rnd
        from PIL import ImageChops

        w, h = img.size
        rng = _rnd.Random(seed * 7919 + w)
        tw, th = max(64, w // 3), max(64, h // 3)
        noise_bytes = bytes(max(0, min(255, 128 + rng.randint(-strength, strength))) for _ in range(tw * th))
        n_img = Image.frombytes("L", (tw, th), noise_bytes).resize((w, h), Image.Resampling.BILINEAR)
        rgb = img.convert("RGB")
        n_rgb = Image.merge("RGB", (n_img, n_img, n_img))
        neutral = Image.new("RGB", (w, h), (128, 128, 128))
        pos = ImageChops.subtract(n_rgb, neutral)
        neg = ImageChops.subtract(neutral, n_rgb)
        return ImageChops.subtract(ImageChops.add(rgb, pos), neg)
    except Exception:
        return img


def harmonize_photo_to_preset(
    image_path: str,
    w: int,
    h: int,
    seed: int,
    preset_key: str = "story",
    image_style: str = "photo",
) -> Image.Image:
    """어떤 비율·밝기의 사진도 레터박스 제거 + 극단 비율 블러 확장 + 자동 노출/톤 보정 + 미세 질감으로 프리셋에 100% 융합합니다."""
    from core import carousel_maker as cm

    style = cm.normalize_image_style(image_style)
    with Image.open(image_path) as raw:
        im = raw.convert("RGB")
    try:
        from core.media_fetcher import trim_letterbox

        im = trim_letterbox(im)
    except Exception as exc:
        logging.debug("레터박스 제거 건너뜀: %s", exc)

    sw, sh = im.size
    src_ratio = sw / max(1, sh)
    dst_ratio = w / max(1, h)
    ratio_diff = max(src_ratio / max(0.01, dst_ratio), dst_ratio / max(0.01, src_ratio))

    if ratio_diff > 1.72:
        bg = ImageOps.fit(im, (w, h), method=Image.Resampling.BILINEAR, centering=(0.5, 0.5))
        bg = bg.filter(ImageFilter.GaussianBlur(radius=22))
        bg = ImageEnhance.Brightness(bg).enhance(0.55 if preset_key != "senior" else 0.85)
        fg = ImageOps.contain(im, (w, h), method=Image.Resampling.LANCZOS)
        fw, fh = fg.size
        ox, oy = (w - fw) // 2, (h - fh) // 2
        mask = Image.new("L", (fw, fh), 255)
        edge = max(8, min(fw, fh) // 14)
        md = ImageDraw.Draw(mask)
        for step in range(edge):
            a = int(255 * (step + 1) / edge)
            md.rectangle([step, step, fw - 1 - step, fh - 1 - step], outline=a)
        bg.paste(fg, (ox, oy), mask)
        fitted = bg
    else:
        centering = cm._smart_crop_centering(im)
        fitted = ImageOps.fit(im, (w, h), method=Image.Resampling.LANCZOS, centering=centering)

    luma = ImageStat.Stat(fitted.convert("L")).mean[0]
    if luma > 205:
        fitted = ImageEnhance.Brightness(fitted).enhance(0.84)
        fitted = ImageEnhance.Contrast(fitted).enhance(1.06)
    elif luma < 52:
        fitted = ImageEnhance.Brightness(fitted).enhance(1.24)
        fitted = ImageEnhance.Contrast(fitted).enhance(1.08)

    if preset_key == "senior":
        fitted = ImageEnhance.Color(fitted).enhance(0.95)
        fitted = ImageEnhance.Brightness(fitted).enhance(1.03)
    elif preset_key in ("story", "dark_rank"):
        fitted = ImageEnhance.Contrast(fitted).enhance(1.06)
        fitted = ImageEnhance.Color(fitted).enhance(0.94)
    elif preset_key == "magazine":
        fitted = ImageEnhance.Contrast(fitted).enhance(1.08)

    fitted = cm._apply_style_to_image(fitted, style)
    return _add_film_grain(fitted, strength=4, seed=seed)


def _has_real_photo(cfg, slide) -> bool:
    from pathlib import Path
    from core import carousel_maker as cm

    if cm.normalize_image_style(getattr(cfg, "image_style", "photo")) == "typo_card":
        return False
    p = (getattr(slide, "image_path", "") or "").strip()
    return bool(p and Path(p).is_file())


def render_no_photo_card(
    w: int,
    h: int,
    idx: int,
    preset_key: str,
    accent: tuple[int, int, int],
    keyword: str = "",
    seed: int = 1,
) -> Image.Image:
    """확실한 사진이 없는 장을 실제 터진 캐러셀 방식의 프리미엄 타이포/메모/체크카드 배경으로 마감합니다."""
    if preset_key == "senior":
        c_top, c_bot = (246, 241, 229), (237, 230, 214)
        canvas = Image.new("RGB", (w, h), c_top)
        dr = ImageDraw.Draw(canvas)
        for y in range(h):
            t = y / max(1, h - 1)
            dr.line(
                [(0, y), (w, y)],
                fill=(
                    int(c_top[0] * (1 - t) + c_bot[0] * t),
                    int(c_top[1] * (1 - t) + c_bot[1] * t),
                    int(c_top[2] * (1 - t) + c_bot[2] * t),
                ),
            )
        for ly in range(96, h - 48, 56):
            dr.line([(54, ly), (w - 54, ly)], fill=(224, 216, 198), width=1)
        tw = min(260, w // 3)
        tx = (w - tw) // 2
        canvas = _overlay_rr(canvas, [tx, 18, tx + tw, 52], 6, (*accent, 75))
        dr = ImageDraw.Draw(canvas)
        dr.rounded_rectangle([36, 40, w - 36, h - 28], radius=24, outline=(214, 202, 178), width=2)
        return _add_film_grain(canvas, strength=5, seed=seed)

    c_top, c_bot = (16, 22, 38), (9, 12, 20)
    canvas = Image.new("RGB", (w, h), c_top)
    dr = ImageDraw.Draw(canvas)
    for y in range(h):
        t = y / max(1, h - 1)
        dr.line(
            [(0, y), (w, y)],
            fill=(
                int(c_top[0] * (1 - t) + c_bot[0] * t),
                int(c_top[1] * (1 - t) + c_bot[1] * t),
                int(c_top[2] * (1 - t) + c_bot[2] * t),
            ),
        )
    for gx in range(80, w, 120):
        dr.line([(gx, 0), (gx, h)], fill=(24, 32, 52), width=1)
    for gy in range(80, h, 120):
        dr.line([(0, gy), (w, gy)], fill=(24, 32, 52), width=1)
    canvas = _overlay_rr(canvas, [42, 42, w - 42, h - 42], 26, (255, 255, 255, 10), outline=(*accent, 90), width=2)
    return _add_film_grain(canvas, strength=4, seed=seed)


def _photo(cfg, slide, w: int, h: int, seed: int, preset_key: str = "story", accent: tuple[int, int, int] = (34, 197, 94)) -> Image.Image:
    if _has_real_photo(cfg, slide):
        try:
            return harmonize_photo_to_preset(
                slide.image_path,
                w,
                h,
                seed,
                preset_key=preset_key,
                image_style=cfg.image_style,
            )
        except Exception as exc:
            raise RuntimeError(f"사진 적용 실패: {slide.image_path}") from exc
    return render_no_photo_card(
        w,
        h,
        seed - 1,
        preset_key=preset_key,
        accent=accent,
        keyword=(getattr(slide, "keyword", "") or ""),
        seed=seed,
    )


def _rgb(hex_str: str, fallback) -> tuple[int, int, int]:
    from core import carousel_maker as cm

    return cm._hex_to_rgb(hex_str, fallback)


def _cta_pill(canvas, text: str, font_path: str, box, fill, fg, size: int = 32, outline=None) -> Image.Image:
    canvas = _overlay_rr(canvas, box, (box[3] - box[1]) // 2, (*fill, 255), outline=outline, width=3)
    d = ImageDraw.Draw(canvas)
    f = _font(font_path, size)
    maxw = box[2] - box[0] - 40
    while _tl(d, text, f) > maxw and size > 18:
        size -= 2
        f = _font(font_path, size)
    tw = _tl(d, text, f)
    d.text((box[0] + (box[2] - box[0] - tw) / 2, box[1] + (box[3] - box[1] - size) / 2 - 3), text, font=f, fill=fg)
    return canvas


# ------------------------------------------------------------------ ① 스토리·썰 컷분할형
def _render_story(cfg, idx: int, total: int, fp: str, scale: float) -> Image.Image:
    slide = cfg.slides[idx]
    accent = _rgb(cfg.accent_hex, (34, 197, 94))
    is_cover, is_last = idx == 0, idx == total - 1
    has_pic = _has_real_photo(cfg, slide)
    photo = _photo(cfg, slide, CANVAS_W, CANVAS_H, idx + 1, preset_key="story", accent=accent)
    if has_pic:
        if is_cover:
            canvas = _gradient_fade(photo, 0.30, 0.78, (0, 0, 0), 1.1)
        else:
            canvas = _gradient_fade(photo, 0.40, 0.76, (0, 0, 0), 1.0)
        canvas = _top_shade(canvas, 0.14, 120)
    else:
        canvas = photo
    canvas = _account_pill(canvas, cfg.account_name, fp, accent)
    draw = ImageDraw.Draw(canvas)

    text = slide.title_or_body or cfg.topic_title
    kw = (slide.keyword or "").strip()
    if is_cover:
        lines, font, size = fit_text(draw, text, fp, 92, scale, CANVAS_W - 144, 3, prefer_lines=3, max_h=460, line_spacing=1.52)
        pitch = int(size * 1.52)
        if has_pic:
            bottom = 1118
            top = bottom - pitch * len(lines)
        else:
            top = max(280, (CANVAS_H - pitch * len(lines)) // 2 - 40)
            bottom = top + pitch * len(lines)
        for i, ln in enumerate(lines):
            _draw_kw_line(draw, 72, top + i * pitch, ln, font, size, (255, 255, 255), kw, "box", accent, (255, 255, 255), stroke=3)
        hint = _font(fp, 28)
        ht = "넘겨서 확인하기 →"
        draw.text((CANVAS_W - 72 - _tl(draw, ht, hint), bottom + 26), ht, font=hint, fill=(235, 235, 235), stroke_width=2, stroke_fill=(0, 0, 0))
        return canvas

    lines, font, size = fit_text(draw, text, fp, 74 if not has_pic else 66, scale, CANVAS_W - 188, 3, prefer_lines=2, max_h=480 if not has_pic else 380, line_spacing=1.60)
    pitch = int(size * 1.60)
    if has_pic:
        bottom = 1096 if is_last else 1148
        top = bottom - pitch * len(lines)
    else:
        top = max(300, (1080 - pitch * len(lines)) // 2 + 80)
    bar_h = max(40, pitch * len(lines) - int(size * 0.55))
    draw.rectangle([72, top + 6, 80, top + 6 + bar_h], fill=accent)
    for i, ln in enumerate(lines):
        _draw_kw_line(draw, 116, top + i * pitch, ln, font, size, (255, 255, 255), kw, "underline", accent, stroke=2)
    if is_last:
        canvas = _cta_pill(canvas, LAST_SLIDE_CTA["story"], fp, [72, 1160, CANVAS_W - 72, 1232], accent, (255, 255, 255), 32)
        draw = ImageDraw.Draw(canvas)
    _progress(draw, idx, total, 72, 850, 1283, accent)
    _page_text(draw, idx, total, fp, CANVAS_W - 72, 1270)
    return canvas


# ------------------------------------------------------------------ ② 매거진 포토 이슈형
def _render_magazine(cfg, idx: int, total: int, fp: str, scale: float) -> Image.Image:
    slide = cfg.slides[idx]
    yellow = (255, 212, 0)
    is_cover, is_last = idx == 0, idx == total - 1
    has_pic = _has_real_photo(cfg, slide)
    text = slide.title_or_body or cfg.topic_title
    kw = (slide.keyword or "").strip()

    if not has_pic:
        canvas = render_no_photo_card(CANVAS_W, CANVAS_H, idx, preset_key="magazine", accent=yellow, keyword=kw, seed=idx + 1)
        canvas = _account_pill(canvas, cfg.account_name, fp, yellow, x=72, y=64)
        if not is_cover:
            rd = ImageDraw.Draw(canvas)
            pf = _font(fp, 28)
            pt = f"{idx + 1:02d} / {total:02d}"
            pwid = int(_tl(rd, pt, pf)) + 36
            canvas = _overlay_rr(canvas, [CANVAS_W - 72 - pwid, 64, CANVAS_W - 72, 122], 29, (255, 212, 0, 35), outline=(*yellow, 140), width=2)
            rd = ImageDraw.Draw(canvas)
            rd.text((CANVAS_W - 72 - pwid + 18, 76), pt, font=pf, fill=yellow)
        draw = ImageDraw.Draw(canvas)
        tag_txt = "핵심 이슈" if is_cover else f"포인트 {idx:02d}"
        tf = _font(fp, 30)
        draw.text((76, 210), tag_txt, font=tf, fill=yellow)
        draw.line([(76, 258), (240, 258)], fill=yellow, width=4)
        region_top, region_bot = 300, (1190 if is_last else 1250)
        lines, font, size = fit_text(
            draw, text, fp, 92 if is_cover else 80, scale, CANVAS_W - 152, 4,
            prefer_lines=3, max_h=region_bot - region_top - 20, line_spacing=1.34,
        )
        pitch = int(size * 1.34)
        ty = region_top + max(0, (region_bot - region_top - pitch * len(lines)) // 2)
        kw_in_text = bool(kw) and any(kw in ln for ln in lines)
        for i, ln in enumerate(lines):
            if kw_in_text:
                _draw_kw_line(draw, 76, ty + i * pitch, ln, font, size, (255, 255, 255), kw, "color", yellow)
            else:
                col = yellow if (i == len(lines) - 1 and len(lines) > 1) else (255, 255, 255)
                draw.text((76, ty + i * pitch), ln, font=font, fill=col)
        if is_last:
            canvas = _cta_pill(canvas, LAST_SLIDE_CTA["magazine"], fp, [72, 1220, CANVAS_W - 72, 1296], yellow, (10, 10, 10), 30)
        else:
            sf = _font(fp, 24)
            st = ""
            if st.replace(" ","") in ("내계정","다시보기연구소"):st=""
            draw.text((76, 1278), st, font=sf, fill=(140, 148, 160))
        return canvas

    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), (11, 11, 11))
    x0, y0, x1 = 60, 60, CANVAS_W - 60
    y1 = 830 if is_cover else 800
    border = 6
    canvas = _overlay_rr(canvas, [x0 + 4, y0 + 8, x1 + 4, y1 + 10], 28, (0, 0, 0, 110))
    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([x0, y0, x1, y1], radius=26, fill=(255, 255, 255))
    pw, ph = x1 - x0 - border * 2, y1 - y0 - border * 2
    photo = _photo(cfg, slide, pw, ph, idx + 1, preset_key="magazine", accent=yellow)
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=20, fill=255)
    canvas.paste(photo, (x0 + border, y0 + border), mask)
    canvas = _account_pill(canvas, cfg.account_name, fp, yellow, x=x0 + 22, y=y0 + 22)
    if not is_cover:
        rd = ImageDraw.Draw(canvas)
        pf = _font(fp, 26)
        pt = f"{idx + 1:02d} / {total:02d}"
        pwid = int(_tl(rd, pt, pf)) + 34
        canvas = _overlay_rr(canvas, [x1 - 22 - pwid, y0 + 22, x1 - 22, y0 + 78], 28, (0, 0, 0, 160))
        rd = ImageDraw.Draw(canvas)
        rd.text((x1 - 22 - pwid + 17, y0 + 33), pt, font=pf, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)

    text = slide.title_or_body or cfg.topic_title
    region_top = y1 + 36
    region_bot = 1230 if is_last else 1282
    lines, font, size = fit_text(
        draw,
        text,
        fp,
        84 if is_cover else 74,
        scale,
        CANVAS_W - 144,
        3,
        prefer_lines=3,
        max_h=region_bot - region_top - 12,
        line_spacing=1.28,
    )
    pitch = int(size * 1.28)
    block_h = pitch * len(lines)
    ty = region_top + max(0, (region_bot - region_top - block_h) // 2)
    kw = (slide.keyword or "").strip()
    kw_in_text = bool(kw) and any(kw in ln for ln in lines)
    for i, ln in enumerate(lines):
        lw = _tl(draw, ln, font)
        lx = int((CANVAS_W - lw) / 2)
        if kw_in_text:
            _draw_kw_line(draw, lx, ty + i * pitch, ln, font, size, (255, 255, 255), kw, "color", yellow)
        else:
            col = yellow if (i == len(lines) - 1 and len(lines) > 1) else (255, 255, 255)
            draw.text((lx, ty + i * pitch), ln, font=font, fill=col)
    if is_last:
        canvas = _cta_pill(canvas, LAST_SLIDE_CTA["magazine"], fp, [x0, 1250, x1, 1316], yellow, (10, 10, 10), 30)
    else:
        sf = _font(fp, 24)
        st = ""
        if st.replace(" ","") in ("내계정","다시보기연구소"):st=""
        draw.text(((CANVAS_W - _tl(draw, st, sf)) / 2, 1304), st, font=sf, fill=(120, 120, 120))
    return canvas


# ------------------------------------------------------------------ ③ 시니어·건강 초대형 가독성형
def _render_senior(cfg, idx: int, total: int, fp: str, scale: float) -> Image.Image:
    slide = cfg.slides[idx]
    ivory = (255, 248, 231)
    navy = (18, 38, 63)
    red = (229, 57, 53)
    marker = (255, 225, 77)
    is_cover, is_last = idx == 0, idx == total - 1
    has_pic = _has_real_photo(cfg, slide)
    text = slide.title_or_body or cfg.topic_title
    kw = (slide.keyword or "").strip()

    if not has_pic:
        canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), ivory)
        px0, px1 = 72, CANVAS_W - 72
        card_top, card_bot = 190, (1215 if is_last else 1225)
        cw, ch = px1 - px0, card_bot - card_top
        note_bg = render_no_photo_card(cw, ch, idx, preset_key="senior", accent=red, keyword=kw, seed=idx + 1)
        mask = Image.new("L", (cw, ch), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, cw - 1, ch - 1], radius=36, fill=255)
        canvas = _overlay_rr(canvas, [px0 + 4, card_top + 6, px1 + 4, card_bot + 8], 38, (18, 38, 63, 24))
        canvas.paste(note_bg, (px0, card_top), mask)
        draw = ImageDraw.Draw(canvas)
        if is_cover:
            label = "시니어 필독"
            lf = _font(fp, 36)
            lw = int(_tl(draw, label, lf)) + 56
            canvas = _overlay_rr(canvas, [px0, 74, px0 + lw, 74 + 68], 34, (*red, 255))
            draw = ImageDraw.Draw(canvas)
            draw.text((px0 + 28, 74 + 12), label, font=lf, fill=(255, 255, 255))
        else:
            cx, cy, d = px0, 62, 100
            bf = _font(fp, 48)
            draw.ellipse([cx, cy, cx + d, cy + d], fill=red, outline=ivory, width=4)
            num = f"{idx:02d}"
            draw.text((cx + (d - _tl(draw, num, bf)) / 2, cy + 22), num, font=bf, fill=(255, 255, 255))
            hf = _font(fp, 34)
            draw.text((cx + d + 24, cy + 30), f"핵심 포인트 {idx:02d}", font=hf, fill=navy)
        draw = ImageDraw.Draw(canvas)
        inner_top, inner_bot = card_top + 90, card_bot - 60
        inner_w = cw - 110
        lines, font, size = fit_text(
            draw, text, fp, 96 if is_cover else 82, scale, inner_w, 5,
            prefer_lines=3, max_h=inner_bot - inner_top, line_spacing=1.38,
        )
        pitch = int(size * 1.38)
        ty = inner_top + max(0, (inner_bot - inner_top - pitch * len(lines)) // 2)
        for i, ln in enumerate(lines):
            _draw_kw_line(draw, px0 + 55, ty + i * pitch, ln, font, size, navy, kw, "marker", red, marker=marker)
        if is_last:
            canvas = _cta_pill(canvas, LAST_SLIDE_CTA["senior"], fp, [px0, 1245, px1, 1318], navy, (255, 255, 255), 34)
        else:
            draw = ImageDraw.Draw(canvas)
            pf = _font(fp, 30)
            pt = f"{idx + 1:02d} / {total:02d}"
            draw.text((px1 - _tl(draw, pt, pf), 1262), pt, font=pf, fill=navy)
            _progress(draw, idx, total, px0, px1 - 190, 1274, red, bg=(226, 214, 186), th=10)
        return canvas

    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), ivory)
    px0, py0, px1 = 72, 60, CANVAS_W - 72
    py1 = 720 if is_cover else 590
    pw, ph = px1 - px0, py1 - py0
    photo = _photo(cfg, slide, pw, ph, idx + 1, preset_key="senior", accent=red)
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=36, fill=255)
    canvas = _overlay_rr(canvas, [px0 + 4, py0 + 8, px1 + 4, py1 + 10], 38, (18, 38, 63, 28))
    canvas.paste(photo, (px0, py0), mask)

    card_top = py1 + 36
    card_bot = 1230 if (is_cover or is_last) else 1215
    canvas = _overlay_rr(canvas, [px0 + 4, card_top + 6, px1 + 4, card_bot + 8], 36, (18, 38, 63, 24))
    canvas = _overlay_rr(canvas, [px0, card_top, px1, card_bot], 36, (255, 255, 255, 255), outline=(232, 220, 192, 255), width=3)
    draw = ImageDraw.Draw(canvas)

    text = slide.title_or_body or cfg.topic_title
    kw = (slide.keyword or "").strip()
    inner_top, inner_bot = card_top + 24, card_bot - (90 if is_last else 24)
    inner_w = (px1 - px0) - 96
    if is_cover:
        lines, font, size = fit_text(draw, text, fp, 100, scale, inner_w, 4, prefer_lines=3, max_h=inner_bot - inner_top, line_spacing=1.3)
        pitch = int(size * 1.3)
    else:
        lines, font, size = fit_text(draw, text, fp, 72, scale, inner_w, 5, prefer_lines=3, max_h=inner_bot - inner_top, line_spacing=1.38)
        pitch = int(size * 1.38)
    block_h = pitch * len(lines)
    ty = inner_top + max(0, (inner_bot - inner_top - block_h) // 2)
    for i, ln in enumerate(lines):
        _draw_kw_line(draw, px0 + 50, ty + i * pitch, ln, font, size, navy, kw, "marker", red, marker=marker)

    # 번호 배지(본문) / 필독 배지(표지)
    bf = _font(fp, 64)
    if is_cover:
        label = "시니어 필독"
        lf = _font(fp, 36)
        lw = int(_tl(draw, label, lf)) + 56
        canvas = _overlay_rr(canvas, [px0 + 24, py0 + 24, px0 + 24 + lw, py0 + 24 + 68], 34, (*red, 255))
        draw = ImageDraw.Draw(canvas)
        draw.text((px0 + 24 + 28, py0 + 24 + 12), label, font=lf, fill=(255, 255, 255))
    else:
        cx, cy, d = px0 + 18, py0 + 18, 104
        bf = _font(fp, 50)
        draw.ellipse([cx, cy, cx + d, cy + d], fill=red, outline=ivory, width=6)
        num = f"{idx:02d}"
        draw.text((cx + (d - _tl(draw, num, bf)) / 2, cy + 22), num, font=bf, fill=(255, 255, 255))

    if is_last:
        canvas = _cta_pill(canvas, LAST_SLIDE_CTA["senior"], fp, [px0, 1245, px1, 1318], navy, (255, 255, 255), 36)
    else:
        draw = ImageDraw.Draw(canvas)
        pf = _font(fp, 30)
        pt = f"{idx + 1:02d} / {total:02d}"
        draw.text((px1 - _tl(draw, pt, pf), 1262), pt, font=pf, fill=navy)
        _progress(draw, idx, total, px0, px1 - 190, 1274, red, bg=(226, 214, 186), th=10)
    return canvas


# ------------------------------------------------------------------ ④ 다크 임팩트 랭킹형
def _render_dark_rank(cfg, idx: int, total: int, fp: str, scale: float) -> Image.Image:
    slide = cfg.slides[idx]
    red = _rgb("#FF3B30", (255, 59, 48))
    black = (10, 10, 10)
    is_cover, is_last = idx == 0, idx == total - 1
    body_n = max(1, total - 1)
    has_pic = _has_real_photo(cfg, slide)
    if is_cover:
        photo = _photo(cfg, slide, CANVAS_W, CANVAS_H, 1, preset_key="dark_rank", accent=red)
        canvas = _gradient_fade(photo, 0.25, 0.82, black, 1.0) if has_pic else photo
    else:
        ph = 880 if has_pic else CANVAS_H
        photo = _photo(cfg, slide, CANVAS_W, ph, idx + 1, preset_key="dark_rank", accent=red)
        if has_pic:
            canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), black)
            canvas.paste(_gradient_fade(photo, 0.48, 0.96, black, 1.05), (0, 0))
        else:
            canvas = photo
    canvas = _top_shade(canvas, 0.12, 110)
    canvas = _account_pill(canvas, cfg.account_name, fp, red)
    draw = ImageDraw.Draw(canvas)
    text = slide.title_or_body or cfg.topic_title
    kw = (slide.keyword or "").strip()

    if is_cover:
        big = _font(fp, int(150 * min(scale, 1.2)))
        label = f"TOP {body_n}"
        bw = int(_tl(draw, label, big)) + 60
        canvas = _overlay_rr(canvas, [60, 150, 60 + bw, 150 + 190], 28, (*red, 255))
        draw = ImageDraw.Draw(canvas)
        draw.text((90, 150 + 8), label, font=big, fill=(255, 255, 255))
        lines, font, size = fit_text(draw, text, fp, 92, scale, CANVAS_W - 144, 3, prefer_lines=3, max_h=450, line_spacing=1.3)
        pitch = int(size * 1.3)
        bottom = 1150
        top = bottom - pitch * len(lines)
        for i, ln in enumerate(lines):
            _draw_kw_line(draw, 72, top + i * pitch, ln, font, size, (255, 255, 255), kw, "color", red, stroke=3)
        hf = _font(fp, 30)
        ht = "1위는 마지막 장에서 공개 →"
        draw.text((72, bottom + 40), ht, font=hf, fill=(210, 210, 210))
        return canvas

    rank = total - idx  # 5위→1위 역순
    nf = _font(fp, int(270 * min(scale, 1.15)))
    lf = _font(fp, 46)
    ncol = red
    base_y = 690 if has_pic else 380
    draw.text((72, base_y), "NO.", font=lf, fill=ncol)
    draw.text((72, base_y + 45), f"{rank}", font=nf, fill=(255, 255, 255) if rank != 1 else ncol)
    tx = 72 + int(_tl(draw, f"{rank}", nf)) + 44
    tx = min(tx, 430)
    avail_w = CANVAS_W - 72 - tx
    lines, font, size = fit_text(draw, text, fp, 78 if not has_pic else 74, scale, avail_w, 3, prefer_lines=3, max_h=420 if not has_pic else 340, line_spacing=1.35)
    pitch = int(size * 1.35)
    ty = base_y + 100
    for i, ln in enumerate(lines):
        _draw_kw_line(draw, tx, ty + i * pitch, ln, font, size, (255, 255, 255), kw, "color", red, stroke=0)
    if rank == 1:
        draw.text((tx, ty + pitch * len(lines) + 16), "1위 공개", font=_font(fp, 38), fill=ncol)
    if is_last:
        canvas = _cta_pill(canvas, LAST_SLIDE_CTA["dark_rank"], fp, [72, 1180, CANVAS_W - 72, 1252], red, (255, 255, 255), 30)
        draw = ImageDraw.Draw(canvas)
    _progress(draw, idx, total, 72, 850, 1283, red)
    _page_text(draw, idx, total, fp, CANVAS_W - 72, 1270)
    return canvas


_RENDERERS = {
    "story": _render_story,
    "magazine": _render_magazine,
    "senior": _render_senior,
    "dark_rank": _render_dark_rank,
}


def render_kalcopy_slide(cfg, idx: int, total: int, font_path: str, scale: float, template_key: str) -> Image.Image:
    """칼카피 프리셋 한 장(1080x1350)을 그립니다."""
    key = normalize_template_key(template_key)
    if key in ("fav1", "fav2", "fav3"):
        from core import kalcopy_channels
        return kalcopy_channels.render_slide(cfg, idx, total, font_path, scale, key)
    fn = _RENDERERS[key]
    return fn(cfg, idx, total, font_path, scale)

"""오늘의 자동 소재 추천 엔진 (실시간 Google News RSS + 내 계정 주제 + 중복 차단 + AI/규칙 하이브리드)."""
from __future__ import annotations

import email.utils
import html
import json
import logging
import random
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import app_paths
from core.command_engine import _call_ai_json, detect_ai_connection
from core.storage import load_devices_map, read_used_topics_rows

RSS_MAIN_URL = "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko"
RSS_ENTERTAINMENT_URL = "https://news.google.com/rss/headlines/section/topic/ENTERTAINMENT?hl=ko&gl=KR&ceid=KR:ko"
RSS_HEALTH_URL = "https://news.google.com/rss/headlines/section/topic/HEALTH?hl=ko&gl=KR&ceid=KR:ko"
RSS_BUSINESS_URL = "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=ko&gl=KR&ceid=KR:ko"
RSS_TECH_URL = "https://news.google.com/rss/headlines/section/topic/TECHNOLOGY?hl=ko&gl=KR&ceid=KR:ko"
RSS_SEARCH_URL = "https://news.google.com/rss/search?q={query}&hl=ko&gl=KR&ceid=KR:ko"

ALL_CATEGORIES: tuple[str, ...] = (
    "유튜브 재가공",
    "정보성 꿀팁",
    "이슈성",
    "국뽕 확장",
    "연예인",
)

CATEGORY_SEARCH_QUERIES: dict[str, tuple[str, ...]] = {
    "유튜브 재가공": (
        "유튜브 화제 OR 실화 OR 사연 OR 반전 OR 생활 속 숨은 비밀 when:14d",
        "재테크 실수 OR 사기 예방법 OR 계약 주의사항 OR 병원 꿀팁 when:14d",
    ),
    "정보성 꿀팁": (
        "지원금 신청 OR 환급 방법 OR 달라지는 제도 OR 세금 절약 꿀팁 when:14d",
        "건강검진 기준 OR 수면 건강 OR 식단 관리법 OR 생활 꿀팁 when:14d",
    ),
    "이슈성": (
        "개정 시행 OR 정책 변화 OR 앞으로 달라진다 OR 단속 기준 변경 when:14d",
        "소비자 주의 OR 금융 변화 OR 부동산 제도 OR 물가 대책 when:14d",
    ),
    "국뽕 확장": (
        "해외 반응 한국 OR 외국인 한국 감탄 OR K푸드 K컬처 수출 when:14d",
        "글로벌 한국 기술 OR 해외 언론 한국 극찬 OR 한국 시스템 세계 1위 when:14d",
    ),
    "연예인": (
        "연예인 OR 가수 OR 배우 OR 예능 OR 아이돌 OR 트로트 when:14d",
        "콘서트 컴백 OR 드라마 화제 OR 음원 차트 OR 방송인 근황 when:14d",
    ),
}

# 시효가 지난 과거 키워드 (코로나 등) 차단
_OUTDATED_TOPIC_KEYWORDS: tuple[str, ...] = (
    "코로나", "코로나19", "covid", "covid-19", "covid19", "팬데믹", "거리두기",
    "방역패스", "백신패스", "확진자", "격리해제", "실내마스크", "재난지원금",
    "아프리카돼지열병", "메르스", "사스",
)

# 앞으로 변화·시행·실용 유용 정보 우대 키워드
_FORWARD_USEFUL_KEYWORDS: tuple[str, ...] = (
    "시행", "개정", "달라지", "달라진", "변경", "예정", "앞으로", "내년", "올해",
    "신규", "확대", "개편", "지원금", "환급", "신청", "혜택", "공제", "절약",
    "방법", "기준", "주의", "예방", "대비", "체크", "점검", "꿀팁", "필수",
)

MODE_TO_CMD: dict[str, str] = {
    "유튜브 재가공": "02",
    "정보성 꿀팁": "04",
    "이슈성": "05",
    "국뽕 확장": "07",
    "연예인": "05",
}

ENTERTAINMENT_KEYWORDS: tuple[str, ...] = (
    "연예", "배우", "가수", "아이돌", "걸그룹", "보이그룹", "트로트", "예능",
    "드라마", "영화", "콘서트", "컴백", "열애", "결혼", "소속사", "시상식",
    "무대", "음원", "차트", "팬덤", "방송", "코미디언", "개그맨", "아나운서",
    "뮤직비디오", "뮤비", "팬미팅", "월드투어", "데뷔", "케이팝", "k-pop",
)

FALLBACK_VERIFIED_TOPICS: tuple[dict[str, str], ...] = (
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "전세 계약 직전 등기부등본에서 꼭 봐야 할 위험 신호",
        "thumbnail_hook": "전세 계약 도장 찍기 전\n등기부등본에서 꼭 봐야 할\n위험 신호 1가지",
        "source": "전자책 4·5장 검증 주제 풀 (생활 법률)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "경찰서 출석 요구 전화 받았을 때 바로 가면 안 되는 이유",
        "thumbnail_hook": "경찰서에서 오라고 했다고?\n바로 가면 안 되는\n진짜 이유..",
        "source": "전자책 4장 검증 주제 풀 (대본 재가공)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "최근 달라진 교통 단속 기준과 운전자가 놓치는 과태료 사례",
        "thumbnail_hook": "운전자도 모르게 찍히는\n최근 달라진 교통 단속\n핵심 기준은?",
        "source": "전자책 5장 검증 주제 풀 (생활 이슈)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "해외 여행객들이 한국 지하철 환승 시스템에 놀라는 이유",
        "thumbnail_hook": "외국인들이 한국 와서\n제일 먼저 감탄하는\n지하철의 비밀",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "겨울철 자동차 배터리 방전 막는 주차·시동 습관",
        "thumbnail_hook": "아침에 차 시동 안 걸릴 때\n대부분 놓치고 있던\n단 한 가지 습관",
        "source": "전자책 4·5장 검증 주제 풀 (생활 꿀팁)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "중고차 계약서 작성 전 침수·사고 이력 숨김 구별법",
        "thumbnail_hook": "중고차 딜러가 말 안 해주는\n계약서 속 숨은 함정\n어디를 봐야 할까?",
        "source": "전자책 4장 검증 주제 풀 (대본 재가공)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "통신비·구독료 자동결제 중 모르고 새는 금액 점검 기준",
        "thumbnail_hook": "매달 통장에서 조용히 빠져나가는\n구독료 숨은 항목\n확인해 보셨나요?",
        "source": "전자책 5장 검증 주제 풀 (소비 이슈)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "해외 편의점과 비교되는 한국 편의점 무인·배달 시스템",
        "thumbnail_hook": "외국인 유튜버가 밤마다\n한국 편의점에 들르는\n진짜 이유..",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "아이돌·배우들이 컴백 직전 이미지 변신에 성공하는 비결",
        "thumbnail_hook": "활동 뜸하던 연예인이\n컴백하자마자 반응 터진\n숨은 전략 1가지",
        "source": "전자책 5장 검증 주제 풀 (연예인 이슈)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "트로트·예능 프로그램에서 오래 사랑받는 방송인들의 공통 화법",
        "thumbnail_hook": "인기 예능 MC들이\n인터뷰마다 꼭 지키는\n말투의 비밀..",
        "source": "전자책 5장 검증 주제 풀 (연예인·예능)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "음원 차트 역주행 신화를 만든 가수들의 팬덤 소통 공식",
        "thumbnail_hook": "무명에서 차트 상위권까지\n역주행 가수들이 공통으로 한\n딱 한 가지 행동",
        "source": "전자책 5장 검증 주제 풀 (연예인·가수)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "예능 출연 한 번으로 광고 러브콜이 쏟아진 배우들의 공통점",
        "thumbnail_hook": "작품보다 예능 한 편으로\n몸값 두 배 뛴 배우의\n반전 매력 1가지",
        "source": "전자책 5장 검증 주제 풀 (연예인·배우)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "공연 전석 매진을 기록한 콘서트 장인 가수들의 무대 연출법",
        "thumbnail_hook": "티켓 오픈 1분 만에 매진\n콘서트 장인 가수가\n절대 빼지 않는 순서",
        "source": "전자책 5장 검증 주제 풀 (연예인·공연)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "건강검진 결과표에서 의사들이 가장 먼저 확인하는 수치 3가지",
        "thumbnail_hook": "정상이라고 넘겼다가 큰일\n건강검진표에서 꼭 봐야 할\n숨은 위험 수치",
        "source": "전자책 4·5장 검증 주제 풀 (생활 건강)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "연말정산·종합소득세 환급액을 늘리는 영수증 정리 기준",
        "thumbnail_hook": "남들 다 돌려받는 환급금\n나만 놓치고 있던\n공제 항목 1가지",
        "source": "전자책 4·5장 검증 주제 풀 (생활 재테크)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "식비·배달비를 절반으로 줄이는 장보기 3일 루틴",
        "thumbnail_hook": "냉장고 파먹기보다 쉬운\n월 식비 30만 원 줄인\n장보기 순서의 비밀",
        "source": "전자책 4·5장 검증 주제 풀 (생활 절약)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "아파트 관리비 고지서에서 몰래 빠져나가는 공용 항목 점검법",
        "thumbnail_hook": "매달 꼬박꼬박 내던 관리비\n이 항목 안 보면\n계속 손해 봅니다",
        "source": "전자책 4장 검증 주제 풀 (대본 재가공)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "부모님 스마트폰에 꼭 꺼둬야 하는 소액결제·스미싱 설정",
        "thumbnail_hook": "부모님 폰에서 이 설정\n안 꺼두면 순식간에\n결제 문자 날아옵니다",
        "source": "전자책 4장 검증 주제 풀 (대본 재가공)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "최근 급증한 무인매장·키오스크 분쟁에서 소비자가 주의할 점",
        "thumbnail_hook": "무인매장에서 결제 오류 났을 때\n모르고 지나치면\n억울해지는 상황",
        "source": "전자책 5장 검증 주제 풀 (생활 이슈)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "실손보험 청구 간소화 이후 달라진 병원비 환급 절차",
        "thumbnail_hook": "이제 서류 떼러 안 가도 된다?\n달라진 실손보험 청구\n꼭 확인할 1가지",
        "source": "전자책 5장 검증 주제 풀 (보험 이슈)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "해외 관광객이 한국 치안과 분실물 회수 속도에 충격받는 이유",
        "thumbnail_hook": "카페에 지갑 두고 나와도\n그대로 돌아오는 나라\n외국인이 경악한 이유",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "전 세계 의료진들이 한국 병원 예약·검사 속도를 부러워하는 이유",
        "thumbnail_hook": "해외에선 몇 달 기다리는 검사\n한국에서 당일 끝나는\n놀라운 시스템",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    # --- 유튜브 재가공 보강 (총 12개) ---
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "상속·증여 직전 가족 간 계좌이체할 때 세무서가 먼저 보는 기록",
        "thumbnail_hook": "가족끼리 보낸 생활비도\n이 문구 하나 때문에\n증여세 대상이 됩니다",
        "source": "전자책 4장 검증 주제 풀 (생활 법률·세금)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "이사 전날 전입신고·확정일자 순서를 잘못 잡으면 생기는 손해",
        "thumbnail_hook": "하루 차이로 보증금 순위가\n뒤로 밀리는 진짜 이유\n입주 전 꼭 확인하세요",
        "source": "전자책 4장 검증 주제 풀 (부동산 실무)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "보이스피싱·스미싱 문자 눌렀을 때 10분 안에 막는 응급 조치",
        "thumbnail_hook": "잘못 누른 문자 한 통\n당황해서 끄기 전에\n이 기능부터 켜야 합니다",
        "source": "전자책 4장 검증 주제 풀 (보안 대응)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "자동차 접촉사고 났을 때 현장에서 절대 먼저 쓰면 안 되는 말",
        "thumbnail_hook": "착한 마음으로 꺼낸 한 마디가\n과실 비율을 뒤집습니다\n사고 직후 대처 순서",
        "source": "전자책 4장 검증 주제 풀 (교통 대처)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "퇴직 후 건강보험료 폭탄 피하는 임의계속가입제도 활용 기준",
        "thumbnail_hook": "퇴직하자마자 날아오는 건보료\n신청 기간 놓치면\n몇 배 더 낼 수 있습니다",
        "source": "전자책 4장 검증 주제 풀 (생활 경제)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "항공권 예매 취소·지연 시 항공사에 당당히 청구할 수 있는 보상",
        "thumbnail_hook": "비행기 지연됐을 때\n대부분 몰라서 못 받는\n현금·바우처 보상 기준",
        "source": "전자책 4장 검증 주제 풀 (소비자 권리)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "월세·전세 퇴실 시 집주인이 도배·장판비 요구할 때 거절 기준",
        "thumbnail_hook": "나갈 때 수리비 내라는 집주인\n법적으로 안 내도 되는\n정확한 판례 기준",
        "source": "전자책 4장 검증 주제 풀 (임대차 분쟁)",
    },
    {
        "mode_label": "유튜브 재가공",
        "cmd_id": "02",
        "title": "수면 내시경·종합검진 전날 먹으면 검사 망치는 의외의 음식",
        "thumbnail_hook": "금식만 하면 되는 줄 알았는데\n전날 이것 먹으면\n검사 다시 해야 합니다",
        "source": "전자책 4장 검증 주제 풀 (건강 실무)",
    },
    # --- 정보성 꿀팁 보강 (총 12개) ---
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "앞으로 달라지는 국민연금·기초연금 수령액과 신청 전 점검 사항",
        "thumbnail_hook": "그냥 기다리면 손해\n연금 수령 전 반드시 확인할\n신청 타이밍 기준",
        "source": "전자책 5장 검증 주제 풀 (노후·연금)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "전기요금·난방비 누진세 구간을 피하는 가전제품 사용 시간표",
        "thumbnail_hook": "똑같이 틀었는데 요금이 반?\n누진세 구간 피하는\n가전 사용 핵심 순서",
        "source": "전자책 5장 검증 주제 풀 (생활 절약)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "청년·중장년 대상 정부 지원금·교육 바우처 한 번에 찾는 조회법",
        "thumbnail_hook": "신청 안 해서 매년 버려지는\n내 맞춤 정부 지원금\n3분 만에 찾는 공식 경로",
        "source": "전자책 5장 검증 주제 풀 (정책 혜택)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "유통기한 지난 줄 알고 버리던 식재료 소비기한 구별 기준",
        "thumbnail_hook": "달걀·우유·두부 날짜 지나도\n버리지 마세요\n달라진 소비기한 기준",
        "source": "전자책 5장 검증 주제 풀 (생활 꿀팁)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "잠들기 전 혈당 스파이크 막아주는 식사 순서와 10분 습관",
        "thumbnail_hook": "같은 밥을 먹어도 살 안 찌고\n피곤하지 않은 사람들의\n젓가락 첫 순서",
        "source": "전자책 5장 검증 주제 풀 (건강 습관)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "비행기·KTX·고속버스 예매 시 좌석 명당 고르는 실전 기준",
        "thumbnail_hook": "창가 자리보다 편하고\n짐 넣기 가장 좋은\n좌석 번호 고르는 법",
        "source": "전자책 5장 검증 주제 풀 (여행 꿀팁)",
    },
    {
        "mode_label": "정보성 꿀팁",
        "cmd_id": "04",
        "title": "숨은 보험금·휴면 예금·카드 포인트 5분 만에 현금화하는 방법",
        "thumbnail_hook": "잠자고 있던 내 돈\n수수료 없이 통장으로\n바로 옮기는 공식 사이트",
        "source": "전자책 5장 검증 주제 풀 (금융 꿀팁)",
    },
    # --- 이슈성 보강 (총 12개) ---
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "앞으로 시행되는 분리수거·일회용품 규제 변화와 가정 내 준비법",
        "thumbnail_hook": "몰라서 과태료 낼 수 있는\n새로 바뀌는 분리수거 기준\n핵심만 정리했습니다",
        "source": "전자책 5장 검증 주제 풀 (생활 정책)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "새로 개편되는 운전면허·고령 운전자 안전 제도 달라지는 점",
        "thumbnail_hook": "면허 갱신 앞둔 운전자라면\n반드시 알아야 할\n달라지는 안전 기준",
        "source": "전자책 5장 검증 주제 풀 (교통 정책)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "은행·카드사 오픈뱅킹·해외결제 수수료 개편 후 유리해진 선택법",
        "thumbnail_hook": "해외결제·환전 수수료\n이제 무작정 쓰면 손해\n새로 바뀐 혜택 비교",
        "source": "전자책 5장 검증 주제 풀 (금융 이슈)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "돌봄통합지원법 시행 이후 달라지는 어르신 재가 돌봄·복지용구 혜택",
        "thumbnail_hook": "요양원 대신 집에서 돌봄 받는\n새 제도 신청 방법과\n지원 한도 핵심 정리",
        "source": "전자책 5장 검증 주제 풀 (복지 정책)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "AI 딥페이크·사칭 광고 급증에 따른 플랫폼 신고 및 피해 예방 수칙",
        "thumbnail_hook": "유명인 얼굴 내세운 투자 광고\n진짜와 가짜 구별하는\n3초 확인 기준",
        "source": "전자책 5장 검증 주제 풀 (디지털 이슈)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "전기차·하이브리드 차량 보조금·세제 혜택 변화와 구매 전 체크리스트",
        "thumbnail_hook": "차 바꾸기 전 꼭 확인하세요\n달라지는 친환경차 보조금\n유리한 계약 시점",
        "source": "전자책 5장 검증 주제 풀 (자동차 이슈)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "소상공인·프리랜서 노란우산공제·종합소득세 공제 한도 활용 포인트",
        "thumbnail_hook": "세금 신고 앞두고 몰리면 늦는\n합법적 절세 공제 한도\n지금 챙겨야 할 기준",
        "source": "전자책 5장 검증 주제 풀 (세무 이슈)",
    },
    {
        "mode_label": "이슈성",
        "cmd_id": "05",
        "title": "장바구니 물가 상승 속 대형마트·전통시장 할인 제도 활용법",
        "thumbnail_hook": "같은 장을 봐도 30% 아끼는\n농축산물 할인 쿠폰\n매주 챙기는 방법",
        "source": "전자책 5장 검증 주제 풀 (소비 이슈)",
    },
    # --- 국뽕 확장 보강 (총 12개) ---
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "해외 관광객이 한국 대중교통 무료 환승과 실시간 도착 알림에 감탄하는 이유",
        "thumbnail_hook": "유럽·미국인들이 한국 버스 타고\n가장 먼저 영상 찍는\n놀라운 환승 시스템",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "글로벌 시장에서 한국 K-푸드·간편식 수출이 역대 최고를 경신하는 비결",
        "thumbnail_hook": "해외 마트 진열대를 휩쓸고 있는\n한국 음식들의 공통점\n현지인들이 열광한 이유",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "외국인 유학생과 여행객이 한국 올리브영·K-뷰티 매장을 필수 코스로 꼽는 이유",
        "thumbnail_hook": "명품 매장보다 외국인 줄이 더 긴\n한국 뷰티 매장의 비결\n해외에서 난리 난 제품",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "해외 공항과 비교되는 인천공항 스마트패스·수하물 처리 속도의 비밀",
        "thumbnail_hook": "외국인들이 입국하자마자 놀라는\n한국 공항의 압도적 속도\n세계 1위 비결은?",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "한국 새벽배송·로켓배송 물류 시스템을 해외 언론이 집중 조명한 이유",
        "thumbnail_hook": "밤에 주문하면 아침 문 앞에\n해외에선 불가능하다는\n한국 물류의 진짜 실력",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "외국인들이 한국 아파트·신축 주거 단지의 보안과 커뮤니티 시설에 놀라는 이유",
        "thumbnail_hook": "해외 인플루언서가 한국 집 보고\n가장 먼저 부러워한\n놀라운 생활 편의 시설",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "전 세계 반도체·조선·방산 현장에서 한국 기술력이 핵심으로 꼽히는 이유",
        "thumbnail_hook": "경쟁국들이 따라잡지 못하는\n한국 엔지니어링의 결정적 차이\n해외 주문이 몰리는 비결",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    {
        "mode_label": "국뽕 확장",
        "cmd_id": "07",
        "title": "외국인들이 한국 무료 공공 와이파이와 행정 무인발급기 속도에 충격받는 이유",
        "thumbnail_hook": "관공서에서 몇 주 걸릴 서류가\n한국에선 1분 만에 나오는\n놀라운 디지털 행정",
        "source": "전자책 5장 검증 주제 풀 (국뽕 확장)",
    },
    # --- 연예인 보강 (총 12개) ---
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "새 드라마·영화 차기작으로 연기 변신을 예고한 주연 배우들의 준비 과정",
        "thumbnail_hook": "공개 전부터 기대감 폭발\n차기작을 위해 배우가 선택한\n놀라운 변신 포인트",
        "source": "전자책 5장 검증 주제 풀 (연예인·배우)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "글로벌 월드투어·대형 페스티벌 무대에 오르는 K-POP 아티스트들의 활약",
        "thumbnail_hook": "해외 대형 스타디움까지 채운\nK-POP 가수들의 무대 준비와\n현지 팬덤 반응",
        "source": "전자책 5장 검증 주제 풀 (연예인·가수)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "유튜브·개인 채널 개설 후 본업보다 더 큰 사랑을 받는 방송인들의 소통 비결",
        "thumbnail_hook": "TV 밖에서 더 대박 난 연예인\n구독자들이 열광하는\n진솔한 콘텐츠 공식",
        "source": "전자책 5장 검증 주제 풀 (연예인·예능)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "시청률·화제성 동시 견인하는 주말 예능 프로그램들의 새로운 포맷 변화",
        "thumbnail_hook": "요즘 예능이 예전과 달라졌다\n시청자들이 다시 TV 앞으로\n모이게 만든 결정적 한 수",
        "source": "전자책 5장 검증 주제 풀 (연예인·예능)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "꾸준한 자기관리와 선한 영향력으로 세대를 넘어 사랑받는 중견 배우들의 비결",
        "thumbnail_hook": "세월이 흘러도 주연 자리를 지키는\n국민 배우들이 매일 실천하는\n의외의 루틴",
        "source": "전자책 5장 검증 주제 풀 (연예인·배우)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "신곡 컴백과 함께 라이브 무대 실력으로 재조명받는 실력파 보컬리스트",
        "thumbnail_hook": "음원보다 라이브가 더 소름 돋는다\n노래 한 소절로 반응 뒤집은\n실력파 가수의 비결",
        "source": "전자책 5장 검증 주제 풀 (연예인·가수)",
    },
    {
        "mode_label": "연예인",
        "cmd_id": "05",
        "title": "트로트 전국 투어 매진 행렬 이어가는 가수들의 팬덤 감사 이벤트",
        "thumbnail_hook": "어르신부터 젊은 팬까지 사로잡은\n트로트 스타들의 무대 매너와\n특별한 팬 사랑",
        "source": "전자책 5장 검증 주제 풀 (연예인·트로트)",
    },
)


@dataclass
class TopicRecommendation:
    mode_label: str       # "유튜브 재가공" | "정보성 꿀팁" | "이슈성" | "국뽕 확장" | "연예인"
    cmd_id: str           # "02" | "04" | "05" | "07"
    title: str
    thumbnail_hook: str
    source: str
    source_link: str = ""
    is_my_topic: bool = False
    duplicate_status: str = "중복 없음"
    account_topic: str = ""


@dataclass
class TopicRecommendResult:
    items: list[TopicRecommendation] = field(default_factory=list)
    generated_at: str = ""
    refreshed_at: str = ""
    refresh_seq: int = 0
    excluded_prev_count: int = 0
    used_ai: bool = False
    rss_count: int = 0
    excluded_count: int = 0
    my_topics: list[str] = field(default_factory=list)
    note: str = ""


def _tokenize(text: str) -> set[str]:
    cleaned = re.sub(r"[^0-9A-Za-z가-힣\s]", " ", (text or "").lower())
    return {tok for tok in cleaned.split() if len(tok) >= 2}


def _collect_used_signatures() -> list[tuple[str, set[str]]]:
    """06_기록/사용한_소재.md 및 결과물/ 폴더에서 기제작 소재 시그니처를 한 번에 수집합니다."""
    signatures: list[tuple[str, set[str]]] = []

    for row in read_used_topics_rows():
        joined = " ".join(row).strip().lower()
        if joined:
            signatures.append((joined, _tokenize(joined)))

    if app_paths.OUTPUT_DIR.exists():
        for entry in app_paths.OUTPUT_DIR.iterdir():
            if entry.is_dir():
                name = re.sub(r"^\d{8}_\d{6}_?", "", entry.name).replace("_", " ").strip().lower()
                if name:
                    signatures.append((name, _tokenize(name)))

    return signatures


def _is_duplicate_against(title: str, signatures: list[tuple[str, set[str]]]) -> bool:
    norm = (title or "").strip().lower()
    if not norm:
        return True
    toks = _tokenize(norm)
    for sig_text, sig_toks in signatures:
        if norm in sig_text or sig_text in norm:
            return True
        if toks and sig_toks:
            overlap = len(toks & sig_toks)
            threshold = max(2, min(len(toks), len(sig_toks)) // 2 + 1)
            if overlap >= threshold:
                return True
    return False


def _extract_my_account_topics() -> list[str]:
    devices = load_devices_map()
    seen: set[str] = set()
    topics: list[str] = []
    for info in devices.values():
        topic = str(info.get("topic") or "").strip()
        if topic and topic not in seen:
            seen.add(topic)
            topics.append(topic)
    return topics


def _is_outdated_topic(title: str, pub_dt: datetime | None = None) -> bool:
    """코로나 등 시효 지난 키워드, 과거 연도(작년 이전), 45일 초과 구형 기사를 차단합니다."""
    now_dt = datetime.now(timezone.utc)
    if pub_dt is not None:
        try:
            dt_utc = pub_dt if pub_dt.tzinfo else pub_dt.replace(tzinfo=timezone.utc)
            if (now_dt - dt_utc) > timedelta(days=45):
                return True
        except (TypeError, ValueError, OverflowError) as exc:
            logging.debug("RSS 날짜 비교 건너뜀: %s", exc)
            return False

    t_low = (title or "").strip().lower()
    if not t_low:
        return True
    if any(kw in t_low for kw in _OUTDATED_TOPIC_KEYWORDS):
        return True

    cur_year = datetime.now().year
    for y in range(2018, cur_year):
        y_str = str(y)
        y_short = y_str[2:]
        if y_str in t_low:
            return True
        if re.search(rf"(?:^|[^0-9]){y_short}(?:년|년도)(?![0-9])", t_low):
            return True
        if re.search(rf"(?:^|[^0-9])['’`]?{y_short}\.\s*(?:0?[1-9]|1[0-2])\.", t_low):
            return True
    return False


def _forward_useful_score(title: str) -> int:
    """앞으로 변화·시행·실용 유용 정보가 담긴 제목일수록 높은 점수를 부여합니다."""
    t_low = (title or "").lower()
    cur_year = datetime.now().year
    score = sum(1 for kw in _FORWARD_USEFUL_KEYWORDS if kw in t_low)
    if str(cur_year) in t_low or str(cur_year + 1) in t_low:
        score += 2
    return score


def _fetch_google_news_rss(url: str, timeout: int = 8, limit: int = 24) -> list[dict[str, str]]:
    """Google News RSS를 timeout=8 및 캐시 방지 헤더로 안전 조회하고 구형/코로나 기사를 제외합니다."""
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) InstaAutoStudio/1.1",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_xml = resp.read()
        root = ET.fromstring(raw_xml)
    except Exception:
        return []

    items: list[dict[str, str]] = []
    for elem in root.findall(".//item"):
        raw_title = html.unescape((elem.findtext("title") or "").strip())
        link = (elem.findtext("link") or "").strip()
        pub_raw = (elem.findtext("pubDate") or "").strip()
        pub_dt: datetime | None = None
        if pub_raw:
            try:
                pub_dt = email.utils.parsedate_to_datetime(pub_raw)
            except Exception:
                pub_dt = None
        if not raw_title:
            continue
        press = "Google News"
        title = raw_title
        if " - " in raw_title:
            parts = raw_title.rsplit(" - ", 1)
            if parts[0].strip():
                title = parts[0].strip()
                press = parts[1].strip() or press
        title = re.sub(r"\[[^\]]+\]\s*", "", title).strip()
        if len(title) < 8:
            continue
        if _is_outdated_topic(title, pub_dt):
            continue
        items.append({"title": title, "press": press, "link": link})
        if len(items) >= limit:
            break
    return items


def _classify_mode(title: str) -> str:
    t = title.lower()
    if any(k in t for k in ENTERTAINMENT_KEYWORDS):
        return "연예인"
    if any(k in t for k in ("해외", "외국", "미국", "일본", "유럽", "수출", "세계", "k-", "한국인", "글로벌")):
        return "국뽕 확장"
    if any(k in t for k in ("방법", "꿀팁", "주의", "예방", "환급", "지원금", "혜택", "기준", "절약", "점검", "수칙", "계약", "보험")):
        return "정보성 꿀팁"
    if any(k in t for k in ("논란", "인상", "하락", "개정", "발표", "급증", "급락", "단속", "사건", "충격", "변경")):
        return "이슈성"
    return "유튜브 재가공"


def _make_hidden_core_hook(title: str, mode_label: str) -> str:
    """전자책 6장 핵심 숨김 원칙(3줄 이내, 흔한 문구 금지)으로 썸네일 문구를 구성합니다."""
    clean = re.sub(r"[\"“”'‘’…·]", " ", title).strip()
    words = [w for w in clean.split() if w]
    head = " ".join(words[:4]) if len(words) > 4 else clean
    if len(head) > 18:
        head = head[:18].rstrip()

    if mode_label == "연예인":
        return f"{head}\n팬들도 놀란 비하인드\n진짜 이유는?"
    if mode_label == "정보성 꿀팁":
        return f"{head}\n대부분 놓치고 있던\n핵심 기준 1가지"
    if mode_label == "이슈성":
        return f"{head}\n지금 가장 크게 갈린\n진짜 쟁점은?"
    if mode_label == "국뽕 확장":
        return f"{head}\n해외에서 먼저 놀란\n결정적 이유.."
    return f"{head}\n사람들이 잘 모르는\n숨은 배경.."


def _refine_with_ai(
    candidates: list[TopicRecommendation],
    my_topics: list[str],
    provider: str,
    api_key: str,
    model: str,
) -> list[TopicRecommendation] | None:
    if not candidates or not api_key:
        return None

    # 카테고리별로 고르게 최대 20개까지만 AI에 넘겨 속도와 다양성을 동시에 확보
    sample_cands: list[TopicRecommendation] = []
    seen_s: set[str] = set()
    for cat in ALL_CATEGORIES:
        cat_rows = [c for c in candidates if c.mode_label == cat]
        for c in cat_rows[:4]:
            t_low = c.title.strip().lower()
            if t_low not in seen_s:
                seen_s.add(t_low)
                sample_cands.append(c)
    for c in candidates:
        if len(sample_cands) >= 20:
            break
        t_low = c.title.strip().lower()
        if t_low not in seen_s:
            seen_s.add(t_low)
            sample_cands.append(c)

    cand_lines = [
        f"{idx}. [{c.mode_label}] {c.title} (출처: {c.source})"
        for idx, c in enumerate(sample_cands, start=1)
    ]
    today_str = datetime.now().strftime("%Y년 %m월 %d일")
    cur_year = datetime.now().year
    topic_hint = ", ".join(my_topics) if my_topics else "없음(일반 대중 관심사)"
    prompt = (
        "당신은 인스타그램 캐러셀 콘텐츠 기획자입니다.\n"
        f"오늘 날짜는 {today_str}입니다. 아래 실제 수집된 주제 후보를 바탕으로 오늘 제작할 추천 소재를 다듬어 주세요.\n"
        f"- 내 계정 주제: {topic_hint}\n"
        "- 규칙:\n"
        f"  1) 코로나·{cur_year - 2}년·{cur_year - 1}년 등 이미 시효가 지난 과거 정보/행사는 절대 제외하고, 현재 기준 앞으로 시행·변화하는 제도·예정 이슈·바로 써먹을 수 있는 실용/유용 정보로 다듬으세요.\n"
        "  2) 근거 없는 가짜 수치('조회수 100만 보장' 등) 금지.\n"
        "  3) mode_label은 반드시 '유튜브 재가공', '정보성 꿀팁', '이슈성', '국뽕 확장', '연예인' 중 하나.\n"
        "  4) thumbnail_hook은 3줄 이내(\\n 구분), '모르면 손해' 같은 흔한 문구 금지, 핵심 답은 숨기기.\n"
        "  5) 반드시 JSON만 출력: {\"items\": [{\"index\": 1, \"mode_label\": \"...\", \"title\": \"...\", \"thumbnail_hook\": \"...\"}]}\n\n"
        "후보 목록:\n" + "\n".join(cand_lines)
    )
    data, _err = _call_ai_json(prompt, provider, api_key, model)
    if not data or not isinstance(data.get("items"), list):
        return None

    refined_map: dict[int, TopicRecommendation] = {}
    for row in data["items"]:
        if not isinstance(row, dict):
            continue
        try:
            idx = int(row.get("index", 0)) - 1
        except Exception:
            continue
        if idx < 0 or idx >= len(sample_cands) or idx in refined_map:
            continue
        base = sample_cands[idx]
        mode = str(row.get("mode_label") or base.mode_label).strip()
        if mode not in MODE_TO_CMD:
            mode = base.mode_label
        title = str(row.get("title") or base.title).strip() or base.title
        if base.source_link:
            # Keep the original headline tied to its URL when the rewrite changed the subject.
            from core.article_context import terms
            words=terms(base.title)[1]
            if words and sum(w in title for w in set(words))<min(2,len(set(words))):continue
        if _is_outdated_topic(title):
            continue
        hook = str(row.get("thumbnail_hook") or base.thumbnail_hook).strip() or base.thumbnail_hook
        refined_map[idx] = TopicRecommendation(
            mode_label=mode,
            cmd_id=MODE_TO_CMD[mode],
            title=title,
            thumbnail_hook=hook,
            source=base.source,
            source_link=base.source_link,
            is_my_topic=base.is_my_topic,
            duplicate_status=base.duplicate_status,
            account_topic=base.account_topic,
        )
    if len(refined_map) < 4:
        return None

    # 정교화된 항목으로 원본 후보를 교체하되 나머지 후보도 유지하여 수량이 줄지 않게 함
    replaced_orig = {sample_cands[idx].title.strip().lower(): rec for idx, rec in refined_map.items()}
    merged: list[TopicRecommendation] = []
    for c in candidates:
        key = c.title.strip().lower()
        merged.append(replaced_orig.get(key, c))
    return merged


def generate_topic_recommendations(
    target_count: int = 50,
    use_network: bool = True,
    use_ai: bool = True,
    timeout: int = 8,
    exclude_titles: Iterable[str] | None = None,
    refresh_seq: int = 0,
    preferred_category: str | None = None,
    per_category: int = 10,
) -> TopicRecommendResult:
    """실시간 RSS + 내 계정 주제 + 전자책 검증 풀로 카테고리별 최소 10개 이상 새 추천 소재를 생성합니다."""
    req_total = max(6, int(target_count))
    per_cat_min = max(1, int(per_category)) if req_total >= 15 else 0
    signatures = _collect_used_signatures()
    my_topics = _extract_my_account_topics()
    exclude_set = {str(t).strip().lower() for t in (exclude_titles or []) if str(t).strip()}

    from core.settings_manager import load_app_settings

    topic_cfg = load_app_settings().get("topic", {})
    inc_raw = str(topic_cfg.get("include_keywords") or "")
    exc_raw = str(topic_cfg.get("exclude_keywords") or "")
    include_kws = [k.strip() for k in re.split(r"[,;\n]+", inc_raw) if k.strip()]
    exclude_kws = [k.strip().lower() for k in re.split(r"[,;\n]+", exc_raw) if k.strip()]
    cat_cfg = topic_cfg.get("categories") if isinstance(topic_cfg.get("categories"), dict) else {}
    celeb_enabled = bool(cat_cfg.get("연예인", True))

    search_topics = list(dict.fromkeys([*my_topics, *include_kws]))

    candidates: list[TopicRecommendation] = []
    seen_titles: set[str] = set()
    excluded_count = 0
    rss_count = 0

    def _try_add(
        title: str,
        source: str,
        source_link: str = "",
        mode_label: str = "",
        thumbnail_hook: str = "",
        is_my_topic: bool = False,
        account_topic: str = "",
    ) -> None:
        nonlocal excluded_count
        norm = title.strip().lower()
        if not norm or norm in seen_titles:
            return
        if _is_outdated_topic(title):
            excluded_count += 1
            return
        if exclude_kws and any(ex in norm for ex in exclude_kws):
            excluded_count += 1
            return
        if _is_duplicate_against(title, signatures):
            excluded_count += 1
            return
        seen_titles.add(norm)
        mode = mode_label if mode_label in MODE_TO_CMD else _classify_mode(title)
        hook = thumbnail_hook or _make_hidden_core_hook(title, mode)
        candidates.append(
            TopicRecommendation(
                mode_label=mode,
                cmd_id=MODE_TO_CMD[mode],
                title=title.strip(),
                thumbnail_hook=hook,
                source=source,
                source_link=source_link,
                is_my_topic=is_my_topic,
                duplicate_status="중복 없음",
                account_topic=account_topic,
            )
        )

    if use_network:
        # 병렬 RSS 수집 태스크: 내 계정 키워드 + 주요 섹션 + 5개 카테고리 전용 최신 검색(when:14d)
        rss_tasks: list[tuple[str, str, int, str, bool, str]] = []
        for topic in search_topics[:3]:
            q = urllib.parse.quote(f"{topic} when:14d")
            rss_tasks.append((
                RSS_SEARCH_URL.format(query=q),
                f"Google News 검색 ({{press}} · 키워드: {topic})",
                10,
                "",
                (topic in my_topics),
                topic,
            ))

        if req_total>=80:
            for term in ("직장인 공감 일상","일상 꿀팁 시연","참여 투표 설문","신청 마감 모집"):
                rss_tasks.append((RSS_SEARCH_URL.format(query=urllib.parse.quote(term+" when:7d")),"Google News ({press})",12,"",False,""))
        for feed_url, feed_label, feed_limit in (
            (RSS_MAIN_URL, "Google News RSS ({press})", 24),
            (RSS_HEALTH_URL, "Google News 생활·건강 ({press})", 20),
            (RSS_BUSINESS_URL, "Google News 경제 ({press})", 20),
            (RSS_TECH_URL, "Google News IT·과학 ({press})", 20),
        ):
            rss_tasks.append((feed_url, feed_label, feed_limit, "", False, ""))

        if celeb_enabled:
            rss_tasks.append((RSS_ENTERTAINMENT_URL, "Google News 연예 ({press})", 24, "연예인", False, ""))

        for cat_name, queries in CATEGORY_SEARCH_QUERIES.items():
            if cat_name == "연예인" and not celeb_enabled:
                continue
            for q_raw in queries:
                q_enc = urllib.parse.quote(q_raw)
                rss_tasks.append((
                    RSS_SEARCH_URL.format(query=q_enc),
                    f"Google News {cat_name} ({{press}})",
                    16,
                    cat_name,
                    False,
                    "",
                ))

        with ThreadPoolExecutor(max_workers=8) as pool:
            fut_map = {
                pool.submit(_fetch_google_news_rss, url, timeout, lim): (lbl, forced_mode, is_my, acc_t)
                for (url, lbl, lim, forced_mode, is_my, acc_t) in rss_tasks
            }
            for fut in as_completed(fut_map):
                lbl, forced_mode, is_my, acc_t = fut_map[fut]
                try:
                    rows = fut.result()
                except Exception:
                    rows = []
                rss_count += len(rows)
                for item in rows:
                    _try_add(
                        title=item["title"],
                        source=lbl.format(press=item["press"]),
                        source_link=item["link"],
                        mode_label=forced_mode,
                        is_my_topic=is_my,
                        account_topic=acc_t,
                    )

    # 3) 부족분 또는 오프라인/회전 풀 확충을 위해 전자책 검증 주제 풀 전체 추가 (카테고리별 12개+ 완비)
    for fb in FALLBACK_VERIFIED_TOPICS:
        if fb["mode_label"] == "연예인" and not celeb_enabled:
            continue
        _try_add(
            title=fb["title"],
            source=fb["source"],
            source_link="",
            mode_label=fb["mode_label"],
            thumbnail_hook=fb["thumbnail_hook"],
            is_my_topic=False,
        )

    # 활성화된 관심 분야 우선 + 미래/유용 가점 + exclude_titles 회전 + 랜덤 셔플
    enabled_set = {k for k, v in cat_cfg.items() if v} if cat_cfg else set(MODE_TO_CMD.keys())
    if not enabled_set:
        enabled_set = set(MODE_TO_CMD.keys())

    fresh_pool = [c for c in candidates if c.title.strip().lower() not in exclude_set]
    repeat_pool = [c for c in candidates if c.title.strip().lower() in exclude_set]
    random.shuffle(fresh_pool)
    random.shuffle(repeat_pool)

    # 앞으로 변화·시행·유용 정보 우선 정렬 (신선도/랜덤성 유지를 위해 상위 점수대 내 셔플 효과 포함)
    fresh_pool.sort(key=lambda c: (-_forward_useful_score(c.title), 0 if c.is_my_topic else 1))
    repeat_pool.sort(key=lambda c: -_forward_useful_score(c.title))

    if preferred_category and preferred_category != "전체":
        if preferred_category == "내 계정 주제":
            fresh_pool.sort(key=lambda c: 0 if c.is_my_topic else 1)
        else:
            fresh_pool.sort(key=lambda c: 0 if c.mode_label == preferred_category else 1)

    ordered_pool = fresh_pool + repeat_pool

    if per_cat_min > 0:
        # 카테고리별 최소 per_cat_min(기본 10개) 보장 선택
        final_items: list[TopicRecommendation] = []
        chosen_titles: set[str] = set()
        active_cats = [c for c in ALL_CATEGORIES if (c != "연예인" or celeb_enabled)]
        for cat in active_cats:
            cat_cands = [c for c in ordered_pool if c.mode_label == cat and c.title.strip().lower() not in chosen_titles]
            for c in cat_cands[:per_cat_min]:
                final_items.append(c)
                chosen_titles.add(c.title.strip().lower())
        # 총 목표치까지 남은 슬롯이 있으면 나머지 유망 후보로 보충
        if len(final_items) < req_total:
            for c in ordered_pool:
                t_low = c.title.strip().lower()
                if t_low in chosen_titles:
                    continue
                if c.mode_label == "연예인" and not celeb_enabled:
                    continue
                final_items.append(c)
                chosen_titles.add(t_low)
                if len(final_items) >= req_total:
                    break
        # 전체 표시 시 특정 카테고리가 한쪽에 몰리지 않도록 라운드로빈 인터리브
        by_cat: dict[str, list[TopicRecommendation]] = {cat: [] for cat in active_cats}
        extra_items: list[TopicRecommendation] = []
        for it in final_items:
            if it.mode_label in by_cat:
                by_cat[it.mode_label].append(it)
            else:
                extra_items.append(it)
        interleaved: list[TopicRecommendation] = []
        max_len = max((len(v) for v in by_cat.values()), default=0)
        for i in range(max_len):
            for cat in active_cats:
                if i < len(by_cat[cat]):
                    interleaved.append(by_cat[cat][i])
        interleaved.extend(extra_items)
        final_items = interleaved
    else:
        # 레거시 소량 요청(예: target_count=8 테스트) 호환
        prioritized = [c for c in ordered_pool if c.is_my_topic or c.mode_label in enabled_set]
        if len(prioritized) < req_total:
            for c in ordered_pool:
                if c not in prioritized:
                    prioritized.append(c)
        if celeb_enabled:
            fresh_celeb = [c for c in fresh_pool if c.mode_label == "연예인"]
            repeat_celeb = [c for c in repeat_pool if c.mode_label == "연예인"]
            celeb_items = (fresh_celeb + repeat_celeb)[:2]
            celeb_titles = {c.title.strip().lower() for c in celeb_items}
            other_items = [c for c in prioritized if c.title.strip().lower() not in celeb_titles]
            final_items = (other_items[: max(0, req_total - len(celeb_items))] + celeb_items)[:req_total]
        else:
            final_items = prioritized[:req_total]

    used_ai_flag = False
    ai_note = "실시간 RSS + 전자책 검증 규칙 엔진"

    if use_ai and final_items:
        from core.connectors import resolve_role_ai

        prov, api_key, model, _desc = (
            resolve_role_ai("topic") if app_paths.CONNECTORS_JSON.exists() else detect_ai_connection()
        )
        if api_key:
            refined = _refine_with_ai(final_items, my_topics, prov, api_key, model)
            if refined:
                final_items = refined
                used_ai_flag = True
                ai_note = f"{prov.upper()} AI 정교화 ({model})"

    from core import policy_topics as policy
    protected = re.compile(r"실업급여|구직급여|고용보험|정책자금|정부대출|소상공인대출|자영업자대출|부가세|부가가치세|자영업자.*세금|소상공인.*세금")
    final_items = [x for x in final_items if not protected.search(re.sub(r"\s+","",x.title))]
    if cat_cfg.get("정보성 꿀팁", True) and (per_cat_min or preferred_category in ("예정 정책","정보성 꿀팁") or not preferred_category):
        official = [x for x in policy.cards(use_network,timeout)
                    if not any(k in x.title.lower() for k in exclude_kws)
                    and not _is_duplicate_against(x.title,signatures)]
        official.sort(key=lambda x:x.title.lower() in exclude_set)
        official=official[:max(1,req_total//2)]
        # 기존 분야별 수량을 가능한 한 유지
        for _ in range(max(0,len(final_items)+len(official)-req_total)):
            i=next((i for i in reversed(range(len(final_items))) if final_items[i].mode_label=="정보성 꿀팁"),-1)
            final_items.pop(i)
        final_items=official+final_items
    now_dt = datetime.now()
    now_str = now_dt.strftime("%Y-%m-%d %H:%M")
    refreshed_str = now_dt.strftime("%H:%M:%S")
    note = (
        f"{ai_note} · RSS {rss_count}건 수집 · 기제작 중복 {excluded_count}건 제외"
        if rss_count > 0
        else f"오프라인/안전 모드 ({ai_note}) · 기제작 중복 {excluded_count}건 제외"
    )

    return TopicRecommendResult(
        items=final_items,
        generated_at=now_str,
        refreshed_at=refreshed_str,
        refresh_seq=int(refresh_seq),
        excluded_prev_count=len(exclude_set),
        used_ai=used_ai_flag,
        rss_count=rss_count,
        excluded_count=excluded_count,
        my_topics=my_topics,
        note=note,
    )


def recommend_topics(
    target_count: int = 50,
    use_network: bool = True,
    use_ai: bool = True,
    timeout: int = 8,
    exclude_titles: Iterable[str] | None = None,
    refresh_seq: int = 0,
    preferred_category: str | None = None,
    per_category: int = 10,
) -> TopicRecommendResult:
    """generate_topic_recommendations의 별칭 (카테고리별 최소 10개 + exclude_titles·refresh_seq 지원)."""
    return generate_topic_recommendations(
        target_count=target_count,
        use_network=use_network,
        use_ai=use_ai,
        timeout=timeout,
        exclude_titles=exclude_titles,
        refresh_seq=refresh_seq,
        preferred_category=preferred_category,
        per_category=per_category,
    )


def _format_view_count(views: Any) -> str:
    """조회수 숫자를 읽기 쉬운 한국어 단위(만/천)로 바꿉니다."""
    try:
        num = int(views)
    except Exception:
        return ""
    if num >= 10000:
        return f"{num // 10000}만회"
    if num >= 1000:
        return f"{num / 1000:.1f}천회"
    return f"{num}회" if num > 0 else ""


def _search_youtube_api(query: str, api_key: str, timeout: int = 8, limit: int = 6) -> list[dict[str, str]]:
    """YouTube Data API v3 키가 설정된 경우 실제 영상을 검색합니다."""
    if not api_key or not query.strip():
        return []
    url = (
        "https://www.googleapis.com/youtube/v3/search"
        f"?part=snippet&type=video&maxResults={max(1, min(16, limit))}"
        f"&q={urllib.parse.quote(query.strip())}&key={urllib.parse.quote(api_key)}"
    )
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return []

    rows: list[dict[str, str]] = []
    for item in data.get("items") or []:
        if not isinstance(item, dict):
            continue
        vid = str((item.get("id") or {}).get("videoId") or "").strip()
        snip = item.get("snippet") or {}
        title = html.unescape(str(snip.get("title") or "").strip())
        channel = str(snip.get("channelTitle") or "YouTube").strip()
        if not title or not vid:
            continue
        rows.append(
            {
                "title": title,
                "link": f"https://www.youtube.com/watch?v={vid}",
                "channel": channel,
                "views": "",
            }
        )
    return rows


def _search_youtube_ytdlp(query: str, timeout: int = 12, limit: int = 6) -> list[dict[str, str]]:
    """PC에 yt-dlp가 설치된 경우 무창(CREATE_NO_WINDOW)으로 유튜브 영상을 검색합니다."""
    if not query.strip():
        return []
    from core.process_utils import run_hidden
    from core.settings_manager import check_tool_status

    yt_ok, yt_path, _, _ = check_tool_status("yt-dlp")
    if not yt_ok or not yt_path:
        return []

    cmd = [
        yt_path,
        "--ignore-config", "--no-plugin-dirs", "--flat-playlist",
        "--dump-single-json",
        "--no-warnings",
        f"ytsearch{max(1, min(16, limit))}:{query.strip()}",
    ]
    try:
        proc = run_hidden(cmd, timeout=timeout)
    except Exception:
        return []
    if proc.returncode != 0 or not proc.stdout:
        return []

    try:
        data = json.loads(proc.stdout)
    except Exception:
        return []

    rows: list[dict[str, str]] = []
    for entry in (data.get("entries") or [])[:limit]:
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()
        vid = str(entry.get("id") or "").strip()
        url = str(entry.get("webpage_url") or entry.get("url") or "").strip()
        if not url and vid:
            url = f"https://www.youtube.com/watch?v={vid}"
        elif url and not url.startswith("http"):
            url = f"https://www.youtube.com/watch?v={url}"
        channel = str(entry.get("channel") or entry.get("uploader") or "YouTube").strip()
        views = _format_view_count(entry.get("view_count"))
        if not title or not url:
            continue
        rows.append({"title": title, "link": url, "channel": channel, "views": views})
    return rows


def search_topics(
    query: str,
    source: str = "전체",
    limit: int = 12,
    use_network: bool = True,
    timeout: int = 8,
) -> TopicRecommendResult:
    """사용자가 입력한 키워드로 뉴스·이슈, 유튜브 영상 소재를 실시간 검색합니다."""
    clean_query = (query or "").strip()
    if not clean_query:
        return generate_topic_recommendations(target_count=8, use_network=use_network, use_ai=False, timeout=timeout)

    from core.settings_manager import load_app_settings

    signatures = _collect_used_signatures()
    my_topics = _extract_my_account_topics()
    app_cfg = load_app_settings()
    topic_cfg = app_cfg.get("topic", {})
    youtube_api_key = str(topic_cfg.get("youtube_api_key") or "").strip()

    src_key = (source or "전체").strip()
    from core import policy_topics as policy
    pattern=policy.relevant(clean_query)
    if pattern and src_key=="전체":
        blocked=[k.strip().lower() for k in re.split(r"[,;\n]+",str(topic_cfg.get("exclude_keywords") or "")) if k.strip()]
        hits=[x for x in policy.cards(use_network,timeout) if re.search(pattern,x.title)
              and not _is_duplicate_against(x.title,signatures) and not any(k in x.title.lower() for k in blocked)]
        return TopicRecommendResult(items=hits[:limit],generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),note="예정 정책 · 공식 일정 및 신청 준비")
    want_news = src_key in ("전체", "뉴스·이슈")
    want_yt = src_key in ("전체", "유튜브 영상")


    results: list[TopicRecommendation] = []
    dup_fallback: list[TopicRecommendation] = []
    seen_titles: set[str] = set()
    excluded_count = 0
    collected_count = 0
    source_counts: list[str] = []

    def _add_item(
        title: str,
        item_source: str,
        source_link: str,
        mode_label: str,
        cmd_id: str,
    ) -> None:
        nonlocal excluded_count
        norm = title.strip().lower()
        if not norm or norm in seen_titles:
            return
        if _is_outdated_topic(title):
            excluded_count += 1
            return
        seen_titles.add(norm)
        hook = _make_hidden_core_hook(title, mode_label)
        is_dup = _is_duplicate_against(title, signatures)
        rec = TopicRecommendation(
            mode_label=mode_label,
            cmd_id=cmd_id,
            title=title.strip(),
            thumbnail_hook=hook,
            source=item_source,
            source_link=source_link,
            is_my_topic=any(t.lower() in norm for t in my_topics),
            duplicate_status="기제작 중복 (주의)" if is_dup else "중복 없음",
            account_topic="",
        )
        if is_dup:
            excluded_count += 1
            dup_fallback.append(rec)
            return
        results.append(rec)

    if use_network:
        # 유튜브 검색(가장 느림)을 먼저 따로 시작해 두고, 그동안 뉴스를 찾는다. 둘을 차례로 하면 기다림이 두 배가 된다.
        from concurrent.futures import ThreadPoolExecutor
        def _yt_search():
            rows: list[dict[str, str]] = []
            if youtube_api_key:
                rows = _search_youtube_api(clean_query, youtube_api_key, timeout=timeout, limit=16)
            if not rows:
                rows = _search_youtube_ytdlp(clean_query, timeout=15, limit=16)
            return rows
        _pool = ThreadPoolExecutor(1)
        yt_future = _pool.submit(_yt_search) if want_yt else None
        _pool.shutdown(wait=False)
        # 1) 뉴스·이슈 (Google News Korea 검색 RSS)
        if want_news:
            rss_url = RSS_SEARCH_URL.format(query=urllib.parse.quote(clean_query))
            news_rows = _fetch_google_news_rss(rss_url, timeout=timeout, limit=24)
            collected_count += len(news_rows)
            if news_rows:
                source_counts.append(f"뉴스 {len(news_rows)}건")
            for row in news_rows:
                mode = _classify_mode(row["title"])
                if mode == "유튜브 재가공":
                    mode = "이슈성"
                _add_item(
                    title=row["title"],
                    item_source=f"뉴스·이슈 ({row['press']})",
                    source_link=row["link"],
                    mode_label=mode,
                    cmd_id="05",
                )

        # 2) 유튜브 영상 (API 키 우선, 미설정/실패 시 yt-dlp 무창 조회)
        if want_yt:
            try:
                yt_rows = yt_future.result(timeout=25) if yt_future else []
            except Exception:
                yt_rows = []
            collected_count += len(yt_rows)
            if yt_rows:
                source_counts.append(f"유튜브 {len(yt_rows)}건")
            for row in yt_rows:
                view_txt = f" · 조회수 {row['views']}" if row.get("views") else ""
                _add_item(
                    title=row["title"],
                    item_source=f"유튜브 영상 ({row['channel']}{view_txt})",
                    source_link=row["link"],
                    mode_label="유튜브 재가공",
                    cmd_id="02",
                )

    # 검색 결과가 모두 기제작 중복으로 걸러진 경우 안내용으로 중복 표시 카드 유지
    final_items = results[:limit] if results else dup_fallback[:limit]
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
    src_summary = " · ".join(source_counts) if source_counts else "검색 결과 없음"
    note = f"'{clean_query}' ({src_key}) · {src_summary} · 기제작 중복 {excluded_count}건 제외"

    return TopicRecommendResult(
        items=final_items,
        generated_at=now_str,
        used_ai=False,
        rss_count=collected_count,
        excluded_count=excluded_count,
        my_topics=my_topics,
        note=note,
    )

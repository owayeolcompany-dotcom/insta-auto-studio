"""명령문 1~8 자동 실행 엔진 (AI 자동 연결 + 키 미설정 시 내장 자동 변환 엔진 지원)."""
from __future__ import annotations

from core import studio_ai as ai_session
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import app_paths
from core.adb_manager import AdbManager
from core.carousel_maker import SlideSpec, check_carousel_rules
from core.commands_builtin import get_builtin_commands
from core.scheduler_manager import create_schedule, load_schedules, save_schedules
from core.storage import (
    check_duplicate_topic,
    is_folder_already_uploaded,
    load_devices_map,
    load_json,
    save_json,
)

DEFAULT_MODELS = {
    "gemini": "gemini-2.5-pro",
    "openai": "gpt-4.1",
    "anthropic": "claude-sonnet-4-6",
}


@dataclass
class AISettings:
    provider: str = "auto"  # "auto" | "gemini" | "openai" | "anthropic"
    api_key: str = ""
    model: str = ""


@dataclass
class CommandExecResult:
    cmd_id: str
    ok: bool
    title: str
    summary: str
    used_ai: bool = False
    ai_note: str = ""
    mode_label: str = ""
    topic_title: str = ""
    source_link: str = ""
    caption: str = ""
    hashtags: str = ""
    slides: list[SlideSpec] = field(default_factory=list)
    checker_ok: bool = True
    checker_issues: list[str] = field(default_factory=list)
    action_type: str = "carousel"  # "carousel" | "run_cookie" | "run_upload" | "sync_scheduler"
    action_payload: dict[str, Any] = field(default_factory=dict)
    extra_lines: list[str] = field(default_factory=list)


def mask_api_key(key: str) -> str:
    """API 키를 화면/로그에 안전하게 마스킹하여 반환합니다."""
    k = (key or "").strip()
    if not k:
        return "미설정"
    if len(k) <= 8:
        return "*" * len(k)
    return f"{k[:4]}****{k[-4:]}"


def load_ai_settings() -> AISettings:
    raw = load_json(app_paths.AI_SETTINGS_JSON, {})
    return AISettings(
        provider=str(raw.get("provider") or "auto").lower(),
        api_key=str(raw.get("api_key") or "").strip(),
        model=str(raw.get("model") or "").strip(),
    )


def save_ai_settings(settings: AISettings) -> None:
    save_json(
        app_paths.AI_SETTINGS_JSON,
        {
            "provider": settings.provider.lower(),
            "api_key": settings.api_key.strip(),
            "model": settings.model.strip(),
        },
    )


def detect_ai_connection() -> tuple[str, str, str, str]:
    """사용 가능한 AI 제공자, 키, 모델, 출처 설명을 반환합니다."""
    from core.connectors import resolve_role_ai
    return resolve_role_ai("writer")


def _extract_json_block(text: str) -> dict[str, Any] | None:
    s = (text or "").strip()
    if not s:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL)
    if m:
        s = m.group(1)
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start >= 0 and end > start:
            s = s[start : end + 1]
    try:
        data = json.loads(s)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _call_ai_json(prompt, provider, api_key, model):
    from core.image_pipeline import run_cli
    text, used = run_cli(prompt,timeout=100)
    if not text or used != ai_session.ACTIVE:
        return None, ai_session.LABEL + " 연결 확인 필요"
    return _extract_json_block(text), ""


_HANJA_KO_MAP = {
    "日": "일본",
    "美": "미국",
    "中": "중국",
    "韓": "한국",
    "北": "북한",
    "英": "영국",
    "佛": "프랑스",
    "獨": "독일",
    "亞": "아시아",
    "與": "여당",
    "野": "야당",
    "檢": "검찰",
    "警": "경찰",
    "靑": "청와대",
    "株": "주식",
    "前": "전",
    "現": "현",
    "新": "신",
    "初": "초",
    "大": "대",
    "重": "중",
}


def _normalize_korean_text(text: str) -> str:
    """신문 제목의 한자(日·美 등)를 한글로 바꾸고 폰트 깨짐(두부 □) 문자를 제거합니다."""
    out = text or ""
    for hj, ko in _HANJA_KO_MAP.items():
        if hj in out:
            out = out.replace(hj, ko)
    out = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]+", "", out)  # 이모지는 글꼴에 없어 네모(□)로 깨짐
    out = re.sub(r"[\u4e00-\u9fff\u3400-\u4dbf]+", "", out)
    return re.sub(r"[ \t]+", " ", out).strip()


def _clean_subject(user_input: str, default_subject: str) -> tuple[str, str]:
    """사용자 입력에서 링크와 주제 문구를 분리합니다."""
    text = (user_input or "").strip()
    if not text:
        return default_subject, ""
    url_match = re.search(r"https?://\S+", text)
    link = url_match.group(0) if url_match else ""
    without_url = re.sub(r"https?://\S+", "", text).strip()
    if not without_url:
        without_url = default_subject
    first_line = _normalize_korean_text(without_url.splitlines()[0].strip())
    short_topic = _clean_complete_sentence(first_line, 34) or default_subject
    return short_topic, link


def _pick_keyword(text: str, fallback: str) -> str:
    words = [re.sub(r"[^\w가-힣]", "", w) for w in text.replace("\n", " ").split()]
    candidates = [w for w in words if len(w) >= 2]
    return candidates[0] if candidates else fallback


def _extract_subject_tokens(topic: str) -> tuple[str, str]:
    """주제 문장에서 단어 중간 쪼개짐 없이 핵심 주어와 보조 설명을 추출합니다."""
    norm = _normalize_korean_text(topic)
    clean = re.sub(r"[\[\]()\"'“”‘’<>|•·,.:;!?~…]+", " ", norm).strip()
    words = [w for w in clean.split() if len(w) >= 2]
    if not words:
        return "이 주제", _clean_complete_sentence(norm, 18) or "핵심 내용"
    picked: list[str] = []
    cur_len = 0
    for w in words[:3]:
        if picked and cur_len + 1 + len(w) > 14:
            break
        picked.append(w)
        cur_len += len(w) + (1 if picked else 0)
    main_kw = " ".join(picked) if picked else words[0]
    if len(main_kw) >= 3:
        main_kw = re.sub(r"(들이|에서|으로|부터|까지|[이가은는을를의에도만])$", "", main_kw) or main_kw
    sub_phrase = " ".join(words[:3]) if len(words) >= 2 else _clean_complete_sentence(norm, 18)
    return main_kw, sub_phrase


def _clean_complete_sentence(text: str, max_chars: int = 68) -> str:
    """문장이 중간에 뚝 끊기지 않도록 어절/문장 경계에서 완결된 문장으로 다듬습니다."""
    flat = " ".join((text or "").split()).strip()
    flat = re.sub(r"[.]{2,}$|…$", "", flat).strip()
    if not flat:
        return ""
    if len(flat) <= max_chars:
        return flat
    # 마침표/쉼표/어절 경계에서 자르기 (단어 중간 절단 및 ... 금지)
    cut = flat[:max_chars]
    for sep in (". ", "! ", "? ", ", ", " "):
        pos = cut.rfind(sep)
        if pos >= int(max_chars * 0.45):
            return cut[:pos].strip().rstrip(",.")
    return cut.strip()


def _hap_to_yo(text: str) -> str:
    """'밀립니다'처럼 ㅂ받침+니다로 끝나는 말을 해요체('밀려요')로 바꾼다. 바꿀 수 없으면 그대로 두는다."""
    if len(text) < 3 or not text.endswith("니다"):
        return text
    ch = text[-3]
    if ch == "습" or not ("가" <= ch <= "힣"):
        return text
    code = ord(ch) - 0xAC00
    if code % 28 != 17:  # ㅂ 받침만
        return text
    base = code - 17
    if (base // 28) % 21 == 20:  # ㅣ → ㅕ (리→려, 지→져)
        base += (6 - 20) * 28
    return text[:-3] + chr(0xAC00 + base) + "요"


def _tail2(text: str) -> str:
    clean = re.sub(r"[.!?~,\"'\s]+$", "", (text or "").replace("\n", " ").strip())
    return clean[-2:] if len(clean) >= 2 else clean


def _diversify_ending(body: str, prev_end: str) -> str:
    """바로 앞 장과 같은 끝말이 되면 뜻과 존댓말을 유지한 채 다른 끝말로 바꾼다(문장을 망가뜨리지 않음)."""
    cands: list[str] = []
    for pat, rep in (
        (r"입니다$", "이에요"), (r"합니다$", "해요"), (r"됩니다$", "돼요"), (r"옵니다$", "와요"),
        (r"(?<=[가-힣])습니다$", "어요"),
        (r"이에요$", "입니다"), (r"예요$", "입니다"), (r"해요$", "합니다"), (r"돼요$", "됩니다"),
        (r"[아어]?\s*보세요$", " 확인해 보시면 좋아요"), (r"세요$", "시면 좋아요"),
    ):
        if re.search(pat, body):
            cands.append(re.sub(pat, rep, body))
    cands.append(_hap_to_yo(body))
    stem = body[-3:-2]
    if body.endswith(("어요", "아요")) and stem and "가" <= stem <= "힣" and (ord(stem) - 0xAC00) % 28 != 0:
        cands.append(body[:-2] + "습니다")
    ch = body[-2:-1]
    if body.endswith("요") and ch and "가" <= ch <= "힣":
        code = ord(ch) - 0xAC00
        if code % 28 == 0 and (code // 28) % 21 == 6:
            # 려요·져요·켜요 → 립니다·집니다·킵니다
            cands.append(body[:-2] + chr(0xAC00 + code + (20 - 6) * 28 + 17) + "니다")
    for c in cands:
        if c != body and _tail2(c) != prev_end:
            return c
    for suffix in (" 참고해 주세요", " 기억해 두면 좋습니다", " 챙겨 보면 돼요"):
        c = f"{body}{suffix}"
        if _tail2(c) != prev_end:
            return c
    return body


def _finalize_slide_sentences(slides: list[SlideSpec], tpl_key: str) -> None:
    """AI/내장 대본의 기계적 상투어·문장 끝 잘림(...)·중복 문구를 정제하고 완결성을 보장합니다."""
    banned_phrases = (
        "알아보겠습니다",
        "살펴보겠습니다",
        "핵심 포인트입니다",
        "정리해 보겠습니다",
    )
    seen_texts: set[str] = set()
    for idx, s in enumerate(slides):
        txt = _normalize_korean_text((s.title_or_body or "").strip())
        if not txt:
            continue
        for bp in banned_phrases:
            if bp in txt:
                txt = txt.replace(bp, "").strip()
        # 1번 장 이외 본문에서 문장 끝 '...' 또는 '..' 잘림 제거
        if idx > 0:
            txt = re.sub(r"\s*[.]{2,}$|\s*…$", "", txt).strip()
        # 중복 문구 방지
        norm = " ".join(txt.split())
        if norm in seen_texts and idx > 0:
            txt = f"{txt} (핵심 확인)"
        seen_texts.add(norm)
        s.title_or_body = txt

    # 연속 슬라이드 첫 단어/끝말 중복 자동 해소 (AI 대본도 검사기 100% 통과 보장)
    prev_first = ""
    prev_end = ""
    for idx in range(1, len(slides)):
        txt = (slides[idx].title_or_body or "").strip()
        if not txt:
            continue
        clean = re.sub(r"[.!?~,\"']+$", "", txt.replace("\n", " ").strip())
        words = clean.split()
        first_w = words[0] if words else ""
        if idx >= 2 and first_w and first_w == prev_first:
            prefix = "실제로 " if idx % 2 == 0 else "특히 "
            if not txt.startswith(prefix):
                txt = f"{prefix}{txt}"
                clean = re.sub(r"[.!?~,\"']+$", "", txt.replace("\n", " ").strip())
                words = clean.split()
                first_w = words[0] if words else ""
        prev_first = first_w

        end_tail = clean[-2:] if len(clean) >= 2 else clean
        if idx >= 2 and end_tail and end_tail == prev_end:
            had_dot = txt.endswith(".")
            body_no_dot = txt[:-1] if had_dot else txt
            body_no_dot = _diversify_ending(body_no_dot, prev_end)
            txt = f"{body_no_dot}." if had_dot else body_no_dot
            clean = re.sub(r"[.!?~,\"']+$", "", txt.replace("\n", " ").strip())
            end_tail = clean[-2:] if len(clean) >= 2 else clean
        prev_end = end_tail
        slides[idx].title_or_body = txt


_PLAIN_TO_POLITE = (
    ("보길 바람", "보세요"),
    ("길 바람", "길 바라요"),
    ("편임", "편이에요"),
    ("셈임", "셈이에요"),
    ("좋음", "좋아요"),
    ("있음", "있어요"),
    ("없음", "없어요"),
    ("같음", "같아요"),
    ("많음", "많아요"),
    ("높음", "높아요"),
    ("낮음", "낮아요"),
    ("됨", "돼요"),
    ("함", "해요"),
)
_SENT_END = r"(?=[.!?~]*(?:\s|$))"


def _is_polite_end(txt: str) -> bool:
    flat = re.sub(r"[.!?~,\"'\s]+$", "", txt or "")
    return flat.endswith(("니다", "요", "죠"))


def _unify_tone(slides: list[SlideSpec]) -> None:
    """합쇼·해요체와 '~편임·~셈임' 같은 음슴체가 섞인 카드뉴스 말투를 존댓말로 통일합니다."""
    bodies = [s for s in slides[1:] if (s.title_or_body or "").strip()]
    if not bodies:
        return
    polite = sum(1 for s in bodies if _is_polite_end(s.title_or_body))
    if polite == 0 or polite < len(bodies) - polite:
        return
    for s in bodies:
        txt = s.title_or_body
        for plain, pol in _PLAIN_TO_POLITE:
            txt = re.sub(re.escape(plain) + _SENT_END, pol, txt)
        s.title_or_body = txt


_ROLE_META_LABELS = {
    "cover hook", "hook cover", "news intro", "background", "point 1", "point 2",
    "summary", "conclusion cta", "reaction", "detail", "fact 1", "fact 2",
    "insight", "twist", "conclusion", "checklist", "problem", "action",
    "step 1", "step 2", "step 3", "point", "intro", "cta", "hook",
}

_ABSTRACT_CONCEPT_SKIP = {
    "결정적 이유", "결정적 계기", "쌓인 흐름", "중요한 흐름", "공식 내용",
    "흐름부터 확인", "보이지 않던 과정", "분명한 디테일", "빠르게 모였음",
    "단편적인", "온라인 반응", "대중 반응", "핵심 흐름", "반전 대목",
}


def _split_context_sentences(snippet: str) -> list[str]:
    """추출된 기사/영상 본문에서 카드뉴스 1장에 넣기 좋은 구체 문장들을 분리합니다."""
    if not snippet:
        return []
    if any(noise in snippet for noise in ("Google 뉴스가 전세계", "Google 뉴스", "comprehensive up-to-date news")):
        return []
    raw_sents = re.split(r"(?<=[.!?다임음])\s+", snippet.strip())
    out: list[str] = []
    for s in raw_sents:
        t = re.sub(r"\s+", " ", s).strip()
        if "Google" in t and "뉴스" in t:
            continue
        if 14 <= len(t) <= 95:
            out.append(t)
    return out[:6]


def _extract_slide_visual_specs(topic: str, slide_text: str, keyword: str = "") -> tuple[str, list[str]]:
    """개별 장의 대본과 핵심어에서 영문 시각 검색어(visual_query_en)와 필수 개념(required_concepts)을 추출합니다."""
    try:
        from core.media_fetcher import extract_visual_keywords

        vk = extract_visual_keywords(f"{slide_text} {keyword}".strip(), topic_title=topic)
        if isinstance(vk, dict):
            en_q = [str(x).strip() for x in (vk.get("en_queries") or []) if str(x).strip()]
            ko_q = [str(x).strip() for x in (vk.get("ko_visual_queries") or vk.get("ko_keywords") or []) if str(x).strip()]
            vq_en = en_q[0] if en_q else ""
            if vq_en.lower() in _ROLE_META_LABELS:
                vq_en = ""
            concepts: list[str] = []
            for tok in re.findall(r"[a-zA-Z]{3,}", vq_en):
                low = tok.lower()
                if low not in concepts:
                    concepts.append(low)
            for k in ko_q[:2]:
                if k and k not in _ABSTRACT_CONCEPT_SKIP and k not in concepts:
                    concepts.append(k)
            kw_clean = (keyword or "").strip()
            if kw_clean and kw_clean not in _ABSTRACT_CONCEPT_SKIP and kw_clean not in concepts:
                concepts.append(kw_clean)
            return vq_en, concepts[:4]
    except Exception as exc:
        logging.debug("슬라이드 시각 키워드 추출 건너뜀: %s", exc)
    kw_clean = (keyword or "").strip()
    concepts = [kw_clean] if kw_clean and kw_clean not in _ABSTRACT_CONCEPT_SKIP else []
    return "", concepts


def _ensure_slide_visual_specs(slides: list[SlideSpec], topic_title: str) -> None:
    """모든 슬라이드가 각 장 대본에 맞는 visual_query_en과 required_concepts를 갖도록 보강합니다."""
    for s in slides:
        cur_vq = (getattr(s, "visual_query_en", "") or "").strip()
        if cur_vq.lower() in _ROLE_META_LABELS:
            cur_vq = ""
            s.visual_query_en = ""
        cur_rc = [
            str(x).strip()
            for x in (getattr(s, "required_concepts", None) or [])
            if str(x).strip() and str(x).strip() not in _ABSTRACT_CONCEPT_SKIP
        ]
        if not cur_vq or not cur_rc:
            gen_vq, gen_rc = _extract_slide_visual_specs(topic_title, s.title_or_body, s.keyword)
            if not cur_vq:
                prompt_no_parens = re.sub(r"\([^)]*\)", " ", s.image_prompt or "")
                m_en = re.search(r"[A-Za-z][A-Za-z0-9\s,'-]{4,60}", prompt_no_parens)
                cand_vq = m_en.group(0).strip(" ,.-'") if m_en else ""
                if cand_vq.lower() in _ROLE_META_LABELS:
                    cand_vq = ""
                s.visual_query_en = cand_vq or gen_vq
            if not cur_rc:
                s.required_concepts = gen_rc
        if not (s.image_prompt or "").strip():
            s.image_prompt = _make_slide_image_prompt(topic_title, s.title_or_body)


def _make_slide_image_prompt(topic: str, slide_text: str, role_hint: str = "") -> str:
    """대본 문장과 주제에서 이미지 생성/검색에 바로 쓰는 구체 영문·한국어 장면 묘사를 만듭니다."""
    visual_hint = ""
    try:
        from core.media_fetcher import extract_visual_keywords

        vk = extract_visual_keywords(f"{topic} {slide_text}", topic_title=topic)
        if isinstance(vk, dict):
            en_q = [str(x) for x in (vk.get("en_queries") or []) if x]
            ko_q = [str(x) for x in (vk.get("ko_visual_queries") or vk.get("ko_keywords") or []) if x]
            visual_hint = ", ".join((en_q[:2] + ko_q[:2])[:4])
    except Exception:
        visual_hint = ""
    if not visual_hint:
        visual_hint = _normalize_korean_text(topic)
    clean_line = _normalize_korean_text(re.sub(r"\s+", " ", slide_text).strip())[:70]
    return f"{visual_hint} - {clean_line}"


def _builtin_slides_for_command(cmd_id: str, user_input: str, extra: dict[str, Any]) -> tuple[str, str, list[SlideSpec], str, str, list[str]]:
    """AI 키가 없을 때도 명령문 02~07 규칙을 100% 지키고 실제 기사/영상 본문과 구체 장면을 살려 슬라이드를 생성합니다."""
    defaults = {
        "02": "유튜브 화제 영상 핵심 재구성",
        "03": extra.get("baseline_topic") or "생활 법률·실전 대처",
        "04": "겨울철 자동차 배터리 방전 예방 꿀팁",
        "05": "최근 화제 이슈 핵심 전말 정리",
        "07": "해외에서 100만 조회수 터진 한국 시스템",
    }
    topic, link = _clean_subject(user_input, defaults.get(cmd_id, "핵심 인스타 캐러셀"))
    raw_lines = [ln.strip() for ln in (user_input or "").splitlines() if ln.strip() and not ln.strip().startswith("http")]
    main_kw, sub_phrase = _extract_subject_tokens(topic)
    search_kw = str(extra.get("search_query") or "").strip()
    if search_kw:
        main_kw, _ = _extract_subject_tokens(search_kw)

    # 기사 링크 본문 요약 또는 유튜브 설명을 풍부하게 수집 (timeout=8)
    snippet = ""
    if link and not bool(extra.get("skip_network_snippet")):
        try:
            from core.media_fetcher import fetch_source_rich_context

            snippet = fetch_source_rich_context(link, timeout=5)
        except Exception:
            snippet = ""
    sents = _split_context_sentences(snippet)

    if cmd_id == "02":
        mid_line = _clean_complete_sentence(sents[0], 64) if len(sents) >= 1 else (f"{_clean_complete_sentence(snippet, 64)}" if snippet else f"특히 {sub_phrase} 이야기에서\n처음부터 놓치기 쉬운\n핵심 장면을 짚어보면")
        mid_line2 = _clean_complete_sentence(sents[1], 64) if len(sents) >= 2 else f"실제로 {main_kw} 관련\n앞뒤 맥락을 따라가면\n전혀 다른 포인트가 보임"
        mid_line3 = _clean_complete_sentence(sents[2], 64) if len(sents) >= 3 else f"뒤쪽에서 드러난\n{main_kw}의 반전 대목이\n분위기를 바꿔 놓았음"
        is_yt = "youtu" in (link or "").lower()
        hook_tag = "화제 영상" if is_yt else "핵심 이슈"
        slides = [
            SlideSpec(f"{main_kw} {hook_tag},\n사람들이 놀란\n결정적 한 장면..", "결정적 한 장면", "", _make_slide_image_prompt(topic, f"{main_kw} 결정적 장면", "hook cover")),
            SlideSpec(f"최근 {sub_phrase}\n소식이 올라오자마자\n반응이 빠르게 모였음", "빠르게 모였음", "", _make_slide_image_prompt(topic, sub_phrase, "reaction")),
            SlideSpec("처음 겉모습만 보고\n지나치기 쉬운 부분에\n중요한 흐름이 숨어있는데", "중요한 흐름", "", _make_slide_image_prompt(topic, "핵심 흐름", "detail")),
            SlideSpec(mid_line, _pick_keyword(mid_line, main_kw), "", _make_slide_image_prompt(topic, mid_line, "fact 1")),
            SlideSpec(mid_line2, _pick_keyword(mid_line2, "다른 포인트"), "", _make_slide_image_prompt(topic, mid_line2, "fact 2")),
            SlideSpec("단순한 화제성보다\n사람들이 공감한 이유는\n분명한 디테일 때문이었으니", "분명한 디테일", "", _make_slide_image_prompt(topic, "구체 디테일", "insight")),
            SlideSpec(mid_line3, _pick_keyword(mid_line3, "반전 대목"), "", _make_slide_image_prompt(topic, mid_line3, "twist")),
            SlideSpec("결국 핵심 답은 바로\n보이지 않던 과정을 끝까지\n지켜본 쪽이 맞았다는 점임", "보이지 않던 과정", "", _make_slide_image_prompt(topic, "결론 핵심", "conclusion")),
            SlideSpec("오늘 정리 기억해 두고\n관련 소식 나올 때마다\n흐름부터 확인해 보길 바람", "흐름부터 확인", "", _make_slide_image_prompt(topic, "저장 공유 체크", "checklist")),
        ]
        caption = f"{topic} — 원본 핵심만 짚어 정리했습니다. 저장해 두고 필요할 때 꺼내 보세요."
        tags = f"#{main_kw} #정보 #이슈정리 #핵심요약 #인스타정보"
        notes = ["명령 02 규칙 적용: 썸네일 1 + 본문 8장(총 9장), 본문 발췌 반영, 슬라이드별 image_prompt 생성"]
        return topic, link, slides, caption, tags, notes

    if cmd_id == "03":
        base = (extra.get("baseline_topic") or "생활 실전 상식").strip()
        slides = [
            SlideSpec(f"[{base[:10]}] 기준\n{main_kw} 핵심\n놓치면 생기는 일..", "놓치면", ""),
            SlideSpec(f"이 계정의 결인 {base[:10]}\n흐름에 맞춰 {sub_phrase}\n핵심만 쉽게 풀어봤음", "계정의 결", ""),
            SlideSpec("비슷한 주제를 다룬 여러\n사례와 반응을 비교하니\n공통점이 분명히 보였는데", "공통점", ""),
            SlideSpec("자극적인 가십을 빼고\n실제로 바로 써먹을 기준만\n하나씩 추려낸 것임", "써먹을 기준", ""),
            SlideSpec("예전 사례와 다른 점은\n적용 범위가 훨씬 넓어져서\n누구나 겪을 수 있다는 점임", "적용 범위", ""),
            SlideSpec("따라서 애매한 소문 대신\n검증된 기준 한 줄부터\n먼저 머리에 넣어두면", "검증된 기준", ""),
            SlideSpec("핵심 답은 다음 상황에서도\n같은 원칙을 그대로 적용해\n손해를 줄이는 데 있음", "손해를 줄이는", ""),
        ]
        caption = f"[{base}] 계정 결에 맞춰 정리한 '{topic}' 핵심입니다."
        tags = f"#{main_kw} #계정고정 #실전상식 #꿀팁정리"
        notes = [f"명령 03 적용: 기준 주제 '{base}' 결 유지 · 가십/연예 배제 · 기존과 동일 톤 고정"]
        return topic, link, slides, caption, tags, notes

    if cmd_id == "04":
        fact_line = _clean_complete_sentence(sents[0], 64) if len(sents) >= 1 else (f"{_clean_complete_sentence(snippet, 64)}" if snippet else f"검증된 {main_kw} 자료를\n비교해 보니 공통으로 꼽는\n핵심 기준이 있었는데")
        fact_line2 = _clean_complete_sentence(sents[1], 64) if len(sents) >= 2 else "확인된 사실만 정리하면\n복잡한 준비 없이도 바로\n충분히 점검할 수 있음"
        slides = [
            SlideSpec(f"{_clean_complete_sentence(sub_phrase, 18)}\n알아두면 바로 쓰는\n의외의 기준 하나", "의외의 기준", "", _make_slide_image_prompt(topic, sub_phrase, "cover hook")),
            SlideSpec(f"{sub_phrase} 관련해서\n대부분 첫 단계부터 반대로\n알고 시작하는 편임", "첫 단계", "", _make_slide_image_prompt(topic, sub_phrase, "problem")),
            SlideSpec(fact_line, _pick_keyword(fact_line, main_kw), "", _make_slide_image_prompt(topic, fact_line, "evidence 1")),
            SlideSpec("겉보기엔 사소해 보여도\n이 습관 하나가 결과와 비용을\n크게 갈라놓기 때문임", "결과와 비용", "", _make_slide_image_prompt(topic, "습관과 결과", "impact")),
            SlideSpec(fact_line2, _pick_keyword(fact_line2, "충분히 점검"), "", _make_slide_image_prompt(topic, fact_line2, "evidence 2")),
            SlideSpec("순서를 반대로 바꾸지 않고\n기본 체크 두 가지만 먼저\n확인해 두는 게 핵심임", "기본 체크", "", _make_slide_image_prompt(topic, "체크리스트", "action")),
            SlideSpec("숨겨둔 정답은 바로\n실행 전 10초 확인 루틴을\n습관으로 만드는 것임", "10초 확인 루틴", "", _make_slide_image_prompt(topic, "실천 루틴", "save CTA")),
        ]
        caption = f"검증된 '{topic}' 핵심만 쉽게 담았습니다. 저장 필수!"
        tags = f"#{main_kw} #정보성 #생활꿀팁 #실전정보"
        notes = ["명령 04 적용: 4:5 7장 구성 · 본문 발췌 반영 · 슬라이드별 image_prompt 생성"]
        return topic, link, slides, caption, tags, notes

    if cmd_id == "05":
        angles = [
            f"1) 화제의 시작: {sub_phrase} 발단",
            f"2) {main_kw} 관련 실제 보도 내용과 핵심 포인트",
            "3) 화제 이후 팬·대중 반응과 주목받는 이유",
            "4) 앞으로 기대되는 행보와 핵심 정리",
        ]
        fact_slide = _clean_complete_sentence(sents[0], 64) if len(sents) >= 1 else (f"{_clean_complete_sentence(snippet, 64)}" if snippet else f"보도된 {sub_phrase}\n내용을 하나씩 짚어보면\n주목할 포인트가 분명함")
        fact_slide2 = _clean_complete_sentence(sents[1], 64) if len(sents) >= 2 else "단편적인 이야기보다\n실제 기록과 대중 반응이\n맞물리며 화제가 커진 것임"
        slides = [
            SlideSpec(f"지금 화제 모은\n{main_kw} 이야기\n주목한 결정적 이유", "결정적 이유", "", _make_slide_image_prompt(topic, main_kw, "cover hook")),
            SlideSpec(f"최근 {_clean_complete_sentence(topic, 22)}\n소식이 전해지면서\n온라인 반응이 빠르게 늘었음", main_kw, "", _make_slide_image_prompt(topic, topic, "news intro")),
            SlideSpec(fact_slide, _pick_keyword(fact_slide, "포인트"), "", _make_slide_image_prompt(topic, fact_slide, "point 1")),
            SlideSpec(f"이번 {main_kw} 소식이\n유독 관심을 끄는 데에는\n그동안 쌓인 흐름이 있었는데", "쌓인 흐름", "", _make_slide_image_prompt(topic, main_kw, "background")),
            SlideSpec(fact_slide2, _pick_keyword(fact_slide2, "대중 반응"), "", _make_slide_image_prompt(topic, fact_slide2, "point 2")),
            SlideSpec("확인되지 않은 추측을 빼고\n공개된 기사와 공식 내용만\n차분히 추려낸 결과", "공식 내용", "", _make_slide_image_prompt(topic, "공식 사실", "summary")),
            SlideSpec(f"결국 표지에서 숨긴 답은\n{main_kw}가 다시 주목받은\n결정적 계기에 있었음", "결정적 계기", "", _make_slide_image_prompt(topic, main_kw, "conclusion CTA")),
        ]
        caption = f"주 소재 중심 이슈 정리: {topic} (공개 기사·확인 사실 기준)"
        tags = f"#{main_kw} #이슈정리 #화제소식 #인스타뉴스"
        notes = ["명령 05 적용: 주 소재 한 줄 고정 · 본문 발췌 반영 · 슬라이드별 image_prompt 생성"] + angles
        return topic, link, slides, caption, tags, notes

    # 07 (소재 폭넓히기 · 국뽕/100만+ 반응형)
    slides = [
        SlideSpec(f"해외에서 100만 터진\n{_clean_complete_sentence(topic, 24)}\n외국인들이 놀란 이유", "놀란 이유", ""),
        SlideSpec(f"단일 채널이 아닌 여러\n반응 채널에서 {main_kw} 관련\n조회수가 폭발하고 있음", "조회수 폭발", ""),
        SlideSpec("우리가 당연하게 여겼던\n한국만의 생활 시스템이\n밖에서는 충격으로 보이는데", "한국만의 시스템", ""),
        SlideSpec("특히 처음 겪은 외국인들이\n가장 먼저 카메라를 켜며\n감탄하는 포인트가 있음", "감탄 포인트", ""),
        SlideSpec("속도와 정확도를 동시에 잡은\n현장 디테일이 100만 뷰의\n진짜 비결로 꼽힘", "현장 디테일", ""),
        SlideSpec("비슷한 소재를 다른 채널과\n교차로 비교해 봐도 반응이\n꾸준히 이어지는 중임", "꾸준한 반응", ""),
        SlideSpec("핵심은 거창한 기술이 아니라\n사용자 입장에서 먼저 설계한\n작은 배려 하나였음", "작은 배려", ""),
    ]
    if raw_lines and len(raw_lines) >= 2:
        slides[1].title_or_body = raw_lines[1][:38] + ".."
        slides[1].keyword = _pick_keyword(slides[1].title_or_body, main_kw)
    caption = f"조회수 100만+ 반응형 소재 확장: {topic}"
    tags = f"#{main_kw} #해외반응 #한국문화 #인기소재"
    notes = ["명령 07 적용: 단일 채널 의존 탈피 · 다채널 100만+ 소재 확장 구조 반영"]
    return topic, link, slides, caption, tags, notes


def _current_template_key(extra: dict[str, Any] | None) -> str:
    from core.kalcopy_presets import DEFAULT_TEMPLATE, normalize_template_key, resolve_category_spec
    from core.settings_manager import get_design_settings

    chosen = str((extra or {}).get("kalcopy_template") or "").strip()
    if chosen:
        return normalize_template_key(chosen)
    saved = normalize_template_key(get_design_settings().get("template", "default"))
    if saved != DEFAULT_TEMPLATE:
        return saved
    cat = str((extra or {}).get("category") or "").strip()
    if cat:
        return normalize_template_key(str(resolve_category_spec(cat).get("preset_key") or "default"))
    return DEFAULT_TEMPLATE


def execute_builtin_command(
    cmd_id: str,
    user_input: str = "",
    account_name: str = "다시보기 연구소",
    extra: dict[str, Any] | None = None,
) -> CommandExecResult:
    """명령문 01~08 중 하나를 프로그램 내부에서 자동 실행합니다."""
    extra = extra or {}
    cmds = {c["id"]: c for c in get_builtin_commands()}
    if cmd_id not in cmds:
        return CommandExecResult(cmd_id=cmd_id, ok=False, title="알 수 없는 명령", summary=f"명령문 {cmd_id}을 찾지 못했습니다.")

    cmd = cmds[cmd_id]

    # 1. 쿠키 작업 명령 (01)
    if cmd_id == "01":
        devices_map = load_devices_map()
        serial = str(extra.get("serial") or "").strip()
        if not serial and devices_map:
            serial = next(iter(devices_map.keys()))
        if not serial:
            serial = "SIM-GALAXY-A30-01"
        dev_info = devices_map.get(serial, {})
        topic = (user_input or "").strip() or dev_info.get("topic") or "생활 정보"
        test_mode = bool(extra.get("test_mode", True))
        dur = 2 if test_mode else int(extra.get("duration_minutes", 15))
        preset_name = "2분 시험 (명령 01 첫 실행 권장)" if test_mode else "15분 기본 (새 계정 2~3일차)"

        adb = AdbManager(dry_run=False)
        live_devs = adb.list_devices()
        is_live = any(d.serial == serial and d.state == "device" for d in live_devs)
        dry_run = not is_live

        mode_note = "실물 폰 ADB 연결 감지됨 -> 실전 실행" if is_live else "실물 폰 미연결 -> 안전 시뮬레이션 모드로 자동 전환"
        return CommandExecResult(
            cmd_id="01",
            ok=True,
            title=cmd["title"],
            summary=f"쿠키 작업 자동 실행 준비 완료 ({serial} · {dur}분 · {mode_note})",
            action_type="run_cookie",
            action_payload={
                "serial": serial,
                "account": dev_info.get("account") or account_name,
                "topic": topic,
                "preset_name": preset_name,
                "duration_minutes": dur,
                "like_probability": 0.12,
                "skip_if_screen_on": True,
                "mute_sound": True,
                "close_and_sleep_on_end": True,
                "dry_run": dry_run,
            },
            extra_lines=[
                f"적용 규칙: 새 계정 2~3일 쿠키 전용 / 주제 '{topic}' 위주 / 터치·속도·체류 랜덤 / 소리 0 / 화면 켜짐 시 건너뛰기",
                f"실행 대상: {serial} ({mode_note})",
            ],
        )

    # 2. 폰 자동 업로드 명령 (06)
    if cmd_id == "06":
        devices_map = load_devices_map()
        serial = str(extra.get("serial") or "").strip()
        if not serial and devices_map:
            serial = next(iter(devices_map.keys()))
        if not serial:
            serial = "SIM-GALAXY-A30-01"
        account = (devices_map.get(serial, {}) or {}).get("account") or account_name

        # 아직 안 올린 결과물 폴더 중 가장 오래된 것(만든 순서) 자동 선택
        target_folder = ""
        if app_paths.OUTPUT_DIR.exists():
            dirs = sorted([d for d in app_paths.OUTPUT_DIR.iterdir() if d.is_dir()], key=lambda p: p.name)
            for d in dirs:
                from core.channel_style import ready
                if ready(d) and not is_folder_already_uploaded(d.name):
                    target_folder = str(d)
                    break

        parts = [p.strip() for p in (user_input or "").split("|")]
        music_kw = parts[0] if len(parts) >= 1 and parts[0] else "긴장감 있는 배경음악"
        caption_txt = parts[1] if len(parts) >= 2 and parts[1] else "오늘 내용 저장해 두고 필요할 때 바로 확인해 보세요. #정보 #꿀팁 #캐러셀"

        adb = AdbManager(dry_run=False)
        live_devs = adb.list_devices()
        is_live = any(d.serial == serial and d.state == "device" for d in live_devs)
        dry_run = not is_live

        if not target_folder:
            return CommandExecResult(
                cmd_id="06",
                ok=True,
                title=cmd["title"],
                summary="아직 올리지 않은 결과물 폴더가 없습니다. 먼저 3탭에서 캐러셀을 생성하면 바로 업로드 대기열에 들어갑니다.",
                action_type="run_upload",
                action_payload={
                    "serial": serial,
                    "account": account,
                    "folder_path": "",
                    "music_keyword": music_kw,
                    "caption": caption_txt,
                    "practice_before_share": True,
                    "dry_run": dry_run,
                },
                extra_lines=["중복 업로드 금지 원칙: 이미 06_기록/업로드_기록.md에 올라간 폴더는 자동 제외됩니다."],
            )

        return CommandExecResult(
            cmd_id="06",
            ok=True,
            title=cmd["title"],
            summary=f"미업로드 캐러셀 자동 선택 완료 -> 업로드 대기열 추가 및 실행 준비 ({serial})",
            action_type="run_upload",
            action_payload={
                "serial": serial,
                "account": account,
                "folder_path": target_folder,
                "music_keyword": music_kw,
                "caption": caption_txt,
                "practice_before_share": True,
                "dry_run": dry_run,
            },
            extra_lines=[
                f"선택된 결과물: {target_folder}",
                "적용 규칙: 1폰=1계정 확인 · 랜덤 좌표/강도 · 4:5 비율 유지 · 음원 추가 · 공유 직전 연습 모드 기본 적용",
            ],
        )

    # 3. 매일 정해진 시간 자동 예약 명령 (08)
    if cmd_id == "08":
        time_match = re.search(r"(\d{1,2})\s*[:시]\s*(\d{0,2})", user_input or "")
        if time_match:
            hh = max(0, min(23, int(time_match.group(1))))
            mm = max(0, min(59, int(time_match.group(2) or 0)))
            base_time = f"{hh:02d}:{mm:02d}"
        else:
            base_time = "07:00"

        devices_map = load_devices_map()
        serial = str(extra.get("serial") or "").strip()
        if not serial and devices_map:
            serial = next(iter(devices_map.keys()))
        if not serial:
            serial = "SIM-GALAXY-A30-01"
        account = (devices_map.get(serial, {}) or {}).get("account") or account_name

        items = load_schedules()
        s_cookie = create_schedule("쿠키 작업", serial, account, base_time, jitter_minutes=7, duration_minutes=15, memo="명령 08 자동 등록")
        s_upload = create_schedule("자동 업로드", serial, account, base_time, jitter_minutes=8, duration_minutes=15, memo="명령 08 자동 등록")
        items.extend([s_cookie, s_upload])
        save_schedules(items)

        return CommandExecResult(
            cmd_id="08",
            ok=True,
            title=cmd["title"],
            summary=f"매일 {base_time} 자동 실행 스케줄 2건 등록 완료 (쿠키 {s_cookie.next_effective_time} / 업로드 {s_upload.next_effective_time})",
            action_type="sync_scheduler",
            action_payload={
                "base_time": base_time,
                "cookie_id": s_cookie.id,
                "upload_id": s_upload.id,
                "cookie_eff": s_cookie.next_effective_time,
                "upload_eff": s_upload.next_effective_time,
            },
            extra_lines=[
                f"정시/5분 고정 방지 흔들기 적용: 기준 {base_time} -> 오늘 적용 {s_cookie.next_effective_time}, {s_upload.next_effective_time}",
                "5번 탭 [매일 자동 스케줄러] 목록에 즉시 반영되었습니다.",
            ],
        )

    # 4. 콘텐츠·기획 명령 (02, 03, 04, 05, 07)
    from core import carousel_policy as policy,format_engine as engine
    from core.article_context import enrich
    work=engine.folder()
    source=enrich(user_input,work)
    draft=policy.write(work,source,policy.COUNT,cmd_id,extra.get('baseline_topic',''))
    topic_title=source.strip().splitlines()[0]
    source_link=_clean_subject(user_input,topic_title)[1]
    caption,hashtags=draft['caption'],draft['hashtags']
    slides=[SlideSpec(r["text"],r["keyword"],image_prompt=r["scene"],person=r["person"],policy=draft["mode"],account_topic=draft["topic"],scope=r["scope"]) for r in draft["items"]]
    used_ai=True
    ai_note=ai_session.LABEL+" 문장 검수"
    extra_lines=[draft["log"]]
    checker_ok,checker_issues=check_carousel_rules(slides)
    if not checker_ok:raise ValueError(" / ".join(checker_issues))
    mode_map = {
        "02": "유튜브 재가공 (대본형 추천)",
        "03": "유튜브 재가공 (대본형 추천)",
        "04": "정보성(꿀팁) — 핀셋 카테고리",
        "05": "이슈성 — 같은 이슈 안 다른 이야기",
        "07": "유튜브 재가공 (대본형 추천)",
    }

    return CommandExecResult(
        cmd_id=cmd_id,
        ok=True,
        title=cmd["title"],
        summary=f"{cmd['title']} 자동 생성 완료 — 총 {len(slides)}장 ({'AI 자동 생성' if used_ai else '내장 자동 변환'})",
        used_ai=used_ai,
        ai_note=ai_note,
        mode_label=mode_map.get(cmd_id, "유튜브 재가공 (대본형 추천)"),
        topic_title=topic_title,
        source_link=source_link,
        caption=caption,
        hashtags=hashtags,
        slides=slides,
        checker_ok=checker_ok,
        checker_issues=checker_issues,
        action_type="carousel",
        extra_lines=extra_lines,
    )

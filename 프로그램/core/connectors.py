"""AI(GPT · 코덱스 · 클로드 · Gemini/AGY) · 제브서치(볼케이노킷) · 이미지 생성기 통합 커넥터."""
from __future__ import annotations

from core import studio_ai as ai_session
import base64
import copy
import json
import logging
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

import app_paths
from core.process_utils import run_hidden
from core.storage import load_json, save_json

ROLE_TOPIC_OPTIONS: list[tuple[str, str]] = [
    ("auto", "공개 RSS + 선택한 제작 AI"),
    ("rss_builtin", "공개 뉴스 RSS + 내장 엔진"),
    ("openai", "GPT (OpenAI)"),
    ("claude", "클로드 (Claude)"),
    ("gemini", "Gemini / AGY"),
]

ROLE_WRITER_OPTIONS: list[tuple[str, str]] = [
    ("auto", "자동 (구독 AI 우선 → 내장 엔진)"),
    ("claude_cli", "클로드 (Claude 구독 로그인)"),
    ("codex_cli", "GPT / 코덱스 (ChatGPT 구독 로그인)"),
    ("claude", "클로드 (API 키)"),
    ("openai", "GPT (OpenAI API 키)"),
    ("gemini", "Gemini / AGY (API 키)"),
    ("builtin", "내장 자동 변환 엔진 (무료)"),
]

ROLE_IMAGE_OPTIONS: list[tuple[str, str]] = [
    ("builtin", "실제 관련 사진 자동 수집 (무료 · 키 불필요)"),
    ("openai", "GPT 이미지 (OpenAI API 키)"),
    ("gemini", "Gemini 이미지 (API 키)"),
    ("local_server", "로컬 이미지 서버 (ComfyUI·WebUI)"),
]

IMAGE_STYLE_OPTIONS: list[tuple[str, str]] = [
    ("photo", "실사 사진 (뉴스·인물·현장)"),
    ("illustration", "감성 일러스트 (그림체)"),
    ("webtoon", "웹툰 · 만화체"),
    ("art3d", "3D · 시네마틱 아트"),
    ("typo_card", "깔끔한 카드 디자인 (글자 중심)"),
]

IMAGE_STYLE_PROMPTS: dict[str, str] = {
    "photo": "photorealistic, crisp editorial photograph, natural lighting, 4:5 vertical, no text",
    "illustration": "warm Korean editorial illustration, soft watercolor and digital painting style, cozy storytelling, 4:5 vertical, no text",
    "webtoon": "clean Korean webtoon manhwa style, bold clean lineart, vibrant cel shading, 4:5 vertical, no text",
    "art3d": "3D Pixar-like stylized render, cinematic lighting, rich depth, 4:5 vertical, no text",
    "typo_card": "",
}


def normalize_image_style(value: str) -> str:
    """키·표시명·짧은 별칭을 표준 이미지 스타일 키로 정규화합니다."""
    s = (value or "").strip()
    if not s:
        return "photo"
    low = s.lower()
    for key, label in IMAGE_STYLE_OPTIONS:
        if low == key or s == label:
            return key
    if "글자" in s or "카드" in s or "typo" in low:
        return "typo_card"
    if "웹툰" in s or "만화" in s or "webtoon" in low or "comic" in low:
        return "webtoon"
    if "3d" in low or "시네마" in s or "아트" in s:
        return "art3d"
    if "일러스트" in s or "그림" in s or "수채화" in s or "illust" in low:
        return "illustration"
    return "photo"


def image_style_label(value: str) -> str:
    """스타일 키에 해당하는 사용자 표시용 한국어 이름을 반환합니다."""
    key = normalize_image_style(value)
    for k, label in IMAGE_STYLE_OPTIONS:
        if k == key:
            return label
    return IMAGE_STYLE_OPTIONS[0][1]


def build_styled_image_prompt(
    subject_text: str,
    image_style: str = "photo",
    custom_style_prompt: str = "",
) -> str:
    """선택된 이미지 스타일과 직접 화풍 문구를 결합한 AI 이미지 프롬프트를 생성합니다."""
    key = normalize_image_style(image_style)
    base_style = IMAGE_STYLE_PROMPTS.get(key, IMAGE_STYLE_PROMPTS["photo"])
    custom = (custom_style_prompt or "").strip()
    parts = [p for p in (base_style, custom) if p]
    style_clause = ", ".join(parts) if parts else IMAGE_STYLE_PROMPTS["photo"]
    raw_subj = re.sub(r"https?://\S+", " ", (subject_text or "").strip())
    raw_subj = re.sub(r"\s+", " ", raw_subj).strip()
    en_hint = ""
    try:
        from core.media_fetcher import extract_visual_keywords

        vk = extract_visual_keywords(raw_subj)
        en_list = list(vk.get("en_queries") or [])  # type: ignore[arg-type]
        if en_list:
            en_hint = ", ".join(en_list[:2])
    except Exception:
        en_hint = ""
    subj = (raw_subj or "modern lifestyle scene")[:180]
    if en_hint:
        return f"{style_clause}, no watermark, no text, visual scene: {en_hint} ({subj})"
    return f"{style_clause}, no watermark, no text, subject: {subj}"

OPENAI_TEXT_MODELS = ["최신 자동 (CLI 기본)", "gpt-6.2-sol", "gpt-6.2", "gpt-5", "gpt-4.1", "gpt-image-1"]
OPENAI_IMAGE_MODELS = ["gpt-image-1", "dall-e-3"]
CODEX_MODELS = ["최신 자동 (CLI 기본)"]

def codex_cli_model(value):
    """Let each signed-in CLI select its own default, including legacy forced settings."""
    model=str(value or "").strip()
    if model in ("gpt-6.2","gpt-6.2-sol") or not model.startswith("gpt-") or model.startswith("gpt-image"):
        return ""
    return model
CLAUDE_MODELS = [
    "최신 자동 (CLI 기본)",
    "claude-fable-5-2",
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "opus",
    "sonnet",
    "claude-opus-4-6",
    "claude-sonnet-4-6",
]
GEMINI_TEXT_MODELS = ["gemini-2.5-pro", "gemini-2.5-flash"]
GEMINI_IMAGE_MODELS = ["imagen-3.0-generate-002", "gemini-2.5-flash-image-preview"]

DEFAULT_CLAUDE_MODEL = "최신 자동 (CLI 기본)"
_LEGACY_CLAUDE_MODELS = {
    "",
    "claude-cli",
    "claude-3-5-haiku-latest",
    "claude-3-5-haiku-20241022",
    "claude-3-5-sonnet-latest",
    "claude-3-5-sonnet-20241022",
    "claude-3-5-sonnet-20240620",
    "claude-3-haiku-20240307",
    "claude-sonnet-4-20250514",
}


def _is_legacy_low_claude_model(model: str) -> bool:
    """구버전·저성능 클로드 모델(haiku / 3.5 / 구 4.0 스냅샷) 여부를 판별합니다."""
    m = (model or "").strip().lower()
    return m in _LEGACY_CLAUDE_MODELS or "haiku" in m or m.startswith("claude-3-5-")


def _migrate_legacy_model_fields(cfg: dict[str, Any]) -> bool:
    """구버전 낮은 클로드·GPT 기본 모델이 저장돼 있으면 최신 고성능 모델로 자동 상향합니다."""
    changed = False
    cld = cfg.get("claude")
    if isinstance(cld, dict) and _is_legacy_low_claude_model(str(cld.get("model") or "")):
        cld["model"] = DEFAULT_CLAUDE_MODEL
        changed = True
    if isinstance(cld, dict) and not str(cld.get("api_key") or "").strip() and not cld.get("prefer_cli"):
        cld["prefer_cli"] = True
        changed = True
    oai = cfg.get("openai")
    if isinstance(oai, dict) and (oai.get("text_model") or "").strip() in ("", "gpt-4o-mini"):
        oai["text_model"] = "gpt-4.1"
        changed = True
    return changed


def mask_secret(secret: str) -> str:
    """API 키·토큰을 화면 및 로그 표시용으로 마스킹합니다."""
    s = (secret or "").strip()
    if not s:
        return "미설정"
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}****{s[-4:]}"


def default_connectors_config() -> dict[str, Any]:
    """통합 커넥터 기본 설정 사전을 반환합니다."""
    return {
        "roles": {
            "topic_engine": "auto",
            "writer_engine": "auto",
            "image_engine": "builtin",
        },
        "openai": {
            "enabled": True,
            "api_key": "",
            "text_model": "gpt-4.1",
            "image_model": "gpt-image-1",
        },
        "codex": {
            "enabled": True,
            "cli_path": "",
            "model": "최신 자동 (CLI 기본)",
        },
        "claude": {
            "enabled": True,
            "api_key": "",
            "model": DEFAULT_CLAUDE_MODEL,
            "cli_path": "",
            "prefer_cli": True,
        },
        "gemini": {
            "enabled": True,
            "api_key": "",
            "text_model": "gemini-2.5-pro",
            "image_model": "imagen-3.0-generate-002",
            "agy_endpoint": "",
        },
        "jev_search": {
            "enabled": False,
            "priority": False,
            "base_url": "http://127.0.0.1:8777",
        },
        "image_gen": {
            "provider": "builtin",
            "local_url": "http://127.0.0.1:8188",
            "auto_generate_bg": False,
            "image_style": "photo",
            "custom_style_prompt": "",
        },
        "stock_images": {
            "pexels_key": "",
            "unsplash_key": "",
            "pixabay_key": "",
        },
    }


def _deep_merge_dict(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in incoming.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge_dict(out[k], v)
        elif k in out:
            out[k] = v
    return out


def _normalize_connectors_config(raw: dict[str, Any]) -> dict[str, Any]:
    merged = _deep_merge_dict(default_connectors_config(), raw if isinstance(raw, dict) else {})

    valid_topic = {k for k, _ in ROLE_TOPIC_OPTIONS}
    valid_writer = {k for k, _ in ROLE_WRITER_OPTIONS}
    valid_image = {k for k, _ in ROLE_IMAGE_OPTIONS}

    roles = merged["roles"]
    if roles.get("topic_engine") not in valid_topic:
        roles["topic_engine"] = "auto"
    if roles.get("writer_engine") not in valid_writer:
        roles["writer_engine"] = "auto"
    if roles.get("image_engine") not in valid_image:
        roles["image_engine"] = "builtin"

    # image_gen.provider 와 roles.image_engine 동기화
    merged["image_gen"]["provider"] = roles["image_engine"]
    merged["image_gen"]["image_style"] = normalize_image_style(merged["image_gen"].get("image_style", "photo"))

    for sec_key in ("openai", "codex", "claude", "gemini", "jev_search", "image_gen", "stock_images"):
        sec = merged[sec_key]
        for k, v in list(sec.items()):
            if isinstance(v, str):
                sec[k] = v.strip()

    merged["jev_search"].update(enabled=False,priority=False)
    if not merged["jev_search"]["base_url"]:
        merged["jev_search"]["base_url"] = "http://127.0.0.1:8777"
    merged["jev_search"]["base_url"] = merged["jev_search"]["base_url"].rstrip("/")

    if not merged["image_gen"]["local_url"]:
        merged["image_gen"]["local_url"] = "http://127.0.0.1:8188"
    merged["image_gen"]["local_url"] = merged["image_gen"]["local_url"].rstrip("/")

    for b_sec, b_key in (
        ("openai", "enabled"),
        ("codex", "enabled"),
        ("claude", "enabled"),
        ("claude", "prefer_cli"),
        ("gemini", "enabled"),
        ("jev_search", "enabled"),
        ("jev_search", "priority"),
        ("image_gen", "auto_generate_bg"),
    ):
        merged[b_sec][b_key] = bool(merged[b_sec].get(b_key, False))

    merged["codex"]["model"]=codex_cli_model(merged["codex"].get("model")) or CODEX_MODELS[0]
    return merged


def _peer_connectors_path() -> Optional[Path]:
    """개발 폴더(프로그램/config) ↔ 단독 설치판(%LOCALAPPDATA%/InstaAutoStudio/config)의 상대 설정 경로를 반환합니다."""
    try:
        cur = app_paths.CONNECTORS_JSON.resolve()
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        appdata_cfg = (local_app / "InstaAutoStudio" / "config" / "connectors.json").resolve()
        dev_cfg = (Path(__file__).resolve().parent.parent / "config" / "connectors.json").resolve()
        if cur == appdata_cfg:
            return dev_cfg
        if cur == dev_cfg:
            return appdata_cfg
    except Exception as exc:
        logging.debug("상대 설정 경로 확인 건너뜀: %s", exc)
    return None


def _merge_missing_keys_from_peer(cfg: dict[str, Any], peer_raw: dict[str, Any]) -> bool:
    """상대 경로(개발 폴더 ↔ 단독 설치판)에 저장된 API 키가 현재 설정에 비어 있으면 보완합니다."""
    changed = False
    if not isinstance(peer_raw, dict):
        return False
    for sec, key_name in (("openai", "api_key"), ("claude", "api_key"), ("gemini", "api_key")):
        cur_val = _real_key(cfg.get(sec, {}).get(key_name))
        peer_val = _real_key((peer_raw.get(sec) or {}).get(key_name))
        if not cur_val and peer_val:
            cfg[sec][key_name] = peer_val
            changed = True
    return changed


def auto_promote_roles(cfg: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """연결된 GPT·클로드·Gemini 키 또는 CLI가 있으면 내장 기본값을 자동으로 연결 AI로 승격합니다."""
    notes: list[str] = []
    roles = cfg.setdefault("roles", {})
    oai_key = _effective_api_key("openai", cfg.get("openai", {}).get("api_key", ""))
    cld_key = _effective_api_key("claude", cfg.get("claude", {}).get("api_key", ""))
    gem_key = _effective_api_key("gemini", cfg.get("gemini", {}).get("api_key", ""))
    oai_on = bool(cfg.get("openai", {}).get("enabled", True)) and bool(oai_key)
    cld_on = bool(cfg.get("claude", {}).get("enabled", True)) and bool(cld_key)
    gem_on = bool(cfg.get("gemini", {}).get("enabled", True)) and bool(gem_key)
    cli_on = bool(
        (cfg.get("claude", {}).get("enabled", True) and find_cli_executable("claude", cfg.get("claude", {}).get("cli_path", "")))
        or (cfg.get("codex", {}).get("enabled", True) and find_cli_executable("codex", cfg.get("codex", {}).get("cli_path", "")))
    )

    if roles.get("writer_engine") == "builtin" and (oai_on or cld_on or gem_on or cli_on):
        roles["writer_engine"] = "auto"
        notes.append("글/명령문 담당을 '자동 (구독 AI 우선)'으로 전환")

    if roles.get("image_engine") == "builtin" and (oai_on or gem_on):
        target_img = "openai" if oai_on else "gemini"
        roles["image_engine"] = target_img
        cfg.setdefault("image_gen", {})["provider"] = target_img
        cfg["image_gen"]["auto_generate_bg"] = True
        label = "GPT 이미지" if target_img == "openai" else "Gemini 이미지"
        notes.append(f"이미지 생성 담당을 '{label}'로 자동 활성화")

    return cfg, notes


def has_connected_image_ai(cfg: Optional[dict[str, Any]] = None) -> tuple[bool, str, str]:
    """이미지 생성 AI가 연결되어 있는지 (연결여부, 엔진키, 설명)을 반환합니다."""
    c = cfg or load_connectors_config()
    eng = str(c.get("roles", {}).get("image_engine") or "builtin")
    if eng == "openai" and _effective_api_key("openai", c["openai"]["api_key"]) and c["openai"].get("enabled", True):
        return True, "openai", f"GPT 이미지 ({c['openai']['image_model']})"
    if eng == "gemini" and _effective_api_key("gemini", c["gemini"]["api_key"]) and c["gemini"].get("enabled", True):
        return True, "gemini", f"Gemini 이미지 ({c['gemini']['image_model']})"
    if eng == "local_server":
        return True, "local_server", f"로컬 이미지 서버 ({c['image_gen']['local_url']})"
    if eng == "builtin":
        if _effective_api_key("openai", c["openai"]["api_key"]) and c["openai"].get("enabled", True):
            return True, "openai", f"GPT 이미지 ({c['openai']['image_model']})"
        if _effective_api_key("gemini", c["gemini"]["api_key"]) and c["gemini"].get("enabled", True):
            return True, "gemini", f"Gemini 이미지 ({c['gemini']['image_model']})"
    return False, "builtin", "실제 관련 사진 자동 수집 (무료 · 키 불필요)"


def load_connectors_config() -> dict[str, Any]:
    """connectors.json을 읽고 누락 값은 기본값으로 보완합니다. ai_settings.json의 기존 키도 반영합니다."""
    raw = load_json(app_paths.CONNECTORS_JSON, {})
    cfg = _normalize_connectors_config(raw if isinstance(raw, dict) else {})

    peer = _peer_connectors_path()
    if peer and peer.exists():
        peer_raw = load_json(peer, {})
        if isinstance(peer_raw, dict):
            _merge_missing_keys_from_peer(cfg, peer_raw)

    # 기존 ai_settings.json 에 저장된 키가 있고 커넥터 해당 슬롯이 비어 있으면 자동 연동
    ai_raw = load_json(app_paths.AI_SETTINGS_JSON, {})
    if isinstance(ai_raw, dict):
        ai_key = str(ai_raw.get("api_key") or "").strip()
        ai_prov = str(ai_raw.get("provider") or "auto").strip().lower()
        ai_model = str(ai_raw.get("model") or "").strip()
        if _is_legacy_low_claude_model(ai_model) and ai_model:
            ai_raw["model"] = DEFAULT_CLAUDE_MODEL
            ai_model = DEFAULT_CLAUDE_MODEL
            save_json(app_paths.AI_SETTINGS_JSON, ai_raw)
        if ai_key:
            inferred = _infer_provider_from_key(ai_prov, ai_key)
            if inferred == "openai" and not cfg["openai"]["api_key"]:
                cfg["openai"]["api_key"] = ai_key
                if ai_model:
                    cfg["openai"]["text_model"] = ai_model
            elif inferred == "anthropic" and not cfg["claude"]["api_key"]:
                cfg["claude"]["api_key"] = ai_key
                if ai_model:
                    cfg["claude"]["model"] = ai_model
            elif inferred == "gemini" and not cfg["gemini"]["api_key"]:
                cfg["gemini"]["api_key"] = ai_key
                if ai_model:
                    cfg["gemini"]["text_model"] = ai_model

    if isinstance(raw, dict) and raw and _migrate_legacy_model_fields(cfg):
        save_json(app_paths.CONNECTORS_JSON, cfg)

    return cfg


def save_connectors_config(
    data: dict[str, Any],
    sync_ai_settings: bool = True,
    auto_promote: bool = False,
) -> dict[str, Any]:
    """커넥터 설정을 저장하고 필요 시 ai_settings.json 및 상대 설정 경로와 동기화합니다."""
    cfg = _normalize_connectors_config(data)
    if auto_promote:
        cfg, _ = auto_promote_roles(cfg)
    save_json(app_paths.CONNECTORS_JSON, cfg)

    peer = _peer_connectors_path()
    if peer and peer.parent.exists():
        try:
            peer_raw = load_json(peer, {})
            if isinstance(peer_raw, dict) and peer_raw:
                peer_cfg = _normalize_connectors_config(peer_raw)
                changed = False
                for sec, key_name in (("openai", "api_key"), ("claude", "api_key"), ("gemini", "api_key")):
                    val = str(cfg[sec].get(key_name) or "").strip()
                    if val and peer_cfg[sec].get(key_name) != val:
                        peer_cfg[sec][key_name] = val
                        changed = True
                if changed:
                    save_json(peer, peer_cfg)
        except Exception as exc:
            logging.debug("상대 설정 경로 동기화 건너뜀: %s", exc)

    if sync_ai_settings:
        writer = cfg["roles"]["writer_engine"]
        provider = "auto"
        api_key = ""
        model = ""
        if writer == "openai" and cfg["openai"]["api_key"]:
            provider, api_key, model = "openai", cfg["openai"]["api_key"], cfg["openai"]["text_model"]
        elif writer == "claude" and cfg["claude"]["api_key"]:
            provider, api_key, model = "anthropic", cfg["claude"]["api_key"], cfg["claude"]["model"]
        elif writer == "gemini" and cfg["gemini"]["api_key"]:
            provider, api_key, model = "gemini", cfg["gemini"]["api_key"], cfg["gemini"]["text_model"]
        else:
            for p_key, p_name, m_key in (
                ("gemini", "gemini", "text_model"),
                ("openai", "openai", "text_model"),
                ("claude", "anthropic", "model"),
            ):
                k_val = cfg[p_key]["api_key"]
                if cfg[p_key].get("enabled", True) and k_val:
                    provider = p_name
                    api_key = k_val
                    model = cfg[p_key][m_key]
                    break
        if api_key:
            save_json(
                app_paths.AI_SETTINGS_JSON,
                {"provider": provider, "api_key": api_key, "model": model},
            )

    return cfg


def reset_connectors_config() -> dict[str, Any]:
    """커넥터 설정을 기본값으로 초기화합니다."""
    defaults = default_connectors_config()
    save_json(app_paths.CONNECTORS_JSON, defaults)
    return defaults


def _infer_provider_from_key(provider: str, api_key: str) -> str:
    prov = (provider or "auto").strip().lower()
    if prov in ("gemini", "openai", "anthropic"):
        return prov
    key = (api_key or "").strip()
    if key.startswith("AIza"):
        return "gemini"
    if key.startswith("sk-ant-"):
        return "anthropic"
    if key.startswith("sk-"):
        return "openai"
    return "gemini"


_PLACEHOLDER_KEYS = {"여기에_입력", "여기에입력", "your_api_key", "api_key"}


def _real_key(value: Any) -> str:
    """설정 예시 값('여기에_입력')이나 한글이 섞인 값은 키가 아니므로 빈 값으로 본다."""
    key = str(value or "").strip()
    if not key or key in _PLACEHOLDER_KEYS or not key.isascii():
        return ""
    return key


def _effective_api_key(provider: str, configured_key: str) -> str:
    key = _real_key(configured_key)
    if key:
        return key
    env_map = {
        "openai": ("OPENAI_API_KEY",),
        "claude": ("ANTHROPIC_API_KEY",),
        "anthropic": ("ANTHROPIC_API_KEY",),
        "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    }
    for env_name in env_map.get(provider, ()):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val
    return ""


# --- CLI 안전 탐지 및 점검 (agy -p · ~/.claude/state 접근 절대 금지) ---

def find_cli_executable(cli_name: str, custom_path: str = "") -> Optional[Path]:
    """codex 또는 claude CLI 실행 파일 경로를 안전하게 탐색합니다."""
    if custom_path.strip():
        p = Path(custom_path.strip())
        if p.is_file():
            return p

    key = cli_name.strip().lower()
    for name in (key, f"{key}.cmd", f"{key}.exe"):
        found = shutil.which(name)
        if found:
            p = Path(found)
            if p.is_file():
                return p

    appdata = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    localapp = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    candidates = [
        appdata / "npm" / f"{key}.cmd",
        appdata / "npm" / f"{key}.exe",
        localapp / "Programs" / key / f"{key}.exe",
        Path.home() / ".local" / "bin" / f"{key}.exe",
        Path.home() / ".local" / "bin" / key,
        Path("/opt/homebrew/bin") / key,
        Path("/usr/local/bin") / key,
        Path.home() / ".npm-global" / "bin" / key,
        Path.home() / ".claude" / "local" / key,
    ]
    for cand in candidates:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def test_cli_tool(cli_name: str, custom_path: str = "") -> tuple[bool, str, str]:
    """codex/claude CLI 설치 및 로그인 상태를 무창(CREATE_NO_WINDOW)으로 확인합니다."""
    exe = find_cli_executable(cli_name, custom_path=custom_path)
    if not exe:
        return False, "", f"미설치 ({cli_name} CLI를 찾을 수 없습니다 — 필요 시 [찾아보기]로 지정)"
    try:
        proc = run_hidden([str(exe), "--version"], stdin=subprocess.DEVNULL, timeout=8)
        out = (proc.stdout or proc.stderr or "").strip()
        first = out.splitlines()[0].strip() if out else ""
        if proc.returncode != 0 or not first:
            return False, str(exe), f"실행 오류 (코드 {proc.returncode})"
        if cli_name.strip().lower() == "codex":
            try:
                lp = run_hidden([str(exe), "login", "status"], stdin=subprocess.DEVNULL, timeout=8)
                lout = ((lp.stdout or "") + "\n" + (lp.stderr or "")).strip()
                if lp.returncode == 0 and "logged in" in lout.lower():
                    return True, str(exe), f"연결됨 (ChatGPT 구독 로그인 · {first[:40]})"
                return False, str(exe), f"설치됨 · 브라우저 로그인 필요 (터미널에서 codex login 실행 · {first[:36]})"
            except Exception:
                return False, str(exe), "설치 확인 · 로그인 상태 확인 실패"
        if cli_name=="claude":
            status=run_hidden([str(exe),"auth","status","--json"],stdin=subprocess.DEVNULL,timeout=8)
            try: logged=json.loads(status.stdout or "{}").get("loggedIn") is True
            except ValueError: logged=False
            if status.returncode or not logged:
                return False,str(exe),"설치됨 · Claude 구독 로그인 확인 필요"
        return True, str(exe), f"연결됨 ({first[:60]})"
    except subprocess.TimeoutExpired:
        return False, str(exe), "응답 시간 초과 (8초)"
    except Exception as exc:
        return False, str(exe), f"확인 실패: {exc}"


# --- HTTP / API 연결 테스트 ---

def _http_get_json(url: str, headers: dict[str, str], timeout: int = 10) -> tuple[bool, int, Any, str]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return True, resp.status, json.loads(raw), ""
            except Exception:
                return True, resp.status, raw, ""
    except urllib.error.HTTPError as exc:
        return False, exc.code, None, f"HTTP {exc.code}"
    except Exception as exc:
        return False, 0, None, str(exc)


def test_openai_connection(api_key: str, model: str = "gpt-5", timeout: int = 10) -> tuple[bool, str]:
    key = _effective_api_key("openai", api_key)
    if not key:
        return False, "OpenAI API 키가 없습니다."
    use_model = (model or "").strip()
    if not use_model or use_model.startswith("최신 자동") or use_model.startswith("자동"):
        use_model = "gpt-5"
    safe_model = urllib.parse.quote(use_model, safe="-_.")
    ok, code, data, err = _http_get_json(
        f"https://api.openai.com/v1/models/{safe_model}",
        headers={"Authorization": f"Bearer {key}"},
        timeout=timeout,
    )
    if ok:
        mid = data.get("id") if isinstance(data, dict) else use_model
        return True, f"연결됨 (GPT · {mid} · 키 {mask_secret(key)})"
    if code in (401, 403):
        return False, f"인증 실패 (HTTP {code}): OpenAI API 키를 확인해 주세요."
    if code == 404:
        return False, f"모델을 찾을 수 없습니다 (HTTP 404): {use_model}"
    return False, f"연결 실패: {err}"


def test_claude_connection(
    api_key: str,
    model: str = DEFAULT_CLAUDE_MODEL,
    cli_path: str = "",
    timeout: int = 10,
) -> tuple[bool, str, str]:
    """Claude API 및 Claude CLI 상태를 함께 확인합니다. 반환: (ok, resolved_cli, msg)"""
    key = _effective_api_key("claude", api_key)
    cli_ok, resolved_cli, cli_msg = test_cli_tool("claude", custom_path=cli_path)
    use_model = (model or DEFAULT_CLAUDE_MODEL).strip()

    if key:
        ok, code, _data, err = _http_get_json(
            "https://api.anthropic.com/v1/models",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            timeout=timeout,
        )
        if ok:
            extra = f" · CLI {cli_msg}" if cli_ok else ""
            return True, resolved_cli, f"연결됨 (Claude API · {use_model} · 키 {mask_secret(key)}{extra})"
        if code in (401, 403):
            return False, resolved_cli, f"API 인증 실패 (HTTP {code}) · {cli_msg}"
        return False, resolved_cli, f"API 연결 실패 ({err}) · {cli_msg}"

    if cli_ok:
        return True, resolved_cli, f"클로드 CLI {cli_msg} · 선택 모델 {use_model} (구독 로그인 · API 키 불필요)"
    return False, resolved_cli, "Claude CLI 미연결 — [브라우저 로그인 안내]를 확인해 주세요"


def test_gemini_agy_connection(
    api_key: str,
    text_model: str = "gemini-2.5-pro",
    agy_endpoint: str = "",
    timeout: int = 10,
) -> tuple[bool, str]:
    """Gemini API 및 선택적 AGY 호환 로컬 엔드포인트를 안전하게 점검합니다(agy -p 역호출 금지)."""
    key = _effective_api_key("gemini", api_key)
    ep = (agy_endpoint or "").strip().rstrip("/")

    ep_msg = ""
    ep_ok = False
    if ep:
        for suffix in ("/health", ""):
            ok, _code, _data, _err = _http_get_json(f"{ep}{suffix}", headers={}, timeout=3)
            if ok:
                ep_ok = True
                ep_msg = f"AGY 호환 엔드포인트 연결됨 ({ep})"
                break
        if not ep_ok:
            ep_msg = f"AGY 엔드포인트 응답 없음 ({ep})"

    if key:
        use_model = (text_model or "gemini-2.5-pro").strip()
        safe_model = urllib.parse.quote(use_model, safe="-_.")
        ok, code, data, err = _http_get_json(
            f"https://generativelanguage.googleapis.com/v1beta/models/{safe_model}",
            headers={"x-goog-api-key": key},
            timeout=timeout,
        )
        if ok:
            dname = data.get("displayName") if isinstance(data, dict) else use_model
            tail = f" · {ep_msg}" if ep_msg else ""
            return True, f"연결됨 (Gemini · {dname} · 키 {mask_secret(key)}{tail})"
        if code in (401, 403):
            return False, f"Gemini 인증 실패 (HTTP {code})" + (f" · {ep_msg}" if ep_msg else "")
        return False, f"Gemini 연결 실패 ({err})" + (f" · {ep_msg}" if ep_msg else "")

    if ep_ok:
        return True, ep_msg
    if ep_msg:
        return False, ep_msg
    return False, "Gemini API 키 또는 호환 엔드포인트가 설정되지 않았습니다."


def test_jev_search_connection(base_url: str = "http://127.0.0.1:8777", timeout: int = 3) -> tuple[bool, str]:
    return False, "사용하지 않는 연결입니다."

def test_image_generator_connection(
    provider: str,
    cfg: Optional[dict[str, Any]] = None,
    timeout: int = 8,
) -> tuple[bool, str]:
    """선택된 이미지 생성기 연결 상태를 확인합니다."""
    c = cfg or load_connectors_config()
    prov = (provider or c["roles"]["image_engine"]).strip()
    if prov == "builtin":
        return True, "준비됨 (내장 4:5 다크 카드 디자인 — 무료/오프라인 항상 동작)"
    if prov == "openai":
        ok, msg = test_openai_connection(c["openai"]["api_key"], c["openai"]["text_model"], timeout=timeout)
        return ok, (f"이미지 준비됨 ({c['openai']['image_model']}) · {msg}" if ok else msg)
    if prov == "gemini":
        ok, msg = test_gemini_agy_connection(
            c["gemini"]["api_key"],
            c["gemini"]["text_model"],
            c["gemini"]["agy_endpoint"],
            timeout=timeout,
        )
        return ok, (f"이미지 준비됨 ({c['gemini']['image_model']}) · {msg}" if ok else msg)
    if prov == "local_server":
        local_url = c["image_gen"]["local_url"].rstrip("/")
        for suffix in ("/system_stats", "/sdapi/v1/sd-models", "/health", "/"):
            ok, code, _data, _err = _http_get_json(f"{local_url}{suffix}", headers={}, timeout=3)
            if ok or code == 200:
                return True, f"로컬 이미지 서버 연결됨 ({local_url})"
        return False, f"로컬 이미지 서버 응답 없음 ({local_url}) — 생성 시 내장 디자인으로 자동 전환"
    return False, f"알 수 없는 이미지 엔진: {prov}"


# --- 실제 기능 연동 1: 제브서치(볼케이노킷) 소재 수집 ---

def fetch_volcanokit_topics(
    keywords: list[str] | None = None,
    timeout: int = 3,
) -> tuple[bool, list[dict[str, str]], str]:
    return False, [], "공개 RSS로 자동 전환"

def resolve_role_ai(role="writer"):
    name = ai_session.ACTIVE
    cfg = load_connectors_config()[name]
    exe = find_cli_executable(name, cfg.get("cli_path",""))
    if not exe:
        return "", "", "", ai_session.LABEL+" CLI 경로 확인 필요"
    return name+"_cli", str(exe), cfg.get("model",""), ai_session.LABEL+" 단독"

def resolve_role_ai_candidates(role="writer"):
    current=resolve_role_ai(role)
    return [current] if current[0] else []

def map_claude_cli_model(model: str) -> str:
    """선택한 클로드 모델명을 Claude CLI --model 인자로 매핑합니다(최신 자동이면 빈 문자열 반환해 CLI 기본값 사용)."""
    m = (model or "").strip()
    if not m or m == "claude-cli" or m.startswith("최신 자동") or m.startswith("자동"):
        return ""
    return m


_CLI_RATE_LIMIT_UNTIL: dict[str, float] = {}


def _kill_process_tree(pid: int) -> None:
    """Windows에서 타임아웃된 CLI와 자식 프로세스(MCP/Node 등)가 파이프를 붙잡지 않도록 트리 전체를 종료합니다."""
    if not pid:
        return
    try:
        if os.name == "nt":
            run_hidden(["taskkill", "/F", "/T", "/PID", str(pid)], timeout=5)
    except Exception as exc:
        logging.debug("프로세스 트리 종료 건너뜀(%s): %s", pid, exc)


def call_cli_json(
    cli_kind: str,
    exe_path: str,
    prompt: str,
    timeout: int = 65,
    model: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """codex 또는 claude CLI를 무창으로 호출해 JSON 응답을 파싱합니다."""
    import time
    from core.command_engine import _extract_json_block
    from core.process_utils import no_window_flags

    if cli_kind != ai_session.ACTIVE+"_cli":
        return None,"선택하지 않은 AI입니다."
    if time.time() < _CLI_RATE_LIMIT_UNTIL.get(cli_kind, 0.0):
        return None, "구독 사용 한도에 잠시 도달했습니다 (잠시 후 다시 시도 또는 다른 AI 선택)"

    if cli_kind == "claude_cli":
        cli_model = map_claude_cli_model(model)
        cmd = [exe_path, "-p"]
        if cli_model:
            cmd.extend(["--model", cli_model])
        # 단발 JSON 생성 시 무거운 MCP·내장도구·세션 저장 로딩을 건너뛰어 70초+ 지연/행 방지
        cmd.extend([
            "--output-format", "text",
            "--effort", "low",
            "--strict-mcp-config",
            "--tools", "",
            "--no-session-persistence",
        ])
    elif cli_kind == "codex_cli":
        cmd = [exe_path, "exec", "--skip-git-repo-check"]
        clean_m=codex_cli_model(model)
        if clean_m:
            cmd.extend(["-m", clean_m])
        cmd.append("-")
    else:
        return None, f"지원하지 않는 CLI: {cli_kind}"

    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=no_window_flags(),
        )
        stdout_txt, stderr_txt = proc.communicate(input=prompt, timeout=timeout)
        combined = ((stdout_txt or "") + "\n" + (stderr_txt or "")).strip()
        if proc.returncode != 0:
            low = combined.lower()
            if any(k in low for k in ("rate limit", "rate_limit", "usage limit", "quota exceeded", "too many requests", "429")):
                _CLI_RATE_LIMIT_UNTIL[cli_kind] = time.time() + 60
                return None, "구독 사용 한도에 잠시 도달했습니다 (잠시 후 다시 시도 또는 다른 AI 선택)"
            if "login" in low or "auth" in low or "unauthorized" in low:
                return None, "브라우저 구독 로그인이 필요합니다 ([연결 · 설정]에서 로그인 안내 확인)"
            return None, f"CLI 실행 오류 (코드 {proc.returncode})"
        parsed = _extract_json_block(stdout_txt or "")
        return (parsed, "") if parsed else (None, "CLI 응답에서 JSON을 찾지 못했습니다.")
    except subprocess.TimeoutExpired:
        if proc is not None:
            _kill_process_tree(proc.pid)
            try:
                proc.kill()
            except Exception as kill_exc:
                logging.debug("타임아웃 프로세스 종료 건너뜀: %s", kill_exc)
        _CLI_RATE_LIMIT_UNTIL[cli_kind] = time.time() + 10
        return None, f"CLI 응답 시간 초과 ({timeout}초)"
    except Exception as exc:
        if proc is not None and proc.poll() is None:
            _kill_process_tree(proc.pid)
        return None, f"CLI 호출 실패: {exc}"


# --- 실제 기능 연동 3: AI 배경/삽화 이미지 생성 ---

def _extract_http_error_reason(exc: urllib.error.HTTPError) -> str:
    """HTTPError 본문에서 API 오류 사유를 안전하게 추출합니다(키 노출 없음)."""
    code = exc.code
    detail = ""
    try:
        raw_txt = exc.read().decode("utf-8", errors="replace")
        data = json.loads(raw_txt)
        if isinstance(data, dict):
            err_obj = data.get("error")
            if isinstance(err_obj, dict):
                detail = str(err_obj.get("message") or err_obj.get("type") or "").strip()
            elif isinstance(err_obj, str):
                detail = err_obj.strip()
    except Exception:
        detail = ""
    if code in (401, 403):
        return f"인증 실패(HTTP {code}, API 키 확인 필요)"
    if code == 429:
        return "사용 한도 초과 또는 요청 제한(HTTP 429)"
    if detail:
        return f"HTTP {code}: {detail[:90]}"
    return f"HTTP {code}"


def generate_slide_background_image(
    prompt_text: str,
    out_path: Path,
    cfg: Optional[dict[str, Any]] = None,
    timeout: int = 45,
    image_style: str = "",
    custom_style_prompt: str = "",
) -> tuple[bool, str, str]:
    """설정된 이미지 생성 엔진과 화풍으로 4:5 슬라이드용 배경 이미지를 생성합니다.

    내장 디자인 선택·글자 중심 카드·미연결·오류 시 (False, "", 안내)를 반환해 내장 카드/사진 수집으로 안전 폴백합니다.
    """
    c = cfg or load_connectors_config()
    img_cfg = c.get("image_gen", {})
    style_key = normalize_image_style(image_style or img_cfg.get("image_style", "photo"))
    custom_prompt = (custom_style_prompt if custom_style_prompt else img_cfg.get("custom_style_prompt", "")).strip()
    if style_key == "typo_card":
        return False, "", "글자 중심 카드 디자인 — 배경 이미지 생략"

    engine = c["roles"]["image_engine"]
    if engine == "builtin":
        return False, "", "내장 카드 디자인 사용"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    clean_prompt = build_styled_image_prompt(prompt_text, image_style=style_key, custom_style_prompt=custom_prompt)

    try:
        if engine == "openai":
            key = _effective_api_key("openai", c["openai"]["api_key"])
            if not key:
                return False, "", "OpenAI API 키 없음 — 관련 사진 수집으로 자동 전환"
            model = (c["openai"]["image_model"] or "gpt-image-1").strip()
            is_gpt_img = model.startswith("gpt-image")
            body: dict[str, Any] = {
                "model": model,
                "prompt": clean_prompt,
                "size": "1024x1536" if is_gpt_img else "1024x1792",
            }
            if not is_gpt_img:
                body["response_format"] = "b64_json"
            req = urllib.request.Request(
                "https://api.openai.com/v1/images/generations",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            item = (raw.get("data") or [{}])[0]
            b64 = item.get("b64_json")
            if b64:
                out_path.write_bytes(base64.b64decode(b64))
                return True, str(out_path), f"GPT 이미지 생성 ({model})"
            img_url = str(item.get("url") or "").strip()
            if img_url:
                with urllib.request.urlopen(urllib.request.Request(img_url, method="GET"), timeout=timeout) as r2:
                    out_path.write_bytes(r2.read())
                return True, str(out_path), f"GPT 이미지 생성 ({model})"

        elif engine == "gemini":
            key = _effective_api_key("gemini", c["gemini"]["api_key"])
            if not key:
                return False, "", "Gemini API 키 없음 — 관련 사진 수집으로 자동 전환"
            model = (c["gemini"]["image_model"] or "imagen-3.0-generate-002").strip()
            if "imagen" in model:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:predict"
                body = {"instances": [{"prompt": clean_prompt}], "parameters": {"sampleCount": 1, "aspectRatio": "3:4"}}
                req = urllib.request.Request(
                    url,
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json", "x-goog-api-key": key},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                b64 = raw["predictions"][0]["bytesBase64Encoded"]
                out_path.write_bytes(base64.b64decode(b64))
                return True, str(out_path), f"Gemini 이미지 생성 ({model})"
            else:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                body = {
                    "contents": [{"parts": [{"text": clean_prompt}]}],
                    "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
                }
                req = urllib.request.Request(
                    url,
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json", "x-goog-api-key": key},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = json.loads(resp.read().decode("utf-8", errors="replace"))
                for cand in raw.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if isinstance(inline, dict) and inline.get("data"):
                            out_path.write_bytes(base64.b64decode(inline["data"]))
                            return True, str(out_path), f"Gemini 이미지 생성 ({model})"

        elif engine == "local_server":
            base_url = c["image_gen"]["local_url"].rstrip("/")
            body = {"prompt": clean_prompt, "width": 768, "height": 960, "steps": 20}
            req = urllib.request.Request(
                f"{base_url}/sdapi/v1/txt2img",
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="replace"))
            imgs = raw.get("images") or []
            if imgs:
                out_path.write_bytes(base64.b64decode(imgs[0]))
                return True, str(out_path), f"로컬 이미지 서버 생성 ({base_url})"

    except urllib.error.HTTPError as exc:
        reason = _extract_http_error_reason(exc)
        label = {"openai": "GPT 이미지", "gemini": "Gemini 이미지", "local_server": "로컬 이미지"}.get(engine, "AI 이미지")
        return False, "", f"{label} 호출 실패(원인: {reason}) → 관련 사진 수집으로 자동 전환"
    except Exception as exc:
        label = {"openai": "GPT 이미지", "gemini": "Gemini 이미지", "local_server": "로컬 이미지"}.get(engine, "AI 이미지")
        return False, "", f"{label} 호출 실패(원인: {type(exc).__name__}: {str(exc)[:80]}) → 관련 사진 수집으로 자동 전환"

    return False, "", "AI 이미지 응답 없음 → 관련 사진 수집으로 자동 전환"

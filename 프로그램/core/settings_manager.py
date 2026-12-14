"""통합 연결·설정 관리 엔진 (외부 도구 탐지 · AI 연결 테스트 · 사용자 정의 연결 · 설정 저장/복원)."""
from __future__ import annotations

import json
import os
import sys
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Optional

import app_paths
from core.command_engine import DEFAULT_MODELS, mask_api_key
from core.process_utils import popen_hidden, run_hidden
from core.storage import load_json, save_json

DEFAULT_CUSTOM_CONNECTIONS: list[dict[str, str]] = [
    {"name": "유튜브 (소재 탐색)", "target": "https://www.youtube.com"},
    {"name": "캔바 (이미지 편집)", "target": "https://www.canva.com"},
    {"name": "제미나이 웹", "target": "https://gemini.google.com"},
]


def default_app_settings() -> dict[str, Any]:
    """[7. 연결 · 설정] 탭의 기본 설정 사전을 반환합니다."""
    return {
        "tools": {
            "adb_path": "",
            "ffmpeg_path": "",
            "ytdlp_path": "",
            "tikhub_key": "",
        },
        "custom_connections": [dict(row) for row in DEFAULT_CUSTOM_CONNECTIONS],
        "topic": {
            "auto_recommend_on_start": True,
            "include_keywords": "",
            "exclude_keywords": "",
            "youtube_api_key": "",
            "categories": {
                "유튜브 재가공": True,
                "정보성 꿀팁": True,
                "이슈성": True,
                "국뽕 확장": True,
                "연예인": True,
            },
        },
        "wireless": {
            "auto_connect_on_start": True,
            "last_endpoints": [],
        },
        "cookie": {
            "category_key": "all",
            "keywords": "",
            "include_category_search": True,
            "target_likes": 10,
            "target_saves": 5,
            "strict_category_filter": True,
        },
        "design": {
            "template": "default",
            "font_path": "",
            "font_scale": "normal",
        },
    }


def load_app_settings() -> dict[str, Any]:
    """저장된 통합 설정을 불러오고 누락 키는 기본값으로 채웁니다."""
    base = default_app_settings()
    raw = load_json(app_paths.APP_SETTINGS_JSON, {})
    if not isinstance(raw, dict):
        return base

    tools_raw = raw.get("tools")
    if isinstance(tools_raw, dict):
        for key in ("adb_path", "ffmpeg_path", "ytdlp_path", "tikhub_key"):
            base["tools"][key] = str(tools_raw.get(key) or "").strip()

    custom_raw = raw.get("custom_connections")
    if isinstance(custom_raw, list):
        cleaned: list[dict[str, str]] = []
        for item in custom_raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            target = str(item.get("target") or "").strip()
            if name and target:
                cleaned.append({"name": name, "target": target})
        base["custom_connections"] = cleaned

    topic_raw = raw.get("topic")
    if isinstance(topic_raw, dict):
        base["topic"]["auto_recommend_on_start"] = bool(
            topic_raw.get("auto_recommend_on_start", True)
        )
        base["topic"]["include_keywords"] = str(topic_raw.get("include_keywords") or "").strip()
        base["topic"]["exclude_keywords"] = str(topic_raw.get("exclude_keywords") or "").strip()
        base["topic"]["youtube_api_key"] = str(topic_raw.get("youtube_api_key") or "").strip()
        cats_raw = topic_raw.get("categories")
        if isinstance(cats_raw, dict):
            for cat_key in list(base["topic"]["categories"].keys()):
                if cat_key in cats_raw:
                    base["topic"]["categories"][cat_key] = bool(cats_raw[cat_key])

    wireless_raw = raw.get("wireless")
    if isinstance(wireless_raw, dict):
        base["wireless"]["auto_connect_on_start"] = bool(
            wireless_raw.get("auto_connect_on_start", True)
        )
        eps_raw = wireless_raw.get("last_endpoints")
        if isinstance(eps_raw, list):
            cleaned_eps: list[str] = []
            for ep in eps_raw:
                s = str(ep or "").strip()
                if s and ":" in s and s not in cleaned_eps:
                    cleaned_eps.append(s)
            base["wireless"]["last_endpoints"] = cleaned_eps[:10]

    cookie_raw = raw.get("cookie")
    if isinstance(cookie_raw, dict):
        base["cookie"]["category_key"] = str(cookie_raw.get("category_key") or "all").strip() or "all"
        base["cookie"]["keywords"] = str(cookie_raw.get("keywords") or "").strip()
        base["cookie"]["include_category_search"] = bool(cookie_raw.get("include_category_search", True))
        try:
            base["cookie"]["target_likes"] = max(0, min(50, int(cookie_raw.get("target_likes", 10))))
        except (TypeError, ValueError):
            base["cookie"]["target_likes"] = 10
        try:
            base["cookie"]["target_saves"] = max(0, min(30, int(cookie_raw.get("target_saves", 5))))
        except (TypeError, ValueError):
            base["cookie"]["target_saves"] = 5
        base["cookie"]["strict_category_filter"] = bool(cookie_raw.get("strict_category_filter", True))

    design_raw = raw.get("design")
    if isinstance(design_raw, dict):
        base["design"] = _normalize_design(design_raw)

    return base


def save_app_settings(data: dict[str, Any]) -> dict[str, Any]:
    """통합 설정을 정규화해 app_settings.json에 저장합니다."""
    merged = load_app_settings() if app_paths.APP_SETTINGS_JSON.exists() else default_app_settings()
    if isinstance(data, dict):
        tools_in = data.get("tools") or {}
        if isinstance(tools_in, dict):
            for key in ("adb_path", "ffmpeg_path", "ytdlp_path", "tikhub_key"):
                merged["tools"][key] = str(tools_in.get(key) or "").strip()

        custom_in = data.get("custom_connections")
        if isinstance(custom_in, list):
            cleaned: list[dict[str, str]] = []
            for item in custom_in:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or "").strip()
                target = str(item.get("target") or "").strip()
                if name and target:
                    cleaned.append({"name": name, "target": target})
            merged["custom_connections"] = cleaned

        topic_in = data.get("topic") or {}
        if isinstance(topic_in, dict):
            merged["topic"]["auto_recommend_on_start"] = bool(
                topic_in.get("auto_recommend_on_start", True)
            )
            merged["topic"]["include_keywords"] = str(topic_in.get("include_keywords") or "").strip()
            merged["topic"]["exclude_keywords"] = str(topic_in.get("exclude_keywords") or "").strip()
            merged["topic"]["youtube_api_key"] = str(topic_in.get("youtube_api_key") or "").strip()
            cats_in = topic_in.get("categories")
            if isinstance(cats_in, dict):
                for cat_key in list(merged["topic"]["categories"].keys()):
                    if cat_key in cats_in:
                        merged["topic"]["categories"][cat_key] = bool(cats_in[cat_key])

        wireless_in = data.get("wireless") or {}
        if isinstance(wireless_in, dict):
            merged["wireless"]["auto_connect_on_start"] = bool(
                wireless_in.get("auto_connect_on_start", True)
            )
            eps_in = wireless_in.get("last_endpoints")
            if isinstance(eps_in, list):
                cleaned_eps: list[str] = []
                for ep in eps_in:
                    s = str(ep or "").strip()
                    if s and ":" in s and s not in cleaned_eps:
                        cleaned_eps.append(s)
                merged["wireless"]["last_endpoints"] = cleaned_eps[:10]

        cookie_in = data.get("cookie")
        if isinstance(cookie_in, dict):
            merged["cookie"]["category_key"] = str(cookie_in.get("category_key") or "all").strip() or "all"
            merged["cookie"]["keywords"] = str(cookie_in.get("keywords") or "").strip()
            merged["cookie"]["include_category_search"] = bool(
                cookie_in.get("include_category_search", True)
            )
            try:
                merged["cookie"]["target_likes"] = max(0, min(50, int(cookie_in.get("target_likes", 10))))
            except (TypeError, ValueError):
                merged["cookie"]["target_likes"] = 10
            try:
                merged["cookie"]["target_saves"] = max(0, min(30, int(cookie_in.get("target_saves", 5))))
            except (TypeError, ValueError):
                merged["cookie"]["target_saves"] = 5
            merged["cookie"]["strict_category_filter"] = bool(
                cookie_in.get("strict_category_filter", True)
            )

        design_in = data.get("design")
        if isinstance(design_in, dict):
            merged["design"] = _normalize_design(design_in)

    save_json(app_paths.APP_SETTINGS_JSON, merged)
    return merged


def _normalize_design(raw: dict[str, Any]) -> dict[str, str]:
    """칼카피 템플릿 · 글꼴 · 글자 크기 설정을 정규화합니다."""
    from core.font_manager import normalize_font_scale_key
    from core.kalcopy_presets import normalize_template_key

    return {
        "template": normalize_template_key(str(raw.get("template") or "default")),
        "font_path": str(raw.get("font_path") or "").strip(),
        "font_scale": normalize_font_scale_key(str(raw.get("font_scale") or "normal")),
    }


def get_design_settings() -> dict[str, str]:
    """칼카피 템플릿(4종) · 글꼴 · 글자 크기 저장값."""
    return dict(load_app_settings().get("design") or default_app_settings()["design"])


def save_design_settings(template: str, font_path: str, font_scale: str) -> dict[str, str]:
    """칼카피 템플릿 · 글꼴 · 글자 크기를 저장하고 정규화된 값을 돌려줍니다."""
    data = _normalize_design({"template": template, "font_path": font_path, "font_scale": font_scale})
    full = load_app_settings()  # 일부만 저장하면 다른 설정이 지워지므로 전체를 불러와 함께 저장
    full["design"] = data
    save_app_settings(full)
    return data


def reset_app_settings() -> dict[str, Any]:
    """통합 설정을 기본값으로 되돌려 저장합니다."""
    defaults = default_app_settings()
    save_json(app_paths.APP_SETTINGS_JSON, defaults)
    return defaults


def _candidate_tool_paths(tool_name: str, custom_path: str = "") -> list[Path]:
    """도구 이름별 탐색 후보 경로 목록을 반환합니다."""
    candidates: list[Path] = []
    if custom_path.strip():
        candidates.append(Path(custom_path.strip()))

    key = tool_name.lower()
    if key == "adb":
        candidates.append(app_paths.LOCAL_ADB_EXE)
        which = shutil.which("adb")
        if which:
            candidates.append(Path(which))
        candidates.extend(
            [
                Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
                Path("C:/platform-tools/adb.exe"),
                Path("C:/Android/platform-tools/adb.exe"),
            ]
        )
    elif key == "ffmpeg":
        which = shutil.which("ffmpeg")
        if which:
            candidates.append(Path(which))
        candidates.extend(
            [
                app_paths.BIN_DIR / "ffmpeg.exe",
                app_paths.PROGRAM_DIR / "bin" / "ffmpeg.exe",
                Path("C:/ffmpeg/bin/ffmpeg.exe"),
                Path("C:/Program Files/ffmpeg/bin/ffmpeg.exe"),
            ]
        )
    elif key in ("yt-dlp", "ytdlp"):
        for cmd_name in ("yt-dlp", "yt-dlp.exe"):
            which = shutil.which(cmd_name)
            if which:
                candidates.append(Path(which))
        candidates.extend(
            [
                app_paths.BIN_DIR / "yt-dlp.exe",
                app_paths.PROGRAM_DIR / "bin" / "yt-dlp.exe",
                Path.home() / "AppData" / "Local" / "Microsoft" / "WinGet" / "Links" / "yt-dlp.exe",
            ]
        )
    return candidates


def find_tool_executable(tool_name: str, custom_path: str = "") -> Optional[Path]:
    """사용자 지정 경로, 내장 폴더, PATH 순으로 외부 실행 파일을 찾습니다."""
    for cand in _candidate_tool_paths(tool_name, custom_path=custom_path):
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def check_tool_status(tool_name: str, custom_path: str = "") -> tuple[bool, str, str, str]:
    """외부 도구의 설치·실행 상태를 무창(CREATE_NO_WINDOW)으로 점검합니다.

    반환: (정상여부, 찾은경로, 버전문자열, 사용자안내문구)
    """
    exe = find_tool_executable(tool_name, custom_path=custom_path)
    if not exe:
        return (
            False,
            "",
            "",
            f"찾을 수 없음 ({tool_name} 미설치 — 필요할 때 [찾아보기]로 지정해 주세요)",
        )

    key = tool_name.lower()
    if key == "adb":
        args = ["version"]
    elif key == "ffmpeg":
        args = ["-nostdin", "-version"]
    else:
        args = ["--version"]
    try:
        proc = run_hidden([str(exe), *args], stdin=subprocess.DEVNULL, timeout=8)
        out = (proc.stdout or proc.stderr or "").strip()
        first_line = out.splitlines()[0].strip() if out else ""
        if proc.returncode == 0 and first_line:
            return True, str(exe), first_line, f"연결됨 ({first_line[:60]})"
        return False, str(exe), first_line, f"실행 오류 (코드 {proc.returncode})"
    except subprocess.TimeoutExpired:
        return False, str(exe), "", "응답 시간 초과 (8초)"
    except Exception as exc:
        return False, str(exe), "", f"확인 실패: {exc}"


def _infer_provider(provider: str, api_key: str) -> str:
    prov = (provider or "auto").strip().lower()
    if prov in DEFAULT_MODELS:
        return prov
    key = (api_key or "").strip()
    if key.startswith("AIza"):
        return "gemini"
    if key.startswith("sk-ant-"):
        return "anthropic"
    if key.startswith("sk-"):
        return "openai"
    return "gemini"


def test_ai_connection(
    provider: str,
    api_key: str,
    model: str = "",
    timeout: int = 10,
) -> tuple[bool, str]:
    """입력된 AI 제공사·키·모델로 실제 연결 상태를 안전하게 점검합니다."""
    key = (api_key or "").strip()
    prov_in = (provider or "auto").strip().lower()
    if not key:
        env_map = [
            ("gemini", "GEMINI_API_KEY"),
            ("gemini", "GOOGLE_API_KEY"),
            ("openai", "OPENAI_API_KEY"),
            ("anthropic", "ANTHROPIC_API_KEY"),
        ]
        for env_prov, env_name in env_map:
            if prov_in in DEFAULT_MODELS and prov_in != env_prov:
                continue
            env_val = (os.environ.get(env_name) or "").strip()
            if env_val:
                key = env_val
                prov_in = env_prov
                break

    if not key:
        return False, "API 키가 없습니다. 키가 없어도 내장 자동 변환 엔진으로 동작합니다."

    prov = _infer_provider(prov_in, key)
    use_model = (model or "").strip() or DEFAULT_MODELS[prov]
    masked = mask_api_key(key)

    try:
        if prov == "gemini":
            safe_model = urllib.parse.quote(use_model, safe="-_.")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{safe_model}"
            req = urllib.request.Request(url, headers={"x-goog-api-key": key}, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            name = data.get("displayName") or use_model
            return True, f"연결됨 (GEMINI · {name} · 키 {masked})"

        if prov == "openai":
            safe_model = urllib.parse.quote(use_model, safe="-_.")
            url = f"https://api.openai.com/v1/models/{safe_model}"
            req = urllib.request.Request(
                url,
                headers={"Authorization": f"Bearer {key}"},
                method="GET",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            mid = data.get("id") or use_model
            return True, f"연결됨 (OPENAI · {mid} · 키 {masked})"

        url = "https://api.anthropic.com/v1/models"
        req = urllib.request.Request(
            url,
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
            },
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            _ = resp.read()
        return True, f"연결됨 (CLAUDE · {use_model} · 키 {masked})"

    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, f"인증 실패 (HTTP {exc.code}): API 키를 다시 확인해 주세요."
        if exc.code == 404:
            return False, f"모델을 찾을 수 없습니다 (HTTP 404): {use_model}"
        return False, f"서버 응답 오류 (HTTP {exc.code})"
    except Exception as exc:
        return False, f"연결 실패: {exc}"


def open_path_or_url(target: str) -> tuple[bool, str]:
    """웹 주소는 기본 브라우저로, 로컬 프로그램/폴더는 안전하게 실행·열기합니다."""
    text = (target or "").strip()
    if not text:
        return False, "열 주소나 프로그램 경로가 비어 있습니다."

    if text.lower().startswith(("http://", "https://")):
        ok = webbrowser.open(text)
        return (True, f"브라우저에서 열었습니다: {text}") if ok else (False, "브라우저를 열지 못했습니다.")

    p = Path(text)
    if not p.exists():
        return False, f"경로를 찾을 수 없습니다: {p}"

    try:
        if p.is_dir():
            if os.name == "nt":
                os.startfile(str(p))
            else:
                popen_hidden(["open" if sys.platform == "darwin" else "xdg-open", str(p)])
            return True, f"폴더를 열었습니다: {p}"

        if p.suffix.lower() in {".exe", ".bat", ".cmd"}:
            popen_hidden([str(p)], cwd=p.parent)
            return True, f"프로그램을 실행했습니다: {p.name}"

        if os.name == "nt":
            os.startfile(str(p))
        else:
            popen_hidden(["open" if sys.platform == "darwin" else "xdg-open", str(p)])
        return True, f"파일을 열었습니다: {p.name}"
    except Exception as exc:
        return False, f"실행 실패: {exc}"


def get_image_style_settings() -> tuple[str, str]:
    """저장된 기본 이미지 스타일 키와 직접 화풍 문구를 반환합니다."""
    from core.connectors import load_connectors_config, normalize_image_style

    cfg = load_connectors_config()
    img_cfg = cfg.get("image_gen", {})
    style_key = normalize_image_style(str(img_cfg.get("image_style") or "photo"))
    custom_prompt = str(img_cfg.get("custom_style_prompt") or "").strip()
    return style_key, custom_prompt


def save_image_style_settings(image_style: str, custom_style_prompt: str = "") -> tuple[str, str]:
    """기본 이미지 스타일과 직접 화풍 문구를 커넥터 설정에 저장합니다."""
    from core.connectors import load_connectors_config, normalize_image_style, save_connectors_config

    cfg = load_connectors_config()
    style_key = normalize_image_style(image_style)
    custom = (custom_style_prompt or "").strip()
    cfg.setdefault("image_gen", {})["image_style"] = style_key
    cfg["image_gen"]["custom_style_prompt"] = custom
    save_connectors_config(cfg, sync_ai_settings=False)
    return style_key, custom


def get_wireless_settings() -> dict[str, Any]:
    """무선 자동 연결 설정(auto_connect_on_start, last_endpoints)을 반환합니다."""
    cfg = load_app_settings()
    w = cfg.get("wireless")
    if not isinstance(w, dict):
        return {"auto_connect_on_start": True, "last_endpoints": []}
    return {
        "auto_connect_on_start": bool(w.get("auto_connect_on_start", True)),
        "last_endpoints": list(w.get("last_endpoints") or []),
    }


def record_wireless_endpoint(endpoint: str) -> list[str]:
    """성공한 무선 연결 주소(IP:포트)를 최근 목록 맨 앞에 저장합니다."""
    ep = (endpoint or "").strip()
    if not ep or ":" not in ep:
        return get_wireless_settings()["last_endpoints"]
    cfg = load_app_settings()
    w = cfg.setdefault("wireless", {"auto_connect_on_start": True, "last_endpoints": []})
    prev = [str(x).strip() for x in (w.get("last_endpoints") or []) if str(x).strip() and str(x).strip() != ep]
    w["last_endpoints"] = [ep] + prev[:9]
    saved = save_app_settings(cfg)
    return list(saved["wireless"]["last_endpoints"])


def set_auto_connect_wireless(enabled: bool) -> None:
    """프로그램 시작 시 자동 무선 연결 옵션을 저장합니다."""
    cfg = load_app_settings()
    w = cfg.setdefault("wireless", {"auto_connect_on_start": True, "last_endpoints": []})
    w["auto_connect_on_start"] = bool(enabled)
    save_app_settings(cfg)


def get_cookie_category_settings() -> dict[str, Any]:
    """저장된 쿠키 작업 관심 카테고리 및 좋아요·저장 목표 설정을 반환합니다."""
    cfg = load_app_settings()
    c = cfg.get("cookie") if isinstance(cfg.get("cookie"), dict) else {}
    return {
        "category_key": str(c.get("category_key") or "all").strip() or "all",
        "keywords": str(c.get("keywords") or "").strip(),
        "include_category_search": bool(c.get("include_category_search", True)),
        "target_likes": max(0, min(50, int(c.get("target_likes", 10)))),
        "target_saves": max(0, min(30, int(c.get("target_saves", 5)))),
        "strict_category_filter": bool(c.get("strict_category_filter", True)),
    }


def save_cookie_category_settings(
    category_key: str,
    keywords: str,
    include_category_search: bool = True,
    target_likes: int | None = None,
    target_saves: int | None = None,
    strict_category_filter: bool | None = None,
) -> dict[str, Any]:
    """쿠키 작업 관심 카테고리, 탐색 키워드 및 좋아요·저장 목표 설정을 저장합니다."""
    cfg = load_app_settings()
    prev = cfg.get("cookie") if isinstance(cfg.get("cookie"), dict) else {}
    cfg["cookie"] = {
        "category_key": str(category_key or "all").strip() or "all",
        "keywords": str(keywords or "").strip(),
        "include_category_search": bool(include_category_search),
        "target_likes": max(0, min(50, int(prev.get("target_likes", 10) if target_likes is None else target_likes))),
        "target_saves": max(0, min(30, int(prev.get("target_saves", 5) if target_saves is None else target_saves))),
        "strict_category_filter": bool(
            prev.get("strict_category_filter", True) if strict_category_filter is None else strict_category_filter
        ),
    }
    saved = save_app_settings(cfg)
    return dict(saved["cookie"])


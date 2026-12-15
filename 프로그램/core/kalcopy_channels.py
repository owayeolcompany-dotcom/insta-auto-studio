"""칼카피 채널 즐겨찾기 (최대 3개).

사용자가 따라 하고 싶은 채널의 캐러셀 화면(캡처 이미지 또는 링크)을 넣으면, AI가 직접 보고
'템플릿과 패턴'만 뽑아 저장한다. 글 내용·사진·로고·계정 이름은 가져오지 않는다.
저장한 템플릿은 캐러셀 제작에서 디자인으로 고를 수 있고(fav1~fav3), 대본 말투 패턴도 함께 따른다.
"""
from __future__ import annotations

import json
import re
import shutil
import urllib.parse
import uuid
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageOps

import app_paths

SLOTS = ("fav1", "fav2", "fav3")
W, H = 1080, 1350

# 분석 결과가 비거나 이상하면 쓰는 기본값(전자책 55쪽 캐러셀 모양)
DEFAULT_SPEC = {
    "layout": "photo_top",      # photo_top(위쪽 사진+아래 글) · full_photo(사진 전체+글 겹침) · text_card(글만)
    "photo_ratio": 0.6,         # photo_top일 때 사진이 차지하는 높이 비율
    "bg": "#000000",
    "text": "#FFFFFF",
    "accent": "#22C55E",
    "align": "left",            # left · center
    "text_pos": "bottom",       # full_photo일 때 글 위치: bottom · middle
    "bar": True,                # 글 왼쪽 세로 막대
    "keyword": "underline",     # 본문 핵심어: underline · box · color · none
    "cover_keyword": "box",     # 표지 핵심어
    "cover_lines": 3,
    "pill": True,               # 왼쪽 위 계정 이름표
    "page": True,               # 오른쪽 아래 장 번호
    "progress": True,           # 맨 아래 진행 막대
    "cta": "넘겨서 확인하기 →",
    "slides": 10,
    "tone": {
        "endings": "문장 중간 장은 ~는데/~고/~지만, 끝나는 장은 ~함/~됨/~임",
        "cover": "결과를 숨기고 궁금하게 만드는 3줄 한 문장",
        "flow": "표지 질문 → 상황 → 이유 → 뒤쪽 3분의 1에서 답 공개",
        "notes": "",
    },
}

LAYOUTS = ("photo_top", "full_photo", "text_card")
KEYWORD_STYLES = ("underline", "box", "color", "none")


def _file() -> Path:
    return app_paths.CONFIG_DIR / "kalcopy_favorites.json"


def _slot_dir(slot: str) -> Path:
    return app_paths.CONFIG_DIR / "kalcopy" / slot


def load() -> dict:
    p = _file()
    try:
        data = json.loads(p.read_text("utf8")) if p.exists() else {}
    except (OSError, ValueError):
        data = {}
    return {s: data.get(s) or {} for s in SLOTS}


def save(slot: str, entry: dict) -> None:
    if slot not in SLOTS:
        raise ValueError("즐겨찾기 칸은 3개까지입니다.")
    data = load()
    data[slot] = entry
    p = _file()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
    tmp.replace(p)


def clear(slot: str) -> None:
    save(slot, {})
    shutil.rmtree(_slot_dir(slot), ignore_errors=True)
    if current() == slot:
        use("")


def entry(slot: str) -> dict:
    return load().get(slot) or {}


def spec(slot: str) -> dict:
    """분석된 템플릿. 없으면 빈 dict."""
    got = entry(slot).get("spec")
    return clean_spec(got) if isinstance(got, dict) else {}


def names() -> dict:
    """캐러셀 디자인 목록에 넣을 이름 (분석이 끝난 칸만)."""
    return {s: "⭐ 칼카피 · " + (e.get("name") or s) for s, e in load().items() if isinstance(e.get("spec"), dict)}


def is_slot(key: str) -> bool:
    return key in SLOTS and bool(spec(key))


def text_only(key: str) -> bool:
    """사진 없이 글만 있는 모양(text_card)이면 True. 사진을 찾거나 사진 검수를 하지 않는다."""
    return is_slot(key) and spec(key).get("layout") == "text_card"


# ---------------------------------------------------------------- 캐러셀 기본 디자인으로 쓰기
def current() -> str:
    from core.carousel_policy import profile
    d = profile().get("design", "")
    return d if d in SLOTS else ""


def use(slot: str) -> None:
    """이 칸의 템플릿을 캐러셀 기본 디자인으로 정한다. 빈 값이면 해제."""
    if slot and not is_slot(slot):
        raise ValueError("먼저 이 칸의 채널을 분석해 주세요.")
    p = app_paths.CONFIG_DIR / "carousel_profile.json"
    try:
        data = json.loads(p.read_text("utf8")) if p.exists() else {}
    except (OSError, ValueError):
        data = {}
    if slot:
        data["design"] = slot
    elif data.get("design") in SLOTS:
        data.pop("design", None)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    tmp.replace(p)


# ---------------------------------------------------------------- 참고 화면 모으기
def add_images(slot: str, paths: list) -> list[Path]:
    """캡처 이미지를 이 칸의 폴더로 복사한다(원본은 그대로 둔다)."""
    dest = _slot_dir(slot) / "refs"
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for src in paths:
        src = Path(src)
        try:
            with Image.open(src) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                if min(im.size) < 300:
                    continue
                im.thumbnail((1600, 1600))
                p = dest / f"ref_{uuid.uuid4().hex[:8]}.jpg"
                im.save(p, quality=92)
                out.append(p)
        except Exception:
            continue
    return out


def ref_images(slot: str) -> list[Path]:
    d = _slot_dir(slot) / "refs"
    return sorted(d.glob("ref_*.jpg"), key=lambda p: p.stat().st_mtime) if d.exists() else []


def collect_link(slot: str, url: str, limit: int = 8) -> list[Path]:
    """링크에서 공개된 이미지를 가져온다. 인스타그램은 로그인 없이 막히는 경우가 많아 실패하면 캡처를 안내한다."""
    from core.media_fetcher import USER_AGENT, _download_and_validate_image, _http_get_bytes

    url = clean_link(url)
    if not url:
        raise ValueError("http로 시작하는 링크를 넣어 주세요.")
    insta = "instagram.com" in urllib.parse.urlparse(url).netloc
    dest = _slot_dir(slot) / "refs"
    dest.mkdir(parents=True, exist_ok=True)
    urls: list[str] = []
    if re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I):
        urls = [url]
    else:
        try:
            # 인스타그램은 링크 미리보기용 요청에만 표지 이미지(og:image)를 내주는 경우가 있다.
            agent = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)" if insta else USER_AGENT
            raw, _ = _http_get_bytes(url, timeout=12, max_bytes=4 * 1024 * 1024, user_agent=agent)
        except Exception as exc:
            raise ValueError(f"링크를 열지 못했습니다({exc}). 그 채널 캐러셀 화면을 캡처해서 넣어 주세요.") from exc
        html = raw.decode("utf8", "ignore")
        found = re.findall(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)[^"\']*["\'][^>]+content=["\']([^"\']+)', html, re.I)
        found += re.findall(r'<img[^>]+src=["\']([^"\']+)', html, re.I)
        for u in found:
            u = urllib.parse.urljoin(url, u.replace("&amp;", "&"))
            if u.startswith("http") and not re.search(r"(logo|icon|sprite|avatar|emoji)", u, re.I) and u not in urls:
                urls.append(u)
    out = []
    for u in urls[: limit * 3]:
        p = dest / f"ref_{uuid.uuid4().hex[:8]}.jpg"
        try:
            if _download_and_validate_image(u, p, set(), min_w=400, min_h=400, timeout=12):
                out.append(p)
        except Exception:
            continue
        if len(out) >= limit:
            break
    if len(out) < (1 if insta else 2):
        for p in out:
            p.unlink(missing_ok=True)
        host = urllib.parse.urlparse(url).netloc
        hint = " 인스타그램은 로그인 없이 게시물 이미지를 가져올 수 없는 경우가 많습니다." if "instagram" in host else ""
        raise ValueError("링크에서 캐러셀 이미지를 가져오지 못했습니다." + hint + " 그 채널 캐러셀 화면을 3~10장 캡처해서 넣어 주세요.")
    return out


def clean_link(text: str) -> str:
    """붙여넣다 겹친 글자에서 첫 번째 링크만 꺼낸다. 예: 'share/abchttps://www.instagram.com/share/abc'"""
    found = re.findall(r"https?://.+?(?=https?://|\s|$)", (text or "").strip())
    return found[0].rstrip(".,)") if found else ""


def clean_account(text: str) -> str:
    """이름표에 쓸 계정 이름만 남긴다. 링크를 넣으면 프로필 주소에서만 아이디를 꺼내고, 게시물·공유 링크는 버린다."""
    t = (text or "").strip()
    if re.search(r"https?://|www\.|\.com/", t):
        m = re.search(r"instagram\.com/([A-Za-z0-9._]+)/?(?:\?.*)?$", t)
        t = m.group(1) if m and m.group(1).lower() not in ("share", "p", "reel", "reels", "stories", "explore", "tv") else ""
    t = t.lstrip("@").strip()
    return t[:30]


# ---------------------------------------------------------------- AI 분석
def analyze(slot: str, name: str, account: str) -> dict:
    """모은 참고 화면을 AI가 직접 보고 템플릿·패턴만 뽑는다."""
    from core import format_engine as e

    refs = ref_images(slot)[-10:]
    if not refs:
        raise ValueError("참고할 캐러셀 화면을 넣어 주세요(표지 1장 + 본문 여러 장, 3~10장이 좋습니다).")
    work = _slot_dir(slot) / "analysis"
    work.mkdir(parents=True, exist_ok=True)
    schema = {
        "layout": "photo_top | full_photo | text_card",
        "photo_ratio": 0.6,
        "bg": "#000000",
        "text": "#FFFFFF",
        "accent": "#22C55E",
        "align": "left | center",
        "text_pos": "bottom | middle",
        "bar": True,
        "keyword": "underline | box | color | none",
        "cover_keyword": "underline | box | color | none",
        "cover_lines": 3,
        "pill": True,
        "page": True,
        "progress": True,
        "cta": "표지 오른쪽 아래 넘김 안내 문구(없으면 빈 문자열)",
        "slides": 10,
        "tone": {"endings": "", "cover": "", "flow": "", "notes": ""},
        "summary": "한 줄 요약",
    }
    got = e.ask(work, "kalcopy_analyze", dict(
        task=("첨부한 이미지는 같은 인스타그램 채널의 캐러셀 화면이다. 파일을 직접 열어 보고, 이 채널의 '템플릿과 패턴'만 분석한다. "
              "layout: 사진이 위쪽 일부만 차지하고 아래에 글이 있으면 photo_top(photo_ratio에 사진 높이 비율), 사진이 화면 전체이고 글이 위에 겹치면 full_photo, 사진 없이 글 카드면 text_card. "
              "bg는 글 영역 바탕색, text는 본문 글자색, accent는 강조색(막대·핵심어·진행 막대)을 #RRGGBB로. "
              "align은 글 정렬, bar는 글 왼쪽 세로 막대 유무, keyword는 본문 핵심어 강조 방식, cover_keyword는 표지 핵심어 강조 방식, "
              "pill은 왼쪽 위 계정 이름표 유무, page는 장 번호 유무, progress는 진행 막대 유무, slides는 보통 장 수. "
              "tone에는 글의 패턴만 적는다: endings(문장 끝맺음·이어짐 방식), cover(표지 문구를 만드는 방식), flow(장 전개 순서), notes(그 밖의 말투 특징). "
              "이 채널의 실제 문구·인물·사건·사진·로고·계정 이름·고유 캐릭터는 어디에도 적지 않는다(패턴만). JSON만 반환."),
        schema=schema,
    ), [str(p) for p in refs])
    got = clean_spec(e.lift(got, schema))
    entry_data = dict(name=(name or "").strip() or slot, account=clean_account(account), spec=got,
                      summary=str(got.get("summary") or "")[:120], refs=len(refs))
    save(slot, entry_data)
    return entry_data


def _hex(v, default: str) -> str:
    v = str(v or "").strip()
    return v.upper() if re.fullmatch(r"#[0-9A-Fa-f]{6}", v) else default


def clean_spec(raw: dict) -> dict:
    """AI가 돌려준 값을 안전한 범위로 정리한다."""
    raw = raw if isinstance(raw, dict) else {}
    s = json.loads(json.dumps(DEFAULT_SPEC))
    s["layout"] = raw.get("layout") if raw.get("layout") in LAYOUTS else s["layout"]
    try:
        s["photo_ratio"] = min(0.75, max(0.35, float(raw.get("photo_ratio", s["photo_ratio"]))))
    except (TypeError, ValueError):
        pass
    for k in ("bg", "text", "accent"):
        s[k] = _hex(raw.get(k), s[k])
    s["align"] = "center" if raw.get("align") == "center" else "left"
    s["text_pos"] = "middle" if raw.get("text_pos") == "middle" else "bottom"
    for k in ("bar", "pill", "page", "progress"):
        if isinstance(raw.get(k), bool):
            s[k] = raw[k]
    for k in ("keyword", "cover_keyword"):
        if raw.get(k) in KEYWORD_STYLES:
            s[k] = raw[k]
    try:
        s["cover_lines"] = min(4, max(1, int(raw.get("cover_lines", 3))))
        s["slides"] = min(20, max(7, int(raw.get("slides", 10))))
    except (TypeError, ValueError):
        pass
    if isinstance(raw.get("cta"), str):
        s["cta"] = raw["cta"].strip()[:20]
    tone = raw.get("tone") if isinstance(raw.get("tone"), dict) else {}
    for k in ("endings", "cover", "flow", "notes"):
        if isinstance(tone.get(k), str) and tone[k].strip():
            s["tone"][k] = tone[k].strip()[:300]
    if isinstance(raw.get("summary"), str):
        s["summary"] = raw["summary"].strip()[:120]
    return s


def writer_hint(slot: str) -> dict:
    """대본 AI에게 줄 말투·전개 패턴."""
    sp = spec(slot)
    if not sp:
        return {}
    return dict(reference_pattern=sp["tone"], note="참고 채널의 패턴만 따른다. 그 채널의 문구·인물·사건은 쓰지 않는다.")


# ---------------------------------------------------------------- 그리기
def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _fit(im: Image.Image, w: int, h: int) -> Image.Image:
    return ImageOps.fit(im.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.4))


def _pill(canvas: Image.Image, account: str, fp: str, accent) -> Image.Image:
    from core.kalcopy_presets import _font, _overlay_rr, _tl
    name = clean_account(account)
    if not name:
        return canvas
    font = _font(fp, 40)
    d = ImageDraw.Draw(canvas)
    tw = _tl(d, name, font)
    x, y, hgt = 44, 44, 72
    dia = 56
    canvas = _overlay_rr(canvas, [x, y, x + dia + 36 + tw + 24, y + hgt], hgt // 2, (0, 0, 0, 150))
    d = ImageDraw.Draw(canvas)
    d.ellipse([x + 8, y + 8, x + 8 + dia, y + 8 + dia], fill=accent)
    first = name[0].upper()
    d.text((x + 8 + (dia - _tl(d, first, font)) / 2, y + 10), first, font=font, fill=(0, 0, 0))
    d.text((x + 8 + dia + 16, y + 12), name, font=font, fill=(255, 255, 255))
    return canvas


def render(sp: dict, idx: int, total: int, text: str, keyword: str, image_path: Optional[str], font_path: str,
           account: str = "", scale: float = 1.0) -> Image.Image:
    """칼카피 템플릿 한 장(1080x1350)."""
    from core.kalcopy_presets import _cta_pill, _draw_kw_line, _font, _gradient_fade, _page_text, _progress, _tl, fit_text

    sp = clean_spec(sp)
    bg, fg, ac = _rgb(sp["bg"]), _rgb(sp["text"]), _rgb(sp["accent"])
    cover = idx == 0
    photo = None
    if image_path and Path(image_path).is_file() and sp["layout"] != "text_card":
        with Image.open(image_path) as raw:
            photo = ImageOps.exif_transpose(raw).convert("RGB")
    canvas = Image.new("RGB", (W, H), bg)
    reserve = 120 if (sp["page"] or sp["progress"]) else 60
    if photo is not None and sp["layout"] == "photo_top" and not cover:
        ph = int(H * sp["photo_ratio"])
        canvas.paste(_fit(photo, W, ph), (0, 0))
        canvas = _gradient_fade(canvas, max(0.0, sp["photo_ratio"] - 0.22), sp["photo_ratio"], bg, 1.0)
        region = (ph + 10, H - reserve)
    elif photo is not None:
        canvas = _fit(photo, W, H)
        if sp["text_pos"] == "middle" and not cover:
            ov = Image.new("RGBA", (W, H), (*bg, 140))
            canvas = Image.alpha_composite(canvas.convert("RGBA"), ov).convert("RGB")
            region = (int(H * 0.28), int(H * 0.72))
        else:
            canvas = _gradient_fade(canvas, 0.38 if cover else 0.45, 0.80, bg, 1.05)
            region = (int(H * 0.55), H - reserve - (70 if cover else 0))
    else:
        region = (int(H * 0.22), H - reserve - 80)
    if sp["pill"]:
        canvas = _pill(canvas, account, font_path, ac)
    draw = ImageDraw.Draw(canvas)
    center = sp["align"] == "center"
    bar = sp["bar"] and not center and not cover
    x0 = 72 + (44 if bar else 0)
    max_w = W - x0 - 72
    if cover:
        lines, font, size = fit_text(draw, text, font_path, 96, scale, max_w, sp["cover_lines"],
                                     prefer_lines=sp["cover_lines"], max_h=region[1] - region[0], line_spacing=1.45)
        pitch = int(size * 1.45)
        mode, stroke = sp["cover_keyword"], 3 if photo is not None else 0
    else:
        lines, font, size = fit_text(draw, text, font_path, 68, scale, max_w, 3, prefer_lines=2,
                                     max_h=region[1] - region[0], line_spacing=1.55)
        pitch = int(size * 1.55)
        mode, stroke = sp["keyword"], 2 if photo is not None and sp["layout"] != "photo_top" else 0
    block = pitch * len(lines)
    top = region[0] + max(0, (region[1] - region[0] - block) // 2)
    if cover and photo is not None:
        top = region[1] - block
    if bar:
        draw.rectangle([72, top + 6, 82, top + 6 + max(40, block - int(size * 0.5))], fill=ac)
    kw = (keyword or "").strip() if mode != "none" else ""
    for i, ln in enumerate(lines):
        x = (W - _tl(draw, ln, font)) / 2 if center else x0
        _draw_kw_line(draw, int(x), top + i * pitch, ln, font, size, fg, kw, mode, ac,
                      kw_fg=bg if mode == "box" else None, stroke=stroke)
    if cover and sp["cta"]:
        hint = _font(font_path, 40)
        tw = _tl(draw, sp["cta"].replace("→", "").strip(), hint)
        y = min(H - reserve - 10, top + block + 30)
        label = sp["cta"].replace("→", "").strip()
        draw.text((W - 72 - tw - 50, y), label, font=hint, fill=fg, stroke_width=2 if photo is not None else 0, stroke_fill=(0, 0, 0))
        # 글꼴에 화살표가 없으면 빈칸이 되므로 직접 그린다.
        ax, ay = W - 72 - 34, y + 22
        draw.line([(ax, ay), (ax + 32, ay)], fill=fg, width=5)
        draw.polygon([(ax + 34, ay), (ax + 18, ay - 12), (ax + 18, ay + 12)], fill=fg)
    if not cover:
        if sp["progress"]:
            track = tuple(int(b * 0.75 + f * 0.25) for b, f in zip(bg, fg))
            _progress(draw, idx, total, 72, W - 260 if sp["page"] else W - 72, H - 64, ac, bg=track, th=6)
        if sp["page"]:
            _page_text(draw, idx, total, font_path, W - 72, H - 86, fill=(150, 154, 160), size=40)
    return canvas


def render_slide(cfg, idx: int, total: int, font_path: str, scale: float, slot: str) -> Image.Image:
    """캐러셀 제작 경로에서 부르는 입구 (kalcopy_presets.render_kalcopy_slide)."""
    slide = cfg.slides[idx]
    e = entry(slot)
    return render(spec(slot) or DEFAULT_SPEC, idx, total, slide.title_or_body or cfg.topic_title, slide.keyword or "",
                  slide.image_path, font_path, account=cfg.account_name or e.get("account", ""), scale=scale)


def label(slot: str, account: str = "") -> str:
    """이 템플릿이 카드에 넣는 내 계정 이름표 글자(없으면 빈 문자열). 최종 검수에서 허용할 이름표."""
    if not is_slot(slot) or not (spec(slot) or {}).get("pill"):
        return ""
    return clean_account(account or entry(slot).get("account", "") or "")


SAMPLE = [
    ("퇴사일과 신청일 중\n무엇이 기준인지에 따라\n받는 돈이 달라짐", "기준"),
    ("많은 사람이 신청일이\n기준이라고 생각하는데", "신청일"),
    ("실제로는 퇴사일을\n기준으로 계산함", "퇴사일"),
]


def _sample_photo(seed: int) -> Image.Image:
    """미리보기용 사진 자리(실제 제작에서는 소재에 맞는 실사 사진이 들어감)."""
    im = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(im)
    top = [(92, 110, 140), (120, 98, 84), (70, 104, 96)][seed % 3]
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=tuple(int(c * (1 - 0.5 * t)) for c in top))
    d.ellipse([W * 0.30, H * 0.12, W * 0.70, H * 0.42], fill=tuple(min(255, c + 40) for c in top))
    return im


def preview(slot_or_spec, account: str = "", width: int = 300) -> Image.Image:
    """표지·본문·본문 3장을 나란히 그린 미리보기."""
    from core.carousel_maker import find_korean_bold_font
    import tempfile

    sp = slot_or_spec if isinstance(slot_or_spec, dict) else (spec(slot_or_spec) or DEFAULT_SPEC)
    if not isinstance(slot_or_spec, dict):
        account = account or entry(slot_or_spec).get("account", "")
    fp = find_korean_bold_font()
    out = Image.new("RGB", (width * 3 + 16, int(width * H / W)), (235, 238, 245))
    with tempfile.TemporaryDirectory() as tmp:
        for i, (text, kw) in enumerate(SAMPLE):
            p = Path(tmp) / f"s{i}.jpg"
            _sample_photo(i).save(p)
            img = render(sp, i, int(sp.get("slides") or 10), text, kw, str(p), fp, account=account or "내계정")
            img.thumbnail((width, int(width * H / W)))
            out.paste(img, (i * (width + 8), 0))
    return out

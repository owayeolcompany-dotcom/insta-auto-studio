"""릴스 컷에 넣을 실제 영상·사진을 무료 이용 허락 사이트(Pexels·Pixabay)에서 찾는다.

- 컷 문장과 장면에 맞는 짧은 영어 검색어를 제작 AI가 만든다.
- 특정 실존 인물·행사·서류처럼 일반 영상으로 대신할 수 없는 장면이면 검색하지 않는다(기사 사진 경로 사용).
- 내려받은 영상은 길이·화질을 확인하고, 가운데 프레임을 제작 AI가 문장과 대조해 통과한 것만 쓴다.
- 키는 연결·설정 > 무료 사진 키(Pexels / Pixabay)를 그대로 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import logging
import urllib.parse
import uuid
from pathlib import Path
from typing import Optional

MAX_VIDEO_BYTES = 80 * 1024 * 1024
_PLACEHOLDERS = {"", "여기에_입력", "여기에 입력", "your_key", "none", "null"}


def keys() -> dict[str, str]:
    from core.image_pipeline import stock_keys

    got = stock_keys()
    return {k: v for k, v in got.items() if v.strip().casefold() not in _PLACEHOLDERS}


def available() -> bool:
    k = keys()
    return bool(k.get("pexels") or k.get("pixabay"))


def make_query(work: Path, text: str, scene: str = "", topic: str = "", feedback: str = "") -> str:
    """일반 실사 영상으로 보여 줄 수 있으면 영어 검색어, 아니면 빈 문자열."""
    from core import format_engine as e

    got = e.ask(work, "video_query", dict(
        task=("카드·릴스 한 장의 문장에 어울리는 실제 사진·영상을 무료 사이트에서 찾기 위한 검색어를 만든다. "
              "실제로 찍을 수 있는 사람·장소·사물·행동을 2~4개의 영어 단어로 쓴다(예: job center counter, tired office worker night). "
              "제도·날짜·금액·조건처럼 사진으로 직접 찍을 수 없는 문장이면, topic(소재)과 관련된 현장(예: job center counter, documents calculator, calendar planning, small shop owner)을 검색어로 쓰고 generic_ok=true. "
              "특정 실존 인물이나 특정 공연·경기 장면이 꼭 보여야만 맞는 문장일 때만 generic_ok=false, query는 빈 문자열. "
              "이전 불합격 사유가 있으면 그것을 피하는 검색어로 바꾼다. JSON만 반환."),
        script=text, scene=scene, topic=topic, previous_rejection=feedback,
        schema={"query": "2-4 English words", "generic_ok": True},
    ))
    q = " ".join(str(got.get("query") or "").split())
    if got.get("generic_ok") is False or not (2 <= len(q) <= 60):
        return ""
    return q


def search_videos(query: str, seconds: float, timeout: int = 12) -> list[dict]:
    """세로 영상 우선, 컷 길이 이상, 720p 이상만. 사이트 순서: Pexels → Pixabay."""
    from core.image_pipeline import _get_json

    k = keys()
    out: list[dict] = []
    if k.get("pexels"):
        url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode(
            {"query": query, "per_page": 10, "orientation": "portrait", "size": "medium"})
        try:
            d = _get_json(url, {"Authorization": k["pexels"]}, timeout)
            for v in d.get("videos", []):
                if float(v.get("duration") or 0) < seconds:
                    continue
                files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")
                         and min(int(f.get("width") or 0), int(f.get("height") or 0)) >= 720]
                if not files:
                    continue
                f = min(files, key=lambda f: abs(int(f.get("height") or 0) - 1920))
                out.append(dict(site="Pexels", url=f["link"], page=v.get("url", ""), author=(v.get("user") or {}).get("name", ""),
                                width=int(f.get("width") or 0), height=int(f.get("height") or 0), duration=float(v.get("duration") or 0)))
        except Exception as exc:
            logging.info("Pexels 영상 검색 실패(%s): %s", query, exc)
    if k.get("pixabay"):
        url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
            {"key": k["pixabay"], "q": query, "per_page": 10, "safesearch": "true"})
        try:
            d = _get_json(url, None, timeout)
            for h in d.get("hits", []):
                if float(h.get("duration") or 0) < seconds:
                    continue
                vids = h.get("videos") or {}
                pick = next((vids[s] for s in ("large", "medium") if (vids.get(s) or {}).get("url")
                             and min(int(vids[s].get("width") or 0), int(vids[s].get("height") or 0)) >= 720), None)
                if not pick:
                    continue
                out.append(dict(site="Pixabay", url=pick["url"], page=h.get("pageURL", ""), author=h.get("user", ""),
                                width=int(pick.get("width") or 0), height=int(pick.get("height") or 0), duration=float(h.get("duration") or 0)))
        except Exception as exc:
            logging.info("Pixabay 영상 검색 실패(%s): %s", query, exc)
    out.sort(key=lambda c: (c["height"] < c["width"], -c["height"]))  # 세로 영상 먼저
    return out


def _download(url: str, dest: Path) -> None:
    from core.media_fetcher import _http_get_bytes

    if not url.startswith("https://"):
        raise ValueError("https 영상 주소만 사용합니다.")
    data, _ = _http_get_bytes(url, timeout=40, max_bytes=MAX_VIDEO_BYTES)
    if len(data) < 50_000:
        raise ValueError("영상 파일이 너무 작습니다.")
    dest.write_bytes(data)


def frame_at(video: Path, out: Path, fraction: float = 0.4) -> Path:
    from core import format_engine as e

    sec = max(0.0, e.duration(video) * fraction)
    e.run_ff(["-ss", f"{sec:.2f}", "-i", str(video), "-frames:v", "1", "-q:v", "2", str(out)])
    if not out.is_file():
        raise ValueError("영상 프레임을 꺼내지 못했습니다.")
    return out


def find_clip(work: Path, text: str, seconds: float, *, scene: str = "", topic: str = "", feedback: str = "",
              exclude: Optional[set] = None, tries: int = 3) -> Optional[tuple[str, str, str]]:
    """맞는 실제 영상을 찾으면 (영상 경로, 검수 사유, 출처) 아니면 None."""
    if not available():
        return None
    from core import format_engine as e
    from core.card_check import quality

    work = Path(work)
    dest = work / ("video_" + uuid.uuid4().hex[:8])
    dest.mkdir(parents=True, exist_ok=True)
    query = make_query(dest, text, scene, topic, feedback)
    log: dict = dict(query=query, tried=[])
    try:
        if not query:
            log["skip"] = "일반 영상으로 대신할 수 없는 장면"
            return None
        seen = set(exclude or ())
        for n, cand in enumerate(search_videos(query, seconds)):
            if n >= tries:
                break
            clip = dest / f"clip_{n + 1}.mp4"
            row = dict(cand)
            try:
                _download(cand["url"], clip)
                h = hashlib.sha256(clip.read_bytes()).hexdigest()[:16]
                if h in seen:
                    raise ValueError("이미 쓴 영상")
                if e.duration(clip) + 0.01 < seconds:
                    raise ValueError("컷보다 짧은 영상")
                frame = frame_at(clip, dest / f"clip_{n + 1}.jpg")
                bad = quality(frame)
                if bad:
                    raise ValueError(bad)
                source = f"{cand['site']} · {cand.get('author') or '촬영자 미상'} · {cand.get('page') or cand['url']}"
                why = e.check_photo(dest, 0, text, frame, "", source)
                row["result"] = "사용"
                log["tried"].append(row)
                return str(clip), why, source
            except Exception as exc:  # 다음 후보로
                row["result"] = f"불합격: {exc}"
                log["tried"].append(row)
                clip.unlink(missing_ok=True)
        return None
    finally:
        (dest / "영상검색.json").write_text(json.dumps(log, ensure_ascii=False, indent=2), "utf8")


def find_photo(work: Path, text: str, *, scene: str = "", topic: str = "", feedback: str = "",
               exclude: Optional[set] = None, tries: int = 4) -> Optional[tuple[str, str, str]]:
    """영상이 없을 때 실제 사진을 찾는다. Pexels·Pixabay 키가 있으면 거기서, 없어도 Openverse(상업적 이용 가능 사진)에서 찾는다."""
    from core import format_engine as e
    from core import image_pipeline as ip
    from core.card_check import quality
    from core.media_fetcher import _download_and_validate_image

    work = Path(work)
    dest = work / ("stockphoto_" + uuid.uuid4().hex[:8])
    dest.mkdir(parents=True, exist_ok=True)
    k = keys()
    seen = set(exclude or ())
    log = []
    n = 0
    # 검색어 하나가 빗나가면 불합격 이유를 반영해 한 번 더 다른 검색어로 찾는다.
    for attempt in range(2):
        query = make_query(dest, text, scene, topic, feedback)
        log.append(dict(attempt=attempt + 1, query=query))
        if not query:
            break
        cands = []
        if k.get("pixabay"):
            cands += ip.search_pixabay(query, k["pixabay"], 8)
        if k.get("pexels"):
            cands += ip.search_pexels(query, k["pexels"], 8)
        if len(cands) < tries:
            # 키 없이 쓸 수 있는 곳: Openverse 상업적 이용 가능 사진만(license_type=commercial)
            cands += ip.search_openverse(query, 10)
        log[-1]["found"] = len(cands)
        for c in cands[:tries]:
            n += 1
            p = dest / f"photo_{n}.jpg"
            try:
                if not _download_and_validate_image(c.url, p, set(), timeout=12):
                    continue
                if hashlib.sha256(p.read_bytes()).hexdigest()[:16] in seen or quality(p):
                    continue
                source = f"{c.source} · {c.url}"
                reason = e.check_photo(dest, 0, text, p, "", source, stock=True)
                log[-1]["used"] = source
                e.dump(dest / "무료사진검색.json", log)
                return str(p), reason, source
            except Exception as exc:
                feedback = str(exc)[:200]
                log[-1].setdefault("rejected", []).append(dict(source=c.source, reason=feedback))
                logging.info("무료 사진 후보 불합격: %s", exc)
    e.dump(dest / "무료사진검색.json", log)
    return None

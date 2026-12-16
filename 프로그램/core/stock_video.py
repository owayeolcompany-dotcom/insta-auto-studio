"""릴스 컷에 넣을 실제 영상·사진을 무료 이용 허락 사이트(Pexels·Pixabay)에서 찾는다.

- 컷 문장과 장면에 맞는 짧은 영어 검색어를 제작 AI가 만든다.
- 특정 실존 인물·행사·서류처럼 일반 영상으로 대신할 수 없는 장면이면 검색하지 않는다(기사 사진 경로 사용).
- 내려받은 영상은 길이·화질을 확인하고, 가운데 프레임을 제작 AI가 문장과 대조해 통과한 것만 쓴다.
- 키는 연결·설정 > 무료 사진 키(Pexels / Pixabay)를 그대로 쓴다.
"""
from __future__ import annotations

import hashlib
import threading
import time
import json
import re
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


KOREAN_TAG = re.compile(r"\b(korean?|korea|seoul|busan|hangul)\b", re.I)


def korean_first(query: str, k: dict) -> list:
    """사진 설명에 korean·seoul 등이 적힌 사진만 먼저 모은다. 서양인 사진은 내려받거나 AI로 검수하기 전에 걸러 시간을 아낀다."""
    from core import image_pipeline as ip

    words = query.split()
    out: list = []
    for q in dict.fromkeys(("korean " + " ".join(words[:3]), "korean " + " ".join(words[:2]))):
        if k.get("pexels"):
            out += ip.search_pexels(q, k["pexels"], 15)
        if k.get("unsplash"):
            out += ip.search_unsplash(q, k["unsplash"], 15)
        if k.get("pixabay"):
            out += ip.search_pixabay(q, k["pixabay"], 15)
        if sum(1 for c in out if KOREAN_TAG.search(c.title or "")) >= 4:
            break
    seen: dict = {}
    for c in out:
        if KOREAN_TAG.search(c.title or ""):
            seen.setdefault(c.url, c)
    return list(seen.values())


def order(cands: list, query: str) -> list:
    """한국 사진(설명에 korean 등)을 맨 앞에, 그다음 검색어와 태그가 많이 겹치는 사진 순."""
    want = {w.lower() for w in query.split() if len(w) > 2}
    return sorted(cands, key=lambda c: (not KOREAN_TAG.search(c.title or ""),
                                        -len(want & {t.strip().lower() for t in re.split(r"[,\s]+", c.title or "")})))


def available() -> bool:
    k = keys()
    return bool(k.get("pexels") or k.get("pixabay") or k.get("unsplash"))


SETTING_RULE = ("setting: 대본과 소재(topic)를 근거로 사진 속 사람·장소가 어디여야 하는지 정한다. "
                "한국 제도·한국 회사·한국 생활·한국 사람 이야기면 korea, 외국 나라·외국 사람·외국 사건 이야기면 foreign(그 나라 이름을 country에), "
                "사람이나 나라가 드러날 필요가 없으면 none. 추측하지 말고 대본에 근거가 있을 때만 korea 또는 foreign.")


def make_query(work: Path, text: str, scene: str = "", topic: str = "", feedback: str = "", with_category: bool = False,
               with_setting: bool = False):
    """일반 실사 영상으로 보여 줄 수 있으면 영어 검색어, 아니면 빈 문자열."""
    from core import format_engine as e

    got = e.ask(work, "video_query", dict(
        task=("카드·릴스 한 장의 문장에 어울리는 실제 사진·영상을 무료 사이트에서 찾기 위한 검색어를 만든다. "
              "실제로 찍을 수 있는 사람·장소·사물·행동을 2~4개의 영어 단어로 쓴다(예: job center counter, tired office worker night). "
              "제도·날짜·금액·조건처럼 사진으로 직접 찍을 수 없는 문장이면, topic(소재)과 관련된 현장(예: job center counter, documents calculator, calendar planning, small shop owner)을 검색어로 쓰고 generic_ok=true. "
              "특정 실존 인물이나 특정 공연·경기 장면이 꼭 보여야만 맞는 문장일 때만 generic_ok=false, query는 빈 문자열. "
              "검색어는 사진만 봐도 소재 분야가 바로 드러나는 사물·행동으로 고른다(예: 실업·퇴사 → resignation letter desk, packing office box, job search laptop, documents calculator). "
              "다른 분야로 보일 수 있는 넓은 말(consultation은 병원 상담, counter는 카페 계산대, building·official은 외국 관공서 사진이 나옴)은 쓰지 않는다. "
              "category에는 사진 사이트의 분야 하나를 고른다(제도·돈·일자리는 보통 business, 사람 중심이면 people). "
              "이전 불합격 사유가 있으면 그것을 피하는 검색어로 바꾼다. " + SETTING_RULE + " JSON만 반환."),
        script=text, scene=scene, topic=topic, previous_rejection=feedback,
        schema={"query": "2-4 English words", "generic_ok": True,
                "category": "사진 사이트 분야 하나: business/people/education/health/industry/computer/places/buildings/food/sports/transportation/travel/nature/science/feelings/fashion/music/animals",
                "setting": "korea/foreign/none", "country": "foreign일 때 영어 나라 이름"},
    ))
    q = " ".join(str(got.get("query") or "").split())
    if got.get("generic_ok") is False or not (2 <= len(q) <= 60):
        q = ""
    cat = str(got.get("category") or "").strip().lower()
    if with_setting:
        setting = str(got.get("setting") or "none").strip().lower()
        country = " ".join(str(got.get("country") or "").split())[:30] if setting == "foreign" else ""
        return q, cat, setting if setting in ("korea", "foreign") else "none", country
    if with_category:
        return q, cat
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


# 같은 소재 안에서 사진 찾기에 성공한 검색어(장마다 사진을 못 찾을 때 다시 씀). 프로그램이 켜져 있는 동안만 기억한다.
GOOD_QUERIES: dict = {}

import threading as _threading
_PACE_LOCK = _threading.Lock()
_PACE_LAST = [0.0]


_CLAIMED: set = set()


def claim(h: str) -> bool:
    """여러 장을 동시에 찾을 때 같은 사진을 두 장이 같이 고르지 않게 먼저 잡는다."""
    with _PACE_LOCK:
        if h in _CLAIMED:
            return False
        _CLAIMED.add(h)
        return True


def release(h: str) -> None:
    with _PACE_LOCK:
        _CLAIMED.discard(h)


def reset_claims() -> None:
    with _PACE_LOCK:
        _CLAIMED.clear()


def _pace(gap: float = 1.0) -> None:
    """여러 장을 동시에 찾아도 Pixabay 내려받기는 전체 기준으로 gap초 간격을 둔다(429 방지)."""
    with _PACE_LOCK:
        wait = _PACE_LAST[0] + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _PACE_LAST[0] = time.monotonic()


# 사진 검사 AI를 동시에 너무 많이 띄우지 않는다(장 3개 × 후보 4장 = 12개가 되면 PC가 느려짐).
_CHECKS = threading.BoundedSemaphore(6)


def find_photo(work: Path, text: str, *, scene: str = "", topic: str = "", feedback: str = "",
               exclude: Optional[set] = None, tries: int = 4, korean: bool = False,
               place: str = "", place_country: str = "") -> Optional[tuple[str, str, str]]:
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
    tried: set = set()
    pool: list = []
    # 검색어가 빗나가면 불합격 이유를 반영해 다른 검색어로 두 번 더 찾는다.
    # 그래도 없으면 같은 소재의 다른 장에서 통과했던 검색어로 아직 안 쓴 사진을 찾는다.
    reuse = list(GOOD_QUERIES.get(topic, []))[-2:] if topic else []
    setting, country = "none", ""
    # Codex 모드(korean=True): 무료 사진이 대본의 사람·나라와 맞지 않으면 오래 찾지 않고, 대본에 맞는 사진을 새로 만든다.
    rounds = 1 if korean else 2 + min(1, len(reuse))  # 너무 오래 찾지 않는다(속도)
    if korean:
        tries = 3
    for attempt in range(rounds):
        if attempt < 3:
            used = [x["query"] for x in log if x.get("query")]
            query, category, got_setting, got_country = make_query(dest, text, scene, topic, (feedback + (" · 이미 쓴 검색어(다른 말로 바꿀 것): " + ", ".join(used) if used else "")).strip(" ·"), with_setting=True)
            if attempt == 0:
                setting, country = got_setting, got_country
                # 캐러셀 전체로 정한 나라가 있으면 장마다 정한 값보다 우선한다(한국 소재의 모든 장에 한국 사람만).
                if place == "korea":
                    setting, country = "korea", ""
                elif place == "foreign" and place_country:
                    setting, country = "foreign", place_country
            log.append(dict(attempt=attempt + 1, query=query, category=category, setting=setting, country=country))
        else:
            query, category = reuse[attempt - 3]
            log.append(dict(attempt=attempt + 1, query=query, category=category, reused=True))
        if not query:
            break
        # 대본이 한국 이야기일 때만 한국 사람·한국 현장 사진을 먼저 찾는다(설명글로 미리 거름). 외국 이야기면 그 나라 사진을 앞에 둔다.
        cands = korean_first(query, k) if setting == "korea" else []
        log[-1]["korean"] = len(cands)
        words = query.split()
        # 사이트는 검색어의 모든 단어가 맞아야 결과를 준다. 결과가 적으면 뒤 단어를 하나씩 빼서 다시 찾는다.
        while words and len(cands) < tries:
            q = " ".join(words)
            if k.get("pixabay"):
                if category:
                    cands += ip.search_pixabay(q, k["pixabay"], 8, category=category)
                if len(cands) < tries:
                    cands += ip.search_pixabay(q, k["pixabay"], 8)
            if k.get("pexels"):
                cands += ip.search_pexels(q, k["pexels"], 8)
            if k.get("unsplash"):
                cands += ip.search_unsplash(q, k["unsplash"], 8)
            if len(cands) < tries:
                # 키 없이 쓸 수 있는 곳: Openverse 상업적 이용 가능 사진만(license_type=commercial)
                cands += ip.search_openverse(q, 10)
            if len(words) <= 2:
                break
            words = words[:-1]
        uniq = {}
        for c in cands:
            # 앞 시도에서 이미 본 사진은 다시 검수하지 않는다(사이트가 같은 사진을 계속 앞에 보여 줌).
            if c.url not in tried:
                uniq.setdefault(c.url, c)
        cands = list(uniq.values())
        # 사진 태그에 검색어 단어가 많이 들어간 후보부터 검수한다(카메라·지도처럼 엉뚱한 사진을 뒤로 미룬다).
        cands = order(cands, query)
        log[-1]["found"] = len(cands)
        if len(cands) < tries:
            # 결과가 적으면 다음 시도에서 더 흔한 단어로 넓혀 찾게 한다.
            feedback = f"'{query}' 검색 결과가 {len(cands)}장뿐 · 더 흔하고 넓은 영어 단어 2~3개로 바꿀 것"
        # 후보를 먼저 내려받고(사이트 간격 지킴), AI 검사는 동시에 한다. 한 장씩 차례로 검사하면 한 장에 2~3분 걸렸다.
        ready = []
        for c in cands[:tries]:
            tried.add(c.url)
            n += 1
            p = dest / f"photo_{n}.jpg"
            h = ""
            try:
                if c.source == "Pixabay":
                    _pace(1.0)  # 연달아 받으면 429로 막히므로 간격을 둔다(동시 제작 포함 전체 기준)
                ok = _download_and_validate_image(c.url, p, set(), timeout=12)
                if not ok and c.source == "Pixabay":
                    # Pixabay는 연달아 받으면 429(요청 과다)로 막는다. 잠시 쉬고 한 번 더 받는다.
                    time.sleep(3)
                    _pace(1.0)
                    ok = _download_and_validate_image(c.url, p, set(), timeout=12)
                if not ok:
                    log[-1].setdefault("rejected", []).append(dict(source=c.source, reason="내려받기 실패 또는 작은 사진"))
                    continue
                h = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
                if h in seen:
                    bad, h = "이미 쓴 사진", ""
                elif not claim(h):
                    bad, h = "다른 장이 이미 고른 사진", ""
                else:
                    bad = quality(p)
                if bad:
                    if h:
                        release(h)
                    log[-1].setdefault("rejected", []).append(dict(source=c.source, reason=str(bad)[:200]))
                    continue
                ready.append((c, p, h))
            except Exception as exc:
                if h:
                    release(h)
                log[-1].setdefault("rejected", []).append(dict(source=c.source, reason=str(exc)[:200]))

        def judge(item):
            c, p, _h = item
            with _CHECKS:
                # 한국 소재면 어느 모드든 한국 사람·한국 현장만, 외국 소재면 그 나라만 통과(모드와 상관없이 같은 기준).
                return e.check_photo(dest, 0, text, p, "", f"{c.source} · {c.url}", stock=True, korean=setting == "korea",
                                     country=country if setting == "foreign" else "")

        results = []
        if ready:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=len(ready)) as ex:
                futures = [ex.submit(judge, item) for item in ready]
                for f in futures:
                    try:
                        results.append((True, f.result()))
                    except Exception as exc:
                        results.append((False, exc))
        winner = None
        for (c, p, h), (passed, value) in zip(ready, results):
            source = f"{c.source} · {c.url}"
            if passed and winner is None:
                winner = (str(p), value, source)
                continue
            release(h)
            if not passed:
                feedback = str(value)[:200]
                log[-1].setdefault("rejected", []).append(dict(source=c.source, reason=feedback))
                pool.append((p, source, feedback))
                logging.info("무료 사진 후보 불합격: %s", value)
        if winner:
            log[-1]["used"] = winner[2]
            if topic and (query, category) not in GOOD_QUERIES.setdefault(topic, []):
                GOOD_QUERIES[topic].append((query, category))
            e.dump(dest / "무료사진검색.json", log)
            return winner
    # korean: 기준에 못 미친 사진으로 때우지 않는다(서양인 사진이 들어감). 새로 만드는 쪽으로 넘긴다.
    if setting == "korea":
        # 서양인이 보여 '한국 아님'으로 떨어진 사진은 마지막 고르기 후보에서도 뺀다.
        pool = [x for x in pool if "한국 아님" not in str(x[2])]
    picked = pick_best(dest, text, topic, pool, korea=setting == "korea") if pool and not korean else None
    if picked:
        log.append(dict(best_pick=picked[2], reason=picked[1]))
    e.dump(dest / "무료사진검색.json", log)
    return picked


def pick_best(dest: Path, text: str, topic: str, pool: list, korea: bool = False) -> Optional[tuple[str, str, str]]:
    """정보형 문장은 딱 맞는 무료 사진이 드물다. 엄격 검수에서 모두 떨어지면, 본 사진 중 배경으로 가장 무난한 한 장을 AI가 직접 보고 고른다."""
    from core import format_engine as e

    pool = [x for x in pool if Path(x[0]).exists()][:12]
    if not pool:
        return None
    got = e.ask(dest, "photo_pick", dict(
        task=("엄격 검수를 통과한 사진이 없어 마지막으로 배경 사진을 고른다. 첨부한 후보 사진을 직접 열어 보고, 문장과 소재(topic)의 배경으로 가장 무난한 한 장의 번호를 고른다. "
              "문장 내용을 그대로 보여 줄 필요는 없다. 업무·사무실·서류·노트북·일하거나 상담하는 사람·생활 현장처럼 소재 분위기와 어울리면 고른다. 인물이 크게 나와도 괜찮다(카드 글자가 위에 얹힌다). "
              "다음만 제외한다: 그림·일러스트·3D·피규어, 흰 배경 누끼, 소재와 전혀 무관한 사진(음식·카페·풍경·IT 디자인 등), 다른 분야로 오해될 사진(병원·의료, 외국 국기·관공서, 종교, 군사), 큰 글자·워터마크, 선정적이거나 불쾌한 사진. "
              + ("한국 소재이므로 사람이 보이면 한국 사람(동아시아인)이어야 한다. 서양인 등 한국 사람이 아닌 인물이 보이는 사진은 제외한다(사람 없는 사물·서류·손 사진은 괜찮다). " if korea else "")
              + "제외되지 않는 사진이 하나라도 있으면 반드시 그중 가장 나은 것을 고른다. 모두 제외 대상일 때만 index=-1. JSON만 반환."),
        script=text, topic=topic,
        candidates=[dict(index=i, file=str(x[0]), strict_check=x[2]) for i, x in enumerate(pool)],
        schema={"index": 0, "reason": "고른 이유"},
    ), [str(x[0]) for x in pool])
    try:
        i = int(got.get("index"))
    except (TypeError, ValueError):
        i = -1
    if not 0 <= i < len(pool) and korea:
        return None  # 한국 소재: 확인 안 된 사진(서양인일 수 있음)으로 때우지 않는다. 이 장은 글 카드가 된다.
    if not 0 <= i < len(pool):
        # 그래도 멈추지 않는다: 그림·피규어·전혀 다른 주제가 아닌 후보 중 검수 사유가 가장 가벼운 것을 쓴다.
        def bad(x):
            return any(w in str(x[2]) for w in ("일러스트", "피규어", "캐리커처", "그래픽", "아이콘", "음식", "동물", "선정"))
        i = pool.index(min(pool, key=bad))
        if bad(pool[i]):
            return None
        got = dict(reason="AI가 고르지 못해 검수 사유가 가장 가벼운 후보를 사용")
    path, source, _ = pool[i]
    return str(path), "배경 사진 선택 · " + str(got.get("reason") or "")[:200], source

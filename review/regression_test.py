"""3.0.7 수정 사항 오프라인 회귀 테스트.

외부 AI·휴대폰·네트워크 없이 실행한다. AI 응답과 네트워크는 가짜 함수로 바꿔 끼운다.
사용법:  python -X utf8 -B review/regression_test.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "프로그램"
sys.path.insert(0, str(APP))
sys.path.insert(0, str(HERE.parent / "배포"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

RESULTS: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    RESULTS.append((bool(ok), name))
    print(("PASS  " if ok else "FAIL  ") + name + (f" · {detail}" if detail else ""))


def korean_font() -> str:
    from core.carousel_maker import find_korean_bold_font

    found = find_korean_bold_font()
    if found:
        return found
    for cand in ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/System/Library/Fonts/AppleSDGothicNeo.ttc"):
        if Path(cand).is_file():
            return cand
    return ""


# ── 1. 대본 끝말 판정 ──────────────────────────────────────────────
def test_endings() -> None:
    from core.carousel_maker import continuing_ending, is_final_ending, is_hortative, check_carousel_rules, SlideSpec

    mid = ["유지돼도", "유지되어도", "남아 있어도", "바뀌더라도", "사라져도", "미뤄도", "봐도", "바뀌었는데도",
           "유지되므로", "유지되거나", "이직할 때", "받으면", "하고", "있지만", "했는데", "되니까", "하더니"]
    check(all(continuing_ending(w) for w in mid), "이어지는 말(~도·~므로·~거나·~ㄹ 때 포함) 인식",
          ", ".join(w for w in mid if not continuing_ending(w)))
    check(not any(continuing_ending(w) for w in ["최고", "광고", "회사에서", "고용보험"]), "명사(최고·광고)를 이어지는 말로 오판하지 않음")
    check(all(is_final_ending(w) for w in ["확인함", "유지됨", "지급했음", "대상임", "바뀜", "줄어듦", "시점임"]), "명사형 종결(함·됨·했음·임·바뀜) 인식")
    check(not any(is_final_ending(w) for w in ["보험", "중심", "시점", "지원금", "처음", "유지돼도"]), "보험·시점·지원금을 문장 끝으로 오판하지 않음")
    check(all(is_hortative(w) for w in ["확인하자", "알아두자"]) and not any(is_hortative(w) for w in ["근로자", "투자", "가입자", "기자"]),
          "'~자' 금지는 권유형만(근로자·투자 허용)")
    ok, issues = check_carousel_rules([SlideSpec(t) for t in ["표지", "가입이 유지되면", "보험료가 줄고", "혜택은 확인함", "다른 혜택은 확인함"]])
    check(any("같은 끝말" in x for x in issues), "앞 장과 같은 끝말(확인함→확인함) 차단")


# ── 2. 표지 줄바꿈·강조어 ──────────────────────────────────────────
def test_hybrid_mode(tmp: Path) -> None:
    """같이 쓰기: 글·검수는 Claude, 맞는 사진이 없을 때만 Codex가 새로 만든다(대충 맞는 사진으로 때우지 않음)."""
    import importlib, app_paths
    from core import studio_ai, comfort_reels as cr
    old_dir = app_paths.CONFIG_DIR
    saved = {k: getattr(studio_ai, k) for k in ("CHOICE", "HYBRID", "ACTIVE", "LABEL", "PHOTOS", "CAN_DRAW", "MODE")}
    try:
        app_paths.CONFIG_DIR = tmp / "hybridcfg"
        studio_ai.save("both")
        importlib.reload(studio_ai)
        check(studio_ai.HYBRID and studio_ai.ACTIVE == "claude" and studio_ai.PHOTOS and studio_ai.CAN_DRAW
              and studio_ai.MODE == "Claude + Codex 같이 쓰기",
              "같이 쓰기 모드: 글·검수는 Claude, 사진 새로 만들기는 Codex", studio_ai.MODE)
        old_exe = cr.get_codex_exe
        cr.get_codex_exe = lambda: (_ for _ in ()).throw(RuntimeError("codex 없음(시험)"))
        ok, _, err = cr._run_codex("x", tmp, image_target=tmp / "a.png")
        cr.get_codex_exe = old_exe
        check("Claude 단독" not in err, "같이 쓰기에서는 Codex 사진 만들기가 막히지 않음", err[:40])
        src = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "format_engine.py").read_text(encoding="utf8")
        check("korean=ai_session.CAN_DRAW" in src and "if ai_session.PHOTOS and not ai_session.CAN_DRAW:" in src,
              "같이 쓰기: 무료 사진은 엄격 검수만 통과한 것만, 없으면 Codex로 새로 만듦")
    finally:
        app_paths.CONFIG_DIR = old_dir
        for k, v in saved.items():
            setattr(studio_ai, k, v)


def test_restart_on_ai_change(tmp: Path) -> None:
    """제작 AI를 바꿔 저장하면 다시 시작을 묻고, 예를 누르면 프로그램을 다시 실행한다."""
    from ui import tab_settings as ts
    from core import studio_ai
    from PySide6.QtWidgets import QMessageBox
    started = []
    old = (ts.restart_app, QMessageBox.question, QMessageBox.information, studio_ai.read)
    try:
        ts.restart_app = lambda w=None: (started.append(1), True)[1]
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
        QMessageBox.information = staticmethod(lambda *a, **k: None)
        studio_ai.read = lambda: "claude" if studio_ai.ACTIVE == "codex" else "codex"
        page = ts.SettingsTab.__new__(ts.SettingsTab)
        page.save_all_settings = lambda: None
        page.provider = type("P", (), {"currentText": lambda self: "Codex 단독"})()
        ts.SettingsTab.on_save_all(page)
        check(started == [1], "제작 AI를 바꿔 저장하면 바로 다시 시작해서 적용")
    finally:
        ts.restart_app, QMessageBox.question, QMessageBox.information, studio_ai.read = old


def test_korean_photos(tmp: Path) -> None:
    """Codex 모드: 무료 사진은 한 번만 찾고, 서양인 사진으로 때우지 않고, 새로 만드는 사진은 한국 사람·한국 배경."""
    from core import stock_video as sv, format_engine as fe, image_pipeline as ip
    calls = []
    old = (sv.make_query, sv.keys, ip.search_openverse, fe.ask)
    try:
        sv.make_query = lambda *a, **k: (calls.append(1), ("office worker", None, "korea", ""))[1]
        sv.keys = lambda: {}
        ip.search_openverse = lambda q, n=10: []
        sv.find_photo(tmp / "kp1", "문장", topic="t", korean=True)
        once = len(calls)
        calls.clear()
        sv.find_photo(tmp / "kp2", "문장", topic="t2", korean=False)
        check(once == 1 and len(calls) == 2, "Codex 모드는 무료 사진을 한 번만 찾고 없으면 바로 새로 만듦 · Claude 모드도 2번까지만 찾음(속도)", f"{once} / {len(calls)}")
        seen = {}
        def fake(work, stage, data, files=None):
            seen["task"] = data.get("task", "")
            return dict(inspected=True, match=True, reason="ok")
        fe.ask = fake
        from PIL import Image
        img = tmp / "kp.jpg"
        Image.new("RGB", (400, 500), (90, 90, 90)).save(img)
        fe.check_photo(tmp, 0, "문장", img, stock=True, korean=True)
        check("한국 사람" in seen["task"] and "한국 아님" in seen["task"], "무료 사진 검수에 '사람이 보이면 한국 사람·한국 현장' 기준 추가")
    finally:
        sv.make_query, sv.keys, ip.search_openverse, fe.ask = old
    # 실제 사진: korean으로 먼저 찾고, 설명에 한국이 적힌 사진만 남겨 맨 앞에서 검수
    C = ip.Cand
    old2 = (ip.search_pexels, ip.search_unsplash, ip.search_pixabay)
    try:
        asked = []
        ip.search_pexels = lambda q, key, n=8, timeout=10: (asked.append(("pexels", q)), [C("Pexels", "u1", "Man in suit at office"), C("Pexels", "u2", "Korean woman working on laptop in office")])[1]
        ip.search_unsplash = lambda q, key, n=8, timeout=10: (asked.append(("unsplash", q)), [C("Unsplash", "u3", "people walking in Seoul street")])[1]
        ip.search_pixabay = lambda q, key, n=8, timeout=10, category="": (asked.append(("pixabay", q)), [C("Pixabay", "u4", "korean, business, woman")])[1]
        got = sv.korean_first("office worker laptop", {"pexels": "a", "unsplash": "b", "pixabay": "c"})
        check([c.url for c in got] == ["u2", "u3", "u4"] and asked[0] == ("pexels", "korean office worker laptop") and any(s == "unsplash" for s, _ in asked),
              "실제 사진: 'korean'으로 먼저 찾고 설명에 한국이 적힌 사진만 남김(서양인 사진은 내려받기 전에 거름) · Unsplash도 사용", str([c.url for c in got]))
        mixed = sv.order([C("Pexels", "w", "office worker laptop"), C("Pixabay", "k", "korean, office")], "office worker laptop")
        check(mixed[0].url == "k", "한국 사진을 다른 사진보다 먼저 검수")
    finally:
        ip.search_pexels, ip.search_unsplash, ip.search_pixabay = old2
    src = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "format_engine.py").read_text(encoding="utf8")
    check(fe.place({"setting": "korea"}).startswith(". Set in South Korea") and "Japan" in fe.place({"setting": "foreign", "country": "Japan"})
          and fe.place({"setting": "none"}) == "" and "korean=ai_session.CAN_DRAW" in src,
          "새로 만드는 사진의 인물·배경은 대본 근거로(한국 이야기=한국, 외국 이야기=그 나라, 아니면 지정 안 함)")
    calls2 = []
    old3 = (sv.make_query, sv.keys, sv.korean_first, ip.search_openverse)
    try:
        sv.keys = lambda: {"pexels": "a"}
        sv.korean_first = lambda q, k: (calls2.append(q), [])[1]
        ip.search_openverse = lambda q, n=10: []
        old_px = ip.search_pexels
        ip.search_pexels = lambda *a, **k: []
        for setting in ("foreign", "korea"):
            sv.make_query = lambda *a, s=setting, **k: ("office worker", None, s, "Japan" if s == "foreign" else "")
            sv.find_photo(tmp / ("kp_" + setting), "문장", topic="t_" + setting)
        ip.search_pexels = old_px
        check(len(calls2) == 2, "외국 이야기에는 한국 사람 사진을 먼저 찾지 않음 · 한국 이야기는 매번 한국 사진부터(Claude 모드 포함)", str(len(calls2)))
    finally:
        sv.make_query, sv.keys, sv.korean_first, ip.search_openverse = old3


def test_parallel_photos(tmp: Path) -> None:
    """사진을 3장씩 동시에 찾고, 겹친 사진은 뒤 장만 다시 찾는다. 내려받기 간격은 전체 기준."""
    import threading, time
    from core import four_pack as fp, stock_video as sv
    from PIL import Image
    pics = []
    for n in range(3):
        p = tmp / f"pp{n}.png"
        Image.new("RGB", (40, 40), (n * 60, 10, 10)).save(p)
        pics.append(str(p))
    rows = [dict(text=str(k)) for k in range(5)]
    live, peak, calls = [0], [0], []
    lock = threading.Lock()
    def make_image(j, feedback=""):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
        time.sleep(0.2)
        calls.append((j, feedback))
        # 처음엔 2·3·4장이 앞 장과 같은 사진 → 그 장들만 다시 찾아야 함
        rows[j]["image"] = pics[2] if feedback else pics[0 if j in (1, 3) else min(j, 1)]
        with lock:
            live[0] -= 1
        return True
    rows[0]["image"] = pics[1]
    fp.make_parallel(make_image, rows, [1, 2, 3, 4], lambda m: None)
    again = [j for j, f in calls if f]
    check(peak[0] == fp.WORKERS and sorted(again) == [2, 3, 4],
          "사진 찾기 3장씩 동시에 · 겹친 사진은 뒤 장만 다시", f"동시 {peak[0]} · 재검색 {again}")
    from core import format_engine as fe2
    saved_ask = fe2.ask
    fe2.ask = lambda *a, **k: {"index": -1, "reason": "모두 제외"}
    try:
        pool = [(pics[0], "a", "검수 불합격 · 캐리커처 피규어"), (pics[2], "c", "검수 불합격 · 서류에 영어 글자")]
        got = sv.pick_best(tmp, "문장", "소재", pool)
        only_bad = sv.pick_best(tmp, "문장", "소재", pool[:1])
    finally:
        fe2.ask = saved_ask
    check(got and got[0] == pics[2] and only_bad is None,
          "AI가 하나도 못 고르면 가장 가벼운 사유의 사진을 써서 멈추지 않음(그림·피규어만 있으면 쓰지 않음)", str(got)[:60])
    sv.reset_claims()
    check(sv.claim("abc") and not sv.claim("abc") and (sv.release("abc") or sv.claim("abc")),
          "동시에 찾을 때 다른 장이 잡은 사진은 건너뜀(떨어지면 다시 풀어 줌)")
    sv.reset_claims()
    t = time.monotonic()
    ts = []
    def hit():
        sv._pace(0.2)
        ts.append(time.monotonic())
    th = [threading.Thread(target=hit) for _ in range(3)]
    [x.start() for x in th]
    [x.join() for x in th]
    ts.sort()
    check(all(b - a >= 0.19 for a, b in zip(ts, ts[1:])), "동시에 찾아도 Pixabay 내려받기 간격은 전체 기준으로 유지",
          " ".join(f"{x - t:.2f}" for x in ts))


def test_soft_style() -> None:
    """같은 낱말로 시작하는 장: 수정 중에는 고치게 하고, 마지막 수정에서만 멈추지 않고 넘어간다."""
    from core import carousel_policy as cp
    from core import carousel_maker as cm
    font = korean_font()
    if not font:
        check(False, "한국어 글꼴 없음 · 테스트 건너뜀")
        return
    cm.find_korean_bold_font = lambda: font
    rows = json.loads((HERE / "example.json").read_text("utf8"))
    r = [dict(x) for x in rows]
    first = r[1]["text"].split()[0]
    r[2]["text"] = first + " " + r[2]["text"]
    cp.fit_lines(r)
    try:
        cp.blocks(r, 12)
        strict = ""
    except ValueError as exc:
        strict = str(exc)
    try:
        cp.blocks(r, 12, soft=True)
        soft = "ok"
    except ValueError as exc:
        soft = str(exc)
    check("같은 낱말" in strict and "같은 낱말" not in soft, "같은 낱말 시작: 수정 중엔 지적, 마지막엔 멈추지 않음", f"{strict[:40]} | {soft[:40]}")
    old = [dict(text="가"), dict(text="나"), dict(text="다")]
    got = cp.keep_locked([dict(text="A"), dict(text="B"), dict(text="C")], dict(rows=old, locked=[0, 2]))
    check([x["text"] for x in got] == ["가", "B", "다"], "AI가 고치지 말라는 장을 바꾸면 멈추지 않고 이전 문장으로 되돌림")
    k = [dict(text="①근기법 제60조: 1년 80%\n이상 출근하면 15일 휴가가 생기는데", keyword="유급휴가"), dict(text="퇴사하면 연차 남은 거", keyword="연차")]
    cp.fix_keywords(k)
    check([x["keyword"] for x in k] == ["휴가", "연차"], "강조어가 문장에 없으면 문장 속 비슷한 낱말로 자동 교체", str([x["keyword"] for x in k]))


def test_cover_keyword() -> None:
    from core import carousel_policy as cp
    from core import carousel_maker as cm

    font = korean_font()
    if not font:
        check(False, "한국어 글꼴 없음 · 표지 테스트 건너뜀")
        return
    cm.find_korean_bold_font = lambda: font
    rows = json.loads((HERE / "example.json").read_text("utf8"))
    for kw, expect in (("가입 자격을", "강조어 누락"), ("자격", None)):
        r = [dict(x) for x in rows]
        r[0]["keyword"] = kw
        r[0]["text"] = "고용보험 기준이 바뀌면 기존 가입 자격은 언제까지 유지될까?"
        cp.fit_lines(r)
        try:
            cp.blocks(r, 12)
            got = None
        except ValueError as exc:
            got = str(exc)
        if expect:
            check(bool(got) and expect in got, f"표지 강조어 '{kw}'가 문장에 없으면 '강조어 누락'으로 알림", (got or "")[:40])
        else:
            check(got is None and len(r[0]["text"].splitlines()) == 3, "표지를 3줄로 자동 배치", " / ".join(r[0]["text"].splitlines()))


# ── 3. 사진 품질(검은 화면·로고 화면) ─────────────────────────────
def test_quality(tmp: Path) -> None:
    import numpy as np
    from PIL import Image, ImageDraw
    from core.card_check import quality

    Image.new("RGB", (1280, 720), "black").save(tmp / "black.jpg")
    Image.fromarray((np.random.rand(720, 1280, 3) * 25).astype("uint8")).save(tmp / "dark.jpg")
    im = Image.new("RGB", (1280, 720), (5, 5, 5))
    ImageDraw.Draw(im).rectangle((560, 260, 720, 420), fill=(230, 30, 30))
    im.save(tmp / "logo.jpg")
    rng = np.random.default_rng(1)
    scene = (rng.random((720, 1280, 3)) * 255).astype("uint8")
    Image.fromarray(scene).save(tmp / "scene.jpg")
    rejected = [n for n in ("black", "dark", "logo") if quality(tmp / f"{n}.jpg")]
    check(rejected == ["black", "dark", "logo"], "검은 화면·어두운 화면·로고 화면 거름", ",".join(rejected))
    check(quality(tmp / "scene.jpg") == "", "일반 장면은 통과")


# ── 4. 방송 검색어 ─────────────────────────────────────────────────
def test_broadcast_query() -> None:
    import re

    src = (APP / "core" / "broadcast_frames.py").read_text("utf8")
    check("[가-힣A-Za-z0-9]+" in src and "eq(n\\,0)" not in src and "'-ss','3'" in src,
          "방송 검색어에 영어 이름 유지 · 0번 프레임 제외 · 앞 3초 건너뜀")
    words = [w for w in re.findall("[가-힣A-Za-z0-9]+", "BTS 진 shorts 월드투어") if w.casefold() not in ("shorts", "short", "live", "vlog", "뉴스")]
    check(" ".join(words) == "BTS 진 월드투어", "검색어에서 shorts 제거", " ".join(words))


# ── 5. 다른 기사로 바뀌치기 방지 ─────────────────────────────────
def test_article_swap() -> None:
    from core import article_context as ac
    from core import topic_recommender as tr

    title = "국민연금 수령액 내년부터 이렇게 달라진다"
    loose = "<html><body>" + "오늘 소식 " * 30 + "국민연금 공단 직원 체육대회가 열렸다. 내년부터 행사를 늘린다. " + "기타 " * 40 + "</body></html>"
    strong = "<html><body>" + "국민연금 수령액이 내년부터 이렇게 달라진다. 수령액 계산 방식이 바뀐다. " * 6 + "</body></html>"
    pages = {"https://a.example/loose": loose.encode(), "https://b.example/strong": strong.encode()}

    def fake_get(url, **_):
        if url in pages:
            return pages[url], url
        raise OSError("없음")

    ac.media._http_get_bytes = fake_get
    tr._fetch_google_news_rss = lambda feed, timeout=5, limit=4: [{"link": "https://a.example/loose"}]
    got = ac.collect(title, "https://orig.example/missing")
    check(got is None, "제목 낱말 2개만 겹치는 다른 기사는 원문으로 쓰지 않음")
    tr._fetch_google_news_rss = lambda feed, timeout=5, limit=4: [{"link": "https://a.example/loose"}, {"link": "https://b.example/strong"}]
    got = ac.collect(title, "https://orig.example/missing")
    check(bool(got) and got["url"] == "https://b.example/strong", "같은 소식의 기사는 정상 선택")


# ── 6. Claude 사진 검색이 소재 제목·원문 링크를 쓰는지 ──────────
def test_photo_query(tmp: Path) -> None:
    from core import format_engine as e
    from core import image_pipeline as ip
    from core import studio_ai

    seen = {}

    def fake_select(topic_title, slides, out_dir, **kw):
        seen.update(topic_title=topic_title, source_link=kw.get("source_link"))
        return {}

    old = (studio_ai.PHOTOS, e.ai_session.PHOTOS, ip.select_images_for_slides)
    draw = e.ai_session.CAN_DRAW
    e.ai_session.PHOTOS = True
    e.ai_session.CAN_DRAW = False  # Claude 단독
    ip.select_images_for_slides = fake_select
    try:
        e._picture_once(tmp, 1, dict(text="그런데 지원금이 줄어들면", person="", source_title="고용보험 기준 변경", source_url="https://news.example/a"), "", "")
    except ValueError:
        pass
    finally:
        e.ai_session.PHOTOS = old[1]
        e.ai_session.CAN_DRAW = draw
        ip.select_images_for_slides = old[2]
    check(seen.get("topic_title") == "고용보험 기준 변경" and seen.get("source_link") == "https://news.example/a",
          "사진 검색은 대본 한 줄이 아니라 소재 제목·원문 링크로", str(seen))


# ── 7. 모든 형식이 실제 사진(실사)을 먼저 찾는지 ─────────────────
def test_real_photo_first(tmp: Path) -> None:
    import inspect
    from PIL import Image
    from core import format_engine as e
    from core import image_pipeline as ip
    from core import carousel_policy as cp

    src = inspect.getsource(cp)
    check(not (APP / "core" / "illustration.py").exists() and "illustration" not in src,
          "그림·도식 경로 제거 (정보형도 실사 사용)")
    check("cid=='04' or all(" not in inspect.getsource(cp.prepare), "정보형(04)도 소재 기사 사진을 먼저 모음")

    photo = tmp / "real.jpg"
    rng = __import__("numpy").random.default_rng(3)
    Image.fromarray((rng.random((900, 1080, 3)) * 255).astype("uint8")).save(photo)
    calls = []

    def fake_select(topic_title, slides, out_dir, **kw):
        calls.append(topic_title)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "verified_images.json").write_text(json.dumps({str(photo.resolve()): {"evidence": "기사 사진"}}), "utf8")
        return {0: (str(photo), "https://news.example/p.jpg")}

    old = (e.ai_session.PHOTOS, ip.select_images_for_slides, ip.is_verified_image, e.check_photo)
    ip.select_images_for_slides = fake_select
    ip.is_verified_image = lambda *a, **k: True
    e.check_photo = lambda *a, **k: "실제 사진 일치"
    try:
        for photos_mode, label in ((True, "Claude"), (False, "Codex")):
            e.ai_session.PHOTOS = photos_mode
            for i, name in ((0, "릴스"), (1, "캐러셀")):
                calls.clear()
                path, _, ev = e._picture_once(tmp, i, dict(text="실업급여 신청은 고용센터에서", person="", source_title="고용보험 기준 변경"), "", "")
                check(calls == ["고용보험 기준 변경"] and path == str(photo) and ev == "기사 사진",
                      f"{label} 모드 {name}: 소재 제목으로 찾은 실제 사진 사용 (이미지 생성 안 함)")
    finally:
        e.ai_session.PHOTOS, ip.select_images_for_slides, ip.is_verified_image, e.check_photo = old
    fsrc = inspect.getsource(e._picture_once)
    check("photorealistic editorial photograph (real-world" in fsrc and "original photograph or illustration" not in fsrc,
          "실제 사진이 없어 새로 만들 때도 실사만 (그림·도식 금지)")
    import core.four_pack as fp
    check("row.setdefault('source_title',head)" in inspect.getsource(fp.make_one), "릴스·단일·스토리도 소재 제목·원문 링크로 사진 검색")


# ── 8. 생성 이미지 검수 지시 ─────────────────────────────────────
def test_generated_check(tmp: Path) -> None:
    from PIL import Image
    from core import format_engine as e

    p = tmp / "g.png"
    Image.new("RGB", (400, 400), "white").save(p)
    seen = {}

    def fake_ask(work, stage, payload, images=None):
        seen.update(payload)
        return {"inspected": True, "match": True, "reason": "ok"}

    old = e.ask
    e.ask = fake_ask
    try:
        e.check_photo(tmp, 1, "고용보험 자격은 유지됨", p, scene="방패와 체크 표시")
    finally:
        e.ask = old
    check("표기나 사진 설명이 없다는 이유만으로 불합격하지 않는다" in seen.get("task", "") and seen.get("scene"),
          "글자 없는 생성 이미지를 '표기 없음'으로 불합격시키지 않도록 검수 지시")


# ── 9. 자동 업데이트 무결성 ────────────────────────────────────────
def test_updater(tmp: Path) -> None:
    from core import updater as u

    payload = b"X" * 1000
    good = hashlib.sha256(payload).hexdigest()

    class R(io.BytesIO):
        def __init__(self, b, h=None):
            super().__init__(b)
            self.headers = h or {}

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    sent = []

    def opener(sums, clen=None):
        def op(req, timeout=0):
            sent.append(req.headers.get("Authorization"))
            if "SHA256" in req.full_url:
                return R(sums.encode())
            return R(payload, {"Content-Length": str(clen if clen is not None else len(payload))})
        return op

    def res(name="setup.exe", sha="https://github.com/o/r/releases/download/v/SHA256SUMS.txt", url="https://github.com/o/r/releases/download/v/setup.exe"):
        return u.UpdateCheckResult(ok=True, has_update=True, current_version="1", latest_version="2", asset_url=url, asset_name=name, sha256_url=sha)

    cases = [
        ("이름·해시 일치", f"{good}  setup.exe", res(), True),
        ("GitHub가 한글 파일명을 바꿔도 해시로 확인", f"{good}  인스타_설치.exe", res(name="default.exe"), True),
        ("해시 불일치 → 설치 안 함", f"{'0' * 64}  setup.exe", res(), False),
        ("SHA256SUMS 없음 → 설치 안 함", "", res(sha=""), False),
        ("http 주소 → 거부", f"{good}  a.exe", res(url="http://x.example/a.exe"), False),
    ]
    for name, sums, r, expect in cases:
        u._OPENER.open = opener(sums)
        got, _, msg = u.download_and_verify(r, dest_dir=tmp, token="ghp_test")
        check(got == expect, "업데이트: " + name, msg)
    u._OPENER.open = opener(f"{good}  a.exe", clen=5000)
    got, _, _ = u.download_and_verify(res(name="a.exe"), dest_dir=tmp)
    check(not got, "업데이트: 다운로드 중간 끊김 → 설치 안 함")
    check(not any(sent), "업데이트: 다운로드 서버로 GitHub 토큰 보내지 않음")
    check(u._clean_token("여기에_입력") == "", "설정 예시값('여기에_입력')을 토큰으로 쓰지 않음")


# ── 10. 설치기·제거기 ─────────────────────────────────────────────
def test_installer(tmp: Path) -> None:
    import installer_app as ia

    check(ia.safe_install_dir(tmp).name == "InstaAutoStudio", "아무 폴더를 골라도 전용 하위 폴더에 설치")
    (tmp / "old").mkdir()
    (tmp / "old" / ia.EXE_NAME).write_text("")
    check(ia.safe_install_dir(tmp / "old") == tmp / "old", "이미 설치된 위치는 업데이트 때 그대로 사용")
    d = tmp / "InstaAutoStudio"
    d.mkdir()
    bat = ia._write_uninstaller_bat(d, Path("d.lnk"), Path("s.lnk")).read_text("utf8")
    check("_internal" in bat and f'rmdir /S /Q ""{d}""' not in bat, "제거하기는 프로그램 파일만 지우고 설정·결과물 보존")


# ── 11. 예약·설정 저장 ───────────────────────────────────────────
def test_schedule_and_storage(tmp: Path) -> None:
    from core.scheduler_manager import compute_jittered_time
    from core import storage

    wrong = [t for _ in range(2000) for b in ("00:02", "23:58") for t in [compute_jittered_time(b, 10)]
             if (b == "00:02" and t > "12") or (b == "23:58" and t < "12")]
    check(not wrong, "예약 시각이 자정을 넘어 하루 밀리지 않음", str(wrong[:2]))
    p = tmp / "s.json"
    storage.save_json(p, {"a": 1})
    check(storage.load_json(p, {}) == {"a": 1} and not list(tmp.glob("s.json.*.tmp")), "설정 파일 원자적 저장")


# ── 12. 화면 배치: 메뉴가 작업 순서대로 묶이고 모든 페이지로 이동되는지 ──
def test_layout() -> None:
    from PySide6.QtWidgets import QApplication, QLabel
    import main as app_main

    app = QApplication.instance() or QApplication([])
    w = app_main.InstaAutoStudioMainWindow()
    labels = [b.text().split()[-1] for b in w._nav_buttons.values()]
    check(labels == ["만들기", "완성본", "올리기", "설정"], "왼쪽 메뉴는 만들기 · 완성본 · 올리기 · 설정 네 개뿐", " / ".join(labels))
    check(w.stack.currentWidget() is w._page_map["content"], "켜면 홈 없이 바로 만들기 화면")
    moved = []
    for key in w._nav_buttons:
        w.navigate_to(key)
        if w.stack.currentWidget() is not w._page_map[key] or not w._nav_buttons[key].isChecked():
            moved.append(key)
    check(not moved, "메뉴 4개 모두 해당 화면으로 이동", ",".join(moved))
    w.navigate_to("scheduler")
    ok1 = w.stack.currentWidget() is w.publish_page and w.publish_page.tabs.currentWidget() is w.tab_scheduler
    w.navigate_to("cookie")
    ok2 = w.stack.currentWidget() is w.setup_page and w.setup_page.tabs.currentWidget() is w.tab_cookie and w._nav_buttons["settings"].isChecked()
    w.navigate_to(w.tab_upload)
    ok3 = w.publish_page.tabs.currentWidget() is w.tab_upload
    w.navigate_to("devices")
    ok4 = w.publish_page.tabs.currentWidget() is w.tab_devices
    check(ok1 and ok2 and ok3 and ok4, "예전 화면 이름(예약·쿠키·업로드·폰 연결)으로 불러도 새 화면의 해당 탭으로 이동")
    w._nav_buttons["upload"].click()
    ps = w.publish_simple
    check(w.publish_page.tabs.currentWidget() is ps and w._nav_buttons["upload"].isChecked(),
          "📱 올리기 메뉴를 누르면 ① 폰 연결 ② 완성본 ③ 올리기 한 화면이 먼저 나옴")
    # 완성본 하나를 만들어 [올리러 가기]로 넘기면 ②에 그 폴더가 들어가고 설명글이 채워진다.
    import tempfile as _tf
    from PySide6.QtGui import QImage as _QI
    done = Path(_tf.mkdtemp()) / "테스트_완성본"
    done.mkdir()
    _img = _QI(40, 40, _QI.Format.Format_RGB32); _img.fill(0x4F46E5); _img.save(str(done / "01.jpg"))
    _img.save(str(done / "02.jpg"))
    (done / "caption.txt").write_text("저장해 두세요 #꿀팁", encoding="utf8")
    w.navigate_to("library")
    w._on_go_upload_with_folder(str(done))
    check(w.publish_page.tabs.currentWidget() is ps and ps.cmb_folder.currentData() == str(done)
          and ps.ed_caption.toPlainText() == "저장해 두세요 #꿀팁" and "카드 2장" in ps.lbl_folder.text(),
          "[올리러 가기] → 올리기 화면 ②에 그 완성본 · 설명글 자동 입력", ps.lbl_folder.text())
    started = []
    up = w.tab_upload
    old = up.on_start_upload
    up.on_start_upload = lambda: started.append([(j.folder_path, j.caption, j.dry_run, j.practice_before_share) for j in up.jobs])
    ps.chk_practice.setChecked(True)
    ps.on_go()
    up.on_start_upload = old
    check(started and started[0] == [(done, "저장해 두세요 #꿀팁", True, True)],
          "[폰으로 보내서 올리기] 한 번에 대기열 추가 + 시작 (연습 · 마지막 공유는 폰에서)", str(started)[:120])
    up.on_clear_queue()
    # 캐러셀 전문 버전: 릴스·4종 화면과 버튼이 없어야 한다.
    from PySide6.QtWidgets import QPushButton
    visible = [b.text() for b in w.findChildren(QPushButton) if not b.isHidden()]
    check("reels" not in w._page_map and "formats" not in w._page_map and not any("4종" in t or "릴스" in t for t in visible),
          "릴스 · 한 소재로 4종 화면과 버튼 없음", ",".join(t for t in visible if "4종" in t or "릴스" in t))
    simple = w.tab_content.simple
    check("kalcopy" not in w._page_map and len(simple.saved_buttons) == 3 and simple.link is not None and simple.auto_card is not None,
          "칼카피 탭 없이 ② 모양 고르기 화면에 [자동] · [채널 링크] · [저장한 모양] 세 가지 카드")
    # 소재 골라 만들기: 만들기를 누르면 진행 중 표시(움직이는 막대 + 진행 시간)
    import time as _t, types
    from ui.simple_studio import SimpleStudio
    studios = w.findChildren(SimpleStudio)
    if studios:
        s = studios[0]
        fake = types.SimpleNamespace(message="AI 초안 작성", plan=types.SimpleNamespace(text="실업급여 계산 기준일"), started=_t.monotonic() - 65)
        s.jobs[s.active] = fake
        s.tick()
        shown = s.state.text()
        check("진행 중" in shown and "⏱ 1분 05초" in shown and "AI 초안 작성" in shown and not s.busy.isHidden() and s.clock is not None,
              "만들기 진행 중 표시: 움직이는 막대 · 진행 시간 · 현재 단계", shown[:60])
        s.jobs.clear()
        s.tick()
        check(s.busy.isHidden() and not s.clock.isActive(), "작업이 끝나면 진행 막대 숨김")
        check(s.active == 1 and all(b.isHidden() for k, b in enumerate(s.tabs) if k != 1) and not s.tabs[1].isHidden(),
              "만들기 화면은 캐러셀만 (릴스·단일·스토리 칸 숨김)")
        # 4단계 화면: 소재 고르기 → 디자인 → 제작 → 완성, 고르면 자동으로 넘어감
        s.goto(0)
        check(s.steps.count() == 4 and "① 소재 고르기" in s.crumb.text() and "② 모양 고르기" in s.crumb.text(),
              "만들기 화면이 ① 소재 고르기 ② 모양 고르기 ③ 만들기 ④ 완성", str(s.steps.count()))
        hidden_extra = [b for b in (s.pin, s.edit, s.preview) if b.isVisibleTo(s)]
        check(not hidden_extra, "복잡한 버튼(계정 기준·설정 바꾸기·첫 장 미리보기)은 [세부 설정] 안에 접어 둠")
        s.custom = None
        s.list.setCurrentCell(-1, 0)
        s.goto(2)
        check(s.steps.currentIndex() == 0, "소재를 고르지 않으면 다음 단계로 못 넘어감")
        s.script.setPlainText("주휴수당, 아르바이트도 받을까?\n근로기준법 제55조에 따라 1주 15시간 이상 일하면 주휴수당을 받을 수 있습니다.")
        s.use_script()
        check(s.steps.currentIndex() == 1 and s.current() is s.custom and s.current().title.startswith("주휴수당"),
              "대본을 넣고 [다음] → 디자인 단계로 자동 이동 · 대본을 소재로 사용")
        s.choose_auto()
        check(s.steps.currentIndex() == 2 and "주휴수당" in s.head.text() and "자동으로 고른 모양" in s.detail.text(),
              "[자동으로 골라 주세요]를 누르면 바로 만들기 화면으로 이동", s.head.text()[:40])
        s.goto(3)
        check(s.steps.currentIndex() == 2, "완성본이 없으면 완성 단계로 가지 않음")
        s.goto(0);s.custom = None
        asked = []
        old_run = s.panel.run_search
        s.panel.run_search = lambda q: asked.append(q)
        s.script.setPlainText("에스파\n플레이리스트")
        s.use_script()
        s.panel.run_search = old_run
        check(asked == ["에스파 플레이리스트"] and s.custom is None and s.steps.currentIndex() == 0,
              "대본 칸에 짧은 주제만 적으면 막지 않고 그 주제로 새 소재를 검색", str(asked))
        import types as _ty
        s.filter.setCurrentText("연예인")
        s.panel._is_search_mode = True
        song = _ty.SimpleNamespace(title="에스파 신곡 플레이리스트 반응", source="유튜브 영상 (채널)", source_link="", cmd_id="02",
                                   is_my_topic=False, mode_label="유튜브 재가공", duplicate_status="중복 없음")
        old_cls = s.classify
        s.classify = lambda: None
        s.receive(_ty.SimpleNamespace(items=[song]))
        s.classify = old_cls
        s.panel._is_search_mode = False
        check(any(t.title == song.title for t in s.rows) and s.filter.currentIndex() == 0,
              "검색 결과(노래·플레이리스트 등)가 분야 칸(연예인) 때문에 숨지 않음", str(len(s.rows)))
        from core import kalcopy_channels as _kc
        check(_kc.clean_account("https://www.instagram.com/share/EatIMqSok") == "" and _kc.clean_account("@money_note_kr") == "money_note_kr"
              and _kc.clean_account("https://www.instagram.com/money_note_kr/") == "money_note_kr",
              "계정 칸에 게시물 링크를 넣으면 이름표에 링크가 찍히지 않음 (프로필 주소는 아이디만)")
        s.link.clear();s.account.setText("https://www.instagram.com/share/EatIMqSok");s.save_account()
        check(s.account.text() == "" and "instagram.com/share" in s.link.text() and "링크 칸" in s.link_state.text(),
              "계정 칸의 링크는 링크 칸으로 옮기고 안내", s.link_state.text()[:40])
        s.link.clear()
        s.link.setText("인스타")
        s.analyze_link()
        check(s.design_job is None and "링크" in s.link_state.text(), "링크가 아니면 분석하지 않고 쉬운 말로 안내")
    else:
        check(False, "소재 골라 만들기 화면 찾기")
    from ui.simple_pages import finished_folders
    check(isinstance(finished_folders(), list) and w.library_page.scroll.widget() is not None, "완성본 화면: 만든 캐러셀 목록")
    w.close()
    app.processEvents()


# ── 13. 릴스 실제 영상 (무료 영상 · 허락된 채널 · 위로 릴스) ─────────
def _test_video(path: Path, seconds: int = 6, size: str = "1080x1920") -> Path:
    import subprocess
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30", "-t", str(seconds),
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", str(path)], check=True)
    return path


def test_real_video(tmp: Path) -> None:
    import shutil as _sh
    if not _sh.which("ffmpeg"):
        check(False, "ffmpeg 없음 · 영상 테스트 건너뜀")
        return
    from core import stock_video as sv, format_engine as e, image_pipeline as ip, media_fetcher as mf
    from core import broadcast_frames as bf, carousel_policy as cp

    video = _test_video(tmp / "src.mp4")
    data = video.read_bytes()
    answers = {"query": "job center counter", "generic_ok": True}
    saved = (sv.keys, ip._get_json, mf._http_get_bytes, e.ask, e.check_photo, ip.stock_keys, cp.profile, e.ai_session.PHOTOS)
    try:
        ip.stock_keys = lambda: {"pexels": "여기에_입력", "unsplash": "", "pixabay": ""}
        check(not sv.available(), "무료 영상 키가 예시값이면 검색하지 않음")
        sv.keys = lambda: {"pexels": "k"}
        ip._get_json = lambda url, headers=None, timeout=12: {"videos": [{"duration": 6, "url": "https://www.pexels.com/video/1", "user": {"name": "촬영자"},
                                                                          "video_files": [{"file_type": "video/mp4", "link": "https://videos.pexels.com/a.mp4", "width": 1080, "height": 1920}]}]}
        mf._http_get_bytes = lambda url, timeout=6, max_bytes=0, **k: (data, url)
        e.ask = lambda work, stage, payload, images=None: dict(answers) if stage == "video_query" else {"numbers": [1, 0]}
        e.check_photo = lambda *a, **k: "영상 장면 일치"
        got = sv.find_clip(tmp, "실업급여 신청은 고용센터에서", 4.0)
        check(bool(got) and got[0].endswith(".mp4") and "Pexels" in got[2] and "촬영자" in got[2], "컷 문장에 맞는 무료 실제 영상 사용 (출처·촬영자 기록)", str(got and got[2]))
        answers["generic_ok"] = False
        check(sv.find_clip(tmp, "BESTie 멤버가 무대에서", 4.0) is None, "특정 인물·행사 장면은 일반 영상으로 대신하지 않음")
        answers["generic_ok"] = True
        for mode in (True, False):
            e.ai_session.PHOTOS = mode
            path, _, ev = e._picture_once(tmp, 0, dict(text="실업급여 신청은 고용센터에서", person="", seconds=4, source_title="고용보험"), "", "")
            check(path.endswith(".mp4") and "Pexels" in ev, f"{'Claude' if mode else 'Codex'} 모드 릴스 컷: 실제 영상이 사진보다 먼저")

        # 허락받은 채널
        cp.profile = lambda: {"channels": ["소속사채널", "@MusicShow"]}
        check(bf.allowed() == {"@소속사채널", "@musicshow"}, "등록한 허락 채널만 사용")
        cp.profile = lambda: {}
        check(bf.allowed() == bf.HANDLES, "채널을 비우면 기본 뉴스 채널")
        wide = _test_video(tmp / "news.mp4", 20, "1920x1080")
        old_videos = bf._videos
        bf._videos = lambda dest, title, limit=6: iter([(0, wide, "https://www.youtube.com/watch?v=abcdefghijk", "@musicshow")])
        rows = [dict(text="첫 무대를 보면", image="", cast=""), dict(text="다음 무대", image="", cast="")]
        try:
            bf.collect_clips(tmp, rows, "BESTie 첫 무대", 4.0)
        finally:
            bf._videos = old_videos
        ok = rows[0].get("clip") and abs(e.duration(rows[0]["clip"]) - 4.3) < 0.3 and "&t=" in rows[0]["clip_url"] and not rows[1].get("clip")
        check(bool(ok), "허락 채널 영상에서 컷에 맞는 구간을 4초로 잘라 씀 (출처 주소·시간 기록)")
        e.ai_session.PHOTOS = True
        path, _, ev = e._picture_once(tmp, 0, dict(rows[0], person=""), "", "")
        check(path == rows[0]["clip"] and "youtube.com" in ev, "잘라 둔 방송 구간을 문장과 대조 후 릴스 컷으로 사용")

        # 네 가지 형식 릴스 내보내기: 영상 컷이 실제 영상으로 들어가는지
        if not Path(os.environ.get("WINDIR", "C:/Windows"), "Fonts", "malgunbd.ttf").is_file() and korean_font():
            fonts = tmp / "win" / "Fonts"  # 리눅스 테스트 환경용 글꼴 연결(윈도우·맥은 기본 글꼴 사용)
            fonts.mkdir(parents=True)
            (fonts / "malgunbd.ttf").symlink_to(korean_font())
            os.environ["WINDIR"] = str(tmp / "win")
        cut = dict(text="실업급여 신청은 고용센터에서", person="", image=got[0], seconds=4, audio="")
        out = e.export(tmp, 0, [cut, cut], "캡션", "")
        check((out / "reels.mp4").is_file() and abs(e.duration(out / "reels.mp4") - 8) < 0.3, "릴스 MP4에 실제 영상 컷이 그대로 들어감")
    finally:
        sv.keys, ip._get_json, mf._http_get_bytes, e.ask, e.check_photo, ip.stock_keys, cp.profile, e.ai_session.PHOTOS = saved

    # 위로 릴스: 실사만, 영상 컷 처리
    from core import comfort_reels as cr, music_reels as mr
    check(set(cr.REEL_STYLES) <= {"photo", "film", "photos"} and cr.ReelProject.__dataclass_fields__["reel_style"].default == "photo",
          "위로 릴스 기본 실사 · 그림체 선택지 제거")
    clip = _test_video(tmp / "comfort.mp4", 8)
    check(cr._validate_media(clip)[0] and cr.still_image(clip).size == (1080, 1920), "위로 릴스 영상 컷 확인·미리보기 화면")
    p = cr.create_reel_project(topic="퇴근길 위로", out_root=tmp / "reels")
    p.cuts = [cr.ReelCut(index=1, narration="오늘도 버텨 준 당신에게", subtitle="")]
    c = p.cuts[0]
    c.image_path = str(clip)
    c.image_hash = cr._image_hash(p, c)
    c.qa_pass = True
    p.qa_overall_pass = True
    p.stage_status["step4_qa"] = "done"
    p.audio_mode = "silent"
    try:
        mr.export(p)
        check(Path(p.output_mp4_path).is_file() and p.total_duration_sec >= 3, "위로 릴스 MP4에 실제 영상 컷이 들어감", f"{p.total_duration_sec:.1f}초")
    except Exception as exc:
        check(False, "위로 릴스 영상 컷 내보내기", str(exc)[:200])


def test_official_channels(tmp: Path) -> None:
    """소재 속 연예인의 공식 채널 자동 찾기: 인증(✓) 채널만, 한 번 찾으면 저장, 유튜브 채널 안 검색 + 공식 틱톡."""
    import json as _json, types, app_paths
    from core import broadcast_frames as bf, carousel_policy as cp, format_engine as e

    asked = []
    def fake_ask(work, stage, payload, images=None):
        asked.append(stage)
        return {"people": [{"name": "BESTie", "youtube": ["@bestie_official", "@fan_reupload", "https://www.youtube.com/@agency"], "tiktok": ["@bestie"]}]}

    def fake_run(args, timeout=None, **k):
        url = args[-1]
        out = ""
        if url.endswith("/videos"):
            out = {"https://www.youtube.com/@bestie_official/videos": "True\t@BESTie_Official\tBESTie\t1200000",
                   "https://www.youtube.com/@agency/videos": "True\t@agency\tAgency\t3000000",
                   "https://www.youtube.com/@fan_reupload/videos": "False\t@fan_reupload\t팬채널\t900"}.get(url, "")
        elif "/search?" in url:
            out = "offcl000001\nofficl00002\n" if "@bestie_official" in url else ""
        elif "--skip-download" in args:
            out = {"https://www.youtube.com/watch?v=fanvideo001": "@fan_reupload",
                   "https://www.youtube.com/watch?v=agencyvid01": "@agency"}.get(url, "@other")
        elif "-o" in args:
            Path(args[args.index("-o") + 1]).write_bytes(b"video")
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")

    def fake_tikhub(dest, name, path, params, token):
        if path.endswith("fetch_user_profile"):
            return {"code": 200, "data": {"userInfo": {"user": {"uniqueId": "bestie", "verified": True, "secUid": "SEC", "nickname": "BESTie"}}}}
        return {"code": 200, "data": {"itemList": [{"id": "111", "desc": "BESTie 첫 무대 비하인드"}, {"id": "222", "desc": "일상"}]}}

    class Resp:
        def __init__(self, raw): self.raw = raw
        def read(self): return self.raw
        def __enter__(self): return self
        def __exit__(self, *a): return False

    search_doc = {"code": 200, "data": [{"videoId": "fanvideo001"}, {"videoId": "agencyvid01"}, {"videoId": "offcl000001"}]}
    saved = (e.ask, bf.run_hidden, bf._tikhub, bf.shutil.which, cp.profile, app_paths.CONFIG_DIR, bf.urllib.request.urlopen, os.environ.get("TIKHUB_API_KEY"))
    try:
        e.ask, bf.run_hidden, bf._tikhub = fake_ask, fake_run, fake_tikhub
        bf.shutil.which = lambda name: "/usr/bin/" + name
        cp.profile = lambda: {"broadcast": True}
        app_paths.CONFIG_DIR = tmp / "cfg"
        bf.urllib.request.urlopen = lambda req, timeout=0: Resp(_json.dumps(search_doc).encode())
        os.environ["TIKHUB_API_KEY"] = "test"

        d1 = tmp / "a"; d1.mkdir()
        got = bf.official(d1, "BESTie 첫 무대 직캠 반응")
        check(set(got["youtube"]) == {"@bestie_official", "@agency"} and set(got["tiktok"]) == {"@bestie"},
              "소재 속 연예인의 공식 채널만 남김 (인증 ✓ 유튜브·공식 틱톡, 팬 재업로드 채널 제외)", str(sorted(got["youtube"])))
        log = _json.loads((d1 / "공식채널.json").read_text("utf8"))
        check("@fan_reupload" in log["rejected"]["BESTie"], "제외한 채널을 기록에 남김")
        d2 = tmp / "b"; d2.mkdir()
        before = len(asked)
        again = bf.official(d2, "bestie 컴백 무대")
        check(len(asked) == before and set(again["youtube"]) == set(got["youtube"]), "한 번 찾은 연예인은 저장해 두고 다시 묻지 않음")

        d3 = tmp / "c"; d3.mkdir()
        items = list(bf._videos(d3, "BESTie 첫 무대 shorts", limit=6))
        chans = [c for _, _, _, c in items]
        urls = [u for _, _, u, _ in items]
        check(chans[:2] == ["@bestie_official", "@bestie_official"] and "@agency" in chans and "@fan_reupload" not in chans,
              "공식 채널 안 검색 영상 먼저, 전체 검색에서는 공식·허락 채널 영상만", ",".join(chans))
        check(urls.count("https://www.youtube.com/watch?v=offcl000001") == 1, "같은 영상을 두 번 받지 않음")
        check("https://www.tiktok.com/@bestie/video/111" in urls and "tiktok:@bestie" in chans, "공식 틱톡 계정에서 소재에 맞는 영상도 가져옴")

        cp.profile = lambda: {"broadcast": True, "auto_official": False}
        check(bf.official(d3, "BESTie 첫 무대") == dict(youtube={}, tiktok={}, people=[]), "자동 찾기를 끄면 등록 채널만 사용")
        cp.profile = saved[4]
        app_paths.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        cp.set_profile("", broadcast=True, channels=["@x"], auto_official=False)
        check(cp.profile().get("auto_official") is False and cp.profile().get("channels") == ["@x"], "설정 저장: 자동 찾기 끔·등록 채널 유지")
        cp.set_profile("", broadcast=True)
        check(cp.profile().get("auto_official") is False, "다른 설정 저장 시 자동 찾기 선택 유지")
    finally:
        e.ask, bf.run_hidden, bf._tikhub, bf.shutil.which, cp.profile, app_paths.CONFIG_DIR, bf.urllib.request.urlopen, tk = saved
        if tk is None:
            os.environ.pop("TIKHUB_API_KEY", None)
        else:
            os.environ["TIKHUB_API_KEY"] = tk


def test_sentence_review(tmp: Path) -> None:
    """문장 검수: 계정 주제가 없을 때 '판단 불가'는 통과, 길이는 글자 수로 판정."""
    from core import four_pack as fp
    saved = fp.ai_session.decide
    try:
        def decide(work, name, state, q):
            check(not any(k.endswith("q2") for k in q), "길이 질문은 AI에게 묻지 않음")
            got = {k: dict(choice="no") for k in q}
            got["policy0"] = dict(choice="unknown"); got["policy1"] = dict(choice="unknown")
            return got
        fp.ai_session.decide = decide
        lines = ["짧은 문장임", "가" * 71]
        bad = fp.review_sentences(tmp, dict(topic="", previous=[]), lines, 0)
        check(len(bad) == 1 and bad[0][0] == 2 and "71자" in bad[0][1], "계정 주제 없음 '판단 불가' 통과 · 71자 문장만 길다고 표시")
    finally:
        fp.ai_session.decide = saved
    from core.format_engine import lift
    got = lift({"task": "x", "overall": {"verdict": "통과"}, "schema": {"match": True, "reason": "일치"}}, {"match": True, "reason": ""})
    check(got.get("match") is True and got.get("reason") == "일치", "AI가 답을 안쪽(schema)에 넣어 보내도 통과 판정을 읽음")
    check(lift({"match": False}, {"match": True}) == {"match": False}, "바깥에 답이 있으면 그대로 사용")
    from core.carousel_maker import continuing_ending
    check(all(continuing_ending(t) for t in ("어느 기준을 받게 되는지", "신청일과 무관하게", "예외가 있어", "신청할 수 있도록")), "~는지/~하게/~있어/~도록도 이어지는 끝말로 인정")
    check(not continuing_ending("기준이") and not continuing_ending("가게"), "명사·조사 끝은 여전히 이어지는 말이 아님")

def test_repeat_sentence_not_stop(tmp: Path) -> None:
    """실제 제작에서 멈춘 경우: 5번 문장 '반복' 지적이 세 번 남아도 제작을 멈추지 않고, 고칠 문장을 분명히 넘긴다."""
    from core import carousel_policy as cp, four_pack as fp, format_engine as fe, subject_check as sc
    items = [{"text": "알바도\n실업급여를\n받을 수 있을까?", "keyword": "실업급여", "scene": "편의점 카운터 앞에 서서 앞치마를 두른 20대 아르바이트생", "person": "", "end": True}, {"text": "많은 아르바이트생이\n실업급여를 포기하는데", "keyword": "포기", "scene": "청년이 휴대폰을 내려놓고 고개를 숙인 채 카페 창가에 앉아 있는 모습", "person": "", "end": False}, {"text": "고용보험 미가입이라도\n받을 수 있는 경우가 있음", "keyword": "미가입", "scene": "고용노동부 안내 책자가 놓인 고용센터 접수 창구", "person": "", "end": True}, {"text": "먼저 일한 기간이\n180일 이상이라면", "keyword": "180일", "scene": "근무 일정이 빼곡히 적힌 종이 달력을 손가락으로 짚는 모습", "person": "", "end": False}, {"text": "실업급여 신청 자격을\n갖출 수 있음", "keyword": "자격", "scene": "고용센터 번호표를 뽑고 대기석에 앉아 있는 사람들", "person": "", "end": True}, {"text": "또 회사 사정으로\n그만두게 된다면", "keyword": "회사 사정", "scene": "건물 유리문에 폐업 안내문이 붙어 있는 소규모 가게 외부", "person": "", "end": False}, {"text": "비자발적 이직으로\n인정받을 수 있음", "keyword": "비자발적", "scene": "직원이 사무실에서 사직 관련 서류를 받아 들고 있는 장면", "person": "", "end": True}, {"text": "그런데 고용보험\n가입이 안 됐다면", "keyword": "가입", "scene": "근로계약서 위에 도장을 찍으려는 손과 책상 위 서류 더미", "person": "", "end": False}, {"text": "실제 근무 사실이\n확인되면 소급 인정됨", "keyword": "소급", "scene": "고용센터 직원이 근무 확인 서류를 검토하는 모습", "person": "", "end": True}, {"text": "피보험자격을 소급으로\n인정받을 수 있어서", "keyword": "피보험자격", "scene": "근로자가 고용센터 상담 창구에서 직원과 마주 앉아 대화하는 장면", "person": "", "end": False}, {"text": "실업급여 지급 신청을\n바로 할 수 있으므로", "keyword": "신청", "scene": "고용보험 신청서 양식을 볼펜으로 작성하는 손", "person": "", "end": False}, {"text": "포기하지 말고\n고용센터에 문의해야 함", "keyword": "고용센터", "scene": "고용센터 건물 외관과 정문 입구 안내판", "person": "", "end": True}]
    sent = []
    def ask(work, name, payload):
        sent.append(payload.get("revision"))
        return dict(topic_title="알바도 실업급여", caption="c", hashtags="", items=json.loads(json.dumps(items)))
    saved = (fe.ask, sc.plan, fp.review_sentences, cp.history)
    fe.ask = ask
    sc.plan = lambda work, source, rows, cap: [r.update(scope={}) for r in rows]
    fp.review_sentences = lambda work, ctx, lines, attempt: [[5, fp.QUESTIONS[3]]]
    cp.history = lambda: []
    try:
        out = cp.write(tmp, "고용보험 미가입 알바 실업급여\n원문", 12, "02", "")
    finally:
        fe.ask, sc.plan, fp.review_sentences, cp.history = saved
    check(len(out["items"]) == 12, "문장 반복만 남으면 제작 계속 (전에는 '문장 검수 미통과'로 멈춤)")
    fix = (sent[1] or {}).get("fix") or [{}]
    check(fix[0].get("sentence") == 5 and "소급" in fix[0].get("text", "") and fix[0].get("rows") == [7, 8],
          "고쳐 쓰는 AI에게 고칠 문장 글 · 해당 장 번호를 같이 넘김", str(fix)[:120])
    fp.review_sentences = lambda work, ctx, lines, attempt: [[2, fp.QUESTIONS[1]]]
    fe.ask, sc.plan, cp.history = ask, (lambda work, source, rows, cap: [r.update(scope={}) for r in rows]), (lambda: [])
    stopped = False
    try:
        cp.write(tmp, "고용보험 미가입 알바 실업급여\n원문", 12, "02", "")
    except ValueError:
        stopped = True
    finally:
        fe.ask, sc.plan, fp.review_sentences, cp.history = saved
    check(stopped, "'자료와 다른 사실' 같은 내용 오류는 계속 막음")
    # 실제 제작에서 멈춘 곳: 검수 AI가 '자료에 근거가 없어 확인 불가'라고 답하면 전체가 멈췄다.
    saved_d = fp.ai_session.decide
    def decide(work, name, state, q):
        got = {k: dict(choice="no") for k in q}
        got["s1q1"] = dict(choice="unknown", reason="자료에 '알바생이 늘고 있다'는 근거가 없음")
        got["s2q0"] = dict(choice="unknown")
        got["policy0"] = dict(choice="unknown"); got["policy1"] = dict(choice="unknown")
        return got
    fp.ai_session.decide = decide
    try:
        bad = fp.review_sentences(tmp, dict(topic="", previous=[]), ["질문임", "해마다 늘고 있음", "세 번째 문장임"], 9)
    finally:
        fp.ai_session.decide = saved_d
    check(len(bad) == 1 and bad[0][0] == 2 and "자료에서 확인되지 않는" in bad[0][1] and "알바생" in bad[0][1],
          "'확인 불가'는 멈추지 않고: 사실 질문이면 근거 없는 문장으로 고치게, 문체 질문이면 통과", str(bad)[:120])
    rows2 = json.loads(json.dumps(items))
    rows2[1]["text"] = "많은\n알바생이"; rows2[1]["keyword"] = "알바생이"
    def try_blocks(soft):
        try:
            cp.blocks(rows2, 12, soft=soft)
            return "ok"
        except ValueError as exc:
            return str(exc)
    check("연결 오류" in try_blocks(False) and "연결 오류" not in try_blocks(True),
          "조사로 끊긴 장(알바생이)은 처음엔 고치게 하고, 뒤쪽 기회에서는 이어지는 말로 인정", try_blocks(True)[:60])
    check(cp.LAST == 5, "대본 수정 기회 5번 (형식 수정에 다 써서 멈추지 않게)")
    # 실제 제작(기초연금)에서 사진 한 장에 2~3분: 후보를 한 장씩 차례로 AI 검사했다. 이제 동시에 검사하고 순위 높은 통과 사진을 쓴다.
    import time as _time
    from PIL import Image
    from core import stock_video as sv, image_pipeline as ip, media_fetcher as mf, card_check as cc
    saved_sv = (sv.keys, sv.make_query, ip.search_pixabay, ip.search_openverse, mf._download_and_validate_image, cc.quality, fe.check_photo, sv.korean_first, sv._pace)
    def fake_dl(url, p, seen, timeout=12):
        Image.new("RGB", (900, 1200), (int(url[-1]) * 40, 90, 90)).save(p)
        return True
    def fake_check(dest, i, text, p, person, source, **k):
        _time.sleep(0.6)
        if source.endswith("1"):
            raise fe.VisualMismatch("검수 불합격 · 주제와 무관")
        return "통과 " + source[-1]
    sv.keys = lambda: {"pixabay": "x"}
    sv.make_query = lambda *a, **k: ("office worker", "", "none", "")
    ip.search_pixabay = lambda q, key, n, **k: [ip.Cand("Pixabay", f"https://x/{j}") for j in (1, 2, 3, 4)]
    ip.search_openverse = lambda q, n: []
    mf._download_and_validate_image = fake_dl
    cc.quality = lambda p: ""
    fe.check_photo = fake_check
    sv._pace = lambda s: None
    sv.reset_claims()
    t0 = _time.monotonic()
    try:
        got = sv.find_photo(tmp, "사무실에서 일하는 직장인", topic="")
    finally:
        sv.keys, sv.make_query, ip.search_pixabay, ip.search_openverse, mf._download_and_validate_image, cc.quality, fe.check_photo, sv.korean_first, sv._pace = saved_sv
    spent = _time.monotonic() - t0
    check(got is not None and got[1] == "통과 2" and spent < 1.8,
          "후보 사진 4장을 동시에 검사(차례로 하면 2.4초 → 0.6초대) · 1순위가 떨어지면 2순위 사용", f"{spent:.1f}s {got}")
    # 실제 제작(장기요양)에서 서양인 사진: 나라를 장마다 문장 한 줄로 정해 '인터넷 접수 가능' 같은 장이 '상관없음'이 됐다.
    src = "부모님 장기요양등급, 어떻게 신청할까?\n국민건강보험공단 안내 · 노인장기요양보험법 제13조\n만 65세 이상이면 신청할 수 있습니다."
    rows3 = [dict(text="a"), dict(text="b")]
    s1 = cp.place(rows3, {"photo_setting": "none"}, src)
    s2 = cp.place([dict()], {"photo_setting": "foreign", "photo_country": "United States"}, "테일러 스위프트 미국 공연 반응\n해외 매체 보도 내용 정리입니다")
    s3 = cp.place([dict()], {}, "미국 대선 결과 정리\n미국 언론 보도를 한국어로 정리합니다")
    check(s1 == "korea" and all(r["photo_setting"] == "korea" for r in rows3) and s2 == "foreign" and s3 == "none",
          "사진 나라는 캐러셀 전체로 한 번: 한국 소재면 AI가 '상관없음'이라 해도 모든 장 한국 사람만 · 외국 소재는 그 나라", f"{s1} {s2} {s3}")
    import inspect
    fsrc = inspect.getsource(sv.find_photo)
    check('place == "korea"' in fsrc and "place=row.get('photo_setting'" in inspect.getsource(fe),
          "사진 찾기에 캐러셀 전체 나라가 전달되어 장별 판단보다 우선")
    # 실제 제작에서 두 번째로 멈춘 곳: 다 그린 뒤 AI가 '정렬 1건 불일치' 의견을 내면 전체가 멈췄다.
    from core import channel_style as cs
    from PIL import Image
    pics = []
    for k in range(9):
        q = tmp / f"s{k:02d}.jpg"
        Image.new("RGB", (108, 135), (20, 20, 40)).save(q)
        pics.append(q)
    old_ask = fe.ask
    fe.ask = lambda *a, **k: {"match": False, "reason": "레이아웃 정렬 스펙 불일치 1건"}
    try:
        cs.review(tmp, "1.3", pics, ["가"] * 9, advisory=True)
        kept = json.loads((tmp / "channel_review.json").read_text("utf8"))
        blocked = False
        try:
            cs.review(tmp, "1.3", pics, ["가"] * 9)
        except ValueError:
            blocked = True
    finally:
        fe.ask = old_ask
    check(kept.get("passed") is True and "정렬" in kept.get("advisory_note", "") and blocked,
          "새 만들기: AI 디자인 의견은 기록만 하고 멈추지 않음 (예전 경로는 그대로)")

def test_korean_people_and_single_route(tmp: Path) -> None:
    """한국 소재는 어느 모드든 서양인 사진으로 때우지 않음 · 같은 사진 검사 두 번 안 함 · 추천 카드도 새 만들기 화면으로."""
    from core import stock_video as sv, format_engine as fe
    saved = fe.ask
    fe.ask = lambda *a, **k: {"index": -1}
    try:
        p = tmp / "x.jpg"
        from PIL import Image
        Image.new("RGB", (400, 400), (100, 100, 100)).save(p)
        got = sv.pick_best(tmp, "문장", "t", [(p, "src", "주제 불일치")], korea=True)
    finally:
        fe.ask = saved
    check(got is None, "한국 소재: AI가 고르지 못하면 확인 안 된 사진(서양인일 수 있음)을 쓰지 않음")
    src = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "stock_video.py").read_text(encoding="utf8")
    check('korean=setting == "korea"' in src and '"한국 아님" not in str(x[2])' in src, "한국 사람 기준은 Claude 단독에서도 똑같이 적용")
    fsrc = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "format_engine.py").read_text(encoding="utf8")
    check("사진 선택 때 확인 · " in fsrc, "사진 고를 때 이미 확인한 장은 출력 대조를 다시 하지 않음(시간 절반)")
    wsrc = (Path(__file__).resolve().parents[1] / "프로그램" / "ui" / "content_workspace.py").read_text(encoding="utf8")
    tsrc = (Path(__file__).resolve().parents[1] / "프로그램" / "ui" / "tab_content.py").read_text(encoding="utf8")
    check("page.simple.open_payload(payload)" in wsrc and "setTabVisible(0,False)" in tsrc, "추천 카드 [이 소재로 만들기]도 새 화면으로 · 옛 원클릭 제작 숨김")


def test_playlist_video_and_soft_photo(tmp: Path) -> None:
    """곡 장 15초 영상(무음, LP판 회전) · 일반 정보 장은 주제에 맞는 현장 사진이면 통과 · 검수 횟수 소진 시 글 카드."""
    import shutil, subprocess
    from PIL import Image
    from core import playlist_video as pv, format_engine as e
    for n in (1, 2, 3):
        Image.new("RGB", (1080, 1350), (90, 40, 60)).save(tmp / f"{n:02d}.jpg")
    out = pv.make_all(tmp, 3)
    check([p.name for p in out] == ["02_영상.mp4"], "표지·마무리는 사진 그대로, 곡 장만 영상", str(out))
    if shutil.which("ffprobe"):
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,duration", "-of", "csv=p=0", str(out[0])],
                              capture_output=True, text=True).stdout
        check("video,1080,1350,15" in info and "audio" in info, "곡 장 영상: 1080x1350 · 15초 · 무음 트랙(인스타에서 음악 추가)", info.replace("\n", " "))
    check(e.general(1, dict(person="", scope=dict(kind="general"))) and not e.general(1, dict(person="아일릿 | 무대", scope=dict(kind="portrait"))),
          "일반 정보 장만 '주제에 맞는 현장 사진' 기준 적용(인물 장은 엄격 유지)")
    src = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "four_pack.py").read_text(encoding="utf8")
    check("맞는 사진을 더 찾지 못해 이 장은 글 카드로" in src and "playlist_video.make_all" in src, "검수에 계속 떨어지면 멈추지 않고 그 장만 글 카드")


def test_playlist_layout(tmp: Path) -> None:
    """플레이리스트 전용 구성: 표지 + 한 장에 한 곡(곡 제목 + 한 줄 소개) + 마무리."""
    from core import carousel_policy as cp
    check(cp.is_playlist("Playlist | 🔥 듣자마자 텐션 확 끌어올리는 에스파(aespa) 노래 모음") and cp.is_playlist("출근길 플레이리스트")
          and not cp.is_playlist("청년 월세 지원 신청 방법"), "노래 모음 소재를 알아봄")
    rows = [dict(text="듣자마자\n텐션 확 올라가는\n에스파 노래 모음", keyword="에스파", scene="s", end=True)]
    for t, d in [("Supernova", "첫 소절부터 강렬함"), ("Whiplash", "후렴이 오래 기억됨"), ("Armageddon", "웅장한 사운드가 좋음"),
                 ("Next Level", "에스파를 알린 대표곡임"), ("Drama", "리듬이 시원하게 터짐"), ("Spicy", "여름에 듣기 좋은 곡임"),
                 ("Savage", "퍼포먼스가 돋보이는 곡이 있음")]:
        rows.append(dict(text=t + "\n" + d, keyword=t.split()[0], scene="s", end=True))
    rows.append(dict(text="저장해 두고\n출근길에 들어 보면 좋음", keyword="출근길", scene="s", end=True))
    groups = cp.blocks(rows, len(rows), playlist=True)
    check(groups == [[k] for k in range(len(rows))], "곡마다 한 장씩 끝나는 구성이 형식 검사를 통과", str(groups))
    try:
        cp.blocks(rows, len(rows)); normal = "ok"
    except ValueError as exc:
        normal = str(exc)
    check("2장이 단독으로" in normal, "일반 소재는 기존 문장 잇기 규칙 그대로")
    r = cp.playlist_rules(9)
    check("가사는 한 줄도" in r["songs_source"] and "원문" in r["songs_source"] and "7장" in r["songs"], "곡은 원문 목록·실제 곡만, 가사 복사 금지")


def test_playlist_youtube_source(tmp: Path) -> None:
    """유튜브 플레이리스트 소재: 기사 본문이 없어도 멈추지 않고 제목으로 만든다. 검색은 뉴스·유튜브 동시에."""
    from core import article_context as ac, media_fetcher as mf
    saved = mf.fetch_source_rich_context
    mf.fetch_source_rich_context = lambda *a, **k: ""
    try:
        out = ac.enrich("Playlist | 에스파(aespa) 노래 모음 https://www.youtube.com/watch?v=abcdefghijk", tmp)
    finally:
        mf.fetch_source_rich_context = saved
    check("에스파" in out and "실제로 발표된 곡만" in out and "기사 본문" not in out, "플레이리스트 영상은 기사 본문 없이 제목으로 진행")
    src = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "topic_recommender.py").read_text(encoding="utf8")
    check("yt_future = _pool.submit(_yt_search)" in src, "소재 검색: 유튜브를 뉴스와 동시에 찾아 기다림을 줄임")


def test_real_person_photo_rules(tmp: Path) -> None:
    """연예인 사진: 이름(한글·영문)만 있는 기사 사진 설명도 통과, 못 찾으면 멈추지 않고 그 장만 글 카드."""
    from core import subject_check as sc
    src = "SBS 인기가요 : 체포하겠어 - 아일릿 (ILLIT) | SBS 261206 방송"
    check(sc.alias_of(src, "아일릿") == "ILLIT", "원문 괄호 속 영문 이름을 같은 사람으로 기억", sc.alias_of(src, "아일릿"))
    scope = dict(kind="portrait", subject="아일릿", term="체포하겠어", alias="ILLIT")
    u = "https://news.example.com/a.jpg"
    check(sc.caption_ok(scope, u, "그룹 아일릿이 SBS 인기가요에서 무대를 선보이고 있다"), "곡 제목 없이 이름만 있는 흔한 기사 사진 설명도 통과")
    check(sc.caption_ok(scope, u, "ILLIT 원희 인기가요 출근길"), "영문 이름만 있는 사진 설명도 통과")
    check(not sc.caption_ok(scope, u, "그룹 뉴진스 무대") and not sc.caption_ok(scope, "https://pixabay.com/x.jpg", "아일릿"),
          "다른 가수·무료 사진 사이트 사진은 여전히 거절")
    check(sc.same_person("ILLIT", scope) and not sc.same_person("뉴진스", scope), "AI가 영문 이름으로 답해도 같은 사람으로 인정")
    src4 = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "four_pack.py").read_text(encoding="utf8")
    check('r["no_photo"]=True' in src4 and "이 장은 글 카드로 만듭니다" in src4 and '"로그인"' in src4,
          "사진을 끝내 못 찾으면 작업을 멈추지 않고 그 장만 글 카드(로그인·한도 문제는 그대로 알림)")
    rows = [dict(scope=dict(kind="portrait", subject="아일릿", number=1, story="s", line=sc.digest("t")), text="t", person="아일릿 | 체포하겠어", no_photo=True, image="x")]
    sc.validate(rows)
    check(True, "글 카드로 바꾼 장은 사진 출처 확인에서 빠짐")


def test_text_card_design(tmp: Path) -> None:
    """사진 없는 '글 카드' 칼카피 모양: 사진 찾기를 건너뛰고, 단색 바탕이어도 검수에서 떨어지지 않음."""
    import app_paths
    from core import kalcopy_channels as kc, format_engine as e, card_check
    from PIL import Image, ImageDraw
    saved = (app_paths.CONFIG_DIR, e.ask)
    app_paths.CONFIG_DIR = tmp / "config"
    try:
        p = tmp / "cap.png"
        Image.new("RGB", (1080, 1350), "white").save(p)
        kc.add_images("fav2", [p])
        e.ask = lambda *a, **k: {"layout": "text_card", "summary": "밝은 바탕 글 카드"}
        kc.analyze("fav2", "정보", "")
        e.ask = lambda *a, **k: {"layout": "photo_top", "summary": "사진 위"}
        kc.add_images("fav3", [p]); kc.analyze("fav3", "정보", "")
        check(kc.text_only("fav2") and not kc.text_only("fav3") and not kc.text_only("") and not kc.text_only("default"),
              "글 카드 모양만 text_only로 구분")
        src = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "four_pack.py").read_text(encoding="utf8")
        check("kalcopy_channels.text_only" in src and "글 카드 디자인(사진 없음)" in src, "글 카드 모양은 사진 찾기 없이 바로 진행")
        files = []
        for n in range(3):
            f = tmp / f"card{n}.jpg"
            im = Image.new("RGB", (1080, 1350), (250, 248, 244))
            ImageDraw.Draw(im).rectangle((300, 200 + 300 * n, 800, 260 + 300 * n), fill=(40, 40, 40))
            im.save(f); files.append(f)
        card_check.unique(files, plain=True)
        blank = tmp / "blank.jpg"; Image.new("RGB", (1080, 1350), (250, 248, 244)).save(blank)
        check(bool(card_check.quality(blank)), "밝은 단색 바탕 글 카드는 사진 기준 검사로는 떨어짐 → 글 카드는 그 검사를 건너뜀")
        fsrc = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "format_engine.py").read_text(encoding="utf8")
        csrc = (Path(__file__).resolve().parents[1] / "프로그램" / "core" / "card_check.py").read_text(encoding="utf8")
        check("text_card=text_card" in fsrc and "if text_card:" in fsrc and "글 카드' 디자인" in csrc and "plain=text_card" in csrc,
              "장별 사진 대조를 건너뛰고 전체 시트 검수에 '글 카드' 안내 전달")
    finally:
        app_paths.CONFIG_DIR, e.ask = saved


def test_kalcopy_channels(tmp: Path) -> None:
    """칼카피 채널 즐겨찾기: 분석 결과 정리, 저장, 캐러셀 디자인 연결, 미리보기."""
    import app_paths
    from core import kalcopy_channels as kc, kalcopy_presets as kp, format_engine as e, carousel_policy as cp
    from PIL import Image
    saved = (app_paths.CONFIG_DIR, e.ask)
    app_paths.CONFIG_DIR = tmp / "config"
    try:
        refs = []
        for n in range(3):
            p = tmp / f"cap{n}.png"
            Image.new("RGB", (1080, 1350), (20 * n, 30, 40)).save(p)
            refs.append(p)
        check(len(kc.add_images("fav1", refs)) == 3, "캡처 이미지 3장을 즐겨찾기 1에 넣음")
        asked = {}
        def fake_ask(work, stage, payload, images=None):
            asked.update(stage=stage, images=images or [], task=payload["task"])
            return {"schema": {"layout": "full_photo", "accent": "#ffd400", "align": "center", "keyword": "box", "slides": 99,
                               "bg": "red", "tone": {"endings": "~했음으로 끝냄"}, "summary": "사진 전체 + 가운데 노란 강조"}}
        e.ask = fake_ask
        got = kc.analyze("fav1", "경제 썰", "my_account")
        sp = got["spec"]
        check(asked["stage"] == "kalcopy_analyze" and len(asked["images"]) == 3 and "복사" not in asked["task"] or "적지 않는다" in asked["task"],
              "분석은 캡처 이미지를 AI가 직접 보고, 채널 문구·사진·로고는 적지 않게 지시")
        check(sp["layout"] == "full_photo" and sp["accent"] == "#FFD400" and sp["align"] == "center" and sp["slides"] == 20 and sp["bg"] == "#000000",
              "AI 답을 안전한 범위로 정리 (안쪽 schema 읽기 · 잘못된 색은 기본값 · 장 수 상한)", str(sp)[:80])
        check(kc.names() == {"fav1": "⭐ 칼카피 · 경제 썰"} and kp.normalize_template_key("fav1") == "fav1", "분석한 칸이 캐러셀 디자인 목록에 들어감")
        kc.use("fav1")
        from ui import simple_studio as ss
        fake = type("S", (), dict(current=lambda self: type("T", (), dict(title="t", cmd_id="04"))(), option=lambda self, t, i: (0, "실사", ""), settings={}))()
        saved_src, ss.source = ss.source, lambda t: "원문"
        try:
            pl = ss.SimpleStudio.plan(fake, 1)
        finally:
            ss.source = saved_src
        check(pl.template == "fav1" and pl.key == "" and pl.count == 20, "칼카피 기본 → 제작 계획이 이 템플릿·장 수(9~20 안)로", f"{pl.template} {pl.count}")
        e.ask = lambda *a, **k: {"slides": 8}
        kc.analyze("fav1", "경제 썰", "")
        kc.use("fav1")
        try:
            ss.source = lambda t: "원문"
            pl = ss.SimpleStudio.plan(fake, 1)
        finally:
            ss.source = saved_src
        check(pl.count == 9, "8장짜리 채널도 캐러셀 규칙 최소 9장으로 맞춤", str(pl.count))
        e.ask = fake_ask
        kc.analyze("fav1", "경제 썰", "my_account")
        kc.use("fav1")
        check(cp.profile().get("design") == "fav1" and kc.current() == "fav1", "[캐러셀 기본으로 쓰기] → 다음 캐러셀부터 이 템플릿")
        check(kc.writer_hint("fav1")["reference_pattern"]["endings"] == "~했음으로 끝냄", "대본 AI에게 그 채널의 말투 패턴만 전달")
        from core.carousel_maker import CarouselConfig, SlideSpec, find_korean_bold_font
        slide = SlideSpec("퇴사일이 기준인지\n확인해야 함", keyword="퇴사일", image_path=str(refs[0]))
        cfg = CarouselConfig("", "제목", "", "", slides=[slide] * 10, kalcopy_template="fav1")
        img = kp.render_kalcopy_slide(cfg, 3, 10, find_korean_bold_font(), 1.0, "fav1")
        check(img.size == (1080, 1350), "칼카피 템플릿으로 캐러셀 한 장을 그림")
        pv = kc.preview("fav1", width=200)
        check(pv.width > 600 and pv.height >= 240, "미리보기 3장(표지·본문·본문)")
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        from ui.kalcopy_channels import FavoriteBar, KalcopyBox
        bar = FavoriteBar()
        box = KalcopyBox(bar)
        check(bar.buttons["fav1"].isChecked() and box.slot() == "fav1" and "⭐1" in bar.buttons["fav1"].text(),
              "즐겨찾기 버튼: 분석한 칸이 선택되어 있음", bar.buttons["fav1"].text())
        bar.pick("fav2")
        check(kc.current() == "" and box.slot() == "fav2" and "즐겨찾기 2" in box.head.text(),
              "빈 즐겨찾기를 누르면 그 칸에 저장 준비 · 분석 전까지 기본 디자인")
        bar.pick("")
        check(kc.current() == "" and box.slot() == "fav2", "기본 디자인 선택 시 새 채널은 첫 빈 칸에 저장")
        bar.pick("fav1")
        check(kc.current() == "fav1", "분석한 즐겨찾기를 누르면 그 템플릿으로 만들기")
        box.link.setText("ftp://x")
        box.analyze()
        check("http" in box.status.text() and box.job is None, "잘못된 링크는 안내만 하고 분석하지 않음")
        box.deleteLater(); bar.deleteLater()
        check(kc.clean_link("share/IEzKVoFJShttps://www.instagram.com/share/IEzKVoFJS") == "https://www.instagram.com/share/IEzKVoFJS",
              "붙여넣다 겹친 링크에서 주소만 꺼냄")
        check(kc.label("fav1") == "my_account" and kc.label("fav1", "other") == "other" and kc.label("default", "x") == "",
              "칼카피 이름표만 최종 검수에서 정상 디자인으로 인정")
        from core import card_check
        seen = {}
        def review(work, stage, payload, images=None):
            seen["task"] = payload["task"]
            raise RuntimeError("stop")
        try:
            cards = []
            for n in range(9):
                p = tmp / f"card{n}.png"
                Image.new("RGB", (1080, 1350), (n * 20, 90, 120)).save(p)
                cards.append(p)
            saved_unique, card_check.unique = card_check.unique, lambda files, **k: None  # 사진 검사는 다른 테스트에서 확인
            try:
                card_check.confirm(tmp, cards, ["a"] * 9, "", None, review, label="my_account")
            finally:
                card_check.unique = saved_unique
        except Exception:
            pass
        check("my_account" in seen.get("task", ""), "최종 검수 지시에 허용 이름표가 들어감")
        kc.clear("fav1")
        check(not kc.is_slot("fav1") and kc.current() == "" and not kc.ref_images("fav1"), "비우기 → 분석·참고 화면·기본 사용 모두 해제")
        try:
            kc.collect_link("fav2", "ftp://x")
            check(False, "잘못된 링크 안내")
        except ValueError as exc:
            check("http" in str(exc), "링크가 아니면 안내")
    finally:
        app_paths.CONFIG_DIR, e.ask = saved

def test_policy_photo_fallback(tmp: Path) -> None:
    """정책·생활 정보처럼 기사 사진이 없는 소재: Claude 모드에서도 멈추지 않고 무료 실사 사진을 쓴다."""
    from core import format_engine as e, image_pipeline as ip, stock_video as sv, subject_check as sc
    saved = (ip.select_images_for_slides, sv.find_photo, sv.available, e.ai_session.PHOTOS, e.ask)
    try:
        ip.select_images_for_slides = lambda *a, **k: []
        e.ai_session.PHOTOS = True
        draw = e.ai_session.CAN_DRAW
        e.ai_session.CAN_DRAW = False  # Claude 단독
        row = dict(text="고용보험 가입 기준이 바뀌면", person="", seconds=4, source_title="고용보험 가입 기준", no_video=True)
        sv.find_photo = lambda work, text, **k: (str(tmp / "p.jpg"), "고용센터 상담 장면 일치", "Pexels · https://www.pexels.com/photo/1")
        got = e._picture_once(tmp, 1, dict(row), "", "")
        check(got[0].endswith("p.jpg") and "Pexels" in got[2], "Claude 모드: 기사 사진이 없으면 문장에 맞는 무료 실사 사진 사용")
        sv.find_photo = lambda *a, **k: None
        sv.available = lambda: False
        try:
            e._picture_once(tmp, 1, dict(row), "", "")
            check(False, "사진이 없을 때 안내")
        except ValueError as exc:
            check("Pexels" in str(exc), "무료 사진 키가 없으면 키 넣는 곳을 안내", str(exc)[:60])
        e.ask = lambda work, stage, payload, images=None: {"complete": True, "reason": "", "specific": False, "subject": "",
                                                           "items": [{"number": 1, "kind": "general", "subject": "", "term": ""}]}
        try:
            sc.plan(tmp, "고용보험 가입 기준 변경 원문", [dict(text="고용보험 가입 기준이 바뀌면", person="")])
            check(True, "대본 검수 통과인데 이유 칸만 빈 응답은 멈추지 않음")
        except ValueError as exc:
            check("근거 누락" not in str(exc), "대본 검수 통과인데 이유 칸만 빈 응답은 멈추지 않음", str(exc)[:80])
    finally:
        ip.select_images_for_slides, sv.find_photo, sv.available, e.ai_session.PHOTOS, e.ask = saved
        e.ai_session.CAN_DRAW = draw

    # 무료 사진 키가 없어도 Openverse(상업적 이용 가능)에서 찾는다
    from core import media_fetcher as mf
    from PIL import Image
    img = tmp / "ov.jpg"
    Image.new("RGB", (1080, 1350), (120, 140, 160)).save(img)
    data = img.read_bytes()
    saved2 = (sv.keys, ip.search_openverse, mf._download_and_validate_image, e.ask, e.check_photo, sv.quality if hasattr(sv, "quality") else None)
    from core import card_check
    saved_q = card_check.quality
    try:
        sv.keys = lambda: {}
        seen = []
        ip.search_openverse = lambda q, limit=10, timeout=30: seen.append(q) or [ip.Cand("Openverse", "https://example.org/a.jpg", "job center")]
        def fake_dl(url, p, hashes, timeout=12):
            Path(p).write_bytes(data)
            return True
        mf._download_and_validate_image = fake_dl
        card_check.quality = lambda p: ""
        e.ask = lambda work, stage, payload, images=None: {"query": "job center counter", "generic_ok": True}
        e.check_photo = lambda *a, **k: "창구 장면 일치"
        got = sv.find_photo(tmp, "고용센터 창구에서 신청")
        check(bool(got) and "Openverse" in got[2] and seen[:2] == ["job center counter", "job center"], "무료 사진 키가 없어도 Openverse 상업 이용 가능 사진으로 찾음 · 결과가 적으면 단어를 줄여 다시 검색", str(got and got[2]))
    finally:
        sv.keys, ip.search_openverse, mf._download_and_validate_image, e.ask, e.check_photo = saved2[:5]
        card_check.quality = saved_q

    # 설정 화면에 Pixabay 키 칸이 보이는지 (3.0.6부터 숨겨져 있던 문제)
    src = (APP / "ui" / "tab_settings.py").read_text("utf8")
    check("setRowVisible(7,False)" not in src and "Pixabay 무료 키" in src, "설정 화면에 Pixabay 무료 키 칸 표시")
    check(all(u in src for u in ("https://pixabay.com/api/docs/", "https://www.pexels.com/api/", "https://unsplash.com/developers")) and "setOpenExternalLinks(True)" in src,
          "설정 화면 하단에 무료 키 받는 곳 링크")

    # TikHub 키를 설정 화면에서 넣기
    import app_paths
    from core import broadcast_frames as bf, settings_manager as sm
    old_cfg, old_env = app_paths.APP_SETTINGS_JSON, os.environ.pop("TIKHUB_API_KEY", None)
    try:
        app_paths.APP_SETTINGS_JSON = tmp / "app_settings.json"
        check(bf.tikhub_token() == "", "TikHub 키가 없으면 빈 값")
        sm.save_app_settings({"tools": {"tikhub_key": "abc123"}})
        check(bf.tikhub_token() == "abc123" and sm.load_app_settings()["tools"]["tikhub_key"] == "abc123", "설정 화면에 넣은 TikHub 키를 방송·공식 채널 검색에 사용")
    finally:
        app_paths.APP_SETTINGS_JSON = old_cfg
        if old_env is not None:
            os.environ["TIKHUB_API_KEY"] = old_env
    src = (APP / "ui" / "tab_settings.py").read_text("utf8")
    check("ed_tikhub_key" in src and "user.tikhub.io" in src, "설정 화면 외부 도구 탭에 TikHub 키 칸과 받는 곳 링크")

    # 설정 화면 [연결 테스트]가 무료 사진 키를 검사
    from core import image_pipeline as ip2
    old_get = ip2._get_json
    try:
        def fake_get(url, headers=None, timeout=10):
            if "pixabay" in url:
                if "key=good" in url:
                    return {"totalHits": 500, "hits": []}
                raise RuntimeError("HTTP Error 400: Bad Request")
            return {"total_results": 3}
        ip2._get_json = fake_get
        ok, msg = ip2.test_free_photo_keys({"pixabay": "good"})
        check(ok and msg == "Pixabay 연결됨", "연결 테스트: 올바른 Pixabay 키는 연결됨", msg)
        ok, msg = ip2.test_free_photo_keys({"pixabay": "bad", "pexels": "p"})
        check(not ok and "Pixabay 키 오류" in msg and "Pexels 연결됨" in msg, "연결 테스트: 잘못된 키는 사이트별로 알려 줌", msg)
        ok, msg = ip2.test_free_photo_keys({"pixabay": "", "pexels": "여기에_입력"})
        check(ok and "Openverse" in msg, "연결 테스트: 키가 없으면 Openverse만 쓴다고 안내", msg)
    finally:
        ip2._get_json = old_get
    src = (APP / "ui" / "tab_settings.py").read_text("utf8")
    check("test_free_photo_keys" in src, "이미지 탭 [연결 테스트]가 OpenAI가 아니라 무료 사진 키를 검사")

    # 정보형 문장(제도·날짜)은 주제에 맞는 실제 현장 사진이면 통과 · 첫 검색어가 빗나가면 다른 검색어로 재시도
    from core import format_engine as fe
    seen_tasks = []
    old = (fe.ask, sv.keys, ip.search_pixabay, ip.search_openverse, mf._download_and_validate_image, card_check.quality)
    try:
        def ask2(work, stage, payload, images=None):
            seen_tasks.append((stage, payload.get("task", "")))
            if stage == "video_query":
                return {"query": "job center counter" if len([s for s, _ in seen_tasks if s == "video_query"]) == 1 else "documents calculator", "generic_ok": True}
            ok = len([s for s, _ in seen_tasks if s == "alignment"]) >= 5
            return {"inspected": True, "match": ok, "reason": "주제 현장 일치" if ok else "다른 주제"}
        fe.ask = ask2
        sv.keys = lambda: {"pixabay": "k"}
        ip.search_pixabay = lambda q, key, limit=8, timeout=10: [ip.Cand("Pixabay", f"https://pixabay.com/{q}/{n}.jpg", q) for n in range(4)]
        ip.search_openverse = lambda q, limit=10, timeout=30: []
        counter = [0]
        def dl(url, p, hashes, timeout=12):
            counter[0] += 1
            Image.new("RGB", (1080, 1350), (counter[0] * 20 % 255, 100, 150)).save(p)
            return True
        mf._download_and_validate_image = dl
        card_check.quality = lambda p: ""
        got = sv.find_photo(tmp, "실업급여 계산 기준일은 퇴사일일까, 신청일일까?", topic="실업급여 계산 기준일")
        queries = [s for s, _ in seen_tasks if s == "video_query"]
        align = [t for s, t in seen_tasks if s == "alignment"]
        check(bool(got) and len(queries) == 2 and "Pixabay" in got[2], "첫 검색어 사진이 모두 빗나가면 다른 검색어로 다시 찾음", f"검색 {len(queries)}회")
        check(all("사진으로 직접 찍을 수 없는 문장" in t for t in align), "무료 실사 사진 검수: 제도·날짜 문장은 주제 현장 사진이면 통과")
        check("사진으로 직접 찍을 수 없는 문장이면" in [t for s, t in seen_tasks if s == "video_query"][0], "검색어 만들기: 제도·날짜 문장도 주제 현장으로 검색")
    finally:
        fe.ask, sv.keys, ip.search_pixabay, ip.search_openverse, mf._download_and_validate_image, card_check.quality = old

    # 진행 시간 표시
    from ui.step_progress_bar import StepProgressCard, format_elapsed
    card = StepProgressCard(["소재", "사진", "제작", "완성"])
    card.set_step(1, 40, "사진 수집")
    card._started -= 125
    card._tick()
    shown = card.elapsed_text()
    card.set_completed()
    check(shown.startswith("⏱ 진행 2분 05초") and card.elapsed_text().startswith("✓ 걸린 시간 2분") and format_elapsed(3725) == "1시간 02분 05초",
          "진행 바에 진행 시간·단계 시간 표시, 끝나면 걸린 시간", shown)


def test_cookie_failures_are_shown() -> None:
    """쿠키 작업: 폰이 없거나 실패하면 '완료'로 숨기지 않고 사유·해결 방법을 화면에 보여 준다."""
    from unittest import mock
    from PySide6.QtWidgets import QApplication
    from core import cookie_worker
    from core.adb_manager import AdbManager
    from ui import tab_cookie

    app = QApplication.instance() or QApplication([])
    good = {
        "devices": (0, "List of devices attached\nPHONE1\tdevice", ""),
        "shell pm path": (0, "package:/data/app/ig/base.apk", ""),
        "shell dumpsys power": (0, "mWakefulness=Asleep", ""),
        "shell dumpsys window": (0, "mCurrentFocus=Window{1 u0 com.instagram.android/x.MainActivity}\nmDreamingLockscreen=false", ""),
    }
    sent: list[str] = []

    def run(changes: dict, adb_path: Path | None = Path(sys.executable), **cfg) -> tuple[bool, str]:
        table = {**good, **changes}
        sent.clear()

        def fake(self, args, serial=None, timeout=15):
            line = " ".join(args)
            sent.append(line)
            for key in sorted(table, key=len, reverse=True):
                if line.startswith(key):
                    return table[key]
            return 0, "", ""

        out: list[tuple[bool, str]] = []
        with mock.patch.object(AdbManager, "run_adb", fake), \
             mock.patch("core.adb_manager.find_adb_executable", lambda: adb_path), \
             mock.patch.object(cookie_worker.time, "sleep", lambda _s: None), \
             mock.patch.object(cookie_worker.CookieWorker, "_sleep_interruptible", lambda self, _s: not self._stop_event.is_set()):
            w = cookie_worker.CookieWorker(cookie_worker.CookieConfig(
                serial="PHONE1", account="", topic="", preset_name="", duration_minutes=1, target_likes=0, target_saves=0, **cfg))
            clock = iter(range(0, 100000, 2))
            with mock.patch.object(cookie_worker.time, "time", lambda: next(clock)):
                w.finished_signal.connect(lambda ok, msg: out.append((ok, msg)))
                w.run()
        return out[0] if len(out) == 1 else (True, f"결과 {len(out)}번")

    cases = [
        ("ADB 없음", {}, "연결 도구", {"adb_path": None}),
        ("폰 미연결", {"devices": (0, "List of devices attached", "")}, "연결되어 있지 않습니다", {}),
        ("권한 미승인", {"devices": (0, "List of devices attached\nPHONE1\tunauthorized", "")}, "허용하지 않았습니다", {}),
        ("연결 불안정", {"devices": (0, "List of devices attached\nPHONE1\toffline", "")}, "불안정", {}),
        ("인스타 미설치", {"shell pm path": (1, "", "")}, "앱이 없습니다", {}),
        ("화면 켜짐", {"shell dumpsys power": (0, "mWakefulness=Awake", "")}, "건너뛰었습니다", {}),
        ("폰 잠김", {"shell dumpsys window": (0, "mDreamingLockscreen=true", "")}, "잠겨", {}),
        ("인스타 실행 실패", {"shell monkey": (0, "** No activities found to run, monkey aborted.", "")}, "열지 못했습니다", {}),
        ("인스타가 앞에 없음", {"shell dumpsys window": (0, "mCurrentFocus=Window{1 u0 com.other.app/x.Main}", "")}, "나타나지 않았습니다", {}),
        ("터치 권한 거절", {"shell input tap": (255, "", "java.lang.SecurityException: requires INJECT_EVENTS permission")}, "거절", {}),
        ("작업 중 연결 끊김", {"shell input swipe": (1, "", "error: device 'PHONE1' not found")}, "터치에 실패", {}),
    ]
    bad = []
    for name, changes, word, extra in cases:
        ok, msg = run(changes, **extra)
        if ok or word not in msg or "\n해결: " not in msg or "완료" in msg.split("\n")[0]:
            bad.append(f"{name}: {ok} {msg}")
    check(not bad, f"쿠키 작업 실패 {len(cases)}가지 모두 '완료'가 아니라 사유와 해결 방법으로 끝남", " / ".join(bad))
    run({"devices": (0, "List of devices attached", "")})
    check(not any(s.startswith("shell") for s in sent), "폰이 연결되지 않으면 터치·앱 실행 명령을 보내지 않음")
    ok, msg = run({})
    check(ok and msg.startswith("쿠키 작업 완료") and any(s.startswith("shell input swipe") for s in sent), "정상 폰은 그대로 끝까지 실행하고 완료로 표시", msg)
    ok, msg = run({}, dry_run=True)
    check(ok and "실제 폰은 움직이지 않았습니다" in msg, "연습 모드 완료 문구에 실제 폰은 움직이지 않았다고 표시", msg)

    phones: dict = {}
    with mock.patch.object(tab_cookie, "load_devices_map", lambda: phones), mock.patch.object(tab_cookie, "save_cookie_category_settings", lambda **_k: None):
        t = tab_cookie.CookieTab()
        text = t.lbl_notice.text()
        need = ["등록된 폰이 없습니다", "USB", "이 컴퓨터에서 항상 허용", "계정 매핑 저장", "폰 없이 연습", "건너뛰기", "잠금을 풀고"]
        check(all(n in text for n in need) and not t.btn_go_devices.isHidden(), "등록된 폰이 없으면 6단계 안내와 [폰 연결하러 가기] 버튼 표시",
              ",".join(n for n in need if n not in text))
        t.chk_dry_run.setChecked(False)
        t.on_start()
        check(t.worker is None and "등록된 폰이 없어" in t.lbl_notice.text() and t.btn_start.isEnabled(), "등록된 폰 없이 실제 실행하면 시작하지 않고 이유 표시")
        phones["PHONE1"] = {"account": "a"}
        t.refresh_device_list()
        t.cmb_device.setCurrentIndex(0)
        t.chk_dry_run.setChecked(True)
        practice = t.lbl_notice.text()
        t.chk_dry_run.setChecked(False)
        skip = t.lbl_notice.text()
        t.chk_skip_on.setChecked(False)
        check("'폰 없이 연습'이 켜져" in practice and "항상 허용" in practice and "건너뜁니다" in skip and "실제 폰 모드입니다" in t.lbl_notice.text(),
              "연습 모드·건너뛰기·실제 폰 모드에 맞춰 안내판이 바뀜")
        t._on_finished(False, "폰 <연결> 안 됨\n해결: 다시 꽂기")
        t.refresh_device_list()
        shown = t.lbl_notice.text()
        check("폰 &lt;연결&gt; 안 됨" in shown and "다시 꽂기" in shown and "[완료]" not in t.log_view.toPlainText(), "실패 사유와 해결 방법이 화면 맨 위에 남고 로그에 완료로 적지 않음")
        moved = []
        t.go_devices_requested.connect(lambda: moved.append(1))
        t.btn_go_devices.click()
        check(moved == [1], "[폰 연결하러 가기] 버튼 동작")


def main() -> int:
    tests = [test_layout, test_endings, test_cover_keyword, test_quality, test_broadcast_query, test_article_swap, test_photo_query,
             test_real_photo_first, test_generated_check, test_updater, test_installer, test_schedule_and_storage, test_real_video,
             test_official_channels, test_policy_photo_fallback, test_sentence_review, test_kalcopy_channels, test_soft_style, test_parallel_photos, test_korean_photos, test_restart_on_ai_change, test_hybrid_mode, test_text_card_design, test_real_person_photo_rules, test_playlist_youtube_source, test_playlist_layout, test_playlist_video_and_soft_photo, test_korean_people_and_single_route, test_repeat_sentence_not_stop, test_cookie_failures_are_shown]
    for t in tests:
        with tempfile.TemporaryDirectory() as td:
            try:
                if t.__code__.co_argcount:
                    t(Path(td))
                else:
                    t()
            except Exception as exc:  # 테스트 자체 오류도 실패로 센다
                import traceback

                traceback.print_exc()
                check(False, f"{t.__name__} 실행 오류", str(exc))
    failed = [n for ok, n in RESULTS if not ok]
    print(f"\n합계 {len(RESULTS)}개 · 통과 {len(RESULTS) - len(failed)} · 실패 {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

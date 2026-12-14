"""캐러셀 완성 직전 전 장(1~9장) 이미지·문구·레이아웃을 자동 검수하고 불량 장을 자동 재시도하는 품질 게이트."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageFilter, ImageStat

from core.connectors import normalize_image_style


@dataclass
class SlideQAResult:
    index: int
    passed: bool
    image_ok: bool
    text_ok: bool
    issues: list[str] = field(default_factory=list)
    score: int = 100


@dataclass
class CarouselQAReport:
    passed: bool
    score: int
    badge_text: str
    failed_image_slides: list[int] = field(default_factory=list)
    slide_results: list[SlideQAResult] = field(default_factory=list)
    summary_issues: list[str] = field(default_factory=list)
    auto_retried_slides: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "score": self.score,
            "badge_text": self.badge_text,
            "failed_image_slides": list(self.failed_image_slides),
            "summary_issues": list(self.summary_issues),
            "auto_retried_slides": list(self.auto_retried_slides),
            "slide_results": [
                {
                    "index": sr.index,
                    "passed": sr.passed,
                    "image_ok": sr.image_ok,
                    "text_ok": sr.text_ok,
                    "issues": list(sr.issues),
                    "score": sr.score,
                }
                for sr in self.slide_results
            ],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CarouselQAReport":
        srs = [
            SlideQAResult(
                index=int(item.get("index", 0)),
                passed=bool(item.get("passed", True)),
                image_ok=bool(item.get("image_ok", True)),
                text_ok=bool(item.get("text_ok", True)),
                issues=list(item.get("issues") or []),
                score=int(item.get("score", 100)),
            )
            for item in (data.get("slide_results") or [])
            if isinstance(item, dict)
        ]
        return cls(
            passed=bool(data.get("passed", True)),
            score=int(data.get("score", 96)),
            badge_text=str(data.get("badge_text") or ""),
            failed_image_slides=[int(x) for x in (data.get("failed_image_slides") or [])],
            slide_results=srs,
            summary_issues=list(data.get("summary_issues") or []),
            auto_retried_slides=[int(x) for x in (data.get("auto_retried_slides") or [])],
        )


def _has_residual_letterbox(rgb: Image.Image) -> bool:
    """상하단 5% 구간에 단색 검은/흰 레터박스 띠가 남아 있는지 검사합니다."""
    w, h = rgb.size
    if w < 120 or h < 120:
        return False
    px = rgb.load()
    band = max(4, int(h * 0.05))
    step_x = max(1, w // 20)

    def _bar_row(y: int) -> bool:
        samples = [px[x, y] for x in range(0, w, step_x)]
        n = len(samples)
        dark = sum(1 for r, g, b in samples if r < 20 and g < 20 and b < 20)
        bright = sum(1 for r, g, b in samples if r > 240 and g > 240 and b > 240)
        return dark >= int(n * 0.92) or bright >= int(n * 0.92)

    top_bars = sum(1 for y in range(band) if _bar_row(y))
    bot_bars = sum(1 for y in range(h - band, h) if _bar_row(y))
    return top_bars >= max(3, int(band * 0.7)) or bot_bars >= max(3, int(band * 0.7))


def detect_text_contamination(rgb: Image.Image) -> tuple[bool, float]:
    """글자·자막·상하단 흰 캡처바가 박힌 이미지(유튜브 썸네일·카드뉴스 캡처·짤)를 로컬에서 가늠합니다.

    구독 Vision 검수를 쓸 수 없을 때의 대체 장치이며, 반환은 (오염 의심 여부, 심각도 0~1)입니다.
    """
    w, h = rgb.size
    if w < 80 or h < 80:
        return False, 0.0
    small = rgb.resize((192, max(96, int(192 * h / w))), Image.Resampling.BILINEAR)
    gray = small.convert("L")
    sw, sh = gray.size
    edge = gray.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 70 else 0)

    def _density(box: tuple[int, int, int, int]) -> float:
        part = edge.crop(box)
        total = max(1, part.size[0] * part.size[1])
        return part.histogram()[255] / total

    d_all = _density((0, 0, sw, sh))
    d_top = _density((0, 0, sw, int(sh * 0.18)))
    d_bot = _density((0, int(sh * 0.78), sw, sh))
    d_mid = max(0.004, _density((0, int(sh * 0.25), sw, int(sh * 0.75))))

    severity = 0.0
    # 하단/상단 흰 막대(캡처 캡션바)
    for box in ((0, int(sh * 0.88), sw, sh), (0, 0, sw, int(sh * 0.12))):
        band = gray.crop(box)
        st = ImageStat.Stat(band)
        if st.mean[0] > 232 and st.stddev[0] < 30:
            severity = max(severity, 0.9)
    if d_all > 0.20:
        severity = max(severity, 0.8)
    for d_band in (d_top, d_bot):
        if d_band > 0.20 and d_band > 2.4 * d_mid:
            severity = max(severity, 0.7)
    return severity >= 0.5, severity


def check_image_quality(
    image_path: str,
    topic_title: str = "",
    used_url: str = "",
    image_style: str = "photo",
    slide=None, slide_number: int = 0,
) -> tuple[bool, list[str], int]:
    """단일 배경 이미지의 해상도·선명도·단색/깨짐·종횡비·레터박스·관련성 메타를 검수합니다."""
    style_key = normalize_image_style(image_style)
    if style_key == "typo_card":
        return True, [], 100

    issues: list[str] = []
    score = 100
    if not image_path or not Path(image_path).exists():
        return False, ["배경 이미지 없음"], 55

    try:
        with Image.open(image_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            if w < 380 or h < 240:
                issues.append(f"저해상도({w}x{h})")
                score -= 35
            ratio = max(w / max(1, h), h / max(1, w))
            if ratio > 3.5:
                issues.append(f"극단적 종횡비({ratio:.1f})")
                score -= 30
            gray = rgb.convert("L")
            stddev = float(ImageStat.Stat(gray).stddev[0])
            if stddev < 6.0:
                issues.append("단색/깨진 이미지")
                score -= 45
            edges = gray.resize((min(360, w), min(360, h))).filter(ImageFilter.FIND_EDGES)
            edge_std = float(ImageStat.Stat(edges).stddev[0])
            if edge_std < 4.5:
                issues.append("흐린 저화질 이미지")
                score -= 25
            # 코덱스로 새로 그린 그림(gen_*)은 레터박스가 생길 수 없다(어두운 장면을 띠로 오판하지 않게)
            if not Path(image_path).name.startswith("gen_") and _has_residual_letterbox(rgb):
                issues.append("레터박스 여백 띠 잔존")
                score -= 25
            if style_key == "photo" and not (getattr(slide,"scope",{}).get("kind")=="record" and getattr(slide,"photo_record",{}).get("context_supported") is True):
                txt_bad, txt_sev = detect_text_contamination(rgb)
                if txt_bad and txt_sev >= 0.75:
                    issues.append("글자·캡처바 오염 의심")
                    score -= 35
                thumb = rgb.resize((48, 48), Image.Resampling.BILINEAR)
                white_cnt = sum(1 for r, g, b in thumb.getdata() if r > 235 and g > 235 and b > 235)
                if white_cnt > int(48 * 48 * 0.42):
                    issues.append("흰 배경 로고/광고 배너 의심")
                    score -= 30
    except Exception as exc:
        logging.debug("이미지 검수 중 열기 실패(%s): %s", image_path, exc)
        return False, ["이미지 파일 손상"], 40

    # 글·그림 일치: 자동 수집 사진(_media_bg)은 Vision이 «대본과 맞다»고 판정한 것만 통과
    if "_media_bg" in Path(image_path).parts:
        from core.image_pipeline import is_verified_image

        if not is_verified_image(image_path, slide, slide_number):
            issues.append("대본과 맞는지 검증 안 된 사진")
            score -= 40

    # URL/메타 관련성 재점검 (광고/로고/무관 출처 및 블로그·카페 잡음 호스트 차단)
    if used_url:
        from core.media_fetcher import _is_blocked_url_or_meta

        u_low = used_url.lower()
        if _is_blocked_url_or_meta(used_url, topic_title) or any(
            nh in u_low
            for nh in (
                "blogfiles.naver.net",
                "cafefiles.naver.net",
                "postfiles.pstatic.net",
                "pinimg.com",
            )
        ):
            issues.append("광고/로고/무관 출처 의심")
            score -= 35

    score = max(0, min(100, score))
    return len(issues) == 0, issues, score


def check_text_and_layout_quality(slides: list, tpl_key: str) -> dict[int, list[str]]:
    """전 장 대본의 스포일러·빈 슬라이드·중복·문장 끝 잘림(...)·고아 글자 여부를 점검합니다."""
    issues_by_idx: dict[int, list[str]] = {}
    seen: set[str] = set()
    spoiler_terms = ("정답은 바로", "1위는 바로", "결론부터 공개")

    for idx, slide in enumerate(slides):
        row_issues: list[str] = []
        txt = (getattr(slide, "title_or_body", "") or "").strip()
        if not txt:
            row_issues.append("빈 슬라이드")
        else:
            norm = " ".join(txt.split())
            if norm in seen:
                row_issues.append("중복 문구")
            seen.add(norm)

            if idx == 0 and any(sp in norm for sp in spoiler_terms):
                row_issues.append("1번 장 결론 스포일러 노출")
            if idx > 0 and re.search(r"[.]{2,}$|…$", norm):
                row_issues.append("문장 끝 잘림(...)")

            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            if len(lines) >= 2 and len(lines[-1]) == 1:
                row_issues.append("마지막 줄 1글자 외톨이")

        if row_issues:
            issues_by_idx[idx] = row_issues
    return issues_by_idx


def _auto_fix_text_issues(slides: list, tpl_key: str) -> None:
    """자동 보정 가능한 문구 결함(말줄임 잘림·고아 글자)을 즉시 다듬습니다."""
    from core.command_engine import _finalize_slide_sentences
    from core.kalcopy_presets import DEFAULT_TEMPLATE, shape_slides

    _finalize_slide_sentences(slides, tpl_key)
    if tpl_key != DEFAULT_TEMPLATE:
        shape_slides(slides, tpl_key)


def evaluate_carousel(
    cfg,
    used_urls: Optional[dict[int, list[str]]] = None,
    tpl_key: str = "default",
    auto_retried_slides: Optional[list[int]] = None,
) -> CarouselQAReport:
    """현재 CarouselConfig 상태의 전 장 품질 성적표를 계산합니다."""
    used_urls = used_urls or {}
    text_issues_map = check_text_and_layout_quality(cfg.slides, tpl_key)
    slide_results: list[SlideQAResult] = []
    failed_imgs: list[int] = []
    summary_issues: list[str] = []
    total_score = 0
    has_any_photo = any(
        bool(getattr(s, "image_path", "")) and Path(str(getattr(s, "image_path", ""))).exists()
        for s in cfg.slides
    )
    style_key = normalize_image_style(getattr(cfg, "image_style", "photo"))

    for idx, slide in enumerate(cfg.slides):
        u_list = used_urls.get(idx) or []
        u = u_list[-1] if u_list else ""
        img_ok, img_issues, img_score = check_image_quality(
            slide.image_path,
            topic_title=cfg.topic_title,
            used_url=u,
            image_style=cfg.image_style,
            slide=slide, slide_number=idx + 1,
        )
        t_issues = text_issues_map.get(idx, [])
        t_ok = len(t_issues) == 0
        s_score = max(0, img_score - len(t_issues) * 12)
        all_issues = img_issues + t_issues
        passed = img_ok and t_ok
        if not img_ok:
            failed_imgs.append(idx)
        for iss in all_issues:
            summary_issues.append(f"{idx + 1}번 장: {iss}")
        slide_results.append(
            SlideQAResult(
                index=idx,
                passed=passed,
                image_ok=img_ok,
                text_ok=t_ok,
                issues=all_issues,
                score=s_score,
            )
        )
        total_score += s_score

    avg_score = int(round(total_score / max(1, len(cfg.slides))))
    all_passed = len(failed_imgs) == 0 and all(sr.text_ok for sr in slide_results)
    if all_passed:
        badge = f"✓ 자동 검수 통과 (바로 업로드 가능 · {max(90, avg_score)}/100점)"
    elif failed_imgs:
        first_bad = failed_imgs[0] + 1
        badge = f"⚠ 확인 권장: {first_bad}번 장 이미지 교체 추천 ({avg_score}/100점)"
    else:
        badge = f"⚠ 확인 권장: 문구 확인 필요 ({avg_score}/100점)"

    return CarouselQAReport(
        passed=all_passed,
        score=avg_score,
        badge_text=badge,
        failed_image_slides=failed_imgs,
        slide_results=slide_results,
        summary_issues=summary_issues,
        auto_retried_slides=list(auto_retried_slides or []),
    )


def run_auto_qa_and_retry(
    out_dir: Path,
    cfg,
    used_urls: dict[int, list[str]],
    tpl_key: str = "default",
    max_retries: int = 1,
) -> CarouselQAReport:
    """전 장 자동 검수를 수행하고, 불량 이미지 장은 최대 2회 자동 재수집/재생성한 뒤 성적표를 저장합니다."""
    # Image QA reports text issues without rewriting approved copy.
    report = evaluate_carousel(cfg, used_urls=used_urls, tpl_key=tpl_key)
    retried: list[int] = []

    if (
        report.failed_image_slides
        and normalize_image_style(cfg.image_style) != "typo_card"
        and (getattr(cfg, "auto_fetch_media", True) or getattr(cfg, "use_ai_images", False))
    ):
        from core.carousel_maker import regenerate_single_slide_image

        def _file_hash(p: str) -> str:
            try:
                return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16] if p and Path(p).exists() else ""
            except Exception as exc:
                logging.warning("이미지 해시 계산 실패(%s): %s", p, exc)
                return ""

        for idx in list(report.failed_image_slides):
            # 다른 장이 이미 쓴 사진(주소·내용)도 제외해야 같은 사진이 여러 장에 반복되지 않는다
            if getattr(cfg.slides[idx], "visual_type", "") in ("review","generated"):
                continue
            excl_urls = [u for lst in used_urls.values() for u in (lst or [])]
            excl_hashes: list[str] = [h for h in (_file_hash(s.image_path) for j, s in enumerate(cfg.slides) if j != idx) if h]
            for _attempt in range(max_retries):
                slide = cfg.slides[idx]
                if slide.image_path and Path(slide.image_path).exists():
                    try:
                        h = hashlib.sha256(Path(slide.image_path).read_bytes()).hexdigest()[:16]
                        excl_hashes.append(h)
                    except Exception as exc:
                        logging.debug("이전 이미지 해시 계산 건너뜀: %s", exc)
                try:
                    _out_file, new_img_path, new_url, _sheet = regenerate_single_slide_image(
                        out_dir,
                        cfg,
                        idx,
                        exclude_urls=excl_urls,
                        exclude_hashes=excl_hashes,
                    )
                    if new_url:
                        excl_urls.append(new_url)
                        used_urls.setdefault(idx, []).append(new_url)
                    if idx not in retried:
                        retried.append(idx)
                    ok_now, _iss, _sc = check_image_quality(
                        new_img_path,
                        topic_title=cfg.topic_title,
                        used_url=new_url,
                        image_style=cfg.image_style,
                        slide=slide, slide_number=idx + 1,
                    )
                    if ok_now:
                        break
                except Exception as exc:
                    logging.warning("자동 QA %d번 장 재수집 실패: %s", idx + 1, exc)
                    notes = getattr(cfg, "generation_notes", None)
                    if isinstance(notes, list):
                        notes.append(f"{idx + 1}번 장 사진 다시 찾기 실패: {exc}")
                    break

        report = evaluate_carousel(cfg, used_urls=used_urls, tpl_key=tpl_key, auto_retried_slides=retried)

    try:
        (out_dir / "auto_qa_report.json").write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        logging.debug("auto_qa_report.json 저장 건너뜀: %s", exc)
    return report


def load_qa_report(out_dir: Path) -> Optional[CarouselQAReport]:
    """폴더에 저장된 auto_qa_report.json을 불러옵니다."""
    p = out_dir / "auto_qa_report.json"
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return CarouselQAReport.from_dict(data)
    except Exception as exc:
        logging.debug("auto_qa_report.json 로드 실패: %s", exc)
    return None

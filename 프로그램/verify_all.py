"""핵심 기능 자동 테스트 + GUI 전 탭 스크린샷 캡처 + 4:5 캐러셀 샘플 생성 검증."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

import app_paths
from core.adb_manager import AdbManager, find_adb_executable
from core.carousel_maker import (
    CarouselConfig,
    SlideSpec,
    check_carousel_rules,
    generate_carousel_folder,
    load_all_commands,
)
from core.command_engine import execute_builtin_command
from core.connectors import (
    fetch_volcanokit_topics,
    generate_slide_background_image,
    load_connectors_config,
    save_connectors_config,
    test_jev_search_connection,
)
from core.cookie_worker import CookieConfig, CookieWorker
from core.scheduler_manager import compute_jittered_time, create_schedule, load_schedules, save_schedules
from core.settings_manager import check_tool_status, load_app_settings, save_app_settings
from core.storage import load_progress, load_touch_zones, save_touch_zones
from core.topic_recommender import _is_duplicate_against, _tokenize, generate_topic_recommendations, recommend_topics, search_topics
from main import DARK_QSS, InstaAutoStudioMainWindow
from ui.folder_opener import output_dir, resolve_target_folder
from ui.tab_content import AISettingsDialog


def run_core_tests() -> Path:
    app_paths.ensure_dirs()

    # 1. ADB 탐지
    adb_exe = find_adb_executable()
    assert adb_exe and adb_exe.exists(), "adb.exe가 설치되지 않았습니다."
    adb_live = AdbManager(dry_run=False)
    ver = adb_live.get_version()
    assert "Android Debug Bridge" in ver, f"ADB 버전 확인 실패: {ver}"
    print(f"[PASS] ADB 탐지: {adb_exe} ({ver})")

    adb_sim = AdbManager(dry_run=True)
    sim_devs = adb_sim.list_devices_sorted()
    assert len(sim_devs) >= 1, "시뮬레이션 기기 목록 실패"
    ok_auto, eps_auto, msg_auto = adb_sim.auto_discover_and_connect_wireless()
    assert ok_auto and len(eps_auto) >= 1, f"드라이런 자동 무선 연결 실패: {msg_auto}"
    print(f"[PASS] ADB 드라이런 기기 조회/자동무선연결: {len(sim_devs)}대 ({msg_auto})")

    # 2. 랜덤 좌표 저장/로드
    test_serial = "TEST-VERIFY-01"
    zones = load_touch_zones(test_serial)
    zones["릴스_넘기기_영역"] = [200, 450, 880, 1750]
    save_touch_zones(test_serial, zones)
    reloaded = load_touch_zones(test_serial)
    assert reloaded["릴스_넘기기_영역"] == [200, 450, 880, 1750], "랜덤 좌표 저장/로드 불일치"
    print("[PASS] 랜덤 좌표 저장/로드")

    # 3. 명령문 8개 코드 내장 로드 + 8/8 자동 실행 실전 테스트
    cmds = load_all_commands()
    assert len(cmds) == 8, f"명령문 개수 불일치: {len(cmds)}"
    for c in cmds:
        assert len(c["content"]) >= 40, f"명령문 {c['id']} 내용 누락"
    print(f"[PASS] 명령문 {len(cmds)}개 코드 내장 + 원문 검증 완료")

    prev_schedules = load_schedules()
    try:
        test_inputs = {
            "01": ("자동차 정비", {"test_mode": True}),
            "02": ("https://youtu.be/example 전세 사기 계약 직전 꼭 봐야 할 특약", {}),
            "03": ("임대차 보증금 반환 지연 대응", {"baseline_topic": "생활 법률·실전 대처"}),
            "04": ("겨울철 자동차 배터리 방전 막는 3가지 습관", {}),
            "05": ("최근 화제가 된 임대인 보증금 미반환 분쟁", {}),
            "06": ("잔잔한 정보 음악 | 오늘 내용 꼭 저장해 두세요", {}),
            "07": ("해외에서 조회수 100만 넘긴 한국 지하철 환승 시스템", {}),
            "08": ("07:00", {}),
        }
        e2e_sheet_path = None
        for cid, (u_in, extra) in test_inputs.items():
            res = execute_builtin_command(cid, user_input=u_in, account_name="다시보기 연구소", extra=extra)
            assert res.ok, f"명령 {cid} 실행 실패: {res.summary}"
            if cid in {"02", "03", "04", "05", "07"}:
                assert len(res.slides) >= 7, f"명령 {cid} 슬라이드 7장 미만: {len(res.slides)}"
                assert res.checker_ok, f"명령 {cid} 검사기 실패: {res.checker_issues}"
            if cid == "02":
                cfg_cmd = CarouselConfig(
                    account_name="다시보기 연구소",
                    topic_title=res.topic_title,
                    mode=res.mode_label,
                    source_link=res.source_link,
                    slides=res.slides,
                )
                _, cmd_paths, e2e_sheet_path = generate_carousel_folder(
                    cfg_cmd, out_root=app_paths.CAPTURE_DIR / "cmd02_e2e_carousel"
                )
                assert len(cmd_paths) >= 7 and e2e_sheet_path.exists()
        print(f"[PASS] 명령문 01~08 전체 자동 실행 8/8 PASS (명령 02 E2E 시트: {e2e_sheet_path})")
    finally:
        save_schedules(prev_schedules)

    # 4. 캐러셀 4:5 (1080x1350) 7장 생성 + 검사기
    slides = [
        SlideSpec("경찰서에서 오라고 했다고?\n무조건 바로 가면\n안 되는 진짜 이유..", "바로 가면", ""),
        SlideSpec("모르는 번호나 문자로\n경찰 출석 요구를 받으면\n당황해서 바로 가기 쉬움", "출석 요구", ""),
        SlideSpec("하지만 초기 진술 한마디가\n사건 전체 방향을 바꾸므로\n신중하게 움직여야 함", "초기 진술", ""),
        SlideSpec("법적으로 정당한 사유가 있으면\n출석 날짜와 시간을\n충분히 조율할 수 있음", "조율", ""),
        SlideSpec("무작정 가서 불리한 말을 남기면\n나중에 뒤집기 어렵다는 점이\n가장 큰 문제로 꼽힘", "불리한 말", ""),
        SlideSpec("먼저 어떤 혐의인지 확인하고\n정보공개 청구 등으로\n내용부터 파악하는 게 핵심임", "내용부터 파악", ""),
        SlideSpec("오늘 핵심은 당황하지 말고\n날짜를 미룬 뒤 준비해서\n출석하라는 것임", "날짜를 미룬 뒤", ""),
    ]
    ok_rule, issues = check_carousel_rules(slides)
    assert ok_rule, f"명령 02 검사기 실패: {issues}"
    cfg = CarouselConfig(
        account_name="다시보기 연구소",
        topic_title="검증용_샘플_캐러셀",
        mode="유튜브 재가공",
        source_link="",
        slides=slides,
    )
    out_dir, paths, sheet_path = generate_carousel_folder(cfg, out_root=app_paths.CAPTURE_DIR / "sample_carousel")
    assert len(paths) == 7 and sheet_path.exists(), "캐러셀 7장 또는 시트 생성 실패"
    from PIL import Image
    with Image.open(paths[0]) as im:
        assert im.size == (1080, 1350), f"비율 오류: {im.size}"
    print(f"[PASS] 4:5 (1080x1350) 7장 캐러셀 + 접촉시트 생성: {sheet_path}")

    # 5. 스케줄러 정시 고정 방지 흔들기
    eff = compute_jittered_time("08:00", 7)
    hh, mm, ss = map(int, eff.split(":"))
    assert mm % 5 != 0 and 1 <= ss <= 59, f"정시/5분 단위 흔들기 미적용: {eff}"
    sched = create_schedule("쿠키 작업", test_serial, "@test", "08:00", 7, 15)
    assert sched.enabled and sched.next_effective_time
    print(f"[PASS] 스케줄러 흔들기: 08:00 -> {eff}")

    # 6. 진행상태 JSON 로드
    prog = load_progress()
    assert prog.get("현재_단계") == 1 and len(prog.get("단계", {})) == 9
    print("[PASS] 진행상태.json 로드 (1~9단계)")

    # 7. 쿠키 작업 드라이런 실행 테스트
    logs: list[str] = []
    done_flag = []
    worker = CookieWorker(CookieConfig(serial=test_serial, account="@test", topic="법률", preset_name="2분 시험", duration_minutes=2, dry_run=True))
    worker.log_signal.connect(logs.append)
    worker.finished_signal.connect(lambda ok, msg: done_flag.append((ok, msg)))
    worker.run()  # 동기 실행 테스트
    assert done_flag and done_flag[0][0] is True and len(logs) >= 5, f"쿠키 시뮬레이션 실패: {done_flag}"
    print(f"[PASS] 쿠키 작업 시뮬레이션 ({len(logs)}줄 로그)")

    # 8. 오늘의 자동 소재 추천 엔진 테스트 (실시간 RSS/폴백 + 중복 차단 + 연예인 카테고리)
    rec = generate_topic_recommendations(target_count=8, use_network=True, use_ai=False, timeout=8)
    assert 6 <= len(rec.items) <= 8, f"추천 개수 범위 초과/미달: {len(rec.items)}"
    for item in rec.items:
        assert item.cmd_id in {"02", "04", "05", "07"}, f"잘못된 명령문 번호: {item.cmd_id}"
        assert item.title and item.thumbnail_hook and item.source
        assert item.duplicate_status == "중복 없음"
    celeb_items = [it for it in rec.items if it.mode_label == "연예인"]
    assert len(celeb_items) >= 1, "연예인 카테고리 추천 소재 누락"
    rec_offline = generate_topic_recommendations(target_count=8, use_network=False, use_ai=False)
    assert any(it.mode_label == "연예인" for it in rec_offline.items), "오프라인 연예인 카테고리 폴백 누락"
    dup_sig = [("전세 계약 직전 등기부등본 위험 신호", _tokenize("전세 계약 직전 등기부등본 위험 신호"))]
    assert _is_duplicate_against("전세 계약 직전 등기부등본 위험 신호", dup_sig), "중복 소재 차단 실패"

    # 8-0. 연속 2회 새로고침 실시간 교체 테스트 (직전 제목 제외 → 절반 이상 새 소재 교체)
    rec_r1 = recommend_topics(target_count=8, use_network=True, use_ai=False, timeout=8, refresh_seq=1)
    r1_titles = {it.title.strip().lower() for it in rec_r1.items}
    rec_r2 = recommend_topics(
        target_count=8,
        use_network=True,
        use_ai=False,
        timeout=8,
        exclude_titles=list(r1_titles),
        refresh_seq=2,
    )
    r2_titles = {it.title.strip().lower() for it in rec_r2.items}
    diff_count = len(r2_titles - r1_titles)
    assert diff_count >= 4, f"연속 2회 새로고침 교체 부족: DIFF_COUNT={diff_count} (< 4)"
    assert rec_r2.refreshed_at and ":" in rec_r2.refreshed_at, f"갱신 시각 누락: {rec_r2.refreshed_at}"
    assert rec_r2.refresh_seq == 2, f"새로고침 회차 불일치: {rec_r2.refresh_seq}"

    rec_off_1 = recommend_topics(target_count=8, use_network=False, use_ai=False, refresh_seq=1)
    rec_off_2 = recommend_topics(
        target_count=8,
        use_network=False,
        use_ai=False,
        exclude_titles=[it.title for it in rec_off_1.items],
        refresh_seq=2,
    )
    off_diff = len({it.title.strip().lower() for it in rec_off_2.items} - {it.title.strip().lower() for it in rec_off_1.items})
    assert off_diff >= 4, f"오프라인 연속 2회 새로고침 교체 부족: DIFF_COUNT={off_diff}"
    print(f"[PASS] 연속 2회 새로 추천 받기 교체 검증 (실시간 DIFF_COUNT={diff_count}/8 · 오프라인 DIFF_COUNT={off_diff}/8 · 시각={rec_r2.refreshed_at})")

    # 8-1. 실시간 키워드 소재 검색 엔진 테스트 (뉴스·이슈 / 유튜브 / 제브서치)
    sr_offline = search_topics("시니어 건강", source="전체", use_network=False)
    assert sr_offline.items == [] and "시니어 건강" in sr_offline.note, "오프라인 검색 응답 형식 오류"
    sr_live = search_topics("시니어 건강", source="전체", use_network=True, timeout=8)
    assert "시니어 건강" in sr_live.note
    if sr_live.items:
        for it in sr_live.items:
            assert it.cmd_id in {"02", "05"}, f"검색 결과 명령문 번호 오류: {it.cmd_id}"
            assert it.title and it.thumbnail_hook and it.source
    print(f"[PASS] 실시간 키워드 검색 ('시니어 건강': {len(sr_live.items)}건, 수집={sr_live.rss_count}건)")
    print(f"[PASS] 자동 소재 추천 {len(rec.items)}건 (연예인={len(celeb_items)}건, RSS={rec.rss_count}, 제외={rec.excluded_count})")

    # 9. [7. 연결 · 설정] 통합 설정 저장/재로딩 + 외부 도구 탐지 테스트
    prev_app_cfg = load_app_settings()
    try:
        test_cfg = load_app_settings()
        test_cfg["topic"]["include_keywords"] = "테스트키워드"
        test_cfg["topic"]["exclude_keywords"] = "제외테스트"
        test_cfg["custom_connections"].append({"name": "테스트웹", "target": "https://example.com"})
        save_app_settings(test_cfg)
        reloaded_cfg = load_app_settings()
        assert reloaded_cfg["topic"]["include_keywords"] == "테스트키워드", "7탭 키워드 저장/재로딩 실패"
        assert any(c.get("name") == "테스트웹" for c in reloaded_cfg["custom_connections"]), "사용자 연결 저장 실패"
    finally:
        save_app_settings(prev_app_cfg)

    adb_ok, adb_path, _, adb_note = check_tool_status("adb")
    assert adb_ok and adb_path, f"7탭 ADB 상태 확인 실패: {adb_note}"
    _ff_ok, _ff_p, _, ff_note = check_tool_status("ffmpeg")
    _yt_ok, _yt_p, _, yt_note = check_tool_status("yt-dlp")
    assert ff_note and yt_note, "외부 도구 상태 확인 응답 누락"
    print(f"[PASS] 7탭 설정 저장/재로딩 & 외부 도구 탐지 (ADB={adb_ok}, FFmpeg={_ff_ok}, yt-dlp={_yt_ok})")

    # 10. 통합 커넥터 설정 저장/로드, 역할 선택, 제브서치 폴백, 이미지 엔진 폴백 테스트
    prev_conn = load_connectors_config()
    try:
        test_conn = load_connectors_config()
        test_conn["roles"]["topic_engine"] = "jev_search"
        test_conn["roles"]["writer_engine"] = "openai"
        test_conn["roles"]["image_engine"] = "builtin"
        test_conn["jev_search"]["base_url"] = "http://127.0.0.1:59999"  # 미동작 포트 폴백 테스트
        save_connectors_config(test_conn, sync_ai_settings=False)
        reloaded_conn = load_connectors_config()
        assert reloaded_conn["roles"]["topic_engine"] == "jev_search"
        assert reloaded_conn["roles"]["writer_engine"] == "openai"
        assert reloaded_conn["roles"]["image_engine"] == "builtin"

        jev_ok, jev_msg = test_jev_search_connection("http://127.0.0.1:59999", timeout=1)
        assert not jev_ok and "자동 전환" in jev_msg, f"제브서치 폴백 문구 오류: {jev_msg}"
        vk_ok, vk_rows, _ = fetch_volcanokit_topics(["전세"], timeout=1)
        assert not vk_ok and vk_rows == [], "오프라인 볼케이노킷 폴백 실패"

        img_ok, img_p, img_msg = generate_slide_background_image(
            "테스트", app_paths.CAPTURE_DIR / "fallback_test.png", cfg=reloaded_conn
        )
        assert not img_ok and img_p == "" and "내장" in img_msg, f"이미지 폴백 오류: {img_msg}"
    finally:
        save_connectors_config(prev_conn, sync_ai_settings=False)
    print("[PASS] 통합 커넥터 저장/로드 · 역할 선택 · 제브서치 폴백 · 이미지 폴백 통과")

    # 11. 완성 폴더 경로 해석 단위 테스트 (실제 탐색기 실행 없이 경로 로직만 검증)
    base_out = output_dir()
    assert base_out.exists() and base_out == app_paths.OUTPUT_DIR, f"기본 결과물 폴더 오류: {base_out}"
    assert resolve_target_folder(None) == base_out
    assert resolve_target_folder("") == base_out
    assert resolve_target_folder(base_out / "__non_existent_folder_12345__") == base_out
    assert resolve_target_folder(out_dir) == out_dir
    assert resolve_target_folder(paths[0]) == out_dir
    print(f"[PASS] 완성 폴더 경로 해석 단위 테스트 ({base_out}, 생성폴더={out_dir.name})")

    # 12. 이미지 관련성 필터 · 한→영 시각 매핑 · 자동차/로고/게임 차단 단위 테스트
    from core.media_fetcher import extract_visual_keywords, score_candidate_relevance

    vk_shoulder = extract_visual_keywords("", topic_title="굳어가는 어깨 '오십견'…비만 치료제가 새로운 대안 될까")
    assert "shoulder pain stretching physical therapy" in vk_shoulder["en_queries"]
    assert not vk_shoulder["allow_vehicle"]
    assert score_candidate_relevance("https://cdn.autoc-one.jp/car.jpg", "Toyota Passo 자동차", vk_shoulder) < 0
    assert score_candidate_relevance("https://example.com/logo.jpg", "press logo", vk_shoulder) < 0
    assert score_candidate_relevance("https://cdn.gamemeca.com/a.jpg", "Pokemon Lucario", vk_shoulder) < 0
    assert score_candidate_relevance("https://i.ytimg.com/vi/abc12345678/maxresdefault.jpg", "오십견 어깨 스트레칭", vk_shoulder) > 0

    vk_bike = extract_visual_keywords("", topic_title="실내 자전거 20분 탔더니…기억 관련 뇌 신호 늘어나")
    assert "indoor exercise bike stationary cycling" in vk_bike["en_queries"]
    assert score_candidate_relevance("https://image.yes24.com/goods/123", "실내 봉제 인형", vk_bike) < 0
    assert score_candidate_relevance("https://i.ytimg.com/vi/xyz12345678/maxresdefault.jpg", "30분 실내자전거 운동", vk_bike) > 0

    vk_car = extract_visual_keywords("", topic_title="중고차 계약서 작성 전 침수·사고 이력 숨김 구별법")
    assert vk_car["allow_vehicle"]
    assert score_candidate_relevance("https://example.com/used_car_check.jpg", "중고차 점검", vk_car) > 0

    # v1.4.1: 1글자 부분문자열 오매칭 방지('예약' != '약') + 금연/콩팥/중년 시각 매핑
    vk_hosp = extract_visual_keywords("", topic_title="전 세계 의료진들이 한국 병원 예약·검사 속도를 부러워하는 이유")
    assert "medicine pills vitamin health" not in vk_hosp["en_queries"], "예약이 약으로 오매칭됨"
    assert "korean hospital doctor medical checkup" in vk_hosp["en_queries"]
    vk_kidney = extract_visual_keywords("", topic_title="담배 끊으면 콩팥도 웃는다…6~8년 금연하면 손상 위험 낮아져")
    assert "quit smoking cigarette health" in vk_kidney["en_queries"]
    assert "kidney medical health doctor" in vk_kidney["en_queries"]
    print("[PASS] 이미지 관련성 필터 · 자동차/로고/게임 차단 · 한영 시각 매핑 통과")

    # 12-1. 1장 단독 이미지 재생성 · 메타 저장/불러오기 단위 테스트
    from core.carousel_maker import load_carousel_meta, regenerate_single_slide_image

    loaded_cfg, _loaded_urls = load_carousel_meta(out_dir)
    assert loaded_cfg is not None and len(loaded_cfg.slides) == len(cfg.slides)
    # 로컬 테스트 이미지 2장 생성 후 2번 장(index=1)만 교체 검증
    tmp_a = out_dir / "_media_bg" / "unit_a.jpg"
    tmp_b = out_dir / "_media_bg" / "unit_b.jpg"
    tmp_a.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (600, 600), (20, 120, 220)).save(tmp_a, format="JPEG")
    Image.new("RGB", (600, 600), (220, 80, 40)).save(tmp_b, format="JPEG")
    loaded_cfg.slides[1].image_path = str(tmp_a)
    from unittest.mock import patch

    seen_kw: dict = {}

    def _fake_select(**kw):
        seen_kw.update(kw)
        return {0: (str(tmp_b), "https://example.com/unit_b.jpg")}

    # 재수집은 Vision 검수를 거치는 select_images_for_slides 경로로만 가야 한다(검수 없는 옛 경로 금지)
    with patch("core.image_pipeline.select_images_for_slides", side_effect=_fake_select) as mock_sel:
        out_f, new_p, used_u, sheet_f = regenerate_single_slide_image(
            out_dir, loaded_cfg, slide_index=1, custom_query="새 장면", exclude_urls=["https://example.com/unit_a.jpg"]
        )
        assert mock_sel.called
        assert "https://example.com/unit_a.jpg" in seen_kw.get("exclude_urls", [])
        assert seen_kw["slides"][0].visual_query_en == "새 장면" and not seen_kw["slides"][0].image_path
        assert new_p == str(tmp_b) and used_u == "https://example.com/unit_b.jpg"
        assert out_f.exists() and sheet_f.exists()
    print("[PASS] 1장 단독 이미지 재생성 · 메타 복원 · 제외 URL 중복 방지 단위 테스트 통과")

    # 8. 연결된 클로드/GPT 자동 활성화 · 역할 승격 · 쿠키 카테고리 탐색 테스트
    from core.connectors import (
        auto_promote_roles,
        default_connectors_config,
        has_connected_image_ai,
        resolve_role_ai,
    )
    from core.cookie_worker import (
        COOKIE_CATEGORIES,
        build_instagram_tag_url,
        is_post_matching_category,
        parse_cookie_keywords,
        parse_uiautomator_screen,
    )

    promo_cfg = default_connectors_config()
    promo_cfg["roles"]["writer_engine"] = "builtin"
    promo_cfg["roles"]["image_engine"] = "builtin"
    promo_cfg["openai"]["api_key"] = "sk-test-dummy-1234"
    promoted, promo_notes = auto_promote_roles(promo_cfg)
    assert promoted["roles"]["writer_engine"] == "auto", "OpenAI 키 저장 시 글 담당 자동 전환 실패"
    assert promoted["roles"]["image_engine"] == "openai", "OpenAI 키 저장 시 이미지 담당 자동 전환 실패"
    assert promoted["image_gen"]["auto_generate_bg"] is True, "AI 대본 맞춤 이미지 자동 활성화 실패"
    assert len(promo_notes) >= 2
    has_img, img_eng, _ = has_connected_image_ai(promoted)
    assert has_img and img_eng == "openai"

    prov_w, _, _, desc_w = resolve_role_ai("writer")
    assert isinstance(desc_w, str) and len(desc_w) > 0

    assert len(COOKIE_CATEGORIES) >= 9
    kws = parse_cookie_keywords("senior_health", "")
    assert "시니어건강" in kws and "어깨스트레칭" in kws
    tag_url = build_instagram_tag_url("시니어건강")
    assert tag_url.startswith("https://www.instagram.com/explore/tags/") and tag_url.endswith("/")

    cw_logs: list[str] = []
    cw = CookieWorker(
        CookieConfig(
            serial="SIM-TEST-01",
            account="test_acc",
            topic="",
            preset_name="2분 시험 모드",
            duration_minutes=1,
            dry_run=True,
            category_key="senior_health",
            category_label="시니어 · 건강",
            category_keywords="시니어건강, 어깨스트레칭",
            include_category_search=True,
        )
    )
    cw.log_signal.connect(cw_logs.append)
    cw.run()
    joined_cw = "\n".join(cw_logs)
    assert "시니어 · 건강" in joined_cw, "쿠키 작업 로그에 선택 카테고리 누락"
    assert "https://www.instagram.com/explore/tags/" in joined_cw, "쿠키 작업 해시태그 탐색 URL 누락"

    # 쿠키 카테고리 일치 판별기 + uiautomator 화면 파서 단위 테스트
    ok_health, _ = is_post_matching_category("시니어 어깨 오십견 스트레칭 하루 5분 #건강", "senior_health", "시니어건강")
    assert ok_health, "시니어·건강 게시물이 통과되지 않았습니다."
    ok_car, _ = is_post_matching_category("신차 스포츠카 시승기 튜닝 배기음 #자동차", "senior_health", "시니어건강")
    assert not ok_car, "자동차 무관 게시물이 차단되지 않았습니다."
    ok_bad, _ = is_post_matching_category("시니어 건강 공구 할인코드 문의DM #광고", "senior_health", "시니어건강")
    assert not ok_bad, "광고/공구 차단 키워드가 걸러지지 않았습니다."
    ok_empty, _ = is_post_matching_category("", "senior_health", "시니어건강")
    assert not ok_empty, "빈 화면 텍스트가 차단되지 않았습니다."

    sample_xml = (
        '<hierarchy rotation="0">'
        '<node text="60대 무릎 관절 보호 운동 #시니어건강" content-desc="" clickable="false" selected="false" bounds="[40,1200][900,1300]" />'
        '<node text="" content-desc="좋아요" resource-id="com.instagram.android:id/row_feed_button_like" clickable="true" selected="false" bounds="[920,1420][1020,1520]" />'
        '<node text="" content-desc="저장됨" resource-id="com.instagram.android:id/row_feed_button_save" clickable="true" selected="true" bounds="[920,1760][1020,1860]" />'
        '</hierarchy>'
    )
    parsed_ui = parse_uiautomator_screen(sample_xml)
    assert "무릎" in parsed_ui["screen_text"]
    assert parsed_ui["like_btn"] == {"x": 970, "y": 1470, "selected": False}
    assert parsed_ui["save_btn"] == {"x": 970, "y": 1810, "selected": True}

    # 벤치마킹 패치: 명령 04 슬라이드별 image_prompt 생성 확인
    cmd04_res = execute_builtin_command(
        "04",
        "실내 자전거 20분 탔더니 기억 관련 뇌 신호 늘어나",
        extra={"skip_network_snippet": True},
    )
    assert cmd04_res.ok and len(cmd04_res.slides) >= 7
    assert all(bool((s.image_prompt or "").strip()) for s in cmd04_res.slides), "슬라이드별 image_prompt 누락"
    print("[PASS] 클로드·GPT 자동 역할 연동 및 쿠키 카테고리 탐색 단위 테스트 통과")

    # 칼카피 4대 프리셋 + 글꼴/글자 크기 선택 단위 테스트 (기존 저장값은 끝에 원복)
    from core import font_manager as _fm
    from core.kalcopy_presets import KALCOPY_TEMPLATES, render_kalcopy_slide, shape_slides
    from core.settings_manager import get_design_settings, save_design_settings

    prev_design = get_design_settings()
    try:
        assert len(_fm.detect_installed_korean_fonts()) >= 3, "PC 한글 글꼴 탐지 실패"
        assert _fm.font_scale_value("large") > _fm.font_scale_value("normal"), "글자 크기 배율 오류"
        for tkey in KALCOPY_TEMPLATES:
            saved = save_design_settings(tkey, "", "xlarge")
            assert saved["template"] == tkey and saved["font_scale"] == "xlarge", f"{tkey} 설정 저장 실패"
            assert get_design_settings()["template"] == tkey
            res_t = execute_builtin_command("04", "실내 자전거 20분 탔더니 기억 관련 뇌 신호 늘어나", extra={"skip_network_snippet": True})
            assert res_t.ok and len(res_t.slides) >= 7
            fp_t = _fm.resolve_font_path("", tkey)
            assert fp_t, f"{tkey}: 기본 글꼴 없음"
            cfg_t = CarouselConfig("테스트", "견본", "정보성", "", slides=res_t.slides, auto_fetch_media=False)
            for i in (0, 1, len(res_t.slides) - 1):
                im_t = render_kalcopy_slide(cfg_t, i, len(res_t.slides), fp_t, _fm.font_scale_value("xlarge"), tkey)
                assert im_t.size == (1080, 1350), f"{tkey} {i}장 크기 오류"
        shaped = [SlideSpec("가" * 60, "", "")] * 3
        shape_slides(shaped, "story")
        assert all(len(ln) <= 18 for ln in shaped[1].title_or_body.splitlines()[:2]), "대본 줄 정리 실패"
    finally:
        save_design_settings(prev_design["template"], prev_design["font_path"], prev_design["font_scale"])
    print("[PASS] 칼카피 4대 프리셋 · 글꼴/글자 크기 선택 단위 테스트 통과")

    # 6) AI 모델 상향 · 구버전 마이그레이션 · Claude CLI 모델 매핑 검증
    from core.connectors import (
        CLAUDE_MODELS,
        DEFAULT_CLAUDE_MODEL,
        GEMINI_IMAGE_MODELS,
        GEMINI_TEXT_MODELS,
        OPENAI_TEXT_MODELS,
        _migrate_legacy_model_fields,
        default_connectors_config,
        map_claude_cli_model,
    )

    assert CLAUDE_MODELS[0] == "최신 자동 (CLI 기본)" and "claude-fable-5-2" in CLAUDE_MODELS and "claude-opus-5-5" in CLAUDE_MODELS and "claude-sonnet-5-5" in CLAUDE_MODELS
    assert DEFAULT_CLAUDE_MODEL == "최신 자동 (CLI 기본)"
    assert "gpt-6.2-sol" in OPENAI_TEXT_MODELS and "gpt-6.2" in OPENAI_TEXT_MODELS and "gpt-5" in OPENAI_TEXT_MODELS
    assert "gemini-2.5-pro" in GEMINI_TEXT_MODELS and "gemini-2.5-flash-image-preview" in GEMINI_IMAGE_MODELS
    assert map_claude_cli_model("claude-opus-5-5") == "claude-opus-5-5"
    assert map_claude_cli_model("최신 자동 (CLI 기본)") == ""
    assert map_claude_cli_model("") == ""
    legacy_cfg = default_connectors_config()
    legacy_cfg["claude"]["model"] = "claude-3-5-haiku-latest"
    legacy_cfg["openai"]["text_model"] = "gpt-4o-mini"
    assert _migrate_legacy_model_fields(legacy_cfg) is True
    assert legacy_cfg["claude"]["model"] == "최신 자동 (CLI 기본)"
    assert legacy_cfg["openai"]["text_model"] == "gpt-4.1"
    print("[PASS] 최신 AI 모델 상향 · 구버전 자동 마이그레이션 · CLI 매핑 단위 테스트 통과")

    # v1.5.0 프로급 디테일 (wrap_korean_balanced, auto_fit_font_size, trim_letterbox, auto_qa_gate) 단위 테스트
    from PIL import Image, ImageDraw
    from core.auto_qa_gate import check_image_quality, check_text_and_layout_quality, evaluate_carousel
    from core.carousel_maker import find_korean_bold_font
    from core.kalcopy_presets import _font, auto_fit_font_size, wrap_korean_balanced
    from core.media_fetcher import trim_letterbox

    tmp_im = Image.new("RGB", (600, 400), (20, 80, 140))
    tmp_draw = ImageDraw.Draw(tmp_im)
    fp_test = find_korean_bold_font()
    f_test = _font(fp_test, 60)
    wrapped = wrap_korean_balanced(tmp_draw, "담배 끊으면 콩팥도 웃는다 6~8년 금연하면 손상 위험 낮아져", f_test, 460)
    assert len(wrapped) >= 2
    assert all("위\n험" not in "\n".join(wrapped) and len(ln.strip()) > 2 for ln in wrapped), f"단어 쪼개짐/고아 글자: {wrapped}"

    fit_lines, _fit_f, fit_sz = auto_fit_font_size(
        tmp_draw,
        "전 세계 의료진들이 한국 병원 예약과 검사 속도를 부러워하는 결정적 이유를 데이터로 확인",
        fp_test,
        92,
        1.0,
        460,
        3,
        max_h=300,
    )
    assert len(fit_lines) <= 3 and fit_sz <= 92

    # 레터박스 자동 제거 테스트 (상하 40px 검은 띠)
    lb = Image.new("RGB", (400, 300), (0, 0, 0))
    lb_draw = ImageDraw.Draw(lb)
    lb_draw.rectangle([0, 45, 400, 255], fill=(60, 140, 200))
    trimmed = trim_letterbox(lb)
    assert trimmed.size[1] <= 220, f"레터박스 제거 실패: {trimmed.size}"

    # auto_qa_gate 테스트 (단색 불량 이미지 감지 + 정상 이미지 통과)
    solid_p = app_paths.CAPTURE_DIR / "_test_solid_bad.jpg"
    Image.new("RGB", (600, 600), (30, 30, 30)).save(solid_p, format="JPEG")
    ok_bad, iss_bad, _ = check_image_quality(str(solid_p), "테스트")
    assert not ok_bad and any("단색" in x for x in iss_bad), f"단색 불량 감지 실패: {iss_bad}"
    solid_p.unlink(missing_ok=True)

    good_p = app_paths.CAPTURE_DIR / "_test_good_photo.jpg"
    g_im = Image.new("RGB", (800, 600), (40, 90, 150))
    gd = ImageDraw.Draw(g_im)
    for k in range(0, 800, 40):
        gd.line([(k, 0), (k + 20, 600)], fill=(230, 210, 120), width=4)
        gd.rectangle([k, (k * 3) % 500, k + 30, ((k * 3) % 500) + 40], fill=(200, 80, 90))
    g_im.save(good_p, format="JPEG")
    ok_good, iss_good, sc_good = check_image_quality(str(good_p), "테스트")
    assert ok_good and sc_good >= 90, f"정상 이미지 오탐: {iss_good}"
    good_p.unlink(missing_ok=True)

    qa_slides = [
        SlideSpec("지금 화제의 건강 정보", "건강", ""),
        SlideSpec("담배를 끊으면 손상 위험이 낮아집니다", "손상 위험", ""),
    ]
    assert check_text_and_layout_quality(qa_slides, "default") == {}
    rep_qa = evaluate_carousel(
        CarouselConfig(account_name="테스트", topic_title="금연", mode="정보성", source_link="", image_style="typo_card", slides=qa_slides),
        tpl_key="default",
    )
    assert rep_qa.passed and "통과" in rep_qa.badge_text
    print("[PASS] v1.5.0 wrap_korean_balanced · auto_fit_font_size · trim_letterbox · auto_qa_gate 단위 테스트 통과")

    return sheet_path


def capture_gui_tabs() -> list[Path]:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_QSS)
    icon_path = app_paths.APP_ICON_ICO if app_paths.APP_ICON_ICO.exists() else app_paths.APP_ICON_PNG
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    win = InstaAutoStudioMainWindow()
    win.show()

    captured: list[Path] = []
    # 1) 소재 · 제작 허브(탭 2: 고급 대본 직접 입력)에서 명령 02 자동 실행 준비
    win.navigate_to("content")
    win.tab_content.inner_tabs.setCurrentIndex(2)
    win.tab_content.list_cmds.setCurrentRow(1)  # 02_유튜브재가공
    win.tab_content.txt_hub_input.setPlainText("전세 사기 계약 직전 꼭 봐야 할 특약 3가지")
    win.tab_content.on_execute_hub_command(auto_render=False)

    def _wait_content_worker(timeout_sec: float = 120.0) -> None:
        deadline = time.time() + timeout_sec
        while win.tab_content.is_busy() and time.time() < deadline:
            QApplication.processEvents()
            time.sleep(0.02)
        for _ in range(5):
            QApplication.processEvents()
            time.sleep(0.01)

    def capture_sequence() -> None:
        _wait_content_worker()
        if win.topic_panel._worker is not None and win.topic_panel._worker.isRunning():
            win.topic_panel._worker.wait(10000)
        QApplication.processEvents()
        if win.topic_panel._result is None:
            win.topic_panel.set_recommendation_result(
                generate_topic_recommendations(target_count=8, use_network=False, use_ai=False)
            )
        win.navigate_to("home")
        QApplication.processEvents()
        p_home = app_paths.CAPTURE_DIR / "ui_home.png"
        win.grab().save(str(p_home))
        captured.append(p_home)

        # 추천 카드 [이 소재로 바로 만들기] 원클릭(auto_render=True) -> 4단계 완성 + 썸네일 미리보기 + 업로드 이동 버튼 캡처
        if win.topic_panel._result and win.topic_panel._result.items:
            first_item = win.topic_panel._result.items[0]
            win.navigate_to("content")
            win.tab_content.run_from_recommendation(
                {
                    "cmd_id": first_item.cmd_id,
                    "title": first_item.title,
                    "thumbnail_hook": first_item.thumbnail_hook,
                    "source": first_item.source,
                    "source_link": first_item.source_link,
                },
                auto_render=True,
            )
            _wait_content_worker()
            assert win.tab_content.result_preview_card.isVisible(), "결과 미리보기 카드가 표시되지 않았습니다."
            assert win.tab_content.lbl_qa_badge.isVisible(), "자동 검수 성적표 배지가 표시되지 않았습니다."
            assert win.tab_content.btn_preview_open_folder.isVisible(), "미리보기 [완성 폴더 바로 열기] 버튼 누락"
            assert win.tab_content.btn_editor_open_folder is not None, "편집기 [완성 폴더 바로 열기] 버튼 누락"
            assert win.tab_upload.btn_open_folder is not None, "업로드 [완성 폴더 열기] 버튼 누락"
            assert win.btn_sidebar_open_folder.isVisible(), "사이드바 [완성 폴더 열기] 버튼 누락"
            assert win.home_page.btn_home_open_folder is not None, "홈 [완성 폴더 바로 열기] 버튼 누락"
            p_one = app_paths.CAPTURE_DIR / "ui_topic_oneclick_3tab.png"
            win.grab().save(str(p_one))
            captured.append(p_one)
            p_qa_card = app_paths.CAPTURE_DIR / "ui_qa_badge_card.png"
            win.tab_content.result_preview_card.grab().save(str(p_qa_card))
            captured.append(p_qa_card)

            win.tab_content.inner_tabs.setCurrentIndex(1)
            QApplication.processEvents()
            p_ed_regen = app_paths.CAPTURE_DIR / "ui_tab_3_editor_regen.png"
            win.grab().save(str(p_ed_regen))
            captured.append(p_ed_regen)
            win.tab_content.inner_tabs.setCurrentIndex(0)
            QApplication.processEvents()

            # [바로 폰으로 업로드하러 가기 →] 클릭 동작 검증
            win.tab_content.btn_preview_upload.click()
            QApplication.processEvents()
            assert win.stack.currentWidget() is win._page_map["upload"], "업로드 탭 이동 실패"
            p_upload = app_paths.CAPTURE_DIR / "ui_upload_progress.png"
            win.grab().save(str(p_upload))
            captured.append(p_upload)

        win.navigate_to("content")
        win.topic_panel.set_filter("연예인")
        QApplication.processEvents()
        p_celeb = app_paths.CAPTURE_DIR / "ui_topic_celeb.png"
        win.grab().save(str(p_celeb))
        captured.append(p_celeb)

        win.topic_panel.set_filter("전체")
        QApplication.processEvents()
        p_hub = app_paths.CAPTURE_DIR / "ui_content.png"
        win.grab().save(str(p_hub))
        captured.append(p_hub)

        # 칼카피 템플릿 · 글꼴 · 글자 크기 선택기 3곳 캡처 (시니어 · 크게로 선택해 세 곳이 함께 바뀌는지 확인)
        from core.settings_manager import get_design_settings as _gds, save_design_settings as _sds

        prev_d = _gds()
        try:
            win.navigate_to("content")
            win.tab_content.inner_tabs.setCurrentIndex(0)
            sel = win.tab_content.kalcopy_selector
            sel.cmb_template.setCurrentIndex(sel.cmb_template.findData("senior"))
            sel.cmb_scale.setCurrentIndex(sel.cmb_scale.findData("large"))
            QApplication.processEvents()
            assert _gds()["template"] == "senior" and _gds()["font_scale"] == "large", "선택기 즉시 저장 실패"
            assert win.tab_settings.kalcopy_selector.cmb_template.currentData() == "senior", "연결·설정 선택기 동기화 실패"
            assert win.tab_scheduler.kalcopy_selector.cmb_scale.currentData() == "large", "자동 제작 선택기 동기화 실패"
            for nav, shot in (("content", "ui_kalcopy_content.png"), ("scheduler", "ui_kalcopy_auto.png"), ("settings", "ui_kalcopy_settings.png")):
                win.navigate_to(nav)
                if nav == "settings":
                    win.tab_settings.conn_tabs.setCurrentIndex(2)
                QApplication.processEvents()
                p_k = app_paths.CAPTURE_DIR / shot
                win.grab().save(str(p_k))
                captured.append(p_k)
        finally:
            _sds(prev_d["template"], prev_d["font_path"], prev_d["font_scale"])
            win.tab_content.kalcopy_selector.load_from_settings()

        # 키워드 검색창 + 실제 검색 결과 카드 캡처
        win.topic_panel.ed_search.setText("시니어 건강")
        win.topic_panel.set_search_result(search_topics("시니어 건강", source="전체", use_network=True, timeout=8))
        QApplication.processEvents()
        p_search = app_paths.CAPTURE_DIR / "ui_topic_search.png"
        win.grab().save(str(p_search))
        captured.append(p_search)
        win.topic_panel.reset_to_recommendations()

        win.tab_content.inner_tabs.setCurrentIndex(1)
        QApplication.processEvents()
        p_ed = app_paths.CAPTURE_DIR / "ui_tab_3_editor.png"
        win.grab().save(str(p_ed))
        captured.append(p_ed)

        win.tab_content.inner_tabs.setCurrentIndex(2)
        QApplication.processEvents()
        p_hub_adv = app_paths.CAPTURE_DIR / "ui_tab_3_hub.png"
        win.grab().save(str(p_hub_adv))
        captured.append(p_hub_adv)

        win.navigate_to("cookie")
        idx_cat = win.tab_cookie.cmb_category.findData("senior_health")
        if idx_cat >= 0:
            win.tab_cookie.cmb_category.setCurrentIndex(idx_cat)
        win.tab_cookie.log_section.set_expanded(True)
        win.tab_cookie.log_view.setPlainText(
            "=== 쿠키 작업 시작 [시뮬레이션(연습)] | 카테고리: 시니어 · 건강 | 키워드: 시니어건강, 어깨스트레칭, 노후건강 ===\n"
            "  └ 카테고리 탐색 이동: #시니어건강 (https://www.instagram.com/explore/tags/%EC%8B%9C%EB%8B%88%EC%96%B4%EA%B1%B4%EA%B0%95/)"
        )
        win.tab_cookie.progress_card.set_step(
            2, 55, "▶ 3단계: [시니어 · 건강] '#시니어건강' 탐색 중... (01분 12초 남음)", active_label="쿠키 진행 (01분 12초 남음)"
        )
        QApplication.processEvents()
        p_cookie = app_paths.CAPTURE_DIR / "ui_cookie.png"
        win.grab().save(str(p_cookie))
        captured.append(p_cookie)

        win.navigate_to("devices")
        win.tab_devices.btn_phone_guide.setChecked(True)
        QApplication.processEvents()
        assert win.tab_devices.guide_panel.isVisible(), "폰 설정 방법 고정 패널이 표시되지 않았습니다."
        p_devices = app_paths.CAPTURE_DIR / "ui_devices.png"
        win.grab().save(str(p_devices))
        captured.append(p_devices)

        win.navigate_to("scheduler")
        QApplication.processEvents()
        p_sched = app_paths.CAPTURE_DIR / "ui_auto_make.png"
        win.grab().save(str(p_sched))
        captured.append(p_sched)

        dlg = AISettingsDialog(win)
        dlg.show()
        QApplication.processEvents()
        p_ai = app_paths.CAPTURE_DIR / "ui_ai_settings.png"
        dlg.grab().save(str(p_ai))
        dlg.close()
        captured.append(p_ai)

        # [연결 · 설정] 화면 4개 연결 창 캡처
        win.navigate_to("settings")
        for cmb in (
            win.tab_settings.cmb_claude_model,
            win.tab_settings.cmb_openai_text,
            win.tab_settings.cmb_openai_image,
            win.tab_settings.cmb_gemini_text,
            win.tab_settings.cmb_gemini_image,
        ):
            assert cmb.isEditable(), "AI 모델 콤보박스 직접 입력(setEditable) 누락"
        assert "claude-sonnet-4-6" in [
            win.tab_settings.cmb_claude_model.itemText(i)
            for i in range(win.tab_settings.cmb_claude_model.count())
        ], "클로드 최신 모델 목록 누락"

        win.tab_settings.conn_tabs.setCurrentIndex(0)
        QApplication.processEvents()
        p_set_top = app_paths.CAPTURE_DIR / "ui_tab_7_settings_top.png"
        win.grab().save(str(p_set_top))
        captured.append(p_set_top)

        win.tab_settings.conn_tabs.setCurrentIndex(1)
        QApplication.processEvents()
        p_set_jev = app_paths.CAPTURE_DIR / "ui_tab_7_jev_search.png"
        win.grab().save(str(p_set_jev))
        captured.append(p_set_jev)

        win.tab_settings.conn_tabs.setCurrentIndex(2)
        QApplication.processEvents()
        p_set_img = app_paths.CAPTURE_DIR / "ui_tab_7_image_gen.png"
        win.grab().save(str(p_set_img))
        captured.append(p_set_img)

        win.tab_settings.conn_tabs.setCurrentIndex(3)
        QApplication.processEvents()
        p_set_bot = app_paths.CAPTURE_DIR / "ui_tab_7_settings_bottom.png"
        win.grab().save(str(p_set_bot))
        captured.append(p_set_bot)

        win.close()
        app.quit()

    QTimer.singleShot(1800, capture_sequence)
    app.exec()
    print(f"[PASS] GUI 화면 캡처 {len(captured)}장 완료")
    return captured


if __name__ == "__main__":
    sheet = run_core_tests()
    caps = capture_gui_tabs()
    print("ALL_VERIFIED", sheet, [str(c) for c in caps])

"""폰 자동 업로드 백그라운드 실행기 — 책 7장·8장 및 명령 06 반영."""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QThread, Signal

import app_paths
from core.adb_manager import AdbManager
from core.storage import (
    append_upload_log,
    is_folder_already_uploaded,
)


@dataclass
class UploadJob:
    serial: str
    account: str
    folder_path: Path
    music_keyword: str
    caption: str
    practice_before_share: bool = True  # 공유 직전까지 연습 모드
    step_confirm: bool = True  # 단계별 확인
    dry_run: bool = False  # 시뮬레이션 모드
    skip_if_screen_on: bool = True
    clean_gallery_after: bool = True


class UploadWorker(QThread):
    """결과물 캐러셀 폴더를 폰으로 전송하고 인스타 앱 업로드 순서를 실행합니다."""

    log_signal = Signal(str)
    progress_signal = Signal(int, int, str)  # step_idx, percent, status_text
    step_confirm_signal = Signal(str)
    finished_signal = Signal(bool, str)

    def __init__(self, jobs: list[UploadJob], parent=None) -> None:
        super().__init__(parent)
        self.jobs = jobs
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()

    def approve_next_step(self) -> None:
        self._pause_event.set()

    def _wait_step(self, step_name: str, need_confirm: bool) -> bool:
        if self._stop_event.is_set():
            return False
        if need_confirm:
            self._pause_event.clear()
            self.step_confirm_signal.emit(step_name)
            while not self._pause_event.is_set():
                if self._stop_event.is_set():
                    return False
                time.sleep(0.15)
        return not self._stop_event.is_set()

    def run(self) -> None:
        all_ok = True
        for job_idx, job in enumerate(self.jobs, start=1):
            if self._stop_event.is_set():
                all_ok = False
                break
            ok = self._run_single_job(job, job_idx, len(self.jobs))
            if not ok:
                all_ok = False
            if job_idx < len(self.jobs) and not self._stop_event.is_set():
                gap = random.uniform(2.5, 5.0) if job.dry_run else random.uniform(25.0, 60.0)
                self.log_signal.emit(f"다음 계정 작업 전 {gap:.1f}초 자연스럽게 대기합니다...")
                time.sleep(gap)

        if self._stop_event.is_set():
            self.finished_signal.emit(False, "사용자가 업로드를 중지했습니다.")
        elif all_ok:
            self.finished_signal.emit(True, f"총 {len(self.jobs)}건 절차 종료 · 게시 여부는 실행 로그에서 확인하세요.")
        else:
            self.finished_signal.emit(False, "일부 작업이 건너뛰어졌거나 중단되었습니다. 로그를 확인해 주세요.")

    def _run_single_job(self, job: UploadJob, idx: int, total: int) -> bool:
        from core.channel_style import ready
        if not ready(job.folder_path):
            self.log_signal.emit("업로드 보류 · 사진 출처, 최종 검수 기록 또는 파일 변경 여부를 확인하세요.")
            return False
        folder_name = job.folder_path.name
        if is_folder_already_uploaded(folder_name):
            self.log_signal.emit(f"[중복 방지] '{folder_name}'은(는) 이미 업로드 기록에 있어 건너뜁니다.")
            return False

        slides = sorted(
            [p for p in job.folder_path.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png") and "시트" not in p.name]
        )
        if not slides:
            self.log_signal.emit("전송할 이미지가 없습니다. 이 경로는 동영상 업로드를 지원하지 않습니다.")
            return False
        if len(slides) < 7:
            self.log_signal.emit(f"[경고] '{folder_name}' 이미지가 {len(slides)}장입니다. (책 원칙: 최소 7장 이상)")

        adb = AdbManager(dry_run=job.dry_run)
        mode_str = "시뮬레이션" if job.dry_run else ("연습(공유 직전 멈춤)" if job.practice_before_share else "실제 업로드")

        self.log_signal.emit(
            f"=== [{idx}/{total}] {mode_str} | 폰: {job.serial} | 계정: {job.account or '미지정'} | 폴더: {folder_name} ({len(slides)}장) ==="
        )

        if job.skip_if_screen_on and not job.dry_run and adb.is_screen_interactive(job.serial):
            self.log_signal.emit("[건너뜀] 폰 화면이 켜져 있어 사용자가 사용 중인 것으로 판단해 건너뜁니다.")
            return False

        # 1단계: 폰 갤러리로 사진 전송
        self.progress_signal.emit(0, 15, f"▶ 1단계: [{idx}/{total}] 폰으로 사진 전송 중...")
        remote_dir = f"/sdcard/Pictures/InstaAutoStudio/{folder_name}"
        ok, pushed, msg = adb.push_folder_images(job.serial, job.folder_path, remote_dir)
        self.log_signal.emit(f"[1/6 사진 전송] {msg}")
        if not ok:
            return False
        if not self._wait_step("1단계(사진 전송) 완료 → 다음(인스타 열기)으로 갈까요?", job.step_confirm and not job.dry_run):
            return False

        # 2단계: 인스타 열기 + 로그인 계정 확인 화면 캡처
        self.progress_signal.emit(1, 35, f"▶ 2단계: [{idx}/{total}] 인스타 열기 및 계정 확인 중...")
        if not job.dry_run:
            adb.wake_screen(job.serial)
            time.sleep(0.7)
        opened, msg = adb.open_instagram(job.serial)
        if not opened:
            self.log_signal.emit("Instagram 실행 실패: " + msg)
            return False
        time.sleep(random.uniform(1.8, 3.2) if not job.dry_run else 0.4)
        cap1 = app_paths.CAPTURE_DIR / f"upload_{job.serial.replace(':', '_')}_01_home.png"
        c_ok, c_msg = adb.capture_screen(job.serial, cap1)
        self.log_signal.emit(f"[2/6 계정 확인] 인스타 실행 및 화면 캡처: {c_msg}")
        if not job.dry_run and not c_ok:
            self.log_signal.emit("화면 확인 실패 · 자동 터치 중단")
            return False
        if not self._wait_step("2단계(로그인 계정 확인) 완료 → 다음(+ 게시물 선택)으로 갈까요?", job.step_confirm and not job.dry_run):
            return False

        if job.dry_run:
            self.log_signal.emit("시뮬레이션 종료 · 실제 공유 및 게시 기록 없음")
            return True
        self.progress_signal.emit(2, 72, "휴대폰에서 계정과 사진 순서, 비율, 설명을 확인하세요.")
        self.log_signal.emit(f"휴대폰에서 {job.account} 확인 후 {len(slides)}장 선택 · 음원: {job.music_keyword} · 설명: {job.caption}")
        if not self._wait_step("휴대폰에서 사진을 선택하고 공유 직전까지 준비한 뒤 진행하세요.", True):
            return False
        if job.practice_before_share:
            self.log_signal.emit("연습 종료 · 게시하지 않았습니다.")
            return True
        if not self._wait_step("휴대폰에서 공유하고 실제 게시 완료를 확인한 경우에만 진행하세요. 실패 시 중지하세요.", True):
            return False
        append_upload_log(phone=job.serial, account=job.account or "미지정", folder_name=folder_name,
                          slide_count=len(slides), music=job.music_keyword, confirmed="사용자 확인", memo="휴대폰 직접 공유")
        return True

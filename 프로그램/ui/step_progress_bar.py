"""공용 4단계 시각 진행 바 위젯 (대기 · 진행 중 · 완료 · 오류)."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
)


def format_elapsed(seconds: float) -> str:
    """경과 시간을 '1분 05초' 처럼 읽기 쉽게."""
    s = max(0, int(seconds))
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    if h:
        return f"{h}시간 {m:02d}분 {s:02d}초"
    if m:
        return f"{m}분 {s:02d}초"
    return f"{s}초"


_BADGE_STYLES = {
    "idle": (
        "background-color: #F1F5F9; color: #64748B; border: 1px solid #E2E8F0; "
        "border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: 600;"
    ),
    "active": (
        "background-color: #2563EB; color: #FFFFFF; border: 1px solid #1D4ED8; "
        "border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: bold;"
    ),
    "done": (
        "background-color: #16A34A; color: #FFFFFF; border: 1px solid #15803D; "
        "border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: bold;"
    ),
    "error": (
        "background-color: #DC2626; color: #FFFFFF; border: 1px solid #B91C1C; "
        "border-radius: 8px; padding: 6px 10px; font-size: 12px; font-weight: bold;"
    ),
}

_STATUS_TEXT_COLORS = {
    "idle": "#334155",
    "active": "#1D4ED8",
    "done": "#15803D",
    "error": "#DC2626",
}

_BAR_CHUNK_COLORS = {
    "idle": "#94A3B8",
    "active": "#2563EB",
    "done": "#16A34A",
    "error": "#DC2626",
}


class StepProgressCard(QFrame):
    """4단계 수평 스텝 배지(①→②→③→④) + 퍼센트 바 + 큰 상태 안내문 카드."""

    def __init__(
        self,
        steps: list[str],
        title: str = "진행 현황",
        default_status: str = "버튼을 누르면 단계별 진행 상황이 여기에 실시간으로 표시됩니다.",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._step_titles = list(steps)
        self._default_status = default_status
        self._current_step = -1
        self._state = "idle"

        self.setObjectName("StepProgressCard")
        self.setStyleSheet(
            "QFrame#StepProgressCard { background-color: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 12px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        # 상단: 제목 + 현재 상태 큰 글씨 안내문 + 퍼센트 배지
        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        self.lbl_title = QLabel(title)
        self.lbl_title.setStyleSheet(
            "background-color: #EEF2FF; color: #4338CA; border-radius: 6px; "
            "padding: 3px 8px; font-size: 11px; font-weight: bold;"
        )
        top_row.addWidget(self.lbl_title)

        self.lbl_status = QLabel(default_status)
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("font-size: 14px; font-weight: bold; color: #334155;")
        top_row.addWidget(self.lbl_status, 1)

        self.lbl_percent = QLabel("0%")
        self.lbl_percent.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_percent.setMinimumWidth(52)
        self.lbl_percent.setStyleSheet(
            "background-color: #F1F5F9; color: #475569; border-radius: 8px; "
            "padding: 3px 8px; font-size: 12px; font-weight: bold;"
        )
        top_row.addWidget(self.lbl_percent)

        # 진행 시간: 시작부터 지금까지 + 현재 단계에서 보낸 시간. 끝나면 걸린 시간을 남긴다.
        self.lbl_time = QLabel("")
        self.lbl_time.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_time.setStyleSheet(
            "background-color: #F8FAFC; color: #334155; border: 1px solid #E2E8F0; border-radius: 8px; "
            "padding: 3px 8px; font-size: 12px; font-weight: bold;"
        )
        self.lbl_time.hide()
        top_row.addWidget(self.lbl_time)
        root.addLayout(top_row)
        self._started: float | None = None
        self._step_started: float | None = None
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)

        # 중단: 4단계 수평 스텝 배지 (① → ② → ③ → ④)
        steps_row = QHBoxLayout()
        steps_row.setSpacing(6)
        self._badges: list[QLabel] = []
        for idx, step_name in enumerate(self._step_titles):
            badge = QLabel(f"○ {idx + 1}. {step_name}")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setMinimumHeight(32)
            badge.setStyleSheet(_BADGE_STYLES["idle"])
            self._badges.append(badge)
            steps_row.addWidget(badge, 1)

            if idx < len(self._step_titles) - 1:
                arrow = QLabel("→")
                arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
                arrow.setFixedWidth(16)
                arrow.setStyleSheet("color: #94A3B8; font-size: 13px; font-weight: bold;")
                steps_row.addWidget(arrow)
        root.addLayout(steps_row)

        # 하단: 퍼센트 진행률 바
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(10)
        self._apply_bar_style("idle")
        root.addWidget(self.progress_bar)

    def _apply_bar_style(self, state: str) -> None:
        chunk = _BAR_CHUNK_COLORS.get(state, "#2563EB")
        self.progress_bar.setStyleSheet(
            "QProgressBar { background-color: #E2E8F0; border: none; border-radius: 5px; }"
            f"QProgressBar::chunk {{ background-color: {chunk}; border-radius: 5px; }}"
        )
        pct_bg = "#EFF6FF" if state == "active" else ("#DCFCE7" if state == "done" else ("#FEE2E2" if state == "error" else "#F1F5F9"))
        pct_fg = _STATUS_TEXT_COLORS.get(state, "#475569")
        self.lbl_percent.setStyleSheet(
            f"background-color: {pct_bg}; color: {pct_fg}; border-radius: 8px; "
            "padding: 3px 8px; font-size: 12px; font-weight: bold;"
        )
        self.lbl_status.setStyleSheet(
            f"font-size: 14px; font-weight: bold; color: {_STATUS_TEXT_COLORS.get(state, '#334155')};"
        )

    def _tick(self) -> None:
        if self._started is None:
            return
        now = time.monotonic()
        text = f"⏱ 진행 {format_elapsed(now - self._started)}"
        if self._step_started is not None and len(self._badges) > 1:
            text += f" · 이 단계 {format_elapsed(now - self._step_started)}"
        self.lbl_time.setText(text)
        self.lbl_time.show()

    def _stop_clock(self, prefix: str) -> None:
        self._clock.stop()
        if self._started is not None:
            self.lbl_time.setText(f"{prefix} {format_elapsed(time.monotonic() - self._started)}")
            self.lbl_time.show()
        self._started = None
        self._step_started = None

    def elapsed_text(self) -> str:
        return self.lbl_time.text()

    def reset(self, status_text: str | None = None) -> None:
        self._current_step = -1
        self._state = "idle"
        self._clock.stop()
        self._started = None
        self._step_started = None
        self.lbl_time.hide()
        for idx, badge in enumerate(self._badges):
            badge.setText(f"○ {idx + 1}. {self._step_titles[idx]}")
            badge.setStyleSheet(_BADGE_STYLES["idle"])
        self.progress_bar.setValue(0)
        self.lbl_percent.setText("0%")
        self.lbl_status.setText(status_text if status_text is not None else self._default_status)
        self._apply_bar_style("idle")

    def set_step(
        self,
        step_index: int,
        percent: int | None = None,
        status_text: str = "",
        active_label: str | None = None,
    ) -> None:
        n = len(self._badges)
        step_index = max(0, min(n - 1, step_index))
        now = time.monotonic()
        if self._state != "active" or self._started is None:
            self._started = now
            self._step_started = now
        elif step_index != self._current_step:
            self._step_started = now
        if not self._clock.isActive():
            self._clock.start()
        self._current_step = step_index
        self._state = "active"

        for idx, badge in enumerate(self._badges):
            base = self._step_titles[idx]
            if idx < step_index:
                badge.setText(f"✓ {idx + 1}. {base}")
                badge.setStyleSheet(_BADGE_STYLES["done"])
            elif idx == step_index:
                label = active_label if active_label else f"{base} 중..."
                badge.setText(f"▶ {idx + 1}. {label}")
                badge.setStyleSheet(_BADGE_STYLES["active"])
            else:
                badge.setText(f"○ {idx + 1}. {base}")
                badge.setStyleSheet(_BADGE_STYLES["idle"])

        if percent is None:
            percent = int(((step_index + 0.5) / max(1, n)) * 100)
        percent = max(0, min(100, int(percent)))
        self.progress_bar.setValue(percent)
        self.lbl_percent.setText(f"{percent}%")
        if status_text:
            self.lbl_status.setText(status_text)
        self._apply_bar_style("active")
        self._tick()

    def set_completed(self, status_text: str = "✓ 모든 단계가 완료되었습니다!") -> None:
        self._current_step = len(self._badges) - 1
        self._state = "done"
        for idx, badge in enumerate(self._badges):
            badge.setText(f"✓ {idx + 1}. {self._step_titles[idx]}")
            badge.setStyleSheet(_BADGE_STYLES["done"])
        self.progress_bar.setValue(100)
        self.lbl_percent.setText("100%")
        self.lbl_status.setText(status_text)
        self._apply_bar_style("done")
        self._stop_clock("✓ 걸린 시간")

    def set_error(self, step_index: int | None = None, status_text: str = "✕ 오류가 발생했습니다.") -> None:
        n = len(self._badges)
        if step_index is None:
            step_index = max(0, self._current_step)
        step_index = max(0, min(n - 1, step_index))
        self._current_step = step_index
        self._state = "error"

        for idx, badge in enumerate(self._badges):
            base = self._step_titles[idx]
            if idx < step_index:
                badge.setText(f"✓ {idx + 1}. {base}")
                badge.setStyleSheet(_BADGE_STYLES["done"])
            elif idx == step_index:
                badge.setText(f"✕ {idx + 1}. {base} 오류")
                badge.setStyleSheet(_BADGE_STYLES["error"])
            else:
                badge.setText(f"○ {idx + 1}. {base}")
                badge.setStyleSheet(_BADGE_STYLES["idle"])

        self.lbl_status.setText(status_text)
        self._apply_bar_style("error")
        self._stop_clock("멈춘 시점")

    def current_step(self) -> int:
        return self._current_step

"""Windows 콘솔 창(CMD/PowerShell) 깜빡임 없이 외부 프로세스를 실행하는 공용 유틸리티."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any, Optional, Sequence


def no_window_flags(extra_flags: int = 0) -> int:
    """Windows에서 CREATE_NO_WINDOW 플래그를 반환합니다."""
    base = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    return base | extra_flags


def run_hidden(
    cmd: Sequence[str],
    *,
    timeout: int = 30,
    capture_output: bool = True,
    text: bool = True,
    encoding: Optional[str] = "utf-8",
    errors: Optional[str] = "replace",
    cwd: Optional[Path | str] = None,
    check: bool = False,
    extra_flags: int = 0,
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any]:
    """콘솔 창 없이 동기 외부 명령을 실행합니다(stdin=DEVNULL, timeout 기본 적용)."""
    run_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "capture_output": capture_output,
        "text": text,
        "timeout": timeout,
        "check": check,
        "creationflags": no_window_flags(extra_flags),
    }
    if text:
        run_kwargs["encoding"] = encoding
        run_kwargs["errors"] = errors
    if cwd is not None:
        run_kwargs["cwd"] = str(cwd)
    run_kwargs.update(kwargs)
    if "input" in run_kwargs and run_kwargs["input"] is not None:
        run_kwargs.pop("stdin", None)
    return subprocess.run(list(cmd), **run_kwargs)


def popen_hidden(
    cmd: Sequence[str],
    *,
    cwd: Optional[Path | str] = None,
    extra_flags: int = 0,
    **kwargs: Any,
) -> subprocess.Popen[Any]:
    """콘솔 창 없이 백그라운드 외부 프로세스를 시작합니다."""
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "creationflags": no_window_flags(extra_flags),
    }
    if cwd is not None:
        popen_kwargs["cwd"] = str(cwd)
    popen_kwargs.update(kwargs)
    return subprocess.Popen(list(cmd), **popen_kwargs)

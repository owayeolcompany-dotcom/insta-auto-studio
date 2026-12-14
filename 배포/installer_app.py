"""인스타 오토 스튜디오 (Insta Auto Studio) 원클릭 단독 설치 프로그램.

- 일반 실행: 쉬운 한국어 Windows 설치 마법사 창 표시
- /SILENT 또는 /VERYSILENT: 화면 없이 자동 설치 (자동 업데이트용)
- /DIR="경로": 설치 경로 지정
- /RESTARTAPPLICATIONS: 설치 완료 후 자동 실행
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

APP_NAME = "인스타 오토 스튜디오"
EXE_NAME = "인스타_오토_스튜디오.exe"


def default_install_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app) / "InstaAutoStudio"


def find_payload_zip() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    for cand in sorted((base / "payload").glob("*.zip")):
        return cand
    for cand in sorted(base.glob("*.zip")):
        return cand
    raise FileNotFoundError("설치 패키지(payload zip)를 찾을 수 없습니다.")


def _create_shortcut(lnk_path: Path, target_exe: Path, work_dir: Path, icon_path: Path) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{str(lnk_path)}'); "
        f"$s.TargetPath = '{str(target_exe)}'; "
        f"$s.WorkingDirectory = '{str(work_dir)}'; "
        f"$s.IconLocation = '{str(icon_path)},0'; "
        "$s.Save()"
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=20,
        creationflags=flags,
        check=False,
    )


def _write_uninstaller_bat(install_dir: Path, desktop_lnk: Path, start_lnk: Path) -> Path:
    uninst = install_dir / "제거하기.bat"
    lines = [
        "@echo off",
        "chcp 65001 > nul",
        "echo 인스타 오토 스튜디오 프로그램을 제거합니다...",
        'taskkill /IM "인스타_오토_스튜디오.exe" /F > nul 2>&1',
        "timeout /t 1 /nobreak > nul",
        f'if exist "{desktop_lnk}" del /F /Q "{desktop_lnk}" > nul 2>&1',
        f'if exist "{start_lnk}" del /F /Q "{start_lnk}" > nul 2>&1',
        # 설치 폴더에는 설정·결과물·기록(사용자 데이터)도 함께 있으므로 프로그램 파일만 지운다.
        f'start "" cmd /c "timeout /t 2 /nobreak > nul & rmdir /S /Q ""{install_dir / "_internal"}"" & del /F /Q ""{install_dir / EXE_NAME}"" & del /F /Q ""{uninst}"""',
        f"echo 제거가 완료되었습니다. 설정과 결과물은 {install_dir} 에 남겨 두었습니다.",
        "pause",
    ]
    uninst.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    return uninst


def safe_install_dir(chosen: Path) -> Path:
    """설치 위치를 항상 'InstaAutoStudio' 전용 폴더로 만든다.

    D:\\ 나 바탕화면처럼 다른 파일이 있는 폴더를 그대로 설치 폴더로 쓰면, 제거·업데이트 때 그 안의 다른 프로그램을
    종료하거나 파일을 지울 위험이 있다.
    """
    path = Path(chosen).expanduser()
    if (path / EXE_NAME).is_file():
        return path  # 이미 설치된 위치(업데이트)는 그대로 쓴다
    if path.name.casefold() != "instaautostudio":
        path = path / "InstaAutoStudio"
    resolved = path.resolve()
    if resolved.parent == resolved or resolved == Path.home().resolve():
        raise ValueError(f"이 위치에는 설치할 수 없습니다: {resolved}")
    return path


def _stop_processes_in_dir(install_dir: Path) -> None:
    """설치 폴더 안의 파일을 쥐고 있는 프로세스(adb.exe 등)를 모두 종료한다."""
    if install_dir.name.casefold() != "instaautostudio" and not (install_dir / EXE_NAME).is_file():
        # 전용 폴더가 아니면(예: C:\) 다른 프로그램까지 끄게 되므로 아무것도 하지 않는다.
        return
    if install_dir.resolve().parent == install_dir.resolve():
        return
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    adb = install_dir / "_internal" / "bin" / "platform-tools" / "adb.exe"
    if adb.exists():
        try:
            subprocess.run(
                [str(adb), "kill-server"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                creationflags=flags,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logging.debug("adb kill-server failed: %s", exc)
    ps_script = (
        f"$d = '{str(install_dir)}'.TrimEnd('\\') + '\\'; "
        "Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith($d, "
        "[System.StringComparison]::OrdinalIgnoreCase) -and $_.Id -ne $PID } | "
        "Stop-Process -Force -ErrorAction SilentlyContinue"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            creationflags=flags,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logging.debug("process stop failed: %s", exc)
    time.sleep(0.5)


def _copy_with_retry(src_root: Path, install_dir: Path, attempts: int = 5) -> None:
    for i in range(attempts):
        try:
            shutil.copytree(src_root, install_dir, dirs_exist_ok=True)
            return
        except (shutil.Error, OSError):
            if i == attempts - 1:
                raise
            _stop_processes_in_dir(install_dir)
            time.sleep(1.0)


def perform_install(
    install_dir: Path,
    make_desktop: bool = True,
    make_startmenu: bool = True,
    launch_after: bool = False,
    progress_cb=None,
) -> Path:
    # Detect an upgrade before copying the executable, even if its shortcut was moved or removed.
    is_upgrade = (install_dir / EXE_NAME).is_file()
    if progress_cb:
        progress_cb(10, "기존 실행 중인 프로그램 확인 중...")

    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    subprocess.run(
        ["taskkill", "/IM", EXE_NAME, "/F"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=10,
        creationflags=flags,
        check=False,
    )
    time.sleep(0.5)
    _stop_processes_in_dir(install_dir)

    if progress_cb:
        progress_cb(25, "설치 파일을 푸는 중...")

    payload_zip = find_payload_zip()
    staging = install_dir.parent / f"_staging_{os.getpid()}"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(payload_zip, "r") as zf:
        zf.extractall(staging)

    entries = list(staging.iterdir())
    src_root = entries[0] if (len(entries) == 1 and entries[0].is_dir()) else staging

    install_dir.mkdir(parents=True, exist_ok=True)
    if progress_cb:
        progress_cb(60, "프로그램 파일 복사 중...")
    _copy_with_retry(src_root, install_dir)
    shutil.rmtree(staging, ignore_errors=True)

    exe_path = install_dir / EXE_NAME
    icon_path = install_dir / "_internal" / "assets" / "app_icon.ico"
    if not icon_path.exists():
        icon_path = exe_path

    desktop_lnk = Path.home() / "Desktop" / f"{APP_NAME}.lnk"
    start_lnk = (
        Path(os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"))
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / f"{APP_NAME}.lnk"
    )

    if progress_cb:
        progress_cb(85, "바로가기 및 제거기 만드는 중...")

    if make_desktop and not is_upgrade and not desktop_lnk.exists():
        _create_shortcut(desktop_lnk, exe_path, install_dir, icon_path)
    if make_startmenu:
        _create_shortcut(start_lnk, exe_path, install_dir, icon_path)
    _write_uninstaller_bat(install_dir, desktop_lnk, start_lnk)

    if progress_cb:
        progress_cb(100, "설치가 완료되었습니다!")

    if launch_after and exe_path.exists():
        subprocess.Popen(
            [str(exe_path)],
            cwd=str(install_dir),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    return exe_path


def run_gui(initial_dir: Path) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title(f"{APP_NAME} 설치")
    root.geometry("500x320")
    root.resizable(False, False)
    root.configure(bg="#0F172A")

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure("TProgressbar", troughcolor="#1E293B", background="#22C55E")

    tk.Label(
        root,
        text="인스타 오토 스튜디오 (Insta Auto Studio) 설치",
        font=("Malgun Gothic", 13, "bold"),
        fg="#93C5FD",
        bg="#0F172A",
    ).pack(pady=(16, 4))

    tk.Label(
        root,
        text="파이썬이 없는 PC에서도 바로 실행되는 단독 프로그램을 설치합니다.\n기존 설정·기록·API 키는 그대로 안전하게 보존됩니다.",
        font=("Malgun Gothic", 9),
        fg="#CBD5E1",
        bg="#0F172A",
    ).pack(pady=(0, 12))

    dir_frame = tk.Frame(root, bg="#0F172A")
    dir_frame.pack(fill="x", padx=24)
    tk.Label(dir_frame, text="설치 폴더:", font=("Malgun Gothic", 9, "bold"), fg="#F8FAFC", bg="#0F172A").pack(
        anchor="w"
    )
    row = tk.Frame(dir_frame, bg="#0F172A")
    row.pack(fill="x", pady=4)
    dir_var = tk.StringVar(value=str(initial_dir))
    entry = tk.Entry(row, textvariable=dir_var, bg="#1E293B", fg="#F8FAFC", insertbackground="#F8FAFC")
    entry.pack(side="left", fill="x", expand=True, ipady=4)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=dir_var.get())
        if chosen:
            dir_var.set(chosen)

    tk.Button(row, text="찾아보기", command=browse, bg="#334155", fg="#F8FAFC", relief="flat", padx=10).pack(
        side="left", padx=(6, 0)
    )

    opt_frame = tk.Frame(root, bg="#0F172A")
    opt_frame.pack(fill="x", padx=24, pady=8)
    var_desktop = tk.BooleanVar(value=not (initial_dir / EXE_NAME).is_file())
    var_start = tk.BooleanVar(value=True)
    var_launch = tk.BooleanVar(value=True)
    for text, var in (
        ("바탕화면에 바로가기 만들기 (최초 설치만)", var_desktop),
        ("시작 메뉴에 등록하기", var_start),
        ("설치 완료 후 바로 실행", var_launch),
    ):
        tk.Checkbutton(
            opt_frame,
            text=text,
            variable=var,
            bg="#0F172A",
            fg="#E2E8F0",
            selectcolor="#1E293B",
            activebackground="#0F172A",
            activeforeground="#FFFFFF",
            font=("Malgun Gothic", 9),
        ).pack(anchor="w")

    status_var = tk.StringVar(value="설치 준비 완료")
    tk.Label(root, textvariable=status_var, font=("Malgun Gothic", 9), fg="#38BDF8", bg="#0F172A").pack(
        pady=(2, 2)
    )
    pbar = ttk.Progressbar(root, orient="horizontal", length=450, mode="determinate", maximum=100)
    pbar.pack(pady=(0, 12))

    btn_install = tk.Button(
        root,
        text="설치 시작",
        font=("Malgun Gothic", 10, "bold"),
        bg="#2563EB",
        fg="#FFFFFF",
        relief="flat",
        padx=24,
        pady=6,
    )
    btn_install.pack()

    def start_install() -> None:
        btn_install.config(state="disabled")
        try:
            target = safe_install_dir(Path(dir_var.get().strip() or str(initial_dir)))
        except ValueError as exc:
            messagebox.showerror("설치 위치 오류", str(exc))
            btn_install.config(state="normal")
            return

        def worker() -> None:
            try:
                perform_install(
                    target,
                    make_desktop=var_desktop.get(),
                    make_startmenu=var_start.get(),
                    launch_after=var_launch.get(),
                    progress_cb=lambda pct, msg: root.after(0, lambda: (pbar.config(value=pct), status_var.set(msg))),
                )
                root.after(0, lambda: (messagebox.showinfo("설치 완료", f"설치가 완료되었습니다!\n경로: {target}"), root.destroy()))
            except Exception as exc:
                root.after(
                    0,
                    lambda: (
                        messagebox.showerror("설치 오류", f"설치 중 오류가 발생했습니다:\n{exc}"),
                        btn_install.config(state="normal"),
                    ),
                )

        threading.Thread(target=worker, daemon=True).start()

    btn_install.config(command=start_install)
    root.mainloop()
    return 0


def main() -> int:
    args = sys.argv[1:]
    silent = any(a.upper() in ("/SILENT", "/VERYSILENT", "--SILENT") for a in args)
    restart = any(a.upper() in ("/RESTARTAPPLICATIONS", "--LAUNCH") for a in args)
    no_shortcuts = any(a.upper() == "--NO-SHORTCUTS" for a in args)
    install_dir = default_install_dir()
    for a in args:
        if a.upper().startswith("/DIR="):
            install_dir = safe_install_dir(Path(a.split("=", 1)[1].strip('"')))

    if silent:
        perform_install(
            install_dir,
            make_desktop=False,
            make_startmenu=not no_shortcuts,
            launch_after=restart,
        )
        return 0
    return run_gui(install_dir)


if __name__ == "__main__":
    raise SystemExit(main())


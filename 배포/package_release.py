"""인스타 오토 스튜디오 단독 실행본(.exe), 원클릭 설치기(.exe), ZIP, SHA256SUMS.txt 자동 패키징 스크립트."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parent
ROOT_DIR = DEPLOY_DIR.parent
PROGRAM_DIR = ROOT_DIR / "프로그램"
sys.path.insert(0, str(PROGRAM_DIR))

import version  # noqa: E402

APP_NAME = "인스타_오토_스튜디오"
INSTALLER_NAME = "인스타_오토_스튜디오_설치"


def _run(cmd: list[str], cwd: Path, timeout: int = 600) -> None:
    print("[실행]", " ".join(cmd))
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        stdin=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"명령 실패 (exit={proc.returncode}): {' '.join(cmd)}")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _zip_dir(src_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(src_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(src_dir.name) / file_path.relative_to(src_dir)
                zf.write(file_path, arcname.as_posix())


def _portable_readme_text(ver: str) -> str:
    return (
        f"인스타 오토 스튜디오 v{ver} (다른 PC 바로 실행용)\n"
        "==================================================\n\n"
        "다른 PC에서도 파이썬이나 별도 프로그램을 설치하지 않고 바로 사용할 수 있습니다.\n\n"
        "[사용 방법]\n"
        "1. 압축 풀기\n"
        "   - 이 압축 파일의 '인스타_오토_스튜디오' 폴더를 원하는 곳(예: 바탕화면 또는 D:\\)에 통째로 풀어 주세요.\n\n"
        "2. 프로그램 바로 실행 (파이썬 설치 불필요)\n"
        "   - 폴더 안의 '인스타_오토_스튜디오.exe' 파일을 더블클릭하면 검은 창 없이 바로 실행됩니다.\n"
        "   - (주의: '인스타_오토_스튜디오.exe'와 '_internal' 폴더는 반드시 같은 폴더 안에 있어야 합니다.)\n\n"
        "3. 바탕화면 아이콘 만들기 (선택)\n"
        "   - 원하시면 같은 폴더 안의 '바탕화면_아이콘_만들기.bat' 파일을 1번만 더블클릭하세요.\n"
        "   - 압축을 푼 위치의 '인스타_오토_스튜디오.exe'를 가리키는 바탕화면 바로가기 아이콘이 자동으로 만들어집니다.\n\n"
        "4. 자동 업데이트 안내\n"
        "   - 새 버전이 나오면 프로그램 실행 시 자동 업데이트 안내가 뜹니다.\n"
        "   - [7. 연결 · 설정] 탭에서 GPT · 코덱스 · 클로드 · Gemini · 이미지 · 제브서치 연결 및 업데이트 확인이 가능합니다.\n"
    )


def _portable_shortcut_bat_bytes() -> bytes:
    script = (
        "@echo off\r\n"
        "chcp 65001 > nul\r\n"
        'cd /d "%~dp0"\r\n'
        'powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "'
        "$dir = (Get-Location).Path; "
        "$exe = Join-Path $dir '인스타_오토_스튜디오.exe'; "
        "$ico = Join-Path $dir '_internal\\assets\\app_icon.ico'; "
        "if (-not (Test-Path $exe)) { exit 1 }; "
        "$desktop = [Environment]::GetFolderPath('Desktop'); "
        "$lnkPath = Join-Path $desktop '인스타 오토 스튜디오.lnk'; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$sc = $ws.CreateShortcut($lnkPath); "
        "$sc.TargetPath = $exe; "
        "$sc.WorkingDirectory = $dir; "
        "if (Test-Path $ico) { $sc.IconLocation = $ico }; "
        "$sc.Save()"
        '"\r\n'
        "if %errorlevel% equ 0 (\r\n"
        "  echo 바탕화면에 '인스타 오토 스튜디오' 바로가기를 만들었습니다!\r\n"
        ") else (\r\n"
        "  echo 바로가기 생성에 실패했습니다. 인스타_오토_스튜디오.exe가 같은 폴더에 있는지 확인해 주세요.\r\n"
        ")\r\n"
        "pause\r\n"
    )
    return script.encode("utf-8")


def build_portable_zip(src_dir: Path, zip_path: Path, ver: str) -> None:
    """다른 PC에서 바로 압축 해제 후 실행할 수 있는 포터블 ZIP을 생성합니다."""
    if zip_path.exists():
        zip_path.unlink()
    readme_bytes = _portable_readme_text(ver).encode("utf-8")
    bat_bytes = _portable_shortcut_bat_bytes()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(src_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(src_dir.name) / file_path.relative_to(src_dir)
                zf.write(file_path, arcname.as_posix())
        zf.writestr(f"{src_dir.name}/사용방법_먼저읽기.txt", readme_bytes)
        zf.writestr(f"{src_dir.name}/바탕화면_아이콘_만들기.bat", bat_bytes)


def write_sha256_sums(files: list[Path], sums_path: Path) -> None:
    lines = [f"{_sha256(p)}  {p.name}" for p in files if p.is_file()]
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="인스타 오토 스튜디오 배포 빌드")
    parser.add_argument(
        "--portable-only",
        action="store_true",
        help="이미 빌드된 단독 실행 폴더로 다른 PC용 ZIP과 SHA256SUMS.txt만 생성",
    )
    args = parser.parse_args(argv)

    ver = version.APP_VERSION
    final_app_dir = DEPLOY_DIR / APP_NAME
    zip_path = DEPLOY_DIR / f"{APP_NAME}_v{ver}.zip"
    portable_zip_path = DEPLOY_DIR / f"{APP_NAME}_다른PC용_v{ver}.zip"
    final_installer = DEPLOY_DIR / f"{INSTALLER_NAME}.exe"
    sums_path = DEPLOY_DIR / "SHA256SUMS.txt"

    if args.portable_only:
        if not (final_app_dir / f"{APP_NAME}.exe").is_file():
            raise FileNotFoundError(f"빌드된 실행 폴더가 없습니다: {final_app_dir}")
        build_portable_zip(final_app_dir, portable_zip_path, ver)
        print(f"[완료] 다른 PC용 포터블 ZIP: {portable_zip_path} ({portable_zip_path.stat().st_size / (1024*1024):.1f} MB)")
        write_sha256_sums([final_installer, zip_path, portable_zip_path], sums_path)
        print(f"[완료] 무결성 해시 파일: {sums_path}")
        return 0

    print(f"=== 인스타 오토 스튜디오 v{ver} 배포 빌드 시작 ===")

    build_work = DEPLOY_DIR / "_build_work"
    build_dist = DEPLOY_DIR / "_build_dist"
    for d in (build_work, build_dist):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    icon_ico = PROGRAM_DIR / "assets" / "app_icon.ico"
    adb_dir = PROGRAM_DIR / "bin" / "platform-tools"
    checklist_md = ROOT_DIR / "05_체크리스트" / "체크리스트.md"

    # 1. PyInstaller 단독 실행 폴더 빌드 (--onedir --windowed)
    pyinstaller_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onedir",
        "--name",
        APP_NAME,
        "--icon",
        str(icon_ico),
        "--paths",
        str(PROGRAM_DIR),
        # 릴스 실제 영상 검색(함수 안에서 불러오므로 명시)
        "--hidden-import",
        "core.stock_video",
        "--hidden-import",
        "core.playlist_video",
        "--add-data",
        f"{PROGRAM_DIR / 'assets'};assets",
        "--add-data",
        f"{adb_dir};bin/platform-tools",
        "--add-data",
        f"{checklist_md};05_체크리스트",
        "--distpath",
        str(build_dist),
        "--workpath",
        str(build_work),
        "--specpath",
        str(build_work),
        str(PROGRAM_DIR / "main.py"),
    ]
    _run(pyinstaller_cmd, cwd=ROOT_DIR, timeout=600)

    built_app_dir = build_dist / APP_NAME
    final_app_dir = DEPLOY_DIR / APP_NAME
    if final_app_dir.exists():
        shutil.rmtree(final_app_dir, ignore_errors=True)
    shutil.move(str(built_app_dir), str(final_app_dir))
    print(f"[완료] 단독 실행 폴더: {final_app_dir}")

    # 2. 포터블/자동업데이트용 ZIP 및 다른 PC용 포터블 ZIP 생성
    _zip_dir(final_app_dir, zip_path)
    print(f"[완료] 배포 ZIP: {zip_path} ({zip_path.stat().st_size / (1024*1024):.1f} MB)")
    build_portable_zip(final_app_dir, portable_zip_path, ver)
    print(f"[완료] 다른 PC용 포터블 ZIP: {portable_zip_path} ({portable_zip_path.stat().st_size / (1024*1024):.1f} MB)")

    # 3. 원클릭 단독 설치 파일(.exe) 빌드
    inst_work = DEPLOY_DIR / "_inst_work"
    inst_dist = DEPLOY_DIR / "_inst_dist"
    for d in (inst_work, inst_dist):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True, exist_ok=True)

    inst_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--onefile",
        "--name",
        INSTALLER_NAME,
        "--icon",
        str(icon_ico),
        "--add-data",
        f"{zip_path};payload",
        "--distpath",
        str(inst_dist),
        "--workpath",
        str(inst_work),
        "--specpath",
        str(inst_work),
        str(DEPLOY_DIR / "installer_app.py"),
    ]
    _run(inst_cmd, cwd=DEPLOY_DIR, timeout=600)

    if final_installer.exists():
        final_installer.unlink()
    shutil.move(str(inst_dist / f"{INSTALLER_NAME}.exe"), str(final_installer))
    print(f"[완료] 원클릭 단독 설치기: {final_installer} ({final_installer.stat().st_size / (1024*1024):.1f} MB)")

    # 4. SHA256SUMS.txt 생성
    write_sha256_sums([final_installer, zip_path, portable_zip_path], sums_path)
    print(f"[완료] 무결성 해시 파일: {sums_path}")

    # 5. 임시 빌드 폴더 정리
    for d in (build_work, build_dist, inst_work, inst_dist):
        shutil.rmtree(d, ignore_errors=True)

    print("=== 모든 배포 파일 빌드 완료 ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

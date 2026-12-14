"""깃허브 Releases 기반 자동 업데이트 엔진.

- 공개/비공개(선택 토큰) GitHub Releases API 조회 (timeout=10)
- SemVer 버전 비교
- 진행률 콜백 지원 다운로드 + SHA256SUMS.txt 자동 검증
- 설치기(.exe /SILENT) 또는 포터블(.zip) 안전 교체 및 자동 재실행 (사용자 데이터 보존)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import app_paths
import version
from core.process_utils import popen_hidden
from core.storage import load_json, save_json

USER_DATA_PRESERVE_NAMES = {
    "config",
    "결과물",
    "04_진행",
    "05_체크리스트",
    "06_기록",
    "portable.flag",
    "data",
}


@dataclass
class UpdateCheckResult:
    ok: bool
    has_update: bool
    current_version: str
    latest_version: str = ""
    release_name: str = ""
    release_notes: str = ""
    html_url: str = ""
    asset_name: str = ""
    asset_url: str = ""
    asset_size: int = 0
    asset_kind: str = ""  # "exe" | "zip" | ""
    sha256_url: str = ""
    error: str = ""


def normalize_github_repo(raw: str) -> str:
    """'https://github.com/owner/repo' 또는 'owner/repo' 입력을 'owner/repo'로 정규화합니다."""
    text = (raw or "").strip()
    if not text:
        return ""
    text = re.sub(r"^https?://(www\.)?github\.com/", "", text, flags=re.IGNORECASE)
    text = text.rstrip("/")
    if text.endswith(".git"):
        text = text[:-4]
    parts = [p for p in text.split("/") if p]
    if len(parts) >= 2:
        return f"{parts[0]}/{parts[1]}"
    return ""


def parse_semver(ver: str) -> tuple[int, int, int]:
    """'v1.2.3' 또는 '1.2.3-beta' 문자열에서 (major, minor, patch) 튜플을 추출합니다."""
    cleaned = (ver or "").strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    major = int(nums[0]) if len(nums) > 0 else 0
    minor = int(nums[1]) if len(nums) > 1 else 0
    patch = int(nums[2]) if len(nums) > 2 else 0
    return (major, minor, patch)


def is_newer_version(remote_ver: str, local_ver: str) -> bool:
    return parse_semver(remote_ver) > parse_semver(local_ver)


def load_update_settings() -> dict[str, Any]:
    raw = load_json(app_paths.UPDATE_SETTINGS_JSON, {})
    return {
        "repo": normalize_github_repo(str(raw.get("repo") or version.DEFAULT_GITHUB_REPO)),
        "token": _clean_token(str(raw.get("token") or "")),
        "auto_check": bool(raw.get("auto_check", True)),
        "api_base_url": str(raw.get("api_base_url") or version.GITHUB_API_BASE).rstrip("/"),
    }


def save_update_settings(
    repo: str,
    token: str = "",
    auto_check: bool = True,
    api_base_url: str = "",
) -> dict[str, Any]:
    existing = load_update_settings()
    data = {
        "repo": normalize_github_repo(repo),
        "token": (token or "").strip(),
        "auto_check": bool(auto_check),
        "api_base_url": (api_base_url or existing.get("api_base_url") or version.GITHUB_API_BASE).rstrip("/"),
    }
    save_json(app_paths.UPDATE_SETTINGS_JSON, data)
    return data


PLACEHOLDER_VALUES = {"여기에_입력", "여기에입력", "your_token", "token"}


def _clean_token(token: str) -> str:
    """예시 값('여기에_입력')이나 비ASCII 값은 토큰이 아니므로 빈 값으로 본다."""
    t = (token or "").strip()
    if not t or t in PLACEHOLDER_VALUES or not t.isascii():
        return ""
    return t


def _token_for(url: str, token: str) -> str:
    """토큰은 GitHub API 주소(https://api.github.com)에만 보낸다. 다운로드 CDN·다른 주소로는 보내지 않는다."""
    parts = urllib.parse.urlsplit(url or "")
    if parts.scheme == "https" and (parts.hostname or "").lower() == "api.github.com":
        return _clean_token(token)
    return ""


class _NoAuthRedirect(urllib.request.HTTPRedirectHandler):
    """리다이렉트로 다른 서버에 넘어갈 때 Authorization 헤더를 지운다."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            for key in list(new.headers):
                if key.lower() == "authorization":
                    del new.headers[key]
            new.unredirected_hdrs.pop("Authorization", None)
        return new


_OPENER = urllib.request.build_opener(_NoAuthRedirect)


def _require_https(url: str) -> None:
    if urllib.parse.urlsplit(url or "").scheme != "https":
        raise ValueError(f"보안 연결(https)이 아닌 주소는 사용하지 않습니다: {url}")


def _build_headers(token: str = "", accept: str = "application/vnd.github+json") -> dict[str, str]:
    headers = {
        "User-Agent": f"{version.APP_SLUG}/{version.APP_VERSION}",
        "Accept": accept,
    }
    token = _clean_token(token)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _pick_release_assets(assets: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str, str]:
    """릴리즈 첨부 파일 중 설치기(.exe) 또는 포터블(.zip)과 SHA256SUMS.txt URL을 선택합니다."""
    sha256_url = ""
    exe_candidates: list[dict[str, Any]] = []
    zip_candidates: list[dict[str, Any]] = []

    for asset in assets:
        name = str(asset.get("name") or "")
        lower = name.lower()
        dl_url = str(asset.get("browser_download_url") or "")
        if not dl_url:
            continue
        is_mac_zip = lower.endswith(".zip") and "mac" in lower
        if lower in {"sha256sums.txt", "sha256sum.txt", "checksums.txt"}:
            sha256_url = dl_url
        elif sys.platform == "darwin":
            # 맥은 맥용 압축(InstaAutoStudio_mac_vX.zip)만 받는다
            if is_mac_zip:
                zip_candidates.append(asset)
        elif is_mac_zip:
            continue  # 윈도우는 맥용 압축을 받지 않는다
        elif lower.endswith(".exe"):
            exe_candidates.append(asset)
        elif lower.endswith(".zip"):
            zip_candidates.append(asset)

    # 1순위: 설치기 .exe (이름에 설치/setup/installer 포함 우선)
    if exe_candidates:
        exe_candidates.sort(
            key=lambda a: (
                0 if any(k in str(a.get("name", "")).lower() for k in ("설치", "setup", "installer")) else 1,
                str(a.get("name", "")),
            )
        )
        return exe_candidates[0], "exe", sha256_url

    # 2순위: 포터블 .zip
    if zip_candidates:
        return zip_candidates[0], "zip", sha256_url

    return None, "", sha256_url


def check_for_updates(
    settings: Optional[dict[str, Any]] = None,
    timeout: int = 10,
) -> UpdateCheckResult:
    """깃허브 Releases 최신 버전을 조회합니다."""
    cfg = settings or load_update_settings()
    repo = normalize_github_repo(str(cfg.get("repo") or ""))
    if not repo:
        return UpdateCheckResult(
            ok=False,
            has_update=False,
            current_version=version.APP_VERSION,
            error="깃허브 저장소 주소가 아직 설정되지 않았습니다.",
        )

    api_base = str(cfg.get("api_base_url") or version.GITHUB_API_BASE).rstrip("/")
    token = str(cfg.get("token") or "").strip()
    url = f"{api_base}/repos/{repo}/releases/latest"

    if urllib.parse.urlsplit(url).scheme != "https":
        return UpdateCheckResult(
            ok=False,
            has_update=False,
            current_version=version.APP_VERSION,
            error="업데이트 서버 주소는 https만 사용할 수 있습니다.",
        )
    req = urllib.request.Request(url, headers=_build_headers(_token_for(url, token)))
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            msg = "아직 깃허브에 올라온 배포 버전(Release)이 없거나 저장소 주소가 잘못되었습니다."
        elif exc.code in (401, 403):
            msg = f"접근 권한 오류({exc.code})입니다. 비공개 저장소라면 토큰을 확인해 주세요."
        else:
            msg = f"깃허브 응답 오류(HTTP {exc.code})"
        return UpdateCheckResult(
            ok=False,
            has_update=False,
            current_version=version.APP_VERSION,
            error=msg,
        )
    except Exception as exc:
        return UpdateCheckResult(
            ok=False,
            has_update=False,
            current_version=version.APP_VERSION,
            error=f"업데이트 확인 중 연결 오류: {exc}",
        )

    tag = str(payload.get("tag_name") or "").strip()
    if not tag:
        return UpdateCheckResult(
            ok=False,
            has_update=False,
            current_version=version.APP_VERSION,
            error="릴리즈 버전 태그(tag_name)를 찾을 수 없습니다.",
        )

    has_update = is_newer_version(tag, version.APP_VERSION)
    assets = payload.get("assets") or []
    picked, kind, sha_url = _pick_release_assets(assets)

    return UpdateCheckResult(
        ok=True,
        has_update=has_update,
        current_version=version.APP_VERSION,
        latest_version=tag.lstrip("vV"),
        release_name=str(payload.get("name") or tag),
        release_notes=str(payload.get("body") or "").strip(),
        html_url=str(payload.get("html_url") or ""),
        asset_name=str(picked.get("name") or "") if picked else "",
        asset_url=str(picked.get("browser_download_url") or "") if picked else "",
        asset_size=int(picked.get("size") or 0) if picked else 0,
        asset_kind=kind,
        sha256_url=sha_url,
    )


def _safe_url(url: str) -> str:
    """한글 등 비ASCII 파일명이 포함된 URL을 안전하게 퍼센트 인코딩합니다."""
    parts = urllib.parse.urlsplit(url)
    encoded_path = urllib.parse.quote(urllib.parse.unquote(parts.path), safe="/:@!$&'()*+,;=-._~")
    encoded_query = urllib.parse.quote(urllib.parse.unquote(parts.query), safe="=&:@!$'()*+,;/-._~")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, encoded_path, encoded_query, parts.fragment))


def _read_sha256_sums(sha256_url: str, token: str = "", timeout: int = 10) -> dict[str, str]:
    """SHA256SUMS.txt를 읽어 {파일명(소문자): 해시}를 돌려준다."""
    _require_https(sha256_url)
    req = urllib.request.Request(
        _safe_url(sha256_url), headers=_build_headers(_token_for(sha256_url, token), accept="text/plain,*/*")
    )
    with _OPENER.open(req, timeout=timeout) as resp:
        text = resp.read(1024 * 1024).decode("utf-8", errors="replace")
    sums: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([a-fA-F0-9]{64})\s+\*?(.+)$", line)
        if m:
            sums[Path(m.group(2).strip()).name.lower()] = m.group(1).lower()
    return sums


def _fetch_expected_sha256(sha256_url: str, target_filename: str, token: str = "", timeout: int = 10) -> str:
    return _read_sha256_sums(sha256_url, token, timeout).get(target_filename.lower(), "")


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 256), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def download_and_verify(
    result: UpdateCheckResult,
    dest_dir: Optional[Path] = None,
    token: str = "",
    progress_cb: Optional[Callable[[int, int], None]] = None,
    timeout: int = 120,
) -> tuple[bool, Path | None, str]:
    """업데이트 파일을 내려받고 SHA256SUMS.txt가 있으면 무결성을 검증합니다."""
    if not result.asset_url or not result.asset_name:
        return False, None, "다운로드할 설치 파일(.exe 또는 .zip)이 릴리즈에 없습니다."

    out_dir = dest_dir or (Path(tempfile.gettempdir()) / f"{version.APP_SLUG}_update")
    out_dir.mkdir(parents=True, exist_ok=True)
    dest_path = out_dir / Path(result.asset_name).name

    # 해시 목록이 없는 릴리즈는 설치하지 않는다(검증 없이 실행 파일을 돌리지 않기 위해).
    if not result.sha256_url:
        return False, None, "릴리즈에 SHA256SUMS.txt가 없어 무결성을 확인할 수 없습니다. 업데이트를 중단했습니다."
    try:
        _require_https(result.asset_url)
    except ValueError as exc:
        return False, None, str(exc)

    req = urllib.request.Request(
        _safe_url(result.asset_url),
        headers=_build_headers(_token_for(result.asset_url, token), accept="application/octet-stream"),
    )
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            total = int(resp.headers.get("Content-Length") or result.asset_size or 0)
            downloaded = 0
            with open(dest_path, "wb") as f:
                for chunk in iter(lambda: resp.read(1024 * 128), b""):
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb(downloaded, total)
    except Exception as exc:
        return False, None, f"파일 다운로드 실패: {exc}"

    def _reject(message: str) -> tuple[bool, None, str]:
        try:
            dest_path.unlink(missing_ok=True)
        except OSError as rm_exc:
            logging.getLogger(__name__).warning("검증 실패 임시 파일 삭제 실패: %s", rm_exc)
        return False, None, message

    if total and dest_path.stat().st_size != total:
        return _reject("다운로드가 중간에 끊겼습니다(파일 크기 불일치). 다시 시도해 주세요.")
    try:
        sums = _read_sha256_sums(result.sha256_url, token=token, timeout=10)
    except Exception as exc:
        return _reject(f"무결성 검증 파일(SHA256SUMS.txt) 조회 실패: {exc}")
    actual = compute_sha256(dest_path)
    expected = sums.get(result.asset_name.lower(), "")
    # GitHub는 한글 첨부 파일명을 바꾸는 경우가 있어 이름이 다를 수 있다. 이름이 없으면 목록의 해시와 직접 대조한다.
    if expected:
        ok = actual == expected
    else:
        ok = actual in set(sums.values())
    if not ok:
        return _reject("다운로드 파일의 SHA-256 무결성 검증에 실패했습니다. 업데이트를 설치하지 않았습니다.")

    return True, dest_path, "다운로드 및 무결성 검증 완료"


def _flatten_single_root(extract_dir: Path) -> Path:
    entries = list(extract_dir.iterdir())
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return extract_dir


def _build_zip_updater_bat(
    pid: int,
    source_dir: Path,
    target_dir: Path,
    relaunch_exe: Path,
    staging_root: Path,
) -> Path:
    bat_path = staging_root / "apply_update.bat"
    lines = [
        "@echo off",
        "chcp 65001 > nul",
        "setlocal",
        f"set PID={pid}",
        ":wait_loop",
        'tasklist /FI "PID eq %PID%" 2>NUL | find /I "%PID%" >NUL',
        "if not errorlevel 1 (",
        "    timeout /t 1 /nobreak > NUL",
        "    goto wait_loop",
        ")",
        "timeout /t 1 /nobreak > NUL",
        f'xcopy "{source_dir}\\*" "{target_dir}\\" /E /Y /I /Q > NUL',
        f'if exist "{relaunch_exe}" start "" "{relaunch_exe}"',
        f'rmdir /S /Q "{staging_root}" > NUL 2>&1',
        "exit /b 0",
    ]
    # Windows .bat는 반드시 CRLF(\r\n)
    bat_path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    return bat_path


_MAC_UPDATE_SH = r"""#!/bin/bash
# 인스타 오토 스튜디오 맥 자동 업데이트: 앱이 꺼지길 기다렸다가 «프로그램» 폴더만 바꾸고 다시 켠다.
# 설정(config)·연결 도구(bin)·기록(logs)은 그대로 옮겨 둔다. 실패하면 예전 폴더로 되돌린다.
PID="$1"; ROOT="$2"; NEW="$3"; STAGE="$4"
LOG="$ROOT/update_log.txt"
for _ in $(seq 1 120); do kill -0 "$PID" 2>/dev/null || break; sleep 1; done
OLD="$ROOT/프로그램"; BK="$ROOT/.update_backup"
rm -rf "$BK"
mv "$OLD" "$BK" || { echo "옛 폴더 옮기기 실패" >> "$LOG"; exit 1; }
if ! cp -R "$NEW/프로그램" "$OLD"; then
  echo "새 폴더 복사 실패 → 되돌림" >> "$LOG"; rm -rf "$OLD"; mv "$BK" "$OLD"
else
  for d in config bin logs; do
    if [ -d "$BK/$d" ]; then rm -rf "$OLD/$d"; mv "$BK/$d" "$OLD/$d"; fi
  done
  for f in "$NEW"/*.command "$NEW"/*.txt; do [ -f "$f" ] && cp "$f" "$ROOT/"; done
  chmod +x "$ROOT"/*.command 2>/dev/null
  if [ -x "$ROOT/.venv/bin/python" ] && [ -f "$OLD/requirements_mac.txt" ]; then
    "$ROOT/.venv/bin/python" -m pip install -q -r "$OLD/requirements_mac.txt" >> "$LOG" 2>&1
  fi
  rm -rf "$BK"
  echo "$(date) 업데이트 완료" >> "$LOG"
fi
rm -rf "$STAGE"
cd "$OLD" && nohup "$ROOT/.venv/bin/python" main.py >/dev/null 2>&1 &
"""


def _apply_mac_update(downloaded_path: Path, dry_run: bool = False) -> tuple[bool, str, bool]:
    """맥: 받은 맥용 압축을 풀고, 앱이 꺼진 뒤 «프로그램» 폴더를 바꿔 다시 켜는 스크립트를 띄운다."""
    if not downloaded_path.exists() or downloaded_path.suffix.lower() != ".zip":
        return False, f"맥용 업데이트 압축이 아닙니다: {downloaded_path}", False
    root = app_paths.PROGRAM_DIR.parent
    stage = Path(tempfile.mkdtemp(prefix=f"{version.APP_SLUG}_mac_"))
    try:
        with zipfile.ZipFile(downloaded_path) as zf:
            zf.extractall(stage)
    except Exception as exc:
        return False, f"업데이트 압축 풀기 실패: {exc}", False
    new_root = _flatten_single_root(stage)
    if not (new_root / "프로그램" / "main.py").exists():
        return False, "업데이트 압축 안에 «프로그램/main.py» 가 없습니다.", False
    script = stage / "apply_update.sh"
    script.write_text(_MAC_UPDATE_SH, encoding="utf-8", newline="\n")
    script.chmod(0o755)
    if dry_run:
        return True, f"[드라이런] 맥 업데이트 준비 완료: {new_root}", False
    try:
        subprocess.Popen(
            ["/bin/bash", str(script), str(os.getpid()), str(root), str(new_root), str(stage)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,  # 앱이 꺼져도 업데이트 스크립트는 계속 돈다
        )
    except Exception as exc:
        return False, f"맥 업데이트 스크립트 실행 실패: {exc}", False
    return True, "새 버전으로 바꾼 뒤 자동으로 다시 켭니다.", True


def apply_update_and_restart(
    downloaded_path: Path,
    app_dir: Optional[Path] = None,
    relaunch_exe: Optional[Path] = None,
    dry_run: bool = False,
) -> tuple[bool, str, bool]:
    """다운로드된 .exe 또는 .zip 업데이트를 적용합니다.

    Returns:
        (ok, message, should_exit_app)
    """
    if sys.platform == "darwin":
        return _apply_mac_update(downloaded_path, dry_run=dry_run)
    if sys.platform != "win32":
        return False, "이 운영체제는 자동 업데이트를 지원하지 않습니다.", False
    if not downloaded_path.exists():
        return False, f"업데이트 파일이 없습니다: {downloaded_path}", False

    suffix = downloaded_path.suffix.lower()

    if suffix == ".exe":
        if dry_run:
            return True, f"[드라이런] 설치기 무인 실행 준비 완료: {downloaded_path}", False
        try:
            args = [str(downloaded_path), "/SILENT", "/RESTARTAPPLICATIONS"]
            if getattr(app_paths, "IS_FROZEN", False):
                # 지금 실행 중인 위치에 덮어쓴다(기본 위치가 아닌 곳에 설치한 경우 두 번째 사본이 생기는 것 방지).
                args.append(f'/DIR={app_dir or app_paths.EXE_DIR}')
            popen_hidden(args)
            return True, "설치 프로그램을 시작했습니다. 잠시 후 새 버전으로 자동 재시작됩니다.", True
        except Exception as exc:
            return False, f"설치 프로그램 실행 실패: {exc}", False

    if suffix == ".zip":
        target_dir = app_dir or app_paths.EXE_DIR
        exe_to_run = relaunch_exe or (
            Path(sys.executable).resolve() if app_paths.IS_FROZEN else (target_dir / "인스타_오토_스튜디오.exe")
        )
        staging_root = downloaded_path.parent / f"staging_{os.getpid()}"
        extract_dir = staging_root / "extracted"
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        try:
            with zipfile.ZipFile(downloaded_path, "r") as zf:
                zf.extractall(extract_dir)
        except Exception as exc:
            return False, f"업데이트 압축 해제 실패: {exc}", False

        source_dir = _flatten_single_root(extract_dir)
        # zip 내부에 혹시라도 사용자 데이터 폴더명이 섞여 있으면 덮어쓰기 전에 제거하여 100% 보존
        for preserve_name in USER_DATA_PRESERVE_NAMES:
            cand = source_dir / preserve_name
            if cand.exists():
                if cand.is_dir():
                    shutil.rmtree(cand, ignore_errors=True)
                else:
                    cand.unlink(missing_ok=True)

        bat_path = _build_zip_updater_bat(
            pid=os.getpid(),
            source_dir=source_dir,
            target_dir=target_dir,
            relaunch_exe=exe_to_run,
            staging_root=staging_root,
        )
        vbs_path = staging_root / "run_hidden.vbs"
        vbs_code = (
            'Set ws = CreateObject("WScript.Shell")\r\n'
            f'ws.Run """{bat_path}""", 0, False\r\n'
        )
        vbs_path.write_bytes(vbs_code.encode("utf-8"))
        if dry_run:
            return True, f"[드라이런] ZIP 스테이징 및 무창 교체 스크립트 생성 완료: {bat_path}", False

        try:
            if shutil.which("wscript"):
                popen_hidden(["wscript.exe", "//nologo", str(vbs_path)])
            else:
                popen_hidden(["cmd.exe", "/c", str(bat_path)])
            return True, "업데이트를 적용하고 프로그램을 다시 시작합니다.", True
        except Exception as exc:
            return False, f"업데이트 적용 스크립트 실행 실패: {exc}", False

    return False, f"지원하지 않는 업데이트 파일 형식입니다: {suffix}", False

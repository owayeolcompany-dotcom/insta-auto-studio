"""맥용 압축(InstaAutoStudio_mac_vX.zip)을 만들고 SHA256SUMS.txt 에 지문을 더한다.

깃허브가 한글 파일 이름을 바꿔 버리므로 맥용은 영어 이름을 쓴다(맥 자동 업데이트가 이 이름으로 찾는다).
설정(config)·연결 도구(bin)·기록(logs)은 넣지 않는다(개인 정보·윈도우 전용).
"""
from __future__ import annotations

import hashlib
import os
import sys
import zipfile
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parent
PROGRAM_DIR = DEPLOY_DIR.parent / "프로그램"
MAC_DIR = DEPLOY_DIR / "맥용"
ROOT_NAME = "인스타_오토_스튜디오_맥"
_SKIP_DIRS = {"__pycache__", "config", "logs", "bin", ".venv"}
_SKIP_EXT = (".pyc", ".bat", ".ps1")


def make_mac_zip(ver: str) -> Path:
    out = DEPLOY_DIR / f"InstaAutoStudio_mac_v{ver}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for dp, dns, fns in os.walk(PROGRAM_DIR):
            dns[:] = [d for d in dns if d not in _SKIP_DIRS]
            for f in fns:
                if f.endswith(_SKIP_EXT):
                    continue
                p = Path(dp) / f
                z.write(p, f"{ROOT_NAME}/프로그램/{p.relative_to(PROGRAM_DIR).as_posix()}")
        for f in MAC_DIR.iterdir():
            zi = zipfile.ZipInfo(f"{ROOT_NAME}/{f.name}")
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.create_system = 3  # 맥이 유닉스 권한(실행 가능)을 읽게
            zi.external_attr = ((0o100755 if f.suffix == ".command" else 0o100644) & 0xFFFF) << 16
            z.writestr(zi, f.read_bytes().replace(b"\r\n", b"\n"))
    return out


def add_to_sums(zip_path: Path) -> None:
    sums = DEPLOY_DIR / "SHA256SUMS.txt"
    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    old = sums.read_text(encoding="utf-8").splitlines() if sums.exists() else []
    lines = [ln for ln in old if not ln.strip().endswith(zip_path.name)]
    lines.append(f"{digest}  {zip_path.name}")
    sums.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.path.insert(0, str(PROGRAM_DIR))
    import version

    zp = make_mac_zip(version.APP_VERSION.strip())
    add_to_sums(zp)
    print(zp)

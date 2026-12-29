"""안드로이드 ADB 탐지, 설치, 기기 연결, 화면 캡처 및 사람처럼 랜덤 조작 모듈."""
from __future__ import annotations

import logging
import os
import random
import re
import shutil
import sys
import subprocess
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional
import urllib.request

import app_paths
from core.process_utils import run_hidden

if sys.platform == "darwin":
    # 맥: adb 내장 mDNS(openscreen)로 같은 와이파이의 무선 디버깅 폰을 찾는다(맥 기본 Bonjour 연동이 없을 때도 동작)
    os.environ.setdefault("ADB_MDNS_OPENSCREEN", "1")

_PT_OS = "windows" if sys.platform == "win32" else ("darwin" if sys.platform == "darwin" else "linux")
PLATFORM_TOOLS_URL = f"https://dl.google.com/android/repository/platform-tools-latest-{_PT_OS}.zip"


@dataclass
class AdbDevice:
    serial: str
    state: str
    model: str = ""
    product: str = ""
    transport_id: str = ""

    @property
    def connection_type(self) -> str:
        return "무선(Wi-Fi)" if ":" in self.serial else "유선(USB)"


def find_adb_executable() -> Optional[Path]:
    """사용자 지정 경로, 내장 platform-tools, PATH, 일반 Android SDK 경로 순으로 adb.exe를 찾습니다."""
    from core.settings_manager import load_app_settings

    custom_adb = str(load_app_settings().get("tools", {}).get("adb_path") or "").strip()
    if custom_adb:
        p_custom = Path(custom_adb)
        if p_custom.is_file():
            return p_custom

    if app_paths.LOCAL_ADB_EXE.exists():
        return app_paths.LOCAL_ADB_EXE

    which_adb = shutil.which("adb")
    if which_adb:
        p = Path(which_adb)
        if p.exists():
            return p

    candidates = [
        Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        Path("C:/platform-tools/adb.exe"),
        Path("C:/Android/platform-tools/adb.exe"),
        Path.home() / "Library" / "Android" / "sdk" / "platform-tools" / "adb",  # 맥 안드로이드 스튜디오
        Path("/opt/homebrew/bin/adb"),
        Path("/usr/local/bin/adb"),
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def download_platform_tools(progress_cb: Optional[Callable[[str], None]] = None) -> tuple[bool, str]:
    """구글 공식 Android Platform-Tools를 프로그램/bin/platform-tools/에 설치합니다."""
    app_paths.ensure_dirs()
    zip_path = app_paths.BIN_DIR / f"platform-tools-latest-{_PT_OS}.zip"
    try:
        if progress_cb:
            progress_cb("구글 공식 안드로이드 연결 도구(platform-tools)를 내려받는 중...")
        req = urllib.request.Request(
            PLATFORM_TOOLS_URL,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, "wb") as f:
            shutil.copyfileobj(resp, f)

        if progress_cb:
            progress_cb("압축을 푸는 중...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(app_paths.BIN_DIR)

        if zip_path.exists():
            zip_path.unlink()

        if sys.platform != "win32":
            # 압축을 풀면 실행 권한이 빠진다 → adb·fastboot 등에 실행 권한을 다시 준다
            for f in app_paths.PLATFORM_TOOLS_DIR.iterdir():
                if f.is_file() and not f.suffix:
                    f.chmod(f.stat().st_mode | 0o755)

        if app_paths.LOCAL_ADB_EXE.exists():
            return True, f"설치 완료: {app_paths.LOCAL_ADB_EXE}"
        return False, f"압축 해제 후 {app_paths.ADB_NAME}를 찾지 못했습니다."
    except Exception as exc:
        return False, f"다운로드 실패: {exc}"


def ensure_adb(progress_cb: Optional[Callable[[str], None]] = None) -> Optional[Path]:
    """연결 도구(adb)가 없으면 구글 공식 도구를 스스로 받아 설치하고 경로를 돌려준다."""
    p = find_adb_executable()
    if p:
        return p
    ok, msg = download_platform_tools(progress_cb)
    if not ok:
        logging.warning("adb 자동 설치 실패: %s", msg)
        return None
    return find_adb_executable()


def make_qr_pairing() -> tuple[str, str, str]:
    """안드로이드 «QR 코드로 기기 페어링»용 (서비스 이름, 비밀번호, QR 글자)."""
    import secrets

    name = "studio-" + secrets.token_hex(3)
    pw = "".join(secrets.choice("0123456789") for _ in range(6))
    return name, pw, f"WIFI:T:ADB;S:{name};P:{pw};;"


class PhoneActionError(RuntimeError):
    """폰 작업 실패. reason=무엇이 안 됐나, fix=사용자가 할 일."""

    def __init__(self, reason: str, fix: str) -> None:
        super().__init__(f"{reason}\n해결: {fix}")
        self.reason = reason
        self.fix = fix


INSTAGRAM_PACKAGE = "com.instagram.android"
FIX_NO_ADB = "[올리기] → [폰 연결 자세히]에서 [원클릭 ADB 설치/재탐지]를 눌러 주세요."
FIX_NOT_CONNECTED = (
    "① 데이터 전송이 되는 USB 선으로 폰을 다시 꽂고 ② 폰의 [USB 디버깅]이 켜져 있는지 확인한 뒤 "
    "③ [올리기] → [폰 연결 자세히] → [USB 꽂은 폰 바로 찾기]를 눌러 주세요. "
    "무선으로 쓰던 폰은 PC와 같은 와이파이인지 확인하고 다시 연결해 주세요."
)
FIX_UNAUTHORIZED = (
    "폰 잠금을 풀고 'USB 디버깅을 허용하시겠습니까?' 창에서 '이 컴퓨터에서 항상 허용'을 체크한 뒤 [허용]을 눌러 주세요. "
    "창이 안 보이면 USB 선을 뺐다가 다시 꽂아 주세요. (PC마다 처음 한 번은 꼭 해야 합니다)"
)
FIX_TOUCH = (
    "폰 연결이 끊겼으면 USB 선을 다시 꽂아 주세요. 샤오미·레드미·포코 폰은 개발자 옵션에서 "
    "[USB 디버깅(보안 설정)]도 켜야 PC에서 터치할 수 있습니다."
)


class AdbManager:
    """안드로이드 폰 연결 및 원격 제어를 담당합니다."""

    def __init__(self, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self.adb_path: Optional[Path] = find_adb_executable()

    def refresh_adb_path(self) -> Optional[Path]:
        self.adb_path = find_adb_executable()
        return self.adb_path

    def run_adb(self, args: list[str], serial: Optional[str] = None, timeout: int = 15) -> tuple[int, str, str]:
        """stdin=DEVNULL 및 timeout이 적용된 안전한 adb 명령 실행."""
        if self.dry_run:
            cmd_str = " ".join(["adb"] + (["-s", serial] if serial else []) + args)
            return 0, f"[시뮬레이션] {cmd_str}", ""

        if not self.adb_path or not self.adb_path.exists():
            self.refresh_adb_path()
        if not self.adb_path:
            return 1, "", "폰 연결 도구(adb)가 설치되어 있지 않습니다. [원클릭 ADB 설치]를 눌러 주세요."

        cmd = [str(self.adb_path)]
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(args)

        try:
            proc = run_hidden(
                cmd,
                timeout=timeout,
            )
            return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
        except subprocess.TimeoutExpired:
            return 124, "", f"명령 시간 초과 ({timeout}초)"
        except Exception as exc:
            return 1, "", str(exc)

    def get_version(self) -> str:
        if not self.adb_path:
            return "미설치"
        rc, out, err = self.run_adb(["version"], timeout=8)
        if rc == 0 and out:
            return out.splitlines()[0]
        return err or "확인 실패"

    def list_devices(self) -> list[AdbDevice]:
        if self.dry_run:
            return [
                AdbDevice(serial="SIM-GALAXY-A30-01", state="device", model="SM_A305N"),
                AdbDevice(serial="192.168.0.55:5555", state="device", model="SM_A505N"),
            ]
        rc, out, _ = self.run_adb(["devices", "-l"], timeout=10)
        if rc != 0:
            return []
        devices: list[AdbDevice] = []
        for line in out.splitlines()[1:]:
            line = line.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            meta = {}
            for p in parts[2:]:
                if ":" in p:
                    k, v = p.split(":", 1)
                    meta[k] = v
            devices.append(
                AdbDevice(
                    serial=serial,
                    state=state,
                    model=meta.get("model", ""),
                    product=meta.get("product", ""),
                    transport_id=meta.get("transport_id", ""),
                )
            )
        return devices

    def pair_wireless(self, ip_port: str, pair_code: str) -> tuple[bool, str]:
        rc, out, err = self.run_adb(["pair", ip_port.strip(), pair_code.strip()], timeout=20)
        ok = rc == 0 and ("Successfully paired" in out or "paired" in out.lower() or self.dry_run)
        return ok, out or err

    def connect_wireless(self, ip_port: str) -> tuple[bool, str]:
        ep = ip_port.strip()
        rc, out, err = self.run_adb(["connect", ep], timeout=15)
        out_low = (out or "").lower()
        ok = self.dry_run or (
            rc == 0
            and "connected" in out_low
            and "cannot" not in out_low
            and "failed" not in out_low
        )
        if ok and ep:
            from core.settings_manager import record_wireless_endpoint

            record_wireless_endpoint(ep)
        return ok, out or err

    def disconnect_wireless(self, ip_port: str) -> tuple[bool, str]:
        rc, out, err = self.run_adb(["disconnect", ip_port.strip()], timeout=10)
        return rc == 0, out or err

    @staticmethod
    def is_ghost_emulator(device: AdbDevice) -> bool:
        """꺼져 있는 에뮬레이터 유령 항목인지 판별합니다."""
        return device.serial.startswith("emulator-") and device.state != "device"

    def list_devices_sorted(self) -> list[AdbDevice]:
        """실물 연결 폰을 맨 위로, 꺼진 에뮬레이터·오프라인 항목은 맨 아래로 정렬해 반환합니다."""
        devices = self.list_devices()

        def _sort_key(d: AdbDevice) -> tuple[int, int, str]:
            is_emu = 1 if d.serial.startswith("emulator-") else 0
            if d.state == "device" and not is_emu:
                tier = 0  # 실물 정상 연결 최우선
            elif d.state != "offline" and not is_emu:
                tier = 1  # 인증 대기 등 실물 폰
            elif d.state == "device":
                tier = 2  # 켜진 에뮬레이터
            else:
                tier = 3  # 꺼진 에뮬레이터 / 오프라인
            return (tier, is_emu, d.serial)

        return sorted(devices, key=_sort_key)

    def pair_with_qr(self, name: str, password: str, timeout_s: int = 120, should_stop: Optional[Callable[[], bool]] = None) -> tuple[bool, str]:
        """폰이 QR을 찍으면 나타나는 페어링 서비스(_adb-tls-pairing._tcp, 이름=name)를 기다렸다가 짝을 맺는다."""
        if self.dry_run:
            return True, "[연습 모드] QR 페어링 성공"
        ip_port_re = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})")
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if should_stop and should_stop():
                return False, "QR 연결을 취소했습니다."
            rc, out, _ = self.run_adb(["mdns", "services"], timeout=6)
            for line in (out or "").splitlines():
                if name in line and "_adb-tls-pairing._tcp" in line:
                    m = ip_port_re.search(line)
                    if m:
                        prc, pout, perr = self.run_adb(["pair", m.group(1), password], timeout=20)
                        text = f"{pout} {perr}".strip()
                        if prc == 0 and "success" in text.lower():
                            return True, f"짝 맺기 성공({m.group(1)})"
                        return False, f"짝 맺기 실패: {text or prc}"
            time.sleep(2)
        return False, "QR을 찍은 폰을 찾지 못했습니다. 폰과 컴퓨터가 같은 와이파이인지 확인해 주세요."

    def discover_mdns_endpoints(self) -> list[tuple[str, str, str]]:
        """같은 와이파이에서 무선 디버깅이 켜진 폰(mDNS _adb-tls-connect._tcp)을 자동 탐지합니다."""
        if self.dry_run:
            return [("192.168.0.55:5555", "SIM-GALAXY", "_adb-tls-connect._tcp")]

        rc, out, _ = self.run_adb(["mdns", "services"], timeout=6)
        if rc != 0 or not out:
            return []

        found: list[tuple[str, str, str]] = []
        seen_ep: set[str] = set()
        ip_port_re = re.compile(r"(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})")
        for line in out.splitlines():
            s = line.strip()
            if not s or s.lower().startswith("list of"):
                continue
            if "_adb-tls-connect._tcp" not in s:
                continue
            m = ip_port_re.search(s)
            if not m:
                continue
            ep = m.group(1)
            if ep in seen_ep:
                continue
            seen_ep.add(ep)
            parts = s.split()
            svc_name = parts[0] if parts else ep
            found.append((ep, svc_name, "_adb-tls-connect._tcp"))
        return found

    def get_device_wlan_ip(self, serial: str) -> str:
        """USB 등으로 연결된 폰의 현재 와이파이(wlan0) IP 주소를 자동으로 알아냅니다."""
        if self.dry_run:
            return "192.168.0.55"

        rc, out, _ = self.run_adb(["shell", "ip", "route"], serial=serial, timeout=6)
        if rc == 0 and out:
            for line in out.splitlines():
                if "wlan" in line and "src " in line:
                    m = re.search(r"\bsrc\s+(\d{1,3}(?:\.\d{1,3}){3})\b", line)
                    if m:
                        return m.group(1)

        rc2, out2, _ = self.run_adb(["shell", "ip", "addr", "show", "wlan0"], serial=serial, timeout=6)
        if rc2 == 0 and out2:
            m = re.search(r"\binet\s+(\d{1,3}(?:\.\d{1,3}){3})/", out2)
            if m:
                return m.group(1)
        return ""

    def switch_usb_to_wireless(self, serial: str, port: int = 5555) -> tuple[bool, str, str]:
        """USB로 꽂힌 폰을 선 뽑아도 되는 무선(Wi-Fi) 연결로 원클릭 전환합니다."""
        from core.settings_manager import record_wireless_endpoint

        if self.dry_run:
            ep = f"192.168.0.55:{port}"
            record_wireless_endpoint(ep)
            return True, ep, f"[연습 모드] {serial} → 무선({ep}) 전환 완료"

        ip = self.get_device_wlan_ip(serial)
        if not ip:
            return False, "", "폰의 와이파이 IP를 찾지 못했습니다. 폰과 PC가 같은 와이파이에 연결돼 있는지 확인해 주세요."

        rc, out, err = self.run_adb(["tcpip", str(port)], serial=serial, timeout=10)
        if rc != 0:
            return False, "", f"무선 모드 열기(tcpip {port}) 실패: {err or out}"

        time.sleep(1.2)
        endpoint = f"{ip}:{port}"
        ok, conn_msg = self.connect_wireless(endpoint)
        if not ok:
            # 1회 짧게 재시도 (tcpip 직후 재기동 지연 대비)
            time.sleep(1.0)
            ok, conn_msg = self.connect_wireless(endpoint)

        if ok:
            record_wireless_endpoint(endpoint)
            return True, endpoint, f"무선 전환 완료! ({endpoint}) 이제 USB 선을 뽑아도 됩니다."
        return (
            False,
            endpoint,
            f"무선 연결 실패 ({endpoint}): {conn_msg} — PC와 폰이 같은 와이파이(공유기)에 연결되어 있는지 확인해 주세요.",
        )

    def auto_discover_and_connect_wireless(
        self,
        saved_endpoints: Optional[list[str]] = None,
    ) -> tuple[bool, list[str], str]:
        """숫자 입력 없이 같은 와이파이의 페어링된 폰·이전 연결 폰을 자동 탐색해 연결합니다."""
        from core.settings_manager import get_wireless_settings, record_wireless_endpoint

        if self.dry_run:
            return True, ["192.168.0.55:5555"], "[연습 모드] 무선 폰 1대(192.168.0.55:5555) 자동 연결됨"

        if not self.adb_path or not self.adb_path.exists():
            self.refresh_adb_path()
        if not self.adb_path:
            return False, [], "ADB 도구가 아직 설치되지 않았습니다. 오른쪽 [원클릭 ADB 설치/재탐지]를 먼저 눌러 주세요."

        # 1) mDNS로 현재 같은 와이파이에서 무선 디버깅이 켜진 폰 자동 검색
        mdns_list = self.discover_mdns_endpoints()
        mdns_eps = [ep for ep, _, _ in mdns_list]

        # 2) 이전에 연결 성공했던 무선 주소 기록 합치기 (mDNS 우선)
        if saved_endpoints is None:
            saved_endpoints = get_wireless_settings().get("last_endpoints", [])

        endpoint_list: list[str] = []
        seen_cand: set[str] = set()
        for ep in mdns_eps + list(saved_endpoints):
            s = str(ep or "").strip()
            if s and ":" in s and s not in seen_cand:
                seen_cand.add(s)
                endpoint_list.append(s)

        # 이미 연결돼 있는 실물 기기 확인
        existing = self.list_devices()
        already_wireless = {
            d.serial for d in existing
            if d.state == "device" and ":" in d.serial and not d.serial.startswith("emulator-")
        }
        usb_real = [
            d for d in existing
            if d.state == "device" and ":" not in d.serial and not d.serial.startswith("emulator-")
        ]

        connected: list[str] = list(already_wireless)
        connected_set: set[str] = set(already_wireless)
        newly_connected: list[str] = []
        failed_eps: list[str] = []

        for ep in endpoint_list:
            if ep in already_wireless:
                record_wireless_endpoint(ep)
                continue
            rc, out, _ = self.run_adb(["connect", ep], timeout=5)
            out_low = (out or "").lower()
            if rc == 0 and ("connected" in out_low) and ("cannot" not in out_low) and ("failed" not in out_low):
                newly_connected.append(ep)
                if ep not in connected_set:
                    connected_set.add(ep)
                    connected.append(ep)
                record_wireless_endpoint(ep)
            else:
                failed_eps.append(ep)

        if newly_connected:
            msg = f"무선 폰 {len(newly_connected)}대 자동 연결 완료: {', '.join(newly_connected)}"
            if mdns_eps:
                msg += " (같은 와이파이 자동 탐지)"
            return True, connected, msg

        if connected:
            for ep in connected:
                record_wireless_endpoint(ep)
            return True, connected, f"이미 무선 폰 {len(connected)}대가 연결되어 있습니다: {', '.join(connected)}"

        if usb_real:
            names = ", ".join(d.model or d.serial for d in usb_real)
            return (
                False,
                [],
                f"무선 디버깅이 켜진 폰을 찾지 못했습니다. 대신 USB 폰({names})이 연결되어 있으니 [USB → 무선 자동 전환]을 눌러 보세요.",
            )

        if endpoint_list:
            return (
                False,
                [],
                "저장된 무선 주소로 연결되지 않았습니다. 폰에서 [무선 디버깅]이 켜져 있고 PC와 같은 와이파이인지 확인해 주세요.",
            )

        return (
            False,
            [],
            "같은 와이파이에서 페어링된 무선 폰을 찾지 못했습니다. 처음 연결이면 USB 선을 꽂고 [USB → 무선 자동 전환]을 누르거나 아래 [처음 1회 페어링]을 펼쳐 주세요.",
        )

    def capture_screen(self, serial: str, save_path: Path) -> tuple[bool, str]:
        """폰 화면을 캡처해 PNG로 저장합니다."""
        save_path.parent.mkdir(parents=True, exist_ok=True)
        if self.dry_run:
            return False, "시뮬레이션 모드에서는 샘플 화면을 사용합니다."
        if not self.adb_path or not self.adb_path.exists():
            self.refresh_adb_path()
        if not self.adb_path:
            return False, "폰 연결 도구(adb)를 찾을 수 없습니다."

        cmd = [str(self.adb_path), "-s", serial, "exec-out", "screencap", "-p"]
        try:
            proc = run_hidden(
                cmd,
                text=False,
                timeout=15,
            )
            if proc.returncode == 0 and len(proc.stdout) > 100:
                save_path.write_bytes(proc.stdout)
                return True, str(save_path)
            return False, proc.stderr.decode("utf-8", errors="replace") or "화면 캡처 실패"
        except Exception as exc:
            return False, f"화면 캡처 오류: {exc}"

    def check_phone_ready(self, serial: str) -> None:
        """폰 연결·권한 승인·인스타 설치를 확인하고, 안 되면 사유와 해결 방법을 담아 PhoneActionError를 냅니다."""
        if self.dry_run:
            return
        if not self.adb_path or not self.adb_path.exists():
            self.refresh_adb_path()
        if not self.adb_path:
            raise PhoneActionError("폰 연결 도구(ADB)가 이 PC에 없습니다.", FIX_NO_ADB)

        rc, out, err = self.run_adb(["devices"], timeout=15)
        if rc != 0:
            raise PhoneActionError(
                f"폰 연결 도구(ADB)가 실행되지 않았습니다. ({(err or out)[:120]})",
                "프로그램을 껐다 켜 주세요. 계속되면 백신이 adb.exe를 막고 있지 않은지 확인해 주세요.",
            )
        state = ""
        for line in out.splitlines():
            serial_part, _, state_part = line.strip().partition("\t")
            if serial_part == serial:
                state = state_part.strip()
                break
        if not state:
            raise PhoneActionError(f"선택한 폰({serial})이 이 PC에 연결되어 있지 않습니다.", FIX_NOT_CONNECTED)
        if state == "unauthorized":
            raise PhoneActionError("폰에서 이 PC의 USB 디버깅을 아직 허용하지 않았습니다.", FIX_UNAUTHORIZED)
        if state != "device":
            raise PhoneActionError(f"폰 연결이 불안정합니다. (상태: {state})", FIX_NOT_CONNECTED)

        rc, out, err = self.run_adb(["shell", "pm", "path", INSTAGRAM_PACKAGE], serial=serial, timeout=10)
        if "package:" not in out:
            if err:
                raise PhoneActionError(f"폰이 명령에 응답하지 않습니다. ({err[:120]})", FIX_NOT_CONNECTED)
            raise PhoneActionError(
                "폰에 인스타그램 앱이 없습니다.", "폰에 인스타그램을 설치하고 사용할 계정으로 로그인한 뒤 다시 시작해 주세요."
            )

    def is_locked(self, serial: str) -> bool:
        """잠금 화면이 떠 있는지 확인합니다. 읽지 못하면 False."""
        if self.dry_run:
            return False
        rc, out, _ = self.run_adb(["shell", "dumpsys", "window"], serial=serial, timeout=10)
        return rc == 0 and bool(
            re.search(r"(mDreamingLockscreen|isStatusBarKeyguard|mShowingLockscreen|mKeyguardShowing)=true", out)
        )

    def instagram_in_front(self, serial: str) -> Optional[bool]:
        """인스타그램이 화면 맨 앞에 있으면 True, 다른 화면이면 False, 확인할 수 없으면 None."""
        if self.dry_run:
            return True
        rc, out, _ = self.run_adb(["shell", "dumpsys", "window"], serial=serial, timeout=10)
        lines = [ln for ln in out.splitlines() if "mCurrentFocus=" in ln or "mFocusedApp=" in ln]
        lines = [ln for ln in lines if "/" in ln]  # null 이 아닌 실제 앱 화면 줄만
        if rc != 0 or not lines:
            return None
        return any(INSTAGRAM_PACKAGE + "/" in ln for ln in lines)

    def _touch(self, args: list[str], serial: str) -> None:
        """터치 명령을 보내고, 폰이 거절하거나 연결이 끊겼으면 PhoneActionError를 냅니다."""
        rc, out, err = self.run_adb(["shell", "input", *args], serial=serial, timeout=10)
        text = f"{err} {out}".strip()
        if rc == 0 and (self.dry_run or "Exception" not in text):
            return
        if "INJECT_EVENTS" in text or "SecurityException" in text:
            raise PhoneActionError("폰이 PC의 터치 명령을 거절했습니다. (터치 권한 없음)", FIX_TOUCH)
        raise PhoneActionError(f"폰 화면 터치에 실패했습니다. ({text[:120] or f'오류 {rc}'})", FIX_TOUCH)

    def is_screen_interactive(self, serial: str) -> bool:
        """화면이 켜져 있는지(사용 중인지) 확인합니다."""
        if self.dry_run:
            return False
        rc, out, _ = self.run_adb(["shell", "dumpsys", "power"], serial=serial, timeout=10)
        if rc != 0:
            return False
        for line in out.splitlines():
            if "Display Power: state=ON" in line or "mWakefulness=Awake" in line:
                return True
        return False

    def get_screen_size(self, serial: str) -> tuple[int, int]:
        if self.dry_run:
            return 1080, 2340
        rc, out, _ = self.run_adb(["shell", "wm", "size"], serial=serial, timeout=10)
        if rc == 0 and "x" in out:
            size_part = out.strip().splitlines()[-1].split(":")[-1].strip()
            parts = size_part.split("x")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                return int(parts[0]), int(parts[1])
        return 1080, 2340

    def mute_media_volume(self, serial: str) -> bool:
        rc, _, _ = self.run_adb(
            ["shell", "cmd", "media_session", "volume", "--stream", "3", "--set", "0"], serial=serial, timeout=8
        )
        return rc == 0

    def wake_screen(self, serial: str) -> None:
        self.run_adb(["shell", "input", "keyevent", "KEYCODE_WAKEUP"], serial=serial, timeout=8)

    def sleep_screen(self, serial: str) -> bool:
        rc, _, _ = self.run_adb(["shell", "input", "keyevent", "KEYCODE_SLEEP"], serial=serial, timeout=8)
        return rc == 0

    def force_stop_instagram(self, serial: str) -> bool:
        rc, _, _ = self.run_adb(["shell", "am", "force-stop", "com.instagram.android"], serial=serial, timeout=10)
        return rc == 0

    def open_instagram(self, serial: str) -> tuple[bool, str]:
        rc, out, err = self.run_adb(
            ["shell", "monkey", "-p", "com.instagram.android", "-c", "android.intent.category.LAUNCHER", "1"],
            serial=serial,
            timeout=12,
        )
        text = f"{out} {err}"
        failed = rc != 0 or "No activities found" in text or "monkey aborted" in text
        return not failed, out or err

    def random_tap(self, serial: str, x1: int, y1: int, x2: int, y2: int) -> tuple[int, int]:
        """지정된 사각형 영역 내 랜덤 좌표로 터치합니다."""
        rx = random.randint(min(x1, x2), max(x1, x2))
        ry = random.randint(min(y1, y2), max(y1, y2))
        self._touch(["tap", str(rx), str(ry)], serial)
        return rx, ry

    def random_swipe(
        self,
        serial: str,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        direction: str = "up",
    ) -> tuple[int, int, int, int, int]:
        """사람처럼 매번 좌표와 속도(ms)를 랜덤하게 바꿔 스크롤합니다."""
        w = max(40, abs(x2 - x1))
        h = max(80, abs(y2 - y1))
        lx, rx = min(x1, x2), max(x1, x2)
        ty, by = min(y1, y2), max(y1, y2)

        sx = random.randint(lx + int(w * 0.2), rx - int(w * 0.2))
        ex = max(lx, min(rx, sx + random.randint(-45, 45)))
        if direction == "up":
            sy = random.randint(ty + int(h * 0.65), by - int(h * 0.08))
            ey = random.randint(ty + int(h * 0.08), ty + int(h * 0.35))
        else:
            sy = random.randint(ty + int(h * 0.08), ty + int(h * 0.35))
            ey = random.randint(ty + int(h * 0.65), by - int(h * 0.08))
        dur = random.randint(220, 640)
        self._touch(["swipe", str(sx), str(sy), str(ex), str(ey), str(dur)], serial)
        return sx, sy, ex, ey, dur

    def push_folder_images(self, serial: str, local_dir: Path, remote_dir: str) -> tuple[bool, list[str], str]:
        """캐러셀 폴더 이미지를 1번부터 순서대로 폰 갤러리 폴더에 넣고 미디어 스캔을 갱신합니다."""
        images = sorted([p for p in local_dir.iterdir() if p.is_file() and "시트" not in p.name and p.suffix.lower() in (".jpg", ".jpeg", ".png")])
        if not images:
            return False, [], "전송할 이미지 파일이 없습니다."

        self.run_adb(["shell", "mkdir", "-p", remote_dir], serial=serial, timeout=10)
        pushed: list[str] = []
        for idx, img in enumerate(images, start=1):
            remote_file = f"{remote_dir}/{idx:02d}_{img.name}"
            rc, _, err = self.run_adb(["push", str(img), remote_file], serial=serial, timeout=30)
            if rc != 0:
                return False, pushed, f"{img.name} 전송 실패: {err}"
            pushed.append(remote_file)
            self.run_adb(
                [
                    "shell",
                    "am",
                    "broadcast",
                    "-a",
                    "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
                    "-d",
                    f"file://{remote_file}",
                ],
                serial=serial,
                timeout=10,
            )
            time.sleep(0.15)
        return True, pushed, f"{len(pushed)}장 전송 및 갤러리 스캔 완료"

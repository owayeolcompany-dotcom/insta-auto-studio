"""Mac setup helpers. No credentials or device list are persisted."""
import json
from pathlib import Path
import re
import subprocess
import tempfile

TAG="v16.15.3"
COMMIT="02cb92f0e93c8b021443bcbb8eeb80932c113220"
REPO="https://github.com/appium/WebDriverAgent.git"
ROOT=Path.home()/"Library"/"Application Support"/"InstaAutoStudio"/("WebDriverAgent-"+TAG)
PROJECT="WebDriverAgent.xcodeproj"

def command(args,timeout=25):
    result=subprocess.run(args,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=timeout)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or "Xcode 설치 및 초기 설정을 확인하세요.")[-400:])
    return result.stdout.strip()

def checkout(root=ROOT):
    command(["/usr/bin/xcodebuild","-version"])
    if not root.exists():
        root.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
            src=Path(tmp)/"wda"
            command(["/usr/bin/git","clone","--depth","1","--branch",TAG,REPO,str(src)],180)
            verify(src)
            src.rename(root)
    verify(root)
    return root/PROJECT

def verify(root=ROOT):
    if not (root/PROJECT/"project.pbxproj").is_file() or command(["/usr/bin/git","-C",str(root),"rev-parse","HEAD"])!=COMMIT:
        raise RuntimeError("설치 프로젝트 버전이 일치하지 않습니다. 기존 폴더를 백업하고 다시 준비하세요.")

def devices():
    listing=json.loads(command(["/usr/bin/xcrun","xcdevice","list","--timeout","5"]))
    return [(d.get("name","iPhone"),d["identifier"]) for d in listing
            if not d.get("simulator",True) and d.get("available") and d.get("platform")=="com.apple.platform.iphoneos"
            and str(d.get("modelCode","iPhone")).startswith("iPhone")
            and re.fullmatch("[A-Fa-f0-9-]{16,64}",d.get("identifier",""))]

def install_args(identifier):
    if not re.fullmatch("[A-Fa-f0-9-]{16,64}",identifier):raise ValueError("아이폰을 다시 선택하세요.")
    return ["-project",str(ROOT/PROJECT),"-scheme","WebDriverAgentRunner","-destination","id="+identifier,"-allowProvisioningUpdates","test"]

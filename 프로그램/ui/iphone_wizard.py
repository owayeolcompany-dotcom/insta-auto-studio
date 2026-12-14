"""User-initiated iPhone pairing, installation and connection diagnostics."""
import sys
from PySide6.QtCore import Qt,QProcess,QUrl,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QLabel,QLineEdit,QPushButton,QVBoxLayout,QHBoxLayout,
    QComboBox,QTabWidget,QWidget,QTextBrowser,QMessageBox,QApplication)
from core import iphone_setup as setup,ios_control as ios
from ui.mobile_actions import Task

GUIDE="""<h2>아이폰 직접 연결 방법</h2>
<h3>사진과 동영상만 보낼 때</h3>
같은 Wi-Fi에서 폰 연결 → 공통 QR 연결을 누른 뒤 아이폰 기본 카메라로 스캔합니다.
컴퓨터에서 파일을 고르고 아이폰에서 내려받으세요. 파일 앱 → 공유 → 이미지 또는 비디오 저장을 누릅니다.
이 과정에는 Xcode가 필요 없습니다.
<h3>1. Mac에서 처음 준비하기</h3>
Mac App Store에서 <a href="https://apps.apple.com/app/xcode/id497799835">Xcode</a>를 설치하고 한 번 실행합니다.
약관과 추가 구성 요소 설치를 마친 뒤 Xcode → Settings → Accounts 또는 Apple Accounts에서 Apple 계정을 등록합니다.
Locations에서 Command Line Tools를 설치한 Xcode로 선택합니다.
<p>아이폰 잠금을 풀고 데이터 케이블로 연결하세요. ‘이 컴퓨터를 신뢰하겠습니까?’에서 신뢰를 누르세요.
Xcode → Window → Devices and Simulators에서 기기가 준비될 때까지 기다립니다.
iOS 16 이상에서는 설정 → 개인정보 보호 및 보안 → 개발자 모드를 켜고 재시동 후 다시 승인합니다.
설정 → 개발자 → UI 자동화 활성화도 확인하세요.</p>
<h3>2. WebDriverAgent 설치 및 서명</h3>
마법사의 ‘제어 도구 준비’를 누르거나 Mac 터미널에서 아래 명령을 실행합니다.
<pre>git clone --depth 1 --branch v16.15.3 https://github.com/appium/WebDriverAgent.git
open WebDriverAgent/WebDriverAgent.xcodeproj</pre>
직접 복제한 프로젝트는 아래 Xcode 메뉴에서 실행하세요. 마법사의 설치 버튼은 마법사 전용 폴더를 사용합니다.
<p>Xcode 왼쪽 파란 프로젝트 → TARGETS → WebDriverAgentRunner → Signing &amp; Capabilities에서
Automatically manage signing을 켜고 Team에 본인 팀을 선택하세요.
등록 오류가 나면 Bundle Identifier를 본인만 쓰는 고유한 값으로 변경하세요.
상단 실행 대상은 WebDriverAgentRunner와 실제 아이폰을 고르고 저장합니다.
Product → Test(⌘U)를 누르거나 마법사에서 설치·실행을 누릅니다. 두 방법을 동시에 실행하지 마세요.</p>
<p>신뢰되지 않은 개발자 안내가 뜨면 설정 → 일반 → VPN 및 기기 관리에서 직접 서명한 항목만 확인합니다.
테스트가 계속 실행되는 동안 연결할 수 있습니다. 서명이 만료되면 다시 서명하고 실행하세요.</p>
<h3>3. Mac 또는 Windows에서 연결하기</h3>
아이폰의 설정 → Wi-Fi → 연결한 네트워크 옆 ⓘ → IPv4 주소를 입력합니다.
같은 신뢰할 수 있는 사설망에서만 사용하세요. 게스트망은 기기 간 연결이 차단될 수 있습니다.
기존 USB 중계 사용자는 127.0.0.1을 입력합니다. 아이폰에서 로컬 네트워크 권한을 요청하면 내용을 확인하세요.
<p>‘연결 확인’으로 기기 이름을 확인한 다음 ‘이 기기 사용’을 누르세요. 앱 재시작 시 Wi-Fi 주소는 초기화됩니다.
Windows에서 직접 Xcode를 설치할 수는 없습니다. Mac에서 실행한 WDA가 유지되어야 합니다.</p>
<h3>종료 및 문제 해결</h3>
기기가 안 보이면 잠금 해제, 케이블, 신뢰 설정과 Xcode의 기기 준비 상태를 확인하세요.
연결 실패 시 IP 주소와 테스트 실행 상태를 확인하세요. WDA는 네트워크에서 기기를 제어할 수 있으므로
외부에 8100 포트를 열지 마세요. 사용 후 마법사의 실행 중지 또는 Xcode의 Stop으로 테스트를 종료하세요.
<p><a href="https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device">Apple 개발자 모드</a> ·
<a href="https://appium.github.io/appium-xcuitest-driver/latest/getting-started/device-setup/">Appium 기기 준비</a></p>"""

def wizard(parent):
    dialog=Wizard(parent)
    dialog.exec()
    dialog.deleteLater()

class Wizard(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setWindowTitle("iPhone 연결 마법사")
        self.resize(690,520)
        self.setStyleSheet("""
            QDialog {background:#f5f7fc}
            QTabWidget::pane {background:white;border:1px solid #d6e0ef;border-radius:10px}
            QTabBar::tab {background:#e5eafa;color:#25416b;padding:10px 16px;margin-right:4px;border-top-left-radius:7px;border-top-right-radius:7px}
            QTabBar::tab:selected, QPushButton#primary:enabled {background:#5046df;color:white;font-weight:bold}
            QLabel {color:#1f3658;background:transparent;padding:3px}
            QPushButton,QLineEdit,QComboBox {padding:7px 10px;background:white;color:#152c52;border:1px solid #cbd7ed;border-radius:6px}
            QPushButton:hover {background:#e6efff}
            QPushButton:disabled {background:#f0f3fa;color:#8c9ab1}
            QTextBrowser {background:white;color:#172f55;padding:12px;border:none}
        """)
        self.job=None
        self.checked=None
        outer=QVBoxLayout(self)
        tabs=QTabWidget()
        outer.addWidget(tabs)
        page=QWidget()
        tabs.addTab(page,"연결 마법사")
        manual=QTextBrowser()
        manual.setOpenExternalLinks(True)
        manual.setHtml(GUIDE)
        tabs.addTab(manual,"직접 설치 방법 · 문제 해결")
        layout=QVBoxLayout(page)
        def label(text):
            item=QLabel(text)
            item.setWordWrap(True)
            layout.addWidget(item)
            return item
        def row():
            box=QHBoxLayout()
            layout.addLayout(box)
            return box
        def button(box,text,fn):
            b=QPushButton(text)
            if text in ("제어 도구 준비","설치·실행","연결 확인"):b.setObjectName("primary")
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            box.addWidget(b)
            return b
        label("<b>사진·영상만 보낼 때는 공통 QR을 사용하세요.</b> 아래는 쿠키 작업과 게시 조작용입니다. 실기기 검증 전입니다.")
        mac=sys.platform=="darwin"
        if mac:
            label("<b>1　Mac에서 설치 준비</b>　Xcode를 설치하고 한 번 실행한 후 Apple 계정을 등록하세요.")
            first=row()
            button(first,"Xcode 설치 페이지",lambda:QDesktopServices.openUrl(QUrl("https://apps.apple.com/app/xcode/id497799835")))
            button(first,"설치 상태 확인",lambda:self.run(lambda:setup.command(["/usr/bin/xcodebuild","-version"]),self.message))
            button(first,"제어 도구 준비",self.prepare)
            label("<b>2　아이폰 신뢰 및 서명</b>　USB 연결 → 신뢰 → 개발자 모드 → Xcode에서 Runner 팀 선택 후 저장")
            second=row()
            self.devices=QComboBox()
            second.addWidget(self.devices,1)
            button(second,"기기 찾기",lambda:self.run(setup.devices,self.populate))
            button(second,"설치·실행",self.install)
            button(second,"실행 중지",self.stop)
            self.process_label=label("설치 전에는 ‘직접 설치 방법’ 탭에서 Apple 서명 방법을 확인하세요.")
            self.timer=QTimer(self)
            self.timer.timeout.connect(self.progress)
            self.timer.start(500)
            self.progress()
        else:
            label("<b>1　Mac에서 최초 설치</b>　Windows에서는 Xcode를 설치할 수 없습니다. Mac에서 먼저 이 마법사를 열어 제어 도구를 실행하세요.")
            button(row(),"Mac에서 직접 설치하는 방법 보기",lambda:tabs.setCurrentIndex(1))
        label(("<b>3　연결 확인</b>" if mac else "<b>2　연결 확인</b>")+"　아이폰 설정 → Wi-Fi → ⓘ에서 IPv4 주소를 확인하세요. USB 중계는 127.0.0.1을 사용합니다.")
        label("신뢰하는 사설망에서만 사용하세요. 제어 포트를 외부에 공개하지 마세요.")
        line=row()
        self.addr=QLineEdit(ios.current_host())
        self.addr.setPlaceholderText("아이폰 IP 주소")
        line.addWidget(self.addr)
        button(line,"연결 확인",self.test)
        self.use=button(line,"이 기기 사용",self.apply)
        self.use.setEnabled(False)
        self.addr.textChanged.connect(self.reset)
        self.status=label("현재 선택 주소  ·  "+ios.current_host()+"  ·  연결 확인 전")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setStyleSheet("background:#eef2ff;padding:12px;border-radius:7px")
        layout.addStretch()
        button(outer,"닫기",self.reject)
    def message(self,text):
        self.status.setText(str(text))
    def reset(self,*args):
        self.checked=None
        self.use.setEnabled(False)
        self.message("주소를 확인한 후 연결 확인을 누르세요.")
    def run(self,fn,done):
        if self.job:
            self.message("진행 중인 작업이 끝날 때까지 기다려 주세요.")
            return
        def work():return (fn(),)
        job=self.job=Task(work,self)
        def finish():
            self.job=None
            if isinstance(job.result,tuple):done(job.result[0])
            else:self.message(job.result)
            job.deleteLater()
        job.finished.connect(finish,Qt.ConnectionType.QueuedConnection)
        self.message("처리 중입니다. 잠시 기다려 주세요.")
        job.start()
    def reject(self):
        if self.job:
            self.message("진행 중인 확인 또는 다운로드가 끝나면 닫을 수 있습니다.")
            return
        super().reject()
    def prepare(self):
        def opened(path):
            ok=QProcess.startDetached("/usr/bin/open",["-a","Xcode",str(path)])[0]
            self.message("프로젝트를 열었습니다. 직접 설치 방법 2단계에 따라 Team을 선택하고 저장하세요." if ok else f"Xcode에서 직접 여세요. {path}")
        self.run(setup.checkout,opened)
    def populate(self,devices):
        self.devices.clear()
        for name,uid in devices:self.devices.addItem(name+" · "+uid[-5:],uid)
        self.message(f"실제 아이폰 {len(devices)}대 확인 · 설치 대상을 선택하세요." if devices else "기기가 없습니다. USB 연결과 기기 신뢰, Xcode의 기기 상태를 확인하세요.")
    def install(self):
        if self.job:return
        uid=self.devices.currentData()
        if not uid:return self.message("기기 찾기를 눌러 아이폰을 선택하세요.")
        if self.running():return self.message("기존 실행을 먼저 중지하세요.")
        if QMessageBox.question(self,"설치 확인",f"{self.devices.currentText()}에 Xcode로 서명한 제어 도구를 설치하고 실행합니다. Team 설정과 신뢰하는 Wi-Fi를 확인했나요?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        def launch(_):
            app=QApplication.instance()
            proc=app.iphone_runner=QProcess(app)
            proc.setProcessChannelMode(QProcess.MergedChannels)
            proc.tail=""
            def read():
                proc.tail=(proc.tail+bytes(proc.readAllStandardOutput()).decode(errors="replace"))[-5000:]
            proc.readyReadStandardOutput.connect(read)
            app.aboutToQuit.connect(proc.terminate)
            proc.start("/usr/bin/xcodebuild",setup.install_args(uid))
            self.message("설치 요청을 보냈습니다. 아이폰의 승인 안내를 확인한 후 연결을 테스트하세요.")
        self.run(setup.verify,launch)
    def running(self):
        proc=getattr(QApplication.instance(),"iphone_runner",None)
        return proc and proc.state()!=QProcess.NotRunning
    def stop(self):
        if self.running():QApplication.instance().iphone_runner.terminate()
        self.reset()
    def progress(self):
        proc=getattr(QApplication.instance(),"iphone_runner",None)
        if proc is None:return
        self.process_label.setTextFormat(Qt.PlainText)
        if self.running():
            self.process_label.setText("설치 또는 테스트 실행 중 · 창을 닫아도 앱이 실행 중이면 유지됩니다.")
        else:
            errors=[line for line in proc.tail.splitlines() if "error:" in line.lower()]
            self.process_label.setText("실행 종료 · "+(errors[-1][:160] if errors else "서명과 연결 상태를 확인하세요."))
    def test(self):
        self.reset()
        try:host=ios.validate_host(self.addr.text())
        except ValueError as exc:return self.message(exc)
        def check():
            client=ios.IOS()
            client.host=host
            info=client.request("/wda/device/info")["value"]
            if not info.get("name") or not info.get("uuid") or info["uuid"]=="unknown":
                raise ValueError("기기 정보를 확인하지 못했습니다.")
            return info
        def show(info):
            if self.addr.text().strip()!=host:return self.reset()
            self.checked=host,info["uuid"]
            self.use.setEnabled(True)
            self.message(f'연결 확인 · {info["name"]} · {host}  이 아이폰이 맞으면 이 기기 사용을 누르세요.')
        self.run(check,show)
    def apply(self):
        if not self.checked:return
        if not ios.lock.acquire(False):return self.message("진행 중인 아이폰 작업이 끝나면 다시 선택하세요.")
        try:ios.select_host(*self.checked)
        finally:ios.lock.release()
        self.use.setEnabled(False)
        self.message("연결 설정 완료 · 이제 쿠키 작업 또는 자동 업로드에서 iPhone을 선택하세요. 앱을 다시 열면 재확인하세요.")

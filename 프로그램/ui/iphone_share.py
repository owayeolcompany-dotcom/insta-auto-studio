"""Short-lived, read-only transfer of explicitly selected media."""
import html
import io
import ipaddress
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkInterface
from PySide6.QtWidgets import QComboBox,QDialog,QFileDialog,QLabel,QMessageBox,QPushButton,QVBoxLayout

TYPES={'.mp4':'video/mp4','.mov':'video/quicktime','.jpg':'image/jpeg','.jpeg':'image/jpeg','.png':'image/png'}
LAN=[ipaddress.ip_network(c) for c in ('192.168.0.0/16','10.0.0.0/8','172.16.0.0/12')]

def interfaces():
    flags=QNetworkInterface.InterfaceFlag
    for dev in QNetworkInterface.allInterfaces():
        if not dev.flags() & flags.IsUp or not dev.flags() & flags.IsRunning:
            continue
        for entry in dev.addressEntries():
            addr=entry.ip().toString()
            if any(ipaddress.ip_address(addr) in net for net in LAN):
                yield dev.humanReadableName(),addr

class Transfer:
    def __init__(self,addr,files):
        prefix=self.prefix='/'+secrets.token_urlsafe(24)+'/'
        self.device=''
        self.opened=threading.Event()
        self.end=time.monotonic()+600
        owner=self
        class Handler(BaseHTTPRequestHandler):
            timeout=12
            def log_message(self,*args): pass
            def do_HEAD(self): self.do_GET()
            def do_GET(self):
                items,page=owner.payload
                if time.monotonic()>=owner.end or self.path not in items and self.path!=prefix:
                    self.send_error(404)
                    return
                p=items.get(self.path)
                try:
                    stream=p.open('rb') if p else io.BytesIO(page)
                except OSError:
                    self.send_error(410)
                    return
                with stream:
                    size=stream.seek(0,2)
                    stream.seek(0)
                    self.send_response(200)
                    self.send_header('Content-Length',str(size))
                    self.send_header('Content-Type',TYPES[p.suffix.lower()] if p else 'text/html; charset=utf-8')
                    if p:
                        self.send_header('Content-Disposition',"attachment; filename=media"+p.suffix.lower()+"; filename*=UTF-8''"+quote(p.name))
                    self.send_header('Cache-Control','no-store')
                    self.send_header('Referrer-Policy','no-referrer')
                    self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
                    self.send_header('X-Content-Type-Options','nosniff')
                    self.end_headers()
                    if self.command=='HEAD':return
                    ua=self.headers.get("User-Agent","")
                    owner.device="Android" if "Android" in ua else "iPhone" if "iPhone" in ua else "브라우저"
                    owner.opened.set()
                    try:
                        while time.monotonic()<owner.end:
                            block=stream.read(131072)
                            if not block:break
                            self.wfile.write(block)
                    except OSError: pass
        self.http=ThreadingHTTPServer((addr,0),Handler)
        self.url=f'http://{addr}:{self.http.server_port}{prefix}'
        try:self.select(files)
        except Exception:
            self.http.server_close()
            raise
        threading.Thread(target=self.http.serve_forever,args=(0.1,),daemon=True).start()

    def select(self,files):
        paths=[Path(f).resolve(strict=True) for f in files]
        if any(not p.is_file() or p.suffix.lower() not in TYPES for p in paths):
            raise ValueError('사진 또는 동영상 파일을 선택하세요.')
        prefix=self.prefix
        items={prefix+str(i):p for i,p in enumerate(paths)}
        links=''.join(f'<a download href="{k}">{html.escape(p.name)} ↓</a>' for k,p in items.items())
        extra=('<p>아이폰과 안드로이드에서 사용할 수 있습니다. 원격 제어는 PC의 폰 연결 메뉴에서 따로 설정하세요.</p>')
        if not paths:
            links='<meta http-equiv="refresh" content="4"><p>컴퓨터에서 보낼 파일을 선택하면 이 페이지가 자동으로 갱신됩니다.</p>'
        page=('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
              '<style>body{font:17px system-ui;padding:5%;color:#182049}a{display:block;margin:12px 0;padding:16px;'
              'background:#5046df;border-radius:12px;color:white;overflow-wrap:anywhere}</style>'
              '<h2>인스타 오토 스튜디오</h2>휴대폰 연결 완료'+extra+links).encode()
        if paths:
            payload=quote("\n".join(self.url+str(i) for i in range(len(paths))),safe="")
            shortcut="shortcuts://run-shortcut?name=InstaStudio&amp;input=text&amp;text="+payload
            page+=(f'<a href="{shortcut}">iPhone · 단축어로 전체 저장 후 Instagram 열기</a>'
                   '<p>최초 1회 단축어 앱에서 InstaStudio를 만드세요. 단축어 입력을 줄바꿈으로 분리 → 각 항목 반복 → 반복 항목의 URL 콘텐츠 가져오기 → 사진 앨범에 저장 → 반복 종료 → 앱 열기(Instagram).</p>'
                   '<p>직접 저장하려면 파일을 눌러 다운로드하세요. 아이폰은 파일 앱에서 공유 → 사진 또는 비디오 저장을 선택하세요.</p>').encode()
        self.payload=items,page

    def stop(self):
        self.end=0
        self.http.shutdown()
        self.http.server_close()

def share(parent,connect_only=False):
    import qrcode
    choices=list(interfaces())
    if not choices:
        QMessageBox.information(parent,'Wi-Fi 확인','휴대폰과 이 컴퓨터를 같은 가정용 Wi-Fi에 연결하고 다시 시도하세요.')
        return
    paths=[]
    if not connect_only:paths,_=QFileDialog.getOpenFileNames(parent,'휴대폰으로 보낼 파일 선택','','사진 및 영상 (*.jpg *.jpeg *.png *.mp4 *.mov *.JPG *.JPEG *.PNG *.MP4 *.MOV)')
    if not paths and not connect_only:return
    dialog=QDialog(parent)
    dialog.setWindowTitle('Android · iPhone 공통 QR')
    lay=QVBoxLayout(dialog)
    lay.addWidget(QLabel(('파일 '+str(len(paths))+'개  ·  ' if paths else '')+'같은 Wi-Fi에서 휴대폰 기본 카메라로 스캔하세요.'))
    combo=QComboBox()
    for name,addr in choices:combo.addItem(f'{name}  ·  {addr}',addr)
    lay.addWidget(combo)
    image=QLabel()
    image.setAlignment(Qt.AlignCenter)
    status=QLabel()
    lay.addWidget(image)
    lay.addWidget(status)
    lay.addWidget(QLabel('QR을 가진 사람은 파일을 받을 수 있습니다. 신뢰하는 사설망에서만 사용하세요.\n연결이 안 되면 위에서 Wi-Fi 주소를 선택하고 게스트망과 방화벽 설정을 확인하세요.'))
    if connect_only:
        send=QPushButton("이 연결로 사진·영상 보내기")
        def choose():
            if not active or not active.opened.is_set():
                QMessageBox.information(dialog,"QR 연결","먼저 휴대폰에서 QR을 열고 접속을 확인하세요.")
                return
            chosen,_=QFileDialog.getOpenFileNames(dialog,"휴대폰으로 보낼 파일 선택","","사진 및 영상 (*.jpg *.jpeg *.png *.mp4 *.mov *.JPG *.JPEG *.PNG *.MP4 *.MOV)")
            if not chosen or not active:return
            try:active.select(chosen)
            except (ValueError,OSError) as exc:
                QMessageBox.warning(dialog,"파일 확인",str(exc))
                return
            send.setText(f"{len(chosen)}개 전송 준비 완료 · 휴대폰에서 저장하세요.")
            send.setEnabled(False)
            combo.setEnabled(False)
        send.clicked.connect(choose)
        lay.addWidget(send)
    close=QPushButton('전송 종료')
    close.clicked.connect(dialog.reject)
    lay.addWidget(close)
    timer=QTimer(dialog)
    active=None
    def tick():
        if not active:return
        left=int(active.end-time.monotonic())
        if left<=0:
            dialog.reject()
            return
        status.setText((active.device+' 웹 연결 확인 · 제어 별도' if active.opened.is_set() else '접속 대기 중')+f'  ·  {left//60}:{left%60:02d} 후 종료  ·  창을 닫으면 즉시 종료')
    def start(*_):
        nonlocal active
        if active:active.stop()
        active=None
        image.clear()
        try:
            active=Transfer(combo.currentData(),paths)
            buf=io.BytesIO()
            qrcode.make(active.url,box_size=6,border=4).save(buf,format='PNG')
            pix=QPixmap()
            pix.loadFromData(buf.getvalue())
            image.setPixmap(pix)
            tick()
        except (OSError,ValueError) as exc:
            status.setText(f'전송 준비 실패 · {exc}')
    combo.currentIndexChanged.connect(start)
    timer.timeout.connect(tick)
    try:
        start()
        timer.start(500)
        dialog.exec()
    finally:
        timer.stop()
        if active:active.stop()
        dialog.deleteLater()



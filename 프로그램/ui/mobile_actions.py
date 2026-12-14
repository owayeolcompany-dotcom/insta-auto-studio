from PySide6.QtCore import QThread,Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton,QMessageBox,QTextEdit,QHBoxLayout
from core.ios_control import IOS,lock

class Task(QThread):
    def __init__(self,fn,parent):
        super().__init__(parent)
        self.fn=fn
    def run(self):
        try:self.result=self.fn()
        except Exception as exc:self.result="실행 확인 필요 · "+str(exc)

def controls(parent,caption="",practice=True):
    dialog=QDialog(parent)
    dialog.setWindowTitle("iPhone 자동 조작 · 실기기 검증 전")
    box=QVBoxLayout(dialog)
    from core.ios_control import current_host
    box.addWidget(QLabel("폰 연결 → iPhone 연결 마법사에서 먼저 설정하세요. 현재 주소 · "+current_host()))
    from ui.iphone_share import share
    transfer=QPushButton("사진·영상 QR 전송")
    transfer.clicked.connect(lambda:share(dialog))
    box.addWidget(transfer)
    phone=IOS()
    status=QLabel("연결 확인 후 인스타그램을 여세요.")
    status.setWordWrap(True)
    box.addWidget(status)
    actions=QHBoxLayout()
    box.addLayout(actions)
    edit=QTextEdit()
    edit.setPlainText(caption)
    edit.setMaximumHeight(85)
    box.addWidget(QLabel("게시할 계정과 사진·영상은 아이폰에서 직접 확인하고 선택하세요."))
    box.addWidget(edit)
    row=QHBoxLayout()
    box.addLayout(row)
    buttons=[transfer]
    sent=False
    def start(fn,success):
        if not lock.acquire(False):
            status.setText("다른 iPhone 작업이 진행 중입니다.")
            return
        for b in buttons:b.setEnabled(False)
        status.setText("실행 중…")
        def run():
            try:
                if fn!=phone.connect and not hasattr(phone,"base") and fn!=phone.check:
                    return "먼저 Instagram 열기를 누르세요."
                value=fn()
                return success+(str(value) if fn==phone.check else "")
            finally:lock.release()
        job=Task(run,dialog)
        def done():
            for b in buttons:b.setEnabled(True)
            send.setEnabled(not practice and not sent)
            status.setText(job.result)
        job.finished.connect(done,Qt.ConnectionType.QueuedConnection)
        job.start()
    def add(layout,title,fn):
        btn=QPushButton(title)
        layout.addWidget(btn)
        buttons.append(btn)
        btn.clicked.connect(fn)
        return btn
    add(actions,"제어 연결 확인",lambda:start(phone.check,"연결 응답 · "))
    add(actions,"Instagram 열기",lambda:start(phone.connect,"Instagram 실행 확인"))
    add(actions,"새 게시물",lambda:start(lambda:phone.press(["만들기","새 게시물","Create","New post"]),"파일을 선택하세요."))
    add(row,"다음",lambda:start(lambda:phone.press(["다음","Next"]),"다음 단계 요청 · 화면을 확인하세요."))
    def enter():
        text=edit.toPlainText().strip()
        if text:start(lambda:phone.caption(text),"설명 입력 요청 · 화면을 확인하세요.")
    add(row,"설명 입력",enter)
    def publish():
        nonlocal sent
        if practice or sent or not hasattr(phone,"base"):return
        if QMessageBox.question(dialog,"실제 게시","아이폰에서 계정, 파일, 설명을 확인하셨나요? 지금 실제로 공유합니다.",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:return
        sent=True
        send.setEnabled(False)
        start(lambda:phone.press(["공유","Share"]),"공유 요청 전송 · 프로필에서 게시 여부를 확인하세요. 중복 요청은 차단됩니다.")
    send=add(row,"연습 모드 · 공유 안 함" if practice else "실제 공유",publish)
    send.setEnabled(not practice)
    dialog.exec()
    for job in dialog.findChildren(Task):job.wait()
    dialog.deleteLater()

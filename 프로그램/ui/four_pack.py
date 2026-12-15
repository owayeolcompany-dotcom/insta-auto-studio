"""All entry points target one dialog and the existing creation queue."""
from core import studio_ai as ai_session
import time
from PySide6.QtCore import QUrl,Slot,Qt,QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QPushButton,QPlainTextEdit,QHBoxLayout,QComboBox)
from ui.tab_formats import Job
from core import four_pack as pack
from core import format_engine as eng
from ui.channel_picker import ChannelPicker

def button(parent,context,compact=False):
    """캐러셀 전문 버전: '한 소재로 4종' 기능을 뺐다. 예전 화면 코드가 부르면 보이지 않는 빈 칸만 돌려준다."""
    from PySide6.QtWidgets import QWidget
    blank=QWidget(parent);blank.setFixedSize(0,0);blank.hide()
    return blank

def _old_button(parent,context,compact=False):
    btn=QPushButton("4종 만들기" if compact else "한 소재로 4종 만들기")
    btn.setObjectName("CreateFour")
    btn.setToolTip("릴스 MP4 · 캐러셀 · 단일 게시물 · 스토리")
    btn.setStyleSheet("QPushButton{background:#5145CD;color:white;border:0;border-radius:7px;padding:6px 11px;font-weight:bold} QPushButton:hover{background:#3930a3}")
    btn.clicked.connect(lambda:parent.window().four.open_source(*context()))
    return btn

def source(item):
    return '\n'.join(x for x in (item.title,item.source,item.source_link) if x)

class FourDialog(QDialog):
    def __init__(self,host):
        super().__init__(host)
        self.host=host;self.job=None;self.root=None
        self.setWindowTitle('한 소재로 4종 만들기')
        self.resize(740,490)
        lay=QVBoxLayout(self);lay.setContentsMargins(22,22,22,20);lay.setSpacing(12)
        title=QLabel('한 소재로 4종 만들기');title.setStyleSheet('font-size:21px;font-weight:bold;color:#221D62')
        lay.addWidget(title)
        lay.addWidget(QLabel('릴스 4컷 · 무음 16초 MP4     /     캐러셀 12장     /     단일 게시물 1장     /     스토리 3장'))
        pick=QHBoxLayout()
        self.topics=QComboBox();self.topics.setMinimumContentsLength(20)
        self.topics.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.pick=QPushButton('이 소재 사용')
        self.pick.clicked.connect(lambda:self.source.setPlainText(self.topics.currentData() or ''))
        self.topics.currentIndexChanged.connect(lambda i:self.pick.setEnabled(i>=0))
        pick.addWidget(QLabel('추천 소재'));pick.addWidget(self.topics,1);pick.addWidget(self.pick)
        lay.addLayout(pick)
        self.source=QPlainTextEdit();self.source.setPlaceholderText('소재 한 가지와 확인한 자료를 입력하세요. 기존 편집 내용은 그대로 유지됩니다.')
        lay.addWidget(self.source)
        self.channels=ChannelPicker(self.source.toPlainText)
        self.source.textChanged.connect(self.channels.refresh);lay.addWidget(self.channels)
        line=QHBoxLayout();line.addWidget(QLabel('이미지 스타일'))
        self.medium=QComboBox()
        for name,value in [('실사','Realistic editorial photograph, no illustration.')]:
            self.medium.addItem(name,value)
        for key,label in eng.plush.OPTIONS.items():
            if key:self.medium.addItem(label if key=='cast:D' else '봉제 인형 · '+label,key)
        if ai_session.PHOTOS:
            self.medium.clear()
            self.medium.addItem("실제 사진 검색·검수","")
        self.fixed_media=self.medium.count()
        line.addWidget(self.medium,1);lay.addLayout(line)
        note=QLabel('각 형식의 대본을 새로 작성하고 기본 20장을 제작합니다. 선택한 AI가 대본과 검수를 담당합니다. 자동 게시와 음성 생성은 하지 않습니다.')
        note.setWordWrap(True);note.setStyleSheet('color:#526184;background:#eff4ff;padding:10px;border-radius:6px')
        lay.addWidget(note)
        self.status=QLabel('입력한 소재를 확인한 후 시작하세요.');self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self.status)
        self.clock=QLabel('');self.clock.setStyleSheet('color:#334155;font-weight:bold');self.clock.hide()
        lay.addWidget(self.clock)
        self.started=None
        self.timer=QTimer(self);self.timer.setInterval(1000);self.timer.timeout.connect(self.tick)
        row=QHBoxLayout();lay.addLayout(row)
        self.start=QPushButton('4종 제작 시작');self.start.clicked.connect(self.launch)
        self.start.setStyleSheet('QPushButton{background:#5145cd;color:white;font-weight:bold;padding:10px;border-radius:7px} QPushButton:disabled{background:#9097ac}')
        self.folder=QPushButton('결과 폴더');self.folder.setEnabled(False)
        self.folder.clicked.connect(lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.root))))
        close=QPushButton('닫기');close.clicked.connect(self.hide)
        self.gallery=QPushButton('4종 결과 보기');self.gallery.hide()
        self.gallery.clicked.connect(self.show_results)
        row.addWidget(self.start,1);row.addWidget(self.gallery);row.addWidget(self.folder);row.addWidget(close)
        for b in self.findChildren(QPushButton):b.setAutoDefault(False)
    def tick(self):
        if self.started is None:return
        from ui.step_progress_bar import format_elapsed
        self.clock.setText('⏱ 진행 시간 '+format_elapsed(time.monotonic()-self.started));self.clock.show()
    def show_results(self):
        from ui.result_gallery import Gallery
        Gallery(self,self.result_root,self.results).exec()
    def start_direct(self,text,key,medium=''):
        if self.job:return
        self.hide()
        self.open_source(text,key,medium,visible=False)
        self.launch()
        if not self.job:self.host.format_tab.pack_progress(text.splitlines()[0],self.status.text(),False,self.root)

    def open_source(self,text='',key='auto',medium='',visible=True):
        if not self.job:
            self.topics.clear()
            for t in self.host.format_tab.suggestions.items:self.topics.addItem(t.title,source(t))
            self.topics.setCurrentIndex(self.topics.findData(text) if text else (0 if self.topics.count() else -1))
            self.pick.setEnabled(self.topics.currentIndex()>=0)
            self.source.setPlainText(text);self.channels.restore(key)
            if self.medium.count()>self.fixed_media:self.medium.removeItem(self.fixed_media)
            if ai_session.PHOTOS:medium=""
            if medium and self.medium.findData(medium)<0:self.medium.addItem('현재 화면 설정',medium)
            self.medium.setCurrentIndex(max(0,self.medium.findData(medium)))
            self.start.setEnabled(True)
            self.status.setText('소재와 설정을 확인하세요.' if not self.root else '결과 폴더에서 직전 작업을 확인할 수 있습니다.')
        if visible:self.show();self.raise_();self.activateWindow()
    def set_busy(self,flag):
        for w in [self.start,self.channels,self.medium,self.source,self.topics]:w.setEnabled(not flag)
        self.pick.setEnabled(not flag and bool(self.topics.count()))
    def launch(self):
        if self.job:return
        text=self.source.toPlainText().strip()
        if not text:self.status.setText('소재를 먼저 입력하세요.');return
        key=self.channels.key();medium=self.medium.currentData()
        try:root=eng.folder()
        except OSError as exc:self.status.setText(str(exc));return
        self.title_snapshot=text.splitlines()[0]
        self.gallery.hide()
        self.root=root;self.folder.setEnabled(True);self.set_busy(True)
        cid=next((getattr(t,"cmd_id","02") for t in self.host.format_tab.suggestions.items if source(t).strip()==text),"02")
        job=Job(lambda progress:pack.run(root,text,key,medium,progress,cid),self)
        self.job=job
        self.started=time.monotonic();self.timer.start();self.tick()
        self.show_state("제작 대기 중")
        job.progress.connect(self.show_state)
        job.finished.connect(self.complete)
        self.host.content_page.queue.append((None,job))
        self.host.content_page.pump()
    @Slot(str)
    def show_state(self,text):
        self.status.setText(text)
        self.host.format_tab.pack_progress(self.title_snapshot,text,True,self.root)
        self.host.btn_four.setText('4종 제작 · 진행 보기')
        self.host.statusBar().showMessage(text)
    @Slot()
    def complete(self):
        job=self.job;self.job=None;self.set_busy(False)
        self.timer.stop()
        if self.started is not None:
            from ui.step_progress_bar import format_elapsed
            self.clock.setText('걸린 시간 '+format_elapsed(time.monotonic()-self.started));self.clock.show()
        self.started=None
        if job.error:msg='확인 필요 · '+job.error
        else:
            results=job.result
            self.results=results;self.result_root=self.root;self.gallery.show()
            msg='   /   '.join(it['name']+' '+it['status'] for it in results)
            errors=[it['name']+' · '+it['error'][:95] for it in results if it.get('error')]
            if errors:msg+='\n'+errors[0]+'  (진행.json 참고)'
        self.status.setText(msg)
        self.host.format_tab.pack_progress(self.title_snapshot,msg,False,self.root)
        self.host.statusBar().showMessage(msg.splitlines()[0],30000)
        self.host.btn_four.setText('한 소재로 4종 만들기')
        job.deleteLater()


"""Format-first workspace. Keep each request frozen while the user browses."""
from core import studio_ai as ai_session
from pathlib import Path
from dataclasses import dataclass
import time
from PySide6.QtCore import Qt, QUrl, Slot, QTimer
from PySide6.QtGui import QDesktopServices,QPixmap
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,
    QLineEdit,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
    QDialog,QCheckBox,QSpinBox,QMessageBox,QApplication,QProgressBar,QFileDialog)
from core import format_routes as routes,benchmark,channel_style as cs,four_pack as engine
from core import format_engine as e
from ui.tab_formats import Job
from ui.four_pack import source

NAMES=engine.NAMES
SIZES=('16초 · 무음','12장','1장','3장')
PURPOSE=('공감 · 시연','비교 · 절차','사진 · 한 문장','알림 · 참여')
# 정보 전달용이라 실제 모습을 보여 주는 실사만 쓴다(그림체 선택지 없음).
MEDIA={'실사':'Realistic editorial photograph, no illustration. Set in South Korea with Korean people. '}
BASE_TEMPLATES={'default':'기본 디자인','senior':'큰 글씨 정보형','magazine':'매거진 포토','dark_rank':'랭킹형','story':'스토리 컷 분할'}
class _Templates(dict):
    """기본 디자인 + 칼카피 채널 즐겨찾기(분석이 끝난 칸)를 그때그때 합쳐서 보여 준다."""
    def _all(self):
        from core import kalcopy_channels
        return {**BASE_TEMPLATES,**kalcopy_channels.names()}
    def __contains__(self,k):return k in self._all()
    def __getitem__(self,k):return self._all()[k]
    def items(self):return self._all().items()
    def get(self,k,d=None):return self._all().get(k,d)
TEMPLATES=_Templates()
PRIMARY="QPushButton{background:#5046df;color:white;border:0;border-radius:8px;padding:13px 22px;font-weight:bold;font-size:17px} QPushButton:hover{background:#3932b8} QPushButton:disabled{background:#a2acc9}"
def line(layout):
    row=QHBoxLayout();row.setSpacing(8);layout.addLayout(row);return row

def label(text,style=''):
    x=QLabel(text);x.setTextFormat(Qt.TextFormat.PlainText);x.setWordWrap(True)
    if style:x.setStyleSheet(style)
    return x

def button(row,name,func):
    b=QPushButton(name);row.addWidget(b);b.clicked.connect(lambda _:func());return b

@dataclass(frozen=True)
class Plan:
    fmt:int
    text:str
    key:str
    medium:str
    template:str
    count:int
    cid:str="02"
    topic:str=""

def produce(plan,preview,prior,notify):
    from core.article_context import enrich
    i=plan.fmt
    if prior:
        work,material,prepared=prior
    else:
        folder=e.folder()
        work=folder/NAMES[i]
        notify("원문 확인 중")
        material=enrich(plan.text,folder)
        prepared=None
    result=engine.make_one(work,i,material,plan.key,plan.medium,notify,template=plan.template,
                           count=plan.count,preview=preview,prepared=prepared,cid=plan.cid,topic=plan.topic)
    return (work,material,result) if preview else result

class Custom:
    """사용자가 직접 넣은 대본·기사 본문(추천 목록 대신)."""
    def __init__(self,title,body):
        self.title=title;self.source=body;self.source_link='';self.cmd_id='02'
        self.is_my_topic=False;self.mode_label='직접 입력'

class SimpleStudio(QWidget):
    def __init__(self,page):
        super().__init__()
        self.page=page
        self.panel=page.topic_panel
        self.items=[];self.routes={};self.pending=None;self.classifier=None
        self.jobs={};self.history={};self.prepared={};self.selected={};self.settings={}
        self.active=1;self.rows=[]
        layout=QVBoxLayout(self);layout.setContentsMargins(12,8,12,8);layout.setSpacing(9)
        from PySide6.QtWidgets import QStackedWidget,QPlainTextEdit,QMenu,QFrame,QGridLayout
        self.custom=None;self.design_job=None
        BIG="QPushButton{background:#5046df;color:white;border:0;border-radius:12px;padding:16px 26px;font-weight:bold;font-size:20px} QPushButton:hover{background:#3932b8} QPushButton:disabled{background:#a2acc9}"
        CARD="QPushButton{background:white;border:2px solid #c9cdf5;border-radius:16px;padding:18px;font-size:19px;font-weight:bold;color:#1d2a4d;text-align:center} QPushButton:hover{border:3px solid #5046df;background:#f4f3ff}"
        BOX="QFrame#Card{background:white;border:2px solid #c9cdf5;border-radius:16px} QFrame#Card QLabel{background:transparent}"
        def title(v,text):
            x=label(text,"font-size:27px;font-weight:bold;color:#141c3d");v.addWidget(x);return x
        # 맨 위: 지금 몇 단계인지(글자로만) + 더보기
        top=line(layout)
        self.crumb=QLabel();self.crumb.setTextFormat(Qt.TextFormat.RichText);top.addWidget(self.crumb,1)
        self.more=QPushButton("기존 카드 편집기");self.more.hide();top.addWidget(self.more)
        extra=QPushButton("더보기 ▾");extra.setStyleSheet("QPushButton{font-size:16px;padding:8px 16px}")
        menu=QMenu(extra)
        menu.addAction("분야별 분석",lambda:benchmark.show(self))
        menu.addAction("기존 카드 편집기",lambda:self.more.click())
        extra.setMenu(menu);top.addWidget(extra)
        # 캐러셀 전문 버전: 형식 버튼은 상태 계산용으로만 두고 화면에는 보이지 않는다.
        hidden=QWidget();hidden.hide();tabs=QHBoxLayout(hidden);self.tabs=[]
        for i,name in enumerate(NAMES):
            b=QPushButton(name);b.setCheckable(True);b.clicked.connect(lambda _=False,k=i:self.switch(k));tabs.addWidget(b);self.tabs.append(b)
            if i!=1:b.hide()
        layout.addWidget(hidden)
        self.steps=QStackedWidget();layout.addWidget(self.steps,1)
        # 40~60대 사용자 기준: 기본 글씨 16px 이상, 진한 글자색, 넉넉한 버튼
        self.setStyleSheet("QLabel{font-size:17px;color:#1d2a4d} QPushButton{font-size:17px;padding:10px 18px;min-height:24px}"
                           " QLineEdit,QComboBox,QPlainTextEdit{font-size:18px;padding:8px;color:#111a38} QCheckBox{font-size:16px}")
        def page():
            w=QWidget();v=QVBoxLayout(w);v.setContentsMargins(0,6,0,0);v.setSpacing(12);self.steps.addWidget(w);return v
        # ---------------- ① 무엇을 만들까요?
        v=page()
        title(v,"무엇을 만들까요?")
        v.addWidget(label("아래 목록에서 만들고 싶은 소재를 한 번 누르세요. 원하는 주제가 없으면 위 칸에 적고 [찾기]를 누르세요.","color:#33406a"))
        row=line(v)
        self.query=QLineEdit();self.query.setPlaceholderText("만들고 싶은 주제 (예: 실업급여, 에스파 신곡)")
        self.query.setClearButtonEnabled(True);self.query.setMinimumHeight(48);row.addWidget(self.query,1)
        self.query.returnPressed.connect(self.search)
        b=button(row,"찾기",self.search);b.setStyleSheet(PRIMARY)
        self.reset=button(row,"오늘의 추천",self.restore)
        self.filter=QComboBox();self.filter.addItems(["모든 분야","예정 정책","정보성","연예인","이슈성","내 계정 주제"]);row.addWidget(self.filter)
        self.all=QCheckBox("전체 소재 보기");self.all.setChecked(True);self.all.hide()
        self.note=label("추천을 기다리고 있습니다.","color:#33406a;font-size:16px")
        v.addWidget(self.note)
        self.list=QTableWidget(0,3)
        self.list.setHorizontalHeaderLabels(["소재","추천 이유",""])
        self.list.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.verticalHeader().hide();self.list.setWordWrap(False)
        self.list.verticalHeader().setDefaultSectionSize(56)
        self.list.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.list.setColumnWidth(1,260);self.list.setColumnHidden(2,True)
        self.list.setMinimumHeight(220)
        self.list.setStyleSheet("QTableWidget{background:white;border:1px solid #c5cee6;border-radius:10px;font-size:19px;color:#111a38} QHeaderView::section{font-size:16px;font-weight:bold;padding:6px} QTableWidget::item{padding:8px} QTableWidget::item:hover{background:#f1f0ff} QTableWidget::item:selected{background:#e6e7ff;color:#2e279f;font-weight:bold}")
        v.addWidget(self.list,1)
        self.list.cellClicked.connect(lambda *_:self.pick_topic())
        own=line(v)
        self.own=QPushButton("✍  내가 쓴 글(대본·기사)로 만들기");self.own.setCheckable(True);own.addWidget(self.own);own.addStretch()
        self.own_box=QWidget();ob=QHBoxLayout(self.own_box);ob.setContentsMargins(0,0,0,0)
        self.script=QPlainTextEdit();self.script.setFixedHeight(110)
        self.script.setPlaceholderText("첫 줄: 제목\n둘째 줄부터: 대본이나 기사 본문을 붙여 넣으세요")
        ob.addWidget(self.script,1)
        self.script_go=QPushButton("이 글로 만들기 →");self.script_go.setStyleSheet(BIG);self.script_go.clicked.connect(lambda:self.use_script());ob.addWidget(self.script_go)
        self.own_box.hide();v.addWidget(self.own_box)
        self.own.toggled.connect(self.own_box.setVisible)
        # ---------------- ② 어떤 모양으로 만들까요?
        v=page()
        self.design_topic=label("","color:#4b43d7;font-size:17px;font-weight:bold");v.addWidget(self.design_topic)
        title(v,"어떤 모양으로 만들까요?")
        v.addWidget(label("아래 셋 중 하나만 누르세요. 누르면 바로 만들기 화면으로 넘어갑니다.","color:#33406a"))
        grid=QGridLayout();grid.setSpacing(14);v.addLayout(grid)
        # 카드 1: 자동
        self.auto_card=QPushButton("✨\n\n자동으로 골라 주세요\n\n이 소재에 어울리는 모양을\n프로그램이 골라 줍니다")
        from PySide6.QtWidgets import QSizePolicy
        self.auto_card.setStyleSheet(CARD);self.auto_card.setMinimumHeight(250);self.auto_card.clicked.connect(self.choose_auto)
        self.auto_card.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        grid.addWidget(self.auto_card,0,0)
        # 카드 2: 링크
        c=QFrame();c.setObjectName("Card");c.setStyleSheet(BOX);c.setMinimumHeight(250);cv=QVBoxLayout(c);cv.setContentsMargins(18,16,18,16);cv.setSpacing(10)
        cv.addWidget(label("🔗  따라 하고 싶은 채널이 있어요","font-size:19px;font-weight:bold;color:#1d2a4d"))
        self.link=QLineEdit();self.link.setPlaceholderText("인스타 게시물 링크 붙여 넣기");self.link.setMinimumHeight(48)
        self.link.returnPressed.connect(self.analyze_link);cv.addWidget(self.link)
        self.link_go=QPushButton("이 채널처럼 만들기 →");self.link_go.setStyleSheet(BIG);self.link_go.clicked.connect(self.analyze_link);cv.addWidget(self.link_go)
        self.caps=QPushButton("링크가 안 되면: 캡처 사진 넣기");self.caps.clicked.connect(self.analyze_captures);cv.addWidget(self.caps)
        self.link_state=label("","color:#33406a;font-size:16px");cv.addWidget(self.link_state);cv.addStretch()
        grid.addWidget(c,0,1)
        # 카드 3: 저장한 디자인
        c=QFrame();c.setObjectName("Card");c.setStyleSheet(BOX);c.setMinimumHeight(250);cv=QVBoxLayout(c);cv.setContentsMargins(18,16,18,16);cv.setSpacing(10)
        cv.addWidget(label("⭐  전에 저장한 모양","font-size:19px;font-weight:bold;color:#1d2a4d"))
        self.saved_buttons=[]
        from core import kalcopy_channels as kc
        for slot in kc.SLOTS:
            b=QPushButton();b.setStyleSheet("QPushButton{font-size:18px;padding:12px;text-align:left} QPushButton:hover{background:#f1f0ff}")
            b.clicked.connect(lambda _=False,sl=slot:self.choose_saved(sl));cv.addWidget(b);self.saved_buttons.append(b)
        self.saved_none=label("아직 없어요.\n링크로 만들면 여기에 저장되어\n다음부터 한 번에 고를 수 있어요.","color:#5a6688;font-size:16px");cv.addWidget(self.saved_none)
        cv.addStretch()
        grid.addWidget(c,0,2)
        for k in range(3):grid.setColumnStretch(k,1)
        acc=line(v)
        acc.addWidget(label("카드 왼쪽 위에 들어갈 내 계정 이름","font-weight:bold"))
        self.account=QLineEdit();self.account.setPlaceholderText("예: money_note_kr (링크 말고 이름만)");self.account.setMinimumHeight(44)
        self.account.editingFinished.connect(self.save_account);acc.addWidget(self.account,1)
        v.addStretch()
        nav=line(v);button(nav,"← 소재 다시 고르기",lambda:self.goto(0));nav.addStretch()
        # ---------------- ③ 만들기
        v=page()
        title(v,"이대로 만들까요?")
        self.head=label("","font-size:22px;font-weight:bold;color:#2e279f")
        v.addWidget(self.head)
        self.detail=label("","color:#26345a;font-size:18px")
        v.addWidget(self.detail)
        self.create=QPushButton("캐러셀 만들기 시작");self.create.setStyleSheet(BIG.replace("font-size:20px","font-size:24px"));self.create.setMinimumHeight(80)
        self.create.clicked.connect(lambda:self.start(self.active,False));v.addWidget(self.create)
        self.statusline=line(v)
        self.state=label("","background:#e8edff;color:#1d2a6b;border-radius:10px;padding:14px;font-size:18px")
        self.statusline.addWidget(self.state,1)
        self.open=button(self.statusline,"결과 보기",self.result)
        self.open.hide()
        # 진행 중 표시: 움직이는 막대 + 1초마다 바뀌는 진행 시간. 멈춘 것과 진행 중을 구분할 수 있게 한다.
        self.busy=QProgressBar();self.busy.setRange(0,0);self.busy.setFixedHeight(10);self.busy.setTextVisible(False)
        self.busy.setStyleSheet("QProgressBar{background:#e2e8f0;border:none;border-radius:5px} QProgressBar::chunk{background:#4b43d7;border-radius:5px}")
        self.busy.hide();v.addWidget(self.busy)
        v.addStretch()
        # 자주 안 쓰는 설정은 접어 둔다
        self.adv=QPushButton("세부 설정 ▾");self.adv.setCheckable(True)
        adv=QWidget();actions=QHBoxLayout(adv);actions.setContentsMargins(0,0,0,0)
        self.preview=button(actions,"첫 장만 먼저 보기",lambda:self.start(self.active,True))
        self.edit=button(actions,"장 수·사진 바꾸기",self.customize)
        self.pin=button(actions,"계정 주제 정하기",self.set_profile)
        self.multi=button(actions,"여러 형식 선택",self.multiple);self.multi.hide()
        actions.addStretch();adv.hide();self.adv.toggled.connect(adv.setVisible)
        nav=line(v);button(nav,"← 모양 다시 고르기",lambda:self.goto(1));nav.addStretch();nav.addWidget(self.adv)
        v.addWidget(adv)
        # ---------------- ④ 완성
        v=page()
        self.done_title=label("","font-size:24px;font-weight:bold;color:#171f45")
        v.addWidget(self.done_title)
        self.sheet=QLabel("완성되면 전체 카드가 여기에 나옵니다.");self.sheet.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sheet.setMinimumHeight(260);self.sheet.setStyleSheet("background:#f1f4fb;border-radius:10px;color:#26345a;font-size:17px")
        v.addWidget(self.sheet,1)
        acts=line(v)
        button(acts,"카드 크게 보기",self.result)
        button(acts,"글·사진 고치기",lambda:self.more.click())
        button(acts,"완성 폴더 열기",self.open_folder)
        acts.addStretch()
        b=button(acts,"새로 만들기 →",lambda:self.goto(0));b.setStyleSheet(BIG)
        self.spin=0
        self.clock=QTimer(self);self.clock.setInterval(1000);self.clock.timeout.connect(self.tick)
        layout.addWidget(label("제작 방식: "+ai_session.MODE+"  (바꾸려면 왼쪽 [연결 · 설정])","font-size:14px;color:#3d4a6e"))
        self.list.currentCellChanged.connect(self.select)
        self.filter.currentIndexChanged.connect(self.populate)
        self.query.textChanged.connect(self.populate)
        self.all.toggled.connect(self.populate)
        self.panel.recommendations_updated.connect(self.receive)
        self.panel.search_finished.connect(self.receive)
        self.panel.refresh_started.connect(lambda:self.note.setText("새 추천을 불러오는 중입니다."))
        self.receive(self.panel._result)

    def showEvent(self,event):
        super().showEvent(event)
        if self.steps.currentIndex()==1:self.refresh_designs()
        if not self.crumb.text():self.goto(self.steps.currentIndex())
        self.classify()

    def resume_cards(self):
        if self.page.occupied():
            QMessageBox.information(self,"이어서 제작","현재 작업이 끝난 뒤 다시 누르거나 새 작업 탭을 열어 주세요.")
            return
        self.page.advanced(True)
        self.page.inner_tabs.setCurrentIndex(0)
        self.page._resume_images()

    def refresh(self):
        self.query.clear();self.panel.refresh_recommendations(use_ai=False)

    def search(self):
        q=self.query.text().strip()
        if q:
            self.note.setText("새 소재 검색 중…")
            self.panel.run_search(q)
        else:self.restore()

    def restore(self):
        self.query.clear();self.filter.setCurrentIndex(0);self.panel.reset_to_recommendations()

    def receive(self,result):
        incoming=list(routes.unique(result.items if result else []))
        if not incoming and self.items and not self.panel._is_search_mode:
            self.note.setText("새 소재를 받지 못해 기존 목록을 유지합니다.")
            return
        self.incoming=incoming
        if not self.items or not incoming:self.items=incoming
        self.reset.setVisible(True)
        self.problem=''
        self.pending=tuple(t.title for t in incoming)
        if not incoming:self.routes={}
        self.query.clear()
        if self.panel._is_search_mode and self.filter.currentIndex():
            # 검색 결과는 '연예인'·'정보성' 같은 분야 분류가 아직 없다. 분야 칸 때문에 결과가 다 숨지 않게 모든 분야로 보여 준다.
            self.filter.blockSignals(True);self.filter.setCurrentIndex(0);self.filter.blockSignals(False)
        self.populate()
        if self.isVisible():self.classify()

    def classify(self):
        if self.classifier or not self.pending or not self.isVisible():return
        titles=self.pending;self.pending=None
        job=Job(lambda _:routes.classify(titles),self)
        job.titles=titles;self.classifier=job
        job.finished.connect(self.classified)
        self.populate();job.start()

    @Slot()
    def classified(self):
        job=self.classifier;self.classifier=None
        if job.titles==tuple(t.title for t in self.incoming):
            self.items=self.incoming
            self.pending=None
            self.routes=job.result or {}
            self.problem=job.error
            if not self.routes and not self.problem:self.problem='추천 형식을 판단할 근거가 부족합니다.'
        job.deleteLater();self.populate();self.classify()

    def switch(self,i):
        self.active=i
        notice=getattr(self.window(),'format_notice',None)
        if notice and getattr(notice,"target",None)==(self.page,i):notice.hide()
        self.populate()

    def suggestion(self,item,i=None):
        codes=self.routes.get(item.title,[])
        if isinstance(codes,str):codes=[codes]
        target=self.active if i is None else i
        matches=[routes.OPTIONS[c] for c in codes if c in routes.OPTIONS]
        return next((r for r in matches if r[0]==target),matches[0] if matches else None)

    def option(self,item,i):
        rec=self.suggestion(item,i)
        if rec and rec[0]==i:return rec[1:]
        return (PURPOSE[i],'실사','default' if i==1 else '')

    def populate(self,*_):
        term=benchmark.norm(self.query.text())
        category=self.filter.currentText()
        pool=[t for t in self.items if term in benchmark.norm(t.title+' '+t.source) and
              (category=='모든 분야' or (category=='내 계정 주제' and t.is_my_topic) or
               (category=='예정 정책' and t.source.startswith('예정 정책')) or category in t.mode_label)]
        self.counts=[sum(bool(self.suggestion(t,i) and self.suggestion(t,i)[0]==i) for t in pool) for i in range(4)]
        manual=self.all.isChecked() or bool(self.problem) or bool(self.classifier) or bool(self.pending)
        preferred=[];additional=[]
        for t in pool:
            target=self.suggestion(t)
            (preferred if target and target[0]==self.active else additional).append(t)
        # 분류가 끝난 뒤 '이 형식 추천'만 남기면 목록이 갑자기 줄어 보인다. 추천을 먼저, 나머지 후보는 아래에 계속 보여 준다.
        self.rows=preferred+additional
        self.pin.setVisible(self.active==1)
        self.list.blockSignals(True);self.list.setRowCount(0)
        current=0
        for n,t in enumerate(self.rows):
            self.list.insertRow(n)
            if self.selected.get(self.active)==t.title:current=n
            reason,media,_=self.option(t,self.active)
            route=self.suggestion(t)
            if manual and not route:reason='직접 선택'
            if route and route[0]!=self.active:reason=NAMES[route[0]]+' 추천 · '+route[1]
            media=self.settings.get((t.title,self.active),(media,))[0]
            media="실제 사진" if ai_session.PHOTOS else e.plush.OPTIONS.get(media,media)
            for col,value in enumerate((t.title,reason,media)):
                cell=QTableWidgetItem(value);cell.setToolTip(value+'\n'+t.source)
                self.list.setItem(n,col,cell)
        if self.rows:self.list.selectRow(current)
        self.list.blockSignals(False)
        note=f"{NAMES[self.active]} 추천 {self.counts[self.active]}개 · 원하는 소재를 한 줄 선택하세요."
        if self.classifier:note=ai_session.LABEL+"에서 새 소재 분류 중 · 현재 목록은 계속 사용할 수 있어요."
        elif self.problem:note=self.problem[:95]+" · 전체 소재에서 직접 선택하세요."
        elif not self.rows:note="목록이 비어 있어요. [오늘의 추천]을 누르거나, 주제를 적고 [찾기]를 눌러 주세요."
        else:note=f"{NAMES[self.active]} 추천 {len(preferred)}개 먼저 표시 · 다른 후보 {len(additional)}개 · 전체 {len(pool)}개"
        self.note.setText(note)
        self.select(auto=True);self.update_status()

    def current(self):
        if self.custom:return self.custom
        n=self.list.currentRow()
        return self.rows[n] if 0<=n<len(self.rows) else None

    def plan(self,i):
        t=self.current()
        _,media,tpl=self.option(t,i)
        default=(media,tpl or 'auto',engine.COUNTS[i])
        media,design,count=self.settings.get((t.title,i),default)
        from core.carousel_policy import profile
        pinned=profile() if i==1 else {}
        if pinned.get("design"):design=pinned["design"]
        if pinned.get("media"):media=pinned["media"]
        if ai_session.PHOTOS:media="실사"
        from core import kalcopy_channels as _kc
        if design=='auto' and i==1 and _kc.current():design=_kc.current()  # ②에서 고른 저장 모양
        key=cs.choose('auto' ,t.title,i) if design=='auto' else (design if design in cs.REFS else '')
        from core import kalcopy_channels
        if i==1 and kalcopy_channels.is_slot(design) and (t.title,i) not in self.settings:
            count=max(9,min(20,int(kalcopy_channels.spec(design).get('slides') or count)))  # 칼카피 채널의 보통 장 수(캐러셀 규칙 9~20장 안으로)
        return Plan(i,source(t),key,MEDIA.get(media,media),design if design in TEMPLATES else '',count,getattr(t,'cmd_id','02') if i==1 else '02',pinned.get('topic') or '')

    # ---------------------------------------------------------- 단계 이동
    def goto(self,k):
        if k>=1 and not self.current():
            k=0;self.note.setText("먼저 소재를 한 줄 고르거나 대본을 넣어 주세요.")
        if k==3 and not self.done_path():k=2
        self.steps.setCurrentIndex(k)
        names=["① 소재 고르기","② 모양 고르기","③ 만들기","④ 완성"]
        self.crumb.setText("  →  ".join(f"<b style='color:#4b43d7;font-size:18px'>{n}</b>" if j==k else f"<span style='color:#8a93b0;font-size:16px'>{n}</span>" for j,n in enumerate(names)))
        if k==1:
            self.refresh_designs()
            t=self.current();self.design_topic.setText("소재: "+t.title if t else "")
        if k==2:self.select()
        if k==3:self.show_done()

    def pick_topic(self):
        self.custom=None
        self.select()
        if self.current():self.goto(1)

    def open_payload(self,payload):
        """홈·추천 카드의 [이 소재로 만들기]: 옛 제작 화면 대신 새 만들기 화면 ②(모양 고르기)로 바로 간다."""
        title=str(payload.get("title") or "").strip()
        if not title:return False
        item=Custom(title[:120],str(payload.get("source") or "").strip())
        item.source_link=str(payload.get("source_link") or "").strip()
        item.cmd_id=str(payload.get("cmd_id") or "02")
        item.mode_label=str(payload.get("mode_label") or "추천 소재")
        self.custom=item
        self.select();self.goto(1)
        return True

    def use_script(self):
        text=self.script.toPlainText().strip()
        lines=[x.strip() for x in text.splitlines() if x.strip()]
        if not text:
            QMessageBox.information(self,"대본 넣기","대본이나 기사 본문을 붙여 넣거나, 만들고 싶은 주제(예: 에스파 신곡)를 적어 주세요.");return
        if len(lines)<2 or len(text)<40:
            # 짧은 낱말만 적었으면 대본이 아니라 '이 주제로 소재를 찾아 달라'는 뜻으로 보고 새 소재를 검색한다.
            q=" ".join(lines)[:60]
            self.script.clear()
            self.query.setText(q);self.search()
            self.note.setText(f"'{q}'은(는) 대본이 아니라 주제로 보고 새 소재를 찾는 중입니다… 목록에서 하나를 고르세요.")
            return
        self.custom=Custom(lines[0][:90],"\n".join(lines[1:]))
        self.select();self.goto(1)

    # ---------------------------------------------------------- ② 모양 고르기
    def refresh_designs(self):
        from core import kalcopy_channels as kc
        any_saved=False
        for slot,b in zip(kc.SLOTS,self.saved_buttons):
            ok=kc.is_slot(slot)
            b.setVisible(ok);any_saved|=ok
            if ok:b.setText("⭐  "+(kc.entry(slot).get("name") or "저장한 모양")+"\n     "+(kc.entry(slot).get("summary") or "")[:26])
        self.saved_none.setVisible(not any_saved)
        if not self.account.hasFocus():
            self.account.setText(next((kc.entry(s).get("account","") for s in kc.SLOTS if kc.entry(s).get("account")),""))
        idle=self.design_job is None
        for w in (self.link,self.link_go,self.caps,self.auto_card,*self.saved_buttons):w.setEnabled(idle)

    def choose_auto(self):
        from core import kalcopy_channels as kc
        kc.use("");self.goto(2)

    def choose_saved(self,slot):
        from core import kalcopy_channels as kc
        kc.use(slot);self.goto(2)

    def save_account(self):
        """카드 이름표용 계정 이름. 링크를 넣으면 지우고 안내한다. 저장한 모든 모양에 같은 이름을 쓴다."""
        from core import kalcopy_channels as kc
        text=self.account.text().strip();name=kc.clean_account(text)
        if name!=text:
            url=kc.clean_link(text)
            if url and not self.link.text().strip() and not name:self.link.setText(url)
            self.account.setText(name)
            self.link_state.setText("계정 이름 칸에는 이름만 넣어 주세요. 링크는 위 링크 칸에 넣었어요.")
        for slot in kc.SLOTS:
            e=kc.entry(slot)
            if e.get("spec") and e.get("account","")!=name:
                e["account"]=name;kc.save(slot,e)

    def _design_slot(self):
        from core import kalcopy_channels as kc
        return next((s for s in kc.SLOTS if not kc.is_slot(s)),kc.SLOTS[0])

    def analyze_link(self):
        from core import kalcopy_channels as kc
        if self.design_job:return
        url=kc.clean_link(self.link.text())
        if not url:
            self.link_state.setText("인스타 게시물 링크를 붙여 넣어 주세요. (https:// 로 시작하는 주소)");return
        self.link.setText(url)
        slot=self._design_slot()
        if kc.is_slot(slot):kc.clear(slot)
        self._run_design(slot,url)

    def analyze_captures(self):
        from core import kalcopy_channels as kc
        if self.design_job:return
        files,_=QFileDialog.getOpenFileNames(self,"따라 할 채널의 게시물 캡처 고르기 (3~10장)","","이미지 (*.jpg *.jpeg *.png *.webp)")
        if not files:return
        slot=self._design_slot()
        if kc.is_slot(slot):kc.clear(slot)
        if not kc.add_images(slot,files):
            self.link_state.setText("넣을 수 있는 사진이 없어요. jpg·png 캡처를 골라 주세요.");return
        self._run_design(slot,"")

    def _run_design(self,slot,url):
        from core import kalcopy_channels as kc
        from ui.kalcopy_channels import _Job
        self.save_account()
        account=self.account.text().strip()
        host=url.split("/")[2] if url else ""
        name=("인스타 채널" if "instagram" in host else host.replace("www.","")) or "캡처한 채널"
        def work():
            if url:kc.collect_link(slot,url)
            return kc.analyze(slot,name,account)
        job=_Job(work,self);self.design_job=job;self.design_slot=slot
        job.finished.connect(self._design_done)
        self.link_state.setText("⏳ 그 채널의 모양을 살펴보는 중이에요… (30초쯤 걸려요)")
        self.refresh_designs();job.start()

    @Slot()
    def _design_done(self):
        from core import kalcopy_channels as kc
        job,self.design_job=self.design_job,None
        if job.error:
            self.link_state.setText("이 링크로는 모양을 가져오지 못했어요. [캡처 사진 넣기]로 해 보세요.\n("+str(job.error)[:80]+")")
            self.refresh_designs()
        else:
            kc.use(self.design_slot if kc.is_slot(self.design_slot) else "")
            self.link_state.setText("✔ 완료! 이 모양으로 만들기 화면으로 넘어갑니다.");self.link.clear()
            self.refresh_designs();self.goto(2)
        job.deleteLater()

    def busy_design(self):
        return self.design_job is not None

    def done_path(self):
        h=self.history.get(1)
        return h[2] if h and not h[3] and h[2] and not isinstance(h[2],Plan) else None

    def show_done(self):
        path=self.done_path()
        if not path:return
        h=self.history[1]
        self.done_title.setText("✔ 완성 · "+h[1][:60]+"   ("+h[0].split(" · ",1)[-1]+")")
        img=QPixmap(str(Path(path)/'전체_미리보기_시트.jpg'))
        if img.isNull():self.sheet.setText("미리보기 시트가 없습니다. [완성 폴더 열기]로 확인하세요.")
        else:self.sheet.setPixmap(img.scaled(max(400,self.sheet.width()-20),max(260,self.sheet.height()-20),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))

    def open_folder(self):
        path=self.done_path()
        if path:QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def context(self):
        if not self.current():return '','auto',''
        p=self.plan(self.active)
        return p.text,p.key,p.medium

    def select(self,*_,auto=False):
        t=self.current();i=self.active
        for w in [self.edit,self.multi,self.create,self.preview]:w.setEnabled(bool(t) and i not in self.jobs)
        self.create.setText('캐러셀 만들기 시작')
        if not t:
            self.head.setText("소재를 선택해 주세요");self.detail.clear();return
        # 사용자가 직접 고른 소재만 기억한다(분류 중에 고른 것도 유지). 목록을 다시 그릴 때의 자동 선택은 기록하지 않는다.
        if not auto:self.selected[i]=t.title
        p=self.plan(i)
        name=next((k for k,v in MEDIA.items() if v==p.medium),e.plush.OPTIONS.get(p.medium,'기본'))
        design=TEMPLATES[p.template] if p.template else cs.profile(p.key)['label']+' · '+cs.profile(p.key)['layout']
        info='사진 모션 · 16초 무음 MP4' if not i else f'{p.count}장 JPG'
        if i==1:
            from core.carousel_policy import profile
            name={"05":"실제 사진 전용"}.get(p.cid,"실제 사진 우선 · 부족하면 "+name)
            if profile().get("broadcast") and p.cid in ("02","03"):name="공식 방송 장면 전용"
        if not ai_session.CAN_DRAW:name='실제 사진 검색·검수'
        style=' · '.join(filter(None,benchmark.chosen(t.title,i)))
        self.head.setText(t.title)
        from core import kalcopy_channels as _kc
        if _kc.is_slot(p.template):look="저장한 모양 · "+(_kc.entry(p.template).get("name") or "")
        elif p.template:look="자동으로 고른 모양 · "+TEMPLATES[p.template]
        elif p.key:look="자동으로 고른 모양 · "+cs.profile(p.key)['label']
        else:look="자동으로 고른 모양"
        pic="사진: 실제 사진 우선, 없으면 새로 만듦" if ai_session.CAN_DRAW else "사진: 실제 사진"
        self.detail.setText(f"모양: {look}\n장 수: {p.count}장\n{pic}\n보통 3~6분 걸려요. 누르고 기다리기만 하면 끝까지 알아서 만들어요.")
        self.detail.setToolTip(t.source_link)
        self.preview.setText('미리보기 열기' if p in self.prepared else '첫 장 미리보기')

    def set_profile(self):
        from core.carousel_policy import profile,set_profile
        dlg=QDialog(self);dlg.setWindowTitle("계정 기준 · 캐러셀")
        v=QVBoxLayout(dlg)
        v.addWidget(label("이 작업 공간의 계정 주제만 통과합니다. 비워서 저장하면 해제합니다."))
        topic=QLineEdit(profile().get("topic",""))
        topic.setPlaceholderText("예시 · 자영업자 세금과 정책 지원")
        v.addWidget(topic)
        keep=QCheckBox("현재 선택한 디자인과 이미지 스타일도 유지")
        keep.setChecked(bool(profile().get("design")));v.addWidget(keep)
        broadcast=QCheckBox("방송 장면 사용 · 캐러셀은 방송 사진, 릴스는 방송 영상 구간 · TikHub 잔액 및 yt-dlp 필요")
        broadcast.setChecked(bool(profile().get("broadcast")));v.addWidget(broadcast)
        auto=QCheckBox("소재에 나온 연예인의 공식 채널 자동 찾기 · 본인·소속사·출연 방송사의 공식 인증(✓) 유튜브와 공식 틱톡")
        auto.setChecked(bool(profile().get("auto_official",True)));v.addWidget(auto)
        v.addWidget(label("허락받은 채널 (추가로 쓸 채널이 있을 때만) · 유튜브 채널의 @아이디를 쉼표로 적으세요."))
        channels=QLineEdit(", ".join(profile().get("channels",[])))
        channels.setPlaceholderText("예시 · @소속사채널, @음악방송채널")
        v.addWidget(channels)
        button(v,"저장",dlg.accept)
        if dlg.exec():
            p=self.plan(1) if self.current() and keep.isChecked() else None
            set_profile(topic.text(),(p.template or p.key) if p else "",p.medium if p else "",broadcast.isChecked(),
                        [c.strip() for c in channels.text().replace("，",",").split(",") if c.strip()],auto.isChecked())
            self.prepared={k:r for k,r in self.prepared.items() if k.fmt!=1}
            self.populate()

    def customize(self):
        i=self.active;t=self.current()
        if not t:return
        dlg=QDialog(self);dlg.setWindowTitle(NAMES[i]+" 설정");dlg.setMinimumWidth(350)
        v=QVBoxLayout(dlg)
        media=QComboBox();design=QComboBox()
        for name in MEDIA:media.addItem(name,name)
        for k,name in e.plush.OPTIONS.items():
            if k:media.addItem(name,k)
        if ai_session.PHOTOS:
            media.clear();media.addItem('실제 사진 검색','실사');media.setEnabled(False)
        design.addItem("추천 채널 디자인",'auto')
        if i==1:
            for k,name in TEMPLATES.items():design.addItem(name,k)
        for key,ref in cs.REFS.items():design.addItem(ref['name']+" · "+cs.profile(key)['label'],key)
        _,m,k=self.option(t,i)
        m,k,n=self.settings.get((t.title,i),(m,k or 'auto',engine.COUNTS[i]))
        for title,combo,value in [('이미지 스타일',media,m),('디자인',design,k)]:
            v.addWidget(label(title));combo.setCurrentIndex(max(0,combo.findData(value)));v.addWidget(combo)
        count=QSpinBox();count.setRange(9 if i==1 else 1,20 if i==1 else 3);count.setValue(n)
        if i in (1,3):v.addWidget(label("장수"));v.addWidget(count)
        row=line(v)
        button(row,'추천값 복원',lambda:(self.settings.pop((t.title,i),None),dlg.reject()))
        button(row,'적용',dlg.accept).setStyleSheet(PRIMARY)
        if dlg.exec():self.settings[t.title,i]=(media.currentData(),design.currentData(),count.value() if i in (1,3) else n)
        self.populate()

    def multiple(self):
        dlg=QDialog(self);dlg.setWindowTitle("같은 소재로 여러 형식 만들기")
        v=QVBoxLayout(dlg);v.addWidget(label(self.current().title))
        checks=[]
        for i,name in enumerate(NAMES):
            cb=QCheckBox(name+(" · 작업 중" if i in self.jobs else ""))
            cb.setEnabled(i not in self.jobs);cb.setChecked(i==self.active);v.addWidget(cb);checks.append(cb)
        row=line(v)
        button(row,"전체 선택",lambda:[cb.setChecked(True) for cb in checks if cb.isEnabled()])
        ok=button(row,"선택한 형식 만들기",dlg.accept);ok.setStyleSheet(PRIMARY)
        for cb in checks:cb.toggled.connect(lambda:ok.setEnabled(any(x.isChecked() for x in checks)))
        if dlg.exec():
            for i,cb in enumerate(checks):
                if cb.isChecked():self.start(i,False)


    def start(self,i,preview):
        if i in self.jobs or not self.current():return
        plan=self.plan(i)
        if preview and plan in self.prepared:
            self.show_image(plan);return
        prior=self.prepared.pop(plan,None)
        job=Job(lambda report:produce(plan,preview,prior,report),self)
        job.simple=True;job.plan=plan;job.preview=preview
        job.message="준비 중"
        job.started=time.monotonic()
        job.progress.connect(self.progress)
        job.finished.connect(self.finished)
        self.jobs[i]=job
        self.history.pop(i,None)
        if not self.clock.isActive():self.clock.start()
        self.select();self.update_status()
        self.page.channels.submit_cover(job)

    def tick(self):
        if not self.jobs:
            self.clock.stop();self.busy.hide();return
        self.spin+=1
        self.update_status()

    @staticmethod
    def elapsed(job):
        from ui.step_progress_bar import format_elapsed
        return format_elapsed(time.monotonic()-getattr(job,'started',time.monotonic()))

    @Slot(str)
    def progress(self,text):
        job=self.sender()
        if job and job in self.jobs.values():
            job.message=text
            self.update_status()

    @Slot()
    def finished(self):
        job=self.sender();p=job.plan;i=p.fmt
        self.jobs.pop(i,None)
        if job.error:
            state='확인 필요';result=None
        elif job.preview:
            self.prepared[p]=job.result
            state='미리보기 완료';result=p
        else:
            state='완료';result=job.result
        state+=' · 걸린 시간 '+self.elapsed(job)
        self.history[i]=(state,p.text.splitlines()[0],result,job.error)
        self.select();self.update_status()
        win=self.window()
        if hasattr(win,'statusBar'):
            win.statusBar().showMessage(f"작업 {getattr(self.page,'job_number','')} · {NAMES[i]} {state}   {p.text.splitlines()[0]}",30000)
            QApplication.alert(win,3000)
            if not self.isVisible() or self.active!=i:
                if not hasattr(win,'format_notice'):
                    win.format_notice=QPushButton()
                    win.statusBar().addPermanentWidget(win.format_notice)
                    win.format_notice.setStyleSheet(PRIMARY)
                notice=win.format_notice
                if getattr(notice,'target',None):
                    notice.clicked.disconnect()
                notice.target=(self.page,i)
                notice.setText(f"작업 {self.page.job_number} · {NAMES[i]} {state}  ›")
                def go():
                    notice.hide()
                    if win.content_page.indexOf(self.page)>=0:
                        win.navigate_to('content')
                        win.content_page.setCurrentWidget(self.page)
                        self.page.advanced(False)
                        self.switch(i)
                notice.clicked.connect(go)
                notice.show()
        job.deleteLater()
        if i==1 and not job.preview and not job.error:
            self.goto(3)
        if job.preview and not job.error and i==self.active and self.isVisible() and self.current() and p==self.plan(i):
            self.show_image(p)

    def update_status(self):
        i=self.active
        for k,b in enumerate(self.tabs):
            b.setChecked(i==k)
            msg=PURPOSE[k]
            if k in self.jobs:
                msg=self.jobs[k].message
                if len(msg)>13:msg=msg[:12]+'…'
                msg+=' · '+self.elapsed(self.jobs[k])
            elif k in self.history:
                msg=self.history[k][0].split(' · ')[0]
                if msg!='확인 필요':msg='[완료] 미리보기' if msg=='미리보기 완료' else '[완료] 결과 보기'
            b.setText(f"{NAMES[k]}  {self.counts[k]}개\n{msg}")
        self.open.hide()
        self.busy.setVisible(bool(self.jobs))
        if i in self.jobs:
            job=self.jobs[i]
            mark="⏳ 대기 중" if job.message.startswith("대기") else "⏳ 진행 중"+"."*(self.spin%3+1)
            self.state.setText(f"{mark}   ⏱ {self.elapsed(job)}   ·   {job.message}   ·   {job.plan.text.splitlines()[0][:50]}")
        elif i in self.history:
            state,title,result,error=self.history[i]
            self.state.setText(f"{state}   ·   {title[:60]}"+('   '+error[:60] if error else ''))
            self.open.setText("상세 이유" if error else "미리보기 열기" if isinstance(result,Plan) else "전체 카드 보기" if i==1 else "결과 폴더")
            self.open.show()
        elif self.jobs:
            self.state.setText("⏳ 다른 형식에서 제작 중   ·   "+"   /   ".join(NAMES[k]+' '+job.message[:18]+' ⏱ '+self.elapsed(job) for k,job in self.jobs.items()))
        else:self.state.setText("[캐러셀 만들기 시작]을 누르세요.")
        if self.jobs or self.history:
            done=sum(not v[0].startswith('확인 필요') for v in self.history.values())
            bits=[]
            queued=sum(job.message.startswith("대기") for job in self.jobs.values())
            if len(self.jobs)>queued:bits.append(f"작업 중 {len(self.jobs)-queued}")
            if queued:bits.append(f"대기 {queued}")
            if done:bits.append(f"완료 {done}")
            if len(self.history)>done:bits.append("확인 필요")
            self.page.job_title=' · '.join(NAMES[n] for n in self.jobs) or "제작"
            self.page.job_state.emit(" · ".join(bits))

    def result(self):
        if self.active not in self.history:return
        _,_,result,error=self.history[self.active]
        if error:QMessageBox.warning(self,"작업 확인",error)
        elif isinstance(result,Plan):
            if result in self.prepared:self.show_image(result)
            else:QMessageBox.information(self,"설정 변경","새 설정으로 미리보기를 다시 준비하세요.")
        elif self.active==1:
            from ui.result_gallery import Gallery
            Gallery(self,result,[dict(name="캐러셀",status="완료")]).exec()
        else:QDesktopServices.openUrl(QUrl.fromLocalFile(str(result)))

    def show_image(self,p):
        path=self.prepared[p][0]/'첫장.jpg'
        img=QPixmap(str(path))
        if img.isNull():
            self.prepared.pop(p,None)
            self.history.pop(p.fmt,None)
            self.select();self.update_status()
            QMessageBox.warning(self,"표지 확인","미리보기 파일이 없습니다. 다시 준비해 주세요.")
            return
        dlg=QDialog(self);dlg.setWindowTitle(NAMES[p.fmt]+" · 첫 장 미리보기")
        lay=QVBoxLayout(dlg)
        pic=QLabel()
        pic.setPixmap(img.scaled(430,min(580,self.screen().availableGeometry().height()-180),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        lay.addWidget(pic)
        row=line(lay);button(row,"닫기",dlg.reject)
        if self.current() and p==self.plan(p.fmt):
            button(row,NAMES[p.fmt]+" 만들기",dlg.accept).setStyleSheet(PRIMARY)
        if dlg.exec() and self.current() and p==self.plan(p.fmt):self.start(p.fmt,False)


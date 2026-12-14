from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox,QFrame
from PySide6.QtWidgets import (QWidget,QHBoxLayout,QComboBox,QPushButton,QLabel,QDialog,QVBoxLayout)
from PySide6.QtGui import QImage,QPixmap
from PIL import Image,ImageDraw
from core import channel_style as cs

def preview(parent,k,fmt,topic,comfort=False,apply=None):
    p=cs.profile(k)
    dlg=QDialog(parent);dlg.setWindowTitle("채널 스타일 미리보기")
    row=QHBoxLayout(dlg)
    img=Image.new("RGB",(1080,cs.LIB['formats'][fmt]['height']),'#ccdbe7')
    d=ImageDraw.Draw(img);d.ellipse((600,145,875,420),fill='#fff1cf')
    d.ellipse((-450,530,1240,2270),fill='#748da0')
    d.ellipse((280,790,2000,2600),fill='#456477')
    if comfort:
        from core.comfort_reels import ReelProject,SUB_Y,_create_top_banner_png,_create_subtitle_png
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            proj=ReelProject('preview',tmp,title_line1='제목 첫 줄',title_line2='제목 둘째 줄',channel_key=k)
            for f,y in [(_create_top_banner_png(proj,Path(tmp)/'title.png'),0),(_create_subtitle_png('자막 미리보기','자막',Path(tmp)/'sub.png',k),SUB_Y)]:
                with Image.open(f) as overlay:img.paste(overlay,(0,y),overlay)
    else:
        img=cs.compose(img,(topic.strip().splitlines() or ['스타일 미리보기'])[0][:24],k,fmt)
    img.thumbnail((310,470))
    pic=QLabel();pic.setPixmap(QPixmap.fromImage(QImage(img.tobytes(),img.width,img.height,img.width*3,QImage.Format.Format_RGB888).copy()))
    row.addWidget(pic);info=QVBoxLayout();row.addLayout(info);info.addStretch()
    for text in [p['group']+'   /   '+p['name'],'계정 관찰 메모',p['note'],'추천 전개',p['flow'],'앱 제안 디자인',p['label']+' · '+('상단 제목 · 하단 자막' if comfort else p['layout'])+' · '+Path(cs.fontpath(p)).name,'예시 배경입니다. 제작 시 선택한 화풍과 실제 자료가 적용됩니다. 채널 디자인은 카드 템플릿보다 우선합니다. 완성 시 선택한 AI로 화면을 대조합니다.']:
        label=QLabel(text);label.setFixedWidth(345);label.setWordWrap(True);info.addWidget(label)
    info.addStretch()
    if apply:
        select=QPushButton('이 채널 스타일 적용')
        select.clicked.connect(lambda:(apply(k),dlg.accept()))
        info.addWidget(select)
    ok=QPushButton('닫기');ok.clicked.connect(dlg.accept);info.addWidget(ok)
    dlg.exec()

def card_sample(cover,key,width=225):
    from copy import copy
    from io import BytesIO
    from core.carousel_maker import render_single_slide,_resolve_render_options
    cfg=copy(cover)
    cfg.channel_key=key
    img,_=render_single_slide(cfg,0,1,*_resolve_render_options(cfg))
    data=BytesIO()
    img.save(data,format="PNG" if cfg.output_format.upper()=="PNG" else "JPEG",quality=94)
    raw=QImage.fromData(data.getvalue())
    if raw.isNull():raise ValueError("표지 표시 실패")
    return QPixmap.fromImage(raw).scaledToWidth(width,Qt.TransformationMode.SmoothTransformation)

def compare(picker,title,prepared,keys):
    dlg=QDialog(picker.window())
    dlg.setWindowTitle("소재별 스타일 추천")
    outer=QVBoxLayout(dlg);outer.setContentsMargins(20,18,20,16);outer.setSpacing(12)
    heading=QLabel("실제 표지 비교 · 디자인을 선택하세요")
    heading.setStyleSheet("font-size:18px;font-weight:700;color:#1c2148")
    outer.addWidget(heading)
    t=QLabel(title);t.setTextFormat(Qt.TextFormat.PlainText);t.setWordWrap(True);t.setMaximumWidth(740);outer.addWidget(t)
    columns=QHBoxLayout();outer.addLayout(columns)
    for i,key in enumerate(keys):
        profile=cs.profile(key)
        card=QFrame();card.setObjectName("StyleCard");card.setFixedWidth(255)
        card.setStyleSheet("QFrame#StyleCard{background:white;border:1px solid #d6def2;border-radius:12px;} QLabel{background:white;border:0;color:#334364;}")
        col=QVBoxLayout(card);col.setSpacing(7);col.setContentsMargins(12,12,12,12)
        name=QLabel(f"{i+1}   {profile['label']} · {profile['layout']}")
        name.setStyleSheet("color:#483bb8;font-weight:bold;font-size:14px;background:white")
        col.addWidget(name)
        photo=QLabel();photo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        photo.setPixmap(card_sample(prepared[1],key))
        col.addWidget(photo)
        for line in [profile['group']+"  /  "+profile['name'],profile['flow']]:
            label=QLabel(line);label.setWordWrap(True);label.setToolTip(profile['note']);col.addWidget(label)
        col.addStretch()
        apply=QPushButton('이 스타일 적용');apply.setObjectName("ApplyChannel")
        apply.setStyleSheet("QPushButton{background:#5044d9;color:white;border-radius:7px;padding:9px;font-weight:bold} QPushButton:hover{background:#382cb0}")
        apply.clicked.connect(lambda checked=False,k=key:choose_style(k))
        col.addWidget(apply);columns.addWidget(card)
    def choose_style(k):
        picker.last_title=title
        picker.restore(k)
        picker.refresh()
        picker.selected_cover=(picker.cover_id,k,prepared)
        picker.applied.emit(k,title)
        picker.cover_state.emit(title,"표지 선택 완료","디자인 다시 보기")
        dlg.accept()
    foot=QHBoxLayout();outer.addLayout(foot)
    foot.addWidget(QLabel("같은 소재·설정으로 ‘이 소재로 바로 만들기’를 누르면 이 표지와 대본을 사용합니다."),1)
    close=QPushButton("닫기");close.clicked.connect(dlg.reject);foot.addWidget(close)
    dlg.exec()
    dlg.deleteLater()

from PySide6.QtCore import Signal
class ChannelPicker(QWidget):
    applied=Signal(str,str)
    cover_state=Signal(str,str,str)
    def __init__(self,topic,fmt=1):
        super().__init__()
        self.topic=topic;self.fmt=fmt
        row=QHBoxLayout(self);row.setContentsMargins(0,0,0,0)
        row.addWidget(QLabel('채널 스타일'))
        self.group=QComboBox();self.group.addItems(['기본 유지','소재별 자동 추천']+cs.GROUPS)
        self.account=QComboBox();self.account.setMinimumWidth(165)
        row.addWidget(self.group);row.addWidget(self.account)
        self.hint=QLabel();self.hint.setMinimumWidth(0)
        row.addWidget(self.hint,1)
        self.preview_button=btn=QPushButton('스타일 미리보기');btn.clicked.connect(self.show_preview);row.addWidget(btn)
        self.group.currentIndexChanged.connect(self.populate)
        self.account.currentIndexChanged.connect(self.refresh)
        self.populate()
    def populate(self):
        self.account.clear()
        g=self.group.currentIndex()-2
        if g>=0:
            for i,r in enumerate(cs.LIB['references'][g]):self.account.addItem(r['name'],f'{g}.{i}')
        self.account.setVisible(g>=0)
        self.refresh()
    def key(self):
        return 'auto' if self.group.currentIndex()==1 else self.account.currentData() or ''
    def restore(self,k):
        if k in cs.REFS:
            g,i=map(int,k.split('.'));self.group.setCurrentIndex(g+2);self.account.setCurrentIndex(i)
        else:self.group.setCurrentIndex(int(k=='auto'))
    def resolved(self,topic=None):
        return cs.choose(self.key(),(self.topic().strip().splitlines() or [''])[0] if topic is None else topic,self.fmt)
    def refresh(self,*args):
        k=self.resolved()
        self.preview_button.setEnabled(bool(k))
        msg='기존 설정 사용 · 10개 분야 100개 계정 선택 가능'
        if k:
            p=cs.profile(k)
            msg=('추천 · '+p['name']+'  /  ' if self.key()=='auto' else '')+p['label']+' · '+p['flow']
            if self.key()=='auto' and not self.topic().strip():msg='소재가 정해지면 자동 선택 · 미리보기는 형식별 예시'
        self.hint.setText(msg);self.hint.setToolTip(msg)
    def match_cover(self,signature,key):
        selected=getattr(self,"selected_cover",None)
        if selected and selected[:2]==(signature,key):
            return selected[2]

    def reopen_cover(self):
        if getattr(self,"cover_job",None) is not None:
            self.waiting.show()
            self.waiting.raise_()
        elif getattr(self,"cover_error",""):
            QMessageBox.warning(self,"표지 준비 실패",self.cover_error)
        elif getattr(self,"prepared",None):
            try:compare(self,self.cover_title,self.prepared,cs.recommend(self.cover_title))
            except Exception as exc:QMessageBox.warning(self,"표지 확인",str(exc))

    def for_topic(self,payload):
        try:
            if getattr(self,"cover_job",None) is not None:
                self.waiting.show()
                self.waiting.raise_()
                return
            job=self.cover_request(payload)
            signature=job.signature()
            title=payload["title"].strip()
            if signature==getattr(self,"cover_id",None):
                job.deleteLater()
                self.cover_error=""
                self.cover_state.emit(title,"표지 준비 완료","디자인 3개 보기")
                return compare(self,title,self.prepared,cs.recommend(title))
            self.pending_id=signature
            self.pending_title=title
            self.cover_error=""
            dlg=self.waiting=QDialog(self.window())
            dlg.setWindowTitle("스타일 추천 · 표지 준비")
            dlg.setMinimumWidth(440)
            layout=QVBoxLayout(dlg)
            label=QLabel(title)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
            self.progress=QLabel("대본을 준비하고 있습니다.")
            layout.addWidget(self.progress)
            layout.addWidget(QLabel("선택한 AI와 선택한 이미지 설정을 사용합니다. 창을 닫아도 준비는 계속됩니다."))
            hide=QPushButton("다른 작업 보기")
            hide.clicked.connect(dlg.hide)
            layout.addWidget(hide)
            self.cover_job=job
            job.step_changed.connect(self.cover_progress)
            job.failed.connect(self.cover_failed)
            job.finished.connect(self.cover_finished)
            job.finished.connect(job.deleteLater)
            self.cover_state.emit(title,"표지 준비 중","진행 보기")
            dlg.show()
            if hasattr(self,"submit_cover"):self.submit_cover(job)
            else:job.start()
        except Exception as exc:QMessageBox.warning(self,"스타일 추천",str(exc))

    def cover_progress(self,step,percent,text):
        state="표지 대본 작성 중" if step==1 else text
        self.progress.setText(state)
        self.cover_state.emit(self.pending_title,state,"진행 보기")

    def cover_failed(self,step,message):
        self.cover_error=message

    def cover_finished(self):
        job=self.cover_job
        self.cover_job=None
        visible=self.waiting.isVisible()
        self.waiting.close()
        self.waiting.deleteLater()
        prepared=getattr(job,"output_cover",None)
        if not prepared:
            self.cover_error=self.cover_error or "소재와 이미지 설정을 확인하세요."
            self.cover_state.emit(self.pending_title,"표지 준비 실패","이유 보기")
            QMessageBox.warning(self,"표지를 준비하지 못했습니다",self.cover_error)
            return
        self.prepared=prepared
        self.cover_id=self.pending_id
        self.cover_title=self.pending_title
        self.cover_state.emit(self.cover_title,"표지 준비 완료","디자인 3개 보기")
        if visible:
            try:compare(self,self.cover_title,prepared,cs.recommend(self.cover_title))
            except Exception as exc:QMessageBox.warning(self,"스타일 추천",str(exc))
        else:
            self.hint.setText("표지 준비 완료 · 아래에서 디자인 3개 보기")

    def show_preview(self):
        selected=getattr(self,"selected_cover",None)
        if selected and self.cover_id==selected[0] and self.key()==selected[1] and getattr(self,"last_title",""):
            try:return compare(self,self.last_title,selected[2],cs.recommend(self.last_title))
            except Exception as exc:
                QMessageBox.warning(self,"표지 미리보기",str(exc))
                return
        try:preview(self,self.resolved(),self.fmt,getattr(self,"last_title","") or self.topic(),self.fmt==0)
        except Exception as exc:QMessageBox.warning(self,"스타일 미리보기",str(exc))


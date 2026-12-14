"""Local-only contact sheet and per-format review."""
from pathlib import Path
import json
from PySide6.QtWidgets import QDialog,QLabel,QHBoxLayout,QVBoxLayout,QPushButton,QComboBox
from PySide6.QtCore import Qt,QUrl
from PySide6.QtGui import QPixmap,QDesktopServices

class Gallery(QDialog):
    def __init__(self,parent,root,items):
        super().__init__(parent)
        self.root=Path(root)
        self.items=items
        self.setWindowTitle("제작 결과")
        box=QVBoxLayout(self)
        self.tabs=QComboBox()
        for it in items:self.tabs.addItem(it["name"]+"  ·  "+it["status"])
        box.addWidget(self.tabs)
        self.pic=QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pic.setStyleSheet("background:#101726;color:white;padding:6px;border-radius:8px")
        self.pic.setTextFormat(Qt.TextFormat.PlainText)
        self.pic.setWordWrap(True)
        from PySide6.QtWidgets import QSizePolicy
        self.pic.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored)
        box.addWidget(self.pic,1)
        self.credit=QLabel()
        self.credit.setTextFormat(Qt.TextFormat.PlainText)
        self.credit.setWordWrap(True)
        self.credit.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.credit.setStyleSheet("color:#244566;padding:4px 8px;")
        box.addWidget(self.credit)
        row=QHBoxLayout();box.addLayout(row)
        def link(label,fn):
            b=QPushButton(label);b.setAutoDefault(False);b.clicked.connect(lambda:fn());row.addWidget(b);return b
        self.prev=link("‹ 이전",lambda:self.show_at(self.idx-1))
        self.number=QLabel();row.addWidget(self.number)
        self.next=link("다음 ›",lambda:self.show_at(self.idx+1))
        self.sheet=link("전체 보기",lambda:self.show_at(0))
        row.addStretch(1)
        self.article=link("출처 확인",lambda:QDesktopServices.openUrl(self.source_url))
        self.file=link("원본 열기",lambda:self.open_path(self.files[self.idx]))
        link("폴더 열기",lambda:self.open_path(self.folder))
        link("닫기",self.accept)
        self.tabs.currentIndexChanged.connect(self.choose)
        self.choose(0)
        size=self.screen().availableGeometry()
        self.resize(min(1120,int(size.width()*.9)),min(890,int(size.height()*.86)))
    def open_path(self,path):
        if path.exists():QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.resolve())))
    def choose(self,n):
        item=self.items[n]
        self.folder=self.root/item.get("folder","")
        self.files=[]
        try:self.rows=json.loads((self.folder/"project.json").read_text("utf8")).get("rows",[])
        except (ValueError,OSError,AttributeError):self.rows=[]
        self.problem=item.get("error") or item['status']
        if item["status"]=="완료":
            for name in ('전체_미리보기_시트.jpg','reels.mp4'):
                if (self.folder/name).is_file():self.files.append(self.folder/name)
            self.files.extend(sorted(self.folder.glob('[0-9][0-9].jpg')))
            if not self.files:self.problem='결과 파일을 찾을 수 없습니다.'
        self.show_at(0)
    def show_at(self,n):
        self.idx=n
        self.credit.clear();self.credit.hide();self.article.hide()
        self.source_url=QUrl()
        self.prev.setEnabled(n>0);self.next.setEnabled(n+1<len(self.files))
        self.sheet.setVisible(bool(self.files and self.files[0].name.startswith("전체_")))
        self.file.setEnabled(bool(self.files))
        self.number.setText('');self.bitmap=QPixmap()
        if not self.files:self.pic.setText(self.problem);return
        path=self.files[n]
        if path.stem.isdigit() and 1<=int(path.stem)<=len(self.rows):
            record=self.rows[int(path.stem)-1].get('photo_record') or {}
            if record:
                self.source_url=QUrl(record.get("article",""))
                if self.source_url.scheme() in ('http','https') and self.source_url.host():
                    msg=self.source_url.host()+"  ·  "+record.get('evidence','')
                    self.credit.setText(msg[:126]+("…" if len(msg)>126 else ""))
                    self.credit.setToolTip(msg);self.credit.show();self.article.show()
        self.file.setText("영상 재생" if path.suffix==".mp4" else "원본 열기")
        if path.suffix==".mp4":
            self.number.setText("릴스 MP4")
            path=self.files[1] if len(self.files)>1 else None
        else:self.number.setText(path.stem.replace('_',' ') if not path.stem.isdigit() else f"{int(path.stem)} / {sum(p.stem.isdigit() for p in self.files)}")
        if path:self.bitmap=QPixmap(str(path))
        if self.bitmap.isNull():self.pic.setText("원본 파일을 열어 확인하세요.")
        self.fit()
    def fit(self):
        if hasattr(self,'bitmap') and not self.bitmap.isNull():
            self.pic.setPixmap(self.bitmap.scaled(max(1,self.pic.width()-16),max(1,self.pic.height()-16),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
    def resizeEvent(self,event):
        super().resizeEvent(event);self.fit()


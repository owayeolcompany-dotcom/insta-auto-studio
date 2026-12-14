from core import studio_ai as ai_session
from pathlib import Path
import json
from PySide6.QtCore import Qt,QThread,Signal,QUrl
from PySide6.QtGui import QPixmap,QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QLabel,QPushButton,QTableWidget,
 QTableWidgetItem,QHeaderView,QFileDialog,QPlainTextEdit,QLineEdit,QSpinBox,QMessageBox,QScrollArea,QTabWidget,QAbstractItemView)
from core import format_engine as eng

class Job(QThread):
    progress=Signal(str)
    def __init__(self,fn,parent):
        super().__init__(parent)
        self.fn=fn
        self.error=''
        self.result=None
    def run(self):
        try:self.result=self.fn(self.progress.emit)
        except Exception as exc:self.error=str(exc) or type(exc).__name__

class FormatTab(QWidget):
    def __init__(self):
        super().__init__()
        self.job=None;self.work=None;self.output=None;self.proofs={};self.current=0
        outer=QVBoxLayout(self)
        self.modes=QTabWidget()
        outer.addWidget(self.modes)
        def page(name):
            scroll=QScrollArea()
            scroll.setWidgetResizable(True)
            self.modes.addTab(scroll,name)
            body=QWidget()
            scroll.setWidget(body)
            lay=QVBoxLayout(body)
            lay.setContentsMargins(16,14,16,14)
            lay.setSpacing(12)
            return body,lay
        self.auto_page,v=page('4종 자동 제작')
        def bar():
            b=QHBoxLayout();v.addLayout(b);return b
        def button(layout,name,cb):
            b=QPushButton(name);b.clicked.connect(lambda _:cb());layout.addWidget(b);return b
        top=bar()
        title=QLabel('한 소재로 4종 자동 제작');title.setStyleSheet('font-size:22px;font-weight:bold;');top.addWidget(title)
        from ui.four_pack import button as pack_button
        top.addStretch()
        top.addWidget(QLabel('출연'))
        self.cast=QComboBox()
        if ai_session.PHOTOS:self.cast.addItem("실제 사진","")
        else:eng.plush.add_options(self.cast)
        top.addWidget(self.cast)
        if not ai_session.PHOTOS:button(top,'캐릭터 보기',self.cast_preview)
        self.pack_settings=pack_button(self,self.pack_context)
        self.pack_settings.setText('직접 입력 · 상세 설정')
        self.pack_settings.setStyleSheet('')
        top.addWidget(self.pack_settings)
        self.source=QPlainTextEdit()
        self.suggestions=TopicPicker(self.source)
        self.suggestions.quick.clicked.connect(self.start_recommendation)
        v.addWidget(QLabel("목록에서 소재를 고르고 ‘4종 만들기’를 누르세요. 대본 작성부터 이미지 제작과 검수까지 자동으로 진행됩니다."))
        v.addWidget(self.suggestions,1)
        outputs=bar()
        for name,desc in [('릴스','무음 16초'),('캐러셀','12장'),('단일 게시물','1장'),('스토리','3장')]:
            tile=QLabel(f"<b>{name}</b>　{desc}")
            tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tile.setStyleSheet("background:#eef1ff;color:#34377a;padding:10px;border-radius:7px")
            outputs.addWidget(tile,1)
        action=bar()
        action.addWidget(QLabel("선택한 AI로 대본을 작성하고 검수합니다. 완성본은 PC에만 저장됩니다."),1)
        self.suggestions.quick.setMinimumSize(180,42)
        action.addWidget(self.suggestions.quick)
        self.pack_line=bar()
        self.pack_info=QLabel()
        self.pack_info.hide()
        self.pack_info.setWordWrap(True)
        self.pack_info.setTextFormat(Qt.TextFormat.PlainText)
        self.pack_info.setStyleSheet("background:#edf1ff;color:#344195;padding:9px;border-radius:6px")
        self.pack_line.addWidget(self.pack_info,1)
        self.pack_open=button(self.pack_line,"4종 결과 폴더",self.open_pack)
        self.pack_open.hide()
        self.body,v=page("한 형식 직접 편집")
        v.setSpacing(8)
        top=bar()
        edit_title=QLabel("한 형식만 편집")
        edit_title.setStyleSheet("font-size:17px;font-weight:bold;color:#192950")
        top.addWidget(edit_title)
        top.addWidget(self.suggestions.use)
        top.addStretch()
        button(top,'작업 불러오기',self.load);button(top,'작업 저장',self.save)
        button(top,'새 작업',self.new)
        select=bar()
        self.fmt=QComboBox();self.fmt.addItems([f['name'] for f in eng.FORMATS])
        self.group=QComboBox();self.group.addItems(eng.LIB['groups'])
        self.ref=QComboBox();self.ref.setMinimumWidth(190)
        for title,w in [('형식',self.fmt),('참고 분야',self.group),('계정',self.ref)]:
            select.addWidget(QLabel(title));select.addWidget(w,1)
        button(select,"스타일 추천",self.recommend_channel)
        button(select,"스타일 미리보기",self.preview_channel)
        self.note=QLabel();self.note.setWordWrap(True);self.note.setStyleSheet('background:#e6f1ff;color:#163963;padding:10px;border-radius:7px')
        v.addWidget(self.note)
        self.source.setPlaceholderText('사용자가 선택한 소재와 확인된 분석 자료를 입력하세요. 기존 대본은 아래 표에 직접 붙여넣어도 됩니다.')
        self.source.setFixedHeight(80);v.addWidget(self.source)
        self.suggestions.use.setText("자동 제작 탭의 선택 소재 가져오기")
        self.suggestions.use.setToolTip("기존 입력 아래에 선택한 소재를 추가합니다.")
        draft=bar();self.count=QSpinBox();draft.addWidget(QLabel('장면 수'));draft.addWidget(self.count)
        button(draft,'AI 초안 작성',self.draft);button(draft,'사진 일괄 배치',self.batch)
        button(draft,'↑',lambda:self.move(-1));button(draft,'↓',lambda:self.move(1))
        button(draft,'4종 출연 설정을 전 장면에 적용',self.apply_cast)
        draft.addStretch();self.size=QLabel();draft.addWidget(self.size)
        self.table=QTableWidget(0,7);self.table.setMinimumHeight(215);self.table.verticalHeader().setDefaultSectionSize(50)
        self.table.setHorizontalHeaderLabels(['구성','확정 대본','인물 | 소속','사진·릴스 영상 경로','초','음성 경로','장면별 출연'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        for j,w in [(0,125),(2,120),(3,105),(4,46),(5,98)]:self.table.setColumnWidth(j,w)
        self.table.horizontalHeader().moveSection(6,2)
        self.table.setColumnWidth(6,152)
        v.addWidget(self.table,1)
        ops=bar();button(ops,'사진·릴스 영상 선택',self.pick);button(ops,'장면 이미지 준비',self.picture)
        button(ops,'빈칸 일괄 제작',self.fill);button(ops,'AI 대조',self.verify);self.audio=button(ops,'음성 파일',lambda:self.pick(True))
        button(ops,'선택 장면 미리보기',self.preview)
        self.caption=QLineEdit();self.caption.setPlaceholderText('인스타그램 게시 설명 · 이미지 안에 자동으로 넣지 않습니다.');v.addWidget(self.caption)
        self.check=QLabel();self.check.setWordWrap(True);v.addWidget(self.check)
        out=bar();self.make=button(out,'출력',self.export);button(out,'전체 대조 후 완성본 저장',self.finish);button(out,'결과 폴더',self.open)
        self.status=QLabel('소재를 입력하거나 가져온 뒤 AI 초안 작성을 누르세요.')
        self.status.setWordWrap(True);v.addWidget(self.status)
        self.group.currentIndexChanged.connect(self.references);self.ref.currentIndexChanged.connect(self.describe)
        self.fmt.currentIndexChanged.connect(self.change);self.count.valueChanged.connect(self.resize_rows)
        self.change(0)
    def cast_preview(self):
        box=QMessageBox(self)
        if self.cast.currentData()=='cast:D':
            box.setWindowTitle('직장인 패션 인형')
            box.setIconPixmap(QPixmap(str(eng.plush.ROOT/'doll.png')).scaledToHeight(460,Qt.TransformationMode.SmoothTransformation))
            box.setText('4종 제작에 사용할 캐릭터 기준 사진입니다.');box.exec();return
        box.setWindowTitle('수달과 친구들')
        box.setIconPixmap(QPixmap(str(eng.plush.ROOT/'trio.png')).scaledToWidth(440,Qt.TransformationMode.SmoothTransformation))
        box.setText('주인공  ·  수달\n친구  ·  햄스터와 곰\n\n상단에서 4종 출연을 선택하거나\n아래 장면별로 출연을 바꿀 수 있어요.')
        box.exec()

    def start_recommendation(self):
        from ui.four_pack import source
        dlg=self.window().four
        if dlg.job:
            dlg.show();dlg.raise_();dlg.activateWindow()
            return
        index=self.suggestions.choice.currentData()
        if index is None or not 0<=index<len(self.suggestions.items):
            self.pack_info.setText("추천 소재를 먼저 선택하세요.")
            return
        item=self.suggestions.items[index]
        # Only the visible recommendation is submitted. Keep the editor untouched.
        dlg.start_direct(source(item),"auto",self.cast.currentData())

    def pack_progress(self,title,msg,running,root):
        self.suggestions.running=running
        self.suggestions.quick.setText("4종 진행 보기" if running else "4종 만들기")
        self.suggestions.quick.setEnabled(running or self.suggestions.choice.currentData() is not None)
        self.pack_info.show()
        self.pack_open.setVisible(bool(root))
        self.pack_open.setText("4종 결과 보기" if not running and root and getattr(self.window().four,"result_root",None)==root else "4종 결과 폴더")
        self.pack_settings.setEnabled(not running)
        self.cast.setEnabled(not running)
        self.modes.setTabText(0,"4종 자동 제작 · 진행 중" if running else "4종 자동 제작")
        self.pack_info.setText(f"{title[:48]}  ·  {msg}")
        self.pack_info.setToolTip(msg)

    def open_pack(self):
        root=self.window().four.root
        if root and not self.window().four.job and getattr(self.window().four,"result_root",None)==root:return self.window().four.show_results()
        if root:QDesktopServices.openUrl(QUrl.fromLocalFile(str(root)))

    def pack_context(self):
        if self.modes.currentIndex()==0:
            from ui.four_pack import source
            i=self.suggestions.choice.currentData()
            return source(self.suggestions.items[i]) if i is not None else "", "auto",self.cast.currentData()
        text=self.source.toPlainText().strip()
        if not text:text="\n".join(r["text"] for r in self.rows() if r["text"].strip())
        if not text and self.suggestions.choice.currentData() is not None:
            from ui.four_pack import source
            text=source(self.suggestions.items[self.suggestions.choice.currentData()])
        return text,eng.cs.ref_id(self.ref.currentData()) or "auto",self.cast.currentData()

    def connect_topics(self,panel):self.suggestions.bind(panel)
    def busy(self):return self.job is not None
    def run(self,task,done):
        if self.busy():return
        self.body.setEnabled(False);self.status.setText('작업 중…')
        j=Job(task,self);self.job=j;j.progress.connect(self.status.setText)
        def finish():
            self.body.setEnabled(True);self.job=None
            try:
                if j.error:self.status.setText('확인 필요 · '+j.error)
                else:done(j.result)
            except Exception as exc:self.status.setText(str(exc))
            j.deleteLater()
        j.finished.connect(finish);j.start()
    def folder(self):
        if not self.work:self.work=eng.folder()
        return self.work
    def open(self):
        if self.output or self.work:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output or self.work)))
        else:self.status.setText('저장하거나 출력한 작업이 없습니다.')
    def recommend_channel(self):
        key=eng.cs.choose("auto",self.source.toPlainText(),self.current)
        g,i=map(int,key.split('.'))
        self.group.setCurrentIndex(g);self.ref.setCurrentIndex(i+1)

    def preview_channel(self):
        from ui.channel_picker import preview
        key=eng.cs.ref_id(self.ref.currentData())
        if key:preview(self,key,self.current,self.source.toPlainText())
        else:preview(self,eng.cs.choose("auto",self.source.toPlainText(),self.current),self.current,self.source.toPlainText(),apply=lambda _:self.recommend_channel())

    def references(self,*_):
        self.ref.clear();self.ref.addItem('기본 구성',{})
        for n,r in enumerate(eng.LIB['references'][self.group.currentIndex()]):
            self.ref.addItem(f"{n+1:02}  {r['name']}",r)
        self.describe()
    def describe(self,*_):
        f=eng.FORMATS[self.current];r=self.ref.currentData() or {}
        note=f['goal']+'  ·  '+f['metric']
        if r:
            note+=f"   /   @{r['u']}  ·  팔로워 {r['f']:,}"
            if r.get("v"):
                label="재생" if self.group.currentIndex()==0 else "좋아요"
                note+=f"  ·  {label} 중앙값 {r['v']:,} ({r['n']}건)"
            note+="  /  "+r["note"]
        elif self.current in (0,1):
            note+="   /   동일 계정 21곳 중 좋아요 중앙값 우세 · 릴스 11곳, 캐러셀 10곳"
        self.note.setToolTip("2026.12.13 조사 표본 · 계정 선택 시 운영 방식을 초안 및 장면 요청에 반영합니다.")
        self.note.setText(note)
    def confirm(self):
        return QMessageBox.question(self,'작업 변경','현재 입력을 바꿉니다. 저장하지 않은 내용이 있으면 취소 후 먼저 저장하세요.')==QMessageBox.StandardButton.Yes
    def new(self):
        if not self.confirm():return
        self.work=self.output=None;self.source.clear();self.caption.clear();self.table.setRowCount(0);self.proofs.clear();self.change(self.current)
    def change(self,i):
        if i!=self.current and self.table.rowCount() and any(x['text'] or x['image'] for x in self.rows()):
            if not self.confirm():
                self.fmt.blockSignals(True);self.fmt.setCurrentIndex(self.current);self.fmt.blockSignals(False);return
        self.current=i;self.group.setCurrentIndex(i);self.references()
        self.table.setRowCount(0);self.proofs.clear();self.output=None
        self.count.blockSignals(True);self.count.setRange(*[(2,20),(9,20),(1,1),(1,20)][i]);self.count.setValue([4,12,1,3][i]);self.count.blockSignals(False)
        for col in [4,5]:self.table.setColumnHidden(col,i!=0)
        self.audio.setVisible(i==0)
        f=eng.FORMATS[i];self.size.setText('1080 × '+str(f['height']));self.make.setText(['릴스 MP4 만들기','캐러셀 JPG 만들기','단일 JPG 만들기','스토리 컷 만들기'][i])
        self.check.setText('출력 전 확인  ·  '+'  /  '.join(f['check']))
        self.resize_rows(self.count.value())
    def apply_cast(self):
        key=self.cast.currentData()
        for j in range(self.table.rowCount()):
            combo=self.table.cellWidget(j,6)
            combo.setCurrentIndex(combo.findData(key))
        self.status.setText('모든 장면 · '+eng.plush.OPTIONS[key]+' 적용. 출연 변경 후 이미지를 다시 만들거나 대조하세요.')

    def resize_rows(self,n):
        old=self.table.rowCount()
        if old>n and any(x['text'] or x['image'] or x['audio'] for x in self.rows()[n:]) and not self.confirm():
            self.count.blockSignals(True);self.count.setValue(old);self.count.blockSignals(False);return
        self.table.setRowCount(n)
        for j,role in enumerate(eng.outline(self.current,n)):
            item=QTableWidgetItem(role);item.setToolTip(role);item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.table.setItem(j,0,item)
            if j>=old:
                combo=QComboBox()
                if ai_session.PHOTOS:combo.addItem("실제 사진","")
                else:eng.plush.add_options(combo)
                self.table.setCellWidget(j,6,combo)
                for k,val in enumerate(['','','',str([2,3,11,4][j] if n==4 else 4),''],1):
                    self.table.setItem(j,k,QTableWidgetItem(val))
        if self.table.currentRow()<0:self.table.selectRow(0)
    def rows(self):
        out=[]
        for j in range(self.table.rowCount()):
            r={k:self.table.item(j,c).text() for c,k in enumerate(['text','person','image','seconds','audio'],1)}
            r['cast']=self.table.cellWidget(j,6).currentData()
            scope=self.table.item(j,1).data(Qt.ItemDataRole.UserRole)
            if scope:r['scope']=scope
            if r['image'] in self.proofs:r.update(self.proofs[r['image']])
            out.append(r)
        return out
    def put(self,rows):
        self.table.setRowCount(0);self.count.setValue(len(rows));self.resize_rows(len(rows))
        for j,r in enumerate(rows):
            combo=self.table.cellWidget(j,6)
            eng.plush.names(r.get('cast',''))
            combo.setCurrentIndex(combo.findData(r.get('cast','')))
            for c,k in enumerate(['text','person','image','seconds','audio'],1):
                if k in r:self.table.item(j,c).setText(str(r[k]))
            self.table.item(j,1).setData(Qt.ItemDataRole.UserRole,r.get("scope"))
            if r.get('signature'):self.proofs[r['image']]={k:r.get(k,'') for k in ('signature','evidence','reason','photo_record')}
    def move(self,d):
        j=self.table.currentRow();rows=self.rows()
        if 0<=j+d<len(rows):
            rows[j],rows[j+d]=rows[j+d],rows[j];self.put(rows);self.table.selectRow(j+d)
    def save(self):
        f=self.folder()/'작업.json'
        eng.dump(f,dict(format=self.current,rows=self.rows(),source=self.source.toPlainText(),caption=self.caption.text(),group=self.group.currentIndex(),ref=self.ref.currentIndex()))
        self.status.setText('저장 완료 · '+str(f))
    def load(self):
        f,_=QFileDialog.getOpenFileName(self,'작업 선택',str(eng.app_paths.OUTPUT_DIR),'작업 (작업.json project.json)')
        if not f or not self.confirm():return
        try:
            d=json.loads(Path(f).read_text(encoding='utf8'));i=d['format'];rows=d['rows']
            if i not in range(4) or not 1<=len(rows)<=20:raise ValueError('작업 형식 확인 필요')
            self.work=self.output=None;self.table.setRowCount(0);self.fmt.setCurrentIndex(i);self.change(i)
            self.group.setCurrentIndex(d.get('group',i));self.ref.setCurrentIndex(d.get('ref',0))
            if d.get('reference'):
                for k,group in enumerate(eng.LIB['references']):
                    if d['reference'] in group:
                        self.group.setCurrentIndex(k);self.ref.setCurrentIndex(group.index(d['reference'])+1);break
            self.put(rows);self.source.setPlainText(d.get('source',''));self.caption.setText(d.get('caption',''))
            self.status.setText('불러오기 완료 · 다음 저장은 별도 폴더에 보관됩니다.')
        except Exception as exc:self.status.setText(str(exc))
    def draft(self):
        if any(r['text'] or r['image'] for r in self.rows()) and not self.confirm():return
        keys=[r['cast'] for r in self.rows()]
        a=(self.folder(),self.current,self.source.toPlainText(),eng.cs.brief(eng.cs.ref_id(self.ref.currentData())),self.count.value())
        def done(obj):
            for row,key in zip(obj['items'],keys):row['cast']=key
            self.put(obj['items']);self.caption.setText(obj.get('caption',''));self.status.setText('AI 초안 · 문장과 인물 조건을 확인하세요.')
        def draft_with_source(progress):
            from core.article_context import enrich
            work,i,text,ref,n=a
            if not text.strip():raise ValueError("위에서 ‘편집기에 넣기’를 누르거나 소재를 직접 입력하세요. 4종 자동 제작은 ‘4종 만들기’를 누르세요.")
            progress("기사 원문과 주제 확인 중…")
            text=enrich(text,work)
            progress("AI 초안 작성 중…")
            return eng.write(work,i,text,ref+eng.plush.draft_notes(keys),n)
        self.run(draft_with_source,done)
    def pick(self,audio=False):
        j=self.table.currentRow()
        if j<0:return
        f,_=QFileDialog.getOpenFileName(self,'선택','','음성 (*.mp3 *.wav *.m4a *.aac *.flac)' if audio else ('사진·릴스 영상 (*.jpg *.jpeg *.png *.webp *.mp4 *.mov *.m4v)' if self.current==0 else '사진 (*.jpg *.jpeg *.png *.webp)'))
        if f:self.table.item(j,5 if audio else 3).setText(f)
    def batch(self):
        fs,_=QFileDialog.getOpenFileNames(self,'사진을 파일명 순으로 배치','','사진 (*.jpg *.jpeg *.png *.webp)')
        if not fs:return
        if len(fs)!=self.table.rowCount():self.status.setText('사진 수와 행 수가 같아야 합니다.');return
        for j,p in enumerate(sorted(fs)):self.table.item(j,3).setText(p)
        self.status.setText('파일명 순으로 배치했습니다. 대본과 사진을 확인하세요.')
    def picture(self):
        j=self.table.currentRow()
        if j<0:return
        r=self.rows()[j];a=(self.folder(),self.current,r,eng.cs.brief(eng.cs.ref_id(self.ref.currentData())))
        def done(value):
            p,why,evidence=value;r['image']=p
            self.proofs[p]=dict(signature=eng.signature(self.current,r),photo_record=r.get("photo_record",{}),reason=why,evidence=evidence)
            self.table.item(j,3).setText(p);self.status.setText('대조 완료 · '+str(why))
        self.run(lambda _:eng.picture(*a),done)
    def fill(self):
        rows=self.rows()
        todo=[j for j,r in enumerate(rows) if not r['image']]
        if not todo or any(not rows[j]['text'].strip() for j in todo):
            self.status.setText('사진이 비어 있는 각 행에 확정 대본이 필요합니다.');return
        if QMessageBox.question(self,'일괄 제작',f'빈칸 {len(todo)}개를 순서대로 제작합니다. 구독 사용량이 소모됩니다. 계속할까요?')!=QMessageBox.StandardButton.Yes:return
        w=self.folder();i=self.current;ref=eng.cs.brief(eng.cs.ref_id(self.ref.currentData()))
        def work(progress):
            made={};fail=[]
            for j in todo:
                progress(f'{j+1}번 이미지 확인 중')
                try:made[j]=eng.picture(w,i,rows[j],ref)
                except Exception as exc:
                    fail.append(f'{j+1}번 · {exc}')
                    if not str(exc).startswith(('인물 확인 대기','확인 대기')):break
            return made,fail
        def done(res):
            made,fail=res
            for j,(p,why,ev) in made.items():
                rows[j]['image']=p
                self.proofs[p]=dict(signature=eng.signature(i,rows[j]),photo_record=rows[j].get("photo_record",{}),reason=why,evidence=ev)
                self.table.item(j,3).setText(p)
            self.save()
            self.status.setText(f'{len(made)}개 반영 · '+(' / '.join(fail) or '전체 대조 완료'))
        self.run(work,done)
    def finish(self):
        self.output=None;self.save()
        a=(self.work,self.current,self.rows(),self.caption.text(),self.ref.currentData())
        def done(path):
            self.output=path;self.status.setText('완성본 저장 · '+str(path)+' · 인스타그램에는 게시하지 않았습니다.')
        self.run(lambda progress:eng.finish(*a,progress),done)
    def verify(self):
        j=self.table.currentRow()
        if j<0:return
        r=self.rows()[j]
        if not r['text'].strip() or not Path(r['image']).is_file():self.status.setText('대본과 사진을 확인하세요.');return
        if r['person'] and not r.get('evidence'):self.status.setText('인물 검색을 통해 사진별 출처 설명을 먼저 확보하세요.');return
        if eng.is_clip(self.current,r):
            self.status.setText("영상은 전체 대조 후 완성본 저장에서 시작·중간·끝을 검사합니다. 원본 소리는 제외하고 지정한 음성만 사용합니다.")
            return
        a=(self.folder(),self.current,r['text'],Path(r['image']),r['person'],r.get('evidence',''),r['cast'],r.get('scope'))
        def done(why):
            self.proofs[r['image']]=dict(signature=eng.signature(self.current,r),photo_record=r.get("photo_record",{}),reason=why,evidence=r.get('evidence',''))
            self.status.setText('대조 완료 · '+str(why))
        self.run(lambda _:eng.check_photo(*a),done)
    def preview(self):
        try:
            j=self.table.currentRow();img=eng.render(self.current,self.rows()[j],self.ref.currentData());img.thumbnail((400,600))
            import io
            buf=io.BytesIO();img.save(buf,'PNG');pix=QPixmap();pix.loadFromData(buf.getvalue())
            box=QMessageBox(self);box.setWindowTitle('선택 장면');box.setIconPixmap(pix);box.exec()
        except Exception as exc:self.status.setText(str(exc))
    def export(self):
        self.output=None;self.save();a=(self.work,self.current,self.rows(),self.caption.text(),self.ref.currentData())
        def done(path):
            self.output=path;self.status.setText('미리보기 출력 완료 · '+str(path)+' · 게시 전 검수 필요')
        self.run(lambda progress:eng.export(*a,progress),done)

class TopicPicker(QWidget):
    def __init__(self,source):
        super().__init__()
        self.source=source
        self.items=[]
        box=QVBoxLayout(self);box.setContentsMargins(0,0,0,0);box.setSpacing(3)
        row=QHBoxLayout();box.addLayout(row)
        title=QLabel("추천 소재");title.setStyleSheet("font-weight:bold;color:#4438be")
        row.addWidget(title)
        self.toggle=QPushButton("추천 목록 접기 ▲");self.toggle.setCheckable(True);self.toggle.setChecked(True)
        self.toggle.hide()
        self.report=QPushButton("분야별 분석")
        from core import benchmark
        self.report.clicked.connect(lambda:benchmark.show(self))

        self.category=QComboBox();self.category.addItem("전체")
        self.query=QLineEdit();self.query.setPlaceholderText("추천 목록에서 검색");self.query.setClearButtonEnabled(True)
        self.choice=QComboBox();self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setMinimumContentsLength(12)
        self.use=QPushButton("소재 넣기");self.use.setStyleSheet("background:#4f46e5;color:white;border-radius:7px;padding:7px 15px;font-weight:bold")
        self.running=False
        self.quick=QPushButton("4종 만들기")
        self.quick.setObjectName("QuickFour")
        self.quick.setToolTip("선택한 소재에 맞는 스타일을 자동으로 추천해 제작합니다.")
        self.quick.setStyleSheet("QPushButton{background:#5046e5;color:white;border-radius:7px;padding:8px 15px;font-weight:bold} QPushButton:hover{background:#362ec5} QPushButton:disabled{background:#a7b2ce}")
        self.use.setStyleSheet("")
        self.refresh=QPushButton("새 추천 받기")
        row.addWidget(self.category);row.addWidget(self.query,1);row.addWidget(self.refresh);row.addWidget(self.report)
        self.listing=QTableWidget(0,3)
        self.listing.setHorizontalHeaderLabels(["추천 소재","분야","조사 표본 · 추천 참고"])
        self.listing.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.listing.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.listing.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.listing.setAlternatingRowColors(True);self.listing.setWordWrap(False)
        self.listing.setMinimumHeight(175);self.listing.verticalHeader().setDefaultSectionSize(41)
        self.listing.hideColumn(2)
        self.listing.setStyleSheet("QTableWidget{border:1px solid #dce1ef;border-radius:8px;alternate-background-color:#f7f9ff;selection-background-color:#e1e6ff;selection-color:#27219c} QTableWidget::item{padding:4px 8px} QTableWidget::item:selected{background:#e1e6ff;color:#27219c;font-weight:bold}")
        self.listing.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        self.listing.setColumnWidth(1,106);self.listing.setColumnWidth(2,275)
        box.addWidget(self.listing,1)
        self.choice.setParent(self)
        self.choice.hide()
        self.selected=QLabel()
        self.selected.setTextFormat(Qt.TextFormat.PlainText)
        self.selected.setWordWrap(True)
        self.selected.setStyleSheet("color:#34299c;font-weight:bold;padding:7px 0 2px")
        box.addWidget(self.selected)
        self.toggle.toggled.connect(self.fold)
        self.listing.currentCellChanged.connect(lambda r,*_:self.choice.setCurrentIndex(r) if r>=0 else None)
        self.detail=QLabel();self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setStyleSheet("color:#52627f;font-size:12px");self.detail.setWordWrap(True);box.addWidget(self.detail)
        self.category.currentIndexChanged.connect(self.filter)
        self.query.textChanged.connect(self.filter)
        self.choice.currentIndexChanged.connect(self.explain)
        self.use.clicked.connect(self.insert)
        self.filter()
    def bind(self,panel):
        if hasattr(self,'bound_panel'):
            self.bound_panel.refresh_started.disconnect(self.loading)
            self.bound_panel.recommendations_updated.disconnect(self.populate)
        else:
            self.refresh.clicked.connect(lambda:self.bound_panel.refresh_recommendations())
        self.bound_panel=panel
        panel.refresh_started.connect(self.loading)
        panel.recommendations_updated.connect(self.populate)
        if panel._cached_recommend_result:self.populate(panel._cached_recommend_result)
    def loading(self):
        self.refresh.setEnabled(False);self.refresh.setText("불러오는 중…")
    def populate(self,result):
        self.refresh.setEnabled(True);self.refresh.setText("새 추천 받기")
        self.items=list(result.items)
        keep=self.category.currentText()
        self.category.blockSignals(True);self.category.clear()
        self.category.addItems(["전체","예정 정책"]+list(dict.fromkeys(t.mode_label for t in self.items)))
        self.category.setCurrentIndex(max(0,self.category.findText(keep)))
        self.category.blockSignals(False);self.filter()
    def fold(self,visible):
        self.listing.setVisible(visible)
        self.toggle.setText(f"추천 {self.choice.count()}개 "+("접기 ▲" if visible else "펼치기 ▼"))
    def filter(self,*_):
        from core.benchmark import label,norm
        old=self.choice.currentText()
        self.choice.blockSignals(True);self.listing.blockSignals(True)
        self.listing.setRowCount(0)
        term=self.query.text().strip().casefold()
        self.choice.clear()
        for i,t in enumerate(self.items):
            if self.category.currentText()=="예정 정책":
                if not t.source.startswith("예정 정책 · "):continue
            elif self.category.currentIndex() and t.mode_label!=self.category.currentText():continue
            tip=label(t.title)
            if norm(term) not in norm(' '.join((t.title,t.source,t.thumbnail_hook,tip))):continue
            idx=self.listing.rowCount();self.listing.insertRow(idx)
            for col,field in enumerate((t.title,"예정 정책" if t.source.startswith("예정 정책 · ") else t.mode_label,tip or "기본 구성")):
                cell=QTableWidgetItem(field);cell.setToolTip(field+"\n"+t.source);self.listing.setItem(idx,col,cell)
            self.choice.addItem(t.title,i)
            self.choice.setItemData(self.choice.count()-1,t.title,Qt.ItemDataRole.ToolTipRole)
        self.choice.setCurrentIndex(max(0,self.choice.findText(old)) if self.choice.count() else -1)
        self.choice.blockSignals(False);self.listing.blockSignals(False);self.fold(self.toggle.isChecked())
        self.use.setEnabled(bool(self.choice.count()));self.quick.setEnabled(self.running or bool(self.choice.count()));self.explain()
    def explain(self,*_):
        if self.choice.currentIndex()!=self.listing.currentRow() and self.choice.currentIndex()>=0:
            self.listing.selectRow(self.choice.currentIndex())
        i=self.choice.currentData()
        if i is None:
            self.selected.setText("조건에 맞는 소재가 없습니다." if self.items else "새 추천을 받거나 ‘직접 입력 · 상세 설정’을 눌러 주세요.")
            self.detail.clear()
            self.detail.setToolTip("")
            return
        t=self.items[i]
        self.selected.setText("선택한 소재　"+t.title)
        self.detail.setText(f"{self.choice.currentIndex()+1}/{self.choice.count()}   ·   {t.mode_label}   ·   {t.source or '출처 미등록'}   ·   {t.duplicate_status}")
        from core.benchmark import label
        tip=label(t.title)
        if tip:self.detail.setText(self.detail.text()+" · 12/13 표본 "+tip)
        self.detail.setToolTip(t.source_link)
    def insert(self):
        i=self.choice.currentData()
        if i is None:return
        t=self.items[i]
        text="\n".join(x for x in (t.title,t.source,t.source_link) if x)
        if text not in self.source.toPlainText():self.source.appendPlainText(text)
        self.source.setFocus()
        self.source.moveCursor(self.source.textCursor().MoveOperation.End)


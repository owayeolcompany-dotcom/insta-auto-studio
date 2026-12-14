"""Read-only survey and local bookmarks."""
import csv,re
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QComboBox,QTableWidget,QTableWidgetItem,QLabel,QLineEdit,QAbstractItemView,QPushButton,QCheckBox,QFileDialog,QMessageBox,QTabWidget,QWidget)
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl,Qt,QSettings
from core.benchmark import C,P,K,DATA,norm,cat_for,chosen
def table(headers,widths):
 g=QTableWidget(0,len(headers));g.setHorizontalHeaderLabels(headers)
 g.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
 g.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
 g.setAlternatingRowColors(True);g.setWordWrap(False)
 for i,w in enumerate(widths):g.setColumnWidth(i,w)
 g.horizontalHeader().setStretchLastSection(True)
 return g
def append(g,values):
 i=g.rowCount();g.insertRow(i)
 for j,v in enumerate(values):
  field=str(v if v not in ('',None) else '—')
  cell=QTableWidgetItem(field);cell.setToolTip(field);g.setItem(i,j,cell)
def open_report(parent):
 d=QDialog(parent);d.setWindowTitle('분야별 분석 · 릴스와 캐러셀');d.resize(1090,710)
 v=QVBoxLayout(d);v.addWidget(QLabel(DATA['date']+' 조사 표본  ·  검색어별 첫 응답 순서입니다. 실시간 인기 순위와 정책 요건은 별도로 확인하세요.'))
 tabs=QTabWidget();v.addWidget(tabs)
 def page(name):
  w=QWidget();tabs.addTab(w,name);return QVBoxLayout(w)
 def note(p,t):
  w=QLabel(t);w.setWordWrap(True);w.setTextFormat(Qt.TextFormat.PlainText);p.addWidget(w);return w
 pg=page('게시물 사례')
 row=QHBoxLayout();pg.addLayout(row)
 def combo(items):
  b=QComboBox();b.addItems(items);b.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);b.setMinimumContentsLength(9);row.addWidget(b,1);return b
 group=combo(['분야 전체',*dict.fromkeys([*C,*DATA['subjects'],*(c for p in P.values() for c in p['cats'])])])
 word=combo(['검색어 전체',*K]);fmt=combo(['형식 전체','릴스·영상','캐러셀','사진'])
 q=QLineEdit();q.setPlaceholderText('계정·구성 검색');row.addWidget(q,1)
 starred=QCheckBox('★만');row.addWidget(starred)
 reset=QPushButton('초기화');row.addWidget(reset)
 export=QPushButton('CSV 저장');row.addWidget(export)
 info=note(pg,'')
 headers=['★','형식','계정','검색어별 순서','내용 · 화면 구성','좋아요','댓글','재생','분야']
 grid=table(headers,[35,76,137,165,201,81,68,98,190]);pg.addWidget(grid)
 detail=note(pg,'');detail.setMinimumHeight(55)
 ids=[];db=QSettings('InstaAutoStudio','Study')
 def link(code):
  if code.startswith('local:'):return ''
  return 'https://www.instagram.com/p/'+code+'/'
 def fill(*_):
  grid.setUpdatesEnabled(False);ids.clear();grid.setRowCount(0)
  cat=group.currentText() if group.currentIndex() else ''
  kw=word.currentText() if word.currentIndex() else ''
  include=((),('릴스','영상'),('캐러셀',),('사진',))[fmt.currentIndex()]
  for code,p in sorted(P.items(),key=lambda x:x[1]['search'].get(kw,999)):
   if kw and kw not in p['search']:continue
   if include and p['fmt'] not in include:continue
   if cat and cat not in cat_for(p):continue
   mark=db.value('star/'+code,'')=='1'
   if starred.isChecked() and not mark:continue
   fields=['★' if mark else '☆',p['fmt'],p['user'],' · '.join(f"{k} {n}위 {p['rel'][k]}" for k,n in p['search'].items()),' · '.join(' / '.join(filter(None,s[:2])) for s in p['styles']),p.get('likes'),p.get('comments'),p.get('views'),' · '.join(p['cats'])]
   if norm(q.text()) not in norm(' '.join(map(str,fields))):continue
   append(grid,fields);ids.append(code)
  grid.setUpdatesEnabled(True)
  advice=' / '.join(filter(None,chosen(kw,1))) if kw else ''
  info.setText(f'{len(ids):,}건  ·  별표를 누르면 이 PC에 저장됩니다. 행을 두 번 누르면 원문을 엽니다.'+('   |   캐러셀 참고 구성  '+advice if advice else ''))
  if ids:grid.selectRow(0)
  else:detail.clear()
 def select(n,*_):
  if n<0 or n>=len(ids):return
  code=ids[n];p=P[code]
  text=' · '.join(x[2] for x in p['styles'] if x[2])
  detail.setText(' / '.join(p['origins'])+'   ·   '+(p.get('date') or '날짜 미표시')+('   ·   '+str(p['slides'])+'장' if p.get('slides') else '')+('' if link(code) else '   ·   원문 주소 미제공')+'\n'+(text or '구체적인 연출을 확인하지 않은 사례입니다.'))
 def star(r,c):
  if c!=0:return
  key='star/'+ids[r];mark=db.value(key,'')!='1';db.setValue(key,'1' if mark else '')
  if starred.isChecked():fill()
  else:grid.item(r,0).setText('★' if mark else '☆')
 def visit(r,c):
  if c and link(ids[r]):QDesktopServices.openUrl(QUrl(link(ids[r])))
 def save():
  path,_=QFileDialog.getSaveFileName(d,'현재 목록 저장','인스타_분석.csv','CSV (*.csv)')
  if not path:return
  try:
   with open(path,'w',encoding='utf-8-sig',newline='') as f:
    wr=csv.writer(f);wr.writerow(headers+['출처','주소'])
    for i,code in enumerate(ids):
     vals=[grid.item(i,j).text() for j in range(len(headers))]+[' / '.join(P[code]['origins']),link(code)]
     wr.writerow(["'"+s if s.lstrip().startswith(('=','+','-','@')) else s for s in vals])
  except OSError as e:QMessageBox.warning(d,'저장 오류',str(e))
 def clear():
  for b in (word,group,fmt):b.setCurrentIndex(0)
  q.clear();starred.setChecked(False)
 grid.currentCellChanged.connect(select);grid.cellClicked.connect(star);grid.cellDoubleClicked.connect(visit)
 for b in (word,group,fmt):b.currentIndexChanged.connect(fill)
 q.textChanged.connect(fill);starred.toggled.connect(fill);export.clicked.connect(save);reset.clicked.connect(clear)
 trend=page('분야 순위 · 형식 비교')
 note(trend,'분야를 두 번 누르면 사례를 봅니다. 비교는 팔로워 1천 명당 좋아요 기준입니다. 계정 수가 적으면 해석에 유의하세요. 중앙 장수는 참고용입니다.')
 g=table(['분야','종합 점수','계정 수','좋아요 중앙','천 명당','재생 중앙','평소 3배 이상','형식 비교','중앙 장수','양쪽 중 카드 우세'],[165,80,75,99,74,97,114,107,85,122]);trend.addWidget(g)
 for k,r in C.items():append(g,[k,r['score'],r['accounts'],r['likes'],r['eff'],r['views'],r['hit'],r.get('adv'),r.get('slides'),r.get('pair')])
 def filter_cat(i,_):
  clear();group.setCurrentText(list(C)[i]);tabs.setCurrentIndex(0)
 g.cellDoubleClicked.connect(filter_cat)
 acc=page('대표 계정');note(acc,'계정별 최근 게시물 조사입니다. 두 번 누르면 공개 프로필을 엽니다.')
 ag=table(['계정','분야','조사 당시 수치'],[186,182,600]);acc.addWidget(ag)
 for name,a in DATA['accounts'].items():append(ag,[name,' / '.join(a['cats']),a['stats']])
 ag.cellDoubleClicked.connect(lambda r,c:QDesktopServices.openUrl(QUrl('https://www.instagram.com/'+ag.item(r,0).text()+'/')))
 pat=page('시즌 소재 · 구성 방식')
 note(pat,'시즌 사례는 조사 당시 형식 참고용입니다. 지난 제도나 날짜를 새 공고로 추천하지 않습니다.')
 pg1=table(['소재','자주 관찰된 형식'],[230,620]);pat.addWidget(pg1)
 for r in DATA['patterns']:append(pg1,r)
 pg2=table(['캡션 요소','반응 상위 197건','전체 1,868건'],[390,182,192]);pat.addWidget(pg2)
 for r in DATA['signals']:append(pg2,r)
 note(pat,'공개 반응 자료로 수익·보너스·저장 수를 추정하지 않습니다. 설명과 출처는 본문에서도 확인하고 직접 제작한 자료를 사용하세요.')
 form=page('유형별 제작 방법');fg=table(['유형','구성 방법'],[210,630]);form.addWidget(fg)
 for k,val in DATA['definitions'].items():append(fg,[k,val])
 fill();d.exec()


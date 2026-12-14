"""Offline comparison data. Examples provide structure only, never policy facts."""
import json,re
import app_paths
from functools import lru_cache
DATA=json.loads((app_paths.ASSETS_DIR/'benchmark.json').read_text('utf8'))
C=DATA['categories']
K=DATA['keywords']
P=DATA['posts']
tags=['동물 반려 강아지 고양이','역사 잡학','여행 숙소 캠핑','유머 밈 웃긴','영화 드라마','운동 다이어트 홈트','요리 레시피 베이킹','사연 커뮤','스포츠 축구 야구 골프','직장 출근 퇴근 노무 야근 퇴사 퇴직 실업 구직급여 주휴 육아휴직 고용보험','자기계발 공부 영어회화 면접','살림 생활꿀팁 청소','맛집 카페','건강 의학 병원','부동산 주택 전세 월세','연애 결혼','ai활용 테크 코딩 엑셀 아이폰','심리 마음 명언','시사 이슈 경제뉴스','법률','쇼핑 다이소','재테크 지원금 절약 보험료 세금 부가세 세액 연말정산 장려금 자영업 소상공인 대출 정책자금 국민연금 융자','육아 교육','패션 뷰티 하객룩 메이크업']
assert len(tags)==len(C)
def norm(x):return re.sub(r'\s+','',x).lower()
@lru_cache(512)
def match(title):
 t=norm(title.split('\n')[0])
 key=max((k for k in K if norm(k) in t),key=len,default='')
 if not key:
  key=next((k for term,k in [('구직급여','실업급여'),('고용보험','실업급여'),('출근','직장인공감'),('직장인','직장인공감'),('퇴근','직장인공감')] if term in t),'')
 cat=max(((len(w),c) for c,terms in zip(C,tags) for w in terms.split() if w in t),default=(0,''))[1]
 if key:cat=buckets.get(key) or cat
 return key,cat
KLIST=list(K)
# The last 60 terms correspond to the 60 fields in the earlier table.
subjects=dict(zip(KLIST[12:],DATA['subjects']))
categories=list(C)
# Index in trend report. -1 means no comparable measured category.
mapping=[9,9,9,21,21,21,21,14,21,14,9,9,
 23,23,23,11,-1,-1,22,15,0,-1,6,12,12,6,2,2,2,2,-1,5,5,8,8,5,13,17,10,10,10,10,9,21,-1,21,14,19,1,18,-1,-1,16,16,16,16,-1,-1,20,9,4,-1,-1,-1,-1,-1,-1,-1,7,-1,-1,-1]
assert len(mapping)==len(KLIST)
buckets=dict(zip(KLIST,[categories[j] if j>=0 else '' for j in mapping]))
def cat_for(p):
 return set(p['cats'])|{buckets[k] for k in p['search'] if buckets[k]}|{buckets[k] for k,v in subjects.items() if v in p['cats'] and buckets[k]}
@lru_cache(512)
def chosen(title,i):
 k,c=match(title)
 if not k or i==3:return ()
 target=[('릴스','영상'),('캐러셀',),('사진',)][i]
 options=[]
 for p in P.values():
  if p['fmt'] not in target or p['rel'].get(k)=='관련':continue
  if k not in p['search'] and subjects.get(k) not in p['cats']:continue
  for kind,frame,_ in p['styles']:
   if not kind and not frame:continue
   options.append((0 if p['rel'].get(k)=='직접' else 1,p['search'].get(k,999),kind,frame))
 return tuple(min(options)[2:]) if options else ()
def label(title):
 k,c=match(title)
 if not (k or c):return ''
 a=C.get(c,{})
 return ' · '.join(filter(None,[c or k,a.get('adv','비교 자료 없음'),('캐러셀 중앙값 '+a['slides']) if a.get('slides') not in ('–','-',None) else '']))
def guide(title,i):
 k,c=match(title)
 if not (k or c):return ''
 style=chosen(title,i)
 plan=['첫 동작에서 문제를 보여주고 결과와 처음을 연결','표지에 핵심 질문, 본문은 장당 한 가지, 마지막은 저장할 요점','가장 중요한 결론 한 가지를 한 화면에','질문으로 시작해 마지막에 응답할 선택지를 제시'][i]
 if c in ('직장·노무','재테크·지원금·절약','부동산') and re.search('급여|보험|세금|부가세|지원금|정책자금|대출|융자|공제|수당|공고',title):
  plan+=' · 자료에 명시된 대상·시행일·예외·신청 순서를 우선하고 미확정 사항을 구분. 금액과 요건을 사례에서 가져오지 않는다.'
 if c=='직장·노무' and k=='직장인공감':
  plan+=' · 첫 장면에서 업무 환경과 직장인의 고민이 보이게 하고 기대와 실제 반응을 대비한다.'
 if c=='이슈 매거진(종합)' and i==0:
  plan+=' · 헤드라인과 근거를 분리해 화면에는 요점, 본문에는 맥락과 출처. 주장은 발언 주체와 함께 표기.'
 if c and i in (0,1):
  adv=C[c].get('adv','')
  if adv.startswith(('캐러셀','릴스')[i]):
   plan+=(' · 함께 보는 카드 내용을 동작이나 전후 변화로 풀어낸다.',' · 영상의 흐름을 나중에 다시 찾을 수 있는 단계별 체크리스트로 정리한다.')[i]
 note=' '.join(x+' '+DATA['definitions'].get(x,'') for x in style if x)
 return '\n구성 참고만 사용. 기존 형식·장수·지정 스타일 유지. 통계나 사례 문구는 출력 금지. '+plan+(' · 참고 구조 '+note if note else '')
def image_guide(title,i):
 k,c=match(title)
 style=chosen(title,i)
 if not (k or c):return ''
 layout='한눈에 알아볼 핵심 동작 한 가지' if i==0 else '한 장에 한 대상, 장마다 초점 위치를 통일'
 if style and style[1]:
  layout+=' · '+style[1]+' '+DATA['definitions'].get(style[1],'')
 if c=='직장·노무' and k=='직장인공감':layout+=' · 정돈된 업무 복장과 키보드, 사무용 파티션 등 업무 장소를 알아볼 단서를 사용'
 return '\n구도만 참고. 확정 장면·화풍·캐릭터 우선. 예시 문구와 로고 추가 금지. '+layout
def show(parent):
 from ui.benchmark_view import open_report
 open_report(parent)


"""Bundled observations are distinct from the app's suggested design settings."""
import hashlib,json,re,uuid
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageOps
import app_paths
from core.font_manager import resolve_font_path,find_font_file

LIB=json.loads((app_paths.BUNDLE_DIR/'assets/format_library.json').read_text('utf8'))
GROUPS=LIB['groups']
REFS={f'{g}.{i}':r for g,group in enumerate(LIB['references']) for i,r in enumerate(group)}
FLOWS=[
 '첫 동작 → 변화 → 첫 장면으로 연결','대표 장면 → 세부 비교 → 요약','핵심 한 문장 → 사진으로 맥락 전달',
 '질문 → 짧은 답 → 참여','핵심 질문 → 대화 → 정리','궁금증 → 근거와 조건 → 주의점',
 '공감 상황 → 감정의 이유 → 관점 전환','결정적 순간 → 배경 → 달라진 점','완성 모습 → 순서 → 확인할 점',
 '짧은 핵심 문장 → 일상의 맥락 → 여운']
TERMS={5:'건강 운동 무릎 관절 질환 병원 식단 수면 통증 의사 혈압',6:'연애 심리 관계 이별 연인 사랑 부부',
7:'감동 사연 재회 구조 반려 동물 해외',8:'생활 팁 꿀팁 정리 청소 절약 요리 레시피 주방 세탁 연말정산 공제',
9:'명언 위로 하루 지친 마음 좋은글 쉼 동기부여 응원'}
# tone, accent, layout, font, focal point
DESIGNS=[
 ('잉크','#121A32','#FFE37C','왼쪽 정렬','malgunbd.ttf',.40),
 ('세이지','#0B322D','#99F2CA','하단 패널','malgunbd.ttf',.33),
 ('로즈','#392031','#FFCECD','가운데 정렬','batang.ttc',.46),
 ('코발트','#102752','#9FDCFF','하단 패널','malgunbd.ttf',.36),
 ('앰버','#362413','#FFD993','가운데 정렬','batang.ttc',.42),
 ('라일락','#251E46','#DCD0FF','왼쪽 정렬','malgun.ttf',.34)]
def ref_id(record):
    return next((k for k,r in REFS.items() if r==record),'')
def choose(key,topic='',fmt=1):
    if key in ('',None):return ''
    if key!='auto':
        if key not in REFS:raise ValueError('참고 계정을 다시 선택하세요.')
        return key
    return recommend(topic,fmt)[0]

def recommend(topic,fmt=1):
    text=re.sub(r'\s+','',topic).lower()
    entertainment=any(word in text for word in ('가수','연극','배우','연예','신곡','공연','콘서트','라이브','무대','컴백','음악','팬','개사'))
    sports=any(word in text for word in ('경기','골키퍼','우승','선수','축구','야구','농구','스포츠'))
    hints=('공연','무대','팬','촬영','음악') if entertainment else ()
    neutral={0:'0.2',1:'1.3',2:'2.3',3:'3.2'}
    def score(k):
        g=int(k.split('.')[0])
        terms=TERMS.get(g,'').split()
        note=REFS[k]['note']
        hit=sum(len(t)*4 for t in terms if t in text)
        overlap=len({text[j:j+2] for j in range(len(text)-1) if text[j:j+2] in note})
        relevant=sum(5 for t in hints if t in note)
        sport_note=any(t in note for t in ('경기','선수','승리','이적','훈련장'))
        if sport_note:relevant+=8 if sports else -20
        if k==neutral.get(fmt):relevant+=1
        if REFS[k]['name'].replace(' ','').lower() in text:relevant+=20
        return hit+min(7,overlap)+(3 if g==fmt else 0)+relevant,overlap
    picks=[];labels=set()
    for k in sorted(REFS,key=score,reverse=True):
        style=profile(k)['label']
        if style in labels:continue
        picks.append(k);labels.add(style)
        if len(picks)==3:break
    return picks
def profile(k):
    g,i=map(int,k.split('.'))
    ref=REFS[k]
    note=ref['note']
    n=next((idx for term,idx in [('비교',3),('인용',2),('문장',2),('요리',1),('인터뷰',0),('실험',1),('감정',4),('질문',5)] if term in note),(g+i)%len(DESIGNS))
    label,bg,accent,layout,font,focus=DESIGNS[n]
    return dict(key=k,name=ref['name'],group=GROUPS[g],note=note,flow=FLOWS[g],label=label,bg=bg,accent=accent,layout=layout,font=font,focus=focus)
def fontpath(p):
    return find_font_file(p['font']) or resolve_font_path('','story')
def brief(k):
    if not k:return ''
    p=profile(k)
    return ('\n참고 계정의 관찰 메모를 우선해 첫 장면과 전개, 구도를 설계한다. 현재 형식과 확정 자료에 맞는 요소만 사용. '
            '참고 예시의 인물·사건·문구를 넣지 않는다. 하단 자막 영역을 비운다. 자료 '+json.dumps(
            {a:p[a] for a in ('note','flow','layout','accent')},ensure_ascii=False))
def compose(image,text,k,fmt=1,scale=1,overlay=False,limit=None):
    p=profile(k)
    h=LIB['formats'][fmt]['height']
    bottom=h-[340,100,100,400][fmt]
    bg=ImageOps.fit(image.convert('RGB'),(1080,h),method=Image.Resampling.LANCZOS,centering=(.5,p['focus']))
    fp=fontpath(p)
    if not text.strip() or len(text)>700:raise ValueError('한 장에 들어갈 글 분량을 확인해 주세요.')
    for size in range(int(72*scale),31,-2):
        font=ImageFont.truetype(fp,size)
        lines=[]
        for para in text.split('\n'):
            line=''
            for ch in para:
                if font.getlength(line+ch)>875:
                    pos=line.rfind(' ')
                    if pos>len(line)*.55:lines.append(line[:pos]);line=line[pos+1:]
                    else:lines.append(line);line=''
                line+=ch
            lines.append(line)
        step=round(size*1.45)
        top=bottom-step*len(lines)
        if top>h*.41 and (fmt!=0 or len(lines)<=2) and (not limit or len(lines)<=limit):break
    else:raise ValueError('문구가 너무 깁니다. 원문을 유지하도록 장면을 나눠 주세요.')
    mask=Image.new('L',bg.size)
    d=ImageDraw.Draw(mask)
    if p['layout']=='하단 패널':
        d.rounded_rectangle((48,top-72,1032,bottom+22),36,fill=230)
    else:
        for y in range(top-280,h):d.line((0,y,1080,y),fill=min(220,(y-top+280)))
    if overlay:
        bg=Image.new('RGBA',bg.size,p['bg']);bg.putalpha(mask)
    else:bg=Image.composite(Image.new('RGB',bg.size,p['bg']),bg,mask)
    d=ImageDraw.Draw(bg)
    center=p['layout']=='가운데 정렬'
    x=540 if center else 100
    start=x-45 if center else x
    d.rounded_rectangle((start,top-40,start+90,top-31),4,fill=p['accent'])
    for j,line in enumerate(lines):
        d.text((x,top+j*step),line,font=font,fill=p['accent'] if j==0 else 'white',anchor='mt' if center else 'lt')
    return bg

def review(folder,key,paths,lines,video=None,advisory=False):
    """advisory=True: 프로그램이 규칙대로 그린 캐러셀이라 AI 디자인 의견은 기록만 하고 멈추지 않는다(파일이 바뀐 경우만 막음)."""
    if not key:return
    from core.format_engine import ask,digest
    from core.comfort_reels import _run_ffmpeg_cmd
    folder=Path(folder)
    review_dir=folder/'review_logs'/('style_'+uuid.uuid4().hex[:10])
    review_dir.mkdir(parents=True)
    inputs=list(paths)
    files=[video] if video else inputs
    hashes=[digest(f) for f in files]
    if video:
        inputs=[]
        for i,offset in enumerate(paths):
            frame=review_dir/f'frame_{i:02}.jpg'
            _run_ffmpeg_cmd(['-ss',str(offset),'-i',str(video),'-frames:v','1',str(frame)],60,'스타일 확인 프레임')
            inputs.append(frame)
    sheets=[]
    for start in range(0,len(inputs),6):
        part=inputs[start:start+6]
        sheet=Image.new('RGB',(480*min(3,len(part)),854*((len(part)+2)//3)),'#141723')
        for j,f in enumerate(part):
            with Image.open(f) as img:
                img.thumbnail((480,854))
                sheet.paste(img,(480*(j%3),854*(j//3)))
        dest=review_dir/f'check_{start}.jpg'
        sheet.save(dest,quality=94);sheets.append(dest)
    spec=profile(key)
    carousel=not video and len(paths)>=9
    if carousel:spec={k:v for k,v in spec.items() if k in ('layout','accent','label','font')}
    result=ask(folder,'style',dict(task=('캐러셀 화면의 디자인·가독성만 검수하며 계정 전개·주제·문체는 심사에서 제외. JSON 반환.' if carousel else '완성 화면 표본을 직접 열고 선택한 참고 메모의 적용 가능한 도입·전개와 제안 디자인의 색상, 배치, 가독성을 대조. 서체 이름은 추정하지 않는다. 위로 릴스에는 상단 제목과 하단 자막 배치를 적용한다. 대본 수정 금지. 확인 불가 시 match=null. JSON만 반환.'),style=spec,script=lines,schema=dict(match=True,reason='관찰 근거')),sheets)
    same=hashes==[digest(f) for f in files]
    passed=same and result.get('match') is True and isinstance(result.get('reason'),str) and bool(result['reason'].strip())
    record=dict(style=spec,sha256=hashes,unchanged=same,result=result,passed=passed)
    if advisory and same and not passed:
        record.update(passed=True,advisory_note='AI 디자인 의견(참고용) · '+str(result.get('reason') or '')[:300])
        passed=True
    (review_dir/'result.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),'utf8')
    if passed and not video:
        record["files"]=[f.name for f in files]
        (folder/"channel_review.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),"utf8")
    if not passed:raise ValueError('채널 스타일 확인 대기 · '+str(result.get('reason') or '확인 근거 없음')+' · '+str(review_dir))


def ready(folder):
    """A failed, missing or outdated style check must not be treated as completed."""
    meta=folder/"carousel_meta.json"
    try:
        project=folder/"project.json"
        data=json.loads(meta.read_text("utf-8-sig")) if meta.is_file() else {}
        batch=json.loads(project.read_text("utf-8-sig")) if project.is_file() else {}
        spec=data.get("slides") or []
        rows=batch.get("rows") or []
        from core import subject_check
        if any(subject_check.stock(url) for urls in data.get("used_urls",{}).values() for url in urls):return False
        standard=bool(spec and spec[0].get("policy"))
        automatic=batch.get("format")==1 and rows and rows[0].get("scene")
        audit=folder/"carousel_final.json"
        if rows and any(row.get('scope') for row in rows):
            if batch.get('status')!="FRAME_REVIEWED" or batch.get('sources_sha256')!=subject_check.digest(subject_check.references(rows)):return False
            for filename,sha in batch.get('hashes',{}).items():
                if Path(filename).name!=filename or hashlib.sha256((folder/filename).read_bytes()).hexdigest()!=sha:return False
        if standard or automatic or audit.exists():
            final=json.loads(audit.read_text("utf8"))
            if final.get("passed") is not True or final.get("inspected") is not True:return False
            if automatic and batch.get("status")!="FRAME_REVIEWED":return False
            originals=spec if standard else rows
            if final.get("sources_sha256") or any(row.get("scope") for row in originals):
                if not originals or not all(row.get("scope") for row in originals):return False
                if final.get("complete") is not True or final.get("sources_sha256")!=subject_check.digest(subject_check.references(originals)):return False
            if standard and not json.loads((folder/"auto_qa_report.json").read_text("utf8")).get("passed"):return False
            files=[p for p in folder.iterdir() if p.suffix.lower() in (".jpg",".jpeg",".png")]
            if final["hashes"]!={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files}:return False
            texts=[s["title_or_body"] for s in spec] if standard else [r["text"] for r in rows]
            if final["script_sha256"]!=hashlib.sha256(json.dumps(texts,ensure_ascii=False).encode()).hexdigest():return False
        if not meta.is_file():return True
        key=data.get("channel_key")
        if not key:return True
        status=json.loads((folder/"channel_review.json").read_text("utf8"))
        files=sorted(p for p in folder.iterdir() if p.suffix.lower() in (".jpg",".jpeg",".png") and "시트" not in p.name)
        return (status["passed"] is True and status["style"]==profile(key)
                and status["files"]==[p.name for p in files]
                and status["sha256"]==[hashlib.sha256(p.read_bytes()).hexdigest() for p in files])
    except (ValueError,KeyError,TypeError,OSError,AttributeError):return False

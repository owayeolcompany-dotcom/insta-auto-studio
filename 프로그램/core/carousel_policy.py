"""Shared authoring contract. A template is never an editorial instruction."""
from core import studio_ai as ai_session
import hashlib,json,re,threading,uuid
from pathlib import Path
import app_paths
from core.commands_builtin import get_builtin_commands

COUNT=12
LOCK=threading.RLock()

def profile():
    p=app_paths.CONFIG_DIR/'carousel_profile.json'
    return json.loads(p.read_text('utf8')) if p.exists() else {}

def set_profile(topic,design='',media='',broadcast=False,channels=None,auto_official=None):
    p=app_paths.CONFIG_DIR/'carousel_profile.json'
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.tmp')
    chans=[c for c in (channels if channels is not None else profile().get('channels',[])) if str(c).strip()]
    data=dict(topic=topic.strip(),design=design,media=media,broadcast=broadcast) if topic.strip() else dict(broadcast=broadcast)
    if chans:data['channels']=chans
    data['auto_official']=bool(profile().get('auto_official',True) if auto_official is None else auto_official)
    tmp.write_text(json.dumps(data,ensure_ascii=False),'utf8')
    tmp.replace(p)

def mode(cid):
    return cid if cid in ('04','05','07') else '02'

def contract(cid,n,topic):
    book={item['id']:item['content'] for item in get_builtin_commands()}
    rules={k:book[k] for k in dict.fromkeys(['02','03',mode(cid)])}
    return dict(original=rules,account_topic=topic,slides=n,
        priority="사용자 선택 소재 한 건만 재구성. 링크나 계정명은 요구하지 않는다. 프로그램 설치·도구 실행·소재 변경·게시 금지. "
        "디자인은 앱에서 처리하고 계정 이름표는 생략한다. 02의 이야기 구조와 말투 및 03의 계정 기준을 지킨다. "
        "추가 명령은 해당 분야의 사실·소재 및 사진 출처에 우선 적용한다. 04는 새 이미지, 05는 실제 사진만 사용. "
        "제목은 한 문장을 정확히 세 줄로, 본문은 장마다 한두 줄. 한 문장을 2~3장에 걸쳐 전개한다. "
        "각 문장의 마지막 장에만 end=true, 마지막 어미는 함/됨/했음/임/음 등 명사형. "
        "핵심은 마지막 3분의 1에서만 공개한다. 각 장의 강조어 keyword는 본문에 있는 단어 하나. "
        "각 장의 scene은 실제로 보여야 하는 구체적인 주체와 행동. 확정 사실 밖의 내용은 만들지 않는다. "
        "저장·공유 유도는 게시 설명에만 작성. 본문·이름·숫자 등 근거가 부족하면 reason을 쓰고 items를 비운다.")

def fit_lines(rows):
    """Reflow whitespace only, without changing text, keywords or sentence boundaries."""
    from core.carousel_maker import find_korean_bold_font,_load_font
    from itertools import combinations
    font=_load_font(find_korean_bold_font(),40)
    for idx,row in enumerate(rows):
        raw=row["text"].replace("\\r\\n","\n").replace("\\n","\n")
        lines=[s.strip() for s in raw.splitlines() if s.strip()]
        row["text"]="\n".join(lines)
        if len(lines) in ((1,2) if idx else (3,)) and all(font.getlength(x)<=930 for x in lines):
            continue
        words=raw.split()
        if not 1<=len(words)<=50 or len(raw)>250:continue
        keyword=str(row.get("keyword") or "").strip()
        best=None
        # 강조어가 한 줄 안에 들어가는 배치를 먼저 찾고, 없으면(강조어가 문장에 없음 등) 강조어 없이 배치한다.
        # 강조어 문제는 blocks()가 '강조어 누락'으로 따로 알려 준다.
        for need_keyword in ((True,False) if keyword else (False,)):
            for cuts in combinations(range(1,len(words)),1 if idx else 2):
                parts=[" ".join(words[a:b]) for a,b in zip((0,*cuts),(*cuts,len(words)))]
                if need_keyword and not any(keyword in part for part in parts):continue
                widths=[font.getlength(x) for x in parts]
                if max(widths)>930:continue
                score=max(widths)-min(widths)+sum(90 for c in cuts if words[c] in ("수","것","때","등","중","건"))
                if best is None or score<best[0]:best=(score,parts)
            if best:break
        if best:row["text"]="\n".join(best[1])

PARTICLES=sorted(("은","는","이","가","을","를","에","에서","의","도","로","으로","와","과","만","까지","부터","에게","한테","이나","나"),key=len,reverse=True)

def fix_keywords(rows):
    """강조어가 그 장 문장에 글자 그대로 없으면(AI가 문장만 바꾼 경우) 문장 속 가장 비슷한 낱말로 바꾼다."""
    for r in rows:
        t=str(r.get('text') or '');kw=str(r.get('keyword') or '').strip()
        if kw and kw in t:continue
        def stem(w):
            for x in PARTICLES:
                if w.endswith(x) and len(w)-len(x)>=2:return w[:-len(x)]
            return w
        words=[stem(re.sub(r'^[^\w가-힣]+|[^\w가-힣]+$','',w)) for w in t.split()]
        words=[w for w in words if len(w)>=2 and w in t and re.search('[가-힣]',w)]
        if words:r['keyword']=max(words,key=lambda w:(len(set(w)&set(kw)),len(w)))

def keep_locked(rows,feedback):
    """수정 대상이 아닌 장을 AI가 바꿔 보내면 멈추지 않고 이전에 통과한 문장으로 되돌린다."""
    if not feedback or not feedback.get('locked') or len(rows)!=len(feedback['rows']):return rows
    old=feedback['rows']
    return [dict(old[j]) if j in set(feedback['locked']) else r for j,r in enumerate(rows)]

# 문장 검수에서 내용이 아닌 문체 지적(어색함·길이·반복). 마지막까지 남아도 제작을 멈추지 않는다.
from core.four_pack import QUESTIONS as _Q
STYLE_ONLY=(_Q[0],_Q[2],_Q[3])

# 마지막 수정에서도 남으면 멈추지 않고 넘어가는 문체 반복 규칙(내용·구조 오류는 그대로 막음)
SOFT_STYLE=("앞 장과 같은 낱말","바로 앞 장과 같은 끝말")
# 대본 수정 기회. 형식 수정에 기회를 다 써서 문장 검수가 한 번만 도는 일을 막으려고 5번으로 늘렸다.
LAST=5
# 뒤쪽 기회에서는 조사로 끊긴 장(알바생이 / 이유로 / 조에는)도 다음 장으로 이어지는 말로 본다.
PARTICLE=re.compile(r"(이|가|은|는|을|를|에|에는|에서|으로|로|와|과|도|만|의|에게|께서|부터|까지|보다|처럼|이나|나)$")

PLAYLIST=re.compile(r"플레이\s*리스트|playlist|노래\s*모음|곡\s*모음|명곡\s*모음|띵곡|노동요|드라이브\s*(?:노래|음악)|들으면\s*좋은\s*노래",re.I)

def is_playlist(source):
    """소재 제목이 노래 모음(플레이리스트)인지."""
    return bool(PLAYLIST.search((source or "").strip().splitlines()[0] if (source or "").strip() else ""))

def playlist_rules(n):
    songs=n-2
    return dict(
        type="플레이리스트 전용 구성(다른 규칙보다 우선)",
        cover="1장 표지: 이 노래 모음을 한 문장으로 소개(세 줄). 예: 듣자마자 / 텐션 확 올라가는 / 에스파 노래 모음",
        songs=f"2장부터 {songs+1}장까지 {songs}장: 한 장에 한 곡. text 첫 줄은 곡 제목만 그대로(원어 표기 유지), 둘째 줄은 그 곡을 한 줄로 소개하는 완결 문장. "
              "모든 곡 장은 end=true이고 둘째 줄은 함/임/음/됨/했음/있음 중 하나로 끝내되 바로 앞 장과 같은 끝말을 쓰지 않는다. "
              "keyword는 곡 제목(첫 줄의 낱말 하나 이상 그대로). person은 '가수 이름 | 곡 제목'. scene은 그 가수가 그 곡 무대에서 공연하는 실제 사진.",
        songs_source="곡은 원문(영상 설명의 곡 목록)에 있는 곡만, 순서대로 쓴다. 곡 목록이 없으면 이 가수가 실제로 발표한 대표곡만 쓴다. "
                     "확실하지 않은 곡·발매일·순위·수상·차트 기록은 쓰지 않는다. 가사는 한 줄도 옮겨 쓰지 않는다. 같은 곡을 두 번 쓰지 않는다.",
        ending=f"{n}장(마지막): 이 모음 전체를 정리하는 완결 문장 한두 줄(예: 저장해 두고 출근길에 들어 보면 좋음). end=true.",
        recommended_end_true=list(range(1,n+1)),
    )

def blocks(rows,n,soft=False,playlist=False):
    if len(rows)!=n or not 9<=n<=20:raise ValueError(f'표지 포함 {n}장 필요')
    from core.carousel_maker import SlideSpec,check_carousel_rules,continuing_ending,is_final_ending
    texts=[r['text'] for r in rows]
    ok,errors=check_carousel_rules([SlideSpec(t) for t in texts])
    if soft:errors=[x for x in errors if not any(s in x for s in SOFT_STYLE)]
    if errors:raise ValueError(' / '.join(errors))
    if len(set(''.join(t.split()) for t in texts))!=n:raise ValueError("같은 문구 반복")
    result=[];part=[]
    for j,r in enumerate(rows):
        t=r['text']
        lines=t.splitlines()
        # 강조어를 먼저 검사한다. 강조어가 문장에 없으면 줄바꿈도 실패하므로, 먼저 알려야 AI가 올바른 곳을 고친다.
        kw=str(r.get('keyword','')).strip()
        if not kw or kw not in ''.join(t.split()).replace('\n','') and kw not in t:
            raise ValueError(f"{j+1}장 강조어 누락 · keyword '{kw}'는 그 장 text에 글자 그대로 들어 있는 낱말 하나여야 합니다.")
        if not all(x.strip() for x in lines) or len(lines) not in ((3,) if not j else (1,2)):raise ValueError(f"{j+1}장 줄바꿈 실패 · "+("본문은 한두 줄이 필요합니다." if j else "표지는 세 줄로 나눌 수 있는 독립된 문장이어야 합니다. 세 어절 이상으로 작성하세요."))
        if not any(kw in line for line in lines):raise ValueError(f"{j+1}장 강조어가 줄바꿈에 걸렸습니다. 강조어를 더 짧은 낱말로 바꾸세요.")
        if not r.get('scene'):raise ValueError(f"{j+1}장 장면 누락")
        if any(len(line)>80 for line in lines):raise ValueError(f"{j+1}장 줄 길이 초과")
        if not j and rows[1].get("end") is True and not playlist:
            raise ValueError("2장이 단독으로 끝났습니다. 표지는 완성된 한 문장으로 끝내세요. 2장은 새 문장의 시작이므로 end=false로 연결하세요.")
        if not j and '모르면손해'  in ''.join(t.split()):raise ValueError('표지의 상투적인 표현을 수정하세요.')
        if j==0:
            result.append([0])
            continue
        part.append(j)
        tail=t.strip().rstrip('.!?,… ')
        if r.get('end') is True:
            if len(part)>3 or not tail or not is_final_ending(tail):
                raise ValueError(f"{j+1}장 문장 종결 오류 · 한 문장은 3장까지만 이어 쓰고, 문장이 끝나는 장은 함/됨/했음/임처럼 끝내세요. 현재 끝말: '{tail[-3:]}'")
            result.append(part);part=[]
        elif len(part)>=3 or not (continuing_ending(tail) or (soft and PARTICLE.search(tail))):
            raise ValueError(f"{j+1}장 연결 오류 · 문장 중간 장은 ~고/~는데/~면/~지만/~어도/~는지처럼 이어지는 말로 끝내고, 세 번째 장까지 문장을 끝내세요. 현재 끝말: '{tail[-3:]}'")
    if part:raise ValueError("마지막 문장 미완성")
    return result

FOREIGN=re.compile(r"미국|일본|중국|영국|프랑스|독일|캐나다|호주|베트남|태국|인도|러시아|유럽|해외|외국|할리우드|미국인|일본인|중국인|외국인")

def place(rows,data,source):
    """사진 속 나라는 장마다 따로 정하지 않고 캐러셀 전체로 한 번 정한다.
    장마다 문장 한 줄로 정했더니 '인터넷으로 접수 가능' 같은 장은 나라 상관없음이 되어 한국 소재에 서양인 사진이 들어갔다."""
    got=str(data.get('photo_setting') or '').strip().lower()
    country=' '.join(str(data.get('photo_country') or '').split())[:30]
    text=str(source or '')
    head=text.strip().splitlines()[0] if text.strip() else ''
    hangul=len(re.findall(r'[가-힣]',text))>=10
    if got.startswith('foreign') and country:setting='foreign'
    elif hangul and not FOREIGN.search(head):setting,country='korea',''
    elif got.startswith('korea'):setting,country='korea',''
    else:setting,country='none',''
    for r in rows:r.update(photo_setting=setting,photo_country=country)
    return setting

def history():
    from core.storage import read_used_topics_rows
    return [x[3] for x in read_used_topics_rows() if len(x)>3 and x[3] and x[3]!='-']

def duplicate(title):
    norm=lambda x:re.sub(r'[\W_]+','',x).casefold()
    if norm(title) and any(norm(x)==norm(title) for x in history()):raise ValueError("이미 사용한 소재입니다. 다른 추천을 선택하세요.")

def write(work,source,n=COUNT,cid="02",topic="",progress=None,style=""):
    from core import format_engine as e,four_pack
    work=Path(work)/('editorial_'+uuid.uuid4().hex[:10]);work.mkdir()
    if not source.strip():raise ValueError('선택한 소재가 없습니다.')
    title=source.strip().splitlines()[0]
    duplicate(title)
    topic=profile().get('topic','') or topic
    rules=contract(cid,n,topic)
    from core.carousel_maker import CONTINUING_ENDINGS
    from core import kalcopy_channels
    if kalcopy_channels.is_slot(style):
        # 칼카피 채널: 그 채널의 말투·전개 패턴만 따른다(문구·인물은 가져오지 않음).
        rules["kalcopy"]=kalcopy_channels.writer_hint(style)
    rules["priority"]+=" 최우선 예외로 모든 장에 소재와 그 장 문장에 맞는 실제 사진(실사)을 쓴다. scene에는 실제로 찍힐 수 있는 사람·장소·사물·현장을 구체적으로 쓴다(도식·아이콘·그래픽 금지)."
    playlist=is_playlist(source)
    rules["layout"]={
        "cover":"items[0]은 독립된 질문 또는 완성된 한 문장. text에 줄바꿈을 정확히 두 번 넣고 end=true. 본문과 이어 쓰지 않는다.",
        "body":"2장부터 별도 문장 시작. 이어지는 장(end=false)은 반드시 다음 끝말 중 하나로 끝낸다: "+"/".join(sorted(set(CONTINUING_ENDINGS)-{"때","도","니","데"},key=len))+" (명사·조사로 끊지 않는다. 예: '기준이', '경우'로 끝내면 오류). 종결 장만 함/임/음/됨 등으로 끝내고 end=true. 한 문장은 세 장을 넘지 않는다.",
        "recommended_end_true":[1]+[k for k in range(3,n) if k%2 and k!=n-1]+[n],
        "return":"장별 text 필드에 실제 줄바꿈이 담긴 JSON 문자열. 줄마다 한글 20자 이내. 모든 장의 keyword, scene 필수."
    }
    if playlist:
        # 노래 모음: 한 장에 한 곡. 문장을 여러 장에 걸쳐 잇는 일반 규칙 대신 장마다 완결.
        rules["playlist"]=playlist_rules(n)
        rules["layout"]["body"]="플레이리스트 규칙을 따른다: 곡마다 한 장, 장마다 완결 문장(end=true)."
        rules["layout"]["recommended_end_true"]=list(range(1,n+1))
        rules["priority"]+=" 이 소재는 노래 모음(플레이리스트)이다. rules.playlist 구성을 최우선으로 따른다. 사진은 그 가수 본인의 실제 무대·공식 사진만(이름 확인된 기사 사진), AI로 사람을 만들지 않는다. 앨범 표지 이미지는 쓰지 않는다."
    e.dump(work/'명령.json',rules)
    schema=dict(topic_title='',caption='',hashtags='',items=[dict(text='',keyword='',scene='',person='',end=False)],reason='',
                photo_setting='korea/foreign/none · 캐러셀 전체 사진 속 사람·장소의 나라. 한국 독자를 위한 한국 제도·생활·한국 사람 이야기면 korea, 외국 나라·외국 사람 이야기면 foreign',
                photo_country='foreign일 때 영어 나라 이름')
    feedback=None
    for attempt in range(LAST+1):
        if progress and attempt:progress(f"대본 형식·내용 수정 {attempt}/{LAST}")
        payload=dict(task='AI 대본 작성. 원문 명령의 제작 규칙에 맞춰 JSON으로만 응답. 특정 인물이 핵심이면 표지와 그 인물 등장 장의 person은 정확한 이름 | 소속. 포스터·공식 공지나 장소 장에는 원문 행사 고유명과 보여줄 사실을 scene에 명시. 원문이 뒷받침하지 않으면 보류. 제목이 약속한 답과 구체적인 조치까지 본문에서 완결한다. 수정 시 지적받은 문장만 바꾼다. revision.fix가 있으면 그 rows(0부터 센 items 번호)의 text는 반드시 지금과 다른 글로 고쳐 쓴다: 반복이면 앞 문장에 없는 원문 속 다른 사실이나 다음 행동으로 바꾸고, 어색하면 자연스러운 한국어로 바꾼다. 나머지 items는 글자 하나 바꾸지 않고 그대로 보낸다.',rules=rules,source=source,schema=schema,revision=feedback)
        data=e.ask(work,'draft_'+str(attempt),payload)
        e.dump(work/f'대본_{attempt}.json',data)
        if not data.get('items'):raise ValueError(data.get('reason') or '원문 근거 확인 필요')
        rows=[{k:str(r.get(k) or '').strip() for k in ('text','keyword','scene','person')}|{'end':r.get('end') is True} for r in data['items'] if isinstance(r,dict)]
        rows=keep_locked(rows,feedback)
        fix_keywords(rows)
        fit_lines(rows)
        e.dump(work/f"배치_{attempt}.json",rows)
        try:
            groups=blocks(rows,n,soft=attempt>=LAST-2,playlist=playlist)
            from core.carousel_maker import find_korean_bold_font,_load_font
            font=_load_font(find_korean_bold_font(),40)
            for number,r in enumerate(rows,1):
                if any(font.getlength(line)>930 for line in r["text"].splitlines()):
                    raise ValueError(f"{number}장 40px 기준으로 넘칩니다. 문장을 짧게 나눠 주세요.")
            if feedback and feedback.get('locked') and any(rows[j]!=feedback['rows'][j] for j in feedback['locked']):
                raise ValueError("수정 대상 외 문장 변경")
        except ValueError as exc:
            if attempt==LAST:raise ValueError(f"자동 수정 후에도 형식 미충족 · {exc} · {work}") from exc
            if feedback and feedback.get('locked'):feedback['format']=str(exc)
            else:feedback=dict(rows=rows,format=str(exc))
            continue
        lines=[' '.join(' '.join(rows[j]['text'].split()) for j in g) for g in groups]
        e.dump(work/f'문장_{attempt}.json',dict(sentences=lines,slides=groups))
        (work/f'문장_{attempt}.txt').write_text('\n'.join(f'{k}. {line}' for k,line in enumerate(lines,1)),encoding='utf8')
        from core import subject_check
        import copy
        reviewed=copy.deepcopy(rows)
        try:subject_check.plan(work,source,reviewed,data.get("caption",""))
        except subject_check.Incomplete as exc:
            if attempt==LAST:raise
            feedback=dict(rows=rows,format=str(exc))
            continue
        context=dict(visual_scope=[r["scope"] for r in reviewed],material=source,topic=topic,previous=history(),reveal_start=n*2//3+1,slides=[r['text'] for r in rows])
        if playlist:context["format"]="노래 모음(플레이리스트): 표지 다음 한 장에 한 곡씩 소개하는 것이 정상 구성이다. 곡을 차례로 보여 주는 것은 '핵심 답을 미리 노출'한 것이 아니다."
        if progress:progress('문장별 검수 중')
        issues=four_pack.review_sentences(work,context,lines,attempt)
        if playlist:
            for r in reviewed:r["playlist"]=True
        if not issues:
            place(reviewed,data,source)
            return dict(items=reviewed,caption=str(data.get('caption') or ''),hashtags=str(data.get('hashtags') or ''),topic_title=str(data.get('topic_title') or title),mode=mode(cid),topic=topic,log=str(work))
        # 마지막 수정에서도 문체 문제(어색함·길이·반복)만 남았으면 제작을 멈추지 않는다. 사실 오류는 그대로 막는다.
        if attempt==LAST and all(str(msg).startswith(STYLE_ONLY) for _,msg in issues):
            place(reviewed,data,source)
            return dict(items=reviewed,caption=str(data.get('caption') or ''),hashtags=str(data.get('hashtags') or ''),topic_title=str(data.get('topic_title') or title),mode=mode(cid),topic=topic,log=str(work))
        if attempt==LAST:raise ValueError('AI 문장 검수 미통과 · '+str(issues))
        bad={j for k,_ in issues for j in groups[k-1]}
        fix=[dict(sentence=k,text=lines[k-1],before=lines[k-2] if k>1 else '',rows=groups[k-1],problem=str(msg)) for k,msg in issues]
        feedback=dict(rows=rows,issues=issues,groups=groups,fix=fix,locked=sorted(set(range(n))-bad))
    raise ValueError('캐러셀 확인 필요')

def finish(folder,files,texts,topic='',images=None,rows=None,label='',text_card=False,plain_cards=()):
    from core import format_engine as e,card_check
    return card_check.confirm(folder,files,texts,topic,images,e.ask,rows,label=label,text_card=text_card,plain_cards=plain_cards)

def prepare(work,rows,source,cid):
    """Resolve one candidate set per project, independent of the design."""
    from core import image_pipeline as pipeline,format_engine as e
    from core.carousel_maker import SlideSpec
    for row in rows:row['account_topic']=row.get('account_topic') or profile().get('topic','')
    if cid=="05" and any(r.get("cast") for r in rows):raise ValueError("이슈형에는 실제 사진이 필요합니다. 캐릭터를 해제하세요.")
    if cid=="02" and profile().get("broadcast") and any(r.get("cast") for r in rows):
        raise ValueError("방송 전용 모드와 캐릭터는 함께 사용할 수 없습니다.")
    from core import subject_check
    if any(subject_check.required(r) for r in rows):
        if any(r.get("cast") for r in rows):raise ValueError("특정 주인공·행사 사진은 캐릭터로 대체할 수 없습니다.")
        if cid=="02" and profile().get("broadcast"):raise ValueError("방송 전용 설정에서는 인물·행사의 사진별 출처 설명을 확인할 수 없습니다. 방송 전용을 해제하세요.")
    title=source.splitlines()[0]
    match=re.search(r'https?://[^\s]+',source)
    url=match.group(0) if match else ''
    # 장마다 사진을 다시 찾을 때도 대본 한 줄이 아니라 선택한 소재 제목·원문 링크를 기준으로 찾게 한다.
    for row in rows:
        row.setdefault('source_title',title)
        row.setdefault('source_url',url)
    # 모든 형식(04 정보형 포함)이 소재 기사 사진을 먼저 모아, 장마다 문장에 맞는 실사를 고른다.
    if all(r.get('image') or r.get('cast') for r in rows):return
    if cid=='05':
        for row in rows:row["lookup_title"]=title
    if cid=='02' and profile().get('broadcast') and not any(r.get('cast') for r in rows):
        from core.broadcast_frames import collect
        collect(work,rows,title)
        for j,row in enumerate(rows):
            if row.get("image"):continue
            row["broadcast_required"]=True
            if not row.get("original"):raise ValueError(f"{j+1}장에 맞는 공식 방송 사진 부족 · 계정 기준에서 방송 전용을 해제하면 다른 출처도 사용합니다.")
        return
    slides=[SlideSpec(r['text'],image_path=r.get('image') or r.get('original',''), image_prompt=r.get('scene',''),scope=r.get('scope',{})) for r in rows]
    if all(s.image_path for s in slides):return
    report=pipeline.PipelineReport()
    dest=work/('article_'+uuid.uuid4().hex[:8])
    found=pipeline.select_images_for_slides(title,slides,dest,source_link=url,report=report)
    e.dump(work/'사진수집.json',dict(mode=cid,found=list(found),detail=report.notes))
    if not found:return
    verified=json.loads((dest/'verified_images.json').read_text('utf8'))
    for j,(path,origin) in found.items():
        row=rows[j]
        if row.get('image') or row.get('cast') or row.get('original'):continue
        proof=verified.get(str(Path(path).resolve()),{})
        if proof.get('by')!=ai_session.ACTIVE or proof.get('image_sha256')!=e.digest(path) or proof.get('text_sha256')!=hashlib.sha256(row['text'].encode()).hexdigest():continue
        if subject_check.required(row):
            subject_check.attach(row,path,proof)
            continue
        evidence=proof.get('evidence','')
        if row.get("person") and row["person"].split("|")[0].strip() not in evidence:continue
        row.update(original=str(path),url=origin,proof=evidence)

def picture(work,row,medium,feedback,budget,cid,allow_ai):
    from core import format_engine as e
    from core import subject_check
    if subject_check.required(row):return subject_check.get_photo(work,1,row,budget,feedback)
    if cid=="05" and not row.get("person") and row.get("lookup_title") and (feedback or not row.get("original")) and budget[0]:
        from core import image_pipeline as pipe
        from core.carousel_maker import SlideSpec
        retry=work/("replacement_"+uuid.uuid4().hex[:10])
        slide=SlideSpec(row["text"],image_prompt=row.get("scene",""))
        got=pipe.select_images_for_slides(row["lookup_title"],[slide],retry,exclude_hashes=row.get("skip_hashes",[]),report=pipe.PipelineReport())
        if 0 in got:
            photo,url=got[0]
            if pipe.is_verified_image(photo,slide,1):
                row.update(original=str(photo),url=url,proof=url)
                feedback=""
    if row.get("original") and not feedback:
        try:
            budget[0]-=1
            from core.card_check import quality
            problem=quality(row["original"])
            if problem:raise e.VisualMismatch(problem)
            why=e.check_photo(work,1,row["text"],row["original"],row.get("person",""),row.get("proof",""))
            return row["original"],why,row.get("proof","")
        except e.VisualMismatch as exc:
            feedback=str(exc)
            from core import subject_check
    if subject_check.required(row):return subject_check.get_photo(work,1,row,budget,feedback)
    if cid=="05" and not row.get("person") and row.get("lookup_title") and budget[0]:
                row.setdefault("skip_hashes",[]).append(e.digest(row.pop("original"))[:16])
                return picture(work,row,medium,feedback,budget,cid,allow_ai)
    row.pop('original',None);row.pop('url',None);row.pop('proof',None)
    if row.get('broadcast_required'):
        raise ValueError("방송 전용 장면 대조 미통과 · 다른 원본 필요")
    if cid=='05' and not row.get('person'):
        raise ValueError("이슈형은 실제 사진만 사용합니다. 사진 근거가 부족해 보류했습니다.")
    if not ai_session.PHOTOS and not allow_ai and not row.get("person"):raise ValueError("확인된 사진이 없습니다. 직접 사진을 지정하세요.")
    if not budget[0]:raise ValueError("장면 검수 한도에 도달했습니다.")
    return e.picture(work,1,row,medium+" / "+row.get("scene",""),feedback=feedback,budget=budget)


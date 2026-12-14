"""Optional, explicit news-frame sourcing for a selected topic."""
from pathlib import Path
import os,json,re,urllib.request,urllib.parse,shutil,uuid
from core import format_engine as engine
from core.process_utils import run_hidden

HANDLES={'@ytnnews24','@sbsnews8','@imnews','@newskbs','@jtbcnews','@yonhapnewstv'}

def ids(value):
    if isinstance(value,list):
        for item in value:yield from ids(item)
    if isinstance(value,dict):
        for k,v in value.items():
            if k in ('videoId','video_id','id') and isinstance(v,str) and re.fullmatch('[a-zA-Z0-9_-]{11}',v):yield v
            elif isinstance(v,(dict,list)):yield from ids(v)

def allowed():
    """사용할 채널: 계정 기준에 등록한 허락받은 채널(@아이디). 비어 있으면 기본 뉴스 채널."""
    from core.carousel_policy import profile
    got=set()
    for h in profile().get('channels',[]) or []:
        h=str(h).strip().casefold()
        if h:got.add(h if h.startswith('@') else '@'+h)
    return got or HANDLES

CACHE_DAYS=30
WORD_SKIP=('shorts','short','live','vlog','뉴스')

def tikhub_token():
    """TikHub 키: 설정 화면(외부 도구)에 넣은 키, 없으면 TIKHUB_API_KEY 환경 변수."""
    try:
        from core.settings_manager import load_app_settings
        key=str(load_app_settings().get('tools',{}).get('tikhub_key') or '').strip()
    except Exception:
        key=''
    if key and '여기에' not in key:return key
    return os.getenv('TIKHUB_API_KEY') or ''

def ytdlp_exe():
    """yt-dlp: 설정 화면의 경로 → 설치 폴더·PATH 자동 탐지(설정 화면 '연결됨'과 같은 방식) → PATH."""
    try:
        from core.settings_manager import load_app_settings,find_tool_executable
        got=find_tool_executable('yt-dlp',str(load_app_settings().get('tools',{}).get('ytdlp_path') or ''))
        if got:return str(got)
    except Exception:
        pass
    return shutil.which('yt-dlp')

def _auto_on():
    from core.carousel_policy import profile
    return profile().get('auto_official',True)

def _cache_path():
    import app_paths
    return app_paths.CONFIG_DIR/'official_channels.json'

def _load_cache():
    try:return json.loads(_cache_path().read_text('utf8'))
    except Exception:return {}

def _save_cache(data):
    p=_cache_path();p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8');tmp.replace(p)

def _key(name):
    return re.sub(r'\s+','',str(name)).casefold()

def _handle(h):
    h=str(h).strip().split('/')[-1].split('?')[0].casefold()
    return h if h.startswith('@') else '@'+h

def _find(obj,key):
    """TikHub 응답 구조가 바뀌어도 찾을 수 있게 키를 깊이 우선으로 찾는다."""
    if isinstance(obj,dict):
        if key in obj:return obj[key]
        obj=list(obj.values())
    if isinstance(obj,list):
        for v in obj:
            got=_find(v,key)
            if got is not None:return got
    return None

def _tikhub(dest,name,path,params,token):
    url='https://api.tikhub.io'+path+'?'+urllib.parse.urlencode(params)
    request=urllib.request.Request(url,headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(request,timeout=35) as response:raw=response.read()
    (dest/name).write_bytes(raw)
    doc=json.loads(raw)
    if doc.get('code',200)!=200:raise ValueError('TikHub 응답 확인 필요')
    return doc

def _check_youtube(exe,dest,handle):
    """유튜브 채널이 실제로 있고 공식 인증(✓)을 받은 채널인지 확인한다. 팬·재업로드 채널은 여기서 걸러진다."""
    url='https://www.youtube.com/'+handle+'/videos'
    args=[exe,'--ignore-config','--no-plugin-dirs','--skip-download','--playlist-items','1','--print','%(channel_is_verified)s\t%(uploader_id)s\t%(channel)s\t%(channel_follower_count)s',url]
    r=run_hidden(args,timeout=60)
    engine.dump(dest/('check_'+re.sub(r'\W','_',handle)+'.json'),dict(args=args,code=r.returncode,out=r.stdout,err=(r.stderr or '')[-600:]))
    lines=(r.stdout or '').strip().splitlines()
    if r.returncode or not lines:return None
    part=lines[-1].split('\t')
    if len(part)<4 or part[0]!='True' or _handle(part[1])!=handle:return None
    return dict(name=part[2],followers=part[3])

def _check_tiktok(dest,handle,token):
    doc=_tikhub(dest,'tt_'+re.sub(r'\W','_',handle)+'.json','/api/v1/tiktok/web/fetch_user_profile',dict(uniqueId=handle.lstrip('@')),token)
    sec=_find(doc,'secUid')
    if _find(doc,'verified') is not True or not sec:return None
    return dict(name=_find(doc,'nickname') or '',sec_uid=sec)

def official(dest,title):
    """소재 제목에 나온 연예인의 공식 채널(본인·소속사·출연 방송사)을 찾아 돌려준다.
    AI가 후보 @아이디를 적고, 실제로 공식 인증(✓)을 받은 채널만 남긴다. 한 번 찾은 연예인은 저장해 두고 다시 묻지 않는다."""
    out=dict(youtube={},tiktok={},people=[])
    if not _auto_on():return out
    import time
    exe=ytdlp_exe();token=tikhub_token()
    cache=_load_cache();now=time.time()
    flat=_key(title)
    fresh={k:v for k,v in cache.items() if now-v.get('checked',0)<CACHE_DAYS*86400}
    hit=[k for k in fresh if k and k in flat]
    if not hit:
        got=engine.ask(dest,'official_channels',dict(
            task='소재 제목에 나오는 연예인(가수·그룹·배우·방송인)을 모두 찾는다. 사람마다 공식 채널의 @아이디만 적는다: 본인 공식 유튜브, 본인 공식 틱톡, 소속사 공식 유튜브, 그 연예인이 출연한 방송사·음악방송 공식 유튜브. '
                 '팬 채널, 재업로드, 짜깁기, 개인이 운영하는 채널은 적지 않는다. 확실하지 않으면 비운다. 연예인이 없으면 people을 비운다.',
            topic=title,schema=dict(people=[dict(name='이름',youtube=['@아이디'],tiktok=['@아이디'])])))
        people=got.get('people') if isinstance(got.get('people'),list) else []
        for person in people[:4]:
            if not isinstance(person,dict) or not str(person.get('name','')).strip():continue
            name=str(person['name']).strip();entry=dict(name=name,youtube={},tiktok={},rejected=[],checked=now)
            for h in [_handle(x) for x in (person.get('youtube') or [])[:8] if str(x).strip()]:
                info=_check_youtube(exe,dest,h) if exe else None
                if info:entry['youtube'][h]=info
                else:entry['rejected'].append(h)
            for h in [_handle(x) for x in (person.get('tiktok') or [])[:3] if str(x).strip()]:
                try:info=_check_tiktok(dest,h,token) if token else None
                except Exception:info=None
                if info:entry['tiktok'][h]=info
                else:entry['rejected'].append('tiktok:'+h)
            cache[_key(name)]=entry;fresh[_key(name)]=entry;hit.append(_key(name))
        _save_cache(cache)
    for k in dict.fromkeys(hit):
        entry=fresh[k];out['people'].append(entry.get('name',k))
        out['youtube'].update(entry.get('youtube',{}));out['tiktok'].update(entry.get('tiktok',{}))
    engine.dump(dest/'공식채널.json',dict(title=title,people=out['people'],youtube=out['youtube'],tiktok={h:v.get('name','') for h,v in out['tiktok'].items()},
        rejected={fresh[k].get('name',k):fresh[k].get('rejected',[]) for k in dict.fromkeys(hit)}))
    return out

def _fetch(exe,dest,index,url,handles,check=True):
    """영상 하나를 받는다. check면 올린 채널이 handles 안에 있을 때만 받는다."""
    video=dest/f'news{index}.mp4'
    channel=''
    if check:
        meta=[exe,'--ignore-config','--no-plugin-dirs','--no-playlist','--skip-download','--print','%(uploader_id)s',url]
        info=run_hidden(meta,timeout=50)
        engine.dump(dest/f'channel{index}.json',dict(args=meta,code=info.returncode,channel=info.stdout,err=info.stderr))
        if info.returncode:raise ValueError("공개 영상 접근 불가 · 비로그인 경로 중단")
        channel=info.stdout.strip().casefold()
        if channel not in handles:return None
    args=[exe,'--ignore-config','--no-plugin-dirs','--no-playlist','--retries','1','--fragment-retries','1','--max-filesize','120M','--match-filter','duration <= 600','--no-simulate','-f','bv[ext=mp4][height<=1080]/b[ext=mp4][height<=1080]/b[ext=mp4]/b','-o',str(video),url]
    result=run_hidden(args,timeout=150)
    engine.dump(dest/f'fetch{index}.json',dict(args=args,code=result.returncode,output=result.stdout,err=result.stderr))
    if result.returncode:raise ValueError("공개 영상 다운로드 실패 · 수집 기록을 확인하세요.")
    return (video,channel) if video.is_file() else None

def _channel_search(exe,dest,handle,query,n=3):
    """공식 채널 안에서 소재 단어로 영상을 찾는다."""
    url='https://www.youtube.com/'+handle+'/search?'+urllib.parse.urlencode(dict(query=query))
    args=[exe,'--ignore-config','--no-plugin-dirs','--flat-playlist','--playlist-items',f'1:{n}','--print','%(id)s',url]
    r=run_hidden(args,timeout=60)
    engine.dump(dest/('search_'+re.sub(r'\W','_',handle)+'.json'),dict(args=args,code=r.returncode,out=r.stdout,err=(r.stderr or '')[-600:]))
    return [] if r.returncode else [x for x in r.stdout.split() if re.fullmatch('[a-zA-Z0-9_-]{11}',x)]

def _tiktok_posts(dest,handle,info,words,token,n=2):
    doc=_tikhub(dest,'ttposts_'+re.sub(r'\W','_',handle)+'.json','/api/v1/tiktok/web/fetch_user_post',dict(secUid=info['sec_uid'],cursor=0,count=30),token)
    items=[]
    def walk(v):
        if isinstance(v,dict):
            if isinstance(v.get('id'),str) and v['id'].isdigit() and 'desc' in v:items.append(v)
            else:
                for x in v.values():walk(x)
        elif isinstance(v,list):
            for x in v:walk(x)
    walk(doc)
    keys=[w.casefold() for w in words if len(w)>1]
    match=[x for x in items if any(k in str(x.get('desc','')).casefold() for k in keys)]
    return ['https://www.tiktok.com/'+handle+'/video/'+x['id'] for x in (match or items)[:n]]

def _videos(dest,title,limit=6):
    """제목으로 검색해 허락된 채널(등록 채널 + 소재 속 연예인의 공식 채널)의 영상만 내려받는다. (번호, 영상 경로, 주소, 채널)을 돌려준다."""
    token=tikhub_token()
    exe=ytdlp_exe()
    if not exe or not token:raise ValueError("방송 장면 수집에 TikHub 연결과 yt-dlp가 필요합니다. 계정 기준 설정에서 방송 검색을 끌 수 있습니다.")
    handles=allowed()
    custom=handles!=HANDLES
    # 한글만 남기면 'BTS', 'NewJeans' 같은 이름이 빠져 다른 영상이 검색된다. 영숫자 이름은 남기고 shorts 같은 말만 뺀다.
    words=[w for w in re.findall('[가-힣A-Za-z0-9]+',title) if w.casefold() not in WORD_SKIP]
    try:found=official(dest,title)
    except Exception as exc:
        engine.dump(dest/'공식채널_건너뜀.json',dict(reason=str(exc)));found=dict(youtube={},tiktok={},people=[])
    if found['youtube'] or found['tiktok']:
        custom=True
        handles=handles|set(found['youtube'])
    query=' '.join(words)
    got=0;index=0;seen=set();used=[]
    # 1) 공식 채널 안에서 먼저 찾는다(채널이 확인된 영상이라 채널 검사를 다시 하지 않는다).
    for h in list(found['youtube'])[:4]:
        for vid in _channel_search(exe,dest,h,query):
            if got>=limit:break
            if vid in seen:continue
            seen.add(vid);url='https://www.youtube.com/watch?v='+vid
            try:res=_fetch(exe,dest,index,url,handles,check=False)
            except ValueError:res=None
            index+=1
            if res:
                used.append(dict(url=url,channel=h));got+=1
                yield index-1,res[0],url,h
    # 2) 유튜브 전체 검색 결과 중 허락된 채널 영상만.
    if got<limit:
        params=dict(search_query=query+('' if custom else ' 뉴스'),language_code='ko',country_code='kr')
        # 허락받은 채널(예: 소속사·음악 방송)이 있으면 뉴스로 한정하지 않고, 옛 활동도 찾도록 기간 제한을 두지 않는다.
        if not custom:params['order_by']='this_month'
        endpoint='https://api.tikhub.io/api/v1/youtube/web/search_video?'+urllib.parse.urlencode(params)
        engine.dump(dest/'search.json',dict(url=endpoint))
        request=urllib.request.Request(endpoint,headers={'Authorization':'Bearer '+token})
        with urllib.request.urlopen(request,timeout=35) as response:raw=response.read()
        (dest/'response.json').write_bytes(raw)
        doc=json.loads(raw)
        if doc.get('code',200)!=200:raise ValueError("TikHub 검색 결과 확인 필요")
        for vid in list(dict.fromkeys(ids(doc.get('data'))))[:limit]:
            if got>=limit:break
            if vid in seen:continue
            seen.add(vid);url='https://www.youtube.com/watch?v='+vid
            res=_fetch(exe,dest,index,url,handles);index+=1
            if res:
                used.append(dict(url=url,channel=res[1]));got+=1
                yield index-1,res[0],url,res[1]
    # 3) 공식 틱톡 계정 영상.
    for h,info in list(found['tiktok'].items())[:2]:
        if got>=limit:break
        try:urls=_tiktok_posts(dest,h,info,words+found['people'],token)
        except Exception as exc:
            engine.dump(dest/('tt_skip_'+re.sub(r'\W','_',h)+'.json'),dict(reason=str(exc)));continue
        for url in urls:
            if got>=limit:break
            try:res=_fetch(exe,dest,index,url,handles,check=False)
            except ValueError:res=None
            index+=1
            if res:
                used.append(dict(url=url,channel='tiktok:'+h));got+=1
                yield index-1,res[0],url,'tiktok:'+h
    engine.dump(dest/'channels.json',dict(allowed=sorted(handles),official=found,downloaded=got,used=used))

def collect(work,rows,title):
    from core.image_pipeline import build_numbered_sheet
    dest=work/('broadcast_'+uuid.uuid4().hex[:8]);dest.mkdir()
    frames=[];urls=[]
    for index,video,url,_channel in _videos(dest,title):
        # 0번 프레임은 페이드인·검은 화면·방송사 로고인 경우가 많아 앞 3초를 건너뛰고 장면 전환만 뽑는다.
        engine.run_ff(['-ss','3','-i',str(video),'-vf',r"select=gt(scene\,0.32),crop=iw:trunc(ih*0.68/2)*2:0:trunc(ih*0.11/2)*2",'-fps_mode','vfr','-frames:v','18','-q:v','2',str(dest/f'{index}_%02d.jpg')])
        from core.card_check import quality
        for bad in [p for p in dest.glob(f'{index}_*.jpg') if quality(p)]:bad.unlink()
        part=sorted(dest.glob(f'{index}_*.jpg'))
        frames+=part;urls+=[url]*len(part)
        if len(frames)>=24:break
    if not frames:return
    sheet=build_numbered_sheet([str(x) for x in frames],dest/'candidates.jpg')
    picks=engine.ask(dest,'broadcast',dict(task='후보 사진을 직접 보고 각 장의 대상·행동과 정확히 일치할 때만 번호 선택. 얼굴 식별, 흐림, 큰 글자, 로고, 무관한 확대, 중복 장면은 제외. 불명확하면 0. numbers는 slides와 같은 개수·순서로, 장마다 번호 또는 0을 하나씩 넣는다. 대본 변경 금지.',slides=[r['text'] for r in rows],schema=dict(numbers=[])),[sheet])
    numbers=picks.get('numbers',[])
    if not isinstance(numbers,list) or len(numbers)!=len(rows):
        # 개수가 다르면 장과 사진이 한 칸씩 밀려 엉뚱한 사진이 붙는다. 이 경우 방송 사진을 쓰지 않는다.
        engine.dump(dest/'picks_rejected.json',dict(numbers=numbers,slides=len(rows)))
        return
    taken=set()
    for row,num in zip(rows,numbers):
        if type(num)!=int or not 1<=num<=len(frames) or num in taken or row.get('person') or row.get('image'):continue
        row.update(original=str(frames[num-1]),url=urls[num-1],proof=urls[num-1])
        taken.add(num)

def collect_clips(work,rows,title,seconds=4.0):
    """릴스용: 허락된 채널 영상에서 컷마다 맞는 구간을 골라 짧은 영상으로 잘라 row['clip']에 넣는다."""
    from core.image_pipeline import build_numbered_sheet
    from core.card_check import quality
    dest=work/('broadcast_clips_'+uuid.uuid4().hex[:8]);dest.mkdir()
    frames=[];spots=[]
    for index,video,url,channel in _videos(dest,title,limit=4):
        total=engine.duration(video)
        # 앞 3초(로고·페이드)는 건너뛰고 2초 간격으로 후보 장면을 뽑는다.
        engine.run_ff(['-ss','3','-i',str(video),'-vf','fps=1/2','-frames:v','24','-q:v','2',str(dest/f'{index}_%02d.jpg')])
        for n,p in enumerate(sorted(dest.glob(f'{index}_*.jpg'))):
            t=3+2*n
            if quality(p) or t+seconds>total:
                p.unlink();continue
            frames.append(p);spots.append((video,url,channel,t))
        if len(frames)>=36:break
    if not frames:return
    sheet=build_numbered_sheet([str(x) for x in frames],dest/'candidates.jpg')
    picks=engine.ask(dest,'broadcast_clip',dict(task='후보 장면을 직접 보고 릴스 각 컷의 문장과 대상·행동이 정확히 맞는 장면 번호를 고른다. 흐림, 화면 대부분을 가린 큰 자막, 무관한 장면, 중복은 제외. 불명확하면 0. numbers는 cuts와 같은 개수·순서. 대본 변경 금지.',cuts=[r['text'] for r in rows],schema=dict(numbers=[])),[sheet])
    numbers=picks.get('numbers',[])
    if not isinstance(numbers,list) or len(numbers)!=len(rows):
        engine.dump(dest/'picks_rejected.json',dict(numbers=numbers,cuts=len(rows)))
        return
    taken=set()
    for k,(row,num) in enumerate(zip(rows,numbers)):
        if type(num)!=int or not 1<=num<=len(frames) or num in taken or row.get('image') or row.get('cast'):continue
        video,url,channel,t=spots[num-1]
        clip=dest/f'cut{k+1}.mp4'
        engine.run_ff(['-ss',str(max(0,t-0.5)),'-i',str(video),'-t',f'{seconds+0.3:.2f}','-an','-c:v','libx264','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',str(clip)])
        if clip.is_file():
            row.update(clip=str(clip),clip_url=(f'{url}&t={int(t)}' if 'youtube.com' in url else url),clip_channel=channel,clip_start=round(max(0,t-0.5),1))
            taken.add(num)
    engine.dump(dest/'선택.json',dict(numbers=numbers,clips={k+1:r.get('clip_url','') for k,r in enumerate(rows)}))

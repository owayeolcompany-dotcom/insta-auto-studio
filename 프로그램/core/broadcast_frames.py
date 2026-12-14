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

def _videos(dest,title,limit=6):
    """제목으로 검색해 허락된 채널의 영상만 내려받는다. (영상 경로, 주소, 채널) 순서로 돌려준다."""
    token=os.getenv('TIKHUB_API_KEY')
    exe=shutil.which('yt-dlp')
    if not exe or not token:raise ValueError("방송 장면 수집에 TikHub 연결과 yt-dlp가 필요합니다. 계정 기준 설정에서 방송 검색을 끌 수 있습니다.")
    handles=allowed()
    custom=handles!=HANDLES
    # 한글만 남기면 'BTS', 'NewJeans' 같은 이름이 빠져 다른 영상이 검색된다. 영숫자 이름은 남기고 shorts 같은 말만 뺀다.
    words=[w for w in re.findall('[가-힣A-Za-z0-9]+',title) if w.casefold() not in ('shorts','short','live','vlog','뉴스')]
    # 허락받은 채널(예: 소속사·음악 방송)을 등록했으면 뉴스로 한정하지 않고, 옛 활동도 찾도록 기간 제한을 두지 않는다.
    query=' '.join(words)+('' if custom else ' 뉴스')
    params=dict(search_query=query,language_code='ko',country_code='kr')
    if not custom:params['order_by']='this_month'
    endpoint='https://api.tikhub.io/api/v1/youtube/web/search_video?'+urllib.parse.urlencode(params)
    engine.dump(dest/'search.json',dict(url=endpoint))
    request=urllib.request.Request(endpoint,headers={'Authorization':'Bearer '+token})
    with urllib.request.urlopen(request,timeout=35) as response:raw=response.read()
    (dest/'response.json').write_bytes(raw)
    doc=json.loads(raw)
    if doc.get('code',200)!=200:raise ValueError("TikHub 검색 결과 확인 필요")
    got=0
    for index,vid in enumerate(list(dict.fromkeys(ids(doc.get('data'))))[:limit]):
        url='https://www.youtube.com/watch?v='+vid
        video=dest/f'news{index}.mp4'
        args=[exe,'--ignore-config','--no-plugin-dirs','--no-playlist','--retries','1','--fragment-retries','1','--max-filesize','120M','--match-filter','duration <= 600','--print','before_dl:channel_url','--no-simulate','-f','bv[ext=mp4][height<=1080]/b[ext=mp4][height<=1080]','-o',str(video),url]
        meta=args[:4]+['--skip-download','--print','%(uploader_id)s',url]
        info=run_hidden(meta,timeout=50)
        engine.dump(dest/f'channel{index}.json',dict(args=meta,code=info.returncode,channel=info.stdout,err=info.stderr))
        if info.returncode:raise ValueError("공개 영상 접근 불가 · 비로그인 경로 중단")
        channel=info.stdout.strip().casefold()
        if channel not in handles:continue
        result=run_hidden(args,timeout=150)
        engine.dump(dest/f'fetch{index}.json',dict(args=args,code=result.returncode,output=result.stdout,err=result.stderr))
        if result.returncode:raise ValueError("공개 영상 다운로드 실패 · 수집 기록을 확인하세요.")
        if not video.is_file():continue
        yield index,video,url,channel
        got+=1
    engine.dump(dest/'channels.json',dict(allowed=sorted(handles),downloaded=got))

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
            row.update(clip=str(clip),clip_url=f'{url}&t={int(t)}',clip_channel=channel)
            taken.add(num)
    engine.dump(dest/'선택.json',dict(numbers=numbers,clips={k+1:r.get('clip_url','') for k,r in enumerate(rows)}))

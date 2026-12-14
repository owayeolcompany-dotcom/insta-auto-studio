"""Music-only and no-audio exports. No narration is read or synthesized here."""
import hashlib, json, os, uuid, tempfile, shutil, math
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import app_paths
from core import comfort_reels as cr

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def soundtrack(p):
    if p.audio_mode == 'silent':
        return None
    if p.audio_mode != 'music':
        raise ValueError('음원 또는 무음을 선택하세요.')
    path = Path(p.music_path) if p.music_path else app_paths.BUNDLE_DIR/'assets/quiet_piano.m4a'
    if not path.is_file():
        raise ValueError('선택한 음악 파일이 없습니다. 다시 선택하세요.')
    return path

def split_pages(text):
    words=text.split()
    segments=[]
    while words:
        edges=[i for i in range(1,len(words)+1) if len(' '.join(words[:i]))<=16]
        if not edges:
            raise ValueError('자막 한 어절이 너무 깁니다. 원문을 확인하세요.')
        stop=edges[-1]
        if stop<len(words):
            endings=[i for i in edges if len(' '.join(words[:i]))>=6 and words[i-1].endswith(('고','면','라','도','서','지만','죠','요','다.',',','며','니','니까',' 때','보다'))]
            if endings:stop=endings[-1]
        segments.append(' '.join(words[:stop]))
        words=words[stop:]
    return [segments[i:i+2] for i in range(0,len(segments),2)]

def plan(p):
    locked=p.caption_plan or []
    if not p.cuts:raise ValueError('컷이 없습니다.')
    rows=[]
    for k,c in enumerate(p.cuts):
        if not c.image_path or not cr._validate_media(Path(c.image_path))[0] or c.image_hash!=cr._image_hash(p,c):
            raise ValueError(f'{c.index}번 그림과 대본 버전 확인 필요 · 3단계부터 다시 실행하세요.')
        if c.index!=k+1:raise ValueError('컷 순서를 확인하세요.')
        if k<len(locked) and ' '.join(sum(locked[k]['pages'],[]))==c.narration:
            pages=locked[k]['pages']
            n=int(locked[k]['frames'])
        else:
            pages=split_pages(c.narration)
            n=round(30*max(3.0,len(c.narration)/6.7,1.6*len(pages)))
        if not pages or not all(1<=len(page)<=2 for page in pages) or not 30<=n<=3600:raise ValueError('자막 구성 오류')
        if ' '.join(sum(pages,[]))!=' '.join(c.narration.split()):raise ValueError('자막 원문 불일치')
        weight=[max(8,len(' '.join(page))) for page in pages]
        ends=[round(n*sum(weight[:j+1])/sum(weight)) for j in range(len(weight))]
        if any(b-a<24 for a,b in zip([0]+ends,ends)):raise ValueError('자막 노출 시간이 너무 짧습니다.')
        rows.append(dict(index=c.index,frames=n,pages=pages,ends=ends,image=digest(c.image_path),highlight=c.highlight_word))
    return rows

def overlay(page,word,path):
    a=Image.new('RGBA',(1080,1920));d=ImageDraw.Draw(a)
    for y in range(870,1920):
        u=min(1,(y-870)/720)
        d.line((0,y,1080,y),fill=(24,16,23,int(192*u*u*(3-2*u))))
    fp=Path(os.environ.get('LOCALAPPDATA',''))/'Microsoft/Windows/Fonts/Pretendard-SemiBold.otf'
    for size in range(66,43,-1):
        ft=ImageFont.truetype(str(fp),size) if fp.is_file() else cr._load_ui_font(size)
        if max(d.textlength(t,font=ft) for t in page)<858:break
    else:raise ValueError('자막 폭 초과')
    for k,t in enumerate(page):
        x=516-d.textlength(t,font=ft)/2
        y=1444-(len(page)-1-k)*(size+23)
        d.text((x,y),t,font=ft,anchor='ls',fill='#fff9ed',stroke_width=2,stroke_fill=(26,13,16,95))
        if word and word in t:
            d.text((x+d.textlength(t.split(word)[0],font=ft),y),word,font=ft,anchor='ls',fill='#ffda95')
    a.save(path)

def ff(*args):
    cr._run_ffmpeg_cmd(list(map(str,args)),240,'릴스 제작')

def prepare(p,temp):
    rows=plan(p)
    score=soundtrack(p)
    total=sum(r['frames'] for r in rows)/30
    if score:
        ff('-stream_loop','-1','-i',score,'-vn','-t',total,'-af',f'loudnorm=I=-18:TP=-2:LRA=9,afade=t=in:d=0.06,afade=t=out:st={total-.75}:d=0.75','-ar',48000,'-ac',2,temp/'music.wav')
    for c,r in zip(p.cuts,rows):
        for j,page in enumerate(r['pages']):
            overlay(page,c.highlight_word,temp/f'{c.index}_{j}.png')
    return dict(rows=rows,score=digest(score) if score else None,mode=p.audio_mode,version=digest(app_paths.BUNDLE_DIR/'assets/quiet_piano.m4a'),duration=total)

def export(p,cb=None,expected=None):
    if not p.qa_overall_pass or not all(c.qa_pass for c in p.cuts) or p.stage_status.get('step4_qa')!='done':
        raise ValueError('4단계 검수 통과 후 내보낼 수 있습니다.')
    root=Path(p.work_dir)
    name='무음' if p.audio_mode=='silent' else ('음원' if p.music_path else '피아노')
    dest=root/f'위로릴스_{name}_{uuid.uuid4().hex[:6]}.mp4'
    with tempfile.TemporaryDirectory(dir=root) as td:
        temp=Path(td)
        check=prepare(p,temp)
        if expected is not None and check!=expected:raise ValueError('사전 검수 버전 불일치')
        proof=temp/'preflight.json'
        proof.write_text(json.dumps(check,ensure_ascii=False),'utf8')
        if plan(p)!=json.loads(proof.read_bytes())['rows']:raise ValueError('이미지 버전 변경')
        parts=[]
        for c,r in zip(p.cuts,check['rows']):
            cr._check_cancel()
            i=c.index;n=r['frames']
            cr._emit(cb,f'{name} · {i}/{len(p.cuts)}컷 제작 중')
            z=('1+0.043' if i%2 else '1.043-0.043')+'*(1-cos(PI*on/'+str(n-1)+'))/2'
            if cr.is_video(c.image_path):
                # 실제 영상 컷: 화면에 맞게 잘라 그대로 재생(짧으면 반복)
                filters=["[0:v]setpts=PTS-STARTPTS,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1[v0]"]
                args=['-stream_loop','-1','-i',c.image_path]
            else:
                filters=[f"[0:v]scale=3240:4860:flags=bicubic,zoompan=z='{z}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={n}:s=1080x1920:fps=30,setsar=1[v0]"]
                args=['-i',c.image_path]
            start=0
            for j,end in enumerate(r['ends']):
                args.extend(['-i',temp/f'{i}_{j}.png'])
                filters.append(f"[v{j}][{j+1}:v]overlay=0:0:format=auto:enable='between(n,{start},{end-1})'[v{j+1}]")
                start=end
            filters.append(f'[v{len(r["ends"])}]format=yuv420p[out]')
            part=temp/f'part{i}.mp4'
            ff('-filter_complex_threads',2,*args,'-filter_complex',';'.join(filters),'-map','[out]','-frames:v',n,'-c:v','libx264','-threads',4,'-crf',16,'-preset','veryfast','-pix_fmt','yuv420p','-an',part)
            parts.append("file '"+part.name+"'")
        (temp/'list.txt').write_text('\n'.join(parts),'utf8')
        music=['-i',temp/'music.wav','-map','0:v:0','-map','1:a:0','-c:a','aac','-b:a','224k'] if check['score'] else ['-map','0:v:0','-an']
        if plan(p)!=check['rows'] or (check['score'] and digest(soundtrack(p))!=check['score']):raise ValueError('제작 중 입력 변경')
        ff('-f','concat','-safe',1,'-i',temp/'list.txt',*music,'-c:v','copy','-movflags','+faststart',temp/'final.mp4')
        ff('-xerror','-i',temp/'final.mp4','-f','null','-')
        shutil.copyfile(proof,dest.with_suffix('.plan.json'))
        (temp/'final.mp4').replace(dest)
    p.output_mp4_path=str(dest)
    p.total_duration_sec=check['duration']
    p.stage_status['step5_bake']='done'
    p.save()
    cr._emit(cb,'저장 완료 · '+str(dest))
    return p

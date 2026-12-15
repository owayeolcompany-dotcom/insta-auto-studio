"""Mechanical checks and bounded recovery shared by carousel creation routes."""
from pathlib import Path
import hashlib,json,uuid
from PIL import Image,ImageOps

class RejectedPhotos(ValueError):
    def __init__(self,issues):
        self.issues=issues
        super().__init__(" · ".join(f"{n+1}장 {why}" for n,why in issues.items()))

def fingerprint(path):
    with Image.open(path) as src:
        im=ImageOps.exif_transpose(src).convert("RGB")
        key=hashlib.sha256(im.tobytes()).hexdigest()
        return key,im.resize((48,48),Image.Resampling.LANCZOS).tobytes()

def same(a,b):
    if a[0]==b[0]:return True
    # Reject nearly identical recompressions, not merely similar scenes.
    diff=[abs(x-y) for x,y in zip(a[1],b[1])]
    return sum(diff)<len(diff)*1.2 and max(diff)<14

def quality(path):
    from PIL import ImageFilter,ImageStat
    if Path(path).stem.lower().endswith('_backdrop'):
        return "사진 대신 저장된 임시 배경입니다."
    with Image.open(path) as src:
        im=src.convert('L')
        if min(im.size)<240:return "사진 해상도가 부족합니다."
        im.thumbnail((450,450))
        edges=im.filter(ImageFilter.FIND_EDGES).crop((3,3,im.width-3,im.height-3))
        if ImageStat.Stat(edges).rms[0]<4.5:return "윤곽이 거의 없어 장면 확인이 어렵습니다."
        stat=ImageStat.Stat(im)
        # 검은 화면·로고만 있는 어두운 화면·한 가지 색으로 거의 채워진 화면을 거른다.
        if stat.mean[0]<28:return "화면이 너무 어둡습니다(검은 화면 또는 로고 화면)."
        if stat.stddev[0]<14:return "화면이 거의 한 가지 색이라 장면 확인이 어렵습니다."
        dark=sum(im.histogram()[:24])/(im.width*im.height)
        if dark>0.72:return "화면 대부분이 검은색입니다."
    return ''

def unique(paths,plain=False,skip=()):
    seen=[];issues={}
    for n,path in enumerate(paths):
        if not path or not Path(path).is_file():raise ValueError(f"{n+1}장 사진 누락")
        issue='' if plain or n in skip else quality(path)
        if issue:issues[n]=issue
        fp=fingerprint(path)
        match=next((k for k,p in enumerate(seen) if same(p,fp)),None)
        if match is not None:issues[n]=f"{match+1}장과 같은 원본 사진입니다. 다른 구도가 필요합니다."
        seen.append(fp)
    if issues:raise RejectedPhotos(issues)

def confirm(folder,files,texts,topic,images,review,rows=None,label="",text_card=False,plain_cards=()):
    from core.format_engine import digest,dump
    from core.carousel_maker import build_contact_sheet
    folder=Path(folder)
    if len(files)!=len(texts) or not 9<=len(files)<=20:raise ValueError("캐러셀 장수 불일치")
    if images is not None:
        if len(images)!=len(files):raise ValueError("사진 수 불일치")
        if not text_card:unique([p for k,p in enumerate(images) if k not in plain_cards])
    # 글만 있는 카드는 단색 바탕이 정상이라 '한 가지 색' 품질 검사를 하지 않는다.
    unique(files,plain=text_card,skip=plain_cards)
    frames=[]
    for f in files:
        with Image.open(f) as im:
            if im.size!=(1080,1350):raise ValueError("캐러셀 크기 오류")
            frames.append(im.convert('RGB'))
    sheet=folder/'전체_미리보기_시트.jpg'
    build_contact_sheet(frames).save(sheet,quality=95)
    def hashes():return {p.name:digest(p) for p in [*files,sheet]}
    snapshot=hashes()
    prompt=dict(task="AI 최종 화면 확인. 시트 전체를 직접 열고 순서·연결·인과·계정 주제, 표지 세 줄을 이은 자연스러운 한 문장, 흔한 문구와 정답 노출 없음, 핵심 뒤쪽 1/3 공개, 본문 한두 줄, 사진과 장면 일치, 중복·잘림·겹침·계정 이름표 없음을 확인."+(f" 단, 이 캐러셀은 칼카피 템플릿이라 모든 장 왼쪽 위의 내 계정 이름표 '{label}'는 정상 디자인이므로 문제로 보지 않는다(다른 계정 이름·로고는 여전히 보류)." if label else "")+(" 이 캐러셀은 사진 없이 단색 바탕에 글만 있는 '글 카드' 디자인이므로 사진이 없는 것은 정상이다. 사진 관련 항목은 보지 말고 글이 잘리거나 겹치지 않고 읽히는지와 내용 흐름만 확인한다. photos는 빈 배열." if text_card else "")+(f" {', '.join(str(k+1) for k in plain_cards)}번 장은 맞는 실제 사진을 찾지 못해 사진 없이 글만 넣은 장이다. 사진이 없는 것은 정상으로 보고, 그 장의 글이 잘 읽히는지만 확인한다. 이 장 번호는 photos에 넣지 않는다." if plain_cards else "")+(" 이 캐러셀은 노래 모음(플레이리스트)이다. 표지 다음부터 한 장에 한 곡(첫 줄 곡 제목, 둘째 줄 소개)이 정상 구성이며, '핵심 뒤쪽 1/3 공개'와 문장 잇기 규칙은 적용하지 않는다. 같은 곡이 두 번 나오거나 곡 제목이 잘리면 보류." if rows and rows[0].get("playlist") else "")+" 읽지 못하면 inspected=false. 내용·배치 오류는 보류. 사진만 교체해 해결 가능한 경우에만 photos_only=true와 photos에 해당 장 번호(1부터)와 구체적 이유를 기입. 통과 시 photos는 빈 배열. 대본 수정 금지.",
        account_topic=topic,script=texts,reveal_start=len(texts)*2//3+1,
        schema=dict(inspected=False,passed=False,reason="",photos_only=False,photos=[dict(number=1,reason="")]))
    from core import subject_check
    proof=[]
    if rows:
        subject_check.validate(rows)
        proof=subject_check.references(rows)
        prompt["sources"]=proof
        prompt["task"]+=" 제목이 약속한 답을 본문이 실제로 제시하는지, 주인공·행사와 모든 장이 이어지는지 장별 출처와 출력 시트 양쪽을 대조한다. 근거 없는 인물·무관한 배경이나 다른 공연은 photos에 표시. 내용 미완성은 complete=false, 절대 통과 금지. 장마다 확인된 경우에만 checked에 해당 장 번호를 넣는다."
        prompt["schema"].update(complete=False,checked=[])
    result=review(folder,'carousel_final',prompt,[sheet])
    record=dict(result=result,hashes=snapshot,script_sha256=hashlib.sha256(json.dumps(texts,ensure_ascii=False).encode()).hexdigest())
    dump(folder/f'review_{uuid.uuid4().hex}.json',record)
    if hashes()!=snapshot:raise ValueError("최종 검수 중 카드가 변경되었습니다.")
    reason=str(result.get("reason") or "").strip()
    errors=result.get("photos")
    if plain_cards and isinstance(errors,list):
        # 사진 없이 만든 글 카드 장은 사진 교체 대상이 아니다.
        errors=[x for x in errors if not (isinstance(x,dict) and type(x.get("number"))==int and x["number"]-1 in plain_cards)]
        if not errors and result.get("photos_only") is True and result.get("passed") is False:
            result=dict(result,passed=True,photos_only=False,photos=[])
    if result.get('inspected') is not True or not reason or not isinstance(errors,list):
        raise ValueError("전체 시트 확인 근거가 부족합니다. "+reason)
    if result.get("passed") is False and result.get("photos_only") is True and errors:
        issues={}
        for x in errors:
            n=x.get("number") if isinstance(x,dict) else None
            if type(n)!=int or not 1<=n<=len(files) or not str(x.get("reason") or "").strip():
                raise ValueError("사진 재검수 대상이 불분명합니다.")
            issues[n-1]=x["reason"]
        raise RejectedPhotos(issues)
    if result.get("passed") is not True or errors or result.get("photos_only") is not False:
        raise ValueError("전체 시트 확인 필요 · "+reason)
    if rows:
        checked=result.get("checked")
        if result.get("complete") is not True or not isinstance(checked,list) or any(type(x)!=int for x in checked) or sorted(checked)!=list(range(1,len(files)+1)):
            raise ValueError("내용 누락 또는 전체 장 대조 미완료 · "+reason)
        subject_check.validate(rows)
    dump(folder/'carousel_final.json',dict(result,hashes=snapshot,sources_sha256=subject_check.digest(proof),script_sha256=record['script_sha256']))


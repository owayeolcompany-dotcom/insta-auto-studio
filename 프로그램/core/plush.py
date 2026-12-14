"""Fixed plush cast references for the scene editor and automatic packs."""
import app_paths
from functools import lru_cache
import hashlib

SETS={'':(), 'cast:O':('otter',), 'cast:OH':('otter','hamster'),
      'cast:OB':('otter','bear'), 'cast:OHB':('otter','hamster','bear')}
OPTIONS=dict(zip(SETS,('일반 제작','수달 단독','수달 + 햄스터','수달 + 곰','수달 + 두 친구')))
ROOT=app_paths.ASSETS_DIR/'cast'
if (ROOT/'doll.png').is_file():
    SETS['cast:D']=('doll',)
    OPTIONS['cast:D']='직장인 패션 인형'
DETAILS={'otter':'주인공 수달 · 반쯤 감긴 눈, 크림색 주둥이, 청록 니트 카디건, 긴 꼬리',
         'hamster':'친구 햄스터 · 볼이 큰 금빛 털, 주황 멜빵바지',
         'bear':'친구 곰 · 큰 갈색 몸, 노란 니트와 사과 장식'}
def names(key):
    if key not in SETS:raise ValueError('캐릭터 조합을 다시 선택하세요.')
    return SETS[key]
def refs(key):
    paths=[ROOT/(s+'.png') for s in names(key)]
    for path in paths:
        if not path.is_file() or ',' in str(path):
            raise ValueError('캐릭터 기준 이미지 경로 확인 필요 · '+str(path))
    return paths
def brief(key):
    if key=='cast:D':return '\n실사풍 회사 디오라마 속 성인 여성 직장인 패션 인형 한 명. 기준 이미지의 갈색 단발, 네이비 정장, 흰 셔츠, 은색 귀걸이, 섬세한 관절과 얼굴을 고정하고 자세와 표정, 소품은 장면에 맞춘다. 동물 등장 금지.'
    if not key:return ''
    return '\n봉제 인형 상황극. 수달이 주인공이며 친구는 조연이다. 이 장면에는 다음 배역만 각각 하나씩 등장한다. '+ ' / '.join(DETAILS[s] for s in names(key))+' . 실사 봉제 인형의 질감, 얼굴, 색, 옷을 유지하고 행동과 표정만 대본에 맞춘다. 실제 인물로 대체하지 않는다.'
@lru_cache(maxsize=16)
def filehash(path,size,mtime):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def stamp(key):
    values=[key]
    for path in refs(key):
        st=path.stat()
        values.append(filehash(path,st.st_size,st.st_mtime_ns))
    return values
def draft_notes(keys):
    return '' if not any(keys) else '\n장면별 출연 구성. 캐릭터 장면에서 person은 비워 두세요. 실존 인물이 필수면 보류하세요.'+''.join(f'\n{n}번 '+brief(k) for n,k in enumerate(keys,1) if k)
def add_options(combo):
    for key,label in OPTIONS.items():combo.addItem(label,key)



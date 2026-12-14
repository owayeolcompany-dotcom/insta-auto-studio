"""로컬 검사만 수행한다. --images는 사용자 지정 01.jpg ~ 12.jpg 폴더."""
import json, sys, tempfile, argparse
from pathlib import Path
from copy import deepcopy
here = Path(__file__).resolve().parent
app = here.parent / "프로그램"
sys.path.insert(0, str(app))
from PIL import Image
from core import carousel_policy, card_check, commands_builtin

parser = argparse.ArgumentParser()
parser.add_argument('--images', type=Path)
args = parser.parse_args()
for folder in [app, app/'core', app/'ui', here.parent/'배포']:
    for p in folder.glob('*.py'):
        compile(p.read_bytes(), p.name, 'exec')
print('PASS  파이썬 소스 컴파일')
cmds = commands_builtin.get_builtin_commands()
if [c['id'] for c in cmds] != [f'{n:02}' for n in range(1,9)]:
    raise ValueError('명령 번호 불일치')
print('PASS  명령 01~08 로드')
print('내장·외부 명령 본문 일치',sum(c['content'].strip()==b.content.strip() for c,b in zip(cmds,commands_builtin.BUILTIN_COMMANDS)),'/ 8')
rows = json.loads((here/'example.json').read_text('utf8'))
groups = carousel_policy.blocks(rows,12)
print('PASS  고용보험 12장 형식 검사, 문장 묶음', len(groups))
def reject(fn,kind,word):
    try: fn()
    except kind as err:
        if word not in str(err):raise
        print('PASS  의도한 오류 차단 →',str(err))
    else:raise RuntimeError('잘못된 입력이 통과됨')
bad = deepcopy(rows)
bad[0]['text']=bad[0]['text'].replace(chr(10),' ')
reject(lambda:carousel_policy.blocks(bad,12),ValueError,'1장')
with tempfile.TemporaryDirectory() as td:
    img=Path(td)/'test.png'
    Image.new('RGB',(108,135)).save(img)
    print('저해상도 검사 →',card_check.quality(img))
    if '해상도' not in card_check.quality(img):raise ValueError('해상도 감지 실패')
    im=Image.new('L',(540,675))
    im.putdata([(i%540//24+i//540//24)%2*255 for i in range(540*675)])
    im.save(img)
    card_check.unique([img])
    reject(lambda:card_check.unique([img,img]),card_check.RejectedPhotos,'같은 원본')
if args.images:
    files=[args.images/f'{i:02}.jpg' for i in range(1,13)]
    card_check.unique(files)
    for f in files:
        with Image.open(f) as im:
            im.load()
            if im.size!=(1080,1350):raise ValueError(f.name)
    print('PASS  외부 완성 JPG 12장 디코딩, 1080×1350, 윤곽 및 유사 중복 검사')
print('END  내용 정확성, 인물, UI, 게시, 외부 AI는 검사 범위 밖')


"""Explicit, local WebDriverAgent controls. No phone commands from the QR web server."""
import http.client
import ipaddress
import json
import random
import re
import threading
import time
from xml.etree import ElementTree

SERIAL="iPhone-WDA"
BUNDLE="com.burbn.instagram"
lock=threading.Lock()

_selected=("127.0.0.1",None)

def validate_host(value):
    try:
        addr=ipaddress.IPv4Address(value.strip())
        if str(addr)=="127.0.0.1" or any(addr in ipaddress.ip_network(net) for net in ("192.168.0.0/16","172.16.0.0/12","10.0.0.0/8")):
            return str(addr)
    except ValueError:pass
    raise ValueError("아이폰의 사설 IPv4 주소 또는 127.0.0.1을 입력하세요.")

def current_host():return _selected[0]

def select_host(host,uid):
    global _selected
    _selected=(validate_host(host),uid)

class IOS:
    def __init__(self):
        self.host,self.uid=_selected

    def verify_target(self):
        if (self.host,self.uid)!=_selected:raise RuntimeError("기기가 변경됐습니다. 제어 창을 다시 여세요.")
        if self.uid and self.request("/wda/device/info")["value"].get("uuid")!=self.uid:
            raise RuntimeError("선택한 아이폰과 응답 기기가 다릅니다. 연결 마법사에서 다시 확인하세요.")

    def request(self,path,data=None):
        conn=http.client.HTTPConnection(self.host,8100,timeout=10)
        try:
            conn.request("GET" if data is None else "POST",path,None if data is None else json.dumps(data).encode(),{"Content-Type":"application/json"})
            res=conn.getresponse()
            result=json.loads(res.read())
            if res.status!=200 or not isinstance(result,dict) or isinstance(result.get("value"),dict) and result["value"].get("error"):
                raise RuntimeError("iPhone 명령에 실패했습니다. 휴대폰 화면에서 처리 여부를 확인하세요.")
            return result
        except (OSError,ValueError,http.client.HTTPException) as e:
            raise RuntimeError("iPhone 제어 연결을 확인하세요. Mac에서 WebDriverAgent를 실행하고 연결 마법사에서 아이폰 주소를 확인하세요.") from e
        finally:conn.close()

    def check(self):
        info=self.request("/wda/device/info")["value"]
        return info.get("name") or info.get("model") or "iPhone"

    def connect(self):
        self.verify_target()
        res=self.request("/session",{"capabilities":{"alwaysMatch":{},"firstMatch":[{}]}})
        sid=res.get("sessionId") or (res.get("value") or {}).get("sessionId")
        if not sid or not re.fullmatch(r"[a-zA-Z0-9-]+",sid):raise RuntimeError("iPhone 제어 세션을 시작할 수 없습니다.")
        self.base="/session/"+sid
        self.call("/wda/apps/launch",{"bundleId":BUNDLE,"shouldTerminateApp":False})
        self.guard()

    def call(self,path,data=None):return self.request(self.base+path,data)["value"]

    def guard(self):
        self.verify_target()
        if self.call("/wda/activeAppInfo").get("bundleId")!=BUNDLE:
            raise RuntimeError("인스타그램 화면이 아니어서 중단했습니다.")

    def find(self,labels,kind="Button",optional=False):
        self.guard()
        names=" OR ".join("(label == '"+x+"' OR name == '"+x+"')" for x in labels)
        pred=f"type == 'XCUIElementType{kind}' AND visible == 1 AND enabled == 1"
        if names:pred+=f" AND ({names})"
        items=self.call("/elements",{"using":"predicate string","value":pred})
        if len(items)!=1:
            if optional:return None
            raise RuntimeError("화면에서 버튼을 하나로 특정할 수 없습니다. 휴대폰에서 확인하세요. "+"/".join(labels))
        elem=items[0]
        return elem.get("ELEMENT") or elem["element-6066-11e4-a52e-4f735466cecf"]

    def press(self,labels,optional=False):
        eid=self.find(labels,optional=optional)
        if not eid:return False
        self.guard()
        self.call("/element/"+eid+"/click",{})
        return True

    def caption(self,text):
        eid=self.find([],"TextView")
        url="/element/"+eid
        if self.call(url+"/attribute/value") not in (None,"","문구 입력...","Write a caption..."):
            raise RuntimeError("기존 문구를 보호하기 위해 입력을 멈췄습니다.")
        self.guard()
        self.call(url+"/click",{})
        self.call(url+"/value",{"value":list(text)})

    def swipe(self):
        size=self.call("/window/size")
        w,h=int(size["width"]),int(size["height"])
        def move(p,d):
            return dict(type="pointerMove",duration=d,x=w//2,y=int(h*p),origin="viewport")
        self.guard()
        self.call("/actions",{"actions":[dict(type="pointer",id="finger",parameters={"pointerType":"touch"},
            actions=[move(.72,0),dict(type="pointerDown",button=0),move(.24,420),dict(type="pointerUp",button=0)])]})

def browse(worker):
    from core.cookie_worker import is_post_matching_category
    cfg=worker.cfg
    worker.phase_signal.emit(0,"iPhone 제어 연결 확인")
    phone=IOS()
    if not cfg.dry_run:
        worker.log_signal.emit(str(phone.check()))
        worker.phase_signal.emit(1,"Instagram 실행")
        phone.connect()
        if not worker._sleep_interruptible(1.5):return
        phone.press(["릴스","Reels","릴스 탭","Reels tab"])
    worker.phase_signal.emit(2,"iPhone 릴스 탐색")
    total=cfg.duration_minutes*60
    start=time.monotonic()
    likes=saves=skipped=0
    for i in range(6 if cfg.dry_run else max(1,total)):
        elapsed=int(time.monotonic()-start)
        if elapsed>=total or worker._stop_event.is_set():break
        worker.progress_signal.emit(i*total//6 if cfg.dry_run else elapsed,total)
        if not worker._sleep_interruptible(min(6,total-elapsed)):break
        if cfg.dry_run:continue
        phone.guard()
        tree=ElementTree.fromstring(phone.call("/source"))
        text=" ".join(n.get("label","") for n in tree.iter() if n.get("visible")=="true" and n.get("type")=="XCUIElementTypeStaticText")
        ok,_=is_post_matching_category(text,cfg.category_key,cfg.category_keywords)
        if ok and text.strip():
            if likes<cfg.target_likes and random.random()<cfg.like_probability and not worker._stop_event.is_set():
                likes+=int(phone.press(["좋아요","Like"],True))
            if saves<cfg.target_saves and not worker._stop_event.is_set():
                saves+=int(phone.press(["저장","Save"],True))
        else:skipped+=1
        worker.stats_signal.emit(likes,cfg.target_likes,saves,cfg.target_saves,skipped)
        if worker._stop_event.is_set():break
        phone.swipe()
    if not worker._stop_event.is_set():worker.progress_signal.emit(total,total)


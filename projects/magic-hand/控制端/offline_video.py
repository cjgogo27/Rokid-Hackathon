"""Read completed AR recordings on the PC only after an explicit glasses request."""
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import cv2
import mediapipe as mp

from controller_auth import controller_key, issue_device_token
from server import classify, REPLY
from http.client import HTTPConnection
from round_recorder import RoundRecorder

ROOT = Path(__file__).resolve().parent
INBOX = ROOT.parent / '待处理录屏'
JOBS = ROOT.parent / '.runtime' / '录屏结果'
MODES = ('sop', 'rps', 'follow')
LOCK = threading.RLock()
PROCESS = threading.Semaphore(1)
ACTIVE = {}


def movies():
    result = []
    for path in INBOX.iterdir():
        if not path.is_file() or path.suffix.lower() != '.mp4' or path.is_symlink(): continue
        stat = path.stat()
        if not stat.st_size: continue
        key = hashlib.sha256(f'{path.name}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()[:24]
        result.append((stat.st_mtime_ns, key, path))
    return sorted(result, reverse=True)


def closed_mp4(path):
    # A complete moov and mdat must fit inside the finalized MP4.
    size = path.stat().st_size
    with path.open('rb') as f:
        seen = set(); pos = 0
        while pos+8 <= size:
            f.seek(pos); head=f.read(8); n=int.from_bytes(head[:4],'big'); tag=head[4:8]; header=8
            if n==1: n=int.from_bytes(f.read(8),'big'); header=16
            if n==0: n=size-pos
            if n<header or pos+n>size: return False
            seen.add(tag); pos+=n
        return pos==size and {b'moov',b'mdat'} <= seen


def extract(path, mode, job):
    seed = path.stat()
    if not closed_mp4(path): raise ValueError('视频尚未复制完整，或 MP4 容器不可读。')
    capture=cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened(): raise ValueError('无法解码这个 MP4。')
        fps=capture.get(cv2.CAP_PROP_FPS); count=capture.get(cv2.CAP_PROP_FRAME_COUNT)
        if not (math.isfinite(fps) and math.isfinite(count) and fps>0 and count>=1): raise ValueError('MP4 缺少有效时长。')
        frames=int(count); duration=frames/fps
        limit=48 if mode=='sop' else 240
        samples=max(1,min(frames,limit,math.ceil(duration*(1.5 if mode=='sop' else 4))))
        indices=sorted({round(i*(frames-1)/max(1,samples-1)) for i in range(samples)})
        folder=JOBS/job; folder.mkdir(exist_ok=True,parents=True)
        detector=None
        if mode!='sop':
            opts=mp.tasks.vision.HandLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_buffer=(ROOT/'hand_landmarker.task').read_bytes()),num_hands=2)
            detector=mp.tasks.vision.HandLandmarker.create_from_options(opts)
        results=[]; last_gesture=None; streak=0; last_emitted=None; missing=0; decoded=0
        try:
            for index in indices:
                capture.set(cv2.CAP_PROP_POS_FRAMES,index)
                ok,image=capture.read()
                if not ok: continue
                decoded+=1
                height,width=image.shape[:2]; ms=round(index*1000/fps)
                scale=min(1.,640/max(width,height)); image=cv2.resize(image,(max(1,round(width*scale)),max(1,round(height*scale)))) if scale<1 else image
                ok,jpg=cv2.imencode('.jpg',image,[cv2.IMWRITE_JPEG_QUALITY,80])
                if not ok: continue
                if mode=='sop':
                    n=len(results);(folder/f'{n}.jpg').write_bytes(jpg.tobytes());results.append({'frame':n,'ms':ms});continue
                h,w=image.shape[:2]
                found=detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(image,cv2.COLOR_BGR2RGB))).hand_landmarks
                gesture=classify(found[0],w,h) if len(found)==1 else None
                if mode=='rps':
                    if gesture is None:
                        missing+=1;streak=0;last_gesture=None
                        if missing>=2:last_emitted=None
                        continue
                    missing=0;streak=streak+1 if gesture==last_gesture else 1;last_gesture=gesture
                    if streak<2 or last_emitted==gesture:continue
                    last_emitted=gesture
                elif len(found)!=1:continue
                n=len(results);(folder/f'{n}.jpg').write_bytes(jpg.tobytes())
                row={'frame':n,'ms':ms,'gesture':gesture,'reply':REPLY.get(gesture),'points':[[round(p.x,4),round(p.y,4)] for p in found[0]]}
                results.append(row)
        finally:
            if detector: detector.close()
        if not decoded:raise ValueError('视频没有可解码的帧。')
        stat=path.stat()
        if (seed.st_size,seed.st_mtime_ns)!=(stat.st_size,stat.st_mtime_ns): raise ValueError('文件仍在复制，请稍后重试。')
        return dict(state='done',job=job,mode=mode,name=path.name,duration=round(duration,2),frames=results)
    finally:capture.release()


def worker(path,mode,job):
    with PROCESS:
        try:
            data=extract(path,mode,job)
            temp=JOBS/job/'result.tmp';temp.write_text(json.dumps(data,ensure_ascii=False),encoding='utf8');temp.replace(JOBS/job/'result.json')
        except Exception as e:
            with LOCK: ACTIVE[job]={'state':'error','error':str(e)[:160]}
        else:
            with LOCK: ACTIVE.pop(job,None)


def state(job):
    file=JOBS/job/'result.json'
    if file.is_file():return json.loads(file.read_text(encoding='utf8'))
    with LOCK:return ACTIVE.get(job,{'state':'missing'})


def process_round(path,mode,job):
    with LOCK:
        ACTIVE[job]={'state':'processing'}
    threading.Thread(target=worker,args=(path,mode,job),daemon=True).start()


def start(video,mode):
    row=next((r for r in movies() if r[1]==video),None)
    if not row:return 404,{'error':'所选 MP4 已被移动或发生变化，请重新选择。'}
    job=video+'-'+mode
    with LOCK:
        known=state(job)
        if known.get('state') not in ('missing','error'):return 200,{'job':job}
        ACTIVE[job]={'state':'processing'}
        threading.Thread(target=worker,args=(row[2],mode,job),daemon=True).start()
    return 200,{'job':job}


def drive(job,n,session,stop=False):
    data=state(job);rows=data.get('frames',[])
    if data.get('mode') not in ('rps','follow') or not 0<=n<len(rows):return 400,{'error':'本轮没有可执行的手势'}
    path='/v1/stop' if stop else ('/v1/frame' if data['mode']=='rps' else '/v1/follow')
    jpg=b'' if stop else (JOBS/job/f'{n}.jpg').read_bytes()
    conn=HTTPConnection('127.0.0.1',8765,timeout=10)
    try:
        conn.request('POST',path,jpg,{'Authorization':'Bearer '+DEVICE,'X-RPS-Session':session,'Content-Type':'image/jpeg'})
        response=conn.getresponse();return response.status,json.loads(response.read(65536))
    finally:conn.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def reply(self,status,data,mime='application/json; charset=utf-8'):
        out=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Cache-Control','no-store')
        self.send_header('Access-Control-Allow-Origin','*');self.send_header('Access-Control-Allow-Headers','Authorization,Content-Type');self.send_header('Access-Control-Allow-Methods','GET,POST,OPTIONS');self.send_header('Content-Length',str(len(out)));self.end_headers()
        if out:self.wfile.write(out)
    def do_OPTIONS(self):self.reply(204,b'')
    def do_GET(self):
        if self.path=='/offline/health':return self.reply(200,{'service':'dexh13-finalized-mp4-v1','continuousAR':True})
        if not self.authorized():return self.reply(401,{})
        coach=re.fullmatch(r'/round/coach/([0-9a-f]{24})[.]jpg',self.path)
        if coach:
            code,body=self.server.rounds.coach_frame(coach[1])
            return self.reply(code,body,'image/jpeg') if code==200 else self.reply(code,body)
        if self.path=='/offline/files':return self.reply(200,{'files':[{'id':k,'name':p.name} for _,k,p in movies()[:40]]})
        match=re.fullmatch(r'/offline/([0-9a-f]{24}-(?:sop|rps|follow))/(state|[0-9]{1,3}[.]jpg)',self.path)
        if not match:return self.reply(404,{})
        job,what=match.groups()
        if what=='state':return self.reply(200,state(job))
        file=JOBS/job/what
        if not file.is_file():return self.reply(404,{})
        self.reply(200,file.read_bytes(),'image/jpeg')
    def authorized(self):
        return hmac.compare_digest(self.headers.get('Authorization','').encode(),self.server.auth)
    def do_POST(self):
        if not self.authorized():return self.reply(401,{})
        try:
            n=int(self.headers.get('Content-Length','0'))
            if not 0<n<=1024:return self.reply(400,{})
            req=json.loads(self.rfile.read(n))
            if self.path in ('/round/begin','/round/status','/round/finish','/round/cancel') and re.fullmatch('[a-f0-9]{24}',str(req.get('key'))):
                key=req['key'];rec=self.server.rounds
                if self.path=='/round/begin' and req.get('mode') in (*MODES,'coach'):code,data=rec.begin(key,req['mode'])
                elif self.path=='/round/status':code,data=rec.status(key)
                elif self.path in ('/round/finish','/round/cancel'):code,data=rec.end(key,self.path.endswith('/cancel'))
                else:code,data=400,{'error':'模式无效'}
            elif self.path=='/offline/start' and req.get('mode') in MODES and re.fullmatch('[a-f0-9]{24}',str(req.get('video'))):
                code,data=start(req['video'],req['mode'])
            elif self.path in ('/offline/drive','/offline/stop') and re.fullmatch(r'[a-f0-9]{24}-(rps|follow)',str(req.get('job'))) and re.fullmatch(r'of-[a-zA-Z0-9-]{8,70}',str(req.get('session'))) and type(req.get('index')) is int:
                code,data=drive(req['job'],req['index'],req['session'],self.path.endswith('/stop'))
            else:return self.reply(404,{})
            self.reply(code,data)
        except (ValueError,TypeError,AttributeError):self.reply(400,{'error':'请求格式错误'})
        except OSError:self.reply(503,{'error':'控制端暂时不可用'})


if __name__=='__main__':
    INBOX.mkdir(exist_ok=True);JOBS.mkdir(exist_ok=True,parents=True)
    key=controller_key().encode();DEVICE=issue_device_token(key)
    with ThreadingHTTPServer(('127.0.0.1',8783),Handler) as srv:
        srv.rounds=RoundRecorder(JOBS.parent/'现场演示',process_round,int(os.environ.get('ROKID_PC_CAMERA','1')))
        srv.auth=('Bearer '+hmac.new(key,b'dexh13/contest/v1',hashlib.sha256).hexdigest()).encode()
        print('Continuous AR mode ready; PC camera opens only on begin',flush=True)
        srv.serve_forever()


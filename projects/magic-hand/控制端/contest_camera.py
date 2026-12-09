"""Competition hand input: the PC camera stays local; glasses receive only a hand drawing."""
import argparse
import base64
import hmac
import json
import re
import threading
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import cv2
import mediapipe as mp
import numpy as np
from controller_auth import controller_key, issue_device_token

ROOT = Path(__file__).resolve().parent
EDGES = ((0,1,2,3,4),(0,5,6,7,8),(5,9,10,11,12),(9,13,14,15,16),(13,17,18,19,20),(17,0))


def outline(points, width, height):
    xy = np.array([(p.x*width, p.y*height) for p in points])
    if not np.isfinite(xy).all(): return None
    origin = xy.min(axis=0); span = xy.max(axis=0)-origin
    scale = min(172/max(1,span[0]),128/max(1,span[1]))
    uv = ((xy-origin)*scale + (np.array([192,148])-span*scale)/2).astype(int)
    canvas = np.zeros((148,192),dtype=np.uint8)
    for chain in EDGES:
        for a,b in zip(chain,chain[1:]): cv2.line(canvas,tuple(uv[a]),tuple(uv[b]),220,2,cv2.LINE_AA)
    for point in uv: cv2.circle(canvas,tuple(point),3,255,-1,cv2.LINE_AA)
    ok,img = cv2.imencode('.jpg',canvas,[cv2.IMWRITE_JPEG_QUALITY,72])
    return 'data:image/jpeg;base64,'+base64.b64encode(img).decode('ascii') if ok else None


def controller(path, sid, jpeg=b''):
    conn=HTTPConnection('127.0.0.1',8765,timeout=5)
    try:
        conn.request('POST',path,jpeg,{'Authorization':'Bearer '+DEVICE,'X-RPS-Session':sid,'Content-Type':'image/jpeg'})
        response=conn.getresponse(); return response.status,json.loads(response.read(64*1024))
    finally: conn.close()


class Capture:
    def __init__(self, index, detector):
        self.index=index; self.detector=detector; self.lock=threading.RLock(); self.cap=None
        self.sid=None; self.mode=None; self.last=0; self.ended={}

    def close(self):
        sid=self.sid; self.sid=None; self.mode=None
        if self.cap is not None: self.cap.release(); self.cap=None
        if sid:
            self.ended[sid]=time.monotonic()+45
            try: controller('/v1/stop',sid)
            except (OSError,ValueError): pass

    def expire(self):
        with self.lock:
            now=time.monotonic()
            self.ended={s:t for s,t in self.ended.items() if t>now}
            if self.sid and now-self.last>8: self.close()

    def request(self, mode, sid):
        with self.lock:
            self.expire()
            if mode=='stop':
                self.ended[sid]=time.monotonic()+45
                if sid==self.sid: self.close()
                return 200,{'status':'stopped'}
            if sid in self.ended: return 409,{'error':'本轮已经结束'}
            if self.sid and (self.sid!=sid or self.mode!=mode): return 409,{'error':'另一个会话正在使用电脑摄像头'}
            if not self.sid:
                self.cap=cv2.VideoCapture(self.index,cv2.CAP_DSHOW)
                if not self.cap.isOpened():
                    self.close(); return 503,{'error':'电脑摄像头未就绪，请检查摄像头或关闭占用它的软件'}
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH,640); self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
                self.sid=sid; self.mode=mode
            self.last=time.monotonic()
            ok,frame=self.cap.read()
            if not ok or frame is None:
                self.close(); return 503,{'error':'电脑摄像头没有返回画面'}
            ok,jpeg=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,78])
            if not ok: self.close(); return 503,{'error':'电脑取帧失败'}
            code,result=controller('/v1/frame' if mode=='rps' else '/v1/follow',sid,jpeg.tobytes())
            if code!=200: self.close(); return code,{'error':result.get('error','控制端未就绪')}
            rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)
            hands=self.detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=rgb)).hand_landmarks
            if len(hands)==1: result['picture']=outline(hands[0],frame.shape[1],frame.shape[0])
            self.last=time.monotonic()
            return 200,result


class Server(ThreadingHTTPServer):
    daemon_threads=True
    def service_actions(self): self.capture.expire()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send_result(self,code,result=None):
        data=json.dumps(result,ensure_ascii=False).encode() if result is not None else b''
        self.send_response(code); self.send_header('Cache-Control','no-store')
        self.send_header('Access-Control-Allow-Origin','*'); self.send_header('Access-Control-Allow-Methods','GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type, X-RPS-Session')
        self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Content-Length',str(len(data))); self.end_headers()
        if data: self.wfile.write(data)
    def do_GET(self):
        if self.path=='/contest/health': return self.send_result(200,{'service':'dexh13-contest-v1'})
        self.send_result(404,{})
    def do_OPTIONS(self): self.send_result(204 if self.path in ('/contest/rps','/contest/follow','/contest/stop','/contest/health') else 404)
    def do_POST(self):
        if self.path not in ('/contest/rps','/contest/follow','/contest/stop'): return self.send_result(404,{})
        if not hmac.compare_digest(self.headers.get('Authorization','').encode(),self.server.auth): return self.send_result(401,{})
        sid=self.headers.get('X-RPS-Session','')
        if not re.fullmatch(r'ct-[A-Za-z0-9-]{8,64}',sid) or self.headers.get('Content-Length','0')!='0': return self.send_result(400,{})
        try: code,data=self.server.capture.request(self.path.rsplit('/',1)[1],sid)
        except Exception as err:
            print(type(err).__name__,flush=True)
            with self.server.capture.lock:
                if self.server.capture.sid==sid: self.server.capture.close()
            code,data=503,{'error':'电脑摄像头或灵巧手控制端暂不可用'}
        self.send_result(code,data)


if __name__=='__main__':
    parser=argparse.ArgumentParser(); parser.add_argument('--camera',type=int,default=1); args=parser.parse_args()
    import hashlib
    key=controller_key().encode(); DEVICE=issue_device_token(key)
    options=mp.tasks.vision.HandLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_buffer=(ROOT/'hand_landmarker.task').read_bytes()),num_hands=2)
    with mp.tasks.vision.HandLandmarker.create_from_options(options) as detector, Server(('127.0.0.1',8783),Handler) as server:
        server.capture=Capture(args.camera,detector); server.auth=('Bearer '+hmac.new(key,b'dexh13/contest/v1',hashlib.sha256).hexdigest()).encode()
        print('Contest ready at 127.0.0.1:8783',flush=True)
        try: server.serve_forever()
        finally: server.capture.close()

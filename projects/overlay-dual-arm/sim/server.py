"""Local HTTP bridge between the glasses and an isolated MuJoCo process."""
import argparse
import re
import hmac
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import secrets
import threading
import time

import numpy as np
from PIL import Image, UnidentifiedImageError

from tags import Calibration, Tracker
from stack_order import StackOrder
from simulate import simulate
from follow import RecordedPath
from live_frames import LiveFrames

LOCK = threading.RLock()
LIVE_READY=threading.Condition(LOCK)
SIM_SLOT = threading.Lock()
RUNS = {}
MAX_JPEG = 1024 * 1024


class Session:
    def __init__(self, profile, calibration, settings, quick=False, once=False, physical_colors=False):
        self.seen=time.monotonic()
        self.state='watch'
        self.profile=profile
        self.config=settings
        self.calibration=calibration
        self.once=once
        self.physical_colors=physical_colors
        self.source=''
        self.quick=StackOrder(settings) if quick or once else None
        self.setup=Calibration() if calibration is None and not (quick or once) else None
        self.hint='慢慢移动视角以标定桌面板' if self.setup else '让桌面板和两个方块入镜'
        self.watcher=Tracker(calibration,settings) if calibration is not None and not quick else None
        if quick or once:
            self.hint='开始操作，完成后看向方块'
        self.record=None
        self.capture_time=None
        self.seq=0
        self.top=None
        self.top_id=None
        self.metrics={}
        self.frame=b''
        self.phase='observe'
        self.error=''
        self.cancel=False
        self.desk_input=None
        self.desk_start=time.time()
        self.desk_top=None
        self.order_source=''
        self.live=False
        self.live_count=0

    def summary(self):
        return dict(state=self.state, hint=self.hint, top=self.top, phase=self.phase, calibrating=self.setup is not None,
                    metrics=self.metrics, error=self.error, seq=self.seq, source=self.source, order_source=self.order_source)

    def color(self, tag):
        return 'blue' if tag==(40 if self.physical_colors else 41) else 'yellow'

    def poll_desk(self, directory):
        if self.state!='watch':return
        try:
            event=json.loads(self.desk_input.read_text(encoding='utf8'))
            stamp=float(event['time'])
            if not self.desk_start<=stamp<=time.time() or time.time()-stamp>3:raise ValueError()
            self.hint='操作完成后，让方块侧面朝向电脑'
            if event.get('top') in (40,41) and event['since']>=self.desk_start:
                self.desk_top=event['top']
                self.finish(directory)
        except (OSError,ValueError,KeyError,TypeError):
            self.hint='完成后按「停止并生成」'

    def finish(self, directory, tag=None, default_tag=None):
        if self.state not in ('watch','choose'):
            return
        if self.watcher and self.watcher.moving is not None and self.record is None:
            self.record=self.watcher.record(self.capture_time)
        manual=tag is not None and self.state=='choose'
        if tag is None:
            tag=self.desk_top or self.quick.candidate or (self.record and self.record['top_id'])
        used_default=tag is None and default_tag is not None
        if used_default:
            tag=default_tag
        if tag is None:
            self.state='choose'
            self.hint='本轮采集已结束。选上方块即可生成仿真'
            return
        self.top_id=int(tag)
        self.top=self.color(tag)
        self.order_source='manual' if manual else ('desk' if self.desk_input else 'glasses')
        if used_default:
            self.order_source='default'
        self.source='planned'
        directory.mkdir(parents=True,exist_ok=True)
        if self.record:
            (directory/'demonstration.json').write_text(json.dumps(self.record,indent=2))
            if self.record['top_id']==tag:
                try:
                    RecordedPath(self.record)
                    self.source='measured'
                except ValueError:
                    pass
        self.state,self.phase='sim','queued'
        threading.Thread(target=simulate_job,args=(self,directory),daemon=True).start()


def simulate_job(job, directory):
    def published(count):
        with LIVE_READY:
            job.live_count=count
            LIVE_READY.notify_all()
    def on_frame(phase, image):
        buf=BytesIO()
        image.save(buf,format='JPEG',quality=80)
        with LOCK:
            if job.cancel:
                raise InterruptedError()
            job.phase,job.frame=phase,buf.getvalue()
    try:
        with SIM_SLOT:
            if job.cancel:raise InterruptedError()
            if job.once and job.source=='measured':
                attempt=directory/'measured-attempt'
                try:
                    result=simulate(job.top,attempt,on_frame,job.record,display_stack=True)
                except ValueError:
                    result={'success':False}
                if result['success']:
                    for artifact in attempt.iterdir():artifact.replace(directory/artifact.name)
                    attempt.rmdir()
                else:
                    with LOCK:job.source='planned'
            if not job.once or job.source=='planned':
                if job.live:
                    stream=LiveFrames(directory,published)
                    result=simulate(job.top,directory,on_frame,on_live_frame=stream.add)
                    stream.flush()
                else:
                    result=simulate(job.top,directory,on_frame,None if job.once else job.record)
            if job.once:
                result['trajectory_source']=job.source
                result['top_id']=job.top_id
                result['order_source']=job.order_source
                (directory/'verification.json').write_text(json.dumps(result,indent=2))
        with LOCK:
            job.metrics=result
            job.state='done' if result['success'] else 'failed'
            if job.state=='done':
                saved=directory/'replay-result.tmp'
                saved.write_text(json.dumps(dict(profile=job.profile,state=job.summary()),ensure_ascii=False),encoding='utf8')
                saved.replace(directory/'replay-result.json')
            if not result['success']:job.error='轨迹误差或抓放验收未通过；请缩小绕行幅度并缓慢示范。'
    except InterruptedError:
        with LOCK:job.state='ended'
    except Exception as err:
        print('Simulation error:',repr(err),flush=True)
        with LOCK:job.state,job.error='failed',str(err) if isinstance(err,ValueError) else '仿真中断，请检查电脑端日志并重试。'
    finally:
        with LIVE_READY:
            job.seen=time.monotonic()
            LIVE_READY.notify_all()


class Request(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def log_message(self, fmt, *args):
        pass

    def respond(self, code, value, mime='application/json'):
        if mime=='application/json':
            value=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('Access-Control-Allow-Origin','*')
        self.send_header('Access-Control-Allow-Methods','POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers','Authorization, Content-Type, X-Session, X-Seq, X-Captured-Ms, X-Profile, X-Recalibrate, X-Color-Map')
        self.send_header('Content-Length',str(len(value)))
        self.end_headers()
        if value:self.wfile.write(value)

    def do_OPTIONS(self):
        self.respond(204,b'','text/plain')

    def do_POST(self):
        if not hmac.compare_digest(self.headers.get('Authorization','').encode(),self.server.auth):
            return self.respond(401,{'error':'连接配置已过期'})
        try:
            result=self.route()
        except (ValueError,OSError,UnidentifiedImageError,Image.DecompressionBombError) as err:
            result=(400,{'error':'无效的图像或请求'})
        self.respond(*result)

    def route(self):
        endpoint=self.path
        if endpoint=='/health':return 200,{'service':'ehr21g-tag-path-v1'}
        now=time.monotonic()
        with LOCK:
            if endpoint in ('/start','/start-show','/start-once','/start-metric','/start-recording','/start-live'):
                quick=endpoint=='/start-show'
                desk=endpoint in ('/start-recording','/start-live')
                once=endpoint=='/start-once' or desk
                profile=self.headers.get('X-Profile','')
                if not re.fullmatch('[a-zA-Z0-9_-]{12,64}',profile):return 400,{'error':'请更新标签版眼镜 Agent'}
                profile_file=self.server.profiles/(profile+'.json')
                calibration=None
                if not quick and not desk and profile_file.is_file() and self.headers.get('X-Recalibrate')!='1':
                    calibration=json.loads(profile_file.read_text())
                for k,v in list(RUNS.items()):
                    if v.state!='sim' and now-v.seen>600:del RUNS[k]
                if len(RUNS)>=60:return 429,{'error':'服务繁忙，请稍后重试'}
                key=secrets.token_urlsafe(16)
                legacy_blue40=(once or endpoint=='/start-metric') and self.headers.get('X-Color-Map')!='40-yellow'
                RUNS[key]=Session(profile,calibration,self.server.settings,quick,once,legacy_blue40)
                if desk:
                    RUNS[key].live=endpoint=='/start-live'
                    RUNS[key].desk_input=self.server.results.parent/'.runtime'/'desk-order.json'
                    RUNS[key].hint='开始操作，完成后按「停止并生成」'
                return 200,{'session':key,'calibrating':RUNS[key].setup is not None}
            key=self.headers.get('X-Session','')
            j=RUNS.get(key)
            if j is None and endpoint in ('/resume','/replay') and re.fullmatch(r'[A-Za-z0-9_-]{22}',key):
                directory=self.server.results/key
                saved=directory/'replay-result.json'
                if saved.is_file():
                    item=json.loads(saved.read_text(encoding='utf8'))
                    if self.headers.get('X-Profile','')==item['profile']:
                        return (200,item['state']) if endpoint=='/resume' else (200,(directory/'replay.jpg').read_bytes(),'image/jpeg')
            if j is None:return 404,{'error':'会话已结束'}
            j.seen=now
            if j.live and endpoint.startswith('/live/'):
                batch=endpoint[6:]
                if not re.fullmatch(r'0|[1-9][0-9]{0,4}',batch):return 400,{'error':'无效帧序号'}
                index=int(batch)
                LIVE_READY.wait_for(lambda:index<j.live_count or j.state!='sim',timeout=6)
                if index<j.live_count:
                    return 200,(self.server.results/key/'live'/f'{index}.bin').read_bytes(),'application/octet-stream'
                if j.state in ('failed','ended'):return 409,{'error':j.error or '仿真已结束'}
                return (204 if j.state=='done' else 202),b'','application/octet-stream'
            if endpoint=='/stop':
                if j.state=='done' or (j.once and j.state=='sim'):
                    return 200,{'state':j.state}
                j.cancel=True
                if j.state!='sim':j.state='ended'
                return 200,{'state':'ended'}
            if j.desk_input and endpoint in ('/state','/finish','/finish-auto'):
                j.poll_desk(self.server.results/key)
            if endpoint in ('/state','/resume'):return 200,j.summary()
            if j.desk_input and endpoint=='/finish-auto':
                j.finish(self.server.results/key,default_tag=40)
                return 200,j.summary()
            if j.once and endpoint in ('/finish','/finish-40','/finish-41'):
                tag=None if endpoint=='/finish' else int(endpoint[-2:])
                j.finish(self.server.results/key,tag)
                return 200,j.summary()
            if endpoint=='/preview':
                return (200,j.frame,'image/jpeg') if j.frame else (204,b'','image/jpeg')
            if endpoint=='/replay' and j.state=='done':
                return 200,(self.server.results/key/'replay.jpg').read_bytes(),'image/jpeg'
            if endpoint!='/frame':return 404,{'error':'路径无效'}
            if j.desk_input:return 400,{'error':'比赛录屏模式只接收电脑端的识别结果'}
            if j.state!='watch':return 200,j.summary()
        n=int(self.headers.get('Content-Length','0'))
        if not 0<n<=MAX_JPEG:return 413,{'error':'帧大小无效'}
        b=BytesIO(self.rfile.read(n))
        with Image.open(b) as im:
            if im.format!='JPEG' or max(im.size)>2048:return 400,{'error':'需要 JPEG 帧'}
            pixels=np.asarray(im.convert('RGB'))[:,:,::-1]
        seq=int(self.headers.get('X-Seq','0'))
        with LOCK:
            if j.state=='watch' and seq>j.seq:
                j.seq=seq
                t=float(self.headers.get('X-Captured-Ms','0'))/1000
                if not np.isfinite(t) or t<=0 or (j.capture_time is not None and t<=j.capture_time):
                    return 400,{'error':'摄像头时间戳无效，请重新开始'}
                j.capture_time=t
                if j.quick is not None:
                    j.hint,top=j.quick.observe(pixels,t)
                    if j.once:
                        if j.watcher and j.record is None:
                            try:
                                _,j.record=j.watcher.observe(pixels,t)
                            except ValueError:
                                j.watcher=None
                        if j.record or (top is not None and t-j.quick.seen_at>=.65):
                            j.finish(self.server.results/key,top)
                        elif top is None:
                            j.hint='完成后按「停止并生成」'
                    elif top is not None:
                        j.top=j.color(top)
                        j.state='recognized'
                    return 200,j.summary()
                if j.setup is not None:
                    calibration=j.setup.observe(pixels)
                    j.hint=f'已收集 {len(j.setup.views)} 个视角；请变换距离、向左右倾斜并看清整板'
                    if calibration:
                        dst=self.server.profiles/(j.profile+'.json')
                        temp=dst.with_suffix('.tmp')
                        temp.write_text(json.dumps(calibration))
                        temp.replace(dst)
                        j.setup=None
                        j.watcher=Tracker(calibration,j.config)
                        j.hint='标定完成。请将两块分开放在桌上'
                    return 200,j.summary()
                try:
                    if j.record is None:
                        j.hint,j.record=j.watcher.observe(pixels,t)
                except ValueError as err:
                    j.state,j.error='failed',str(err)
                    return 200,j.summary()
                if j.record:
                    if any(v.state=='sim' for v in RUNS.values()):
                        j.hint='本轮轨迹已保留，等待仿真空闲'
                    else:
                        j.top,j.state=j.color(j.record['top_id']),'sim'
                        j.source='measured'
                        directory=self.server.results/key
                        directory.mkdir(parents=True,exist_ok=True)
                        (directory/'demonstration.json').write_text(json.dumps(j.record,indent=2))
                        print('Measured trajectory; starting simulation:',j.record['top_id'],flush=True)
                        threading.Thread(target=simulate_job,args=(j,self.server.results/key),daemon=True).start()
            return 200,j.summary()


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--port',type=int,default=8772)
    p.add_argument('--results',type=Path,default=Path(__file__).resolve().parent.parent/'runs')
    args=p.parse_args()
    key=Path(__file__).with_name('access.key').read_text().strip()
    if len(key)<30:raise ValueError('Missing simulation access key')
    with ThreadingHTTPServer(('127.0.0.1',args.port),Request) as http:
        http.auth=('Bearer '+key).encode()
        http.results=args.results
        http.profiles=args.results.parent/'camera-profiles'
        http.profiles.mkdir(exist_ok=True,parents=True)
        http.settings=json.loads(Path(__file__).with_name('marker-settings.json').read_text())
        print('EHR21G simulation ready on',args.port,flush=True)
        http.serve_forever()


if __name__=='__main__':main()

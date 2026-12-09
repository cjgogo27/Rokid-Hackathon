"""Capture an independent PC-camera clip. Inference runs only after explicit finish."""
import os
import threading
import time
from pathlib import Path

import cv2


class RoundRecorder:
    def __init__(self, directory, process, camera_index=1, open_camera=None):
        self.directory=Path(directory)
        self.process=process
        self.open_camera=open_camera or (lambda: cv2.VideoCapture(camera_index,cv2.CAP_DSHOW))
        self.lock=threading.RLock()
        self.rounds={}
        self.current=None

    def begin(self,key,mode):
        now=time.monotonic()
        with self.lock:
            for k in list(self.rounds):
                v=self.rounds[k]
                if v['state'] in ('cancelled','failed','finished') and now-v['touch']>1200:
                    del self.rounds[k]
            row=self.rounds.get(key)
            if row and row['mode']!=mode:return 409,{'error':'本轮模式不同，请返回重新开始。'}
            if not row:
                if self.current:return 409,{'error':'电脑摄像头正在用于另一轮演示。'}
                row=dict(key=key,mode=mode,state='opening',touch=now,ready=threading.Event(),done=threading.Event(),stop=threading.Event(),frames=0)
                self.rounds[key]=row;self.current=key
                threading.Thread(target=self._capture,args=(row,),daemon=True).start()
        row['ready'].wait(7)
        return self.status(key)

    def status(self,key):
        with self.lock:
            r=self.rounds.get(key)
            if not r:return 404,{'error':'本轮尚未开始。'}
            r['touch']=time.monotonic()
            if r['state']=='failed':return 503,{'error':r['error']}
            return 200,{'state':r['state'],'frames':r['frames'],'job':key+'-'+(r['mode'] or '')}

    def coach_frame(self,key):
        with self.lock:
            row=self.rounds.get(key)
            if not row or row.get('mode')!='coach' or row['state']!='recording' or not row.get('jpeg'):
                return 409,{'error':'教练取景已结束，请重新开始。'}
            row['touch']=time.monotonic()
            return 200,row['jpeg']

    def end(self,key,cancel=False):
        with self.lock:
            r=self.rounds.get(key)
            if not r:
                if cancel:
                    # Cancellation may arrive before a slow start request.
                    self.rounds[key]=dict(key=key,mode=None,state='cancelled',touch=time.monotonic(),frames=0)
                    return 200,{'state':'cancelled'}
                return 404,{'error':'未找到本轮演示。'}
            if r['state']=='cancelled':return 200,{'state':'cancelled'}
            if r['state'] in ('finished','failed'):return self.status(key)
            if r['state']!='finishing':r['state']='cancelling' if cancel or r['mode']=='coach' else 'finishing'
            r['stop'].set()
        r['done'].wait(4)
        return self.status(key)

    def _capture(self,r):
        key=r['key'];self.directory.mkdir(parents=True,exist_ok=True)
        filename=self.directory/(key+'.mp4'); cap=None;writer=None;err=None
        try:
            cap=self.open_camera()
            if not cap.isOpened():raise ValueError('电脑摄像头未打开，请检查连接和其他占用相机的软件。')
            cap.set(cv2.CAP_PROP_FRAME_WIDTH,640);cap.set(cv2.CAP_PROP_FRAME_HEIGHT,480)
            first=None; fps=8;size=None
            while not r['stop'].is_set():
                ok,frame=cap.read()
                if not ok or frame is None:raise ValueError('电脑摄像头没有返回画面。')
                if r['stop'].is_set():break
                now=time.monotonic()
                if now-r['touch']>40:
                    with self.lock:
                        if r['state']=='recording':r['state']='cancelling'
                    break
                if r['mode']=='coach':
                    ok,jpg=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,78])
                    if not ok:raise ValueError('电脑取景编码失败。')
                    with self.lock:
                        r['jpeg']=jpg.tobytes();r['frames']+=1
                        if r['state']=='opening':r['state']='recording';r['ready'].set()
                    r['stop'].wait(.1)
                    continue
                if writer is None:
                    size=(frame.shape[1],frame.shape[0]);first=now
                    writer=cv2.VideoWriter(str(filename),cv2.VideoWriter_fourcc(*'mp4v'),fps,size)
                    if not writer.isOpened():raise ValueError('电脑无法保存本轮画面。')
                if (frame.shape[1],frame.shape[0])!=size:frame=cv2.resize(frame,size)
                # Preserve elapsed demo time even when the camera delivers a late frame.
                required=int((now-first)*fps)+1
                while r['frames']<required:
                    writer.write(frame);r['frames']+=1
                with self.lock:
                    if r['state']=='opening':r['state']='recording';r['ready'].set()
                r['stop'].wait(max(0,first+r['frames']/fps-time.monotonic()))
        except Exception as e:err=str(e)
        finally:
            if cap is not None:cap.release()
            if writer is not None:writer.release()
        with self.lock:
            try:
                if err:raise ValueError(err)
                if r['state']=='finishing':
                    if r['frames']<1:raise ValueError('本轮尚未取得画面，请重新演示。')
                    self.process(filename,r['mode'],key+'-'+r['mode']);r['state']='finished'
                else:r['state']='cancelled'
            except Exception as e:r.update(state='failed',error=str(e)[:160])
            finally:
                r.pop('jpeg',None)
                if r['state']!='finished':filename.unlink(missing_ok=True)
                r['touch']=time.monotonic();self.current=None;r['ready'].set();r['done'].set()

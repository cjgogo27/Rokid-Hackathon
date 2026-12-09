"""Public-facing intake for DexH13. Only a local desktop click grants motion."""
import hmac
import json
import secrets
import threading
import time
import tkinter as tk
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from controller_auth import controller_key, issue_device_token, valid_device_token


PATHS = {'/v1/status', '/v1/open', '/v1/permit', '/v1/frame', '/v1/follow', '/v1/stop'}
MAX_IMAGE = 1024 * 1024


class SessionGate:
    def __init__(self, forward):
        self.forward = forward
        self.lock = threading.RLock()
        self.session = None

    def end(self):
        with self.lock:
            s, self.session = self.session, None
            if s and s['allowed']:
                try:
                    self.forward('/v1/stop', s['id'], b'')
                except OSError:
                    pass  # Controller also releases on loss of frames.

    def snapshot(self):
        with self.lock:
            if self.session and time.monotonic() >= self.session['expires']:
                self.end()
            return dict(self.session) if self.session else None

    def decide(self, ticket, allow):
        with self.lock:
            s = self.snapshot()
            if not s or not hmac.compare_digest(ticket, s['ticket']):
                return
            if allow:
                self.session.update(allowed=True, expires=time.monotonic()+600)
            else:
                self.end()

    def call(self, path, ticket, data):
        with self.lock:
            s = self.snapshot()
            if path == '/v1/status':
                status, body = self.forward(path, '', b'')
                if status == 200:
                    body['service'] = 'dexh13-local-confirm-v1'
                return status, body
            if path == '/v1/open':
                if s:
                    return 409, {'error':'灵巧手正在等待确认或被使用'}
                if data not in (b'rps', b'follow'):
                    return 400, {'error':'unknown mode'}
                self.session = dict(ticket=secrets.token_urlsafe(32), id=secrets.token_hex(16),
                                    display=secrets.token_hex(3).upper(), mode=data.decode(),
                                    allowed=False, expires=time.monotonic()+75)
                return 200, {k:self.session[k] for k in ('ticket','display')}
            if not s or not ticket or not hmac.compare_digest(s['ticket'], ticket):
                return 403, {'error':'会话未获准或已结束'}
            if path == '/v1/stop':
                self.end()
                return 200, {'status':'stopped'}
            if path == '/v1/permit':
                return 200, {'allowed':s['allowed']}
            expected = '/v1/frame' if s['mode']=='rps' else '/v1/follow'
            if not s['allowed'] or path != expected:
                return 403, {'error':'本机尚未允许本轮动作或模式不符'}
            if not data.startswith(bytes.fromhex('ffd8')):
                return 400, {'error':'需要 JPEG 图像'}
            return self.forward(path, s['id'], data)


class Request(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, value=None):
        body=b'' if value is None else json.dumps(value,ensure_ascii=False).encode('utf8')
        self.send_response(status)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin','*')
        self.send_header('Access-Control-Allow-Methods','POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers','Content-Type, Authorization, X-Hand-Ticket')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.reply(204 if self.path in PATHS else 404)

    def do_POST(self):
        if self.path not in PATHS:
            return self.reply(404, {})
        auth=self.headers.get('Authorization','')
        if not auth.startswith('Bearer ') or not valid_device_token(self.server.key,auth[7:]):
            return self.reply(401, {'error':'invalid device credential'})
        try:
            self.connection.settimeout(12)
            size=int(self.headers.get('Content-Length','0'))
            limit=MAX_IMAGE if self.path in ('/v1/frame','/v1/follow') else 8
            if not 0 <= size <= limit:
                return self.reply(413, {})
            body=self.rfile.read(size)
            if len(body)!=size:
                return self.reply(400,{})
            ticket=self.headers.get('X-Hand-Ticket','')
            if not ticket.isascii() and ticket:
                return self.reply(400,{})
            status,result=self.server.gate.call(self.path,ticket,body)
        except ValueError:
            return self.reply(400,{})
        except OSError:
            return self.reply(503,{'error':'本机真手服务没有响应'})
        self.reply(status,result)


def main():
    key=controller_key().encode()
    internal=issue_device_token(key)
    def forward(path, session, data):
        conn=HTTPConnection('127.0.0.1',8765,timeout=12)
        try:
            conn.request('POST',path,data,headers={'Authorization':'Bearer '+internal,
                         'X-RPS-Session':session,'Content-Type':'image/jpeg'})
            res=conn.getresponse()
            return res.status,json.loads(res.read())
        finally:
            conn.close()

    gate=SessionGate(forward)
    win=tk.Tk()
    win.withdraw()
    win.title('神来一手 · 控制电脑')
    win.resizable(False,False)
    label=tk.Label(win,font=('Microsoft YaHei UI',12),padx=22,pady=14)
    label.pack()
    controls=tk.Frame(win);controls.pack(pady=(0,14))
    shown=None
    def choose(allow):
        if shown:gate.decide(shown[0],allow)
    allow=tk.Button(controls,text='允许本轮操作',command=lambda:choose(True))
    allow.pack(side='left',padx=5)
    stop=tk.Button(controls,text='拒绝',command=lambda:choose(False));stop.pack(side='left',padx=5)
    win.protocol('WM_DELETE_WINDOW',lambda:choose(False))
    def refresh():
        nonlocal shown
        s=gate.snapshot()
        current=(s['ticket'],s['allowed']) if s else None
        if current != shown:
            shown=current
            if not s:
                win.withdraw()
            else:
                mode='猜拳' if s['mode']=='rps' else '动作跟随'
                if s['allowed']:
                    label.config(text=f'{mode} · {s["display"]}\n本轮已允许，随时可以停止。')
                    allow.config(state='disabled');stop.config(text='停止本轮')
                else:
                    label.config(text=f'眼镜请求{mode} · {s["display"]}\n核对镜片上的编号，确认后允许本轮操作。')
                    allow.config(state='normal');stop.config(text='拒绝')
                win.deiconify();win.lift()
        win.after(250,refresh)
    with ThreadingHTTPServer(('127.0.0.1',8766),Request) as srv:
        srv.key=key;srv.gate=gate
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        print('DexH13 local-confirm gateway ready on 127.0.0.1:8766',flush=True)
        refresh()
        try:win.mainloop()
        finally:gate.end();srv.shutdown()


if __name__=='__main__':main()

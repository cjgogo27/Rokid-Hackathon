"""将眼镜已确认的号码发给原配 Android App。仅使用 Python 标准库。"""
import argparse
import json
import re
import secrets
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

# 沿用原项目的三个测试目的号码。客户端只可提交标签。
DESTINATIONS = {
    "110": "19983876606",
    "119": "18728962416",
    "120": "19983876627",
}
COMMAND_TTL = 15
POLL_GRACE = 6
DEDUP_TTL = 300


class PhoneBridge:
    def __init__(self, live=False):
        self.live = live
        self.condition = threading.Condition()
        self.queue = deque()
        self.accepted = {}
        self.waiters = 0
        self.last_poll = float("-inf")

    def submit(self, label, request_id):
        if not isinstance(label, str) or label not in DESTINATIONS:
            return 400, {"error": "unknown label"}
        if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{8,80}", request_id):
            return 400, {"error": "invalid request id"}
        with self.condition:
            now = time.monotonic()
            self.accepted = {k: v for k, v in self.accepted.items() if now - v[0] < DEDUP_TTL}
            receipt = {"ok": True, "id": request_id, "dryRun": not self.live}
            if request_id in self.accepted:
                if self.accepted[request_id][1] != label:
                    return 400, {"error": "id already assigned"}
                return 200, receipt
            if self.waiters == 0 and now - self.last_poll > POLL_GRACE:
                return 409, {"error": "phone is offline"}
            self.accepted[request_id] = (now, label)
            self.queue.append((now, {
                "id": request_id, "label": label, "number": DESTINATIONS[label],
                "dryRun": not self.live, "issuedAt": time.time(),
            }))
            self.condition.notify_all()
            return 200, receipt

    def poll(self, timeout):
        with self.condition:
            deadline = time.monotonic() + min(max(timeout, 0), 25)
            self.waiters += 1
            try:
                while True:
                    now = time.monotonic()
                    while self.queue:
                        issued, cmd = self.queue.popleft()
                        if now - issued <= COMMAND_TTL:
                            return {"command": cmd}
                    if deadline <= now:
                        return {"command": None}
                    self.condition.wait(deadline - now)
            finally:
                self.waiters -= 1
                self.last_poll = time.monotonic()


def handler_for(bridge, pairing):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # HTTP 路径含配对码，不记入普通请求日志。
            pass

        def reply(self, code, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def route(self):
            parsed = urlsplit(self.path)
            prefix = "/pair/" + pairing + "/api/"
            if parsed.path.startswith(prefix):
                return parsed.path[len(prefix):]
            return ""

        def do_GET(self):
            route = self.route()
            if route == "health":
                return self.reply(200, {"ok": True, "dryRun": not bridge.live})
            if route == "phone/poll":
                try:
                    timeout = int(parse_qs(urlsplit(self.path).query).get("timeout", ["20"])[0])
                except ValueError:
                    return self.reply(400, {"error": "timeout"})
                return self.reply(200, bridge.poll(timeout))
            self.reply(404, {"error": "not found"})

        def do_POST(self):
            route = self.route()
            if route not in ("head-call", "phone/ack"):
                return self.reply(404, {"error": "not found"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    return self.reply(400, {"error": "size"})
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("object expected")
            except (ValueError, UnicodeError):
                return self.reply(400, {"error": "invalid JSON"})
            if route == "head-call":
                return self.reply(*bridge.submit(body.get("label"), body.get("requestId")))
            return self.reply(200, {"ok": True})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--live", action="store_true", help="允许向配置的测试号码发起呼叫")
    args = parser.parse_args()
    from pathlib import Path
    state = Path(__file__).resolve().with_name(".pairing")
    try:
        pairing = state.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        pairing = secrets.token_urlsafe(24)
        state.write_text(pairing, encoding="ascii")
    if not re.fullmatch(r"[A-Za-z0-9_-]{24,64}", pairing):
        parser.error("本地 .pairing 格式错误，请恢复原文件或移除它以重新配对")
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(PhoneBridge(args.live), pairing)) as server:
        print("本地服务 http://127.0.0.1:" + str(args.port), flush=True)
        print("配对路径 /pair/" + pairing, flush=True)
        print("当前模式 " + ("测试号码实拨" if args.live else "手机演练"), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

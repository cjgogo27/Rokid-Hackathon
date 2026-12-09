import argparse
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
import os
from pathlib import Path
import re
import sys
import time

from follow import FingerFollower
from controller_auth import controller_key, route_proof, valid_device_token

import cv2
import mediapipe as mp
import numpy as np

ROOT = Path(__file__).resolve().parent
REPLY = {"rock": "paper", "paper": "scissors", "scissors": "rock"}
POSE = {"rock": "拳头", "paper": "零位", "scissors": "耶"}
ROUTES = {"/v1/frame", "/v1/follow", "/v1/stop", "/v1/status"}
MAX_BYTES = 1024 * 1024


def classify(points, width, height):
    # Use pixel distances so a wide or portrait camera frame does not stretch the hand.
    def distance(i, j=0):
        return math.hypot((points[i].x - points[j].x) * width, (points[i].y - points[j].y) * height)
    extended = tuple(distance(tip) > 1.10 * distance(pip)
                     for tip, pip in ((8, 6), (12, 10), (16, 14), (20, 18)))
    if not any(extended) and distance(4, 5) > 0.8 * distance(5, 17) and distance(4) > 1.12 * distance(3):
        return None  # A raised thumb with four bent fingers is not a fist.
    return {(False,) * 4: "rock", (True,) * 4: "paper",
            (True, True, False, False): "scissors"}.get(extended)


class Game:
    def __init__(self, hand=None):
        self.hand = hand
        self.session = None
        self.last_seen = 0
        self.round = self.streak = self.missing = 0
        self.candidate = self.latched = None
        self.fault = False
        self.enabled = False
        self.feedback = None
        self.connected = False
        self.next_connect = 0
        self.mode = None
        self.follower = FingerFollower()
        self.last_hand = 0
        self.closed = {}

    def disconnect(self):
        if self.connected:
            try:
                self.hand.disable()
            except Exception as err:
                self.fault = True
                print("失能失败，请检查控制器", str(err), flush=True)
            finally:
                self.enabled = self.connected = False
                self.hand.close()

    def release(self):
        self.disconnect()
        self.session = self.mode = self.candidate = self.latched = None
        self.feedback = None
        self.follower = FingerFollower()
        self.round = self.streak = self.missing = 0

    def stop(self, session):
        # Stop may overtake an aborted upload on the HTTPS tunnel.
        self.closed[session] = time.monotonic() + 45
        if self.session == session:
            self.release()

    def expire(self):
        now = time.monotonic()
        self.closed = {s: t for s, t in self.closed.items() if t > now}
        if self.session and now - self.last_seen > 7:
            self.release()
        elif self.mode == "follow" and self.connected and now - self.last_hand > 4:
            self.disconnect()
            self.follower = FingerFollower()

    def claim(self, session, mode):
        self.expire()
        now = time.monotonic()
        if self.fault:
            raise RuntimeError("驱动故障，请检查灵巧手后重启服务")
        if session in self.closed:
            raise BlockingIOError("本次会话已结束")
        if session != self.session or mode != self.mode:
            if self.session is not None and now - self.last_seen < 5:
                raise BlockingIOError("另一会话正在控制灵巧手，等它停止后重试")
            self.release()
            self.session, self.mode = session, mode
        if now - self.last_seen > 3:
            self.candidate, self.streak = None, 0
        self.last_seen = now

    def drive(self, target=None, pose=None):
        if not self.hand:
            return True
        if not self.connected and time.monotonic() >= self.next_connect:
            try:
                self.hand.connect()
                self.connected = True
            except Exception as err:
                self.hand.close()
                self.next_connect = time.monotonic() + 3
                print("串口未就绪", str(err), flush=True)
        if not self.connected:
            return False
        try:
            if not self.enabled:
                self.hand.enable()
                self.enabled = True
            if target is not None:
                # The Modbus driver interpolates from measured positions at 30 Hz.
                # Limit its interpolation step even for the first frame after reacquiring a hand.
                start = self.hand.positions() if hasattr(self.hand, "positions") else None
                delta = max(abs(a - b) for a, b in zip(start, target)) if start is not None else 4500
                duration = max(0.16, math.ceil(delta / 350) / 30)
                actual = self.hand.move_to(target, duration=duration)
                self.feedback = list(actual) if actual is not None else None
            else:
                self.hand.play(pose, duration=0.9)
                if hasattr(self.hand, "positions"):
                    from dexh13.gestures import PRESETS
                    for _ in range(6):
                        time.sleep(0.25)
                        self.feedback = list(self.hand.positions())
                        if all(abs(x-y) < 250 for x, y in zip(self.feedback, PRESETS[pose])):
                            break
                    print("关节位置回读", self.feedback, flush=True)
        except Exception:
            self.fault = True
            self.disconnect()
            raise
        self.last_seen = self.last_hand = time.monotonic()
        return True

    def follow(self, session, hands, width, height):
        self.claim(session, "follow")
        status = "multiple_hands" if len(hands) > 1 else "waiting"
        ratios = None
        if len(hands) == 1:
            target = self.follower.target(hands[0], width, height)
            self.last_hand = time.monotonic()
            status = "tracking" if self.drive(target=target) else "hand_unavailable"
            ratios = [round(r * 100) for r in self.follower.ratios]
        return dict(status=status, flexion=ratios, hardware=self.connected,
                    backend="device" if self.hand else "preview",
                    positions=self.feedback if status == "tracking" else None)

    def update(self, session, gesture):
        self.claim(session, "rps")
        status, reply = "waiting", None
        if gesture is None:
            self.candidate, self.streak = None, 0
            self.missing += 1
            if self.missing >= 2:
                self.latched = None
        else:
            self.missing = 0
            self.streak = self.streak + 1 if gesture == self.candidate else 1
            self.candidate = gesture
            if self.latched == gesture:
                status, reply = "held", REPLY[gesture]
            elif self.streak >= 2:
                reply = REPLY[gesture]
                if not self.drive(pose=POSE[reply]):
                    return dict(status="hand_unavailable", gesture=gesture, reply=reply,
                                round=self.round, hardware=False, backend="device", positions=None)
                self.round += 1
                self.latched, status = gesture, "played"
                print(f"第 {self.round} 轮   {gesture} → {reply}（{POSE[reply]}）", flush=True)
        return dict(status=status, gesture=gesture, reply=reply, round=self.round,
                    hardware=self.connected, backend="device" if self.hand else "preview",
                    positions=self.feedback if reply else None)


class Controller(HTTPServer):
    def service_actions(self):
        self.game.expire()


class Request(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def send_json(self, code, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        check = re.fullmatch(r"/v1/health[?]challenge=([0-9a-f]{32})", self.path)
        if not check:
            return self.send_json(404, {"error": "unknown route"})
        return self.send_json(200, {"service": "dexh13", "modes": ["rps", "follow"],
                                    "backend": "device" if self.server.game.hand else "preview",
                                    "proof": route_proof(self.server.key, check[1])})

    def do_OPTIONS(self):
        if self.path not in ROUTES:
            return self.send_json(404, {"error": "unknown route"})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-RPS-Session")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        if self.path not in ROUTES:
            return self.send_json(404, {"error": "unknown route"})
        auth = self.headers.get("Authorization", "")
        credential = auth[7:] if auth.startswith("Bearer ") else ""
        local_admin = (self.path == "/v1/status" and self.client_address[0] in ("127.0.0.1", "::1")
                       and not self.headers.get("CF-Ray") and hmac.compare_digest(credential.encode(), self.server.key))
        legacy = (self.path == "/v1/frame" and self.server.legacy
                  and hmac.compare_digest(credential.encode(), self.server.legacy))
        if not local_admin and not legacy and not valid_device_token(self.server.key, credential):
            return self.send_json(401, {"error": "invalid token"})
        if self.path == "/v1/status":
            return self.send_json(200, {"modes": ["rps", "follow"]})
        session = self.headers.get("X-RPS-Session", "")
        length = self.headers.get("Content-Length", "0")
        if not re.fullmatch(r"[\w-]{1,80}", session) or not length.isdecimal() or len(length) > 8:
            return self.send_json(400, {"error": "invalid session or length"})
        if self.path == "/v1/stop":
            if int(length) != 0:
                return self.send_json(400, {"error": "expected empty body"})
            self.server.game.stop(session)
            return self.send_json(200, {"status": "stopped"})
        if not 0 < int(length) <= MAX_BYTES:
            return self.send_json(413, {"error": "frame too large"})
        data = self.rfile.read(int(length))
        if len(data) != int(length) or not data.startswith(b"\xff\xd8"):
            return self.send_json(400, {"error": "expected JPEG"})
        try:
            # Read dimensions before expanding an untrusted compressed image.
            from io import BytesIO
            from PIL import Image
            with Image.open(BytesIO(data)) as header:
                if header.format != "JPEG" or max(header.size) > 2048:
                    return self.send_json(400, {"error": "unsupported image dimensions"})
            im = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
            if im is None:
                raise ValueError("invalid JPEG")
        except (ValueError, OSError, Image.DecompressionBombError):
            return self.send_json(400, {"error": "invalid JPEG"})
        try:
            rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB)
            result = self.server.detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
            hands = result.hand_landmarks
            if self.path == "/v1/follow":
                value = self.server.game.follow(session, hands, im.shape[1], im.shape[0])
            else:
                g = classify(hands[0], im.shape[1], im.shape[0]) if len(hands) == 1 else None
                value = self.server.game.update(session, g)
        except BlockingIOError as err:
            return self.send_json(409, {"error": str(err)})
        except Exception as err:
            print("控制端异常", repr(err), flush=True)
            return self.send_json(503, {"error": "check controller log"})
        self.send_json(200, value)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--backend", choices=["preview", "modbus", "sdk"], default="preview")
    parser.add_argument("--serial", help="控制电脑上 DexH13 的串口")
    parser.add_argument("--baud", type=int, default=460800, help="Modbus 首选波特率")
    args = parser.parse_args()
    if args.backend != "preview" and not args.serial:
        parser.error("真机模式请指定 --serial")
    options = mp.tasks.vision.HandLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=(ROOT / "hand_landmarker.task").read_bytes(),
                                          delegate=mp.tasks.BaseOptions.Delegate.CPU),
        num_hands=2)
    with mp.tasks.vision.HandLandmarker.create_from_options(options) as detector, Controller((args.bind, args.port), Request) as http:
        hand = None
        try:
            if args.backend != "preview":
                sys.path.insert(0, str(ROOT / "vendor"))
                if args.backend == "modbus":
                    from dexh13 import DexH13
                    hand = DexH13(port=args.serial, baud=args.baud)
                else:
                    from dexh13.sdk_hand import SDKHand
                    hand = SDKHand(port=args.serial)
                print("真机串口", args.serial, "检测到稳定手势后连接", flush=True)
            http.key = controller_key().encode()
            legacy = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RokidDexH13" / "old-rps.key"
            http.legacy = legacy.read_bytes().strip() if legacy.exists() else None
            http.detector, http.game = detector, Game(hand)
            print(f"CPU 识别就绪，{args.bind}:{args.port}，模式 {args.backend}", flush=True)
            http.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            if hasattr(http, "game"):
                http.game.release()


if __name__ == "__main__":
    main()

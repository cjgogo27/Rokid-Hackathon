"""端到端模拟器：不戴眼镜也能跑通整条链路。

用途：
  1. 出发前验证服务端全链路（抓帧→检测→PnP→步骤→重定向→回放→导出）
  2. 现场眼镜调试不通时的演示兜底
  3. 调参（tag 尺寸、内参、重定时参数）不用反复戴眼镜

三种数据源：
  --synthetic   程序合成"手持 tag 在桌面上移动"的画面（零素材，最快验证）
  --images DIR  用真实图片序列当关键帧
  --video FILE  用视频抽帧

用法：
    # 合成模式（推荐先跑这个）
    python tools/mock_glasses.py --synthetic --frames 12

    # 真实素材
    python tools/mock_glasses.py --images data/sample_frames --task "装水泵"

    # 不连服务端，只做本地自检
    python tools/mock_glasses.py --synthetic --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import config  # noqa: E402

# 合成场景参数（米）
IMG_W, IMG_H = 1280, 720
FX = 0.9 * IMG_W
K = np.array([[FX, 0, IMG_W / 2], [0, FX, IMG_H / 2], [0, 0, 1]], dtype=np.float64)
DIST = np.zeros((5, 1))

# tag 贴图参数：纯 tag 像素边长 + 白边像素宽度
MARKER_PX = 200
QUIET_PX = 40
QUIET_RATIO = QUIET_PX / (MARKER_PX + 2 * QUIET_PX)   # 白边占整图的比例

# 场景几何（米）。世界系：origin tag 平躺在 z=0 平面，X 向右，Y 向前（远离相机），Z 向上。
# 相机在操作者头部位置：后退 0.55m、高 0.45m，俯视桌面中部。
# 所有 tag 必须落在相机视野内，且深度在 0.4~1.0m 之间（POV 常见工作距离）。
CAM_POS = np.array([0.0, -0.55, 0.45])
CAM_LOOK = np.array([0.0, 0.22, 0.0])

# tag 布局
ORIGIN_POS = np.array([0.0, 0.12, 0.0])        # 桌面参考 tag（世界原点平移到这里）
OBJECT_POS = np.array([0.18, 0.24, 0.0])       # 目标物体
# 手持工具高度按 Piper 可达性定：z 至少 0.12m（低于 0.08 时关节 5 撞限位）。
# 轨迹范围按 Piper 舒适工作区定：基座系 x ∈ [0.25, 0.50]，z ∈ [0.14, 0.30]。
# 换算回 tag 世界系（基座在 tag 后方 0.25、左侧 0.30，朝向与 tag 一致）：
#   base_x = world_x + 0.25,  base_y = world_y - 0.30
TOOL_FROM = np.array([0.18, 0.24, 0.16])       # 手持工具起点（物体上方）
TOOL_TO = np.array([0.04, 0.36, 0.22])         # 手持工具终点


def look_at(eye, target, up=(0, 0, 1)) -> np.ndarray:
    """返回 world→camera 的旋转矩阵 R_CW。

    每一行是相机的一个轴在世界系中的方向：行0 = x（右）、行1 = y（下）、行2 = z（前）。
    用法：p_cam = R_CW @ (p_world - eye)
    """
    f = target - eye
    f = f / np.linalg.norm(f)
    r = np.cross(f, np.array(up, dtype=np.float64))   # 相机 x 轴（向右）
    r = r / np.linalg.norm(r)
    d = np.cross(f, r)                                # 相机 y 轴（向下）
    return np.stack([r, d, f])


R_CW = look_at(CAM_POS, CAM_LOOK)


def world_to_cam(pw: np.ndarray) -> np.ndarray:
    return R_CW @ (pw - CAM_POS)


def project(points_w: np.ndarray) -> np.ndarray:
    """世界系点 → 像素坐标。相机内参 K + 外参 (R_CW, -R_CW@CAM_POS)。"""
    pts_c = (R_CW @ (points_w - CAM_POS).T).T
    out = np.zeros((len(points_w), 2))
    for i, p in enumerate(pts_c):
        if p[2] <= 1e-6:
            out[i] = (-1e6, -1e6)      # 在相机后方，标记为无效
            continue
        out[i, 0] = K[0, 0] * p[0] / p[2] + K[0, 2]
        out[i, 1] = K[1, 1] * p[1] / p[2] + K[1, 2]
    return out


def render_tag(dictionary, tag_id: int, size_m: float, R_wt: np.ndarray,
               t_wt: np.ndarray, canvas: np.ndarray) -> np.ndarray | None:
    """把一个 tag 画到画布上。返回投影后的 4 个角点（纯 tag 角点，不含白边）。

    注意：size_m 是**纯 tag** 的边长。白边按 QUIET_RATIO 外扩，
    投影时用外扩后的角点做 warp，这样贴上去的 tag 物理尺寸才是对的。
    """
    half = size_m / 2
    # 白边外扩：纯 tag 占整图 (1 - 2*QUIET_RATIO)，反推外角点半边长
    half_outer = half / (1 - 2 * QUIET_RATIO)
    # 角点顺序必须是「图像左上 → 右上 → 右下 → 左下」（顺时针）。
    # tag 自身 y 轴朝世界 -y（朝相机），所以 tag 的"上"对应世界 +y，
    # 而世界 +y 在图像里是**下方**，因此这里把 y 符号取反。
    corners_w = np.array([
        [-half_outer, -half_outer, 0], [half_outer, -half_outer, 0],
        [half_outer, half_outer, 0], [-half_outer, half_outer, 0]
    ], dtype=np.float64)
    corners_w = (R_wt @ corners_w.T).T + t_wt
    pts = project(corners_w)
    if np.any(pts[:, 0] < -1e5):
        return None
    if not (0 <= pts[:, 0].min() and pts[:, 0].max() < IMG_W
            and 0 <= pts[:, 1].min() and pts[:, 1].max() < IMG_H):
        return None
    marker = cv2.aruco.generateImageMarker(dictionary, tag_id, MARKER_PX)
    # 必须加白色静区：ArUco 检测器靠黑边外的白边定位，缺了检不出来。
    side = MARKER_PX + 2 * QUIET_PX
    padded = np.full((side, side), 255, np.uint8)
    padded[QUIET_PX:QUIET_PX + MARKER_PX, QUIET_PX:QUIET_PX + MARKER_PX] = marker
    marker = cv2.cvtColor(padded, cv2.COLOR_GRAY2BGR)
    src = np.array([[0, 0], [side, 0], [side, side], [0, side]], dtype=np.float32)
    dst = pts.astype(np.float32)
    M = cv2.getPerspectiveTransform(src, dst)
    warped = cv2.warpPerspective(marker, M, (IMG_W, IMG_H))
    mask = cv2.warpPerspective(np.full((side, side), 255, np.uint8), M, (IMG_W, IMG_H))
    canvas[mask > 0] = warped[mask > 0]
    return pts


def synth_frame(dictionary, t: float, phase: float) -> tuple[np.ndarray, dict]:
    """合成一帧：桌面 origin tag + 移动的手持 tag + 静止的物体 tag。"""
    canvas = np.full((IMG_H, IMG_W), 205, np.uint8)
    canvas = cv2.cvtColor(canvas, cv2.COLOR_GRAY2BGR)
    # 桌面网格线，增加真实感
    for i in range(-6, 7):
        a = world_to_cam(np.array([i * 0.1, -0.1, 0.0]))
        b = world_to_cam(np.array([i * 0.1, 0.7, 0.0]))
        if a[2] > 0.05 and b[2] > 0.05:
            pa = (int(K[0, 0] * a[0] / a[2] + K[0, 2]), int(K[1, 1] * a[1] / a[2] + K[1, 2]))
            pb = (int(K[0, 0] * b[0] / b[2] + K[0, 2]), int(K[1, 1] * b[1] / b[2] + K[1, 2]))
            cv2.line(canvas, pa, pb, (190, 190, 190), 1, cv2.LINE_AA)
    for j in range(-1, 8):
        a = world_to_cam(np.array([-0.6, j * 0.1, 0.0]))
        b = world_to_cam(np.array([0.6, j * 0.1, 0.0]))
        if a[2] > 0.05 and b[2] > 0.05:
            pa = (int(K[0, 0] * a[0] / a[2] + K[0, 2]), int(K[1, 1] * a[1] / a[2] + K[1, 2]))
            pb = (int(K[0, 0] * b[0] / b[2] + K[0, 2]), int(K[1, 1] * b[1] / b[2] + K[1, 2]))
            cv2.line(canvas, pa, pb, (190, 190, 190), 1, cv2.LINE_AA)

    # origin tag：平躺在桌面，定义世界原点。
    # 姿态：tag 自身 x→世界 x，tag 自身 y→世界 -y，法向朝 +z（朝向相机）。
    # 不能绕 X 翻 180°——那样法向朝 -z，相机看到的是背面（镜像），ArUco 检不出来。
    R_o = np.array([[1, 0, 0], [0, -1, 0], [0, 0, 1]], dtype=np.float64)
    render_tag(dictionary, config.TAG_ID_ORIGIN, config.TAG_SIZE_M[config.TAG_ID_ORIGIN],
               R_o, ORIGIN_POS, canvas)

    # 物体 tag：静止在桌面上
    R_b = np.array([[1, 0, 0], [0, -1, 0], [0, 0, 1]], dtype=np.float64)
    render_tag(dictionary, config.TAG_ID_OBJECT, config.TAG_SIZE_M[config.TAG_ID_OBJECT],
               R_b, OBJECT_POS, canvas)

    # 手持 tag：绕一个 pick-and-place 轨迹移动
    u = 0.5 - 0.5 * math.cos(2 * math.pi * (t / max(phase, 1e-3)))
    pos = TOOL_FROM + (TOOL_TO - TOOL_FROM) * u
    pos[2] += 0.05 * math.sin(math.pi * u)       # 抬起再落下
    yaw = 0.6 * u
    Rz = np.array([[math.cos(yaw), -math.sin(yaw), 0],
                   [math.sin(yaw), math.cos(yaw), 0],
                   [0, 0, 1]])
    R_t = Rz @ np.array([[1, 0, 0], [0, -1, 0], [0, 0, 1]], dtype=np.float64)
    render_tag(dictionary, config.TAG_ID_TOOL, config.TAG_SIZE_M[config.TAG_ID_TOOL],
               R_t, pos, canvas)

    meta = {"tool_pos": pos.round(4).tolist(), "u": round(u, 3)}
    return canvas, meta


# 端侧判定的模拟输出。真实眼镜上这一步由内置多模态模型给出。
# 默认演示任务："抓起水杯" —— 5 步，状态离散、画面可判、复现动作简单。
FAKE_STEPS = [
    {"step_title": "伸手靠近水杯", "detail": "右手从右侧伸向水杯，杯口保持朝上",
     "tools": ["水杯"], "check": "指尖接近杯身中段，未碰倒杯子",
     "error": "", "next_hint": "握住杯身", "confidence": 0.86},
    {"step_title": "握住杯身", "detail": "五指张开包住杯壁，拇指与食指夹住杯身",
     "tools": ["水杯"], "check": "杯身被稳定夹持，无滑动",
     "error": "", "next_hint": "抬起水杯", "confidence": 0.83},
    {"step_title": "抬起水杯", "detail": "竖直向上抬起约十厘米，避免碰到旁边物品",
     "tools": ["水杯"], "check": "杯口水平，杯中液体不晃出",
     "error": "", "next_hint": "移到目标位置", "confidence": 0.85},
    {"step_title": "移到目标位置", "detail": "平移到桌面右侧标记处，保持杯子稳定",
     "tools": ["水杯"], "check": "杯子落在目标区域内",
     "error": "", "next_hint": "放下水杯", "confidence": 0.80},
    {"step_title": "放下水杯", "detail": "缓慢下放至桌面，杯底接触后再松手",
     "tools": ["水杯"], "check": "杯底平稳落地，周围无水渍",
     "error": "", "next_hint": "完成", "confidence": 0.84},
]


async def run(args) -> None:
    dictionary = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, config.ARUCO_DICT))
    n = args.frames
    interval = args.interval

    ws = None
    if not args.dry_run:
        ws = await websockets.connect(args.url, max_size=None)
        await ws.send(json.dumps({"type": "hello", "task_hint": args.task}))
        ack = json.loads(await ws.recv())
        print(f"[mock] 服务端会话 {ack.get('session')}")

    t0 = time.time()
    phase = max(1.0, n * interval * 0.9)
    # client_t 是「相对会话开始的秒数」，按 interval 递增模拟真实操作节奏。
    # 不传的话服务端用自己的时钟，模拟器灌数据太快会算出"操作时长 0s"。

    for i in range(n):
        if args.synthetic:
            bgr, meta = synth_frame(dictionary, i * interval, phase)
            ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 82])
            jpeg = buf.tobytes()
        else:
            p = Path(args.images) / f"{i:04d}.jpg"
            if not p.exists():
                print(f"[mock] 缺图 {p}，停止")
                break
            jpeg = p.read_bytes()
            meta = {}

        judgement = None
        if not args.no_judge:
            judgement = dict(FAKE_STEPS[min(i * len(FAKE_STEPS) // n, len(FAKE_STEPS) - 1)])

        if ws is None:
            print(f"[mock] #{i} {len(jpeg)} bytes meta={meta} judge={judgement['step_title'] if judgement else None}")
            continue

        await ws.send(json.dumps({
            "type": "keyframe",
            "jpeg": base64.b64encode(jpeg).decode(),
            "imu": [0.0, 0.0, 0.0, 1.0],
            "trigger": "auto",
            "judgement": judgement,
            "client_t": i * interval,
        }))
        try:
            resp = json.loads(await asyncio.wait_for(ws.recv(), timeout=15))
        except asyncio.TimeoutError:
            print(f"[mock] #{i} 等待 ack 超时")
            continue
        print(f"[mock] #{i} → {resp.get('type')} seq={resp.get('seq')} "
              f"tags={resp.get('tags')} steps={resp.get('steps')}")

    if ws is not None:
        await ws.send(json.dumps({"type": "end"}))
        try:
            done = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            print(f"[mock] 结束：{json.dumps(done, ensure_ascii=False)}")
        except asyncio.TimeoutError:
            print("[mock] 未收到结束确认")
        await ws.close()

    print(f"[mock] 用时 {time.time() - t0:.1f}s")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=f"ws://127.0.0.1:{config.PORT}/ws/glasses")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--images", default="")
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--interval", type=float, default=0.6)
    ap.add_argument("--task", default="抓起水杯")
    ap.add_argument("--no-judge", action="store_true", help="不发送判定，只测视觉链路")
    ap.add_argument("--dry-run", action="store_true", help="不连服务端")
    args = ap.parse_args()

    if not args.synthetic and not args.images:
        ap.error("需要 --synthetic 或 --images")

    asyncio.run(run(args))


if __name__ == "__main__":
    main()

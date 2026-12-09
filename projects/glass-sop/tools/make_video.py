"""把一次会话的轨迹渲染成回放视频（mp4 + gif）。

用途：采完一次之后，一条命令生成一段可以发给评委/放进材料的视频。

用法：
    python tools/make_video.py                       # 当前会话
    python tools/make_video.py --session 20261205-112234-478a
    python tools/make_video.py --fps 15 --no-gif

需要 MUJOCO_GL=wgl（Windows）/ egl（Linux）。看板里点"仿真回放"看的是实时版，
这个脚本产出的是可以发出去的文件版。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("MUJOCO_GL", "egl" if sys.platform != "win32" else "wgl")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

from server import config
from server.retarget import Retargeter
from server.session import Session
from server.sim import SimRenderer


def load_session(session_id: str | None) -> Session:
    if session_id:
        return Session.load(session_id)
    # 没指定就用磁盘上最新的一份
    dirs = sorted([p for p in config.SESSIONS.iterdir() if (p / "session.json").exists()])
    if not dirs:
        raise SystemExit("没有任何会话，先跑一次采集（或 tools/mock_glasses.py）")
    return Session.load(dirs[-1].name)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", default="", help="会话 id，默认取最新")
    ap.add_argument("--fps", type=int, default=20)
    ap.add_argument("--out", default="")
    ap.add_argument("--no-gif", action="store_true")
    args = ap.parse_args()

    s = load_session(args.session or None)
    if len(s.trajectory) < 2:
        raise SystemExit(f"会话 {s.id} 只有 {len(s.trajectory)} 个轨迹点，至少要 2 个（tag 没看到？）")

    print(f"[video] session={s.id} task={s.task_hint or '-'} steps={len(s.steps)} traj={len(s.trajectory)}")

    from scipy.spatial.transform import Rotation as R

    pos = np.array([p.pos for p in s.trajectory])
    times = np.array([p.t for p in s.trajectory])
    rot = np.array([R.from_quat([p.quat[1], p.quat[2], p.quat[3], p.quat[0]]).as_matrix()
                    for p in s.trajectory])

    rt = Retargeter()
    res = rt.retarget(pos, rot, times, None, 1.0, config.ORIENTATION_MODE)
    print(f"[video] IK ok={res.ok} ik_fail={res.stats['ik_fail']} "
          f"err_max={res.stats['ee_err_max'] * 1000:.3f}mm "
          f"dur={res.stats['duration_out']:.1f}s")
    if not res.ok:
        print("[video] 警告：IK 有失败点，视频里手臂可能跟不上轨迹")

    # 按固定帧率在重定时后的时间轴上插值
    t0, t1 = float(res.times[0]), float(res.times[-1])
    n = max(2, int(round((t1 - t0) * args.fps)) + 1)
    ts = np.linspace(t0, t1, n)
    qs = np.stack([np.interp(ts, res.times, res.qpos[:, i]) for i in range(res.qpos.shape[1])], axis=1)

    sim = SimRenderer()
    frames = []
    for i, q in enumerate(qs):
        sim.set_qpos(q)
        img = cv2.imdecode(np.frombuffer(sim.render_jpeg(80), np.uint8), cv2.IMREAD_COLOR)
        frames.append(img)
        if i and i % 30 == 0:
            print(f"[video] render {i}/{n}")

    out = Path(args.out) if args.out else ROOT.parent / "demo" / f"sop-{s.id}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (w, h))
    for f in frames:
        vw.write(f)
    vw.release()
    print(f"[video] {out}  ({out.stat().st_size // 1024} KB, {len(frames)} 帧)")

    if not args.no_gif:
        from PIL import Image

        gif_frames = [Image.fromarray(cv2.cvtColor(f, cv2.COLOR_BGR2RGB)).resize((360, int(360 * h / w)))
                      for f in frames[::2]]
        gif = out.with_suffix(".gif")
        gif_frames[0].save(gif, save_all=True, append_images=gif_frames[1:],
                           duration=int(2000 / args.fps), loop=0, optimize=True)
        print(f"[video] {gif}  ({gif.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

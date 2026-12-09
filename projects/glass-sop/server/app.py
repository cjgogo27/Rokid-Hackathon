"""GlassSOP 本地服务端。

职责：
  - WSS 接收眼镜端关键帧（base64 JPEG + IMU + 端侧判定）
  - ArUco/PnP 恢复 6DoF，写入会话
  - 归并步骤，实时生成 SOP
  - 轨迹重定向 + MuJoCo 离屏渲染，推给本地看板
  - 导出 Markdown / HTML

对外接口：
  WS   /ws/glasses    眼镜端长连接
  WS   /ws/dashboard  本地看板
  GET  /api/session   当前会话快照
  GET  /api/export/markdown
  GET  /api/export/html
  GET  /api/frame/<seq>      关键帧原图
  GET  /api/sim.jpg          仿真当前帧
  GET  /                    看板页面
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from . import config, sop
from .retarget import Retargeter
from .session import Session, TrajectoryPoint, matrix_to_pose
from .sim import SimRenderer
from .tracker import Tracker

app = FastAPI(title="GlassSOP")

# ---------------------------------------------------------------- 全局状态
_tracker: Tracker | None = None
_retargeter: Retargeter | None = None
_sim: SimRenderer | None = None
_session: Session | None = None

_dashboards: set[WebSocket] = set()
_glasses: set[WebSocket] = set()
_last_sim_jpeg: bytes = b""
_playback_task: asyncio.Task | None = None
_lock = asyncio.Lock()


def get_tracker() -> Tracker:
    global _tracker
    if _tracker is None:
        _tracker = Tracker()
    return _tracker


def get_retargeter() -> Retargeter:
    global _retargeter
    if _retargeter is None:
        _retargeter = Retargeter()
    return _retargeter


def get_sim() -> SimRenderer:
    global _sim
    if _sim is None:
        _sim = SimRenderer()
    return _sim


def get_session() -> Session:
    global _session
    if _session is None:
        _session = Session()
    return _session


# ---------------------------------------------------------------- 广播
async def broadcast(payload: dict[str, Any]) -> None:
    dead = []
    for ws in list(_dashboards):
        try:
            await ws.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception:
            dead.append(ws)
    for ws in dead:
        _dashboards.discard(ws)


async def broadcast_sim() -> None:
    """把仿真画面推给看板。CPU 渲染很慢，单独限频。"""
    global _last_sim_jpeg
    sim = get_sim()
    try:
        jpg = await asyncio.to_thread(sim.render_jpeg, 70)
    except Exception as exc:
        print(f"[sim] 渲染失败: {exc}")
        return
    if not jpg:
        return
    _last_sim_jpeg = jpg
    b64 = base64.b64encode(jpg).decode()
    await broadcast({"type": "sim", "jpeg": b64})


# ---------------------------------------------------------------- 核心处理
def process_keyframe(session: Session, image_bytes: bytes, imu, judgement, trigger,
                     client_t=None):
    """解码 → 检测 tag → 记录。CPU 密集，放线程里跑。"""
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("无法解码 JPEG")

    tracker = get_tracker()
    poses_cam, vis = tracker.detect(bgr)
    poses = tracker.to_world(poses_cam)

    kf = session.add_keyframe(image_bytes, imu, judgement, trigger, client_t)
    kf.tags = {str(p.tag_id): p.to_dict() for p in poses}

    # 存一张带标注的图，现场排查用
    cv2.imwrite(str(session.dir / f"keyframes/kf_{kf.seq:03d}_vis.jpg"), vis)

    # 轨迹：优先手持工具 tag
    tool = next((p for p in poses if p.tag_id == config.TAG_ID_TOOL), None)
    if tool is not None:
        from scipy.spatial.transform import Rotation as R  # noqa: PLC0415

        q = R.from_matrix(tool.rot).as_quat()  # [x,y,z,w]
        session.trajectory.append(
            TrajectoryPoint(
                t=kf.t,
                pos=tool.pos.tolist(),
                quat=[float(q[3]), float(q[0]), float(q[1]), float(q[2])],
                gripper=None,
                source="tool",
            )
        )
    obj = next((p for p in poses if p.tag_id == config.TAG_ID_OBJECT), None)
    if obj is not None:
        T = np.eye(4)
        T[:3, :3] = obj.rot
        T[:3, 3] = obj.pos
        session.object_pose = matrix_to_pose(T)[0] + matrix_to_pose(T)[1]

    # 归并步骤
    session.steps = sop.merge_steps(session.keyframes)
    return kf, poses


# ---------------------------------------------------------------- 路由
@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    p = config.WEB / "index.html"
    if not p.exists():
        return HTMLResponse("<h1>看板文件缺失</h1>", status_code=500)
    return HTMLResponse(p.read_text(encoding="utf-8"))


@app.get("/api/health")
async def health() -> dict:
    return {
        "ok": True,
        "tracker_calibrated": get_tracker().calibrated,
        "solver": get_retargeter().solver,
        "session": get_session().id,
        "glasses_connected": len(_glasses),
        "dashboards": len(_dashboards),
    }


@app.get("/api/session")
async def api_session() -> JSONResponse:
    return JSONResponse(get_session().to_dict())


@app.get("/api/frame/{seq}")
async def api_frame(seq: int) -> Response:
    s = get_session()
    p = s.dir / f"keyframes/kf_{seq:03d}.jpg"
    if not p.exists():
        return Response("not found", status_code=404)
    return FileResponse(p, media_type="image/jpeg")


@app.get("/api/frame/{seq}/vis")
async def api_frame_vis(seq: int) -> Response:
    s = get_session()
    p = s.dir / f"keyframes/kf_{seq:03d}_vis.jpg"
    if not p.exists():
        return Response("not found", status_code=404)
    return FileResponse(p, media_type="image/jpeg")


@app.get("/api/sim.jpg")
async def api_sim() -> Response:
    if not _last_sim_jpeg:
        await broadcast_sim()
    return Response(_last_sim_jpeg or b"", media_type="image/jpeg")


@app.get("/api/export/markdown")
async def export_md() -> Response:
    s = get_session()
    s.save()
    text = sop.to_markdown(s)
    (s.dir / "SOP.md").write_text(text, encoding="utf-8")
    return Response(
        text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="SOP-{s.id}.md"'},
    )


@app.get("/api/export/html")
async def export_html() -> Response:
    s = get_session()
    s.save()
    text = sop.to_html(s)
    (s.dir / "SOP.html").write_text(text, encoding="utf-8")
    return Response(
        text,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="SOP-{s.id}.html"'},
    )


@app.post("/api/reset")
async def api_reset() -> dict:
    global _session, _playback_task
    async with _lock:
        if _playback_task and not _playback_task.done():
            _playback_task.cancel()
        if _session is not None:
            _session.save()
        _session = Session()
        get_sim().reset()
    await broadcast({"type": "reset", "session": _session.id})
    return {"ok": True, "session": _session.id}


@app.post("/api/playback")
async def api_playback() -> dict:
    """把当前轨迹在仿真里回放一遍。"""
    global _playback_task
    s = get_session()
    if len(s.trajectory) < 2:
        return {"ok": False, "reason": "轨迹点不足 2 个"}
    if _playback_task and not _playback_task.done():
        _playback_task.cancel()
    _playback_task = asyncio.create_task(_run_playback(s))
    return {"ok": True}


async def _run_playback(s: Session) -> None:
    """轨迹 → 关节角 → 仿真回放，边放边推帧。"""
    rt = get_retargeter()
    sim = get_sim()

    pos = np.array([p.pos for p in s.trajectory])
    times = np.array([p.t for p in s.trajectory])
    from scipy.spatial.transform import Rotation as R  # noqa: PLC0415

    rot = np.array([
        R.from_quat([p.quat[1], p.quat[2], p.quat[3], p.quat[0]]).as_matrix()
        for p in s.trajectory
    ])

    await broadcast({"type": "playback", "state": "solving"})
    res = await asyncio.to_thread(
        rt.retarget, pos, rot, times, None, 1.0, config.ORIENTATION_MODE
    )
    if not res.ok:
        await broadcast({"type": "playback", "state": "failed", "stats": res.stats})
        return

    n = len(res.qpos)
    await broadcast({"type": "playback", "state": "playing", "n": n, "stats": res.stats})

    sim.reset()
    # 按重定时后的时间戳播放，CPU 渲染跟不上就抽帧
    stride = max(1, int(round(config.RENDER_FPS / 6)))
    for i in range(0, n, stride):
        sim.set_qpos(res.qpos[i], float(res.gripper[i]))
        await broadcast_sim()
        await broadcast({"type": "playback", "state": "playing", "i": i, "n": n})
        await asyncio.sleep(1.0 / max(1, config.RENDER_FPS))

    await broadcast({"type": "playback", "state": "done", "stats": res.stats})
    s.save()


# ---------------------------------------------------------------- 眼镜端
@app.websocket("/ws/glasses")
async def ws_glasses(ws: WebSocket) -> None:
    await ws.accept()
    _glasses.add(ws)
    await broadcast({"type": "glasses", "state": "connected"})
    print("[glasses] 已连接")
    try:
        while True:
            raw = await ws.receive_text()
            msg = json.loads(raw)
            await _handle_glasses(ws, msg)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        print(f"[glasses] 连接异常: {type(exc).__name__}: {exc}")
    finally:
        _glasses.discard(ws)
        await broadcast({"type": "glasses", "state": "disconnected"})
        print("[glasses] 已断开")


async def _handle_glasses(ws: WebSocket, msg: dict) -> None:
    kind = msg.get("type")

    if kind == "hello":
        s = get_session()
        if msg.get("task_hint"):
            s.task_hint = str(msg["task_hint"])[:120]
        await ws.send_text(json.dumps({"type": "hello_ack", "session": s.id}))
        return

    if kind == "keyframe":
        try:
            image_bytes = base64.b64decode(msg["jpeg"])
        except Exception:
            await ws.send_text(json.dumps({"type": "error", "reason": "bad base64"}))
            return

        s = get_session()
        try:
            kf, poses = await asyncio.to_thread(
                process_keyframe,
                s, image_bytes, msg.get("imu"), msg.get("judgement"),
                msg.get("trigger", "auto"), msg.get("client_t"),
            )
        except Exception as exc:
            await ws.send_text(json.dumps({"type": "error", "reason": str(exc)}))
            return

        await ws.send_text(json.dumps({
            "type": "ack", "seq": kf.seq,
            "tags": sorted(int(k) for k in kf.tags),
            "steps": len(s.steps),
        }))
        await broadcast({
            "type": "keyframe",
            "seq": kf.seq, "t": kf.t,
            "trigger": kf.trigger,
            "judgement": kf.judgement,
            "tags": kf.tags,
            "steps": [st.to_dict() for st in s.steps],
            "traj_len": len(s.trajectory),
        })
        return

    if kind == "judgement":
        # 端侧判定比上传慢，结果单独补发。补到最近一个还没判定的关键帧上。
        s = get_session()
        j = msg.get("judgement") or {}
        target = None
        for kf in reversed(s.keyframes):
            if not kf.judgement:
                target = kf
                break
        if target is None and s.keyframes:
            target = s.keyframes[-1]
        if target is not None:
            target.judgement = j
            s.steps = sop.merge_steps(s.keyframes)
            await broadcast({
                "type": "judgement",
                "seq": target.seq,
                "judgement": j,
                "steps": [st.to_dict() for st in s.steps],
            })
        await ws.send_text(json.dumps({"type": "judgement_ack", "steps": len(s.steps)}))
        return

    if kind == "end":
        s = get_session()
        s.ended = time.time()
        s.steps = sop.merge_steps(s.keyframes)
        s.save()
        await ws.send_text(json.dumps({
            "type": "done", "steps": len(s.steps),
            "markdown_url": "/api/export/markdown",
            "html_url": "/api/export/html",
        }))
        await broadcast({"type": "ended", "steps": [st.to_dict() for st in s.steps]})
        return

    if kind == "ping":
        await ws.send_text(json.dumps({"type": "pong", "t": time.time()}))
        return


# ---------------------------------------------------------------- 看板
@app.websocket("/ws/dashboard")
async def ws_dashboard(ws: WebSocket) -> None:
    await ws.accept()
    _dashboards.add(ws)
    s = get_session()
    await ws.send_text(json.dumps({"type": "snapshot", **s.to_dict()}, ensure_ascii=False))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _dashboards.discard(ws)


# ---------------------------------------------------------------- 启动
@app.on_event("startup")
async def _startup() -> None:
    get_tracker()
    get_retargeter()
    get_sim()
    get_session()
    print(f"[boot] solver={get_retargeter().solver} "
          f"calibrated={get_tracker().calibrated} "
          f"gl={config.RENDER_GL} {config.RENDER_W}x{config.RENDER_H}")
    print(f"[boot] 看板 http://127.0.0.1:{config.PORT}/")
    if config.PUBLIC_WS_HINT:
        print(f"[boot] 眼镜端应连接 {config.PUBLIC_WS_HINT}/ws/glasses")

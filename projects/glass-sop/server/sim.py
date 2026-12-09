"""MuJoCo 仿真与离屏渲染。

用 EGL（或 OSMesa 兜底）离屏渲染，CPU-only 机器也能跑。
渲染出的 JPEG 通过 WebSocket 推给本地看板，评委直接看浏览器。
"""
from __future__ import annotations

import os
import queue
import threading

import numpy as np

from . import config  # noqa: F401  （触发包入口设置 MUJOCO_GL）

import mujoco  # noqa: E402


class _RenderWorker:
    """专用渲染线程。

    EGL 上下文绑定创建它的线程，跨线程调用会 EGL_BAD_ACCESS。
    asyncio.to_thread 用的是线程池，每次可能是不同线程，锁也救不了。
    所以所有渲染请求排进队列，由这一个线程串行执行。
    """

    def __init__(self, fn):
        self._fn = fn
        self._q: "queue.Queue" = queue.Queue()
        self._t = threading.Thread(target=self._loop, daemon=True)
        self._t.start()

    def _loop(self) -> None:
        while True:
            item = self._q.get()
            if item is None:
                self._q.task_done()
                return
            fn, args, kwargs, box, ev = item
            try:
                box["v"] = fn(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001
                box["e"] = exc
            finally:
                ev.set()
                self._q.task_done()

    def call(self, fn, *args, **kwargs):
        box: dict = {}
        ev = threading.Event()
        self._q.put((fn, args, kwargs, box, ev))
        ev.wait()
        if "e" in box:
            raise box["e"]
        return box.get("v")

    def shutdown(self) -> None:
        self._q.put(None)


class SimRenderer:
    def __init__(self, model_path=None, width=None, height=None) -> None:
        self.width = width or config.RENDER_W
        self.height = height or config.RENDER_H

        # Renderer 必须在渲染线程里创建（EGL 上下文绑定线程）
        self._worker = _RenderWorker(None)
        self._worker.call(self._init_in_worker, model_path)

    def _init_in_worker(self, model_path=None) -> None:
        self.model = mujoco.MjModel.from_xml_path(str(model_path or config.PIPER_SCENE))
        self.data = mujoco.MjData(self.model)
        mujoco.mj_resetDataKeyframe(self.model, self.data, 0)
        mujoco.mj_forward(self.model, self.data)
        self.renderer = mujoco.Renderer(self.model, height=self.height, width=self.width)
        self.tcp_sid = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_SITE, "tcp")
        self.gripper_qpos = self.model.jnt_qposadr[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "joint7")
        ]
        self.gripper_range = self.model.jnt_range[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "joint7")
        ].copy()

        # 自定义相机：默认相机太近，臂伸出画面。
        # 演示构图：侧前方视角，能看清末端在桌面上的水平位移。
        self.cam = mujoco.MjvCamera()
        mujoco.mjv_defaultFreeCamera(self.model, self.cam)
        self.cam.lookat[:] = [0.32, -0.08, 0.16]
        self.cam.distance = 1.0
        self.cam.azimuth = 105
        self.cam.elevation = -24

    # ------------------------------------------------------------------
    def set_camera(self, azimuth=None, elevation=None, distance=None, lookat=None) -> None:
        if azimuth is not None:
            self.cam.azimuth = azimuth
        if elevation is not None:
            self.cam.elevation = elevation
        if distance is not None:
            self.cam.distance = distance
        if lookat is not None:
            self.cam.lookat[:] = lookat

    def reset(self) -> None:
        self._worker.call(self._reset_in_worker)

    def _reset_in_worker(self) -> None:
        mujoco.mj_resetDataKeyframe(self.model, self.data, 0)
        mujoco.mj_forward(self.model, self.data)

    # ------------------------------------------------------------------
    def set_qpos(self, qpos: np.ndarray, gripper: float | None = None) -> None:
        """直接设置关节角（回放用，不做物理积分——确定性、不会抖）。"""
        self._worker.call(self._set_qpos_in_worker, qpos, gripper)

    def _set_qpos_in_worker(self, qpos: np.ndarray, gripper: float | None) -> None:
        self.data.qpos[: len(qpos)] = qpos
        if gripper is not None:
            lo, hi = self.gripper_range
            self.data.qpos[self.gripper_qpos] = lo + (hi - lo) * float(np.clip(gripper, 0, 1))
        mujoco.mj_kinematics(self.model, self.data)

    def tcp_pos(self) -> np.ndarray:
        return self._worker.call(lambda: self.data.site_xpos[self.tcp_sid].copy())

    # ------------------------------------------------------------------
    def render(self) -> np.ndarray:
        return self._worker.call(self._render_in_worker)

    def _render_in_worker(self) -> np.ndarray:
        self.renderer.update_scene(self.data, camera=self.cam)
        return self.renderer.render()

    def render_jpeg(self, quality: int = 75) -> bytes:
        import cv2

        return self._worker.call(self._render_jpeg_in_worker, quality)

    def _render_jpeg_in_worker(self, quality: int) -> bytes:
        import cv2

        img = self._render_in_worker()
        ok, buf = cv2.imencode(".jpg", img[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, quality])
        return buf.tobytes() if ok else b""

    # ------------------------------------------------------------------
    def add_trail(self, points: np.ndarray, radius: float = 0.004) -> None:
        """把轨迹画成小球链。

        MuJoCo 不支持运行时随便加 geom 到已有 model，这里用 site 数组一次性写入，
        轨迹点数固定后不再修改。
        """
        n = len(points)
        if n == 0:
            return
        self._worker.call(self._add_trail_in_worker, points, radius)

    def _add_trail_in_worker(self, points: np.ndarray, radius: float) -> None:
        spec = mujoco.MjSpec.from_file(str(config.PIPER_SCENE))
        world = spec.worldbody
        for i in range(len(points)):
            world.add_site(
                name=f"trail_{i}",
                pos=points[i].tolist(),
                size=[radius, radius, radius],
                type=mujoco.mjtGeom.mjGEOM_SPHERE,
                rgba=[0.1, 0.9, 0.4, 0.85],
            )
        self.model = spec.compile()
        self.data = mujoco.MjData(self.model)
        mujoco.mj_resetDataKeyframe(self.model, self.data, 0)
        mujoco.mj_forward(self.model, self.data)
        self.renderer.close()
        self.renderer = mujoco.Renderer(self.model, height=self.height, width=self.width)
        self.tcp_sid = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_SITE, "tcp")
        self.gripper_qpos = self.model.jnt_qposadr[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "joint7")
        ]
        self.gripper_range = self.model.jnt_range[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "joint7")
        ].copy()

    def close(self) -> None:
        try:
            self._worker.call(self._close_in_worker)
        except Exception:
            pass
        self._worker.shutdown()

    def _close_in_worker(self) -> None:
        try:
            self.renderer.close()
        except Exception:
            pass

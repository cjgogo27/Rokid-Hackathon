"""会话状态与 SOP 数据模型。

一个 session = 一次"看着做一遍"的完整过程：
  keyframes  眼镜端触发并上传的关键帧（含端侧 LLM 的结构化判定）
  steps      归并后的操作步骤
  trajectory 手持工具的 6DoF 轨迹（世界系）
  object     目标物体位姿（用于物体闭环）
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import numpy as np

from . import config


@dataclass
class Keyframe:
    """一个关键帧。image 存相对路径，不存二进制。"""

    seq: int
    t: float                       # 相对会话开始的秒数
    image: str                     # 相对 session 目录的路径
    imu: list[float] | None = None  # 头部四元数 [x,y,z,w]
    # 端侧多模态判定的原始结构（见 glasses/lib/llm.js 的 schema）
    judgement: dict[str, Any] = field(default_factory=dict)
    # 服务端 ArUco/PnP 结果
    tags: dict[str, Any] = field(default_factory=dict)
    trigger: str = "auto"          # auto | temple | voice

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Step:
    """归并后的一个操作步骤。"""

    index: int
    title: str
    detail: str = ""
    tools: list[str] = field(default_factory=list)
    check: str = ""
    duration_s: float = 0.0
    keyframes: list[int] = field(default_factory=list)  # keyframe seq 列表
    confidence: float = 0.0
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class TrajectoryPoint:
    """手持工具（或目标物体）在世界系的位姿。"""

    t: float
    pos: list[float]          # [x,y,z] 米
    quat: list[float]         # [w,x,y,z]
    gripper: float | None = None   # 0 开 1 合
    source: str = "tool"      # tool | object

    def to_dict(self) -> dict:
        return asdict(self)


class Session:
    def __init__(self, name: str | None = None):
        self.id = name or time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.dir: Path = config.SESSIONS / self.id
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "keyframes").mkdir(exist_ok=True)

        self.started = time.time()
        self.ended: float | None = None
        self.task_hint: str = ""          # 用户口述的任务名，可为空
        self.keyframes: list[Keyframe] = []
        self.steps: list[Step] = []
        self.trajectory: list[TrajectoryPoint] = []
        self.object_pose: list[float] | None = None
        self.log: list[dict] = []

    # --------------------------------------------------------------
    def elapsed(self) -> float:
        return (self.ended or time.time()) - self.started

    def note(self, kind: str, **kw) -> None:
        self.log.append({"t": round(self.elapsed(), 3), "kind": kind, **kw})

    def add_keyframe(self, image_bytes: bytes, imu, judgement, trigger="auto",
                     client_t: float | None = None) -> Keyframe:
        seq = len(self.keyframes)
        rel = f"keyframes/kf_{seq:03d}.jpg"
        (self.dir / rel).write_bytes(image_bytes)
        # 时间戳：优先用客户端给的相对秒数（离线回放/模拟器时服务端
        # 时钟不可信，真实眼镜端不传这个字段就用服务端时钟）。
        if client_t is not None:
            t = max(0.0, float(client_t))
        else:
            t = self.elapsed()
        kf = Keyframe(
            seq=seq,
            t=round(t, 3),
            image=rel,
            imu=imu,
            judgement=judgement or {},
            trigger=trigger,
        )
        self.keyframes.append(kf)
        return kf

    # --------------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "task_hint": self.task_hint,
            "elapsed": round(self.elapsed(), 2),
            "ended": self.ended is not None,
            "keyframes": [k.to_dict() for k in self.keyframes],
            "steps": [s.to_dict() for s in self.steps],
            "trajectory": [p.to_dict() for p in self.trajectory],
            "object_pose": self.object_pose,
            "log": self.log[-200:],
        }

    def save(self) -> Path:
        p = self.dir / "session.json"
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    # --------------------------------------------------------------
    @staticmethod
    def load(session_id: str) -> "Session":
        s = Session(name=session_id)
        data = json.loads((s.dir / "session.json").read_text(encoding="utf-8"))
        s.task_hint = data.get("task_hint", "")
        s.ended = time.time() if data.get("ended") else None
        s.keyframes = [Keyframe(**k) for k in data.get("keyframes", [])]
        s.steps = [Step(**st) for st in data.get("steps", [])]
        s.trajectory = [TrajectoryPoint(**p) for p in data.get("trajectory", [])]
        s.object_pose = data.get("object_pose")
        s.log = data.get("log", [])
        return s


# ---------------------------------------------------------------- 几何小工具
def pose_to_matrix(pos, quat_wxyz) -> np.ndarray:
    """[x,y,z] + 四元数 [w,x,y,z] → 4x4 齐次矩阵。"""
    from scipy.spatial.transform import Rotation as R  # type: ignore

    m = np.eye(4)
    m[:3, :3] = R.from_quat([quat_wxyz[1], quat_wxyz[2], quat_wxyz[3], quat_wxyz[0]]).as_matrix()
    m[:3, 3] = pos
    return m


def matrix_to_pose(m: np.ndarray):
    from scipy.spatial.transform import Rotation as R  # type: ignore

    q = R.from_matrix(m[:3, :3]).as_quat()  # [x,y,z,w]
    return m[:3, 3].tolist(), [float(q[3]), float(q[0]), float(q[1]), float(q[2])]

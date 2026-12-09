"""轨迹重定向：手持工具 6DoF（世界系）→ 机器人末端 6DoF（基座系）→ 关节角。

零训练，全是确定性几何计算。处理五个必答问题：
  1. 基座对齐      base_pose.json（tools/calibrate_base.py 生成）
  2. 工作空间裁剪  WORKSPACE_MIN/MAX
  3. 速度/加速度限幅  重定时
  4. IK 失败降级   沿轨迹回退 + 姿态权重降低
  5. 夹爪开合      独立通道，不参与 IK
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import mink
import mujoco
import numpy as np

from . import config


def _so3_from_matrix(R: np.ndarray) -> "mink.SO3":
    """3x3 旋转矩阵 → mink.SO3（内部用 wxyz 四元数）。"""
    q = _rotmat_to_wxyz(R)
    return mink.SO3(wxyz=q)


def _rotmat_to_wxyz(R: np.ndarray) -> np.ndarray:
    """3x3 旋转矩阵 → 四元数 [w,x,y,z]。不依赖 scipy，避免额外开销。"""
    R = np.asarray(R, dtype=np.float64)
    tr = R[0, 0] + R[1, 1] + R[2, 2]
    if tr > 0.0:
        s = np.sqrt(tr + 1.0) * 2.0
        w = 0.25 * s
        x = (R[2, 1] - R[1, 2]) / s
        y = (R[0, 2] - R[2, 0]) / s
        z = (R[1, 0] - R[0, 1]) / s
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        s = np.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2.0
        w = (R[2, 1] - R[1, 2]) / s
        x = 0.25 * s
        y = (R[0, 1] + R[1, 0]) / s
        z = (R[0, 2] + R[2, 0]) / s
    elif R[1, 1] > R[2, 2]:
        s = np.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2.0
        w = (R[0, 2] - R[2, 0]) / s
        x = (R[0, 1] + R[1, 0]) / s
        y = 0.25 * s
        z = (R[1, 2] + R[2, 1]) / s
    else:
        s = np.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2.0
        w = (R[1, 0] - R[0, 1]) / s
        x = (R[0, 2] + R[2, 0]) / s
        y = (R[1, 2] + R[2, 1]) / s
        z = 0.25 * s
    q = np.array([w, x, y, z])
    return q / np.linalg.norm(q)


@dataclass
class RetargetResult:
    ok: bool
    qpos: np.ndarray                 # (nq,) 每个轨迹点一条
    times: np.ndarray                # (n,) 重定时后的时间戳
    ee_pos: np.ndarray               # (n,3) 实际末端位置（基座系）
    ee_err: np.ndarray               # (n,) 位置误差（米）
    gripper: np.ndarray              # (n,) 0 开 1 合
    stats: dict = field(default_factory=dict)


class Retargeter:
    def __init__(self, model_path=None) -> None:
        self.model = mujoco.MjModel.from_xml_path(str(model_path or config.PIPER_SCENE))
        self.data = mujoco.MjData(self.model)
        mujoco.mj_resetDataKeyframe(self.model, self.data, 0)
        mujoco.mj_forward(self.model, self.data)

        self.nq = self.model.nq
        self.arm_joints = [f"joint{i}" for i in range(1, 7)]
        self.arm_dof = [
            self.model.jnt_dofadr[mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, n)]
            for n in self.arm_joints
        ]
        self.arm_qpos = [
            self.model.jnt_qposadr[mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, n)]
            for n in self.arm_joints
        ]
        self.tcp_sid = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_SITE, "tcp")
        self.gripper_qpos = self.model.jnt_qposadr[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "joint7")
        ]
        self.gripper_range = self.model.jnt_range[
            mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_JOINT, "joint7")
        ].copy()

        # mink 配置
        self.configuration = mink.Configuration(self.model)
        self.tasks = [
            mink.FrameTask(
                frame_name="tcp",
                frame_type="site",
                position_cost=10.0,
                orientation_cost=2.0,   # 姿态权重低于位置：解不出来时优先保位置
                lm_damping=1e-2,
            ),
            mink.PostureTask(self.model, cost=1e-2),
        ]
        self.limits = [mink.ConfigurationLimit(self.model)]
        self.solver = self._pick_solver()
        self._reset_to_home()

        self.T_base_world = self._load_base_pose()
        self._warned = False

    # ------------------------------------------------------------------
    @staticmethod
    def _pick_solver() -> str:
        """按优先级挑一个已安装的 QP 求解器。

        用户机器上装了什么就用什么，避免现场因为缺 quadprog 而整条链路挂掉。
        """
        try:
            import qpsolvers  # type: ignore

            available = set(qpsolvers.available_solvers)
        except Exception:
            available = set()
        for name in ("quadprog", "osqp", "daqp", "scs", "ecos", "clarabel"):
            if name in available:
                return name
        raise RuntimeError(
            "没有可用的 QP 求解器。请安装: pip install 'qpsolvers[quadprog]' 或 pip install daqp"
        )

    def _reset_to_home(self) -> None:
        """回到 home 关键帧，并给 PostureTask 设好目标（不设会抛 TargetNotSet）。"""
        self.configuration.update_from_keyframe("home")
        self.tasks[1].set_target_from_configuration(self.configuration)

    def _load_base_pose(self) -> np.ndarray:
        """世界系 → 机器人基座系的变换。默认基座在世界原点后上方。"""
        if config.BASE_POSE_FILE.exists():
            try:
                d = json.loads(config.BASE_POSE_FILE.read_text(encoding="utf-8"))
                return np.array(d["T_base_world"], dtype=np.float64).reshape(4, 4)
            except Exception as exc:
                print(f"[retarget] base_pose 读取失败，用默认摆放: {exc}")
        T = np.eye(4)
        T[:3, 3] = [-0.30, 0.0, 0.0]   # 基座在世界原点后方 30cm（原点即 origin tag）
        return T

    def world_to_base(self, T_world: np.ndarray) -> np.ndarray:
        return self.T_base_world @ T_world

    # ------------------------------------------------------------------
    def clip_workspace(self, pos_base: np.ndarray) -> tuple[np.ndarray, bool]:
        lo = np.array(config.WORKSPACE_MIN)
        hi = np.array(config.WORKSPACE_MAX)
        clipped = np.clip(pos_base, lo, hi)
        return clipped, bool(np.any(np.abs(clipped - pos_base) > 1e-9))

    # ------------------------------------------------------------------
    def solve(self, targets: np.ndarray, rot_targets: np.ndarray,
              init_q=None, orientation_mode: str = "free") -> tuple[np.ndarray, np.ndarray]:
        """对每个目标位姿解一次 IK。

        targets: (n,3) 位置（基座系）；rot_targets: (n,3,3) 姿态。
        返回 (qpos (n,nq), 位置误差 (n,))。

        orientation_mode 决定姿态权重序列：
          free   姿态权重逐级降到 0，位置优先
          keep   姿态权重保持，不放松（解不出来就失败）
          fixed  姿态权重恒定（rot_targets 已由调用方统一）
        """
        n = len(targets)
        q_out = np.zeros((n, self.nq))
        err = np.zeros(n)

        # 姿态权重序列。注意：不能设 0——实测 mink 的 FrameTask 在
        # orientation_cost=0 时会整个失效（位置误差反而从 0 涨到 93mm），
        # 1e-3 是"实质忽略姿态但任务仍有效"的最小值。
        cost_seq = (2.0, 0.5, 0.05, 1e-3) if orientation_mode != "keep" else (2.0,)

        self._reset_to_home()
        if init_q is not None:
            self.configuration.update(np.array(init_q, dtype=np.float64))
        q_prev = self.configuration.q.copy()

        for i in range(n):
            pos, was_clipped = self.clip_workspace(targets[i])
            target = mink.SE3.from_rotation_and_translation(
                _so3_from_matrix(rot_targets[i]), pos
            )
            self.tasks[0].set_target(target)

            # 逐级放松姿态权重，优先保证位置。
            # 每级都从 q_prev 出发（上一成功点），而不是从 home——
            # 从 home 出发会让相邻点解到不同分支上，关节角跳变。
            best_q = None
            best_err = float("inf")
            for ori_cost in cost_seq:
                self.tasks[0].set_orientation_cost(ori_cost)
                self._reset_to_home()
                self.configuration.update(q_prev)
                try:
                    for _ in range(80):
                        vel = mink.solve_ik(
                            self.configuration,
                            self.tasks,
                            1e-2,
                            self.solver,
                            limits=self.limits,
                        )
                        self.configuration.integrate_inplace(vel, 1e-2)
                        if np.linalg.norm(vel) < 1e-5:
                            break
                except Exception as exc:
                    if not self._warned:
                        print(f"[retarget] IK 求解异常: {type(exc).__name__}: {exc}")
                        self._warned = True
                    continue
                self.data.qpos[:] = self.configuration.q
                mujoco.mj_kinematics(self.model, self.data)
                e = float(np.linalg.norm(self.data.site_xpos[self.tcp_sid] - pos))
                if e < best_err:
                    best_err, best_q = e, self.configuration.q.copy()
                if e < 0.005:
                    break
            self.tasks[0].set_orientation_cost(2.0)

            if best_q is None:
                best_q = q_prev.copy()
                best_err = float("inf")
            q_out[i] = best_q
            # 只有解得好的点才作为下一条轨迹的起点，防止坏点污染后续
            if best_err < config.IK_OK_TOL:
                q_prev = best_q
            mujoco.mj_kinematics(self.model, self.data)
            err[i] = best_err

        return q_out, err

    # ------------------------------------------------------------------
    def retarget(
        self,
        world_pos: np.ndarray,
        world_rot: np.ndarray,
        times: np.ndarray,
        gripper: np.ndarray | None = None,
        scale: float = 1.0,
        orientation_mode: str = "free",
    ) -> RetargetResult:
        """主入口。世界系轨迹 → 机器人关节轨迹。

        orientation_mode:
          "free"    姿态只作弱约束，够不到就放弃姿态（推荐）
          "keep"    尽量跟随原姿态（手持工具与机器人末端形态一致时才用）
          "fixed"   全程用固定姿态（工具朝下，最稳）
        """
        n = len(world_pos)
        if n == 0:
            return RetargetResult(False, np.zeros((0, self.nq)), np.zeros(0),
                                  np.zeros((0, 3)), np.zeros(0), np.zeros(0),
                                  {"reason": "empty"})

        # 1) 世界系 → 基座系
        base_pos = np.zeros((n, 3))
        base_rot = np.zeros((n, 3, 3))
        for i in range(n):
            T = np.eye(4)
            T[:3, :3] = world_rot[i]
            T[:3, 3] = world_pos[i]
            Tb = self.world_to_base(T)
            base_pos[i] = Tb[:3, 3]
            base_rot[i] = Tb[:3, :3]

        # 2) 平移缩放（只缩放平移，保持旋转语义）
        if abs(scale - 1.0) > 1e-6:
            base_pos = base_pos * scale

        # 3) 姿态策略
        if orientation_mode == "fixed":
            _, home_rot = self.fk(np.array(self.model.key_qpos[0]))
            base_rot = np.tile(home_rot, (n, 1, 1))

        # 4) 重定时：速度/加速度限幅
        new_t, speed_ok = self._retime(base_pos, times)

        # 5) IK
        qpos, err = self.solve(base_pos, base_rot, orientation_mode=orientation_mode)

        # 6) 夹爪
        g = np.zeros(n) if gripper is None else np.asarray(gripper, dtype=np.float64)

        stats = {
            "n": n,
            "ee_err_mean": float(err.mean()),
            "ee_err_max": float(err.max()),
            "ik_fail": int((err > config.IK_OK_TOL).sum()),
            "retimed": bool(speed_ok),
            "duration_in": float(times[-1] - times[0]) if n > 1 else 0.0,
            "duration_out": float(new_t[-1] - new_t[0]) if n > 1 else 0.0,
            "scale": scale,
            "orientation_mode": orientation_mode,
            "workspace_min": config.WORKSPACE_MIN,
        }
        ok = stats["ik_fail"] <= max(1, int(config.IK_FAIL_RATIO * n))
        return RetargetResult(ok, qpos, new_t, base_pos, err, g, stats)

    # ------------------------------------------------------------------
    def _retime(self, pos: np.ndarray, times: np.ndarray) -> tuple[np.ndarray, bool]:
        """按速度/加速度上限重新分配时间戳。"""
        n = len(pos)
        if n < 2:
            return times.copy(), True

        dt_in = np.diff(times)
        dt_in = np.where(dt_in < 1e-6, config.MIN_SEGMENT_DT, dt_in)
        seg = np.linalg.norm(np.diff(pos, axis=0), axis=1)

        dt_out = np.maximum(dt_in, seg / config.MAX_EE_SPEED)
        # 加速度限制：相邻段速度变化不超过 MAX_EE_ACCEL
        v = seg / dt_out
        for i in range(1, len(v)):
            dv = abs(v[i] - v[i - 1])
            if dv > config.MAX_EE_ACCEL * dt_out[i]:
                v[i] = v[i - 1] + np.sign(v[i] - v[i - 1]) * config.MAX_EE_ACCEL * dt_out[i]
                if v[i] > 1e-6:
                    dt_out[i] = seg[i] / v[i]
        dt_out = np.maximum(dt_out, config.MIN_SEGMENT_DT)

        t = np.concatenate([[0.0], np.cumsum(dt_out)])
        changed = bool(np.any(np.abs(dt_out - dt_in) > 1e-3))
        return t, not changed

    # ------------------------------------------------------------------
    def fk(self, qpos: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """正运动学：关节角 → 末端位姿（基座系）。"""
        self.data.qpos[:] = qpos
        mujoco.mj_kinematics(self.model, self.data)
        return self.data.site_xpos[self.tcp_sid].copy(), self.data.site_xmat[self.tcp_sid].reshape(3, 3).copy()

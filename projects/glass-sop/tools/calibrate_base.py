"""机器人基座标定：确定「tag 世界系 → 机器人基座系」的变换。

为什么必须做：轨迹是在 tag 世界系里测的（原点是桌面 origin tag），
机器人基座在哪是物理摆放决定的。不做这一步，轨迹会整体偏移，
末端落在工作空间外，IK 全部失败。

两种方式：
  --measure  已知基座相对 origin tag 的摆放（最简单，现场推荐）
  --fit      给若干「tag 世界系位姿 ↔ 机器人实际末端位姿」对应点，最小二乘求变换

用法：
    # 现场最常用：基座在 origin tag 后方 30cm、左侧 10cm、高 0（桌面）
    python tools/calibrate_base.py --measure --offset -0.30 -0.10 0.0 --yaw 0

    # 或者手动摆放一次，用三点拟合
    python tools/calibrate_base.py --fit pairs.json

输出 data/calib/base_pose.json，服务端启动时自动读取。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import config  # noqa: E402


def rot_z(yaw_deg: float) -> np.ndarray:
    a = np.deg2rad(yaw_deg)
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def measure(offset, yaw_deg: float) -> np.ndarray:
    """基座在 tag 世界系中的位姿已知 → 直接写出 T_base_world。

    offset: 基座原点在 tag 世界系中的位置（米）。
    yaw_deg: 基座绕竖直轴的朝向（度，0 表示基座 x 轴与 tag x 轴同向）。
    """
    T_world_base = np.eye(4)
    T_world_base[:3, :3] = rot_z(yaw_deg)
    T_world_base[:3, 3] = np.array(offset, dtype=np.float64)
    return np.linalg.inv(T_world_base)


def fit(pairs: list[dict]) -> np.ndarray:
    """由对应点求 T_base_world（Kabsch / Umeyama）。

    pairs: [{"world": [x,y,z], "base": [x,y,z]}, ...]  至少 3 组，建议 4+ 组
    """
    Pw = np.array([p["world"] for p in pairs], dtype=np.float64)
    Pb = np.array([p["base"] for p in pairs], dtype=np.float64)
    if len(Pw) < 3:
        raise SystemExit("至少需要 3 组对应点")

    cw, cb = Pw.mean(0), Pb.mean(0)
    H = (Pw - cw).T @ (Pb - cb)
    U, S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    D = np.diag([1, 1, d])
    Rm = Vt.T @ D @ U.T
    t = cb - Rm @ cw

    T = np.eye(4)
    T[:3, :3] = Rm
    T[:3, 3] = t
    err = np.linalg.norm((Rm @ Pw.T).T + t - Pb, axis=1)
    print(f"[base] 拟合残差 mean={err.mean()*1000:.2f}mm max={err.max()*1000:.2f}mm")
    return T


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--measure", action="store_true")
    ap.add_argument("--offset", nargs=3, type=float, default=[-0.30, 0.0, 0.0])
    ap.add_argument("--yaw", type=float, default=0.0)
    ap.add_argument("--fit", default="")
    ap.add_argument("--print", action="store_true", help="只打印当前标定，不写文件")
    args = ap.parse_args()

    if args.print:
        if not config.BASE_POSE_FILE.exists():
            print("尚未标定，服务端使用默认摆放")
            return
        d = json.loads(config.BASE_POSE_FILE.read_text(encoding="utf-8"))
        print(json.dumps(d, indent=2, ensure_ascii=False))
        return

    if args.fit:
        pairs = json.loads(Path(args.fit).read_text(encoding="utf-8"))
        T = fit(pairs)
    elif args.measure:
        T = measure(args.offset, args.yaw)
    else:
        ap.error("需要 --measure 或 --fit")

    config.BASE_POSE_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.BASE_POSE_FILE.write_text(json.dumps({
        "T_base_world": T.tolist(),
        "method": "fit" if args.fit else "measure",
        "offset": args.offset,
        "yaw_deg": args.yaw,
    }, indent=2), encoding="utf-8")
    print(f"[base] 已写入 {config.BASE_POSE_FILE}")
    print(f"[base] T_base_world =\n{np.array2string(T, precision=4, suppress_small=True)}")
    print("[base] 重启服务端后生效")


if __name__ == "__main__":
    main()

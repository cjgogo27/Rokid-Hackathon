"""全局配置。所有可调参数集中在这里，方便现场快速改。"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SESSIONS = DATA / "sessions"
CALIB = DATA / "calib"
MODELS = DATA / "models"
WEB = ROOT / "web"

PIPER_SCENE = MODELS / "piper" / "scene.xml"

# ---------------------------------------------------------------- 渲染
# EGL 走 GPU/核显离屏；无显示环境也能跑。OSMesa 是纯 CPU 兜底。
RENDER_GL = os.environ.get("MUJOCO_GL", "egl")
RENDER_W = int(os.environ.get("SOP_RENDER_W", "640"))
RENDER_H = int(os.environ.get("SOP_RENDER_H", "360"))
RENDER_FPS = int(os.environ.get("SOP_RENDER_FPS", "15"))

# ---------------------------------------------------------------- 追踪
# tag 字典：OpenCV 自带 DICT_4X4_50，id 0 留给桌面参考 tag（世界原点）。
ARUCO_DICT = "DICT_4X4_50"
TAG_ID_ORIGIN = 0          # 桌面/工位参考 tag，定义世界坐标系
TAG_ID_TOOL = 1            # 手持工具上的 tag
TAG_ID_OBJECT = 2          # 目标物体上的 tag（用于物体闭环）

# tag 实际边长（米）。打印后务必实测，填在这里。
TAG_SIZE_M = {
    TAG_ID_ORIGIN: float(os.environ.get("SOP_TAG_ORIGIN_M", "0.16")),
    TAG_ID_TOOL: float(os.environ.get("SOP_TAG_TOOL_M", "0.06")),
    TAG_ID_OBJECT: float(os.environ.get("SOP_TAG_OBJECT_M", "0.06")),
}

# 相机内参。None 表示"用假设内参"，链路能跑但精度低。
# 现场标定后写入 data/calib/camera.json 即可自动生效。
CALIB_FILE = CALIB / "camera.json"

# ---------------------------------------------------------------- 重定向
# 机器人基座在世界系中的位姿（4x4 齐次矩阵，行主序）。
# 由 tools/calibrate_base.py 生成；None 表示用默认摆放。
BASE_POSE_FILE = CALIB / "base_pose.json"

# 轨迹重定时
MAX_EE_SPEED = 0.25        # m/s，末端线速度上限（安全）
MAX_EE_ACCEL = 1.0         # m/s^2
MIN_SEGMENT_DT = 0.05      # s，轨迹点最小时间间隔

# 工作空间裁剪（机器人基座系，米）
# 下限按 Piper 实测可达性定：z<0.08 且 x<0.3 时关节 5 撞限位，够不到。
# 真实场景请把 tag 贴在工具上方 10cm 以上，而不是贴桌面。
WORKSPACE_MIN = (-0.15, -0.45, 0.08)
WORKSPACE_MAX = (0.62, 0.45, 0.60)

# IK 位置误差判定（米）
IK_OK_TOL = 0.02           # 单点可接受误差
IK_FAIL_RATIO = 0.15       # 允许的失败点比例上限

# 默认姿态策略：
#   fixed  全程用机器人 home 姿态，只跟位置（最稳，推荐）
#   free   姿态权重逐级放松，位置优先
#   keep   硬跟手持工具姿态（手持工具与末端形态一致时才可用）
# 手持 tag 平躺桌面时法向朝上，机器人末端做不到这个姿态，keep 必然失败。
ORIENTATION_MODE = os.environ.get("SOP_ORIENTATION_MODE", "fixed")

# ---------------------------------------------------------------- 服务
HOST = os.environ.get("SOP_HOST", "0.0.0.0")
PORT = int(os.environ.get("SOP_PORT", "8765"))
# 现场必须确认：调试期眼镜能否访问任意公网 WSS。
PUBLIC_WS_HINT = os.environ.get("SOP_PUBLIC_WS", "")

# 关键帧落盘
SAVE_KEYFRAMES = True
JPEG_QUALITY = 80

for _d in (SESSIONS, CALIB):
    _d.mkdir(parents=True, exist_ok=True)

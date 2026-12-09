"""GlassSOP 服务端包。

重要：MUJOCO_GL 必须在任何模块 import mujoco 之前设置好，
所以放在包入口而不是 sim.py 里（sim.py 被 import 时 mujoco 可能已经加载）。
"""
import os

# EGL 走 GPU/核显离屏渲染，无显示环境也能跑；OSMesa 是纯 CPU 兜底。
os.environ.setdefault("MUJOCO_GL", "egl")

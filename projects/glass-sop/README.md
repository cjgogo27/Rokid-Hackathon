# GlassSOP

**看着你做一遍，自动产出可执行的操作手册和机器人示教轨迹。**

戴 Rokid 乐奇 AI 眼镜做一遍装配/维修/实验，眼镜持续看你的手，实时识别步骤，
本地同步生成带关键帧的操作手册（SOP），同时把工具的 6DoF 轨迹重定向给机器人复现。

一条采集管线，两个出口：

```
眼镜抓帧 ──► 端侧帧差预筛 ──► 关键帧 ──┬──► 多模态判定 ──► 步骤归并 ──► SOP 文档
                                        │                                    │
                                        └──► ArUco/PnP ──► 6DoF 轨迹 ──► IK 重定向 ──► 机器人复现
```

## 快速开始（不需要眼镜）

```bash
pip install -r requirements.txt
python tools/fetch_model.py        # 下载 Piper 机器人模型（约 30MB）
./run.sh --demo                    # 启动服务端 + 自动灌入合成数据
```

浏览器打开 `http://127.0.0.1:8765/`，会看到眼镜视角、仿真机械臂、实时生成的步骤。

分步执行：

```bash
./run.sh                                              # 终端 1：服务端
python tools/mock_glasses.py --synthetic --frames 14  # 终端 2：模拟眼镜端
curl http://127.0.0.1:8765/api/export/html -o SOP.html
```

## 用真眼镜

AIUI 强制 WSS 且**局域网直连官方标注 unsupported**，所以必须走公网隧道：

```bash
./run.sh --tunnel     # 起 Cloudflare 隧道，输出 wss://xxx.trycloudflare.com
```

然后：

1. 把 `glasses/` 目录用 `aix` 打包上传到 AIUI Studio
2. 眼镜端打开智能体，填 `wss://xxx.trycloudflare.com/ws/glasses`，任务名可留空
3. 单击开始记录；**单击 = 手动打一个关键帧**（漏步时补标用）
4. 结束时在看板点「导出 SOP」

没有 `cloudflared` 可以用 `ngrok http 8765`，或者用任何能提供 wss 域名的工具。

## 目录

```
glasses/            眼镜端 AIUI 智能体（Ink 页面 + JS 库）
  lib/capture.js      getUserMedia → grabFrame → 缩放 → JPEG 编码
  lib/keyframe.js     端侧帧差预筛（决定什么时候算一个关键帧）
  lib/llm.js          内置多模态模型判定，串行队列
  lib/transport.js    WSS 上传 + 自动重连 + 背压
  lib/headpose.js     头部 3DoF 姿态
  pages/              index（配置） + capture（采集与 HUD）
server/             本地服务端（Python）
  tracker.py          ArUco 检测 + PnP + 世界系变换
  retarget.py         mink IK 重定向、速度限幅、失败降级
  sim.py              MuJoCo 离屏渲染（EGL/OSMesa，CPU 也能跑）
  sop.py              步骤归并 + Markdown/HTML 导出
  app.py              FastAPI：WSS 收帧 + REST + 看板
web/index.html      本地看板（给评委看的主界面）
tools/              tag 生成、相机标定、基座标定、端到端模拟器
```

## 必须知道的六个约束

**1. tag 是命脉。** 三张 tag：id0（16cm，贴桌面/工位，定义世界原点）、
id1（6cm，贴手持工具）、id2（6cm，贴目标物体）。打印后**务必用尺子量实际边长**，
填进 `server/config.py` 的 `TAG_SIZE_M`。换桌面只需重贴 id0，30 秒，不用重标定。

```bash
python tools/make_tags.py   # 生成 data/tags/ 下的 A4 打印页
```

**2. 相机内参要按 `grabFrame` 流单独标定。** `takePhoto` 的各模式
（default 3024×4032 / telephoto 2016×1512 / wide 2016×2688）和 `grabFrame`
的视频流可能不是同一光学路径。不标定也能跑（用假设内参 fx≈0.9W），但精度不够做精密插装。

```bash
python tools/calibrate.py --images data/calib/raw   # 15-20 张棋盘格
```

**3. 基座位置必须标定，否则 IK 全失败。** 轨迹是在 tag 世界系测的，
机器人基座摆在哪是物理事实。不标定轨迹会整体偏移、落在工作空间外。

```bash
# 基座在 origin tag 后方 25cm、左侧 30cm、朝向与 tag 一致
python tools/calibrate_base.py --measure --offset -0.25 0.30 0 --yaw 0
```

**4. 姿态策略默认 `fixed`。** 手持 tag 平躺在桌面时法向朝上，
机器人末端做不到这个姿态，硬跟姿态 IK 必然失败（实测 14/14 点失败）。
`fixed` 只跟位置不跟姿态，最稳。详见 `server/config.py` 的 `ORIENTATION_MODE`。

**5. tag 要贴高一点。** Piper 在桌面高度（z<0.08m）且 x<0.3m 时够不到
（关节 5 撞限位，实测误差 20–74mm）。把 tag 贴在工具上方 12cm 以上。

**6. 端侧只有 WebNN + 无 SIMD 的 WASM，跑不了 VLM。** 判定走 AIUI 内置
`LanguageModel`（云侧）。所以这不是端侧推理，是"端侧廉价预筛 + 云端理解"。

## 性能参考

CPU-only（i9，无 GPU）实测：

| 环节 | 耗时 |
| --- | --- |
| MuJoCo 离屏渲染 640×360 | 约 6 fps（EGL 软件光栅化） |
| ArUco 检测 + PnP | 5–15 ms/帧 |
| IK 求解（11 点） | 约 1 s |
| 整条链路端到端 | 亚秒级 |

渲染慢是 CPU 光栅化的上限，所以回放用抽帧而非逐帧渲染。

## 现场清单

**出发前带**：

- tag 打印件（3 张）+ 硬纸板垫底 + 棋盘格标定板
- 笔记本 + 充电器 + 插排
- **一段录屏**（完整流程演示视频）—— 现场任何环节崩了都能放这个保底

**现场必问官方**：

1. 调试期眼镜能否访问任意公网 WSS
2. 相机持续视频流的真实帧率
3. 眼镜型号、能否连现场 Wi-Fi
4. 提交物具体要求、评分权重
5. 能否自带外设、有无电源和桌面

**风险降级顺序**：真机臂 → MuJoCo 仿真；实时跟随 → 离线采集 + 回放；
wss 中继 → BLE 直连（但 BLE 传不了图像，只能传关节角和事件）。

## 已知局限

- **不做训练。** 只做"人做一遍 → 机器复现"这条确定性链路。数据落成
  LeRobot 格式可以拿去训策略，但那是后续的事。
- **开环复现。** 机器人没有力反馈，抓取成败取决于物体是否在原位。
  物体也贴 tag 可以做"物体闭环"：先测物体当前位姿，轨迹按位姿差做相对变换。
- **需要 tag。** 免 marker 方案（MediaPipe 手部关键点）精度低一个数量级，
  只适合演示，不适合精密操作。
- **文档质量取决于多模态判定。** 漏步或合并步骤时，靠单击手动补标兜底。
  导出里会标出低置信度步骤供人工复核。

## 许可

- Piper 模型来自 [mujoco_menagerie](https://github.com/google-deepmind/mujoco_menagerie)（BSD-3-Clause）
- 依赖：mujoco（Apache-2.0）、mink（Apache-2.0）、OpenCV（Apache-2.0）
- 竞赛演示无碍；日后自己开源需注意 AprilTag 等组件的许可

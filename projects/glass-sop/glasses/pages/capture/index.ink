<script type="application/json" def>
{
  "navigationBarTitleText": "记录中"
}
</script>

<script setup>
import wx from 'wx';
import { FrameGrabber, grabGraySmall } from '../../lib/capture.js';
import { KeyframeDetector } from '../../lib/keyframe.js';
import { createJudge, getErrorMessage } from '../../lib/llm.js';
import { Transport } from '../../lib/transport.js';
import { HeadPose } from '../../lib/headpose.js';
import { getTaskHint } from '../../lib/settings.js';

// 感知循环必须跑在打开的 Page 里：Agent Worker 不提供媒体采集和 UI。
// 官方限制：lifetime 只支持 instant / foreground。

const POLL_MS = 220;          // 预筛轮询间隔
const UPLOAD_WIDTH = 640;     // 上传前缩到这个宽度
const UPLOAD_QUALITY = 0.7;
const JUDGE_FRAMES = 2;       // 每次判定用几帧
const MAX_PENDING = 2;        // 待判定队列上限，避免堆积

function nowMs() {
  return Date.now();
}

function shortTime() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

export default {
  data: {
    state: 'starting',       // starting | ready | recording | ending | error
    netState: 'idle',        // idle | connecting | open | closed
    stepCount: 0,
    keyCount: 0,
    trajCount: 0,
    lastTitle: '',
    nextHint: '',
    warnText: '',
    statusLine: '正在启动…',
    errorText: '',
    elapsed: 0,
  },

  onLoad(query) {
    this.url = (query && query.url) || '';
    this.taskHint = getTaskHint() || '';
    this.grabber = new FrameGrabber();
    this.detector = new KeyframeDetector();
    this.judge = createJudge();
    this.head = new HeadPose(30);
    this.transport = null;
    this.loopTimer = null;
    this.tickTimer = null;
    this.pending = 0;
    this.recentBlobs = [];
    this.prevTitle = '';
    this.startedAt = nowMs();
    this.stopped = false;
    this.setData({ state: 'starting', statusLine: '打开相机…' });
  },

  async onShow() {
    try {
      await this.grabber.open();
      this.head.start();
      this.setData({ state: 'ready', statusLine: '单击开始记录' });
    } catch (error) {
      this.fail(`相机打开失败：${getErrorMessage(error)}`);
      return;
    }
    this.connect();
    this.tickTimer = setInterval(() => {
      this.setData({ elapsed: Math.floor((nowMs() - this.startedAt) / 1000) });
    }, 1000);
  },

  onHide() {
    // 页面不可见时停掉循环，避免后台偷跑（官方不支持 background 采集）
    this.pauseLoop();
  },

  onUnload() {
    this.stopped = true;
    this.pauseLoop();
    if (this.tickTimer) clearInterval(this.tickTimer);
    if (this.transport) this.transport.close();
    this.grabber.close();
    this.head.stop();
    this.judge.destroy();
  },

  // ------------------------------------------------------------ 连接
  connect() {
    if (!this.url) {
      this.setData({ netState: 'closed', warnText: '未配置服务端地址' });
      return;
    }
    const t = new Transport(this.url);
    this.transport = t;
    t.on('state', (s) => {
      this.setData({ netState: s });
      if (s === 'open' && this.data.state === 'ready') {
        this.setData({ statusLine: '已连接 · 单击开始' });
        t.send({ type: 'hello', task_hint: this.taskHint });
      }
    });
    t.on('ack', (msg) => {
      this.setData({
        keyCount: msg.seq + 1,
        stepCount: msg.steps,
        trajCount: this.data.trajCount,
      });
    });
    t.on('keyframe', (msg) => {
      this.setData({ stepCount: (msg.steps || []).length, trajCount: msg.traj_len || 0 });
    });
    t.on('error', (e) => {
      this.setData({ warnText: `网络：${e}` });
    });
    t.connect();
  },

  // ------------------------------------------------------------ 循环
  startLoop() {
    if (this.loopTimer) return;
    this.detector.reset();
    this.startedAt = nowMs();
    this.setData({ state: 'recording', statusLine: '记录中' });
    const tick = async () => {
      if (this.stopped || this.data.state !== 'recording') return;
      try {
        await this.pollOnce();
      } catch (error) {
        this.setData({ warnText: `采集：${getErrorMessage(error)}` });
      }
      if (!this.stopped && this.data.state === 'recording') {
        this.loopTimer = setTimeout(tick, POLL_MS);
      }
    };
    this.loopTimer = setTimeout(tick, 0);
  },

  pauseLoop() {
    if (this.loopTimer) {
      clearTimeout(this.loopTimer);
      this.loopTimer = null;
    }
  },

  async pollOnce() {
    const small = await grabGraySmall(this.grabber, 96);
    const res = this.detector.update(small.gray, nowMs());
    if (!res.trigger) return;

    // 背压：网络堵或判定排队太长就跳过，宁可少采也不要积压
    if (!this.transport || !this.transport.isOpen) {
      this.setData({ warnText: '网络未就绪，关键帧已丢弃' });
      return;
    }
    if (this.transport.congested || this.pending >= MAX_PENDING) {
      return;
    }

    const frame = await this.grabber.grab(UPLOAD_WIDTH, UPLOAD_QUALITY);
    if (!frame) return;      // 上一次编码还没完

    this.recentBlobs.push(frame.blob);
    if (this.recentBlobs.length > JUDGE_FRAMES) this.recentBlobs.shift();

    const imu = this.head.get();
    const trigger = res.reason;

    // 先立刻上传（保证轨迹不丢），判定结果随后补发
    this.transport.send({
      type: 'keyframe',
      jpeg: await this.blobToB64(frame.blob),
      imu,
      trigger,
      judgement: null,
    });

    // 端侧判定（串行，可能慢）
    this.pending += 1;
    this.judge
      .judge(this.recentBlobs.slice(), { taskHint: this.taskHint, prevTitle: this.prevTitle })
      .then((j) => {
        if (!j || this.stopped) return;
        if (j.step_title) this.prevTitle = j.step_title;
        this.setData({
          lastTitle: j.step_title || this.data.lastTitle,
          nextHint: j.next_hint || '',
          warnText: j.error || '',
        });
        if (this.transport && this.transport.isOpen) {
          this.transport.send({ type: 'judgement', judgement: j });
        }
      })
      .catch((error) => {
        this.setData({ warnText: `判定失败：${getErrorMessage(error)}` });
      })
      .finally(() => {
        this.pending = Math.max(0, this.pending - 1);
      });
  },

  async blobToB64(blob) {
    const buf = await blob.arrayBuffer();
    const bytes = new Uint8Array(buf);
    const chunk = 0x8000;
    let bin = '';
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(bin);
  },

  // ------------------------------------------------------------ 交互
  onKeyUp(event) {
    const key = event && event.key;
    if (event && event.preventDefault && key === 'Enter') event.preventDefault();
    if (this.stopped) return;
    if (Date.now() - (this.loadedAt || 0) < 800) return;

    if (key === 'Enter') {
      if (this.data.state === 'ready') {
        this.startLoop();
      } else if (this.data.state === 'recording') {
        // 单击 = 强制打一个关键帧（漏步时人工补标）
        this.manualKey();
      }
    }
  },

  async manualKey() {
    try {
      const small = await grabGraySmall(this.grabber, 96);
      this.detector.force(small.gray, nowMs());
      this.setData({ statusLine: '已手动打标' });
    } catch (error) {
      this.setData({ warnText: `打标失败：${getErrorMessage(error)}` });
    }
  },

  async finish() {
    if (this.data.state === 'ending') return;
    this.setData({ state: 'ending', statusLine: '正在生成…' });
    this.pauseLoop();
    // 等判定队列排空
    for (let i = 0; i < 40 && this.pending > 0; i += 1) {
      await new Promise((r) => setTimeout(r, 250));
    }
    if (this.transport && this.transport.isOpen) {
      this.transport.send({ type: 'end' });
    }
    this.setData({
      state: 'ready',
      statusLine: `完成 · ${this.data.stepCount} 步 · 双击导出`,
    });
  },

  fail(message) {
    this.stopped = true;
    this.pauseLoop();
    this.setData({ state: 'error', errorText: message, statusLine: '出错' });
  },
};
</script>

<page>
  <view class="hud">
    <!-- 第一行：状态 + 计数。HUD 只有 480x352 单绿，必须极简 -->
    <view class="line1">
      <text class="state">● {{state==='recording' ? 'REC' : (state==='ready' ? 'READY' : state)}}</text>
      <text class="count">{{stepCount}}步 · {{keyCount}}帧 · {{trajCount}}点</text>
      <text class="net {{netState}}">{{netState==='open' ? 'LINK' : 'OFF'}}</text>
    </view>

    <!-- 第二行：当前步骤 -->
    <text class="title" ink:if="{{lastTitle}}">{{lastTitle}}</text>
    <text class="title dim" ink:else>等待识别…</text>

    <!-- 第三行：下一步预判 / 错误提示 -->
    <text class="hint" ink:if="{{warnText}}">⚠ {{warnText}}</text>
    <text class="hint" ink:elif="{{nextHint}}">→ {{nextHint}}</text>

    <text class="status">{{statusLine}} · {{elapsed}}s</text>
    <text class="err" ink:if="{{errorText}}">{{errorText}}</text>
  </view>
</page>

<style>
.hud {
  width: 100%;
  height: 100%;
  padding: 14px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  box-sizing: border-box;
}
.line1 {
  display: flex;
  flex-direction: row;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}
.state { font-size: 15px; font-weight: 700; color: #fff; }
.count { font-size: 13px; color: rgba(255,255,255,0.8); }
.net { font-size: 11px; color: rgba(255,255,255,0.35); }
.net.open { color: rgba(255,255,255,0.85); }
.title { font-size: 19px; font-weight: 600; color: #fff; line-height: 26px; }
.title.dim { color: rgba(255,255,255,0.4); font-weight: 400; }
.hint { font-size: 14px; color: rgba(255,255,255,0.75); line-height: 20px; }
.status { font-size: 12px; color: rgba(255,255,255,0.5); margin-top: auto; }
.err { font-size: 12px; color: #ff6b6b; }
</style>

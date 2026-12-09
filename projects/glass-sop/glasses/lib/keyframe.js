// 端侧关键帧预筛。
//
// 目的：眼镜端不能每帧都问大模型（一个 session 同时只能一个活跃请求，
// 且 base64 上行是主要延迟来源）。所以先用纯 JS 算帧差，只在"画面真的变了"
// 时才抽帧上传。
//
// 触发条件（满足任一）：
//   1. 帧差突变：与上一关键帧的差异超过阈值
//   2. 稳定后变化：运动停止（说明一个动作做完了）且画面与上一关键帧不同
//   3. 兜底：距上次关键帧超过 maxInterval

export const DEFAULTS = {
  diffThreshold: 0.16,     // 归一化平均绝对差（0~1），超过即认为画面明显变化
  motionThreshold: 0.035,  // 帧间运动量，低于此值视为"静止"
  settleFrames: 4,         // 连续静止多少帧算"动作完成"
  minIntervalMs: 1200,     // 两次关键帧最小间隔
  maxIntervalMs: 9000,     // 兜底：最长间隔
};

export class KeyframeDetector {
  constructor(options = {}) {
    this.opt = Object.assign({}, DEFAULTS, options);
    this.prevGray = null;
    this.prevKeyGray = null;
    this.lastKeyAt = 0;
    this.stillCount = 0;
    this.lastMotion = 0;
  }

  reset() {
    this.prevGray = null;
    this.prevKeyGray = null;
    this.lastKeyAt = 0;
    this.stillCount = 0;
  }

  static meanAbsDiff(a, b) {
    if (!a || !b || a.length !== b.length) return 1;
    let sum = 0;
    for (let i = 0; i < a.length; i += 1) sum += Math.abs(a[i] - b[i]);
    return sum / (a.length * 255);
  }

  // 输入一帧低分辨率灰度图，返回 { trigger, reason, motion, diffFromKey }
  update(gray, nowMs) {
    const opt = this.opt;
    const motion = this.prevGray ? KeyframeDetector.meanAbsDiff(gray, this.prevGray) : 0;
    const diffFromKey = this.prevKeyGray
      ? KeyframeDetector.meanAbsDiff(gray, this.prevKeyGray)
      : 1;

    if (motion < opt.motionThreshold) this.stillCount += 1;
    else this.stillCount = 0;

    const sinceKey = nowMs - this.lastKeyAt;
    const cooled = sinceKey >= opt.minIntervalMs;

    let trigger = false;
    let reason = '';

    if (!this.prevKeyGray) {
      trigger = true;                       // 第一帧必采
      reason = 'first';
    } else if (cooled && diffFromKey > opt.diffThreshold * 1.6) {
      trigger = true;                       // 画面大幅变化
      reason = 'big-change';
    } else if (cooled && this.stillCount >= opt.settleFrames && diffFromKey > opt.diffThreshold) {
      trigger = true;                       // 动作做完并稳定
      reason = 'settled';
    } else if (sinceKey >= opt.maxIntervalMs && diffFromKey > 0.06) {
      trigger = true;                       // 兜底
      reason = 'timeout';
    }

    this.prevGray = gray;
    this.lastMotion = motion;

    if (trigger) {
      this.prevKeyGray = gray;
      this.lastKeyAt = nowMs;
      this.stillCount = 0;
    }
    return { trigger, reason, motion, diffFromKey };
  }

  // 外部强制打标（镜腿单击 / 语音"好了"）
  force(gray, nowMs) {
    this.prevKeyGray = gray || this.prevKeyGray;
    this.lastKeyAt = nowMs;
    this.stillCount = 0;
    return { trigger: true, reason: 'manual', motion: this.lastMotion, diffFromKey: 0 };
  }
}

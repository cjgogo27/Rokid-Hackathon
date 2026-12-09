// 头部姿态（3DoF）。用于：
//   1. 给关键帧打姿态标签，便于后续判断"是否换了视角"
//   2. 桌面平面法向的兜底（重力方向），tag 被遮挡时仍能约束平面
//
// 官方约束：四元数顺序 [x,y,z,w]；首个读数前为 null，必须检查 hasReading。

export class HeadPose {
  constructor(frequency = 30) {
    this.frequency = frequency;
    this.sensor = null;
    this.quaternion = null;
    this.timestamp = null;
    this.available = false;
  }

  start() {
    if (typeof AbsoluteOrientationSensor === 'undefined') {
      this.available = false;
      return false;
    }
    try {
      this.sensor = new AbsoluteOrientationSensor({ frequency: this.frequency });
      this.sensor.addEventListener('reading', () => {
        if (this.sensor.hasReading && this.sensor.quaternion) {
          this.quaternion = Array.from(this.sensor.quaternion);
          this.timestamp = this.sensor.timestamp;
        }
      });
      this.sensor.addEventListener('error', () => {
        this.available = false;
      });
      this.sensor.start();
      this.available = true;
      return true;
    } catch (_) {
      this.available = false;
      return false;
    }
  }

  get() {
    return this.quaternion ? this.quaternion.slice() : null;
  }

  // 头部是否基本静止（用于辅助判断"动作完成"）
  isStill(threshold = 0.02) {
    if (!this.sensor || !this.sensor.hasReading) return true;
    const q = this.quaternion;
    const last = this._last;
    this._last = q;
    if (!last) return true;
    const d = Math.abs(q[0] - last[0]) + Math.abs(q[1] - last[1])
      + Math.abs(q[2] - last[2]) + Math.abs(q[3] - last[3]);
    return d < threshold;
  }

  stop() {
    if (this.sensor) {
      try { this.sensor.stop(); } catch (_) {}
    }
    this.sensor = null;
  }
}

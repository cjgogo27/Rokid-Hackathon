// 角速度单位 rad/s。每个动作都要求同一主轴先后向相反方向越过阈值。
export class GestureDetector {
  constructor(config) {
    this.config = config;
    this.stroke = null;
    this.quietSince = null;
    this.armed = false;
    this.cooldownUntil = 0;
  }

  feed(x, y, z, now) {
    if (![x, y, z].every(Number.isFinite)) return '';
    const scale = 180 / Math.PI;
    const rates = { x: x * scale, y: y * scale, z: z * scale };
    const { nodAxis, shakeAxis, nodDps, shakeDps } = this.config;
    const nod = rates[nodAxis] / nodDps;
    const shake = rates[shakeAxis] / shakeDps;
    const quiet = Math.max(Math.abs(x), Math.abs(y), Math.abs(z)) * scale < 18;

    if (this.stroke && now - this.stroke.started > 850) this.stroke = null;
    if (quiet) {
      if (this.quietSince === null) this.quietSince = now;
      if (now >= this.cooldownUntil && now - this.quietSince >= 150) this.armed = true;
      return '';
    }
    this.quietSince = null;
    if (!this.armed || now < this.cooldownUntil) return '';
    const kind = Math.abs(shake) > Math.abs(nod) ? 'shake' : 'nod';
    const rate = kind === 'shake' ? shake : nod;
    if (Math.abs(rate) < 1) return '';
    const direction = Math.sign(rate);

    if (!this.stroke || this.stroke.kind !== kind) {
      this.stroke = { kind, direction, started: now };
      return '';
    }
    if (direction === this.stroke.direction || now - this.stroke.started < 55) return '';
    this.stroke = null;
    this.armed = false;
    this.cooldownUntil = now + 550;
    return kind;
  }
}

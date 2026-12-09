<script def>
{ "navigationBarTitleText": "静默呼救" }
</script>

<script setup>
import { BRIDGE_URL, CONFIRM_MS, GYRO, SCAN_MS, SECOND_NOD_GAP_MS, TARGETS } from '../../lib/config.js';
import { GestureDetector } from '../../lib/gesture.js';
import { queueCall } from '../../lib/phone.js';

export default {
  data: {
    phase: 'scan', targets: TARGETS, activeIndex: 0, selected: '', heading: '选择号码',
    hint: '轮到目标时点头', modeLabel: BRIDGE_URL ? '手机联动' : '本机演练',
    source: '检测中', lastEvent: '尚无动作', eventCount: 0, peaks: '等待采样',
    gyroStatus: '', switchLabel: '切换到陀螺仪', details: false,
  },

  onLoad() {
    this.visible = false;
    this.session = 0;
    this.timer = null;
    this.guardTimer = null;
    this.gyro = null;
    this.lastStamp = null;
    this.useGyro = false;
    this.hasNative = false;
    this.held = false;
    this.lockedAt = 0;
    this.deadline = 0;
    this.nods = 0;
    this.shakes = 0;
    this.lastInputAt = -Infinity;
    try {
      if (typeof this.enableWorldAwareness === 'function') {
        this.enableWorldAwareness();
        this.hasNative = true;
      }
    } catch (error) {
      this.hasNative = false;
    }
    this.useGyro = !this.hasNative;
  },

  onShow() {
    if (this.visible) return;
    this.visible = true;
    this.setData({ details: false });
    this.beginScan(0);
    this.refreshSource();
  },
  onHide() { this.leave(); },
  onUnload() { this.leave(); },

  leave() {
    this.visible = false;
    this.session += 1;
    this.clearTimers();
    this.stopGyro();
    this.held = false;
  },
  clearTimers() {
    if (this.timer != null) clearTimeout(this.timer);
    if (this.guardTimer != null) clearTimeout(this.guardTimer);
    this.timer = null;
    this.guardTimer = null;
    this.held = false;
  },
  beginScan(index) {
    this.clearTimers();
    this.setData({ phase: 'scan', activeIndex: index, selected: '', heading: '选择号码', hint: '轮到目标时点头' });
    this.scheduleNext();
  },
  scheduleNext() {
    if (this.timer != null) clearTimeout(this.timer);
    if (!this.visible || this.data.details || this.data.phase !== 'scan') return;
    this.timer = setTimeout(() => this.beginScan((this.data.activeIndex + 1) % TARGETS.length), SCAN_MS);
  },

  // 手势横跨高亮切换边界时，尽量锁住动作开始时看到的号码。
  onHeadGestureStateChange(event) {
    if (!this.visible || this.useGyro || this.data.details || this.data.phase !== 'scan' || !event) return;
    if (event.state === 'start' && !this.held) {
      this.held = true;
      if (this.timer != null) clearTimeout(this.timer);
      this.guardTimer = setTimeout(() => this.releaseHighlight(), 1200);
    }
    if (event.state === 'cancel') this.releaseHighlight();
  },
  releaseHighlight() {
    if (!this.held) return;
    if (this.guardTimer != null) clearTimeout(this.guardTimer);
    this.held = false;
    this.scheduleNext();
  },
  onHeadGesture(event) {
    if (!this.visible || this.useGyro || !event) return;
    if (event.gesture !== 'nod' && event.gesture !== 'shake') return;
    if (Number.isFinite(event.timeStamp) && event.timeStamp > 0) {
      if (event.timeStamp === this.lastStamp) return;
      this.lastStamp = event.timeStamp;
    }
    this.handleGesture(event.gesture);
  },
  handleGesture(kind) {
    const now = performance.now();
    if (!this.visible) return;
    if (kind === 'nod') this.nods += 1;
    else this.shakes += 1;
    this.setData({ lastEvent: kind === 'nod' ? '点头 · nod' : '摇头 · shake',
      eventCount: this.nods + this.shakes });
    if (this.data.details) return;
    if (kind === 'shake') {
      if (this.data.phase === 'confirm') this.finish('已取消', '即将重新轮选');
      else this.releaseHighlight();
      return;
    }
    this.choose(now);
  },
  choose(now) {
    if (!this.visible || this.data.details) return;
    if (this.data.phase === 'scan') {
      if (now - this.lastInputAt < 450) return;
      this.clearTimers();
      this.lastInputAt = now;
      this.lockedAt = now;
      this.deadline = now + CONFIRM_MS;
      const label = TARGETS[this.data.activeIndex].label;
      this.setData({ phase: 'confirm', heading: '呼叫 ' + label + '？', selected: label,
        hint: '回正稍停，再点头确认 · 摇头取消' });
      this.timer = setTimeout(() => this.finish('确认超时', '已取消，即将重新轮选'), CONFIRM_MS);
      return;
    }
    if (this.data.phase !== 'confirm') return;
    if (now >= this.deadline) { this.finish('确认超时', '已取消，即将重新轮选'); return; }
    if (now - this.lockedAt < SECOND_NOD_GAP_MS) return;
    this.lastInputAt = now;
    this.sendSelection();
  },
  async sendSelection() {
    this.clearTimers();
    const label = this.data.selected;
    if (!BRIDGE_URL) { this.finish('已确认 ' + label, '本机演练完成 · 未拨号'); return; }
    const currentSession = this.session;
    this.setData({ phase: 'sending', heading: '正在提交 ' + label, hint: '等待手机联动服务' });
    const id = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 12);
    try {
      const result = await queueCall(label, id);
      if (!this.visible || this.session !== currentSession) return;
      this.finish(result.dryRun ? '演练指令已提交' : '拨号指令已提交',
        result.dryRun ? '手机演练模式 · 未拨号' : '通话状态请看手机');
    } catch (error) {
      if (this.visible && this.session === currentSession) {
        this.finish('未确认送达', String(error.message || error) + ' · 请查看手机');
      }
    }
  },
  finish(heading, hint) {
    this.clearTimers();
    this.setData({ phase: 'result', heading, hint });
    this.timer = setTimeout(() => this.beginScan(0), 3000);
  },

  toggleDetails() {
    if (!this.visible || this.data.phase === 'sending') return;
    const details = !this.data.details;
    this.clearTimers();
    this.session += 1;
    this.setData({ details, phase: 'scan', selected: '', peaks: '等待采样' });
    if (!details) this.beginScan(0);
    this.refreshSource();
  },
  switchSource() {
    if (!this.data.details || !this.hasNative) return;
    this.useGyro = !this.useGyro;
    this.refreshSource();
  },
  refreshSource() {
    this.stopGyro();
    this.setData({ source: this.useGyro ? '陀螺仪' : '内置头动',
      switchLabel: this.hasNative ? (this.useGyro ? '切换到内置头动' : '切换到陀螺仪') : '仅陀螺仪可用',
      gyroStatus: '' });
    if (this.useGyro || this.data.details) this.startGyro();
  },
  startGyro() {
    const failed = () => {
      this.stopGyro();
      this.setData({ gyroStatus: '陀螺仪不可用', source: this.useGyro ? '请用确认键' : '内置头动' });
    };
    if (typeof Gyroscope === 'undefined') { failed(); return; }
    try {
      const sensor = new Gyroscope({ frequency: 60 });
      this.gyro = sensor;
      this.detector = new GestureDetector(GYRO);
      let peak = [0, 0, 0];
      let nextDisplay = 0;
      sensor.addEventListener('error', () => { if (this.gyro === sensor) failed(); });
      sensor.addEventListener('reading', () => {
        if (!this.visible || this.gyro !== sensor) return;
        const values = [sensor.x, sensor.y, sensor.z];
        if (!values.every(Number.isFinite)) return;
        const now = performance.now();
        if (this.data.details) {
          peak = peak.map((v, i) => Math.max(v, Math.abs(values[i]) * 180 / Math.PI));
          if (now >= nextDisplay) {
            this.setData({ peaks: ['X', 'Y', 'Z'].map((s, i) => s + ' ' + Math.round(peak[i])).join('   ') + ' °/s' });
            nextDisplay = now + 350;
            peak = [0, 0, 0];
          }
        }
        if (this.useGyro) {
          const kind = this.detector.feed(values[0], values[1], values[2], now);
          if (kind) this.handleGesture(kind);
        }
      });
      sensor.start();
    } catch (error) { failed(); }
  },
  stopGyro() {
    const sensor = this.gyro;
    this.gyro = null;
    if (sensor) {
      try { sensor.stop(); } catch (error) { /* 已释放 */ }
    }
  },
  onKeyUp(event) {
    if (!event) return;
    const code = event.code;
    if (this.data.details && (code === 'Backspace' || code === 'ArrowDown')) this.toggleDetails();
    else if (this.data.details && code === 'Enter') this.switchSource();
    else if (!this.data.details && code === 'ArrowUp' && this.data.phase !== 'sending') this.toggleDetails();
    else if (!this.data.details && code === 'Enter') this.choose(performance.now());
    else if (code === 'Backspace' && this.data.phase === 'confirm') this.finish('已取消', '即将重新轮选');
    else return;
    if (typeof event.preventDefault === 'function') event.preventDefault();
  },
};
</script>

<page>
  <view class="screen">
    <view class="top">
      <text class="brand">静默呼救</text>
      <text class="meta">{{modeLabel}}</text>
    </view>
    <view ink:if="{{details}}" class="body">
      <text class="heading">头动检测</text>
      <text class="line">{{source}} · 已收到 {{eventCount}} 次</text>
      <text class="motion">{{lastEvent}}</text>
      <text class="line">{{peaks}}  {{gyroStatus}}</text>
      <text class="link" bindtap="switchSource">{{switchLabel}}（确认键）</text>
      <text class="link" bindtap="toggleDetails">返回轮选（返回键）</text>
    </view>
    <view ink:else class="body">
      <text class="heading">{{heading}}</text>
      <view class="row">
        <view ink:for="{{targets}}" ink:key="label" class="{{activeIndex === index ? 'card active' : 'card'}}">
          <text class="{{activeIndex === index ? 'number selected' : 'number'}}">{{item.label}}</text>
          <text class="name">{{item.name}}</text>
        </view>
      </view>
      <text class="hint">{{hint}}</text>
      <view class="foot">
        <text class="meta">{{source}}</text>
        <text class="link" bindtap="toggleDetails">头动检测 ↑</text>
      </view>
    </view>
  </view>
</page>

<style>
.screen { display: flex; flex-direction: column; padding: 12px 16px; background-color: #000000; color: #40ff5e; }
.top, .foot, .row { display: flex; flex-direction: row; align-items: center; justify-content: space-between; }
.top { height: 30px; border-bottom: 1px solid rgba(64,255,94,0.48); }
.brand { font-size: 16px; font-weight: 500; }
.meta, .name { font-size: 15px; color: rgba(64,255,94,0.72); }
.body { display: flex; flex-direction: column; }
.heading { margin-top: 12px; margin-bottom: 12px; font-size: 27px; font-weight: 500; }
.row { gap: 8px; }
.card { flex: 1; height: 82px; align-items: center; justify-content: center; display: flex; flex-direction: column; border: 1px solid rgba(64,255,94,0.24); }
.active { border: 2px solid #40ff5e; background-color: rgba(64,255,94,0.12); }
.number { font-size: 32px; color: rgba(64,255,94,0.48); }
.selected { color: #40ff5e; font-weight: 500; }
.hint { font-size: 19px; margin-top: 15px; }
.foot { margin-top: 14px; border-top: 1px solid rgba(64,255,94,0.24); }
.link, .line { font-size: 15px; margin-top: 6px; color: rgba(64,255,94,0.72); }
.motion { margin-top: 8px; font-size: 25px; }
</style>

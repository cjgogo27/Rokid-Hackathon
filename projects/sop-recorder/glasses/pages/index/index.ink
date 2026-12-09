<script type="application/json" def>
{ "navigationBarTitleText": "随手成册" }
</script>
<script setup>
import wx from 'wx';
import { openCamera } from '../../lib/camera.js';
import { createRecord, listRecords, addFrame, readFrame, timestamp } from '../../lib/records.js';
import { generate } from '../../lib/understand.js';
import { fitImage, exportCards } from '../../lib/cards.js';

const LIMIT = 48;
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
function reason(error) {
  const text = String(error && (error.message || error.errMsg) || error);
  if (/MediaLibrary|media.*library|not.*implement.*album/i.test(text)) return '当前运行时不支持系统相册，手册已保存在历史记录中。';
  if (/denied|notallowed/i.test(text)) return '权限未获准，请检查眼镜的应用权限。';
  if (/event stream|network|fetch failed|connection/i.test(text)) return '模型连接中断，请确认眼镜联网后继续生成。';
  if (/media stream|camera.*(unavailable|failed)|no camera/i.test(text)) return '未获取到相机画面，请确认相机权限并在眼镜中重试。';
  return text.slice(0, 96);
}
const countText = n => n + ' 张实拍';
function stamp(ms) {
  const t = new Date(ms), pad = n => String(n).padStart(2, '0');
  return t.getFullYear() + '-' + pad(t.getMonth() + 1) + '-' + pad(t.getDate()) + '  ' +
    pad(t.getHours()) + ':' + pad(t.getMinutes());
}

export default {
  data: { screen: 'home', header: '随手成册', label: '第一视角操作手册', note: '轻点开始，将手和操作物放在视野中央。', actions: ['开始记录', '历史手册'], cursor: 0, sub: '', footer: '滑动选择 · 轻点确认', hasImage: false },
  onLoad() {
    this.epoch = 0;
    this.pictureVersion = 0;
    this.visible = true;
    this.shownAt = Date.now();
  },
  onShow() { this.visible = true; this.shownAt = Date.now(); },
  onHide() { this.suspend(); },
  onUnload() { this.suspend(); },
  suspend() {
    this.visible = false;
    this.epoch++;
    this.pictureVersion++;
    if (this.timer != null) { clearTimeout(this.timer); this.timer = null; }
    if (this.camera) this.camera.close();
    this.camera = null;
    if (['capture','busy','generate'].includes(this.data.screen)) this.home('已写入的实拍可在历史手册中继续。');
  },
  page(screen, header, label, note, actions, sub = '', hasImage = false) {
    this.pictureVersion++;
    this.setData({ screen, header, label, note, actions, cursor: 0, sub, hasImage,
      footer: screen === 'reader' || screen === 'history' ? '滑动翻页 · 轻点打开' : '滑动选择 · 轻点确认' });
  },
  home(note) {
    this.page('home', '随手成册', '第一视角操作手册', note || '轻点开始，将手和操作物放在视野中央。', ['开始记录', '历史手册']);
  },
  onKeyUp(event) {
    const code = event.code || event.key;
    if (!['Enter','Backspace','ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(code)) return;
    if (code === 'Backspace' && this.data.screen === 'home') return;
    if (event.preventDefault) event.preventDefault();
    if (code === 'Backspace') { this.back(); return; }
    if (code === 'Enter') {
      if (Date.now() - this.shownAt > 400) this.activate(this.data.cursor);
      return;
    }
    this.move(code === 'ArrowUp' || code === 'ArrowLeft' ? -1 : 1);
  },
  move(delta) {
    if (this.data.screen === 'reader') {
      this.readPage(Math.max(0, Math.min(this.items.length - 1, this.item + delta)));
    } else if (this.data.screen === 'history') {
      this.showHistory(Math.max(0, Math.min(this.history.length - 1, this.histIndex + delta)));
    } else {
      const n = this.data.actions.length;
      if (n) this.setData({ cursor: (this.data.cursor + delta + n) % n });
    }
  },
  previous() { this.move(-1); },
  next() { this.move(1); },
  tapAction(event) { this.activate(Number(event.currentTarget.dataset.index)); },
  back() {
    if (this.data.screen === 'capture') { this.finish(); return; }
    if (this.data.screen === 'reader') { this.summary(); return; }
    if (this.data.screen === 'generate') { this.epoch++; this.summary('已暂停，可使用已保存的图片继续。'); return; }
    if (this.data.screen !== 'busy') this.home();
  },
  activate(i) {
    const action = this.data.actions[i];
    if (!action) return;
    if (action === '开始记录') this.start();
    else if (action === '历史手册') this.library();
    else if (action === '结束并生成') this.finish();
    else if (action === '补拍一帧') this.manual();
    else if (action === '打开记录' || action === '手册菜单') this.summary();
    else if (action === '看步骤') this.reader(false);
    else if (action === '看实拍') this.reader(true);
    else if (action === '继续生成') this.analyze();
    else if (action === '保存图文到相册') this.export();
    else if (action === '返回首页') this.home();
  },
  async start() {
    if (this.inflight) { this.setData({ note: '正在保存上一帧，请稍后轻点。' }); return; }
    const epoch = ++this.epoch;
    this.page('busy','正在打开相机','准备记录','首次使用时请允许相机权限。',[]);
    let camera;
    try {
      camera = await openCamera();
      if (this.epoch !== epoch) { camera.close(); return; }
      const record = await createRecord();
      if (this.epoch !== epoch) { camera.close(); return; }
      this.camera = camera; this.record = record;
      this.page('capture','记录中','0 张实拍','请看向操作物，按平时的速度完成动作。',['结束并生成','补拍一帧'], '', true);
      this.tick(epoch, true, false);
    } catch (err) {
      if (camera) camera.close();
      if (this.epoch === epoch) this.home('相机或存储未就绪：' + reason(err));
    }
  },
  async tick(epoch, force, manual) {
    if (epoch !== this.epoch || this.data.screen !== 'capture' || this.inflight) return;
    if (this.timer != null) { clearTimeout(this.timer); this.timer = null; }
    const camera = this.camera, record = this.record;
    this.inflight = (async () => {
      const shot = await camera.sample(force);
      if (shot) {
        await addFrame(record, shot.blob, Math.max(0, shot.time - record.start), manual);
        if (epoch === this.epoch && this.data.screen === 'capture') {
          await this.paintFrame(record, record.frames.length, this.pictureVersion);
        }
      }
    })();
    try {
      await this.inflight;
      if (epoch !== this.epoch || this.data.screen !== 'capture') return;
      this.setData({ label: countText(record.frames.length) + '   ·   ' + timestamp(Date.now() - record.start),
        note: manual ? '补拍已保存，可以继续操作。' : '相机正在记录。动作完成后，轻点结束。' });
    } catch (err) {
      if (epoch === this.epoch && this.data.screen === 'capture') {
        this.camera.close(); this.camera = null;
        if (record.frames.length) this.summary('采集已停止：' + reason(err));
        else this.home('没有保存画面：' + reason(err));
      }
      return;
    } finally { this.inflight = null; }
    if (record.frames.length >= LIMIT) { this.finish(); return; }
    this.timer = setTimeout(() => this.tick(epoch, false, false), 460);
  },
  async manual() {
    const epoch = this.epoch;
    if (this.inflight) { try { await this.inflight; } catch (_) { return; } }
    await this.tick(epoch, true, true);
  },
  async finish() {
    if (this.data.screen !== 'capture') return;
    const epoch = ++this.epoch;
    const camera = this.camera;
    this.page('busy','正在保存','结束记录','正在写入最后一帧。',[]);
    if (this.timer != null) { clearTimeout(this.timer); this.timer = null; }
    try {
      if (this.inflight) await this.inflight;
      if (epoch === this.epoch && this.record.frames.length < LIMIT) {
        const last = this.record.frames[this.record.frames.length - 1];
        if (!last || Date.now() - this.record.start - last.ms > 320) {
          const shot = await camera.sample(true);
          if (shot) await addFrame(this.record, shot.blob, shot.time - this.record.start, false);
        }
      }
    } catch (err) {
      if (epoch === this.epoch) {
        if (this.record.frames.length) this.summary('最后一帧未保存：' + reason(err));
        else this.home('没有采到图片：' + reason(err));
      }
      return;
    } finally { if (camera) camera.close(); if (this.camera === camera) this.camera = null; }
    if (epoch === this.epoch) this.analyze();
  },
  async analyze() {
    const epoch = ++this.epoch;
    const record = this.record;
    this.page('generate','正在整理手册',countText(record.frames.length),'正在检查 Rokid 内置模型……',[]);
    try {
      await generate(record, (first,last) => this.setData({ note: '正在识别第 ' + first + '–' + last + ' 帧，共 ' + record.frames.length + ' 帧。原图已保存。' }),
        () => this.epoch === epoch && this.visible);
      if (epoch === this.epoch) this.summary();
    } catch (err) { if (epoch === this.epoch) this.summary(reason(err)); }
  },
  async library() {
    const epoch = ++this.epoch;
    this.page('busy','历史手册','本机保存','读取中……',[]);
    try {
      this.history = await listRecords();
      if (epoch !== this.epoch) return;
      if (!this.history.length) { this.home('还没有实拍记录。轻点“开始记录”创建第一份。'); return; }
      this.showHistory(0);
    } catch (err) { if (epoch === this.epoch) this.home('不能读取历史：' + reason(err)); }
  },
  showHistory(i) {
    this.histIndex = i; this.record = this.history[i];
    this.page('history', this.record.title, '历史 ' + (i+1) + ' / ' + this.history.length,
      stamp(this.record.start), ['打开记录'], countText(this.record.frames.length));
  },
  summary(note) {
    const r = this.record;
    const actions = [];
    if (r.steps.length) actions.push('看步骤');
    if (r.cursor < r.frames.length) actions.push('继续生成');
    actions.push('看实拍');
    if (r.steps.length) actions.push('保存图文到相册');
    actions.push('返回首页');
    const pending = r.cursor < r.frames.length;
    const message = pending ? '原图已保存，可继续生成。' : r.steps.length ?
      '逐步对照原图复核。' : '画面中未识别到清楚的动作，可翻看实拍。';
    this.page('summary',r.title, (pending ? '草稿 · ' : '') + r.steps.length + ' 步  /  ' + countText(r.frames.length), note || message, actions);
  },
  reader(raw) {
    this.raw = raw;
    this.items = raw ? this.record.frames : this.record.steps;
    this.readPage(0);
  },
  async readPage(index) {
    this.item = index;
    const item = this.items[index], raw = this.raw;
    const id = raw ? item.id : item.photo, frame = this.record.frames[id - 1];
    this.page('reader', raw ? '实拍原图' : item.action,
      (raw ? '实拍 ' : '步骤 ') + (index+1) + ' / ' + this.items.length + '   ·   ' + timestamp(frame.ms),
      raw ? '原图 #' + id + (frame.manual ? ' · 手动补拍' : '') : item.detail, ['手册菜单'],
      raw ? '' : (item.check ? '复核 · ' + item.check : 'AI 整理 · 请对照原图'), true);
    await this.paintFrame(this.record, id, this.pictureVersion);
  },
  async paintFrame(record, id, version) {
    let bitmap;
    try {
      bitmap = await createImageBitmap(await readFrame(record, id));
      let ctx;
      for (let i = 0; i < 6 && !ctx; i++) {
        await pause(30);
        if (version !== this.pictureVersion) return;
        try { ctx = wx.createCanvasContext('evidence'); } catch (_) {}
      }
      if (!ctx) throw new Error('画布未挂载。');
      ctx.fillStyle = '#000'; ctx.fillRect(0, 0, 432, 142);
      fitImage(ctx, bitmap, 0, 0, 432, 142); ctx.flush();
    } catch (err) { if (version === this.pictureVersion) this.setData({ sub: '原图显示失败：' + reason(err) }); }
    finally { if (bitmap) bitmap.close(); }
  },
  async export() {
    const epoch = ++this.epoch, record = this.record;
    this.page('busy','保存到相册','图文手册','请允许新增图片。',[]);
    try {
      await exportCards(record, i => { if (epoch === this.epoch) this.setData({ note: '正在保存第 ' + i + ' / ' + record.steps.length + ' 页。' }); });
      if (epoch === this.epoch) this.summary('已保存 ' + record.steps.length + ' 张图文卡片到系统相册。');
    } catch (err) { if (epoch === this.epoch) this.summary('导出未完成：' + reason(err)); }
  }
};
</script>
<page>
  <view class="shell">
    <text class="eyebrow">{{label}}</text>
    <text class="title">{{header}}</text>
    <canvas ink:if="{{hasImage}}" id="evidence" class="evidence" width="432" height="142"></canvas>
    <text class="note">{{note}}</text>
    <text class="sub" ink:if="{{sub}}">{{sub}}</text>
    <view class="nav" ink:if="{{screen==='reader' || screen==='history'}}">
      <text class="link" bindtap="previous">上一页</text>
      <text class="link" bindtap="next">下一页</text>
    </view>
    <view class="menu">
      <view ink:for="{{actions}}" ink:key="*this" data-index="{{index}}" bindtap="tapAction" class="action {{cursor===index ? 'active' : ''}}">
        <text>{{item}}</text>
      </view>
    </view>
    <text class="footer" ink:if="{{!hasImage}}">{{footer}}</text>
  </view>
</page>
<style>
.shell{height:100%;width:100%;padding:8px 14px;box-sizing:border-box;display:flex;flex-direction:column;background:#000;color:#fff}
.eyebrow{font-size:15px;color:#ccc}
.title{font-size:25px;font-weight:700;margin:2px 0}
.note,.sub{font-size:15px;line-height:19px;color:#fff}
.sub{color:#ccc}
.menu{display:flex;flex-direction:row;flex-wrap:wrap;margin-top:5px}
.action,.link{font-size:16px;padding:3px 8px;margin:2px 5px 1px 0;border:1px solid #777;border-radius:4px;color:#fff}
.active{background:#fff;color:#000;border-color:#fff}
.footer{font-size:13px;color:#ccc;margin-top:5px}
.evidence{width:432px;height:142px}
.nav{display:flex;flex-direction:row}
.link{font-size:13px;padding:1px 6px}
</style>

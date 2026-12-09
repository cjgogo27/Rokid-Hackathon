<script type="application/json" def>
{ "navigationBarTitleText": "镜上动作助手" }
</script>
<script setup>
import wx from 'wx';
import { openCamera } from '../../lib/camera.js';
import { listRecords, readFrame, timestamp } from '../../lib/records.js';
import { generate } from '../../lib/understand.js';

import { checkModel } from '../../lib/model.js';
import { observe } from '../../lib/observe.js';
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
function reason(error) {
  const text = String(error && (error.message || error.errMsg) || error);
  if (/denied|notallowed/i.test(text)) return '权限未获准，请检查眼镜的应用权限。';
  if (/event stream|network|fetch failed|connection/i.test(text)) return '模型连接中断，请确认眼镜联网后继续生成。';
  if (/media stream|camera.*(unavailable|failed)|no camera/i.test(text)) return '未获取到相机画面，请确认相机权限并在眼镜中重试。';
  return text.slice(0, 96);
}
const homeActions = ['开启自动观察', '历史手册', '灵巧手猜拳', '动作跟随', '手势教练'];
const homeNote = '记录操作、练习手势，或控制灵巧手。';
const countText = n => n + ' 张实拍';
function stamp(ms) {
  const t = new Date(ms), pad = n => String(n).padStart(2, '0');
  return t.getFullYear() + '-' + pad(t.getMonth() + 1) + '-' + pad(t.getDate()) + '  ' +
    pad(t.getHours()) + ':' + pad(t.getMinutes());
}

export default {
  data: { screen: 'home', header: '镜上动作助手', label: '第一视角操作手册', note: homeNote, actions: homeActions, cursor: 0, sub: '', footer: '滑动选择 · 轻点确认', hasImage: false },
  onLoad() {
    this.epoch = 0;
    this.pictureVersion = 0;
    this.homeChoice = '开启自动观察';
    this.fromHistory = false;
    this.visible = true;
    this.shownAt = Date.now();
  },
  onShow() {
    this.visible = true; this.shownAt = Date.now();
    if (this.data.screen === 'historyLoading') this.library();
  },
  onHide() { this.suspend(); },
  onUnload() { this.suspend(); },
  suspend() {
    this.visible = false;
    this.epoch++;
    this.pictureVersion++;
    if (this.observer) this.observer.cancel();
    this.observer = null;
    if (['capture','busy','generate'].includes(this.data.screen)) this.home('已写入的实拍可在历史手册中继续。');
  },
  page(screen, header, label, note, actions, sub = '', hasImage = false) {
    this.pictureVersion++;
    const cursor = screen === 'home' ? Math.max(0, actions.indexOf(this.homeChoice)) : 0;
    this.setData({ screen, header, label, note, actions, cursor, sub, hasImage,
      footer: screen === 'reader' || screen === 'history' ? '滑动翻页 · 轻点打开' :
        actions.length === 1 ? '轻点确认' : actions.length ? '滑动选择 · 轻点确认' : '' });
  },
  home(note) {
    this.fromHistory = false;
    this.page('home', '镜上动作助手', '第一视角操作手册', note || homeNote, homeActions);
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
    if (this.data.screen === 'summary' && this.fromHistory) { this.showHistory(this.histIndex); return; }
    if (this.data.screen === 'historyLoading') this.epoch++;
    if (this.data.screen === 'generate') { this.epoch++; this.summary('已暂停，可使用已保存的图片继续。'); return; }
    if (this.data.screen !== 'busy') this.home();
  },
  activate(i) {
    const action = this.data.actions[i];
    if (!action) return;
    if (action === '开启自动观察') this.start();
    else if (action === '历史手册' || action === '重新读取') this.library();
    else if (action === '灵巧手猜拳' || action === '动作跟随' || action === '手势教练') {
      this.homeChoice = action;
      this.setData({ cursor:i });
      const url = { '灵巧手猜拳':'/pages/rps/index', '动作跟随':'/pages/rps/index?mode=follow', '手势教练':'/pages/coach/index' }[action];
      wx.navigateTo({ url, fail:() => this.home('打开' + action + '失败，请重试。') });
    }
    else if (action === '停止观察') this.finish();
    else if (action === '打开记录' || action === '手册菜单') this.summary();
    else if (action === '看步骤') this.reader(false);
    else if (action === '看实拍') this.reader(true);
    else if (action === '继续生成') this.analyze();
    else if (action === '返回首页') this.home();
  },
  async start() {
    this.homeChoice = '开启自动观察';
    this.fromHistory = false;
    const epoch = ++this.epoch;
    this.page('busy','准备观察','检查内置模型','正在连接模型和摄像头……',[]);
    let camera;
    try {
      await checkModel();
      if (this.epoch !== epoch) return;
      camera = await openCamera();
      if (this.epoch !== epoch) { camera.close(); return; }
      this.record = null;
      this.page('capture','等待动作','自动观察 · 相机开启','将手和操作物放在视野中央。',['停止观察'],'',true);
      const current = () => this.visible && this.epoch === epoch;
      this.observer = observe(camera, {
        preview: blob => current() && this.paintBlob(blob, this.pictureVersion),
        status: note => { if (current()) this.setData({note}); },
        decision: (record, ending, state) => {
          if (!current()) return;
          this.record = record;
          this.setData({ header: record ? '正在记步骤' : '等待动作',
            label: record ? record.steps.length + ' 步 · ' + record.frames.length + ' 张模型选图' : '自动观察 · 相机开启',
            note: ending ? '正在确认操作是否已完成……' : record ? '已记录：' + record.steps[record.steps.length-1].action :
              (state === 'uncertain' ? '画面不够清楚，请将手和物体放入视野。' : '继续观察，等待可辨认的操作。') });
        },
        done: (record, note) => {
          if (!current()) return;
          this.observer = null; this.record = record;
          if (record && record.steps.length) this.summary(note);
          else this.home(note);
        }
      });
    } catch (err) {
      if (camera) camera.close();
      if (this.epoch === epoch) this.home(reason(err));
    }
  },
  finish() {
    if (!this.observer) return;
    this.page('busy','正在收尾','相机已停止','正在处理剩余的候选画面。',[]);
    this.observer.stop();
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
    this.homeChoice = '历史手册';
    this.page('historyLoading','历史手册','本机保存','正在读取已保存的手册……',[]);
    try {
      const records = await listRecords();
      if (epoch !== this.epoch) return;
      this.history = records.map(record => ({ record, savedAt: stamp(record.start) }));
      if (!records.length) {
        this.page('historyEmpty','历史手册','本机保存 · 0 份','还没有手册。完成一次自动观察后，可在这里查看已保存的步骤和图片。',['返回首页']);
        return;
      }
      this.showHistory(0);
    } catch (err) {
      if (epoch === this.epoch) this.page('historyError','历史手册','读取失败',reason(err),['重新读取','返回首页']);
    }
  },
  showHistory(i) {
    this.fromHistory = true;
    const entry = this.history[i];
    this.histIndex = i; this.record = entry.record;
    this.page('history', this.record.title, '历史 ' + (i+1) + ' / ' + this.history.length,
      entry.savedAt, ['打开记录'], countText(this.record.frames.length));
  },
  summary(note) {
    const r = this.record;
    const actions = [];
    if (r.steps.length) actions.push('看步骤');
    if (r.cursor < r.frames.length) actions.push('继续生成');
    actions.push('看实拍');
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
    try { await this.paintBlob(await readFrame(record,id), version); }
    catch (err) { if (version === this.pictureVersion) this.setData({ sub: '原图读取失败：' + reason(err) }); }
  },
  async paintBlob(blob, version) {
    let bitmap;
    try {
      bitmap = await createImageBitmap(blob);
      let ctx;
      for (let i = 0; i < 6 && !ctx; i++) {
        await pause(30);
        if (version !== this.pictureVersion) return;
        try { ctx = wx.createCanvasContext('evidence'); } catch (_) {}
      }
      if (!ctx) throw new Error('画布未挂载。');
      ctx.fillStyle = '#000'; ctx.fillRect(0, 0, 432, 142);
      const scale = Math.min(432 / bitmap.width, 142 / bitmap.height);
      const w = bitmap.width * scale, h = bitmap.height * scale;
      ctx.drawImage(bitmap, (432 - w) / 2, (142 - h) / 2, w, h);
      ctx.flush();
    } catch (err) { if (version === this.pictureVersion) this.setData({ sub: '原图显示失败：' + reason(err) }); }
    finally { if (bitmap) bitmap.close(); }
  },

};
</script>
<page>
  <view class="shell">
    <text class="eyebrow" ink:if="{{screen!=='home'}}">{{label}}</text>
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

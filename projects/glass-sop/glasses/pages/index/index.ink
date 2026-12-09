<script type="application/json" def>
{
  "navigationBarTitleText": "GlassSOP"
}
</script>

<script setup>
import wx from 'wx';
import { getServerUrl, setServerUrl, getTaskHint, setTaskHint, DEFAULT_SERVER_URL } from '../../lib/settings.js';

// 服务端地址。AIUI 强制 wss，局域网直连官方标注 unsupported，
// 所以这里填公网隧道地址（Cloudflare Tunnel / ngrok 给的 wss:// 域名）。
// 默认值写在 lib/settings.js 的 DEFAULT_SERVER_URL，现场改那一处就行。
const DEFAULT_URL = DEFAULT_SERVER_URL;

export default {
  data: {
    url: '',
    hint: '',
    status: 'idle',
    errorText: '',
    ready: false,
  },

  onLoad() {
    this.setData({
      url: getServerUrl() || DEFAULT_URL,
      hint: getTaskHint() || '',
      ready: true,
    });
  },

  onKeyUp(event) {
    const key = event && event.key;
    if (key === 'Enter') {
      if (event.preventDefault) event.preventDefault();
      this.startCapture();
    }
  },

  // 镜腿滑动切换焦点：url → hint → 开始
  onSwipe(event) {
    const dir = event && event.direction;
    if (dir !== 'left' && dir !== 'right') return;
    const order = ['url', 'hint', 'go'];
    const cur = order.indexOf(this.data.focus || 'url');
    const next = dir === 'right'
      ? Math.min(order.length - 1, cur + 1)
      : Math.max(0, cur - 1);
    this.setData({ focus: order[next] });
  },

  onInputUrl(event) {
    const v = (event && event.detail && event.detail.value) || '';
    this.setData({ url: v });
  },

  onInputHint(event) {
    const v = (event && event.detail && event.detail.value) || '';
    this.setData({ hint: v });
  },

  validate() {
    const url = (this.data.url || '').trim();
    if (!url.startsWith('wss://')) {
      this.setData({ errorText: '必须是 wss:// 开头' });
      return false;
    }
    if (!url.endsWith('/ws/glasses')) {
      this.setData({ errorText: '地址应以 /ws/glasses 结尾' });
      return false;
    }
    this.setData({ errorText: '' });
    return true;
  },

  startCapture() {
    if (!this.validate()) return;
    setServerUrl(this.data.url.trim());
    setTaskHint((this.data.hint || '').trim());
    wx.navigateTo({
      url: `pages/capture/index?url=${encodeURIComponent(this.data.url.trim())}`,
    });
  },
};
</script>

<page>
  <view class="wrap">
    <text class="title">GlassSOP</text>
    <text class="sub">看着做一遍 · 自动出手册</text>

    <view class="field {{focus==='url' ? 'on' : ''}}">
      <text class="label">服务端</text>
      <input class="input" value="{{url}}" bindinput="onInputUrl"
             placeholder="wss://.../ws/glasses" />
    </view>
    <text class="err" ink:if="{{errorText}}">{{errorText}}</text>

    <view class="field {{focus==='hint' ? 'on' : ''}}">
      <text class="label">任务名</text>
      <input class="input" value="{{hint}}" bindinput="onInputHint"
             placeholder="可留空，如：装水泵" />
    </view>

    <view class="go {{focus==='go' ? 'on' : ''}}" bindtap="startCapture">
      <text class="go-text">开始记录</text>
    </view>

    <text class="tip">单击确认 · 滑动切换 · 任务名可留空</text>
  </view>
</page>

<style>
.wrap {
  width: 100%;
  height: 100%;
  padding: 18px 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  box-sizing: border-box;
}
.title { font-size: 22px; font-weight: 700; color: rgba(255,255,255,0.95); }
.sub { font-size: 13px; color: rgba(255,255,255,0.55); margin-bottom: 6px; }
.field {
  display: flex; flex-direction: column; gap: 4px;
  border: 1px solid rgba(255,255,255,0.18);
  border-radius: 8px; padding: 8px 10px;
}
.field.on { border-color: rgba(255,255,255,0.85); }
.label { font-size: 11px; color: rgba(255,255,255,0.5); }
.input { font-size: 14px; color: rgba(255,255,255,0.92); }
.err { font-size: 12px; color: #ff6b6b; }
.go {
  margin-top: 6px; padding: 12px 0;
  border: 1px solid rgba(255,255,255,0.35); border-radius: 8px;
  display: flex; align-items: center; justify-content: center;
}
.go.on { border-color: #fff; background: rgba(255,255,255,0.14); }
.go-text { font-size: 17px; font-weight: 600; color: #fff; }
.tip { font-size: 11px; color: rgba(255,255,255,0.4); margin-top: auto; }
</style>

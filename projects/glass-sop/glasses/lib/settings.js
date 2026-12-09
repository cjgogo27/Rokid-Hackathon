export const KEY_SERVER_URL = 'glasssop_server_url';
export const KEY_TASK_HINT = 'glasssop_task_hint';

// 现场默认地址：把当前隧道写死，眼镜上就不用拿镜腿去敲 70 个字符。
// 隧道重启后域名会变 —— 跑 `.\connect-glasses.ps1 -Rebake` 重新打包即可
// （或直接改这一行再 `aix pack .\glasses -o .\glasssop.aix`）。
export const DEFAULT_SERVER_URL = 'wss://partly-gnome-committees-encouraging.trycloudflare.com/ws/glasses';

// 端侧持久化。官方样例用 wx.setStorageSync（见 realtime-voice-intelligence 的 AGENTS.md）。
export function getServerUrl() {
  try {
    return wx.getStorageSync(KEY_SERVER_URL) || '';
  } catch (_) {
    return '';
  }
}

export function setServerUrl(url) {
  try {
    wx.setStorageSync(KEY_SERVER_URL, url || '');
  } catch (_) {}
}

export function getTaskHint() {
  try {
    return wx.getStorageSync(KEY_TASK_HINT) || '';
  } catch (_) {
    return '';
  }
}

export function setTaskHint(hint) {
  try {
    wx.setStorageSync(KEY_TASK_HINT, hint || '');
  } catch (_) {}
}

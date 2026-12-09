// WSS 上传通道。
//
// 官方约束：AIUI 强制 HTTPS/WSS，局域网直连标注为 unsupported。
// 所以现场必须走公网隧道（Cloudflare Tunnel / ngrok），把本机 8765 端口
// 暴露成一个 wss:// 域名。这个模块只管连接、重连和消息编解码。

const RECONNECT_MIN_MS = 1500;
const RECONNECT_MAX_MS = 15000;

export class Transport {
  constructor(url) {
    this.url = url;
    this.socket = null;
    this.state = 'idle';        // idle | connecting | open | closed
    this.handlers = {};
    this.reconnectDelay = RECONNECT_MIN_MS;
    this.shouldReconnect = true;
    this.pending = 0;
  }

  on(type, fn) {
    this.handlers[type] = fn;
    return this;
  }

  emit(type, payload) {
    const fn = this.handlers[type];
    if (fn) fn(payload);
  }

  connect() {
    if (this.state === 'connecting' || this.state === 'open') return;
    this.state = 'connecting';
    this.emit('state', 'connecting');
    try {
      this.socket = new WebSocket(this.url);
    } catch (error) {
      this.state = 'closed';
      this.emit('error', getErrorMessage(error));
      this.scheduleReconnect();
      return;
    }

    this.socket.addEventListener('open', () => {
      this.state = 'open';
      this.reconnectDelay = RECONNECT_MIN_MS;
      this.emit('state', 'open');
    });

    this.socket.addEventListener('message', (event) => {
      let msg = null;
      try {
        msg = JSON.parse(event.data);
      } catch (_) {
        return;
      }
      if (msg && msg.type) this.emit(msg.type, msg);
    });

    this.socket.addEventListener('close', () => {
      this.state = 'closed';
      this.emit('state', 'closed');
      this.scheduleReconnect();
    });

    this.socket.addEventListener('error', () => {
      // 具体错误在 close 里统一处理，这里只报状态
      this.emit('error', 'socket error');
    });
  }

  scheduleReconnect() {
    if (!this.shouldReconnect) return;
    const delay = this.reconnectDelay;
    this.reconnectDelay = Math.min(RECONNECT_MAX_MS, Math.round(delay * 1.6));
    setTimeout(() => this.connect(), delay);
  }

  get isOpen() {
    return this.state === 'open';
  }

  // 背压：待发数据堆积太多就丢弃，宁可少传也不要越积越多
  get congested() {
    return this.pending > 3;
  }

  send(obj) {
    if (!this.isOpen) return false;
    try {
      this.pending += 1;
      this.socket.send(JSON.stringify(obj));
      return true;
    } catch (error) {
      this.emit('error', getErrorMessage(error));
      return false;
    } finally {
      this.pending = Math.max(0, this.pending - 1);
    }
  }

  close() {
    this.shouldReconnect = false;
    if (this.socket) {
      try { this.socket.close(1000, 'client closed'); } catch (_) {}
    }
    this.state = 'closed';
  }
}

function getErrorMessage(error) {
  if (!error) return 'unknown error';
  if (typeof error === 'string') return error;
  if (error.message) return error.message;
  if (error.errMsg) return error.errMsg;
  return String(error);
}

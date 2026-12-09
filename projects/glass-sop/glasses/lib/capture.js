// 相机抓帧 + 缩放编码。
// 严格按 AIUI 官方 API 写：
//   getUserMedia → ImageCapture.grabFrame() → createImageProcessor 缩放 → createImageBlob 编码
// grabFrame 返回 ImageBitmap（原始像素），必须自己编码才能上传。

const DEFAULT_VIDEO = { width: { ideal: 1280 }, height: { ideal: 720 } };

export class FrameGrabber {
  constructor() {
    this.stream = null;
    this.videoTrack = null;
    this.capture = null;
    this.width = 0;
    this.height = 0;
    this.busy = false;
  }

  async open(videoConstraints) {
    if (this.stream) return;
    const stream = await navigator.mediaDevices.getUserMedia({
      video: videoConstraints || DEFAULT_VIDEO,
      audio: false,
    });
    this.stream = stream;
    const [track] = stream.getVideoTracks();
    this.videoTrack = track;
    this.capture = new ImageCapture(track);
    const settings = track.getSettings();
    this.width = settings.width || 0;
    this.height = settings.height || 0;
  }

  close() {
    if (!this.stream) return;
    for (const track of this.stream.getTracks()) {
      try { track.stop(); } catch (_) {}
    }
    this.stream = null;
    this.videoTrack = null;
    this.capture = null;
  }

  // 抓一帧并编码成 JPEG。targetWidth 决定上传体积，是延迟的主要来源。
  async grab(targetWidth = 640, quality = 0.7) {
    if (!this.capture) throw new Error('camera not open');
    if (this.busy) return null;          // 上一次编码还没完，直接跳过这一帧
    this.busy = true;
    let bitmap = null;
    let scaled = null;
    try {
      bitmap = await this.capture.grabFrame();
      const w = bitmap.width;
      const h = bitmap.height;
      if (!this.width) { this.width = w; this.height = h; }

      const scale = Math.min(1, targetWidth / w);
      const tw = Math.max(1, Math.round(w * scale));
      const th = Math.max(1, Math.round(h * scale));

      if (scale < 1) {
        // 官方图像处理管线：缩放后直接编码，比走 Canvas 更快
        scaled = await createImageProcessor(bitmap).resize({ width: tw }).toImageBitmap();
      } else {
        scaled = bitmap;
        bitmap = null;
      }
      const blob = await createImageBlob(scaled, { type: 'image/jpeg', quality });
      return { blob, width: tw, height: th, srcWidth: w, srcHeight: h };
    } finally {
      this.busy = false;
      try { if (bitmap) bitmap.close(); } catch (_) {}
      try { if (scaled) scaled.close(); } catch (_) {}
    }
  }
}

// 取一帧低分辨率灰度像素，用于端侧帧差预筛。
// 直接用 grabFrame + Canvas 取像素，不做编码，最省。
export async function grabGraySmall(grabber, targetWidth = 96) {
  if (!grabber.capture) throw new Error('camera not open');
  const bitmap = await grabber.capture.grabFrame();
  try {
    const w = bitmap.width;
    const h = bitmap.height;
    const scale = Math.min(1, targetWidth / w);
    const tw = Math.max(8, Math.round(w * scale));
    const th = Math.max(8, Math.round(h * scale));
    const canvas = new Canvas(tw, th);
    const ctx = canvas.getContext('2d');
    ctx.drawImage(bitmap, 0, 0, tw, th);
    const rgba = ctx.getImageData(0, 0, tw, th).data;
    const gray = new Uint8Array(tw * th);
    for (let i = 0, j = 0; i < rgba.length; i += 4, j += 1) {
      // 亮度近似：0.299R + 0.587G + 0.114B
      gray[j] = (rgba[i] * 77 + rgba[i + 1] * 150 + rgba[i + 2] * 29) >> 8;
    }
    return { gray, width: tw, height: th };
  } finally {
    try { bitmap.close(); } catch (_) {}
  }
}

import { createFrameEncoder } from './jpeg.js';

function deadline(task, ms, message, disposeLate) {
  let expired = false, timer;
  const guarded = task.then(result => {
    if (expired) { if (disposeLate) disposeLate(result); throw new Error(message); }
    return result;
  });
  return Promise.race([guarded, new Promise((_, reject) => {
    timer = setTimeout(() => { expired = true; reject(new Error(message)); }, ms);
  })]).finally(() => clearTimeout(timer));
}

const FORMAT = { type:'image/jpeg', quality:0.78 };

export async function openCamera() {
  if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function' ||
      typeof ImageCapture !== 'function') {
    throw new Error('当前环境缺少视频流取帧能力，请在支持该能力的眼镜运行时打开。');
  }
  const stopStream = stream => stream.getTracks().forEach(track => track.stop());
  const stream = await deadline(navigator.mediaDevices.getUserMedia({ video:true, audio:false }),
    20000, '等待相机授权超时，请检查系统相机权限。', stopStream);
  let closed = false;
  function close() {
    if (closed) return;
    closed = true;
    stopStream(stream);
  }
  try {
    const track = stream.getVideoTracks()[0];
    if (!track || track.readyState === 'ended') throw new Error('当前没有可读取的视频轨道。');
    const capture = new ImageCapture(track);
    async function currentFrame() {
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          return await deadline(capture.grabFrame(), 6000, '视频流等待超时', b => b.close());
        } catch (error) {
          if (closed || track.readyState === 'ended' || attempt || error.message === '视频流等待超时') break;
          await new Promise(resolve => setTimeout(resolve, 220));
          if (closed || track.readyState === 'ended') break;
        }
      }
      throw new Error('视频流未返回画面，请检查摄像头授权和设备占用，再开启观察。');
    }
    let canvas, encoder, useCanvas = typeof createImageBlob !== 'function', usePixels = false;
    async function encode(bitmap) {
      const scale = Math.min(1, 896 / Math.max(bitmap.width,bitmap.height));
      const w = Math.max(1,Math.round(bitmap.width*scale)), h = Math.max(1,Math.round(bitmap.height*scale));
      if (!useCanvas) {
        let resized;
        try {
          const image = scale === 1 ? bitmap :
            (resized = await createImageProcessor(bitmap).resize({width:w,height:h}).toImageBitmap());
          const blob = await createImageBlob(image,FORMAT);
          if (blob && blob.size && blob.type === FORMAT.type) return blob;
        } catch (_) { /* Try the same frame on the offscreen canvas. */ }
        finally { if (resized) resized.close(); }
        useCanvas = true;
      }
      const factor = Math.min(1, 480 / Math.max(w,h));
      const cw = Math.max(1, Math.round(w*factor)), ch = Math.max(1, Math.round(h*factor));
      if (!canvas || canvas.width !== cw || canvas.height !== ch) canvas = new Canvas(cw,ch);
      const ctx = canvas.getContext('2d');
      ctx.drawImage(bitmap,0,0,cw,ch);
      if (!usePixels) {
        try {
          const blob = await canvas.convertToBlob(FORMAT);
          if (blob && blob.size && blob.type === FORMAT.type) return blob;
        } catch (_) { /* Some preview runtimes expose the encoder but reject calls. */ }
        usePixels = true;
      }
      const pixels = ctx.getImageData(0,0,cw,ch);
      if (!encoder) encoder = createFrameEncoder();
      const bytes = await encoder.encode({width:cw, height:ch, data:pixels.data});
      return new Blob([bytes], {type:FORMAT.type});
    }
    return {
      close,
      async sample() {
        if (closed || track.readyState === 'ended') throw new Error('视频轨道已结束。');
        const bitmap = await currentFrame();
        try {
          if (closed) throw new Error('相机已关闭。');
          const time = Date.now();
          if (!bitmap || !bitmap.width || !bitmap.height) throw new Error('当前视频帧为空。');
          let blob;
          try { blob = await encode(bitmap); }
          catch (_) { throw new Error('当前运行时未能编码视频帧。请更新运行时后重试。'); }
          if (!blob || !blob.size) throw new Error('视频帧编码结果为空。');
          return { blob,time };
        } finally { if (bitmap) bitmap.close(); }
      }
    };
  } catch (error) { close(); throw error; }
}

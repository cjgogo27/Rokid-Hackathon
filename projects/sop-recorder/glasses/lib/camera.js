import wx from 'wx';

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

export async function openCamera() {
  let stream, capture, photoCamera, closed = false;
  const stop = s => s.getTracks().forEach(track => track.stop());
  const closeStream = () => { if (stream) stop(stream); stream = null; capture = null; };
  const close = () => { closed = true; closeStream(); };
  function usePhoto() {
    closeStream();
    photoCamera = wx.media && wx.media.createCameraContext && wx.media.createCameraContext();
    if (!photoCamera) throw new Error('没有可用的相机接口，请确认眼镜相机权限。');
  }
  try {
    try {
      stream = await deadline(navigator.mediaDevices.getUserMedia({ video: true, audio: false }), 20000, '相机授权等待超时。', stop);
      capture = new ImageCapture(stream.getVideoTracks()[0]);
    } catch (error) {
      if (/denied|notallowed|拒绝|权限/i.test(String(error))) throw error;
      usePhoto();
    }
    const small = new Canvas(48, 32).getContext('2d');
    let lastPixels = null;
    let lastTime = 0;
    return {
      close,
      async sample(manual) {
        if (closed) throw new Error('相机已关闭。');
        let bitmap, original;
        if (capture) {
          try {
            bitmap = await deadline(capture.grabFrame(), 2700, '视频抓帧超时', b => b.close());
          } catch (error) {
            if (closed || /denied|notallowed|拒绝/i.test(String(error))) throw error;
            usePhoto();
          }
        }
        if (!bitmap) {
          const photo = await deadline(photoCamera.takePhoto({ quality: 'normal', mode: 'default', enableSystemPreview: false }),
            12000, '未收到相机图像，请检查权限并重试。');
          if (closed) throw new Error('相机已关闭。');
          original = new Blob([photo.data], { type: photo.mimeType });
          bitmap = await createImageBitmap(original);
        }
        let resized;
        try {
          const now = Date.now();
          small.drawImage(bitmap, 0, 0, 48, 32);
          const pixels = small.getImageData(0, 0, 48, 32).data;
          let delta = 0;
          if (lastPixels) {
            for (let i = 0; i < pixels.length; i += 4) delta += Math.abs(pixels[i + 1] - lastPixels[i + 1]);
          }
          if (!manual && lastPixels && now - lastTime < 1600 && delta / (48 * 32) < 7) return null;
          const width = Math.min(896, bitmap.width);
          const image = width === bitmap.width ? bitmap :
            (resized = await createImageProcessor(bitmap).resize({ width }).toImageBitmap());
          let blob;
          try { blob = await createImageBlob(image, { type: 'image/jpeg', quality: 0.78 }); }
          catch (error) {
            if (!original && !photoCamera) {
              usePhoto();
              const photo = await deadline(photoCamera.takePhoto({ quality: 'normal', mode: 'default', enableSystemPreview: false }),
                12000, '相机取图超时。');
              original = new Blob([photo.data], { type: photo.mimeType });
            }
            if (!original || !/^image\/(jpeg|png|webp)$/i.test(original.type) || original.size > 1500000) throw error;
            blob = original;
          }
          if (!blob || !blob.size) throw new Error('相机返回空图，请重新对准操作台。');
          lastPixels = new Uint8Array(pixels);
          lastTime = now;
          return { blob, time: now };
        } finally {
          if (resized) resized.close();
          bitmap.close();
        }
      }
    };
  } catch (error) { close(); throw error; }
}

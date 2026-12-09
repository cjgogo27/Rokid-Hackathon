// The camera service can settle after its timeout or after the page was closed.
// Dispose that particular result; never attach it to a later practice session.
export function limited(start, ms, dispose) {
  return new Promise((resolve,reject)=>{
    let finished=false;
    const timer=setTimeout(()=>{
      finished=true;
      const error=new Error('camera wait expired');
      error.name='TimeoutError';
      reject(error);
    },ms);
    Promise.resolve().then(start).then(value=>{
      if(finished){if(dispose) dispose(value);return;}
      finished=true;clearTimeout(timer);resolve(value);
    },error=>{
      if(finished) return;
      finished=true;clearTimeout(timer);reject(error);
    });
  });
}
export function stopStream(stream) {
  if(stream) for(const track of stream.getTracks()) track.stop();
}
export function closeBitmap(bitmap) { if(bitmap && bitmap.close) bitmap.close(); }
export function denied(error) {
  return /NotAllowedError|SecurityError|permission|denied|未授权|拒绝|权限/i.test(String(error));
}

export class FrameSource {
  constructor(nativeCamera, notify) {
    this.nativeCamera=nativeCamera; this.notify=notify; this.closed=false;
    this.stream=null; this.capture=null; this.context=null; this.mode='stream';
    this.stillInFlight=false;
  }
  close() { this.closed=true; stopStream(this.stream); this.stream=null; this.capture=null; this.context=null; }
  ensureOpen() { if(this.closed) throw new Error('cancelled'); }
  async open() {
    try {
      const stream=await limited(()=>navigator.mediaDevices.getUserMedia({
        audio:false,video:{width:{ideal:320},height:{ideal:240},frameRate:{ideal:15}}
      }),15000,stopStream);
      if(this.closed){stopStream(stream);this.ensureOpen();}
      this.stream=stream;
      const track=stream.getVideoTracks()[0];
      if(!track) throw new Error('missing video track');
      this.capture=new ImageCapture(track);
      if(typeof this.capture.grabFrame!=='function') this.toPhoto();
    } catch(error) {
      if(this.closed || denied(error) || error.name==='NotReadableError' || error.name==='TimeoutError') throw error;
      this.toPhoto();
    }
  }
  toPhoto() {
    this.ensureOpen();
    let context;
    try { context=this.nativeCamera(); } catch(e) {}
    if(context && typeof context.takePhoto==='function') {
      stopStream(this.stream);this.stream=null;this.capture=null;this.context=context;
    } else if(!this.capture || typeof this.capture.takePhoto!=='function') {
      throw new Error('no picture source');
    }
    this.mode='photo';
    this.notify('实时帧不可用，正在读取单张图像');
  }
  async takePicture() {
    this.ensureOpen();
    const camera=this.context || this.capture;
    const options={quality:'high',mode:'default',enableSystemPreview:false};
    const result=await limited(()=>camera.takePhoto(options),10000);
    this.ensureOpen();
    const blob=result && result.data?new Blob([result.data],{type:result.mimeType || 'image/jpeg'}):result;
    if(!blob || !blob.size) throw new Error('empty photo');
    return blob;
  }
  async read() {
    this.ensureOpen();
    if(this.mode==='stream'){
      try {
        const bitmap=await limited(()=>this.capture.grabFrame(),2200,closeBitmap);
        if(this.closed){closeBitmap(bitmap);this.ensureOpen();}
        if(bitmap && bitmap.width>1 && bitmap.height>1) return bitmap;
        closeBitmap(bitmap);
      } catch(error) { if(this.closed || denied(error)) throw error; }
      this.toPhoto();
    }
    if(this.stillInFlight) throw new Error('capture already pending');
    this.stillInFlight=true;
    try {
      const options={quality:'low',mode:'default',enableSystemPreview:false};
      const photo=await limited(()=>this.context?this.context.takePhoto(options):this.capture.takePhoto(options),8000);
      this.ensureOpen();
      if(!photo) throw new Error('empty photo');
      const blob=photo.data ? new Blob([photo.data],{type:photo.mimeType || 'image/jpeg'}) : photo;
      const bitmap=await limited(()=>createImageBitmap(blob,{resizeWidth:320,resizeQuality:'low'}),4500,closeBitmap);
      if(this.closed){closeBitmap(bitmap);this.ensureOpen();}
      return bitmap;
    } finally {this.stillInFlight=false;}
  }
}

export function inspectPixels(bytes,w,h) {
  // Sparse interior samples avoid spending a full scan of every capture on diagnostics.
  let lo=255,hi=0,signature=0;
  for(let j=1;j<=12;j++) for(let i=1;i<=16;i++){
    const k=4*(Math.floor(j*h/13)*w+Math.floor(i*w/17));
    const light=(bytes[k]+2*bytes[k+1]+bytes[k+2])>>2;
    lo=Math.min(lo,light);hi=Math.max(hi,light);
    signature=(Math.imul(signature,31)+light)|0;
  }
  return {dark:hi<12,uniform:hi-lo<3,signature};
}

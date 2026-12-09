import {endpoint,token} from '../contest.js';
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
export function closeBitmap(bitmap) { if(bitmap && bitmap.close) bitmap.close(); }
export function denied(error) {
  return /NotAllowedError|SecurityError|permission|denied|未授权|拒绝|权限/i.test(String(error));
}

export class FrameSource {
  constructor() {
    this.mode='remote';this.closed=false;this.request=null;
    this.key=Date.now().toString(16).padStart(12,'0')+Math.floor(Math.random()*281474976710656).toString(16).padStart(12,'0');
  }
  async call(path,data,photo=false) {
    if(this.closed) throw Error('cancelled');
    const req=new AbortController();this.request=req;
    const timer=setTimeout(()=>req.abort(),12000);
    try {
      const options={method:data?'POST':'GET',headers:{Authorization:'Bearer '+token},signal:req.signal,timeout:12000};
      if(data){options.headers['Content-Type']='application/json';options.body=JSON.stringify(data);}
      const r=await fetch(endpoint+path,options);
      if(!r.ok){const err=await r.json().catch(()=>({}));throw Error(err.error||'电脑摄像头连接失败');}
      if(photo)return new Blob([await r.arrayBuffer()],{type:'image/jpeg'});
      return await r.json();
    } finally {clearTimeout(timer);if(this.request===req)this.request=null;}
  }
  async open() {
    let r=await this.call('/round/begin',{key:this.key,mode:'coach'});
    while(r.state==='opening'&&!this.closed){
      await new Promise(resolve=>setTimeout(resolve,300));r=await this.call('/round/status',{key:this.key});
    }
    if(this.closed||r.state!=='recording')throw Error('电脑摄像头未就绪');
  }
  async takePicture(){return this.call('/round/coach/'+this.key+'.jpg',null,true);}
  async read(){
    const bitmap=await createImageBitmap(await this.takePicture());
    if(this.closed){closeBitmap(bitmap);throw Error('cancelled');}
    return bitmap;
  }
  close(){
    if(this.closed)return;this.closed=true;if(this.request)this.request.abort();
    fetch(endpoint+'/round/cancel',{method:'POST',headers:{Authorization:'Bearer '+token,'Content-Type':'application/json'},
      body:JSON.stringify({key:this.key}),timeout:5000}).catch(()=>{});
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

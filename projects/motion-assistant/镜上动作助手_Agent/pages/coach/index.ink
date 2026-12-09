<script type="application/json" def>
{"navigationBarTitleText":"手势教练","navigationStyle":"custom"}
</script>
<script setup>
import wx from 'wx';
import model from '../../assets/coach/hands.wasm';
import { Tracker } from '../../lib/coach/tracker.js';
import { prepareModel } from '../../lib/coach/model.js';
import { modes, makeCoach, coachFrame, traceTap } from '../../lib/coach/coach.js';
import { FrameSource, inspectPixels, closeBitmap, denied, limited } from '../../lib/coach/camera.js';

export default {
  data: {
    modeName:'猫爪手型', heading:'猫爪手型', detail:'空手练习 · 弯曲食指和中指',
    status:'选择练习', indexText:'1 / 8', action:'轻点开始', active:false,
    showMap:false, previewUrl:'',
  },
  onLoad() {
    this.index=0; this.generation=0; this.threshold=1.78;
    try {
      const saved=Number(wx.getStorageSync('handson.claw.limit'));
      if(saved>=1.78 && saved<=2.4) this.threshold=saved;
    } catch(e) {}
  },
  onShow() { this.menu(); },
  cancel() {
    this.generation++;
    if(this.timer!=null) {clearTimeout(this.timer);this.timer=null;}
    this.releaseVideo();
    if(this.source) this.source.close();
    this.busy=false;this.shutterPending=false;this.hand=null;
    this.source=null; this.tracker=null; this.surface=null; this.ctx=null; this.previewCtx=null;
  },
  menu() {
    this.cancel();
    this.offerPhoto=false;
    const m=modes[this.index];
    this.setData({modeName:m.name,heading:m.name,detail:m.cue,status:'选择练习',
      indexText:(this.index+1)+' / '+modes.length,action:m.id==='album'?'查看快照':'轻点开始',active:false,showMap:false,previewUrl:''});
  },
  switchMode(delta) {
    this.index=(this.index+delta+modes.length)%modes.length;
    this.menu();
  },
  async start(photoOnly) {
    this.cancel();
    const token=this.generation;
    this.coach=makeCoach(modes[this.index].id,this.threshold);
    this.setData({active:true,status:'准备中',heading:'正在打开眼镜相机',
      detail:'首次使用请允许摄像头权限',action:'轻点停止',showMap:false});
    this.frames=0; this.flatFrames=0; this.sameFrames=0; this.lastSignature=null; this.sameSince=0; this.lastHeading='';
    this.lastMeter=0;this.messageUntil=0;this.handAt=0;
    this.source=new FrameSource(()=>wx.media.createCameraContext(),detail=>{
      if(token===this.generation) {this.releaseVideo();this.setData({previewUrl:'',status:'备用相机',heading:'正在切换取景',detail});}
    });
    try {
      this.loadEngine().catch(()=>{});
      if(photoOnly===true) this.source.toPhoto();
      else await this.source.open();
      if(token!==this.generation) return;
      let previewUrl='';
      if(this.source.mode==='stream'){
        try {previewUrl=URL.createObjectURL(this.source.stream);} catch(e) {}
      }
      this.videoUrl=previewUrl;
      this.setData({heading:'整只手入镜',detail:'手腕和五指放在取景中央',status:'相机已开',showMap:true,previewUrl});
      if(previewUrl) this.videoTimer=setTimeout(()=>{if(token===this.generation && !this.playing)this.videoFailed();},2200);
      this.timer=setTimeout(()=>this.tick(token),16);
    } catch(error) {
      if(token===this.generation) this.fail(error,'camera');
    }
  },
  async loadEngine(){
    if(!this.engineLoad) {
      this.engineLoad=model.arrayBuffer().then(bytes=>prepareModel(bytes))
        .catch(error=>{this.engineLoad=null;throw error;});
    }
    return this.engineLoad;
  },
  releaseVideo() {
    if(this.videoTimer!=null) clearTimeout(this.videoTimer);
    this.videoTimer=null;this.playing=false;
    if(this.videoUrl){try {URL.revokeObjectURL(this.videoUrl);} catch(e) {}}
    this.videoUrl='';
  },
  videoPlaying() {
    if(this.videoUrl) this.playing=true;
  },
  videoFailed() {
    if(!this.videoUrl)return;
    this.releaseVideo();
    this.setData({previewUrl:''});
  },
  draw(bitmap,hand,w,h) {
    try {
      const ctx=this.previewCtx || wx.createCanvasContext('finder',this);
      if(!ctx) return;
      this.previewCtx=ctx;
      const width=252,height=150,scale=Math.min(width/w,height/h),dw=w*scale,dh=h*scale;
      const x=(width-dw)/2,y=(height-dh)/2;
      ctx.clearRect(0,0,width,height);
      if(bitmap) ctx.drawImage(bitmap,x,y,dw,dh);
      if(this.coach && this.coach.id==='zone'){
        ctx.strokeStyle='#00ff65';ctx.lineWidth=2;
        ctx.strokeRect(x+dw*0.67,y+dh*0.10,dw*0.26,dh*0.42);
      }
      if(hand){
        ctx.fillStyle='#00ff65';
        for(const p of hand.landmarks) ctx.fillRect(x+dw*p.x-1.5,y+dh*p.y-1.5,3,3);
      }
      ctx.flush();
    } catch(error) {
      if(!this.previewWarning){this.previewWarning=true;console.warn('取景框',String(error));}
    }
  },
  update(data) {
    const change={};let any=false;
    for(const k of Object.keys(data)) if(this.data[k]!==data[k]){change[k]=data[k];any=true;}
    if(any) this.setData(change);
  },
  async saveShot(token) {
    this.shutterPending=false;
    let heading='照片未保存',detail='松开手后可重试';
    try {
      const lib=navigator.mediaLibrary;
      let useAlbum=!!lib && typeof lib.save==='function';
      if(useAlbum){
        this.update({heading:'准备拍照',detail:'首次请允许添加照片',status:'V 手势'});
        try{
          const permission=await limited(()=>lib.requestAuthorization('add','image'),30000);
          if(permission!=='granted' && permission!=='limited') throw new Error('photo permission denied');
        }catch(e){
          if(!this.albumUnavailable(e))throw e;
          useAlbum=false;
        }
      }
      if(token!==this.generation)return;
      this.update({heading:'正在拍照',detail:'保持取景稳定'});
      // The fallback keeps the gesture frame as seen in the finder. Some
      // hosts provide frame capture without a system still-camera backend.
      let blob;
      if(useAlbum) {
        try{blob=await this.source.takePicture();}
        catch(e){if(token!==this.generation || denied(e))throw e;}
      }
      if(token!==this.generation)return;
      if(useAlbum) {
        if(!blob)blob=await limited(()=>this.surface.convertToBlob({type:'image/jpeg',quality:0.87}),4000);
        const id='handson-'+Date.now()+'-'+this.frames;
        const ext=blob.type==='image/png'?'png':blob.type==='image/webp'?'webp':'jpg';
        try {
          const asset=await limited(()=>lib.save(blob,{filename:id+'.'+ext,idempotencyKey:id}),12000);
          if(!asset || !asset.id) throw new Error('未收到相册确认');
        }catch(e){
          if(!this.albumUnavailable(e))throw e;
          useAlbum=false;
        }
      }
      if(token!==this.generation)return;
      if(useAlbum){heading='照片已存入相册';detail='松开 V 手势可再拍';}
      else {heading='快照已保留';detail='到「上次快照」查看';}
      try{this.keepSnapshot();}catch(e){if(!useAlbum)throw e;}
    } catch(error){
      heading='照片未保存';
      if(denied(error)) detail='请允许添加照片后再试';
      else if(error.name==='TimeoutError') {heading='拍照或保存超时';detail='请先检查系统相册';}
      else detail='检查相机及相册权限';
      console.warn('Handson photo',String(error));
    } finally {
      if(token===this.generation){
        this.messageUntil=Date.now()+1800;
        this.update({heading,detail,status:'手势拍照'});console.log('Handson',heading);
      }
    }
  },
  albumUnavailable(error){
    return /NotSupportedError|does not implement|not configured|not supported|unavailable/i.test(String(error));
  },
  keepSnapshot(){
    // The camera surface still contains the confirmed V frame. Store it once,
    // on demand, also on hosts without a still-image encoder or media library.
    const width=this.surface.width,height=this.surface.height;
    const pixels=this.ctx.getImageData(0,0,width,height).data;
    let chars='';
    for(let i=0;i<pixels.length;i+=4096)chars+=String.fromCharCode(...pixels.subarray(i,i+4096));
    wx.setStorageSync('handson.lastPhoto',{width,height,data:btoa(chars)});
  },
  async reviewSnapshot(){
    this.cancel();this.coach=null;
    const token=this.generation;
    try{
      const saved=wx.getStorageSync('handson.lastPhoto');
      if(!saved || !saved.data){this.update({heading:'还没有快照',detail:'到「手势玩法」比 V 拍照'});return;}
      const {width,height}=saved;
      const chars=atob(saved.data);
      if(!(width>=2 && height>=2 && width<=320 && height<=320 && chars.length===4*width*height))throw new Error('invalid snapshot');
      const surface=new Canvas(width,height),ctx=surface.getContext('2d');
      const img=ctx.createImageData(width,height);
      for(let i=0;i<chars.length;i++)img.data[i]=chars.charCodeAt(i);
      ctx.putImageData(img,0,0);
      this.setData({active:true,showMap:true,previewUrl:'',heading:'上次快照',detail:'来自 V 手势拍照',indexText:'快照',action:'轻点返回'});
      await new Promise(r=>setTimeout(r,30));
      if(token===this.generation)this.draw(surface,null,width,height);
    }catch(e){if(token===this.generation)this.setData({showMap:false,active:false,heading:'快照读取失败',detail:'轻点重试',action:'轻点重试'});}
  },
  fail(error,stage) {
    this.cancel();
    let heading='相机暂时不可用',detail='检查相机权限和占用情况，再轻点重试';
    if(stage==='model'){heading='模型载入失败';detail='更新眼镜 AIUI 或重新下载智能体';}
    if(stage==='frame'){heading='画面读取中断';detail='检查相机和眼镜系统版本，再重试';}
    if(stage==='detect'){heading='手部计算中断';detail='轻点重新开始本次练习';}
    if(error.name==='TimeoutError' && stage!=='model'){heading='相机没有返回画面';detail='退出占用相机的功能，然后轻点重试';}
    if(error.name==='TimeoutError' && stage==='camera'){heading='等待相机授权超时';detail='确认相机权限后，轻点重试';}
    if(denied(error)){heading='请允许相机权限';detail='在设备权限中开启相机，再轻点重试';}
    this.offerPhoto=stage==='camera' && !denied(error);
    this.setData({heading,detail,status:'等待重试',active:false,showMap:false,previewUrl:'',action:this.offerPhoto?'轻点试单帧':'轻点重试'});
    console.warn('Hand tracker',stage,String(error));
  },
  async tick(token) {
    if(token!==this.generation) return;
    let bitmap=null;
    const start=Date.now();
    try {
      if(this.shutterPending) await this.saveShot(token);
      if(token!==this.generation) return;
      const paused=this.coach.id==='trace' && (this.coach.phase==='ready'||this.coach.phase==='done');
      const skip=this.busy && (this.playing || this.source.mode==='photo');
      if(!skip && !paused){
        bitmap=await this.source.read();
        if(token!==this.generation) return;
        const w=bitmap.width,h=bitmap.height,now=Date.now();
        this.frames++;
        if(now-this.lastMeter>=320){
          this.update({indexText:(this.source.mode==='stream'?'实时 ':'单帧 ')+this.frames});
          this.lastMeter=now;
        }
        if(!this.playing) this.draw(bitmap,now-this.handAt<240?this.hand:null,w,h);
        if(!this.busy && !this.shutterPending){
          const scale=Math.min(1,320/Math.max(w,h)),sw=Math.max(2,Math.round(w*scale)),sh=Math.max(2,Math.round(h*scale));
          if(!this.surface || this.surface.width!==sw || this.surface.height!==sh){
            this.surface=new Canvas(sw,sh);this.ctx=this.surface.getContext('2d');
          }
          this.ctx.drawImage(bitmap,0,0,sw,sh);
          const bytes=this.ctx.getImageData(0,0,sw,sh).data;
          this.busy=true;this.analyzingFrame=this.frames;
          this.analyze(token,bytes,sw,sh,now);
        }
      }
      if(token!==this.generation)return;
      if(this.playing && this.hand && Date.now()-this.handAt>=240){
        this.hand=null;this.draw(null,null,this.lastWidth||320,this.lastHeight||240);
      }
      const period=paused?180:this.source.mode==='photo'?150:this.busy && this.playing?32:80;
      this.timer=setTimeout(()=>this.tick(token),Math.max(1,period-(Date.now()-start)));
    } catch(error) {
      if(token===this.generation)this.fail(error,'frame');
    } finally {closeBitmap(bitmap);}
  },
  async analyze(token,bytes,w,h,capturedAt) {
    let stage='detect';
    try {
      this.lastWidth=w;this.lastHeight=h;
      const quality=inspectPixels(bytes,w,h);
      if(this.lastSignature!==quality.signature){this.sameSince=capturedAt;this.lastSignature=quality.signature;this.sameFrames=0;}
      else this.sameFrames++;
      const stale=this.source.mode==='stream' && this.sameFrames>=3 && capturedAt-this.sameSince>6500 && (!this.tracker || !this.tracker.region);
      this.flatFrames=quality.dark||quality.uniform?this.flatFrames+1:0;
      if(this.flatFrames || stale){
        this.hand=null;
        if(this.playing) this.draw(null,null,w,h);
        if(this.tracker) this.tracker.region=null;
        coachFrame(this.coach,null,w/h,capturedAt);
        if((this.flatFrames>=2 || stale) && this.source.mode==='stream'){
          this.source.toPhoto();this.flatFrames=0;this.lastSignature=null;
        }else this.update({status:'检查取景',heading:quality.dark?'画面过暗':'画面缺少细节',detail:'看向有光的手掌'});
        return;
      }
      if(!this.tracker){
        stage='model';
        this.update({status:'加载模型',heading:'整只手入镜',detail:'掌心朝向镜头'});
        const engine=await limited(()=>this.loadEngine(),16000);
        if(token!==this.generation)return;
        this.tracker=new Tracker(engine);
      }
      stage='detect';
      if(!this.lastHeading) this.update({status:'寻找手掌'});
      const hand=await this.tracker.detect(bytes,w,h,()=>token===this.generation);
      if(token!==this.generation)return;
      this.hand=hand;this.handAt=capturedAt;
      if(this.playing) this.draw(null,Date.now()-capturedAt<240?hand:null,w,h);
      else if(this.frames===this.analyzingFrame || this.source.mode==='photo')
        this.draw(this.surface,hand,w,h);
      const feedback=coachFrame(this.coach,hand?hand.landmarks:null,w/h,capturedAt);
      if(feedback.heading!==this.lastHeading){
        console.log('Handson',feedback.heading);this.lastHeading=feedback.heading;
      }
      if(feedback.shutter) this.shutterPending=true;
      if(feedback.threshold){
        this.threshold=feedback.threshold;
        try {wx.setStorageSync('handson.claw.limit',this.threshold);} catch(e) {}
        this.cancel();
        this.setData({heading:feedback.heading,detail:feedback.detail,status:feedback.status,active:false,action:'轻点再校准',showMap:false,previewUrl:''});
        return;
      }
      if(Date.now()<this.messageUntil && this.coach.id==='play' && feedback.status!=='手势警示')return;
      this.update({heading:feedback.heading,detail:feedback.detail,status:feedback.status,
        action:this.coach.id==='trace'?(this.coach.phase==='record'?'轻点录完':this.coach.phase==='ready'?'轻点对照':this.coach.phase==='done'?'轻点再练':'轻点停止'):'轻点停止'});
    } catch(error) {
      if(token===this.generation) this.fail(error,stage);
    } finally {if(token===this.generation)this.busy=false;}
  },
  tap() {
    if(modes[this.index].id==='album'){
      if(this.data.active)this.menu();else this.reviewSnapshot();
      return;
    }
    if(!this.data.active){const photo=this.offerPhoto;this.offerPhoto=false;this.start(photo);return;}
    if(this.tracker && this.coach.id==='trace'){
      const feedback=traceTap(this.coach);
      if(feedback) {
        this.setData({...feedback, action:this.coach.phase==='ready'?'轻点对照':this.coach.phase==='compare'?'轻点停止':'轻点录完'});
        return;
      }
    }
    this.menu();
  },
  previous() {this.switchMode(-1);},
  next() {this.switchMode(1);},
  backHome() {
    this.cancel();
    wx.navigateBack({delta:1,fail:()=>this.menu()});
  },
  onKeyUp(event) {
    const key=event.code || event.key;
    if(key==='Enter' || key==='ArrowUp' || key==='ArrowDown' || key==='ArrowLeft' || key==='ArrowRight' || key==='Backspace'){
      event.preventDefault();
      if(key==='Enter') this.tap();
      else if(key==='Backspace'){
        if(this.data.active) this.menu(); else this.backHome();
      } else this.switchMode(key==='ArrowUp'||key==='ArrowLeft'?-1:1);
    }
  },
  onHide(){this.cancel();},
  onUnload(){this.cancel();}
};
</script>
<page>
  <view class="screen">
    <view class="live" ink:if="{{showMap}}">
      <view class="rail">
        <text class="label">{{modeName}}</text>
        <text class="heading">{{heading}}</text>
        <text class="nav" bindtap="previous">‹ 上一项</text>
      </view>
      <view class="finder">
        <video ink:if="{{previewUrl}}" src="{{previewUrl}}" class="feed" object-fit="contain" autoplay muted bindplaying="videoPlaying" binderror="videoFailed"></video>
        <canvas class="overlay" id="finder" width="252" height="150"></canvas>
      </view>
      <view class="rail right">
        <text class="label">{{indexText}}</text>
        <text class="detail">{{detail}}</text>
        <text class="action" bindtap="tap">{{action}}</text>
        <text class="nav" bindtap="next">下一项 ›</text>
      </view>
    </view>
    <view class="menu" ink:else>
      <text class="label">{{status}}　{{indexText}}</text>
      <text class="title">{{heading}}</text>
      <text class="cue">{{detail}}</text>
      <view class="controls">
        <text class="nav" bindtap="backHome">返回首页</text>
        <text class="nav" bindtap="previous">‹ 上一项</text>
        <text class="action" bindtap="tap">{{action}}</text>
        <text class="nav" bindtap="next">下一项 ›</text>
      </view>
    </view>
  </view>
</page>
<style>
.screen { background-color:#000; color:#00ff68; width:100%; height:100%; display:flex; flex-direction:column; justify-content:center; }
.live { width:100%; height:150px; display:flex; flex-direction:row; align-items:center; justify-content:center; }
.finder { position:relative; width:252px; height:150px; flex-shrink:0; background-color:#000; }
.feed,.overlay { position:absolute; left:0; top:0; width:252px; height:150px; }
.rail { flex:1; height:146px; box-sizing:border-box; padding:4px 5px; display:flex; flex-direction:column; justify-content:space-between; }
.right { align-items:flex-end; }
.label,.nav { font-size:13px; line-height:17px; color:#00da60; }
.heading { font-size:20px; font-weight:bold; line-height:23px; }
.detail { font-size:15px; line-height:18px; }
.action { font-size:16px; line-height:20px; font-weight:bold; }
.menu { width:100%; height:144px; display:flex; flex-direction:column; align-items:center; justify-content:space-around; }
.title { font-size:30px; line-height:35px; font-weight:bold; }
.cue { font-size:18px; line-height:23px; }
.controls { width:94%; display:flex; flex-direction:row; align-items:center; justify-content:space-between; }
</style>

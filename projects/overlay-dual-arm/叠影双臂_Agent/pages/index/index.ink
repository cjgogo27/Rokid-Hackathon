<script type="application/json" def>
{"navigationBarTitleText":"叠影双臂","navigationStyle":"custom"}
</script>
<script setup>
import wx from 'wx';
import { openCamera } from '../../lib/camera.js';
import { endpoint,token } from '../../lib/connection.js';
import yellowReplay from '../../lib/replay-yellow.js';
import blueReplay from '../../lib/replay-blue.js';

const stages={reset:'准备机器人',observe:'定位方块',approach:'靠近',pinch:'夹紧',lift:'抬升',carry:'搬运',place:'放置',withdraw:'撤手',settle:'检查稳定性'};
const order=c=>c==='blue'?'蓝块在上':'黄块在上';
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const home={screen:'home',title:'叠影双臂',detail:'完成一次操作，查看机器人回放。',action:'开始操作',second:'看回放',third:'眼镜示范',slot:0,info:'黄块 40  ·  蓝块 41',picture:false};
const sourceLabel=s=>s.source==='planned'?'规划轨迹':'实测轨迹';

async function replayBytes(base64,active){
  const chars='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  const length=base64.indexOf('=');
  const end=length<0?base64.length:length;
  const out=new Uint8Array(Math.floor(end*6/8));
  let bits=0,buffer=0,index=0;
  for(let start=0;start<end;start+=2048){
    if(!active())return null;
    const limit=Math.min(end,start+2048);
    for(let i=start;i<limit;i++){
      buffer=(buffer<<6)|chars.indexOf(base64[i]);bits+=6;
      if(bits>=8){bits-=8;out[index++]=(buffer>>bits)&255;}
    }
    await wait(0);
  }
  return out;
}

export default {
  data:{...home},
  onLoad(){
    try{this.profile=wx.getStorageSync('tagpath.camera.profile');}catch(_){}
    if(!this.profile){this.profile='cam_'+Date.now().toString(36)+'_'+Math.random().toString(36).slice(2,12);try{wx.setStorageSync('tagpath.camera.profile',this.profile);}catch(_){}}
    this.ver=0;this.shot=0;this.session='';this.cam=null;this.atlas=null;this.slot=0;},
  onHide(){this.reset();}, onUnload(){this.reset();},
  onKeyUp(e){
    const k=e.code||e.key;
    if(k==='Enter'){e.preventDefault();this.primary();}
    if(k==='Backspace' && this.data.screen!=='home'){e.preventDefault();this.reset();}
    if(['ArrowDown','ArrowRight','ArrowUp','ArrowLeft'].includes(k)){
      e.preventDefault();const count=this.data.third?3:(this.data.second?2:1);
      const step=(k==='ArrowUp'||k==='ArrowLeft')?-1:1;
      this.slot=(this.slot+step+count)%count;this.setData({slot:this.slot});
    }
  },
  primary(){
    if(this.slot===1)this.secondaryTap();else if(this.slot===2)this.thirdTap();else this.firstTap();
  },
  firstTap(){
    const s=this.data.screen;
    if(s==='home')return this.start('contest');
    if(s==='contest')return this.resumeLast();
    if(s==='captureMenu')return this.start('show');
    if(s==='resumeError')return this.contestMenu();
    if(s==='choose')return this.showLocal('yellow','手选顺序');
    if(s==='finishChoice')return this.finishOnce(40);
    if(s==='finishRetry')return this.finishOnce(this.finishTag);
    if(s==='finishing')return;
    if(s==='setup')return this.start('metric');
    if(s==='error')return this.lastMode==='contest'?this.contestMenu():(this.lastMode==='show'?this.chooseOrder():this.start('metric'));
    if(s==='done')return this.replay();
    if(s==='replay'){this.ver++;this.finishView();return;}
    if(s==='watch'&&['show','contest'].includes(this.lastMode))return this.finishOnce();
    if(s==='starting'&&this.lastMode==='show')return this.chooseOrder();
    this.reset();
  },
  secondaryTap(){
    const s=this.data.screen;
    if(s==='home')return this.contestMenu();
    if(s==='contest')return this.chooseOrder();
    if(s==='captureMenu')return this.metricMenu();
    if(s==='choose')return this.showLocal('blue','手选顺序');
    if(s==='finishChoice')return this.finishOnce(41);
    if(s==='setup')return this.start('recalibrate');
    this.reset();
  },
  thirdTap(){
    if(this.data.screen==='home'){
      this.reset();this.setData({screen:'captureMenu',title:'眼镜摄像头示范',detail:'用眼镜记录本次操作。',action:'开始操作',second:'轨迹采集',third:'返回'});
    }else this.reset();
  },
  metricMenu(){
    this.reset();this.setData({screen:'setup',title:'真实尺度轨迹',detail:'用桌面标定板采集搬运路径。',action:'开始操作',second:'重新标定',third:'返回'});
  },
  contestMenu(){
    this.reset();this.setData({screen:'contest',title:'看回放',detail:'查看操作结果，或选择示例。',action:'操作回放',second:'示例回放',third:'返回'});
  },
  async resumeLast(){
    this.reset();const ver=this.ver;
    try{
      this.session=wx.getStorageSync('tagpath.last.result')||'';
      if(!this.session)throw Error('尚无本轮生成的结果，请先做一次示范。');
      this.setData({screen:'resume',title:'加载回放',detail:'连接仿真电脑',action:'返回',second:'',third:''});
      const state=await this.call('/resume',null,ver);if(ver!==this.ver)return;
      if(state.state!=='done'&&state.state!=='sim')throw Error(state.error||'这轮尚无可播放结果。');
      await this.simView(state,ver);
    }catch(e){if(ver===this.ver){this.session='';this.setData({screen:'resumeError',title:'暂时无法回看',detail:String(e.message||e),action:'返回',second:'',third:''});}}
  },
  chooseOrder(){
    this.reset();this.setData({screen:'choose',title:'手选回放',detail:'选择上方的方块。',action:'黄 40 在上',second:'蓝 41 在上',third:'返回'});
  },
  showLocal(top,source){
    this.reset();this.clip=top==='blue'?blueReplay:yellowReplay;
    this.result={top,source,metrics:{frames:this.clip.frames,fps:this.clip.fps}};
    this.setData({title:order(top)});return this.replay();
  },
  reset(){
    this.ver++;this.shot=0;this.slot=0;
    if(this.request)this.request.abort();
    if(this.timer)clearTimeout(this.timer);
    if(this.cam)this.cam.close();
    if(this.atlas)this.atlas.close();
    this.cam=null;this.atlas=null;this.clip=null;this.result=null;this.request=null;this.timer=null;this.frameUpload=null;
    const session=this.session;this.session='';
    if(session)this.endSession(session);
    this.setData({...home,slot:0});
  },
  endSession(session){
    fetch(endpoint+'/stop',{method:'POST',timeout:4000,headers:{Authorization:'Bearer '+token,'X-Session':session},body:''}).catch(()=>{});
  },
  async call(path,body,ver,stamp){
    const req=new AbortController();this.request=req;
    const headers={Authorization:'Bearer '+token,'X-Session':this.session,'X-Profile':this.profile,'X-Color-Map':'40-yellow'};
    if(path==='/start-metric'&&this.forceCalibration)headers['X-Recalibrate']='1';
    if(body){headers['Content-Type']='image/jpeg';headers['X-Seq']=String(++this.shot);headers['X-Captured-Ms']=String(stamp);}
    const timeout=path==='/replay'?75000:17000;
    const timer=setTimeout(()=>req.abort(),timeout+1000);
    try{
      const r=await fetch(endpoint+path,{method:'POST',headers,signal:req.signal,body:body||'',timeout});
      if(!r.ok)throw Error('仿真服务返回 '+r.status+'，请检查控制电脑和隧道。');
      if(path==='/preview'||path==='/replay'){
        if(r.status===204)return null;
        return await createImageBitmap(new Blob([await r.arrayBuffer()],{type:'image/jpeg'}));
      }
      return await r.json();
    }finally{clearTimeout(timer);if(ver===this.ver)this.request=null;}
  },
  async start(mode){
    this.forceCalibration=mode==='recalibrate';this.lastMode=mode;const quick=mode==='show';
    this.reset();const ver=this.ver;
    const contest=mode==='contest';
    this.setData({screen:'starting',title:contest?'连接仿真电脑':(quick?'开始操作':'正在连接'),detail:contest?'准备开始。':(quick?'正在连接服务。':'打开眼镜摄像头后自动观察。'),action:quick?'手选回放':'取消',second:quick?'返回':'',third:''});
    try{
      const result=await this.call(contest?'/start-recording':(quick?'/start-once':'/start-metric'),null,ver);
      if(ver!==this.ver){this.endSession(result.session);return;}
      this.session=result.session;
      if(contest){
        this.setData({screen:'watch',title:'开始操作',detail:'完成后按「停止并生成」。',action:'停止并生成',second:'返回',third:'',info:'黄块 40 · 蓝块 41'});
        while(ver===this.ver){
          const state=await this.call('/state',null,ver);if(ver!==this.ver)return;
          if(state.state==='sim'||state.state==='done'){await this.simView(state,ver);return;}
          if(state.state!=='watch')throw Error(state.error||'本轮已结束。');
          this.setData({detail:state.hint});await wait(650);
        }
        return;
      }
      const cam=await openCamera();
      if(ver!==this.ver){cam.close();return;}
      this.cam=cam;
      this.setData({screen:'watch',title:quick?'开始操作':'准备操作',detail:quick?'完成后按「停止并生成」。':(result.calibrating?'从不同距离和角度看桌面板':'看一眼桌面板和两个方块'),action:quick?'停止并生成':'取消采集',info:'黄块 40 · 蓝块 41'});
      const sample=()=>cam.sample().then(shot=>({shot}),error=>({error}));
      let pending=sample();
      while(ver===this.ver){
        const next=await pending;
        if(ver!==this.ver)return;
        if(next.error)throw next.error;
        const shot=next.shot;
        const bytes=await shot.blob.arrayBuffer();if(ver!==this.ver)return;
        pending=sample();
        this.frameUpload=this.call('/frame',bytes,ver,shot.time);
        const state=await this.frameUpload;if(ver!==this.ver)return;
        this.frameUpload=null;
        if(state.state==='watch'){this.setData({title:quick?'开始操作':(state.calibrating?'标定眼镜相机':'记录操作轨迹'),detail:state.hint});continue;}
        cam.close();this.cam=null;
        if(state.state==='failed')throw Error(state.error);
        await this.simView(state,ver);return;
      }
    }catch(e){if(ver===this.ver)this.fail(e);}
  },
  async finishOnce(tag){
    const ver=++this.ver;this.finishTag=tag;this.slot=0;
    this.setData({screen:'finishing',slot:0,title:'本次采集已停止',detail:'正在生成仿真',action:'请稍候',second:'',third:''});
    if(this.cam){this.cam.close();this.cam=null;}
    try{
      if(this.frameUpload){try{await this.frameUpload;}catch(_){}if(ver!==this.ver)return;this.frameUpload=null;}
      const state=await this.call(tag?'/finish-'+tag:'/finish',null,ver);if(ver!==this.ver)return;
      if(state.state==='choose'){
        this.setData({screen:'finishChoice',title:'哪块在上？',detail:'已停止采集，选一次即可生成仿真。',action:'黄 40 在上',second:'蓝 41 在上',third:'返回'});return;
      }
      if(state.state==='failed')throw Error(state.error);
      await this.simView(state,ver);
    }catch(e){if(ver===this.ver)this.setData({screen:'finishRetry',title:'生成连接中断',detail:String(e.message||e).slice(0,70),action:'取回本轮结果',second:'回首页'});}
  },
  async simView(state,ver){
    if(this.session){try{wx.setStorageSync('tagpath.last.result',this.session);}catch(_){}}
    this.slot=0;this.setData({screen:'sim',title:order(state.top),detail:'仿真计算中',info:'EHR21G',action:'退出仿真',second:'',third:'',slot:0,picture:true});
    let last=Date.now();
    while(ver===this.ver){
      if(state.state==='done'){
        this.result=state;this.finishView();await this.replay();return;
      }
      if(state.state!=='sim')throw Error(state.error||'本次仿真已结束。');
      this.setData({detail:state.phase==='queued'?'等待仿真':(stages[state.phase]||'计算中'),info:sourceLabel(state)});
      const frame=await this.call('/preview',null,ver);
      if(frame){try{if(ver===this.ver)this.draw(frame);}finally{frame.close();}}
      await wait(400);if(ver!==this.ver)return;
      if(Date.now()-last>360000)throw Error('本次仿真超时，请检查电脑端。');
      state=await this.call('/state',null,ver);if(ver!==this.ver)return;
    }
  },
  draw(b,i){
    const ctx=wx.createCanvasContext('simframe',this);
    if(!ctx)return;
    if(i===undefined)ctx.drawImage(b,0,0,256,160);
    else {
      const w=this.clip?this.clip.width:272,h=this.clip?this.clip.height:170;
      ctx.drawImage(b,(i%6)*w,Math.floor(i/6)*h,w,h,0,0,256,160);
    }
    ctx.flush();
  },
  finishView(){
    const m=this.result.metrics;this.slot=0;
    const detail=this.clip?'已播放所选顺序的标准仿真':(m.tracking?'轨迹均方根误差 '+(1000*m.tracking.rms_m).toFixed(1)+' mm':'本次操作回放已完成');
    this.setData({screen:'done',picture:true,title:order(this.result.top),detail,info:this.clip?this.result.source:sourceLabel(this.result),action:'再看回放',second:'回首页',third:'',slot:0});
  },
  async replay(){
    const ver=++this.ver;
    this.slot=0;this.setData({screen:'replay',picture:true,info:this.clip?this.result.source+' · 标准仿真':sourceLabel(this.result),detail:'载入仿真回放',action:'结束回放',second:'',third:'',slot:0});
    try{
      if(!this.atlas){
        let b;
        if(this.clip){
          const bytes=await replayBytes(this.clip.jpeg,()=>ver===this.ver);
          if(!bytes||ver!==this.ver)return;
          b=await createImageBitmap(new Blob([bytes.buffer],{type:'image/jpeg'}));
        }else b=await this.call('/replay',null,ver);
        if(ver!==this.ver){if(b)b.close();return;}
        this.atlas=b;
      }
      const count=this.result.metrics.frames,fps=this.result.metrics.fps||4;
      for(let i=0;i<count&&ver===this.ver;i++){
        this.draw(this.atlas,i);
        if(i%fps===0)this.setData({detail:'回放 '+Math.floor(i/fps)+' / '+Math.ceil(count/fps)+' 秒'});
        await wait(1000/fps);
      }
      if(ver===this.ver)this.finishView();
    }catch(e){
      if(ver===this.ver){
        this.finishView();
        this.setData({detail:'回放载入中断，可重试同一次结果。',action:'重载回放'});
      }
    }
  },
  fail(e){
    const detail=String(e.message||e).slice(0,100);
    this.reset();this.setData({screen:'error',title:'本轮连接中断',detail,info:'EHR21G',action:this.lastMode==='contest'?'返回':(this.lastMode==='show'?'手选回放':'重新开始'),second:'回首页',third:''});
  }
};
</script>
<page>
  <view class="shell">
    <canvas ink:if="{{picture}}" class="pic" id="simframe" width="256" height="160"></canvas>
    <view class="body {{picture?'side':''}}">
      <text ink:if="{{info}}" class="info">{{info}}</text>
      <text class="title {{picture?'sideTitle':''}}">{{title}}</text>
      <text class="detail {{picture?'sideDetail':''}}">{{detail}}</text>
      <view class="actions {{picture?'sideActions':''}}">
        <text class="button {{picture?'smallButton':''}} {{slot===0?'selected':''}}" bindtap="firstTap">{{action}}</text>
        <text ink:if="{{second}}" class="button {{picture?'smallButton':''}} {{slot===1?'selected':''}}" bindtap="secondaryTap">{{second}}</text>
        <text ink:if="{{third}}" class="button {{slot===2?'selected':''}}" bindtap="thirdTap">{{third}}</text>
      </view>
    </view>
  </view>
</page>
<style>
.shell{height:100%;width:100%;background:#000;color:#fff;display:flex;flex-direction:row;align-items:center}
.pic{width:256px;height:160px;flex-shrink:0}
.body{flex:1;min-width:0;padding:8px 20px;display:flex;flex-direction:column;justify-content:center;align-items:flex-start}
.side{padding:4px 10px}
.info{font-size:15px;line-height:20px;color:#ccc}
.title{font-size:32px;line-height:40px;font-weight:bold;margin-top:3px}
.sideTitle{font-size:24px;line-height:29px}
.detail{font-size:18px;line-height:24px;color:#eee;margin-top:4px}
.sideDetail{font-size:16px;line-height:21px}
.actions{display:flex;flex-direction:row;flex-wrap:wrap;margin-top:14px}
.sideActions{margin-top:9px}
.button{font-size:18px;line-height:24px;padding:7px 12px;margin-right:8px;margin-bottom:3px;border:1px solid #aaa;border-radius:7px;color:#fff}
.smallButton{font-size:15px;line-height:20px;padding:5px 7px;margin-right:4px}
.selected{background:#fff;border-color:#fff;color:#000;font-weight:bold}
</style>

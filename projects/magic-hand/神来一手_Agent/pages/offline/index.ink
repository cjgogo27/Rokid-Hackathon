<script type="application/json" def>
{"navigationBarTitleText":"录屏后处理","navigationStyle":"custom"}
</script>
<script setup>
import wx from 'wx';
import {endpoint,token} from '../../lib/contest.js';
import {addFrame, recordingRecord} from '../../lib/records.js';
import {generate} from '../../lib/understand.js';
const titles={sop:'随手成册',rps:'灵巧手猜拳',follow:'动作跟随'};
const words={rock:'石头',paper:'布',scissors:'剪刀'};
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
export default {
 data:{title:'系统 AR 录屏',detail:'',actions:[],cursor:0,showHand:false},
 onLoad(opts){this.mode=opts&&titles[opts.mode]?opts.mode:'sop';this.rev=0;this.run=null;this.idle();},
 idle(){this.stop();this.result=null;this.task=null;this.file=null;this.view('record',titles[this.mode]+' · 现场演示',this.mode==='sop'?'保持 AR 录屏，把桌面和操作物放进电脑摄像头视野。':'保持 AR 录屏，向电脑摄像头展示一只手。',['开始演示','返回']);},
 onHide(){this.stop();if(this.screen!=='record')this.idle();},onUnload(){this.stop();},
 view(s,title,detail,actions){this.screen=s;this.setData({title,detail,actions,cursor:0,showHand:s==='replay'});},
 stop(){this.rev++;if(this.pulse!=null){clearTimeout(this.pulse);this.pulse=null;}if(this.abort){this.abort.abort();this.abort=null;}
  if(this.liveKey){const key=this.liveKey;this.liveKey=null;this.api('/round/cancel',{key},false).catch(()=>{});}
  if(this.driveSession&&this.result){
   const session=this.driveSession;this.driveSession=null;
   this.api('/offline/stop',{job:this.result.job,index:this.driveIndex||0,session},false).catch(()=>{});
 }},
 async api(path,data,track=true,raw=false){
  const c=new AbortController();if(track)this.abort=c;
  const timer=setTimeout(()=>c.abort(),16000);
  try{
   const options={method:data?'POST':'GET',headers:{Authorization:'Bearer '+token},timeout:16000,signal:c.signal,redirect:'error'};
   if(data){options.headers['Content-Type']='application/json';options.body=JSON.stringify(data);}
   const response=await fetch(endpoint+path,options);
   if(!response.ok){let msg;try{msg=(await response.json()).error;}catch(_){}throw Error(msg||'控制电脑返回 '+response.status);}
   return raw?new Blob([await response.arrayBuffer()],{type:'image/jpeg'}):await response.json();
  }finally{clearTimeout(timer);if(this.abort===c)this.abort=null;}
 },
 onKeyUp(e){const k=e.code||e.key;if(!['Enter','Backspace','ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(k))return;
  if(e.preventDefault)e.preventDefault();if(k==='Backspace'){this.back();return;}
  if(k==='Enter'){this.choose(this.data.cursor);return;}const n=this.data.actions.length;if(n)this.setData({cursor:(this.data.cursor+(k==='ArrowLeft'||k==='ArrowUp'?-1:1)+n)%n});
 },
 tap(e){this.choose(Number(e.currentTarget.dataset.index));},
 back(){if(this.screen==='record'){this.stop();wx.navigateBack({delta:1});}else this.idle();},
 choose(i){
  const a=this.data.actions[i];if(!a)return;
  if(a==='开始演示')this.beginDemo();
  else if(a==='查看本轮手册')this.showStep(0);
  else if(a==='下一步')this.showStep(this.step+1);
  else if(a==='上一步')this.showStep(this.step-1);
  else if(a==='结束演示并生成')this.finishDemo();
  else if(a==='重试处理')this.process();
  else if(a==='回看手势')this.replay(false);
  else if(a==='真手复现')this.replay(true);
  else if(a==='回首页看历史'){this.stop();wx.navigateBack({delta:1});}
  else if(a==='回到结果'){this.stop();this.done();}
  else this.back();
 },
 async beginDemo(){this.stop();const v=this.rev;
  const key=Date.now().toString(16).padStart(12,'0')+Math.floor(Math.random()*281474976710656).toString(16).padStart(12,'0');
  this.liveKey=key;this.view('opening','连接电脑摄像头','请稍候，系统 AR 录屏继续。',['返回']);
  try{
   const r=await this.api('/round/begin',{key,mode:this.mode});if(v!==this.rev)return;
   this.readyDemo(r,key,v);
  }catch(e){if(v===this.rev){this.stop();this.view('error','未能开始演示',String(e.message||e),['开始演示','返回']);}}
 },
 readyDemo(r,key,v){
  if(r.state==='recording'&&this.screen!=='demo')this.view('demo','可以开始操作',this.mode==='sop'?'完成操作后点下方按钮。':'面向电脑摄像头出手，每个手势保持片刻。',['结束演示并生成','返回']);
  if(!['opening','recording'].includes(r.state))throw Error('本轮采集已中断，请重新开始。');
  this.pulse=setTimeout(async()=>{if(v!==this.rev||this.screen==='finishing')return;
   try{const state=await this.api('/round/status',{key},false);if(v===this.rev&&this.screen!=='finishing')this.readyDemo(state,key,v);}
   catch(e){if(v===this.rev&&this.screen!=='finishing'){this.stop();this.view('error','电脑连接中断',String(e.message||e),['开始演示','返回']);}}
  },r.state==='opening'?650:8000);
 },
 async finishDemo(){if(!this.liveKey)return;const key=this.liveKey,v=this.rev;
  if(this.pulse!=null)clearTimeout(this.pulse);
  this.view('finishing','正在结束本轮','系统 AR 录屏继续。',['返回']);
  try{let r=await this.api('/round/finish',{key});
   while(v===this.rev&&r.state==='finishing'){await sleep(450);if(v!==this.rev)return;r=await this.api('/round/status',{key});}
   if(v!==this.rev)return;if(r.state!=='finished'||!r.job)throw Error('未能保存本轮画面。');
   this.liveKey=null;this.task=r.job;this.file={id:key,name:titles[this.mode]+'现场演示'};await this.process();
  }catch(e){if(v===this.rev)this.view('finishError','本轮尚未确认完成',String(e.message||e),['结束演示并生成','返回']);}
 },
 async process(){this.stop();const v=this.rev;this.view('processing','录屏后处理',this.file.name,['返回']);
  try{
   const task={job:this.task};let result;
   while(v===this.rev){
    result=await this.api('/offline/'+task.job+'/state');if(v!==this.rev)return;
    if(result.state==='done')break;
    if(result.state!=='processing')throw Error(result.error||'文件处理失败，请重试。');
    await sleep(600);
   }
   if(v!==this.rev)return;this.result=result;
   if(this.mode==='sop'){
    const record=await recordingRecord(this.file.id,this.file.name);if(v!==this.rev)return;
    for(let i=record.frames.length;i<result.frames.length;i++){
     if(v!==this.rev)return;
     const f=result.frames[i];this.setData({detail:'保存录屏画面 '+(i+1)+' / '+result.frames.length});
     const blob=await this.api('/offline/'+task.job+'/'+f.frame+'.jpg',null,true,true);
     if(v!==this.rev)return;await addFrame(record,blob,f.ms,false);
    }
    if(v!==this.rev)return;
    if(record.cursor<record.frames.length)await generate(record,(a,b)=>{if(v===this.rev)this.setData({detail:'模型正在整理第 '+a+' 至 '+b+' 帧。'});},()=>v===this.rev);
    if(v!==this.rev)return;
    this.record=record;
    this.view('saved',record.steps.length?'手册已保存':'没有识别出明确操作',record.steps.length?record.title+' · '+record.steps.length+' 步':'本轮画面已保存，可在历史手册复核。',record.steps.length?['查看本轮手册','回首页看历史']:['回首页看历史']);return;
   }
   this.done();
  }catch(e){if(v===this.rev)this.view('error','后处理未完成',String(e.message||e),['重试处理','返回']);}
 },
 showStep(i){const r=this.record;if(!r||!r.steps[i])return;
  this.step=i;const s=r.steps[i],actions=[];
  if(i+1<r.steps.length)actions.push('下一步');if(i>0)actions.push('上一步');actions.push('回首页看历史');
  this.view('step',(i+1)+' / '+r.steps.length+'　'+s.action,s.detail+(s.check?'　复核：'+s.check:''),actions);
 },
 done(){const r=this.result;if(!r)return this.idle();
  const first=r.frames[0];const detail=this.mode==='rps'&&first?'首轮：对方出'+words[first.gesture]+'，灵巧手应出'+words[first.reply]+'。':r.name;
  this.view('result',r.frames.length?(this.mode==='rps'?'识别到 '+r.frames.length+' 轮出拳':'识别到 '+r.frames.length+' 个手势画面'):'没有识别到稳定的单手',first?detail:'请确认录屏中完整展示了一只手，出拳保持片刻。',first?['回看手势','真手复现','返回']:['返回']);
 },
 draw(points){const ctx=wx.createCanvasContext('outline',this);if(!ctx||!points||!points.length)return;
  const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);const x=Math.min(...xs),y=Math.min(...ys);
  const sx=Math.max(.001,Math.max(...xs)-x),sy=Math.max(.001,Math.max(...ys)-y),scale=Math.min(148/sx,106/sy);
  const p=points.map(a=>[6+(a[0]-x)*scale,6+(a[1]-y)*scale]);ctx.fillStyle='#000';ctx.fillRect(0,0,160,120);ctx.strokeStyle='#fff';ctx.lineWidth=2;
  for(const chain of [[0,1,2,3,4],[0,5,6,7,8],[5,9,10,11,12],[9,13,14,15,16],[13,17,18,19,20],[17,0]]){
   ctx.beginPath();ctx.moveTo(p[chain[0]][0],p[chain[0]][1]);for(let i=1;i<chain.length;i++)ctx.lineTo(p[chain[i]][0],p[chain[i]][1]);ctx.stroke();
  }ctx.flush();
 },
 async replay(drive){
  this.stop();const v=this.rev,r=this.result;
  this.driveSession=drive?'of-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2):null;
  this.view('replay',drive?'真手复现':'录屏手势回放','准备回放。',['回到结果']);
  try{await sleep(100);
   for(let i=0;i<r.frames.length&&v===this.rev;i++){
    const f=r.frames[i];let detail=this.mode==='rps'?'对方：'+words[f.gesture]+'　应出：'+words[f.reply]:'动作跟随';
    if(drive){
     this.driveIndex=i;let result;
     for(let k=0;k<(this.mode==='rps'?2:1);k++){
      if(v!==this.rev)return;
      result=await this.api('/offline/drive',{job:r.job,index:i,session:this.driveSession});
     }
     if(!result.hardware||!['played','held','tracking'].includes(result.status))throw Error('真手未确认执行，请检查串口及电源。');
     detail+=' · 已下发';
    }
    if(v!==this.rev)return;this.draw(f.points);this.setData({detail:(i+1)+' / '+r.frames.length+'　'+detail});
    await sleep(this.mode==='rps'?850:Math.max(100,Math.min(700,(r.frames[i+1]?.ms||f.ms+250)-f.ms)));
   }
   if(v===this.rev){this.stop();this.done();}
  }catch(e){if(v===this.rev){this.stop();this.view('error','复现未完成',String(e.message||e),['回到结果']);}}
 }
};
</script>
<page><view class="body"><text class="title">{{title}}</text><text class="detail">{{detail}}</text>
<canvas ink:if="{{showHand}}" class="pic" id="outline" width="160" height="120"></canvas>
<view class="menu"><view ink:for="{{actions}}" ink:key="*this" data-index="{{index}}" bindtap="tap" class="button {{cursor===index?'sel':''}}"><text>{{item}}</text></view></view>
</view></page>
<style>
.body{height:100%;width:100%;box-sizing:border-box;padding:12px 16px;background:#000;color:#fff;display:flex;flex-direction:column}
.title{font-size:23px;font-weight:700}.detail{font-size:17px;margin-top:8px}.pic{width:128px;height:96px}.menu{display:flex;flex-direction:row;flex-wrap:wrap;margin-top:8px}.button{font-size:16px;padding:4px 7px;border:1px solid #fff;margin:2px}.sel{background:#fff;color:#000}
</style>

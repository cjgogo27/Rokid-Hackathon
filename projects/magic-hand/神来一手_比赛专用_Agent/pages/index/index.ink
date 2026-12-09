<script type="application/json" def>
{"navigationBarTitleText":"神来一手 · 现场版"}
</script>
<script setup>
import wx from 'wx';
import {endpoint,token} from '../../lib/contest.js';
const names={rock:'石头',paper:'布',scissors:'剪刀'};
export default {
 data:{stage:'home',title:'神来一手 · 现场版',detail:'面向电脑摄像头出手。',actions:['灵巧手猜拳','动作跟随'],cursor:0,picture:'',caption:''},
 onLoad(){this.seq=0;this.frames=[];this.sid='';},
 onHide(){this.leave();this.home();},onUnload(){this.leave();},
 leave(){
  ++this.seq;clearTimeout(this.timer);
  if(this.req){this.req.abort();this.req=null;}
  const sid=this.sid;this.sid='';
  if(sid) fetch(endpoint+'/contest/stop',{method:'POST',headers:{Authorization:'Bearer '+token,'X-RPS-Session':sid},timeout:5000}).catch(()=>{});
 },
 home(){this.setData({stage:'home',title:'神来一手 · 现场版',detail:'面向电脑摄像头出手。',actions:['灵巧手猜拳','动作跟随'],cursor:0,picture:'',caption:''});},
 onKeyUp(e){const k=e.code||e.key;if(!['Enter','Backspace','ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(k))return;
   if(k==='Backspace'&&this.data.stage==='home')return;e.preventDefault();
   if(k==='Backspace'){this.leave();this.home();}
   else if(k==='Enter')this.choose(this.data.cursor);
   else this.setData({cursor:(this.data.cursor+1)%this.data.actions.length});},
 tap(e){this.choose(Number(e.currentTarget.dataset.index));},
 choose(i){
   if(this.data.stage==='home'){this.begin(i===1?'follow':'rps');return;}
   if(this.data.stage==='live'){this.leave();if(this.frames.length)this.replay();else this.end('本轮没有识别到可回放的手势。');return;}
   if(this.data.stage==='done'&&this.frames.length&&i===0){this.replay();return;}
   this.leave();this.home();
 },
 end(detail){this.setData({stage:'done',title:'本轮结束',detail,actions:this.frames.length?['再看回放','返回首页']:['返回首页'],cursor:0,picture:'',caption:''});},
 replay(){
   const seq=++this.seq;let i=0;
   this.setData({stage:'replay',title:'本轮手势回放',detail:'',actions:['结束回放'],cursor:0,picture:true});
   const show=async()=>{if(seq!==this.seq)return;if(i===this.frames.length){this.end('手势回放已完成。');return;}
     const f=this.frames[i++];this.setData({caption:f.text,detail:i+' / '+this.frames.length});
     let bitmap;
     try {
       const raw=atob(f.picture.slice(f.picture.indexOf(',')+1)),bytes=new Uint8Array(raw.length);
       for(let j=0;j<raw.length;j++)bytes[j]=raw.charCodeAt(j);
       bitmap=await createImageBitmap(new Blob([bytes.buffer],{type:'image/jpeg'}));
       if(seq!==this.seq)return;
       const ctx=wx.createCanvasContext('handReplay',this);
       if(!ctx)throw Error('画布未就绪');
       ctx.drawImage(bitmap,0,0,160,120);ctx.flush();
     }catch(e){if(seq===this.seq)this.end('回放画面暂未显示，请点再看回放。');return;}
     finally{if(bitmap)bitmap.close();}
     const delay=i<this.frames.length?Math.max(160,Math.min(1500,this.frames[i].time-f.time)):800;
     this.timer=setTimeout(show,delay);
   };this.timer=setTimeout(show,100);
 },
 begin(mode){
   this.leave();const seq=this.seq;
   this.frames=[];const sid='ct-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);this.sid=sid;
   this.setData({stage:'live',title:mode==='rps'?'灵巧手猜拳':'动作跟随',detail:'正在连接电脑摄像头……',actions:['结束并回放'],cursor:0,caption:'',picture:''});
   const poll=async()=>{if(seq!==this.seq)return;
     const req=new AbortController();this.req=req;const timer=setTimeout(()=>req.abort(),12000);
     try{
       const r=await fetch(endpoint+'/contest/'+mode,{method:'POST',headers:{Authorization:'Bearer '+token,'X-RPS-Session':sid},signal:req.signal,timeout:12000,redirect:'error'});
       if(seq!==this.seq)return;
       const d=await r.json();if(seq!==this.seq)return;if(!r.ok)throw Error(d.error||'控制电脑返回 '+r.status);
       let detail='请向电脑摄像头展示一只手。';
       if(mode==='rps'&&d.gesture)detail='对方：'+names[d.gesture]+(d.reply&&d.hardware?'　灵巧手：'+names[d.reply]:'　请保持片刻');
       if(d.status==='tracking')detail='灵巧手正在跟随';
       if(d.status==='multiple_hands')detail='请只展示一只手。';
       if(d.status==='hand_unavailable')detail='已识别手势，请检查灵巧手串口。';
       if(d.picture){this.frames.push({picture:d.picture,text:detail,time:Date.now()});if(this.frames.length>160)this.frames.shift();}
       this.setData({detail});this.timer=setTimeout(poll,180);
     }catch(e){if(seq===this.seq){this.leave();this.end(String(e.message||e));}}
     finally{clearTimeout(timer);if(this.req===req)this.req=null;}
   };poll();
 }
};
</script>
<page><view class="body"><text class="title">{{title}}</text><text class="detail">{{detail}}</text>
<canvas ink:if="{{picture}}" class="hand" id="handReplay" width="160" height="120"></canvas><text ink:if="{{caption}}" class="detail">{{caption}}</text>
<view class="menu"><view ink:for="{{actions}}" ink:key="*this" data-index="{{index}}" bindtap="tap" class="button {{cursor===index?'sel':''}}"><text>{{item}}</text></view></view>
</view></page>
<style>
.body{width:100%;box-sizing:border-box;padding:16px 20px;background:#000;color:#fff;display:flex;flex-direction:column}
.title{font-size:24px;font-weight:700}.detail{font-size:17px;margin-top:7px}.hand{width:148px;height:105px;align-self:center}
.menu{display:flex;flex-direction:row;margin-top:10px}.button{padding:5px 9px;border:1px solid #fff;margin-right:8px}.sel{background:#fff;color:#000}
</style>

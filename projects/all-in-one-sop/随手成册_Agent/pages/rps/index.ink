<script type="application/json" def>
{ "navigationBarTitleText": "灵巧手" }
</script>
<script setup>
import wx from 'wx';
import { openCamera } from '../../lib/camera.js';
import { endpoint, token } from '../../lib/connection.js';
const labels = {rock:'石头', paper:'布', scissors:'剪刀'};
export default {
  data:{ follow:false, active:false, cursor:0, title:'灵巧手猜拳', detail:'让对方把一只手放在视野中央。', status:'' },
  onLoad(options) {
    this.seq=0; this.camera=null; this.timer=null; this.session=null;
    if (options && options.mode==='follow') this.setData({follow:true,title:'动作跟随',detail:'将一只手放在视野中央，缓慢张开、握拳或单独弯指。'});
  },
  onHide() { this.stop(); },
  onUnload() { this.stop(); },
  onKeyUp(e) {
    const code=e.code || e.key;
    if (!['ArrowRight','ArrowDown','ArrowLeft','ArrowUp','Enter','Backspace'].includes(code)) return;
    e.preventDefault();
    if (code==='Backspace' || (code==='Enter' && this.data.cursor===1)) this.backHome();
    else if (code==='Enter') this.toggle();
    else this.setData({cursor:1-this.data.cursor});
  },
  backHome() {
    this.stop();
    wx.navigateBack({delta:1,fail:()=>this.setData({detail:'返回首页失败，请重试。'})});
  },
  toggle() { if (this.data.active) this.stop(); else this.start(); },
  stop(note) {
    this.seq++;
    if (this.timer!=null) clearTimeout(this.timer);
    if (this.request) this.request.abort();
    if (this.camera) this.camera.close();
    if (this.session) {
      const session=this.session; this.session=null;
      fetch(endpoint+'/v1/stop',{method:'POST',headers:{'Authorization':'Bearer '+token,'X-RPS-Session':session},
        body:'',timeout:5000}).catch(()=>{});
    }
    this.camera=null; this.request=null; this.timer=null;
    this.setData({active:false,cursor:0,title:this.data.follow?'动作跟随':'灵巧手猜拳',detail:note || '已停止。',status:''});
  },
  async start() {
    if (!endpoint || !token) { this.stop('请先在控制电脑配置眼镜连接，再导入并构建该项目。'); return; }
    const seq=++this.seq;
    const follow=this.data.follow;
    this.setData({active:true,title:follow?'准备跟随':'准备猜拳',detail:'正在打开眼镜摄像头……',status:''});
    try {
      const camera=await openCamera();
      if (seq!==this.seq) { camera.close(); return; }
      this.camera=camera;
      const session=Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
      this.session=session;
      const sample=async()=>{
        if (seq!==this.seq) return;
        let deadline;
        try {
          const {blob}=await camera.sample();
          const bytes=await blob.arrayBuffer();
          if (seq!==this.seq) return;
          const req=new AbortController(); this.request=req;
          deadline=setTimeout(()=>req.abort(),15500);
          const response=await fetch(endpoint+(follow?'/v1/follow':'/v1/frame'),{method:'POST',
            headers:{'Authorization':'Bearer '+token,'Content-Type':'image/jpeg','X-RPS-Session':session},
            body:bytes,timeout:15000,signal:req.signal});
          if (response.status===409 && seq===this.seq) {
            this.setData({title:'等待灵巧手',detail:'其他会话还在使用，稍后自动重试。',status:''});
            this.timer=setTimeout(sample,1000); return;
          }
          if (!response.ok) throw new Error('控制端返回 '+response.status+'，请检查控制电脑和当前版本的隧道地址。');
          const result=await response.json();
          if (seq!==this.seq) return;
          let title, detail;
          if (follow) {
            title=result.status==='tracking'?'正在跟随':'动作跟随';
            if (result.status==='tracking') {
              const f=result.flexion;
              detail='弯曲度  拇 '+f[0]+'%  食 '+f[1]+'%  中 '+f[2]+'%  无名 '+f[3]+'%';
            } else if (result.status==='multiple_hands') detail='看到了多只手，请只留一只在画面中央。';
            else if (result.status==='hand_unavailable') detail='已识别手指。请检查灵巧手电源和串口。';
            else detail='等待单手进入视野。';
          } else {
            const g=labels[result.gesture], reply=labels[result.reply];
            title=result.round?'已完成 '+result.round+' 轮':'等待出拳';
            detail=result.status==='hand_unavailable'?'已收到图片，对方出'+g+'。请检查灵巧手串口。':
              result.status==='played' || result.status==='held' ?
              '对方出'+g+' · '+(result.hardware?'已下发':'演练出')+reply :
              g?'看到了'+g+'，请保持片刻。':'等待单手出拳。';
          }
          this.setData({title,detail,status:result.hardware?'DexH13 已连接':
            result.backend==='device'?'图像已传到电脑':'无硬件演练'});
          this.timer=setTimeout(sample,follow?60:320);
        } catch (err) {
          if (seq===this.seq) this.stop(String(err.message||err));
        } finally { clearTimeout(deadline); if (seq===this.seq) this.request=null; }
      };
      sample();
    } catch (err) { if (seq===this.seq) this.stop(String(err.message||err)); }
  }
};
</script>
<page>
  <view class="screen"><text class="title">{{title}}</text><text class="detail">{{detail}}</text>
    <text class="status">{{status}}</text>
    <view class="menu">
      <view class="button {{cursor===0?'selected':''}}" bindtap="toggle"><text>{{active ? (follow?'停止跟随':'停止猜拳') : (follow?'开始跟随':'开始猜拳')}}</text></view>
      <view class="button {{cursor===1?'selected':''}}" bindtap="backHome"><text>返回首页</text></view>
    </view>
  </view>
</page>
<style>
.screen{width:100%;padding:24px;box-sizing:border-box;display:flex;flex-direction:column;background:#000;color:#fff}
.title{font-size:26px;font-weight:700}
.detail{font-size:19px;margin-top:14px}
.status{font-size:14px;color:#ccc;margin-top:8px}
.button{align-self:flex-start;margin-top:16px;padding:5px 12px;border:1px solid #fff;border-radius:5px}
.menu{display:flex;flex-direction:row}
.button{margin-right:8px}
.selected{background:#fff;color:#000}
</style>

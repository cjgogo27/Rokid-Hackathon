<script type="application/json" def>
{ "navigationBarTitleText": "眼镜猜拳" }
</script>
<script setup>
import { openCamera } from '../../lib/camera.js';
import { endpoint, token } from '../../lib/connection.js';
const labels = {rock:'石头', paper:'布', scissors:'剪刀'};
export default {
  data:{ active:false, title:'眼镜猜拳', detail:'让对方把一只手放在视野中央。', status:'' },
  onLoad() { this.seq=0; this.camera=null; this.timer=null; },
  onHide() { this.stop(); },
  onUnload() { this.stop(); },
  onKeyUp(e) {
    if (e.code==='Enter' || (e.code==='Backspace' && this.data.active)) {
      e.preventDefault(); this.toggle();
    }
  },
  toggle() { if (this.data.active) this.stop(); else this.start(); },
  stop(note) {
    this.seq++;
    if (this.timer!=null) clearTimeout(this.timer);
    if (this.request) this.request.abort();
    if (this.camera) this.camera.close();
    this.camera=null; this.request=null; this.timer=null;
    this.setData({active:false,title:'眼镜猜拳',detail:note || '已停止。可重新开始一轮。',status:''});
  },
  async start() {
    if (!endpoint || !token) { this.stop('请先在控制电脑配置眼镜连接，再导入并构建该项目。'); return; }
    const seq=++this.seq;
    this.setData({active:true,title:'准备猜拳',detail:'连接眼镜摄像头……',status:''});
    try {
      const camera=await openCamera();
      if (seq!==this.seq) { camera.close(); return; }
      this.camera=camera;
      const session=Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
      const sample=async()=>{
        if (seq!==this.seq) return;
        let deadline;
        try {
          const {blob}=await camera.sample();
          const bytes=await blob.arrayBuffer();
          if (seq!==this.seq) return;
          const req=new AbortController(); this.request=req;
          deadline=setTimeout(()=>req.abort(),15500);
          const response=await fetch(endpoint+'/v1/frame',{method:'POST',
            headers:{'Authorization':'Bearer '+token,'Content-Type':'image/jpeg','X-RPS-Session':session},
            body:bytes,timeout:15000,signal:req.signal});
          if (!response.ok) throw new Error('控制端返回 '+response.status+'，请检查地址、令牌和控制端日志。');
          const result=await response.json();
          if (seq!==this.seq) return;
          const g=labels[result.gesture], reply=labels[result.reply];
          const detail=result.status==='hand_unavailable'?'已收到图片，对方出'+g+'。请检查灵巧手串口。':
            result.status==='played' || result.status==='held' ?
            '对方出'+g+' · '+(result.hardware?'已下发':'演练出')+reply :
            g?'看到了'+g+'，请保持片刻。':'等待单手出拳。';
          this.setData({title:result.round?'已完成 '+result.round+' 轮':'等待出拳',detail,
            status:result.hardware?'DexH13 已连接':result.backend==='device'?'图像已传到电脑':'无硬件演练'});
          this.timer=setTimeout(sample,320);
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
    <view class="button" bindtap="toggle"><text>{{active?'停止猜拳':'开始猜拳'}}</text></view>
  </view>
</page>
<style>
.screen{width:100%;padding:24px;box-sizing:border-box;display:flex;flex-direction:column;background:#000;color:#fff}
.title{font-size:26px;font-weight:700}
.detail{font-size:19px;margin-top:14px}
.status{font-size:14px;color:#ccc;margin-top:8px}
.button{align-self:flex-start;margin-top:16px;padding:5px 12px;border:1px solid #fff;border-radius:5px}
</style>

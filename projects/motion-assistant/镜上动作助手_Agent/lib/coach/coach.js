import { extract, calibrate, createSession, DEFAULT_TH } from './rules.js';
import { createPinch, stepPinch } from './pinch.js';
import { createZone, stepZone } from './zone.js';
import { createTrace, beginRecord, pushRecord, endRecord, beginCompare, stepCompare } from './trace.js';
import { specialPose, playGesture } from './gestures.js';

export const modes = [
  { id:'claw', name:'猫爪手型', cue:'空手练习 · 弯曲食指和中指' },
  { id:'play', name:'手势玩法', cue:'比 V 拍照 · 举掌示警 · 竖起拇指点赞' },
  { id:'steady', name:'稳掌练习', cue:'张开手掌，指尖向上，头部平稳' },
  { id:'pinch', name:'捏合计数', cue:'拇指、食指相捏，然后分开' },
  { id:'zone', name:'禁区练习', cue:'避开相机画面右上方的练习框' },
  { id:'trace', name:'轨迹对照', cue:'伸出食指，慢慢画一条路线' },
  { id:'cal', name:'手型校准', cue:'保持标准猫爪手型，采集八帧' },
  { id:'album', name:'上次快照', cue:'轻点查看本智能体上次留下的快照' },
];

export function makeCoach(id, extLimit) {
  const session=createSession({th:{extDanger:extLimit || DEFAULT_TH.extDanger}});
  return {id,session,samples:[],gesture:{pose:'',since:0,frames:0,latched:''},pinch:createPinch(),zone:createZone(),trace:createTrace(),
    phase:'record',count:0,lastWrist:null,settled:null,pending:null,since:0,confirmed:0};
}

function feedback(heading, detail, status='练习中') { return {heading,detail,status}; }

export function lostHand(s) {
  s.pending=null; s.settled=null; s.lastWrist=null; s.samples=[];
  s.pinch=createPinch(); s.zone=createZone();
  if(s.id==='trace' && s.phase==='record') s.trace.rec=null;
  if(s.id==='trace' && s.phase==='compare') s.trace.cmp=null;
  return feedback('请把整只手抬入视野',s.id==='trace'?'保持头部平稳，再从起点开始':'掌心朝向镜头，五指完整入镜','寻找手部');
}

function pose(s,key,heading,detail,now) {
  if(s.pending!==key) {s.pending=key;s.since=now;}
  if(now-s.since>=120) {
    if(key==='ok' && s.settled && s.settled!=='ok') s.confirmed++;
    s.settled=key;
  }
  if(s.settled!==key) return feedback('保持一下',detail,'正在确认');
  return feedback(heading,detail,key==='ok'?'动作达标':'调整手型');
}

export function coachFrame(s,points,ratio,now) {
  if(s.id==='play'){
    const pose=points?specialPose(points.map(p=>({x:p.x*ratio,y:p.y}))):'';
    const feedback=playGesture(s.gesture,pose,now);
    return points?feedback:lostHand(s);
  }
  if(!points) return lostHand(s);
  const lm=points.map(p=>({x:p.x*ratio,y:p.y}));
  const f=extract(lm);
  if(s.id==='cal'){
    s.samples.push(f);
    if(s.samples.length<8) return feedback('保持标准猫爪手型',s.samples.length+' / 8 帧','正在校准');
    const threshold=calibrate(s.session,s.samples);
    return {...feedback('手型校准完成','下次猫爪练习使用新阈值','校准完成'),threshold};
  }
  if(s.id==='claw'){
    const idx=f.extIndex>=f.extMiddle;
    if(Math.max(f.extIndex,f.extMiddle)>s.session.th.extDanger) return pose(s,idx?'index':'middle',idx?'食指再收回来':'中指再收回来','指尖向掌心弯曲',now);
    if(f.spread>DEFAULT_TH.spreadWarn) return pose(s,'spread','食指和中指再并拢','保持指尖弯曲',now);
    return pose(s,'ok','猫爪手型达标','保持弯曲 · 已纠正 '+s.confirmed+' 次',now);
  }
  if(s.id==='steady'){
    const last=s.lastWrist, wrist=lm[0];
    s.lastWrist={x:wrist.x,y:wrist.y,at:now};
    if(f.extIndex<DEFAULT_TH.extClosed) return pose(s,'open','把手掌再张开','让五指在画面里分开',now);
    if(Math.abs(f.tilt)>DEFAULT_TH.tiltWarn) return pose(s,'tilt','让指尖朝上','掌轴偏斜 '+Math.round(Math.abs(f.tilt))+'°',now);
    if(last && now>last.at && Math.hypot(wrist.x-last.x,wrist.y-last.y)/f.S*1000/(now-last.at)>1.2)
      return pose(s,'move','放慢移动，稳住手掌','保持头和手相对稳定',now);
    return pose(s,'ok','手掌姿势达标','继续保持，头部平稳',now);
  }
  if(s.id==='pinch'){
    const event=stepPinch(s.pinch,lm,now);
    if(event.fired) s.count++;
    return event.state==='closed'?feedback('已确认 '+s.count+' 次','分开两指，再捏一次','捏合成功'):
      feedback('捏合拇指和食指','食指半伸 · 已确认 '+s.count+' 次');
  }
  if(s.id==='zone'){
    const z=stepZone(s.zone,[{landmarks:points}],now);
    if(z.fired) s.count++;
    return z.inside?feedback('手已进入右上禁区','向左或向下移 · 进入 '+s.count+' 次','移出禁区'):
      feedback('避开右上方框','进入 '+s.count+' 次 · 方框按摄像头画面定位');
  }
  if(s.phase==='record'){
    if(!s.trace.rec) beginRecord(s.trace,lm,now);
    pushRecord(s.trace,lm);
    return feedback('用食指画路线','已采 '+s.trace.rec.pts.length+' 个点 · 轻点录完','示教录制');
  }
  if(s.phase==='ready') return feedback('回到起点','就位后轻点，重走刚才的路线','模板已存');
  if(s.phase==='done') return feedback('轨迹对照完成','轻点可再练一次','已完成');
  if(!s.trace.cmp) beginCompare(s.trace,lm,now);
  const r=stepCompare(s.trace,lm,now);
  if(r.done) s.phase='done';
  return feedback(r.done?'轨迹对照完成':r.warn?'向示教路线靠拢':'沿示教路线移动',
    '进度 '+Math.round(r.progress*100)+'% · 偏离 '+r.dev.toFixed(1)+' 掌长',r.warn?'轨迹偏移':'轨迹对照');
}

export function traceTap(s) {
  if(s.phase==='record'){
    const r=endRecord(s.trace);
    if(!r.ok) return feedback('再画一条长路线',r.reason+' · 至少八个采样点','重新示教');
    s.phase='ready';
    return feedback('回到起点','就位后轻点，开始对照','模板已存');
  }
  if(s.phase==='ready' || s.phase==='done'){
    s.phase='compare'; s.trace.cmp=null;
    return feedback('从起点重走路线','保持头部平稳','轨迹对照');
  }
  return null;
}

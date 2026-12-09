const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);

// All coordinates are in the same units. Finger shape works on either hand.
export function specialPose(p) {
  const wrist=p[0], palm=distance(wrist,p[9]);
  if(palm<0.0001) return '';
  const fingers=[8,12,16,20].map(tip=>{
    const length=distance(p[tip-3],p[tip-2])+distance(p[tip-2],p[tip-1])+distance(p[tip-1],p[tip]);
    const straight=distance(p[tip-3],p[tip])/Math.max(length,0.0001);
    const reach=distance(wrist,p[tip])/Math.max(distance(wrist,p[tip-2]),0.0001);
    if(straight>0.88 && reach>1.12) return 1;
    if(straight<0.78 || reach<0.93) return -1;
    return 0;
  });
  const [index,middle,ring,little]=fingers;
  if(fingers.every(v=>v===1)) return 'stop';
  if(index===1 && middle===1 && ring===-1 && little===-1 && distance(p[8],p[12])>0.33*palm) return 'shutter';
  if(fingers.every(v=>v===-1) && distance(p[4],p[5])>0.55*palm && p[4].y<Math.min(p[3].y,p[5].y)-0.18*palm) return 'like';
  return '';
}

export function playGesture(s,pose,now) {
  const hint='比 V 拍照 · 举掌示警 · 点赞';
  if(s.pose!==pose) {s.pose=pose;s.since=now;s.frames=0;}
  s.frames++;
  // Require a stable release, including when the hand briefly disappears.
  if(s.latched && pose!==s.latched && s.frames>=2 && now-s.since>=220) s.latched='';
  if(!pose) return {heading:'做个手势',detail:hint,status:'手势玩法'};
  if(s.frames<2 || now-s.since<(pose==='shutter'?480:180)) {
    return {heading:pose==='shutter'?'保持 V 手势':'保持手势',detail:hint,status:'识别中'};
  }
  const first=pose!==s.latched;
  s.latched=pose;
  if(pose==='stop') return {heading:'注意！请停一下',detail:'已识别举掌停止信号',status:'手势警示'};
  if(pose==='like') return {heading:'收到一个赞',detail:'松开手可再做一次',status:'点赞'};
  return {heading:'V 手势已确认',detail:'松开手可再拍一张',status:'手势拍照',shutter:first};
}

import { layout } from './layout.js';

// Positions in the camera frame are measured in pixels until the last projection.
function angleFrom(wrist, middle) {
  return Math.atan2(middle.x - wrist.x, wrist.y - middle.y);
}

function rectFromPalm(box, wrist, middle) {
  const angle = angleFrom(wrist, middle);
  return {
    x: box.x + Math.sin(angle) * box.h * 0.5,
    y: box.y - Math.cos(angle) * box.h * 0.5,
    side: 2.6 * Math.max(box.w, box.h), angle,
  };
}

function unproject(x, y, region) {
  const dx = (x - 0.5) * region.side, dy = (y - 0.5) * region.side;
  const c = Math.cos(region.angle), s = Math.sin(region.angle);
  return { x: region.x + c * dx - s * dy, y: region.y + s * dx + c * dy };
}

function nextRegion(points) {
  const angle = angleFrom(points[0], points[9]);
  const c = Math.cos(angle), s = Math.sin(angle);
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  for (const point of points) {
    const x = c * point.x + s * point.y, y = -s * point.x + c * point.y;
    left = Math.min(left, x); right = Math.max(right, x);
    top = Math.min(top, y); bottom = Math.max(bottom, y);
  }
  const x = (left + right) / 2, y = (top + bottom) / 2 - 0.06 * (bottom - top);
  return { x: c*x - s*y, y: s*x + c*y, side: 1.48*Math.max(right-left, bottom-top), angle };
}

function measureOverlap(a,b) {
  const w = Math.max(0, Math.min(a.x+a.w/2,b.x+b.w/2)-Math.max(a.x-a.w/2,b.x-b.w/2));
  const h = Math.max(0, Math.min(a.y+a.h/2,b.y+b.h/2)-Math.max(a.y-a.h/2,b.y-b.h/2));
  return w*h/(a.w*a.h+b.w*b.h-w*h);
}

// Compare against the last *inferred* crop, never against a chain of cached
// frames. A close match can confirm a held pose while the camera keeps moving on.
function fingerprint(bytes,w,h,roi) {
  const side=Math.max(16,roi.side*1.10),left=roi.x-side/2,top=roi.y-side/2;
  const sample=new Uint8Array(32*32*3);
  let dst=0;
  for(let j=0;j<32;j++){
    const y=Math.min(h-1,Math.max(0,Math.floor(top+(j+0.5)*side/32)));
    for(let i=0;i<32;i++){
      const x=Math.min(w-1,Math.max(0,Math.floor(left+(i+0.5)*side/32)));
      const k=4*(y*w+x);
      sample[dst++]=bytes[k];sample[dst++]=bytes[k+1];sample[dst++]=bytes[k+2];
    }
  }
  return sample;
}

function nearlyIdentical(a,b) {
  let total=0,changed=0;
  for(let i=0;i<a.length;i++){
    const d=Math.abs(a[i]-b[i]);total+=d;
    if(d>10 && ++changed>12) return false;
  }
  return total<=a.length*1.8;
}

export class Tracker {
  constructor(engine) {
    this.engine = engine;
    this.region = null;
    this.searchCrop = false;
    this.firstFrame=true;
    this.batch = 2;
  }
  async runGraph(name, shouldRun, progress) {
    const steps=layout[name].steps;
    let lastYield=Date.now(), lastReport=lastYield;
    for (let i=0; i<steps;) {
      if (!shouldRun()) throw new Error('cancelled');
      const end=Math.min(steps,i+this.batch),start=Date.now();
      this.engine[name](i,end);
      const now=Date.now(),elapsed=now-start;
      if(elapsed>12) this.batch=Math.max(1, Math.floor(this.batch/2));
      else if(elapsed<4) this.batch=Math.min(16,this.batch+1);
      i=end;
      if(now-lastReport>=650 && progress) {progress(name,i/steps); lastReport=now;}
      if (now-lastYield>=14 && i<steps) {
        await new Promise(resolve => setTimeout(resolve, 1));
        lastYield = Date.now();
      }
    }
  }
  palms(roi) {
    const buf = this.engine.memory.buffer;
    const boxes = new Float32Array(buf, layout.palm.outputs[0], 2016*18);
    const logits = new Float32Array(buf, layout.palm.outputs[1], 2016);
    const side=roi.side, scale=side/192, candidates=[];
    let idx=0;
    for (const grid of [24,12]) {
      const repeat=grid===24 ? 2 : 6;
      for (let row=0;row<grid;row++) for(let col=0;col<grid;col++) {
        const ox=(col+0.5)/grid*side+roi.x-side/2, oy=(row+0.5)/grid*side+roi.y-side/2;
        for(let a=0;a<repeat;a++,idx++) {
          if(!(logits[idx]>=0)) continue;
          const j=idx*18;
          const point=(i)=>({x:ox+boxes[j+i]*scale,y:oy+boxes[j+i+1]*scale});
          const center=point(0);
          candidates.push({x:center.x,y:center.y,w:boxes[j+2]*scale,h:boxes[j+3]*scale,
            score:logits[idx], wrist:point(4), middle:point(8)});
        }
      }
    }
    candidates.sort((a,b)=>b.score-a.score);
    const selected=[];
    for(const box of candidates) {
      if(box.w>0 && box.h>0 && selected.every(prev=>measureOverlap(box,prev)<0.3)) selected.push(box);
      if(selected.length>=2) break;
    }
    return selected.map(box=>rectFromPalm(box,box.wrist,box.middle));
  }
  async landmark(w,h,roi,shouldRun,progress,minConfidence=0.55) {
    this.engine.sample(layout.frame,w,h,layout.hand.input,224,roi.x,roi.y,roi.side,roi.angle);
    await this.runGraph('hand',shouldRun,progress);
    const buf=this.engine.memory.buffer;
    const confidence=new Float32Array(buf,layout.hand.outputs[1],1)[0];
    if(!(confidence>=minConfidence)) return null;
    const coords=new Float32Array(buf,layout.hand.outputs[0],63);
    const points=[];
    for(let i=0;i<21;i++) points.push(unproject(coords[3*i]/224,coords[3*i+1]/224,roi));
    const palm=Math.hypot(points[0].x-points[9].x,points[0].y-points[9].y);
    if(!(palm>=Math.min(w,h)*0.035)) return null;
    this.region=nextRegion(points);
    return {confidence, landmarks:points.map(p=>({x:p.x/w,y:p.y/h}))};
  }
  async detect(data,w,h,shouldRun,progress) {
    if(w>320 || h>320 || w<2 || h<2 || data.length!==w*h*4) throw new Error('frame size');
    if(!shouldRun()) throw new Error('cancelled');
    if(w!==this.width || h!==this.height){this.region=null;this.cache=null;this.firstFrame=true;this.width=w;this.height=h;}
    if(this.region && this.cache && Date.now()-this.cache.at<800 &&
        nearlyIdentical(this.cache.pixels,fingerprint(data,w,h,this.region))) return this.cache.hand;
    new Uint8Array(this.engine.memory.buffer,layout.frame,data.length).set(data);
    const hand=await this.infer(w,h,shouldRun,progress);
    this.cache=hand?{hand,at:Date.now(),pixels:fingerprint(data,w,h,this.region)}:null;
    return hand;
  }
  async infer(w,h,shouldRun,progress) {
    if(this.firstFrame){
      this.firstFrame=false;
      // A user following the viewfinder prompt can bypass the full palm search.
      // Require high confidence for this unseeded crop; use the detector on misses.
      const center={x:w/2,y:h/2,side:Math.min(w,h),angle:0};
      const hand=await this.landmark(w,h,center,shouldRun,progress,0.90);
      if(hand) return hand;
    }
    if(this.region) {
      const hand=await this.landmark(w,h,this.region,shouldRun,progress);
      if(hand) return hand;
      this.region=null;
      // Report loss now. Search the next camera frame instead of running a
      // full palm pass on a frame that was already old when tracking failed.
      return null;
    }
    const roi={x:w/2,y:h/2,side:this.searchCrop?Math.min(w,h)*0.88:Math.max(w,h)};
    this.engine.sample(layout.frame,w,h,layout.palm.input,192,roi.x,roi.y,roi.side,0);
    await this.runGraph('palm',shouldRun,progress);
    for(const candidate of this.palms(roi)) {
      const hand=await this.landmark(w,h,candidate,shouldRun,progress);
      if(hand) {this.searchCrop=false; return hand;}
    }
    this.searchCrop=!this.searchCrop;
    return null;
  }
}

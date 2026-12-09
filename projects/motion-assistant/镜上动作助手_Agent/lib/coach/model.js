import { layout } from './layout.js';

export async function prepareModel(bytes) {
  const {instance}=await WebAssembly.instantiate(bytes);
  const engine=instance.exports;
  let lastYield=Date.now();
  for(let end=layout.weightCount;end>0;){
    const first=Math.max(0,end-32768);
    engine.expandWeights(first,end);
    end=first;
    if(Date.now()-lastYield>=14){
      await new Promise(r=>setTimeout(r,1));
      lastYield=Date.now();
    }
  }
  return engine;
}

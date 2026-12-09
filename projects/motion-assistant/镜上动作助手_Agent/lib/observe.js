import { askModel, dataUrl } from './model.js';
import { createRecord, saveObservation } from './records.js';

const PROMPT = '你负责第一视角操作的在线记录。对比按时间编号的照片，自主判断有无有意的实物操作、关键动作和结束。看到静物、头部转动、路过的人或模糊画面，不能据此认定有操作。尚未开始时判 idle。看到手与物体明确交互、动作有进展时判 active。只有明确可见操作结果且已趋于稳定才判 complete。已在记录且只是遮挡或短暂停手，判 uncertain。单批中也可能出现完整的短操作。只输出 JSON，格式 {"state":"idle|active|complete|uncertain","title":"简短任务名","steps":[{"photo":3,"action":"动作名","detail":"画面支持的操作","check":"可在原图上复核的要点"}]}。每个新步骤选一张最具说明力的新帧作为 photo，按编号递增；连续相同状态及已经记录的步骤无需再选帧。上下文帧只能用于比较。看不清就返回空步骤数组，不推测时长、距离、力度或后续动作。';
const BATCH = 3;
const INTERVAL = 650;
const MAX_PENDING = 12;
const MEMORY_BYTES = 8 * 1024 * 1024;
const clean = (s, max) => typeof s === 'string' ? s.trim().slice(0, max) : '';

export function parseDecision(raw, frames) {
  let value;
  try { value = JSON.parse(String(raw).trim().replace(/^\x60\x60\x60(?:json)?\s*/i,'').replace(/\s*\x60\x60\x60$/,'')); }
  catch (_) { throw new Error('模型画面判定格式错误。'); }
  if (!value || !['idle','active','complete','uncertain'].includes(value.state) || !Array.isArray(value.steps)) {
    throw new Error('模型未给出有效的观察状态。');
  }
  const ids = new Set(frames.map(f => f.seq));
  let previous = -1;
  const steps = value.steps.map(s => {
    if (!s || !ids.has(s.photo) || s.photo <= previous || !clean(s.action,32)) {
      throw new Error('模型选择的关键帧与本次画面不符。');
    }
    previous = s.photo;
    return { seq:s.photo, action:clean(s.action,32), detail:clean(s.detail,100), check:clean(s.check,80) };
  });
  if (steps.length && ['idle','uncertain'].includes(value.state)) throw new Error('模型的动作与观察状态不一致。');
  return { state:value.state, title:clean(value.title,32), steps };
}

async function decide(frames, context, record) {
  const recent = record ? record.steps.slice(-3).map(s => s.action).join('、') : '';
  const content = [{ type:'text', text: '本批新帧 ' + frames[0].seq + ' 至 ' + frames[frames.length-1].seq +
    '。' + (record ? '正在记录，已有步骤：' + recent : '等待发现新的操作。') }];
  for (const f of context ? [context, ...frames] : frames) {
    content.push({ type:'text', text:(f === context ? '上下文帧 ' : '新帧 ') + f.seq + '，' + f.ms + '毫秒' },
      { type:'image_url', image_url:{ url:await dataUrl(f.blob) } });
  }
  return parseDecision(await askModel(PROMPT, content), frames);
}

export function observe(camera, ui) {
  const start = Date.now();
  let seq = 0, pending = [], bytes = 0, context, record, timer, sampling, processing;
  let halted = false, closed = false, confirmations = 0;
  function closeCamera() {
    if (closed) return;
    closed = true;
    if (timer != null) clearTimeout(timer);
    camera.close();
  }
  function finish(message) {
    if (halted) return;
    halted = true;
    closeCamera();
    pending = []; context = null;
    ui.done(record, message);
  }
  async function process() {
    while (!halted && (pending.length >= BATCH || (closed && pending.length))) {
      const frames = pending.splice(0, BATCH);
      for (const f of frames) bytes -= f.blob.size;
      let decision;
      for (let attempt = 0; attempt < 2; attempt++) {
        try { decision = await decide(frames, context, record); break; }
        catch (err) {
          if (halted) return;
          if (attempt) throw err;
          ui.status('正在重试模型判定，已选关键帧保留。');
        }
      }
      if (halted) return;
      if (decision.steps.length) {
        if (!record) record = await createRecord(start + frames.find(f => f.seq === decision.steps[0].seq).ms);
        if (halted) return;
        await saveObservation(record, frames, decision);
        if (halted) return;
      }
      context = frames[frames.length - 1];
      confirmations = record && decision.state === 'complete' ? confirmations + 1 : 0;
      if (confirmations >= 2) { finish('模型已确认操作结束。'); return; }
      ui.decision(record, confirmations, decision.state);
    }
  }
  function drain() {
    if (!processing && !halted && (pending.length >= BATCH || (closed && pending.length))) {
      processing = process().catch(err => finish('观察中断：' + (err.message || err))).finally(() => { processing = null; });
    }
    return processing;
  }
  async function sample() {
    if (closed || halted) return;
    try {
      if (pending.length < MAX_PENDING && bytes < MEMORY_BYTES) {
        const shot = await camera.sample();
        if (closed || halted) return;
        const frame = { seq:++seq, time:shot.time, ms:Math.max(0,shot.time-start), blob:shot.blob };
        pending.push(frame); bytes += shot.blob.size;
        drain();
        await ui.preview(frame.blob);
      } else ui.status('模型处理中，采样暂缓。');
    } catch (err) { if (!closed) finish('采集已停：' + (err.message || err)); }
    if (!closed) timer = setTimeout(beginSample, INTERVAL);
  }
  function beginSample() { sampling = sample(); }
  beginSample();
  return {
    cancel() { halted = true; closeCamera(); pending = []; context = null; },
    async stop() {
      if (closed || halted) return;
      closeCamera();
      await sampling;
      while (!halted && (processing || pending.length)) await (processing || drain());
      finish(record ? '观察已停止，已选步骤已保存。' : '观察已停止，模型尚未选出操作关键帧。');
    }
  };
}

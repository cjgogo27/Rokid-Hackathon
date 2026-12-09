import { checkModel, dataUrl, askModel } from './model.js';
import { readFrame, save } from './records.js';

const PER_BATCH = 4;
const SYSTEM = '你是第一视角操作记录员。图片编号按拍摄时间排列，编号前的上下文帧用于比较。只描述图片明确支持的已发生动作。静物、看不清、仅有标记、无法从相邻图判断的移动均不要猜。杯子仅仅出现在图里不说明它被抓起。不要推测距离、材质、力度或不可见的结果。使用简洁中文。输出一个 JSON 对象 {"title":"本次操作的简短名称","steps":[{"action":"简短动作名","detail":"一句描述实际做法","check":"一个可目视复核的要点","first":1,"last":2,"photo":2}]}。first、last、photo 是本批可用的新帧编号，含两端，photo 选动作最清楚的一帧，各步骤按时间顺序互不重叠。没有证据时返回 {"title":"","steps":[]}。';

const clean = (value, max) => typeof value === 'string' ? value.trim().slice(0, max) : '';

export function parseResult(text, frames) {
  let obj;
  try { obj = JSON.parse(String(text).trim().replace(/^\x60\x60\x60(?:json)?\s*/i, '').replace(/\s*\x60\x60\x60$/, '')); }
  catch (_) { throw new Error('模型未返回结构化步骤，可使用原图重试。'); }
  if (!obj || !Array.isArray(obj.steps)) throw new Error('模型返回缺少步骤列表。');
  const ids = new Set(frames.map(f => f.id));
  let previous = -1;
  const steps = obj.steps.map(s => {
    if (!s || ![s.first, s.last, s.photo].every(id => ids.has(id)) ||
        s.first <= previous || s.photo < s.first || s.photo > s.last || !clean(s.action, 32)) {
      throw new Error('模型给出的步骤与帧编号不一致，可使用原图重试。');
    }
    previous = s.last;
    return { action: clean(s.action, 32), detail: clean(s.detail, 100), check: clean(s.check, 80),
      first: s.first, last: s.last, photo: s.photo };
  });
  return { title: clean(obj.title, 32), steps };
}

export async function generate(record, progress, active) {
  if (!record.frames.length) throw new Error('当前记录没有画面。');
  await checkModel();
  while (record.cursor < record.frames.length && active()) {
    const start = record.cursor;
    const batch = record.frames.slice(start, start + PER_BATCH);
    const input = record.frames.slice(Math.max(0, start - 1), start + batch.length);
    progress(start + 1, start + batch.length);
    const content = [{ type: 'text', text: '只为 ' + batch[0].id + ' 至 ' + batch[batch.length-1].id + ' 号新帧记录操作。' }];
    for (const f of input) {
      content.push({ type: 'text', text: '帧 ' + f.id + '，拍摄时间 ' + (f.ms / 1000).toFixed(1) + ' 秒' });
      content.push({ type: 'image_url', image_url: { url: await dataUrl(await readFrame(record, f.id)) } });
    }
    if (!active()) return;
    const text = await askModel(SYSTEM, content);
      if (!active()) return;
      const result = parseResult(text, batch);
      const steps = record.steps.map(s => ({ ...s }));
      for (const step of result.steps) {
        const prev = steps[steps.length - 1];
        if (prev && prev.action === step.action && prev.last + 1 === step.first) {
          prev.last = step.last;
        } else steps.push(step);
      }
      const next = { ...record, steps, cursor: start + batch.length,
        title: record.steps.length || !result.steps.length ? record.title : (result.title || result.steps[0].action) };
      next.state = next.cursor === record.frames.length ? (steps.length ? 'ready' : 'unresolved') : 'draft';
      await save(next);
      Object.assign(record, next);
  }
}

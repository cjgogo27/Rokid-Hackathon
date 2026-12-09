// 多模态判定：把 1-3 帧关键帧交给内置 LanguageModel，拿结构化步骤信息。
//
// 官方约束（已核对 language-model 文档）：
//   - 图片要转成 Data URL 放进 content 数组的 image_url
//   - 上传前必须缩小压缩，否则请求很慢
//   - 一个 session 同时只能一个活跃请求 → 这里用队列串行化
//   - 没有 streaming cancel → 队列里的请求不能取消，只能等
//
// 这里不用 tools/function calling，理由：现场不确定默认模型是否支持 tools，
// 直接要求输出 JSON 并做容错解析更稳。

const SYSTEM_PROMPT = `你是智能眼镜上的操作过程记录引擎。用户正在做一项实操任务（装配、维修、实验、烹饪等），你看到的是从第一视角拍摄的关键帧。

你的任务：判断这些画面处于操作的哪个步骤，并给出结构化信息。

【输出格式】
只输出一个 JSON 对象，不要输出任何其他文字、不要用 Markdown 代码块。字段：
{
  "step_title": "这一步在做什么，12字以内，动宾结构",
  "detail": "具体操作描述，40字以内，可执行",
  "tools": ["用到的工具或物料，1-4个"],
  "check": "怎么判断这步做对了，25字以内",
  "error": "看到的明显错误或遗漏，没有则填空字符串",
  "next_hint": "下一步应该做什么，20字以内",
  "confidence": 0.0
}

【规则】
1. 画面里没有可识别的操作动作时，step_title 填空字符串，其余字段也留空，confidence 给 0。
2. 不要编造画面里看不到的工具。看不到就少写或不写。
3. confidence 反映你的把握程度，画面模糊或动作不明确时给低值（<0.5）。
4. 描述用中文，简洁，不要客套。
5. 如果这几帧明显是同一个动作的连续过程，合并成一个步骤。`;

export function getErrorMessage(error) {
  if (!error) return 'unknown error';
  if (typeof error === 'string') return error;
  if (error.message) return error.message;
  if (error.errMsg) return error.errMsg;
  return String(error);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// Blob → Data URL。官方示例的写法，分块避免调用栈溢出。
export async function blobToDataUrl(blob, type) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const chunkSize = 0x8000;
  let binary = '';
  for (let offset = 0; offset < bytes.length; offset += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + chunkSize));
  }
  return `data:${type || blob.type || 'image/jpeg'};base64,${btoa(binary)}`;
}

// 从模型输出里抠出 JSON。模型可能裹代码块、可能前后有废话。
export function parseJudgement(text) {
  if (!text || typeof text !== 'string') return null;
  let s = text.trim();
  s = s.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '');
  const start = s.indexOf('{');
  const end = s.lastIndexOf('}');
  if (start < 0 || end <= start) return null;
  try {
    const obj = JSON.parse(s.slice(start, end + 1));
    if (!obj || typeof obj !== 'object') return null;
    return {
      step_title: str(obj.step_title, 60),
      detail: str(obj.detail, 120),
      tools: arr(obj.tools, 6),
      check: str(obj.check, 80),
      error: str(obj.error, 80),
      next_hint: str(obj.next_hint, 60),
      confidence: num(obj.confidence),
    };
  } catch (_) {
    return null;
  }
}

function str(v, limit) {
  if (v === null || v === undefined) return '';
  const s = String(v).trim();
  return s.slice(0, limit);
}

function arr(v, limit) {
  if (Array.isArray(v)) {
    return v.map((x) => String(x).trim()).filter(Boolean).slice(0, limit);
  }
  if (typeof v === 'string' && v.trim()) {
    return v.split(/[,，、;；]/).map((x) => x.trim()).filter(Boolean).slice(0, limit);
  }
  return [];
}

function num(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return 0;
  return Math.max(0, Math.min(1, n));
}

export function createJudge() {
  let session = null;
  let queue = Promise.resolve();

  async function start() {
    if (session) return session;
    const availability = await LanguageModel.availability();
    if (availability !== 'available') {
      throw new Error('LanguageModel 不可用');
    }
    session = await LanguageModel.create({
      initialPrompts: [{ role: 'system', content: SYSTEM_PROMPT }],
    });
    return session;
  }

  // frames: [{ blob, width, height }]，最多 3 帧
  async function judgeFrames(frames, context) {
    await start();
    const content = [];
    const hint = context && context.taskHint
      ? `任务：${context.taskHint}\n`
      : '';
    const prev = context && context.prevTitle
      ? `上一步是「${context.prevTitle}」。\n`
      : '';
    content.push({
      type: 'text',
      text: `${hint}${prev}下面是按时间顺序拍摄的 ${frames.length} 帧画面，请判断当前步骤。`,
    });
    for (const f of frames) {
      const url = await blobToDataUrl(f.blob, 'image/jpeg');
      content.push({ type: 'image_url', image_url: { url } });
    }

    const stream = session.promptStreaming([{ role: 'user', content }]);
    const chunks = [];
    while (true) {
      const { done, value } = await stream.read();
      if (done) break;
      if (typeof value === 'string' && value.length > 0) chunks.push(value);
      else await sleep(16);
    }
    return parseJudgement(chunks.join(''));
  }

  // 串行化：每个请求等上一个完成
  function judge(frames, context) {
    const run = async () => {
      if (!session) await start();
      return judgeFrames(frames, context);
    };
    const result = queue.then(run, run);
    queue = result.catch(() => {});
    return result;
  }

  function destroy() {
    if (session) {
      try { session.destroy(); } catch (_) {}
      session = null;
    }
    queue = Promise.resolve();
  }

  return { start, judge, destroy };
}

/**
 * trace.js — 技能轨迹：录一条标准轨迹，再对照着走
 *
 * 一句话：存的不是视频，是"运动"。老师傅走一遍，学徒戴上眼镜跟着走，偏了就提示。
 *
 * 难点与对策：
 *   1. 远近/手大手小 → 轨迹按「掌长」归一化，单位是"掌宽"。
 *   2. 起点不同 → 整条轨迹相对第一个点平移，只比形状不比起始位置。
 *   3. 快慢不同 → 按弧长均匀重采样成固定点数，与速度无关。
 *   4. 对照时不能只看最近点（会来回跳）→ 进度只允许单调前进，在窗口内找最近。
 *
 * 输出单位统一为「掌长」：dev = 0.5 表示偏了半个手掌宽。这个数字可以直接说给评委听。
 */

import { IDX } from './rules.js';
import { palmScale } from './pinch.js';

export const TRACE_N = 64;

export const TRACE_TH = {
  devWarn: 0.55,     // 偏离超过 0.55 掌长 → 提醒
  devHoldMs: 150,    // 持续 150ms 才算，防抖
  minPoints: 8,      // 少于 8 个采样点视为误触
  minLength: 0.8,    // 轨迹总长至少 0.8 掌长，否则是原地抖
  minStep: 0.004,    // 采样最小间隔（归一化坐标），去重
  maxPoints: 4000,
};

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

/** 按弧长均匀重采样到 n 个点 */
export function resample(pts, n = TRACE_N) {
  if (!pts || pts.length === 0) return [];
  if (pts.length === 1) return Array.from({ length: n }, () => ({ ...pts[0] }));

  const cum = [0];
  for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + dist(pts[i], pts[i - 1]));
  const L = cum[cum.length - 1];
  if (L < 1e-9) return Array.from({ length: n }, () => ({ ...pts[0] }));

  const out = [];
  let j = 0;
  for (let k = 0; k < n; k++) {
    const target = (L * k) / (n - 1);
    while (j < cum.length - 2 && cum[j + 1] < target) j++;
    const seg = cum[j + 1] - cum[j] || 1e-9;
    const f = (target - cum[j]) / seg;
    out.push({
      x: pts[j].x + (pts[j + 1].x - pts[j].x) * f,
      y: pts[j].y + (pts[j + 1].y - pts[j].y) * f,
    });
  }
  return out;
}

/** 相对首点平移 + 按掌长缩放 + 重采样 */
export function normalizePath(pts, S, n = TRACE_N) {
  if (!pts || !pts.length) return [];
  const o = pts[0];
  const s = Math.max(S, 1e-6);
  const q = pts.map((p) => ({ x: (p.x - o.x) / s, y: (p.y - o.y) / s }));
  return resample(q, n);
}

/** 轨迹总长（掌长单位） */
export function pathLength(path) {
  let L = 0;
  for (let i = 1; i < path.length; i++) L += dist(path[i], path[i - 1]);
  return L;
}

export function createTrace() {
  return {
    th: { ...TRACE_TH },
    template: null,     // 归一化后的标准轨迹
    templateLen: 0,
    rec: null,          // 录入中
    cmp: null,          // 对照中
    dev: 0,             // 当前偏离（掌长）
    progress: 0,        // 0..1
    sinceBad: 0,
    warnAt: 0,
    done: false,
  };
}

/* ---------------- 录制 ---------------- */

export function beginRecord(tr, lm, tMs = 0) {
  tr.rec = { pts: [], S: palmScale(lm), t0: tMs };
  tr.done = false;
  return tr.rec;
}

export function pushRecord(tr, lm) {
  const r = tr.rec;
  if (!r) return;
  const tip = lm[IDX.INDEX_TIP];
  const last = r.pts[r.pts.length - 1];
  if (last && dist(last, tip) < tr.th.minStep && r.pts.length > 1) return;
  r.pts.push({ x: tip.x, y: tip.y });
  if (r.pts.length > tr.th.maxPoints) r.pts.shift();
}

/**
 * 结束录制。成功返回归一化模板，失败返回 null（点数不够 / 长度不够）。
 */
export function endRecord(tr, n = TRACE_N) {
  const r = tr.rec;
  tr.rec = null;
  if (!r || r.pts.length < tr.th.minPoints) return { ok: false, reason: '太短了，画长一点' };

  const path = normalizePath(r.pts, r.S, n);
  const len = pathLength(path);
  if (len < tr.th.minLength) return { ok: false, reason: '几乎是原地没动' };

  tr.template = path;
  tr.templateLen = len;
  return { ok: true, path, length: len, points: r.pts.length };
}

/* ---------------- 对照 ---------------- */

export function beginCompare(tr, lm, tMs = 0) {
  if (!tr.template) return null;
  tr.cmp = {
    o: { x: lm[IDX.INDEX_TIP].x, y: lm[IDX.INDEX_TIP].y },
    S: palmScale(lm),
    idx: 0,
    t0: tMs,
  };
  tr.dev = 0;
  tr.progress = 0;
  tr.sinceBad = 0;
  tr.warnAt = 0;
  tr.done = false;
  return tr.cmp;
}

/** 窗口内的最近点匹配：进度只许前进，不许回退（避免来回跳） */
export function stepCompare(tr, lm, tMs) {
  const c = tr.cmp;
  if (!c || !tr.template) return null;

  const tip = lm[IDX.INDEX_TIP];
  const q = { x: (tip.x - c.o.x) / Math.max(c.S, 1e-6), y: (tip.y - c.o.y) / Math.max(c.S, 1e-6) };

  const N = tr.template.length;
  const lookAhead = 10;
  let best = Infinity;
  let bi = c.idx;
  for (let i = c.idx; i < Math.min(N, c.idx + lookAhead); i++) {
    const d = dist(q, tr.template[i]);
    if (d < best) { best = d; bi = i; }
  }

  // 走偏太远时不推进进度，只报偏离（否则会被"抄近路"骗过去）
  if (best <= 2.5) c.idx = bi;
  tr.dev = best;
  tr.progress = c.idx / (N - 1);
  tr.done = c.idx >= N - 1 && best <= tr.th.devWarn;

  let warn = false;
  if (best > tr.th.devWarn) {
    tr.sinceBad = tr.sinceBad || tMs;
    if (tMs - tr.sinceBad >= tr.th.devHoldMs) { warn = true; tr.warnAt = tMs; }
  } else {
    tr.sinceBad = 0;
  }

  return { dev: best, progress: tr.progress, warn, done: tr.done, idx: c.idx };
}

/** 给绘制用：把模板点从"掌长单位"映回当前画面坐标 */
export function templateToScreen(tr, toScreen) {
  const c = tr.cmp;
  if (!c || !tr.template) return [];
  return tr.template.map((p) => toScreen(c.o.x + p.x * c.S, c.o.y + p.y * c.S));
}

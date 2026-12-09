/**
 * rules.js — 动作断言引擎（纯函数，无依赖，可在 Node 与浏览器中共用）
 *
 * 设计原则：
 *   1. 只用几何量，不用模型判断 → 确定性、可解释、零延迟、断网可用。
 *   2. 规则集（ruleset）可插拔 → 同一引擎，换一套规则就是另一个产品。
 *   3. 三级状态：danger / warn / ok / unknown / idle，其中 unknown 必须显式存在。
 *      系统判不了的时候必须承认判不了，不假装成功。
 *
 * 坐标约定：
 *   landmarks 必须已做「长宽比校正」，即 x 已乘以 (W/H)，y 保持归一化。
 *   这样 x/y 处于同一尺度，距离才有意义。见 public/js/operator.js 里的 aspectFix()。
 */

// MediaPipe Hands 21 点索引
export const IDX = {
  WRIST: 0,
  THUMB_TIP: 4,
  INDEX_MCP: 5, INDEX_PIP: 6, INDEX_DIP: 7, INDEX_TIP: 8,
  MIDDLE_MCP: 9, MIDDLE_PIP: 10, MIDDLE_DIP: 11, MIDDLE_TIP: 12,
  RING_MCP: 13, RING_PIP: 14, RING_TIP: 16,
  PINKY_MCP: 17, PINKY_PIP: 18, PINKY_TIP: 20,
};

const d2 = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** 单帧特征提取。所有长度除以掌长 S，做到与远近无关。 */
export function extract(m) {
  const P = (i) => m[i];
  const S = Math.max(d2(P(IDX.WRIST), P(IDX.MIDDLE_MCP)), 1e-6);

  const ext = (tip) => d2(P(IDX.WRIST), P(tip)) / S; // 伸直程度：握拳 ~1.2，伸指 ~2.1
  const extIndex = ext(IDX.INDEX_TIP);
  const extMiddle = ext(IDX.MIDDLE_TIP);
  const extRing = ext(IDX.RING_TIP);

  // 指尖相对指节的"下压量"：负值表示指尖比指节更靠上（伸出来了）
  const dropIndex = (P(IDX.INDEX_TIP).y - P(IDX.INDEX_PIP).y) / S;
  const dropMiddle = (P(IDX.MIDDLE_TIP).y - P(IDX.MIDDLE_PIP).y) / S;

  // 手指张开度：食指指尖与中指指尖的距离
  const spread = d2(P(IDX.INDEX_TIP), P(IDX.MIDDLE_TIP)) / S;

  // 手掌主轴倾角（腕 → 中指根），0° 表示指向画面正上方
  const ax = P(IDX.MIDDLE_MCP).x - P(IDX.WRIST).x;
  const ay = P(IDX.MIDDLE_MCP).y - P(IDX.WRIST).y;
  const tilt = (Math.atan2(ax, -ay) * 180) / Math.PI;

  return {
    S: +S.toFixed(5),
    extIndex: +extIndex.toFixed(3),
    extMiddle: +extMiddle.toFixed(3),
    extRing: +extRing.toFixed(3),
    dropIndex: +dropIndex.toFixed(3),
    dropMiddle: +dropMiddle.toFixed(3),
    spread: +spread.toFixed(3),
    tilt: +tilt.toFixed(1),
    tip: { x: P(IDX.INDEX_TIP).x, y: P(IDX.INDEX_TIP).y },
  };
}

/** 抖动：对最近若干帧的指位置做标准化标准差。返回 0..1 的强度。 */
export function tremorOf(history, S) {
  if (history.length < 4) return 0;
  const n = history.length;
  let mx = 0, my = 0;
  for (const p of history) { mx += p.x; my += p.y; }
  mx /= n; my /= n;
  let v = 0;
  for (const p of history) v += (p.x - mx) ** 2 + (p.y - my) ** 2;
  const sd = Math.sqrt(v / n) / Math.max(S, 1e-6);
  return clamp(sd * 22, 0, 1); // 经验缩放，使 0.35 左右对应"肉眼可见的抖"
}

/* ------------------------------------------------------------------ *
 * 规则集
 * 每条规则：{ id, level, test(ctx) -> null | { text, metric } }
 * ctx: { mine, other, tremor, th, bothHands }
 * ------------------------------------------------------------------ */

const pct = (v) => `${Math.round(v * 100) / 100}`;

export const RULESETS = {
  chop: {
    name: '刀工',
    hint: '扶菜的手别把指尖伸出去',
    rules: [
      {
        id: 'claw',
        level: 'danger',
        test: ({ mine, th }) => {
          const worst = mine.extIndex >= mine.extMiddle ? 'index' : 'middle';
          const v = Math.max(mine.extIndex, mine.extMiddle);
          if (v <= th.extDanger) return null;
          return {
            text: worst === 'index' ? '食指伸直了 · 收回成猫爪' : '中指伸直了 · 收回成猫爪',
            metric: v,
          };
        },
      },
      {
        id: 'proximity',
        level: 'danger',
        test: ({ mine, other, th, bothHands }) => {
          if (!bothHands) return null;
          const gap = Math.hypot(mine.tip.x - other.tip.x, mine.tip.y - other.tip.y);
          if (gap >= th.gapDanger) return null;
          return { text: '刀离手太近 · 退半指', metric: gap };
        },
      },
      {
        id: 'spread',
        level: 'warn',
        test: ({ mine, th }) => {
          if (mine.spread <= th.spreadWarn) return null;
          return { text: '手指张开了 · 并拢再切', metric: mine.spread };
        },
      },
      {
        id: 'tremor',
        level: 'warn',
        test: ({ tremor, th }) => {
          if (tremor <= th.tremorWarn) return null;
          return { text: '手在抖 · 切慢一点', metric: tremor };
        },
      },
    ],
  },

  steady: {
    name: '稳定保持',
    hint: '康复 / 握持：保持住，别抖',
    rules: [
      {
        id: 'tremor',
        level: 'warn',
        test: ({ tremor, th }) => {
          if (tremor <= th.tremorWarn) return null;
          return { text: '在抖 · 停一下再继续', metric: tremor };
        },
      },
      {
        id: 'closed',
        level: 'warn',
        test: ({ mine, th }) => {
          if (mine.extIndex > th.extClosed) return null;
          return { text: '手再张开一点', metric: mine.extIndex };
        },
      },
      {
        id: 'tilt',
        level: 'warn',
        test: ({ mine, th }) => {
          if (Math.abs(mine.tilt) <= th.tiltWarn) return null;
          return { text: `手腕偏了 ${Math.round(Math.abs(mine.tilt))}°`, metric: Math.abs(mine.tilt) };
        },
      },
    ],
  },
};

export const DEFAULT_TH = {
  extDanger: 1.78,   // 伸直阈值（校准会覆盖）
  extClosed: 1.45,
  spreadWarn: 0.56,
  gapDanger: 0.19,
  tremorWarn: 0.42,
  tiltWarn: 38,
};

const TEXT = {
  idle: '在盯着 · 没说话',
  unknown: '没看到手 · 抬起来',
  ok: '可以 · 继续',
};

/** 新建会话（保存历史、迟滞、冷却、统计） */
export function createSession(opts = {}) {
  return {
    ruleset: opts.ruleset || 'chop',
    knifeHand: opts.knifeHand || 'Right', // 持刀手，另一只被视为"扶菜手"
    th: { ...DEFAULT_TH, ...(opts.th || {}) },
    // 内部状态
    tipHistory: [],
    ruleState: {},      // id -> { hitSince, clearSince, lastFire, firedCount }
    current: null,      // 当前决策
    lastChangeAt: 0,
    stats: { frames: 0, withHand: 0, danger: 0, warn: 0, startedAt: Date.now() },
  };
}

/** 校准：根据一段"标准姿势"的采样，只放宽伸直阈值，不放宽到失效 */
export function calibrate(session, samples) {
  if (!samples.length) return session.th.extDanger;
  const vs = samples.map((s) => Math.max(s.extIndex, s.extMiddle)).sort((a, b) => a - b);
  const p90 = vs[Math.floor(vs.length * 0.9)] ?? vs[vs.length - 1];
  // 只抬高（用户手型天生更"直"时才有意义），且不超过 2.4，避免校准后永不报警
  session.th.extDanger = clamp(Math.max(session.th.extDanger, p90 + 0.18), 1.55, 2.4);
  return session.th.extDanger;
}

/**
 * 推进一帧。
 * @param {object} session
 * @param {Array} hands  [{ landmarks, handedness:'Left'|'Right' }]，0~2 只
 * @param {number} tMs  时间戳
 */
export function pushFrame(session, hands, tMs) {
  const st = session.stats;
  st.frames++;

  if (!hands || hands.length === 0) {
    // 丢手：立刻静默，不猜。但要留 400ms 缓冲，避免抖动闪烁。
    session.tipHistory.length = 0;
    const prev = session.current;
    const near = prev && tMs - prev.at < 400;
    const decision = {
      level: near ? prev.level : 'unknown',
      code: near ? prev.code : 'unknown',
      text: near ? prev.text : TEXT.unknown,
      at: tMs,
      metrics: null,
      stats: snapshot(st, tMs),
    };
    session.current = decision;
    return decision;
  }

  st.withHand++;

  // 选"扶菜手"：非持刀手。若只看见一只，就用这一只。
  let mine = hands.find((h) => h.handedness !== session.knifeHand) || hands[0];
  const other = hands.find((h) => h !== mine) || null;

  const m = extract(mine.landmarks);
  session.tipHistory.push(m.tip);
  if (session.tipHistory.length > 12) session.tipHistory.shift();
  const tremor = tremorOf(session.tipHistory, m.S);

  const ruleset = RULESETS[session.ruleset] || RULESETS.chop;
  const ctx = {
    mine: m,
    other: other ? extract(other.landmarks) : null,
    tremor,
    th: session.th,
    bothHands: hands.length >= 2,
  };

  // 只取最高级别的命中
  let best = null;
  for (const r of ruleset.rules) {
    const res = r.test(ctx);
    if (!res) continue;
    const score = r.level === 'danger' ? 2 : 1;
    if (!best || score > best.score) best = { ...res, id: r.id, level: r.level, score };
  }

  // 迟滞：命中需持续 120ms 才算数；解除需 300ms 静默
  const now = tMs;
  for (const r of ruleset.rules) {
    const rs = (session.ruleState[r.id] ||= { hitSince: 0, clearSince: 0, lastFire: 0, firedCount: 0 });
    const hit = best && best.id === r.id;
    if (hit) { rs.clearSince = 0; if (!rs.hitSince) rs.hitSince = now; }
    else { rs.hitSince = 0; if (!rs.clearSince) rs.clearSince = now; }
  }

  let level = 'idle';
  let code = 'idle';
  let text = TEXT.idle;

  if (best) {
    const rs = session.ruleState[best.id];
    const held = now - (rs.hitSince || now);
    const armed = held >= 120;
    if (armed) {
      level = best.level;
      code = best.id;
      // 冷却 2.4s 内不重复播报，但状态保持，文字变成"还伸着"
      const cooling = rs.lastFire > 0 && now - rs.lastFire < 2400;
      if (cooling) {
        text = best.level === 'danger' ? '还伸着 · 收回来' : '还是这样';
      } else {
        text = best.text;
        rs.lastFire = now;
        rs.firedCount++;
        if (best.level === 'danger') st.danger++;
        else st.warn++;
      }
    } else {
      // 刚触发，先不喊，避免误触
      level = 'idle';
    }
  }

  const decision = {
    level,
    code,
    text,
    at: now,
    metrics: m,
    tremor: +tremor.toFixed(2),
    stats: snapshot(st, now),
  };
  session.current = decision;
  return decision;
}

function snapshot(st, tMs) {
  return {
    danger: st.danger,
    warn: st.warn,
    frames: st.frames,
    withHand: st.withHand,
    seconds: Math.max(1, Math.round((tMs - st.startedAt) / 1000)),
  };
}

export const LEVELS = ['danger', 'warn', 'ok', 'idle', 'unknown'];
export { TEXT };

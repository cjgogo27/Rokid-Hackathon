/**
 * zone.js — 危险区入侵检测
 *
 * 一句话：在画面里画一个框，手一进去就报警。
 *
 * 为什么这条最稳：判据是"点是否落在多边形内"，纯拓扑，没有阈值可调错，
 * 也不受光照、遮挡、手型影响。工业场景（冲压、切割、热源）一句话就讲明白。
 *
 * 坐标约定：多边形与手部关键点都使用「归一化画面坐标」（x,y ∈ 0..1），
 * 与屏幕上看到的画面一致 —— 画在哪儿就判在哪儿，不给用户制造心智负担。
 */

const EPS = 1e-9;

/** 用中心点 + 宽高造一个矩形多边形（顺序：左上、右上、右下、左下） */
export function rectZone(cx, cy, w, h) {
  const x0 = cx - w / 2;
  const y0 = cy - h / 2;
  return [
    { x: x0, y: y0 },
    { x: x0 + w, y: y0 },
    { x: x0 + w, y: y0 + h },
    { x: x0, y: y0 + h },
  ];
}

/** 默认禁区：画面右上方一块，正常操作时手不会在那里 */
export const DEFAULT_ZONE = rectZone(0.80, 0.31, 0.26, 0.42);

/** 射线法：点是否在多边形内 */
export function pointInPolygon(pt, poly) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i].x;
    const yi = poly[i].y;
    const xj = poly[j].x;
    const yj = poly[j].y;
    const straddle = yi > pt.y !== yj > pt.y;
    if (!straddle) continue;
    const xHit = ((xj - xi) * (pt.y - yi)) / (yj - yi || EPS) + xi;
    if (pt.x < xHit) inside = !inside;
  }
  return inside;
}

/** 参与判定的点：手腕 + 五个指尖。手指在框外但手腕已进去，同样算入侵。 */
export const ZONE_POINTS = [0, 4, 8, 12, 16, 20];
export const ZONE_POINT_NAMES = { 0: '手腕', 4: '拇指', 8: '食指', 12: '中指', 16: '无名指', 20: '小指' };

export const ZONE_TH = {
  holdMs: 120,   // 进来持续 120ms 才报警，防止手一晃就响
  clearMs: 250,  // 离开持续 250ms 才解除，防止边界抖动时闪烁
};

export function createZone(poly = DEFAULT_ZONE, opts = {}) {
  return {
    poly: poly.map((p) => ({ x: p.x, y: p.y })),
    th: { ...ZONE_TH, ...opts },
    inside: false,
    sinceIn: 0,
    sinceOut: 0,
    hits: 0,        // 累计报警次数
    insideMs: 0,    // 累计停留时长
    lastFire: 0,
  };
}

/**
 * 推进一帧。
 * @param {object} z    createZone 的返回值
 * @param {Array}  hands [{ landmarks: 归一化21点, handedness }]
 * @param {number} tMs
 * @returns {{inside:boolean, fired:boolean, hand:string|null, which:string|null, point:object|null}}
 *   inside = 当前是否处于"已确认入侵"状态；fired = 这一帧刚刚从外部进入
 */
export function stepZone(z, hands, tMs) {
  let hit = null;
  for (const h of hands || []) {
    const lm = h.landmarks;
    if (!lm || lm.length < 21) continue;
    for (const i of ZONE_POINTS) {
      if (pointInPolygon(lm[i], z.poly)) {
        hit = { hand: h.handedness || '', which: ZONE_POINT_NAMES[i] || String(i), point: lm[i] };
        break;
      }
    }
    if (hit) break;
  }

  let fired = false;
  if (hit) {
    z.sinceOut = 0;
    if (!z.sinceIn) z.sinceIn = tMs;
    if (!z.inside && tMs - z.sinceIn >= z.th.holdMs) {
      z.inside = true;
      z.hits++;
      z.lastFire = tMs;
      fired = true;
    }
  } else {
    z.sinceIn = 0;
    if (z.inside) {
      if (!z.sinceOut) z.sinceOut = tMs;
      if (tMs - z.sinceOut >= z.th.clearMs) {
        z.inside = false;
        z.sinceOut = 0;
      }
    }
  }

  return { inside: z.inside, fired, hand: hit ? hit.hand : null, which: hit ? hit.which : null, point: hit ? hit.point : null };
}

/** 判断一个点是否在禁区里：给绘制和"鼠标点选画框"用 */
export function zoneContains(z, p) {
  return pointInPolygon(p, z.poly);
}

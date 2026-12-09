/**
 * pinch.js — 捏取检测（拇指尖 ↔ 食指尖）
 *
 * 为什么值得单独做一个模块：
 *   这是唯一一个「不用碰任何东西就能下达指令」的交互。
 *   评委看了一百个"识别"，看到"捏一下就是确认"，记忆点完全不同。
 *
 * 关键工程细节：握拳时拇指尖和食指尖天然靠得很近，直接看距离会狂误触。
 * 所以先要求食指至少半伸（extIndex >= minIndexExt），否则直接判"不可捏"。
 * 这一条是整个模块能不能用的分水岭。
 */

import { IDX } from './rules.js';

const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

/** 掌长：腕 → 中指根。所有距离都除以它，做到与远近无关。 */
export function palmScale(lm) {
  return Math.max(dist(lm[IDX.WRIST], lm[IDX.MIDDLE_MCP]), 1e-6);
}

export const PINCH_TH = {
  enter: 0.34,      // 小于它 = 捏住（两指尖距离 / 掌长）
  exit: 0.62,       // 大于它 = 松开（迟滞，防止边界抖动）
  holdMs: 50,       // 捏住要保持 50ms 才算一次，防单帧误触
  cooldownMs: 450,  // 两次确认之间至少 450ms
  minIndexExt: 1.45,// 食指必须至少半伸，否则视为握拳，不可捏
  blocked: 9.99,    // 握拳时返回的"无意义比值"
};

/**
 * 捏取比值。返回 Number：越小越接近。
 * 握拳时返回 PINCH_TH.blocked（9.99），保证绝不会触发。
 */
export function pinchRatio(lm) {
  const S = palmScale(lm);
  const extIndex = dist(lm[IDX.WRIST], lm[IDX.INDEX_TIP]) / S;
  if (extIndex < PINCH_TH.minIndexExt) return PINCH_TH.blocked;
  return dist(lm[IDX.THUMB_TIP], lm[IDX.INDEX_TIP]) / S;
}

export function createPinch(opts = {}) {
  return {
    th: { ...PINCH_TH, ...opts },
    state: 'open',
    ratio: PINCH_TH.blocked,
    sinceOpen: 0,
    sinceClose: 0,
    lastFire: -1e9,
    lastRelease: -1e9,
    count: 0,
  };
}

/**
 * 推进一帧。
 * @returns {{state:string, ratio:number, fired:boolean, released:boolean, count:number}}
 *   fired = 这一帧刚刚完成一次"捏"（用它触发动作，一次动作只触发一次）
 */
export function stepPinch(p, lm, tMs) {
  const r = pinchRatio(lm);
  p.ratio = r;
  const th = p.th;
  let fired = false;
  let released = false;

  if (p.state === 'open') {
    p.sinceOpen = r < th.enter ? (p.sinceOpen || tMs) : 0;
    if (p.sinceOpen && tMs - p.sinceOpen >= th.holdMs && tMs - p.lastFire >= th.cooldownMs) {
      p.state = 'closed';
      p.lastFire = tMs;
      p.count++;
      p.sinceOpen = 0;
      p.sinceClose = 0;
      fired = true;
    }
  } else {
    p.sinceClose = r > th.exit ? (p.sinceClose || tMs) : 0;
    if (p.sinceClose && tMs - p.sinceClose >= th.holdMs) {
      p.state = 'open';
      p.lastRelease = tMs;
      p.sinceClose = 0;
      p.sinceOpen = 0;
      released = true;
    }
  }

  return { state: p.state, ratio: r, fired, released, count: p.count };
}

"""SOP 生成：把关键帧序列 + 端侧判定归并成结构化操作手册，并导出。

这是 E 方案的交付核心。质量关键点：
  1. 步骤归并   端侧每次判定给一个候选步骤，需要去重/合并/排序
  2. 关键帧挑选 每个步骤只留最能说明问题的 1-2 帧
  3. 工具清单   跨步骤汇总去重
  4. 检查点     每步的验收标准，缺失时明确标注为"未自动识别"
  5. 导出       Markdown（可二次编辑）+ 自包含 HTML（一键给评委看）

不做的事：不编造。端侧没识别出来的字段老实写"未识别"，比瞎填更可信。
"""
from __future__ import annotations

import base64
import html
import re
from pathlib import Path
from typing import Any

from .session import Keyframe, Session, Step


# 端侧 LLM 返回的字段名（见 glasses/lib/llm.js SCHEMA）
F_STEP = "step_title"
F_DETAIL = "detail"
F_TOOLS = "tools"
F_CHECK = "check"
F_CONF = "confidence"
F_ERROR = "error"
F_NEXT = "next_hint"


def _clean(text: Any, limit: int = 120) -> str:
    if text is None:
        return ""
    s = str(text).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:limit]


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return [t.strip() for t in re.split(r"[,，、;；]", v) if t.strip()]
    if isinstance(v, (list, tuple)):
        return [str(t).strip() for t in v if str(t).strip()]
    return []


def _norm_title(t: str) -> str:
    """归一化标题用于去重：去标点、去空白、小写。"""
    return re.sub(r"[\s\W_]+", "", t.lower())


def _similar(a: str, b: str) -> float:
    """标题相似度。

    用字符级 Jaccard 会被"子串包含"骗过去：
    「取下泵盖螺栓」和「取下泵盖」相似度 0.667，但它们是两个步骤。
    所以这里要求**长度接近**才允许高相似度——
    短标题包含在长标题里不算同一步（那通常是两个动作）。
    """
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    sa, sb = set(na), set(nb)
    jaccard = len(sa & sb) / len(sa | sb)
    # 长度比惩罚：一长一短时大幅压低得分
    len_ratio = min(len(na), len(nb)) / max(len(na), len(nb))
    return jaccard * len_ratio


# ----------------------------------------------------------------------
def merge_steps(keyframes: list[Keyframe], sim_threshold: float = 0.72) -> list[Step]:
    """把关键帧上的候选步骤归并成有序步骤列表。

    规则：
      - 标题相似度 > sim_threshold 视为同一步，合并（保留置信度高的字段）
      - 同一帧不重复产生步骤
      - 顺序按首次出现时间
    """
    steps: list[Step] = []

    for kf in keyframes:
        j = kf.judgement or {}
        title = _clean(j.get(F_STEP), 60)
        if not title:
            continue
        conf = float(j.get(F_CONF) or 0.0)
        detail = _clean(j.get(F_DETAIL))
        tools = _as_list(j.get(F_TOOLS))
        check = _clean(j.get(F_CHECK))
        warn = _clean(j.get(F_ERROR))

        hit = None
        for st in steps:
            if _similar(st.title, title) >= sim_threshold:
                hit = st
                break

        if hit is None:
            steps.append(
                Step(
                    index=len(steps) + 1,
                    title=title,
                    detail=detail,
                    tools=tools,
                    check=check,
                    duration_s=0.0,
                    keyframes=[kf.seq],
                    confidence=conf,
                    warnings=[warn] if warn else [],
                )
            )
            continue

        # 合并：保留更高置信度的文本，工具取并集
        hit.keyframes.append(kf.seq)
        if conf > hit.confidence:
            hit.title = title
            hit.detail = detail or hit.detail
            hit.check = check or hit.check
            hit.confidence = conf
        else:
            hit.detail = hit.detail or detail
            hit.check = hit.check or check
        for t in tools:
            if t not in hit.tools:
                hit.tools.append(t)
        if warn and warn not in hit.warnings:
            hit.warnings.append(warn)

    # 计算每步耗时（用关键帧时间戳）
    kf_time = {k.seq: k.t for k in keyframes}
    for i, st in enumerate(steps):
        ts = [kf_time[s] for s in st.keyframes if s in kf_time]
        if ts:
            st.duration_s = round(max(ts) - min(ts), 1)
        st.index = i + 1
    return steps


# ----------------------------------------------------------------------
def _unjudged_frames(keyframes: list[Keyframe]) -> list[Keyframe]:
    """没有产出步骤的关键帧。

    现场最常见的情况：模型没返回 step_title、请求超时、背压丢帧。
    这些帧直接丢掉会让人以为"就这么多步"，所以导出时单列出来让人补。
    """
    return [k for k in keyframes if not _clean((k.judgement or {}).get(F_STEP), 60)]


def collect_tools(steps: list[Step]) -> list[str]:
    seen: list[str] = []
    for st in steps:
        for t in st.tools:
            if t not in seen:
                seen.append(t)
    return seen


def _image_data_uri(session: Session, rel: str) -> str:
    """关键帧 → data URI，嵌进 HTML。

    原来 to_html() 直接把 k.image（形如 keyframes/kf_000.jpg）写进 src，
    但 app.py 没有挂 /keyframes 静态路由，导出的文件一旦离开会话目录就是裂图。
    内嵌之后，"单独发一个 html 给评委"才真的能看。
    """
    p = Path(session.dir) / rel
    try:
        raw = p.read_bytes()
    except OSError:
        return ""
    mime = {".png": "image/png", ".webp": "image/webp"}.get(p.suffix.lower(), "image/jpeg")
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def pick_keyframes(step: Step, keyframes: list[Keyframe], max_n: int = 2) -> list[Keyframe]:
    """给每个步骤挑代表帧：优先置信度高的，其次时间靠后的（结果更接近完成态）。

    兜底：如果这一步没关联到任何关键帧（合并时丢了），就取时间上
    紧邻该步位置的那一帧，保证每步都有图。
    """
    by_seq = {k.seq: k for k in keyframes}
    cands = [by_seq[s] for s in step.keyframes if s in by_seq]
    if not cands and keyframes:
        # 用步骤序号在时间轴上定位
        ordered = sorted(keyframes, key=lambda k: k.t)
        pos = int((step.index - 1) / max(1, len(ordered)) * len(ordered))
        cands = [ordered[min(pos, len(ordered) - 1)]]
    if not cands:
        return []
    cands.sort(key=lambda k: (float((k.judgement or {}).get(F_CONF) or 0.0), k.t), reverse=True)
    picked = cands[:max_n]
    picked.sort(key=lambda k: k.seq)
    return picked


# ----------------------------------------------------------------------
def to_markdown(session: Session, title: str | None = None) -> str:
    steps = session.steps
    tools = collect_tools(steps)
    head = title or session.task_hint or "未命名操作"
    total = sum(s.duration_s for s in steps)

    L: list[str] = []
    L.append(f"# {head}")
    L.append("")
    L.append(f"> 由 GlassSOP 自动生成 · 会话 `{session.id}` · "
             f"{len(steps)} 步 / {len(session.keyframes)} 个关键帧 / "
             f"操作时长 {total:.0f}s")
    L.append("")

    if tools:
        L.append("## 工具与物料")
        L.append("")
        for t in tools:
            L.append(f"- {t}")
        L.append("")

    L.append("## 操作步骤")
    L.append("")
    for st in steps:
        L.append(f"### 步骤 {st.index}：{st.title}")
        L.append("")
        if st.detail:
            L.append(st.detail)
            L.append("")
        if st.tools:
            L.append(f"**工具**：{'、'.join(st.tools)}")
            L.append("")
        if st.check:
            L.append(f"**检查点**：{st.check}")
        else:
            L.append("**检查点**：_未自动识别，建议人工补充_")
        L.append("")
        if st.warnings:
            for w in st.warnings:
                L.append(f"> ⚠️ {w}")
            L.append("")
        picks = pick_keyframes(st, session.keyframes)
        for k in picks:
            L.append(f"![步骤{st.index} 关键帧]({k.image})")
        if picks:
            L.append("")
        meta = [f"置信度 {st.confidence:.2f}", f"耗时 {st.duration_s:.0f}s"]
        L.append(f"<sub>{' · '.join(meta)}</sub>")
        L.append("")

    L.append("## 验收清单")
    L.append("")
    for st in steps:
        box = "x" if st.check else " "
        label = st.check if st.check else "（待补充）"
        L.append(f"- [{box}] 步骤 {st.index}：{label}")
    L.append("")

    low = [s for s in steps if s.confidence < 0.5]
    if low:
        L.append("## 待人工复核")
        L.append("")
        L.append("以下步骤识别置信度较低，建议对照关键帧核对：")
        L.append("")
        for s in low:
            L.append(f"- 步骤 {s.index}：{s.title}（置信度 {s.confidence:.2f}）")
        L.append("")

    missing = _unjudged_frames(session.keyframes)
    if missing:
        L.append("## 未识别的关键帧")
        L.append("")
        L.append(f"以下 {len(missing)} 帧没有产生步骤（端侧没返回 step_title、请求超时或被背压丢弃），"
                 f"建议对照画面人工补录：")
        L.append("")
        for k in missing:
            L.append(f"- `#{k.seq}` · {k.t:.1f}s · 触发 `{k.trigger}`")
            L.append("")
            L.append(f"  ![{k.seq}]({k.image})")
            L.append("")

    return "\n".join(L)


# ----------------------------------------------------------------------
_HTML_TMPL = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root{{--bg:#0f1115;--card:#181b22;--line:#262b36;--fg:#e8eaed;--dim:#9aa3b2;
--acc:#3ddc97;--warn:#ffb454;--err:#ff6b6b}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:900px;margin:0 auto;padding:32px 24px 80px}}
h1{{font-size:26px;margin:0 0 8px}}
h2{{font-size:18px;margin:36px 0 14px;padding-bottom:8px;border-bottom:1px solid var(--line)}}
h3{{font-size:16px;margin:0 0 10px}}
.meta{{color:var(--dim);font-size:13px;margin-bottom:8px}}
.chips{{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}}
.chip{{background:#1f2530;border:1px solid var(--line);border-radius:999px;
padding:3px 12px;font-size:13px;color:var(--fg)}}
.step{{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:18px 20px;margin-bottom:14px}}
.step-head{{display:flex;align-items:baseline;gap:10px}}
.num{{flex:0 0 auto;width:26px;height:26px;border-radius:50%;background:var(--acc);
color:#08120c;font-weight:700;font-size:13px;display:flex;align-items:center;
justify-content:center}}
.row{{display:flex;gap:10px;margin-top:8px;font-size:14px}}
.k{{flex:0 0 64px;color:var(--dim)}}
.shots{{display:flex;gap:10px;margin-top:12px;flex-wrap:wrap}}
.shots img{{height:150px;border-radius:8px;border:1px solid var(--line)}}
.warn{{color:var(--warn);font-size:13px;margin-top:8px}}
.conf{{color:var(--dim);font-size:12px;margin-top:10px}}
.conf.low{{color:var(--err)}}
ul.ck{{list-style:none;padding:0;margin:0}}
ul.ck li{{padding:8px 0;border-bottom:1px solid var(--line);font-size:14px}}
ul.ck li:last-child{{border:none}}
.box{{display:inline-block;width:14px;height:14px;border:1px solid var(--dim);
border-radius:3px;margin-right:8px;vertical-align:-2px}}
.box.on{{background:var(--acc);border-color:var(--acc)}}
.noshot{{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}}
.noshot figure{{margin:0;width:160px}}
.noshot img{{width:100%;border-radius:8px;border:1px solid var(--line)}}
.noshot figcaption{{font-size:12px;color:var(--dim);margin-top:4px}}
/* 打印：评委要的是一张纸，别把整页墨打光 */
@media print{{
:root{{--bg:#fff;--card:#fff;--line:#d9dde3;--fg:#111;--dim:#555;--acc:#127a4a}}
body{{background:#fff;color:#111}}
.wrap{{max-width:none;padding:0}}
.step,.chip{{background:#fff}}
.step{{break-inside:avoid;page-break-inside:avoid}}
h2{{break-after:avoid}}
.shots img,.noshot img{{height:110px;border-color:#ccc}}
}}
</style></head><body><div class="wrap">
<h1>{title}</h1>
<div class="meta">{meta}</div>
{tools_html}
<h2>操作步骤</h2>
{steps_html}
<h2>验收清单</h2>
<ul class="ck">{checklist_html}</ul>
{review_html}
{unjudged_html}
</div></body></html>
"""


def to_html(session: Session, title: str | None = None) -> str:
    steps = session.steps
    tools = collect_tools(steps)
    head = html.escape(title or session.task_hint or "未命名操作")
    total = sum(s.duration_s for s in steps)
    meta = (f"GlassSOP 自动生成 · 会话 {html.escape(session.id)} · "
            f"{len(steps)} 步 · {len(session.keyframes)} 个关键帧 · 操作时长 {total:.0f}s")

    tools_html = ""
    if tools:
        chips = "".join(f'<span class="chip">{html.escape(t)}</span>' for t in tools)
        tools_html = f'<h2>工具与物料</h2><div class="chips">{chips}</div>'

    blocks: list[str] = []
    for st in steps:
        rows = []
        if st.detail:
            rows.append(f'<div class="row"><span class="k">操作</span>'
                        f'<span>{html.escape(st.detail)}</span></div>')
        if st.tools:
            rows.append(f'<div class="row"><span class="k">工具</span>'
                        f'<span>{html.escape("、".join(st.tools))}</span></div>')
        chk = html.escape(st.check) if st.check else \
            '<span style="color:var(--warn)">未自动识别，建议人工补充</span>'
        rows.append(f'<div class="row"><span class="k">检查点</span><span>{chk}</span></div>')

        shots = "".join(
            f'<img src="{uri}" alt="步骤{st.index}关键帧">'
            for k in pick_keyframes(st, session.keyframes)
            if (uri := _image_data_uri(session, k.image))
        )
        shots_html = f'<div class="shots">{shots}</div>' if shots else ""
        warns = "".join(f'<div class="warn">⚠ {html.escape(w)}</div>' for w in st.warnings)
        low = st.confidence < 0.5
        conf = (f'<div class="conf{" low" if low else ""}">置信度 {st.confidence:.2f} · '
                f'耗时 {st.duration_s:.0f}s</div>')

        blocks.append(
            f'<div class="step"><div class="step-head"><span class="num">{st.index}</span>'
            f'<h3>{html.escape(st.title)}</h3></div>'
            f'{"".join(rows)}{shots_html}{warns}{conf}</div>'
        )

    ck = "".join(
        f'<li><span class="box{" on" if s.check else ""}"></span>'
        f'步骤 {s.index}：{html.escape(s.check) if s.check else "（待补充）"}</li>'
        for s in steps
    )

    low_steps = [s for s in steps if s.confidence < 0.5]
    review_html = ""
    if low_steps:
        items = "".join(
            f'<li>步骤 {s.index}：{html.escape(s.title)}（置信度 {s.confidence:.2f}）</li>'
            for s in low_steps
        )
        review_html = f'<h2>待人工复核</h2><ul class="ck">{items}</ul>'

    # 没产出步骤的帧：列出来让人补，别让人以为"就这么多步"
    missing = _unjudged_frames(session.keyframes)
    unjudged_html = ""
    if missing:
        figs = []
        for k in missing:
            uri = _image_data_uri(session, k.image)
            img = f'<img src="{uri}" alt="未识别帧{k.seq}">' if uri else ""
            figs.append(f'<figure>{img}<figcaption>#{k.seq} · {k.t:.1f}s · {html.escape(k.trigger)}</figcaption></figure>')
        unjudged_html = (
            f'<h2>未识别的关键帧（{len(missing)}）</h2>'
            f'<p class="meta">这些帧没有产生步骤：端侧没返回 step_title、请求超时或被背压丢弃。'
            f'建议对照画面人工补录，或用镜腿单击在记录时补打关键帧。</p>'
            f'<div class="noshot">{"".join(figs)}</div>'
        )

    return _HTML_TMPL.format(
        title=head, meta=meta, tools_html=tools_html,
        steps_html="".join(blocks) or '<p class="meta">暂无步骤</p>',
        checklist_html=ck, review_html=review_html,
        unjudged_html=unjudged_html,
    )

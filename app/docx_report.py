"""把評論表現聚合 + AI 復盤生成一份周會用 docx。

結構:標題 → 團隊看板(排名+均分+覆蓋) → AI 周會復盤(本週之星/待改進/團隊總結)
→ 每賬號一對一(覆蓋+每日+四項+該賬號 Top5) → 全局亮點 Top10。
中文用 w:eastAsia 顯式設字體,避免跨平台亂碼。
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from app.config import REPORTS_DIR, ensure_dirs

_CJK = "Microsoft YaHei"
_RED = RGBColor(0xC0, 0x39, 0x2B)
_GRAY = RGBColor(0x88, 0x88, 0x88)
_GREEN = RGBColor(0x2E, 0x7D, 0x32)
_ORANGE = RGBColor(0xB0, 0x6A, 0x00)


def _cjk(run, bold=False, size=None, color=None):
    run.font.name = _CJK
    rf = run._element.get_or_add_rPr().get_or_add_rFonts()
    rf.set(qn("w:eastAsia"), _CJK)
    run.bold = bold
    if size:
        run.font.size = Pt(size)
    if color:
        run.font.color.rgb = color
    return run


def _set_normal_cjk(doc):
    st = doc.styles["Normal"]
    st.font.name = _CJK
    st.font.size = Pt(10.5)
    st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), _CJK)


def _heading(doc, text, level):
    h = doc.add_heading("", level=level)
    _cjk(h.add_run(text), bold=True)
    return h


def _run(p, text, **kw):
    return _cjk(p.add_run(text), **kw)


def _truncate(s, n=90):
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= n else s[:n] + "…"


def _fmt(n):
    return f"{int(round(n)):,}"


def _score(s):
    return s.like * 1 + s.comment * 2 + s.repost * 4 + s.share * 4


# ---------------------------------------------------------------------------
def _render_dashboard(doc, view):
    _heading(doc, "團隊看板", 1)
    accounts, totals = view["accounts"], view["totals"]
    p = doc.add_paragraph()
    _run(p, "本範圍合計：")
    _run(p, f"{_fmt(totals['reply_count'])} 條評論", bold=True)
    _run(p, f"｜綜合互動分 ")
    _run(p, f"{_fmt(totals['total_score'])}", bold=True)
    _run(p, f"（👍{_fmt(totals['like'])} 💬{_fmt(totals['comment'])} "
            f"🔁{_fmt(totals['repost'])} ↗{_fmt(totals['share'])}）")

    cols = ["排名", "賬號", "綜合分", "均分/條", "條數", "點讚", "評論", "轉發", "分享", "覆蓋"]
    table = doc.add_table(rows=1, cols=len(cols))
    table.style = "Light Grid Accent 1"
    for i, c in enumerate(cols):
        _cjk(table.rows[0].cells[i].paragraphs[0].add_run(c), bold=True)
    for rank, a in enumerate(accounts, 1):
        cells = table.add_row().cells
        vals = [str(rank), f"@{a.username}", _fmt(a.total_score), f"{a.avg_score:.0f}",
                _fmt(a.reply_count), _fmt(a.like), _fmt(a.comment), _fmt(a.repost), _fmt(a.share),
                "✓" if a.complete else "⚠未全"]
        for i, v in enumerate(vals):
            r = cells[i].paragraphs[0].add_run(v)
            _cjk(r, bold=(rank == 1 or i in (2, 3)))
            if i == 9 and not a.complete:
                r.font.color.rgb = _ORANGE


def _render_ai(doc, ai):
    _heading(doc, "周會復盤（AI 分析）", 1)
    if not ai:
        _run(doc.add_paragraph(), "（本次未生成 AI 分析：未配置 AI 憑證或調用失敗，可在『設定』檢查後重試）",
             color=_GRAY)
        return
    if "raw" in ai and len(ai) == 1:   # JSON 解析失敗的兜底:直接放原文
        _run(doc.add_paragraph(), ai["raw"])
        return
    star = ai.get("star") or {}
    weak = ai.get("weak") or {}
    if star:
        p = doc.add_paragraph()
        _run(p, "🏆 本週之星：", bold=True, size=12, color=_GREEN)
        _run(p, f"@{str(star.get('account', '')).lstrip('@')}", bold=True, size=12)
        _run(doc.add_paragraph(), star.get("reason", ""))
    if weak:
        p = doc.add_paragraph()
        _run(p, "⚠️ 待改進：", bold=True, size=12, color=_RED)
        _run(p, f"@{str(weak.get('account', '')).lstrip('@')}", bold=True, size=12)
        _run(doc.add_paragraph(), weak.get("reason", ""))
        for sug in (weak.get("suggestions") or []):
            _run(doc.add_paragraph(style="List Bullet"), sug)
    if ai.get("team_summary"):
        p = doc.add_paragraph()
        _run(p, "團隊總結：", bold=True)
        _run(p, ai["team_summary"])


def _render_accounts(doc, view, ai):
    _heading(doc, "各賬號明細（一對一）", 1)
    per = (ai or {}).get("per_account") or {}
    for rank, a in enumerate(view["accounts"], 1):
        _cjk(doc.add_paragraph().add_run(f"#{rank}  @{a.username}"), bold=True, size=13)
        # 覆蓋 + 核心數
        p = doc.add_paragraph()
        cov = f"覆蓋 {a.earliest}→{a.latest} " + ("✓ 已抓全" if a.complete else "⚠️ 可能未抓全")
        _run(p, cov + "｜", color=(_GRAY if a.complete else _ORANGE))
        _run(p, f"{a.reply_count} 條", bold=True)
        _run(p, f"｜綜合分 ")
        _run(p, f"{a.total_score}", bold=True)
        _run(p, f"（均 {a.avg_score:.0f}/條）｜👍{a.like} 💬{a.comment} 🔁{a.repost} ↗{a.share}")
        # 每日節奏
        daily_str = "  ".join(f"{d} {c}" for d, c in a.daily)
        _run(doc.add_paragraph(), f"每日：{daily_str}", size=9, color=_GRAY)
        # AI 診斷
        if per.get(a.username):
            dp = doc.add_paragraph()
            _run(dp, "診斷：", bold=True, color=_RED)
            _run(dp, per[a.username])
        # 該賬號 Top5 評論
        if a.top5:
            _run(doc.add_paragraph(), "高分評論：", bold=True)
            for j, s in enumerate(a.top5, 1):
                q = doc.add_paragraph()
                q.paragraph_format.left_indent = Pt(14)
                _run(q, f"{j}. [{_fmt(_score(s))}分] ", bold=True, color=_RED)
                _run(q, f"👍{s.like} 💬{s.comment} 🔁{s.repost} ↗{s.share}  ")
                _run(q, f"「{_truncate(s.content, 80)}」")
                if s.url:
                    _run(q, f"  {s.url}", size=8, color=_GRAY)
        doc.add_paragraph()


def _render_top(doc, view):
    top = view.get("top_comments") or []
    if not top:
        return
    _heading(doc, "全局亮點評論 Top10", 1)
    for rank, (user, s) in enumerate(top, 1):
        p = doc.add_paragraph()
        _run(p, f"{rank}. ", bold=True)
        _run(p, f"[{_fmt(_score(s))}分] ", bold=True, color=_RED)
        _run(p, f"@{user}｜👍{s.like} 💬{s.comment} 🔁{s.repost} ↗{s.share}")
        b = doc.add_paragraph()
        b.paragraph_format.left_indent = Pt(14)
        _run(b, f"「{_truncate(s.content, 100)}」")
        if s.url:
            _run(b, f"  {s.url}", size=8, color=_GRAY)


def generate_docx(view: dict, ai: dict | None, meta: dict) -> Path:
    ensure_dirs()
    doc = Document()
    _set_normal_cjk(doc)

    title = doc.add_heading("", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _cjk(title.add_run("評論表現周會復盤"), bold=True, size=22)
    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    w = meta.get("weights", (1, 2, 4, 4))
    _run(sub, meta.get("range_label", ""), size=11)
    meta_p = doc.add_paragraph()
    meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(meta_p, (
        f"生成 {meta.get('generated_at', '')}｜賬號 {meta.get('account_n', 0)} 個｜"
        f"抓取會話 @{meta.get('reader', '')}｜綜合分=贊×{w[0]}+評×{w[1]}+轉×{w[2]}+享×{w[3]}"),
        size=9, color=_GRAY)

    _render_dashboard(doc, view)
    _render_ai(doc, ai)
    doc.add_page_break()
    _render_accounts(doc, view, ai)
    _render_top(doc, view)

    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = REPORTS_DIR / f"comment_report_{meta.get('range_key', 'week')}_{stamp}.docx"
    doc.save(str(path))
    return path

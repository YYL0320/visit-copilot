"""看板小组件：页头、指标卡、柱状趋势、状态胶囊。

纯 HTML（样式在 theme.py 的 .vc-* 里），不依赖 pandas / 图表库：
数据量不大时自绘更轻，也更贴合项目的浅色调。
"""
from __future__ import annotations

import html

from datetime import date

import streamlit as st
from src.ui.core import _html

_TONE = {
    "ok": ("#e4f0ee", "#1f6e63"),
    "warn": ("#f7ecd9", "#c07a2d"),
    "danger": ("#fbe9e6", "#b5503f"),
    "muted": ("#eef2f3", "#6b7a83"),
    "info": ("#e8eef5", "#3f5f80"),
}


def esc(text) -> str:
    return html.escape("" if text is None else str(text))


def page_header(title: str, subtitle: str = "", right: str = "") -> None:
    """页面大标题 + 一行说明（右侧可放日期等补充信息）。"""
    right_html = (
        f"<div style='font-size:.78rem;color:#8a98a0;white-space:nowrap'>{esc(right)}</div>"
        if right
        else ""
    )
    _html(f"""
        <div style="display:flex;align-items:flex-end;justify-content:space-between;
                    gap:16px;margin-bottom:1.1rem">
          <div>
            <div style="font-size:1.5rem;font-weight:700;letter-spacing:-.01em;color:#1c2a32">{esc(title)}</div>
            <div style="font-size:.85rem;color:#8a98a0;margin-top:.25rem">{esc(subtitle)}</div>
          </div>
          {right_html}
        </div>
        """)


def section(title: str, sub: str = "") -> None:
    sub_html = f"<span>{esc(sub)}</span>" if sub else ""
    _html(f"<div class='vc-sec'>{esc(title)}{sub_html}</div>")


def chip(text: str, tone: str = "muted") -> str:
    bg, fg = _TONE.get(tone, _TONE["muted"])
    return (
        f"<span class='vc-chip' style='background:{bg};color:{fg}'>{esc(text)}</span>"
    )


def kpi_cards(items: list[dict]) -> None:
    """一排指标卡。

    item: {label, value, unit?, hint?, ratio?(0~1)}
    ratio 给 0~1 时在底部画一条占比条（覆盖率之类的比例指标用）。
    """
    if not items:
        return
    cols = st.columns(len(items))
    for col, item in zip(cols, items):
        unit = f"<small>{esc(item['unit'])}</small>" if item.get("unit") else ""
        hint = f"<div class='h'>{esc(item['hint'])}</div>" if item.get("hint") else ""
        ratio = item.get("ratio")
        track = ""
        if ratio is not None:
            pct = max(0.0, min(1.0, float(ratio))) * 100
            track = f"<div class='track'><i style='width:{pct:.1f}%'></i></div>"
        _html(
            f"""
            <div class="vc-kpi">
              <div class="k">{esc(item['label'])}</div>
              <div class="v">{esc(item['value'])}{unit}</div>
              {track}
              {hint}
            </div>
            """,
            col,
        )


def bar_chart(rows: list[dict], empty_text: str = "这段时间还没有拜访记录") -> None:
    """按日期画柱状趋势。rows: [{date: 'YYYY-MM-DD', count: n}]。"""
    if not rows:
        st.caption(empty_text)
        return
    peak = max((r.get("count") or 0) for r in rows) or 1
    bars = []
    for r in rows:
        v = int(r.get("count") or 0)
        h = max(2, round(v / peak * 88)) if v else 2
        color = "#1f6e63" if v else "#e8eded"
        bars.append(
            f"<div class='col' title='{esc(r.get('date'))}：{v} 次'>"
            f"<i style='height:{h}px;background:{color}'></i></div>"
        )
    first = (rows[0].get("date") or "")[5:]
    last = (rows[-1].get("date") or "")[5:]
    mid = (rows[len(rows) // 2].get("date") or "")[5:]
    _html(f"""
        <div style="background:#fff;border:1px solid #e2e7ea;border-radius:10px;
                    padding:.8rem 1rem .7rem;
                    box-shadow:0 1px 2px rgba(28,42,50,.04),0 4px 16px rgba(28,42,50,.06)">
          <div class="vc-chart">{''.join(bars)}</div>
          <div class="vc-chart-x"><span>{esc(first)}</span><span>{esc(mid)}</span><span>{esc(last)}</span></div>
        </div>
        """)


def today_str() -> str:
    d = date.today()
    return f"{d.year} 年 {d.month} 月 {d.day} 日"


def relative_day(text: str | None) -> str:
    """'2026-11-24' → '今天 / 昨天 / 11-20'，让列表更好扫。"""
    t = (text or "").strip()
    if len(t) < 10:
        return t or "—"
    try:
        d = date.fromisoformat(t[:10])
    except ValueError:
        return t
    diff = (date.today() - d).days
    if diff == 0:
        return "今天"
    if diff == 1:
        return "昨天"
    if diff < 0:
        return f"{-diff} 天后"
    if diff < 7:
        return f"{diff} 天前"
    return t[5:10]

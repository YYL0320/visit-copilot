"""经营总览（管理人员）：全公司客户资产、代表产出、数据健康。

视角：不问「我今天要拜访谁」，只问「整体跑得怎么样、谁在产出、家底有多厚」。
数据范围：全公司（scope=None）。
"""
from __future__ import annotations

import streamlit as st

from src import db, index_sync

from src.ui.blocks.stats import (
    bar_chart,
    chip,
    esc,
    kpi_cards,
    page_header,
    relative_day,
    section,
    today_str,
)
from src.ui.core import _html

_STATUS_TEXT = {
    "ok": ("索引一致", "ok"),
    "empty": ("暂无分块", "muted"),
    "unbuilt": ("索引待建", "warn"),
    "lag": ("索引滞后", "warn"),
    "mismatch": ("需重建", "danger"),
}


def _fmt_size(n: int) -> str:
    if n <= 0:
        return "—"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _rep_table(reps: list[dict], days: int = 30) -> None:
    """代表产出表：客户 / 近期拜访 / 简报 / 待办 / 最近拜访。"""
    if not reps:
        st.caption("还没有医药代表账号。到「账号管理」里新增。")
        return

    top = max((r.get("visits_recent") or 0) for r in reps) or 1
    grid = "display:grid;grid-template-columns:26px 1.5fr .55fr 1.25fr .5fr .6fr .75fr;gap:10px;align-items:center"

    head_cells = ["", "代表", "客户", f"近 {days} 天拜访", "简报", "待办", "最近拜访"]
    head = "".join(
        f"<div style='font-size:.74rem;color:#8a98a0'>{c}</div>" for c in head_cells
    )
    rows_html = []
    for i, r in enumerate(reps, 1):
        v = int(r.get("visits_recent") or 0)
        w = max(2, round(v / top * 100))
        pending = int(r.get("pending") or 0)
        pending_html = (
            chip(f"{pending} 项", "warn") if pending else chip("已完成", "ok")
        )
        rank_color = "#1f6e63" if i == 1 else "#8a98a0"
        rows_html.append(
            f"""
            <div style="{grid};padding:.55rem .2rem;border-top:1px solid #eef2f3">
              <div style="font-size:.8rem;font-weight:700;color:{rank_color}">{i}</div>
              <div style="min-width:0">
                <div style="font-size:.88rem;font-weight:600;color:#1c2a32">{esc(r['display_name'])}</div>
                <div class="vc-muted">{esc(r.get('team') or '未设团队')}</div>
              </div>
              <div style="font-size:.9rem;color:#1c2a32">{r.get('customers', 0)}</div>
              <div style="display:flex;align-items:center;gap:8px">
                <div style="flex:1;height:5px;border-radius:3px;background:#eef2f3;overflow:hidden">
                  <div style="width:{w}%;height:100%;background:#1f6e63"></div>
                </div>
                <div style="font-size:.82rem;color:#4a5a63;min-width:16px">{v}</div>
              </div>
              <div style="font-size:.86rem;color:#4a5a63">{r.get('briefs', 0)}</div>
              <div>{pending_html}</div>
              <div style="font-size:.82rem;color:#4a5a63">{esc(relative_day(r.get('last_visit')))}</div>
            </div>
            """
        )

    _html(f"""
        <div style="background:#fff;border:1px solid #e2e7ea;border-radius:10px;
                    padding:.7rem 1rem .4rem;
                    box-shadow:0 1px 2px rgba(28,42,50,.04),0 4px 16px rgba(28,42,50,.06)">
          <div style="{grid};padding-bottom:.35rem">{head}</div>
          {''.join(rows_html)}
        </div>
        """)


def page_overview() -> None:
    page_header(
        "经营总览",
        "全公司客户资产与团队产出，数据范围不限",
        right=today_str(),
    )

    m = db.overview_metrics(None)
    kpi_cards(
        [
            {
                "label": "客户总数",
                "value": m["customers"],
                "unit": "位",
                "hint": f"近 30 天有拜访 {m['covered']} 位",
            },
            {
                "label": "近 30 天拜访",
                "value": m["visits_30"],
                "unit": "次",
                "hint": f"累计拜访 {m['visits_total']} 次",
            },
            {
                "label": "30 天客户覆盖率",
                "value": f"{m['coverage'] * 100:.0f}",
                "unit": "%",
                "ratio": m["coverage"],
                "hint": "有拜访记录的客户占比",
            },
            {
                "label": "未完成待办",
                "value": m["pending"],
                "unit": "项",
                "hint": "全部代表的待办合计",
            },
            {
                "label": "拜访简报",
                "value": m["briefs"],
                "unit": "份",
                "hint": "拜访前生成的准备材料",
            },
        ]
    )

    section("近 30 天拜访节奏", "每天实际发生的拜访次数")
    bar_chart(db.visit_daily_counts(30))

    reps = db.rep_rankings(None, days=30)
    section("代表产出", f"共 {len(reps)} 位在职代表，按近 30 天拜访排序")
    _rep_table(reps)

    section("数据资产", "向量库与检索是否健康")
    stats = db.chunk_stats()
    try:
        info = index_sync.check(light=True)
        status = info.get("status", "ok")
    except Exception:
        status = "unbuilt"
    status_text, status_tone = _STATUS_TEXT.get(status, ("未知", "muted"))
    indexed = len(db.indexed_visit_ids())

    c = st.columns(4)
    cards = [
        ("向量库分块", f"{stats['chunk_count']}", "条", f"{stats['doc_count']} 个文档"),
        ("已入库拜访纪要", f"{indexed}", "条", "可被语义检索到"),
        ("数据库体积", _fmt_size(db.db_file_size()), "", "含客户、拜访、对话"),
        ("向量索引", status_text, "", "「我的数据」可重建"),
    ]
    for col, (label, value, unit, hint) in zip(c, cards):
        _html(
            f"""
            <div class="vc-kpi">
              <div class="k">{esc(label)}</div>
              <div class="v">{esc(value)}<small>{esc(unit)}</small></div>
              <div class="h">{esc(hint)}</div>
            </div>
            """,
            col,
        )

    section("管理入口")
    b1, b2, b3, b4 = st.columns(4)
    if b1.button("◎  账号管理", use_container_width=True):
        st.session_state["_page"] = "users"
        st.rerun()
    if b2.button("✎  拜访审阅", use_container_width=True):
        st.session_state["_page"] = "review"
        st.rerun()
    if b3.button("▨  我的数据", use_container_width=True):
        st.session_state["_page"] = "mydata"
        st.rerun()
    if b4.button("▩  数据库", use_container_width=True):
        st.session_state["_page"] = "db"
        st.rerun()

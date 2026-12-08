"""首页：数据概览与待办提醒。"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import streamlit as st

from src import db, llm
from src.config import get_settings

from src.ui import session
from src.ui.core import _html, _parse_due, _show_flash

def _render_todo_reminders(scope=None):
    """首页待办提醒：按「逾期 / 今日到期 / 即将到期」分组，显示剩余天数，点击跳转客户档案。"""
    items = db.pending_todos_all(scope)
    if not items:
        return

    today = date.today()

    # 提醒提前天数：优先读数据库持久化值，否则用 config 默认值
    _saved = db.get_setting("todo_remind_days")
    if _saved is not None:
        try:
            remind_days = int(_saved)
        except ValueError:
            remind_days = get_settings().todo_remind_days
    else:
        remind_days = get_settings().todo_remind_days

    def _days_left(it):
        """返回 (分组标签, 剩余天数文本, 配色)。无法解析 due 的返回 None。"""
        d = _parse_due(it.get("due"))
        if d is None:
            return None
        delta = (d - today).days
        if delta < 0:
            return ("overdue", f"逾期 {-delta} 天", ("#fbe9e6", "#b5503f"))
        if delta == 0:
            return ("today", "今日到期", ("#f7ecd9", "#c07a2d"))
        if delta <= remind_days:
            return ("upcoming", f"{delta} 天后到期", ("#e4f0ee", "#1f6e63"))
        return None  # 超过提醒窗口的不显示，减少噪音

    # 分组：只保留有明确 due 且在提醒窗口内的
    grouped: dict[str, list] = {"overdue": [], "today": [], "upcoming": []}
    for it in items:
        r = _days_left(it)
        if r:
            grouped[r[0]].append((it, r[1], r[2]))

    total = sum(len(v) for v in grouped.values())
    if total == 0:
        return

    def _chip(color_bg, color_fg, label, count):
        return (
            f"<span style='display:inline-block;padding:2px 10px;border-radius:20px;"
            f"background:{color_bg};color:{color_fg};font-size:12px;font-weight:600;margin-right:6px'>"
            f"{label} {count}</span>"
        )

    chips = []
    if grouped["overdue"]:
        chips.append(_chip("#fbe9e6", "#b5503f", "逾期", len(grouped["overdue"])))
    if grouped["today"]:
        chips.append(_chip("#f7ecd9", "#c07a2d", "今日到期", len(grouped["today"])))
    if grouped["upcoming"]:
        chips.append(_chip("#e4f0ee", "#1f6e63", "即将到期", len(grouped["upcoming"])))

    title_col, setting_col = st.columns([3, 2])
    with title_col:
        _html(f"""
            <div style="font-size:1rem;font-weight:600;color:#1c2a32;margin:.8rem 0 .5rem">
              ⏰ 待办提醒　{''.join(chips)}
            </div>
            """)
    with setting_col:
        def _save_remind_days():
            v = st.session_state.get("todo_remind_days_input")
            if v is not None:
                db.set_setting("todo_remind_days", str(int(v)))

        st.number_input(
            "提前天数",
            min_value=0,
            max_value=365,
            value=int(remind_days),
            step=1,
            key="todo_remind_days_input",
            label_visibility="collapsed",
            on_change=_save_remind_days,
        )
        st.caption(
            f"到期前 {int(remind_days)} 天开始提醒（逾期/今日到期的任务不受此天数影响，始终显示）"
        )

    # 渲染顺序：逾期 → 今日 → 即将，每项一个可点击按钮（跳转到该客户档案）
    # 同一次拜访可能挂多条未完成待办，key 里只放 visit_id + 组内序号会重复，
    # 这里用整页递增序号保证唯一。
    seq = 0
    for group_key in ("overdue", "today", "upcoming"):
        for it, days_text, (bg, fg) in grouped[group_key]:
            who = it["customer_name"]
            hosp = it.get("hospital") or ""
            sub = f"{hosp} · {it['task']}" if hosp else it["task"]
            label = f"⏱ {who}　{days_text}"
            if st.button(
                label,
                key=f"todo_remind_{it['visit_id']}_{group_key}_{seq}",
                help=f"{sub}\n点击跳转到「{who}」的客户档案",
                use_container_width=True,
            ):
                st.session_state["cust_open"] = it["customer_id"]
                st.session_state["_page"] = "customers"
                st.rerun()
            seq += 1

    st.caption("点击待办可跳转到对应客户档案。到期日请在「客户档案 → 拜访历史 → 修改」的待办行尾用 @YYYY-MM-DD 填写。")


def page_home():
    _show_flash()

    hour = datetime.now().hour
    greeting = "早上好" if hour < 12 else ("下午好" if hour < 18 else "晚上好")
    name = session.display_name() or "同事"
    scope = session.scope_ids()

    _html(f"""
        <div style="display:flex;align-items:flex-end;justify-content:space-between;margin-bottom:1.1rem">
          <div>
            <div style="font-size:1.5rem;font-weight:700;letter-spacing:-.01em;color:#1c2a32">{greeting}，{name}</div>
            <div style="font-size:.85rem;color:#8a98a0;margin-top:.2rem">拜访前 5 分钟出简报，拜访后 3 分钟出纪要</div>
          </div>
        </div>
        """)

    customers = db.list_customers(scope)
    stats = db.chunk_stats(scope)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("我的客户", len(customers))
    c2.metric("拜访记录", db.count_visits(owner_ids=scope))
    c3.metric("拜访简报", db.count_briefs(owner_ids=scope))
    c4.metric("向量库分块", stats["chunk_count"])

    st.write("")

    # 产品指标看板（口径见 product/metrics/tracking-spec.md）
    _html("""
        <div style="font-size:1rem;font-weight:600;color:#1c2a32;margin:.5rem 0">
          📊 产品指标
        </div>
        """)

    weeks = db.weekly_time_saved(scope, weeks=1)
    this_week = weeks[-1] if weeks else None
    adoption = db.adoption_rate(scope)
    latency = llm.recent_latency_stats()

    m1, m2, m3, m4 = st.columns(4)
    if this_week:
        m1.metric(
            "本周省时",
            f"{this_week['hours_saved']:.1f} h",
            f"简报 {this_week['briefs']} · 纪要 {this_week['visits']}",
        )
    else:
        m1.metric("本周省时", "—", "暂无生成记录")
    m2.metric(
        "简报采纳率",
        f"{adoption['brief']['rate'] * 100:.0f}%",
        f"{adoption['brief']['edited']}/{adoption['brief']['total']} 已编辑",
    )
    m3.metric(
        "纪要采纳率",
        f"{adoption['visit']['rate'] * 100:.0f}%",
        f"{adoption['visit']['edited']}/{adoption['visit']['total']} 已编辑",
    )
    if latency:
        m4.metric(
            "生成时延(P95)",
            f"{latency['p95_ms'] / 1000:.1f}s",
            f"平均 {latency['avg_ms'] / 1000:.1f}s · {latency['n']} 次调用",
        )
    else:
        m4.metric("生成时延(P95)", "—", "暂无审计数据")

    st.caption(
        "溯源率 / 保真度：跑 `python scripts/eval_traceability.py` 与 "
        "`python scripts/eval_fidelity.py` 得到（需知识库入库 + API Key）。"
        "省时基准 = 简报 45min、纪要 17min（取中值）。"
    )

    st.write("")

    # 待办提醒（逾期 / 今日 / 未来 7 天）
    _render_todo_reminders(scope)

    _html("""
        <div style="font-size:1rem;font-weight:600;color:#1c2a32;margin-bottom:.5rem">使用步骤</div>
        """)

    steps = [
        ("1", "建客户档案", "新增或批量导入客户，记录医院、科室、职称、关注点"),
        ("2", "生成拜访简报", "勾选参考记录，AI 自动整合历史脉络与知识库"),
        ("3", "拜访后出纪要", "粘贴对话或上传，3 分钟生成结构化纪要"),
        ("4", "沉淀进向量库", "纪要按客户隔离入库，检索可回源"),
    ]
    cols = st.columns(4)
    for col, (num, title, desc) in zip(cols, steps):
        _html(
            f"""
            <div class="vc-step" style="background:#fff;border:1px solid #e2e7ea;border-radius:10px;
                        padding:1rem 1.1rem;height:100%;
                        box-shadow:0 1px 2px rgba(28,42,50,.04),0 4px 16px rgba(28,42,50,.06)">
              <div style="width:24px;height:24px;border-radius:50%;background:#e4f0ee;color:#1f6e63;
                          display:flex;align-items:center;justify-content:center;
                          font-weight:700;font-size:12px;margin-bottom:.6rem">{num}</div>
              <div style="font-size:.9rem;font-weight:600;color:#1c2a32;margin-bottom:.25rem">{title}</div>
              <div style="font-size:.78rem;color:#8a98a0;line-height:1.5">{desc}</div>
            </div>
            """,
            col,
        )

    st.write("")

    with st.expander("💡 更多使用说明", expanded=False):
        st.markdown(
            "- 「客户档案」→ 列表里点「打开 →」进入某位客户的档案（新增/导入客户在列表页的页签里）；\n"
            "- 「拜访简报」→ 勾选本次要参考哪几条拜访记录 → 生成（自动保存，可改可删）；\n"
            "- 拜访后两种方式出纪要：「拜访复盘」做快速记录；需要模型参考以往脉络时，"
            "到「客户档案 → 生成纪要」勾选要参考的历史记录；\n"
            "- 记录写错了，到「客户档案 → 拜访历史」展开后直接在原文上改；待办勾选即完成。"
        )

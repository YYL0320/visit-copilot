"""地区经理视角：团队看板。

`page_team()` 展示团队整体跑得怎么样；点成员右侧按钮进入该代表的客户视图
（客户画像、拜访日期，按日期查看当天生成的拜访纪要）。

`page_review()` 是管理人员的审阅页（逐条看内容并点评），保留在同一文件；
它不进入经理菜单——经理账号的「能看内容」为 False，页面与问答工具同时收口。
"""
from __future__ import annotations

import streamlit as st

from src import db, todos

from src.ui import session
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
from src.ui.core import _html, _flash, _pop_later, _show_flash


# ---------------- 团队看板 ----------------


def _member_rows(reps: list[dict]) -> None:
    """成员一行：姓名/团队、客户、近 30 天拜访、待办、最近拜访、入口。"""
    if not reps:
        st.caption("团队里还没有在职代表。到「账号管理」里新增或调整归属。")
        return

    ratios = [1.7, 0.7, 1.0, 0.9, 0.9, 0.8]
    # 表头与行分开包一层带 key 的容器：手机端由主题 CSS 隐藏表头、
    # 把每行重排成一张卡片，桌面端结构不变。
    with st.container(key="team_head"):
        head = st.columns(ratios)
        for col, text in zip(head, ["代表", "客户", "近 30 天拜访", "待办", "最近拜访", ""]):
            _html(f"<span style='color:#8a98a0;font-size:.76rem'>{text}</span>", col)
        _html("<hr style='margin:2px 0 8px 0;border:none;border-top:1px solid #eef2f3'>")

    with st.container(key="team_rows"):
        for r in reps:
            c1, c2, c3, c4, c5, c6 = st.columns(ratios)
            c1.markdown(
                f"**{esc(r['display_name'])}**<br>"
                f"<span class='vc-muted'>{esc(r.get('team') or '未设团队')}</span>",
                unsafe_allow_html=True,
            )
            c2.write(r.get("customers", 0))
            c3.write(f"{r.get('visits_recent', 0)} 次")
            pending = int(r.get("pending") or 0)
            if pending:
                c4.html(chip(f"{pending} 项", "warn"))
            else:
                c4.html(chip("已完成", "ok"))
            c5.write(relative_day(r.get("last_visit")))
            # 管理人员进逐条审阅；地区经理进成员的客户视图
            if session.can_read_visit_content():
                if c6.button(
                    "看拜访 →",
                    key=f"team_rev_{r['id']}",
                    use_container_width=True,
                ):
                    st.session_state["review_rep"] = r["id"]
                    st.session_state["_page"] = "review"
                    st.rerun()
            else:
                if c6.button(
                    "客户 →",
                    key=f"team_open_{r['id']}",
                    use_container_width=True,
                ):
                    st.session_state["team_open_rep"] = r["id"]
                    st.session_state.pop("team_minute", None)
                    st.rerun()
            _html("<hr style='margin:4px 0;border:none;border-top:1px solid #f1f4f5'>")


def _opened_member(reps: list[dict]) -> dict | None:
    """当前打开展示的成员；越权或已不在团队时自动清掉。"""
    rid = st.session_state.get("team_open_rep")
    if rid is None:
        return None
    for r in reps:
        if r["id"] == rid:
            return r
    st.session_state.pop("team_open_rep", None)
    return None


def _profile_card(c: dict) -> None:
    """客户画像卡片：档案基本信息与关注点，只读。"""
    focus = (c.get("focus") or "").strip()
    tags = "".join(
        f'<span style="display:inline-block;padding:2px 8px;border-radius:5px;'
        f'background:#e4f0ee;color:#1f6e63;font-size:11px;font-weight:500;'
        f'margin-right:6px">{esc(t.strip())}</span>'
        for t in focus.split(",")
        if t.strip()
    )
    _html(f"""
        <div style="background:#fff;border:1px solid #e2e7ea;border-radius:10px;
                    padding:.9rem 1.1rem;margin-bottom:.6rem;
                    box-shadow:0 1px 2px rgba(28,42,50,.04)">
          <div style="font-size:1.05rem;font-weight:700;color:#1c2a32;
                      display:flex;align-items:center;gap:8px;flex-wrap:wrap">
            {esc(c['name'])}
            <span style="display:inline-block;padding:2px 8px;border-radius:5px;
                         background:#e4f0ee;color:#1f6e63;font-size:11px;font-weight:500">
              {esc(c.get('department') or '未填科室')}
            </span>
          </div>
          <div style="display:flex;gap:16px;margin-top:.35rem;color:#4a5a63;
                      font-size:.85rem;flex-wrap:wrap">
            <span>医院：<b style="color:#1c2a32;font-weight:600">{esc(c.get('hospital') or '—')}</b></span>
            <span>职称：<b style="color:#1c2a32;font-weight:600">{esc(c.get('title') or '—')}</b></span>
            <span>拜访记录：<b style="color:#1c2a32;font-weight:600">{c.get('visit_count', 0)} 次</b></span>
            <span>未完成待办：<b style="color:#1c2a32;font-weight:600">{c.get('pending_todos', 0)} 项</b></span>
          </div>
          {f'<div style="margin-top:.45rem">{tags}</div>' if tags else ''}
          <div style="margin-top:.35rem;color:#8a98a0;font-size:.8rem">
            备注：{esc(c.get('notes') or '—')}
          </div>
        </div>
        """)


def _render_minutes(v: dict) -> None:
    """只读渲染一次拜访生成的纪要：沟通要点、待办、下一步建议。"""
    st.markdown(
        f"**拜访日期**：{esc(v.get('visit_date') or '—')}　｜　"
        f"**方式**：{esc(v.get('mode') or '—')}"
    )
    st.markdown("**沟通要点**")
    st.write(v.get("key_points") or "—")
    st.markdown("**待办**")
    lines = _visit_todo_lines(v.get("todos"))
    if lines:
        for line in lines:
            st.markdown(f"- {line}")
    else:
        st.caption("无")
    st.markdown("**下一步建议**")
    st.write(v.get("next_steps") or "—")


def _member_detail(rep: dict) -> None:
    """成员详情：该代表的客户画像与拜访日期，可按日期查看生成的拜访纪要。"""
    if st.button("← 返回团队看板", key="team_detail_back"):
        st.session_state.pop("team_open_rep", None)
        st.session_state.pop("team_minute", None)
        st.rerun()

    page_header(
        rep["display_name"],
        f"{rep.get('team') or '未设团队'} · 客户画像与拜访纪要",
        right=today_str(),
    )

    customers = db.list_customers_with_stats([rep["id"]])
    if not customers:
        st.caption("该代表还没有客户档案。")
        return

    for c in customers:
        _profile_card(c)
        visits = db.list_visits(c["id"], limit=500)
        if not visits:
            st.caption("该客户还没有拜访记录。")
            st.divider()
            continue

        by_day: dict[str, dict] = {}
        for v in visits:
            d = v.get("visit_date") or "未填日期"
            it = by_day.setdefault(d, {"count": 0, "modes": set()})
            it["count"] += 1
            if v.get("mode"):
                it["modes"].add(v["mode"])

        with st.container(key=f"team_dates_{c['id']}"):
            for d, it in sorted(by_day.items(), reverse=True):
                d1, d2, d3, d4 = st.columns([2.2, 2.0, 0.8, 1.2])
                d1.markdown(f"**{esc(d)}**")
                d2.write("、".join(sorted(it["modes"])) or "—")
                d3.write(f"{it['count']} 次")
                opened = st.session_state.get("team_minute") == (c["id"], d)
                if d4.button(
                    "收起纪要" if opened else "查看纪要 →",
                    key=f"team_minute_{c['id']}_{d}",
                    use_container_width=True,
                ):
                    if opened:
                        st.session_state.pop("team_minute", None)
                    else:
                        st.session_state["team_minute"] = (c["id"], d)
                    st.rerun()

        sel = st.session_state.get("team_minute")
        if sel and sel[0] == c["id"]:
            st.caption(f"客户：{c['name']} ｜ 拜访日期：{sel[1]} ｜ 以下为当天生成的拜访纪要")
            for v in visits:
                if (v.get("visit_date") or "未填日期") == sel[1]:
                    _render_minutes(v)
        st.divider()


def page_team() -> None:
    scope = session.scope_ids()
    reps = db.rep_rankings(scope, days=30)

    opened = _opened_member(reps)
    if opened is not None:
        _member_detail(opened)
        return

    metrics = db.overview_metrics(scope)
    visits7 = db.count_visits(owner_ids=scope, since_days=7)

    team = (session.current_user() or {}).get("team") or "本团队"
    page_header(
        "团队看板",
        f"{team} · {len(reps)} 位代表，近 30 天执行情况",
        right=today_str(),
    )

    kpi_cards(
        [
            {
                "label": "团队客户",
                "value": metrics["customers"],
                "unit": "位",
                "hint": f"近 30 天覆盖 {metrics['covered']} 位",
            },
            {
                "label": "近 30 天拜访",
                "value": metrics["visits_30"],
                "unit": "次",
                "hint": f"近 7 天 {visits7} 次",
            },
            {
                "label": "30 天覆盖率",
                "value": f"{metrics['coverage'] * 100:.0f}",
                "unit": "%",
                "ratio": metrics["coverage"],
                "hint": "有拜访记录的客户占比",
            },
            {
                "label": "未完成待办",
                "value": metrics["pending"],
                "unit": "项",
                "hint": "需要代表在档案里勾掉",
            },
        ]
    )

    section("近 30 天团队拜访节奏", "每天实际发生的拜访次数")
    bar_chart(db.visit_daily_counts(30, scope))

    section(
        "成员进展",
        "点右侧进入该代表的拜访审阅" if session.can_read_visit_content() else "点右侧查看该代表的客户画像与拜访纪要",
    )
    _member_rows(reps)


# ---------------- 拜访审阅 ----------------


def _visit_todo_lines(raw: str | None) -> list[str]:
    """只读展示待办：完成打勾，未完成画圈。"""
    lines = []
    for it in todos.parse(raw):
        mark = "✓" if it.get("done") else "○"
        due = f"（{it['due']} 到期）" if it.get("due") else ""
        lines.append(f"{mark} {it['task']}{due}")
    return lines


def _comment_block(visit: dict, comments: list[dict]) -> None:
    """点评区：已有点评 + 新点评输入。"""
    user = session.current_user() or {}
    can_comment = session.role() == "admin"

    if comments:
        for c in comments:
            is_mine = c.get("user_id") == user.get("id")
            role_text = "管理人员" if c.get("author_role") == "admin" else "地区经理"
            _html(f"""
                <div style="background:#f7faf9;border:1px solid #e4f0ee;border-radius:8px;
                            padding:.55rem .7rem;margin-bottom:.4rem">
                  <div style="font-size:.74rem;color:#4a5a63;margin-bottom:.2rem">
                    <b style="color:#1f6e63">{esc(c.get('author') or '—')}</b>
                    <span style="color:#8a98a0">· {role_text} · {esc((c.get('created_at') or '')[:16])}</span>
                  </div>
                  <div style="font-size:.86rem;color:#1c2a32;line-height:1.65">{esc(c.get('content'))}</div>
                </div>
                """)
            if is_mine and st.button(
                "删除这条点评", key=f"cmt_del_{c['id']}", type="secondary"
            ):
                db.delete_visit_comment(c["id"], user.get("id"))
                st.rerun()
    else:
        st.caption("还没有点评。")

    if not can_comment:
        return

    vid = visit["id"]
    text = st.text_area(
        "写下点评",
        key=f"cmt_text_{vid}",
        height=76,
        placeholder="例如：这次只推到科室层面，下次要争取约到主任；待办里的「补安全性数据」建议本周内闭环。",
        label_visibility="collapsed",
    )
    if st.button("提交点评", key=f"cmt_btn_{vid}", type="primary"):
        content = (text or "").strip()
        if not content:
            st.warning("点评不能为空")
        else:
            db.add_visit_comment(vid, user["id"], content)
            # 输入框已经渲染过，当前这一轮不能直接清，登记到下一轮开头再清
            _pop_later(f"cmt_text_{vid}")
            _flash("点评已提交，代表可在拜访历史里看到")
            st.rerun()


def _review_card(v: dict, comments: list[dict], indexed: set[int]) -> None:
    """一条拜访记录：折叠时只显示概览，展开看内容与点评。"""
    kp = (v.get("key_points") or "").strip().replace("\n", " ")
    summary = (kp[:36] + "…") if len(kp) > 36 else (kp or "无沟通要点")
    title = (
        f"{v.get('visit_date') or '未填日期'} ｜ {v.get('rep_name') or '未分配'} ｜ "
        f"{v.get('customer_name') or '—'} ｜ {summary}"
    )
    badge = f" · {len(comments)} 条点评" if comments else ""
    with st.expander(title + badge, key=f"rv_exp_{v['id']}"):
        _html(f"<div class='vc-muted'>{esc(v.get('hospital') or '—')} · "
            f"{esc(v.get('department') or '—')} ｜ 方式：{esc(v.get('mode') or '—')} ｜ "
            f"入库：{'已入库' if v.get('id') in indexed else '未入库'}</div>")

        st.markdown("**沟通要点**")
        st.write(v.get("key_points") or "—")

        st.markdown("**待办**")
        lines = _visit_todo_lines(v.get("todos"))
        if lines:
            for line in lines:
                st.markdown(f"- {line}")
        else:
            st.caption("无")

        st.markdown("**下一步建议**")
        st.write(v.get("next_steps") or "—")

        if v.get("raw_text"):
            with st.expander("原始记录（代表录入的原文）", key=f"rv_raw_{v['id']}"):
                st.code(v["raw_text"], language=None)

        st.divider()
        st.markdown("**审阅点评**")
        _comment_block(v, comments)


def page_review() -> None:
    scope = session.scope_ids()
    reps = [
        r
        for r in db.list_users(role="rep", active_only=True)
        if scope is None or r["id"] in scope
    ]

    page_header(
        "拜访审阅",
        "管理人员视角：逐条看沟通内容与待办，再给一句可执行的反馈",
        right=today_str(),
    )

    # 从团队看板点「看拜访 →」进来时，预先选好代表
    preset = st.session_state.pop("review_rep", None)
    if preset is not None:
        for r in reps:
            if r["id"] == preset:
                st.session_state["review_rep_sel"] = r["display_name"]

    c1, c2 = st.columns([1, 1.4])
    names = ["全部代表"] + [r["display_name"] for r in reps]
    if st.session_state.get("review_rep_sel") not in names:
        st.session_state["review_rep_sel"] = names[0]
    with c1:
        sel = st.selectbox("代表", names, key="review_rep_sel")
    with c2:
        _html("<div style='height:1.55rem'></div>")
        span = st.pills(
            "时间范围",
            ["近 7 天", "近 30 天", "近 90 天"],
            default="近 30 天",
            label_visibility="collapsed",
            key="review_span",
        )
    days = {"近 7 天": 7, "近 30 天": 30, "近 90 天": 90}.get(span, 30)

    rep_id = None
    if sel != "全部代表":
        rep_id = next((r["id"] for r in reps if r["display_name"] == sel), None)

    visits = db.visits_for_review(scope, rep_id=rep_id, days=days)
    if not visits:
        st.info(f"近 {days} 天没有符合条件的拜访记录。")
        return

    indexed = db.indexed_visit_ids()

    comments = db.comments_for_visits([v["id"] for v in visits])
    reviewed = sum(1 for v in visits if comments.get(v["id"]))
    st.markdown(
        f"共 **{len(visits)}** 条记录 ｜ 已点评 **{reviewed}** 条 ｜ "
        f"未点评 **{len(visits) - reviewed}** 条　"
        f"<span class='vc-muted'>点标题展开看详情与点评</span>",
        unsafe_allow_html=True,
    )
    _show_flash()

    for v in visits:
        _review_card(v, comments.get(v["id"], []), indexed)

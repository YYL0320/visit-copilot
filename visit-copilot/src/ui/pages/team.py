"""地区经理视角：团队看板 + 拜访数量。

两个页面放在一个文件里，因为它们看的是同一批数据，只是粒度不同：
- `page_team()`          团队整体跑得怎么样，谁需要跟进
- `page_visit_counts()`  每位代表每天拜访了几次（只看数量，不看沟通内容）

`page_review()` 是管理人员的审阅页（逐条看内容并点评），保留在同一文件；
它不进入经理菜单——经理账号的「能看内容」为 False，页面与问答工具同时收口。
"""
from __future__ import annotations

from datetime import date, timedelta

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
from src.ui.core import _html, _flash, _parse_due, _pop_later, _show_flash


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
            # 经理只能看数量，管理人员才进逐条审阅
            can_read = session.can_read_visit_content()
            if c6.button(
                "看数量 →" if not can_read else "看拜访 →",
                key=f"team_rev_{r['id']}",
                use_container_width=True,
            ):
                st.session_state["review_rep"] = r["id"]
                st.session_state["_page"] = "review" if can_read else "counts"
                st.rerun()
            _html("<hr style='margin:4px 0;border:none;border-top:1px solid #f1f4f5'>")


def _followups(scope) -> None:
    """待跟进：团队里逾期与今日到期的待办，按紧急度排。"""
    items = db.pending_todos_all(scope)
    if not items:
        st.caption("团队没有未完成的待办。")
        return

    today = date.today()
    rows = []
    for it in items:
        d = _parse_due(it.get("due"))
        if d is None:
            continue
        delta = (d - today).days
        if delta < 0:
            rows.append((0, f"逾期 {-delta} 天", "danger", it))
        elif delta == 0:
            rows.append((1, "今日到期", "warn", it))
        elif delta <= 7:
            rows.append((2, f"{delta} 天后", "muted", it))

    if not rows:
        st.caption("没有临期待办（只显示逾期 / 今日 / 7 天内到期的）。")
        return

    rows.sort(key=lambda x: (x[0], x[3].get("due") or ""))
    # 地区经理不看沟通内容：待办原文属于拜访内容，经理只看到「有一项待跟进」与客户信息。
    can_read = session.can_read_visit_content()
    for _, label, tone, it in rows[:12]:
        who = it["customer_name"]
        hosp = it.get("hospital") or ""
        task = esc(it["task"]) if can_read else "一项待跟进事项"
        _html(f"""
            <div class="vc-row" style="border:1px solid #eef2f3;margin-bottom:4px">
              {chip(label, tone)}
              <div style="flex:1;min-width:0">
                <div style="font-size:.86rem;color:#1c2a32">{task}</div>
                <div class="vc-muted">{esc(who)}{' · ' + esc(hosp) if hosp else ''}</div>
              </div>
            </div>
            """)


def page_team() -> None:
    scope = session.scope_ids()
    reps = db.rep_rankings(scope, days=30)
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
        "点右侧进入该代表的拜访审阅" if session.can_read_visit_content() else "点右侧看该代表每天的拜访数量",
    )
    _member_rows(reps)

    section("待跟进", "逾期 / 今日 / 7 天内到期的团队待办")
    _followups(scope)


# ---------------- 拜访数量（地区经理） ----------------


def page_visit_counts() -> None:
    """经理视图：每天每位代表拜访了几次、覆盖了几位客户。

    刻意不渲染沟通要点、待办原文、原始记录与点评——**经理不看对话内容**。
    数据仍按 `session.scope_ids()` 收口，只能看到本团队。
    """
    scope = session.scope_ids()
    reps = [
        r
        for r in db.list_users(role="rep", active_only=True)
        if scope is None or r["id"] in scope
    ]
    team = (session.current_user() or {}).get("team") or "本团队"

    page_header(
        "拜访数量",
        f"{team} · 每天拜访次数与客户覆盖，不含沟通内容",
        right=today_str(),
    )

    # 从团队看板点「看数量 →」进来时预选该代表
    preset = st.session_state.pop("review_rep", None)
    names = ["全部代表"] + [r["display_name"] for r in reps]
    if preset is not None:
        for r in reps:
            if r["id"] == preset:
                st.session_state["counts_rep_sel"] = r["display_name"]
    if st.session_state.get("counts_rep_sel") not in names:
        st.session_state["counts_rep_sel"] = names[0]

    c1, c2 = st.columns([1, 1.6])
    with c1:
        sel = st.selectbox("代表", names, key="counts_rep_sel")
    with c2:
        _html("<div style='height:1.55rem'></div>")
        span = st.pills(
            "时间范围",
            ["近 7 天", "近 14 天", "近 30 天"],
            default="近 7 天",
            label_visibility="collapsed",
            key="counts_span",
        )
    days = {"近 7 天": 7, "近 14 天": 14, "近 30 天": 30}.get(span, 7)

    rep_id = None
    if sel != "全部代表":
        rep_id = next((r["id"] for r in reps if r["display_name"] == sel), None)

    m = db.visit_activity_metrics(scope, rep_id)
    kpi_cards(
        [
            {"label": "今天拜访", "value": m["today"], "unit": "次", "hint": today_str()},
            {
                "label": "近 7 天",
                "value": m["d7"],
                "unit": "次",
                "hint": f"日均 {m['d7'] / 7:.1f} 次",
            },
            {
                "label": "近 30 天",
                "value": m["d30"],
                "unit": "次",
                "hint": f"日均 {m['avg_per_day']} 次",
            },
            {
                "label": "活跃代表",
                "value": m["active_reps"],
                "unit": "人",
                "hint": f"近 7 天有拜访记录；覆盖 {m['customers']} 位客户",
            },
        ]
    )

    rows = db.visit_counts_by_day(scope, days=days, rep_id=rep_id)
    if not rows:
        st.info(f"近 {days} 天没有拜访记录。")
        return

    # 日期 → {代表 id: 次数}；代表列只保留期间内有记录的人，避免整列空白
    by_day: dict[str, dict[int, int]] = {}
    rep_name: dict[int, str] = {}
    for r in rows:
        rep_name[r["rep_id"]] = r["rep_name"]
        by_day.setdefault(r["visit_date"], {})[r["rep_id"]] = r["visits"]
    order = [r["id"] for r in reps if r["id"] in rep_name]
    order += [rid for rid in rep_name if rid not in set(order)]

    today_iso = date.today().isoformat()
    dates = [(date.today() - timedelta(days=i)).isoformat() for i in range(days)]
    # 录入成未来日期的记录也列出来，避免「汇总里有、矩阵里没有」
    dates = sorted(set(dates) | set(by_day), reverse=True)
    table = []
    for d in dates:
        label = d + "（今天）" if d == today_iso else (d + "（未来）" if d > today_iso else d)
        item: dict = {"日期": label}
        total = 0
        for rid in order:
            n = by_day.get(d, {}).get(rid, 0)
            item[rep_name[rid]] = n
            total += n
        item["合计"] = total
        table.append(item)
    # 宽表在手机上无法阅读：桌面端保留矩阵，手机端换成按代表汇总卡片
    with st.container(key="counts_daily"):
        section("每天拜访次数", "行是日期、列是代表；0 表示当天没有记录")
        st.dataframe(table, width="stretch", hide_index=True)

    summary = db.visit_rep_summary(scope, days=days, rep_id=rep_id)
    with st.container(key="counts_by_rep"):
        section(f"近 {days} 天按代表汇总", "日均按自然日算，覆盖客户去重")
        st.dataframe(
            [
                {
                    "代表": s["rep_name"],
                    "拜访次数": s["visits"],
                    "日均": round(s["visits"] / days, 1),
                    "覆盖客户": s["customers"],
                    "有拜访天数": s["active_days"],
                    "最近拜访": relative_day(s["last_visit"]),
                }
                for s in summary
            ],
            width="stretch",
            hide_index=True,
        )

    with st.container(key="counts_cards"):
        section(f"近 {days} 天按代表汇总", "每位代表的拜访次数与客户覆盖")
        for s in summary:
            _html(f"""
                <div class="vc-kpi" style="margin-bottom:.5rem">
                  <div class="k">{esc(s['rep_name'])}</div>
                  <div class="v">{s['visits']}<small>次</small></div>
                  <div class="h">
                    日均 {s['visits'] / days:.1f} 次 · 覆盖 {s['customers']} 位客户 ·
                    有拜访 {s['active_days']} 天 · 最近 {esc(relative_day(s['last_visit']))}
                  </div>
                </div>
                """)
        st.caption("手机端展示按代表汇总；按日矩阵请在电脑端查看。")

    st.caption(
        "本页只统计次数与客户覆盖。代表的沟通要点、待办原文、原始记录与纪要不在此展示，"
        "仅归属代表本人与管理人员可见。"
    )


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

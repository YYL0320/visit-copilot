"""拜访记录组件：查看、就地编辑、保存、删除、历史列表。"""
from __future__ import annotations

import streamlit as st

from src import db, index_sync, service, todos

from src.ui.blocks.indexing import visit_index_toggle
from src.ui.blocks.todo import _render_todos
from src.ui.core import _MODES, _flash, _grow, _parse_date, _pop_later


def _render_visit_detail(v: dict, key_prefix: str):
    """渲染一条拜访记录的结构化内容（待办可勾选）。"""
    st.markdown(f"**拜访日期**：{v.get('visit_date') or '—'}　｜　**方式**：{v.get('mode') or '—'}")
    st.markdown("**沟通要点**")
    st.write(v.get("key_points") or "—")
    st.markdown("**待办**")
    _render_todos(v, key_prefix)
    st.markdown("**下一步建议**")
    st.write(v.get("next_steps") or "—")
    if v.get("updated_at"):
        st.caption(f"最后修改：{v['updated_at']}")


def _visit_edit_keys(key_prefix: str, vid: int) -> dict[str, str]:
    p = f"{key_prefix}_ev{vid}"
    return {
        "date": f"{p}_date",
        "mode": f"{p}_mode",
        "kp": f"{p}_kp",
        "td": f"{p}_td",
        "ns": f"{p}_ns",
        "rt": f"{p}_rt",
    }


def _inline_edit_visit(v: dict, key_prefix: str):
    """就地编辑：展示区原地变成可改的文字，不出现一组「表格框」。

    做法：去掉输入框边框与标签，保留原来的小节标题，字号行距与正文一致，
    视觉上就是「在原文上直接改」。
    """
    vid = v["id"]
    k = _visit_edit_keys(key_prefix, vid)
    mode_val = v.get("mode") or ""
    opts = _MODES + ([mode_val] if mode_val and mode_val not in _MODES else [])
    kp_text = v.get("key_points") or ""
    td_text = "\n".join(todos.as_plain_lines(v.get("todos")))
    ns_text = v.get("next_steps") or ""

    with st.container(key=f"plainedit-visit-{vid}"):
        st.caption("⏺ 正在编辑（直接在下面的文字上改）")
        st.markdown("**拜访日期 / 方式**")
        c1, c2, _ = st.columns([1, 1, 2])
        c1.date_input(
            "拜访日期",
            value=_parse_date(v.get("visit_date")),
            key=k["date"],
            label_visibility="collapsed",
        )
        c2.selectbox(
            "拜访方式",
            opts,
            index=opts.index(mode_val) if mode_val in opts else 0,
            key=k["mode"],
            label_visibility="collapsed",
        )

        st.markdown("**沟通要点**")
        st.text_area(
            "沟通要点",
            value=kp_text,
            height=_grow(kp_text),
            key=k["kp"],
            label_visibility="collapsed",
        )

        st.markdown("**待办**")
        st.text_area(
            "待办",
            value=td_text,
            height=_grow(td_text, min_h=64),
            key=k["td"],
            label_visibility="collapsed",
            help="每行一条。可在行尾加 @YYYY-MM-DD 指定到期日（如「发说明书原文 @2026-11-20」），用于首页待办提醒。只改文字不会丢勾选状态。",
        )

        st.markdown("**下一步建议**")
        st.text_area(
            "下一步建议",
            value=ns_text,
            height=_grow(ns_text),
            key=k["ns"],
            label_visibility="collapsed",
        )

        with st.expander("原始记录（点开可改）", key=f"plainedit-raw-{vid}"):
            st.text_area(
                "原始记录",
                value=v.get("raw_text") or "",
                height=240,
                key=k["rt"],
                label_visibility="collapsed",
            )


def _save_visit(v: dict, key_prefix: str):
    """读取就地编辑框里的值并写回数据库。"""
    vid = v["id"]
    k = _visit_edit_keys(key_prefix, vid)
    nd = st.session_state.get(k["date"]) or _parse_date(v.get("visit_date"))
    db.update_visit(
        vid,
        visit_date=nd.isoformat(),
        mode=st.session_state.get(k["mode"]) or (v.get("mode") or _MODES[0]),
        key_points=(st.session_state.get(k["kp"]) or "").strip(),
        todos=todos.merge_text(v.get("todos"), st.session_state.get(k["td"]) or ""),
        next_steps=(st.session_state.get(k["ns"]) or "").strip(),
        raw_text=st.session_state.get(k["rt"]) or "",
    )
    service.sync_visit_chunk(vid)  # 纪要改了，同步重建该客户私有检索分块
    _pop_later(f"{key_prefix}_ev{vid}")
    _pop_later(f"{key_prefix}_todo_{vid}")
    st.session_state[f"{key_prefix}_editing"] = None
    _flash(f"已更新 {nd.isoformat()} 的拜访记录")
    st.rerun()


def _render_visit_comments(visit_id: int) -> None:
    """展示这条拜访收到的经理点评（代表在这里看到上级反馈）。"""
    comments = db.list_visit_comments(visit_id)
    if not comments:
        return
    st.markdown("**经理点评**")
    for c in comments:
        role_text = "管理人员" if c.get("author_role") == "admin" else "地区经理"
        st.caption(
            f"{c.get('author') or '—'} · {role_text} · {(c.get('created_at') or '')[:16]}"
        )
        st.write(c.get("content") or "")


def _visit_history(customer: dict, key_prefix: str, readonly: bool = False):
    """列出某客户全部拜访记录：查看 / 显示原始记录 / 就地修改 / 删除。

    readonly=True（地区经理审阅视角）：只能看，不能改、不能删、不能改入库状态。
    """
    visits = db.list_visits(customer["id"], limit=500)
    if not visits:
        st.caption("暂无拜访记录。到「拜访复盘」做一次就会有。")
        return

    edit_key = f"{key_prefix}_editing"
    raw_key = f"{key_prefix}_show_raw"

    st.write(f"共 **{len(visits)}** 条记录（按时间倒序）。")
    for v in visits:
        vid = v["id"]
        kp = (v.get("key_points") or "").strip()
        summary = (kp[:28] + "…") if len(kp) > 28 else (kp or "无要点")
        title = f"{v.get('visit_date') or '未填日期'} ｜ {v.get('mode') or '未填方式'} ｜ {summary}"

        with st.expander(title, key=f"{key_prefix}_exp_{vid}"):
            editing = (not readonly) and st.session_state.get(edit_key) == vid
            if editing:
                _inline_edit_visit(v, key_prefix)
            else:
                _render_visit_detail(v, key_prefix)
                _render_visit_comments(vid)
                if not readonly:
                    visit_index_toggle(vid, key_prefix)

            st.divider()

            if editing:
                b1, b2, b3, b4, b5 = st.columns([1.2, 1, 1, 1.2, 1])
                if b1.button("📄 显示原始记录", key=f"{key_prefix}_rawbtn_{vid}"):
                    st.session_state[raw_key] = (
                        None if st.session_state.get(raw_key) == vid else vid
                    )
                if b2.button("💾 保存修改", type="primary", key=f"{key_prefix}_save_{vid}"):
                    _save_visit(v, key_prefix)
                if b3.button("取消", key=f"{key_prefix}_cancel_{vid}"):
                    _pop_later(f"{key_prefix}_ev{vid}")
                    st.session_state[edit_key] = None
                    st.rerun()
                cf = b4.checkbox("确认删除", key=f"{key_prefix}_delc_{vid}")
                if b5.button("🗑️ 删除", key=f"{key_prefix}_del_{vid}", disabled=not cf):
                    index_sync.delete_visit(vid)
                    st.session_state[raw_key] = None
                    st.session_state[edit_key] = None
                    _flash(f"已删除 {v.get('visit_date') or ''} 的拜访记录")
                    st.rerun()
            elif readonly:
                if st.button("📄 显示原始记录", key=f"{key_prefix}_rawbtn_{vid}"):
                    st.session_state[raw_key] = (
                        None if st.session_state.get(raw_key) == vid else vid
                    )
            else:
                b1, b2, b3, b4 = st.columns([1.2, 1, 1.2, 1])
                if b1.button("📄 显示原始记录", key=f"{key_prefix}_rawbtn_{vid}"):
                    st.session_state[raw_key] = (
                        None if st.session_state.get(raw_key) == vid else vid
                    )
                if b2.button("✏️ 修改", key=f"{key_prefix}_editbtn_{vid}"):
                    _pop_later(f"{key_prefix}_ev{vid}")
                    st.session_state[edit_key] = vid
                    st.rerun()
                cf = b3.checkbox("确认删除", key=f"{key_prefix}_delc_{vid}")
                if b4.button("🗑️ 删除", key=f"{key_prefix}_del_{vid}", disabled=not cf):
                    index_sync.delete_visit(vid)
                    st.session_state[raw_key] = None
                    st.session_state[edit_key] = None
                    _flash(f"已删除 {v.get('visit_date') or ''} 的拜访记录")
                    st.rerun()

            # --- 原始记录：原样显示，不做任何处理 ---
            if st.session_state.get(raw_key) == vid:
                st.markdown("**原始记录（原样显示）**")
                if v.get("raw_text"):
                    st.code(v["raw_text"], language=None)
                    st.download_button(
                        "⬇️ 下载原始记录",
                        data=v["raw_text"].encode("utf-8"),
                        file_name=f"{customer['name']}_{v.get('visit_date') or 'visit'}.txt",
                        mime="text/plain",
                        key=f"{key_prefix}_dl_{vid}",
                    )
                else:
                    st.caption("这条记录没有保存原始文本。")

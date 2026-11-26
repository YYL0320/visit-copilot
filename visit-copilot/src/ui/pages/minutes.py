"""拜访复盘：快速生成纪要并保存。"""
from __future__ import annotations

from datetime import date

import streamlit as st

from src import db, service

from src.ui import session
from src.ui.blocks.indexing import visit_index_toggle
from src.ui.blocks.recorder import live_recorder
from src.ui.blocks.todo import _render_todos
from src.ui.core import _MODES, _flash, _show_flash


def _minutes_form(customer: dict, key_prefix: str):
    """生成纪要表单：日期/方式 → 上传、粘贴或录音 → 生成并保存。"""
    # 录音面板「填入原始记录」后，先把文字写进输入框的会话值，
    # 再实例化 text_area（顺序反了 Streamlit 不允许改已渲染控件）。
    pref = st.session_state.pop(f"_asr_prefill_{key_prefix}", None)
    if pref is not None:
        st.session_state[f"{key_prefix}_raw"] = pref

    c1, c2 = st.columns(2)
    vdate = c1.date_input("拜访日期", value=date.today(), key=f"{key_prefix}_date")
    vmode = c2.selectbox("拜访方式", _MODES, key=f"{key_prefix}_mode")

    input_mode = st.pills(
        "录入方式",
        ["粘贴 / 上传文本", "实时录音"],
        default="粘贴 / 上传文本",
        key=f"{key_prefix}_input_mode",
        label_visibility="collapsed",
    )
    if input_mode == "实时录音":
        live_recorder(key_prefix)
        st.divider()

    up = st.file_uploader(
        "或上传记录文件（.txt / .md，上传后会自动填入下面的输入框）",
        type=["txt", "md", "markdown"],
        key=f"{key_prefix}_file",
    )
    # 上传后自动填入输入框；只在还没有输入内容时填，避免覆盖手改过的文字。
    # 这里用固定 key，避免「上传/移除文件」时两个不同 key 的 textarea
    # 快速切换触发前端 removeChild 渲染竞态。
    if up is not None:
        loaded = up.getvalue().decode("utf-8-sig", errors="ignore")
        st.session_state.setdefault(f"{key_prefix}_raw", loaded)
    raw_text = st.text_area("拜访原始记录", height=220, key=f"{key_prefix}_raw")
    if up is None:
        st.caption("没有现成记录？可以用上面的「实时录音」边说边转写，或粘贴/上传样例（`data/samples/`）。")

    if st.button(
        "📝 生成纪要并保存",
        type="primary",
        key=f"{key_prefix}_go",
        disabled=not raw_text.strip(),
    ):
        with st.spinner("正在生成纪要..."):
            result = service.generate_minutes(
                customer["id"],
                raw_text,
                visit_date=vdate.isoformat(),
                mode=vmode,
            )
        if "error" in result:
            st.error(result["error"])
        else:
            st.session_state[f"{key_prefix}_last"] = result
            _flash(f"纪要已生成并保存到「{customer['name']}」的档案")
            st.rerun()

    last = st.session_state.get(f"{key_prefix}_last")
    if last and last.get("customer_id") == customer["id"]:
        st.success(f"最近一次生成：已保存到「{customer['name']}」的档案")
        _render_minutes(last)
        st.info("已保存。到「客户档案 → 拜访历史」可查看、就地修改、勾选待办或删除。")


# ---------------- 拜访复盘 ----------------


def _render_minutes(result: dict):
    """渲染模型返回的纪要结构（待办可勾选，写回这条记录）。"""
    m = result["minutes"]
    vid = result.get("visit_id")

    st.subheader("沟通要点")
    for p in m.get("沟通要点", []) or []:
        st.markdown(f"- {p}")
    st.subheader("待办")
    v = db.get_visit(vid) if vid is not None else None
    if v:
        _render_todos(v, "mins")
    else:
        st.caption("无")
    st.subheader("下一步建议")
    for s in m.get("下一步建议", []) or []:
        st.markdown(f"- {s}")
    st.subheader("客户关注点")
    st.write("、".join(m.get("客户关注点", []) or []) or "—")
    if result.get("raw_text"):
        with st.expander("查看原始记录"):
            st.code(result["raw_text"], language=None)

    vid = result.get("visit_id")
    if vid:
        st.divider()
        visit_index_toggle(vid, "mins", show_hint=True)


def page_minutes():
    st.header("拜访复盘")
    _show_flash()

    customers = db.list_customers(session.scope_ids())
    if not customers:
        st.warning("请先到「客户档案」添加客户。")
        return

    names = {f"{c['name']}（{c.get('department') or '未填科室'}）": c for c in customers}
    sel_name = st.selectbox("选择客户", list(names.keys()), key="min_sel")
    customer = names[sel_name]

    st.caption(
        "粘贴、上传或直接录音，生成沟通要点、待办与下一步建议，并自动存入该客户档案。"
        "实时录音会在说话过程中分段出字，确认后再填入原始记录。"
    )

    _minutes_form(customer, "rv")

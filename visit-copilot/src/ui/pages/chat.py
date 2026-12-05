"""智能问答：Agent 对话与会话历史管理。"""
from __future__ import annotations

import json

import streamlit as st

from src import agent, auth, db, scope as vc_scope

from src.ui import session
from src.ui.core import _html

# 空对话时的示例问题：点一下直接问，比只给占位文字更容易被用起来
_CHAT_SUGGESTIONS = {
    "rep": [
        "我现在有几个客户？",
        "张医生有什么没完成的待办？",
        "拜访前需要准备哪些材料？",
        "客户说最近没时间，怎么应对？",
    ],
    "manager": [
        "团队这个月拜访情况怎么样？",
        "谁还有没完成的待办？",
        "哪些客户最近一个月没被拜访？",
        "拜访流程里对合规有什么要求？",
    ],
    "admin": [
        "全公司有多少位客户？",
        "哪些代表最近没有拜访记录？",
        "向量库里有哪些客户沟通模板？",
        "拜访记录里反复出现的客户异议是什么？",
    ],
}


def _chat_slim_trace(trace: list[dict]) -> list[dict]:
    """只留界面要展示的字段。工具返回的原文可能几千字，没必要长期存进数据库。"""
    return [
        {
            "step": t.get("step"),
            "tool": t.get("tool"),
            "args": t.get("args"),
            "summary": t.get("summary"),
        }
        for t in (trace or [])
    ]


def _render_trace(trace: list[dict]) -> None:
    """渲染 Agent 执行过程（折叠）。"""
    if not trace:
        return
    with st.expander(f"Agent 执行过程（{len(trace)} 步）", expanded=False):
        for t in trace:
            st.markdown(
                f"**{t.get('step')}. `{t.get('tool')}`**　"
                f"`{json.dumps(t.get('args') or {}, ensure_ascii=False)}`"
            )
            if t.get("summary"):
                st.caption(t["summary"])


def _chat_title_from(prompt: str) -> str:
    """用首个提问生成会话标题（折叠空白，截 24 字）。"""
    flat = " ".join(prompt.split())
    return (flat[:24] + "…") if len(flat) > 24 else flat or "新对话"


def _chat_session_list(sid: int | None, user_id: int | None) -> None:
    """左侧会话列表：新建 / 切换 / 删除（带确认）。"""
    if st.button("＋ 新对话", key="chat_new", type="primary", use_container_width=True):
        st.session_state["_chat_sid"] = None
        st.session_state.pop("_chat_pending_del", None)
        st.session_state["chat_history_open"] = False
        st.rerun()

    # 删除确认：先记下待删 id，再让用户点第二次，避免误触丢历史
    pending = st.session_state.get("_chat_pending_del")
    if pending:
        _p = db.get_chat_session(pending)
        st.warning(f"删除「{(_p or {}).get('title', '这个对话')}」？历史消息会一并删除且不可恢复。")
        _c1, _c2 = st.columns(2)
        if _c1.button("确认删除", key="chat_del_yes", type="primary", use_container_width=True):
            db.delete_chat_session(pending)
            if st.session_state.get("_chat_sid") == pending:
                st.session_state["_chat_sid"] = None
            st.session_state.pop("_chat_pending_del", None)
            st.rerun()
        if _c2.button("取消", key="chat_del_no", use_container_width=True):
            st.session_state.pop("_chat_pending_del", None)
            st.rerun()

    sessions = db.list_chat_sessions(limit=80, user_id=user_id)
    st.caption(f"历史对话 · {len(sessions)}")
    if not sessions:
        st.caption("还没有历史对话，问第一个问题就会自动存下来。")
        return

    for s in sessions:
        active = s["id"] == sid
        title = s["title"] or "新对话"
        if len(title) > 13:
            title = title[:13] + "…"
        _ct, _cd = st.columns([0.84, 0.16], gap="small")
        if _ct.button(
            ("▸ " if active else "") + title,
            key=f"chat_open_{s['id']}",
            type="primary" if active else "secondary",
            use_container_width=True,
            help=f"{s['msg_count']} 条消息 · 最近 {s['updated_at'][:16]}",
        ):
            st.session_state["_chat_sid"] = s["id"]
            st.session_state.pop("_chat_pending_del", None)
            st.session_state["chat_history_open"] = False
            st.rerun()
        if _cd.button("✕", key=f"chat_del_{s['id']}", use_container_width=True, help="删除这个对话"):
            st.session_state["_chat_pending_del"] = s["id"]
            st.rerun()


def _chat_empty_state() -> str | None:
    """空对话时的说明卡 + 示例问题，返回被点中的示例（没有则 None）。"""
    _html("""
        <div style="background:#fff;border:1px solid #e2e7ea;border-radius:10px;
                    padding:1.1rem 1.2rem;margin-bottom:1rem;
                    box-shadow:0 1px 2px rgba(28,42,50,.04),0 4px 16px rgba(28,42,50,.06)">
          <div style="font-size:1.02rem;font-weight:600;color:#1c2a32;margin-bottom:.35rem">问什么都可以</div>
          <div style="color:#4a5a63;font-size:.85rem;line-height:1.75">
            业务问题实时查数据库（客户档案 / 拜访历史 / 待办），资料问题检索向量库并标注出处。<br>
            支持连续追问：先问「张医生最近一次拜访聊了什么」，再接着问「他有什么没完成的待办」。
          </div>
        </div>
        """)
    picked = None
    _cols = st.columns(2)
    suggestions = _CHAT_SUGGESTIONS.get(session.role(), _CHAT_SUGGESTIONS["rep"])
    for i, q in enumerate(suggestions):
        if _cols[i % 2].button(q, key=f"chat_sug_{i}", use_container_width=True):
            picked = q
    return picked


def _chat_turn(sid: int | None, prompt: str, user_id: int | None) -> None:
    """执行一轮问答：落库用户消息 → 跑 Agent → 落库回答 → 刷新。"""
    prompt = (prompt or "").strip()
    if not prompt:
        return

    # 首次提问才建会话，这样连点几次「新对话」也不会留下空会话
    if not sid:
        sid = db.create_chat_session(_chat_title_from(prompt), user_id=user_id)
        st.session_state["_chat_sid"] = sid

    history = db.list_chat_messages(sid)  # 本轮之前的上下文
    db.add_chat_message(sid, "user", prompt)

    # 工具没有参数可以塞数据范围，用 contextvar 把当前账号的可见范围带进本轮 Agent
    vc_scope.set_owner_ids(session.scope_ids())
    # 经理只拿执行数据：工具不会把沟通要点 / 纪要正文交给模型
    vc_scope.set_can_read_content(session.can_read_visit_content())

    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        with st.spinner("正在查客户数据与向量库…"):
            try:
                answer, trace = agent.run_agent(
                    prompt, history=history, role=session.role()
                )
            except Exception as e:  # 兜底：任何异常都不该让整页崩掉
                answer, trace = f"回答生成失败：{type(e).__name__}: {e}", []
        if answer.startswith("（未配置") or answer.startswith("模型"):
            st.warning(answer)
        else:
            st.markdown(answer)
        _render_trace(trace)

    db.add_chat_message(
        sid,
        "assistant",
        answer,
        json.dumps(_chat_slim_trace(trace), ensure_ascii=False) if trace else None,
    )
    db.touch_chat_session(sid)
    st.rerun()


def _chat_main(sid: int | None, uid: int | None) -> None:
    """对话主体：历史消息 + 输入框。"""
    messages = db.list_chat_messages(sid) if sid else []
    picked = None
    if messages:
        for m in messages:
            if m["role"] == "user":
                with st.chat_message("user"):
                    st.markdown(m["content"])
            else:
                with st.chat_message("assistant"):
                    st.markdown(m["content"])
                    if m.get("trace"):
                        try:
                            _t = json.loads(m["trace"])
                        except (ValueError, TypeError):
                            _t = []
                        _render_trace(_t)
    else:
        picked = _chat_empty_state()

    # 放在列内 → Streamlit 渲染为 inline（贴在对话下方），不会跑到整页底部
    prompt = st.chat_input(
        "问点什么，例如：张医生最近一次拜访聊了什么",
        key="chat_input",
    )
    if not prompt and picked:
        prompt = picked
    if prompt:
        _chat_turn(sid, prompt, uid)


def page_chat():
    user = session.current_user() or {}
    uid = user.get("id")
    scope_text = auth.ROLES.get(session.role(), {}).get("scope", "本人客户")

    st.header("智能问答")
    st.caption(
        "用自然语言查客户数据（档案/拜访/待办）与向量库资料。"
        "回答会标注数据来源，历史对话自动保存，可随时切换或删除。"
        f"当前可见范围：{scope_text}。"
        + ("" if session.can_read_visit_content() else "经理账号只能查到拜访频次与档案，沟通内容不开放。")
    )

    sid = st.session_state.get("_chat_sid")
    if sid:
        sess = db.get_chat_session(sid)
        # 会话只对本人可见：别人的 / 已删除的都回到空对话
        if sess is None or sess.get("user_id") != uid:
            st.session_state.pop("_chat_sid", None)
            sid = None

    # 历史对话默认收起，只留一个入口按钮，避免长期占掉对话宽度
    show_history = st.session_state.get("chat_history_open", False)
    if st.button(
        "🕘  收起历史对话" if show_history else "🕘  查看历史对话",
        key="chat_toggle_history",
    ):
        st.session_state["chat_history_open"] = not show_history
        st.rerun()

    if show_history:
        col_list, col_chat = st.columns([1, 2.6], gap="large")
        with col_list:
            with st.container(key="chat_list"):
                _chat_session_list(sid, uid)
        with col_chat:
            _chat_main(sid, uid)
    else:
        _chat_main(sid, uid)

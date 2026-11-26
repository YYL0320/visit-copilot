"""当前登录用户：会话状态与数据范围。

所有页面都从这里取「我是谁、我能看哪些数据」，不在页面里各自判断角色，
避免某天新增一个页面忘了收口权限。
"""
from __future__ import annotations

import streamlit as st

from src import auth, db

_USER_KEY = "_user"
_SCOPE_KEY = "_scope_ids"


def current_user() -> dict | None:
    """当前登录账号（不含密码哈希），未登录返回 None。"""
    return st.session_state.get(_USER_KEY)


def is_logged_in() -> bool:
    return current_user() is not None


def sign_in(user: dict) -> None:
    """登录成功：写入会话并清掉上一次的范围缓存。"""
    st.session_state[_USER_KEY] = user
    st.session_state.pop(_SCOPE_KEY, None)


def sign_out() -> None:
    """退出登录：清空会话状态（含页面位置与编辑中的临时值）。"""
    st.session_state.clear()


def role() -> str:
    return (current_user() or {}).get("role", "")


def role_label() -> str:
    return auth.role_label(role())


def display_name() -> str:
    return (current_user() or {}).get("display_name", "")


def scope_ids() -> list[int] | None:
    """当前账号可见的代表 id：None 表示全公司。

    故意不做缓存：管理人员可能随时新增代表或调整归属，缓存范围会让经理
    在一段时间内看不到新下属（或看得到已经被调走的人）。这条查询走
    manager_id 索引，成本远低于一次页面渲染。
    """
    user = current_user()
    if not user:
        return []
    return auth.scope_for(user)


def invalidate_scope() -> None:
    """账号或团队变更后调用（保留位：范围不缓存，这里只清历史遗留的旧键）。"""
    st.session_state.pop(_SCOPE_KEY, None)


def validate_session() -> bool:
    """每次渲染前确认账号仍然有效：被停用 / 被删除的账号立即退出。

    顺便把姓名、角色、团队刷新成库里的最新值，改了团队不用重新登录。
    """
    user = current_user()
    if not user:
        return False
    fresh = db.get_user(user.get("id"))
    if not fresh or not fresh.get("active"):
        return False
    st.session_state[_USER_KEY] = {**user, **fresh}
    return True


def can_edit_business() -> bool:
    """能否增删改客户与拜访（地区经理为只读审阅视角）。"""
    return auth.can_edit_business(current_user())


def can_read_visit_content() -> bool:
    """能否看沟通内容（要点/待办/原始记录/纪要/简报）。经理只拿数量。"""
    return auth.can_read_visit_content(current_user())


def can_manage_users() -> bool:
    return role() == "admin"


def default_page() -> str:
    """每个角色登录后落在哪一页。"""
    return {"admin": "overview", "manager": "team"}.get(role(), "home")

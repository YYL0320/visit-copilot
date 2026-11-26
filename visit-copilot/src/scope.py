"""把「当前账号的数据范围」带进 Agent 工具调用。

为什么需要它：工具函数（tools.py）被模型按名字调用，没有参数可以塞范围；
如果让工具自己去读 Streamlit 会话，又把界面层耦合进了业务层。
用 contextvar 在调用线程内传递：chat 页在跑 Agent 前 set 一次，
同一次请求里的所有工具调用都能拿到同一份范围，且不同浏览器会话互不干扰。

约定：None = 不限（管理人员）；[] = 什么都看不到；[1,2] = 只看这些代表。
"""
from __future__ import annotations

import contextvars

_owner_ids: contextvars.ContextVar[tuple[int, ...] | None] = contextvars.ContextVar(
    "visit_copilot_owner_ids", default=None
)
# 本轮请求能否看到拜访的沟通内容。默认 True（脚本/评估不经过界面层）；
# 经理登录后由 chat 页置 False，工具就不会把纪要、沟通要点交给模型。
_read_content: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "visit_copilot_read_content", default=True
)


def set_owner_ids(ids) -> None:
    """设置本轮请求的可见代表 id（None 表示不限）。"""
    _owner_ids.set(None if ids is None else tuple(int(i) for i in ids))


def get_owner_ids() -> list[int] | None:
    """取本轮请求的可见代表 id。"""
    value = _owner_ids.get()
    return None if value is None else list(value)


def set_can_read_content(flag: bool) -> None:
    """设置本轮请求能否看到沟通内容（经理为 False）。"""
    _read_content.set(bool(flag))


def can_read_content() -> bool:
    """本轮请求能否看到拜访的沟通内容。"""
    return bool(_read_content.get())

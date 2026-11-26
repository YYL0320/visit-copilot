"""待办勾选组件：一条拜访记录的待办列表，勾选即写回数据库。"""
from __future__ import annotations

import streamlit as st

from src import db, todos

def _todo_extra(it: dict) -> str:
    return "，".join(x for x in (it.get("owner"), it.get("due")) if x)


def _render_todos(v: dict, key_prefix: str):
    """渲染一条拜访记录的待办列表：每条一个勾选框，勾上即完成并写回数据库。"""
    vid = v["id"]
    items = todos.parse(v.get("todos"))
    if not items:
        st.caption("无")
        return

    new_items: list[dict] = []
    changed = False
    for i, it in enumerate(items):
        extra = _todo_extra(it)
        label = f"{it['task']}（{extra}）" if extra else it["task"]
        checked = st.checkbox(label, value=it["done"], key=f"{key_prefix}_todo_{vid}_{i}")
        if checked != it["done"]:
            changed = True
        new_items.append({**it, "done": checked})

    if changed:
        db.update_visit(vid, todos=todos.dump(new_items))
        st.rerun()

    done = sum(1 for it in items if it["done"])
    if done:
        st.caption(f"已完成 {done}/{len(items)}")

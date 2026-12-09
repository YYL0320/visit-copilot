"""拜访简报组件：渲染、就地编辑、删除。

简报只在当前会话内存中临时保留，不写入 SQLite 与向量库；关闭应用后自动清除。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime

import streamlit as st

from src import db, service

from src.ui.core import _BRIEF_FIELDS, _flash, _grow, _pop_later

# 会话内的临时简报：{customer_id: [brief, ...]}，最新在前
_TEMP_BRIEFS = "temp_briefs"


def _temp_briefs(customer_id: int) -> list[dict]:
    """当前会话中该客户的临时简报列表（最新在前）。"""
    store = st.session_state.setdefault(_TEMP_BRIEFS, {})
    return store.setdefault(int(customer_id), [])


def temp_brief_count() -> int:
    """当前会话累计生成的简报数（首页指标用）。"""
    return sum(len(v) for v in st.session_state.get(_TEMP_BRIEFS, {}).values())


def _new_temp_brief(customer_id: int, data: dict) -> dict:
    """把模型结果包装成当前会话的临时简报，并放到列表最前。"""
    brief = {
        "id": uuid.uuid4().hex,
        "customer_id": customer_id,
        "content": json.dumps(data, ensure_ascii=False),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "updated_at": None,
    }
    _temp_briefs(customer_id).insert(0, brief)
    return brief


def _brief_data(brief: dict) -> dict:
    try:
        data = json.loads(brief.get("content") or "{}")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _render_brief_content(data: dict):
    st.markdown("**客户关注点**")
    st.write(data.get("客户关注点") or "—")
    st.markdown("**历史遗留问题**")
    st.write(data.get("历史遗留问题") or "—")
    st.markdown("**本次沟通目标**")
    st.write(data.get("本次沟通目标") or "—")
    st.markdown("**可引用资料要点**")
    points = data.get("可引用资料要点") or []
    if isinstance(points, str):
        points = [points]
    if points:
        for p in points:
            st.markdown(f"- {p}")
    else:
        st.caption("无")
    st.markdown("**禁忌提醒**")
    st.write(data.get("禁忌提醒") or "—")
    st.markdown("**建议开场**")
    st.info(data.get("建议开场") or "—")

    visits = data.get("_visits") or []
    if visits:
        st.caption(
            "参考记录："
            + "、".join(
                f"{x.get('visit_date') or '—'}（{x.get('mode') or '—'}）" for x in visits
            )
        )
    refs = data.get("_refs") or []
    if refs:
        st.caption(
            "参考资料：" + "、".join(f"{r.get('doc_name')} | {r.get('page')}" for r in refs)
        )


def _brief_edit_keys(key_prefix: str, bid: str) -> tuple[dict[str, str], str]:
    p = f"{key_prefix}_eb{bid}"
    return ({f: f"{p}_{i}" for i, f in enumerate(_BRIEF_FIELDS)}, f"{p}_points")


def _inline_edit_brief(brief: dict, key_prefix: str):
    """就地编辑简报：同样去掉输入框边框，直接在小节文字上改。"""
    bid = brief["id"]
    data = _brief_data(brief)
    field_keys, points_key = _brief_edit_keys(key_prefix, bid)
    points = data.get("可引用资料要点") or []
    if isinstance(points, str):
        points = [points]
    points_text = "\n".join(str(p) for p in points)

    with st.container(key=f"plainedit-brief-{bid}"):
        st.caption("⏺ 正在编辑（直接在下面的文字上改）")
        for f in _BRIEF_FIELDS:
            val = str(data.get(f) or "")
            st.markdown(f"**{f}**")
            st.text_area(
                f,
                value=val,
                height=_grow(val),
                key=field_keys[f],
                label_visibility="collapsed",
            )
        st.markdown("**可引用资料要点**（每行一条）")
        st.text_area(
            "可引用资料要点",
            value=points_text,
            height=_grow(points_text, min_h=64),
            key=points_key,
            label_visibility="collapsed",
        )


def _save_brief(brief: dict, key_prefix: str):
    bid = brief["id"]
    data = _brief_data(brief)
    field_keys, points_key = _brief_edit_keys(key_prefix, bid)

    new: dict = {}
    for f in _BRIEF_FIELDS:
        new[f] = (st.session_state.get(field_keys[f]) or "").strip()
    raw_points = st.session_state.get(points_key) or ""
    new["可引用资料要点"] = [
        ln.strip().lstrip("-•· ").strip() for ln in raw_points.splitlines() if ln.strip()
    ]
    if data.get("_refs"):
        new["_refs"] = data["_refs"]

    brief["content"] = json.dumps(new, ensure_ascii=False)
    brief["updated_at"] = datetime.now().isoformat(timespec="seconds")
    _pop_later(f"{key_prefix}_eb{bid}")
    st.session_state[f"{key_prefix}_editing"] = None
    _flash("已更新该简报")
    st.rerun()


def _history_options(customer_id: int) -> dict[str, int]:
    """把该客户的历史记录整理成「标签 → visit_id」的映射，供多选使用。"""
    options: dict[str, int] = {}
    for p in db.list_visits(customer_id, limit=200):
        kp = (p.get("key_points") or "").strip().replace("\n", " ")
        label = (
            f"{p.get('visit_date') or '未填日期'} ｜ "
            f"{(kp[:32] + '…') if len(kp) > 32 else (kp or '无要点')}"
        )
        uniq = label
        i = 2
        while uniq in options:
            uniq = f"{label}（{i}）"
            i += 1
        options[uniq] = p["id"]
    return options


def _brief_section(customer: dict, readonly: bool = False):
    """客户详情 → 拜访简报：选参考记录 + 生成 + 当前会话的简报列表（可改可删）。

    简报只临时保留在当前会话中，不写数据库、不进向量库，关闭应用即清除。
    readonly=True（地区经理审阅视角）：只展示本会话已有的简报，不提供生成入口。
    """
    key = "cbr"

    if readonly:
        st.caption("经理视角：简报只在生成它的当前会话中临时保留，关闭应用后自动清除。")
    else:
        options = _history_options(customer["id"])
        picked: list[str] = []
        if options:
            labels = list(options.keys())
            picked = st.multiselect(
                "根据哪几条拜访记录生成（可多选，默认最近 3 次）",
                labels,
                default=labels[:3],
                key=f"{key}_hist_{customer['id']}",
                help="勾选的记录会一起交给模型作为简报依据；一条都不选则使用最近 3 次。",
            )
        else:
            st.caption("该客户还没有拜访记录，简报只依据客户档案与知识库生成。")

        c1, c2 = st.columns([1, 3])
        if c1.button("✨ 生成拜访简报", type="primary", key=f"{key}_gen"):
            ids = [options[k] for k in picked] if options else []
            with st.spinner("正在生成简报..."):
                result = service.generate_brief(customer["id"], visit_ids=ids or None)
            if "error" in result:
                st.error(result["error"])
            else:
                brief = _new_temp_brief(customer["id"], result["brief"])
                st.session_state[f"{key}_expand"] = brief["id"]
                _flash(
                    "简报已生成（仅临时保留，关闭应用后自动清除）"
                    + (f"（参考了 {len(ids) or min(3, db.count_visits(customer['id']))} 条拜访记录）" if options else "")
                )
                st.rerun()
        c2.caption("简报只在本次会话临时保留，关闭应用后自动清除；展开后可原地修改或删除。")

    briefs = _temp_briefs(customer["id"])
    if not briefs:
        st.caption("暂无简报。")
        return

    st.write(f"共 **{len(briefs)}** 份简报（最新在前，仅当前会话有效）。")
    edit_key = f"{key}_editing"

    for b in briefs:
        bid = b["id"]
        data = _brief_data(b)
        goal = (data.get("本次沟通目标") or "").strip()
        summary = (goal[:24] + "…") if len(goal) > 24 else (goal or "无沟通目标")
        title = f"{(b.get('created_at') or '')[:16]} ｜ {summary}"

        with st.expander(
            title,
            expanded=st.session_state.get(f"{key}_expand") == bid,
            key=f"{key}_exp_{bid}",
        ):
            editing = st.session_state.get(edit_key) == bid
            if editing:
                _inline_edit_brief(b, key)
            else:
                _render_brief_content(data)
                if b.get("updated_at"):
                    st.caption(f"最后修改：{b['updated_at']}")

            st.divider()
            if readonly:
                continue
            b1, b2, b3, b4 = st.columns([1, 1, 1.2, 1])
            if editing:
                if b1.button("💾 保存修改", type="primary", key=f"{key}_save_{bid}"):
                    _save_brief(b, key)
                if b2.button("取消", key=f"{key}_cancel_{bid}"):
                    _pop_later(f"{key}_eb{bid}")
                    st.session_state[edit_key] = None
                    st.rerun()
            else:
                if b1.button("✏️ 修改", key=f"{key}_edit_{bid}"):
                    _pop_later(f"{key}_eb{bid}")
                    st.session_state[edit_key] = bid
                    st.rerun()
            cf = b3.checkbox("确认删除", key=f"{key}_delc_{bid}")
            if b4.button("🗑️ 删除", key=f"{key}_del_{bid}", disabled=not cf):
                briefs[:] = [x for x in briefs if x["id"] != bid]
                st.session_state[edit_key] = None
                _flash("已删除该简报")
                st.rerun()

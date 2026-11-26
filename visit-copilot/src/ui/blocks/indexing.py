"""入库开关：把一条拜访记录 / 一份拜访简报加入或移出向量库（语义检索）。

拜访复盘页（生成纪要后）、客户档案（拜访历史与简报里）共用同一套控件，
保证各处的状态、文案、失败提示完全一致。

「入库」= 切块 + 向量化 + 写入 Chroma；记录本身始终留在 SQLite 里，
移出只影响检索，不删数据。
"""
from __future__ import annotations

import streamlit as st

from src import service
from src.ui.core import _flash


def visit_index_toggle(visit_id: int, key_prefix: str, show_hint: bool = False) -> None:
    """渲染一条拜访记录的入库状态与开关。

    状态以 SQLite 分块为准（`index_sync.has_chunk`），不查向量库，零成本。
    """
    if not visit_id:
        return

    if service.is_visit_indexed(visit_id):
        st.caption("✓ 已加入向量库，问答时可被按客户召回")
        if st.button("移出向量库", key=f"{key_prefix}_idxoff_{visit_id}"):
            try:
                service.unindex_visit(visit_id)
            except Exception as e:
                st.error(f"移出失败：{e}")
                return
            _flash("已移出向量库（拜访记录本身保留）")
            st.rerun()
        return

    if show_hint:
        st.caption("确认内容无误后点下面按钮入库：之后提问时能按语义召回这段纪要。")
    if st.button(
        "✅ 加入向量库（语义检索）",
        key=f"{key_prefix}_idxon_{visit_id}",
    ):
        with st.spinner("正在向量化并写入索引..."):
            try:
                n = service.index_visit(visit_id)
            except Exception as e:
                st.error(f"入库失败：{e}")
                return
        if n:
            _flash(f"已入库 {n} 个分块")
            st.rerun()
        else:
            st.warning("记录不存在，无法入库。")


def brief_index_toggle(brief_id: int, key_prefix: str, show_hint: bool = False) -> None:
    """渲染一份拜访简报的入库状态与开关（逻辑同拜访纪要）。"""
    if not brief_id:
        return

    if service.is_brief_indexed(brief_id):
        st.caption("✓ 已加入向量库，问答时能按客户召回这份简报")
        if st.button("移出向量库", key=f"{key_prefix}_bidxoff_{brief_id}"):
            try:
                service.unindex_brief(brief_id)
            except Exception as e:
                st.error(f"移出失败：{e}")
                return
            _flash("已移出向量库（简报本身保留）")
            st.rerun()
        return

    if show_hint:
        st.caption("简报由模型生成，确认内容无误后点下面按钮入库。")
    if st.button(
        "✅ 加入向量库（语义检索）",
        key=f"{key_prefix}_bidxon_{brief_id}",
    ):
        with st.spinner("正在向量化并写入索引..."):
            try:
                n = service.index_brief(brief_id)
            except Exception as e:
                st.error(f"入库失败：{e}")
                return
        if n:
            _flash(f"已入库 {n} 个分块")
            st.rerun()
        else:
            st.warning("简报不存在，无法入库。")

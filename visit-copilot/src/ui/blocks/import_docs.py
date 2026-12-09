"""资料导入（原「知识库」页的能力，已并入「我的数据」）。

上传 .md / .txt / .pdf / .docx → 存到 `data/docs` → 按选择写入普通数据库或向量库。

为什么并到「我的数据」：代表的动作只有两个——「我有什么」和「把东西放进去」，
分成两页反而要来回跳。这里和「哪些记录已入库」放在一起，看得见、点得到。
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from src import ingest
from src.config import get_settings

# 上传区的提示前缀，避免与其它页面的 _flash 打架
_MSG_KEY = "_mydata_upload_msg"


def docs_dir() -> Path:
    d = get_settings().data_path / "docs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _show_upload_msg() -> None:
    """显示上一轮上传的结果（上传后 rerun 才刷新得到文件清单）。"""
    msg = st.session_state.pop(_MSG_KEY, None)
    if not msg:
        return
    ok, err = msg
    if ok:
        st.success("已导入：\n" + "\n".join(f"- {m}" for m in ok))
    if err:
        st.error("以下文件失败：\n" + "\n".join(f"- {m}" for m in err))


def upload_panel() -> None:
    """上传资料 → 按选择导入普通数据库或向量数据库。"""
    _show_upload_msg()
    target = docs_dir()

    st.caption(
        "支持 .md / .txt（.pdf / .docx 需另装依赖）。"
        "文件名含 faq / 模板 / 流程 / 竞品 / 培训 会自动识别类型。"
    )
    dest_kind = st.selectbox(
        "导入到",
        ["向量数据库", "普通数据库"],
        key="mydata_upload_target",
        help="向量数据库：分块写入普通库并生成向量，可被问答语义检索；"
        "普通数据库：只保存分块留档，不生成向量。",
    )
    files = st.file_uploader(
        "选择文件（可多选）",
        type=["md", "markdown", "txt", "pdf", "docx"],
        accept_multiple_files=True,
        key="mydata_upload",
    )
    if not (files and st.button("确认导入", type="primary", key="mydata_upload_go")):
        return

    ok: list[str] = []
    err: list[str] = []
    for f in files:
        # 只取文件名，防止上传名里带 ../ 把文件写到 docs 目录之外
        name = Path(f.name or "").name
        if not name:
            err.append(f"{f.name}：文件名无效")
            continue
        dest = target / name
        try:
            dest.write_bytes(f.getvalue())
            dt = ingest.infer_doc_type(name)
            if dest_kind == "向量数据库":
                n = ingest.ingest_file(dest, dt)
                ok.append(f"{name}：{n} 个分块（向量库 · 类型 {dt}）")
            else:
                n = ingest.ingest_file_to_db(dest, dt)
                ok.append(f"{name}：{n} 个分块（普通库 · 类型 {dt}）")
        except Exception as e:  # 单个文件失败不影响其余
            err.append(f"{name}：{e}")

    st.session_state[_MSG_KEY] = (ok, err)
    st.rerun()

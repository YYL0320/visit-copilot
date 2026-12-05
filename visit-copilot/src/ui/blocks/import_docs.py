"""资料导入与索引重建（原「知识库」页的能力，已并入「我的数据」）。

两件事：
1. 上传 .md / .txt / .pdf / .docx → 存到 `data/docs` → 切块向量化写入向量库；
2. 重建整个向量索引（换模型、换后端，或看到索引告警时用）。

为什么并到「我的数据」：代表的动作只有两个——「我有什么」和「把东西放进向量库」，
分成两页反而要来回跳。这里和「哪些记录已入库」放在一起，看得见、点得到。
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from src import index_sync, ingest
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
        st.success("已加入向量库：\n" + "\n".join(f"- {m}" for m in ok))
    if err:
        st.error("以下文件失败：\n" + "\n".join(f"- {m}" for m in err))


def upload_panel() -> None:
    """上传资料 → 入库。"""
    _show_upload_msg()
    target = docs_dir()

    st.caption(
        "支持 .md / .txt（.pdf / .docx 需另装依赖）。"
        "文件名含 faq / 模板 / 流程 / 竞品 / 培训 会自动识别类型。"
    )
    files = st.file_uploader(
        "选择文件（可多选）",
        type=["md", "markdown", "txt", "pdf", "docx"],
        accept_multiple_files=True,
        key="mydata_upload",
    )
    if not (files and st.button("上传并加入向量库", type="primary", key="mydata_upload_go")):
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
            n = ingest.ingest_file(dest, dt)
            ok.append(f"{name}：{n} 个分块（类型 {dt}）")
        except Exception as e:  # 单个文件失败不影响其余
            err.append(f"{name}：{e}")

    st.session_state[_MSG_KEY] = (ok, err)
    st.rerun()


def _backend_label(stored: str) -> str:
    """把指纹字符串翻成人话：bge:<model> / hash → 展示用标签。"""
    parts = (stored or "").split(":")
    backend = parts[0] if parts else ""
    if backend == "bge":
        model = parts[1].split("/")[-1] if len(parts) > 1 else "bge"
        return f"BGE 语义（{model}）"
    if backend == "hash":
        return "哈希向量"
    return "未建索引"


def rebuild_panel() -> None:
    """索引状态 + 重建按钮（含「bge 失败时拒绝覆盖」的保护）。"""
    info = index_sync.check()
    stored = info["stored"] or ""
    parts = stored.split(":")
    backend = parts[0] if parts else ""

    line = (
        f"向量索引：{_backend_label(stored)} · {info['collection'] or '-'}"
        f" · 索引 {info['chroma_count']} 条 / 全库分块 {info['db_chunks']} 条"
    )
    if info["status"] == "ok":
        st.caption(line)
    else:
        st.warning(info["message"])
        st.caption(line)

    if not st.button(
        "重建向量索引",
        key="mydata_rebuild",
        help="按当前模型重算全部分块的向量并重建向量库。换模型、换后端或看到上面告警时点这里。",
    ):
        return

    # 关键保护：现有索引由 bge 生成、而模型此刻加载失败（后端降级为 hash）时，
    # 重建会用哈希向量覆盖 bge 索引并把指纹改写成 hash —— bge 索引被真正毁掉，
    # 之后不再有任何告警。宁可拒绝，也不能静默覆盖。
    from src import embedding as _emb

    _emb.reset_bge()  # 之前失败过的话，给它一次重新尝试的机会
    current = _emb.embedding_backend()
    if backend == "bge" and current != "bge":
        st.error(
            "已中止重建：现有索引由 bge 生成，但当前模型加载失败"
            f"（后端已降级为 {current}）。此时重建会用哈希向量覆盖 bge 索引，"
            "语义检索将彻底失效。请先解决模型加载问题（重启应用）后重试。"
            f"\n\n失败原因：{_emb.bge_error() or '未知'}"
        )
        return

    with st.spinner("正在重建索引（首次会加载模型，约 20 秒）…"):
        try:
            n = ingest.rebuild_index()
        except Exception as e:
            st.error(f"重建失败：{e}")
            return
    st.success(f"重建完成：{n} 个分块，索引已就绪。")
    st.rerun()

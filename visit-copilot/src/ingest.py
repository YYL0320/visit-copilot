"""文档解析入库：文本类文档 → 分块 → 向量化 → 入库。

支持格式：
- Markdown / 纯文本（.md/.txt/.markdown）：直接读，按标题/段落分块
- PDF（.pdf）：可选，需安装 pypdf
- Word（.docx）：可选，需安装 python-docx

分块规则：按空行分段落，段落聚合到约 400 字一块、重叠 80 字；带标题路径作为 page 元数据。
每块携带 doc_name / doc_type / page 元数据，向量化后写入 chunk 表。

上下文注入：入库正文会拼上「【文档名 · 章节】」前缀（见 `_with_context`），
让分块脱离标题也能被读懂。前缀同时参与向量计算与生成，不改 page/doc_name 元数据。
存量分块需要补前缀时跑 `scripts/add_chunk_context.py`。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import db, index_sync, vector_store
from .config import get_settings
from .embedding import bge_available, embed_many, embedding_backend

# 分块参数
# 400 字而非 500：正文入库前还要拼「【文档 · 章节】」前缀（约 20~40 字），
# bge-small-zh 的 max_seq_length 是 512 token，中文约 1 token/字，
# 500 字 + 前缀会越过上限被模型静默截断，尾部内容等于没入索引。
_CHUNK_SIZE = 400   # 目标块大小（字符数）
_OVERLAP = 80       # 重叠字符数

# 直接按文本读的后缀
_TEXT_SUFFIXES = {".md", ".markdown", ".txt"}
# 目录扫描时接受的文件：文本 + `_extract_text` 能解析的二进制格式。
# 二者必须分开：此前扫描只认文本后缀，导致放进 data/docs 的 pdf/docx
# 永远不会被 `ingest_dir` 拾取（只能从界面上传）。
_SCAN_SUFFIXES = _TEXT_SUFFIXES | {".pdf", ".docx"}

# 文件名 -> 类型标签 的推断规则（按关键字匹配）
_TYPE_HINTS = [
    ("faq", "faq"),
    ("模板", "template"),
    ("template", "template"),
    ("流程", "policy"),
    ("政策", "policy"),
    ("policy", "policy"),
    ("竞品", "competitor"),
    ("competitor", "competitor"),
    ("培训", "training"),
    ("training", "training"),
]


def infer_doc_type(filename: str) -> str:
    """根据文件名推断文档类型标签，默认 other。"""
    lower = filename.lower()
    for kw, tag in _TYPE_HINTS:
        if kw in lower:
            return tag
    return "other"


def _read_text(path: Path) -> str:
    """读取文本文件。"""
    return path.read_text(encoding="utf-8", errors="ignore")


def _read_pdf(path: Path) -> str:
    """读取 PDF（需 pypdf）。"""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _read_docx(path: Path) -> str:
    """读取 Word（需 python-docx）。"""
    import docx

    d = docx.Document(str(path))
    return "\n\n".join(p.text for p in d.paragraphs)


def _extract_text(path: Path) -> str:
    """按扩展名分发读取。"""
    suffix = path.suffix.lower()
    if suffix in _TEXT_SUFFIXES:
        return _read_text(path)
    if suffix == ".pdf":
        return _read_pdf(path)
    if suffix == ".docx":
        return _read_docx(path)
    raise ValueError(f"不支持的文件格式: {suffix}")


def _split_markdown(text: str) -> list[tuple[str, str]]:
    """按 Markdown 标题切分，返回 [(标题路径, 内容)]。

    无标题的文本作为单段，标题路径为空。
    """
    lines = text.splitlines()
    sections: list[tuple[str, str]] = []
    cur_heading = ""
    cur_lines: list[str] = []

    for line in lines:
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            if cur_lines:
                sections.append((cur_heading, "\n".join(cur_lines).strip()))
            cur_heading = m.group(2).strip()
            cur_lines = []
        else:
            cur_lines.append(line)

    if cur_lines:
        sections.append((cur_heading, "\n".join(cur_lines).strip()))

    # 过滤空段
    return [(h, c) for h, c in sections if c.strip()]


def _chunk_text(text: str) -> list[str]:
    """把长文本按目标大小切块，带重叠。"""
    text = text.strip()
    if len(text) <= _CHUNK_SIZE:
        return [text]

    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + _CHUNK_SIZE, len(text))
        # 尽量在句末/换行处断开，避免截断
        if end < len(text):
            cut = max(text.rfind("。", start, end), text.rfind("\n", start, end))
            if cut > start + _CHUNK_SIZE // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        # 必须保证前进：末尾不足重叠长度时 end - _OVERLAP 会停在原地，
        # 循环会一直切同一段直到内存耗尽。
        start = max(end - _OVERLAP, start + 1)
    return [c for c in chunks if c]


def _split_faq(section_text: str) -> list[str]:
    """把 FAQ 章节按「数字. 问：… 答：…」逐条拆分，返回问答条目列表。"""
    # 匹配 "1. **问：xxx**\n   答：yyy" 形式
    items = re.split(r"(?m)^(?=\d+\.\s*\*\*问：)", section_text)
    return [it.strip() for it in items if it.strip()]


_FILE_SUFFIXES = (".md", ".markdown", ".txt", ".docx", ".doc", ".pdf")


def _display_name(doc_name: str) -> str:
    """去掉文档扩展名，得到适合写在正文里的名字。"""
    name = (doc_name or "").strip()
    low = name.lower()
    for suffix in _FILE_SUFFIXES:
        if low.endswith(suffix):
            return name[: -len(suffix)]
    return name


def _with_context(doc_name: str, page: str, content: str) -> str:
    """把「文档 · 章节」拼到分块正文前面，返回带上下文的文本。

    为什么必须这么做：
    分块是按 Markdown 标题切的，`page` 只是元数据，**不参与向量计算**。
    最短的块只有 20 字（如「- 本次沟通的主要议题与结论（分条列出）」），
    脱离标题就是一句无主语的残句——它在向量空间里表达不出
    「这是拜访记录模板的沟通要点」，块内指代（「该方法」「上述」）也无从解析。

    把出处写进正文，嵌入和生成两侧都能看到，且不增加任何 API 成本
    （doc_name 和 page 本来就在库里）。
    """
    body = (content or "").strip()
    if not body:
        return body
    name = _display_name(doc_name)
    if not name:
        return body
    section = (page or "").strip()
    label = name if (not section or section == doc_name) else f"{name} · {section}"
    prefix = f"【{label}】"
    # 幂等：已有同一前缀就不再叠加（重构文档与补存量的脚本都会走这里）
    if body.startswith(prefix):
        return body
    return prefix + body


def ingest_file(path: Path, doc_type: str = "other") -> int:
    """解析单个文档并入库，返回 chunk 数量。"""
    path = Path(path)
    text = _extract_text(path)
    doc_name = path.name

    # 先切块收集，再批量向量化（一次 encode 比逐块调用快得多）
    pieces: list[tuple[str, str]] = []  # [(page, content)]
    for heading, content in _split_markdown(text):
        page = heading or doc_name
        if doc_type == "faq":
            # FAQ 类文档按问答逐条分块，溯源更精确
            pieces += [(page, p) for p in _split_faq(content)]
        else:
            pieces += [(page, p) for p in _chunk_text(content)]

    # 空文件 / 扫描版 PDF 解析不出文字：宁可报错并保留原索引，也不能把旧块删空
    if not pieces:
        raise ValueError(
            "文档没有解析出任何文本（可能是空文件或扫描版 PDF），已保留原有索引"
        )

    # 向量空间保护：库里已有 bge 索引、但当前模型加载失败降级为 hash 时，
    # 写入会让两种向量混在一起。放在删除旧块之前，避免「删了又写不进去」。
    index_sync.ensure_write_signature()

    # 入库的正文统一带上「文档 · 章节」前缀，向量也按带前缀的文本计算，
    # 保证「向量表达的内容」与「喂给模型的内容」是同一份。
    texts = [_with_context(doc_name, page, piece) for page, piece in pieces]
    vecs = embed_many(texts)
    if len(vecs) != len(texts):
        raise RuntimeError(f"向量化结果数量不匹配：{len(vecs)} != {len(texts)}")

    # 新向量全部就绪后才重建：先清旧块（SQLite + Chroma 成对删除），再写新块
    index_sync.delete_document(doc_name)
    index_sync.add_chunks(
        [
            {
                "doc_name": doc_name,
                "doc_type": doc_type,
                "content": text,
                "page": page,
                "vec": vec,
            }
            for (page, _piece), text, vec in zip(pieces, texts, vecs)
        ]
    )
    _mark_index_meta()
    return len(pieces)


def ingest_file_to_db(path: Path, doc_type: str = "other") -> int:
    """只写入普通数据库（分块表），不生成向量、不写向量库。

    用于「导入到普通数据库」：内容可留档、可在资料清单里看到，
    但不参与向量语义检索（关键词检索仍可用）。
    """
    path = Path(path)
    text = _extract_text(path)
    doc_name = path.name

    pieces: list[tuple[str, str]] = []  # [(page, content)]
    for heading, content in _split_markdown(text):
        page = heading or doc_name
        if doc_type == "faq":
            pieces += [(page, p) for p in _split_faq(content)]
        else:
            pieces += [(page, p) for p in _chunk_text(content)]

    if not pieces:
        raise ValueError("文档没有解析出任何文本，已保留原有记录")

    texts = [_with_context(doc_name, page, piece) for page, piece in pieces]
    # 同名文档重新导入：连旧向量一起清掉，避免向量库里留下过期分块
    index_sync.delete_document(doc_name)
    for (page, _piece), content in zip(pieces, texts):
        db.add_chunk(doc_name, doc_type, content, page=page)
    return len(pieces)


def ingest_dir(dir_path: Path, doc_type: str | None = None) -> dict:
    """批量入库目录下全部支持的文件，返回 {文件名: chunk 数}。

    扫描后缀 = 文本格式 + pdf/docx（见 `_SCAN_SUFFIXES`）。
    doc_type 为 None 时按文件名自动推断；单个文件失败只记 -1，不动它已有的索引。
    """
    dir_path = Path(dir_path)
    result: dict[str, int] = {}
    for p in sorted(dir_path.iterdir()):
        if p.is_file() and p.suffix.lower() in _SCAN_SUFFIXES:
            if p.name == "README.md":
                continue  # README 是操作说明，不入库
            dt = doc_type or infer_doc_type(p.name)
            try:
                result[p.name] = ingest_file(p, dt)
            except Exception as e:  # 单个文件失败不阻断其余
                result[p.name] = -1
                print(f"  [警告] {p.name} 入库失败: {e}")
    return result


def _source_path(doc_name: str) -> Path | None:
    """在 data/docs 里找某文档的源文件（找不到返回 None）。"""
    path = get_settings().data_path / "docs" / doc_name
    return path if path.is_file() and path.suffix.lower() in _SCAN_SUFFIXES else None


def change_doc_type(doc_name: str, doc_type: str) -> int:
    """改一份已入库文档的类型，返回分块数。

    为什么不只改个字段：`doc_type == "faq"` 会走逐条问答切块（见 `ingest_file`），
    所以「改成 / 改自 faq」等于换了一套切块方式，只改元数据会让正文与类型对不上。
    源文件还在 data/docs 时直接重新解析入库（先算向量再删旧块，失败保留原索引）。
    源文件已不在时（如经 HTTP `/kb/ingest` 上传后临时文件被清理）只能改元数据，
    切块方式保持原样——要按新类型重切，需重新上传该文件。
    """
    doc_name = Path(doc_name).name
    src = _source_path(doc_name)
    if src is not None:
        return ingest_file(src, doc_type)
    return index_sync.update_doc_type(doc_name, doc_type)


def rebuild_index(reset_store: bool = True) -> int:
    """重建全部 chunk 的向量，并同步重建向量索引。

    顺序很重要：**先把所有向量算完，再清空索引，最后写入**，
    避免中途失败导致「旧索引已删、新向量没写」。
    bge 不可用时直接报错，拒绝把哈希向量写进 bge 索引。
    返回重建的分块数量。
    """
    chunks = db.all_chunks()
    if not chunks:
        return 0

    if embedding_backend() == "bge" and not bge_available():
        raise RuntimeError("bge 不可用，拒绝重建（否则会把哈希向量写入 bge 索引）")
    # auto 模式下 bge 加载失败时 embedding_backend() 会返回 hash——
    # 若不拦住，重建会静默把语义索引降级成哈希向量并改写指纹，之后不再有告警。
    stored = index_sync.stored_signature() or ""
    if stored.split(":", 1)[0] == "bge" and embedding_backend() != "bge":
        raise RuntimeError(
            "现有索引由 bge 生成，但当前 bge 不可用（已降级为哈希）。"
            "重建会用哈希向量覆盖语义索引，已拒绝；请先解决模型加载问题。"
        )

    vecs = embed_many([c["content"] for c in chunks])  # 失败则整个流程中止，旧数据不动

    if reset_store:
        vector_store.reset()

    rows = []
    for c, vec in zip(chunks, vecs):
        db.update_chunk_vec(c["id"], json.dumps(vec, ensure_ascii=False))
        rows.append(
            {
                "id": c["id"],
                "doc_name": c["doc_name"],
                "doc_type": c["doc_type"],
                "page": c["page"] or "",
                "content": c["content"],
                "vec": vec,
                "customer_id": c.get("customer_id"),
            }
        )

    vector_store.upsert(rows)
    _mark_index_meta()
    return len(rows)


def _mark_index_meta() -> None:
    """写入索引后端与指纹（唯一实现在 index_sync，避免两处逻辑漂移）。"""
    index_sync.mark_signature()


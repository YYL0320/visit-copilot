"""索引联动层：SQLite + Chroma 双写 / 双删的唯一入口。

为什么单独一层：
- `db.py` 保持纯 SQL，不产生「写数据库却顺带动了向量库」的隐式副作用；
- `vector_store.py` 保持纯向量，不 import db；
- 二者互不 import，联动逻辑收敛在这里，避免循环依赖。

一致性策略：**SQLite 先写成功，Chroma 再写**。Chroma 失败只记日志（索引可随时重建），
不阻断业务流程；检索时 `rag` 会对索引缺失的分块做暴力补扫兜底。
"""
from __future__ import annotations

import json
import logging

from . import db, todos, vector_store
from .embedding import (
    bge_error,
    embed_document,
    embedding_backend,
    embedding_signature,
    probe_backend,
)

logger = logging.getLogger(__name__)

# 索引指纹：记录当前索引里的向量是哪套模型生成的
SIG_KEY = "index_embedding_signature"
BACKEND_KEY = "index_embedding_backend"


def ensure_write_signature() -> None:
    """写入前的向量空间保护：已有索引与当前 embedding 不一致时拒绝写入。

    触发场景：
    - bge 加载失败，后端临时降级为 hash；
    - 换了 embedding 模型但还没重建索引。

    此时新分块会写成另一种向量，与库里旧块的向量混在同一索引里，余弦相似度
    会变成噪声且不报错。入库、画像/纪要/简报同步都必须先过这一关；
    `rebuild_index` 本身不调用它——重建正是用来迁移向量空间的。
    """
    stored = stored_signature()
    if int(db.chunk_stats().get("chunk_count") or 0) == 0:
        return
    if not stored:
        # 有分块却没有指纹：无法确认这些向量由哪个模型生成。
        # 直接放行会让新块的向量混进未知向量空间，且此后永远不会触发 mismatch。
        raise RuntimeError(
            "库里已有分块但没有向量指纹（旧数据），无法确认向量空间是否一致。"
            "请先重建一次向量索引，再继续写入。"
        )
    current = embedding_signature()
    if stored != current:
        raise RuntimeError(
            f"当前向量空间为「{current}」，但已有索引由「{stored}」生成。"
            "继续写入会混合两种向量、让检索失真，已拒绝本次写入；"
            "请先重建向量索引（或恢复原模型）后重试。"
        )


def _vec_json(vec: list[float]) -> str:
    return json.dumps(vec, ensure_ascii=False)


def _row(doc_id: int, doc_name: str, doc_type: str, content: str, page: str,
         vec: list[float], customer_id: int | None) -> dict:
    return {
        "id": doc_id,
        "doc_name": doc_name,
        "doc_type": doc_type,
        "page": page or "",
        "content": content,
        "vec": vec,
        "customer_id": customer_id,
    }


def add_chunk(
    doc_name: str,
    doc_type: str,
    content: str,
    page: str = "",
    vec: list[float] | None = None,
    customer_id: int | None = None,
) -> int:
    """写入一个分块（SQLite + Chroma），返回 chunk id。"""
    ensure_write_signature()
    if vec is None:
        vec = embed_document(content)
    doc_id = db.add_chunk(
        doc_name, doc_type, content, page=page, vec=_vec_json(vec), customer_id=customer_id
    )
    vector_store.upsert([_row(doc_id, doc_name, doc_type, content, page, vec, customer_id)])
    if not stored_signature():
        # 首次写入即固化向量空间指纹：此后只靠画像/纪要建索引的库也有保护。
        mark_signature()
    return doc_id


def add_chunks(items: list[dict]) -> list[int]:
    """批量写入分块，返回 id 列表。

    items 每项：{doc_name, doc_type, content, page?, vec?, customer_id?}
    """
    if not items:
        return []

    ensure_write_signature()
    ids: list[int] = []
    rows: list[dict] = []
    for it in items:
        vec = it.get("vec") or embed_document(it["content"])
        doc_id = db.add_chunk(
            it["doc_name"],
            it["doc_type"],
            it["content"],
            page=it.get("page") or "",
            vec=_vec_json(vec),
            customer_id=it.get("customer_id"),
        )
        ids.append(doc_id)
        rows.append(
            _row(
                doc_id,
                it["doc_name"],
                it["doc_type"],
                it["content"],
                it.get("page") or "",
                vec,
                it.get("customer_id"),
            )
        )

    vector_store.upsert(rows)
    if not stored_signature():
        mark_signature()
    return ids


def delete_document(doc_name: str) -> None:
    """按文档名成对删除（重建某文档 / 删拜访纪要分块）。"""
    vector_store.delete_doc(doc_name)
    db.delete_chunks(doc_name)


def delete_visit(visit_id: int) -> None:
    """删除某次拜访记录及其检索分块。"""
    delete_document(f"拜访纪要#{visit_id}")
    db.delete_visit(visit_id)


def delete_customer(customer_id: int) -> None:
    """删除某客户及其全部私有分块。"""
    vector_store.delete_customer(customer_id)
    db.delete_customer(customer_id)


def update_doc_type(doc_name: str, doc_type: str) -> int:
    """改某文档的类型标签（SQLite + Chroma 成对更新），返回分块数。

    只改元数据、不重算向量，所以不过 `ensure_write_signature()`——那层保护针对的是
    「写入另一种向量」，这里向量本身没动。会把切块方式也改掉的类型切换（如改成 faq）
    由 `ingest.change_doc_type` 直接整篇重建。
    """
    n = db.update_doc_type(doc_name, doc_type)
    vector_store.update_doc_type(doc_name, doc_type)
    return n


# ---------------- 客户私有分块：画像 / 拜访纪要 ----------------
#
# 命名约定（同一 doc_name 下可以有多个分块，按 doc_name 成对删除即可，无需前缀匹配）：
#   客户画像#<customer_id>   doc_type=customer_profile   单块，字段摘要
#   拜访纪要#<visit_id>      doc_type=visit_note         纪要摘要 1~N 块（page=摘要N）
#
# 拜访原始记录**不入库**：它是第一手口述，可能含未经确认的表述和客户隐私细节，
# 检索层只放已确认的结构化纪要（沟通要点 / 下一步建议 / 待办）。
# 要听原话时走 db.get_visit().raw_text，不做语义召回。
#
# 单块上限 400 字：bge-small-zh 的 max_seq_length=512 token，中文约 1 token/字，
# 超出的部分会被模型静默截断——宁可多切几块，也不要让尾巴悄悄丢掉。

_CHUNK_CHARS = 400
_CHUNK_OVERLAP = 60


def profile_doc_name(customer_id: int) -> str:
    return f"客户画像#{customer_id}"


def visit_doc_name(visit_id: int) -> str:
    return f"拜访纪要#{visit_id}"


def brief_doc_name(brief_id: int) -> str:
    return f"拜访简报#{brief_id}"


def has_chunk(doc_name: str) -> bool:
    """该 doc_name 是否已有分块（= 已加入检索）。以 SQLite 为准，O(1)。"""
    return db.has_chunks(doc_name)


def _split(text: str) -> list[str]:
    """按标点优先切块，块间留少量重叠，并去掉块首的残留标点。"""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= _CHUNK_CHARS:
        return [text]

    out: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + _CHUNK_CHARS, len(text))
        if end < len(text):
            cut = max(text.rfind("。", start, end), text.rfind("\n", start, end))
            if cut > start + _CHUNK_CHARS // 2:
                end = cut + 1
        piece = text[start:end].strip().lstrip("。，、；：\n ")
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        start = max(end - _CHUNK_OVERLAP, start + 1)
    return out


def _profile_text(c: dict) -> str:
    """客户档案 → 一段可被语义检索的画像文本（字段值仍以数据库为准）。"""
    who = "，".join(
        x for x in (c.get("title"), c.get("hospital"), c.get("department")) if x
    )
    parts = [f"客户画像：{c.get('name') or '未填姓名'}" + (f"，{who}" if who else "")]
    focus = (c.get("focus") or "").strip()
    if focus:
        parts.append("关注点：" + focus.replace(",", "、").replace("，", "、"))
    notes = (c.get("notes") or "").strip()
    if notes:
        parts.append("备注：" + notes)
    return "；".join(parts) + "（档案摘要，具体字段以客户档案为准）"


def _todos_text(raw) -> str:
    items = todos.parse(raw)
    return "；".join(
        f"{it['task']}" + (f"（{it['due']}）" if it.get("due") else "")
        for it in items
    )


def _visit_texts(v: dict, customer_name: str = "") -> list[tuple[str, str]]:
    """拜访记录 → [(page, content)]：只把纪要摘要切块，原始记录不入库。

    摘要由「客户·日期·方式 + 沟通要点 + 下一步建议 + 待办」拼成，本身也可能超 400 字，
    照切不误，否则尾部会被模型静默截断。

    客户名必须进正文：`page` 只是元数据，不参与向量计算。只写「拜访纪要：日期·方式」
    时，切出来的第二块以后既不知道是谁的拜访，也表达不出客户相关语义，
    搜「张三的待办」就召不回来。
    """
    name = (customer_name or "").strip() or "未填客户"
    date = v.get("visit_date") or "未填日期"
    head = f"拜访纪要：{name}·{date}·{v.get('mode') or '未填方式'}"
    body = []
    if (v.get("key_points") or "").strip():
        body.append("沟通要点：" + v["key_points"].strip())
    if (v.get("next_steps") or "").strip():
        body.append("下一步建议：" + v["next_steps"].strip())
    td = _todos_text(v.get("todos"))
    if td:
        body.append("待办：" + td)

    summary = head + "。" + "。".join(b.rstrip("。；; ") for b in body)
    pieces = _split(summary)
    if len(pieces) <= 1:
        return [("摘要1", pieces[0])] if pieces else []
    # 多块时，除首块外补简短出处，保证每块单独被检索到时都知道是谁的拜访
    label = f"【拜访纪要·{name}·{date}】"
    return [
        (f"摘要{i}", piece if i == 1 else label + piece)
        for i, piece in enumerate(pieces, 1)
    ]


def sync_customer_profile(customer: dict) -> int:
    """重建某客户的画像分块（删旧写新），返回写入块数。"""
    ensure_write_signature()
    cid = int(customer["id"])
    doc = profile_doc_name(cid)
    delete_document(doc)
    return len(
        add_chunks(
            [
                {
                    "doc_name": doc,
                    "doc_type": "customer_profile",
                    "content": _profile_text(customer),
                    "page": "画像",
                    "customer_id": cid,
                }
            ]
        )
    )


def sync_visit_notes(visit: dict) -> int:
    """重建某条拜访记录的纪要分块（删旧写新），返回写入块数。"""
    ensure_write_signature()
    vid = int(visit["id"])
    cid = int(visit["customer_id"])
    doc = visit_doc_name(vid)
    # 调用方可能已经带好客户名（避免重复查库），没有就按 id 取
    name = (visit.get("customer_name") or "").strip()
    if not name:
        name = ((db.get_customer(cid) or {}).get("name") or "").strip()
    delete_document(doc)
    return len(
        add_chunks(
            [
                {
                    "doc_name": doc,
                    "doc_type": "visit_note",
                    "content": text,
                    "page": page,
                    "customer_id": cid,
                }
                for page, text in _visit_texts(visit, name)
            ]
        )
    )


def delete_visit_notes(visit_id: int) -> None:
    """把某条拜访记录移出检索（记录本身保留）。"""
    delete_document(visit_doc_name(visit_id))


def _brief_texts(brief: dict) -> list[tuple[str, str]]:
    """拜访简报 → [(page, content)]：一个字段一段，超长的字段再照切。

    简报是给下一次拜访准备的话术，问答里最常被问到的就是
    「上次给这个客户准备了什么」——所以每个字段都保留字段名，
    切块后仍读得出出处。逐字段切（而不是整篇拼起来再切）是为了
    避免出现「场：李医生您好…」这种把「建议开场」拦腰截断的残句。
    """
    raw = (brief.get("content") or "").strip()
    if not raw:
        return []

    head = "拜访简报：" + (brief.get("customer_name") or "客户")
    created = str(brief.get("created_at") or "")[:10]
    if created:
        head += f"·{created}"

    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        data = None

    pieces: list[tuple[str, str]] = []
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).startswith("_"):
                continue
            if isinstance(value, list):
                text = "；".join(str(x).strip() for x in value if str(x).strip())
            elif isinstance(value, dict):
                text = "；".join(
                    f"{k}：{v}" for k, v in value.items() if str(v).strip()
                )
            else:
                text = str(value).strip()
            if not text:
                continue
            chunks = _split(text)
            for i, piece in enumerate(chunks, 1):
                page = key if len(chunks) == 1 else f"{key}{i}"
                body = f"{key}：{piece}"
                if not pieces:
                    body = head + "。" + body
                pieces.append((page, body))

    if pieces:
        return pieces

    # 不是合法 JSON（手改坏了）：整段照切，至少还能被检索到
    return [(f"摘要{i}", piece) for i, piece in enumerate(_split(head + "。" + raw), 1)]


def sync_brief_notes(brief: dict) -> int:
    """重建某份拜访简报的分块（删旧写新），返回写入块数。"""
    ensure_write_signature()
    bid = int(brief["id"])
    cid = int(brief["customer_id"])
    doc = brief_doc_name(bid)
    delete_document(doc)
    return len(
        add_chunks(
            [
                {
                    "doc_name": doc,
                    "doc_type": "brief",
                    "content": text,
                    "page": page,
                    "customer_id": cid,
                }
                for page, text in _brief_texts(brief)
            ]
        )
    )


def delete_brief_notes(brief_id: int) -> None:
    """把某份拜访简报移出检索（简报本身保留）。"""
    delete_document(brief_doc_name(brief_id))


# ---------------- 索引一致性 ----------------


def mark_signature() -> None:
    """把当前 embedding 后端的指纹写进 setting，供后续校验。"""
    db.set_setting(SIG_KEY, embedding_signature())
    db.set_setting(BACKEND_KEY, embedding_backend())
    db.set_setting("index_vector_backend", vector_store.backend_name())
    if vector_store.available():
        db.set_setting("index_collection", vector_store.collection_name())


def stored_signature() -> str | None:
    return db.get_setting(SIG_KEY)


def vector_space_ok() -> bool:
    """当前查询向量与库里的文档向量是否同一空间。

    这是本项目最隐蔽的坑：hash 与 bge 都输出 512 维，余弦计算不会报错，
    但相似度是纯噪声。宁可退化成纯 BM25（结果还准），也不能让它静默污染排序。
    """
    stored = stored_signature()
    if not stored:
        return True  # 历史数据没有指纹，先按当前后端处理，由 check() 提示重建
    return stored == embedding_signature()


def check(light: bool = False) -> dict:
    """索引一致性自检，返回 {status, ...}。

    status：
    - empty    ：库中没有分块，无需索引
    - unbuilt  ：有分块但没记录指纹（老数据 / 从未建过索引）
    - mismatch ：指纹与当前后端不一致，向量召回不可用，必须重建
    - lag      ：指纹一致但 Chroma 条数少于分块数，索引滞后
    - ok       ：一致

    light=True 时不加载模型（用本地缓存文件判断后端），供界面低成本展示。
    """
    stats = db.chunk_stats()
    db_chunks = int(stats.get("chunk_count") or 0)
    stored = stored_signature()
    # 轻量模式只比后端名（不加载模型）；完整模式比「后端+模型+维度」全指纹。
    # 关键：若本进程已尝试加载并失败（bge_error 非空），实际后端就是 hash；
    # 此时 probe_backend() 仍会因「缓存目录存在」返回 bge，导致误判为一致，
    # 于是绕过 mismatch 分支、继续往下查 Chroma（查到的是空的 hash 集合），
    # 最终报「向量库为空」——把真正的根因（模型加载失败）盖住了。
    # 取 bge_error() 是零成本的（纯读全局变量），所以这里优先用它。
    if light:
        cur = "hash" if bge_error() else probe_backend()
    else:
        cur = embedding_signature()

    info: dict = {
        "status": "ok",
        "db_chunks": db_chunks,
        "stored": stored,
        "current": cur,
        "collection": db.get_setting("index_collection") or "",
        "chroma_count": None,
        "message": "",
    }
    if db_chunks == 0:
        info["status"] = "empty"
        info["message"] = "知识库为空，无需索引。"
        return info

    if not stored:
        info["status"] = "unbuilt"
        info["message"] = "分块没有索引指纹（老数据），建议重建一次索引。"
    else:
        stored_backend = stored.split(":", 1)[0]
        cur_backend = cur.split(":", 1)[0] if not light else cur
        if stored_backend != cur_backend:
            info["status"] = "mismatch"
            info["message"] = (
                f"索引由「{stored_backend}」生成，当前后端是「{cur_backend}」——"
                "两者向量空间不同，余弦相似度无意义，已停用向量召回（降级为 BM25）。"
            )
            err = bge_error() if cur_backend == "hash" else None
            if err:
                # 模型加载失败时重建也救不回来，必须先把模型弄好
                info["message"] += f"原因是模型加载失败，请先重启应用重试（重建索引无效）：{err}"
            else:
                info["message"] += "请重建索引。"
        elif not light and stored != cur:
            info["status"] = "mismatch"
            info["message"] = f"索引指纹与当前模型不一致（{stored} ≠ {cur}），请重建索引。"
        elif vector_store.available():
            try:
                info["chroma_count"] = vector_store._collection(  # noqa: SLF001
                    vector_store.collection_name()
                ).count()
            except Exception as e:
                info["chroma_count"] = 0
                info["message"] = f"读取向量库失败：{e}"
            if info["chroma_count"] == 0:
                info["status"] = "lag"
                info["message"] = "向量库为空（Chroma 集合无数据），向量召回降级为暴力扫描。建议重建索引。"
            elif info["chroma_count"] < db_chunks:
                info["status"] = "lag"
                info["message"] = (
                    f"向量库 {info['chroma_count']} 条 < 分块 {db_chunks} 条，索引滞后，"
                    "缺失部分会暴力补扫。建议重建索引。"
                )

    if info["status"] == "ok" and not info["message"]:
        info["message"] = "索引一致。"
    return info


"""ChromaDB 向量索引封装。

设计原则：
- **SQLite 是唯一真相源**，Chroma 只是可重建的索引；写失败只记日志，不影响业务。
- 所有 chromadb 导入都是惰性的，没装也不会影响项目启动。
- 由配置 `VECTOR_BACKEND` 控制：auto（有 chromadb 就用）/ chroma（强制）/ brute（关闭）。
- 显式传向量（`embeddings=` / `query_embeddings=`），并设 `embedding_function=None`，
  避免 Chroma 自动下载它自带的 ONNX MiniLM 模型。

隔离方案：
Chroma 的 metadata 不支持 NULL，公共分块（知识库文档）用 `PUBLIC_CUSTOMER_ID = -1` 作哨兵，
同时写入 `scope = public|private` 便于过滤。
"""
from __future__ import annotations

import logging
from functools import lru_cache

from .config import get_settings
from .embedding import embedding_backend, embedding_dim

logger = logging.getLogger(__name__)

PUBLIC = "public"
PRIVATE = "private"
PUBLIC_CUSTOMER_ID = -1  # 公共分块哨兵值（Chroma metadata 不支持 None）

_available: bool | None = None


# ---------------- 后端探测 ----------------


def _mode() -> str:
    mode = (get_settings().vector_backend or "auto").strip().lower()
    return mode if mode in ("auto", "chroma", "brute") else "auto"


def _import_ok() -> bool:
    try:
        import chromadb  # noqa: F401

        return True
    except Exception as e:  # 未安装 / 平台不兼容
        logger.info("chromadb 不可用，向量检索回退暴力扫描: %s", e)
        return False


def available() -> bool:
    """Chroma 索引是否可用（结果缓存；brute 模式下恒为 False）。"""
    global _available
    mode = _mode()
    if mode == "brute":
        return False
    if _available is None:
        _available = _import_ok()
    return _available


def backend_name() -> str:
    return "chroma" if available() else "brute"


def collection_name() -> str:
    """集合名带 embedding 后端与维度，实现命名隔离（hash 与 bge 都是 512 维，维度校验拦不住）。"""
    s = get_settings()
    if s.chroma_collection:
        return s.chroma_collection
    return f"chunks_{embedding_backend()}_{embedding_dim()}_v1"


# ---------------- 客户端与集合 ----------------


@lru_cache(maxsize=1)
def _client():
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    path = get_settings().chroma_dir
    path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(path),
        settings=ChromaSettings(anonymized_telemetry=False),
    )


@lru_cache(maxsize=4)
def _collection(name: str):
    """获取或创建集合。

    `embedding_function=None` 是硬性要求：否则 Chroma 会使用自带 ONNX MiniLM，
    首次调用时下载约 80MB 模型，且与我们的 bge 向量维度/语义都不一致。
    """
    client = _client()
    try:
        return client.get_or_create_collection(
            name=name,
            embedding_function=None,
            metadata={"hnsw:space": "cosine"},
        )
    except Exception:
        # 某些版本不接受 embedding_function=None，退回默认签名（仍显式传向量）
        return client.get_or_create_collection(name=name)


def _meta(row: dict) -> dict:
    cid = row.get("customer_id")
    return {
        "doc_name": row["doc_name"],
        "doc_type": row["doc_type"],
        "page": row.get("page") or "",
        "scope": PUBLIC if cid is None else PRIVATE,
        "customer_id": PUBLIC_CUSTOMER_ID if cid is None else int(cid),
    }


def _where(doc_type: str | None = None, customer_id: int | None = None) -> dict | None:
    """构造 metadata 过滤条件。

    - customer_id 为 None：只查公共分块（知识库问答，收紧后不再跨客户）
    - customer_id 有值：该客户私有分块 + 公共分块
    """
    if customer_id is None:
        conds: list[dict] = [{"scope": {"$eq": PUBLIC}}]
    else:
        conds = [
            {
                "$or": [
                    {"scope": {"$eq": PUBLIC}},
                    {"customer_id": {"$eq": int(customer_id)}},
                ]
            }
        ]
    if doc_type:
        conds.append({"doc_type": {"$eq": doc_type}})
    return conds[0] if len(conds) == 1 else {"$and": conds}


# ---------------- 写 ----------------


def upsert(rows: list[dict]) -> int:
    """批量写入/更新向量。rows 每项需含 id / vec(list) / doc_name / doc_type / content / page / customer_id。"""
    if not rows or not available():
        return 0
    try:
        col = _collection(collection_name())
        col.upsert(
            ids=[str(r["id"]) for r in rows],
            embeddings=[r["vec"] for r in rows],
            documents=[r.get("content") or "" for r in rows],
            metadatas=[_meta(r) for r in rows],
        )
        return len(rows)
    except Exception as e:
        logger.warning("Chroma 写入失败 %d 条（SQLite 已写入，索引待重建）: %s", len(rows), e)
        return 0


def _delete_where(where: dict) -> int:
    try:
        col = _collection(collection_name())
        found = col.get(where=where, include=[])
        ids = found.get("ids") or []
        if ids:
            col.delete(ids=ids)
        return len(ids)
    except Exception as e:
        logger.warning("Chroma 删除失败 %s: %s", where, e)
        return 0


def delete_doc(doc_name: str) -> int:
    """按文档名删除（重建某文档 / 删拜访纪要分块时用）。"""
    if not available():
        return 0
    return _delete_where({"doc_name": {"$eq": doc_name}})


def delete_ids(ids: list[int]) -> int:
    if not ids or not available():
        return 0
    try:
        _collection(collection_name()).delete(ids=[str(i) for i in ids])
        return len(ids)
    except Exception as e:
        logger.warning("Chroma 按 id 删除失败: %s", e)
        return 0


def delete_customer(customer_id: int) -> int:
    """删除某客户自己的全部分块（公共分块不动）。"""
    if not available():
        return 0
    return _delete_where({"customer_id": {"$eq": int(customer_id)}})


def update_doc_type(doc_name: str, doc_type: str) -> int:
    """改某文档全部分块的 metadata.doc_type（向量不变），返回更新条数。

    过滤走的是 Chroma metadata，只改 SQLite 会让「按类型检索」两边不一致，
    所以这里成对更新；失败时只记日志，SQLite 已是真相源，重建索引即可修正。
    """
    if not available():
        return 0
    try:
        col = _collection(collection_name())
        found = col.get(where={"doc_name": {"$eq": doc_name}}, include=["metadatas"])
        ids = found.get("ids") or []
        if not ids:
            return 0
        metas = [
            {**(m or {}), "doc_type": doc_type} for m in (found.get("metadatas") or [])
        ]
        col.update(ids=ids, metadatas=metas)
        return len(ids)
    except Exception as e:
        logger.warning("Chroma 更新 doc_type 失败（SQLite 已改，索引待重建）: %s", e)
        return 0


def reset() -> None:
    """清空当前集合并重建（重建索引用）。"""
    if not available():
        return
    name = collection_name()
    try:
        _client().delete_collection(name)
    except Exception:
        pass  # 集合本来不存在
    _collection.cache_clear()  # 关键：否则拿到已删除的句柄
    try:
        _collection(name)
    except Exception as e:
        logger.warning("重建集合失败: %s", e)


# ---------------- 读 ----------------


def query(
    qv: list[float],
    top: int,
    doc_type: str | None = None,
    customer_id: int | None = None,
) -> list[tuple[int, float]]:
    """向量检索，返回 [(chunk_id, similarity)]，相似度降序。失败返回空列表由上层降级。"""
    if not qv or not available():
        return []
    try:
        col = _collection(collection_name())
        total = col.count()
        if total == 0:
            return []
        n = max(1, min(int(top), total))
        res = col.query(
            query_embeddings=[qv],
            n_results=n,
            where=_where(doc_type, customer_id),
            include=["distances"],
        )
        ids = (res.get("ids") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        return [(int(i), 1.0 - float(d)) for i, d in zip(ids, dists)]
    except Exception as e:
        logger.warning("Chroma 查询失败，本次回退暴力扫描: %s", e)
        return []


def health() -> dict:
    """索引健康信息（供界面展示与迁移核对）。"""
    info: dict = {
        "backend": backend_name(),
        "collection": "",
        "count": 0,
        "embedding": embedding_backend(),
    }
    if not available():
        return info
    try:
        name = collection_name()
        info["collection"] = name
        info["count"] = _collection(name).count()
    except Exception as e:
        info["error"] = str(e)
    return info

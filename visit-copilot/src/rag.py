"""混合检索：向量 + BM25，RRF 融合。

实现：
- 向量召回：优先走 ChromaDB 索引（ANN）；不可用时回退纯 Python 暴力余弦
- BM25 关键词检索：纯 Python 实现，取 top-8
- RRF（倒数排名融合）合并取候选，再交 rerank 精排
- 支持按 doc_type 过滤、按客户隔离
- 返回结果携带 doc_name / page / doc_type / content 以便溯源
"""
from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from functools import lru_cache

from . import db, index_sync, telemetry, vector_store
from .embedding import embed_query, embedding_signature
from .rerank import rerank

logger = logging.getLogger(__name__)

# 不装 jieba 时的退化切分：中文单字 + 英文/数字整词
_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-zA-Z0-9]+")
_WORDY_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")

# 领域词典：默认词典会把这类术语切碎，BM25 的 IDF 也随之被稀释。
# 这里只影响分词边界（不改语义），用 add_word 注册，权重取默认值。
_DOMAIN_WORDS = (
    "合规红线",
    "异议处理",
    "拜访前准备",
    "拜访后复盘",
    "沟通要点",
    "客户关注点",
    "下一步建议",
    "遗留问题",
    "话术要点",
    "学术推广",
    "科室会",
    "适应症",
    "脱敏",
    "病历号",
    "住院号",
    "竞品",
    "资料管理",
    "版本管理",
)

_jieba = None
_jieba_ready = False

# 检索参数
_VEC_TOP = 8
_BM25_TOP = 8
_RRF_K = 60  # RRF 常数


def _load_jieba():
    """惰性加载 jieba 并注册领域词；未安装时返回 None（退回单字切分）。

    惰性有两个原因：模块导入时不拖慢启动（jieba 首次要建前缀词典，约 0.5 秒），
    且可选依赖缺失时整个检索流程仍能跑——只是术语召回弱一些。
    """
    global _jieba, _jieba_ready
    if _jieba_ready:
        return _jieba
    try:
        import jieba as _jb

        _jb.setLogLevel(logging.WARNING)  # 否则每次初始化都往 stderr 打「Building prefix dict」
        for word in _DOMAIN_WORDS:
            _jb.add_word(word)
        _jieba = _jb
    except Exception as e:  # 未安装 / 词典加载失败
        logger.info("jieba 不可用，BM25 退回单字切分: %s", e)
        _jieba = None
    _jieba_ready = True
    return _jieba


@lru_cache(maxsize=4096)
def _tokenize(text: str) -> tuple[str, ...]:
    """BM25 分词：中文按词（jieba 搜索模式），英文/数字按整词。

    - 搜「合规红线」时，单字切分只能匹配「合/规/红/线」四个低 IDF 字，
      谁提到「规」都可能被召回；按词切分后 idf 才有区分度。
    - cut_for_search 会同时给出长词与子词（「合规红线」→ 合规/红线/合规红线），
      术语被切得太粗时仍有细粒度命中，召回更稳。
    - 结果缓存：同一批分块会被反复检索，重复分词纯属浪费。
    """
    text = (text or "").lower()
    jb = _load_jieba()
    if jb is None:
        return tuple(_TOKEN_RE.findall(text))
    return tuple(t for t in jb.cut_for_search(text) if _WORDY_RE.search(t))


# ---- 向量检索 ----


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def _vector_search(qv: list[float], chunks: list[dict], top: int) -> list[tuple[int, float]]:
    """按已算好的查询向量检索，返回 [(chunk_index, score)]，按相似度降序。"""
    scored = []
    for i, c in enumerate(chunks):
        try:
            cv = json.loads(c["vec"]) if c.get("vec") else []
        except (json.JSONDecodeError, TypeError):
            cv = []
        scored.append((i, _cosine(qv, cv)))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top]


# ---- BM25 ----


def _bm25_search(query: str, chunks: list[dict], top: int) -> list[tuple[int, float]]:
    """BM25 关键词检索，返回 [(chunk_index, score)]。"""
    q_tokens = _tokenize(query)
    if not q_tokens:
        return []

    doc_tokens = [_tokenize(c["content"]) for c in chunks]
    doc_len = [len(t) for t in doc_tokens]
    avg_len = sum(doc_len) / len(doc_len) if doc_len else 1.0
    n = len(chunks)

    # 文档频率
    df: Counter = Counter()
    for toks in doc_tokens:
        df.update(set(toks))

    k1, b = 1.5, 0.75
    scores = []
    for i, toks in enumerate(doc_tokens):
        tf: Counter = Counter(toks)
        score = 0.0
        for term in set(q_tokens):
            if term not in tf:
                continue
            f = tf[term]
            idf = math.log((n - df[term] + 0.5) / (df[term] + 0.5) + 1.0)
            denom = f + k1 * (1 - b + b * doc_len[i] / avg_len)
            score += idf * (f * (k1 + 1)) / denom
        # 只保留真正命中的块：0 分说明查询词一个都没出现。若把 0 分块也交给
        # RRF，它们会白拿排名加分，把向量召回的好结果挤出候选集。
        if score > 0:
            scores.append((i, score))

    scores.sort(key=lambda x: x[1], reverse=True)
    return scores[:top]


# ---- RRF 融合 ----


def _rrf_merge(ranked_lists: list[list[tuple[int, float]]], top: int) -> list[int]:
    """多路排序结果 RRF 融合，返回 chunk 索引列表（按融合分降序）。"""
    rrf: dict[int, float] = {}
    for ranked in ranked_lists:
        for rank, (idx, _score) in enumerate(ranked):
            rrf[idx] = rrf.get(idx, 0.0) + 1.0 / (_RRF_K + rank + 1)
    ordered = sorted(rrf.items(), key=lambda x: x[1], reverse=True)
    return [idx for idx, _ in ordered[:top]]


# ---- 对外入口 ----


def _load_chunks(doc_type: str | None, customer_id: int | None) -> list[dict]:
    """加载本次检索的候选分块（SQLite 侧，已按范围过滤）。

    - customer_id 为 None：**只取公共分块**（知识库问答）。此前会先把所有客户的
      私有纪要读进内存再筛掉，既慢又没必要。
    - customer_id 有值：该客户私有分块 + 公共分块。

    向量索引可用时不再读取 `vec` 列（体积最大）；只有索引滞后、需要暴力补扫
    的少数块才用 `db.chunk_vecs()` 按需取。
    """
    use_store = vector_store.available()
    return db.all_chunks(
        doc_type=doc_type,
        customer_id=customer_id,
        include_public=customer_id is not None,
        public_only=customer_id is None,
        include_vec=not use_store,
    )


def _ensure_vecs(chunks: list[dict], indices: list[int]) -> None:
    """给缺少向量列的分块按需补上 `vec`（只查这批 id，不整表加载）。"""
    missing = [i for i in indices if not chunks[i].get("vec")]
    if not missing:
        return
    vecs = db.chunk_vecs([chunks[i]["id"] for i in missing])
    for i in missing:
        chunks[i]["vec"] = vecs.get(chunks[i]["id"], "")


def _vec_rank_store(
    qv: list[float],
    chunks: list[dict],
    top_k: int,
    doc_type: str | None,
    customer_id: int | None,
) -> list[tuple[int, float]]:
    """用 Chroma 做向量召回，返回 [(chunk 下标, 相似度)]。

    若索引中的数据比 SQLite 少（新入库未同步、集合被清空），对缺失部分做暴力补扫，
    保证召回不因索引滞后而下降。
    """
    id_to_idx = {c["id"]: i for i, c in enumerate(chunks)}
    want = max(_VEC_TOP, top_k * 3)
    hits = vector_store.query(
        qv, top=want, doc_type=doc_type, customer_id=customer_id
    )
    ranked = [(id_to_idx[cid], sim) for cid, sim in hits if cid in id_to_idx][:_VEC_TOP]

    if len(ranked) >= min(_VEC_TOP, len(chunks)):
        return ranked

    # 索引缺失补扫
    covered = {i for i, _ in ranked}
    missing = [i for i in range(len(chunks)) if i not in covered]
    if not missing:
        return ranked
    _ensure_vecs(chunks, missing)
    # 只保留真正有相似度的块：缺向量或零向量的块余弦为 0，
    # 放进 RRF 会白拿排名加分，把真正命中的结果挤掉。
    extra = [
        (missing[i], s)
        for i, s in _vector_search(qv, [chunks[i] for i in missing], _VEC_TOP)
        if s > 0
    ]
    return sorted(ranked + extra, key=lambda x: x[1], reverse=True)[:_VEC_TOP]


def search(
    query: str,
    doc_type: str | None = None,
    top_k: int = 5,
    customer_id: int | None = None,
    strategy: str = "hybrid",
    use_rerank: bool | None = None,
) -> list[dict]:
    """混合检索，返回带溯源元数据的结果列表。

    - doc_type：按类型过滤（知识库问答用）
    - customer_id：按客户隔离检索（简报生成用）。传入时检索范围 = 该客户自己的增量分块
      （customer_id 匹配）+ 知识库公共分块（customer_id IS NULL），实现「客户私有 + 公共知识」融合。
    - strategy：召回策略，供评估脚本做消融对比
        "hybrid"（默认）向量 + BM25 + RRF
        "bm25"   只走关键词
        "vector" 只走向量
    - use_rerank：None 跟随配置；False 强制跳过精排（评估时用来隔离精排的贡献）

    每项: {doc_name, doc_type, page, content, score}
    """
    strategy = (strategy or "hybrid").lower()
    if strategy not in ("hybrid", "bm25", "vector"):
        raise ValueError(f"未知检索策略: {strategy}")

    chunks = _load_chunks(doc_type, customer_id)
    if not chunks:
        return []

    want_vec = strategy in ("hybrid", "vector")
    want_bm25 = strategy in ("hybrid", "bm25")

    qv: list[float] | None = None
    vec_rank: list[tuple[int, float]] = []
    if want_vec:
        with telemetry.span("rag.embed", **{"rag.query_chars": len(query)}) as _sp:
            try:
                qv = embed_query(query)
            except Exception as e:
                # bge 不可用时本次退化为纯 BM25（不混用哈希向量，避免打分失真）
                logger.warning("查询向量化失败，本次仅用 BM25: %s", e)
                telemetry.annotate(_sp, **{"rag.embed.ok": False})

    if qv:
        # 向量空间校验：索引里的向量若不是当前模型生成的，余弦就是噪声。
        # 这种情况宁可只用 BM25（结果仍然准确），也不能让错误排序静默生效。
        if not index_sync.vector_space_ok():
            logger.warning(
                "索引指纹(%s) 与当前后端(%s) 不一致，本次跳过向量召回，仅用 BM25。请重建索引。",
                index_sync.stored_signature(),
                embedding_signature(),
            )
        else:
            with telemetry.span(
                "rag.vector_recall",
                **{"rag.top": _VEC_TOP, "rag.ann": vector_store.available()},
            ) as _sp:
                if vector_store.available():
                    vec_rank = _vec_rank_store(qv, chunks, top_k, doc_type, customer_id)
                if not vec_rank and index_sync.vector_space_ok():
                    vec_rank = _vector_search(qv, chunks, _VEC_TOP)
                telemetry.annotate(_sp, **{"rag.hits": len(vec_rank)})

    sims = {idx: sim for idx, sim in vec_rank}

    bm25_rank: list[tuple[int, float]] = []
    if want_bm25:
        with telemetry.span(
            "rag.bm25", **{"rag.candidates": len(chunks), "rag.top": _BM25_TOP}
        ) as _sp:
            bm25_rank = _bm25_search(query, chunks, _BM25_TOP)
            telemetry.annotate(_sp, **{"rag.hits": len(bm25_rank)})

    # 先取一个较大的候选集（融合后），交给 rerank 精排，再截取最终 top_k
    candidate_n = min(len(chunks), max(top_k * 3, _VEC_TOP))
    merged = _rrf_merge([vec_rank, bm25_rank], candidate_n)

    # 仅被 BM25 召回的块需要向量来展示相似度；按需补取，避免整表加载。
    # 指纹不一致时向量空间不可比，宁可不显示相似度，也不展示噪声分数。
    vec_usable = bool(qv) and index_sync.vector_space_ok()
    if vec_usable:
        _ensure_vecs(chunks, merged)

    candidates = []
    for idx in merged:
        c = chunks[idx]
        sim = sims.get(idx)
        if sim is None:
            # 仅被 BM25 召回的块：用库里的向量补算相似度，供界面展示
            if vec_usable and c.get("vec"):
                try:
                    sim = _cosine(qv, json.loads(c["vec"]))
                except (json.JSONDecodeError, TypeError):
                    sim = 0.0
            else:
                sim = 0.0
        candidates.append(
            {
                "doc_name": c["doc_name"],
                "doc_type": c["doc_type"],
                "page": c["page"] or c["doc_name"],
                "content": c["content"],
                "score": round(sim, 4),
            }
        )

    # rerank 精排（配置为 off / 显式关闭时原序返回）
    with telemetry.span(
        "rag.rerank",
        **{
            "rag.candidates": len(candidates),
            "rag.rerank_enabled": use_rerank is not False,
        },
    ) as _sp:
        ranked = candidates if use_rerank is False else rerank(query, candidates)
        telemetry.annotate(_sp, **{"rag.hits": len(ranked[:top_k])})

    return ranked[:top_k]

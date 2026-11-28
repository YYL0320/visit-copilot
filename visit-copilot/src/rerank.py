"""Rerank 精排模块：对召回结果用重排 API 精排。

支持两种模式（由 config.rerank_mode 决定）：
- "api"：走智谱 rerank API（`POST /rerank`，非 OpenAI 兼容，自有 REST 格式）。
- "off"：关闭精排，rerank() 原序返回。

设计原则：可选增强、优雅降级——任何模式下失败都原序返回，不阻断检索主流程。

可观测性：失败**必须留痕**。此前的写法是 `except Exception: return None`，一行日志都没有，
key 过期或接口改版会静默退化成「没有精排」，界面上完全看不出来。现在失败记 warning，
成功记 debug，便于判断精排到底有没有在起作用。
"""
from __future__ import annotations

import logging

from . import telemetry
from .config import get_settings

logger = logging.getLogger(__name__)


def rerank_available() -> bool:
    """探测当前配置的 rerank 模式是否可用。"""
    settings = get_settings()
    mode = settings.rerank_mode
    if mode == "off":
        return False
    if mode == "api":
        return bool(settings.rerank_api_key)
    return False


def _rerank_api(query: str, docs: list[dict]) -> list[dict] | None:
    """走智谱 rerank API，成功返回重排后的 docs，失败返回 None。"""
    settings = get_settings()
    if not settings.rerank_api_key:
        return None
    try:
        import urllib.request
        import json

        url = settings.rerank_api_base.rstrip("/") + "/rerank"
        payload = {
            "model": settings.rerank_api_model,
            "query": query,
            "documents": [d.get("content", "") for d in docs],
            "top_n": len(docs),
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {settings.rerank_api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with telemetry.span(
            "rerank.api",
            **{"rerank.model": settings.rerank_api_model, "rerank.docs": len(docs)},
        ) as _sp:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            results = data.get("results", [])
            telemetry.annotate(_sp, **{"rerank.results": len(results)})

        # 按 relevance_score 降序，返回重排后的 docs
        scored = sorted(results, key=lambda r: float(r.get("relevance_score", 0.0)), reverse=True)
        ordered = []
        for r in scored:
            idx = r.get("index")
            if idx is not None and 0 <= idx < len(docs):
                ordered.append(docs[idx])
        if not ordered:
            logger.warning("rerank 返回空结果（接口格式可能变了），本次沿用原序")
            return None
        logger.debug("rerank 完成：%d 条候选已重排", len(ordered))
        return ordered
    except Exception as e:
        # 留痕，不要静默降级——否则永远不知道精排有没有生效
        logger.warning("rerank API 调用失败，本次沿用原序（%s: %s）", type(e).__name__, e)
        return None


def rerank(query: str, docs: list[dict]) -> list[dict]:
    """对候选文档按与 query 的相关度精排，返回重排后的列表。

    - docs：候选列表，每项需含 "content" 字段（其余字段原样保留）。
    - 根据 config.rerank_mode 走 api / off；失败或 off 时原序返回。
    """
    if not docs:
        return docs

    settings = get_settings()
    mode = settings.rerank_mode

    if mode == "api":
        result = _rerank_api(query, docs)
        return result if result is not None else docs
    # off 或未知模式
    return docs

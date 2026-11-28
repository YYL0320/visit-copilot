"""轻量 tracing：LLM / 检索 / 精排的可观测性（可选增强）。

设计原则与项目一致——**默认零影响、按需开启、缺依赖不报错**：
- 未开启（默认）或未安装 opentelemetry 时，span() 返回 None，调用方逻辑不变；
- 开启后按环境变量决定导出方式：
    TELEMETRY_ENABLED=1
        → 控制台打印 span（本地调试用）
    TELEMETRY_ENABLED=1 + OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318
        → 走 OTLP/HTTP 导出（可接 Jaeger、Langfuse、Tempo 等）

审计日志（data/audit/*.jsonl）保持不变，仍是离线可查的唯一真相；
tracing 只是在线增强，不替代审计。

用法：
    from . import telemetry
    with telemetry.span("rag.bm25", **{"rag.candidates": len(chunks)}) as sp:
        ...
        telemetry.annotate(sp, hits=len(scores))
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager

logger = logging.getLogger(__name__)

_ENABLED = os.getenv("TELEMETRY_ENABLED", "").strip().lower() in {"1", "true", "yes"}
_tracer = None
_init_failed = False


def _init():
    """首次调用时初始化 tracer；失败只记一次日志，之后直接返回 False。"""
    global _tracer, _init_failed
    if _tracer is not None:
        return _tracer
    if not _ENABLED or _init_failed:
        return None
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import (
            BatchSpanProcessor,
            ConsoleSpanExporter,
            SimpleSpanProcessor,
        )

        provider = TracerProvider(
            resource=Resource.create({"service.name": "visit-copilot"})
        )
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            provider.add_span_processor(
                BatchSpanProcessor(
                    OTLPSpanExporter(endpoint=f"{endpoint.rstrip('/')}/v1/traces")
                )
            )
        else:
            # 控制台模式用 SimpleSpanProcessor：span 结束即打印，进程退出也不会丢
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("visit-copilot")
        logger.info("tracing 已开启（%s）", endpoint or "console")
        return _tracer
    except ImportError:
        _init_failed = True
        logger.warning(
            "TELEMETRY_ENABLED=1 但未安装 opentelemetry，tracing 保持关闭。"
            "安装：pip install opentelemetry-sdk opentelemetry-exporter-otlp-proto-http"
        )
        return None
    except Exception as e:  # 初始化失败不能影响主流程
        _init_failed = True
        logger.warning("tracing 初始化失败，后续保持关闭：%s", e)
        return None


def enabled() -> bool:
    return _init() is not None


@contextmanager
def span(name: str, **attrs):
    """开启一个 span；未启用或初始化失败时返回 None，调用方照常执行。"""
    tracer = _init()
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(name) as sp:
        for key, value in attrs.items():
            if value is not None:
                sp.set_attribute(key, value)
        yield sp


def annotate(sp, **attrs) -> None:
    """给 span 补属性（None 值跳过，避免 OTel 类型报错）。"""
    if sp is None:
        return
    for key, value in attrs.items():
        if value is None:
            continue
        try:
            sp.set_attribute(key, value)
        except Exception:  # 属性类型不认识时不影响主流程
            continue

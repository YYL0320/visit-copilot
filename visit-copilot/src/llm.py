"""模型调用封装：统一入口，支持模型热切换。

实现要点：
- 基于 OpenAI 兼容 SDK 调用（DeepSeek / Qwen / GLM 均可）
- 提供 chat() 与 json_call() 两个入口
- **显式设置超时与重试**：SDK 默认 read=600s，对交互式界面等于卡死；
  这里按 config.llm_timeout / llm_max_retries 覆盖，并把异常翻译成可读错误
- 每次调用记录 token 数、成本、耗时、模型名到审计日志
- 模型名/密钥来自 config，业务代码不感知具体模型
- 无有效 API Key 时提供离线降级（返回提示），便于不联网跑通链路

错误约定（两个入口不同，别混）：
- json_call() 返回 {"error": "..."}，调用方判断该键即可（service 层依赖此契约）
- chat() 抛 LLMError，因为字符串返回值无法与正常内容区分
"""
from __future__ import annotations

import json
import time
from datetime import datetime

from loguru import logger
from pydantic import BaseModel, ValidationError

from . import telemetry
from .config import get_settings

_offline_notice = "（未配置 API Key，当前为离线降级输出，请配置后重试）"

# 服务端是否支持 response_format=json_schema。
# 首次调用前视为支持；一旦被拒绝就在本进程内固定为不支持，避免每次生成都白跑一次 400。
_schema_supported = True


class LLMError(RuntimeError):
    """模型调用失败，消息已翻译成用户可读文本。"""


def _client():
    """惰性构造 OpenAI 兼容客户端；无 Key 时返回 None。"""
    from openai import OpenAI

    settings = get_settings()
    if not settings.deepseek_api_key:
        return None
    return OpenAI(
        api_key=settings.deepseek_api_key,
        base_url=settings.llm_base_url,
        timeout=settings.llm_timeout,
        # 重试由 _create() 统一控制，以便带上总时限；SDK 自身不再重试。
        max_retries=0,
    )


def _create(client, deadline: float, **kwargs):
    """带总时限的补全调用：单次超时取 llm_timeout 与剩余时间的较小值。

    SDK 的 max_retries 只在单次请求内生效，叠加起来没有上界；
    这里改为自己重试，并保证整次调用不超过 llm_total_timeout。
    """
    import openai

    settings = get_settings()
    attempts = max(1, int(settings.llm_max_retries) + 1)
    last_err: Exception | None = None
    for i in range(attempts):
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        try:
            return client.chat.completions.create(
                timeout=min(settings.llm_timeout, remaining), **kwargs
            )
        except (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError) as e:
            last_err = e
            if i < attempts - 1:
                time.sleep(min(1.5 * (i + 1), max(0.0, deadline - time.time())))
    if last_err is not None:
        raise last_err
    raise TimeoutError(f"模型调用超过总时限 {settings.llm_total_timeout:.0f} 秒")


def _friendly_error(e: Exception) -> str:
    """把 SDK 异常翻译成用户能看懂、能行动的一句话。"""
    settings = get_settings()
    try:
        import openai
    except Exception:
        return f"模型调用失败：{type(e).__name__}: {e}"

    if isinstance(e, openai.APITimeoutError):
        return (
            f"模型响应超时（超过 {settings.llm_timeout:.0f} 秒），请重试；"
            "若经常超时，可在 .env 调大 LLM_TIMEOUT"
        )
    if isinstance(e, openai.RateLimitError):
        return "接口触发限流（429），请稍后重试或降低调用频率"
    if isinstance(e, openai.AuthenticationError):
        return "API Key 无效或已过期（401），请检查 .env 里的 DEEPSEEK_API_KEY"
    if isinstance(e, openai.APIConnectionError):
        return "无法连接模型服务（网络或代理问题），请检查网络与 LLM_BASE_URL"
    if isinstance(e, openai.APIStatusError):
        return f"模型服务返回错误 {e.status_code}：{getattr(e, 'message', str(e))}"
    return f"模型调用失败：{type(e).__name__}: {e}"


def _audit(
    module: str,
    model: str,
    messages: list[dict],
    result: str,
    usage: dict | None,
    cost: float,
    elapsed_ms: int | None = None,
    started: float | None = None,
) -> None:
    """写审计日志到 data/audit/*.jsonl（不含敏感原始内容，仅存摘要）。"""
    settings = get_settings()
    settings.audit_dir.mkdir(parents=True, exist_ok=True)
    day = datetime.now().strftime("%Y-%m-%d")
    path = settings.audit_dir / f"{day}.jsonl"
    entry = {
        "ts": datetime.now().isoformat(timespec="seconds"),
        "start_ts": (
            datetime.fromtimestamp(started).isoformat(timespec="milliseconds")
            if started else None
        ),
        "module": module,
        "model": model,
        "messages_len": len(messages),
        "prompt_chars": sum(len(str(m.get("content", ""))) for m in messages),
        "result_chars": len(result),
        "usage": usage,
        "cost": cost,
        "latency_ms": elapsed_ms,
    }
    try:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:  # 审计失败不应阻断主流程
        logger.warning(f"审计日志写入失败: {e}")


def chat(messages: list[dict], temperature: float = 0.3, module: str = "chat") -> str:
    """普通对话补全，返回文本。失败抛 LLMError。"""
    settings = get_settings()
    client = _client()
    if client is None:
        return _offline_notice

    started = time.time()
    deadline = started + settings.llm_total_timeout
    with telemetry.span(
        f"llm.{module}",
        **{
            "llm.module": module,
            "llm.model": settings.llm_model,
            "llm.messages": len(messages),
            "llm.temperature": temperature,
        },
    ) as sp:
        try:
            resp = _create(
                client,
                deadline,
                model=settings.llm_model,
                messages=messages,
                temperature=temperature,
            )
        except Exception as e:
            msg = _friendly_error(e)
            logger.error(f"[{module}] {msg}")
            raise LLMError(msg) from e
        elapsed = int((time.time() - started) * 1000)
        usage = resp.usage.model_dump() if resp.usage else None
        _annotate_llm(sp, usage, elapsed)

    result = resp.choices[0].message.content or ""
    _audit(module, settings.llm_model, messages, result, usage, _cost(usage), elapsed, started)
    logger.info(f"[{module}] 完成 {elapsed}ms，输出 {len(result)} 字")
    return result


def chat_with_tools(messages: list[dict], tools: list[dict], module: str = "agent") -> dict:
    """带工具定义的一轮补全（Agent 循环的一步），返回 assistant 消息 dict。

    返回的 dict 可能含 tool_calls（模型请求调工具），也可能只有 content（模型给出最终回答）；
    两种形态都可直接 append 回 messages 历史继续循环。
    失败抛 LLMError（错误信息已翻译成用户可读文本）。
    """
    settings = get_settings()
    client = _client()
    if client is None:
        raise LLMError(_offline_notice)

    started = time.time()
    deadline = started + settings.llm_total_timeout
    with telemetry.span(
        f"llm.{module}.tools",
        **{
            "llm.module": module,
            "llm.model": settings.llm_model,
            "llm.messages": len(messages),
            "llm.tools": len(tools),
        },
    ) as sp:
        try:
            resp = _create(
                client,
                deadline,
                model=settings.llm_model,
                messages=messages,
                tools=tools,
                temperature=0.2,
            )
        except Exception as e:
            msg = _friendly_error(e)
            logger.error(f"[{module}] {msg}")
            raise LLMError(msg) from e
        elapsed = int((time.time() - started) * 1000)
        usage = resp.usage.model_dump() if resp.usage else None
        _annotate_llm(sp, usage, elapsed)

    m = resp.choices[0].message
    result_repr = (m.content or "") + (
        f" [请求调用 {len(m.tool_calls)} 个工具]" if m.tool_calls else ""
    )
    _audit(module, settings.llm_model, messages, result_repr, usage, _cost(usage), elapsed, started)
    return _msg_to_dict(m)


def _annotate_llm(sp, usage: dict | None, elapsed_ms: int) -> None:
    """把一次 LLM 调用的耗时、token、成本写进 span。"""
    telemetry.annotate(
        sp,
        latency_ms=elapsed_ms,
        tokens_in=(usage or {}).get("prompt_tokens"),
        tokens_out=(usage or {}).get("completion_tokens"),
        cost=_cost(usage),
    )


def _msg_to_dict(m) -> dict:
    """把 SDK 返回的 assistant 消息转成可序列化、可回放进 messages 的 dict。"""
    d: dict = {"role": "assistant", "content": m.content or ""}
    if m.tool_calls:
        d["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
            }
            for tc in m.tool_calls
        ]
    return d


def json_call(
    messages: list[dict],
    module: str = "json_call",
    schema: type[BaseModel] | None = None,
) -> dict:
    """要求模型返回 JSON，并解析为 dict。失败返回 {"error": ...}。

    - schema 传入时用 `response_format={"type": "json_schema"}` 约束字段，并把模型输出
      按该 Pydantic 模型校验；服务端不支持 json_schema 时自动降级为 json_object，
      并把 schema 文本附在消息末尾，保证字段约束不丢
    - 校验失败会记录结构化错误日志，并返回 error（调用方原有的 `"error" in result` 判断不变）
    """
    global _schema_supported
    settings = get_settings()
    client = _client()
    if client is None:
        return {"error": _offline_notice}

    started = time.time()
    deadline = started + settings.llm_total_timeout
    use_schema = bool(schema) and _schema_supported
    response_format = (
        _schema_payload(module, schema) if use_schema else {"type": "json_object"}
    )
    messages = messages if use_schema or not schema else _schema_hint(messages, schema)
    span_attrs = {
        "llm.module": module,
        "llm.model": settings.llm_model,
        "llm.messages": len(messages),
        "llm.response_format": response_format["type"],
        "llm.schema": schema.__name__ if schema else None,
    }
    try:
        with telemetry.span(f"llm.{module}", **span_attrs):
            resp = _create(
                client,
                deadline,
                model=settings.llm_model,
                messages=messages,
                temperature=0,
                response_format=response_format,
            )
    except Exception as e:
        if use_schema and _looks_like_schema_unsupported(e):
            _schema_supported = False
            logger.warning(
                f"[{module}] 服务端不支持 json_schema，本次及后续调用降级为 json_object："
                f"{_friendly_error(e)}"
            )
            try:
                with telemetry.span(
                    f"llm.{module}", **{**span_attrs, "llm.response_format": "json_object_fallback"}
                ):
                    resp = _create(
                        client,
                        deadline,
                        model=settings.llm_model,
                        messages=_schema_hint(messages, schema),
                        temperature=0,
                        response_format={"type": "json_object"},
                    )
            except Exception as e2:
                msg = _friendly_error(e2)
                logger.error(f"[{module}] {msg}")
                return {"error": msg}
        else:
            msg = _friendly_error(e)
            logger.error(f"[{module}] {msg}")
            return {"error": msg}

    elapsed = int((time.time() - started) * 1000)
    content = resp.choices[0].message.content or ""
    usage = resp.usage.model_dump() if resp.usage else None
    _audit(module, settings.llm_model, messages, content, usage, _cost(usage), elapsed, started)
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        logger.warning(f"[{module}] 模型未返回有效 JSON，前 120 字：{content[:120]}")
        return {"error": "模型未返回有效 JSON", "raw": content}

    if schema is None:
        return data

    try:
        validated = schema.model_validate(data)
    except ValidationError as e:
        logger.error(
            "[{}] 结构化输出校验失败（{} 处）：{}；原始内容前 200 字：{}",
            module,
            e.error_count(),
            e.errors()[:3],
            content[:200],
        )
        return {"error": "模型返回的 JSON 不符合约定结构", "raw": content}

    return json.loads(validated.model_dump_json())


def _schema_payload(module: str, schema: type[BaseModel]) -> dict:
    """构造 json_schema 形式的 response_format。"""
    return {
        "type": "json_schema",
        "json_schema": {"name": module, "schema": schema.model_json_schema()},
    }


def _schema_hint(messages: list[dict], schema: type[BaseModel]) -> list[dict]:
    """降级路径：把 schema 作为系统约束附在消息末尾。"""
    hint = "只输出符合以下 JSON Schema 的 JSON 对象，不要输出其他文字：\n" + json.dumps(
        schema.model_json_schema(), ensure_ascii=False
    )
    return [*messages, {"role": "system", "content": hint}]


def _looks_like_schema_unsupported(err: Exception) -> bool:
    """粗判服务端是否不认 json_schema（400/404/422 且错误信息提到响应格式）。"""
    status = getattr(err, "status_code", None) or getattr(
        getattr(err, "response", None), "status_code", None
    )
    if status not in (400, 404, 422):
        return False
    text = str(err).lower()
    return "response_format" in text or "json_schema" in text or "schema" in text


def _cost(usage: dict | None) -> float:
    """粗略成本估算（按 DeepSeek 公开价，输入 1 元/百万、输出 2 元/百万 token）。

    具体价格以官网为准，此处仅用于审计参考。
    """
    if not usage:
        return 0.0
    prompt_tokens = usage.get("prompt_tokens", 0)
    completion_tokens = usage.get("completion_tokens", 0)
    return prompt_tokens * 1e-6 + completion_tokens * 2e-6


def recent_latency_stats(n: int = 100) -> dict | None:
    """从最近几天的审计日志里统计模型调用时延（avg / p95 / 条数）。

    兼容历史字段 `elapsed_ms` 与新的 `latency_ms`。无数据返回 None。
    用于首页时延指标展示（口径见 product/metrics/tracking-spec.md）。
    """
    settings = get_settings()
    latencies: list[int] = []
    for path in sorted(settings.audit_dir.glob("*.jsonl"), reverse=True):
        if len(latencies) >= n:
            break
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                v = row.get("latency_ms", row.get("elapsed_ms"))
                if isinstance(v, (int, float)):
                    latencies.append(int(v))
                if len(latencies) >= n:
                    break
        except (OSError, json.JSONDecodeError):
            continue
    if not latencies:
        return None
    latencies.sort()
    p95 = latencies[int(len(latencies) * 0.95) - 1] if len(latencies) >= 2 else latencies[-1]
    return {
        "n": len(latencies),
        "avg_ms": round(sum(latencies) / len(latencies)),
        "p95_ms": p95,
    }

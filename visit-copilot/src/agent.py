"""手写 Function Calling Agent 循环（不依赖 LangChain 等框架）。

流程：
    system prompt → 用户问题 → [模型决定调工具 → 执行 → 结果回放 → 再调模型] × N → 最终回答

防失控设计：
- 迭代上限（config.agent_max_iterations），触顶后去掉工具强制让模型收尾；
- 单个工具执行异常被捕获，错误信息作为工具结果返回，模型可自愈或换路径；
- 模型 API 异常（超时/限流/无 Key）统一抛 LLMError，本层捕获后转成可读回答文本。

返回 (answer, trace)：trace 记录每步 {step, tool, args, summary}，供界面展示执行过程。
"""
from __future__ import annotations

import json

from . import tools
from .config import get_settings
from .llm import LLMError, chat, chat_with_tools
from .prompts.qa import build_qa_prompt

# 多轮上下文预算：最多回放最近 8 条消息（约 4 轮问答），单条超 1500 字截断。
_HISTORY_TURNS = 8
_HISTORY_CHAR_CAP = 1500


def _trim_history(history: list[dict] | None) -> list[dict]:
    """把历史对话裁成可直接拼进 messages 的形式（只留 user/assistant，过滤空内容）。"""
    if not history:
        return []
    cleaned: list[dict] = []
    for h in history:
        role = (h or {}).get("role")
        content = ((h or {}).get("content") or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if len(content) > _HISTORY_CHAR_CAP:
            content = content[:_HISTORY_CHAR_CAP] + "…（已截断）"
        cleaned.append({"role": role, "content": content})
    return cleaned[-_HISTORY_TURNS:]


def run_agent(
    question: str,
    module: str = "qa_agent",
    history: list[dict] | None = None,
    role: str | None = None,
) -> tuple[str, list[dict]]:
    """运行 Agent 回答一个问题，返回 (回答文本, 执行过程 trace)。

    history：此前的对话轮次（[{"role": "user"/"assistant", "content": ...}]），用于多轮上下文。
    只取最近 _HISTORY_TURNS 条，且单条超长会被截断——多轮上下文会显著抬高 token 成本，
    而越早的内容对当前问题价值越低，宁可截掉也不要让 prompt 无界增长。
    role：当前账号角色，只影响 system prompt 的视角说明；
    数据范围由 `scope.set_owner_ids()` 在调用前设好，工具据此过滤。
    """
    settings = get_settings()
    max_iters = max(1, int(settings.agent_max_iterations))

    messages: list[dict] = [{"role": "system", "content": build_qa_prompt(role)}]
    for h in _trim_history(history):
        messages.append(h)
    messages.append({"role": "user", "content": question})
    trace: list[dict] = []

    try:
        for _ in range(max_iters):
            msg = chat_with_tools(messages, tools.definitions(), module=module)
            calls = msg.get("tool_calls") or []
            if not calls:
                answer = (msg.get("content") or "").strip()
                return (answer or "（模型返回了空回答，请重试）"), trace

            messages.append(msg)
            for tc in calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                    if not isinstance(args, dict):
                        args = {}
                except json.JSONDecodeError:
                    args = {}
                try:
                    result = tools.call(name, args)
                except Exception as e:  # 工具失败也回给模型，让它自己调整
                    result = json.dumps({"error": f"工具执行失败: {e}"}, ensure_ascii=False)
                trace.append(
                    {
                        "step": len(trace) + 1,
                        "tool": name,
                        "args": args,
                        "summary": result[:160],
                        "result": result,  # 完整结果，供界面展示引用原文
                    }
                )
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})

        # 迭代触顶：去掉工具定义强制收尾，避免无限循环
        messages.append(
            {"role": "user", "content": "请基于以上已获取的信息直接回答，不要再调用工具。"}
        )
        answer = (chat(messages, temperature=0.2, module=module) or "").strip()
        return (answer or "（模型返回了空回答，请重试）"), trace

    except LLMError as e:  # 模型层错误已翻译成可读文本
        return str(e), trace

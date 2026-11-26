"""拜访纪要 prompt。

版本化约定：每次修改本文件必须递增 VERSION，审计日志记录所用版本。
"""
from __future__ import annotations

VERSION = "0.2.0"

_SYSTEM = """你是医药代表的专业复盘助手。根据拜访的原始记录，整理出一份结构化的拜访纪要。

要求：
1. 输出必须为严格 JSON，结构见用户消息。
2. 只基于「本次原始记录」提炼，不补充记录中不存在的信息。
3. 若提供了历史拜访记录，仅用于理解人物关系与前后脉络，不要把历史内容写进本次沟通要点。
4. 待办必须包含责任人和时间（若记录中未明确，写"待确认"）。
5. 不做疗效承诺、不贬损竞品。
6. 语言简洁、客观。
"""


def build_minutes_prompt(raw_text: str, history: list[dict] | None = None) -> list[dict]:
    """根据拜访原始文本构造纪要消息（结构化输出：沟通要点/待办/下一步）。

    history: 可选的历史拜访记录，作为背景上下文一并提供给模型。
    """
    hist_block = ""
    if history:
        lines: list[str] = []
        for h in history:
            lines.append(f"- {h.get('visit_date') or '未填日期'}（{h.get('mode') or '未填方式'}）")
            if h.get("key_points"):
                lines.append(f"  沟通要点：{h['key_points']}")
            if h.get("next_steps"):
                lines.append(f"  下一步建议：{h['next_steps']}")
        hist_block = (
            "【历史拜访记录（仅用于理解上下文，不要抄进本次纪要）】\n"
            + "\n".join(lines)
            + "\n\n"
        )

    user = f"""请根据以下拜访原始记录，整理出结构化纪要。

{hist_block}【本次原始记录】
{raw_text}

请返回严格 JSON，字段如下：
{{
  "沟通要点": ["要点1", "要点2"],
  "待办": [{{"task": "事项", "owner": "责任人", "due": "时间"}}],
  "下一步建议": ["建议1", "建议2"],
  "客户关注点": ["关注点1"]
}}
"""
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user},
    ]

"""拜访简报 prompt。

版本化约定：每次修改本文件必须递增 VERSION，审计日志记录所用版本。
"""
from __future__ import annotations

from .. import todos

VERSION = "0.4.0"

_SYSTEM = """你是医药代表的专业拜访助手。你的任务是根据客户档案、历史拜访纪要和相关资料，生成一份拜访前简报。

要求：
1. 输出必须为严格 JSON，结构见用户消息。
2. 所有引用资料的要点必须标注出处（文档名+章节）。
3. 只陈述可核实的信息，不得编造、不得做疗效承诺、不得贬损竞品。
4. 无法从资料中得到的结论，字段留空或写"暂无"。
5. 语言简洁、专业、可执行。
"""


def build_brief_prompt(
    customer: dict,
    visits: list[dict],
    refs: list[dict],
) -> list[dict]:
    """根据客户、历史纪要、检索结果构造简报消息。"""
    ref_text = ""
    for r in refs:
        ref_text += f"- [{r['doc_name']} | {r['page']}] {r['content']}\n"
    if not ref_text:
        ref_text = "（无相关检索结果）"

    visits_text = ""
    for v in visits:
        visits_text += (
            f"- {v['visit_date']}（{v.get('mode', '')}）："
            f"{v.get('key_points', '')}；待办：{todos.as_text(v.get('todos')) or '无'}；"
            f"下一步：{v.get('next_steps', '')}\n"
        )
    if not visits_text:
        visits_text = "（暂无历史纪要）"

    user = f"""请为以下客户生成拜访前简报。

【客户信息】
姓名：{customer.get('name', '')}
医院：{customer.get('hospital', '')}
科室：{customer.get('department', '')}
职称：{customer.get('title', '')}
关注点：{customer.get('focus', '')}
备注：{customer.get('notes', '')}

【参考的拜访纪要】
{visits_text}

【可引用资料】
{ref_text}

请返回严格 JSON，字段如下：
{{
  "客户关注点": "总结客户当前最关心的 2-3 个方向",
  "历史遗留问题": "上次拜访未闭环的待办或问题",
  "本次沟通目标": "一个明确、可衡量的主目标",
  "可引用资料要点": ["带出处的要点1", "带出处的要点2"],
  "禁忌提醒": "合规上需要特别注意的点（如不可做疗效承诺等）",
  "建议开场": "一句话自然开场"
}}
"""
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user},
    ]

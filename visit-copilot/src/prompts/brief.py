"""拜访简报 prompt。

版本化约定：每次修改本文件必须递增 VERSION，审计日志记录所用版本。
"""
from __future__ import annotations

from .. import todos

VERSION = "0.5.0"

_SYSTEM = """你是医药代表的专业拜访助手。你的任务是根据客户档案、历史拜访纪要和相关资料，生成一份拜访前简报。

要求：
1. 所有引用资料的要点必须标注出处（文档名+章节）。
2. 只陈述可核实的信息，不得编造、不得做疗效承诺、不得贬损竞品。
3. 无法从资料中得到的结论，字段留空或写"暂无"。
4. 语言简洁、专业、可执行。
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

请按约定的结构化字段输出，只返回结果，不要附加解释。
"""
    return [
        {"role": "system", "content": _SYSTEM},
        {"role": "user", "content": user},
    ]

"""Agent 工具注册表：客户数据 + 知识库检索的 Function Calling 工具集。

设计原则：
- 每个工具 = OpenAI function calling schema + 薄封装实现，全部复用 db / rag 现有函数，不写新 SQL；
- 工具返回 JSON 字符串（ensure_ascii=False），统一截断防止 token 爆炸；
- 姓名解析：先精确后包含匹配，歧义时返回候选列表让模型自己澄清；
- 工具内部异常向上抛，由 agent 循环捕获后作为工具结果返回给模型自愈。
"""
from __future__ import annotations

import json

from . import db, rag, scope, todos

# 单个工具结果的最大字符数（超过截断，防 token 爆炸）
_MAX_CHARS = 4000
# 列表类结果的条数上限
_MAX_ITEMS = 30

_DOC_TYPES = ["faq", "template", "policy", "competitor", "training", "other"]


def _cap(text: str, limit: int = 300) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _dump(data) -> str:
    out = json.dumps(data, ensure_ascii=False)
    return out if len(out) <= _MAX_CHARS else json.dumps(
        {"error": f"结果过长（{len(out)} 字符），已截断", "partial": out[:_MAX_CHARS]},
        ensure_ascii=False,
    )


def _resolve_customer(name: str) -> tuple[dict | None, list[dict]]:
    """按姓名找客户：先精确后包含（双向）。返回 (customer, 候选列表)。

    只在当前账号可见范围内找：代表搜不到别人的客户，模型也就答不出来。
    精确命中返回 (customer, [])；唯一包含命中同样返回；
    多个候选返回 (None, candidates)，模型可据此向用户澄清。
    """
    name = (name or "").strip()
    if not name:
        return None, []
    customers = db.list_customers(scope.get_owner_ids())
    for c in customers:
        if c["name"] == name:
            return c, []
    hits = [c for c in customers if name in c["name"] or c["name"] in name]
    if len(hits) == 1:
        return hits[0], []
    return None, hits


# ---- 工具实现 ----


def _count_customers() -> str:
    return _dump({"客户总数": len(db.list_customers(scope.get_owner_ids()))})


def _list_customers_brief() -> str:
    rows = [
        {
            "姓名": c["name"],
            "医院": c.get("hospital") or "",
            "科室": c.get("department") or "",
            "职称": c.get("title") or "",
            "拜访次数": c.get("visit_count", 0),
            "最近拜访": c.get("last_visit") or "",
            "未完成待办": c.get("pending_todos", 0),
        }
        for c in db.list_customers_with_stats(scope.get_owner_ids())[:_MAX_ITEMS]
    ]
    return _dump({"客户列表": rows})


def _get_customer_info(name: str) -> str:
    customer, candidates = _resolve_customer(name)
    if customer is None:
        hint = [c["name"] for c in candidates] or [
            c["name"] for c in db.list_customers(scope.get_owner_ids())
        ][:10]
        return _dump({"error": f"未找到客户「{name}」", "现有客户": hint})
    return _dump(
        {
            "姓名": customer["name"],
            "医院": customer.get("hospital") or "",
            "科室": customer.get("department") or "",
            "职称": customer.get("title") or "",
            "关注点": customer.get("focus") or "",
            "备注": customer.get("notes") or "",
            "拜访次数": db.count_visits(customer["id"]),
            "未完成待办数": db.pending_todo_count(customer["id"]).get(customer["id"], 0),
        }
    )


def _list_recent_visits(name: str, limit: int = 3) -> str:
    customer, candidates = _resolve_customer(name)
    if customer is None:
        hint = [c["name"] for c in candidates] or [
            c["name"] for c in db.list_customers(scope.get_owner_ids())
        ][:10]
        return _dump({"error": f"未找到客户「{name}」", "现有客户": hint})
    limit = max(1, min(int(limit or 3), 20))

    # 经理视图只给频次：日期 + 方式，不含沟通要点、待办原文与下一步建议
    if not scope.can_read_content():
        rows = [
            {
                "拜访日期": v.get("visit_date") or "",
                "方式": v.get("mode") or "",
                "待办数": len(todos.parse(v.get("todos"))),
            }
            for v in db.list_visits(customer["id"], limit=limit)
        ]
        return _dump(
            {
                "客户": customer["name"],
                "拜访记录": rows or "（暂无拜访记录）",
                "说明": "当前账号为经理视图，只能看到拜访日期、方式与待办数量；"
                "沟通内容与原始记录仅归属代表本人可见。",
            }
        )

    rows = [
        {
            "拜访日期": v.get("visit_date") or "",
            "方式": v.get("mode") or "",
            "沟通要点": _cap(v.get("key_points") or "", 400),
            "待办": _cap(todos.as_text(v.get("todos")), 300) or "无",
            "下一步": _cap(v.get("next_steps") or "", 300),
        }
        for v in db.list_visits(customer["id"], limit=limit)
    ]
    return _dump({"客户": customer["name"], "拜访记录": rows or "（暂无拜访记录）"})


def _list_pending_todos(name: str | None = None) -> str:
    items = db.pending_todos_all(scope.get_owner_ids())
    if name:
        customer, _ = _resolve_customer(name)
        if customer is None:
            return _dump({"error": f"未找到客户「{name}」", "现有客户": [
                c["name"] for c in db.list_customers(scope.get_owner_ids())
            ][:10]})
        items = [it for it in items if it["customer_id"] == customer["id"]]
    rows = [
        {
            "客户": it["customer_name"],
            "任务": it["task"],
            "到期日": it.get("due") or "",
            "拜访日期": it.get("visit_date") or "",
        }
        for it in items[:50]
    ]
    return _dump({"未完成待办": rows or "（无未完成待办）"})


def _search_knowledge(query: str, doc_type: str | None = None) -> str:
    """知识库公共文档检索（不含客户私有纪要）。"""
    dt = doc_type if doc_type in _DOC_TYPES else None
    hits = rag.search(query, doc_type=dt, top_k=5)
    rows = [
        {
            "出处": f"{h['doc_name']} | {h['page']}",
            "类型": h["doc_type"],
            "内容": _cap(h["content"], 280),
        }
        for h in hits
    ]
    return _dump({"检索结果": rows or "（知识库无相关资料）"})


def _search_customer_notes(name: str, query: str) -> str:
    """某客户自己的资料语义检索（画像 + 已入库纪要/简报 + 公共资料）。

    私有分块按 customer_id 隔离，只能命中这位客户自己的内容。
    """
    customer, candidates = _resolve_customer(name)
    if customer is None:
        hint = [c["name"] for c in candidates] or [
            c["name"] for c in db.list_customers(scope.get_owner_ids())
        ][:10]
        return _dump({"error": f"未找到客户「{name}」", "现有客户": hint})
    if not scope.can_read_content():
        return _dump(
            {
                "客户": customer["name"],
                "error": "当前账号无权检索该客户的沟通内容",
                "说明": "经理视图只能查看拜访频次与客户档案；"
                "沟通纪要仅归属代表本人可见。如需了解执行情况，请用拜访数量视图。",
            }
        )
    hits = rag.search(query, customer_id=customer["id"], top_k=5)
    rows = [
        {
            "出处": f"{h['doc_name']} | {h['page']}",
            "类型": h["doc_type"],
            "内容": _cap(h["content"], 280),
        }
        for h in hits
    ]
    return _dump({"客户": customer["name"], "检索结果": rows or "（无相关记录）"})


# ---- 注册表 ----

_TOOLS: list[dict] = [
    {
        "name": "count_customers",
        "description": "查询客户总数。用于「我有几个客户」这类数量问题。",
        "params": {"type": "object", "properties": {}, "required": []},
        "fn": lambda args: _count_customers(),
    },
    {
        "name": "list_customers_brief",
        "description": "列出全部客户的概要（姓名/医院/科室/职称/拜访次数/最近拜访/未完成待办数）。用于「我的客户都有谁」。",
        "params": {"type": "object", "properties": {}, "required": []},
        "fn": lambda args: _list_customers_brief(),
    },
    {
        "name": "get_customer_info",
        "description": "按姓名查询某位客户的完整档案（医院/科室/职称/关注点/备注/拜访次数/待办数）。",
        "params": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "客户姓名"}},
            "required": ["name"],
        },
        "fn": lambda args: _get_customer_info(args.get("name", "")),
    },
    {
        "name": "list_recent_visits",
        "description": (
            "查询某客户最近几次拜访记录（日期/方式/沟通要点/待办/下一步）。"
            "经理视图下只返回日期、方式与待办数量，不含沟通内容。"
        ),
        "params": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "客户姓名"},
                "limit": {"type": "integer", "description": "条数，默认 3"},
            },
            "required": ["name"],
        },
        "fn": lambda args: _list_recent_visits(args.get("name", ""), args.get("limit", 3)),
    },
    {
        "name": "list_pending_todos",
        "description": "查询未完成待办。不传姓名查全部客户；传姓名只查该客户。",
        "params": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "客户姓名（可选）"}},
            "required": [],
        },
        "fn": lambda args: _list_pending_todos(args.get("name")),
    },
    {
        "name": "search_knowledge",
        "description": "在知识库文档（FAQ/流程/模板/合规等公共资料）里检索，回答资料类问题需引用出处。",
        "params": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索问题"},
                "doc_type": {
                    "type": "string",
                    "enum": _DOC_TYPES,
                    "description": "按类型过滤（可选）",
                },
            },
            "required": ["query"],
        },
        "fn": lambda args: _search_knowledge(args.get("query", ""), args.get("doc_type")),
    },
    {
        "name": "search_customer_notes",
        "description": (
            "在某位客户自己的资料里做语义检索：客户画像 + 已入库的拜访纪要与简报，"
            "回答「跟某客户聊过什么」「他关注什么」。未入库的拜访记录搜不到。"
        ),
        "params": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "客户姓名"},
                "query": {"type": "string", "description": "检索内容"},
            },
            "required": ["name", "query"],
        },
        "fn": lambda args: _search_customer_notes(args.get("name", ""), args.get("query", "")),
    },
]

_HANDLERS = {t["name"]: t["fn"] for t in _TOOLS}


def definitions() -> list[dict]:
    """返回 OpenAI function calling 的 tools 参数格式。"""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["params"],
            },
        }
        for t in _TOOLS
    ]


def call(name: str, args: dict) -> str:
    """执行一个工具，返回 JSON 字符串。未知工具名抛 KeyError。"""
    if name not in _HANDLERS:
        raise KeyError(f"未知工具: {name}")
    return _HANDLERS[name](args or {})

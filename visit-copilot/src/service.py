"""核心业务链路：拜访简报生成 + 拜访纪要生成。

把 db / rag / llm 串成完整业务流。
"""
from __future__ import annotations

import json
from collections.abc import Callable

from . import db, index_sync, rag, scope
from .llm import json_call
from .prompts.brief import build_brief_prompt
from .prompts.minutes import build_minutes_prompt
from .schemas import BriefOut, MinutesOut


def generate_brief(
    customer_id: int,
    visit_ids: list[int] | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> dict:
    """生成拜访简报并保存。

    流程：取客户 + 每次拜访记录（默认最近3次，可指定）→ 检索知识库 → 组 prompt → 调模型 → 写入 brief 表。
    - visit_ids：本次要参考拜访记录 id 列表；不传则取最近 3 次
    - on_stage：可选的进度回调（HTTP 接口用于 SSE 阶段事件），只报阶段名，不参与业务
    返回 {customer, brief, brief_id, refs}。
    """
    customer = db.get_customer(customer_id)
    if not customer:
        return {"error": f"客户不存在: id={customer_id}"}
    # 数据范围与内容权限兜底：API/MCP 会把当前账号的 scope 写进 contextvar；
    # 脚本与界面调用时默认为「不限」，由页面自己做入口校验。
    owner_ids = scope.get_owner_ids()
    if owner_ids is not None and customer.get("owner_id") not in owner_ids:
        return {"error": "客户不存在"}
    if not scope.can_read_content():
        return {"error": "当前角色无权读取拜访沟通内容"}

    if visit_ids:
        visits = []
        for vid in visit_ids:
            v = db.get_visit(vid)
            if not v or v.get("customer_id") != customer_id:
                return {"error": f"拜访记录不属于该客户: id={vid}"}
            visits.append(v)
        # 按拜访日期倒序，跟默认行为保持一致
        visits.sort(key=lambda v: (v.get("visit_date") or "", v.get("id") or 0), reverse=True)
    else:
        visits = db.list_visits(customer_id, limit=3)

    # 检索知识库：按客户隔离 —— 用客户关注点 + 名称作为查询，只在该客户自己的增量分块 + 知识库公共分块里搜
    _stage(on_stage, "retrieving")
    query = (customer.get("focus") or "") + " " + (customer.get("name") or "")
    refs = rag.search(query, top_k=5, customer_id=customer_id)

    _stage(on_stage, "generating")
    messages = build_brief_prompt(customer, visits, refs)
    result = json_call(messages, module="brief", schema=BriefOut)
    if not isinstance(result, dict) or "error" in result or not result:
        return {"error": str((result or {}).get("error") or "模型未返回有效简报，请稍后重试")}

    result["_refs"] = [
        {"doc_name": r["doc_name"], "page": r["page"]} for r in refs
    ]
    result["_visits"] = [
        {
            "id": v["id"],
            "visit_date": v.get("visit_date"),
            "mode": v.get("mode"),
            "key_points": (v.get("key_points") or "")[:60],
        }
        for v in visits
    ]
    brief_id = db.add_brief(customer_id, json.dumps(result, ensure_ascii=False))

    return {
        "customer": customer,
        "brief": result,
        "brief_id": brief_id,
        "refs": result["_refs"],
    }


def generate_minutes(
    customer_id: int,
    raw_text: str,
    visit_date: str | None = None,
    mode: str | None = None,
    history_visit_ids: list[int] | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> dict:
    """生成拜访纪要并写入档案。

    流程：按需取历史记录 → 组 prompt → 调模型 → 写入 visit 表。
    - visit_date/mode 不传时分别取今天与「线下拜访」
    - history_visit_ids：本次生成时要参考的历史记录，仅作为上下文
    - on_stage：可选的进度回调（HTTP 接口用于 SSE 阶段事件）
    - 原始文本原样入库，不做任何改写
    """
    history: list[dict] = []
    for vid in history_visit_ids or []:
        v = db.get_visit(vid)
        if not v or v.get("customer_id") != customer_id:
            return {"error": f"拜访记录不属于该客户: id={vid}"}
        history.append(v)

    _stage(on_stage, "generating")
    messages = build_minutes_prompt(raw_text, history)
    result = json_call(messages, module="minutes", schema=MinutesOut)
    if not isinstance(result, dict) or "error" in result or not result:
        return {"error": str((result or {}).get("error") or "模型未返回有效纪要，请稍后重试")}

    key_points = "；".join(result.get("沟通要点", []))
    todos = json.dumps(result.get("待办", []), ensure_ascii=False)
    next_steps = "；".join(result.get("下一步建议", []))
    visit_id = db.add_visit(
        customer_id=customer_id,
        visit_date=visit_date or _today(),
        mode=mode or "线下拜访",
        key_points=key_points,
        todos=todos,
        next_steps=next_steps,
        raw_text=raw_text,
    )

    # 说明：这里**不再自动写入检索分块**。入库由用户在界面上确认后触发
    # （见 index_visit），避免把未经整理的口述原文悄悄塞进知识库。
    return {
        "visit_id": visit_id,
        "customer_id": customer_id,
        "minutes": result,
        "raw_text": raw_text,
        "history_used": [h["id"] for h in history],
        "indexed": False,
    }


def is_visit_indexed(visit_id: int) -> bool:
    """该拜访记录是否已加入语义检索（以 SQLite 分块为准）。"""
    return index_sync.has_chunk(index_sync.visit_doc_name(visit_id))


def index_visit(visit_id: int) -> int:
    """把一条拜访记录的**纪要**加入语义检索，返回写入块数（0 表示记录不存在）。

    由界面在用户点「确认入库」时调用——**不自动执行**：纪要由模型从原话提炼，
    可能有偏差，入库前给人一次核对机会。原始记录本身不入库，只留在 SQLite。
    失败抛异常，由调用方决定提示方式。
    """
    v = db.get_visit(visit_id)
    if not v:
        return 0
    return index_sync.sync_visit_notes(v)


def unindex_visit(visit_id: int) -> None:
    """把一条拜访记录移出语义检索（记录本身保留）。"""
    index_sync.delete_visit_notes(visit_id)


def is_brief_indexed(brief_id: int) -> bool:
    """该份拜访简报是否已加入语义检索。"""
    return index_sync.has_chunk(index_sync.brief_doc_name(brief_id))


def index_brief(brief_id: int) -> int:
    """把一份拜访简报加入语义检索，返回写入块数（0 表示简报不存在）。

    与拜访纪要一样是**显式动作**：简报由模型生成，入库前让人看一眼，
    避免把不准确的准备话术当成「事实」被检索出来。
    """
    b = db.get_brief(brief_id)
    if not b:
        return 0
    c = db.get_customer(b["customer_id"]) or {}
    return index_sync.sync_brief_notes({**b, "customer_name": c.get("name")})


def unindex_brief(brief_id: int) -> None:
    """把一份拜访简报移出语义检索（简报本身保留）。"""
    index_sync.delete_brief_notes(brief_id)


def sync_brief_chunk(brief_id: int) -> None:
    """简报被编辑后，若已在检索里则重建分块；未入库的不动。"""
    import logging

    logger = logging.getLogger(__name__)
    try:
        if not is_brief_indexed(brief_id):
            return
        b = db.get_brief(brief_id)
        if not b:
            return
        c = db.get_customer(b["customer_id"]) or {}
        index_sync.sync_brief_notes({**b, "customer_name": c.get("name")})
    except Exception as e:  # 索引不同步不影响简报已保存
        logger.warning(f"拜访简报 #{brief_id} 检索分块同步失败: {e}")


def sync_customer_profile(customer_id: int) -> int:
    """重建某客户的画像分块（新增 / 编辑客户后调用），返回写入块数。

    客户画像随档案自动维护：改了医院、关注点就重建，避免检索到过期信息。
    失败抛异常，由调用方决定提示方式，不阻断保存主流程。
    """
    c = db.get_customer(customer_id)
    if not c:
        return 0
    return index_sync.sync_customer_profile(c)


def sync_visit_chunk(visit_id: int) -> None:
    """拜访纪要被编辑后，若它已在检索里，则重建分块（删旧写新）。

    从未入库的记录不会被悄悄加进去——入库是用户的显式动作。
    同步失败不阻断编辑主流程，异常吞掉记日志。
    """
    import logging

    logger = logging.getLogger(__name__)
    try:
        if not is_visit_indexed(visit_id):
            return
        v = db.get_visit(visit_id)
        if not v:
            return
        index_sync.sync_visit_notes(v)
    except Exception as e:  # 检索索引不同步不影响记录已保存
        logger.warning(f"拜访纪要 #{visit_id} 检索分块同步失败: {e}")


def _stage(cb: Callable[[str], None] | None, name: str) -> None:
    """上报阶段名；回调异常一律吞掉，进度提示不能影响生成主流程。"""
    if not cb:
        return
    try:
        cb(name)
    except Exception:
        pass


def _today() -> str:
    from datetime import date

    return date.today().isoformat()

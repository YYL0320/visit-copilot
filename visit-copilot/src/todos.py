"""待办事项的统一解析 / 序列化 / 勾选状态。

库里 visit.todos 字段是 JSON 字符串，历史上出现过三种形态：

1. 纯文本数组： ``["跟进处方", "约下次拜访"]``
2. 对象数组：   ``[{"task": "...", "owner": "...", "due": "..."}]``
3. 带完成标记： ``[{"task": "...", "done": true}]``  ← 当前写入格式

对外统一用 ``list[dict]``，每项含 task / owner / due / done 四个键。
"""
from __future__ import annotations

import json
import re

_KEYS = ("task", "owner", "due")

# 待办文本行里「到期日」的写法：任务内容 @YYYY-MM-DD
_DUE_RE = re.compile(r"\s*@\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\s*$")


def _split_task_due(line: str) -> tuple[str, str]:
    """从一行待办文本里拆出 (任务, 到期日)。支持「任务 @2026-11-20」写法。"""
    m = _DUE_RE.search(line)
    if m:
        due = m.group(1).replace("/", "-").replace(".", "-")
        return line[: m.start()].strip(), due
    return line.strip(), ""


def parse(todos_json: str | None) -> list[dict]:
    """把库里的 todos 字段解析成统一的待办列表（永远返回 list[dict]）。"""
    raw = (todos_json or "").strip()
    if not raw:
        return []

    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        # 不是合法 JSON：按纯文本逐行处理
        return _from_lines(raw)

    if not isinstance(data, list):
        return _from_lines(str(data))

    out: list[dict] = []
    for it in data:
        if isinstance(it, dict):
            task = str(it.get("task") or "").strip()
            if task:
                out.append(
                    {
                        "task": task,
                        "owner": str(it.get("owner") or "").strip(),
                        "due": str(it.get("due") or "").strip(),
                        "done": bool(it.get("done")),
                    }
                )
        else:
            line = str(it).strip()
            if line:
                out.append({"task": line, "owner": "", "due": "", "done": False})
    return out


def _from_lines(text: str) -> list[dict]:
    return [
        {"task": ln.strip(), "owner": "", "due": "", "done": False}
        for ln in text.splitlines()
        if ln.strip()
    ]


def dump(items: list[dict]) -> str:
    """把待办列表写成 JSON 字符串（只保留非空的责任人/时间）。"""
    rows: list[dict] = []
    for it in items:
        task = str(it.get("task") or "").strip()
        if not task:
            continue
        row: dict = {"task": task, "done": bool(it.get("done"))}
        for k in ("owner", "due"):
            v = str(it.get(k) or "").strip()
            if v:
                row[k] = v
        rows.append(row)
    return json.dumps(rows, ensure_ascii=False)


def merge_text(old_json: str | None, text: str) -> str:
    """用编辑框里的多行文本更新待办，同时保留同一事项已有的勾选状态。

    文本里出现的事项按顺序重建；文字完全相同的旧事项沿用其 done/owner/due。
    每行支持「任务 @YYYY-MM-DD」写法来指定到期日。
    """
    pool = parse(old_json)
    rows: list[dict] = []
    for ln in (text or "").splitlines():
        task, due = _split_task_due(ln)
        if not task:
            continue
        hit = next((p for p in pool if p["task"] == task), None)
        if hit:
            pool.remove(hit)
            row = dict(hit)
            if due:
                row["due"] = due
            rows.append(row)
        else:
            rows.append({"task": task, "owner": "", "due": due, "done": False})
    return dump(rows)


def as_text(todos_json: str | None) -> str:
    """给 prompt 用的可读文本，完成的事项前面标 [已完成]。"""
    lines = []
    for it in parse(todos_json):
        extra = "，".join(x for x in (it["owner"], it["due"]) if x)
        head = "[已完成] " if it["done"] else ""
        lines.append(f"- {head}{it['task']}" + (f"（{extra}）" if extra else ""))
    return "\n".join(lines)


def as_plain_lines(todos_json: str | None) -> list[str]:
    """给只读展示用的文本行（不含勾选状态前缀）。到期日以 @YYYY-MM-DD 附加在行尾。"""
    out = []
    for it in parse(todos_json):
        extra = "，".join(x for x in (it["owner"],) if x)
        line = it["task"] + (f"（{extra}）" if extra else "")
        if it.get("due"):
            line += f" @{it['due']}"
        out.append(line)
    return out

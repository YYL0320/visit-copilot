"""回填客户私有检索分块（客户画像 / 拜访纪要）。

为什么需要：这两类分块是后加的能力——
- 客户画像：新增 / 编辑客户时自动写入，但历史客户从没写过；
- 拜访纪要：改成「人工确认后入库」后，只在你点按钮时写，历史记录一律为空。

用法：
    python scripts/backfill_private_chunks.py            # 只补客户画像
    python scripts/backfill_private_chunks.py --visits   # 连拜访纪要一起补
    python scripts/backfill_private_chunks.py --dry-run  # 只看会写多少，不落库
    python scripts/backfill_private_chunks.py --force    # 已存在的也重建

安全约定：
- 幂等：默认跳过已有分块的记录，重复跑不会产生重复数据；
- 向量空间不一致（索引是别的模型建的）时直接中止，避免把两种向量混进同一集合；
- 只写 chunk + Chroma，不动 customer / visit 任何业务字段。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import db, index_sync  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="回填客户画像 / 拜访纪要的检索分块")
    ap.add_argument("--visits", action="store_true", help="同时回填拜访纪要分块")
    ap.add_argument("--force", action="store_true", help="已存在的分块也重建")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写入")
    args = ap.parse_args()

    state = index_sync.check(light=True)
    print(f"索引状态：{state['status']} · 已有分块 {state['db_chunks']} 条 · {state['message']}")
    if state["status"] == "mismatch" and not args.force:
        print("中止：向量空间不一致，先修复索引（重建）再回填。确认要继续请加 --force。")
        return 2

    customers = db.list_customers()
    names = {c["id"]: c["name"] for c in customers}
    visits: list[dict] = []
    if args.visits:
        for c in customers:
            visits.extend(db.list_visits(c["id"], limit=1000))
    print(f"客户 {len(customers)} 位；拜访记录 {len(visits)} 条")

    todo_c = [
        c for c in customers
        if args.force or not index_sync.has_chunk(index_sync.profile_doc_name(c["id"]))
    ]
    todo_v = [
        v for v in visits
        if args.force or not index_sync.has_chunk(index_sync.visit_doc_name(v["id"]))
    ]
    print(f"待写入：画像 {len(todo_c)} 块起 · 纪要 {len(todo_v)} 条")

    if args.dry_run:
        for c in todo_c:
            print(f"  [画像] {c['name']}（id={c['id']}）")
        for v in todo_v:
            print(f"  [纪要] #{v['id']} {v.get('visit_date') or ''} {names.get(v['customer_id'], '')}")
        print("dry-run：未写入。")
        return 0

    ok_c = ok_v = 0
    fail = 0
    for c in todo_c:
        try:
            index_sync.sync_customer_profile(c)
            ok_c += 1
        except Exception as e:
            fail += 1
            print(f"  ✗ 画像 {c['name']}: {e}")

    for v in todo_v:
        try:
            index_sync.sync_visit_notes(v)
            ok_v += 1
        except Exception as e:
            fail += 1
            print(f"  ✗ 纪要 #{v['id']}: {e}")

    after = index_sync.check(light=True)
    print(f"完成：画像 {ok_c} 位 · 纪要 {ok_v} 条 · 失败 {fail} 个")
    print(f"分块总数 {state['db_chunks']} → {after['db_chunks']}；索引状态 {after['status']}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

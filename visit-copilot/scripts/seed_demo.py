"""初始化演示数据：造 3 个演示客户，跑通一次链路。

用途：
- 初始化 SQLite 表结构
- 写入 3 个演示客户与若干拜访纪要
- 验证模型调用（离线降级或真实 API）

用法：
    python scripts/seed_demo.py            # 交互确认后执行
    python scripts/seed_demo.py --yes      # 非交互执行（CI / 脚本）
    python scripts/seed_demo.py --dry-run  # 只打印目标库与将清空的内容

注意：执行会清空业务数据（客户/拜访/点评/简报/客户分块/问答会话），保留公共知识库。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

# 使 scripts 可 import src
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import db
from src.auth import ensure_default_users
from src.config import get_settings
from src.demo_data import DEMO_CUSTOMERS, DEMO_VISITS
from src.llm import chat


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="写入 VisitCopilot 演示数据（会清空业务数据）")
    parser.add_argument("--yes", "-y", action="store_true", help="跳过交互确认")
    parser.add_argument("--dry-run", action="store_true", help="只显示目标库与影响范围，不落库")
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    db_path = get_settings().db_path
    print(f"目标数据库: {db_path}")
    print("将清空: 客户 / 拜访 / 点评 / 简报 / 客户私有分块 / 问答会话（公共知识库保留）")
    if args.dry_run:
        print("dry-run：未做任何改动")
        return
    if not args.yes:
        if not sys.stdin.isatty():
            print("非交互环境请显式加 --yes，已退出。")
            sys.exit(1)
        if input("确认继续？输入 yes 回车: ").strip().lower() != "yes":
            print("已取消")
            return

    print("\n=== 1. 初始化数据库（重置） ===")
    db.init_db()
    db.reset_db()
    ensure_default_users()
    print("数据库表结构就绪，业务数据已清空")

    # 多角色后客户必须有归属，否则代表登录后看不到任何客户
    rep = db.get_user_by_username("rep")
    owner_id = rep["id"] if rep else None

    print("\n=== 2. 写入演示客户 ===")
    cid_map = {}
    for c in DEMO_CUSTOMERS:
        cid = db.upsert_customer({**c, "owner_id": owner_id})
        cid_map[c["name"]] = cid
        print(f"客户: {c['name']} (id={cid}, owner={owner_id})")

    print("\n=== 3. 写入演示拜访纪要 ===")
    for v in DEMO_VISITS:
        cid = cid_map[v["name"]]
        db.add_visit(
            customer_id=cid,
            visit_date=v["visit_date"],
            mode=v["mode"],
            key_points=v["key_points"],
            todos=v["todos"],
            next_steps=v["next_steps"],
            raw_text=v["raw_text"],
        )
        print(f"纪要: {v['name']} @ {v['visit_date']}")

    print("\n=== 4. 验证模型调用 ===")
    try:
        reply = chat(
            [
                {"role": "system", "content": "你是医药代表的拜访助手，回答需简洁、合规。"},
                {"role": "user", "content": "用一句话说明拜访前应做哪些准备。"},
            ],
            module="seed_demo",
        )
        print(f"模型回复: {reply}")
    except Exception as e:  # 模型不可用不应让造数流程整体失败
        print(f"模型调用失败（不影响已造数据）: {e}")

    print("\n=== 完成 ===")
    print(f"客户数: {len(db.list_customers())}")
    print(f"拜访纪要数(张伟): {len(db.list_visits(cid_map['张伟']))}")


if __name__ == "__main__":
    main()

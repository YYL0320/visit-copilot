"""初始化演示数据：造 3 个演示客户，跑通一次链路。

用途：
- 初始化 SQLite 表结构
- 写入 3 个演示客户与若干拜访纪要
- 验证模型调用（离线降级或真实 API）

用法：python scripts/seed_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

# 使 scripts 可 import src
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import db
from src.llm import chat

# 演示客户
DEMO_CUSTOMERS = [
    {
        "name": "张伟",
        "hospital": "市第一人民医院",
        "department": "心内科",
        "title": "主任医师",
        "focus": "用药安全性,患者依从性,循证数据",
        "notes": "关注长期疗效数据，偏好学术文献交流",
    },
    {
        "name": "李娜",
        "hospital": "市中心医院",
        "department": "呼吸科",
        "title": "副主任医师",
        "focus": "竞品对比,价格,用法用量",
        "notes": "对价格敏感，需提前准备可客观比较的资料",
    },
    {
        "name": "王强",
        "hospital": "市第二人民医院",
        "department": "内分泌科",
        "title": "主治医师",
        "focus": "患者教育,指南更新",
        "notes": "重视患者沟通，关注最新诊疗指南",
    },
]

# 演示拜访纪要
DEMO_VISITS = [
    {
        "name": "张伟",
        "visit_date": "2026-11-10",
        "mode": "线下",
        "key_points": "讨论了患者随访方案，医生关注安全性数据",
        "todos": '[{"task":"补充长期疗效文献","owner":"我","due":"2026-11-20"}]',
        "next_steps": "下次带循证数据并预约半小时学术交流",
        "raw_text": "张伟医生提到患者联系电话13800138000，希望后续提供随访资料",
    },
    {
        "name": "李娜",
        "visit_date": "2026-11-08",
        "mode": "电话",
        "key_points": "询问价格与竞品差异",
        "todos": '[{"task":"整理客观比较资料","owner":"我","due":"2026-11-15"}]',
        "next_steps": "准备可比较的剂型/规格/用法资料，避免疗效优劣结论",
        "raw_text": "",
    },
    {
        "name": "王强",
        "visit_date": "2026-11-05",
        "mode": "线下",
        "key_points": "交流最新指南更新要点",
        "todos": '[{"task":"发送指南原文链接","owner":"我","due":"2026-11-12"}]',
        "next_steps": "确认患者教育材料的适用性",
        "raw_text": "",
    },
]


def main() -> None:
    print("=== 1. 初始化数据库（重置） ===")
    db.init_db()
    db.reset_db()
    print("数据库表结构就绪，数据已清空")

    print("\n=== 2. 写入演示客户 ===")
    cid_map = {}
    for c in DEMO_CUSTOMERS:
        cid = db.upsert_customer(c)
        cid_map[c["name"]] = cid
        print(f"客户: {c['name']} (id={cid})")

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

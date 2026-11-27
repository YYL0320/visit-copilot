"""演示数据定义：本地造数脚本与云端首次启动引导共用。

放在 `src/` 而不是 `scripts/`，是为了让应用运行时（Streamlit Cloud 无持久化磁盘）
也能在没有脚本入口的情况下导入同一份数据，避免两处各维护一套。
"""
from __future__ import annotations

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

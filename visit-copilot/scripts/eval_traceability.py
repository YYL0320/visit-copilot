"""答案可溯源率评估：判定知识问答输出是否带「文档名+位置」引用。

口径（product/metrics/tracking-spec.md）：带引用答案数 / 总问答数，目标 ≥90%。

做法：用 30 题知识库问答集跑 Agent，逐条判断答案里是否出现某个已入库文档名
（引用格式见 src/prompts/qa.py：回答时标注出处「文档名+章节」）。

用法：
    python scripts/eval_traceability.py               # 全部 30 题
    python scripts/eval_traceability.py --limit 10    # 只跑前 10 题
    python scripts/eval_traceability.py --json        # 输出机器可读结果

前置：知识库已入库（「我的数据 → 导入资料」），且 .env 配好 LLM API Key。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Windows 控制台默认 GBK，✓/✗ 等符号会抛 UnicodeEncodeError；统一按 UTF-8 输出
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# 30 题知识库问答集：覆盖流程 / FAQ / 模板 / 合规 / 异议处理等
QUESTIONS: list[str] = [
    "医生觉得现在的方案挺好，不想换新药怎么办",
    "能不能把患者的录音丢到网上的转写工具里",
    "写结论时说我这个药一定能治好可以吗",
    "第一次见这位主任怎么开口才不尴尬",
    "拜访结束当天还需要做什么",
    "资料改版以后怎么避免同事还在用旧说法",
    "整个系统要怎么备份才安全",
    "怎么确认我写的东西没有违规表述",
    "合规红线有哪些",
    "异议处理怎么做",
    "拜访前需要准备什么",
    "待办事项怎么记录",
    "下一步建议怎么写",
    "这周要去见一位对价格有顾虑的主任，我应该怎么谈",
    "客户问我要一份能证明权威性的资料，我怎么找依据",
    "我需要把这次沟通整理成结构化记录，模板里要填哪些部分",
    "团队成员对同一个问题说法不一致，该以哪份为准",
    "客户的个人信息和病历号留存有什么要求",
    "拜访记录的模板包含哪几个部分",
    "如何给客户留一个可执行的下一步",
    "药品的合规宣传要注意什么",
    "怎么处理医生的异议",
    "拜访流程的第一步是什么",
    "系统数据安全要注意哪些",
    "拜访后的复盘流程包含什么",
    "如何确认材料没有违规表述",
    "内部流程里拜访前准备有哪些",
    "病历号和个人信息怎么存才合规",
    "拜访时怎么介绍自己",
    "会议纪要该怎么整理",
]


def _doc_names() -> list[str]:
    """已入库的公共文档名（知识库问答的合法引用来源）。"""
    from src import db

    rows = db.all_chunks(public_only=True, include_vec=False)
    return sorted({r["doc_name"] for r in rows if r.get("doc_name")})


def _citation_tokens(doc_names: list[str]) -> list[str]:
    """用于判定的引用关键词。

    模型经常写「《demo_FAQ · 三、合规红线》」而省略 `.md` 扩展名，
    所以同时接受完整文件名与去扩展名的主干（stem），长词优先匹配。
    """
    tokens: set[str] = set()
    for name in doc_names:
        if not name:
            continue
        tokens.add(name)
        stem = Path(name).stem
        if stem:
            tokens.add(stem)
    return sorted(tokens, key=len, reverse=True)


def _has_citation(answer: str, tokens: list[str]) -> bool:
    return any(tok and tok in answer for tok in tokens)


def main() -> int:
    ap = argparse.ArgumentParser(description="答案可溯源率评估")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 题（0=全部）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    from src import db
    from src.agent import run_agent

    db.init_db()
    names = _doc_names()
    if not names:
        print("知识库为空：请先「我的数据 → 导入资料」上传文档，再跑本脚本。")
        return 2
    tokens = _citation_tokens(names)

    questions = QUESTIONS[: args.limit] if args.limit > 0 else QUESTIONS
    preview = ", ".join(names[:5]) + ("…" if len(names) > 5 else "")
    print("=== 答案可溯源率 ===")
    print(f"  文档数：{len(names)}（{preview}）")
    print(f"  问题数：{len(questions)}")
    print()

    cited = 0
    per_q = []
    for i, q in enumerate(questions, 1):
        answer, _trace = run_agent(q, role=None)
        ok = _has_citation(answer, tokens)
        cited += 1 if ok else 0
        per_q.append({"q": q, "cited": ok, "answer": (answer or "")[:120]})
        print(f"  [{'✓' if ok else '✗'}] {q[:26]:28s} → {'带引用' if ok else '未带引用'}")

    rate = cited / len(questions) if questions else 0.0
    print()
    print(f"  溯源率：{rate * 100:.1f}%（{cited}/{len(questions)}）　目标 ≥90%")

    if args.json:
        print(json.dumps(
            {"traceability": rate, "cited": cited, "total": len(questions),
             "per_question": per_q},
            ensure_ascii=False, indent=2,
        ))
    return 0 if rate >= 0.9 else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""检索效果评估：给「向量 / BM25 / RRF / 精排」各自的贡献一个可复现的数字。

为什么要这个脚本：
之前的「同义句 0.53 > 无关句 0.31」只是两组句子对的余弦值，既没有标注集，
也没有召回指标，撑不起「精排提升 X%」这种结论。这里用固定标注集做消融对比。

标注集设计（33 条）：
- paraphrase：口语化改写，不共用原文档关键词 —— 考验语义召回
- keyword：直接命中术语 —— 考验 BM25
- long：一整句真实场景描述 —— 考验融合与精排

覆盖三份演示语料（demo_FAQ / demo_内部流程 / demo_拜访记录模板）的全部章节，
避免只测 FAQ 前几节、让指标虚高。

判定标准：检索结果命中任一 gold（doc_name 相同且 page 包含指定子串）即算相关。
指标：Recall@5（召回率）、MRR@10（首个相关项排名倒数）、nDCG@5（排序质量）。

用法：
    python scripts/eval_retrieval.py                # 全部策略
    python scripts/eval_retrieval.py --no-rerank    # 跳过精排（省 API 调用）
    python scripts/eval_retrieval.py --json         # 输出机器可读结果
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# ---- 标注集 ----
# golds 里 (文档名, page 子串)；page 用的是入库时记录的标题路径
EVAL_SET: list[dict] = [
    # --- 口语化改写（考验语义召回，几乎不含原文关键词）---
    {
        "q": "医生觉得现在的方案挺好，不想换新药怎么办",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "二、异议处理")],
    },
    {
        "q": "能不能把患者的录音丢到网上的转写工具里",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "三、合规红线")],
    },
    {
        "q": "写结论时说我这个药一定能治好可以吗",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "三、合规红线")],
    },
    {
        "q": "第一次见这位主任怎么开口才不尴尬",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "四、话术要点")],
    },
    {
        "q": "拜访结束当天还需要做什么",
        "kind": "paraphrase",
        "golds": [("demo_内部流程.md", "二、拜访后复盘流程")],
    },
    {
        "q": "资料改版以后怎么避免同事还在用旧说法",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "五、流程与协作")],
    },
    {
        "q": "整个系统要怎么备份才安全",
        "kind": "paraphrase",
        "golds": [
            ("demo_FAQ.md", "六、系统使用"),
            ("demo_内部流程.md", "五、系统与数据安全"),
        ],
    },
    {
        "q": "怎么确认我写的东西没有违规表述",
        "kind": "paraphrase",
        "golds": [
            ("demo_拜访记录模板.md", "六、合规自查"),
            ("demo_FAQ.md", "三、合规红线"),
        ],
    },
    # --- 术语直击（考验 BM25）---
    {"q": "合规红线", "kind": "keyword", "golds": [("demo_FAQ.md", "三、合规红线")]},
    {"q": "异议处理", "kind": "keyword", "golds": [("demo_FAQ.md", "二、异议处理")]},
    {
        "q": "拜访前准备",
        "kind": "keyword",
        "golds": [
            ("demo_FAQ.md", "一、拜访前准备"),
            ("demo_内部流程.md", "一、拜访前准备流程"),
        ],
    },
    {
        "q": "待办",
        "kind": "keyword",
        "golds": [
            ("demo_拜访记录模板.md", "四、遗留问题"),
            ("demo_FAQ.md", "五、流程与协作"),
        ],
    },
    {
        "q": "下一步建议",
        "kind": "keyword",
        "golds": [("demo_拜访记录模板.md", "五、下一步建议")],
    },
    # --- 长句真实场景（考验融合与精排）---
    {
        "q": "这周要去见一位对价格有顾虑的主任，我应该怎么谈",
        "kind": "long",
        "golds": [("demo_FAQ.md", "二、异议处理")],
    },
    {
        "q": "客户问我要一份能证明权威性的资料，我怎么找依据",
        "kind": "long",
        "golds": [("demo_FAQ.md", "二、异议处理")],
    },
    {
        "q": "我需要把这次沟通整理成结构化记录，模板里要填哪些部分",
        "kind": "long",
        "golds": [
            ("demo_拜访记录模板.md", "一、基本信息"),
            ("demo_拜访记录模板.md", "二、沟通要点"),
        ],
    },
    {
        "q": "团队成员对同一个问题说法不一致，该以哪份为准",
        "kind": "long",
        "golds": [("demo_FAQ.md", "五、流程与协作")],
    },
    {
        "q": "客户的个人信息和病历号留存有什么要求",
        "kind": "long",
        "golds": [
            ("demo_FAQ.md", "三、合规红线"),
            ("demo_内部流程.md", "五、系统与数据安全"),
        ],
    },
    # --- 第二轮扩充：覆盖内部流程与记录模板，补齐长尾章节 ---
    {
        "q": "主任说这周太忙，让我过段时间再来",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "二、异议处理")],
    },
    {
        "q": "能不能跟客户说我们的药比别家的强",
        "kind": "paraphrase",
        "golds": [
            ("demo_FAQ.md", "三、合规红线"),
            ("demo_FAQ.md", "二、异议处理"),
        ],
    },
    {
        "q": "患者的名字和住院号录进系统前要先做什么",
        "kind": "paraphrase",
        "golds": [
            ("demo_FAQ.md", "三、合规红线"),
            ("demo_内部流程.md", "五、系统与数据安全"),
        ],
    },
    {
        "q": "聊完客户过了一周才补记录来得及吗",
        "kind": "paraphrase",
        "golds": [("demo_内部流程.md", "二、拜访后复盘流程")],
    },
    {
        "q": "以后换成别的大模型，我之前的记录会不会乱",
        "kind": "paraphrase",
        "golds": [("demo_FAQ.md", "六、系统使用")],
    },
    {
        "q": "脱敏",
        "kind": "keyword",
        "golds": [
            ("demo_FAQ.md", "三、合规红线"),
            ("demo_内部流程.md", "五、系统与数据安全"),
        ],
    },
    {
        "q": "开场白",
        "kind": "keyword",
        "golds": [("demo_FAQ.md", "四、话术要点")],
    },
    {
        "q": "资料管理",
        "kind": "keyword",
        "golds": [("demo_内部流程.md", "四、资料管理流程")],
    },
    {
        "q": "客户关注点",
        "kind": "keyword",
        "golds": [
            ("demo_拜访记录模板.md", "三、客户关注点"),
            ("demo_FAQ.md", "五、流程与协作"),
        ],
    },
    {
        "q": "版本",
        "kind": "keyword",
        "golds": [
            ("demo_FAQ.md", "五、流程与协作"),
            ("demo_内部流程.md", "四、资料管理流程"),
        ],
    },
    {
        "q": "明天第一次单独拜访，从哪几步开始准备比较稳妥",
        "kind": "long",
        "golds": [
            ("demo_FAQ.md", "一、拜访前准备"),
            ("demo_内部流程.md", "一、拜访前准备流程"),
        ],
    },
    {
        "q": "主任问我这个药是不是百分之百有效，我该怎么回答",
        "kind": "long",
        "golds": [("demo_FAQ.md", "三、合规红线")],
    },
    {
        "q": "上次答应客户的事忘了跟进，怎么保证下次不漏",
        "kind": "long",
        "golds": [
            ("demo_FAQ.md", "五、流程与协作"),
            ("demo_拜访记录模板.md", "四、遗留问题"),
        ],
    },
    {
        "q": "录音会不会被传到云端，患者的隐私安全吗",
        "kind": "long",
        "golds": [
            ("demo_内部流程.md", "五、系统与数据安全"),
            ("demo_FAQ.md", "三、合规红线"),
        ],
    },
    {
        "q": "见完客户要填哪些栏位，怎么能不漏关键信息",
        "kind": "long",
        "golds": [
            ("demo_拜访记录模板.md", "一、基本信息"),
            ("demo_拜访记录模板.md", "二、沟通要点"),
        ],
    },
]


def _hit(item: dict, golds: list[tuple[str, str]]) -> bool:
    name = item.get("doc_name") or ""
    page = item.get("page") or ""
    return any(name == d and sub in page for d, sub in golds)


def _dcg(gains: list[int]) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def evaluate(strategy: str, top_k: int, use_rerank: bool | None) -> dict:
    from src import db, rag

    # 标注是按「节」给的（如「二、异议处理」），而一节能切成多个分块。
    # nDCG 的理想排序必须按「语料里实际有多少个相关分块」来算，否则 IDCG 偏小、
    # nDCG 会算出 >1 的假数字（第一版就踩了这个坑）。
    all_chunks = db.all_chunks()
    rel_count: dict[str, int] = {}
    for case in EVAL_SET:
        rel_count[case["q"]] = sum(
            1
            for c in all_chunks
            if any(
                c["doc_name"] == d and sub in (c["page"] or "")
                for d, sub in case["golds"]
            )
        )

    per_query = []
    for case in EVAL_SET:
        results = rag.search(
            case["q"], top_k=top_k, strategy=strategy, use_rerank=use_rerank
        )
        flags = [_hit(r, case["golds"]) for r in results]

        # Recall@5：前 5 条命中了几「节」（分母是这个 query 的 gold 节数）
        seen = set()
        for rank, r in enumerate(results[:5]):
            for g in case["golds"]:
                if _hit(r, [g]):
                    seen.add(g)
        recall5 = len(seen) / len(case["golds"])

        # MRR@10：首个相关项的位置
        rr = 0.0
        for rank, flag in enumerate(flags[:10]):
            if flag:
                rr = 1.0 / (rank + 1)
                break

        # nDCG@5：二值增益，IDCG 按语料中该节的实际分块数封顶到 5
        gains = [1 if f else 0 for f in flags[:5]]
        n_rel = min(rel_count[case["q"]], 5)
        ideal = [1] * n_rel + [0] * (5 - n_rel)
        ndcg5 = _dcg(gains) / _dcg(ideal) if _dcg(ideal) > 0 else 0.0

        per_query.append(
            {
                "q": case["q"],
                "kind": case["kind"],
                "recall5": recall5,
                "rr": rr,
                "ndcg5": ndcg5,
                "top1": results[0]["doc_name"] + " | " + results[0]["page"] if results else "-",
                "n_results": len(results),
            }
        )

    n = len(per_query)
    summary = {
        "strategy": strategy,
        "rerank": use_rerank,
        "recall@5": sum(q["recall5"] for q in per_query) / n,
        "mrr@10": sum(q["rr"] for q in per_query) / n,
        "ndcg@5": sum(q["ndcg5"] for q in per_query) / n,
        "per_query": per_query,
    }
    # 分场景看差异：语义改写看向量，术语看 BM25
    for kind in ("paraphrase", "keyword", "long"):
        rows = [q for q in per_query if q["kind"] == kind]
        if rows:
            summary[f"recall@5/{kind}"] = sum(r["recall5"] for r in rows) / len(rows)
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="检索效果评估（消融对比）")
    ap.add_argument("--top-k", type=int, default=10, help="每次检索返回条数（默认 10）")
    ap.add_argument("--no-rerank", action="store_true", help="不测「混合+精排」这一档")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--verbose", action="store_true", help="打印每条 query 的明细")
    ap.add_argument(
        "--min-ndcg",
        type=float,
        default=None,
        help="最低 nDCG@5 门槛；任一策略不达标则退出码 1（CI 用，本地默认不校验）",
    )
    args = ap.parse_args()

    from src import db, index_sync, embedding, vector_store

    db.init_db()

    info = index_sync.check()
    vec_ok = info["status"] == "ok"
    print("=== 环境 ===")
    print(f"  embedding 后端 : {embedding.embedding_backend()}")
    print(f"  向量库         : {vector_store.backend_name()} / {info['collection'] or '-'} "
          f"（{info['chroma_count']} 条）")
    print(f"  索引一致性     : {info['status']} - {info['message']}")
    print(f"  精排           : {'可用' if _rerank_ok() else '不可用（跳过该档）'}")
    print(f"  标注集         : {len(EVAL_SET)} 条")
    if not vec_ok:
        print("\n[警告] 索引不一致，向量档的结果不可信。请先跑 rebuild_vectors.py")

    runs: list[dict] = []
    plans = [("bm25", False), ("vector", False), ("hybrid", False)]
    if not args.no_rerank and _rerank_ok():
        plans.append(("hybrid", True))

    print("\n=== 评估 ===")
    for strategy, use_rr in plans:
        label = strategy + ("+rerank" if use_rr else "")
        print(f"  跑 {label} ...", end="", flush=True)
        runs.append(evaluate(strategy, args.top_k, True if use_rr else False))
        runs[-1]["label"] = label
        print(" 完成")

    gate_failed = False
    if args.min_ndcg is not None:
        best = max(r["ndcg@5"] for r in runs)
        gate_failed = best < args.min_ndcg
        if gate_failed:
            print(
                f"\n[未达标] 最高 nDCG@5={best:.3f} < 门槛 {args.min_ndcg:.3f}",
                file=sys.stderr,
            )
        else:
            print(f"\n[达标] 最高 nDCG@5={best:.3f} ≥ 门槛 {args.min_ndcg:.3f}")

    if args.json:
        print(json.dumps(runs, ensure_ascii=False, indent=2))
        return 1 if gate_failed else 0

    base = next(r for r in runs if r["strategy"] == "bm25")
    print("\n=== 结果 ===")
    head = f"{'策略':<16}{'Recall@5':>10}{'MRR@10':>9}{'nDCG@5':>9}{'vs BM25':>10}"
    print(head)
    print("-" * len(head))
    for r in runs:
        delta = (r["ndcg@5"] - base["ndcg@5"]) / base["ndcg@5"] * 100 if base["ndcg@5"] else 0.0
        mark = "" if r is base else f"{delta:+.1f}%"
        print(
            f"{r['label']:<16}{r['recall@5']:>10.3f}{r['mrr@10']:>9.3f}"
            f"{r['ndcg@5']:>9.3f}{mark:>10}"
        )

    print("\n=== 分场景 Recall@5（看各策略擅长什么）===")
    head2 = f"{'策略':<16}{'语义改写':>10}{'术语':>8}{'长句':>8}"
    print(head2)
    print("-" * len(head2))
    for r in runs:
        print(
            f"{r['label']:<16}"
            f"{r.get('recall@5/paraphrase', 0):>10.3f}"
            f"{r.get('recall@5/keyword', 0):>8.3f}"
            f"{r.get('recall@5/long', 0):>8.3f}"
        )

    if args.verbose:
        print("\n=== 明细（BM25 vs 混合+精排）===")
        last = runs[-1]
        for a, b in zip(base["per_query"], last["per_query"]):
            flag = "" if b["ndcg5"] >= a["ndcg5"] else "  ↓"
            print(f"[{a['kind']:10s}] {a['q'][:28]:30s} "
                  f"bm25={a['ndcg5']:.2f} -> {last['label']}={b['ndcg5']:.2f}{flag}")

    return 0


def _rerank_ok() -> bool:
    try:
        from src.rerank import rerank_available

        return rerank_available()
    except Exception:
        return False


if __name__ == "__main__":
    raise SystemExit(main())

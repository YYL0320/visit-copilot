"""生成质量评估：LLM-as-judge 打分 + 引用率 + 忠实度。

与 eval_retrieval.py 互补：
- eval_retrieval 只测「找得准不准」
- 本脚本测「答得好不好」：给定检索结果后，答案是否只依据资料（忠实度）、是否回应问题（相关性）、
  是否带出处（引用率）

做法：对每道题先检索 top_k，再用一次 chat 生成答案，最后让模型按 JSON 结构打分（json_call + schema）。
标注集复用 eval_retrieval.EVAL_SET，默认只跑前 8 题以控制成本。

用法：
    python scripts/eval_quality.py                 # 前 8 题
    python scripts/eval_quality.py --limit 18      # 全部
    python scripts/eval_quality.py --json          # 机器可读输出

前置：知识库已入库，.env 配好 LLM API Key。
结果同时写一份到 ../product/metrics/eval-quality.json。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

# Windows 控制台默认 GBK，✓/✗ 会抛 UnicodeEncodeError
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from eval_retrieval import EVAL_SET  # noqa: E402
from eval_traceability import _citation_tokens, _doc_names, _has_citation  # noqa: E402

ANSWER_SYSTEM = """你是医药代表的拜访助手。只依据给定资料回答问题。
要求：
1. 不补充资料之外的任何事实，资料不足就回答「未找到相关信息」。
2. 引用资料时标注出处，格式「出处：<文档文件名> · <章节>」。
3. 语言简洁、专业，不做疗效承诺、不贬损竞品。"""

JUDGE_SYSTEM = """你是严格的 RAG 质量评测员。根据「资料」「问题」「答案」打两个 0-1 的分：
1. faithfulness：答案中的事实是否全部能由资料支持。完全有据给 1，出现资料外的编造给 0。
2. relevance：答案是否直接回应问题。完全回应给 1，答非所问给 0。
只输出 JSON，不要解释，不要输出其他字段。"""


def _context(refs: list[dict]) -> str:
    text = "\n".join(
        f"- [{r.get('doc_name')} | {r.get('page')}] {r.get('content', '')}" for r in refs
    )
    return text or "（无检索结果）"


def _answer(question: str, refs: list[dict]) -> str:
    from src.llm import chat, _offline_notice  # noqa: PLC0415

    messages = [
        {"role": "system", "content": ANSWER_SYSTEM},
        {
            "role": "user",
            "content": f"【资料】\n{_context(refs)}\n\n【问题】{question}",
        },
    ]
    answer = chat(messages, temperature=0.2, module="eval_quality_answer")
    if answer == _offline_notice:
        raise RuntimeError("未配置 LLM API Key，无法做生成质量评估")
    return answer


def _judge(question: str, answer: str, refs: list[dict]) -> dict | None:
    from src.llm import json_call  # noqa: PLC0415
    from src.schemas import JudgeOut  # noqa: PLC0415

    messages = [
        {"role": "system", "content": JUDGE_SYSTEM},
        {
            "role": "user",
            "content": (
                f"【资料】\n{_context(refs)}\n\n【问题】{question}\n\n【答案】\n{answer}"
            ),
        },
    ]
    result = json_call(messages, module="eval_quality_judge", schema=JudgeOut)
    if not isinstance(result, dict) or "error" in result:
        return None
    return {
        "faithfulness": _clamp(result.get("faithfulness")),
        "relevance": _clamp(result.get("relevance")),
        "reason": str(result.get("reason") or "")[:120],
    }


def _clamp(value) -> float:
    """模型可能给 0-100，统一压到 0-1。"""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    if num > 1:
        num = num / 100 if num <= 100 else 1.0
    return max(0.0, min(1.0, num))


def main() -> int:
    ap = argparse.ArgumentParser(description="生成质量评估（LLM-as-judge）")
    ap.add_argument("--limit", type=int, default=8, help="跑前 N 题（0=全部，默认 8）")
    ap.add_argument("--top-k", type=int, default=5, help="检索条数（默认 5）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--out", type=Path, default=None, help="结果写入文件（默认 product/metrics/...）")
    ap.add_argument("--min-faithfulness", type=float, default=0.7, help="忠实度下限")
    ap.add_argument("--min-citation", type=float, default=0.9, help="引用率下限")
    args = ap.parse_args()

    from src import db, rag  # noqa: PLC0415

    db.init_db()
    names = _doc_names()
    if not names:
        print("知识库为空：请先导入资料，再跑本脚本。")
        return 2
    tokens = _citation_tokens(names)

    cases = EVAL_SET if args.limit <= 0 else EVAL_SET[: args.limit]
    print("=== 生成质量评估 ===")
    print(f"  文档数：{len(names)}　题目数：{len(cases)}　top_k：{args.top_k}")
    print()

    rows: list[dict] = []
    for i, case in enumerate(cases, 1):
        q = case["q"]
        refs = rag.search(q, top_k=args.top_k, use_rerank=False)
        answer = _answer(q, refs)
        cited = _has_citation(answer, tokens)
        score = _judge(q, answer, refs)
        if score is None:
            print("评测模型调用失败（检查 API Key / 网络），已中止。")
            return 2
        rows.append(
            {
                "q": q,
                "kind": case["kind"],
                "cited": cited,
                "faithfulness": score["faithfulness"],
                "relevance": score["relevance"],
                "reason": score["reason"],
                "answer": answer[:160],
            }
        )
        print(
            f"  [{i}/{len(cases)}] 忠实 {score['faithfulness']:.2f} · "
            f"相关 {score['relevance']:.2f} · 引用 {'✓' if cited else '✗'}  {q[:24]}"
        )

    n = len(rows)
    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "n": n,
        "top_k": args.top_k,
        "faithfulness": sum(r["faithfulness"] for r in rows) / n,
        "relevance": sum(r["relevance"] for r in rows) / n,
        "citation_rate": sum(1 for r in rows if r["cited"]) / n,
        "per_question": rows,
    }

    print()
    print(f"  忠实度：{summary['faithfulness']:.3f}（目标 ≥{args.min_faithfulness}）")
    print(f"  相关性：{summary['relevance']:.3f}")
    print(f"  引用率：{summary['citation_rate'] * 100:.1f}%（目标 ≥{args.min_citation * 100:.0f}%）")

    out = args.out or (HERE.parent.parent / "product" / "metrics" / "eval-quality.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果已写入 {out}")

    if args.json:
        print(json.dumps({k: v for k, v in summary.items() if k != "per_question"}, ensure_ascii=False, indent=2))

    ok = (
        summary["faithfulness"] >= args.min_faithfulness
        and summary["citation_rate"] >= args.min_citation
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

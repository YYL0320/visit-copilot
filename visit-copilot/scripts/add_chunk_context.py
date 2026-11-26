"""给存量分块的正文补上「文档 · 章节」上下文前缀。

为什么要补：
分块时标题只写进了 `page` 元数据，而 `page` 不参与向量计算。
最短的块只有 20 字（「- 本次沟通的主要议题与结论（分条列出）」），
脱离标题就是一句无主语的残句——向量表达不出它属于哪份文档的哪一节，
块内指代（「该方法」「上述」）也无从解析。

`ingest.py` 已经改成入库即带前缀，但**存量分块不会自动更新**
（rebuild_vectors.py 只按现有正文重算向量，不会重新切块）。所以用本脚本补。

做三件事，幂等可重复跑：
1. 读出所有知识库文档分块，跳过已经是新格式的
2. 正文前拼「【文档名 · 章节】」，按新正文重算向量
3. SQLite 与 Chroma 同步更新（正文和向量必须一起改，否则排序与内容错位）

不处理 customer_profile / visit_note：这两类正文本身就是
「客户画像：张伟，…」「拜访纪要：2026-11-23·线下拜访。」这样的完整句子，
主语已经在了，再加前缀只是噪声。

用法：
    python scripts/add_chunk_context.py --dry-run   # 只看会改什么
    python scripts/add_chunk_context.py             # 实际执行
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 正文本身已自足、不需要补前缀的分块类型
_SELF_CONTAINED = ("customer_profile", "visit_note")


def main() -> int:
    ap = argparse.ArgumentParser(description="给存量分块补上下文前缀")
    ap.add_argument("--dry-run", action="store_true", help="只报告，不写库")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条（0 = 全部，调试用）")
    args = ap.parse_args()

    from src import db, index_sync, vector_store
    from src.embedding import embed_many, embedding_backend
    from src.ingest import _with_context

    db.init_db()

    print("=== 环境 ===")
    print(f"  embedding 后端 : {embedding_backend()}")
    print(f"  索引指纹       : {index_sync.stored_signature() or '(无)'}")
    print(f"  向量库         : {vector_store.backend_name()}")

    # 指纹不一致时改正文，会让两种向量混进同一集合，检索彻底失真——先拦住
    if not index_sync.vector_space_ok():
        print("\n[中止] 索引指纹与当前 embedding 后端不一致。")
        print("  请先跑 python scripts/rebuild_vectors.py 把索引修好，再补前缀。")
        return 2

    all_chunks = db.all_chunks()
    targets = [c for c in all_chunks if (c.get("doc_type") or "") not in _SELF_CONTAINED]
    if args.limit:
        targets = targets[: args.limit]

    todo = [
        (c, _with_context(c["doc_name"], c.get("page") or "", c.get("content") or ""))
        for c in targets
    ]
    todo = [(c, new) for c, new in todo if new != (c.get("content") or "")]

    print("\n=== 计划 ===")
    print(f"  分块总数       : {len(all_chunks)}")
    print(f"  参与补前缀     : {len(targets)}（已排除客户画像 / 拜访纪要）")
    print(f"  需要改         : {len(todo)}")
    print(f"  已是新格式     : {len(targets) - len(todo)}")

    if not todo:
        print("\n全部已是新格式，无需处理。")
        return 0

    print("\n=== 样例 ===")
    for c, new in todo[:3]:
        print(f"  #{c['id']}  {c['doc_name']} | {c.get('page') or '(无章节)'}")
        print(f"    旧: {(c.get('content') or '')[:56]}")
        print(f"    新: {new[:72]}")
    if len(todo) > 3:
        print(f"  …另有 {len(todo) - 3} 条")

    if args.dry_run:
        print("\n[dry-run] 未写入。确认无误后去掉 --dry-run 执行。")
        return 0

    print("\n=== 写入 ===")
    texts = [new for _c, new in todo]
    vecs = embed_many(texts)

    rows = []
    for (c, new), vec in zip(todo, vecs):
        db.update_chunk_text(c["id"], new, json.dumps(vec))
        rows.append(
            {
                "id": c["id"],
                "doc_name": c["doc_name"],
                "doc_type": c["doc_type"],
                "page": c.get("page") or "",
                "content": new,
                "vec": vec,
                "customer_id": c.get("customer_id"),
            }
        )

    n_vec = vector_store.upsert(rows) if vector_store.available() else 0
    print(f"  SQLite 已更新  : {len(todo)} 条")
    print(f"  Chroma 已同步  : {n_vec} 条" + ("（向量库不可用，仅 SQLite 生效）" if not n_vec else ""))

    info = index_sync.check(light=True)
    print(f"\n  分块数 / 索引数 : {info['db_chunks']} / {info['chroma_count']}")
    print(f"  索引状态       : {info['status']} - {info['message']}")
    print("\n=== 完成 ===")
    print("  建议接着跑 python scripts/eval_retrieval.py 对比补前缀前后的检索指标。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

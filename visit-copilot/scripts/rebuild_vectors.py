"""重建向量索引（不重新解析文档，只按现有分块重算向量并重建向量库）。

什么时候用：
- 首次启用 bge 语义向量（从哈希切到 bge）
- 在 bge / hash 之间来回切换
- 换 Chroma collection、索引损坏、或 SQLite 里 chunk 与向量库不一致

用法：
    python scripts/rebuild_vectors.py                  # 用当前配置的后端
    python scripts/rebuild_vectors.py --backend bge    # 强制用 bge 重建
    python scripts/rebuild_vectors.py --no-verify      # 跳过自检

注意：重建前请先停掉正在运行的 Streamlit，避免 SQLite / Chroma 并发写。
"""
from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _cos(a: list[float], b: list[float]) -> float:
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def main() -> int:
    ap = argparse.ArgumentParser(description="重建向量索引")
    ap.add_argument("--backend", choices=["auto", "bge", "hash"], default="",
                    help="临时覆盖 embedding_backend（不写回 .env）")
    ap.add_argument("--no-verify", action="store_true", help="跳过重建后的自检")
    ap.add_argument("--force", action="store_true",
                    help="允许用降级后的后端覆盖已有的 bge 索引（会破坏语义检索）")
    args = ap.parse_args()

    # 必须在 import src.* 之前设置，否则 get_settings() 已缓存旧值
    if args.backend:
        os.environ["EMBEDDING_BACKEND"] = args.backend

    from src import db, index_sync, ingest, rag, vector_store
    from src.embedding import bge_available, embed, embedding_backend

    db.init_db()

    print("=== 1. 环境检查 ===")
    backend = embedding_backend()
    print(f"  embedding 后端 : {backend}")
    print(f"  bge 可用       : {bge_available()}")
    print(f"  向量库后端     : {vector_store.backend_name()}")
    if backend == "bge" and not bge_available():
        print("\n[失败] 指定了 bge 但模型不可用。请安装 sentence-transformers 并确保模型可加载：")
        print("  pip install -r requirements.txt")
        return 1

    # 关键保护：现有索引是 bge 生成、而当前是自动降级成 hash 时，
    # 重建会用哈希向量覆盖 bge 索引并把指纹改写成 hash —— 语义检索被真正毁掉且无告警。
    stored_backend = (index_sync.stored_signature() or "").split(":", 1)[0]
    print(f"  现有索引指纹   : {index_sync.stored_signature() or '(无)'}")
    if stored_backend == "bge" and backend != "bge" and not args.backend and not args.force:
        print(f"\n[中止] 现有索引由 bge 生成，但当前后端是「{backend}」（模型加载失败）。")
        print("  此时重建会用哈希向量覆盖 bge 索引，语义检索将彻底失效。")
        print("  请先修复模型加载（重启应用 / 检查 HF 缓存），")
        print("  或显式指定 --backend hash 表示你确实要切换到哈希后端。")
        return 2

    before = vector_store.health()
    print(f"  重建前索引     : {before.get('count')} 条 / {before.get('collection') or '-'}")

    print("\n=== 2. 重建向量与索引 ===")
    try:
        n = ingest.rebuild_index()
    except Exception as e:
        print(f"\n[失败] 重建中止：{e}")
        return 1
    print(f"  已重建分块     : {n}")

    after = vector_store.health()
    print(f"  重建后索引     : {after.get('count')} 条 / {after.get('collection') or '-'}")
    print(f"  写入 setting   : {db.get_setting('index_embedding_backend')} / "
          f"{db.get_setting('index_vector_backend')} / {db.get_setting('index_collection')}")

    ok = True
    if n != after.get("count") and vector_store.available():
        print(f"  [警告] 分块数({n}) 与索引条数({after.get('count')}) 不一致，可再跑一次本脚本")
        ok = False

    if args.no_verify:
        print("\n=== 完成（已跳过自检）===")
        return 0 if ok else 1

    print("\n=== 3. 自检 ===")
    sim_syn = _cos(embed("患者依从性差"), embed("病人不按时吃药"))
    sim_unrel = _cos(embed("患者依从性差"), embed("医院食堂订餐流程"))
    print(f"  同义句相似度   : {sim_syn:.4f}（bge 应明显高于哈希，哈希约 0.1 上下）")
    print(f"  无关句相似度   : {sim_unrel:.4f}")
    if backend == "bge" and sim_syn <= sim_unrel:
        print("  [警告] 同义句未高于无关句，语义能力可能未生效")
        ok = False

    for q in ("拜访前应该做哪些准备", "合规红线有哪些"):
        res = rag.search(q, top_k=3)
        print(f"  检索「{q}」-> {len(res)} 条")
        for r in res:
            print(f"    - [{r['score']}] {r['doc_name']} | {r['page']}")

    print("\n=== 完成 ===")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

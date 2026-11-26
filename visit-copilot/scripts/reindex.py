"""重建索引：重新解析 data/docs/ 下全部文档并入库。

用途：
- 资料替换/更新后重建向量索引
- 扫描到未替换的 {{占位符}} 时告警
- 展示入库统计与溯源测试

用法：python scripts/reindex.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import db, ingest, rag
from src.config import get_settings

_PLACEHOLDER_RE = re.compile(r"\{\{.*?\}\}")


def _scan_placeholders(text: str) -> list[str]:
    """返回未替换占位符列表。"""
    return _PLACEHOLDER_RE.findall(text)


def main() -> None:
    settings = get_settings()
    docs_dir = settings.data_path / "docs"

    print("=== 1. 初始化数据库 ===")
    db.init_db()
    print("表结构就绪")

    print("\n=== 2. 扫描占位符 ===")
    warnings: list[str] = []
    for p in sorted(docs_dir.glob("*.md")):
        if p.name == "README.md":
            continue
        ph = _scan_placeholders(p.read_text(encoding="utf-8", errors="ignore"))
        if ph:
            warnings.append(f"{p.name}: {sorted(set(ph))}")
    if warnings:
        print("[警告] 以下文档仍含未替换占位符：")
        for w in warnings:
            print(f"  - {w}")
    else:
        print("无未替换占位符")

    print("\n=== 3. 解析入库 ===")
    result = ingest.ingest_dir(docs_dir)
    for name, cnt in result.items():
        status = "OK" if cnt >= 0 else "失败"
        print(f"  {name}: {cnt} chunks ({status})")

    stats = db.chunk_stats()
    print(f"\n入库统计: 文档 {stats['doc_count']} 个, 分块 {stats['chunk_count']} 个")
    print(f"类型分布: {stats['by_type']}")

    print("\n=== 4. 溯源测试 ===")
    test_queries = [
        "拜访前应该做哪些准备",
        "合规红线有哪些",
        "纪要应该怎么记",
    ]
    for q in test_queries:
        print(f"\n查询: {q}")
        results = rag.search(q, top_k=3)
        if not results:
            print("  (无结果)")
            continue
        for r in results:
            print(f"  - [{r['doc_name']} | {r['page']}] {r['content'][:40]}...")

    print("\n=== 完成 ===")


if __name__ == "__main__":
    main()

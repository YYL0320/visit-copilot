"""只读查看数据库内容（不会改动任何数据）。

为什么单独写：`sqlite3` 命令虽然能用，但中文列宽对不齐、长文本刷屏、
JSON 字段（todos / trace / vec）挤成一行没法看。这个脚本按显示宽度对齐、
自动截断超长单元格，并且用 query_only 连接，**物理上无法写库**。

用法：
    python scripts/inspect_db.py                       # 列出所有表 + 行数
    python scripts/inspect_db.py visit                 # 看 visit 表前 20 行
    python scripts/inspect_db.py visit --limit 0        # 看全部行
    python scripts/inspect_db.py customer --width 120   # 少截断，看全文
    python scripts/inspect_db.py --sql "select id,name from customer"
    python scripts/inspect_db.py visit --schema         # 看建表语句
    python scripts/inspect_db.py --json                 # 表清单输出 JSON

注意：WAL 模式下这里读到的是**最新已提交**的数据，比直接拷 .db 文件更准。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _w(text: str) -> int:
    """显示宽度：中文/全角算 2，其余算 1。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _truncate(text: str, width: int) -> str:
    """按显示宽度截断，换行压成 ⏎，超长补省略号。"""
    text = "" if text is None else str(text)
    text = text.replace("\r\n", "\n").replace("\n", " ⏎ ").replace("\r", "")
    if _w(text) <= width:
        return text
    out, acc = [], 0
    for ch in text:
        cw = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if acc + cw > width - 1:
            break
        out.append(ch)
        acc += cw
    return "".join(out) + "…"


def _pad(text: str, width: int, right: bool = False) -> str:
    fill = " " * max(0, width - _w(text))
    return fill + text if right else text + fill


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def render_table(columns: list[str], rows: list[tuple], width: int) -> str:
    """把结果渲染成对齐的文本表格。"""
    cells = [[_truncate(v, width) for v in r] for r in rows]
    widths = [_w(c) for c in columns]
    for r in cells:
        for i, v in enumerate(r):
            widths[i] = max(widths[i], _w(v))

    # 纯数字列右对齐，看起来更像表格
    numeric = [
        all(_is_number(r[i]) or r[i] == "" for r in rows) if rows else False
        for i in range(len(columns))
    ]

    line = "  ".join(_pad(c, widths[i]) for i, c in enumerate(columns))
    sep = "  ".join("-" * widths[i] for i in range(len(columns)))
    body = [
        "  ".join(_pad(v, widths[i], numeric[i]) for i, v in enumerate(r)) for r in cells
    ]
    return "\n".join([line, sep] + body)


def connect(db_path: Path) -> sqlite3.Connection:
    """只读连接：query_only 让任何写操作直接报错，读得到 WAL 里已提交的数据。"""
    if not db_path.exists():
        sys.exit(f"数据库不存在：{db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn


def list_tables(conn: sqlite3.Connection) -> list[dict]:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    out = []
    for n in names:
        try:
            count = conn.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]
        except sqlite3.Error:
            count = -1
        cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{n}")')]
        out.append({"table": n, "rows": count, "columns": cols})
    return out


def _print_table_list(tables: list[dict], as_json: bool) -> None:
    if as_json:
        print(json.dumps(tables, ensure_ascii=False, indent=2))
        return
    rows = [(t["table"], t["rows"], len(t["columns"]), ", ".join(t["columns"])) for t in tables]
    print(render_table(["表名", "行数", "字段", "字段列表"], rows, width=100))
    print(f"\n共 {len(tables)} 张表。看某张表：python scripts/inspect_db.py <表名>")


def _run_query(conn: sqlite3.Connection, sql: str, limit: int, offset: int,
               width: int, as_json: bool) -> None:
    if not sql.strip().lower().startswith(("select", "with", "pragma")):
        sys.exit("只允许 SELECT / WITH / PRAGMA 查询（查看工具不写库）")

    try:
        cur = conn.execute(sql)
    except sqlite3.Error as e:
        sys.exit(f"SQL 执行失败：{e}")

    columns = [d[0] for d in cur.description or []]
    rows = cur.fetchall()
    total = len(rows)
    if limit > 0:
        rows = rows[offset: offset + limit]

    if as_json:
        print(json.dumps(
            [dict(zip(columns, r)) for r in rows], ensure_ascii=False, indent=2, default=str
        ))
        return

    if not rows:
        print("（无数据）")
        return

    print(render_table(columns, rows, width))
    if limit > 0 and total > len(rows):
        print(f"\n共 {total} 行，显示第 {offset + 1}~{offset + len(rows)} 行"
              f"（用 --limit 0 看全部，或 --offset 翻页）")
    else:
        print(f"\n共 {total} 行")


def main() -> None:
    try:  # Windows 控制台默认 GBK，中文表格会报编码错
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="只读查看数据库内容")
    ap.add_argument("table", nargs="?", help="表名；省略则列出所有表")
    ap.add_argument("--sql", help="自定义 SELECT 查询（只读）")
    ap.add_argument("--limit", type=int, default=20, help="显示行数，0 表示全部（默认 20）")
    ap.add_argument("--offset", type=int, default=0, help="跳过前 N 行，用于翻页")
    ap.add_argument("--width", type=int, default=48, help="单元格最大显示宽度（默认 48）")
    ap.add_argument("--schema", action="store_true", help="显示建表语句")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--db", help="数据库路径（默认用配置里的 data/visit_copilot.db）")
    args = ap.parse_args()

    if args.db:
        db_path = Path(args.db)
    else:
        from src.config import get_settings

        db_path = Path(get_settings().db_path)

    conn = connect(db_path)
    try:
        if args.sql:
            _run_query(conn, args.sql, args.limit, args.offset, args.width, args.json)
        elif args.table:
            if args.schema:
                row = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE name=?", (args.table,)
                ).fetchone()
                print(row[0] if row and row[0] else f"没有名为「{args.table}」的表")
            else:
                _run_query(
                    conn, f'SELECT * FROM "{args.table}"', args.limit, args.offset,
                    args.width, args.json,
                )
        else:
            _print_table_list(list_tables(conn), args.json)
    finally:
        conn.close()


if __name__ == "__main__":
    main()

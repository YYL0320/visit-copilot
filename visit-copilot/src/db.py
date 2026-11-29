"""SQLite 数据库：建表与 CRUD。

表设计：
- app_user: 登录账号（管理人员 / 地区经理 / 医药代表）
- customer: 客户档案（医院/科室/职称/关注点等，owner_id 指向归属代表）
- visit: 拜访纪要（关联 customer，含纪要/待办/下一步）
- visit_comment: 经理对拜访记录的点评
- brief: 拜访简报（关联 customer，内容为 JSON，可改可删）
- chunk: 知识库分块

数据范围（多角色隔离）：
列表类查询都接受 owner_ids 参数：None 表示不限（管理人员），
列表表示只看这些代表名下的客户与记录（代表本人 / 地区经理的团队）。

实现要点：
- 用 sqlite3 标准库，数据落在 data/ 目录
- 提供 init_db() / upsert_customer() / list_visits() 等函数
"""
from __future__ import annotations

import logging
import sqlite3
from datetime import date, datetime, timedelta

from .config import get_settings

logger = logging.getLogger(__name__)

# 拿锁最长等待（秒）。默认 5 秒，并发写入时容易直接报 database is locked。
_BUSY_TIMEOUT_S = 30.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_user (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,      -- 登录账号
    password_hash TEXT NOT NULL,        -- pbkdf2_sha256$迭代次数$盐$哈希
    role TEXT NOT NULL,                 -- admin(管理人员) / manager(地区经理) / rep(医药代表)
    display_name TEXT NOT NULL,         -- 显示姓名
    team TEXT,                          -- 所属地区/团队
    manager_id INTEGER,                 -- 代表的直属经理（app_user.id）
    active INTEGER NOT NULL DEFAULT 1,  -- 0 = 已停用，不能登录
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_user_manager ON app_user(manager_id);

CREATE TABLE IF NOT EXISTS customer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,                 -- 客户/医生姓名
    hospital TEXT,                      -- 医院
    department TEXT,                    -- 科室
    title TEXT,                         -- 职称
    focus TEXT,                         -- 关注点（可用逗号分隔）
    notes TEXT,                         -- 备注
    owner_id INTEGER,                   -- 归属医药代表（app_user.id）
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS visit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    visit_date TEXT NOT NULL,           -- 拜访日期 YYYY-MM-DD
    mode TEXT,                          -- 线下/电话/会议
    key_points TEXT,                    -- 沟通要点
    todos TEXT,                         -- 待办（JSON 数组字符串）
    next_steps TEXT,                    -- 下一步建议
    raw_text TEXT,                      -- 原始记录（原样保存，不改写）
    created_at TEXT NOT NULL,
    updated_at TEXT,                    -- 最后修改时间（编辑过才有）
    edited INTEGER NOT NULL DEFAULT 0,  -- 是否被用户手动编辑过（采纳率指标）
    FOREIGN KEY (customer_id) REFERENCES customer(id)
);

-- 经理点评：地区经理/管理人员对某条拜访记录的执行反馈，代表在自己的拜访历史里能看到
CREATE TABLE IF NOT EXISTS visit_comment (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    visit_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,           -- 点评人（app_user.id）
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (visit_id) REFERENCES visit(id)
);
CREATE INDEX IF NOT EXISTS idx_comment_visit ON visit_comment(visit_id);

CREATE TABLE IF NOT EXISTS brief (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    content TEXT NOT NULL,              -- 简报内容（JSON 字符串，结构同模型输出）
    created_at TEXT NOT NULL,
    updated_at TEXT,                    -- 最后修改时间（编辑过才有）
    edited INTEGER NOT NULL DEFAULT 0,  -- 是否被用户手动编辑过（采纳率指标）
    FOREIGN KEY (customer_id) REFERENCES customer(id)
);

CREATE TABLE IF NOT EXISTS chunk (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_name TEXT NOT NULL,             -- 源文档名
    doc_type TEXT NOT NULL DEFAULT 'other',  -- 类型标签
    page TEXT,                          -- 位置/页码（md 可为标题路径）
    content TEXT NOT NULL,              -- 分块文本
    vec TEXT,                           -- 向量（JSON 数组字符串，空表示未向量化）
    customer_id INTEGER,                -- 所属客户（知识库文档为 NULL，客户纪要增量写入时为客户 id）
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunk_doc ON chunk(doc_name);
CREATE INDEX IF NOT EXISTS idx_chunk_type ON chunk(doc_type);

CREATE TABLE IF NOT EXISTS setting (
    key TEXT PRIMARY KEY,               -- 设置项名称
    value TEXT NOT NULL                 -- 设置值（统一存字符串）
);

-- 业务表索引：客户列表页会对每个客户做 3 次相关子查询（拜访数/简报数/最近拜访），
-- 没有索引就是 N 个客户 × 全表扫描，数据量一上来就明显变慢。
-- 拜访索引做成 (customer_id, visit_date DESC) 复合：既过滤又能直接满足 ORDER BY，
-- 省掉 TEMP B-TREE 排序。
CREATE INDEX IF NOT EXISTS idx_visit_customer ON visit(customer_id, visit_date DESC);
CREATE INDEX IF NOT EXISTS idx_brief_customer ON brief(customer_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_visit_date ON visit(visit_date);

-- 智能问答会话：会话表放标题与活跃时间，消息表放正文与 Agent 轨迹。
-- 会话列表页会对每个会话数一次消息条数，故建 (session_id, id) 复合索引，
-- 既能过滤又能直接满足按 id 正序取消息，省掉排序。
CREATE TABLE IF NOT EXISTS chat_session (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '新对话',
    user_id INTEGER,                    -- 归属账号（对话只对本人可见）
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_message (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    role TEXT NOT NULL,                 -- user / assistant
    content TEXT NOT NULL,
    trace TEXT,                         -- Agent 执行过程（JSON 数组，仅 assistant 有）
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES chat_session(id)
);
CREATE INDEX IF NOT EXISTS idx_chat_msg_session ON chat_message(session_id, id);
CREATE INDEX IF NOT EXISTS idx_chat_session_updated ON chat_session(updated_at DESC);
"""


def _conn() -> sqlite3.Connection:
    """建连接并统一设置 PRAGMA。

    并发要点（Streamlit 交互线程 + 脚本 + 重建索引可能同时写）：
    - `timeout`：Python 层拿锁等待，等价于 busy_timeout，默认只有 5 秒，这里放到 30 秒
    - `journal_mode=WAL`：读写不再互斥，读不会被写阻塞（库级属性，设一次持久生效）
    - `synchronous=NORMAL`：配合 WAL，只在不崩溃的前提下减少 fsync，写吞吐明显提升
    - `foreign_keys=ON`：SQLite 默认**不**校验外键，schema 里的 FK 声明形同注释，
      必须每个连接显式打开才真正生效
    """
    settings = get_settings()
    settings.data_path.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=_BUSY_TIMEOUT_S)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(_BUSY_TIMEOUT_S * 1000)}")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
    except sqlite3.Error as e:  # 极端情况下（库被独占）不阻断业务，只是退回默认行为
        logger.warning(f"设置 SQLite PRAGMA 失败，沿用默认值: {e}")
    return conn



def init_db() -> None:
    """初始化数据库表结构（幂等），并对旧库做增量迁移。"""
    conn = _conn()
    try:
        conn.executescript(_SCHEMA)
        _migrate(conn)
        conn.commit()
    finally:
        conn.close()


def _migrate(conn: sqlite3.Connection) -> None:
    """给已存在的旧数据库补字段（CREATE TABLE IF NOT EXISTS 不会改动已有表）。"""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(visit)").fetchall()}
    if "updated_at" not in cols:
        conn.execute("ALTER TABLE visit ADD COLUMN updated_at TEXT")
    if "edited" not in cols:
        conn.execute("ALTER TABLE visit ADD COLUMN edited INTEGER NOT NULL DEFAULT 0")

    brief_cols = {r["name"] for r in conn.execute("PRAGMA table_info(brief)").fetchall()}
    if "edited" not in brief_cols:
        conn.execute("ALTER TABLE brief ADD COLUMN edited INTEGER NOT NULL DEFAULT 0")

    chunk_cols = {r["name"] for r in conn.execute("PRAGMA table_info(chunk)").fetchall()}
    if "customer_id" not in chunk_cols:
        conn.execute("ALTER TABLE chunk ADD COLUMN customer_id INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_chunk_customer ON chunk(customer_id)")

    # 多角色：客户归属代表、对话归属账号
    cust_cols = {r["name"] for r in conn.execute("PRAGMA table_info(customer)").fetchall()}
    if "owner_id" not in cust_cols:
        conn.execute("ALTER TABLE customer ADD COLUMN owner_id INTEGER")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_customer_owner ON customer(owner_id)")

    chat_cols = {r["name"] for r in conn.execute("PRAGMA table_info(chat_session)").fetchall()}
    if "user_id" not in chat_cols:
        conn.execute("ALTER TABLE chat_session ADD COLUMN user_id INTEGER")


def _owner_where(owner_ids, alias: str = "c") -> tuple[str, tuple]:
    """把「可见代表 id 列表」翻成 SQL 片段。

    - None  → 不限（管理人员视角），返回空条件
    - []    → 谁都不给看（团队为空时不能退化成「全部」）
    - [1,2] → 只看这些人名下的数据
    """
    if owner_ids is None:
        return "", ()
    ids = [int(i) for i in owner_ids]
    if not ids:
        return " AND 1 = 0", ()
    marks = ",".join("?" * len(ids))
    return f" AND {alias}.owner_id IN ({marks})", tuple(ids)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def get_setting(key: str, default: str | None = None) -> str | None:
    """读取一项用户设置；不存在则返回 default。"""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT value FROM setting WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default
    finally:
        conn.close()


def list_settings() -> dict[str, str]:
    """一次读出全部设置项，供界面展示（避免逐 key 查一遍）。"""
    conn = _conn()
    try:
        rows = conn.execute("SELECT key, value FROM setting ORDER BY key").fetchall()
        return {r["key"]: r["value"] for r in rows}
    finally:
        conn.close()


def set_setting(key: str, value: str) -> None:
    """写入（或覆盖）一项用户设置。"""
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO setting (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        conn.commit()
    finally:
        conn.close()


def upsert_customer(customer: dict) -> int:
    """新增或更新客户，返回 customer_id。

    依据 name 判断是否已存在；存在则更新其余字段。
    owner_id（归属代表）只在显式传入时改写，避免编辑资料时把归属清空。
    """
    name = customer.get("name")
    if not name:
        raise ValueError("customer.name 不能为空")
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT id, owner_id FROM customer WHERE name = ?", (name,)
        ).fetchone()
        now = _now()
        if row:
            cid = row["id"]
            owner = customer["owner_id"] if "owner_id" in customer else row["owner_id"]
            conn.execute(
                """
                UPDATE customer SET hospital=?, department=?, title=?,
                    focus=?, notes=?, owner_id=?, updated_at=?
                WHERE id=?
                """,
                (
                    customer.get("hospital"),
                    customer.get("department"),
                    customer.get("title"),
                    customer.get("focus"),
                    customer.get("notes"),
                    owner,
                    now,
                    cid,
                ),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO customer
                    (name, hospital, department, title, focus, notes, owner_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    customer.get("hospital"),
                    customer.get("department"),
                    customer.get("title"),
                    customer.get("focus"),
                    customer.get("notes"),
                    customer.get("owner_id"),
                    now,
                    now,
                ),
            )
            cid = cur.lastrowid
        conn.commit()
        return cid
    finally:
        conn.close()


def get_customer(customer_id: int) -> dict | None:
    """按 id 取客户，返回 dict。"""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM customer WHERE id = ?", (customer_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_customers(owner_ids=None) -> list[dict]:
    """列出客户。owner_ids 为 None 时不限范围。"""
    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT c.* FROM customer c WHERE 1=1{where} ORDER BY c.updated_at DESC",
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def pending_todo_count(customer_id: int | None = None, owner_ids=None) -> dict[int, int]:
    """统计每位客户「还没勾完成」的待办条数，返回 {customer_id: 未完成数}。"""
    from . import todos as _todos

    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        if customer_id is None:
            rows = conn.execute(
                "SELECT v.customer_id, v.todos FROM visit v "
                "JOIN customer c ON c.id = v.customer_id "
                f"WHERE v.todos IS NOT NULL AND v.todos != ''{where}",
                params,
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT v.customer_id, v.todos FROM visit v "
                "JOIN customer c ON c.id = v.customer_id "
                f"WHERE v.customer_id = ? AND v.todos IS NOT NULL AND v.todos != ''{where}",
                (customer_id, *params),
            ).fetchall()
    finally:
        conn.close()

    counts: dict[int, int] = {}
    for r in rows:
        left = sum(1 for it in _todos.parse(r["todos"]) if not it["done"])
        if left:
            counts[r["customer_id"]] = counts.get(r["customer_id"], 0) + left
    return counts


def pending_todos_all(owner_ids=None) -> list[dict]:
    """拉出全部「未完成」待办，附带客户与拜访上下文，供首页提醒卡片使用。

    每项：{customer_id, customer_name, hospital, visit_id, visit_date, task, due, done}
    """
    from . import todos as _todos

    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT v.id AS visit_id, v.customer_id, v.visit_date, v.todos,
                   c.name AS customer_name, c.hospital AS hospital
            FROM visit v
            JOIN customer c ON c.id = v.customer_id
            WHERE v.todos IS NOT NULL AND v.todos != ''{where}
            """,
            params,
        ).fetchall()
    finally:
        conn.close()

    out: list[dict] = []
    for r in rows:
        for it in _todos.parse(r["todos"]):
            if it["done"]:
                continue
            out.append(
                {
                    "customer_id": r["customer_id"],
                    "customer_name": r["customer_name"],
                    "hospital": r["hospital"],
                    "visit_id": r["visit_id"],
                    "visit_date": r["visit_date"],
                    "task": it["task"],
                    "due": it["due"],
                    "done": False,
                }
            )
    return out


def list_customers_with_stats(owner_ids=None) -> list[dict]:
    """列出客户，并附带拜访记录数、简报数、最近拜访日、未完成待办数、归属代表姓名。"""
    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT c.*, u.display_name AS owner_name, u.team AS owner_team,
                   (SELECT COUNT(*) FROM visit v WHERE v.customer_id = c.id) AS visit_count,
                   (SELECT COUNT(*) FROM brief b WHERE b.customer_id = c.id) AS brief_count,
                   (SELECT MAX(v.visit_date) FROM visit v WHERE v.customer_id = c.id) AS last_visit
            FROM customer c
            LEFT JOIN app_user u ON u.id = c.owner_id
            WHERE 1=1{where}
            ORDER BY c.updated_at DESC
            """,
            params,
        ).fetchall()
        out = [dict(r) for r in rows]
    finally:
        conn.close()

    pending = pending_todo_count(owner_ids=owner_ids)
    for c in out:
        c["pending_todos"] = pending.get(c["id"], 0)
    return out


# 允许通过 update_customer 修改的字段白名单
_CUSTOMER_FIELDS = ("name", "hospital", "department", "title", "focus", "notes", "owner_id")


def update_customer(customer_id: int, **fields) -> None:
    """按 id 更新客户字段（只接受白名单字段）。"""
    allowed = {k: v for k, v in fields.items() if k in _CUSTOMER_FIELDS}
    if not allowed:
        return
    sets = ", ".join(f"{k}=?" for k in allowed)
    values = list(allowed.values()) + [_now(), customer_id]
    conn = _conn()
    try:
        conn.execute(f"UPDATE customer SET {sets}, updated_at=? WHERE id=?", values)
        conn.commit()
    finally:
        conn.close()


def delete_customer(customer_id: int) -> None:
    """删除客户及其全部拜访纪要、拜访简报、经理点评、该客户的增量分块。"""
    conn = _conn()
    try:
        conn.execute(
            "DELETE FROM visit_comment WHERE visit_id IN "
            "(SELECT id FROM visit WHERE customer_id = ?)",
            (customer_id,),
        )
        conn.execute("DELETE FROM visit WHERE customer_id = ?", (customer_id,))
        conn.execute("DELETE FROM brief WHERE customer_id = ?", (customer_id,))
        conn.execute("DELETE FROM chunk WHERE customer_id = ?", (customer_id,))
        conn.execute("DELETE FROM customer WHERE id = ?", (customer_id,))
        conn.commit()
    finally:
        conn.close()


def import_customers(rows: list[dict], owner_id: int | None = None) -> tuple[int, int]:
    """批量导入客户（按姓名去重：存在则更新，不存在则新增）。

    owner_id：新导入的客户统一归到这位代表名下；已存在的客户不改归属。
    返回 (新增数, 更新数)。
    """
    created = updated = 0
    existing = {c["name"] for c in list_customers()}
    for row in rows:
        name = (row.get("name") or "").strip()
        if not name:
            continue
        if name in existing:
            updated += 1
            upsert_customer(row)
        else:
            created += 1
            existing.add(name)
            upsert_customer({**row, "owner_id": owner_id})
    return created, updated


def reset_db() -> None:
    """清空业务数据（客户/拜访/简报），保留知识库 chunk（仅演示/测试用）。"""
    conn = _conn()
    try:
        conn.executescript("DELETE FROM visit; DELETE FROM brief; DELETE FROM customer;")
        conn.commit()
    finally:
        conn.close()


def add_visit(
    customer_id: int,
    visit_date: str,
    mode: str | None = None,
    key_points: str | None = None,
    todos: str | None = None,
    next_steps: str | None = None,
    raw_text: str | None = None,
) -> int:
    """新增一条拜访纪要，返回 visit id。"""
    conn = _conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO visit
                (customer_id, visit_date, mode, key_points, todos, next_steps, raw_text, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (customer_id, visit_date, mode, key_points, todos, next_steps, raw_text, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_visits(customer_id: int, limit: int = 3) -> list[dict]:
    """返回某客户最近 N 次拜访纪要，按时间倒序。"""
    conn = _conn()
    try:
        rows = conn.execute(
            """
            SELECT * FROM visit WHERE customer_id = ?
            ORDER BY visit_date DESC, id DESC LIMIT ?
            """,
            (customer_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_visit(visit_id: int) -> dict | None:
    """按 id 取一条拜访纪要。"""
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM visit WHERE id = ?", (visit_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# 允许通过 update_visit 修改的字段白名单
_VISIT_FIELDS = ("visit_date", "mode", "key_points", "todos", "next_steps", "raw_text")


def update_visit(visit_id: int, **fields) -> None:
    """按 id 更新拜访纪要（只接受白名单字段）。"""
    allowed = {k: v for k, v in fields.items() if k in _VISIT_FIELDS}
    if not allowed:
        return
    sets = ", ".join(f"{k}=?" for k in allowed)
    values = list(allowed.values()) + [_now(), visit_id]
    conn = _conn()
    try:
        conn.execute(f"UPDATE visit SET {sets}, updated_at=?, edited=1 WHERE id=?", values)
        conn.commit()
    finally:
        conn.close()


def delete_visit(visit_id: int) -> None:
    """删除一条拜访纪要，并同步删掉它的经理点评与检索层私有分块。"""
    conn = _conn()
    try:
        conn.execute("DELETE FROM visit_comment WHERE visit_id = ?", (visit_id,))
        conn.execute("DELETE FROM visit WHERE id = ?", (visit_id,))
        conn.execute("DELETE FROM chunk WHERE doc_name = ?", (f"拜访纪要#{visit_id}",))
        conn.commit()
    finally:
        conn.close()


def count_visits(customer_id: int | None = None, owner_ids=None, since_days: int | None = None) -> int:
    """统计拜访纪要数量。可按客户、按可见范围、按最近 N 天过滤。"""
    where, params = _owner_where(owner_ids, "c")
    cond = ""
    args: list = []
    if customer_id is not None:
        cond += " AND v.customer_id = ?"
        args.append(customer_id)
    if since_days is not None:
        cond += " AND v.visit_date >= ?"
        args.append((date.today() - timedelta(days=int(since_days))).isoformat())
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM visit v JOIN customer c ON c.id = v.customer_id "
            f"WHERE 1=1{cond}{where}",
            (*args, *params),
        ).fetchone()
        return row["c"]
    finally:
        conn.close()


# ---- 拜访简报 brief ----


def add_brief(customer_id: int, content: str) -> int:
    """新增一份拜访简报（content 为 JSON 字符串），返回 brief id。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO brief (customer_id, content, created_at) VALUES (?, ?, ?)",
            (customer_id, content, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_briefs(customer_id: int, limit: int = 50) -> list[dict]:
    """返回某客户的简报，按时间倒序。"""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT * FROM brief WHERE customer_id = ? ORDER BY id DESC LIMIT ?",
            (customer_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_brief(brief_id: int) -> dict | None:
    """按 id 取一份简报。"""
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM brief WHERE id = ?", (brief_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def update_brief(brief_id: int, content: str) -> None:
    """更新简报内容。"""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE brief SET content = ?, updated_at = ?, edited = 1 WHERE id = ?",
            (content, _now(), brief_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_brief(brief_id: int) -> None:
    """删除一份简报。"""
    conn = _conn()
    try:
        conn.execute("DELETE FROM brief WHERE id = ?", (brief_id,))
        conn.commit()
    finally:
        conn.close()


def count_briefs(customer_id: int | None = None, owner_ids=None) -> int:
    """统计简报数量。"""
    where, params = _owner_where(owner_ids, "c")
    cond = ""
    args: list = []
    if customer_id is not None:
        cond += " AND b.customer_id = ?"
        args.append(customer_id)
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM brief b JOIN customer c ON c.id = b.customer_id "
            f"WHERE 1=1{cond}{where}",
            (*args, *params),
        ).fetchone()
        return row["c"]
    finally:
        conn.close()


# ---- 知识库 chunk ----


def delete_chunks(doc_name: str) -> None:
    """删除某文档的已有分块（重建索引前调用）。"""
    conn = _conn()
    try:
        conn.execute("DELETE FROM chunk WHERE doc_name = ?", (doc_name,))
        conn.commit()
    finally:
        conn.close()


def has_chunks(doc_name: str) -> bool:
    """某 doc_name 下是否已有分块（判断「是否已加入检索」用）。"""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM chunk WHERE doc_name = ? LIMIT 1", (doc_name,)
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def add_chunk(
    doc_name: str,
    doc_type: str,
    content: str,
    page: str = "",
    vec: str = "",
    customer_id: int | None = None,
) -> int:
    """新增一个分块，返回 id。

    - customer_id：所属客户。知识库文档传 None；客户拜访纪要增量写入时传客户 id。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            """
            INSERT INTO chunk (doc_name, doc_type, page, content, vec, customer_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_name, doc_type, page, content, vec, customer_id, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def all_chunks(
    doc_type: str | None = None,
    customer_id: int | None = None,
    include_public: bool = False,
    public_only: bool = False,
    include_vec: bool = True,
) -> list[dict]:
    """列出分块，用于检索。

    - doc_type：按类型过滤
    - customer_id：按客户过滤（None 表示不限客户）
    - include_public：customer_id 有值时，是否同时带上公共分块（customer_id IS NULL）
    - public_only：只取公共分块（知识库问答，避免把其他客户的私有纪要从库里读出来）
    - include_vec：是否返回向量列。检索只依赖 Chroma 时关掉，可省去整表 JSON 解析
    """
    conn = _conn()
    try:
        conds: list[str] = []
        params: list = []
        if public_only:
            conds.append("customer_id IS NULL")
        elif customer_id is not None:
            conds.append(
                "(customer_id IS NULL OR customer_id = ?)"
                if include_public
                else "customer_id = ?"
            )
            params.append(customer_id)
        if doc_type:
            conds.append("doc_type = ?")
            params.append(doc_type)

        cols = (
            "*"
            if include_vec
            else "id, doc_name, doc_type, page, content, customer_id, created_at"
        )
        sql = f"SELECT {cols} FROM chunk"
        if conds:
            sql += " WHERE " + " AND ".join(conds)
        sql += " ORDER BY id"
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def chunk_vecs(ids: list[int]) -> dict[int, str]:
    """按 id 批量取向量 JSON。

    检索默认不再整表加载向量；只有向量索引缺失、需要暴力补扫少数分块时才按需取。
    """
    ids = [int(i) for i in ids]
    if not ids:
        return {}
    conn = _conn()
    try:
        out: dict[int, str] = {}
        # SQLite 的变量数有上限，按 500 一批查，避免大索引补扫时 SQL 失败
        for start in range(0, len(ids), 500):
            batch = ids[start : start + 500]
            marks = ",".join("?" * len(batch))
            rows = conn.execute(
                f"SELECT id, vec FROM chunk WHERE id IN ({marks})", tuple(batch)
            ).fetchall()
            out.update({int(r["id"]): r["vec"] or "" for r in rows})
        return out
    finally:
        conn.close()


def chunks_for_customer(customer_id: int) -> list[dict]:
    """返回某客户自己的全部增量分块（不含知识库公共文档）。"""
    return all_chunks(customer_id=customer_id)


def chunk_stats(owner_ids=None) -> dict:
    """返回入库统计：文档数、分块数、类型分布。

    owner_ids 有值时只统计「公共知识库 + 这些代表名下客户的私有分块」，
    避免代表在资料视图里看到别人客户的纪要条数。
    """
    if owner_ids is None:
        where, params = "", ()
    else:
        ids = [int(i) for i in owner_ids]
        if not ids:
            where, params = " WHERE 1 = 0", ()
        else:
            marks = ",".join("?" * len(ids))
            where = (
                " WHERE (customer_id IS NULL OR customer_id IN "
                f"(SELECT id FROM customer WHERE owner_id IN ({marks})))"
            )
            params = tuple(ids)
    conn = _conn()
    try:
        doc_count = conn.execute(
            f"SELECT COUNT(DISTINCT doc_name) AS c FROM chunk{where}", params
        ).fetchone()["c"]
        chunk_count = conn.execute(
            f"SELECT COUNT(*) AS c FROM chunk{where}", params
        ).fetchone()["c"]
        by_type = conn.execute(
            f"SELECT doc_type, COUNT(*) AS c FROM chunk{where} "
            "GROUP BY doc_type ORDER BY c DESC",
            params,
        ).fetchall()
        return {
            "doc_count": doc_count,
            "chunk_count": chunk_count,
            "by_type": {r["doc_type"]: r["c"] for r in by_type},
        }
    finally:
        conn.close()


def update_chunk_vec(chunk_id: int, vec: str) -> None:
    """更新某个分块的向量（重建索引时用）。"""
    conn = _conn()
    try:
        conn.execute("UPDATE chunk SET vec = ? WHERE id = ?", (vec, chunk_id))
        conn.commit()
    finally:
        conn.close()


def update_chunk_text(chunk_id: int, content: str, vec: str) -> None:
    """同时更新分块正文与向量（给正文补上下文时用）。

    正文和向量必须一起改：只改正文会让「向量表达的内容」与「模型看到的内容」
    错位，检索排序会依据旧文本打分，而模型读到的是新文本。
    """
    conn = _conn()
    try:
        conn.execute(
            "UPDATE chunk SET content = ?, vec = ? WHERE id = ?",
            (content, vec, chunk_id),
        )
        conn.commit()
    finally:
        conn.close()


def update_doc_type(doc_name: str, doc_type: str) -> int:
    """改某份文档全部 chunk 的类型标签，返回受影响行数。

    只动元数据、不动正文与向量：doc_type 不参与向量计算，只用于检索过滤。
    """
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE chunk SET doc_type = ? WHERE doc_name = ?", (doc_type, doc_name)
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


# ---- 智能问答对话 chat ----
# 会话与消息分两张表：会话列表页只查 chat_session（带一个计数子查询），
# 消息内容单独按 session_id 取，避免列表页把所有历史正文一起读出来。


def create_chat_session(title: str = "", user_id: int | None = None) -> int:
    """新建一个会话，返回 session id。标题留空则用占位名，首条提问后再自动生成。"""
    now = _now()
    name = (title or "").strip()[:60] or "新对话"
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO chat_session (title, user_id, created_at, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (name, user_id, now, now),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_chat_sessions(limit: int = 100, user_id: int | None = None) -> list[dict]:
    """按最近活跃倒序列出会话，附消息数。user_id 有值时只看自己的对话。"""
    cond, params = "", []
    if user_id is not None:
        cond = " WHERE s.user_id = ?"
        params.append(user_id)
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT s.id, s.title, s.user_id, s.created_at, s.updated_at,
                   (SELECT COUNT(*) FROM chat_message m WHERE m.session_id = s.id) AS msg_count
            FROM chat_session s{cond}
            ORDER BY s.updated_at DESC, s.id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_chat_session(session_id: int) -> dict | None:
    """按 id 取会话。"""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM chat_session WHERE id = ?", (session_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def attach_orphan_chat_sessions(user_id: int) -> None:
    """把升级前没有归属的对话挂到指定账号上（旧库迁移用）。"""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE chat_session SET user_id = ? WHERE user_id IS NULL", (user_id,)
        )
        conn.commit()
    finally:
        conn.close()


def rename_chat_session(session_id: int, title: str) -> None:
    """改会话标题。"""
    name = (title or "").strip()[:60] or "新对话"
    conn = _conn()
    try:
        conn.execute("UPDATE chat_session SET title = ? WHERE id = ?", (name, session_id))
        conn.commit()
    finally:
        conn.close()


def touch_chat_session(session_id: int) -> None:
    """刷新会话活跃时间，让最近用过的排到列表最前。"""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE chat_session SET updated_at = ? WHERE id = ?", (_now(), session_id)
        )
        conn.commit()
    finally:
        conn.close()


def delete_chat_session(session_id: int) -> None:
    """删除会话及其全部消息（外键已开启，必须先删子表）。"""
    conn = _conn()
    try:
        conn.execute("DELETE FROM chat_message WHERE session_id = ?", (session_id,))
        conn.execute("DELETE FROM chat_session WHERE id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()


def add_chat_message(
    session_id: int,
    role: str,
    content: str,
    trace: str | None = None,
) -> int:
    """追加一条消息（role: user / assistant），trace 为 Agent 执行过程的 JSON 字符串。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO chat_message (session_id, role, content, trace, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (session_id, role, content or "", trace, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_chat_messages(session_id: int) -> list[dict]:
    """按时间正序取某会话的全部消息。"""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id, role, content, trace, created_at FROM chat_message"
            " WHERE session_id = ? ORDER BY id",
            (session_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def count_chat_messages(session_id: int) -> int:
    """某会话的消息条数。"""
    conn = _conn()
    try:
        return conn.execute(
            "SELECT COUNT(*) AS c FROM chat_message WHERE session_id = ?", (session_id,)
        ).fetchone()["c"]
    finally:
        conn.close()


def clear_chat_sessions() -> int:
    """清空全部会话，返回删除的会话数。"""
    conn = _conn()
    try:
        n = conn.execute("SELECT COUNT(*) AS c FROM chat_session").fetchone()["c"]
        conn.execute("DELETE FROM chat_message")
        conn.execute("DELETE FROM chat_session")
        conn.commit()
        return int(n)
    finally:
        conn.close()


# ---- 业务视图（供「数据库」页的中文视图使用） ----
#
# 这些函数只做「把 id 翻译成人名、把 JSON 摊平成可读字段」，
# 让页面不必自己拼 SQL，也不必在界面上暴露 customer_id 这种内部字段。


def list_all_visits(limit: int = 500, owner_ids=None) -> list[dict]:
    """全部拜访记录（带客户姓名 / 医院 / 科室 / 归属代表），按日期倒序。"""
    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT v.*, c.name AS customer_name, c.hospital AS hospital,
                   c.department AS department, u.display_name AS owner_name
            FROM visit v
            LEFT JOIN customer c ON c.id = v.customer_id
            LEFT JOIN app_user u ON u.id = c.owner_id
            WHERE 1=1{where}
            ORDER BY v.visit_date DESC, v.id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def list_all_briefs(limit: int = 500, owner_ids=None) -> list[dict]:
    """全部简报（带客户姓名），按生成时间倒序。"""
    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT b.*, c.name AS customer_name, c.hospital AS hospital
            FROM brief b
            LEFT JOIN customer c ON c.id = b.customer_id
            WHERE 1=1{where}
            ORDER BY b.id DESC
            LIMIT ?
            """,
            (*params, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def indexed_visit_ids() -> set[int]:
    """已加入语义检索的拜访 id 集合。

    以 chunk 表为准（doc_name 约定为「拜访纪要#<id>」），一次查询拿到全部，
    避免在列表里逐条 `has_chunks()`。
    """
    return _indexed_ids("visit_note")


def indexed_brief_ids() -> set[int]:
    """已加入语义检索的简报 id 集合（doc_name 约定为「拜访简报#<id>」）。"""
    return _indexed_ids("brief")


def _indexed_ids(doc_type: str) -> set[int]:
    """按 doc_type 取「#<id>」形式的 doc_name，解析出已入库的 id 集合。"""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT DISTINCT doc_name FROM chunk WHERE doc_type = ?", (doc_type,)
        ).fetchall()
    finally:
        conn.close()

    out: set[int] = set()
    for r in rows:
        name = r["doc_name"] or ""
        tail = name.rsplit("#", 1)[-1]
        if tail.isdigit():
            out.add(int(tail))
    return out


# ---- 数据浏览（只读，供「数据库」页使用） ----

# 表名字符串要拼进 SQL（SQLite 不支持把表名当参数传），所以必须白名单校验：
# 只接受「库里真实存在的表」且是合法标识符，避免任何拼接注入。
def _safe_table(table: str) -> str:
    """校验表名并返回；不合法或不存在则抛 ValueError。"""
    if not table or not table.isidentifier():
        raise ValueError(f"非法表名：{table!r}")
    conn = _conn()
    try:
        hit = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (table,)
        ).fetchone()
    finally:
        conn.close()
    if not hit:
        raise ValueError(f"表不存在：{table}")
    return table


def list_tables() -> list[dict]:
    """列出所有用户表：[{table, rows, columns}]，供数据浏览页展示。"""
    conn = _conn()
    try:
        names = [
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        out = []
        for n in names:
            try:
                rows = conn.execute(f'SELECT COUNT(*) AS c FROM "{n}"').fetchone()["c"]
            except sqlite3.Error:
                rows = -1
            cols = [r["name"] for r in conn.execute(f'PRAGMA table_info("{n}")')]
            out.append({"table": n, "rows": int(rows), "columns": cols})
        return out
    finally:
        conn.close()


def fetch_table_rows(table: str, limit: int = 100) -> tuple[list[str], list[dict]]:
    """读取一张表的若干行，返回 (字段名, 行字典列表)。limit<=0 表示全部。"""
    t = _safe_table(table)
    conn = _conn()
    try:
        cur = conn.execute(
            f'SELECT * FROM "{t}" LIMIT ?', (-1 if limit <= 0 else int(limit),)
        )
        return [d[0] for d in cur.description], [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def db_file_size() -> int:
    """数据库主文件字节数（不含 -wal/-shm），用于页面展示。"""
    try:
        return get_settings().db_path.stat().st_size
    except OSError:
        return 0


def run_readonly_query(sql: str, limit: int = 200) -> tuple[list[str], list[dict]]:
    """执行一条只读 SQL，返回 (字段名, 行字典列表)。

    两层保护：语句必须以 SELECT/WITH/PRAGMA 开头；连接打开 `query_only`，
    即使判断被绕过，SQLite 也会拒绝任何写操作。
    """
    text = (sql or "").strip()
    if not text:
        raise ValueError("SQL 为空")
    if not text.lower().startswith(("select", "with", "pragma")):
        raise ValueError("只允许 SELECT / WITH / PRAGMA 查询")

    settings = get_settings()
    conn = sqlite3.connect(settings.db_path, timeout=_BUSY_TIMEOUT_S)
    try:
        conn.execute("PRAGMA query_only = ON")
        cur = conn.execute(text)  # execute 只接受单条语句，天然挡住多语句拼接
        cols = [d[0] for d in cur.description or []]
        return cols, [dict(zip(cols, r)) for r in cur.fetchmany(limit)]
    finally:
        conn.close()


# ---- 账号 app_user ----
#
# 密码哈希不在这里做（见 auth.py）：db 层只管存，不关心算法，
# 这样以后换哈希参数不需要改数据访问代码。

_USER_COLS = (
    "id, username, role, display_name, team, manager_id, active, created_at, last_login_at"
)


def list_users(role: str | None = None, manager_id: int | None = None,
               active_only: bool = False) -> list[dict]:
    """列出账号，可按角色 / 直属经理过滤，按角色优先级 + 姓名排序。"""
    cond, params = "", []
    if role:
        cond += " AND role = ?"
        params.append(role)
    if manager_id is not None:
        cond += " AND manager_id = ?"
        params.append(manager_id)
    if active_only:
        cond += " AND active = 1"
    conn = _conn()
    try:
        rows = conn.execute(
            f"SELECT {_USER_COLS} FROM app_user WHERE 1=1{cond} "
            "ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'manager' THEN 1 ELSE 2 END, id",
            params,
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_user(user_id: int) -> dict | None:
    conn = _conn()
    try:
        row = conn.execute(
            f"SELECT {_USER_COLS} FROM app_user WHERE id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_username(username: str) -> dict | None:
    """按账号取用户（含 password_hash，仅供 auth 校验用）。"""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM app_user WHERE username = ?", ((username or "").strip(),)
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_user(
    username: str,
    password_hash: str,
    role: str,
    display_name: str,
    team: str | None = None,
    manager_id: int | None = None,
) -> int:
    """新建账号，返回 id。账号重复会抛 sqlite3.IntegrityError。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO app_user (username, password_hash, role, display_name, team,"
            " manager_id, active, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
            (username.strip(), password_hash, role, display_name.strip(), team, manager_id, _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def update_user(user_id: int, **fields) -> None:
    """更新账号资料（只接受白名单字段）。"""
    allowed_keys = ("display_name", "team", "manager_id", "role", "active")
    allowed = {k: v for k, v in fields.items() if k in allowed_keys}
    if not allowed:
        return
    sets = ", ".join(f"{k}=?" for k in allowed)
    conn = _conn()
    try:
        conn.execute(
            f"UPDATE app_user SET {sets} WHERE id = ?", (*allowed.values(), user_id)
        )
        conn.commit()
    finally:
        conn.close()


def set_user_password(user_id: int, password_hash: str) -> None:
    conn = _conn()
    try:
        conn.execute(
            "UPDATE app_user SET password_hash = ? WHERE id = ?", (password_hash, user_id)
        )
        conn.commit()
    finally:
        conn.close()


def touch_login(user_id: int) -> None:
    """记录最近登录时间（登录页显示「上次登录」用）。"""
    conn = _conn()
    try:
        conn.execute(
            "UPDATE app_user SET last_login_at = ? WHERE id = ?", (_now(), user_id)
        )
        conn.commit()
    finally:
        conn.close()


def count_users() -> int:
    conn = _conn()
    try:
        return conn.execute("SELECT COUNT(*) AS c FROM app_user").fetchone()["c"]
    finally:
        conn.close()


def subordinate_ids(manager_id: int) -> list[int]:
    """取某位经理下属（含本人）的账号 id。"""
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT id FROM app_user WHERE manager_id = ? AND active = 1", (manager_id,)
        ).fetchall()
        return [int(manager_id)] + [r["id"] for r in rows]
    finally:
        conn.close()


def assign_orphan_customers(owner_id: int) -> int:
    """把没有归属的客户划给指定代表（旧库升级用），返回受影响行数。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "UPDATE customer SET owner_id = ? WHERE owner_id IS NULL", (owner_id,)
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()


# ---- 多角色看板聚合 ----
#
# 这些函数只做统计，不做业务判断；范围一律用 owner_ids 控制，
# 与列表查询保持同一套语义（None = 全部）。


def rep_rankings(owner_ids=None, days: int = 30) -> list[dict]:
    """按代表统计客户数、近期拜访、简报数、待办与最近拜访日。

    返回每人一行，含 pending（未完成待办数）。
    """
    ids = None if owner_ids is None else [int(i) for i in owner_ids]
    if ids is not None and not ids:
        return []

    cond, params = "", []
    if ids is not None:
        cond = f" AND u.id IN ({','.join('?' * len(ids))})"
        params = list(ids)

    since = (date.today() - timedelta(days=int(days))).isoformat()
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT u.id, u.display_name, u.team, u.role,
                   (SELECT COUNT(*) FROM customer c WHERE c.owner_id = u.id) AS customers,
                   (SELECT COUNT(*) FROM visit v JOIN customer c ON c.id = v.customer_id
                     WHERE c.owner_id = u.id AND v.visit_date >= ?) AS visits_recent,
                   (SELECT COUNT(*) FROM visit v JOIN customer c ON c.id = v.customer_id
                     WHERE c.owner_id = u.id) AS visits_total,
                   (SELECT COUNT(*) FROM brief b JOIN customer c ON c.id = b.customer_id
                     WHERE c.owner_id = u.id) AS briefs,
                   (SELECT MAX(v.visit_date) FROM visit v JOIN customer c ON c.id = v.customer_id
                     WHERE c.owner_id = u.id) AS last_visit
            FROM app_user u
            WHERE u.role = 'rep' AND u.active = 1{cond}
            ORDER BY visits_recent DESC, customers DESC, u.id
            """,
            (since, *params),
        ).fetchall()
        out = [dict(r) for r in rows]
    finally:
        conn.close()

    # 未完成待办：一次查出 {customer_id: n}，再按客户归属汇总到人
    pending = pending_todo_count(owner_ids=ids)
    owner_of = {c["id"]: c.get("owner_id") for c in list_customers(ids)}
    for r in out:
        r["pending"] = sum(
            n for cid, n in pending.items() if owner_of.get(cid) == r["id"]
        )
    return out


def visit_daily_counts(days: int = 30, owner_ids=None, rep_id: int | None = None) -> list[dict]:
    """最近 N 天每天的拜访条数（无记录的日期补 0，供折线图连续显示）。"""
    days = max(1, min(int(days), 365))
    start = date.today() - timedelta(days=days - 1)
    where, params = _owner_where(owner_ids, "c")
    cond, args = "", []
    if rep_id is not None:
        cond = " AND c.owner_id = ?"
        args.append(rep_id)
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT v.visit_date AS d, COUNT(*) AS c FROM visit v "
            "JOIN customer c ON c.id = v.customer_id "
            f"WHERE v.visit_date >= ?{cond}{where} GROUP BY v.visit_date",
            (start.isoformat(), *args, *params),
        ).fetchall()
    finally:
        conn.close()

    got = {r["d"]: r["c"] for r in rows}
    out = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        out.append({"date": d, "count": got.get(d, 0)})
    return out


def visit_counts_by_day(
    owner_ids=None, days: int = 30, rep_id: int | None = None
) -> list[dict]:
    """按「日期 × 代表」统计拜访条数：每天每人一行，没有拜访的组合不出现。

    只取计数，不碰 key_points / raw_text / todos——地区经理的拜访数量视图专用。
    返回 [{visit_date, rep_id, rep_name, visits, customers}]，日期倒序。
    """
    days = max(1, min(int(days), 365))
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    where, params = _owner_where(owner_ids, "c")
    cond, args = "", []
    if rep_id is not None:
        cond = " AND c.owner_id = ?"
        args.append(rep_id)
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT v.visit_date AS visit_date, c.owner_id AS rep_id,
                   COALESCE(u.display_name, '未分配') AS rep_name,
                   COUNT(*) AS visits,
                   COUNT(DISTINCT v.customer_id) AS customers
            FROM visit v
            JOIN customer c ON c.id = v.customer_id
            LEFT JOIN app_user u ON u.id = c.owner_id
            WHERE v.visit_date >= ?{cond}{where}
            GROUP BY v.visit_date, c.owner_id
            ORDER BY v.visit_date DESC, u.display_name
            """,
            (since, *args, *params),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def visit_activity_metrics(owner_ids=None, rep_id: int | None = None) -> dict:
    """拜访数量指标：今天 / 近 7 天 / 近 30 天的次数，活跃代表数。

    「活跃」定义为近 7 天有拜访记录的代表（按客户归属算）。
    """
    today = date.today()
    d7 = (today - timedelta(days=6)).isoformat()
    d30 = (today - timedelta(days=29)).isoformat()
    where, params = _owner_where(owner_ids, "c")
    cond, args = "", []
    if rep_id is not None:
        cond = " AND c.owner_id = ?"
        args.append(rep_id)
    conn = _conn()
    try:
        row = conn.execute(
            f"""
            SELECT
              SUM(CASE WHEN v.visit_date = ? THEN 1 ELSE 0 END) AS today,
              SUM(CASE WHEN v.visit_date >= ? THEN 1 ELSE 0 END) AS d7,
              SUM(CASE WHEN v.visit_date >= ? THEN 1 ELSE 0 END) AS d30,
              COUNT(DISTINCT CASE WHEN v.visit_date >= ? THEN c.owner_id END) AS active_reps,
              COUNT(DISTINCT CASE WHEN v.visit_date >= ? THEN v.customer_id END) AS customers
            FROM visit v
            JOIN customer c ON c.id = v.customer_id
            WHERE v.visit_date >= ?{cond}{where}
            """,
            (
                today.isoformat(),
                d7,
                d30,
                d7,
                d30,
                d30,
                *args,
                *params,
            ),
        ).fetchone()
        out = {k: int(row[k] or 0) for k in ("today", "d7", "d30", "active_reps", "customers")}
    finally:
        conn.close()
    out["avg_per_day"] = round(out["d30"] / 30, 1) if out["d30"] else 0.0
    return out


def visit_rep_summary(
    owner_ids=None, days: int = 30, rep_id: int | None = None
) -> list[dict]:
    """期间每位代表的拜访总量：次数、覆盖客户数、有拜访天数、最近拜访日。

    与 `visit_counts_by_day` 同一口径（含今天共 days 天），只统计不取内容。
    """
    days = max(1, min(int(days), 365))
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    where, params = _owner_where(owner_ids, "c")
    cond, args = "", []
    if rep_id is not None:
        cond = " AND c.owner_id = ?"
        args.append(rep_id)
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT c.owner_id AS rep_id, COALESCE(u.display_name, '未分配') AS rep_name,
                   COUNT(*) AS visits,
                   COUNT(DISTINCT v.customer_id) AS customers,
                   COUNT(DISTINCT v.visit_date) AS active_days,
                   MAX(v.visit_date) AS last_visit
            FROM visit v
            JOIN customer c ON c.id = v.customer_id
            LEFT JOIN app_user u ON u.id = c.owner_id
            WHERE v.visit_date >= ?{cond}{where}
            GROUP BY c.owner_id
            ORDER BY visits DESC, u.display_name
            """,
            (since, *args, *params),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def visits_for_review(
    owner_ids=None,
    rep_id: int | None = None,
    days: int = 90,
    limit: int = 200,
) -> list[dict]:
    """拜访审阅列表：团队内的拜访记录，带客户、归属代表与点评数。"""
    since = (date.today() - timedelta(days=max(1, int(days)))).isoformat()
    where, params = _owner_where(owner_ids, "c")
    cond, args = "", []
    if rep_id is not None:
        cond = " AND c.owner_id = ?"
        args.append(rep_id)
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT v.*, c.name AS customer_name, c.hospital AS hospital,
                   c.department AS department, c.owner_id AS owner_id,
                   u.display_name AS rep_name, u.team AS rep_team,
                   (SELECT COUNT(*) FROM visit_comment vc WHERE vc.visit_id = v.id) AS comment_count
            FROM visit v
            JOIN customer c ON c.id = v.customer_id
            LEFT JOIN app_user u ON u.id = c.owner_id
            WHERE v.visit_date >= ?{cond}{where}
            ORDER BY v.visit_date DESC, v.id DESC
            LIMIT ?
            """,
            (since, *args, *params, limit),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def overview_metrics(owner_ids=None) -> dict:
    """看板顶部指标：客户、近 30 天拜访、简报、未完成待办、覆盖率。"""
    customers = list_customers_with_stats(owner_ids)
    total = len(customers)
    covered = sum(1 for c in customers if (c.get("last_visit") or "") >=
                  (date.today() - timedelta(days=30)).isoformat())
    return {
        "customers": total,
        "visits_30": count_visits(owner_ids=owner_ids, since_days=30),
        "visits_total": count_visits(owner_ids=owner_ids),
        "briefs": count_briefs(owner_ids=owner_ids),
        "pending": sum(c.get("pending_todos", 0) for c in customers),
        "covered": covered,
        "coverage": round(covered / total, 3) if total else 0.0,
    }


def adoption_rate(owner_ids=None) -> dict:
    """采纳率：被编辑后保存的简报/纪要占比（edited=1 / 总数）。

    口径见 product/metrics/tracking-spec.md（目标 ≥60%）。
    """
    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        brief = conn.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(edited), 0) AS edited "
            f"FROM brief b JOIN customer c ON c.id = b.customer_id WHERE 1=1{where}",
            params,
        ).fetchone()
        visit = conn.execute(
            "SELECT COUNT(*) AS total, COALESCE(SUM(edited), 0) AS edited "
            f"FROM visit v JOIN customer c ON c.id = v.customer_id WHERE 1=1{where}",
            params,
        ).fetchone()
    finally:
        conn.close()

    def _r(row) -> dict:
        total = int(row["total"] or 0)
        edited = int(row["edited"] or 0)
        return {
            "total": total,
            "edited": edited,
            "rate": round(edited / total, 3) if total else 0.0,
        }

    return {"brief": _r(brief), "visit": _r(visit)}


def weekly_time_saved(owner_ids=None, weeks: int = 8) -> list[dict]:
    """北极星指标：按周统计简报/纪要生成次数，套省时基准算周省时。

    省时基准（tracking-spec）：简报 45min、纪要 17min（取中值）。
    返回按周正序的 [{week_start, week_end, briefs, visits, hours_saved}]。
    """
    weeks = max(1, min(int(weeks), 52))
    where, params = _owner_where(owner_ids, "c")
    conn = _conn()
    try:
        brief_rows = conn.execute(
            "SELECT substr(b.created_at, 1, 10) AS d, COUNT(*) AS c "
            f"FROM brief b JOIN customer c ON c.id = b.customer_id "
            f"WHERE 1=1{where} GROUP BY substr(b.created_at, 1, 10)",
            params,
        ).fetchall()
        visit_rows = conn.execute(
            "SELECT substr(v.created_at, 1, 10) AS d, COUNT(*) AS c "
            f"FROM visit v JOIN customer c ON c.id = v.customer_id "
            f"WHERE 1=1{where} GROUP BY substr(v.created_at, 1, 10)",
            params,
        ).fetchall()
    finally:
        conn.close()

    brief_by_day = {r["d"]: int(r["c"]) for r in brief_rows}
    visit_by_day = {r["d"]: int(r["c"]) for r in visit_rows}

    today = date.today()
    this_monday = today - timedelta(days=today.weekday())
    out: list[dict] = []
    for i in range(weeks):
        week_start = this_monday - timedelta(weeks=weeks - 1 - i)
        week_end = week_start + timedelta(days=6)
        briefs = visits = 0
        for j in range(7):
            d = (week_start + timedelta(days=j)).isoformat()
            briefs += brief_by_day.get(d, 0)
            visits += visit_by_day.get(d, 0)
        hours = (briefs * 45 + visits * 17) / 60.0
        out.append({
            "week_start": week_start.isoformat(),
            "week_end": week_end.isoformat(),
            "briefs": briefs,
            "visits": visits,
            "hours_saved": round(hours, 1),
        })
    return out


# ---- 经理点评 visit_comment ----


def add_visit_comment(visit_id: int, user_id: int, content: str) -> int:
    """给一条拜访记录加点评，返回 id。"""
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO visit_comment (visit_id, user_id, content, created_at)"
            " VALUES (?, ?, ?, ?)",
            (visit_id, user_id, (content or "").strip(), _now()),
        )
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def list_visit_comments(visit_id: int) -> list[dict]:
    """某条拜访记录的点评（含点评人姓名与角色），按时间正序。"""
    conn = _conn()
    try:
        rows = conn.execute(
            """
            SELECT vc.*, u.display_name AS author, u.role AS author_role
            FROM visit_comment vc LEFT JOIN app_user u ON u.id = vc.user_id
            WHERE vc.visit_id = ? ORDER BY vc.id
            """,
            (visit_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def comments_for_visits(visit_ids: list[int]) -> dict[int, list[dict]]:
    """批量取多条拜访记录的点评，返回 {visit_id: [点评]}。"""
    ids = [int(i) for i in visit_ids]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    conn = _conn()
    try:
        rows = conn.execute(
            f"""
            SELECT vc.*, u.display_name AS author, u.role AS author_role
            FROM visit_comment vc LEFT JOIN app_user u ON u.id = vc.user_id
            WHERE vc.visit_id IN ({marks}) ORDER BY vc.visit_id, vc.id
            """,
            tuple(ids),
        ).fetchall()
    finally:
        conn.close()

    out: dict[int, list[dict]] = {}
    for r in rows:
        out.setdefault(r["visit_id"], []).append(dict(r))
    return out


def delete_visit_comment(comment_id: int, user_id: int | None = None) -> None:
    """删除点评。传 user_id 时只允许删自己写的。"""
    conn = _conn()
    try:
        if user_id is None:
            conn.execute("DELETE FROM visit_comment WHERE id = ?", (comment_id,))
        else:
            conn.execute(
                "DELETE FROM visit_comment WHERE id = ? AND user_id = ?",
                (comment_id, user_id),
            )
        conn.commit()
    finally:
        conn.close()




"""数据库：用业务视角看数据，并把「普通数据」和「向量库」分开。

两个页签：
- **业务数据**  你录入的东西（客户 / 拜访 / 简报 / 对话 / 设置）。列名中文化，
  关联字段翻成人名，不出现 customer_id 这类内部字段。这是唯一真相源。
- **向量库**    AI 检索用的索引副本。按「公共知识库 / 客户画像 / 拜访纪要」分组，
  不出现 doc_name、doc_type、vec 这些术语。

最底下的「开发者视图」保留原始表和只读 SQL，排查问题时用。
"""
from __future__ import annotations

import json

import streamlit as st

from src import auth, db, index_sync, todos
from src.ui import session
from src.ui.core import _show_flash

# 文档类型 → 人话
_DOC_TYPE_TEXT = {
    "faq": "问答",
    "template": "模板",
    "policy": "流程制度",
    "competitor": "竞品",
    "training": "培训",
    "customer_profile": "客户画像",
    "visit_note": "拜访纪要",
    "brief": "拜访简报",
    "other": "其他",
}

# 公共资料能出现的类型（私有分块之外都算）
_PUBLIC_TYPES = {"faq", "template", "policy", "competitor", "training", "other"}

# 系统设置的 key → 中文名
_SETTING_INFO = {
    "index_embedding_signature": "索引所用的向量模型",
    "index_embedding_backend": "文字转成向量的方式",
    "index_vector_backend": "向量存在哪里",
    "index_collection": "向量库里的集合名",
    "todo_remind_days": "待办提醒",
}
_VALUE_TEXT = {
    "bge": "语义模型（bge-small-zh）",
    "hash": "哈希向量（降级模式，语义能力弱）",
    "chroma": "Chroma 向量库",
    "brute": "内存暴力扫描（未启用 Chroma）",
}

# 原始表下拉的顺序：业务表在前，系统表在后
_DEV_TABLE_ORDER = (
    "app_user", "customer", "visit", "visit_comment", "brief", "chunk",
    "chat_session", "chat_message", "setting", "audit_review",
)

# 默认不展开的字段：向量是一串 512 维浮点，人读不了，还会把表格撑爆
_HEAVY_COLS = {"vec"}


def _cut(text, n: int = 40) -> str:
    """单行截断，用于表格里的长文本列。"""
    s = "" if text is None else str(text).replace("\r", " ").replace("\n", " ").strip()
    return s if len(s) <= n else s[:n] + "…"


def _fmt_time(s) -> str:
    """2026-11-23T10:08:50 → 11-23 10:08；格式不符就原样返回。"""
    t = (s or "").strip()
    if len(t) >= 16 and t[4] == "-" and t[10] in "T ":
        return f"{t[5:10]} {t[11:16]}"
    return t or "—"


def _brief_summary(content, n: int = 44) -> str:
    """简报正文是 JSON，取「本次沟通目标」作为摘要；解析失败就截原文。

    简报是**拜访前**生成的，字段是「客户关注点 / 历史遗留问题 / 本次沟通目标 /
    禁忌提醒 / 建议开场 / 可引用资料要点」，最能代表一份简报的是沟通目标。
    """
    try:
        d = json.loads(content or "")
    except (ValueError, TypeError):
        return _cut(content, n)

    if isinstance(d, dict):
        for key in ("本次沟通目标", "沟通目标", "客户关注点", "要点", "summary"):
            v = d.get(key)
            if isinstance(v, list) and v:
                return _cut("；".join(str(x) for x in v), n)
            if isinstance(v, str) and v.strip():
                return _cut(v, n)
        for k, v in d.items():  # 兜底：取第一个有内容的业务字段
            if k.startswith("_"):
                continue
            if isinstance(v, list) and v:
                return _cut("；".join(str(x) for x in v), n)
            if isinstance(v, str) and v.strip():
                return _cut(v, n)
    if isinstance(d, list) and d:
        return _cut("；".join(str(x) for x in d), n)
    return _cut(str(d), n)


def _setting_display(key: str, value) -> str:
    """把 setting 的值翻成中文，别让人猜 bge / chroma 是什么。"""
    v = (value or "").strip()
    if not v:
        return "（未设置）"
    if key == "index_embedding_signature":
        parts = v.split(":")
        if len(parts) >= 3:
            kind = {"bge": "语义模型", "hash": "哈希"}.get(parts[0], parts[0])
            return f"{kind} · {parts[1].split('/')[-1]} · {parts[2]} 维"
        return v
    if key == "todo_remind_days":
        return f"提前 {v} 天（0 = 只提醒当天）"
    return _VALUE_TEXT.get(v, v)


# ---------------- 页签一：业务数据 ----------------


def _tab_business() -> None:
    st.caption("你录入的全部内容。这里只读，要改请去对应页面。")

    customers = db.list_customers_with_stats()
    st.markdown(f"**客户 · {len(customers)} 位**")
    if customers:
        st.dataframe(
            [
                {
                    "姓名": c.get("name") or "",
                    "医院": c.get("hospital") or "",
                    "科室": c.get("department") or "",
                    "职称": c.get("title") or "",
                    "归属代表": c.get("owner_name") or "未分配",
                    "关注点": (c.get("focus") or "").replace(",", "、"),
                    "拜访": c.get("visit_count", 0),
                    "简报": c.get("brief_count", 0),
                    "待办": c.get("pending_todos", 0),
                    "最近拜访": c.get("last_visit") or "—",
                }
                for c in customers
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("还没有客户。去「客户档案」新建一位。")

    visits = db.list_all_visits()
    indexed = db.indexed_visit_ids()
    st.markdown(f"**拜访记录 · {len(visits)} 条**")
    st.caption("最后一列表示是否已加入语义检索——只有入库的记录才能被问答按语义召回。")
    if visits:
        st.dataframe(
            [
                {
                    "日期": v.get("visit_date") or "",
                    "客户": v.get("customer_name") or "（客户已删除）",
                    "代表": v.get("owner_name") or "未分配",
                    "方式": v.get("mode") or "",
                    "沟通要点": _cut(v.get("key_points"), 36),
                    "待办": len(todos.parse(v.get("todos"))),
                    "已入库": "✓" if v["id"] in indexed else "—",
                }
                for v in visits
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("还没有拜访记录。去「拜访复盘」记一条。")

    briefs = db.list_all_briefs()
    st.markdown(f"**拜访简报 · {len(briefs)} 份**")
    if briefs:
        st.dataframe(
            [
                {
                    "客户": b.get("customer_name") or "（客户已删除）",
                    "生成时间": _fmt_time(b.get("created_at")),
                    "内容摘要": _brief_summary(b.get("content")),
                }
                for b in briefs
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("还没有简报。在「客户档案」里生成一份。")

    sessions = db.list_chat_sessions()
    st.markdown(f"**智能问答历史 · {len(sessions)} 段对话**")
    if sessions:
        st.dataframe(
            [
                {
                    "对话标题": s.get("title") or "（未命名）",
                    "消息数": s.get("msg_count", 0),
                    "最后更新": _fmt_time(s.get("updated_at")),
                }
                for s in sessions
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("还没有对话。去「智能问答」问一句。")

    users = db.list_users()
    st.markdown(f"**账号 · {len(users)} 个**")
    st.caption("密码只存加盐哈希，这里看不到明文。账号的增改请在「账号管理」操作。")
    st.dataframe(
        [
            {
                "姓名": u.get("display_name") or "",
                "账号": u.get("username") or "",
                "角色": auth.role_label(u.get("role")),
                "团队": u.get("team") or "—",
                "状态": "启用" if u.get("active") else "已停用",
                "最近登录": _fmt_time(u.get("last_login_at")),
            }
            for u in users
        ],
        width="stretch",
        hide_index=True,
    )

    all_comments = db.comments_for_visits([v["id"] for v in visits])
    flat = [(vid, c) for vid, items in all_comments.items() for c in items]
    st.markdown(f"**经理点评 · {len(flat)} 条**")
    if flat:
        st.dataframe(
            [
                {
                    "拜访日期": next(
                        (v.get("visit_date") for v in visits if v["id"] == vid), "—"
                    ),
                    "点评人": c.get("author") or "—",
                    "内容": _cut(c.get("content"), 50),
                    "时间": _fmt_time(c.get("created_at")),
                }
                for vid, c in flat
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("还没有点评。地区经理可在「拜访审阅」里写。")

    st.markdown("**系统设置**")
    settings = db.list_settings()
    # 按下面的业务顺序排，未知 key 排在最后
    order = list(_SETTING_INFO)
    keys = sorted(
        settings,
        key=lambda k: (order.index(k) if k in order else len(order), k),
    )
    rows = [{"项目": _SETTING_INFO.get(k, k), "当前值": _setting_display(k, settings[k])} for k in keys]
    if rows:
        st.dataframe(rows, width="stretch", hide_index=True)
    else:
        st.info("还没有写入任何设置。")


# ---------------- 页签二：向量库 ----------------


def _tab_vector() -> None:
    st.caption(
        "AI 检索用的索引。每条向量 = 一段文字 + 一串数字坐标；"
        "提问时先按坐标找相近段落，再交给模型作答。内容都派生自左边，删了能重建。"
    )

    chunks = db.all_chunks()
    parts = (db.get_setting("index_embedding_signature") or "").split(":")
    model = parts[1].split("/")[-1] if len(parts) >= 2 else "—"
    dim = parts[2] if len(parts) >= 3 else "—"

    c1, c2, c3 = st.columns(3)
    c1.metric("向量条数", len(chunks))
    c2.metric("每条维度", dim)
    c3.metric("向量模型", model)

    info = index_sync.check(light=True)
    if info.get("status") not in ("ok", "empty"):
        st.warning(info.get("message") or "索引状态异常。")

    if not chunks:
        st.info("向量库还是空的。去「我的数据 → 导入资料到向量库」上传。")
        return

    st.divider()

    # ---- 公共知识库 ----
    public = [c for c in chunks if c.get("doc_type") in _PUBLIC_TYPES]
    by_doc: dict[str, list[dict]] = {}
    for c in public:
        by_doc.setdefault(c.get("doc_name") or "未命名", []).append(c)

    st.markdown(f"**公共资料 · {len(public)} 条 · {len(by_doc)} 份资料**")
    st.caption("派生自「我的数据 → 导入资料」上传的文档，任何人提问都能检索到。")
    if not by_doc:
        st.info("还没有公共资料。去「我的数据」上传。")
    for name, items in sorted(by_doc.items(), key=lambda kv: -len(kv[1])):
        kind = _DOC_TYPE_TEXT.get(items[0].get("doc_type"), items[0].get("doc_type") or "")
        with st.expander(f"{name} · {kind} · {len(items)} 块"):
            st.dataframe(
                [
                    {"小节": c.get("page") or "—", "内容": _cut(c.get("content"), 90)}
                    for c in items
                ],
                width="stretch",
                hide_index=True,
            )

    # ---- 客户画像 ----
    profiles = [c for c in chunks if c.get("doc_type") == "customer_profile"]
    st.markdown(f"**客户画像 · {len(profiles)} 条**")
    st.caption("派生自客户档案。改了档案会自动重建，删客户会一起清掉。")
    if profiles:
        names = {c["id"]: c for c in db.list_customers()}
        rows = []
        for c in profiles:
            cust = names.get(c.get("customer_id")) or {}
            where = " · ".join(
                x for x in (cust.get("hospital"), cust.get("department")) if x
            )
            rows.append(
                {
                    "客户": cust.get("name") or f"（已删除的客户 #{c.get('customer_id')}）",
                    "医院 · 科室": where or "—",
                    "画像内容": _cut(c.get("content"), 90),
                }
            )
        st.dataframe(rows, width="stretch", hide_index=True)
    else:
        st.info("还没有客户画像。新增或编辑客户后会自动生成。")

    # ---- 拜访纪要 ----
    notes = [c for c in chunks if c.get("doc_type") == "visit_note"]
    st.markdown(f"**拜访纪要 · {len(notes)} 条**")
    st.caption("派生自拜访记录，必须人工点「确认入库」才写入；原始记录不入库。")
    if notes:
        st.dataframe(
            [
                {
                    "来源": c.get("doc_name") or "",
                    "小节": c.get("page") or "—",
                    "内容": _cut(c.get("content"), 90),
                }
                for c in notes
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        total = db.count_visits()
        pending = max(total - len(db.indexed_visit_ids()), 0)
        st.info(
            f"还没有拜访纪要入库。你有 {total} 条拜访记录，其中 {pending} 条未加入 —— "
            "去「我的数据 → 向量数据库 → 拜访纪要」点「加入」，也可以整类批量加入。"
        )

    # ---- 拜访简报 ----
    brief_chunks = [c for c in chunks if c.get("doc_type") == "brief"]
    st.markdown(f"**拜访简报 · {len(brief_chunks)} 条**")
    st.caption("派生自拜访简报，同样要人工点「加入向量库」才写入；简报原件仍在业务库里。")
    if brief_chunks:
        st.dataframe(
            [
                {
                    "来源": c.get("doc_name") or "",
                    "小节": c.get("page") or "—",
                    "内容": _cut(c.get("content"), 90),
                }
                for c in brief_chunks
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        total_b = db.count_briefs()
        pending_b = max(total_b - len(db.indexed_brief_ids()), 0)
        st.info(
            f"还没有简报入库。你有 {total_b} 份简报，其中 {pending_b} 份未加入 —— "
            "去「我的数据 → 向量数据库 → 拜访简报」点「加入」。"
        )


# ---------------- 页签三：开发者视图 ----------------


def _preview(v, chars: int = 80):
    """长文本压成单行预览；数字保留原类型，方便点列头排序。"""
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    s = str(v).replace("\r", " ").replace("\n", " · ")
    return s if len(s) <= chars else s[:chars] + "…"


def _dev_view() -> None:
    st.caption("原始表结构 + 只读 SQL。日常不需要看这里，排查问题时用。")

    tables = db.list_tables()
    if not tables:
        st.info("数据库里还没有表。")
        return

    order = list(_DEV_TABLE_ORDER)
    tables.sort(key=lambda t: (
        order.index(t["table"]) if t["table"] in order else len(order), t["table"]
    ))
    meta_by_table = {t["table"]: t for t in tables}

    left, mid, right = st.columns([2, 1, 1])
    with left:
        table = st.selectbox(
            "原始表",
            list(meta_by_table),
            format_func=lambda k: f'{k}（{meta_by_table[k]["rows"]} 行）',
            key="db_table",
        )
    with mid:
        limit = st.selectbox(
            "显示行数", [20, 50, 100, 500, 0], index=2,
            format_func=lambda n: "全部" if n <= 0 else f"{n} 行", key="db_limit",
        )
    with right:
        show_heavy = st.checkbox("显示 vec 等大字段", value=False, key="db_heavy")

    meta = meta_by_table[table]
    cols = [c for c in meta["columns"] if show_heavy or c not in _HEAVY_COLS]
    hidden = [c for c in meta["columns"] if c not in cols]
    if hidden:
        st.caption(f"已隐藏字段：{', '.join(hidden)}。勾选右上角可显示原值。")

    _, rows = db.fetch_table_rows(table, limit=limit)
    if not rows:
        st.info("这张表是空的。")
    else:
        event = st.dataframe(
            [{c: _preview(r.get(c)) for c in cols} for r in rows],
            width="stretch",
            hide_index=True,
            on_select="rerun",
            selection_mode="single-row",
            key=f"db_df_{table}",
        )
        picked = list(getattr(event.selection, "rows", []) or []) if event else []
        if picked and picked[0] < len(rows):
            row = rows[picked[0]]
            st.markdown("**这一行的完整内容**")
            for k in cols:
                v = row.get(k)
                st.markdown(f"`{k}`")
                st.code("（空）" if v is None else str(v), language=None)
        else:
            tail = "" if limit <= 0 else f"，当前显示前 {len(rows)} 行"
            st.caption(f"共 {meta['rows']} 行{tail}。点任意一行可查看完整内容。")

    st.divider()
    st.caption("只支持 SELECT / WITH / PRAGMA，写语句会被拒绝。最多返回 200 行。")
    sql = st.text_area(
        "SQL", value="select * from customer", height=110, key=f"db_sql_{table}"
    )
    if st.button("执行查询", key="db_sql_run"):
        try:
            q_cols, q_rows = db.run_readonly_query(sql)
        except Exception as e:
            st.error(f"查询失败：{e}")
        else:
            if not q_rows:
                st.info("查询没有返回数据。")
            else:
                st.dataframe(
                    [{c: _preview(r.get(c)) for c in q_cols} for r in q_rows],
                    width="stretch",
                    hide_index=True,
                    key="db_sql_result",
                )
                st.caption(f"返回 {len(q_rows)} 行（最多 200 行）。")


def page_database():
    # 纵深防御：菜单里本来就只有管理人员能进来，这里再挡一次
    if not session.can_manage_users():
        st.error("该页面仅管理人员可用。")
        return

    st.header("数据库")
    _show_flash()
    st.caption(
        "「业务数据」是你录入的内容，「向量库」是 AI 用来检索的索引副本。"
        "索引由业务数据派生，删了能重建，源数据不受影响。"
    )

    tab_biz, tab_vec, tab_dev = st.tabs(["业务数据", "向量库", "开发者视图"])
    with tab_biz:
        _tab_business()
    with tab_vec:
        _tab_vector()
    with tab_dev:
        _dev_view()

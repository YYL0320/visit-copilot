"""我的数据（医药代表 / 管理人员）：把自己库里的内容当成一叠文档来读。

为什么不做表格：代表关心的是「我手上有什么资料」，不是行列统计。
所以每一条数据都渲染成一份文档——文件名 + 正文。

页面按「库」分成两块，一眼分得清：
- 普通数据库（SQLite）：客户档案 / 拜访记录 / 问答记录，逐条存储（原件）；
- 向量数据库（Chroma）：客户画像 / 拜访纪要 / 公共资料，切块转向量（检索副本）。

两块的关系是本页的重点：普通库里的记录**不会自动进向量库**——
客户画像随档案自动维护，拜访纪要要在这里手动点「加入」，
所以每行都标了「已入库 / 未入库」，并支持单条或整类加入。
页面底部是独立的导入区：上传资料时可选导入普通数据库或向量数据库。

浏览方式：先选存储库 / 客户 / 类型 / 日期，点「确认查看」后才在下方列出数据，
每行右侧的「查看」按钮展开正文。

边界：
- 数据范围只走 `session.scope_ids()`：代表=本人，管理人员=全公司；管理人员还可
  下拉选择某位代表。管理人员视图始终只列数据清单（文件名与类型），不展示正文。
- 向量库只列文件名与入库状态，不展示分块（分块是 AI 的内部索引，人不需要读）。
- 正文只读；要改内容去对应页面。
"""
from __future__ import annotations

from datetime import datetime
from functools import partial

import streamlit as st

from src import db, ingest, service, todos
from src.ui import session
from src.ui.blocks.import_docs import docs_dir, upload_panel
from src.ui.blocks.stats import esc, page_header, today_str
from src.ui.core import _flash, _html, _show_flash

# 存储库：两份库的浏览入口
_STORES = ("普通数据库（SQLite）", "向量数据库（Chroma）")

# 文档类型 → 人话（知识库文件用）
_DOC_TYPE = {
    "faq": "问答",
    "template": "模板",
    "policy": "流程制度",
    "competitor": "竞品",
    "training": "培训",
    "other": "其他",
}

# 公共知识库的类型：客户画像 / 拜访纪要是派生数据，这里不列
_PUBLIC_TYPES = set(_DOC_TYPE)
_DOC_TYPE_KEY = {v: k for k, v in _DOC_TYPE.items()}

# 取多少份进内存（导出用全量；页面按筛选结果平铺）
_MAX_VISITS = 200
_MAX_CHATS = 50


def _s(value) -> str:
    """统一成去空白的字符串。"""
    return ("" if value is None else str(value)).strip()


def _kv(label: str, value) -> str:
    """一行「标签：值」，值空就整行不要。"""
    v = _s(value)
    return f"{label}：{v}" if v else ""


def _join(*parts) -> str:
    return " · ".join(p for p in (_s(x) for x in parts) if p)


def _fname(*parts) -> str:
    """拼文件名：去掉换行、斜杠这类会让人误以为是路径的字符。"""
    out = []
    for p in parts:
        t = _s(p).replace("/", "·").replace("\\", "·").replace("\n", " ")
        if t:
            out.append(t)
    return "-".join(out) or "未命名"


def _dedupe(docs: list[dict]) -> list[dict]:
    """同客户同一天可能有多条记录：重名的文件加序号，别让人分不清。"""
    seen: dict[str, int] = {}
    for doc in docs:
        name = doc["name"]
        if name in seen:
            seen[name] += 1
            stem = name[:-3] if name.endswith(".md") else name
            doc["name"] = f"{stem}-{seen[name]}.md"
        else:
            seen[name] = 1
    return docs


def _fit(text: str, limit: int) -> str:
    t = _s(text)
    return t if len(t) <= limit else t[:limit] + "……（内容较长，此处截断）"


# ---------------- 各类文档的正文 ----------------


def _customer_doc(c: dict) -> dict:
    """一位客户 = 一份档案。"""
    facts = [
        _kv("医院", c.get("hospital")),
        _kv("科室", c.get("department")),
        _kv("职称", c.get("title")),
        _kv("归属", _join(c.get("owner_name"), c.get("owner_team"))),
        _kv("关注点", (c.get("focus") or "").replace(",", "、")),
    ]
    body = "\n".join(x for x in facts if x)
    notes = _s(c.get("notes"))
    if notes:
        body += "\n\n【备注】\n" + notes
    stat = (
        f"拜访 {c.get('visit_count', 0)} 次　"
        f"未完成待办 {c.get('pending_todos', 0)} 项　最近拜访 {c.get('last_visit') or '—'}"
    )
    body += "\n\n【概况】\n" + stat
    return {
        "name": _fname(c.get("name"), c.get("hospital")) + ".md",
        "tag": "客户档案",
        "meta": f"更新于 {str(c.get('updated_at') or '')[:10] or '—'}",
        "date": str(c.get("updated_at") or "")[:10],
        "body": body,
    }


def _visit_doc(v: dict) -> dict:
    """一条拜访 = 一份纪要文件。"""
    facts = [
        _kv("客户", v.get("customer_name")),
        _kv("医院", _join(v.get("hospital"), v.get("department"))),
        _kv("日期", v.get("visit_date")),
        _kv("方式", v.get("mode")),
        _kv("代表", v.get("owner_name")),
    ]
    body = "\n".join(x for x in facts if x)

    points = _s(v.get("key_points"))
    if points:
        body += "\n\n【沟通要点】\n" + points

    items = todos.parse(v.get("todos"))
    if items:
        lines = []
        for it in items:
            mark = "✓" if it.get("done") else "·"
            due = f"（{it['due']} 到期）" if it.get("due") else ""
            lines.append(f"{mark} {it['task']}{due}")
        body += "\n\n【待办】\n" + "\n".join(lines)

    nxt = _s(v.get("next_steps"))
    if nxt:
        body += "\n\n【下一步】\n" + nxt

    raw = _s(v.get("raw_text"))
    if raw:
        body += "\n\n【原始记录】\n" + _fit(raw, 1200)

    return {
        "name": _fname(v.get("visit_date"), v.get("customer_name"), "拜访记录") + ".md",
        "tag": "拜访记录",
        "meta": _s(v.get("mode")) or "拜访",
        "date": str(v.get("visit_date") or "")[:10],
        "body": body,
    }


def _chat_doc(s: dict, messages: list[dict]) -> dict:
    lines = []
    for m in messages:
        who = "我" if m.get("role") == "user" else "助手"
        lines.append(f"【{who}】\n" + _fit(m.get("content"), 1500))
    return {
        "name": _fname(s.get("title") or "未命名对话", str(s.get("updated_at") or "")[:10]) + ".md",
        "tag": "问答记录",
        "meta": f"{s.get('msg_count', len(messages))} 条消息",
        "date": str(s.get("updated_at") or "")[:10],
        "body": "\n\n".join(lines) or "（这段对话没有内容）",
    }


# ---------------- 渲染 ----------------


def _doc_block(doc: dict) -> None:
    """一份文档：文件名行 + 正文（保留换行）。"""
    _html(
        f"""
        <div class="vc-doc">
          <div class="vc-doc-f">▤ {esc(doc['name'])}
            <em>{esc(doc['tag'])} · {esc(doc['meta'])}</em></div>
          <div class="vc-doc-b">{esc(doc['body'])}</div>
        </div>
        """
    )


def _empty(text: str) -> None:
    st.caption(text)


def _rows(docs: list[dict]) -> None:
    """紧凑模式：只列文件名与类型，正文收起。"""
    body = "".join(
        f"<div class='vc-docrow'><span class='fn'>▤ {esc(d['name'])}</span>"
        f"<span class='meta'>{esc(d['tag'])} · {esc(d['meta'])}</span></div>"
        for d in docs
    )
    _html(f"<div class='vc-doc' style='padding:.35rem 1.05rem'>{body}</div>")


def _public_files() -> list[dict]:
    """公共资料清单：按文件名归并，记录类型、日期、正文与是否已向量化。"""
    contents: dict[str, list[str]] = {}
    kinds: dict[str, str] = {}
    vectorized: dict[str, bool] = {}
    for chunk in db.all_chunks():
        if chunk.get("doc_type") not in _PUBLIC_TYPES:
            continue
        name = _s(chunk.get("doc_name")) or "未命名资料"
        kinds.setdefault(name, _DOC_TYPE.get(chunk.get("doc_type"), "其他"))
        contents.setdefault(name, []).append(_s(chunk.get("content")))
        if _s(chunk.get("vec")):
            vectorized[name] = True
    out = []
    for name, kind in sorted(kinds.items()):
        p = docs_dir() / name
        day = (
            datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d")
            if p.is_file()
            else ""
        )
        out.append(
            {
                "name": name,
                "tag": kind,
                "meta": "已入向量库" if vectorized.get(name) else "仅普通库",
                "date": day,
                "vec": bool(vectorized.get(name)),
                "body": "\n\n".join(c for c in contents.get(name, []) if c),
            }
        )
    return out


def _retag_panel(files: list[dict]) -> None:
    """改公共资料的类型：上传时按文件名推断，推断错了原来没有别的改法。

    改类型不只是换个标签：faq 走逐条问答切块，改成 / 改自 faq 会重新解析入库，
    因此保存后分块数可能变化。
    """
    names = [f["name"] for f in files]
    if not names:
        return
    current = {f["name"]: f["tag"] for f in files}
    labels = list(_DOC_TYPE.values())

    c1, c2, c3 = st.columns([3.2, 2, 1.3], vertical_alignment="bottom")
    name = c1.selectbox("资料", names, key="mydata_retag_doc")
    tag = current.get(name, "其他")
    # key 必须带资料名：固定 key 时 Streamlit 会沿用上一次的选择、
    # 忽略 index，换一份资料后类型不刷新，保存就会把新资料错改成上一份的类型。
    label = c2.selectbox(
        "类型",
        labels,
        index=labels.index(tag) if tag in labels else labels.index("其他"),
        key=f"mydata_retag_type_{name}",
    )
    if not c3.button("保存类型", key="mydata_retag_go"):
        return
    if label == tag:
        st.info("类型没有变化。")
        return

    with st.spinner("正在更新该资料的分块…"):
        try:
            n = ingest.change_doc_type(name, _DOC_TYPE_KEY[label])
        except Exception as e:
            st.error(f"修改失败：{e}")
            return
    _flash(f"「{name}」已改为「{label}」，共 {n} 个分块")
    st.rerun()


def _profile_ids() -> set[int]:
    """已入库的客户画像 id（画像随档案自动维护，只用来显示状态）。"""
    out: set[int] = set()
    for chunk in db.all_chunks(doc_type="customer_profile"):
        tail = _s(chunk.get("doc_name")).rsplit("#", 1)[-1]
        if tail.isdigit():
            out.add(int(tail))
    return out


def _view_row(doc: dict, key: str, mark: str = "", remove=None) -> None:
    """一行数据 + 右侧「查看」；有 remove 时再给一个「移除」按钮。"""
    widths = [4.6, 0.9, 0.9] if remove else [5.6, 1.0]
    cols = st.columns(widths, vertical_alignment="center")
    with cols[0]:
        _html(
            "<div class='vc-docrow' style='padding:.3rem .2rem'>"
            f"<span class='fn'>▤ {esc(doc['name'])}</span>"
            f"<span class='meta'>{esc(doc.get('raw_meta') or doc['meta'])}"
            f"{' · ' + mark if mark else ''}</span></div>"
        )
    open_key = f"mydata_open_{key}"
    opened = bool(st.session_state.get(open_key))
    if cols[1].button(
        "收起" if opened else "查看",
        key=f"mydata_view_{key}",
        use_container_width=True,
    ):
        st.session_state[open_key] = not opened
        st.rerun()
    if remove:
        if cols[2].button("移除", key=f"mydata_rm_{key}", use_container_width=True):
            try:
                remove()
            except Exception as e:
                st.error(f"移出失败：{e}")
                return
            _flash("已移出向量库（记录本身保留）")
            st.rerun()
    if opened:
        _doc_block(doc)


def _view_rows(
    docs: list[dict],
    key_prefix: str,
    can_view: bool = True,
    allow_remove: bool = False,
) -> None:
    """一组数据行；管理员视图只列清单，不给查看/移除按钮。"""
    if not can_view:
        _rows(docs)
        return
    for i, doc in enumerate(docs):
        _view_row(
            doc,
            f"{key_prefix}_{i}",
            remove=doc.get("remove") if allow_remove else None,
        )


def _state_rows(
    docs: list[dict],
    indexed: set[int],
    key_prefix: str,
    empty_text: str,
    can_view: bool = True,
) -> None:
    """带入库状态的行：文件名 + 备注 + 已入库/未入库 + 查看 + 开关按钮。

    docs 里每项由页面注入 id / add / remove（callable），拜访纪要共用这一套渲染，
    省得写两遍还容易写得不一样。
    """
    if not docs:
        _empty(empty_text)
        return
    for doc in docs:
        did = int(doc["id"])
        on = did in indexed
        cols = st.columns(
            [4.6, 0.9, 0.9] if can_view else [5.4, 1.0],
            vertical_alignment="center",
        )
        with cols[0]:
            mark = (
                "<b style='color:#2f7d6d'>已入库</b>"
                if on
                else "<b style='color:#c07a2d'>未入库</b>"
            )
            _html(
                "<div class='vc-docrow' style='padding:.3rem .2rem'>"
                f"<span class='fn'>▤ {esc(doc['name'])}</span>"
                f"<span class='meta'>{esc(doc.get('raw_meta') or doc['meta'])} · {mark}</span></div>",
            )
        opened = False
        if can_view:
            open_key = f"mydata_open_{key_prefix}_{did}"
            opened = bool(st.session_state.get(open_key))
            if cols[1].button(
                "收起" if opened else "查看",
                key=f"mydata_view_{key_prefix}_{did}",
                use_container_width=True,
            ):
                st.session_state[open_key] = not opened
                st.rerun()
            action_col = cols[2]
        else:
            action_col = cols[1]
        with action_col:
            if on:
                if st.button("移出", key=f"{key_prefix}_off_{did}"):
                    try:
                        doc["remove"]()
                    except Exception as e:
                        st.error(f"移出失败：{e}")
                        return
                    _flash("已移出向量库（记录本身保留）")
                    st.rerun()
            elif st.button("加入", key=f"{key_prefix}_on_{did}", type="primary"):
                with st.spinner("正在向量化…"):
                    try:
                        n = doc["add"]()
                    except Exception as e:
                        st.error(f"入库失败：{e}")
                        return
                _flash(f"已入库 {n} 个分块")
                st.rerun()
        if opened:
            _doc_block(doc)


def _index_all(docs: list[dict], indexed: set[int], key_prefix: str, unit: str = "条") -> None:
    """把这一类里还没入库的全部加进向量库（逐条报错，不中断其余）。"""
    pending = [d for d in docs if int(d["id"]) not in indexed]
    if not pending:
        return
    if not st.button(
        f"全部加入向量库（{len(pending)} {unit}）",
        key=f"{key_prefix}_all",
    ):
        return

    done = 0
    with st.spinner(f"正在向量化 {len(pending)} 条，首次会加载模型…"):
        for d in pending:
            try:
                d["add"]()
                done += 1
            except Exception as e:
                st.error(f"「{d['name']}」入库失败：{e}")
    _flash(f"已加入 {done} 条到向量库")
    st.rerun()


def page_my_data() -> None:
    """「我的数据」：只读文档视图。代表=本人；管理人员=全公司，也可按代表看清单。"""
    if not session.is_logged_in():
        st.error("请先登录。")
        return

    user = session.current_user() or {}
    owner_ids = session.scope_ids()
    uid = user.get("id")

    page_header("我的数据", right=today_str())
    _show_flash()

    # 管理人员可按代表查看：选具体代表只看该代表的数据；管理人员视图始终只列清单
    selected_rep_id = None
    if session.role() == "admin":
        reps = db.list_users(role="rep", active_only=True)
        names = ["全部代表"] + [r["display_name"] for r in reps]
        sel_key = "mydata_rep_sel"
        if st.session_state.get(sel_key) not in names:
            st.session_state[sel_key] = names[0]
        sel = st.selectbox(
            "代表",
            names,
            key=sel_key,
            help="选择代表后只看该代表的数据；管理人员视图只列文件名与类型，不展示正文。",
        )
        if sel != "全部代表":
            picked = next((r for r in reps if r["display_name"] == sel), None)
            if picked:
                selected_rep_id = picked["id"]
    if selected_rep_id is not None:
        owner_ids = [selected_rep_id]
        uid = selected_rep_id
    # 管理人员只看清单：选不选代表都不铺正文，避免在「我的数据」里读到代表原文
    list_only = session.role() == "admin"

    customers = db.list_customers_with_stats(owner_ids)
    visits = db.list_all_visits(limit=_MAX_VISITS, owner_ids=owner_ids)
    chat_rows = db.list_chat_sessions(limit=_MAX_CHATS, user_id=uid)
    files = _public_files()
    for f in files:
        f["remove"] = partial(service.unindex_document, f["name"])

    # 入库状态以 chunk 表为准（一次查询拿到全部，不逐条查）
    indexed_v = db.indexed_visit_ids()
    indexed_p = _profile_ids()

    customer_docs = [_customer_doc(c) for c in customers]
    visit_docs = _dedupe([_visit_doc(v) for v in visits])
    chat_docs = _dedupe(
        [_chat_doc(row, db.list_chat_messages(row["id"])) for row in chat_rows]
    )

    # 普通库里也标一句入库状态，避免「看得到记录、搜不到内容」的困惑
    for doc, v in zip(visit_docs, visits):
        doc["raw_meta"] = doc["meta"]
        doc["meta"] += " · " + ("已入向量库" if v["id"] in indexed_v else "未入向量库")

    # 向量库里的行：带上「加入 / 移出」动作，和普通库共用同一份数据
    visit_rows = []
    for doc, v in zip(visit_docs, visits):
        doc["id"] = v["id"]
        doc["add"] = partial(service.index_visit, v["id"])
        doc["remove"] = partial(service.unindex_visit, v["id"])
        visit_rows.append(doc)

    profile_rows = [
        {
            "name": _fname("画像", c.get("name")) + ".md",
            "tag": "客户画像",
            "meta": "随档案自动入库" if c["id"] in indexed_p else "未入库",
            "date": str(c.get("updated_at") or "")[:10],
            "body": _customer_doc(c)["body"],
            "remove": partial(service.unindex_customer_profile, c["id"]),
        }
        for c in customers
    ]

    total_sql = len(customer_docs) + len(visit_docs) + len(chat_docs)
    vec_visits = len([v for v in visits if v["id"] in indexed_v])
    files_vec = [f for f in files if f.get("vec")]
    vec_total = len([c for c in customers if c["id"] in indexed_p]) + vec_visits + len(files_vec)

    # 扉页：两份库各装了什么，先分清楚再看内容
    _html(
        f"""
        <div style="display:flex;flex-wrap:wrap;gap:.6rem;margin-bottom:.5rem">
          <div style="flex:1 1 250px;background:#fff;border:1px solid #e2e7ea;
                      border-left:3px solid #2f7d6d;border-radius:8px;padding:.7rem 1rem;
                      box-shadow:0 1px 2px rgba(28,42,50,.03)">
            <div style="font-size:.7rem;color:#8a98a0;letter-spacing:.03em">
              普通数据库 · SQLite
            </div>
            <div style="font-size:1.2rem;font-weight:700;color:#1c2a32;margin:.12rem 0">
              {total_sql}<span style="font-size:.74rem;font-weight:400;color:#8a98a0"> 条结构化记录</span>
            </div>
            <div style="font-size:.73rem;color:#4a5a63">
              客户 {len(customer_docs)} · 拜访 {len(visit_docs)} · 问答 {len(chat_docs)}
            </div>
          </div>
          <div style="flex:1 1 250px;background:#fff;border:1px solid #e2e7ea;
                      border-left:3px solid #5b6ba8;border-radius:8px;padding:.7rem 1rem;
                      box-shadow:0 1px 2px rgba(28,42,50,.03)">
            <div style="font-size:.7rem;color:#8a98a0;letter-spacing:.03em">
              向量数据库 · Chroma
            </div>
            <div style="font-size:1.2rem;font-weight:700;color:#1c2a32;margin:.12rem 0">
              {vec_total}<span style="font-size:.74rem;font-weight:400;color:#8a98a0"> 条已入库</span>
            </div>
            <div style="font-size:.73rem;color:#4a5a63">
              客户画像 {len([c for c in customers if c['id'] in indexed_p])} · 纪要 {vec_visits} · 资料 {len(files_vec)}
            </div>
          </div>
        </div>
        """
    )
    # 筛选：先选库 / 客户 / 类型 / 日期，点「确认查看」后才在下方铺出数据
    sql_sections = {
        "客户档案": customer_docs,
        "拜访记录": visit_docs,
        "问答记录": chat_docs,
        "公共资料": files,
    }
    vec_sections = {
        "客户画像": profile_rows,
        "拜访纪要": visit_rows,
        "公共资料": files_vec,
    }

    customer_names: list[str] = []
    for c in customers:
        n = _s(c.get("name"))
        if n and n not in customer_names:
            customer_names.append(n)
    name_opts = ["所有客户"] + customer_names

    f1, f2, f3, f4 = st.columns([1.2, 1.3, 1.2, 1.1], vertical_alignment="bottom")
    store = f1.selectbox("存储库", list(_STORES), key="mydata_store")
    if st.session_state.get("mydata_name") not in name_opts:
        st.session_state.pop("mydata_name", None)
    name_pick = f2.selectbox("客户", name_opts, key="mydata_name")

    is_sql = store == _STORES[0]
    sections = sql_sections if is_sql else vec_sections
    kind = f3.selectbox(
        "类型",
        ["全部类型"] + list(sections),
        key="mydata_kind_sql" if is_sql else "mydata_kind_vec",
    )

    # 日期只列出当前范围内确实有记录的日期
    kinds_preview = list(sections) if kind == "全部类型" else [kind]
    date_opts = ["全部日期"] + sorted(
        {
            _s(d.get("date"))
            for k in kinds_preview
            for d in sections[k]
            if _s(d.get("date"))
            and (
                name_pick == "所有客户"
                or name_pick.lower() in _s(d.get("name")).lower()
            )
        },
        reverse=True,
    )
    if st.session_state.get("mydata_date_pick") not in date_opts:
        st.session_state.pop("mydata_date_pick", None)
    day_pick = f4.selectbox("日期", date_opts, key="mydata_date_pick")

    if st.button("确认查看", type="primary", key="mydata_confirm"):
        st.session_state["mydata_query"] = {
            "store": store,
            "name": name_pick,
            "kind": kind,
            "day": day_pick,
        }

    if list_only:
        st.caption("管理人员视图：只列文件名与类型，不展示正文。")

    query = st.session_state.get("mydata_query")
    if not query:
        st.caption("选好条件后点「确认查看」，匹配的数据会显示在下方。")
    else:
        q_is_sql = query["store"] == _STORES[0]
        q_sections = sql_sections if q_is_sql else vec_sections
        q_kinds = (
            list(q_sections)
            if query["kind"] == "全部类型"
            else [query["kind"]]
        )

        def _matched(doc: dict) -> bool:
            if (
                query["name"] != "所有客户"
                and query["name"].lower() not in _s(doc.get("name")).lower()
            ):
                return False
            if query["day"] != "全部日期" and _s(doc.get("date")) != query["day"]:
                return False
            return True

        total_shown = 0
        for k in q_kinds:
            docs = [d for d in q_sections[k] if _matched(d)]
            if not docs:
                continue
            total_shown += len(docs)
            st.markdown(f"**{k} · {len(docs)}**")
            if (not q_is_sql) and k == "拜访纪要":
                _index_all(docs, indexed_v, "vecv", unit="条")
                _state_rows(docs, indexed_v, "vecv", "", can_view=not list_only)
            else:
                _view_rows(
                    docs,
                    f"{'sql' if q_is_sql else 'vec'}_{k}",
                    can_view=not list_only,
                    allow_remove=not q_is_sql,
                )
                if k == "公共资料" and not list_only:
                    _retag_panel(docs)

        if not total_shown:
            st.caption("没有匹配的记录，换个条件再确认试试。")

    # 导入资料单独一栏：可选导入普通数据库或向量数据库
    st.divider()
    _html(
        "<div style='font-size:1rem;font-weight:600;color:#1c2a32;margin-bottom:.5rem'>"
        "📥 导入资料</div>"
    )
    upload_panel()

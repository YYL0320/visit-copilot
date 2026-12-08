"""我的数据（医药代表 / 管理人员）：把自己库里的内容当成一叠文档来读。

为什么不做表格：代表关心的是「我手上有什么资料」，不是行列统计。
所以每一条数据都渲染成一份文档——文件名 + 正文。

页面按「库」分成两块，一眼分得清：
- 普通数据库（SQLite）：客户档案 / 拜访记录 / 拜访简报 / 问答记录，逐条存储（原件）；
- 向量数据库（Chroma）：客户画像 / 拜访纪要 / 拜访简报 / 公共资料，切块转向量（检索副本）。

两块的关系是本页的重点：普通库里的记录**不会自动进向量库**——
客户画像随档案自动维护，拜访纪要与拜访简报要在这里手动点「加入」，
所以每行都标了「已入库 / 未入库」，并支持单条或整类加入。
页面底部还能上传资料、重建全部索引（原「知识库」页的能力）。

边界：
- 数据范围只走 `session.scope_ids()`：代表=本人，管理人员=全公司；管理人员还可
  下拉选择某位代表。管理人员视图始终只列数据清单（文件名与类型），不展示正文。
- 向量库只列文件名与入库状态，不展示分块（分块是 AI 的内部索引，人不需要读）。
- 正文只读；要改内容去对应页面。
"""
from __future__ import annotations

import json
from datetime import datetime
from functools import partial

import streamlit as st

from src import db, ingest, service, todos
from src.ui import session
from src.ui.blocks.import_docs import rebuild_panel, upload_panel
from src.ui.blocks.stats import esc, page_header, today_str
from src.ui.core import _flash, _html, _show_flash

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

# 取多少份进内存（导出文件用全量；页面上每类收在一个折叠块里，展开才铺）
_MAX_VISITS = 200
_MAX_BRIEFS = 100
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
        f"拜访 {c.get('visit_count', 0)} 次　简报 {c.get('brief_count', 0)} 份　"
        f"未完成待办 {c.get('pending_todos', 0)} 项　最近拜访 {c.get('last_visit') or '—'}"
    )
    body += "\n\n【概况】\n" + stat
    return {
        "name": _fname(c.get("name"), c.get("hospital")) + ".md",
        "tag": "客户档案",
        "meta": f"更新于 {str(c.get('updated_at') or '')[:10] or '—'}",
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
        "body": body,
    }


def _brief_text(content) -> str:
    """简报正文是 JSON：字段名当小标题，一条一条摊开。"""
    raw = _s(content)
    if not raw:
        return "（空简报）"
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return _fit(raw, 1600)

    if isinstance(data, list):
        return "\n".join(f"· {_s(x)}" for x in data if _s(x))
    if not isinstance(data, dict):
        return _fit(raw, 1600)

    blocks = []
    for key, value in data.items():
        if str(key).startswith("_"):
            continue
        if isinstance(value, list):
            text = "\n".join(f"· {_s(x)}" for x in value if _s(x))
        elif isinstance(value, dict):
            text = "\n".join(f"· {_s(k)}：{_s(v)}" for k, v in value.items() if _s(v))
        else:
            text = _s(value)
        if text:
            blocks.append(f"【{_s(key)}】\n{text}")
    return "\n\n".join(blocks) or _fit(raw, 1600)


def _brief_doc(b: dict) -> dict:
    return {
        "name": _fname(str(b.get("created_at") or "")[:10], b.get("customer_name"), "简报") + ".md",
        "tag": "拜访简报",
        "meta": _s(str(b.get("created_at") or "")[:16].replace("T", " ")),
        "body": f"客户：{_s(b.get('customer_name')) or '—'}\n\n" + _brief_text(b.get("content")),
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


def _cat(title: str, badge: str, sub: str, right: str, vec: bool = False) -> None:
    """数据库分组头：类型 + 引擎徽标 + 一句说明 + 右侧统计。"""
    _html(
        f"""
        <div class="vc-cat {'vec' if vec else ''}">
          <span class="t">{esc(title)}</span>
          <span class="vc-badge {'vec' if vec else ''}">{esc(badge)}</span>
          <span class="s">{esc(sub)}</span>
          <span class="r">{esc(right)}</span>
        </div>
        """
    )


def _group(
    docs: list[dict],
    title: str,
    empty_text: str,
    compact: bool = False,
    unit: str = "份",
) -> None:
    """一类内容 = 一个折叠块：收起时只看目录，展开才铺内容。"""
    label = f"{title} · {len(docs)} {unit}"
    with st.expander(label, expanded=False):
        if not docs:
            _empty(empty_text)
        elif compact:
            _rows(docs)
        else:
            for doc in docs:
                _doc_block(doc)


def _public_files() -> list[dict]:
    """公共资料清单：按文件名归并，只留名字和类型，不给分块。"""
    groups: dict[str, str] = {}
    for chunk in db.all_chunks():
        if chunk.get("doc_type") not in _PUBLIC_TYPES:
            continue
        name = _s(chunk.get("doc_name")) or "未命名资料"
        groups.setdefault(name, _DOC_TYPE.get(chunk.get("doc_type"), "其他"))
    return [
        {"name": name, "tag": kind, "meta": "已入库"}
        for name, kind in sorted(groups.items())
    ]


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


def _state_rows(
    docs: list[dict],
    indexed: set[int],
    key_prefix: str,
    empty_text: str,
) -> None:
    """带入库状态的行：文件名 + 备注 + 已入库/未入库 + 一个开关按钮。

    docs 里每项由页面注入 id / add / remove（callable），拜访纪要与拜访简报
    共用这一套渲染，省得写两遍还容易写得不一样。
    """
    if not docs:
        _empty(empty_text)
        return
    for doc in docs:
        did = int(doc["id"])
        on = did in indexed
        c1, c2 = st.columns([5.4, 1.0], vertical_alignment="center")
        with c1:
            mark = (
                "<b style='color:#2f7d6d'>已入库</b>"
                if on
                else "<b style='color:#c07a2d'>未入库</b>"
            )
            _html(
                "<div class='vc-docrow' style='padding:.3rem .2rem'>"
                f"<span class='fn'>▤ {esc(doc['name'])}</span>"
                f"<span class='meta'>{esc(doc.get('raw_meta') or doc['meta'])} · {mark}</span></div>",
                c1,
            )
        with c2:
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


def _bundle(groups: list[dict]) -> str:
    """把页面上的文档拼成一个 Markdown 文件，供下载备份。

    groups 形如 [{"title": "普通数据库（SQLite）", "sections": [("客户档案", docs), ...]}]，
    导出文件里也保留「普通库 / 向量库」的分组，和页面看到的一致。
    """
    out = ["# 我的数据", "", f"导出时间：{datetime.now():%Y-%m-%d %H:%M}", ""]
    for group in groups:
        out.append(f"# {group['title']}")
        out.append("")
        for title, docs in group["sections"]:
            out.append(f"## {title}")
            out.append("")
            for doc in docs:
                out.append(f"### {doc['name']}")
                out.append(f"*{doc['tag']} · {doc['meta']}*")
                out.append("")
                body = doc.get("body") or "（这份资料只记录文件名，分块内容不导出）"
                out.append("```")
                out.append(body)
                out.append("```")
                out.append("")
    return "\n".join(out)


def page_my_data() -> None:
    """「我的数据」：只读文档视图。代表=本人；管理人员=全公司，也可按代表看清单。"""
    if not session.is_logged_in():
        st.error("请先登录。")
        return

    user = session.current_user() or {}
    owner_ids = session.scope_ids()
    uid = user.get("id")

    page_header(
        "我的数据",
        "普通库存原件，向量库存检索副本；拜访纪要与简报要手动入库",
        right=today_str(),
    )
    _show_flash()

    # 管理人员可按代表查看：选具体代表只看该代表的数据；管理人员视图始终只列清单
    selected_rep_id = None
    selected_rep_name = ""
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
                selected_rep_name = picked["display_name"]
    if selected_rep_id is not None:
        owner_ids = [selected_rep_id]
        uid = selected_rep_id
    # 管理人员只看清单：选不选代表都不铺正文，避免在「我的数据」里读到代表原文
    list_only = session.role() == "admin"

    customers = db.list_customers_with_stats(owner_ids)
    visits = db.list_all_visits(limit=_MAX_VISITS, owner_ids=owner_ids)
    briefs = db.list_all_briefs(limit=_MAX_BRIEFS, owner_ids=owner_ids)
    chat_rows = db.list_chat_sessions(limit=_MAX_CHATS, user_id=uid)
    files = _public_files()

    # 入库状态以 chunk 表为准（一次查询拿到全部，不逐条查）
    indexed_v = db.indexed_visit_ids()
    indexed_b = db.indexed_brief_ids()
    indexed_p = _profile_ids()

    customer_docs = [_customer_doc(c) for c in customers]
    visit_docs = _dedupe([_visit_doc(v) for v in visits])
    brief_docs = _dedupe([_brief_doc(b) for b in briefs])
    chat_docs = _dedupe(
        [_chat_doc(row, db.list_chat_messages(row["id"])) for row in chat_rows]
    )

    # 普通库里也标一句入库状态，避免「看得到记录、搜不到内容」的困惑
    for doc, v in zip(visit_docs, visits):
        doc["raw_meta"] = doc["meta"]
        doc["meta"] += " · " + ("已入向量库" if v["id"] in indexed_v else "未入向量库")
    for doc, b in zip(brief_docs, briefs):
        doc["raw_meta"] = doc["meta"]
        doc["meta"] += " · " + ("已入向量库" if b["id"] in indexed_b else "未入向量库")

    # 向量库里的行：带上「加入 / 移出」动作，和普通库共用同一份数据
    visit_rows = []
    for doc, v in zip(visit_docs, visits):
        doc["id"] = v["id"]
        doc["add"] = partial(service.index_visit, v["id"])
        doc["remove"] = partial(service.unindex_visit, v["id"])
        visit_rows.append(doc)

    brief_rows = []
    for doc, b in zip(brief_docs, briefs):
        doc["id"] = b["id"]
        doc["add"] = partial(service.index_brief, b["id"])
        doc["remove"] = partial(service.unindex_brief, b["id"])
        brief_rows.append(doc)

    profile_rows = [
        {
            "name": _fname("画像", c.get("name")) + ".md",
            "tag": "客户画像",
            "meta": "随档案自动入库" if c["id"] in indexed_p else "未入库",
        }
        for c in customers
    ]

    total_sql = (
        len(customer_docs) + len(visit_docs) + len(brief_docs) + len(chat_docs)
    )
    vec_visits = len([v for v in visits if v["id"] in indexed_v])
    vec_briefs = len([b for b in briefs if b["id"] in indexed_b])
    vec_total = len([c for c in customers if c["id"] in indexed_p]) + vec_visits + vec_briefs + len(files)
    scope_label = (
        selected_rep_name
        or {"admin": "全公司", "manager": "本团队"}.get(session.role(), "本人")
    )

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
              客户 {len(customer_docs)} · 拜访 {len(visit_docs)} · 简报 {len(brief_docs)} · 问答 {len(chat_docs)}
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
              客户画像 {len([c for c in customers if c['id'] in indexed_p])} · 纪要 {vec_visits} · 简报 {vec_briefs} · 资料 {len(files)}
            </div>
          </div>
        </div>
        <div style="font-size:.72rem;color:#8a98a0;margin-bottom:.2rem">
          数据范围：{scope_label} · 普通库是原件，向量库是检索副本
        </div>
        """
    )
    st.caption(
        "普通库存原件，向量库存检索用的副本：问答只会召回**已入库**的内容。"
        "拜访纪要与拜访简报要手动加入向量库（在下面「向量数据库」里点「加入」），"
        "客户画像随档案自动维护。"
    )
    if list_only:
        compact = True
        st.caption("管理人员视图：只列文件名与类型，不展示正文。")
    else:
        compact = st.toggle(
            "展开后只列文件名（收起正文，快速浏览全部条目）",
            value=False,
            key="mydata_compact",
            help="关掉时点开折叠块会铺出每份文件的正文；打开后只显示文件名一行。",
        )

    _cat(
        "普通数据库",
        "SQLite",
        "业务记录逐条存储，改一条只影响这一条",
        f"{total_sql} 条记录",
    )
    _group(
        customer_docs,
        "客户档案",
        "还没有客户档案。去「我的客户」新建一位。",
        compact=compact,
    )
    _group(
        visit_docs,
        "拜访记录",
        "还没有拜访记录。去「拜访复盘」记一条。",
        compact=compact,
        unit="条",
    )
    _group(
        brief_docs,
        "拜访简报",
        "还没有简报。在「我的客户 → 拜访简报」里生成一份。",
        compact=compact,
    )
    _group(
        chat_docs,
        "问答记录",
        "还没有对话。去「智能问答」问一句。",
        compact=compact,
        unit="段",
    )

    _cat(
        "向量数据库",
        "Chroma",
        "记录切块后转成向量，问答按语义召回",
        f"{vec_total} 条已入库",
        vec=True,
    )

    with st.expander(f"客户画像 · {len(profile_rows)} 份（随档案自动入库）", expanded=False):
        if profile_rows:
            _rows(profile_rows)
        else:
            _empty("还没有客户，自然也没有画像。去「我的客户」新建一位。")

    with st.expander(
        f"拜访纪要 · {len(visit_rows)} 条（已入库 {vec_visits} 条）", expanded=False
    ):
        if visit_rows:
            _index_all(visit_rows, indexed_v, "vecv", unit="条")
            _state_rows(
                visit_rows,
                indexed_v,
                "vecv",
                "还没有拜访记录，先把拜访内容整理成纪要。",
            )
        else:
            _empty("还没有拜访记录。去「拜访复盘」记一条，生成纪要后可加入向量库。")

    with st.expander(
        f"拜访简报 · {len(brief_rows)} 份（已入库 {vec_briefs} 份）", expanded=False
    ):
        if brief_rows:
            _index_all(brief_rows, indexed_b, "vecb", unit="份")
            _state_rows(
                brief_rows,
                indexed_b,
                "vecb",
                "还没有简报。在「我的客户 → 拜访简报」里生成一份。",
            )
        else:
            _empty("还没有简报。生成后可在这里加入向量库，问答就能按客户召回。")

    with st.expander(f"公共资料 · {len(files)} 份（只列文件名）", expanded=False):
        if files:
            _rows(files)
            _retag_panel(files)
        else:
            _empty("还没有公共资料。展开下面「导入资料」上传一份。")

    with st.expander("导入资料到向量库 · 上传文件 / 重建索引", expanded=False):
        upload_panel()
        st.divider()
        rebuild_panel()

    st.divider()
    if list_only:
        st.caption("管理人员视图只列数据清单，不导出正文。")
        return
    st.download_button(
        "⤓  导出我的数据（Markdown）",
        data=_bundle(
            [
                {
                    "title": "普通数据库（SQLite）",
                    "sections": [
                        ("客户档案", customer_docs),
                        ("拜访记录", visit_docs),
                        ("拜访简报", brief_docs),
                        ("问答记录", chat_docs),
                    ],
                },
                {
                    "title": "向量数据库（Chroma）",
                    "sections": [("公共资料", files)],
                },
            ]
        ),
        file_name=f"我的数据-{datetime.now():%Y%m%d}.md",
        mime="text/markdown",
        key="mydata_export",
    )
    st.caption(
        "导出的是一个 .md 文件，分组与页面一致；向量库部分只列文件名，不含分块。"
    )

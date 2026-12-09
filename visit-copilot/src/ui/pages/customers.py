"""客户档案：列表、详情、新增、编辑、批量导入。"""
from __future__ import annotations

import csv
import io

import streamlit as st

from src import db, index_sync, service

from src.ui import session
from src.ui.blocks.brief import _brief_section
from src.ui.blocks.visit import _visit_history
from src.ui.core import _html, _flash, _show_flash
from src.ui.pages.home import page_home

def _rep_options() -> dict[str, int]:
    """在职医药代表：显示名 → 用户 id（用于「归属代表」下拉）。"""
    return {
        u["display_name"]: u["id"]
        for u in db.list_users(role="rep", active_only=True)
    }


def _owner_select(current_owner: int | None = None, key: str = "owner_pick") -> int | None:
    """归属代表选择。代表自己新增时不用选（自动归自己），管理人员要指定。"""
    user = session.current_user() or {}
    if user.get("role") == "rep":
        return user.get("id")
    opts = _rep_options()
    if not opts:
        st.warning("还没有医药代表账号，客户将暂时没有归属。请先到「账号管理」开通。")
        return None
    labels = list(opts.keys())
    idx = 0
    if current_owner:
        for i, (name, uid) in enumerate(opts.items()):
            if uid == current_owner:
                idx = i
                break
    pick = st.selectbox("归属代表", labels, index=idx, key=key)
    return opts[pick]

def _sync_profile(cid: int) -> None:
    """重建该客户的画像分块。失败只提示，不影响档案本身已保存。"""
    try:
        service.sync_customer_profile(cid)
    except Exception as e:
        st.warning(f"客户已保存，但语义索引更新失败（不影响使用）：{e}")


def _form_add_customer():
    if not session.can_edit_business():
        st.info("新增客户由管理人员或医药代表操作，地区经理为只读视角。")
        return

    st.subheader("新增客户")
    with st.form("add_customer", clear_on_submit=True):
        c1, c2 = st.columns(2)
        name = c1.text_input("姓名 *", placeholder="必填")
        hospital = c2.text_input("医院")
        department = c1.text_input("科室")
        title = c2.text_input("职称")
        focus = st.text_input("关注点（逗号分隔）", placeholder="如：安全性,依从性,循证数据")
        notes = st.text_area("备注", height=80)
        owner_id = _owner_select(key="owner_add")
        submitted = st.form_submit_button("保存客户", type="primary")

    if submitted:
        if not name.strip():
            st.error("姓名不能为空")
            return
        cid = db.upsert_customer(
            {
                "name": name.strip(),
                "hospital": hospital.strip(),
                "department": department.strip(),
                "title": title.strip(),
                "focus": focus.strip(),
                "notes": notes.strip(),
                "owner_id": owner_id,
            }
        )
        _sync_profile(cid)
        _flash(f"已保存客户：{name.strip()}")
        st.rerun()


def _form_edit_customer(c: dict):
    """客户详情里的「编辑资料 / 删除客户」区块。"""
    cid = c["id"]

    with st.form(f"edit_customer_{cid}"):
        c1, c2 = st.columns(2)
        name = c1.text_input("姓名 *", value=c.get("name") or "", key=f"en_{cid}")
        hospital = c2.text_input("医院", value=c.get("hospital") or "", key=f"eh_{cid}")
        department = c1.text_input("科室", value=c.get("department") or "", key=f"ed_{cid}")
        title = c2.text_input("职称", value=c.get("title") or "", key=f"et_{cid}")
        focus = st.text_input("关注点（逗号分隔）", value=c.get("focus") or "", key=f"ef_{cid}")
        notes = st.text_area("备注", value=c.get("notes") or "", height=80, key=f"eno_{cid}")
        owner_id = _owner_select(c.get("owner_id"), key=f"owner_edit_{cid}")
        saved = st.form_submit_button("保存修改", type="primary")

    if saved:
        if not name.strip():
            st.error("姓名不能为空")
        else:
            db.update_customer(
                cid,
                name=name.strip(),
                hospital=hospital.strip(),
                department=department.strip(),
                title=title.strip(),
                focus=focus.strip(),
                notes=notes.strip(),
                owner_id=owner_id,
            )
            _sync_profile(cid)
            _flash(f"已更新客户：{name.strip()}")
            st.rerun()

    st.divider()
    visit_count = db.count_visits(cid)
    st.caption(f"该客户已有 {visit_count} 条拜访记录，删除客户会一并删除这些记录。")
    confirm = st.checkbox(f"我确认删除「{c['name']}」及其全部记录", key=f"dc_{cid}")
    if st.button("删除该客户", type="secondary", disabled=not confirm, key=f"db_{cid}"):
        index_sync.delete_customer(cid)
        st.session_state.pop("cust_open", None)
        _flash(f"已删除客户：{c['name']}")
        st.rerun()


_HEADER_MAP = {
    "姓名": "name", "name": "name",
    "医院": "hospital", "hospital": "hospital",
    "科室": "department", "department": "department",
    "职称": "title", "title": "title",
    "关注点": "focus", "focus": "focus",
    "备注": "notes", "notes": "notes",
}

_TEMPLATE_CSV = (
    "姓名,医院,科室,职称,关注点,备注\n"
    "张三,市第一人民医院,心内科,主任医师,\"安全性,依从性\",偏好学术交流\n"
    "李四,市中心医院,呼吸科,副主任医师,\"价格,竞品对比\",对价格敏感\n"
)


def _form_import_customers():
    if not session.can_edit_business():
        st.info("批量导入由管理人员或客户归属代表操作，地区经理为只读视角。")
        return

    st.subheader("批量导入客户")
    st.caption("CSV 格式，首行为表头。支持列名：姓名/医院/科室/职称/关注点/备注（中英文均可）。按姓名去重，重名会更新。")

    st.download_button(
        "下载 CSV 模板",
        data=_TEMPLATE_CSV.encode("utf-8-sig"),
        file_name="客户导入模板.csv",
        mime="text/csv",
    )

    owner_id = _owner_select(key="owner_import")
    uploaded = st.file_uploader("上传 CSV 文件", type=["csv"])
    if not uploaded:
        return

    raw = uploaded.getvalue().decode("utf-8-sig", errors="ignore")
    reader = csv.DictReader(io.StringIO(raw))
    rows: list[dict] = []
    for r in reader:
        item: dict[str, str] = {}
        for k, v in r.items():
            if k and k.strip() in _HEADER_MAP:
                item[_HEADER_MAP[k.strip()]] = (v or "").strip()
        if item.get("name"):
            rows.append(item)

    if not rows:
        st.warning("未解析到有效数据，请检查表头是否包含「姓名」列。")
        return

    st.write(f"解析到 **{len(rows)}** 条客户，预览：")
    st.dataframe(rows, use_container_width=True)

    if st.button("确认导入", type="primary"):
        created, updated = db.import_customers(rows, owner_id=owner_id)
        # 画像分块跟着档案重建（只重建这批客户，不碰库里其他人）
        by_key = {(c["name"], c["owner_id"]): c["id"] for c in db.list_customers()}
        failed = 0
        for r in rows:
            cid = by_key.get(((r.get("name") or "").strip(), owner_id))
            if not cid:
                continue
            try:
                service.sync_customer_profile(cid)
            except Exception:
                failed += 1
        _flash(f"导入完成：新增 {created} 条，更新 {updated} 条")
        if failed:
            st.warning(f"有 {failed} 位客户的语义索引更新失败，稍后可重建索引修复。")
        st.rerun()


def _visit_frequency(customer: dict) -> None:
    """经理可见的拜访信息：只有「哪天、几次、什么方式」，不含任何沟通内容。

    页面只渲染日期/次数/方式三列；待办原文、沟通要点、原始记录、简报概不展示——
    这是「经理看数量不看内容」这条边界在客户档案里的落点。
    """
    visits = db.list_visits(customer["id"], limit=500)
    if not visits:
        st.caption("该客户还没有拜访记录。")
        return

    by_day: dict[str, dict] = {}
    for v in visits:
        d = v.get("visit_date") or "未填日期"
        item = by_day.setdefault(d, {"count": 0, "modes": set()})
        item["count"] += 1
        if v.get("mode"):
            item["modes"].add(v["mode"])

    last = max(by_day) if by_day else "—"
    st.markdown(
        f"共 **{len(visits)}** 次拜访　｜　最近一次 **{last}**　｜　"
        f"有记录天数 **{len(by_day)}** 天"
    )
    st.dataframe(
        [
            {"日期": d, "次数": it["count"], "方式": "、".join(sorted(it["modes"])) or "—"}
            for d, it in sorted(by_day.items(), reverse=True)
        ],
        width="stretch",
        hide_index=True,
    )
    st.caption(
        "经理视图只显示拜访频次。沟通要点、待办原文与原始记录仅归属代表本人可见；"
        "需要了解执行情况，请在「团队看板」查看统计与成员进展。"
    )


def _customer_detail(customer: dict):
    if st.button("← 返回客户列表", key="cust_back"):
        st.session_state.pop("cust_open", None)
        st.rerun()

    editable = session.can_edit_business()
    can_read = session.can_read_visit_content()
    owner = db.get_user(customer["owner_id"]) if customer.get("owner_id") else None
    owner_text = (owner or {}).get("display_name") or "未分配"

    focus = (customer.get("focus") or "").strip()
    focus_tags = "".join(
        f'<span style="display:inline-block;padding:2px 8px;border-radius:5px;'
        f'background:#e4f0ee;color:#1f6e63;font-size:11px;font-weight:500;margin-right:6px">{t.strip()}</span>'
        for t in focus.split(",") if t.strip()
    )

    _html(f"""
        <div style="background:#fff;border:1px solid #e2e7ea;border-radius:10px;
                    padding:1.2rem 1.4rem;margin-bottom:1rem;
                    box-shadow:0 1px 2px rgba(28,42,50,.04),0 4px 16px rgba(28,42,50,.06)">
          <div style="font-size:1.2rem;font-weight:700;color:#1c2a32;display:flex;align-items:center;gap:10px">
            {customer['name']}
            <span style="display:inline-block;padding:2px 8px;border-radius:5px;
                         background:#e4f0ee;color:#1f6e63;font-size:11px;font-weight:500">
              {customer.get('department') or '未填科室'}
            </span>
          </div>
          <div style="display:flex;gap:18px;margin-top:.5rem;color:#4a5a63;font-size:.85rem;flex-wrap:wrap">
            <span>医院：<b style="color:#1c2a32;font-weight:600">{customer.get('hospital') or '—'}</b></span>
            <span>职称：<b style="color:#1c2a32;font-weight:600">{customer.get('title') or '—'}</b></span>
            <span>拜访记录：<b style="color:#1c2a32;font-weight:600">{db.count_visits(customer['id'])} 次</b></span>
            <span>归属代表：<b style="color:#1c2a32;font-weight:600">{owner_text}</b></span>
          </div>
          {f'<div style="margin-top:.6rem">{focus_tags}</div>' if focus_tags else ''}
          <div style="margin-top:.6rem;color:#8a98a0;font-size:.8rem">备注：{customer.get('notes') or '—'}</div>
        </div>
        """)

    if editable:
        with st.expander("✏️ 编辑客户资料 / 删除客户"):
            _form_edit_customer(customer)
    else:
        st.caption("地区经理视角为只读：可查看客户档案与拜访频次，修改和删除由归属代表操作。")

    st.divider()
    if not can_read:
        _visit_frequency(customer)
        return

    view = st.pills(
        "查看",
        ["拜访简报", "拜访历史"],
        default="拜访简报",
        key="view_mode",
    )
    st.divider()

    if view == "拜访简报":
        _brief_section(customer, readonly=not editable)
    else:
        _visit_history(customer, "cust", readonly=not editable)


def _customer_list(customers: list[dict], show_owner: bool = False):
    """客户列表：一行一个客户，点「打开」进入该客户的档案。"""
    if not customers:
        if session.can_edit_business():
            st.warning("还没有客户。到「新增客户」或「批量导入」添加第一个。")
        else:
            st.warning("团队还没有客户档案。新增与导入由管理人员或归属代表操作。")
        return

    total_pending = sum(c.get("pending_todos", 0) for c in customers)
    summary = f"共 **{len(customers)}** 位客户"
    if total_pending:
        summary += f"　｜　待办未完成 **{total_pending}** 项"
    st.markdown(summary + "　｜　点右侧「打开 →」进入客户档案")

    if show_owner:
        ratios = [1.6, 1.9, 1.2, 1.2, 1.3, 1.5, 0.8, 1.0]
        heads = ["姓名", "医院", "科室", "代表", "最近拜访", "待办", "记录", ""]
        list_key = "cust_list_owner"
    else:
        ratios = [2, 2.2, 1.4, 1.5, 1.7, 0.9, 1.2]
        heads = ["姓名", "医院", "科室", "最近拜访", "待办", "记录", ""]
        list_key = "cust_list_mine"

    # 表头与行各放进一个带 key 的容器：手机端由主题 CSS 隐藏表头、
    # 把每行重排成一张卡片，这里只输出同一套结构，桌面端不受影响。
    with st.container(key="cust_head"):
        head = st.columns(ratios)
        for col, text in zip(head, heads):
            _html(f"<span style='color:rgba(128,128,128,.95);font-size:.82rem'>{text}</span>", col)
        _html("<hr style='margin:2px 0 10px 0;border:none;border-top:1px solid rgba(128,128,128,.25)'>")

    with st.container(key=list_key):
        for c in customers:
            cols = st.columns(ratios)
            cols[0].markdown(f"**{c['name']}**")
            cols[1].write(c.get("hospital") or "—")
            cols[2].write(c.get("department") or "—")
            i = 3
            if show_owner:
                cols[i].write(c.get("owner_name") or "未分配")
                i += 1

            cols[i].write(c.get("last_visit") or "—")
            pending = c.get("pending_todos", 0)
            if pending:
                cols[i + 1].markdown(f"**{pending}** 项未完成")
            elif c.get("visit_count", 0):
                _html(
                    "<span style='color:rgba(128,128,128,.9);font-size:.9rem'>全部完成</span>",
                    cols[i + 1],
                )
            else:
                cols[i + 1].write("—")

            cols[i + 2].write(f"{c.get('visit_count', 0)}")
            if cols[i + 3].button("打开 →", key=f"open_{c['id']}"):
                st.session_state["cust_open"] = c["id"]
                st.session_state.pop("view_mode", None)
                st.rerun()
            _html("<hr style='margin:6px 0;border:none;border-top:1px solid rgba(128,128,128,.15)'>")


def page_customers():
    scope = session.scope_ids()
    editable = session.can_edit_business()
    st.header("我的客户" if session.role() == "rep" else "客户档案")
    if not session.can_edit_business():
        st.caption("团队客户档案（只读）：可查看客户资料与拜访频次，沟通内容不对经理账号展示。")
    _show_flash()

    # 先进列表，选中客户后再进入该客户的档案
    cid = st.session_state.get("cust_open")
    if cid:
        customer = db.get_customer(cid)
        # 越权保护：直接改 session 里的 id 也不能打开别人的客户
        allowed = (
            customer
            and (scope is None or customer.get("owner_id") in scope)
        )
        if allowed:
            _customer_detail(customer)
            return
        st.session_state.pop("cust_open", None)

    customers = db.list_customers_with_stats(scope)

    # 只读角色（地区经理）没有新增与导入，直接给列表：连页签都不出现，
    # 也就不存在「页签状态残留把只读账号带进导入表单」这条路。
    if not editable:
        _customer_list(customers, show_owner=True)
        return

    # 首页快捷入口「＋ 新增客户」可跳转到对应页签
    _tab_key = "cust_active_tab"
    if st.session_state.pop("cust_add_tab", None) == "新增客户":
        st.session_state[_tab_key] = 1

    _tab_names = ["客户列表", "新增客户", "批量导入"]

    # 页签值来自会话状态，可能是上一版界面留下的旧文案：不在当前选项里就先清掉，
    # 否则 pills 会保留旧值而界面上没有对应选项，分支会落到意料之外的页签。
    if st.session_state.get("cust_tab_switch") not in _tab_names:
        st.session_state.pop("cust_tab_switch", None)

    _tab_idx = st.session_state.get(_tab_key, 0)
    _tab_idx = _tab_idx if 0 <= _tab_idx < len(_tab_names) else 0
    sel_tab = st.pills(
        "视图",
        _tab_names,
        default=_tab_names[_tab_idx],
        key="cust_tab_switch",
        label_visibility="collapsed",
    )
    if sel_tab not in _tab_names:
        sel_tab = _tab_names[0]

    if sel_tab == "新增客户":
        _form_add_customer()
    elif sel_tab == "批量导入":
        _form_import_customers()
    else:
        # 工作台内容并入客户列表页顶部：先看整体情况和待办，再往下进客户档案
        page_home()
        st.divider()
        _customer_list(customers, show_owner=session.role() != "rep")

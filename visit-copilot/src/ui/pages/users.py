"""账号管理（管理人员）：开通账号、调整归属、重置密码、启停。

三条硬规则：
- 不能停用自己，也不能把自己降级（否则会把自己锁在门外）；
- 账号名不可改（是登录凭据），其余资料都能改；
- 改角色 / 归属后立刻失效范围缓存，下一次取数据就按新范围。
"""
from __future__ import annotations

import streamlit as st

from src import auth, db

from src.ui import session
from src.ui.blocks.stats import chip, esc, kpi_cards, page_header, section
from src.ui.core import _html, _flash, _show_flash


def _manager_options() -> dict[str, int]:
    """「未指定」+ 在职地区经理。"""
    opts = {"未指定": 0}
    for u in db.list_users(role="manager", active_only=True):
        opts[u["display_name"]] = u["id"]
    return opts


def _form_new_user() -> None:
    managers = _manager_options()
    with st.form("new_user", clear_on_submit=True):
        c1, c2 = st.columns(2)
        username = c1.text_input("登录账号 *", placeholder="英文或拼音，如 wangfang")
        display_name = c2.text_input("姓名 *", placeholder="真实姓名")
        role = c1.selectbox(
            "角色", list(auth.ROLE_ORDER), format_func=auth.role_label, index=2
        )
        team = c2.text_input("团队 / 地区", placeholder="如 华东一区")
        manager = c1.selectbox("直属经理", list(managers.keys()))
        password = c2.text_input("初始密码", value=auth.DEFAULT_PASSWORD, type="password")
        st.caption("代表必须指定直属经理，地区经理看团队时才看得到他的客户。")
        submitted = st.form_submit_button("开通账号", type="primary")

    if not submitted:
        return

    username = (username or "").strip()
    display_name = (display_name or "").strip()
    if not username or not display_name:
        st.error("账号和姓名不能为空")
        return
    if db.get_user_by_username(username):
        st.error(f"账号「{username}」已存在")
        return
    if len((password or "").strip()) < 6:
        st.error("密码至少 6 位")
        return
    if role == "rep" and not managers.get(manager):
        st.error("医药代表必须指定直属经理，否则地区经理的团队看板里看不到他")
        return

    db.create_user(
        username=username,
        password_hash=auth.hash_password(password.strip()),
        role=role,
        display_name=display_name,
        team=(team or "").strip() or None,
        manager_id=managers.get(manager) or None,
    )
    session.invalidate_scope()
    _flash(f"已开通「{display_name}」的账号（{auth.role_label(role)}）")
    st.rerun()


def _user_editor(u: dict, managers: dict[str, int], is_self: bool) -> None:
    """单个账号的编辑区：资料、密码、启停。"""
    uid = u["id"]
    label = f"{u['display_name']} · {auth.role_label(u['role'])}"
    if not u["active"]:
        label += "（已停用）"

    with st.expander(label, key=f"user_exp_{uid}"):
        _html(f"<div class='vc-muted'>账号 <b>{esc(u['username'])}</b> ｜ 团队 "
            f"{esc(u.get('team') or '—')} ｜ 最近登录 "
            f"{esc((u.get('last_login_at') or '—')[:16])}</div>")

        with st.form(f"user_profile_{uid}"):
            c1, c2 = st.columns(2)
            name = c1.text_input("姓名", value=u["display_name"], key=f"un_{uid}")
            team = c2.text_input("团队 / 地区", value=u.get("team") or "", key=f"ut_{uid}")
            role = c1.selectbox(
                "角色",
                list(auth.ROLE_ORDER),
                index=list(auth.ROLE_ORDER).index(u["role"])
                if u["role"] in auth.ROLE_ORDER
                else 2,
                format_func=auth.role_label,
                key=f"ur_{uid}",
                disabled=is_self,  # 改自己的角色容易把自己锁出去
            )
            manager_names = list(managers.keys())
            cur_manager = next(
                (n for n, mid in managers.items() if mid == (u.get("manager_id") or 0)),
                manager_names[0],
            )
            manager = c2.selectbox(
                "直属经理",
                manager_names,
                index=manager_names.index(cur_manager) if cur_manager in manager_names else 0,
                key=f"um_{uid}",
            )
            active = st.checkbox(
                "账号启用", value=bool(u["active"]), key=f"ua_{uid}", disabled=is_self
            )
            saved = st.form_submit_button("保存资料", type="primary")

        if saved:
            if role == "rep" and not managers.get(manager):
                st.error("医药代表必须指定直属经理，否则团队看板里看不到他")
                return
            db.update_user(
                uid,
                display_name=(name or "").strip() or u["display_name"],
                team=(team or "").strip() or None,
                role=u["role"] if is_self else role,
                manager_id=managers.get(manager) or None,
                active=1 if (is_self or active) else 0,
            )
            session.invalidate_scope()
            _flash(f"已更新「{name}」的账号资料")
            st.rerun()

        with st.form(f"user_pwd_{uid}"):
            p1, p2 = st.columns(2)
            new_pwd = p1.text_input("新密码", type="password", key=f"up1_{uid}")
            new_pwd2 = p2.text_input("确认新密码", type="password", key=f"up2_{uid}")
            reset = st.form_submit_button("重置密码")
        if reset:
            if not new_pwd or new_pwd != new_pwd2:
                st.error("两次输入的密码不一致，或密码为空")
            elif len(new_pwd.strip()) < 6:
                st.error("密码至少 6 位")
            else:
                auth.set_password(uid, new_pwd.strip())
                _flash(f"已重置「{u['display_name']}」的密码")
                st.rerun()

        if u["role"] == "rep":
            customers = db.list_customers(owner_ids=[uid])
            st.caption(
                f"名下客户 {len(customers)} 位 ｜ 拜访 {db.count_visits(owner_ids=[uid])} 次"
                + ("　（停用后不能再登录，数据保留）" if not u["active"] else "")
            )


def page_users() -> None:
    page_header(
        "账号管理",
        "开通代表与经理账号、调整归属、重置密码",
        right=f"当前登录：{session.display_name()}",
    )

    users = db.list_users()
    reps = [u for u in users if u["role"] == "rep" and u["active"]]
    managers = [u for u in users if u["role"] == "manager" and u["active"]]

    kpi_cards(
        [
            {"label": "账号总数", "value": len(users), "unit": "个"},
            {"label": "在职代表", "value": len(reps), "unit": "人"},
            {"label": "地区经理", "value": len(managers), "unit": "人"},
            {
                "label": "已停用",
                "value": sum(1 for u in users if not u["active"]),
                "unit": "个",
                "hint": "停用后不能登录，历史数据保留",
            },
        ]
    )

    section("现有账号", "点姓名展开修改资料或重置密码")
    _show_flash()
    me = session.current_user() or {}
    opts = _manager_options()
    for u in users:
        _user_editor(u, opts, is_self=u["id"] == me.get("id"))

    section("开通新账号")
    _form_new_user()

    section("角色权限对照")
    rows = []
    for role in auth.ROLE_ORDER:
        meta = auth.ROLES[role]
        accounts = [u["display_name"] for u in users if u["role"] == role]
        rows.append(
            f"""
            <div style="display:grid;grid-template-columns:110px 1fr 1.2fr;gap:12px;
                        padding:.6rem .2rem;border-top:1px solid #eef2f3;align-items:start">
              <div>{chip(meta['label'], 'ok' if role == 'admin' else ('info' if role == 'manager' else 'muted'))}</div>
              <div style="font-size:.84rem;color:#4a5a63;line-height:1.6">
                <b style="color:#1c2a32">{esc(meta['scope'])}</b><br>{esc(meta['desc'])}
              </div>
              <div class="vc-muted">现有人数：{len(accounts)}　{'、'.join(esc(a) for a in accounts) or '—'}</div>
            </div>
            """
        )
    _html("<div style='background:#fff;border:1px solid #e2e7ea;border-radius:10px;"
        "padding:.6rem 1rem .5rem'>" + "".join(rows) + "</div>")

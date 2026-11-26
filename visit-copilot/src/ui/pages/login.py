"""登录页：三个服务对象共用一个入口，按账号角色落到不同工作台。

布局：左侧品牌与角色说明（深青绿），右侧登录卡（白）。
演示账号放在卡片下方，点一下自动填入，省得记账号。
"""
from __future__ import annotations

import streamlit as st

from src import auth, db
from src.ui import session
from src.ui.core import _html, _show_flash

_LOGIN_CSS = """
<style>
/* 登录页是全屏的，不要侧边栏和顶部工具条 */
section[data-testid="stSidebar"],
[data-testid="stSidebarCollapsedControl"] { display: none !important; }
header[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"] { display: none; }
.block-container { max-width: 1040px; padding-top: 7vh; padding-bottom: 2rem; }

/* 登录卡 */
div[data-testid="stForm"] {
  background: #ffffff;
  border: 1px solid #e2e7ea;
  border-radius: 16px;
  padding: 1.5rem 1.5rem 1.2rem;
  box-shadow: 0 1px 2px rgba(28,42,50,.04), 0 18px 40px rgba(28,42,50,.10);
}
div[data-testid="stForm"] label p { font-size: .82rem; color: #4a5a63; }
div[data-testid="stForm"] .stTextInput input { height: 42px; }

/* 演示账号按钮做小一点，别抢登录按钮的注意力 */
div[class*="st-key-demo_"] button {
  background: #f6f8f9;
  border: 1px solid #e2e7ea;
  color: #4a5a63;
  font-size: .8rem;
  padding: .3rem .5rem;
}
div[class*="st-key-demo_"] button:hover {
  border-color: #1f6e63;
  color: #1f6e63;
  background: #eef6f4;
}
</style>
"""


def _brand_panel() -> str:
    """左栏：品牌 + 三个角色各看什么。"""
    cards = []
    for role in auth.ROLE_ORDER:
        meta = auth.ROLES[role]
        cards.append(
            f"""
            <div style="display:flex;gap:12px;align-items:flex-start;
                        padding:.7rem .8rem;border-radius:10px;
                        background:rgba(255,255,255,.05);
                        border:1px solid rgba(255,255,255,.08);margin-bottom:.55rem">
              <div style="width:28px;height:28px;border-radius:7px;flex:0 0 28px;
                          background:rgba(87,199,168,.18);color:#8fe0c8;
                          display:flex;align-items:center;justify-content:center;
                          font-size:13px;margin-top:1px">{meta['icon']}</div>
              <div style="flex:1">
                <div style="display:flex;align-items:center;gap:8px">
                  <span style="font-size:.9rem;font-weight:600;color:#fff">{meta['label']}</span>
                  <span style="font-size:10px;color:#8fe0c8;border:1px solid rgba(87,199,168,.35);
                               border-radius:4px;padding:1px 5px">{meta['scope']}</span>
                </div>
                <div style="font-size:.76rem;color:#9fbdb6;line-height:1.6;margin-top:.15rem">
                  {meta['desc']}
                </div>
              </div>
            </div>
            """
        )

    return f"""
    <div style="background:linear-gradient(158deg,#164d45 0%,#0f3c34 55%,#0a2e28 100%);
                border-radius:16px;padding:2.1rem 1.9rem 1.6rem;min-height:552px;
                display:flex;flex-direction:column;justify-content:space-between;
                box-shadow:0 18px 40px rgba(16,40,36,.22)">
      <div>
        <div style="display:flex;align-items:center;gap:11px">
          <div style="width:40px;height:40px;border-radius:11px;background:#2f7d6d;
                      display:flex;align-items:center;justify-content:center;
                      font-weight:700;font-size:15px;color:#fff">VC</div>
          <div>
            <div style="font-size:15px;font-weight:600;color:#fff;line-height:1.25">VisitCopilot</div>
            <div style="font-size:11px;color:#9fbdb6;letter-spacing:.03em">智能拜访工作台</div>
          </div>
        </div>

        <div style="font-size:1.42rem;font-weight:700;color:#fff;line-height:1.4;
                    margin:2rem 0 .5rem;letter-spacing:-.01em">
          一个工作台<br>三种角色各看各的
        </div>
        <div style="font-size:.82rem;color:#9fbdb6;line-height:1.75;margin-bottom:1.4rem">
          拜访前 5 分钟出简报，拜访后 3 分钟出纪要。<br>
          客户资料按归属隔离，代表只看自己的，经理看团队，管理看全局。
        </div>
        {''.join(cards)}
      </div>
      <div style="font-size:.72rem;color:#7fa69d;display:flex;align-items:center;gap:6px;
                  padding-top:1rem;border-top:1px solid rgba(255,255,255,.09)">
        <span style="width:6px;height:6px;border-radius:50%;background:#57c7a8;display:inline-block"></span>
        本地运行 · 数据默认不出本机
      </div>
    </div>
    """


def _apply_prefill() -> None:
    """把上一次点的演示账号写进输入框。

    必须在输入框实例化之前改 session_state，所以放在页面最开头。
    """
    pre = st.session_state.pop("_login_prefill", None)
    if pre:
        st.session_state["login_username"] = pre.get("username", "")
        st.session_state["login_password"] = pre.get("password", "")


def _demo_buttons() -> None:
    """三个演示账号：点一下填好账号密码，再点登录即可。"""
    _html(
        "<div style='font-size:.75rem;color:#8a98a0;margin:.9rem 0 .4rem'>"
        "演示账号（点一下自动填入，密码 123456）</div>"
    )
    cols = st.columns(3, gap="small")
    existing = {u["username"] for u in db.list_users()}
    # 同一角色有多个账号时取第一个（张伟），不要取到没有客户的空账号
    demo: dict[str, dict] = {}
    for u in auth.default_accounts():
        if u["username"] in existing:
            demo.setdefault(u["role"], u)
    if not demo:
        st.caption("账号库已自定义，请直接输入账号密码。")
        return
    for col, role in zip(cols, auth.ROLE_ORDER):
        item = demo.get(role)
        if not item:
            continue
        meta = auth.ROLES[role]
        if col.button(
            f"{meta['icon']} {meta['label']}",
            key=f"demo_{role}",
            use_container_width=True,
            help=f"账号 {item['username']} · {item['display_name']}（{item['team']}）",
        ):
            st.session_state["_login_prefill"] = {
                "username": item["username"],
                "password": auth.DEFAULT_PASSWORD,
            }
            st.rerun()


def page_login() -> None:
    """渲染登录页；登录成功后设置默认落地页并刷新。"""
    _apply_prefill()
    st.markdown(_LOGIN_CSS, unsafe_allow_html=True)
    _show_flash()

    left, right = st.columns([1.05, 0.95], gap="large")

    with left:
        _html(_brand_panel())

    with right:
        _html(
            """
            <div style="height:26px"></div>
            <div style="font-size:1.28rem;font-weight:700;color:#1c2a32;letter-spacing:-.01em">
              登录工作台
            </div>
            <div style="font-size:.8rem;color:#8a98a0;margin:.25rem 0 1rem">
              用你的工作账号登录，进入后看到的范围由角色决定。
            </div>
            """
        )

        with st.form("login_form"):
            st.text_input("账号", key="login_username", placeholder="例如 rep")
            st.text_input(
                "密码", key="login_password", type="password", placeholder="默认 123456"
            )
            submitted = st.form_submit_button(
                "进入工作台", type="primary", use_container_width=True, key="login_submit"
            )

        if submitted:
            username = (st.session_state.get("login_username") or "").strip()
            password = st.session_state.get("login_password") or ""
            if not username or not password:
                st.error("请填写账号和密码")
            else:
                user, err = auth.authenticate(username, password)
                if err:
                    st.error(err)
                else:
                    session.sign_in(user)
                    st.session_state["_page"] = session.default_page()
                    st.rerun()

        _demo_buttons()

        _html(
            "<div style='font-size:.72rem;color:#a8b4ba;margin-top:1.1rem;line-height:1.7'>"
            "忘记密码：请让管理人员在「账号管理」里重置。<br>"
            "账号由管理人员统一开通，代表与经理不能自行注册。"
            "</div>"
        )

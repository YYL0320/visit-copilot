"""Streamlit 入口：智能拜访工作台。

只做四件事：页面配置、会话初始化、未登录拦截、按角色分发页面。
具体实现拆在 `src/ui/` 下：

- `core.py`        基础设施（会话状态、闪现提示、日期解析、就地编辑 CSS、常量）
- `session.py`     当前账号与数据范围（三角色共用）
- `nav.py`         按角色给菜单、当前账号卡片、状态页脚
- `blocks/`        可复用界面块（待办 / 拜访记录 / 简报）
- `pages/`         页面各一个文件：登录、三套角色首页、业务页

三种服务对象：
- 管理人员 admin    → 经营总览 / 拜访审阅 / 账号管理 / 知识库 / 数据库
- 地区经理 manager  → 团队看板 / 拜访数量 / 客户档案 / 问答
- 医药代表 rep      → 我的工作台 / 问答 / 我的客户 / 拜访复盘 / 知识库

权限边界：经理只看执行数量（每天拜访几次、覆盖哪些客户），
不看代表的沟通内容；这条限制在页面与问答工具两处同时生效。

交互约定：
- 所有可改内容都是「就地编辑」：点「修改」后当前展示区原地变成可改的文字，
  不再另开表单。
- 待办事项每条前面有勾选框，勾上即完成并写回数据库。
- 简报生成后自动入库，可展开修改或删除；生成前可选参考哪几条拜访记录。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st


def _load_secrets_into_env() -> None:
    """把 Streamlit Cloud 的 Secrets 桥接成环境变量（本地无 secrets 时静默跳过）。

    必须在导入 `src.*` 之前执行：`src.config.Settings` 在首次使用时读取环境变量。
    """
    try:
        for key in st.secrets:
            value = st.secrets[key]
            if isinstance(value, (str, int, float, bool)):
                os.environ.setdefault(str(key).upper(), str(value))
    except Exception:  # 没有 secrets.toml 是正常情况
        pass


_load_secrets_into_env()

from src import bootstrap, theme
from src.ui import session
from src.ui.core import _PLAIN_EDIT_CSS, _apply_pending_pops, _init
from src.ui.nav import _sidebar, pages_for
from src.ui.pages.chat import page_chat
from src.ui.pages.customers import page_customers
from src.ui.pages.database import page_database
from src.ui.pages.home import page_home
from src.ui.pages.login import page_login
from src.ui.pages.minutes import page_minutes
from src.ui.pages.my_data import page_my_data
from src.ui.pages.overview import page_overview
from src.ui.pages.team import page_review, page_team, page_visit_counts
from src.ui.pages.users import page_users

st.set_page_config(page_title="VisitCopilot · 智能拜访工作台", page_icon="📋", layout="wide")


def _dispatch(page: str) -> None:
    """页面 key → 渲染函数。key 与 nav.PAGES 一一对应。"""
    renderers = {
        "home": page_home,
        "overview": page_overview,
        "team": page_team,
        "counts": page_visit_counts,
        "review": page_review,
        "users": page_users,
        "chat": page_chat,
        "customers": page_customers,
        "mydata": page_my_data,
        "minutes": page_minutes,
        "db": page_database,
    }
    renderers.get(page, page_home)()


def main():
    _apply_pending_pops()
    _init()
    st.markdown(theme.inject(), unsafe_allow_html=True)
    st.markdown(_PLAIN_EDIT_CSS, unsafe_allow_html=True)

    # 云端演示（无持久化磁盘）：首次请求时补齐演示数据与知识库，幂等
    if bootstrap.enabled():
        try:
            with st.spinner("首次启动：正在准备演示数据与知识库（约需数十秒）…"):
                bootstrap.ensure_demo_data()
        except Exception as exc:  # 引导失败不应让整个应用不可用
            st.warning(f"演示数据初始化失败：{exc}。仍可登录，但数据可能为空。")

    # 未登录：只渲染登录页，任何菜单与数据都不出现
    if not session.is_logged_in():
        page_login()
        return

    # 账号可能在使用期间被停用 / 删除：立刻退回登录页
    if not session.validate_session():
        session.sign_out()
        page_login()
        return

    _sidebar()

    pages = pages_for(session.role())
    valid = {key for key, _ in pages}
    if st.session_state.get("_page") not in valid:
        # 换了账号 / 角色没有这一页：回到该角色的落地页，而不是空白
        landing = session.default_page()
        st.session_state["_page"] = landing if landing in valid else pages[0][0]

    _dispatch(st.session_state["_page"])


if __name__ == "__main__":
    main()

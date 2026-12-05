"""界面层基础设施：会话状态、闪现提示、日期解析、就地编辑 CSS、枚举常量。"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta

import streamlit as st

from src import db

_MODES = ["线下拜访", "电话沟通", "线上会议", "科室会", "其他"]

# 简报的可编辑字段（顺序即界面顺序）
_BRIEF_FIELDS = ["客户关注点", "历史遗留问题", "本次沟通目标", "禁忌提醒", "建议开场"]


def _init():
    """初始化数据库，并在首次运行时写入演示账号。"""
    db.init_db()
    # 延迟导入：auth 依赖 db，放模块顶部会形成循环
    from src import auth

    auth.ensure_default_users()


def _flash(msg: str):
    """跨 rerun 传递一条成功提示。"""
    st.session_state["_flash"] = msg


def _show_flash():
    msg = st.session_state.pop("_flash", None)
    if msg:
        st.success(msg)


def _parse_date(s: str | None) -> date:
    """把 'YYYY-MM-DD' 解析成 date，失败则返回今天。"""
    try:
        return datetime.strptime((s or "").strip(), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return date.today()


def _parse_due(s: str | None) -> date | None:
    """解析待办 due 字段为具体日期，无法识别则返回 None。

    支持：
    - 绝对日期：YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD
    - 相对日期：今天/今晚/明天/后天、N 天后、下周X（一~日）
    无法识别的自由文本（如「待确认」）返回 None。
    """
    t = (s or "").strip()
    if not t:
        return None

    # 1) 绝对日期
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(t, fmt).date()
        except (ValueError, TypeError):
            continue

    # 2) 相对日期
    today = date.today()
    if t in ("今天", "今晚", "今日"):
        return today
    if t in ("明天", "明日", "明晚"):
        return today + timedelta(days=1)
    if t in ("后天", "后日"):
        return today + timedelta(days=2)
    if t in ("昨天", "昨日"):
        return today - timedelta(days=1)

    # 「N 天后」「N天之后」等
    import re as _re
    m = _re.search(r"(\d+)\s*天[后內内]?", t)
    if m:
        return today + timedelta(days=int(m.group(1)))

    # 「下周X」「周X」等
    _weekdays = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
    m = _re.search(r"(?:下周|下礼拜|下周星期|星期)([一二三四五六日天])", t)
    if m:
        target = _weekdays[m.group(1)]
        days_ahead = (target - today.weekday()) % 7
        days_ahead = days_ahead if days_ahead != 0 else 7
        return today + timedelta(days=days_ahead)

    return None


def _pop_keys(prefix: str):
    """立刻清掉某一批 widget 的 session 值（只能在该 widget 尚未实例化时调用）。

    匹配规则：完全等于 prefix，或以 `prefix_` 开头。
    只用 startswith 会让「_ev1」误删「_ev12_xxx」的状态。
    """
    for k in [
        k for k in st.session_state.keys()
        if str(k) == prefix or str(k).startswith(prefix + "_")
    ]:
        st.session_state.pop(k, None)


def _pop_later(prefix: str):
    """延迟到下一次 rerun 开头再清 widget 值。

    保存 / 取消时报错的原因是：这一轮里编辑框已经渲染过了，Streamlit 不允许
    再改它的 session 值；所以登记一下，等下一轮脚本开头（还没有任何 widget）再清。
    """
    st.session_state.setdefault("_pending_pops", []).append(prefix)


def _apply_pending_pops():
    for p in st.session_state.pop("_pending_pops", None) or []:
        _pop_keys(p)


def _grow(text: str, min_h: int = 46, max_h: int = 300) -> int:
    """按内容大致行数给出输入框高度，让它看起来跟原文一样长。"""
    t = text or ""
    chars_per_line = 52
    lines = sum(max(1, math.ceil(len(seg) / chars_per_line)) for seg in t.split("\n"))
    return max(min_h, min(max_h, lines * 24 + 16))


def _html(fragment: str, target=None) -> None:
    """原样渲染一段 HTML（不做 Markdown 解析）。

    不要用 st.markdown(..., unsafe_allow_html=True) 渲染多行 HTML：它会先把
    文本当 Markdown 解析，缩进 4 格以上就成了「缩进代码块」，HTML 里的空行也
    会提前结束 HTML 块，结果页面上打印出 <div style=...> 源码。st.html 完全跳
    过 Markdown，缩进、空行、多行属性都不影响渲染。

    target：想把 HTML 画进某一列时传那一列（`_html(x, col)`），不传就画在
    当前位置。注意不要写成 `col.html()` / `col.markdown()` 之外的形式再依赖
    全局 st，否则内容会跑到主区块、把本该并排的卡片挤成竖排。
    """
    (target or st).html(fragment)


# 就地编辑用：把输入框「外壳」（BaseWeb 的边框/底色）去掉，视觉上就是「直接改原文」
_PLAIN_EDIT_CSS = """
<style>
div[class*="st-key-plainedit-"] [data-baseweb="textarea"],
div[class*="st-key-plainedit-"] [data-baseweb="input"],
div[class*="st-key-plainedit-"] [data-baseweb="select"] > div,
div[class*="st-key-plainedit-"] [data-testid="stTextArea"] > div,
div[class*="st-key-plainedit-"] [data-testid="stDateInput"] > div,
div[class*="st-key-plainedit-"] [data-testid="stSelectbox"] > div {
    border: 0 !important;
    background: transparent !important;
    box-shadow: none !important;
}

div[class*="st-key-plainedit-"] textarea,
div[class*="st-key-plainedit-"] input {
    border: 0 !important;
    background: transparent !important;
    box-shadow: none !important;
    padding: 0 2px !important;
    font-size: 1rem !important;
    line-height: 1.7 !important;
    color: inherit !important;
    resize: none !important;
}

div[class*="st-key-plainedit-"] [data-baseweb="textarea"]:hover,
div[class*="st-key-plainedit-"] [data-baseweb="input"]:hover,
div[class*="st-key-plainedit-"] [data-baseweb="select"] > div:hover {
    background: rgba(128, 128, 128, 0.06) !important;
    border-radius: 6px !important;
}

div[class*="st-key-plainedit-"] [data-baseweb="textarea"]:focus-within,
div[class*="st-key-plainedit-"] [data-baseweb="input"]:focus-within,
div[class*="st-key-plainedit-"] [data-baseweb="select"]:focus-within > div {
    background: rgba(128, 128, 128, 0.09) !important;
    border-radius: 6px !important;
    box-shadow: inset 0 -1px 0 rgba(128, 128, 128, 0.5) !important;
}
</style>
"""

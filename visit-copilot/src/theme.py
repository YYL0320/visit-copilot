"""方向一 · 医疗专业深青 主题（CSS 注入）。

设计语言（与 design-demos/方向一-医疗专业深青.html 保持一致）：
- 品牌主色：深青绿 #1f6e63，深色 #164d45，柔和底 #e4f0ee
- 背景：浅灰 #f3f5f6；卡片表面：白色，描边 #e2e7ea，柔和投影
- 侧边栏：深青绿底 + 浅色文字，按钮式导航
- 强调色：accent #2f7d6d、warn #c07a2d、danger #b5503f
"""
from __future__ import annotations

BRAND = "#1f6e63"
BRAND_DEEP = "#164d45"
BRAND_SOFT = "#e4f0ee"
ACCENT = "#2f7d6d"
INK = "#1c2a32"
INK_2 = "#4a5a63"
INK_3 = "#8a98a0"
LINE = "#e2e7ea"
BG = "#f3f5f6"
WARN = "#c07a2d"
DANGER = "#b5503f"

_CSS = f"""
<style>
/* ============ 全局 ============ */
:root {{
  --brand:{BRAND}; --brand-deep:{BRAND_DEEP}; --brand-soft:{BRAND_SOFT};
  --accent:{ACCENT}; --ink:{INK}; --ink-2:{INK_2}; --ink-3:{INK_3};
  --line:{LINE}; --bg:{BG}; --warn:{WARN}; --danger:{DANGER};
}}
.stApp {{
  background: {BG};
}}
.stApp, .stMarkdown, .stText {{
  color: {INK};
}}
h1, h2, h3, h4, .stMarkdown h1, .stMarkdown h2, .stMarkdown h3 {{
  color: {INK};
}}
a {{ color: {BRAND}; }}

/* 让主区更接近卡片留白 */
.block-container {{
  max-width: 1120px;
  padding-top: 2.2rem;
  padding-bottom: 3rem;
}}

/* ============ 侧边栏 ============ */
section[data-testid="stSidebar"] {{
  background: linear-gradient(180deg, {BRAND_DEEP} 0%, #124038 100%);
}}
section[data-testid="stSidebar"] .stMarkdown,
section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] .stCaption,
section[data-testid="stSidebar"] label,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span {{
  color: #eaf3f1 !important;
}}
section[data-testid="stSidebar"] .stCaption,
section[data-testid="stSidebar"] label p {{
  color: #9fbdb6 !important;
}}

/* 侧边栏导航按钮 */
section[data-testid="stSidebar"] .stButton > button {{
  width: 100%;
  text-align: left;
  justify-content: flex-start;
  background: transparent;
  color: #bcd3cd;
  border: 1px solid transparent;
  border-radius: 8px;
  padding: 0.55rem 0.8rem;
  font-size: 0.92rem;
  transition: background .15s, color .15s;
}}
section[data-testid="stSidebar"] .stButton > button:hover {{
  background: rgba(255,255,255,.08);
  color: #fff;
  border-color: transparent;
}}
section[data-testid="stSidebar"] .stButton > button:focus:not(:active) {{
  box-shadow: none;
}}

/* 页脚小字 */
.side-note {{
  margin-top: 2rem;
  padding-top: 1rem;
  border-top: 1px solid rgba(255,255,255,.1);
  font-size: 0.78rem;
  color: #7fa69d;
  line-height: 1.7;
}}
.side-note .dot {{
  display: inline-block; width: 7px; height: 7px; border-radius: 50%;
  background: #57c7a8; margin-right: 6px;
}}

/* ============ 卡片 / 容器 ============ */
div[data-testid="stExpander"] {{
  background: #ffffff;
  border: 1px solid {LINE};
  border-radius: 10px;
  box-shadow: 0 1px 2px rgba(28,42,50,.04), 0 4px 16px rgba(28,42,50,.06);
}}
div[data-testid="stExpander"] details {{
  border-radius: 10px;
}}
div[data-testid="stExpander"] summary {{
  padding: 0.55rem 1rem;
}}

div[data-testid="stMetric"] {{
  background: #ffffff;
  border: 1px solid {LINE};
  border-radius: 10px;
  padding: 1rem 1.1rem;
  box-shadow: 0 1px 2px rgba(28,42,50,.04), 0 4px 16px rgba(28,42,50,.06);
}}
div[data-testid="stMetric"] label {{
  color: {INK_3};
}}
div[data-testid="stMetricValue"] {{
  color: {INK};
  font-weight: 700;
}}

/* 主按钮 */
.stButton > button[kind="primary"] {{
  background: {BRAND};
  border-color: {BRAND};
  color: #fff;
}}
.stButton > button[kind="primary"]:hover {{
  background: {BRAND_DEEP};
  border-color: {BRAND_DEEP};
  color: #fff;
}}
.stButton > button[kind="primary"]:focus:not(:active) {{
  box-shadow: 0 0 0 0.2rem {BRAND_SOFT};
}}
.stButton > button {{
  border-radius: 8px;
}}

/* 标签页 */
.stTabs [data-baseweb="tab-list"] {{
  gap: 0.25rem;
  border-bottom: 1px solid {LINE};
}}
.stTabs [data-baseweb="tab"] {{
  color: {INK_2};
  padding: 0.55rem 1rem;
}}
.stTabs [aria-selected="true"] {{
  color: {BRAND} !important;
  font-weight: 600;
}}
.stTabs [data-baseweb="tab-highlight"] {{
  background-color: {BRAND};
}}

/* 勾选框聚焦色 */
.stCheckbox input:focus + span {{
  box-shadow: none;
}}

/* 表单边框聚焦 */
.stTextInput input:focus, .stTextArea textarea:focus, .stSelectbox [data-baseweb="select"]:focus-within {{
  border-color: {BRAND} !important;
  box-shadow: 0 0 0 0.15rem {BRAND_SOFT} !important;
}}

/* 信息提示 */
div[data-testid="stAlert"] {{
  border-radius: 8px;
}}

/* ============ 智能问答（对话页） ============ */
/* 左侧会话列表与右侧对话区之间的分隔线 */
.st-key-chat_list {{
  padding-right: 1rem;
  border-right: 1px solid {LINE};
}}
/* 消息气泡统一成卡片：助手消息默认背景透明，在浅灰页面上会糊在一起 */
div[data-testid="stChatMessage"] {{
  background: #ffffff;
  border: 1px solid {LINE};
  border-radius: 10px;
  padding: 0.8rem 1rem;
  margin-bottom: 0.6rem;
  box-shadow: 0 1px 2px rgba(28,42,50,.04);
}}
/* 用户消息用品牌柔和底区分（:has 不匹配时退化为上面统一的卡片，不会更难看） */
div[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {{
  background: {BRAND_SOFT};
  border-color: #d3e5e1;
}}

/* ============ 看板（管理人员 / 地区经理） ============ */
.vc-kpi {{
  background: #fff;
  border: 1px solid {LINE};
  border-radius: 10px;
  padding: 0.95rem 1.1rem;
  height: 100%;
  box-shadow: 0 1px 2px rgba(28,42,50,.04), 0 4px 16px rgba(28,42,50,.06);
}}
.vc-kpi .k {{ font-size: .76rem; color: {INK_3}; }}
.vc-kpi .v {{
  font-size: 1.65rem; font-weight: 700; color: {INK};
  line-height: 1.25; margin-top: .2rem; letter-spacing: -.01em;
}}
.vc-kpi .v small {{ font-size: .78rem; font-weight: 500; color: {INK_3}; margin-left: 3px; }}
.vc-kpi .h {{ font-size: .72rem; color: {INK_3}; margin-top: .3rem; line-height: 1.5; }}
.vc-kpi .track {{
  height: 3px; border-radius: 2px; margin-top: .6rem;
  background: #eef2f3; overflow: hidden;
}}
.vc-kpi .track > i {{ display: block; height: 100%; background: {BRAND}; }}

.vc-chart {{ display: flex; align-items: flex-end; gap: 3px; height: 92px; padding: 4px 2px 0; }}
.vc-chart .col {{ flex: 1; display: flex; flex-direction: column; justify-content: flex-end; height: 100%; }}
.vc-chart .col > i {{ display: block; background: #9fd0c6; border-radius: 2px 2px 0 0; min-height: 2px; }}
.vc-chart .col:hover > i {{ background: {BRAND}; }}
.vc-chart-x {{
  display: flex; justify-content: space-between;
  font-size: .7rem; color: #a8b4ba; margin-top: 5px;
}}

.vc-chip {{
  display: inline-block; padding: 1px 8px; border-radius: 20px;
  font-size: 11px; font-weight: 600; line-height: 1.7;
}}
.vc-sec {{
  font-size: 1rem; font-weight: 600; color: {INK};
  margin: 1.4rem 0 .55rem; display: flex; align-items: baseline; gap: 8px;
}}
.vc-sec span {{ font-size: .75rem; font-weight: 400; color: {INK_3}; }}
.vc-row {{
  display: flex; align-items: center; gap: 10px;
  padding: .6rem .7rem; border-radius: 8px;
}}
.vc-row:hover {{ background: rgba(31,110,99,.04); }}
.vc-muted {{ color: {INK_3}; font-size: .78rem; }}

/* ============ 资料柜（医药代表的「我的数据」） ============ */
.vc-doc {{
  background: #fff;
  border: 1px solid {LINE};
  border-radius: 8px;
  padding: .85rem 1.05rem .8rem;
  margin-bottom: .55rem;
  box-shadow: 0 1px 2px rgba(28,42,50,.03);
}}
.vc-doc-f {{
  display: flex; align-items: baseline; gap: 8px;
  font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
  font-size: .78rem; font-weight: 600; color: {INK};
  padding-bottom: .5rem; border-bottom: 1px dashed {LINE}; margin-bottom: .55rem;
}}
.vc-doc-f em {{
  font-style: normal; font-weight: 400; color: {INK_3};
  font-size: .7rem; margin-left: auto; font-family: inherit;
}}
.vc-doc-b {{
  font-size: .82rem; color: {INK_2}; line-height: 1.9;
  white-space: pre-wrap; word-break: break-word;
}}
.vc-docrow {{
  display: flex; align-items: baseline; gap: 10px;
  padding: .5rem .2rem; border-bottom: 1px solid {LINE};
}}
.vc-docrow:last-child {{ border-bottom: 0; }}
.vc-docrow .fn {{
  font-family: ui-monospace, SFMono-Regular, Consolas, "Liberation Mono", monospace;
  font-size: .78rem; font-weight: 600; color: {INK};
}}
.vc-docrow .meta {{ margin-left: auto; color: {INK_3}; font-size: .72rem; }}

/* 数据库分组头：普通库走主色，向量库走靛蓝，一眼分开 */
.vc-cat {{
  display: flex; align-items: center; gap: 9px; flex-wrap: wrap;
  background: #fff; border: 1px solid {LINE}; border-left: 3px solid {ACCENT};
  border-radius: 8px; padding: .62rem .9rem; margin: 1.5rem 0 .5rem;
  box-shadow: 0 1px 2px rgba(28,42,50,.03);
}}
.vc-cat.vec {{ border-left-color: #5b6ba8; }}
.vc-cat .t {{ font-size: .93rem; font-weight: 700; color: {INK}; }}
.vc-cat .s {{ font-size: .74rem; color: {INK_3}; }}
.vc-cat .r {{ margin-left: auto; font-size: .74rem; color: {INK_2}; }}
.vc-badge {{
  display: inline-block; padding: 1px 9px; border-radius: 20px;
  font-size: 10.5px; font-weight: 700; letter-spacing: .02em;
  background: #e9f2f0; color: {ACCENT};
}}
.vc-badge.vec {{ background: #eceefa; color: #5b6ba8; }}
</style>
"""


def inject():
    """返回主题 CSS，供 app.py 用 st.markdown(..., unsafe_allow_html=True) 注入。"""
    return _CSS

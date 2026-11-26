"""侧边导航：按角色给菜单、显示当前账号、状态页脚。

菜单不写死在 app.py 里：角色 → 页面清单只在这一个地方定义，
页面分发也按这份清单走，新增角色只需要在这里加一组。
"""
from __future__ import annotations

import streamlit as st

from src import asr, db, embedding, index_sync
from src.config import get_settings
from src.ui import session
from src.ui.core import _html

# 三个服务对象各自的菜单（顺序即侧边栏顺序，第一项是登录后的落地页）
PAGES: dict[str, list[tuple[str, str]]] = {
    "rep": [
        ("home", "▦  我的工作台"),
        ("chat", "✦  智能问答"),
        ("customers", "◉  我的客户"),
        ("mydata", "▨  我的数据"),
        ("minutes", "✎  拜访复盘"),
    ],
    "manager": [
        ("team", "◈  团队看板"),
        ("counts", "▦  拜访数量"),
        ("customers", "◉  客户档案"),
        ("chat", "✦  智能问答"),
    ],
    "admin": [
        ("overview", "▣  经营总览"),
        ("review", "✎  拜访审阅"),
        ("users", "◎  账号管理"),
        ("chat", "✦  智能问答"),
        ("mydata", "▨  我的数据"),
        ("db", "▩  数据库"),
    ],
}


def pages_for(role: str) -> list[tuple[str, str]]:
    """某角色的菜单；未知角色退回代表视角，不暴露管理入口。"""
    return PAGES.get(role, PAGES["rep"])


def _model_label() -> str:
    return get_settings().llm_model or "DeepSeek"


def _index_label() -> str:
    """向量栈状态。轻量自检（不加载模型），不一致时打感叹号。"""
    emb = db.get_setting("index_embedding_backend") or "未建索引"
    vec = db.get_setting("index_vector_backend") or ""
    emb_label = {"bge": "BGE 语义", "hash": "哈希"}.get(emb, emb)
    vec_label = {"chroma": "Chroma", "brute": "暴力扫描"}.get(vec, vec)
    label = f"{emb_label} · {vec_label}" if vec_label else emb_label
    try:
        if index_sync.check(light=True)["status"] in ("mismatch", "lag", "unbuilt"):
            label += " ⚠"
    except Exception:
        pass
    return label


def _rank_label() -> str:
    try:
        from src.rerank import rerank_available

        return "RRF + Rerank" if rerank_available() else "RRF"
    except Exception:
        return "RRF"


def _user_card() -> None:
    """当前账号：头像 + 姓名 + 角色/团队。"""
    user = session.current_user() or {}
    name = user.get("display_name") or user.get("username") or ""
    initial = name[:1] or "?"
    team = user.get("team") or ""
    sub = f"{session.role_label()}{' · ' + team if team else ''}"
    _html(f"""
        <div style="display:flex;align-items:center;gap:10px;padding:.6rem .7rem;
                    border-radius:9px;background:rgba(255,255,255,.06);
                    border:1px solid rgba(255,255,255,.08);margin-bottom:1rem">
          <div style="width:30px;height:30px;border-radius:50%;flex:0 0 30px;
                      background:#2f7d6d;color:#fff;font-size:13px;font-weight:600;
                      display:flex;align-items:center;justify-content:center">{initial}</div>
          <div style="min-width:0">
            <div style="font-size:.86rem;font-weight:600;color:#fff;line-height:1.25;
                        white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{name}</div>
            <div style="font-size:11px;color:#9fbdb6;line-height:1.3">{sub}</div>
          </div>
        </div>
        """)


def _sidebar() -> None:
    """深青绿侧边栏：品牌 + 当前账号 + 按钮式导航 + 状态页脚 + 退出。"""
    with st.sidebar:
        _html("""
            <div style="display:flex;align-items:center;gap:10px;padding:0 4px 16px;
                        border-bottom:1px solid rgba(255,255,255,.1);margin-bottom:14px">
              <div style="width:34px;height:34px;border-radius:8px;background:#1f6e63;
                          display:flex;align-items:center;justify-content:center;
                          font-weight:700;font-size:14px;color:#fff">VC</div>
              <div>
                <div style="font-size:15px;font-weight:600;color:#fff;line-height:1.2">VisitCopilot</div>
                <div style="font-size:11px;color:#9fbdb6;letter-spacing:.02em">智能拜访工作台</div>
              </div>
            </div>
            """)

        _user_card()

        for key, label in pages_for(session.role()):
            active = st.session_state.get("_page") == key
            # 高亮项用 primary 按钮（品牌深青），其余用透明按钮
            if st.button(
                label,
                key=f"nav_{key}",
                type="primary" if active else "secondary",
                use_container_width=True,
            ):
                st.session_state["_page"] = key
                st.rerun()

        # 开了云端语音转写就不能再笼统说「数据不出本机」：录音片段会发出去
        _privacy = "本地运行 · 数据默认不出本机"
        try:
            if asr.available()[0]:
                _privacy = "本地运行 · 录音转写走云端（不留存音频）"
        except Exception:
            pass
        _html(f"""
            <div class="side-note">
              <div style="margin-bottom:4px"><span>模型</span>　<span style="color:#eaf3f1">{_model_label()}</span></div>
              <div style="margin-bottom:4px"><span>向量</span>　<span style="color:#eaf3f1">{_index_label()}</span></div>
              <div style="margin-bottom:8px"><span>排序</span>　<span style="color:#eaf3f1">{_rank_label()}</span></div>
              <div><span class="dot"></span>{_privacy}</div>
            </div>
            """)

        # 索引异常就明说，不要让用户以为语义检索还在工作
        try:
            _st = index_sync.check(light=True)
        except Exception:
            _st = {"status": "ok", "message": ""}
        _msgs = []
        if _st["status"] in ("mismatch", "lag", "unbuilt"):
            _msgs.append(_st["message"])
        # 模型加载失败过也要说出来（否则用户以为用的是语义向量）
        _load_err = embedding.bge_error()
        if _load_err:
            _msgs.append(f"语义模型未加载，正在用哈希向量：{_load_err}")
        for _m in _msgs:
            msg = _m.replace("<", "&lt;")
            _html(f"""
                <div style="margin-top:8px;padding:8px 10px;border-radius:7px;
                            background:rgba(255,176,32,.14);border:1px solid rgba(255,176,32,.35);
                            color:#ffd79a;font-size:11px;line-height:1.55">
                  ⚠ {msg}
                </div>
                """)

        _html("<div style='height:.6rem'></div>")
        if st.button("↩  退出登录", key="logout", use_container_width=True):
            session.sign_out()
            st.rerun()

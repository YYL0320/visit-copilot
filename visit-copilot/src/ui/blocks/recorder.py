"""实时录音转写组件：麦克风 → 停顿/最长 8 秒切段 → 云端转写 → 填入原始记录。

只负责界面与音频帧转发，转写与分段逻辑在 `src/asr.py`。
音频帧从 `streamlit-webrtc` 的音频线程推入 `LiveSession`，本组件用
`st.fragment(run_every=1)` 每秒轮询一次文本，做到"边说边出字"。
"""
from __future__ import annotations

import uuid

import streamlit as st

try:  # 云端演示可能不装 streamlit-webrtc（依赖 aiortc，较重）
    from streamlit_webrtc import AudioProcessorBase, WebRtcMode, webrtc_streamer

    _WEBRTC_AVAILABLE = True
except ImportError:  # pragma: no cover - 取决于部署环境
    AudioProcessorBase = object  # type: ignore[assignment,misc]
    WebRtcMode = None  # type: ignore[assignment]
    webrtc_streamer = None  # type: ignore[assignment]
    _WEBRTC_AVAILABLE = False

from src import asr
from src.config import get_settings


class _Feed(AudioProcessorBase):
    """把音频帧转给当前会话；STOP 时把尾巴补切成一段。"""

    def __init__(self, sid: str):
        self._live = asr.get_live(sid)

    def recv(self, frame):
        self._live.feed(frame)
        return frame

    def on_ended(self):
        self._live.flush()


def _session_id() -> str:
    """一个浏览器会话固定一个 id（登出清空 session_state 后自动换新）。"""
    sid = st.session_state.get("_live_asr_sid")
    if not sid:
        sid = uuid.uuid4().hex
        st.session_state["_live_asr_sid"] = sid
    return sid


@st.fragment(run_every=1.0)
def _transcript_panel(sid: str, key_prefix: str) -> None:
    """实时文本 + 采用 / 清空。独立成 fragment，避免每秒整页重跑。"""
    live = asr.get_live(sid)
    text = live.text()
    info = live.stats()

    st.markdown("**实时转写**")
    with st.container(height=170, border=True):
        st.write(text or "开始说话后，这里会每隔几秒出一次文字…")
    st.caption(
        f"已录 {info['audio_seconds']:.0f} 秒 · 完成 {info['segments']} 段"
        + (f" · 处理中 {info['pending']} 段" if info["pending"] else "")
    )
    err = live.error()
    if err:
        st.warning(err)

    c1, c2 = st.columns([2, 1])
    if c1.button(
        "📥 填入原始记录",
        key=f"{key_prefix}_asr_adopt",
        type="primary",
        disabled=not text,
        use_container_width=True,
        help="追加到下方「拜访原始记录」末尾，可继续修改后再生成纪要",
    ):
        raw_key = f"{key_prefix}_raw"
        existing = (st.session_state.get(raw_key) or "").strip()
        st.session_state[f"_asr_prefill_{key_prefix}"] = (
            (existing + "\n" + text).strip() if existing else text
        )
        live.clear()
        st.rerun(scope="app")

    if c2.button("清空转写", key=f"{key_prefix}_asr_clear", use_container_width=True):
        live.clear()
        st.rerun()


def live_recorder(key_prefix: str) -> None:
    """渲染录音面板。key_prefix 与所在的纪要表单一致（如 "rv"）。"""
    if not _WEBRTC_AVAILABLE:
        st.info("当前部署未安装实时录音组件（streamlit-webrtc），请直接粘贴文字。")
        return

    ok, reason = asr.available()
    if not ok:
        st.info(f"实时录音转写不可用：{reason}")
        st.caption("在 `.env` 中配置 ASR_API_KEY 后重启应用即可使用。")
        return

    sid = _session_id()
    st.caption(
        "点下方 START 开始录音（浏览器会请求麦克风权限）。停顿约半秒就会"
        f"切段转写，连续说话最长 {get_settings().asr_segment_seconds:.0f} 秒一段；"
        "**音频不落盘、不进数据库**；确认文字无误后点「填入原始记录」。"
    )
    webrtc_streamer(
        key=f"{key_prefix}_asr_stream",
        mode=WebRtcMode.SENDONLY,
        audio_processor_factory=lambda: _Feed(sid),
        media_stream_constraints={"audio": True, "video": False},
        audio_receiver_size=64,
        async_processing=False,
        media_toggle_controls=False,
    )
    _transcript_panel(sid, key_prefix)

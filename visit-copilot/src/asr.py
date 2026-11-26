"""语音转写（ASR）：云端 OpenAI 兼容接口 + 实时分段会话。

设计要点：
- 音频只在内存里按段切分后直接发给 `/audio/transcriptions`，**不落盘、不入库**；
- 界面层（streamlit-webrtc）把麦克风音频帧推给 `LiveSession`，后台单线程按顺序
  转写，结果累积成文本供页面轮询显示——"边说边出字"但不阻塞音频线程；
- 每段不是固定 4 秒硬切，而是「停顿即切」：连续静音约 0.5 秒就认为一句话
  说完，立即转写；连续说话时最多攒 8 秒再切——避免把词语切成两半；
- 整段静音（RMS 低于阈值）或有声帧占比过低直接丢弃，不为沉默/噪音付调用费。

配置见 `config.Settings` 的 asr_* 字段 / `.env` 的 ASR_* 段。
"""
from __future__ import annotations

import io
import logging
import queue
import threading
import time
import wave

import numpy as np

from .config import get_settings

logger = logging.getLogger(__name__)

# 统一转成 16k 单声道 16bit：语音模型的标准输入，也便于按字节数切段
_TARGET_RATE = 16000
_MIN_SEGMENT_SECONDS = 0.5
# 会话闲置多久后回收（秒）：页面关掉后没人取，线程和缓存不能一直留着
_SESSION_TTL = 2 * 60 * 60


class ASRError(RuntimeError):
    """转写失败，消息已翻译成可读文本。"""


# ---------------- 云端转写 ----------------


def available() -> tuple[bool, str]:
    """当前配置能否转写。返回 (可用, 不可用原因)。"""
    s = get_settings()
    if (s.asr_mode or "off").strip().lower() != "api":
        return False, "语音转写未开启（在 .env 设置 ASR_MODE=api）"
    if not (s.asr_api_key or "").strip():
        return False, "未配置 ASR_API_KEY，无法调用云端转写"
    return True, ""


def _friendly_error(e: Exception) -> str:
    """把接口异常翻译成用户能行动的一句话。"""
    status = getattr(e, "status_code", None)
    name = type(e).__name__
    if status == 401:
        return "转写服务鉴权失败（401），请检查 ASR_API_KEY"
    if status == 429:
        return "转写服务限流（429），请稍后重试"
    if status == 404:
        return "转写接口不存在（404），请检查 ASR_BASE_URL 与 ASR_MODEL"
    if "Timeout" in name:
        return "转写服务响应超时，请检查网络或调大 ASR_TIMEOUT"
    if "Connection" in name:
        return "无法连接转写服务，请检查网络与 ASR_BASE_URL"
    return f"转写失败：{name}: {e}"


def transcribe_bytes(
    data: bytes, filename: str = "segment.wav", mime: str = "audio/wav"
) -> str:
    """把一段音频（默认 16k 单声道 WAV）转写成文字。失败抛 ASRError。"""
    if not data:
        return ""
    ok, reason = available()
    if not ok:
        raise ASRError(reason)

    from openai import OpenAI

    s = get_settings()
    client = OpenAI(
        api_key=s.asr_api_key,
        base_url=s.asr_base_url,
        timeout=s.asr_timeout,
        max_retries=1,
    )
    kwargs: dict = {"model": s.asr_model, "file": (filename, data, mime)}
    language = (s.asr_language or "").strip()
    if language:
        kwargs["language"] = language

    try:
        resp = client.audio.transcriptions.create(**kwargs)
    except Exception as e:
        logger.warning(f"[asr] {type(e).__name__}: {e}")
        raise ASRError(_friendly_error(e)) from e

    text = getattr(resp, "text", None)
    if text is None:
        text = resp if isinstance(resp, str) else str(resp)
    return (text or "").strip()


# ---------------- 音频帧 → WAV ----------------


def _frame_to_pcm(frame) -> tuple[bytes, float]:
    """av.AudioFrame → (16k 单声道 s16 PCM 字节, 该帧 RMS 0~1)。

    关键：aiortc 解码出来的是 **packed s16 stereo**，`to_ndarray()` 形状是
    (1, 样本数×2) 的左右交错数据。直接当单声道用，等于把两个声道压成
    两倍速的噪声，转写会变成日语/韩语等幻觉。这里按 `layout.nb_channels`
    拆交错 / 平均平面，再降采样到 16k。
    """
    arr = frame.to_ndarray()
    channels = int(getattr(frame.layout, "nb_channels", 1) or 1)

    if arr.dtype.kind == "f":
        data = np.clip(arr, -1.0, 1.0) * 32767.0
    elif arr.dtype == np.int32:
        data = arr.astype(np.float32) / 65536.0
    else:
        data = arr.astype(np.float32)

    if arr.ndim == 2 and arr.shape[0] == 1:
        # packed（交错）布局：形状 (1, 样本数 × 声道数)
        flat = data[0]
        if channels > 1 and flat.size % channels == 0:
            flat = flat.reshape(-1, channels).mean(axis=1)
        mono = flat
    elif arr.ndim == 2:
        # planar 布局：形状 (声道数, 样本数)
        mono = data.mean(axis=0)
    else:
        mono = data

    mono = np.clip(np.rint(mono), -32768, 32767).astype(np.int16)

    rate = int(getattr(frame, "sample_rate", 0) or _TARGET_RATE)
    if rate != _TARGET_RATE and len(mono):
        n = max(1, int(round(len(mono) * _TARGET_RATE / rate)))
        mono = np.interp(
            np.linspace(0, len(mono) - 1, n), np.arange(len(mono)), mono
        ).astype(np.int16)

    rms = (
        float(np.sqrt(np.mean(mono.astype(np.float32) ** 2))) / 32768.0
        if len(mono)
        else 0.0
    )
    return mono.tobytes(), rms


def _wav_bytes(pcm: bytes, rate: int = _TARGET_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


# ---------------- 实时会话 ----------------


class LiveSession:
    """一次录音会话：累积音频帧、按段转写、保存文本。

    线程安全：`feed` 由 WebRTC 音频线程调用，`text/stats/clear` 由 Streamlit
    主线程调用，内部统一走一把锁；转写放在独立后台线程，保证音频线程不被网络阻塞。
    """

    def __init__(self, sid: str = ""):
        self.sid = sid
        self._lock = threading.Lock()
        self._queue: queue.Queue[tuple[bytes, int] | None] = queue.Queue()
        self._pcm = bytearray()
        self._seg_max_rms = 0.0
        self._seg_frames = 0
        self._seg_voiced = 0
        self._seg_seconds = 0.0
        self._silence_seconds = 0.0
        self._texts: list[str] = []
        self._error = ""
        self._segments = 0
        self._audio_seconds = 0.0
        self._gen = 0
        self._last_active = time.time()
        self._worker = threading.Thread(
            target=self._run, name=f"asr-{sid or 'default'}", daemon=True
        )
        self._worker.start()

    # -- 音频线程侧 --

    def feed(self, frame) -> None:
        """喂入一帧音频。绝不抛异常（音频线程出错会拖垮整条 WebRTC 轨道）。"""
        try:
            pcm, rms = _frame_to_pcm(frame)
        except Exception as e:
            logger.warning(f"[asr] 音频帧解析失败: {e}")
            return

        s = get_settings()
        max_seconds = max(1.0, float(s.asr_segment_seconds or 8.0))
        min_seconds = max(0.5, float(s.asr_min_segment_seconds or 2.0))
        silence_seconds = max(0.1, float(s.asr_silence_ms or 500) / 1000.0)
        min_rms = float(s.asr_min_rms or 0.0)
        frame_seconds = len(pcm) / (_TARGET_RATE * 2)

        with self._lock:
            self._pcm.extend(pcm)
            self._seg_max_rms = max(self._seg_max_rms, rms)
            self._seg_frames += 1
            self._seg_seconds += frame_seconds
            if rms >= min_rms:
                self._seg_voiced += 1
                self._silence_seconds = 0.0
            else:
                self._silence_seconds += frame_seconds
            self._audio_seconds += frame_seconds
            self._last_active = time.time()

            # 停顿足够长且已积累到最短长度 → 按句子切；否则到硬上限再切
            paused = (
                self._seg_seconds >= min_seconds
                and self._silence_seconds >= silence_seconds
            )
            if paused or self._seg_seconds >= max_seconds:
                self._cut_locked()

    def flush(self) -> None:
        """把不足一段的尾巴也送去转写（停止录音时调用）。"""
        with self._lock:
            self._cut_locked()

    def _cut_locked(self) -> None:
        if not self._pcm:
            return
        s = get_settings()
        pcm = bytes(self._pcm)
        self._pcm.clear()
        min_rms = float(s.asr_min_rms or 0.0)
        loud = self._seg_max_rms >= min_rms
        # 有声音的帧占比太低（咳嗽、键盘、环境噪音）也不发——这种片段最容易
        # 让模型编出「日语/韩语」等与内容无关的文字。
        voiced_ratio = self._seg_voiced / self._seg_frames if self._seg_frames else 0.0
        self._seg_max_rms = 0.0
        self._seg_frames = 0
        self._seg_voiced = 0
        self._seg_seconds = 0.0
        self._silence_seconds = 0.0
        # 太短的碎片（<0.5s）不发请求；整段静音 / 噪声占比过高也不发
        if loud and voiced_ratio >= 0.1 and len(pcm) >= int(_TARGET_RATE * 2 * _MIN_SEGMENT_SECONDS):
            self._queue.put((pcm, self._gen))

    # -- 主线程侧 --

    def text(self) -> str:
        with self._lock:
            parts = list(self._texts)
        sep = " " if (get_settings().asr_language or "").lower().startswith("en") else ""
        return sep.join(parts).strip()

    def error(self) -> str:
        with self._lock:
            return self._error

    def stats(self) -> dict:
        with self._lock:
            return {
                "audio_seconds": self._audio_seconds,
                "segments": self._segments,
                "pending": self._queue.qsize(),
            }

    def clear(self) -> None:
        """清空文本与缓冲区（不动后台线程）。"""
        with self._lock:
            self._gen += 1
            self._pcm.clear()
            self._seg_max_rms = 0.0
            self._seg_frames = 0
            self._seg_voiced = 0
            self._seg_seconds = 0.0
            self._silence_seconds = 0.0
            self._texts.clear()
            self._error = ""
            self._segments = 0
            self._audio_seconds = 0.0
            while True:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    break

    def idle_seconds(self) -> float:
        return time.time() - self._last_active

    # -- 后台线程 --

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            pcm, gen = item
            try:
                text = transcribe_bytes(_wav_bytes(pcm), "visit-segment.wav", "audio/wav")
            except Exception as e:
                with self._lock:
                    if gen == self._gen:
                        self._error = str(e)
                continue
            with self._lock:
                if gen != self._gen:  # 期间用户清空过，丢弃旧结果
                    continue
                self._error = ""
                self._segments += 1
                if text:
                    self._texts.append(text)


# ---------------- 会话注册表（按浏览器会话隔离） ----------------

_REGISTRY: dict[str, LiveSession] = {}
_REGISTRY_LOCK = threading.Lock()


def get_live(sid: str) -> LiveSession:
    """取（或创建）某个浏览器会话的实时转写会话。"""
    now = time.time()
    with _REGISTRY_LOCK:
        # 顺手回收长时间没人用的会话，避免页面关掉后线程一直留着
        stale = [
            k for k, v in _REGISTRY.items()
            if k != sid and now - v.idle_seconds() > _SESSION_TTL
        ]
        for key in stale:
            del _REGISTRY[key]

        sess = _REGISTRY.get(sid)
        if sess is None:
            sess = LiveSession(sid)
            _REGISTRY[sid] = sess
        return sess


def drop_live(sid: str) -> None:
    """显式丢弃一个会话（登出 / 清空时用）。"""
    with _REGISTRY_LOCK:
        _REGISTRY.pop(sid, None)

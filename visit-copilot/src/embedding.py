"""Embedding 模块：文本向量化。

设计原则：接口稳定、实现可替换。
- 默认 `hash_embed`：零依赖、离线可跑的字符/词袋哈希向量（512 维），用于跑通全链路与测试。
- 可选 `bge_embed`：真正的语义向量（BAAI/bge-small-zh-v1.5），首次调用需下载模型，后续会缓存。

后端选择（由配置 `EMBEDDING_BACKEND` 决定）：
- "auto"（默认）：运行时自动探测——已安装 sentence-transformers 且能加载模型则用 bge，否则回退哈希。
- "hash"：强制哈希。
- "bge"：强制 bge（未安装会抛异常，仅调试用）。

离线加载（重要）：
模型 ID 直接交给 SentenceTransformer 会触发 huggingface_hub 在线校验，网络一抖就加载失败，
然后静默回退哈希——向量空间变了却毫无报错。因此这里改为**自己解析本地缓存目录**，
把目录路径传进去，一次网络请求都不发。查找顺序：EMBEDDING_MODEL_PATH → HF 缓存 → 模型 ID（联网）。
加载失败会记在 `bge_error()` 里，不再静默。

三类入口，含义不同：
- embed_document / embed_many：入库、重建索引用（不加前缀）
- embed_query：检索查询用（bge 时加官方检索指令前缀）
- embed：文档侧统一入口，等价 embed_document

替换实现只需改配置，上层 ingest/rag 代码无需变动。
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import threading
import time
from pathlib import Path

# 本机装了 TensorFlow(Keras 3)，transformers 的 TF 集成与其不兼容会直接抛错。
# sentence-transformers 只用 PyTorch，这里关掉 TF/Flax 集成（必须在 import 之前设置）。
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("USE_FLAX", "0")

from .config import get_settings

logger = logging.getLogger(__name__)

DIM = 512  # 哈希向量维度

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-zA-Z0-9]+")

# 探测结果缓存：None=未探测，True=bge 可用，False=回退哈希
_bge_available: bool | None = None
_bge_model = None
# 最近一次加载失败的真实原因（不再静默吞掉，供界面与日志展示）
_bge_error: str | None = None
# 加载失败后的冷却截止时间：到点后允许自动重试，避免一次网络抖动导致进程内永久降级
_BGE_RETRY_SECONDS = 300.0
_bge_retry_at: float = 0.0

# 模型加载锁（关键）：
# transformers 的元设备(meta device)初始化是进程级全局状态，非线程安全。
# Streamlit 每个浏览器会话跑在独立线程里，两个会话同时触发首次加载时，
# concurrent from_pretrained 会互相踩坏，全部抛
#   NotImplementedError: Cannot copy out of meta tensor; no data!
# 实测 4 线程并发加载 0/4 成功。加锁后依次加载：排在后面的线程直接复用已加载的模型。
_bge_lock = threading.Lock()


def _tokenize(text: str) -> list[str]:
    """分词：中文单字 + 英文/数字词。简单够用，不依赖分词库。"""
    return _TOKEN_RE.findall(text.lower())


def _hash_vec(text: str, dim: int = DIM) -> list[float]:
    """词袋哈希向量：对每个 token 做哈希映射到固定维度，归一化。"""
    vec = [0.0] * dim
    tokens = _tokenize(text)
    if not tokens:
        return vec
    for tok in tokens:
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        idx = h % dim
        # 用哈希高位决定符号，降低碰撞后完全抵消的概率
        sign = 1.0 if (h >> 8) & 1 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def hash_embed(text: str) -> list[float]:
    """零依赖哈希 embedding。"""
    return _hash_vec(text)


def _hf_hub_cache() -> Path:
    """HuggingFace hub 缓存目录（尊重 HF_HOME / HF_HUB_CACHE）。"""
    hub = os.environ.get("HF_HUB_CACHE")
    if hub:
        return Path(hub)
    hf_home = os.environ.get("HF_HOME")
    base = Path(hf_home) if hf_home else Path.home() / ".cache" / "huggingface"
    return base / "hub"


def _local_model_dir(model_id: str) -> Path | None:
    """在本地 HF 缓存里找到完整的模型快照目录。

    为什么这么做：只要把 `模型 ID` 传给 SentenceTransformer，它就会走 huggingface_hub
    的在线校验（即使本地有缓存也要 HEAD 请求一次）。代理/网络一抖，加载直接失败，
    然后静默回退哈希。改成直接给本地目录，一条网络请求都不发。
    """
    if not model_id:
        return None
    p = Path(model_id)
    if p.is_dir():  # 用户直接填了本地目录
        return p

    repo = _hf_hub_cache() / ("models--" + model_id.replace("/", "--"))
    snaps = repo / "snapshots"
    if not snaps.is_dir():
        return None

    cands: list[Path] = []
    ref = repo / "refs" / "main"
    if ref.is_file():
        try:
            cands.append(snaps / ref.read_text(encoding="utf-8").strip())
        except OSError:
            pass
    try:
        cands += sorted((d for d in snaps.iterdir() if d.is_dir()), reverse=True)
    except OSError:
        pass

    for c in cands:
        if (c / "model.safetensors").is_file() or (c / "pytorch_model.bin").is_file():
            return c
    return None


def _resolve_model_ref() -> str:
    """决定实际传给 SentenceTransformer 的路径/ID：优先本地，其次模型 ID（联网）。"""
    settings = get_settings()
    if settings.embedding_model_path:
        p = Path(settings.embedding_model_path)
        if p.is_dir():
            return str(p)
        logger.warning("EMBEDDING_MODEL_PATH 不存在：%s，改用模型 ID", settings.embedding_model_path)

    local = _local_model_dir(settings.embedding_model)
    if local:
        return str(local)
    return settings.embedding_model


def _load_bge_model():
    """惰性加载 bge 模型，返回模型对象；失败返回 False（并记录真实原因）。

    线程安全：用双重检查 + 全局锁。快路径不加锁（已加载时零开销），
    只有首次加载会串行化——宁可让第二个会话等 20 秒，也不能并发崩掉后全体降级。
    """
    global _bge_model, _bge_error, _bge_retry_at
    if _bge_model is not None:  # 快路径
        if _bge_model is not False or time.time() >= _bge_retry_at:
            return _bge_model

    with _bge_lock:
        if _bge_model is not None:  # 双重检查：排队的线程直接复用
            if _bge_model is not False or time.time() >= _bge_retry_at:
                return _bge_model
            _bge_model = None  # 失败缓存已过期，重新尝试加载

        settings = get_settings()
        if settings.hf_offline:
            # 兜底：即使后面某处仍走 hub，也禁止联网
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

        try:
            from sentence_transformers import SentenceTransformer
        except Exception as e:  # 未安装
            _bge_error = f"sentence-transformers 未安装或导入失败：{type(e).__name__}: {e}"
            logger.warning(_bge_error)
            _bge_model = False
            _bge_retry_at = time.time() + _BGE_RETRY_SECONDS
            return _bge_model

        ref = _resolve_model_ref()
        try:
            logger.info("加载 embedding 模型：%s", ref)
            _bge_model = SentenceTransformer(ref)
            _bge_error = None
        except Exception as e:
            _bge_error = f"模型加载失败（{ref}）：{type(e).__name__}: {e}"
            logger.warning("%s；本次回退哈希向量，%d 秒后自动重试。", _bge_error, _BGE_RETRY_SECONDS)
            _bge_model = False
            _bge_retry_at = time.time() + _BGE_RETRY_SECONDS
        return _bge_model


def reset_bge() -> None:
    """清空加载状态，让下次调用重新尝试加载。

    用途：加载失败后本进程会永久缓存 False，即使环境恢复也不会重试。
    重建索引/用户点击重试前调用本函数清空状态即可。
    """
    global _bge_model, _bge_error, _bge_available, _bge_retry_at
    with _bge_lock:
        _bge_model = None
        _bge_error = None
        _bge_available = None
        _bge_retry_at = 0.0
        logger.info("已重置 embedding 模型加载状态")


def bge_error() -> str | None:
    """最近一次 bge 加载失败的原因；正常时为 None。"""
    return _bge_error


def bge_embed(text: str) -> list[float]:
    """语义 embedding（需安装 sentence-transformers 并下载模型）。"""
    model = _load_bge_model()
    if not model:
        raise RuntimeError(f"bge 模型不可用：{_bge_error or '未知原因'}")
    vec = model.encode(text, normalize_embeddings=True)
    return vec.tolist()



def bge_available() -> bool:
    """探测 bge 语义向量是否可用（结果缓存，失败后按冷却时间自动重试）。"""
    global _bge_available
    if _bge_available is None or (
        _bge_available is False and time.time() >= _bge_retry_at
    ):
        _bge_available = bool(_load_bge_model())
    return _bge_available


def _backend_mode() -> str:
    """从配置读取后端偏好（auto / bge / hash）。"""
    mode = (get_settings().embedding_backend or "auto").strip().lower()
    return mode if mode in ("auto", "bge", "hash") else "auto"


def embedding_backend() -> str:
    """返回当前实际生效的 embedding 后端名：'bge' 或 'hash'。"""
    mode = _backend_mode()
    if mode == "bge":
        return "bge"
    if mode == "hash":
        return "hash"
    # auto
    return "bge" if bge_available() else "hash"


def embedding_dim() -> int:
    """当前后端实际向量维度（bge-small 为 512，但不做假设）。"""
    if embedding_backend() == "bge":
        model = _load_bge_model()
        if model:
            # 新版改名 get_embedding_dimension，旧版是 get_sentence_embedding_dimension
            for attr in ("get_embedding_dimension", "get_sentence_embedding_dimension"):
                fn = getattr(model, attr, None)
                if fn is None:
                    continue
                try:
                    return int(fn())
                except Exception:
                    continue
    return DIM


def embedding_signature() -> str:
    """索引指纹：标明「哪一套向量」。

    为什么需要：hash 与 bge 都是 512 维，余弦计算不会报错，但两个空间的向量
    算相似度结果是纯噪声。必须靠指纹在检索前识别出来，否则永远查不出问题。
    """
    backend = embedding_backend()
    if backend == "bge":
        return f"bge:{get_settings().embedding_model}:{embedding_dim()}"
    return f"hash:hash:{DIM}"


def probe_backend() -> str:
    """不加载模型的轻量探测：判断「现在建索引会用哪个后端」。

    只看本地模型缓存是否存在，用于界面低成本展示，避免为了显示一行状态
    就触发 20 秒的模型加载。真实判定以 embedding_backend() 为准。
    """
    mode = _backend_mode()
    if mode == "hash":
        return "hash"
    if mode == "bge":
        return "bge"
    return "bge" if _local_model_dir(get_settings().embedding_model) else "hash"


def embed(text: str) -> list[float]:
    """文档侧统一入口（不加检索指令前缀）。

    注意：bge 失败时**不再静默回退哈希**——否则 hash 向量会混入 bge 索引，
    相似度完全失真且无任何报错。失败直接抛出，由上层（rag）降级为纯 BM25。
    """
    if embedding_backend() == "bge":
        return bge_embed(text)
    return hash_embed(text)


def embed_document(text: str) -> list[float]:
    """段落/文档侧向量（入库、重建索引用）。语义同 embed，单独命名以表意图。"""
    return embed(text)


def embed_query(text: str) -> list[float]:
    """查询侧向量：bge 时加官方检索指令前缀，hash 后端不加（加了只是噪声）。"""
    if embedding_backend() == "bge":
        return bge_embed(get_settings().bge_query_instruction + text)
    return hash_embed(text)


def embed_many(texts: list[str], batch_size: int = 32) -> list[list[float]]:
    """批量向量化（重建索引时避免逐条 encode）。文档侧，不加前缀。"""
    if not texts:
        return []
    if embedding_backend() == "bge":
        model = _load_bge_model()
        if not model:
            raise RuntimeError("bge 模型不可用：请安装 sentence-transformers 并确保模型可下载")
        arr = model.encode(
            list(texts), normalize_embeddings=True, batch_size=batch_size
        )
        return [v.tolist() for v in arr]
    return [hash_embed(t) for t in texts]

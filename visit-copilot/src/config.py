"""配置管理。

统一读取环境变量 / .env 中的配置项，供各模块使用。
- 用 pydantic-settings 定义 Settings 类
- 读取 LLM_PROVIDER / LLM_MODEL / LLM_BASE_URL / DEEPSEEK_API_KEY
- 读取 EMBEDDING_MODEL、DATA_DIR
- 提供 get_settings() 单例入口
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """全局配置，字段可通过环境变量或 .env 覆盖。"""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 模型配置
    llm_provider: str = "deepseek"
    llm_model: str = "deepseek-chat"
    llm_base_url: str = "https://api.deepseek.com/v1"
    deepseek_api_key: str = ""
    # 单次请求超时（秒）。SDK 默认 read=600s，对交互式界面等于卡死，这里收紧。
    llm_timeout: float = 60.0
    # 失败重试次数（仅对 429 / 5xx / 连接错误生效）
    llm_max_retries: int = 2
    # 一次业务调用的总时限（秒，含重试）。避免「单次 60s × 3 次」把界面卡满 3 分钟。
    llm_total_timeout: float = 150.0

    # 本地 Embedding
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    # 向量化后端：auto（装了 sentence-transformers 用 bge，否则回退哈希）/ bge / hash
    embedding_backend: str = "auto"
    # bge 检索指令前缀（只加在 query 侧，bge-small-zh-v1.5 官方推荐）
    bge_query_instruction: str = "为这个句子生成表示以用于检索相关文章："
    # 本地模型目录（留空则按 embedding_model 从 HuggingFace 缓存/远端加载）
    # 填了就直接读该目录，完全不碰 huggingface_hub，最稳定
    embedding_model_path: str = ""
    # 只用本地缓存、不联网校验（模型下载过一次后强烈建议保持 True）
    # 关闭后每次加载都会 HEAD 请求 huggingface.co，网络不通时直接加载失败
    hf_offline: bool = True

    # 向量索引：auto（有 chromadb 用 Chroma，否则暴力扫描）/ chroma / brute
    vector_backend: str = "auto"
    # Chroma collection 名（留空则按 embedding 后端 + 维度自动命名）
    chroma_collection: str = ""

    # Rerank 重排序（可选）
    # mode: "api"（走智谱 rerank API，需 rerank_api_key）/ "off"（关闭精排）
    rerank_mode: str = "off"
    rerank_api_key: str = ""
    rerank_api_base: str = "https://open.bigmodel.cn/api/paas/v4"
    rerank_api_model: str = "rerank"

    # 语音转写（拜访复盘实时录音）
    # mode: "off" 关闭 / "api" 走 OpenAI 兼容的 /audio/transcriptions 接口
    asr_mode: str = "api"
    asr_api_key: str = ""
    asr_base_url: str = "https://api.siliconflow.cn/v1"
    asr_model: str = "FunAudioLLM/SenseVoiceSmall"
    # 留空自动识别；whisper 类模型建议填 zh
    asr_language: str = ""
    # 单段最长时长（秒）：连续说话时的硬上限
    asr_segment_seconds: float = 8.0
    # 按停顿自动切段前，至少积累的语音时长（秒）；太短会切断词语
    asr_min_segment_seconds: float = 2.0
    # 连续静音超过该毫秒数视为一句话说完，立即切段转写
    asr_silence_ms: int = 500
    # 静音阈值（RMS，0~1）：低于该值的整段不发请求，省调用
    asr_min_rms: float = 0.002
    asr_timeout: float = 30.0

    # HTTP API（src/api.py）：令牌签名密钥与有效期
    # 留空则启动时随机生成，重启后旧令牌失效，只适合本地临时调试
    api_secret_key: str = ""
    api_token_ttl: int = 86400

    # 待办提醒：到期前 N 天开始提醒（默认 7）
    todo_remind_days: int = 7

    # Agent 循环最大迭代轮数（每轮可含多次工具调用），防止失控
    agent_max_iterations: int = 6

    # 数据目录（留空则用项目内 data/）
    data_dir: str = ""

    @property
    def data_path(self) -> Path:
        """数据根目录。"""
        return Path(self.data_dir) if self.data_dir else BASE_DIR / "data"

    @property
    def db_path(self) -> Path:
        return self.data_path / "visit_copilot.db"

    @property
    def audit_dir(self) -> Path:
        return self.data_path / "audit"

    @property
    def chroma_dir(self) -> Path:
        return self.data_path / "chroma"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """返回全局配置单例。"""
    return Settings()

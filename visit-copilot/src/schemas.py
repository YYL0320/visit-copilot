"""HTTP API 的请求 / 响应模型（Pydantic v2）。

只放接口层需要的结构，业务字段仍以 db 返回的 dict 为准，
这里做显式声明是为了让 OpenAPI 文档可读、参数校验前移。
"""
from __future__ import annotations

from pydantic import BaseModel, Field


# ---- 账号与鉴权 ----


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: int
    username: str
    display_name: str = ""
    role: str
    team: str = ""
    # None 表示不限范围（管理人员）
    scope: list[int] | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


# ---- 客户 ----


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    hospital: str | None = None
    department: str | None = None
    title: str | None = None
    focus: str | None = None
    notes: str | None = None


class CustomerOut(BaseModel):
    id: int
    name: str
    hospital: str | None = None
    department: str | None = None
    title: str | None = None
    focus: str | None = None
    notes: str | None = None
    owner_id: int | None = None
    updated_at: str | None = None


class CustomerCreated(BaseModel):
    id: int
    name: str
    indexed_chunks: int = 0


# ---- 拜访生成 ----


class BriefRequest(BaseModel):
    customer_id: int
    visit_ids: list[int] | None = None


class MinutesRequest(BaseModel):
    customer_id: int
    raw_text: str = Field(min_length=1)
    visit_date: str | None = None
    mode: str | None = None
    history_visit_ids: list[int] | None = None


# ---- 知识库 ----


class SearchOut(BaseModel):
    query: str
    hits: list[dict]


class IngestOut(BaseModel):
    doc_name: str
    chunks: int


# ---- 健康检查 ----


class HealthOut(BaseModel):
    status: str = "ok"
    version: str
    users: int


# ---- LLM 结构化输出 ----
# 字段名与模型输出的 JSON 键保持一致（中文），description 会随 JSON Schema 一起下发给模型，
# 因此这些描述就是模型看到的字段说明，改动时注意表述清晰。


class TodoItem(BaseModel):
    """纪要里的一条待办。"""

    task: str = Field(description="待办事项")
    owner: str = Field(default="待确认", description="责任人；记录中未明确时写「待确认」")
    due: str = Field(default="待确认", description="完成时间；记录中未明确时写「待确认」")


class MinutesOut(BaseModel):
    """拜访纪要的结构化输出。"""

    沟通要点: list[str] = Field(
        default_factory=list, description="本次沟通的关键要点，只来自本次原始记录"
    )
    待办: list[TodoItem] = Field(default_factory=list, description="需要跟进的事项")
    下一步建议: list[str] = Field(default_factory=list, description="后续行动建议")
    客户关注点: list[str] = Field(default_factory=list, description="客户本次表现出的关注点")


class BriefOut(BaseModel):
    """拜访简报的结构化输出。"""

    客户关注点: str = Field(default="", description="客户当前最关心的 2-3 个方向")
    历史遗留问题: str = Field(default="", description="上次拜访未闭环的待办或问题")
    本次沟通目标: str = Field(default="", description="一个明确、可衡量的主目标")
    可引用资料要点: list[str] = Field(
        default_factory=list, description="带【文档名 · 章节】出处的要点"
    )
    禁忌提醒: str = Field(default="", description="合规上需要特别注意的点，如不可做疗效承诺")
    建议开场: str = Field(default="", description="一句话自然开场")


class JudgeOut(BaseModel):
    """LLM-as-judge 对一条 RAG 问答的打分（评测脚本用）。"""

    faithfulness: float = Field(description="答案事实是否全部由资料支持，0-1")
    relevance: float = Field(description="答案是否直接回应问题，0-1")
    reason: str = Field(default="", description="一句话说明扣分原因")

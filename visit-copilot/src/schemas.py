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

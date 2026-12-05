"""FastAPI 服务层。

对外提供 HTTP 接口，复用 `service` / `db` / `rag` 的既有业务逻辑，不重写业务：

- 鉴权：`POST /auth/login` 换取 Bearer 令牌（HMAC 签名，见 security.py）
- 数据范围：每个请求用 `auth.scope_for(user)` 现算，并写入 `scope` contextvar，
  与 Streamlit 页面共用同一套隔离规则
- 生成：简报 / 纪要各提供同步端点与 SSE 阶段事件端点
- 知识库：检索（所有登录用户）与上传入库（仅管理人员）

启动：`uvicorn src.api:app --port 8000`
"""
from __future__ import annotations

import json
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator, Callable

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from loguru import logger
from starlette.concurrency import run_in_threadpool

from . import auth, bootstrap, db, ingest, rag, scope, security, service
from .config import get_settings
from .schemas import (
    BriefRequest,
    CustomerCreated,
    CustomerIn,
    CustomerOut,
    HealthOut,
    IngestOut,
    LoginRequest,
    MinutesRequest,
    SearchOut,
    TokenOut,
    UserOut,
)

API_VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(_: FastAPI):
    """启动时建表并补默认账号；云端演示数据仅在显式开启引导时准备。"""
    db.init_db()
    auth.ensure_default_users()
    try:
        result = bootstrap.ensure_demo_data()
        if result.get("status") not in ("disabled", "already_done"):
            logger.info("启动引导完成：{}", result)
    except Exception as e:  # 引导失败不阻断服务启动
        logger.warning("启动引导失败：{}", e)
    yield


app = FastAPI(
    title="VisitCopilot API",
    description="医药代表拜访 Copilot 的服务层：客户、拜访简报/纪要、知识库检索。",
    version=API_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------- 鉴权 ----------------


def _unauthorized(detail: str = "未登录或令牌无效") -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def _apply_scope(user: dict) -> None:
    """把当前账号的数据范围写进 contextvar，供 rag / tools 读取。"""
    scope.set_owner_ids(auth.scope_for(user))
    scope.set_can_read_content(auth.can_read_visit_content(user))


async def current_user(authorization: str | None = Header(default=None)) -> dict:
    """从 Bearer 令牌解析当前账号，并绑定本次请求的数据范围。

    保持 async：同步依赖会被 FastAPI 丢进线程池执行，里面设置的 contextvar
    不会回传到请求上下文；async 依赖与端点共享同一任务上下文，scope 才真正生效。
    """
    if not authorization or not authorization.lower().startswith("bearer "):
        raise _unauthorized()
    user_id = security.verify_token(authorization.split(" ", 1)[1].strip())
    if user_id is None:
        raise _unauthorized()
    user = await run_in_threadpool(db.get_user, user_id)
    if not user or not user.get("active"):
        raise _unauthorized("账号已停用或不存在")
    user.pop("password_hash", None)
    _apply_scope(user)
    return user


def require_editor(user: dict = Depends(current_user)) -> dict:
    if not auth.can_edit_business(user):
        raise HTTPException(status_code=403, detail="当前角色没有业务写入权限")
    return user


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="仅管理人员可以执行该操作")
    return user


def _user_out(user: dict) -> UserOut:
    return UserOut(
        id=user["id"],
        username=user.get("username", ""),
        display_name=user.get("display_name") or "",
        role=user.get("role", ""),
        team=user.get("team") or "",
        scope=auth.scope_for(user),
    )


def _can_access(user: dict, customer: dict | None) -> bool:
    """按 scope_for 判断能否看这家客户；越权与不存在同样处理，不泄露存在性。"""
    if not customer:
        return False
    ids = auth.scope_for(user)
    return ids is None or customer.get("owner_id") in ids


# ---------------- 健康检查 ----------------


@app.get("/health", response_model=HealthOut, tags=["system"])
async def health() -> HealthOut:
    return HealthOut(version=API_VERSION, users=db.count_users())


# ---------------- 账号 ----------------


@app.post("/auth/login", response_model=TokenOut, tags=["auth"])
async def login(req: LoginRequest) -> TokenOut:
    user, error = await run_in_threadpool(auth.authenticate, req.username, req.password)
    if not user:
        raise HTTPException(status_code=401, detail=error or "账号或密码不正确")
    token, expires_in = security.create_token(user["id"])
    _apply_scope(user)
    return TokenOut(access_token=token, expires_in=expires_in, user=_user_out(user))


@app.get("/me", response_model=UserOut, tags=["auth"])
async def me(user: dict = Depends(current_user)) -> UserOut:
    return _user_out(user)


# ---------------- 客户 ----------------


@app.get("/customers", response_model=list[CustomerOut], tags=["customers"])
async def list_customers(user: dict = Depends(current_user)) -> list[CustomerOut]:
    rows = await run_in_threadpool(db.list_customers, auth.scope_for(user))
    return [CustomerOut(**row) for row in rows]


@app.get("/customers/{customer_id}", response_model=CustomerOut, tags=["customers"])
async def get_customer(customer_id: int, user: dict = Depends(current_user)) -> CustomerOut:
    customer = await run_in_threadpool(db.get_customer, customer_id)
    if not _can_access(user, customer):
        raise HTTPException(status_code=404, detail="客户不存在")
    return CustomerOut(**customer)


@app.post("/customers", response_model=CustomerCreated, tags=["customers"])
async def upsert_customer(
    req: CustomerIn, user: dict = Depends(require_editor)
) -> CustomerCreated:
    data = req.model_dump()
    if user.get("role") == "rep":
        # 代表新建的客户一律归到自己名下，避免产生无主数据
        data["owner_id"] = user["id"]
    customer_id = await run_in_threadpool(db.upsert_customer, data)

    chunks = 0
    try:
        chunks = await run_in_threadpool(service.sync_customer_profile, customer_id)
    except Exception as e:  # 画像重建失败不影响客户已保存
        logger.warning("客户 #{} 画像分块同步失败：{}", customer_id, e)

    return CustomerCreated(id=customer_id, name=data["name"], indexed_chunks=chunks)


# ---------------- 拜访生成 ----------------


def _brief_runner(customer_id: int, visit_ids: list[int] | None):
    return lambda emit: service.generate_brief(customer_id, visit_ids, emit)


async def _validate_visit_ids(customer_id: int, visit_ids: list[int] | None) -> None:
    """参考记录必须属于该客户，避免把他人拜访内容带进简报/纪要上下文。"""
    for vid in visit_ids or []:
        v = await run_in_threadpool(db.get_visit, vid)
        if not v or v.get("customer_id") != customer_id:
            raise HTTPException(status_code=400, detail=f"拜访记录不属于该客户: id={vid}")


def _minutes_runner(req: MinutesRequest):
    return lambda emit: service.generate_minutes(
        req.customer_id,
        req.raw_text,
        visit_date=req.visit_date,
        mode=req.mode,
        history_visit_ids=req.history_visit_ids,
        on_stage=emit,
    )


@app.post("/visits/brief", tags=["visits"])
async def create_brief(req: BriefRequest, user: dict = Depends(require_editor)) -> dict:
    customer = await run_in_threadpool(db.get_customer, req.customer_id)
    if not _can_access(user, customer):
        raise HTTPException(status_code=404, detail="客户不存在")
    await _validate_visit_ids(req.customer_id, req.visit_ids)
    result = await run_in_threadpool(service.generate_brief, req.customer_id, req.visit_ids)
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return result


@app.post("/visits/brief/stream", tags=["visits"])
async def stream_brief(
    req: BriefRequest, user: dict = Depends(require_editor)
) -> StreamingResponse:
    customer = await run_in_threadpool(db.get_customer, req.customer_id)
    if not _can_access(user, customer):
        raise HTTPException(status_code=404, detail="客户不存在")
    await _validate_visit_ids(req.customer_id, req.visit_ids)
    return _event_stream(_brief_runner(req.customer_id, req.visit_ids))


@app.post("/visits/minutes", tags=["visits"])
async def create_minutes(req: MinutesRequest, user: dict = Depends(require_editor)) -> dict:
    customer = await run_in_threadpool(db.get_customer, req.customer_id)
    if not _can_access(user, customer):
        raise HTTPException(status_code=404, detail="客户不存在")
    await _validate_visit_ids(req.customer_id, req.history_visit_ids)
    result = await run_in_threadpool(
        service.generate_minutes,
        req.customer_id,
        req.raw_text,
        visit_date=req.visit_date,
        mode=req.mode,
        history_visit_ids=req.history_visit_ids,
    )
    if "error" in result:
        raise HTTPException(status_code=502, detail=result["error"])
    return result


@app.post("/visits/minutes/stream", tags=["visits"])
async def stream_minutes(
    req: MinutesRequest, user: dict = Depends(require_editor)
) -> StreamingResponse:
    customer = await run_in_threadpool(db.get_customer, req.customer_id)
    if not _can_access(user, customer):
        raise HTTPException(status_code=404, detail="客户不存在")
    await _validate_visit_ids(req.customer_id, req.history_visit_ids)
    return _event_stream(_minutes_runner(req))


# ---------------- SSE ----------------


def _frame(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def _emit_events(runner: Callable[[Callable[[str], None]], dict]) -> AsyncIterator[str]:
    """跑一个阻塞生成任务，把阶段与结果转成 SSE 帧。

    - `event: stage` —— 阶段名（retrieving / generating）
    - `event: result` —— 生成结果（与同步端点一致）
    - `event: error` —— 失败原因
    - 15 秒无输出时发一行注释帧，避免中间代理掐断空闲连接
    """
    import asyncio

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()

    def emit(stage: str) -> None:
        loop.call_soon_threadsafe(
            queue.put_nowait, {"event": "stage", "data": {"stage": stage}}
        )

    async def work() -> None:
        try:
            result = await run_in_threadpool(runner, emit)
        except Exception as e:
            logger.exception("生成任务失败")
            await queue.put({"event": "error", "data": {"message": str(e)}})
            return
        if isinstance(result, dict) and "error" in result:
            await queue.put({"event": "error", "data": {"message": str(result["error"])}})
        else:
            await queue.put({"event": "result", "data": result})

    task = asyncio.create_task(work())
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            yield _frame(item["event"], item["data"])
            if item["event"] in ("result", "error"):
                break
    finally:
        if not task.done():
            task.cancel()


def _event_stream(runner) -> StreamingResponse:
    return StreamingResponse(
        _emit_events(runner),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------- 知识库 ----------------


@app.get("/kb/search", response_model=SearchOut, tags=["knowledge"])
async def kb_search(
    q: str = Query(min_length=1, max_length=200),
    top_k: int = Query(default=5, ge=1, le=20),
    customer_id: int | None = None,
    doc_type: str | None = None,
    user: dict = Depends(current_user),
) -> SearchOut:
    if customer_id is not None:
        customer = await run_in_threadpool(db.get_customer, customer_id)
        if not _can_access(user, customer):
            raise HTTPException(status_code=404, detail="客户不存在")
    hits = await run_in_threadpool(
        rag.search, q, doc_type=doc_type, top_k=top_k, customer_id=customer_id
    )
    return SearchOut(query=q, hits=hits)


@app.post("/kb/ingest", response_model=IngestOut, tags=["knowledge"])
async def kb_ingest(
    file: UploadFile = File(...),
    doc_type: str = Form(default="other"),
    user: dict = Depends(require_admin),
) -> IngestOut:
    name = Path(file.filename or "").name
    suffix = Path(name).suffix.lower()
    if suffix not in {".md", ".markdown", ".txt"}:
        raise HTTPException(status_code=400, detail="仅支持 .md / .markdown / .txt")

    tmp_dir = get_settings().data_path / "uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=suffix, dir=tmp_dir, prefix="ingest_"
        ) as fh:
            fh.write(await file.read())
            tmp_path = Path(fh.name)
        # 入库用原始文件名，章节前缀才会显示成用户认识的名字
        final_path = tmp_path.with_name(name)
        tmp_path.replace(final_path)
        tmp_path = final_path
        chunks = await run_in_threadpool(ingest.ingest_file, final_path, doc_type)
        return IngestOut(doc_name=name, chunks=chunks)
    finally:
        if tmp_path and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

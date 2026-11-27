"""首次启动引导：为「无持久化磁盘」的云端演示准备数据与知识库。

本地开发默认**不**走这里（用 `scripts/seed_demo.py` + `scripts/reindex.py`
手动控制，才能保留自己的数据）。只有显式设置环境变量
`VISITCOPILOT_BOOTSTRAP=1` 时才执行。

为什么需要：Streamlit Community Cloud 的文件系统是临时的，每次重启/休眠回收
后 `data/` 会被重置，表现为「登录后一个客户都没有、知识库为空」。这里在首次
请求时幂等地补上：演示账号 → 演示客户与拜访 → 公共资料入库 + 向量重建。

幂等：完成后写标记文件 `data/.demo_bootstrap_done`；已有客户或分块时也会跳过
对应步骤，不会覆盖用户后来改过的数据。
"""
from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from . import auth, db, ingest
from .config import get_settings

logger = logging.getLogger(__name__)

_MARKER = ".demo_bootstrap_done"
_lock = threading.Lock()


def enabled() -> bool:
    """是否启用启动引导（默认关闭，云端在 secrets 里设 VISITCOPILOT_BOOTSTRAP=1）。"""
    return os.getenv("VISITCOPILOT_BOOTSTRAP", "").strip().lower() in {"1", "true", "yes", "on"}


def _marker_path() -> Path:
    return get_settings().data_path / _MARKER


def ensure_demo_data(force: bool = False) -> dict:
    """幂等地准备演示数据；返回各步骤结果，便于日志/界面展示。

    force=True 时忽略标记文件（仍不会清空已有业务数据）。
    """
    if not enabled() and not force:
        return {"status": "disabled"}

    with _lock:
        marker = _marker_path()
        if marker.exists() and not force:
            return {"status": "already_done"}

        data_path = get_settings().data_path
        data_path.mkdir(parents=True, exist_ok=True)

        result: dict = {"status": "ok", "customers": 0, "visits": 0, "docs": 0, "chunks": 0}

        # 1) 表结构 + 演示账号（ensure_default_users 只在 app_user 为空时写入）
        db.init_db()
        auth.ensure_default_users()

        # 2) 演示客户与拜访：只在完全没有客户时写入，挂到默认代表名下
        rep = db.get_user_by_username("rep")
        owner_id = rep["id"] if rep else None
        if not db.list_customers():
            from .demo_data import DEMO_CUSTOMERS, DEMO_VISITS

            cid_map: dict[str, int] = {}
            for customer in DEMO_CUSTOMERS:
                cid_map[customer["name"]] = db.upsert_customer({**customer, "owner_id": owner_id})
                result["customers"] += 1
            for visit in DEMO_VISITS:
                db.add_visit(
                    customer_id=cid_map[visit["name"]],
                    visit_date=visit["visit_date"],
                    mode=visit["mode"],
                    key_points=visit["key_points"],
                    todos=visit["todos"],
                    next_steps=visit["next_steps"],
                    raw_text=visit["raw_text"],
                )
                result["visits"] += 1
            logger.info("云端引导：写入演示客户 %d、拜访 %d", result["customers"], result["visits"])

        # 3) 公共资料入库 + 向量重建：只在公共分块为空时执行
        if not db.all_chunks(public_only=True, include_vec=False):
            docs_dir = data_path / "docs"
            if docs_dir.is_dir():
                ingested = ingest.ingest_dir(docs_dir)
                result["docs"] = sum(1 for n in ingested.values() if n > 0)
                result["chunks"] = ingest.rebuild_index(reset_store=True)
                logger.info(
                    "云端引导：资料入库 %d 个文档、%d 个分块",
                    result["docs"], result["chunks"],
                )

        marker.write_text("ok\n", encoding="utf-8")
        return result

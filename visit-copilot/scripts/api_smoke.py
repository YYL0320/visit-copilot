"""API 冒烟测试：用临时数据目录跑一遍鉴权、数据隔离与错误映射。

不依赖网络与真实模型：只覆盖不触发 LLM 的端点，生成类端点用「客户不存在」验证 404。

用法：cd visit-copilot && python scripts/api_smoke.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 必须在导入 src.config 之前设置，避免动到开发者自己的 data/
_TMP = tempfile.mkdtemp(prefix="visitcopilot_api_smoke_")
os.environ["DATA_DIR"] = _TMP
os.environ["VISITCOPILOT_BOOTSTRAP"] = "0"

from fastapi.testclient import TestClient  # noqa: E402

from src.api import app  # noqa: E402

_failures: list[str] = []


def check(name: str, condition: bool, extra: str = "") -> None:
    if condition:
        print(f"PASS {name}")
    else:
        _failures.append(name)
        print(f"FAIL {name} {extra}")


def login(client: TestClient, username: str, password: str = "123456") -> str:
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def main() -> int:
    with TestClient(app) as client:
        # 1) 健康检查与未登录拦截
        check("health 200", client.get("/health").status_code == 200)
        check("customers 未登录 401", client.get("/customers").status_code == 401)
        check(
            "错误密码 401",
            client.post(
                "/auth/login", json={"username": "admin", "password": "wrong"}
            ).status_code
            == 401,
        )

        # 2) 登录与身份
        admin = login(client, "admin")
        me = client.get("/me", headers=auth(admin)).json()
        check("admin 全公司范围", me["scope"] is None, str(me))

        rep = login(client, "rep")
        rep2 = login(client, "rep2")
        manager = login(client, "manager")

        # 3) 代表建客户，别人看不到
        resp = client.post(
            "/customers",
            headers=auth(rep),
            json={"name": "冒烟测试医院", "hospital": "测试医院", "focus": "高血压"},
        )
        check("代表建客户 200", resp.status_code == 200, resp.text)
        customer_id = resp.json()["id"]

        names = [c["name"] for c in client.get("/customers", headers=auth(rep)).json()]
        check("代表能看到自己的客户", "冒烟测试医院" in names)

        check(
            "其他代表越权 404",
            client.get(f"/customers/{customer_id}", headers=auth(rep2)).status_code == 404,
        )
        check(
            "经理能看到团队客户",
            client.get(f"/customers/{customer_id}", headers=auth(manager)).status_code == 200,
        )

        # 4) 经理没有写入权限
        check(
            "经理建客户 403",
            client.post(
                "/customers", headers=auth(manager), json={"name": "经理不该建的客户"}
            ).status_code
            == 403,
        )

        # 5) 生成端点：不存在的客户返回 404（不触发模型调用）
        check(
            "纪要客户不存在 404",
            client.post(
                "/visits/minutes",
                headers=auth(rep),
                json={"customer_id": 999999, "raw_text": "测试"},
            ).status_code
            == 404,
        )
        check(
            "简报流式客户不存在 404",
            client.post(
                "/visits/brief/stream",
                headers=auth(rep),
                json={"customer_id": 999999},
            ).status_code
            == 404,
        )

        # 6) 知识库检索（空库里也应返回合法结构）
        resp = client.get("/kb/search", headers=auth(rep), params={"q": "高血压"})
        check(
            "检索 200 且结构正确",
            resp.status_code == 200 and isinstance(resp.json().get("hits"), list),
            resp.text[:200],
        )

        # 7) 仅管理人员可入库
        check(
            "代表入库 403",
            client.post(
                "/kb/ingest",
                headers=auth(rep),
                files={"file": ("x.md", b"# t\ncontent", "text/markdown")},
            ).status_code
            == 403,
        )

    if _failures:
        print(f"\n{len(_failures)} 项失败：{', '.join(_failures)}")
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""MCP server：把拜访工作台的领域工具暴露给任意兼容 agent（stdio 传输）。

复用 `src/tools.py` 里已有的工具实现，不另写一套 SQL——数据范围也沿用
`auth.scope_for()` + `src/scope.py` 的 contextvar，和界面层同源。

启动身份由 `MCP_USER` 决定（默认 rep）：
    MCP_USER=rep   python -m src.mcp_server
    MCP_USER=admin python -m src.mcp_server
    python -m src.mcp_server --user manager

Claude Code / 其他客户端配置示例：
    {
      "mcpServers": {
        "visit-copilot": {
          "command": "python",
          "args": ["-m", "src.mcp_server"],
          "cwd": "<仓库>/visit-copilot",
          "env": {"MCP_USER": "rep"}
        }
      }
    }

注意：这是本地 stdio 进程，身份即权限，别把 admin 身份挂到不可信的客户端上。
"""
from __future__ import annotations

import argparse
import logging
import os

from mcp.server.mcpserver import MCPServer

from . import auth, db, scope, tools

logger = logging.getLogger(__name__)

_USERNAME = (os.getenv("MCP_USER") or "rep").strip() or "rep"
_user: dict | None = None

server = MCPServer(
    "visit-copilot",
    version="1.0.0",
    instructions=(
        "医药代表拜访工作台的领域工具。客户数据按启动身份隔离："
        "rep 只看自己名下，manager 看团队且看不到沟通内容，admin 看全公司。"
        "回答涉及客户时先调工具查询，不要凭记忆编造。"
    ),
)


def _bind() -> dict:
    """每次工具调用前把当前身份的数据范围写进 contextvar。"""
    global _user
    if _user is None:
        db.init_db()
        _user = db.get_user_by_username(_USERNAME)
        if _user is None:
            raise RuntimeError(
                f"MCP_USER={_USERNAME!r} 不存在；可选值见 `python scripts/inspect_db.py --users`"
            )
        logger.info("MCP 身份：%s(%s)", _user.get("username"), _user.get("role"))
    scope.set_owner_ids(auth.scope_for(_user))
    scope.set_can_read_content(_user.get("role") != "manager")
    return _user


@server.tool(description="统计当前身份可见的客户数量")
def count_customers() -> str:
    _bind()
    return tools.call("count_customers", {})


@server.tool(description="列出当前身份可见的客户（姓名、医院、科室、分级、最近拜访）")
def list_customers_brief() -> str:
    _bind()
    return tools.call("list_customers_brief", {})


@server.tool(description="查询单个客户的完整档案：基本信息、画像、最近拜访、待办")
def get_customer_info(name: str) -> str:
    _bind()
    return tools.call("get_customer_info", {"name": name})


@server.tool(description="查询某个客户最近的拜访记录")
def list_recent_visits(name: str, limit: int = 3) -> str:
    _bind()
    return tools.call("list_recent_visits", {"name": name, "limit": limit})


@server.tool(description="查询待办事项；不传 name 则查当前身份下全部客户的待办")
def list_pending_todos(name: str | None = None) -> str:
    _bind()
    return tools.call("list_pending_todos", {"name": name} if name else {})


@server.tool(description="检索知识库（流程、FAQ、合规、模板），返回带出处的片段")
def search_knowledge(query: str, doc_type: str | None = None) -> str:
    _bind()
    args = {"query": query}
    if doc_type:
        args["doc_type"] = doc_type
    return tools.call("search_knowledge", args)


@server.tool(description="在指定客户的拜访纪要里做语义检索（只查该客户的私有记录）")
def search_customer_notes(name: str, query: str) -> str:
    _bind()
    return tools.call("search_customer_notes", {"name": name, "query": query})


def main(argv: list[str] | None = None) -> int:
    global _USERNAME
    ap = argparse.ArgumentParser(description="visit-copilot MCP server（stdio）")
    ap.add_argument("--user", default=_USERNAME, help="启动身份（用户名，默认 rep）")
    ap.add_argument("--list", action="store_true", help="只打印已注册工具并退出")
    args = ap.parse_args(argv)
    _USERNAME = args.user
    _bind()  # 身份不存在时尽早失败，不要等客户端连上才报错

    if args.list:
        import asyncio

        for t in asyncio.run(server.list_tools()):
            print(f"{t.name}: {t.description}")
        return 0

    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

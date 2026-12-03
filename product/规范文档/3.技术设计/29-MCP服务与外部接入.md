# 29. MCP 服务与外部接入 — VisitCopilot

> 状态：⚠️ 已实现，未规模化验证 ｜ 代码：`src/mcp_server.py` ｜ 更新：2026-11-30

---

## 一、定位

把拜访工作台的领域能力以 **MCP（Model Context Protocol）** 暴露给任意兼容客户端（Claude Code、IDE Agent 等），让外部 Agent 在**同一套数据范围与工具实现**上查询客户与知识，而不是另写一套 SQL。

三个原则：

1. **复用不重写**：所有工具调用 `tools.call(...)`，与界面层同源。
2. **身份即权限**：启动身份由 `MCP_USER` 决定，数据范围沿用 `auth.scope_for()` 与 `src/scope.py` contextvar。
3. **只读**：只暴露 7 个查询工具，不提供新增/修改/删除。

---

## 二、架构

```text
MCP 客户端（stdio）
  → python -m src.mcp_server --user rep
  → MCPServer("visit-copilot")
  → 每次工具调用 _bind()
       ├─ db.get_user_by_username(MCP_USER)
       ├─ scope.set_owner_ids(auth.scope_for(user))
       └─ scope.set_can_read_content(role != manager)
  → tools.call(name, args)
  → 返回 JSON 字符串
```

### 2.1 启动方式

```bash
# 默认 rep 身份
python -m src.mcp_server

# 指定身份
MCP_USER=admin python -m src.mcp_server
python -m src.mcp_server --user manager

# 只查看已注册工具
python -m src.mcp_server --list
```

### 2.2 客户端配置示例

```json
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
```

---

## 三、工具清单

| # | 工具 | 参数 | 说明 |
|---|---|---|---|
| 1 | `count_customers` | — | 当前身份可见客户数 |
| 2 | `list_customers_brief` | — | 客户概要列表（最多 30 条） |
| 3 | `get_customer_info` | `name` | 客户完整档案 |
| 4 | `list_recent_visits` | `name`, `limit=3` | 最近拜访；经理不含沟通内容 |
| 5 | `list_pending_todos` | `name?` | 未完成待办 |
| 6 | `search_knowledge` | `query`, `doc_type?` | 公共知识检索，带出处 |
| 7 | `search_customer_notes` | `name`, `query` | 客户私有记录检索；经理被拒绝 |

工具描述直接复用 `tools.py` 的注册表，不另写一套 schema。

---

## 四、权限边界

| 身份 | 客户范围 | 沟通内容 | 说明 |
|---|---|---|---|
| `rep` | 本人 | ✅ | 默认身份 |
| `manager` | 本人 + 名下代表 | ❌ | `search_customer_notes` 返回拒绝话术 |
| `admin` | 全公司 | ✅ | 权限最高，**不要挂到不可信客户端** |

边界实现：

- `scope.set_owner_ids(...)`：每次调用前重绑，防止跨调用串范围。
- `scope.set_can_read_content(role != "manager")`：与页面层同一判定。
- `_bind()` 在 `--list` 前也会执行：身份不存在时尽早失败。

---

## 五、失败处理

| 失败点 | 表现 | 处理 |
|---|---|---|
| `MCP_USER` 不存在 | 启动报错 | 提示用 `scripts/inspect_db.py --users` 查看可选账号 |
| DB 未初始化 | `_bind` 首次调用失败 | 启动时 `db.init_db()` |
| 工具内部异常 | 单次调用失败 | 由工具层抛错，客户端收到错误结果 |
| 客户端断开 | stdio 关闭 | 进程退出，无残留 |

---

## 六、安全与限制

| 项 | 现状 |
|---|---|
| 传输 | 仅 stdio；无 HTTP/SSE、无远程接入 |
| 认证 | 无 OAuth；身份由本地环境变量决定 |
| 审计 | 复用 `tools` 层；MCP 调用不单独落审计 |
| 限流 | 无 |
| 写操作 | 无 |
| 多会话 | 每进程一个身份；切换身份需重启 |

> **风险提示**：MCP 是本地 stdio 进程，**身份即权限**。把 `admin` 身份配置到不可信客户端，等同于把全公司数据交给该客户端。

---

## 七、验收断言

- [ ] `--list` 输出 7 个工具，名称与 `tools.py` 一致。
- [ ] `rep` 身份查询不到他人客户。
- [ ] `manager` 身份调用 `search_customer_notes` 返回拒绝话术。
- [ ] 不存在的 `MCP_USER` 启动即失败，并给出可选账号提示。
- [ ] 工具结果与界面/API 对同一问题的结果一致。

---

## 八、已知缺口

| # | 缺口 | 影响 | 计划 |
|---|---|---|---|
| 1 | 无自动化测试 | 回归靠手工 | 加入 TC-18 |
| 2 | 无 HTTP 传输 | 不能远程接入 | 暂不排期 |
| 3 | 无 MCP 级审计 | 无法区分界面/外部调用 | 评估在 `tools.call` 增来源字段 |
| 4 | 无工具白名单 | 外部客户端可调全部 7 个 | 按客户端配置裁剪 |

---

## 九、关联文档

- [20-Agent 对话系统](20-Agent对话系统设计.md)
- [23-API 设计](23-API设计.md)
- [10-权限分级与访问控制](../2.产品设计/10-权限分级与访问控制系统设计.md)
- [34-测试策略与用例](../4.质量与交付/34-测试策略与用例.md)

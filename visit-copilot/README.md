# 智能拜访系统（VisitCopilot）

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](../LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-App-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)

> 给医药代表的拜访 Copilot：拜访前 5 分钟出简报，拜访后 3 分钟出纪要，
> 记录自动归入客户档案，知识问答的每条答案都能追溯回原文。

**Live demo**：部署中（见 [`../docs/deploy-streamlit-cloud.md`](../docs/deploy-streamlit-cloud.md)）。

## 项目速览（问题 → 方案 → 可测结果）

**问题**：医药代表拜访前没时间准备、拜访后不想写记录；通用 CRM 服务的是管理者，
不是代表当下的工作流。

**方案**：单机可运行的多角色应用——拜访简报 / 拜访复盘 / 客户档案 / 智能问答 /
知识库，三角色按 `owner_id` 做数据隔离，经理只看频次、不看沟通内容。

**结果**（本机真实运行，口径见 [`../product/metrics/tracking-spec.md`](../product/metrics/tracking-spec.md)）：

| 指标 | 结果 | 复现 |
|---|---|---|
| 检索 Recall@5 | BM25 80.3% → 混合检索 **84.8%** → 混合+精排 **90.9%** | `python scripts/eval_retrieval.py` |
| 口语化改写 Recall@5 | 76.9% → 混合 **84.6%** → 混合+精排 **100%** | 同上（paraphrase 类） |
| 答案可溯源率 | **96.7%（29/30）** | `python scripts/eval_traceability.py` |
| 原始记录保真度 | **100%** | `python scripts/eval_fidelity.py` |
| 问答时延 | P95 2.1s / 平均 1.24s（n=79） | `src/llm.py` 审计日志 + 工作台看板 |
| 周省时（演示数据） | 9.3 小时（2026-11-16 当周） | 工作台看板（客户列表页顶部）；基准 简报 45min / 纪要 17min |

> 一个被更大样本推翻的结论：最初 18 条标注上 `hybrid + rerank`（91.7%）没有超过 `hybrid`（94.4%），
> 据此把 rerank 默认关闭。标注集扩到 33 条、覆盖全部章节后，精排的作用反而清晰了——
> nDCG@5 相对 BM25 提升从 +11.5% 变成 **+20.7%**，口语化改写 Recall@5 达 100%。
> 结论：小样本评测不足以给 rerank 定性。它仍默认关闭（多一次 API 调用、增加时延），
> 需要时可以显式开启。评测过程见 [`../docs/blog/hybrid-retrieval.md`](../docs/blog/hybrid-retrieval.md)。

| 我的客户（顶部工作台） | 可溯源问答 |
|---|---|
| ![我的客户](../docs/images/02-home-rep.png) | ![智能问答](../docs/images/03-chat.png) |

## 产品定位

**通用工具型**：产品不内置任何具体产品知识；用户上传什么资料，系统就基于什么资料工作。

**三个服务对象，一个入口，各看各的**：

| 角色 | 账号示例 | 看到什么 | 主要动作 |
|---|---|---|---|
| 管理人员 | `admin` | 全公司客户、全体代表产出与拜访内容 | 看经营总览、审阅拜访、开通账号、导入资料与重建向量索引、浏览数据库 |
| 地区经理 | `manager` | 本团队代表的客户、**拜访频次**（不看沟通内容） | 看团队看板、按天看每人拜访数量、跟进逾期待办 |
| 医药代表 | `rep` | 只有自己名下的客户 | 智能问答（落地页）、生成简报、拜访复盘出纪要、「我的数据」看库并把纪要与简报加入向量库（原全部功能） |

登录后菜单由角色决定；代表看不到别人的客户，经理看不到别的团队，管理人员看全部。
**经理账号不看沟通内容**：页面（客户档案 / 拜访数量）与问答工具同时收口，只能拿到「哪天、几次、覆盖了谁」。
默认密码统一是 `123456`，首次启动自动建库时写入 5 个演示账号（管理人员 1、地区经理 1、代表 3）。

> 说明：原设计中的内容拦截已按使用者要求移除，上传或粘贴的记录**原样保存**，不做任何改写，可随时点「显示原始记录」查看原文。

详细需求见 [`../product/prd/VisitCopilot-PRD-v2.0.md`](../product/prd/VisitCopilot-PRD-v2.0.md)（v1.0 归档在 `product/prd/v1.0/`）。

## 目录结构

```
visit-copilot/
├─ start.bat               # 双击启动（Windows）
├─ .env                    # 本地配置（密钥等，勿提交）
├─ requirements.txt        # 依赖清单
├─ pyproject.toml          # 依赖声明（可选 editable 安装）
├─ README.md               # 本文件
├─ docs/                   # 应用侧补充文档
├─ data/
│  ├─ docs/                # 公共资料源文件（含演示数据 + 替换清单）
│  ├─ audit/               # 审计日志（jsonl）
│  └─ visit_copilot.db     # SQLite 数据库（自动生成）
├─ src/
│  ├─ config.py            # 配置
│  ├─ db.py                # SQLite 建表 + CRUD（账号/客户/拜访/点评/简报/分块/会话）
│  ├─ auth.py              # 账号与角色：PBKDF2 密码、默认账号、数据范围
│  ├─ scope.py             # 把当前账号的范围与内容权限带进 Agent 工具（contextvar）
│  ├─ embedding.py         # 向量化（bge 语义，失败降级哈希）
│  ├─ vector_store.py      # 向量存储（Chroma，缺依赖降级暴力扫描）
│  ├─ index_sync.py        # 索引一致性检查 + 向量空间指纹
│  ├─ ingest.py            # 文档解析分块入库
│  ├─ rag.py               # 混合检索（向量 + BM25 + RRF）
│  ├─ rerank.py            # 精排（可选，未配置 API 时自动跳过）
│  ├─ llm.py               # 模型调用封装 + 审计日志
│  ├─ service.py           # 业务链路（简报生成 / 纪要生成）
│  ├─ agent.py             # Function Calling Agent 循环
│  ├─ tools.py             # Agent 工具集（查客户/拜访/待办/知识库）
│  ├─ todos.py             # 待办解析/序列化（含完成状态）
│  ├─ theme.py             # 页面样式注入
│  ├─ asr.py               # 语音转写（云端分段 + 实时录音会话）
│  ├─ bootstrap.py         # 云端首次启动引导（演示数据 / 知识库幂等补齐）
│  ├─ demo_data.py         # 演示数据定义（seed_demo 与 bootstrap 共用）
│  ├─ prompts/             # 版本化 prompt（brief/minutes/qa）
│  ├─ ui/                  # 界面层（Streamlit）
│  │  ├─ core.py           # 会话状态、闪现提示、日期解析、就地编辑 CSS、常量
│  │  ├─ session.py        # 当前账号、数据范围、登出、编辑权限
│  │  ├─ nav.py            # 按角色给菜单 + 当前账号卡片 + 状态页脚
│  │  ├─ blocks/           # 可复用界面块：todo / visit / brief / indexing / stats / recorder（录音）
│  │  └─ pages/            # 登录 + 三角色页面 + 业务页
│  └─ api.py               # FastAPI 路由（HTTP 服务层，见下方「HTTP API」）
├─ app.py                  # Streamlit 入口（配置 + 登录拦截 + 按角色分发）
└─ scripts/
   ├─ seed_demo.py         # 造演示客户跑通链路
   ├─ reindex.py           # 重建向量索引
   ├─ rebuild_vectors.py   # 重建向量索引
   ├─ backfill_private_chunks.py # 回填客户画像 / 拜访纪要分块
   ├─ add_chunk_context.py # 给存量分块补「文档 · 章节」上下文前缀
   ├─ inspect_db.py        # 只读查看数据库内容（表清单 / 表数据 / 自定义 SQL）
   ├─ eval_retrieval.py    # 检索效果评估（Recall@5 / MRR@10 / nDCG@5）
   ├─ eval_traceability.py # 答案可溯源率（30 题，目标 ≥90%）
   ├─ eval_quality.py      # 生成质量（LLM-as-judge：忠实度 / 相关性 / 引用率）
   └─ eval_fidelity.py     # 原始记录保真度（上传 vs 显示逐字比对）
```

> 云端入口在仓库根的 `streamlit_app.py`（轻量依赖，见 [`../docs/deploy-streamlit-cloud.md`](../docs/deploy-streamlit-cloud.md)）。

## 快速上手

### 方式一：双击启动（Windows，最省事）

双击项目根目录的 **`start.bat`**，会自动检查依赖、启动服务并打开浏览器（`http://localhost:8501`）。
关闭时在黑色窗口按 `Ctrl+C`，或直接关掉窗口。

### 方式二：命令行启动

在项目根目录 `visit-copilot/` 下执行：

```bash
# 1. 安装依赖（首次运行）
python -m pip install -r requirements.txt

# 2. 配置密钥（首次运行）
# 在 visit-copilot/.env 中填入 DEEPSEEK_API_KEY（文件不存在则手动新建）

# 3. 初始化演示客户（首次运行，可重复执行）
python scripts/seed_demo.py

# 4. 资料入库（首次运行；资料改动后也要重跑）
python scripts/reindex.py

# 5. 启动界面
python -m streamlit run app.py
```

浏览器打开 `http://localhost:8501` 即可。
停止服务：在终端按 `Ctrl+C`。

### 登录与账号

首次启动会用空库自动写入下列演示账号（已有账号的库不会重复写入，也不会覆盖密码）：

| 账号 | 密码 | 姓名 | 角色 | 团队 |
|---|---|---|---|---|
| `admin` | `123456` | 王敏 | 管理人员 | 总部 · 市场部 |
| `manager` | `123456` | 李强 | 地区经理 | 华东一区 |
| `rep` | `123456` | 张伟 | 医药代表 | 华东一区（直属李强） |
| `rep2` | `123456` | 陈静 | 医药代表 | 华东一区（直属李强） |
| `rep3` | `123456` | 刘洋 | 医药代表 | 华东一区（直属李强） |

登录页有三个角色卡片，点一下自动填入账号密码。改密码、开通新账号、停用账号都在
「管理人员 → 账号管理」里操作；升级前录入的客户会自动划给默认代表 `rep`，可在
客户档案里改「归属代表」。

### 常用脚本

| 命令 | 作用 | 什么时候跑 |
|---|---|---|
| `start.bat` / `python -m streamlit run app.py` | 启动界面 | 每次使用 |
| `python scripts/seed_demo.py` | 写入 3 个演示客户和拜访记录（会清空业务数据，不动知识库；自动挂到 `rep` 名下） | 首次 / 想重置演示数据 |
| `python scripts/reindex.py` | 把 `data/docs/` 下的资料解析入库，重建检索索引 | 首次 / 更换资料后 |
| `python scripts/rebuild_vectors.py` | 只重算向量、重建向量库（不重新解析文档） | 换模型/换后端/界面提示索引不一致 |
| `python scripts/eval_retrieval.py` | 检索效果评估（BM25 / 向量 / 混合 / 混合+精排 消融对比） | 调了检索参数后，或需要量化结论 |
| `python scripts/eval_traceability.py` | 答案可溯源率（30 题，判定答案是否带已入库文档引用） | 改了问答 prompt / 检索后 |
| `python scripts/eval_quality.py --limit 8` | 生成质量（LLM-as-judge：忠实度 ≥0.7、引用率 ≥90%，不达标退出码 1） | 改了 prompt / 检索 / 结构化输出后 |
| `python scripts/eval_fidelity.py` | 原始记录保真度（上传文件 vs「显示原始记录」逐字比对） | 改了读文件逻辑后 |
| `python scripts/api_smoke.py` | HTTP 服务层冒烟（鉴权、数据隔离、错误映射，用临时数据目录） | 改了 `src/api.py` / `security.py` 后 |
| `python -m unittest discover -s tests -t . -v` | 最小回归测试（客户归属隔离、清库、asr 会话回收；用临时数据目录） | 改动 `src/db.py` / `asr.py` / `service.py` 后 |

`eval_retrieval.py` 用固定标注集（33 条，分「语义改写 / 术语 / 长句」三类，覆盖全部演示章节）输出 Recall@5、
MRR@10、nDCG@5，并给出相对 BM25 的提升幅度；`--verbose` 看逐条明细，`--json` 出机器可读结果，
`--no-rerank` 可跳过精排（省 API 调用）。

三个评测脚本的当前结果与口径见仓库根 [`README.md`](../README.md) 的「可测结果」一节；
检索消融的完整分析见 [`../docs/blog/hybrid-retrieval.md`](../docs/blog/hybrid-retrieval.md)。

### 评测接入 CI

[`.github/workflows/eval.yml`](../.github/workflows/eval.yml) 在 `src/` 或 `eval_*.py` 变更时自动执行：

1. 造演示数据 → 导入 `data/docs` → 检索评测，`--min-ndcg 0.45` 不达标则构建失败
2. 若仓库配置了 `DEEPSEEK_API_KEY` secret，再跑生成质量评测（忠实度 / 引用率不达标同样失败）
3. 结果作为 artifact 上传，质量结果同时落到 [`../product/metrics/eval-quality.json`](../product/metrics/eval-quality.json)

本地复现同样的判定：`python scripts/eval_retrieval.py --min-ndcg 0.45 --no-rerank`。

### 本地查看 tracing

默认关闭，行为与之前完全一致（`src/telemetry.py` 里的 `span()` 直接返回 None）。
需要排查「慢在哪」时再开：

```bash
pip install opentelemetry-sdk opentelemetry-exporter-otlp-proto-http

# 方式一：控制台直接打印 span
TELEMETRY_ENABLED=1 python -m streamlit run app.py

# 方式二：导出到 OTLP（Jaeger / Tempo / Langfuse 等）
TELEMETRY_ENABLED=1 OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 python -m streamlit run app.py
```

覆盖的 span：`rag.embed`、`rag.vector_recall`、`rag.bm25`、`rag.rerank`、`rerank.api`、
`llm.<module>`（含 `llm.<module>.tools`），属性带 `rag.hits`、`latency_ms`、`tokens_in/out`、`cost`。

`data/audit/*.jsonl` 仍是唯一的离线审计来源，tracing 只是在线增强，两者不互相替代。
控制台模式会把 span JSON 打到 stdout，跑 `--json` 评测时不要开。

### 接入 MCP（可选）

`src/mcp_server.py` 把 7 个领域工具（客户数、客户列表/档案、最近拜访、待办、知识库检索、
客户纪要检索）通过 MCP stdio 暴露出去，可接 Claude Code 等任意兼容客户端：

```bash
pip install "mcp>=2.0"
python -m src.mcp_server --list          # 先确认工具注册与身份
MCP_USER=rep python -m src.mcp_server    # 正式启动（stdio）
```

客户端配置：

```json
{
  "mcpServers": {
    "visit-copilot": {
      "command": "python",
      "args": ["-m", "src.mcp_server"],
      "cwd": "<仓库路径>/visit-copilot",
      "env": { "MCP_USER": "rep" }
    }
  }
}
```

数据范围沿用 `auth.scope_for()`：`MCP_USER` 是哪个账号，就只能看到那个账号的数据；
manager 身份不返回沟通内容。**身份即权限**，不要把 admin 身份挂给不可信客户端。

### 实时录音转写（拜访复盘）

医药代表在「拜访复盘」里可以把「录入方式」切到 **实时录音**：浏览器采集麦克风，
每约 4 秒切一段发往云端转写，文字边说边出现；确认后点「填入原始记录」，
再照常生成纪要。

1. 在 `.env` 里填 `ASR_API_KEY`（默认走硅基流动 SenseVoice，任何 OpenAI 兼容的
   `/audio/transcriptions` 服务都能用，改 `ASR_BASE_URL` / `ASR_MODEL` 即可）；
2. 首次使用需安装新增依赖：`python -m pip install -r requirements.txt`；
3. **重启应用**后生效（`src/*` 改动与新增依赖都不会热重载）。

音频只在内存里切段转写，**不落盘、不入库**；只有转写文字会进入「原始记录」，
再由你确认是否生成纪要。麦克风权限由浏览器弹窗询问，拒绝后需要到浏览器站点设置里重新允许。

### HTTP API（服务层）

Streamlit 之外，同一套业务逻辑也暴露为 HTTP 接口，便于脚本调用、自动化测试与后续前后端分离。
Streamlit 页面仍直接调用 `service`，两套入口共用数据与权限规则。

启动：

```bash
cd visit-copilot
python -m uvicorn src.api:app --port 8000 --reload
```

打开 `http://127.0.0.1:8000/docs` 看交互式文档。首次启动需要 `pip install -r requirements.txt`（新增 `fastapi`）。

| 方法 | 路径 | 说明 | 权限 |
|---|---|---|---|
| GET | `/health` | 健康检查 | 公开 |
| POST | `/auth/login` | 账号密码换 Bearer 令牌 | 公开 |
| GET | `/me` | 当前账号与数据范围 | 登录 |
| GET | `/customers` | 客户列表（按 `scope_for` 过滤） | 登录 |
| POST | `/customers` | 新建/更新客户并同步画像 | 代表 / 管理员 |
| GET | `/customers/{id}` | 客户详情（越权与不存在都返回 404） | 登录 |
| POST | `/visits/brief` | 生成拜访简报并保存 | 登录 |
| POST | `/visits/brief/stream` | 同上，SSE 推阶段事件 | 登录 |
| POST | `/visits/minutes` | 生成拜访纪要并写入档案 | 登录 |
| POST | `/visits/minutes/stream` | 同上，SSE 推阶段事件 | 登录 |
| GET | `/kb/search` | 混合检索（`q`、`top_k`、`customer_id`、`doc_type`） | 登录 |
| POST | `/kb/ingest` | 上传 md/txt 入库 | 管理员 |

```bash
# 1) 换令牌
curl -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"rep","password":"123456"}'

# 2) 带令牌查客户
curl http://127.0.0.1:8000/customers -H "Authorization: Bearer <token>"

# 3) 流式生成纪要（-N 关闭缓冲，看到 stage → result 事件）
curl -N -X POST http://127.0.0.1:8000/visits/minutes/stream \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"customer_id":1,"raw_text":"今天拜访张主任，重点讨论了新适应症"}'
```

说明：

- 令牌是 HMAC-SHA256 签名的 `base64url(payload).签名`，不是 JWT；有效期由 `API_TOKEN_TTL` 控制（默认 24 小时）。
- `API_SECRET_KEY` 留空时每次启动随机生成，重启后旧令牌全部失效；多进程部署或需要长期令牌时请显式配置。
- 没有配置 `DEEPSEEK_API_KEY` 时，生成类端点返回 **502**（离线降级提示），不会返回 500。
- SSE 事件：`stage`（`retrieving` / `generating`）、`result`、`error`；空闲 15 秒发一行注释帧保活。

### 常见问题

- **端口被占用**（`Port 8501 is already in use`）：换个端口启动
  `python -m streamlit run app.py --server.port 8502`
- **提示装不上依赖 / 找不到模块**：本机 `python` 和 `pip` 可能指向不同环境，一律用 `python -m pip install ...`
- **界面能开但生成内容是「未配置 API Key」**：检查 `.env` 里的 `DEEPSEEK_API_KEY` 是否填写
- **资料改了但检索结果没变**：需要重跑 `python scripts/reindex.py`

## 当前状态

已完成：基础层（配置/数据库/模型调用）、知识库（入库/混合检索）、简报与纪要两条核心链路、简报生成与增删改（生成前可选参考哪几条拜访记录）、客户列表 → 客户档案两级导航、拜访记录落档与就地编辑、待办逐条勾选完成、客户列表展示每位客户的未完成待办数、客户 CRUD 与批量导入、资料导入（并入「我的数据」）、客户画像自动入库、拜访纪要与拜访简报的人工确认入库（`customer_profile` / `visit_note` / `brief` 私有分块，按客户隔离检索）、独立智能问答页（Function Calling Agent 多轮对话 + 会话历史的新建/切换/删除）、数据库浏览页（「业务数据」按客户/拜访/简报/对话/设置分块展示、列名中文化、关联字段翻成人名；「向量库」按公共知识库/客户画像/拜访纪要分组，不暴露 doc_name/vec 等术语；「开发者视图」保留原始表与只读 SQL）、拜访复盘**实时录音转写**（WebRTC 采集 → 约 4 秒切段 → 云端转写 → 一键填入原始记录，音频不留存）、Streamlit 多角色界面、**移动端适配**（≤768px 断点：列堆叠、指标与步骤两列、客户列表卡片化、对话会话列表置顶，桌面端规则不变）。

**多角色（本版新增）**：
- 登录页（品牌左栏 + 登录卡 + 三角色快速填入），未登录不渲染任何业务页面与侧边栏；
- 账号体系：`app_user` 表存账号 / PBKDF2 加盐哈希 / 角色 / 团队 / 直属经理 / 启停 / 最近登录；
- 数据隔离：`customer.owner_id` 决定归属；代表只看自己，经理看「本人 + 名下在职代表」，管理人员不限。列表、指标、待办、问答工具、对话历史全部走同一套范围；
- 管理人员：经营总览（客户/拜访/覆盖率/待办/简报 + 30 天节奏 + 代表产出排名 + 数据资产）、拜访审阅（逐条看内容并点评）、账号管理（开通/改资料/重置密码/启停）、我的数据（按代表查看文件清单、导入资料 / 重建向量索引）、数据库；
- 地区经理：团队看板（成员进展 + 待跟进）、**拜访数量**（日期 × 代表的次数矩阵 + 按代表汇总：日均、覆盖客户、有拜访天数）、客户档案只读（只显示拜访频次，无「新增客户 / 批量导入」页签）、智能问答；**看不到沟通要点、待办原文、原始记录与纪要**；也没有「我的数据」页（问答仍会检索公共资料，只是不给他上传/入库/重建入口）；
- 医药代表：智能问答（落地页）、我的客户（列表页顶部并入原「工作台」指标与待办）、我的数据、拜访复盘——沿用角色化之前的全部功能（上传资料与重建索引已并入「我的数据」）；
- 「我的数据」（代表 / 管理人员）是文档视图，按「库」分两块：
  - **普通数据库（SQLite）**：客户档案 / 拜访记录 / 拜访简报 / 问答记录，逐条存储（原件），按「文件」排版（不用表格）；
  - **向量数据库（Chroma）**：客户画像（随档案自动入库）/ 拜访纪要 / 拜访简报 / 公共资料，切块转向量（检索副本），只列文件名与「已入库 / 未入库」，不展示分块；
  重点：普通库的记录**不会自动进向量库**。客户画像自动维护；拜访纪要与拜访简报每行都有「加入 / 移出」按钮，也支持「全部加入向量库（N 条）」批量操作，状态以 `chunk` 表为准。
  向量数据库分组末尾还有一个「导入资料到向量库」折叠块：上传 .md/.txt/.pdf/.docx 直接入库、重建全部索引（原「知识库」页的能力）。
  每类收在一个折叠块里（`st.expander`），默认收起、点开才铺内容；页内「展开后只列文件名」开关可把正文收成一行行文件清单；底部导出整包 Markdown，分组与页面一致。范围同样走 `session.scope_ids()`；地区经理的菜单里没有这一页；
  - **管理人员视图只列清单**：管理人员在「我的数据」可按代表筛选，但始终只显示文件名、类型与入库状态，不展开正文、不提供 Markdown 导出；「导入资料 / 重建索引」仍可用；
- 权限收口：经理不能新增/导入/修改/删除客户（客户档案页对经理只保留「客户列表」一个页签）、不能生成简报、不能改入库状态，也不能看拜访内容（页面与问答工具两处生效）；数据库页仅管理人员（页面内二次校验）。

已移除：内容拦截模块、「待复核」页面、原始记录改写（现为原样保存）、「拜访复盘」内的手动补录与历史记录（统一到「客户档案 → 拜访历史」）、知识库页（上传与重建索引并入「我的数据」，原文检索与智能问答重复）、「数据导出 / 备份」页（Excel 导出与数据库备份）。

待办：公共资料的删除、真实资料替换、拜访数量页的导出与周对比。

## 关键约定

- 演示内容标注 `【演示数据】`，待替换字段用 `{{占位符}}`，替换流程见 `data/docs/README.md`。
- 拜访原始记录、检索索引、审计日志全部落在本地 `data/` 目录，备份即打包该目录。
- 不写入任何真实 API 密钥。
- **数据范围只有一个来源**：`auth.scope_for(user)` → `None`（全公司）/ `[代表 id]`（本人或团队）。页面通过 `session.scope_ids()` 取，Agent 工具通过 `src/scope.py` 的 contextvar 取；不要在页面里自己写 `if role == ...` 拼过滤条件。
- **拜访记录的可见性跟着客户走**：拜访没有独立归属，客户归谁拜访就归谁。**经理只拿频次、不拿内容**：`auth.can_read_visit_content(user)` 作为唯一判定（代表 / 管理人员为 True，地区经理为 False），客户档案页据此隐藏简报与拜访正文，问答工具通过 `scope.set_can_read_content()` 拿到同一判定，`list_recent_visits` 只返回日期/方式/待办数、`search_customer_notes` 直接拒绝。新增页面时不要在页面里另写角色判断。
- **自定义 HTML 一律走 `_html()`**（`src/ui/core.py` → `st.html`）：多行 HTML 里的缩进与空行会
  被 `st.markdown` 判成「缩进代码块」，页面上直接打印 `<div style=...>` 源码。要画进某一列就传
  目标列 `_html(x, col)`，不要沿用旧的 `col.markdown(...)`，也不要让 `_html` 之后再用 `st.*` 追加
  同列内容（会跑到主区块）。`<style>` 等纯 CSS 仍用 `st.markdown` 注入。
- **分块带上下文前缀**：知识库分块入库时正文统一拼成「【文档名 · 章节】原文」，前缀同时参与向量计算和生成，让 20~60 字的短块脱离标题也能被读懂。存量分块用 `scripts/add_chunk_context.py` 补齐（幂等）。客户画像与拜访纪要正文本身已自足，不加前缀。
- **录音只留文字**：实时转写由 `src/asr.py` 的 `LiveSession` 在内存里按段切音频、直接调云端转写，**音频不落盘、不入库**；界面层 `src/ui/blocks/recorder.py` 只做麦克风采集与文本展示，转写文字要人点「填入原始记录」才进入拜访记录。
- **检索入库分两类**：客户画像随档案自动重建（改档案即重建，删客户即清理）；拜访纪要必须由人点「确认入库」才写向量库——纪要由模型从原话提炼，可能有偏差，不静默入库。**拜访原始记录不入向量库**，只留在 SQLite 供查看，向量库里只有已确认的结构化纪要。删除拜访或客户时，对应的私有分块随之删除。


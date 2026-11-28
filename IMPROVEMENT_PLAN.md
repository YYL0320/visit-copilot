# VisitCopilot 项目强化 · 分步改进清单

> **目标**：让项目在「产品方向」和「工程方向」两个方向的项目上都更有说服力，
> 同时补掉两个真实硬伤（决策账本与代码脱节、5 个核心指标全没埋点）。
>
> **用法**：从上到下逐条做，做完把 `- [ ]` 改成 `- [x]`。
> 每条都写明了「具体改哪个文件 / 改什么 / 成果句 / 工作量」，可以隔几天回来接着做。

---

## 执行顺序总览

| 阶段 | 内容 | 工作量 | 主要服务方向 | 依赖 |
|---|---|---|---|---|
| **Phase 1** | 补两个硬伤：对齐决策账本 + 指标埋点 | ~2 天 | 产品方向 | 无，可直接开始 |
| **Phase 1.5** | 展示证据：live demo + 案例 README + 技术博客 + 仓库整理 | ~2–3 天 | 产品线 + 开发 | Phase 1 |
| **Phase 2** | 技术分水岭：FastAPI 后端 + 结构化输出 | ~2.5–3.5 天 | 工程方向 | 建议先做完 Phase 1 |
| **Phase 3** | 工程化加分：可观测性 + 评测体系 | ~2–3 天 | 工程方向 | 依赖 Phase 2 的后端 |
| **Phase 4** | 可选：MCP / Docker+uv | 按需 | 开发 | 独立，随时可做 |

> 说明：Phase 1 最快、零风险、纯文档/埋点，做完「产品线」这条线的故事就闭环了。
> Phase 1.5 是本次 CEO 评审新增的「展示证据」阶段——做完它就能对外展示，不必等 Phase 2/3/4。
> Phase 2 是最大的技术分水岭（把「Streamlit 原型」变成「全栈 AI 应用」），性价比最高。

---

## Phase 1：补硬伤（先做，~2 天）

### 任务 1.1 对齐决策账本（~0.5 天，纯文档）

代码已经做了这些，但账本还停在「待做 / P2 规划」，需要补记「翻案」决策，让账本重新可信。

**改的文件**：`product/decisions/INDEX.md`、`product/roadmap/roadmap.md`、`product/README.md`

**具体步骤**：

1. 在 `product/decisions/INDEX.md` 追加三条决策（编号接在 D-012 之后）：

   - **D-013 语义向量 + 向量库升级（翻案 D-007 / ADR-001）**
     - 决定：哈希向量 + SQLite 存 JSON 升级为 bge-small-zh 语义向量 + ChromaDB（带 auto 探测、哈希/暴力回退）。
     - 为什么：哈希向量无语义理解，同义词/口语化查询命中率有限，检索质量是产品核心竞争力天花板；接口已在 MVP 预留（`embed()` 统一入口、`rag.py` 检索层抽象），升级是平滑替换。
     - 被否方案：继续沿用哈希向量（检索质量天花板不突破）。
     - 翻案条件：D-007 原定「数据量上万再升级」，本次是**提前升级**（未到数据量红线），需如实记录。

   - **D-014 实时录音转写落地（翻案 roadmap「ASR 为 P2 规划」）**
     - 决定：拜访复盘接入实时录音转写（WebRTC 采音 → 约 4 秒切段 → 云端 SenseVoice 转写 → 文字填入原始记录，音频不落盘不入库）。
     - 为什么：拜访后补记录是代表最大摩擦点之一，语音转文字能显著降低录入成本。
     - 被否方案：手动粘贴/上传（录入成本高）。
     - 翻案条件：若云端 ASR 成本/延迟不可接受，评估本地 Whisper。

   - **D-015 多角色团队视图落地（翻案 FR-08「P2 规划」）**
     - 决定：从「单兵代表」扩展为三角色（管理员 / 地区经理 / 医药代表），按 `customer.owner_id` 做数据隔离，经理只拿拜访频次、不拿沟通内容。
     - 为什么：单兵是冷启动切口，团队视图是「个人工具 → 组织可用」的自然一步，且不影响「本地运行、零部署」定位（仍是单机多账号）。
     - 被否方案：继续只做单兵（放弃团队场景）；上云端多人协作（违背本地定位，留待 FastAPI 阶段）。
     - 翻案条件：若要真正的云端多人协作，需引入后端服务（`api.py` 已预留）。

2. 更新 `product/roadmap/roadmap.md`：
   - 「一、已完成」补上：语义向量(bge)+ChromaDB+rerank、实时录音转写(ASR)、多角色+数据隔离、智能问答 Function Calling Agent、数据库浏览页、「我的数据」页。
   - 「二、近期」里的「语义向量升级 + 重排序」标记为已完成并移走。
   - 「四、长期」里的「ASR」「团队视图」移入已完成。

3. 更新 `product/README.md`「当前状态」：从「已实现 MVP」改为「已实现 MVP + 多项超 MVP 能力（详见 roadmap）」。

**成果句**：维护产品决策账本（15 条 ADR），每条含「被否方案 + 翻案条件」，实现产品决策全程可追溯。

**工作量**：0.5 天。

---

### 任务 1.2 指标埋点（~1–2 天）

PRD 定了 5 个指标（北极星 + 4 个护栏/采纳），但 `metrics/tracking-spec.md` 自己写明全是「未埋点/半自动」。按它已列好的清单落地。

**改的文件**：`src/llm.py`、`src/db.py`、`scripts/`（新增）、`src/ui/pages/home.py`

**具体步骤**：

1. **时延指标**（`src/llm.py`）：在 `_audit` 里补 `start_ts` 和 `latency_ms` 字段，从调用开始到返回记录耗时。
2. **采纳率指标**（`src/db.py` + 界面层）：`brief`/`visit` 表加 `edited` 布尔字段，用户点「保存修改」时置 true。
3. **北极星（省时）指标**（`src/db.py`）：新增「按周聚合」的简报/纪要生成计数，套 tracking-spec 里的省时基准（简报 45min、纪要 17min）算出周省时。
4. **溯源率指标**（新增 `scripts/eval_traceability.py` 或扩展 `eval_retrieval.py`）：建 30 题测试集，自动判定答案是否带 `[文档名+位置]` 引用，输出溯源率。
5. **保真度指标**（新增 `scripts/`）：上传文件 vs「显示原始记录」逐字比对脚本。
6. **首页指标看板**（`src/ui/pages/home.py`）：把上面 5 个指标实时展示出来，替代现在 4 个静态 metric。

**成果句**：建立北极星（人均周省时）+ 护栏（溯源率 ≥90%）等 5 项指标的自动化采集与看板，实现「用数据说话」。

**工作量**：1–2 天。

---

## Phase 1.5：展示证据（本次新增，~2–3 天）

> 案例里的「数字」来自 Phase 1 的指标埋点，所以放在 Phase 1 之后。**做完这一步就能对外展示**，不必等 Phase 2/3/4。

### 任务 1.5.1 公开 live demo（~0.5 天）

把应用部署到公开可访问的地址（Streamlit Cloud / Hugging Face Spaces），访客点开即试。

**改的文件**：部署配置（`requirements.txt`、secrets/环境变量）、`README.md` 加 demo 链接。

**成果句**：将应用部署为公开 live demo，访客无需本地环境即可试用。

### 任务 1.5.2 案例式 README 重写（~0.5 天）

把 README 从「功能列表」改成「问题 → 方案 → 数字」的案例故事，用 Phase 1 的真实指标数字。

**改的文件**：`visit-copilot/README.md`。

**成果句**：用「问题 → 方案 → 可测结果」讲清项目价值，而非功能罗列。

### 任务 1.5.3 技术博客一篇（~0.5–1 天）

写「如何用混合检索（向量 + BM25 + RRF + rerank）把召回从 X 提到 Y」，发博客/公众号/掘金。

**成果句**：对外输出技术文章，展示「既能做也能讲清楚」。

### 任务 1.5.4 GitHub 仓库整理（~0.5 天）

补 badges、规范 commit message、加 LICENSE、清理 `__pycache__` 等。

**改的文件**：`visit-copilot/.gitignore`、`LICENSE`、README badges。

**成果句**：维护规范、专业的仓库第一印象。

**工作量**：2–3 天。

---

## Phase 2：技术分水岭（偏开发，~2.5–3.5 天）

### 任务 2.1 FastAPI 后端 + 前后端分离（~2–3 天）

把 `src/api.py`（当前是占位 TODO）补成真服务层，Streamlit 降级为纯前端。这是从「原型」到「应用」最大的分水岭。

**改的文件**：`src/api.py`、`src/service.py`、新增 `src/schemas.py`

**具体步骤**：

1. 新增 `src/schemas.py`：用 Pydantic v2 定义所有请求/响应模型（Customer、Visit、Brief、Minutes、KBSearchQuery/Result 等）。
2. 实现 `src/api.py` 的端点（复用 `src/service.py` 已有业务逻辑，不要重写）：
   - `POST /customers`、`GET /customers/{id}`、`GET /customers`
   - `POST /visits/brief`、`POST /visits/minutes`
   - `POST /kb/ingest`、`GET /kb/search`
3. 生成类端点用 **SSE 流式输出**（`StreamingResponse` + `text/event-stream`），这是现代 AI 应用的标配。
4. 加全局鉴权依赖（复用 `src/auth.py` 的 `scope_for`，通过 `src/scope.py` 的 contextvar 传递数据范围）。
5. 启动命令写进 README：`uvicorn src.api:app --reload`。

**成果句**：将 Streamlit 原型重构为 FastAPI 服务层 + 前后端分离，支持 SSE 流式生成与基于角色的数据隔离。

**工作量**：2–3 天。

---

### 任务 2.2 结构化输出（~0.5 天）

用 Pydantic + JSON Schema（function calling 的 `response_format`）替代 prompt 内嵌「请输出 JSON」，消除解析失败。

**改的文件**：`src/llm.py`、`src/service.py`、`src/prompts/`（brief.py、minutes.py）

**具体步骤**：

1. 在 `src/schemas.py` 定义 Brief、Minutes、Todo 的 Pydantic 模型（对应现有 prompt 里的 JSON 结构）。
2. `src/llm.py` 调用时传 `response_format={"type": "json_schema", "json_schema": {...}}`（DeepSeek/GLM 的 OpenAI 兼容协议都支持）。
3. 把 `src/prompts/brief.py`、`minutes.py` 里「请输出 JSON」的约束文字删掉，改由 schema 保证。
4. 解析失败时落一条结构化错误日志（而非静默返回空）。

**成果句**：用 Pydantic/JSON Schema 约束 LLM 结构化输出，替代 prompt 内嵌 JSON，降低解析失败率。

**工作量**：0.5 天。

---

## Phase 3：工程化加分（偏开发，~2–3 天）

### 任务 3.1 LLM 可观测性（~1 天）

在现有审计日志（`data/audit/*.jsonl`）基础上升级为分布式 tracing。

**改的文件**：`src/llm.py`、`src/rag.py`、`src/rerank.py`、新增 `src/telemetry.py`

**具体步骤**：

1. 引入 OpenTelemetry（`opentelemetry-api`、`opentelemetry-sdk`，或用 Langfuse SDK）。
2. 对每次 LLM 调用、向量检索、BM25、rerank 各包一个 span，记录 `latency_ms`、`token`、`model`、`cost`。
3. 保留原有 `data/audit/*.jsonl` 落盘（离线可查），tracing 作为可选的在线增强（无服务时静默降级，不破坏「本地运行」）。
4. README 补一节「如何本地查看 tracing」。

**成果句**：基于 OpenTelemetry 打通 LLM/检索/精排全链路 tracing，成本与延迟可审计。

**工作量**：1 天。

---

### 任务 3.2 评测工程化（~1–2 天）

把已有的 `scripts/eval_retrieval.py` 扩成「检索 + 生成」双评测，接进 CI。

**改的文件**：`scripts/eval_retrieval.py`、新增 `scripts/eval_quality.py`

**具体步骤**：

1. 保留现有检索指标（Recall@5 / MRR@10 / nDCG@5）。
2. 新增 `scripts/eval_quality.py`：LLM-as-judge（RAGAS 式）评测生成质量，维度 = 忠实度（faithfulness，不瞎编）、答案相关性（answer relevance）、溯源率（是否带引用）。
3. 把两个脚本接进一个简单的 CI（GitHub Actions）：改到检索/生成相关代码时自动跑评测，输出数值 + 前后对比。
4. 评测结果写进 `product/metrics/`（或 `data/`），形成「每次改动都有量化结论」的闭环。

**成果句**：搭建 RAG 评测体系（Recall@5 / MRR@10 / nDCG@5 + LLM-as-judge 忠实度/相关性/溯源率），接入 CI 实现 eval-driven 迭代。

**工作量**：1–2 天。

---

## Phase 4：可选（按需做）

### 任务 4.1 MCP server（~1 天）

把 `src/tools.py` 的工具集暴露成 MCP server，接给 Claude Code / 其他 agent 用。

**成果句**：将领域工具集封装为 MCP server，可被任意兼容 agent 调用。

> 这是「最新」信号，但和当前单机场景耦合度一般，放最后做。

### 任务 4.2 Docker + uv（~0.5 天）

- `uv` 替换 pip 管理依赖（生成 `uv.lock`）。
- 写 `Dockerfile` + `docker-compose.yml`，让项目可一键容器化部署。

**成果句**：用 uv 锁定依赖、Docker 容器化，实现可复现部署。

---

## 明确不做（避免过度设计，容易经不起追问）

| 不做的事 | 为什么不 |
|---|---|
| GraphRAG | 知识库才千级 chunk，硬上会被问「你为什么需要知识图谱」，答不上反而扣分 |
| 多智能体框架（LangGraph 等） | 现有 Function Calling Agent + 权限隔离已够讲；多智能体是另一个量级的复杂度 |
| 换掉 Streamlit 上 React/Next.js | 投入大、收益薄；FastAPI + SSE 已经能把「全栈」故事讲完整 |

> 原则：**最有说服力的永远是「我用 X 解决了 Y，测出来 Z」**，不是「我贴了 X 的名字」。
> 每一个新技术点都要能回答「为什么用它」。

---

## 完成后的成果句汇总（可直接摘抄）

**产品（产品线 方向）**

- 维护产品决策账本（15 条 ADR），每条含「被否方案 + 翻案条件」，产品决策全程可追溯。
- 建立北极星（人均周省时）+ 护栏（溯源率 ≥90%）等 5 项指标的自动化采集与看板。
- 部署公开 live demo + 案例式 README，让访客点开即懂、即试、即信。
- 产出 PRD、竞品分析、机会点清单、路线图等完整 pm-workflow 产品资产。

**技术（工程方向方向）**

- 独立设计实现混合检索 RAG（向量 + BM25 + RRF + rerank），答案可溯源。
- 将 Streamlit 原型重构为 FastAPI 服务层 + 前后端分离，支持 SSE 流式生成。
- 用 Pydantic/JSON Schema 约束 LLM 结构化输出，降低解析失败率。
- 基于 OpenTelemetry 打通 LLM/检索/精排全链路 tracing，成本与延迟可审计。
- 搭建 RAG 评测体系（Recall@5 / MRR@10 / nDCG@5 + LLM-as-judge），接入 CI 实现 eval-driven 迭代。

---

## 进度跟踪

- [x] Phase 1.1 对齐决策账本
- [x] Phase 1.2 指标埋点
- [ ] Phase 1.5 展示证据（demo + 案例 README + 技术博客 + 仓库整理）
  - [ ] 1.5.1 公开 live demo —— 代码与部署文档已就绪（`streamlit_app.py`、`src/bootstrap.py`、
        `docs/deploy-streamlit-cloud.md`），等 Streamlit Cloud 授权部署后回填链接
  - [x] 1.5.2 案例式 README（根 README + visit-copilot README，含真实指标与截图）
  - [x] 1.5.3 技术博客（`docs/blog/hybrid-retrieval.md`，消融数据来自 `eval_retrieval.py`）
  - [x] 1.5.4 仓库整理（LICENSE、badges、根 README、忽略 secrets、新增截图）
- [x] Phase 2.1 FastAPI 后端 + 前后端分离
  - 说明：服务层已完成（`src/api.py`、`src/schemas.py`、`src/security.py`，Token 鉴权 + 角色隔离 + SSE 阶段事件 +
    `scripts/api_smoke.py`）；**Streamlit 仍直调 service**，前后端分离留到需要时再做
- [x] Phase 2.2 结构化输出
  - 说明：`schemas.py` 新增 `BriefOut` / `MinutesOut` / `TodoItem`，`json_call(..., schema=)` 走 `json_schema`
    并在返回后做 Pydantic 校验；prompt 里手写的 JSON 骨架已删除。实测 DeepSeek 报 400
    「This response_format type is unavailable」，已实现**一次性降级**（本进程内改用 json_object + schema 提示），
    降级后字段校验仍然生效
- [x] Phase 3.1 LLM 可观测性
  - 说明：新增 `src/telemetry.py`（OpenTelemetry，默认无操作、未装依赖不报错）；
    `llm.chat / chat_with_tools / json_call`、`rag` 的 embed/向量/BM25/rerank、`rerank.api` 均已埋 span，
    记录 `latency_ms / tokens / cost / hits`。控制台与 OTLP 两种导出，审计日志保持不变
- [x] Phase 3.2 评测工程化
  - 说明：新增 `scripts/eval_quality.py`（LLM-as-judge：忠实度 / 相关性 / 引用率，低于门槛退出码 1）；
    `eval_retrieval.py` 增加 `--min-ndcg` 门槛；`.github/workflows/eval.yml` 串起
    seed → 导入资料 → 检索评测 → 质量评测（有 secret 才跑）→ artifact；
    质量结果落 `product/metrics/eval-quality.json`
- [x] Phase 4.1 MCP server（可选）
  - 说明：`src/mcp_server.py` 通过 stdio 暴露 7 个领域工具，复用 `tools.py` 与
    `auth.scope_for()`，身份由 `MCP_USER` 决定；已用 MCP 客户端端到端验证（列工具 + 调用 + 检索）
- [ ] Phase 4.2 Docker + uv（可选）

**已搁置（记入 backlog，按需再做）**：demo 视频（依赖 live demo 完成）、双语 README（依赖岗位目标）。

# VisitCopilot · 智能拜访系统

> 给医药代表的拜访 Copilot：**拜访前 5 分钟出简报，拜访后 3 分钟出纪要**，
> 记录自动归入客户档案，知识问答的每条答案都能追溯回原文。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-App-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![RAG](https://img.shields.io/badge/RAG-Hybrid%20Retrieval-6f42c1)](docs/blog/hybrid-retrieval.md)

<!-- 部署完成后把下面这行替换成真实链接 -->
> **Live demo**：部署中（步骤见 [`docs/deploy-streamlit-cloud.md`](docs/deploy-streamlit-cloud.md)）。
> 部署后把链接填在这里，例如：<https://your-app.streamlit.app>

---

## 为什么做

医药代表的日常工作有两个反复出现的摩擦点：

1. **拜访前没时间准备**：要在几分钟内回忆上次聊了什么、客户关心什么、该带什么资料；
2. **拜访后不想写记录**：补纪要、填待办、归档客户，往往拖到晚上，信息已经失真。

市面上的 CRM 解决的是「管理者要看数据」，而不是「代表当下要少花时间」。
这个项目从**单兵代表的真实工作流**切入，先把「准备—记录—复盘」这条链路做顺，
再自然扩展到团队视图。

## 做了什么

一个可本地运行、零部署的多角色应用：

- **拜访简报**：聚合客户画像 + 历史拜访 + 待办，生成一页可执行的准备清单；
- **拜访复盘**：粘贴文字或实时录音转写 → 生成结构化纪要（沟通要点 / 待办 / 下一步）；
- **客户档案**：客户 CRUD、批量导入、拜访历史、就地编辑、待办逐条勾选；
- **智能问答**：Function Calling Agent 调客户库与知识库，答案带 `文档名 · 章节` 出处；
- **知识库**：上传即入库，混合检索（BM25 + 向量 + RRF，可选 rerank）；
- **三角色与数据隔离**：管理员看全局、地区经理看团队频次（不看沟通内容）、代表只看自己；
- **移动端可用**：≤768px 自适应，客户列表 / 团队看板 / 拜访数量卡片化，手机上也能看数与录入，桌面端布局不变；
- **全程留痕**：模型调用审计、决策账本、指标看板。

## 界面

| 登录与角色 | 我的客户（顶部工作台） |
|---|---|
| ![登录页](docs/images/01-login.png) | ![我的客户](docs/images/02-home-rep.png) |

| 可溯源问答（答案带 `出处：《文档》· 章节`） | 管理视角经营总览 |
|---|---|
| ![智能问答](docs/images/03-chat.png) | ![经营总览](docs/images/05-admin-overview.png) |

> 截图来自本机完整依赖版本（bge + Chroma + rerank），公开 demo 的检索组件略有降级，
> 详见 [`docs/deploy-streamlit-cloud.md`](docs/deploy-streamlit-cloud.md)。

## 可测结果

> 口径见 [`product/metrics/tracking-spec.md`](product/metrics/tracking-spec.md)，
> 复现命令见各条目。数字均为本机真实运行结果，不是估算。

| 指标 | 结果 | 说明 |
|---|---|---|
| 检索 Recall@5 | **80.3% → 84.8% → 90.9%** | BM25 → 混合 → 混合+精排；33 条标注集覆盖全部章节，`visit-copilot/scripts/eval_retrieval.py` |
| 口语化改写 Recall@5 | **76.9% → 84.6% → 100%** | 语义向量 + 精排带来的增益 |
| 答案可溯源率 | **96.7%（29/30）** | 30 题固定问答集，答案须出现已入库文档名；`visit-copilot/scripts/eval_traceability.py` |
| 原始记录保真度 | **100%（2/2）** | 上传内容 vs「显示原始记录」逐字比对；`visit-copilot/scripts/eval_fidelity.py` |
| 问答时延 | **P95 2.1s / 平均 1.24s** | 审计日志 n=79；`visit-copilot/src/llm.py` 的 `start_ts` + `latency_ms` |
| 周省时（演示数据） | **9.3 小时** | 2026-11-16 当周：9 份简报 × 45min + 9 份纪要 × 17min，基准来自 PRD 假设 |
| 简报/纪要采纳率 | 已埋点，演示数据 0% | `edited` 字段在用户「保存修改」时置位，演示数据未被编辑 |

一个被更大样本推翻的结论：最初 18 条标注上，**hybrid + rerank（91.7%）并未超过 hybrid（94.4%）**，
据此把 rerank 默认关闭。标注集扩到 33 条、覆盖全部章节后，精排的收益反而清晰了——
Recall@5 从 84.8% 提升到 **90.9%**，nDCG@5 相对 BM25 的增益从 +11.5% 变为 **+20.7%**。
结论：18 条小样本不足以给 rerank 定性。它仍默认关闭（多一次 API 调用、增加时延），需要时显式开启。

## 架构

```mermaid
flowchart TB
    U["用户<br/>医药代表 / 地区经理 / 管理人员"]
    U --> IN["统一入口<br/>Streamlit 页面 · FastAPI · MCP<br/>同一套业务，按角色控制可见范围"]

    IN --> B1["拜访前<br/>客户档案 + 历史拜访 + 待办<br/>→ 一页拜访简报"]
    IN --> B2["拜访后<br/>录音自动转写或粘贴文字<br/>→ 结构化纪要，待办写回档案"]
    IN --> B3["随时提问<br/>查客户 / 拜访 / 待办 + 查知识库<br/>→ 带出处的回答"]
    IN --> B4["我的数据<br/>上传资料 → 解析分块 → 入库"]
    IN --> B5["管理视角<br/>经营总览 / 团队拜访数量<br/>只看数量，不看沟通内容"]

    B1 <-->|读写| DB[("SQLite<br/>业务数据与分块<br/>唯一真相源")]
    B2 -->|写纪要 / 待办| DB
    B4 -->|写入分块| DB
    B4 -->|写入向量| VS[("Chroma<br/>向量索引<br/>可整库重建")]

    DB -->|读取客户 / 拜访 / 待办| B3
    DB -->|读取统计| B5

    B1 --> RAG["混合检索<br/>关键词 + 语义 + 重排"]
    B3 --> RAG
    DB -->|取分块| RAG
    VS -->|向量召回| RAG
    RAG -->|命中资料| LLM["DeepSeek 大模型<br/>理解问题、生成内容"]

    B1 --> LLM
    B2 --> LLM
    B3 --> LLM

    LLM --> O1["交付给用户<br/>拜访简报 · 结构化纪要 · 带出处的回答"]
    B5 --> O2["交付给用户<br/>经营总览 · 团队看板"]
    B4 --> O3["交付给用户<br/>入库状态 / 文件清单"]
```

一句话：用户在页面或接口里提出需求，系统先从 SQLite 取客户、拜访、待办等业务数据，需要资料时再用混合检索从知识库找相关分块，一起交给 DeepSeek 生成；最后返回给用户的是 **拜访简报、结构化纪要、带「文档名 · 章节」出处的回答**，以及管理看板和资料入库状态。

数据层是双向的：SQLite 既接收写入（客户、拜访、待办、纪要、分块），也向上提供读取；Chroma 只存向量，供混合检索召回。所以箭头既有进入数据库的写入，也有从数据库出来、流向问答和看板的读取。

关键设计：

- **入口收敛、权限单源**：Streamlit 页面、FastAPI 接口、MCP 工具共用 `service` / `tools`，数据范围统一由 `auth.scope_for()` 决定，避免多处各写一套权限；
- **检索可降级**：没有 chromadb 用暴力扫描，没有 bge 用哈希向量，没有 rerank key 自动跳过；
- **答案可溯源**：分块统一带「文档 · 章节」前缀，引用格式固定，评测脚本可自动判定；
- **决策可追溯**：15 条产品决策（含被否方案与翻案条件）见 [`product/decisions/INDEX.md`](product/decisions/INDEX.md)。

## 仓库导览

```
.
├─ visit-copilot/          # 应用代码（Streamlit + SQLite + RAG）
├─ product/                # 产品管理账本（洞察 → 决策 → 表达 → 验证）
│  ├─ discovery/           # 竞品分析、用户画像、机会点
│  ├─ decisions/           # 决策账本 D-001 ~ D-015 + ADR
│  ├─ prd/                 # PRD（按版本归档）
│  ├─ roadmap/             # 路线图与优先级
│  └─ metrics/             # 指标口径词典（唯一口径来源）
├─ docs/
│  ├─ blog/                # 技术文章
│  └─ deploy-streamlit-cloud.md
├─ streamlit_app.py        # 云端轻量入口
└─ IMPROVEMENT_PLAN.md     # 项目改进路线与进度
```

- 想直接看代码：从 [`visit-copilot/src/service.py`](visit-copilot/src/service.py) 与
  [`visit-copilot/src/rag.py`](visit-copilot/src/rag.py) 开始；
- 想了解产品思考：从 [`product/decisions/INDEX.md`](product/decisions/INDEX.md) 开始；
- 想复现指标：见 [`visit-copilot/README.md`](visit-copilot/README.md) 的「评测接入 CI」与「常用脚本」两节。

## 快速开始（本地）

```bash
cd visit-copilot
python -m pip install -r requirements.txt   # 完整依赖（bge + Chroma + 录音）
# 在 .env 中填入 DEEPSEEK_API_KEY
python scripts/seed_demo.py                 # 演示客户与拜访
python scripts/reindex.py                   # 演示资料入库
python -m streamlit run app.py              # http://localhost:8501
```

演示账号：`admin`（管理人员）、`manager`（地区经理）、`rep` / `rep2` / `rep3`（医药代表），
密码均为 `123456`。首次启动空库时自动写入，详见 [`visit-copilot/README.md`](visit-copilot/README.md#登录与账号)。
Windows 也可直接双击 `visit-copilot/start.bat`。

## 技术文章

- [混合检索实战：BM25 + 向量 + RRF，18 条标注集上的消融与一次「失败」的精排（含 33 条后的结论修正）](docs/blog/hybrid-retrieval.md)

## 说明

- 演示数据均为虚构；产品不内置任何药品知识，上传什么资料就基于什么资料工作；
- 原始拜访记录、向量索引、审计日志都落在本地 `data/`，备份即打包该目录；
- 仓库不含任何真实 API Key。

## License

[MIT](LICENSE) © 2026 yyl

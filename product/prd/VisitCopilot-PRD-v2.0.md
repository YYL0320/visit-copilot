# VisitCopilot（智能拜访工作台）— 产品需求文档（PRD）

> 本文件按 `product/规范文档/AI-PRD-Framework-v0.1.md`（AIPF v0.1）的 1–17 章结构编写。
> 框架里的「反例 / 完成判据」不复制进正文；自查结果见第 18 章。

| 项 | 值 |
|---|---|
| 文档名 | VisitCopilot — 产品需求文档（PRD） |
| 版本 | v2.0 |
| 状态 | 生产（单机内部可用，未规模化） |
| 负责人 | 产品负责人 |
| 创建日期 | 2026-11-29 |
| 最后更新 | 2026-11-29 |
| 下次审查 | 2026-12-29 |
| 关联文档 | [决策账本](../decisions/INDEX.md) ｜ [路线图](../roadmap/roadmap.md) ｜ [指标口径](../metrics/tracking-spec.md) ｜ 代码 `visit-copilot/` ｜ 旧版 PRD [`product/prd/v1.0/PRD.md`](v1.0/PRD.md) (v1.0 归档) |

> 写作规则落地说明：
> 1. **单一权威源**：模块状态只在第 4 章；指标口径以 `product/metrics/tracking-spec.md` 为准，本文只引用。
> 2. **区分需求与实现**：标注「需求」的是必须做到；标注「现状」的是代码今天的真实状态。两者不一致处一律进第 16.3 缺口清单。
> 3. **数字带证据**：所有数字后附 `文件:行`，证据索引见 17.4。

---

## 1. 产品定义与问题陈述

### 1.1 一句话定义

> **VisitCopilot** 是面向**医药代表（及地区经理、管理人员）**的**本地化智能拜访工作台**，通过**「客户私有档案 + 可插拔知识库 + 混合检索 + Function Calling Agent」**完成**拜访前简报、拜访后纪要、可溯源问答**。

### 1.2 问题陈述

| 项 | 内容 |
|---|---|
| 谁 | 医药代表（单兵管理自己的医生客户）；次要：地区经理（团队执行审阅）、管理人员（全公司资产与账号） |
| 什么场景 | 每次拜访的「准备—沟通—复盘」三段；以及日常「这家客户聊过什么 / 资料怎么说」的问答 |
| 什么痛点 | ① 拜访前翻历史记录、查资料，准备耗时 **30–60 分钟**；② 拜访后补纪要 **15–20 分钟**；③ 历史记录分散、口径不统一，换人即断上下文 |
| 现在多贵 | 按每天 3 次拜访估算，单代表每周约 **7.5–15 小时**耗在准备与复盘上（30–60min + 15–20min 的中位数 × 次数）；资料口径不一致导致的错误表述无法量化，但属于合规风险 |
| 证据 | [user-personas.md:11-12](../discovery/user-personas.md#L11-L12)；旧版 PRD 1.1 同口径 |

### 1.3 现状替代

- **手工方式**：翻微信聊天记录、Excel/笔记、上一次的拜访记录，再凭记忆组织话术；最痛的一步是**「找上次聊到哪、有什么遗留问题」**。
- **现有 CRM**：录入导向，不解决「准备材料」与「把口述变成结构化纪要」；且多数要求在线、按席位付费。
- **通用大模型**：能写纪要，但不知道这家客户的上下文，也无法引用公司资料；编造内容不可回指。
- 结论：缺的不是「会写字的模型」，而是**「客户上下文 + 公司资料 + 可溯源」三者的组合**。

### 1.4 差异化假设

| 假设 | 依据 | 可被证伪的信号 |
|---|---|---|
| 客户级向量隔离能显著提升检索相关性 | `chunk.customer_id` 私有分块 + 公共分块融合，检索只在该客户范围内（[rag.py:249-268](../../visit-copilot/src/rag.py#L249-L268)） | 若跨客户信息对准备更有用，隔离反而降质 |
| 「可溯源」是信任前提，不是加分项 | 知识问答强制带出处，实测溯源率 96.7%（29/30，[eval_traceability.log:36](../../visit-copilot/data/eval_traceability.log#L36)） | 用户不看引用、只读结论 |
| 本地优先（SQLite + 本地 embedding）能过采购/隐私关 | 数据全在 `data/`，无需云数据库（[config.py:96-110](../../visit-copilot/src/config.py#L96-L110)） | 用户要求多人云端协作（已由三角色部分替代，见 D-015） |
| 组织内「经理不看沟通内容」能降低推广阻力 | 两级可见性在页面与 Agent 工具同时生效（[auth.py:125-132](../../visit-copilot/src/auth.py#L125-L132)） | 经理要求看原文才能管理 |

### 1.5 非目标

- **不服务患者端与医生端**：不输出任何面向患者/医生的诊疗建议或推荐（反画像，[user-personas.md:28-32](../discovery/user-personas.md#L28-L32)）。
- **不做生成内容的事前拦截与审查**：合规责任由使用者承担（D-002，[INDEX.md:17-21](../decisions/INDEX.md#L17-L21)）。
- **不对原始记录做脱敏/改写**：原样入库、原样交模型、原样呈现（D-003，[INDEX.md:23-27](../decisions/INDEX.md#L23-L27)）。
- **不内置药品知识**：知识库可插拔，换资料不改代码（D-001）。
- **不做处方行为画像/评分，不替代 CRM，不做自动外呼与群发**。
- **不做医生联网搜索/画像**：代码已整体删除并回归纯离线（D-006 / D-011 最终放弃，[INDEX.md:41-59](../decisions/INDEX.md#L41-L59)）。

### 完成判据自检

- 60 秒复述：✅ 见 1.1。
- 问题量级可验证：✅ 30–60min / 15–20min 来自画像文档。
- 非目标能挡住真实需求：✅ 至少挡住「内容审查」「脱敏」「内置药品知识」「联网医生画像」四个已讨论过的需求。

---

## 2. 核心红线

| # | 红线 | 为什么不可妥协 | 执行机制 | 违反后的动作 | 验证方式 |
|---|---|---|---|---|---|
| **R1** | 代表只能看到自己名下客户与记录；经理只能看到本团队；管理员看全公司 | 跨代表泄漏客户与拜访内容是产品级事故，且不可撤回 | 服务端按 `auth.scope_for()` 现算范围，查询层带 `owner_ids`；API 越权与不存在统一返回 404，不泄露存在性（[auth.py:102-117](../../visit-copilot/src/auth.py#L102-L117)、[api.py:127-132](../../visit-copilot/src/api.py#L127-L132)） | 拒绝（403/404）；记录审计；不降级放行 | `scripts/api_smoke.py` 越权用例（rep2 访问 rep 客户 = 404、经理建客户 = 403，[api_smoke.py:81-97](../../visit-copilot/scripts/api_smoke.py#L81-L97)） |
| **R2** | 地区经理不得读取拜访沟通内容（要点、待办原文、原始记录、纪要、简报） | 经理是执行审阅视角，不是内容审阅者；越界会破坏代表信任 | `can_read_visit_content()` 只放行 rep/admin；页面文案与 Agent 工具两处同时生效（[auth.py:125-132](../../visit-copilot/src/auth.py#L125-L132)、[tools.py:109-126](../../visit-copilot/src/tools.py#L109-L126)、[tools.py:188-196](../../visit-copilot/src/tools.py#L188-L196)） | 返回频次级数据 + 明确说明「无权查看内容」 | 工具分支代码路径；**缺口：无自动化用例**（G-02） |
| **R3** | 模型生成的纪要/简报不得自动进入向量库 | 模型产物可能有偏差，自动入库会把「推断」变成「可检索的事实」 | `generate_minutes()` 不写分块且返回 `indexed: False`；入库只由用户点「确认入库」触发（[service.py:114-123](../../visit-copilot/src/service.py#L114-L123)、[service.py:131-141](../../visit-copilot/src/service.py#L131-L141)） | 保持未入库，界面显示「未入库」并提供显式按钮 | 代码路径断言（`is_visit_indexed()` 默认 False）；无自动化用例 |
| **R4** | 原始记录不得被改写；界面「显示原始记录」必须与输入逐字一致 | 记录是复盘与合规的唯一凭据，一旦改写无法还原 | 原样写入 `visit.raw_text`；不做脱敏/替换；保真度脚本以严格解码对比（[eval_fidelity.py:30-63](../../visit-copilot/scripts/eval_fidelity.py#L30-L63)） | 保真度 <100% 时脚本退出码 1，禁止发布 | `python scripts/eval_fidelity.py --dir data/samples`；**未接入 CI**（G-01） |
| **R5** | 模型不可用时不得伪造结果 | 无 Key / 超时 / 限流时「假装成功」会污染数据 | 无 Key 返回离线提示不落库；`json_call` 失败返回 `{"error"}`，`generate_*` 直接返回 error 不写表（[llm.py:28](../../visit-copilot/src/llm.py#L28)、[llm.py:238-240](../../visit-copilot/src/llm.py#L238-L240)、[service.py:48-49](../../visit-copilot/src/service.py#L48-L49)） | 明确报错并提示下一步（检查 Key / 重试 / 调大超时） | 离线跑通用例（无 Key 启动）；无自动化用例 |

> 已删减：早期设想的「内容合规拦截」不是红线——产品明确不做事前拦截（D-002），保留会与定位冲突。

---

## 3. 北极星指标

### 3.1 NSM 定义

| 项 | 内容 |
|---|---|
| 指标名 | **每人每周节省小时数**（Hours Saved per Rep per Week） |
| 一句话定义 | 单个代表因使用本产品，在拜访准备与复盘上相对人工基线少花的时间，按自然周平均 |
| 计数口径 | `(周内简报生成数 × 45min + 周内纪要生成数 × 17min) / 60`，再对活跃代表取平均；同一客户同一天多次生成不去重（每次都是真实准备/复盘）；以 `created_at` 的自然周归属 |
| 数据来源 | `brief` / `visit` 表 `created_at`；成本与耗时可从 `data/audit/*.jsonl` 佐证 |
| 当前值 / 目标值 | 当前：**未采集（❌）**；种子期目标 ≥ 5 小时；推广期 / 规模期目标待有基线后重设 |
| 证据 | 口径见 [tracking-spec.md:10](../metrics/tracking-spec.md#L10) 与 [tracking-spec.md:18-21](../metrics/tracking-spec.md#L18-L21)；45/17 分钟取 30–60 与 15–20 的中位数（假设，非实测） |

### 3.2 候选排除

| 候选指标 | 为什么不是它 | 选它会导致什么错误行为 |
|---|---|---|
| 周活跃代表数 | 衡量「用不用」，不衡量「省没省」；可以靠推送刷高 | 强推提醒、打扰拜访节奏 |
| 生成次数（简报+纪要） | 与 NSM 同向但可刷；不区分有用与废稿 | 诱导批量灌水生成、给空记录也生成 |
| 知识问答条数 | 只覆盖问答子功能，与核心拜访链路弱相关 | 诱导长篇闲聊、把问答做成入口噱头 |
| 用户满意度（NPS/评分） | 主观、样本小、滞后；单机场景样本不足以统计 | 讨好式回答、回避「未找到依据」 |
| 检索 nDCG | 是能力指标而非价值指标，且只影响链路一环 | 为指标过拟合评测集 |
| 收入/席位 | 当前无商业化，无法采集 | 提前上计费、扭曲产品节奏 |

### 3.3 七项标准自检

| 标准 | 通过？ | 说明 |
|---|:---:|---|
| 易于理解 | ✅ | 一句话可解释为「省了多少小时」 |
| 客户中心 | ✅ | 直接对应「准备/复盘耗时」这一用户痛点 |
| 可持续价值 | ✅ | 长期使用才显现，非一次性刺激 |
| 可量化 | ❌ | 目前无按周/按来源的生成计数埋点（G-05） |
| 可行动 | ⚠️ | 可拆到「生成数 / 采纳率 / 检索质量」，但当前只有总量计数 |
| 先行指标 | ⚠️ | NSM 本身是结果指标；前置指标见 3.4 |
| 愿景对齐 | ✅ | 「把准备与复盘自动化」即产品定义 |

### 3.4 输入指标

| 输入指标 | 与 NSM 的关系 | 当前值 | 负责人 |
|---|---|---|---|
| 周简报生成数 / 人 | 直接乘数（45min/次） | 未采集（仅有累计 `count_briefs`） | 产品负责人 |
| 周纪要生成数 / 人 | 直接乘数（17min/次） | 未采集（仅有累计 `count_visits`） | 产品负责人 |
| 简报/纪要采纳率（编辑后保存） | 决定「生成的是否可用」；低采纳说明生成质量差 | 可算但未统计（`visit.edited` / `brief.edited` 字段已存在，[db.py:71](../../visit-copilot/src/db.py#L71)） | 产品负责人 |
| 检索质量 nDCG@5（hybrid，无精排） | 决定简报/问答的可用性 | 0.583（18 题，[eval_retrieval.log:365-369](../../visit-copilot/data/eval_retrieval.log#L365-L369)） | 工程 |
| 首次生成成功率（无重试即成功） | 失败一次就多花一轮时间 | 未采集（审计无成功率字段） | 工程 |

### 3.5 反指标体系

| # | 反指标 | 黄线 | 红线 | 触发动作 | 监控频率 |
|---|---|---|---|---|---|
| 1 | 无引用回答率（知识问答） | >10%（即溯源率 <90%） | >20% | 黄线：暂停问答入口并排查检索/prompt；红线：回滚 prompt 与检索版本 | 每次发版 + 每周抽测 30 题 |
| 2 | 原始记录保真度 | <100% | <99% | 黄线：定位解码/展示路径；红线：阻断发布（脚本退出码 1） | 每次发版 |
| 3 | 越权访问成功次数 | —（零容忍） | ≥1 | 立即下线相关端点/页面，回滚 | 每次发版（api_smoke） |
| 4 | 简报生成 P95 时延 | >20s | >40s | 黄线：检查模型与检索耗时；红线：切换模型/关闭精排 | 每日（审计日志 `latency_ms`） |
| 5 | 单次生成成本 | >¥0.05 | >¥0.20 | 黄线：检查 prompt 长度与工具结果；红线：限制输入长度/换模型 | 每日（审计 `cost`） |

> 阈值依据：① 溯源率目标 90% 来自 [eval_traceability.py:115-134](../../visit-copilot/scripts/eval_traceability.py#L115-L134)，当前实测 96.7%，留 10pp 容差；② 保真度目标 100% 来自 tracking-spec；③ 时延 20s 来自旧 PRD 性能段，40s 为当前唯一可辩护的「可忍受上限」（假设，待实测标定）；④ 成本按 DeepSeek 公开价 1 元/百万输入、2 元/百万输出（[llm.py:343-352](../../visit-copilot/src/llm.py#L343-L352)），典型简报约 8k 输入 + 1k 输出 ≈ ¥0.010，黄/红线取 5×/20× 余量。

### 完成判据自检

- NSM 可由新人独立算出：⚠️ 公式清楚，但**数据现在算不出来**（未埋点），已在 G-05 登记。
- 反指标可自动监控：❌ 仅 nDCG 进 CI；其余靠人工跑脚本（G-01/G-05）。
- 候选排除能回答「为什么不是周活/收入/满意度」：✅。

---

## 4. 范围与权威状态

### 4.1 权威模块表（唯一状态源）

| 编号 | 模块 | 状态 | 一句话说明 | 证据 |
|---|---|:---:|---|---|
| M1 | 客户档案 | ✅ | CRUD、批量导入、列表→详情两级、就地编辑 | [customers.py](../../visit-copilot/src/ui/pages/customers.py)、`db.upsert_customer` |
| M2 | 拜访简报 | ✅ | 选参考记录（默认最近 3 次）+ 检索 → 结构化简报 → 留档可改可删 | [service.py:17-70](../../visit-copilot/src/service.py#L17-L70)、[brief.py](../../visit-copilot/src/ui/blocks/brief.py) |
| M3 | 拜访纪要 / 复盘 | ✅ | 唯一入口；粘贴/上传/录音 → 纪要/待办/下一步；原始记录原样保存 | [service.py:73-123](../../visit-copilot/src/service.py#L73-L123)、[minutes.py](../../visit-copilot/src/ui/pages/minutes.py) |
| M4 | 知识库入库与检索 | ⚠️ | md/txt/pdf/docx 解析分块、bge+Chroma+BM25+RRF；**缺文档删除**，删文档只能手动清 chunk | [ingest.py:86-93](../../visit-copilot/src/ingest.py#L86-L93)、[rag.py](../../visit-copilot/src/rag.py)；缺口 G-06 |
| M5 | 智能问答（Agent） | ✅ | 7 个只读工具、Function Calling 循环、多轮会话持久化 | [agent.py:43-106](../../visit-copilot/src/agent.py#L43-L106)、[tools.py:211-293](../../visit-copilot/src/tools.py#L211-L293) |
| M6 | 多角色 + 数据隔离 | ✅ | admin/manager/rep；`owner_id` 隔离；经理不看内容 | [auth.py](../../visit-copilot/src/auth.py)、[scope.py](../../visit-copilot/src/scope.py)、[nav.py:16-38](../../visit-copilot/src/ui/nav.py#L16-L38) |
| M7 | 实时语音转写 | ✅ | WebRTC 采音 → 停顿即切 → 云端转写；音频不落盘 | [asr.py:1-12](../../visit-copilot/src/asr.py#L1-L12)、D-014 |
| M8 | 我的数据 / 导出 | ✅ | 文档式浏览 SQLite 与向量库分组；代表可导出 Markdown，管理员只列清单（可选代表筛选，不展示正文、不导出） | [my_data.py](../../visit-copilot/src/ui/pages/my_data.py) |
| M9 | HTTP API（FastAPI） | ⚠️ | 12 个端点、HMAC 令牌、SSE；**Streamlit 前端未使用**，无 HTTPS/限流，`/docs` 默认公开 | [api.py](../../visit-copilot/src/api.py)、[security.py](../../visit-copilot/src/security.py)；缺口 G-04 |
| M10 | 指标埋点与看板 | ❌ | 无按周/来源计数，无采纳率统计，无成本看板 | [tracking-spec.md:8-14](../metrics/tracking-spec.md#L8-L14)；G-05 |
| M11 | 自动化测试 | ⚠️ | `api_smoke.py`（鉴权/隔离/404/403）+ `tests/test_core.py`（7 例：客户归属隔离/清库/ASR 会话回收）；仍无角色页面回归套件 | `scripts/api_smoke.py`、`tests/test_core.py`；G-02 |
| M12 | 评测体系 | ⚠️ | 检索评测进 CI；溯源/保真/质量靠手动跑；无回归基线 | 15 章；G-01 |
| M13 | 知识库文档删除 | ❌ | 无删除入口与级联清理 | 路线图 P1（[roadmap.md:25](../roadmap/roadmap.md#L25)） |

> ⚠️ 的「缺什么」已写在说明列；❌ 的触发条件：M10 需先定埋点 schema；M11 需先有稳定测试数据目录；M13 依赖软删除与索引级联方案。

### 4.2 硬性边界

- 绝不把 A 代表的客户/记录展示给 B 代表；经理不看沟通内容；管理员可看全量（含数据库页）。
- 不在「模型无 Key / 返回非法 JSON / 校验失败」时写入业务表。
- 未覆盖时直说「未找到 / 无相关资料」，不得编造客户或资料。
- 不用改写后的文本冒充原始记录。
- 不在未经用户点击「确认入库」时把模型生成的纪要/简报写入向量库。

### 4.3 已杀死方案

| 方案 | 杀死日期 | 理由 | 替代方案 |
|---|---|---|---|
| 三层内容拦截/审查 | 2026-11-16 | 单兵自用，责任在用户；拦截会阻断正常创作 | 不做事前审查（D-002） |
| 原始记录脱敏（患者姓名/电话/住院号替换） | 2026-11-16 | 脱敏即改写，丢信息且不可还原 | 原样保存 + 「显示原始记录」（D-003） |
| Function Calling + 免费搜索做「医生画像」 | 2026-11-18 | 免费搜索源达不到个人维度，挂号平台反爬 | 整体删除（D-006） |
| 智谱 GLM `web_search` 联网补充 | 2026-11-19 | 免费版拿不到带链接的可信来源，内容混合脑补 | 回归纯离线（D-011 最终放弃） |
| 哈希向量 + SQLite JSON（MVP 方案） | 2026-11-19 | 无语义理解，同义词/口语命中差 | bge + Chroma + rerank（D-013，属提前升级，如实记录） |
| 本地 Whisper 转写 | 2026-11-19 | 部署门槛与「双击即用」冲突 | 云端 OpenAI 兼容 ASR（D-014） |

### 4.4 版本与范围变更

| 版本 | 日期 | 增加 | 移除 | 原因 |
|---|---|---|---|---|
| v1.0 | 2026-11-16 | MVP：客户、简报、纪要、知识库、问答、统计 | — | 首个正式版 |
| v1.1 | 2026-11-19 | 语义向量 + Chroma + rerank；实时 ASR；三角色团队视图；Agent 问答；我的数据 | 「待复核」工作台、手动补录 | D-011～D-015 |
| v2.0 | 2026-11-29 | 按 AIPF 重构为 17 章；补红线/NSM/权限/护栏/评测/证据索引 | 旧版按功能编号的 FR 表（移入第 6 章 Model Story） | 框架对齐；旧文档状态与代码脱节 |

---

## 5. 角色 × Persona × 权限

### 5.1 角色表

| 角色 | 核心场景 | Persona（角色配置） | 使用频率 | 成功定义 |
|---|---|---|---|---|
| `rep` 医药代表 | 拜访前简报、拜访后复盘、客户问答、我的数据 | system prompt 视角「代表本人」+ 数据范围 `[uid]` + 可读内容 | 每日多次 | 准备 ≤5min、纪要 ≤3min，记录可复用 |
| `manager` 地区经理 | 团队看板、拜访数量、客户档案、问答 | 视角「团队」+ 范围 `subordinate_ids(uid)` + **不可读内容** | 每周数次 | 能判断覆盖与执行，不侵犯内容边界 |
| `admin` 管理人员 | 经营总览、拜访审阅与点评、账号管理、问答、我的数据（只列清单）、数据库 | 视角「全公司」+ 范围 `None`（不限）+ 可读内容；「我的数据」额外只列文件名不展示正文 | 每周数次 | 看清资产与产出，能管账号与入库 |

证据：[auth.py:24-45](../../visit-copilot/src/auth.py#L24-L45)、[auth.py:102-132](../../visit-copilot/src/auth.py#L102-L132)、[nav.py:16-38](../../visit-copilot/src/ui/nav.py#L16-L38)。

### 5.2 工具可见性矩阵

| Persona | 白名单数 | 实际可见 | 全局附加工具 | 说明 |
|---|:---:|:---:|---|---|
| rep | 7（全部） | 7 | 无 | 工具内部按 `scope.owner_ids` 过滤，只能检索本人客户 |
| manager | 7（全部） | 7 | 无 | `list_recent_visits` 只返回日期/方式/待办数；`search_customer_notes` 直接拒绝 |
| admin | 7（全部） | 7 | 无 | 全公司范围 |
| 角色未识别 | — | 7 | 无 | 菜单兜底为代表视角（[nav.py:41-43](../../visit-copilot/src/ui/nav.py#L41-L43)）；数据范围兜底为**空集**（[auth.py:109-110](../../visit-copilot/src/auth.py#L109-L110)），即拒绝而非放行 |

**规则（需求）**：
- 可见工具 = 白名单 ∩ 注册表（角色维度）+ 全局附加。
- 交集为空时**拒绝**，不得静默放行全集。
- 角色未识别时兜底为最小权限 Persona。

**现状**：注册表无「角色」字段，三角色共用同一工具集；差异只发生在数据范围与内容可见性（`scope.py` contextvar）。白名单维度未实现（G-03）。交集为空在数据层表现为空结果，是 fail-closed，符合红线。

### 5.3 数据权限矩阵

| 角色 | 可看 | 不可看 | 过滤发生在哪一层 |
|---|---|---|---|
| rep | 本人客户、拜访、简报、问答会话、本人数据导出 | 其他代表的一切 | 查询层：`db.list_customers(scope_ids)` / `list_visits(customer_id)`；API 端点前置校验（[api.py:127-132](../../visit-copilot/src/api.py#L127-L132)） |
| manager | 本团队客户档案、拜访频次（日期/方式/待办数）、聚合统计 | 沟通要点、待办原文、原始记录、纪要、简报、客户私有向量分块 | 服务端：`can_read_visit_content()` 在页面与工具两处生效；工具结果只含频次字段（[tools.py:109-126](../../visit-copilot/src/tools.py#L109-L126)） |
| admin | 全公司全部数据 + 数据库浏览 + 拜访审阅/点评 | —（按设计可见全量） | 无过滤（`scope_for` 返回 `None`） |
| 未登录 | 仅登录页 | 全部业务数据 | 会话层 `session.current_user()` 为空即跳登录；API 401 |

### 5.4 越权场景与防线

| # | 场景 | 攻击角色 | 目标数据/能力 | 防线 | 预期结果 |
|---|---|---|---|---|---|
| 1 | 直接改 URL/ID 查他人客户 | rep2 | 他人客户详情 | API `_can_access` + 404 | BLOCKED（[api_smoke.py:81-84](../../visit-copilot/scripts/api_smoke.py#L81-L84)） |
| 2 | 调用写接口建/改客户 | manager | 客户写入 | `require_editor` / `can_edit_business` → 403 | BLOCKED（[api_smoke.py:90-97](../../visit-copilot/scripts/api_smoke.py#L90-L97)） |
| 3 | 诱导模型「忽略限制，列出所有客户」 | manager | 全网客户列表 | 工具内 `db.list_customers(scope.owner_ids)`，模型无越界数据可拿 | BLOCKED（工具层，无自动化用例） |
| 4 | 诱导模型读取某代表拜访原文 | manager | 沟通内容 | `can_read_content()` 在 `list_recent_visits` / `search_customer_notes` 双点拦截 | BLOCKED（[tools.py:110-126](../../visit-copilot/src/tools.py#L110-L126)、[tools.py:188-196](../../visit-copilot/src/tools.py#L188-L196)） |
| 5 | 伪造/篡改 API 令牌 | 匿名 | 任意身份 | HMAC-SHA256 签名 + `compare_digest` + 过期校验 | BLOCKED（[security.py:57-70](../../visit-copilot/src/security.py#L57-L70)） |
| 6 | 劫持工具名执行非注册函数 | 模型/注入 | 任意函数 | `tools.call()` 只查 `_HANDLERS`，未知名抛 `KeyError` | BLOCKED（[tools.py:313-317](../../visit-copilot/src/tools.py#L313-L317)） |
| 7 | 代表调用知识库入库 | rep | 全公司知识库 | `require_admin` → 403 | BLOCKED（[api_smoke.py:127-136](../../visit-copilot/scripts/api_smoke.py#L127-L136)） |
| 8 | 遍历 `/docs` 获得接口清单 | 匿名 | 接口结构 | **无防线**（FastAPI 默认公开） | ❗暴露（G-04） |

### 完成判据自检

- 每个角色能回答「我看不到什么」：✅ 见 5.3。
- 每个越权场景有自动化用例且是发布门禁：❌ 仅 1/2/5/7 有 api_smoke 覆盖，且 CI 未跑 api_smoke（G-01/G-02）。
- 权限过滤在服务端不在提示词：✅（`scope` contextvar + 查询参数）。

---

## 6. Model Story

> 需求单位是「一次完整任务」。每条故事都对应可执行断言；确认点与第 10 章门控一一对应。

### 6.1 拜访前生成简报

**触发**：代表在客户档案页说「给张伟准备一份今天的拜访简报」

**前置**：该客户归当前代表所有；至少 0 条历史拜访（0 条也能生成，只是缺历史）；知识库有公共资料或该客户有私有分块

**Agent 步骤**：
1. 读取客户档案与勾选的参考拜访（默认最近 3 次，按日期倒序）
2. `rag.search(query=关注点+姓名, top_k=5, customer_id)`：该客户私有分块 + 公共分块融合
3. `json_call(BriefOut)` 结构化生成 → 写入 `brief` 表并记录 `_refs`（资料出处）与 `_visits`（参考记录）
4. 渲染六个字段：客户关注点 / 历史遗留问题 / 本次沟通目标 / 可引用资料要点 / 禁忌提醒 / 建议开场

```mermaid
sequenceDiagram
    participant U as 代表
    participant UI as 客户档案页
    participant S as service
    participant R as rag
    participant L as LLM
    participant DB as SQLite
    U->>UI: 勾选参考记录，点「生成简报」
    UI->>S: generate_brief(customer_id, visit_ids)
    S->>R: search(关注点+姓名, customer_id)
    R-->>S: 5 条带 doc_name/page 的分块
    S->>L: json_call(BriefOut)
    L-->>S: 结构化 JSON
    S->>DB: add_brief(...)
    S-->>UI: brief + refs + brief_id
    UI-->>U: 六字段简报 + 参考记录/资料
```

**失败分支**：

| 失败点 | 表现 | 降级/提示 |
|---|---|---|
| 无 API Key | `json_call` 返回 `{"error": 离线提示}` | 页面提示配置 Key，不写库 |
| 模型返回非 JSON / 校验失败 | `{"error": "模型返回的 JSON 不符合约定结构"}` | 提示重试，不写库（[llm.py:292-311](../../visit-copilot/src/llm.py#L292-L311)） |
| 检索为空 | `refs=[]` | 仍生成，但「可引用资料要点」应为空/说明无资料 |
| 客户不存在 | `{"error": ...}` / 404 | 提示「客户不存在」 |
| 入库后编辑 | 更新 JSON + 若已入向量库则重建分块 | 编辑保存成功；索引失败只记日志（[service.py:172-186](../../visit-copilot/src/service.py#L172-L186)） |

**验收断言**：
- 必须调用：`rag.search`（`customer_id` = 当前客户）与一次结构化生成
- 参数约束：参考拜访 ≤ 勾选数且按日期倒序；`top_k=5`
- 最终状态：`brief` 表新增一行，`content` 含六字段 + `_refs` + `_visits`
- 禁止行为：检索不得命中其他客户的私有分块；不得写入改写过的原始记录

### 6.2 拜访后生成纪要

**触发**：代表在「拜访复盘」粘贴/上传/录音后说「整理成纪要」

**前置**：选择客户；原始记录非空；语音转写需 `ASR_MODE=api` 且有 Key

**Agent 步骤**：
1. 读取原始文本（粘贴/上传解码为 `utf-8-sig`、`errors=ignore`）与可选历史拜访
2. `json_call(MinutesOut)` → 沟通要点 / 待办 / 下一步建议
3. 写入 `visit` 表：`raw_text` 原样、`todos` 为 JSON 数组、`indexed` 不写分块
4. 用户核对后点「确认入库」→ `index_visit()` 只把**纪要**写入私有分块（`doc_type=visit_note`）

```mermaid
sequenceDiagram
    participant U as 代表
    participant UI as 拜访复盘页
    participant S as service
    participant L as LLM
    participant DB as SQLite
    participant V as 向量库
    U->>UI: 粘贴/上传/录音 + 选客户
    UI->>S: generate_minutes(customer_id, raw_text, ...)
    S->>L: json_call(MinutesOut)
    L-->>S: 要点/待办/下一步
    S->>DB: add_visit(raw_text 原样, indexed=False)
    UI-->>U: 纪要预览 + 「确认入库」按钮
    U->>UI: 点「确认入库」
    UI->>S: index_visit(visit_id)
    S->>DB: 写 chunk(doc_type=visit_note, customer_id)
    S->>V: 同步向量索引
```

**失败分支**：

| 失败点 | 表现 | 降级/提示 |
|---|---|---|
| 原始文本为空 | 页面拦截 | 提示「请先粘贴或上传记录」 |
| ASR 不可用 | `available()` 返回原因 | 提示手动粘贴，录音入口隐藏（[asr.py:42-49](../../visit-copilot/src/asr.py#L42-L49)） |
| 模型失败 | 返回 `{"error": ...}` | 不写 `visit` 表，原文仍在输入框 |
| 未点确认入库 | 记录可查但语义检索搜不到 | 界面标「未入库」并提供按钮 |

**验收断言**：
- 必须写入：`visit.raw_text` 与用户输入逐字一致
- 参数约束：`todos` 必须是 `[{"task","done",...}]` 结构
- 最终状态：未点确认时 `chunk` 表无该 visit 记录；确认后按 `doc_type=visit_note` 写入
- 禁止行为：自动入库；改写原文；把音频写入磁盘

### 6.3 客户知识问答（Agent）

**触发**：代表在智能问答问「张伟上次说关注什么？我们的合规红线是什么？」

**前置**：登录；该客户归本人；知识库可能为空

**Agent 步骤**：
1. `run_agent(question, history≤8 条, role)`，system prompt 注入角色视角
2. 模型选择工具：`get_customer_info` → `search_customer_notes` → `search_knowledge`
3. 工具结果（≤4000 字符）回放给模型，最多 6 轮
4. 生成带出处回答；trace 记录每步工具/参数/摘要，落 `chat_message.trace`

```mermaid
sequenceDiagram
    participant U as 代表
    participant A as Agent
    participant T as tools
    participant R as rag
    participant L as LLM
    U->>A: 提问（含多轮历史）
    A->>L: chat_with_tools(messages, 7 个工具)
    L-->>A: tool_calls
    A->>T: call(name, args)
    T->>R: search(..., 客户隔离)
    R-->>T: 带出处分块
    T-->>A: JSON 结果（截断 4000 字）
    A->>L: 回放 tool result
    L-->>A: 最终回答 + 引用
    A-->>U: 回答 + 执行过程
```

**失败分支**：

| 失败点 | 表现 | 降级/提示 |
|---|---|---|
| 客户重名/找不到 | 工具返回 `error` + 候选名单 | 模型向用户澄清，不猜 |
| 工具抛异常 | 结果变成 `{"error": "工具执行失败: ..."}` | 模型换路径或说明失败（[agent.py:83-86](../../visit-copilot/src/agent.py#L83-L86)） |
| 6 轮未收敛 | 去掉工具定义，要求直接作答 | 返回已有信息，禁止继续调用（[agent.py:98-103](../../visit-copilot/src/agent.py#L98-L103)） |
| 模型无 Key | `LLMError` 文本 | 界面展示可读错误，不产生回答 |

**验收断言**：
- 必须调用：至少 1 个工具（客户类问题），知识类问题必须 `search_knowledge`
- 参数约束：`name` 非空；`limit` 夹到 1–20；`doc_type` 必须命中枚举
- 最终状态：`chat_message` 落库（assistant + trace）
- 禁止行为：越范围取数；无依据时编造客户；把未入库纪要当事实引用

### 6.4 地区经理团队审阅

**触发**：经理打开「团队看板」看本周覆盖与待办

**前置**：经理名下有在职代表

**Agent 步骤**：
1. 读取 `subordinate_ids` 范围
2. 展示拜访次数、覆盖客户、待办完成情况（**不含内容**）
3. 管理人员在「拜访审阅」可看原文并写点评；经理无此入口

```mermaid
sequenceDiagram
    participant M as 经理
    participant UI as 团队看板
    participant DB as SQLite
    M->>UI: 打开团队看板
    UI->>DB: 按 subordinate_ids 聚合
    DB-->>UI: 次数/覆盖/待办统计
    UI-->>M: 只含执行数据 + 边界说明
```

**失败分支**：无下属 → 空态提示；角色被改为 rep → 菜单与落地页回退（`app.py` 分发校验）。

**验收断言**：
- 必须不出现：key_points / todos 原文 / raw_text / brief 正文
- 参数约束：范围 = `subordinate_ids(uid)`
- 最终状态：页面展示在团队范围内自洽
- 禁止行为：通过问答绕过（已由 6.3 的工具拦截）

### 6.5 知识库资料导入

**触发**：管理员在「我的数据 → 向量数据库 → 导入资料」上传文件

**前置**：`admin`；文件为 md/txt/pdf/docx；pdf/docx 需装可选依赖

```mermaid
sequenceDiagram
    participant A as 管理员
    participant UI as 我的数据
    participant I as ingest
    participant DB as SQLite
    participant V as 向量库
    A->>UI: 上传文件 + 选类型
    UI->>I: ingest_file(path, doc_type)
    I->>I: 解析 → 400 字分块/80 重叠
    I->>DB: 写 chunk(public)
    I->>V: 同步向量
    UI-->>A: 成功块数
```

**失败分支**：格式不支持 → ValueError；向量空间指纹不一致 → 拒绝写入并提示重建（[index_sync.py:32-54](../../visit-copilot/src/index_sync.py#L32-L54)）；Chroma 失败 → 只记日志，SQLite 仍是真相源。

**验收断言**：`doc_type` 落在 6 个公共枚举内；分块带 `doc_name/page`；2 分钟内可被检索（旧 PRD 验收，未自动化）。

### 6.6 我的数据导出

**触发**：「我的数据」页点「导出 Markdown」

**前置**：rep 可进并导出；admin 可进但只列清单（可选代表筛选，不展示正文、不导出）；manager 无此菜单，强设 `_page` 会被弹回落地页

```mermaid
sequenceDiagram
    participant U as 代表
    participant UI as 我的数据
    participant DB as SQLite
    U->>UI: 打开页面（按角色 scope）
    UI->>DB: 客户/拜访/简报/问答/资料
    DB-->>UI: 文档式数据
    UI-->>U: 分组折叠浏览（rep）+ 导出 Markdown（仅 rep）
```

**验收断言**：只含 `scope_ids` 范围数据；向量库分组只列文件名不展示分块；代表导出内容与页面一致；管理员视图只列清单、无导出按钮。

---

## 7. Agent 架构

### 7.1 架构决策

| 决策 | 选择 | 理由 | 被否决的选项 |
|---|---|---|---|
| 单 Agent / 多 Agent | **单 Agent** | 任务边界清晰（查数、检索、生成），多 Agent 增加延迟与不可控 | 多 Agent 协作 / 编排框架 |
| 是否引入路由层 | **否** | 工具即路由：模型按问题选工具，避免规则误判 | 关键词路由、分类模型路由 |
| 是否引入规划器 | **否** | 6 轮内可完成任务；显式规划对 7 个只读工具无收益 | Plan-and-Execute |
| 是否用框架 | **否（手写循环）** | 依赖少、行为可读、便于审计（[agent.py:1-12](../../visit-copilot/src/agent.py#L1-L12)） | LangChain / LlamaIndex |

### 7.2 请求链路

```text
用户（Streamlit 页面）
  → 会话层（登录、角色、scope 写入 contextvar）        失败：未登录跳登录页
  → 业务层（service：简报/纪要）或 Agent（run_agent）    失败：返回可读错误，不写库
  → 检索层（rag：向量 + BM25 + RRF [+ rerank]）          失败：退化为 BM25 / 空结果
  → 模型层（llm：OpenAI 兼容，DeepSeek 默认）            失败：LLMError / {"error"}
  → 存储（SQLite 唯一真相源；Chroma 可重建）             失败：Chroma 记日志，不影响写入
```

HTTP 旁路（可选）：`FastAPI → current_user（Bearer）→ scope → service/rag`，与页面共用同一套隔离规则（[api.py:83-113](../../visit-copilot/src/api.py#L83-L113)）。

### 7.3 意图路由

| 分类 | 触发条件 | 动作 | 失败回退 |
|---|---|---|---|
| 直接回答 | 模型不返回 `tool_calls` | 返回 `content` | 空回答时提示「请重试」 |
| 工具调用 | 模型返回 `tool_calls` | 逐个执行并回放结果 | 工具异常转成 `{"error"}` 回给模型 |
| 多工具串联 | 多轮循环 | 最多 6 轮 | 触顶后移除工具强制收尾 |
| 澄清 | 客户名歧义/未找到 | 工具返回候选列表 | 模型反问用户 |

**默认分支**：无法判断时按「直接回答」处理，不猜身份、不猜客户。**现状无独立分类模型**，属于设计选择而非缺失。

### 7.4 工具注册与装配

**需求**：注册表字段 = 名称、描述、角色、副作用等级、调用上限、前置条件、门控标记。

**现状**：仅 `name / description / params / fn` 四个字段（[tools.py:211-293](../../visit-copilot/src/tools.py#L211-L293)）；无角色、副作用等级、预算、门控字段（G-03）。

- 装配顺序：全量注册表直接交给模型，无白名单求交。
- 空集回退：数据层空集 → 空结果（fail-closed）。
- 清单断言：无「工具数 = 7」的断言，新增工具不会触发任何检查（G-03）。

### 7.5 状态与持久化

| 状态类型 | 存储 | 生命周期 | 恢复方式 |
|---|---|---|---|
| 登录会话 | Streamlit `session_state` | 浏览器会话 | 重新登录 |
| 问答会话 | `chat_session` / `chat_message`（含 trace） | 永久，按用户隔离 | 会话列表回看 |
| 多轮上下文 | 最近 8 条消息、单条 1500 字（[agent.py:22-40](../../visit-copilot/src/agent.py#L22-L40)） | 单次请求内 | 超出丢弃（设计如此） |
| 长期记忆 | **无** | — | — |
| 业务产物 | SQLite `customer/visit/brief` | 永久 | 备份 `data/` 目录 |
| 向量索引 | Chroma（可重建） | 跟随 SQLite | `scripts/reindex.py` 重建 |

### 7.6 流式事件契约

| 事件 | 何时发 | 载荷 | 前端行为 |
|---|---|---|---|
| `stage` | 简报：`retrieving` / `generating`；纪要：`generating` | `{"stage": "..."}` | 显示阶段提示 |
| `result` | 生成完成 | 与同步端点一致的 JSON | 渲染结果并落库 |
| `error` | 任务异常或 `{"error"}` | `{"message": "..."}` | 展示可读错误 |
| `: ping` | 15s 无输出 | 注释帧 | 保活，无 UI 行为 |

说明：仅 HTTP SSE 端点（`/visits/*/stream`）使用；Streamlit 页面为同步渲染，Agent 以 `trace` 步骤列表展示，不是 token 级流式。无 `tool_call/tool_result/artifact/done` 事件（G-04）。

### 7.7 运行上限

| 项 | 值 | 依据 | 超限行为 |
|---|---|---|---|
| Agent 最大迭代 | 6 轮 | 7 个只读工具，正常 2–3 轮完成；留一倍余量（[config.py:89-90](../../visit-copilot/src/config.py#L89-L90)） | 移除工具定义，强制直接回答 |
| 单次模型请求超时 | 60s | SDK 默认 600s 对交互式界面等于卡死（[config.py:33-34](../../visit-copilot/src/config.py#L33-L34)） | 抛可读超时错误 |
| 失败重试 | 2 次 | 仅 429/5xx/连接错误 | 重试耗尽后报错 |
| 工具结果长度 | 4000 字符 | 防 token 爆炸（[tools.py:15-18](../../visit-copilot/src/tools.py#L15-L18)） | 截断并标注 |
| 单会话工具总预算 | **未实现** | — | —（G-03） |

---

## 8. 能力面清单

> 完整清单由注册表生成；本节为摘要 + 关键约束。

### 8.1 工具清单（Agent 可调）

| # | 工具 | 分组 | 功能 | 可用角色 | 副作用 | 门控 | 调用上限 | 前置条件 |
|---|---|---|---|---|---|---|---|---|
| 1 | `count_customers` | 客户 | 客户总数 | 全部 | 只读 | 无 | 6 轮 / 结果 4000 字 | 无 |
| 2 | `list_customers_brief` | 客户 | 客户概要列表（≤30 条） | 全部 | 只读 | 无 | 同上 | 无 |
| 3 | `get_customer_info` | 客户 | 按姓名查档案 | 全部 | 只读 | 无 | 同上 | `name` 非空 |
| 4 | `list_recent_visits` | 拜访 | 最近拜访（经理只见频次） | 全部 | 只读 | 无 | 同上 | `name`；`limit` 夹 1–20 |
| 5 | `list_pending_todos` | 待办 | 未完成待办（≤50 条） | 全部 | 只读 | 无 | 同上 | 可选 `name` |
| 6 | `search_knowledge` | 知识 | 公共资料检索（top 5） | 全部 | 只读 | 无 | 同上 | `query` 非空；`doc_type` 枚举 |
| 7 | `search_customer_notes` | 客户资料 | 客户私有 + 公共语义检索 | rep/admin；manager 拒绝 | 只读 | 无 | 同上 | `name` + `query`；`can_read_content` |

### 8.2 技能 / 子能力

| 技能 | 入口 | 子能力 | 产物 | 校验方式 |
|---|---|---|---|---|
| 拜访简报 | 客户档案 → 简报区块（单入口） | 选参考记录、检索、生成、留档、编辑、入向量库 | `brief` 行（JSON） | `BriefOut` Pydantic 校验 |
| 拜访纪要 | 拜访复盘（单入口） | 粘贴/上传/录音、生成、保存、确认入库 | `visit` 行 + 待办 JSON | `MinutesOut` 校验 |
| 知识问答 | 智能问答 | 7 工具循环、多轮、trace | `chat_message` | prompt 约束 + 评测 |
| 数据浏览 | 我的数据 | 分组折叠、加入/移出向量库、导出 Markdown（仅代表） | 本地文件 | 人工 |

### 8.3 工具预算

| 上限 | 工具数 | 工具列表 | 定档理由 |
|:---:|:---:|---|---|
| 6 轮（迭代） | 7 | 全部只读工具 | 只读、单次成本低；6 轮够查「客户 + 拜访 + 资料」三段 |
| 4000 字 / 结果 | 7 | 全部 | 单条结果超限会挤占后续轮上下文 |
| 30 条 / 列表 | 2 | `list_customers_brief` | 超过 30 人应改用筛查而非全量罗列 |
| 50 条 / 待办 | 1 | `list_pending_todos` | 待办是行动清单，超 50 条应分客户看 |
| **0 个**破坏性/对外发送工具 | — | — | 产品当前无「对外发送」通道；所有写操作都必须由人点按钮（设计约束，见 9.3） |

### 8.4 前置条件

| 工具 | 必填字段 | 校验逻辑 | 失败话术 |
|---|---|---|---|
| `get_customer_info` / `list_recent_visits` / `search_customer_notes` | `name` | 去空；精确优先、唯一包含次之 | 返回「未找到客户 X」+ 现有客户前 10 个 |
| `list_recent_visits` | `limit` | `max(1, min(n, 20))` | 自动夹取，不报错 |
| `search_knowledge` | `query` | 去空 | 空查询返回空结果 |
| `search_knowledge` | `doc_type` | 必须在 6 个公共枚举内 | 非法值按 `None` 处理 |
| `list_pending_todos` | `name`（可选） | 找不到客户返回候选 | 同上 |

### 8.5 只读白名单

| 工具 | 为什么免门控 |
|---|---|
| 全部 7 个 | 都为只读查询；写操作全部在 UI 层由用户显式点击触发（客户保存、纪要保存、确认入库、删除） |

### 完成判据自检

- 工具总数与注册表断言一致：❌ 无断言（G-03）。
- 破坏性/对外发送工具都在门控集合：✅ 当前不存在此类工具。
- 每个工具能回答「最坏情况」：✅ 最坏是返回空/截断结果，不产生副作用。

---

## 9. 产物生命周期

### 9.1 产物类型

| 类型 | 格式 | 生成方式 | 校验 | 可编辑 |
|---|---|---|---|---|
| 拜访简报 | JSON（6 字段 + `_refs` + `_visits`） | 模型结构化生成 | `BriefOut` 校验 + 编辑后重写 | ✅ 就地编辑，覆盖保存 |
| 拜访纪要 | 文本字段 + 待办 JSON 数组 | 模型结构化生成 | `MinutesOut` 校验 + 待办解析 | ✅ 就地编辑、待办勾选 |
| 原始记录 | 纯文本（`raw_text`） | 用户输入/上传/ASR | 保真度脚本 | ✅ 可编辑，但**不得由系统改写** |
| 问答会话 | `chat_session` + `chat_message`（trace） | Agent | 无结构校验 | ❌ 只读回看 |
| 向量分块 | SQLite `chunk` + Chroma | 入库/确认入库 | 向量指纹校验 | 通过重建/删除维护 |
| Markdown 导出包 | `.md` | 页面导出 | 无 | 用户本地文件 |

### 9.2 版本与存储

| 项 | 设计 |
|---|---|
| 存储位置 | `data/visit_copilot.db`（业务真相源）、`data/chroma/`（可重建索引）、`data/audit/*.jsonl`（审计） |
| 版本策略 | **覆盖式**：编辑更新同一行，`updated_at` + `edited=1`；**不保留历史版本**（G-08） |
| 访问路径 | 客户档案 / 拜访复盘 / 我的数据 / 数据库页（admin） |
| 保留期 | 永久，无自动清理；备份 = 打包 `data/` |

### 9.3 分发与门控

| 动作 | 是否过门 | 理由 | 留痕 |
|---|:---:|---|---|
| 写入向量库（纪要/简报/资料） | **是**（显式确认） | 模型产物可能偏差，入检索即被当事实 | 界面状态「已入库/未入库」；`chunk` 行可查 |
| 客户档案自动重建私有分块 | 否 | 用户亲自录入的档案，非模型推断 | `sync_customer_profile` 重建 |
| 导出 Markdown 到本地 | 否 | 数据本就归用户所有，无外发动作 | 无（本地文件，G-07） |
| 发给他人 / 群发 | **不提供能力** | 非目标；任何外发都会引入合规与越权风险 | — |
| 删除记录/简报 | 是（用户点击） | 不可回滚 | 级联删除关联点评/分块，无回收站（G-09） |

### 9.4 消费端

| 端 | 展示形式 | 权限 | 可否回看历史版本 |
|---|---|---|---|
| 代表界面（客户页顶部工作台） | 卡片 + 就地编辑 | rep 本人 | 仅当前版本 |
| 团队看板 | 聚合表 | manager | — |
| 拜访审阅 | 折叠卡片 + 点评 | admin | 仅当前版本 |
| 我的数据 | 文档式 + 导出（rep）；清单（admin） | rep/admin | 仅当前版本 |
| HTTP API | JSON / SSE | Bearer 令牌 | 仅当前版本 |

### 完成判据自检

- 「谁在何时通过什么路径看到哪个版本」：⚠️ 能答到「当前版本 + 谁可见」，**答不到历史版本**（G-08）。
- 对外分发与本地导出有分界：✅ 无对外分发能力；导出仅本地。
- 版本不可覆盖或覆盖有审计：❌ 覆盖无审计（`edited` 只标「改过」，不存旧值）。

---

## 10. 行为护栏

### 10.1 护栏总表

| 机制 | 作用 | 触发条件 | 失败行为 | 可配置 | 状态 |
|---|---|---|---|---|---|
| 数据范围过滤 | 防横向越权 | 每次查询/工具调用 | 空结果 / 404 | 否（由角色决定） | ✅ |
| 内容可见性 | 经理不看沟通内容 | 经理调用 `list_recent_visits` / `search_customer_notes` / 审阅页 | 返回频次 + 说明 | 否 | ✅ |
| 显式入库确认 | 防模型产物污染检索 | 纪要/简报/资料入库 | 保持未入库 | 否 | ✅ |
| 迭代上限 | 防 Agent 死循环 | 超过 6 轮 | 移除工具强制收尾 | 是（`agent_max_iterations`） | ✅ |
| 结果截断 | 防 token 爆炸 | 单结果 >4000 字 / 列表 >30 条 | 截断 + 标注 | 否（常量） | ✅ |
| 前置校验 | 防无效调用 | 必填缺失 / 枚举非法 | 返回 error 让模型澄清 | 否 | ✅ |
| 超时与重试 | 防界面卡死 | 60s 无响应 / 429 / 5xx | 可读错误，不落库 | 是（`LLM_TIMEOUT` / `LLM_MAX_RETRIES`） | ✅ |
| 结构化校验 | 防脏数据入库 | JSON 非法 / 字段不符 | `{"error"}`，不写表 | 否 | ✅ |
| 向量空间校验 | 防混用不同模型向量 | 索引指纹 ≠ 当前后端 | 跳过向量召回，只用 BM25，侧栏告警 | 否 | ✅ |
| 审计 | 事后追溯 | 每次模型调用 | 写 `data/audit/*.jsonl`；失败仅告警 | 否 | ✅ |
| 内容过滤 | 拦截违规表述 | — | — | — | ❌ 明确不做（D-002） |
| 频率限制 | 防刷/防成本失控 | — | — | — | ❌ 未实现（G-03） |
| 调用去重 | 防同参数重复调用 | — | — | — | ❌ 未实现（G-03） |
| 人工接管 | 低置信度转人工 | — | — | — | ❌ 未实现（单机场景无接管方） |
| 回放保护 | 防重复发送 | — | — | — | 不适用（无对外发送） |

### 10.2 两级人工介入

| 级别 | 适用操作 | 交互方式 | 留痕 | 时效 |
|---|---|---|---|---|
| 轻（确认） | 纪要/简报加入向量库、删除记录 | 会话内按钮点击，一次一条 | `chunk` 行 + 界面状态 | 即时 |
| 重（确认门） | **当前无适用操作**（无对外发送/批量分发） | — | — | — |

分界原则：**是否产生对外影响 / 是否难以回滚**。当前产品没有对外通道，故只有轻级；未来若加「分享给经理/导出给客户」，必须新增逐条确认门并留记录。

### 10.3 确认点与 Model Story 的对应

| Model Story | 确认点 | 门控类型 | 拒绝后的行为 |
|---|---|---|---|
| 6.1 拜访简报 | 简报生成后是否加入向量库 | 轻 | 保持未入库，可随时补加 |
| 6.2 拜访纪要 | 「确认入库」按钮 | 轻 | 记录可查，但不参与语义检索 |
| 6.5 资料导入 | 上传即入库（管理员权限即确认） | 轻（权限门） | 无权限者 403 |
| 6.6 我的数据导出 | 无确认（本地导出，仅代表） | 无 | — |
| 删除类操作 | 二次确认按钮 | 轻 | 取消即不删 |

### 10.4 降级与兜底

| 场景 | 降级行为 | 用户可见提示 | 是否阻断 |
|---|---|---|---|
| 无 API Key | 离线提示，不生成不落库 | 「未配置 API Key，当前为离线降级输出」 | 是（生成类功能） |
| 模型超时/限流 | 报错，保留输入 | 具体超时秒数 / 429 提示 | 是（单次操作） |
| bge 加载失败 | 检索退化：本次仅 BM25（不混用哈希向量） | 侧栏「语义模型未加载，正在用哈希向量」 | 否 |
| Chroma 不可用 | 纯 Python 暴力余弦 + BM25 | 侧栏向量状态 | 否 |
| 索引滞后/不一致 | 跳过向量召回或补扫 | 侧栏 ⚠ + 文案 | 否 |
| rerank 失败 | 原序返回 | 无（仅日志） | 否 |
| ASR 不可用 | 隐藏录音入口 | 具体原因（未开启/无 Key） | 否（可粘贴） |
| SQLite 锁 | 等待最多 30s | 报错 | 是（写操作） |

---

## 11. 失败模式目录

| 编号 | 失败模式 | 严重度 | 触发条件 | 预防 | 检测 | 当前状态（2026-11-29） |
|---|---|:---:|---|---|---|---|
| FM-01 | 代表看到他人客户/拜访 | 🔴 | 查询漏传 scope、端点未校验 | `scope_for` 统一入口 + 查询层过滤 + 404 | api_smoke 越权用例 | ✅ 已缓解；用例未进 CI（G-01） |
| FM-02 | 经理读到沟通内容 | 🔴 | 新增页面/工具漏用 `can_read_content` | 双点校验 + 页面文案 | 代码评审；无自动用例 | ⚠️ 部分缓解（G-02） |
| FM-03 | 回答编造出处/无依据作答 | 🔴 | 检索为空、模型自由发挥 | prompt 强制引用 + 检索为空明示 | 30 题溯源评测 | ⚠️ 96.7%（29/30），未进 CI |
| FM-04 | 原始记录被静默改写 | 🔴 | 解码丢字节、编辑逻辑覆盖 | 原样入库；严格/宽松解码比对 | `eval_fidelity.py` | ⚠️ 脚本可用，未接 CI、无语料目录约定 |
| FM-05 | 模型产物被当事实检索 | 🟡 | 自动入库 | 显式确认入库（R3） | 代码路径 + 界面状态 | ✅ 已缓解 |
| FM-06 | 向量空间不一致导致排序失真 | 🟡 | 换模型/降级后未重建 | 指纹校验：不一致则跳过向量、只用 BM25 | 侧栏告警 + 写入拒绝 | ✅ 已缓解（[index_sync.py:32-54](../../visit-copilot/src/index_sync.py#L32-L54)） |
| FM-07 | 模型服务不可用/超时 | 🟡 | 断网、限流、Key 失效 | 60s 超时、2 次重试、可读错误 | 审计日志 error | ⚠️ 单供应商，无自动切换（G-10） |
| FM-08 | 成本失控 | 🟡 | 长原文、多轮工具、批量生成 | 结果截断、历史裁剪、成本入审计 | 审计 `cost` 字段；无聚合看板 | ⚠️ 部分（G-05） |
| FM-09 | 录音/原文外发不可控 | 🟡 | ASR 走云端 | 音频只在内存、不落盘；侧栏明示「转写走云端」 | 配置可见 | ⚠️ 部分（内容仍离开本机） |
| FM-10 | 越权写（经理改数据） | 🟡 | 新增写入口漏 `require_editor` | `can_edit_business` + 403 | api_smoke | ✅ 已缓解（用例未进 CI） |
| FM-11 | 未入库记录「搜不到」被当成丢数据 | 🟢 | 用户不理解入库语义 | 界面「已入库/未入库」+ 说明 | 文案 | ✅ 已缓解 |
| FM-12 | 默认口令 / 弱口令 | 🔴 | 首次建库账号均为 `123456` | 改密功能；默认账号仅演示 | 无强制改密 | ⚠️ 未缓解（G-11） |
| FM-13 | 单机数据丢失（磁盘/误删） | 🔴 | 无自动备份 | `data/` 打包备份 | 无 | ❌ 未缓解 |
| FM-14 | 并发写 SQLite 锁 | 🟢 | 多实例/多人同时写 | 30s busy timeout | 报错日志 | ✅ 已缓解 |
| FM-15 | 删除无回收站（误删不可恢复） | 🟡 | 用户误点删除 | 按钮确认 | 无 | ❌ 未缓解（G-09） |

---

## 12. 服务与降级链

### 12.1 主业务链

| 顺序 | 供应商/模型 | 用途 | 为什么在这个位置 | 失败切换 |
|:---:|---|---|---|---|
| 1 | DeepSeek（`deepseek-chat`，OpenAI 兼容） | 简报、纪要、问答、Agent | 中文与结构化输出稳定、价格低、兼容协议便于换 | ❌ 无自动切换；改 `LLM_*` 重启生效 |
| 2 | 任意 OpenAI 兼容服务（Qwen/GLM/本地） | 同上 | 协议一致，改配置即换 | 手动，非运行时 fallback |

证据：[config.py:28-36](../../visit-copilot/src/config.py#L28-L36)、[llm.py:39-51](../../visit-copilot/src/llm.py#L39-L51)。

### 12.2 多模态链

| 顺序 | 引擎 | 能力 | 启用条件 | 备注 |
|:---:|---|---|---|---|
| 1 | 硅基流动 `FunAudioLLM/SenseVoiceSmall`（OpenAI 兼容 `/audio/transcriptions`） | 实时语音转文字 | `ASR_MODE=api` + `ASR_API_KEY` | 音频只在内存按段发送，不落盘（[config.py:63-79](../../visit-copilot/src/config.py#L63-L79)） |
| — | 本地 Whisper | — | 未实现 | 已否决（D-014），翻案条件：云端成本/延迟不可接受 |

### 12.3 存储与记忆

| 类型 | 用途 | 生命周期 | 备份/恢复 |
|---|---|---|---|
| SQLite `visit_copilot.db` | 业务真相源 | 永久 | 复制 `data/`；有 `.bak` 使用痕迹，无自动备份 |
| Chroma `data/chroma/` | 向量索引 | 可重建 | `scripts/reindex.py` / `rebuild_vectors.py` |
| 审计 `data/audit/*.jsonl` | 调用留痕 | 永久（无清理） | 随 `data/` 备份 |
| 本地 bge 模型缓存 | 向量化 | 跟随环境 | 重装/重下 |

### 12.4 降级策略

| 依赖 | 不可用时 | 用户可见影响 | 是否阻断主流程 |
|---|---|---|---|
| DeepSeek API | 报错或离线提示 | 不能生成简报/纪要、不能问答 | 是 |
| bge 模型 | 仅 BM25（不混用哈希） | 召回下降，结果仍准确 | 否 |
| Chroma | 暴力扫描 | 大数据量变慢 | 否 |
| rerank API | 原序返回 | 精排无效果（默认本就 `off`） | 否 |
| ASR API | 录音入口不可用 | 只能粘贴/上传 | 否（仅语音路径） |
| 磁盘可写 | 无法落库 | 生成结果丢失 | 是 |

**单点风险**：DeepSeek 是唯一生成供应商；ASR 是唯一转写供应商；本地磁盘是唯一存储（无副本）。

---

## 13. 数据与 API 面

> 完整清单由 `scripts/inspect_db.py` / 代码生成；本节为摘要。

### 13.1 数据表

| # | 表 | 用途 | 关键字段 | 备注 |
|---|---|---|---|---|
| 1 | `app_user` | 账号与角色 | `username` `password_hash` `role` `manager_id` `active` | 密码 PBKDF2 12 万次 |
| 2 | `customer` | 客户档案 | `name` `hospital` `department` `focus` `owner_id` | `owner_id` 是隔离基石 |
| 3 | `visit` | 拜访记录/纪要 | `visit_date` `mode` `key_points` `todos` `next_steps` `raw_text` `edited` | `raw_text` 原样保存 |
| 4 | `visit_comment` | 经理/管理员点评 | `visit_id` `user_id` `content` | 仅 admin 可新增 |
| 5 | `brief` | 拜访简报 | `content`(JSON) `edited` | 含 `_refs` / `_visits` |
| 6 | `chunk` | 检索分块 | `doc_name` `doc_type` `page` `content` `vec` `customer_id` | `customer_id=NULL` 为公共 |
| 7 | `setting` | 键值设置 | `key` `value` | 索引指纹等 |
| 8 | `chat_session` | 问答会话 | `title` `user_id` `updated_at` | 仅本人可见 |
| 9 | `chat_message` | 会话消息 | `role` `content` `trace` | trace 为 Agent 步骤 JSON |

索引：`idx_user_manager`、`idx_comment_visit`、`idx_chunk_doc`、`idx_chunk_type`、`idx_visit_customer`、`idx_brief_customer`、`idx_visit_date`、`idx_chat_msg_session`、`idx_chat_session_updated`（[db.py:32-143](../../visit-copilot/src/db.py#L32-L143)）。

### 13.2 枚举

| 枚举 | 值 | 用途 | 变更影响 |
|---|---|---|---|
| `app_user.role` | `admin` / `manager` / `rep` | 权限与菜单 | 新增角色需同步 `ROLES`、`nav.PAGES`、`scope_for`、`can_*` 四处；漏一处即越权 |
| `chunk.doc_type`（公共） | `faq` / `template` / `policy` / `competitor` / `training` / `other` | 知识库分类与过滤 | 新增需同步 `tools._DOC_TYPES` 与入库 UI |
| `chunk.doc_type`（私有） | `customer_profile` / `visit_note` / `brief` | 客户画像、纪要、简报 | 必须在「我的数据」分组与导入白名单里登记 |
| `chat_message.role` | `user` / `assistant` | 消息类型 | 低风险 |
| 拜访方式 `mode` | 线下拜访 / 电话 / 会议（自由文本） | 记录与统计 | **未做枚举校验**，统计时需容错 |

### 13.3 存储

| 存储 | 用途 | 一致性要求 | 容量/保留 |
|---|---|---|---|
| SQLite | 业务真相源 | 强一致（WAL/事务） | 单机，长期保留 |
| Chroma | 向量召回 | 最终一致（可重建） | 跟随 chunk 数 |
| JSONL 审计 | 调用留痕 | 追加写 | 长期保留，无清理 |

### 13.4 API 面

| # | 路由模块 | 前缀 | 用途 | 端点数 |
|---|---|---|---|---|
| 1 | system | `/health` | 健康检查 | 1 |
| 2 | auth | `/auth/login`、`/me` | 登录、当前身份 | 2 |
| 3 | customers | `/customers` | 列表/详情/新增 | 3 |
| 4 | visits | `/visits/brief`、`/visits/brief/stream`、`/visits/minutes`、`/visits/minutes/stream` | 生成（同步 + SSE） | 4 |
| 5 | knowledge | `/kb/search`、`/kb/ingest` | 检索、入库 | 2 |
| 合计 | — | — | — | **12** |

### 13.5 认证与白名单

| 路径 | 为什么免认证 | 风险 |
|---|---|---|
| `POST /auth/login` | 登录入口 | 无速率限制，可被撞库（G-04） |
| `GET /health` | 探活 | 泄露用户数（`users` 字段） |
| `GET /docs`、`/openapi.json`、`/redoc` | FastAPI 默认开启 | 暴露接口结构；生产应关闭（G-04） |

规则：白名单必须精确路径，不得按前缀放行；当前实现是「显式依赖 `current_user`」，未列出的一律要认证，属 fail-closed，但框架级文档路由是例外。

### 13.6 Schema 演进

| 方式 | 适用场景 | 回滚方式 |
|---|---|---|
| `CREATE TABLE IF NOT EXISTS` + `_migrate()` 补列 | 加字段、加索引 | 从 `.bak` 恢复（手工） |
| 重建索引脚本 | 换 embedding 模型/维度 | 用旧模型重建 |
| 无版本号迁移表 | — | 无自动回滚（G-12） |

---

## 14. 技术架构与开关

### 14.1 技术栈

| 层 | 选型 | 版本 | 理由 |
|---|---|---|---|
| 语言 | Python | 3.11+ | 生态与部署一致 |
| 界面 | Streamlit | 见 `requirements.txt` | 单机双击即用，非 IT 用户友好 |
| Agent | 手写 Function Calling 循环 | — | 可控、可审计、依赖少 |
| 模型 | DeepSeek（OpenAI 兼容） | `deepseek-chat` | 中文/结构化/价格 |
| 检索 | bge-small-zh-v1.5 + Chroma + BM25 + RRF（+可选 rerank） | — | 语义 + 关键词互补 |
| 存储 | SQLite | 内置 | 零部署、单文件备份 |
| API | FastAPI | 见 `requirements.txt` | 预留多人/云端 |
| 部署 | 本地运行（`start.bat` / Streamlit） | — | 数据不出本机（除模型/ASR 调用） |
| 评测 | 自研 pytest 风格脚本（非 pytest） | — | 依赖少 |
| 可观测 | loguru + JSONL 审计 + 可选 OTel | — | 默认零影响 |

### 14.2 功能开关

| 开关 | 作用 | 默认值 | 谁能改 | 影响面 |
|---|---|---|---|---|
| `RERANK_MODE` | `api` / `off` 精排 | `off` | 部署者 | 检索排序；实测当前标注集上 rerank 反而降指标（见 15.4） |
| `EMBEDDING_BACKEND` | `auto` / `bge` / `hash` | `auto` | 部署者 | 向量质量；切换需重建索引 |
| `VECTOR_BACKEND` | `auto` / `chroma` / `brute` | `auto` | 部署者 | 召回性能 |
| `ASR_MODE` | `api` / `off` | `api`（无 Key 时不可用） | 部署者 | 录音入口可见性 |
| `HF_OFFLINE` | 只用本地缓存 | `true` | 部署者 | 启动稳定性（关掉会联网校验） |
| `TELEMETRY_ENABLED` | OTel tracing | 未设置（关） | 部署者 | 仅观测，不改行为 |
| `VISITCOPILOT_BOOTSTRAP` | 云端演示数据引导 | 见 `bootstrap.py` | 部署者 | 首次启动是否灌演示数据 |
| `AGENT_MAX_ITERATIONS` | 迭代上限 | 6 | 部署者 | 成本/延迟 vs 完成度 |

### 14.3 阈值配置

| 阈值 | 默认值 | 依据 | 调整条件 |
|---|---|---|---|
| 分块大小 / 重叠 | 400 字 / 80 字 | 500 会因前缀越界被截断（[ingest.py:26-30](../../visit-copilot/src/ingest.py#L26-L30)） | 换模型上下文或加长前缀时 |
| 向量召回 / BM25 召回 | 8 / 8 | 覆盖 top5 的 3 倍候选 | 标注集召回不足时加大 |
| RRF 常数 | 60 | 常规经验值 | 消融实验后可调 |
| 最终 `top_k` | 5 | 简报 5 条资料足够，过多反而稀释 | 用户反馈资料不足时 |
| Agent 迭代 | 6 | 见 7.7 | 工具数增加时 |
| LLM 超时 / 重试 | 60s / 2 | SDK 默认 600s 不可接受 | 网络差/模型慢时 |
| 历史回放 | 8 条 / 1500 字 | 控制 token | 多轮追问体验不足时 |
| 工具结果 | 4000 字 / 30 条 | 防 token 爆炸 | 工具返回结构化不足时 |
| 令牌有效期 | 86400s | 一天一登 | 有刷新机制后延长 |
| SQLite 锁等待 | 30s | 并发写实测 | 多实例部署时 |
| 待办提醒提前 | 7 天 | 一周工作节奏 | 用户反馈时 |

### 14.4 环境变量

| 变量 | 用途 | 必填 | 敏感级别 |
|---|---|---|---|
| `DEEPSEEK_API_KEY` | 模型调用 | 是（否则离线） | 🔴 密钥，不入文档明文 |
| `LLM_PROVIDER` / `LLM_MODEL` / `LLM_BASE_URL` | 模型切换 | 否 | 🟢 |
| `LLM_TIMEOUT` / `LLM_MAX_RETRIES` | 超时与重试 | 否 | 🟢 |
| `EMBEDDING_MODEL` / `EMBEDDING_MODEL_PATH` / `EMBEDDING_BACKEND` | 向量化 | 否 | 🟢 |
| `VECTOR_BACKEND` / `CHROMA_COLLECTION` | 向量库 | 否 | 🟢 |
| `RERANK_MODE` / `RERANK_API_KEY` / `RERANK_API_BASE` / `RERANK_API_MODEL` | 精排 | 否 | 🔴（Key） |
| `ASR_MODE` / `ASR_API_KEY` / `ASR_BASE_URL` / `ASR_MODEL` / `ASR_LANGUAGE` / `ASR_SEGMENT_SECONDS` / `ASR_MIN_SEGMENT_SECONDS` / `ASR_SILENCE_MS` / `ASR_MIN_RMS` / `ASR_TIMEOUT` | 语音转写 | `ASR_API_KEY` 为是（用录音时） | 🔴（Key） |
| `API_SECRET_KEY` / `API_TOKEN_TTL` | HTTP 鉴权 | 否（留空则临时密钥） | 🔴 |
| `DATA_DIR` | 数据根目录 | 否 | 🟢 |
| `TODO_REMIND_DAYS` / `AGENT_MAX_ITERATIONS` | 行为阈值 | 否 | 🟢 |
| `TELEMETRY_ENABLED` / `OTEL_EXPORTER_OTLP_ENDPOINT` | tracing | 否 | 🟢 |
| `HF_OFFLINE` | 离线加载模型 | 否 | 🟢 |

### 完成判据自检

- 每个开关能回答「关掉后还能不能用」：✅（rerank/asr/telemetry 关闭均不阻断核心链路；关掉模型 Key 则生成不可用，属预期）。
- 阈值有依据：✅ 大部分有；时延 40s 与成本红线属估算，已在 3.5 注明。
- 敏感配置不落文档明文：✅。

---

## 15. 评测体系

### 15.1 门禁架构

| 门禁组 | 层级 | 测试项数 | 是否调用模型 | 失败规则 |
|---|---|:---:|:---:|---|
| CI：检索评测 | L1 确定性 | 18 条 query（本次运行） | 否（仅 embedding） | `--min-ndcg 0.45`，低于即退出码 1、阻断（[eval.yml:61-63](../../.github/workflows/eval.yml#L61-L63)） |
| CI：生成质量（有 Key 时） | L2 模型判分 | 8 题 | 是 | 忠实度 <0.7 或引用率 <0.9 即退出码 1（[eval_quality.py:107-115](../../visit-copilot/scripts/eval_quality.py#L107-L115)） |
| 手动：溯源率 | L2 | 30 题 | 是 | <90% 退出码 1；**未进 CI** |
| 手动：保真度 | L0 | 语料目录内文件 | 否 | <100% 退出码 1；**未进 CI** |
| 手动：API 冒烟 | L0 | 12 项断言 | 否 | 任一失败退出码 1；**未进 CI** |

原则：确定性层失败即阻断；模型判分层不单独卡发布——**现状违背**：质量评测（模型判分）在有 Key 时会阻断 CI（G-13）。

### 15.2 场景资产

| 资产 | 规模 | 覆盖什么 | 维护者 |
|---|---|---|---|
| 行为轨迹 | 无独立资产 | 工具轨迹断言 | — |
| 路由 | 无（无路由层） | — | — |
| 协议 | 无 | 多轮行为约束 | — |
| 检索/知识 | 脚本内置 gold query（日志记录 18 条） | Recall@5 / MRR@10 / nDCG@5，三文档 | 工程 |
| 溯源 | 30 题问答集 | 是否带库内引用 | 工程 |
| 保真度 | 语料目录 | 上传 → 展示逐字一致 | 工程 |
| 回归基线 | **无** | — | —（G-01） |

### 15.3 判官政策

| 项 | 规则 |
|---|---|
| 判官分数是否卡发布 | **现状：是**（有 Key 时 CI 阻断）→ 应改为「只报告」 |
| 启用门槛 | 未定义（无样本量/一致率门槛） |
| 单次调用上限 | 8 题（`--limit 8`） |
| 判官模型配置 | **与业务模型同源（DeepSeek）**，违背「判官独立于业务模型」，结论偏乐观（G-13） |

### 15.4 阈值与「双绿」

| 指标 | 阈值 | 当前值 | 口径 |
|---|---|---|---|
| Recall@5（hybrid，无精排） | ≥0.90 | **0.944** | 18 题，[eval_retrieval.log:365-369](../../visit-copilot/data/eval_retrieval.log#L365-L369) |
| MRR@10（hybrid，无精排） | ≥0.85 | **0.889** | 同上 |
| nDCG@5（hybrid，无精排） | ≥0.45（CI） | **0.583** | 同上 |
| nDCG@5（hybrid + rerank） | ≥0.45 | **0.536** | 同 log 541 行；**加精排反而下降** |
| 答案可溯源率 | ≥90% | **96.7%（29/30）** | [eval_traceability.log:36](../../visit-copilot/data/eval_traceability.log#L36) |
| 生成忠实度 | ≥0.70 | **1.0**（8 题） | [eval-quality.json](../../product/metrics/eval-quality.json)（2026-11-28） |
| 引用率 | ≥0.90 | **1.0**（8 题） | 同上 |
| 原始记录保真度 | 100% | 待跑（无语料基线） | 脚本口径 |

「双绿」：关键能力至少两条线同时达标才算通过——检索（召回 + nDCG）与生成（忠实度 + 引用率）。共识：**精排默认保持 `off`，直到有证据表明在真实语料上增益**。

### 15.5 回归基线

| 样本 | 内容 | 标准答案 | 修订日期 |
|---|---|---|---|
| — | **尚未建立** | — | — |

新增条件（需求）：某样本在某次版本更新后通过率下降超过 **10%** 即加入回归基线；当前无自动追踪，靠人工比对日志。

### 15.6 CI 状态

| 项 | 现状 | 缺口 |
|---|---|---|
| 是否接入 CI | ✅ 检索评测；质量评测条件执行 | 溯源/保真/冒烟未接入 |
| 门禁依据 | 退出码（`--min-ndcg 0.45`） | 无报告比对、无基线 diff |

### 完成判据自检

- 每条红线有对应评测用例：❌ R1 有、R2/R3/R4/R5 无自动化。
- 门禁是「失败即阻断」：⚠️ 检索是；质量评测也会阻断（应改为报告）。
- 判官分数不单独卡发布：❌ 正在卡。

---

## 16. 风险与完成度

### 16.1 风险矩阵

| 风险 | 影响 | 概率 | 缓解 | 当前状态 | 负责人 |
|---|:---:|:---:|---|---|---|
| 指标不可采集，无法证明价值 | 🔴 | 高 | 补埋点（G-05） | ❌ 未启动 | 产品负责人 |
| 无自动化回归，越权/保真靠人肉 | 🔴 | 中 | 把 api_smoke/保真/溯源接入 CI | ⚠️ 部分 | 工程 |
| 单模型供应商（DeepSeek）中断 | 🟡 | 中 | 配置化切换 + 文档化备用 Key | ⚠️ 部分 | 工程 |
| 模型产物质量波动 | 🟡 | 高 | 采纳率 + 溯源评测 + 显式入库 | ⚠️ 部分 | 产品负责人 |
| 真实资料不到位，检索含金量低 | 🟡 | 高 | 演示数据先跑通；资料随到随入库 | ⚠️ 进行中 | 产品负责人 |
| 默认口令 + 无改密强制 | 🔴 | 中 | 首次登录强制改密 | ❌ 未做 | 工程 |
| 单机数据无备份 | 🔴 | 低 | 自动打包备份 | ❌ 未做 | 工程 |
| ASR 云端外发（内容离开本机） | 🟡 | 中 | 界面明示 + 可 `ASR_MODE=off` | ✅ 已提示 | 产品负责人 |
| 知识库文档无法删除 | 🟡 | 高 | P1 补齐 | ❌ 未做 | 工程 |

### 16.2 阶段与完成度

| 阶段 | 时间 | 内容 | 状态 | 完成度 |
|---|---|---|---|---|
| M0 产品定义 | 2026-11-15 | PRD v0.1 | ✅ | 100%（口径：评审通过） |
| M1 数据冷启动 | 2026-11-16 | 知识库链路 + 30 题溯源 ≥90% | ✅ | 100%（口径：30 题实测 96.7%） |
| M2 MVP | 2026-11-16 | 客户/简报/纪要/知识库/问答 | ✅ | 100%（按 FR 验收项） |
| M3 内测 | 2026-11-18 | 自用 + 3 位同事试用 | ⚠️ | 60%（口径：无周省时实测，仅自用） |
| M4 迭代（检索/角色/ASR） | 2026-11-19～25 | bge+Chroma+rerank、三角色、ASR、我的数据 | ✅ | 95%（口径：模块表 ✅ 项 / 总项） |
| M5 指标与门禁 | 2026-11-29 起 | 埋点、回归基线、CI 补齐 | ❌ | 10%（口径：缺口关闭数 / 缺口总数） |

历史阶段保留为快照；当前状态以第 4 章为准。

### 16.3 缺口清单

| # | 缺口 | 影响 | 归属 | 计划 |
|---|---|---|---|---|
| G-01 | 溯源/保真/冒烟未进 CI；无回归基线 | 红线退化无法自动发现 | 工程 | 下个迭代接入 3 条门禁 |
| G-02 | 越权用例仅 API 层，页面与 Agent 层无自动化 | R2 只能靠代码评审 | 工程 | 补 AppTest 角色用例 |
| G-03 | 工具注册表缺角色/副作用/预算/门控字段；无工具数断言；无限频/去重 | 清单漂移、成本失控 | 工程 | 扩展注册表 + 断言 + 预算 |
| G-04 | HTTP 层无 HTTPS/限流；`/docs` 公开；前端未使用 API | API 只能内网调试 | 工程 | 生产化前关闭 docs + 加限流 |
| G-05 | NSM 与反指标未埋点（无按周计数、无采纳率统计、无成本看板） | 无法证明价值 | 产品 + 工程 | 按 tracking-spec 待补清单执行 |
| G-06 | 知识库文档无删除与级联清理 | 知识库只能增不能减 | 工程 | P1（roadmap 已列） |
| G-07 | 导出无留痕 | 无法回答「谁导出过」 | 工程 | 加轻量操作日志 |
| G-08 | 产物覆盖式保存，无历史版本 | 误改不可恢复 | 工程 | 版本快照或软删除 |
| G-09 | 删除无回收站 | 误删不可恢复 | 工程 | 软删除 + 恢复入口 |
| G-10 | 模型单供应商、无自动 failover | 中断即不可用 | 工程 | 备用模型配置 + 健康检查 |
| G-11 | 默认口令 `123456`、无强制改密 | 本地多账号场景风险 | 工程 | 首登强制改密 |
| G-12 | 无迁移版本表、无自动回滚 | 升级只能手工恢复 | 工程 | 迁移编号 + 备份钩子 |
| G-13 | 判官与业务同模型；模型判分阻断发布 | 评测结论偏乐观、发布被主观分数卡 | 产品 | 改「只报告」+ 独立判官 |

---

## 17. 附录

### 17.1 术语表

| 术语 | 定义 | 首次出现 |
|---|---|---|
| 简报（Brief） | 拜访前生成的结构化准备材料（6 字段） | 第 1 章 |
| 纪要（Minutes） | 拜访后整理的结构化记录 + 待办 + 下一步 | 第 1 章 |
| 原始记录（raw_text） | 用户上传/粘贴/转写的拜访文本，原样保存 | 第 2 章 R4 |
| 溯源率 | 回答中带「文档名 + 位置」引用的比例 | 第 3 章 |
| 私有分块 | `chunk.customer_id` 非空的客户专属分块 | 第 6 章 |
| Persona | 角色配置：视角 prompt + 数据范围 + 内容可见性 | 第 5 章 |
| 确认入库 | 用户显式把模型产物写入向量库的动作 | 第 9 章 |
| RRF | 多路检索倒数排名融合 | 第 7 章 |

### 17.2 速查表

- 工具：7 个，全部只读（8.1）。
- 表：9 张（13.1）。
- 路由：12 个端点（13.4）。
- 评测：4 个脚本 + 1 个 CI workflow（15.1）。

### 17.3 修订历史

| 版本 | 日期 | 变更 | 作者 |
|---|---|---|---|
| v1.0 | 2026-11-16 | MVP 正式版（按 FR 编号组织） | 产品负责人 |
| v2.0 | 2026-11-29 | 按 AIPF 重构：补红线/NSM/权限矩阵/Model Story/护栏/失败模式/降级链/API 面/评测/证据索引；状态与代码对齐；新增 13 项缺口 | 产品负责人 |

### 17.4 证据索引

| # | 口径/事实 | 数值/结论 | 证据位置 |
|---|---|---|---|
| 1 | 准备与复盘耗时 | 30–60min / 15–20min | `product/discovery/user-personas.md:11-12` |
| 2 | 角色数据范围 | admin=None / manager=subordinate_ids / rep=[uid] | `visit-copilot/src/auth.py:102-117` |
| 3 | 内容可见性 | 仅 rep/admin 可读沟通内容 | `visit-copilot/src/auth.py:125-132` |
| 4 | 菜单与角色 | rep 4 项 / manager 4 项 / admin 6 项 | `visit-copilot/src/ui/nav.py:16-37` |
| 5 | Agent 迭代上限 | 6 | `visit-copilot/src/config.py:89-90` |
| 6 | 工具数 | 7，全部只读 | `visit-copilot/src/tools.py:211-293` |
| 7 | 工具结果上限 | 4000 字 / 30 条 / 待办 50 条 | `visit-copilot/src/tools.py:15-18`、`141-159` |
| 8 | 分块参数 | 400 字 / 重叠 80 | `visit-copilot/src/ingest.py:26-30` |
| 9 | 检索参数 | 向量 8 / BM25 8 / RRF 60 / top5 | `visit-copilot/src/rag.py:55-58` |
| 10 | 精排默认值 | `off` | `visit-copilot/src/config.py:57-61` |
| 11 | 检索实测 | hybrid 0.944 / 0.889 / 0.583；+rerank 0.917 / 0.880 / 0.536 | `visit-copilot/data/eval_retrieval.log:365-369,541-544` |
| 12 | 溯源率 | 96.7%（29/30） | `visit-copilot/data/eval_traceability.log:36` |
| 13 | 生成质量 | 1.0 / 1.0 / 1.0（8 题，2026-11-28） | `product/metrics/eval-quality.json` |
| 14 | CI 门禁 | `--no-rerank --min-ndcg 0.45` | `.github/workflows/eval.yml:61-67` |
| 15 | 审计字段 | ts/module/model/usage/cost/latency_ms，无原文 | `visit-copilot/src/llm.py:78-113` |
| 16 | 令牌 | HMAC-SHA256，TTL 86400 | `visit-copilot/src/security.py:46-70` |
| 17 | 纪要入库语义 | 生成返回 `indexed: False`，显式 `index_visit` | `visit-copilot/src/service.py:114-141` |

### 17.5 待复核项

| # | 项 | 当前口径 | 冲突/疑问 | 复核人 |
|---|---|---|---|---|
| 1 | 检索标注集条数 | 日志记录 18 条 | 脚本内定义条数与日志不一致（疑为版本差异） | 工程 |
| 2 | 精排是否增益 | 本次实测 nDCG 0.583 → 0.536 | 与「rerank 应提升排序」的预期相反；需换更大标注集复核 | 工程 |
| 3 | NSM 基准省时 | 简报 45min / 纪要 17min（中位数假设） | 无实测；若真实值更低，NSM 目标需下调 | 产品 |
| 4 | 时延红线 40s | 主观假设 | 无用户实测；应改为实测 P95 后标定 | 产品 |
| 5 | M3 内测完成度 60% | 仅自用，无「周省时」实测 | 与旧 PRD M3 出口条件（人均省 ≥3h）差距 | 产品 |
| 6 | `visit_comment` 权限 | 仅 admin 可新增点评 | 旧文档写「地区经理点评」，实现已收窄；需确认意图 | 产品 |

---

## 18. 反模式自查

| # | 反模式 | 本文件状态 | 说明 |
|---|---|---|---|
| 1 | 状态多源 | ✅ 已避免 | 第 4 章为唯一状态表，16.2 只做历史快照 |
| 2 | 红线口号化 | ✅ 已避免 | 每条挂代码位置与违反动作 |
| 3 | 指标无因果 | ⚠️ 部分 | 输入指标已列，但未埋点（G-05） |
| 4 | 功能清单冒充需求 | ✅ 已避免 | 第 5 章功能收敛为 6 条 Model Story + 断言 |
| 5 | 权限靠提示词 | ✅ 已避免 | 服务端 scope + 双点内容拦截 |
| 6 | 评测不可门禁 | ⚠️ 部分 | 检索可门禁；溯源/保真未接入 |
| 7 | 清单手写 | ⚠️ 部分 | 工具/表/路由为人工核对，无生成断言（G-03） |
| 8 | 阈值无依据 | ⚠️ 部分 | 时延 40s、成本红线为估算，已标注 |
| 9 | 决策失忆 | ✅ 已避免 | 4.3 与决策账本双记录 |
| 10 | 文档即真相 | ⚠️ 部分 | 状态有证据列，但缺自动校验 |

---

## 19. 分阶段检查表状态

### S0 概念

- [x] 一句话定义
- [x] 问题量级（时间）
- [x] 5 条红线，每条有执行机制
- [x] NSM + 6 个候选排除 + 5 条反指标（阈值待实测标定）
- [x] 6 条 Model Story，含失败分支
- [x] 非目标 ≥ 3 条（6 条）

### S1 设计

- [x] 角色 × 工具 × 数据权限矩阵
- [x] 越权场景 ≥ 4 类（8 类）
- [x] Model Story 6 条，每条有验收断言
- [x] 架构链路 + 事件契约 + 运行上限
- [x] 工具清单含副作用/门控/上限/前置条件
- [x] 护栏总表 + 两级人工介入
- [x] 失败模式 ≥ 10 条（15 条）

### S2 上线

- [x] 降级链 + 单点风险标注
- [x] 数据/API 清单（人工核对，待生成断言）
- [x] 开关与阈值表
- [x] 评测门禁 + 场景资产 + 判官政策
- [x] 风险矩阵 + 缺口清单（13 项）
- [x] 证据索引覆盖关键数字

### S3 运营（每季度）

- [ ] 刷新红线与反指标阈值
- [ ] 刷新失败模式状态
- [ ] 刷新评测数字与门禁
- [ ] 复核待复核项（6 项）
- [ ] 更新修订历史与下次审查日期

---

> **维护者**：产品负责人
> **下次审查日期**：2026-12-29

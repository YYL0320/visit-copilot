# 产品管理账本（VisitCopilot）

本目录是「智能拜访工作台（VisitCopilot）」的**产品管理账本**，按 pm-workflow 框架组织，覆盖产品全流程的四个阶段：

```
A 洞察 ──► B 决策 ──► C 表达 ──► D 增长与验证
```

> 核心原则：**每一阶段的产物落进本目录才算完成，不是"聊完了"。** 决策必须有可追溯的留痕。

## 目录约定

| 目录 | 阶段 | 内容 |
|---|---|---|
| `discovery/` | A 洞察 | 竞品调研、用户画像、机会点清单 |
| `decisions/` | B 决策 + 横向 | 决策账本 `INDEX.md`（全程唯一记忆）、架构决策记录 ADR |
| `roadmap/` | B 决策 | 路线图与优先级排序 |
| `prd/` | C 表达 | 产品需求文档（按版本号归档） |
| `prototype/` | C 表达 | 可交互原型（与 prd 同版本号互锁） |
| `metrics/` | D 增长 | 指标口径词典与埋点规划 |
| `sync/` | 横向 | 评审纪要、周报、复盘 |

## 与代码仓库的关系

- 代码实现位于同级的 `visit-copilot/` 目录。
- PRD 的**源文件**是 `visit-copilot/docs/PRD.md`；`product/prd/` 下是**同版本号的归档副本**，用于产品管理视角的版本锁定（两者内容保持一致）。
- 本目录**只放产品管理资产，不放代码、不放密钥、不放敏感业务数据**。

## 当前状态

- 产品阶段：已实现 MVP + 多项超 MVP 能力（语义向量 + ChromaDB + rerank、实时 ASR、多角色 + 数据隔离、Function Calling Agent；详见 [roadmap](roadmap/roadmap.md)）。
- 账本建立日期：2026-11-18（本次为一次性补齐历史决策留痕）。
- 决策账本入口：见 [`decisions/INDEX.md`](decisions/INDEX.md)。

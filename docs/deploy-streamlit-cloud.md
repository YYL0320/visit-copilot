# 部署到 Streamlit Community Cloud（公开 live demo）

> 目标：访客点开链接即可试用，无需本地环境。
> 入口是仓库根的 `streamlit_app.py`（轻量依赖），**不是** `visit-copilot/app.py`。

## 0. 前置检查

- [ ] 代码已推到 GitHub（当前 remote：`https://github.com/YYL0320/-.git`）。
      **建议先把仓库改个正式名字**（GitHub → Settings → Rename，例如 `visit-copilot`），
      带 `-` 的仓库名不便分享，也不够专业。
- [ ] `.env`、`.streamlit/secrets.toml` 没有被提交（已在 `.gitignore`）。
- [ ] 准备好一个可用的 `DEEPSEEK_API_KEY`（公开展示会产生少量调用费用，建议设额度上限）。

## 1. 在 Streamlit Cloud 创建应用

1. 打开 <https://share.streamlit.io>，用 GitHub 账号登录并授权仓库。
2. **New app** → 选择仓库与分支（`main`）。
3. **Main file path** 填：`streamlit_app.py`
4. 展开 **Advanced settings**：
   - Python version：`3.12`（与本地 3.13 兼容的依赖范围；如遇依赖问题可换 3.11）
   - Secrets：粘贴下面内容（把 Key 换成你自己的）：

```toml
DEEPSEEK_API_KEY = "sk-xxxxxxxxxxxxxxxx"
VISITCOPILOT_BOOTSTRAP = "1"
```

5. 点 **Deploy**，等构建完成（首次约 3–6 分钟）。

## 2. 首次启动会发生什么

`streamlit_app.py` 会设置轻量运行参数，`app.py` 在首次请求时调用
`src/bootstrap.py` 幂等地补齐：

1. SQLite 表结构 + 5 个演示账号（`admin` / `manager` / `rep` / `rep2` / `rep3`，密码均为 `123456`）；
2. 3 个演示客户与 3 条拜访记录（挂在 `rep` 名下）；
3. `data/docs/` 的演示资料入库 + 向量重建。

之后写入 `data/.demo_bootstrap_done`，后续重启不重复执行。

> Cloud 的文件系统是临时的：应用休眠回收后会重置为「仓库内容 + 重新引导」，
> 这是预期行为，也意味着公开访客改的数据不会长期保留。

## 3. 云端与本地运行的差异（写进 README 时要说清楚）

| 能力 | 本地（完整依赖） | Cloud 轻量入口 |
|---|---|---|
| 检索 | bge 语义向量 + BM25 + RRF + 可选 rerank | 哈希向量 + BM25 + RRF（主力仍是 BM25） |
| 向量库 | ChromaDB | 暴力余弦扫描 |
| 实时录音转写 | 支持（streamlit-webrtc + ASR API） | 不支持（未装 webrtc，界面提示改用粘贴） |
| 数据持久化 | 本地 `data/` 长期保存 | 临时磁盘，休眠后重置 |

本地跑出的评测数字（Recall@5、溯源率等）是在完整 bge 配置下测的；云端 demo
只用于「点开即试」，不作为指标口径。

## 4. 部署后自检清单

- [ ] 打开公开链接，登录页三个角色卡片可点；
- [ ] `rep / 123456` 登录后能看到 3 个演示客户；
- [ ] 「智能问答」问一句「合规红线有哪些」能返回带出处的答案；
- [ ] 「我的数据 → 向量数据库」能看到 3 份公共资料已入库；
- [ ] 首页指标看板正常显示（时延/采纳率可能为 0，属正常，演示数据未被编辑）；
- [ ] 把链接回填到根 `README.md` 与 `visit-copilot/README.md` 的 badge/链接处。

## 5. 可选：在云端启用完整 bge 语义向量

免费实例内存有限，默认走哈希向量。若你确认实例能承受（安装 torch +
sentence-transformers，首次下载约 92MB 模型）：

1. 把仓库根 `requirements.txt` 换成 `visit-copilot/requirements.txt` 的内容
   （或追加 `sentence-transformers` / `chromadb`）；
2. Secrets 增加：
   ```toml
   EMBEDDING_BACKEND = "bge"
   VECTOR_BACKEND = "chroma"
   HF_OFFLINE = "false"
   ```
3. 重新部署并观察内存日志。若 OOM，回退到默认轻量配置即可。

## 6. 常见问题

- **构建失败：`openai` 版本冲突**：根 requirements 已锁 `openai<2`、`httpx<1`，不要放开。
- **登录后没有客户**：确认 Secrets 里有 `VISITCOPILOT_BOOTSTRAP = "1"`，并查看
  Manage app → Logs 是否有引导报错（模型 Key 未配置不影响造数）。
- **问答报「未配置 API Key」**：Secrets 的 `DEEPSEEK_API_KEY` 没生效，改完需
  Reboot app。
- **免费额度**：公开 demo 建议在 DeepSeek 控制台设置消费上限，避免被刷。

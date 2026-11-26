# 原型（Prototype）v1.0

> 阶段：C 表达 ｜ 与 `prd/v1.0` 同版本互锁

## 说明

本产品的「可交互原型」即**运行中的 Streamlit 应用**本身（`visit-copilot/app.py`），无需单独制作 HTML 静态原型——因为产品是轻工具，真实界面即可用于评审与交互验证。

## 运行方式

```bash
cd visit-copilot
python -m streamlit run app.py
# 浏览器打开 http://localhost:8501
```

## 原型覆盖的功能页

- 首页：统计概览 + 使用提示
- 客户档案：客户列表 → 客户详情（拜访简报 / 拜访历史）
- 拜访复盘：纪要生成唯一入口
- 知识库：上传、检索测试、问答（可溯源）

## 与 PRD 的对应

界面结构详见 `../prd/v1.0/PRD.md` 第 8 节；交互约定见 8.1 节。

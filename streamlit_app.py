"""Streamlit Community Cloud 入口（仓库根目录）。

为什么不直接把 `visit-copilot/app.py` 作为入口：
Community Cloud 会用**入口同目录**的 `requirements.txt` 装依赖。仓库根的这份
是轻量版（不装 torch / chromadb / streamlit-webrtc），避免免费实例在安装或加载
本地语义模型时超时/超内存；检索主力仍是 BM25 + 哈希向量 + RRF，功能完整可试。

本地开发请照旧使用 `visit-copilot/` 下的完整依赖与 `streamlit run app.py`。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent / "visit-copilot"
sys.path.insert(0, str(APP_DIR))

import streamlit as st

# 1) Cloud Secrets → 环境变量（必须在导入 src.config 之前）
try:
    for _key in st.secrets:
        _value = st.secrets[_key]
        if isinstance(_value, (str, int, float, bool)):
            os.environ.setdefault(str(_key).upper(), str(_value))
except Exception:  # 没有 secrets 是正常情况
    pass

# 2) 云端演示的默认运行参数（Secrets 里显式设置时以 Secrets 为准）
os.environ.setdefault("VISITCOPILOT_BOOTSTRAP", "1")
os.environ.setdefault("EMBEDDING_BACKEND", "hash")  # 不下载 92MB 语义模型
os.environ.setdefault("VECTOR_BACKEND", "brute")    # 不装 chromadb
os.environ.setdefault("HF_OFFLINE", "true")

# 3) 复用同一个应用入口
from app import main  # noqa: E402  (必须在环境变量就绪后导入)

main()

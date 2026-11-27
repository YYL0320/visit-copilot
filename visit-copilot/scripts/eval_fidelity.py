"""原始记录保真度评估：验证「上传文件 → 显示原始记录」逐字一致。

口径（product/metrics/tracking-spec.md）：显示内容 == 上传内容，目标 100%。

做法：用应用同款解码逻辑（`bytes.decode('utf-8-sig', errors='ignore')`，见
src/ui/pages/minutes.py 第 49 行）读取测试语料，判断是否无损（无字节被静默丢弃）。
对合法 UTF-8 文件，严格解码与宽松解码结果一致 → 逐字一致；对含非法字节的文件，
errors='ignore' 会丢字节 → 保真度下降。

用法：
    python scripts/eval_fidelity.py --dir data/samples
    python scripts/eval_fidelity.py --dir data/samples --json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Windows 控制台默认 GBK，✓/✗ 等符号会抛 UnicodeEncodeError；统一按 UTF-8 输出
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

_SUPPORTED = {".txt", ".md", ".markdown", ".csv"}


def _app_decode(data: bytes) -> str:
    """复刻应用读上传文件的逻辑（minutes.py）。"""
    return data.decode("utf-8-sig", errors="ignore")


def _strict_decode(data: bytes) -> str | None:
    """严格解码；失败返回 None（说明含无效 UTF-8 字节）。"""
    try:
        return data.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError:
        return None


def check_file(path: Path) -> dict:
    data = path.read_bytes()
    strict = _strict_decode(data)
    app = _app_decode(data)

    if strict is not None:
        # 合法 UTF-8：ignore 与 strict 结果一致 → 逐字一致
        lossless = strict == app
        dropped = 0
    else:
        # 含非法字节：errors='ignore' 会静默丢弃，用往返长度差估算丢弃字节数
        lossless = False
        dropped = max(0, len(data) - len(app.encode("utf-8")))

    return {
        "file": path.name,
        "lossless": lossless,
        "bytes": len(data),
        "chars": len(app),
        "dropped_bytes": dropped,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="原始记录保真度评估")
    ap.add_argument("--dir", default="data/samples", help="测试语料目录（默认 data/samples）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    base = Path(args.dir)
    if not base.is_dir():
        print(f"目录不存在：{base}")
        return 2

    files = sorted(p for p in base.iterdir() if p.suffix.lower() in _SUPPORTED and p.is_file())
    if not files:
        print(f"目录里没有支持的文本文件（{', '.join(sorted(_SUPPORTED))}）：{base}")
        return 2

    results = [check_file(p) for p in files]
    ok = sum(1 for r in results if r["lossless"])
    total = len(results)
    fidelity = ok / total

    if args.json:
        print(json.dumps(
            {"fidelity": fidelity, "ok": ok, "total": total, "files": results},
            ensure_ascii=False, indent=2,
        ))
        return 0

    print("=== 原始记录保真度 ===")
    print(f"  语料目录：{base}（{total} 个文件）")
    print(f"  保真度：{fidelity * 100:.1f}%（{ok}/{total} 逐字一致，目标 100%）")
    print()
    for r in results:
        mark = "✓" if r["lossless"] else "✗"
        extra = "" if r["lossless"] else f"（丢 {r['dropped_bytes']} 字节）"
        print(f"  {mark} {r['file']}　{r['bytes']}B → {r['chars']} 字{extra}")
    return 0 if fidelity == 1.0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

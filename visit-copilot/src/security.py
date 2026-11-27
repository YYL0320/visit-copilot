"""HTTP API 访问令牌：HMAC-SHA256 签名，不引入 JWT 依赖。

格式：`base64url(payload).base64url(signature)`，payload = {"uid": 1, "exp": 1730000000}。
- 签名密钥取 config.api_secret_key；留空时生成进程级临时密钥并告警（重启后旧令牌失效）
- 只做「谁在调用」的身份确认，数据范围仍由 auth.scope_for 在每次请求里现算，
  避免令牌里固化权限导致改了团队还看得到旧下属
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time

from loguru import logger

from .config import get_settings

_fallback_secret: str | None = None


def _secret() -> str:
    """取签名密钥；未配置时生成一次性的进程内密钥。"""
    global _fallback_secret
    key = (get_settings().api_secret_key or "").strip()
    if key:
        return key
    if _fallback_secret is None:
        _fallback_secret = secrets.token_hex(32)
        logger.warning(
            "API_SECRET_KEY 未配置，已生成临时密钥；服务重启后已签发的令牌全部失效"
        )
    return _fallback_secret


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def create_token(user_id: int, ttl: int | None = None) -> tuple[str, int]:
    """签发令牌，返回 (token, 有效期秒数)。"""
    expires_in = int(ttl or get_settings().api_token_ttl)
    payload = json.dumps(
        {"uid": int(user_id), "exp": int(time.time()) + expires_in},
        separators=(",", ":"),
    ).encode("utf-8")
    signature = hmac.new(_secret().encode("utf-8"), payload, hashlib.sha256).digest()
    return f"{_b64(payload)}.{_b64(signature)}", expires_in


def verify_token(token: str) -> int | None:
    """校验令牌，返回 user_id；签名不符或已过期返回 None。"""
    try:
        body, signature = token.split(".", 1)
        payload = _unb64(body)
        expected = hmac.new(_secret().encode("utf-8"), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(_unb64(signature), expected):
            return None
        data = json.loads(payload)
        if int(data["exp"]) < int(time.time()):
            return None
        return int(data["uid"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None

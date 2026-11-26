"""账号、角色与数据范围。

三个服务对象：
- admin   管理人员：看全公司，管账号、知识库、数据库
- manager 地区经理：看本团队代表的客户与拜访，做审阅和点评
- rep     医药代表：只管自己的客户，做简报、拜访、纪要

密码用 PBKDF2-HMAC-SHA256 加盐哈希，库里只存 `pbkdf2_sha256$迭代$盐$哈希`，
不存明文、也不引入第三方依赖（hashlib 标准库自带）。

数据范围统一由 `scope_for(user)` 给出：
- None      → 不限（管理人员）
- [id, ...] → 只看这些代表名下的客户与记录（代表本人 / 经理的团队成员）
"""
from __future__ import annotations

import hashlib
import hmac
import os

from . import db

# 角色元数据：界面文案、图标、数据范围说明都从这里取，避免到处散落字符串
ROLES: dict[str, dict] = {
    "admin": {
        "label": "管理人员",
        "icon": "▣",
        "desc": "全公司经营视角：客户资产、代表产出、知识库与账号",
        "scope": "全公司",
    },
    "manager": {
        "label": "地区经理",
        "icon": "◈",
        "desc": "本团队执行视角：代表进展、拜访质量、待办跟进",
        "scope": "本团队",
    },
    "rep": {
        "label": "医药代表",
        "icon": "✦",
        "desc": "个人工作台：我的客户、拜访简报、拜访复盘",
        "scope": "本人客户",
    },
}

ROLE_ORDER = ("admin", "manager", "rep")

# 默认密码只用于首次建库；登录后可在「账号管理」里改
DEFAULT_PASSWORD = "123456"

# 首次建库自动写入的演示账号（已经是真实用户库时不会覆盖任何东西）
_DEFAULT_USERS = [
    {"username": "admin", "display_name": "王敏", "role": "admin", "team": "总部 · 市场部"},
    {"username": "manager", "display_name": "李强", "role": "manager", "team": "华东一区"},
    {"username": "rep", "display_name": "张伟", "role": "rep", "team": "华东一区",
     "manager": "manager"},
    {"username": "rep2", "display_name": "陈静", "role": "rep", "team": "华东一区",
     "manager": "manager"},
    {"username": "rep3", "display_name": "刘洋", "role": "rep", "team": "华东一区",
     "manager": "manager"},
]

_ITERATIONS = 120_000


# ---- 密码 ----


def hash_password(password: str, iterations: int = _ITERATIONS) -> str:
    """生成 `pbkdf2_sha256$迭代次数$盐$哈希` 格式的密码串。"""
    if not password:
        raise ValueError("密码不能为空")
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """校验密码。格式不对或校验失败都返回 False，不抛异常。"""
    try:
        algo, iters, salt_hex, hash_hex = (stored or "").split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", (password or "").encode("utf-8"), bytes.fromhex(salt_hex), int(iters)
        )
        return hmac.compare_digest(digest.hex(), hash_hex)
    except (ValueError, TypeError):
        return False


# ---- 角色 ----


def role_label(role: str) -> str:
    return ROLES.get(role, {}).get("label", role or "未知角色")


def role_icon(role: str) -> str:
    return ROLES.get(role, {}).get("icon", "•")


def scope_for(user: dict | None) -> list[int] | None:
    """当前账号能看的数据范围。

    - 管理人员：None（全公司）
    - 地区经理：本人 + 名下在职代表
    - 医药代表：本人
    """
    if not user:
        return []
    role = user.get("role")
    uid = int(user["id"])
    if role == "admin":
        return None
    if role == "manager":
        return db.subordinate_ids(uid)
    return [uid]


def can_edit_business(user: dict | None) -> bool:
    """能否增删改客户与拜访。地区经理是审阅视角，只读。"""
    return bool(user) and user.get("role") in ("rep", "admin")


def can_read_visit_content(user: dict | None) -> bool:
    """能否看拜访的沟通内容（要点 / 待办原文 / 原始记录 / 纪要 / 简报）。

    地区经理只拿执行数据（每天拜访了几次、覆盖了哪些客户），不看代表与
    医生的对话内容——这条边界在页面、问答工具两处同时生效，避免从问答绕过。
    管理人员保留全部可见性（他本来就能在数据库页看到原始表）。
    """
    return bool(user) and user.get("role") in ("rep", "admin")


# ---- 登录 ----


def authenticate(username: str, password: str) -> tuple[dict | None, str]:
    """校验账号密码。

    返回 (用户, 错误说明)。成功时错误说明为空串。
    用户字典不含 password_hash，可以直接塞进 session_state。
    """
    user = db.get_user_by_username(username)
    if not user or not verify_password(password, user.get("password_hash", "")):
        # 不区分「账号不存在」和「密码错」，避免被用来枚举账号
        return None, "账号或密码不正确"
    if not user.get("active"):
        return None, "该账号已停用，请联系管理人员"
    db.touch_login(user["id"])
    user.pop("password_hash", None)
    return user, ""


# ---- 默认账号 ----


def default_accounts() -> list[dict]:
    """演示账号清单（登录页展示用，不含密码哈希）。"""
    return [
        {
            "username": u["username"],
            "display_name": u["display_name"],
            "role": u["role"],
            "team": u.get("team") or "",
        }
        for u in _DEFAULT_USERS
    ]


def ensure_default_users() -> None:
    """首次运行时写入演示账号，并把存量数据挂到默认代表名下。

    只在 app_user 为空时执行；已经有人用过的库不会被改动。
    """
    if db.count_users() > 0:
        return

    created: dict[str, int] = {}
    # 先建管理员与经理，再建代表（代表要填 manager_id）
    for item in _DEFAULT_USERS:
        manager_id = created.get(item.get("manager") or "")
        uid = db.create_user(
            username=item["username"],
            password_hash=hash_password(DEFAULT_PASSWORD),
            role=item["role"],
            display_name=item["display_name"],
            team=item.get("team"),
            manager_id=manager_id,
        )
        created[item["username"]] = uid

    # 升级前录的客户没有归属，统一划给默认代表，避免打开就「一个客户都没有」
    default_rep = created.get("rep")
    if default_rep:
        db.assign_orphan_customers(default_rep)
        db.attach_orphan_chat_sessions(default_rep)


def set_password(user_id: int, new_password: str) -> None:
    """改密码（至少 6 位，调用方负责提示）。"""
    if len((new_password or "").strip()) < 6:
        raise ValueError("密码至少 6 位")
    db.set_user_password(user_id, hash_password(new_password))

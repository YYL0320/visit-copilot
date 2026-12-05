"""最小回归测试：覆盖数据隔离、清库与 asr 会话回收。

运行（在 visit-copilot/ 目录）：
    python -m unittest discover -s tests -t . -v

测试使用临时 DATA_DIR，不会碰真实 data/ 目录。
"""
from __future__ import annotations

import os
import tempfile
import unittest

# 必须在 import src 之前设置，避免 get_settings() 缓存到真实数据目录
os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="vc-test-")

from src import asr, db, service  # noqa: E402


class CustomerScopeTest(unittest.TestCase):
    """P0-1：同名客户按归属隔离，导入只更新出现的列。"""

    def setUp(self):
        db.init_db()
        db.reset_db()

    def test_same_name_different_owner_not_overwritten(self):
        a = db.upsert_customer({"name": "张伟", "hospital": "A医院", "owner_id": 1})
        b = db.upsert_customer({"name": "张伟", "hospital": "B医院", "owner_id": 2})
        self.assertNotEqual(a, b)
        self.assertEqual(db.get_customer(a)["hospital"], "A医院")
        self.assertEqual(db.get_customer(b)["hospital"], "B医院")

    def test_update_only_touches_given_columns(self):
        cid = db.upsert_customer({"name": "张伟", "hospital": "A医院", "owner_id": 1})
        again = db.upsert_customer({"name": "张伟", "owner_id": 1, "notes": "复诊"})
        self.assertEqual(cid, again)
        row = db.get_customer(cid)
        self.assertEqual(row["hospital"], "A医院")
        self.assertEqual(row["notes"], "复诊")

    def test_import_updates_only_present_columns(self):
        cid = db.upsert_customer({"name": "张伟", "hospital": "A医院", "owner_id": 1})
        created, updated = db.import_customers([{"name": "张伟", "title": "主任"}], owner_id=1)
        self.assertEqual((created, updated), (0, 1))
        row = db.get_customer(cid)
        self.assertEqual(row["title"], "主任")
        self.assertEqual(row["hospital"], "A医院")

    def test_import_same_name_other_owner_creates_new(self):
        db.upsert_customer({"name": "张伟", "hospital": "A医院", "owner_id": 1})
        created, _ = db.import_customers([{"name": "张伟", "hospital": "C医院"}], owner_id=3)
        self.assertEqual(created, 1)


class ResetDbTest(unittest.TestCase):
    """P0-6：外键开启时先删子表，并清理客户分块与会话。"""

    def test_reset_with_children(self):
        db.init_db()
        cid = db.upsert_customer({"name": "张伟", "owner_id": 1})
        vid = db.add_visit(cid, "2026-12-01", key_points="聊了新适应症")
        db.add_visit_comment(vid, 2, "继续跟进")
        sid = db.create_chat_session("测试", user_id=1)
        db.add_chat_message(sid, "user", "你好")
        db.add_chunk("测试文档", "other", "内容", vec="[0.1]", customer_id=cid)

        db.reset_db()

        self.assertEqual(db.list_customers(), [])
        self.assertIsNone(db.get_visit(vid))
        conn = db._conn()
        try:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM visit_comment").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_session").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM chat_message").fetchone()[0], 0)
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM chunk WHERE customer_id IS NOT NULL"
                ).fetchone()[0],
                0,
            )
        finally:
            conn.close()


class BriefInputTest(unittest.TestCase):
    """P0-3：简报只能引用同一客户的拜访记录。"""

    def test_visit_from_other_customer_rejected(self):
        db.init_db()
        db.reset_db()
        a = db.upsert_customer({"name": "客户A", "owner_id": 1})
        b = db.upsert_customer({"name": "客户B", "owner_id": 1})
        other_visit = db.add_visit(b, "2026-12-01", key_points="别人的拜访")

        result = service.generate_brief(a, visit_ids=[other_visit])
        self.assertIn("error", result)
        self.assertIn("不属于该客户", result["error"])


class AsrRegistryTest(unittest.TestCase):
    """P0-4：只回收闲置超过 TTL 的会话。"""

    def tearDown(self):
        for sess in list(asr._REGISTRY.values()):
            sess._queue.put(None)
        asr._REGISTRY.clear()

    def test_stale_only(self):
        stale = asr.get_live("stale")
        stale._last_active -= asr._SESSION_TTL + 5

        fresh = asr.get_live("fresh")
        fresh._last_active -= 10

        asr.get_live("other")

        self.assertNotIn("stale", asr._REGISTRY)
        self.assertIn("fresh", asr._REGISTRY)


if __name__ == "__main__":
    unittest.main()

"""本地逻辑验证：fakeredis + 内存假 MySQL，覆盖项目一核心验收点。

运行：python tests/test_core.py
说明：本机无 Redis/MySQL 服务时用于验证业务逻辑；正式验收请在真实双库上跑 scripts/。
"""
import concurrent.futures
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fakeredis

from src import redis_client as rc
from src.config import Config
from src.db import StorageUnavailable
from src.services.archiver import ArchiveWorker
from src.services.persistence import PersistenceService
from src.services.realtime import RealtimeService

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))


class FakeRedisStore:
    def __init__(self):
        self._client = fakeredis.FakeRedis(decode_responses=True)

    @property
    def client(self):
        return self._client

    def ping(self):
        return True

    def ensure(self):
        return self._client


class FakeMySQL:
    """内存版账号/消息表，具备唯一索引语义。"""

    def __init__(self, fail=False):
        self.accounts = {}
        self.messages = {}
        self.audit = []
        self.fail = fail

    def ping(self):
        return not self.fail

    class _Cur:
        def __init__(self, store):
            self.store = store
            self.rowcount = 0
            self._rows = []

        def execute(self, sql, params=()):
            s = self.store
            if s.fail:
                raise StorageUnavailable("fake mysql down")
            if sql.startswith("INSERT IGNORE INTO accounts"):
                nick = params[0]
                if nick in s.accounts:
                    self.rowcount = 0
                else:
                    s.accounts[nick] = {"nickname": nick, "status": 1}
                    self.rowcount = 1
            elif sql.startswith("UPDATE accounts SET last_login_at"):
                nick = params[0]
                self.rowcount = 1 if nick in s.accounts and s.accounts[nick]["status"] == 1 else 0
            elif sql.startswith("INSERT INTO audit_logs"):
                s.audit.append(params)
                self.rowcount = 1
            elif sql.startswith("SELECT nickname FROM accounts"):
                self._rows = [{"nickname": v["nickname"]} for v in s.accounts.values() if v["status"] == 1]
            elif sql.startswith("SELECT COUNT(*)") and "FROM messages" in sql:
                self._rows = [{"n": len(s.messages)}]
            elif sql.startswith("SELECT id, idempotency_key"):
                rows = sorted(s.messages.values(), key=lambda m: m["id"], reverse=True)
                before = params[0] if "WHERE id < %s" in sql else None
                if before is not None:
                    rows = [m for m in rows if m["id"] < int(before)]
                limit = params[-1]
                self._rows = rows[:limit]
            return self.rowcount

        def executemany(self, sql, rows):
            s = self.store
            if s.fail:
                raise StorageUnavailable("fake mysql down")
            inserted = 0
            for row in rows:
                key = row[0]
                if key in s.messages:
                    continue
                s.messages[key] = {
                    "id": len(s.messages) + 1,
                    "idempotency_key": key,
                    "nickname": row[1],
                    "content": row[2],
                    "sent_at": row[3],
                }
                inserted += 1
            self.rowcount = inserted
            return inserted

        def fetchall(self):
            return self._rows

        def fetchone(self):
            return self._rows[0] if self._rows else None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _Conn:
        def __init__(self, store):
            self.store = store

        def cursor(self):
            return FakeMySQL._Cur(self.store)

        def ping(self, reconnect=False):
            if self.store.fail:
                raise StorageUnavailable("fake mysql down")
            return True

    def cursor(self):
        class Ctx:
            def __init__(self, conn):
                self.conn = conn

            def __enter__(self):
                return self.conn.cursor()

            def __exit__(self, *a):
                return False

        return Ctx(self._Conn(self))


def msg(i, nick="u1"):
    return {
        "idempotency_key": str(uuid.uuid4()),
        "nickname": nick,
        "content": f"msg {i}",
        "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
    }


def main():
    check("默认配置关键参数正确",
          Config.HOT_WINDOW_SIZE == 200 and Config.SPAM_TTL == 120
          and Config.TOKEN_TTL == 1800 and Config.ONLINE_TIMEOUT == 600)

    rds = FakeRedisStore()
    rds.client.flushall()
    mysql = FakeMySQL()
    rt = RealtimeService(rds)
    ps = PersistenceService(mysql)

    # F1 并发昵称占位
    results = []

    def claim():
        results.append(rt.claim_nickname("same_nick"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        list(ex.map(lambda _: ex.submit(claim), range(10)))
    time.sleep(0.2)
    check("F1 并发 10 次昵称占位仅 1 次成功", results.count(True) == 1,
          f"成功={results.count(True)}")

    # F2 令牌 TTL
    token = rt.issue_token("u1")
    key = rc.RedisKeys.token(token)
    check("F2 令牌可校验且 TTL=1800", rt.verify_token(token) == "u1"
          and 1790 <= rds.client.ttl(key) <= 1800)
    rt.revoke_token(token)
    check("F2 令牌撤销后校验失败", rt.verify_token(token) is None)

    # F4 限流
    blocked, _ = rt.check_spam("u1", "重复内容")
    blocked2, remain = rt.check_spam("u1", "重复内容")
    check("F4 120 秒内重复内容被拒并给出剩余秒数",
          not blocked and blocked2 and 0 < remain <= 120, f"剩余={remain}s")

    # F7 热窗口裁剪
    msgs = [msg(i) for i in range(300)]
    for m in msgs:
        rt.push_message(m)
    check("F7 发送 300 条后热窗口恰好 200 条", rt.hot_size() == 200,
          f"实际={rt.hot_size()}")
    check("F3 热窗口头为最新消息",
          rt.read_hot(1)[0]["idempotency_key"] == msgs[-1]["idempotency_key"])
    pending, _ = rt.pending_count()
    check("写后落库队列收到 300 条", pending == 300, f"pending={pending}")

    # 归档幂等
    worker = ArchiveWorker(rt, ps)
    worker.realtime.requeue_processing()
    for _ in range(8):
        worker._drain_once()
    check("归档后 MySQL 收到 300 条", ps.count_messages() == 300,
          f"实际={ps.count_messages()}")
    check("归档后队列清空", rt.pending_count() == (0, 0), str(rt.pending_count()))
    ps.archive_batch(msgs)  # 重复归档
    check("幂等：重复归档不新增", ps.count_messages() == 300,
          f"实际={ps.count_messages()}")

    # F6 历史分页不重不漏
    page1, more1 = ps.history_page(None, 20)
    page2, more2 = ps.history_page(page1[-1]["db_id"], 20)
    page3, more3 = ps.history_page(page2[-1]["db_id"], 20)
    ids = [m["db_id"] for m in page1 + page2 + page3]
    check("F6 连续三页各 20 条且无重复",
          len(page1) == len(page2) == len(page3) == 20 and len(set(ids)) == 60
          and more1 and more2 and more3)

    # F5 在线与超时
    rt.mark_online("u1")
    rt.mark_online("u2")
    check("F5 在线人数为 2", rt.online_count() == 2, f"实际={rt.online_count()}")
    rds.client.hset(rc.RedisKeys.ACTIVE, "u1", int((time.time() - 700) * 1000))
    removed = rt.cleanup_offline()
    check("F5 10 分钟无活动自动离线", removed == 1 and rt.online_count() == 1,
          f"清理={removed}, 剩余={rt.online_count()}")
    rt.logout("u2", "none")
    check("F5 登出后在线集合清空", rt.online_count() == 0)

    # N4 Redis 清空重建
    rds.client.flushall()
    check("Redis 清空后热窗口为空", rt.hot_size() == 0)
    ps.create_account("alice")
    ps.create_account("bob")
    n_nick, n_hot = rt.rebuild_from_mysql(ps)
    check("N4 重建昵称集合与热窗口 200 条",
          n_nick == 2 and n_hot == 200 and rt.hot_size() == 200,
          f"昵称={n_nick}, 热消息={n_hot}")
    db_keys = {m["idempotency_key"] for m in ps.recent_messages(200)}
    hot_keys = {m["idempotency_key"] for m in rt.read_hot(200)}
    check("N4 重建后与 MySQL 差异为 0", db_keys == hot_keys,
          f"差异={len(db_keys ^ hot_keys)}")

    # 故障降级：MySQL 不可用但 Redis 可用
    mysql.fail = True
    try:
        ps.create_account("degraded_user")
        degraded_ok = False
    except StorageUnavailable:
        degraded_ok = rt.claim_nickname("degraded_user") and rt.issue_token("degraded_user")
    check("MySQL 不可用时 Redis 仍可放行登录", degraded_ok)
    mysql.fail = False

    print("\n===== 汇总 =====")
    print(f"通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：" + ", ".join(FAIL))
        sys.exit(1)
    print("全部核心逻辑验证通过。")


if __name__ == "__main__":
    main()

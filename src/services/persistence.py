"""持久服务层：账号落库、消息归档、审计、历史分页。

禁止事项：不参与毫秒级限流判定；不读取 Redis 热窗口。
Redis 与 MySQL 用 nickname 逻辑关联，不建外键、不做跨库 JOIN。
"""
from datetime import datetime

from ..db import StorageUnavailable


class PersistenceService:
    def __init__(self, mysql):
        self.mysql = mysql

    # ---------- 账号 ----------
    def create_account(self, nickname):
        """INSERT IGNORE 返回是否新插入。唯一索引是昵称唯一性的最终裁决。"""
        with self.mysql.cursor() as cur:
            cur.execute(
                "INSERT IGNORE INTO accounts (nickname, created_at, last_login_at, status) "
                "VALUES (%s, NOW(3), NOW(3), 1)",
                (nickname,),
            )
            inserted = cur.rowcount == 1
            if not inserted:
                cur.execute(
                    "UPDATE accounts SET last_login_at = NOW(3) "
                    "WHERE nickname = %s AND status = 1",
                    (nickname,),
                )
        return inserted

    def set_status(self, nickname, status):
        with self.mysql.cursor() as cur:
            cur.execute("UPDATE accounts SET status = %s WHERE nickname = %s", (status, nickname))

    # ---------- 审计 ----------
    def audit(self, nickname, action, source_ip=""):
        with self.mysql.cursor() as cur:
            cur.execute(
                "INSERT INTO audit_logs (nickname, action, source_ip, created_at) "
                "VALUES (%s, %s, %s, NOW(3))",
                (nickname, action, source_ip[:64]),
            )

    # ---------- 消息归档（写后落库） ----------
    def archive_batch(self, messages):
        """幂等批量归档：幂等键唯一，重复归档被 INSERT IGNORE 丢弃。
        返回真实新增条数，供对账使用。
        """
        if not messages:
            return 0
        rows = [
            (m["idempotency_key"], m["nickname"], m["content"], m["sent_at"])
            for m in messages
        ]
        with self.mysql.cursor() as cur:
            cur.executemany(
                "INSERT IGNORE INTO messages "
                "(idempotency_key, nickname, content, sent_at, archived_at) "
                "VALUES (%s, %s, %s, %s, NOW(3))",
                rows,
            )
            return cur.rowcount

    def archive_one(self, message):
        return self.archive_batch([message])

    # ---------- 回源与历史 ----------
    @staticmethod
    def _row_to_message(row):
        sent = row["sent_at"]
        if isinstance(sent, datetime):
            sent = sent.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return {
            "idempotency_key": row["idempotency_key"],
            "nickname": row["nickname"],
            "content": row["content"],
            "sent_at": str(sent),
            "db_id": row.get("id"),
        }

    def recent_messages(self, limit=200):
        """按时间倒序取最近 N 条，供 Redis 热窗口重建（只回填最近 200 条）。"""
        with self.mysql.cursor() as cur:
            cur.execute(
                "SELECT id, idempotency_key, nickname, content, sent_at FROM messages "
                "ORDER BY sent_at DESC, id DESC LIMIT %s",
                (int(limit),),
            )
            return [self._row_to_message(r) for r in cur.fetchall()]

    def history_page(self, before_id=None, limit=20):
        """游标分页：按主键向前翻，返回 (消息列表, 是否还有更早的)。"""
        params = []
        where = ""
        if before_id is not None:
            where = "WHERE id < %s"
            params.append(int(before_id))
        params.append(int(limit) + 1)
        sql = (
            "SELECT id, idempotency_key, nickname, content, sent_at FROM messages "
            f"{where} ORDER BY id DESC LIMIT %s"
        )
        with self.mysql.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
        has_more = len(rows) > limit
        return [self._row_to_message(r) for r in rows[:limit]], has_more

    def count_messages(self):
        with self.mysql.cursor() as cur:
            cur.execute("SELECT COUNT(*) AS n FROM messages")
            return int(cur.fetchone()["n"])

    def all_nicknames(self):
        with self.mysql.cursor() as cur:
            cur.execute("SELECT nickname FROM accounts WHERE status = 1")
            return [r["nickname"] for r in cur.fetchall()]

    def check(self):
        self.mysql.ping()
        if not self.mysql.ping():
            raise StorageUnavailable("MySQL 不可用")
        return True

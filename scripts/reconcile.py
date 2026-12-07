"""两库对账：Redis 昵称集合 / 热窗口 与 MySQL 权威数据比对。

差异不为 0 时退出码为 1，可直接用于 CI 或验收演示。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import Config
from src.db import MySQLStore
from src.redis_client import RedisKeys, RedisStore
from src.services.persistence import PersistenceService
from src.services.realtime import RealtimeService


def main():
    mysql = MySQLStore()
    redis_store = RedisStore()
    realtime = RealtimeService(redis_store)
    persistence = PersistenceService(mysql)
    client = redis_store.client

    db_nicks = set(persistence.all_nicknames())
    redis_nicks = set(client.smembers(RedisKeys.NAMES))
    nick_diff = len(db_nicks ^ redis_nicks)

    recent = persistence.recent_messages(Config.HOT_WINDOW_SIZE)
    db_keys = [m["idempotency_key"] for m in recent]
    hot_keys = [
        m.get("idempotency_key")
        for m in (realtime.load_message(x) for x in client.lrange(RedisKeys.HOT_MSGS, 0, -1))
        if m
    ]
    msg_diff = len(set(db_keys) ^ set(hot_keys))

    pending, processing = realtime.pending_count()
    db_total = persistence.count_messages()

    print("===== 对账结果 =====")
    print(f"MySQL 账号数          : {len(db_nicks)}")
    print(f"Redis 昵称集合数      : {len(redis_nicks)}")
    print(f"昵称集合差异          : {nick_diff}")
    print(f"MySQL 最近200条幂等键 : {len(db_keys)}")
    print(f"Redis 热窗口条数      : {len(hot_keys)}")
    print(f"热窗口差异            : {msg_diff}")
    print(f"待归档 / 处理中       : {pending} / {processing}")
    print(f"MySQL 消息总数        : {db_total}")
    total = nick_diff + msg_diff + pending + processing
    print(f"总差异                : {total}")
    print("结论                  : " + ("一致（差异为 0）" if total == 0 else "存在差异，请检查归档与重建"))
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())

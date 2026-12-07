"""Redis 被清空后的重建脚本：从 MySQL 恢复昵称集合与最近 200 条热消息。

用法：python scripts/rebuild_redis.py
验收：重建后运行 reconcile.py，差异必须为 0。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db import MySQLStore
from src.redis_client import RedisKeys, RedisStore
from src.services.persistence import PersistenceService
from src.services.realtime import RealtimeService


def main():
    mysql = MySQLStore()
    redis_store = RedisStore()
    realtime = RealtimeService(redis_store)
    persistence = PersistenceService(mysql)

    print("开始重建 Redis ...")
    n_nicks, n_msgs = realtime.rebuild_from_mysql(persistence)

    client = redis_store.client
    print(f"昵称集合重建：{n_nicks} 个（实际 {client.scard(RedisKeys.NAMES)}）")
    print(f"热消息窗口重建：{n_msgs} 条（实际 {client.llen(RedisKeys.HOT_MSGS)}）")
    print("会话令牌、在线状态属于易失数据，无法重建，需用户重新登录/心跳上线。")
    print("重建完成。请运行 python scripts/reconcile.py 核对差异。")


if __name__ == "__main__":
    main()

"""造数据脚本：向 Redis 热窗口与 MySQL 写入指定条数消息。

用法：python scripts/seed.py 300
用途：验证 F3 首屏 20 条、F7 热窗口不超过 200 条、N2 1000 条后延迟对比。
"""
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.db import MySQLStore
from src.redis_client import RedisStore
from src.services.persistence import PersistenceService
from src.services.realtime import RealtimeService


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    mysql, redis_store = MySQLStore(), RedisStore()
    realtime, persistence = RealtimeService(redis_store), PersistenceService(mysql)

    base = datetime.now()
    messages = []
    for i in range(n):
        t = base.timestamp() + i * 0.01
        sent = datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        messages.append({
            "idempotency_key": str(uuid.uuid4()),
            "nickname": f"seed{i % 5}",
            "content": f"压测消息 {i+1}",
            "sent_at": sent,
        })

    # 模拟真实路径：写 Redis 热窗口 + 待归档队列，再由归档器落库
    for m in messages:
        realtime.push_message(m)

    # 同步落库以便立即查询（幂等键保证重复归档无副作用）
    persistence.archive_batch(messages)

    print(f"已写入 {n} 条消息；热窗口长度 = {realtime.hot_size()}（上限 200）")
    print(f"MySQL 消息总数 = {persistence.count_messages()}")


if __name__ == "__main__":
    main()

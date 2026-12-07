"""实时服务层：昵称占位、令牌、热消息窗口、刷屏判定、在线与心跳。

不落库，不做历史分页。所有“判断加写入”使用单条 Redis 原子命令：
- 昵称占位 SADD
- 刷屏标记 SET NX EX
- 令牌签发 SET NX EX
"""
import hashlib
import json
import secrets
import time

from ..config import Config
from ..db import StorageUnavailable
from ..redis_client import RedisKeys


class RealtimeService:
    def __init__(self, redis_store, config=Config):
        self.rds = redis_store
        self.config = config

    def _redis(self):
        return self.rds.ensure()

    # ---------- F1 昵称占位 ----------
    def claim_nickname(self, nickname):
        """SADD 单条原子占位：并发下仅一个请求返回 True。"""
        return bool(self._redis().sadd(RedisKeys.NAMES, nickname) == 1)

    def nickname_taken(self, nickname):
        return bool(self._redis().sismember(RedisKeys.NAMES, nickname))

    # ---------- F2 令牌 ----------
    def issue_token(self, nickname):
        token = secrets.token_urlsafe(32)
        ok = self._redis().set(
            RedisKeys.token(token), nickname,
            ex=self.config.TOKEN_TTL, nx=True,
        )
        if not ok:  # 极小概率碰撞，重新生成
            return self.issue_token(nickname)
        return token

    def verify_token(self, token):
        """校验并滑动续期；返回昵称或 None。"""
        if not token:
            return None
        key = RedisKeys.token(token)
        r = self._redis()
        nickname = r.get(key)
        if not nickname:
            return None
        r.expire(key, self.config.TOKEN_TTL)
        return nickname

    def revoke_token(self, token):
        if token:
            self._redis().delete(RedisKeys.token(token))

    # ---------- F3 热消息 ----------
    @staticmethod
    def dump_message(msg):
        return json.dumps(msg, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def load_message(raw):
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None

    def read_hot(self, limit=None):
        """LRANGE 从热窗口读最近消息；列表头为最新。"""
        limit = limit or self.config.FIRST_PAGE_SIZE
        r = self._redis()
        raw_list = r.lrange(RedisKeys.HOT_MSGS, 0, limit - 1)
        msgs = [self.load_message(x) for x in raw_list]
        return [m for m in msgs if m]

    def backfill_hot(self, recent_messages):
        """旁路缓存回源：只回填最近 200 条，绝不把全量历史灌回内存。

        recent_messages 需按时间倒序（最新在前）传入，RPUSH 后列表头为最新。
        """
        r = self._redis()
        if not recent_messages:
            return 0
        pipe = r.pipeline(transaction=True)
        pipe.delete(RedisKeys.HOT_MSGS)
        for msg in recent_messages[: self.config.HOT_WINDOW_SIZE]:
            pipe.rpush(RedisKeys.HOT_MSGS, self.dump_message(msg))
        pipe.ltrim(RedisKeys.HOT_MSGS, 0, self.config.HOT_WINDOW_SIZE - 1)
        pipe.execute()
        return min(len(recent_messages), self.config.HOT_WINDOW_SIZE)

    def hot_size(self):
        return int(self._redis().llen(RedisKeys.HOT_MSGS))

    # ---------- F4 发送 ----------
    @staticmethod
    def content_digest(nickname, content):
        return hashlib.sha256((nickname + "|" + content).encode("utf-8")).hexdigest()[:16]

    def check_spam(self, nickname, content):
        """SET NX EX 单条原子判定：返回 (是否被拒, 剩余秒数)。"""
        key = RedisKeys.spam(nickname, self.content_digest(nickname, content))
        r = self._redis()
        ok = r.set(key, "1", ex=self.config.SPAM_TTL, nx=True)
        if ok:
            return False, 0
        remaining = int(r.ttl(key))
        return True, max(remaining, 0)

    def push_message(self, msg):
        """写热窗口并裁剪到 200 条；同时把消息放入写后落库队列。"""
        raw = self.dump_message(msg)
        r = self._redis()
        pipe = r.pipeline(transaction=True)
        pipe.lpush(RedisKeys.HOT_MSGS, raw)
        pipe.ltrim(RedisKeys.HOT_MSGS, 0, self.config.HOT_WINDOW_SIZE - 1)
        pipe.rpush(RedisKeys.ARC_PENDING, raw)
        pipe.execute()
        return raw

    # ---------- F5 在线与心跳 ----------
    def mark_online(self, nickname):
        r = self._redis()
        r.sadd(RedisKeys.ONLINE, nickname)
        r.hset(RedisKeys.ACTIVE, nickname, int(time.time() * 1000))

    def heartbeat(self, nickname):
        self._redis().hset(RedisKeys.ACTIVE, nickname, int(time.time() * 1000))

    def online_users(self):
        r = self._redis()
        users = r.smembers(RedisKeys.ONLINE)
        return sorted(users) if users else []

    def online_count(self):
        return int(self._redis().scard(RedisKeys.ONLINE))

    def cleanup_offline(self):
        """定时清理：超过 10 分钟无活动的成员从在线集合移除。"""
        r = self._redis()
        active = r.hgetall(RedisKeys.ACTIVE)
        if not active:
            return 0
        now = int(time.time() * 1000)
        stale = [
            nick for nick, ts in active.items()
            if now - int(ts) > self.config.ONLINE_TIMEOUT * 1000
        ]
        if not stale:
            return 0
        pipe = r.pipeline(transaction=True)
        for nick in stale:
            pipe.srem(RedisKeys.ONLINE, nick)
            pipe.hdel(RedisKeys.ACTIVE, nick)
        pipe.execute()
        return len(stale)

    def logout(self, nickname, token):
        r = self._redis()
        r.srem(RedisKeys.ONLINE, nickname)
        r.hdel(RedisKeys.ACTIVE, nickname)
        self.revoke_token(token)

    # ---------- 归档队列 ----------
    def pop_pending(self, timeout=1):
        """从待归档队列取一条，并原子移动到处理中队列（崩溃可恢复）。

        注意：Redis 中 timeout=0 表示永久阻塞，因此默认等待 1 秒；
        批量续取前先用 LLEN 判断，避免空队列反复阻塞。
        """
        r = self._redis()
        moved = r.brpoplpush(
            RedisKeys.ARC_PENDING, RedisKeys.ARC_PROCESSING,
            timeout=timeout,
        )
        return self.load_message(moved) if moved else None

    def pending_ready(self):
        return int(self._redis().llen(RedisKeys.ARC_PENDING))

    def ack_pending(self, msg):
        self._redis().lrem(RedisKeys.ARC_PROCESSING, 0, self.dump_message(msg))

    def requeue_batch(self, messages):
        """MySQL 不可用时把整批消息放回待归档队列。"""
        r = self._redis()
        pipe = r.pipeline(transaction=True)
        for msg in messages:
            raw = self.dump_message(msg)
            pipe.lrem(RedisKeys.ARC_PROCESSING, 0, raw)
            pipe.rpush(RedisKeys.ARC_PENDING, raw)
        pipe.execute()

    def requeue_processing(self):
        """服务启动时把“处理中”消息放回待归档队列，避免进程被杀丢消息。"""
        r = self._redis()
        count = 0
        while True:
            raw = r.rpoplpush(RedisKeys.ARC_PROCESSING, RedisKeys.ARC_PENDING)
            if raw is None:
                break
            count += 1
        return count

    def pending_count(self):
        r = self._redis()
        return int(r.llen(RedisKeys.ARC_PENDING)), int(r.llen(RedisKeys.ARC_PROCESSING))

    # ---------- 故障恢复 ----------
    def rebuild_from_mysql(self, persistence):
        """Redis 被清空后：重建昵称集合与最近 200 条热消息。"""
        r = self._redis()
        nicks = persistence.all_nicknames()
        if nicks:
            pipe = r.pipeline(transaction=True)
            pipe.delete(RedisKeys.NAMES)
            for nick in nicks:
                pipe.sadd(RedisKeys.NAMES, nick)
            pipe.execute()
        recent = persistence.recent_messages(self.config.HOT_WINDOW_SIZE)
        self.backfill_hot(recent)
        return len(nicks), min(len(recent), self.config.HOT_WINDOW_SIZE)

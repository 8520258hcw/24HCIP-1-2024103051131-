"""Redis 连接与统一 key 命名注册。

所有 key 统一前缀 chat:，集中在此登记，禁止在业务代码里硬编码 key。
"""
import redis

from .config import Config
from .db import StorageUnavailable


class RedisKeys:
    PREFIX = "chat:"

    NAMES = PREFIX + "names"                      # Set  昵称占用集合，不过期，可重建
    TOKEN = PREFIX + "token:"                     # String + token，TTL 1800，不可重建
    HOT_MSGS = PREFIX + "hot:msgs"                # List  最近 200 条热消息，可重建
    ONLINE = PREFIX + "online"                    # Set   在线集合，易失
    ACTIVE = PREFIX + "active"                    # Hash  昵称 -> 最近活跃时间戳，易失
    SPAM = PREFIX + "spam:"                       # String + 昵称 + 摘要，TTL 120，可丢弃
    ARC_PENDING = PREFIX + "arc:pending"          # List  写后落库队列（待归档消息 JSON）
    ARC_PROCESSING = PREFIX + "arc:processing"    # List  归档中（防崩溃丢消息）

    @classmethod
    def token(cls, token):
        return cls.TOKEN + token

    @classmethod
    def spam(cls, nickname, digest):
        return cls.SPAM + nickname + ":" + digest


class RedisStore:
    def __init__(self, config=Config):
        self.config = config
        self._client = redis.Redis(
            host=config.REDIS_HOST,
            port=config.REDIS_PORT,
            db=config.REDIS_DB,
            password=config.REDIS_PASSWORD,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
            health_check_interval=30,
            protocol=2,  # Redis 5.0 不支持 RESP3，显式使用 RESP2 避免降级警告
        )

    @property
    def client(self):
        return self._client

    def ping(self):
        try:
            return bool(self._client.ping())
        except Exception:
            return False

    def ensure(self):
        """连接异常统一转成 StorageUnavailable，便于视图层降级。"""
        try:
            self._client.ping()
        except Exception as exc:
            raise StorageUnavailable(str(exc)) from exc
        return self._client

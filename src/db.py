"""MySQL 持久层连接与基础访问。

权威库：账号、消息归档、审计日志。此处只提供连接与事务能力，
业务语义放在 services/persistence.py，视图层不得直接调用本模块。
"""
import contextlib
import queue
import threading

import pymysql

from .config import Config


class StorageUnavailable(RuntimeError):
    """存储不可用，供上层做降级处理。"""


class MySQLStore:
    """轻量连接池：pymysql 原生实现，无额外第三方依赖。"""

    def __init__(self, config=Config, pool_size=5):
        self.config = config
        self._pool = queue.Queue(maxsize=pool_size)
        self._created = 0
        self._max = pool_size
        self._lock = threading.Lock()

    def _connect(self):
        return pymysql.connect(
            host=self.config.MYSQL_HOST,
            port=self.config.MYSQL_PORT,
            user=self.config.MYSQL_USER,
            password=self.config.MYSQL_PASSWORD,
            database=self.config.MYSQL_DB,
            charset="utf8mb4",
            autocommit=True,
            cursorclass=pymysql.cursors.DictCursor,
            connect_timeout=3,
            read_timeout=5,
            write_timeout=5,
        )

    def _get_conn(self):
        try:
            return self._pool.get_nowait()
        except queue.Empty:
            with self._lock:
                if self._created < self._max:
                    self._created += 1
                    return self._connect()
            return self._pool.get(timeout=5)

    def ping(self):
        conn = None
        try:
            conn = self._get_conn()
            conn.ping(reconnect=True)
            return True
        except Exception:
            return False
        finally:
            if conn is not None:
                self._put_conn(conn)

    def _put_conn(self, conn):
        try:
            self._pool.put_nowait(conn)
        except queue.Full:
            conn.close()

    @contextlib.contextmanager
    def cursor(self):
        conn = self._get_conn()
        try:
            try:
                conn.ping(reconnect=True)
            except Exception:
                conn.close()
                conn = self._connect()
            with conn.cursor() as cur:
                yield cur
        except pymysql.MySQLError as exc:
            raise StorageUnavailable(str(exc)) from exc
        finally:
            self._put_conn(conn)

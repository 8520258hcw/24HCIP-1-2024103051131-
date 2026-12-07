"""归档机制：写后异步落库（Write-Behind）。

请求只写 Redis，归档线程批量、幂等地把消息写入 MySQL。
- 收益：发送接口不受 MySQL 磁盘 IO 影响，P95 稳定且不随历史量增长。
- 代价：存在“发送成功但 MySQL 尚未可见”的短暂窗口（默认 ARCHIVE_INTERVAL 秒）。
- 可靠性：BRPOPLPUSH 把消息移到处理中队列，MySQL 成功后再 LREM；
  进程被杀后重启由 requeue_processing 回放，不丢消息。
"""
import logging
import threading
import time

from ..config import Config

log = logging.getLogger(__name__)


class ArchiveWorker:
    def __init__(self, realtime, persistence, config=Config):
        self.realtime = realtime
        self.persistence = persistence
        self.config = config
        self._stop = threading.Event()
        self._thread = None
        self.stats = {"archived": 0, "batches": 0, "errors": 0, "last_error": ""}

    def start(self):
        if self._thread and self._thread.is_alive():
            return self
        self.realtime.requeue_processing()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="archive-worker", daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self):
        while not self._stop.is_set():
            try:
                self._drain_once()
            except Exception as exc:  # 保证线程不因单次异常退出
                self.stats["errors"] += 1
                self.stats["last_error"] = str(exc)
                log.warning("归档异常：%s", exc)
                time.sleep(2)
            time.sleep(self.config.ARCHIVE_INTERVAL)

    def _drain_once(self):
        """取一批消息归档；MySQL 不可用时消息留在处理中队列，下轮重试。"""
        batch = []
        # 首条允许短暂阻塞 1 秒等待新消息；timeout=0 在 Redis 中表示永久阻塞，禁止使用。
        first = self.realtime.pop_pending(timeout=1)
        if first is None:
            return
        batch.append(first)
        # 续取前先看队列长度，避免空队列上反复阻塞
        for _ in range(min(self.realtime.pending_ready(), self.config.ARCHIVE_BATCH - 1)):
            nxt = self.realtime.pop_pending(timeout=0)
            if nxt is None:
                break
            batch.append(nxt)

        try:
            inserted = self.persistence.archive_batch(batch)
        except Exception as exc:
            # 回放整批到待归档队列，等待 MySQL 恢复
            self.realtime.requeue_batch(batch)
            self.stats["errors"] += 1
            self.stats["last_error"] = str(exc)
            log.warning("MySQL 不可用，%d 条消息已回队等待重试", len(batch))
            return

        for msg in batch:
            self.realtime.ack_pending(msg)
        self.stats["archived"] += inserted
        self.stats["batches"] += 1

# 一致性策略与量化结论

## 1. Cache-Aside 何时读到旧数据

读路径：先读 Redis 热窗口，未命中才回源 MySQL 最近 200 条回填。

**旧数据窗口**：回填后，若 MySQL 中的消息被其他进程改写（本项目只追加不改历史），热窗口仍保留回填瞬间的快照，直到该消息被 `LTRIM` 挤出 200 条窗口。量化：以每秒 10 条消息计算，200 条窗口约 20 秒完成一次全量滚动；同一条消息的最大陈旧时长 ≈ 20 秒。若系统只有单一写入方（本项目的归档线程不修改热窗口），则不存在该窗口。

## 2. Write-Behind 何时读到旧数据

写路径：请求只写 Redis 并立即返回，归档线程批量写 MySQL。

**旧数据窗口**：消息在 Redis 可见但 MySQL 尚不可见。时长上限 ≈ 归档轮询间隔 `ARCHIVE_INTERVAL`（默认 1 秒）+ 一批 `INSERT IGNORE` 的执行时间。因此"发送后到 MySQL 可见"的 P95时延目标 ≤ 3 秒（N3）。代价是这段窗口内历史页查不到刚发的消息；收益是发送接口不等待磁盘 IO，P95 不随历史量增长（N2）。

## 3. 并发竞态的单条命令保证（A2）

| 操作 | 命令 | 原子性 |
|---|---|---|
| 昵称占位 | `SADD chat:names <nick>` | 返回 1 的仅一个线程 |
| 刷屏判定 | `SET key 1 EX 120 NX` | 只有第一次成功 |
| 令牌签发 | `SET key <nick> EX 1800 NX` | 碰撞时重新生成 |
| 热窗口写入 | `MULTI: LPUSH + LTRIM + RPUSH` | 事务一次执行 |
| 归档取出 | `BRPOPLPUSH pending processing` | 取与移动原子完成 |

## 4. 故障与恢复

| 场景 | 丢失窗口量化 | 恢复脚本 |
|---|---|---|
| Redis 被清空 | 令牌、在线集合丢失；昵称与热消息由 MySQL 恢复，差异 0 | `scripts/rebuild_redis.py` + `scripts/reconcile.py` |
| 归档中断 | 最多 `ARCHIVE_INTERVAL` 秒内消息未落 MySQL；消息仍在 Redis 队列，不丢 | 归档线程重启 `requeue_processing` 回放 |
| 发送后进程被杀 | 已 `BRPOPLPUSH` 到 processing 的消息回放；已 LPUSH 热窗口但未出队的消息仍在 pending，下次启动继续归档 | 自动回放 + `reconcile.py` 校验 |
| MySQL 不可用 | 历史页不可用，实时聊天继续；消息在 pending 队列等待 | MySQL 恢复后自动补写，总条数与发送数一致 |

## 5. 对账口径

`reconcile.py` 比较：MySQL 账号昵称集合 vs `chat:names`；MySQL 最近 200 条幂等键 vs `chat:hot:msgs`；并统计 pending/processing 队列长度。四项差异之和为 0 才判定一致。所有数据来自真实运行，禁止手工伪造。

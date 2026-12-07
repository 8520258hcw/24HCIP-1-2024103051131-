# 六条数据流向（5.1 要求逐条写清）

## 路径 1：登录

**触发**：用户提交昵称。

**组件路径**：视图层 → RealtimeService.claim_nickname → PersistenceService.create_account / audit → RealtimeService.issue_token / mark_online → 视图层下发 Cookie。

**两个库的职责**：Redis `SADD chat:names` 单条原子占位，并发下只有一个请求返回 1；MySQL `INSERT IGNORE` 唯一索引是昵称唯一性的最终裁决，并更新 `last_login_at`。

**令牌与 Cookie**：`secrets.token_urlsafe(32)` 生成令牌，`SET chat:token:<token> <nickname> EX 1800 NX` 存放；Cookie 只保存令牌本身（`chat_token`，HttpOnly + SameSite=Lax），不保存昵称。

**失败分支**：Redis 不可用 → 拒绝进入并提示；MySQL 不可用 → 降级放行，Redis 占位仍然生效，页面显示降级横幅，消息暂不落库，MySQL 恢复后由归档/补写流程处理。

## 路径 2：发送消息

**触发**：用户提交消息。

**限流判定顺序**：先校验长度 ≤ 500；再 `SET chat:spam:<nick>:<digest> 1 EX 120 NX` 原子判定，若返回 None 则拒绝并用 `TTL` 计算剩余秒数。

**热窗口**：`LPUSH chat:hot:msgs` 写入，`LTRIM chat:hot:msgs 0 199` 控长；同一事务把消息 `RPUSH chat:arc:pending` 放入待归档队列。

**何时返回成功**：Redis 写入完成后立即返回，不等 MySQL。

**归档时机**：ArchiveWorker 每 1 秒用 `BRPOPLPUSH` 批量取最多 50 条，写 MySQL 成功后 `LREM` 确认；MySQL 不可用时整批回队重试。

## 路径 3：读热消息

**触发**：进入聊天页。

**读取**：`LRANGE chat:hot:msgs 0 19` 从列表头取最新 20 条（昵称、内容、时间）。

**回源**：若热窗口为空（如 Redis 刚清空），调用 `PersistenceService.recent_messages(200)` 只取最近 200 条回填，不得灌入全量历史；回填后再取前 20 条展示。

## 路径 4：读历史消息

**触发**：点击"更早的 20 条"。

**存储与分页**：只走 MySQL，按主键游标 `WHERE id < ? ORDER BY id DESC LIMIT 21`，取 20 条展示、多取 1 条判断是否还有更早页。

**为什么不能走缓存**：缓存只有最近 200 条且会被裁剪淘汰，翻页要求完整、不重不漏，必须查询权威库；消息表冗余存 nickname，查询不需要 JOIN 账号表。

## 路径 5：在线用户与登出

**在线**：登录时 `SADD chat:online` 并 `HSET chat:active <nick> <毫秒时间戳>`；每次请求视为心跳更新活跃时间。

**超时**：后台线程每 30 秒扫描 `chat:active`，超过 600000 毫秒的成员 `SREM chat:online` + `HDEL chat:active`，10 分钟无活动视为离线。

**登出**：清理在线集合、活跃映射、会话令牌，并写入 MySQL 审计表 `logout` 动作，删除浏览器 Cookie。

## 路径 6：故障分支

| 场景 | 现象 | 降级与恢复 |
|---|---|---|
| 停掉 MySQL | 登录仍可用（Redis 占位），页面显示降级提示；发送不受影响；历史页提示暂不可查 | 消息留在 `chat:arc:pending`，MySQL 恢复后归档线程自动补写；`reconcile.py` 验证总条数一致 |
| 清空 Redis | 令牌全部失效需重新登录；在线状态丢失；昵称集合和热窗口清空 | 运行 `python scripts/rebuild_redis.py`，从 MySQL 恢复昵称集合和最近 200 条消息；`reconcile.py` 差异为 0 |
| 归档中断 / 进程被杀 | 消息已在 Redis 待归档队列但 MySQL 暂不可见 | `BRPOPLPUSH` 把消息移到处理中队列；重启时 `requeue_processing` 回放，幂等键保证不重复 |

# 核心表与 Redis Key 清单

## MySQL 表（sql/schema.sql）

| 表 | 字段 | 必须建立的约束 |
|---|---|---|
| accounts | id, nickname, created_at, last_login_at, status | `UNIQUE(nickname)` 昵称唯一最终裁决 |
| messages | id, idempotency_key, nickname, content, sent_at, archived_at | `UNIQUE(idempotency_key)` 幂等；`INDEX(sent_at)`；`INDEX(nickname, id)` |
| audit_logs | id, nickname, action, source_ip, created_at | `INDEX(nickname, created_at)` |

两库用 nickname 逻辑关联，不建外键、不做跨库 JOIN；消息表冗余 nickname。

## Redis Key（统一前缀 `chat:`）

| Key | 类型 | 用途 | 过期策略 | 能否重建 |
|---|---|---|---|---|
| `chat:names` | Set | 昵称原子去重占位 | 不过期 | 能，从 accounts 全量重建 |
| `chat:token:<token>` | String | 登录态校验 | EX 1800（30 分钟） | 不能，需重新登录 |
| `chat:hot:msgs` | List | 最近消息顺序读写 | LTRIM 控长 200，不设 TTL | 能，从 messages 最近 200 条重建 |
| `chat:online` | Set | 在线人数与成员判断 | 定时清理（10 分钟） | 不能，易失状态 |
| `chat:active` | Hash | 昵称 → 最近活跃毫秒时间戳 | 定时清理 | 不能，易失状态 |
| `chat:spam:<nick>:<digest>` | String | 120 秒内重复内容判定 | EX 120 | 不需要 |
| `chat:arc:pending` | List | 写后落库待归档队列 | 消费后删除 | 能，消息体含幂等键 |
| `chat:arc:processing` | List | 归档中，防崩溃丢消息 | ACK 后 LREM | 能，重启回放 |

## 幂等设计

消息体中的 `idempotency_key`（UUID4）在 Redis 消息体和 MySQL `messages.idempotency_key` 唯一索引中共用同一值。归档使用 `INSERT IGNORE`，重复归档的行被直接丢弃，`reconcile.py` 对账差异为 0。

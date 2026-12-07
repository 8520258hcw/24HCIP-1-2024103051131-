# 项目一：用 Redis 开发一个聊天室网站

> **GitHub 仓库**：https://github.com/8520258hcw/24HCIP-1-2024103051131-.git

50 人以内的内部聊天室。Flask 分层单体 + MySQL 8.0（权威持久层）+ Redis 5.0（实时缓存与状态层），采用旁路缓存、写后异步落库与热冷分层存储。

## 1. 项目简介

用户输入昵称进入，页面展示最近消息与在线人数；同一昵称短时间内不能重复发送相同内容；Redis 热窗口只保留最近 200 条，更早消息从 MySQL 翻查；服务或缓存重启后历史消息不丢。

## 2. 架构类型

分层单体（Layered Monolith）+ 旁路缓存（Cache-Aside）+ 写后异步落库（Write-Behind）+ 热冷分层（Hot-Cold Tiering）。详见 [docs/architecture.md](docs/architecture.md)。

## 3. 数据架构

- **MySQL 冷区**：`accounts`（昵称唯一）、`messages`（幂等键唯一、时间索引）、`audit_logs`（登录登出审计）。
- **Redis 热区**：昵称占位 Set、会话令牌 String、热消息 List、在线 Set、活跃 Hash、刷屏 String、归档队列。
- **关联**：nickname 逻辑关联，不建外键、不做跨库 JOIN。
- 详见 [docs/data_dictionary.md](docs/data_dictionary.md) 与 [docs/data_flow.md](docs/data_flow.md)。

## 4. 运行步骤

**本机环境已安装完成**（MySQL 8.0.40 + Redis 5.0.14.1，`.env` 已配置，建表脚本已执行）。详见 [docs/installation.md](docs/installation.md)。

当前已启动的服务：
- MySQL：`127.0.0.1:3306`
- Redis：`127.0.0.1:6379`（AOF 持久化已开启）
- Flask：`http://127.0.0.1:5000`

**一键启动（推荐）**：双击桌面「聊天室-一键启动」，或运行：

```bash
python scripts/start_all.py          # 启动全部（已运行的自动跳过）
python scripts/start_all.py --stop   # 停止全部
python scripts/start_all.py --status # 查看状态
```

如需手动逐个启动：

```bash
# 1. 启动 MySQL（后台）
C:/Users/Administrator/tools/mysql-8.0.40-winx64/bin/mysqld.exe \
  --basedir=C:/Users/Administrator/tools/mysql-8.0.40-winx64 \
  --datadir=C:/Users/Administrator/tools/mysql-8.0.40-winx64/data \
  --port=3306 --bind-address=127.0.0.1 --console

# 2. 启动 Redis（后台）
cd C:/Users/Administrator/tools/redis-5.0.14.1
redis-server.exe redis.windows.conf --port 6379 --bind 127.0.0.1 --appendonly yes

# 3. 启动应用（归档线程与在线清理线程随应用启动）
cd chatroom && python -m src.app
# 浏览器打开 http://127.0.0.1:5000
# 健康检查 curl http://127.0.0.1:5000/health
```

新机器部署时才需要：`mysql -u root -p < sql/schema.sql`、`cp .env.example .env`、`pip install -r requirements.txt`。


## 5. Trae 使用说明

1. 在 Trae 中打开项目根目录，用内置终端创建 venv 并安装依赖。
2. 所有源码在 Trae 编辑器内编写；可用 AI 对话辅助，但生成代码须能自行解释。
3. 启动服务、运行测试脚本、阅读报错并修复，全过程在 Trae 内置终端完成，截图留痕。
4. 用源代码管理面板暂存、提交、推送，提交信息使用 `feat:` / `fix:` / `docs:` / `refactor:` 前缀。

## 6. 验收对照表

| 编号 | 需求 | 实现位置 | 验证方式 |
|---|---|---|---|
| F1 | 昵称 1-32 位，重复拒绝 | `routes.login` + `RealtimeService.claim_nickname` | `scripts/stress_test.py` 并发 10×10 |
| F2 | 30 分钟无操作重新登录 | `issue_token` / `verify_token` | 删除令牌后访问 /chat 跳转登录页 |
| F3 | 进入显示最近 20 条 | `read_hot` + `backfill_hot` | `scripts/seed.py 30` 后看首屏 |
| F4 | 500 字上限，120 秒重复拒绝 | `check_spam` | 连发两次，第二次提示剩余秒数 |
| F5 | 在线人数、10 分钟超时、登出消失 | `mark_online` / `cleanup_offline` / `logout` | 双窗口验证 |
| F6 | 每页 20 条向前翻，最早提示 | `PersistenceService.history_page` | 连续翻 3 页 |
| F7 | 热窗口 ≤ 200，更早走 MySQL | `LTRIM 0 199` | `scripts/seed.py 300` 后查 `/api/stats` |
| N1 | 并发唯一、限流准确 | Redis 单条原子命令 | `scripts/stress_test.py` |
| N2 | 发送 P95 < 100ms 且不随历史增长 | 写后落库 | `scripts/benchmark.py` |
| N3 | 落地时延 ≤ 3 秒 | ArchiveWorker | `scripts/benchmark.py` |
| N4 | 清空 Redis 可脚本重建，差异 0 | `rebuild_redis.py` + `reconcile.py` | 执行两个脚本 |
| D1 | GitHub 仓库、README、.gitignore、≥6 次提交 | 本仓库 | 仓库页截图 |
| D2 | 建库建表脚本可直接执行 | `sql/schema.sql` | 在 MySQL 执行 |
| D3 | 架构与数据架构说明 | `docs/` | 本目录 |
| D4 | Trae 过程证据 | 另附截图 | 按指导书要求提交 |

## 7. 验证脚本

```bash
python scripts/seed.py 300              # 造数据
python scripts/stress_test.py           # 并发登录（需先启动服务）
python scripts/benchmark.py             # P95 与落地时延（需先启动服务）
python scripts/rebuild_redis.py         # Redis 清空后重建
python scripts/reconcile.py             # 两库对账，差异应为 0
```

## 8. 安全

`.env` 已被 `.gitignore` 忽略；仓库中只有 `.env.example` 占位，禁止提交真实口令。HTTPS 推送使用 GitHub PAT，令牌不得写入仓库。

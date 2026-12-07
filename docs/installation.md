# 本机安装与启动记录（Windows 便携版，无需管理员权限）

## 已安装版本

| 组件 | 版本 | 安装位置 |
|---|---|---|
| MySQL | 8.0.40 (Win64) | `C:\Users\Administrator\tools\mysql-8.0.40-winx64` |
| Redis | 5.0.14.1 (Win64, tporadowski 移植版) | `C:\Users\Administrator\tools\redis-5.0.14.1` |
| Python | 3.13 | 系统环境 |
| Flask / pymysql / redis / requests | 已安装 | pip 全局环境 |

## 安装方式

MySQL 官方 MSI 需要管理员权限，因此采用**官方 ZIP 便携包**：

```bash
# MySQL 8.0.40（约 233MB，下载自官方归档站）
curl -fL -o mysql-8.0.40-winx64.zip \
  "https://downloads.mysql.com/archives/get/p/23/file/mysql-8.0.40-winx64.zip"
python -c "import zipfile; zipfile.ZipFile('mysql-8.0.40-winx64.zip').extractall('.')"

# 初始化数据目录（root 初始无密码）
mysqld.exe --initialize-insecure --basedir=<MySQL目录> --datadir=<MySQL目录>/data

# 启动服务
mysqld.exe --basedir=<MySQL目录> --datadir=<MySQL目录>/data \
  --port=3306 --bind-address=127.0.0.1 \
  --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci \
  --default-authentication-plugin=mysql_native_password --console

# Redis 5.0.14.1（约 12MB，tporadowski 非官方移植版，Redis 官方不提供 Windows 版）
curl -fL -o Redis-x64-5.0.14.1.zip \
  "https://github.com/tporadowski/redis/releases/download/v5.0.14.1/Redis-x64-5.0.14.1.zip"
redis-server.exe redis.windows.conf --port 6379 --bind 127.0.0.1 --appendonly yes
```

## 数据库账号

- root：`Root@Chat2026`（仅本地管理用，不要写入仓库）
- 应用账号：`chatroom` / `Chat@Room2026`，仅授予 `chatroom` 库的 `SELECT, INSERT, UPDATE`（最小权限，业务无需 DELETE）
- 已执行 `sql/schema.sql`，三张表与索引均已建立

## 配置

`.env` 已生成（已被 `.gitignore` 忽略），内容对应上述账号与端口；`SECRET_KEY` 为随机生成。

## 启动顺序

1. MySQL（后台）
2. Redis（后台）
3. `cd chatroom && python -m src.app` → http://127.0.0.1:5000
4. 健康检查：`curl http://127.0.0.1:5000/health` 应返回 `{"mysql":true,"redis":true}`

## 真实双库验收结果（2026-12-07）

| 项目 | 结果 |
|---|---|
| F1 并发登录 10×10 | 100 次请求仅 1 次成功，99 次拒绝 ✓ |
| F3/F7 热窗口 | 发 300 条后热窗口 = 200，MySQL 总数 = 300 ✓ |
| N2 发送 P95 | 55.37 ms（目标 < 100 ms）✓ |
| N3 落地时延 | 1011 ms（目标 < 3 秒）✓ |
| N4 Redis 清空重建 | 清空后差异 202 → 重建后差异 0 ✓ |
| 端到端 | 发送、首屏显示、历史分页均正常，最终对账差异 0 ✓ |

详细延迟数据见 `docs/benchmark_result.txt`。

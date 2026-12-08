# 项目三：类知乎问答网站（CQRS + 物化视图）

> 计算机学院 2026-2027-1 《NoSQL 数据库课程设计》整周实训
> 数据存储组合：MongoDB 8.0（查询侧读模型与物化视图） + MySQL 8.0（命令侧权威写模型）

## 一、架构概述

采用 **CQRS（命令查询职责分离） + 物化视图（Materialized View）**：

- **命令侧（写）**：提问、回答、投票、取消投票全部走 MySQL 规范化表结构，用唯一索引实现"一人一票"、事务保证"计数与流水同事务"。
- **查询侧（读）**：首页列表、热度排序、关键词检索、详情只读 MongoDB 宽文档一次命中。
- **连接方式**：MySQL 事件表（Outbox） + 后台投影器，单向投影到 MongoDB，允许秒级延迟。
- 与项目二的区别：项目二是不同职责的数据分居两库（纵向分工），本项目是**同一实体的两种形态分居两库（横向分离）**。

```
             命令侧 (写)                          查询侧 (读)
用户 ──> Flask 命令接口 ──> MySQL 权威库         用户 ──> Flask 查询接口 ──> MongoDB 读模型
                          │  (用户/问题/回答/          │                      (问题宽文档/
                          │   投票/事件表)             │                       标签统计/断点)
                          └── 同一事务写事件表 ──┐    │
                                                ↓    │
                                          投影器（后台线程）── 覆盖写入宽文档
                                          幂等 + 断点续投
                                                │
                                          一键重建脚本（从 MySQL 全量重算读模型）
```

## 二、目录结构

```
project3_zhihu/
├── app.py                  Flask Web 入口（含后台投影器线程）
├── config.py               连接配置与业务常量、热度分公式
├── sql/
│   ├── schema.sql          MySQL 5 张表 + 约束（可直接执行）
│   └── mongo_indexes.js    MongoDB 3 个集合 + 索引
├── src/
│   ├── db.py               数据库连接与事务管理
│   ├── command.py          命令侧：提问/回答/投票/取消
│   ├── query.py            查询侧：首页/详情/检索/展开回答
│   ├── projector.py        投影器：事件消费 + 宽文档构建
│   └── rebuild.py          一键重建 + 对账校验
├── templates/              Web 页面
├── static/style.css
├── tests/
│   ├── test_full.py        完整验收测试（F1-F8, N1, N4）
│   └── benchmark.py        性能基准（N2, N3）
└── docs/
    ├── 架构与数据架构说明.md
    └── 详细操作步骤.md       ← 新手逐步操作指南（强烈建议先看这个）
```

> **第一次上手？** 请先看 `docs/详细操作步骤.md`，包含从第 0 步环境确认到第 7 步报告撰写的完整逐步说明。

## 三、快速启动

### 1. 配置数据库口令
复制 `.env.example` 为 `.env`，填入本机 MySQL 口令（`.env` 已被忽略，不会提交）：
```bash
copy .env.example .env
# 编辑 .env，把 MYSQL_PASSWORD 改成你的实际口令
```
程序启动时自动读取 `.env`，源码中不含任何明文口令。

### 2. 前置条件
- MySQL 8.0 运行中（端口 3306，账号口令见 `.env`）
- MongoDB 8.0 副本集 rs0 运行中（端口 27017，先运行 `DevTools\start-mongodb.bat`）
- Python 依赖已安装（flask、pymysql、pymongo）

### 3. 初始化数据库
```bash
# MySQL 建表（把 -p 后面的占位符换成你的口令，或直接粘贴 .env 中的值）
"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe" -u root -p<你的口令> < sql/schema.sql

# MongoDB 索引
mongosh "mongodb://127.0.0.1:27017/?replicaSet=rs0" --file sql/mongo_indexes.js
```

### 3. 启动网站
```bash
python app.py
```
浏览器打开 http://127.0.0.1:5000

### 4. 管理接口
- `/admin/project` — 手动触发一次投影
- `/admin/rebuild` — 一键重建读模型并返回对账结果
- `/admin/reconcile` — 两库计数对账清单

### 5. 运行测试
```bash
python tests/test_full.py     # 验收测试
python tests/benchmark.py     # 性能基准
```

## 四、功能对照

| 编号 | 需求 | 验收判据 | 实现位置 |
|------|------|----------|----------|
| F1 | 提问（≤80字、内容必填、标题不重复） | 重复标题被拒 | `command.ask_question` + 标题唯一索引 |
| F2 | 回答计数同事务 | 回答前后计数一致 | `command.post_answer` |
| F3 | 首页热度降序分页 + 总数 | 排序正确、总数准确 | `query.home_list`（$facet 一次查询） |
| F4 | 详情 + 前5高票回答 | 字段完整 | `query.question_detail`（宽文档） |
| F5 | 展开全部回答分页 | 每页20条不重不漏 | `query.all_answers`（回源 MySQL） |
| F6 | 点赞/点踩/取消 | 并发10次仅1次成功 | `command.vote` + 联合唯一约束 |
| F7 | 关键词检索按相关度 | 命中且排序合理 | `query.search`（textScore） |
| F8 | 一键重建读模型 | 重建后计数一致 | `rebuild.rebuild_all` |
| N1 | 并发投票正确性 | 只成功一次 | 联合唯一约束 + 事务 |
| N2 | 首页 P95 < 100ms | 一次读模型查询 | $facet + 热度索引 |
| N3 | 投影延迟 P95 < 1s | — | 200ms 轮询 + 批量投影 |
| N4 | 重建差异为0 | 清单为空 | `rebuild.verify_consistency` |

## 五、关键设计说明

- **为什么不在读模型上直接改数据？** 读模型是派生物，可由权威库重算；直接改会引入无法重建的派生值，导致重建后数据丢失与漂移。任何写操作必须走命令侧，读模型只由投影器写入（A1/A4）。
- **为什么计数以权威库为准？** MySQL 事务保证计数与投票流水同时成功或同时失败；读模型计数是异步投影的副本，允许秒级延迟，漂移时可从权威库全量重建修复（A3/A5）。
- **一人一票怎么保证？** `votes(target_type, target_id, user_id)` 联合唯一约束，并发下只有一条 INSERT 成功；改票在同一事务内先减旧计数再加新计数。
- **投影幂等与断点续投**：以 question_id 作为宽文档 `_id` 覆盖写入；MongoDB `projection_checkpoint` 记录最后处理的事件号，重启后从断点继续。
- **热度分**：`up*2 - down + answer_count*3 + 时效分`，由投影器统一计算写入，查询时不再现算，便于建索引。

# 项目二：用 MongoDB 开发员工信息管理系统

> 整周实训 · NoSQL 数据库课程设计 · 24 课时
>
> 数据存储组合：**MongoDB 4.0（派生读库与文档档案）+ MySQL 8.0（权威主数据与事务）**
>
> 架构：**多语言持久化（Polyglot Persistence）+ 权威库 / 派生库纵向分工 + Outbox 事件驱动最终一致**

## 一、项目简介

人力资源部门的员工信息系统，管理员工主档（工号、姓名、部门、薪资、入职时间、在职状态）、弹性档案（技能、项目经历、证书）、薪资流水与审计日志。系统写入走 MySQL 权威库，查询走 MongoDB 派生库，两侧通过事务性发件箱（Outbox）+ 独立 Worker 实现最终一致。

- **MySQL 权威库**：负责写入、事务、约束与薪资流水；不承担列表与报表查询。
- **MongoDB 派生库**：负责宽表快照、聚合报表、审计日志与弹性档案；不作为权威数据源，页面只读。
- **Outbox**：业务表与事件表在同一个 MySQL 本地事务写入，业务成功则事件必达；Worker 幂等投影，不反向写权威库。

## 二、目录结构

```
employee-hr-system/
├── config.py                # 连接串与同步参数（改这里一处）
├── requirements.txt         # pymysql / pymongo
├── sql/
│   ├── 01_mysql_schema.sql  # MySQL 四张表 + 约束 + 初始部门
│   └── 02_mongo_indexes.js  # MongoDB 四个集合 + 索引（含 TTL）
├── src/
│   ├── common/db.py         # 连接管理 + MySQL 事务上下文
│   ├── common/errors.py     # 领域异常
│   ├── command/service.py   # 命令侧：校验/取号/增删改/流水/Outbox（同事务）
│   ├── query/service.py     # 查询侧：列表/详情/报表（只读 MongoDB）
│   ├── sync/projector.py    # 幂等投影 + 部门统计物化 + 一键重建
│   ├── sync/worker.py       # Outbox Worker：防重/防丢/防乱序/重试/延迟统计
│   └── reconcile/checker.py # 两库对账：缺档/薪资/状态/版本差异
├── scripts/
│   ├── seed.py              # 造数（默认 1 万条）
│   └── cli.py               # 命令行演示入口
├── tests/                   # 并发/索引/延迟/对账/报表耗时测试
├── tools/mongo_cn/          # MongoDB 中文数据浏览页（只读，答辩演示用）
│   ├── server.py            # 标准库 HTTP 服务 + 中文数据 API
│   ├── index.html           # 全中文界面：集合导航/搜索/报表/对账
│   ├── start.bat            # 一键启动（http://127.0.0.1:8765）
│   └── preview/             # 三个视图的实际渲染截图
├── docs/
│   ├── ARCHITECTURE.md      # 架构图、七条数据流向、表与集合、同步与对账策略
│   ├── TEST_REPORT.md       # 测试结果填入模板
│   └── SUBMISSION_GUIDE.md  # 提交操作指南（GitHub 推送 + Trae 过程证据）
└── reports/                 # 测试输出（.gitignore 已排除）
```

## 三、环境准备

| 软件 | 版本 | 说明 |
|---|---|---|
| MySQL | 8.0+ | 已在本机确认可用（8.0.44） |
| MongoDB | 4.0+ | 已在本机安装 8.0.4（`E:/mongodb`），以单节点副本集 `rs0` 运行 |
| Python | 3.8+ | 本仓库用 3.13 实测通过 |
| Git | 任意 | 仓库版本管理 |

本机 MongoDB 服务端位于 `E:/mongodb/bin/mongod.exe`，数据目录 `E:/mongodb/data/rs0`。
重启命令（Windows，无 `--fork`，需另开一个终端窗口常驻）：
```bash
E:/mongodb/bin/mongod.exe --dbpath E:/mongodb/data/rs0 --replSet rs0 --bind_ip 127.0.0.1 --port 27017
```
副本集已初始化（PRIMARY），无需再次 `rs.initiate`。若换机器请按 `config.py` 调整 `MONGO_URI`。

## 四、快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt
# 国内网络建议指定镜像：pip install -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

# 2. 建库建表（MySQL）—— Windows 下务必带 --default-character-set=utf8mb4，否则中文乱码
mysql -u root -p --default-character-set=utf8mb4 < sql/01_mysql_schema.sql

# 3. 建集合与索引（MongoDB）
mongosh "mongodb://127.0.0.1:27017/hr_readmodel" --file sql/02_mongo_indexes.js

# 4. 造数（1 万条，用于性能验收）
python scripts/seed.py 10000

# 5. 启动 Outbox Worker（终端 A，常驻）
python -c "from src.sync.worker import run_forever; run_forever()"

# 6. 命令行演示（终端 B）
python scripts/cli.py list --page 1
python scripts/cli.py create --name 张三 --dept 1 --salary 12000 --hire 2024-01-01
python scripts/cli.py report
python scripts/cli.py reconcile
```

> 修改连接信息：只改 `config.py` 一处；MySQL 密码默认 `123456`，按本机实际调整。

## 五、功能与验收对照

| 编号 | 功能 | 实现位置 |
|---|---|---|
| F1 | 员工列表（分页/部门/入职区间/工号排序） | `src/query/service.py::list_employees` |
| F2 | 员工详情（主档 + 弹性档案） | `src/query/service.py::get_employee` |
| F3 | 新增员工（白名单校验 + 工号并发唯一） | `src/command/service.py::create_employee` |
| F4 | 修改员工（薪资流水 + 乐观锁） | `src/command/service.py::update_employee` |
| F5 | 删除与恢复（软删除） | `src/command/service.py::delete/restore_employee` |
| F6 | 部门统计（物化 + 实时聚合双路径） | `src/query/service.py::dept_report*` |
| F7 | 两库对账（缺档/薪资/状态差异） | `src/reconcile/checker.py` |

| 编号 | 非功能 | 测试脚本 |
|---|---|---|
| N1 | 工号并发唯一 | `tests/test_concurrency.py` |
| N2 | 列表 P95 < 200ms（走索引） | `tests/test_index_plan.py` |
| N3 | 同步延迟 P95 < 1s | `tests/test_sync_latency.py` |
| N4 | 故障可恢复、对账为 0 | `tests/test_reconcile.py` |

## 六、Trae 使用说明

本项目按实训指导书「全程在 Trae 内完成」的要求组织，在 Trae（AI IDE）中的使用方式如下：

### 6.1 环境准备
1. 在 Trae 中打开项目根目录（`File → Open Folder`）。
2. 用 Trae 内置终端创建并进入虚拟环境、安装依赖：
   ```bash
   python -m venv .venv
   # Windows 激活：.venv\Scripts\activate
   pip install -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt
   ```
3. 连接信息集中在 `config.py`，口令从环境变量读取（见 `.env.example`），仓库中不出现真实口令。

### 6.2 编码与 AI 协作
- 所有源文件在 Trae 编辑器内编写；`src/` 按命令侧、查询侧、同步、对账分包。
- 可使用 Trae 的 AI 对话、Builder 智能体与 CUE 补全辅助生成代码，但生成的代码须能本人解释——答辩会随机抽查。
- 修改连接参数只改 `config.py` 一处，其余模块统一从此处读取。

### 6.3 运行与调试
- 启动服务、运行测试脚本、阅读报错并修复，全部在 Trae 内置终端完成。
- 常用命令见第四节「快速开始」；把报错交给 AI 分析的过程建议截图留痕（D5 过程证据要求）。
- 中文数据浏览页：双击 `tools/mongo_cn/start.bat`，访问 `http://127.0.0.1:8765`。

### 6.4 版本管理
- 用 Trae 左侧**源代码管理（Source Control）**面板完成暂存、提交与推送。
- 提交信息带 `feat:` / `fix:` / `docs:` / `refactor:` 前缀，不少于 6 次有意义的提交。
- 推送到 GitHub 使用 HTTPS + 个人访问令牌（PAT），GitHub 已不支持账号口令认证。
- 完整提交步骤见 [`docs/SUBMISSION_GUIDE.md`](docs/SUBMISSION_GUIDE.md)。

## 七、设计结论（答辩要点）

1. **为什么不用跨库事务？** MySQL 与 MongoDB 无共享事务协调器，两阶段提交代价高且脆弱；拆成「MySQL 本地事务 + Outbox 事件 + 异步幂等投影」，以最终一致换取可用性与性能，事务边界只覆盖 MySQL（A1）。
2. **为什么不做双向同步？** MongoDB 是派生库，允许从权威库全量重建；若反向写回会引入双主冲突与循环放大，破坏「权威库唯一数据源」原则。因此同步严格单向 MySQL → MongoDB（5.3-2）。
3. **为什么派生库只读？** 所有写入经命令侧进入权威库，保证约束、事务与流水完整；页面直改派生库会绕过校验并造成不可重建的漂移（A3）。
4. **幂等与顺序**：投影以工号为过滤条件 upsert，重复投递结果不变；单 Worker 按 event_id 升序消费保证同一员工事件有序；并行消费须按工号哈希分片。

详细论证与七条数据流向见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

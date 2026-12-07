# Trae 使用记录（提交前请按真实过程补充截图路径）

> 本文件为记录模板。请把实际截图放入 `docs/screenshots/`，并在此登记文件名与说明。
> 指导书 D4 要求：编辑与终端运行截图、源代码管理面板提交截图、GitHub 仓库页截图、AI 对话记录。

| 序号 | 环节 | 截图文件名 | 说明 |
|---|---|---|---|
| 1 | 环境搭建 | `screenshots/01_venv_pip.png` | Trae 内置终端创建 venv 并安装依赖 |
| 2 | 编码 | `screenshots/02_editor.png` | Trae 编辑器中编写服务层代码 |
| 3 | 运行调试 | `screenshots/03_run.png` | 内置终端启动 Flask 服务 |
| 4 | 报错分析 | `screenshots/04_ai_debug.png` | 把报错交给 AI 分析的过程 |
| 5 | 提交 | `screenshots/05_commit.png` | 源代码管理面板提交记录 |
| 6 | 仓库 | `screenshots/06_github.png` | GitHub 仓库页与提交列表 |

## AI 对话记录

- 提问：如何用 Redis 的 SADD 实现并发下昵称唯一占位？
  结论：SADD 是单条原子命令，返回 1 的线程获得占位；MySQL 唯一索引做最终裁决。
- 提问：写后异步落库如何避免进程被杀丢消息？
  结论：BRPOPLPUSH 取出并移动到处理中队列，MySQL 成功后 LREM；重启时回放处理中队列。

"""一键启动/停止聊天室全部服务（MySQL + Redis + Flask）。

用法:
    python scripts/start_all.py            # 启动全部（已运行的自动跳过）
    python scripts/start_all.py --stop     # 停止全部
    python scripts/start_all.py --status   # 仅查看状态

设计要点:
  - 按端口检测服务是否已在线，避免重复启动导致端口占用报错。
  - 子进程以 DETACHED_PROCESS 启动，脚本退出后服务继续运行。
  - 每个服务的 stdout/stderr 重定向到 logs/ 目录，便于排错。
  - 停止时按端口精确查找 PID，避免误杀其他进程。
"""
import argparse
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

# ---- 路径与命令配置（与 docs/installation.md 保持一致）----
TOOLS = Path(r"C:\Users\Administrator\tools")
MYSQL_DIR = TOOLS / "mysql-8.0.40-winx64"
REDIS_DIR = TOOLS / "redis-5.0.14.1"
APP_DIR = Path(__file__).resolve().parent.parent  # chatroom/ 根目录

PYTHON = Path(sys.executable)  # 用当前解释器（依赖已装在此环境）
LOG_DIR = APP_DIR / "logs"

SERVICES = [
    {
        "name": "MySQL 8.0.40",
        "port": 3306,
        "cmd": [
            str(MYSQL_DIR / "bin" / "mysqld.exe"),
            f"--basedir={MYSQL_DIR}",
            f"--datadir={MYSQL_DIR / 'data'}",
            "--port=3306",
            "--bind-address=127.0.0.1",
            "--character-set-server=utf8mb4",
            "--collation-server=utf8mb4_unicode_ci",
            "--default-authentication-plugin=mysql_native_password",
            "--console",
        ],
        "cwd": str(MYSQL_DIR),
        "log": "mysql.log",
    },
    {
        "name": "Redis 5.0.14.1",
        "port": 6379,
        "cmd": [
            str(REDIS_DIR / "redis-server.exe"),
            "redis.windows.conf",
            "--port", "6379",
            "--bind", "127.0.0.1",
            "--appendonly", "yes",
        ],
        "cwd": str(REDIS_DIR),
        "log": "redis.log",
    },
    {
        "name": "Flask 聊天室",
        "port": 5000,
        "cmd": [str(PYTHON), "-m", "src.app"],
        "cwd": str(APP_DIR),
        "log": "flask.log",
    },
]


def port_open(port, host="127.0.0.1", timeout=0.3):
    """端口是否有人监听。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def pid_by_port(port):
    """通过 netstat 找到监听指定端口的 PID（仅 LISTENING）。"""
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True, encoding="utf-8", errors="ignore")
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        if "LISTENING" not in line:
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        local = parts[1]
        if local.endswith(f":{port}") and parts[3] == "LISTENING":
            pid = parts[4]
            if pid.isdigit() and pid not in pids:
                pids.append(pid)
    return pids


def start_service(svc):
    """启动单个服务，返回是否新启动。"""
    if port_open(svc["port"]):
        print(f"  [跳过] {svc['name']:<16} 端口 {svc['port']} 已在运行")
        return False

    LOG_DIR.mkdir(exist_ok=True)
    log_path = LOG_DIR / svc["log"]
    logf = open(log_path, "a", encoding="utf-8", errors="replace")
    logf.write(f"\n===== 启动于 {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
    logf.flush()

    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

    try:
        proc = subprocess.Popen(
            svc["cmd"],
            cwd=svc["cwd"],
            stdout=logf,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            close_fds=True,
        )
    except Exception as e:
        print(f"  [失败] {svc['name']:<16} 无法启动: {e}")
        return False

    # 等待端口就绪
    ok = False
    for _ in range(60):  # 最多 60 秒
        if port_open(svc["port"]):
            ok = True
            break
        if proc.poll() is not None:
            break
        time.sleep(1)

    if ok:
        print(f"  [启动] {svc['name']:<16} 端口 {svc['port']} 就绪 (PID {proc.pid})")
    else:
        print(f"  [失败] {svc['name']:<16} 启动后端口未就绪，请查看日志 {log_path}")
    return ok


def stop_service(svc):
    """按端口停止服务。"""
    pids = pid_by_port(svc["port"])
    if not pids:
        print(f"  [跳过] {svc['name']:<16} 端口 {svc['port']} 未在运行")
        return
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/PID", pid],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            print(f"  [停止] {svc['name']:<16} PID {pid}")
        except Exception as e:
            print(f"  [失败] {svc['name']:<16} 停止 PID {pid} 出错: {e}")


def show_status():
    print("服务状态:")
    for svc in SERVICES:
        state = "运行中" if port_open(svc["port"]) else "未运行"
        pids = pid_by_port(svc["port"]) if state == "运行中" else []
        pid_txt = f" (PID {', '.join(pids)})" if pids else ""
        print(f"  {svc['name']:<16} 端口 {svc['port']:<5} {state}{pid_txt}")

    # 健康检查（若 Flask 在线）
    if port_open(5000):
        try:
            import urllib.request
            with urllib.request.urlopen("http://127.0.0.1:5000/health", timeout=3) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            print(f"  健康检查: {body}")
        except Exception as e:
            print(f"  健康检查失败: {e}")


def main():
    parser = argparse.ArgumentParser(description="一键管理聊天室全部服务")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--stop", action="store_true", help="停止全部服务")
    group.add_argument("--status", action="store_true", help="仅查看状态")
    args = parser.parse_args()

    print("=" * 56)
    print("聊天室服务管理器  (MySQL + Redis + Flask)")
    print("=" * 56)

    if args.status:
        show_status()
        return

    if args.stop:
        print("停止服务（按 Flask -> Redis -> MySQL 顺序）:")
        for svc in reversed(SERVICES):
            stop_service(svc)
        print("\n已全部停止。")
        return

    # 默认：启动
    print("启动服务（按 MySQL -> Redis -> Flask 顺序）:")
    for svc in SERVICES:
        start_service(svc)

    print()
    show_status()
    if port_open(5000):
        print("\n聊天室已就绪: http://127.0.0.1:5000")
        print("停止服务: 双击桌面「聊天室-停止」或运行 python scripts/start_all.py --stop")


if __name__ == "__main__":
    main()

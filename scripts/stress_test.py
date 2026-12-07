"""N1 并发正确性验证：10 线程 × 10 轮登录同一昵称。

用法：先启动 flask 服务，再运行 python scripts/stress_test.py
验收：10*10 次请求中仅 1 次成功进入聊天室，账号表仅 1 行。
"""
import concurrent.futures
import sys
import threading
import time
import uuid

import requests

BASE = "http://127.0.0.1:5000"
NICK = "stress_" + uuid.uuid4().hex[:8]
THREADS, ROUNDS = 10, 10
lock = threading.Lock()
results = {"ok": 0, "dup": 0, "error": 0}


def attempt():
    s = requests.Session()
    try:
        r = s.post(
            BASE + "/login", data={"nickname": NICK},
            allow_redirects=False, timeout=5,
        )
        with lock:
            if r.status_code == 302 and "/chat" in r.headers.get("Location", ""):
                results["ok"] += 1
            elif r.status_code == 200 and "已被占用" in r.text:
                results["dup"] += 1
            else:
                results["error"] += 1
    except requests.RequestException:
        with lock:
            results["error"] += 1


def main():
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=THREADS) as ex:
        futures = [ex.submit(attempt) for _ in range(THREADS * ROUNDS)]
        for f in futures:
            f.result()
    elapsed = time.perf_counter() - start
    print(f"请求总数：{THREADS * ROUNDS}，昵称：{NICK}")
    print(f"成功登录：{results['ok']}，重复拒绝：{results['dup']}，异常：{results['error']}")
    print(f"耗时：{elapsed:.3f} 秒")
    print("结论：" + ("通过：仅 1 次成功" if results["ok"] == 1 else "未通过：成功次数不为 1"))
    return 0 if results["ok"] == 1 else 1


if __name__ == "__main__":
    sys.exit(main())

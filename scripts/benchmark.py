"""N2/N3 延迟验证：发送接口 P95 与消息落地时延。

用法：先启动服务与归档线程，再运行 python scripts/benchmark.py
输出写入 docs/benchmark_result.txt（真实测量，不伪造）。
"""
import sys
import time
import uuid
from pathlib import Path

import requests

BASE = "http://127.0.0.1:5000"
ROOT = Path(__file__).resolve().parent.parent
N = 200


def p95(values):
    values = sorted(values)
    return values[int(len(values) * 0.95) - 1]


def main():
    nick = "bench_" + uuid.uuid4().hex[:8]
    s = requests.Session()
    s.post(BASE + "/login", data={"nickname": nick}, timeout=5)

    latencies = []
    keys = []
    for i in range(N):
        content = f"benchmark {i} {uuid.uuid4().hex[:6]}"
        t0 = time.perf_counter()
        r = s.post(BASE + "/chat", data={"content": content}, timeout=5)
        latencies.append((time.perf_counter() - t0) * 1000)
        if r.status_code != 200:
            print("请求失败，状态码", r.status_code)
            sys.exit(1)

    # 通过 /api/stats 读取归档进度，并轮询直到待归档队列清空
    t_start = time.perf_counter()
    landed = None
    while time.perf_counter() - t_start < 15:
        stats = s.get(BASE + "/api/stats", timeout=5).json()
        if stats["pending"] == 0 and stats["processing"] == 0:
            landed = (time.perf_counter() - t_start) * 1000
            break
        time.sleep(0.1)

    lines = [
        f"样本数：{N}",
        f"发送接口 P50：{sorted(latencies)[N//2]:.2f} ms",
        f"发送接口 P95：{p95(latencies):.2f} ms",
        f"发送接口 MAX：{max(latencies):.2f} ms",
        f"全部消息归档可见耗时：{landed:.2f} ms" if landed else "归档超时未完成",
        f"热窗口长度：{stats['hot_size']}",
    ]
    text = "\n".join(lines) + "\n"
    print(text)
    out = ROOT / "docs" / "benchmark_result.txt"
    out.write_text(text, encoding="utf-8")
    print("结果已写入", out)
    return 0 if p95(latencies) < 100 else 1


if __name__ == "__main__":
    sys.exit(main())

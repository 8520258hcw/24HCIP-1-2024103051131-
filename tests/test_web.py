"""Flask 端到端冒烟测试：fakeredis + 内存假 MySQL，无需真实服务。

运行：python tests/test_web.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_core import FakeMySQL, FakeRedisStore

import src.web.routes as routes
from src.app import create_app
from src.services.archiver import ArchiveWorker
from src.services.persistence import PersistenceService
from src.services.realtime import RealtimeService

PASS, FAIL = [], []


def check(name, condition, detail=""):
    (PASS if condition else FAIL).append(name)
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f"  {detail}" if detail else ""))


def main():
    rds = FakeRedisStore()
    rds.client.flushall()
    mysql = FakeMySQL()
    rt = RealtimeService(rds)
    ps = PersistenceService(mysql)
    services = {
        "redis": rds, "mysql": mysql, "realtime": rt, "persistence": ps,
        "archiver": ArchiveWorker(rt, ps), "degraded": set(),
    }
    app = create_app(start_worker=False)
    routes.bp.app_services = services
    app.config["TESTING"] = True
    c = app.test_client()

    check("健康检查正常", c.get("/health").status_code == 200)
    r = c.get("/")
    check("登录页渲染", r.status_code == 200 and "输入昵称进入" in r.get_data(as_text=True))

    r = c.post("/", data={"nickname": "alice"}, follow_redirects=False)
    check("登录成功跳转并下发 HttpOnly Cookie",
          r.status_code == 302 and "/chat" in r.headers.get("Location", "")
          and "chat_token" in r.headers.get("Set-Cookie", "")
          and "HttpOnly" in r.headers.get("Set-Cookie", ""))

    r = c.post("/chat", data={"content": "你好"}, follow_redirects=False)
    check("发送消息成功", r.status_code == 302)
    r = c.get("/chat")
    t = r.get_data(as_text=True)
    check("聊天页显示消息与在线用户", r.status_code == 200 and "你好" in t and "在线用户" in t)

    r = c.post("/chat", data={"content": "你好"}, follow_redirects=True)
    check("重复内容被拒且提示剩余秒数", "120 秒" in r.get_data(as_text=True))

    check("历史页可访问", c.get("/history").status_code == 200)
    stats = c.get("/api/stats").get_json()
    check("统计接口返回热窗口长度", isinstance(stats.get("hot_size"), int), str(stats))

    r = c.get("/logout", follow_redirects=False)
    check("登出跳转登录页", r.status_code == 302)
    r = c.get("/chat", follow_redirects=False)
    check("登出后访问聊天页跳回登录", r.status_code == 302 and r.headers.get("Location", "").endswith("/"))

    print("\n===== 汇总 =====")
    print(f"通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：" + ", ".join(FAIL))
        sys.exit(1)
    print("全部页面路由验证通过。")


if __name__ == "__main__":
    main()

"""配置读取：环境变量优先，其次 .env 文件，最后使用本地开发默认值。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def load_dotenv():
    """极简 .env 解析，避免额外依赖；已存在的环境变量不被覆盖。"""
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


load_dotenv()


class Config:
    MYSQL_HOST = os.getenv("MYSQL_HOST", "127.0.0.1")
    MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
    MYSQL_USER = os.getenv("MYSQL_USER", "root")
    MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "")
    MYSQL_DB = os.getenv("MYSQL_DB", "chatroom")

    REDIS_HOST = os.getenv("REDIS_HOST", "127.0.0.1")
    REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_DB = int(os.getenv("REDIS_DB", "0"))
    REDIS_PASSWORD = os.getenv("REDIS_PASSWORD", "") or None

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret-change-me")
    FLASK_DEBUG = os.getenv("FLASK_DEBUG", "0") == "1"

    # 业务参数（与指导书保持一致）
    NICKNAME_MAX = 32
    CONTENT_MAX = 500
    HOT_WINDOW_SIZE = 200        # 热窗口最多 200 条（F7）
    FIRST_PAGE_SIZE = 20         # 首屏 20 条（F3）
    HISTORY_PAGE_SIZE = 20       # 历史每页 20 条（F6）
    TOKEN_TTL = 1800             # 30 分钟无操作重新登录（F2）
    SPAM_TTL = 120               # 120 秒内重复内容拒绝（F4）
    ONLINE_TIMEOUT = 600         # 10 分钟无活动视为离线（F5）
    ARCHIVE_BATCH = 50           # 归档批大小
    ARCHIVE_INTERVAL = 1.0       # 归档轮询间隔（秒），决定最大丢失时间窗

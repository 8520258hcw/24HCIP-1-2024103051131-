"""Flask 应用工厂：组装服务层，不把存储客户端暴露给视图层。"""
import logging
from pathlib import Path

from flask import Flask

from .config import Config
from .db import MySQLStore
from .redis_client import RedisStore
from .services.archiver import ArchiveWorker
from .services.persistence import PersistenceService
from .services.realtime import RealtimeService
from .web.routes import bp


def create_app(config=Config, start_worker=True):
    web_dir = Path(__file__).resolve().parent / "web"
    app = Flask(
        __name__,
        template_folder=str(web_dir / "templates"),
        static_folder=str(web_dir / "static"),
    )
    app.config["SECRET_KEY"] = config.SECRET_KEY

    mysql = MySQLStore(config)
    redis_store = RedisStore(config)
    realtime = RealtimeService(redis_store, config)
    persistence = PersistenceService(mysql)
    archiver = ArchiveWorker(realtime, persistence, config)

    services = {
        "mysql": mysql,
        "redis": redis_store,
        "realtime": realtime,
        "persistence": persistence,
        "archiver": archiver,
        "degraded": set(),
    }
    bp.app_services = services
    app.register_blueprint(bp)

    if start_worker:
        archiver.start()
        # 定时清理离线用户：每 30 秒扫描一次活跃时间映射
        def _cleanup():
            import threading
            import time

            def loop():
                while True:
                    time.sleep(30)
                    try:
                        realtime.cleanup_offline()
                    except Exception as exc:
                        logging.getLogger(__name__).warning("离线清理异常：%s", exc)

            threading.Thread(target=loop, name="online-cleaner", daemon=True).start()

        _cleanup()

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5000, debug=Config.FLASK_DEBUG, use_reloader=False)

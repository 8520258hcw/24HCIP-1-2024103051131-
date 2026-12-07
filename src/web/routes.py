"""视图层路由：不导入 redis / pymysql，所有读写经由服务层。"""
import time
import uuid
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from ..config import Config
from ..db import StorageUnavailable
from ..services.archiver import ArchiveWorker

bp = Blueprint("web", __name__)

COOKIE_TOKEN = "chat_token"


def _services():
    return g.app_services


def _client_ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()


def _current_user():
    """从 Cookie 取令牌，经实时服务校验；返回昵称或 None。"""
    token = request.cookies.get(COOKIE_TOKEN, "")
    realtime = _services()["realtime"]
    try:
        nickname = realtime.verify_token(token)
    except StorageUnavailable:
        nickname = None
    g.chat_token = token
    g.nickname = nickname
    return nickname


def _login_required(view):
    from functools import wraps

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _current_user():
            return redirect(url_for("web.login"))
        # F5 心跳：每次请求视为一次活动
        try:
            _services()["realtime"].heartbeat(g.nickname)
        except StorageUnavailable:
            pass
        return view(*args, **kwargs)

    return wrapped


@bp.before_app_request
def _inject_services():
    g.app_services = bp.app_services


@bp.route("/health")
def health():
    services = _services()
    return jsonify(
        {
            "redis": services["redis"].ping(),
            "mysql": services["mysql"].ping(),
        }
    )


@bp.route("/", methods=["GET", "POST"])
def login():
    services = _services()
    realtime, persistence = services["realtime"], services["persistence"]

    if request.method == "POST":
        nickname = (request.form.get("nickname") or "").strip()
        if not (1 <= len(nickname) <= Config.NICKNAME_MAX):
            flash(f"昵称必须为 1 至 {Config.NICKNAME_MAX} 位字符。")
            return render_template("login.html", nickname=nickname)
        try:
            if not realtime.claim_nickname(nickname):
                flash("该昵称已被占用，请换一个。")
                return render_template("login.html", nickname=nickname)

            # MySQL 不可用则降级放行：Redis 占位仍生效，页面给出提示。
            mysql_ok = True
            try:
                persistence.create_account(nickname)
                persistence.audit(nickname, "login", _client_ip())
            except StorageUnavailable:
                mysql_ok = False
                services["degraded"].add(nickname)
                flash("持久层暂时不可用，已进入降级模式：消息仅保存在缓存，稍后补写。")

            token = realtime.issue_token(nickname)
            realtime.mark_online(nickname)
            resp = redirect(url_for("web.chat"))
            resp.set_cookie(
                COOKIE_TOKEN, token,
                max_age=Config.TOKEN_TTL,
                httponly=True, samesite="Lax",
            )
            return resp
        except StorageUnavailable:
            flash("实时服务不可用，请稍后再试。")

    return render_template("login.html", nickname="")


@bp.route("/chat", methods=["GET", "POST"])
@_login_required
def chat():
    services = _services()
    realtime, persistence = services["realtime"], services["persistence"]
    nickname = g.nickname

    if request.method == "POST":
        content = (request.form.get("content") or "").strip()
        if not content:
            flash("消息内容不能为空。")
        elif len(content) > Config.CONTENT_MAX:
            flash(f"单条消息不能超过 {Config.CONTENT_MAX} 字。")
        else:
            try:
                blocked, remaining = realtime.check_spam(nickname, content)
                if blocked:
                    flash(f"120 秒内不能发送相同内容，请等待 {remaining} 秒。")
                else:
                    msg = {
                        "idempotency_key": str(uuid.uuid4()),
                        "nickname": nickname,
                        "content": content,
                        "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3],
                    }
                    realtime.push_message(msg)
            except StorageUnavailable:
                flash("实时服务不可用，消息发送失败，请重试。")
        return redirect(url_for("web.chat"))

    # F3：先读 Redis 热窗口，为空才回源 MySQL（旁路缓存）
    try:
        messages = realtime.read_hot(Config.FIRST_PAGE_SIZE)
        if not messages:
            messages = persistence.recent_messages(Config.HOT_WINDOW_SIZE)
            realtime.backfill_hot(messages)
            messages = messages[: Config.FIRST_PAGE_SIZE]
        online = realtime.online_users()
    except StorageUnavailable:
        messages = []
        online = []
        flash("数据服务暂时不可用，请稍后刷新。")

    return render_template(
        "chat.html",
        nickname=nickname,
        messages=messages,
        online=online,
        degraded=nickname in services["degraded"],
        max_len=Config.CONTENT_MAX,
    )


@bp.route("/history")
@_login_required
def history():
    """F6：历史分页固定走 MySQL，不读缓存（缓存只留 200 条热消息）。"""
    services = _services()
    try:
        cursor = request.args.get("cursor", type=int)
        rows, has_more = services["persistence"].history_page(
            cursor, Config.HISTORY_PAGE_SIZE
        )
        degraded = False
    except StorageUnavailable:
        rows, has_more, degraded = [], False, True
        flash("MySQL 不可用，历史记录暂不可查；实时聊天仍可使用。")
    return render_template(
        "history.html",
        messages=rows,
        has_more=has_more,
        cursor=rows[-1]["db_id"] if rows else None,
        degraded=degraded,
        nickname=g.nickname,
    )


@bp.route("/logout")
@_login_required
def logout():
    services = _services()
    nickname = g.nickname
    try:
        services["realtime"].logout(nickname, getattr(g, "chat_token", ""))
        try:
            services["persistence"].audit(nickname, "logout", _client_ip())
        except StorageUnavailable:
            pass
        services["degraded"].discard(nickname)
    except StorageUnavailable:
        pass
    resp = redirect(url_for("web.login"))
    resp.delete_cookie(COOKIE_TOKEN)
    flash("已安全退出。")
    return resp


@bp.route("/api/stats")
@_login_required
def api_stats():
    """供验收脚本读取热窗口长度与归档状态。"""
    realtime = _services()["realtime"]
    try:
        pending, processing = realtime.pending_count()
        return jsonify(
            {
                "hot_size": realtime.hot_size(),
                "online_count": realtime.online_count(),
                "pending": pending,
                "processing": processing,
                "archive": _services()["archiver"].stats,
            }
        )
    except StorageUnavailable:
        abort(503)

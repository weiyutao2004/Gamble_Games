"""赌场游戏模拟器 —— Flask 应用入口。

运行方式：
    python app.py
      或
    flask --app app run

技术要点：
- templates/ 与 static/ 位于项目根目录，Flask 的 __name__=__main__ 会自动找到；
- api 蓝图注册在 /api/*；根路径 / 渲染单页前端 index.html；
- create_app 支持注入 rng_seed，仅供单元测试固定结果使用；
- 启动时调用 users.ensure_admin_user / ensure_super_admin 引导管理员与
  **超级管理员（赌场开设者）**账号（无需手动跑脚本）。账号密码等可调参数
  统一在 casino/config.py 配置（ADMIN_USERNAME / ADMIN_PASSWORD /
  SUPER_ADMIN_USERNAME / SUPER_ADMIN_PASSWORD），超管密码默认每次启动都
  同步为配置值（SUPER_ADMIN_RESET_PASSWORD_ON_START）。
- 超管账号初始积分为 0、允许为负，代表赌场盈亏账本（见 casino/house.py）。
"""
from flask import Flask, abort, redirect, render_template, session

from casino.routes import bp as api_bp


def admin_credentials() -> tuple:
    """引导管理员账号的用户名/密码（唯一来源：casino/config.py）。"""
    from casino.config import ADMIN_PASSWORD, ADMIN_USERNAME

    return ADMIN_USERNAME, ADMIN_PASSWORD


def super_admin_credentials() -> tuple:
    """引导超级管理员（赌场开设者）账号的用户名/密码（唯一来源：casino/config.py）。"""
    from casino.config import SUPER_ADMIN_PASSWORD, SUPER_ADMIN_USERNAME

    return SUPER_ADMIN_USERNAME, SUPER_ADMIN_PASSWORD


def ensure_admin() -> dict:
    """确保管理员账号存在，返回 ensure_admin_user 的结果（供启动日志/测试复用）。"""
    from casino import config, users
    username, password = admin_credentials()
    return users.ensure_admin_user(
        username,
        password,
        reset_password=config.ADMIN_RESET_PASSWORD_ON_START,
    )


def ensure_super_admin() -> dict:
    """确保超级管理员（赌场开设者 / 赌场账户）账号存在。

    注意用 SUPER_ADMIN_RESET_PASSWORD_ON_START（默认 True）：赌场账户是系统账号，
    每次启动都把密码同步为 config 配置值，保证配置里写的密码永远能登录。
    （bug 修复记录：旧代码误传 ADMIN_RESET_PASSWORD_ON_START，导致历史残留
    旧密码的超管账号永远无法用配置密码登录。）
    """
    from casino import config, users
    username, password = super_admin_credentials()
    return users.ensure_super_admin(
        username,
        password,
        reset_password=config.SUPER_ADMIN_RESET_PASSWORD_ON_START,
    )


def create_app(rng_seed: int | None = None, bootstrap_admin: bool = True) -> Flask:
    from casino import config
    from casino.games import build_games

    # 启动时构建游戏注册表（生产不传种子 -> 纯随机）
    build_games(seed=rng_seed)

    # 多人牌桌：创建公共牌桌并启动状态机推进线程（幂等；守护线程随进程退出）
    # 测试若需要确定性推进，可在 fixture 里 tables.manager.stop() 后手动 tick(at)。
    from casino.tables import manager as table_manager
    table_manager.start()

    # 德州扑克多人对战房间：玩家对赌（底池/行动顺序/边池/摊牌）的状态机线程，同上。
    from casino.rooms import manager as room_manager
    room_manager.start()

    app = Flask(__name__)
    app.secret_key = config.SECRET_KEY
    app.register_blueprint(api_bp)

    # 引导管理员账号：不存在则创建；被"抢注"则提权并换回配置密码
    if bootstrap_admin:
        ensure_admin()
        ensure_super_admin()          # 赌场开设者（赌场账户，初始 0、可为负）

    @app.get("/")
    def index():
        """渲染 SPA 前端首页（未登录时由前端跳转到 /login）"""
        return render_template("index.html")

    @app.get("/login")
    def login_page():
        """登录/注册页；已登录用户直接回大厅"""
        if session.get("username"):
            return redirect("/")
        return render_template("login.html")

    @app.get("/admin")
    def admin_page():
        """管理面板页面；数据由前端调用 /api/admin/* 拉取（接口自带权限校验）"""
        from casino import users

        username = session.get("username")
        if not username:
            return redirect("/login")
        # 管理员与超级管理员（赌场开设者）都放行：is_admin 只认 role=="admin"，
        # 若用它做守卫，超管登录后打开 /admin 会被 403 挡在门外。
        if not users.is_admin_or_above(username):
            abort(403)
        return render_template("admin.html")

    @app.errorhandler(403)
    def forbidden(_err):
        return ("<h3>403 · 需要管理员权限</h3>"
                "<p><a href='/'>返回大厅</a> &nbsp;|&nbsp; <a href='/login'>切换账号</a></p>", 403)

    return app


app = create_app()

if __name__ == "__main__":
    # host=0.0.0.0 允许局域网访问；每位玩家需注册/登录后独立游戏
    app.run(host="0.0.0.0", port=5000, debug=True)

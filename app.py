"""赌场游戏模拟器 —— Flask 应用入口。

运行方式：
    python app.py            # 开发模式（带 debug 与自动重载，仅本机）
    python serve.py          # 生产模式（waitress，可开放到局域网）
      或
    flask --app app run

技术要点：
- templates/ 与 static/ 位于项目根目录，Flask 的 __name__=__main__ 会自动找到；
- api 蓝图注册在 /api/*；根路径 / 渲染单页前端 index.html；
- create_app 支持注入 rng_seed，仅供单元测试固定结果使用。
"""
import os

from flask import Flask, render_template

from casino.routes import bp as api_bp


def create_app(rng_seed: int | None = None) -> Flask:
    from casino.games import build_games

    # 启动时构建游戏注册表（生产不传种子 -> 纯随机）
    build_games(seed=rng_seed)

    app = Flask(__name__)
    # 默认值仅供本机学习使用；对外提供服务时用 CASINO_SECRET_KEY 覆盖
    app.secret_key = os.environ.get("CASINO_SECRET_KEY") or "casino-demo-secret"
    app.register_blueprint(api_bp)

    @app.get("/")
    def index():
        """渲染 SPA 前端首页"""
        return render_template("index.html")

    return app


app = create_app()

if __name__ == "__main__":
    # host=127.0.0.1 仅在本地可访问；需要局域网访问可改为 0.0.0.0
    app.run(host="127.0.0.1", port=5000, debug=True)
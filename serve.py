"""生产模式启动入口（waitress WSGI 服务器）。

和 app.py 的区别：
- app.py 直接跑 Flask 自带的开发服务器，带 debug 与自动重载，只适合本机开发；
- 本文件用 waitress（纯 Python、跨平台、Windows 上可用），关掉 debug，
  可以让局域网里的其他人访问。

用法：

    python serve.py                       # 只有本机能访问
    python serve.py --host 0.0.0.0        # 局域网内其他设备也能访问
    python serve.py --port 8080 --threads 8

也可以用环境变量（命令行参数优先）：

    CASINO_HOST / CASINO_PORT / CASINO_THREADS / CASINO_SECRET_KEY

⚠️ 重要：本项目是**单人**模拟器——积分、统计、借贷、二十一点牌局
全都是进程内的一份全局状态。把它开放到局域网时，所有访问者共用同一个
钱包和同一副牌局，不是各玩各的。当联机演示看没问题，别当多人游戏用。
"""
import argparse
import os
import socket
import sys


def _env(name, default):
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def configure_stdout():
    """把标准输出切成 UTF-8，且遇到编不出的字符用替代符而不是抛异常。

    中文 Windows 控制台默认用 GBK，打印横幅里的 🎰 会直接抛
    UnicodeEncodeError —— 服务器还没起来就退出了。
    errors="replace" 是关键：宁可显示成 '?' 也不能让一行日志搞垮服务。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):        # 输出被重定向到不支持的对象时忽略
            pass


def _lan_ip():
    """尽力猜一个本机在局域网里的 IP，仅用于把可访问地址打印出来。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))       # 不会真的发包，只为让系统选路由
            return s.getsockname()[0]
    except OSError:
        return None


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="以生产模式（waitress）启动赌场游戏模拟器")
    parser.add_argument("--host", default=_env("CASINO_HOST", "127.0.0.1"),
                        help="监听地址。127.0.0.1=仅本机；0.0.0.0=局域网可访问")
    parser.add_argument("--port", type=int, default=int(_env("CASINO_PORT", "5000")),
                        help="监听端口（默认 5000）")
    parser.add_argument("--threads", type=int, default=int(_env("CASINO_THREADS", "4")),
                        help="工作线程数（默认 4）")
    return parser.parse_args(argv)


def build_banner(host, port, threads):
    """生成启动横幅文本（抽成函数是为了能被测试直接检查）。"""
    lines = [
        "=" * 58,
        "  🎰 赌场游戏模拟器 —— 生产模式 (waitress)",
        "=" * 58,
        f"  监听      : {host}:{port}",
        f"  工作线程  : {threads}",
        f"  本机访问  : http://127.0.0.1:{port}",
    ]
    if host not in ("127.0.0.1", "localhost"):
        ip = _lan_ip()
        if ip:
            lines.append(f"  局域网访问: http://{ip}:{port}")
        lines += [
            "-" * 58,
            "  ⚠️  这是单人模拟器：所有访问者共用同一份积分/借贷/牌局，",
            "      不是各玩各的。仅建议在可信的局域网内演示使用。",
        ]
    lines += ["=" * 58, "  按 Ctrl+C 停止", ""]
    return "\n".join(lines)


def main(argv=None):
    configure_stdout()                        # 必须在打印任何中文/emoji 之前
    args = parse_args(argv)

    try:
        from waitress import serve as waitress_serve
    except ImportError:
        print("缺少 waitress，请先安装：\n    python -m pip install -r requirements.txt",
              file=sys.stderr)
        return 1

    from app import create_app

    app = create_app()
    # 生产模式绝不能开 debug：Werkzeug 的调试器允许在页面上执行任意代码，
    # 一旦监听在 0.0.0.0 上就等于把整台机器交出去了。
    app.debug = False

    print(build_banner(args.host, args.port, args.threads), flush=True)
    waitress_serve(app, host=args.host, port=args.port, threads=args.threads,
                   ident="Casino Simulator")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

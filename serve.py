"""Production entry point for the Flask application, using waitress."""
import argparse
from ipaddress import ip_address
import os
import socket
import sys


def _env(name, default):
    value = os.environ.get(name)
    return value if value not in (None, "") else default


def configure_stdout():
    """Avoid startup failures when a Windows console cannot encode Unicode."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def _lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return None


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="以 waitress 启动赌场游戏模拟器")
    parser.add_argument("--host", default=_env("CASINO_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(_env("CASINO_PORT", "5000")))
    parser.add_argument("--threads", type=int, default=int(_env("CASINO_THREADS", "4")))
    return parser.parse_args(argv)


def build_banner(host, port, threads):
    lines = ["=" * 58, "  🎰 赌场游戏模拟器 —— 生产模式 (waitress · 多用户)", "=" * 58,
             f"  监听      : {host}:{port}", f"  工作线程  : {threads}",
             f"  本机访问  : http://127.0.0.1:{port}"]
    if host not in ("127.0.0.1", "localhost"):
        if ip := _lan_ip():
            lines.append(f"  局域网访问: http://{ip}:{port}")
        lines += ["-" * 58, "  多用户模式：每位玩家需注册/登录，独立积分、借贷与牌局。"]
    return "\n".join(lines + ["=" * 58, "  按 Ctrl+C 停止", ""])


def main(argv=None):
    configure_stdout()
    args = parse_args(argv)
    try:
        from waitress import serve as waitress_serve
    except ImportError:
        print("缺少 waitress，请先运行：python -m pip install -r requirements-prod.txt", file=sys.stderr)
        return 1
    from app import create_production_app
    from casino.config import MAX_REQUEST_BODY

    proxy = _env("CASINO_TRUSTED_PROXY", None)
    if proxy is not None:
        try:
            ip_address(proxy)
        except ValueError:
            print("CASINO_TRUSTED_PROXY 必须为单个反向代理 IP 地址", file=sys.stderr)
            return 1
    try:
        app = create_production_app()
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(build_banner(args.host, args.port, args.threads), flush=True)
    proxy_options = {}
    if proxy is not None:
        proxy_options = {
            "trusted_proxy": proxy,
            "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-host", "x-forwarded-proto"},
        }
    waitress_serve(
        app, host=args.host, port=args.port, threads=args.threads, ident="Casino Simulator",
        max_request_body_size=MAX_REQUEST_BODY, max_request_header_size=16 * 1024,
        connection_limit=32, backlog=32, channel_timeout=30, cleanup_interval=10,
        outbuf_overflow=128 * 1024, **proxy_options,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

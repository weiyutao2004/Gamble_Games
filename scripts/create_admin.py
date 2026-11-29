"""（可选）手动引导/校正管理员账号（支持普通管理员与超级管理员）。

应用启动时（app.create_app）已自动调用 users.ensure_admin_user / ensure_super_admin，
因此**正常情况下不需要再跑这个脚本**；保留它只为以下场景：
- 想在启动应用之外单独创建/校正账号（例如 CI、容器初始化脚本）；
- 想在停服后把已存在的账号密码重置为配置值（--reset-password）。

开发配置来自 casino/config.py。设置生产环境变量时使用与 serve.py 相同的密码来源。

用法：
    python scripts/create_admin.py                    # 不存在则创建；被"抢注"则提权并换回配置密码
    python scripts/create_admin.py --reset-password   # 已存在的账号也强制重置密码
    python scripts/create_admin.py --super            # 引导超级管理员（赌场账户）而非普通管理员

"""
import argparse
import os
import sys

# 确保能导入 casino 包
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import admin_credentials, production_passwords, super_admin_credentials  # noqa: E402
from casino import users                                    # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="创建/校正模拟器管理员账号")
    parser.add_argument("--reset-password", action="store_true",
                        help="已存在的账号也把密码重置为配置值")
    parser.add_argument("--super", action="store_true",
                        help="引导超级管理员（赌场开设者/庄家账号）而非普通管理员")
    args = parser.parse_args(argv)

    from casino import config

    if any(name in os.environ for name in ("CASINO_SECRET_KEY", "CASINO_ADMIN_PASSWORD", "CASINO_SUPER_ADMIN_PASSWORD")):
        try:
            admin_password, super_password = production_passwords()
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
    else:
        _, admin_password = admin_credentials()
        _, super_password = super_admin_credentials()

    if args.super:
        username, password = config.SUPER_ADMIN_USERNAME, super_password
        info = users.ensure_super_admin(username, password, reset_password=args.reset_password)
        label = "超级管理员账号"
    else:
        username, password = config.ADMIN_USERNAME, admin_password
        info = users.ensure_admin_user(username, password, reset_password=args.reset_password)
        label = "管理员账号"

    action = ("已创建" if info["created"]
              else "已提权（原有同名账号不是管理员）" if info["promoted"]
              else "已存在，未改动密码")
    if info["password_reset"] and not info["created"]:
        action = "已重置密码"
    print(f"{label} {info['username']} 已就绪：{action}")

    if password in (config.ADMIN_PASSWORD, config.SUPER_ADMIN_PASSWORD):
        print("警告：当前使用本地开发密码。生产部署请通过环境变量配置密码并重启 serve.py。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

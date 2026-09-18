"""（可选）手动引导/校正管理员账号。

应用启动时（app.create_app）已自动调用 casino.users.ensure_admin_user，
因此**正常情况下不需要再跑这个脚本**；保留它只为以下场景：
- 想在启动应用之外单独创建/校正管理员（例如 CI、容器初始化脚本）；
- 想在不重启服务的情况下把已存在的管理员密码强制重置为配置值（--reset-password）。

账号与密码来源（与启动引导完全一致）：
    环境变量 CASINO_ADMIN_USER（默认 casino.config.DEFAULT_ADMIN_USERNAME）
    环境变量 CASINO_ADMIN_PASS（默认 casino.config.DEFAULT_ADMIN_PASSWORD）

用法：
    python scripts/create_admin.py                    # 不存在则创建；被"抢注"则提权并换回配置密码
    python scripts/create_admin.py --reset-password   # 已存在的管理员也强制重置密码

仅供本地学习用途；生产环境请通过环境变量设置强密码。
"""
import argparse
import os
import sys

# 确保能导入 casino 包
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import admin_credentials          # noqa: E402  （环境变量优先，其次 config 默认值）
from casino import users                   # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="创建/校正模拟器管理员账号")
    parser.add_argument("--reset-password", action="store_true",
                        help="已存在的管理员也把密码重置为配置值")
    args = parser.parse_args(argv)

    username, password = admin_credentials()
    info = users.ensure_admin_user(username, password, reset_password=args.reset_password)

    action = ("已创建" if info["created"]
              else "已提权（原有同名账号不是管理员）" if info["promoted"]
              else "已存在，未改动密码")
    if info["password_reset"] and not info["created"]:
        action = "已重置密码"
    print(f"管理员账号 {info['username']} 已就绪：{action}")

    if password == "Admin@2024" and not os.environ.get("CASINO_ADMIN_PASS"):
        print("警告：当前使用默认管理员密码，请在首次登录后尽快修改"
              "（或设置环境变量 CASINO_ADMIN_PASS）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from controller_auth import controller_key, issue_device_token

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="为灵巧手猜拳和动作跟随配置隧道直连")
    parser.add_argument("url", help="控制端可达的 HTTPS 根地址")
    args = parser.parse_args()
    url = urlsplit(args.url.strip())
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error("请使用有效的 HTTPS 根地址，如 https://rps.example.com")
    config = ROOT.parent / "镜上动作助手_Agent/lib/connection.js"
    token = issue_device_token(controller_key().encode())
    config.write_text(
        "export const endpoint = " + json.dumps(args.url.strip().rstrip("/")) + ";\n"
        "export const token = " + json.dumps(token) + ";\n",
        encoding="utf8",
    )
    print("已更新", config, "。请重新构建这一份 Agent。")


if __name__ == "__main__":
    main()

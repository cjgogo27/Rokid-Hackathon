import argparse
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="配置猜拳 Agent 的专用控制端")
    parser.add_argument("url", help="控制端可达的 HTTPS 根地址")
    args = parser.parse_args()
    url = urlsplit(args.url.strip())
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error("请使用有效的 HTTPS 根地址，如 https://rps.example.com")
    token_file = ROOT / ".rps-token"
    if not token_file.exists():
        with os.fdopen(os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_urlsafe(32))
    token = token_file.read_text().strip()
    if not token:
        parser.error(".rps-token 为空，请恢复或重新生成")
    config = ROOT.parent / "眼镜猜拳_Agent/lib/connection.js"
    config.write_text("export const endpoint = " + json.dumps(args.url.strip().rstrip("/")) +
                      ";\nexport const token = " + json.dumps(token) + ";\n", encoding="utf8")
    print("已更新", config, "。请重新构建这一份 Agent。")


if __name__ == "__main__":
    main()

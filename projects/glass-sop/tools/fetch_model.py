"""下载 Piper 机器人 MuJoCo 模型（mujoco_menagerie，BSD-3-Clause）。

用法：
    python tools/fetch_model.py
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import config  # noqa: E402

BASE = "https://raw.githubusercontent.com/google-deepmind/mujoco_menagerie/main/agilex_piper"
API = "https://api.github.com/repos/google-deepmind/mujoco_menagerie/contents/agilex_piper/assets"


def fetch(url: str, dest: Path, retries: int = 3) -> bool:
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read()
            dest.write_bytes(data)
            return True
        except Exception as exc:
            if attempt == retries - 1:
                print(f"  失败 {dest.name}: {exc}")
                return False
            time.sleep(1.5 * (attempt + 1))
    return False


def list_assets() -> list[dict]:
    """列出资产清单。GitHub API 容易限流/502，失败时回退到从 XML 里解析。"""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(API, timeout=60) as r:
                return json.load(r)
        except Exception as exc:
            print(f"  API 第 {attempt + 1} 次失败: {exc}")
            time.sleep(2 * (attempt + 1))

    # 回退：从 piper.xml 里把 file="..." 都抠出来
    print("  改用 XML 解析资产清单")
    xml = (config.MODELS / "piper" / "piper.xml").read_text(encoding="utf-8")
    names = sorted(set(re.findall(r'file="([^"]+)"', xml)))
    return [
        {"name": n, "size": -1, "download_url": f"{BASE}/assets/{n}"}
        for n in names
    ]


def main() -> None:
    root = config.MODELS / "piper"
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    print("[model] 下载 piper.xml / scene.xml / LICENSE")
    for name in ("piper.xml", "scene.xml", "LICENSE"):
        ok = fetch(f"{BASE}/{name}", root / name)
        print(f"  {name}: {'ok' if ok else 'FAILED'}")

    print("[model] 列出资产清单…")
    listing = list_assets()
    print(f"[model] {len(listing)} 个网格文件")

    # 给模型加末端 TCP site（原模型没有 site，IK 无从下手）
    xml_path = root / "piper.xml"
    xml = xml_path.read_text(encoding="utf-8")
    if 'name="tcp"' not in xml:
        anchor = '<body name="link7" pos="0 0 0.13503"'
        site = ('<site name="tcp" pos="0 0 0.13503" quat="1 0 0 0" '
                'size="0.006" rgba="1 0.5 0 0.8"/>\n                  ')
        xml = xml.replace(anchor, site + anchor, 1)
        xml_path.write_text(xml, encoding="utf-8")
        print("[model] 已添加末端 TCP site")

    missing = []
    for i, item in enumerate(listing, 1):
        dest = assets / item["name"]
        # size 为 -1 表示清单来自 XML 回退，无法校验大小
        if dest.exists() and (item["size"] < 0 or dest.stat().st_size == item["size"]):
            continue
        if not fetch(item["download_url"], dest):
            missing.append(item["name"])
        if i % 20 == 0:
            print(f"  {i}/{len(listing)}")

    # 校验（size 为 -1 时只查存在性）
    bad = [x["name"] for x in listing
           if not (assets / x["name"]).exists()
           or (x["size"] >= 0 and (assets / x["name"]).stat().st_size != x["size"])]
    if bad:
        print(f"[model] 缺失/损坏 {len(bad)} 个：{bad[:8]}")
        print("[model] 重新运行本脚本会只补缺失的文件")
        sys.exit(1)

    print(f"[model] 完成：{len(listing)} 个资产，{root}")
    print("[model] 验证：python -c \"from server.retarget import Retargeter; Retargeter()\"")


if __name__ == "__main__":
    main()

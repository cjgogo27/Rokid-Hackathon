"""生成要打印的 ArUco tag。

用法：
    python tools/make_tags.py                # 生成全套（6/10/16cm + 棋盘格）
    python tools/make_tags.py --only 0 1 2   # 只生成指定 id

输出 data/tags/print_sheet_*.png，直接 A4 打印。
打印后务必用尺子量实际边长，填进 server/config.py 的 TAG_SIZE_M。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import config  # noqa: E402

# 打印 DPI。A4 @ 300dpi = 2480 x 3508
DPI = 300
MM_PER_INCH = 25.4


def mm_to_px(mm: float) -> int:
    return int(round(mm / MM_PER_INCH * DPI))


def make_tag(tag_id: int, size_mm: float, margin_mm: float = 12.0) -> np.ndarray:
    """生成单个 tag 图（白底 + 黑边距），返回灰度图。"""
    d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, config.ARUCO_DICT))
    px = mm_to_px(size_mm)
    marker = cv2.aruco.generateImageMarker(d, tag_id, px)
    pad = mm_to_px(margin_mm)
    canvas = np.full((px + 2 * pad, px + 2 * pad), 255, dtype=np.uint8)
    canvas[pad:pad + px, pad:pad + px] = marker
    return canvas


def make_board(cols: int = 9, rows: int = 6, square_mm: float = 18.0) -> np.ndarray:
    """生成相机标定用的棋盘格。

    默认 9x6 方格、18mm 方格：总宽 162mm，A4 横向 210mm 放得下。
    """
    sq = mm_to_px(square_mm)
    w, h = cols * sq, rows * sq
    board = np.zeros((h, w), dtype=np.uint8)
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                board[r * sq:(r + 1) * sq, c * sq:(c + 1) * sq] = 255
    pad = mm_to_px(15)
    canvas = np.full((h + 2 * pad, w + 2 * pad), 255, dtype=np.uint8)
    canvas[pad:pad + h, pad:pad + w] = board
    return canvas


def a4_canvas() -> np.ndarray:
    return np.full((mm_to_px(297), mm_to_px(210)), 255, dtype=np.uint8)


def place(canvas: np.ndarray, img: np.ndarray, x_mm: float, y_mm: float, label: str) -> None:
    x, y = mm_to_px(x_mm), mm_to_px(y_mm)
    h, w = img.shape[:2]
    canvas[y:y + h, x:x + w] = img
    cv2.putText(canvas, label, (x, y + h + mm_to_px(5)),
                cv2.FONT_HERSHEY_SIMPLEX, 1.4, 0, 3, cv2.LINE_AA)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", type=int, help="只生成这些 tag id")
    ap.add_argument("--out", default=str(config.DATA / "tags"))
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    specs = [
        (config.TAG_ID_ORIGIN, 160, "id0 ORIGIN 160mm  贴在桌面/工位上（世界原点）"),
        (config.TAG_ID_TOOL, 60, "id1 TOOL 60mm  贴在手持工具上"),
        (config.TAG_ID_OBJECT, 60, "id2 OBJECT 60mm  贴在目标物体上"),
    ]
    if args.only:
        specs = [s for s in specs if s[0] in args.only]

    # 每张 A4 放一个 tag，留足边距
    for tid, size_mm, label in specs:
        sheet = a4_canvas()
        tag = make_tag(tid, size_mm)
        # 居中偏上
        th, tw = tag.shape[:2]
        place(sheet, tag, (210 - (tw / DPI * MM_PER_INCH)) / 2, 30, label)
        p = out / f"tag_id{tid}_{size_mm}mm.png"
        cv2.imwrite(str(p), sheet)
        print(f"[tag] {p}")

    # 棋盘格单独一张
    board = make_board()
    sheet = a4_canvas()
    bh, bw = board.shape[:2]
    place(sheet, board, (210 - (bw / DPI * MM_PER_INCH)) / 2, 25,
          "CALIBRATION BOARD 9x6  inner corners=8x5  square=18mm")
    p = out / "calib_board_9x6.png"
    cv2.imwrite(str(p), sheet)
    print(f"[board] {p}")

    print("\n打印后务必实测 tag 边长，更新 server/config.py 的 TAG_SIZE_M：")
    for tid, size_mm, _ in specs:
        print(f"  TAG_ID {tid}: 标称 {size_mm}mm → 实测填入 config.TAG_SIZE_M[{tid}]")


if __name__ == "__main__":
    main()

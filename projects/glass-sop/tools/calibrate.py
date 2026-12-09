"""相机标定。

关键提醒：takePhoto 的各模式（default 3024x4032 / telephoto 2016x1512 /
wide 2016x2688）和 grabFrame 的视频流**可能不是同一光学路径**。
本项目用 grabFrame 抓帧，所以**必须用 grabFrame 的画面来标定**。

用法：
    # 1. 眼镜端/模拟器把 grabFrame 原图存到 data/calib/raw/
    python tools/calibrate.py --images data/calib/raw

    # 2. 或者从视频标定
    python tools/calibrate.py --video data/calib/calib.mp4 --every 15
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server import config  # noqa: E402

BOARD_COLS = 8   # 内角点数（9x6 方格 → 8x5 内角点）
BOARD_ROWS = 5
SQUARE_M = 0.018


def collect_images(args) -> list[np.ndarray]:
    images: list[np.ndarray] = []
    if args.video:
        cap = cv2.VideoCapture(args.video)
        i = 0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if i % args.every == 0:
                images.append(frame)
            i += 1
        cap.release()
    else:
        d = Path(args.images)
        for p in sorted(d.glob("*")):
            if p.suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp"}:
                continue
            img = cv2.imread(str(p))
            if img is not None:
                images.append(img)
    return images


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", default=str(config.CALIB / "raw"))
    ap.add_argument("--video", default="")
    ap.add_argument("--every", type=int, default=15)
    ap.add_argument("--show", action="store_true")
    args = ap.parse_args()

    images = collect_images(args)
    if not images:
        print("没有找到标定图像。先采集 15-20 张不同角度的棋盘格照片。")
        return
    print(f"[calib] 读入 {len(images)} 张")

    objp = np.zeros((BOARD_ROWS * BOARD_COLS, 3), np.float32)
    objp[:, :2] = np.mgrid[0:BOARD_COLS, 0:BOARD_ROWS].T.reshape(-1, 2)
    objp *= SQUARE_M

    objpoints, imgpoints = [], []
    size = None
    for idx, img in enumerate(images):
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if size is None:
            size = (gray.shape[1], gray.shape[0])
        elif (gray.shape[1], gray.shape[0]) != size:
            print(f"[calib] 跳过 #{idx}：尺寸不一致")
            continue
        found, corners = cv2.findChessboardCorners(gray, (BOARD_COLS, BOARD_ROWS), None)
        if not found:
            print(f"[calib] #{idx} 未检出棋盘格")
            continue
        corners = cv2.cornerSubPix(
            gray, corners, (11, 11), (-1, -1),
            (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.001),
        )
        objpoints.append(objp)
        imgpoints.append(corners)
        if args.show:
            vis = img.copy()
            cv2.drawChessboardCorners(vis, (BOARD_COLS, BOARD_ROWS), corners, found)
            cv2.imshow("calib", vis)
            cv2.waitKey(120)

    if args.show:
        cv2.destroyAllWindows()

    if len(objpoints) < 8:
        print(f"[calib] 有效图像只有 {len(objpoints)} 张，至少需要 8 张。"
              f"多换角度：俯视、侧视、远、近、倾斜。")
        return

    rms, K, dist, rvecs, tvecs = cv2.calibrateCamera(
        objpoints, imgpoints, size, None, None
    )
    print(f"[calib] RMS 重投影误差 {rms:.4f} px  （<0.5 算好，>1.0 建议重拍）")
    print(f"[calib] fx={K[0,0]:.1f} fy={K[1,1]:.1f} cx={K[0,2]:.1f} cy={K[1,2]:.1f}")
    print(f"[calib] 图像尺寸 {size[0]}x{size[1]}")

    config.CALIB_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.CALIB_FILE.write_text(json.dumps({
        "camera_matrix": K.tolist(),
        "dist_coeffs": dist.flatten().tolist(),
        "image_size": list(size),
        "rms": float(rms),
        "n_images": len(objpoints),
        "note": "标定来源必须是 grabFrame 视频流，不是 takePhoto",
    }, indent=2), encoding="utf-8")
    print(f"[calib] 已写入 {config.CALIB_FILE}")
    print("[calib] 重启服务端后自动生效（Tracker 会读这个文件）")


if __name__ == "__main__":
    main()

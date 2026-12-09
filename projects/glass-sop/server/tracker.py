"""ArUco/AprilTag 检测 + PnP 位姿恢复。

设计要点（对应"无 SLAM 只有 3DoF"的硬约束）：
  - TAG_ID_ORIGIN 贴在桌面/工位上，定义世界坐标系原点与桌面平面
  - TAG_ID_TOOL   贴在手持工具上，PnP 得 6DoF
  - TAG_ID_OBJECT 贴在目标物体上，用于"物体闭环"

相机内参：优先读 data/calib/camera.json，否则用假设内参（fx≈0.9*W）。
假设内参足以打通链路，但精度不足以做精密插装——现场务必标定。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import cv2
import numpy as np

from . import config


@dataclass
class TagPose:
    tag_id: int
    pos: np.ndarray          # (3,) 世界系（或相机系，见 frame）
    rot: np.ndarray          # (3,3)
    reproj_err: float
    frame: str               # "world" | "camera"
    corners: list[list[float]]

    def to_dict(self) -> dict:
        return {
            "tag_id": self.tag_id,
            "pos": [round(float(v), 5) for v in self.pos],
            "rot": [[round(float(v), 5) for v in row] for row in self.rot],
            "reproj_err": round(self.reproj_err, 3),
            "frame": self.frame,
            "corners": [[round(float(c), 1) for c in pt] for pt in self.corners],
        }


class Tracker:
    def __init__(self) -> None:
        self.dictionary = cv2.aruco.getPredefinedDictionary(
            getattr(cv2.aruco, config.ARUCO_DICT)
        )
        params = cv2.aruco.DetectorParameters()
        # POV 近距、可能轻微运动模糊：放宽参数提高检出率
        params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        params.adaptiveThreshWinSizeMin = 3
        params.adaptiveThreshWinSizeMax = 43
        params.adaptiveThreshWinSizeStep = 8
        params.minMarkerPerimeterRate = 0.015
        params.polygonalApproxAccuracyRate = 0.05
        self.detector = cv2.aruco.ArucoDetector(self.dictionary, params)

        self.camera_matrix: np.ndarray | None = None
        self.dist_coeffs: np.ndarray = np.zeros((5, 1))
        self.calibrated = False
        self._load_calib()

    # ------------------------------------------------------------------
    def _load_calib(self) -> None:
        if not config.CALIB_FILE.exists():
            return
        try:
            d = json.loads(config.CALIB_FILE.read_text(encoding="utf-8"))
            self.camera_matrix = np.array(d["camera_matrix"], dtype=np.float64)
            self.dist_coeffs = np.array(d["dist_coeffs"], dtype=np.float64).reshape(-1, 1)
            self.calibrated = True
        except Exception as exc:  # 标定文件坏了不该拖垮整条链路
            print(f"[tracker] 标定文件读取失败，改用假设内参: {exc}")
            self.camera_matrix = None

    def ensure_intrinsics(self, width: int, height: int) -> np.ndarray:
        """没有标定时按经验假设内参：fx≈0.9*W，主点居中。"""
        if self.camera_matrix is not None and self._size_matches(width, height):
            return self.camera_matrix
        if self.camera_matrix is not None:
            # 标定分辨率与当前流不一致：按比例缩放
            cw, ch = self._calib_size
            sx, sy = width / cw, height / ch
            m = self.camera_matrix.copy()
            m[0, 0] *= sx
            m[0, 2] *= sx
            m[1, 1] *= sy
            m[1, 2] *= sy
            return m
        fx = 0.9 * max(width, height)
        return np.array(
            [[fx, 0, width / 2.0], [0, fx, height / 2.0], [0, 0, 1.0]], dtype=np.float64
        )

    @property
    def _calib_size(self) -> tuple[int, int]:
        if not self.calibrated:
            return (0, 0)
        cx = float(self.camera_matrix[0, 2]) * 2
        cy = float(self.camera_matrix[1, 2]) * 2
        return (int(round(cx)), int(round(cy)))

    def _size_matches(self, w: int, h: int, tol: float = 0.25) -> bool:
        cw, ch = self._calib_size
        if cw == 0:
            return False
        return abs(cw - w) / max(cw, 1) < tol and abs(ch - h) / max(ch, 1) < tol

    # ------------------------------------------------------------------
    def detect(self, bgr: np.ndarray) -> tuple[list[TagPose], np.ndarray]:
        """返回 (tag 位姿列表, 画好标注的图)。"""
        h, w = bgr.shape[:2]
        K = self.ensure_intrinsics(w, h)
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        corners, ids, _ = self.detector.detectMarkers(gray)

        vis = bgr.copy()
        poses: list[TagPose] = []
        if ids is None or len(ids) == 0:
            cv2.putText(vis, "no tag", (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            return poses, vis

        cv2.aruco.drawDetectedMarkers(vis, corners, ids)

        for corner, tid in zip(corners, ids.flatten()):
            tid = int(tid)
            size = config.TAG_SIZE_M.get(tid)
            if size is None:
                # 未知 id：按 6cm 猜，仍然报告出来方便现场排查
                size = 0.06
            half = size / 2.0
            obj = np.array(
                [[-half, half, 0], [half, half, 0], [half, -half, 0], [-half, -half, 0]],
                dtype=np.float64,
            )
            img = corner.reshape(4, 2).astype(np.float64)
            ok, rvec, tvec = cv2.solvePnP(
                obj, img, K, self.dist_coeffs, flags=cv2.SOLVEPNP_IPPE_SQUARE
            )
            if not ok:
                continue
            proj, _ = cv2.projectPoints(obj, rvec, tvec, K, self.dist_coeffs)
            err = float(np.linalg.norm(proj.reshape(4, 2) - img, axis=1).mean())
            rot, _ = cv2.Rodrigues(rvec)

            poses.append(
                TagPose(
                    tag_id=tid,
                    pos=tvec.flatten(),
                    rot=rot,
                    reproj_err=err,
                    frame="camera",
                    corners=img.tolist(),
                )
            )
            cv2.drawFrameAxes(vis, K, self.dist_coeffs, rvec, tvec, size * 0.5)
            label = f"id{tid} {np.linalg.norm(tvec):.2f}m e{err:.1f}"
            cv2.putText(
                vis,
                label,
                (int(img[0][0]), max(14, int(img[0][1]) - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.45,
                (0, 255, 0),
                1,
                cv2.LINE_AA,
            )
        return poses, vis

    # ------------------------------------------------------------------
    def to_world(self, poses: list[TagPose]) -> list[TagPose]:
        """以 origin tag 为世界原点，把其余 tag 变到世界系。

        origin tag 的坐标轴定义：tag 平面为世界 XY 平面，Z 轴垂直桌面向外。
        这就是"桌面参考 tag 替代 SLAM"的核心。
        """
        origin = next((p for p in poses if p.tag_id == config.TAG_ID_ORIGIN), None)
        if origin is None:
            return poses  # 没有原点，保持相机系

        T_c_o = np.eye(4)      # origin tag 在相机系
        T_c_o[:3, :3] = origin.rot
        T_c_o[:3, 3] = origin.pos
        T_o_c = np.linalg.inv(T_c_o)

        out: list[TagPose] = []
        for p in poses:
            T_c_t = np.eye(4)
            T_c_t[:3, :3] = p.rot
            T_c_t[:3, 3] = p.pos
            T_o_t = T_o_c @ T_c_t
            out.append(
                TagPose(
                    tag_id=p.tag_id,
                    pos=T_o_t[:3, 3],
                    rot=T_o_t[:3, :3],
                    reproj_err=p.reproj_err,
                    frame="world",
                    corners=p.corners,
                )
            )
        return out

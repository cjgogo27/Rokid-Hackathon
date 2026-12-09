"""Metric cube tracking in the coordinate system of the printed ChArUco board."""
import json
from pathlib import Path

import cv2
import numpy as np

DICTIONARY = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
BOARD = cv2.aruco.CharucoBoard((5, 7), .030, .022, DICTIONARY)
TO_DESK = np.diag([1., -1., -1.])  # x right, y towards far edge, z above paper
IDS = (40, 41)


def detector():
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    return cv2.aruco.ArucoDetector(DICTIONARY, params)


def find(image, reader):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = reader.detectMarkers(gray)
    tags = {}
    if ids is None or len(set(ids.ravel())) != len(ids):
        return None, tags
    for box, tag in zip(corners, ids.ravel()):
        if int(tag) in IDS:
            tags[int(tag)] = box.reshape(4, 2)
    board_only = [(c, i) for c, i in zip(corners, ids.ravel()) if 0 <= i < 17]
    if len(board_only) < 3:
        return None, tags
    boxes, numbers = zip(*board_only)
    pixels, indices, _, _ = cv2.aruco.CharucoDetector(BOARD).detectBoard(gray,
        markerCorners=boxes, markerIds=np.asarray(numbers, np.int32)[:, None])
    if indices is None or len(indices)<6 or BOARD.checkCharucoCornersCollinear(indices):
        return None, tags
    return (BOARD.getChessboardCorners()[indices.ravel()], pixels.reshape(-1, 2)), tags


class Calibration:
    def __init__(self):
        self.views = []
        self.features = []
        self.size = None
        self.reader = detector()

    def observe(self, image):
        size = image.shape[1::-1]
        if size != self.size:
            self.views.clear()
            self.features.clear()
            self.size = size
        board, _ = find(image, self.reader)
        if board is None or len(board[0]) < 12:
            return None
        obj, pts = board
        # Evaluate the same four board corners in every view, even if partially visible.
        H, _ = cv2.findHomography(obj[:, :2], pts)
        if H is None:
            return None
        quad = cv2.perspectiveTransform(np.float32([[[0,0],[.15,0],[.15,.21],[0,.21]]]), H)[0]
        feature = quad / np.array(size)
        if any(np.sqrt(np.mean((feature - old)**2)) < .037 for old in self.features):
            return None
        self.features.append(feature)
        self.views.append((obj, pts))
        if len(self.views) < 12:
            return None
        objects, pixels = zip(*self.views)
        try:
            rms, K, D, rotations, _ = cv2.calibrateCamera(objects, pixels, size, None, None,
                flags=cv2.CALIB_FIX_K3 | cv2.CALIB_ZERO_TANGENT_DIST)
        except cv2.error:
            rms = float('inf')
        if np.isfinite(rms) and rms <= 1.3:
            normals = np.array([cv2.Rodrigues(r)[0][:, 2] for r in rotations])
            w,h = size
            if (np.linalg.norm(np.ptp(normals[:,:2], axis=0)) > .38
                    and .35*w < K[0,0] < 3*w and .35*w < K[1,1] < 3*w
                    and .18*w < K[0,2] < .82*w and .18*h < K[1,2] < .82*h
                    and np.max(np.abs(D)) < 2):
                return dict(size=size, K=K.tolist(), D=D.tolist(), rms_px=float(rms), views=len(self.views))
        if len(self.views) >= 20:
            self.views.pop(0)
            self.features.pop(0)
        return None


def pose(object_points, pixels, K, D, square=False):
    method = cv2.SOLVEPNP_IPPE_SQUARE if square else cv2.SOLVEPNP_ITERATIVE
    ok, r, t = cv2.solvePnP(object_points, pixels, K, D, flags=method)
    if not ok or t[2,0] <= 0:
        return None
    proj = cv2.projectPoints(object_points, r, t, K, D)[0].reshape(-1,2)
    if np.sqrt(np.mean(np.sum((proj-pixels)**2,axis=1))) > 3.0:
        return None
    return cv2.Rodrigues(r)[0], t.ravel()


class Tracker:
    def __init__(self, calibration, settings):
        self.cal = calibration
        self.reader = detector()
        self.sides = {i:float(settings['cube_side_mm'][str(i)])/1000 for i in IDS}
        half = float(settings['tag_black_mm'])/2000
        if not 0 < half < min(self.sides.values())/2 or not all(np.isfinite(list(self.sides.values()))):
            raise ValueError('请检查方块边长和标签黑框尺寸。')
        self.square = np.float32([[-half,half,0],[half,half,0],[half,-half,0],[-half,-half,0]])
        self.initial = None
        self.start_centers = {}
        self.start_samples = {}
        self.frames = []
        self.moving = None
        self.stable = []

    def observe(self, image, t):
        if list(image.shape[1::-1]) != list(self.cal['size']):
            raise ValueError('采集画幅已变化，请重新标定。')
        K,D = np.array(self.cal['K']), np.array(self.cal['D'])
        board,tags = find(image,self.reader)
        ref = pose(*board,K,D) if board is not None else None
        detected = {}
        if ref is not None:
            R0,t0 = ref
            for i, pts in tags.items():
                marker = pose(self.square,pts,K,D,True)
                if marker is None:
                    continue
                R,tvec = marker
                axes = TO_DESK @ R0.T @ R
                # The centre lies half a side behind any centred face marker.
                center = TO_DESK @ R0.T @ (tvec-t0) - axes[:,2]*self.sides[i]/2
                detected[i] = dict(center=center.tolist(), rotation=axes.tolist())
        if self.moving is not None:
            self.frames.append(dict(t=t,poses=detected))
            if t-self.lift_time > 120 or len(self.frames)>1800:
                raise ValueError('本轮录制过长，请重新示范。')
        if self.initial is None:
            for i,item in detected.items():
                if abs(item['center'][2]-self.sides[i]/2) <= .035:
                    self.start_centers[i]=item['center']
                    self.start_samples[i]=(t,item)
            missing=[str(i) for i in IDS if i not in self.start_centers]
            if missing:
                return ('让桌面板和 '+ '、'.join(missing) +' 入镜，各看一眼即可'),None
            starts=np.array([self.start_centers[i] for i in IDS])
            if np.linalg.norm(starts[0,:2]-starts[1,:2]) < .65*min(self.sides.values()):
                return '将两块稍微分开，留出抓取位置',None
            self.initial=starts
            return '开始操作，起点已记录',None
        if not detected:
            return ('正在记录，转回桌面板即可继续' if self.moving else '开始操作，起点已记录'),None
        # Use the measured start for an unseen stationary block; never fabricate a sampled pose.
        positions=np.array([detected[i]['center'] if i in detected else self.initial[n] for n,i in enumerate(IDS)])
        if not self.moving:
            lifted=np.flatnonzero(positions[:,2]-self.initial[:,2]>.018)
            if len(lifted)==2:
                return '起点已记住，放下底块再继续',None
            if not len(lifted):
                self.start_samples.update({i:(t,item) for i,item in detected.items()})
                return '开始操作，起点已记录',None
            self.moving=IDS[lifted[0]]
            self.lift_time=t
            grouped={}
            for i,(stamp,item) in self.start_samples.items():
                grouped.setdefault(stamp,{})[i]=item
            self.frames=[dict(t=stamp,poses=grouped[stamp]) for stamp in sorted(grouped)]
            self.frames.append(dict(t=t,poses=detected))
        a=IDS.index(self.moving)
        b=1-a
        if self.moving not in detected:
            return '搬运进度已记住，转回上方块继续',None
        if IDS[b] in detected and np.linalg.norm(positions[b]-self.initial[b])>.035:
            return '请将底块放回起点，随后可以继续',None
        delta=positions[a]-positions[b]
        if (np.linalg.norm(delta[:2]) < .32*min(self.sides.values())
                and abs(delta[2]-sum(self.sides.values())/2)<.012):
            if self.stable and np.linalg.norm(self.stable[0][1]-positions[a])>.007:
                self.stable.clear()
            self.stable.append((t,positions[a]))
            if len(self.stable)>=3 and t-self.stable[0][0]>=.85:
                return '示范完成', self.record(t)
            return '放稳后收手，稍停片刻',None
        self.stable.clear()
        return '正在记录 ID '+str(self.moving)+' 的搬运轨迹',None

    def record(self,t):
        return dict(version=1,top_id=self.moving,initial=self.initial.tolist(),sides_m=self.sides,
                    frame='board: x right, y toward far edge, z up; metres',
                    calibration=self.cal,frames=self.frames)

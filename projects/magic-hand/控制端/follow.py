"""Adapted from DexFingerGuessing/games/mimic.py (see vendor/LICENSE)."""
import math

from vendor.dexh13.gestures import PRESETS


JOINTS = (
    ((1, 2, 3), (2, 3, 4)),
    ((0, 5, 6), (5, 6, 7), (6, 7, 8)),
    ((0, 9, 10), (9, 10, 11), (10, 11, 12)),
    ((0, 13, 14), (13, 14, 15), (14, 15, 16)),
)
MOTOR_FINGER = (0, 0, 0, 0, 1, 1, 1, 2, 2, 2, 3, 3, 3)


def bend(a, b, c):
    # Deflection of the two successive bones, zero for a straight finger.
    ux, uy = b[0] - a[0], b[1] - a[1]
    vx, vy = c[0] - b[0], c[1] - b[1]
    return math.degrees(math.atan2(abs(ux * vy - uy * vx), ux * vx + uy * vy))


class FingerFollower:
    def __init__(self):
        self.low = [float("inf")] * 4
        self.high = [float("-inf")] * 4
        self.ratios = [0.0] * 4

    def target(self, landmarks, width, height):
        points = [(p.x * width, p.y * height) for p in landmarks]
        for i, joints in enumerate(JOINTS):
            angle = sum(bend(points[a], points[b], points[c]) for a, b, c in joints)
            self.low[i] = min(self.low[i], angle)
            self.high[i] = max(self.high[i], angle)
            span = self.high[i] - self.low[i]
            ratio = (angle - self.low[i]) / span if span >= 60 else (angle - 10) / 250
            self.ratios[i] = 0.7 * self.ratios[i] + 0.3 * max(0, min(1, ratio))
        return [round(self.ratios[finger] * full)
                for finger, full in zip(MOTOR_FINGER, PRESETS["拳头"])]

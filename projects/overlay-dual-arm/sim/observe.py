"""Recognise the order of two coloured cube faces in a near-frontal demonstration."""
from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def center(self):
        return self.x + self.w / 2, self.y + self.h / 2


def cube_boxes(image):
    h, w = image.shape[:2]
    scale = 480 / max(w, h)
    image = cv2.resize(image, (max(1, round(w * scale)), max(1, round(h * scale))))
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    h, w = image.shape[:2]
    boxes = {}
    for color, low, high in [('yellow', (19, 85, 65), (39, 255, 255)),
                             ('blue', (91, 78, 50), (134, 255, 255))]:
        mask = cv2.inRange(hsv, low, high)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            area = cv2.contourArea(contour)
            x, y, bw, bh = cv2.boundingRect(contour)
            if (0.0008*w*h <= area <= 0.22*w*h and min(bw, bh) >= 9
                    and 0.48 <= bw/bh <= 2.0 and area/(bw*bh) >= 0.52
                    and min(x,y) > 1 and x+bw < w-1 and y+bh < h-1):
                candidates.append((area, Box(x,y,bw,bh)))
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        if not candidates or (len(candidates)>1 and candidates[1][0] > 0.45*candidates[0][0]):
            return None
        boxes[color] = candidates[0][1]
    a,b=boxes.values()
    if not 0.45 <= (a.w*a.h)/(b.w*b.h) <= 2.2:
        return None
    return boxes


def relation(boxes):
    if not boxes:
        return 'hidden'
    yellow, blue = boxes['yellow'], boxes['blue']
    overlap = min(yellow.x+yellow.w,blue.x+blue.w)-max(yellow.x,blue.x)
    if overlap < -0.08*min(yellow.w,blue.w):
        return 'apart'
    top,base,color = (yellow,blue,'yellow') if yellow.center[1]<blue.center[1] else (blue,yellow,'blue')
    gap = base.y - (top.y+top.h)
    if (overlap >= 0.69*min(top.w,base.w)
            and abs(top.center[0]-base.center[0]) <= .35*min(top.w,base.w)
            and -.32*min(top.h,base.h)<=gap<=.13*min(top.h,base.h)):
        return color
    return 'moving'


class Demonstration:
    def __init__(self):
        self.apart = 0
        self.armed = False
        self.candidate = None
        self.anchor = None
        self.since = 0.
        self.count = 0
        self.last = None

    def update(self, image, now):
        boxes = cube_boxes(image)
        state = relation(boxes)
        if self.last is not None and now-self.last > 8:
            self.__init__()
        self.last = now
        if not self.armed:
            self.apart = self.apart + 1 if state == 'apart' else 0
            if self.apart >= 2:
                self.armed = True
            return ('observe' if self.armed else 'separate'), None
        if state not in ('yellow','blue'):
            self.candidate = self.anchor = None
            return ('clear' if state=='hidden' else 'observe'), None
        a,b=boxes['yellow'],boxes['blue']
        size=min(a.w,a.h,b.w,b.h)
        centers=(a.center,b.center)
        if (self.candidate!=state or self.anchor is None or
                any(math.dist(c,p)>size*.26 for c,p in zip(centers,self.anchor))):
            self.candidate=state
            self.anchor=centers
            self.since=now
            self.count=0
        self.count+=1
        if self.count>=3 and now-self.since>=.85:
            return 'confirmed', state
        return 'steady', None

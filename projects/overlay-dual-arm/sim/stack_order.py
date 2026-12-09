"""Recognise final stack order in the image, without a table reference or a path."""
import cv2
import numpy as np

from tags import IDS, detector


def top_in_image(boxes, sides, tag_size):
    """Compare centres in units of printed tag width, correcting for head roll."""
    if not all(i in boxes for i in IDS):
        return None
    centres, down_vectors, widths = [], [], []
    for i in IDS:
        quad = boxes[i]
        centres.append(quad.mean(axis=0))
        across = (quad[1] - quad[0] + quad[2] - quad[3]) / 2
        along = (quad[3] - quad[0] + quad[2] - quad[1]) / 2
        lengths = [np.linalg.norm(v) for v in (across, along)]
        if min(lengths) < 3:
            return None
        # Print may be turned on the cube. Choose its most nearly vertical edge.
        units = [across / lengths[0], along / lengths[1]]
        vertical = max(units, key=lambda v: abs(v[1]))
        down_vectors.append(vertical if vertical[1] >= 0 else -vertical)
        widths.append(max(lengths))
    down = np.mean(down_vectors, axis=0)
    down /= np.linalg.norm(down)
    right = np.array([down[1], -down[0]])
    delta = centres[1] - centres[0]
    expected = np.mean(widths) * np.mean(sides) / tag_size
    vertical = delta @ down / expected
    lateral = abs(delta @ right / expected)
    if lateral <= .66 and .42 <= abs(vertical) <= 1.55:
        return IDS[0] if vertical > 0 else IDS[1]
    return None


class StackOrder:
    def __init__(self, settings):
        self.reader = detector()
        self.sides = [float(settings['cube_side_mm'][str(i)]) for i in IDS]
        self.tag_size = float(settings['tag_black_mm'])
        self.candidate = None
        self.seen_at = None

    def observe(self, image, t):
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        corners, numbers, _ = self.reader.detectMarkers(gray)
        boxes = {} if numbers is None else {int(i): c.reshape(4, 2) for i, c in zip(numbers.ravel(), corners) if i in IDS}
        if len(boxes) < 2:
            return '开始操作，完成后看向方块', None
        top = top_in_image(boxes, self.sides, self.tag_size)
        if top is None:
            self.candidate = None
            return '操作完成后，看向方块侧面', None
        if self.candidate == top and t > self.seen_at:
            return f'{top} 在上', top
        self.candidate, self.seen_at = top, t
        return f'看到 ID {top} 在上，正在确认', None

"""Read stack order locally for a glasses session that reserves its camera for AR recording."""
import argparse
import json
import os
import tempfile
import time
from pathlib import Path

import cv2

from stack_order import StackOrder


def publish(path, top, since, stamp):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent, delete=False) as tmp:
        json.dump(dict(top=top, since=since, time=stamp), tmp)
    try:
        os.replace(tmp.name, path)
    except PermissionError:
        pass  # A reader may be finishing this tick on Windows; publish the next frame.
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--camera', type=int, default=0)
    args=parser.parse_args()
    project=Path(__file__).resolve().parent.parent
    path=project/'.runtime'/'desk-order.json'
    path.parent.mkdir(exist_ok=True)
    detector=StackOrder(json.loads((project/'sim'/'marker-settings.json').read_text()))
    device=cv2.VideoCapture(args.camera, cv2.CAP_DSHOW)
    try:
        if not device.isOpened():raise SystemExit('找不到这台摄像头。试试参数 -Camera 1 或 2。')
        device.set(cv2.CAP_PROP_FRAME_WIDTH,1280)
        device.set(cv2.CAP_PROP_FRAME_HEIGHT,720)
        print('电脑端已开启。将两块标签面朝预览窗口。按 Q 或 Esc 关闭。',flush=True)
        while device.isOpened():
            ok,frame=device.read()
            if not ok:raise SystemExit('电脑摄像头未返回图像，请检查选择的设备编号。')
            now=time.time()
            _,top=detector.observe(frame,now)
            if top is None or now-detector.seen_at<.45:top=None
            publish(path,top,detector.seen_at,now)
            caption=f'Top: {top}' if top else 'Show both side tags | Q: close'
            cv2.putText(frame,caption,(10,30),cv2.FONT_HERSHEY_SIMPLEX,.7,(0,255,0),2)
            cv2.imshow('Stack order - computer camera',frame)
            if cv2.waitKey(75)&0xff in (ord('q'),27) or cv2.getWindowProperty('Stack order - computer camera',cv2.WND_PROP_VISIBLE)<1:break
    finally:
        device.release();cv2.destroyAllWindows()


if __name__=='__main__':main()

"""Run one new contact-dynamics simulation for an observed stack order."""
from pathlib import Path
import argparse
import json

import mujoco
from PIL import Image

from station import Station
from skills import Skills
from audit import Audit
from follow import RecordedPath

ROOT = Path(__file__).resolve().parent
COLORS = ('yellow', 'blue')
ACTIONS = ('approach', 'pinch', 'lift', 'carry', 'place', 'withdraw')
TILE = (272, 170)
COLUMNS = 6


def simulate(top, out, on_frame=None, record=None, display_stack=False, on_live_frame=None):
    if top not in COLORS:
        raise ValueError('unknown cube')
    base = next(color for color in COLORS if color != top)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    audit = Audit(out, on_frame, on_live_frame)
    station = None
    try:
        path = RecordedPath(record) if record is not None else None
        station = Station(ROOT / 'robot/urdf/ehr21g_half.xml', top, audit, path.layout if path else None)
        policy = Skills(station)
        tracking = None
        if path:
            for action in ('approach','pinch'):
                policy.invoke(action)
            station.phase = 'carry'
            tracking = path.run(station,out)
            policy.history.append('measured_path')
            station.phase = 'place'
            station.hand(.21)
            policy.history.append('release')
            policy.invoke('withdraw')
        else:
            for action in ACTIONS:
                policy.invoke(action)
        station.phase = 'settle'
        station.step(2.5)
        metrics = audit.result(station,display_stack=display_stack)
        if tracking:
            metrics['tracking'] = tracking
            metrics['contact_success'] = metrics['success']
            metrics['success'] = metrics['success'] and tracking['rms_m']<=.020 and tracking['p95_m']<=.030
        metrics.update(top=top, base=base, mujoco_version=mujoco.__version__,
                       actions=policy.history, frames=len(audit.replay), fps=4)
        (out / 'verification.json').write_text(json.dumps(metrics, indent=2), encoding='utf8')
        rows = (len(audit.replay) + COLUMNS - 1) // COLUMNS
        atlas = Image.new('RGB', (COLUMNS * TILE[0], rows * TILE[1]))
        for i, frame in enumerate(audit.replay):
            atlas.paste(frame, ((i % COLUMNS) * TILE[0], (i // COLUMNS) * TILE[1]))
        atlas.save(out / 'replay.jpg', quality=84)
        return metrics
    finally:
        if station is not None and station.renderer is not None:
            station.renderer.close()
        if audit.video is not None:
            if audit.video.stdin and not audit.video.stdin.closed:
                audit.video.stdin.close()
            audit.video.wait()
        if audit.renderer is not None:
            audit.renderer.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('top', choices=COLORS)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    result = simulate(args.top, args.out)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['success'] else 2)

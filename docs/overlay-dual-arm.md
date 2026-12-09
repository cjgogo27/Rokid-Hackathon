# Overlay Dual-Arm — glasses judge, simulator verifies

A human stacks a yellow cube on a blue cube (or the reverse) in front of the glasses. The lens
decides which colour ended on top, then the PC builds a fresh EHR21G half-body dual-arm MuJoCo
scene, performs the pick-and-place, verifies the resulting stack physically, and streams stage
images plus a replay back to the glasses.

## Pipeline

```
glasses JPEG stream ──► PC service (127.0.0.1:8771)
                          ├─ colour segmentation (yellow / blue)
                          ├─ contour + multi-frame stability → "which is on top"
                          ├─ new MuJoCo scene per demonstration
                          ├─ right arm + gripper: approach → grasp → lift → place
                          ├─ physics acceptance: grip off table, bottom cube on table,
                          │  top cube supported, centre alignment, drift/velocity,
                          │  gripper retreat, robot-table collision
                          └─ stage JPEGs + replay atlas → glasses
```

The simulation is independent of the real table's absolute pose: the robot plans in its own
table frame, and only the up/down relationship is reproduced.

## Acceptance checks

| Check | Threshold |
|---|---|
| Grip lifts both cubes off the table | yes |
| Bottom cube stays in contact with table | yes |
| Top cube supported by bottom cube | continuous |
| Centre offset | measured (10.3 / 9.3 mm in the two runs) |
| Post-release drift / velocity | below limit |
| Robot-table collision | 0 |

Only when all pass does the lens show "physical acceptance passed".

## Run

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\启动仿真.ps1"
python sim/simulate.py yellow runs/yellow-trial
python sim/simulate.py blue runs/blue-trial
```

The launcher reuses the local Python 3.11 + MuJoCo environment and `cloudflared`, starts the
service and opens a tunnel, then writes the new URL into the AIUI agent source.

## Known limits

- Single RGB, colour/contour based: hands covering the cubes, occlusion, gaps, or cubes already
  stacked at start can be misread.
- No serial/ROS/real-robot output in this build.
- Replay transfer can be interrupted; reloading the same run recovers it.

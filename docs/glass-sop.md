# GlassSOP — wearable SOP authoring + robot retargeting

One capture pipeline, two outputs:

```
glasses frames → on-device frame differencing → keyframes
                                                  ├─ multimodal model → step merge → SOP (Markdown/HTML)
                                                  └─ ArUco + PnP → 6-DoF tool pose → IK retarget → PiPER replay
```

## Modules

| Path | Role |
|---|---|
| `glasses/lib/capture.js` | `getUserMedia` → `grabFrame` → scale → JPEG |
| `glasses/lib/keyframe.js` | on-device frame-difference pre-filter; decides what counts as a keyframe |
| `glasses/lib/llm.js` | built-in multimodal model, serial queue |
| `glasses/lib/transport.js` | WSS upload, reconnect, backpressure |
| `glasses/lib/headpose.js` | 3-DoF head orientation |
| `server/tracker.py` | ArUco detection, PnP, world-frame transform |
| `server/retarget.py` | mink IK retargeting, speed limiting, graceful failure |
| `server/sim.py` | MuJoCo offscreen rendering (EGL/OSMesa, CPU works) |
| `server/sop.py` | step merging, Markdown/HTML export |
| `server/app.py` | FastAPI: WSS frames + REST + dashboard |
| `tools/` | tag generation, camera/base calibration, end-to-end simulator |

## Tag setup (critical)

Three tags:

- `id0` — 16 cm, flat on the table, defines the world origin
- `id1` — 6 cm, on the hand-held tool
- `id2` — 6 cm, on the target object

Print with `python tools/make_tags.py`, then **measure the printed edge length** and put it in `TAG_SIZE_M` in `server/config.py`. Moving to another desk only needs `id0` re-placed; no full recalibration.

## Run

```bash
pip install -r requirements.txt
python tools/fetch_model.py
./run.sh --demo          # synthetic frames, no glasses
./run.sh                 # server only
./run.sh --tunnel        # server + Cloudflare tunnel for real glasses
```

Without hardware, `python tools/mock_glasses.py --synthetic --frames 14` feeds frames to the server.

## Constraints learned the hard way

- AIUI only allows HTTPS/WSS; direct LAN is unsupported, so a public tunnel is required.
- Tag visibility is the single point of failure; PnP degrades with reflection/occlusion.
- The SOP model can miss or mislabel steps — every step keeps its source frame for human review.
- On-device inference is limited to tiny WebNN/WASM models; all real perception stays on the PC.

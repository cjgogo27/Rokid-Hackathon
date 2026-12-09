# Rokid Glasses × Embodied AI — Hackathon Builds

Prototypes built solo at the **Rokid Hackathon, Chengdu (Dec 5–6, 2026)**, exploring one question:

> What happens when AI glasses are treated as a **wearable first-person sensor for physical work**, not just a camera that answers questions?

The glasses stream what the wearer sees; a nearby PC does the heavy lifting; robot arms and a dexterous hand close the loop. Eight builds came out of the 48 hours: two full pipelines (wearable SOP authoring, glasses-driven dual-arm imitation) and six AIUI agents that package pieces of them into installable apps.

<p align="center">
  <img src="media/gifs/glass-sop-sim-cup.gif" width="640" alt="GlassSOP: keyframe capture, SOP generation, robot replay">
</p>

## The builds

| # | Build | Folder | What it does | Hardware |
|---|---|---|---|---|
| 1 | **GlassSOP** | `projects/glass-sop` | First-person capture → keyframe selection → VLM step labelling → SOP document, **and** ArUco/PnP 6-DoF tool trajectory → IK retargeting → PiPER replay | Rokid Glasses, PiPER, PC |
| 2 | **Overlay Dual-Arm** | `projects/overlay-dual-arm` | Glasses judge how a human stacked two cubes; PC runs an EHR21G half-body dual-arm MuJoCo scene, verifies the stack physically, streams the replay back to the lens | Glasses, PC (MuJoCo) |
| 3 | **Glass RPS** | `projects/glass-rps` | Friend throws rock/paper/scissors in view; PC runs MediaPipe, PaXini DexH13 answers with the winning gesture | Glasses, DexH13, PC |
| 4 | **Motion Assistant** | `projects/motion-assistant` | Five-entry AIUI agent: auto-SOP, history, RPS, motion following, gesture coach | Glasses, DexH13 (optional) |
| 5 | **Magic Hand** | `projects/magic-hand` | Stage demo mode: PC webcam instead of glasses camera, so the audience sees the hands; bundles SOP/RPS/follow + coach | Glasses, webcam, DexH13 |
| 6 | **All-in-One SOP** | `projects/all-in-one-sop` | Merged four-entry agent: auto-SOP, history, RPS, follow | Glasses, DexH13 (optional) |
| 7 | **MindDial** | `projects/minddial` | Head-movement dialing: 3-DoF head pose picks digits on the lens; an Android companion app places the call | Glasses + Android phone |
| 8 | **Lingxin Hand** | `projects/lingxin-hand` | Final `.aix` package and 2.5-minute pitch used on stage | Glasses, DexH13 |

## Demo media

| Clip | File |
|---|---|
| GlassSOP — capture → SOP → simulated PiPER replay | [`media/videos/glass-sop-sim-cup.mp4`](media/videos/glass-sop-sim-cup.mp4) |
| Overlay — yellow on blue, physics verified | [`media/videos/overlay-yellow-on-blue.mp4`](media/videos/overlay-yellow-on-blue.mp4) |
| Overlay — blue on yellow | [`media/videos/overlay-blue-on-yellow.mp4`](media/videos/overlay-blue-on-yellow.mp4) |
| Overlay — synthetic-camera end-to-end run | [`media/videos/overlay-synthetic-run.mp4`](media/videos/overlay-synthetic-run.mp4) |

## How it fits together

```
Rokid Glasses (AIUI / Ink)
  ├─ getUserMedia continuous stream → grabFrame → JPEG (on-device)
  ├─ frame differencing → keyframes (no round-trip per frame)
  ├─ 3-DoF head pose, mic, BLE
  └─ HTTPS / WSS only  ──►  Cloudflare Tunnel  ──►  PC (127.0.0.1)
                                                        │
                     ┌──────────────────────────────────┼──────────────────────────────────┐
                     ▼                                  ▼                                  ▼
              VLM step labelling                 MuJoCo simulation                 MediaPipe Hands
              SOP document                      EHR21G dual arm                   DexH13 serial
                     │                                  │                                  │
                     └──────────► SOP / replay / robot trajectory / hand pose ◄────────────┘
```

Two design rules drove everything:

1. **The lens is for capture and 2–3 lines of HUD, not compute.** All perception beyond frame differencing runs on the PC.
2. **Every demo must verify something physical.** Overlay checks contact and stability in MuJoCo; GlassSOP re-targets a measured 6-DoF trajectory; RPS reads back motor positions.

## Repository layout

```
projects/
  glass-sop/            GlassSOP server + glasses client + tools + web console
  sop-recorder/         AIUI agent "随手成册" (SOP recorder) + .aix
  overlay-dual-arm/     Glasses agent + MuJoCo EHR21G simulation + verification
  glass-rps/            Glasses agent + PC controller (MediaPipe → DexH13)
  motion-assistant/     Five-entry AIUI agent + controller
  magic-hand/           Stage-demo agent + controller
  all-in-one-sop/       Merged four-entry agent + controller
  minddial/             AIUI Ink app + Android companion (Java/Gradle)
  lingxin-hand/         Final .aix and pitch deck
media/                  Videos, GIF, screenshots
docs/                   Notes on each build
```

Each project folder keeps its original Chinese `使用说明.md`; this README and `docs/` are the English entry points.

## Quick start

### GlassSOP (no glasses needed)

```bash
cd projects/glass-sop
pip install -r requirements.txt
python tools/fetch_model.py        # Piper robot model, ~30 MB
./run.sh --demo                    # server + synthetic frames
# open http://127.0.0.1:8765/
```

With glasses, AIUI forces WSS and does not support direct LAN access, so run `./run.sh --tunnel` and import the `glasses/` folder into AIUI Studio.

### Overlay Dual-Arm

```powershell
cd projects/overlay-dual-arm
powershell -NoProfile -ExecutionPolicy Bypass -File ".\启动仿真.ps1"
```

The script starts the MuJoCo service on `127.0.0.1:8771` and a Cloudflare tunnel, then rewrites the agent's connection URL. Rebuild the AIUI agent after the tunnel URL changes.

### AIUI agents (RPS / motion assistant / magic hand / all-in-one)

1. Import the `*_Agent` folder (the level that contains `app.json`) into AIUI Studio, or upload the `.aix`.
2. On the PC, run `本机启动.ps1` in the project folder — it starts the controller, opens a tunnel and writes the new URL back into the agent source.
3. Rebuild/update the agent on the glasses.

### MindDial

- `projects/minddial/aiui-agent` — import into AIUI Studio.
- `projects/minddial/phone-app` — Android Studio / `./gradlew assembleDebug`; the phone and glasses must share a network for the local control channel.

## Results worth keeping

Overlay Dual-Arm, MuJoCo physics acceptance (both orders):

| Run | Stable after release | Cube centre offset | Finger clearance | Table collisions |
|---|---:|---:|---:|---:|
| Yellow on blue | 4.80 s | 10.3 mm | 95.2 mm | 0 |
| Blue on yellow | 4.81 s | 9.3 mm | 95.0 mm | 0 |

GlassSOP: the simulated PiPER replay follows the captured tool trajectory with the 6-DoF pose recovered from three ArUco tags (`id0` table origin, `id1` tool, `id2` target).

## Hardware used

| Part | Notes |
|---|---|
| Rokid Glasses | AIUI runtime, 480×352 mono display on the units used, camera + 3-DoF IMU |
| Windows PC | CPU-only is enough for RPS/overlay; GlassSOP simulation uses MuJoCo (EGL/OSMesa) |
| AgileX PiPER | 6-DoF arm for GlassSOP retargeting/replay |
| EHR21G | Half-body humanoid model (36 meshes) for the overlay dual-arm scene |
| PaXini DexH13 | 13-DoF hand, RS485 Modbus, COM8 @ 4 Mbaud, right hand `0x79` |
| ArUco tags | 16 cm table tag, 6 cm tool/target tags; print and measure the real edge length |

## Notes and limitations

- **Tunnel URLs in the source are dead placeholders.** Every AIUI agent that talks to a PC has a `trycloudflare.com` URL baked in; it expires. Run the project's `本机启动.ps1` or `configure_agent.py` to point it at your own HTTPS/WSS endpoint and rebuild.
- AIUI requires HTTPS/WSS; direct LAN access is officially unsupported. A tunnel (Cloudflare/ngrok/frp) is mandatory.
- Overlay order detection is monocular and colour/contour based; hands overlapping the cubes in projection can confuse it. Contact-level verification happens inside MuJoCo, not on the lens.
- The overlay build has no serial, ROS or real-robot output — it is a simulation demo.
- GlassSOP's tag tracking assumes the tags stay visible; reflections and occlusion degrade PnP.
- UI copy is Chinese (the event's audience); this README and `docs/` are English.

## Credits

Built by [@cjgogo27](https://github.com/cjgogo27) during the Rokid Hackathon Chengdu, Dec 2026.

Standing on: [Rokid AIUI](https://js.rokid.com), [MuJoCo](https://mujoco.org), [MediaPipe](https://ai.google.dev/edge/mediapipe/solutions/vision/hand_landmarker), [OpenCV](https://opencv.org), [mink](https://github.com/kevinzakka/mink), [FastAPI](https://fastapi.tiangolo.com), [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/).

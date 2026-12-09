# AIUI agents — common structure and setup

Five agents share one architecture: an Ink page on the glasses, a WebSocket/HTTPS link to a
small Python controller on the PC, and a local model (MediaPipe hand landmarks, or the glasses'
built-in vision model) for perception.

| Agent | Entries | PC controller |
|---|---|---|
| `sop-recorder` (随手成册) | start/stop recording, view steps, history | none (uses built-in model) |
| `all-in-one-sop` (随手成册·一体版) | auto SOP, history, RPS, follow | `控制端/` |
| `motion-assistant` (镜上动作助手) | auto SOP, history, RPS, follow, gesture coach | `控制端/` |
| `magic-hand` (神来一手) | demo SOP/RPS/follow + coach, uses PC webcam | `控制端/` |
| `glass-rps` (眼镜猜拳) | start/stop RPS | `控制端/` |

## Import into AIUI Studio

1. Pick the folder that directly contains `app.json` (usually `*_Agent/`), or upload the `.aix`.
2. Confirm `pages/index/index.ink` is found — it is the single entry page.
3. Use "效果预览" with the default page to check the menu.
4. Build / submit through the account's debugging or store flow, then update the agent on the
   paired glasses via the Rokid AI app.

## Point the agent at your PC

Each `lib/connection.js` (and `lib/contest.js` in the magic-hand build) contains a baked-in
`https://*.trycloudflare.com` URL. Those tunnels are long gone. Regenerate the address:

```bash
cd 控制端
python configure_agent.py https://your-domain.example.com
```

or run `本机启动.ps1`, which starts the controller, opens a Cloudflare tunnel and rewrites the
URL. **Rebuild the agent after the URL changes** — the address lives in the packaged source.

## Controllers

| Folder | Port | Notes |
|---|---|---|
| `控制端/` (RPS / follow) | 8765 | MediaPipe Hand Landmarker on CPU, sends serial commands to DexH13 (COM8, 4 Mbaud) |
| `控制端/` (magic-hand stage) | 8783 + 8765 | stage service + real-hand driving |
| `控制端/` (overlay) | 8771 | MuJoCo simulation |

## Gesture→hand mapping

Four fingers only (DexH13 has no pinky): thumb, index, middle, ring flexion percentages are
mapped to 13 motor targets. Wrist position/orientation are not part of the mapping. If more than
one hand is visible the controller pauses; after ~4 s without a valid single hand it releases
the motors.

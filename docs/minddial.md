# MindDial — head-movement dialing

A glasses app plus an Android companion. The wearer tilts their head to move a highlight across
a digit wheel and confirms with a tap on the temple; the phone places the call.

## Pieces

| Path | Role |
|---|---|
| `aiui-agent/` | Ink page, head-pose mapping, digit wheel, BLE/local channel |
| `phone-app/` | Android app (Java), receives the number and places the call |
| `MindDial-RV101.aix` | Packaged glasses app |

## Interaction

- 3-DoF head pose only (no SLAM/depth), so the wheel is relative, not spatially anchored.
- Left/right tilt moves the selection; nod or temple tap confirms; a long press deletes.
- The phone app keeps a short call log and can redial.

## Build

```bash
cd phone-app
./gradlew assembleDebug
```

The glasses and phone must share a network for the local control channel; the app's manifest
allows cleartext traffic only for that local endpoint.

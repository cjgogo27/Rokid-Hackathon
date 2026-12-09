#!/usr/bin/env bash
# GlassSOP 一键启动。
#   ./run.sh            启动服务端（前台）
#   ./run.sh --tunnel   同时起 Cloudflare 隧道，给眼镜端一个 wss 地址
#   ./run.sh --demo     启动服务端 + 自动灌入合成数据（无眼镜演示）
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}
PORT=${SOP_PORT:-8765}

check_deps() {
  $PY - <<'EOF' || { echo "缺依赖，先跑: pip install -r requirements.txt"; exit 1; }
import importlib, sys
need = ["mujoco", "mink", "cv2", "fastapi", "uvicorn", "websockets", "scipy", "numpy"]
bad = [m for m in need if importlib.util.find_spec(m) is None]
if bad:
    print("缺少:", ", ".join(bad)); sys.exit(1)
EOF
}

check_model() {
  if [ ! -f data/models/piper/piper.xml ]; then
    echo "[run] 缺 Piper 模型，运行: python tools/fetch_model.py"
    exit 1
  fi
}

check_deps
check_model

echo "════════════════════════════════════════"
echo " GlassSOP 服务端"
echo " 看板   http://127.0.0.1:${PORT}/"
echo " 健康   http://127.0.0.1:${PORT}/api/health"
echo "════════════════════════════════════════"

TUNNEL_PID=""
case "${1:-}" in
  --tunnel)
    if ! command -v cloudflared >/dev/null 2>&1; then
      echo "[run] 未找到 cloudflared。安装: https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/"
      echo "[run] 或用 ngrok: ngrok http ${PORT}"
      exit 1
    fi
    echo "[run] 启动 Cloudflare 隧道…"
    cloudflared tunnel --url "http://127.0.0.1:${PORT}" 2>&1 \
      | tee /tmp/glasssop_tunnel.log | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -1 &
    TUNNEL_PID=$!
    sleep 6
    echo "[run] 眼镜端填: wss://<上面域名>/ws/glasses"
    ;;
  --demo)
    ( sleep 4 && $PY tools/mock_glasses.py --synthetic --frames 12 --task "装配水泵" ) &
    ;;
esac

trap 'kill ${TUNNEL_PID:-} 2>/dev/null || true' EXIT

SOP_PORT=$PORT exec $PY -m uvicorn server.app:app --host 0.0.0.0 --port "$PORT"

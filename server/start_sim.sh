#!/bin/bash
set -e

APP_PORT=${PORT:-7860}
echo "=== NetOps Sim Environment: Starting on port ${APP_PORT} ==="

if [ "$APP_PORT" != "8000" ]; then
    socat TCP-LISTEN:8000,fork,reuseaddr TCP:localhost:${APP_PORT} &
    echo "=== Port forwarder: 8000 -> ${APP_PORT} ==="
fi

exec python3 -m uvicorn server.app:app --host 0.0.0.0 --port ${APP_PORT} \
    --ws-ping-interval 300 --ws-ping-timeout 300

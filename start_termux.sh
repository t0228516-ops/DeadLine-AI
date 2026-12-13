#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

cd "$(dirname "$0")"

if [ ! -f ".env" ]; then
  echo "❌ .env файлы табылмады!"
  echo "Алдымен: cp .env.example .env && nano .env"
  exit 1
fi

PORT_VAL="$(grep -E '^PORT=' .env | tail -n 1 | cut -d '=' -f2- | tr -d ' \r' || true)"
PORT_VAL="${PORT_VAL:-8080}"

if ! command -v cloudflared >/dev/null 2>&1; then
  echo "❌ cloudflared орнатылмаған. Орнату үшін: pkg install cloudflared"
  exit 1
fi

LOG_FILE="$(mktemp)"
TUNNEL_PID=""

cleanup() {
  echo ""
  echo "🛑 Тоқтатылуда..."
  if [ -n "$TUNNEL_PID" ] && kill -0 "$TUNNEL_PID" 2>/dev/null; then
    kill "$TUNNEL_PID" 2>/dev/null || true
  fi
  rm -f "$LOG_FILE"
}
trap cleanup EXIT INT TERM

echo "🌐 Cloudflared HTTPS туннелі іске қосылуда (http://127.0.0.1:${PORT_VAL})..."
cloudflared tunnel --url "http://127.0.0.1:${PORT_VAL}" --no-autoupdate >"$LOG_FILE" 2>&1 &
TUNNEL_PID=$!

TUNNEL_URL=""
for _ in $(seq 1 30); do
  TUNNEL_URL="$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$LOG_FILE" | head -n 1 || true)"
  if [ -n "$TUNNEL_URL" ]; then
    break
  fi
  sleep 1
done

if [ -z "$TUNNEL_URL" ]; then
  echo "❌ Cloudflared HTTPS сілтемесін алу мүмкін болмады. Лог:"
  cat "$LOG_FILE"
  exit 1
fi

echo "✅ HTTPS сілтеме алынды: $TUNNEL_URL"

# .env ішіндегі WEBAPP_URL мәнін автоматты жаңарту
python3 - "$TUNNEL_URL" <<'PYEOF'
import sys
from pathlib import Path

new_url = sys.argv[1].rstrip("/")
env_path = Path(".env")
lines = env_path.read_text(encoding="utf-8").splitlines()
updated = False
out = []
for line in lines:
    if line.strip().startswith("WEBAPP_URL="):
        out.append(f"WEBAPP_URL={new_url}")
        updated = True
    else:
        out.append(line)
if not updated:
    out.append(f"WEBAPP_URL={new_url}")
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PYEOF

echo "🚀 SnackHub Aktau боты мен Mini App сервері іске қосылуда..."
python3 main.py

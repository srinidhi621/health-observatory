#!/bin/zsh
# Double-click in Finder to start the local workout dashboard and open a browser.
set -eu
cd -- "${0:A:h:h}"
python="$PWD/.venv/bin/python"
if [[ ! -x "$python" ]]; then
  print -u2 "The project environment is missing. Run uv sync in the project directory."
  exit 1
fi
port=$("$python" - <<'PY'
import socket
with socket.socket() as listener:
    try:
        listener.bind(("127.0.0.1", 8501))
    except OSError:
        listener.bind(("127.0.0.1", 0))
    print(listener.getsockname()[1])
PY
)
url="http://127.0.0.1:$port/"
"$python" -m health_observatory dashboard --port "$port" &
dashboard_pid=$!
trap 'kill "$dashboard_pid" 2>/dev/null || true' EXIT
trap 'exit 130' INT TERM HUP
for attempt in {1..90}; do
  if ! kill -0 "$dashboard_pid" 2>/dev/null; then
    wait "$dashboard_pid"
    exit 1
  fi
  if /usr/bin/curl --noproxy '*' -fsS --max-time 2 "$url" >/dev/null 2>&1; then
    /usr/bin/open "$url"
    break
  fi
  sleep 0.5
done
print "Workout dashboard: $url"
print "Keep this window open while you use it. Press Control-C to stop."
wait "$dashboard_pid"

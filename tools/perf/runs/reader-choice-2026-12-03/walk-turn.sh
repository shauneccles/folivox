#!/usr/bin/env bash
# walk-turn.sh WALK_TREE OUT_DIR: one sandbox studio turn for the reader-choice walkthrough (2026-12-03). Builds the web
# studio into WALK_TREE (reader-choice merged with qa-respell, local only) behind commit-gate.sh, makes fresh sandbox data
# (rc-sandbox, never the live studio's), starts sandbox.sh studio on IMAGE (default homelab/folivox:fork, the release agent's build; :vx is gone) with WALK_TREE/src/folivox
# mounted over the package and the dry online reader (DRY=1, a placeholder key: nothing leaves the container), runs
# walk.py against it and stops the container.
set -u
tree=$1 out=$2
S=${BIG_SCRATCH:?}
HERE=$(cd "$(dirname "$0")" && pwd)
export SBX=$S/rc-sandbox
[ -n "${SKIP_BUILD:-}" ] || (cd "$tree/web" && "$S/commit-gate.sh" npx vite build >/dev/null) || { echo "web build failed"; exit 2; }
python3 "$HERE/../voxcpm2-2026-12-03/prep.py" "$SBX" || exit 2
wsl-gpu studio
DRY=1 OVERLAY=$tree/src/folivox EXTRA_ENV="OPENAI_API_KEY=dry-sandbox-not-a-key" \
  "$HERE/sandbox.sh" "${IMAGE:-homelab/folivox:fork}" studio > "$out/studio.log" 2>&1 &
turn=$!
name=
for _ in $(seq 1 7200); do
  name=$(docker ps --filter "name=rc-sb-studio-" --format '{{.Names}}' | head -1)
  [ -n "$name" ] && break
  kill -0 $turn 2>/dev/null || { echo "turn ended before the studio started"; tail -5 "$out/studio.log"; exit 3; }
  sleep 1
done
port=$(docker port "$name" 8765 | head -1 | sed 's/.*://')
echo "studio $name on port $port"
timeout -k 5 480 env -u WAYLAND_DISPLAY -u DISPLAY uv run -q --with playwright python "$HERE/walk.py" \
  "http://localhost:$port" "$SBX/secrets/ui-token" "$out" > "$out/walk.log" 2>&1
echo "walk exit $?"
docker stop -t 10 "$name" >/dev/null
wait $turn
echo "turn exit $?"

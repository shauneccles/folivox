#!/usr/bin/env bash
# In the sandbox container: Drama 3 reads inputs/d3.txt (the ship smoke's text) as the studio would, into /work/d3/TAG; then
# the kept takes' sha256 (the same fragment and seed in two images must give the same audio) and what the server was
# started with. d3.sh TAG [names]: with "names", CosyVoice 3 then reads the names line with the same pronunciations, to
# compare its text QA with VoxCPM2's.
set -u
tag=$1 D=/work/d3/$1
mkdir -p "$D"
LOG=/data/share/folivox/native/logs/audiocpp_server.log
rm -f "$LOG"
cp /ship/inputs/d3.txt "$D/d3.txt"
t0=$(date +%s.%N)
timeout -k 10 300 folivox render "$D/d3.txt" --tts fish-drama3 --tts-build drama3-native-q3 --voice en-peter-yearsley \
  --no-markup --lang en -o "$D/out" --work-dir "$D/work" > "$D/render.log" 2>&1
echo "d3 $tag exit=$? wall=$(python -c "import time;print(round(time.time()-$t0,1))")"
[ -f "$LOG" ] && cp "$LOG" "$D/server.log"
python - "$D" <<'EOF'
import hashlib, json, sqlite3, sys
from pathlib import Path
d = Path(sys.argv[1])
db = sqlite3.connect(d / "work/journal.sqlite")
rows = db.execute("SELECT c.idx, c.key, t.takes, t.score FROM chunks c JOIN takes t ON t.key = c.key WHERE c.kind != 'pause' ORDER BY c.idx").fetchall()
audio = sorted((d / "work").rglob("*.flac")) + sorted((d / "work").rglob("*.wav"))
by = {p.stem: hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in audio}
out = [{"idx": i, "key": k[:12], "takes": t, "score": s, "sha": by.get(k)} for i, k, t, s in rows]
log = (d / "server.log").read_text(errors="replace") if (d / "server.log").exists() else ""
print("D3 " + json.dumps({"takes": out, "mmap_in_log": "cpu_expert_mmap" in log,
                          "log_lines": [l for l in log.splitlines() if "mmap" in l.lower() or "load" in l.lower()][:12]}))
EOF
if [ "${2:-}" = names ]; then
  N=/work/d3/names-cosyvoice3; mkdir -p "$N"
  printf 'Names\n\nThat evening Ahriman came in, and Cuchulain followed him.\n' > "$N/names.txt"
  timeout -k 10 120 folivox render "$N/names.txt" --tts cosyvoice3 --runtime native --voice en-peter-yearsley \
    --pronounce /ship/inputs/book.pronounce.txt --no-markup --lang en -o "$N/out" --work-dir "$N/work" > "$N/render.log" 2>&1
  echo "names cosyvoice3 exit=$?"; tail -n 8 "$N/render.log"
fi

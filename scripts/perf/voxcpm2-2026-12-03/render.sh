#!/usr/bin/env bash
# In the sandbox container: one VoxCPM2 chapter render with QA. render.sh VOICE
# The chapter (inputs/chapter.txt: the deeper trial's first fragments of A Scandal in Bohemia, its f012, f112 and f133, and a
# line with a respelled name and one given only as phonemes) with inputs/book.pronounce.txt, as an m4b. The server log is kept.
set -u
voice=$1 T=/work/vx; D=$T/$voice
mkdir -p "$D"
cp -n /ship/inputs/chapter.txt "$T/chapter.txt"
LOG=/data/share/folivox/native/logs/audiocpp_server.log
rm -f "$LOG"
timeout -k 10 480 folivox render "$T/chapter.txt" --tts voxcpm2 --voice "$voice" --pronounce /ship/inputs/book.pronounce.txt \
  --no-markup --lang en -o "$D/out" --work-dir "$D/work" > "$D/render.log" 2>&1
rc=$?
[ -f "$LOG" ] && cp "$LOG" "$D/server.log"
echo "vx-render $voice exit=$rc"
exit $rc
